"""
Plaid Financial Data Aggregation Environment.
Models the Plaid sandbox API: linking bank accounts, retrieving financial data
(accounts, transactions, balances, auth numbers, identity).
"""
from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Set

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema — Pydantic v2 models
# ---------------------------------------------------------------------------

class AccountBalance(BaseModel):
    """Cached or real-time balance information nested within an Account."""
    available: Optional[float] = Field(default=None, description="Funds available to withdraw. Null if not calculated.")
    current: Optional[float] = Field(default=None, description="Total funds in or owed by the account.")
    limit: Optional[float] = Field(default=None, description="Credit limit (credit) or overdraft limit (depository).")
    iso_currency_code: Optional[str] = Field(default=None, description="ISO 4217 currency code (e.g., 'USD').")


class Account(BaseModel):
    """A financial account belonging to an Item."""
    account_id: str = Field(..., description="Plaid unique identifier for the account.")
    name: str = Field(..., description="Account name assigned by user or institution.")
    official_name: Optional[str] = Field(default=None, description="Official name from financial institution.")
    type: str = Field(..., description="High-level type: depository, credit, loan, investment, other.")
    subtype: str = Field(..., description="Specific subtype: checking, savings, credit card, etc.")
    mask: Optional[str] = Field(default=None, description="Last 2-4 alphanumeric chars of account number.")
    verification_status: Optional[str] = Field(default=None, description="Auth verification status.")
    balances: AccountBalance = Field(default_factory=lambda: AccountBalance(), description="Nested balance object.")


class PersonalFinanceCategory(BaseModel):
    """ML-enriched category for a transaction."""
    primary: str = Field(default="OTHER", description="High-level category (e.g., 'INCOME', 'FOOD_AND_DRINK').")
    detailed: str = Field(default="OTHER", description="Granular category (e.g., 'FOOD_AND_DRINK_GROCERIES').")
    confidence_level: str = Field(default="VERY_HIGH", description="VERY_HIGH, HIGH, MEDIUM, LOW, UNKNOWN.")


class Transaction(BaseModel):
    """A single financial transaction within an account."""
    transaction_id: str = Field(..., description="Plaid unique identifier.")
    account_id: str = Field(..., description="The account this transaction belongs to.")
    amount: float = Field(..., description="Settled value. Positive=money out, negative=money in.")
    iso_currency_code: Optional[str] = Field(default=None, description="ISO 4217 currency code.")
    date: str = Field(..., description="Posted date (YYYY-MM-DD).")
    authorized_date: Optional[str] = Field(default=None, description="Date authorized.")
    name: str = Field(..., description="Merchant name or transaction description.")
    merchant_name: Optional[str] = Field(default=None, description="Enriched merchant name.")
    original_description: Optional[str] = Field(default=None, description="Raw description from institution.")
    pending: bool = Field(default=False, description="Whether transaction is pending.")
    payment_channel: str = Field(default="other", description="online, in store, or other.")
    personal_finance_category: PersonalFinanceCategory = Field(
        default_factory=lambda: PersonalFinanceCategory(primary="OTHER", detailed="OTHER"),
        description="ML-enriched category."
    )
    location: dict = Field(default_factory=dict, description="Location info: address, city, region, etc.")
    logo_url: Optional[str] = Field(default=None, description="100x100 PNG merchant logo URL.")
    website: Optional[str] = Field(default=None, description="Merchant website.")


class AuthNumbers(BaseModel):
    """Bank account identification numbers for electronic transfers."""
    ach: List[dict] = Field(default_factory=list, description="ACH routing+account numbers (US).")
    eft: List[dict] = Field(default_factory=list, description="EFT numbers (Canada).")
    international: List[dict] = Field(default_factory=list, description="IBAN + BIC/SWIFT (EU).")
    bacs: List[dict] = Field(default_factory=list, description="Sort code + account (UK).")


class IdentityOwner(BaseModel):
    """Account holder identity information."""
    names: List[str] = Field(default_factory=list, description="Account holder names.")
    phone_numbers: List[dict] = Field(default_factory=list, description="Phone numbers: {data, primary, type}.")
    emails: List[dict] = Field(default_factory=list, description="Emails: {data, primary, type}.")
    addresses: List[dict] = Field(default_factory=list, description="Addresses: {data: {city, region, ...}, primary}.")


class Item(BaseModel):
    """A user's login connection to a financial institution."""
    item_id: str = Field(..., description="Plaid unique identifier for the Item.")
    access_token: str = Field(..., description="Permanent token for product requests.")
    institution_id: str = Field(..., description="Plaid institution ID (e.g., 'ins_109508').")
    institution_name: str = Field(..., description="Human-readable institution name.")
    billed_products: List[str] = Field(default_factory=list, description="Products billed for this Item.")
    available_products: List[str] = Field(default_factory=list, description="Products available but not yet accessed.")
    products: List[str] = Field(default_factory=list, description="Products added to the Item.")
    update_type: str = Field(default="background", description="background or user_present_required.")
    webhook: Optional[str] = Field(default=None, description="Webhook URL for notifications.")
    error: Optional[dict] = Field(default=None, description="Current error state. Null if healthy.")
    created_at: str = Field(..., description="ISO 8601 datetime when created.")
    consent_expiration_time: Optional[str] = Field(default=None, description="ISO 8601 consent expiry (EU/UK).")


class LinkToken(BaseModel):
    """A temporary token to initialize a Plaid Link session."""
    link_token: str = Field(..., description="Token to pass to Plaid Link.")
    expiration: str = Field(..., description="ISO 8601 expiration (4 hours after creation).")
    link_token_id: str = Field(..., description="Permanent ID of the link token.")
    created_at: str = Field(..., description="ISO 8601 creation time.")


# ---------------------------------------------------------------------------
# Main state model
# ---------------------------------------------------------------------------

# Sandbox institution reference data
SANDBOX_INSTITUTIONS = {
    "ins_109508": {"name": "First Platypus Bank", "available": True},
    "ins_130016": {"name": "First Platypus Balance Bank", "available": True},
    "ins_109509": {"name": "First Gingham Credit Union", "available": True},
    "ins_109510": {"name": "Tattersall Federal Credit Union", "available": True},
    "ins_109511": {"name": "Tartan Bank", "available": True},
    "ins_109512": {"name": "Houndstooth Bank", "available": True},
    "ins_135858": {"name": "Windowpane Bank", "available": True},
    "ins_127287": {"name": "Platypus OAuth Bank", "available": True},
    "ins_117650": {"name": "Royal Bank of Plaid", "available": True},
    "ins_132361": {"name": "Unhealthy Platypus Bank - Down", "available": False},
}

# Default account data for the standard institution+user combination
DEFAULT_INS_109508_ACCOUNTS = [
    {
        "name": "Plaid Checking",
        "official_name": "Plaid Interest Checking",
        "type": "depository",
        "subtype": "checking",
        "mask": "9606",
        "balance_available": 100.0,
        "balance_current": 110.0,
        "balance_limit": None,
    },
    {
        "name": "Plaid Saving",
        "official_name": "Plaid Standard Savings",
        "type": "depository",
        "subtype": "savings",
        "mask": "1111",
        "balance_available": 200.0,
        "balance_current": 210.0,
        "balance_limit": None,
    },
    {
        "name": "Plaid Credit Card",
        "official_name": "Plaid Platinum Credit Card",
        "type": "credit",
        "subtype": "credit card",
        "mask": "4444",
        "balance_available": 500.0,
        "balance_current": 500.0,
        "balance_limit": 2000.0,
    },
]

# Merchant templates for transaction generation
MERCHANT_TEMPLATES = [
    ("Amazon", "SHOPPING", "SHOPPING_ELECTRONICS", "online", 45.00, 120.00,
     "https://www.amazon.com", "https://logo.plaid.com/amazon.png"),
    ("Starbucks", "FOOD_AND_DRINK", "FOOD_AND_DRINK_COFFEE", "in store", 4.50, 12.00,
     "https://www.starbucks.com", "https://logo.plaid.com/starbucks.png"),
    ("Uber", "TRANSPORTATION", "TRANSPORTATION_RIDE_SHARE", "online", 8.00, 35.00,
     "https://www.uber.com", "https://logo.plaid.com/uber.png"),
    ("Netflix", "ENTERTAINMENT", "ENTERTAINMENT_TV_STREAMING", "online", 15.99, 15.99,
     "https://www.netflix.com", "https://logo.plaid.com/netflix.png"),
    ("Whole Foods", "FOOD_AND_DRINK", "FOOD_AND_DRINK_GROCERIES", "in store", 35.00, 120.00,
     "https://www.wholefoods.com", "https://logo.plaid.com/wholefoods.png"),
    ("Shell Gas", "TRANSPORTATION", "TRANSPORTATION_GAS", "in store", 35.00, 65.00,
     "https://www.shell.com", "https://logo.plaid.com/shell.png"),
    ("Target", "SHOPPING", "SHOPPING_CLOTHING", "in store", 25.00, 80.00,
     "https://www.target.com", "https://logo.plaid.com/target.png"),
    ("Apple.com", "SHOPPING", "SHOPPING_ELECTRONICS", "online", 9.99, 150.00,
     "https://www.apple.com", "https://logo.plaid.com/apple.png"),
    ("McDonald's", "FOOD_AND_DRINK", "FOOD_AND_DRINK_FAST_FOOD", "in store", 8.00, 18.00,
     "https://www.mcdonalds.com", "https://logo.plaid.com/mcdonalds.png"),
    ("Comcast", "UTILITIES", "UTILITIES_INTERNET", "online", 79.99, 79.99,
     "https://www.comcast.com", "https://logo.plaid.com/comcast.png"),
    ("CVS Pharmacy", "HEALTHCARE", "HEALTHCARE_PHARMACY", "in store", 5.00, 40.00,
     "https://www.cvs.com", "https://logo.plaid.com/cvs.png"),
    ("Planet Fitness", "PERSONAL_CARE", "PERSONAL_CARE_GROOMING", "in store", 10.00, 10.00,
     "https://www.planetfitness.com", "https://logo.plaid.com/planetfitness.png"),
    ("Delta Airlines", "TRAVEL", "TRAVEL_FLIGHTS", "online", 250.00, 600.00,
     "https://www.delta.com", "https://logo.plaid.com/delta.png"),
    ("HBO Max", "ENTERTAINMENT", "ENTERTAINMENT_TV_STREAMING", "online", 14.99, 14.99,
     "https://www.hbomax.com", "https://logo.plaid.com/hbomax.png"),
    ("DoorDash", "FOOD_AND_DRINK", "FOOD_AND_DRINK_RESTAURANT", "online", 15.00, 45.00,
     "https://www.doordash.com", "https://logo.plaid.com/doordash.png"),
    ("Walmart", "SHOPPING", "SHOPPING_PETS", "in store", 30.00, 100.00,
     "https://www.walmart.com", "https://logo.plaid.com/walmart.png"),
    ("Spotify", "ENTERTAINMENT", "ENTERTAINMENT_MUSIC", "online", 9.99, 9.99,
     "https://www.spotify.com", "https://logo.plaid.com/spotify.png"),
    ("Home Depot", "HOME", "HOME_IMPROVEMENT", "in store", 15.00, 200.00,
     "https://www.homedepot.com", "https://logo.plaid.com/homedepot.png"),
    ("Direct Deposit - Employer", "INCOME", "INCOME_SALARY", "other", 2000.00, 2000.00,
     None, None),
    ("Venmo Payment", "TRANSFER_IN", "TRANSFER_IN_CASH", "online", 25.00, 100.00,
     "https://www.venmo.com", "https://logo.plaid.com/venmo.png"),
]


class PlaidScenario(BaseModel):
    """Top-level scenario model holding the full Plaid sandbox state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z",
                              description="Current sandbox time (ISO 8601).")
    counter: int = Field(default=1, description="Auto-increment counter for IDs.")

    # Item store — keyed by access_token
    items: Dict[str, Item] = Field(default_factory=dict,
                                   description="Items keyed by access_token.")
    item_id_to_token: Dict[str, str] = Field(default_factory=dict,
                                              description="item_id -> access_token mapping.")
    removed_tokens: Set[str] = Field(default_factory=set,
                                      description="Set of invalidated access_tokens.")

    # Per-item stores
    accounts_store: Dict[str, List[Account]] = Field(default_factory=dict,
                                                      description="item_id -> list of Account.")
    auth_numbers_store: Dict[str, AuthNumbers] = Field(default_factory=dict,
                                                        description="item_id -> AuthNumbers.")
    identity_store: Dict[str, Dict[str, List[IdentityOwner]]] = Field(
        default_factory=dict,
        description="item_id -> {account_id: [IdentityOwner]}."
    )
    transactions_store: Dict[str, List[Transaction]] = Field(
        default_factory=dict,
        description="item_id -> list of Transaction."
    )
    # Transaction sync state: item_id -> {cursor_str: {version, offset}}
    transaction_versions: Dict[str, int] = Field(default_factory=dict,
                                                  description="item_id -> current data version.")
    transaction_cursors: Dict[str, Dict[str, dict]] = Field(
        default_factory=dict,
        description="item_id -> {cursor: {version, offset}}"
    )
    # Track items that have been forced into login-required
    login_required_items: Set[str] = Field(default_factory=set,
                                            description="item_ids forced into ITEM_LOGIN_REQUIRED.")

    # Link tokens
    link_tokens: Dict[str, LinkToken] = Field(default_factory=dict,
                                               description="link_token_id -> LinkToken.")

DATABASE_SCHEMA = [
    AccountBalance, PersonalFinanceCategory, Transaction,
    Account, AuthNumbers, IdentityOwner, Item, LinkToken,
    PlaidScenario,
]


# ---------------------------------------------------------------------------
# Utility helpers (deterministic, no random / hash / clock)
# ---------------------------------------------------------------------------

def _parse_date(date_str: str) -> tuple:
    """Parse YYYY-MM-DD from an ISO date or datetime string into a (y,m,d) tuple."""
    day_part = date_str.split('T')[0]
    parts = day_part.split('-')
    return (int(parts[0]), int(parts[1]), int(parts[2]))


def _days_between(later: str, earlier: str) -> int:
    """Approximate days between two ISO date strings (day-level granularity)."""
    ly, lm, ld = _parse_date(later)
    ey, em, ed = _parse_date(earlier)
    return (ly - ey) * 365 + (lm - em) * 30 + (ld - ed)


def _format_iso_date(year: int, month: int, day: int) -> str:
    """Format a date tuple as YYYY-MM-DD."""
    return f"{year:04d}-{month:02d}-{day:02d}"


def _advance_days(date_str: str, days: int) -> str:
    """Return a new date string advanced by `days` (forward or backward) using proper calendar arithmetic."""
    from datetime import datetime, timedelta
    y, m, d = _parse_date(date_str)
    dt = datetime(y, m, d) + timedelta(days=days)
    return f"{dt.year:04d}-{dt.month:02d}-{dt.day:02d}"


def _item_has_login_required(config: PlaidScenario, item_id: str) -> bool:
    """Check if an item is in ITEM_LOGIN_REQUIRED state."""
    if item_id in config.login_required_items:
        return True
    # 30-day auto rule in sandbox
    item = config.items.get(config.item_id_to_token.get(item_id, ""))
    if item is None:
        return False
    days_existed = _days_between(config.current_time, item.created_at)
    if days_existed >= 30:
        return True
    return False


def _check_item_available(config: PlaidScenario, access_token: str) -> Optional[str]:
    """Validate access_token, return error code or None if OK."""
    if not access_token or not isinstance(access_token, str) or access_token.strip() == "":
        return "ITEM_NOT_FOUND"
    if access_token in config.removed_tokens:
        return "ITEM_NOT_FOUND"
    if access_token not in config.items:
        return "ITEM_NOT_FOUND"
    item = config.items[access_token]
    if _item_has_login_required(config, item.item_id):
        return "ITEM_LOGIN_REQUIRED"
    return None


def _request_id(config: PlaidScenario) -> str:
    """Generate a deterministic request_id."""
    rid = f"request_{config.counter:06d}"
    config.counter += 1
    return rid


def _next_item_id(config: PlaidScenario) -> str:
    iid = f"item_sandbox_{config.counter:08d}"
    config.counter += 1
    return iid


def _next_access_token(config: PlaidScenario) -> str:
    tok = f"access-sandbox-{config.counter:032x}"
    config.counter += 1
    return tok


def _next_link_token(config: PlaidScenario) -> str:
    tok = f"link-sandbox-{config.counter:032x}"
    config.counter += 1
    return tok


def _next_link_token_id(config: PlaidScenario) -> str:
    lid = f"link_id_{config.counter:08d}"
    config.counter += 1
    return lid


def _next_txn_id(config: PlaidScenario, item_id: str) -> str:
    tid = f"txn_{item_id}_{config.counter:012d}"
    config.counter += 1
    return tid


def _next_account_id(config: PlaidScenario, item_id: str, idx: int) -> str:
    return f"acc_{item_id}_{idx:04d}"


def _build_default_accounts(config: PlaidScenario, item_id: str,
                             username: str, password: str,
                             institution_id: str) -> list:
    """Generate accounts for a given institution + username."""
    if username == "user_custom":
        # Custom accounts are handled separately via the password JSON
        return []

    # Use the default account templates for ins_109508
    if institution_id == "ins_109508":
        templates = DEFAULT_INS_109508_ACCOUNTS
    else:
        # Generic accounts for other institutions
        templates = [
            {
                "name": "Plaid Checking",
                "official_name": None,
                "type": "depository",
                "subtype": "checking",
                "mask": "0001",
                "balance_available": 500.0,
                "balance_current": 550.0,
                "balance_limit": None,
            },
            {
                "name": "Plaid Savings",
                "official_name": None,
                "type": "depository",
                "subtype": "savings",
                "mask": "0002",
                "balance_available": 1000.0,
                "balance_current": 1050.0,
                "balance_limit": None,
            },
        ]
        # Add a credit card for some persona users
        if username in ("user_yuppie", "user_credit_profile_good", "user_credit_profile_excellent"):
            templates.append({
                "name": "Plaid Credit Card",
                "official_name": None,
                "type": "credit",
                "subtype": "credit card",
                "mask": "0003",
                "balance_available": 200.0,
                "balance_current": 200.0,
                "balance_limit": 5000.0,
            })

    accounts = []
    for idx, tmpl in enumerate(templates):
        aid = _next_account_id(config, item_id, idx)
        balances = AccountBalance(
            available=tmpl["balance_available"],
            current=tmpl["balance_current"],
            limit=tmpl["balance_limit"],
            iso_currency_code="USD",
        )
        acc = Account(
            account_id=aid,
            name=tmpl["name"],
            official_name=tmpl.get("official_name"),
            type=tmpl["type"],
            subtype=tmpl["subtype"],
            mask=tmpl["mask"],
            balances=balances,
        )
        accounts.append(acc)
    return accounts


def _build_auth_numbers(config: PlaidScenario, item_id: str,
                         accounts: List[Account]) -> AuthNumbers:
    """Build ACH numbers for depository accounts in the item."""
    ach_list = []
    for acc in accounts:
        if acc.type == "depository":
            # Derive ACH account number from account mask
            ach_account = f"990000{acc.mask}" if acc.mask else None
            ach_list.append({
                "account_id": acc.account_id,
                "account": ach_account,
                "routing": "011401533",
                "wire_routing": "011401533",
                "is_tokenized_account_number": False,
            })
    return AuthNumbers(ach=ach_list)


def _build_identity_owners(config: PlaidScenario, item_id: str,
                            accounts: List[Account],
                            username: str) -> Dict[str, List[IdentityOwner]]:
    """Build identity owner data for each account."""
    result = {}
    for acc in accounts:
        owners = [
            IdentityOwner(
                names=["John A. Doe"] if username != "user_small_business" else ["Jane B. Smith"],
                phone_numbers=[
                    {"data": "+1 555 123 4567", "primary": True, "type": "mobile"},
                ],
                emails=[
                    {"data": "john.doe@example.com" if username != "user_small_business"
                     else "jane.smith@example.com",
                     "primary": True, "type": "primary"},
                ],
                addresses=[
                    {
                        "data": {
                            "city": "San Francisco",
                            "region": "CA",
                            "street": "123 Main Street",
                            "postal_code": "94105",
                            "country": "US",
                        },
                        "primary": True,
                    }
                ],
            )
        ]
        result[acc.account_id] = owners
    return result


def _generate_transactions(config: PlaidScenario, item_id: str,
                            accounts: List[Account],
                            days_requested: int,
                            username: str) -> List[Transaction]:
    """Generate deterministic transaction history."""
    if days_requested < 1 or days_requested > 730:
        return []

    transactions = []
    creation_date_str = config.current_time.split('T')[0]

    # Pick which checking account to assign most transactions to
    checking_accounts = [a for a in accounts if a.type == "depository" and a.subtype == "checking"]
    savings_accounts = [a for a in accounts if a.type == "depository" and a.subtype == "savings"]
    credit_accounts = [a for a in accounts if a.type == "credit"]

    checking_id = checking_accounts[0].account_id if checking_accounts else None
    savings_id = savings_accounts[0].account_id if savings_accounts else None
    credit_id = credit_accounts[0].account_id if credit_accounts else None

    if not checking_id:
        return transactions

    # Seed for deterministic but varying data
    seed = sum(ord(c) for c in item_id)

    for day_offset in range(days_requested - 1, -1, -1):
        day_date = _advance_days(creation_date_str, -day_offset)

        # Number of transactions varies by day (deterministic from seed+day)
        day_seed = seed + day_offset
        num_txns = 1 + (day_seed % 3)  # 1-3 transactions per day

        for t in range(num_txns):
            merch_idx = (day_seed + t * 7) % len(MERCHANT_TEMPLATES)
            merch = MERCHANT_TEMPLATES[merch_idx]
            name, prim_cat, det_cat, channel, min_amt, max_amt, merch_website, merch_logo_url = merch

            # Vary amount deterministically
            amount = min_amt + ((seed + day_offset * 3 + t * 11) % int((max_amt - min_amt) * 100 + 1)) / 100.0
            # Round to 2 decimals
            amount = round(amount, 2)

            # Income goes to checking; most purchases from checking
            if name == "Direct Deposit - Employer":
                assigned_account = checking_id
                amount = -amount  # negative = money in
            elif name == "Venmo Payment":
                assigned_account = checking_id
            elif name in ("Amazon", "Apple.com") and day_seed % 3 == 0 and credit_id:
                assigned_account = credit_id
            elif name in ("Netflix", "HBO Max", "Spotify") and credit_id and day_seed % 2 == 0:
                assigned_account = credit_id
            else:
                assigned_account = checking_id

            # Build the personal finance category
            pfc = PersonalFinanceCategory(
                primary=prim_cat,
                detailed=det_cat,
                confidence_level="VERY_HIGH",
            )

            txn_id = _next_txn_id(config, item_id)
            txn = Transaction(
                transaction_id=txn_id,
                account_id=assigned_account,
                amount=amount,
                iso_currency_code="USD",
                date=day_date,
                authorized_date=_advance_days(day_date, -1) if day_seed % 5 != 0 else None,
                name=name,
                merchant_name=name,
                pending=False,
                payment_channel=channel,
                personal_finance_category=pfc,
                location={"city": "San Francisco", "region": "CA", "country": "US"},
                website=merch_website,
                logo_url=merch_logo_url,
            )
            transactions.append(txn)

    # Sort by date ascending
    transactions.sort(key=lambda t: (t.date, t.transaction_id))
    return transactions


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class Plaid:
    """Plaid Financial Data Aggregation Environment (Sandbox)."""

    def __init__(self, config: dict):
        self.config = PlaidScenario(**config)

    # ---- Internal helpers ----

    def _validate_token(self, access_token: str) -> Optional[str]:
        """Check if access_token is valid; return error code or None."""
        error = _check_item_available(self.config, access_token)
        if error:
            return error
        return None

    def _check_product(self, access_token: str, product: str) -> Optional[str]:
        """Check if a product is enabled for the item."""
        item = self.config.items.get(access_token)
        if item is None:
            return "ITEM_NOT_FOUND"
        if product not in item.products:
            return "PRODUCT_NOT_READY"
        # Also check login required
        if _item_has_login_required(self.config, item.item_id):
            return "ITEM_LOGIN_REQUIRED"
        return None

    def _check_login_required(self, item_id: str) -> bool:
        """Check if an item is in login-required state (for tools that should fail)."""
        if item_id in self.config.login_required_items:
            return True
        item_token = self.config.item_id_to_token.get(item_id)
        if item_token is None:
            return False
        item = self.config.items.get(item_token)
        if item is None:
            return False
        days = _days_between(self.config.current_time, item.created_at)
        return days >= 30

    def _update_item_error(self, item_id: str):
        """Update the item's error field based on login-required state."""
        item_token = self.config.item_id_to_token.get(item_id)
        if item_token is None:
            return
        item = self.config.items.get(item_token)
        if item is None:
            return
        if self._check_login_required(item_id):
            item.error = {
                "error_type": "ITEM_LOGIN_REQUIRED",
                "error_code": "ITEM_LOGIN_REQUIRED",
                "error_message": "the login details of this item have changed or are no longer valid",
            }
        else:
            item.error = None

    # ---- Tool methods ----

    @tool
    def item_create(self, institution_id: str = "ins_109508",
                     initial_products: list = None,
                     username: str = "user_good",
                     password: str = "pass_good",
                     transactions_days_requested: int = 90) -> dict:
        """Create a new Sandbox Item (public_token + exchange combined).

        Args:
            institution_id: Sandbox institution ID. Default 'ins_109508'.
            initial_products: Products to enable. Default ['transactions', 'auth', 'identity'].
            username: Sandbox test username. Default 'user_good'.
            password: Sandbox test password. Default 'pass_good'.
            transactions_days_requested: Days of transaction history (1-730). Default 90.

        Returns:
            Dictionary with access_token, item_id, institution_id, institution_name, request_id.
        """
        if initial_products is None:
            initial_products = ["transactions", "auth", "identity"]

        # ---- Validate inputs first (no mutations) ----
        if institution_id not in SANDBOX_INSTITUTIONS:
            return {"error": "INVALID_INPUT",
                    "error_message": f"Unknown institution_id: {institution_id}",
                    "request_id": _request_id(self.config)}

        inst_info = SANDBOX_INSTITUTIONS[institution_id]
        if not inst_info["available"]:
            return {"error": "INSTITUTION_ERROR",
                    "error_message": f"Institution {institution_id} is currently unavailable",
                    "request_id": _request_id(self.config)}

        if transactions_days_requested is not None:
            if not isinstance(transactions_days_requested, int) or transactions_days_requested < 1 or transactions_days_requested > 730:
                return {"error": "INVALID_INPUT",
                        "error_message": "transactions_days_requested must be between 1 and 730",
                        "request_id": _request_id(self.config)}

        # ---- Generate IDs ----
        item_id = _next_item_id(self.config)
        access_token = _next_access_token(self.config)
        created_at = self.config.current_time

        # ---- Build all data in memory (no store commits yet) ----
        item = Item(
            item_id=item_id,
            access_token=access_token,
            institution_id=institution_id,
            institution_name=inst_info["name"],
            billed_products=[],
            available_products=list(initial_products),
            products=list(initial_products),
            update_type="background",
            webhook=None,
            error=None,
            created_at=created_at,
            consent_expiration_time=None,
        )

        # Build accounts
        if username == "user_custom":
            import json
            try:
                custom_config = json.loads(password) if isinstance(password, str) else password
            except (json.JSONDecodeError, TypeError):
                custom_config = {}
            accounts_config = custom_config.get("accounts", DEFAULT_INS_109508_ACCOUNTS)
            accounts = []
            for idx, acct_conf in enumerate(accounts_config):
                aid = _next_account_id(self.config, item_id, idx)
                balances = AccountBalance(
                    available=acct_conf.get("balance_available", 0),
                    current=acct_conf.get("balance_current", 0),
                    limit=acct_conf.get("balance_limit"),
                    iso_currency_code=acct_conf.get("iso_currency_code", "USD"),
                )
                acc = Account(
                    account_id=aid,
                    name=acct_conf.get("name", f"Account {idx}"),
                    official_name=acct_conf.get("official_name"),
                    type=acct_conf.get("type", "depository"),
                    subtype=acct_conf.get("subtype", "checking"),
                    mask=acct_conf.get("mask"),
                    balances=balances,
                )
                accounts.append(acc)
        else:
            accounts = _build_default_accounts(self.config, item_id, username, password, institution_id)

        # Build auth numbers
        auth_nums = None
        if "auth" in initial_products:
            auth_nums = _build_auth_numbers(self.config, item_id, accounts)
            if "auth" not in item.billed_products:
                item.billed_products.append("auth")

        # Build identity data
        identity_map = None
        if "identity" in initial_products:
            identity_map = _build_identity_owners(self.config, item_id, accounts, username)
            if "identity" not in item.billed_products:
                item.billed_products.append("identity")

        # Generate transactions
        txns = None
        if "transactions" in initial_products and transactions_days_requested is not None:
            txns = _generate_transactions(self.config, item_id, accounts,
                                           transactions_days_requested, username)
            if "transactions" not in item.billed_products:
                item.billed_products.append("transactions")

        # ---- Commit all data to stores atomically ----
        self.config.items[access_token] = item
        self.config.item_id_to_token[item_id] = access_token
        self.config.accounts_store[item_id] = accounts
        if auth_nums is not None:
            self.config.auth_numbers_store[item_id] = auth_nums
        if identity_map is not None:
            self.config.identity_store[item_id] = identity_map
        if txns is not None:
            self.config.transactions_store[item_id] = txns
            self.config.transaction_versions[item_id] = 1

        return {
            "access_token": access_token,
            "item_id": item_id,
            "institution_id": institution_id,
            "institution_name": inst_info["name"],
            "request_id": _request_id(self.config),
        }

    @tool
    def item_get(self, access_token: str) -> dict:
        """Retrieve details about an Item.

        Args:
            access_token: Access token of the Item.

        Returns:
            Dictionary with the full Item object and request_id.
        """
        err = self._validate_token(access_token)
        if err:
            return {"error": err,
                    "error_message": "access_token not found or invalid",
                    "request_id": _request_id(self.config)}

        item = self.config.items[access_token]
        self._update_item_error(item.item_id)

        # Build status object (simulated)
        status = {
            "transactions": {
                "last_successful_update": self.config.current_time,
                "last_failed_update": None,
            }
        }

        return {
            "item": item.model_dump(),
            "status": status,
            "request_id": _request_id(self.config),
        }

    @tool
    def item_remove(self, access_token: str, reason: str = None,
                     reason_note: str = None) -> dict:
        """Remove an Item, invalidating its access_token.
        Allows removal even if the Item is in ITEM_LOGIN_REQUIRED state.

        Args:
            access_token: Access token to invalidate.
            reason: Optional removal reason code.
            reason_note: Optional additional context (max 512 chars).

        Returns:
            Dictionary with request_id.
        """
        # Validate existence only — bypass login-required so stuck items can be removed
        if not access_token or not isinstance(access_token, str) or access_token.strip() == "":
            return {"error": "ITEM_NOT_FOUND",
                    "error_message": "access_token not found or already removed",
                    "request_id": _request_id(self.config)}
        if access_token in self.config.removed_tokens:
            return {"error": "ITEM_NOT_FOUND",
                    "error_message": "access_token not found or already removed",
                    "request_id": _request_id(self.config)}
        if access_token not in self.config.items:
            return {"error": "ITEM_NOT_FOUND",
                    "error_message": "access_token not found or already removed",
                    "request_id": _request_id(self.config)}

        item = self.config.items[access_token]
        item_id = item.item_id

        # Validate reason_note length
        if reason_note is not None and len(reason_note) > 512:
            return {"error": "INVALID_INPUT",
                    "error_message": "reason_note must not exceed 512 characters",
                    "request_id": _request_id(self.config)}

        # Mark as removed
        self.config.removed_tokens.add(access_token)
        del self.config.items[access_token]
        if item_id in self.config.item_id_to_token:
            del self.config.item_id_to_token[item_id]

        return {"request_id": _request_id(self.config)}

    @tool
    def item_rotate_access_token(self, access_token: str) -> dict:
        """Invalidate the current access_token and return a new one.

        Args:
            access_token: Current access token to rotate.

        Returns:
            Dictionary with new_access_token and request_id.
        """
        err = self._validate_token(access_token)
        if err:
            return {"error": err,
                    "error_message": "access_token not found",
                    "request_id": _request_id(self.config)}

        item = self.config.items[access_token]
        new_token = _next_access_token(self.config)

        # Transfer item to new token
        item.access_token = new_token
        self.config.items[new_token] = item
        self.config.item_id_to_token[item.item_id] = new_token
        del self.config.items[access_token]
        self.config.removed_tokens.add(access_token)

        return {
            "new_access_token": new_token,
            "request_id": _request_id(self.config),
        }

    @tool
    def item_list(self, limit: int = 25, starting_after: str = None) -> dict:
        """List all Items with pagination.

        Args:
            limit: Max records to return (1-100). Default 25.
            starting_after: Cursor for pagination (item_id). Null for first page.

        Returns:
            Dictionary with items array, total_count, and request_id.
        """
        if limit < 1:
            limit = 1
        if limit > 100:
            limit = 100

        # Collect all active items (not removed)
        all_item_ids = []
        for token, item in self.config.items.items():
            if token not in self.config.removed_tokens:
                all_item_ids.append(item.item_id)

        all_item_ids.sort()

        # Apply starting_after cursor
        if starting_after is not None:
            try:
                idx = all_item_ids.index(starting_after) + 1
                all_item_ids = all_item_ids[idx:]
            except ValueError:
                all_item_ids = []

        # Apply limit
        page_ids = all_item_ids[:limit]

        items_data = []
        for iid in page_ids:
            token = self.config.item_id_to_token.get(iid)
            if token and token in self.config.items:
                item = self.config.items[token]
                items_data.append(item.model_dump())

        return {
            "items": items_data,
            "total_count": len(self.config.items),
            "request_id": _request_id(self.config),
        }

    @tool
    def accounts_get(self, access_token: str, account_ids: list = None) -> dict:
        """Retrieve accounts for an Item with cached balances.

        Args:
            access_token: Item access token.
            account_ids: Optional filter to specific account_ids.

        Returns:
            Dictionary with accounts array, item info, and request_id.
        """
        err = self._validate_token(access_token)
        if err:
            return {"error": err,
                    "error_message": "access_token not found or invalid",
                    "request_id": _request_id(self.config)}

        item = self.config.items[access_token]
        item_id = item.item_id

        # Check login required for product access
        if self._check_login_required(item_id):
            return {"error": "ITEM_LOGIN_REQUIRED",
                    "error_message": "the login details of this item have changed",
                    "request_id": _request_id(self.config)}

        accounts = self.config.accounts_store.get(item_id, [])

        # Filter by account_ids if provided
        if account_ids is not None and len(account_ids) > 0:
            id_set = set(account_ids)
            accounts = [a for a in accounts if a.account_id in id_set]

        return {
            "accounts": [a.model_dump() for a in accounts],
            "item": item.model_dump(),
            "request_id": _request_id(self.config),
        }

    @tool
    def auth_get(self, access_token: str, account_ids: list = None) -> dict:
        """Retrieve bank account and routing numbers for ACH transfers.

        Args:
            access_token: Item access token.
            account_ids: Optional filter to specific accounts.

        Returns:
            Dictionary with accounts, numbers (ach/eft/international/bacs), item, request_id.
        """
        err = self._validate_token(access_token)
        if err:
            return {"error": err,
                    "error_message": "access_token not found",
                    "request_id": _request_id(self.config)}

        item = self.config.items[access_token]
        item_id = item.item_id

        # Check product
        prod_err = self._check_product(access_token, "auth")
        if prod_err:
            return {"error": prod_err,
                    "error_message": "auth product not enabled for this Item",
                    "request_id": _request_id(self.config)}

        accounts = self.config.accounts_store.get(item_id, [])
        auth_nums = self.config.auth_numbers_store.get(item_id, AuthNumbers())

        if account_ids is not None and len(account_ids) > 0:
            id_set = set(account_ids)
            accounts = [a for a in accounts if a.account_id in id_set]
            # Filter ACH numbers too
            filtered_ach = [n for n in auth_nums.ach if n.get("account_id") in id_set]
            auth_nums = AuthNumbers(ach=filtered_ach)

        return {
            "accounts": [a.model_dump() for a in accounts],
            "numbers": auth_nums.model_dump(),
            "item": item.model_dump(),
            "request_id": _request_id(self.config),
        }

    @tool
    def transactions_sync(self, access_token: str, cursor: str = None,
                           count: int = 100,
                           include_original_description: bool = False,
                           days_requested: int = 90) -> dict:
        """Retrieve incremental transaction updates since last sync.

        Args:
            access_token: Item access token.
            cursor: Last cursor value. Use null for first call.
            count: Number of updates to fetch (1-500). Default 100.
            include_original_description: Include raw description. Default false.
            days_requested: Days of history on first call (1-730). Default 90.

        Returns:
            Dictionary with added, modified, removed, accounts, next_cursor, has_more, request_id.
        """
        err = self._validate_token(access_token)
        if err:
            return {"error": err,
                    "error_message": "access_token not found",
                    "request_id": _request_id(self.config)}

        item = self.config.items[access_token]
        item_id = item.item_id

        prod_err = self._check_product(access_token, "transactions")
        if prod_err:
            return {"error": prod_err,
                    "error_message": "transactions product not enabled for this Item",
                    "request_id": _request_id(self.config)}

        if count < 1:
            count = 1
        if count > 500:
            count = 500

        all_transactions = self.config.transactions_store.get(item_id, [])
        current_version = self.config.transaction_versions.get(item_id, 0)

        # Build cursor tracking data
        if item_id not in self.config.transaction_cursors:
            self.config.transaction_cursors[item_id] = {}

        cursor_store = self.config.transaction_cursors[item_id]

        # Handle first call (no cursor)
        if cursor is None:
            added = list(all_transactions)
            modified = []
            removed = []

            # Paginate
            total = len(added)
            page = added[:count]
            has_more = total > count

            if has_more:
                # Create offset cursor for pagination
                pag_cursor = f"V{current_version}_I{count}"
                cursor_store[pag_cursor] = {"version": current_version, "offset": count}
                next_cursor = pag_cursor
            else:
                # Sync complete
                next_cursor = f"V{current_version}_END"
                cursor_store[next_cursor] = {"version": current_version, "offset": total}

            return {
                "added": [self._txn_to_dict(t, include_original_description) for t in page],
                "modified": modified,
                "removed": removed,
                "accounts": [a.model_dump() for a in self.config.accounts_store.get(item_id, [])],
                "next_cursor": next_cursor,
                "has_more": has_more,
                "request_id": _request_id(self.config),
            }

        # Handle pagination / incremental call
        cursor_info = cursor_store.get(cursor)
        if cursor_info is None:
            return {"error": "TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION",
                    "error_message": "cursor is invalid or data was mutated during pagination",
                    "request_id": _request_id(self.config)}

        cursor_version = cursor_info["version"]
        cursor_offset = cursor_info.get("offset", 0)

        if cursor_version != current_version:
            return {"error": "TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION",
                    "error_message": "data version changed during pagination",
                    "request_id": _request_id(self.config)}

        # Check if this cursor already represents a complete sync
        if cursor.endswith("_END"):
            # Already synced to this version
            return {
                "added": [],
                "modified": [],
                "removed": [],
                "accounts": [a.model_dump() for a in self.config.accounts_store.get(item_id, [])],
                "next_cursor": cursor,
                "has_more": False,
                "request_id": _request_id(self.config),
            }

        # We're in pagination mode; return the next batch
        added = list(all_transactions)
        total = len(added)
        page = added[cursor_offset:cursor_offset + count]
        new_offset = cursor_offset + len(page)
        has_more = total > new_offset

        if has_more:
            pag_cursor = f"V{current_version}_I{new_offset}"
            cursor_store[pag_cursor] = {"version": current_version, "offset": new_offset}
            next_cursor = pag_cursor
        else:
            next_cursor = f"V{current_version}_END"
            cursor_store[next_cursor] = {"version": current_version, "offset": total}

        return {
            "added": [self._txn_to_dict(t, include_original_description) for t in page],
            "modified": [],
            "removed": [],
            "accounts": [a.model_dump() for a in self.config.accounts_store.get(item_id, [])],
            "next_cursor": next_cursor,
            "has_more": has_more,
            "request_id": _request_id(self.config),
        }

    def _txn_to_dict(self, txn: Transaction, include_original: bool = False) -> dict:
        """Convert transaction to dict, optionally including original_description."""
        d = txn.model_dump()
        if not include_original:
            d.pop("original_description", None)
            d["original_description"] = None
        return d

    @tool
    def transactions_refresh(self, access_token: str) -> dict:
        """Force an on-demand refresh of transaction data.

        Args:
            access_token: Item access token.

        Returns:
            Dictionary with request_id.
        """
        err = self._validate_token(access_token)
        if err:
            return {"error": err,
                    "error_message": "access_token not found",
                    "request_id": _request_id(self.config)}

        item = self.config.items[access_token]
        item_id = item.item_id

        prod_err = self._check_product(access_token, "transactions")
        if prod_err:
            return {"error": prod_err,
                    "error_message": "transactions product not enabled",
                    "request_id": _request_id(self.config)}

        # Increment version to simulate refreshed data
        version = self.config.transaction_versions.get(item_id, 0)
        self.config.transaction_versions[item_id] = version + 1

        # Clear pagination cursors (they're now stale)
        if item_id in self.config.transaction_cursors:
            self.config.transaction_cursors[item_id] = {}

        return {"request_id": _request_id(self.config)}

    @tool
    def transactions_recurring_get(self, access_token: str,
                                    account_ids: list) -> dict:
        """Retrieve recurring transaction streams.

        Args:
            access_token: Item access token.
            account_ids: Accounts to analyze (required).

        Returns:
            Dictionary with inflow_streams, outflow_streams, request_id.
        """
        err = self._validate_token(access_token)
        if err:
            return {"error": err,
                    "error_message": "access_token not found",
                    "request_id": _request_id(self.config)}

        item = self.config.items[access_token]
        item_id = item.item_id

        prod_err = self._check_product(access_token, "transactions")
        if prod_err:
            return {"error": prod_err,
                    "error_message": "transactions product not enabled",
                    "request_id": _request_id(self.config)}

        if not account_ids or not isinstance(account_ids, list) or len(account_ids) == 0:
            return {"error": "INVALID_INPUT",
                    "error_message": "account_ids is required",
                    "request_id": _request_id(self.config)}

        # Analyze transactions for recurring patterns
        txns = self.config.transactions_store.get(item_id, [])
        account_set = set(account_ids)
        relevant = [t for t in txns if t.account_id in account_set]

        # Simple recurring detection: look for names that appear 3+ times
        name_counts = {}
        name_amounts = {}
        for t in relevant:
            n = t.name
            if n not in name_counts:
                name_counts[n] = 0
                name_amounts[n] = []
            name_counts[n] += 1
            name_amounts[n].append(t.amount)

        inflow = []
        outflow = []

        for name, count in name_counts.items():
            if count >= 3:
                amounts = name_amounts[name]
                avg_amount = round(sum(amounts) / len(amounts), 2)
                stream = {
                    "description": name,
                    "frequency": "MONTHLY",
                    "average_amount": avg_amount,
                    "last_amount": amounts[-1] if amounts else 0,
                    "is_active": True,
                }
                if avg_amount < 0:
                    inflow.append(stream)
                else:
                    outflow.append(stream)

        return {
            "inflow_streams": inflow,
            "outflow_streams": outflow,
            "request_id": _request_id(self.config),
        }

    @tool
    def identity_get(self, access_token: str, account_ids: list = None) -> dict:
        """Retrieve account holder identity information.

        Args:
            access_token: Item access token.
            account_ids: Optional filter to specific accounts.

        Returns:
            Dictionary with accounts (including owners), item, request_id.
        """
        err = self._validate_token(access_token)
        if err:
            return {"error": err,
                    "error_message": "access_token not found",
                    "request_id": _request_id(self.config)}

        item = self.config.items[access_token]
        item_id = item.item_id

        prod_err = self._check_product(access_token, "identity")
        if prod_err:
            return {"error": prod_err,
                    "error_message": "identity product not enabled for this Item",
                    "request_id": _request_id(self.config)}

        accounts = self.config.accounts_store.get(item_id, [])
        identity_map = self.config.identity_store.get(item_id, {})

        if account_ids is not None and len(account_ids) > 0:
            id_set = set(account_ids)
            accounts = [a for a in accounts if a.account_id in id_set]

        accounts_with_owners = []
        for acc in accounts:
            acc_dict = acc.model_dump()
            owners = identity_map.get(acc.account_id, [])
            acc_dict["owners"] = [o.model_dump() for o in owners]
            accounts_with_owners.append(acc_dict)

        return {
            "accounts": accounts_with_owners,
            "item": item.model_dump(),
            "request_id": _request_id(self.config),
        }

    @tool
    def sandbox_transactions_create(self, access_token: str,
                                     transactions: list) -> dict:
        """Create custom transactions for testing in the sandbox.

        Args:
            access_token: Item access token.
            transactions: Array of transaction objects to create.

        Returns:
            Dictionary with created transactions and request_id.
        """
        err = self._validate_token(access_token)
        if err:
            return {"error": err,
                    "error_message": "access_token not found",
                    "request_id": _request_id(self.config)}

        item = self.config.items[access_token]
        item_id = item.item_id

        if not transactions or not isinstance(transactions, list):
            return {"error": "INVALID_INPUT",
                    "error_message": "transactions must be a non-empty array",
                    "request_id": _request_id(self.config)}

        accounts = self.config.accounts_store.get(item_id, [])
        account_ids = {a.account_id for a in accounts}

        created_txns = []
        for txn_data in transactions:
            if not isinstance(txn_data, dict):
                continue
            acct_id = txn_data.get("account_id")
            if acct_id not in account_ids:
                return {"error": "SANDBOX_ERROR",
                        "error_message": f"account_id {acct_id} does not belong to this Item",
                        "request_id": _request_id(self.config)}

            txn_id = _next_txn_id(self.config, item_id)
            txn = Transaction(
                transaction_id=txn_id,
                account_id=acct_id,
                amount=txn_data.get("amount", 0.0),
                iso_currency_code=txn_data.get("iso_currency_code", "USD"),
                date=txn_data.get("date", self.config.current_time.split('T')[0]),
                name=txn_data.get("name", "Custom Transaction"),
                merchant_name=txn_data.get("merchant_name"),
                pending=txn_data.get("pending", False),
                payment_channel=txn_data.get("payment_channel", "other"),
            )
            created_txns.append(txn)

        # Add to store
        if item_id not in self.config.transactions_store:
            self.config.transactions_store[item_id] = []
        self.config.transactions_store[item_id].extend(created_txns)

        # Increment version for sync
        version = self.config.transaction_versions.get(item_id, 0)
        self.config.transaction_versions[item_id] = version + 1

        # Clear pagination cursors
        if item_id in self.config.transaction_cursors:
            self.config.transaction_cursors[item_id] = {}

        return {
            "transactions": [t.model_dump() for t in created_txns],
            "request_id": _request_id(self.config),
        }

    @tool
    def sandbox_item_reset_login(self, access_token: str) -> dict:
        """Toggle the ITEM_LOGIN_REQUIRED error state for an Item.
        Calling it once sets the error; calling it again clears it.

        Args:
            access_token: Item access token.

        Returns:
            Dictionary with reset_login (True=set, False=cleared) and request_id.
        """
        err = self._validate_token(access_token)
        if err and err != "ITEM_LOGIN_REQUIRED":
            # Allow even if already login-required, but reject if not found
            if err == "ITEM_NOT_FOUND":
                return {"error": err,
                        "error_message": "access_token not found",
                        "request_id": _request_id(self.config)}

        item = self.config.items[access_token]
        item_id = item.item_id

        if item_id in self.config.login_required_items:
            # Clear the login-required state
            self.config.login_required_items.discard(item_id)
            item.error = None
            return {
                "reset_login": False,
                "request_id": _request_id(self.config),
            }
        else:
            # Set the login-required state
            self.config.login_required_items.add(item_id)
            item.error = {
                "error_type": "ITEM_LOGIN_REQUIRED",
                "error_code": "ITEM_LOGIN_REQUIRED",
                "error_message": "the login details of this item have changed or are no longer valid",
            }
            return {
                "reset_login": True,
                "request_id": _request_id(self.config),
            }

    @tool
    def link_token_create(self, institution_id: str = "ins_109508",
                           user_id: str = "user_good",
                           products: list = None) -> dict:
        """Create a link token for initializing Plaid Link.

        Args:
            institution_id: Sandbox institution ID. Default 'ins_109508'.
            user_id: User identifier for the link session. Default 'user_good'.
            products: Products to request access for. Default ['transactions', 'auth', 'identity'].

        Returns:
            Dictionary with link_token, expiration, link_token_id, request_id.
        """
        if products is None:
            products = ["transactions", "auth", "identity"]

        # Validate institution_id
        if institution_id not in SANDBOX_INSTITUTIONS:
            return {"error": "INVALID_INPUT",
                    "error_message": f"Unknown institution_id: {institution_id}",
                    "request_id": _request_id(self.config)}

        inst_info = SANDBOX_INSTITUTIONS[institution_id]
        if not inst_info["available"]:
            return {"error": "INSTITUTION_ERROR",
                    "error_message": f"Institution {institution_id} is currently unavailable",
                    "request_id": _request_id(self.config)}

        link_token_str = _next_link_token(self.config)
        link_token_id = _next_link_token_id(self.config)

        # Expiration is 4 hours after creation
        from datetime import datetime, timedelta
        now_str = self.config.current_time
        if 'T' in now_str:
            dt_base = datetime.strptime(now_str.replace('Z', ''), '%Y-%m-%dT%H:%M:%S')
        else:
            dt_base = datetime.strptime(now_str, '%Y-%m-%d')
        exp_dt = dt_base + timedelta(hours=4)
        expiration = exp_dt.strftime('%Y-%m-%dT%H:%M:%SZ')

        lt = LinkToken(
            link_token=link_token_str,
            expiration=expiration,
            link_token_id=link_token_id,
            created_at=self.config.current_time,
        )

        self.config.link_tokens[link_token_id] = lt

        return {
            "link_token": link_token_str,
            "expiration": expiration,
            "link_token_id": link_token_id,
            "request_id": _request_id(self.config),
        }

    @tool
    def sandbox_item_set_verification_status(self, access_token: str,
                                              account_id: str,
                                              verification_status: str) -> dict:
        """Set micro-deposit verification status for an account.

        Args:
            access_token: Item access token.
            account_id: Account to set status on.
            verification_status: One of 'automatically_verified', 'verification_expired',
                                 or 'verification_failed'.

        Returns:
            Dictionary with request_id.
        """
        err = self._validate_token(access_token)
        if err:
            return {"error": err,
                    "error_message": "access_token not found",
                    "request_id": _request_id(self.config)}

        item = self.config.items[access_token]
        item_id = item.item_id

        valid_statuses = {"automatically_verified", "verification_expired", "verification_failed"}
        if verification_status not in valid_statuses:
            return {"error": "INVALID_INPUT",
                    "error_message": f"verification_status must be one of {sorted(valid_statuses)}",
                    "request_id": _request_id(self.config)}

        accounts = self.config.accounts_store.get(item_id, [])
        found = False
        for acc in accounts:
            if acc.account_id == account_id:
                acc.verification_status = verification_status
                found = True
                break

        if not found:
            return {"error": "SANDBOX_ERROR",
                    "error_message": f"account_id {account_id} not found for this Item",
                    "request_id": _request_id(self.config)}

        return {"request_id": _request_id(self.config)}


TOOL_CLASS = Plaid
