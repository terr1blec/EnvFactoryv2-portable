"""
Plaid Financial Data Aggregation Environment.

Sandbox-only environment for linking bank accounts and retrieving
financial data (accounts, transactions, balances, auth numbers, identity).
"""

import datetime

from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any
from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Reference / default data
# ---------------------------------------------------------------------------

SANDBOX_INSTITUTIONS: Dict[str, Dict[str, Any]] = {
    "ins_109508": {
        "name": "First Platypus Bank",
        "oauth": False,
    },
    "ins_130016": {
        "name": "First Platypus Balance Bank",
        "oauth": False,
    },
    "ins_109509": {
        "name": "First Gingham Credit Union",
        "oauth": False,
    },
    "ins_109510": {
        "name": "Tattersall Federal Credit Union",
        "oauth": False,
    },
    "ins_109511": {
        "name": "Tartan Bank",
        "oauth": False,
    },
    "ins_109512": {
        "name": "Houndstooth Bank",
        "oauth": False,
    },
    "ins_135858": {
        "name": "Windowpane Bank",
        "oauth": False,
    },
    "ins_127287": {
        "name": "Platypus OAuth Bank",
        "oauth": True,
    },
    "ins_117650": {
        "name": "Royal Bank of Plaid",
        "oauth": False,
    },
    "ins_132361": {
        "name": "Unhealthy Platypus Bank - Down",
        "oauth": False,
    },
}

# Default account definitions per institution + username combination.
# Each entry is a list of dicts describing accounts that will be created.
DEFAULT_ACCOUNT_DEFS: Dict[str, Dict[str, List[Dict[str, Any]]]] = {
    "ins_109508": {
        "user_good": [
            {
                "name": "Plaid Checking",
                "official_name": "Plaid Checking",
                "type": "depository",
                "subtype": "checking",
                "mask": "9606",
                "available": 100.0,
                "current": 110.0,
                "limit": None,
                "iso_currency_code": "USD",
            },
            {
                "name": "Plaid Saving",
                "official_name": "Plaid Saving",
                "type": "depository",
                "subtype": "savings",
                "mask": "1111",
                "available": 200.0,
                "current": 210.0,
                "limit": None,
                "iso_currency_code": "USD",
            },
            {
                "name": "Plaid Credit Card",
                "official_name": "Plaid Credit Card",
                "type": "credit",
                "subtype": "credit card",
                "mask": "4444",
                "available": 500.0,
                "current": 500.0,
                "limit": 2000.0,
                "iso_currency_code": "USD",
            },
        ],
    },
    "ins_109509": {
        "user_good": [
            {
                "name": "Gingham Checking",
                "official_name": "Gingham Checking",
                "type": "depository",
                "subtype": "checking",
                "mask": "1234",
                "available": 500.0,
                "current": 520.0,
                "limit": None,
                "iso_currency_code": "USD",
            },
            {
                "name": "Gingham Savings",
                "official_name": "Gingham Savings",
                "type": "depository",
                "subtype": "savings",
                "mask": "5678",
                "available": 1000.0,
                "current": 1050.0,
                "limit": None,
                "iso_currency_code": "USD",
            },
        ],
    },
}

# Default ACH numbers for depository accounts, keyed by (institution_id, username, account_name).
DEFAULT_ACH_NUMBERS: Dict[str, Dict[str, Dict[str, Dict[str, Any]]]] = {
    "ins_109508": {
        "user_good": {
            "Plaid Checking": {
                "routing": "011401533",
                "account": "9900009606",
                "wire_routing": "011401533",
            },
            "Plaid Saving": {
                "routing": "011401533",
                "account": "9900001111",
                "wire_routing": "011401533",
            },
        },
    },
    "ins_109509": {
        "user_good": {
            "Gingham Checking": {
                "routing": "021000021",
                "account": "9900001234",
                "wire_routing": "021000021",
            },
            "Gingham Savings": {
                "routing": "021000021",
                "account": "9900005678",
                "wire_routing": "021000021",
            },
        },
    },
}

# Default identity data per (institution_id, username)
DEFAULT_IDENTITY: Dict[str, Dict[str, Dict[str, Any]]] = {
    "ins_109508": {
        "user_good": {
            "names": ["John Doe"],
            "phone_numbers": [
                {"data": "+1-555-123-4567", "primary": True, "type": "mobile"},
            ],
            "emails": [
                {"data": "john.doe@example.com", "primary": True, "type": "primary"},
            ],
            "addresses": [
                {
                    "data": {
                        "city": "San Francisco",
                        "region": "CA",
                        "street": "123 Main St",
                        "postal_code": "94105",
                        "country": "US",
                    },
                    "primary": True,
                },
            ],
        },
    },
    "ins_109509": {
        "user_good": {
            "names": ["Jane Smith"],
            "phone_numbers": [
                {"data": "+1-555-987-6543", "primary": True, "type": "mobile"},
            ],
            "emails": [
                {"data": "jane.smith@example.com", "primary": True, "type": "primary"},
            ],
            "addresses": [
                {
                    "data": {
                        "city": "New York",
                        "region": "NY",
                        "street": "456 Park Ave",
                        "postal_code": "10001",
                        "country": "US",
                    },
                    "primary": True,
                },
            ],
        },
    },
}

# Also provide the same identity for user_transactions_dynamic etc.
for inst_id in ("ins_109508", "ins_109509"):
    for extra_user in ("user_transactions_dynamic", "user_yuppie", "user_small_business"):
        if extra_user not in DEFAULT_IDENTITY.get(inst_id, {}):
            if inst_id in DEFAULT_IDENTITY and "user_good" in DEFAULT_IDENTITY[inst_id]:
                if inst_id not in DEFAULT_IDENTITY:
                    DEFAULT_IDENTITY[inst_id] = {}
                DEFAULT_IDENTITY[inst_id][extra_user] = DEFAULT_IDENTITY[inst_id]["user_good"]

# Default transaction templates for user_good (spanning ~90 days)
DEFAULT_TRANSACTION_TEMPLATES: List[Dict[str, Any]] = [
    {"name": "United Airlines", "amount": 45.50, "merchant_name": "United Airlines",
     "payment_channel": "online", "category_primary": "TRAVEL",
     "category_detailed": "TRAVEL_FLIGHTS", "days_ago": 1},
    {"name": "Uber", "amount": 12.34, "merchant_name": "Uber",
     "payment_channel": "online", "category_primary": "TRAVEL",
     "category_detailed": "TRAVEL_RIDE_SHARE", "days_ago": 2},
    {"name": "Amazon", "amount": 67.89, "merchant_name": "Amazon",
     "payment_channel": "online", "category_primary": "SHOPPING",
     "category_detailed": "SHOPPING_ELECTRONICS", "days_ago": 3},
    {"name": "Starbucks", "amount": 5.75, "merchant_name": "Starbucks",
     "payment_channel": "in store", "category_primary": "FOOD_AND_DRINK",
     "category_detailed": "FOOD_AND_DRINK_COFFEE", "days_ago": 4},
    {"name": "Whole Foods", "amount": 83.21, "merchant_name": "Whole Foods",
     "payment_channel": "in store", "category_primary": "FOOD_AND_DRINK",
     "category_detailed": "FOOD_AND_DRINK_GROCERIES", "days_ago": 5},
    {"name": "Netflix", "amount": 15.99, "merchant_name": "Netflix",
     "payment_channel": "online", "category_primary": "ENTERTAINMENT",
     "category_detailed": "ENTERTAINMENT_TV_STREAMING", "days_ago": 7},
    {"name": "Shell Gas", "amount": 42.50, "merchant_name": "Shell",
     "payment_channel": "in store", "category_primary": "TRANSPORTATION",
     "category_detailed": "TRANSPORTATION_GAS", "days_ago": 10},
    {"name": "Chipotle", "amount": 14.25, "merchant_name": "Chipotle",
     "payment_channel": "in store", "category_primary": "FOOD_AND_DRINK",
     "category_detailed": "FOOD_AND_DRINK_RESTAURANT", "days_ago": 12},
    {"name": "Payroll Deposit", "amount": -2500.00, "merchant_name": "Employer Inc",
     "payment_channel": "other", "category_primary": "INCOME",
     "category_detailed": "INCOME_SALARY", "days_ago": 14},
    {"name": "Comcast", "amount": 89.99, "merchant_name": "Comcast",
     "payment_channel": "online", "category_primary": "UTILITIES",
     "category_detailed": "UTILITIES_INTERNET", "days_ago": 15},
    {"name": "Trader Joe's", "amount": 47.30, "merchant_name": "Trader Joe's",
     "payment_channel": "in store", "category_primary": "FOOD_AND_DRINK",
     "category_detailed": "FOOD_AND_DRINK_GROCERIES", "days_ago": 18},
    {"name": "Lyft", "amount": 18.75, "merchant_name": "Lyft",
     "payment_channel": "online", "category_primary": "TRAVEL",
     "category_detailed": "TRAVEL_RIDE_SHARE", "days_ago": 20},
    {"name": "Target", "amount": 36.42, "merchant_name": "Target",
     "payment_channel": "in store", "category_primary": "SHOPPING",
     "category_detailed": "SHOPPING_PETS", "days_ago": 22},
    {"name": "Payroll Deposit", "amount": -2500.00, "merchant_name": "Employer Inc",
     "payment_channel": "other", "category_primary": "INCOME",
     "category_detailed": "INCOME_SALARY", "days_ago": 28},
    {"name": "Rent Payment", "amount": 2200.00, "merchant_name": "Landlord Properties",
     "payment_channel": "online", "category_primary": "HOME",
     "category_detailed": "HOME_RENT", "days_ago": 30},
    {"name": "PG&E", "amount": 65.00, "merchant_name": "PG&E",
     "payment_channel": "online", "category_primary": "UTILITIES",
     "category_detailed": "UTILITIES_ELECTRIC", "days_ago": 32},
    {"name": "Doordash", "amount": 32.50, "merchant_name": "DoorDash",
     "payment_channel": "online", "category_primary": "FOOD_AND_DRINK",
     "category_detailed": "FOOD_AND_DRINK_RESTAURANT", "days_ago": 35},
    {"name": "Walgreens", "amount": 22.15, "merchant_name": "Walgreens",
     "payment_channel": "in store", "category_primary": "HEALTHCARE",
     "category_detailed": "HEALTHCARE_PHARMACY", "days_ago": 38},
    {"name": "Payroll Deposit", "amount": -2500.00, "merchant_name": "Employer Inc",
     "payment_channel": "other", "category_primary": "INCOME",
     "category_detailed": "INCOME_SALARY", "days_ago": 42},
    {"name": "Spotify", "amount": 9.99, "merchant_name": "Spotify",
     "payment_channel": "online", "category_primary": "ENTERTAINMENT",
     "category_detailed": "ENTERTAINMENT_MUSIC", "days_ago": 45},
    {"name": "Chevron", "amount": 55.00, "merchant_name": "Chevron",
     "payment_channel": "in store", "category_primary": "TRANSPORTATION",
     "category_detailed": "TRANSPORTATION_GAS", "days_ago": 48},
    {"name": "Payroll Deposit", "amount": -2500.00, "merchant_name": "Employer Inc",
     "payment_channel": "other", "category_primary": "INCOME",
     "category_detailed": "INCOME_SALARY", "days_ago": 56},
    {"name": "Transfer to Savings", "amount": 500.00, "merchant_name": "Internal Transfer",
     "payment_channel": "online", "category_primary": "TRANSFER_OUT",
     "category_detailed": "TRANSFER_OUT_ACCOUNT_TRANSFER", "days_ago": 60},
    {"name": "Payroll Deposit", "amount": -2500.00, "merchant_name": "Employer Inc",
     "payment_channel": "other", "category_primary": "INCOME",
     "category_detailed": "INCOME_SALARY", "days_ago": 70},
    {"name": "Insurance Payment", "amount": 125.00, "merchant_name": "State Farm",
     "payment_channel": "online", "category_primary": "TRANSPORTATION",
     "category_detailed": "TRANSPORTATION_AUTO_INSURANCE", "days_ago": 75},
    {"name": "Dental Checkup", "amount": 75.00, "merchant_name": "Smile Dental",
     "payment_channel": "in store", "category_primary": "HEALTHCARE",
     "category_detailed": "HEALTHCARE_DENTIST", "days_ago": 80},
    {"name": "Payroll Deposit", "amount": -2500.00, "merchant_name": "Employer Inc",
     "payment_channel": "other", "category_primary": "INCOME",
     "category_detailed": "INCOME_SALARY", "days_ago": 84},
]


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------

class ACHNumber(BaseModel):
    """ACH routing and account numbers for US electronic transfers."""
    account_id: str = Field(..., description="Plaid account ID this number belongs to")
    account: str = Field(..., description="Account number for ACH transfer")
    routing: str = Field(..., description="ACH routing number")
    wire_routing: Optional[str] = Field(default=None, description="Wire transfer routing number")
    is_tokenized_account_number: bool = Field(default=False, description="Whether account number is tokenized")


class EFTNumber(BaseModel):
    """EFT institution, branch, and account numbers for Canadian transfers."""
    account_id: str = Field(..., description="Plaid account ID")
    account: str = Field(..., description="Account number")
    institution: str = Field(..., description="Institution number")
    branch: str = Field(..., description="Branch/transit number")


class InternationalNumber(BaseModel):
    """International Bank Account Number (IBAN) and BIC/SWIFT for EU transfers."""
    account_id: str = Field(..., description="Plaid account ID")
    iban: str = Field(..., description="IBAN")
    bic: str = Field(..., description="BIC/SWIFT code")


class BacsNumber(BaseModel):
    """Sort code and account number for UK transfers."""
    account_id: str = Field(..., description="Plaid account ID")
    account: str = Field(..., description="Account number")
    sort_code: str = Field(..., description="Sort code")


class AccountBalance(BaseModel):
    """Cached or real-time balance information for an account."""
    available: Optional[float] = Field(default=None, description="Funds available to withdraw")
    current: Optional[float] = Field(default=None, description="Total funds in or owed by account")
    limit: Optional[float] = Field(default=None, description="Credit or overdraft limit")
    iso_currency_code: Optional[str] = Field(default=None, description="ISO 4217 currency code (e.g. USD)")
    unofficial_currency_code: Optional[str] = Field(default=None, description="Non-ISO currency code (e.g. BTC)")
    last_updated_datetime: Optional[str] = Field(default=None, description="When balance was last updated")


class Account(BaseModel):
    """A financial account belonging to an Item."""
    account_id: str = Field(..., description="Unique identifier for the account")
    name: str = Field(..., description="Account name assigned by user or institution")
    official_name: Optional[str] = Field(default=None, description="Official name as given by institution")
    type: str = Field(..., description="Account type: depository, credit, loan, investment, other")
    subtype: str = Field(..., description="Account subtype (checking, savings, credit card, etc.)")
    mask: Optional[str] = Field(default=None, description="Last 2-4 characters of account number")
    persistent_account_id: Optional[str] = Field(default=None, description="Cross-Item persistent ID")
    verification_status: Optional[str] = Field(default=None, description="Auth verification status")
    balances: AccountBalance = Field(default_factory=lambda: AccountBalance(), description="Cached balance info")


class PersonalFinanceCategory(BaseModel):
    """ML-enriched transaction category information."""
    primary: str = Field(..., description="High-level category (e.g. INCOME, FOOD_AND_DRINK)")
    detailed: str = Field(..., description="Granular category (e.g. INCOME_SALARY)")
    confidence_level: str = Field(default="VERY_HIGH", description="Confidence level: VERY_HIGH, HIGH, MEDIUM, LOW, UNKNOWN")


class TransactionLocation(BaseModel):
    """Location where a transaction occurred."""
    address: Optional[str] = Field(default=None, description="Street address")
    city: Optional[str] = Field(default=None, description="City")
    region: Optional[str] = Field(default=None, description="State or region")
    postal_code: Optional[str] = Field(default=None, description="Postal or ZIP code")
    country: Optional[str] = Field(default=None, description="Country")
    lat: Optional[float] = Field(default=None, description="Latitude")
    lon: Optional[float] = Field(default=None, description="Longitude")


class PaymentMeta(BaseModel):
    """Payment reference information."""
    reference_number: Optional[str] = Field(default=None, description="Payment reference number")
    ppd_id: Optional[str] = Field(default=None, description="PPD identifier")
    payee: Optional[str] = Field(default=None, description="Payee name")
    payer: Optional[str] = Field(default=None, description="Payer name")
    payment_processor: Optional[str] = Field(default=None, description="Payment processor")
    by_order_of: Optional[str] = Field(default=None, description="By order of")
    reason: Optional[str] = Field(default=None, description="Reason for payment")


class Counterparty(BaseModel):
    """Extracted merchant or financial institution entity from a transaction."""
    name: str = Field(..., description="Entity name")
    entity_id: Optional[str] = Field(default=None, description="Entity identifier")
    type: Optional[str] = Field(default=None, description="Entity type")


class Transaction(BaseModel):
    """A single financial transaction (purchase, deposit, transfer)."""
    transaction_id: str = Field(..., description="Unique identifier for the transaction")
    account_id: str = Field(..., description="The account this transaction belongs to")
    amount: float = Field(..., description="Settled value; positive=debit (money out), negative=credit (money in)")
    iso_currency_code: Optional[str] = Field(default=None, description="ISO 4217 currency code")
    unofficial_currency_code: Optional[str] = Field(default=None, description="Non-ISO currency code")
    date: str = Field(..., description="Posted date in YYYY-MM-DD format")
    authorized_date: Optional[str] = Field(default=None, description="Authorization date (YYYY-MM-DD)")
    name: str = Field(..., description="Merchant name or transaction description")
    merchant_name: Optional[str] = Field(default=None, description="Enriched merchant name")
    original_description: Optional[str] = Field(default=None, description="Raw description from institution")
    pending: bool = Field(default=False, description="Whether transaction is pending/unsettled")
    pending_transaction_id: Optional[str] = Field(default=None, description="Links pending to posted transaction")
    payment_channel: str = Field(default="other", description="Payment channel: online, in store, other")
    personal_finance_category: Optional[PersonalFinanceCategory] = Field(default=None, description="ML-enriched category")
    location: TransactionLocation = Field(default_factory=TransactionLocation, description="Location data")
    payment_meta: Optional[PaymentMeta] = Field(default=None, description="Payment reference info")
    check_number: Optional[str] = Field(default=None, description="Check number for check transactions")
    logo_url: Optional[str] = Field(default=None, description="URL to merchant logo")
    website: Optional[str] = Field(default=None, description="Merchant website URL")
    personal_finance_category_icon_url: Optional[str] = Field(default=None, description="URL to category icon")
    counterparties: List[Counterparty] = Field(default_factory=list, description="Extracted entities")
    transaction_code: Optional[str] = Field(default=None, description="EU/INTL transaction code")


class PhoneNumber(BaseModel):
    """Phone number associated with an identity."""
    data: str = Field(..., description="Phone number string")
    primary: bool = Field(default=False, description="Whether this is the primary number")
    type: str = Field(default="mobile", description="Type: home, work, mobile, office, other")


class Email(BaseModel):
    """Email address associated with an identity."""
    data: str = Field(..., description="Email address")
    primary: bool = Field(default=False, description="Whether this is the primary email")
    type: str = Field(default="primary", description="Type: primary, secondary, other")


class AddressData(BaseModel):
    """Physical address components."""
    city: str = Field(default="", description="City")
    region: str = Field(default="", description="State or region")
    street: str = Field(default="", description="Street address")
    postal_code: str = Field(default="", description="Postal code")
    country: str = Field(default="US", description="Country code")


class Address(BaseModel):
    """Physical address with primary flag."""
    data: AddressData = Field(default_factory=AddressData, description="Address data")
    primary: bool = Field(default=False, description="Whether this is the primary address")


class IdentityOwner(BaseModel):
    """Account holder identity information."""
    names: List[str] = Field(default_factory=list, description="Account holder names")
    phone_numbers: List[PhoneNumber] = Field(default_factory=list, description="Phone numbers")
    emails: List[Email] = Field(default_factory=list, description="Email addresses")
    addresses: List[Address] = Field(default_factory=list, description="Physical addresses")


class ItemStatus(BaseModel):
    """Status information for an Item."""
    transactions_last_successful_update: Optional[str] = Field(default=None, description="Last successful transaction update")
    transactions_last_failed_update: Optional[str] = Field(default=None, description="Last failed transaction update")


class Item(BaseModel):
    """A user's login connection to a financial institution."""
    item_id: str = Field(..., description="Unique identifier for the Item")
    access_token: str = Field(..., description="Permanent token for product requests")
    institution_id: Optional[str] = Field(default=None, description="Plaid institution ID")
    institution_name: Optional[str] = Field(default=None, description="Human-readable institution name")
    billed_products: List[str] = Field(default_factory=list, description="Products billed for this Item")
    available_products: List[str] = Field(default_factory=list, description="Products available but not yet accessed")
    products: List[str] = Field(default_factory=list, description="Products added to the Item")
    update_type: str = Field(default="background", description="background or user_present_required")
    webhook: Optional[str] = Field(default=None, description="Webhook URL")
    error: Optional[Dict[str, Any]] = Field(default=None, description="Current error state (null if healthy)")
    created_at: str = Field(..., description="ISO 8601 creation datetime")
    consent_expiration_time: Optional[str] = Field(default=None, description="Consent expiration (EU/UK only)")
    status: ItemStatus = Field(default_factory=ItemStatus, description="Sync and workflow status")
    username: str = Field(default="user_good", description="Sandbox username used at creation")
    institution_id_used: str = Field(default="ins_109508", description="Institution ID used at creation")
    transactions_days_requested: int = Field(default=90, ge=1, le=730, description="Days of history originally requested")


class RecurringStream(BaseModel):
    """A recurring transaction stream (subscription, regular income, etc.)."""
    stream_id: str = Field(..., description="Unique identifier for the stream")
    account_id: str = Field(..., description="Account the stream belongs to")
    category: List[str] = Field(default_factory=list, description="Category hierarchy")
    description: str = Field(..., description="Description of the recurring stream")
    merchant_name: Optional[str] = Field(default=None, description="Merchant name")
    first_date: str = Field(..., description="First detected date (YYYY-MM-DD)")
    last_date: str = Field(..., description="Last detected date (YYYY-MM-DD)")
    frequency: str = Field(default="MONTHLY", description="Frequency: WEEKLY, BIWEEKLY, MONTHLY, SEMI_MONTHLY, ANNUAL")
    average_amount: float = Field(..., description="Average transaction amount")
    average_iso_currency_code: str = Field(default="USD", description="Currency code")
    is_active: bool = Field(default=True, description="Whether the stream is currently active")
    last_amount: float = Field(..., description="Most recent transaction amount")


class PlaidScenario(BaseModel):
    """Top-level scenario model holding the complete Plaid state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current time as ISO-8601 string")
    next_item_counter: int = Field(default=1, ge=1, description="Counter for generating item IDs")
    next_account_counter: int = Field(default=1, ge=1, description="Counter for generating account IDs")
    next_transaction_counter: int = Field(default=1, ge=1, description="Counter for generating transaction IDs")
    request_counter: int = Field(default=0, ge=0, description="Counter for generating request IDs")

    items: Dict[str, Item] = Field(default_factory=dict, description="Current Items keyed by access_token")
    invalidated_tokens: List[str] = Field(default_factory=list, description="Invalidated (removed/rotated) tokens")

    # Account storage: item_id -> list of Account
    accounts_by_item: Dict[str, List[Account]] = Field(default_factory=dict,
                                                       description="Accounts per Item (by item_id)")
    # Transaction storage: item_id -> list of Transaction
    transactions_by_item: Dict[str, List[Transaction]] = Field(default_factory=dict,
                                                               description="Transactions per Item (by item_id)")
    sync_version_by_item: Dict[str, int] = Field(default_factory=dict,
                                                 description="Current sync version per Item")
    transaction_added_version: Dict[str, int] = Field(default_factory=dict,
                                                      description="transaction_id -> version when added")
    transaction_modified_version: Dict[str, int] = Field(default_factory=dict,
                                                         description="transaction_id -> version when last modified")
    removed_transactions: List[Dict[str, Any]] = Field(default_factory=list,
                                                       description="Removed transaction records [{transaction_id, item_id, version}]")

    pending_refresh: Dict[str, bool] = Field(default_factory=dict,
                                             description="access_token -> pending refresh flag")

    # Identity data keyed by (item_id, account_id) stored as dict "item_id:account_id" -> IdentityOwner
    identity_data: Dict[str, IdentityOwner] = Field(default_factory=dict,
                                                    description="Identity data per account")

    # Recurring streams data per Item
    recurring_streams_data: Dict[str, List[RecurringStream]] = Field(default_factory=dict,
                                                                     description="Recurring streams per Item (by item_id)")


DATABASE_SCHEMA = [
    ACHNumber, EFTNumber, InternationalNumber, BacsNumber,
    AccountBalance, Account, PersonalFinanceCategory,
    TransactionLocation, PaymentMeta, Counterparty, Transaction,
    PhoneNumber, Email, AddressData, Address, IdentityOwner,
    ItemStatus, Item, RecurringStream,
    PlaidScenario,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class Plaid:
    """Plaid Financial Data Aggregation Environment (sandbox)."""

    def __init__(self, config: dict):
        self.config = PlaidScenario(**config)

    # ── helpers ──────────────────────────────────────────────────────────

    def _next_item_id(self) -> str:
        c = self.config.next_item_counter
        self.config.next_item_counter += 1
        return f"item_id_{c}"

    def _next_access_token(self) -> str:
        c = self.config.next_item_counter - 1  # already incremented
        return f"access-sandbox-{c}"

    def _next_account_id(self) -> str:
        c = self.config.next_account_counter
        self.config.next_account_counter += 1
        return f"account_id_{c}"

    def _next_transaction_id(self) -> str:
        c = self.config.next_transaction_counter
        self.config.next_transaction_counter += 1
        return f"transaction_id_{c}"

    def _next_request_id(self) -> str:
        c = self.config.request_counter
        self.config.request_counter += 1
        return f"request_id_{c}"

    def _get_item_by_token(self, access_token: str) -> Optional[Item]:
        """Return the Item for a valid (non-invalidated) access_token, or None."""
        if access_token in self.config.invalidated_tokens:
            return None
        return self.config.items.get(access_token)

    def _assert_item_healthy(self, access_token: str, required_product: Optional[str] = None) -> Optional[Item]:
        """Validate token exists, item not removed, no error, product enabled. Returns the Item or None on error."""
        item = self._get_item_by_token(access_token)
        if item is None:
            return None
        if item.error is not None:
            return None
        if required_product and required_product not in item.products:
            return None
        return item

    def _health_error(self, access_token: str, required_product: Optional[str] = None) -> dict:
        """Return the appropriate error dict for an unhealthy Item."""
        if access_token in self.config.invalidated_tokens:
            return self._make_api_error("ITEM_NOT_FOUND", "ITEM_NOT_FOUND",
                                        "This Item has been removed")
        item = self.config.items.get(access_token)
        if item is None:
            return self._make_api_error("ITEM_NOT_FOUND", "ITEM_NOT_FOUND",
                                        "No Item found for the given access_token")
        if item.error is not None:
            err = item.error
            return self._make_api_error(err.get("error_type", "ITEM_ERROR"),
                                        err.get("error_code", "UNKNOWN"),
                                        err.get("error_message", "Item has an error"))
        if required_product and required_product not in item.products:
            return self._make_api_error("PRODUCT_NOT_READY", "PRODUCT_NOT_READY",
                                        f"The '{required_product}' product is not enabled on this Item")
        return self._make_api_error("ITEM_NOT_FOUND", "ITEM_NOT_FOUND",
                                    "Unknown error")

    def _make_api_error(self, error_type: str, error_code: str, message: str) -> Dict[str, Any]:
        return {
            "error_type": error_type,
            "error_code": error_code,
            "error_message": message,
            "request_id": self._next_request_id(),
        }

    def _generate_transactions(self, item: Item) -> None:
        """Generate and store default transactions for a newly created Item."""
        templates = DEFAULT_TRANSACTION_TEMPLATES
        accounts = self._accounts_for_item(item)

        # Map account names to IDs
        name_to_account_id: Dict[str, str] = {}
        for acct in accounts:
            name_to_account_id[acct.name] = acct.account_id

        # Default: checking account gets all transactions, credit card gets a subset
        checking_account_id = None
        credit_account_id = None
        for acct in accounts:
            if acct.subtype == "checking" and acct.type == "depository":
                checking_account_id = acct.account_id
            elif acct.subtype == "credit card" and acct.type == "credit":
                credit_account_id = acct.account_id

        if not checking_account_id:
            # Fallback to first account
            checking_account_id = accounts[0].account_id if accounts else "unknown"

        transactions: List[Transaction] = []
        days_requested = item.transactions_days_requested

        # Parse current_time to get a base date
        base_date = self.config.current_time[:10]  # YYYY-MM-DD

        try:
            base_dt = datetime.date.fromisoformat(base_date)
        except (ValueError, TypeError):
            base_dt = datetime.date(2024, 1, 1)

        # Create transactions from templates
        for i, tpl in enumerate(templates):
            days_ago = tpl.get("days_ago", i + 1)
            if days_ago > days_requested:
                continue
            tx_date = base_dt - datetime.timedelta(days=days_ago)
            tx_date_str = tx_date.isoformat()

            # Determine which account
            amt = tpl["amount"]
            if amt > 0 and credit_account_id and days_ago % 3 == 0:
                # Some purchases go on credit card
                acct_id = credit_account_id
            else:
                acct_id = checking_account_id

            tx_id = self._next_transaction_id()

            category = PersonalFinanceCategory(
                primary=tpl["category_primary"],
                detailed=tpl["category_detailed"],
                confidence_level="VERY_HIGH",
            )

            # Build counterparties
            counterparties_list = []
            merchant = tpl.get("merchant_name")
            if merchant:
                counterparties_list.append(
                    Counterparty(name=merchant, type="merchant")
                )

            tx = Transaction(
                transaction_id=tx_id,
                account_id=acct_id,
                amount=amt,
                iso_currency_code="USD",
                date=tx_date_str,
                authorized_date=tx_date_str,
                name=tpl["name"],
                merchant_name=merchant,
                payment_channel=tpl["payment_channel"],
                personal_finance_category=category,
                counterparties=counterparties_list,
            )
            transactions.append(tx)

        # Store
        item_id = item.item_id
        self.config.transactions_by_item[item_id] = transactions

        # Set sync version
        version = len(transactions)
        self.config.sync_version_by_item[item_id] = version
        for tx in transactions:
            self.config.transaction_added_version[tx.transaction_id] = tx.transaction_id  # use order

        # Actually, let me assign versions properly (1-indexed)
        self.config.sync_version_by_item[item_id] = version
        for idx, tx in enumerate(transactions):
            self.config.transaction_added_version[tx.transaction_id] = idx + 1

        # Generate recurring streams
        self._generate_recurring_streams(item)

    def _generate_recurring_streams(self, item: Item) -> None:
        """Generate default recurring transaction streams."""
        accounts = self._accounts_for_item(item)
        checking_id = None
        for acct in accounts:
            if acct.subtype == "checking" and acct.type == "depository":
                checking_id = acct.account_id
                break
        if not checking_id and accounts:
            checking_id = accounts[0].account_id
        if not checking_id:
            return

        item_id = item.item_id
        streams: List[RecurringStream] = [
            RecurringStream(
                stream_id=f"stream_{item_id}_1",
                account_id=checking_id,
                category=["INCOME", "INCOME_SALARY"],
                description="Payroll deposit from Employer Inc",
                merchant_name="Employer Inc",
                first_date="2023-10-01",
                last_date="2023-12-25",
                frequency="BIWEEKLY",
                average_amount=-2500.00,
                average_iso_currency_code="USD",
                is_active=True,
                last_amount=-2500.00,
            ),
            RecurringStream(
                stream_id=f"stream_{item_id}_2",
                account_id=checking_id,
                category=["ENTERTAINMENT", "ENTERTAINMENT_TV_STREAMING"],
                description="Netflix subscription",
                merchant_name="Netflix",
                first_date="2023-01-15",
                last_date="2023-12-24",
                frequency="MONTHLY",
                average_amount=15.99,
                average_iso_currency_code="USD",
                is_active=True,
                last_amount=15.99,
            ),
            RecurringStream(
                stream_id=f"stream_{item_id}_3",
                account_id=checking_id,
                category=["UTILITIES", "UTILITIES_ELECTRIC"],
                description="PG&E electric bill",
                merchant_name="PG&E",
                first_date="2023-01-05",
                last_date="2023-12-05",
                frequency="MONTHLY",
                average_amount=65.00,
                average_iso_currency_code="USD",
                is_active=True,
                last_amount=65.00,
            ),
            RecurringStream(
                stream_id=f"stream_{item_id}_4",
                account_id=checking_id,
                category=["HOME", "HOME_RENT"],
                description="Monthly rent payment",
                merchant_name="Landlord Properties",
                first_date="2023-01-01",
                last_date="2023-12-01",
                frequency="MONTHLY",
                average_amount=2200.00,
                average_iso_currency_code="USD",
                is_active=True,
                last_amount=2200.00,
            ),
        ]
        self.config.recurring_streams_data[item_id] = streams

    def _accounts_for_item(self, item: Item) -> List[Account]:
        """Get all accounts for an Item."""
        return self.config.accounts_by_item.get(item.item_id, [])

    def _set_accounts_for_item(self, item: Item, accounts: List[Account]) -> None:
        """Store accounts for an Item."""
        self.config.accounts_by_item[item.item_id] = accounts

    def _create_default_accounts(self, item: Item) -> List[Account]:
        """Create default accounts for a newly created Item based on institution and username."""
        inst_id = item.institution_id_used
        username = item.username

        # Try to get account definitions
        acct_defs = DEFAULT_ACCOUNT_DEFS.get(inst_id, {}).get(username, [])
        if not acct_defs:
            # Fallback: create a generic checking account
            acct_defs = [
                {
                    "name": "Default Checking",
                    "official_name": "Default Checking",
                    "type": "depository",
                    "subtype": "checking",
                    "mask": "0000",
                    "available": 500.0,
                    "current": 525.0,
                    "limit": None,
                    "iso_currency_code": "USD",
                },
            ]

        accounts: List[Account] = []
        for defn in acct_defs:
            acct_id = self._next_account_id()
            bal = AccountBalance(
                available=defn.get("available"),
                current=defn.get("current"),
                limit=defn.get("limit"),
                iso_currency_code=defn.get("iso_currency_code", "USD"),
            )
            acct = Account(
                account_id=acct_id,
                name=defn["name"],
                official_name=defn.get("official_name"),
                type=defn["type"],
                subtype=defn["subtype"],
                mask=defn.get("mask"),
                balances=bal,
            )
            accounts.append(acct)

        self._set_accounts_for_item(item, accounts)

        # Set up identity data
        identity_info = DEFAULT_IDENTITY.get(inst_id, {}).get(username, {})
        if identity_info:
            for acct in accounts:
                key = f"{item.item_id}:{acct.account_id}"
                owner = IdentityOwner(
                    names=identity_info.get("names", ["Unknown"]),
                    phone_numbers=[
                        PhoneNumber(**pn) for pn in identity_info.get("phone_numbers", [])
                    ],
                    emails=[
                        Email(**em) for em in identity_info.get("emails", [])
                    ],
                    addresses=[
                        Address(**addr) for addr in identity_info.get("addresses", [])
                    ],
                )
                self.config.identity_data[key] = owner

        return accounts

    def _get_auth_numbers(self, item: Item, account_ids: Optional[List[str]] = None) -> Dict[str, Any]:
        """Get auth numbers for an Item's accounts."""
        accounts = self._accounts_for_item(item)
        filtered = [a for a in accounts if account_ids is None or a.account_id in account_ids]

        ach_list: List[ACHNumber] = []
        eft_list: List[EFTNumber] = []
        international_list: List[InternationalNumber] = []
        bacs_list: List[BacsNumber] = []

        inst_id = item.institution_id_used
        username = item.username
        ach_map = DEFAULT_ACH_NUMBERS.get(inst_id, {}).get(username, {})

        for acct in filtered:
            if acct.type == "depository":
                # ACH numbers
                ach_data = ach_map.get(acct.name)
                if ach_data:
                    ach_list.append(ACHNumber(
                        account_id=acct.account_id,
                        account=ach_data["account"],
                        routing=ach_data["routing"],
                        wire_routing=ach_data.get("wire_routing"),
                    ))
                else:
                    # Generate deterministic ACH numbers
                    ach_list.append(ACHNumber(
                        account_id=acct.account_id,
                        account=f"99{acct.mask or '0000'}",
                        routing="011401533",
                        wire_routing="011401533",
                    ))

                # EFT numbers (Canada) - generate placeholder
                eft_list.append(EFTNumber(
                    account_id=acct.account_id,
                    account=f"EFT{acct.mask or '0000'}",
                    institution="004",
                    branch="12345",
                ))

                # International numbers (EU)
                international_list.append(InternationalNumber(
                    account_id=acct.account_id,
                    iban=f"GB00{acct.mask or '0000'}12345678901234",
                    bic="BOFAGB2B",
                ))

                # BACS numbers (UK)
                bacs_list.append(BacsNumber(
                    account_id=acct.account_id,
                    account=f"99{acct.mask or '0000'}",
                    sort_code="12-34-56",
                ))

        return {
            "ach": [n.model_dump() for n in ach_list],
            "eft": [n.model_dump() for n in eft_list],
            "international": [n.model_dump() for n in international_list],
            "bacs": [n.model_dump() for n in bacs_list],
        }

    # ── Tools ────────────────────────────────────────────────────────────

    @tool
    def item_create(
        self,
        institution_id: str = "ins_109508",
        initial_products: Optional[List[str]] = None,
        username: str = "user_good",
        password: str = "pass_good",
        transactions_days_requested: int = 90,
    ) -> dict:
        """Create a new Sandbox Item by generating and exchanging a public_token.

        Combines the two-step sandbox flow (public_token create + exchange)
        into one atomic call.

        Args:
            institution_id: Sandbox institution ID (e.g. 'ins_109508').
            initial_products: Products to enable (default ['transactions','auth','identity']).
            username: Sandbox test username.
            password: Sandbox test password.
            transactions_days_requested: Days of transaction history (1-730).

        Returns:
            Dictionary with access_token, item_id, institution_id, institution_name.

        Raises:
            ValueError with INVALID_INPUT if institution_id is unknown.
            ValueError with INSTITUTION_ERROR if institution is not available.
        """
        if initial_products is None:
            initial_products = ["transactions", "auth", "identity"]

        # Validate institution
        inst_info = SANDBOX_INSTITUTIONS.get(institution_id)
        if inst_info is None:
            return self._make_api_error("INVALID_INPUT", "INVALID_INSTITUTION_ID",
                                        f"Unknown institution_id: {institution_id}")

        # Check if institution is available (ins_132361 is always down)
        if institution_id == "ins_132361":
            return self._make_api_error("INSTITUTION_ERROR", "INSTITUTION_DOWN",
                                        "This institution is currently unavailable")

        # Create Item
        item_id = self._next_item_id()
        access_token = self._next_access_token()
        inst_name = inst_info["name"]

        item = Item(
            item_id=item_id,
            access_token=access_token,
            institution_id=institution_id,
            institution_name=inst_name,
            billed_products=list(initial_products),
            available_products=list(initial_products),
            products=list(initial_products),
            created_at=self.config.current_time,
            username=username,
            institution_id_used=institution_id,
            transactions_days_requested=min(max(transactions_days_requested, 1), 730),
        )

        self.config.items[access_token] = item

        # Create default accounts
        self._create_default_accounts(item)

        # Generate transactions if 'transactions' in products
        if "transactions" in initial_products:
            self._generate_transactions(item)

        return {
            "access_token": access_token,
            "item_id": item_id,
            "institution_id": institution_id,
            "institution_name": inst_name,
            "request_id": self._next_request_id(),
        }

    @tool
    def item_get(self, access_token: str) -> dict:
        """Retrieve details about an Item.

        Args:
            access_token: The access token of the Item to retrieve.

        Returns:
            Dictionary with the full Item object including item_id, institution_id,
            institution_name, available_products, billed_products, products,
            error, update_type, consent_expiration_time, created_at, and status.

        Raises:
            ValueError with ITEM_NOT_FOUND if access_token is invalid or Item removed.
        """
        item = self._get_item_by_token(access_token)
        if item is None:
            return self._make_api_error("ITEM_NOT_FOUND", "ITEM_NOT_FOUND",
                                        "No Item found for the given access_token")

        item_dict = {
            "item_id": item.item_id,
            "access_token": item.access_token,
            "institution_id": item.institution_id,
            "institution_name": item.institution_name,
            "available_products": item.available_products,
            "billed_products": item.billed_products,
            "products": item.products,
            "error": item.error,
            "update_type": item.update_type,
            "webhook": item.webhook,
            "consent_expiration_time": item.consent_expiration_time,
            "created_at": item.created_at,
            "status": {
                "transactions": {
                    "last_successful_update": item.status.transactions_last_successful_update,
                    "last_failed_update": item.status.transactions_last_failed_update,
                },
            },
        }
        return {
            "item": item_dict,
            "request_id": self._next_request_id(),
        }

    @tool
    def item_remove(
        self,
        access_token: str,
        reason: Optional[str] = None,
        reason_note: Optional[str] = None,
    ) -> dict:
        """Remove an Item, invalidating its access_token permanently.

        Args:
            access_token: Access token to invalidate.
            reason: Optional removal reason from enum.
            reason_note: Optional additional context (max 512 chars).

        Returns:
            Dictionary with request_id.

        Raises:
            ValueError with ITEM_NOT_FOUND if access_token is invalid.
        """
        if access_token in self.config.invalidated_tokens:
            return self._make_api_error("ITEM_NOT_FOUND", "ITEM_NOT_FOUND",
                                        "Item has already been removed")

        item = self.config.items.get(access_token)
        if item is None:
            return self._make_api_error("ITEM_NOT_FOUND", "ITEM_NOT_FOUND",
                                        "No Item found for the given access_token")

        # Validate reason
        valid_reasons = [
            "FRAUD_FIRST_PARTY", "FRAUD_FALSE_IDENTITY", "FRAUD_ABUSE",
            "FRAUD_OTHER", "CONNECTION_IS_NON_FUNCTIONAL", "OTHER",
        ]
        if reason is not None and reason not in valid_reasons:
            return self._make_api_error("INVALID_INPUT", "INVALID_REASON",
                                        f"Invalid reason: {reason}")

        if reason_note is not None and len(reason_note) > 512:
            return self._make_api_error("INVALID_INPUT", "REASON_NOTE_TOO_LONG",
                                        "Reason note exceeds 512 characters")

        # Invalidate the token
        self.config.invalidated_tokens.append(access_token)

        return {
            "request_id": self._next_request_id(),
        }

    @tool
    def item_rotate_access_token(self, access_token: str) -> dict:
        """Rotate the access token for an Item, returning a new one.

        The old token is invalidated; all subsequent calls must use the new token.

        Args:
            access_token: Current access token to rotate.

        Returns:
            Dictionary with new_access_token and request_id.

        Raises:
            ValueError with ITEM_NOT_FOUND if access_token is invalid.
        """
        item = self._get_item_by_token(access_token)
        if item is None:
            return self._make_api_error("ITEM_NOT_FOUND", "ITEM_NOT_FOUND",
                                        "No Item found for the given access_token")

        # Generate new token
        new_token = f"access-sandbox-rotated-{self.config.next_item_counter}"
        self.config.next_item_counter += 1

        # Invalidate old token
        self.config.invalidated_tokens.append(access_token)

        # Update item with new token
        item.access_token = new_token
        self.config.items[new_token] = item
        del self.config.items[access_token]

        return {
            "new_access_token": new_token,
            "request_id": self._next_request_id(),
        }

    @tool
    def item_list(
        self,
        limit: int = 25,
        starting_after: Optional[str] = None,
    ) -> dict:
        """List all Items created in the current session with pagination.

        Args:
            limit: Maximum number of Items to return (1-100).
            starting_after: Cursor for pagination (item_id to start after).

        Returns:
            Dictionary with items list, total_count, and request_id.
        """
        limit = max(1, min(limit, 100))

        # Get all non-invalidated items
        all_items: List[Item] = []
        for token, item in self.config.items.items():
            if token not in self.config.invalidated_tokens:
                all_items.append(item)

        # Sort by item_id for deterministic ordering
        all_items.sort(key=lambda x: x.item_id)

        # Apply starting_after cursor
        start_idx = 0
        if starting_after is not None:
            for i, item in enumerate(all_items):
                if item.item_id == starting_after:
                    start_idx = i + 1
                    break

        # Paginate
        page = all_items[start_idx:start_idx + limit]

        item_dicts = []
        for item in page:
            item_dicts.append({
                "item_id": item.item_id,
                "access_token": item.access_token,
                "institution_id": item.institution_id,
                "institution_name": item.institution_name,
                "available_products": item.available_products,
                "billed_products": item.billed_products,
                "products": item.products,
                "error": item.error,
                "update_type": item.update_type,
                "webhook": item.webhook,
                "consent_expiration_time": item.consent_expiration_time,
                "created_at": item.created_at,
            })

        return {
            "items": item_dicts,
            "total_count": len(all_items),
            "request_id": self._next_request_id(),
        }

    @tool
    def accounts_get(
        self,
        access_token: str,
        account_ids: Optional[List[str]] = None,
    ) -> dict:
        """Retrieve accounts for an Item with cached balance information.

        Args:
            access_token: Item access token.
            account_ids: Optional list of account_ids to filter.

        Returns:
            Dictionary with accounts list, item object, and request_id.
        """
        item = self._assert_item_healthy(access_token)
        if item is None:
            return self._health_error(access_token)

        accounts = self._accounts_for_item(item)
        filtered = [a for a in accounts if account_ids is None or a.account_id in account_ids]

        item_dict = {
            "item_id": item.item_id,
            "access_token": item.access_token,
            "institution_id": item.institution_id,
            "institution_name": item.institution_name,
            "available_products": item.available_products,
            "billed_products": item.billed_products,
            "products": item.products,
            "error": item.error,
            "update_type": item.update_type,
        }

        return {
            "accounts": [a.model_dump() for a in filtered],
            "item": item_dict,
            "request_id": self._next_request_id(),
        }

    @tool
    def auth_get(
        self,
        access_token: str,
        account_ids: Optional[List[str]] = None,
    ) -> dict:
        """Retrieve bank account routing and account numbers for transfers.

        Args:
            access_token: Item access token.
            account_ids: Optional list of account_ids to filter.

        Returns:
            Dictionary with accounts, numbers (ach/eft/international/bacs), item, request_id.
        """
        item = self._assert_item_healthy(access_token, required_product="auth")
        if item is None:
            return self._health_error(access_token, required_product="auth")

        accounts = self._accounts_for_item(item)
        filtered = [a for a in accounts if account_ids is None or a.account_id in account_ids]

        numbers = self._get_auth_numbers(item, account_ids)

        item_dict = {
            "item_id": item.item_id,
            "access_token": item.access_token,
            "institution_id": item.institution_id,
            "institution_name": item.institution_name,
            "available_products": item.available_products,
            "billed_products": item.billed_products,
            "products": item.products,
        }

        return {
            "accounts": [a.model_dump() for a in filtered],
            "numbers": numbers,
            "item": item_dict,
            "request_id": self._next_request_id(),
        }

    @tool
    def transactions_sync(
        self,
        access_token: str,
        cursor: Optional[str] = None,
        count: int = 100,
        include_original_description: bool = False,
    ) -> dict:
        """Retrieve incremental transaction updates since the last sync.

        Args:
            access_token: Item access token.
            cursor: Last next_cursor from previous sync, or null for initial sync.
            count: Number of updates per page (1-500).
            include_original_description: Include raw description from institution.

        Returns:
            Dictionary with added, modified, removed transaction lists,
            accounts, next_cursor, has_more, request_id.
        """
        item = self._assert_item_healthy(access_token, required_product="transactions")
        if item is None:
            return self._health_error(access_token, required_product="transactions")
        item_id = item.item_id

        count = max(1, min(count, 500))

        # If refresh is pending, add some new transactions
        if self.config.pending_refresh.get(access_token, False):
            self.config.pending_refresh[access_token] = False
            self._add_refresh_transactions(item)

        # Get current version
        current_version = self.config.sync_version_by_item.get(item_id, 0)

        # Parse cursor: cursor is the highest add_version already consumed
        # (null means no transactions consumed yet)
        last_version = 0
        if cursor is not None:
            try:
                last_version = int(cursor)
            except (ValueError, TypeError):
                last_version = 0

        # Control: when paginating within a sync batch, we need to know when
        # the cursor was set by a non-paginated completion vs. a paginated page.
        # If the cursor equals current_version AND there are pending transactions
        # at current_version, those were already returned in full — nothing new.
        # But for pagination across pages we use the cursor as "highest version seen".

        # Get all transactions for this Item
        all_txns = self.config.transactions_by_item.get(item_id, [])

        # Collect all changes with version > last_version
        all_added: List[Transaction] = []
        for tx in all_txns:
            tx_version = self.config.transaction_added_version.get(tx.transaction_id, 0)
            if tx_version > last_version:
                all_added.append(tx)

        all_modified: List[Transaction] = []
        for tx in all_txns:
            mod_version = self.config.transaction_modified_version.get(tx.transaction_id, 0)
            add_version = self.config.transaction_added_version.get(tx.transaction_id, 0)
            if mod_version > last_version and add_version <= last_version:
                all_modified.append(tx)

        all_removed: List[Dict[str, str]] = []
        for rec in self.config.removed_transactions:
            if rec.get("item_id") == item_id and rec.get("version", 0) > last_version:
                all_removed.append({"transaction_id": rec["transaction_id"]})

        # Interleave: added first, then modified, then removed
        all_changes: List[tuple] = []  # (type, obj_or_version)
        for tx in all_added:
            all_changes.append(('added', tx))
        for tx in all_modified:
            all_changes.append(('modified', tx))
        for rec in all_removed:
            all_changes.append(('removed', rec))

        # Paginate: take up to `count` items
        page = all_changes[:count]
        has_more = len(all_changes) > count

        # Build the next cursor:
        # - If there are more pages, use the max add_version of returned items
        # - If all done, use the current sync version
        if has_more:
            # Find the highest add_version among returned added items
            max_ret = last_version
            for typ, obj in page:
                if typ == 'added':
                    v = self.config.transaction_added_version.get(obj.transaction_id, 0)
                    if v > max_ret:
                        max_ret = v
                elif typ == 'modified':
                    v = self.config.transaction_modified_version.get(obj.transaction_id, 0)
                    if v > max_ret:
                        max_ret = v
                elif typ == 'removed':
                    v = obj.get('version', 0)
                    if v > max_ret:
                        max_ret = v
            # If no version info found, fall back to current_version
            if max_ret == last_version:
                next_cursor = str(current_version)
            else:
                next_cursor = str(max_ret)
        else:
            next_cursor = str(current_version)

        added_out: List[Transaction] = []
        modified_out: List[Transaction] = []
        removed_out: List[Dict[str, str]] = []
        for typ, obj in page:
            if typ == 'added':
                added_out.append(obj)
            elif typ == 'modified':
                modified_out.append(obj)
            elif typ == 'removed':
                removed_out.append(obj)

        # Build response
        added_dicts = []
        for tx in added_out:
            txd = tx.model_dump()
            if not include_original_description:
                txd.pop("original_description", None)
            added_dicts.append(txd)

        modified_dicts = [tx.model_dump() for tx in modified_out]

        # Get accounts for response
        accounts = self._accounts_for_item(item)

        return {
            "added": added_dicts,
            "modified": modified_dicts,
            "removed": removed_out,
            "accounts": [a.model_dump() for a in accounts],
            "next_cursor": next_cursor,
            "has_more": has_more,
            "request_id": self._next_request_id(),
        }

    def _add_refresh_transactions(self, item: Item) -> None:
        """Add a few new transactions when a refresh is triggered."""
        item_id = item.item_id
        accounts = self._accounts_for_item(item)
        checking_id = None
        for a in accounts:
            if a.subtype == "checking" and a.type == "depository":
                checking_id = a.account_id
                break
        if not checking_id and accounts:
            checking_id = accounts[0].account_id
        if not checking_id:
            return

        base_date = self.config.current_time[:10]
        try:
            base_dt = datetime.date.fromisoformat(base_date)
        except (ValueError, TypeError):
            base_dt = datetime.date(2024, 1, 1)

        new_txns = [
            {
                "name": "Fresh Market",
                "amount": 23.45,
                "merchant_name": "Fresh Market",
                "payment_channel": "in store",
                "category_primary": "FOOD_AND_DRINK",
                "category_detailed": "FOOD_AND_DRINK_GROCERIES",
                "days_ago": 0,
            },
            {
                "name": "Gas Station",
                "amount": 38.12,
                "merchant_name": "Shell",
                "payment_channel": "in store",
                "category_primary": "TRANSPORTATION",
                "category_detailed": "TRANSPORTATION_GAS",
                "days_ago": 0,
            },
        ]

        current_ver = self.config.sync_version_by_item.get(item_id, 0)
        all_txns = self.config.transactions_by_item.get(item_id, [])
        for tpl in new_txns:
            current_ver += 1
            tx_id = self._next_transaction_id()
            tx_date_str = base_dt.isoformat()
            category = PersonalFinanceCategory(
                primary=tpl["category_primary"],
                detailed=tpl["category_detailed"],
                confidence_level="VERY_HIGH",
            )
            counterparties_list = []
            if tpl.get("merchant_name"):
                counterparties_list.append(
                    Counterparty(name=tpl["merchant_name"], type="merchant")
                )
            tx = Transaction(
                transaction_id=tx_id,
                account_id=checking_id,
                amount=tpl["amount"],
                iso_currency_code="USD",
                date=tx_date_str,
                authorized_date=tx_date_str,
                name=tpl["name"],
                merchant_name=tpl.get("merchant_name"),
                payment_channel=tpl["payment_channel"],
                personal_finance_category=category,
                counterparties=counterparties_list,
            )
            all_txns.append(tx)
            self.config.transaction_added_version[tx_id] = current_ver

        self.config.sync_version_by_item[item_id] = current_ver
        self.config.transactions_by_item[item_id] = all_txns

    @tool
    def transactions_refresh(self, access_token: str) -> dict:
        """Force an on-demand refresh of transaction data for an Item.

        Args:
            access_token: Item access token.

        Returns:
            Dictionary with request_id.
        """
        if self._assert_item_healthy(access_token, required_product="transactions") is None:
            return self._health_error(access_token, required_product="transactions")

        self.config.pending_refresh[access_token] = True

        return {
            "request_id": self._next_request_id(),
        }

    @tool
    def transactions_recurring_get(
        self,
        access_token: str,
        account_ids: List[str],
    ) -> dict:
        """Retrieve recurring transaction streams for specified accounts.

        Args:
            access_token: Item access token.
            account_ids: List of account_ids to analyze.

        Returns:
            Dictionary with inflow_streams and outflow_streams lists.
        """
        item = self._assert_item_healthy(access_token, required_product="transactions")
        if item is None:
            return self._health_error(access_token, required_product="transactions")
        item_id = item.item_id

        streams = self.config.recurring_streams_data.get(item_id, [])

        # Filter to requested accounts and split inflow/outflow
        filtered = [s for s in streams if s.account_id in account_ids]
        inflow = [s for s in filtered if s.average_amount < 0]
        outflow = [s for s in filtered if s.average_amount >= 0]

        return {
            "inflow_streams": [s.model_dump() for s in inflow],
            "outflow_streams": [s.model_dump() for s in outflow],
            "request_id": self._next_request_id(),
        }

    @tool
    def identity_get(
        self,
        access_token: str,
        account_ids: Optional[List[str]] = None,
    ) -> dict:
        """Retrieve account holder identity information.

        Args:
            access_token: Item access token.
            account_ids: Optional list of account_ids to filter.

        Returns:
            Dictionary with accounts (each including 'owners' list), item, request_id.
        """
        item = self._assert_item_healthy(access_token, required_product="identity")
        if item is None:
            return self._health_error(access_token, required_product="identity")

        accounts = self._accounts_for_item(item)
        filtered = [a for a in accounts if account_ids is None or a.account_id in account_ids]

        accounts_with_owners = []
        for acct in filtered:
            acct_dict = acct.model_dump()
            key = f"{item.item_id}:{acct.account_id}"
            owner = self.config.identity_data.get(key)
            if owner:
                acct_dict["owners"] = [owner.model_dump()]
            else:
                # Default empty owner
                acct_dict["owners"] = [IdentityOwner(names=["Unknown"]).model_dump()]
            accounts_with_owners.append(acct_dict)

        item_dict = {
            "item_id": item.item_id,
            "access_token": item.access_token,
            "institution_id": item.institution_id,
            "institution_name": item.institution_name,
            "available_products": item.available_products,
            "billed_products": item.billed_products,
            "products": item.products,
        }

        return {
            "accounts": accounts_with_owners,
            "item": item_dict,
            "request_id": self._next_request_id(),
        }

    @tool
    def sandbox_transactions_create(
        self,
        access_token: str,
        transactions: List[dict],
    ) -> dict:
        """Create custom transactions for testing in sandbox.

        All transactions are validated before any are committed. If any
        transaction is invalid, the entire batch is rejected atomically
        and no state is mutated.

        Args:
            access_token: Item access token.
            transactions: List of transaction dicts (each must have
                account_id, amount, date, name).

        Returns:
            Dictionary with created transactions list and request_id.
        """
        item = self._get_item_by_token(access_token)
        if item is None:
            return self._make_api_error("ITEM_NOT_FOUND", "ITEM_NOT_FOUND",
                                        "No Item found for the given access_token")

        if item.error is not None:
            err = item.error
            return self._make_api_error("ITEM_ERROR", err.get("error_code", "UNKNOWN"),
                                        err.get("error_message", "Item has an error"))

        item_id = item.item_id

        # Get accounts for validation
        accounts = self._accounts_for_item(item)
        valid_account_ids = {a.account_id for a in accounts}

        # ----------------------------------------------------------------
        # Phase 1: Validate ALL transactions up front, build pending list.
        # No state mutations happen in this phase.
        # ----------------------------------------------------------------
        pending: List[tuple] = []  # (Transaction, version)
        next_tx_counter = self.config.next_transaction_counter
        next_ver = self.config.sync_version_by_item.get(item_id, 0)

        for txn_data in transactions:
            # Validate required fields
            if not all(k in txn_data for k in ("account_id", "amount", "date", "name")):
                return self._make_api_error("INVALID_INPUT", "MISSING_REQUIRED_FIELDS",
                                            "Each transaction must have account_id, amount, date, and name")

            acct_id = txn_data["account_id"]
            if acct_id not in valid_account_ids:
                return self._make_api_error("INVALID_INPUT", "INVALID_ACCOUNT_ID",
                                            f"Account {acct_id} does not belong to this Item")

            # Pre-compute tx_id without mutating real counter yet
            tx_id = f"transaction_id_{next_tx_counter}"
            next_tx_counter += 1

            next_ver += 1
            version = next_ver

            category = None
            if "personal_finance_category" in txn_data:
                cat_data = txn_data["personal_finance_category"]
                if isinstance(cat_data, dict):
                    category = PersonalFinanceCategory(**cat_data)
            elif "category_primary" in txn_data:
                category = PersonalFinanceCategory(
                    primary=txn_data["category_primary"],
                    detailed=txn_data.get("category_detailed", txn_data["category_primary"]),
                    confidence_level=txn_data.get("confidence_level", "VERY_HIGH"),
                )

            # Build counterparties
            counterparties_list: List[Counterparty] = []
            if "counterparties" in txn_data:
                for cp_data in txn_data["counterparties"]:
                    if isinstance(cp_data, dict):
                        counterparties_list.append(Counterparty(**cp_data))
            elif txn_data.get("merchant_name"):
                counterparties_list.append(
                    Counterparty(name=txn_data["merchant_name"], type="merchant")
                )

            tx = Transaction(
                transaction_id=tx_id,
                account_id=acct_id,
                amount=txn_data["amount"],
                iso_currency_code=txn_data.get("iso_currency_code", "USD"),
                date=txn_data["date"],
                authorized_date=txn_data.get("authorized_date", txn_data["date"]),
                name=txn_data["name"],
                merchant_name=txn_data.get("merchant_name"),
                payment_channel=txn_data.get("payment_channel", "other"),
                pending=txn_data.get("pending", False),
                personal_finance_category=category,
                counterparties=counterparties_list,
            )
            pending.append((tx, version))

        # ----------------------------------------------------------------
        # Phase 2: All transactions validated — commit atomically.
        # ----------------------------------------------------------------
        # Update the real counters
        self.config.next_transaction_counter = next_tx_counter
        self.config.sync_version_by_item[item_id] = next_ver

        all_txns = self.config.transactions_by_item.get(item_id, [])
        created: List[Transaction] = []
        for tx, ver in pending:
            all_txns.append(tx)
            self.config.transaction_added_version[tx.transaction_id] = ver
            created.append(tx)

        self.config.transactions_by_item[item_id] = all_txns

        return {
            "transactions": [tx.model_dump() for tx in created],
            "request_id": self._next_request_id(),
        }

    @tool
    def sandbox_item_reset_login(self, access_token: str) -> dict:
        """Force an Item into ITEM_LOGIN_REQUIRED error state. Sandbox only.

        Args:
            access_token: Item access token.

        Returns:
            Dictionary with reset_login and request_id.

        Raises:
            ValueError with ITEM_NOT_FOUND.
        """
        item = self._get_item_by_token(access_token)
        if item is None:
            return self._make_api_error("ITEM_NOT_FOUND", "ITEM_NOT_FOUND",
                                        "No Item found for the given access_token")

        item.error = {
            "error_type": "ITEM_LOGIN_REQUIRED",
            "error_code": "ITEM_LOGIN_REQUIRED",
            "error_message": (
                "This Item requires user interaction to be updated. "
                "The login credentials have changed or MFA is required."
            ),
        }

        return {
            "reset_login": True,
            "request_id": self._next_request_id(),
        }

    @tool
    def sandbox_item_reset(self, access_token: str) -> dict:
        """Reset an Item from ITEM_LOGIN_REQUIRED back to healthy state.

        Sandbox only. Clears the Item's error state, simulating a successful
        credential update through Link.

        Args:
            access_token: Item access token.

        Returns:
            Dictionary with reset flag and request_id.
        """
        item = self._get_item_by_token(access_token)
        if item is None:
            return self._make_api_error("ITEM_NOT_FOUND", "ITEM_NOT_FOUND",
                                        "No Item found for the given access_token")

        item.error = None

        return {
            "reset": True,
            "request_id": self._next_request_id(),
        }

    @tool
    def sandbox_item_set_verification_status(
        self,
        access_token: str,
        account_id: str,
        verification_status: str,
    ) -> dict:
        """Set micro-deposit verification status for an account. Sandbox only.

        Args:
            access_token: Item access token.
            account_id: Account to set status on.
            verification_status: One of 'automatically_verified', 'verification_expired',
                or 'verification_failed'.

        Returns:
            Dictionary with request_id.

        Raises:
            ValueError with ITEM_NOT_FOUND or INVALID_INPUT.
        """
        item = self._get_item_by_token(access_token)
        if item is None:
            return self._make_api_error("ITEM_NOT_FOUND", "ITEM_NOT_FOUND",
                                        "No Item found for the given access_token")

        valid_statuses = ["automatically_verified", "verification_expired", "verification_failed"]
        if verification_status not in valid_statuses:
            return self._make_api_error("INVALID_INPUT", "INVALID_VERIFICATION_STATUS",
                                        f"Verification status must be one of {valid_statuses}")

        accounts = self._accounts_for_item(item)
        found = False
        for acct in accounts:
            if acct.account_id == account_id:
                acct.verification_status = verification_status
                found = True
                break

        if not found:
            return self._make_api_error("INVALID_INPUT", "INVALID_ACCOUNT_ID",
                                        f"Account {account_id} does not belong to this Item")

        return {
            "request_id": self._next_request_id(),
        }


TOOL_CLASS = Plaid
