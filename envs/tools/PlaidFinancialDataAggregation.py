from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any
from datetime import datetime, timedelta
import random
import string

from src.utils.decorator import tool

# =============================================================================
# Database Schema Models
# =============================================================================

class Item(BaseModel):
    """A Plaid Item representing a linked financial institution."""
    item_id: str = Field(default="", description="Plaid's unique identifier for the Item.")
    access_token: str = Field(default="", description="Permanent token used to authenticate product requests.")
    institution_id: str = Field(default="ins_109508", description="Plaid institution ID (e.g., ins_109508).")
    institution_name: str = Field(default="First Platypus Bank", description="Human-readable institution name.")
    billed_products: List[str] = Field(default=[], description="Products billed for this Item.")
    available_products: List[str] = Field(default=[], description="Products available but not yet accessed.")
    products: List[str] = Field(default=[], description="Products added to the Item.")
    update_type: str = Field(default="background", description="Whether user interaction is needed for updates: 'background' or 'user_present_required'.")
    webhook: Optional[str] = Field(default=None, description="Webhook URL for event notifications, or null.")
    error: Optional[Dict[str, Any]] = Field(default=None, description="Current error state with error_type, error_code, error_message; null if healthy.")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 datetime when the Item was created.")
    consent_expiration_time: Optional[str] = Field(default=None, description="ISO 8601 datetime when consent expires (EU/UK only), or null.")


class AccountBalance(BaseModel):
    """Balance information for a single account."""
    available: Optional[float] = Field(default=None, description="Funds available to withdraw; null if not calculated.")
    current: float = Field(default=0.0, description="Total funds in or owed by the account.")
    limit: Optional[float] = Field(default=None, description="Credit limit (credit) or overdraft limit (depository); null if not applicable.")
    iso_currency_code: str = Field(default="USD", description="ISO 4217 currency code, e.g., 'USD'.")
    unofficial_currency_code: Optional[str] = Field(default=None, description="Non-ISO currency code, e.g., 'BTC'.")
    last_updated_datetime: Optional[str] = Field(default=None, description="ISO 8601 datetime when balance was last updated (Capital One only); null otherwise.")


class Account(BaseModel):
    """A financial institution account linked via Plaid."""
    account_id: str = Field(default="", description="Plaid's unique identifier for the account.")
    name: str = Field(default="", description="Account name assigned by user or institution.")
    official_name: str = Field(default="", description="Official name as given by the financial institution.")
    type: str = Field(default="depository", description="High-level account type: depository, credit, loan, investment, other.")
    subtype: str = Field(default="checking", description="Specific account subtype, e.g., checking, savings, credit card.")
    mask: str = Field(default="", description="Last 2-4 alphanumeric characters of the account number.")
    persistent_account_id: Optional[str] = Field(default=None, description="Cross-Item persistent ID for tokenized accounts (TAN institutions only).")
    verification_status: Optional[str] = Field(default=None, description="Auth verification status.")
    balances: AccountBalance = Field(default_factory=AccountBalance, description="AccountBalance object with available, current, limit, currency codes.")
    owners: List[Dict[str, Any]] = Field(default=[], description="List of IdentityOwner objects (only present in identity_get response).")


class Transaction(BaseModel):
    """A settled or pending transaction on a Plaid account."""
    transaction_id: str = Field(default="", description="Plaid's unique identifier for the transaction.")
    account_id: str = Field(default="", description="Plaid account ID that owns the transaction.")
    amount: float = Field(default=0.0, description="Settled value; positive = money out, negative = money in.")
    iso_currency_code: str = Field(default="USD", description="ISO 4217 currency code, e.g., 'USD'.")
    unofficial_currency_code: Optional[str] = Field(default=None, description="Non-ISO currency code, e.g., 'BTC'.")
    date: str = Field(default="2024-01-01", description="Posted date (YYYY-MM-DD).")
    authorized_date: Optional[str] = Field(default=None, description="Date transaction was authorized (YYYY-MM-DD); null if not available.")
    name: str = Field(default="", description="Merchant name or transaction description.")
    merchant_name: Optional[str] = Field(default=None, description="Enriched merchant name; null if not available.")
    original_description: Optional[str] = Field(default=None, description="Raw description from financial institution; requires opt-in.")
    pending: bool = Field(default=False, description="Whether the transaction is pending/unsettled.")
    pending_transaction_id: Optional[str] = Field(default=None, description="Links pending to posted transaction; null if not pending.")
    payment_channel: str = Field(default="other", description="How payment was made: 'online', 'in store', 'other'.")
    personal_finance_category: Optional[Dict[str, Any]] = Field(default=None, description="ML-enriched category with primary, detailed, confidence_level.")
    location: Optional[Dict[str, Any]] = Field(default=None, description="Location data: address, city, region, postal_code, country, lat, lon.")
    payment_meta: Optional[Dict[str, Any]] = Field(default=None, description="Payment metadata: reference number, payee, payer, payment processor.")
    check_number: Optional[str] = Field(default=None, description="Check number for check transactions; null otherwise.")
    logo_url: Optional[str] = Field(default=None, description="URL to 100x100 PNG merchant logo; null if not available.")
    website: Optional[str] = Field(default=None, description="Merchant website; null if not available.")
    personal_finance_category_icon_url: Optional[str] = Field(default=None, description="URL to 100x100 PNG category icon; null if not available.")
    counterparties: List[Dict[str, Any]] = Field(default=[], description="List of extracted merchant/financial institution entities.")
    transaction_type: str = Field(default="place", description="Deprecated; use payment_channel.")
    transaction_code: Optional[str] = Field(default=None, description="EU/international transaction code: adjustment, atm, bank charge, etc.")


class ACHNumber(BaseModel):
    """ACH routing and account numbers for a bank account."""
    account_id: str = Field(default="", description="Plaid account ID.")
    account: str = Field(default="", description="ACH account number.")
    routing: str = Field(default="", description="ACH routing number.")
    wire_routing: str = Field(default="", description="Wire routing number.")
    is_tokenized_account_number: bool = Field(default=False, description="Whether the account number is tokenized.")


class EFTNumber(BaseModel):
    """EFT bank account and routing numbers (Canada)."""
    account_id: str = Field(default="", description="Plaid account ID.")
    account: str = Field(default="", description="EFT account number.")
    institution: str = Field(default="", description="EFT institution number.")
    branch: str = Field(default="", description="EFT branch number.")


class InternationalNumber(BaseModel):
    """International bank account numbers with IBAN and BIC."""
    account_id: str = Field(default="", description="Plaid account ID.")
    iban: str = Field(default="", description="IBAN identifier.")
    bic: str = Field(default="", description="BIC/SWIFT code.")


class BacsNumber(BaseModel):
    """Bacs bank account and sort code (UK)."""
    account_id: str = Field(default="", description="Plaid account ID.")
    account: str = Field(default="", description="Bacs account number.")
    sort_code: str = Field(default="", description="Bacs sort code.")


class AuthNumbers(BaseModel):
    """Authentication numbers for payment rails, grouped by rail type."""
    ach: List[ACHNumber] = Field(default=[], description="List of ACHNumber objects with routing and account numbers.")
    eft: List[EFTNumber] = Field(default=[], description="List of EFTNumber objects for Canada.")
    international: List[InternationalNumber] = Field(default=[], description="List of InternationalNumber objects with IBAN and BIC.")
    bacs: List[BacsNumber] = Field(default=[], description="List of BacsNumber objects for UK.")


class IdentityOwner(BaseModel):
    """Identity information for an account holder."""
    names: List[str] = Field(default=[], description="List of account holder names (joint accounts list all).")
    phone_numbers: List[Dict[str, Any]] = Field(default=[], description="List of dicts with data, primary, type (home, work, mobile, office, other).")
    emails: List[Dict[str, Any]] = Field(default=[], description="List of dicts with data, primary, type (primary, secondary, other).")
    addresses: List[Dict[str, Any]] = Field(default=[], description="List of dicts with city, region, street, postal_code, country, and primary flag.")


class LinkToken(BaseModel):
    """A temporary token used to initialize Plaid Link for the Link flow."""
    link_token: str = Field(default="", description="The temporary token to pass to Plaid Link (prefix: link-sandbox- or link-).")
    expiration: str = Field(default="2024-01-01T04:00:00Z", description="ISO 8601 datetime; token expires in 4 hours.")
    link_token_id: str = Field(default="", description="Permanent ID of the link token.")


class PlaidFinancialDataAggregationScenario(BaseModel):
    """Top-level scenario model holding the complete Plaid environment state."""
    current_time: str = Field(default="2024-06-15T12:00:00Z", description="Current time as an ISO-8601 string.")
    items_by_token: Dict[str, Item] = Field(default={}, description="Items keyed by access_token.")
    items_by_id: Dict[str, str] = Field(default={}, description="Mapping from item_id to access_token.")
    accounts: Dict[str, Account] = Field(default={}, description="Accounts keyed by account_id.")
    account_to_item: Dict[str, str] = Field(default={}, description="Mapping from account_id to the Item's access_token.")
    transactions: Dict[str, Transaction] = Field(default={}, description="All transactions keyed by transaction_id.")
    transaction_to_account: Dict[str, str] = Field(default={}, description="Mapping from transaction_id to account_id.")
    auth_numbers: Dict[str, AuthNumbers] = Field(default={}, description="Auth numbers keyed by account_id.")
    link_tokens: Dict[str, LinkToken] = Field(default={}, description="Link tokens keyed by the token string value.")
    next_item_number: int = Field(default=1, ge=1, description="Counter for generating sequential item_ids.")
    next_token_number: int = Field(default=1000, ge=1000, description="Counter for generating unique access_token suffixes.")
    next_account_number: int = Field(default=1, ge=1, description="Counter for generating sequential account_ids.")
    next_transaction_number: int = Field(default=1, ge=1, description="Counter for generating sequential transaction_ids.")
    # Sync tracking
    sync_versions: Dict[str, int] = Field(default={}, description="Current sync version number per access_token.")
    sync_cursors: Dict[str, str] = Field(default={}, description="Last returned sync cursor per access_token.")
    pending_changes: Dict[str, List[Dict[str, object]]] = Field(default={}, description="Pending transaction changes (added, modified, removed) per access_token for incremental sync.")
    removed_transactions: Dict[str, List[str]] = Field(default={}, description="Transaction IDs that have been removed, per access_token.")


DATABASE_SCHEMA = [
    Item,
    AccountBalance,
    Account,
    Transaction,
    ACHNumber,
    EFTNumber,
    InternationalNumber,
    BacsNumber,
    AuthNumbers,
    IdentityOwner,
    LinkToken,
    PlaidFinancialDataAggregationScenario,
]


# =============================================================================
# Environment Class
# =============================================================================

class PlaidFinancialDataAggregation:
    """Financial data aggregation platform for linking bank accounts and retrieving
    account data, transactions, balances, auth numbers, and identity information."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = PlaidFinancialDataAggregationScenario(**config)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _generate_token(self, prefix: str = "access-sandbox") -> str:
        """Generate a unique access token string."""
        num = self.config.next_token_number
        self.config.next_token_number += 1
        return f"{prefix}-{num:x}-{num*7:x}"

    def _generate_item_id(self) -> str:
        """Generate a Plaid-style item ID string."""
        num = self.config.next_item_number
        self.config.next_item_number += 1
        chars = string.ascii_letters + string.digits
        suffix = "".join(random.choices(chars, k=12))
        return f"BxBXxLj1m4HMXBm9WZZmCw{num}{suffix}"

    def _generate_account_id(self) -> str:
        """Generate a Plaid-style account ID string."""
        num = self.config.next_account_number
        self.config.next_account_number += 1
        chars = string.ascii_letters + string.digits
        suffix = "".join(random.choices(chars, k=10))
        return f"BxBXxLj1m4HMXBm9WZZmCw{num}{suffix}"

    def _generate_transaction_id(self) -> str:
        """Generate a Plaid-style transaction ID string."""
        num = self.config.next_transaction_number
        self.config.next_transaction_number += 1
        chars = string.ascii_letters + string.digits
        suffix = "".join(random.choices(chars, k=8))
        return f"tx_{num}{suffix}"

    def _get_item_by_token(self, access_token: str) -> Item:
        """Retrieve an Item by access_token; raises KeyError if not found."""
        if access_token not in self.config.items_by_token:
            raise ValueError(f"Item not found for access_token: {access_token}")
        return self.config.items_by_token[access_token]

    def _get_accounts_for_item(self, access_token: str) -> List[Account]:
        """Return all accounts belonging to an Item."""
        return [
            acc for acc_id, acc in self.config.accounts.items()
            if self.config.account_to_item.get(acc_id) == access_token
        ]

    def _get_transactions_for_account(self, account_id: str) -> List[Transaction]:
        """Return all transactions belonging to an account."""
        return [
            tx for tx_id, tx in self.config.transactions.items()
            if self.config.transaction_to_account.get(tx_id) == account_id
        ]

    def _record_change(self, access_token: str, change: Dict[str, object]) -> None:
        """Record a transaction change for incremental sync."""
        if access_token not in self.config.pending_changes:
            self.config.pending_changes[access_token] = []
        self.config.pending_changes[access_token].append(change)
        # Bump the sync version
        if access_token not in self.config.sync_versions:
            self.config.sync_versions[access_token] = 0
        self.config.sync_versions[access_token] += 1

    def _create_default_accounts(self, access_token: str) -> List[Account]:
        """Create default sandbox accounts for a newly created Item."""
        checking_id = self._generate_account_id()
        savings_id = self._generate_account_id()
        credit_id = self._generate_account_id()

        checking = Account(
            account_id=checking_id,
            name="Plaid Checking",
            official_name="Plaid Interest Checking",
            type="depository",
            subtype="checking",
            mask="0000",
            balances=AccountBalance(available=1100.0, current=1100.0, iso_currency_code="USD"),
        )
        savings = Account(
            account_id=savings_id,
            name="Plaid Saving",
            official_name="Plaid Platinum Savings",
            type="depository",
            subtype="savings",
            mask="1111",
            balances=AccountBalance(available=12000.0, current=12000.0, iso_currency_code="USD"),
        )
        credit = Account(
            account_id=credit_id,
            name="Plaid Credit Card",
            official_name="Plaid Credit Card Platinum",
            type="credit",
            subtype="credit card",
            mask="2222",
            balances=AccountBalance(available=None, current=210.0, limit=2000.0, iso_currency_code="USD"),
        )

        for acc in (checking, savings, credit):
            self.config.accounts[acc.account_id] = acc
            self.config.account_to_item[acc.account_id] = access_token

        # Create default auth numbers for depository accounts
        checking_auth = AuthNumbers(
            ach=[
                ACHNumber(
                    account_id=checking_id,
                    account="1122334455",
                    routing="011401533",
                    wire_routing="011401533",
                    is_tokenized_account_number=False,
                )
            ]
        )
        savings_auth = AuthNumbers(
            ach=[
                ACHNumber(
                    account_id=savings_id,
                    account="9988776655",
                    routing="011401533",
                    wire_routing="011401533",
                    is_tokenized_account_number=False,
                )
            ]
        )
        self.config.auth_numbers[checking_id] = checking_auth
        self.config.auth_numbers[savings_id] = savings_auth

        return [checking, savings, credit]

    def _create_default_transactions(self, access_token: str, days_requested: int) -> List[Transaction]:
        """Generate a set of sample transactions for the Item's accounts."""
        accounts = self._get_accounts_for_item(access_token)
        created_txns = []
        # Use only the checking account for default transactions
        checking = None
        for acc in accounts:
            if acc.subtype == "checking":
                checking = acc
                break
        if checking is None and accounts:
            checking = accounts[0]

        if checking is None:
            return []

        base_date = datetime.strptime("2024-06-15", "%Y-%m-%d")
        merchants = [
            ("Uber", "Uber", 12.50, "online"),
            ("McDonald's", "McDonald's", 8.75, "in store"),
            ("Amazon", "Amazon", 45.20, "online"),
            ("Starbucks", "Starbucks", 5.50, "in store"),
            ("Shell Oil", "Shell", 42.00, "in store"),
            ("Netflix", "Netflix", 15.99, "online"),
            ("Whole Foods", "Whole Foods", 87.30, "in store"),
            ("Spotify", "Spotify", 9.99, "online"),
            ("Walgreens", "Walgreens", 23.45, "in store"),
            ("Target", "Target", 62.10, "in store"),
        ]

        for i in range(min(days_requested, 90)):
            offset = days_requested - i - 1
            txn_date = (base_date - timedelta(days=offset)).strftime("%Y-%m-%d")
            merchant = merchants[i % len(merchants)]
            name, merchant_name, amount, channel = merchant
            # Slightly vary amounts
            amount_varied = round(amount * (0.9 + 0.2 * random.random()), 2)
            txn_id = self._generate_transaction_id()

            txn = Transaction(
                transaction_id=txn_id,
                account_id=checking.account_id,
                amount=amount_varied,
                iso_currency_code="USD",
                date=txn_date,
                name=name,
                merchant_name=merchant_name,
                pending=False,
                payment_channel=channel,
            )
            self.config.transactions[txn_id] = txn
            self.config.transaction_to_account[txn_id] = checking.account_id
            created_txns.append(txn)

        # Also add a few income transactions (negative amounts)
        income_dates = [
            (base_date - timedelta(days=days_requested - 1)).strftime("%Y-%m-%d"),
            (base_date - timedelta(days=days_requested // 2)).strftime("%Y-%m-%d"),
        ]
        for idate in income_dates:
            txn_id = self._generate_transaction_id()
            txn = Transaction(
                transaction_id=txn_id,
                account_id=checking.account_id,
                amount=-2000.00,
                iso_currency_code="USD",
                date=idate,
                name="DIRECT DEP PAYROLL",
                merchant_name=None,
                pending=False,
                payment_channel="other",
            )
            self.config.transactions[txn_id] = txn
            self.config.transaction_to_account[txn_id] = checking.account_id
            created_txns.append(txn)

        # Track initial sync version
        if access_token not in self.config.sync_versions:
            self.config.sync_versions[access_token] = 0
        self.config.sync_versions[access_token] = len(created_txns)

        return created_txns

    def _default_owners(self) -> List[Dict[str, object]]:
        """Return default identity owner data for sandbox."""
        return [
            {
                "names": ["Alberta Bobson Charles"],
                "phone_numbers": [
                    {"data": "1112223333", "primary": True, "type": "home"},
                ],
                "emails": [
                    {"data": "alberta@example.com", "primary": True, "type": "primary"},
                ],
                "addresses": [
                    {
                        "data": {
                            "city": "Malakoff",
                            "region": "TX",
                            "street": "123 Main St",
                            "postal_code": "75148",
                            "country": "US",
                        },
                        "primary": True,
                    }
                ],
            }
        ]

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def item_create(
        self,
        institution_id: str = "ins_109508",
        initial_products: List[str] = None,
        username: str = "user_good",
        password: str = "pass_good",
        transactions_days_requested: int = 90,
    ) -> dict:
        """Creates a new Item in sandbox by generating a public_token and exchanging it for an access_token.

        Args:
            institution_id: Sandbox institution ID.
            initial_products: Products to enable for this Item.
            username: Sandbox test username.
            password: Sandbox test password.
            transactions_days_requested: Days of transaction history (1-730).

        Returns:
            Dictionary with access_token, item_id, institution_id, and institution_name.
        """
        if initial_products is None:
            initial_products = ["transactions", "auth", "identity"]

        access_token = self._generate_token()
        item_id = self._generate_item_id()

        # Determine institution name from a lookup map
        institution_names = {
            "ins_109508": "First Platypus Bank",
            "ins_109509": "Second Platypus Bank",
            "ins_10": "Chase",
            "ins_12": "Wells Fargo",
            "ins_56": "Bank of America",
        }
        institution_name = institution_names.get(institution_id, "Unknown Bank")

        # Create the Item
        item = Item(
            item_id=item_id,
            access_token=access_token,
            institution_id=institution_id,
            institution_name=institution_name,
            billed_products=list(initial_products),
            available_products=[],
            products=list(initial_products),
            update_type="background",
            webhook=None,
            error=None,
            created_at=self.config.current_time,
            consent_expiration_time=None,
        )

        self.config.items_by_token[access_token] = item
        self.config.items_by_id[item_id] = access_token
        self.config.sync_versions[access_token] = 0
        self.config.sync_cursors[access_token] = ""
        self.config.pending_changes[access_token] = []
        self.config.removed_transactions[access_token] = []

        # Create sandbox accounts
        accounts = self._create_default_accounts(access_token)

        # Create sample transactions if requested
        if "transactions" in initial_products and transactions_days_requested > 0:
            self._create_default_transactions(access_token, transactions_days_requested)

        return {
            "access_token": access_token,
            "item_id": item_id,
            "institution_id": institution_id,
            "institution_name": institution_name,
        }

    @tool
    def item_get(self, access_token: str) -> dict:
        """Retrieves details about an Item including products, status, and error state.

        Args:
            access_token: Access token of the Item.

        Returns:
            Dictionary containing the full Item object and a status object.
        """
        item = self._get_item_by_token(access_token)
        status = {
            "transactions": {
                "last_failed_update": None,
                "last_successful_update": self.config.current_time,
            },
            "investments": None,
            "last_webhook": None,
        }

        return {
            "item": item.model_dump(),
            "status": status,
            "request_id": f"req_{random.randint(100000, 999999)}",
        }

    @tool
    def item_remove(
        self,
        access_token: str,
        reason: Optional[str] = None,
        reason_note: Optional[str] = None,
    ) -> dict:
        """Removes an Item, invalidating the access_token permanently.

        Args:
            access_token: Access token to invalidate.
            reason: Removal reason: FRAUD_FIRST_PARTY, FRAUD_FALSE_IDENTITY, FRAUD_ABUSE, FRAUD_OTHER, CONNECTION_IS_NON_FUNCTIONAL, OTHER.
            reason_note: Additional context (max 512 chars).

        Returns:
            Dictionary with request_id.
        """
        if access_token not in self.config.items_by_token:
            raise ValueError(f"Item not found: {access_token}")

        item = self.config.items_by_token[access_token]
        item_id = item.item_id

        # Remove all associated data
        accounts = self._get_accounts_for_item(access_token)
        for acc in accounts:
            acc_id = acc.account_id
            # Remove transactions for this account
            txn_ids_to_remove = [
                t_id for t_id, a_id in self.config.transaction_to_account.items()
                if a_id == acc_id
            ]
            for t_id in txn_ids_to_remove:
                del self.config.transactions[t_id]
                del self.config.transaction_to_account[t_id]
            # Remove auth numbers
            if acc_id in self.config.auth_numbers:
                del self.config.auth_numbers[acc_id]
            # Remove account
            del self.config.accounts[acc_id]
            del self.config.account_to_item[acc_id]

        # Remove the Item itself
        del self.config.items_by_token[access_token]
        if item_id in self.config.items_by_id:
            del self.config.items_by_id[item_id]

        # Clean up sync tracking
        self.config.sync_versions.pop(access_token, None)
        self.config.sync_cursors.pop(access_token, None)
        self.config.pending_changes.pop(access_token, None)
        self.config.removed_transactions.pop(access_token, None)

        return {
            "request_id": f"req_{random.randint(100000, 999999)}",
        }

    @tool
    def item_rotate_access_token(self, access_token: str) -> dict:
        """Invalidates the current access_token and returns a new one.

        Args:
            access_token: Current access token.

        Returns:
            Dictionary with new_access_token and request_id.
        """
        item = self._get_item_by_token(access_token)
        old_token = access_token
        new_token = self._generate_token()

        # Update the Item record
        item.access_token = new_token
        self.config.items_by_token[new_token] = item
        self.config.items_by_id[item.item_id] = new_token
        del self.config.items_by_token[old_token]

        # Update account_to_item mappings
        for acc_id, item_token in list(self.config.account_to_item.items()):
            if item_token == old_token:
                self.config.account_to_item[acc_id] = new_token

        # Migrate sync tracking data
        for key in ("sync_versions", "sync_cursors", "pending_changes", "removed_transactions"):
            storage = getattr(self.config, key, {})
            if old_token in storage:
                storage[new_token] = storage[old_token]
                del storage[old_token]

        return {
            "new_access_token": new_token,
            "request_id": f"req_{random.randint(100000, 999999)}",
        }

    @tool
    def item_list(self, limit: int = 25, starting_after: Optional[str] = None) -> dict:
        """Lists all Items with pagination.

        Args:
            limit: Max records (1-100).
            starting_after: Cursor for pagination (item_id).

        Returns:
            Dictionary with items array, total_count, and request_id.
        """
        all_item_ids = list(self.config.items_by_id.keys())
        # Apply starting_after cursor
        if starting_after:
            try:
                idx = all_item_ids.index(starting_after)
                all_item_ids = all_item_ids[idx + 1:]
            except ValueError:
                pass

        page = all_item_ids[:limit]
        items = []
        for iid in page:
            token = self.config.items_by_id.get(iid)
            if token and token in self.config.items_by_token:
                items.append(self.config.items_by_token[token].model_dump())

        return {
            "items": items,
            "total_count": len(self.config.items_by_id),
            "request_id": f"req_{random.randint(100000, 999999)}",
        }

    @tool
    def accounts_get(
        self,
        access_token: str,
        account_ids: Optional[List[str]] = None,
    ) -> dict:
        """Retrieves accounts for an Item with cached balances.

        Args:
            access_token: Item access token.
            account_ids: Filter to specific accounts (optional).

        Returns:
            Dictionary with accounts array, item object, and request_id.
        """
        self._get_item_by_token(access_token)  # validate item exists
        all_accounts = self._get_accounts_for_item(access_token)

        if account_ids:
            id_set = set(account_ids)
            all_accounts = [a for a in all_accounts if a.account_id in id_set]

        return {
            "accounts": [a.model_dump() for a in all_accounts],
            "item": self.config.items_by_token[access_token].model_dump(),
            "request_id": f"req_{random.randint(100000, 999999)}",
        }

    @tool
    def auth_get(
        self,
        access_token: str,
        account_ids: Optional[List[str]] = None,
    ) -> dict:
        """Retrieves bank account and routing numbers for ACH transfers.

        Args:
            access_token: Item access token.
            account_ids: Filter to specific accounts (optional).

        Returns:
            Dictionary with accounts array, numbers (ach, eft, international, bacs),
            item object, and request_id.
        """
        self._get_item_by_token(access_token)
        all_accounts = self._get_accounts_for_item(access_token)

        if account_ids:
            id_set = set(account_ids)
            all_accounts = [a for a in all_accounts if a.account_id in id_set]

        # Collect auth numbers from state
        combined = AuthNumbers()
        for acc in all_accounts:
            aid = acc.account_id
            if aid in self.config.auth_numbers:
                an = self.config.auth_numbers[aid]
                combined.ach.extend(an.ach)
                combined.eft.extend(an.eft)
                combined.international.extend(an.international)
                combined.bacs.extend(an.bacs)

        return {
            "accounts": [a.model_dump() for a in all_accounts],
            "numbers": combined.model_dump(),
            "item": self.config.items_by_token[access_token].model_dump(),
            "request_id": f"req_{random.randint(100000, 999999)}",
        }

    @tool
    def transactions_sync(
        self,
        access_token: str,
        cursor: Optional[str] = None,
        count: int = 100,
        include_original_description: bool = False,
        days_requested: int = 90,
    ) -> dict:
        """Retrieves incremental transaction updates since the last sync.

        Args:
            access_token: Item access token.
            cursor: Cursor from previous sync for incremental updates; null for first call.
            count: Number of updates to fetch (1-500).
            include_original_description: Include raw transaction description from institution.
            days_requested: Days of history to request on first sync (1-730).

        Returns:
            Dictionary with added, modified, removed transactions, accounts,
            next_cursor, has_more, and request_id.
        """
        self._get_item_by_token(access_token)

        # Determine the current sync version
        current_version = self.config.sync_versions.get(access_token, 0)

        if cursor is None:
            # First sync: return all existing transactions
            accounts = self._get_accounts_for_item(access_token)
            all_txns = []
            for acc in accounts:
                all_txns.extend(self._get_transactions_for_account(acc.account_id))

            # If no transactions exist yet and days_requested > 0, create defaults
            if not all_txns and days_requested > 0:
                self._create_default_transactions(access_token, days_requested)
                accounts = self._get_accounts_for_item(access_token)
                all_txns = []
                for acc in accounts:
                    all_txns.extend(self._get_transactions_for_account(acc.account_id))

            added = [tx.model_dump() for tx in all_txns]
            modified = []
            removed = []

            # Set cursor to current time + version
            next_cursor = f"sync_{current_version}_{self.config.current_time}"
            self.config.sync_cursors[access_token] = next_cursor

            return {
                "added": added[:count],
                "modified": modified,
                "removed": removed,
                "accounts": [a.model_dump() for a in accounts],
                "next_cursor": next_cursor,
                "has_more": len(added) > count,
                "request_id": f"req_{random.randint(100000, 999999)}",
            }
        else:
            # Incremental sync: return pending changes
            pending = self.config.pending_changes.get(access_token, [])
            changes = pending[:count]

            added = [c["transaction"] for c in changes if c["action"] == "added"]
            modified = [c["transaction"] for c in changes if c["action"] == "modified"]
            removed = [c["transaction_id"] for c in changes if c["action"] == "removed"]

            # Also include any removed transaction IDs stored separately
            removed.extend(self.config.removed_transactions.get(access_token, []))
            self.config.removed_transactions[access_token] = []

            # Remove consumed changes
            remaining = pending[count:]
            self.config.pending_changes[access_token] = remaining

            # Generate new cursor
            new_version = self.config.sync_versions.get(access_token, 0)
            next_cursor = f"sync_{new_version}_{self.config.current_time}"
            self.config.sync_cursors[access_token] = next_cursor

            accounts = self._get_accounts_for_item(access_token)

            return {
                "added": added,
                "modified": modified,
                "removed": removed,
                "accounts": [a.model_dump() for a in accounts],
                "next_cursor": next_cursor,
                "has_more": len(remaining) > 0,
                "request_id": f"req_{random.randint(100000, 999999)}",
            }

    @tool
    def transactions_refresh(self, access_token: str) -> dict:
        """Forces an on-demand refresh of transaction data.

        Args:
            access_token: Item access token.

        Returns:
            Dictionary with request_id.
        """
        self._get_item_by_token(access_token)
        return {
            "request_id": f"req_{random.randint(100000, 999999)}",
        }

    @tool
    def transactions_recurring_get(
        self,
        access_token: str,
        account_ids: Optional[List[str]] = None,
    ) -> dict:
        """Retrieves recurring transaction streams (subscriptions, regular income, etc.).

        Args:
            access_token: Item access token.
            account_ids: Accounts to analyze.

        Returns:
            Dictionary with inflow_streams and outflow_streams arrays.
        """
        self._get_item_by_token(access_token)
        accounts = self._get_accounts_for_item(access_token)
        if account_ids:
            id_set = set(account_ids)
            accounts = [a for a in accounts if a.account_id in id_set]

        all_txns = []
        for acc in accounts:
            all_txns.extend(self._get_transactions_for_account(acc.account_id))

        # Analyze transactions to find recurring patterns
        inflow_streams = []
        outflow_streams = []

        # Look for recurring negative amounts (income) - e.g., payroll
        income_txns = [t for t in all_txns if t.amount < 0 and abs(t.amount) > 100]

        # Look for regular subscription-like transactions
        frequency_map = {}
        for txn in all_txns:
            if txn.amount > 0 and txn.merchant_name:
                key = txn.merchant_name
                if key not in frequency_map:
                    frequency_map[key] = []
                frequency_map[key].append(txn)

        for merchant, txns in frequency_map.items():
            if len(txns) >= 2:
                amount = round(abs(txns[0].amount), 2)
                stream = {
                    "stream_id": f"stream_{merchant.lower().replace(' ', '_')}",
                    "account_id": txns[0].account_id,
                    "category": ["SUBSCRIPTION"],
                    "merchant_name": merchant,
                    "frequency": "WEEKLY" if merchant in ("Uber", "McDonald's", "Starbucks") else "MONTHLY",
                    "average_amount": amount,
                    "average_iso_currency_code": "USD",
                    "first_date": min(t.date for t in txns),
                    "last_date": max(t.date for t in txns),
                    "is_active": True,
                }
                outflow_streams.append(stream)

        # Create inflow streams from income transactions
        if income_txns:
            payroll_txns = [t for t in income_txns if "PAYROLL" in t.name.upper()]
            if payroll_txns:
                inflow_streams.append({
                    "stream_id": "stream_payroll",
                    "account_id": payroll_txns[0].account_id,
                    "category": ["INCOME", "WAGES"],
                    "merchant_name": None,
                    "frequency": "BI_WEEKLY",
                    "average_amount": round(abs(payroll_txns[0].amount), 2),
                    "average_iso_currency_code": "USD",
                    "first_date": min(t.date for t in payroll_txns),
                    "last_date": max(t.date for t in payroll_txns),
                    "is_active": True,
                })

        return {
            "inflow_streams": inflow_streams,
            "outflow_streams": outflow_streams,
            "request_id": f"req_{random.randint(100000, 999999)}",
        }

    @tool
    def identity_get(
        self,
        access_token: str,
        account_ids: Optional[List[str]] = None,
    ) -> dict:
        """Retrieves account holder identity information (name, addresses, phone numbers, emails).

        Args:
            access_token: Item access token.
            account_ids: Filter to specific accounts (optional).

        Returns:
            Dictionary with accounts (including owners), item, and request_id.
        """
        self._get_item_by_token(access_token)
        all_accounts = self._get_accounts_for_item(access_token)

        if account_ids:
            id_set = set(account_ids)
            all_accounts = [a for a in all_accounts if a.account_id in id_set]

        # Attach default owner data to each account
        owners = self._default_owners()
        account_dicts = []
        for acc in all_accounts:
            acc_data = acc.model_dump()
            acc_data["owners"] = owners
            account_dicts.append(acc_data)

        return {
            "accounts": account_dicts,
            "item": self.config.items_by_token[access_token].model_dump(),
            "request_id": f"req_{random.randint(100000, 999999)}",
        }

    @tool
    def sandbox_transactions_create(
        self,
        access_token: str,
        transactions: List[Dict[str, object]],
    ) -> dict:
        """Creates custom transactions for testing in sandbox.

        Args:
            access_token: Item access token.
            transactions: Array of transaction dicts with account_id, amount, date, name,
                         and optional fields.

        Returns:
            Dictionary with array of created transactions and request_id.
        """
        self._get_item_by_token(access_token)
        created = []

        for tx_data in transactions:
            txn_id = self._generate_transaction_id()
            account_id = str(tx_data.get("account_id", ""))
            if account_id not in self.config.accounts:
                raise ValueError(f"Account not found: {account_id}")
            if self.config.account_to_item.get(account_id) != access_token:
                raise ValueError(f"Account {account_id} does not belong to this Item")

            # Helper to get optional string value from dict
            def _opt_str(key: str) -> Optional[str]:
                val = tx_data.get(key)
                return str(val) if val is not None else None

            # Helper to get optional dict value
            def _opt_dict(key: str) -> Optional[Dict[str, object]]:
                val = tx_data.get(key)
                return dict(val) if isinstance(val, dict) else None

            # Helper to get optional bool
            def _opt_bool(key: str, default: bool = False) -> bool:
                val = tx_data.get(key, default)
                return bool(val) if isinstance(val, (bool, int)) else default

            # Helper to get list of dicts
            def _opt_list_of_dicts(key: str) -> List[Dict[str, object]]:
                val = tx_data.get(key, [])
                if isinstance(val, list):
                    return [dict(item) for item in val if isinstance(item, dict)]
                return []

            txn = Transaction(
                transaction_id=txn_id,
                account_id=account_id,
                amount=float(tx_data.get("amount", 0.0)),
                iso_currency_code=str(tx_data.get("iso_currency_code", "USD")),
                unofficial_currency_code=_opt_str("unofficial_currency_code"),
                date=str(tx_data.get("date", "2024-01-01")),
                authorized_date=_opt_str("authorized_date"),
                name=str(tx_data.get("name", "")),
                merchant_name=_opt_str("merchant_name"),
                original_description=_opt_str("original_description"),
                pending=_opt_bool("pending"),
                pending_transaction_id=_opt_str("pending_transaction_id"),
                payment_channel=str(tx_data.get("payment_channel", "other")),
                personal_finance_category=_opt_dict("personal_finance_category"),
                location=_opt_dict("location"),
                payment_meta=_opt_dict("payment_meta"),
                check_number=_opt_str("check_number"),
                logo_url=_opt_str("logo_url"),
                website=_opt_str("website"),
                personal_finance_category_icon_url=_opt_str("personal_finance_category_icon_url"),
                counterparties=_opt_list_of_dicts("counterparties"),
                transaction_type=str(tx_data.get("transaction_type", "place")),
                transaction_code=_opt_str("transaction_code"),
            )

            self.config.transactions[txn_id] = txn
            self.config.transaction_to_account[txn_id] = account_id

            # Record change for sync
            self._record_change(access_token, {
                "action": "added",
                "transaction": txn.model_dump(),
            })

            created.append(txn.model_dump())

        return {
            "transactions": created,
            "request_id": f"req_{random.randint(100000, 999999)}",
        }

    @tool
    def sandbox_item_reset_login(self, access_token: str) -> dict:
        """Forces an Item into ITEM_LOGIN_REQUIRED error state for testing update mode.

        Args:
            access_token: Item access token.

        Returns:
            Dictionary with request_id.
        """
        item = self._get_item_by_token(access_token)
        item.error = {
            "error_type": "ITEM_ERROR",
            "error_code": "ITEM_LOGIN_REQUIRED",
            "error_message": "The login details of this Item have changed and an update is required.",
        }
        item.update_type = "user_present_required"
        self.config.items_by_token[access_token] = item

        return {
            "request_id": f"req_{random.randint(100000, 999999)}",
        }

    @tool
    def sandbox_item_set_verification_status(
        self,
        access_token: str,
        account_id: str,
        verification_status: str,
    ) -> dict:
        """Sets the micro-deposit verification status for an Item (Auth testing).

        Args:
            access_token: Item access token.
            account_id: Account to set status on.
            verification_status: One of: automatically_verified, verification_expired,
                                verification_failed.

        Returns:
            Dictionary with request_id.
        """
        self._get_item_by_token(access_token)
        if account_id not in self.config.accounts:
            raise ValueError(f"Account not found: {account_id}")
        if self.config.account_to_item.get(account_id) != access_token:
            raise ValueError(f"Account {account_id} does not belong to this Item")

        valid_statuses = {"automatically_verified", "verification_expired", "verification_failed"}
        if verification_status not in valid_statuses:
            raise ValueError(
                f"Invalid verification_status '{verification_status}'. "
                f"Must be one of: {', '.join(sorted(valid_statuses))}."
            )

        account = self.config.accounts[account_id]
        account.verification_status = verification_status
        self.config.accounts[account_id] = account

        return {
            "request_id": f"req_{random.randint(100000, 999999)}",
        }


TOOL_CLASS = PlaidFinancialDataAggregation
