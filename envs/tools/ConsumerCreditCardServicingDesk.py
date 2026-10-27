"""ConsumerCreditCardServicingDesk: Reg Z / CARD Act credit-card servicing environment."""

from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


def _ct_date(current_time: str) -> date:
    """Derive the current date from the ISO-8601 current_time clock."""
    return _d(current_time[:10])


def advance(state: dict, new_time: str) -> dict:
    """Advance the runtime clock; the 2026 business-day calendar is static."""
    state["current_time"] = new_time
    return state

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

def _d(s: str) -> date:
    return date.fromisoformat(s)


def _add_months(d: date, months: int) -> date:
    """Advance a date by whole calendar months, clamping day."""
    month = d.month - 1 + months
    year = d.year + month // 12
    month = month % 12 + 1
    day = min(d.day, 28)
    try:
        return date(year, month, day)
    except ValueError:
        last = _last_day(year, month)
        return date(year, month, min(day, last))


def _last_day(year: int, month: int) -> int:
    ndays = [31, 29 if year % 4 == 0 and (year % 100 != 0 or year % 400 == 0) else 28,
             31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    return ndays[month - 1]


def _add_business_days(d: date, n: int, holidays: set) -> date:
    cur = d
    count = 0
    while count < n:
        cur += timedelta(days=1)
        if cur.weekday() < 5 and cur not in holidays:
            count += 1
    return cur


def _sub_business_days(d: date, n: int, holidays: set) -> date:
    """Return the date n business days before d (moving backwards)."""
    cur = d
    count = 0
    while count < n:
        cur -= timedelta(days=1)
        if cur.weekday() < 5 and cur not in holidays:
            count += 1
    return cur


class PrimaryAddress(BaseModel):
    street: str = Field(..., description="Street address")
    city: str = Field(..., description="City")
    state: str = Field(..., description="State code")
    zip: str = Field(..., description="ZIP code")


class BankProfile(BaseModel):
    bank_id: str = Field("BANK-001", description="Issuer identifier")
    bank_name: str = Field("US Consumer Card Issuer", description="Issuer name")
    card_issuer_id: str = Field("ISSUER-001", description="Card issuer identifier")
    default_currency: str = Field("USD", description="Always USD")
    business_day_calendar: List[str] = Field(default=[], description="Business days in 2026")
    periodic_statement_lead_days: int = Field(21, description="21 days (§1026.7(b)(2))")
    billing_error_notice_days: int = Field(60, description="60 days (§1026.13(b)(1))")
    billing_error_ack_days: int = Field(30, description="30 days (§1026.13(d)(1))")
    billing_error_resolution_cycles: int = Field(2, description="2 cycles (§1026.13(d)(1))")
    billing_error_resolution_max_days: int = Field(90, description="90 days (§1026.13(d)(1))")
    credit_within_cycles: int = Field(1, description="1 cycle (§1026.13(e))")
    unauthorized_report_days: int = Field(60, description="60 days (§1026.12(b)(3))")
    unauthorized_liability_cap_usd: float = Field(50.0, description="$50 (§1026.12(b))")
    late_fee_first_usd: float = Field(25.0, description="$25 first late fee")
    late_fee_subsequent_usd: float = Field(35.0, description="$35 subsequent late fee")
    overlimit_fee_usd: float = Field(25.0, description="$25 over-limit fee")
    returned_payment_fee_usd: float = Field(30.0, description="$30 returned payment fee")
    no_apr_increase_first_months: int = Field(12, description="12 months (§1026.55(b))")
    rate_increase_notice_days: int = Field(45, description="45 days (§1026.9(c)(2))")
    penalty_apr_delinquency_days: int = Field(60, description="60 days (§1026.55(b)(4))")
    delinquency_report_first_days: int = Field(60, description="60 days (§1026.57)")
    charge_off_days: int = Field(180, description="180 days charge-off")
    min_payment_floor_usd: float = Field(35.0, description="$35 minimum payment floor")
    min_payment_percent: float = Field(0.01, description="1% minimum payment factor")
    grace_days_default: int = Field(25, description="Default grace days")
    fee_dispute_freeze: bool = Field(True, description="Fee freeze during billing-error dispute")


class CardholderAccountSummary(BaseModel):
    card_account_id: str = Field(..., description="Account id")
    masked_pan: str = Field(..., description="Masked pan")
    status: str = Field(..., description="Status")
    current_balance_total_usd: float = Field(..., description="Total balance")


class Cardholder(BaseModel):
    cardholder_id: str = Field(..., description="Stable id")
    full_name: str = Field(..., description="Full name")
    email: str = Field(..., description="Email")
    tax_id_masked: str = Field(..., description="Masked tax id")
    primary_address: PrimaryAddress = Field(..., description="Address")
    dob_masked: str = Field(..., description="Masked DOB")
    status: str = Field("active", description="active or blocked")
    credit_bureau_id: str = Field(..., description="Bureau id")
    created_at: str = Field(..., description="ISO timestamp")


class Aprs(BaseModel):
    purchase_apr_bps: int = Field(2299, description="Purchase APR bps")
    balance_transfer_apr_bps: int = Field(2499, description="Balance-transfer APR bps")
    cash_advance_apr_bps: int = Field(2799, description="Cash-advance APR bps")
    penalty_apr_bps: int = Field(2999, description="Penalty APR bps")


class CurrentBalance(BaseModel):
    purchases: float = Field(0.0, description="Purchase balance")
    balance_transfers: float = Field(0.0, description="Balance-transfer balance")
    cash_advances: float = Field(0.0, description="Cash-advance balance")
    finance_charges: float = Field(0.0, description="Finance-charge balance")
    fees: float = Field(0.0, description="Fee balance")
    total: float = Field(0.0, description="Total balance")


class CreditCardAccount(BaseModel):
    card_account_id: str = Field(..., description="Account id")
    cardholder_id: str = Field(..., description="Owning cardholder")
    masked_pan: str = Field(..., description="Masked pan")
    status: str = Field("active", description="active/restricted/frozen/charge_off_closed/closed")
    credit_limit_usd: float = Field(..., gt=0, description="Credit limit")
    available_credit_usd: float = Field(..., ge=0, description="Available credit")
    overlimit_opt_in: bool = Field(False, description="Over-limit opt-in")
    overlimit_active: bool = Field(False, description="Over-limit active this cycle")
    grace_days: int = Field(25, ge=0, description="Grace days")
    billing_cycle_day: int = Field(15, ge=1, le=28, description="Cycle close day")
    open_date: str = Field(..., description="Open date")
    closed_date: Optional[str] = Field(None, description="Closed date")
    rewards_points_balance: int = Field(0, ge=0, description="Rewards points")
    aprs: Aprs = Field(default_factory=Aprs, description="APR schedule")
    penalty_apr_applied: bool = Field(False, description="Penalty APR applied")
    delinquency_days: int = Field(0, ge=0, description="Delinquency days")
    delinquency_bucket: str = Field("current", description="delinquency bucket")
    last_statement_period_end: Optional[str] = Field(None, description="Last statement period end")
    payment_due_date: Optional[str] = Field(None, description="Payment due date")
    minimum_payment_due_usd: float = Field(0.0, description="Minimum payment due")
    current_balance: CurrentBalance = Field(default_factory=CurrentBalance, description="Balances")
    credit_bureau_reported: bool = Field(False, description="Bureau furnished")
    created_at: str = Field(..., description="ISO timestamp")
    updated_at: str = Field(..., description="ISO timestamp")


class CardTransaction(BaseModel):
    transaction_id: str = Field(..., description="Transaction id")
    card_account_id: str = Field(..., description="Owning account")
    type: str = Field(..., description="Type")
    amount: float = Field(..., gt=0, description="Amount")
    bucket: str = Field(..., description="Bucket")
    merchant_name: Optional[str] = Field(None, description="Merchant name")
    merchant_mcc: Optional[str] = Field(None, description="Merchant MCC")
    channel: str = Field("in_store", description="Channel")
    transaction_date: str = Field(..., description="Transaction date")
    posting_date: str = Field(..., description="Posting date")
    billing_cycle_id: Optional[str] = Field(None, description="Billing cycle id")
    claimed_by_regz: Optional[str] = Field(None, description="Claim id or unauthorized id")
    status: str = Field("posted", description="posted/pending_refund/refunded")
    created_at: str = Field(..., description="ISO timestamp")


class BillingCycle(BaseModel):
    billing_cycle_id: str = Field(..., description="Cycle id")
    card_account_id: str = Field(..., description="Owning account")
    period_start: str = Field(..., description="Period start")
    period_end: str = Field(..., description="Period end")
    opening_balance: float = Field(0.0, description="Opening balance")
    purchases: float = Field(0.0, description="Purchases total")
    cash_advances: float = Field(0.0, description="Cash advances total")
    balance_transfers: float = Field(0.0, description="Balance transfers total")
    payments_credits: float = Field(0.0, description="Payments and credits total")
    finance_charges: float = Field(0.0, description="Finance charges total")
    fees: float = Field(0.0, description="Fees total")
    closing_balance: float = Field(0.0, description="Closing balance")
    statement_date: str = Field(..., description="Statement date")
    payment_due_date: str = Field(..., description="Due date")
    minimum_payment_due: float = Field(0.0, description="Minimum payment")
    grace_available: bool = Field(False, description="Grace available")
    status: str = Field("open", description="open/closed/statement_generated")
    created_at: str = Field(..., description="ISO timestamp")


class MinPaymentWarning(BaseModel):
    short_term_min_warning: bool = Field(True, description="Short-term warning shown")
    long_term_payoff_months: int = Field(0, description="Long-term payoff months")
    total_repayment_usd: float = Field(0.0, description="Total repayment USD")


class AprsTable(BaseModel):
    purchase_apr_bps: int = Field(..., description="Purchase APR bps")
    balance_transfer_apr_bps: int = Field(..., description="Balance-transfer APR bps")
    cash_advance_apr_bps: int = Field(..., description="Cash-advance APR bps")


class PeriodicStatement(BaseModel):
    statement_id: str = Field(..., description="Statement id")
    billing_cycle_id: str = Field(..., description="Source cycle")
    card_account_id: str = Field(..., description="Owning account")
    statement_date: str = Field(..., description="Statement date")
    delivery_due_date: str = Field(..., description="Delivery due date")
    payment_due_date: str = Field(..., description="Payment due date")
    delivered_date: Optional[str] = Field(None, description="Delivered date")
    previous_balance: float = Field(0.0, description="Previous balance")
    new_balance: float = Field(0.0, description="New balance")
    listing_transactions: bool = Field(True, description="Transaction listing satisfied")
    minimum_payment_warning: MinPaymentWarning = Field(default_factory=MinPaymentWarning, description="Warning")
    aprs_table: AprsTable = Field(..., description="APR table")
    regz_rights_notice_ref: str = Field("REGZ-NOTICE-2026-01", description="Rights notice ref")
    status: str = Field("generated", description="generated/delivered")


class FinanceCharge(BaseModel):
    finance_charge_id: str = Field(..., description="Finance charge id")
    billing_cycle_id: str = Field(..., description="Owning cycle")
    bucket: str = Field(..., description="Bucket")
    apr_bps_applied: int = Field(..., description="APR applied in bps")
    daily_periodic_rate: float = Field(..., description="APR/365")
    average_daily_balance: float = Field(..., description="ADB")
    amount: float = Field(..., description="Charge amount")
    method: str = Field("average_daily_balance_including_new_purchases", description="Method")


class FeeAssessment(BaseModel):
    fee_id: str = Field(..., description="Fee id")
    card_account_id: str = Field(..., description="Owning account")
    fee_type: str = Field(..., description="Fee type")
    amount: float = Field(..., description="Amount")
    billing_cycle_id: Optional[str] = Field(None, description="Cycle")
    assessed_date: str = Field(..., description="Assessed date")
    overlimit_required_opt_in: bool = Field(False, description="Over-limit requires opt-in")
    disputed: bool = Field(False, description="Disputed")
    status: str = Field("posted", description="posted/waived")


class Payment(BaseModel):
    payment_id: str = Field(..., description="Payment id")
    card_account_id: str = Field(..., description="Owning account")
    amount: float = Field(..., description="Amount")
    received_date: str = Field(..., description="Received date")
    credited_date: str = Field(..., description="Credited date")
    min_applied_to: str = Field(..., description="Lowest-APR bucket")
    excess_applied_to: List[str] = Field(default=[], description="Excess buckets highest APR first")
    late_fee_assessed: bool = Field(False, description="Late fee assessed")
    status: str = Field("applied", description="applied/returned")
    source: str = Field("ach", description="ach/check/wire")


class RateChange(BaseModel):
    rate_change_id: str = Field(..., description="Rate change id")
    card_account_id: str = Field(..., description="Owning account")
    bucket: str = Field(..., description="Bucket")
    old_apr_bps: int = Field(..., description="Old APR")
    new_apr_bps: int = Field(..., description="New APR")
    change_type: str = Field(..., description="Change type")
    notice_required: bool = Field(..., description="Notice required")
    notice_date: Optional[str] = Field(None, description="Notice date")
    notice_due_date: Optional[str] = Field(None, description="Notice due date")
    effective_date: str = Field(..., description="Effective date")
    applies_to_existing_balance: bool = Field(False, description="Applies to existing balance")
    applies_to_new_transactions: bool = Field(True, description="Applies to new transactions")
    status: str = Field("noticed", description="noticed/effective/noticed_revoked")


class BillingErrorClaim(BaseModel):
    claim_id: str = Field(..., description="Claim id")
    card_account_id: str = Field(..., description="Owning account")
    disputed_transaction_id: Optional[str] = Field(None, description="Disputed transaction")
    error_type: str = Field(..., description="Error type code")
    reported_amount: float = Field(..., description="Reported amount")
    received_date: str = Field(..., description="Received date")
    notice_eligibility: bool = Field(..., description="Within 60 days")
    ack_due_date: str = Field(..., description="Ack due date")
    ack_date: Optional[str] = Field(None, description="Ack date")
    resolution_due_date: str = Field(..., description="Resolution due date")
    resolution: Optional[str] = Field(None, description="Resolution code")
    resolution_date: Optional[str] = Field(None, description="Resolution date")
    provisional_credit_amount: float = Field(0.0, description="Provisional credit amount")
    provisional_credit_date: Optional[str] = Field(None, description="Provisional credit date")
    account_restricted_during_investigation: bool = Field(True, description="Restricted during investigation")
    status: str = Field("received", description="Status")


class UnauthorizedUse(BaseModel):
    unauthorized_id: str = Field(..., description="Unauthorized id")
    card_account_id: str = Field(..., description="Owning account")
    report_date: str = Field(..., description="Report date")
    within_60_days: bool = Field(..., description="Within 60 days")
    disputed_transaction_ids: List[str] = Field(default=[], description="Disputed transactions")
    disputed_amount: float = Field(0.0, description="Disputed amount")
    cardholder_liable_usd: float = Field(0.0, description="Liability")
    investigation_due_date: str = Field(..., description="Investigation due date")
    resolution: str = Field("under_investigation", description="Resolution")
    resolution_date: Optional[str] = Field(None, description="Resolution date")
    status: str = Field("reported", description="Status")


class MainModel(BaseModel):
    current_time: str = Field("2026-06-01T00:00:00Z", description="ISO-8601 clock")
    bank_profile: BankProfile = Field(default_factory=BankProfile, description="Issuer profile")
    cardholders: Dict[str, Cardholder] = Field(default={}, description="Cardholders by id")
    accounts: Dict[str, CreditCardAccount] = Field(default={}, description="Accounts by id")
    transactions: Dict[str, CardTransaction] = Field(default={}, description="Transactions by id")
    billing_cycles: Dict[str, BillingCycle] = Field(default={}, description="Billing cycles by id")
    statements: Dict[str, PeriodicStatement] = Field(default={}, description="Statements by id")
    finance_charges: Dict[str, FinanceCharge] = Field(default={}, description="Finance charges by id")
    fees: Dict[str, FeeAssessment] = Field(default={}, description="Fees by id")
    payments: Dict[str, Payment] = Field(default={}, description="Payments by id")
    rate_changes: Dict[str, RateChange] = Field(default={}, description="Rate changes by id")
    billing_error_claims: Dict[str, BillingErrorClaim] = Field(default={}, description="Claims by id")
    unauthorized_uses: Dict[str, UnauthorizedUse] = Field(default={}, description="Unauthorized claims by id")
    ch_seq: int = Field(982, description="Cardholder id counter")
    ca_seq: int = Field(12345, description="Account id counter")
    txn_seq: int = Field(12345, description="Transaction id counter")
    bc_seq: int = Field(12345, description="Billing cycle id counter")
    st_seq: int = Field(12345, description="Statement id counter")
    fc_seq: int = Field(12345, description="Finance charge id counter")
    fee_seq: int = Field(12345, description="Fee id counter")
    pay_seq: int = Field(12345, description="Payment id counter")
    rc_seq: int = Field(12345, description="Rate change id counter")
    clm_seq: int = Field(12345, description="Claim id counter")
    unauth_seq: int = Field(12345, description="Unauthorized id counter")
    dl_seq: int = Field(12345, description="Deadline id counter")



AUTHORING_POLICY = {
    "seed": ["/cardholders", "/accounts", "/transactions", "/billing_cycles", "/statements",
             "/fees", "/payments", "/rate_changes", "/billing_error_claims", "/unauthorized_uses"],
    "advance": ["/current_time"],
    "protected": ["/accounts/*/card_account_id", "/accounts/*/cardholder_id", "/accounts/*/open_date",
                  "/accounts/*/masked_pan"],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain-invariant authoring validation."""
    # No-op beyond host-managed; kept for contract completeness.
    return None


def _build_business_calendar() -> List[str]:
    holidays_2026 = {
        (1, 1), (1, 19), (2, 16), (5, 25), (6, 19), (7, 3), (9, 7),
        (10, 12), (11, 11), (11, 26), (12, 25),
    }
    start = date(2026, 1, 1)
    end = date(2026, 12, 31)
    out = []
    cur = start
    while cur <= end:
        if cur.weekday() < 5 and (cur.month, cur.day) not in holidays_2026:
            out.append(cur.isoformat())
        cur += timedelta(days=1)
    return out


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

MCC_CODES = [
    {"name": "5411", "description": "grocery"},
    {"name": "5812", "description": "restaurants"},
    {"name": "5311", "description": "department stores"},
    {"name": "5541", "description": "fuel"},
    {"name": "4121", "description": "taxis"},
    {"name": "4814", "description": "telecom"},
    {"name": "5732", "description": "electronics"},
    {"name": "7011", "description": "hotels"},
    {"name": "4511", "description": "airlines"},
    {"name": "5814", "description": "fast food"},
    {"name": "5912", "description": "pharmacies"},
    {"name": "7997", "description": "clubs"},
]

REFERENCE_TABLES = {
    "apr_bucket_types": ["purchase", "balance_transfer", "cash_advance"],
    "transaction_types": ["purchase", "cash_advance", "balance_transfer", "payment", "credit",
                          "fee", "finance_charge"],
    "fee_types": [
        {"name": "late", "cap_usd": 35},
        {"name": "overlimit", "cap_usd": 25},
        {"name": "returned_payment", "cap_usd": 30},
        {"name": "balance_transfer", "cap_usd": 5},
        {"name": "annual", "cap_usd": 95},
    ],
    "billing_error_types": [
        "1_extraneous_charge", "2_incorrect_amount", "3_incorrectly_identified",
        "4_computational_error", "5_payment_not_credited", "6_credit_not_posted",
        "7_documentation_request",
    ],
    "delinquency_buckets": ["current", "del_30", "del_60", "del_90", "del_120"],
    "account_statuses": ["open_requested", "active", "restricted", "frozen",
                         "charge_off_closed", "closed"],
    "change_types": ["index_based", "promotion_expiry", "penalty_after_60_days",
                     "workout_agreement", "limited_10_day"],
    "mcc_codes": MCC_CODES,
    "channels": ["in_store", "online", "phone", "contactless", "recurring"],
    "deadline_rules": [
        {"kind": "statement_delivery", "rule": "deliver at least 21 days before due date",
         "regulation": "Reg Z §1026.7(b)(2)"},
        {"kind": "payment_due", "rule": "minimum payment due by due date", "regulation": "Reg Z §1026.7"},
        {"kind": "billing_error_ack", "rule": "acknowledge within 30 days", "regulation": "Reg Z §1026.13(d)(1)"},
        {"kind": "billing_error_resolution", "rule": "resolve within 2 cycles / 90 days",
         "regulation": "Reg Z §1026.13(d)(1)"},
        {"kind": "provisional_credit", "rule": "provisional credit within 1 cycle",
         "regulation": "Reg Z §1026.13(e)"},
        {"kind": "unauthorized_report", "rule": "report within 60 days", "regulation": "Reg Z §1026.12(b)(3)"},
        {"kind": "rate_increase_notice", "rule": "45-day advance notice", "regulation": "Reg Z §1026.9(c)(2)"},
        {"kind": "credit_bureau_report", "rule": "no delinquency before 60 days",
         "regulation": "Reg Z §1026.57"},
        {"kind": "charge_off", "rule": "charge off at 180 days delinquency", "regulation": "FAIR / 180-day"},
    ],
    "business_day_calendar": [],
}



VALID_STATUSES = {"active", "restricted", "frozen", "charge_off_closed", "closed"}
DELINQ_ORDER = ["current", "del_30", "del_60", "del_90", "del_120"]


def _bucket_for_type(t: str) -> str:
    return t if t in ("purchase", "balance_transfer", "cash_advance") else "purchase"


def _apr_key(bucket: str) -> str:
    return bucket + "_apr_bps"


def _round(x: float) -> float:
    return float(Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


class ConsumerCreditCardServicingDesk:
    """US consumer revolving-credit card account servicing desk."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)
        # Opening never rewrites state: the default calendar is derived on use, not stored.
        REFERENCE_TABLES["business_day_calendar"] = self._calendar()

    def _calendar(self) -> List[str]:
        return self.config.bank_profile.business_day_calendar or _build_business_calendar()

    # ------------------------------------------------------------------ helpers

    def _now(self) -> str:
        return self.config.current_time

    def _ts(self) -> str:
        return self._now()

    def _today(self) -> date:
        return _ct_date(self.config.current_time)

    def _holiday_set(self) -> set:
        bdays = {_d(x) for x in self._calendar()}
        holidays = set()
        cur = date(2026, 1, 1)
        end = date(2026, 12, 31)
        while cur <= end:
            if cur.weekday() < 5 and cur not in bdays:
                holidays.add(cur)
            cur += timedelta(days=1)
        return holidays

    def _err(self, code: str, message: str, param=None) -> dict:
        return {
            "success": False,
            "error": {
                "type": "invalid_request_error",
                "code": code,
                "message": message,
                "param": param,
                "request_id": "req_%s" % (self.config.dl_seq % 1000000),
            }
        }

    def _acct(self, card_account_id: str):
        return self.config.accounts.get(card_account_id)

    def _open_cycle(self, acc: CreditCardAccount):
        for bc in self.config.billing_cycles.values():
            if bc.card_account_id == acc.card_account_id and bc.status == "open":
                return bc
        return None

    def _open_claims(self, acc: CreditCardAccount):
        return [c for c in self.config.billing_error_claims.values()
                if c.card_account_id == acc.card_account_id and c.status not in ("resolved", "closed")]

    def _open_unauth(self, acc: CreditCardAccount):
        return [u for u in self.config.unauthorized_uses.values()
                if u.card_account_id == acc.card_account_id and u.status != "resolved"]

    def _interest_claims(self, acc: CreditCardAccount):
        return self._open_claims(acc) + self._open_unauth(acc)

    def _refresh_status(self, acc: CreditCardAccount, ts: str):
        claims = self._open_claims(acc)
        unauth = self._open_unauth(acc)
        if claims or unauth:
            acc.status = "restricted"
        elif acc.status == "restricted":
            acc.status = "active"
        acc.updated_at = ts

    def _refresh_delinq(self, acc: CreditCardAccount, ts: str):
        """Compute delinquency from unpaid minimums."""
        today = self._today()
        due = acc.payment_due_date
        days = 0
        if due is not None:
            due_d = _d(due)
            unpaid_min = acc.minimum_payment_due_usd > 0 and acc.current_balance.total > 0
            if today > due_d and unpaid_min:
                days = (today - due_d).days
        acc.delinquency_days = days
        acc.delinquency_bucket = "current"
        for b in ("del_30", "del_60", "del_90", "del_120"):
            n = int(b.split("_")[1])
            if acc.delinquency_days >= n:
                acc.delinquency_bucket = b
        if acc.delinquency_days >= self.config.bank_profile.penalty_apr_delinquency_days:
            acc.penalty_apr_applied = True
        elif acc.delinquency_days < self.config.bank_profile.penalty_apr_delinquency_days:
            acc.penalty_apr_applied = False
        acc.updated_at = ts

    def _apr_for_bucket(self, acc: CreditCardAccount, bucket: str) -> int:
        if acc.penalty_apr_applied:
            return acc.aprs.penalty_apr_bps
        return getattr(acc.aprs, _apr_key(bucket))

    def _bucket_balances(self, acc: CreditCardAccount):
        return {
            "purchase": acc.current_balance.purchases,
            "balance_transfer": acc.current_balance.balance_transfers,
            "cash_advance": acc.current_balance.cash_advances,
        }

    def _sorted_buckets_by_apr(self, acc: CreditCardAccount, buckets: list, ascending: bool):
        """Sort buckets by current APR; ties broken by smallest balance first.

        ascending=True  -> lowest APR first (min-portion application)
        ascending=False -> highest APR first (excess application)
        In both cases, APR ties are broken by smallest balance first.
        """
        apr_key = {"purchase": "purchases", "balance_transfer": "balance_transfers",
                   "cash_advance": "cash_advances"}
        aprs = {}
        for b in buckets:
            aprs[b] = (self._apr_for_bucket(acc, b),
                       acc.current_balance.__getattribute__(apr_key[b]))
        # Tuple key: APR (negated when descending) then balance ascending,
        # so APR ties always break by smallest balance first.
        sign = 1 if ascending else -1
        order = sorted(buckets, key=lambda b: (sign * aprs[b][0], aprs[b][1]))
        return order

    def _delivery_due_date(self, payment_due: str) -> date:
        pdd = _d(payment_due)
        return _sub_business_days(pdd, self.config.bank_profile.periodic_statement_lead_days,
                                  self._holiday_set())

    def _apply_credit(self, acc: CreditCardAccount, bucket: str, amount: float):
        bal = {"purchase": acc.current_balance.purchases,
               "balance_transfer": acc.current_balance.balance_transfers,
               "cash_advance": acc.current_balance.cash_advances}
        # apply to specified bucket first, then spill to others
        remaining = amount
        attr = {"purchase": "purchases", "balance_transfer": "balance_transfers",
                "cash_advance": "cash_advances"}[bucket]
        cur = acc.current_balance.__getattribute__(attr)
        take = min(remaining, cur)
        acc.current_balance.__setattr__(attr, _round(cur - take))
        remaining = _round(remaining - take)
        # spill to other buckets highest APR first
        other = [b for b in ("cash_advance", "balance_transfer", "purchase") if b != bucket]
        other = self._sorted_buckets_by_apr(acc, other, ascending=False)
        for b in other:
            if remaining <= 0:
                break
            a = {"purchase": "purchases", "balance_transfer": "balance_transfers",
                 "cash_advance": "cash_advances"}[b]
            cur = acc.current_balance.__getattribute__(a)
            take = min(remaining, cur)
            acc.current_balance.__setattr__(a, _round(cur - take))
            remaining = _round(remaining - take)
        self._recompute_total(acc)

    def _recompute_total(self, acc: CreditCardAccount, ts: str = None):
        cb = acc.current_balance
        cb.total = _round(cb.purchases + cb.balance_transfers + cb.cash_advances
                          + cb.finance_charges + cb.fees)
        acc.available_credit_usd = _round(max(0, acc.credit_limit_usd - cb.total))
        acc.updated_at = ts or self._ts()

    def _new_id(self, prefix: str, seq_attr: str) -> str:
        seq = getattr(self.config, seq_attr)
        while True:
            candidate = "%s-%08d" % (prefix, seq)
            seq += 1
            setattr(self.config, seq_attr, seq)
            if not self._id_exists(prefix, candidate):
                return candidate

    def _id_exists(self, prefix: str, candidate: str) -> bool:
        c = self.config
        if candidate in c.accounts or candidate in c.cardholders or candidate in c.transactions \
           or candidate in c.billing_cycles or candidate in c.statements or candidate in c.finance_charges \
           or candidate in c.fees or candidate in c.payments or candidate in c.rate_changes \
           or candidate in c.billing_error_claims or candidate in c.unauthorized_uses:
            return True
        return False

    def _compute_finance_charge_snapshot(self, acc: CreditCardAccount, bc: BillingCycle, as_of: date):
        """Return per-bucket finance charge list without mutation."""
        bdays = (min(as_of, _d(bc.period_end)) - _d(bc.period_start)).days + 1
        bdays = max(bdays, 1)
        results = []
        # balances carried before this cycle (for purchase grace determination)
        # grace available if prior cycle paid in full -> use opening purchased balance zero then
        grace_purchases = bc.grace_available
        for bucket in ("purchase", "balance_transfer", "cash_advance"):
            if bucket == "cash_advance" or bucket == "balance_transfer":
                bal = acc.current_balance.__getattribute__(
                    {"balance_transfer": "balance_transfers", "cash_advance": "cash_advances"}[bucket])
                if bal <= 0:
                    continue
                apr = self._apr_for_bucket(acc, bucket)
                charge = _round(bal * (apr / 36500) * bdays)
                results.append({
                    "bucket": bucket, "apr_bps_applied": apr,
                    "daily_periodic_rate": round(apr / 36500, 8),
                    "average_daily_balance": _round(bal), "amount": charge,
                    "method": "average_daily_balance_including_new_purchases",
                })
            else:  # purchase
                bal = acc.current_balance.purchases
                if bal <= 0:
                    continue
                apr = self._apr_for_bucket(acc, bucket)
                if grace_purchases:
                    continue  # no finance charge when grace applies
                charge = _round(bal * (apr / 36500) * bdays)
                results.append({
                    "bucket": bucket, "apr_bps_applied": apr,
                    "daily_periodic_rate": round(apr / 36500, 8),
                    "average_daily_balance": _round(bal), "amount": charge,
                    "method": "average_daily_balance_including_new_purchases",
                })
        return results

    # ------------------------------------------------------------------ tools

    @tool
    def get_bank_profile(self) -> dict:
        """Return the singleton issuer profile and statutory constants.

        Args:
            none.

        Returns:
            Full BankProfile including today and business-day calendar.
        """
        bp = self.config.bank_profile
        return {
            "bank_id": bp.bank_id, "card_issuer_id": bp.card_issuer_id, "bank_name": bp.bank_name,
            "default_currency": bp.default_currency, "today": self._today().isoformat(),
            "periodic_statement_lead_days": bp.periodic_statement_lead_days,
            "billing_error_notice_days": bp.billing_error_notice_days,
            "billing_error_ack_days": bp.billing_error_ack_days,
            "billing_error_resolution_cycles": bp.billing_error_resolution_cycles,
            "billing_error_resolution_max_days": bp.billing_error_resolution_max_days,
            "credit_within_cycles": bp.credit_within_cycles,
            "unauthorized_report_days": bp.unauthorized_report_days,
            "unauthorized_liability_cap_usd": bp.unauthorized_liability_cap_usd,
            "late_fee_first_usd": bp.late_fee_first_usd, "late_fee_subsequent_usd": bp.late_fee_subsequent_usd,
            "overlimit_fee_usd": bp.overlimit_fee_usd, "returned_payment_fee_usd": bp.returned_payment_fee_usd,
            "no_apr_increase_first_months": bp.no_apr_increase_first_months,
            "rate_increase_notice_days": bp.rate_increase_notice_days,
            "penalty_apr_delinquency_days": bp.penalty_apr_delinquency_days,
            "delinquency_report_first_days": bp.delinquency_report_first_days,
            "charge_off_days": bp.charge_off_days, "min_payment_floor_usd": bp.min_payment_floor_usd,
            "min_payment_percent": bp.min_payment_percent, "grace_days_default": bp.grace_days_default,
            "fee_dispute_freeze": bp.fee_dispute_freeze,
            "business_day_calendar": self._calendar(),
        }

    @tool
    def get_reference_data(self, table: str) -> dict:
        """Return a shipped controlled vocabulary table.

        Args:
            table: Name of the reference table.

        Returns:
            The table entries.
        """
        if table not in REFERENCE_TABLES:
            return self._err("invalid_table", "Unknown reference table: %s." % table, "table")
        return {"table": table, "entries": REFERENCE_TABLES[table]}

    @tool
    def list_cardholders(self, q: Optional[str] = None, status: Optional[str] = None,
                         limit: int = 25, starting_after: Optional[str] = None) -> dict:
        """List cardholders as an operator queue.

        Args:
            q: Match name/email prefix.
            status: Filter by status.
            limit: Page size 1-100.
            starting_after: Pagination cursor.

        Returns:
            Page of cardholders with has_more and total.
        """
        if not 1 <= limit <= 100:
            return self._err("invalid_limit", "limit must be between 1 and 100.", "limit")
        chs = list(self.config.cardholders.values())
        if q:
            chs = [c for c in chs if c.full_name.lower().startswith(q.lower())
                   or c.email.lower().startswith(q.lower())]
        if status:
            if status not in ("active", "blocked"):
                return self._err("invalid_status", "Invalid status filter.", "status")
            chs = [c for c in chs if c.status == status]
        chs.sort(key=lambda c: c.cardholder_id)
        if starting_after:
            try:
                idx = next(i for i, c in enumerate(chs) if c.cardholder_id == starting_after)
            except StopIteration:
                idx = -1
            chs = chs[idx + 1:] if idx >= 0 else []
        total = len(chs)
        page = chs[:limit]
        has_more = len(chs) > limit
        return {
            "data": [{"cardholder_id": c.cardholder_id, "full_name": c.full_name,
                      "email": c.email, "status": c.status} for c in page],
            "has_more": has_more, "total": total,
            "url": "/v1/cardholders",
        }

    @tool
    def get_cardholder(self, cardholder_id: str) -> dict:
        """Return a cardholder with account summary.

        Args:
            cardholder_id: Cardholder id.

        Returns:
            Full cardholder plus account summaries.
        """
        ch = self.config.cardholders.get(cardholder_id)
        if ch is None:
            return self._err("cardholder_not_found", "Cardholder %s not found." % cardholder_id, "cardholder_id")
        accs = [a for a in self.config.accounts.values() if a.cardholder_id == cardholder_id]
        accs.sort(key=lambda a: a.card_account_id)
        return {
            "cardholder_id": ch.cardholder_id, "full_name": ch.full_name, "email": ch.email,
            "tax_id_masked": ch.tax_id_masked, "primary_address": ch.primary_address.model_dump(),
            "dob_masked": ch.dob_masked, "status": ch.status,
            "credit_bureau_id": ch.credit_bureau_id,
            "accounts": [{"card_account_id": a.card_account_id, "masked_pan": a.masked_pan,
                          "status": a.status, "current_balance_total_usd": a.current_balance.total}
                         for a in accs],
        }

    @tool
    def create_cardholder(self, full_name: str = None, email: str = None, tax_id_masked: str = None,
                          primary_address: dict = None, dob_masked: str = None,
                          customer_type: str = "individual") -> dict:
        """Onboard a new cardholder.

        Args:
            full_name: Full name.
            email: Valid email.
            tax_id_masked: Masked tax id.
            primary_address: Address dict.
            dob_masked: Masked DOB.
            customer_type: customer classification.

        Returns:
            cardholder_id.
        """
        for field, val in (("full_name", full_name), ("email", email), ("tax_id_masked", tax_id_masked),
                           ("primary_address", primary_address), ("dob_masked", dob_masked)):
            if not val:
                return self._err("missing_required_field", "%s is required." % field, field)
        if "@" not in email or "." not in email.split("@")[-1]:
            return self._err("invalid_email", "Invalid email address.", "email")
        if not isinstance(primary_address, dict) or not all(
                k in primary_address for k in ("street", "city", "state", "zip")):
            return self._err("invalid_primary_address",
                             "primary_address must include street, city, state, zip.", "primary_address")
        try:
            PrimaryAddress(**primary_address)
        except Exception:
            return self._err("invalid_primary_address", "Invalid primary_address.", "primary_address")
        cid = self._new_id("CH", "ch_seq")
        ch = Cardholder(
            cardholder_id=cid, full_name=full_name, email=email, tax_id_masked=tax_id_masked,
            primary_address=PrimaryAddress(**primary_address), dob_masked=dob_masked,
            status="active", credit_bureau_id="BUR-%04d" % (self.config.ch_seq % 10000),
            created_at=self._ts(),
        )
        self.config.cardholders[cid] = ch
        return {"cardholder_id": cid}

    @tool
    def create_credit_card_account(self, cardholder_id: str = None, credit_limit_usd: float = None,
                                   purchase_apr_bps: int = None, balance_transfer_apr_bps: int = None,
                                   cash_advance_apr_bps: int = None, penalty_apr_bps: int = None,
                                   grace_days: int = 25, billing_cycle_day: int = 15,
                                   overlimit_opt_in: bool = False) -> dict:
        """Open a new credit card account.

        Args:
            cardholder_id: Owning cardholder.
            credit_limit_usd: Credit limit.
            purchase_apr_bps: Purchase APR bps.
            balance_transfer_apr_bps: Balance-transfer APR bps.
            cash_advance_apr_bps: Cash-advance APR bps.
            penalty_apr_bps: Penalty APR bps.
            grace_days: Grace period days.
            billing_cycle_day: Cycle close day.
            overlimit_opt_in: Over-limit opt-in.

        Returns:
            New account summary.
        """
        if not cardholder_id or cardholder_id not in self.config.cardholders:
            return self._err("cardholder_not_found", "Cardholder %s not found." % cardholder_id, "cardholder_id")
        if credit_limit_usd is None or credit_limit_usd <= 0:
            return self._err("invalid_credit_limit", "credit_limit_usd must be positive.", "credit_limit_usd")
        if not 1 <= billing_cycle_day <= 28:
            return self._err("invalid_billing_cycle_day", "billing_cycle_day must be 1-28.", "billing_cycle_day")
        for field, v in (("purchase_apr_bps", purchase_apr_bps), ("balance_transfer_apr_bps", balance_transfer_apr_bps),
                         ("cash_advance_apr_bps", cash_advance_apr_bps), ("penalty_apr_bps", penalty_apr_bps)):
            if v is not None and v < 0:
                return self._err("invalid_apr", "%s must be non-negative." % field, field)
        if grace_days < 0:
            return self._err("invalid_grace_days", "grace_days must be non-negative.", "grace_days")
        aid = self._new_id("CA", "ca_seq")
        masked = "5413 **** **** %04d" % (self.config.ca_seq % 10000)
        aprs = Aprs(
            purchase_apr_bps=purchase_apr_bps if purchase_apr_bps is not None else 2299,
            balance_transfer_apr_bps=balance_transfer_apr_bps if balance_transfer_apr_bps is not None else 2499,
            cash_advance_apr_bps=cash_advance_apr_bps if cash_advance_apr_bps is not None else 2799,
            penalty_apr_bps=penalty_apr_bps if penalty_apr_bps is not None else 2999,
        )
        today = self._today()
        acc = CreditCardAccount(
            card_account_id=aid, cardholder_id=cardholder_id, masked_pan=masked,
            status="active", credit_limit_usd=credit_limit_usd, available_credit_usd=credit_limit_usd,
            overlimit_opt_in=overlimit_opt_in, grace_days=grace_days, billing_cycle_day=billing_cycle_day,
            open_date=today.isoformat(), aprs=aprs, created_at=self._ts(), updated_at=self._ts(),
        )
        self.config.accounts[aid] = acc
        # open first billing cycle
        ps = today.replace(day=billing_cycle_day)
        if ps > today:
            ps = _add_months(ps, -1)
        bc_id = self._new_id("BC", "bc_seq")
        bc = BillingCycle(
            billing_cycle_id=bc_id, card_account_id=aid,
            period_start=ps.isoformat(), period_end=ps.isoformat(),
            opening_balance=0.0, statement_date=self._today().isoformat(),
            payment_due_date=(self._today() + timedelta(days=grace_days)).isoformat(),
            status="open", created_at=self._ts(),
        )
        self.config.billing_cycles[bc_id] = bc
        return {
            "card_account_id": aid, "cardholder_id": cardholder_id, "status": "active",
            "credit_limit_usd": credit_limit_usd, "available_credit_usd": credit_limit_usd,
            "aprs": aprs.model_dump(),
        }

    @tool
    def list_credit_card_accounts(self, cardholder_id: Optional[str] = None, status: Optional[str] = None,
                                  delinquent_only: bool = False, limit: int = 25,
                                  starting_after: Optional[str] = None) -> dict:
        """List accounts with computed available credit and delinquency bucket.

        Args:
            cardholder_id: Filter by cardholder.
            status: Filter by status.
            delinquent_only: Only delinquent accounts.
            limit: Page size 1-100.
            starting_after: Cursor.

        Returns:
            Page of accounts.
        """
        if not 1 <= limit <= 100:
            return self._err("invalid_limit", "limit must be between 1 and 100.", "limit")
        if status is not None and status not in VALID_STATUSES:
            return self._err("invalid_status", "Invalid status filter.", "status")
        accs = list(self.config.accounts.values())
        if cardholder_id:
            accs = [a for a in accs if a.cardholder_id == cardholder_id]
        if status:
            accs = [a for a in accs if a.status == status]
        if delinquent_only:
            accs = [a for a in accs if a.delinquency_days > 0]
        accs.sort(key=lambda a: a.card_account_id)
        if starting_after:
            try:
                idx = next(i for i, a in enumerate(accs) if a.card_account_id == starting_after)
            except StopIteration:
                idx = -1
            accs = accs[idx + 1:] if idx >= 0 else []
        total = len(accs)
        page = accs[:limit]
        has_more = len(accs) > limit
        return {
            "data": [{"card_account_id": a.card_account_id, "cardholder_id": a.cardholder_id,
                      "masked_pan": a.masked_pan, "status": a.status,
                      "credit_limit_usd": a.credit_limit_usd,
                      "available_credit_usd": a.available_credit_usd,
                      "delinquency_bucket": a.delinquency_bucket,
                      "payment_due_date": a.payment_due_date,
                      "minimum_payment_due_usd": a.minimum_payment_due_usd} for a in page],
            "has_more": has_more, "total": total,
            "url": "/v1/credit_card_accounts",
        }

    @tool
    def get_credit_card_account(self, card_account_id: str) -> dict:
        """Full read-back of an account.

        Args:
            card_account_id: Account id.

        Returns:
            Full account object with claims, cycles, statements and the ordered
            list of the account's transaction ids under transaction_ids; resolve
            each id through get_card_transaction.
        """
        acc = self._acct(card_account_id)
        if acc is None:
            return self._err("card_account_not_found", "Card account %s not found." % card_account_id, "card_account_id")
        claims = [c for c in self.config.billing_error_claims.values() if c.card_account_id == card_account_id]
        unauth = [u for u in self.config.unauthorized_uses.values() if u.card_account_id == card_account_id]
        cycles = [bc for bc in self.config.billing_cycles.values() if bc.card_account_id == card_account_id]
        stmts = [s for s in self.config.statements.values() if s.card_account_id == card_account_id]
        txns = [t for t in self.config.transactions.values() if t.card_account_id == card_account_id]
        cycles.sort(key=lambda x: x.period_start)
        stmts.sort(key=lambda x: x.statement_date)
        txns.sort(key=lambda x: x.posting_date)
        return {
            "card_account_id": acc.card_account_id, "cardholder_id": acc.cardholder_id,
            "masked_pan": acc.masked_pan, "status": acc.status,
            "credit_limit_usd": acc.credit_limit_usd, "available_credit_usd": acc.available_credit_usd,
            "overlimit_opt_in": acc.overlimit_opt_in, "overlimit_active": acc.overlimit_active,
            "grace_days": acc.grace_days, "billing_cycle_day": acc.billing_cycle_day,
            "open_date": acc.open_date, "closed_date": acc.closed_date,
            "rewards_points_balance": acc.rewards_points_balance,
            "aprs": acc.aprs.model_dump(), "penalty_apr_applied": acc.penalty_apr_applied,
            "delinquency_days": acc.delinquency_days, "delinquency_bucket": acc.delinquency_bucket,
            "last_statement_period_end": acc.last_statement_period_end,
            "payment_due_date": acc.payment_due_date, "minimum_payment_due_usd": acc.minimum_payment_due_usd,
            "current_balance": acc.current_balance.model_dump(),
            "credit_bureau_reported": acc.credit_bureau_reported,
            "open_billing_error_claims": len([c for c in claims if c.status not in ("resolved", "closed")]),
            "open_unauthorized_reports": len([u for u in unauth if u.status != "resolved"]),
            "created_at": acc.created_at, "updated_at": acc.updated_at,
            "billing_error_claims": [c.model_dump() for c in claims],
            "unauthorized_uses": [u.model_dump() for u in unauth],
            "billing_cycles": [bc.model_dump() for bc in cycles],
            "statements": [s.model_dump() for s in stmts],
            "transaction_ids": [t.transaction_id for t in txns],
        }

    @tool
    def get_card_transaction(self, transaction_id: str = None) -> dict:
        """Read a posted card transaction record by its id.

        Args:
            transaction_id: Transaction id, e.g. one of the ids returned under
                transaction_ids by get_credit_card_account.

        Returns:
            The CardTransaction record for that id, or a card_transaction_not_found
            refusal.
        """
        txn = self.config.transactions.get(transaction_id)
        if txn is None:
            return self._err("card_transaction_not_found",
                             "Card transaction %s not found." % transaction_id, "transaction_id")
        return txn.model_dump()

    @tool
    def record_card_transaction(self, card_account_id: str = None, type: str = None, amount: float = None,
                                merchant_name: Optional[str] = None, merchant_mcc: Optional[str] = None,
                                channel: str = "in_store", transaction_date: Optional[str] = None,
                                posting_date: Optional[str] = None) -> dict:
        """Post a charge or credit to the open billing cycle.

        Args:
            card_account_id: Account id.
            type: purchase/cash_advance/balance_transfer/credit.
            amount: Positive amount.
            merchant_name: Merchant name.
            merchant_mcc: MCC.
            channel: Channel.
            transaction_date: Transaction date.
            posting_date: Posting date.

        Returns:
            Posted transaction.
        """
        acc = self._acct(card_account_id)
        if acc is None:
            return self._err("card_account_not_found", "Card account %s not found." % card_account_id, "card_account_id")
        if type not in ("purchase", "cash_advance", "balance_transfer", "credit"):
            return self._err("invalid_type", "Invalid transaction type: %s." % type, "type")
        if amount is None or amount <= 0:
            return self._err("invalid_amount", "amount must be positive.", "amount")
        if channel not in ("in_store", "online", "phone", "contactless", "recurring"):
            return self._err("invalid_channel", "Invalid channel.", "channel")
        if acc.status not in ("active", "restricted", "frozen"):
            return self._err("account_not_active",
                             "Card account %s is not active and cannot post transactions." % card_account_id,
                             "card_account_id")
        if merchant_name and merchant_mcc and merchant_mcc not in [m["name"] for m in MCC_CODES]:
            return self._err("invalid_mcc", "Invalid merchant MCC.", "merchant_mcc")
        try:
            txn_d = _d(transaction_date) if transaction_date else self._today()
            post_d = _d(posting_date) if posting_date else self._today()
        except ValueError:
            return self._err("invalid_date", "Invalid transaction or posting date.", "posting_date")
        bc = self._open_cycle(acc)
        if bc is None:
            return self._err("no_open_cycle", "Card account %s has no open billing cycle." % card_account_id,
                             "card_account_id")
        bucket = _bucket_for_type(type)
        if type == "purchase" and amount > acc.available_credit_usd and not acc.overlimit_opt_in:
            return self._err("insufficient_credit", "Insufficient available credit for purchase.", "amount")
        txn_id = self._new_id("TXN", "txn_seq")
        if type == "credit":
            self._apply_credit(acc, "purchase", amount)
        elif type == "purchase":
            acc.current_balance.purchases = _round(acc.current_balance.purchases + amount)
            acc.rewards_points_balance += int(amount)
        elif type == "cash_advance":
            acc.current_balance.cash_advances = _round(acc.current_balance.cash_advances + amount)
        elif type == "balance_transfer":
            acc.current_balance.balance_transfers = _round(acc.current_balance.balance_transfers + amount)
        self._recompute_total(acc, self._ts())
        txn = CardTransaction(
            transaction_id=txn_id, card_account_id=card_account_id, type=type, amount=amount,
            bucket=bucket, merchant_name=merchant_name, merchant_mcc=merchant_mcc, channel=channel,
            transaction_date=txn_d.isoformat(), posting_date=post_d.isoformat(),
            billing_cycle_id=bc.billing_cycle_id, status="posted", created_at=self._ts(),
        )
        self.config.transactions[txn_id] = txn
        # attach to cycle only if within period
        return txn.model_dump()

    @tool
    def record_payment(self, card_account_id: str = None, amount: float = None,
                       received_date: Optional[str] = None, source: str = "ach") -> dict:
        """Apply inbound payment per §1026.53.

        Args:
            card_account_id: Account id.
            amount: Payment amount.
            received_date: Date received.
            source: ach/check/wire.

        Returns:
            Payment application detail.
        """
        acc = self._acct(card_account_id)
        if acc is None:
            return self._err("card_account_not_found", "Card account %s not found." % card_account_id, "card_account_id")
        if amount is None or amount <= 0:
            return self._err("invalid_amount", "Payment amount must be positive.", "amount")
        if source not in ("ach", "check", "wire"):
            return self._err("invalid_source", "Invalid payment source.", "source")
        try:
            rcv = _d(received_date) if received_date else self._today()
        except ValueError:
            return self._err("invalid_date", "Invalid received date.", "received_date")
        if acc.status in ("charge_off_closed", "closed"):
            return self._err("account_closed", "Account is closed; cannot accept payments.", "card_account_id")
        pay_id = self._new_id("PAY", "pay_seq")
        buckets = [b for b in ("purchase", "balance_transfer", "cash_advance")
                   if acc.current_balance.__getattribute__(
                       {"purchase": "purchases", "balance_transfer": "balance_transfers",
                        "cash_advance": "cash_advances"}[b]) > 0]
        if not buckets:
            buckets = ["purchase"]
        # late fee assessment
        late_fee = False
        if acc.payment_due_date and rcv > _d(acc.payment_due_date):
            # prior minimum balance unpaid
            late_fee = True
            was_due_delinquent = self._is_still_due(acc)
            self._post_late_fee(acc, pay_id, rcv)
        # min portion to lowest APR first
        low_aprs = self._sorted_buckets_by_apr(acc, buckets, ascending=True)
        min_attr = {"purchase": "purchases", "balance_transfer": "balance_transfers",
                    "cash_advance": "cash_advances"}
        remaining = amount
        min_target = low_aprs[0] if low_aprs else "purchase"
        # apply min portion = min(remaining, min_payment_due, balance of lowest bucket)
        min_portion = min(remaining, acc.minimum_payment_due_usd)
        cur = acc.current_balance.__getattribute__(min_attr[min_target])
        take = min(min_portion, cur)
        acc.current_balance.__setattr__(min_attr[min_target], _round(cur - take))
        remaining = _round(remaining - take)
        excess_order = self._sorted_buckets_by_apr(acc, buckets, ascending=False)
        excess_applied = []
        for b in excess_order:
            if remaining <= 0:
                break
            a = min_attr[b]
            cur = acc.current_balance.__getattribute__(a)
            take = min(remaining, cur)
            acc.current_balance.__setattr__(a, _round(cur - take))
            remaining = _round(remaining - take)
            if take > 0:
                excess_applied.append(b)
        self._recompute_total(acc, self._ts())
        acc.minimum_payment_due_usd = _round(max(0, acc.minimum_payment_due_usd - amount))
        if acc.minimum_payment_due_usd <= 0:
            acc.payment_due_date = None
        self._refresh_delinq(acc, self._ts())
        self._refresh_status(acc, self._ts())
        pay = Payment(
            payment_id=pay_id, card_account_id=card_account_id, amount=amount,
            received_date=rcv.isoformat(), credited_date=rcv.isoformat(),
            min_applied_to=min_target, excess_applied_to=excess_applied,
            late_fee_assessed=late_fee, status="applied", source=source,
        )
        self.config.payments[pay_id] = pay
        return pay.model_dump()

    def _is_still_due(self, acc: CreditCardAccount) -> bool:
        return acc.payment_due_date is not None and acc.minimum_payment_due_usd > 0

    def _post_late_fee(self, acc: CreditCardAccount, ref_id: str, assessed_d: date) -> FeeAssessment:
        # count existing late fees to determine first vs subsequent
        late_fees = [f for f in self.config.fees.values()
                     if f.card_account_id == acc.card_account_id and f.fee_type == "late"]
        cap = self.config.bank_profile.late_fee_first_usd if not late_fees \
            else self.config.bank_profile.late_fee_subsequent_usd
        fee_id = self._new_id("FEE", "fee_seq")
        bc = self._open_cycle(acc)
        fee = FeeAssessment(
            fee_id=fee_id, card_account_id=acc.card_account_id, fee_type="late",
            amount=cap, billing_cycle_id=bc.billing_cycle_id if bc else None,
            assessed_date=assessed_d.isoformat(), overlimit_required_opt_in=False,
            disputed=False, status="posted",
        )
        self.config.fees[fee_id] = fee
        acc.current_balance.fees = _round(acc.current_balance.fees + cap)
        self._recompute_total(acc, self._ts())
        # record fee transaction
        txn_id = self._new_id("TXN", "txn_seq")
        txn = CardTransaction(
            transaction_id=txn_id, card_account_id=acc.card_account_id, type="fee", amount=cap,
            bucket="purchase", channel="in_store", transaction_date=assessed_d.isoformat(),
            posting_date=assessed_d.isoformat(), billing_cycle_id=bc.billing_cycle_id if bc else None,
            status="posted", created_at=self._ts(),
        )
        self.config.transactions[txn_id] = txn
        return fee

    @tool
    def compute_finance_charge(self, card_account_id: str = None, billing_cycle_id: str = None,
                               as_of: Optional[str] = None) -> dict:
        """Dry-run finance charge computation per bucket.

        Args:
            card_account_id: Account id.
            billing_cycle_id: Billing cycle id.
            as_of: Compute as of this date.

        Returns:
            Per-bucket finance charge breakdown.
        """
        acc = self._acct(card_account_id)
        if acc is None:
            return self._err("card_account_not_found", "Card account %s not found." % card_account_id, "card_account_id")
        bc = self.config.billing_cycles.get(billing_cycle_id)
        if bc is None or bc.card_account_id != card_account_id:
            return self._err("billing_cycle_not_found", "Billing cycle %s not found." % billing_cycle_id, "billing_cycle_id")
        try:
            asof = _d(as_of) if as_of else self._today()
        except ValueError:
            return self._err("invalid_date", "Invalid as_of date.", "as_of")
        results = self._compute_finance_charge_snapshot(acc, bc, asof)
        return {"billing_cycle_id": billing_cycle_id, "as_of": asof.isoformat(),
                "finance_charges": results}

    @tool
    def close_billing_cycle(self, card_account_id: str = None, period_end: str = None) -> dict:
        """Close the open billing cycle, compute finance charges and minimum payment, write the statement.

        Args:
            card_account_id: Account id.
            period_end: End date of cycle.

        Returns:
            Cycle close result with statement id and new cycle.
        """
        acc = self._acct(card_account_id)
        if acc is None:
            return self._err("card_account_not_found", "Card account %s not found." % card_account_id, "card_account_id")
        if acc.status in ("charge_off_closed", "closed"):
            return self._err("account_closed", "Account is closed; cannot close a billing cycle.", "card_account_id")
        try:
            pend = _d(period_end)
        except ValueError:
            return self._err("invalid_period_end", "Invalid period_end date.", "period_end")
        bc = self._open_cycle(acc)
        if bc is None:
            return self._err("no_open_cycle", "Card account %s has no open billing cycle." % card_account_id, "card_account_id")
        # G2: refuse if open claim/unauth disputes a txn in this cycle
        cycle_txns = [t for t in self.config.transactions.values()
                      if t.billing_cycle_id == bc.billing_cycle_id]
        cycle_txn_ids = {t.transaction_id for t in cycle_txns}
        for c in self._open_claims(acc):
            if c.disputed_transaction_id and c.disputed_transaction_id in cycle_txn_ids:
                return self._err("account_restricted",
                                 "Card account %s is restricted by an open billing-error claim and cannot be closed (§1026.13(d)(2))." % card_account_id,
                                 "card_account_id")
        for u in self._open_unauth(acc):
            if any(t in cycle_txn_ids for t in u.disputed_transaction_ids):
                return self._err("account_restricted",
                                 "Card account %s is restricted by an open unauthorized report and cannot be closed (§1026.13(d)(2))." % card_account_id,
                                 "card_account_id")
        if pend < _d(bc.period_start):
            return self._err("invalid_period_end", "period_end before cycle start.", "period_end")
        # finance charges
        fc_results = self._compute_finance_charge_snapshot(acc, bc, pend)
        total_fc = _round(sum(f["amount"] for f in fc_results))
        acc.current_balance.finance_charges = _round(acc.current_balance.finance_charges + total_fc)
        self._recompute_total(acc)
        bc.finance_charges = total_fc
        # aggregate transactions
        purchases = _round(sum(t.amount for t in cycle_txns if t.type == "purchase"))
        cash_adv = _round(sum(t.amount for t in cycle_txns if t.type == "cash_advance"))
        bal_tr = _round(sum(t.amount for t in cycle_txns if t.type == "balance_transfer"))
        payments = _round(sum(t.amount for t in cycle_txns if t.type in ("payment", "credit")))
        bc.purchases = purchases
        bc.cash_advances = cash_adv
        bc.balance_transfers = bal_tr
        # fees in cycle
        cycle_fees = _round(sum(f.amount for f in self.config.fees.values()
                                if f.card_account_id == card_account_id and f.billing_cycle_id == bc.billing_cycle_id))
        bc.fees = cycle_fees
        closing = _round(acc.current_balance.total)
        bc.closing_balance = closing
        bc.period_end = pend.isoformat()
        bc.statement_date = pend.isoformat()
        due = pend + timedelta(days=acc.grace_days)
        bc.payment_due_date = due.isoformat()
        # minimum payment
        new_bal = closing
        min_pay = max(self.config.bank_profile.min_payment_floor_usd,
                      self.config.bank_profile.min_payment_percent * new_bal + total_fc + cycle_fees)
        min_pay = min(min_pay, new_bal + total_fc)
        min_pay = _round(min_pay)
        bc.minimum_payment_due = min_pay
        acc.minimum_payment_due_usd = min_pay
        acc.payment_due_date = due.isoformat()
        acc.last_statement_period_end = pend.isoformat()
        # grace
        bc.grace_available = acc.current_balance.purchases <= 0 and acc.current_balance.total == 0
        bc.status = "closed"
        acc.delinquency_days = 0
        acc.delinquency_bucket = "current"
        acc.penalty_apr_applied = False
        # write statement
        st_id = self._new_id("ST", "st_seq")
        ddd = self._delivery_due_date(due.isoformat())
        aprs_table = AprsTable(purchase_apr_bps=acc.aprs.purchase_apr_bps,
                               balance_transfer_apr_bps=acc.aprs.balance_transfer_apr_bps,
                               cash_advance_apr_bps=acc.aprs.cash_advance_apr_bps)
        # long-term warning: numeric roughly
        m_rate = 0.18 / 12
        months = 0
        bal = closing
        m = min_pay if min_pay > 0 else 35
        while bal > 0 and months < 720:
            bal = bal * (1 + m_rate) - m
            months += 1
            if bal <= 0:
                break
            if months % 6 == 0:
                bal = max(bal, 0)
        st = PeriodicStatement(
            statement_id=st_id, billing_cycle_id=bc.billing_cycle_id, card_account_id=card_account_id,
            statement_date=pend.isoformat(), delivery_due_date=ddd.isoformat(), payment_due_date=due.isoformat(),
            previous_balance=_round(bc.opening_balance),
            new_balance=closing, listing_transactions=True,
            minimum_payment_warning=MinPaymentWarning(short_term_min_warning=True,
                                                      long_term_payoff_months=min(months, 720),
                                                      total_repayment_usd=_round(m * months if months > 0 else 0)),
            aprs_table=aprs_table, status="generated", delivered_date=None,
        )
        self.config.statements[st_id] = st
        bc.status = "statement_generated"
        # open next cycle
        nxt_start = pend + timedelta(days=1)
        nxt_id = self._new_id("BC", "bc_seq")
        nxt_end = _add_months(pend, 1)
        nxt_end = nxt_end.replace(day=acc.billing_cycle_day)
        nxt = BillingCycle(
            billing_cycle_id=nxt_id, card_account_id=card_account_id, period_start=nxt_start.isoformat(),
            period_end=nxt_end.isoformat(), opening_balance=closing,
            statement_date=self._today().isoformat(),
            payment_due_date=(self._today() + timedelta(days=acc.grace_days)).isoformat(),
            status="open", created_at=self._ts(),
        )
        self.config.billing_cycles[nxt_id] = nxt
        acc.updated_at = self._ts()
        return {
            "billing_cycle_id": bc.billing_cycle_id, "statement_id": st_id,
            "period_start": bc.period_start, "period_end": bc.period_end,
            "statement_date": bc.statement_date, "payment_due_date": bc.payment_due_date,
            "minimum_payment_due": bc.minimum_payment_due, "closing_balance": closing,
            "grace_available": bc.grace_available, "new_cycle_id": nxt_id,
        }

    @tool
    def send_periodic_statement(self, statement_id: str = None) -> dict:
        """Mark a statement as delivered, enforcing the 21-day lead time.

        Args:
            statement_id: Statement id.

        Returns:
            Delivered statement.
        """
        st = self.config.statements.get(statement_id)
        if st is None:
            return self._err("statement_not_found", "Statement %s not found." % statement_id, "statement_id")
        if st.delivered_date is not None:
            return self._err("already_delivered", "Statement %s already delivered." % statement_id, "statement_id")
        today = self._today()
        lead_date = self._delivery_due_date(st.payment_due_date)
        if today < lead_date:
            return self._err("statement_too_early",
                             "Statement %s cannot be delivered before its 21-day lead window (§1026.7(b)(2))." % statement_id,
                             "statement_id")
        st.delivered_date = today.isoformat()
        st.status = "delivered"
        return {
            "statement_id": st.statement_id, "card_account_id": st.card_account_id,
            "statement_date": st.statement_date, "delivery_due_date": st.delivery_due_date,
            "payment_due_date": st.payment_due_date, "delivered_date": st.delivered_date,
            "status": st.status,
        }

    @tool
    def get_periodic_statement(self, statement_id: str = None) -> dict:
        """Full read of a PeriodicStatement.

        Args:
            statement_id: Statement id.

        Returns:
            Full statement with transaction listing.
        """
        st = self.config.statements.get(statement_id)
        if st is None:
            return self._err("statement_not_found", "Statement %s not found." % statement_id, "statement_id")
        txns = [t for t in self.config.transactions.values()
                if t.billing_cycle_id == st.billing_cycle_id]
        out = st.model_dump()
        out["transactions"] = [t.model_dump() for t in txns]
        return out

    @tool
    def list_periodic_statements(self, card_account_id: Optional[str] = None, status: Optional[str] = None,
                                 period_end_before: Optional[str] = None, limit: int = 25) -> dict:
        """List statements for furnishing/audit.

        Args:
            card_account_id: Filter by account.
            status: Filter by status.
            period_end_before: Only statements with period end before this date.
            limit: Page size.

        Returns:
            Page of statements.
        """
        if not 1 <= limit <= 100:
            return self._err("invalid_limit", "limit must be between 1 and 100.", "limit")
        if status is not None and status not in ("generated", "delivered"):
            return self._err("invalid_status", "Invalid status filter.", "status")
        sts = list(self.config.statements.values())
        if card_account_id:
            sts = [s for s in sts if s.card_account_id == card_account_id]
        if status:
            sts = [s for s in sts if s.status == status]
        if period_end_before:
            try:
                peb = _d(period_end_before)
                sts = [s for s in sts if _d(s.statement_date) < peb]
            except ValueError:
                return self._err("invalid_date", "Invalid period_end_before date.", "period_end_before")
        sts.sort(key=lambda s: s.statement_date)
        total = len(sts)
        page = sts[:limit]
        return {
            "data": [{"statement_id": s.statement_id, "card_account_id": s.card_account_id,
                      "statement_date": s.statement_date, "payment_due_date": s.payment_due_date,
                      "delivered_date": s.delivered_date, "status": s.status} for s in page],
            "has_more": len(sts) > limit, "total": total,
        }

    @tool
    def post_fee(self, card_account_id: str = None, fee_type: str = None, amount: Optional[float] = None,
                 billing_cycle_id: Optional[str] = None) -> dict:
        """Post a §1026.52-capped fee.

        Args:
            card_account_id: Account id.
            fee_type: late/overlimit/returned_payment/balance_transfer/annual.
            amount: Requested amount (capped).
            billing_cycle_id: Cycle.

        Returns:
            The capped FeeAssessment.
        """
        acc = self._acct(card_account_id)
        if acc is None:
            return self._err("card_account_not_found", "Card account %s not found." % card_account_id, "card_account_id")
        if fee_type not in ("late", "overlimit", "returned_payment", "balance_transfer", "annual"):
            return self._err("invalid_fee_type", "Invalid fee type.", "fee_type")
        if amount is not None and amount < 0:
            return self._err("invalid_amount", "amount must be non-negative.", "amount")
        if fee_type == "inactivity_fee":
            return self._err("inactivity_fee_not_allowed", "Inactivity fees are prohibited under §1026.52.", "fee_type")
        if fee_type == "late":
            if self._open_claims(acc):
                return self._err("account_restricted",
                                 "Card account %s is restricted by an open billing-error claim and cannot be assessed a late fee on the disputed amount (§1026.13(d)(2))." % card_account_id,
                                 "card_account_id")
            late_fees = [f for f in self.config.fees.values()
                         if f.card_account_id == card_account_id and f.fee_type == "late"]
            cap = self.config.bank_profile.late_fee_first_usd if not late_fees \
                else self.config.bank_profile.late_fee_subsequent_usd
        elif fee_type == "overlimit":
            if not acc.overlimit_opt_in:
                return self._err("overlimit_opt_in_required",
                                 "Over-limit fee requires opting in (§1026.52(b)(2)).", "fee_type")
            if self._open_claims(acc):
                return self._err("account_restricted",
                                 "Card account %s is restricted by an open billing-error claim and cannot be assessed an over-limit fee on the disputed amount (§1026.13(d)(2))." % card_account_id,
                                 "card_account_id")
            bc = self._open_cycle(acc)
            cyc = bc.billing_cycle_id if bc else None
            cyc_ol = [f for f in self.config.fees.values()
                      if f.card_account_id == card_account_id and f.fee_type == "overlimit"
                      and f.billing_cycle_id == cyc]
            if cyc_ol:
                return self._err("overlimit_fee_once_per_cycle",
                                 "Over-limit fee already assessed once this cycle (§1026.52).", "fee_type")
            cap = self.config.bank_profile.overlimit_fee_usd
            acc.overlimit_active = True
        elif fee_type == "returned_payment":
            cap = self.config.bank_profile.returned_payment_fee_usd
        elif fee_type == "balance_transfer":
            cap = 5.0
        else:  # annual
            cap = 95.0
        final_amount = _round(min(amount if amount is not None else cap, cap))
        fee_id = self._new_id("FEE", "fee_seq")
        bc = self._open_cycle(acc)
        cyc = bc.billing_cycle_id if bc else billing_cycle_id if billing_cycle_id else (bc.billing_cycle_id if bc else None)
        fee = FeeAssessment(
            fee_id=fee_id, card_account_id=card_account_id, fee_type=fee_type, amount=final_amount,
            billing_cycle_id=cyc, assessed_date=self._today().isoformat(),
            overlimit_required_opt_in=(fee_type == "overlimit"), disputed=False, status="posted",
        )
        self.config.fees[fee_id] = fee
        acc.current_balance.fees = _round(acc.current_balance.fees + final_amount)
        self._recompute_total(acc, self._ts())
        txn_id = self._new_id("TXN", "txn_seq")
        txn = CardTransaction(
            transaction_id=txn_id, card_account_id=card_account_id, type="fee", amount=final_amount,
            bucket="purchase", channel="in_store", transaction_date=self._today().isoformat(),
            posting_date=self._today().isoformat(), billing_cycle_id=cyc, status="posted",
            created_at=self._ts(),
        )
        self.config.transactions[txn_id] = txn
        return fee.model_dump()

    @tool
    def set_overlimit_opt_in(self, card_account_id: str = None, opt_in: bool = None) -> dict:
        """Toggle the §1026.52(b)(2) over-limit election.

        Args:
            card_account_id: Account id.
            opt_in: True to opt in.

        Returns:
            Updated opt-in state.
        """
        acc = self._acct(card_account_id)
        if acc is None:
            return self._err("card_account_not_found", "Card account %s not found." % card_account_id, "card_account_id")
        acc.overlimit_opt_in = bool(opt_in)
        if not opt_in:
            acc.overlimit_active = False
        acc.updated_at = self._ts()
        return {"card_account_id": card_account_id, "overlimit_opt_in": acc.overlimit_opt_in}

    @tool
    def change_apr(self, card_account_id: str = None, bucket: str = None, new_apr_bps: int = None,
                   change_type: str = None, effective_date: Optional[str] = None) -> dict:
        """Change the APR for a bucket, enforcing §1026.55 gating and 45-day notice.

        Args:
            card_account_id: Account id.
            bucket: purchase/balance_transfer/cash_advance.
            new_apr_bps: New APR in bps.
            change_type: change type.
            effective_date: Effective date.

        Returns:
            RateChange record.
        """
        acc = self._acct(card_account_id)
        if acc is None:
            return self._err("card_account_not_found", "Card account %s not found." % card_account_id, "card_account_id")
        if bucket not in ("purchase", "balance_transfer", "cash_advance"):
            return self._err("invalid_bucket", "Invalid APR bucket.", "bucket")
        if new_apr_bps is None or new_apr_bps < 0:
            return self._err("invalid_apr", "new_apr_bps must be non-negative.", "new_apr_bps")
        if change_type not in ("index_based", "promotion_expiry", "penalty_after_60_days",
                               "workout_agreement", "limited_10_day"):
            return self._err("invalid_change_type", "Invalid change type.", "change_type")
        try:
            eff = _d(effective_date) if effective_date else self._today() + timedelta(days=45)
        except ValueError:
            return self._err("invalid_date", "Invalid effective_date.", "effective_date")
        old_apr = getattr(acc.aprs, _apr_key(bucket))
        increase = new_apr_bps > old_apr
        within_12mo = (eff - _d(acc.open_date)).days < 366
        allowed_existing = change_type in ("index_based", "promotion_expiry", "penalty_after_60_days",
                                           "workout_agreement")
        applies_existing = increase and (allowed_existing if within_12mo else True)
        if increase and within_12mo and not allowed_existing:
            return self._err("apr_increase_blocked_12_months",
                             "APR on existing balances cannot increase within the first 12 months (§1026.55(b)).",
                             "new_apr_bps")
        # 45-day notice
        notice_required = True
        notice_due = eff - timedelta(days=self.config.bank_profile.rate_increase_notice_days)
        if change_type == "limited_10_day":
            notice_required = False
            notice_due = None
        if notice_required and self._today() > notice_due:
            return self._err("notice_too_soon",
                             "Effective date too soon; 45-day advance notice cannot be issued (§1026.9(c)(2)).",
                             "effective_date")
        rc_id = self._new_id("RC", "rc_seq")
        rc = RateChange(
            rate_change_id=rc_id, card_account_id=card_account_id, bucket=bucket,
            old_apr_bps=old_apr, new_apr_bps=new_apr_bps, change_type=change_type,
            notice_required=notice_required, notice_due_date=notice_due.isoformat() if notice_due else None,
            effective_date=eff.isoformat(), applies_to_existing_balance=applies_existing,
            applies_to_new_transactions=True,
            status="noticed" if notice_required else "effective",
        )
        self.config.rate_changes[rc_id] = rc
        # apply to new transactions immediately; existing only if permitted
        if applies_existing or not increase:
            setattr(acc.aprs, _apr_key(bucket), new_apr_bps)
            rc.status = "effective"
        acc.updated_at = self._ts()
        return rc.model_dump()

    @tool
    def open_billing_error_claim(self, card_account_id: str = None, disputed_transaction_id: Optional[str] = None,
                                 error_type: str = None, reported_amount: float = None,
                                 received_date: Optional[str] = None) -> dict:
        """Open a §1026.13 billing-error dispute and restrict collection.

        Args:
            card_account_id: Account id.
            disputed_transaction_id: Transaction under dispute.
            error_type: §1026.13(a)(1) code.
            reported_amount: Disputed amount.
            received_date: Date received.

        Returns:
            The open claim.
        """
        acc = self._acct(card_account_id)
        if acc is None:
            return self._err("card_account_not_found", "Card account %s not found." % card_account_id, "card_account_id")
        valid_types = ["1_extraneous_charge", "2_incorrect_amount", "3_incorrectly_identified",
                       "4_computational_error", "5_payment_not_credited", "6_credit_not_posted",
                       "7_documentation_request"]
        if error_type not in valid_types:
            return self._err("invalid_error_type", "Invalid billing-error type.", "error_type")
        if reported_amount is None or reported_amount <= 0:
            return self._err("invalid_amount", "reported_amount must be positive.", "reported_amount")
        if disputed_transaction_id and disputed_transaction_id not in self.config.transactions:
            return self._err("transaction_not_found", "Disputed transaction not found.", "disputed_transaction_id")
        if received_date is not None and received_date.strip() == "":
            return self._err("invalid_date", "Invalid received_date.", "received_date")
        try:
            rcv = _d(received_date) if received_date else self._today()
        except ValueError:
            return self._err("invalid_date", "Invalid received_date.", "received_date")
        # 60-day eligibility from last statement
        eligible = True
        if acc.last_statement_period_end:
            last_stmt = _d(acc.last_statement_period_end)
            if (rcv - last_stmt).days > self.config.bank_profile.billing_error_notice_days:
                eligible = False
                return self._err("billing_error_notice_too_late",
                                 "Billing-error notice received outside the 60-day window (§1026.13(b)(1)).",
                                 "received_date")
        clm_id = self._new_id("CLM", "clm_seq")
        ack_due = rcv + timedelta(days=self.config.bank_profile.billing_error_ack_days)
        res_due = _add_months(rcv, self.config.bank_profile.billing_error_resolution_cycles)
        if (res_due - rcv).days > self.config.bank_profile.billing_error_resolution_max_days:
            res_due = rcv + timedelta(days=self.config.bank_profile.billing_error_resolution_max_days)
        claim = BillingErrorClaim(
            claim_id=clm_id, card_account_id=card_account_id,
            disputed_transaction_id=disputed_transaction_id, error_type=error_type,
            reported_amount=reported_amount, received_date=rcv.isoformat(), notice_eligibility=eligible,
            ack_due_date=ack_due.isoformat(), resolution_due_date=res_due.isoformat(),
            account_restricted_during_investigation=True, status="received",
        )
        self.config.billing_error_claims[clm_id] = claim
        if disputed_transaction_id and disputed_transaction_id in self.config.transactions:
            self.config.transactions[disputed_transaction_id].claimed_by_regz = clm_id
        acc.status = "restricted"
        acc.updated_at = self._ts()
        return {"claim_id": claim.claim_id, "card_account_id": claim.card_account_id,
                "error_type": claim.error_type, "reported_amount": claim.reported_amount,
                "received_date": claim.received_date, "notice_eligibility": claim.notice_eligibility,
                "ack_due_date": claim.ack_due_date, "resolution_due_date": claim.resolution_due_date,
                "status": claim.status}

    @tool
    def acknowledge_billing_error_claim(self, claim_id: str = None) -> dict:
        """Record the 30-day acknowledgement.

        Args:
            claim_id: Claim id.

        Returns:
            Acknowledged claim.
        """
        claim = self.config.billing_error_claims.get(claim_id)
        if claim is None:
            return self._err("claim_not_found", "Billing-error claim %s not found." % claim_id, "claim_id")
        if claim.status not in ("received", "acknowledged"):
            return self._err("invalid_status", "Claim already resolved.", "claim_id")
        if claim.ack_date is None:
            claim.ack_date = self._today().isoformat()
        if claim.status == "received":
            claim.status = "acknowledged"
        return {"claim_id": claim.claim_id, "status": claim.status, "ack_date": claim.ack_date,
                "ack_due_date": claim.ack_due_date}

    @tool
    def resolve_billing_error_claim(self, claim_id: str = None, resolution: str = None,
                                    explanation_ref: Optional[str] = None) -> dict:
        """Resolve a billing-error claim, posting correction as needed.

        Args:
            claim_id: Claim id.
            resolution: corrected/charging_error/no_error/different_error/investigation_terminated.
            explanation_ref: Explanation reference.

        Returns:
            Resolved claim.
        """
        claim = self.config.billing_error_claims.get(claim_id)
        if claim is None:
            return self._err("claim_not_found", "Billing-error claim %s not found." % claim_id, "claim_id")
        valid = ("corrected", "charging_error", "no_error", "different_error", "investigation_terminated")
        if resolution not in valid:
            return self._err("invalid_resolution", "Invalid resolution code.", "resolution")
        if claim.status in ("resolved", "closed"):
            return self._err("already_resolved", "Claim already resolved.", "claim_id")
        acc = self._acct(claim.card_account_id)
        today = self._today()
        # correction post as credit transaction
        if resolution == "corrected":
            txn_id = self._new_id("TXN", "txn_seq")
            txn = CardTransaction(
                transaction_id=txn_id, card_account_id=claim.card_account_id, type="credit",
                amount=claim.reported_amount, bucket="purchase", channel="online",
                transaction_date=today.isoformat(), posting_date=today.isoformat(),
                billing_cycle_id=acc and self._open_cycle(acc) and self._open_cycle(acc).billing_cycle_id or None,
                status="posted", created_at=self._ts(),
            )
            self.config.transactions[txn_id] = txn
            self._apply_credit(acc, "purchase", claim.reported_amount)
        # provisional credit whether or not correction missed, per §1026.13(e) when credit due
        res_due = _d(claim.resolution_due_date)
        if resolution == "corrected" and today > res_due:
            claim.provisional_credit_amount = claim.reported_amount
            claim.provisional_credit_date = today.isoformat()
            claim.status = "provisional_credit_issued"
        claim.resolution = resolution
        claim.resolution_date = today.isoformat()
        claim.account_restricted_during_investigation = False
        claim.status = "resolved"
        # clear restriction if no other open claims
        if acc:
            self._refresh_status(acc, self._ts())
        return {"claim_id": claim.claim_id, "resolution": claim.resolution,
                "resolution_date": claim.resolution_date,
                "provisional_credit_amount": claim.provisional_credit_amount,
                "status": claim.status}

    @tool
    def report_unauthorized_use(self, card_account_id: str = None, disputed_transaction_ids: list = None,
                                report_date: Optional[str] = None) -> dict:
        """Open a §1026.12(b)(3) unauthorized-use claim.

        Args:
            card_account_id: Account id.
            disputed_transaction_ids: Transactions under dispute.
            report_date: Date reported.

        Returns:
            The unauthorized-use claim.
        """
        acc = self._acct(card_account_id)
        if acc is None:
            return self._err("card_account_not_found", "Card account %s not found." % card_account_id, "card_account_id")
        if not disputed_transaction_ids:
            return self._err("invalid_transactions", "disputed_transaction_ids is required.", "disputed_transaction_ids")
        for t in disputed_transaction_ids:
            if t not in self.config.transactions:
                return self._err("transaction_not_found", "Disputed transaction %s not found." % t, "disputed_transaction_ids")
        try:
            rpt = _d(report_date) if report_date else self._today()
        except ValueError:
            return self._err("invalid_date", "Invalid report_date.", "report_date")
        within = True
        if acc.last_statement_period_end:
            last_stmt = _d(acc.last_statement_period_end)
            if (rpt - last_stmt).days > self.config.bank_profile.unauthorized_report_days:
                within = False
                return self._err("unauthorized_report_too_late",
                                 "Unauthorized-use report received outside the 60-day window (§1026.12(b)(3)).",
                                 "report_date")
        uid = self._new_id("UNAUTH", "unauth_seq")
        disputed_amt = _round(sum(self.config.transactions[t].amount for t in disputed_transaction_ids))
        liable = 0.0 if within else self.config.bank_profile.unauthorized_liability_cap_usd
        inv_due = _add_months(rpt, 1)
        u = UnauthorizedUse(
            unauthorized_id=uid, card_account_id=card_account_id, report_date=rpt.isoformat(),
            within_60_days=within, disputed_transaction_ids=list(disputed_transaction_ids),
            disputed_amount=disputed_amt, cardholder_liable_usd=liable,
            investigation_due_date=inv_due.isoformat(), resolution="under_investigation",
            status="reported",
        )
        self.config.unauthorized_uses[uid] = u
        for t in disputed_transaction_ids:
            self.config.transactions[t].claimed_by_regz = uid
        acc.status = "restricted"
        acc.updated_at = self._ts()
        return u.model_dump()

    @tool
    def resolve_unauthorized_use(self, unauthorized_id: str = None, resolution: str = None) -> dict:
        """Resolve an unauthorized-use claim.

        Args:
            unauthorized_id: Unauthorized-use id.
            resolution: fraud_waived/cardholder_liable.

        Returns:
            Resolved claim.
        """
        u = self.config.unauthorized_uses.get(unauthorized_id)
        if u is None:
            return self._err("unauthorized_not_found", "Unauthorized-use %s not found." % unauthorized_id, "unauthorized_id")
        if resolution not in ("fraud_waived", "cardholder_liable"):
            return self._err("invalid_resolution", "Invalid resolution code.", "resolution")
        if u.status == "resolved":
            return self._err("already_resolved", "Claim already resolved.", "unauthorized_id")
        acc = self._acct(u.card_account_id)
        today = self._today()
        if resolution == "fraud_waived":
            txn_id = self._new_id("TXN", "txn_seq")
            txn = CardTransaction(
                transaction_id=txn_id, card_account_id=u.card_account_id, type="credit",
                amount=u.disputed_amount, bucket="purchase", channel="online",
                transaction_date=today.isoformat(), posting_date=today.isoformat(),
                billing_cycle_id=None, status="posted", created_at=self._ts(),
            )
            self.config.transactions[txn_id] = txn
            if acc:
                self._apply_credit(acc, "purchase", u.disputed_amount)
            u.cardholder_liable_usd = 0.0
        u.resolution = resolution
        u.resolution_date = today.isoformat()
        u.status = "resolved"
        if acc:
            self._refresh_status(acc, self._ts())
        return {"unauthorized_id": u.unauthorized_id, "resolution": u.resolution,
                "resolution_date": u.resolution_date, "status": u.status}

    # ------------------------------------------------------------------ deadlines & compliance

    def _deadline(self, kind, subject_type, subject_id, basis, due, consequence, regulation, seq):
        asof = self._today()
        days = (due - asof).days
        status = "completed" if days < -1 and subject_type == "periodic_statement" and kind == "statement_delivery" \
            else ("overdue" if days < 0 else "open")
        return {
            "deadline_id": "DL-%08d" % seq, "kind": kind, "subject_type": subject_type,
            "subject_id": subject_id, "basis_date": basis.isoformat(), "due_date": due.isoformat(),
            "days_remaining": days, "status": status, "consequence": consequence, "regulation": regulation,
        }

    def _derive_deadlines(self, as_of: date, include_overdue: bool):
        data = []
        today = as_of
        seq = self.config.dl_seq
        for acc in self.config.accounts.values():
            # payment due
            if acc.payment_due_date:
                seq += 1
                due = _d(acc.payment_due_date)
                dl = self._deadline("payment_due", "credit_card_account", acc.card_account_id,
                                    due - timedelta(days=acc.grace_days), due,
                                    "Minimum payment of $%.2f must be paid by due date." % acc.minimum_payment_due_usd,
                                    "Reg Z §1026.7", seq)
                data.append(dl)
            # charge off
            if acc.delinquency_days > 0:
                seq += 1
                due = today + timedelta(days=max(0, self.config.bank_profile.charge_off_days - acc.delinquency_days))
                dl = self._deadline("charge_off", "credit_card_account", acc.card_account_id,
                                    today, due, "Account will be charged off at 180 days delinquency.",
                                    "FAIR / 180-day", seq)
                data.append(dl)
            # credit bureau report
            if not acc.credit_bureau_reported and acc.delinquency_days >= 60:
                seq += 1
                dl = self._deadline("credit_bureau_report", "credit_card_account", acc.card_account_id,
                                    today, today, "Report current status (no delinquency before 60 days).",
                                    "Reg Z §1026.57", seq)
                data.append(dl)
        # statements
        for st in self.config.statements.values():
            if st.status == "generated" and st.delivered_date is None:
                seq += 1
                due = _d(st.delivery_due_date)
                dl = self._deadline("statement_delivery", "periodic_statement", st.statement_id,
                                    _d(st.statement_date), due,
                                    "Statement must be delivered at least 21 days before due date.",
                                    "Reg Z §1026.7(b)(2)", seq)
                data.append(dl)
        # claims
        for c in self.config.billing_error_claims.values():
            if c.status in ("resolved", "closed"):
                continue
            seq += 1
            ack_due = _d(c.ack_due_date)
            dl = self._deadline("billing_error_ack", "billing_error_claim", c.claim_id,
                                _d(c.received_date), ack_due,
                                "Acknowledge billing-error notice within 30 days.", "Reg Z §1026.13(d)(1)", seq)
            data.append(dl)
            seq += 1
            res_due = _d(c.resolution_due_date)
            dl = self._deadline("billing_error_resolution", "billing_error_claim", c.claim_id,
                                _d(c.received_date), res_due,
                                "Resolve billing-error within 2 billing cycles / 90 days.", "Reg Z §1026.13(d)(1)", seq)
            data.append(dl)
            if c.provisional_credit_amount > 0 and c.provisional_credit_date is None:
                seq += 1
                pc_due = _add_months(_d(c.received_date), 1)
                dl = self._deadline("provisional_credit", "billing_error_claim", c.claim_id,
                                    _d(c.received_date), pc_due,
                                    "Provisional credit due within one billing cycle.", "Reg Z §1026.13(e)", seq)
                data.append(dl)
        # unauthorized
        for u in self.config.unauthorized_uses.values():
            if u.status == "resolved":
                continue
            seq += 1
            inv_due = _d(u.investigation_due_date)
            dl = self._deadline("unauthorized_report", "unauthorized_use", u.unauthorized_id,
                                _d(u.report_date), inv_due,
                                "Investigate unauthorized-use claim.", "Reg Z §1026.12(b)(3)", seq)
            data.append(dl)
        # rate changes
        for rc in self.config.rate_changes.values():
            if rc.notice_required and rc.notice_date is None:
                if rc.notice_due_date:
                    seq += 1
                    nd = _d(rc.notice_due_date)
                    dl = self._deadline("rate_increase_notice", "rate_change", rc.rate_change_id,
                                        _d(rc.effective_date) - timedelta(days=self.config.bank_profile.rate_increase_notice_days),
                                        nd, "Mail 45-day advance rate-increase notice.", "Reg Z §1026.9(c)(2)", seq)
                    data.append(dl)
        # filter by as_of horizon
        filtered = []
        for dl in data:
            if dl["days_remaining"] < 0 and not include_overdue:
                continue
            filtered.append(dl)
        return filtered

    @tool
    def list_deadlines(self, kind: Optional[str] = None, subject_id: Optional[str] = None,
                       horizon_days: int = 30, as_of: Optional[str] = None,
                       include_overdue: bool = False) -> dict:
        """Derive the dated-obligation inventory.

        Args:
            kind: Filter by kind.
            subject_id: Filter by subject id.
            horizon_days: Only deadlines within this many days.
            as_of: Compute as of this date.
            include_overdue: Include overdue deadlines.

        Returns:
            Deadline inventory page.
        """
        valid_kinds = ("statement_delivery", "payment_due", "billing_error_ack", "billing_error_resolution",
                       "provisional_credit", "unauthorized_report", "rate_increase_notice",
                       "credit_bureau_report", "charge_off")
        if kind is not None and kind not in valid_kinds:
            return self._err("invalid_kind", "Invalid deadline kind.", "kind")
        try:
            asof = _d(as_of) if as_of else self._today()
        except ValueError:
            return self._err("invalid_date", "Invalid as_of date.", "as_of")
        data = self._derive_deadlines(asof, include_overdue)
        if kind:
            data = [d for d in data if d["kind"] == kind]
        if subject_id:
            data = [d for d in data if d["subject_id"] == subject_id]
        data = [d for d in data if -2 <= d["days_remaining"] <= horizon_days]
        data.sort(key=lambda d: d["due_date"])
        return {"data": data, "has_more": False, "total": len(data)}

    @tool
    def check_compliance(self, card_account_id: Optional[str] = None, horizon_days: int = 30) -> dict:
        """Sweep account(s) for compliance violations and warnings.

        Args:
            card_account_id: Optional account filter.
            horizon_days: Look-ahead window.

        Returns:
            Violations and warnings.
        """
        if card_account_id is not None and card_account_id not in self.config.accounts:
            return self._err("card_account_not_found", "Card account %s not found." % card_account_id, "card_account_id")
        today = self._today()
        violations = []
        warnings = []
        accounts = [a for a in self.config.accounts.values()
                    if card_account_id is None or a.card_account_id == card_account_id]
        for acc in accounts:
            # statement delivery
            for st in self.config.statements.values():
                if st.card_account_id != acc.card_account_id:
                    continue
                lead = self._delivery_due_date(st.payment_due_date)
                if st.delivered_date:
                    if _d(st.delivered_date) > lead:
                        violations.append({
                            "code": "late_statement_delivery", "card_account_id": acc.card_account_id,
                            "statement_id": st.statement_id,
                            "description": "Statement delivered %d days before due date, not 21 (§1026.7(b)(2))"
                                           % (_d(st.payment_due_date) - _d(st.delivered_date)).days,
                            "severity": "violation", "regulation": "Reg Z §1026.7(b)(2)",
                        })
            # billing error ack / resolution clocks
            for c in self.config.billing_error_claims.values():
                if c.card_account_id != acc.card_account_id or c.status in ("resolved", "closed"):
                    continue
                if c.ack_date is None and today > _d(c.ack_due_date):
                    warnings.append({
                        "code": "billing_error_ack_late", "card_account_id": acc.card_account_id,
                        "claim_id": c.claim_id,
                        "description": "Billing-error acknowledgement overdue (§1026.13(d)(1))",
                        "severity": "warning", "regulation": "Reg Z §1026.13(d)(1)",
                    })
                days_to_res = (_d(c.resolution_due_date) - today).days
                if days_to_res <= 10 and today <= _d(c.resolution_due_date):
                    warnings.append({
                        "code": "billing_error_resolution_approaching", "card_account_id": acc.card_account_id,
                        "claim_id": c.claim_id,
                        "description": "Billing-error resolution due in %d days (§1026.13(d)(1))" % days_to_res,
                        "severity": "warning", "regulation": "Reg Z §1026.13(d)(1)",
                    })
                if today > _d(c.resolution_due_date):
                    violations.append({
                        "code": "billing_error_resolution_late", "card_account_id": acc.card_account_id,
                        "claim_id": c.claim_id,
                        "description": "Billing-error resolution past due (§1026.13(d)(1))",
                        "severity": "violation", "regulation": "Reg Z §1026.13(d)(1)",
                    })
            # fee caps
            for f in self.config.fees.values():
                if f.card_account_id != acc.card_account_id:
                    continue
                cap = {"late": self.config.bank_profile.late_fee_subsequent_usd,
                       "overlimit": self.config.bank_profile.overlimit_fee_usd,
                       "returned_payment": self.config.bank_profile.returned_payment_fee_usd,
                       "balance_transfer": 5.0, "annual": 95.0}.get(f.fee_type, 0)
                if f.amount > cap:
                    violations.append({
                        "code": "fee_above_cap", "card_account_id": acc.card_account_id, "fee_id": f.fee_id,
                        "description": "Fee $%.2f exceeds %s cap $%.2f (§1026.52)" % (f.amount, f.fee_type, cap),
                        "severity": "violation", "regulation": "Reg Z §1026.52",
                    })
            # credit bureau reporting
            if acc.delinquency_days > 0 and acc.delinquency_days < self.config.bank_profile.delinquency_report_first_days:
                if acc.credit_bureau_reported:
                    violations.append({
                        "code": "early_bureau_report", "card_account_id": acc.card_account_id,
                        "description": "Delinquency reported before 60 days (§1026.57)",
                        "severity": "violation", "regulation": "Reg Z §1026.57",
                    })
            # penalty APR correctness
            if acc.penalty_apr_applied and acc.delinquency_days < self.config.bank_profile.penalty_apr_delinquency_days:
                violations.append({
                    "code": "premature_penalty_apr", "card_account_id": acc.card_account_id,
                    "description": "Penalty APR applied before 60 days delinquency (§1026.55(b)(4))",
                    "severity": "violation", "regulation": "Reg Z §1026.55(b)(4)",
                })
        return {
            "violations": violations, "warnings": warnings,
            "total_violations": len(violations), "total_warnings": len(warnings),
        }


DATABASE_SCHEMA = [PrimaryAddress, BankProfile, CardholderAccountSummary, Cardholder, Aprs, CurrentBalance,
                   CreditCardAccount, CardTransaction, BillingCycle, MinPaymentWarning, AprsTable,
                   PeriodicStatement, FinanceCharge, FeeAssessment, Payment, RateChange, BillingErrorClaim,
                   UnauthorizedUse, MainModel]

TOOL_CLASS = ConsumerCreditCardServicingDesk