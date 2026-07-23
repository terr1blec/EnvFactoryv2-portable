"""
Plaid Financial Data Aggregation Environment

A financial data aggregation environment for linking bank accounts and
retrieving standardized financial data including accounts, balances,
transactions, auth numbers, and identity information.
"""
from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any
import copy
import datetime

from src.utils.decorator import tool

# ============================================================
# DATABASE SCHEMA — Pydantic v2 Models
# ============================================================


class AccountBalance(BaseModel):
    """Balance information nested within an Account."""
    available: Optional[float] = Field(default=None, description="Funds available to withdraw. Null if not calculated.")
    current: Optional[float] = Field(default=None, description="Total funds in or owed by account. Null if not calculated.")
    limit: Optional[float] = Field(default=None, description="Credit limit (credit) or overdraft limit (depository).")
    iso_currency_code: Optional[str] = Field(default=None, description="ISO 4217 currency code, e.g. 'USD'.")
    unofficial_currency_code: Optional[str] = Field(default=None, description="Non-ISO currency e.g. 'BTC'.")
    last_updated_datetime: Optional[str] = Field(default=None, description="ISO 8601 datetime of last update.")


class Account(BaseModel):
    """A financial account (checking, savings, credit card, etc.) belonging to an Item."""
    account_id: str = Field(..., description="Plaid unique identifier for the account, persistent.")
    name: str = Field(..., description="Account name assigned by user or institution.")
    official_name: Optional[str] = Field(default=None, description="Official name from financial institution.")
    type: str = Field(..., description="High-level type: depository, credit, loan, investment, other.")
    subtype: str = Field(..., description="Specific subtype: checking, savings, credit card, mortgage, etc.")
    mask: Optional[str] = Field(default=None, description="Last 2-4 alphanumeric chars of account number.")
    persistent_account_id: Optional[str] = Field(default=None, description="Cross-Item persistent ID (TAN institutions only).")
    verification_status: Optional[str] = Field(default=None, description="Auth verification status enum.")
    balances: AccountBalance = Field(default=AccountBalance(), description="Account balance information.")


class Item(BaseModel):
    """A user's login connection to a financial institution. Owns accounts and transactions."""
    item_id: str = Field(..., description="Plaid unique identifier for the Item.")
    access_token: str = Field(..., description="Permanent token for authenticating requests.")
    institution_id: str = Field(..., description="Plaid institution ID (e.g. 'ins_109508').")
    institution_name: str = Field(..., description="Human-readable institution name.")
    billed_products: List[str] = Field(default=[], description="Products billed for this Item.")
    available_products: List[str] = Field(default=[], description="Products available but not yet billed.")
    products: List[str] = Field(default=[], description="Combined products enabled for this Item.")
    update_type: str = Field(default="background", description="'background' or 'user_present_required'.")
    webhook: Optional[str] = Field(default=None, description="Webhook URL for event notifications.")
    error: Optional[dict] = Field(default=None, description="Current error state. Null if healthy.")
    created_at: str = Field(..., description="ISO 8601 datetime of Item creation.")
    consent_expiration_time: Optional[str] = Field(default=None, description="ISO 8601 consent expiration (EU/UK only).")


class Transaction(BaseModel):
    """A single financial transaction (purchase, deposit, transfer) within an account."""
    transaction_id: str = Field(..., description="Plaid unique identifier.")
    account_id: str = Field(..., description="ID of the account this transaction belongs to.")
    amount: float = Field(..., description="Settled value: positive = money out, negative = money in.")
    iso_currency_code: Optional[str] = Field(default=None, description="ISO 4217 currency code.")
    unofficial_currency_code: Optional[str] = Field(default=None, description="Non-ISO currency code.")
    date: str = Field(..., description="Posted date in YYYY-MM-DD format.")
    authorized_date: Optional[str] = Field(default=None, description="Authorization date YYYY-MM-DD.")
    name: str = Field(..., description="Merchant name or transaction description.")
    merchant_name: Optional[str] = Field(default=None, description="Enriched merchant name.")
    original_description: Optional[str] = Field(default=None, description="Raw description from institution (opt-in).")
    pending: bool = Field(default=False, description="Whether transaction is pending/unsettled.")
    pending_transaction_id: Optional[str] = Field(default=None, description="Links pending to posted transaction.")
    payment_channel: str = Field(default="other", description="'online', 'in store', or 'other'.")
    personal_finance_category: Optional[dict] = Field(default=None, description="ML-enriched category: primary, detailed, confidence_level.")
    location: Optional[dict] = Field(default=None, description="Address details: address, city, region, postal_code, country, lat, lon.")
    payment_meta: Optional[dict] = Field(default=None, description="Reference number, payee, payer, payment processor.")
    check_number: Optional[str] = Field(default=None, description="Check number for check transactions.")
    logo_url: Optional[str] = Field(default=None, description="100x100 PNG merchant logo URL.")
    website: Optional[str] = Field(default=None, description="Merchant website.")
    personal_finance_category_icon_url: Optional[str] = Field(default=None, description="100x100 PNG category icon URL.")
    counterparties: List[dict] = Field(default=[], description="Extracted merchant/financial institution entities.")
    transaction_type: Optional[str] = Field(default=None, description="Deprecated: digital, place, special, unresolved.")
    transaction_code: Optional[str] = Field(default=None, description="EU/international: adjustment, atm, bank charge, etc.")


class LinkToken(BaseModel):
    """A temporary token used to initialize a Plaid Link session."""
    link_token: str = Field(..., description="Temporary token for Plaid Link. Prefix 'link-sandbox-'.")
    expiration: str = Field(..., description="ISO 8601 datetime of expiration (4 hours).")
    link_token_id: str = Field(..., description="Permanent ID of the link token.")


class PlaidState(BaseModel):
    """Top-level state model holding the complete Plaid environment state.

    Every field has a default so an empty dict yields a valid state.
    """
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current time as ISO-8601 string.")

    # Items indexed by item_id, and a token lookup table
    items: Dict[str, Item] = Field(default={}, description="Items keyed by item_id.")
    token_to_item: Dict[str, str] = Field(default={}, description="access_token -> item_id lookup.")
    removed_tokens: List[str] = Field(default=[], description="Tokens that have been removed or rotated away.")

    # Accounts per item
    item_accounts: Dict[str, Dict[str, Account]] = Field(default={}, description="item_id -> {account_id: Account}")

    # Transaction data per item (with internal version for cursor-based sync)
    item_transactions: Dict[str, List[dict]] = Field(default={}, description="item_id -> list of txn dicts with '_version'.")
    item_txn_version: Dict[str, int] = Field(default={}, description="item_id -> current version counter.")
    item_removed_txns: Dict[str, List[dict]] = Field(default={}, description="item_id -> list of {transaction_id, _version}.")

    # Transaction sync pagination tracking
    item_pagination_active: Dict[str, bool] = Field(default={}, description="item_id -> True if mid-pagination.")
    item_pagination_start_ver: Dict[str, int] = Field(default={}, description="item_id -> version when pagination started.")
    item_mutation_flag: Dict[str, bool] = Field(default={}, description="item_id -> True if mutation during pagination.")

    # Identity data per item per account
    item_identity: Dict[str, Dict[str, dict]] = Field(default={}, description="item_id -> {account_id: owner_dict}.")

    # Auth verification status overrides (account_id -> status)
    item_verification_status: Dict[str, Dict[str, str]] = Field(default={}, description="item_id -> {account_id: verification_status}.")

    # Counters for deterministic ID generation
    next_item_counter: int = Field(default=1, ge=1, description="Counter for item_id generation.")
    next_transaction_counter: int = Field(default=1, ge=1, description="Counter for transaction_id generation.")
    next_link_token_counter: int = Field(default=1, ge=1, description="Counter for link_token_id generation.")
    next_request_counter: int = Field(default=1, ge=1, description="Counter for request_id generation.")


# ============================================================
# Reference Data
# ============================================================

SANDBOX_INSTITUTIONS = {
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
}

# Default account IDs from Plaid sandbox reference data
DEFAULT_CHECKING_ID = "vzeNDwK7KQIm4yEog683uElbp9GRLEFXGK98D"
DEFAULT_SAVING_ID = "3gE5gnRzNyfXpBK5wEEKcymJ5albGVUqg77gr"
DEFAULT_CREDIT_ID = "eXmpl6KtR9qMzXpBzN5ETomp4rLx93Z75boX"

# ACH routing for First Platypus Bank
DEFAULT_ACH_ROUTING = "011401533"


def _build_default_accounts():
    """Build the three standard sandbox accounts for First Platypus Bank."""
    return {
        DEFAULT_CHECKING_ID: Account(
            account_id=DEFAULT_CHECKING_ID,
            name="Plaid Checking",
            official_name="Plaid Checking",
            type="depository",
            subtype="checking",
            mask="9606",
            balances=AccountBalance(
                available=100.0,
                current=110.0,
                iso_currency_code="USD",
            ),
        ),
        DEFAULT_SAVING_ID: Account(
            account_id=DEFAULT_SAVING_ID,
            name="Plaid Saving",
            official_name="Plaid Saving",
            type="depository",
            subtype="savings",
            mask="1111",
            balances=AccountBalance(
                available=200.0,
                current=210.0,
                iso_currency_code="USD",
            ),
        ),
        DEFAULT_CREDIT_ID: Account(
            account_id=DEFAULT_CREDIT_ID,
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
        ),
    }


def _build_default_identity():
    """Return default identity data (names, phones, emails, addresses)."""
    return {
        "names": ["John A. Doe"],
        "phone_numbers": [
            {"data": "+1 555-123-4567", "primary": True, "type": "mobile"},
        ],
        "emails": [
            {"data": "john.doe@example.com", "primary": True, "type": "primary"},
        ],
        "addresses": [
            {
                "data": {
                    "city": "New York",
                    "region": "NY",
                    "street": "123 Main St",
                    "postal_code": "10001",
                    "country": "US",
                },
                "primary": True,
            },
        ],
    }


def _ach_number_for(account_id, mask, is_verified=False):
    """Return an ACH number dict for a depository account, or None.

    If the account is verified (via sandbox_item_set_verification_status),
    generate synthetic ACH numbers even for non-depository accounts.
    """
    mapping = {
        DEFAULT_CHECKING_ID: {
            "account_id": DEFAULT_CHECKING_ID,
            "account": "9900009606",
            "routing": DEFAULT_ACH_ROUTING,
            "wire_routing": DEFAULT_ACH_ROUTING,
            "is_tokenized_account_number": False,
        },
        DEFAULT_SAVING_ID: {
            "account_id": DEFAULT_SAVING_ID,
            "account": "9900001111",
            "routing": DEFAULT_ACH_ROUTING,
            "wire_routing": DEFAULT_ACH_ROUTING,
            "is_tokenized_account_number": False,
        },
    }

    # Check predefined mapping first
    if account_id in mapping:
        return mapping[account_id]

    # For verified accounts (non-depository like credit cards), generate synthetic ACH numbers
    if is_verified:
        suffix = (mask or "0000")[:4]
        return {
            "account_id": account_id,
            "account": f"9900{suffix}",
            "routing": DEFAULT_ACH_ROUTING,
            "wire_routing": DEFAULT_ACH_ROUTING,
            "is_tokenized_account_number": False,
        }

    return None


# ============================================================
# Environment Class
# ============================================================


class PlaidFinancialDataAggregation:
    """Plaid Financial Data Aggregation environment.

    Provides tools for linking bank accounts, retrieving accounts/balances,
    transactions, auth numbers, and identity information. Sandbox-only.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = PlaidState(**config)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _resolve_item(self, access_token: str) -> str:
        """Resolve an access_token to an item_id, or raise a descriptive error dict.

        Returns the item_id on success.
        Raises a dict (to be returned as the error response) on failure.
        """
        if access_token in self.config.removed_tokens:
            raise _error("ITEM_NOT_FOUND", "ITEM_NOT_FOUND",
                         "The access token is no longer valid (removed or rotated).")
        item_id = self.config.token_to_item.get(access_token)
        if item_id is None:
            raise _error("ITEM_NOT_FOUND", "ITEM_NOT_FOUND",
                         "No Item found for the given access_token.")
        if item_id not in self.config.items:
            raise _error("ITEM_NOT_FOUND", "ITEM_NOT_FOUND",
                         "The Item associated with this token no longer exists.")
        return item_id

    def _require_product(self, item_id: str, product: str) -> None:
        """Check that a product is enabled for an Item; raise error if not."""
        item = self.config.items[item_id]
        if product not in item.products:
            raise _error("PRODUCT_NOT_READY", "PRODUCT_NOT_READY",
                         f"The '{product}' product is not enabled for this Item.")

    def _check_item_error(self, item_id: str) -> None:
        """If the Item has an error set, raise it as a response (blocks product endpoints)."""
        item = self.config.items[item_id]
        if item.error is not None:
            err = item.error
            raise _error(err.get("error_type", "ITEM_LOGIN_REQUIRED"),
                         err.get("error_code", "ITEM_LOGIN_REQUIRED"),
                         err.get("error_message", "The Item requires user interaction."))

    def _current_time_iso(self) -> str:
        """Return current_time, advancing it slightly to simulate time passing."""
        t = self.config.current_time
        # Advance time by 1 second for each call to simulate progression
        try:
            dt = datetime.datetime.fromisoformat(t.replace("Z", "+00:00"))
            dt += datetime.timedelta(seconds=1)
            new_t = dt.strftime("%Y-%m-%dT%H:%M:%SZ")
            self.config.current_time = new_t
        except (ValueError, TypeError):
            pass
        return self.config.current_time

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def item_create(self, institution_id: str = "ins_109508",
                    initial_products: list = None,
                    username: str = "user_good",
                    password: str = "pass_good",
                    transactions_days_requested: int = 90) -> dict:
        """Create a new Sandbox Item, generating a public_token and exchanging it for an access_token.

        Args:
            institution_id: Sandbox institution ID (e.g. 'ins_109508').
            initial_products: Products to enable (e.g. ['transactions', 'auth', 'identity']).
            username: Sandbox test username.
            password: Sandbox test password.
            transactions_days_requested: Days of transaction history (1-730).

        Returns:
            Dict with access_token, item_id, institution_id, institution_name.
        """
        if initial_products is None:
            initial_products = ["transactions", "auth", "identity"]

        # Validate institution_id
        inst_name = SANDBOX_INSTITUTIONS.get(institution_id)
        if inst_name is None:
            raise _error("INVALID_INPUT", "INVALID_INPUT",
                         f"Unknown institution_id: {institution_id}")

        # Generate deterministic IDs
        counter = self.config.next_item_counter
        self.config.next_item_counter += 1

        item_id = f"item_sandbox_{counter}"
        access_token = f"access-sandbox-{item_id}"

        now = self._current_time_iso()

        # Build the Item
        all_products = sorted(set(initial_products))
        item = Item(
            item_id=item_id,
            access_token=access_token,
            institution_id=institution_id,
            institution_name=inst_name,
            billed_products=sorted(set(initial_products)),
            available_products=[],
            products=all_products,
            update_type="background",
            webhook=None,
            error=None,
            created_at=now,
            consent_expiration_time=None,
        )

        self.config.items[item_id] = item
        self.config.token_to_item[access_token] = item_id

        # Build default accounts
        accounts = _build_default_accounts()
        self.config.item_accounts[item_id] = accounts

        # Set up identity for each account
        identity_data = _build_default_identity()
        self.config.item_identity[item_id] = {}
        for acc_id in accounts:
            self.config.item_identity[item_id][acc_id] = copy.deepcopy(identity_data)

        # Initialize transaction tracking
        self.config.item_transactions[item_id] = []
        self.config.item_txn_version[item_id] = 0
        self.config.item_removed_txns[item_id] = []

        return {
            "access_token": access_token,
            "item_id": item_id,
            "institution_id": institution_id,
            "institution_name": inst_name,
        }

    @tool
    def item_get(self, access_token: str) -> dict:
        """Retrieve details about an Item, including its current error state.

        Args:
            access_token: Access token of the Item to retrieve.

        Returns:
            Full Item object fields plus status information.
        """
        item_id = self._resolve_item(access_token)
        item = self.config.items[item_id]

        result = item.model_dump()
        # Add status transactions info
        result["status"] = {
            "transactions": {
                "last_successful_update": item.created_at,
                "last_failed_update": None,
            }
        }
        return result

    @tool
    def item_remove(self, access_token: str,
                    reason: str = None,
                    reason_note: str = None) -> dict:
        """Permanently remove an Item and invalidate its access_token.

        Args:
            access_token: Access token to invalidate.
            reason: Removal reason enum (FRAUD_FIRST_PARTY, etc.).
            reason_note: Additional context (max 512 chars).

        Returns:
            Dict with request_id.
        """
        # Validate the token exists
        item_id = self._resolve_item(access_token)

        # Remove from token lookup
        self.config.removed_tokens.append(access_token)
        del self.config.token_to_item[access_token]
        # Keep the item in items dict so item_get on other tokens for same item still works
        # But the access_token is invalid now

        # Update the item's access_token to indicate removal
        item = self.config.items[item_id]
        # We don't delete the item entirely; just invalidate the token

        req_id = f"req_{self.config.next_request_counter}"
        self.config.next_request_counter += 1
        return {"request_id": req_id}

    @tool
    def item_rotate_access_token(self, access_token: str) -> dict:
        """Invalidate the current access_token and return a new one for the same Item.

        Args:
            access_token: Current access token to rotate.

        Returns:
            Dict with new_access_token and request_id.
        """
        item_id = self._resolve_item(access_token)
        item = self.config.items[item_id]

        # Generate new token
        new_token = f"access-sandbox-{item_id}_rotated_{self.config.next_item_counter}"
        self.config.next_item_counter += 1

        # Invalidate old token
        self.config.removed_tokens.append(access_token)
        del self.config.token_to_item[access_token]

        # Register new token
        self.config.token_to_item[new_token] = item_id
        item.access_token = new_token

        req_id = f"req_{self.config.next_request_counter}"
        self.config.next_request_counter += 1
        return {"new_access_token": new_token, "request_id": req_id}

    @tool
    def item_list(self, limit: int = 25, starting_after: str = None) -> dict:
        """List all Items in the current session with pagination.

        Args:
            limit: Max Items to return (1-100).
            starting_after: item_id cursor for pagination.

        Returns:
            Dict with items list, total_count, request_id.
        """
        # Get all item_ids sorted deterministically
        all_item_ids = sorted(self.config.items.keys())

        # Find starting index
        start_idx = 0
        if starting_after is not None:
            try:
                start_idx = all_item_ids.index(starting_after) + 1
            except ValueError:
                start_idx = len(all_item_ids)

        # Apply limit
        limited_ids = all_item_ids[start_idx: start_idx + limit]

        items_out = []
        for iid in limited_ids:
            item = self.config.items[iid]
            items_out.append(item.model_dump())

        req_id = f"req_{self.config.next_request_counter}"
        self.config.next_request_counter += 1
        return {
            "items": items_out,
            "total_count": len(all_item_ids),
            "request_id": req_id,
        }

    @tool
    def accounts_get(self, access_token: str, account_ids: list = None) -> dict:
        """Retrieve accounts and their cached balances for an Item.

        Args:
            access_token: Item access token.
            account_ids: Optional filter to specific accounts.

        Returns:
            Dict with accounts list, item info, request_id.
        """
        item_id = self._resolve_item(access_token)
        self._check_item_error(item_id)

        accounts_map = self.config.item_accounts.get(item_id, {})
        item = self.config.items[item_id]

        result_accounts = []
        acc_ids = account_ids if account_ids is not None else sorted(accounts_map.keys())

        for acc_id in acc_ids:
            if acc_id in accounts_map:
                acc = accounts_map[acc_id]
                result_accounts.append(acc.model_dump())

        req_id = f"req_{self.config.next_request_counter}"
        self.config.next_request_counter += 1
        return {
            "accounts": result_accounts,
            "item": {
                "item_id": item.item_id,
                "institution_id": item.institution_id,
                "institution_name": item.institution_name,
            },
            "request_id": req_id,
        }

    @tool
    def auth_get(self, access_token: str, account_ids: list = None) -> dict:
        """Retrieve bank account identification numbers (ACH routing/account, etc.).

        Args:
            access_token: Item access token.
            account_ids: Optional filter to specific accounts.

        Returns:
            Dict with accounts, numbers (ach/eft/international/bacs), item, request_id.
        """
        item_id = self._resolve_item(access_token)
        self._require_product(item_id, "auth")
        self._check_item_error(item_id)

        accounts_map = self.config.item_accounts.get(item_id, {})
        item = self.config.items[item_id]
        vstatus = self.config.item_verification_status.get(item_id, {})

        result_accounts = []
        ach_list = []

        acc_ids = account_ids if account_ids is not None else sorted(accounts_map.keys())

        for acc_id in acc_ids:
            if acc_id in accounts_map:
                acc = accounts_map[acc_id]
                result_accounts.append(acc.model_dump())

                # Determine if this account should have ACH numbers:
                # Depository accounts always get numbers; other types get numbers if verified
                is_verified = vstatus.get(acc_id) == "automatically_verified"
                if acc.type == "depository" or is_verified:
                    ach = _ach_number_for(acc_id, acc.mask, is_verified=is_verified)
                    if ach is not None:
                        ach_list.append(ach)

        req_id = f"req_{self.config.next_request_counter}"
        self.config.next_request_counter += 1
        return {
            "accounts": result_accounts,
            "numbers": {
                "ach": ach_list,
                "eft": [],
                "international": [],
                "bacs": [],
            },
            "item": {
                "item_id": item.item_id,
                "institution_id": item.institution_id,
                "institution_name": item.institution_name,
            },
            "request_id": req_id,
        }

    @tool
    def transactions_sync(self, access_token: str,
                          cursor: str = None,
                          count: int = 100,
                          include_original_description: bool = False,
                          days_requested: int = 90) -> dict:
        """Retrieve incremental transaction updates since the last sync.

        Args:
            access_token: Item access token.
            cursor: Cursor from last sync. Null for initial full fetch.
            count: Number of updates per call (1-500).
            include_original_description: Include raw description from institution.
            days_requested: Days of history on initial call (1-730).

        Returns:
            Dict with added, modified, removed transactions, accounts, next_cursor, has_more, request_id.
        """
        item_id = self._resolve_item(access_token)
        self._require_product(item_id, "transactions")
        self._check_item_error(item_id)

        # Check for mutation during pagination
        if self.config.item_pagination_active.get(item_id, False):
            if self.config.item_mutation_flag.get(item_id, False):
                # Reset flags
                self.config.item_pagination_active[item_id] = False
                self.config.item_mutation_flag[item_id] = False
                raise _error("TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION",
                             "TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION",
                             "Transactions were mutated during pagination. Restart from the last stable cursor.")

        txn_list = self.config.item_transactions.get(item_id, [])
        removed_list = self.config.item_removed_txns.get(item_id, [])
        current_version = self.config.item_txn_version.get(item_id, 0)

        # Determine the version the caller has seen
        if cursor is None:
            seen_version = 0
        else:
            # Parse cursor: "cursor_<number>"
            if cursor.startswith("cursor_"):
                try:
                    seen_version = int(cursor[len("cursor_"):])
                except (ValueError, IndexError):
                    seen_version = 0
            else:
                seen_version = 0

        # Gather added/modified transactions (version > seen_version)
        added = []
        modified = []
        for txn_dict in txn_list:
            ver = txn_dict.get("_version", 0)
            if ver > seen_version:
                # Build a clean dict without internal fields
                entry = {k: v for k, v in txn_dict.items() if not k.startswith("_")}
                if include_original_description:
                    entry["original_description"] = txn_dict.get("original_description")
                # Keep version internally for pagination tracking
                entry["_version"] = ver
                added.append(entry)

        # Gather removed transactions
        removed = []
        for rem in removed_list:
            ver = rem.get("_version", 0)
            if ver > seen_version:
                removed.append({"transaction_id": rem["transaction_id"], "_version": ver})

        # Sort by _version for deterministic order matching cursor scheme
        added.sort(key=lambda x: x.get("_version", 0))
        removed.sort(key=lambda x: x.get("_version", 0))

        all_changes = added + [{"_is_removed": True, **r} for r in removed]

        # Pagination logic
        if count < 1:
            count = 100
        if len(all_changes) > count:
            # Paginate
            page = all_changes[:count]
            # The intermediate cursor marks where we stopped - find max version in this page
            max_ver_in_page = seen_version
            for item_data in page:
                v = item_data.get("_version", 0)
                if v > max_ver_in_page:
                    max_ver_in_page = v

            next_cursor = f"cursor_{max_ver_in_page}"
            has_more = True

            # Track pagination state
            self.config.item_pagination_active[item_id] = True
            self.config.item_pagination_start_ver[item_id] = seen_version

            # Build output for this page - strip internal fields
            page_added = []
            page_removed = []
            for item_data in page:
                if item_data.get("_is_removed"):
                    page_removed.append({"transaction_id": item_data["transaction_id"]})
                else:
                    clean = {k: v for k, v in item_data.items() if not k.startswith("_")}
                    page_added.append(clean)
        else:
            # All fit in one response
            page_added = [{k: v for k, v in d.items() if not k.startswith("_")} for d in added]
            page_removed = [{"transaction_id": r["transaction_id"]} for r in removed]
            next_cursor = f"cursor_{current_version}"
            has_more = False

            # Clear pagination tracking
            self.config.item_pagination_active[item_id] = False
            self.config.item_mutation_flag[item_id] = False

        # Build accounts info
        accounts_map = self.config.item_accounts.get(item_id, {})
        item = self.config.items[item_id]
        accounts_out = [acc.model_dump() for acc in accounts_map.values()]

        req_id = f"req_{self.config.next_request_counter}"
        self.config.next_request_counter += 1
        return {
            "added": page_added,
            "modified": modified[:0],  # empty for simplicity
            "removed": page_removed,
            "accounts": accounts_out,
            "next_cursor": next_cursor,
            "has_more": has_more,
            "request_id": req_id,
        }

    @tool
    def transactions_refresh(self, access_token: str) -> dict:
        """Force an on-demand refresh of transaction data for an Item.

        In this sandbox environment, this triggers a potential mutation marker
        for pagination tracking.

        Args:
            access_token: Item access token.

        Returns:
            Dict with request_id.
        """
        item_id = self._resolve_item(access_token)
        self._require_product(item_id, "transactions")

        # Mark mutation if pagination is active
        if self.config.item_pagination_active.get(item_id, False):
            self.config.item_mutation_flag[item_id] = True

        req_id = f"req_{self.config.next_request_counter}"
        self.config.next_request_counter += 1
        return {"request_id": req_id}

    @tool
    def transactions_recurring_get(self, access_token: str, account_ids: list) -> dict:
        """Retrieve recurring transaction streams for specified accounts.

        Args:
            access_token: Item access token.
            account_ids: Accounts to analyze for recurring streams.

        Returns:
            Dict with inflow_streams, outflow_streams, request_id.
        """
        item_id = self._resolve_item(access_token)
        self._require_product(item_id, "transactions")
        self._check_item_error(item_id)

        # Analyze transactions for recurring patterns (simplified)
        txn_list = self.config.item_transactions.get(item_id, [])
        txn_ids_by_account = {}
        for txn_dict in txn_list:
            aid = txn_dict.get("account_id")
            if aid in account_ids:
                if aid not in txn_ids_by_account:
                    txn_ids_by_account[aid] = []
                txn_ids_by_account[aid].append(txn_dict.get("transaction_id", ""))

        # Generate simple recurring streams based on transaction names (deterministic)
        inflow_streams = []
        outflow_streams = []

        # Group transactions by name to find recurring patterns
        name_counts = {}
        for txn_dict in txn_list:
            if txn_dict.get("account_id") in (account_ids or []):
                name = txn_dict.get("name", "")
                if name:
                    name_counts[name] = name_counts.get(name, 0) + 1

        # Create streams for names appearing 2+ times
        stream_counter = 0
        for name, count in sorted(name_counts.items()):
            if count >= 2:
                stream_counter += 1
                # Determine if inflow or outflow
                sample_txn = None
                for txn_dict in txn_list:
                    if txn_dict.get("name") == name and txn_dict.get("account_id") in (account_ids or []):
                        sample_txn = txn_dict
                        break
                if sample_txn:
                    is_inflow = sample_txn.get("amount", 0) < 0
                    stream = {
                        "stream_id": f"stream_{stream_counter}",
                        "account_id": sample_txn.get("account_id"),
                        "frequency": "monthly",
                        "is_active": True,
                        "transaction_ids": [
                            t["transaction_id"] for t in txn_list
                            if t.get("name") == name and t.get("account_id") in (account_ids or [])
                        ],
                    }
                    if is_inflow:
                        inflow_streams.append(stream)
                    else:
                        outflow_streams.append(stream)

        req_id = f"req_{self.config.next_request_counter}"
        self.config.next_request_counter += 1
        return {
            "inflow_streams": inflow_streams,
            "outflow_streams": outflow_streams,
            "request_id": req_id,
        }

    @tool
    def identity_get(self, access_token: str, account_ids: list = None) -> dict:
        """Retrieve account holder identity information.

        Args:
            access_token: Item access token.
            account_ids: Optional filter to specific accounts.

        Returns:
            Dict with accounts (each with owners list), item, request_id.
        """
        item_id = self._resolve_item(access_token)
        self._require_product(item_id, "identity")
        self._check_item_error(item_id)

        accounts_map = self.config.item_accounts.get(item_id, {})
        identity_map = self.config.item_identity.get(item_id, {})
        item = self.config.items[item_id]

        result_accounts = []
        acc_ids = account_ids if account_ids is not None else sorted(accounts_map.keys())

        for acc_id in acc_ids:
            if acc_id in accounts_map:
                acc = accounts_map[acc_id]
                acc_dict = acc.model_dump()
                owner = identity_map.get(acc_id, _build_default_identity())
                acc_dict["owners"] = [owner]
                result_accounts.append(acc_dict)

        req_id = f"req_{self.config.next_request_counter}"
        self.config.next_request_counter += 1
        return {
            "accounts": result_accounts,
            "item": {
                "item_id": item.item_id,
                "institution_id": item.institution_id,
                "institution_name": item.institution_name,
            },
            "request_id": req_id,
        }

    @tool
    def sandbox_transactions_create(self, access_token: str, transactions: list) -> dict:
        """Create custom test transactions in the sandbox.

        Args:
            access_token: Item access token (sandbox).
            transactions: Array of transaction dicts. Required fields per txn:
                         account_id, amount, date (YYYY-MM-DD), name.

        Returns:
            Dict with created transactions list and request_id.
        """
        item_id = self._resolve_item(access_token)

        # Validate required fields
        for i, txn in enumerate(transactions):
            if not isinstance(txn, dict):
                raise _error("INVALID_INPUT", "INVALID_INPUT",
                             f"Transaction at index {i} is not a dict.")
            for required in ("account_id", "amount", "date", "name"):
                if required not in txn:
                    raise _error("INVALID_INPUT", "INVALID_INPUT",
                                 f"Transaction at index {i} missing required field '{required}'.")

        # Check account_id belongs to this item
        accounts_map = self.config.item_accounts.get(item_id, {})
        for txn in transactions:
            if txn["account_id"] not in accounts_map:
                raise _error("INVALID_INPUT", "INVALID_INPUT",
                             f"Account {txn['account_id']} does not belong to this Item.")

        # Mark mutation if pagination is active
        if self.config.item_pagination_active.get(item_id, False):
            self.config.item_mutation_flag[item_id] = True

        # Create transactions
        created = []
        txn_list = self.config.item_transactions.setdefault(item_id, [])
        current_ver = self.config.item_txn_version.get(item_id, 0)

        for txn in transactions:
            current_ver += 1
            txn_id = f"txn_sandbox_{self.config.next_transaction_counter}"
            self.config.next_transaction_counter += 1

            new_txn = {
                "_version": current_ver,
                "transaction_id": txn_id,
                "account_id": txn["account_id"],
                "amount": float(txn["amount"]),
                "iso_currency_code": txn.get("iso_currency_code", "USD"),
                "unofficial_currency_code": txn.get("unofficial_currency_code"),
                "date": txn["date"],
                "authorized_date": txn.get("authorized_date"),
                "name": txn["name"],
                "merchant_name": txn.get("merchant_name"),
                "original_description": txn.get("original_description"),
                "pending": txn.get("pending", False),
                "pending_transaction_id": txn.get("pending_transaction_id"),
                "payment_channel": txn.get("payment_channel", "other"),
                "personal_finance_category": txn.get("personal_finance_category"),
                "location": txn.get("location"),
                "payment_meta": txn.get("payment_meta"),
                "check_number": txn.get("check_number"),
                "logo_url": txn.get("logo_url"),
                "website": txn.get("website"),
                "personal_finance_category_icon_url": txn.get("personal_finance_category_icon_url"),
                "counterparties": txn.get("counterparties", []),
                "transaction_type": txn.get("transaction_type"),
                "transaction_code": txn.get("transaction_code"),
            }

            txn_list.append(new_txn)

            # Return clean dict without internal fields
            clean = {k: v for k, v in new_txn.items() if not k.startswith("_")}
            created.append(clean)

        self.config.item_txn_version[item_id] = current_ver

        req_id = f"req_{self.config.next_request_counter}"
        self.config.next_request_counter += 1
        return {
            "transactions": created,
            "request_id": req_id,
        }

    @tool
    def sandbox_item_reset_login(self, access_token: str) -> dict:
        """Force an Item into ITEM_LOGIN_REQUIRED error state.

        Args:
            access_token: Item access token (sandbox).

        Returns:
            Dict with reset_login flag and request_id.
        """
        item_id = self._resolve_item(access_token)
        item = self.config.items[item_id]

        item.error = {
            "error_type": "ITEM_LOGIN_REQUIRED",
            "error_code": "ITEM_LOGIN_REQUIRED",
            "error_message": "The login information for this Item has changed. The user needs to log in again via Link's update mode.",
        }

        req_id = f"req_{self.config.next_request_counter}"
        self.config.next_request_counter += 1
        return {"reset_login": True, "request_id": req_id}

    @tool
    def sandbox_item_set_verification_status(self, access_token: str,
                                              account_id: str,
                                              verification_status: str) -> dict:
        """Set the micro-deposit verification status for a specific account.

        Args:
            access_token: Item access token (sandbox).
            account_id: Account to set status on.
            verification_status: One of: automatically_verified, verification_expired, verification_failed.

        Returns:
            Dict with request_id.
        """
        valid_statuses = {"automatically_verified", "verification_expired", "verification_failed"}
        if verification_status not in valid_statuses:
            raise _error("INVALID_INPUT", "INVALID_INPUT",
                         f"Invalid verification_status '{verification_status}'. Must be one of: {sorted(valid_statuses)}.")

        item_id = self._resolve_item(access_token)

        accounts_map = self.config.item_accounts.get(item_id, {})
        if account_id not in accounts_map:
            raise _error("INVALID_INPUT", "INVALID_INPUT",
                         f"Account {account_id} does not belong to this Item.")

        # Set verification status on the account
        acc = accounts_map[account_id]
        acc.verification_status = verification_status

        # Also store in our tracking dict
        if item_id not in self.config.item_verification_status:
            self.config.item_verification_status[item_id] = {}
        self.config.item_verification_status[item_id][account_id] = verification_status

        req_id = f"req_{self.config.next_request_counter}"
        self.config.next_request_counter += 1
        return {"request_id": req_id}


# ============================================================
# Helper — ToolError must be defined before _error uses it
# ============================================================


class ToolError(Exception):
    """Exception raised to signal a tool-level error response."""
    def __init__(self, error_type: str, error_code: str, error_message: str):
        self.error_type = error_type
        self.error_code = error_code
        self.error_message = error_message
        super().__init__(f"[{error_type}] {error_code}: {error_message}")


def _error(error_type: str, error_code: str, error_message: str):
    """Raise a ToolError to signal a tool-level error response."""
    raise ToolError(error_type, error_code, error_message)


# Required module-level attributes
DATABASE_SCHEMA = [AccountBalance, Account, Item, Transaction, LinkToken, PlaidState]
TOOL_CLASS = PlaidFinancialDataAggregation
