"""
PaymentHub - A payment processing environment inspired by Stripe's API.
Supports customers, payment methods, payment intents, charges, refunds, disputes, and balance transactions.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import time
from typing import Any, Dict, List, Optional, Tuple
from pydantic import BaseModel, Field, model_validator, field_validator
from typing import List as _List

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Helper utilities
# ---------------------------------------------------------------------------

def _generate_id(prefix: str) -> str:
    """Generate a unique ID with the given prefix using a timestamp-based approach."""
    ts = int(time.time() * 1000000)
    return f"{prefix}_{ts}_{hash(str(ts)) & 0xFFFFFF:06x}"


def _timestamp_utc() -> str:
    """Return a timestamp string like '2024-01-01T00:00:00.000000Z'."""
    return time.strftime("%Y-%m-%dT%H:%M:%S.", time.gmtime()) + f"{int(time.time() * 1_000_000) % 1_000_000:06d}Z"


def _luhn_checksum(card_number: str) -> bool:
    """Validate a card number using the Luhn algorithm."""
    if not card_number.isdigit():
        return False
    digits = [int(d) for d in card_number]
    # Double every second digit from the right
    for i in range(len(digits) - 2, -1, -2):
        d = digits[i] * 2
        digits[i] = d if d < 10 else d - 9
    return sum(digits) % 10 == 0


def _fingerprint(card_number: str) -> str:
    """Generate a deterministic fingerprint from a card number."""
    return hashlib.sha256(card_number.encode()).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Test card reference data
# ---------------------------------------------------------------------------

TEST_CARD_DATABASE: Dict[str, Dict[str, Any]] = {
    "4242424242424242": {
        "brand": "visa", "country": "US", "funding": "credit",
        "behaviour": "success",
    },
    "4000056655665556": {
        "brand": "visa", "country": "US", "funding": "debit",
        "behaviour": "success",
    },
    "5555555555554444": {
        "brand": "mastercard", "country": "US", "funding": "credit",
        "behaviour": "success",
    },
    "2223003122003222": {
        "brand": "mastercard", "country": "US", "funding": "credit",
        "behaviour": "success",
    },
    "5200828282828210": {
        "brand": "mastercard", "country": "US", "funding": "debit",
        "behaviour": "success",
    },
    "5105105105105100": {
        "brand": "mastercard", "country": "US", "funding": "credit",
        "behaviour": "success",
    },
    "378282246310005": {
        "brand": "amex", "country": "US", "funding": "credit",
        "behaviour": "success",
    },
    "371449635398431": {
        "brand": "amex", "country": "US", "funding": "credit",
        "behaviour": "success",
    },
    "6011111111111117": {
        "brand": "discover", "country": "US", "funding": "credit",
        "behaviour": "success",
    },
    "6011000990139424": {
        "brand": "discover", "country": "US", "funding": "credit",
        "behaviour": "success",
    },
    "30569309025904": {
        "brand": "diners", "country": "US", "funding": "credit",
        "behaviour": "success",
    },
    "3566002020360505": {
        "brand": "jcb", "country": "JP", "funding": "credit",
        "behaviour": "success",
    },
    "6200000000000005": {
        "brand": "unionpay", "country": "CN", "funding": "credit",
        "behaviour": "success",
    },
    # ---- Special behaviours ----
    "4000000000000002": {
        "brand": "visa", "country": "US", "funding": "credit",
        "behaviour": "card_declined",
        "decline_code": "card_declined",
        "decline_message": "Your card was declined.",
    },
    "4000000000009995": {
        "brand": "visa", "country": "US", "funding": "credit",
        "behaviour": "insufficient_funds",
        "decline_code": "insufficient_funds",
        "decline_message": "Your card has insufficient funds.",
    },
    "4000000000009989": {
        "brand": "visa", "country": "US", "funding": "credit",
        "behaviour": "lost_card",
        "decline_code": "lost_card",
        "decline_message": "This card has been reported lost.",
    },
    "4000000000009977": {
        "brand": "visa", "country": "US", "funding": "credit",
        "behaviour": "stolen_card",
        "decline_code": "stolen_card",
        "decline_message": "This card has been reported stolen.",
    },
    "4000000000003220": {
        "brand": "visa", "country": "US", "funding": "credit",
        "behaviour": "requires_action",
        "decline_code": "authentication_required",
        "decline_message": "This card requires 3D Secure authentication.",
    },
    "4100000000000001": {
        "brand": "visa", "country": "US", "funding": "credit",
        "behaviour": "fraudulent",
        "decline_code": "fraudulent",
        "decline_message": "This transaction was flagged as fraudulent.",
    },
}


def _lookup_card(card_number: str) -> Optional[Dict[str, Any]]:
    """Look up a card number in the test database.  Returns None if unknown."""
    if card_number in TEST_CARD_DATABASE:
        return TEST_CARD_DATABASE[card_number]
    return None


def _infer_card_from_number(card_number: str) -> Dict[str, Any]:
    """
    Infer brand, country, funding from a card number using IIN ranges.
    This is used for unknown card numbers.
    """
    first = card_number[0] if card_number else ""
    first_two = card_number[:2] if len(card_number) >= 2 else ""
    first_four = card_number[:4] if len(card_number) >= 4 else ""

    brand = "unknown"
    if first == "4":
        brand = "visa"
    elif first_two in ("51", "52", "53", "54", "55") or (
        len(card_number) >= 6 and 222100 <= int(card_number[:6]) <= 272099
    ):
        brand = "mastercard"
    elif first_two in ("34", "37"):
        brand = "amex"
    elif first_four in ("6011",) or first_two in ("65",) or (
        len(card_number) >= 3 and 644 <= int(card_number[:3]) <= 649
    ):
        brand = "discover"
    elif first_two in ("36", "38") or first_four == "3000":
        brand = "diners"
    elif first_four[:2] == "62":
        brand = "unionpay"

    return {
        "brand": brand,
        "country": "US",
        "funding": "credit",
        "behaviour": "success",
    }


# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

class Customer(BaseModel):
    """A customer object representing a buyer."""
    id: str = Field(default="", description="Unique identifier, prefix 'cus_'")
    name: str = Field(default="", max_length=256, description="Full name or business name")
    email: str = Field(default="", max_length=512, description="Email address")
    phone: str = Field(default="", max_length=20, description="Phone number")
    description: str = Field(default="", max_length=500, description="Arbitrary description")
    address_city: str = Field(default="", max_length=100, description="City")
    address_country: str = Field(default="", max_length=2, description="ISO 2-letter country code")
    address_line1: str = Field(default="", max_length=200, description="Address line 1")
    address_line2: str = Field(default="", max_length=200, description="Address line 2")
    address_postal_code: str = Field(default="", max_length=20, description="Postal code")
    address_state: str = Field(default="", max_length=100, description="State")
    balance: int = Field(default=0, description="Account balance in smallest currency unit")
    currency: str = Field(default="", description="Default currency (ISO 4217 lowercase)")
    delinquent: bool = Field(default=False, description="Whether customer has unpaid obligations")
    metadata: Dict[str, str] = Field(default={}, description="Key-value map, max 50 keys, each key/value max 500 chars")
    created: str = Field(default="", description="Creation timestamp")


class PaymentMethod(BaseModel):
    """A payment method (card or US bank account)."""
    id: str = Field(default="", description="Unique identifier, prefix 'pm_'")
    type: str = Field(default="card", description="One of 'card' or 'us_bank_account'")
    customer_id: Optional[str] = Field(default=None, description="ID of the Customer this PM is attached to")
    card_last4: str = Field(default="", description="Last 4 digits of card")
    card_brand: str = Field(default="", description="Card brand")
    card_exp_month: int = Field(default=0, ge=1, le=12, description="Expiration month")
    card_exp_year: int = Field(default=0, ge=2024, le=2034, description="Expiration year")
    card_fingerprint: str = Field(default="", description="Unique card fingerprint")
    card_funding: str = Field(default="", description="Funding type")
    card_country: str = Field(default="", description="Issuing country")
    us_bank_account_last4: str = Field(default="", description="Last 4 digits of bank account")
    us_bank_account_routing: str = Field(default="", max_length=9, min_length=0, description="Routing number, exactly 9 digits")
    us_bank_account_holder_type: str = Field(default="", description="Holder type: individual or company")
    us_bank_account_type: str = Field(default="", description="Account type: checking or savings")
    billing_details_name: str = Field(default="", max_length=256, description="Name on payment method")
    billing_details_email: str = Field(default="", max_length=512, description="Email on payment method")
    billing_details_phone: str = Field(default="", max_length=20, description="Phone on payment method")
    metadata: Dict[str, str] = Field(default={}, description="Key-value map, max 50 keys")
    created: str = Field(default="", description="Creation timestamp")

    # Internal: card behaviour info (not serialized in model_dump by default)
    _behaviour: str = "success"
    _card_info: Dict[str, Any] = {}


class PaymentIntent(BaseModel):
    """A PaymentIntent tracks the lifecycle of a payment."""
    id: str = Field(default="", description="Unique identifier, prefix 'pi_'")
    amount: int = Field(default=0, ge=50, le=99999999, description="Amount in smallest currency unit")
    amount_capturable: int = Field(default=0, description="Remaining amount that can be captured")
    amount_received: int = Field(default=0, description="Amount already captured/received")
    currency: str = Field(default="usd", description="ISO 4217 lowercase currency code")
    customer_id: Optional[str] = Field(default=None, description="ID of the Customer")
    payment_method_id: Optional[str] = Field(default=None, description="ID of the PaymentMethod used")
    status: str = Field(default="requires_payment_method",
                        description="State machine status")
    capture_method: str = Field(default="automatic", description="Either 'automatic' or 'manual'")
    confirmation_method: str = Field(default="automatic", description="Either 'automatic' or 'manual'")
    description: str = Field(default="", max_length=500, description="Arbitrary description")
    receipt_email: str = Field(default="", max_length=800, description="Email to send receipt to")
    statement_descriptor: str = Field(default="", max_length=22, description="Text on customer statement")
    statement_descriptor_suffix: str = Field(default="", max_length=22, description="Suffix for card charges")
    setup_future_usage: Optional[str] = Field(default=None, description="One of 'on_session', 'off_session', or null")
    shipping_name: str = Field(default="", description="Shipping recipient name")
    shipping_address: str = Field(default="", description="Shipping address (serialized object)")
    last_payment_error_code: str = Field(default="", description="Error code from last failed confirmation")
    last_payment_error_message: str = Field(default="", description="Error message from last failed confirmation")
    latest_charge_id: Optional[str] = Field(default=None, description="ID of the Charge created on success")
    cancellation_reason: Optional[str] = Field(default=None,
                                                description="One of duplicate, fraudulent, requested_by_customer, abandoned")
    canceled_at: Optional[str] = Field(default=None, description="Timestamp when canceled")
    metadata: Dict[str, str] = Field(default={}, description="Key-value map, max 50 keys")
    created: str = Field(default="", description="Creation timestamp")


class Charge(BaseModel):
    """A charge represents a successful payment."""
    id: str = Field(default="", description="Unique identifier, prefix 'ch_'")
    amount: int = Field(default=0, description="Amount charged")
    amount_captured: int = Field(default=0, description="Amount successfully captured")
    amount_refunded: int = Field(default=0, description="Amount refunded so far")
    currency: str = Field(default="usd", description="ISO 4217 currency code")
    customer_id: Optional[str] = Field(default=None, description="ID of the Customer charged")
    payment_intent_id: Optional[str] = Field(default=None, description="ID of the parent PaymentIntent")
    payment_method_id: Optional[str] = Field(default=None, description="Payment method used")
    status: str = Field(default="succeeded", description="One of succeeded, pending, failed")
    captured: bool = Field(default=False, description="Whether the charge was captured")
    refunded: bool = Field(default=False, description="True if fully refunded")
    disputed: bool = Field(default=False, description="Whether this charge is disputed")
    description: str = Field(default="", max_length=500, description="Description")
    receipt_email: str = Field(default="", description="Email for receipt")
    receipt_url: str = Field(default="", description="URL to view receipt")
    failure_code: str = Field(default="", description="Failure code if charge failed")
    failure_message: str = Field(default="", description="Failure message if charge failed")
    outcome_network_status: str = Field(default="approved_by_network", description="Network status from card network")
    outcome_risk_level: str = Field(default="normal", description="Risk level: normal, elevated, highest")
    outcome_risk_score: int = Field(default=0, ge=0, le=100, description="Risk score 0-100")
    billing_details_name: str = Field(default="", description="Billing name")
    billing_details_email: str = Field(default="", description="Billing email")
    payment_method_details_brand: str = Field(default="", description="Card brand used")
    payment_method_details_last4: str = Field(default="", description="Last 4 digits of card")
    metadata: Dict[str, str] = Field(default={}, description="Key-value map")
    created: str = Field(default="", description="Creation timestamp")


class Refund(BaseModel):
    """A refund for a charge."""
    id: str = Field(default="", description="Unique identifier, prefix 're_'")
    amount: int = Field(default=0, gt=0, description="Amount refunded, must be > 0")
    charge_id: str = Field(default="", description="ID of the Charge being refunded")
    payment_intent_id: Optional[str] = Field(default=None, description="ID of the PaymentIntent")
    currency: str = Field(default="usd", description="ISO 4217 currency code")
    status: str = Field(default="succeeded", description="One of pending, succeeded, failed, canceled")
    reason: Optional[str] = Field(default=None,
                                   description="Reason: duplicate, fraudulent, requested_by_customer")
    failure_reason: str = Field(default="", description="Failure reason if refund failed")
    metadata: Dict[str, str] = Field(default={}, description="Key-value map")
    created: str = Field(default="", description="Creation timestamp")


class Dispute(BaseModel):
    """A dispute represents a customer challenge on a charge."""
    id: str = Field(default="", description="Unique identifier, prefix 'du_'")
    amount: int = Field(default=0, description="Disputed amount")
    charge_id: str = Field(default="", description="ID of the disputed Charge")
    payment_intent_id: Optional[str] = Field(default=None, description="ID of the PaymentIntent")
    currency: str = Field(default="usd", description="ISO 4217 currency code")
    reason: str = Field(default="fraudulent",
                        description="Dispute reason: fraudulent, product_not_received, etc.")
    status: str = Field(default="needs_response",
                        description="Dispute status")
    evidence_product_description: str = Field(default="", description="Product description for evidence")
    evidence_customer_name: str = Field(default="", description="Customer name evidence")
    evidence_customer_email: str = Field(default="", description="Customer email evidence")
    evidence_billing_address: str = Field(default="", description="Billing address evidence")
    evidence_shipping_address: str = Field(default="", description="Shipping address evidence")
    evidence_shipping_tracking: str = Field(default="", description="Tracking number evidence")
    evidence_receipt: str = Field(default="", description="Receipt evidence")
    evidence_uncategorized_text: str = Field(default="", description="Additional evidence text")
    evidence_details_due_by: str = Field(default="", description="Deadline to submit evidence")
    evidence_details_has_evidence: bool = Field(default=False, description="Whether evidence submitted")
    evidence_details_past_due: bool = Field(default=False, description="Whether deadline passed")
    evidence_details_submission_count: int = Field(default=0, ge=0, description="Number of evidence submissions")
    metadata: Dict[str, str] = Field(default={}, description="Key-value map")
    created: str = Field(default="", description="Creation timestamp")


class BalanceTransaction(BaseModel):
    """A balance transaction tracks the financial impact of an operation."""
    id: str = Field(default="", description="Unique identifier, prefix 'txn_'")
    amount: int = Field(default=0, description="Gross amount (positive in, negative out)")
    currency: str = Field(default="usd", description="ISO 4217 currency code")
    net: int = Field(default=0, description="Net impact after fees")
    fee: int = Field(default=0, description="Fees assessed")
    fee_details: _List[Dict[str, Any]] = Field(default=[], description="Breakdown of fees")
    type: str = Field(default="charge", description="Transaction type")
    status: str = Field(default="available", description="available or pending")
    source_id: str = Field(default="", description="ID of the source object")
    description: str = Field(default="", description="Description")
    created: str = Field(default="", description="Creation timestamp")


class PaymentHubScenario(BaseModel):
    """Top-level scenario model holding the full PaymentHub state."""
    current_time: str = Field(default="", description="Current time as ISO-8601 string")
    customers: Dict[str, Customer] = Field(default={}, description="Customers keyed by ID")
    payment_methods: Dict[str, PaymentMethod] = Field(default={}, description="PaymentMethods keyed by ID")
    payment_intents: Dict[str, PaymentIntent] = Field(default={}, description="PaymentIntents keyed by ID")
    charges: Dict[str, Charge] = Field(default={}, description="Charges keyed by ID")
    refunds: Dict[str, Refund] = Field(default={}, description="Refunds keyed by ID")
    disputes: Dict[str, Dispute] = Field(default={}, description="Disputes keyed by ID")
    balance_transactions: Dict[str, BalanceTransaction] = Field(default={},
                                                                 description="BalanceTransactions keyed by ID")


DATABASE_SCHEMA = [
    Customer,
    PaymentMethod,
    PaymentIntent,
    Charge,
    Refund,
    Dispute,
    BalanceTransaction,
    PaymentHubScenario,
]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class PaymentHub:
    """A payment processing environment inspired by Stripe's API."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = PaymentHubScenario(**config)
        if not self.config.current_time:
            self.config.current_time = _timestamp_utc()

    # -----------------------------------------------------------------------
    # Internal helpers
    # -----------------------------------------------------------------------

    def _next_id(self, prefix: str) -> str:
        return _generate_id(prefix)

    def _timestamp(self) -> str:
        return _timestamp_utc()

    def _get_customer(self, customer_id: str) -> Customer:
        if customer_id not in self.config.customers:
            raise ValueError(f"resource_missing: Customer '{customer_id}' not found")
        return self.config.customers[customer_id]

    def _get_payment_method(self, pm_id: str) -> PaymentMethod:
        if pm_id not in self.config.payment_methods:
            raise ValueError(f"resource_missing: PaymentMethod '{pm_id}' not found")
        return self.config.payment_methods[pm_id]

    def _get_payment_intent(self, pi_id: str) -> PaymentIntent:
        if pi_id not in self.config.payment_intents:
            raise ValueError(f"resource_missing: PaymentIntent '{pi_id}' not found")
        return self.config.payment_intents[pi_id]

    def _get_charge(self, charge_id: str) -> Charge:
        if charge_id not in self.config.charges:
            raise ValueError(f"resource_missing: Charge '{charge_id}' not found")
        return self.config.charges[charge_id]

    def _get_refund(self, refund_id: str) -> Refund:
        if refund_id not in self.config.refunds:
            raise ValueError(f"resource_missing: Refund '{refund_id}' not found")
        return self.config.refunds[refund_id]

    def _get_dispute(self, dispute_id: str) -> Dispute:
        if dispute_id not in self.config.disputes:
            raise ValueError(f"resource_missing: Dispute '{dispute_id}' not found")
        return self.config.disputes[dispute_id]

    def _paginate(self, items: Dict[str, Any], limit: int = 10,
                  starting_after: Optional[str] = None,
                  ending_before: Optional[str] = None) -> Dict[str, Any]:
        """Common pagination helper. items is a dict of model objects keyed by ID."""
        sorted_keys = sorted(items.keys())

        if starting_after:
            try:
                idx = sorted_keys.index(starting_after) + 1
                sorted_keys = sorted_keys[idx:]
            except ValueError:
                sorted_keys = []
        if ending_before:
            try:
                idx = sorted_keys.index(ending_before)
                sorted_keys = sorted_keys[:idx]
            except ValueError:
                sorted_keys = []

        limit = max(1, min(limit, 100))
        page_keys = sorted_keys[:limit]
        # Convert model objects to dictionaries
        data = [items[k].model_dump() for k in page_keys]
        has_more = len(sorted_keys) > limit

        return {
            "object": "list",
            "data": data,
            "has_more": has_more,
            "url": "/v1/...",
        }

    def _count_customer_payment_methods(self, customer_id: str) -> int:
        """Count how many payment methods are currently attached to a customer."""
        count = 0
        for pm in self.config.payment_methods.values():
            if pm.customer_id == customer_id:
                count += 1
        return count

    def _create_charge(self, pi: PaymentIntent, pm: PaymentMethod,
                       captured: bool = True) -> Charge:
        """Create a Charge object for a successful payment intent."""
        charge_id = self._next_id("ch")
        now = self._timestamp()
        charge = Charge(
            id=charge_id,
            amount=pi.amount,
            amount_captured=pi.amount if captured else 0,
            amount_refunded=0,
            currency=pi.currency,
            customer_id=pi.customer_id,
            payment_intent_id=pi.id,
            payment_method_id=pm.id,
            status="succeeded",
            captured=captured,
            refunded=False,
            disputed=False,
            description=pi.description,
            receipt_email=pi.receipt_email,
            receipt_url=f"https://pay.stripe.com/receipt/{charge_id}",
            outcome_network_status="approved_by_network",
            outcome_risk_level="normal",
            outcome_risk_score=0,
            billing_details_name=pm.billing_details_name,
            billing_details_email=pm.billing_details_email,
            payment_method_details_brand=pm.card_brand,
            payment_method_details_last4=pm.card_last4,
            metadata=dict(pi.metadata),
            created=now,
        )
        self.config.charges[charge_id] = charge

        # Create a balance transaction for the charge
        txn_id = self._next_id("txn")
        fee = int(pi.amount * 0.029) + 30  # 2.9% + $0.30 in cents
        txn = BalanceTransaction(
            id=txn_id,
            amount=pi.amount,
            currency=pi.currency,
            net=pi.amount - fee,
            fee=fee,
            fee_details=[{"type": "stripe_fee", "amount": fee, "application": None,
                          "description": "Stripe processing fees"}],
            type="charge",
            status="available",
            source_id=charge_id,
            description=f"Charge for {pi.description or 'payment'}",
            created=now,
        )
        self.config.balance_transactions[txn_id] = txn

        return charge

    def _process_card_behaviour(self, pm: PaymentMethod, card_info: Dict[str, Any]) -> Dict[str, Any]:
        """
        Simulate the card behaviour: success, card_declined, requires_action, fraudulent, etc.
        Returns a dict with 'outcome' and optional information.
        """
        behaviour = card_info.get("behaviour", "success")

        result = {
            "outcome": "success",
            "decline_code": None,
            "decline_message": None,
            "risk_level": "normal",
            "risk_score": 0,
            "network_status": "approved_by_network",
        }

        if behaviour == "success":
            return result

        elif behaviour == "card_declined":
            result["outcome"] = "failure"
            result["decline_code"] = card_info.get("decline_code", "card_declined")
            result["decline_message"] = card_info.get("decline_message", "Your card was declined.")
            result["network_status"] = "declined_by_network"

        elif behaviour == "insufficient_funds":
            result["outcome"] = "failure"
            result["decline_code"] = card_info.get("decline_code", "insufficient_funds")
            result["decline_message"] = card_info.get("decline_message", "Your card has insufficient funds.")
            result["network_status"] = "declined_by_network"

        elif behaviour == "lost_card":
            result["outcome"] = "failure"
            result["decline_code"] = card_info.get("decline_code", "lost_card")
            result["decline_message"] = card_info.get("decline_message", "This card has been reported lost.")
            result["network_status"] = "declined_by_network"

        elif behaviour == "stolen_card":
            result["outcome"] = "failure"
            result["decline_code"] = card_info.get("decline_code", "stolen_card")
            result["decline_message"] = card_info.get("decline_message", "This card has been reported stolen.")
            result["network_status"] = "declined_by_network"

        elif behaviour == "requires_action":
            result["outcome"] = "requires_action"
            result["decline_code"] = card_info.get("decline_code", "authentication_required")
            result["decline_message"] = card_info.get("decline_message", "This card requires 3D Secure authentication.")
            result["network_status"] = "pending"

        elif behaviour == "fraudulent":
            result["outcome"] = "fraudulent"
            result["decline_code"] = card_info.get("decline_code", "fraudulent")
            result["decline_message"] = card_info.get("decline_message", "This transaction was flagged as fraudulent.")
            result["risk_level"] = "highest"
            result["risk_score"] = 100
            result["network_status"] = "declined_by_network"

        return result

    def _confirm_pi(self, pi: PaymentIntent, pm: PaymentMethod) -> PaymentIntent:
        """
        Internal logic to confirm a PaymentIntent with a given payment method.
        Returns the updated PI (status may change).
        """
        # Retrieve the card info that was stored on the PM during creation
        card_info = getattr(pm, "_card_info", None)
        if card_info is None:
            card_info = {
                "behaviour": "success",
                "brand": pm.card_brand,
                "country": pm.card_country,
                "funding": pm.card_funding,
            }

        result = self._process_card_behaviour(pm, card_info)
        outcome = result["outcome"]

        if outcome == "success":
            # Payment succeeded
            charge = self._create_charge(pi, pm, captured=(pi.capture_method == "automatic"))
            pi.latest_charge_id = charge.id

            if pi.capture_method == "automatic":
                pi.status = "succeeded"
                pi.amount_received = pi.amount
                pi.amount_capturable = 0
                charge.amount_captured = pi.amount
            else:
                pi.status = "requires_capture"
                pi.amount_capturable = pi.amount
                pi.amount_received = 0

        elif outcome == "requires_action":
            pi.status = "requires_action"
            pi.last_payment_error_code = result["decline_code"]
            pi.last_payment_error_message = result["decline_message"]

        elif outcome == "fraudulent":
            pi.status = "requires_payment_method"
            pi.last_payment_error_code = result["decline_code"]
            pi.last_payment_error_message = result["decline_message"]

        else:  # failure
            pi.status = "requires_payment_method"
            pi.last_payment_error_code = result["decline_code"]
            pi.last_payment_error_message = result["decline_message"]

        # Update the PI's payment method
        pi.payment_method_id = pm.id

        return pi

    # -----------------------------------------------------------------------
    # @tool methods
    # -----------------------------------------------------------------------

    @tool
    def customer_create(self, name: str = None, email: str = None, phone: str = None,
                        description: str = None, address_city: str = None,
                        address_country: str = None, address_line1: str = None,
                        address_line2: str = None, address_postal_code: str = None,
                        address_state: str = None, balance: int = 0,
                        currency: str = None, metadata: dict = None) -> dict:
        """Create a new Customer.

        Args:
            name: Full name or business name (max 256 chars).
            email: Email address (max 512 chars, must contain '@').
            phone: Phone number (max 20 chars).
            description: Arbitrary description (max 500 chars).
            address_city: City (max 100 chars).
            address_country: ISO 2-letter country code.
            address_line1: Address line 1 (max 200 chars).
            address_line2: Address line 2 (max 200 chars).
            address_postal_code: Postal code (max 20 chars).
            address_state: State (max 100 chars).
            balance: Account balance in smallest currency unit.
            currency: Default currency (ISO 4217 lowercase).
            metadata: Key-value map (max 50 keys, each key/value max 500 chars).

        Returns:
            The created Customer object as a dictionary.
        """
        if name is not None and len(name) > 256:
            raise ValueError("name must be at most 256 characters")
        if email is not None:
            if len(email) > 512:
                raise ValueError("email must be at most 512 characters")
            if "@" not in email:
                raise ValueError("email must contain '@'")
        if phone is not None and len(phone) > 20:
            raise ValueError("phone must be at most 20 characters")
        if description is not None and len(description) > 500:
            raise ValueError("description must be at most 500 characters")
        if address_city is not None and len(address_city) > 100:
            raise ValueError("address_city must be at most 100 characters")
        if address_line1 is not None and len(address_line1) > 200:
            raise ValueError("address_line1 must be at most 200 characters")
        if address_line2 is not None and len(address_line2) > 200:
            raise ValueError("address_line2 must be at most 200 characters")
        if address_postal_code is not None and len(address_postal_code) > 20:
            raise ValueError("address_postal_code must be at most 20 characters")
        if address_state is not None and len(address_state) > 100:
            raise ValueError("address_state must be at most 100 characters")
        if metadata is not None:
            if len(metadata) > 50:
                raise ValueError("metadata must have at most 50 keys")
            for k, v in metadata.items():
                if len(k) > 500 or len(str(v)) > 500:
                    raise ValueError("metadata keys and values must be at most 500 characters")

        now = self._timestamp()
        cid = self._next_id("cus")
        customer = Customer(
            id=cid,
            name=name or "",
            email=email or "",
            phone=phone or "",
            description=description or "",
            address_city=address_city or "",
            address_country=address_country or "",
            address_line1=address_line1 or "",
            address_line2=address_line2 or "",
            address_postal_code=address_postal_code or "",
            address_state=address_state or "",
            balance=balance,
            currency=currency or "",
            delinquent=False,
            metadata=metadata or {},
            created=now,
        )
        self.config.customers[cid] = customer
        return customer.model_dump()

    @tool
    def customer_update(self, customer_id: str = None, name: str = None,
                        email: str = None, phone: str = None,
                        description: str = None, address_city: str = None,
                        address_country: str = None, address_line1: str = None,
                        address_line2: str = None, address_postal_code: str = None,
                        address_state: str = None, balance: int = None,
                        currency: str = None, metadata: dict = None) -> dict:
        """Update an existing Customer.

        Args:
            customer_id: ID of the Customer to update.
            name: New name (max 256 chars).
            email: New email (max 512 chars, must contain '@').
            phone: New phone (max 20 chars).
            description: New description (max 500 chars).
            address_city: New city.
            address_country: New country code.
            address_line1: New address line 1.
            address_line2: New address line 2.
            address_postal_code: New postal code.
            address_state: New state.
            balance: New balance.
            currency: New default currency.
            metadata: New metadata (merges with existing).

        Returns:
            The updated Customer object as a dictionary.
        """
        customer = self._get_customer(customer_id)

        if name is not None:
            if len(name) > 256:
                raise ValueError("name must be at most 256 characters")
            customer.name = name
        if email is not None:
            if len(email) > 512:
                raise ValueError("email must be at most 512 characters")
            if "@" not in email:
                raise ValueError("email must contain '@'")
            customer.email = email
        if phone is not None:
            if len(phone) > 20:
                raise ValueError("phone must be at most 20 characters")
            customer.phone = phone
        if description is not None:
            if len(description) > 500:
                raise ValueError("description must be at most 500 characters")
            customer.description = description
        if address_city is not None:
            if len(address_city) > 100:
                raise ValueError("address_city must be at most 100 characters")
            customer.address_city = address_city
        if address_country is not None:
            customer.address_country = address_country
        if address_line1 is not None:
            if len(address_line1) > 200:
                raise ValueError("address_line1 must be at most 200 characters")
            customer.address_line1 = address_line1
        if address_line2 is not None:
            if len(address_line2) > 200:
                raise ValueError("address_line2 must be at most 200 characters")
            customer.address_line2 = address_line2
        if address_postal_code is not None:
            if len(address_postal_code) > 20:
                raise ValueError("address_postal_code must be at most 20 characters")
            customer.address_postal_code = address_postal_code
        if address_state is not None:
            if len(address_state) > 100:
                raise ValueError("address_state must be at most 100 characters")
            customer.address_state = address_state
        if balance is not None:
            customer.balance = balance
        if currency is not None:
            customer.currency = currency
        if metadata is not None:
            if len(metadata) > 50:
                raise ValueError("metadata must have at most 50 keys")
            for k, v in metadata.items():
                if len(k) > 500 or len(str(v)) > 500:
                    raise ValueError("metadata keys and values must be at most 500 characters")
            customer.metadata.update(metadata)

        return customer.model_dump()

    @tool
    def customer_retrieve(self, customer_id: str = None) -> dict:
        """Retrieve a Customer by ID.

        Args:
            customer_id: ID of the Customer to retrieve.

        Returns:
            The Customer object as a dictionary.
        """
        customer = self._get_customer(customer_id)
        return customer.model_dump()

    @tool
    def customer_list(self, limit: int = 10, starting_after: str = None,
                      ending_before: str = None) -> dict:
        """List Customers with pagination.

        Args:
            limit: Max results (1-100).
            starting_after: Cursor for pagination, ID to start after.
            ending_before: Cursor for pagination, ID to end before.

        Returns:
            A list object with data and has_more flag.
        """
        return self._paginate(self.config.customers, limit=limit,
                              starting_after=starting_after,
                              ending_before=ending_before)

    @tool
    def payment_method_create(self, type: str = None, card_number: str = None,
                              card_exp_month: int = None, card_exp_year: int = None,
                              card_cvc: str = None,
                              billing_details_name: str = None,
                              billing_details_email: str = None,
                              billing_details_phone: str = None,
                              us_bank_account_account_number: str = None,
                              us_bank_account_routing_number: str = None,
                              us_bank_account_account_holder_type: str = None,
                              us_bank_account_account_type: str = None,
                              metadata: dict = None) -> dict:
        """Create a new PaymentMethod.

        Args:
            type: Type: 'card' or 'us_bank_account'.
            card_number: Card number (required for card type, must pass Luhn).
            card_exp_month: Expiration month (1-12, required for card).
            card_exp_year: Expiration year (2024-2034, required for card).
            card_cvc: CVC code (optional).
            billing_details_name: Name on payment method (max 256 chars).
            billing_details_email: Email on payment method (max 512 chars).
            billing_details_phone: Phone on payment method (max 20 chars).
            us_bank_account_account_number: Bank account number (required for us_bank_account).
            us_bank_account_routing_number: Routing number, exactly 9 digits.
            us_bank_account_account_holder_type: Holder type: individual or company.
            us_bank_account_account_type: Account type: checking or savings.
            metadata: Key-value map (max 50 keys).

        Returns:
            The created PaymentMethod object as a dictionary.
        """
        if type not in ("card", "us_bank_account"):
            raise ValueError("type must be 'card' or 'us_bank_account'")

        if metadata is not None and len(metadata) > 50:
            raise ValueError("metadata must have at most 50 keys")

        now = self._timestamp()
        pm_id = self._next_id("pm")

        pm = PaymentMethod(
            id=pm_id,
            type=type,
            created=now,
            metadata=metadata or {},
        )

        if billing_details_name is not None:
            if len(billing_details_name) > 256:
                raise ValueError("billing_details_name must be at most 256 characters")
            pm.billing_details_name = billing_details_name
        if billing_details_email is not None:
            if len(billing_details_email) > 512:
                raise ValueError("billing_details_email must be at most 512 characters")
            pm.billing_details_email = billing_details_email
        if billing_details_phone is not None:
            if len(billing_details_phone) > 20:
                raise ValueError("billing_details_phone must be at most 20 characters")
            pm.billing_details_phone = billing_details_phone

        if type == "card":
            if not card_number:
                raise ValueError("card_number is required for card type")
            card_number_clean = re.sub(r'[\s\-]', '', card_number)
            if not _luhn_checksum(card_number_clean):
                raise ValueError("card_number failed Luhn check")

            if card_exp_month is None or card_exp_year is None:
                raise ValueError("card_exp_month and card_exp_year are required for card type")

            if card_exp_month < 1 or card_exp_month > 12:
                raise ValueError("card_exp_month must be between 1 and 12")
            if card_exp_year < 2024 or card_exp_year > 2034:
                raise ValueError("card_exp_year must be between 2024 and 2034")

            card_info = _lookup_card(card_number_clean)
            if card_info is None:
                card_info = _infer_card_from_number(card_number_clean)

            pm.card_last4 = card_number_clean[-4:]
            pm.card_brand = card_info["brand"]
            pm.card_country = card_info.get("country", "US")
            pm.card_funding = card_info.get("funding", "credit")
            pm.card_exp_month = card_exp_month
            pm.card_exp_year = card_exp_year
            pm.card_fingerprint = _fingerprint(card_number_clean)

            # Store behaviour info on the PM for later use during confirmation
            pm._behaviour = card_info.get("behaviour", "success")
            pm._card_info = card_info

        elif type == "us_bank_account":
            if not us_bank_account_account_number:
                raise ValueError("us_bank_account_account_number is required for us_bank_account type")
            if not us_bank_account_routing_number:
                raise ValueError("us_bank_account_routing_number is required for us_bank_account type")
            if len(us_bank_account_routing_number) != 9 or not us_bank_account_routing_number.isdigit():
                raise ValueError("routing_number must be exactly 9 digits")

            account_last4 = us_bank_account_account_number[-4:] if len(us_bank_account_account_number) >= 4 else us_bank_account_account_number
            pm.us_bank_account_last4 = account_last4
            pm.us_bank_account_routing = us_bank_account_routing_number
            pm.us_bank_account_holder_type = us_bank_account_account_holder_type or ""
            pm.us_bank_account_type = us_bank_account_account_type or ""
            pm._behaviour = "success"
            pm._card_info = {"behaviour": "success"}

        self.config.payment_methods[pm_id] = pm
        return pm.model_dump()

    @tool
    def payment_method_attach(self, payment_method_id: str = None,
                              customer_id: str = None) -> dict:
        """Attach a PaymentMethod to a Customer.

        Args:
            payment_method_id: ID of the PaymentMethod to attach.
            customer_id: ID of the Customer to attach to.

        Returns:
            The PaymentMethod with customer_id set.
        """
        pm = self._get_payment_method(payment_method_id)
        self._get_customer(customer_id)

        if pm.customer_id is not None and pm.customer_id != customer_id:
            raise ValueError(f"PaymentMethod '{payment_method_id}' is already attached to a different customer")

        if self._count_customer_payment_methods(customer_id) >= 10:
            raise ValueError(f"Customer '{customer_id}' already has 10 payment methods attached")

        pm.customer_id = customer_id
        return pm.model_dump()

    @tool
    def payment_method_detach(self, payment_method_id: str = None) -> dict:
        """Detach a PaymentMethod from its Customer.

        Args:
            payment_method_id: ID of the PaymentMethod to detach.

        Returns:
            The PaymentMethod with customer_id set to null.
        """
        pm = self._get_payment_method(payment_method_id)
        pm.customer_id = None
        return pm.model_dump()

    @tool
    def payment_method_update(self, payment_method_id: str = None,
                              billing_details_name: str = None,
                              billing_details_email: str = None,
                              billing_details_phone: str = None,
                              metadata: dict = None) -> dict:
        """Update a PaymentMethod. Only allowed if attached to a Customer.

        Args:
            payment_method_id: ID of the PaymentMethod to update.
            billing_details_name: New billing name.
            billing_details_email: New billing email.
            billing_details_phone: New billing phone.
            metadata: New metadata (merges with existing).

        Returns:
            The updated PaymentMethod.
        """
        pm = self._get_payment_method(payment_method_id)

        if pm.customer_id is None:
            raise ValueError(f"PaymentMethod '{payment_method_id}' is not attached to any customer")

        if billing_details_name is not None:
            if len(billing_details_name) > 256:
                raise ValueError("billing_details_name must be at most 256 characters")
            pm.billing_details_name = billing_details_name
        if billing_details_email is not None:
            if len(billing_details_email) > 512:
                raise ValueError("billing_details_email must be at most 512 characters")
            pm.billing_details_email = billing_details_email
        if billing_details_phone is not None:
            if len(billing_details_phone) > 20:
                raise ValueError("billing_details_phone must be at most 20 characters")
            pm.billing_details_phone = billing_details_phone
        if metadata is not None:
            if len(metadata) > 50:
                raise ValueError("metadata must have at most 50 keys")
            pm.metadata.update(metadata)

        return pm.model_dump()

    @tool
    def payment_method_retrieve(self, payment_method_id: str = None) -> dict:
        """Retrieve a PaymentMethod by ID.

        Args:
            payment_method_id: ID of the PaymentMethod.

        Returns:
            The PaymentMethod object.
        """
        pm = self._get_payment_method(payment_method_id)
        return pm.model_dump()

    @tool
    def payment_intent_create(self, amount: int = None, currency: str = None,
                              customer_id: str = None, payment_method_id: str = None,
                              capture_method: str = "automatic",
                              confirmation_method: str = "automatic",
                              description: str = None, receipt_email: str = None,
                              statement_descriptor: str = None,
                              statement_descriptor_suffix: str = None,
                              setup_future_usage: str = None,
                              shipping_name: str = None,
                              shipping_address: str = None,
                              metadata: dict = None,
                              confirm: bool = False) -> dict:
        """Create a new PaymentIntent.

        Args:
            amount: Amount in smallest currency unit (min $0.50 USD equivalent, max 99,999,999).
            currency: ISO 4217 lowercase currency code.
            customer_id: Existing Customer ID.
            payment_method_id: Existing PaymentMethod ID.
            capture_method: 'automatic' or 'manual'.
            confirmation_method: 'automatic' or 'manual'.
            description: Description (max 500 chars).
            receipt_email: Email for receipt (max 800 chars).
            statement_descriptor: Text on statement (max 22 chars).
            statement_descriptor_suffix: Suffix on statement (max 22 chars).
            setup_future_usage: 'on_session' or 'off_session'.
            shipping_name: Shipping recipient name.
            shipping_address: Shipping address (serialized object).
            metadata: Key-value map.
            confirm: If true, attempt confirmation immediately.

        Returns:
            The PaymentIntent object.
        """
        if amount is None:
            raise ValueError("amount is required")
        if currency is None:
            raise ValueError("currency is required")

        if amount < 50:
            raise ValueError("amount must be at least 50 (minimum $0.50 USD equivalent)")
        if amount > 99999999:
            raise ValueError("amount must not exceed 99,999,999")

        if capture_method not in ("automatic", "manual"):
            raise ValueError("capture_method must be 'automatic' or 'manual'")
        if confirmation_method not in ("automatic", "manual"):
            raise ValueError("confirmation_method must be 'automatic' or 'manual'")

        if description is not None and len(description) > 500:
            raise ValueError("description must be at most 500 characters")
        if receipt_email is not None and len(receipt_email) > 800:
            raise ValueError("receipt_email must be at most 800 characters")
        if statement_descriptor is not None and len(statement_descriptor) > 22:
            raise ValueError("statement_descriptor must be at most 22 characters")
        if statement_descriptor_suffix is not None and len(statement_descriptor_suffix) > 22:
            raise ValueError("statement_descriptor_suffix must be at most 22 characters")
        if setup_future_usage is not None and setup_future_usage not in ("on_session", "off_session"):
            raise ValueError("setup_future_usage must be 'on_session', 'off_session', or null")

        if customer_id is not None:
            self._get_customer(customer_id)

        if payment_method_id is not None:
            pm = self._get_payment_method(payment_method_id)
            if pm.customer_id is not None and customer_id is not None and pm.customer_id != customer_id:
                raise ValueError(f"PaymentMethod '{payment_method_id}' is attached to a different customer")

        now = self._timestamp()
        pi_id = self._next_id("pi")

        pi = PaymentIntent(
            id=pi_id,
            amount=amount,
            amount_capturable=0,
            amount_received=0,
            currency=currency.lower(),
            customer_id=customer_id,
            payment_method_id=payment_method_id if not confirm else None,
            status="requires_payment_method",
            capture_method=capture_method,
            confirmation_method=confirmation_method,
            description=description or "",
            receipt_email=receipt_email or "",
            statement_descriptor=statement_descriptor or "",
            statement_descriptor_suffix=statement_descriptor_suffix or "",
            setup_future_usage=setup_future_usage,
            shipping_name=shipping_name or "",
            shipping_address=shipping_address or "",
            metadata=metadata or {},
            created=now,
        )
        self.config.payment_intents[pi_id] = pi

        if confirm and payment_method_id:
            pm = self._get_payment_method(payment_method_id)
            pi = self._confirm_pi(pi, pm)

        return pi.model_dump()

    @tool
    def payment_intent_retrieve(self, payment_intent_id: str = None) -> dict:
        """Retrieve a PaymentIntent by ID.

        Args:
            payment_intent_id: ID of the PaymentIntent.

        Returns:
            The PaymentIntent object.
        """
        pi = self._get_payment_intent(payment_intent_id)
        return pi.model_dump()

    @tool
    def payment_intent_update(self, payment_intent_id: str = None,
                              amount: int = None, currency: str = None,
                              customer_id: str = None, payment_method_id: str = None,
                              description: str = None, receipt_email: str = None,
                              setup_future_usage: str = None,
                              shipping_name: str = None,
                              shipping_address: str = None,
                              metadata: dict = None) -> dict:
        """Update a PaymentIntent. Cannot update if status is succeeded or canceled.

        Args:
            payment_intent_id: ID of the PaymentIntent.
            amount: New amount.
            currency: New currency.
            customer_id: New customer ID.
            payment_method_id: New payment method ID.
            description: New description.
            receipt_email: New receipt email.
            setup_future_usage: New setup future usage.
            shipping_name: New shipping name.
            shipping_address: New shipping address.
            metadata: New metadata (merges with existing).

        Returns:
            The updated PaymentIntent.
        """
        pi = self._get_payment_intent(payment_intent_id)

        if pi.status in ("succeeded", "canceled"):
            raise ValueError(f"Cannot update PaymentIntent in '{pi.status}' status")

        if amount is not None:
            if amount < 50 or amount > 99999999:
                raise ValueError("amount must be between 50 and 99,999,999")
            pi.amount = amount
        if currency is not None:
            pi.currency = currency.lower()
        if customer_id is not None:
            self._get_customer(customer_id)
            pi.customer_id = customer_id
        if payment_method_id is not None:
            self._get_payment_method(payment_method_id)
            pi.payment_method_id = payment_method_id
        if description is not None:
            if len(description) > 500:
                raise ValueError("description must be at most 500 characters")
            pi.description = description
        if receipt_email is not None:
            if len(receipt_email) > 800:
                raise ValueError("receipt_email must be at most 800 characters")
            pi.receipt_email = receipt_email
        if setup_future_usage is not None:
            if setup_future_usage not in ("on_session", "off_session"):
                raise ValueError("setup_future_usage must be 'on_session', 'off_session', or null")
            pi.setup_future_usage = setup_future_usage
        if shipping_name is not None:
            pi.shipping_name = shipping_name
        if shipping_address is not None:
            pi.shipping_address = shipping_address
        if metadata is not None:
            pi.metadata.update(metadata)

        return pi.model_dump()

    @tool
    def payment_intent_confirm(self, payment_intent_id: str = None,
                               payment_method_id: str = None,
                               receipt_email: str = None,
                               return_url: str = None) -> dict:
        """Confirm a PaymentIntent.

        The PI must be in requires_payment_method or requires_confirmation status.
        Based on the card number, the confirmation may succeed, fail, require action,
        or trigger fraud.

        Args:
            payment_intent_id: ID of the PaymentIntent to confirm.
            payment_method_id: PaymentMethod ID to use (optional, can be already set).
            receipt_email: Override receipt email.
            return_url: URL for redirect-based authentication.

        Returns:
            The PaymentIntent with updated status.
        """
        pi = self._get_payment_intent(payment_intent_id)

        if pi.status not in ("requires_payment_method", "requires_confirmation"):
            raise ValueError(f"Cannot confirm PaymentIntent in '{pi.status}' status. "
                             "Must be 'requires_payment_method' or 'requires_confirmation'.")

        pm_id = payment_method_id or pi.payment_method_id
        if pm_id is None:
            raise ValueError("No payment method provided")

        pm = self._get_payment_method(pm_id)

        if receipt_email is not None:
            if len(receipt_email) > 800:
                raise ValueError("receipt_email must be at most 800 characters")
            pi.receipt_email = receipt_email

        pi.payment_method_id = pm_id
        pi = self._confirm_pi(pi, pm)

        return pi.model_dump()

    @tool
    def payment_intent_capture(self, payment_intent_id: str = None,
                               amount_to_capture: int = None,
                               metadata: dict = None) -> dict:
        """Capture a PaymentIntent that is in requires_capture status.

        Can capture a partial amount. Updates the charge accordingly.

        Args:
            payment_intent_id: ID of the PaymentIntent to capture.
            amount_to_capture: Amount to capture (must be ≤ amount_capturable).
            metadata: Metadata for the capture.

        Returns:
            The updated PaymentIntent.
        """
        pi = self._get_payment_intent(payment_intent_id)

        if pi.status != "requires_capture":
            raise ValueError(f"Cannot capture PaymentIntent in '{pi.status}' status. "
                             "Must be 'requires_capture'.")

        if amount_to_capture is None:
            amount_to_capture = pi.amount_capturable
        if amount_to_capture <= 0:
            raise ValueError("amount_to_capture must be positive")
        if amount_to_capture > pi.amount_capturable:
            raise ValueError("amount_to_capture exceeds amount_capturable")

        if pi.latest_charge_id:
            charge = self._get_charge(pi.latest_charge_id)
            charge.amount_captured += amount_to_capture
            charge.captured = True
        else:
            pm_id = pi.payment_method_id
            if pm_id:
                pm = self._get_payment_method(pm_id)
                charge = self._create_charge(pi, pm, captured=True)
                charge.amount_captured = amount_to_capture
                pi.latest_charge_id = charge.id
            else:
                raise ValueError("Cannot capture: no payment method on intent")

        pi.amount_capturable -= amount_to_capture
        pi.amount_received += amount_to_capture

        if metadata:
            pi.metadata.update(metadata)

        if pi.amount_capturable == 0:
            pi.status = "succeeded"

        return pi.model_dump()

    @tool
    def payment_intent_cancel(self, payment_intent_id: str = None,
                              cancellation_reason: str = None) -> dict:
        """Cancel a PaymentIntent.

        Allowed only from non-final states.

        Args:
            payment_intent_id: ID of the PaymentIntent to cancel.
            cancellation_reason: Reason: duplicate, fraudulent, requested_by_customer, abandoned.

        Returns:
            The canceled PaymentIntent.
        """
        pi = self._get_payment_intent(payment_intent_id)

        allowed_statuses = {"requires_payment_method", "requires_confirmation",
                            "requires_action", "processing", "requires_capture"}
        if pi.status not in allowed_statuses:
            raise ValueError(f"Cannot cancel PaymentIntent in '{pi.status}' status. "
                             "Must be one of: requires_payment_method, requires_confirmation, "
                             "requires_action, processing, requires_capture.")

        if cancellation_reason is not None and cancellation_reason not in (
            "duplicate", "fraudulent", "requested_by_customer", "abandoned"
        ):
            raise ValueError("cancellation_reason must be one of: duplicate, fraudulent, "
                             "requested_by_customer, abandoned")

        pi.status = "canceled"
        pi.cancellation_reason = cancellation_reason
        pi.canceled_at = self._timestamp()

        return pi.model_dump()

    @tool
    def charge_retrieve(self, charge_id: str = None) -> dict:
        """Retrieve a Charge by ID.

        Args:
            charge_id: ID of the Charge.

        Returns:
            The Charge object.
        """
        charge = self._get_charge(charge_id)
        return charge.model_dump()

    @tool
    def charge_list(self, limit: int = 10, starting_after: str = None,
                    ending_before: str = None) -> dict:
        """List Charges with pagination.

        Args:
            limit: Max results (1-100).
            starting_after: Cursor.
            ending_before: Cursor.

        Returns:
            A list object with data and has_more.
        """
        return self._paginate(self.config.charges, limit=limit,
                              starting_after=starting_after,
                              ending_before=ending_before)

    @tool
    def refund_create(self, charge_id: str = None, amount: int = None,
                      reason: str = None, metadata: dict = None) -> dict:
        """Create a refund for a Charge.

        The refund amount must be > 0 and ≤ the remaining unrefunded amount.
        Partial refunds are allowed. Cannot refund a disputed or uncaptured charge.

        Args:
            charge_id: ID of the Charge to refund.
            amount: Amount to refund (must be > 0 and ≤ amount_captured - amount_refunded).
            reason: Reason: duplicate, fraudulent, requested_by_customer.
            metadata: Metadata.

        Returns:
            The Refund object.
        """
        charge = self._get_charge(charge_id)

        if not charge.captured:
            raise ValueError("Cannot refund a charge that has not been captured")

        if charge.disputed:
            raise ValueError("Cannot refund a charge that is under dispute")

        if charge.status != "succeeded":
            raise ValueError("Cannot refund a charge that did not succeed")

        remaining = charge.amount_captured - charge.amount_refunded
        if amount is None:
            amount = remaining
        if amount <= 0:
            raise ValueError("Refund amount must be positive")
        if amount > remaining:
            raise ValueError(f"Refund amount exceeds remaining unrefunded balance ({remaining})")

        if reason is not None and reason not in ("duplicate", "fraudulent", "requested_by_customer"):
            raise ValueError("reason must be one of: duplicate, fraudulent, requested_by_customer")

        now = self._timestamp()
        refund_id = self._next_id("re")
        refund = Refund(
            id=refund_id,
            amount=amount,
            charge_id=charge_id,
            payment_intent_id=charge.payment_intent_id,
            currency=charge.currency,
            status="succeeded",
            reason=reason,
            failure_reason="",
            metadata=metadata or {},
            created=now,
        )
        self.config.refunds[refund_id] = refund

        # Update charge
        charge.amount_refunded += amount
        if charge.amount_refunded >= charge.amount_captured:
            charge.refunded = True

        # Create a balance transaction for the refund
        txn_id = self._next_id("txn")
        txn = BalanceTransaction(
            id=txn_id,
            amount=-amount,
            currency=charge.currency,
            net=-amount,
            fee=0,
            fee_details=[],
            type="refund",
            status="available",
            source_id=refund_id,
            description=f"Refund for charge {charge_id}",
            created=now,
        )
        self.config.balance_transactions[txn_id] = txn

        return refund.model_dump()

    @tool
    def refund_retrieve(self, refund_id: str = None) -> dict:
        """Retrieve a Refund by ID.

        Args:
            refund_id: ID of the Refund.

        Returns:
            The Refund object.
        """
        refund = self._get_refund(refund_id)
        return refund.model_dump()

    @tool
    def refund_list(self, limit: int = 10, starting_after: str = None,
                    ending_before: str = None) -> dict:
        """List Refunds with pagination.

        Args:
            limit: Max results (1-100).
            starting_after: Cursor.
            ending_before: Cursor.

        Returns:
            A list object.
        """
        return self._paginate(self.config.refunds, limit=limit,
                              starting_after=starting_after,
                              ending_before=ending_before)

    @tool
    def dispute_retrieve(self, dispute_id: str = None) -> dict:
        """Retrieve a Dispute by ID.

        Args:
            dispute_id: ID of the Dispute.

        Returns:
            The Dispute object.
        """
        dispute = self._get_dispute(dispute_id)
        return dispute.model_dump()

    @tool
    def dispute_list(self, limit: int = 10, starting_after: str = None,
                     ending_before: str = None) -> dict:
        """List Disputes with pagination.

        Args:
            limit: Max results (1-100).
            starting_after: Cursor.
            ending_before: Cursor.

        Returns:
            A list object.
        """
        return self._paginate(self.config.disputes, limit=limit,
                              starting_after=starting_after,
                              ending_before=ending_before)

    @tool
    def dispute_update(self, dispute_id: str = None,
                       evidence_product_description: str = None,
                       evidence_customer_name: str = None,
                       evidence_customer_email: str = None,
                       evidence_billing_address: str = None,
                       evidence_shipping_address: str = None,
                       evidence_shipping_tracking: str = None,
                       evidence_receipt: str = None,
                       evidence_uncategorized_text: str = None,
                       metadata: dict = None) -> dict:
        """Submit evidence for a Dispute.

        Can only be done when dispute status is needs_response or warning_needs_response.
        Evidence fields must not exceed total 150,000 characters.
        Submission count is capped at 10.

        Args:
            dispute_id: ID of the Dispute.
            evidence_product_description: Description of product/service.
            evidence_customer_name: Customer name.
            evidence_customer_email: Customer email.
            evidence_billing_address: Billing address.
            evidence_shipping_address: Shipping address.
            evidence_shipping_tracking: Tracking number.
            evidence_receipt: Receipt details.
            evidence_uncategorized_text: Additional text.
            metadata: Metadata (merges with existing).

        Returns:
            The updated Dispute.
        """
        dispute = self._get_dispute(dispute_id)

        if dispute.status not in ("needs_response", "warning_needs_response"):
            raise ValueError(f"Cannot update dispute in '{dispute.status}' status. "
                             "Must be 'needs_response' or 'warning_needs_response'.")

        if dispute.evidence_details_submission_count >= 10:
            raise ValueError("Maximum evidence submissions (10) reached for this dispute")

        evidence_fields = {}
        if evidence_product_description is not None:
            evidence_fields["evidence_product_description"] = evidence_product_description
        if evidence_customer_name is not None:
            evidence_fields["evidence_customer_name"] = evidence_customer_name
        if evidence_customer_email is not None:
            evidence_fields["evidence_customer_email"] = evidence_customer_email
        if evidence_billing_address is not None:
            evidence_fields["evidence_billing_address"] = evidence_billing_address
        if evidence_shipping_address is not None:
            evidence_fields["evidence_shipping_address"] = evidence_shipping_address
        if evidence_shipping_tracking is not None:
            evidence_fields["evidence_shipping_tracking"] = evidence_shipping_tracking
        if evidence_receipt is not None:
            evidence_fields["evidence_receipt"] = evidence_receipt
        if evidence_uncategorized_text is not None:
            evidence_fields["evidence_uncategorized_text"] = evidence_uncategorized_text

        total_chars = sum(len(v) for v in evidence_fields.values())
        if total_chars > 150000:
            raise ValueError(f"Total evidence character count ({total_chars}) exceeds 150,000 limit")

        for field, value in evidence_fields.items():
            setattr(dispute, field, value)

        if metadata is not None:
            dispute.metadata.update(metadata)

        dispute.evidence_details_submission_count += 1
        dispute.evidence_details_has_evidence = True

        if dispute.status == "needs_response":
            dispute.status = "under_review"
        elif dispute.status == "warning_needs_response":
            dispute.status = "warning_under_review"

        return dispute.model_dump()

    @tool
    def balance_transaction_retrieve(self, balance_transaction_id: str = None) -> dict:
        """Retrieve a BalanceTransaction by ID.

        Args:
            balance_transaction_id: ID of the BalanceTransaction.

        Returns:
            The transaction object.
        """
        if balance_transaction_id not in self.config.balance_transactions:
            raise ValueError(f"resource_missing: BalanceTransaction '{balance_transaction_id}' not found")
        txn = self.config.balance_transactions[balance_transaction_id]
        return txn.model_dump()

    @tool
    def balance_transaction_list(self, limit: int = 10, starting_after: str = None,
                                 ending_before: str = None) -> dict:
        """List BalanceTransactions with pagination.

        Args:
            limit: Max results (1-100).
            starting_after: Cursor.
            ending_before: Cursor.

        Returns:
            A list object.
        """
        return self._paginate(self.config.balance_transactions, limit=limit,
                              starting_after=starting_after,
                              ending_before=ending_before)


TOOL_CLASS = PaymentHub
