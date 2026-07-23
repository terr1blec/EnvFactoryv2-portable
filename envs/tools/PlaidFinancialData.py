"""
Plaid Financial Data Aggregation Environment

A faithful reproduction of the Plaid financial data aggregation API,
covering the Link flow for creating Items (bank login connections)
and retrieving accounts, balances, transactions, auth numbers, and identity data.
"""

import random
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field
from src.utils.decorator import tool


# =============================================================================
# DATABASE SCHEMA — Pydantic v2 models
# =============================================================================

class AccountBalance(BaseModel):
    """Cached or real-time balance information nested within an Account."""
    available: Optional[float] = Field(default=None, description="Funds available to withdraw; null if not calculated")
    current: Optional[float] = Field(default=None, description="Total funds in or owed by account")
    limit: Optional[float] = Field(default=None, description="Credit limit or overdraft limit")
    iso_currency_code: Optional[str] = Field(default="USD", description="ISO 4217 currency code")
    unofficial_currency_code: Optional[str] = Field(default=None, description="Non-ISO currency like BTC")
    last_updated_datetime: Optional[str] = Field(default=None, description="ISO 8601 datetime of last balance update")


class IdentityOwner(BaseModel):
    """Account holder identity information."""
    names: List[str] = Field(default=[], description="Full names of the account holder(s)")
    phone_numbers: List[Dict[str, Any]] = Field(default=[], description="Phone numbers with data, primary, type")
    emails: List[Dict[str, Any]] = Field(default=[], description="Email addresses with data, primary, type")
    addresses: List[Dict[str, Any]] = Field(default=[], description="Physical addresses with data dict and primary boolean")


class Account(BaseModel):
    """A financial account belonging to an Item."""
    account_id: str = Field(..., description="Plaid-assigned unique identifier")
    name: str = Field(..., description="Account name assigned by user or institution")
    official_name: Optional[str] = Field(default=None, description="Official name from financial institution")
    type: str = Field(..., description="High-level type: depository, credit, loan, investment, other")
    subtype: str = Field(..., description="Specific subtype like checking, savings, credit card")
    mask: Optional[str] = Field(default=None, description="Last 2-4 alphanumeric characters of account number")
    persistent_account_id: Optional[str] = Field(default=None, description="Cross-Item persistent ID (TAN institutions only)")
    verification_status: Optional[str] = Field(default=None, description="Auth verification status")
    balances: AccountBalance = Field(default=AccountBalance(), description="Account balance information")
    owners: List[IdentityOwner] = Field(default=[], description="Identity owners, present when returned by identity_get")


class Transaction(BaseModel):
    """A single financial transaction within an account."""
    transaction_id: str = Field(..., description="Plaid-assigned unique identifier")
    account_id: str = Field(..., description="ID of the Account this transaction belongs to")
    amount: float = Field(..., description="Settled value; positive=money out, negative=money in")
    iso_currency_code: Optional[str] = Field(default="USD", description="ISO 4217 currency code")
    unofficial_currency_code: Optional[str] = Field(default=None, description="Non-ISO currency code")
    date: str = Field(..., description="Posted date (YYYY-MM-DD)")
    authorized_date: Optional[str] = Field(default=None, description="Authorization date (YYYY-MM-DD)")
    name: str = Field(..., description="Merchant name or transaction description")
    merchant_name: Optional[str] = Field(default=None, description="Enriched merchant name")
    original_description: Optional[str] = Field(default=None, description="Raw description from institution")
    pending: bool = Field(default=False, description="Whether the transaction is still pending")
    pending_transaction_id: Optional[str] = Field(default=None, description="ID of pending version of this transaction")
    payment_channel: str = Field(default="other", description="One of: online, in store, other")
    personal_finance_category: Optional[Dict[str, Any]] = Field(default=None, description="ML-enriched category")
    location: Optional[Dict[str, Any]] = Field(default=None, description="Location information")
    payment_meta: Optional[Dict[str, Any]] = Field(default=None, description="Payment metadata")
    check_number: Optional[str] = Field(default=None, description="Check number for check transactions")
    logo_url: Optional[str] = Field(default=None, description="100x100 PNG merchant logo URL")
    website: Optional[str] = Field(default=None, description="Merchant website")
    personal_finance_category_icon_url: Optional[str] = Field(default=None, description="100x100 PNG category icon URL")
    counterparties: List[Dict[str, Any]] = Field(default=[], description="Extracted merchant/financial institution entities")
    transaction_type: str = Field(default="digital", description="Legacy: digital, place, special, unresolved")
    transaction_code: Optional[str] = Field(default=None, description="Transaction code for EU/international")


class Item(BaseModel):
    """A user's login connection to a financial institution."""
    item_id: str = Field(..., description="Plaid-assigned unique identifier")
    access_token: str = Field(..., description="Permanent token for product requests")
    institution_id: str = Field(..., description="Plaid institution identifier")
    institution_name: str = Field(..., description="Human-readable institution name")
    billed_products: List[str] = Field(default=[], description="Products billed for this Item")
    available_products: List[str] = Field(default=[], description="Products available but not yet accessed")
    products: List[str] = Field(default=[], description="Products added to the Item")
    update_type: str = Field(default="background", description="background or user_present_required")
    webhook: Optional[str] = Field(default=None, description="URL for event notifications")
    error: Optional[Dict[str, Any]] = Field(default=None, description="Current error state; null when healthy")
    created_at: str = Field(..., description="ISO 8601 datetime of creation")
    consent_expiration_time: Optional[str] = Field(default=None, description="ISO 8601 datetime of consent expiry")



class AuthNumbers(BaseModel):
    """Bank account identification numbers for electronic transfers."""
    ach: List[Dict[str, Any]] = Field(default=[], description="ACH routing + account numbers (US)")
    eft: List[Dict[str, Any]] = Field(default=[], description="EFT numbers (Canada)")
    international: List[Dict[str, Any]] = Field(default=[], description="IBAN + BIC/SWIFT (EU)")
    bacs: List[Dict[str, Any]] = Field(default=[], description="Sort code + account number (UK)")


class PlaidScenario(BaseModel):
    """Top-level scenario model holding the complete Plaid environment state."""
    current_time: str = Field(
        default="2024-01-01T00:00:00Z",
        description="Current time as an ISO-8601 string"
    )

    # Items indexed by access_token
    items: Dict[str, Item] = Field(
        default={},
        description="Items indexed by access_token"
    )
    # Removed item_ids
    removed_item_ids: List[str] = Field(
        default=[],
        description="Item IDs that have been removed"
    )
    # Accounts indexed by account_id
    accounts: Dict[str, Account] = Field(
        default={},
        description="Accounts indexed by account_id"
    )
    # Transactions indexed by transaction_id
    transactions: Dict[str, Transaction] = Field(
        default={},
        description="Transactions indexed by transaction_id"
    )
    # Item (access_token) -> list of account_ids
    item_accounts: Dict[str, List[str]] = Field(
        default={},
        description="Maps access_token to list of account_ids"
    )
    # Item (access_token) -> list of transaction_ids
    item_transactions: Dict[str, List[str]] = Field(
        default={},
        description="Maps access_token to list of transaction_ids"
    )

    # Counters for deterministic ID generation
    next_item_counter: int = Field(default=1, ge=1, description="Counter for item_id generation")
    next_account_counter: int = Field(default=1, ge=1, description="Counter for account_id generation")
    next_transaction_counter: int = Field(default=1, ge=1, description="Counter for transaction_id generation")
    next_link_token_counter: int = Field(default=1, ge=1, description="Counter for link token generation")
    next_request_counter: int = Field(default=1, ge=1, description="Counter for request_id generation")

    # Transaction sync state
    item_sync_versions: Dict[str, int] = Field(
        default={},
        description="Maps access_token to current sync version"
    )
    transaction_sync_version: Dict[str, int] = Field(
        default={},
        description="Maps transaction_id to sync version"
    )
    # Track removed transactions per item for sync
    removed_transactions: Dict[str, List[Dict[str, Any]]] = Field(
        default={},
        description="Maps access_token to list of removed transaction records"
    )

    # Institution name lookup
    institution_names: Dict[str, str] = Field(
        default={
            "ins_109508": "First Platypus Bank",
            "ins_130016": "First Platypus Balance Bank",
            "ins_109509": "First Gingham Credit Union",
            "ins_109510": "Tattersall Federal Credit Union",
            "ins_109511": "Tartan Bank",
            "ins_109512": "Houndstooth Bank",
            "ins_135858": "Windowpane Bank",
            "ins_127287": "Platypus OAuth Bank",
            "ins_117650": "Royal Bank of Plaid",
            "ins_132361": "Unhealthy Platypus Bank - Down",
        },
        description="Sandbox institution names by institution_id"
    )

    # Auth numbers per account (account_id -> auth number dict)
    auth_numbers: Dict[str, Dict[str, Any]] = Field(
        default={},
        description="Maps account_id to its ACH/auth number details"
    )


DATABASE_SCHEMA = [
    AccountBalance,
    IdentityOwner,
    Account,
    Transaction,
    Item,
    AuthNumbers,
    PlaidScenario,
]


# =============================================================================
# ENVIRONMENT CLASS
# =============================================================================

class PlaidFinancialData:
    """
    Plaid Financial Data Aggregation API environment.

    Simulates the Plaid API for linking bank accounts and retrieving
    financial data (accounts, transactions, balances, auth numbers, identity).
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = PlaidScenario(**config)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _request_id(self) -> str:
        """Generate a deterministic request_id."""
        rid = self.config.next_request_counter
        self.config.next_request_counter = rid + 1
        return f"request_id_{rid:06d}"

    def _next_item_id(self) -> str:
        """Generate a deterministic item_id."""
        n = self.config.next_item_counter
        self.config.next_item_counter = n + 1
        return f"item_{n:010d}"

    def _next_account_id(self) -> str:
        """Generate a deterministic account_id."""
        n = self.config.next_account_counter
        self.config.next_account_counter = n + 1
        return f"account_{n:010d}"

    def _next_transaction_id(self) -> str:
        """Generate a deterministic transaction_id."""
        n = self.config.next_transaction_counter
        self.config.next_transaction_counter = n + 1
        return f"transaction_{n:010d}"

    def _next_link_token_id(self) -> str:
        """Generate a deterministic link_token_id."""
        n = self.config.next_link_token_counter
        self.config.next_link_token_counter = n + 1
        return f"link_token_{n:010d}"

    def _next_access_token(self) -> str:
        """Generate a deterministic sandbox access_token."""
        n = self.config.next_item_counter
        while True:
            token = f"access-sandbox-{n:06d}"
            if token not in self.config.items:
                return token
            n += 1

    def _next_link_token_str(self) -> str:
        """Generate a deterministic sandbox link_token string."""
        n = self.config.next_link_token_counter
        self.config.next_link_token_counter = n + 1
        return f"link-sandbox-{n:06d}"

    def _resolve_item(self, access_token: str) -> Optional[Item]:
        """Look up an Item by access_token, returning None if not found or removed."""
        item = self.config.items.get(access_token)
        if item is None:
            return None
        if item.item_id in self.config.removed_item_ids:
            return None
        return item

    def _item_error_dict(self, error_type: str, error_code: str, error_message: str) -> Dict[str, Any]:
        """Create a standard Plaid error dict."""
        return {
            "error_type": error_type,
            "error_code": error_code,
            "error_message": error_message,
            "display_message": None,
            "request_id": self._request_id(),
        }

    def _check_item_error(self, item: Item) -> Optional[Dict[str, Any]]:
        """Check if an Item has an error; return an error dict if so, else None."""
        if item.error is not None:
            return self._item_error_dict(
                item.error.get("error_type", "ITEM_LOGIN_REQUIRED"),
                item.error.get("error_code", "ITEM_LOGIN_REQUIRED"),
                item.error.get("error_message", "This Item has an error and cannot perform product data requests"),
            )
        return None

    def _mark_product_billed(self, access_token: str, product: str) -> None:
        """Mark a product as billed for the given Item on first access."""
        item = self.config.items.get(access_token)
        if item is None:
            return
        if product in item.products and product not in item.billed_products:
            item.billed_products.append(product)

    def _generate_accounts_for_item(
        self, item: Item, username: str, password: str
    ) -> List[str]:
        """
        Generate deterministic accounts for a newly created Item.
        Returns list of account_ids.
        """
        institution_id = item.institution_id
        rng = random.Random(f"{institution_id}_{username}_{password}_accounts")

        account_ids = []

        # First Platypus Bank specific accounts
        if institution_id == "ins_109508":
            # Checking account
            ck_id = self._next_account_id()
            checking = Account(
                account_id=ck_id,
                name="Plaid Checking",
                official_name="Plaid Checking",
                type="depository",
                subtype="checking",
                mask="9606",
                verification_status="automatically_verified",
                balances=AccountBalance(
                    available=100.0,
                    current=110.0,
                    limit=None,
                    iso_currency_code="USD",
                ),
            )
            self.config.accounts[ck_id] = checking
            self.config.auth_numbers[ck_id] = {
                "account_id": ck_id,
                "account": "9900009606",
                "routing": "011401533",
                "wire_routing": "011401533",
                "is_tokenized_account_number": False,
            }
            account_ids.append(ck_id)

            # Savings account
            sv_id = self._next_account_id()
            saving = Account(
                account_id=sv_id,
                name="Plaid Saving",
                official_name="Plaid Saving",
                type="depository",
                subtype="savings",
                mask="1111",
                verification_status="automatically_verified",
                balances=AccountBalance(
                    available=200.0,
                    current=210.0,
                    limit=None,
                    iso_currency_code="USD",
                ),
            )
            self.config.accounts[sv_id] = saving
            self.config.auth_numbers[sv_id] = {
                "account_id": sv_id,
                "account": "9900001111",
                "routing": "011401533",
                "wire_routing": "011401533",
                "is_tokenized_account_number": False,
            }
            account_ids.append(sv_id)

            # Credit card account
            cc_id = self._next_account_id()
            credit_card = Account(
                account_id=cc_id,
                name="Plaid Credit Card",
                official_name="Plaid Credit Card",
                type="credit",
                subtype="credit card",
                mask="4444",
                balances=AccountBalance(
                    available=500.0,
                    current=500.0,
                    limit=2000.0,
                    iso_currency_code="USD",
                ),
            )
            self.config.accounts[cc_id] = credit_card
            account_ids.append(cc_id)

        else:
            # For other institutions, generate deterministic accounts
            num_accounts = rng.randint(2, 4)
            account_types = ["depository", "depository", "credit", "depository"]
            account_subtypes = ["checking", "savings", "credit card", "money market"]
            account_names = ["Plaid Checking", "Plaid Saving", "Plaid Credit Card", "Plaid Money Market"]
            masks = ["0001", "0002", "0003", "0004"]

            for i in range(num_accounts):
                aid = self._next_account_id()
                bal_available = round(rng.uniform(50, 1000), 2)
                bal_current = round(bal_available + rng.uniform(5, 50), 2)
                limit = 2000.0 if account_types[i] == "credit" else None
                is_depository = account_types[i] == "depository"

                acct = Account(
                    account_id=aid,
                    name=account_names[i],
                    official_name=account_names[i],
                    type=account_types[i],
                    subtype=account_subtypes[i],
                    mask=masks[i],
                    verification_status="automatically_verified" if is_depository else None,
                    balances=AccountBalance(
                        available=bal_available,
                        current=bal_current,
                        limit=limit,
                        iso_currency_code="USD",
                    ),
                )
                self.config.accounts[aid] = acct

                if is_depository:
                    routing = "011401533"
                    acct_num = f"99000{masks[i]}"
                    self.config.auth_numbers[aid] = {
                        "account_id": aid,
                        "account": acct_num,
                        "routing": routing,
                        "wire_routing": routing,
                        "is_tokenized_account_number": False,
                    }

                account_ids.append(aid)

        return account_ids

    def _generate_transactions_for_item(
        self, access_token: str, account_ids: List[str],
        username: str, days_requested: int
    ) -> None:
        """Generate deterministic transaction history for an Item."""
        rng = random.Random(f"{access_token}_{username}_{days_requested}_txns")

        # Determine spending profile based on username
        if username == "user_yuppie":
            daily_txns = 3
            merchants = [
                ("WeWork", "WE WORK", "INCOME", "INCOME_SALARY", -5000.0, -3000.0),
                ("Whole Foods", "WHOLE FOODS", "FOOD_AND_DRINK", "FOOD_AND_DRINK_GROCERIES", 50.0, 200.0),
                ("Equinox", "EQUINOX", "PERSONAL_CARE", "PERSONAL_CARE_GROOMING", 200.0, 250.0),
                ("Uber", "UBER", "TRAVEL", "TRAVEL_RIDE_SHARE", 10.0, 60.0),
                ("Sweetgreen", "SWEETGREEN", "FOOD_AND_DRINK", "FOOD_AND_DRINK_RESTAURANT", 12.0, 25.0),
                ("Apple Store", "APPLE STORE", "SHOPPING", "SHOPPING_ELECTRONICS", 10.0, 1500.0),
                ("Rent Payment", "RENT PAYMENT", "HOME", "HOME_RENT", 2500.0, 2500.0),
                ("Starbucks", "STARBUCKS", "FOOD_AND_DRINK", "FOOD_AND_DRINK_COFFEE", 4.5, 7.5),
                ("SoulCycle", "SOULCYCLE", "ENTERTAINMENT", "ENTERTAINMENT_SPORTING_EVENTS", 34.0, 34.0),
                ("Seamless", "SEAMLESS", "FOOD_AND_DRINK", "FOOD_AND_DRINK_RESTAURANT", 15.0, 45.0),
            ]
        elif username == "user_small_business":
            daily_txns = 4
            merchants = [
                ("Square", "SQUARE", "TRANSFER_IN", "TRANSFER_IN_ACH", 100.0, 5000.0),
                ("Staples", "STAPLES", "SHOPPING", "SHOPPING_ELECTRONICS", 25.0, 300.0),
                ("FedEx", "FEDEX", "SHOPPING", "SHOPPING_PETS", 10.0, 80.0),
                ("QuickBooks", "QUICKBOOKS", "BUSINESS_SERVICES", None, 35.0, 35.0),
                ("Office Depot", "OFFICE DEPOT", "SHOPPING", "SHOPPING_ELECTRONICS", 15.0, 200.0),
                ("Comcast", "COMCAST", "UTILITIES", "UTILITIES_INTERNET", 89.99, 89.99),
                ("Postmates", "POSTMATES", "FOOD_AND_DRINK", "FOOD_AND_DRINK_RESTAURANT", 12.0, 40.0),
                ("Payroll", "PAYROLL", "TRANSFER_OUT", "TRANSFER_OUT_ACH", -3000.0, -1000.0),
            ]
        elif username == "user_transactions_dynamic":
            daily_txns = 5
            merchants = [
                ("Amazon", "AMAZON", "SHOPPING", "SHOPPING_ELECTRONICS", 5.0, 200.0),
                ("Netflix", "NETFLIX", "ENTERTAINMENT", "ENTERTAINMENT_TV_STREAMING", 15.99, 15.99),
                ("Shell", "SHELL", "TRANSPORTATION", "TRANSPORTATION_GAS", 35.0, 65.0),
                ("Target", "TARGET", "SHOPPING", "SHOPPING_PETS", 20.0, 150.0),
                ("Walgreens", "WALGREENS", "HEALTHCARE", "HEALTHCARE_PHARMACY", 5.0, 50.0),
                ("McDonald's", "MCDONALDS", "FOOD_AND_DRINK", "FOOD_AND_DRINK_FAST_FOOD", 6.0, 15.0),
                ("AT&T", "ATT", "UTILITIES", "UTILITIES_PHONE", 85.0, 85.0),
                ("Venmo Transfer", "VENMO", "TRANSFER_OUT", "TRANSFER_OUT_ACH", -200.0, -25.0),
            ]
        else:  # user_good and others
            daily_txns = 2
            merchants = [
                ("Amazon", "AMAZON", "SHOPPING", "SHOPPING_ELECTRONICS", 10.0, 150.0),
                ("Netflix", "NETFLIX", "ENTERTAINMENT", "ENTERTAINMENT_TV_STREAMING", 15.99, 15.99),
                ("Shell", "SHELL", "TRANSPORTATION", "TRANSPORTATION_GAS", 35.0, 55.0),
                ("Target", "TARGET", "SHOPPING", "SHOPPING_PETS", 25.0, 120.0),
                ("Starbucks", "STARBUCKS", "FOOD_AND_DRINK", "FOOD_AND_DRINK_COFFEE", 4.50, 8.0),
                ("Trader Joe's", "TRADER JOES", "FOOD_AND_DRINK", "FOOD_AND_DRINK_GROCERIES", 30.0, 90.0),
            ]

        # Generate transactions for each day going back
        base_date = self.config.current_time[:10]  # YYYY-MM-DD
        # Parse base_date components
        base_year = int(base_date[:4])
        base_month = int(base_date[5:7])
        base_day = int(base_date[8:10])

        transaction_ids = []
        version = 0

        for day_offset in range(days_requested):
            # Calculate the date
            total_days = base_day - day_offset
            month = base_month
            year = base_year

            while total_days < 1:
                month -= 1
                if month < 1:
                    month = 12
                    year -= 1
                if month in (1, 3, 5, 7, 8, 10, 12):
                    total_days += 31
                elif month in (4, 6, 9, 11):
                    total_days += 30
                elif month == 2:
                    is_leap = (year % 4 == 0 and year % 100 != 0) or (year % 400 == 0)
                    total_days += 29 if is_leap else 28

            date_str = f"{year:04d}-{month:02d}-{total_days:02d}"

            # Generate 1-3 transactions per account per day
            for acct_id in account_ids:
                num_txns = rng.randint(1, daily_txns)
                for _ in range(num_txns):
                    merchant_idx = rng.randint(0, len(merchants) - 1)
                    m_name, m_desc, pfc_primary, pfc_detailed, min_amt, max_amt = merchants[merchant_idx]

                    amount = round(rng.uniform(min_amt, max_amt), 2)
                    # Determine payment channel
                    channel_options = ["online", "in store", "other"]
                    if m_name in ("Amazon", "Netflix", "Uber", "Seamless", "Postmates", "Venmo Transfer"):
                        channel = "online"
                    elif m_name in ("Starbucks", "Whole Foods", "Target", "Trader Joe's", "McDonald's", "Shell"):
                        channel = "in store"
                    else:
                        channel = channel_options[rng.randint(0, 2)]

                    tid = self._next_transaction_id()
                    version += 1

                    cat = None
                    if pfc_primary:
                        cat = {
                            "primary": pfc_primary,
                            "detailed": pfc_detailed or pfc_primary,
                            "confidence_level": "VERY_HIGH",
                        }

                    transaction = Transaction(
                        transaction_id=tid,
                        account_id=acct_id,
                        amount=amount,
                        iso_currency_code="USD",
                        date=date_str,
                        authorized_date=date_str,
                        name=m_name,
                        merchant_name=m_name,
                        pending=False,
                        payment_channel=channel,
                        personal_finance_category=cat,
                        counterparties=[{
                            "name": m_name,
                            "type": "merchant",
                            "website": None,
                        }],
                    )
                    self.config.transactions[tid] = transaction
                    self.config.transaction_sync_version[tid] = version
                    transaction_ids.append(tid)

        self.config.item_transactions[access_token] = transaction_ids
        self.config.item_sync_versions[access_token] = version

    # ------------------------------------------------------------------
    # Tools: Item Management
    # ------------------------------------------------------------------

    @tool
    def item_create(
        self,
        institution_id: str = "ins_109508",
        initial_products: list = None,
        username: str = "user_good",
        password: str = "pass_good",
        transactions_days_requested: int = 90,
    ) -> dict:
        """Create a new sandbox Item (combines public_token creation and exchange).

        In sandbox mode, this generates a public_token via /sandbox/public_token/create
        and exchanges it for a permanent access_token in a single call.

        Args:
            institution_id: Sandbox institution ID to connect to.
            initial_products: List of products to enable (e.g. ["transactions", "auth", "identity", "balance"]).
            username: Sandbox test username.
            password: Sandbox test password.
            transactions_days_requested: Days of transaction history to generate (1-730).

        Returns:
            Dictionary with access_token, item_id, institution_id, and institution_name.
        """
        if initial_products is None:
            initial_products = ["transactions", "auth", "identity"]

        # Validate institution_id
        if institution_id not in self.config.institution_names:
            return self._item_error_dict(
                "INVALID_INPUT",
                "INVALID_INSTITUTION_ID",
                f"Unknown institution_id: {institution_id}"
            )

        # Check if institution is "down"
        if institution_id == "ins_132361":
            return self._item_error_dict(
                "INSTITUTION_ERROR",
                "INSTITUTION_DOWN",
                f"Institution {institution_id} is currently unavailable"
            )

        institution_name = self.config.institution_names[institution_id]

        # Create the Item
        item_id = self._next_item_id()
        access_token = self._next_access_token()

        created_at = self.config.current_time

        item = Item(
            item_id=item_id,
            access_token=access_token,
            institution_id=institution_id,
            institution_name=institution_name,
            billed_products=[],
            available_products=[],
            products=list(initial_products),
            update_type="background",
            webhook=None,
            error=None,
            created_at=created_at,
            consent_expiration_time=None,
        )

        self.config.items[access_token] = item

        # Generate accounts
        account_ids = self._generate_accounts_for_item(item, username, password)
        self.config.item_accounts[access_token] = account_ids

        # Generate transactions if requested
        if "transactions" in initial_products and transactions_days_requested > 0:
            days = max(1, min(730, transactions_days_requested))
            self._generate_transactions_for_item(
                access_token, account_ids, username, days
            )

        return {
            "access_token": access_token,
            "item_id": item_id,
            "institution_id": institution_id,
            "institution_name": institution_name,
        }

    @tool
    def item_get(self, access_token: str) -> dict:
        """Retrieve details about an existing Item.

        Args:
            access_token: Access token of the Item.

        Returns:
            Dictionary with the full Item object and request_id.
        """
        item = self._resolve_item(access_token)
        if item is None:
            return self._item_error_dict(
                "INVALID_ACCESS_TOKEN",
                "ITEM_NOT_FOUND",
                f"No Item found for access_token"
            )

        # Build item response with status
        item_dict = item.model_dump()
        # Add status with transaction info
        last_successful = None
        if item.access_token in self.config.item_sync_versions:
            last_successful = self.config.current_time

        item_dict["status"] = {
            "transactions": {
                "last_successful_update": last_successful,
                "last_failed_update": None,
            }
        }

        return {
            "item": item_dict,
            "request_id": self._request_id(),
        }

    @tool
    def item_remove(
        self,
        access_token: str,
        reason: Optional[str] = None,
        reason_note: Optional[str] = None,
    ) -> dict:
        """Remove an Item and invalidate its access_token.

        Args:
            access_token: Access token of the Item to remove.
            reason: Optional reason for removal.
            reason_note: Optional additional context (max 512 chars).

        Returns:
            Dictionary with request_id.
        """
        # Validate reason if provided
        valid_reasons = [
            "FRAUD_FIRST_PARTY", "FRAUD_FALSE_IDENTITY", "FRAUD_ABUSE",
            "FRAUD_OTHER", "CONNECTION_IS_NON_FUNCTIONAL", "OTHER",
        ]
        if reason is not None and reason not in valid_reasons:
            return self._item_error_dict(
                "INVALID_INPUT",
                "INVALID_REASON",
                f"Invalid reason: {reason}. Must be one of {valid_reasons}"
            )

        if reason_note is not None and len(reason_note) > 512:
            return self._item_error_dict(
                "INVALID_INPUT",
                "MISSING_FIELDS",
                "reason_note must not exceed 512 characters"
            )

        item = self._resolve_item(access_token)
        if item is None:
            return self._item_error_dict(
                "INVALID_ACCESS_TOKEN",
                "ITEM_NOT_FOUND",
                f"No Item found for access_token"
            )

        # Mark as removed
        self.config.removed_item_ids.append(item.item_id)

        return {
            "request_id": self._request_id(),
        }

    @tool
    def item_rotate_access_token(self, access_token: str) -> dict:
        """Invalidate the current access_token and return a new one.

        Args:
            access_token: Current access token to replace.

        Returns:
            Dictionary with new_access_token and request_id.
        """
        item = self._resolve_item(access_token)
        if item is None:
            return self._item_error_dict(
                "INVALID_ACCESS_TOKEN",
                "ITEM_NOT_FOUND",
                f"No Item found for access_token"
            )

        # Remove old entry
        del self.config.items[access_token]

        # Increment counter to ensure a new token is generated
        self.config.next_item_counter += 1

        # Generate new token
        new_token = self._next_access_token()
        item.access_token = new_token

        # Move account/transaction references
        accts = self.config.item_accounts.pop(access_token, [])
        txns = self.config.item_transactions.pop(access_token, [])
        sync_ver = self.config.item_sync_versions.pop(access_token, 0)
        removed = self.config.removed_transactions.pop(access_token, [])

        self.config.items[new_token] = item
        self.config.item_accounts[new_token] = accts
        self.config.item_transactions[new_token] = txns
        self.config.item_sync_versions[new_token] = sync_ver
        self.config.removed_transactions[new_token] = removed

        return {
            "new_access_token": new_token,
            "request_id": self._request_id(),
        }

    @tool
    def item_list(
        self,
        limit: int = 25,
        starting_after: Optional[str] = None,
    ) -> dict:
        """List all Items with pagination.

        Args:
            limit: Maximum number of Items to return (1-100).
            starting_after: Cursor for pagination; item_id from which to start.

        Returns:
            Dictionary with items list, total_count, and request_id.
        """
        limit = max(1, min(100, limit))

        # Collect all non-removed items, sorted by item_id
        all_items = []
        for token, item in self.config.items.items():
            if item.item_id not in self.config.removed_item_ids:
                all_items.append(item)

        # Sort by creation order (using item_id which is sequential)
        all_items.sort(key=lambda x: x.item_id)

        # Apply starting_after
        start_idx = 0
        if starting_after is not None:
            for i, item in enumerate(all_items):
                if item.item_id == starting_after:
                    start_idx = i + 1
                    break

        page = all_items[start_idx:start_idx + limit]

        return {
            "items": [item.model_dump() for item in page],
            "total_count": len(all_items),
            "request_id": self._request_id(),
        }

    # ------------------------------------------------------------------
    # Tools: Accounts
    # ------------------------------------------------------------------

    @tool
    def accounts_get(
        self,
        access_token: str,
        account_ids: Optional[list] = None,
    ) -> dict:
        """Retrieve accounts for an Item with cached balances.

        Args:
            access_token: Item access token.
            account_ids: Optional list of specific account_ids to retrieve.

        Returns:
            Dictionary with accounts list, item info, and request_id.
        """
        item = self._resolve_item(access_token)
        if item is None:
            return self._item_error_dict(
                "INVALID_ACCESS_TOKEN",
                "ITEM_NOT_FOUND",
                f"No Item found for access_token"
            )

        # Check if Item has an error (e.g. ITEM_LOGIN_REQUIRED)
        err = self._check_item_error(item)
        if err is not None:
            return err

        # Mark accounts product as billed
        self._mark_product_billed(access_token, "accounts")

        item_acct_ids = self.config.item_accounts.get(access_token, [])

        if account_ids is not None:
            # Filter to requested accounts
            filtered = [aid for aid in account_ids if aid in item_acct_ids]
        else:
            filtered = list(item_acct_ids)

        accounts = [self.config.accounts[aid].model_dump() for aid in filtered]

        return {
            "accounts": accounts,
            "item": {
                "item_id": item.item_id,
                "institution_id": item.institution_id,
                "institution_name": item.institution_name,
            },
            "request_id": self._request_id(),
        }

    # ------------------------------------------------------------------
    # Tools: Auth
    # ------------------------------------------------------------------

    @tool
    def auth_get(
        self,
        access_token: str,
        account_ids: Optional[list] = None,
    ) -> dict:
        """Retrieve bank account and routing numbers for ACH/EFT transfers.

        Args:
            access_token: Item access token.
            account_ids: Optional filter to specific accounts.

        Returns:
            Dictionary with accounts, numbers (ach/eft/international/bacs), and request_id.
        """
        item = self._resolve_item(access_token)
        if item is None:
            return self._item_error_dict(
                "INVALID_ACCESS_TOKEN",
                "ITEM_NOT_FOUND",
                f"No Item found for access_token"
            )

        # Check if Item has an error (e.g. ITEM_LOGIN_REQUIRED)
        err = self._check_item_error(item)
        if err is not None:
            return err

        if "auth" not in item.products:
            return self._item_error_dict(
                "PRODUCT_NOT_READY",
                "AUTH_NOT_ENABLED",
                "Auth product is not enabled for this Item"
            )

        # Mark auth product as billed
        self._mark_product_billed(access_token, "auth")

        item_acct_ids = self.config.item_accounts.get(access_token, [])

        if account_ids is not None:
            filtered = [aid for aid in account_ids if aid in item_acct_ids]
        else:
            filtered = list(item_acct_ids)

        accounts = []
        ach_numbers = []
        eft_numbers = []
        international_numbers = []
        bacs_numbers = []

        for aid in filtered:
            acct = self.config.accounts[aid]
            # Only include type and subtype in account response for auth
            accounts.append({
                "account_id": acct.account_id,
                "type": acct.type,
                "subtype": acct.subtype,
            })

            # Only depository accounts have auth numbers
            if acct.type == "depository" and aid in self.config.auth_numbers:
                ach_numbers.append(dict(self.config.auth_numbers[aid]))

        return {
            "accounts": accounts,
            "numbers": {
                "ach": ach_numbers,
                "eft": eft_numbers,
                "international": international_numbers,
                "bacs": bacs_numbers,
            },
            "item": {
                "item_id": item.item_id,
                "institution_id": item.institution_id,
                "institution_name": item.institution_name,
            },
            "request_id": self._request_id(),
        }

    # ------------------------------------------------------------------
    # Tools: Transactions
    # ------------------------------------------------------------------

    @tool
    def transactions_sync(
        self,
        access_token: str,
        cursor: Optional[str] = None,
        count: int = 100,
        include_original_description: bool = False,
        days_requested: int = 90,
    ) -> dict:
        """Retrieve incremental transaction updates since the last sync.

        Args:
            access_token: Item access token.
            cursor: Opaque cursor from previous sync; null for initial full sync.
            count: Max updates to return (1-500).
            include_original_description: Include raw description from institution.
            days_requested: Days of history for first call (1-730).

        Returns:
            Dictionary with added, modified, removed transactions, accounts, next_cursor, has_more.
        """
        item = self._resolve_item(access_token)
        if item is None:
            return self._item_error_dict(
                "INVALID_ACCESS_TOKEN",
                "ITEM_NOT_FOUND",
                f"No Item found for access_token"
            )

        # Check if Item has an error (e.g. ITEM_LOGIN_REQUIRED)
        err = self._check_item_error(item)
        if err is not None:
            return err

        if "transactions" not in item.products:
            return self._item_error_dict(
                "PRODUCT_NOT_READY",
                "TRANSACTIONS_NOT_ENABLED",
                "Transactions product is not enabled for this Item"
            )

        # Mark transactions product as billed
        self._mark_product_billed(access_token, "transactions")

        count = max(1, min(500, count))

        item_tx_ids = self.config.item_transactions.get(access_token, [])
        current_version = self.config.item_sync_versions.get(access_token, 0)

        # Parse cursor to get the version
        cursor_version = 0
        cursor_offset = 0
        if cursor is not None:
            parts = cursor.split("_")
            try:
                cursor_version = int(parts[0]) if parts else 0
                cursor_offset = int(parts[1]) if len(parts) > 1 else 0
            except (ValueError, IndexError):
                pass

        # Find transactions added since cursor_version
        added = []
        for tid in item_tx_ids:
            txn_version = self.config.transaction_sync_version.get(tid, 0)
            if txn_version > cursor_version:
                txn = self.config.transactions[tid]
                txn_dict = txn.model_dump()
                if not include_original_description:
                    txn_dict.pop("original_description", None)
                added.append(txn_dict)

        # Sort by transaction_id for deterministic ordering
        added.sort(key=lambda t: t["transaction_id"])

        # Apply offset for pagination
        paginated = added[cursor_offset:cursor_offset + count]
        has_more = len(added) > cursor_offset + count

        # Compute next cursor
        if has_more:
            next_cursor = f"{cursor_version}_{cursor_offset + count}"
        else:
            next_cursor = f"{current_version}_0"

        # Get removed transactions
        removed_records = self.config.removed_transactions.get(access_token, [])
        removed_filtered = [
            r for r in removed_records
            if r.get("version", 0) > cursor_version
        ]
        removed_simple = [{"transaction_id": r["transaction_id"]} for r in removed_filtered]

        # Get accounts for this item
        item_acct_ids = self.config.item_accounts.get(access_token, [])
        accounts = [self.config.accounts[aid].model_dump() for aid in item_acct_ids]

        return {
            "added": paginated,
            "modified": [],
            "removed": removed_simple,
            "accounts": accounts,
            "next_cursor": next_cursor,
            "has_more": has_more,
            "request_id": self._request_id(),
        }

    @tool
    def transactions_refresh(self, access_token: str) -> dict:
        """Force an on-demand refresh of transaction data.

        Subsequent calls to transactions_sync will reflect new data.

        Args:
            access_token: Item access token.

        Returns:
            Dictionary with request_id.
        """
        item = self._resolve_item(access_token)
        if item is None:
            return self._item_error_dict(
                "INVALID_ACCESS_TOKEN",
                "ITEM_NOT_FOUND",
                f"No Item found for access_token"
            )

        # Check if Item has an error (e.g. ITEM_LOGIN_REQUIRED)
        err = self._check_item_error(item)
        if err is not None:
            return err

        if "transactions" not in item.products:
            return self._item_error_dict(
                "PRODUCT_NOT_READY",
                "TRANSACTIONS_NOT_ENABLED",
                "Transactions product is not enabled for this Item"
            )

        # Generate a few new transactions deterministically
        account_ids = self.config.item_accounts.get(access_token, [])
        if account_ids:
            rng = random.Random(f"{access_token}_refresh_{self.config.next_transaction_counter}")
            current_version = self.config.item_sync_versions.get(access_token, 0)
            item_tx_ids = self.config.item_transactions.setdefault(access_token, [])

            for _ in range(3):
                acct_id = account_ids[rng.randint(0, len(account_ids) - 1)]
                tid = self._next_transaction_id()
                current_version += 1
                amount = round(rng.uniform(5.0, 200.0), 2)
                date_str = self.config.current_time[:10]

                transaction = Transaction(
                    transaction_id=tid,
                    account_id=acct_id,
                    amount=amount,
                    iso_currency_code="USD",
                    date=date_str,
                    authorized_date=date_str,
                    name="Refresh Transaction",
                    merchant_name="Refresh Transaction",
                    pending=False,
                    payment_channel="other",
                )
                self.config.transactions[tid] = transaction
                self.config.transaction_sync_version[tid] = current_version
                item_tx_ids.append(tid)

            self.config.item_sync_versions[access_token] = current_version

        return {
            "request_id": self._request_id(),
        }

    @tool
    def transactions_recurring_get(
        self,
        access_token: str,
        account_ids: Optional[list] = None,
    ) -> dict:
        """Retrieve recurring transaction streams.

        Args:
            access_token: Item access token.
            account_ids: List of account IDs to analyze.

        Returns:
            Dictionary with inflow_streams and outflow_streams.
        """
        item = self._resolve_item(access_token)
        if item is None:
            return self._item_error_dict(
                "INVALID_ACCESS_TOKEN",
                "ITEM_NOT_FOUND",
                f"No Item found for access_token"
            )

        # Check if Item has an error (e.g. ITEM_LOGIN_REQUIRED)
        err = self._check_item_error(item)
        if err is not None:
            return err

        if "transactions" not in item.products:
            return self._item_error_dict(
                "PRODUCT_NOT_READY",
                "TRANSACTIONS_NOT_ENABLED",
                "Transactions product is not enabled for this Item"
            )

        # Validate that provided account_ids belong to this item
        item_acct_ids = self.config.item_accounts.get(access_token, [])
        if account_ids is not None:
            for aid in account_ids:
                if aid not in item_acct_ids:
                    return self._item_error_dict(
                        "INVALID_INPUT",
                        "INVALID_ACCOUNT_ID",
                        f"Account {aid} does not belong to this Item"
                    )

        # Generate deterministic recurring streams based on known patterns
        username_seed = access_token
        rng = random.Random(f"{username_seed}_recurring")

        inflow_streams = []
        outflow_streams = []

        # Common recurring items
        recurring_templates = [
            ("Netflix", "outflow", 15.99, "monthly", "ENTERTAINMENT", "ENTERTAINMENT_TV_STREAMING"),
            ("Comcast Internet", "outflow", 89.99, "monthly", "UTILITIES", "UTILITIES_INTERNET"),
            ("Rent", "outflow", 2000.0, "monthly", "HOME", "HOME_RENT"),
            ("Salary Deposit", "inflow", 5000.0, "biweekly", "INCOME", "INCOME_SALARY"),
            ("Phone Bill", "outflow", 85.0, "monthly", "UTILITIES", "UTILITIES_PHONE"),
            ("Gym Membership", "outflow", 50.0, "monthly", "PERSONAL_CARE", "PERSONAL_CARE_GROOMING"),
            ("Dividend Payment", "inflow", 25.0, "quarterly", "INCOME", "INCOME_DIVIDENDS"),
        ]

        # Select a deterministic subset based on the item
        selected = recurring_templates[:3 + rng.randint(0, 3)]

        for i, (name, direction, amount, frequency, pfc_primary, pfc_detailed) in enumerate(selected):
            stream = {
                "stream_id": f"stream_{i}",
                "description": name,
                "merchant_name": name,
                "frequency": frequency,
                "amount": amount,
                "average_amount": amount,
                "is_active": True,
                "personal_finance_category": {
                    "primary": pfc_primary,
                    "detailed": pfc_detailed,
                    "confidence_level": "VERY_HIGH",
                },
            }

            if direction == "inflow":
                inflow_streams.append(stream)
            else:
                outflow_streams.append(stream)

        return {
            "inflow_streams": inflow_streams,
            "outflow_streams": outflow_streams,
            "request_id": self._request_id(),
        }

    # ------------------------------------------------------------------
    # Tools: Identity
    # ------------------------------------------------------------------

    @tool
    def identity_get(
        self,
        access_token: str,
        account_ids: Optional[list] = None,
    ) -> dict:
        """Retrieve account holder identity information.

        Args:
            access_token: Item access token.
            account_ids: Optional filter to specific accounts.

        Returns:
            Dictionary with accounts (each with owners) and request_id.
        """
        item = self._resolve_item(access_token)
        if item is None:
            return self._item_error_dict(
                "INVALID_ACCESS_TOKEN",
                "ITEM_NOT_FOUND",
                f"No Item found for access_token"
            )

        # Check if Item has an error (e.g. ITEM_LOGIN_REQUIRED)
        err = self._check_item_error(item)
        if err is not None:
            return err

        if "identity" not in item.products:
            return self._item_error_dict(
                "PRODUCT_NOT_READY",
                "IDENTITY_NOT_ENABLED",
                "Identity product is not enabled for this Item"
            )

        # Mark identity product as billed
        self._mark_product_billed(access_token, "identity")

        item_acct_ids = self.config.item_accounts.get(access_token, [])

        if account_ids is not None:
            filtered = [aid for aid in account_ids if aid in item_acct_ids]
        else:
            filtered = list(item_acct_ids)

        # Generate deterministic identity data
        rng = random.Random(f"{access_token}_identity")

        accounts_with_owners = []
        for aid in filtered:
            acct = self.config.accounts[aid]
            acct_dict = acct.model_dump()

            # Create deterministic owner info
            owner = {
                "names": ["John Doe"],
                "phone_numbers": [
                    {
                        "data": "555-123-4567",
                        "primary": True,
                        "type": "mobile",
                    }
                ],
                "emails": [
                    {
                        "data": "john.doe@example.com",
                        "primary": True,
                        "type": "primary",
                    }
                ],
                "addresses": [
                    {
                        "data": {
                            "city": "San Francisco",
                            "region": "CA",
                            "street": "123 Market Street",
                            "postal_code": "94105",
                            "country": "US",
                        },
                        "primary": True,
                    }
                ],
            }
            acct_dict["owners"] = [owner]
            accounts_with_owners.append(acct_dict)

        return {
            "accounts": accounts_with_owners,
            "item": {
                "item_id": item.item_id,
                "institution_id": item.institution_id,
                "institution_name": item.institution_name,
            },
            "request_id": self._request_id(),
        }

    # ------------------------------------------------------------------
    # Tools: Link Tokens
    # ------------------------------------------------------------------

    @tool
    def link_token_create(
        self,
        institution_id: str = "ins_109508",
        products: list = None,
        user_id: str = "user_default",
        webhook: Optional[str] = None,
    ) -> dict:
        """Create a Plaid Link token for initializing Plaid Link.

        In sandbox mode, this simulates /link/token/create.
        The returned link_token can be used to initialize Plaid Link
        and later exchanged for an access_token via item_create.

        Args:
            institution_id: Sandbox institution ID to connect to.
            products: List of products to request (e.g. ["transactions", "auth", "identity"]).
            user_id: A unique user ID for the link session.
            webhook: Optional URL for webhook notifications.

        Returns:
            Dictionary with link_token, expiration, request_id.
        """
        if products is None:
            products = ["transactions", "auth", "identity"]

        if institution_id not in self.config.institution_names:
            return self._item_error_dict(
                "INVALID_INPUT",
                "INVALID_INSTITUTION_ID",
                f"Unknown institution_id: {institution_id}"
            )

        # Generate link token string
        link_token_str = self._next_link_token_str()
        link_token_id = self._next_link_token_id()
        expiration = "2024-06-01T00:00:00Z"

        return {
            "link_token": link_token_str,
            "expiration": expiration,
            "link_token_id": link_token_id,
            "request_id": self._request_id(),
        }

    # ------------------------------------------------------------------
    # Tools: Sandbox-Specific
    # ------------------------------------------------------------------

    @tool
    def sandbox_transactions_create(
        self,
        access_token: str,
        transactions: list,
    ) -> dict:
        """Create custom transactions for testing in the sandbox.

        Args:
            access_token: Item access token.
            transactions: Array of transaction dicts to create.

        Returns:
            Dictionary with created transactions and request_id.
        """
        item = self._resolve_item(access_token)
        if item is None:
            return self._item_error_dict(
                "INVALID_ACCESS_TOKEN",
                "ITEM_NOT_FOUND",
                f"No Item found for access_token"
            )

        # Check if Item has an error (e.g. ITEM_LOGIN_REQUIRED)
        err = self._check_item_error(item)
        if err is not None:
            return err

        item_acct_ids = self.config.item_accounts.get(access_token, [])

        # Validate and create transactions
        created = []
        current_version = self.config.item_sync_versions.get(access_token, 0)

        for txn_data in transactions:
            # Validate required fields
            if not isinstance(txn_data, dict):
                continue

            account_id = txn_data.get("account_id")
            if account_id not in item_acct_ids:
                continue

            amount = txn_data.get("amount")
            if amount is None:
                continue

            date = txn_data.get("date")
            if date is None:
                continue

            name = txn_data.get("name")
            if name is None:
                continue

            tid = self._next_transaction_id()
            current_version += 1

            transaction = Transaction(
                transaction_id=tid,
                account_id=account_id,
                amount=float(amount),
                iso_currency_code=txn_data.get("iso_currency_code", "USD"),
                date=str(date),
                authorized_date=txn_data.get("authorized_date", str(date)),
                name=str(name),
                merchant_name=txn_data.get("merchant_name"),
                original_description=txn_data.get("original_description"),
                pending=bool(txn_data.get("pending", False)),
                payment_channel=txn_data.get("payment_channel", "other"),
                personal_finance_category=txn_data.get("personal_finance_category"),
            )

            self.config.transactions[tid] = transaction
            self.config.transaction_sync_version[tid] = current_version

            # Add to item's transaction list
            item_tx_ids = self.config.item_transactions.setdefault(access_token, [])
            item_tx_ids.append(tid)

            created.append(transaction.model_dump())

        self.config.item_sync_versions[access_token] = current_version

        return {
            "transactions": created,
            "request_id": self._request_id(),
        }

    @tool
    def sandbox_item_reset_login(self, access_token: str) -> dict:
        """Force an Item into the ITEM_LOGIN_REQUIRED error state.

        Args:
            access_token: Item access token.

        Returns:
            Dictionary with reset_login status and request_id.
        """
        item = self._resolve_item(access_token)
        if item is None:
            return self._item_error_dict(
                "INVALID_ACCESS_TOKEN",
                "ITEM_NOT_FOUND",
                f"No Item found for access_token"
            )

        item.error = {
            "error_type": "ITEM_LOGIN_REQUIRED",
            "error_code": "ITEM_LOGIN_REQUIRED",
            "error_message": "Login required: credentials have changed or MFA is needed. Please update the Item via Link.",
            "display_message": "Your bank login credentials have changed. Please re-connect your account.",
        }

        return {
            "reset_login": True,
            "request_id": self._request_id(),
        }

    @tool
    def sandbox_item_set_verification_status(
        self,
        access_token: str,
        account_id: str,
        verification_status: str,
    ) -> dict:
        """Set the micro-deposit verification status for an account.

        Args:
            access_token: Item access token.
            account_id: Account to set verification status on.
            verification_status: One of 'automatically_verified', 'verification_expired', 'verification_failed'.

        Returns:
            Dictionary with request_id.
        """
        item = self._resolve_item(access_token)
        if item is None:
            return self._item_error_dict(
                "INVALID_ACCESS_TOKEN",
                "ITEM_NOT_FOUND",
                f"No Item found for access_token"
            )

        if "auth" not in item.products:
            return self._item_error_dict(
                "PRODUCT_NOT_READY",
                "AUTH_NOT_ENABLED",
                "Auth product is not enabled for this Item"
            )

        valid_statuses = ["automatically_verified", "verification_expired", "verification_failed"]
        if verification_status not in valid_statuses:
            return self._item_error_dict(
                "INVALID_INPUT",
                "INVALID_VERIFICATION_STATUS",
                f"Invalid verification_status: {verification_status}. Must be one of {valid_statuses}"
            )

        # Check account belongs to this item
        item_acct_ids = self.config.item_accounts.get(access_token, [])
        if account_id not in item_acct_ids:
            return self._item_error_dict(
                "INVALID_INPUT",
                "ACCOUNT_NOT_FOUND",
                f"Account {account_id} does not belong to this Item"
            )

        acct = self.config.accounts.get(account_id)
        if acct is None:
            return self._item_error_dict(
                "INVALID_INPUT",
                "ACCOUNT_NOT_FOUND",
                f"Account {account_id} not found"
            )

        acct.verification_status = verification_status

        return {
            "request_id": self._request_id(),
        }


TOOL_CLASS = PlaidFinancialData
