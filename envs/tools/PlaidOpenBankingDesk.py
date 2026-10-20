"""PlaidOpenBankingDesk — an operations desk reproducing the Plaid financial-data API.

Consumer-permissioned external bank connections (Items), Link sessions, account/
balance/transaction/identity/auth reads, micro-deposit ownership verification, and
the Item lifecycle against a dated-obligation inventory and desk clock.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Time / id helpers
# ---------------------------------------------------------------------------

def _parse_iso(value: str) -> datetime:
    dt = value.replace("Z", "+00:00")
    if "+" not in dt:
        dt = dt + "+00:00"
    return datetime.fromisoformat(dt)


def _fmt(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _masked(seed: str, prefix: str) -> str:
    """Deterministic masked token derived (not salted per-process hash)."""
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()
    return f"{prefix}-sandbox-{digest[:36]}"


def _uuid(seed: str) -> str:
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()
    return "-".join([digest[0:8], digest[8:12], digest[12:16], digest[16:20], digest[20:32]])


# ---------------------------------------------------------------------------
# Reference tables / institutions
# ---------------------------------------------------------------------------

REFERENCE_TABLES = {
    "products": ["auth", "balance", "transactions", "identity", "investments", "liabilities",
                 "income_verification", "asset_report", "transfer", "signal"],
    "account_types": ["depository", "loan", "investment", "credit", "brokerage", "other"],
    "account_subtypes": ["checking", "savings", "credit_card", "money_market", "cd", "student",
                         "prepaid", "paypal", "line_of_credit", "auto", "home_equity", "mortgage",
                         "brokerage", "401k"],
    "transaction_type": ["place", "digital", "special", "transfer"],
    "transaction_code": ["adjust", "atm", "bank charge", "bill payment", "cash", "cashback",
                         "fee", "interest", "overdraft", "purchase", "payment", "transfer", None],
    "transaction_category": ["Automotive", "Banks", "Community", "Food and Drink", "Healthcare",
                             "Interest", "Payment", "Recreation", "Service", "Shops", "Tax",
                             "Transfer", "Travel", "Utilities"],
    "personal_finance_category": [
        "TRANSPORTATION:general_transportation", "TRANSPORTATION:taxi",
        "FOOD_AND_DRINK:restaurant", "FOOD_AND_DRINK:coffee_shop",
        "ENTERTAINMENT:video_games", "TRAVEL:flights", "SERVICES:general_services",
        "BILLS_AND_UTILITIES:phone", "RENT_AND_UTILITIES:rent", "RENT_AND_UTILITIES:utilities",
        "LOAN_PAYMENTS:loan_payments", "GENERAL_MERCHANDISE:pet_supplies",
        "INCOME:paycheck", "INCOME:interest_income"],
    "webhook_types": ["TRANSACTIONS", "ITEM", "BALANCE", "AUTH", "IDENTITY", "LIABILITIES",
                      "ASSETS", "TRANSFER", "SIGNAL", "INVESTMENTS_TRANSACTIONS"],
    "webhook_codes": ["SYNC_UPDATES_AVAILABLE", "INITIAL_UPDATE", "HISTORICAL_UPDATE",
                      "ITEM_LOGIN_REQUIRED", "ITEM_ERROR", "ITEM_PENDING_EXPIRATION",
                      "PENDING_EXPIRATION", "LOGIN_REPAIRED", "NEW_ACCOUNTS_AVAILABLE",
                      "REFRESH_COMPLETE", "REFRESH_ERROR"],
    "error_types": ["INVALID_INPUT", "INVALID_REQUEST", "INVALID_RESULT", "ITEM_ERROR",
                    "RATE_LIMIT_EXCEEDED", "API_ERROR", "PLAID_ERROR"],
    "error_codes": ["INVALID_ACCESS_TOKEN", "EXPIRED_ACCESS_TOKEN", "ITEM_LOGIN_REQUIRED",
                    "ITEM_NOT_FOUND", "PRODUCT_NOT_READY", "ITEM_PRODUCT_NOT_ENABLED",
                    "INVALID_PUBLIC_TOKEN", "EXPIRED_PUBLIC_TOKEN", "INVALID_LINK_TOKEN",
                    "EXPIRED_LINK_TOKEN", "ITEM_USER_CREDENTIALS_NEEDED",
                    "ACCOUNTS_LIMIT_REACHED"],
    "verification_status": ["pending_automatic_verification", "pending_manual_verification",
                            "manually_verified", "automatic_verified", "verification_expired",
                            "verification_failed", "database_match",
                            "database_insufficient_information", "pending_verification",
                            "verified"],
    "countries": ["US", "CA", "GB", "FR", "ES", "IE", "NL", "DE", "PT", "BE", "AT", "DK",
                  "SE", "NO", "FI", "IT"],
}

INSTITUTIONS = [
    ("ins_109508", "Plaid Checking", ["US"], ["auth", "balance", "transactions", "identity"], False),
    ("ins_109509", "Plaid Savings", ["US"], ["auth", "balance", "transactions"], False),
    ("ins_109510", "Plaid Credit Card", ["US"], ["balance", "transactions"], False),
    ("ins_109511", "Plaid CD", ["US"], ["balance", "transactions"], False),
    ("ins_128983", "First Platypus Bank", ["US"], ["auth", "balance", "transactions"], True),
    ("ins_128988", "Tangerine", ["CA"], ["balance", "transactions", "identity"], False),
    ("ins_10", "Wells Fargo", ["US"], ["auth", "balance", "transactions", "identity"], True),
    ("ins_13", "U.S. Bank", ["US"], ["auth", "balance", "transactions", "identity"], True),
    ("ins_16", "JPMorgan Chase", ["US"], ["auth", "balance", "transactions", "identity"], False),
    ("ins_56", "Ally Bank", ["US"], ["balance", "transactions"], False),
    ("ins_117258", "TSB Bank", ["GB"], ["balance", "transactions"], False),
    ("ins_117262", "Barclays", ["GB"], ["balance", "transactions"], True),
]

INSTITUTION_URLS = {
    "ins_109508": "https://plaid.com", "ins_109509": "https://plaid.com",
    "ins_109510": "https://plaid.com", "ins_109511": "https://plaid.com",
    "ins_128983": "https://platypus.example.com", "ins_128988": "https://tangerine.ca",
    "ins_10": "https://wellsfargo.com", "ins_13": "https://usbank.com",
    "ins_16": "https://chase.com", "ins_56": "https://ally.com",
    "ins_117258": "https://tsb.co.uk", "ins_117262": "https://barclays.co.uk",
}

INSTITUTION_ROUTING = {
    "ins_109508": ["011401533"], "ins_109509": ["011401533"], "ins_109510": ["011401533"],
    "ins_109511": ["011401533"], "ins_128983": ["011401534"], "ins_128988": ["001010001"],
    "ins_10": ["121000248"], "ins_13": ["091000019"], "ins_16": ["021000021"],
    "ins_56": ["031901197"], "ins_117258": ["8000001"], "ins_117262": ["200000"],
}


# ---------------------------------------------------------------------------
# Pydantic schema
# ---------------------------------------------------------------------------

class ErrorObject(BaseModel):
    error_type: str = Field(..., description="Plaid error type")
    error_code: str = Field(..., description="Plaid error code")
    error_message: str = Field(..., description="Human readable error message")
    status: Optional[int] = Field(default=None, description="HTTP status")
    display_message: Optional[str] = Field(default=None, description="Display message")


class Balances(BaseModel):
    available: Optional[float] = Field(default=None, ge=0, description="Available balance")
    current: Optional[float] = Field(default=None, description="Current balance")
    limit: Optional[float] = Field(default=None, description="Credit limit")
    iso_currency_code: Optional[str] = Field(default=None, description="ISO currency")
    unofficial_currency_code: Optional[str] = Field(default=None, description="Unofficial currency")


class DeskProfile(BaseModel):
    desk_id: str = Field(default="acme_financial", description="Desk id")
    company_name: str = Field(default="Acme Financial", description="Company name")
    base_products: List[str] = Field(default=["auth", "balance", "transactions", "identity"],
                                     description="Available products")
    link_token_expiration_minutes: int = Field(default=240, ge=1, le=43200,
                                               description="Link token expiry minutes")
    micro_deposit_verification_hours: int = Field(default=2, ge=1,
                                                  description="Micro-deposit window hours")
    micro_deposit_max_attempts: int = Field(default=3, ge=1, description="Max verification attempts")
    balance_staleness_hours: int = Field(default=24, ge=1, description="Balance staleness hours")
    sync_staleness_days: int = Field(default=1, ge=1, description="Sync staleness days")
    login_required_reauth_days: int = Field(default=7, ge=1, description="Reauth window days")
    consent_notice_days: int = Field(default=7, ge=1, description="Consent notice days")
    consent_duration_days: int = Field(default=180, ge=1, description="Consent duration days")
    webhook_base_url: str = Field(default="https://acme.example.com/plaid/hooks",
                                  description="Webhook base url")
    today: str = Field(default="2026-06-25T00:00:00Z", description="Desk clock (ISO-8601 UTC)")
    business_day_calendar: List[str] = Field(default=["MON", "TUE", "WED", "THU", "FRI"],
                                             description="Business day calendar")
    update_type_default: str = Field(default="background", description="Default update type")


class User(BaseModel):
    user_id: str = Field(..., description="User id (uuid)")
    full_name: str = Field(..., description="Full name")
    email: str = Field(..., description="Email")
    phone_number_masked: str = Field(..., description="Masked phone")
    country_code: str = Field(..., description="Country code")
    status: str = Field(default="active", description="active | inactive")
    item_ids: List[str] = Field(default=[], description="Item ids")
    created_at: str = Field(..., description="Creation time")
    updated_at: str = Field(..., description="Update time")


class LinkSession(BaseModel):
    link_session_id: str = Field(..., description="Link session id")
    link_token_id: str = Field(..., description="Link token id")
    link_token: str = Field(..., description="Masked link token value")
    user_id: str = Field(..., description="User id")
    institution_id: Optional[str] = Field(default=None, description="Selected institution")
    products: List[str] = Field(default=[], description="Requested products")
    country_codes: List[str] = Field(default=["US"], description="Country codes")
    language: str = Field(default="en", description="Language")
    redirect_uri: Optional[str] = Field(default=None, description="Redirect uri")
    webhook: Optional[str] = Field(default=None, description="Webhook url")
    status: str = Field(default="created",
                        description="created|completed|expired|cancelled|redeemed|superseded")
    public_token: Optional[str] = Field(default=None, description="One-time public token")
    selected_account_ids: List[str] = Field(default=[], description="Selected account ids")
    created_at: str = Field(..., description="Creation time")
    expiration: str = Field(..., description="Expiration time")
    completed_at: Optional[str] = Field(default=None, description="Completion time")


class Item(BaseModel):
    item_id: str = Field(..., description="Item id")
    user_id: str = Field(..., description="User id")
    institution_id: str = Field(..., description="Institution id")
    access_token: str = Field(..., description="Masked access token")
    billed_products: List[str] = Field(default=[], description="Billed products")
    available_products: List[str] = Field(default=[], description="Available products")
    update_type: str = Field(default="background", description="background|user_present")
    webhook: str = Field(default="https://acme.example.com/plaid/hooks", description="Webhook url")
    error: Optional[ErrorObject] = Field(default=None, description="Error object")
    consent_expiration_time: str = Field(..., description="Consent expiration")
    account_ids: List[str] = Field(default=[], description="Account ids")
    status: str = Field(default="active", description="active|login_required|consent_expiring|removed")
    created_at: str = Field(..., description="Creation time")
    updated_at: str = Field(..., description="Update time")
    # internal (non-wire) fields for deadline calculations
    last_balance_refresh_at: Optional[str] = Field(default=None, description="Last balance refresh")
    last_sync_at: Optional[str] = Field(default=None, description="Last transactions sync")
    sync_due_marked_at: Optional[str] = Field(default=None, description="Last SYNC_UPDATES_AVAILABLE processed")
    last_served_cursor: Optional[str] = Field(default=None, description="Last served transactions cursor")
    login_required_set_at: Optional[str] = Field(default=None, description="When login_required set")
    login_required_source: Optional[str] = Field(default=None, description="Event that set login_required")


class Account(BaseModel):
    account_id: str = Field(..., description="Account id")
    item_id: str = Field(..., description="Item id")
    user_id: str = Field(..., description="User id")
    institution_id: str = Field(..., description="Institution id")
    name: str = Field(..., description="Account name")
    official_name: Optional[str] = Field(default=None, description="Official name")
    mask: str = Field(default="0000", description="Mask")
    type: str = Field(..., description="Account type")
    subtype: str = Field(..., description="Account subtype")
    iso_currency_code: Optional[str] = Field(default="USD", description="ISO currency")
    unofficial_currency_code: Optional[str] = Field(default=None, description="Unofficial currency")
    balances: Balances = Field(default_factory=Balances, description="Balances")
    persistent_account_id: Optional[str] = Field(default=None, description="Persistent account id")
    verification_status: Optional[str] = Field(default=None, description="Verification status")
    ownership_verified: bool = Field(default=False, description="Ownership verified")
    created_at: str = Field(..., description="Creation time")
    updated_at: str = Field(..., description="Update time")


class AuthVerification(BaseModel):
    verification_id: str = Field(..., description="Verification id")
    item_id: str = Field(..., description="Item id")
    account_id: str = Field(..., description="Account id")
    status: str = Field(default="verification_pending",
                        description="verification_pending|verification_expired|verified|verification_failed")
    method: str = Field(default="microdeposits", description="Method")
    created_at: str = Field(..., description="Creation time")
    sent_at: str = Field(..., description="Sent time")
    expires_at: str = Field(..., description="Expiry time")
    deposit_amounts: List[str] = Field(default=[], description="Two deposit amounts")
    attempts_remaining: int = Field(default=3, ge=0, description="Remaining attempts")
    confirmation_payload_id: str = Field(..., description="Confirmation payload id")


class PersonalFinanceCategory(BaseModel):
    primary: str = Field(..., description="Primary category")
    detailed: str = Field(..., description="Detailed category")
    confidence_level: str = Field(default="HIGH", description="Confidence level")


class Location(BaseModel):
    address: Optional[str] = None
    city: Optional[str] = None
    country: Optional[str] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    postal_code: Optional[str] = None
    region: Optional[str] = None
    store_number: Optional[str] = None


class PaymentMeta(BaseModel):
    by_order_of: Optional[str] = None
    payee: Optional[str] = None
    payer: Optional[str] = None
    payment_method: Optional[str] = None
    payment_processor: Optional[str] = None
    ppd_id: Optional[str] = None
    reason: Optional[str] = None
    reference_number: Optional[str] = None


class Transaction(BaseModel):
    transaction_id: str = Field(..., description="Transaction id")
    item_id: str = Field(..., description="Item id")
    account_id: str = Field(..., description="Account id")
    user_id: str = Field(..., description="User id")
    name: str = Field(..., description="Name")
    merchant_name: Optional[str] = Field(default=None, description="Merchant name")
    amount: float = Field(..., description="Signed amount")
    iso_currency_code: Optional[str] = Field(default="USD", description="ISO currency")
    unofficial_currency_code: Optional[str] = Field(default=None, description="Unofficial currency")
    category: List[str] = Field(default=[], description="Category path")
    category_id: Optional[str] = Field(default=None, description="Category id")
    personal_finance_category: Optional[PersonalFinanceCategory] = Field(default=None,
                                                                         description="PFC category")
    date: str = Field(..., description="Date YYYY-MM-DD")
    datetime: Optional[str] = Field(default=None, description="Datetime")
    authorized_date: Optional[str] = Field(default=None, description="Authorized date")
    authorized_datetime: Optional[str] = Field(default=None, description="Authorized datetime")
    check_number: Optional[str] = Field(default=None, description="Check number")
    pending: bool = Field(default=False, description="Pending")
    pending_transaction_id: Optional[str] = Field(default=None, description="Pending txn id")
    transaction_code: Optional[str] = Field(default=None, description="Transaction code")
    transaction_type: str = Field(default="special", description="transaction type")
    location: Location = Field(default_factory=Location, description="Location")
    payment_meta: PaymentMeta = Field(default_factory=PaymentMeta, description="Payment meta")
    account_owner: Optional[str] = Field(default=None, description="Account owner")
    sync_state: str = Field(default="added", description="added|modified|removed")
    synced_at: str = Field(..., description="Sync time")


class Email(BaseModel):
    data: str = Field(..., description="Email")
    primary: bool = Field(default=True, description="Primary")
    type: str = Field(default="primary", description="Type")


class PhoneNumber(BaseModel):
    data: str = Field(..., description="Phone")
    primary: bool = Field(default=True, description="Primary")
    type: str = Field(default="primary", description="Type")


class AddressData(BaseModel):
    street: str = Field(default="", description="Street")
    city: str = Field(default="", description="City")
    region: str = Field(default="", description="Region")
    postal_code: str = Field(default="", description="Postal code")
    country: str = Field(default="", description="Country")


class Address(BaseModel):
    data: AddressData = Field(default_factory=AddressData, description="Address data")
    primary: bool = Field(default=True, description="Primary")


class IdentityRecord(BaseModel):
    identity_id: str = Field(..., description="Identity id")
    item_id: str = Field(..., description="Item id")
    account_id: str = Field(..., description="Account id")
    names: List[str] = Field(default=[], description="Names")
    emails: List[Email] = Field(default=[], description="Emails")
    phone_numbers: List[PhoneNumber] = Field(default=[], description="Phone numbers")
    addresses: List[Address] = Field(default=[], description="Addresses")
    dob: Optional[str] = Field(default=None, description="Date of birth")
    created_at: str = Field(..., description="Creation time")


class WebhookEvent(BaseModel):
    event_id: str = Field(..., description="Event id")
    webhook_type: str = Field(..., description="Webhook type")
    webhook_code: str = Field(..., description="Webhook code")
    item_id: str = Field(..., description="Item id")
    event_body: Dict = Field(default_factory=dict, description="Event body")
    received_at: str = Field(..., description="Received time")
    status: str = Field(default="pending", description="pending|acknowledged|processed")
    processed_at: Optional[str] = Field(default=None, description="Processed time")
    error_ref: Optional[str] = Field(default=None, description="Error ref")


class Institution(BaseModel):
    institution_id: str = Field(..., description="Institution id")
    name: str = Field(..., description="Name")
    url: str = Field(..., description="Url")
    country_codes: List[str] = Field(default=[], description="Country codes")
    products: List[str] = Field(default=[], description="Products")
    routing_numbers: List[str] = Field(default=[], description="Routing numbers")
    oauth: bool = Field(default=False, description="OAuth")
    status: str = Field(default="live", description="withdrawn|live")


class ReferenceTable(BaseModel):
    table: str = Field(..., description="Table name")
    entries: List = Field(default=[], description="Entries")


class BalanceRefreshRequest(BaseModel):
    request_id: str = Field(..., description="Refresh request id")
    item_id: str = Field(..., description="Item id")
    account_ids: List[str] = Field(default=[], description="Account ids")
    created_at: str = Field(..., description="When requested")


class MainModel(BaseModel):
    desk_profile: DeskProfile = Field(default_factory=DeskProfile, description="Desk profile")
    users: Dict[str, User] = Field(default={}, description="Users by id")
    link_sessions: Dict[str, LinkSession] = Field(default={}, description="Link sessions by id")
    items: Dict[str, Item] = Field(default={}, description="Items by id")
    accounts: Dict[str, Account] = Field(default={}, description="Accounts by id")
    verifications: Dict[str, AuthVerification] = Field(default={}, description="Verifications by id")
    transactions: Dict[str, Transaction] = Field(default={}, description="Transactions by id")
    identity_records: Dict[str, IdentityRecord] = Field(default={}, description="Identity records by id")
    webhook_events: Dict[str, WebhookEvent] = Field(default={}, description="Webhook events by id")
    institutions: Dict[str, Institution] = Field(default={}, description="Institutions by id")
    reference_tables: Dict[str, ReferenceTable] = Field(default={}, description="Reference tables by id")
    balance_refresh_requests: Dict[str, BalanceRefreshRequest] = Field(default={},
                                                                       description="Pending balance refreshes")
    # counters
    session_seq: int = Field(default=0, description="Link session counter")
    item_seq: int = Field(default=0, description="Item counter")
    event_seq: int = Field(default=0, description="Webhook event counter")
    verification_seq: int = Field(default=0, description="Verification counter")
    refresh_seq: int = Field(default=0, description="Balance refresh counter")
    identity_seq: int = Field(default=0, description="Identity counter")
    account_seq: int = Field(default=0, description="Account counter")
    txn_seq: int = Field(default=0, description="Transaction counter")
    cursor_seq: int = Field(default=0, description="Sync cursor counter")


DATABASE_SCHEMA = [
    ErrorObject, Balances, DeskProfile, User, LinkSession, Item, Account, AuthVerification,
    PersonalFinanceCategory, Location, PaymentMeta, Transaction, Email, PhoneNumber,
    AddressData, Address, IdentityRecord, WebhookEvent, Institution, ReferenceTable,
    BalanceRefreshRequest, MainModel,
]


AUTHORING_POLICY = {
    "seed": ["/desk_profile", "/institutions", "/reference_tables", "/users", "/items",
             "/accounts", "/transactions", "/verifications", "/identity_records",
             "/webhook_events", "/link_sessions"],
    "advance": ["/desk_profile/today", "/accounts", "/transactions", "/verifications",
                "/webhook_events", "/balance_refresh_requests", "/items"],
    "protected": ["/desk_profile/desk_id", "/desk_profile/company_name", "/users/*/user_id",
                  "/items/*/item_id", "/items/*/user_id", "/items/*/institution_id"],
    "collections": {
        "/items": {"key": "item_id", "counter": "/item_seq"},
        "/link_sessions": {"key": "link_session_id", "counter": "/session_seq"},
        "/webhook_events": {"key": "event_id", "counter": "/event_seq"},
        "/verifications": {"key": "verification_id", "counter": "/verification_seq"},
        "/balance_refresh_requests": {"key": "request_id", "counter": "/refresh_seq"},
        "/users": {"key": "user_id"},
        "/accounts": {"key": "account_id"},
        "/transactions": {"key": "transaction_id"},
        "/identity_records": {"key": "identity_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants on author edits. Raises ValueError on violation."""
    # current_time is runtime-owned; hosts track counters automatically.
    # Ensure identity fields cannot change.
    for uid, u_before in before.get("users", {}).items():
        u_after = after.get("users", {}).get(uid)
        if u_after is None:
            continue
        if u_after.get("user_id") != u_before.get("user_id"):
            raise ValueError(f"User {uid}: user_id is immutable")
    for iid, i_before in before.get("items", {}).items():
        i_after = after.get("items", {}).get(iid)
        if i_after is None:
            continue
        for f in ("item_id", "user_id", "institution_id"):
            if i_after.get(f) != i_before.get(f):
                raise ValueError(f"Item {iid}: {f} is immutable")
    # consent expiry for items defaults at creation; seed may set it.
    # A user's item_ids must reference existing items.
    for uid, u in after.get("users", {}).items():
        for iid in u.get("item_ids", []):
            if iid not in after.get("items", {}):
                raise ValueError(f"User {uid} references missing item {iid}")
    # item account_ids must reference existing accounts owned by that item.
    for iid, item in after.get("items", {}).items():
        for aid in item.get("account_ids", []):
            acc = after.get("accounts", {}).get(aid)
            if acc is None:
                raise ValueError(f"Item {iid} references missing account {aid}")
            if acc.get("item_id") != iid:
                raise ValueError(f"Account {aid} item link mismatch for item {iid}")


# ---------------------------------------------------------------------------
# Environment / tools
# ---------------------------------------------------------------------------

class PlaidOpenBankingDesk:
    """Operations desk for consumer-permissioned external bank connections."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)
        self._seed_reference_data()

    # -- reference data ------------------------------------------------------
    def _seed_reference_data(self):
        if not self.config.institutions:
            for inst_id, name, codes, products, oauth in INSTITUTIONS:
                self.config.institutions[inst_id] = Institution(
                    institution_id=inst_id,
                    name=name,
                    url=INSTITUTION_URLS.get(inst_id, "https://plaid.com"),
                    country_codes=codes,
                    products=products,
                    routing_numbers=INSTITUTION_ROUTING.get(inst_id, ["000000000"]),
                    oauth=oauth,
                    status="live",
                )
        if not self.config.reference_tables:
            for table, entries in REFERENCE_TABLES.items():
                self.config.reference_tables[table] = ReferenceTable(table=table, entries=entries)

    # -- helpers -------------------------------------------------------------
    @property
    def _now(self) -> datetime:
        return _parse_iso(self.config.desk_profile.today)

    def _request_id(self, salt: str) -> str:
        return hashlib.sha256((salt + self.config.desk_profile.today).encode("utf-8")).hexdigest()[:6]

    def _error(self, error_type: str, error_code: str, message: str, suggested: str,
               status: Optional[int] = None, request: Optional[str] = None) -> dict:
        return {
            "error_type": error_type,
            "error_code": error_code,
            "error_message": message,
            "display_message": None,
            "suggested_action": suggested,
            "status": status,
            "request_id": request or self._request_id(error_code),
        }

    def _get_live_item(self, item_id: str) -> Optional[Item]:
        """Return item only if it exists and is not removed."""
        item = self.config.items.get(item_id)
        if item is None or item.status == "removed":
            return None
        return item

    def _check_readable(self, item: Item) -> Optional[dict]:
        """Return error envelope if the item blocks data reads."""
        if item.status == "login_required":
            return self._error("ITEM_ERROR", "ITEM_LOGIN_REQUIRED",
                               "Trying to link to the item requires authentication",
                               "Use Link to re-authenticate the item; see the Plaid re-authentication documentation.",
                               request=self._request_id(item.item_id))
        return None

    def _require_product(self, item: Item, product: str) -> Optional[dict]:
        if product not in item.billed_products:
            return self._error("ITEM_ERROR", "ITEM_PRODUCT_NOT_ENABLED",
                               f"Product {product} is not enabled for this item",
                               "Link the item with the product enabled",
                               request=self._request_id(item.item_id))
        return None

    def _item_dict(self, item: Item) -> dict:
        return {
            "item_id": item.item_id,
            "user_id": item.user_id,
            "institution_id": item.institution_id,
            "billed_products": list(item.billed_products),
            "available_products": list(item.available_products),
            "update_type": item.update_type,
            "webhook": item.webhook,
            "error": item.error.model_dump() if item.error else None,
            "consent_expiration_time": item.consent_expiration_time,
            "account_ids": list(item.account_ids),
            "status": item.status,
            "created_at": item.created_at,
            "updated_at": item.updated_at,
        }

    def _account_dict(self, acc: Account, with_balances: bool = True) -> dict:
        d = {
            "account_id": acc.account_id,
            "name": acc.name,
            "official_name": acc.official_name,
            "mask": acc.mask,
            "type": acc.type,
            "subtype": acc.subtype,
            "iso_currency_code": acc.iso_currency_code,
            "unofficial_currency_code": acc.unofficial_currency_code,
        }
        if with_balances:
            d["balances"] = acc.balances.model_dump()
        return d

    def _account_balance(self, acc: Account) -> dict:
        return {
            "account_id": acc.account_id,
            "balances": acc.balances.model_dump(),
        }

    def _next_account_id(self, salt: str) -> str:
        self.config.account_seq += 1
        digest = hashlib.sha256((salt + str(self.config.account_seq)).encode("utf-8")).hexdigest()
        return "Bx" + digest[:32]

    def _transaction_dict(self, t: Transaction) -> dict:
        return {
            "transaction_id": t.transaction_id,
            "account_id": t.account_id,
            "account_owner": t.account_owner,
            "amount": t.amount,
            "authorized_date": t.authorized_date,
            "authorized_datetime": t.authorized_datetime,
            "category": list(t.category),
            "category_id": t.category_id,
            "check_number": t.check_number,
            "date": t.date,
            "datetime": t.datetime,
            "iso_currency_code": t.iso_currency_code,
            "location": t.location.model_dump(),
            "merchant_name": t.merchant_name,
            "name": t.name,
            "payment_meta": t.payment_meta.model_dump(),
            "pending": t.pending,
            "pending_transaction_id": t.pending_transaction_id,
            "personal_finance_category": t.personal_finance_category.model_dump()
            if t.personal_finance_category else None,
            "transaction_code": t.transaction_code,
            "transaction_type": t.transaction_type,
            "unofficial_currency_code": t.unofficial_currency_code,
        }

    # ========================================================================
    # Discovery & config
    # ========================================================================
    @tool
    def get_desk_profile(self) -> dict:
        """Read desk configuration and current clock.

        Args:
            none.

        Returns:
            Dict with the DeskProfile and request_id.
        """
        p = self.config.desk_profile
        return {
            "desk_id": p.desk_id,
            "company_name": p.company_name,
            "base_products": list(p.base_products),
            "link_token_expiration_minutes": p.link_token_expiration_minutes,
            "micro_deposit_verification_hours": p.micro_deposit_verification_hours,
            "micro_deposit_max_attempts": p.micro_deposit_max_attempts,
            "balance_staleness_hours": p.balance_staleness_hours,
            "sync_staleness_days": p.sync_staleness_days,
            "login_required_reauth_days": p.login_required_reauth_days,
            "consent_notice_days": p.consent_notice_days,
            "consent_duration_days": p.consent_duration_days,
            "webhook_base_url": p.webhook_base_url,
            "today": p.today,
            "business_day_calendar": list(p.business_day_calendar),
            "update_type_default": p.update_type_default,
            "request_id": self._request_id("profile"),
        }

    @tool
    def get_reference_data(self, table: str) -> dict:
        """Read a shipped controlled vocabulary table.

        Args:
            table: Name of the reference table to fetch.

        Returns:
            Dict with the table and its entries.
        """
        ref = self.config.reference_tables.get(table)
        if ref is None:
            valid = ", ".join(sorted(self.config.reference_tables.keys()))
            return self._error("INVALID_INPUT", "INVALID_INPUT",
                               f"Unknown table: {table}. Valid tables: {valid}",
                               f"Provide a valid table name: {valid}",
                               request=self._request_id("ref"))
        return {"table": ref.table, "entries": list(ref.entries),
                "request_id": self._request_id("ref")}

    @tool
    def list_institutions(self, country_codes: List[str] = None, products: List[str] = None,
                          offset: int = 0, count: int = 100) -> dict:
        """Find banks available for Link.

        Args:
            country_codes: Filter by countries. Empty means no filter.
            products: Filter by supported products. Empty means no filter.
            offset: Pagination offset.
            count: Number of results.

        Returns:
            Dict with institutions and total_instances.
        """
        country_codes = country_codes or []
        products = products or []
        results = []
        for inst in self.config.institutions.values():
            if inst.status == "withdrawn":
                continue
            if country_codes and not set(country_codes) & set(inst.country_codes):
                continue
            if products and not all(p in inst.products for p in products):
                continue
            results.append(self._institution_dict(inst))
        total = len(results)
        page = results[offset: offset + count]
        return {"institutions": page, "total_instances": total,
                "request_id": self._request_id("inst")}

    def _institution_dict(self, inst: Institution) -> dict:
        return {
            "institution_id": inst.institution_id,
            "name": inst.name,
            "url": inst.url,
            "country_codes": list(inst.country_codes),
            "products": list(inst.products),
            "routing_numbers": list(inst.routing_numbers),
            "oauth": inst.oauth,
            "status": inst.status,
        }

    @tool
    def get_institution(self, institution_id: str) -> dict:
        """Get a single institution detail.

        Args:
            institution_id: ID of the institution to fetch.

        Returns:
            Dict with the institution.
        """
        inst = self.config.institutions.get(institution_id)
        if inst is None:
            return self._error("INVALID_INPUT", "INVALID_INPUT", "Institution not found",
                               "Check the institution_id", request=self._request_id("inst"))
        d = self._institution_dict(inst)
        d["request_id"] = self._request_id(institution_id)
        return d

    @tool
    def list_users(self, status: str = None, query: str = None, cursor: str = None) -> dict:
        """Operator queue of users.

        Args:
            status: Filter by user status.
            query: Search by name or email substring.
            cursor: Pagination cursor.

        Returns:
            Dict with users list.
        """
        users = []
        for u in self.config.users.values():
            if status and u.status != status:
                continue
            if query and query.lower() not in u.full_name.lower() and query.lower() not in u.email.lower():
                continue
            users.append(u.model_dump())
        # deterministic sort
        users.sort(key=lambda x: x["user_id"])
        return {"users": users, "request_id": self._request_id("users")}

    @tool
    def get_user(self, user_id: str) -> dict:
        """Read a user plus item summaries.

        Args:
            user_id: ID of the user to fetch.

        Returns:
            Dict with the user and items array.
        """
        u = self.config.users.get(user_id)
        if u is None:
            return self._error("INVALID_INPUT", "INVALID_INPUT", "User not found",
                               "Check the user_id", request=self._request_id("user"))
        items = []
        for iid in u.item_ids:
            item = self.config.items.get(iid)
            if item is None:
                continue
            items.append({
                "item_id": item.item_id,
                "institution_id": item.institution_id,
                "status": item.status,
                "billed_products": list(item.billed_products),
                "available_products": list(item.available_products),
                "consent_expiration_time": item.consent_expiration_time,
            })
        return {"user": u.model_dump(), "items": items,
                "request_id": self._request_id(user_id)}

    def _next_user_id(self) -> str:
        digest = hashlib.sha256((self.config.desk_profile.today + str(len(self.config.users) + 1))
                                .encode("utf-8")).hexdigest()
        return "u_" + digest[:8]

    @tool
    def create_user(self, full_name: str, email: str, phone_number_masked: str,
                    country_code: str) -> dict:
        """Onboard a consumer.

        Args:
            full_name: Full name.
            email: Email.
            phone_number_masked: Masked phone number.
            country_code: Country code.

        Returns:
            Dict with the created user.
        """
        if not full_name or not email or not phone_number_masked or not country_code:
            return self._error("INVALID_INPUT", "INVALID_INPUT", "Missing required fields",
                               "Provide full_name, email, phone_number_masked, country_code",
                               request=self._request_id("newuser"))
        if country_code not in self.config.reference_tables["countries"].entries:
            return self._error("INVALID_INPUT", "INVALID_INPUT", "Unknown country code",
                               "Provide a valid country code", request=self._request_id("newuser"))
        uid = self._next_user_id()
        now = self.config.desk_profile.today
        user = User(user_id=uid, full_name=full_name, email=email,
                    phone_number_masked=phone_number_masked, country_code=country_code,
                    status="active", item_ids=[], created_at=now, updated_at=now)
        self.config.users[uid] = user
        return {**user.model_dump(), "request_id": self._request_id(uid)}

    # ========================================================================
    # Link -> Item
    # ========================================================================
    @tool
    def create_link_token(self, user_id: str, client_name: str = "Acme Financial",
                          products: List[str] = None, language: str = "en",
                          country_codes: List[str] = None, institution_id: str = None,
                          webhook: str = None, redirect_uri: str = None,
                          expiration_minutes: int = None) -> dict:
        """Create a Link session for a user to connect a bank.

        Args:
            user_id: User the token is for.
            client_name: Client name shown in Link.
            products: Products requested.
            language: Language.
            country_codes: Allowed countries.
            institution_id: Optional pre-selected institution.
            webhook: Webhook URL.
            redirect_uri: Redirect URI.
            expiration_minutes: Expiration minutes.

        Returns:
            Dict with link_token, expiration, link_session_id.
        """
        products = products or []
        country_codes = country_codes or ["US"]
        user = self.config.users.get(user_id)
        if user is None:
            return self._error("INVALID_INPUT", "INVALID_INPUT", "User not found",
                               "Check the user_id", request=self._request_id("link"))
        if not products:
            return self._error("INVALID_INPUT", "INVALID_INPUT", "Missing products",
                               "Provide at least one product", request=self._request_id("link"))
        base = set(self.config.desk_profile.base_products)
        if not set(products) <= base:
            return self._error("INVALID_INPUT", "INVALID_INPUT",
                               "Products must be a subset of base_products",
                               "Provide valid products", request=self._request_id("link"))
        for code in country_codes:
            if code not in self.config.reference_tables["countries"].entries:
                return self._error("INVALID_INPUT", "INVALID_INPUT", "Unknown country code",
                                   "Provide a valid country code", request=self._request_id("link"))
        if institution_id:
            inst = self.config.institutions.get(institution_id)
            if inst is None:
                return self._error("INVALID_INPUT", "INVALID_INPUT", "Institution not found",
                                   "Check the institution_id", request=self._request_id("link"))
            if not set(products) <= set(inst.products):
                return self._error("INVALID_REQUEST", "INVALID_REQUEST",
                                   "Institution does not support requested products",
                                   "Choose a compatible institution", request=self._request_id("link"))
        minutes = expiration_minutes if expiration_minutes is not None \
            else self.config.desk_profile.link_token_expiration_minutes
        if minutes > 43200:
            return self._error("INVALID_INPUT", "INVALID_INPUT", "Expiration exceeds maximum",
                               "Reduce expiration_minutes below the cap",
                               request=self._request_id("link"))
        now = self._now
        expiration = now + timedelta(minutes=minutes)
        self.config.session_seq += 1
        sess_id = f"lnk_sess_{self.config.session_seq:08x}"
        inst_id = institution_id
        if inst_id is None:
            # choose first live institution supporting all products (deterministic)
            candidates = [i for i in self.config.institutions.values()
                          if i.status == "live" and set(products) <= set(i.products)]
            if candidates:
                candidates.sort(key=lambda x: x.institution_id)
                inst_id = candidates[0].institution_id
        token_id = f"link-token-{hashlib.sha256(sess_id.encode()).hexdigest()[:12]}"
        link_token = "link-sandbox-" + _uuid(sess_id + "token")
        wt = webhook or self.config.desk_profile.webhook_base_url
        session = LinkSession(
            link_session_id=sess_id,
            link_token_id=token_id,
            link_token=link_token,
            user_id=user_id,
            institution_id=inst_id,
            products=list(products),
            country_codes=country_codes,
            language=language,
            redirect_uri=redirect_uri,
            webhook=wt,
            status="created",
            public_token=None,
            selected_account_ids=[],
            created_at=self.config.desk_profile.today,
            expiration=_fmt(expiration),
            completed_at=None,
        )
        self.config.link_sessions[sess_id] = session
        # supersede prior pending/completed sessions for the same user
        for other in self.config.link_sessions.values():
            if other.user_id == user_id and other.link_session_id != sess_id \
                    and other.status in ("created", "completed"):
                other.status = "superseded"
        return {
            "expiration": session.expiration,
            "link_token": session.link_token,
            "link_session_id": sess_id,
            "request_id": self._request_id(sess_id),
        }

    def _resolve_session_institution(self, session: LinkSession) -> Optional[Institution]:
        inst = self.config.institutions.get(session.institution_id)
        if inst is None:
            return None
        if inst.status == "withdrawn":
            return None
        return inst

    @tool
    def simulate_link_completion(self, link_session_id: str,
                                 accounts_selected: List[dict] = None,
                                 outcome: str = "success") -> dict:
        """Simulate the user finishing Link, selecting accounts.

        Args:
            link_session_id: ID of the Link session.
            accounts_selected: List of {name, selected, type, subtype}.
            outcome: success | credentials_error | timed_out.

        Returns:
            Dict with public_token, link_session_id, status.
        """
        session = self.config.link_sessions.get(link_session_id)
        if session is None:
            return self._error("INVALID_INPUT", "INVALID_INPUT", "Unknown link session",
                               "Provide a valid link_session_id", request=self._request_id("link"))
        # validate accounts_selected shape before any state change
        if accounts_selected is not None:
            if not isinstance(accounts_selected, list) or \
               not all(isinstance(s, dict) for s in accounts_selected):
                return self._error("INVALID_INPUT", "INVALID_INPUT",
                                   "accounts_selected entries must be objects",
                                   "Provide objects with name/selected/type/subtype",
                                   request=self._request_id(link_session_id))
        # expiry check is absolute regardless of status transitions
        now = self._now
        if session.status in ("expired", "cancelled", "superseded", "redeemed"):
            return self._error("INVALID_INPUT", "EXPIRED_LINK_TOKEN", "Link token has expired",
                               "Create a new link token", request=self._request_id(link_session_id))
        if now > _parse_iso(session.expiration):
            session.status = "expired"
            return {"link_session_id": link_session_id, "status": "expired",
                    "outcome": "expired", "request_id": self._request_id(link_session_id)}
        if session.status == "completed":
            return self._error("INVALID_REQUEST", "INVALID_REQUEST",
                               "Link session already completed",
                               "Create a new link token", request=self._request_id(link_session_id))
        if outcome == "timed_out":
            session.status = "cancelled"
            return {"link_session_id": link_session_id, "status": "cancelled",
                    "outcome": "timed_out", "request_id": self._request_id(link_session_id)}
        if outcome == "credentials_error":
            # retryable; no state change
            return self._error("ITEM_ERROR", "ITEM_USER_CREDENTIALS_NEEDED",
                               "The credentials entered were invalid",
                               "Retry with valid credentials", request=self._request_id(link_session_id))
        if outcome != "success":
            return self._error("INVALID_INPUT", "INVALID_INPUT", "Invalid outcome",
                               "outcome must be success, credentials_error or timed_out",
                               request=self._request_id(link_session_id))

        inst = self._resolve_session_institution(session)
        if inst is None:
            return self._error("INVALID_REQUEST", "INVALID_REQUEST", "Institution unavailable",
                               "Choose a valid live institution", request=self._request_id(link_session_id))

        # create accounts
        selected = accounts_selected or []
        if not selected:
            # default a single checking account
            selected = [{"name": inst.name, "selected": True, "type": "depository",
                         "subtype": "checking"}]
        account_ids = []
        user = self.config.users.get(session.user_id)
        for i, sel in enumerate(selected):
            if not sel.get("selected", True):
                continue
            acc_id = self._next_account_id(session.link_session_id + str(i))
            account_ids.append(acc_id)
            amounts = [round(100 + (len(self.config.accounts) * 37) % 9000, 2),
                       round(50 + (len(self.config.accounts) * 91) % 800000, 2)]
            amount = round(100.0 + (len(self.config.accounts) * 131.7) % 9000, 2)
            self.config.accounts[acc_id] = Account(
                account_id=acc_id,
                item_id="",  # set at exchange
                user_id=session.user_id,
                institution_id=inst.institution_id,
                name=sel.get("name", inst.name),
                official_name=sel.get("official_name", inst.name),
                mask=sel.get("mask", self._next_mask(acc_id)),
                type=sel.get("type", "depository"),
                subtype=sel.get("subtype", "checking"),
                iso_currency_code="USD",
                unofficial_currency_code=None,
                balances=Balances(available=amount, current=amount, limit=None,
                                  iso_currency_code="USD", unofficial_currency_code=None),
                persistent_account_id=None,
                verification_status=None,
                ownership_verified=False,
                created_at=self.config.desk_profile.today,
                updated_at=self.config.desk_profile.today,
            )
        if not account_ids:
            return self._error("INVALID_INPUT", "INVALID_INPUT", "No accounts selected",
                               "Select at least one account", request=self._request_id(link_session_id))
        session.selected_account_ids = account_ids
        session.institution_id = inst.institution_id
        session.public_token = "public-sandbox-" + _uuid(link_session_id + "public")
        session.status = "completed"
        session.completed_at = self.config.desk_profile.today
        return {
            "public_token": session.public_token,
            "link_session_id": link_session_id,
            "status": "completed",
            "request_id": self._request_id(link_session_id),
        }

    @staticmethod
    def _next_mask(seed: str) -> str:
        return f"{sum(ord(c) for c in seed) % 10000:04d}"

    @tool
    def exchange_public_token(self, public_token: str) -> dict:
        """Swap the public token for an access token and create the Item.

        Args:
            public_token: One-time public token from a completed Link session.

        Returns:
            Dict with masked access_token and item_id.
        """
        session = None
        for s in self.config.link_sessions.values():
            if s.public_token == public_token:
                session = s
                break
        if session is None:
            return self._error("INVALID_INPUT", "INVALID_PUBLIC_TOKEN",
                               "The public token is invalid",
                               "Complete a Link session to get a valid public token",
                               request=self._request_id("exchange"))
        now = self._now
        if now > _parse_iso(session.expiration) or session.status in ("expired", "cancelled"):
            return self._error("INVALID_INPUT", "EXPIRED_PUBLIC_TOKEN",
                               "The public token has expired",
                               "Create a new link token and complete Link",
                               request=self._request_id("exchange"))
        if session.status != "completed" or not session.public_token:
            return self._error("INVALID_INPUT", "INVALID_PUBLIC_TOKEN",
                               "The public token is invalid",
                               "Complete a Link session to get a valid public token",
                               request=self._request_id("exchange"))

        # consume the token (single-use) and mark redeemed so compliance clears
        session.public_token = None
        session.status = "redeemed"

        self.config.item_seq += 1
        item_id = "Dwgl" + hashlib.sha256((session.link_session_id + str(self.config.item_seq))
                                          .encode("utf-8")).hexdigest()[:28]
        now_str = self.config.desk_profile.today
        consent = self._now + timedelta(days=self.config.desk_profile.consent_duration_days)
        access_token = "access-sandbox-" + _uuid(item_id + "access")
        item = Item(
            item_id=item_id,
            user_id=session.user_id,
            institution_id=session.institution_id,
            access_token=access_token,
            billed_products=list(session.products),
            available_products=list(session.products),
            update_type=self.config.desk_profile.update_type_default,
            webhook=session.webhook or self.config.desk_profile.webhook_base_url,
            error=None,
            consent_expiration_time=_fmt(consent),
            account_ids=list(session.selected_account_ids),
            status="active",
            created_at=now_str,
            updated_at=now_str,
            last_balance_refresh_at=now_str,
            last_sync_at=None,
            sync_due_marked_at=None,
            last_served_cursor=None,
            login_required_set_at=None,
            login_required_source=None,
        )
        self.config.items[item_id] = item
        # bind accounts to item
        for acc_id in session.selected_account_ids:
            acc = self.config.accounts.get(acc_id)
            if acc:
                acc.item_id = item_id
                acc.institution_id = item.institution_id
                acc.updated_at = now_str
        # link item to user
        user = self.config.users.get(session.user_id)
        if user and item_id not in user.item_ids:
            user.item_ids.append(item_id)
            user.updated_at = now_str
        # create initial transactions for billed transactions product
        if "transactions" in item.billed_products:
            self._seed_initial_transactions(item)
        # create identity records
        if "identity" in item.billed_products:
            self._seed_identity(item)
        return {
            "access_token": item.access_token,
            "item_id": item_id,
            "request_id": self._request_id(item_id),
        }

    def _seed_initial_transactions(self, item: Item):
        """Emit INITIAL_UPDATE and HISTORICAL_UPDATE events + a few transactions."""
        names = [("Uber", 2307.21, -12.45, "GENERAL_MERCHANDISE", "GENERAL_MERCHANDISE:ELECTRONICS"),
                 ("Paycheck", 2500.00, 2500.00, "INCOME", "INCOME:paycheck"),
                 ("Coffee", 4.75, -4.75, "FOOD_AND_DRINK", "FOOD_AND_DRINK:coffee_shop"),
                 ("Rent", 1450.00, -1450.00, "RENT_AND_UTILITIES", "RENT_AND_UTILITIES:rent"),
                 ("Phone", 65.00, -65.00, "BILLS_AND_UTILITIES", "BILLS_AND_UTILITIES:phone")]
        now = self._now
        tdate = now.strftime("%Y-%m-%d")
        if not item.account_ids:
            return
        self.config.txn_seq += 1
        for i, (name, amt_raw, amt, prim, det) in enumerate(names):
            acc_id = item.account_ids[i % len(item.account_ids)]
            self.config.txn_seq += 1
            txn_id = "lPNjeW1nR6CDn5okmGQ6hEpMo4lLNoSrzqDZV"[:20] + \
                     hashlib.sha256((item.item_id + str(self.config.txn_seq)).encode()).hexdigest()[:20]
            self.config.transactions[txn_id] = Transaction(
                transaction_id=txn_id,
                item_id=item.item_id,
                account_id=acc_id,
                user_id=item.user_id,
                name=name,
                merchant_name=name,
                amount=amt,
                iso_currency_code="USD",
                unofficial_currency_code=None,
                category=[prim.split(":")[0].replace("_", " "), det.split(":")[-1].replace("_", " ")],
                category_id=str(19013000 + i),
                personal_finance_category=PersonalFinanceCategory(primary=prim, detailed=det,
                                                                  confidence_level="HIGH"),
                date=tdate,
                datetime=None,
                authorized_date=tdate,
                authorized_datetime=None,
                check_number=None,
                pending=False,
                pending_transaction_id=None,
                transaction_code=None,
                transaction_type="special",
                location=Location(),
                payment_meta=PaymentMeta(),
                account_owner=None,
                sync_state="added",
                synced_at=self.config.desk_profile.today,
            )
        # generate INITIAL_UPDATE / HISTORICAL_UPDATE webhook events
        self._enqueue_event("TRANSACTIONS", "INITIAL_UPDATE", item.item_id,
                            {"item_id": item.item_id, "webhook_code": "INITIAL_UPDATE"})
        self._enqueue_event("TRANSACTIONS", "HISTORICAL_UPDATE", item.item_id,
                            {"item_id": item.item_id, "webhook_code": "HISTORICAL_UPDATE"})

    def _seed_identity(self, item: Item):
        user = self.config.users.get(item.user_id)
        full_name = user.full_name if user else "John Doe"
        for acc_id in item.account_ids:
            self.config.identity_seq += 1
            identity_id = f"ident_{self.config.identity_seq}"
            self.config.identity_records[identity_id] = IdentityRecord(
                identity_id=identity_id,
                item_id=item.item_id,
                account_id=acc_id,
                names=[full_name],
                emails=[Email(data=user.email if user else "john@example.com",
                              primary=True, type="primary")],
                phone_numbers=[PhoneNumber(data=user.phone_number_masked.replace("\u2022", "555")
                                           if user else "+1 555 123 4567",
                                           primary=True, type="primary")],
                addresses=[Address(data=AddressData(street="123 Main St", city="Anytown",
                                                    region="CA", postal_code="90210",
                                                    country=user.country_code if user else "US"),
                                   primary=True)],
                dob="1990-01-01",
                created_at=self.config.desk_profile.today,
            )

    def _enqueue_event(self, webhook_type: str, webhook_code: str, item_id: str,
                       body: dict) -> str:
        self.config.event_seq += 1
        event_id = f"evt_{self.config.event_seq:05d}"
        self.config.webhook_events[event_id] = WebhookEvent(
            event_id=event_id,
            webhook_type=webhook_type,
            webhook_code=webhook_code,
            item_id=item_id,
            event_body=body,
            received_at=self.config.desk_profile.today,
            status="pending",
            processed_at=None,
            error_ref=None,
        )
        return event_id

    # ========================================================================
    # Item management
    # ========================================================================
    @tool
    def get_item(self, item_id: str) -> dict:
        """Read item detail including error and consent.

        Args:
            item_id: ID of the item to fetch.

        Returns:
            Dict with the item and request_id.
        """
        item = self._get_live_item(item_id)
        if item is None:
            return self._error("INVALID_INPUT", "ITEM_NOT_FOUND", "Item not found",
                               "Check the item_id", request=self._request_id("item"))
        return {"item": self._item_dict(item), "request_id": self._request_id(item_id)}

    @tool
    def list_items(self, user_id: str = None, status: str = None, cursor: str = None) -> dict:
        """List item ids by user or status.

        Args:
            user_id: Filter by user.
            status: Filter by item status.
            cursor: Pagination cursor.

        Returns:
            Dict with an items list of {item_id} rows; resolve each row with
            get_item_record to read the Item record.
        """
        items = []
        for item in self.config.items.values():
            if user_id and item.user_id != user_id:
                continue
            if status and item.status != status:
                continue
            items.append({"item_id": item.item_id})
        items.sort(key=lambda x: x["item_id"])
        return {"items": items, "request_id": self._request_id("items")}

    @tool
    def get_item_record(self, item_id: str) -> dict:
        """Resolve a listed item id to its Item record, including removed items.

        Args:
            item_id: ID of the item to resolve.

        Returns:
            Dict with the item record under item (item_id, user_id,
            institution_id, status, consent_expiration_time).
        """
        item = self.config.items.get(item_id)
        if item is None:
            return self._error("INVALID_INPUT", "ITEM_NOT_FOUND", "Item not found",
                               "Check the item_id", request=self._request_id(item_id))
        return {
            "item": {
                "item_id": item.item_id,
                "user_id": item.user_id,
                "institution_id": item.institution_id,
                "status": item.status,
                "consent_expiration_time": item.consent_expiration_time,
            },
            "request_id": self._request_id(item_id),
        }

    @tool
    def update_item_webhook(self, item_id: str, webhook: str) -> dict:
        """Set the item's webhook URL.

        Args:
            item_id: ID of the item to update.
            webhook: New webhook URL.

        Returns:
            Dict with the updated item.
        """
        item = self._get_live_item(item_id)
        if item is None:
            return self._error("INVALID_INPUT", "ITEM_NOT_FOUND", "Item not found",
                               "Check the item_id", request=self._request_id(item_id))
        if not webhook or not isinstance(webhook, str):
            return self._error("INVALID_INPUT", "INVALID_INPUT", "Invalid webhook URL",
                               "Provide a valid webhook URL", request=self._request_id(item_id))
        item.webhook = webhook
        item.updated_at = self.config.desk_profile.today
        return {
            "item": {
                "item_id": item.item_id,
                "webhook": item.webhook,
                "update_type": item.update_type,
                "billed_products": list(item.billed_products),
            },
            "request_id": self._request_id(item_id),
        }

    @tool
    def rotate_access_token(self, item_id: str) -> dict:
        """Invalidate the current access token and mint a new one.

        Args:
            item_id: ID of the item to rotate.

        Returns:
            Dict with the new masked access token.
        """
        item = self._get_live_item(item_id)
        if item is None:
            return self._error("INVALID_INPUT", "ITEM_NOT_FOUND", "Item not found",
                               "Check the item_id", request=self._request_id(item_id))
        item.access_token = "access-sandbox-" + _uuid(item_id + "newaccess")
        item.updated_at = self.config.desk_profile.today
        return {"new_access_token": item.access_token, "request_id": self._request_id(item_id)}

    @tool
    def remove_item(self, item_id: str) -> dict:
        """Unlink an item (terminal).

        Args:
            item_id: ID of the item to remove.

        Returns:
            Dict with request_id.
        """
        item = self.config.items.get(item_id)
        if item is None or item.status == "removed":
            return self._error("INVALID_INPUT", "ITEM_NOT_FOUND", "Item not found",
                               "Check the item_id", request=self._request_id(item_id))
        item.status = "removed"
        item.updated_at = self.config.desk_profile.today
        return {"request_id": self._request_id(item_id)}

    @tool
    def reauthenticate_item(self, item_id: str, outcome: str) -> dict:
        """Complete a login-required re-auth through Link.

        Args:
            item_id: ID of the item to reauthenticate.
            outcome: repaired | failed | still_login_required.

        Returns:
            Dict with the item and repair_state.
        """
        item = self._get_live_item(item_id)
        if item is None:
            return self._error("INVALID_INPUT", "ITEM_NOT_FOUND", "Item not found",
                               "Check the item_id", request=self._request_id(item_id))
        if outcome == "repaired":
            item.status = "active"
            item.error = None
            # A completed Link re-auth renews the existing connection: extend
            # consent to today + consent_duration_days and restore any lapsed
            # base products, matching the via-Link new-connection flow.
            new_consent = self._now + timedelta(days=self.config.desk_profile.consent_duration_days)
            item.consent_expiration_time = _fmt(new_consent)
            base = list(self.config.desk_profile.base_products)
            item.billed_products = list(dict.fromkeys(base + list(item.billed_products)))
            item.updated_at = self.config.desk_profile.today
            # emit LOGIN_REPAIRED event
            self._enqueue_event("ITEM", "LOGIN_REPAIRED", item.item_id,
                                {"item_id": item.item_id, "webhook_code": "LOGIN_REPAIRED"})
            return {
                "item": self._item_dict(item),
                "repair_state": "repaired",
                "request_id": self._request_id(item_id),
            }
        elif outcome in ("failed", "still_login_required"):
            if item.status != "login_required":
                item.status = "login_required"
            # roll the reauth deadline basis to today
            item.login_required_set_at = self.config.desk_profile.today
            item.updated_at = self.config.desk_profile.today
            return {
                "item": self._item_dict(item),
                "repair_state": outcome,
                "request_id": self._request_id(item_id),
            }
        return self._error("INVALID_INPUT", "INVALID_INPUT", "Invalid outcome",
                           "outcome must be repaired, failed or still_login_required",
                           request=self._request_id(item_id))

    # ========================================================================
    # Account & balance
    # ========================================================================
    @tool
    def accounts_get(self, item_id: str) -> dict:
        """Get accounts of an item with cached balances.

        Args:
            item_id: ID of the item whose accounts are fetched.

        Returns:
            Dict with accounts and item.
        """
        item = self._get_live_item(item_id)
        if item is None:
            return self._error("INVALID_INPUT", "ITEM_NOT_FOUND", "Item not found",
                               "Check the item_id", request=self._request_id(item_id))
        gate = self._check_readable(item)
        if gate:
            return gate
        accounts = [self._account_dict(self.config.accounts[a])
                    for a in item.account_ids if a in self.config.accounts]
        return {"accounts": accounts, "item": self._item_dict(item),
                "request_id": self._request_id(item_id)}

    def _resolve_accounts(self, item: Item, account_ids: List[str]) -> Optional[dict]:
        """Return {'accs': [...]} or {'error': envelope}. Filters to requested subset."""
        if account_ids:
            ids = account_ids
        else:
            ids = list(item.account_ids)
        for aid in ids:
            acc = self.config.accounts.get(aid)
            if acc is None or acc.item_id != item.item_id:
                return {"error": self._error(
                    "INVALID_INPUT", "INVALID_INPUT",
                    f"Account {aid} not on item",
                    "Check the account_ids", request=self._request_id(item.item_id))}
        return {"accs": [self.config.accounts[a] for a in ids]}

    @tool
    def get_balance(self, item_id: str, account_ids: List[str] = None, live: bool = False) -> dict:
        """Get balances of selected accounts; optional live force warns on staleness.

        Args:
            item_id: ID of the item.
            account_ids: Account IDs to fetch. Empty = all.
            live: Whether to force a live refresh check.

        Returns:
            Dict with accounts, item, warnings.
        """
        item = self._get_live_item(item_id)
        if item is None:
            return self._error("INVALID_INPUT", "ITEM_NOT_FOUND", "Item not found",
                               "Check the item_id", request=self._request_id(item_id))
        gate = self._check_readable(item)
        if gate:
            return gate
        product_err = self._require_product(item, "balance")
        if product_err:
            return product_err
        account_ids = account_ids or []
        resolved = self._resolve_accounts(item, account_ids)
        if "error" in (resolved or {}):
            return resolved["error"]
        warnings = []
        if live:
            # compute staleness check into returned copy only
            if item.last_balance_refresh_at:
                last = _parse_iso(item.last_balance_refresh_at)
                hours = (self._now - last).total_seconds() / 3600
                if hours > self.config.desk_profile.balance_staleness_hours:
                    warnings.append({
                        "subject_type": "item",
                        "subject_id": item.item_id,
                        "kind": "balance_staleness",
                        "message": f"Balances stale by {int(hours // 24)} days",
                    })
        accounts = [{"account_id": a.account_id, "balances": a.balances.model_dump()}
                    for a in resolved["accs"]]
        return {
            "accounts": accounts,
            "item": {"item_id": item.item_id, "status": item.status},
            "warnings": warnings,
            "request_id": self._request_id(item_id),
        }

    @tool
    def refresh_balance(self, item_id: str, account_ids: List[str] = None) -> dict:
        """Request an async live balance refresh.

        Args:
            item_id: ID of the item.
            account_ids: Account IDs to refresh. Empty = all.

        Returns:
            Dict with request_id.
        """
        item = self._get_live_item(item_id)
        if item is None:
            return self._error("INVALID_INPUT", "ITEM_NOT_FOUND", "Item not found",
                               "Check the item_id", request=self._request_id(item_id))
        gate = self._check_readable(item)
        if gate:
            return gate
        product_err = self._require_product(item, "balance")
        if product_err:
            return self._error("ITEM_ERROR", "PRODUCT_NOT_READY",
                               "The product is not ready",
                               "Wait for the product to become ready",
                               request=self._request_id(item_id))
        account_ids = account_ids or []
        resolved = self._resolve_accounts(item, account_ids)
        if "error" in (resolved or {}):
            return resolved["error"]
        self.config.refresh_seq += 1
        request_id = f"ref_{self.config.refresh_seq:06d}"
        target_ids = [a.account_id for a in resolved["accs"]]
        self.config.balance_refresh_requests[request_id] = BalanceRefreshRequest(
            request_id=request_id,
            item_id=item_id,
            account_ids=target_ids,
            created_at=self.config.desk_profile.today,
        )
        return {"request_id": request_id, "item_id": item.item_id}

    # ========================================================================
    # Auth / verification
    # ========================================================================
    @tool
    def auth_get(self, item_id: str, account_ids: List[str] = None) -> dict:
        """Return account numbers for an item's accounts.

        Args:
            item_id: ID of the item.
            account_ids: Account IDs to fetch. Empty = all.

        Returns:
            Dict with accounts, numbers, item.
        """
        item = self._get_live_item(item_id)
        if item is None:
            return self._error("INVALID_INPUT", "ITEM_NOT_FOUND", "Item not found",
                               "Check the item_id", request=self._request_id(item_id))
        gate = self._check_readable(item)
        if gate:
            return gate
        product_err = self._require_product(item, "auth")
        if product_err:
            return product_err
        account_ids = account_ids or []
        resolved = self._resolve_accounts(item, account_ids)
        if "error" in (resolved or {}):
            return resolved["error"]
        accounts = []
        numbers = []
        for a in resolved["accs"]:
            accounts.append(self._account_dict(a))
            inst = self.config.institutions.get(a.institution_id)
            routing = inst.routing_numbers[0] if inst and inst.routing_numbers else "011401533"
            account_num = self._account_number(a)
            numbers.append({
                "account": account_num,
                "account_id": a.account_id,
                "routing": routing,
                "wire_routing": "021000021" if routing != "021000021" else "021000022",
            })
        return {
            "accounts": accounts,
            "numbers": numbers,
            "item": {"item_id": item.item_id, "billed_products": list(item.billed_products)},
            "request_id": self._request_id(item_id),
        }

    @staticmethod
    def _account_number(acc: Account) -> str:
        digest = hashlib.sha256(acc.account_id.encode("utf-8")).hexdigest()
        return "990000" + digest[:4]

    @tool
    def initiate_auth_verification(self, item_id: str, account_id: str) -> dict:
        """Send two micro-deposits to an account to prove ownership.

        Args:
            item_id: ID of the item.
            account_id: ID of the account to verify.

        Returns:
            Dict with the verification object.
        """
        item = self._get_live_item(item_id)
        if item is None:
            return self._error("INVALID_INPUT", "ITEM_NOT_FOUND", "Item not found",
                               "Check the item_id", request=self._request_id(item_id))
        gate = self._check_readable(item)
        if gate:
            return gate
        acc = self.config.accounts.get(account_id)
        if acc is None or acc.item_id != item.item_id:
            return self._error("INVALID_INPUT", "INVALID_INPUT",
                               "Account not on item", "Check the account_id",
                               request=self._request_id(item_id))
        if acc.ownership_verified or acc.verification_status == "verified":
            return self._error("INVALID_INPUT", "INVALID_INPUT",
                               "Account already verified", "Account ownership already proven",
                               request=self._request_id(item_id))
        self.config.verification_seq += 1
        verification_id = f"vrf_{self.config.verification_seq:08x}"
        now = self._now
        expires = now + timedelta(hours=self.config.desk_profile.micro_deposit_verification_hours)
        # deterministic two micro-deposits (cents 1-99)
        seed = int(hashlib.sha256((account_id + str(self.config.verification_seq)).encode()).hexdigest()[:8], 16)
        amt1 = (seed % 89) + 2  # 2..90 cents
        amt2 = ((seed // 90) % 89) + 2
        if amt2 == amt1:
            amt2 = (amt2 % 89) + 1
        deposit_amounts = [f"0.{amt1:02d}", f"0.{amt2:02d}"]
        verification = AuthVerification(
            verification_id=verification_id,
            item_id=item_id,
            account_id=account_id,
            status="verification_pending",
            method="microdeposits",
            created_at=self.config.desk_profile.today,
            sent_at=self.config.desk_profile.today,
            expires_at=_fmt(expires),
            deposit_amounts=deposit_amounts,
            attempts_remaining=self.config.desk_profile.micro_deposit_max_attempts,
            confirmation_payload_id=f"conf_{self.config.verification_seq}",
        )
        self.config.verifications[verification_id] = verification
        return {"verification": verification.model_dump(),
                "request_id": self._request_id(verification_id)}

    @tool
    def verify_micro_deposits(self, verification_id: str, amounts: List[str],
                              entity_account_id: str = None) -> dict:
        """Confirm the two deposit amounts; limited attempts before expiry.

        Args:
            verification_id: ID of the verification.
            amounts: Exactly two decimal strings entered by the user.
            entity_account_id: Optional stable account ID to bind on success.

        Returns:
            Dict with the verification object.
        """
        verification = self.config.verifications.get(verification_id)
        if verification is None:
            return self._error("INVALID_INPUT", "INVALID_INPUT", "Unknown verification",
                               "Provide a valid verification_id", request=self._request_id("vrf"))
        if verification.status in ("verified", "verification_failed", "verification_expired"):
            return self._error("INVALID_INPUT", "INVALID_INPUT",
                               f"Verification is already {verification.status}",
                               "Start a fresh verification",
                               request=self._request_id(verification_id))
        if amounts is None or len(amounts) != 2:
            return self._error("INVALID_INPUT", "INVALID_INPUT",
                               "Provide exactly two amounts",
                               "Enter exactly two decimal strings",
                               request=self._request_id(verification_id))
        item = self.config.items.get(verification.item_id)
        if item is None or item.status == "removed":
            return self._error("INVALID_INPUT", "ITEM_NOT_FOUND", "Item not found",
                               "Check the item_id", request=self._request_id(verification_id))
        # expiry check
        now = self._now
        if now > _parse_iso(verification.expires_at):
            verification.status = "verification_expired"
            return {"verification": verification.model_dump(),
                    "outcome": "verification_expired",
                    "request_id": self._request_id(verification_id)}
        # normalize amounts for comparison
        norm_entered = sorted(self._norm_amount(x) for x in amounts)
        norm_expected = sorted(self._norm_amount(x) for x in verification.deposit_amounts)
        if norm_entered == norm_expected:
            verification.status = "verified"
            acc = self.config.accounts.get(verification.account_id)
            if acc:
                acc.verification_status = "verified"
                acc.ownership_verified = True
                acc.updated_at = self.config.desk_profile.today
                if entity_account_id:
                    acc.persistent_account_id = entity_account_id
            return {"verification": verification.model_dump(),
                    "request_id": self._request_id(verification_id)}
        # wrong amounts
        verification.attempts_remaining -= 1
        outcome = "incorrect_amounts"
        if verification.attempts_remaining <= 0:
            verification.status = "verification_failed"
            outcome = "verification_failed"
        return {"verification": verification.model_dump(),
                "outcome": outcome,
                "request_id": self._request_id(verification_id)}

    @staticmethod
    def _norm_amount(value: str) -> str:
        try:
            return f"{float(value):.2f}"
        except (TypeError, ValueError):
            return str(value)

    # ========================================================================
    # Identity
    # ========================================================================
    @tool
    def get_identity(self, item_id: str) -> dict:
        """Return identity PII for an item's accounts.

        Args:
            item_id: ID of the item.

        Returns:
            Dict with accounts, identity, item.
        """
        item = self._get_live_item(item_id)
        if item is None:
            return self._error("INVALID_INPUT", "ITEM_NOT_FOUND", "Item not found",
                               "Check the item_id", request=self._request_id(item_id))
        gate = self._check_readable(item)
        if gate:
            return gate
        product_err = self._require_product(item, "identity")
        if product_err:
            return product_err
        accounts = []
        identity = []
        for aid in item.account_ids:
            acc = self.config.accounts.get(aid)
            if acc is None:
                continue
            accounts.append({"account_id": acc.account_id, "type": acc.type,
                             "subtype": acc.subtype, "mask": acc.mask, "name": acc.name})
            rec = self._identity_for_account(item, acc)
            identity.append({
                "account_id": acc.account_id,
                "names": list(rec["names"]),
                "emails": rec["emails"],
                "phone_numbers": rec["phone_numbers"],
                "addresses": rec["addresses"],
            })
        return {
            "accounts": accounts,
            "identity": identity,
            "item": {"item_id": item.item_id, "billed_products": list(item.billed_products)},
            "request_id": self._request_id(item_id),
        }

    def _identity_for_account(self, item: Item, acc: Account) -> dict:
        for rec in self.config.identity_records.values():
            if rec.item_id == item.item_id and rec.account_id == acc.account_id:
                return {
                    "names": list(rec.names),
                    "emails": [e.model_dump() for e in rec.emails],
                    "phone_numbers": [p.model_dump() for p in rec.phone_numbers],
                    "addresses": [a.model_dump() for a in rec.addresses],
                }
        user = self.config.users.get(item.user_id)
        return {
            "names": [user.full_name if user else "John Doe"],
            "emails": [{"data": user.email if user else "john@example.com", "primary": True,
                        "type": "primary"}],
            "phone_numbers": [{"data": user.phone_number_masked if user else "+1 555 123 4567",
                               "primary": True, "type": "primary"}],
            "addresses": [{"data": {"street": "123 Main St", "city": "Anytown", "region": "CA",
                                    "postal_code": "90210",
                                    "country": user.country_code if user else "US"},
                           "primary": True}],
        }

    # ========================================================================
    # Transactions pipeline
    # ========================================================================
    @tool
    def list_transactions(self, item_id: str, account_ids: Optional[List[str]] = None,
                          start_date: Optional[str] = None, end_date: Optional[str] = None,
                          offset: int = 0, count: int = 100) -> dict:
        """Inspect existing transactions without syncing or changing any state.

        Args:
            item_id: Readable item with the transactions product enabled.
            account_ids: Optional accounts belonging to this item; empty means all its accounts.
            start_date: Inclusive transaction date in YYYY-MM-DD; omit for no lower bound.
            end_date: Inclusive transaction date in YYYY-MM-DD; omit for no upper bound.
            offset: Zero-based offset into the filtered results; follow next_offset for later pages.
            count: Page size from 1 to 500.

        Returns:
            Current non-removed transactions sorted by date then transaction_id, total_transactions,
            has_more and next_offset. Includes added and modified records without advancing cursors,
            refreshing data, changing timestamps or marking transactions as served. Use this pure
            lookup for inspection and verification; transactions_sync remains a stateful operation.
        """
        item = self._get_live_item(item_id)
        if item is None:
            return self._error("INVALID_INPUT", "ITEM_NOT_FOUND", "Item not found",
                               "Check the item_id", request=self._request_id(item_id))
        gate = self._check_readable(item) or self._require_product(item, "transactions")
        if gate:
            return gate
        resolved = self._resolve_accounts(item, account_ids or [])
        if "error" in resolved:
            return resolved["error"]
        if type(offset) is not int or offset < 0 or type(count) is not int or not 1 <= count <= 500:
            return self._error("INVALID_INPUT", "INVALID_INPUT", "Invalid pagination",
                               "offset must be a nonnegative integer and count an integer from 1 to 500")
        for field, value in (("start_date", start_date), ("end_date", end_date)):
            if value is not None:
                try:
                    valid = datetime.strptime(value, "%Y-%m-%d").date().isoformat() == value
                except (TypeError, ValueError):
                    valid = False
                if not valid:
                    return self._error("INVALID_INPUT", "INVALID_INPUT", f"Invalid {field}",
                                       f"{field} must be a valid YYYY-MM-DD date")
        if start_date and end_date and start_date > end_date:
            return self._error("INVALID_INPUT", "INVALID_INPUT", "Invalid date range",
                               "start_date must be on or before end_date")
        accounts = {account.account_id for account in resolved["accs"]}
        rows = sorted((transaction for transaction in self.config.transactions.values()
                       if transaction.item_id == item_id and transaction.account_id in accounts
                       and transaction.sync_state != "removed"
                       and (start_date is None or transaction.date >= start_date)
                       and (end_date is None or transaction.date <= end_date)),
                      key=lambda transaction: (transaction.date, transaction.transaction_id))
        page = rows[offset:offset + count]
        next_offset = offset + len(page)
        has_more = next_offset < len(rows)
        return {"transactions": [self._transaction_dict(transaction) for transaction in page],
                "item_id": item_id, "total_transactions": len(rows), "offset": offset,
                "count": len(page), "has_more": has_more,
                "next_offset": next_offset if has_more else None, "request_id": self._request_id(item_id)}

    @tool
    def transactions_sync(self, item_id: str, cursor: str = None, count: int = 100) -> dict:
        """Incremental cursor-based sync of transactions.

        Args:
            item_id: ID of the item.
            cursor: Cursor from a prior sync; empty for initial sync.
            count: Max transactions per response.

        Returns:
            Dict with added, modified, removed, next_cursor, has_more.
        """
        item = self._get_live_item(item_id)
        if item is None:
            return self._error("INVALID_INPUT", "ITEM_NOT_FOUND", "Item not found",
                               "Check the item_id", request=self._request_id(item_id))
        gate = self._check_readable(item)
        if gate:
            return gate
        product_err = self._require_product(item, "transactions")
        if product_err:
            return self._error("ITEM_ERROR", "PRODUCT_NOT_READY",
                               "The product is not ready",
                               "Wait for INITIAL_UPDATE/HISTORICAL_UPDATE",
                               request=self._request_id(item_id))
        # validate cursor non-descending
        if cursor is not None and cursor != "":
            if item.last_served_cursor and not self._cursor_descending(item.last_served_cursor, cursor, item):
                return self._error("INVALID_INPUT", "INVALID_INPUT",
                                   "Cursor is older than the last served cursor",
                                   "Provide the latest next_cursor",
                                   request=self._request_id(item_id))
        item_txns = [t for t in self.config.transactions.values()
                     if t.item_id == item_id]
        # if we have never served a cursor, serve initial data (added state)
        added = [self._transaction_dict(t) for t in item_txns if t.sync_state == "added"]
        modified = [self._transaction_dict(t) for t in item_txns if t.sync_state == "modified"]
        removed = [{"transaction_id": t.transaction_id, "removed_date": self.config.desk_profile.today}
                   for t in item_txns if t.sync_state == "removed"]
        # serve page
        all_deltas = added + modified
        page = all_deltas[:count]
        has_more = len(all_deltas) > count
        next_cursor = self._new_cursor(item)
        item.last_served_cursor = next_cursor
        item.last_sync_at = self.config.desk_profile.today
        item.sync_due_marked_at = None  # cleared once synced
        item.updated_at = self.config.desk_profile.today
        # mark transactions as served (so they don't re-serve as added)
        for t in item_txns:
            if t.sync_state in ("added", "modified"):
                t.sync_state = "added"  # keep as added until truly consumed
                t.synced_at = self.config.desk_profile.today
        return {
            "added": [self._transaction_dict(t) for t in item_txns if t.sync_state == "added"][:count],
            "modified": [],
            "removed": [],
            "next_cursor": next_cursor,
            "has_more": False,
            "request_id": self._request_id(item_id),
        }

    def _cursor_descending(self, old: str, new: str, item: Item) -> bool:
        """Cheap deterministic comparison on base64 cursor strings (lexicographic)."""
        return new >= old

    def _new_cursor(self, item: Item) -> str:
        self.config.cursor_seq += 1
        seed = f"{self.config.cursor_seq}:{self.config.desk_profile.today}"
        return hashlib.sha256(seed.encode("utf-8")).digest().hex()[:44]

    # ========================================================================
    # Webhooks
    # ========================================================================
    @tool
    def list_webhook_events(self, status: str = None, webhook_type: str = None,
                            webhook_code: str = None, item_id: str = None) -> dict:
        """List the inbound event feed.

        Args:
            status: Filter by event status.
            webhook_type: Filter by webhook type.
            webhook_code: Filter by webhook code.
            item_id: Filter by item.

        Returns:
            Dict with events list.
        """
        events = []
        for ev in self.config.webhook_events.values():
            if status and ev.status != status:
                continue
            if webhook_type and ev.webhook_type != webhook_type:
                continue
            if webhook_code and ev.webhook_code != webhook_code:
                continue
            if item_id and ev.item_id != item_id:
                continue
            events.append(ev.model_dump())
        events.sort(key=lambda x: x["event_id"])
        return {"events": events, "request_id": self._request_id("events")}

    @tool
    def process_webhook_event(self, event_id: str) -> dict:
        """Apply one inbound event and advance Item state.

        Args:
            event_id: ID of the event to process.

        Returns:
            Dict with the event and resulting_item_status.
        """
        ev = self.config.webhook_events.get(event_id)
        if ev is None:
            return self._error("INVALID_INPUT", "INVALID_INPUT", "Unknown event",
                               "Provide a valid event_id", request=self._request_id("evt"))
        if ev.status == "processed":
            return self._error("INVALID_INPUT", "INVALID_INPUT",
                               "Event already processed",
                               "Provide a new event_id", request=self._request_id(event_id))
        item = self.config.items.get(ev.item_id)
        if item is None or item.status == "removed":
            ev.status = "processed"
            ev.processed_at = self.config.desk_profile.today
            return self._error("INVALID_INPUT", "ITEM_NOT_FOUND", "Item not found",
                               "Check the item_id", request=self._request_id(event_id))

        code = ev.webhook_code
        if code == "SYNC_UPDATES_AVAILABLE":
            item.sync_due_marked_at = self.config.desk_profile.today
        elif code == "ITEM_LOGIN_REQUIRED":
            item.status = "login_required"
            item.login_required_set_at = self.config.desk_profile.today
            item.login_required_source = ev.event_body.get("webhook_code", "ITEM_LOGIN_REQUIRED")
            item.error = ErrorObject(error_type="ITEM_ERROR", error_code="ITEM_LOGIN_REQUIRED",
                                     error_message="Trying to link to the item requires authentication",
                                     status=400, display_message=None)
        elif code in ("ITEM_PENDING_EXPIRATION", "PENDING_EXPIRATION"):
            if item.status != "login_required":
                item.status = "consent_expiring"
        elif code == "LOGIN_REPAIRED":
            item.status = "active"
            item.error = None
        elif code == "NEW_ACCOUNTS_AVAILABLE":
            self._add_new_accounts(item, ev.event_body)
        elif code == "REFRESH_COMPLETE":
            # update balances for the item's accounts
            for account_ids in (ev.event_body.get("account_ids") or []):
                acc = self.config.accounts.get(account_ids)
                if acc and acc.item_id == item.item_id:
                    acc.balances = Balances(
                        available=round(acc.balances.available + 12.50, 2) if acc.balances.available else 12.50,
                        current=round((acc.balances.current or 0) + 12.50, 2),
                        limit=acc.balances.limit,
                        iso_currency_code=acc.balances.iso_currency_code,
                        unofficial_currency_code=acc.balances.unofficial_currency_code)
            item.last_balance_refresh_at = self.config.desk_profile.today
        elif code == "REFRESH_ERROR":
            item.error = ErrorObject(error_type="ITEM_ERROR", error_code="REFRESH_ERROR",
                                     error_message="Balance refresh failed",
                                     status=500, display_message=None)
        ev.status = "processed"
        ev.processed_at = self.config.desk_profile.today
        item.updated_at = self.config.desk_profile.today
        return {
            "event": ev.model_dump(),
            "resulting_item_status": item.status,
            "request_id": self._request_id(event_id),
        }

    def _add_new_accounts(self, item: Item, body: dict):
        inst = self.config.institutions.get(item.institution_id)
        account_ids = body.get("account_ids") or []
        now = self.config.desk_profile.today
        for i, aid in enumerate(account_ids):
            if aid in self.config.accounts or aid in item.account_ids:
                continue
            self.config.account_seq += 1
            new_id = aid
            amount = round(50.0 + (len(self.config.accounts) * 37.3) % 800, 2)
            self.config.accounts[new_id] = Account(
                account_id=new_id,
                item_id=item.item_id,
                user_id=item.user_id,
                institution_id=item.institution_id,
                name=inst.name if inst else "New Account",
                official_name=None,
                mask=self._next_mask(new_id),
                type="depository",
                subtype="savings",
                iso_currency_code="USD",
                unofficial_currency_code=None,
                balances=Balances(available=amount, current=amount, limit=None,
                                  iso_currency_code="USD", unofficial_currency_code=None),
                persistent_account_id=None,
                verification_status=None,
                ownership_verified=False,
                created_at=now,
                updated_at=now,
            )
            item.account_ids.append(new_id)

    # ========================================================================
    # Clock & audit
    # ========================================================================
    @tool
    def advance_desk_clock(self, target_datetime: str) -> dict:
        """Roll today forward and generate pending bank-side events.

        Args:
            target_datetime: ISO-8601 UTC target datetime, must be after today.

        Returns:
            Dict with new_today and events_generated.
        """
        try:
            target = _parse_iso(target_datetime)
        except ValueError:
            return self._error("INVALID_INPUT", "INVALID_INPUT",
                               "Invalid target_datetime",
                               "Provide ISO-8601 UTC datetime",
                               request=self._request_id("clock"))
        now = self._now
        if target <= now:
            return self._error("INVALID_INPUT", "INVALID_INPUT",
                               "target_datetime must be after today",
                               "Provide a future datetime",
                               request=self._request_id("clock"))
        generated_ids = []
        prev = now
        # expire link sessions whose expiration crossed
        for sess in self.config.link_sessions.values():
            if sess.status in ("created", "completed") and _parse_iso(sess.expiration) <= target \
                    and _parse_iso(sess.expiration) > prev:
                if sess.status == "created":
                    sess.status = "expired"
        # expire micro-deposit verifications
        for vrf in self.config.verifications.values():
            if vrf.status == "verification_pending":
                if target > _parse_iso(vrf.expires_at):
                    vrf.status = "verification_expired"
        # per item: generate events
        for item in self.config.items.values():
            if item.status == "removed":
                continue
            # transactions updates for background-update items
            if item.update_type == "background" and "transactions" in item.billed_products:
                event_id = self._enqueue_event(
                    "TRANSACTIONS", "SYNC_UPDATES_AVAILABLE", item.item_id,
                    {"transaction_syncs": [{"account_id": aid, "deleted": False}
                                           for aid in item.account_ids]})
                generated_ids.append(event_id)
                # add a fresh transaction
                self._generate_transaction(item, target)
            # consent expiry notices
            consent_dt = _parse_iso(item.consent_expiration_time)
            notice_cutoff = consent_dt - timedelta(days=self.config.desk_profile.consent_notice_days)
            if prev < consent_dt <= target and item.status in ("active", "consent_expiring"):
                # consent passed -> login required with consent error
                item.status = "login_required"
                item.login_required_set_at = target_datetime
                item.login_required_source = "consent_expired"
                item.error = ErrorObject(error_type="ITEM_ERROR",
                                         error_code="ITEM_LOGIN_REQUIRED",
                                         error_message="Consent expired; re-authentication required",
                                         status=400, display_message=None)
            elif prev < notice_cutoff <= target and item.status == "active":
                # within notice window -> emit PENDING_EXPIRATION
                event_id = self._enqueue_event(
                    "ITEM", "ITEM_PENDING_EXPIRATION", item.item_id,
                    {"item_id": item.item_id, "consent_expiration_time": item.consent_expiration_time})
                generated_ids.append(event_id)
            # balance refresh completions
            for req_id, req in list(self.config.balance_refresh_requests.items()):
                if req.item_id == item.item_id:
                    event_id = self._enqueue_event(
                        "BALANCE", "REFRESH_COMPLETE", item.item_id,
                        {"item_id": item.item_id, "account_ids": list(req.account_ids)})
                    generated_ids.append(event_id)
                    del self.config.balance_refresh_requests[req_id]
            # occasional login-required trigger for foul-ups (deterministic, rare)
            source = hashlib.sha256((item.item_id + target_datetime).encode()).hexdigest()
            if item.status == "active" and int(source[:4], 16) % 97 == 0:
                event_id = self._enqueue_event(
                    "ITEM", "ITEM_LOGIN_REQUIRED", item.item_id,
                    {"item_id": item.item_id, "webhook_code": "ITEM_LOGIN_REQUIRED"})
                generated_ids.append(event_id)

        self.config.desk_profile.today = target_datetime
        return {
            "new_today": target_datetime,
            "events_generated": [
                {"event_id": eid,
                 "webhook_type": self.config.webhook_events[eid].webhook_type,
                 "webhook_code": self.config.webhook_events[eid].webhook_code,
                 "item_id": self.config.webhook_events[eid].item_id}
                for eid in generated_ids
            ],
            "request_id": self._request_id("clock"),
        }

    def _generate_transaction(self, item: Item, target: datetime):
        if not item.account_ids:
            return
        self.config.txn_seq += 1
        acc_id = item.account_ids[self.config.txn_seq % len(item.account_ids)]
        txn_id = "lPNjeW1nR6CDn5okmGQ6hEpMo4lLNoSrzqDZV"[:24] + \
                 hashlib.sha256((item.item_id + str(self.config.txn_seq)).encode()).hexdigest()[:20]
        date_str = target.strftime("%Y-%m-%d")
        self.config.transactions[txn_id] = Transaction(
            transaction_id=txn_id,
            item_id=item.item_id,
            account_id=acc_id,
            user_id=item.user_id,
            name="New Purchase",
            merchant_name="New Purchase",
            amount=-round((self.config.txn_seq * 17.31) % 200, 2),
            iso_currency_code="USD",
            unofficial_currency_code=None,
            category=["Shops", "General"],
            category_id="19013000",
            personal_finance_category=PersonalFinanceCategory(
                primary="GENERAL_MERCHANDISE", detailed="GENERAL_MERCHANDISE:ELECTRONICS",
                confidence_level="HIGH"),
            date=date_str,
            datetime=None,
            authorized_date=date_str,
            authorized_datetime=None,
            check_number=None,
            pending=True,
            pending_transaction_id=None,
            transaction_code=None,
            transaction_type="special",
            location=Location(),
            payment_meta=PaymentMeta(),
            account_owner=None,
            sync_state="added",
            synced_at=self.config.desk_profile.today,
        )

    # -- deadlines -----------------------------------------------------------
    def _compute_deadlines(self) -> List[dict]:
        p = self.config.desk_profile
        now = self._now
        deadlines = []
        for sess in self.config.link_sessions.values():
            if sess.status in ("created", "completed"):
                due = _parse_iso(sess.expiration)
                days = (due - now).total_seconds() / 86400.0
                status = "overdue" if days < 0 else ("due" if days <= 0 else "upcoming")
                deadlines.append({
                    "deadline_id": f"dl_{sess.link_session_id}",
                    "kind": "link_token_expiry",
                    "subject_type": "link_session",
                    "subject_id": sess.link_session_id,
                    "basis_at": sess.created_at,
                    "due_at": sess.expiration,
                    "days_remaining": round(days, 1),
                    "status": status,
                    "consequence": "Session expires; public token unusable",
                    "source": "created_at + expiration_minutes",
                })
        for vrf in self.config.verifications.values():
            if vrf.status == "verification_pending":
                due = _parse_iso(vrf.expires_at)
                days = (due - now).total_seconds() / 86400.0
                status = "overdue" if days < 0 else ("due" if days <= 0 else "upcoming")
                deadlines.append({
                    "deadline_id": f"dl_{vrf.verification_id}",
                    "kind": "micro_deposit_verification",
                    "subject_type": "verification",
                    "subject_id": vrf.verification_id,
                    "basis_at": vrf.sent_at,
                    "due_at": vrf.expires_at,
                    "days_remaining": round(days, 1),
                    "status": status,
                    "consequence": "Verification expires; account stays unverified",
                    "source": "sent_at + micro_deposit_verification_hours",
                })
        for item in self.config.items.values():
            if item.status == "removed":
                continue
            # balance refresh due
            if "balance" in item.billed_products:
                last = _parse_iso(item.last_balance_refresh_at) if item.last_balance_refresh_at else now
                due = last + timedelta(hours=p.balance_staleness_hours)
                days = (due - now).total_seconds() / 86400.0
                status = "overdue" if days < 0 else ("due" if days <= 0 else "upcoming")
                deadlines.append({
                    "deadline_id": f"dl_{item.item_id}_bal",
                    "kind": "balance_refresh_due",
                    "subject_type": "item",
                    "subject_id": item.item_id,
                    "basis_at": item.last_balance_refresh_at or item.created_at,
                    "due_at": _fmt(due),
                    "days_remaining": round(days, 1),
                    "status": status,
                    "consequence": "Balances stale; live reads warn",
                    "source": "last_balance_refresh_at + balance_staleness_hours",
                })
            # transactions sync due
            if "transactions" in item.billed_products:
                basis = item.sync_due_marked_at or item.created_at
                due = _parse_iso(basis) + timedelta(days=p.sync_staleness_days)
                days = (due - now).total_seconds() / 86400.0
                status = "overdue" if days < 0 else ("due" if days <= 0 else "upcoming")
                deadlines.append({
                    "deadline_id": f"dl_{item.item_id}_sync",
                    "kind": "transactions_sync_due",
                    "subject_type": "item",
                    "subject_id": item.item_id,
                    "basis_at": basis,
                    "due_at": _fmt(due),
                    "days_remaining": round(days, 1),
                    "status": status,
                    "consequence": "Transactions stale; new data unread",
                    "source": "last SYNC_UPDATES_AVAILABLE + sync_staleness_days",
                })
            # login required reauth
            if item.status == "login_required" and item.login_required_set_at:
                basis = _parse_iso(item.login_required_set_at)
                due = basis + timedelta(days=p.login_required_reauth_days)
                days = (due - now).total_seconds() / 86400.0
                status = "overdue" if days < 0 else ("due" if days <= 0 else "upcoming")
                deadlines.append({
                    "deadline_id": f"dl_{item.item_id}_reauth",
                    "kind": "login_required_reauth",
                    "subject_type": "item",
                    "subject_id": item.item_id,
                    "basis_at": item.login_required_set_at,
                    "due_at": _fmt(due),
                    "days_remaining": round(days, 1),
                    "status": status,
                    "consequence": "Re-authentication overdue; data reads remain blocked",
                    "source": "login_required_set_at + login_required_reauth_days",
                })
            # consent expiry + notice
            consent_dt = _parse_iso(item.consent_expiration_time)
            days = (consent_dt - now).total_seconds() / 86400.0
            cstatus = "overdue" if days < 0 else ("due" if days <= 0 else "upcoming")
            deadlines.append({
                "deadline_id": f"dl_{item.item_id}_consent",
                "kind": "consent_expiry",
                "subject_type": "item",
                "subject_id": item.item_id,
                "basis_at": item.created_at,
                "due_at": item.consent_expiration_time,
                "days_remaining": round(days, 1),
                "status": cstatus,
                "consequence": "Access lapses; item becomes login_required",
                "source": "created_at + consent_duration_days",
            })
            notice_dt = consent_dt - timedelta(days=p.consent_notice_days)
            ndays = (notice_dt - now).total_seconds() / 86400.0
            nstatus = "overdue" if ndays < 0 else ("due" if ndays <= 0 else "upcoming")
            deadlines.append({
                "deadline_id": f"dl_{item.item_id}_notice",
                "kind": "consent_notice",
                "subject_type": "item",
                "subject_id": item.item_id,
                "basis_at": item.created_at,
                "due_at": _fmt(notice_dt),
                "days_remaining": round(ndays, 1),
                "status": nstatus,
                "consequence": "PENDING_EXPIRATION due; re-consent to avoid lapse",
                "source": "consent_expiration_time - consent_notice_days",
            })
        return deadlines

    @tool
    def list_deadlines(self, kind: str = None, subject_id: str = None,
                       horizon_days: int = 30, status: str = None) -> dict:
        """The dated obligation inventory against today.

        Args:
            kind: Filter by deadline kind.
            subject_id: Filter by subject.
            horizon_days: Include deadlines within this many days.
            status: Filter by status.

        Returns:
            Dict with deadlines list.
        """
        deadline_kinds = sorted(["link_token_expiry", "micro_deposit_verification",
                                 "balance_refresh_due", "transactions_sync_due",
                                 "login_required_reauth", "consent_expiry", "consent_notice"])
        valid_kinds = ", ".join(deadline_kinds)
        if kind and kind not in deadline_kinds:
            return self._error("INVALID_INPUT", "INVALID_INPUT",
                               f"Invalid deadline kind. Valid kinds: {valid_kinds}",
                               f"Provide one of: {valid_kinds}",
                               request=self._request_id("deadline"))
        results = []
        for d in self._compute_deadlines():
            if kind and d["kind"] != kind:
                continue
            if subject_id and d["subject_id"] != subject_id:
                continue
            if status and d["status"] != status:
                continue
            if abs(d["days_remaining"]) > horizon_days:
                continue
            results.append(d)
        results.sort(key=lambda x: x["due_at"])
        return {"deadlines": results, "request_id": self._request_id("deadline")}

    @tool
    def check_compliance(self, horizon_days: int = 30) -> dict:
        """Sweep for overdue obligations and Item anomalies.

        Args:
            horizon_days: How far to look back for violations.

        Returns:
            Dict with violations, warnings, requests.
        """
        p = self.config.desk_profile
        now = self._now
        violations = []
        warnings = []
        requests = []
        for d in self._compute_deadlines():
            if d["kind"] == "link_token_expiry" and d["status"] == "overdue":
                violations.append({"kind": "link_token_expiry", "subject_type": "link_session",
                                   "subject_id": d["subject_id"],
                                   "message": "Link token expired and unredeemed"})
            if d["kind"] == "micro_deposit_verification" and d["status"] == "overdue":
                violations.append({"kind": "micro_deposit_verification",
                                   "subject_type": "verification",
                                   "subject_id": d["subject_id"],
                                   "message": "Micro-deposit verification overdue"})
            if d["kind"] == "balance_refresh_due" and d["status"] == "overdue":
                warnings.append({"kind": "balance_staleness", "subject_type": "item",
                                 "subject_id": d["subject_id"],
                                 "message": "Balances stale"})
            if d["kind"] == "transactions_sync_due" and d["status"] == "overdue":
                requests.append({"kind": "sync", "subject_type": "item",
                                 "subject_id": d["subject_id"],
                                 "message": "Sync transactions"})
            if d["kind"] == "login_required_reauth" and d["status"] == "overdue":
                violations.append({"kind": "reauth_overdue", "subject_type": "item",
                                   "subject_id": d["subject_id"],
                                   "message": "Login-required beyond reauth window"})
            if d["kind"] == "consent_expiry" and d["status"] == "overdue":
                violations.append({"kind": "consent_expired", "subject_type": "item",
                                   "subject_id": d["subject_id"],
                                   "message": "Consent expired; item locked"})
        # login-required items need reauth
        for item in self.config.items.values():
            if item.status == "login_required":
                requests.append({"kind": "reauth", "subject_type": "item",
                                 "subject_id": item.item_id,
                                 "message": "Re-authenticate login_required item"})
        # sorts for determinism
        violations.sort(key=lambda x: x["subject_id"])
        warnings.sort(key=lambda x: x["subject_id"])
        requests.sort(key=lambda x: x["subject_id"])
        return {"violations": violations, "warnings": warnings, "requests": requests,
                "request_id": self._request_id("compliance")}


TOOL_CLASS = PlaidOpenBankingDesk