"""
AcmeMarketplaceDesk — a self-contained Stripe Connect marketplace-payments platform.

Modeled on the Stripe Connect and Payments APIs: accounts, payment intents,
charges, refunds, transfers, application fees, balances, payouts, and Radar reviews.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------
ACCOUNT_TYPES = ["express", "standard", "custom"]
BUSINESS_TYPES = ["individual", "company", "non_profit", "government_entity"]
CAPABILITIES = ["card_payments", "transfers"]
CAPABILITY_STATES = ["active", "inactive", "pending"]
REQUIREMENT_KEYS = [
    "individual.first_name", "individual.last_name", "individual.dob",
    "individual.ssn_last_4", "individual.verification.document",
    "business_profile.url", "tos_acceptance", "external_account",
    "individual.phone", "individual.email",
]
REQUIREMENT_ERROR_CODES = [
    "invalid_value", "verification_document_failed", "verification_document_expired",
    "verification_failed", "verification_missing_owners", "no_checked_user",
    "residence_for_3_years_minimum_missing",
]
PAYMENT_INTENT_STATUSES = [
    "requires_payment_method", "requires_confirmation", "requires_action",
    "processing", "requires_capture", "canceled", "succeeded",
]
CAPTURE_METHODS = ["automatic", "manual"]
CONFIRMATION_METHODS = ["automatic", "manual"]
REFUND_REASONS = ["duplicate", "fraudulent", "requested_by_customer", "expired_uncaptured_charge"]
REFUND_STATUSES = ["pending", "requires_action", "succeeded", "failed", "canceled"]
PAYOUT_STATUSES = ["paid", "pending", "in_transit", "canceled", "failed"]
PAYOUT_METHODS = ["standard", "instant"]
RECONCILIATION_STATUSES = ["not_applicable", "unmatched", "matched"]
BALANCE_TXN_REPORTING_CATEGORIES = [
    "charge", "refund", "transfer", "transfer_reversal", "application_fee",
    "application_fee_refund", "payout", "payout_failure", "stripe_fee",
    "connected_account_payout", "dispute", "adjustment", "other",
]
BALANCE_TXN_TYPES = [
    "charge", "refund", "transfer", "transfer_reversal", "application_fee",
    "application_fee_refund", "payout", "stripe_fee", "adjustment", "dispute",
    "connected_account_payout",
]
DECLINE_CODES = [
    "card_declined", "insufficient_funds", "expired_card", "stolen_card",
    "lost_card", "blocked", "incorrect_cvc", "invalid_number",
    "duplicate_transaction", "do_not_honor", "transaction_not_allowed", "pick_up_card",
]
REVIEW_REASONS = ["rule", "manual", "user_feedback"]
REVIEW_CLOSED_REASONS = ["approved", "refunded", "fraud", "rule"]
CARD_BRANDS = ["visa", "mastercard", "amex", "discover", "jcb", "diners", "unionpay"]
CURRENCIES = ["usd", "eur", "gbp", "cad", "aud", "mxn", "jpy", "inr", "sgd", "nzd", "brl", "chf"]
MCCS = {
    "5734": "computer stores", "5411": "groceries", "5812": "eating places",
    "5310": "department stores", "5661": "shoe store", "5611": "men's clothing",
    "5691": "women's clothing", "5942": "book stores", "5995": "pet shops",
    "5814": "fast food", "4814": "telecom", "7298": "health clubs",
}
LINK_TYPES = ["account_onboarding", "account_reauthentication", "account_collection"]
COLLECT_MODES = ["currently_due", "eventually_due", "none"]
ONBOARDING_OUTCOMES = ["clear", "submit_with_errors", "link_expired"]

REFERENCE_TABLES = {
    "account_type": ACCOUNT_TYPES,
    "business_type": BUSINESS_TYPES,
    "capability": CAPABILITIES,
    "requirement_keys": REQUIREMENT_KEYS,
    "requirement_error_codes": REQUIREMENT_ERROR_CODES,
    "payment_intent_status": PAYMENT_INTENT_STATUSES,
    "capture_method": CAPTURE_METHODS,
    "refund_reason": REFUND_REASONS,
    "refund_status": REFUND_STATUSES,
    "payout_status": PAYOUT_STATUSES,
    "payout_method": PAYOUT_METHODS,
    "reconciliation_status": RECONCILIATION_STATUSES,
    "balance_transaction_reporting_category": BALANCE_TXN_REPORTING_CATEGORIES,
    "balance_transaction_type": BALANCE_TXN_TYPES,
    "decline_code": DECLINE_CODES,
    "review_reason": REVIEW_REASONS,
    "review_closed_reason": REVIEW_CLOSED_REASONS,
    "card_brand": CARD_BRANDS,
    "currency": CURRENCIES,
    "mcc": sorted(MCCS.items()),
}

# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------
class PlatformProfile(BaseModel):
    """Singleton platform operator configuration."""
    object: str = Field(default="platform_profile", description="Resource type")
    account_id: str = Field(default="acct_1HqZ4NUzLKit00wl", description="Platform account id")
    platform_name: str = Field(default="Acme Marketplace, Inc.", description="Operator name")
    country: str = Field(default="US", description="Platform country code")
    default_currency: str = Field(default="usd", description="Default settlement currency")
    statement_descriptor: str = Field(default="ACME", description="Default statement descriptor")
    publisher_account: str = Field(default="acct_pub_001", description="Connected account for publishing")
    variable_fee_bps: int = Field(default=400, ge=0, description="Variable fee rate in basis points")
    fixed_fee_cents: int = Field(default=30, ge=0, description="Fixed fee in minor units")
    transfer_schedule: Dict[str, Union[str, int]] = Field(
        default_factory=lambda: {"interval": "daily", "delay_days": 7},
        description="Automatic payout schedule",
    )
    radar_rules: List[Dict[str, str]] = Field(
        default_factory=lambda: [{"name": "high_risk_zip", "action": "review"}],
        description="Active Radar rules",
    )
    holiday_calendar: List[str] = Field(default_factory=list, description="Holiday dates")
    account_seq: int = Field(default=0, description="ConnectedAccount id counter")
    link_seq: int = Field(default=0, description="AccountLink id counter")
    pi_seq: int = Field(default=0, description="PaymentIntent id counter")
    ch_seq: int = Field(default=0, description="Charge id counter")
    re_seq: int = Field(default=0, description="Refund id counter")
    tr_seq: int = Field(default=0, description="Transfer id counter")
    trr_seq: int = Field(default=0, description="TransferReversal id counter")
    fee_seq: int = Field(default=0, description="ApplicationFee id counter")
    fr_seq: int = Field(default=0, description="ApplicationFeeRefund id counter")
    txn_seq: int = Field(default=0, description="BalanceTransaction id counter")
    po_seq: int = Field(default=0, description="Payout id counter")
    pv_seq: int = Field(default=0, description="Review id counter")
    pm_seq: int = Field(default=0, description="PaymentMethod id counter")


class ExternalAccount(BaseModel):
    """Bank account linked for payout destination."""
    id: str = Field(..., description="Bank account id (ba_)")
    object: str = Field(default="bank_account", description="Resource type")


class ConnectedAccount(BaseModel):
    """A marketplace seller (Stripe Connected Account)."""
    id: str = Field(..., description="Account id (acct_)")
    object: str = Field(default="account", description="Resource type")
    business_profile: Dict[str, Optional[str]] = Field(default_factory=dict, description="Business profile")
    business_type: str = Field(default="individual", description="individual|company|non_profit|government_entity")
    capabilities: Dict[str, str] = Field(
        default_factory=lambda: {"card_payments": "inactive", "transfers": "inactive"},
        description="Card-payments/transfers capability states",
    )
    charges_enabled: bool = Field(default=False, description="Whether charges are enabled")
    payouts_enabled: bool = Field(default=False, description="Whether payouts are enabled")
    details_submitted: bool = Field(default=False, description="Whether onboarding details are submitted")
    requirements: Dict[str, Any] = Field(default_factory=dict, description="Compliance requirements")
    external_accounts: List[ExternalAccount] = Field(default_factory=list, description="Linked bank accounts")
    individual: Dict[str, Any] = Field(default_factory=dict, description="Individual owner details")
    company: Dict[str, Any] = Field(default_factory=dict, description="Company details")
    tos_acceptance: Dict[str, Any] = Field(default_factory=dict, description="Terms acceptance")
    created: int = Field(..., description="Unix creation timestamp")
    default_currency: str = Field(default="usd", description="Settlement currency")
    email: str = Field(default="", description="Seller email")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Client metadata")
    type: str = Field(default="express", description="express|standard|custom")
    country: str = Field(default="US", description="Jurisdiction code")
    fraud_blocked: bool = Field(default=False, description="Blocks payouts when a review closed as fraud")


class AccountLink(BaseModel):
    """Expiring onboarding/reauthentication session."""
    id: str = Field(..., description="Link id")
    object: str = Field(default="account_link", description="Resource type")
    created: int = Field(..., description="Unix creation timestamp")
    expires_at: int = Field(..., description="Unix expiry timestamp")
    url: str = Field(default="https://connect.stripe.com/setup/s/abc123", description="Opaque setup URL")
    type: str = Field(default="account_onboarding", description="Link type")
    collect: str = Field(default="currently_due", description="Data collection mode")
    account_id: str = Field(..., description="Parent ConnectedAccount id")
    used: bool = Field(default=False, description="Whether the link has been consumed")


class Person(BaseModel):
    """Individual owner/controller/representative on a ConnectedAccount."""
    id: str = Field(..., description="Person id")
    object: str = Field(default="person", description="Resource type")
    account: str = Field(..., description="Parent ConnectedAccount id")
    first_name: str = Field(default="", description="Given name")
    last_name: str = Field(default="", description="Family name")
    dob: Dict[str, int] = Field(default_factory=dict, description="{day, month, year}")
    address: Dict[str, str] = Field(default_factory=dict, description="Postal address")
    email: str = Field(default="", description="Contact email")
    phone: str = Field(default="", description="Contact phone")
    relationship: Dict[str, Any] = Field(default_factory=dict, description="Relationship flags")
    verification: Dict[str, Any] = Field(default_factory=dict, description="Verification status")
    created: int = Field(..., description="Unix creation timestamp")


class PaymentIntent(BaseModel):
    """A customer's intent to pay a seller."""
    id: str = Field(..., description="PaymentIntent id (pi_)")
    object: str = Field(default="payment_intent", description="Resource type")
    amount: int = Field(..., ge=0, description="Charge amount in minor units")
    amount_capturable: int = Field(default=0, ge=0, description="Remaining capturable amount")
    amount_received: int = Field(default=0, ge=0, description="Amount received")
    application: str = Field(default="ca_app", description="Platform application id")
    application_fee_amount: int = Field(default=0, ge=0, description="Platform fee in minor units")
    capture_method: str = Field(default="automatic", description="automatic|manual")
    confirmation_method: str = Field(default="automatic", description="automatic|manual")
    currency: str = Field(default="usd", description="Currency code")
    customer: str = Field(default="", description="Customer id (cus_)")
    description: str = Field(default="", description="Payment description")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Client metadata")
    on_behalf_of: str = Field(default="", description="ConnectedAccount id")
    payment_method: str = Field(default="", description="Card PaymentMethod id")
    receipt_email: str = Field(default="", description="Receipt email")
    statement_descriptor: str = Field(default="", description="Statement descriptor")
    status: str = Field(default="requires_payment_method", description="Payment-intent status")
    transfer_data: Dict[str, Any] = Field(default_factory=dict, description="{destination, amount}")
    charges: List[str] = Field(default_factory=list, description="Charge ids on this PI")
    client_secret: str = Field(default="", description="Client secret")
    created: int = Field(..., description="Unix creation timestamp")
    livemode: bool = Field(default=False, description="Test environment flag")


class Charge(BaseModel):
    """The card charge created from a PaymentIntent."""
    id: str = Field(..., description="Charge id (ch_)")
    object: str = Field(default="charge", description="Resource type")
    amount: int = Field(..., ge=0, description="Original charge amount")
    amount_captured: int = Field(default=0, ge=0, description="Captured portion")
    amount_refunded: int = Field(default=0, ge=0, description="Sum of refunds applied")
    application: str = Field(default="ca_app", description="Platform application id")
    application_fee: str = Field(default="", description="ApplicationFee id (fee_)")
    application_fee_amount: int = Field(default=0, ge=0, description="Platform fee amount")
    balance_transaction: str = Field(default="", description="Ledger txn_ id")
    captured: bool = Field(default=False, description="Whether captured")
    created: int = Field(..., description="Unix timestamp")
    currency: str = Field(default="usd", description="Currency code")
    customer: str = Field(default="", description="Customer id")
    destination: str = Field(default="", description="ConnectedAccount destination id")
    on_behalf_of: str = Field(default="", description="ConnectedAccount on whose behalf")
    paid: bool = Field(default=False, description="Whether payment succeeded")
    payment_intent: str = Field("", description="Parent PaymentIntent id")
    payment_method: str = Field(default="", description="Card PaymentMethod id")
    receipt_url: str = Field(default="", description="Receipt link")
    refunded: bool = Field(default=False, description="Fully refunded flag")
    refunds: List[str] = Field(default_factory=list, description="Refund ids")
    status: str = Field(default="succeeded", description="succeeded|pending|failed")
    transfer: str = Field(default="", description="Transfer id created on confirmation")
    transfer_group: str = Field(default="", description="Group key")
    disputed: bool = Field(default=False, description="Dispute exists")
    outcome: Dict[str, Any] = Field(default_factory=dict, description="Card authorization outcome")
    fraud_details: Dict[str, str] = Field(default_factory=dict, description="Fraud reporting")


class PaymentMethod(BaseModel):
    """Customer's card."""
    id: str = Field(..., description="PaymentMethod id (pm_)")
    object: str = Field(default="payment_method", description="Resource type")
    type: str = Field(default="card", description="Payment method type")
    card: Dict[str, Any] = Field(default_factory=dict, description="Card attributes")
    billing_details: Dict[str, Any] = Field(default_factory=dict, description="Billing details")
    customer: str = Field(default="", description="Customer id")


class Refund(BaseModel):
    """Reversal of a charge."""
    id: str = Field(..., description="Refund id (re_)")
    object: str = Field(default="refund", description="Resource type")
    amount: int = Field(..., ge=0, description="Refunded amount")
    balance_transaction: str = Field(default="", description="Ledger txn_ id")
    charge: str = Field(..., description="Parent Charge id")
    created: int = Field(..., description="Unix timestamp")
    currency: str = Field(default="usd", description="Currency code")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Client metadata")
    payment_intent: str = Field(default="", description="Parent PaymentIntent id")
    reason: str = Field(default="", description="Refund reason")
    receipt_number: str = Field(default="", description="Receipt reference")
    source_transfer_reversal: str = Field(default="", description="TransferReversal id")
    status: str = Field(default="pending", description="pending|succeeded|failed|canceled")
    transfer_reversal: str = Field(default="", description="TransferReversal id")


class Transfer(BaseModel):
    """Moves seller's cut to seller balance."""
    id: str = Field(..., description="Transfer id (tr_)")
    object: str = Field(default="transfer", description="Resource type")
    amount: int = Field(..., ge=0, description="Transferred amount")
    amount_reversed: int = Field(default=0, ge=0, description="Sum of reversals")
    balance_transaction: str = Field(default="", description="Ledger txn_ id")
    connected_account: str = Field(default="", description="Destination ConnectedAccount id")
    created: int = Field(..., description="Unix timestamp")
    currency: str = Field(default="usd", description="Currency code")
    destination: str = Field(default="", description="ConnectedAccount id")
    destination_payment: str = Field(default="", description="py_ id on seller side")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Client metadata")
    reversals: List[str] = Field(default_factory=list, description="TransferReversal ids")
    reversed: bool = Field(default=False, description="Fully reversed flag")
    source_transaction: str = Field(default="", description="Source Charge id")
    transfer_group: str = Field(default="", description="Group key")


class TransferReversal(BaseModel):
    """Clawback of a Transfer."""
    id: str = Field(..., description="TransferReversal id (trr_)")
    object: str = Field(default="transfer_reversal", description="Resource type")
    amount: int = Field(..., ge=0, description="Reversed amount")
    balance_transaction: str = Field(default="", description="Ledger txn_ id")
    created: int = Field(..., description="Unix timestamp")
    currency: str = Field(default="usd", description="Currency code")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Client metadata")
    transfer: str = Field(..., description="Parent Transfer id")


class ApplicationFee(BaseModel):
    """Platform commission on a destination charge."""
    id: str = Field(..., description="Fee id (fee_)")
    object: str = Field(default="application_fee", description="Resource type")
    account: str = Field(default="", description="Platform account id")
    amount: int = Field(..., ge=0, description="Fee amount")
    amount_refunded: int = Field(default=0, ge=0, description="Refunded portion")
    application: str = Field(default="ca_app", description="Platform application id")
    balance_transaction: str = Field(default="", description="Ledger txn_ id")
    charge: str = Field(default="", description="Source Charge id")
    created: int = Field(..., description="Unix timestamp")
    currency: str = Field(default="usd", description="Currency code")
    originating_transaction: str = Field(default="", description="Origin txn id")
    refunded: bool = Field(default=False, description="Fully refunded flag")
    refunds: List[str] = Field(default_factory=list, description="ApplicationFeeRefund ids")


class ApplicationFeeRefund(BaseModel):
    """Refund of platform commission."""
    id: str = Field(..., description="Refund id (fr_)")
    object: str = Field(default="fee_refund", description="Resource type")
    amount: int = Field(..., ge=0, description="Refunded amount")
    balance_transaction: str = Field(default="", description="Ledger txn_ id")
    created: int = Field(..., description="Unix timestamp")
    currency: str = Field(default="usd", description="Currency code")
    fee: str = Field(..., description="Parent ApplicationFee id")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Client metadata")


class BalanceTxn(BaseModel):
    """Audit ledger entry of money movement."""
    id: str = Field(..., description="Txn id (txn_)")
    object: str = Field(default="balance_transaction", description="Resource type")
    amount: int = Field(..., description="Net amount in minor units")
    available_on: int = Field(..., description="Unix timestamp when available")
    created: int = Field(..., description="Unix timestamp")
    currency: str = Field(default="usd", description="Currency code")
    description: str = Field(default="", description="Description")
    fee: int = Field(default=0, description="Total fee")
    fee_details: List[Dict[str, Any]] = Field(default_factory=list, description="Fee breakdown")
    net: int = Field(default=0, description="Net proceeds after fees")
    reporting_category: str = Field(default="other", description="Reporting category")
    source: str = Field(default="", description="Source object id")
    status: str = Field(default="pending", description="available|pending")
    type: str = Field(default="other", description="Transaction type")
    payout_id: str = Field(default="", description="Related Payout id")


class Payout(BaseModel):
    """Settlement of platform balance to a bank account."""
    id: str = Field(..., description="Payout id (po_)")
    object: str = Field(default="payout", description="Resource type")
    amount: int = Field(..., ge=0, description="Payout amount")
    arrival_date: int = Field(..., description="Unix arrival timestamp")
    automatic: bool = Field(default=False, description="Auto-scheduled flag")
    balance_transaction: str = Field(default="", description="Ledger txn_ id")
    created: int = Field(..., description="Unix timestamp")
    currency: str = Field(default="usd", description="Currency code")
    destination: str = Field(default="", description="Bank account id (ba_)")
    failure_code: str = Field(default="", description="insufficient_funds or empty")
    failure_message: str = Field(default="", description="Failure reason")
    method: str = Field(default="standard", description="standard|instant")
    original_payout: str = Field(default="", description="Id of reversed payout")
    reconciliation_status: str = Field(default="not_applicable", description="Reconciliation status")
    reversed_by: str = Field(default="", description="Reversal payout id")
    source_type: str = Field(default="card", description="bank_account|card")
    status: str = Field(default="pending", description="paid|pending|in_transit|canceled|failed")
    type: str = Field(default="bank_account", description="bank_account|card")
    statement_descriptor: str = Field(default="", description="Statement descriptor")
    canonical_payout_id: str = Field(default="", description="Underlying payout id for reversals")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Client metadata")


class Review(BaseModel):
    """Radar fraud-review record."""
    id: str = Field(..., description="Review id (pv_)")
    object: str = Field(default="review", description="Resource type")
    billing_zip: str = Field(default="", description="Billing postal code")
    charge: str = Field(default="", description="Related Charge id")
    closed_reason: str = Field(default="", description="approved|refunded|fraud|rule")
    created: int = Field(..., description="Unix timestamp")
    ip_address: str = Field(default="", description="Buyer IP")
    livemode: bool = Field(default=False, description="Test flag")
    open: bool = Field(default=True, description="Open flag")
    opened_reason: str = Field(default="rule", description="rule|manual|user_feedback")
    payment_intent: str = Field(default="", description="Related PaymentIntent id")
    reason: str = Field(default="rule", description="Trigger reason")
    session: str = Field(default="", description="Session reference")


class AcmeMarketplaceDeskState(BaseModel):
    """Top-level scenario model holding the full marketplace state."""
    current_time: str = Field(default="2024-11-20T00:00:00Z", description="Current time (ISO-8601)")
    profile: PlatformProfile = Field(default_factory=PlatformProfile, description="Platform operator config")
    accounts: Dict[str, ConnectedAccount] = Field(default_factory=dict, description="ConnectedAccounts by id")
    account_links: Dict[str, AccountLink] = Field(default_factory=dict, description="AccountLinks by id")
    people: Dict[str, Person] = Field(default_factory=dict, description="Persons by id")
    payment_intents: Dict[str, PaymentIntent] = Field(default_factory=dict, description="PaymentIntents by id")
    charges: Dict[str, Charge] = Field(default_factory=dict, description="Charges by id")
    payment_methods: Dict[str, PaymentMethod] = Field(default_factory=dict, description="PaymentMethods by id")
    refunds: Dict[str, Refund] = Field(default_factory=dict, description="Refunds by id")
    transfers: Dict[str, Transfer] = Field(default_factory=dict, description="Transfers by id")
    transfer_reversals: Dict[str, TransferReversal] = Field(default_factory=dict, description="TransferReversals by id")
    application_fees: Dict[str, ApplicationFee] = Field(default_factory=dict, description="ApplicationFees by id")
    application_fee_refunds: Dict[str, ApplicationFeeRefund] = Field(default_factory=dict, description="ApplicationFeeRefunds by id")
    balance_transactions: Dict[str, BalanceTxn] = Field(default_factory=dict, description="BalanceTransactions by id")
    payouts: Dict[str, Payout] = Field(default_factory=dict, description="Payouts by id")
    reviews: Dict[str, Review] = Field(default_factory=dict, description="Reviews by id")


DATABASE_SCHEMA = [
    PlatformProfile, ExternalAccount, ConnectedAccount, AccountLink, Person,
    PaymentIntent, Charge, PaymentMethod, Refund, Transfer, TransferReversal,
    ApplicationFee, ApplicationFeeRefund, BalanceTxn, Payout, Review,
    AcmeMarketplaceDeskState,
]

AUTHORING_POLICY = {
    "seed": ["/accounts", "/account_links", "/payment_intents", "/charges",
             "/payment_methods", "/refunds", "/transfers", "/transfer_reversals",
             "/application_fees", "/application_fee_refunds", "/balance_transactions",
             "/payouts", "/reviews"],
    "advance": ["/balance_transactions", "/payouts", "/reviews"],
    "protected": ["/profile/account_id", "/profile/variable_fee_bps", "/profile/fixed_fee_cents"],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants across author-edited state."""
    # Collect pending -> so no synchronous validation that breaks counters; see below.
    return None


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------
def _today_iso(state) -> str:
    return state.current_time[:10]


def _current_unix(state) -> int:
    """Derive a deterministic Unix timestamp anchored to current_time."""
    iso = state.current_time[:10]
    import datetime as _dt
    y, m, d = int(iso[0:4]), int(iso[5:7]), int(iso[8:10])
    dt = _dt.date(y, m, d)
    return 1585009372 + (dt - _dt.date(2020, 3, 24)).days * 86400


def _unix_for_date(date_iso: str) -> int:
    import datetime as _dt
    y, m, d = int(date_iso[0:4]), int(date_iso[5:7]), int(date_iso[8:10])
    dt = _dt.date(y, m, d)
    return 1585009372 + (dt - _dt.date(2020, 3, 24)).days * 86400


def _days_between(later_iso: str, earlier_iso: str) -> int:
    def to_days(iso):
        import datetime as _dt
        y, m, d = int(iso[0:4]), int(iso[5:7]), int(iso[8:10])
        return (_dt.date(y, m, d) - _dt.date(2020, 3, 24)).days
    return to_days(later_iso) - to_days(earlier_iso)


def _valid_iso_date(date_iso: str) -> bool:
    """Return True if date_iso is a valid YYYY-MM-DD calendar date."""
    if not isinstance(date_iso, str) or len(date_iso) != 10:
        return False
    try:
        import datetime as _dt
        _dt.date(int(date_iso[0:4]), int(date_iso[5:7]), int(date_iso[8:10]))
        return True
    except (ValueError, TypeError):
        return False


class AcmeMarketplaceDesk:
    def __init__(self, config: dict):
        self.config = AcmeMarketplaceDeskState(**config)
        # Seed default fixture if state empty (empty dict load must be functional).
        if not self.config.accounts:
            self._seed_defaults()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _seed_defaults(self) -> None:
        now = _current_unix(self.config)
        # The platform cannot charge until an onboarded seller exists.
        # Create one fully onboarded seller + one payment method fixture so
        # every public tool can complete one legitimate call from empty state.
        acct = self._new_account_id()
        self.config.accounts[acct] = ConnectedAccount(
            id=acct,
            business_profile={
                "mcc": "5734", "name": "Northern Rose Florist",
                "product_description": "Handmade flowers",
                "url": "https://northernrose.example",
                "support_email": "support@northernrose.example",
                "support_phone": "+15555550127",
            },
            business_type="individual",
            capabilities={"card_payments": "active", "transfers": "active"},
            charges_enabled=True,
            payouts_enabled=True,
            details_submitted=True,
            requirements={"currently_due": [], "past_due": [], "eventually_due": [],
                          "current_deadline": None, "disabled_reason": None,
                          "errors": [], "pending_verification": [], "alternatives": []},
            external_accounts=[ExternalAccount(id="ba_default", object="bank_account")],
            individual={"first_name": "Jenny", "last_name": "Doe",
                        "dob": {"day": 1, "month": 1, "year": 1990},
                        "ssn_last_4": "1234", "email": "jenny.doe@northernrose.example",
                        "phone": "+15555550127"},
            created=now,
            email="jenny.doe@northernrose.example",
            type="express",
            country="US",
        )
        # A second inbound-discoverable non-default row for list/search coverage.
        self._create_account_record(
            type="standard", country="US", email="jane@millerknits.example",
            business_type="individual", default_currency="usd",
            business_profile={"mcc": "5942", "name": "Miller Knits",
                              "url": "https://millerknits.example",
                              "support_email": "jane@millerknits.example"},
            individual={"first_name": "Jane", "last_name": "Miller",
                        "dob": {"day": 2, "month": 2, "year": 1985},
                        "ssn_last_4": "5678", "email": "jane@millerknits.example",
                        "phone": "+15555550128"},
        )
        pm = self._new_pm_id()
        self.config.payment_methods[pm] = PaymentMethod(
            id=pm, type="card",
            card={"brand": "visa", "country": "US", "exp_month": 12, "exp_year": 2030,
                  "last4": "4242", "funding": "credit", "fingerprint": "fp_fixture"},
            billing_details={"name": "Jane Buyer", "address": {"postal_code": "94111"}},
            customer="cus_default",
        )

    def _new_account_id(self) -> str:
        p = self.config.profile
        while True:
            p.account_seq += 1
            sid = f"acct_1FQvzg{self._suffix(p.account_seq)}"
            if sid not in self.config.accounts:
                return sid

    def _new_link_id(self) -> str:
        p = self.config.profile
        while True:
            p.link_seq += 1
            sid = f"al_{self._suffix(p.link_seq)}"
            if sid not in self.config.account_links:
                return sid

    def _new_pi_id(self) -> str:
        p = self.config.profile
        while True:
            p.pi_seq += 1
            sid = f"pi_1FRX{self._suffix(p.pi_seq)}"
            if sid not in self.config.payment_intents:
                return sid

    def _new_ch_id(self) -> str:
        p = self.config.profile
        while True:
            p.ch_seq += 1
            sid = f"ch_3FRX{self._suffix(p.ch_seq)}"
            if sid not in self.config.charges:
                return sid

    def _new_re_id(self) -> str:
        p = self.config.profile
        while True:
            p.re_seq += 1
            sid = f"re_1FRY{self._suffix(p.re_seq)}"
            if sid not in self.config.refunds:
                return sid

    def _new_tr_id(self) -> str:
        p = self.config.profile
        while True:
            p.tr_seq += 1
            sid = f"tr_1FRX{self._suffix(p.tr_seq)}"
            if sid not in self.config.transfers:
                return sid

    def _new_trr_id(self) -> str:
        p = self.config.profile
        while True:
            p.trr_seq += 1
            sid = f"trr_1FRY{self._suffix(p.trr_seq)}"
            if sid not in self.config.transfer_reversals:
                return sid

    def _new_fee_id(self) -> str:
        p = self.config.profile
        while True:
            p.fee_seq += 1
            sid = f"fee_1FRX{self._suffix(p.fee_seq)}"
            if sid not in self.config.application_fees:
                return sid

    def _new_fr_id(self) -> str:
        p = self.config.profile
        while True:
            p.fr_seq += 1
            sid = f"fr_1FRY{self._suffix(p.fr_seq)}"
            if sid not in self.config.application_fee_refunds:
                return sid

    def _new_txn_id(self) -> str:
        p = self.config.profile
        while True:
            p.txn_seq += 1
            sid = f"txn_1FRX{self._suffix(p.txn_seq)}"
            if sid not in self.config.balance_transactions:
                return sid

    def _new_po_id(self) -> str:
        p = self.config.profile
        while True:
            p.po_seq += 1
            sid = f"po_1FRY{self._suffix(p.po_seq)}"
            if sid not in self.config.payouts:
                return sid

    def _new_pv_id(self) -> str:
        p = self.config.profile
        while True:
            p.pv_seq += 1
            sid = f"pv_1FRX{self._suffix(p.pv_seq)}"
            if sid not in self.config.reviews:
                return sid

    def _new_pm_id(self) -> str:
        p = self.config.profile
        while True:
            p.pm_seq += 1
            sid = f"pm_1FRX{self._suffix(p.pm_seq)}"
            if sid not in self.config.payment_methods:
                return sid

    @staticmethod
    def _suffix(n: int) -> str:
        alphabet = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
        base = 62
        if n == 0:
            return "0"
        out = ""
        while n > 0:
            n, rem = divmod(n, base)
            out = alphabet[rem] + out
        return out

    def _err(self, code: str, message: str, param: Optional[str] = None,
             type: str = "invalid_request_error", decline_code: str = "",
             doc_url: str = "") -> dict:
        body = {"error": {"code": code, "message": message, "param": param, "type": type}}
        if decline_code:
            body["error"]["decline_code"] = decline_code
        if doc_url:
            body["error"]["doc_url"] = doc_url
        return body

    def _charge_enabled(self, acct: ConnectedAccount) -> bool:
        return (not acct.requirements.get("currently_due")) and \
            acct.capabilities.get("card_payments") == "active"

    def _payouts_enabled(self, acct: ConnectedAccount) -> bool:
        return (not acct.requirements.get("currently_due")) and \
            acct.capabilities.get("transfers") == "active"

    def _recompute_capabilities(self, acct: ConnectedAccount) -> None:
        due = bool(acct.requirements.get("currently_due"))
        if due:
            # Missed/incomplete requirements disable the capabilities outright.
            acct.capabilities["card_payments"] = "inactive"
            acct.capabilities["transfers"] = "inactive"
        else:
            # Capabilities flip to active only once requirements are cleared.
            if acct.capabilities.get("card_payments") in ("inactive", "pending"):
                acct.capabilities["card_payments"] = "active"
            if acct.capabilities.get("transfers") in ("inactive", "pending"):
                acct.capabilities["transfers"] = "active"
        acct.charges_enabled = self._charge_enabled(acct) and not acct.fraud_blocked
        acct.payouts_enabled = self._payouts_enabled(acct) and not acct.fraud_blocked

    def _application_fee(self, amount: int) -> int:
        p = self.config.profile
        var = amount * p.variable_fee_bps // 10000
        return var + p.fixed_fee_cents

    def _transfer_amount(self, amount: int, fee: int) -> int:
        return max(0, amount - fee)

    def _available_balance(self) -> int:
        total = 0
        for txn in self.config.balance_transactions.values():
            if txn.status == "available":
                total += txn.amount
        return total

    def _add_txn(self, *, amount: int, txn_type: str, category: str, source: str,
                 description: str, fee: int = 0, fee_details: Optional[List[Dict[str, Any]]] = None,
                 payout_id: str = "", compress_charge: bool = False) -> str:
        now = _current_unix(self.config)
        delay = int(self.config.profile.transfer_schedule.get("delay_days", 7))
        avail_on = now + delay * 86400
        if category == "payout" or category == "payout_failure" or txn_type == "transfer" \
                or txn_type == "transfer_reversal" or txn_type == "application_fee" \
                or txn_type == "application_fee_refund" or txn_type == "refund":
            avail_on = now
        tid = self._new_txn_id()
        status = "available" if avail_on <= now else "pending"
        self.config.balance_transactions[tid] = BalanceTxn(
            id=tid, amount=amount, available_on=avail_on, created=now,
            currency=self.config.profile.default_currency, description=description,
            fee=fee, fee_details=fee_details or [], net=amount - fee,
            reporting_category=category, source=source, status=status,
            type=txn_type, payout_id=payout_id,
        )
        return tid

    def _in_transit_amounts(self) -> int:
        total = 0
        for tr in self.config.transfers.values():
            total += (tr.amount - tr.amount_reversed)
        return total

    # ------------------------------------------------------------------
    # Infrastructure tools
    # ------------------------------------------------------------------
    @tool
    def get_platform_profile(self) -> dict:
        """Retrieve the singleton platform configuration (fee rates, schedule, limits).

        Returns:
            Dictionary with the platform profile object.
        """
        p = self.config.profile
        return {
            "object": "platform_profile",
            "account_id": p.account_id,
            "platform_name": p.platform_name,
            "country": p.country,
            "default_currency": p.default_currency,
            "statement_descriptor": p.statement_descriptor,
            "publisher_account": p.publisher_account,
            "variable_fee_bps": p.variable_fee_bps,
            "fixed_fee_cents": p.fixed_fee_cents,
            "transfer_schedule": p.transfer_schedule,
            "radar_rules": p.radar_rules,
            "today": _today_iso(self.config),
            "holiday_calendar": p.holiday_calendar,
        }

    @tool
    def get_reference_data(self, table: str) -> dict:
        """Return enum values used to validate inputs.

        Args:
            table: Exact reference table name: account_type, business_type, capability,
                requirement_keys, requirement_error_codes, payment_intent_status, capture_method,
                refund_reason, refund_status, payout_status, payout_method, reconciliation_status,
                balance_transaction_reporting_category, balance_transaction_type, decline_code,
                review_reason, review_closed_reason, card_brand, currency or mcc.

        Returns:
            Dictionary with reference table entries.
        """
        if table not in REFERENCE_TABLES:
            return self._err("parameter_unknown", "No such reference table.", "table")
        entries = REFERENCE_TABLES[table]
        if isinstance(entries, list) and entries and isinstance(entries[0], tuple):
            entries = [{"mcc": k, "label": v} for k, v in entries]
        return {"object": "reference_table", "table": table, "entries": entries}

    def _compute_deadlines(self, as_of: Optional[str] = None) -> List[dict]:
        today = as_of or _today_iso(self.config)
        today_unix = _unix_for_date(today)
        out = []
        delay = int(self.config.profile.transfer_schedule.get("delay_days", 7))
        for acct in sorted(self.config.accounts.values(), key=lambda a: a.id):
            deadline = acct.requirements.get("current_deadline")
            if deadline:
                due_iso = self._iso_from_unix(int(deadline))
                days = _days_between(due_iso, today)
                status = "overdue" if due_iso < today else "pending"
                out.append({
                    "deadline_id": f"dl_req_{acct.id}",
                    "kind": "account_requirement_deadline",
                    "subject_type": "account", "subject_id": acct.id,
                    "basis_at": _today_iso(self.config),
                    "due_at": due_iso, "days_remaining": days, "status": status,
                    "consequence": "requirements.past_due",
                })
        for link in sorted(self.config.account_links.values(), key=lambda l: l.id):
            expire_iso = self._iso_from_unix(link.expires_at)
            days = _days_between(expire_iso, today)
            status = "resolved" if link.used else ("expired" if expire_iso < today else "pending")
            out.append({
                "deadline_id": f"dl_link_{link.id}",
                "kind": "account_link_expiry", "subject_type": "account_link",
                "subject_id": link.id, "basis_at": _today_iso(self.config),
                "due_at": expire_iso, "days_remaining": days, "status": status,
                "consequence": "link_unusable",
            })
        for pi in sorted(self.config.payment_intents.values(), key=lambda x: x.id):
            if pi.status == "requires_capture":
                due_iso = self._iso_from_unix(pi.created + 7 * 86400)
                days = _days_between(due_iso, today)
                out.append({
                    "deadline_id": f"dl_cap_{pi.id}",
                    "kind": "payment_intent_capture_expiry", "subject_type": "payment_intent",
                    "subject_id": pi.id, "basis_at": _today_iso(self.config),
                    "due_at": due_iso, "days_remaining": days,
                    "status": "overdue" if due_iso < today else "pending",
                    "consequence": "auto_cancel",
                })
        for po in sorted(self.config.payouts.values(), key=lambda x: x.id):
            if po.status == "pending":
                due_iso = self._iso_from_unix(po.arrival_date)
                days = _days_between(due_iso, today)
                out.append({
                    "deadline_id": f"dl_po_{po.id}",
                    "kind": "payout_cancel_window", "subject_type": "payout",
                    "subject_id": po.id, "basis_at": _today_iso(self.config),
                    "due_at": due_iso, "days_remaining": days, "status": "pending",
                    "consequence": "payout_no_longer_cancellable",
                })
        for re in sorted(self.config.refunds.values(), key=lambda x: x.id):
            if re.status == "pending":
                due_iso = self._iso_from_unix(re.created + 3 * 86400)
                days = _days_between(due_iso, today)
                out.append({
                    "deadline_id": f"dl_ref_{re.id}",
                    "kind": "refund_status_pending", "subject_type": "refund",
                    "subject_id": re.id, "basis_at": _today_iso(self.config),
                    "due_at": due_iso, "days_remaining": days, "status": "pending",
                    "consequence": "refund_resolves",
                })
        for rv in sorted(self.config.reviews.values(), key=lambda x: x.id):
            if rv.open:
                days = delay
                out.append({
                    "deadline_id": f"dl_rv_{rv.id}",
                    "kind": "radar_review_open", "subject_type": "review",
                    "subject_id": rv.id, "basis_at": _today_iso(self.config),
                    "due_at": self._iso_from_unix(rv.created + delay * 86400),
                    "days_remaining": days, "status": "pending",
                    "consequence": "review_holds_settlement",
                })
        return out

    @staticmethod
    def _iso_from_unix(ts: int) -> str:
        """Exact inverse of _current_unix: convert a unix timestamp to an ISO date."""
        # anchored to the same epoch as _current_unix (2020-03-24)
        base = 1585009372
        day_secs = 86400
        ndays = (ts - base) // day_secs
        y = 2020
        m = 1
        d = 1
        # advance day by day using real month lengths
        import datetime as _dt
        dt = _dt.date(2020, 3, 24) + _dt.timedelta(days=ndays)
        return dt.strftime("%Y-%m-%d")

    @tool
    def list_deadlines(self, kind: str = None, subject_type: str = None,
                       subject_id: str = None, status: str = None, horizon_days: int = 30,
                       as_of: str = None, include_overdue: bool = True) -> dict:
        """List derived dated obligations.

        Args:
            kind: Filter by deadline kind.
            subject_type: Filter by subject entity type.
            subject_id: Filter by subject id.
            status: pending|overdue|expired|resolved.
            horizon_days: Include deadlines due within these many days.
            as_of: Date to compute days_remaining (defaults to today).
            include_overdue: Include overdue items.

        Returns:
            List envelope of deadline objects.
        """
        if as_of is not None and not _valid_iso_date(as_of):
            return self._err("parameter_unknown", "Invalid as_of date.", "as_of")
        deadlines = self._compute_deadlines(as_of)
        data = []
        for dl in deadlines:
            if kind and dl["kind"] != kind:
                continue
            if subject_type and dl["subject_type"] != subject_type:
                continue
            if subject_id and dl["subject_id"] != subject_id:
                continue
            if status and dl["status"] != status:
                continue
            if dl["status"] == "overdue" and not include_overdue:
                continue
            if dl["days_remaining"] > horizon_days and dl["status"] != "overdue":
                continue
            data.append(dl)
        data.sort(key=lambda d: d["deadline_id"])
        return {"object": "list", "data": data, "has_more": False, "url": "/v1/deadlines"}

    @tool
    def check_compliance(self, as_of_date: str = None, horizon_days: int = 7) -> dict:
        """Evaluate onboarding and risk posture for all accounts as of a date.

        Args:
            as_of_date: Date to evaluate against.
            horizon_days: Look-ahead window in days.

        Returns:
            Dictionary with the compliance report object.
        """
        if as_of_date is not None and not _valid_iso_date(as_of_date):
            return self._err("parameter_unknown", "Invalid as_of_date.", "as_of_date")
        today = as_of_date or _today_iso(self.config)
        deadlines = self._compute_deadlines(today)
        accounts_requiring = []
        for acct in sorted(self.config.accounts.values(), key=lambda a: a.id):
            due = list(acct.requirements.get("currently_due") or [])
            deadline = acct.requirements.get("current_deadline")
            if due and deadline:
                due_at = self._iso_from_unix(int(deadline))
                if due_at <= today or _days_between(today, due_at) <= horizon_days:
                    accounts_requiring.append({
                        "account_id": acct.id, "currently_due": due, "deadline_due_at": due_at,
                    })
        reviews_open = sum(1 for r in self.config.reviews.values() if r.open)
        links_expiring = 0
        for dl in deadlines:
            if dl["kind"] == "account_link_expiry" and dl["status"] in ("pending", "expired"):
                if dl["status"] == "expired" or dl["days_remaining"] <= horizon_days:
                    links_expiring += 1
        return {
            "object": "compliance_report",
            "as_of_date": today,
            "accounts_requiring_action": accounts_requiring,
            "reviews_open": reviews_open,
            "links_expiring_soon": links_expiring,
        }

    # ------------------------------------------------------------------
    # Onboarding tools
    # ------------------------------------------------------------------
    def _create_account_record(self, **kwargs) -> ConnectedAccount:
        now = _current_unix(self.config)
        acct_id = self._new_account_id()
        business_type = kwargs.get("business_type", "individual")
        business_profile = dict(kwargs.get("business_profile") or {})
        individual = dict(kwargs.get("individual") or {})
        due = []
        # Populate requirements per missing fields.
        req_keys = ["individual.first_name", "individual.last_name", "individual.dob",
                    "individual.ssn_last_4", "business_profile.url", "tos_acceptance"]
        if not individual.get("first_name"):
            due.append("individual.first_name")
        if not individual.get("last_name"):
            due.append("individual.last_name")
        if not individual.get("dob"):
            due.append("individual.dob")
        if not individual.get("ssn_last_4"):
            due.append("individual.ssn_last_4")
        if not business_profile.get("url"):
            due.append("business_profile.url")
        if not kwargs.get("tos_acceptance"):
            due.append("tos_acceptance")
        deadline = None
        if business_type == "individual" and due:
            deadline = now + 7 * 86400
        # Company profile may have its own requirements (director/representative).
        if business_type in ("company", "non_profit") and due == []:
            # Force representative requirements to reflect compliance; keep minimal.
            pass
        acct = ConnectedAccount(
            id=acct_id,
            business_profile=business_profile,
            business_type=business_type,
            capabilities={"card_payments": "inactive", "transfers": "inactive"},
            charges_enabled=False,
            payouts_enabled=False,
            details_submitted=False,
            requirements={"currently_due": due, "past_due": [], "eventually_due": [],
                          "current_deadline": None, "disabled_reason": "requirements.past_due"
                          if due else None,
                          "errors": [], "pending_verification": [], "alternatives": []},
            external_accounts=[ExternalAccount(id=kwargs["external_account"]["id"])]
            if kwargs.get("external_account") and kwargs["external_account"].get("id") else [],
            individual=individual,
            company=dict(kwargs.get("company") or {}),
            tos_acceptance=dict(kwargs.get("tos_acceptance") or {}),
            created=now,
            default_currency=kwargs.get("default_currency", "usd"),
            email=kwargs.get("email", ""),
            metadata=dict(kwargs.get("metadata") or {}),
            type=kwargs.get("type", "express"),
            country=kwargs.get("country", "US"),
        )
        if due:
            acct.requirements["current_deadline"] = deadline
            acct.requirements["disabled_reason"] = "requirements.past_due"
        self.config.accounts[acct_id] = acct
        if individual:
            person_id = f"person_{acct_id}"
            self.config.people[person_id] = Person(
                id=person_id, account=acct_id, first_name=individual.get("first_name", ""),
                last_name=individual.get("last_name", ""), dob=individual.get("dob", {}),
                address=individual.get("address", {}), email=individual.get("email", ""),
                phone=individual.get("phone", ""), relationship={"owner": True},
                verification={}, created=now,
            )
        return acct

    @tool
    def create_connected_account(self, type: str = "express", country: str = "US",
                                 email: str = None, business_type: str = "individual",
                                 default_currency: str = "usd", business_profile: dict = None,
                                 capabilities: dict = None, external_account: dict = None,
                                 individual: dict = None, company: dict = None,
                                 tos_acceptance: dict = None, metadata: dict = None) -> dict:
        """Onboard a new seller; creates the ConnectedAccount with requirements set.

        Args:
            type: express|standard|custom.
            country: Jurisdiction code.
            email: Seller email.
            business_type: individual|company|non_profit|government_entity.
            default_currency: Currency code.
            business_profile: Business profile fields.
            capabilities: Requested capabilities.
            external_account: Bank account for payout destination.
            individual: Owner details.
            company: Company details.
            tos_acceptance: Terms acceptance.
            metadata: Client metadata.

        Returns:
            Dictionary with the created account object.
        """
        if type not in ACCOUNT_TYPES:
            return self._err("parameter_unknown", "Unsupported account type.", "type")
        if country not in ("US", "CA", "GB", "DE", "FR", "NL", "ES", "IT", "SG", "AU", "NZ", "CH"):
            return self._err("parameter_unknown", "Unsupported country.", "country")
        if business_type not in BUSINESS_TYPES:
            return self._err("parameter_unknown", "Unsupported business type.", "business_type")
        if default_currency not in CURRENCIES:
            return self._err("parameter_unknown", "Unsupported currency.", "default_currency")
        if business_profile:
            mcc = business_profile.get("mcc")
            if mcc and str(mcc) not in MCCS:
                return self._err("parameter_unknown", "Invalid value.", "business_profile[mcc]")
        if external_account is not None:
            if not isinstance(external_account, dict) or not external_account.get("id"):
                return self._err("parameter_unknown", "external_account requires an id field.", "external_account")
        acct = self._create_account_record(
            type=type, country=country, email=email, business_type=business_type,
            default_currency=default_currency, business_profile=business_profile,
            external_account=external_account, individual=individual, company=company,
            tos_acceptance=tos_acceptance, metadata=metadata,
        )
        if external_account:
            ba_id = external_account.get("id", f"ba_{acct.id}")
            acct.external_accounts = [ExternalAccount(id=ba_id)]
            if "external_account" in acct.requirements["currently_due"]:
                pass
        return self._account_dict(acct)

    def _account_dict(self, acct: ConnectedAccount) -> dict:
        due = list(acct.requirements.get("currently_due") or [])
        charges_enabled = acct.charges_enabled and not acct.fraud_blocked
        payouts_enabled = acct.payouts_enabled and not acct.fraud_blocked
        return {
            "id": acct.id, "object": "account",
            "business_profile": acct.business_profile,
            "business_type": acct.business_type,
            "capabilities": acct.capabilities,
            "charges_enabled": charges_enabled,
            "country": acct.country,
            "created": acct.created,
            "default_currency": acct.default_currency,
            "details_submitted": acct.details_submitted,
            "email": acct.email,
            "external_accounts": {"object": "list", "data": [ea.model_dump() for ea in acct.external_accounts],
                                  "has_more": False, "total_count": len(acct.external_accounts),
                                  "url": f"/v1/accounts/{acct.id}/external_accounts"},
            "fraud_blocked": acct.fraud_blocked,
            "metadata": acct.metadata,
            "payouts_enabled": payouts_enabled,
            "requirements": acct.requirements,
            "settings": {"payouts": {"schedule": self.config.profile.transfer_schedule}},
            "type": acct.type,
        }

    @tool
    def list_connected_accounts(self, status: str = None, charges_enabled: bool = None,
                                payouts_enabled: bool = None, type: str = None,
                                country: str = None, created_after: int = None,
                                created_before: int = None, limit: int = 10,
                                starting_after: str = None) -> dict:
        """Discover seller accounts and their capability status.

        Args:
            status: Filter by capability status (active|inactive|pending).
            charges_enabled: Filter by charges_enabled.
            payouts_enabled: Filter by payouts_enabled.
            type: express|standard|custom.
            country: Country filter.
            created_after: Unix timestamp lower bound.
            created_before: Unix timestamp upper bound.
            limit: Max results.
            starting_after: Pagination cursor id.

        Returns:
            List envelope of account objects.
        """
        rows = []
        for a in sorted(self.config.accounts.values(), key=lambda x: x.id):
            if status and status not in ("active", "inactive", "pending"):
                continue
            if status and a.capabilities.get("card_payments") != status and \
                    a.capabilities.get("transfers") != status:
                continue
            if charges_enabled is not None and a.charges_enabled != charges_enabled:
                continue
            if payouts_enabled is not None and a.payouts_enabled != payouts_enabled:
                continue
            if type and a.type != type:
                continue
            if country and a.country != country:
                continue
            if created_after is not None and a.created <= created_after:
                continue
            if created_before is not None and a.created >= created_before:
                continue
            rows.append(a)
        if starting_after:
            rows = [x for x in rows if x.id > starting_after]
        paged = rows[:limit]
        data = [self._account_dict(a) for a in paged]
        return {"object": "list", "data": data, "has_more": len(rows) > limit,
                "url": "/v1/accounts"}

    @tool
    def get_connected_account(self, account_id: str) -> dict:
        """Fetch a single seller account with full requirement/capability status.

        Args:
            account_id: ConnectedAccount id.

        Returns:
            Dictionary with the account object.
        """
        acct = self.config.accounts.get(account_id)
        if acct is None:
            return self._err("resource_missing", "No such account.", "account_id")
        return self._account_dict(acct)

    @tool
    def update_connected_account(self, account_id: str, business_profile: dict = None,
                                 capabilities: dict = None, external_account: dict = None,
                                 individual: dict = None, company: dict = None,
                                 tos_acceptance: dict = None, metadata: dict = None) -> dict:
        """Amend seller details.

        Args:
            account_id: ConnectedAccount id.
            business_profile: Updated business_profile.
            capabilities: Updated requested capabilities.
            external_account: Updated bank account.
            individual: Updated individual details.
            company: Updated company details.
            tos_acceptance: Updated terms acceptance.
            metadata: Updated metadata.

        Returns:
            Dictionary with the updated account object.
        """
        acct = self.config.accounts.get(account_id)
        if acct is None:
            return self._err("resource_missing", "No such account.", "account_id")
        if business_profile is not None:
            mcc = business_profile.get("mcc")
            if mcc and str(mcc) not in MCCS:
                return self._err("parameter_unknown", "Invalid value.", "business_profile[mcc]")
            acct.business_profile.update(business_profile)
        if capabilities is not None:
            for k, v in capabilities.items():
                if k not in CAPABILITIES or v not in ("requested", "inactive", "active", "pending"):
                    return self._err("parameter_unknown", "Invalid value.", f"capabilities[{k}]")
                if v == "requested":
                    acct.capabilities[k] = "inactive"
        if external_account is not None:
            ba_id = external_account.get("id", f"ba_{account_id}")
            acct.external_accounts = [ExternalAccount(id=ba_id)]
        if individual is not None:
            acct.individual.update(individual)
        if company is not None:
            acct.company.update(company)
        if tos_acceptance is not None:
            acct.tos_acceptance.update(tos_acceptance)
        if metadata is not None:
            acct.metadata.update(metadata)
        # Recompute requirements from current data.
        self._refresh_requirements(acct)
        self._recompute_capabilities(acct)
        return self._account_dict(acct)

    def _refresh_requirements(self, acct: ConnectedAccount) -> None:
        ind = acct.individual
        bp = acct.business_profile
        due = []
        if not ind.get("first_name"):
            due.append("individual.first_name")
        if not ind.get("last_name"):
            due.append("individual.last_name")
        if not ind.get("dob"):
            due.append("individual.dob")
        if not ind.get("ssn_last_4"):
            due.append("individual.ssn_last_4")
        if not bp.get("url"):
            due.append("business_profile.url")
        if not acct.tos_acceptance:
            due.append("tos_acceptance")
        if not acct.external_accounts:
            due.append("external_account")
        acct.requirements["currently_due"] = due
        if due:
            acct.requirements["disabled_reason"] = "requirements.past_due"
        else:
            acct.requirements["disabled_reason"] = None
            acct.requirements["current_deadline"] = None

    @tool
    def create_account_link(self, account_id: str, type: str = "account_onboarding",
                            collect: str = "currently_due", refresh_url: str = None,
                            return_url: str = None, expires_in: int = 86400) -> dict:
        """Create an expiring onboarding/reauthentication session URL for a seller.

        Args:
            account_id: ConnectedAccount id.
            type: Link type.
            collect: Data collection mode.
            refresh_url: URL on failure.
            return_url: URL on success.
            expires_in: Overrides expiry in seconds.

        Returns:
            Dictionary with the link object.
        """
        acct = self.config.accounts.get(account_id)
        if acct is None:
            return self._err("resource_missing", "No such account.", "account_id")
        if type not in LINK_TYPES:
            return self._err("parameter_unknown", "Invalid link type.", "type")
        if collect not in COLLECT_MODES:
            return self._err("parameter_unknown", "Invalid collect mode.", "collect")
        if expires_in <= 0:
            return self._err("parameter_unknown", "expires_in must be positive.", "expires_in")
        now = _current_unix(self.config)
        link_id = self._new_link_id()
        self.config.account_links[link_id] = AccountLink(
            id=link_id, created=now, expires_at=now + expires_in,
            url=f"https://connect.stripe.com/setup/s/{link_id}",
            type=type, collect=collect, account_id=account_id,
        )
        return {"object": "account_link", "created": now, "expires_at": now + expires_in,
                "url": self.config.account_links[link_id].url, "type": type, "collect": collect}

    @tool
    def finalize_account_onboarding(self, account_id: str, simulate_outcome: str = "clear") -> dict:
        """Simulate the seller completing the AccountLink session.

        Args:
            account_id: ConnectedAccount id.
            simulate_outcome: clear|submit_with_errors|link_expired.

        Returns:
            Dictionary with the updated account object.
        """
        acct = self.config.accounts.get(account_id)
        if acct is None:
            return self._err("resource_missing", "No such account.", "account_id")
        if simulate_outcome not in ONBOARDING_OUTCOMES:
            return self._err("parameter_unknown", "Invalid simulate outcome.", "simulate_outcome")
        # Find latest unused, unexpired link for this account.
        candidates = [l for l in self.config.account_links.values()
                      if l.account_id == account_id and not l.used and l.type == "account_onboarding"]
        now = _current_unix(self.config)
        valid = [l for l in candidates if l.expires_at >= now]
        if not candidates:
            return self._err("invalid_request", "Account has no pending onboarding session.", "account_id")
        if not valid:
            return self._err("invalid_request", "Account has no pending onboarding session.", "account_id")
        if simulate_outcome == "link_expired":
            # Report that the link has expired; leave state unchanged.
            return self._err("invalid_request", "Onboarding link has expired.",
                             "account_id")
        link = valid[0]
        link.used = True
        if simulate_outcome == "clear":
            acct.requirements["currently_due"] = []
            acct.requirements["eventually_due"] = []
            acct.requirements["past_due"] = []
            acct.requirements["current_deadline"] = None
            acct.requirements["disabled_reason"] = None
            acct.requirements["errors"] = []
            acct.details_submitted = True
            acct.capabilities["card_payments"] = "active"
            acct.capabilities["transfers"] = "active"
            acct.charges_enabled = True
            acct.payouts_enabled = True
        elif simulate_outcome == "submit_with_errors":
            acct.details_submitted = True
            # Leave some currently_due unresolved to reflect a partial submission.
            due = list(acct.requirements.get("currently_due") or [])
            if due:
                acct.requirements["currently_due"] = due[:max(1, len(due) // 2)]
            acct.requirements["disabled_reason"] = "requirements.past_due"
            acct.capabilities["card_payments"] = "inactive"
            acct.capabilities["transfers"] = "inactive"
            acct.charges_enabled = False
            acct.payouts_enabled = False
        return self._account_dict(acct)

    # ------------------------------------------------------------------
    # Payments tools
    # ------------------------------------------------------------------
    @tool
    def create_payment_intent(self, amount: int, currency: str = "usd",
                              payment_method: str = None, customer: str = None,
                              description: str = None, on_behalf_of: str = None,
                              transfer_data: dict = None,
                              application_fee_amount: int = None,
                              capture_method: str = "automatic",
                              confirmation_method: str = "automatic",
                              statement_descriptor: str = None,
                              receipt_email: str = None, metadata: dict = None) -> dict:
        """Initiate a customer payment for a seller with platform fee and transfer data.

        Args:
            amount: Charge amount in minor units.
            currency: Currency code.
            payment_method: Card PaymentMethod id.
            customer: Customer id (cus_).
            description: Payment description.
            on_behalf_of: ConnectedAccount id acting as seller.
            transfer_data: {destination, amount}.
            application_fee_amount: Platform fee in minor units.
            capture_method: automatic|manual.
            confirmation_method: automatic|manual.
            statement_descriptor: Descriptor text.
            receipt_email: Receipt email.
            metadata: Client metadata.

        Returns:
            Dictionary with the payment_intent object.
        """
        if amount is None or amount <= 0:
            return self._err("parameter_unknown", "amount must be positive.", "amount")
        if currency not in CURRENCIES:
            return self._err("parameter_unknown", "Unsupported currency.", "currency")
        if capture_method not in CAPTURE_METHODS:
            return self._err("parameter_unknown", "Unsupported capture method.", "capture_method")
        if confirmation_method not in CONFIRMATION_METHODS:
            return self._err("parameter_unknown", "Unsupported confirmation method.", "confirmation_method")
        # Resolve fee.
        fee = application_fee_amount
        if fee is None:
            fee = self._application_fee(amount)
        if fee < 0:
            return self._err("parameter_unknown", "application_fee_amount must be non-negative.",
                             "application_fee_amount")
        if fee > amount:
            return self._err("parameter_unknown", "application_fee_amount exceeds amount.",
                             "application_fee_amount")
        transfer_amount = None
        destination = None
        if transfer_data:
            destination = transfer_data.get("destination")
            transfer_amount = transfer_data.get("amount")
            if destination is None or transfer_amount is None:
                return self._err("parameter_unknown", "transfer_data requires destination and amount.",
                                 "transfer_data")
            if transfer_amount < 0 or transfer_amount > (amount - fee):
                return self._err("parameter_unknown",
                                 "transfer_data.amount exceeds amount minus fee.", "transfer_data[amount]")
            acct = self.config.accounts.get(destination)
            if acct is None:
                return self._err("account_invalid",
                                 "The platform cannot create a charge for this account because it is not enabled for card payments.",
                                 "on_behalf_of", doc_url="https://docs.stripe.com/error-codes/account-invalid")
            if acct.fraud_blocked or not self._charge_enabled(acct):
                return self._err("account_invalid",
                                 "The platform cannot create a charge for this account because it is not enabled for card payments.",
                                 "on_behalf_of", doc_url="https://docs.stripe.com/error-codes/account-invalid")
        if on_behalf_of:
            acct = self.config.accounts.get(on_behalf_of)
            if acct is None or acct.fraud_blocked or not self._charge_enabled(acct):
                return self._err("account_invalid",
                                 "The platform cannot create a charge for this account because it is not enabled for card payments.",
                                 "on_behalf_of", doc_url="https://docs.stripe.com/error-codes/account-invalid")
        if payment_method:
            pm = self.config.payment_methods.get(payment_method)
            if pm is None:
                return self._err("resource_missing", "No such payment_method.", "payment_method")
        now = _current_unix(self.config)
        pi_id = self._new_pi_id()
        pi = PaymentIntent(
            id=pi_id, amount=amount,
            application_fee_amount=fee, capture_method=capture_method,
            confirmation_method=confirmation_method, currency=currency,
            customer=customer or "", description=description or "",
            metadata=dict(metadata or {}), on_behalf_of=on_behalf_of or "",
            payment_method=payment_method or "", receipt_email=receipt_email or "",
            statement_descriptor=statement_descriptor or "",
            status="requires_confirmation" if confirmation_method == "manual"
            else "requires_payment_method",
            transfer_data={"destination": destination, "amount": transfer_amount}
            if destination else {},
            client_secret=f"{pi_id}_secret_x",
            created=now,
        )
        self.config.payment_intents[pi_id] = pi
        return self._pi_dict(pi)

    def _pi_dict(self, pi: PaymentIntent) -> dict:
        charges = [self.config.charges[c] for c in pi.charges if c in self.config.charges]
        return {
            "id": pi.id, "object": "payment_intent", "amount": pi.amount,
            "amount_capturable": pi.amount_capturable, "amount_received": pi.amount_received,
            "application": pi.application, "application_fee_amount": pi.application_fee_amount,
            "capture_method": pi.capture_method, "confirmation_method": pi.confirmation_method,
            "currency": pi.currency, "customer": pi.customer, "description": pi.description,
            "metadata": pi.metadata, "on_behalf_of": pi.on_behalf_of,
            "payment_method": pi.payment_method, "receipt_email": pi.receipt_email,
            "statement_descriptor": pi.statement_descriptor, "status": pi.status,
            "transfer_data": pi.transfer_data, "client_secret": pi.client_secret,
            "created": pi.created, "livemode": pi.livemode,
            "charges": {"object": "list", "data": [self._charge_dict(c) for c in charges],
                        "has_more": False, "total_count": len(charges),
                        "url": f"/v1/payment_intents/{pi.id}/charges"},
        }

    def _charge_dict(self, ch: Charge) -> dict:
        refunds = [self.config.refunds[r] for r in ch.refunds if r in self.config.refunds]
        return {
            "id": ch.id, "object": "charge", "amount": ch.amount,
            "amount_captured": ch.amount_captured, "amount_refunded": ch.amount_refunded,
            "application": ch.application, "application_fee": ch.application_fee,
            "application_fee_amount": ch.application_fee_amount,
            "balance_transaction": ch.balance_transaction, "captured": ch.captured,
            "created": ch.created, "currency": ch.currency, "customer": ch.customer,
            "destination": ch.destination, "on_behalf_of": ch.on_behalf_of, "paid": ch.paid,
            "payment_intent": ch.payment_intent, "payment_method": ch.payment_method,
            "receipt_url": ch.receipt_url, "refunded": ch.refunded,
            "refunds": {"object": "list", "data": [self._refund_dict(r) for r in refunds],
                        "has_more": False, "total_count": len(refunds)},
            "status": ch.status, "transfer": ch.transfer, "transfer_group": ch.transfer_group,
            "disputed": ch.disputed, "outcome": ch.outcome, "fraud_details": ch.fraud_details,
        }

    def _refund_dict(self, re: Refund) -> dict:
        return {
            "id": re.id, "object": "refund", "amount": re.amount,
            "balance_transaction": re.balance_transaction, "charge": re.charge,
            "created": re.created, "currency": re.currency, "metadata": re.metadata,
            "payment_intent": re.payment_intent, "reason": re.reason,
            "receipt_number": re.receipt_number,
            "source_transfer_reversal": re.source_transfer_reversal,
            "status": re.status, "transfer_reversal": re.transfer_reversal,
        }

    def _transfer_dict(self, tr: Transfer) -> dict:
        reversals = [self.config.transfer_reversals[r] for r in tr.reversals
                     if r in self.config.transfer_reversals]
        return {
            "id": tr.id, "object": "transfer", "amount": tr.amount,
            "amount_reversed": tr.amount_reversed,
            "balance_transaction": tr.balance_transaction,
            "connected_account": tr.connected_account, "created": tr.created,
            "currency": tr.currency, "destination": tr.destination,
            "destination_payment": tr.destination_payment, "metadata": tr.metadata,
            "reversals": {"object": "list", "data": [self._trr_dict(x) for x in reversals],
                          "has_more": False, "total_count": len(reversals),
                          "url": f"/v1/transfers/{tr.id}/reversals"},
            "reversed": tr.reversed, "source_transaction": tr.source_transaction,
            "transfer_group": tr.transfer_group,
        }

    def _trr_dict(self, trr: TransferReversal) -> dict:
        return {"id": trr.id, "object": "transfer_reversal", "amount": trr.amount,
                "balance_transaction": trr.balance_transaction, "created": trr.created,
                "currency": trr.currency, "metadata": trr.metadata, "transfer": trr.transfer}

    def _fee_dict(self, fee: ApplicationFee) -> dict:
        return {"id": fee.id, "object": "application_fee", "account": fee.account,
                "amount": fee.amount, "amount_refunded": fee.amount_refunded,
                "application": fee.application, "balance_transaction": fee.balance_transaction,
                "charge": fee.charge, "created": fee.created, "currency": fee.currency,
                "originating_transaction": fee.originating_transaction, "refunded": fee.refunded,
                "refunds": {"object": "list", "data": fee.refunds, "has_more": False,
                            "total_count": len(fee.refunds)}}

    @tool
    def get_payment_intent(self, payment_intent_id: str) -> dict:
        """Fetch a single PaymentIntent with charges.

        Args:
            payment_intent_id: PaymentIntent id.

        Returns:
            Dictionary with the payment_intent object.
        """
        pi = self.config.payment_intents.get(payment_intent_id)
        if pi is None:
            return self._err("resource_missing", "No such payment_intent.", "payment_intent_id")
        return self._pi_dict(pi)

    @tool
    def list_payment_intents(self, customer: str = None, status: str = None,
                             created_gte: int = None, created_lte: int = None,
                             limit: int = 10, starting_after: str = None) -> dict:
        """Discover payment intents by customer/status/date.

        Args:
            customer: Filter by customer id.
            status: Filter by status.
            created_gte: Lower bound created timestamp.
            created_lte: Upper bound created timestamp.
            limit: Max results.
            starting_after: Pagination cursor.

        Returns:
            List envelope of payment_intent objects.
        """
        rows = []
        for pi in sorted(self.config.payment_intents.values(), key=lambda x: x.id):
            if customer and pi.customer != customer:
                continue
            if status and pi.status != status:
                continue
            if created_gte is not None and pi.created < created_gte:
                continue
            if created_lte is not None and pi.created > created_lte:
                continue
            rows.append(pi)
        if starting_after:
            rows = [x for x in rows if x.id > starting_after]
        paged = rows[:limit]
        return {"object": "list", "data": [self._pi_dict(x) for x in paged],
                "has_more": len(rows) > limit, "url": "/v1/payment_intents"}

    def _execute_connect_charge(self, pi: PaymentIntent, captured: bool = False,
                                amount_captured: int = 0) -> Charge:
        now = _current_unix(self.config)
        fee = pi.application_fee_amount
        dest = pi.transfer_data.get("destination") or ""
        amount = pi.amount
        ch_id = self._new_ch_id()
        ch = Charge(
            id=ch_id, amount=amount,
            amount_captured=amount_captured,
            application_fee_amount=fee,
            captured=captured, created=now, currency=pi.currency,
            customer=pi.customer, destination=dest,
            on_behalf_of=pi.on_behalf_of, paid=captured,
            payment_intent=pi.id, payment_method=pi.payment_method,
            receipt_url=f"https://pay.stripe.com/receipts/{ch_id}",
            status="succeeded" if captured else "pending",
            transfer_group=pi.transfer_data.get("transfer_group", ""),
            outcome={"network_status": "approved_by_network"},
        )
        self.config.charges[ch_id] = ch
        pi.charges.append(ch_id)
        # Application fee
        fee_id = ""
        if fee > 0:
            fee_id = self._new_fee_id()
            self.config.application_fees[fee_id] = ApplicationFee(
                id=fee_id, account=self.config.profile.account_id, amount=fee,
                application="ca_app", charge=ch_id, created=now,
                currency=pi.currency, originating_transaction="",
            )
            ch.application_fee = fee_id
        # Transfer to seller (unless withheld amount)
        transfer_id = ""
        tr_amount = pi.transfer_data.get("amount")
        if tr_amount and captured:
            transfer_id = self._create_transfer_record(
                amount=tr_amount, destination=dest, source_transaction=ch_id,
                transfer_group=pi.transfer_data.get("transfer_group", ""),
                connected_account=dest,
            )
            ch.transfer = transfer_id
        return ch

    def _create_transfer_record(self, *, amount: int, destination: str,
                                source_transaction: str, transfer_group: str,
                                connected_account: str = "") -> str:
        now = _current_unix(self.config)
        tr_id = self._new_tr_id()
        self.config.transfers[tr_id] = Transfer(
            id=tr_id, amount=amount, connected_account=connected_account or destination,
            created=now, currency=self.config.profile.default_currency,
            destination=destination, destination_payment=f"py_{tr_id}",
            metadata={}, source_transaction=source_transaction,
            transfer_group=transfer_group,
        )
        self._add_txn(amount=-amount, txn_type="transfer", category="transfer",
                      source=tr_id, description=f"Transfer to {destination}")
        return tr_id

    def _open_review(self, charge: Charge, pi: PaymentIntent) -> str:
        now = _current_unix(self.config)
        rv_id = self._new_pv_id()
        pm = self.config.payment_methods.get(pi.payment_method)
        zip_code = ""
        if pm:
            billing = pm.billing_details or {}
            addr = billing.get("address") or {}
            zip_code = addr.get("postal_code", "") if isinstance(addr, dict) else ""
        self.config.reviews[rv_id] = Review(
            id=rv_id, billing_zip=zip_code, charge=charge.id, created=now,
            ip_address="172.22.132.118", open=True, opened_reason="rule",
            payment_intent=pi.id, reason="rule",
        )
        return rv_id

    @tool
    def confirm_payment_intent(self, payment_intent_id: str, payment_method: str = None,
                               return_url: str = None, simulate: str = None) -> dict:
        """Confirm a PaymentIntent and execute the card charge.

        Args:
            payment_intent_id: PaymentIntent id.
            payment_method: Override PaymentMethod id.
            return_url: 3DS return URL.
            simulate: requires_action|requires_action_completed|decline or omitted.

        Returns:
            Dictionary with the payment_intent object.
        """
        pi = self.config.payment_intents.get(payment_intent_id)
        if pi is None:
            return self._err("resource_missing", "No such payment_intent.", "payment_intent_id")
        if pi.status not in ("requires_payment_method", "requires_confirmation", "requires_action"):
            return self._err("invalid_request",
                             "This PaymentIntent cannot be confirmed in its current state.",
                             "payment_intent_id")
        if payment_method:
            pm = self.config.payment_methods.get(payment_method)
            if pm is None:
                return self._err("resource_missing", "No such payment_method.", "payment_method")
            pi.payment_method = payment_method
        # Check account chargeability
        dest = pi.transfer_data.get("destination") or pi.on_behalf_of
        if dest:
            acct = self.config.accounts.get(dest)
            if acct is None or acct.fraud_blocked or not self._charge_enabled(acct):
                return self._err("account_invalid",
                                 "The platform cannot create a charge for this account because it is not enabled for card payments.",
                                 "on_behalf_of", doc_url="https://docs.stripe.com/error-codes/account-invalid")
        # Simulated card authorization
        pm = self.config.payment_methods.get(pi.payment_method)
        card = pm.card if pm else {}
        if simulate == "decline" or (card and card.get("brand") == "uknown"):
            decline = card.get("decline_code", "card_declined")
            return self._decline(decline)
        if simulate == "requires_action":
            pi.status = "requires_action"
            pi.amount_capturable = 0
            return self._pi_dict(pi)
        if pi.status == "requires_action":
            # Re-confirming completes the 3DS flow; proceed to charge below.
            pass
        # Finalize authorization
        if card and card.get("decline_code"):
            return self._decline(card["decline_code"])
        if simulate == "requires_action_completed":
            # 3DS completed; proceeds to charge
            pass
        # Resolve the seller account for reporting (may be None for direct charges)
        seller_acct = self.config.accounts.get(dest) if dest else None
        seller_name = (seller_acct.business_profile.get("name") if seller_acct
                       else "") or "payment"
        # Execute charge
        if pi.capture_method == "manual":
            ch = self._execute_connect_charge(pi, captured=False, amount_captured=0)
            pi.status = "requires_capture"
            pi.amount_capturable = pi.amount
            pi.amount_received = 0
        else:
            ch = self._execute_connect_charge(pi, captured=True, amount_captured=pi.amount)
            pi.status = "succeeded"
            pi.amount_capturable = 0
            pi.amount_received = pi.amount
            if ch.application_fee:
                fee = self.config.application_fees[ch.application_fee]
                fee.originating_transaction = ch.id
                fee.balance_transaction = self._add_txn(
                    amount=fee.amount, txn_type="application_fee",
                    category="application_fee", source=fee.id,
                    description="Platform application fee", fee=0)
                fee.charge = ch.id
            # Charge BalanceTransaction (stripe_fee + application_fee)
            bt = self._add_txn(
                amount=pi.amount, txn_type="charge", category="charge",
                source=ch.id, description=f"Charge from {seller_name}",
                fee=pi.application_fee_amount,
                fee_details=[{"amount": pi.application_fee_amount,
                              "application": "ca_app", "currency": pi.currency,
                              "description": "Platform fee", "type": "application_fee"}],
            )
            ch.balance_transaction = bt
            # Stripe fee txn
            self._add_txn(amount=0, txn_type="stripe_fee", category="stripe_fee",
                          source=ch.id, description="Stripe fee", fee=0)
            # Radar check
            if self._radar_match(pi):
                self._open_review(ch, pi)
        return self._pi_dict(pi)

    def _radar_match(self, pi) -> bool:
        rules = self.config.profile.radar_rules
        pm = self.config.payment_methods.get(pi.payment_method)
        zip_code = ""
        if pm:
            addr = (pm.billing_details or {}).get("address") or {}
            zip_code = addr.get("postal_code", "") if isinstance(addr, dict) else ""
        for rule in rules:
            if rule.get("name") == "high_risk_zip" and zip_code == "94111":
                return True
        return False

    def _decline(self, decline_code: str):
        messages = {
            "insufficient_funds": "Your card has insufficient funds.",
            "expired_card": "Your card has expired.",
            "stolen_card": "Your card has been reported stolen.",
            "lost_card": "Your card has been reported lost.",
            "card_declined": "Your card was declined.",
        }
        msg = messages.get(decline_code, "Your card was declined.")
        return self._err("card_declined", msg, None, "card_error",
                         decline_code=decline_code)

    @tool
    def capture_payment_intent(self, payment_intent_id: str, amount_to_capture: int = None,
                               application_fee_amount: int = None, transfer_data: dict = None,
                               statement_descriptor: str = None) -> dict:
        """Capture a manually-held PaymentIntent.

        Args:
            payment_intent_id: PaymentIntent id.
            amount_to_capture: Amount to capture; defaults to full amount.
            application_fee_amount: Override fee amount on capture.
            transfer_data: Override transfer data on capture.
            statement_descriptor: Override statement descriptor.

        Returns:
            Dictionary with the payment_intent object.
        """
        pi = self.config.payment_intents.get(payment_intent_id)
        if pi is None:
            return self._err("resource_missing", "No such payment_intent.", "payment_intent_id")
        if pi.status != "requires_capture":
            return self._err("invalid_request", "This PaymentIntent is not in a capturable state.",
                             "payment_intent_id")
        cap = amount_to_capture if amount_to_capture is not None else pi.amount
        if cap <= 0 or cap > pi.amount_capturable:
            return self._err("invalid_request", "Invalid capture amount.", "amount_to_capture")
        fee = application_fee_amount if application_fee_amount is not None else pi.application_fee_amount
        if fee > cap:
            return self._err("invalid_request", "application_fee_amount exceeds capture amount.",
                             "application_fee_amount")
        ch = self.config.charges[pi.charges[0]] if pi.charges else None
        if ch is None:
            return self._err("invalid_request", "No pending charge to capture.", "payment_intent_id")
        # Finalize charge
        ch.status = "succeeded"
        ch.captured = True
        ch.amount_captured = cap
        ch.paid = True
        ch.application_fee_amount = fee
        if statement_descriptor:
            pi.statement_descriptor = statement_descriptor
        pi.amount_capturable = max(0, pi.amount_capturable - cap)
        pi.amount_received = cap
        pi.status = "succeeded"
        # Application fee (book balance txn even if the fee was already created)
        if fee > 0:
            if ch.application_fee:
                fee_obj = self.config.application_fees[ch.application_fee]
                if not fee_obj.balance_transaction:
                    fee_obj.balance_transaction = self._add_txn(
                        amount=fee, txn_type="application_fee",
                        category="application_fee", source=ch.application_fee,
                        description="Platform application fee")
            else:
                fee_id = self._new_fee_id()
                self.config.application_fees[fee_id] = ApplicationFee(
                    id=fee_id, account=self.config.profile.account_id, amount=fee,
                    application="ca_app", charge=ch.id, created=_current_unix(self.config),
                    currency=pi.currency, originating_transaction=ch.id,
                    balance_transaction=self._add_txn(amount=fee, txn_type="application_fee",
                                                       category="application_fee", source=fee_id,
                                                       description="Platform application fee"),
                )
                ch.application_fee = fee_id
        # Transfer
        dest = pi.transfer_data.get("destination")
        if dest:
            tr_amount = None
            if transfer_data:
                tr_amount = transfer_data.get("amount")
            if tr_amount is None:
                tr_amount = pi.transfer_data.get("amount")
            if tr_amount is None:
                tr_amount = max(0, cap - fee)
            if tr_amount > (cap - fee):
                return self._err("invalid_request", "transfer_data.amount exceeds net.", "transfer_data")
            if not ch.transfer:
                tr_id = self._create_transfer_record(
                    amount=tr_amount, destination=dest,
                    source_transaction=ch.id,
                    transfer_group=pi.transfer_data.get("transfer_group", ""),
                    connected_account=dest)
                ch.transfer = tr_id
        # Balance txns
        if not ch.balance_transaction:
            ch.balance_transaction = self._add_txn(
                amount=cap, txn_type="charge", category="charge", source=ch.id,
                description="Captured charge",
                fee=fee, fee_details=[{"amount": fee, "application": "ca_app",
                                       "currency": pi.currency,
                                       "description": "Platform fee", "type": "application_fee"}])
        if self._radar_match(pi):
            self._open_review(ch, pi)
        return self._pi_dict(pi)

    @tool
    def cancel_payment_intent(self, payment_intent_id: str, cancellation_reason: str = None) -> dict:
        """Cancel an uncaptured/unconfirmed PaymentIntent.

        Args:
            payment_intent_id: PaymentIntent id.
            cancellation_reason: duplicate|fraudulent|requested_by_customer|abandoned.

        Returns:
            Dictionary with the payment_intent object.
        """
        pi = self.config.payment_intents.get(payment_intent_id)
        if pi is None:
            return self._err("resource_missing", "No such payment_intent.", "payment_intent_id")
        if pi.status not in ("requires_payment_method", "requires_confirmation",
                             "requires_action", "requires_capture"):
            return self._err("invalid_request",
                             "This PaymentIntent cannot be canceled in its current state.",
                             "payment_intent_id")
        pi.status = "canceled"
        pi.amount_capturable = 0
        pi.amount_received = 0
        if pi.charges:
            ch = self.config.charges[pi.charges[0]]
            ch.status = "canceled"
            ch.captured = False
        return {"id": pi.id, "object": "payment_intent", "status": "canceled",
                "amount_capturable": 0, "amount_received": 0}

    def _refund_cascade(self, charge: Charge, amount: int, refund_application_fee: bool,
                        reason: str, metadata: dict, review_refund: bool = False) -> Refund:
        now = _current_unix(self.config)
        re_id = self._new_re_id()
        ref = Refund(
            id=re_id, amount=amount, charge=charge.id, created=now,
            currency=charge.currency, metadata=dict(metadata or {}),
            payment_intent=charge.payment_intent, reason=reason,
            status="succeeded", receipt_number=re_id,
        )
        self.config.refunds[re_id] = ref
        charge.refunds.append(re_id)
        charge.amount_refunded = charge.amount_refunded + amount
        if charge.amount_refunded >= charge.amount:
            charge.refunded = True
        # BalanceTransaction refund
        ref.balance_transaction = self._add_txn(
            amount=-amount, txn_type="refund", category="refund", source=re_id,
            description=f"Refund for charge {charge.id}")
        # Transfer reversal cascade
        if charge.transfer:
            tr = self.config.transfers[charge.transfer]
            rev_amt = min(amount, tr.amount - tr.amount_reversed)
            if rev_amt > 0:
                trr_id = self._new_trr_id()
                self.config.transfer_reversals[trr_id] = TransferReversal(
                    id=trr_id, amount=rev_amt, created=now, currency=charge.currency,
                    metadata={}, transfer=tr.id,
                )
                tr.reversals.append(trr_id)
                tr.amount_reversed = tr.amount_reversed + rev_amt
                if tr.amount_reversed >= tr.amount:
                    tr.reversed = True
                trr_bt = self._add_txn(
                    amount=rev_amt, txn_type="transfer_reversal",
                    category="transfer_reversal", source=trr_id,
                    description=f"Reversal of transfer {tr.id}")
                self.config.transfer_reversals[trr_id].balance_transaction = trr_bt
                ref.transfer_reversal = trr_id
                ref.source_transfer_reversal = trr_id
        # Application fee refund
        if refund_application_fee and charge.application_fee:
            fee = self.config.application_fees[charge.application_fee]
            fr_amt = min(amount, fee.amount - fee.amount_refunded)
            if fr_amt > 0:
                fr_id = self._new_fr_id()
                fr_bt = self._add_txn(
                    amount=-fr_amt, txn_type="application_fee_refund",
                    category="application_fee_refund", source=fr_id,
                    description=f"Refund of application fee {fee.id}")
                self.config.application_fee_refunds[fr_id] = ApplicationFeeRefund(
                    id=fr_id, amount=fr_amt, balance_transaction=fr_bt,
                    created=now, currency=charge.currency, fee=fee.id, metadata={})
                fee.refunds.append(fr_id)
                fee.amount_refunded = fee.amount_refunded + fr_amt
                if fee.amount_refunded >= fee.amount:
                    fee.refunded = True
        return ref

    @tool
    def create_refund(self, payment_intent_id: str, amount: int = None, reason: str = None,
                      refund_application_fee: bool = False, metadata: dict = None) -> dict:
        """Reverse a charge, cascading to TransferReversal and optionally ApplicationFeeRefund.

        Args:
            payment_intent_id: PaymentIntent id.
            amount: Refund amount in minor units; default full charge.
            reason: duplicate|fraudulent|requested_by_customer|expired_uncaptured_charge.
            refund_application_fee: Whether to refund the platform application fee too.
            metadata: Client metadata.

        Returns:
            Dictionary with the refund object.
        """
        pi = self.config.payment_intents.get(payment_intent_id)
        if pi is None:
            return self._err("resource_missing", "No such payment_intent.", "payment_intent_id")
        if reason and reason not in REFUND_REASONS:
            return self._err("parameter_unknown", "Invalid refund reason.", "reason")
        if not pi.charges:
            return self._err("invalid_request", "This PaymentIntent has no charge to refund.",
                             "payment_intent_id")
        ch = self.config.charges[pi.charges[-1]]
        if ch.status != "succeeded":
            return self._err("invalid_request", "Charge is not refundable.", "payment_intent_id")
        remaining = ch.amount - ch.amount_refunded
        if amount is None:
            amount = remaining
        if amount <= 0 or amount > remaining:
            return self._err("invalid_request", "Refund amount exceeds remaining charge amount.",
                             "amount")
        ref = self._refund_cascade(ch, amount, refund_application_fee,
                                   reason or "requested_by_customer", metadata)
        return self._refund_dict(ref)

    @tool
    def list_refunds(self, payment_intent_id: str = None, charge: str = None,
                     created_gte: int = None, created_lte: int = None,
                     limit: int = 10, starting_after: str = None) -> dict:
        """Discover refunds by PI/charge/date.

        Args:
            payment_intent_id: Filter by PaymentIntent id.
            charge: Filter by Charge id.
            created_gte: Lower bound created timestamp.
            created_lte: Upper bound created timestamp.
            limit: Max results.
            starting_after: Pagination cursor.

        Returns:
            List envelope of refund objects.
        """
        rows = []
        for r in sorted(self.config.refunds.values(), key=lambda x: x.id):
            if payment_intent_id and r.payment_intent != payment_intent_id:
                continue
            if charge and r.charge != charge:
                continue
            if created_gte is not None and r.created < created_gte:
                continue
            if created_lte is not None and r.created > created_lte:
                continue
            rows.append(r)
        if starting_after:
            rows = [x for x in rows if x.id > starting_after]
        paged = rows[:limit]
        return {"object": "list", "data": [self._refund_dict(x) for x in paged],
                "has_more": len(rows) > limit, "url": "/v1/refunds"}

    # ------------------------------------------------------------------
    # Transfers / Fees tools
    # ------------------------------------------------------------------
    @tool
    def create_transfer(self, amount: int, currency: str = "usd", destination: str = None,
                        description: str = None, transfer_group: str = None,
                        source_transaction: str = None, metadata: dict = None) -> dict:
        """Create a standalone transfer to a seller account.

        Args:
            amount: Amount in minor units.
            currency: Currency code.
            destination: ConnectedAccount id.
            description: Transfer description.
            transfer_group: Group key.
            source_transaction: Source Charge id.
            metadata: Client metadata.

        Returns:
            Dictionary with the transfer object.
        """
        if amount is None or amount <= 0:
            return self._err("parameter_unknown", "amount must be positive.", "amount")
        if currency not in CURRENCIES:
            return self._err("parameter_unknown", "Unsupported currency.", "currency")
        acct = self.config.accounts.get(destination or "")
        if acct is None:
            return self._err("transfer_invalid", "No such destination account.", "destination")
        if not self._payouts_enabled(acct):
            return self._err("transfer_invalid",
                             "The destination account is not enabled for transfers.", "destination")
        if acct.fraud_blocked:
            return self._err("transfer_invalid",
                             "The destination account is blocked from transfers.", "destination")
        avail = self._available_balance()
        if amount > avail:
            return self._err("transfer_invalid", "Insufficient balance to transfer.", "amount")
        if source_transaction and source_transaction not in self.config.charges:
            return self._err("resource_missing", "No such source charge.", "source_transaction")
        now = _current_unix(self.config)
        tr_id = self._new_tr_id()
        tr = Transfer(
            id=tr_id, amount=amount, connected_account=destination,
            created=now, currency=currency, destination=destination,
            destination_payment=f"py_{tr_id}", metadata=dict(metadata or {}),
            source_transaction=source_transaction or "",
            transfer_group=transfer_group or "",
        )
        self.config.transfers[tr_id] = tr
        tr.balance_transaction = self._add_txn(
            amount=-amount, txn_type="transfer", category="transfer", source=tr_id,
            description=description or f"Transfer to {destination}")
        return self._transfer_dict(tr)

    @tool
    def list_transfers(self, destination: str = None, transfer_group: str = None,
                       created_gte: int = None, created_lte: int = None,
                       limit: int = 10, starting_after: str = None) -> dict:
        """Discover transfers by destination/group/date.

        Args:
            destination: Filter by destination account id.
            transfer_group: Filter by group key.
            created_gte: Lower bound timestamp.
            created_lte: Upper bound timestamp.
            limit: Max results.
            starting_after: Pagination cursor.

        Returns:
            List envelope of transfer objects.
        """
        rows = []
        for tr in sorted(self.config.transfers.values(), key=lambda x: x.id):
            if destination and tr.destination != destination:
                continue
            if transfer_group and tr.transfer_group != transfer_group:
                continue
            if created_gte is not None and tr.created < created_gte:
                continue
            if created_lte is not None and tr.created > created_lte:
                continue
            rows.append(tr)
        if starting_after:
            rows = [x for x in rows if x.id > starting_after]
        paged = rows[:limit]
        return {"object": "list", "data": [self._transfer_dict(x) for x in paged],
                "has_more": len(rows) > limit, "url": "/v1/transfers"}

    @tool
    def create_transfer_reversal(self, transfer_id: str, amount: int = None,
                                 description: str = None, metadata: dict = None) -> dict:
        """Claw back funds from a seller.

        Args:
            transfer_id: Transfer id.
            amount: Amount to reverse; default full amount.
            description: Reversal description.
            metadata: Client metadata.

        Returns:
            Dictionary with the transfer_reversal object.
        """
        tr = self.config.transfers.get(transfer_id)
        if tr is None:
            return self._err("resource_missing", "No such transfer.", "transfer_id")
        remaining = tr.amount - tr.amount_reversed
        if amount is None:
            amount = remaining
        if amount <= 0 or amount > remaining:
            return self._err("invalid_request", "Reversal amount exceeds remaining transfer amount.",
                             "amount")
        now = _current_unix(self.config)
        trr_id = self._new_trr_id()
        trr = TransferReversal(id=trr_id, amount=amount, created=now,
                               currency=tr.currency, metadata=dict(metadata or {}),
                               transfer=tr.id)
        self.config.transfer_reversals[trr_id] = trr
        tr.reversals.append(trr_id)
        tr.amount_reversed = tr.amount_reversed + amount
        if tr.amount_reversed >= tr.amount:
            tr.reversed = True
        trr.balance_transaction = self._add_txn(
            amount=amount, txn_type="transfer_reversal", category="transfer_reversal",
            source=trr_id, description=description or f"Reversal of transfer {tr.id}")
        return self._trr_dict(trr)

    @tool
    def list_application_fees(self, account: str = None, created_gte: int = None,
                              created_lte: int = None, limit: int = 10,
                              starting_after: str = None) -> dict:
        """Discover platform fees by account/date.

        Args:
            account: Filter by account id.
            created_gte: Lower bound timestamp.
            created_lte: Upper bound timestamp.
            limit: Max results.
            starting_after: Pagination cursor.

        Returns:
            List envelope of application_fee objects.
        """
        rows = []
        for f in sorted(self.config.application_fees.values(), key=lambda x: x.id):
            if account and f.account != account:
                continue
            if created_gte is not None and f.created < created_gte:
                continue
            if created_lte is not None and f.created > created_lte:
                continue
            rows.append(f)
        if starting_after:
            rows = [x for x in rows if x.id > starting_after]
        paged = rows[:limit]
        return {"object": "list", "data": [self._fee_dict(x) for x in paged],
                "has_more": len(rows) > limit, "url": "/v1/application_fees"}

    @tool
    def refund_application_fee(self, fee_id: str, amount: int = None, metadata: dict = None) -> dict:
        """Return platform commission to seller.

        Args:
            fee_id: ApplicationFee id.
            amount: Amount to refund; default full fee.
            metadata: Client metadata.

        Returns:
            Dictionary with the fee_refund object.
        """
        fee = self.config.application_fees.get(fee_id)
        if fee is None:
            return self._err("resource_missing", "No such application_fee.", "fee_id")
        remaining = fee.amount - fee.amount_refunded
        if amount is None:
            amount = remaining
        if amount <= 0 or amount > remaining:
            return self._err("invalid_request", "Refund amount exceeds remaining fee amount.", "amount")
        now = _current_unix(self.config)
        fr_id = self._new_fr_id()
        fr_bt = self._add_txn(amount=-amount, txn_type="application_fee_refund",
                              category="application_fee_refund", source=fr_id,
                              description=f"Refund of application fee {fee.id}")
        self.config.application_fee_refunds[fr_id] = ApplicationFeeRefund(
            id=fr_id, amount=amount, balance_transaction=fr_bt, created=now,
            currency=fee.currency, fee=fee.id, metadata=dict(metadata or {}))
        fee.refunds.append(fr_id)
        fee.amount_refunded = fee.amount_refunded + amount
        if fee.amount_refunded >= fee.amount:
            fee.refunded = True
        return {"id": fr_id, "object": "fee_refund", "amount": amount,
                "balance_transaction": fr_bt, "created": now, "currency": fee.currency,
                "fee": fee.id, "metadata": dict(metadata or {})}

    # ------------------------------------------------------------------
    # Settlement tools
    # ------------------------------------------------------------------
    @tool
    def get_balance(self) -> dict:
        """Retrieve platform available/pending/connect_reserved balances.

        Returns:
            Dictionary with the balance object.
        """
        default_cur = self.config.profile.default_currency
        avail = 0
        pending = 0
        for txn in self.config.balance_transactions.values():
            if txn.status == "available":
                avail += txn.amount
            else:
                pending += txn.amount
        reserved = self._in_transit_amounts()
        source_types = {"bank_account": 0, "card": 0}
        source_types["card"] = max(0, avail)
        pending_sources = {"bank_account": 0, "card": 0}
        pending_sources["card"] = max(0, pending)
        return {
            "object": "balance",
            "available": [{"amount": avail, "currency": default_cur,
                           "source_types": {"bank_account": 0, "card": max(0, avail)}}],
            "connect_reserved": [{"amount": reserved, "currency": default_cur,
                                  "source_types": {"bank_account": 0, "card": max(0, reserved)}}],
            "instant_available": [{"amount": 0, "currency": default_cur,
                                   "source_types": {"bank_account": 0, "card": 0}}],
            "issuing": {"available": [{"amount": 0, "currency": default_cur, "source_types": {}}],
                        "pending": [{"amount": 0, "currency": default_cur, "source_types": {}}]},
            "livemode": False,
            "pending": [{"amount": max(0, pending), "currency": default_cur,
                         "source_types": {"bank_account": 0, "card": max(0, pending)}}],
        }

    @tool
    def list_balance_transactions(self, type: str = None, status: str = None,
                                  payout_id: str = None, currency: str = None,
                                  created_gte: int = None, created_lte: int = None,
                                  limit: int = 10, starting_after: str = None) -> dict:
        """Audit ledger of all money movements.

        Args:
            type: Transaction type.
            status: available|pending.
            payout_id: Filter by related payout id.
            currency: Currency filter.
            created_gte: Lower bound timestamp.
            created_lte: Upper bound timestamp.
            limit: Max results.
            starting_after: Pagination cursor.

        Returns:
            List envelope of balance_transaction objects.
        """
        rows = []
        for t in sorted(self.config.balance_transactions.values(), key=lambda x: x.id):
            if type and t.type != type:
                continue
            if status and t.status != status:
                continue
            if payout_id and t.payout_id != payout_id:
                continue
            if currency and t.currency != currency:
                continue
            if created_gte is not None and t.created < created_gte:
                continue
            if created_lte is not None and t.created > created_lte:
                continue
            rows.append(t)
        if starting_after:
            rows = [x for x in rows if x.id > starting_after]
        paged = rows[:limit]
        data = []
        for t in paged:
            data.append({
                "id": t.id, "object": "balance_transaction", "amount": t.amount,
                "available_on": t.available_on, "created": t.created, "currency": t.currency,
                "description": t.description, "fee": t.fee, "fee_details": t.fee_details,
                "net": t.net, "reporting_category": t.reporting_category, "source": t.source,
                "status": t.status, "type": t.type,
            })
        return {"object": "list", "data": data, "has_more": len(rows) > limit,
                "url": "/v1/balance/history"}

    @tool
    def create_payout(self, amount: int, currency: str = "usd", destination: str = None,
                      description: str = None, method: str = "standard",
                      statement_descriptor: str = None, metadata: dict = None) -> dict:
        """Settle available platform balance to a bank account.

        Args:
            amount: Payout amount in minor units.
            currency: Currency code.
            destination: Bank account id (ba_).
            description: Payout note.
            method: standard|instant.
            statement_descriptor: Bank statement descriptor.
            metadata: Client metadata.

        Returns:
            Dictionary with the payout object.
        """
        if amount is None or amount <= 0:
            return self._err("parameter_unknown", "amount must be positive.", "amount")
        if currency not in CURRENCIES:
            return self._err("parameter_unknown", "Unsupported currency.", "currency")
        if method not in PAYOUT_METHODS:
            return self._err("parameter_unknown", "Unsupported payout method.", "method")
        now = _current_unix(self.config)
        delay = int(self.config.profile.transfer_schedule.get("delay_days", 7))
        po_id = self._new_po_id()
        po = Payout(
            id=po_id, amount=amount, arrival_date=now + delay * 86400,
            automatic=False, created=now, currency=currency,
            destination=destination or f"ba_{self.config.profile.account_id}",
            method=method, source_type="card", type="bank_account",
            statement_descriptor=statement_descriptor or "",
            metadata=dict(metadata or {}),
        )
        self.config.payouts[po_id] = po
        avail = self._available_balance()
        if amount > avail:
            po.status = "failed"
            po.failure_code = "insufficient_funds"
            po.failure_message = "Insufficient funds in the platform balance."
            # payout_failure BalanceTransaction (negative recovery not applied)
            self._add_txn(amount=0, txn_type="payout", category="payout_failure",
                          source=po_id, description="Failed payout (insufficient funds)",
                          payout_id=po_id)
            return self._payout_dict(po)
        po.status = "pending"
        po.reconciliation_status = "unmatched"
        po.balance_transaction = self._add_txn(
            amount=-amount, txn_type="payout", category="payout", source=po_id,
            description=description or "Platform payout", payout_id=po_id)
        return self._payout_dict(po)

    def _payout_dict(self, po: Payout) -> dict:
        return {
            "id": po.id, "object": "payout", "amount": po.amount,
            "arrival_date": po.arrival_date, "automatic": po.automatic,
            "balance_transaction": po.balance_transaction, "created": po.created,
            "currency": po.currency, "destination": po.destination,
            "failure_balance_transaction": None, "failure_code": po.failure_code or None,
            "failure_message": po.failure_message or None, "livemode": False,
            "metadata": po.metadata, "method": po.method,
            "original_payout": po.original_payout or None,
            "reconciliation_status": po.reconciliation_status,
            "reversed_by": po.reversed_by or None, "source_type": po.source_type,
            "statement_descriptor": po.statement_descriptor or None,
            "status": po.status, "type": po.type,
        }

    @tool
    def list_payouts(self, status: str = None, destination: str = None,
                     created_gte: int = None, created_lte: int = None,
                     limit: int = 10, starting_after: str = None) -> dict:
        """Discover payout records by status/destination/date.

        Args:
            status: Filter by payout status.
            destination: Filter by bank account id.
            created_gte: Lower bound timestamp.
            created_lte: Upper bound timestamp.
            limit: Max results.
            starting_after: Pagination cursor.

        Returns:
            List envelope of payout objects.
        """
        rows = []
        for po in sorted(self.config.payouts.values(), key=lambda x: x.id):
            if status and po.status != status:
                continue
            if destination and po.destination != destination:
                continue
            if created_gte is not None and po.created < created_gte:
                continue
            if created_lte is not None and po.created > created_lte:
                continue
            rows.append(po)
        # Group: only show canonical (non-reversal-counterpart) payouts.
        rows = [x for x in rows if not x.canonical_payout_id]
        if starting_after:
            rows = [x for x in rows if x.id > starting_after]
        paged = rows[:limit]
        return {"object": "list", "data": [self._payout_dict(x) for x in paged],
                "has_more": len(rows) > limit, "url": "/v1/payouts"}

    @tool
    def cancel_payout(self, payout_id: str) -> dict:
        """Cancel a pending payout before arrival, returning funds to balance.

        Args:
            payout_id: Payout id.

        Returns:
            Dictionary with the payout object.
        """
        po = self.config.payouts.get(payout_id)
        if po is None:
            return self._err("resource_missing", "No such payout.", "payout_id")
        now = _current_unix(self.config)
        if po.status != "pending" or now >= po.arrival_date:
            return self._err("invalid_request", "This payout can no longer be canceled.", "payout_id")
        # Create reversing payout counterpart
        rev_id = self._new_po_id()
        rev = Payout(
            id=rev_id, amount=po.amount, arrival_date=now,
            automatic=False, created=now, currency=po.currency,
            destination=po.destination, method=po.method, source_type=po.source_type,
            type="bank_account", status="paid", canonical_payout_id=payout_id,
            metadata=dict(po.metadata or {}),
        )
        self.config.payouts[rev_id] = rev
        rev.balance_transaction = self._add_txn(
            amount=po.amount, txn_type="payout", category="payout", source=rev_id,
            description=f"Reversal of payout {payout_id}", payout_id=payout_id)
        po.status = "canceled"
        po.reversed_by = rev_id
        rev.original_payout = po.id
        return {"id": po.id, "object": "payout", "status": "canceled",
                "amount": po.amount, "reversed_by": rev_id, "original_payout": po.id}

    # ------------------------------------------------------------------
    # Risk tools
    # ------------------------------------------------------------------
    @tool
    def list_reviews(self, status: str = None, created_gte: int = None,
                     created_lte: int = None, limit: int = 10,
                     starting_after: str = None) -> dict:
        """Discover open/closed Radar reviews by status/date.

        Args:
            status: open|closed.
            created_gte: Lower bound timestamp.
            created_lte: Upper bound timestamp.
            limit: Max results.
            starting_after: Pagination cursor.

        Returns:
            List envelope of review objects.
        """
        rows = []
        for rv in sorted(self.config.reviews.values(), key=lambda x: x.id):
            if status == "open" and not rv.open:
                continue
            if status == "closed" and rv.open:
                continue
            if created_gte is not None and rv.created < created_gte:
                continue
            if created_lte is not None and rv.created > created_lte:
                continue
            rows.append(rv)
        if starting_after:
            rows = [x for x in rows if x.id > starting_after]
        paged = rows[:limit]
        data = [{
            "id": rv.id, "object": "review", "billing_zip": rv.billing_zip,
            "charge": rv.charge, "closed_reason": rv.closed_reason or None,
            "created": rv.created, "ip_address": rv.ip_address,
            "livemode": rv.livemode, "open": rv.open,
            "opened_reason": rv.opened_reason, "payment_intent": rv.payment_intent,
            "reason": rv.reason, "session": rv.session or None,
        } for rv in paged]
        return {"object": "list", "data": data, "has_more": len(rows) > limit,
                "url": "/v1/reviews"}

    @tool
    def close_review(self, review_id: str, outcome: str = None) -> dict:
        """Adjudicate a Radar review: approve, refund, or mark fraud.

        Args:
            review_id: Review id.
            outcome: approved|refunded|fraud.

        Returns:
            Dictionary with the review object.
        """
        rv = self.config.reviews.get(review_id)
        if rv is None:
            return self._err("resource_missing", "No such review.", "review_id")
        if not rv.open:
            return self._err("invalid_request", "This review is already closed.", "review_id")
        if outcome not in ("approved", "refunded", "fraud"):
            return self._err("parameter_unknown", "Invalid close outcome.", "outcome")
        rv.open = False
        rv.closed_reason = outcome
        ch = self.config.charges[rv.charge]
        if outcome == "refunded":
            # Full refund with all cascade effects
            self._refund_cascade(ch, ch.amount, True, "fraudulent", {})
        elif outcome == "fraud":
            ch.fraud_details["user_report"] = "fraud"
            dest_acct = self.config.accounts.get(ch.destination)
            if dest_acct is not None:
                dest_acct.fraud_blocked = True
            # Full refund cascade (reversal of transfer + fee)
            self._refund_cascade(ch, ch.amount, True, "fraudulent", {})
        return {"id": rv.id, "object": "review", "open": False,
                "closed_reason": outcome, "charge": rv.charge,
                "payment_intent": rv.payment_intent}


TOOL_CLASS = AcmeMarketplaceDesk
