from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any
import copy
import hashlib

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

class Customer(BaseModel):
    """A customer record."""
    customer_id: str = Field(..., description="Unique identifier (prefix cus_)")
    name: Optional[str] = Field(default=None, max_length=256, description="Full name or business name (max 256 chars)")
    email: Optional[str] = Field(default=None, max_length=512, description="Email address (max 512 chars)")
    phone: Optional[str] = Field(default=None, max_length=20, description="Phone number (max 20 chars)")
    description: Optional[str] = Field(default=None, max_length=512, description="Arbitrary description (max 512 chars)")
    address: Optional[dict] = Field(default=None, description="Billing address {line1, line2, city, state, postal_code, country}")
    shipping: Optional[dict] = Field(default=None, description="Shipping info {name, phone, address}")
    balance: int = Field(default=0, description="Account balance in smallest currency unit (negative=credit)")
    currency: Optional[str] = Field(default=None, description="Default currency (ISO 4217)")
    metadata: dict = Field(default={}, description="Key-value pairs (max 20 keys)")
    created_at: str = Field(default="", description="ISO 8601 timestamp")


class PaymentIntent(BaseModel):
    """A payment intent representing a single payment flow."""
    payment_intent_id: str = Field(..., description="Unique identifier (prefix pi_)")
    customer_id: Optional[str] = Field(default=None, description="ID of the customer (nullable)")
    amount: int = Field(..., ge=0, le=99999999, description="Amount in smallest currency unit")
    currency: str = Field(..., description="Three-letter ISO 4217 code")
    status: str = Field(default="requires_payment_method",
                        description="Current state: requires_payment_method, requires_confirmation, requires_action, processing, requires_capture, succeeded, canceled")
    capture_method: str = Field(default="automatic", description="automatic or manual")
    confirmation_method: str = Field(default="automatic", description="automatic or manual")
    payment_method: Optional[str] = Field(default=None, description="Identifier of attached payment method (nullable)")
    description: Optional[str] = Field(default=None, description="Description shown in dashboard")
    statement_descriptor: Optional[str] = Field(default=None, description="Text on bank statement (max 22 chars, no special chars)")
    statement_descriptor_suffix: Optional[str] = Field(default=None, description="Suffix appended to account prefix")
    metadata: dict = Field(default={}, description="Key-value pairs (max 20 keys)")
    setup_future_usage: Optional[str] = Field(default=None, description="on_session, off_session, or null")
    receipt_email: Optional[str] = Field(default=None, description="Email for receipt")
    shipping: Optional[dict] = Field(default=None, description="Shipping info {name, phone, address, carrier, tracking_number}")
    next_action: Optional[dict] = Field(default=None, description="Next step required (e.g., 3D Secure)")
    last_payment_error: Optional[dict] = Field(default=None, description="Error details if payment failed")
    cancellation_reason: Optional[str] = Field(default=None, description="Reason for cancellation")
    amount_capturable: int = Field(default=0, ge=0, description="Remaining amount to be captured (only in requires_capture state)")
    created_at: str = Field(default="", description="ISO 8601 timestamp")
    client_secret: str = Field(default="", description="Secret key for client-side confirmation")
    version: int = Field(default=1, ge=1, description="Version for optimistic concurrency control")


class Charge(BaseModel):
    """A charge representing a single payment transaction."""
    charge_id: str = Field(..., description="Unique identifier (prefix ch_)")
    payment_intent_id: Optional[str] = Field(default=None, description="Parent PaymentIntent ID (nullable)")
    customer_id: Optional[str] = Field(default=None, description="Customer charged (nullable)")
    amount: int = Field(..., ge=0, le=99999999, description="Intended collection amount")
    amount_captured: int = Field(default=0, ge=0, description="Amount actually captured")
    amount_refunded: int = Field(default=0, ge=0, description="Amount refunded so far")
    currency: str = Field(..., description="ISO 4217 currency code")
    captured: bool = Field(default=False, description="Whether the charge has been captured")
    refunded: bool = Field(default=False, description="Whether fully refunded")
    disputed: bool = Field(default=False, description="Whether the charge is/was disputed")
    status: str = Field(default="pending", description="Payment outcome: succeeded, pending, failed")
    paid: bool = Field(default=False, description="Whether payment succeeded")
    failure_code: Optional[str] = Field(default=None, description="Reason for failure (nullable)")
    failure_message: Optional[str] = Field(default=None, description="Human-readable failure description")
    outcome: Optional[dict] = Field(default=None, description="Risk assessment and network result {network_status, reason, risk_level, risk_score, seller_message, type}")
    billing_details: Optional[dict] = Field(default=None, description="Billing info at time of transaction")
    payment_method_details: Optional[dict] = Field(default=None, description="Payment method details at time of charge")
    statement_descriptor: Optional[str] = Field(default=None, description="Statement descriptor used (nullable)")
    receipt_email: Optional[str] = Field(default=None, description="Receipt destination (nullable)")
    receipt_url: Optional[str] = Field(default=None, description="Link to hosted receipt (nullable)")
    metadata: dict = Field(default={}, description="Copied from PaymentIntent at creation")
    created_at: str = Field(default="", description="ISO 8601 timestamp")
    version: int = Field(default=1, ge=1, description="Version for optimistic concurrency control")


class Refund(BaseModel):
    """A refund against a charge or PaymentIntent."""
    refund_id: str = Field(..., description="Unique identifier (prefix re_)")
    charge_id: Optional[str] = Field(default=None, description="Charge being refunded (nullable)")
    payment_intent_id: Optional[str] = Field(default=None, description="PaymentIntent being refunded (nullable)")
    amount: int = Field(..., ge=0, description="Refund amount in smallest currency unit")
    currency: str = Field(..., description="Currency (must match charge)")
    status: str = Field(default="pending", description="Current status: pending, requires_action, succeeded, failed, canceled")
    reason: Optional[str] = Field(default=None, description="Reason: duplicate, fraudulent, requested_by_customer, or null")
    failure_reason: Optional[str] = Field(default=None, description="Why refund failed (nullable)")
    metadata: dict = Field(default={}, description="Key-value pairs")
    created_at: str = Field(default="", description="ISO 8601 timestamp")
    version: int = Field(default=1, ge=1, description="Version for optimistic concurrency control")


class Dispute(BaseModel):
    """A dispute representing a cardholder challenge."""
    dispute_id: str = Field(..., description="Unique identifier (prefix du_)")
    charge_id: str = Field(..., description="The disputed charge ID")
    payment_intent_id: Optional[str] = Field(default=None, description="Parent PaymentIntent ID (nullable)")
    amount: int = Field(..., ge=0, description="Disputed amount")
    currency: str = Field(..., description="ISO 4217 currency code")
    status: str = Field(default="needs_response",
                        description="warning_needs_response, warning_under_review, warning_closed, needs_response, under_review, won, lost, prevented")
    reason: str = Field(default="", description="Reason code from issuer")
    evidence: dict = Field(default={}, description="Evidence submission fields (25+ subfields)")
    evidence_details: dict = Field(default={}, description="Evidence submission status {due_by, has_evidence, past_due, submission_count}")
    is_charge_refundable: bool = Field(default=False, description="Whether the charge can still be refunded")
    metadata: dict = Field(default={}, description="Key-value pairs")
    created_at: str = Field(default="", description="ISO 8601 timestamp")
    version: int = Field(default=1, ge=1, description="Version for optimistic concurrency control")


class Review(BaseModel):
    """A manual review triggered by elevated risk."""
    review_id: str = Field(..., description="Unique identifier (prefix prv_)")
    charge_id: Optional[str] = Field(default=None, description="Associated charge ID (nullable)")
    payment_intent_id: str = Field(..., description="Associated PaymentIntent ID")
    open: bool = Field(default=True, description="Whether review still needs action")
    reason: str = Field(default="", description="Why review is open/closed")
    closed_reason: Optional[str] = Field(default=None, description="How the review was resolved (nullable)")
    billing_zip: Optional[str] = Field(default=None, description="Billing postal code from the payment (nullable)")
    ip_address: Optional[str] = Field(default=None, description="Customer IP address (nullable)")
    created_at: str = Field(default="", description="ISO 8601 timestamp")


class BalanceTransaction(BaseModel):
    """A ledger entry tracking the impact on the account balance."""
    balance_transaction_id: str = Field(..., description="Unique identifier (prefix txn_)")
    amount: int = Field(..., description="Gross amount in smallest currency unit (positive=inflow, negative=outflow)")
    currency: str = Field(..., description="ISO 4217 currency code")
    net: int = Field(..., description="Net impact = amount - fee")
    fee: int = Field(default=0, ge=0, description="Fees paid (>= 0)")
    fee_details: list = Field(default=[], description="Breakdown of fees as list of {amount, type, description}")
    status: str = Field(default="pending", description="available or pending")
    type: str = Field(default="", description="Transaction type (charge, refund, dispute, etc.)")
    source: Optional[str] = Field(default=None, description="ID of the source object (nullable)")
    description: Optional[str] = Field(default=None, description="Human-readable description (nullable)")
    available_on: str = Field(default="", description="Date funds become available for payout (ISO 8601)")
    created_at: str = Field(default="", description="ISO 8601 timestamp")


class PaymentGateScenario(BaseModel):
    """Top-level scenario model holding the full payment processing state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current time as an ISO-8601 string")
    customers: Dict[str, Customer] = Field(default={}, description="Customers keyed by customer_id")
    payment_intents: Dict[str, PaymentIntent] = Field(default={}, description="PaymentIntents keyed by payment_intent_id")
    charges: Dict[str, Charge] = Field(default={}, description="Charges keyed by charge_id")
    refunds: Dict[str, Refund] = Field(default={}, description="Refunds keyed by refund_id")
    disputes: Dict[str, Dispute] = Field(default={}, description="Disputes keyed by dispute_id")
    reviews: Dict[str, Review] = Field(default={}, description="Reviews keyed by review_id")
    balance_transactions: Dict[str, BalanceTransaction] = Field(default={}, description="Balance transactions keyed by balance_transaction_id")
    id_counters: Dict[str, int] = Field(default={"customer": 1, "payment_intent": 1, "charge": 1, "refund": 1, "dispute": 1, "review": 1, "balance_transaction": 1},
                                         description="Auto-increment counters for ID generation")
    balance: Dict[str, dict] = Field(default={}, description="Account balance per currency: {currency: {available: int, pending: int}}")
    blocked_cards: List[str] = Field(default=[], description="Card fingerprints blocked due to fraudulent refunds")
    blocked_emails: List[str] = Field(default=[], description="Email addresses blocked due to fraudulent refunds")
    zero_decimal_currencies: List[str] = Field(default=["jpy", "krw", "vnd", "clp", "pyg", "xaf", "xof", "bif", "djf", "gnf", "kmf", "mga", "rwf", "xpf", "htg", "vuv"],
                                                description="Currencies where amount equals actual value (no scaling)")
    currency_minimums: Dict[str, int] = Field(default={"usd": 50, "eur": 50, "gbp": 50, "cad": 50, "aud": 50, "chf": 50, "cny": 50,
                                                        "inr": 50, "brl": 50, "mxn": 50, "jpy": 50, "krw": 500, "sek": 50,
                                                        "nok": 50, "dkk": 50, "nzd": 50, "sgd": 50, "hkd": 50, "twd": 50,
                                                        "zar": 50, "try": 50, "pln": 50, "php": 50, "myr": 50, "rub": 50,
                                                        "thb": 50, "idr": 50, "huf": 50, "czk": 50, "ils": 50, "clp": 50,
                                                        "aed": 50, "sar": 50, "qar": 50, "kwd": 50, "bhd": 50, "omr": 50,
                                                        "jod": 50, "lbp": 50, "egp": 50, "ngn": 50, "kes": 50, "ghs": 50,
                                                        "tzs": 50, "ugx": 50, "zmw": 50, "mwk": 50, "xaf": 50, "xof": 50,
                                                        "mwK": 50},
                                                description="Minimum amount per currency in smallest units")
    stripe_fee_percentage: float = Field(default=2.9, description="Stripe fee percentage (e.g. 2.9)")
    stripe_fee_fixed: Dict[str, int] = Field(default={"usd": 30, "eur": 30, "gbp": 30, "cad": 30, "aud": 30, "jpy": 30,
                                                       "default": 30},
                                              description="Fixed fee per currency in smallest units")


DATABASE_SCHEMA = [Customer, PaymentIntent, Charge, Refund, Dispute, Review, BalanceTransaction, PaymentGateScenario]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class PaymentGate:
    """A payment processing environment based on the Stripe API."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = PaymentGateScenario(**config)
        # Ensure balance entries exist for common currencies
        for curr in ["usd", "eur", "gbp", "jpy", "cad", "aud", "chf"]:
            if curr not in self.config.balance:
                self.config.balance[curr] = {"available": 0, "pending": 0}

    # -----------------------------------------------------------------------
    # Helpers
    # -----------------------------------------------------------------------

    def _next_id(self, prefix: str) -> str:
        """Generate a unique ID with the given prefix."""
        counter_key = {"cus": "customer", "pi": "payment_intent", "ch": "charge",
                       "re": "refund", "du": "dispute", "prv": "review", "txn": "balance_transaction"}[prefix]
        counter = self.config.id_counters[counter_key]
        self.config.id_counters[counter_key] = counter + 1
        return f"{prefix}_{counter}"

    def _now(self) -> str:
        """Return the current simulation time."""
        return self.config.current_time

    def _is_zero_decimal(self, currency: str) -> bool:
        """Check if the currency is zero-decimal."""
        return currency.lower() in self.config.zero_decimal_currencies

    def _get_minimum(self, currency: str) -> int:
        """Get the minimum amount for a currency."""
        return self.config.currency_minimums.get(currency.lower(), 50)

    def _validate_statement_descriptor(self, descriptor: Optional[str], suffix: Optional[str] = None):
        """Validate statement descriptor constraints. Raises ValueError if invalid."""
        combined = (descriptor or "") + (suffix or "")
        if len(combined) > 22:
            raise ValueError(f"statement_descriptor combined length ({len(combined)}) exceeds maximum of 22 characters")
        banned = set("<>'\"*")
        if any(c in banned for c in combined):
            raise ValueError("statement_descriptor cannot contain special characters: < > ' \" *")
        if combined.isdigit():
            raise ValueError("statement_descriptor cannot be purely numeric")

    def _validate_metadata(self, metadata: dict):
        """Validate metadata constraints. Raises ValueError if invalid."""
        if len(metadata) > 20:
            raise ValueError("metadata cannot have more than 20 keys")
        for k, v in metadata.items():
            if len(k) > 40:
                raise ValueError(f"metadata key '{k}' exceeds maximum length of 40 characters")
            if len(str(v)) > 500:
                raise ValueError(f"metadata value for key '{k}' exceeds maximum length of 500 characters")

    def _calculate_fee(self, amount: int, currency: str) -> int:
        """Calculate Stripe fee for a given amount and currency."""
        curr_lower = currency.lower()
        if self._is_zero_decimal(curr_lower):
            fee = int(amount * self.config.stripe_fee_percentage / 100)
            return fee
        pct = int(amount * self.config.stripe_fee_percentage / 100)
        fixed = self.config.stripe_fee_fixed.get(curr_lower, self.config.stripe_fee_fixed["default"])
        return pct + fixed

    def _risk_score(self, amount: int, currency: str, customer_id: Optional[str], payment_intent_id: str) -> int:
        """Compute a deterministic risk score (0-99)."""
        raw = f"{amount}:{customer_id or 'anon'}:{payment_intent_id}"
        h = hashlib.md5(raw.encode()).hexdigest()
        score = int(h[:4], 16) % 100

        # Adjust based on customer history
        if customer_id:
            cust_charges = [c for c in self.config.charges.values() if c.customer_id == customer_id]
            cust_disputes = [d for d in self.config.disputes.values()
                             if any(c.charge_id == d.charge_id for c in cust_charges)]
            if cust_disputes:
                score = min(99, score + 20)
            if len(cust_charges) > 5:
                score = max(0, score - 10)

        # Large amounts increase risk
        if amount > 500000:
            score = min(99, score + 15)
        elif amount > 100000:
            score = min(99, score + 5)

        return score

    def _compute_risk_outcome(self, risk_score: int) -> dict:
        """Build the outcome dict based on risk score."""
        if risk_score >= 80:
            return {
                "network_status": "declined_by_network",
                "reason": "do_not_honor",
                "risk_level": "highest",
                "risk_score": risk_score,
                "seller_message": "The bank did not return any further details with this decline.",
                "type": "blocked"
            }
        elif risk_score >= 40:
            return {
                "network_status": "approved_by_network",
                "reason": "manual_review",
                "risk_level": "elevated",
                "risk_score": risk_score,
                "seller_message": "Stripe has reviewed this payment and flagged it for manual review.",
                "type": "manual_review"
            }
        else:
            return {
                "network_status": "approved_by_network",
                "reason": None,
                "risk_level": "normal",
                "risk_score": risk_score,
                "seller_message": "Payment succeeded.",
                "type": "authorization"
            }

    def _ensure_balance_entry(self, currency: str):
        """Ensure a balance entry exists for the given currency."""
        curr_lower = currency.lower()
        if curr_lower not in self.config.balance:
            self.config.balance[curr_lower] = {"available": 0, "pending": 0}

    def _get_available_balance(self, currency: str) -> int:
        """Get the available balance for a given currency."""
        self._ensure_balance_entry(currency)
        return self.config.balance[currency.lower()].get("available", 0)

    def _create_balance_transaction(self, gross_amount: int, fee: int, currency: str, txn_type: str,
                                    source: Optional[str], description: Optional[str],
                                    status: str = "pending", available_offset_days: int = 2) -> str:
        """Create a balance transaction and return its ID."""
        txn_id = self._next_id("txn")
        net = gross_amount - fee
        curr_lower = currency.lower()

        # Calculate available_on
        available_on = self._now()
        if status != "available":
            try:
                date_part = self._now()[:10]
                day = int(date_part.split("-")[2]) + available_offset_days
                month = int(date_part.split("-")[1])
                year = int(date_part.split("-")[0])
                available_on = f"{year:04d}-{month:02d}-{day:02d}T00:00:00Z"
            except (ValueError, IndexError):
                available_on = self._now()

        bt = BalanceTransaction(
            balance_transaction_id=txn_id,
            amount=gross_amount,
            currency=curr_lower,
            net=net,
            fee=fee,
            fee_details=[{"amount": fee, "type": "stripe_fee", "description": f"Stripe processing fee for {txn_type}"}],
            status=status,
            type=txn_type,
            source=source,
            description=description,
            available_on=available_on,
            created_at=self._now()
        )
        self.config.balance_transactions[txn_id] = bt

        # Update balance
        self._ensure_balance_entry(curr_lower)
        if status == "available":
            self.config.balance[curr_lower]["available"] += net
        else:
            self.config.balance[curr_lower]["pending"] += net

        return txn_id

    def _settle_balance_transaction(self, txn_id: str):
        """Move a balance transaction from pending to available."""
        bt = self.config.balance_transactions.get(txn_id)
        if bt and bt.status == "pending":
            bt.status = "available"
            bt.available_on = self._now()
            curr = bt.currency
            self._ensure_balance_entry(curr)
            self.config.balance[curr]["pending"] -= bt.net
            self.config.balance[curr]["available"] += bt.net

    def _find_charge_for_pi(self, payment_intent_id: str) -> Optional[Charge]:
        """Find the most recent charge for a PaymentIntent."""
        matches = [c for c in self.config.charges.values()
                   if c.payment_intent_id == payment_intent_id]
        if not matches:
            return None
        matches.sort(key=lambda c: c.created_at, reverse=True)
        return matches[0]

    def _find_successful_charge_for_pi(self, payment_intent_id: str) -> Optional[Charge]:
        """Find the most recent successful/captured charge for a PaymentIntent."""
        matches = [c for c in self.config.charges.values()
                   if c.payment_intent_id == payment_intent_id and c.paid and c.captured]
        if not matches:
            return None
        matches.sort(key=lambda c: c.created_at, reverse=True)
        return matches[0]

    def _is_card_blocked(self, payment_method_details: Optional[dict]) -> bool:
        """Check if a card fingerprint is in the blocked list."""
        if not payment_method_details:
            return False
        card = payment_method_details.get("card", {})
        fingerprint = card.get("fingerprint", "")
        return fingerprint in self.config.blocked_cards

    def _days_since(self, from_date: str, to_date: str) -> int:
        """Approximate number of days between two ISO 8601 date strings."""
        try:
            f_parts = from_date[:10].split("-")
            t_parts = to_date[:10].split("-")
            f_days = int(f_parts[0]) * 365 + int(f_parts[1]) * 30 + int(f_parts[2])
            t_days = int(t_parts[0]) * 365 + int(t_parts[1]) * 30 + int(t_parts[2])
            return t_days - f_days
        except (ValueError, IndexError):
            return 0

    def _increment_version(self, obj) -> int:
        """Increment the version field on an object and return the new version."""
        obj.version += 1
        return obj.version

    def _check_version(self, obj, expected_version: Optional[int], obj_name: str):
        """Check optimistic concurrency version. Raise if mismatch."""
        if expected_version is not None and obj.version != expected_version:
            raise ValueError(
                f"Concurrent modification detected on {obj_name} '{getattr(obj, f'{obj_name}_id', '')}': "
                f"expected version {expected_version}, actual version {obj.version}. "
                f"Please re-retrieve the object and try again."
            )

    # -----------------------------------------------------------------------
    # T O O L S
    # -----------------------------------------------------------------------

    @tool
    def create_customer(self, name: Optional[str] = None, email: Optional[str] = None,
                        phone: Optional[str] = None, description: Optional[str] = None,
                        address: Optional[dict] = None, shipping: Optional[dict] = None,
                        metadata: Optional[dict] = None) -> dict:
        """Creates a new customer record.

        Args:
            name: Full name or business name.
            email: Email address.
            phone: Phone number.
            description: Arbitrary description.
            address: Billing address as dict.
            shipping: Shipping information as dict.
            metadata: Key-value pairs (max 20 keys).

        Returns:
            The created Customer object as a dict.
        """
        meta = metadata or {}
        self._validate_metadata(meta)

        cid = self._next_id("cus")
        customer = Customer(
            customer_id=cid,
            name=name,
            email=email,
            phone=phone,
            description=description,
            address=address,
            shipping=shipping,
            balance=0,
            metadata=meta,
            created_at=self._now()
        )
        self.config.customers[cid] = customer
        return customer.model_dump()

    @tool
    def update_customer(self, customer_id: str, name: Optional[str] = None,
                        email: Optional[str] = None, phone: Optional[str] = None,
                        description: Optional[str] = None, address: Optional[dict] = None,
                        shipping: Optional[dict] = None, metadata: Optional[dict] = None) -> dict:
        """Updates mutable fields on an existing customer.

        Args:
            customer_id: ID of the customer to update.
            name: Full name or business name.
            email: Email address.
            phone: Phone number.
            description: Arbitrary description.
            address: Billing address as dict.
            shipping: Shipping information as dict.
            metadata: Key-value pairs (max 20 keys).

        Returns:
            The updated Customer object as a dict.
        """
        if customer_id not in self.config.customers:
            raise ValueError(f"Customer '{customer_id}' not found")

        customer = self.config.customers[customer_id]

        if name is not None:
            customer.name = name
        if email is not None:
            customer.email = email
        if phone is not None:
            customer.phone = phone
        if description is not None:
            customer.description = description
        if address is not None:
            customer.address = address
        if shipping is not None:
            customer.shipping = shipping
        if metadata is not None:
            self._validate_metadata(metadata)
            customer.metadata = metadata

        return customer.model_dump()

    @tool
    def retrieve_customer(self, customer_id: str) -> dict:
        """Fetches a single customer by ID.

        Args:
            customer_id: ID of the customer to retrieve.

        Returns:
            The Customer object as a dict.
        """
        if customer_id not in self.config.customers:
            raise ValueError(f"Customer '{customer_id}' not found")
        return self.config.customers[customer_id].model_dump()

    @tool
    def list_customers(self, limit: int = 10, starting_after: Optional[str] = None,
                       ending_before: Optional[str] = None) -> dict:
        """Lists customers with cursor-based pagination, most recent first.

        Args:
            limit: Maximum number of customers to return (1-100).
            starting_after: Customer ID to start after (cursor).
            ending_before: Customer ID to end before (cursor).

        Returns:
            Dict with 'data' (list of Customer dicts) and 'has_more' (bool).
        """
        limit = max(1, min(100, limit))
        items = sorted(self.config.customers.values(), key=lambda c: c.created_at, reverse=True)
        ids = [c.customer_id for c in items]

        start_idx = 0
        if starting_after and starting_after in ids:
            start_idx = ids.index(starting_after) + 1
        if ending_before and ending_before in ids:
            end_idx = ids.index(ending_before)
            items = items[start_idx:end_idx]
        else:
            items = items[start_idx:]

        page = items[:limit]
        has_more = len(items) > limit

        return {"data": [c.model_dump() for c in page], "has_more": has_more}

    @tool
    def delete_customer(self, customer_id: str) -> dict:
        """Permanently deletes a customer.

        Args:
            customer_id: ID of the customer to delete.

        Returns:
            Dict with 'deleted' (True) and 'customer_id'.
        """
        if customer_id not in self.config.customers:
            raise ValueError(f"Customer '{customer_id}' not found")
        del self.config.customers[customer_id]
        return {"deleted": True, "customer_id": customer_id}

    @tool
    def create_payment_intent(self, amount: int, currency: str, customer_id: Optional[str] = None,
                              capture_method: str = "automatic", description: Optional[str] = None,
                              statement_descriptor: Optional[str] = None,
                              statement_descriptor_suffix: Optional[str] = None,
                              metadata: Optional[dict] = None, receipt_email: Optional[str] = None,
                              shipping: Optional[dict] = None,
                              setup_future_usage: Optional[str] = None) -> dict:
        """Creates a new PaymentIntent in requires_payment_method status.

        Args:
            amount: Amount in smallest currency unit (must be >= minimum for currency).
            currency: Three-letter ISO 4217 currency code.
            customer_id: ID of the customer.
            capture_method: automatic or manual.
            description: Description shown in dashboard.
            statement_descriptor: Text on bank statement (max 22 chars).
            statement_descriptor_suffix: Suffix appended to account prefix.
            metadata: Key-value pairs (max 20 keys).
            receipt_email: Email for receipt.
            shipping: Shipping info dict.
            setup_future_usage: on_session, off_session, or null.

        Returns:
            The PaymentIntent object as a dict.
        """
        curr_lower = currency.lower()
        meta = metadata or {}

        # Validate amount
        if amount <= 0 or amount > 99999999:
            raise ValueError(f"Amount must be between 1 and 99,999,999 (got {amount})")

        min_amount = self._get_minimum(curr_lower)
        if amount < min_amount:
            raise ValueError(f"Amount ({amount}) is below minimum for {curr_lower} ({min_amount})")

        # Validate capture_method
        if capture_method not in ("automatic", "manual"):
            raise ValueError("capture_method must be 'automatic' or 'manual'")

        # Validate setup_future_usage
        if setup_future_usage is not None and setup_future_usage not in ("on_session", "off_session"):
            raise ValueError("setup_future_usage must be 'on_session', 'off_session', or null")

        # Validate metadata
        self._validate_metadata(meta)

        # Validate statement descriptors
        if statement_descriptor is not None:
            self._validate_statement_descriptor(statement_descriptor, statement_descriptor_suffix)

        # Validate customer if provided
        if customer_id is not None and customer_id not in self.config.customers:
            raise ValueError(f"Customer '{customer_id}' not found")

        # Duplicate detection: same amount, currency, customer_id, and active state
        if customer_id:
            for pi in self.config.payment_intents.values():
                if (pi.customer_id == customer_id and pi.amount == amount
                        and pi.currency.lower() == curr_lower
                        and pi.status not in ("succeeded", "canceled")):
                    return pi.model_dump()

        pi_id = self._next_id("pi")
        client_secret = f"{pi_id}_secret_{hashlib.sha256(pi_id.encode()).hexdigest()[:16]}"

        pi = PaymentIntent(
            payment_intent_id=pi_id,
            customer_id=customer_id,
            amount=amount,
            currency=curr_lower,
            status="requires_payment_method",
            capture_method=capture_method,
            confirmation_method="automatic",
            description=description,
            statement_descriptor=statement_descriptor,
            statement_descriptor_suffix=statement_descriptor_suffix,
            metadata=meta,
            setup_future_usage=setup_future_usage,
            receipt_email=receipt_email,
            shipping=shipping,
            amount_capturable=0,
            created_at=self._now(),
            client_secret=client_secret,
            version=1
        )
        self.config.payment_intents[pi_id] = pi
        return pi.model_dump()

    @tool
    def update_payment_intent(self, payment_intent_id: str, amount: Optional[int] = None,
                              currency: Optional[str] = None, description: Optional[str] = None,
                              statement_descriptor: Optional[str] = None,
                              statement_descriptor_suffix: Optional[str] = None,
                              metadata: Optional[dict] = None, receipt_email: Optional[str] = None,
                              shipping: Optional[dict] = None,
                              setup_future_usage: Optional[str] = None,
                              version: Optional[int] = None) -> dict:
        """Updates mutable fields on a PaymentIntent.

        Args:
            payment_intent_id: ID of the PaymentIntent to update.
            amount: New amount in smallest currency unit.
            currency: New currency code.
            description: Description shown in dashboard.
            statement_descriptor: Text on bank statement.
            statement_descriptor_suffix: Suffix.
            metadata: Key-value pairs.
            receipt_email: Email for receipt.
            shipping: Shipping info dict.
            setup_future_usage: on_session, off_session, or null.
            version: Expected version for optimistic concurrency control.

        Returns:
            The updated PaymentIntent object as a dict.
        """
        if payment_intent_id not in self.config.payment_intents:
            raise ValueError(f"PaymentIntent '{payment_intent_id}' not found")

        pi = self.config.payment_intents[payment_intent_id]

        # Optimistic concurrency check
        self._check_version(pi, version, "payment_intent")

        # Cannot update if succeeded, processing, or canceled
        if pi.status in ("succeeded", "processing", "canceled"):
            raise ValueError(f"Cannot update PaymentIntent in '{pi.status}' status")

        # Cannot change amount if already confirmed (has a charge or is in requires_capture)
        if amount is not None and pi.status in ("requires_capture",):
            raise ValueError("Cannot change amount after confirmation")

        if amount is not None:
            if amount <= 0 or amount > 99999999:
                raise ValueError(f"Amount must be between 1 and 99,999,999 (got {amount})")
            curr = currency.lower() if currency else pi.currency
            min_amount = self._get_minimum(curr)
            if amount < min_amount:
                raise ValueError(f"Amount ({amount}) is below minimum for {curr} ({min_amount})")
            pi.amount = amount

        if currency is not None:
            pi.currency = currency.lower()

        if description is not None:
            pi.description = description

        if statement_descriptor is not None:
            pi.statement_descriptor = statement_descriptor
            self._validate_statement_descriptor(pi.statement_descriptor, pi.statement_descriptor_suffix)

        if statement_descriptor_suffix is not None:
            pi.statement_descriptor_suffix = statement_descriptor_suffix
            self._validate_statement_descriptor(pi.statement_descriptor, pi.statement_descriptor_suffix)

        if metadata is not None:
            self._validate_metadata(metadata)
            pi.metadata = metadata

        if receipt_email is not None:
            pi.receipt_email = receipt_email

        if shipping is not None:
            pi.shipping = shipping

        if setup_future_usage is not None:
            if setup_future_usage not in ("on_session", "off_session"):
                raise ValueError("setup_future_usage must be 'on_session', 'off_session', or null")
            pi.setup_future_usage = setup_future_usage

        self._increment_version(pi)
        return pi.model_dump()

    @tool
    def confirm_payment_intent(self, payment_intent_id: str, payment_method: Optional[str] = None,
                               return_url: Optional[str] = None) -> dict:
        """Confirms the PaymentIntent, validates payment, and creates a Charge on success.

        Args:
            payment_intent_id: ID of the PaymentIntent to confirm.
            payment_method: Payment method ID to attach.
            return_url: URL to redirect after authentication.

        Returns:
            The PaymentIntent object as a dict.
        """
        if payment_intent_id not in self.config.payment_intents:
            raise ValueError(f"PaymentIntent '{payment_intent_id}' not found")

        pi = self.config.payment_intents[payment_intent_id]

        # Validate status
        if pi.status not in ("requires_payment_method", "requires_confirmation", "requires_action"):
            raise ValueError(f"Cannot confirm PaymentIntent in '{pi.status}' status")

        # Attach payment method if provided
        if payment_method is not None:
            pi.payment_method = payment_method

        # Check if customer email is blocked
        if pi.customer_id and pi.customer_id in self.config.customers:
            customer = self.config.customers[pi.customer_id]
            if customer.email in self.config.blocked_emails:
                pi.status = "requires_payment_method"
                pi.last_payment_error = {
                    "type": "card_error",
                    "code": "card_declined",
                    "decline_code": "fraudulent",
                    "message": "This card/email has been blocked due to fraudulent activity."
                }
                return pi.model_dump()

        # Compute risk score
        risk_score = self._risk_score(pi.amount, pi.currency, pi.customer_id, pi.payment_intent_id)
        outcome = self._compute_risk_outcome(risk_score)

        # Risk >= 80: decline
        if risk_score >= 80:
            pi.status = "requires_payment_method"
            pi.last_payment_error = {
                "type": "card_error",
                "code": "card_declined",
                "decline_code": "do_not_honor",
                "message": outcome.get("seller_message", "The card was declined.")
            }
            return pi.model_dump()

        # Determine if 3DS is needed (deterministic ~14%)
        needs_3ds = (risk_score % 7 == 0)
        if needs_3ds:
            pi.status = "requires_action"
            pi.next_action = {
                "type": "use_stripe_sdk",
                "use_stripe_sdk": {
                    "type": "three_d_secure_redirect",
                    "stripe_js": return_url or "https://hooks.stripe.com/3d_secure/redirect",
                    "url": f"https://checkout.stripe.com/3ds/{pi.payment_intent_id}"
                }
            }
            return pi.model_dump()

        # Risk 40-79: flag for manual review
        flagged_for_review = 40 <= risk_score < 80

        # Create the charge
        charge_id = self._next_id("ch")
        curr_lower = pi.currency

        # Build payment method details
        pm_details = {
            "type": "card",
            "card": {
                "brand": "visa",
                "last4": "4242",
                "exp_month": 12,
                "exp_year": 2026,
                "fingerprint": hashlib.sha256(f"{charge_id}:card".encode()).hexdigest()[:16]
            }
        }

        # Check if card is blocked
        if self._is_card_blocked(pm_details):
            pi.status = "requires_payment_method"
            pi.last_payment_error = {
                "type": "card_error",
                "code": "card_declined",
                "decline_code": "fraudulent",
                "message": "This card has been blocked due to fraudulent activity."
            }
            return pi.model_dump()

        # Build billing details
        billing_details = {}
        if pi.customer_id and pi.customer_id in self.config.customers:
            cust = self.config.customers[pi.customer_id]
            billing_details = {
                "name": cust.name,
                "email": cust.email,
                "phone": cust.phone,
                "address": cust.address
            }

        charge_status = "pending" if flagged_for_review else "succeeded"

        charge = Charge(
            charge_id=charge_id,
            payment_intent_id=pi.payment_intent_id,
            customer_id=pi.customer_id,
            amount=pi.amount,
            amount_captured=pi.amount if pi.capture_method == "automatic" else 0,
            currency=curr_lower,
            captured=(pi.capture_method == "automatic"),
            refunded=False,
            disputed=False,
            status=charge_status,
            paid=(charge_status == "succeeded"),
            failure_code=None,
            failure_message=None,
            outcome=outcome,
            billing_details=billing_details,
            payment_method_details=pm_details,
            statement_descriptor=pi.statement_descriptor,
            receipt_email=pi.receipt_email,
            receipt_url=f"https://dashboard.stripe.com/receipts/{charge_id}",
            metadata=pi.metadata,
            created_at=self._now(),
            version=1
        )
        self.config.charges[charge_id] = charge

        if pi.capture_method == "automatic":
            if not flagged_for_review:
                pi.status = "succeeded"
                fee = self._calculate_fee(pi.amount, curr_lower)
                self._create_balance_transaction(
                    gross_amount=pi.amount,
                    fee=fee,
                    currency=curr_lower,
                    txn_type="charge",
                    source=charge_id,
                    description=f"Payment for {pi.description or 'order'}",
                    status="available",
                    available_offset_days=0
                )
            else:
                pi.status = "processing"
                fee = self._calculate_fee(pi.amount, curr_lower)
                self._create_balance_transaction(
                    gross_amount=pi.amount,
                    fee=fee,
                    currency=curr_lower,
                    txn_type="charge",
                    source=charge_id,
                    description=f"Payment for {pi.description or 'order'} (pending review)",
                    status="pending",
                    available_offset_days=2
                )
                # Create review — safely extract billing_zip even if address is None
                review_id = self._next_id("prv")
                billing_zip = None
                if billing_details:
                    addr = billing_details.get("address")
                    if addr is not None:
                        billing_zip = addr.get("postal_code")
                review = Review(
                    review_id=review_id,
                    charge_id=charge_id,
                    payment_intent_id=pi.payment_intent_id,
                    open=True,
                    reason=f"Elevated risk score: {risk_score}",
                    billing_zip=billing_zip,
                    ip_address=f"192.168.{risk_score}.1",
                    created_at=self._now()
                )
                self.config.reviews[review_id] = review
        else:
            # Manual capture
            pi.status = "requires_capture"
            pi.amount_capturable = pi.amount

        self._increment_version(pi)
        return pi.model_dump()

    @tool
    def capture_payment_intent(self, payment_intent_id: str, amount_to_capture: Optional[int] = None) -> dict:
        """Captures funds from an authorized but uncaptured PaymentIntent.

        Args:
            payment_intent_id: ID of the PaymentIntent to capture.
            amount_to_capture: Amount to capture (must be <= amount_capturable).

        Returns:
            The PaymentIntent object with status succeeded.
        """
        if payment_intent_id not in self.config.payment_intents:
            raise ValueError(f"PaymentIntent '{payment_intent_id}' not found")

        pi = self.config.payment_intents[payment_intent_id]

        if pi.status != "requires_capture":
            raise ValueError(f"Cannot capture PaymentIntent in '{pi.status}' status")

        # Check 7-day capture window
        days_since_creation = self._days_since(pi.created_at, self._now())
        if days_since_creation > 7:
            raise ValueError("Authorization has expired. Capture must occur within 7 days.")

        capture_amount = amount_to_capture if amount_to_capture is not None else pi.amount_capturable

        if capture_amount <= 0:
            raise ValueError("amount_to_capture must be positive")

        if capture_amount > pi.amount_capturable:
            raise ValueError(f"Capture amount ({capture_amount}) exceeds amount_capturable ({pi.amount_capturable})")

        # Find the charge
        charge = self._find_charge_for_pi(pi.payment_intent_id)
        if not charge:
            raise ValueError("No charge found for this PaymentIntent")

        charge.amount_captured += capture_amount
        charge.captured = True
        charge.status = "succeeded"
        charge.paid = True

        pi.amount_capturable -= capture_amount
        if pi.amount_capturable <= 0:
            pi.amount_capturable = 0
            pi.status = "succeeded"

        # Create balance transaction
        curr_lower = pi.currency
        fee = self._calculate_fee(capture_amount, curr_lower)
        self._create_balance_transaction(
            gross_amount=capture_amount,
            fee=fee,
            currency=curr_lower,
            txn_type="charge",
            source=charge.charge_id,
            description=f"Captured payment for {pi.description or 'order'}",
            status="available",
            available_offset_days=0
        )

        self._increment_version(pi)
        self._increment_version(charge)
        return pi.model_dump()

    @tool
    def retrieve_payment_intent(self, payment_intent_id: str) -> dict:
        """Fetches a single PaymentIntent by ID.

        Args:
            payment_intent_id: ID of the PaymentIntent to retrieve.

        Returns:
            The PaymentIntent object as a dict.
        """
        if payment_intent_id not in self.config.payment_intents:
            raise ValueError(f"PaymentIntent '{payment_intent_id}' not found")
        return self.config.payment_intents[payment_intent_id].model_dump()

    @tool
    def list_payment_intents(self, customer_id: Optional[str] = None, limit: int = 10,
                             starting_after: Optional[str] = None,
                             ending_before: Optional[str] = None) -> dict:
        """Lists PaymentIntents, optionally filtered by customer.

        Args:
            customer_id: Filter by customer ID.
            limit: Maximum number to return (1-100).
            starting_after: Cursor for pagination.
            ending_before: Cursor for pagination.

        Returns:
            Dict with 'data' (list of PaymentIntent dicts) and 'has_more' (bool).
        """
        limit = max(1, min(100, limit))
        items = list(self.config.payment_intents.values())

        if customer_id:
            items = [pi for pi in items if pi.customer_id == customer_id]

        items.sort(key=lambda pi: pi.created_at, reverse=True)
        ids = [pi.payment_intent_id for pi in items]

        start_idx = 0
        if starting_after and starting_after in ids:
            start_idx = ids.index(starting_after) + 1
        if ending_before and ending_before in ids:
            end_idx = ids.index(ending_before)
            items = items[start_idx:end_idx]
        else:
            items = items[start_idx:]

        page = items[:limit]
        has_more = len(items) > limit

        return {"data": [pi.model_dump() for pi in page], "has_more": has_more}

    @tool
    def cancel_payment_intent(self, payment_intent_id: str, cancellation_reason: Optional[str] = None) -> dict:
        """Cancels a PaymentIntent.

        Args:
            payment_intent_id: ID of the PaymentIntent to cancel.
            cancellation_reason: Reason: duplicate, fraudulent, requested_by_customer, abandoned.

        Returns:
            The PaymentIntent with status canceled.
        """
        if payment_intent_id not in self.config.payment_intents:
            raise ValueError(f"PaymentIntent '{payment_intent_id}' not found")

        pi = self.config.payment_intents[payment_intent_id]

        if pi.status not in ("requires_payment_method", "requires_confirmation", "requires_action"):
            raise ValueError(f"Cannot cancel PaymentIntent in '{pi.status}' status")

        valid_reasons = ("duplicate", "fraudulent", "requested_by_customer", "abandoned")
        if cancellation_reason is not None and cancellation_reason not in valid_reasons:
            raise ValueError(f"Invalid cancellation_reason. Must be one of: {', '.join(valid_reasons)}")

        pi.status = "canceled"
        pi.cancellation_reason = cancellation_reason

        self._increment_version(pi)
        return pi.model_dump()

    @tool
    def create_refund(self, charge_id: Optional[str] = None, payment_intent_id: Optional[str] = None,
                      amount: Optional[int] = None, reason: Optional[str] = None,
                      metadata: Optional[dict] = None) -> dict:
        """Creates a refund against a charge or PaymentIntent.

        Args:
            charge_id: ID of the charge to refund (mutually exclusive with payment_intent_id).
            payment_intent_id: ID of the PaymentIntent to refund (mutually exclusive with charge_id).
            amount: Refund amount in smallest currency unit (partial refund).
            reason: Reason: duplicate, fraudulent, requested_by_customer.
            metadata: Key-value pairs.

        Returns:
            The Refund object as a dict.
        """
        if charge_id is None and payment_intent_id is None:
            raise ValueError("Either charge_id or payment_intent_id must be provided")
        if charge_id is not None and payment_intent_id is not None:
            raise ValueError("charge_id and payment_intent_id are mutually exclusive")

        meta = metadata or {}
        self._validate_metadata(meta)

        # Validate reason
        if reason is not None and reason not in ("duplicate", "fraudulent", "requested_by_customer"):
            raise ValueError("reason must be 'duplicate', 'fraudulent', or 'requested_by_customer'")

        # Resolve the charge
        resolved_charge: Optional[Charge] = None
        if charge_id:
            if charge_id not in self.config.charges:
                raise ValueError(f"Charge '{charge_id}' not found")
            resolved_charge = self.config.charges[charge_id]
        else:
            resolved_charge = self._find_successful_charge_for_pi(payment_intent_id)
            if not resolved_charge:
                raise ValueError(f"No successful charge found for PaymentIntent '{payment_intent_id}'")

        # Check if charge is disputed
        if resolved_charge.disputed:
            raise ValueError("Cannot refund a disputed charge. The dispute must be resolved first.")

        # Check refundability
        remaining = resolved_charge.amount_captured - resolved_charge.amount_refunded
        if remaining <= 0:
            raise ValueError("charge_already_refunded")

        refund_amount = amount if amount is not None else remaining
        if refund_amount <= 0:
            raise ValueError("Refund amount must be positive")
        if refund_amount > remaining:
            raise ValueError(f"Refund amount ({refund_amount}) exceeds remaining capturable amount ({remaining})")

        # Check available balance (Rubric 28): if insufficient, proceed anyway (creates negative balance)
        curr_lower = resolved_charge.currency
        available_balance = self._get_available_balance(curr_lower)
        balance_insufficient = refund_amount > available_balance

        # Handle fraudulent reason: block card and email
        if reason == "fraudulent":
            if resolved_charge.payment_method_details:
                card = resolved_charge.payment_method_details.get("card", {})
                fingerprint = card.get("fingerprint")
                if fingerprint and fingerprint not in self.config.blocked_cards:
                    self.config.blocked_cards.append(fingerprint)
            if resolved_charge.customer_id and resolved_charge.customer_id in self.config.customers:
                cust = self.config.customers[resolved_charge.customer_id]
                if cust.email and cust.email not in self.config.blocked_emails:
                    self.config.blocked_emails.append(cust.email)

        # Create refund record
        refund_id = self._next_id("re")

        refund = Refund(
            refund_id=refund_id,
            charge_id=resolved_charge.charge_id,
            payment_intent_id=resolved_charge.payment_intent_id or payment_intent_id,
            amount=refund_amount,
            currency=curr_lower,
            status="succeeded",
            reason=reason,
            metadata=meta,
            created_at=self._now(),
            version=1
        )
        self.config.refunds[refund_id] = refund

        # Update charge
        resolved_charge.amount_refunded += refund_amount
        if resolved_charge.amount_refunded >= resolved_charge.amount_captured:
            resolved_charge.refunded = True
        self._increment_version(resolved_charge)

        # Create balance transaction (refund is an outflow)
        # The refund itself does not incur an additional Stripe fee
        balance_note = " (balance insufficient, negative balance created)" if balance_insufficient else ""
        self._create_balance_transaction(
            gross_amount=-refund_amount,
            fee=0,
            currency=curr_lower,
            txn_type="refund",
            source=refund_id,
            description=f"Refund for {resolved_charge.charge_id}{balance_note}",
            status="available",
            available_offset_days=0
        )

        return refund.model_dump()

    @tool
    def update_refund(self, refund_id: str, metadata: dict, version: Optional[int] = None) -> dict:
        """Updates metadata on a pending or existing refund.

        Args:
            refund_id: ID of the refund to update.
            metadata: Key-value pairs.
            version: Expected version for optimistic concurrency control.

        Returns:
            The updated Refund object as a dict.
        """
        if refund_id not in self.config.refunds:
            raise ValueError(f"Refund '{refund_id}' not found")

        refund = self.config.refunds[refund_id]
        self._check_version(refund, version, "refund")
        self._validate_metadata(metadata)
        refund.metadata = metadata

        self._increment_version(refund)
        return refund.model_dump()

    @tool
    def retrieve_refund(self, refund_id: str) -> dict:
        """Fetches a single refund by ID.

        Args:
            refund_id: ID of the refund to retrieve.

        Returns:
            The Refund object as a dict.
        """
        if refund_id not in self.config.refunds:
            raise ValueError(f"Refund '{refund_id}' not found")
        return self.config.refunds[refund_id].model_dump()

    @tool
    def list_refunds(self, charge_id: Optional[str] = None, payment_intent_id: Optional[str] = None,
                     limit: int = 10, starting_after: Optional[str] = None,
                     ending_before: Optional[str] = None) -> dict:
        """Lists refunds, optionally filtered by charge or PaymentIntent.

        Args:
            charge_id: Filter by charge ID.
            payment_intent_id: Filter by PaymentIntent ID.
            limit: Maximum number to return (1-100).
            starting_after: Cursor for pagination.
            ending_before: Cursor for pagination.

        Returns:
            Dict with 'data' (list of Refund dicts) and 'has_more' (bool).
        """
        limit = max(1, min(100, limit))
        items = list(self.config.refunds.values())

        if charge_id:
            items = [r for r in items if r.charge_id == charge_id]
        if payment_intent_id:
            items = [r for r in items if r.payment_intent_id == payment_intent_id]

        items.sort(key=lambda r: r.created_at, reverse=True)
        ids = [r.refund_id for r in items]

        start_idx = 0
        if starting_after and starting_after in ids:
            start_idx = ids.index(starting_after) + 1
        if ending_before and ending_before in ids:
            end_idx = ids.index(ending_before)
            items = items[start_idx:end_idx]
        else:
            items = items[start_idx:]

        page = items[:limit]
        has_more = len(items) > limit

        return {"data": [r.model_dump() for r in page], "has_more": has_more}

    @tool
    def cancel_refund(self, refund_id: str) -> dict:
        """Cancels a refund that is still in pending status.

        Args:
            refund_id: ID of the refund to cancel.

        Returns:
            The Refund with status canceled.
        """
        if refund_id not in self.config.refunds:
            raise ValueError(f"Refund '{refund_id}' not found")

        refund = self.config.refunds[refund_id]

        if refund.status not in ("pending",):
            raise ValueError(f"Cannot cancel refund in '{refund.status}' status")

        refund.status = "canceled"
        self._increment_version(refund)

        return refund.model_dump()

    @tool
    def create_dispute(self, charge_id: str, reason: str = "general",
                       metadata: Optional[dict] = None) -> dict:
        """Creates a dispute against a charge (simulates a cardholder challenge).

        Args:
            charge_id: ID of the charge being disputed.
            reason: Reason code from issuer (e.g. 'general', 'fraudulent', 'product_not_received', 'unrecognized').
            metadata: Key-value pairs.

        Returns:
            The created Dispute object as a dict.
        """
        if charge_id not in self.config.charges:
            raise ValueError(f"Charge '{charge_id}' not found")

        charge = self.config.charges[charge_id]

        if charge.disputed:
            raise ValueError(f"Charge '{charge_id}' is already disputed")

        meta = metadata or {}
        self._validate_metadata(meta)

        # Compute a due_by date (7 days from now)
        try:
            date_part = self._now()[:10]
            day = int(date_part.split("-")[2]) + 7
            month = int(date_part.split("-")[1])
            year = int(date_part.split("-")[0])
            due_by = f"{year:04d}-{month:02d}-{day:02d}T23:59:59Z"
        except (ValueError, IndexError):
            due_by = self._now()

        dispute_id = self._next_id("du")

        dispute = Dispute(
            dispute_id=dispute_id,
            charge_id=charge_id,
            payment_intent_id=charge.payment_intent_id,
            amount=charge.amount_captured if charge.amount_captured > 0 else charge.amount,
            currency=charge.currency,
            status="needs_response",
            reason=reason,
            evidence={},
            evidence_details={
                "due_by": due_by,
                "has_evidence": False,
                "past_due": False,
                "submission_count": 0
            },
            is_charge_refundable=False,
            metadata=meta,
            created_at=self._now(),
            version=1
        )
        self.config.disputes[dispute_id] = dispute

        # Mark the charge as disputed
        charge.disputed = True
        self._increment_version(charge)

        return dispute.model_dump()

    @tool
    def retrieve_dispute(self, dispute_id: str) -> dict:
        """Fetches a single dispute by ID.

        Args:
            dispute_id: ID of the dispute to retrieve.

        Returns:
            The Dispute object with evidence_details.
        """
        if dispute_id not in self.config.disputes:
            raise ValueError(f"Dispute '{dispute_id}' not found")
        return self.config.disputes[dispute_id].model_dump()

    @tool
    def update_dispute(self, dispute_id: str, evidence: Optional[dict] = None,
                       metadata: Optional[dict] = None, submit: bool = False,
                       version: Optional[int] = None) -> dict:
        """Updates evidence on a dispute.

        Args:
            dispute_id: ID of the dispute to update.
            evidence: Evidence fields (product_description, receipt, etc.).
            metadata: Key-value pairs.
            submit: If true, submits evidence to the bank.
            version: Expected version for optimistic concurrency control.

        Returns:
            The updated Dispute object as a dict.
        """
        if dispute_id not in self.config.disputes:
            raise ValueError(f"Dispute '{dispute_id}' not found")

        dispute = self.config.disputes[dispute_id]
        self._check_version(dispute, version, "dispute")

        if metadata is not None:
            self._validate_metadata(metadata)
            dispute.metadata = metadata

        if evidence is not None:
            # Check total evidence character limit (150,000)
            new_chars = sum(len(str(v)) for v in evidence.values())
            existing_chars = sum(len(str(v)) for v in dispute.evidence.values())
            if existing_chars + new_chars > 150000:
                raise ValueError("Total evidence size exceeds 150,000 characters")

            dispute.evidence.update(evidence)

            due_by = dispute.evidence_details.get("due_by", "")
            dispute.evidence_details = {
                "due_by": due_by,
                "has_evidence": True,
                "past_due": False,
                "submission_count": dispute.evidence_details.get("submission_count", 0)
            }

        if submit:
            due_by = dispute.evidence_details.get("due_by", "")
            if due_by and due_by < self._now():
                # Late submission: dispute is automatically lost
                dispute.status = "lost"
                dispute.evidence_details["past_due"] = True
                dispute.evidence_details["submission_count"] = dispute.evidence_details.get("submission_count", 0)

                # Create balance transaction for dispute loss
                self._create_balance_transaction(
                    gross_amount=-dispute.amount,
                    fee=0,
                    currency=dispute.currency,
                    txn_type="dispute",
                    source=dispute_id,
                    description=f"Dispute lost for {dispute.charge_id} (late evidence)",
                    status="available",
                    available_offset_days=0
                )

                self._increment_version(dispute)
                return dispute.model_dump()

            dispute.status = "under_review"
            dispute.evidence_details["submission_count"] = dispute.evidence_details.get("submission_count", 0) + 1

        self._increment_version(dispute)
        return dispute.model_dump()

    @tool
    def list_disputes(self, charge_id: Optional[str] = None, payment_intent_id: Optional[str] = None,
                      limit: int = 10, starting_after: Optional[str] = None,
                      ending_before: Optional[str] = None) -> dict:
        """Lists disputes, optionally filtered by charge or PaymentIntent.

        Args:
            charge_id: Filter by charge ID.
            payment_intent_id: Filter by PaymentIntent ID.
            limit: Maximum number to return (1-100).
            starting_after: Cursor for pagination.
            ending_before: Cursor for pagination.

        Returns:
            Dict with 'data' (list of Dispute dicts) and 'has_more' (bool).
        """
        limit = max(1, min(100, limit))
        items = list(self.config.disputes.values())

        if charge_id:
            items = [d for d in items if d.charge_id == charge_id]
        if payment_intent_id:
            items = [d for d in items if d.payment_intent_id == payment_intent_id]

        items.sort(key=lambda d: d.created_at, reverse=True)
        ids = [d.dispute_id for d in items]

        start_idx = 0
        if starting_after and starting_after in ids:
            start_idx = ids.index(starting_after) + 1
        if ending_before and ending_before in ids:
            end_idx = ids.index(ending_before)
            items = items[start_idx:end_idx]
        else:
            items = items[start_idx:]

        page = items[:limit]
        has_more = len(items) > limit

        return {"data": [d.model_dump() for d in page], "has_more": has_more}

    @tool
    def close_dispute(self, dispute_id: str) -> dict:
        """Accepts the dispute (merchant concedes).

        Args:
            dispute_id: ID of the dispute to close.

        Returns:
            The Dispute object with status lost.
        """
        if dispute_id not in self.config.disputes:
            raise ValueError(f"Dispute '{dispute_id}' not found")

        dispute = self.config.disputes[dispute_id]

        if dispute.status not in ("needs_response", "under_review"):
            raise ValueError(f"Cannot close dispute in '{dispute.status}' status")

        dispute.status = "lost"

        # Create balance transaction for the dispute loss (negative impact)
        self._create_balance_transaction(
            gross_amount=-dispute.amount,
            fee=0,
            currency=dispute.currency,
            txn_type="dispute",
            source=dispute_id,
            description=f"Dispute lost for {dispute.charge_id}",
            status="available",
            available_offset_days=0
        )

        self._increment_version(dispute)
        return dispute.model_dump()

    @tool
    def retrieve_balance(self) -> dict:
        """Returns the current account balance with available and pending amounts per currency.

        Returns:
            Dict with 'available' and 'pending' arrays of {currency, amount}.
        """
        available = []
        pending = []
        for curr, bal in self.config.balance.items():
            available.append({"currency": curr, "amount": bal.get("available", 0)})
            pending.append({"currency": curr, "amount": bal.get("pending", 0)})

        return {
            "available": available,
            "pending": pending,
            "livemode": False,
            "object": "balance"
        }

    @tool
    def list_balance_transactions(self, type: Optional[str] = None, payout_id: Optional[str] = None,
                                  currency: Optional[str] = None, limit: int = 10,
                                  starting_after: Optional[str] = None,
                                  ending_before: Optional[str] = None) -> dict:
        """Lists balance transactions (ledger entries).

        Args:
            type: Filter by transaction type (charge, refund, dispute, etc.).
            payout_id: Filter by payout ID.
            currency: Filter by currency code.
            limit: Maximum number to return (1-100).
            starting_after: Cursor for pagination.
            ending_before: Cursor for pagination.

        Returns:
            Dict with 'data' (list of BalanceTransaction dicts) and 'has_more' (bool).
        """
        limit = max(1, min(100, limit))
        items = list(self.config.balance_transactions.values())

        if type:
            items = [bt for bt in items if bt.type == type]
        if currency:
            items = [bt for bt in items if bt.currency == currency.lower()]
        if payout_id:
            items = [bt for bt in items if bt.source == payout_id]

        items.sort(key=lambda bt: bt.created_at, reverse=True)
        ids = [bt.balance_transaction_id for bt in items]

        start_idx = 0
        if starting_after and starting_after in ids:
            start_idx = ids.index(starting_after) + 1
        if ending_before and ending_before in ids:
            end_idx = ids.index(ending_before)
            items = items[start_idx:end_idx]
        else:
            items = items[start_idx:]

        page = items[:limit]
        has_more = len(items) > limit

        return {"data": [bt.model_dump() for bt in page], "has_more": has_more}

    @tool
    def retrieve_balance_transaction(self, balance_transaction_id: str) -> dict:
        """Fetches a single balance transaction by ID.

        Args:
            balance_transaction_id: ID of the balance transaction to retrieve.

        Returns:
            The BalanceTransaction object as a dict.
        """
        if balance_transaction_id not in self.config.balance_transactions:
            raise ValueError(f"BalanceTransaction '{balance_transaction_id}' not found")
        return self.config.balance_transactions[balance_transaction_id].model_dump()

    @tool
    def list_reviews(self, limit: int = 10, starting_after: Optional[str] = None,
                     ending_before: Optional[str] = None) -> dict:
        """Lists all open reviews (payments flagged for manual review).

        Args:
            limit: Maximum number to return (1-100).
            starting_after: Cursor for pagination.
            ending_before: Cursor for pagination.

        Returns:
            Dict with 'data' (list of Review dicts) and 'has_more' (bool).
        """
        limit = max(1, min(100, limit))
        items = list(self.config.reviews.values())

        items.sort(key=lambda r: r.created_at, reverse=True)
        ids = [r.review_id for r in items]

        start_idx = 0
        if starting_after and starting_after in ids:
            start_idx = ids.index(starting_after) + 1
        if ending_before and ending_before in ids:
            end_idx = ids.index(ending_before)
            items = items[start_idx:end_idx]
        else:
            items = items[start_idx:]

        page = items[:limit]
        has_more = len(items) > limit

        return {"data": [r.model_dump() for r in page], "has_more": has_more}

    @tool
    def retrieve_review(self, review_id: str) -> dict:
        """Fetches a single review by ID.

        Args:
            review_id: ID of the review to retrieve.

        Returns:
            The Review object as a dict.
        """
        if review_id not in self.config.reviews:
            raise ValueError(f"Review '{review_id}' not found")
        return self.config.reviews[review_id].model_dump()

    @tool
    def approve_review(self, review_id: str) -> dict:
        """Approves the review, closing it and releasing held funds.

        Args:
            review_id: ID of the review to approve.

        Returns:
            The approved Review object as a dict.
        """
        if review_id not in self.config.reviews:
            raise ValueError(f"Review '{review_id}' not found")

        review = self.config.reviews[review_id]
        if not review.open:
            raise ValueError(f"Review '{review_id}' is already closed")

        review.open = False
        review.closed_reason = "approved"

        # Settle the associated charge
        if review.charge_id:
            charge = self.config.charges.get(review.charge_id)
            if charge:
                charge.status = "succeeded"
                charge.paid = True

                # Update the PaymentIntent
                pi = self.config.payment_intents.get(review.payment_intent_id)
                if pi:
                    pi.status = "succeeded"

                # Find and settle the pending balance transaction
                for bt in self.config.balance_transactions.values():
                    if bt.source == review.charge_id and bt.status == "pending":
                        self._settle_balance_transaction(bt.balance_transaction_id)
                        break

        return review.model_dump()


TOOL_CLASS = PaymentGate
