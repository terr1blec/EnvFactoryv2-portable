"""
PaymentGateway - A Stripe-like payment processing platform environment.

Implements the full payment lifecycle: customers, payment methods, payment intents,
charges, refunds, disputes, balance tracking, and balance transactions.
"""
import copy
import hashlib
import re
import secrets
import string
from typing import Any, Dict, List, Optional, Set, Union

from pydantic import BaseModel, Field
from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
SUPPORTED_CURRENCIES = {
    "usd", "eur", "gbp", "cad", "aud", "jpy", "chf", "cny", "inr", "mxn",
    "brl", "nzd", "sek", "nok", "dkk", "sgd", "hkd", "krw", "zar", "try",
    "pln", "thb", "ils", "myr", "php", "clp", "cop", "czk", "huf", "ron",
}
ZERO_DECIMAL_CURRENCIES = {"jpy", "krw", "clp", "huf", "vnd"}

EMAIL_REGEX = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")

AUTHORIZATION_EXPIRY_STEPS = 7
MAX_PARTIAL_CAPTURES = 10
MAX_PAYMENT_METHODS_PER_CUSTOMER = 50
DISPUTE_EVIDENCE_DEADLINE_STEPS = 20


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------
def _generate_id(prefix: str, length: int = 14) -> str:
    """Generate a random ID with the given prefix, e.g. cus_AbCdEfGhIjKlMn."""
    chars = string.ascii_letters + string.digits
    return prefix + "".join(secrets.choice(chars) for _ in range(length))


def _luhn_check(card_number: str) -> bool:
    """Validate a card number using the Luhn algorithm."""
    cleaned = card_number.replace(" ", "").replace("-", "")
    if not cleaned.isdigit():
        return False
    digits = [int(d) for d in cleaned]
    for i in range(len(digits) - 2, -1, -2):
        digits[i] *= 2
        if digits[i] > 9:
            digits[i] -= 9
    return sum(digits) % 10 == 0


def _valid_email(email: str) -> bool:
    """Return True if the email is valid."""
    return bool(EMAIL_REGEX.match(email))


def _valid_statement_descriptor(s: str) -> bool:
    """Validate a statement descriptor or suffix.

    Rules:
      - Max 22 characters
      - No <, >, ', ", * or ,
      - Must not consist entirely of digits
    """
    if not s or len(s) > 22:
        return False
    forbidden = set("<>'\"*,")
    if any(c in forbidden for c in s):
        return False
    if s.isdigit():
        return False
    return True


def _validate_metadata(metadata: dict) -> None:
    """Validate metadata constraints.

    Raises ValueError on failure.
    """
    if not isinstance(metadata, dict):
        raise ValueError("Metadata must be a dict")
    if len(metadata) > 20:
        raise ValueError("Metadata can have at most 20 key-value pairs")
    total_len = 0
    for k, v in metadata.items():
        if len(k) > 40:
            raise ValueError(f"Metadata key '{k}' exceeds 40 characters")
        if not isinstance(v, str) or len(v) > 500:
            raise ValueError(f"Metadata value for '{k}' exceeds 500 characters or is not a string")
        total_len += len(k) + len(v)
    if total_len > 2000:
        raise ValueError("Total metadata length exceeds 2000 characters")


def _calculate_fee(amount: int, currency: str) -> int:
    """Calculate Stripe-like fee: 2.9% + 30 cents (in currency units)."""
    fee = int(amount * 0.029) + 30
    return fee


# ===========================================================================
# DATABASE SCHEMA
# ===========================================================================

class Customer(BaseModel):
    """A customer in the payment system."""
    customer_id: str = Field(default="", description="Unique identifier, auto-generated format cus_[a-zA-Z0-9]{14,}")
    name: str = Field(default="", max_length=256, description="Full name or business name, max 256 chars")
    email: str = Field(default="", max_length=512, description="Customer email, max 512 chars")
    phone: str = Field(default="", max_length=20, description="Customer phone, max 20 chars")
    description: str = Field(default="", max_length=256, description="Arbitrary description, max 256 chars")
    balance: int = Field(default=0, description="Credit/debit balance applied to payments, in cents")
    currency: Optional[str] = Field(default=None, description="3-letter ISO currency code, lowercase")
    delinquent: bool = Field(default=False, description="Whether customer has an unpaid past-due invoice")
    preferred_locales: List[str] = Field(default_factory=list, description="Preferred language codes, max 10 items each 2-5 chars")
    tax_exempt: str = Field(default="none", description="Tax exemption status: none, exempt, or reverse")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Key-value metadata")
    created_at: int = Field(default=0, description="Unix timestamp of creation")
    livemode: bool = Field(default=False, description="Whether this is a live mode object")
    is_deleted: bool = Field(default=False, description="Whether the customer has been soft-deleted")


class PaymentMethod(BaseModel):
    """A payment method (card, bank account, etc.)."""
    payment_method_id: str = Field(default="", description="Unique identifier, auto-generated format pm_[a-zA-Z0-9]{14,}")
    customer_id: Optional[str] = Field(default=None, description="ID of the Customer this payment method is attached to")
    type: str = Field(default="card", description="Type of payment method: card, us_bank_account, sepa_debit, ideal")
    billing_details: Dict[str, Union[str, Dict, None]] = Field(default_factory=dict, description="Billing information")
    card: Optional[Dict[str, Union[str, int, None]]] = Field(default=None, description="Card details (for type=card)")
    allow_redisplay: str = Field(default="unspecified", description="Consent for reusing: always, limited, unspecified")
    is_blocked: bool = Field(default=False, description="Whether this method or its fingerprint is on the fraud blocklist")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Key-value metadata")
    created_at: int = Field(default=0, description="Unix timestamp of creation")


class PaymentIntent(BaseModel):
    """A payment intent - the core object for tracking payment lifecycle."""
    payment_intent_id: str = Field(default="", description="Unique identifier, auto-generated format pi_[a-zA-Z0-9]{14,}")
    amount: int = Field(default=0, ge=50, le=99999999, description="Amount to collect in cents. Min 50, max 99,999,999.")
    amount_capturable: int = Field(default=0, ge=0, description="Amount that can still be captured")
    amount_received: int = Field(default=0, ge=0, description="Amount already captured")
    currency: str = Field(default="usd", description="3-letter ISO currency code, lowercase")
    customer_id: Optional[str] = Field(default=None, description="ID of the Customer this payment is for")
    description: str = Field(default="", max_length=256, description="Description shown on receipts")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Key-value pairs")
    payment_method_id: Optional[str] = Field(default=None, description="ID of the PaymentMethod to charge")
    payment_method_types: List[str] = Field(default_factory=lambda: ["card"], description="Allowed payment method types")
    capture_method: str = Field(default="automatic", description="automatic or manual")
    confirmation_method: str = Field(default="automatic", description="automatic or manual")
    setup_future_usage: Optional[str] = Field(default=None, description="on_session, off_session, or null")
    statement_descriptor: Optional[str] = Field(default=None, description="Text on customer statement")
    statement_descriptor_suffix: Optional[str] = Field(default=None, description="Suffix for card charges")
    receipt_email: Optional[str] = Field(default=None, max_length=800, description="Email to send receipt to")
    status: str = Field(default="requires_payment_method", description="Current status in the payment lifecycle")
    last_payment_error: Optional[Dict[str, Union[str, Dict, None]]] = Field(default=None, description="Details of last failed attempt")
    cancellation_reason: Optional[str] = Field(default=None, description="Why payment was canceled")
    next_action: Optional[Dict[str, Union[str, None]]] = Field(default=None, description="Contains client_secret and redirect_to_url for 3DS")
    authorized_at: Optional[int] = Field(default=None, description="Step when the PI transitioned to requires_capture")
    capture_count: int = Field(default=0, ge=0, description="Number of partial captures performed, capped at 10")
    is_locked: bool = Field(default=False, description="Concurrent operation lock")
    created_at: int = Field(default=0, description="Unix timestamp of creation")
    has_charge_balance_txn: bool = Field(default=False, description="Whether a charge-level balance transaction has been created for this PI")


class Charge(BaseModel):
    """A charge represents a successful payment."""
    charge_id: str = Field(default="", description="Unique identifier, auto-generated format ch_[a-zA-Z0-9]{14,}")
    payment_intent_id: str = Field(default="", description="Parent PaymentIntent ID")
    amount: int = Field(default=0, ge=0, description="Total charge amount in cents")
    amount_captured: int = Field(default=0, ge=0, description="Amount successfully captured")
    amount_refunded: int = Field(default=0, ge=0, description="Amount refunded so far")
    captured: bool = Field(default=False, description="Whether charge has been captured")
    currency: str = Field(default="usd", description="3-letter ISO currency code")
    customer_id: Optional[str] = Field(default=None, description="Customer charged")
    description: str = Field(default="", max_length=256, description="Description")
    disputed: bool = Field(default=False, description="Whether charge is disputed")
    failure_code: Optional[str] = Field(default=None, description="Error code if failed")
    failure_message: Optional[str] = Field(default=None, description="Human-readable failure message")
    fraud_details: Dict[str, str] = Field(default_factory=dict, description="Fraud reporting")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Key-value metadata")
    outcome: Dict[str, Union[str, int, None]] = Field(default_factory=dict, description="Network decision")
    paid: bool = Field(default=False, description="Whether charge was paid")
    payment_method_id: str = Field(default="", description="Payment method used")
    receipt_email: Optional[str] = Field(default=None, max_length=800, description="Receipt destination")
    receipt_number: str = Field(default="", description="Unique receipt reference")
    refunded: bool = Field(default=False, description="Whether fully refunded")
    status: str = Field(default="pending", description="succeeded, pending, or failed")
    created_at: int = Field(default=0, description="Unix timestamp")
    balance_transaction_created: bool = Field(default=False, description="Whether a balance transaction has been created for this charge")


class Refund(BaseModel):
    """A refund of a charge."""
    refund_id: str = Field(default="", description="Unique identifier, auto-generated format re_[a-zA-Z0-9]{14,}")
    charge_id: str = Field(default="", description="Charge being refunded")
    payment_intent_id: Optional[str] = Field(default=None, description="PaymentIntent being refunded")
    amount: int = Field(default=0, ge=0, description="Amount to refund in cents")
    currency: str = Field(default="usd", description="3-letter ISO currency code")
    description: str = Field(default="", max_length=256, description="Display text")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Key-value metadata")
    reason: Optional[str] = Field(default=None, description="Reason: duplicate, fraudulent, requested_by_customer, etc.")
    status: str = Field(default="pending", description="pending, requires_action, succeeded, failed, or canceled")
    failure_reason: Optional[str] = Field(default=None, description="Why refund failed")
    created_at: int = Field(default=0, description="Unix timestamp")
    balance_transaction_created: bool = Field(default=False, description="Whether a balance transaction has been created for this refund")


class Dispute(BaseModel):
    """A dispute represents a customer's challenge to a charge."""
    dispute_id: str = Field(default="", description="Unique identifier, auto-generated format du_[a-zA-Z0-9]{14,}")
    charge_id: str = Field(default="", description="Disputed charge ID")
    payment_intent_id: Optional[str] = Field(default=None, description="Parent PaymentIntent ID")
    amount: int = Field(default=0, ge=0, description="Disputed amount in cents")
    currency: str = Field(default="usd", description="3-letter ISO currency code")
    reason: str = Field(default="general", description="Cardholder's reason for the dispute")
    status: str = Field(default="needs_response",
                        description="warning_needs_response, warning_under_review, warning_closed, needs_response, under_review, won, lost, prevented")
    evidence: Dict[str, str] = Field(default_factory=dict, description="Evidence fields submitted to the issuer")
    evidence_details: Dict[str, Union[int, bool]] = Field(default_factory=lambda: {
        "due_by": 0,
        "has_evidence": False,
        "past_due": False,
        "submission_count": 0,
    }, description="Evidence submission details")
    is_charge_refundable: bool = Field(default=False, description="Whether charge can still be refunded")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Key-value metadata")
    created_at: int = Field(default=0, description="Unix timestamp")
    balance_transaction_created: bool = Field(default=False, description="Whether a balance transaction has been created for this dispute")


class Balance(BaseModel):
    """The account balance."""
    currency: str = Field(default="usd", description="3-letter ISO currency code")
    available: List[Dict[str, Any]] = Field(default_factory=lambda: [
        {"amount": 0, "source_types": {"card": 0, "bank_account": 0, "sepa_debit": 0, "ideal": 0}},
    ], description="Funds available for payout")
    pending: List[Dict[str, Any]] = Field(default_factory=lambda: [
        {"amount": 0, "source_types": {"card": 0, "bank_account": 0, "sepa_debit": 0, "ideal": 0}},
    ], description="Funds being processed")
    livemode: bool = Field(default=False, description="Live or test mode")


class BalanceTransaction(BaseModel):
    """A record of a transaction affecting the account balance."""
    balance_transaction_id: str = Field(default="", description="Unique identifier, auto-generated format txn_[a-zA-Z0-9]{14,}")
    amount: int = Field(default=0, description="Net amount of transaction in cents. Negative for debits.")
    currency: str = Field(default="usd", description="3-letter ISO currency code")
    description: Optional[str] = Field(default=None, description="Human-readable description")
    fee: int = Field(default=0, ge=0, description="Stripe fee in cents")
    fee_details: List[Dict[str, Union[str, int, None]]] = Field(default_factory=list, description="Fee breakdown")
    net: int = Field(default=0, description="Net impact on balance (amount - fee)")
    source_id: str = Field(default="", description="Related object ID (charge_id, refund_id, etc.)")
    source_type: str = Field(default="", description="Category: charge, refund, dispute, payout, fee, adjustment, transfer, other")
    status: str = Field(default="available", description="available or pending")
    type: str = Field(default="", description="Detailed type: charge, refund, dispute, dispute_reversal, payout, etc.")
    created_at: int = Field(default=0, description="Unix timestamp")


class PaymentGatewayScenario(BaseModel):
    """Top-level scenario model holding the full payment gateway state."""
    current_step: int = Field(default=0, ge=0, description="Current environment step counter (increments with each tool call)")
    idempotency_keys: Dict[str, Dict[str, Any]] = Field(default_factory=dict, description="Idempotency key store")
    blocked_fingerprints: Set[str] = Field(default_factory=set, description="Card fingerprints blocked due to fraud")
    blocked_emails: Set[str] = Field(default_factory=set, description="Customer emails blocked due to fraud")
    internal_balances: Dict[str, Dict[str, int]] = Field(default_factory=lambda: {
        "usd": {"available": 0, "pending": 0},
    }, description="Internal per-currency balance tracking: {currency: {available: int, pending: int}}")
    customers: Dict[str, Customer] = Field(default_factory=dict, description="Customers keyed by customer_id")
    payment_methods: Dict[str, PaymentMethod] = Field(default_factory=dict, description="Payment methods keyed by payment_method_id")
    payment_intents: Dict[str, PaymentIntent] = Field(default_factory=dict, description="Payment intents keyed by payment_intent_id")
    charges: Dict[str, Charge] = Field(default_factory=dict, description="Charges keyed by charge_id")
    refunds: Dict[str, Refund] = Field(default_factory=dict, description="Refunds keyed by refund_id")
    disputes: Dict[str, Dispute] = Field(default_factory=dict, description="Disputes keyed by dispute_id")
    balance: Balance = Field(default_factory=Balance, description="Account balance")
    balance_transactions: Dict[str, BalanceTransaction] = Field(default_factory=dict, description="Balance transactions keyed by balance_transaction_id")


DATABASE_SCHEMA = [Customer, PaymentMethod, PaymentIntent, Charge, Refund, Dispute, Balance, BalanceTransaction, PaymentGatewayScenario]


# ===========================================================================
# ENVIRONMENT CLASS
# ===========================================================================

class PaymentGateway:
    """A Stripe-like payment processing platform.

    Agents manage customers, payment methods, and the full payment lifecycle
    including authorization, capture, refunds, and disputes.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = PaymentGatewayScenario(**config)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _increment_step(self) -> int:
        """Increment the step counter and return the new value."""
        self.config.current_step += 1
        self._check_authorization_expiry()
        self._check_dispute_deadlines()
        return self.config.current_step

    def _check_authorization_expiry(self) -> None:
        """Cancel any PaymentIntent in requires_capture whose authorization has expired (>7 steps)."""
        current = self.config.current_step
        to_cancel = []
        for pi_id, pi in self.config.payment_intents.items():
            if pi.status == "requires_capture" and pi.authorized_at is not None:
                if current - pi.authorized_at > AUTHORIZATION_EXPIRY_STEPS:
                    to_cancel.append(pi_id)
        for pi_id in to_cancel:
            pi = self.config.payment_intents[pi_id]
            pi.status = "canceled"
            pi.cancellation_reason = "automatic"
            pi.amount_capturable = 0
            # Cancel associated charge if uncaptured
            for ch in self.config.charges.values():
                if ch.payment_intent_id == pi_id and not ch.captured:
                    ch.status = "failed"
                    ch.failure_code = "expired"
                    ch.failure_message = "Authorization expired"

    def _check_dispute_deadlines(self) -> None:
        """Auto-lose disputes where evidence deadline has passed."""
        current = self.config.current_step
        for d in self.config.disputes.values():
            due_by = d.evidence_details.get("due_by", 0)
            if due_by > 0 and current > due_by and d.status in ("needs_response", "warning_needs_response"):
                d.status = "lost"
                d.evidence_details["past_due"] = True

    def _update_balance(self, currency: str, amount: int, is_pending: bool = False) -> None:
        """Update the internal balance for a given currency.

        Args:
            currency: The 3-letter ISO currency code.
            amount: The net amount to add (can be negative).
            is_pending: If True, update pending balance; otherwise update available.
        """
        balances = self.config.internal_balances
        if currency not in balances:
            balances[currency] = {"available": 0, "pending": 0}

        key = "pending" if is_pending else "available"
        balances[currency][key] += amount

        # Sync the Balance model for the retrieve_balance endpoint
        self._sync_balance_model(currency)

    def _sync_balance_model(self, currency: str) -> None:
        """Synchronize the Balance model with internal balances for a given currency."""
        balances = self.config.internal_balances
        bal = self.config.balance

        if currency not in balances:
            return

        # Find or create the entry index for this currency
        entry_idx = None
        for i, entry in enumerate(bal.available):
            if entry.get("_currency", "usd") == currency:
                entry_idx = i
                break

        if entry_idx is None:
            # Add new entry for this currency
            bal.available.append({
                "_currency": currency,
                "amount": 0,
                "source_types": {"card": 0, "bank_account": 0, "sepa_debit": 0, "ideal": 0},
            })
            bal.pending.append({
                "_currency": currency,
                "amount": 0,
                "source_types": {"card": 0, "bank_account": 0, "sepa_debit": 0, "ideal": 0},
            })
            entry_idx = len(bal.available) - 1

        bal.available[entry_idx]["amount"] = balances[currency]["available"]
        bal.pending[entry_idx]["amount"] = balances[currency]["pending"]

    def _create_balance_transaction(self, amount: int, currency: str, source_id: str,
                                     source_type: str, txn_type: str,
                                     description: Optional[str] = None,
                                     status: str = "available", fee: int = 0,
                                     fee_details: Optional[List[Dict]] = None) -> BalanceTransaction:
        """Create a balance transaction and update the balance."""
        txn_id = _generate_id("txn_")
        net = amount - fee
        bt = BalanceTransaction(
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
            created_at=self.config.current_step,
        )
        self.config.balance_transactions[txn_id] = bt

        # Update balance
        is_pending = status == "pending"
        self._update_balance(currency, net, is_pending=is_pending)

        return bt

    def _get_active_dispute_for_charge(self, charge_id: str) -> Optional[Dispute]:
        """Return an active dispute for a charge, or None."""
        for d in self.config.disputes.values():
            if d.charge_id == charge_id and d.status in (
                "needs_response", "under_review", "warning_needs_response",
                "warning_under_review",
            ):
                return d
        return None

    def _get_charge_for_pi(self, payment_intent_id: str) -> Optional[Charge]:
        """Get the charge associated with a PaymentIntent."""
        for ch in self.config.charges.values():
            if ch.payment_intent_id == payment_intent_id:
                return ch
        return None

    def _check_idempotency(self, key: str, params: dict) -> Optional[dict]:
        """Check idempotency. Returns the cached result if key exists with same params, else None."""
        if key in self.config.idempotency_keys:
            cached = self.config.idempotency_keys[key]
            if cached.get("params") == params:
                return copy.deepcopy(cached.get("result"))
            else:
                raise ValueError("idempotency_key_in_use: Key already used with different parameters")
        return None

    def _store_idempotency(self, key: str, params: dict, result: dict) -> None:
        """Store an idempotent result."""
        self.config.idempotency_keys[key] = {"params": params, "result": copy.deepcopy(result)}

    def _validate_currency(self, currency: str) -> None:
        """Validate that a currency is supported."""
        if currency not in SUPPORTED_CURRENCIES:
            raise ValueError(f"Unsupported currency: {currency}. Supported: {', '.join(sorted(SUPPORTED_CURRENCIES))}")

    def _validate_amount_for_currency(self, amount: int, currency: str) -> None:
        """Validate amount constraints for a currency.

        - Minimum 50, maximum 99,999,999 in the currency's smallest unit.
        - For zero-decimal currencies (JPY, KRW, CLP, HUF, VND), the amount
          represents whole units in native currency (already an integer).
        """
        if amount < 50:
            raise ValueError(f"Amount must be at least 50 cents (got {amount})")
        if amount > 99999999:
            raise ValueError(f"Amount must be at most 99,999,999 cents (got {amount})")
        # For zero-decimal currencies, the amount is already in whole native units
        # since we store everything as integers. No extra conversion needed.

    def _check_blocked(self, email: str, fingerprint: Optional[str] = None) -> None:
        """Check if email or fingerprint is blocklisted."""
        if email in self.config.blocked_emails:
            raise ValueError(f"Customer email '{email}' is blocklisted due to fraud")
        if fingerprint and fingerprint in self.config.blocked_fingerprints:
            raise ValueError(f"Card fingerprint is blocklisted due to fraud")

    def _get_card_fingerprint(self, card: Dict[str, Union[str, int, None]]) -> str:
        """Generate a consistent fingerprint from card details."""
        number = str(card.get("number", ""))
        last4 = number[-4:] if len(number) >= 4 else number
        exp = f"{card.get('exp_month', '')}{card.get('exp_year', '')}"
        raw = f"fp_{last4}{exp}"
        return "fp_" + hashlib.md5(raw.encode()).hexdigest()[:12]

    def _ensure_single_charge_balance_txn(self, charge: Charge, pi: PaymentIntent) -> None:
        """Create exactly one balance transaction per charge, idempotently.

        Only creates the transaction on the first invocation for a given charge.
        """
        if charge.balance_transaction_created:
            return
        fee = _calculate_fee(charge.amount_captured, charge.currency)
        self._create_balance_transaction(
            amount=charge.amount_captured,
            currency=charge.currency,
            source_id=charge.charge_id,
            source_type="charge",
            txn_type="charge",
            description=f"Charge for {pi.description or 'payment'}",
            status="available",
            fee=fee,
            fee_details=[{"amount": fee, "currency": charge.currency, "type": "stripe_fee",
                          "description": "Processing fee"}],
        )
        charge.balance_transaction_created = True

    # ======================================================================
    # TOOLS - Customers
    # ======================================================================

    @tool
    def create_customer(self, name: Optional[str] = None, email: Optional[str] = None,
                         phone: Optional[str] = None, description: str = "",
                         balance: int = 0, currency: Optional[str] = None,
                         preferred_locales: Optional[List[str]] = None,
                         tax_exempt: str = "none",
                         metadata: Optional[Dict[str, str]] = None) -> dict:
        """Creates a new Customer.

        Args:
            name: Full name or business name. Max 256 chars.
            email: Customer email. Max 512 chars, valid email format.
            phone: Phone number. Max 20 chars.
            description: Arbitrary description. Max 256 chars.
            balance: Credit/debit balance in cents. Positive = credit owed to customer.
            currency: 3-letter ISO currency code. Must be supported.
            preferred_locales: Language codes. Max 10 items, each 2-5 chars.
            tax_exempt: none, exempt, or reverse.
            metadata: Key-value pairs. Max 20 keys, each key ≤40 chars, each value ≤500 chars.

        Returns:
            Dictionary with the created customer object.
        """
        self._increment_step()

        if email is not None and email != "" and not _valid_email(email):
            raise ValueError(f"Invalid email format: {email}")
        if email and len(email) > 512:
            raise ValueError("Email must be at most 512 characters")
        if name and len(name) > 256:
            raise ValueError("Name must be at most 256 characters")
        if phone and len(phone) > 20:
            raise ValueError("Phone must be at most 20 characters")
        if len(description) > 256:
            raise ValueError("Description must be at most 256 characters")
        if tax_exempt not in ("none", "exempt", "reverse"):
            raise ValueError("tax_exempt must be one of: none, exempt, reverse")

        if currency is not None:
            self._validate_currency(currency)

        if preferred_locales is None:
            preferred_locales = []
        if len(preferred_locales) > 10:
            raise ValueError("preferred_locales can have at most 10 items")
        for loc in preferred_locales:
            if len(loc) < 2 or len(loc) > 5:
                raise ValueError(f"Locale '{loc}' must be 2-5 characters")

        if metadata is None:
            metadata = {}
        _validate_metadata(metadata)

        cid = _generate_id("cus_")
        customer = Customer(
            customer_id=cid,
            name=name or "",
            email=email or "",
            phone=phone or "",
            description=description,
            balance=balance,
            currency=currency,
            delinquent=False,
            preferred_locales=preferred_locales,
            tax_exempt=tax_exempt,
            metadata=metadata,
            created_at=self.config.current_step,
            livemode=False,
            is_deleted=False,
        )
        self.config.customers[cid] = customer
        return customer.model_dump()

    @tool
    def retrieve_customer(self, customer_id: str) -> dict:
        """Retrieves a Customer by ID.

        Args:
            customer_id: The ID of the customer to retrieve.

        Returns:
            Dictionary with the customer object.
        """
        self._increment_step()
        if customer_id not in self.config.customers:
            raise ValueError(f"Customer not found: {customer_id}")
        return self.config.customers[customer_id].model_dump()

    @tool
    def update_customer(self, customer_id: str, name: Optional[str] = None,
                         email: Optional[str] = None, phone: Optional[str] = None,
                         description: Optional[str] = None, balance: Optional[int] = None,
                         currency: Optional[str] = None,
                         preferred_locales: Optional[List[str]] = None,
                         tax_exempt: Optional[str] = None,
                         metadata: Optional[Dict[str, str]] = None) -> dict:
        """Updates an existing Customer. Only provided fields are changed.

        Args:
            customer_id: The ID of the customer to update.
            name: New name.
            email: New email.
            phone: New phone.
            description: New description.
            balance: New balance.
            currency: New currency.
            preferred_locales: New preferred locales.
            tax_exempt: New tax exemption status.
            metadata: New metadata. Replaces existing metadata.

        Returns:
            Dictionary with the updated customer object.
        """
        self._increment_step()
        if customer_id not in self.config.customers:
            raise ValueError(f"Customer not found: {customer_id}")
        cust = self.config.customers[customer_id]
        if cust.is_deleted:
            raise ValueError(f"Customer {customer_id} has been deleted")

        if name is not None:
            if len(name) > 256:
                raise ValueError("Name must be at most 256 characters")
            cust.name = name
        if email is not None:
            if len(email) > 512:
                raise ValueError("Email must be at most 512 characters")
            if email and not _valid_email(email):
                raise ValueError(f"Invalid email format: {email}")
            cust.email = email
        if phone is not None:
            if len(phone) > 20:
                raise ValueError("Phone must be at most 20 characters")
            cust.phone = phone
        if description is not None:
            if len(description) > 256:
                raise ValueError("Description must be at most 256 characters")
            cust.description = description
        if balance is not None:
            cust.balance = balance
        if currency is not None:
            self._validate_currency(currency)
            cust.currency = currency
        if preferred_locales is not None:
            if len(preferred_locales) > 10:
                raise ValueError("preferred_locales can have at most 10 items")
            for loc in preferred_locales:
                if len(loc) < 2 or len(loc) > 5:
                    raise ValueError(f"Locale '{loc}' must be 2-5 characters")
            cust.preferred_locales = preferred_locales
        if tax_exempt is not None:
            if tax_exempt not in ("none", "exempt", "reverse"):
                raise ValueError("tax_exempt must be one of: none, exempt, reverse")
            cust.tax_exempt = tax_exempt
        if metadata is not None:
            _validate_metadata(metadata)
            cust.metadata = metadata

        return cust.model_dump()

    @tool
    def delete_customer(self, customer_id: str) -> dict:
        """Deletes a Customer. Fails if there are active PaymentIntents or unpaid invoices.
        Detaches all PaymentMethods.

        Args:
            customer_id: The ID of the customer to delete.

        Returns:
            Dictionary with deletion confirmation.
        """
        self._increment_step()
        if customer_id not in self.config.customers:
            raise ValueError(f"Customer not found: {customer_id}")
        cust = self.config.customers[customer_id]
        if cust.is_deleted:
            raise ValueError(f"Customer {customer_id} is already deleted")

        # Check for active PaymentIntents
        for pi in self.config.payment_intents.values():
            if pi.customer_id == customer_id and pi.status not in (
                "succeeded", "canceled"
            ):
                raise ValueError(f"Customer {customer_id} has active PaymentIntent {pi.payment_intent_id}")

        # Check for unpaid invoices (delinquent flag)
        if cust.delinquent:
            raise ValueError(f"Customer {customer_id} has unpaid past-due invoices")

        # Detach all PaymentMethods attached to this customer
        for pm in self.config.payment_methods.values():
            if pm.customer_id == customer_id:
                pm.customer_id = None

        # Soft delete
        cust.is_deleted = True
        return {"id": customer_id, "deleted": True}

    @tool
    def list_customers(self, limit: int = 10, starting_after: Optional[str] = None,
                        ending_before: Optional[str] = None,
                        email: Optional[str] = None) -> dict:
        """Lists Customers with cursor-based pagination.

        Args:
            limit: Number of items to return. 1-100.
            starting_after: Cursor for pagination. Returns items after this ID.
            ending_before: Cursor for pagination. Returns items before this ID.
            email: Filter customers by email.

        Returns:
            Dictionary with data (list of customers) and has_more flag.
        """
        self._increment_step()
        if limit < 1 or limit > 100:
            raise ValueError("limit must be between 1 and 100")

        customers = sorted(self.config.customers.values(), key=lambda c: c.customer_id)

        if email:
            customers = [c for c in customers if c.email == email]

        if starting_after:
            idx = next((i for i, c in enumerate(customers) if c.customer_id == starting_after), -1)
            if idx >= 0:
                customers = customers[idx + 1:]
        elif ending_before:
            idx = next((i for i, c in enumerate(customers) if c.customer_id == ending_before), -1)
            if idx >= 0:
                customers = customers[:idx]

        customers = customers[:limit]
        has_more = len(customers) == limit

        return {"data": [c.model_dump() for c in customers], "has_more": has_more}

    # ======================================================================
    # TOOLS - Payment Methods
    # ======================================================================

    @tool
    def create_payment_method(self, type: str = "card",
                               billing_details: Optional[Dict[str, Union[str, Dict, None]]] = None,
                               metadata: Optional[Dict[str, str]] = None,
                               card: Optional[Dict[str, Union[str, int, None]]] = None,
                               allow_redisplay: str = "unspecified") -> dict:
        """Creates a PaymentMethod. For type=card, validates via Luhn algorithm.

        Args:
            type: Payment method type: card, us_bank_account, sepa_debit, ideal.
            billing_details: Billing information: name, email, phone, address.
            metadata: Key-value metadata.
            card: Card details: number, exp_month (1-12), exp_year (current to current+20), cvc.
            allow_redisplay: Consent for reusing: always, limited, unspecified.

        Returns:
            Dictionary with the created payment method (masked details).
        """
        self._increment_step()
        if type not in ("card", "us_bank_account", "sepa_debit", "ideal"):
            raise ValueError("type must be one of: card, us_bank_account, sepa_debit, ideal")
        if allow_redisplay not in ("always", "limited", "unspecified"):
            raise ValueError("allow_redisplay must be one of: always, limited, unspecified")

        if billing_details is None:
            billing_details = {}
        if metadata is None:
            metadata = {}
        _validate_metadata(metadata)

        card_details = None
        if type == "card":
            if card is None:
                raise ValueError("Card details required for type=card")
            number = card.get("number", "")
            if not number or not isinstance(number, str) or not number.replace(" ", "").isdigit():
                raise ValueError("Invalid card number")
            cleaned_number = number.replace(" ", "")
            if len(cleaned_number) < 13 or len(cleaned_number) > 19:
                raise ValueError("Invalid card number length")
            if not _luhn_check(cleaned_number):
                raise ValueError("Card number failed Luhn check")

            exp_month = card.get("exp_month")
            exp_year = card.get("exp_year")
            if not isinstance(exp_month, int) or exp_month < 1 or exp_month > 12:
                raise ValueError("exp_month must be 1-12")
            if not isinstance(exp_year, int):
                raise ValueError("exp_year is required")
            if exp_year < 2024 or exp_year > 2099:
                raise ValueError("exp_year must be between 2024 and 2099")

            last4 = cleaned_number[-4:]
            first_digit = cleaned_number[0]
            if first_digit == "4":
                brand = "visa"
            elif first_digit == "5":
                brand = "mastercard"
            elif first_digit == "3":
                brand = "amex"
            elif first_digit == "6":
                brand = "discover"
            else:
                brand = "unknown"

            card_details = {
                "brand": brand,
                "last4": last4,
                "exp_month": exp_month,
                "exp_year": exp_year,
                "funding": "credit",
                "country": "US",
                "fingerprint": self._get_card_fingerprint(card),
                "three_d_secure": "not_supported",
            }

        pm_id = _generate_id("pm_")
        pm = PaymentMethod(
            payment_method_id=pm_id,
            customer_id=None,
            type=type,
            billing_details=billing_details,
            card=card_details,
            allow_redisplay=allow_redisplay,
            metadata=metadata,
            is_blocked=False,
            created_at=self.config.current_step,
        )
        self.config.payment_methods[pm_id] = pm
        return pm.model_dump()

    @tool
    def retrieve_payment_method(self, payment_method_id: str) -> dict:
        """Retrieves a PaymentMethod by ID.

        Args:
            payment_method_id: The ID of the payment method to retrieve.

        Returns:
            Dictionary with the payment method.
        """
        self._increment_step()
        if payment_method_id not in self.config.payment_methods:
            raise ValueError(f"PaymentMethod not found: {payment_method_id}")
        return self.config.payment_methods[payment_method_id].model_dump()

    @tool
    def update_payment_method(self, payment_method_id: str,
                               billing_details: Optional[Dict[str, Union[str, Dict, None]]] = None,
                               metadata: Optional[Dict[str, str]] = None,
                               allow_redisplay: Optional[str] = None) -> dict:
        """Updates a PaymentMethod. Card details cannot be changed after creation.

        Args:
            payment_method_id: The ID of the payment method to update.
            billing_details: New billing details.
            metadata: New metadata.
            allow_redisplay: New redisplay consent.

        Returns:
            Dictionary with the updated payment method.
        """
        self._increment_step()
        if payment_method_id not in self.config.payment_methods:
            raise ValueError(f"PaymentMethod not found: {payment_method_id}")
        pm = self.config.payment_methods[payment_method_id]

        if billing_details is not None:
            pm.billing_details = billing_details
        if metadata is not None:
            _validate_metadata(metadata)
            pm.metadata = metadata
        if allow_redisplay is not None:
            if allow_redisplay not in ("always", "limited", "unspecified"):
                raise ValueError("allow_redisplay must be one of: always, limited, unspecified")
            pm.allow_redisplay = allow_redisplay

        return pm.model_dump()

    @tool
    def attach_payment_method(self, payment_method_id: str, customer_id: str) -> dict:
        """Attaches a PaymentMethod to a Customer. Validates customer max limit (50).

        Args:
            payment_method_id: The ID of the payment method to attach.
            customer_id: The ID of the customer to attach to.

        Returns:
            Dictionary with the updated payment method.
        """
        self._increment_step()
        if payment_method_id not in self.config.payment_methods:
            raise ValueError(f"PaymentMethod not found: {payment_method_id}")
        if customer_id not in self.config.customers:
            raise ValueError(f"Customer not found: {customer_id}")
        cust = self.config.customers[customer_id]
        if cust.is_deleted:
            raise ValueError(f"Customer {customer_id} has been deleted")

        pm = self.config.payment_methods[payment_method_id]
        if pm.is_blocked:
            raise ValueError(f"PaymentMethod {payment_method_id} is blocked")

        # Count currently attached payment methods (excluding this one if already attached)
        attached_count = sum(1 for p in self.config.payment_methods.values()
                             if p.customer_id == customer_id and p.payment_method_id != payment_method_id)
        if attached_count >= MAX_PAYMENT_METHODS_PER_CUSTOMER:
            raise ValueError(f"Customer can have at most {MAX_PAYMENT_METHODS_PER_CUSTOMER} payment methods")

        pm.customer_id = customer_id
        return pm.model_dump()

    @tool
    def detach_payment_method(self, payment_method_id: str) -> dict:
        """Detaches a PaymentMethod from its Customer.

        Args:
            payment_method_id: The ID of the payment method to detach.

        Returns:
            Dictionary with the updated payment method.
        """
        self._increment_step()
        if payment_method_id not in self.config.payment_methods:
            raise ValueError(f"PaymentMethod not found: {payment_method_id}")
        pm = self.config.payment_methods[payment_method_id]
        pm.customer_id = None
        return pm.model_dump()

    @tool
    def list_payment_methods(self, customer_id: Optional[str] = None,
                              type: Optional[str] = None, limit: int = 10,
                              starting_after: Optional[str] = None) -> dict:
        """Lists PaymentMethods with pagination.

        Args:
            customer_id: Filter by customer ID.
            type: Filter by payment method type.
            limit: Number of items. 1-100.
            starting_after: Cursor for pagination.

        Returns:
            Dictionary with data and has_more flag.
        """
        self._increment_step()
        if limit < 1 or limit > 100:
            raise ValueError("limit must be between 1 and 100")

        methods = list(self.config.payment_methods.values())
        if customer_id:
            methods = [m for m in methods if m.customer_id == customer_id]
        if type:
            methods = [m for m in methods if m.type == type]

        methods.sort(key=lambda m: m.payment_method_id)

        if starting_after:
            idx = next((i for i, m in enumerate(methods) if m.payment_method_id == starting_after), -1)
            if idx >= 0:
                methods = methods[idx + 1:]

        methods = methods[:limit]
        has_more = len(methods) == limit

        return {"data": [m.model_dump() for m in methods], "has_more": has_more}

    # ======================================================================
    # TOOLS - Payment Intents
    # ======================================================================

    @tool
    def create_payment_intent(self, amount: int, currency: str = "usd",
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
                               idempotency_key: Optional[str] = None) -> dict:
        """Creates a PaymentIntent in requires_payment_method status.

        Args:
            amount: Amount to collect in cents. Min 50, max 99,999,999.
            currency: 3-letter ISO currency code. Must be supported.
            customer_id: Customer this payment is for. Must exist and not be deleted.
            payment_method_id: Payment method to charge. Must not be blocked.
            payment_method_types: Allowed types. At least 1 from valid types.
            capture_method: automatic or manual.
            confirmation_method: automatic or manual.
            setup_future_usage: on_session, off_session, or null.
            description: Description for receipts. Max 256 chars.
            statement_descriptor: Statement text. Max 22 chars, no < > ' " * , not all digits.
            statement_descriptor_suffix: Suffix for card charges. Same restrictions.
            receipt_email: Email for receipt. Max 800 chars, valid format.
            metadata: Key-value metadata.
            idempotency_key: Unique key for idempotency.

        Returns:
            Dictionary with the created PaymentIntent.
        """
        step = self._increment_step()

        # Idempotency
        if idempotency_key:
            params = locals().copy()
            params.pop("self")
            params.pop("idempotency_key")
            cached = self._check_idempotency(idempotency_key, params)
            if cached is not None:
                return cached

        # Validations
        self._validate_currency(currency)
        self._validate_amount_for_currency(amount, currency)

        if payment_method_types is None:
            payment_method_types = ["card"]
        if len(payment_method_types) < 1:
            raise ValueError("At least one payment_method_type is required")
        valid_types = {"card", "us_bank_account", "sepa_debit", "ideal"}
        for pmt in payment_method_types:
            if pmt not in valid_types:
                raise ValueError(f"Invalid payment method type: {pmt}. Valid: {', '.join(valid_types)}")

        if capture_method not in ("automatic", "manual"):
            raise ValueError("capture_method must be automatic or manual")
        if confirmation_method not in ("automatic", "manual"):
            raise ValueError("confirmation_method must be automatic or manual")

        if setup_future_usage is not None:
            if setup_future_usage not in ("on_session", "off_session"):
                raise ValueError("setup_future_usage must be on_session, off_session, or null")
            if customer_id is None:
                raise ValueError("setup_future_usage requires a customer_id")

        if customer_id is not None:
            if customer_id not in self.config.customers:
                raise ValueError(f"Customer not found: {customer_id}")
            if self.config.customers[customer_id].is_deleted:
                raise ValueError(f"Customer {customer_id} has been deleted")

        if payment_method_id is not None:
            if payment_method_id not in self.config.payment_methods:
                raise ValueError(f"PaymentMethod not found: {payment_method_id}")
            pm = self.config.payment_methods[payment_method_id]
            if pm.is_blocked:
                raise ValueError(f"PaymentMethod {payment_method_id} is blocked")

            # Check blocklist against customer
            if pm.card and pm.card.get("fingerprint"):
                fingerprint = str(pm.card["fingerprint"])
                if customer_id and customer_id in self.config.customers:
                    cust = self.config.customers[customer_id]
                    self._check_blocked(cust.email, fingerprint)
                else:
                    if fingerprint in self.config.blocked_fingerprints:
                        raise ValueError(f"Card fingerprint is blocklisted due to fraud")

        if len(description) > 256:
            raise ValueError("Description must be at most 256 characters")

        if statement_descriptor is not None and not _valid_statement_descriptor(statement_descriptor):
            raise ValueError("Invalid statement_descriptor")
        if statement_descriptor_suffix is not None and not _valid_statement_descriptor(statement_descriptor_suffix):
            raise ValueError("Invalid statement_descriptor_suffix")

        # Combined descriptor check for card charges
        if statement_descriptor and statement_descriptor_suffix:
            combined = statement_descriptor + statement_descriptor_suffix
            if len(combined) > 22:
                raise ValueError("Combined statement_descriptor and suffix must not exceed 22 characters")

        if receipt_email is not None and receipt_email != "":
            if len(receipt_email) > 800:
                raise ValueError("receipt_email must be at most 800 characters")
            if not _valid_email(receipt_email):
                raise ValueError(f"Invalid receipt_email format: {receipt_email}")

        if metadata is None:
            metadata = {}
        _validate_metadata(metadata)

        # Create PaymentIntent
        pi_id = _generate_id("pi_")
        pi = PaymentIntent(
            payment_intent_id=pi_id,
            amount=amount,
            amount_capturable=0,
            amount_received=0,
            currency=currency,
            customer_id=customer_id,
            description=description,
            metadata=metadata,
            payment_method_id=payment_method_id,
            payment_method_types=payment_method_types,
            capture_method=capture_method,
            confirmation_method=confirmation_method,
            setup_future_usage=setup_future_usage,
            statement_descriptor=statement_descriptor,
            statement_descriptor_suffix=statement_descriptor_suffix,
            receipt_email=receipt_email if receipt_email else None,
            status="requires_payment_method",
            created_at=step,
        )
        self.config.payment_intents[pi_id] = pi

        result = pi.model_dump()
        if idempotency_key:
            self._store_idempotency(idempotency_key, params, result)

        return result

    @tool
    def retrieve_payment_intent(self, payment_intent_id: str) -> dict:
        """Retrieves a PaymentIntent by ID.

        Args:
            payment_intent_id: The ID of the payment intent to retrieve.

        Returns:
            Dictionary with the PaymentIntent.
        """
        self._increment_step()
        if payment_intent_id not in self.config.payment_intents:
            raise ValueError(f"PaymentIntent not found: {payment_intent_id}")
        return self.config.payment_intents[payment_intent_id].model_dump()

    @tool
    def update_payment_intent(self, payment_intent_id: str, amount: Optional[int] = None,
                               description: Optional[str] = None,
                               metadata: Optional[Dict[str, str]] = None,
                               payment_method_id: Optional[str] = None,
                               payment_method_types: Optional[List[str]] = None,
                               capture_method: Optional[str] = None,
                               setup_future_usage: Optional[str] = None,
                               statement_descriptor: Optional[str] = None,
                               statement_descriptor_suffix: Optional[str] = None,
                               receipt_email: Optional[str] = None) -> dict:
        """Updates a PaymentIntent.

        Args:
            payment_intent_id: The ID of the payment intent to update.
            amount: New amount. Cannot increase in certain states.
            description: New description.
            metadata: New metadata.
            payment_method_id: New payment method.
            payment_method_types: New allowed types.
            capture_method: New capture method.
            setup_future_usage: New future usage setting.
            statement_descriptor: New statement descriptor.
            statement_descriptor_suffix: New suffix.
            receipt_email: New receipt email.

        Returns:
            Dictionary with the updated PaymentIntent.
        """
        self._increment_step()
        if payment_intent_id not in self.config.payment_intents:
            raise ValueError(f"PaymentIntent not found: {payment_intent_id}")
        pi = self.config.payment_intents[payment_intent_id]

        if pi.status in ("succeeded", "canceled", "processing"):
            raise ValueError(f"Cannot update PaymentIntent in {pi.status} status")

        if amount is not None:
            if pi.status in ("requires_capture",) and amount > pi.amount:
                raise ValueError("Cannot increase amount after payment has started processing")
            self._validate_amount_for_currency(amount, pi.currency)
            pi.amount = amount
            if pi.status == "requires_capture":
                captured_so_far = pi.amount_received
                pi.amount_capturable = amount - captured_so_far

        if description is not None:
            if len(description) > 256:
                raise ValueError("Description must be at most 256 characters")
            pi.description = description

        if metadata is not None:
            _validate_metadata(metadata)
            pi.metadata = metadata

        if payment_method_id is not None:
            if payment_method_id not in self.config.payment_methods:
                raise ValueError(f"PaymentMethod not found: {payment_method_id}")
            pm = self.config.payment_methods[payment_method_id]
            if pm.is_blocked:
                raise ValueError(f"PaymentMethod {payment_method_id} is blocked")
            pi.payment_method_id = payment_method_id

        if payment_method_types is not None:
            if len(payment_method_types) < 1:
                raise ValueError("At least one payment_method_type is required")
            valid_types = {"card", "us_bank_account", "sepa_debit", "ideal"}
            for pmt in payment_method_types:
                if pmt not in valid_types:
                    raise ValueError(f"Invalid payment method type: {pmt}")
            pi.payment_method_types = payment_method_types

        if capture_method is not None:
            if capture_method not in ("automatic", "manual"):
                raise ValueError("capture_method must be automatic or manual")
            pi.capture_method = capture_method

        if setup_future_usage is not None:
            if setup_future_usage not in ("on_session", "off_session", ""):
                raise ValueError("setup_future_usage must be on_session, off_session, or null")
            if setup_future_usage in ("on_session", "off_session") and pi.customer_id is None:
                raise ValueError("setup_future_usage requires a customer_id")
            pi.setup_future_usage = setup_future_usage if setup_future_usage else None

        if statement_descriptor is not None:
            if not _valid_statement_descriptor(statement_descriptor):
                raise ValueError("Invalid statement_descriptor")
            pi.statement_descriptor = statement_descriptor

        if statement_descriptor_suffix is not None:
            if not _valid_statement_descriptor(statement_descriptor_suffix):
                raise ValueError("Invalid statement_descriptor_suffix")
            pi.statement_descriptor_suffix = statement_descriptor_suffix

        # Combined descriptor check
        if pi.statement_descriptor and pi.statement_descriptor_suffix:
            combined = pi.statement_descriptor + pi.statement_descriptor_suffix
            if len(combined) > 22:
                raise ValueError("Combined statement_descriptor and suffix must not exceed 22 characters")

        if receipt_email is not None:
            if len(receipt_email) > 800:
                raise ValueError("receipt_email must be at most 800 characters")
            if receipt_email and not _valid_email(receipt_email):
                raise ValueError(f"Invalid receipt_email format: {receipt_email}")
            pi.receipt_email = receipt_email if receipt_email else None

        return pi.model_dump()

    @tool
    def confirm_payment_intent(self, payment_intent_id: str,
                                payment_method_id: Optional[str] = None,
                                receipt_email: Optional[str] = None,
                                return_url: Optional[str] = None,
                                setup_future_usage: Optional[str] = None,
                                off_session: bool = False,
                                error_on_requires_action: bool = False,
                                idempotency_key: Optional[str] = None) -> dict:
        """Confirms the PaymentIntent. Handles authentication and transitions.

        Args:
            payment_intent_id: The ID of the payment intent to confirm.
            payment_method_id: Override payment method. Must match customer on intent.
            receipt_email: Receipt email override.
            return_url: URL to return to after 3DS authentication.
            setup_future_usage: on_session or off_session.
            off_session: Set true for customer-not-present payments.
            error_on_requires_action: If true, fails with authentication_required.
            idempotency_key: Unique key for idempotency.

        Returns:
            Dictionary with the confirmed PaymentIntent.
        """
        step = self._increment_step()

        # Idempotency
        if idempotency_key:
            params = locals().copy()
            params.pop("self")
            params.pop("idempotency_key")
            cached = self._check_idempotency(idempotency_key, params)
            if cached is not None:
                return cached

        if payment_intent_id not in self.config.payment_intents:
            raise ValueError(f"PaymentIntent not found: {payment_intent_id}")
        pi = self.config.payment_intents[payment_intent_id]

        # Lock check
        if pi.is_locked:
            raise ValueError(f"PaymentIntent {payment_intent_id} is currently locked by another operation")
        pi.is_locked = True

        try:
            if pi.status != "requires_payment_method":
                raise ValueError(f"Cannot confirm PaymentIntent in {pi.status} status")

            # Validate customer still exists and is not deleted
            if pi.customer_id is not None:
                if pi.customer_id not in self.config.customers:
                    raise ValueError(f"Customer {pi.customer_id} not found")
                cust = self.config.customers[pi.customer_id]
                if cust.is_deleted:
                    raise ValueError(f"Customer {pi.customer_id} has been deleted")

            # Resolve payment method
            final_pm_id = payment_method_id or pi.payment_method_id
            if final_pm_id is None:
                raise ValueError("This PaymentIntent requires a payment method")

            if final_pm_id not in self.config.payment_methods:
                raise ValueError(f"PaymentMethod not found: {final_pm_id}")
            pm = self.config.payment_methods[final_pm_id]
            if pm.is_blocked:
                raise ValueError(f"PaymentMethod {final_pm_id} is blocked")

            # Check blocklist
            if pm.card and pm.card.get("fingerprint"):
                fingerprint = str(pm.card["fingerprint"])
                if fingerprint in self.config.blocked_fingerprints:
                    raise ValueError(f"Card fingerprint is blocklisted due to fraud")
                if pi.customer_id and pi.customer_id in self.config.customers:
                    cust = self.config.customers[pi.customer_id]
                    if cust.email in self.config.blocked_emails:
                        raise ValueError(f"Customer email '{cust.email}' is blocklisted")

            # Validate customer + payment method match
            if pi.customer_id and pm.customer_id and pm.customer_id != pi.customer_id:
                raise ValueError("PaymentMethod is attached to a different customer")

            # If payment_method_id is provided as override, update PI
            if payment_method_id:
                pi.payment_method_id = payment_method_id

            if receipt_email is not None:
                if len(receipt_email) > 800:
                    raise ValueError("receipt_email must be at most 800 characters")
                if receipt_email and not _valid_email(receipt_email):
                    raise ValueError(f"Invalid receipt_email format: {receipt_email}")
                pi.receipt_email = receipt_email if receipt_email else None

            if setup_future_usage is not None:
                if setup_future_usage not in ("on_session", "off_session"):
                    raise ValueError("setup_future_usage must be on_session or off_session")
                pi.setup_future_usage = setup_future_usage

            # Check if 3DS authentication is needed
            needs_3ds = False
            if off_session and pm.type == "card" and pm.card:
                three_d_secure = str(pm.card.get("three_d_secure", "not_supported"))
                if three_d_secure in ("required", "recommended"):
                    needs_3ds = True

            if needs_3ds:
                if error_on_requires_action:
                    pi.last_payment_error = {
                        "type": "authentication_required",
                        "code": "authentication_required",
                        "message": "This payment requires 3D Secure authentication.",
                        "payment_method": {"type": "card"},
                    }
                    # Stay in requires_payment_method
                    result = pi.model_dump()
                    if idempotency_key:
                        self._store_idempotency(idempotency_key, params, result)
                    return result
                else:
                    # Set to requires_action for 3DS
                    pi.status = "requires_action"
                    pi.next_action = {
                        "type": "redirect_to_url",
                        "client_secret": "cs_" + secrets.token_hex(16),
                        "redirect_to_url": return_url or "https://example.com/authenticate",
                    }
                    result = pi.model_dump()
                    if idempotency_key:
                        self._store_idempotency(idempotency_key, params, result)
                    return result

            # Process the confirmation
            if pi.capture_method == "manual":
                # Authorization only
                pi.status = "requires_capture"
                pi.amount_capturable = pi.amount
                pi.amount_received = 0
                pi.authorized_at = step
            else:
                # Automatic capture
                pi.status = "succeeded"
                pi.amount_capturable = 0
                pi.amount_received = pi.amount

                # Create charge
                charge_id = _generate_id("ch_")
                receipt_number = f"RC-{secrets.token_hex(6).upper()}"
                charge = Charge(
                    charge_id=charge_id,
                    payment_intent_id=pi.payment_intent_id,
                    amount=pi.amount,
                    amount_captured=pi.amount,
                    amount_refunded=0,
                    captured=True,
                    currency=pi.currency,
                    customer_id=pi.customer_id,
                    description=pi.description,
                    disputed=False,
                    fraud_details={},
                    metadata=pi.metadata,
                    outcome={
                        "network_status": "approved_by_network",
                        "reason": None,
                        "risk_level": "normal",
                        "risk_score": 0,
                        "seller_message": "Payment complete.",
                    },
                    paid=True,
                    payment_method_id=final_pm_id,
                    receipt_email=pi.receipt_email,
                    receipt_number=receipt_number,
                    refunded=False,
                    status="succeeded",
                    created_at=step,
                )
                self.config.charges[charge_id] = charge

                # Create exactly one balance transaction for the charge
                self._ensure_single_charge_balance_txn(charge, pi)

            result = pi.model_dump()
            if idempotency_key:
                self._store_idempotency(idempotency_key, params, result)
            return result

        finally:
            pi.is_locked = False

    @tool
    def capture_payment_intent(self, payment_intent_id: str,
                                amount_to_capture: Optional[int] = None,
                                idempotency_key: Optional[str] = None) -> dict:
        """Captures funds for a PaymentIntent in requires_capture status.

        Supports partial capture up to 10 times. Fails if 7-step authorization has expired.
        Only ONE BalanceTransaction is created per charge (on the first capture).

        Args:
            payment_intent_id: The ID of the payment intent to capture.
            amount_to_capture: Amount to capture in cents. If None, captures full amount_capturable.
            idempotency_key: Unique key for idempotency.

        Returns:
            Dictionary with the captured PaymentIntent.
        """
        step = self._increment_step()

        # Idempotency
        if idempotency_key:
            params = locals().copy()
            params.pop("self")
            params.pop("idempotency_key")
            cached = self._check_idempotency(idempotency_key, params)
            if cached is not None:
                return cached

        if payment_intent_id not in self.config.payment_intents:
            raise ValueError(f"PaymentIntent not found: {payment_intent_id}")
        pi = self.config.payment_intents[payment_intent_id]

        # Lock check
        if pi.is_locked:
            raise ValueError(f"PaymentIntent {payment_intent_id} is currently locked by another operation")
        pi.is_locked = True

        try:
            if pi.status != "requires_capture":
                raise ValueError(f"Cannot capture PaymentIntent in {pi.status} status. Must be requires_capture.")

            # Check authorization expiry
            if pi.authorized_at is not None:
                if step - pi.authorized_at > AUTHORIZATION_EXPIRY_STEPS:
                    pi.status = "canceled"
                    pi.cancellation_reason = "automatic"
                    raise ValueError("Authorization has expired. PaymentIntent has been canceled.")

            # Check capture count
            if pi.capture_count >= MAX_PARTIAL_CAPTURES:
                raise ValueError(f"Maximum of {MAX_PARTIAL_CAPTURES} partial captures reached")

            # Determine capture amount
            if amount_to_capture is None:
                capture_amount = pi.amount_capturable
            else:
                if amount_to_capture <= 0:
                    raise ValueError("amount_to_capture must be positive")
                if amount_to_capture > pi.amount_capturable:
                    raise ValueError(f"Cannot capture {amount_to_capture}, only {pi.amount_capturable} available")
                capture_amount = amount_to_capture

            if capture_amount <= 0:
                raise ValueError("Nothing to capture")

            # Update PI
            pi.amount_capturable -= capture_amount
            pi.amount_received += capture_amount
            pi.capture_count += 1

            # Find or create charge — balance transaction is created ONCE only
            charge = self._get_charge_for_pi(payment_intent_id)
            if charge is None:
                charge_id = _generate_id("ch_")
                receipt_number = f"RC-{secrets.token_hex(6).upper()}"
                charge = Charge(
                    charge_id=charge_id,
                    payment_intent_id=pi.payment_intent_id,
                    amount=pi.amount,
                    amount_captured=capture_amount,
                    amount_refunded=0,
                    captured=True,
                    currency=pi.currency,
                    customer_id=pi.customer_id,
                    description=pi.description,
                    disputed=False,
                    fraud_details={},
                    metadata=pi.metadata,
                    outcome={
                        "network_status": "approved_by_network",
                        "reason": None,
                        "risk_level": "normal",
                        "risk_score": 0,
                        "seller_message": "Payment complete.",
                    },
                    paid=True,
                    payment_method_id=pi.payment_method_id or "",
                    receipt_email=pi.receipt_email,
                    receipt_number=receipt_number,
                    refunded=False,
                    status="succeeded",
                    created_at=step,
                )
                self.config.charges[charge_id] = charge
                # First capture → create the single BalanceTransaction for this charge
                self._ensure_single_charge_balance_txn(charge, pi)
            else:
                charge.amount_captured += capture_amount
                if charge.amount_captured >= charge.amount:
                    charge.captured = True
                # No additional BalanceTransaction for partial captures —
                # the original one already accounts for the total captured amount.

            # Update status if fully captured
            if pi.amount_capturable <= 0:
                pi.status = "succeeded"

            result = pi.model_dump()
            if idempotency_key:
                self._store_idempotency(idempotency_key, params, result)
            return result

        finally:
            pi.is_locked = False

    @tool
    def cancel_payment_intent(self, payment_intent_id: str,
                               cancellation_reason: Optional[str] = None,
                               idempotency_key: Optional[str] = None) -> dict:
        """Cancels a PaymentIntent.

        Only if status is not succeeded, processing, or already canceled.

        Args:
            payment_intent_id: The ID of the payment intent to cancel.
            cancellation_reason: duplicate, fraudulent, requested_by_customer, or abandoned.
            idempotency_key: Unique key for idempotency.

        Returns:
            Dictionary with the canceled PaymentIntent.
        """
        self._increment_step()

        if idempotency_key:
            params = locals().copy()
            params.pop("self")
            params.pop("idempotency_key")
            cached = self._check_idempotency(idempotency_key, params)
            if cached is not None:
                return cached

        if payment_intent_id not in self.config.payment_intents:
            raise ValueError(f"PaymentIntent not found: {payment_intent_id}")
        pi = self.config.payment_intents[payment_intent_id]

        if pi.status in ("succeeded", "processing", "canceled"):
            raise ValueError(f"Cannot cancel PaymentIntent in {pi.status} status")

        valid_reasons = {"duplicate", "fraudulent", "requested_by_customer", "abandoned"}
        if cancellation_reason is not None and cancellation_reason not in valid_reasons:
            raise ValueError(f"cancellation_reason must be one of: {', '.join(valid_reasons)}")

        pi.status = "canceled"
        pi.cancellation_reason = cancellation_reason or "abandoned"

        result = pi.model_dump()
        if idempotency_key:
            self._store_idempotency(idempotency_key, params, result)
        return result

    @tool
    def list_payment_intents(self, customer_id: Optional[str] = None,
                              limit: int = 10, starting_after: Optional[str] = None,
                              ending_before: Optional[str] = None) -> dict:
        """Lists PaymentIntents with pagination.

        Args:
            customer_id: Filter by customer ID.
            limit: Number of items. 1-100.
            starting_after: Cursor for pagination.
            ending_before: Cursor for pagination.

        Returns:
            Dictionary with data and has_more flag.
        """
        self._increment_step()
        if limit < 1 or limit > 100:
            raise ValueError("limit must be between 1 and 100")

        pis = list(self.config.payment_intents.values())
        if customer_id:
            pis = [p for p in pis if p.customer_id == customer_id]

        pis.sort(key=lambda p: p.payment_intent_id)

        if starting_after:
            idx = next((i for i, p in enumerate(pis) if p.payment_intent_id == starting_after), -1)
            if idx >= 0:
                pis = pis[idx + 1:]
        elif ending_before:
            idx = next((i for i, p in enumerate(pis) if p.payment_intent_id == ending_before), -1)
            if idx >= 0:
                pis = pis[:idx]

        pis = pis[:limit]
        has_more = len(pis) == limit

        return {"data": [p.model_dump() for p in pis], "has_more": has_more}

    # ======================================================================
    # TOOLS - Refunds
    # ======================================================================

    @tool
    def create_refund(self, charge_id: Optional[str] = None,
                       payment_intent_id: Optional[str] = None,
                       amount: Optional[int] = None,
                       reason: Optional[str] = None,
                       metadata: Optional[Dict[str, str]] = None,
                       idempotency_key: Optional[str] = None) -> dict:
        """Creates a refund against a charge.

        Validates charge is captured, not disputed, and refund is within remaining amount.
        A refund with reason=fraudulent will blocklist the card fingerprint and customer email.

        Args:
            charge_id: Charge to refund. Mutually exclusive with payment_intent_id.
            payment_intent_id: PaymentIntent to refund. Mutually exclusive with charge_id.
            amount: Amount in cents. If None, refunds full remaining unrefunded amount.
            reason: duplicate, fraudulent, or requested_by_customer.
            metadata: Key-value metadata.
            idempotency_key: Unique key for idempotency.

        Returns:
            Dictionary with the created Refund.
        """
        step = self._increment_step()

        if idempotency_key:
            params = locals().copy()
            params.pop("self")
            params.pop("idempotency_key")
            cached = self._check_idempotency(idempotency_key, params)
            if cached is not None:
                return cached

        if charge_id and payment_intent_id:
            raise ValueError("charge_id and payment_intent_id are mutually exclusive")
        if not charge_id and not payment_intent_id:
            raise ValueError("Either charge_id or payment_intent_id is required")

        # Resolve charge
        resolved_charge: Optional[Charge] = None
        if charge_id:
            if charge_id not in self.config.charges:
                raise ValueError(f"Charge not found: {charge_id}")
            resolved_charge = self.config.charges[charge_id]
        else:
            if payment_intent_id not in self.config.payment_intents:
                raise ValueError(f"PaymentIntent not found: {payment_intent_id}")
            resolved_charge = self._get_charge_for_pi(payment_intent_id)
            if resolved_charge is None:
                raise ValueError(f"No charge found for PaymentIntent {payment_intent_id}")

        # Validate charge is captured
        if not resolved_charge.captured:
            raise ValueError("Cannot refund an uncaptured charge")

        # Check if charge is fully refunded
        if resolved_charge.amount_refunded >= resolved_charge.amount_captured:
            raise ValueError("Charge has already been fully refunded")

        # Check for active dispute
        active_dispute = self._get_active_dispute_for_charge(resolved_charge.charge_id)
        if active_dispute is not None:
            raise ValueError("Cannot refund a charge with an active dispute")

        # Determine refund amount
        remaining = resolved_charge.amount_captured - resolved_charge.amount_refunded
        refund_amount = amount if amount is not None else remaining
        if refund_amount <= 0:
            raise ValueError("Refund amount must be positive")
        if refund_amount > remaining:
            raise ValueError(f"Refund amount {refund_amount} exceeds remaining unrefunded amount {remaining}")

        if metadata is None:
            metadata = {}
        _validate_metadata(metadata)

        valid_reasons = {"duplicate", "fraudulent", "requested_by_customer", "expired_uncaptured_charge"}
        if reason is not None and reason not in valid_reasons:
            raise ValueError(f"reason must be one of: {', '.join(valid_reasons)}")

        # Currency must match charge
        refund_currency = resolved_charge.currency

        # Create refund
        refund_id = _generate_id("re_")
        refund = Refund(
            refund_id=refund_id,
            charge_id=resolved_charge.charge_id,
            payment_intent_id=resolved_charge.payment_intent_id,
            amount=refund_amount,
            currency=refund_currency,
            description="",
            metadata=metadata,
            reason=reason,
            status="succeeded",  # Immediate settlement in this simplified model
            created_at=step,
        )
        self.config.refunds[refund_id] = refund

        # Update charge
        resolved_charge.amount_refunded += refund_amount
        if resolved_charge.amount_refunded >= resolved_charge.amount_captured:
            resolved_charge.refunded = True

        # Update PaymentIntent amount_received (reflects captured minus refunded)
        pi_id = resolved_charge.payment_intent_id
        if pi_id in self.config.payment_intents:
            pi = self.config.payment_intents[pi_id]
            pi.amount_received = resolved_charge.amount_captured - resolved_charge.amount_refunded

        # Create exactly one balance transaction for this refund
        if not refund.balance_transaction_created:
            self._create_balance_transaction(
                amount=-refund_amount,
                currency=refund_currency,
                source_id=refund_id,
                source_type="refund",
                txn_type="refund",
                description=f"Refund for {resolved_charge.description or 'charge'}",
                status="available",
                fee=0,
            )
            refund.balance_transaction_created = True

        # Handle fraudulent reason - blocklist
        if reason == "fraudulent":
            pm_id = resolved_charge.payment_method_id
            if pm_id in self.config.payment_methods:
                pm = self.config.payment_methods[pm_id]
                pm.is_blocked = True
                if pm.card and pm.card.get("fingerprint"):
                    self.config.blocked_fingerprints.add(str(pm.card["fingerprint"]))
            # Block customer email
            if resolved_charge.customer_id and resolved_charge.customer_id in self.config.customers:
                cust = self.config.customers[resolved_charge.customer_id]
                if cust.email:
                    self.config.blocked_emails.add(cust.email)

        result = refund.model_dump()
        if idempotency_key:
            self._store_idempotency(idempotency_key, params, result)
        return result

    @tool
    def retrieve_refund(self, refund_id: str) -> dict:
        """Retrieves a Refund by ID.

        Args:
            refund_id: The ID of the refund to retrieve.

        Returns:
            Dictionary with the Refund.
        """
        self._increment_step()
        if refund_id not in self.config.refunds:
            raise ValueError(f"Refund not found: {refund_id}")
        return self.config.refunds[refund_id].model_dump()

    @tool
    def update_refund(self, refund_id: str, metadata: Optional[Dict[str, str]] = None) -> dict:
        """Updates a Refund's metadata only.

        Args:
            refund_id: The ID of the refund to update.
            metadata: New metadata.

        Returns:
            Dictionary with the updated Refund.
        """
        self._increment_step()
        if refund_id not in self.config.refunds:
            raise ValueError(f"Refund not found: {refund_id}")
        refund = self.config.refunds[refund_id]
        if metadata is not None:
            _validate_metadata(metadata)
            refund.metadata = metadata
        return refund.model_dump()

    @tool
    def cancel_refund(self, refund_id: str) -> dict:
        """Cancels a pending refund. Only works while refund is pending.

        Args:
            refund_id: The ID of the refund to cancel.

        Returns:
            Dictionary with the canceled Refund.
        """
        self._increment_step()
        if refund_id not in self.config.refunds:
            raise ValueError(f"Refund not found: {refund_id}")
        refund = self.config.refunds[refund_id]
        if refund.status != "pending":
            raise ValueError(f"Cannot cancel refund in {refund.status} status. Only pending refunds can be canceled.")

        refund.status = "canceled"

        # Restore charge's refunded amount
        if refund.charge_id in self.config.charges:
            charge = self.config.charges[refund.charge_id]
            charge.amount_refunded -= refund.amount
            if charge.amount_refunded < charge.amount_captured:
                charge.refunded = False

        return refund.model_dump()

    @tool
    def list_refunds(self, charge_id: Optional[str] = None,
                      payment_intent_id: Optional[str] = None,
                      limit: int = 10,
                      starting_after: Optional[str] = None) -> dict:
        """Lists Refunds with pagination.

        Args:
            charge_id: Filter by charge ID.
            payment_intent_id: Filter by payment intent ID.
            limit: Number of items. 1-100.
            starting_after: Cursor for pagination.

        Returns:
            Dictionary with data and has_more flag.
        """
        self._increment_step()
        if limit < 1 or limit > 100:
            raise ValueError("limit must be between 1 and 100")

        refunds = list(self.config.refunds.values())
        if charge_id:
            refunds = [r for r in refunds if r.charge_id == charge_id]
        if payment_intent_id:
            refunds = [r for r in refunds if r.payment_intent_id == payment_intent_id]

        refunds.sort(key=lambda r: r.refund_id)

        if starting_after:
            idx = next((i for i, r in enumerate(refunds) if r.refund_id == starting_after), -1)
            if idx >= 0:
                refunds = refunds[idx + 1:]

        refunds = refunds[:limit]
        has_more = len(refunds) == limit

        return {"data": [r.model_dump() for r in refunds], "has_more": has_more}

    # ======================================================================
    # TOOLS - Disputes
    # ======================================================================

    @tool
    def retrieve_dispute(self, dispute_id: str) -> dict:
        """Retrieves a Dispute by ID.

        Args:
            dispute_id: The ID of the dispute to retrieve.

        Returns:
            Dictionary with the Dispute.
        """
        self._increment_step()
        if dispute_id not in self.config.disputes:
            raise ValueError(f"Dispute not found: {dispute_id}")
        return self.config.disputes[dispute_id].model_dump()

    @tool
    def update_dispute(self, dispute_id: str, evidence: Optional[Dict[str, str]] = None,
                        metadata: Optional[Dict[str, str]] = None,
                        submit: bool = False) -> dict:
        """Updates evidence or metadata on a dispute. Submit evidence to the issuer for review.

        Args:
            dispute_id: The ID of the dispute to update.
            evidence: Evidence fields. Replaces existing. Combined 150,000 char limit.
            metadata: New metadata.
            submit: If true, submits evidence immediately to issuer. Transition to under_review.

        Returns:
            Dictionary with the updated Dispute.
        """
        self._increment_step()
        if dispute_id not in self.config.disputes:
            raise ValueError(f"Dispute not found: {dispute_id}")
        dispute = self.config.disputes[dispute_id]

        if dispute.status in ("won", "lost", "prevented", "warning_closed"):
            raise ValueError(f"Cannot update dispute in {dispute.status} status")

        # Check if past due
        due_by = dispute.evidence_details.get("due_by", 0)
        if due_by > 0 and self.config.current_step > due_by:
            dispute.status = "lost"
            dispute.evidence_details["past_due"] = True
            raise ValueError("Evidence deadline has passed. Dispute has been lost.")

        if evidence is not None:
            total_evidence_chars = sum(len(v) for v in evidence.values() if isinstance(v, str))
            if total_evidence_chars > 150000:
                raise ValueError(f"Combined evidence fields exceed 150,000 characters (got {total_evidence_chars})")
            dispute.evidence = evidence

        if metadata is not None:
            _validate_metadata(metadata)
            dispute.metadata = metadata

        if submit:
            dispute.evidence_details["has_evidence"] = True
            dispute.evidence_details["submission_count"] += 1
            dispute.status = "under_review"

        return dispute.model_dump()

    @tool
    def close_dispute(self, dispute_id: str) -> dict:
        """Accepts the dispute. Forgoes evidence submission. Status becomes lost.

        Args:
            dispute_id: The ID of the dispute to close.

        Returns:
            Dictionary with the updated Dispute.
        """
        self._increment_step()
        if dispute_id not in self.config.disputes:
            raise ValueError(f"Dispute not found: {dispute_id}")
        dispute = self.config.disputes[dispute_id]

        if dispute.status in ("won", "lost", "prevented", "warning_closed"):
            raise ValueError(f"Cannot close dispute in {dispute.status} status")

        dispute.status = "lost"
        return dispute.model_dump()

    @tool
    def list_disputes(self, limit: int = 10, starting_after: Optional[str] = None,
                       ending_before: Optional[str] = None) -> dict:
        """Lists Disputes with pagination.

        Args:
            limit: Number of items. 1-100.
            starting_after: Cursor for pagination.
            ending_before: Cursor for pagination.

        Returns:
            Dictionary with data and has_more flag.
        """
        self._increment_step()
        if limit < 1 or limit > 100:
            raise ValueError("limit must be between 1 and 100")

        disputes = list(self.config.disputes.values())
        disputes.sort(key=lambda d: d.dispute_id)

        if starting_after:
            idx = next((i for i, d in enumerate(disputes) if d.dispute_id == starting_after), -1)
            if idx >= 0:
                disputes = disputes[idx + 1:]
        elif ending_before:
            idx = next((i for i, d in enumerate(disputes) if d.dispute_id == ending_before), -1)
            if idx >= 0:
                disputes = disputes[:idx]

        disputes = disputes[:limit]
        has_more = len(disputes) == limit

        return {"data": [d.model_dump() for d in disputes], "has_more": has_more}

    # ======================================================================
    # TOOLS - Balance
    # ======================================================================

    @tool
    def retrieve_balance(self) -> dict:
        """Retrieves the account balance, showing available and pending funds per currency.

        Returns:
            Dictionary with the Balance object.
        """
        self._increment_step()
        # Sync all known currencies to the model
        for currency in list(self.config.internal_balances.keys()):
            self._sync_balance_model(currency)
        return self.config.balance.model_dump()

    @tool
    def list_balance_transactions(self, payout_id: Optional[str] = None,
                                   limit: int = 10,
                                   starting_after: Optional[str] = None,
                                   ending_before: Optional[str] = None,
                                   type: Optional[str] = None) -> dict:
        """Lists BalanceTransactions with pagination.

        Args:
            payout_id: Filter by payout ID.
            limit: Number of items. 1-100.
            starting_after: Cursor for pagination.
            ending_before: Cursor for pagination.
            type: Filter by transaction type.

        Returns:
            Dictionary with data and has_more flag.
        """
        self._increment_step()
        if limit < 1 or limit > 100:
            raise ValueError("limit must be between 1 and 100")

        txs = list(self.config.balance_transactions.values())
        if type:
            txs = [t for t in txs if t.type == type]

        txs.sort(key=lambda t: t.balance_transaction_id)

        if starting_after:
            idx = next((i for i, t in enumerate(txs) if t.balance_transaction_id == starting_after), -1)
            if idx >= 0:
                txs = txs[idx + 1:]
        elif ending_before:
            idx = next((i for i, t in enumerate(txs) if t.balance_transaction_id == ending_before), -1)
            if idx >= 0:
                txs = txs[:idx]

        txs = txs[:limit]
        has_more = len(txs) == limit

        return {"data": [t.model_dump() for t in txs], "has_more": has_more}


TOOL_CLASS = PaymentGateway
