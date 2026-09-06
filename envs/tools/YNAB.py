"""YNAB (You Need A Budget) API environment.

Faithful reproduction of the YNAB v1 API surface for a seeded "Kyoto 2026"
plan. All monetary amounts are milliunits (1,000 milliunits = 1 currency unit).
State lives entirely in ``self.config`` (a Pydantic v2 model); every mutation is
deterministic and observable through the exposed read tools.
"""

from calendar import monthrange
from datetime import date, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

SAVE_ACCOUNT_TYPES = frozenset(
    {"checking", "savings", "cash", "creditCard", "otherAsset", "otherLiability"}
)

FREQUENCIES = frozenset(
    {
        "never", "daily", "weekly", "everyOtherWeek", "twiceAMonth", "every4Weeks",
        "monthly", "everyOtherMonth", "every3Months", "every4Months", "twiceAYear",
        "yearly", "everyOtherYear", "every3Years",
    }
)

TRANSACTION_FLAG_COLORS = frozenset({"red", "orange", "yellow", "green", "blue", "purple"})

CLEARED_STATUSES = frozenset({"cleared", "uncleared", "reconciled"})


class YnabError(Exception):
    """Internal controlled error carrying the YNAB error envelope."""

    def __init__(self, error_id: str, name: str, detail: str) -> None:
        super().__init__(detail)
        self.error = {"error": {"id": error_id, "name": name, "detail": detail}}


# Sentinel used to distinguish "parameter omitted" from "explicit null" on
# optional update fields (most importantly goal_target=null removes a target).
# A string is used so the default stays JSON-serializable for tool introspection.
_UNSET = "__UNSET__"


# ---------------------------------------------------------------------------
# Database schema (Pydantic v2 models)
# ---------------------------------------------------------------------------


class CurrencyFormat(BaseModel):
    """Currency display settings."""

    iso_code: str = Field(default="USD", description="ISO 4217 currency code")
    example_format: str = Field(default="$1,234.56", description="Example formatted amount")
    decimal_digits: int = Field(default=2, ge=0, description="Number of decimal digits")
    decimal_separator: str = Field(default=".", description="Decimal separator character")
    symbol_first: bool = Field(default=True, description="Whether the currency symbol precedes the amount")
    group_separator: str = Field(default=",", description="Thousands group separator")
    currency_symbol: str = Field(default="$", description="Currency symbol")
    display_symbol: bool = Field(default=True, description="Whether to display the currency symbol")


class DateFormat(BaseModel):
    """Date display settings."""

    format: str = Field(default="MM/DD/YYYY", description="Date display format")


class Account(BaseModel):
    """A cash, bank, savings, credit, or liability account owned by the plan."""

    id: str = Field(..., description="Account UUID")
    name: str = Field(..., description="Account display name")
    type: str = Field(..., description="Account type (one of the AccountType values)")
    on_budget: bool = Field(default=True, description="Whether the account participates in the budget")
    closed: bool = Field(default=False, description="Whether the account is closed")
    note: Optional[str] = Field(default=None, description="Optional account note")
    balance: int = Field(default=0, description="Account balance in milliunits")
    cleared_balance: int = Field(default=0, description="Cleared portion of the balance in milliunits")
    uncleared_balance: int = Field(default=0, description="Uncleared portion of the balance in milliunits")
    transfer_payee_id: Optional[str] = Field(default=None, description="Payee id used to transfer money to this account")
    direct_import_linked: bool = Field(default=False, description="Whether direct import is linked")
    direct_import_in_error: bool = Field(default=False, description="Whether direct import is in error")
    last_reconciled_at: Optional[str] = Field(default=None, description="ISO-8601 timestamp of last reconciliation")
    debt_original_balance: Optional[int] = Field(default=None, description="Original balance for debt accounts in milliunits")
    debt_interest_rates: Optional[Dict[str, float]] = Field(default=None, description="Debt interest rates")
    debt_minimum_payments: Optional[Dict[str, float]] = Field(default=None, description="Debt minimum payment schedule")
    debt_escrow_amounts: Optional[Dict[str, float]] = Field(default=None, description="Debt escrow amounts")
    deleted: bool = Field(default=False, description="Deleted accounts are only returned in delta responses")
    knowledge: int = Field(default=0, ge=0, description="Server knowledge at last mutation")
    balance_formatted: Optional[str] = Field(default=None, description="Formatted balance")
    balance_currency: Optional[float] = Field(default=None, description="Balance in currency units")
    cleared_balance_formatted: Optional[str] = Field(default=None, description="Formatted cleared balance")
    cleared_balance_currency: Optional[float] = Field(default=None, description="Cleared balance in currency units")
    uncleared_balance_formatted: Optional[str] = Field(default=None, description="Formatted uncleared balance")
    uncleared_balance_currency: Optional[float] = Field(default=None, description="Uncleared balance in currency units")


class CategoryGroup(BaseModel):
    """A column header in the budget grid grouping categories."""

    id: str = Field(..., description="Category group UUID")
    name: str = Field(..., description="Group name, max 50 characters")
    hidden: bool = Field(default=False, description="Whether the group is hidden")
    internal: bool = Field(default=False, description="Whether the group is internal")
    deleted: bool = Field(default=False, description="Deleted groups are only returned in delta responses")
    knowledge: int = Field(default=0, ge=0, description="Server knowledge at last mutation")


class Category(BaseModel):
    """A row in the budget grid; carries monthly amounts and savings target fields."""

    id: str = Field(..., description="Category UUID")
    category_group_id: str = Field(..., description="Owning category group UUID")
    category_group_name: Optional[str] = Field(default=None, description="Owning group display name")
    name: str = Field(..., description="Category display name")
    hidden: bool = Field(default=False, description="Whether the category is hidden")
    internal: bool = Field(default=False, description="Whether the category is internal")
    note: Optional[str] = Field(default=None, description="Optional category note")
    original_category_group_id: Optional[str] = Field(default=None, description="Deprecated; always null")
    budgeted: int = Field(default=0, description="Assigned amount for the month in milliunits")
    activity: int = Field(default=0, description="Transaction activity for the month in milliunits")
    balance: int = Field(default=0, description="Available amount for the month in milliunits")
    goal_type: Optional[str] = Field(default=None, description="Target type: TB, TBD, MF, or NEED")
    goal_needs_whole_amount: Optional[bool] = Field(default=None, description="NEED rollover flag: true=Set Aside, false=Refill")
    goal_day: Optional[int] = Field(default=None, description="Day of month used by recurring targets")
    goal_cadence: Optional[int] = Field(default=None, description="Target cadence 0-14")
    goal_cadence_frequency: Optional[int] = Field(default=None, description="Cadence frequency")
    goal_creation_month: Optional[str] = Field(default=None, description="Month the target was created, YYYY-MM-01")
    goal_target: Optional[int] = Field(default=None, description="Target amount in milliunits")
    goal_target_month: Optional[str] = Field(default=None, description="Deprecated target month")
    goal_target_date: Optional[str] = Field(default=None, description="Target completion date, YYYY-MM-DD")
    goal_percentage_complete: Optional[int] = Field(default=None, description="Computed target completion percentage")
    goal_months_to_budget: Optional[int] = Field(default=None, description="Months remaining to reach the target")
    goal_under_funded: Optional[int] = Field(default=None, description="Computed amount still needed to satisfy the target")
    goal_overall_funded: Optional[int] = Field(default=None, description="Computed overall amount funded toward the target")
    goal_overall_left: Optional[int] = Field(default=None, description="Computed overall amount left to fund the target")
    goal_snoozed_at: Optional[str] = Field(default=None, description="ISO-8601 timestamp when the target was snoozed")
    goal_frequency: Optional[str] = Field(default=None, description="Recurring frequency for NEED targets")
    deleted: bool = Field(default=False, description="Deleted categories are only returned in delta responses")
    knowledge: int = Field(default=0, ge=0, description="Server knowledge at last mutation")
    budgeted_formatted: Optional[str] = Field(default=None, description="Formatted budgeted amount")
    budgeted_currency: Optional[float] = Field(default=None, description="Budgeted amount in currency units")
    activity_formatted: Optional[str] = Field(default=None, description="Formatted activity amount")
    activity_currency: Optional[float] = Field(default=None, description="Activity amount in currency units")
    balance_formatted: Optional[str] = Field(default=None, description="Formatted available amount")
    balance_currency: Optional[float] = Field(default=None, description="Available amount in currency units")
    goal_target_formatted: Optional[str] = Field(default=None, description="Formatted goal target")
    goal_target_currency: Optional[float] = Field(default=None, description="Goal target in currency units")
    goal_under_funded_formatted: Optional[str] = Field(default=None, description="Formatted goal under-funded amount")
    goal_under_funded_currency: Optional[float] = Field(default=None, description="Goal under-funded amount in currency units")
    goal_overall_funded_formatted: Optional[str] = Field(default=None, description="Formatted overall funded target amount")
    goal_overall_funded_currency: Optional[float] = Field(default=None, description="Overall funded target amount in currency units")
    goal_overall_left_formatted: Optional[str] = Field(default=None, description="Formatted overall left target amount")
    goal_overall_left_currency: Optional[float] = Field(default=None, description="Overall left target amount in currency units")


class Payee(BaseModel):
    """A counterparty on transactions; transfer payees connect to accounts."""

    id: str = Field(..., description="Payee UUID")
    name: str = Field(..., description="Payee display name")
    transfer_account_id: Optional[str] = Field(default=None, description="Destination account UUID for transfer payees")
    deleted: bool = Field(default=False, description="Deleted payees are only returned in delta responses")
    knowledge: int = Field(default=0, ge=0, description="Server knowledge at last mutation")


class SubTransaction(BaseModel):
    """One leg of a split transaction."""

    id: str = Field(..., description="Subtransaction UUID")
    date: str = Field(..., description="Transaction date")
    amount: int = Field(..., description="Signed amount in milliunits")
    memo: Optional[str] = Field(default=None, description="Optional memo")
    cleared: str = Field(default="cleared", description="Cleared status")
    approved: bool = Field(default=False, description="Approval state")
    account_id: str = Field(..., description="Owning account UUID")
    payee_id: Optional[str] = Field(default=None, description="Optional payee UUID")
    payee_name: Optional[str] = Field(default=None, description="Optional resolved payee name")
    category_id: Optional[str] = Field(default=None, description="Category UUID")
    parent_transaction_id: Optional[str] = Field(default=None, description="Parent transaction UUID")
    deleted: bool = Field(default=False, description="Deleted flag")
    knowledge: int = Field(default=0, ge=0, description="Server knowledge at last mutation")


class Transaction(BaseModel):
    """A movement of money in/out of an account, categorized to a category."""

    id: str = Field(..., description="Transaction UUID")
    date: str = Field(..., description="ISO transaction date")
    amount: int = Field(..., description="Signed amount in milliunits; inflows positive, outflows negative")
    memo: Optional[str] = Field(default=None, description="Optional memo")
    cleared: str = Field(default="cleared", description="cleared, uncleared, or reconciled")
    approved: bool = Field(default=False, description="Approval state")
    flag_color: Optional[str] = Field(default=None, description="Optional red, orange, yellow, green, blue, or purple")
    flag_name: Optional[str] = Field(default=None, description="Optional custom flag name")
    account_id: str = Field(..., description="Owning account UUID")
    payee_id: Optional[str] = Field(default=None, description="Payee UUID; a transfer payee makes this a transfer")
    category_id: Optional[str] = Field(default=None, description="Category UUID; null with subtransactions means a split parent")
    transfer_account_id: Optional[str] = Field(default=None, description="Destination account for transfers")
    transfer_transaction_id: Optional[str] = Field(default=None, description="Paired transaction UUID for transfers")
    matched_transaction_id: Optional[str] = Field(default=None, description="Matched transaction UUID")
    import_payee_name: Optional[str] = Field(default=None, description="Imported payee name")
    import_payee_name_original: Optional[str] = Field(default=None, description="Original imported payee name")
    debt_transaction_type: Optional[str] = Field(default=None, description="Debt transaction type")
    deleted: bool = Field(default=False, description="Deleted transactions are only returned in delta responses")
    type: str = Field(default="transaction", description="transaction or subtransaction")
    parent_transaction_id: Optional[str] = Field(default=None, description="Parent transaction UUID for split legs")
    subtransactions: List[SubTransaction] = Field(default_factory=list, description="Split legs")
    import_id: Optional[str] = Field(default=None, description="Import id used for duplicate detection")
    knowledge: int = Field(default=0, ge=0, description="Server knowledge at last mutation")


class ScheduledTransaction(BaseModel):
    """A future-dated recurring transaction."""

    id: str = Field(..., description="Scheduled transaction UUID")
    date_first: str = Field(..., description="First occurrence date, YYYY-MM-DD")
    date_next: str = Field(..., description="Next occurrence date; advances by frequency")
    frequency: str = Field(..., description="Recurring frequency enum")
    amount: int = Field(..., description="Signed amount in milliunits; outflows negative")
    memo: Optional[str] = Field(default=None, description="Optional memo")
    flag_color: Optional[str] = Field(default=None, description="Optional flag color")
    flag_name: Optional[str] = Field(default=None, description="Optional custom flag name")
    account_id: str = Field(..., description="Account UUID from which the recurring transaction posts")
    payee_id: Optional[str] = Field(default=None, description="Optional payee UUID")
    category_id: Optional[str] = Field(default=None, description="Optional category UUID")
    subtransactions: List[SubTransaction] = Field(default_factory=list, description="Split legs")
    deleted: bool = Field(default=False, description="Deleted schedules are only returned in delta responses")
    knowledge: int = Field(default=0, ge=0, description="Server knowledge at last mutation")


class MoneyMovement(BaseModel):
    """Read-only log of a category-to-category reallocation."""

    id: str = Field(..., description="Money movement UUID")
    month: str = Field(..., description="Month the movement occurred, YYYY-MM-01")
    moved_at: str = Field(..., description="ISO-8601 UTC timestamp when the movement occurred")
    note: Optional[str] = Field(default=None, description="Optional note")
    money_movement_group_id: Optional[str] = Field(default=None, description="Group UUID for batched movements")
    performed_by_user_id: Optional[str] = Field(default=None, description="User UUID who performed the movement")
    from_category_id: Optional[str] = Field(default=None, description="Source category UUID")
    to_category_id: Optional[str] = Field(default=None, description="Destination category UUID")
    amount: int = Field(..., description="Amount moved in milliunits")
    deleted: bool = Field(default=False, description="Deleted flag")
    knowledge: int = Field(default=0, ge=0, description="Server knowledge at last mutation")


class MonthSummary(BaseModel):
    """One month of the budget grid with aggregated totals."""

    month: str = Field(..., description="First day of the month, YYYY-MM-01")
    note: Optional[str] = Field(default=None, description="Optional month note")
    income: int = Field(default=0, description="Total inflow to Inflow: Ready to Assign, milliunits")
    budgeted: int = Field(default=0, description="Total assigned across categories, milliunits")
    activity: int = Field(default=0, description="Total transaction activity excluding Ready to Assign, milliunits")
    to_be_budgeted: int = Field(default=0, description="Ready to Assign available, milliunits")
    age_of_money: Optional[int] = Field(default=None, description="Age of money in days")
    deleted: bool = Field(default=False, description="Deleted months are only returned in delta responses")
    income_formatted: Optional[str] = Field(default=None, description="Formatted income")
    income_currency: Optional[float] = Field(default=None, description="Income in currency units")
    budgeted_formatted: Optional[str] = Field(default=None, description="Formatted budgeted total")
    budgeted_currency: Optional[float] = Field(default=None, description="Budgeted total in currency units")
    activity_formatted: Optional[str] = Field(default=None, description="Formatted activity total")
    activity_currency: Optional[float] = Field(default=None, description="Activity total in currency units")
    to_be_budgeted_formatted: Optional[str] = Field(default=None, description="Formatted Ready to Assign")
    to_be_budgeted_currency: Optional[float] = Field(default=None, description="Ready to Assign in currency units")
    categories: List[Category] = Field(default_factory=list, description="Per-month Category objects in month detail")


class Plan(BaseModel):
    """Top-level container equivalent to one budgeting workspace."""

    id: str = Field(..., description="UUID of the plan")
    name: str = Field(..., description="Plan display name")
    last_modified_on: str = Field(..., description="ISO-8601 UTC timestamp of the last change")
    first_month: str = Field(..., description="Earliest plan month, YYYY-MM-01")
    last_month: str = Field(..., description="Latest plan month, YYYY-MM-01")
    date_format: DateFormat = Field(default_factory=DateFormat, description="Date display settings")
    currency_format: CurrencyFormat = Field(default_factory=CurrencyFormat, description="Currency display settings")
    accounts: List[Account] = Field(default_factory=list, description="Account objects")
    payees: List[Payee] = Field(default_factory=list, description="Payee objects")
    category_groups: List[CategoryGroup] = Field(default_factory=list, description="CategoryGroup objects")
    categories: List[Category] = Field(default_factory=list, description="Category objects")
    months: List[MonthSummary] = Field(default_factory=list, description="Month summaries (computed on read)")
    transactions: List[Transaction] = Field(default_factory=list, description="HybridTransaction objects")
    scheduled_transactions: List[ScheduledTransaction] = Field(default_factory=list, description="ScheduledTransaction objects")
    money_movements: List[MoneyMovement] = Field(default_factory=list, description="MoneyMovement log")


class YNABConfig(BaseModel):
    """Main state model holding the complete YNAB environment state."""

    server_knowledge: int = Field(default=0, ge=0, description="Global server knowledge counter")
    current_month: str = Field(default="2026-07-01", description="Current plan month, YYYY-MM-01")
    current_date: str = Field(default="2026-07-17", description="Current date used to reject future-dated transactions")
    plans: List[Plan] = Field(default_factory=lambda: [_build_default_plan()], description="Plans in the environment")
    category_monthly_budgeted: Dict[str, Dict[str, int]] = Field(
        default_factory=lambda: _build_default_budgeted(),
        description="Assigned (budgeted) amounts keyed by category id then month",
    )
    next_plan_id: int = Field(default=1, ge=1, description="Counter for generated plan ids")
    next_account_id: int = Field(default=100, ge=1, description="Counter for generated account ids")
    next_category_group_id: int = Field(default=100, ge=1, description="Counter for generated category group ids")
    next_category_id: int = Field(default=100, ge=1, description="Counter for generated category ids")
    next_payee_id: int = Field(default=100, ge=1, description="Counter for generated payee ids")
    next_transaction_id: int = Field(default=100, ge=1, description="Counter for generated transaction ids")
    next_scheduled_transaction_id: int = Field(default=100, ge=1, description="Counter for generated scheduled transaction ids")
    next_money_movement_id: int = Field(default=100, ge=1, description="Counter for generated money movement ids")


# ---------------------------------------------------------------------------
# Seed data
# ---------------------------------------------------------------------------


def _build_default_plan() -> Plan:
    """Construct the seeded Kyoto 2026 plan with all nested entities."""
    accounts = [
        Account(
            id="acct-checking",
            name="Everyday Checking",
            type="checking",
            on_budget=True,
            balance=25560000,
            cleared_balance=25560000,
            uncleared_balance=0,
            transfer_payee_id="payee-transfer-checking",
        ),
        Account(
            id="acct-trip-savings",
            name="Kyoto Trip Savings",
            type="savings",
            on_budget=True,
            balance=1100000,
            cleared_balance=1100000,
            uncleared_balance=0,
            transfer_payee_id="payee-transfer-trip",
        ),
        Account(
            id="acct-student-loan",
            name="Student Loan — Navient",
            type="studentLoan",
            on_budget=False,
            balance=-24500000,
            cleared_balance=-24500000,
            uncleared_balance=0,
            transfer_payee_id="payee-transfer-loan",
            debt_original_balance=-24500000,
            debt_interest_rates={"default": 5.5},
            debt_minimum_payments={"default": 320000.0},
        ),
    ]

    groups = [
        CategoryGroup(id="grp-internal", name="Internal Master Category", hidden=True, internal=True),
        CategoryGroup(id="grp-kyoto", name="Kyoto Trip"),
        CategoryGroup(id="grp-loans", name="Loan Payments"),
        CategoryGroup(id="grp-savings", name="Savings Targets"),
        CategoryGroup(id="grp-immediate", name="Immediate Obligations"),
        CategoryGroup(id="grp-true", name="True Expenses"),
        CategoryGroup(id="grp-quality", name="Quality of Life Goals"),
        CategoryGroup(id="grp-fun", name="Just for Fun"),
    ]

    categories = [
        Category(id="cat-rta", category_group_id="grp-internal", name="Inflow: Ready to Assign", hidden=True, internal=True),
        Category(
            id="cat-airfare", category_group_id="grp-kyoto", name="Airfare",
            goal_type="TBD", goal_target=1500000, goal_target_date="2026-09-01",
            goal_creation_month="2026-01-01",
        ),
        Category(
            id="cat-tea", category_group_id="grp-kyoto", name="Tea Ceremony",
            goal_type="TBD", goal_target=50000, goal_target_date="2026-10-01",
            goal_creation_month="2026-01-01",
        ),
        Category(
            id="cat-lodging", category_group_id="grp-kyoto", name="Lodging — Ryokan & Hotel",
            goal_type="TBD", goal_target=1800000, goal_target_date="2026-10-01",
            goal_creation_month="2026-01-01",
        ),
        Category(
            id="cat-food", category_group_id="grp-kyoto", name="Food & Dining",
            goal_type="NEED", goal_target=600000, goal_frequency="monthly",
            goal_day=1, goal_cadence=1, goal_cadence_frequency=1,
            goal_needs_whole_amount=False, goal_creation_month="2026-01-01",
        ),
        Category(
            id="cat-transport", category_group_id="grp-kyoto", name="Daily Transport & Tickets",
            goal_type="NEED", goal_target=150000, goal_needs_whole_amount=True,
            goal_creation_month="2026-01-01",
        ),
        Category(
            id="cat-shopping", category_group_id="grp-kyoto", name="Shopping & Souvenirs",
            goal_type="TB", goal_target=200000, goal_creation_month="2026-01-01",
        ),
        Category(
            id="cat-student-loan", category_group_id="grp-loans", name="Student Loan Payment",
            goal_type="MF", goal_target=320000, goal_creation_month="2026-01-01",
        ),
        Category(
            id="cat-emergency", category_group_id="grp-savings", name="Emergency Fund",
            goal_type="TB", goal_target=1000000, goal_creation_month="2026-01-01",
        ),
        Category(
            id="cat-trip-buffer", category_group_id="grp-savings", name="Trip Buffer",
            goal_type="TB", goal_target=300000, goal_creation_month="2026-01-01",
        ),
        Category(id="cat-rent", category_group_id="grp-immediate", name="Rent/Mortgage"),
        Category(id="cat-groceries", category_group_id="grp-immediate", name="Groceries"),
        Category(id="cat-utilities", category_group_id="grp-immediate", name="Utilities"),
        Category(id="cat-car-insurance", category_group_id="grp-true", name="Car Insurance"),
        Category(id="cat-entertainment", category_group_id="grp-quality", name="Entertainment"),
        Category(id="cat-dining-out", category_group_id="grp-fun", name="Dining Out"),
    ]

    payees = [
        Payee(id="payee-united", name="United Airlines"),
        Payee(id="payee-ana", name="ANA (All Nippon Airways)"),
        Payee(id="payee-expedia", name="Expedia"),
        Payee(id="payee-ryokan", name="Ryokan Kinoe Kyoto"),
        Payee(id="payee-westin", name="The Westin Miyako Kyoto"),
        Payee(id="payee-urasenke", name="Urasenke Tea School"),
        Payee(id="payee-ichiran", name="Ichiran Ramen"),
        Payee(id="payee-nishiki", name="Nishiki Market"),
        Payee(id="payee-7eleven", name="7-Eleven Japan"),
        Payee(id="payee-jrwest", name="JR West"),
        Payee(id="payee-kyotobus", name="Kyoto City Bus"),
        Payee(id="payee-navient", name="Navient (Student Loans)"),
        Payee(id="payee-paycheck", name="Paycheck — Employer"),
        Payee(id="payee-transfer-trip", name="Transfer: Kyoto Trip Savings", transfer_account_id="acct-trip-savings"),
        Payee(id="payee-transfer-checking", name="Transfer: Everyday Checking", transfer_account_id="acct-checking"),
        Payee(id="payee-transfer-loan", name="Transfer: Student Loan — Navient", transfer_account_id="acct-student-loan"),
    ]

    transactions = [
        Transaction(id="txn-start-checking", date="2026-01-01", amount=3200000, memo="Starting Balance",
                    cleared="cleared", approved=True, account_id="acct-checking", category_id="cat-rta"),
        Transaction(id="txn-start-savings", date="2026-01-01", amount=900000, memo="Starting Balance",
                    cleared="cleared", approved=True, account_id="acct-trip-savings", category_id="cat-rta"),
        Transaction(id="txn-start-loan", date="2026-01-01", amount=-24500000, memo="Starting Balance",
                    cleared="cleared", approved=True, account_id="acct-student-loan", category_id=None),
    ]
    for i in range(1, 8):
        transactions.append(
            Transaction(
                id=f"txn-paycheck-{i:02d}", date=f"2026-{i:02d}-01", amount=3400000,
                memo="Monthly paycheck", cleared="cleared", approved=True,
                account_id="acct-checking", payee_id="payee-paycheck", category_id="cat-rta",
            )
        )
    transactions.append(
        Transaction(id="txn-airfare", date="2026-07-17", amount=-1240000, memo="RT airfare SFO-KIX",
                    cleared="cleared", approved=True, flag_color="red",
                    account_id="acct-checking", payee_id="payee-united", category_id="cat-airfare"),
    )
    transactions.append(
        Transaction(id="txn-transfer-jul", date="2026-07-20", amount=-200000, memo="Trip savings transfer",
                    cleared="cleared", approved=True, account_id="acct-checking",
                    payee_id="payee-transfer-trip", category_id=None,
                    transfer_account_id="acct-trip-savings", transfer_transaction_id="txn-transfer-jul-pair"),
    )
    transactions.append(
        Transaction(id="txn-transfer-jul-pair", date="2026-07-20", amount=200000, memo="Trip savings transfer",
                    cleared="cleared", approved=True, account_id="acct-trip-savings",
                    payee_id="payee-transfer-checking", category_id=None,
                    transfer_account_id="acct-checking", transfer_transaction_id="txn-transfer-jul"),
    )

    scheduled = [
        ScheduledTransaction(
            id="sched-loan", date_first="2026-08-15", date_next="2026-08-15",
            frequency="monthly", amount=-320000, flag_color="red",
            account_id="acct-checking", payee_id="payee-navient", category_id="cat-student-loan",
        ),
        ScheduledTransaction(
            id="sched-trip-transfer", date_first="2026-08-01", date_next="2026-08-01",
            frequency="monthly", amount=-200000, memo="Monthly trip savings transfer",
            flag_color="green", account_id="acct-checking", payee_id="payee-transfer-trip",
            category_id=None,
        ),
    ]

    money_movements = [
        MoneyMovement(
            id="mm-1", month="2026-07-01", moved_at="2026-07-02T12:00:00.000Z",
            note="Move surplus from Airfare to Lodging", money_movement_group_id="mmg-1",
            performed_by_user_id="user-1", from_category_id="cat-airfare",
            to_category_id="cat-lodging", amount=250000,
        ),
    ]

    return Plan(
        id="6ee704d9-ee24-4c36-b1a6-cb8ccf6a216c",
        name="Kyoto 2026",
        last_modified_on="2026-07-17T12:00:00.000Z",
        first_month="2026-01-01",
        last_month="2026-12-01",
        date_format=DateFormat(format="MM/DD/YYYY"),
        currency_format=CurrencyFormat(),
        accounts=accounts,
        payees=payees,
        category_groups=groups,
        categories=categories,
        transactions=transactions,
        scheduled_transactions=scheduled,
        money_movements=money_movements,
    )


def _build_default_budgeted() -> Dict[str, Dict[str, int]]:
    """Construct the seeded per-month Assigned amounts (milliunits)."""
    months = [
        "2026-01-01", "2026-02-01", "2026-03-01", "2026-04-01",
        "2026-05-01", "2026-06-01", "2026-07-01",
    ]
    base = {
        "cat-rent": 1500000,
        "cat-groceries": 400000,
        "cat-utilities": 200000,
        "cat-car-insurance": 100000,
        "cat-entertainment": 100000,
        "cat-dining-out": 150000,
        "cat-student-loan": 320000,
        "cat-emergency": 60000,
        "cat-trip-buffer": 40000,
        "cat-tea": 5000,
        "cat-shopping": 30000,
    }
    airfare = {
        "2026-01-01": 400000,
        "2026-02-01": 400000,
        "2026-03-01": 300000,
        "2026-07-01": 150000,
    }
    lodging = {
        "2026-07-01": 250000,
    }
    result: Dict[str, Dict[str, int]] = {}
    for cat_id, amount in base.items():
        result[cat_id] = {m: amount for m in months}
    result["cat-airfare"] = {m: airfare.get(m, 0) for m in months}
    result["cat-lodging"] = {m: lodging.get(m, 0) for m in months}
    return result


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------


class YNAB:
    """Faithful YNAB budgeting API environment (Kyoto 2026 plan)."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = YNABConfig(**config)

    # -- generic helpers ----------------------------------------------------

    def _error(self, error_id: str, name: str, detail: str) -> dict:
        return {"error": {"id": error_id, "name": name, "detail": detail}}

    def _fmt(self, amount: Optional[int]) -> Optional[str]:
        if amount is None:
            return None
        sign = "-" if amount < 0 else ""
        return f"{sign}${abs(amount) / 1000:,.2f}"

    def _cur(self, amount: Optional[int]) -> Optional[float]:
        if amount is None:
            return None
        return round(amount / 1000, 2)

    def _valid_date(self, value) -> bool:
        if not isinstance(value, str) or len(value) != 10 or value[4] != "-" or value[7] != "-":
            return False
        try:
            date(int(value[:4]), int(value[5:7]), int(value[8:10]))
            return True
        except ValueError:
            return False

    def _resolve_plan(self, plan_id):
        if plan_id is None or plan_id in ("last-used", "default"):
            plan_id = self.config.plans[0].id if self.config.plans else None
        for plan in self.config.plans:
            if plan.id == plan_id:
                return plan
        return None

    def _account(self, plan: Plan, account_id):
        for account in plan.accounts:
            if account.id == account_id and not account.deleted:
                return account
        return None

    def _category(self, plan: Plan, category_id):
        for category in plan.categories:
            if category.id == category_id and not category.deleted:
                return category
        return None

    def _group(self, plan: Plan, group_id):
        for group in plan.category_groups:
            if group.id == group_id and not group.deleted:
                return group
        return None

    def _payee(self, plan: Plan, payee_id):
        for payee in plan.payees:
            if payee.id == payee_id and not payee.deleted:
                return payee
        return None

    def _transaction(self, plan: Plan, transaction_id):
        for txn in plan.transactions:
            if txn.id == transaction_id and not txn.deleted:
                return txn
        return None

    def _scheduled(self, plan: Plan, scheduled_id):
        for scheduled in plan.scheduled_transactions:
            if scheduled.id == scheduled_id and not scheduled.deleted:
                return scheduled
        return None

    def _find_payee_by_name(self, plan: Plan, name: str):
        for payee in plan.payees:
            if not payee.deleted and payee.name == name:
                return payee
        return None

    def _resolve_or_create_payee(self, plan: Plan, name: str) -> Payee:
        existing = self._find_payee_by_name(plan, name)
        if existing is not None:
            return existing
        self.config.server_knowledge += 1
        payee = Payee(
            id=f"payee-{self.config.next_payee_id}",
            name=name,
            knowledge=self.config.server_knowledge,
        )
        self.config.next_payee_id += 1
        plan.payees.append(payee)
        return payee

    def _ready_to_assign_id(self, plan: Plan) -> Optional[str]:
        for category in plan.categories:
            if category.id == "cat-rta":
                return category.id
        return None

    def _is_transfer_payee(self, plan: Plan, payee_id) -> bool:
        payee = self._payee(plan, payee_id)
        return bool(payee and payee.transfer_account_id)

    def _is_transfer_txn(self, plan: Plan, txn: Transaction) -> bool:
        return bool(txn.payee_id and self._is_transfer_payee(plan, txn.payee_id))

    def _months_sorted(self, plan: Plan) -> List[str]:
        months: List[str] = []
        y, m = int(plan.first_month[:4]), int(plan.first_month[5:7])
        end_y, end_m = int(plan.last_month[:4]), int(plan.last_month[5:7])
        while (y, m) <= (end_y, end_m):
            months.append(f"{y:04d}-{m:02d}-01")
            m += 1
            if m > 12:
                m = 1
                y += 1
        return months

    def _resolve_month(self, plan: Plan, month) -> Optional[str]:
        if month is None or month == "current":
            month = self.config.current_month
        elif isinstance(month, str) and len(month) == 7 and month[4] == "-":
            month = month + "-01"
        if month in self._months_sorted(plan):
            return month
        return None

    def _delta(self, entities, last_knowledge: Optional[int]):
        if last_knowledge is None:
            return [e for e in entities if not e.deleted]
        return [e for e in entities if e.knowledge > last_knowledge]

    def _one_year_before(self, date_str: str) -> str:
        year = int(date_str[:4]) - 1
        return f"{year}-{date_str[5:]}"

    # -- budget math ---------------------------------------------------------

    def _budgeted(self, category_id: str, month: str) -> int:
        return self.config.category_monthly_budgeted.get(category_id, {}).get(month, 0)

    def _category_activity(self, plan: Plan, month: str, category_id: str) -> int:
        total = 0
        for txn in plan.transactions:
            if txn.deleted or txn.type != "transaction":
                continue
            if not txn.date.startswith(month[:7]):
                continue
            if txn.subtransactions:
                for sub in txn.subtransactions:
                    if not sub.deleted and sub.category_id == category_id:
                        total += sub.amount
            else:
                if txn.category_id == category_id and not self._is_transfer_txn(plan, txn):
                    total += txn.amount
        return total

    def _category_balance(self, plan: Plan, month: str, category_id: str) -> int:
        months = self._months_sorted(plan)
        if month not in months:
            return 0
        idx = months.index(month)
        if idx == 0:
            prev = 0
        else:
            prev = self._category_balance(plan, months[idx - 1], category_id)
        return prev + self._budgeted(category_id, month) + self._category_activity(plan, month, category_id)

    def _month_income(self, plan: Plan, month: str) -> int:
        rta = self._ready_to_assign_id(plan)
        total = 0
        for txn in plan.transactions:
            if txn.deleted or txn.type != "transaction":
                continue
            if not txn.date.startswith(month[:7]):
                continue
            if txn.subtransactions:
                for sub in txn.subtransactions:
                    if not sub.deleted and sub.category_id == rta:
                        total += sub.amount
            else:
                if txn.category_id == rta:
                    total += txn.amount
        return total

    def _month_budgeted(self, plan: Plan, month: str) -> int:
        total = 0
        for category in plan.categories:
            if category.deleted or category.internal:
                continue
            total += self._budgeted(category.id, month)
        return total

    def _month_activity(self, plan: Plan, month: str) -> int:
        rta = self._ready_to_assign_id(plan)
        total = 0
        for txn in plan.transactions:
            if txn.deleted or txn.type != "transaction":
                continue
            if not txn.date.startswith(month[:7]):
                continue
            if self._is_transfer_txn(plan, txn):
                continue
            if txn.subtransactions:
                for sub in txn.subtransactions:
                    if not sub.deleted and sub.category_id and sub.category_id != rta:
                        total += sub.amount
            else:
                if txn.category_id and txn.category_id != rta:
                    total += txn.amount
        return total

    def _months_between(self, month: str, target_date: str) -> int:
        my, mm = int(month[:4]), int(month[5:7])
        ty, tm = int(target_date[:4]), int(target_date[5:7])
        return max((ty - my) * 12 + (tm - mm), 0)

    def _goal_fields(self, plan: Plan, category: Category, month: str) -> Dict[str, Optional[int]]:
        empty = {
            "percentage": None, "months_to_budget": None, "under_funded": None,
            "overall_funded": None, "overall_left": None,
        }
        if category.goal_type is None or category.goal_target is None:
            return empty
        target = category.goal_target
        goal_type = category.goal_type
        months = self._months_sorted(plan)
        start = category.goal_creation_month or plan.first_month
        cumulative = 0
        for m in months:
            if start <= m <= month:
                cumulative += self._budgeted(category.id, m)
        budgeted_this_month = self._budgeted(category.id, month)

        if goal_type in ("TB", "TBD"):
            overall_funded = min(cumulative, target)
            overall_left = max(target - cumulative, 0)
            under_funded = max(target - cumulative, 0)
            percentage = int(round(cumulative / target * 100)) if target else 0
            months_to_budget = None
            if goal_type == "TBD" and category.goal_target_date:
                months_to_budget = self._months_between(month, category.goal_target_date)
        elif goal_type == "MF":
            window = target * 12
            overall_funded = min(cumulative, window)
            overall_left = max(window - cumulative, 0)
            under_funded = max(target - budgeted_this_month, 0)
            percentage = int(round(cumulative / window * 100)) if window else 0
            months_to_budget = None
        else:  # NEED
            overall_funded = min(cumulative, target)
            overall_left = max(target - cumulative, 0)
            if category.goal_frequency or category.goal_day is not None:
                under_funded = max(target - budgeted_this_month, 0)
            else:
                under_funded = max(target - cumulative, 0)
            percentage = int(round(cumulative / target * 100)) if target else 0
            months_to_budget = None

        return {
            "percentage": percentage,
            "months_to_budget": months_to_budget,
            "under_funded": under_funded,
            "overall_funded": overall_funded,
            "overall_left": overall_left,
        }

    # -- response builders ---------------------------------------------------

    def _currency_dict(self, currency: CurrencyFormat) -> dict:
        return {
            "iso_code": currency.iso_code,
            "example_format": currency.example_format,
            "decimal_digits": currency.decimal_digits,
            "decimal_separator": currency.decimal_separator,
            "symbol_first": currency.symbol_first,
            "group_separator": currency.group_separator,
            "currency_symbol": currency.currency_symbol,
            "display_symbol": currency.display_symbol,
        }

    def _plan_summary(self, plan: Plan) -> dict:
        return {
            "id": plan.id,
            "name": plan.name,
            "last_modified_on": plan.last_modified_on,
            "first_month": plan.first_month,
            "last_month": plan.last_month,
            "date_format": {"format": plan.date_format.format},
            "currency_format": self._currency_dict(plan.currency_format),
        }

    def _account_dict(self, account: Account) -> dict:
        return {
            "id": account.id,
            "name": account.name,
            "type": account.type,
            "on_budget": account.on_budget,
            "closed": account.closed,
            "note": account.note,
            "balance": account.balance,
            "cleared_balance": account.cleared_balance,
            "uncleared_balance": account.uncleared_balance,
            "transfer_payee_id": account.transfer_payee_id,
            "direct_import_linked": account.direct_import_linked,
            "direct_import_in_error": account.direct_import_in_error,
            "last_reconciled_at": account.last_reconciled_at,
            "debt_original_balance": account.debt_original_balance,
            "debt_interest_rates": account.debt_interest_rates,
            "debt_minimum_payments": account.debt_minimum_payments,
            "debt_escrow_amounts": account.debt_escrow_amounts,
            "deleted": account.deleted,
            "balance_formatted": self._fmt(account.balance),
            "balance_currency": self._cur(account.balance),
            "cleared_balance_formatted": self._fmt(account.cleared_balance),
            "cleared_balance_currency": self._cur(account.cleared_balance),
            "uncleared_balance_formatted": self._fmt(account.uncleared_balance),
            "uncleared_balance_currency": self._cur(account.uncleared_balance),
        }

    def _group_dict(self, group: CategoryGroup) -> dict:
        return {
            "id": group.id,
            "name": group.name,
            "hidden": group.hidden,
            "internal": group.internal,
            "deleted": group.deleted,
        }

    def _payee_dict(self, payee: Payee) -> dict:
        return {
            "id": payee.id,
            "name": payee.name,
            "transfer_account_id": payee.transfer_account_id,
            "deleted": payee.deleted,
        }

    def _category_dict(self, plan: Plan, category: Category, month: str) -> dict:
        budgeted = self._budgeted(category.id, month)
        activity = self._category_activity(plan, month, category.id)
        balance = self._category_balance(plan, month, category.id)
        goals = self._goal_fields(plan, category, month)
        group = self._group(plan, category.category_group_id)
        return {
            "id": category.id,
            "category_group_id": category.category_group_id,
            "category_group_name": group.name if group else None,
            "name": category.name,
            "hidden": category.hidden,
            "internal": category.internal,
            "original_category_group_id": None,
            "note": category.note,
            "budgeted": budgeted,
            "activity": activity,
            "balance": balance,
            "goal_type": category.goal_type,
            "goal_needs_whole_amount": category.goal_needs_whole_amount,
            "goal_day": category.goal_day,
            "goal_cadence": category.goal_cadence,
            "goal_cadence_frequency": category.goal_cadence_frequency,
            "goal_creation_month": category.goal_creation_month,
            "goal_target": category.goal_target,
            "goal_target_month": None,
            "goal_target_date": category.goal_target_date,
            "goal_percentage_complete": goals["percentage"],
            "goal_months_to_budget": goals["months_to_budget"],
            "goal_under_funded": goals["under_funded"],
            "goal_overall_funded": goals["overall_funded"],
            "goal_overall_left": goals["overall_left"],
            "goal_snoozed_at": category.goal_snoozed_at,
            "goal_frequency": category.goal_frequency,
            "deleted": category.deleted,
            "budgeted_formatted": self._fmt(budgeted),
            "budgeted_currency": self._cur(budgeted),
            "activity_formatted": self._fmt(activity),
            "activity_currency": self._cur(activity),
            "balance_formatted": self._fmt(balance),
            "balance_currency": self._cur(balance),
            "goal_target_formatted": self._fmt(category.goal_target) if category.goal_target is not None else None,
            "goal_target_currency": self._cur(category.goal_target) if category.goal_target is not None else None,
            "goal_under_funded_formatted": self._fmt(goals["under_funded"]) if goals["under_funded"] is not None else None,
            "goal_under_funded_currency": self._cur(goals["under_funded"]) if goals["under_funded"] is not None else None,
            "goal_overall_funded_formatted": self._fmt(goals["overall_funded"]) if goals["overall_funded"] is not None else None,
            "goal_overall_funded_currency": self._cur(goals["overall_funded"]) if goals["overall_funded"] is not None else None,
            "goal_overall_left_formatted": self._fmt(goals["overall_left"]) if goals["overall_left"] is not None else None,
            "goal_overall_left_currency": self._cur(goals["overall_left"]) if goals["overall_left"] is not None else None,
        }

    def _subtransaction_dict(self, plan: Plan, sub: SubTransaction) -> dict:
        account = self._account(plan, sub.account_id)
        category = self._category(plan, sub.category_id) if sub.category_id else None
        payee = self._payee(plan, sub.payee_id) if sub.payee_id else None
        return {
            "id": sub.id,
            "date": sub.date,
            "amount": sub.amount,
            "memo": sub.memo,
            "cleared": sub.cleared,
            "approved": sub.approved,
            "account_id": sub.account_id,
            "payee_id": sub.payee_id,
            "category_id": sub.category_id,
            "transfer_account_id": None,
            "transfer_transaction_id": None,
            "matched_transaction_id": None,
            "import_payee_name": None,
            "import_payee_name_original": None,
            "debt_transaction_type": None,
            "deleted": sub.deleted,
            "type": "subtransaction",
            "parent_transaction_id": sub.parent_transaction_id,
            "account_name": account.name if account else None,
            "payee_name": sub.payee_name or (payee.name if payee else None),
            "category_name": category.name if category else None,
            "subtransactions": [],
            "amount_formatted": self._fmt(sub.amount),
            "amount_currency": self._cur(sub.amount),
        }

    def _transaction_dict(self, plan: Plan, txn: Transaction) -> dict:
        account = self._account(plan, txn.account_id)
        payee = self._payee(plan, txn.payee_id) if txn.payee_id else None
        category_name = None
        if txn.subtransactions:
            category_name = "Split"
        elif txn.category_id:
            category = self._category(plan, txn.category_id)
            category_name = category.name if category else None
        return {
            "id": txn.id,
            "date": txn.date,
            "amount": txn.amount,
            "memo": txn.memo,
            "cleared": txn.cleared,
            "approved": txn.approved,
            "flag_color": txn.flag_color,
            "flag_name": txn.flag_name,
            "account_id": txn.account_id,
            "payee_id": txn.payee_id,
            "category_id": txn.category_id,
            "transfer_account_id": txn.transfer_account_id,
            "transfer_transaction_id": txn.transfer_transaction_id,
            "matched_transaction_id": txn.matched_transaction_id,
            "import_payee_name": txn.import_payee_name,
            "import_payee_name_original": txn.import_payee_name_original,
            "debt_transaction_type": txn.debt_transaction_type,
            "deleted": txn.deleted,
            "type": txn.type,
            "parent_transaction_id": txn.parent_transaction_id,
            "account_name": account.name if account else None,
            "payee_name": payee.name if payee else None,
            "category_name": category_name,
            "subtransactions": [self._subtransaction_dict(plan, sub) for sub in txn.subtransactions],
            "amount_formatted": self._fmt(txn.amount),
            "amount_currency": self._cur(txn.amount),
        }

    def _scheduled_dict(self, plan: Plan, scheduled: ScheduledTransaction) -> dict:
        account = self._account(plan, scheduled.account_id)
        payee = self._payee(plan, scheduled.payee_id) if scheduled.payee_id else None
        category = self._category(plan, scheduled.category_id) if scheduled.category_id else None
        return {
            "id": scheduled.id,
            "date_first": scheduled.date_first,
            "date_next": scheduled.date_next,
            "frequency": scheduled.frequency,
            "amount": scheduled.amount,
            "memo": scheduled.memo,
            "flag_color": scheduled.flag_color,
            "flag_name": scheduled.flag_name,
            "account_id": scheduled.account_id,
            "payee_id": scheduled.payee_id,
            "category_id": scheduled.category_id,
            "account_name": account.name if account else None,
            "payee_name": payee.name if payee else None,
            "category_name": category.name if category else None,
            "subtransactions": [self._subtransaction_dict(plan, sub) for sub in scheduled.subtransactions],
            "amount_formatted": self._fmt(scheduled.amount),
            "amount_currency": self._cur(scheduled.amount),
        }

    def _movement_dict(self, movement: MoneyMovement) -> dict:
        return {
            "id": movement.id,
            "month": movement.month,
            "moved_at": movement.moved_at,
            "note": movement.note,
            "money_movement_group_id": movement.money_movement_group_id,
            "performed_by_user_id": movement.performed_by_user_id,
            "from_category_id": movement.from_category_id,
            "to_category_id": movement.to_category_id,
            "amount": movement.amount,
            "amount_formatted": self._fmt(movement.amount),
            "amount_currency": self._cur(movement.amount),
        }

    def _month_dict(self, plan: Plan, month: str, include_categories: bool = False) -> dict:
        income = self._month_income(plan, month)
        budgeted = self._month_budgeted(plan, month)
        activity = self._month_activity(plan, month)
        tbb = income - budgeted
        result = {
            "month": month,
            "note": None,
            "income": income,
            "budgeted": budgeted,
            "activity": activity,
            "to_be_budgeted": tbb,
            "age_of_money": 87,
            "deleted": False,
            "income_formatted": self._fmt(income),
            "income_currency": self._cur(income),
            "budgeted_formatted": self._fmt(budgeted),
            "budgeted_currency": self._cur(budgeted),
            "activity_formatted": self._fmt(activity),
            "activity_currency": self._cur(activity),
            "to_be_budgeted_formatted": self._fmt(tbb),
            "to_be_budgeted_currency": self._cur(tbb),
        }
        if include_categories:
            result["categories"] = [
                self._category_dict(plan, category, month)
                for category in plan.categories
                if not category.deleted
            ]
        return result

    # -- transaction write helpers -------------------------------------------

    def _build_subs(self, plan: Plan, subs_input: List[dict], parent_id: str, knowledge: int,
                    account_id: str, date_str: str, cleared: str, approved: bool) -> List[SubTransaction]:
        subs: List[SubTransaction] = []
        for s in subs_input:
            sub_payee_id = s.get("payee_id")
            if sub_payee_id is None and s.get("payee_name"):
                sub_payee_id = self._resolve_or_create_payee(plan, str(s["payee_name"]).strip()).id
            subs.append(
                SubTransaction(
                    id=f"txn-{self.config.next_transaction_id}",
                    date=date_str,
                    amount=s["amount"],
                    memo=s.get("memo"),
                    cleared=cleared,
                    approved=approved,
                    account_id=account_id,
                    payee_id=sub_payee_id,
                    category_id=s.get("category_id"),
                    parent_transaction_id=parent_id,
                    knowledge=knowledge,
                )
            )
            self.config.next_transaction_id += 1
        return subs

    def _recompute_cleared(self, plan: Plan, account: Account) -> None:
        uncleared = 0
        for txn in plan.transactions:
            if txn.deleted or txn.account_id != account.id:
                continue
            if txn.cleared == "uncleared":
                uncleared += txn.amount
        account.uncleared_balance = uncleared
        account.cleared_balance = account.balance - uncleared

    def _prepare_transaction(self, plan: Plan, txn_dict: dict, seen_imports: set) -> dict:
        if not isinstance(txn_dict, dict):
            raise YnabError("400", "bad_request", "Each transaction must be a dictionary.")
        account_id = txn_dict.get("account_id")
        if not account_id:
            raise YnabError("400", "bad_request", "account_id is required.")
        account = self._account(plan, account_id)
        if account is None:
            raise YnabError("400", "bad_request", "Account not found.")
        date_str = txn_dict.get("date")
        if not date_str or not self._valid_date(date_str):
            raise YnabError("400", "bad_request", "Invalid transaction date.")
        if date_str > self.config.current_date:
            raise YnabError("400", "bad_request", "Future dates are not permitted; use a scheduled transaction.")
        amount = txn_dict.get("amount")
        if amount is None or not isinstance(amount, int):
            raise YnabError("400", "bad_request", "amount is required and must be an integer.")
        cleared = txn_dict.get("cleared", "uncleared")
        if cleared not in CLEARED_STATUSES:
            raise YnabError("400", "bad_request", "Invalid cleared status.")
        flag_color = txn_dict.get("flag_color")
        if flag_color is not None and flag_color not in TRANSACTION_FLAG_COLORS:
            raise YnabError("400", "bad_request", "Invalid flag color.")
        approved = bool(txn_dict.get("approved", False))
        memo = txn_dict.get("memo")
        flag_name = txn_dict.get("flag_name")
        import_id = txn_dict.get("import_id")

        subs_input = txn_dict.get("subtransactions")
        category_id = txn_dict.get("category_id")
        if subs_input:
            if category_id is not None:
                raise YnabError("400", "bad_request", "Split transactions require category_id null.")
            if not isinstance(subs_input, list) or len(subs_input) == 0:
                raise YnabError("400", "bad_request", "subtransactions must be a non-empty list.")
            total = 0
            for s in subs_input:
                if not isinstance(s, dict):
                    raise YnabError("400", "bad_request", "Invalid subtransaction.")
                sa = s.get("amount")
                sc = s.get("category_id")
                if sa is None or not isinstance(sa, int):
                    raise YnabError("400", "bad_request", "Each subtransaction requires an integer amount.")
                if not sc or self._category(plan, sc) is None:
                    raise YnabError("400", "bad_request", "Each subtransaction requires a valid category_id.")
                total += sa
            if total != amount:
                raise YnabError("400", "bad_request", "Subtransaction amounts must sum to the parent amount.")
            category_id = None
        elif category_id is not None:
            if self._category(plan, category_id) is None:
                raise YnabError("400", "bad_request", "Category not found.")

        payee_id = txn_dict.get("payee_id")
        payee_name_to_resolve = None
        if payee_id is not None:
            if self._payee(plan, payee_id) is None:
                raise YnabError("400", "bad_request", "Payee not found.")
        else:
            payee_name = txn_dict.get("payee_name")
            if payee_name is not None and str(payee_name).strip():
                existing = self._find_payee_by_name(plan, str(payee_name).strip())
                if existing is not None:
                    payee_id = existing.id
                else:
                    payee_name_to_resolve = str(payee_name).strip()

        is_transfer = payee_id is not None and self._is_transfer_payee(plan, payee_id)
        dest_account_id = None
        if is_transfer:
            if subs_input:
                raise YnabError("400", "bad_request", "Transfers cannot be split transactions.")
            category_id = None
            dest_payee = self._payee(plan, payee_id)
            dest_account_id = dest_payee.transfer_account_id
            if self._account(plan, dest_account_id) is None:
                raise YnabError("400", "bad_request", "Transfer destination account not found.")
            if dest_account_id == account_id:
                raise YnabError("400", "bad_request", "Transfer source and destination accounts must differ.")
        if not account.on_budget:
            category_id = None

        if import_id is not None:
            key = (account_id, import_id)
            if key in seen_imports:
                raise YnabError("409", "conflict", "A transaction with the same import_id already exists for this account.")
            for txn in plan.transactions:
                if not txn.deleted and txn.account_id == account_id and txn.import_id == import_id:
                    raise YnabError("409", "conflict", "A transaction with the same import_id already exists for this account.")
            seen_imports.add(key)

        return {
            "account_id": account_id,
            "date": date_str,
            "amount": amount,
            "memo": memo,
            "cleared": cleared,
            "approved": approved,
            "flag_color": flag_color,
            "flag_name": flag_name,
            "payee_id": payee_id,
            "payee_name_to_resolve": payee_name_to_resolve,
            "category_id": category_id,
            "subtransactions": subs_input or [],
            "import_id": import_id,
            "is_transfer": is_transfer,
            "dest_account_id": dest_account_id,
        }

    def _write_transaction(self, plan: Plan, prep: dict) -> List[str]:
        self.config.server_knowledge += 1
        knowledge = self.config.server_knowledge
        txn_id = f"txn-{self.config.next_transaction_id}"
        self.config.next_transaction_id += 1

        payee_id = prep["payee_id"]
        if payee_id is None and prep.get("payee_name_to_resolve"):
            payee_id = self._resolve_or_create_payee(plan, prep["payee_name_to_resolve"]).id

        is_transfer = payee_id is not None and self._is_transfer_payee(plan, payee_id)
        dest_account_id = None
        category_id = prep["category_id"]
        if is_transfer:
            category_id = None
            dest_payee = self._payee(plan, payee_id)
            dest_account_id = dest_payee.transfer_account_id

        subs = self._build_subs(
            plan, prep["subtransactions"], txn_id, knowledge,
            prep["account_id"], prep["date"], prep["cleared"], prep["approved"],
        )
        txn = Transaction(
            id=txn_id,
            date=prep["date"],
            amount=prep["amount"],
            memo=prep["memo"],
            cleared=prep["cleared"],
            approved=prep["approved"],
            flag_color=prep["flag_color"],
            flag_name=prep.get("flag_name"),
            account_id=prep["account_id"],
            payee_id=payee_id,
            category_id=category_id,
            subtransactions=subs,
            import_id=prep.get("import_id"),
            knowledge=knowledge,
        )
        plan.transactions.append(txn)

        account = self._account(plan, prep["account_id"])
        if account:
            account.balance += prep["amount"]
            account.knowledge = knowledge

        created_ids = [txn_id]
        if is_transfer:
            pair_id = f"txn-{self.config.next_transaction_id}"
            self.config.next_transaction_id += 1
            source_payee = None
            if account and account.transfer_payee_id:
                source_payee = self._payee(plan, account.transfer_payee_id)
            pair = Transaction(
                id=pair_id,
                date=prep["date"],
                amount=-prep["amount"],
                memo=prep["memo"],
                cleared=prep["cleared"],
                approved=prep["approved"],
                flag_color=prep["flag_color"],
                flag_name=prep.get("flag_name"),
                account_id=dest_account_id,
                payee_id=source_payee.id if source_payee else None,
                category_id=None,
                transfer_account_id=prep["account_id"],
                transfer_transaction_id=txn_id,
                knowledge=knowledge,
            )
            plan.transactions.append(pair)
            txn.transfer_account_id = dest_account_id
            txn.transfer_transaction_id = pair_id
            dest = self._account(plan, dest_account_id)
            if dest:
                dest.balance += -prep["amount"]
                dest.knowledge = knowledge
            created_ids.append(pair_id)

        for acc_id in {prep["account_id"], dest_account_id}:
            acc = self._account(plan, acc_id)
            if acc:
                self._recompute_cleared(plan, acc)
        return created_ids

    def _scale_subs(self, subs: List[SubTransaction], new_amount: int) -> List[SubTransaction]:
        old_total = sum(s.amount for s in subs)
        if old_total == 0:
            n = len(subs)
            base = new_amount // n
            rem = new_amount - base * n
            scaled: List[SubTransaction] = []
            for i, s in enumerate(subs):
                scaled.append(s.model_copy(update={"amount": base + (1 if i < rem else 0)}))
            return scaled
        scaled = []
        for s in subs:
            scaled.append(s.model_copy(update={"amount": int(round(s.amount * new_amount / old_total))}))
        diff = new_amount - sum(x.amount for x in scaled)
        if diff != 0:
            scaled[-1].amount += diff
        return scaled

    # -- scheduled transaction date math -------------------------------------

    def _add_months(self, d: date, n: int) -> date:
        total = d.year * 12 + (d.month - 1) + n
        year = total // 12
        month = total % 12 + 1
        day = min(d.day, monthrange(year, month)[1])
        return date(year, month, day)

    def _advance_date_obj(self, d: date, frequency: str) -> date:
        if frequency == "daily":
            return d + timedelta(days=1)
        if frequency == "weekly":
            return d + timedelta(days=7)
        if frequency == "everyOtherWeek":
            return d + timedelta(days=14)
        if frequency == "twiceAMonth":
            return d + timedelta(days=15)
        if frequency == "every4Weeks":
            return d + timedelta(days=28)
        if frequency == "monthly":
            return self._add_months(d, 1)
        if frequency == "everyOtherMonth":
            return self._add_months(d, 2)
        if frequency == "every3Months":
            return self._add_months(d, 3)
        if frequency == "every4Months":
            return self._add_months(d, 4)
        if frequency == "twiceAYear":
            return self._add_months(d, 6)
        if frequency == "yearly":
            return self._add_months(d, 12)
        if frequency == "everyOtherYear":
            return self._add_months(d, 24)
        if frequency == "every3Years":
            return self._add_months(d, 36)
        return d

    def _next_occurrence(self, date_first: str, frequency: str, reference: str) -> str:
        if frequency == "never":
            return date_first
        d = date(int(date_first[:4]), int(date_first[5:7]), int(date_first[8:10]))
        ref = date(int(reference[:4]), int(reference[5:7]), int(reference[8:10]))
        if d >= ref:
            return date_first
        while d < ref:
            d = self._advance_date_obj(d, frequency)
        return d.isoformat()

    # =====================================================================
    # A. Discover the workspace
    # =====================================================================

    @tool
    def get_plans(self, include_accounts: bool = False) -> dict:
        """List plan summaries (optionally embedding accounts).

        Args:
            include_accounts: If true, embed account objects in each plan summary.

        Returns:
            Dictionary with a data wrapper containing the plans list.
        """
        if not self.config.plans:
            return self._error("404.2", "resource_not_found", "The specified resource was not found.")
        summaries = []
        for plan in self.config.plans:
            summary = self._plan_summary(plan)
            if include_accounts:
                summary["accounts"] = [self._account_dict(a) for a in plan.accounts if not a.deleted]
            summaries.append(summary)
        return {"data": {"plans": summaries}}

    @tool
    def get_plan(self, plan_id: Optional[str] = None, last_knowledge_of_server: Optional[int] = None) -> dict:
        """Return the full plan export with nested entity arrays.

        Args:
            plan_id: Plan UUID, last-used, or default.
            last_knowledge_of_server: Optional delta cursor.

        Returns:
            Dictionary with data wrapper containing server_knowledge and the plan.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return self._error("404.2", "resource_not_found", "The specified resource was not found.")

        if last_knowledge_of_server is not None:
            accounts = self._delta(plan.accounts, last_knowledge_of_server)
            payees = self._delta(plan.payees, last_knowledge_of_server)
            groups = self._delta(plan.category_groups, last_knowledge_of_server)
            categories = self._delta(plan.categories, last_knowledge_of_server)
            transactions = self._delta(plan.transactions, last_knowledge_of_server)
            scheduled = self._delta(plan.scheduled_transactions, last_knowledge_of_server)
            if last_knowledge_of_server < self.config.server_knowledge:
                months = [self._month_dict(plan, m) for m in self._months_sorted(plan)]
            else:
                months = []
        else:
            accounts = [a for a in plan.accounts if not a.deleted]
            payees = [p for p in plan.payees if not p.deleted]
            groups = [g for g in plan.category_groups if not g.deleted]
            categories = [c for c in plan.categories if not c.deleted]
            transactions = [t for t in plan.transactions if not t.deleted]
            scheduled = [s for s in plan.scheduled_transactions if not s.deleted]
            months = [self._month_dict(plan, m) for m in self._months_sorted(plan)]

        plan_dict = self._plan_summary(plan)
        plan_dict.update(
            {
                "accounts": [self._account_dict(a) for a in accounts],
                "payees": [self._payee_dict(p) for p in payees],
                "category_groups": [self._group_dict(g) for g in groups],
                "categories": [self._category_dict(plan, c, self.config.current_month) for c in categories],
                "months": months,
                "transactions": [self._transaction_dict(plan, t) for t in transactions],
                "scheduled_transactions": [self._scheduled_dict(plan, s) for s in scheduled],
            }
        )
        return {"data": {"server_knowledge": self.config.server_knowledge, "plan": plan_dict}}

    @tool
    def get_plan_settings(self, plan_id: Optional[str] = None) -> dict:
        """Read date and currency formatting used to interpret milliunits.

        Args:
            plan_id: Plan UUID, last-used, or default.

        Returns:
            Dictionary with the date_format and currency_format settings.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return self._error("404.2", "resource_not_found", "The specified resource was not found.")
        return {
            "data": {
                "settings": {
                    "date_format": {"format": plan.date_format.format},
                    "currency_format": self._currency_dict(plan.currency_format),
                }
            }
        }

    @tool
    def get_plan_months(self, plan_id: Optional[str] = None, last_knowledge_of_server: Optional[int] = None) -> dict:
        """List all month summaries.

        Args:
            plan_id: Plan UUID, last-used, or default.
            last_knowledge_of_server: Optional delta cursor.

        Returns:
            Dictionary with the months list and server_knowledge.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return self._error("404.2", "resource_not_found", "The specified resource was not found.")
        if last_knowledge_of_server is not None and last_knowledge_of_server >= self.config.server_knowledge:
            month_dicts = []
        else:
            month_dicts = [self._month_dict(plan, m) for m in self._months_sorted(plan)]
        return {"data": {"months": month_dicts, "server_knowledge": self.config.server_knowledge}}

    # =====================================================================
    # B. Manage accounts
    # =====================================================================

    @tool
    def get_accounts(self, plan_id: Optional[str] = None, last_knowledge_of_server: Optional[int] = None) -> dict:
        """List accounts and balances.

        Args:
            plan_id: Plan UUID, last-used, or default.
            last_knowledge_of_server: Optional delta cursor.

        Returns:
            Dictionary with the accounts list and server_knowledge.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return self._error("404.2", "resource_not_found", "The specified resource was not found.")
        accounts = self._delta(plan.accounts, last_knowledge_of_server)
        return {
            "data": {
                "accounts": [self._account_dict(a) for a in accounts],
                "server_knowledge": self.config.server_knowledge,
            }
        }

    @tool
    def create_account(self, plan_id: Optional[str] = None, name: Optional[str] = None,
                       type: Optional[str] = None, balance: Optional[int] = None) -> dict:
        """Create a bank, savings, cash, credit card, asset, or liability account.

        Args:
            plan_id: Plan UUID, last-used, or default.
            name: Account display name.
            type: One of checking, savings, cash, creditCard, otherAsset, or otherLiability.
            balance: Starting balance in milliunits.

        Returns:
            Dictionary with the created account.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return self._error("404.2", "resource_not_found", "The specified resource was not found.")
        if name is None or not str(name).strip():
            return self._error("400", "bad_request", "Account name is required.")
        if type not in SAVE_ACCOUNT_TYPES:
            return self._error("400", "bad_request", "Invalid account type; use checking, savings, cash, creditCard, otherAsset, or otherLiability.")
        if balance is None or not isinstance(balance, int):
            return self._error("400", "bad_request", "balance must be an integer.")
        name = str(name).strip()
        on_budget = type in ("checking", "savings", "cash", "creditCard")
        self.config.server_knowledge += 1
        knowledge = self.config.server_knowledge
        account_id = f"acct-{self.config.next_account_id}"
        self.config.next_account_id += 1
        payee_id = f"payee-{self.config.next_payee_id}"
        self.config.next_payee_id += 1
        transfer_payee = Payee(
            id=payee_id,
            name=f"Transfer: {name}",
            transfer_account_id=account_id,
            knowledge=knowledge,
        )
        plan.payees.append(transfer_payee)
        account = Account(
            id=account_id,
            name=name,
            type=type,
            on_budget=on_budget,
            balance=balance,
            cleared_balance=balance,
            uncleared_balance=0,
            transfer_payee_id=payee_id,
            knowledge=knowledge,
        )
        plan.accounts.append(account)
        return {"data": {"account": self._account_dict(account)}}

    # =====================================================================
    # C. Structure the budget
    # =====================================================================

    @tool
    def get_categories(self, plan_id: Optional[str] = None, last_knowledge_of_server: Optional[int] = None) -> dict:
        """Return the category grid for the current month, grouped by group.

        Args:
            plan_id: Plan UUID, last-used, or default.
            last_knowledge_of_server: Optional delta cursor.

        Returns:
            Dictionary with category_groups (each with nested categories) and server_knowledge.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return self._error("404.2", "resource_not_found", "The specified resource was not found.")
        groups = self._delta(plan.category_groups, last_knowledge_of_server)
        categories = self._delta(plan.categories, last_knowledge_of_server)
        result = []
        for group in groups:
            group_categories = [
                self._category_dict(plan, c, self.config.current_month)
                for c in categories
                if c.category_group_id == group.id
            ]
            result.append(
                {
                    "id": group.id,
                    "name": group.name,
                    "hidden": group.hidden,
                    "internal": group.internal,
                    "deleted": group.deleted,
                    "categories": group_categories,
                }
            )
        return {"data": {"category_groups": result, "server_knowledge": self.config.server_knowledge}}

    @tool
    def get_category(self, plan_id: Optional[str] = None, category_id: Optional[str] = None) -> dict:
        """Read one category's current-month amounts and target state.

        Args:
            plan_id: Plan UUID, last-used, or default.
            category_id: Category UUID from get_categories.

        Returns:
            Dictionary with the category object.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return self._error("404.2", "resource_not_found", "The specified resource was not found.")
        category = self._category(plan, category_id)
        if category is None:
            return self._error("404.2", "resource_not_found", "The specified resource was not found.")
        return {"data": {"category": self._category_dict(plan, category, self.config.current_month)}}

    @tool
    def get_month_category(self, plan_id: Optional[str] = None, month: Optional[str] = None,
                           category_id: Optional[str] = None) -> dict:
        """Read one category's amounts for an explicit month.

        Args:
            plan_id: Plan UUID, last-used, or default.
            month: Month as YYYY-MM-01 or current.
            category_id: Category UUID from get_categories.

        Returns:
            Dictionary with the category object for that month.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return self._error("404.2", "resource_not_found", "The specified resource was not found.")
        resolved_month = self._resolve_month(plan, month)
        category = self._category(plan, category_id)
        if resolved_month is None or category is None:
            return self._error("404.2", "resource_not_found", "The specified resource was not found.")
        return {"data": {"category": self._category_dict(plan, category, resolved_month)}}

    @tool
    def create_category_group(self, plan_id: Optional[str] = None, name: Optional[str] = None) -> dict:
        """Create a category group (column header).

        Args:
            plan_id: Plan UUID, last-used, or default.
            name: New category group name (max 50 characters).

        Returns:
            Dictionary with the created category group.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return self._error("404.2", "resource_not_found", "The specified resource was not found.")
        if name is None or not str(name).strip():
            return self._error("400", "bad_request", "Category group name is required and must be 50 characters or fewer.")
        name = str(name).strip()
        if len(name) > 50:
            return self._error("400", "bad_request", "Category group name is required and must be 50 characters or fewer.")
        self.config.server_knowledge += 1
        group = CategoryGroup(
            id=f"grp-{self.config.next_category_group_id}",
            name=name,
            knowledge=self.config.server_knowledge,
        )
        self.config.next_category_group_id += 1
        plan.category_groups.append(group)
        return {"data": {"category_group": self._group_dict(group)}}

    @tool
    def create_category(self, plan_id: Optional[str] = None, category_group_id: Optional[str] = None,
                        name: Optional[str] = None, note: Optional[str] = None,
                        goal_target: Optional[int] = None, goal_target_date: Optional[str] = None,
                        goal_needs_whole_amount: Optional[bool] = None,
                        goal_frequency: Optional[str] = None) -> dict:
        """Create a category, optionally with an initial savings target.

        Args:
            plan_id: Plan UUID, last-used, or default.
            category_group_id: Non-internal category group UUID.
            name: Category display name.
            note: Optional note.
            goal_target: Optional target amount in milliunits.
            goal_target_date: Optional target completion date.
            goal_needs_whole_amount: Optional Set Aside/Refill flag for NEED targets.
            goal_frequency: Optional recurring NEED frequency.

        Returns:
            Dictionary with the created category.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return self._error("404.2", "resource_not_found", "The specified resource was not found.")
        if name is None or not str(name).strip():
            return self._error("400", "bad_request", "Category name is required.")
        group = self._group(plan, category_group_id)
        if group is None or group.internal:
            return self._error("400", "bad_request", "Invalid category group; internal groups are not allowed.")

        goal_type = None
        if goal_target is not None:
            if not isinstance(goal_target, int) or goal_target <= 0:
                return self._error("400", "bad_request", "goal_target must be a positive integer.")
            if goal_frequency is not None:
                if goal_frequency not in FREQUENCIES:
                    return self._error("400", "bad_request", "Invalid goal frequency.")
                if goal_target_date is not None:
                    return self._error("400", "bad_request", "goal_frequency cannot combine with goal_target_date.")
            if goal_target_date is not None and not self._valid_date(goal_target_date):
                return self._error("400", "bad_request", "Invalid goal target date.")
            goal_type = "TBD" if goal_target_date is not None else "NEED"
            if goal_needs_whole_amount is not None and goal_type != "NEED":
                return self._error("400", "bad_request", "goal_needs_whole_amount is only valid for NEED targets.")
        elif goal_frequency is not None:
            return self._error("400", "bad_request", "goal_frequency requires goal_target.")
        elif goal_needs_whole_amount is not None:
            return self._error("400", "bad_request", "goal_needs_whole_amount requires a goal_target.")

        self.config.server_knowledge += 1
        knowledge = self.config.server_knowledge
        category = Category(
            id=f"cat-{self.config.next_category_id}",
            category_group_id=group.id,
            name=str(name).strip(),
            note=note,
            goal_type=goal_type,
            goal_target=goal_target,
            goal_target_date=goal_target_date,
            goal_needs_whole_amount=goal_needs_whole_amount,
            goal_frequency=goal_frequency,
            goal_creation_month=self.config.current_month if goal_type else None,
            goal_day=1 if goal_frequency else None,
            goal_cadence=1 if goal_frequency else None,
            goal_cadence_frequency=1 if goal_frequency else None,
            knowledge=knowledge,
        )
        self.config.next_category_id += 1
        plan.categories.append(category)
        return {"data": {"category": self._category_dict(plan, category, self.config.current_month)}}

    @tool
    def update_category(self, plan_id: Optional[str] = None, category_id: Optional[str] = None,
                        name: Optional[str] = None, note: Optional[str] = None,
                        category_group_id: Optional[str] = None,
                        goal_target: Optional[int] = _UNSET,
                        goal_target_date: Optional[str] = _UNSET,
                        goal_needs_whole_amount: Optional[bool] = _UNSET,
                        goal_frequency: Optional[str] = _UNSET) -> dict:
        """Edit category details and control the savings target.

        Args:
            plan_id: Plan UUID, last-used, or default.
            category_id: Category UUID from get_categories.
            name: Optional new category name.
            note: Optional new note.
            category_group_id: Optional new non-internal category group UUID.
            goal_target: New target amount; pass null to remove the target.
            goal_target_date: Optional target completion date.
            goal_needs_whole_amount: Optional Set Aside/Refill flag for NEED targets.
            goal_frequency: Optional recurring NEED frequency.

        Returns:
            Dictionary with the updated category.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return self._error("404.2", "resource_not_found", "The specified resource was not found.")
        category = self._category(plan, category_id)
        if category is None:
            return self._error("404.2", "resource_not_found", "The specified resource was not found.")
        if category_group_id is not None:
            group = self._group(plan, category_group_id)
            if group is None or group.internal:
                return self._error("400", "bad_request", "Invalid category group; internal groups are not allowed.")
        if name is not None and not str(name).strip():
            return self._error("400", "bad_request", "Category name cannot be empty.")

        # None is treated as "no change" so that harnesses which fill omitted
        # optional parameters with None do not accidentally alter targets.
        new_target = category.goal_target if (goal_target is _UNSET or goal_target is None) else goal_target
        new_target_date = category.goal_target_date if (goal_target_date is _UNSET or goal_target_date is None) else goal_target_date
        new_whole = category.goal_needs_whole_amount if (goal_needs_whole_amount is _UNSET or goal_needs_whole_amount is None) else goal_needs_whole_amount
        new_freq = category.goal_frequency if (goal_frequency is _UNSET or goal_frequency is None) else goal_frequency

        other_target_provided = (
            (goal_target_date is not _UNSET and goal_target_date is not None)
            or (goal_needs_whole_amount is not _UNSET and goal_needs_whole_amount is not None)
            or (goal_frequency is not _UNSET and goal_frequency is not None)
        )
        other_fields_changed = name is not None or note is not None or category_group_id is not None

        # A call that supplies goal_target=null (and nothing else) removes the target.
        removal_requested = (
            goal_target is None
            and not other_target_provided
            and not other_fields_changed
            and category.goal_target is not None
        )

        target_changed = (goal_target is not _UNSET and goal_target is not None) or other_target_provided

        if removal_requested:
            goal_type = None
            new_target = None
            new_target_date = None
            new_whole = None
            new_freq = None
            target_changed = True
        elif target_changed:
            if new_target is not None and (not isinstance(new_target, int) or new_target <= 0):
                return self._error("400", "bad_request", "goal_target must be a positive integer or null.")
            if new_freq is not None:
                if new_freq not in FREQUENCIES:
                    return self._error("400", "bad_request", "Invalid goal frequency.")
                if new_target is None:
                    return self._error("400", "bad_request", "goal_frequency requires goal_target.")
                if new_target_date is not None:
                    return self._error("400", "bad_request", "goal_frequency cannot combine with goal_target_date.")
            if new_target_date is not None and not self._valid_date(new_target_date):
                return self._error("400", "bad_request", "Invalid goal target date.")
            if category.goal_type is None:
                goal_type = "TBD" if new_target_date is not None else ("NEED" if new_target is not None else None)
            else:
                goal_type = category.goal_type
                if new_target_date is not None:
                    goal_type = "TBD"
            if new_whole is not None and goal_type != "NEED":
                return self._error("400", "bad_request", "goal_needs_whole_amount is only valid for NEED targets.")
        else:
            goal_type = category.goal_type

        self.config.server_knowledge += 1
        knowledge = self.config.server_knowledge
        if name is not None:
            category.name = str(name).strip()
        if note is not None:
            category.note = note
        if category_group_id is not None:
            category.category_group_id = category_group_id

        if target_changed:
            category.goal_target = new_target
            category.goal_target_date = new_target_date
            category.goal_needs_whole_amount = new_whole
            category.goal_frequency = new_freq
            category.goal_type = goal_type
            if goal_type is None:
                category.goal_creation_month = None
                category.goal_day = None
                category.goal_cadence = None
                category.goal_cadence_frequency = None
            else:
                if category.goal_creation_month is None:
                    category.goal_creation_month = self.config.current_month
                if new_freq:
                    category.goal_day = 1
                    category.goal_cadence = 1
                    category.goal_cadence_frequency = 1
                elif goal_type in ("TB", "TBD"):
                    category.goal_day = None
                    category.goal_cadence = None
                    category.goal_cadence_frequency = None

        category.knowledge = knowledge
        return {"data": {"category": self._category_dict(plan, category, self.config.current_month)}}

    @tool
    def update_month_category(self, plan_id: Optional[str] = None, month: Optional[str] = None,
                              category_id: Optional[str] = None, budgeted: Optional[int] = None) -> dict:
        """Assign money to a category for a specific month.

        Args:
            plan_id: Plan UUID, last-used, or default.
            month: Month as YYYY-MM-01 or current.
            category_id: Category UUID from get_categories.
            budgeted: New Assigned amount in milliunits.

        Returns:
            Dictionary with the updated category for that month.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return self._error("404.2", "resource_not_found", "The specified resource was not found.")
        resolved_month = self._resolve_month(plan, month)
        category = self._category(plan, category_id)
        if resolved_month is None or category is None:
            return self._error("404.2", "resource_not_found", "The specified month or category was not found.")
        if category.internal:
            return self._error("400", "bad_request", "Internal categories cannot be assigned.")
        if budgeted is None or not isinstance(budgeted, int) or budgeted < 0:
            return self._error("400", "bad_request", "budgeted must be a non-negative integer.")
        self.config.server_knowledge += 1
        self.config.category_monthly_budgeted.setdefault(category.id, {})[resolved_month] = budgeted
        category.knowledge = self.config.server_knowledge
        return {"data": {"category": self._category_dict(plan, category, resolved_month)}}

    # =====================================================================
    # D. Payees
    # =====================================================================

    @tool
    def get_payees(self, plan_id: Optional[str] = None, last_knowledge_of_server: Optional[int] = None) -> dict:
        """List payees.

        Args:
            plan_id: Plan UUID, last-used, or default.
            last_knowledge_of_server: Optional delta cursor.

        Returns:
            Dictionary with the payees list and server_knowledge.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return self._error("404.2", "resource_not_found", "The specified resource was not found.")
        payees = self._delta(plan.payees, last_knowledge_of_server)
        return {
            "data": {
                "payees": [self._payee_dict(p) for p in payees],
                "server_knowledge": self.config.server_knowledge,
            }
        }

    @tool
    def create_payee(self, plan_id: Optional[str] = None, name: Optional[str] = None) -> dict:
        """Create a payee explicitly for use in transactions.

        Args:
            plan_id: Plan UUID, last-used, or default.
            name: Payee display name.

        Returns:
            Dictionary with the created payee.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return self._error("404.2", "resource_not_found", "The specified resource was not found.")
        if name is None or not str(name).strip():
            return self._error("400", "bad_request", "Payee name is required.")
        name = str(name).strip()
        existing = self._find_payee_by_name(plan, name)
        if existing is not None:
            return {"data": {"payee": self._payee_dict(existing)}}
        self.config.server_knowledge += 1
        payee = Payee(
            id=f"payee-{self.config.next_payee_id}",
            name=name,
            knowledge=self.config.server_knowledge,
        )
        self.config.next_payee_id += 1
        plan.payees.append(payee)
        return {"data": {"payee": self._payee_dict(payee)}}

    # =====================================================================
    # E. Track spending (transactions)
    # =====================================================================

    def _filter_transactions(self, plan: Plan, since_date: Optional[str], until_date: Optional[str],
                             type_filter: Optional[str]) -> List[Transaction]:
        if type_filter is not None and type_filter not in ("uncategorized", "unapproved"):
            raise YnabError("400", "bad_request", "Invalid transaction filter.")
        if since_date is None:
            since_date = self._one_year_before(self.config.current_date)
        result = []
        for txn in plan.transactions:
            if txn.deleted or txn.type != "transaction":
                continue
            if since_date and txn.date < since_date:
                continue
            if until_date and txn.date > until_date:
                continue
            if type_filter == "uncategorized":
                if txn.category_id is not None or self._is_transfer_txn(plan, txn):
                    continue
            if type_filter == "unapproved":
                if txn.approved:
                    continue
            result.append(txn)
        result.sort(key=lambda t: (t.date, t.id))
        return result

    @tool
    def get_transactions(self, plan_id: Optional[str] = None, since_date: Optional[str] = None,
                         until_date: Optional[str] = None, type: Optional[str] = None,
                         last_knowledge_of_server: Optional[int] = None) -> dict:
        """List transactions across the whole plan.

        Args:
            plan_id: Plan UUID, last-used, or default.
            since_date: Optional ISO date; defaults to one year ago.
            until_date: Optional inclusive ISO end date.
            type: Optional uncategorized or unapproved filter.
            last_knowledge_of_server: Optional delta cursor.

        Returns:
            Dictionary with the transactions list and server_knowledge.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return self._error("404.2", "resource_not_found", "The specified resource was not found.")
        if last_knowledge_of_server is not None:
            txns = self._delta(plan.transactions, last_knowledge_of_server)
            txns.sort(key=lambda t: (t.date, t.id))
        else:
            try:
                txns = self._filter_transactions(plan, since_date, until_date, type)
            except YnabError as e:
                return e.error
        return {
            "data": {
                "transactions": [self._transaction_dict(plan, t) for t in txns],
                "server_knowledge": self.config.server_knowledge,
            }
        }

    @tool
    def get_transactions_by_account(self, plan_id: Optional[str] = None, account_id: Optional[str] = None,
                                    since_date: Optional[str] = None, until_date: Optional[str] = None,
                                    type: Optional[str] = None,
                                    last_knowledge_of_server: Optional[int] = None) -> dict:
        """List transactions for one account.

        Args:
            plan_id: Plan UUID, last-used, or default.
            account_id: Account UUID from get_accounts.
            since_date: Optional ISO date; defaults to one year ago.
            until_date: Optional inclusive ISO end date.
            type: Optional uncategorized or unapproved filter.
            last_knowledge_of_server: Optional delta cursor.

        Returns:
            Dictionary with the transactions list and server_knowledge.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return self._error("404.2", "resource_not_found", "The specified resource was not found.")
        account = self._account(plan, account_id)
        if account is None:
            return self._error("404.2", "resource_not_found", "The specified account was not found.")
        if last_knowledge_of_server is not None:
            txns = [t for t in self._delta(plan.transactions, last_knowledge_of_server) if t.account_id == account_id]
            txns.sort(key=lambda t: (t.date, t.id))
        else:
            try:
                txns = [
                    t for t in self._filter_transactions(plan, since_date, until_date, type)
                    if t.account_id == account_id
                ]
            except YnabError as e:
                return e.error
        return {
            "data": {
                "transactions": [self._transaction_dict(plan, t) for t in txns],
                "server_knowledge": self.config.server_knowledge,
            }
        }

    @tool
    def get_transactions_by_category(self, plan_id: Optional[str] = None, category_id: Optional[str] = None,
                                     since_date: Optional[str] = None, until_date: Optional[str] = None,
                                     type: Optional[str] = None,
                                     last_knowledge_of_server: Optional[int] = None) -> dict:
        """List transactions affecting one category, including split legs.

        Args:
            plan_id: Plan UUID, last-used, or default.
            category_id: Category UUID from get_categories.
            since_date: Optional ISO date; defaults to one year ago.
            until_date: Optional inclusive ISO end date.
            type: Optional uncategorized or unapproved filter.
            last_knowledge_of_server: Optional delta cursor.

        Returns:
            Dictionary with the transactions list and server_knowledge.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return self._error("404.2", "resource_not_found", "The specified resource was not found.")
        category = self._category(plan, category_id)
        if category is None:
            return self._error("404.2", "resource_not_found", "The specified category was not found.")
        if type is not None and type not in ("uncategorized", "unapproved"):
            return self._error("400", "bad_request", "Invalid transaction filter.")
        if since_date is None:
            since_date = self._one_year_before(self.config.current_date)
        if last_knowledge_of_server is not None:
            candidates = self._delta(plan.transactions, last_knowledge_of_server)
        else:
            candidates = [t for t in plan.transactions if not t.deleted and t.type == "transaction"]
        result = []
        for txn in candidates:
            if txn.type != "transaction" or txn.deleted:
                continue
            if since_date and txn.date < since_date:
                continue
            if until_date and txn.date > until_date:
                continue
            if txn.subtransactions:
                for sub in txn.subtransactions:
                    if sub.deleted or sub.category_id != category_id:
                        continue
                    if type == "unapproved" and txn.approved:
                        continue
                    result.append(self._subtransaction_dict(plan, sub))
            else:
                if txn.category_id != category_id:
                    continue
                if type == "uncategorized":
                    continue
                if type == "unapproved" and txn.approved:
                    continue
                result.append(self._transaction_dict(plan, txn))
        result.sort(key=lambda d: (d["date"], d["id"]))
        return {
            "data": {
                "transactions": result,
                "server_knowledge": self.config.server_knowledge,
            }
        }

    @tool
    def get_transactions_by_month(self, plan_id: Optional[str] = None, month: Optional[str] = None,
                                  since_date: Optional[str] = None, until_date: Optional[str] = None,
                                  type: Optional[str] = None,
                                  last_knowledge_of_server: Optional[int] = None) -> dict:
        """List transactions in a specific month.

        Args:
            plan_id: Plan UUID, last-used, or default.
            month: Month as YYYY-MM-01 or current.
            since_date: Optional ISO date; defaults to one year ago.
            until_date: Optional inclusive ISO end date.
            type: Optional uncategorized or unapproved filter.
            last_knowledge_of_server: Optional delta cursor.

        Returns:
            Dictionary with the transactions list and server_knowledge.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return self._error("404.2", "resource_not_found", "The specified resource was not found.")
        resolved_month = self._resolve_month(plan, month)
        if resolved_month is None:
            return self._error("404.2", "resource_not_found", "The specified month was not found.")
        if last_knowledge_of_server is not None:
            txns = [t for t in self._delta(plan.transactions, last_knowledge_of_server) if t.date.startswith(resolved_month[:7])]
            txns.sort(key=lambda t: (t.date, t.id))
        else:
            try:
                txns = [
                    t for t in self._filter_transactions(plan, since_date, until_date, type)
                    if t.date.startswith(resolved_month[:7])
                ]
            except YnabError as e:
                return e.error
        return {
            "data": {
                "transactions": [self._transaction_dict(plan, t) for t in txns],
                "server_knowledge": self.config.server_knowledge,
            }
        }

    @tool
    def create_transaction(self, plan_id: Optional[str] = None, transaction: Optional[dict] = None,
                           transactions: Optional[list] = None) -> dict:
        """Create one or more transactions, including splits and transfers.

        Args:
            plan_id: Plan UUID, last-used, or default.
            transaction: Single NewTransaction object.
            transactions: Bulk list of NewTransaction objects.

        Returns:
            Dictionary with created transaction_ids and duplicate_import_ids.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return self._error("404.2", "resource_not_found", "The specified resource was not found.")
        if (transaction is None) == (transactions is None):
            return self._error("400", "bad_request", "Provide exactly one of transaction or transactions.")
        if transaction is not None:
            items = [transaction]
        else:
            if not isinstance(transactions, list) or not transactions:
                return self._error("400", "bad_request", "transactions must be a non-empty list.")
            items = transactions

        seen_imports = set()
        preps = []
        for item in items:
            try:
                preps.append(self._prepare_transaction(plan, item, seen_imports))
            except YnabError as e:
                return e.error

        created_ids = []
        for prep in preps:
            created_ids.extend(self._write_transaction(plan, prep))
        return {"data": {"transaction_ids": created_ids, "duplicate_import_ids": []}}

    @tool
    def update_transaction(self, plan_id: Optional[str] = None, transaction_id: Optional[str] = None,
                           transaction: Optional[dict] = None) -> dict:
        """Edit an existing transaction.

        Args:
            plan_id: Plan UUID, last-used, or default.
            transaction_id: Transaction UUID from a transactions read.
            transaction: Updated NewTransaction fields to replace.

        Returns:
            Dictionary with the updated transaction.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return self._error("404.2", "resource_not_found", "The specified resource was not found.")
        txn = self._transaction(plan, transaction_id)
        if txn is None:
            return self._error("404.2", "resource_not_found", "The specified transaction was not found.")
        if transaction is None or not isinstance(transaction, dict):
            return self._error("400", "bad_request", "transaction must be a dictionary.")

        counterpart = self._transaction(plan, txn.transfer_transaction_id) if txn.transfer_transaction_id else None

        # ---- validate merged values ----
        new_date = transaction.get("date", txn.date)
        if not self._valid_date(new_date):
            return self._error("400", "bad_request", "Invalid transaction date.")
        if new_date > self.config.current_date:
            return self._error("400", "bad_request", "Future dates are not permitted; use a scheduled transaction.")
        new_amount = transaction.get("amount", txn.amount)
        if new_amount is None or not isinstance(new_amount, int):
            return self._error("400", "bad_request", "amount must be an integer.")
        new_cleared = transaction.get("cleared", txn.cleared)
        if new_cleared not in CLEARED_STATUSES:
            return self._error("400", "bad_request", "Invalid cleared status.")
        new_flag_color = transaction.get("flag_color", txn.flag_color)
        if new_flag_color is not None and new_flag_color not in TRANSACTION_FLAG_COLORS:
            return self._error("400", "bad_request", "Invalid flag color.")
        new_account_id = transaction.get("account_id", txn.account_id)
        account = self._account(plan, new_account_id)
        if account is None:
            return self._error("400", "bad_request", "Account not found.")
        new_memo = transaction.get("memo", txn.memo)
        new_approved = transaction.get("approved", txn.approved)
        new_flag_name = transaction.get("flag_name", txn.flag_name)

        new_payee_id = transaction.get("payee_id", txn.payee_id)
        payee_name_to_resolve = None
        if new_payee_id is not None:
            if self._payee(plan, new_payee_id) is None:
                return self._error("400", "bad_request", "Payee not found.")
        else:
            payee_name = transaction.get("payee_name")
            if payee_name is not None and str(payee_name).strip():
                existing = self._find_payee_by_name(plan, str(payee_name).strip())
                if existing is not None:
                    new_payee_id = existing.id
                else:
                    payee_name_to_resolve = str(payee_name).strip()

        is_transfer = new_payee_id is not None and self._is_transfer_payee(plan, new_payee_id)
        dest_account_id = None
        new_category_id = transaction.get("category_id", txn.category_id)
        if is_transfer:
            new_category_id = None
            dest_payee = self._payee(plan, new_payee_id)
            dest_account_id = dest_payee.transfer_account_id
            if self._account(plan, dest_account_id) is None:
                return self._error("400", "bad_request", "Transfer destination account not found.")
            if dest_account_id == new_account_id:
                return self._error("400", "bad_request", "Transfer source and destination accounts must differ.")
        elif new_category_id is not None:
            if self._category(plan, new_category_id) is None:
                return self._error("400", "bad_request", "Category not found.")
        if not account.on_budget:
            new_category_id = None

        subs_changed = "subtransactions" in transaction
        new_subs = None
        if subs_changed:
            subs_input = transaction.get("subtransactions")
            if subs_input:
                if is_transfer:
                    return self._error("400", "bad_request", "Transfers cannot be split transactions.")
                if new_category_id is not None:
                    return self._error("400", "bad_request", "Split transactions require category_id null.")
                if not isinstance(subs_input, list) or len(subs_input) == 0:
                    return self._error("400", "bad_request", "subtransactions must be a non-empty list.")
                total = 0
                for s in subs_input:
                    if not isinstance(s, dict):
                        return self._error("400", "bad_request", "Invalid subtransaction.")
                    sa = s.get("amount")
                    sc = s.get("category_id")
                    if sa is None or not isinstance(sa, int):
                        return self._error("400", "bad_request", "Each subtransaction requires an integer amount.")
                    if not sc or self._category(plan, sc) is None:
                        return self._error("400", "bad_request", "Each subtransaction requires a valid category_id.")
                    total += sa
                if total != new_amount:
                    return self._error("400", "bad_request", "Subtransaction amounts must sum to the parent amount.")
                new_subs = subs_input
                new_category_id = None
            else:
                new_subs = []
        elif txn.subtransactions and is_transfer:
            return self._error("400", "bad_request", "Cannot convert a split transaction to a transfer without clearing subtransactions.")

        if payee_name_to_resolve is not None:
            new_payee_id = self._resolve_or_create_payee(plan, payee_name_to_resolve).id
            is_transfer = new_payee_id is not None and self._is_transfer_payee(plan, new_payee_id)
            if is_transfer:
                dest_payee = self._payee(plan, new_payee_id)
                dest_account_id = dest_payee.transfer_account_id
                if dest_account_id == new_account_id:
                    return self._error("400", "bad_request", "Transfer source and destination accounts must differ.")
                new_category_id = None

        # ---- apply ----
        self.config.server_knowledge += 1
        knowledge = self.config.server_knowledge
        old_amount = txn.amount
        old_account_id = txn.account_id

        old_acc = self._account(plan, old_account_id)
        new_acc = self._account(plan, new_account_id)
        if old_acc:
            old_acc.balance -= old_amount
            old_acc.knowledge = knowledge
        if new_acc:
            new_acc.balance += new_amount
            new_acc.knowledge = knowledge

        if counterpart:
            dest_acc = self._account(plan, counterpart.account_id)
            if not is_transfer or dest_account_id != counterpart.account_id:
                counterpart.deleted = True
                counterpart.knowledge = knowledge
                if dest_acc:
                    dest_acc.balance -= counterpart.amount
                    dest_acc.knowledge = knowledge

        if is_transfer:
            dest_acc = self._account(plan, dest_account_id)
            source_payee = None
            if new_acc and new_acc.transfer_payee_id:
                source_payee = self._payee(plan, new_acc.transfer_payee_id)
            if counterpart and not counterpart.deleted and counterpart.account_id == dest_account_id:
                old_pair_amount = counterpart.amount
                counterpart.date = new_date
                counterpart.amount = -new_amount
                counterpart.memo = new_memo
                counterpart.cleared = new_cleared
                counterpart.approved = new_approved
                counterpart.flag_color = new_flag_color
                counterpart.flag_name = new_flag_name
                counterpart.account_id = dest_account_id
                counterpart.payee_id = source_payee.id if source_payee else None
                counterpart.category_id = None
                counterpart.knowledge = knowledge
                if dest_acc:
                    dest_acc.balance += (-new_amount - old_pair_amount)
                    dest_acc.knowledge = knowledge
            else:
                pair_id = f"txn-{self.config.next_transaction_id}"
                self.config.next_transaction_id += 1
                pair = Transaction(
                    id=pair_id,
                    date=new_date,
                    amount=-new_amount,
                    memo=new_memo,
                    cleared=new_cleared,
                    approved=new_approved,
                    flag_color=new_flag_color,
                    flag_name=new_flag_name,
                    account_id=dest_account_id,
                    payee_id=source_payee.id if source_payee else None,
                    category_id=None,
                    transfer_account_id=new_account_id,
                    transfer_transaction_id=txn.id,
                    knowledge=knowledge,
                )
                plan.transactions.append(pair)
                counterpart = pair
                txn.transfer_transaction_id = pair_id
                if dest_acc:
                    dest_acc.balance += -new_amount
                    dest_acc.knowledge = knowledge
            txn.transfer_account_id = dest_account_id
            txn.transfer_transaction_id = counterpart.id
        else:
            txn.transfer_account_id = None
            txn.transfer_transaction_id = None

        txn.date = new_date
        txn.amount = new_amount
        txn.memo = new_memo
        txn.cleared = new_cleared
        txn.approved = new_approved
        txn.flag_color = new_flag_color
        txn.flag_name = new_flag_name
        txn.account_id = new_account_id
        txn.payee_id = new_payee_id
        txn.category_id = new_category_id
        txn.knowledge = knowledge

        if new_subs is not None:
            if new_subs:
                txn.subtransactions = self._build_subs(
                    plan, new_subs, txn.id, knowledge, new_account_id, new_date, new_cleared, new_approved
                )
            else:
                txn.subtransactions = []
        elif txn.subtransactions and new_amount != old_amount:
            txn.subtransactions = self._scale_subs(txn.subtransactions, new_amount)
            for sub in txn.subtransactions:
                sub.knowledge = knowledge

        affected = {old_account_id, new_account_id}
        if counterpart:
            affected.add(counterpart.account_id)
        for acc_id in affected:
            acc = self._account(plan, acc_id)
            if acc:
                self._recompute_cleared(plan, acc)

        return {"data": {"transaction": self._transaction_dict(plan, txn)}}

    @tool
    def delete_transaction(self, plan_id: Optional[str] = None, transaction_id: Optional[str] = None) -> dict:
        """Remove a mis-entered transaction.

        Args:
            plan_id: Plan UUID, last-used, or default.
            transaction_id: Transaction UUID from a transactions read.

        Returns:
            Dictionary with empty data.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return self._error("404.2", "resource_not_found", "The specified resource was not found.")
        txn = self._transaction(plan, transaction_id)
        if txn is None:
            return self._error("404.2", "resource_not_found", "The specified transaction was not found.")
        self.config.server_knowledge += 1
        knowledge = self.config.server_knowledge
        txn.deleted = True
        txn.knowledge = knowledge
        account = self._account(plan, txn.account_id)
        if account:
            account.balance -= txn.amount
            account.knowledge = knowledge
        pair = None
        if txn.transfer_transaction_id:
            pair = self._transaction(plan, txn.transfer_transaction_id)
        if pair:
            pair.deleted = True
            pair.knowledge = knowledge
            dest = self._account(plan, pair.account_id)
            if dest:
                dest.balance -= pair.amount
                dest.knowledge = knowledge
        affected_ids = {txn.account_id}
        if pair:
            affected_ids.add(pair.account_id)
        for acc_id in affected_ids:
            acc_obj = self._account(plan, acc_id)
            if acc_obj:
                self._recompute_cleared(plan, acc_obj)
        return {"data": {}}

    # =====================================================================
    # F. Model recurring obligations
    # =====================================================================

    @tool
    def get_scheduled_transactions(self, plan_id: Optional[str] = None,
                                   last_knowledge_of_server: Optional[int] = None) -> dict:
        """List recurring future transactions.

        Args:
            plan_id: Plan UUID, last-used, or default.
            last_knowledge_of_server: Optional delta cursor.

        Returns:
            Dictionary with the scheduled_transactions list and server_knowledge.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return self._error("404.2", "resource_not_found", "The specified resource was not found.")
        scheduled = self._delta(plan.scheduled_transactions, last_knowledge_of_server)
        return {
            "data": {
                "scheduled_transactions": [self._scheduled_dict(plan, s) for s in scheduled],
                "server_knowledge": self.config.server_knowledge,
            }
        }

    @tool
    def create_scheduled_transaction(self, plan_id: Optional[str] = None,
                                     date_first: Optional[str] = None, frequency: Optional[str] = None,
                                     amount: Optional[int] = None, account_id: Optional[str] = None,
                                     payee_id: Optional[str] = None, category_id: Optional[str] = None,
                                     memo: Optional[str] = None, flag_color: Optional[str] = None,
                                     subtransactions: Optional[list] = None) -> dict:
        """Create a recurring future obligation.

        Args:
            plan_id: Plan UUID, last-used, or default.
            date_first: First occurrence date YYYY-MM-DD.
            frequency: Recurring frequency enum.
            amount: Signed amount in milliunits.
            account_id: Account UUID from get_accounts.
            payee_id: Optional payee UUID from get_payees.
            category_id: Optional category UUID from get_categories.
            memo: Optional memo.
            flag_color: Optional flag color.
            subtransactions: Optional split legs.

        Returns:
            Dictionary with the created scheduled transaction.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return self._error("404.2", "resource_not_found", "The specified resource was not found.")
        if not date_first or not self._valid_date(date_first):
            return self._error("400", "bad_request", "Invalid scheduled transaction date.")
        if frequency not in FREQUENCIES:
            return self._error("400", "bad_request", "Invalid frequency.")
        if amount is None or not isinstance(amount, int):
            return self._error("400", "bad_request", "amount must be an integer.")
        account = self._account(plan, account_id)
        if account is None:
            return self._error("400", "bad_request", "Account not found.")
        if payee_id is not None and self._payee(plan, payee_id) is None:
            return self._error("400", "bad_request", "Payee not found.")
        if category_id is not None and self._category(plan, category_id) is None:
            return self._error("400", "bad_request", "Category not found.")
        if flag_color is not None and flag_color not in TRANSACTION_FLAG_COLORS:
            return self._error("400", "bad_request", "Invalid flag color.")
        is_transfer = payee_id is not None and self._is_transfer_payee(plan, payee_id)
        if is_transfer:
            category_id = None
        subs = []
        if subtransactions:
            if not isinstance(subtransactions, list) or len(subtransactions) == 0:
                return self._error("400", "bad_request", "subtransactions must be a non-empty list.")
            total = 0
            for s in subtransactions:
                if not isinstance(s, dict):
                    return self._error("400", "bad_request", "Invalid subtransaction.")
                sa = s.get("amount")
                sc = s.get("category_id")
                if sa is None or not isinstance(sa, int):
                    return self._error("400", "bad_request", "Each subtransaction requires an integer amount.")
                if not sc or self._category(plan, sc) is None:
                    return self._error("400", "bad_request", "Each subtransaction requires a valid category_id.")
                total += sa
            if total != amount:
                return self._error("400", "bad_request", "Subtransaction amounts must sum to the parent amount.")
        self.config.server_knowledge += 1
        knowledge = self.config.server_knowledge
        scheduled_id = f"sched-{self.config.next_scheduled_transaction_id}"
        self.config.next_scheduled_transaction_id += 1
        date_next = self._next_occurrence(date_first, frequency, self.config.current_date)
        subs_models = self._build_subs(
            plan, subtransactions or [], scheduled_id, knowledge, account_id, date_first, "uncleared", False
        )
        scheduled = ScheduledTransaction(
            id=scheduled_id,
            date_first=date_first,
            date_next=date_next,
            frequency=frequency,
            amount=amount,
            memo=memo,
            flag_color=flag_color,
            account_id=account_id,
            payee_id=payee_id,
            category_id=category_id,
            subtransactions=subs_models,
            knowledge=knowledge,
        )
        plan.scheduled_transactions.append(scheduled)
        return {"data": {"scheduled_transaction": self._scheduled_dict(plan, scheduled)}}

    @tool
    def update_scheduled_transaction(self, plan_id: Optional[str] = None,
                                     scheduled_transaction_id: Optional[str] = None,
                                     scheduled_transaction: Optional[dict] = None) -> dict:
        """Change a recurring schedule.

        Args:
            plan_id: Plan UUID, last-used, or default.
            scheduled_transaction_id: Scheduled transaction UUID.
            scheduled_transaction: Fields to replace.

        Returns:
            Dictionary with the updated scheduled transaction.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return self._error("404.2", "resource_not_found", "The specified resource was not found.")
        scheduled = self._scheduled(plan, scheduled_transaction_id)
        if scheduled is None:
            return self._error("404.2", "resource_not_found", "The specified scheduled transaction was not found.")
        if scheduled_transaction is None or not isinstance(scheduled_transaction, dict):
            return self._error("400", "bad_request", "scheduled_transaction must be a dictionary.")

        new_date_first = scheduled_transaction.get("date_first", scheduled.date_first)
        if not self._valid_date(new_date_first):
            return self._error("400", "bad_request", "Invalid scheduled transaction date.")
        new_frequency = scheduled_transaction.get("frequency", scheduled.frequency)
        if new_frequency not in FREQUENCIES:
            return self._error("400", "bad_request", "Invalid frequency.")
        new_amount = scheduled_transaction.get("amount", scheduled.amount)
        if new_amount is None or not isinstance(new_amount, int):
            return self._error("400", "bad_request", "amount must be an integer.")
        new_account_id = scheduled_transaction.get("account_id", scheduled.account_id)
        if self._account(plan, new_account_id) is None:
            return self._error("400", "bad_request", "Account not found.")
        new_payee_id = scheduled_transaction.get("payee_id", scheduled.payee_id)
        if new_payee_id is not None and self._payee(plan, new_payee_id) is None:
            return self._error("400", "bad_request", "Payee not found.")
        new_category_id = scheduled_transaction.get("category_id", scheduled.category_id)
        is_transfer = new_payee_id is not None and self._is_transfer_payee(plan, new_payee_id)
        if is_transfer:
            new_category_id = None
        elif new_category_id is not None and self._category(plan, new_category_id) is None:
            return self._error("400", "bad_request", "Category not found.")
        new_flag_color = scheduled_transaction.get("flag_color", scheduled.flag_color)
        if new_flag_color is not None and new_flag_color not in TRANSACTION_FLAG_COLORS:
            return self._error("400", "bad_request", "Invalid flag color.")
        new_memo = scheduled_transaction.get("memo", scheduled.memo)

        new_subs = scheduled_transaction.get("subtransactions")
        if new_subs is not None:
            if not isinstance(new_subs, list):
                return self._error("400", "bad_request", "subtransactions must be a list.")
            total = 0
            for s in new_subs:
                if not isinstance(s, dict):
                    return self._error("400", "bad_request", "Invalid subtransaction.")
                sa = s.get("amount")
                sc = s.get("category_id")
                if sa is None or not isinstance(sa, int):
                    return self._error("400", "bad_request", "Each subtransaction requires an integer amount.")
                if not sc or self._category(plan, sc) is None:
                    return self._error("400", "bad_request", "Each subtransaction requires a valid category_id.")
                total += sa
            if total != new_amount:
                return self._error("400", "bad_request", "Subtransaction amounts must sum to the parent amount.")

        self.config.server_knowledge += 1
        knowledge = self.config.server_knowledge
        scheduled.date_first = new_date_first
        scheduled.frequency = new_frequency
        scheduled.amount = new_amount
        scheduled.account_id = new_account_id
        scheduled.payee_id = new_payee_id
        scheduled.category_id = new_category_id
        scheduled.memo = new_memo
        scheduled.flag_color = new_flag_color
        scheduled.knowledge = knowledge
        if new_subs is not None:
            scheduled.subtransactions = self._build_subs(
                plan, new_subs, scheduled.id, knowledge, new_account_id, new_date_first, "uncleared", False
            )
        scheduled.date_next = self._next_occurrence(new_date_first, new_frequency, self.config.current_date)
        return {"data": {"scheduled_transaction": self._scheduled_dict(plan, scheduled)}}

    @tool
    def delete_scheduled_transaction(self, plan_id: Optional[str] = None,
                                     scheduled_transaction_id: Optional[str] = None) -> dict:
        """Cancel a future recurring series.

        Args:
            plan_id: Plan UUID, last-used, or default.
            scheduled_transaction_id: Scheduled transaction UUID.

        Returns:
            Dictionary with empty data.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return self._error("404.2", "resource_not_found", "The specified resource was not found.")
        scheduled = self._scheduled(plan, scheduled_transaction_id)
        if scheduled is None:
            return self._error("404.2", "resource_not_found", "The specified scheduled transaction was not found.")
        self.config.server_knowledge += 1
        scheduled.deleted = True
        scheduled.knowledge = self.config.server_knowledge
        return {"data": {}}

    # =====================================================================
    # G. Verify effects
    # =====================================================================

    @tool
    def get_plan_month(self, plan_id: Optional[str] = None, month: Optional[str] = None) -> dict:
        """Return a month's full detail with per-category amounts.

        Args:
            plan_id: Plan UUID, last-used, or default.
            month: Month as YYYY-MM-01 or current.

        Returns:
            Dictionary with the month detail including categories.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return self._error("404.2", "resource_not_found", "The specified resource was not found.")
        resolved_month = self._resolve_month(plan, month)
        if resolved_month is None:
            return self._error("404.2", "resource_not_found", "The specified month was not found.")
        return {"data": {"month": self._month_dict(plan, resolved_month, include_categories=True)}}

    @tool
    def get_money_movements(self, plan_id: Optional[str] = None) -> dict:
        """Read the log of category-to-category reallocations.

        Args:
            plan_id: Plan UUID, last-used, or default.

        Returns:
            Dictionary with the money_movements list.
        """
        plan = self._resolve_plan(plan_id)
        if plan is None:
            return self._error("404.2", "resource_not_found", "The specified resource was not found.")
        movements = [m for m in plan.money_movements if not m.deleted]
        return {"data": {"money_movements": [self._movement_dict(m) for m in movements]}}


DATABASE_SCHEMA = [
    CurrencyFormat,
    DateFormat,
    Account,
    CategoryGroup,
    Category,
    Payee,
    SubTransaction,
    Transaction,
    ScheduledTransaction,
    MoneyMovement,
    MonthSummary,
    Plan,
    YNABConfig,
]

TOOL_CLASS = YNAB
