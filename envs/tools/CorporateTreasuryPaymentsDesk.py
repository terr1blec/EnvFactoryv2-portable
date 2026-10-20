import zlib
from pydantic import BaseModel, Field, ConfigDict
from typing import Dict, List, Optional
from datetime import datetime, date, timedelta
import random
import re

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

ROLES = {"analyst": 1, "treasurer": 2, "controller": 3, "legal": 4}
FEES = {"ach": 150, "wire": 500, "check": 200}

RETURN_REASONS = [
    {"code": "R01", "description": "Insufficient funds", "window_days": 2},
    {"code": "R02", "description": "Account closed", "window_days": 2},
    {"code": "R03", "description": "No account / unable to locate account", "window_days": 2},
    {"code": "R04", "description": "Invalid account number structure", "window_days": 2},
    {"code": "R05", "description": "Unauthorized debit to consumer account", "window_days": 60},
    {"code": "R06", "description": "Return per ODFI request", "window_days": 2},
    {"code": "R07", "description": "Authorization revoked by customer", "window_days": 60},
    {"code": "R08", "description": "Payment stopped", "window_days": 2},
    {"code": "R09", "description": "Uncollected funds", "window_days": 2},
    {"code": "R10", "description": "Customer advises not authorized", "window_days": 60},
    {"code": "R11", "description": "Check truncation entry returned", "window_days": 60},
    {"code": "R13", "description": "Invalid ACH routing number", "window_days": 2},
    {"code": "R14", "description": "Representative payee deceased or unable", "window_days": 2},
    {"code": "R16", "description": "Account frozen", "window_days": 2},
    {"code": "R17", "description": "File record edit criteria", "window_days": 2},
    {"code": "R20", "description": "Non-transaction account", "window_days": 2},
]

PAYMENT_TYPES = ["ach", "wire", "check"]
DIRECTIONS = ["credit", "debit"]
ACCOUNT_TYPES = ["checking", "savings"]
COUNTERPARTY_TYPES = ["business", "individual"]
REVERSAL_REASONS = ["duplicate", "incorrect_amount", "unauthorized", "stop_payment", "other"]
VERIFICATION_STATUSES = ["pending", "awaiting_amounts", "verified", "failed", "single_attempt", "double_attempt", "duplicate"]
ORDER_STATUSES = ["needs_approval", "approved", "submitted", "processing", "settled", "needs_review", "failed", "returned", "reversed"]
ERROR_CODES = ["invalid_param", "not_found", "invalid_state", "duplicate_account", "unverified_account", "over_approval_limit", "expired_verification", "verification_failed", "insufficient_funds", "routing_error", "too_early", "invalid_approver", "money_missing"]
CURRENCIES = ["USD", "EUR", "GBP", "CAD"]
CREDIT_TYPES = ["ccd", "ppd", "web", "tel", "arc", "boc", "pop"]
DEADLINE_CATEGORIES = ["micro_deposit_expiry", "ach_return_window", "positive_pay_dispute", "approval_pending", "payment_process", "stale_order", "payment_failed_action"]


def _add_days_iso(iso: str, days: int) -> str:
    dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return (dt + timedelta(days=days)).isoformat()


def _fmt(dt: datetime) -> str:
    return dt.astimezone().strftime("%Y-%m-%dT%H:%M:%SZ") if dt.tzinfo else dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _add_business_days(d0: date, n: int) -> date:
    d = d0
    added = 0
    while added < n:
        d += timedelta(days=1)
        if d.weekday() < 5:
            added += 1
    return d


class DeskProfile(BaseModel):
    """Single desk identity and configuration."""
    desk_id: str = Field(default="d1e2f3a4-5b6c-4d7e-8f9a-0b1c2d3e4f5a", description="UUID primary key for the desk")
    treasury_org_name: str = Field(default="Atlas Foods, Inc. Treasury", description="Display name of the treasury organization")
    default_currency: str = Field(default="USD", description="Native currency of new orders and accounts")
    default_payment_type: str = Field(default="ach", description="Default rail for new orders")
    first_approval_limit_usd: int = Field(default=250000, ge=0, description="Single-approver ceiling in USD")
    second_approval_limit_usd: int = Field(default=1000000, ge=0, description="Two-approver ceiling in USD")
    micro_deposit_verification_days: int = Field(default=30, ge=1, description="Window in days to complete micro-deposit verification")
    ach_return_horizon_days: int = Field(default=60, ge=1, description="Max look-back in days for flagging an inbound ACH return")
    positive_pay_dispute_days: int = Field(default=2, ge=1, description="Business days allowed to dispute an expected payment")
    policy_windows: Dict[str, int] = Field(default={"approval_days": 5, "hold_days": 30, "failure_action_days": 14}, description="Named policy windows")


class Counterparty(BaseModel):
    """The party the treasury transacts with."""
    id: str = Field(..., description="UUID primary key")
    object: str = Field(default="counterparty", description="Constant 'counterparty'")
    live_mode: bool = Field(default=False, description="False in this environment")
    name: str = Field(..., description="Display name of the counterparty")
    type: str = Field(default="business", description="business or individual")
    email: str = Field(default="", description="Contact email")
    legal_entity_type: str = Field(default="", description="e.g. 'LLC'")
    metadata: Dict[str, str] = Field(default={}, description="Arbitrary key-value store")
    created_at: str = Field(default="", description="ISO-8601 creation timestamp")
    updated_at: str = Field(default="", description="ISO-8601 last update timestamp")


class BankVerification(BaseModel):
    """Micro-deposit verification block for a bank account."""
    micro_deposit_amounts: List[int] = Field(default=[], description="Two deposited amounts in cents")
    verification_started_at: Optional[str] = Field(default=None, description="When verification started")
    verification_expires_at: Optional[str] = Field(default=None, description="When verification expires")
    verification_status: str = Field(default="pending", description="pending|awaiting_amounts|verified|failed")
    failure_count: int = Field(default=0, ge=0, description="Number of failed completion attempts")
    permanently_failed: bool = Field(default=False, description="Whether the verification is permanently failed")


class BankAccount(BaseModel):
    """External counterparty-side bank account."""
    id: str = Field(..., description="UUID primary key")
    object: str = Field(default="external_account", description="Constant 'external_account'")
    counterparty_id: str = Field(..., description="FK to Counterparty")
    name: str = Field(default="", description="Account label")
    bank_name: str = Field(default="", description="Bank display name")
    account_type: str = Field(default="checking", description="checking or savings")
    account_number: str = Field(default="", description="Only last 4 digits persisted and returned")
    routing_number: str = Field(default="", description="9-digit ABA routing number")
    status: str = Field(default="pending", description="pending|verified|failed")
    verification: BankVerification = Field(default_factory=BankVerification, description="Verification block")
    metadata: Dict[str, str] = Field(default={}, description="Arbitrary key-value store")
    created_at: str = Field(default="", description="ISO-8601 creation timestamp")
    updated_at: str = Field(default="", description="ISO-8601 last update timestamp")


class InternalAccount(BaseModel):
    """The company's own account; treasury-position ledger holder."""
    id: str = Field(..., description="UUID primary key")
    object: str = Field(default="internal_account", description="Constant 'internal_account'")
    name: str = Field(default="", description="Account display name")
    currency: str = Field(default="USD", description="Account currency")
    current_balance: int = Field(default=0, ge=0, description="Running position in minor units")
    available_balance: int = Field(default=0, ge=0, description="current_balance net of still-processing outbound orders")
    account_number: str = Field(default="", description="Internal account number")
    routing_number: str = Field(default="", description="Internal routing number")
    ledger_base_balance: int = Field(default=0, ge=0, description="Base balance before tracked settled movements")
    created_at: str = Field(default="", description="ISO-8601 creation timestamp")
    updated_at: str = Field(default="", description="ISO-8601 last update timestamp")


class Approvals(BaseModel):
    """Approval block of a payment order."""
    first_approved_by: Optional[str] = Field(default=None, description="First approver identity")
    first_approved_role: Optional[str] = Field(default=None, description="Role of first approver")
    second_approved_by: Optional[str] = Field(default=None, description="Second approver identity")
    second_approved_role: Optional[str] = Field(default=None, description="Role of second approver")
    legal_approved_by: Optional[str] = Field(default=None, description="Legal sign-off identity")
    legal_approved_role: Optional[str] = Field(default=None, description="Role of legal approver")
    approved_at: Optional[str] = Field(default=None, description="When the order reached approved")


class PaymentOrder(BaseModel):
    """The instruction to move money; the desk's central state machine."""
    id: str = Field(..., description="UUID primary key")
    object: str = Field(default="payment_order", description="Constant 'payment_order'")
    live_mode: bool = Field(default=False, description="False in this environment")
    status: str = Field(default="needs_approval", description="Payment order status")
    type: str = Field(default="ach", description="ach|wire|check")
    direction: str = Field(default="credit", description="credit or debit")
    source_account: str = Field(..., description="FK to InternalAccount")
    receiving_account: str = Field(..., description="FK to BankAccount")
    counterparty_id: str = Field(..., description="FK to Counterparty")
    amount: int = Field(..., ge=1, description="Integer minor units")
    currency: str = Field(default="USD", description="Default USD")
    effective_date: str = Field(default="", description="Date funds should move")
    process_on: str = Field(default="", description="Earliest date the order may be submitted")
    credit_type: Optional[str] = Field(default=None, description="ACH SEC code")
    approvals: Approvals = Field(default_factory=Approvals, description="Approval block")
    attempt_count: int = Field(default=0, ge=0, description="Number of submissions")
    return_reason: Optional[str] = Field(default=None, description="NACHA code set when returned")
    return_ids: List[str] = Field(default=[], description="Linked ACHReturn UUIDs")
    reversal_ids: List[str] = Field(default=[], description="Linked Reversal UUIDs")
    metadata: Dict[str, str] = Field(default={}, description="Arbitrary key-value store")
    created_by: str = Field(default="system", description="Identity that created the order")
    created_at: str = Field(default="", description="ISO-8601 creation timestamp")
    updated_at: str = Field(default="", description="ISO-8601 last update timestamp")


class PaymentOrderAttempt(BaseModel):
    """One submission of an order to the bank."""
    id: str = Field(..., description="UUID primary key")
    payment_order_id: str = Field(..., description="FK to PaymentOrder")
    attempt_number: int = Field(default=0, ge=0, description="Sequential submission number")
    status: str = Field(default="submitted", description="submitted|processing|settled|failed")
    submitted_at: str = Field(default="", description="ISO-8601 submission timestamp")
    error: Optional[str] = Field(default=None, description="Error code on failure")
    fee: int = Field(default=0, ge=0, description="Bank fee in minor units for the attempt")


class ACHReturn(BaseModel):
    """An inbound return event on a settled or submitted credit."""
    id: str = Field(..., description="UUID primary key")
    payment_order_id: str = Field(..., description="FK to PaymentOrder (the payable)")
    returnable_payment_type: str = Field(default="payment_order", description="Constant 'payment_order'")
    return_reason: str = Field(..., description="NACHA code, e.g. R01")
    return_reason_notes: str = Field(default="", description="Human-readable description")
    transaction_reference: str = Field(default="", description="Bank trace/reference")
    amount: int = Field(..., ge=0, description="Integer minor units")
    currency: str = Field(default="USD", description="Currency code")
    status: str = Field(default="pending", description="pending|processing|settled|failed")
    received_at: str = Field(default="", description="ISO-8601 when the return arrived")
    created_at: str = Field(default="", description="ISO-8601 creation timestamp")
    updated_at: str = Field(default="", description="ISO-8601 last update timestamp")


class Reversal(BaseModel):
    """Reversal of a settled or returned payment."""
    id: str = Field(..., description="UUID primary key")
    payment_order_id: str = Field(..., description="FK to PaymentOrder being reversed")
    reversal_reason: str = Field(..., description="duplicate|incorrect_amount|unauthorized|stop_payment|other")
    amount: int = Field(..., ge=0, description="Minor units")
    currency: str = Field(default="USD", description="Currency code")
    status: str = Field(default="pending", description="pending|processing|settled|failed")
    created_at: str = Field(default="", description="ISO-8601 creation timestamp")
    updated_at: str = Field(default="", description="ISO-8601 last update timestamp")


class ExpectedPayment(BaseModel):
    """A positive-pay expectation for a counterparty-initiated ACH debit."""
    id: str = Field(..., description="UUID primary key")
    object: str = Field(default="expected_payment", description="Constant 'expected_payment'")
    payment_order_id: Optional[str] = Field(default=None, description="FK to PaymentOrder; set when the desk posted the debit")
    direction: str = Field(default="debit", description="Always 'debit'")
    type: str = Field(default="ach", description="Always 'ach'")
    currency: str = Field(default="USD", description="Currency code")
    amount: Optional[int] = Field(default=None, ge=0, description="Exact expected debit in minor units")
    amount_lower_bound: int = Field(default=0, ge=0, description="Lower tolerance in minor units")
    amount_upper_bound: int = Field(default=0, ge=0, description="Upper tolerance in minor units")
    counterparty_id: str = Field(..., description="FK to Counterparty")
    internal_account_id: str = Field(..., description="FK to InternalAccount")
    verification_status: str = Field(default="single_attempt", description="single_attempt|double_attempt|duplicate")
    status: str = Field(default="unverified", description="unverified|pending|verified|exception")
    posted_at: Optional[str] = Field(default=None, description="When the matching debit hit the account")
    debit_amount: Optional[int] = Field(default=None, ge=0, description="Actual debited minor units when verified")
    created_at: str = Field(default="", description="ISO-8601 creation timestamp")
    updated_at: str = Field(default="", description="ISO-8601 last update timestamp")


# ---------------------------------------------------------------------------
# Default fixture seeds
# ---------------------------------------------------------------------------

def _now_str() -> str:
    return "2025-06-14T09:00:00Z"


def _seed_counterparties() -> Dict[str, Counterparty]:
    now = _now_str()
    return {
        "1a1bc6d2-3e4f-4a5b-9c6d-7e8f90123456": Counterparty(
            id="1a1bc6d2-3e4f-4a5b-9c6d-7e8f90123456", name="Acme Produce LLC",
            type="business", email="ap@acme.com", legal_entity_type="LLC",
            metadata={}, created_at="2025-05-01T10:00:00Z", updated_at="2025-05-01T10:00:00Z"),
        "3c8e1f2a-5b6d-4e8f-9a0b-1c2d3e4f5a6b": Counterparty(
            id="3c8e1f2a-5b6d-4e8f-9a0b-1c2d3e4f5a6b", name="Northwind Distributors Inc",
            type="business", email="ap@northwind.com", legal_entity_type="Corp",
            metadata={}, created_at="2025-05-10T10:00:00Z", updated_at="2025-05-10T10:00:00Z"),
    }


def _seed_bank_accounts() -> Dict[str, BankAccount]:
    now = _now_str()
    return {
        "a5c2f9e1-2b4c-4d5e-8f6a-3b7c9d0e1f2a": BankAccount(
            id="a5c2f9e1-2b4c-4d5e-8f6a-3b7c9d0e1f2a", counterparty_id="1a1bc6d2-3e4f-4a5b-9c6d-7e8f90123456",
            name="Acme Ops Checking", bank_name="Chase", account_type="checking",
            account_number="4321", routing_number="021000021", status="verified",
            verification=BankVerification(micro_deposit_amounts=[12, 47], verification_started_at=now,
                verification_expires_at="2025-07-14T09:00:00Z", verification_status="verified"),
            metadata={}, created_at=now, updated_at="2025-06-15T09:00:00Z"),
        "8b3d4e5f-6a1b-4c2d-9e3f-4a5b6c7d8e9f": BankAccount(
            id="8b3d4e5f-6a1b-4c2d-9e3f-4a5b6c7d8e9f", counterparty_id="1a1bc6d2-3e4f-4a5b-9c6d-7e8f90123456",
            name="Acme Payables Checking", bank_name="Chase", account_type="checking",
            account_number="8890", routing_number="021000021", status="pending",
            verification=BankVerification(micro_deposit_amounts=[83, 21], verification_started_at=now,
                verification_expires_at="2025-07-14T09:00:00Z", verification_status="awaiting_amounts"),
            metadata={}, created_at=now, updated_at=now),
    }


def _seed_internal_accounts() -> Dict[str, InternalAccount]:
    return {
        "4e0f8cde-9a11-4b2d-8c3e-1d4f5a6b7c8d": InternalAccount(
            id="4e0f8cde-9a11-4b2d-8c3e-1d4f5a6b7c8d", name="Ops Operating", currency="USD",
            current_balance=12500000, available_balance=12500000,
            account_number="9001234567", routing_number="021000021",
            ledger_base_balance=12800250,
            created_at="2025-01-01T00:00:00Z", updated_at=_now_str()),
    }


def _seed_orders() -> Dict[str, PaymentOrder]:
    now = _now_str()
    return {
        "b8de4b0a-1b0f-4f8b-9f9f-3f0a7c6d2e11": PaymentOrder(
            id="b8de4b0a-1b0f-4f8b-9f9f-3f0a7c6d2e11", status="settled", type="ach", direction="credit",
            source_account="4e0f8cde-9a11-4b2d-8c3e-1d4f5a6b7c8d",
            receiving_account="a5c2f9e1-2b4c-4d5e-8f6a-3b7c9d0e1f2a",
            counterparty_id="1a1bc6d2-3e4f-4a5b-9c6d-7e8f90123456", amount=250000,
            effective_date="2025-06-12", process_on="2025-06-12", credit_type="ccd",
            approvals=Approvals(first_approved_by="user_9981", first_approved_role="treasurer", approved_at="2025-06-11T16:02:11Z"),
            attempt_count=1, metadata={"ref": "PO-2025-0118"}, created_by="user_1001",
            created_at="2025-06-10T14:22:10Z", updated_at="2025-06-12T18:40:33Z"),
        "7a2d3c4e-5f6a-4b7c-8d9e-0f1a2b3c4d5e": PaymentOrder(
            id="7a2d3c4e-5f6a-4b7c-8d9e-0f1a2b3c4d5e", status="returned", type="ach", direction="credit",
            source_account="4e0f8cde-9a11-4b2d-8c3e-1d4f5a6b7c8d",
            receiving_account="a5c2f9e1-2b4c-4d5e-8f6a-3b7c9d0e1f2a",
            counterparty_id="1a1bc6d2-3e4f-4a5b-9c6d-7e8f90123456", amount=50000,
            effective_date="2025-06-11", process_on="2025-06-11", credit_type="ccd",
            approvals=Approvals(first_approved_by="user_9981", first_approved_role="treasurer", approved_at="2025-06-10T15:02:11Z"),
            attempt_count=1, return_reason="R03", return_ids=["2f7e9c1a-5b6d-4e8f-9a0b-1c2d3e4f5a6b"],
            metadata={"ref": "PO-2025-0110"}, created_by="user_1001",
            created_at="2025-06-09T10:00:00Z", updated_at=now),
        "6b1e2f3a-4b5c-4d6e-8f7a-9a0b1c2d3e4f": PaymentOrder(
            id="6b1e2f3a-4b5c-4d6e-8f7a-9a0b1c2d3e4f", status="needs_approval", type="ach", direction="credit",
            source_account="4e0f8cde-9a11-4b2d-8c3e-1d4f5a6b7c8d",
            receiving_account="a5c2f9e1-2b4c-4d5e-8f6a-3b7c9d0e1f2a",
            counterparty_id="1a1bc6d2-3e4f-4a5b-9c6d-7e8f90123456", amount=250000,
            effective_date="2025-06-14", process_on="2025-06-14", credit_type="ccd",
            metadata={"ref": "PO-2025-0130"}, created_by="system",
            created_at=now, updated_at=now),
        "c9e0f5a6-1b2c-4d3e-8f4a-5b6c7d8e9f0a": PaymentOrder(
            id="c9e0f5a6-1b2c-4d3e-8f4a-5b6c7d8e9f0a", status="needs_approval", type="ach", direction="credit",
            source_account="4e0f8cde-9a11-4b2d-8c3e-1d4f5a6b7c8d",
            receiving_account="a5c2f9e1-2b4c-4d5e-8f6a-3b7c9d0e1f2a",
            counterparty_id="1a1bc6d2-3e4f-4a5b-9c6d-7e8f90123456", amount=1500000,
            effective_date="2025-06-16", process_on="2025-06-16", credit_type="ccd",
            metadata={"ref": "PO-2025-0201"}, created_by="system",
            created_at="2025-06-12T09:00:00Z", updated_at="2025-06-12T09:00:00Z"),
    }


def _seed_attempts() -> Dict[str, PaymentOrderAttempt]:
    return {
        "5a6b7c8d-9e0f-4a1b-8c2d-3e4f5a6b7c8d": PaymentOrderAttempt(
            id="5a6b7c8d-9e0f-4a1b-8c2d-3e4f5a6b7c8d", payment_order_id="b8de4b0a-1b0f-4f8b-9f9f-3f0a7c6d2e11",
            attempt_number=1, status="settled", submitted_at="2025-06-12T09:00:00Z", error=None, fee=150),
        "9d8e7f6a-1b2c-4d3e-8f4a-5b6c7d8e9f0a": PaymentOrderAttempt(
            id="9d8e7f6a-1b2c-4d3e-8f4a-5b6c7d8e9f0a", payment_order_id="7a2d3c4e-5f6a-4b7c-8d9e-0f1a2b3c4d5e",
            attempt_number=1, status="settled", submitted_at="2025-06-11T09:00:00Z", error=None, fee=100),
    }


def _seed_returns() -> Dict[str, ACHReturn]:
    now = _now_str()
    return {
        "2f7e9c1a-5b6d-4e8f-9a0b-1c2d3e4f5a6b": ACHReturn(
            id="2f7e9c1a-5b6d-4e8f-9a0b-1c2d3e4f5a6b", payment_order_id="7a2d3c4e-5f6a-4b7c-8d9e-0f1a2b3c4d5e",
            return_reason="R03", return_reason_notes="No account / unable to locate account",
            transaction_reference="ACH-20250614-88213", amount=50000, currency="USD",
            status="pending", received_at=now, created_at=now, updated_at=now),
    }


def _seed_reversals() -> Dict[str, Reversal]:
    return {}


def _seed_expected_payments() -> Dict[str, ExpectedPayment]:
    now = _now_str()
    return {
        "0a3f6d9b-4c5e-4f6a-9b8c-0d1e2f3a4b5c": ExpectedPayment(
            id="0a3f6d9b-4c5e-4f6a-9b8c-0d1e2f3a4b5c", counterparty_id="3c8e1f2a-5b6d-4e8f-9a0b-1c2d3e4f5a6b",
            internal_account_id="4e0f8cde-9a11-4b2d-8c3e-1d4f5a6b7c8d", type="ach", currency="USD",
            amount=None, amount_lower_bound=90000, amount_upper_bound=110000,
            verification_status="single_attempt", status="unverified",
            created_at="2025-06-13T08:12:00Z", updated_at="2025-06-13T08:12:00Z"),
    }


class CorporateTreasuryState(BaseModel):
    """Top-level scenario model holding the full treasury desk state."""
    model_config = ConfigDict(extra="forbid")
    current_time: str = Field(default=_now_str(), description="Current time as an ISO-8601 string")
    desk_profile: DeskProfile = Field(default_factory=DeskProfile, description="Desk identity and configuration")
    counterparties: Dict[str, Counterparty] = Field(default_factory=_seed_counterparties, description="Counterparties keyed by id")
    bank_accounts: Dict[str, BankAccount] = Field(default_factory=_seed_bank_accounts, description="Bank accounts keyed by id")
    internal_accounts: Dict[str, InternalAccount] = Field(default_factory=_seed_internal_accounts, description="Internal accounts keyed by id")
    payment_orders: Dict[str, PaymentOrder] = Field(default_factory=_seed_orders, description="Payment orders keyed by id")
    payment_order_attempts: Dict[str, PaymentOrderAttempt] = Field(default_factory=_seed_attempts, description="Attempts keyed by id")
    ach_returns: Dict[str, ACHReturn] = Field(default_factory=_seed_returns, description="ACH returns keyed by id")
    reversals: Dict[str, Reversal] = Field(default_factory=_seed_reversals, description="Reversals keyed by id")
    expected_payments: Dict[str, ExpectedPayment] = Field(default_factory=_seed_expected_payments, description="Expected payments keyed by id")
    counterparty_seq: int = Field(default=1, ge=0, description="Next generated counterparty sequence")
    bank_account_seq: int = Field(default=1, ge=0, description="Next generated bank account sequence")
    internal_account_seq: int = Field(default=1, ge=0, description="Next generated internal account sequence")
    payment_order_seq: int = Field(default=1, ge=0, description="Next generated payment order sequence")
    payment_order_attempt_seq: int = Field(default=1, ge=0, description="Next generated attempt sequence")
    ach_return_seq: int = Field(default=1, ge=0, description="Next generated return sequence")
    reversal_seq: int = Field(default=1, ge=0, description="Next generated reversal sequence")
    expected_payment_seq: int = Field(default=1, ge=0, description="Next generated expected payment sequence")


DATABASE_SCHEMA = [
    DeskProfile, Counterparty, BankVerification, BankAccount, InternalAccount, Approvals,
    PaymentOrder, PaymentOrderAttempt, ACHReturn, Reversal, ExpectedPayment, CorporateTreasuryState,
]

ID_PREFIX = {
    "counterparty": "10000000-0000-4000-8000-",
    "bank_account": "20000000-0000-4000-8000-",
    "internal_account": "30000000-0000-4000-8000-",
    "payment_order": "40000000-0000-4000-8000-",
    "payment_order_attempt": "50000000-0000-4000-8000-",
    "return": "60000000-0000-4000-8000-",
    "reversal": "70000000-0000-4000-8000-",
    "expected_payment": "80000000-0000-4000-8000-",
}

AUTHORING_POLICY = {
    "seed": [
        "/desk_profile", "/counterparties", "/bank_accounts", "/internal_accounts",
        "/payment_orders", "/payment_order_attempts", "/ach_returns", "/reversals", "/expected_payments",
    ],
    "advance": [
        "/counterparties/*/metadata", "/bank_accounts/*/metadata", "/payment_orders/*/metadata",
        "/expected_payments/*/metadata", "/reversals/*/metadata", "/ach_returns/*/metadata",
    ],
    "protected": [
        "/internal_accounts/*/current_balance", "/internal_accounts/*/available_balance",
    ],
    "collections": {
        "/counterparties": {"key": "id", "counter": "/counterparty_seq", "counter_prefix": ID_PREFIX["counterparty"], "counter_base": 16, "counter_offset": 1, "counter_pattern": r"([0-9a-f]{12})$"},
        "/bank_accounts": {"key": "id", "counter": "/bank_account_seq", "counter_prefix": ID_PREFIX["bank_account"], "counter_base": 16, "counter_offset": 1, "counter_pattern": r"([0-9a-f]{12})$"},
        "/internal_accounts": {"key": "id", "counter": "/internal_account_seq", "counter_prefix": ID_PREFIX["internal_account"], "counter_base": 16, "counter_offset": 1, "counter_pattern": r"([0-9a-f]{12})$"},
        "/payment_orders": {"key": "id", "counter": "/payment_order_seq", "counter_prefix": ID_PREFIX["payment_order"], "counter_base": 16, "counter_offset": 1, "counter_pattern": r"([0-9a-f]{12})$"},
        "/payment_order_attempts": {"key": "id", "counter": "/payment_order_attempt_seq", "counter_prefix": ID_PREFIX["payment_order_attempt"], "counter_base": 16, "counter_offset": 1, "counter_pattern": r"([0-9a-f]{12})$"},
        "/ach_returns": {"key": "id", "counter": "/ach_return_seq", "counter_prefix": ID_PREFIX["return"], "counter_base": 16, "counter_offset": 1, "counter_pattern": r"([0-9a-f]{12})$"},
        "/reversals": {"key": "id", "counter": "/reversal_seq", "counter_prefix": ID_PREFIX["reversal"], "counter_base": 16, "counter_offset": 1, "counter_pattern": r"([0-9a-f]{12})$"},
        "/expected_payments": {"key": "id", "counter": "/expected_payment_seq", "counter_prefix": ID_PREFIX["expected_payment"], "counter_base": 16, "counter_offset": 1, "counter_pattern": r"([0-9a-f]{12})$"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants on authoring (seed/advance) edits.

    Args:
        before: prior state dict.
        after: proposed state dict.
        mode: "seed" or "advance".

    Raises:
        ValueError: when a domain invariant is violated.
    """
    def accts(d):
        return d.get("bank_accounts", {})
    def cps(d):
        return d.get("counterparties", {})
    def iana(d):
        return d.get("internal_accounts", {})
    def orders(d):
        return d.get("payment_orders", {})
    def attempts(d):
        return d.get("payment_order_attempts", {})
    def rets(d):
        return d.get("ach_returns", {})
    def revs(d):
        return d.get("reversals", {})
    def eps(d):
        return d.get("expected_payments", {})

    cp_ids = set(cps(after).keys())
    ia_ids = set(iana(after).keys())
    order_ids = set(orders(after).keys())
    ba_ids = set(accts(after).keys())

    for ba_id, ba in accts(after).items():
        if ba.get("counterparty_id") not in cp_ids:
            raise ValueError(f"BankAccount {ba_id}: counterparty_id {ba.get('counterparty_id')} does not exist")
    for o_id, o in orders(after).items():
        if o.get("source_account") not in ia_ids:
            raise ValueError(f"PaymentOrder {o_id}: source_account {o.get('source_account')} does not exist")
        if o.get("receiving_account") not in ba_ids:
            raise ValueError(f"PaymentOrder {o_id}: receiving_account {o.get('receiving_account')} does not exist")
        if o.get("counterparty_id") not in cp_ids:
            raise ValueError(f"PaymentOrder {o_id}: counterparty_id {o.get('counterparty_id')} does not exist")
        for rid in o.get("return_ids", []):
            if rid not in rets(after):
                raise ValueError(f"PaymentOrder {o_id}: return_id {rid} does not exist")
        for rvid in o.get("reversal_ids", []):
            if rvid not in revs(after):
                raise ValueError(f"PaymentOrder {o_id}: reversal_id {rvid} does not exist")
    for a_id, a in attempts(after).items():
        if a.get("payment_order_id") not in order_ids:
            raise ValueError(f"PaymentOrderAttempt {a_id}: payment_order_id {a.get('payment_order_id')} does not exist")
    for r_id, r in rets(after).items():
        if r.get("payment_order_id") not in order_ids:
            raise ValueError(f"ACHReturn {r_id}: payment_order_id {r.get('payment_order_id')} does not exist")
    for rv_id, rv in revs(after).items():
        if rv.get("payment_order_id") not in order_ids:
            raise ValueError(f"Reversal {rv_id}: payment_order_id {rv.get('payment_order_id')} does not exist")
    for ep_id, ep in eps(after).items():
        if ep.get("internal_account_id") not in ia_ids:
            raise ValueError(f"ExpectedPayment {ep_id}: internal_account_id {ep.get('internal_account_id')} does not exist")
        if ep.get("counterparty_id") not in cp_ids:
            raise ValueError(f"ExpectedPayment {ep_id}: counterparty_id {ep.get('counterparty_id')} does not exist")

    if mode == "advance":
        for o_id, b_o in orders(before).items():
            if b_o.get("status") in ("settled", "returned", "reversed"):
                a_o = orders(after).get(o_id)
                if a_o is not None and a_o.get("status") != b_o.get("status"):
                    raise ValueError(f"PaymentOrder {o_id}: committed status {b_o['status']} cannot be changed")


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class CorporateTreasuryPaymentsDesk:
    """The money-movement and reconciliation desk of a corporate treasury department."""

    def __init__(self, config: dict):
        self.config = CorporateTreasuryState(**config)

    # ----- helpers -----

    def _err(self, code: str, message: str, param: Optional[str] = None) -> dict:
        return {"errors": [{"code": code, "message": message, "param": param, "metadata": {}}]}

    def _now(self) -> str:
        return self.config.current_time

    def _as_of(self, date_str: Optional[str]) -> date:
        src = date_str if date_str else self._now()[:10]
        try:
            return date.fromisoformat(src)
        except ValueError:
            return date.fromisoformat(self._now()[:10])

    def _next_id(self, kind: str) -> str:
        field = kind + "_seq"
        seq = getattr(self.config, field)
        nid = f"{ID_PREFIX[kind]}{seq:012x}"
        setattr(self.config, field, seq + 1)
        return nid

    def _page(self, data: List[dict], limit: int, cursor: Optional[str]) -> dict:
        try:
            limit = int(limit)
        except (TypeError, ValueError):
            limit = 20
        limit = max(1, min(limit, 100))
        start = 0
        if cursor:
            try:
                start = int(cursor)
            except (TypeError, ValueError):
                start = 0
        page = data[start:start + limit]
        has_more = start + limit < len(data)
        return {"data": page, "has_more": has_more, "object": "list"}

    @staticmethod
    def _sort_key(created_at: str, id_: str) -> tuple:
        return (created_at or "", id_ or "")

    def _order_payload(self, o) -> dict:
        return o.model_dump()

    def _order_detail(self, o) -> dict:
        d = o.model_dump()
        atts = [a.model_dump() for a in self.config.payment_order_attempts.values()
                if a.payment_order_id == o.id]
        atts.sort(key=lambda a: (a["attempt_number"], a["id"]))
        rets = [r.model_dump() for r in self.config.ach_returns.values() if r.payment_order_id == o.id]
        rets.sort(key=lambda r: (r["received_at"] or "", r["id"]))
        revs = [r.model_dump() for r in self.config.reversals.values() if r.payment_order_id == o.id]
        revs.sort(key=lambda r: (r["created_at"] or "", r["id"]))
        d["attempts"] = atts
        d["returns"] = rets
        d["reversals"] = revs
        return d

    def _fee(self, payment_type: str) -> int:
        return FEES.get(payment_type, 150)

    def _ba_payload(self, ba) -> dict:
        """Serialize a BankAccount, including the micro-deposit amounts the counterparty reports."""
        d = ba.model_dump()
        v = dict(d.get("verification") or {})
        d["verification"] = v
        return d

    def _micro_deposits(self, seq: int) -> List[int]:
        rng = random.Random(1000 + seq)
        a = rng.randint(1, 99)
        b = rng.randint(1, 99)
        while b == a:
            b = rng.randint(1, 99)
        return [a, b]

    def _settlement_time(self, order_id: str) -> Optional[str]:
        for a in self.config.payment_order_attempts.values():
            if a.payment_order_id == order_id and a.status == "settled":
                return a.submitted_at
        return None

    def _is_stale_return(self, ret) -> bool:
        horizon = self.config.desk_profile.ach_return_horizon_days
        settle = self._settlement_time(ret.payment_order_id)
        if not settle:
            return False
        try:
            recv = datetime.fromisoformat(ret.received_at.replace("Z", "+00:00"))
            st = datetime.fromisoformat(settle.replace("Z", "+00:00"))
        except ValueError:
            return False
        return recv > st + timedelta(days=horizon)

    # ----- read tools -----

    @tool
    def get_desk_profile(self) -> dict:
        """Return the desk identity and configuration.

        Returns:
            The DeskProfile with today derived from the current clock.
        """
        d = self.config.desk_profile.model_dump()
        d["today"] = self._now()[:10]
        return d

    @tool
    def get_reference_data(self, table: str) -> dict:
        """Return a shipped code table for valid parameter values.

        Args:
            table: one of return_reasons, payment_types, directions, account_types,
                counterparty_types, reversal_reasons, verification_statuses,
                order_statuses, error_codes, currencies, credit_types, deadline_categories.

        Returns:
            The table payload.
        """
        tables = {
            "return_reasons": RETURN_REASONS,
            "payment_types": [{"code": c, "description": c} for c in PAYMENT_TYPES],
            "directions": [{"code": c, "description": c} for c in DIRECTIONS],
            "account_types": [{"code": c, "description": c} for c in ACCOUNT_TYPES],
            "counterparty_types": [{"code": c, "description": c} for c in COUNTERPARTY_TYPES],
            "reversal_reasons": [{"code": c, "description": c} for c in REVERSAL_REASONS],
            "verification_statuses": [{"code": c, "description": c} for c in VERIFICATION_STATUSES],
            "order_statuses": [{"code": c, "description": c} for c in ORDER_STATUSES],
            "error_codes": [{"code": c, "description": c} for c in ERROR_CODES],
            "currencies": [{"code": c, "description": c} for c in CURRENCIES],
            "credit_types": [{"code": c, "description": c} for c in CREDIT_TYPES],
            "deadline_categories": [{"code": c, "description": c} for c in DEADLINE_CATEGORIES],
        }
        if table not in tables:
            return self._err("invalid_param", f"Unknown table '{table}'.", "table")
        return {"table": table, "items": tables[table]}

    @tool
    def list_counterparties(self, name: Optional[str] = None, type: Optional[str] = None,
                            limit: int = 20, cursor: Optional[str] = None) -> dict:
        """List counterparties filtered by name and type.

        Args:
            name: substring filter on counterparty name.
            type: business or individual.
            limit: page size.
            cursor: pagination cursor.

        Returns:
            Paged list of Counterparties.
        """
        if type is not None and type not in COUNTERPARTY_TYPES:
            return self._err("invalid_param", "Invalid filter.", "type")
        items = []
        for cp in self.config.counterparties.values():
            if type is not None and cp.type != type:
                continue
            if name is not None and name.lower() not in cp.name.lower():
                continue
            items.append(cp.model_dump())
        items.sort(key=lambda x: self._sort_key(x.get("created_at"), x["id"]))
        return self._page(items, limit, cursor)

    @tool
    def get_counterparty(self, counterparty_id: str) -> dict:
        """Read a full counterparty with its nested bank accounts.

        Args:
            counterparty_id: UUID of the counterparty.

        Returns:
            The Counterparty with bank_accounts nested.
        """
        cp = self.config.counterparties.get(counterparty_id)
        if not cp:
            return self._err("not_found", "Counterparty not found.", "counterparty_id")
        d = cp.model_dump()
        accounts = [self._ba_payload(ba) for ba in self.config.bank_accounts.values()
                    if ba.counterparty_id == counterparty_id]
        accounts.sort(key=lambda x: self._sort_key(x.get("created_at"), x["id"]))
        d["bank_accounts"] = accounts
        return d

    @tool
    def create_counterparty(self, name: str, type: str = "business", email: Optional[str] = None,
                            legal_entity_type: Optional[str] = None,
                            metadata: Optional[dict] = None) -> dict:
        """Create a counterparty record.

        Args:
            name: display name (required).
            type: business or individual.
            email: contact email.
            legal_entity_type: e.g. LLC.
            metadata: arbitrary key-value store.

        Returns:
            The new Counterparty.
        """
        if not name or not str(name).strip():
            return self._err("invalid_param", "Field 'name' is required.", "name")
        if type not in COUNTERPARTY_TYPES:
            return self._err("invalid_param", "Invalid counterparty type.", "type")
        now = self._now()
        cp = Counterparty(
            id=self._next_id("counterparty"), name=str(name), type=type,
            email=email or "", legal_entity_type=legal_entity_type or "",
            metadata=dict(metadata or {}), created_at=now, updated_at=now,
        )
        self.config.counterparties[cp.id] = cp
        return cp.model_dump()

    @tool
    def list_counterparty_accounts(self, counterparty_id: str, status: Optional[str] = None,
                                   limit: int = 20, cursor: Optional[str] = None) -> dict:
        """List a counterparty's bank accounts, optionally filtered by status.

        Args:
            counterparty_id: FK to Counterparty.
            status: pending, verified, or failed.
            limit: page size.
            cursor: pagination cursor.

        Returns:
            Paged list of BankAccounts.
        """
        if counterparty_id not in self.config.counterparties:
            return self._err("not_found", "Counterparty not found.", "counterparty_id")
        if status is not None and status not in ("pending", "verified", "failed"):
            return self._err("invalid_param", "Invalid filter.", "status")
        items = [self._ba_payload(ba) for ba in self.config.bank_accounts.values()
                 if ba.counterparty_id == counterparty_id and (status is None or ba.status == status)]
        items.sort(key=lambda x: self._sort_key(x.get("created_at"), x["id"]))
        return self._page(items, limit, cursor)

    @tool
    def get_counterparty_account(self, bank_account_id: str) -> dict:
        """Read a BankAccount including its verification block.

        Args:
            bank_account_id: UUID of the bank account.

        Returns:
            The full BankAccount.
        """
        ba = self.config.bank_accounts.get(bank_account_id)
        if not ba:
            return self._err("not_found", "Bank account not found.", "bank_account_id")
        return self._ba_payload(ba)

    @tool
    def create_counterparty_account(self, counterparty_id: str, name: Optional[str] = None,
                                    bank_name: Optional[str] = None, account_type: str = "checking",
                                    account_number: Optional[str] = None,
                                    routing_number: Optional[str] = None,
                                    verification_mechanism: str = "micro_deposits") -> dict:
        """Onboard a counterparty bank account and trigger micro-deposit verification.

        Args:
            counterparty_id: FK to Counterparty.
            name: account label.
            bank_name: bank display name.
            account_type: checking or savings.
            account_number: raw account number.
            routing_number: 9-digit ABA routing number.
            verification_mechanism: plaid or micro_deposits.

        Returns:
            The new BankAccount.
        """
        if counterparty_id not in self.config.counterparties:
            return self._err("not_found", "Counterparty not found.", "counterparty_id")
        if account_type not in ACCOUNT_TYPES:
            return self._err("invalid_param", "Invalid account type.", "account_type")
        if verification_mechanism not in ("plaid", "micro_deposits"):
            return self._err("invalid_param", "Invalid verification mechanism.", "verification_mechanism")
        if not routing_number or not re.fullmatch(r"\d{9}", str(routing_number)):
            return self._err("invalid_param", "Invalid routing number.", "routing_number")
        if not account_number or not str(account_number).strip():
            return self._err("invalid_param", "Account number is required.", "account_number")
        an = str(account_number)
        last4 = an[-4:] if len(an) >= 4 else an
        for ba in self.config.bank_accounts.values():
            if ba.counterparty_id == counterparty_id and ba.routing_number == str(routing_number) and ba.account_number == last4:
                return self._err("duplicate_account", "A bank account with these details already exists.", "account_number")

        now = self._now()
        seq = self.config.bank_account_seq
        nid = self._next_id("bank_account")
        if verification_mechanism == "plaid":
            verification = BankVerification(
                micro_deposit_amounts=[], verification_started_at=now,
                verification_expires_at=now, verification_status="verified")
            status = "verified"
        else:
            amounts = self._micro_deposits(seq)
            days = self.config.desk_profile.micro_deposit_verification_days
            verification = BankVerification(
                micro_deposit_amounts=amounts, verification_started_at=now,
                verification_expires_at=_add_days_iso(now, days), verification_status="awaiting_amounts")
            status = "pending"
        ba = BankAccount(
            id=nid, counterparty_id=counterparty_id, name=name or "", bank_name=bank_name or "",
            account_type=account_type, account_number=last4, routing_number=str(routing_number),
            status=status, verification=verification, metadata={}, created_at=now, updated_at=now)
        self.config.bank_accounts[nid] = ba
        return self._ba_payload(ba)

    @tool
    def start_bank_account_verification(self, bank_account_id: str) -> dict:
        """(Re)start micro-deposit verification on a bank account.

        Args:
            bank_account_id: UUID of the bank account to verify.

        Returns:
            The BankAccount with verification restarted.
        """
        ba = self.config.bank_accounts.get(bank_account_id)
        if not ba:
            return self._err("not_found", "Bank account not found.", "bank_account_id")
        v = ba.verification
        if v.verification_status == "verified":
            return self._err("invalid_state", "Bank account is already verified.", "bank_account_id")
        if v.permanently_failed:
            return self._err("invalid_state", "Bank account verification is permanently failed.", "bank_account_id")
        now = self._now()
        days = self.config.desk_profile.micro_deposit_verification_days
        seq = self.config.bank_account_seq
        amounts = self._micro_deposits(max(1, seq + zlib.crc32(bank_account_id.encode()) % 65536))
        v.micro_deposit_amounts = amounts
        v.verification_started_at = now
        v.verification_expires_at = _add_days_iso(now, days)
        v.verification_status = "awaiting_amounts"
        v.failure_count = 0
        v.permanently_failed = False
        ba.status = "pending"
        ba.updated_at = now
        return self._ba_payload(ba)

    @tool
    def complete_bank_account_verification(self, bank_account_id: str,
                                           micro_deposit_amounts: list) -> dict:
        """Verify a bank account by matching the two micro-deposit amounts.

        Args:
            bank_account_id: UUID of the bank account.
            micro_deposit_amounts: array of two integer amounts in cents.

        Returns:
            The BankAccount with verification result.
        """
        ba = self.config.bank_accounts.get(bank_account_id)
        if not ba:
            return self._err("not_found", "Bank account not found.", "bank_account_id")
        if not isinstance(micro_deposit_amounts, list) or len(micro_deposit_amounts) != 2:
            return self._err("invalid_param", "Micro-deposit amounts must be an array of two integers.", "micro_deposit_amounts")
        try:
            supplied = [int(x) for x in micro_deposit_amounts]
        except (TypeError, ValueError):
            return self._err("invalid_param", "Micro-deposit amounts must be an array of two integers.", "micro_deposit_amounts")
        v = ba.verification
        if v.verification_status == "verified":
            return self._err("invalid_state", "Bank account is already verified.", "bank_account_id")
        if v.permanently_failed:
            return self._err("verification_failed", "Bank account verification has permanently failed.", "bank_account_id")
        if v.verification_expires_at:
            try:
                exp = datetime.fromisoformat(v.verification_expires_at.replace("Z", "+00:00"))
                if datetime.fromisoformat(self._now().replace("Z", "+00:00")) > exp:
                    return self._err("expired_verification", "Verification has expired; restart verification.", "bank_account_id")
            except ValueError:
                pass
        if sorted(supplied) == sorted(v.micro_deposit_amounts):
            v.verification_status = "verified"
            v.failure_count = 0
            ba.status = "verified"
        else:
            v.failure_count += 1
            v.verification_status = "failed"
            if v.failure_count >= 3:
                v.permanently_failed = True
                ba.status = "failed"
            else:
                ba.status = "pending"
        ba.updated_at = self._now()
        return self._ba_payload(ba)

    @tool
    def list_internal_accounts(self, limit: int = 20, cursor: Optional[str] = None) -> dict:
        """List the company's internal accounts.

        Args:
            limit: page size.
            cursor: pagination cursor.

        Returns:
            Paged list of InternalAccounts.
        """
        items = [a.model_dump() for a in self.config.internal_accounts.values()]
        items.sort(key=lambda x: (x["id"]))
        return self._page(items, limit, cursor)

    @tool
    def get_internal_account(self, internal_account_id: str) -> dict:
        """Read current and available balances of an internal account.

        Args:
            internal_account_id: UUID of the internal account.

        Returns:
            The full InternalAccount.
        """
        acc = self.config.internal_accounts.get(internal_account_id)
        if not acc:
            return self._err("not_found", "Internal account not found.", "internal_account_id")
        return acc.model_dump()

    @tool
    def create_payment_order(self, type: str = "ach", direction: str = "credit",
                             source_account: Optional[str] = None, receiving_account: Optional[str] = None,
                             counterparty_id: Optional[str] = None, amount: Optional[int] = None,
                             currency: str = "USD", effective_date: Optional[str] = None,
                             process_on: Optional[str] = None, credit_type: Optional[str] = None,
                             metadata: Optional[dict] = None) -> dict:
        """Create a money-movement instruction and raise it into the approval workflow.

        Args:
            type: ach, wire, or check.
            direction: credit or debit.
            source_account: FK to InternalAccount.
            receiving_account: FK to BankAccount.
            counterparty_id: FK to Counterparty.
            amount: integer minor units (must be > 0).
            currency: default USD.
            effective_date: date funds should move.
            process_on: earliest submission date.
            credit_type: ACH SEC code.
            metadata: arbitrary key-value store.

        Returns:
            The new PaymentOrder in needs_approval status.
        """
        if type not in ("ach", "wire", "check"):
            return self._err("invalid_param", "Invalid payment type.", "type")
        if direction not in ("credit", "debit"):
            return self._err("invalid_param", "Invalid direction.", "direction")
        if direction == "debit" and type != "ach":
            return self._err("invalid_param", "Debit orders must use the ACH rail.", "type")
        if amount is None or int(amount) <= 0:
            return self._err("invalid_param", "Field 'amount' must be a positive integer.", "amount")
        amount = int(amount)
        if source_account not in self.config.internal_accounts:
            return self._err("invalid_param", "Source internal account does not exist.", "source_account")
        if receiving_account not in self.config.bank_accounts:
            return self._err("invalid_param", "Receiving bank account does not exist.", "receiving_account")
        if counterparty_id not in self.config.counterparties:
            return self._err("invalid_param", "Counterparty does not exist.", "counterparty_id")
        if direction == "debit" and self.config.bank_accounts[receiving_account].status != "verified":
            return self._err("unverified_account", "Receiving account must be verified for debit orders.", "receiving_account")
        eff = effective_date or self._now()[:10]
        try:
            date.fromisoformat(eff)
        except ValueError:
            return self._err("invalid_param", "Invalid effective_date.", "effective_date")
        proc = process_on or eff
        try:
            date.fromisoformat(proc)
        except ValueError:
            return self._err("invalid_param", "Invalid process_on.", "process_on")
        if credit_type is not None and credit_type not in CREDIT_TYPES:
            return self._err("invalid_param", "Invalid credit_type.", "credit_type")
        now = self._now()
        meta = dict(metadata or {})
        creator = meta.get("created_by", "system")
        o = PaymentOrder(
            id=self._next_id("payment_order"), type=type, direction=direction,
            source_account=source_account, receiving_account=receiving_account,
            counterparty_id=counterparty_id, amount=amount, currency=currency,
            effective_date=eff, process_on=proc,
            credit_type=credit_type if type == "ach" else None,
            status="needs_approval", metadata=meta, created_by=str(creator),
            created_at=now, updated_at=now,
        )
        self.config.payment_orders[o.id] = o
        return self._order_payload(o)

    @tool
    def get_payment_order(self, payment_order_id: str) -> dict:
        """Read a full payment order with nested attempts, returns, and reversals.

        Args:
            payment_order_id: UUID of the payment order.

        Returns:
            The full PaymentOrder with nested collections.
        """
        o = self.config.payment_orders.get(payment_order_id)
        if not o:
            return self._err("not_found", "Payment order not found.", "payment_order_id")
        return self._order_detail(o)

    @tool
    def list_payment_orders(self, status: Optional[str] = None,
                            internal_account_id: Optional[str] = None,
                            counterparty_id: Optional[str] = None,
                            effective_date_from: Optional[str] = None,
                            effective_date_to: Optional[str] = None,
                            limit: int = 20, cursor: Optional[str] = None) -> dict:
        """List payment orders with filters.

        Args:
            status: filter by order status.
            internal_account_id: filter by source internal account.
            counterparty_id: filter by counterparty.
            effective_date_from: earliest effective_date.
            effective_date_to: latest effective_date.
            limit: page size.
            cursor: pagination cursor.

        Returns:
            Paged list of PaymentOrders.
        """
        if status is not None and status not in ORDER_STATUSES:
            return self._err("invalid_param", "Invalid filter.", "status")
        items = []
        for o in self.config.payment_orders.values():
            if status is not None and o.status != status:
                continue
            if internal_account_id is not None and o.source_account != internal_account_id:
                continue
            if counterparty_id is not None and o.counterparty_id != counterparty_id:
                continue
            if effective_date_from is not None and o.effective_date < effective_date_from:
                continue
            if effective_date_to is not None and o.effective_date > effective_date_to:
                continue
            items.append(o.model_dump())
        items.sort(key=lambda x: self._sort_key(x.get("created_at"), x["id"]))
        return self._page(items, limit, cursor)

    @tool
    def update_payment_order(self, payment_order_id: str, amount: Optional[int] = None,
                             effective_date: Optional[str] = None, process_on: Optional[str] = None,
                             credit_type: Optional[str] = None,
                             metadata: Optional[dict] = None) -> dict:
        """Amend a needs_approval order.

        Args:
            payment_order_id: UUID of the order to update.
            amount: new amount in minor units.
            effective_date: new effective date.
            process_on: new process_on date.
            credit_type: new ACH SEC code.
            metadata: merge into existing metadata.

        Returns:
            The updated PaymentOrder.
        """
        o = self.config.payment_orders.get(payment_order_id)
        if not o:
            return self._err("not_found", "Payment order not found.", "payment_order_id")
        if o.status != "needs_approval":
            return self._err("invalid_state", "Only needs_approval orders can be updated.", "payment_order_id")
        new_amount = o.amount
        if amount is not None:
            try:
                new_amount = int(amount)
            except (TypeError, ValueError):
                return self._err("invalid_param", "Amount must be an integer.", "amount")
            if new_amount <= 0:
                return self._err("invalid_param", "Amount must be positive.", "amount")
        new_effective = o.effective_date
        if effective_date is not None:
            try:
                date.fromisoformat(effective_date)
            except ValueError:
                return self._err("invalid_param", "Invalid effective_date.", "effective_date")
            new_effective = effective_date
        new_process = o.process_on
        if process_on is not None:
            try:
                date.fromisoformat(process_on)
            except ValueError:
                return self._err("invalid_param", "Invalid process_on.", "process_on")
            new_process = process_on
        new_credit = o.credit_type
        if credit_type is not None:
            if credit_type not in CREDIT_TYPES:
                return self._err("invalid_param", "Invalid credit_type.", "credit_type")
            new_credit = credit_type
        # all inputs validated; apply the writes atomically
        o.amount = new_amount
        o.effective_date = new_effective
        o.process_on = new_process
        o.credit_type = new_credit
        if metadata is not None:
            merged = dict(o.metadata)
            merged.update(metadata)
            o.metadata = merged
        o.approvals = Approvals()
        o.updated_at = self._now()
        return self._order_payload(o)

    @tool
    def approve_payment_order(self, payment_order_id: str, approver: str,
                              approver_role: str) -> dict:
        """Record an approval on a needs_approval order enforcing the tiered workflow.

        Args:
            payment_order_id: UUID of the order to approve.
            approver: approver identity string.
            approver_role: analyst, treasurer, controller, or legal.

        Returns:
            The PaymentOrder with the approval recorded.
        """
        o = self.config.payment_orders.get(payment_order_id)
        if not o:
            return self._err("not_found", "Payment order not found.", "payment_order_id")
        if o.status != "needs_approval":
            return self._err("invalid_state", "Only needs_approval orders can be approved.", "payment_order_id")
        if approver_role not in ROLES:
            return self._err("invalid_approver", f"Unknown role '{approver_role}'.", "approver_role")
        if not approver or not str(approver).strip():
            return self._err("invalid_approver", "Approver is required.", "approver")
        first_lim = self.config.desk_profile.first_approval_limit_usd * 100 # USD to minor units
        second_lim = self.config.desk_profile.second_approval_limit_usd * 100
        if o.amount <= first_lim:
            required = 1
        elif o.amount <= second_lim:
            required = 2
        else:
            required = 3
        app = o.approvals
        existing = [x for x in (app.first_approved_by, app.second_approved_by, app.legal_approved_by) if x]
        if approver in existing:
            return self._err("invalid_approver", "Approver already approved this order.", "approver")
        if required == 1 and o.created_by == approver:
            return self._err("invalid_approver", "Order creator cannot be the sole approver.", "approver")
        if required == 1:
            if app.first_approved_by is not None:
                return self._err("invalid_state", "Order approval already complete.", "payment_order_id")
            app.first_approved_by = approver
            app.first_approved_role = approver_role
            app.approved_at = self._now()
            o.status = "approved"
        else:
            if app.first_approved_by is None:
                app.first_approved_by = approver
                app.first_approved_role = approver_role
            elif app.second_approved_by is None:
                first_rank = ROLES.get(app.first_approved_role, 0)
                if approver_role not in ("treasurer", "controller", "legal") or ROLES[approver_role] <= first_rank:
                    return self._err("invalid_approver", "Second approval requires a higher role.", "approver_role")
                app.second_approved_by = approver
                app.second_approved_role = approver_role
            elif required == 3 and app.legal_approved_by is None:
                if approver_role != "legal":
                    return self._err("invalid_approver", "Orders above the second approval limit require legal sign-off.", "approver_role")
                app.legal_approved_by = approver
                app.legal_approved_role = approver_role
            else:
                return self._err("invalid_state", "Approval already complete.", "payment_order_id")
            present = len([x for x in (app.first_approved_by, app.second_approved_by, app.legal_approved_by) if x])
            if present >= required:
                app.approved_at = self._now()
                o.status = "approved"
        o.updated_at = self._now()
        return self._order_payload(o)

    @tool
    def submit_payment_order(self, payment_order_id: str, simulate_bank: bool = True) -> dict:
        """Submit an approved order to the bank on/after process_on.

        Args:
            payment_order_id: UUID of the order to submit.
            simulate_bank: simulate bank acceptance (default true); false simulates a failure.

        Returns:
            The PaymentOrder plus its attempt payload.
        """
        o = self.config.payment_orders.get(payment_order_id)
        if not o:
            return self._err("not_found", "Payment order not found.", "payment_order_id")
        if o.status != "approved":
            return self._err("invalid_state", "Only approved payment orders can be submitted.", "payment_order_id")
        today = self._now()[:10]
        if today < o.process_on:
            return self._err("too_early", "Order cannot be submitted before process_on.", "process_on")
        ba = self.config.bank_accounts.get(o.receiving_account)
        if ba is None or ba.status != "verified":
            return self._err("unverified_account", "Receiving account must be verified to submit.", "receiving_account")
        fee = self._fee(o.type)
        if o.direction == "credit":
            src = self.config.internal_accounts[o.source_account]
            if src.available_balance < o.amount + fee:
                return self._err("insufficient_funds", "Insufficient available balance for this payment.", "source_account")
        now = self._now()
        att = PaymentOrderAttempt(
            id=self._next_id("payment_order_attempt"), payment_order_id=o.id,
            attempt_number=o.attempt_count + 1, status="submitted", submitted_at=now,
            error=None, fee=fee)
        self.config.payment_order_attempts[att.id] = att
        o.attempt_count += 1
        o.status = "submitted"
        o.updated_at = now
        if simulate_bank:
            att.status = "processing"
            o.status = "processing"
            att.status = "settled"
            o.status = "settled"
            src = self.config.internal_accounts[o.source_account]
            if o.direction == "credit":
                src.current_balance -= o.amount + fee
                src.available_balance -= o.amount + fee
            else:
                src.current_balance += o.amount - fee
                src.available_balance += o.amount - fee
            src.updated_at = now
        else:
            att.status = "failed"
            att.error = "routing_error"
            o.status = "needs_review"
        payload = self._order_payload(o)
        payload["attempt"] = att.model_dump()
        return payload

    @tool
    def reject_payment_order(self, payment_order_id: str, reason: str) -> dict:
        """Terminally reject a needs_approval order.

        Args:
            payment_order_id: UUID of the order to reject.
            reason: rejection reason.

        Returns:
            The PaymentOrder moved to failed.
        """
        o = self.config.payment_orders.get(payment_order_id)
        if not o:
            return self._err("not_found", "Payment order not found.", "payment_order_id")
        if o.status != "needs_approval":
            return self._err("invalid_state", "Only needs_approval orders can be rejected.", "payment_order_id")
        o.status = "failed"
        o.metadata = dict(o.metadata)
        o.metadata["rejection_reason"] = reason or ""
        o.updated_at = self._now()
        return self._order_payload(o)

    @tool
    def list_returns(self, payment_order_id: Optional[str] = None, status: Optional[str] = None,
                     limit: int = 20, cursor: Optional[str] = None) -> dict:
        """List inbound ACH returns.

        Args:
            payment_order_id: filter by the payable payment order.
            status: pending, processing, settled, or failed.
            limit: page size.
            cursor: pagination cursor.

        Returns:
            Paged list of ACHReturns.
        """
        if status is not None and status not in ("pending", "processing", "settled", "failed"):
            return self._err("invalid_param", "Invalid filter.", "status")
        items = [r.model_dump() for r in self.config.ach_returns.values()
                 if (payment_order_id is None or r.payment_order_id == payment_order_id)
                 and (status is None or r.status == status)]
        items.sort(key=lambda x: self._sort_key(x.get("received_at"), x["id"]))
        return self._page(items, limit, cursor)

    @tool
    def get_return(self, return_id: str) -> dict:
        """Read a single ACHReturn.

        Args:
            return_id: UUID of the return.

        Returns:
            The full ACHReturn.
        """
        r = self.config.ach_returns.get(return_id)
        if not r:
            return self._err("not_found", "Return not found.", "return_id")
        return r.model_dump()

    @tool
    def reprocess_returned_payment(self, return_id: str, action: str,
                                   metadata: Optional[dict] = None) -> dict:
        """Resolve a returned order by reprocessing or voiding it.

        Args:
            return_id: UUID of the return to resolve.
            action: reprocess or void.
            metadata: metadata for the replacement order (reprocess only).

        Returns:
            The replacement PaymentOrder (reprocess) or the voided PaymentOrder (void).
        """
        r = self.config.ach_returns.get(return_id)
        if not r:
            return self._err("not_found", "Return not found.", "return_id")
        if r.status not in ("pending", "processing"):
            return self._err("invalid_state", "Return is already resolved.", "return_id")
        if action not in ("reprocess", "void"):
            return self._err("invalid_param", "Action must be reprocess or void.", "action")
        o = self.config.payment_orders.get(r.payment_order_id)
        if o is None or o.status != "returned":
            return self._err("invalid_state", "Payment order is not in returned status.", "return_id")
        if self._is_stale_return(r):
            return self._err("invalid_state", "Return is beyond the ACH return window and parked needs_review.", "return_id")
        now = self._now()
        if action == "reprocess":
            ba = self.config.bank_accounts.get(o.receiving_account)
            if ba is None or ba.status != "verified":
                return self._err("unverified_account", "Reprocessing requires a verified receiving account.", "receiving_account")
            today = self._now()[:10]
            meta = dict(metadata or {})
            meta["orig_return_id"] = return_id
            new_o = PaymentOrder(
                id=self._next_id("payment_order"), type=o.type, direction=o.direction,
                source_account=o.source_account, receiving_account=o.receiving_account,
                counterparty_id=o.counterparty_id, amount=o.amount, currency=o.currency,
                effective_date=today, process_on=today,
                credit_type=o.credit_type if o.type == "ach" else None,
                status="needs_approval", metadata=meta, created_by=o.created_by,
                created_at=now, updated_at=now,
            )
            self.config.payment_orders[new_o.id] = new_o
            r.status = "settled"
            r.updated_at = now
            src = self.config.internal_accounts[o.source_account]
            if o.direction == "credit":
                src.current_balance += r.amount
                src.available_balance += r.amount
            src.updated_at = now
            return self._order_payload(new_o)
        else:
            o.status = "failed"
            o.metadata = dict(o.metadata)
            o.metadata["voided_return_id"] = return_id
            o.updated_at = now
            r.status = "settled"
            r.updated_at = now
            src = self.config.internal_accounts[o.source_account]
            if o.direction == "credit":
                src.current_balance += r.amount
                src.available_balance += r.amount
            src.updated_at = now
            return self._order_payload(o)

    @tool
    def create_reversal(self, payment_order_id: str, reversal_reason: str,
                        amount: Optional[int] = None, currency: Optional[str] = None) -> dict:
        """Open and settle a reversal on a settled or returned order.

        Args:
            payment_order_id: UUID of the order to reverse.
            reversal_reason: duplicate|incorrect_amount|unauthorized|stop_payment|other.
            amount: minor units; defaults to the order amount.
            currency: currency code; defaults to the order currency.

        Returns:
            The settled Reversal.
        """
        o = self.config.payment_orders.get(payment_order_id)
        if not o:
            return self._err("not_found", "Payment order not found.", "payment_order_id")
        if o.status not in ("settled", "returned"):
            return self._err("invalid_state", "Only settled or returned orders can be reversed.", "payment_order_id")
        if reversal_reason not in REVERSAL_REASONS:
            return self._err("invalid_param", "Invalid reversal reason.", "reversal_reason")
        amt = amount if amount is not None else o.amount
        try:
            amt = int(amt)
        except (TypeError, ValueError):
            return self._err("invalid_param", "Amount must be an integer.", "amount")
        if amt <= 0:
            return self._err("invalid_param", "Amount must be positive.", "amount")
        cur = currency or o.currency
        now = self._now()
        rv = Reversal(
            id=self._next_id("reversal"), payment_order_id=o.id,
            reversal_reason=reversal_reason, amount=amt, currency=cur,
            status="settled", created_at=now, updated_at=now)
        self.config.reversals[rv.id] = rv
        o.reversal_ids = list(o.reversal_ids) + [rv.id]
        o.status = "reversed"
        o.updated_at = now
        if o.direction == "credit":
            src = self.config.internal_accounts[o.source_account]
            src.current_balance += amt
            src.available_balance += amt
            src.updated_at = now
        return rv.model_dump()

    @tool
    def list_reversals(self, payment_order_id: Optional[str] = None,
                       status: Optional[str] = None, limit: int = 20,
                       cursor: Optional[str] = None) -> dict:
        """List reversals as an audit view.

        Args:
            payment_order_id: filter by the reversed payment order.
            status: pending, processing, settled, or failed.
            limit: page size.
            cursor: pagination cursor.

        Returns:
            Paged list of Reversals.
        """
        if status is not None and status not in ("pending", "processing", "settled", "failed"):
            return self._err("invalid_param", "Invalid filter.", "status")
        items = [r.model_dump() for r in self.config.reversals.values()
                 if (payment_order_id is None or r.payment_order_id == payment_order_id)
                 and (status is None or r.status == status)]
        items.sort(key=lambda x: self._sort_key(x.get("created_at"), x["id"]))
        return self._page(items, limit, cursor)

    @tool
    def create_expected_payment(self, internal_account_id: str, counterparty_id: str,
                                type: str = "ach", currency: str = "USD",
                                amount: Optional[int] = None,
                                amount_lower_bound: Optional[int] = None,
                                amount_upper_bound: Optional[int] = None,
                                verification_status: str = "single_attempt") -> dict:
        """Register a positive-pay expectation for an inbound ACH debit.

        Args:
            internal_account_id: FK to InternalAccount being debited.
            counterparty_id: FK to Counterparty expected to source the debit.
            type: always ach.
            currency: default USD.
            amount: exact expected debit; optional if bounds given.
            amount_lower_bound: lower tolerance.
            amount_upper_bound: upper tolerance.
            verification_status: single_attempt or double_attempt.

        Returns:
            The new ExpectedPayment.
        """
        if internal_account_id not in self.config.internal_accounts:
            return self._err("invalid_param", "Internal account does not exist.", "internal_account_id")
        if counterparty_id not in self.config.counterparties:
            return self._err("invalid_param", "Counterparty does not exist.", "counterparty_id")
        if type != "ach":
            return self._err("invalid_param", "Expected payments are ACH-only.", "type")
        if verification_status not in ("single_attempt", "double_attempt"):
            return self._err("invalid_param", "Invalid verification status.", "verification_status")
        amt = None
        if amount is not None:
            try:
                amt = int(amount)
            except (TypeError, ValueError):
                return self._err("invalid_param", "Amount must be an integer.", "amount")
            if amt <= 0:
                return self._err("invalid_param", "Amount must be positive.", "amount")
        lo = amount_lower_bound
        hi = amount_upper_bound
        if lo is None and hi is None:
            if amt is None:
                return self._err("invalid_param", "Either amount or bounds are required.", "amount")
            lo = int(amt * 0.9)
            hi = int(amt * 1.1)
        elif lo is None or hi is None:
            return self._err("invalid_param", "Both amount bounds must be supplied together.", "amount_lower_bound")
        try:
            lo = int(lo)
            hi = int(hi)
        except (TypeError, ValueError):
            return self._err("invalid_param", "Bounds must be integers.", "amount_lower_bound")
        if lo < 0 or hi < 0:
            return self._err("invalid_param", "Bounds must be non-negative.", "amount_lower_bound")
        if lo > hi:
            return self._err("invalid_state", "amount_lower_bound must be <= amount_upper_bound.", "amount_upper_bound")
        now = self._now()
        ep = ExpectedPayment(
            id=self._next_id("expected_payment"), counterparty_id=counterparty_id,
            internal_account_id=internal_account_id, type="ach", currency=currency,
            amount=amt, amount_lower_bound=lo, amount_upper_bound=hi,
            verification_status=verification_status,
            status="unverified" if verification_status == "single_attempt" else "pending",
            created_at=now, updated_at=now)
        self.config.expected_payments[ep.id] = ep
        return ep.model_dump()

    @tool
    def list_expected_payments(self, internal_account_id: Optional[str] = None,
                               status: Optional[str] = None,
                               verification_status: Optional[str] = None,
                               limit: int = 20, cursor: Optional[str] = None) -> dict:
        """List expected payments for positive-pay queue.

        Args:
            internal_account_id: filter by internal account.
            status: unverified, pending, verified, or exception.
            verification_status: single_attempt, double_attempt, or duplicate.
            limit: page size.
            cursor: pagination cursor.

        Returns:
            Paged list of ExpectedPayments.
        """
        if status is not None and status not in ("unverified", "pending", "verified", "exception"):
            return self._err("invalid_param", "Invalid filter.", "status")
        if verification_status is not None and verification_status not in ("single_attempt", "double_attempt", "duplicate"):
            return self._err("invalid_param", "Invalid filter.", "verification_status")
        items = [e.model_dump() for e in self.config.expected_payments.values()
                 if (internal_account_id is None or e.internal_account_id == internal_account_id)
                 and (status is None or e.status == status)
                 and (verification_status is None or e.verification_status == verification_status)]
        items.sort(key=lambda x: self._sort_key(x.get("created_at"), x["id"]))
        return self._page(items, limit, cursor)

    @tool
    def verify_expected_payment(self, expected_payment_id: str, outcome: str,
                                actual_amount: int) -> dict:
        """Resolve a positive-pay verification for an expected payment.

        Args:
            expected_payment_id: UUID of the expected payment.
            outcome: match or mismatch.
            actual_amount: actual debit amount in minor units.

        Returns:
            The resolved ExpectedPayment.
        """
        ep = self.config.expected_payments.get(expected_payment_id)
        if not ep:
            return self._err("not_found", "Expected payment not found.", "expected_payment_id")
        if ep.status in ("verified", "exception"):
            return self._err("invalid_state", "Expected payment already verified or in exception.", "expected_payment_id")
        if outcome not in ("match", "mismatch"):
            return self._err("invalid_param", "Outcome must be match or mismatch.", "outcome")
        try:
            actual = int(actual_amount)
        except (TypeError, ValueError):
            return self._err("invalid_param", "actual_amount must be an integer.", "actual_amount")
        if actual <= 0:
            return self._err("invalid_param", "actual_amount must be positive.", "actual_amount")
        if not (ep.amount_lower_bound <= actual <= ep.amount_upper_bound):
            return self._err("invalid_param", "actual_amount falls outside the tolerance bounds.", "actual_amount")
        now = self._now()
        if ep.verification_status == "single_attempt":
            if outcome == "match":
                ep.status = "verified"
                ep.verification_status = "single_attempt"
                ep.posted_at = now
                ep.debit_amount = actual
                acc = self.config.internal_accounts[ep.internal_account_id]
                acc.current_balance -= actual
                acc.available_balance -= actual
                acc.updated_at = now
            else:
                ep.verification_status = "double_attempt"
                ep.status = "pending"
        else:  # double_attempt
            if outcome == "match":
                ep.status = "verified"
                ep.verification_status = "double_attempt"
                ep.posted_at = now
                ep.debit_amount = actual
                acc = self.config.internal_accounts[ep.internal_account_id]
                acc.current_balance -= actual
                acc.available_balance -= actual
                acc.updated_at = now
            else:
                ep.verification_status = "duplicate"
                ep.status = "exception"
                ep.debit_amount = None
        ep.updated_at = now
        return ep.model_dump()

    # ----- derived inventories -----

    def _compute_deadlines(self, as_of_date: date) -> List[dict]:
        profile = self.config.desk_profile
        deadlines = []
        # micro_deposit_expiry
        for ba in self.config.bank_accounts.values():
            v = ba.verification
            if v.verification_status in ("awaiting_amounts", "pending") and v.verification_expires_at:
                basis = v.verification_started_at or self._now()
                due = v.verification_expires_at
                deadlines.append(self._make_deadline(
                    "micro_deposit_expiry", "bank_account", ba.id, "verification_started_at",
                    basis, due, as_of_date,
                    "Bank account reverts to unverified and must be re-verified"))
        # ach_return_window
        for r in self.config.ach_returns.values():
            if r.status in ("pending", "processing"):
                deadlines.append(self._make_deadline(
                    "ach_return_window", "return", r.id, "received_at", r.received_at,
                    _add_days_iso(r.received_at, profile.ach_return_horizon_days), as_of_date,
                    "ACH return must be reprocessed or the order voided within the NACHA window"))
        # positive_pay_dispute
        for ep in self.config.expected_payments.values():
            if ep.status == "pending" and ep.verification_status == "double_attempt":
                esc = ep.updated_at
                esc_date = date.fromisoformat(esc[:10])
                due = _add_business_days(esc_date, profile.positive_pay_dispute_days)
                deadlines.append(self._make_deadline(
                    "positive_pay_dispute", "expected_payment", ep.id, "updated_at", esc,
                    f"{due.isoformat()}T23:59:59Z", as_of_date,
                    "Dispute the expected payment within the window or it ejects to the gross-exception queue"))
        # approval_pending + stale_order
        for o in self.config.payment_orders.values():
            if o.status == "needs_approval":
                app_days = profile.policy_windows.get("approval_days", 5)
                deadlines.append(self._make_deadline(
                    "approval_pending", "payment_order", o.id, "created_at", o.created_at,
                    _add_days_iso(o.created_at, app_days), as_of_date,
                    "Order requires approval within the policy window"))
                hold_days = profile.policy_windows.get("hold_days", 30)
                due = _add_days_iso(o.created_at, hold_days)
                if date.fromisoformat(due[:10]) < as_of_date:
                    deadlines.append(self._make_deadline(
                        "stale_order", "payment_order", o.id, "created_at", o.created_at,
                        due, as_of_date, "Stale order pending approval beyond the hold window"))
            elif o.status == "approved":
                deadlines.append(self._make_deadline(
                    "payment_process", "payment_order", o.id, "process_on", o.process_on,
                    f"{o.process_on}T00:00:00Z", as_of_date,
                    "Payment order eligible to process on this date"))
            elif o.status == "needs_review":
                basis = None
                for a in self.config.payment_order_attempts.values():
                    if a.payment_order_id == o.id and a.status == "failed":
                        basis = a.submitted_at
                if basis is None:
                    basis = o.updated_at
                fa_days = profile.policy_windows.get("failure_action_days", 14)
                deadlines.append(self._make_deadline(
                    "payment_failed_action", "payment_order", o.id, "submitted_at", basis,
                    _add_days_iso(basis, fa_days), as_of_date,
                    "Failed payment action required (review or retry)"))
        return deadlines

    def _make_deadline(self, kind, subject_type, subject_id, basis_field, basis_at, due_at,
                       as_of_date, consequence) -> dict:
        try:
            due_date = date.fromisoformat(due_at[:10])
        except ValueError:
            due_date = as_of_date
        days_remaining = (due_date - as_of_date).days
        if days_remaining > 0:
            status = "open"
        elif days_remaining == 0:
            status = "due"
        else:
            status = "overdue"
        return {
            "deadline_id": self._deadline_id(kind, subject_id),
            "kind": kind,
            "subject_type": subject_type,
            "subject_id": subject_id,
            "basis_field": basis_field,
            "basis_at": basis_at,
            "due_at": due_at,
            "days_remaining": days_remaining,
            "status": status,
            "consequence": consequence,
        }

    @staticmethod
    def _deadline_id(kind: str, subject_id: str) -> str:
        import zlib
        h = zlib.crc32(f"{kind}|{subject_id}".encode())
        return f"00000000-11ee-4fff-8000-{h:012x}"

    @tool
    def list_deadlines(self, kind: Optional[str] = None, subject_type: Optional[str] = None,
                       subject_id: Optional[str] = None, status: Optional[str] = None,
                       horizon_days: int = 30, as_of: Optional[str] = None,
                       include_overdue: bool = True) -> dict:
        """Compute the derived deadline inventory on demand.

        Args:
            kind: filter by deadline kind.
            subject_type: filter by subject type.
            subject_id: filter by subject UUID.
            status: open, due, or overdue.
            horizon_days: look-ahead window in days.
            as_of: override date for derivation.
            include_overdue: include overdue items.

        Returns:
            Paged list of Deadlines.
        """
        as_of_date = self._as_of(as_of)
        try:
            horizon_days = int(horizon_days)
        except (TypeError, ValueError):
            horizon_days = 30
        items = []
        for dl in self._compute_deadlines(as_of_date):
            if kind is not None and dl["kind"] != kind:
                continue
            if subject_type is not None and dl["subject_type"] != subject_type:
                continue
            if subject_id is not None and dl["subject_id"] != subject_id:
                continue
            if status is not None and dl["status"] != status:
                continue
            if dl["status"] == "overdue":
                if not include_overdue:
                    continue
            elif dl["days_remaining"] > horizon_days:
                continue
            items.append(dl)
        items.sort(key=lambda x: (x["due_at"], x["subject_type"], x["subject_id"]))
        # deadlines are ephemeral derived objects; return the full filtered set
        return {"data": items, "has_more": False, "object": "list"}

    # ----- compliance -----

    def _reconcile(self, acc_id: str) -> int:
        orders = self.config.payment_orders
        net = 0
        for o in orders.values():
            if o.source_account != acc_id:
                continue
            settled = [a for a in self.config.payment_order_attempts.values()
                       if a.payment_order_id == o.id and a.status == "settled"]
            if settled:
                fee = sum(a.fee for a in settled)
                if o.direction == "credit":
                    net -= o.amount + fee
                else:
                    net += o.amount - fee
        for r in self.config.ach_returns.values():
            o = orders.get(r.payment_order_id)
            if r.status == "settled" and o is not None and o.source_account == acc_id:
                if o.direction == "credit":
                    net += r.amount
        for rv in self.config.reversals.values():
            o = orders.get(rv.payment_order_id)
            if rv.status == "settled" and o is not None and o.source_account == acc_id:
                net += rv.amount
        for ep in self.config.expected_payments.values():
            if ep.status == "verified" and ep.internal_account_id == acc_id and ep.debit_amount is not None:
                net -= ep.debit_amount
        acc = self.config.internal_accounts[acc_id]
        return acc.ledger_base_balance + net

    @tool
    def check_compliance(self, as_of_date: Optional[str] = None, horizon_days: int = 30) -> dict:
        """Sweep the desk for policy violations and reconcile ledger balances.

        Args:
            as_of_date: date to evaluate against; defaults to the current clock.
            horizon_days: look-back/look-ahead window in days.

        Returns:
            Violations list, exposure_usd, and ok boolean.
        """
        as_of = self._as_of(as_of_date)
        try:
            horizon_days = int(horizon_days)
        except (TypeError, ValueError):
            horizon_days = 30
        profile = self.config.desk_profile
        violations = []
        exposure = 0

        # unsettled verifications / expired verification still used
        now_dt = datetime.fromisoformat(self._now().replace("Z", "+00:00"))
        for ba in self.config.bank_accounts.values():
            v = ba.verification
            if v.verification_status in ("awaiting_amounts", "pending") and v.verification_expires_at:
                try:
                    exp = datetime.fromisoformat(v.verification_expires_at.replace("Z", "+00:00"))
                    if exp <= now_dt:
                        violations.append({
                            "code": "expired_verification",
                            "message": f"Verification for bank account {ba.id} has expired and must be re-verified.",
                            "subject_type": "bank_account", "subject_id": ba.id})
                except ValueError:
                    pass

        # orders posted to unverified accounts
        for o in self.config.payment_orders.values():
            if o.status in ("approved", "submitted", "processing", "settled", "returned", "reversed", "needs_review"):
                ba = self.config.bank_accounts.get(o.receiving_account)
                if ba is None or ba.status != "verified":
                    violations.append({
                        "code": "unverified_account",
                        "message": f"Payment order {o.id} was posted against an unverified receiving account.",
                        "subject_type": "payment_order", "subject_id": o.id})
                    exposure += o.amount

        # stale ACH returns
        for r in self.config.ach_returns.values():
            if r.status in ("pending", "processing") and self._is_stale_return(r):
                violations.append({
                    "code": "stale_return",
                    "message": f"ACH return {r.id} is beyond the return window and parked needs_review.",
                    "subject_type": "return", "subject_id": r.id})
                exposure += r.amount

        # expected payments past dispute window unhandled
        for ep in self.config.expected_payments.values():
            if ep.status == "pending" and ep.verification_status == "double_attempt":
                esc = date.fromisoformat(ep.updated_at[:10])
                due = _add_business_days(esc, profile.positive_pay_dispute_days)
                if due < as_of:
                    violations.append({
                        "code": "positive_pay_exception",
                        "message": f"Expected payment {ep.id} past its dispute window and not ejected to exception.",
                        "subject_type": "expected_payment", "subject_id": ep.id})
                    exposure += ep.amount_upper_bound or 0

        # stale needs_approval orders
        for o in self.config.payment_orders.values():
            if o.status == "needs_approval":
                hold = profile.policy_windows.get("hold_days", 30)
                due = date.fromisoformat(_add_days_iso(o.created_at, hold)[:10])
                if due < as_of:
                    violations.append({
                        "code": "stale_order",
                        "message": f"Payment order {o.id} has been pending approval beyond the hold window.",
                        "subject_type": "payment_order", "subject_id": o.id})
                    exposure += o.amount

        # failed payments requiring action
        for o in self.config.payment_orders.values():
            if o.status == "needs_review":
                violations.append({
                    "code": "payment_failed",
                    "message": f"Payment order {o.id} failed and requires action.",
                    "subject_type": "payment_order", "subject_id": o.id})
                exposure += o.amount

        # ledger reconciliation
        for acc in self.config.internal_accounts.values():
            expected = self._reconcile(acc.id)
            if expected != acc.current_balance:
                violations.append({
                    "code": "money_missing",
                    "message": f"Ledger imbalance: settled sum {expected} vs current_balance {acc.current_balance}.",
                    "subject_type": "internal_account", "subject_id": acc.id})
                exposure += abs(expected - acc.current_balance)

        return {"violations": violations, "exposure_usd": exposure, "ok": len(violations) == 0}


TOOL_CLASS = CorporateTreasuryPaymentsDesk