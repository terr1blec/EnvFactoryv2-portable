
from typing import Dict, List, Optional, Any
from pydantic import BaseModel, Field, model_validator
from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

class Customer(BaseModel):
    """A customer object."""
    id: str = Field(..., description="Unique identifier (prefix: cus_)")
    name: str = Field(default="", max_length=256, description="Full name or business name (max 256 chars)")
    email: str = Field(default="", max_length=512, description="Email address (max 512 chars)")
    phone: str = Field(default="", max_length=20, description="Phone number (max 20 chars)")
    description: str = Field(default="", description="Arbitrary description")
    balance: int = Field(default=0, description="Credit balance (positive = credit owed to customer)")
    currency: str = Field(default="usd", description="Default ISO 4217 currency code")
    created: str = Field(default="", description="Timestamp when created")
    metadata: Dict[str, str] = Field(default={}, description="Key-value pairs (max 50 keys)")


class PaymentMethod(BaseModel):
    """A payment method object."""
    id: str = Field(..., description="Unique identifier (prefix: pm_)")
    type: str = Field(default="card", description="Type: card, us_bank_account, sepa_debit")
    customer_id: Optional[str] = Field(default=None, description="Customer this is attached to (nullable)")
    billing_details: Dict[str, Any] = Field(default={}, description="Billing name, email, phone, address")
    card: Dict[str, Any] = Field(default={}, description="Card details: brand, last4, exp_month, exp_year, funding, country")
    created: str = Field(default="", description="Timestamp when created")
    metadata: Dict[str, str] = Field(default={}, description="Key-value pairs")


class PaymentIntent(BaseModel):
    """A payment intent object."""
    id: str = Field(..., description="Unique identifier (prefix: pi_)")
    amount: int = Field(..., ge=0, description="Amount in smallest currency unit")
    amount_capturable: int = Field(default=0, ge=0, description="Amount still available to capture")
    amount_received: int = Field(default=0, ge=0, description="Amount successfully captured")
    currency: str = Field(default="usd", description="ISO 4217 currency code")
    customer_id: Optional[str] = Field(default=None, description="Customer this belongs to (nullable)")
    payment_method_id: Optional[str] = Field(default=None, description="Payment method used (nullable)")
    capture_method: str = Field(default="automatic", description="automatic or manual")
    confirmation_method: str = Field(default="automatic", description="automatic or manual")
    status: str = Field(default="requires_payment_method", description="Current lifecycle status")
    description: Optional[str] = Field(default=None, description="Description for the payment")
    receipt_email: Optional[str] = Field(default=None, description="Email to send receipt to")
    statement_descriptor: Optional[str] = Field(default=None, max_length=22, description="Text on customer statement (max 22 chars)")
    setup_future_usage: Optional[str] = Field(default=None, description="on_session or off_session (nullable)")
    shipping: Optional[Dict[str, Any]] = Field(default=None, description="Shipping information")
    canceled_at: Optional[str] = Field(default=None, description="Timestamp when canceled (nullable)")
    cancellation_reason: Optional[str] = Field(default=None, description="duplicate, fraudulent, requested_by_customer, abandoned")
    last_payment_error: Optional[Dict[str, Any]] = Field(default=None, description="Error details from last failed confirmation")
    latest_charge_id: Optional[str] = Field(default=None, description="Most recent charge ID (nullable)")
    created: str = Field(default="", description="Timestamp when created")
    metadata: Dict[str, str] = Field(default={}, description="Key-value pairs")
    # Internal tracking
    confirmation_retries: int = Field(default=0, ge=0, description="Number of confirmation retries attempted")


class Charge(BaseModel):
    """A charge object."""
    id: str = Field(..., description="Unique identifier (prefix: ch_)")
    amount: int = Field(..., ge=0, description="Original amount in smallest currency unit")
    amount_captured: int = Field(default=0, ge=0, description="Amount actually captured")
    amount_refunded: int = Field(default=0, ge=0, description="Amount refunded so far")
    currency: str = Field(default="usd", description="ISO 4217 currency code")
    customer_id: Optional[str] = Field(default=None, description="Customer charged (nullable)")
    payment_intent_id: Optional[str] = Field(default=None, description="PaymentIntent that created this charge (nullable)")
    payment_method_id: Optional[str] = Field(default=None, description="Payment method used")
    status: str = Field(default="succeeded", description="succeeded, pending, or failed")
    captured: bool = Field(default=True, description="Whether funds were captured")
    paid: bool = Field(default=True, description="Whether payment was paid")
    refunded: bool = Field(default=False, description="Whether fully refunded")
    disputed: bool = Field(default=False, description="Whether disputed")
    failure_code: Optional[str] = Field(default=None, description="Error code if failed (nullable)")
    failure_message: Optional[str] = Field(default=None, description="Error message if failed (nullable)")
    outcome: Dict[str, Any] = Field(default={}, description="Outcome type and details")
    billing_details: Dict[str, Any] = Field(default={}, description="Billing info at time of transaction")
    created: str = Field(default="", description="Timestamp when created")
    metadata: Dict[str, str] = Field(default={}, description="Key-value pairs")


class Refund(BaseModel):
    """A refund object."""
    id: str = Field(..., description="Unique identifier (prefix: re_)")
    amount: int = Field(..., ge=0, description="Amount refunded in smallest currency unit")
    currency: str = Field(default="usd", description="ISO 4217 currency code")
    charge_id: Optional[str] = Field(default=None, description="Charge being refunded (nullable)")
    payment_intent_id: Optional[str] = Field(default=None, description="PaymentIntent being refunded (nullable)")
    status: str = Field(default="succeeded", description="pending, requires_action, succeeded, failed, canceled")
    reason: Optional[str] = Field(default=None, description="duplicate, fraudulent, requested_by_customer (nullable)")
    failure_reason: Optional[str] = Field(default=None, description="Why refund failed (nullable)")
    created: str = Field(default="", description="Timestamp when created")
    metadata: Dict[str, str] = Field(default={}, description="Key-value pairs")


class Dispute(BaseModel):
    """A dispute object."""
    id: str = Field(..., description="Unique identifier (prefix: du_)")
    amount: int = Field(..., ge=0, description="Disputed amount")
    currency: str = Field(default="usd", description="ISO 4217 currency code")
    charge_id: str = Field(..., description="Charge being disputed")
    payment_intent_id: Optional[str] = Field(default=None, description="PaymentIntent being disputed (nullable)")
    status: str = Field(default="needs_response", description="Current dispute lifecycle status")
    reason: str = Field(default="fraudulent", description="Reason for dispute")
    evidence: Dict[str, Any] = Field(default={}, description="Evidence submitted (e.g., customer_name, product_description)")
    evidence_details: Dict[str, Any] = Field(default={}, description="Contains due_by, has_evidence, past_due, submission_count")
    is_charge_refundable: bool = Field(default=False, description="Whether charge can still be refunded")
    created: str = Field(default="", description="Timestamp when created")
    metadata: Dict[str, str] = Field(default={}, description="Key-value pairs")


class PaymentScenario(BaseModel):
    """Top-level scenario model holding the full payment processing state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current time as an ISO-8601 string")
    customers: Dict[str, Customer] = Field(default={}, description="Customers keyed by ID")
    payment_methods: Dict[str, PaymentMethod] = Field(default={}, description="Payment methods keyed by ID")
    payment_intents: Dict[str, PaymentIntent] = Field(default={}, description="Payment intents keyed by ID")
    charges: Dict[str, Charge] = Field(default={}, description="Charges keyed by ID")
    refunds: Dict[str, Refund] = Field(default={}, description="Refunds keyed by ID")
    disputes: Dict[str, Dispute] = Field(default={}, description="Disputes keyed by ID")
    customer_counter: int = Field(default=0, ge=0, description="Auto-increment counter for customer IDs")
    pm_counter: int = Field(default=0, ge=0, description="Auto-increment counter for payment method IDs")
    pi_counter: int = Field(default=0, ge=0, description="Auto-increment counter for payment intent IDs")
    ch_counter: int = Field(default=0, ge=0, description="Auto-increment counter for charge IDs")
    re_counter: int = Field(default=0, ge=0, description="Auto-increment counter for refund IDs")
    du_counter: int = Field(default=0, ge=0, description="Auto-increment counter for dispute IDs")


DATABASE_SCHEMA = [Customer, PaymentMethod, PaymentIntent, Charge, Refund, Dispute, PaymentScenario]


# ---------------------------------------------------------------------------
# Test card table
# ---------------------------------------------------------------------------
# Maps card number -> (brand, funding, country, behavior)
# behavior: "success", "decline", "3ds", "expired_card", "processing_error", "fraud"
TEST_CARDS = {
    "4242424242424242": ("visa", "credit", "US", "success"),
    "4000056655665556": ("visa", "debit", "US", "success"),
    "5555555555554444": ("mastercard", "credit", "US", "success"),
    "5200828282828210": ("mastercard", "debit", "US", "success"),
    "5105105105105100": ("mastercard", "credit", "US", "success"),
    "378282246310005":  ("amex", "credit", "US", "success"),
    "371449635398431":  ("amex", "credit", "US", "success"),
    "6011111111111117": ("discover", "credit", "US", "success"),
    "6011000990139424": ("discover", "credit", "US", "success"),
    "30569309025904":   ("diners", "credit", "US", "success"),
    "3566002020360505": ("jcb", "credit", "JP", "success"),
    "6200000000000005": ("unionpay", "credit", "CN", "success"),
    "4000000000003220": ("visa", "credit", "US", "3ds"),
    "4000000000000002": ("visa", "credit", "US", "decline"),
    "4000000000000069": ("visa", "credit", "US", "expired_card"),
    "4000000000000119": ("visa", "credit", "US", "processing_error"),
    "4000000000000127": ("visa", "credit", "US", "success"),
    "4000000000000259": ("visa", "credit", "US", "fraud"),
    "4000000000002685": ("visa", "credit", "US", "decline_after_capture"),
}


def _card_lookup(number: str) -> Optional[tuple]:
    """Look up card info by number.  Strip any spaces or dashes."""
    clean = number.replace(" ", "").replace("-", "")
    return TEST_CARDS.get(clean)


def _get_card_brand(number: str) -> str:
    """Infer card brand from first digits if not in test table."""
    clean = number.replace(" ", "").replace("-", "")
    info = _card_lookup(clean)
    if info:
        return info[0]
    # Fallback heuristics
    if clean.startswith("4"):
        return "visa"
    elif clean.startswith("5"):
        return "mastercard"
    elif clean.startswith("34") or clean.startswith("37"):
        return "amex"
    elif clean.startswith("60") or clean.startswith("65"):
        return "discover"
    elif clean.startswith("300") or clean.startswith("30") or clean.startswith("36") or clean.startswith("38") or clean.startswith("39"):
        return "diners"
    elif clean.startswith("35"):
        return "jcb"
    elif clean.startswith("62") or clean.startswith("81"):
        return "unionpay"
    return "unknown"


def _get_card_last4(number: str) -> str:
    clean = number.replace(" ", "").replace("-", "")
    return clean[-4:]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class PaymentProcessing:
    """A simulated Stripe-like payment gateway."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = PaymentScenario(**config)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _now(self) -> str:
        return self.config.current_time

    def _next_customer_id(self) -> str:
        self.config.customer_counter += 1
        return f"cus_{self.config.customer_counter:04d}"

    def _next_pm_id(self) -> str:
        self.config.pm_counter += 1
        return f"pm_{self.config.pm_counter:04d}"

    def _next_pi_id(self) -> str:
        self.config.pi_counter += 1
        return f"pi_{self.config.pi_counter:04d}"

    def _next_ch_id(self) -> str:
        self.config.ch_counter += 1
        return f"ch_{self.config.ch_counter:04d}"

    def _next_re_id(self) -> str:
        self.config.re_counter += 1
        return f"re_{self.config.re_counter:04d}"

    def _next_du_id(self) -> str:
        self.config.du_counter += 1
        return f"du_{self.config.du_counter:04d}"

    def _get_customer(self, customer_id: str) -> Customer:
        if customer_id not in self.config.customers:
            raise ValueError(f"Customer '{customer_id}' not found")
        return self.config.customers[customer_id]

    def _get_payment_method(self, pm_id: str) -> PaymentMethod:
        if pm_id not in self.config.payment_methods:
            raise ValueError(f"PaymentMethod '{pm_id}' not found")
        return self.config.payment_methods[pm_id]

    def _get_payment_intent(self, pi_id: str) -> PaymentIntent:
        if pi_id not in self.config.payment_intents:
            raise ValueError(f"PaymentIntent '{pi_id}' not found")
        return self.config.payment_intents[pi_id]

    def _get_charge(self, ch_id: str) -> Charge:
        if ch_id not in self.config.charges:
            raise ValueError(f"Charge '{ch_id}' not found")
        return self.config.charges[ch_id]

    def _get_dispute(self, du_id: str) -> Dispute:
        if du_id not in self.config.disputes:
            raise ValueError(f"Dispute '{du_id}' not found")
        return self.config.disputes[du_id]

    def _create_charge_for_intent(self, pi: PaymentIntent) -> str:
        """Create (or re-create) a charge for a PaymentIntent.  Returns the charge ID."""
        ch_id = self._next_ch_id()
        charge = Charge(
            id=ch_id,
            amount=pi.amount,
            amount_captured=0,
            amount_refunded=0,
            currency=pi.currency,
            customer_id=pi.customer_id,
            payment_intent_id=pi.id,
            payment_method_id=pi.payment_method_id,
            status="succeeded",
            captured=(pi.capture_method == "automatic"),
            paid=True,
            refunded=False,
            disputed=False,
            outcome={"type": "authorized", "network_status": "approved_by_network", "risk_level": "normal"},
            billing_details={},
            created=self._now(),
            metadata={},
        )
        # Copy billing_details from payment method if available
        if pi.payment_method_id and pi.payment_method_id in self.config.payment_methods:
            pm = self.config.payment_methods[pi.payment_method_id]
            charge.billing_details = dict(pm.billing_details)

        # Check card behavior for fraud -> auto dispute
        if pi.payment_method_id and pi.payment_method_id in self.config.payment_methods:
            pm = self.config.payment_methods[pi.payment_method_id]
            card = pm.card
            if _card_lookup(card.get("last4", "")) is None:
                pass  # Can't easily look up by last4 alone
            # We stored the original number in metadata? Actually let's store it in PM metadata
            card_number = pm.metadata.get("_test_card_number", "")
            info = _card_lookup(card_number)
            if info and info[3] == "fraud":
                charge.disputed = True
                charge.outcome = {"type": "fraud", "network_status": "approved_by_network", "risk_level": "elevated"}
                # Auto-create dispute
                self._create_dispute_for_charge(charge, pi)

        self.config.charges[ch_id] = charge
        pi.latest_charge_id = ch_id
        return ch_id

    def _create_dispute_for_charge(self, charge: Charge, pi: PaymentIntent):
        """Create a dispute for a charge."""
        du_id = self._next_du_id()
        dispute = Dispute(
            id=du_id,
            amount=charge.amount,
            currency=charge.currency,
            charge_id=charge.id,
            payment_intent_id=pi.id,
            status="needs_response",
            reason="fraudulent",
            evidence={},
            evidence_details={
                "due_by": "2024-02-15T00:00:00Z",
                "has_evidence": False,
                "past_due": False,
                "submission_count": 0,
            },
            is_charge_refundable=True,
            created=self._now(),
            metadata={},
        )
        self.config.disputes[du_id] = dispute

    def _handle_card_behavior(self, pi: PaymentIntent, pm: PaymentMethod) -> Optional[Dict[str, Any]]:
        """
        Evaluate card behavior during confirmation.
        Returns an error dict if the card should be declined / 3DS / etc, or None if success.
        """
        card_number = pm.metadata.get("_test_card_number", "")
        info = _card_lookup(card_number)
        if info is None:
            return None  # Unknown card -> proceed

        behavior = info[3]

        if behavior == "decline":
            return {
                "type": "card_error",
                "code": "card_declined",
                "message": "Your card was declined.",
                "decline_code": "generic_decline",
            }
        elif behavior == "expired_card":
            return {
                "type": "card_error",
                "code": "expired_card",
                "message": "Your card has expired.",
                "decline_code": "expired_card",
            }
        elif behavior == "processing_error":
            return {
                "type": "processing_error",
                "code": "processing_error",
                "message": "An error occurred while processing your card.",
                "decline_code": "processing_error",
            }
        elif behavior == "3ds":
            # Requires 3D Secure authentication
            return {
                "type": "authentication_required",
                "code": "authentication_required",
                "message": "This card requires 3D Secure authentication.",
                "payment_intent": {"status": "requires_action"},
            }
        elif behavior == "fraud":
            # Will succeed initially but auto-dispute
            return None  # Allow success
        elif behavior == "decline_after_capture":
            return None  # Will succeed now, fail on capture
        else:
            return None  # success

    # ------------------------------------------------------------------
    # Customer Tools
    # ------------------------------------------------------------------

    @tool
    def create_customer(self, name: str = "", email: str = "", phone: str = "",
                         description: str = "", metadata: dict = {}) -> dict:
        """Creates a new Customer with auto-generated ID and timestamp.

        Args:
            name: Customer's full name (max 256).
            email: Email address (max 512).
            phone: Phone number (max 20).
            description: Arbitrary description.
            metadata: Key-value pairs.

        Returns:
            The Customer object as a dictionary.
        """
        cid = self._next_customer_id()
        customer = Customer(
            id=cid,
            name=name,
            email=email,
            phone=phone,
            description=description,
            balance=0,
            currency="usd",
            created=self._now(),
            metadata={k: str(v) for k, v in metadata.items()},
        )
        self.config.customers[cid] = customer
        return customer.model_dump()

    @tool
    def update_customer(self, customer_id: str, name: Optional[str] = None,
                         email: Optional[str] = None, phone: Optional[str] = None,
                         description: Optional[str] = None,
                         metadata: Optional[dict] = None) -> dict:
        """Updates fields on an existing Customer.

        Args:
            customer_id: Customer to update.
            name: New name.
            email: New email.
            phone: New phone.
            description: New description.
            metadata: New metadata (replaces existing).

        Returns:
            The updated Customer object as a dictionary.
        """
        customer = self._get_customer(customer_id)
        if name is not None:
            customer.name = name
        if email is not None:
            customer.email = email
        if phone is not None:
            customer.phone = phone
        if description is not None:
            customer.description = description
        if metadata is not None:
            customer.metadata = {k: str(v) for k, v in metadata.items()}
        return customer.model_dump()

    @tool
    def retrieve_customer(self, customer_id: str) -> dict:
        """Returns the Customer object for the given ID.

        Args:
            customer_id: Customer to retrieve.

        Returns:
            The Customer object as a dictionary.
        """
        return self._get_customer(customer_id).model_dump()

    @tool
    def list_customers(self, limit: int = 10, starting_after: Optional[str] = None,
                        email: Optional[str] = None) -> list:
        """Returns a list of Customer objects within pagination limits.

        Args:
            limit: Max results (1-100).
            starting_after: Pagination cursor (Customer ID).
            email: Filter by email.

        Returns:
            List of Customer objects as dictionaries.
        """
        limit = max(1, min(limit, 100))
        customers = list(self.config.customers.values())

        if email is not None:
            customers = [c for c in customers if c.email == email]

        # Sort by ID for deterministic pagination
        customers.sort(key=lambda c: c.id)

        if starting_after is not None:
            idx = next((i for i, c in enumerate(customers) if c.id == starting_after), -1)
            if idx >= 0:
                customers = customers[idx + 1:]

        return [c.model_dump() for c in customers[:limit]]

    # ------------------------------------------------------------------
    # PaymentMethod Tools
    # ------------------------------------------------------------------

    @tool
    def create_payment_method(self, type: str = "card", card_number: Optional[str] = None,
                               card_exp_month: Optional[int] = None,
                               card_exp_year: Optional[int] = None,
                               card_cvc: Optional[str] = None,
                               billing_details: Optional[dict] = None) -> dict:
        """Creates a PaymentMethod. Validates card numbers against test card table.

        Args:
            type: card or us_bank_account.
            card_number: Card number (e.g., 4242424242424242).
            card_exp_month: Expiration month (1-12).
            card_exp_year: Expiration year (4 digits).
            card_cvc: Card CVC.
            billing_details: Billing name, email, phone, address.

        Returns:
            The PaymentMethod object as a dictionary.
        """
        pm_id = self._next_pm_id()
        card_info = {}
        if type == "card" and card_number:
            clean = card_number.replace(" ", "").replace("-", "")
            brand = _get_card_brand(clean)
            last4 = _get_card_last4(clean)
            info = _card_lookup(clean)
            funding = info[1] if info else "credit"
            country = info[2] if info else "US"

            card_info = {
                "brand": brand,
                "last4": last4,
                "exp_month": card_exp_month or 12,
                "exp_year": card_exp_year or 2034,
                "funding": funding,
                "country": country,
            }

        pm = PaymentMethod(
            id=pm_id,
            type=type,
            customer_id=None,
            billing_details=billing_details or {},
            card=card_info,
            created=self._now(),
            metadata={"_test_card_number": card_number or ""},
        )
        self.config.payment_methods[pm_id] = pm
        return pm.model_dump()

    @tool
    def attach_payment_method_to_customer(self, payment_method_id: str, customer_id: str) -> dict:
        """Attaches a PaymentMethod to a Customer.

        Args:
            payment_method_id: PaymentMethod to attach.
            customer_id: Customer to attach to.

        Returns:
            The PaymentMethod object as a dictionary.
        """
        pm = self._get_payment_method(payment_method_id)
        customer = self._get_customer(customer_id)

        # Detach from previous customer if attached
        if pm.customer_id is not None and pm.customer_id != customer_id:
            old_customer = self.config.customers.get(pm.customer_id)
            # No-op: just update the PM

        pm.customer_id = customer_id
        return pm.model_dump()

    @tool
    def detach_payment_method_from_customer(self, payment_method_id: str) -> dict:
        """Detaches the PaymentMethod from its current Customer.

        Args:
            payment_method_id: PaymentMethod to detach.

        Returns:
            The PaymentMethod object as a dictionary.
        """
        pm = self._get_payment_method(payment_method_id)
        pm.customer_id = None
        return pm.model_dump()

    @tool
    def list_payment_methods(self, customer_id: Optional[str] = None,
                              type: Optional[str] = None,
                              limit: int = 10) -> list:
        """Lists PaymentMethods with optional filters.

        Args:
            customer_id: Filter by customer ID.
            type: Filter by type (card, us_bank_account).
            limit: Max results.

        Returns:
            List of PaymentMethod objects as dictionaries.
        """
        limit = max(1, min(limit, 100))
        pms = list(self.config.payment_methods.values())

        if customer_id is not None:
            pms = [p for p in pms if p.customer_id == customer_id]
        if type is not None:
            pms = [p for p in pms if p.type == type]

        return [p.model_dump() for p in pms[:limit]]

    # ------------------------------------------------------------------
    # PaymentIntent Tools
    # ------------------------------------------------------------------

    @tool
    def create_payment_intent(self, amount: int, currency: str = "usd",
                               customer_id: Optional[str] = None,
                               payment_method_id: Optional[str] = None,
                               capture_method: str = "automatic",
                               confirm: bool = False,
                               description: Optional[str] = None,
                               receipt_email: Optional[str] = None,
                               setup_future_usage: Optional[str] = None,
                               statement_descriptor: Optional[str] = None,
                               shipping: Optional[dict] = None,
                               metadata: dict = {}) -> dict:
        """Creates a PaymentIntent with the given parameters.

        Args:
            amount: Amount in smallest currency unit (e.g., cents for USD).
            currency: ISO 4217 code (e.g., usd).
            customer_id: Customer ID (nullable).
            payment_method_id: Payment method ID (nullable).
            capture_method: automatic or manual.
            confirm: Whether to confirm immediately.
            description: Description for payment.
            receipt_email: Email to send receipt to.
            setup_future_usage: on_session or off_session.
            statement_descriptor: Max 22 chars.
            shipping: Shipping info.
            metadata: Key-value pairs.

        Returns:
            The PaymentIntent object as a dictionary.
        """
        pi_id = self._next_pi_id()

        if statement_descriptor and len(statement_descriptor) > 22:
            statement_descriptor = statement_descriptor[:22]

        pi = PaymentIntent(
            id=pi_id,
            amount=amount,
            amount_capturable=amount,
            amount_received=0,
            currency=currency,
            customer_id=customer_id,
            payment_method_id=payment_method_id if payment_method_id else None,
            capture_method=capture_method,
            confirmation_method="automatic",
            status="requires_payment_method",
            description=description,
            receipt_email=receipt_email,
            statement_descriptor=statement_descriptor,
            setup_future_usage=setup_future_usage,
            shipping=shipping,
            canceled_at=None,
            cancellation_reason=None,
            last_payment_error=None,
            latest_charge_id=None,
            created=self._now(),
            metadata={k: str(v) for k, v in metadata.items()},
            confirmation_retries=0,
        )

        if payment_method_id:
            pm = self._get_payment_method(payment_method_id)
            pi.payment_method_id = payment_method_id
            if pi.status == "requires_payment_method":
                pi.status = "requires_confirmation"

        self.config.payment_intents[pi_id] = pi

        if confirm:
            # Call confirm logic
            return self.confirm_payment_intent(pi_id, payment_method_id)
        else:
            return pi.model_dump()

    @tool
    def update_payment_intent(self, payment_intent_id: str,
                               amount: Optional[int] = None,
                               currency: Optional[str] = None,
                               description: Optional[str] = None,
                               receipt_email: Optional[str] = None,
                               metadata: Optional[dict] = None,
                               payment_method_id: Optional[str] = None) -> dict:
        """Updates properties on an existing PaymentIntent.

        Args:
            payment_intent_id: PaymentIntent to update.
            amount: New amount.
            currency: New currency.
            description: New description.
            receipt_email: New receipt email.
            metadata: New metadata.
            payment_method_id: New payment method ID.

        Returns:
            The updated PaymentIntent object as a dictionary.
        """
        pi = self._get_payment_intent(payment_intent_id)

        if amount is not None:
            pi.amount = amount
        if currency is not None:
            pi.currency = currency
        if description is not None:
            pi.description = description
        if receipt_email is not None:
            pi.receipt_email = receipt_email
        if metadata is not None:
            pi.metadata = {k: str(v) for k, v in metadata.items()}

        # Changing payment_method_id may reset status
        if payment_method_id is not None:
            pm = self._get_payment_method(payment_method_id)
            pi.payment_method_id = payment_method_id
            # Reset status if it was beyond requires_confirmation
            if pi.status in ("requires_capture", "succeeded"):
                pi.status = "requires_confirmation"
                pi.amount_capturable = pi.amount - pi.amount_received
                # Cancel any existing charge?
            elif pi.status == "requires_payment_method":
                pi.status = "requires_confirmation"

        return pi.model_dump()

    @tool
    def confirm_payment_intent(self, payment_intent_id: str,
                                payment_method_id: Optional[str] = None,
                                receipt_email: Optional[str] = None) -> dict:
        """Confirms a PaymentIntent. Handles 3DS, declines, retry limit.

        Args:
            payment_intent_id: PaymentIntent to confirm.
            payment_method_id: Payment method ID to use (nullable).
            receipt_email: Receipt email (nullable).

        Returns:
            The PaymentIntent object as a dictionary.
        """
        pi = self._get_payment_intent(payment_intent_id)

        if receipt_email is not None:
            pi.receipt_email = receipt_email

        # If a new payment method is provided, attach it
        if payment_method_id is not None:
            pm = self._get_payment_method(payment_method_id)
            pi.payment_method_id = payment_method_id
            if pi.status == "requires_payment_method":
                pi.status = "requires_confirmation"

        # Validate we have a payment method
        if not pi.payment_method_id:
            raise ValueError("PaymentIntent requires a payment method to confirm")

        pm = self._get_payment_method(pi.payment_method_id)

        # Check if already confirmed / terminal
        if pi.status == "succeeded":
            return pi.model_dump()
        if pi.status == "canceled":
            raise ValueError("PaymentIntent has already been canceled")
        if pi.status == "requires_capture":
            # Already confirmed but awaiting capture
            return pi.model_dump()

        # Check retry limit (max 3 retries)
        if pi.confirmation_retries >= 3:
            raise ValueError("PaymentIntent confirmation has exceeded maximum retry attempts")

        # Simulate card behavior
        error = self._handle_card_behavior(pi, pm)

        if error is not None:
            pi.confirmation_retries += 1
            pi.last_payment_error = error
            error_type = error.get("type", "")
            if error_type == "authentication_required":
                pi.status = "requires_action"
            else:
                pi.status = "requires_payment_method"
            return pi.model_dump()

        # Card approved -> proceed
        pi.confirmation_retries = 0
        pi.last_payment_error = None

        # Create a charge
        ch_id = self._create_charge_for_intent(pi)
        pi.latest_charge_id = ch_id

        if pi.capture_method == "automatic":
            # Full capture
            charge = self.config.charges[ch_id]
            charge.amount_captured = pi.amount
            pi.amount_capturable = 0
            pi.amount_received = pi.amount
            pi.status = "succeeded"
        else:
            # Manual capture
            pi.status = "requires_capture"

        return pi.model_dump()

    @tool
    def capture_payment_intent(self, payment_intent_id: str,
                                amount_to_capture: Optional[int] = None) -> dict:
        """Captures a PaymentIntent that is in requires_capture status.

        Args:
            payment_intent_id: PaymentIntent to capture.
            amount_to_capture: Amount to capture (defaults to full amount_capturable).

        Returns:
            The PaymentIntent object as a dictionary.
        """
        pi = self._get_payment_intent(payment_intent_id)

        if pi.status != "requires_capture":
            raise ValueError(f"Cannot capture PaymentIntent with status '{pi.status}'")

        capture_amount = amount_to_capture if amount_to_capture is not None else pi.amount_capturable

        if capture_amount <= 0 or capture_amount > pi.amount_capturable:
            raise ValueError(f"Amount to capture ({capture_amount}) exceeds capturable amount ({pi.amount_capturable})")

        # Check if card has "decline_after_capture" behavior
        if pi.payment_method_id and pi.payment_method_id in self.config.payment_methods:
            pm = self.config.payment_methods[pi.payment_method_id]
            card_number = pm.metadata.get("_test_card_number", "")
            info = _card_lookup(card_number)
            if info and info[3] == "decline_after_capture":
                raise ValueError("capture_failed: The card was declined during capture processing")

        # Update the charge
        if pi.latest_charge_id and pi.latest_charge_id in self.config.charges:
            charge = self.config.charges[pi.latest_charge_id]
            charge.amount_captured += capture_amount
            if charge.amount_captured >= charge.amount:
                charge.captured = True
                charge.status = "succeeded"

        pi.amount_capturable -= capture_amount
        pi.amount_received += capture_amount

        if pi.amount_capturable == 0:
            pi.status = "succeeded"

        return pi.model_dump()

    @tool
    def cancel_payment_intent(self, payment_intent_id: str,
                               cancellation_reason: Optional[str] = None) -> dict:
        """Cancels a PaymentIntent in a cancelable state.

        Args:
            payment_intent_id: PaymentIntent to cancel.
            cancellation_reason: duplicate, fraudulent, requested_by_customer, abandoned.

        Returns:
            The PaymentIntent object as a dictionary.
        """
        pi = self._get_payment_intent(payment_intent_id)

        if pi.status in ("succeeded", "canceled"):
            raise ValueError(f"Cannot cancel PaymentIntent with status '{pi.status}'")

        # If there's a charge and it's not captured, we might need to release it
        pi.status = "canceled"
        pi.canceled_at = self._now()
        pi.cancellation_reason = cancellation_reason
        pi.amount_capturable = 0

        return pi.model_dump()

    @tool
    def retrieve_payment_intent(self, payment_intent_id: str) -> dict:
        """Returns the PaymentIntent object for the given ID.

        Args:
            payment_intent_id: PaymentIntent to retrieve.

        Returns:
            The PaymentIntent object as a dictionary.
        """
        return self._get_payment_intent(payment_intent_id).model_dump()

    @tool
    def list_payment_intents(self, customer_id: Optional[str] = None,
                              status: Optional[str] = None,
                              limit: int = 10,
                              starting_after: Optional[str] = None) -> list:
        """Returns a list of PaymentIntents with optional filters and pagination.

        Args:
            customer_id: Filter by customer ID.
            status: Filter by status.
            limit: Max results (1-100).
            starting_after: Pagination cursor (PaymentIntent ID).

        Returns:
            List of PaymentIntent objects as dictionaries.
        """
        limit = max(1, min(limit, 100))
        pis = list(self.config.payment_intents.values())

        if customer_id is not None:
            pis = [p for p in pis if p.customer_id == customer_id]
        if status is not None:
            pis = [p for p in pis if p.status == status]

        pis.sort(key=lambda p: p.id)

        if starting_after is not None:
            idx = next((i for i, p in enumerate(pis) if p.id == starting_after), -1)
            if idx >= 0:
                pis = pis[idx + 1:]

        return [p.model_dump() for p in pis[:limit]]

    # ------------------------------------------------------------------
    # Refund Tools
    # ------------------------------------------------------------------

    @tool
    def create_refund(self, charge_id: Optional[str] = None,
                       payment_intent_id: Optional[str] = None,
                       amount: Optional[int] = None,
                       reason: Optional[str] = None,
                       metadata: dict = {}) -> dict:
        """Creates a Refund for the given charge or PaymentIntent.

        Args:
            charge_id: Charge to refund (one of charge_id or payment_intent_id required).
            payment_intent_id: PaymentIntent to refund.
            amount: Amount to refund (defaults to full remaining).
            reason: duplicate, fraudulent, requested_by_customer.
            metadata: Key-value pairs.

        Returns:
            The Refund object as a dictionary.
        """
        if charge_id is None and payment_intent_id is None:
            raise ValueError("Either charge_id or payment_intent_id is required")

        charge = None
        pi = None

        if charge_id:
            charge = self._get_charge(charge_id)
            pi = self.config.payment_intents.get(charge.payment_intent_id or "")
        elif payment_intent_id:
            pi = self._get_payment_intent(payment_intent_id)
            if pi.latest_charge_id and pi.latest_charge_id in self.config.charges:
                charge = self.config.charges[pi.latest_charge_id]

        if charge is None:
            raise ValueError("No charge found to refund")

        # Check if charge is disputed and not refundable
        if charge.disputed:
            # Check if the dispute allows refund
            for d in self.config.disputes.values():
                if d.charge_id == charge.id and not d.is_charge_refundable:
                    raise ValueError("Charge is disputed and not refundable")
                if d.charge_id == charge.id and d.status in ("needs_response", "under_review"):
                    # Still refundable per is_charge_refundable flag
                    pass

        remaining = charge.amount - charge.amount_refunded
        refund_amount = amount if amount is not None else remaining

        if refund_amount <= 0:
            raise ValueError("Refund amount must be positive")
        if refund_amount > remaining:
            raise ValueError(f"Refund amount ({refund_amount}) exceeds remaining unrefunded amount ({remaining})")

        re_id = self._next_re_id()
        refund = Refund(
            id=re_id,
            amount=refund_amount,
            currency=charge.currency,
            charge_id=charge.id,
            payment_intent_id=pi.id if pi else None,
            status="succeeded",
            reason=reason,
            failure_reason=None,
            created=self._now(),
            metadata={k: str(v) for k, v in metadata.items()},
        )

        # Update charge
        charge.amount_refunded += refund_amount
        if charge.amount_refunded >= charge.amount:
            charge.refunded = True

        self.config.refunds[re_id] = refund
        return refund.model_dump()

    @tool
    def list_refunds(self, charge_id: Optional[str] = None,
                      payment_intent_id: Optional[str] = None,
                      limit: int = 10) -> list:
        """Returns a list of Refunds with optional filters.

        Args:
            charge_id: Filter by charge ID.
            payment_intent_id: Filter by payment intent ID.
            limit: Max results.

        Returns:
            List of Refund objects as dictionaries.
        """
        limit = max(1, min(limit, 100))
        refunds = list(self.config.refunds.values())

        if charge_id is not None:
            refunds = [r for r in refunds if r.charge_id == charge_id]
        if payment_intent_id is not None:
            refunds = [r for r in refunds if r.payment_intent_id == payment_intent_id]

        return [r.model_dump() for r in refunds[:limit]]

    # ------------------------------------------------------------------
    # Dispute Tools
    # ------------------------------------------------------------------

    @tool
    def retrieve_dispute(self, dispute_id: str) -> dict:
        """Returns the Dispute object for the given ID.

        Args:
            dispute_id: Dispute to retrieve.

        Returns:
            The Dispute object as a dictionary.
        """
        return self._get_dispute(dispute_id).model_dump()

    @tool
    def update_dispute(self, dispute_id: str,
                        evidence: Optional[dict] = None,
                        submit: bool = True) -> dict:
        """Updates dispute evidence. If submit=True, marks evidence submitted
        and transitions to under_review. Simulated evaluation leads to won or lost.

        Args:
            dispute_id: Dispute to update.
            evidence: Evidence fields (e.g., customer_name, product_description).
            submit: Whether to immediately submit to bank.

        Returns:
            The Dispute object as a dictionary.
        """
        dispute = self._get_dispute(dispute_id)

        if evidence is not None:
            dispute.evidence = dict(evidence)

        if submit:
            dispute.evidence_details["has_evidence"] = bool(dispute.evidence)
            dispute.evidence_details["submission_count"] += 1
            dispute.status = "under_review"

            # Simulated evaluation: if evidence has customer_name AND product_description -> won, else lost
            has_name = bool(dispute.evidence.get("customer_name"))
            has_product = bool(dispute.evidence.get("product_description"))
            has_receipt = bool(dispute.evidence.get("receipt"))
            has_service = bool(dispute.evidence.get("service_documentation"))
            has_shipping = bool(dispute.evidence.get("shipping_documentation"))

            # Simple heuristic: at least two evidence fields filled -> win
            filled_fields = sum([has_name, has_product, has_receipt, has_service, has_shipping])
            if filled_fields >= 2:
                dispute.status = "won"
            else:
                dispute.status = "lost"

            # Update charge if won/lost
            charge = self.config.charges.get(dispute.charge_id)
            if charge:
                if dispute.status == "won":
                    # Merchant won - charge stands
                    charge.disputed = False
                elif dispute.status == "lost":
                    # Merchant lost - charge is refunded
                    charge.disputed = True
                    # Auto-refund
                    self.create_refund(charge_id=charge.id)

        return dispute.model_dump()

    @tool
    def list_disputes(self, charge_id: Optional[str] = None,
                       payment_intent_id: Optional[str] = None,
                       limit: int = 10,
                       status: Optional[str] = None) -> list:
        """Returns a list of Disputes with optional filters.

        Args:
            charge_id: Filter by charge ID.
            payment_intent_id: Filter by payment intent ID.
            limit: Max results.
            status: Filter by status.

        Returns:
            List of Dispute objects as dictionaries.
        """
        limit = max(1, min(limit, 100))
        disputes = list(self.config.disputes.values())

        if charge_id is not None:
            disputes = [d for d in disputes if d.charge_id == charge_id]
        if payment_intent_id is not None:
            disputes = [d for d in disputes if d.payment_intent_id == payment_intent_id]
        if status is not None:
            disputes = [d for d in disputes if d.status == status]

        return [d.model_dump() for d in disputes[:limit]]


TOOL_CLASS = PaymentProcessing
