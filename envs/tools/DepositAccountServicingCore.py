from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Domain helpers
# ---------------------------------------------------------------------------
def _parse_date(value: str) -> date:
    return date.fromisoformat(value)


def _fmt(d: Optional[date]) -> Optional[str]:
    return d.isoformat() if d else None


# Reference business-day holiday calendar (Fed observed)
HOLIDAYS_2026 = [
    "2026-01-01",  # New Year's Day
    "2026-01-19",  # MLK Birthday
    "2026-02-16",  # Presidents' Day
    "2026-05-25",  # Memorial Day
    "2026-06-19",  # Juneteenth
    "2026-07-03",  # Independence Day (observed)
    "2026-09-07",  # Labor Day
    "2026-10-12",  # Columbus Day
    "2026-11-11",  # Veterans Day
    "2026-11-26",  # Thanksgiving
    "2026-12-25",  # Christmas
]
HOLIDAYS_2027 = [
    "2027-01-01",  # New Year's Day
    "2027-01-18",  # MLK Birthday
    "2027-02-15",  # Presidents' Day
    "2027-05-31",  # Memorial Day
    "2027-06-18",  # Juneteenth (observed)
    "2027-07-05",  # Independence Day (observed)
    "2027-09-06",  # Labor Day
    "2027-10-11",  # Columbus Day
    "2027-11-11",  # Veterans Day
    "2027-11-25",  # Thanksgiving
    "2027-12-24",  # Christmas (observed)
]
HOLIDAYS_2028 = [
    "2028-01-01",  # New Year's Day
    "2028-01-17",  # MLK Birthday
    "2028-02-21",  # Presidents' Day
    "2028-05-29",  # Memorial Day
    "2028-06-19",  # Juneteenth
    "2028-07-04",  # Independence Day
    "2028-09-04",  # Labor Day
    "2028-10-09",  # Columbus Day
    "2028-11-10",  # Veterans Day (observed)
    "2028-11-23",  # Thanksgiving
    "2028-12-25",  # Christmas
]
HOLIDAYS_2029 = [
    "2029-01-01",  # New Year's Day
    "2029-01-15",  # MLK Birthday
    "2029-02-19",  # Presidents' Day
    "2029-05-28",  # Memorial Day
    "2029-06-19",  # Juneteenth
    "2029-07-04",  # Independence Day
    "2029-09-03",  # Labor Day
    "2029-10-08",  # Columbus Day
    "2029-11-12",  # Veterans Day (observed)
    "2029-11-22",  # Thanksgiving
    "2029-12-25",  # Christmas
]
ALL_HOLIDAYS = sorted(set(HOLIDAYS_2026 + HOLIDAYS_2027 + HOLIDAYS_2028 + HOLIDAYS_2029))


class BusinessDayCalendar:
    """Compute business-days over the Fed holiday set."""

    @staticmethod
    def is_business_day(d: date) -> bool:
        return d.weekday() < 5 and _fmt(d) not in ALL_HOLIDAYS

    @staticmethod
    def add_business_days(start: date, n: int) -> date:
        cur = start
        count = 0
        while count < n:
            cur += timedelta(days=1)
            if BusinessDayCalendar.is_business_day(cur):
                count += 1
        return cur

    @staticmethod
    def business_days_between(start: date, end: date) -> int:
        """Count of business days strictly between start and end (exclusive of start, inclusive of end)."""
        count = 0
        cur = start
        while cur < end:
            cur += timedelta(days=1)
            if BusinessDayCalendar.is_business_day(cur):
                count += 1
        return count

    @staticmethod
    def next_business_day(d: date) -> date:
        return BusinessDayCalendar.add_business_days(d, 1)

    @staticmethod
    def add_calendar_days(start: date, n: int) -> date:
        return start + timedelta(days=n)


def _now_iso(config) -> str:
    return config.current_time


# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------
class BankProfile(BaseModel):
    bank_id: str = Field(default="bank_01", description="Edge routing / supervisory identifier.")
    bank_name: str = Field(default="Example National Bank", description="Display name of the bank.")
    default_currency: str = Field(default="usd", description="Default currency code.")
    routing_number: str = Field(default="021000021", description="ABA routing number.")
    business_day_calendar: List[str] = Field(default=ALL_HOLIDAYS, description="Fed-observed holiday dates.")
    statement_schedule: Literal["monthly_first", "monthly_fifteenth", "monthly_end"] = Field(
        default="monthly_first", description="Default statement cycle.")
    reg_e_investigation_business_days: int = Field(default=10, ge=0, description="§1005.11(b)(1) investigation window.")
    reg_e_extension_calendar_days: int = Field(default=45, ge=0, description="§1005.11(c)(2) extension calendar days.")
    reg_e_report_business_days: int = Field(default=3, ge=0, description="§1005.11(c)(3) report days.")
    reg_e_ack_business_days: int = Field(default=10, ge=0, description="§1005.11(b) acknowledge days.")
    reg_cc_next_day_amount: int = Field(default=200, ge=0, description="First-$200 next-day portion.")
    reg_cc_general_availability_day: int = Field(default=2, ge=0, description="General remainder day.")
    reg_cc_exception_business_days: int = Field(default=7, ge=0, description="§229.13(d) exception hold days.")
    reg_cc_new_account_hold_days: int = Field(default=9, ge=0, description="§229.13(a) new-account hold days.")
    reg_cc_large_deposit_threshold: int = Field(default=5525, ge=0, description="§229.13(c)(1) threshold (USD).")
    reg_cc_min_limit_usd: int = Field(default=100, ge=0, description="Minimum OD limit threshold.")
    overdraft_fee: int = Field(default=3500, ge=0, description="Overdraft fee (minor units).")
    nsf_fee: int = Field(default=3500, ge=0, description="NSF fee (minor units).")
    monthly_service_fee: int = Field(default=1200, ge=0, description="Monthly service fee (minor units).")
    min_balance_to_waive: int = Field(default=50000, ge=0, description="Minimum balance to waive monthly fee.")
    max_report_reg_e_window_days: int = Field(default=60, ge=0, description="§1005.11(b)(1)(i) 60-day window.")
    today: str = Field(default="2026-01-15", description="Simulated current date.")

    def as_date(self) -> date:
        return _parse_date(self.today)


class PrimaryAddress(BaseModel):
    line1: str = Field(..., description="Street line 1.")
    city: str = Field(..., description="City.")
    state: str = Field(..., description="State code.")
    postal: str = Field(..., description="Postal code.")
    country: str = Field(default="US", description="Country code.")


class Customer(BaseModel):
    customer_id: str = Field(..., description="cus_… id.")
    full_name: str = Field(..., description="Legal name.")
    email: str = Field(..., description="Contact email.")
    phone_masked: str = Field(..., description="Masked phone.")
    tax_id_masked: str = Field(..., description="Masked tax id.")
    primary_address: PrimaryAddress = Field(..., description="Primary address.")
    customer_type: Literal["individual", "joint"] = Field(default="individual", description="Customer type.")
    date_opened: str = Field(..., description="Onboarding date.")
    account_ids: List[str] = Field(default=[], description="Open deposit account ids.")
    status: Literal["active", "deceased", "inactive"] = Field(default="active", description="Lifecycle status.")
    created_at: str = Field(..., description="Creation timestamp.")
    updated_at: str = Field(..., description="Last-update timestamp.")


class DepositAccount(BaseModel):
    account_id: str = Field(..., description="acct_… id.")
    customer_id: str = Field(..., description="Owning customer.")
    account_number_masked: str = Field(..., description="Last-4 account number.")
    account_type: Literal["checking", "savings", "money_market", "certificate_of_deposit"] = Field(
        ..., description="Account type.")
    status: Literal["open_requested", "active", "restricted", "frozen", "closed"] = Field(
        ..., description="Lifecycle status.")
    open_date: str = Field(..., description="Opening date.")
    closed_date: Optional[str] = Field(default=None, description="Closure date.")
    ledger_balance: int = Field(default=0, description="Ledger balance (minor units).")
    available_balance: int = Field(default=0, description="Derived available balance.")
    hold_amount: int = Field(default=0, description="Sum of pending holds.")
    currency: str = Field(default="usd", description="Currency code.")
    interest_rate_bps: int = Field(default=50, description="Annual interest rate bps.")
    apy_bps: int = Field(default=50, description="Annual percentage yield bps.")
    minimum_balance_to_waive: int = Field(default=50000, description="Min balance to waive fee.")
    overdraft_coverage: Literal["none", "standard"] = Field(default="none", description="OD coverage.")
    freeze_reason: Optional[str] = Field(default=None, description="Freeze/restriction reason.")
    statement_cycle: Literal["monthly_first", "monthly_fifteenth", "monthly_end"] = Field(
        default="monthly_first", description="Statement cycle.")
    last_statement_period_end: Optional[str] = Field(default=None, description="Last statement period end.")
    initial_disclosure_id: str = Field(..., description="Reg DD disclosure id.")
    created_at: str = Field(..., description="Creation timestamp.")
    updated_at: str = Field(..., description="Last-update timestamp.")


class Transaction(BaseModel):
    transaction_id: str = Field(..., description="txn_… id.")
    account_id: str = Field(..., description="Owning account.")
    type: str = Field(..., description="Transaction type.")
    amount: int = Field(..., description="Signed minor units.")
    posted_date: str = Field(..., description="Ledger post date.")
    effective_date: str = Field(..., description="Item effective date.")
    status: Literal["posted", "held"] = Field(default="posted", description="Posting status.")
    descriptor: str = Field(default="", description="Merchant descriptor.")
    source_institution: Optional[str] = Field(default=None, description="Drawee/OTP.")
    check_number: Optional[str] = Field(default=None, description="Check number.")
    hold_id: Optional[str] = Field(default=None, description="Spawned hold link.")
    claim_ids: List[str] = Field(default=[], description="Reg E claim ids.")
    created_at: str = Field(..., description="Creation timestamp.")


class FundsHold(BaseModel):
    hold_id: str = Field(..., description="hold_… id.")
    deposit_transaction_id: str = Field(..., description="Spawned-from transaction.")
    account_id: str = Field(..., description="Owning account.")
    hold_type: Literal[
        "next_day_component", "general_portion", "exception_large", "exception_new_account",
        "exception_repeated_overdraft", "exception_reasonable_cause",
    ] = Field(..., description="Hold type.")
    amount: int = Field(..., description="Restricted minor units.")
    placed_date: str = Field(..., description="Placement date.")
    release_date: str = Field(..., description="Scheduled release date.")
    notice_required: bool = Field(default=False, description="Whether Reg CC notice required.")
    notice_sent_date: Optional[str] = Field(default=None, description="Notice delivery date.")
    status: Literal["pending", "released", "partially_released"] = Field(default="pending", description="Hold status.")
    released_amount: Optional[int] = Field(default=None, description="Released amount.")
    released_date: Optional[str] = Field(default=None, description="Release date.")

    def is_exception(self) -> bool:
        return self.hold_type.startswith("exception_")


class RegEClaim(BaseModel):
    claim_id: str = Field(..., description="reg_e_… id.")
    account_id: str = Field(..., description="Owning account.")
    customer_id: str = Field(..., description="Owning customer.")
    disputed_transaction_id: Optional[str] = Field(default=None, description="Disputed transaction.")
    error_type: Literal[
        "unauthorized_transfer", "incorrect_amount", "amount_not_credited",
        "transmitted_to_wrong_account", "consumer_error_not_processed", "erroneous_documentation",
    ] = Field(..., description="Error type.")
    reported_amount: int = Field(..., description="Reported error amount (minor units).")
    received_date: str = Field(..., description="Notice received date.")
    commencement_note: Literal["oral", "written", "electronic"] = Field(default="written", description="How received.")
    written_confirmation_due_date: Optional[str] = Field(default=None, description="Oral-confirmation due date.")
    acknowledge_due_date: str = Field(..., description="Acknowledge due date.")
    inspection_due_date: str = Field(..., description="Investigation due date.")
    extension_applied: bool = Field(default=False, description="Whether 45-day extension applied.")
    extended_due_date: Optional[str] = Field(default=None, description="Extended resolution due date.")
    provisional_credit_amount: Optional[int] = Field(default=None, description="Provisional credit amount.")
    provisional_credit_date: Optional[str] = Field(default=None, description="Provisional credit date.")
    resolution: Optional[str] = Field(default=None, description="Resolution.")
    resolution_date: Optional[str] = Field(default=None, description="Resolution date.")
    report_due_date: Optional[str] = Field(default=None, description="Report due date.")
    report_sent_date: Optional[str] = Field(default=None, description="Report sent date.")
    explanation_ref: Optional[str] = Field(default=None, description="Written explanation.")
    status: Literal[
        "received", "acknowledged", "provisional_credit_issued", "resolved_corrected",
        "resolved_no_error", "closed",
    ] = Field(default="received", description="Claim status.")

    def terminal(self) -> bool:
        return self.status in ("resolved_corrected", "resolved_no_error", "closed")


class StatementItem(BaseModel):
    transaction_id: str = Field(..., description="Transaction id.")
    type: str = Field(..., description="Transaction type.")
    amount: int = Field(..., description="Signed amount.")
    posted_date: str = Field(..., description="Post date.")


class Statement(BaseModel):
    statement_id: str = Field(..., description="stmt_… id.")
    account_id: str = Field(..., description="Owning account.")
    period_start: str = Field(..., description="Period start.")
    period_end: str = Field(..., description="Period end.")
    opening_balance: int = Field(..., description="Opening balance.")
    closing_balance: int = Field(..., description="Closing balance.")
    credits_total: int = Field(..., description="Total credits.")
    debits_total: int = Field(..., description="Total debits (absolute).")
    fees_total: int = Field(..., description="Total fees.")
    interest_total: int = Field(..., description="Total interest.")
    transactions: List[StatementItem] = Field(default=[], description="Period transaction snapshots.")
    reg_e_error_notice_rights_included: bool = Field(..., description="Reg E notice rights flag.")
    disclosure_snapshot_ref: str = Field(..., description="Reg DD disclosure id.")
    gap_date: str = Field(..., description="Equals period_end.")
    furnish_due_date: str = Field(..., description="Furnish due date.")
    furnished_date: Optional[str] = Field(default=None, description="Furnished date.")
    status: Literal["open", "generated", "furnished"] = Field(default="generated", description="Statement status.")


class FeeSchedule(BaseModel):
    monthly_service: int = Field(default=1200, description="Monthly service fee.")
    overdraft: int = Field(default=3500, description="Overdraft fee.")
    nsf: int = Field(default=3500, description="NSF fee.")
    stop_payment: int = Field(default=1500, description="Stop-payment fee.")
    wire: int = Field(default=2500, description="Wire fee.")
    returned_item: int = Field(default=1200, description="Returned-item fee.")


class Disclosure(BaseModel):
    disclosure_id: str = Field(..., description="disc_… id.")
    account_id: str = Field(..., description="Owning account.")
    account_type: str = Field(..., description="Account type.")
    apy_bps: int = Field(..., description="APY bps.")
    interest_rate_bps: int = Field(..., description="Interest rate bps.")
    compounding: Literal["daily", "monthly", "quarterly"] = Field(default="daily", description="Compounding.")
    crediting: Literal["monthly", "quarterly"] = Field(default="monthly", description="Crediting.")
    balance_computation: Literal["daily", "average_daily"] = Field(default="average_daily", description="Comp method.")
    fee_schedule: FeeSchedule = Field(default_factory=FeeSchedule, description="Fee schedule.")
    minimum_balance_required: int = Field(default=0, description="Minimum balance to waive fee.")
    effective_date: str = Field(..., description="Effective date.")


class MainModel(BaseModel):
    current_time: str = Field(default="2026-01-15T09:00:00Z", description="ISO-8601 current time.")
    bank_profiles: Dict[str, BankProfile] = Field(default_factory=dict, description="BankProfile singleton.")
    customers: Dict[str, Customer] = Field(default_factory=dict, description="Customers by cus_ id.")
    deposit_accounts: Dict[str, DepositAccount] = Field(default_factory=dict, description="Accounts by acct_ id.")
    transactions: Dict[str, Transaction] = Field(default_factory=dict, description="Transactions by txn_ id.")
    funds_holds: Dict[str, FundsHold] = Field(default_factory=dict, description="Holds by hold_ id.")
    reg_e_claims: Dict[str, RegEClaim] = Field(default_factory=dict, description="Claims by reg_e_ id.")
    statements: Dict[str, Statement] = Field(default_factory=dict, description="Statements by stmt_ id.")
    disclosures: Dict[str, Disclosure] = Field(default_factory=dict, description="Disclosures by disc_ id.")
    cus_seq: int = Field(default=0, ge=0, description="Customer id counter.")
    acct_seq: int = Field(default=0, ge=0, description="Account id counter.")
    txn_seq: int = Field(default=0, ge=0, description="Transaction id counter.")
    hold_seq: int = Field(default=0, ge=0, description="Hold id counter.")
    claim_seq: int = Field(default=0, ge=0, description="Claim id counter.")
    stmt_seq: int = Field(default=0, ge=0, description="Statement id counter.")
    disc_seq: int = Field(default=0, ge=0, description="Disclosure id counter.")

    @model_validator(mode="after")
    def _ensure_bank(self):
        if not self.bank_profiles:
            self.bank_profiles = {"bank_01": BankProfile()}
        return self


DATABASE_SCHEMA = [
    BankProfile, PrimaryAddress, Customer, DepositAccount, Transaction, FundsHold,
    RegEClaim, StatementItem, Statement, FeeSchedule, Disclosure, MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/bank_profiles",
        "/customers",
        "/deposit_accounts",
        "/transactions",
        "/funds_holds",
        "/reg_e_claims",
        "/statements",
        "/disclosures",
        "/current_time",
    ],
    "advance": [
        "/deposit_accounts",
        "/transactions",
        "/funds_holds",
        "/reg_e_claims",
        "/statements",
        "/disclosures",
        "/customers",
        "/current_time",
    ],
    "protected": [
        "/bank_profiles/*/routing_number",
        "/deposit_accounts/*/account_id",
        "/transactions/*/transaction_id",
        "/funds_holds/*/hold_id",
        "/reg_e_claims/*/claim_id",
        "/statements/*/statement_id",
        "/disclosures/*/disclosure_id",
    ],
    "collections": {
        "/customers": {"key": "customer_id", "counter": "/cus_seq"},
        "/deposit_accounts": {"key": "account_id", "counter": "/acct_seq"},
        "/transactions": {"key": "transaction_id", "counter": "/txn_seq"},
        "/funds_holds": {"key": "hold_id", "counter": "/hold_seq"},
        "/reg_e_claims": {"key": "claim_id", "counter": "/claim_seq"},
        "/statements": {"key": "statement_id", "counter": "/stmt_seq"},
        "/disclosures": {"key": "disclosure_id", "counter": "/disc_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariant checks for author-edited state (Seed/Advance)."""
    holds = after.get("funds_holds", {})
    for acct_id, acct in (after.get("deposit_accounts") or {}).items():
        pending = sum(h["amount"] for h in holds.values()
                      if h["account_id"] == acct_id and h["status"] == "pending")
        expected = acct["ledger_balance"] - pending
        if acct["available_balance"] != expected:
            raise ValueError(
                f"DepositAccount {acct_id}: available_balance {acct['available_balance']} "
                f"!= ledger_balance - pending holds = {expected}."
            )
        if acct["status"] != "closed":
            disc_id = acct.get("initial_disclosure_id")
            if not disc_id or disc_id not in after.get("disclosures", {}):
                raise ValueError(
                    f"DepositAccount {acct_id}: open account lacks an initial disclosure."
                )
    seen = {}
    for cid, claim in (after.get("reg_e_claims") or {}).items():
        txn_id = claim.get("disputed_transaction_id")
        if not txn_id or claim["status"] in ("resolved_corrected", "resolved_no_error", "closed"):
            continue
        if txn_id in seen:
            raise ValueError(
                f"RegEClaim {cid}: duplicate open claim on transaction {txn_id} (also {seen[txn_id]})."
            )
        seen[txn_id] = claim["claim_id"]
    stmt_seen = {}
    for sid, stmt in (after.get("statements") or {}).items():
        key = (stmt["account_id"], stmt["period_end"])
        if key in stmt_seen:
            raise ValueError(
                f"Statement {sid}: duplicate period {stmt['period_end']} on account "
                f"{stmt['account_id']} (also {stmt_seen[key]})."
            )
        stmt_seen[key] = sid
        if not stmt.get("reg_e_error_notice_rights_included"):
            raise ValueError(
                f"Statement {sid}: reg_e_error_notice_rights_included must be true."
            )


# ---------------------------------------------------------------------------
# Reference data tables
# ---------------------------------------------------------------------------
REFERENCE_TABLES = {
    "account_types": [
        {"value": "checking", "label": "Checking", "default_interest_bps": 50, "default_apy_bps": 50,
         "min_balance_to_waive": 50000, "statement_cycle": "monthly_first"},
        {"value": "savings", "label": "Savings", "default_interest_bps": 120, "default_apy_bps": 121,
         "min_balance_to_waive": 30000, "statement_cycle": "monthly_end"},
        {"value": "money_market", "label": "Money market", "default_interest_bps": 200, "default_apy_bps": 202,
         "min_balance_to_waive": 100000, "statement_cycle": "monthly_first"},
        {"value": "certificate_of_deposit", "label": "Certificate of deposit", "default_interest_bps": 350,
         "default_apy_bps": 356, "min_balance_to_waive": 50000, "statement_cycle": "monthly_end"},
    ],
    "transaction_types": [
        {"value": "deposit_cash", "label": "Cash deposit"},
        {"value": "deposit_check", "label": "Check deposit"},
        {"value": "deposit_electronic", "label": "Electronic deposit"},
        {"value": "deposit_wire", "label": "Wire deposit"},
        {"value": "deposit_transfer", "label": "Transfer in"},
        {"value": "withdrawal_atm", "label": "ATM withdrawal"},
        {"value": "withdrawal_debit_card", "label": "Debit card withdrawal"},
        {"value": "withdrawal_check_cleared", "label": "Cleared check"},
        {"value": "withdrawal_ach_debit", "label": "ACH debit"},
        {"value": "withdrawal_transfer", "label": "Transfer out"},
        {"value": "fee_overdraft", "label": "Overdraft fee"},
        {"value": "fee_nsf", "label": "NSF fee"},
        {"value": "fee_monthly_service", "label": "Monthly service fee"},
        {"value": "interest", "label": "Interest credit"},
        {"value": "adjustment", "label": "Adjustment"},
        {"value": "provisional_credit", "label": "Provisional credit"},
        {"value": "reverse_provisional_credit", "label": "Reverse provisional credit"},
        {"value": "reg_e_correction", "label": "Reg E correction"},
        {"value": "initial_deposit", "label": "Initial deposit"},
    ],
    "reg_e_error_types": [
        {"value": "unauthorized_transfer", "label": "Unauthorized transfer"},
        {"value": "incorrect_amount", "label": "Incorrect amount"},
        {"value": "amount_not_credited", "label": "Amount not credited"},
        {"value": "transmitted_to_wrong_account", "label": "Transmitted to wrong account"},
        {"value": "consumer_error_not_processed", "label": "Consumer error not processed"},
        {"value": "erroneous_documentation", "label": "Erroneous documentation"},
    ],
    "reg_cc_hold_types": [
        {"value": "next_day_component", "label": "Next-day component", "release_day": 1, "notice_required": False},
        {"value": "general_portion", "label": "General portion", "release_day": 2, "notice_required": False},
        {"value": "exception_large", "label": "Large deposit exception", "release_day": 7, "notice_required": True},
        {"value": "exception_new_account", "label": "New-account exception", "release_day": 9, "notice_required": True},
        {"value": "exception_repeated_overdraft", "label": "Repeated-overdraft exception", "release_day": 7, "notice_required": True},
        {"value": "exception_reasonable_cause", "label": "Reasonable-cause exception", "release_day": 7, "notice_required": True},
    ],
    "reg_e_claim_status": [
        {"value": "received", "label": "Received"},
        {"value": "acknowledged", "label": "Acknowledged"},
        {"value": "provisional_credit_issued", "label": "Provisional credit issued"},
        {"value": "resolved_corrected", "label": "Resolved - corrected"},
        {"value": "resolved_no_error", "label": "Resolved - no error"},
        {"value": "closed", "label": "Closed"},
    ],
    "account_status": [
        {"value": "open_requested", "label": "Open requested"},
        {"value": "active", "label": "Active"},
        {"value": "restricted", "label": "Restricted"},
        {"value": "frozen", "label": "Frozen"},
        {"value": "closed", "label": "Closed"},
    ],
    "statement_schedules": [
        {"value": "monthly_first", "label": "Monthly - 1st", "furnish_basis": "first_business_day_after_15th"},
        {"value": "monthly_fifteenth", "label": "Monthly - 15th", "furnish_basis": "5th business day after period end"},
        {"value": "monthly_end", "label": "Monthly - end", "furnish_basis": "5th business day after period end"},
    ],
    "currencies": [
        {"value": "usd", "label": "US Dollar"},
        {"value": "eur", "label": "Euro"},
        {"value": "gbp", "label": "British Pound"},
        {"value": "cad", "label": "Canadian Dollar"},
    ],
    "business_day_holidays": [
        {"date": h, "label": "Fed holiday"} for h in HOLIDAYS_2026
    ],
    "deadline_rules": [
        {"key": "reg_e_investigation_business_days", "value": 10, "regulation": "reg_e"},
        {"key": "reg_e_extension_calendar_days", "value": 45, "regulation": "reg_e"},
        {"key": "reg_e_report_business_days", "value": 3, "regulation": "reg_e"},
        {"key": "reg_e_ack_business_days", "value": 10, "regulation": "reg_e"},
        {"key": "reg_e_60day_window_days", "value": 60, "regulation": "reg_e"},
        {"key": "reg_cc_next_day_amount", "value": 200, "regulation": "reg_cc"},
        {"key": "reg_cc_general_availability_day", "value": 2, "regulation": "reg_cc"},
        {"key": "reg_cc_exception_business_days", "value": 7, "regulation": "reg_cc"},
        {"key": "reg_cc_new_account_hold_days", "value": 9, "regulation": "reg_cc"},
        {"key": "reg_cc_large_deposit_threshold", "value": 5525, "regulation": "reg_cc"},
        {"key": "reg_cc_min_limit_usd", "value": 100, "regulation": "reg_cc"},
        {"key": "overdraft_fee", "value": 3500, "regulation": "reg_dd"},
        {"key": "nsf_fee", "value": 3500, "regulation": "reg_dd"},
        {"key": "monthly_service_fee", "value": 1200, "regulation": "reg_dd"},
        {"key": "annual_interest_period", "value": 365, "regulation": "reg_dd"},
    ],
    "reg_dd_disclosure_fields": [
        {"value": "apy", "label": "Annual percentage yield"},
        {"value": "interest_rate", "label": "Interest rate"},
        {"value": "compounding_frequency", "label": "Compounding frequency"},
        {"value": "crediting_frequency", "label": "Crediting frequency"},
        {"value": "balance_computation_method", "label": "Balance computation method"},
        {"value": "minimum_balance", "label": "Minimum balance"},
        {"value": "fee_schedule", "label": "Fee schedule"},
        {"value": "overdraft_fee", "label": "Overdraft fee"},
        {"value": "monthly_service_fee", "label": "Monthly service fee"},
    ],
}


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------
class DepositAccountServicingCore:
    def __init__(self, config: dict):
        self.config = MainModel(**config)
        self._seed_fixture()

    # ---- internal helpers -------------------------------------------------
    def _bank(self) -> BankProfile:
        return self.config.bank_profiles["bank_01"]

    def _today(self) -> date:
        return self._bank().as_date()

    def _now(self) -> str:
        return _now_iso(self.config)

    def _err(self, code: str, message: str, param: Optional[str] = None, status_code: int = 400) -> dict:
        return {
            "object": "error",
            "code": code,
            "message": message,
            "param": param,
            "doc_url": f"https://docs.bank.example/err/{code}",
            "status_code": status_code,
            "success": False,
        }

    def _seed_fixture(self) -> None:
        """Bootstrap a realistic default world so every public tool has a legitimate
        target without needing create_* calls."""
        if self.config.customers:
            return
        bank = self._bank()
        ts = self._now()
        today = self._today()
        today_s = _fmt(today)
        cus_id = self._alloc_customer()
        cus = Customer(
            customer_id=cus_id,
            full_name="Jane Doe",
            email="jane@example.com",
            phone_masked="(***) ***-1234",
            tax_id_masked="***-**-1234",
            primary_address=PrimaryAddress(line1="1 Main St", city="Springfield", state="IL",
                                           postal="62701", country="US"),
            customer_type="individual",
            date_opened=today_s,
            status="active",
            created_at=ts,
            updated_at=ts,
        )
        self.config.customers[cus_id] = cus
        acct = self._make_account(
            customer_id=cus_id,
            account_type="checking",
            interest_rate_bps=50,
            apy_bps=50,
            statement_cycle="monthly_first",
            overdraft_coverage="standard",
            initial_deposit_amount=25000,
            open_date=today,
        )
        self.config.customers[cus_id].account_ids.append(acct.account_id)
        self.config.deposit_accounts[acct.account_id] = acct

    def _alloc_customer(self) -> str:
        self.config.cus_seq += 1
        cid = f"cus_{self.config.cus_seq:02d}aB"
        while cid in self.config.customers:
            self.config.cus_seq += 1
            cid = f"cus_{self.config.cus_seq:02d}aB"
        return cid

    def _alloc_account(self) -> str:
        self.config.acct_seq += 1
        aid = f"acct_{self.config.acct_seq:04d}X"
        while aid in self.config.deposit_accounts:
            self.config.acct_seq += 1
            aid = f"acct_{self.config.acct_seq:04d}X"
        return aid

    def _alloc_txn(self) -> str:
        self.config.txn_seq += 1
        tid = f"txn_{self.config.txn_seq:03d}"
        while tid in self.config.transactions:
            self.config.txn_seq += 1
            tid = f"txn_{self.config.txn_seq:03d}"
        return tid

    def _alloc_hold(self) -> str:
        self.config.hold_seq += 1
        hid = f"hold_{self.config.hold_seq:03d}"
        while hid in self.config.funds_holds:
            self.config.hold_seq += 1
            hid = f"hold_{self.config.hold_seq:03d}"
        return hid

    def _alloc_claim(self) -> str:
        self.config.claim_seq += 1
        cid = f"reg_e_{self.config.claim_seq:03d}"
        while cid in self.config.reg_e_claims:
            self.config.claim_seq += 1
            cid = f"reg_e_{self.config.claim_seq:03d}"
        return cid

    def _alloc_stmt(self) -> str:
        self.config.stmt_seq += 1
        sid = f"stmt_{self.config.stmt_seq:03d}"
        while sid in self.config.statements:
            self.config.stmt_seq += 1
            sid = f"stmt_{self.config.stmt_seq:03d}"
        return sid

    def _alloc_disc(self) -> str:
        self.config.disc_seq += 1
        return f"disc_{self.config.disc_seq:03d}"

    def _make_account(self, customer_id: str, account_type: str, interest_rate_bps: int,
                      apy_bps: int, statement_cycle: str, overdraft_coverage: str,
                      initial_deposit_amount: int, open_date: date) -> DepositAccount:
        aid = self._alloc_account()
        acct = DepositAccount(
            account_id=aid,
            customer_id=customer_id,
            account_number_masked=f"••••{aid[-4:]}",
            account_type=account_type,
            status="open_requested",
            open_date=_fmt(open_date),
            ledger_balance=0,
            available_balance=0,
            hold_amount=0,
            interest_rate_bps=interest_rate_bps,
            apy_bps=apy_bps,
            minimum_balance_to_waive=self._bank().min_balance_to_waive,
            overdraft_coverage=overdraft_coverage,
            statement_cycle=statement_cycle,
            initial_disclosure_id="",
            created_at=self._now(),
            updated_at=self._now(),
        )
        self.config.deposit_accounts[aid] = acct
        disc_id = self._alloc_disc()
        disc = Disclosure(
            disclosure_id=disc_id,
            account_id=aid,
            account_type=account_type,
            apy_bps=apy_bps,
            interest_rate_bps=interest_rate_bps,
            compounding="daily",
            crediting="monthly",
            balance_computation="average_daily",
            fee_schedule=FeeSchedule(
                monthly_service=self._bank().monthly_service_fee,
                overdraft=self._bank().overdraft_fee,
                nsf=self._bank().nsf_fee,
            ),
            minimum_balance_required=self._bank().min_balance_to_waive,
            effective_date=_fmt(open_date),
        )
        self.config.disclosures[disc_id] = disc
        acct.initial_disclosure_id = disc_id
        if initial_deposit_amount > 0:
            txn = Transaction(
                transaction_id=self._alloc_txn(),
                account_id=aid,
                type="initial_deposit",
                amount=initial_deposit_amount,
                posted_date=_fmt(open_date),
                effective_date=_fmt(open_date),
                status="posted",
                descriptor="Initial deposit",
                created_at=self._now(),
            )
            self.config.transactions[txn.transaction_id] = txn
            acct.ledger_balance += initial_deposit_amount
        acct.status = "active"
        acct.available_balance = acct.ledger_balance - acct.hold_amount
        acct.updated_at = self._now()
        return acct

    def _pending_holds(self, account_id: str) -> List[FundsHold]:
        return [h for h in self.config.funds_holds.values()
                if h.account_id == account_id and h.status == "pending"]

    def _recompute_available(self, account: DepositAccount) -> None:
        pending = sum(h.amount for h in self._pending_holds(account.account_id))
        account.hold_amount = pending
        account.available_balance = account.ledger_balance - pending

    # ------------------------------------------------------------------ tools
    @tool
    def get_bank_profile(self) -> dict:
        """Return the singleton BankProfile with all statutory constants and the holiday calendar.

        Returns:
            The bank profile object.
        """
        b = self._bank()
        return {
            "object": "bank_profile",
            "bank_id": b.bank_id,
            "bank_name": b.bank_name,
            "default_currency": b.default_currency,
            "routing_number": b.routing_number,
            "business_day_calendar": b.business_day_calendar,
            "statement_schedule": b.statement_schedule,
            "reg_e_investigation_business_days": b.reg_e_investigation_business_days,
            "reg_e_extension_calendar_days": b.reg_e_extension_calendar_days,
            "reg_e_report_business_days": b.reg_e_report_business_days,
            "reg_e_ack_business_days": b.reg_e_ack_business_days,
            "reg_cc_next_day_amount": b.reg_cc_next_day_amount,
            "reg_cc_general_availability_day": b.reg_cc_general_availability_day,
            "reg_cc_exception_business_days": b.reg_cc_exception_business_days,
            "reg_cc_new_account_hold_days": b.reg_cc_new_account_hold_days,
            "reg_cc_large_deposit_threshold": b.reg_cc_large_deposit_threshold,
            "reg_cc_min_limit_usd": b.reg_cc_min_limit_usd,
            "overdraft_fee": b.overdraft_fee,
            "nsf_fee": b.nsf_fee,
            "monthly_service_fee": b.monthly_service_fee,
            "min_balance_to_waive": b.min_balance_to_waive,
            "max_report_reg_e_window_days": b.max_report_reg_e_window_days,
            "today": b.today,
        }

    @tool
    def get_reference_data(self, table: str) -> dict:
        """Return a controlled-vocabulary reference table.

        Args:
            table: Name of the reference table.

        Returns:
            The reference table rows.
        """
        rows = REFERENCE_TABLES.get(table)
        if rows is None:
            return self._err("invalid_reference_table", f"Unknown reference table '{table}'.", "table")
        return {"object": "reference_table", "table": table, "rows": rows}

    @tool
    def list_customers(self, q: Optional[str] = None, status: Optional[str] = None,
                       limit: int = 10, starting_after: Optional[str] = None) -> dict:
        """List customers matching optional filters with pagination.

        Args:
            q: Free-text search on full_name.
            status: active|deceased|inactive filter.
            limit: Max rows (1-100).
            starting_after: Opaque cursor (customer_id).

        Returns:
            A list envelope of customer objects.
        """
        limit = int(limit)
        valid_status = {"active", "deceased", "inactive"}
        if status is not None and status not in valid_status:
            return self._err("validation_error", f"Invalid status '{status}'.", "status")
        rows = []
        for cid in sorted(self.config.customers.keys()):
            cus = self.config.customers[cid]
            if starting_after and cid <= starting_after:
                continue
            if q and q.lower() not in cus.full_name.lower():
                continue
            if status and cus.status != status:
                continue
            rows.append({
                "object": "customer",
                "customer_id": cus.customer_id,
                "full_name": cus.full_name,
                "status": cus.status,
                "customer_type": cus.customer_type,
            })
        return {
            "object": "list",
            "url": "/v1/customers",
            "has_more": len(rows) > limit,
            "data": rows[:limit],
        }

    @tool
    def get_customer(self, customer_id: str) -> dict:
        """Return a single customer with their open deposits summary.

        Args:
            customer_id: cus_ identifier.

        Returns:
            The full customer record.
        """
        cus = self.config.customers.get(customer_id)
        if cus is None:
            return self._err("resource_missing", f"Customer '{customer_id}' not found.",
                             "customer_id", 404)
        return self._customer_payload(cus)

    def _customer_payload(self, cus: Customer) -> dict:
        open_accounts = [a for a in self.config.deposit_accounts.values()
                         if a.customer_id == cus.customer_id and a.status != "closed"]
        summary = [{
            "account_id": a.account_id,
            "account_type": a.account_type,
            "status": a.status,
            "ledger_balance": a.ledger_balance,
            "available_balance": a.available_balance,
        } for a in open_accounts]
        return {
            "object": "customer",
            "customer_id": cus.customer_id,
            "full_name": cus.full_name,
            "email": cus.email,
            "phone_masked": cus.phone_masked,
            "tax_id_masked": cus.tax_id_masked,
            "primary_address": cus.primary_address.model_dump(),
            "customer_type": cus.customer_type,
            "date_opened": cus.date_opened,
            "account_ids": list(cus.account_ids),
            "status": cus.status,
            "deposits": summary,
            "created_at": cus.created_at,
            "updated_at": cus.updated_at,
        }

    @tool
    def create_customer(self, full_name: str, email: str, phone_masked: str, tax_id_masked: str,
                        primary_address: dict, customer_type: str = "individual") -> dict:
        """Onboard a new consumer counterparty master record.

        Args:
            full_name: Legal name.
            email: Contact email.
            phone_masked: Masked phone number.
            tax_id_masked: Masked tax identifier.
            primary_address: Object with line1, city, state, postal, country.
            customer_type: individual|joint.

        Returns:
            The full customer record.
        """
        if not full_name or not email:
            return self._err("validation_error", "Missing required field ('full_name', 'email').",
                             "full_name")
        if customer_type not in ("individual", "joint"):
            return self._err("validation_error", f"Invalid customer_type '{customer_type}'.", "customer_type")
        try:
            addr = PrimaryAddress(**primary_address)
        except Exception:
            return self._err("validation_error",
                             "primary_address must contain line1, city, state, postal, country.",
                             "primary_address")
        cus_id = self._alloc_customer()
        ts = self._now()
        cus = Customer(
            customer_id=cus_id,
            full_name=full_name,
            email=email,
            phone_masked=phone_masked,
            tax_id_masked=tax_id_masked,
            primary_address=addr,
            customer_type=customer_type,
            date_opened=self._today().isoformat(),
            status="active",
            created_at=ts,
            updated_at=ts,
        )
        self.config.customers[cus_id] = cus
        return self._customer_payload(cus)

    @tool
    def list_deposit_accounts(self, customer_id: Optional[str] = None,
                              account_type: Optional[str] = None,
                              status: Optional[str] = None,
                              limit: int = 10,
                              starting_after: Optional[str] = None) -> dict:
        """List deposit accounts matching filters, each with derived available balance.

        Args:
            customer_id: Filter by owning customer.
            account_type: Account type filter.
            status: Account status filter.
            limit: Max rows (1-100).
            starting_after: Opaque cursor (account_id).

        Returns:
            A list envelope of account summaries.
        """
        limit = int(limit)
        valid_types = {"checking", "savings", "money_market", "certificate_of_deposit"}
        valid_status = {"open_requested", "active", "restricted", "frozen", "closed"}
        if account_type is not None and account_type not in valid_types:
            return self._err("validation_error", f"Invalid account_type '{account_type}'.", "account_type")
        if status is not None and status not in valid_status:
            return self._err("validation_error", f"Invalid status '{status}'.", "status")
        rows = []
        for aid in sorted(self.config.deposit_accounts.keys()):
            acct = self.config.deposit_accounts[aid]
            if starting_after and aid <= starting_after:
                continue
            if customer_id and acct.customer_id != customer_id:
                continue
            if account_type and acct.account_type != account_type:
                continue
            if status and acct.status != status:
                continue
            rows.append({
                "object": "deposit_account",
                "account_id": acct.account_id,
                "customer": acct.customer_id,
                "account_type": acct.account_type,
                "status": acct.status,
                "ledger_balance": acct.ledger_balance,
                "hold_amount": acct.hold_amount,
                "available_balance": acct.available_balance,
                "currency": acct.currency,
            })
        return {
            "object": "list",
            "url": "/v1/deposit_accounts",
            "has_more": len(rows) > limit,
            "data": rows[:limit],
        }

    @tool
    def get_deposit_account(self, account_id: str) -> dict:
        """Return the full account with balances, holds, claims, statements, disclosure, and transactions.

        Args:
            account_id: acct_ identifier.

        Returns:
            The complete account object.
        """
        acct = self.config.deposit_accounts.get(account_id)
        if acct is None:
            return self._err("resource_missing", f"Account '{account_id}' not found.", "account_id", 404)
        return self._account_payload_full(acct)

    def _account_payload_full(self, acct: DepositAccount) -> dict:
        self._recompute_available(acct)
        holds = [self._hold_payload(h) for h in self._pending_holds(acct.account_id)]
        claims = [c for c in self.config.reg_e_claims.values()
                  if c.account_id == acct.account_id and not c.terminal()]
        open_claims = sorted([self._claim_payload(c) for c in claims], key=lambda x: x["id"])
        statements = sorted(
            [self._statement_payload(s) for s in self.config.statements.values()
             if s.account_id == acct.account_id],
            key=lambda x: x["period_end"],
        )
        txns = sorted(
            [self._txn_payload(t) for t in self.config.transactions.values()
             if t.account_id == acct.account_id],
            key=lambda x: x["posted_date"],
        )
        disc = self.config.disclosures.get(acct.initial_disclosure_id)
        return {
            "object": "deposit_account",
            "account_id": acct.account_id,
            "customer_id": acct.customer_id,
            "account_number_masked": acct.account_number_masked,
            "account_type": acct.account_type,
            "status": acct.status,
            "open_date": acct.open_date,
            "closed_date": acct.closed_date,
            "ledger_balance": acct.ledger_balance,
            "available_balance": acct.available_balance,
            "hold_amount": acct.hold_amount,
            "currency": acct.currency,
            "interest_rate_bps": acct.interest_rate_bps,
            "apy_bps": acct.apy_bps,
            "minimum_balance_to_waive": acct.minimum_balance_to_waive,
            "overdraft_coverage": acct.overdraft_coverage,
            "freeze_reason": acct.freeze_reason,
            "statement_cycle": acct.statement_cycle,
            "last_statement_period_end": acct.last_statement_period_end,
            "initial_disclosure": disc.model_dump() if disc else None,
            "holds": holds,
            "claims": open_claims,
            "statements": statements,
            "transactions": txns,
            "created_at": acct.created_at,
            "updated_at": acct.updated_at,
        }

    @tool
    def create_deposit_account(self, customer_id: str, account_type: str = "checking",
                               interest_rate_bps: int = 50, apy_bps: int = 50,
                               statement_cycle: str = "monthly_first",
                               overdraft_coverage: str = "none",
                               initial_deposit_amount: int = 0,
                               metadata: Optional[dict] = None) -> dict:
        """Open a deposit account with an initial deposit and Reg DD disclosure snapshot.

        Args:
            customer_id: cus_ from create_customer/list_customers.
            account_type: checking|savings|money_market|certificate_of_deposit.
            interest_rate_bps: Annual interest rate basis points.
            apy_bps: Annual percentage yield basis points.
            statement_cycle: monthly_first|monthly_fifteenth|monthly_end.
            overdraft_coverage: none|standard.
            initial_deposit_amount: Opening deposit in minor units (>= 0).
            metadata: Free-form metadata; not used by logic.

        Returns:
            The new account with its initial disclosure.
        """
        valid_types = {"checking", "savings", "money_market", "certificate_of_deposit"}
        valid_cycles = {"monthly_first", "monthly_fifteenth", "monthly_end"}
        valid_od = {"none", "standard"}
        if account_type not in valid_types:
            return self._err("validation_error", f"Invalid account_type '{account_type}'.", "account_type")
        if statement_cycle not in valid_cycles:
            return self._err("validation_error", f"Invalid statement_cycle '{statement_cycle}'.", "statement_cycle")
        if overdraft_coverage not in valid_od:
            return self._err("validation_error", f"Invalid overdraft_coverage '{overdraft_coverage}'.", "overdraft_coverage")
        if interest_rate_bps < 0 or apy_bps < 0:
            return self._err("validation_error", "interest_rate_bps and apy_bps must be >= 0.", "interest_rate_bps")
        if initial_deposit_amount < 0:
            return self._err("validation_error", "initial_deposit_amount must be >= 0.", "initial_deposit_amount")
        cus = self.config.customers.get(customer_id)
        if cus is None:
            return self._err("resource_missing", f"Customer '{customer_id}' not found.", "customer_id", 404)
        if cus.status != "active":
            return self._err("customer_inactive",
                             f"Cannot open an account for a customer with status '{cus.status}'.", "customer_id")
        acct = self._make_account(
            customer_id=customer_id, account_type=account_type,
            interest_rate_bps=interest_rate_bps, apy_bps=apy_bps,
            statement_cycle=statement_cycle, overdraft_coverage=overdraft_coverage,
            initial_deposit_amount=initial_deposit_amount, open_date=self._today(),
        )
        cus.account_ids.append(acct.account_id)
        cus.updated_at = self._now()
        disc = self.config.disclosures[acct.initial_disclosure_id]
        return {
            "object": "deposit_account",
            "id": acct.account_id,
            "customer": acct.customer_id,
            "account_type": acct.account_type,
            "status": acct.status,
            "ledger_balance": acct.ledger_balance,
            "hold_amount": acct.hold_amount,
            "available_balance": acct.available_balance,
            "currency": acct.currency,
            "interest_rate_bps": acct.interest_rate_bps,
            "apy_bps": acct.apy_bps,
            "overdraft_coverage": acct.overdraft_coverage,
            "statement_cycle": acct.statement_cycle,
            "initial_disclosure": {
                "object": "disclosure",
                "disclosure_id": disc.disclosure_id,
                "account_type": disc.account_type,
                "apy_bps": disc.apy_bps,
                "interest_rate_bps": disc.interest_rate_bps,
                "compounding": disc.compounding,
                "crediting": disc.crediting,
                "balance_computation": disc.balance_computation,
                "minimum_balance_to_waive": disc.minimum_balance_required,
                "fee_schedule": disc.fee_schedule.model_dump(),
                "effective_date": disc.effective_date,
            },
            "created_at": acct.created_at,
        }

    @tool
    def record_deposit(self, account_id: str, amount: int, type: str = "deposit_cash",
                       check_source: Optional[str] = None, check_number: Optional[str] = None) -> dict:
        """Post a deposit credit and compute the Reg CC availability schedule.

        Args:
            account_id: Target account.
            amount: Positive minor units.
            type: deposit_check|deposit_cash|deposit_electronic|deposit_wire|deposit_transfer.
            check_source: Drawee label; required for deposit_check.
            check_number: Check number; required for deposit_check.

        Returns:
            The transaction plus spawned holds and updated account.
        """
        valid_types = {"deposit_check", "deposit_cash", "deposit_electronic", "deposit_wire", "deposit_transfer"}
        if type not in valid_types:
            return self._err("validation_error", f"Invalid deposit type '{type}'.", "type")
        if amount <= 0:
            return self._err("validation_error", "amount must be positive.", "amount")
        acct = self.config.deposit_accounts.get(account_id)
        if acct is None:
            return self._err("resource_missing", f"Account '{account_id}' not found.", "account_id", 404)
        if acct.status == "closed" or acct.status == "open_requested":
            return self._err("account_not_creditable", f"Account '{account_id}' status '{acct.status}' cannot accept deposits.",
                             "account_id", 403)
        if type == "deposit_check" and (not check_source or not check_number):
            missing = "check_source" if not check_source else "check_number"
            return self._err("validation_error", f"{missing} is required for deposit_check.", missing)
        today = self._today()
        holds = []
        if type == "deposit_check":
            next_day = self._bank().reg_cc_next_day_amount
            next_amount = min(amount, next_day)
            general_amount = amount - next_amount
            if next_amount > 0:
                holds.append(self._spawn_hold(
                    acct, type="next_day_component", amount=next_amount, placed=today,
                    release=BusinessDayCalendar.next_business_day(today),
                ))
            if general_amount > 0:
                holds.append(self._spawn_hold(
                    acct, type="general_portion", amount=general_amount, placed=today,
                    release=BusinessDayCalendar.add_business_days(today, self._bank().reg_cc_general_availability_day),
                ))
        txn = Transaction(
            transaction_id=self._alloc_txn(),
            account_id=acct.account_id,
            type=type,
            amount=amount,
            posted_date=today.isoformat(),
            effective_date=today.isoformat(),
            status="held" if holds and type == "deposit_check" else "posted",
            descriptor="Check deposit" if type == "deposit_check" else "Deposit",
            source_institution=check_source,
            check_number=check_number if type == "deposit_check" else None,
            created_at=self._now(),
        )
        self.config.transactions[txn.transaction_id] = txn
        acct.ledger_balance += amount
        self._recompute_available(acct)
        acct.updated_at = self._now()
        return {
            "object": "transaction",
            "id": txn.transaction_id,
            "account": acct.account_id,
            "type": txn.type,
            "amount": txn.amount,
            "effective_date": txn.effective_date,
            "posted_date": txn.posted_date,
            "status": txn.status,
            "source_institution": txn.source_institution,
            "check_number": txn.check_number,
            "holds": [self._hold_payload_simple(h) for h in holds],
        }

    def _spawn_hold(self, acct, type: str, amount: int, placed: date, release: date) -> FundsHold:
        hid = self._alloc_hold()
        hold = FundsHold(
            hold_id=hid,
            deposit_transaction_id="",
            account_id=acct.account_id,
            hold_type=type,
            amount=amount,
            placed_date=placed.isoformat(),
            release_date=release.isoformat(),
            notice_required=False,
            status="pending",
        )
        self.config.funds_holds[hid] = hold
        return hold

    def _hold_payload(self, h: FundsHold) -> dict:
        return {
            "object": "funds_hold",
            "id": h.hold_id,
            "account": h.account_id,
            "hold_type": h.hold_type,
            "amount": h.amount,
            "placed_date": h.placed_date,
            "release_date": h.release_date,
            "notice_required": h.notice_required,
            "notice_sent_date": h.notice_sent_date,
            "status": h.status,
            "released_amount": h.released_amount,
            "released_date": h.released_date,
        }

    def _hold_payload_simple(self, h: FundsHold) -> dict:
        return {
            "object": "funds_hold",
            "id": h.hold_id,
            "hold_type": h.hold_type,
            "amount": h.amount,
            "placed_date": h.placed_date,
            "release_date": h.release_date,
            "notice_required": h.notice_required,
            "status": h.status,
        }

    def _txn_payload(self, t: Transaction) -> dict:
        return {
            "object": "transaction",
            "transaction_id": t.transaction_id,
            "account": t.account_id,
            "type": t.type,
            "amount": t.amount,
            "effective_date": t.effective_date,
            "posted_date": t.posted_date,
            "status": t.status,
            "descriptor": t.descriptor,
            "source_institution": t.source_institution,
            "check_number": t.check_number,
            "hold_id": t.hold_id,
            "claim_ids": list(t.claim_ids),
            "created_at": t.created_at,
        }

    @tool
    def compute_funds_availability(self, account_id: Optional[str] = None, amount: Optional[int] = None,
                                   type: str = "deposit_check", new_account: bool = False) -> dict:
        """Dry-run Reg CC availability schedule for a prospective deposit.

        Args:
            account_id: Account for context.
            amount: Prospective deposit amount (minor units).
            type: deposit_check|deposit_cash|deposit_electronic|deposit_wire|deposit_transfer.
            new_account: Whether the account is within its first 30 days.

        Returns:
            The computed availability schedule.
        """
        valid_types = {"deposit_check", "deposit_cash", "deposit_electronic", "deposit_wire", "deposit_transfer"}
        if type not in valid_types:
            return self._err("validation_error", f"Invalid deposit type '{type}'.", "type")
        if amount is None or amount <= 0:
            return self._err("validation_error", "amount must be a positive integer.", "amount")
        today = self._today()
        if type != "deposit_check":
            return {
                "object": "availability_schedule",
                "account": account_id,
                "amount": amount,
                "type": type,
                "next_day_amount": amount,
                "next_day_release_date": BusinessDayCalendar.next_business_day(today).isoformat(),
                "general_portion_amount": 0,
                "general_release_date": None,
                "exception_hold": None,
                "notice_required": False,
            }
        next_day = self._bank().reg_cc_next_day_amount
        next_amount = min(amount, next_day)
        general_amount = amount - next_amount
        exception_hold = None
        if new_account:
            exception_hold = {
                "hold_type": "exception_new_account",
                "amount": general_amount,
                "release_date": BusinessDayCalendar.add_business_days(today, self._bank().reg_cc_new_account_hold_days).isoformat(),
            }
        elif amount > self._bank().reg_cc_large_deposit_threshold:
            exception_hold = {
                "hold_type": "exception_large",
                "amount": general_amount,
                "release_date": BusinessDayCalendar.add_business_days(today, self._bank().reg_cc_exception_business_days).isoformat(),
            }
        return {
            "object": "availability_schedule",
            "account": account_id,
            "amount": amount,
            "type": type,
            "next_day_amount": next_amount,
            "next_day_release_date": BusinessDayCalendar.next_business_day(today).isoformat(),
            "general_portion_amount": general_amount,
            "general_release_date": BusinessDayCalendar.add_business_days(today, self._bank().reg_cc_general_availability_day).isoformat(),
            "exception_hold": exception_hold,
            "notice_required": bool(exception_hold),
        }

    @tool
    def create_exception_hold(self, deposit_transaction_id: str, hold_type: str, amount: int,
                              notice_sent_date: str) -> dict:
        """Place a §229.13 exception hold on a check deposit.

        Args:
            deposit_transaction_id: The check deposit transaction.
            hold_type: exception_large|exception_new_account|exception_repeated_overdraft|exception_reasonable_cause.
            amount: Restricted minor units (portion above first $200).
            notice_sent_date: Reg CC notice date (YYYY-MM-DD).

        Returns:
            The posted FundsHold.
        """
        valid_types = {"exception_large", "exception_new_account", "exception_repeated_overdraft",
                       "exception_reasonable_cause"}
        if hold_type not in valid_types:
            return self._err("validation_error", f"Invalid hold_type '{hold_type}'.", "hold_type")
        if amount <= 0:
            return self._err("validation_error", "amount must be positive.", "amount")
        txn = self.config.transactions.get(deposit_transaction_id)
        if txn is None:
            return self._err("resource_missing", f"Transaction '{deposit_transaction_id}' not found.",
                             "deposit_transaction_id", 404)
        if txn.type != "deposit_check":
            return self._err("validation_error", "Exception holds apply only to check deposits.", "deposit_transaction_id")
        acct = self.config.deposit_accounts.get(txn.account_id)
        if acct is None:
            return self._err("resource_missing", f"Account '{txn.account_id}' not found.", "account_id", 404)
        if not notice_sent_date:
            return self._err("reg_cc_notice_missing",
                             f"An exception hold requires written notice by the end of the next business day; "
                             f"notice_sent_date is required for hold_type={hold_type}.", "notice_sent_date")
        deposited = txn.amount
        pl = _parse_date(txn.posted_date)
        if hold_type == "exception_large":
            if deposited <= self._bank().reg_cc_large_deposit_threshold:
                return self._err("reg_cc_exception_predicate_not_met",
                                 f"Large-deposit exception requires amount > threshold "
                                 f"({self._bank().reg_cc_large_deposit_threshold}); this deposit is {deposited}.",
                                 "deposit_transaction_id")
        elif hold_type == "exception_new_account":
            open_d = _parse_date(acct.open_date)
            if (pl - open_d).days > 30:
                return self._err("reg_cc_exception_predicate_not_met",
                                 "New-account exception applies only within the first 30 days of opening.",
                                 "deposit_transaction_id")
        elif hold_type == "exception_repeated_overdraft":
            has_overdraft = any(t.amount < 0 and t.type not in ("fee_nsf", "fee_overdraft")
                                for t in self.config.transactions.values()
                                if t.account_id == acct.account_id and t.type.startswith("withdrawal"))
            if not has_overdraft:
                return self._err("reg_cc_exception_predicate_not_met",
                                 "Repeated-overdraft exception requires an overdraft history on the account.",
                                 "deposit_transaction_id")
        elif hold_type == "exception_reasonable_cause":
            pass
        try:
            sent = _parse_date(notice_sent_date)
        except ValueError:
            return self._err("validation_error", f"Invalid notice_sent_date '{notice_sent_date}'.", "notice_sent_date")
        next_bd = BusinessDayCalendar.next_business_day(pl)
        if sent > next_bd:
            return self._err("reg_cc_notice_missing",
                             "Reg CC exception notice must be given by the end of the next business day after deposit.",
                             "notice_sent_date")
        release_days = (self._bank().reg_cc_new_account_hold_days if hold_type == "exception_new_account"
                        else self._bank().reg_cc_exception_business_days)
        release = BusinessDayCalendar.add_business_days(pl, release_days)
        hid = self._alloc_hold()
        hold = FundsHold(
            hold_id=hid,
            deposit_transaction_id=txn.transaction_id,
            account_id=acct.account_id,
            hold_type=hold_type,
            amount=amount,
            placed_date=txn.posted_date,
            release_date=release.isoformat(),
            notice_required=True,
            notice_sent_date=_fmt(sent),
            status="pending",
        )
        self.config.funds_holds[hid] = hold
        self._recompute_available(acct)
        acct.updated_at = self._now()
        return {
            "object": "funds_hold",
            "id": hold.hold_id,
            "deposit_transaction": txn.transaction_id,
            "account": acct.account_id,
            "hold_type": hold.hold_type,
            "amount": hold.amount,
            "placed_date": hold.placed_date,
            "release_date": hold.release_date,
            "notice_required": hold.notice_required,
            "notice_sent_date": hold.notice_sent_date,
            "status": hold.status,
        }

    @tool
    def release_funds_hold(self, hold_id: str, early_release: bool = False) -> dict:
        """Release a pending FundsHold, raising available_balance.

        Args:
            hold_id: The pending hold.
            early_release: Allow release before the scheduled date.

        Returns:
            The released hold.
        """
        hold = self.config.funds_holds.get(hold_id)
        if hold is None:
            return self._err("resource_missing", f"Hold '{hold_id}' not found.", "hold_id", 404)
        if hold.status != "pending":
            return self._err("hold_already_released", f"Hold '{hold_id}' is already {hold.status}.", "hold_id")
        today = self._today()
        release_date = _parse_date(hold.release_date)
        if today < release_date and not early_release:
            return self._err("hold_not_releasable",
                             f"Hold release_date {hold.release_date} has not been reached; use early_release "
                             f"to release before the scheduled date.", "hold_id")
        hold.status = "released"
        hold.released_amount = hold.amount
        hold.released_date = today.isoformat()
        acct = self.config.deposit_accounts.get(hold.account_id)
        if acct is not None:
            self._recompute_available(acct)
            acct.updated_at = self._now()
        return self._hold_payload(hold)

    @tool
    def list_funds_holds(self, account_id: Optional[str] = None, status: Optional[str] = None,
                         release_after: Optional[str] = None, limit: int = 10,
                         starting_after: Optional[str] = None) -> dict:
        """List FundsHolds by filters.

        Args:
            account_id: Filter by account.
            status: pending|released|partially_released.
            release_after: Only holds with release_date >= this date.
            limit: Max rows (1-100).
            starting_after: Opaque cursor.

        Returns:
            A list envelope of holds.
        """
        limit = int(limit)
        valid_status = {"pending", "released", "partially_released"}
        if status is not None and status not in valid_status:
            return self._err("validation_error", f"Invalid status '{status}'.", "status")
        if release_after:
            try:
                ra = _parse_date(release_after)
            except ValueError:
                return self._err("validation_error", f"Invalid release_after '{release_after}'.", "release_after")
        else:
            ra = None
        rows = []
        for hid in sorted(self.config.funds_holds.keys()):
            h = self.config.funds_holds[hid]
            if starting_after and hid <= starting_after:
                continue
            if account_id and h.account_id != account_id:
                continue
            if status and h.status != status:
                continue
            if ra and _parse_date(h.release_date) < ra:
                continue
            rows.append(self._hold_payload(h))
        return {
            "object": "list",
            "url": "/v1/funds_holds",
            "has_more": len(rows) > limit,
            "data": rows[:limit],
        }

    @tool
    def record_withdrawal(self, account_id: str, amount: int, type: str = "withdrawal_debit_card",
                          descriptor: Optional[str] = None) -> dict:
        """Post a debit against available_balance, enforcing overdraft/NSF posture.

        Args:
            account_id: Target account.
            amount: Positive minor units to withdraw.
            type: withdrawal_atm|withdrawal_debit_card|withdrawal_check_cleared|withdrawal_ach_debit|withdrawal_transfer.
            descriptor: Merchant/originator descriptor.

        Returns:
            The posted transaction(s).
        """
        valid_types = {"withdrawal_atm", "withdrawal_debit_card", "withdrawal_check_cleared",
                       "withdrawal_ach_debit", "withdrawal_transfer"}
        if type not in valid_types:
            return self._err("validation_error", f"Invalid withdrawal type '{type}'.", "type")
        if amount <= 0:
            return self._err("validation_error", "amount must be positive.", "amount")
        acct = self.config.deposit_accounts.get(account_id)
        if acct is None:
            return self._err("resource_missing", f"Account '{account_id}' not found.", "account_id", 404)
        if acct.status in ("restricted", "frozen"):
            return self._err("account_not_withdrawable",
                             f"Account '{account_id}' is {acct.status}; withdrawals are blocked.", "account_id", 403)
        if acct.status != "active":
            return self._err("account_not_withdrawable",
                             f"Account '{account_id}' status '{acct.status}' cannot withdraw.", "account_id", 403)
        today = self._today()
        self._recompute_available(acct)
        available = acct.available_balance
        posted = []
        if amount <= available:
            txn = self._post_txn(acct, type, -amount, today, descriptor=descriptor or "Withdrawal")
            posted.append(txn)
        else:
            if acct.overdraft_coverage == "standard":
                txn = self._post_txn(acct, type, -amount, today, descriptor=descriptor or "Withdrawal")
                posted.append(txn)
                fee = self._post_txn(acct, "fee_overdraft", -self._bank().overdraft_fee, today,
                                     descriptor="Overdraft fee")
                posted.append(fee)
            else:
                fee = self._post_txn(acct, "fee_nsf", -self._bank().nsf_fee, today,
                                     descriptor="NSF fee")
                posted.append(fee)
                acct.updated_at = self._now()
                self._recompute_available(acct)
                prim = fee
                return {
                    "object": "transaction",
                    "id": prim.transaction_id,
                    "account": acct.account_id,
                    "type": prim.type,
                    "amount": prim.amount,
                    "effective_date": prim.effective_date,
                    "posted_date": prim.posted_date,
                    "status": prim.status,
                    "descriptor": prim.descriptor,
                    "holds": [],
                    "declined": {
                        "type": type,
                        "amount": amount,
                        "reason": "insufficient_funds_no_overdraft_coverage",
                    },
                }
        acct.updated_at = self._now()
        self._recompute_available(acct)
        prim = posted[0]
        return {
            "object": "transaction",
            "id": prim.transaction_id,
            "account": acct.account_id,
            "type": prim.type,
            "amount": prim.amount,
            "effective_date": prim.effective_date,
            "posted_date": prim.posted_date,
            "status": prim.status,
            "descriptor": prim.descriptor,
            "holds": [],
            "additional_transactions": [self._txn_payload(t) for t in posted[1:]],
        }

    def _post_txn(self, acct, type: str, amount: int, date_posted: date,
                  descriptor: Optional[str] = None, source: Optional[str] = None,
                  check_number: Optional[str] = None) -> Transaction:
        txn = Transaction(
            transaction_id=self._alloc_txn(),
            account_id=acct.account_id,
            type=type,
            amount=amount,
            posted_date=date_posted.isoformat(),
            effective_date=date_posted.isoformat(),
            status="posted",
            descriptor=descriptor or "",
            source_institution=source,
            check_number=check_number,
            created_at=self._now(),
        )
        self.config.transactions[txn.transaction_id] = txn
        acct.ledger_balance += amount
        return txn

    @tool
    def record_reg_e_claim(self, account_id: str, disputed_transaction_id: str, error_type: str,
                           reported_amount: int, received_date: str,
                           received_via: str = "written") -> dict:
        """Open a §1005.11 consumer error claim against a posted transaction.

        Args:
            account_id: Account holding the disputed transaction.
            disputed_transaction_id: Posted transaction id.
            error_type: Reg E error type.
            reported_amount: Minor units in error.
            received_date: Day the notice was received.
            received_via: oral|written|electronic.

        Returns:
            The new Reg E claim.
        """
        valid_errors = {"unauthorized_transfer", "incorrect_amount", "amount_not_credited",
                        "transmitted_to_wrong_account", "consumer_error_not_processed",
                        "erroneous_documentation"}
        if error_type not in valid_errors:
            return self._err("validation_error", f"Invalid error_type '{error_type}'.", "error_type")
        if received_via not in ("oral", "written", "electronic"):
            return self._err("validation_error", f"Invalid received_via '{received_via}'.", "received_via")
        if reported_amount <= 0:
            return self._err("validation_error", "reported_amount must be positive.", "reported_amount")
        try:
            recv = _parse_date(received_date)
        except ValueError:
            return self._err("validation_error", f"Invalid received_date '{received_date}'.", "received_date")
        if recv > self._today():
            return self._err("validation_error", "received_date cannot be in the future.", "received_date")
        txn = self.config.transactions.get(disputed_transaction_id)
        if txn is None:
            return self._err("resource_missing", f"Transaction '{disputed_transaction_id}' not found.",
                             "disputed_transaction_id", 404)
        acct = self.config.deposit_accounts.get(account_id)
        if acct is None:
            return self._err("resource_missing", f"Account '{account_id}' not found.", "account_id", 404)
        if txn.account_id != acct.account_id:
            return self._err("validation_error", "Transaction does not belong to the given account.",
                             "disputed_transaction_id")
        if txn.status != "posted":
            return self._err("validation_error", "Only posted transactions can be disputed.", "disputed_transaction_id")
        open_on_txn = [c for c in self.config.reg_e_claims.values()
                       if c.disputed_transaction_id == txn.transaction_id and not c.terminal()]
        if open_on_txn:
            return self._err("reg_e_claim_already_open",
                             f"A claim is already open on transaction '{txn.transaction_id}'.",
                             "disputed_transaction_id")
        txn_date = _parse_date(txn.posted_date)
        if (recv - txn_date).days > self._bank().max_report_reg_e_window_days:
            return self._err("reg_e_window_expired",
                             "A consumer error notice must be received within 60 days of the offending "
                             "transaction; this claim is outside the window.", "disputed_transaction_id")
        bank = self._bank()
        ack_due = BusinessDayCalendar.add_business_days(recv, bank.reg_e_ack_business_days)
        insp_due = BusinessDayCalendar.add_business_days(recv, bank.reg_e_investigation_business_days)
        claim_id = self._alloc_claim()
        written_conf_due = None
        if received_via == "oral":
            written_conf_due = ack_due.isoformat()
        claim = RegEClaim(
            claim_id=claim_id,
            account_id=acct.account_id,
            customer_id=acct.customer_id,
            disputed_transaction_id=txn.transaction_id,
            error_type=error_type,
            reported_amount=reported_amount,
            received_date=_fmt(recv),
            commencement_note=received_via,
            written_confirmation_due_date=written_conf_due,
            acknowledge_due_date=ack_due.isoformat(),
            inspection_due_date=insp_due.isoformat(),
            status="received",
        )
        self.config.reg_e_claims[claim_id] = claim
        txn.claim_ids.append(claim_id)
        return self._claim_payload(claim)

    def _claim_payload(self, c: RegEClaim) -> dict:
        return {
            "object": "reg_e_claim",
            "id": c.claim_id,
            "account": c.account_id,
            "customer": c.customer_id,
            "disputed_transaction": c.disputed_transaction_id,
            "error_type": c.error_type,
            "reported_amount": c.reported_amount,
            "received_date": c.received_date,
            "commencement_note": c.commencement_note,
            "written_confirmation_due_date": c.written_confirmation_due_date,
            "acknowledge_due_date": c.acknowledge_due_date,
            "investigation_due_date": c.inspection_due_date,
            "extension_applied": c.extension_applied,
            "extended_due_date": c.extended_due_date,
            "provisional_credit_amount": c.provisional_credit_amount,
            "provisional_credit_date": c.provisional_credit_date,
            "resolution": c.resolution,
            "resolution_date": c.resolution_date,
            "report_due_date": c.report_due_date,
            "report_sent_date": c.report_sent_date,
            "explanation_ref": c.explanation_ref,
            "status": c.status,
        }

    @tool
    def acknowledge_reg_e_claim(self, claim_id: str,
                                reason: str = "investigation_will_exceed_10_business_days",
                                confirmation_requested: bool = False) -> dict:
        """Send the §1005.11(b) written acknowledgment and/or request written confirmation.

        Args:
            claim_id: The claim.
            reason: investigation_will_exceed_10_business_days|request_written_confirmation_of_oral_notice.
            confirmation_requested: Whether written confirmation is requested for an oral notice.

        Returns:
            The updated claim.
        """
        valid_reasons = {"investigation_will_exceed_10_business_days",
                         "request_written_confirmation_of_oral_notice"}
        if reason not in valid_reasons:
            return self._err("validation_error", f"Invalid reason '{reason}'.", "reason")
        claim = self.config.reg_e_claims.get(claim_id)
        if claim is None:
            return self._err("resource_missing", f"Claim '{claim_id}' not found.", "claim_id", 404)
        if claim.status != "received":
            return self._err("reg_e_claim_not_acknowledgeable",
                             f"Claim '{claim_id}' is not in status 'received'; cannot acknowledge.", "claim_id")
        if reason == "request_written_confirmation_of_oral_notice":
            if claim.commencement_note == "oral":
                ack_due = _parse_date(claim.acknowledge_due_date)
                claim.written_confirmation_due_date = ack_due.isoformat()
        claim.status = "acknowledged"
        return self._claim_payload(claim)

    @tool
    def issue_provisional_credit(self, claim_id: str, amount: Optional[int] = None) -> dict:
        """Post the §1005.11(c)(2)(i) provisional credit, enabling the 45-day extension.

        Args:
            claim_id: The claim.
            amount: Minor units to credit; defaults to reported_amount.

        Returns:
            The updated claim.
        """
        claim = self.config.reg_e_claims.get(claim_id)
        if claim is None:
            return self._err("resource_missing", f"Claim '{claim_id}' not found.", "claim_id", 404)
        if claim.status not in ("received", "acknowledged"):
            return self._err("reg_e_extension_unavailable",
                             f"Provisional credit can only be issued on a received/acknowledged claim, not '{claim.status}'.",
                             "claim_id")
        if claim.extension_applied or claim.provisional_credit_amount is not None:
            return self._err("reg_e_extension_unavailable", "Provisional credit already issued on this claim.", "claim_id")
        today = self._today()
        insp_due = _parse_date(claim.inspection_due_date)
        if today > insp_due:
            return self._err("reg_e_extension_unavailable",
                             "Cannot issue provisional credit after the 10-business-day investigation deadline has passed.",
                             "claim_id")
        acct = self.config.deposit_accounts.get(claim.account_id)
        if acct is None:
            return self._err("resource_missing", f"Account '{claim.account_id}' not found.", "account_id", 404)
        credit_amount = amount if amount is not None else claim.reported_amount
        if credit_amount <= 0:
            return self._err("validation_error", "amount must be positive.", "amount")
        self._post_txn(acct, "provisional_credit", credit_amount, today, descriptor="Reg E provisional credit")
        claim.provisional_credit_amount = credit_amount
        claim.provisional_credit_date = today.isoformat()
        claim.extension_applied = True
        bank = self._bank()
        claim.extended_due_date = BusinessDayCalendar.add_calendar_days(_parse_date(claim.received_date),
                                                                       bank.reg_e_extension_calendar_days).isoformat()
        claim.status = "provisional_credit_issued"
        self._recompute_available(acct)
        acct.updated_at = self._now()
        return self._claim_payload(claim)

    @tool
    def resolve_reg_e_claim(self, claim_id: str, resolution: str,
                            explanation_ref: Optional[str] = None) -> dict:
        """Conclude the §1005.11 investigation and post the resulting ledger correction.

        Args:
            claim_id: The claim.
            resolution: corrected|no_error|different_error.
            explanation_ref: Written explanation for no_error/different_error.

        Returns:
            The resolved claim plus resulting transactions.
        """
        valid_res = {"corrected", "no_error", "different_error"}
        if resolution not in valid_res:
            return self._err("validation_error", f"Invalid resolution '{resolution}'.", "resolution")
        claim = self.config.reg_e_claims.get(claim_id)
        if claim is None:
            return self._err("resource_missing", f"Claim '{claim_id}' not found.", "claim_id", 404)
        if claim.terminal():
            return self._err("reg_e_claim_already_resolved",
                             f"Claim '{claim_id}' is already {claim.status}.", "claim_id")
        if claim.status not in ("received", "acknowledged", "provisional_credit_issued"):
            return self._err("reg_e_claim_already_resolved",
                             f"Claim '{claim_id}' cannot be resolved from status '{claim.status}'.", "claim_id")
        bank = self._bank()
        acct = self.config.deposit_accounts.get(claim.account_id)
        if acct is None:
            return self._err("resource_missing", f"Account '{claim.account_id}' not found.", "account_id", 404)
        today = self._today()
        result_txns = []
        if resolution == "corrected":
            credit = abs(claim.reported_amount) if claim.reported_amount < 0 else claim.reported_amount
            txn = self._post_txn(acct, "reg_e_correction", credit, today,
                                 descriptor="Reg E correction - disputed transaction reversed")
            result_txns.append(txn)
            claim.resolution = "corrected"
            claim.status = "resolved_corrected"
        else:
            if not explanation_ref:
                return self._err("reg_e_explanation_required",
                                 "A written explanation is required for a no_error/different_error resolution.",
                                 "explanation_ref")
            if claim.provisional_credit_amount is not None:
                txn = self._post_txn(acct, "reverse_provisional_credit", -claim.provisional_credit_amount, today,
                                     descriptor="Reverse provisional credit")
                result_txns.append(txn)
            claim.resolution = resolution
            claim.status = "resolved_no_error"
        claim.resolution_date = today.isoformat()
        claim.report_due_date = BusinessDayCalendar.add_business_days(today, bank.reg_e_report_business_days).isoformat()
        claim.explanation_ref = explanation_ref
        self._recompute_available(acct)
        acct.updated_at = self._now()
        payload = self._claim_payload(claim)
        payload["resulting_transactions"] = [self._txn_payload(t) for t in result_txns]
        return payload

    @tool
    def send_reg_e_report(self, claim_id: str, explanation_ref: Optional[str] = None) -> dict:
        """Send the §1005.11(c)(3) written report, discharging the report deadline.

        Args:
            claim_id: The resolved claim.
            explanation_ref: Written explanation reference.

        Returns:
            The updated claim.
        """
        claim = self.config.reg_e_claims.get(claim_id)
        if claim is None:
            return self._err("resource_missing", f"Claim '{claim_id}' not found.", "claim_id", 404)
        if not claim.terminal():
            return self._err("reg_e_report_not_sendable",
                             f"Claim '{claim_id}' is not yet resolved; a written report may only follow a "
                             "terminal resolution.", "claim_id")
        if claim.report_sent_date is not None:
            return self._err("reg_e_report_already_sent",
                             f"Report already sent for claim '{claim_id}'.", "claim_id")
        claim.report_sent_date = self._today().isoformat()
        if explanation_ref is not None:
            claim.explanation_ref = explanation_ref
        return self._claim_payload(claim)

    @tool
    def list_reg_e_claims(self, account_id: Optional[str] = None, status: Optional[str] = None,
                          error_type: Optional[str] = None, due_before: Optional[str] = None,
                          limit: int = 10, starting_after: Optional[str] = None) -> dict:
        """List Reg E claims by filters.

        Args:
            account_id: Filter by account.
            status: Claim status filter.
            error_type: Filter by error type.
            due_before: Only claims with any due date < this date.
            limit: Max rows (1-100).
            starting_after: Opaque cursor.

        Returns:
            A list envelope of claims.
        """
        limit = int(limit)
        valid_status = {"received", "acknowledged", "provisional_credit_issued", "resolved_corrected",
                        "resolved_no_error", "closed"}
        valid_errors = {"unauthorized_transfer", "incorrect_amount", "amount_not_credited",
                        "transmitted_to_wrong_account", "consumer_error_not_processed",
                        "erroneous_documentation"}
        if status is not None and status not in valid_status:
            return self._err("validation_error", f"Invalid status '{status}'.", "status")
        if error_type is not None and error_type not in valid_errors:
            return self._err("validation_error", f"Invalid error_type '{error_type}'.", "error_type")
        due_before_d = None
        if due_before:
            try:
                due_before_d = _parse_date(due_before)
            except ValueError:
                return self._err("validation_error", f"Invalid due_before '{due_before}'.", "due_before")
        rows = []
        for cid in sorted(self.config.reg_e_claims.keys()):
            c = self.config.reg_e_claims[cid]
            if starting_after and cid <= starting_after:
                continue
            if account_id and c.account_id != account_id:
                continue
            if status and c.status != status:
                continue
            if error_type and c.error_type != error_type:
                continue
            if due_before_d:
                due_dates = [d for d in (c.acknowledge_due_date, c.inspection_due_date,
                                         c.extended_due_date, c.report_due_date) if d]
                if not any(_parse_date(d) < due_before_d for d in due_dates):
                    continue
            rows.append(self._claim_payload(c))
        return {
            "object": "list",
            "url": "/v1/reg_e_claims",
            "has_more": len(rows) > limit,
            "data": rows[:limit],
        }

    @tool
    def list_transactions(self, account_id: Optional[str] = None, type: Optional[str] = None,
                          posted_after: Optional[str] = None, limit: int = 10,
                          starting_after: Optional[str] = None) -> dict:
        """List posted transactions by filters.

        Args:
            account_id: Filter by account.
            type: Filter by transaction type.
            posted_after: Only transactions posted on/after this date.
            limit: Max rows (1-100).
            starting_after: Opaque cursor.

        Returns:
            A list envelope of transactions.
        """
        limit = int(limit)
        posted_after_d = None
        if posted_after:
            try:
                posted_after_d = _parse_date(posted_after)
            except ValueError:
                return self._err("validation_error", f"Invalid posted_after '{posted_after}'.", "posted_after")
        rows = []
        for tid in sorted(self.config.transactions.keys()):
            t = self.config.transactions[tid]
            if starting_after and tid <= starting_after:
                continue
            if account_id and t.account_id != account_id:
                continue
            if type and t.type != type:
                continue
            if posted_after_d and _parse_date(t.posted_date) < posted_after_d:
                continue
            rows.append(self._txn_payload(t))
        return {
            "object": "list",
            "url": "/v1/transactions",
            "has_more": len(rows) > limit,
            "data": rows[:limit],
        }

    # ---- statements --------------------------------------------------------
    def _statement_payload(self, s: Statement) -> dict:
        return {
            "object": "statement",
            "statement_id": s.statement_id,
            "account": s.account_id,
            "period_start": s.period_start,
            "period_end": s.period_end,
            "opening_balance": s.opening_balance,
            "closing_balance": s.closing_balance,
            "credits_total": s.credits_total,
            "debits_total": s.debits_total,
            "fees_total": s.fees_total,
            "interest_total": s.interest_total,
            "reg_e_error_notice_rights_included": s.reg_e_error_notice_rights_included,
            "disclosure_snapshot_ref": s.disclosure_snapshot_ref,
            "furnish_due_date": s.furnish_due_date,
            "furnished_date": s.furnished_date,
            "status": s.status,
        }

    def _furnish_due_date(self, period_end: date, cycle: str) -> date:
        if cycle == "monthly_first":
            ref = date(period_end.year, period_end.month, 15)
            nxt = ref
            while not BusinessDayCalendar.is_business_day(nxt):
                nxt += timedelta(days=1)
            return nxt
        return BusinessDayCalendar.add_business_days(period_end, 5)

    @tool
    def generate_statement(self, account_id: str, period_end: str) -> dict:
        """Generate the periodic Reg E/DD statement for an account.

        Args:
            account_id: Target account.
            period_end: Statement period end (YYYY-MM-DD).

        Returns:
            The generated statement.
        """
        try:
            pe = _parse_date(period_end)
        except (ValueError, TypeError):
            return self._err("validation_error", f"Invalid period_end '{period_end}'.", "period_end")
        acct = self.config.deposit_accounts.get(account_id)
        if acct is None:
            return self._err("resource_missing", f"Account '{account_id}' not found.", "account_id", 404)
        open_date = _parse_date(acct.open_date)
        if pe < open_date:
            return self._err("validation_error",
                             "period_end cannot be earlier than the account open date.", "period_end")
        if pe > self._today():
            return self._err("validation_error", "period_end cannot be in the future.", "period_end")
        if acct.last_statement_period_end and pe <= _parse_date(acct.last_statement_period_end):
            return self._err("statement_period_already_generated",
                             f"A statement for period ending {period_end} already exists on this account.",
                             "period_end")
        if acct.last_statement_period_end:
            ps = _parse_date(acct.last_statement_period_end) + timedelta(days=1)
        else:
            ps = open_date
        period_txns = [t for t in self.config.transactions.values()
                       if t.account_id == acct.account_id
                       and ps <= _parse_date(t.posted_date) <= pe]
        credits = sum(t.amount for t in period_txns if t.amount > 0)
        debits = sum(-t.amount for t in period_txns if t.amount < 0)
        fees = sum(-t.amount for t in period_txns
                   if t.amount < 0 and t.type.startswith("fee_"))
        interest = sum(t.amount for t in period_txns if t.type == "interest")
        prior_txns = [t for t in self.config.transactions.values()
                      if t.account_id == acct.account_id and _parse_date(t.posted_date) < ps]
        opening = sum(t.amount for t in prior_txns)
        closing = sum(t.amount for t in self.config.transactions.values()
                      if t.account_id == acct.account_id and _parse_date(t.posted_date) <= pe)
        snapshots = [StatementItem(transaction_id=t.transaction_id, type=t.type,
                                   amount=t.amount, posted_date=t.posted_date)
                     for t in sorted(period_txns, key=lambda x: x.posted_date)]
        stmt_id = self._alloc_stmt()
        furnish_due = self._furnish_due_date(pe, acct.statement_cycle)
        stmt = Statement(
            statement_id=stmt_id,
            account_id=acct.account_id,
            period_start=ps.isoformat(),
            period_end=pe.isoformat(),
            opening_balance=opening,
            closing_balance=closing,
            credits_total=credits,
            debits_total=debits,
            fees_total=fees,
            interest_total=interest,
            transactions=snapshots,
            reg_e_error_notice_rights_included=True,
            disclosure_snapshot_ref=acct.initial_disclosure_id,
            gap_date=pe.isoformat(),
            furnish_due_date=furnish_due.isoformat(),
            status="generated",
        )
        self.config.statements[stmt_id] = stmt
        acct.last_statement_period_end = pe.isoformat()
        acct.updated_at = self._now()
        payload = self._statement_payload(stmt)
        payload["transactions"] = [t.model_dump() for t in snapshots]
        return payload

    @tool
    def send_statement(self, statement_id: str) -> dict:
        """Mark a generated statement as furnished.

        Args:
            statement_id: The statement id.

        Returns:
            The furnished statement.
        """
        stmt = self.config.statements.get(statement_id)
        if stmt is None:
            return self._err("resource_missing", f"Statement '{statement_id}' not found.", "statement_id", 404)
        if stmt.status == "furnished":
            return self._err("statement_already_furnished",
                             f"Statement '{statement_id}' has already been furnished.", "statement_id")
        if stmt.status != "generated":
            return self._err("statement_not_furnishable",
                             f"Statement '{statement_id}' is in status '{stmt.status}'; cannot furnish.", "statement_id")
        stmt.status = "furnished"
        stmt.furnished_date = self._today().isoformat()
        return self._statement_payload(stmt)

    @tool
    def list_statements(self, account_id: Optional[str] = None, status: Optional[str] = None,
                        period_end_before: Optional[str] = None, limit: int = 10,
                        starting_after: Optional[str] = None) -> dict:
        """List statements by filters.

        Args:
            account_id: Filter by account.
            status: open|generated|furnished.
            period_end_before: Only statements with period_end < this date.
            limit: Max rows (1-100).
            starting_after: Opaque cursor.

        Returns:
            A list envelope of statements.
        """
        limit = int(limit)
        valid_status = {"open", "generated", "furnished"}
        if status is not None and status not in valid_status:
            return self._err("validation_error", f"Invalid status '{status}'.", "status")
        peb = None
        if period_end_before:
            try:
                peb = _parse_date(period_end_before)
            except ValueError:
                return self._err("validation_error", f"Invalid period_end_before '{period_end_before}'.", "period_end_before")
        rows = []
        for sid in sorted(self.config.statements.keys()):
            s = self.config.statements[sid]
            if starting_after and sid <= starting_after:
                continue
            if account_id and s.account_id != account_id:
                continue
            if status and s.status != status:
                continue
            if peb and _parse_date(s.period_end) >= peb:
                continue
            rows.append(self._statement_payload(s))
        return {
            "object": "list",
            "url": "/v1/statements",
            "has_more": len(rows) > limit,
            "data": rows[:limit],
        }

    # ---- restriction / freeze ----------------------------------------------
    @tool
    def manage_account_status(self, account_id: str, action: str, reason: Optional[str] = None) -> dict:
        """Transition an active account between open, restricted, and frozen statuses.

        This models a bank operator's control action (a fraud hold, freeze, or release)
        so restricted/frozen availability posture is reachable in the servicing core.

        Args:
            account_id: Target account.
            action: restrict|unrestrict|freeze|unfreeze.
            reason: Operator-supplied reason for restricted/frozen actions.

        Returns:
            The account with updated status and mandatory freeze_reason.
        """
        valid_actions = {"restrict", "unrestrict", "freeze", "unfreeze"}
        if action not in valid_actions:
            return self._err("validation_error", f"Invalid action '{action}'.", "action")
        acct = self.config.deposit_accounts.get(account_id)
        if acct is None:
            return self._err("resource_missing", f"Account '{account_id}' not found.", "account_id", 404)
        to_restricted = action in ("restrict", "freeze")
        if to_restricted:
            if acct.status == "closed":
                return self._err("account_not_manageable",
                                 f"Cannot {action} a closed account.", "account_id", 403)
            if not reason:
                return self._err("validation_error",
                                 f"reason is required for action='{action}'.", "reason")
            new_status = "restricted" if action == "restrict" else "frozen"
            acct.status = new_status
            acct.freeze_reason = reason
        else:
            if action == "unrestrict":
                if acct.status != "restricted":
                    return self._err("account_not_manageable",
                                     f"Account '{account_id}' is not restricted; cannot unrestrict.", "account_id", 403)
                acct.status = "active"
                acct.freeze_reason = None
            else:  # unfreeze
                if acct.status != "frozen":
                    return self._err("account_not_manageable",
                                     f"Account '{account_id}' is not frozen; cannot unfreeze.", "account_id", 403)
                acct.status = "active"
                acct.freeze_reason = None
        acct.updated_at = self._now()
        return {
            "object": "deposit_account",
            "account_id": acct.account_id,
            "customer": acct.customer_id,
            "account_type": acct.account_type,
            "status": acct.status,
            "freeze_reason": acct.freeze_reason,
            "ledger_balance": acct.ledger_balance,
            "hold_amount": acct.hold_amount,
            "available_balance": acct.available_balance,
            "currency": acct.currency,
            "updated_at": acct.updated_at,
        }

    # ---- closure -----------------------------------------------------------
    @tool
    def close_account(self, account_id: str, reason: str, payout_type: str = "transfer",
                      transfer_destination: Optional[str] = None) -> dict:
        """Close a deposit account by paying out available_balance.

        Args:
            account_id: Target account.
            reason: Closure reason.
            payout_type: transfer|check.
            transfer_destination: Destination account for transfer payout.

        Returns:
            The closed account with closing transaction and final statement.
        """
        acct = self.config.deposit_accounts.get(account_id)
        if acct is None:
            return self._err("resource_missing", f"Account '{account_id}' not found.", "account_id", 404)
        if acct.status != "active":
            return self._err("account_not_closable",
                             f"Account '{account_id}' status '{acct.status}' cannot be closed.", "account_id", 403)
        if payout_type not in ("transfer", "check"):
            return self._err("validation_error", f"Invalid payout_type '{payout_type}'.", "payout_type")
        if payout_type == "transfer" and not transfer_destination:
            return self._err("validation_error", "transfer_destination is required for payout_type=transfer.",
                             "transfer_destination")
        pending_exc = [h for h in self._pending_holds(account_id) if h.is_exception()]
        if pending_exc:
            return self._err("close_blocked_pending_hold",
                             "Cannot close account with an open exception hold; release the hold or resolve it first.",
                             "account_id")
        open_claims = [c for c in self.config.reg_e_claims.values()
                       if c.account_id == account_id and not c.terminal()]
        if open_claims:
            return self._err("close_blocked_pending_claim",
                             "Cannot close account with an open Reg E claim; resolve it first.", "account_id")
        self._recompute_available(acct)
        if acct.available_balance < 0:
            return self._err("account_not_closable",
                             "Account is overdrawn; resolve the negative balance before closing.", "account_id")
        today = self._today()
        payout = acct.available_balance
        closing = self._post_txn(
            acct,
            "withdrawal_transfer" if payout_type == "transfer" else "withdrawal_check_cleared",
            -payout, today,
            descriptor=f"Closing {('transfer' if payout_type=='transfer' else 'check')}",
            source=transfer_destination,
        )
        acct.status = "closed"
        acct.closed_date = today.isoformat()
        acct.updated_at = self._now()
        self._recompute_available(acct)
        stmt_id = self._alloc_stmt()
        ps = _parse_date(acct.open_date)
        if acct.last_statement_period_end:
            ps = _parse_date(acct.last_statement_period_end) + timedelta(days=1)
        ps = min(ps, today)
        period_txns = [t for t in self.config.transactions.values()
                       if t.account_id == acct.account_id and ps <= _parse_date(t.posted_date) <= today]
        credits = sum(t.amount for t in period_txns if t.amount > 0)
        debits = sum(-t.amount for t in period_txns if t.amount < 0)
        fees = sum(-t.amount for t in period_txns if t.amount < 0 and t.type.startswith("fee_"))
        interest = sum(t.amount for t in period_txns if t.type == "interest")
        stmt = Statement(
            statement_id=stmt_id,
            account_id=acct.account_id,
            period_start=ps.isoformat(),
            period_end=today.isoformat(),
            opening_balance=self._opening_at(acct, ps),
            closing_balance=0,
            credits_total=credits,
            debits_total=debits,
            fees_total=fees,
            interest_total=interest,
            transactions=[],
            reg_e_error_notice_rights_included=True,
            disclosure_snapshot_ref=acct.initial_disclosure_id,
            gap_date=today.isoformat(),
            furnish_due_date=self._furnish_due_date(today, acct.statement_cycle).isoformat(),
            status="generated",
        )
        self.config.statements[stmt_id] = stmt
        acct.last_statement_period_end = today.isoformat()
        return {
            "object": "deposit_account",
            "account_id": acct.account_id,
            "customer": acct.customer_id,
            "account_type": acct.account_type,
            "status": acct.status,
            "open_date": acct.open_date,
            "closed_date": acct.closed_date,
            "ledger_balance": acct.ledger_balance,
            "hold_amount": acct.hold_amount,
            "available_balance": acct.available_balance,
            "currency": acct.currency,
            "closing_transaction": {
                "transaction_id": closing.transaction_id,
                "type": closing.type,
                "amount": closing.amount,
            },
            "final_statement": {
                "statement_id": stmt.statement_id,
                "status": stmt.status,
            },
        }

    def _opening_at(self, acct, ps: date) -> int:
        return sum(t.amount for t in self.config.transactions.values()
                   if t.account_id == acct.account_id and _parse_date(t.posted_date) < ps)

    # ---- deadlines & compliance ---------------------------------------------
    def _deadline(self, kind: str, subject_type: str, subject_id: str, basis_date: date,
                  due_date: date, consequence: str, regulation: str, as_of: date,
                  satisfied: bool) -> dict:
        days_remaining = BusinessDayCalendar.business_days_between(as_of, due_date)
        if satisfied:
            status = "satisfied"
        elif due_date < as_of:
            status = "overdue"
        elif due_date == as_of:
            status = "due_today"
        else:
            status = "upcoming"
        return {
            "object": "deadline",
            "deadline_id": f"dl_{kind}_{subject_id}",
            "kind": kind,
            "subject_type": subject_type,
            "subject_id": subject_id,
            "basis_date": basis_date.isoformat(),
            "due_date": due_date.isoformat(),
            "days_remaining": days_remaining,
            "status": status,
            "consequence": consequence,
            "regulation": regulation,
        }

    def _build_deadlines(self, as_of: date):
        rows = []
        for hold in self.config.funds_holds.values():
            if hold.status != "pending":
                continue
            rows.append(self._deadline(
                "held-fund_release", "funds_hold", hold.hold_id,
                _parse_date(hold.placed_date), _parse_date(hold.release_date),
                "Reg CC availability must be released on schedule", "reg_cc", as_of,
                satisfied=False))
        for claim in self.config.reg_e_claims.values():
            ack = _parse_date(claim.acknowledge_due_date)
            insp = _parse_date(claim.inspection_due_date)
            rows.append(self._deadline(
                "reg_e_acknowledge", "reg_e_claim", claim.claim_id,
                _parse_date(claim.received_date), ack,
                "Reg E written acknowledgment must be provided within 10 business days",
                "reg_e", as_of, satisfied=claim.status not in ("received",)))
            target = _parse_date(claim.extended_due_date) if claim.extension_applied else insp
            rows.append(self._deadline(
                "reg_e_investigation", "reg_e_claim", claim.claim_id,
                _parse_date(claim.received_date), target,
                "Reg E investigation must be concluded within the permitted window", "reg_e", as_of,
                satisfied=claim.terminal()))
            if claim.report_due_date:
                rows.append(self._deadline(
                    "reg_e_report", "reg_e_claim", claim.claim_id,
                    _parse_date(claim.resolution_date) if claim.resolution_date else _parse_date(claim.received_date),
                    _parse_date(claim.report_due_date),
                    "Reg E written report must be sent within 3 business days of resolution",
                    "reg_e", as_of, satisfied=claim.report_sent_date is not None))
        for stmt in self.config.statements.values():
            if stmt.status == "open":
                continue
            rows.append(self._deadline(
                "statement_furnish", "statement", stmt.statement_id,
                _parse_date(stmt.period_end), _parse_date(stmt.furnish_due_date),
                "Reg DD periodic statement must be furnished within the disclosed cycle",
                "reg_dd", as_of, satisfied=stmt.status == "furnished"))
        return rows

    @tool
    def list_deadlines(self, kind: Optional[str] = None, subject_type: Optional[str] = None,
                       subject_id: Optional[str] = None, horizon_days: int = 30,
                       as_of: Optional[str] = None, include_overdue: bool = True) -> dict:
        """Derive the dated-obligation inventory.

        Args:
            kind: held-fund_release|reg_e_report|reg_e_acknowledge|statement_furnish|closure_hold|fee.
            subject_type: deposit_account|reg_e_claim|funds_hold|statement.
            subject_id: Filter to one subject record.
            horizon_days: Only deadlines within this many business days.
            as_of: Computation date; defaults to BankProfile.today.
            include_overdue: Include overdue deadlines.

        Returns:
            A list envelope of deadline rows.
        """
        if as_of:
            try:
                as_of_date = _parse_date(as_of)
            except ValueError:
                return self._err("validation_error", f"Invalid as_of '{as_of}'.", "as_of")
        else:
            as_of_date = self._today()
        rows = self._build_deadlines(as_of_date)
        result = []
        for r in rows:
            if kind and r["kind"] != kind:
                continue
            if subject_type and r["subject_type"] != subject_type:
                continue
            if subject_id and r["subject_id"] != subject_id:
                continue
            if not include_overdue and r["status"] == "overdue":
                continue
            if r["status"] in ("overdue", "due_today", "satisfied"):
                result.append(r)
                continue
            if r["days_remaining"] <= horizon_days:
                result.append(r)
        result.sort(key=lambda x: (x["due_date"], x["kind"]))
        return {
            "object": "list",
            "url": "/v1/deadlines",
            "has_more": False,
            "data": result,
        }

    @tool
    def check_compliance(self, as_of_date: Optional[str] = None, horizon_days: int = 7) -> dict:
        """Sweep every statutory clock and return violations/warnings.

        Args:
            as_of_date: Compliance check date; defaults to BankProfile.today.
            horizon_days: Surface upcoming obligations within this many days.

        Returns:
            A compliance report.
        """
        if as_of_date:
            try:
                as_of = _parse_date(as_of_date)
            except ValueError:
                return self._err("validation_error", f"Invalid as_of_date '{as_of_date}'.", "as_of_date")
        else:
            as_of = self._today()
        violations = []
        warnings = []
        for hold in self.config.funds_holds.values():
            if hold.status == "pending" and _parse_date(hold.release_date) < as_of:
                violations.append({
                    "severity": "critical",
                    "code": "reg_cc_hold_overdue",
                    "message": f"Reg CC hold {hold.hold_id} release_date {hold.release_date} passed and not released.",
                    "citation": "12 CFR §229.13(d)",
                    "subject_type": "funds_hold",
                    "subject_id": hold.hold_id,
                    "consequence": "Reg CC availability violation; consumer exposure.",
                })
            elif hold.status == "pending" and _parse_date(hold.release_date) <= BusinessDayCalendar.add_business_days(as_of, horizon_days):
                warnings.append({
                    "severity": "warning",
                    "code": "reg_cc_hold_upcoming_release",
                    "message": f"Reg CC hold {hold.hold_id} releases {hold.release_date}.",
                    "citation": "12 CFR §229.12",
                    "subject_type": "funds_hold",
                    "subject_id": hold.hold_id,
                    "consequence": "Release on schedule to comply.",
                })
        for claim in self.config.reg_e_claims.values():
            if not claim.terminal():
                ack = _parse_date(claim.acknowledge_due_date)
                insp_d = _parse_date(claim.inspection_due_date)
                target = _parse_date(claim.extended_due_date) if claim.extension_applied else insp_d
                if ack < as_of:
                    violations.append({
                        "severity": "critical",
                        "code": "reg_e_ack_overdue",
                        "message": f"Reg E acknowledgment due {claim.acknowledge_due_date} passed for "
                                   f"claim {claim.claim_id} (received {claim.received_date}).",
                        "citation": "12 CFR §1005.11(b)",
                        "subject_type": "reg_e_claim",
                        "subject_id": claim.claim_id,
                        "consequence": "Regulatory exposure.",
                    })
                if target < as_of:
                    violations.append({
                        "severity": "critical",
                        "code": "reg_e_investigation_overdue",
                        "message": f"Reg E investigation due {target.isoformat()} passed for "
                                   f"claim {claim.claim_id} (received {claim.received_date}).",
                        "citation": "12 CFR §1005.11(b)(1)",
                        "subject_type": "reg_e_claim",
                        "subject_id": claim.claim_id,
                        "consequence": "Consumer liability applies; regulatory exposure.",
                    })
            if claim.report_due_date and claim.report_sent_date is None and _parse_date(claim.report_due_date) < as_of:
                violations.append({
                    "severity": "warning",
                    "code": "reg_e_report_overdue",
                    "message": f"Reg E report due {claim.report_due_date} passed for claim {claim.claim_id}.",
                    "citation": "12 CFR §1005.11(c)(3)",
                    "subject_type": "reg_e_claim",
                    "subject_id": claim.claim_id,
                    "consequence": "Written report not sent within 3 business days.",
                })
        for stmt in self.config.statements.values():
            if stmt.status == "generated" and _parse_date(stmt.furnish_due_date) < as_of:
                violations.append({
                    "severity": "warning",
                    "code": "reg_dd_statement_overdue",
                    "message": f"Statement {stmt.statement_id} (period_end {stmt.period_end}) "
                               f"furnish due {stmt.furnish_due_date} passed.",
                    "citation": "12 CFR §1030.6",
                    "subject_type": "statement",
                    "subject_id": stmt.statement_id,
                    "consequence": "Reg DD periodic statement obligation unmet.",
                })
        for acct in self.config.deposit_accounts.values():
            pending = sum(h.amount for h in self.config.funds_holds.values()
                          if h.account_id == acct.account_id and h.status == "pending")
            expected = acct.ledger_balance - pending
            if acct.available_balance != expected:
                violations.append({
                    "severity": "critical",
                    "code": "available_balance_mismatch",
                    "message": f"Account {acct.account_id}: available_balance {acct.available_balance} "
                               f"!= ledger_balance {acct.ledger_balance} - holds {pending} = {expected}.",
                    "citation": "G1 invariant",
                    "subject_type": "deposit_account",
                    "subject_id": acct.account_id,
                    "consequence": "Ledger integrity violation.",
                })
            if acct.status != "closed":
                disc = self.config.disclosures.get(acct.initial_disclosure_id)
                if disc is None:
                    violations.append({
                        "severity": "critical",
                        "code": "reg_dd_disclosure_missing",
                        "message": f"Open account {acct.account_id} lacks an initial Reg DD disclosure.",
                        "citation": "12 CFR §1030.4",
                        "subject_type": "deposit_account",
                        "subject_id": acct.account_id,
                        "consequence": "Reg DD disclosure obligation unmet.",
                    })
        return {
            "object": "compliance_report",
            "as_of": as_of.isoformat(),
            "violations": violations,
            "warnings": warnings,
            "summary": {
                "total_violations": len(violations),
                "total_warnings": len(warnings),
            },
        }


TOOL_CLASS = DepositAccountServicingCore