from __future__ import annotations

from datetime import date, datetime
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------


class DeskProfile(BaseModel):
    """Program identity and seed for every derived clock."""
    profile_id: str = Field(default="dsk_1G4sYaIpkPZc3VQBaQnVOjkM", description="Program identity, dsk_ prefix.")
    program_name: str = Field(default="Acme Issuing", description="Issuer/program display name.")
    default_currency: str = Field(default="usd", description="Default program currency.")
    merchant_approval: bool = Field(default=True, description="Whether pending auths require operator approval.")
    card_activation_days: int = Field(default=90, ge=1, description="Window to activate an unactivated physical card.")
    dispute_evidence_days: int = Field(default=14, ge=1, description="Network deadline to submit dispute evidence.")
    statement_due_after_close_days: int = Field(default=14, ge=0, description="Days after statement close to settle.")
    settlement_funding_due_days: int = Field(default=2, ge=0, description="Funding due after settlement clearing date.")
    statement_schedule: str = Field(default="monthly", description="Statement cadence.")


class CardholderSpendingControls(BaseModel):
    """Default or card-level spending controls."""
    allowed_categories: List[str] = Field(default=[], description="Allowed MCC categories.")
    blocked_categories: List[str] = Field(default=[], description="Blocked MCC categories.")
    spending_limits: List[dict] = Field(default=[], description="Spending limit rules.")


class BillingAddress(BaseModel):
    """Billing address block."""
    city: Optional[str] = Field(default=None, description="City.")
    country: Optional[str] = Field(default=None, description="Country.")
    line1: Optional[str] = Field(default=None, description="Line 1.")
    line2: Optional[str] = Field(default=None, description="Line 2.")
    postal_code: Optional[str] = Field(default=None, description="Postal code.")
    state: Optional[str] = Field(default=None, description="State.")


class Cardholder(BaseModel):
    """A person or company the cards belong to."""
    id: str = Field(..., description="Stripe object id, ich_ prefix.")
    object: str = Field(default="issuing.cardholder", description="issuing.cardholder")
    type: str = Field(..., description="individual | company")
    name: str = Field(..., description="Display name.")
    email: Optional[str] = Field(default=None, description="Email address.")
    phone_number: Optional[str] = Field(default=None, description="Phone number.")
    billing: BillingAddress = Field(default_factory=BillingAddress, description="Billing address.")
    individual: Optional[dict] = Field(default=None, description="Individual payload.")
    company: Optional[dict] = Field(default=None, description="Company payload.")
    spending_controls: CardholderSpendingControls = Field(default_factory=CardholderSpendingControls, description="Default controls.")
    status: str = Field(default="pending", description="active | blocked | pending")
    created: int = Field(default=0, ge=0, description="Unix timestamp of creation.")
    metadata: dict = Field(default={}, description="Free-form metadata.")


class CardSpendingControls(BaseModel):
    """Card-level spending controls overriding cardholder defaults."""
    allowed_categories: Optional[List[str]] = Field(default=None, description="Allowed MCC categories.")
    blocked_categories: Optional[List[str]] = Field(default=None, description="Blocked MCC categories.")
    spending_limits: List[dict] = Field(default=[], description="Spending limit rules.")


class CardShipping(BaseModel):
    """Physical-only delivery/address."""
    name: Optional[str] = Field(default=None, description="Recipient name.")
    address: Optional[BillingAddress] = Field(default=None, description="Shipping address.")
    type: Optional[str] = Field(default=None, description="Shipping type.")


class Card(BaseModel):
    """A physical or virtual payment card."""
    id: str = Field(..., description="Stripe object id, ic_ prefix.")
    object: str = Field(default="issuing.card", description="issuing.card")
    brand: str = Field(..., description="visa | mastercard | amex")
    type: str = Field(..., description="physical | virtual")
    name: Optional[str] = Field(default=None, description="Cardholder display name on card.")
    last4: str = Field(..., description="Last four digits.")
    exp_month: int = Field(..., ge=1, le=12, description="Expiry month.")
    exp_year: int = Field(..., ge=2020, description="Expiry year.")
    cvc: str = Field(..., description="Masked card verification code.")
    cardholder: str = Field(..., description="Owner ich_ reference.")
    status: str = Field(default="inactive", description="active | inactive | canceled | lost | stolen")
    cancellation_reason: Optional[str] = Field(default=None, description="Reason for cancellation.")
    spending_controls: CardSpendingControls = Field(default_factory=CardSpendingControls, description="Card-level controls.")
    shipping: Optional[CardShipping] = Field(default=None, description="Physical-only delivery.")
    replaced_by: Optional[str] = Field(default=None, description="Replacement card link.")
    replacement_for: Optional[str] = Field(default=None, description="Original card link.")
    activation_expiry: Optional[str] = Field(default=None, description="Derived activation deadline date.")
    created: int = Field(default=0, ge=0, description="Unix timestamp of creation.")
    metadata: dict = Field(default={}, description="Free-form metadata.")


class MerchantData(BaseModel):
    """Merchant details for an authorization/transaction."""
    category: Optional[str] = Field(default=None, description="MCC category.")
    category_code: Optional[str] = Field(default=None, description="MCC code.")
    name: Optional[str] = Field(default=None, description="Merchant name.")
    city: Optional[str] = Field(default=None, description="City.")
    state: Optional[str] = Field(default=None, description="State.")
    postal_code: Optional[str] = Field(default=None, description="Postal code.")
    country: Optional[str] = Field(default=None, description="Country.")


class PendingRequest(BaseModel):
    """The pending request payload on an authorization."""
    amount: int = Field(..., ge=0, description="Request amount.")
    amount_details: Optional[dict] = Field(default=None, description="Amount details.")
    currency: str = Field(default="usd", description="Currency.")
    is_amount_controllable: bool = Field(default=False, description="Whether amount is controllable.")
    merchant_data: Optional[dict] = Field(default=None, description="Merchant data subset.")


class Authorization(BaseModel):
    """A merchant request to reserve funds."""
    id: str = Field(..., description="Stripe object id, iauth_ prefix.")
    object: str = Field(default="issuing.authorization", description="issuing.authorization")
    status: str = Field(..., description="pending | approved | declined")
    approved: bool = Field(default=False, description="Whether operator approved.")
    authorization_method: str = Field(default="chip", description="chip | contactless | keyed_in | online | swipe")
    card: str = Field(..., description="ic_ reference.")
    cardholder: str = Field(..., description="ich_ reference.")
    amount: int = Field(..., ge=0, description="Amount held, minor units.")
    held_amount: int = Field(default=0, ge=0, description="Hold amount placed on balance.")
    total_amount: int = Field(default=0, ge=0, description="Total captured after all settlements.")
    currency: str = Field(default="usd", description="Currency.")
    requesting_currency: str = Field(default="usd", description="Merchant currency.")
    merchant_data: MerchantData = Field(default_factory=MerchantData, description="Merchant details.")
    declined_reason: Optional[str] = Field(default=None, description="Decline reason.")
    is_held_amount_controllable: bool = Field(default=False, description="Whether capture amount is controllable.")
    pending_request: PendingRequest = Field(default_factory=lambda: PendingRequest(amount=0), description="Pending request payload.")
    request_history: List[dict] = Field(default=[], description="Append-only approve/decline log.")
    created: int = Field(default=0, ge=0, description="Unix timestamp of creation.")


class PurchaseDetails(BaseModel):
    """Flight/fuel/lodging/receipt details."""
    flight: Optional[dict] = Field(default=None, description="Flight details.")
    fuel: Optional[dict] = Field(default=None, description="Fuel details.")
    lodging: Optional[dict] = Field(default=None, description="Lodging details.")
    receipt: List[dict] = Field(default=[], description="Receipt items.")


class Transaction(BaseModel):
    """A posted money movement on a card."""
    id: str = Field(..., description="Stripe object id, ixn_ prefix.")
    object: str = Field(default="issuing.transaction", description="issuing.transaction")
    type: str = Field(..., description="capture | refund | cash_withdrawal | dispute | dispute_loss")
    status: str = Field(default="posted", description="pending | posted")
    amount: int = Field(..., description="Amount, signed by type, minor units.")
    currency: str = Field(default="usd", description="Currency.")
    authorization: Optional[str] = Field(default=None, description="Source iauth_ reference.")
    card: Optional[str] = Field(default=None, description="ic_ reference.")
    cardholder: Optional[str] = Field(default=None, description="ich_ reference.")
    balance_transaction: Optional[str] = Field(default=None, description="Ledger post reference.")
    dispute: Optional[str] = Field(default=None, description="Dispute id if disputed.")
    merchant_amount: Optional[int] = Field(default=None, description="Merchant currency amount.")
    merchant_currency: Optional[str] = Field(default=None, description="Merchant currency.")
    merchant_data: MerchantData = Field(default_factory=MerchantData, description="Merchant details.")
    purchase_details: PurchaseDetails = Field(default_factory=PurchaseDetails, description="Purchase details.")
    created: int = Field(default=0, ge=0, description="Unix timestamp of creation.")
    metadata: dict = Field(default={}, description="Free-form metadata.")


class DisputeEvidence(BaseModel):
    """Evidence payload on a dispute."""
    cancelation_policy: Optional[dict] = Field(default=None, description="Cancelation policy evidence.")
    cancelation_rebuttal: Optional[dict] = Field(default=None, description="Cancelation rebuttal.")
    fraudulent: Optional[dict] = Field(default=None, description="Fraudulent evidence.")
    service_not_as_described: Optional[dict] = Field(default=None, description="Service not as described.")
    unrecognized: Optional[dict] = Field(default=None, description="Unrecognized evidence.")
    showing_new_evidence: Optional[dict] = Field(default=None, description="New evidence.")
    reason: Optional[str] = Field(default=None, description="Dispute reason.")


class IssuingDispute(BaseModel):
    """A cardholder contest of a posted transaction."""
    id: str = Field(..., description="Stripe object id, idp_ prefix.")
    object: str = Field(default="issuing.dispute", description="issuing.dispute")
    reason: str = Field(..., description="Dispute reason.")
    amount: int = Field(..., ge=0, description="Dispute amount, minor units.")
    currency: str = Field(default="usd", description="Currency.")
    transaction: str = Field(..., description="Disputed ixn_ reference.")
    card: Optional[str] = Field(default=None, description="ic_ reference.")
    status: str = Field(default="under_review", description="under_review | lost | won | expired")
    evidence: DisputeEvidence = Field(default_factory=DisputeEvidence, description="Evidence payload.")
    submitted_at: Optional[int] = Field(default=None, description="Submission timestamp.")
    evidence_due_at: Optional[str] = Field(default=None, description="Evidence due date.")
    balance_transactions: List[str] = Field(default=[], description="Posted ledger on resolution.")
    created: int = Field(default=0, ge=0, description="Unix timestamp of creation.")
    updated: int = Field(default=0, ge=0, description="Unix timestamp of last update.")
    metadata: dict = Field(default={}, description="Free-form metadata.")


class BalanceBreakdown(BaseModel):
    """Available/held balance pair."""
    available: int = Field(default=0, ge=0, description="Available balance.")
    held: int = Field(default=0, ge=0, description="Held balance.")


class BalanceBlock(BaseModel):
    """Cash/issued balance block."""
    cash: BalanceBreakdown = Field(default_factory=BalanceBreakdown, description="Cash balance.")
    issued: BalanceBreakdown = Field(default_factory=BalanceBreakdown, description="Issued balance.")


class FinancialAccount(BaseModel):
    """The program balance ledger."""
    id: str = Field(default="fa_1G4sYaIpkPZc3VQB5cbnHskS", description="Financial account id, fa_ prefix.")
    object: str = Field(default="financial_account", description="financial_account")
    currency: str = Field(default="usd", description="Currency.")
    balance: BalanceBlock = Field(default_factory=BalanceBlock, description="Balance breakdown.")
    current_balance: int = Field(default=0, ge=0, description="Settled program balance.")
    available_balance: int = Field(default=0, ge=0, description="Funds available (excl holds).")
    created: int = Field(default=0, ge=0, description="Unix timestamp of creation.")


class StatementSubtotals(BaseModel):
    """Statement subtotal breakdown."""
    unheld: int = Field(default=0, description="Unheld amount.")
    processing: int = Field(default=0, description="Processing amount.")
    disputed: int = Field(default=0, description="Disputed amount.")
    approved: int = Field(default=0, description="Approved captures.")
    declined: int = Field(default=0, description="Declined captures (net).")
    total: int = Field(default=0, description="Net total.")


class StatementPeriod(BaseModel):
    """Statement period interval."""
    interval_start: Optional[str] = Field(default=None, description="Period start date.")
    interval_end: Optional[str] = Field(default=None, description="Period end date.")


class Statement(BaseModel):
    """A monthly period closing over posted transactions."""
    id: str = Field(..., description="Stripe statement id, ist_ prefix.")
    object: str = Field(default="issuing.statement", description="issuing.statement")
    period: StatementPeriod = Field(default_factory=StatementPeriod, description="Period interval.")
    currency: str = Field(default="usd", description="Currency.")
    subtotals: StatementSubtotals = Field(default_factory=StatementSubtotals, description="Subtotals.")
    total: int = Field(default=0, description="Net amount due.")
    status: str = Field(default="closed", description="open | closed | settled")
    due_at: Optional[str] = Field(default=None, description="Due date.")
    settlements: List[dict] = Field(default=[], description="Settlements for this statement.")
    created: int = Field(default=0, ge=0, description="Unix timestamp of creation.")


class Settlement(BaseModel):
    """A per-bin network settlement."""
    id: str = Field(..., description="Stripe settlement id, ish_ prefix.")
    object: str = Field(default="issuing.settlement", description="issuing.settlement")
    bin: str = Field(..., description="Card BIN.")
    amount: int = Field(default=0, description="Net settled amount.")
    transaction_amount: int = Field(default=0, description="Gross amount.")
    currency: str = Field(default="usd", description="Currency.")
    merchant_bank_account: Optional[str] = Field(default=None, description="Program funding account.")
    clearing_date: Optional[str] = Field(default=None, description="Clearing date.")
    funding_due_at: Optional[str] = Field(default=None, description="Funding due date.")
    status: str = Field(default="created", description="created | cleared | funded")
    created: int = Field(default=0, ge=0, description="Unix timestamp of creation.")


class ReferenceTable(BaseModel):
    """A controlled vocabulary table."""
    table: str = Field(..., description="Table name.")
    data: List = Field(default=[], description="Allowed values.")


class CardOperationsMainModel(BaseModel):
    """Top-level scenario model holding the full issuing desk state."""
    current_time: str = Field(default="2020-04-15T00:00:00Z", description="Current time ISO-8601.")
    profile: DeskProfile = Field(default_factory=DeskProfile, description="Desk profile.")
    cardholders: Dict[str, Cardholder] = Field(default={}, description="Cardholders keyed by id.")
    cards: Dict[str, Card] = Field(default={}, description="Cards keyed by id.")
    authorizations: Dict[str, Authorization] = Field(default={}, description="Authorizations keyed by id.")
    transactions: Dict[str, Transaction] = Field(default={}, description="Transactions keyed by id.")
    disputes: Dict[str, IssuingDispute] = Field(default={}, description="Disputes keyed by id.")
    financial_account: FinancialAccount = Field(default_factory=FinancialAccount, description="Program ledger.")
    statements: Dict[str, Statement] = Field(default={}, description="Statements keyed by id.")
    settlements: Dict[str, Settlement] = Field(default={}, description="Settlements keyed by id.")
    reference_tables: Dict[str, ReferenceTable] = Field(default_factory=dict, description="Reference tables.")
    card_seq: int = Field(default=0, ge=0, description="Card id counter.")
    cardholder_seq: int = Field(default=0, ge=0, description="Cardholder id counter.")
    auth_seq: int = Field(default=0, ge=0, description="Authorization id counter.")
    txn_seq: int = Field(default=0, ge=0, description="Transaction id counter.")
    dispute_seq: int = Field(default=0, ge=0, description="Dispute id counter.")
    statement_seq: int = Field(default=0, ge=0, description="Statement id counter.")
    settlement_seq: int = Field(default=0, ge=0, description="Settlement id counter.")
    next_period_start: str = Field(default="2020-04-15", description="Start of the current open statement period.")


DATABASE_SCHEMA = [
    DeskProfile, CardholderSpendingControls, BillingAddress, Cardholder,
    CardSpendingControls, CardShipping, Card, MerchantData, PendingRequest,
    Authorization, PurchaseDetails, Transaction, DisputeEvidence, IssuingDispute,
    BalanceBreakdown, BalanceBlock, FinancialAccount, StatementSubtotals,
    StatementPeriod, Statement, Settlement, ReferenceTable, CardOperationsMainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/cardholders", "/cards", "/authorizations", "/transactions",
        "/disputes", "/statements", "/settlements", "/financial_account",
        "/profile", "/reference_tables", "/next_period_start", "/card_seq",
        "/cardholder_seq", "/auth_seq", "/txn_seq", "/dispute_seq",
        "/statement_seq", "/settlement_seq",
    ],
    "advance": ["/current_time"],
    "protected": [
        "/profile/profile_id", "/profile/program_name", "/profile/default_currency",
        "/financial_account/id",
    ],
    "collections": {
        "/cards": {"key": "id", "counter": "/card_seq", "counter_prefix": "ic_"},
        "/cardholders": {"key": "id", "counter": "/cardholder_seq", "counter_prefix": "ich_"},
        "/authorizations": {"key": "id", "counter": "/auth_seq", "counter_prefix": "iauth_"},
        "/transactions": {"key": "id", "counter": "/txn_seq", "counter_prefix": "ixn_"},
        "/disputes": {"key": "id", "counter": "/dispute_seq", "counter_prefix": "idp_"},
        "/statements": {"key": "id", "counter": "/statement_seq", "counter_prefix": "ist_"},
        "/settlements": {"key": "id", "counter": "/settlement_seq", "counter_prefix": "ish_"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants on authored state changes."""
    a_cards = after.get("cards", {})
    a_holders = after.get("cardholders", {})
    for cid, card in a_cards.items():
        if card.get("cardholder") not in a_holders:
            raise ValueError(
                f"Card {cid} references unknown cardholder {card.get('cardholder')} "
                f"in cards/{cid}/cardholder"
            )
    a_auth = after.get("authorizations", {})
    for aid, auth in a_auth.items():
        if auth.get("card") not in a_cards:
            raise ValueError(f"Authorization {aid} references unknown card {auth.get('card')}")
    a_txn = after.get("transactions", {})
    for xid, txn in a_txn.items():
        if txn.get("authorization") and txn["authorization"] not in a_auth:
            raise ValueError(f"Transaction {xid} references unknown auth {txn.get('authorization')}")
    b_txn = before.get("transactions", {})
    for xid, txn in a_txn.items():
        if txn.get("type") == "capture" and xid not in b_txn:
            auth_id = txn.get("authorization")
            if auth_id and a_auth.get(auth_id) and a_auth[auth_id].get("status") != "approved":
                raise ValueError(
                    f"Transaction {xid}: capture requires its source auth {auth_id} to be approved"
                )
    a_disp = after.get("disputes", {})
    for did, disp in a_disp.items():
        if disp.get("transaction") not in a_txn:
            raise ValueError(f"Dispute {did} references unknown transaction {disp.get('transaction')}")
    b_disp = before.get("disputes", {})
    for did, disp in a_disp.items():
        bd = b_disp.get(did)
        if bd and bd.get("status") in ("won", "lost", "expired") and bd.get("status") != disp.get("status"):
            raise ValueError(
                f"Dispute {did} cannot change terminal status from {bd.get('status')} "
                f"to {disp.get('status')} in disputes/{did}/status"
            )


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

MCC_CATEGORIES = [
    "fast_food_restaurants", "taxicabs_limousines", "automobile_rental_agencies",
    "hotels_motels_resorts", "airlines_air_carriers", "department_stores",
    "grocery_stores_supermarkets", "drug_stores_pharmacies", "book_stores",
    "computer_software_stores", "computer_services",
    "telecommunication_equipment_and_telephone_sales", "government_services",
    "legal_services_attorneys", "accounting_bookkeeping_services",
    "medical_services_health_practitioners", "veterinary_services",
    "public_golf_courses", "restaurants", "miscellaneous_general_merchandise",
]

MCC_CODES = {
    "fast_food_restaurants": "5814", "taxicabs_limousines": "4121",
    "automobile_rental_agencies": "7512", "hotels_motels_resorts": "7011",
    "airlines_air_carriers": "4511", "department_stores": "5311",
    "grocery_stores_supermarkets": "5411", "drug_stores_pharmacies": "5912",
    "book_stores": "5942", "computer_software_stores": "5734",
    "computer_services": "7372", "telecommunication_equipment_and_telephone_sales": "4812",
    "government_services": "9399", "legal_services_attorneys": "8111",
    "accounting_bookkeeping_services": "8931", "medical_services_health_practitioners": "8011",
    "veterinary_services": "0742", "public_golf_courses": "7992",
    "restaurants": "5812", "miscellaneous_general_merchandise": "5999",
}

REFERENCE_TABLES = {
    "mcc_categories": MCC_CATEGORIES,
    "card_brand": ["visa", "mastercard", "amex"],
    "card_type": ["physical", "virtual"],
    "card_status": ["active", "inactive", "canceled", "lost", "stolen"],
    "cardholder_type": ["individual", "company"],
    "cardholder_status": ["active", "blocked", "pending"],
    "authorization_method": ["chip", "contactless", "keyed_in", "online", "swipe"],
    "authorization_status": ["pending", "approved", "declined"],
    "decline_reason": ["card_not_active", "cardholder_blocked", "blocked_category",
                       "disallowed_category", "spending_control_violation",
                       "invalid_amount", "insufficient_balance", "declined"],
    "transaction_type": ["capture", "refund", "cash_withdrawal", "dispute", "dispute_loss"],
    "transaction_status": ["pending", "posted"],
    "dispute_reason": ["duplicate", "fraudulent", "product_not_received",
                       "product_unacceptable", "subscription_canceled", "unrecognized"],
    "dispute_status": ["under_review", "lost", "won", "expired"],
    "spending_limit_interval": ["all_time", "daily", "weekly", "monthly", "per_authorization"],
    "deadline_kind": ["card_activation", "card_blocked", "dispute_evidence",
                      "dispute_outcome", "statement_due", "settlement_funding"],
}


def _iso_to_ts(iso: str) -> int:
    dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return int(dt.timestamp())


def _add_days(datestr: str, days: int) -> str:
    d = date.fromisoformat(datestr)
    nd = d.fromordinal(d.toordinal() + days)
    return nd.isoformat()


def _days_between(a: str, b: str) -> int:
    da = date.fromisoformat(a)
    db = date.fromisoformat(b)
    return (db - da).days


class IssuingCardOperationsDesk:
    def __init__(self, config: dict):
        self.config = CardOperationsMainModel(**config)
        self._seed_defaults()
        reference = {name: ReferenceTable(table=name, data=data) for name, data in REFERENCE_TABLES.items()}
        self.config.reference_tables = reference

    def _seed_defaults(self):
        if self.config.cardholders:
            return
        cardholder = Cardholder(
            id="ich_1G4sYaIpkPZc3VQBaQnVOjkM",
            type="individual",
            name="Jenny Rosen",
            email="jenny.rosen@example.com",
            phone_number="+18008675309",
            billing=BillingAddress(
                city="San Francisco", country="US", line1="1234 Main Street",
                line2=None, postal_code="94110", state="CA",
            ),
            individual={"first_name": "Jenny", "last_name": "Rosen"},
            company=None,
            spending_controls=CardholderSpendingControls(
                allowed_categories=[], blocked_categories=["fast_food_restaurants"], spending_limits=[],
            ),
            status="active",
            created=1587406506,
        )
        self.config.cardholders[cardholder.id] = cardholder
        self.config.cardholder_seq = 1

        card = Card(
            id="ic_1G4sYaIpkPZc3VQBBhYdUN3N",
            brand="visa",
            type="physical",
            name="Jenny Rosen",
            last4="4242",
            exp_month=4,
            exp_year=2029,
            cvc="121",
            cardholder=cardholder.id,
            status="inactive",
            cancellation_reason=None,
            spending_controls=CardSpendingControls(
                allowed_categories=None, blocked_categories=["fast_food_restaurants"],
                spending_limits=[
                    {"amount": 1000, "categories": ["fast_food_restaurants"], "interval": "per_authorization"}
                ],
            ),
            activation_expiry=_add_days(self._today(), self.config.profile.card_activation_days),
            created=1587409120,
        )
        self.config.cards[card.id] = card
        self.config.card_seq = 1

        self.config.financial_account.balance.issued.available = 251575
        self.config.financial_account.balance.issued.held = 0
        self.config.financial_account.balance.cash.available = 251575
        self.config.financial_account.balance.cash.held = 0
        self.config.financial_account.current_balance = 251575
        self.config.financial_account.available_balance = 251575
        self.config.financial_account.created = 1587400000

    def _next_id(self, prefix: str, cfg=None) -> str:
        cfg = cfg if cfg is not None else self.config
        seq_attr = {
            "ic_": "card_seq", "ich_": "cardholder_seq", "iauth_": "auth_seq",
            "ixn_": "txn_seq", "idp_": "dispute_seq", "ist_": "statement_seq",
            "ish_": "settlement_seq",
        }[prefix]
        collections = {
            "ic_": cfg.cards, "ich_": cfg.cardholders,
            "iauth_": cfg.authorizations, "ixn_": cfg.transactions,
            "idp_": cfg.disputes, "ist_": cfg.statements,
            "ish_": cfg.settlements,
        }
        n = getattr(cfg, seq_attr)
        cur = collections[prefix]
        while True:
            cand = f"{prefix}1G4sYaIpkPZc3VQB{n}_{n}"
            if cand not in cur:
                break
            n += 1
        setattr(cfg, seq_attr, n + 1)
        return cand

    def _next_txn_balance_ref(self, cfg=None) -> str:
        cfg = cfg if cfg is not None else self.config
        while True:
            n = cfg.txn_seq
            cand = f"txn_1G4sYaIpkPZc3VQB{n}"
            used = any(t.balance_transaction == cand for t in cfg.transactions.values())
            if not used:
                cfg.txn_seq = n + 1
                return cand
            cfg.txn_seq = n + 1

    def _now_ts(self) -> int:
        return _iso_to_ts(self.config.current_time)

    def _today(self) -> str:
        return self.config.current_time[:10]

    def _holds_total(self, cfg=None) -> int:
        cfg = cfg if cfg is not None else self.config
        total = 0
        for auth in cfg.authorizations.values():
            if auth.status in ("pending", "approved"):
                total += auth.held_amount
        return total

    def _effective_controls(self, card: Card) -> dict:
        ch = self.config.cardholders.get(card.cardholder)
        defaults = ch.spending_controls if ch else None
        cc = card.spending_controls
        allowed = cc.allowed_categories if cc.allowed_categories is not None else (
            defaults.allowed_categories if defaults else []
        )
        blocked = cc.blocked_categories if cc.blocked_categories is not None else (
            defaults.blocked_categories if defaults else []
        )
        limits = cc.spending_limits if cc.spending_limits else (
            defaults.spending_limits if defaults else []
        )
        return {"allowed_categories": allowed, "blocked_categories": blocked, "spending_limits": limits}

    def _day_of_ts(self, ts: int) -> str:
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")

    def _check_spending_limits(self, card: Card, amount: int, category: str) -> Optional[str]:
        controls = self._effective_controls(card)
        today = self._today()
        for limit in controls["spending_limits"]:
            amt = limit.get("amount")
            interval = limit.get("interval")
            if amt is None or amt <= 0:
                return "invalid_amount"
            cats = limit.get("categories") or []
            if cats and category not in cats:
                continue
            if interval == "per_authorization":
                if amount > amt:
                    return "spending_control_violation"
                continue
            spent = 0
            for auth in self.config.authorizations.values():
                if auth.card != card.id:
                    continue
                d = self._day_of_ts(auth.created)
                if interval == "all_time":
                    spent += auth.amount
                elif interval == "daily":
                    if d == today:
                        spent += auth.amount
                elif interval == "weekly":
                    if _days_between(d, today) <= 7:
                        spent += auth.amount
                elif interval == "monthly":
                    if d[:7] == today[:7]:
                        spent += auth.amount
            if spent + amount > amt:
                return "spending_control_violation"
        return None

    def _run_time_driven_transitions(self, as_of: str, cfg=None) -> None:
        """Execute time-driven transitions that become due at or before `as_of`.

        Auto-cancels unactivated physical cards past their activation_expiry and
        auto-resolves unsubmitted under_review disputes past their evidence_due_at
        to expired.
        """
        cfg = cfg if cfg is not None else self.config
        # G6: unactivated physical card auto-cancels at/by activation_expiry.
        for card in cfg.cards.values():
            if (card.type == "physical" and card.status == "inactive"
                    and card.activation_expiry
                    and _days_between(card.activation_expiry, as_of) >= 0):
                card.status = "canceled"
                card.cancellation_reason = "expired_unactivated"
        # G7: unsubmitted dispute auto-resolves to expired at/by evidence_due_at.
        for disp in cfg.disputes.values():
            if (disp.status == "under_review" and disp.submitted_at is None
                    and disp.evidence_due_at
                    and _days_between(disp.evidence_due_at, as_of) >= 0):
                self._resolve_dispute(disp, "expired", cfg)

    # -- tools --------------------------------------------------------------
    @tool
    def get_desk_profile(self) -> dict:
        """Return the desk profile and today's date.

        Returns:
            Dictionary with profile fields and today.
        """
        p = self.config.profile
        return {
            "profile_id": p.profile_id,
            "program_name": p.program_name,
            "default_currency": p.default_currency,
            "merchant_approval": p.merchant_approval,
            "card_activation_days": p.card_activation_days,
            "dispute_evidence_days": p.dispute_evidence_days,
            "statement_due_after_close_days": p.statement_due_after_close_days,
            "settlement_funding_due_days": p.settlement_funding_due_days,
            "statement_schedule": p.statement_schedule,
            "today": self._today(),
        }

    @tool
    def get_reference_data(self, table: str) -> dict:
        """Return a controlled vocabulary reference table.

        Args:
            table: Name of the reference table.

        Returns:
            {table, data}.
        """
        t = self.config.reference_tables.get(table)
        if t is None:
            valid = (
                "authorization_method, authorization_status, card_brand, card_status, "
                "card_type, cardholder_status, cardholder_type, decline_reason, "
                "dispute_reason, mcc_categories, transaction_status, transaction_type"
            )
            return _err("invalid_request_error", "parameter_unknown",
                        f"No such reference table: '{table}'. Valid tables: {valid}", "table")
        return {"table": t.table, "data": list(t.data)}

    @tool
    def list_cardholders(self, type: Optional[str] = None, status: Optional[str] = None,
                         limit: int = 10, starting_after: Optional[str] = None) -> dict:
        """List cardholders with optional type/status filters.

        Args:
            type: individual | company filter.
            status: active | blocked | pending filter.
            limit: Max results.
            starting_after: Pagination cursor.

        Returns:
            Paginated list envelope.
        """
        if type and type not in ("individual", "company"):
            return _err("invalid_request_error", "parameter_invalid", "Invalid type", "type")
        if status and status not in ("active", "blocked", "pending"):
            return _err("invalid_request_error", "parameter_invalid", "Invalid status", "status")
        rows = list(self.config.cardholders.values())
        if type:
            rows = [r for r in rows if r.type == type]
        if status:
            rows = [r for r in rows if r.status == status]
        rows.sort(key=lambda r: r.id)
        if starting_after:
            seen = False
            rows = [r for r in rows if (seen := seen or r.id == starting_after) and r.id != starting_after]
        data = [{"id": r.id, "object": r.object, "type": r.type, "name": r.name,
                 "status": r.status} for r in rows[:limit]]
        return _list_env(data, len(rows) > limit, "/v1/issuing/cardholders")

    @tool
    def get_cardholder(self, cardholder_id: str) -> dict:
        """Return a full Cardholder.

        Args:
            cardholder_id: ich_ id.

        Returns:
            The full cardholder record.
        """
        ch = self.config.cardholders.get(cardholder_id)
        if ch is None:
            return _err("resource_missing", "cardholder_not_found",
                        f"No such cardholder: '{cardholder_id}'", "cardholder_id")
        return _cardholder_to_dict(ch)

    @tool
    def create_cardholder(self, type: str, name: str, email: Optional[str] = None,
                          phone_number: Optional[str] = None, billing: Optional[dict] = None,
                          individual: Optional[dict] = None, company: Optional[dict] = None,
                          spending_controls: Optional[dict] = None,
                          metadata: Optional[dict] = None) -> dict:
        """Create a new cardholder.

        Args:
            type: individual | company.
            name: Display name.
            email: Email address.
            phone_number: Phone number.
            billing: Billing address block.
            individual: Required for individual.
            company: Required for company.
            spending_controls: Default controls.
            metadata: Free-form metadata.

        Returns:
            The created cardholder (status pending).
        """
        if type not in ("individual", "company"):
            return _err("invalid_request_error", "validation_error", f"Invalid type: '{type}'", "type")
        if not name:
            return _err("invalid_request_error", "validation_error", "name is required", "name")
        if type == "individual" and not individual:
            return _err("invalid_request_error", "validation_error",
                        "individual data is required for type=individual", "individual")
        if type == "company" and not company:
            return _err("invalid_request_error", "validation_error",
                        "company data is required for type=company", "company")
        try:
            _validate_spending_controls(spending_controls)
        except ValueError as e:
            return _err("invalid_request_error", "validation_error", str(e), "spending_controls")
        chid = self._next_id("ich_")
        ch = Cardholder(
            id=chid,
            type=type,
            name=name,
            email=email,
            phone_number=phone_number,
            billing=BillingAddress(**billing) if billing else BillingAddress(),
            individual=individual if type == "individual" else None,
            company=company if type == "company" else None,
            spending_controls=_build_spending_controls(spending_controls),
            status="pending",
            created=self._now_ts(),
            metadata=metadata or {},
        )
        self.config.cardholders[chid] = ch
        return _cardholder_to_dict(ch)

    @tool
    def update_cardholder(self, cardholder_id: str, status: Optional[str] = None,
                          spending_controls: Optional[dict] = None) -> dict:
        """Update cardholder status and spending controls.

        Args:
            cardholder_id: ich_ id.
            status: active | blocked | pending.
            spending_controls: Updated default controls.

        Returns:
            The updated cardholder.
        """
        ch = self.config.cardholders.get(cardholder_id)
        if ch is None:
            return _err("resource_missing", "cardholder_not_found",
                        f"No such cardholder: '{cardholder_id}'", "cardholder_id")
        if status is not None:
            if status not in ("active", "blocked", "pending"):
                return _err("invalid_request_error", "validation_error", "Invalid status", "status")
            ch.status = status
        if spending_controls is not None:
            try:
                _validate_spending_controls(spending_controls)
            except ValueError as e:
                return _err("invalid_request_error", "validation_error", str(e), "spending_controls")
            ch.spending_controls = _build_spending_controls(spending_controls)
        return _cardholder_to_dict(ch)

    @tool
    def list_cards(self, cardholder: Optional[str] = None, status: Optional[str] = None,
                   type: Optional[str] = None, limit: int = 10,
                   starting_after: Optional[str] = None) -> dict:
        """List cards with filters.

        Args:
            cardholder: ich_ filter.
            status: card status filter.
            type: physical | virtual filter.
            limit: Max results.
            starting_after: Pagination cursor.

        Returns:
            Paginated card list envelope.
        """
        if status and status not in ("active", "inactive", "canceled", "lost", "stolen"):
            return _err("invalid_request_error", "parameter_invalid", "Invalid status", "status")
        if type and type not in ("physical", "virtual"):
            return _err("invalid_request_error", "parameter_invalid", "Invalid type", "type")
        rows = list(self.config.cards.values())
        if cardholder:
            rows = [r for r in rows if r.cardholder == cardholder]
        if status:
            rows = [r for r in rows if r.status == status]
        if type:
            rows = [r for r in rows if r.type == type]
        rows.sort(key=lambda r: r.id)
        if starting_after:
            seen = False
            rows = [r for r in rows if (seen := seen or r.id == starting_after) and r.id != starting_after]
        data = [{"id": r.id, "object": r.object, "brand": r.brand, "type": r.type,
                 "name": r.name, "last4": r.last4, "cardholder": r.cardholder,
                 "status": r.status} for r in rows[:limit]]
        return _list_env(data, len(rows) > limit, "/v1/issuing/cards")

    @tool
    def get_card(self, card_id: str) -> dict:
        """Return a full Card.

        Args:
            card_id: ic_ id.

        Returns:
            The full card record.
        """
        card = self.config.cards.get(card_id)
        if card is None:
            return _err("resource_missing", "card_not_found", f"No such issuing card: '{card_id}'", "card_id")
        return _card_to_dict(card)

    @tool
    def create_card(self, cardholder: str, type: str, brand: str, name: Optional[str] = None,
                    spending_controls: Optional[dict] = None, shipping: Optional[dict] = None,
                    metadata: Optional[dict] = None) -> dict:
        """Issue a new card to a cardholder.

        Args:
            cardholder: ich_ owner id.
            type: physical | virtual.
            brand: visa | mastercard | amex.
            name: Cardholder display name.
            spending_controls: Card-level controls.
            shipping: Physical-only delivery.
            metadata: Free-form metadata.

        Returns:
            The created card.
        """
        if type not in ("physical", "virtual"):
            return _err("invalid_request_error", "validation_error", "Invalid card type", "type")
        if brand not in ("visa", "mastercard", "amex"):
            return _err("invalid_request_error", "validation_error", "Invalid brand", "brand")
        ch = self.config.cardholders.get(cardholder)
        if ch is None:
            return _err("resource_missing", "cardholder_not_found",
                        f"No such cardholder: '{cardholder}'", "cardholder")
        if ch.status == "blocked":
            return _err("card_error", "cardholder_blocked",
                        f"Cardholder is blocked: '{cardholder}'", "cardholder")
        if spending_controls is not None:
            try:
                _validate_spending_controls(spending_controls)
            except ValueError as e:
                return _err("invalid_request_error", "validation_error", str(e), "spending_controls")
        cid = self._next_id("ic_")
        n = self.config.card_seq
        last4 = f"{4242 + n:04d}"[-4:]
        card = Card(
            id=cid,
            brand=brand,
            type=type,
            name=name or ch.name,
            last4=last4,
            exp_month=4,
            exp_year=2029,
            cvc=str(100 + (n % 900)),
            cardholder=cardholder,
            status="active" if type == "virtual" else "inactive",
            cancellation_reason=None,
            spending_controls=_build_card_controls(spending_controls),
            shipping=CardShipping(**shipping) if shipping else None,
            activation_expiry=(
                _add_days(self._today(), self.config.profile.card_activation_days)
                if type == "physical" else None
            ),
            created=self._now_ts(),
            metadata=metadata or {},
        )
        self.config.cards[cid] = card
        return _card_to_dict(card)

    @tool
    def update_card(self, card_id: str, status: Optional[str] = None,
                    spending_controls: Optional[dict] = None,
                    cancellation_reason: Optional[str] = None) -> dict:
        """Advance card lifecycle status and edit spending controls.

        Args:
            card_id: ic_ id.
            status: Target status.
            spending_controls: Updated card-level controls.
            cancellation_reason: Reason when canceling.

        Returns:
            The updated card.
        """
        card = self.config.cards.get(card_id)
        if card is None:
            return _err("resource_missing", "card_not_found", f"No such issuing card: '{card_id}'", "card_id")
        target_status = card.status
        if status is not None:
            if status not in ("active", "inactive", "canceled", "lost", "stolen"):
                return _err("invalid_request_error", "invalid_card_state", "Invalid status value", "status")
            if not _valid_transition(card.status, status):
                return _err("invalid_request_error", "invalid_card_state",
                            f"Cannot transition card to status '{status}' from '{card.status}'", "status")
            target_status = status
        if spending_controls is not None:
            if target_status in ("lost", "stolen"):
                return _err("invalid_request_error", "invalid_card_state",
                            "Cannot edit spending controls on terminal status", "spending_controls")
            try:
                _validate_spending_controls(spending_controls)
            except ValueError as e:
                return _err("invalid_request_error", "validation_error", str(e), "spending_controls")
        if status is not None:
            card.status = status
            if status in ("canceled", "lost", "stolen"):
                card.cancellation_reason = cancellation_reason or (
                    "expired_unactivated" if _was_inactive(card) else "canceled"
                )
        if spending_controls is not None:
            card.spending_controls = _build_card_controls(spending_controls)
        return _card_to_dict(card)

    @tool
    def list_authorizations(self, status: Optional[str] = None, card: Optional[str] = None,
                            created_after: Optional[int] = None,
                            created_before: Optional[int] = None,
                            limit: int = 10, starting_after: Optional[str] = None) -> dict:
        """List authorizations; the approval work queue.

        Args:
            status: pending | approved | declined filter.
            card: ic_ filter.
            created_after: Lower bound on created.
            created_before: Upper bound on created.
            limit: Max results.
            starting_after: Pagination cursor.

        Returns:
            Paginated authorization list.
        """
        if status and status not in ("pending", "approved", "declined"):
            return _err("invalid_request_error", "parameter_invalid", "Invalid status", "status")
        rows = list(self.config.authorizations.values())
        if status:
            rows = [r for r in rows if r.status == status]
        if card:
            rows = [r for r in rows if r.card == card]
        if created_after is not None:
            rows = [r for r in rows if r.created > created_after]
        if created_before is not None:
            rows = [r for r in rows if r.created < created_before]
        rows.sort(key=lambda r: r.id)
        if starting_after:
            seen = False
            rows = [r for r in rows if (seen := seen or r.id == starting_after) and r.id != starting_after]
        data = [_auth_to_dict(r) for r in rows[:limit]]
        return _list_env(data, len(rows) > limit, "/v1/issuing/authorizations")

    @tool
    def get_authorization(self, authorization_id: str) -> dict:
        """Return a single full Authorization.

        Args:
            authorization_id: iauth_ id.

        Returns:
            The full authorization.
        """
        auth = self.config.authorizations.get(authorization_id)
        if auth is None:
            return _err("resource_missing", "issuing_authorization_not_found",
                        f"No such authorization: '{authorization_id}'", "authorization_id")
        return _auth_to_dict(auth)

    @tool
    def simulate_purchase(self, card_id: str, amount: int, currency: str = "usd",
                          merchant: Optional[dict] = None,
                          authorization_method: str = "chip") -> dict:
        """Simulate a merchant purchase event creating an authorization.

        Args:
            card_id: ic_ card being used.
            amount: Purchase amount in minor units.
            currency: Currency.
            merchant: {name, category, city, state, postal_code, country}.
            authorization_method: chip | contactless | keyed_in | online | swipe.

        Returns:
            A pending or already-declined authorization.
        """
        card = self.config.cards.get(card_id)
        if card is None:
            return _err("resource_missing", "card_not_found", f"No such issuing card: '{card_id}'", "card_id")
        if amount <= 0:
            return _err("invalid_request_error", "invalid_amount",
                        "Purchase amount must be positive", "amount")
        if authorization_method not in ("chip", "contactless", "keyed_in", "online", "swipe"):
            return _err("invalid_request_error", "parameter_invalid",
                        "Invalid authorization_method", "authorization_method")
        merchant = merchant or {}
        category = merchant.get("category")
        if category not in MCC_CATEGORIES:
            return self._make_declined(card, amount, "disallowed_category")

        declined_reason = None
        if card.status != "active":
            declined_reason = "card_not_active"
        ch = self.config.cardholders.get(card.cardholder)
        if ch and ch.status == "blocked":
            declined_reason = "cardholder_blocked"
        controls = self._effective_controls(card)
        if declined_reason is None:
            if category in controls["blocked_categories"]:
                declined_reason = "blocked_category"
            elif controls["allowed_categories"] and category not in controls["allowed_categories"]:
                declined_reason = "disallowed_category"
        if declined_reason is None:
            limit_reason = self._check_spending_limits(card, amount, category)
            if limit_reason:
                declined_reason = limit_reason
        if declined_reason is None and self.config.financial_account.available_balance < amount:
            declined_reason = "insufficient_balance"

        auth_id = self._next_id("iauth_")
        md = MerchantData(
            category=category,
            category_code=MCC_CODES.get(category),
            name=merchant.get("name"),
            city=merchant.get("city"),
            state=merchant.get("state"),
            postal_code=merchant.get("postal_code"),
            country=merchant.get("country"),
        )
        pending_req = PendingRequest(
            amount=amount,
            currency=currency,
            is_amount_controllable=False,
            merchant_data={"category": category, "name": merchant.get("name")},
        )
        auth = Authorization(
            id=auth_id,
            status="pending",
            approved=False,
            authorization_method=authorization_method,
            card=card_id,
            cardholder=card.cardholder,
            amount=amount,
            held_amount=amount if declined_reason is None else 0,
            total_amount=0,
            currency=currency,
            requesting_currency=currency,
            merchant_data=md,
            declined_reason=declined_reason,
            is_held_amount_controllable=False,
            pending_request=pending_req,
            request_history=[],
            created=self._now_ts(),
        )
        if declined_reason is None:
            fa = self.config.financial_account
            fa.balance.issued.held += amount
            fa.balance.cash.held += amount
            fa.available_balance -= amount
            if not self.config.profile.merchant_approval:
                auth.status = "approved"
                auth.approved = True
                auth.request_history.append({"action": "approved", "at": self._now_ts()})
        else:
            auth.status = "declined"
            auth.approved = False
            auth.held_amount = 0
        self.config.authorizations[auth_id] = auth
        return _auth_to_dict(auth)

    def _make_declined(self, card: Card, amount: int, reason: str) -> dict:
        auth_id = self._next_id("iauth_")
        auth = Authorization(
            id=auth_id,
            status="declined",
            approved=False,
            authorization_method="chip",
            card=card.id,
            cardholder=card.cardholder,
            amount=amount,
            held_amount=0,
            total_amount=0,
            currency="usd",
            requesting_currency="usd",
            merchant_data=MerchantData(),
            declined_reason=reason,
            is_held_amount_controllable=False,
            pending_request=PendingRequest(amount=amount),
            request_history=[],
            created=self._now_ts(),
        )
        self.config.authorizations[auth_id] = auth
        return _auth_to_dict(auth)

    @tool
    def approve_authorization(self, authorization_id: str) -> dict:
        """Approve a pending authorization, keeping the hold in place.

        Args:
            authorization_id: iauth_ id.

        Returns:
            The updated authorization.
        """
        auth = self.config.authorizations.get(authorization_id)
        if auth is None:
            return _err("resource_missing", "issuing_authorization_not_found",
                        f"No such authorization: '{authorization_id}'", "authorization_id")
        if auth.status != "pending":
            return _err("invalid_request_error", "invalid_authorization_state",
                        f"Authorization cannot be approved in state '{auth.status}'", "authorization_id")
        auth.status = "approved"
        auth.approved = True
        auth.request_history.append({"action": "approved", "at": self._now_ts()})
        return _auth_to_dict(auth)

    @tool
    def decline_authorization(self, authorization_id: str) -> dict:
        """Decline a pending authorization, releasing the hold.

        Args:
            authorization_id: iauth_ id.

        Returns:
            The updated authorization.
        """
        auth = self.config.authorizations.get(authorization_id)
        if auth is None:
            return _err("resource_missing", "issuing_authorization_not_found",
                        f"No such authorization: '{authorization_id}'", "authorization_id")
        if auth.status != "pending":
            return _err("invalid_request_error", "invalid_authorization_state",
                        f"Authorization cannot be declined in state '{auth.status}'", "authorization_id")
        held = auth.held_amount
        auth.status = "declined"
        auth.approved = False
        auth.declined_reason = auth.declined_reason or "declined"
        auth.request_history.append({"action": "declined", "at": self._now_ts()})
        if held > 0:
            fa = self.config.financial_account
            fa.balance.issued.held = max(0, fa.balance.issued.held - held)
            fa.balance.cash.held = max(0, fa.balance.cash.held - held)
            fa.available_balance += held
        auth.held_amount = 0
        return _auth_to_dict(auth)

    @tool
    def list_transactions(self, card: Optional[str] = None, authorization: Optional[str] = None,
                          type: Optional[str] = None, status: Optional[str] = None,
                          limit: int = 10, starting_after: Optional[str] = None) -> dict:
        """List transactions with filters.

        Args:
            card: ic_ filter.
            authorization: iauth_ filter.
            type: transaction type filter.
            status: pending | posted filter.
            limit: Max results.
            starting_after: Pagination cursor.

        Returns:
            Paginated transaction list.
        """
        if type and type not in ("capture", "refund", "cash_withdrawal", "dispute", "dispute_loss"):
            return _err("invalid_request_error", "parameter_invalid", "Invalid type", "type")
        if status and status not in ("pending", "posted"):
            return _err("invalid_request_error", "parameter_invalid", "Invalid status", "status")
        rows = list(self.config.transactions.values())
        if card:
            rows = [r for r in rows if r.card == card]
        if authorization:
            rows = [r for r in rows if r.authorization == authorization]
        if type:
            rows = [r for r in rows if r.type == type]
        if status:
            rows = [r for r in rows if r.status == status]
        rows.sort(key=lambda r: r.id)
        if starting_after:
            seen = False
            rows = [r for r in rows if (seen := seen or r.id == starting_after) and r.id != starting_after]
        data = [_txn_to_dict(r) for r in rows[:limit]]
        return _list_env(data, len(rows) > limit, "/v1/issuing/transactions")

    @tool
    def get_transaction(self, transaction_id: str) -> dict:
        """Return a single full Transaction.

        Args:
            transaction_id: ixn_ id.

        Returns:
            The full transaction.
        """
        txn = self.config.transactions.get(transaction_id)
        if txn is None:
            return _err("resource_missing", "transaction_not_found",
                        f"No such transaction: '{transaction_id}'", "transaction_id")
        return _txn_to_dict(txn)

    @tool
    def capture_transaction(self, authorization_id: str, amount: int) -> dict:
        """Post a capture transaction against an approved authorization.

        Args:
            authorization_id: iauth_ id of the approved auth.
            amount: Capture amount in minor units.

        Returns:
            The created capture transaction.
        """
        auth = self.config.authorizations.get(authorization_id)
        if auth is None:
            return _err("resource_missing", "issuing_authorization_not_found",
                        f"No such authorization: '{authorization_id}'", "authorization_id")
        if auth.status != "approved":
            return _err("invalid_request_error", "invalid_authorization_state",
                        "Only approved authorizations can be captured", "authorization_id")
        if amount <= 0:
            return _err("invalid_request_error", "invalid_amount",
                        "Capture amount must be positive", "amount")
        if amount > auth.held_amount:
            return _err("invalid_request_error", "amount_exceeds_hold",
                        "Capture amount exceeds held amount", "amount")
        txn_id = self._next_id("ixn_")
        bt = self._next_txn_balance_ref()
        txn = Transaction(
            id=txn_id,
            type="capture",
            status="posted",
            amount=amount,
            currency=auth.currency,
            authorization=auth.id,
            card=auth.card,
            cardholder=auth.cardholder,
            balance_transaction=bt,
            dispute=None,
            merchant_amount=amount,
            merchant_currency=auth.requesting_currency,
            merchant_data=MerchantData(name=auth.merchant_data.name,
                                       category=auth.merchant_data.category),
            purchase_details=PurchaseDetails(),
            created=self._now_ts(),
            metadata={},
        )
        self.config.transactions[txn_id] = txn
        auth.total_amount += amount
        fa = self.config.financial_account
        # A capture is a settled debit (reduces current); the auth's hold is fully
        # resolved: the captured portion is consumed, the remainder is released.
        fa.current_balance -= amount
        held_release = auth.held_amount
        auth.held_amount = 0
        fa.balance.issued.held = max(0, fa.balance.issued.held - held_release)
        fa.balance.cash.held = max(0, fa.balance.cash.held - held_release)
        fa.available_balance = fa.current_balance - self._holds_total()
        return _txn_to_dict(txn)

    @tool
    def refund_transaction(self, transaction_id: str, amount: int) -> dict:
        """Post a refund transaction against a capture.

        Args:
            transaction_id: ixn_ id of the original capture.
            amount: Refund amount in minor units.

        Returns:
            The created refund transaction.
        """
        orig = self.config.transactions.get(transaction_id)
        if orig is None:
            return _err("resource_missing", "transaction_not_found",
                        f"No such transaction: '{transaction_id}'", "transaction_id")
        if orig.type != "capture" or orig.status != "posted":
            return _err("invalid_request_error", "invalid_refund_amount",
                        "Transaction is not a posted capture", "transaction_id")
        if amount <= 0:
            return _err("invalid_request_error", "invalid_refund_amount",
                        "Refund amount must be positive", "amount")
        prior = sum(t.amount for t in self.config.transactions.values()
                    if t.type == "refund" and t.authorization == orig.authorization
                    and t.card == orig.card)
        refundable = orig.amount - prior
        if amount > refundable:
            return _err("invalid_request_error", "invalid_refund_amount",
                        "Refund amount exceeds remaining refundable balance", "amount")
        rtxn_id = self._next_id("ixn_")
        bt = self._next_txn_balance_ref()
        rtxn = Transaction(
            id=rtxn_id,
            type="refund",
            status="posted",
            amount=amount,
            currency=orig.currency,
            authorization=orig.authorization,
            card=orig.card,
            cardholder=orig.cardholder,
            balance_transaction=bt,
            dispute=None,
            merchant_amount=amount,
            merchant_currency=orig.merchant_currency,
            merchant_data=orig.merchant_data,
            purchase_details=PurchaseDetails(),
            created=self._now_ts(),
            metadata={},
        )
        self.config.transactions[rtxn_id] = rtxn
        fa = self.config.financial_account
        fa.current_balance += amount
        fa.available_balance += amount
        fa.balance.issued.available += amount
        fa.balance.cash.available += amount
        return _txn_to_dict(rtxn)

    @tool
    def create_dispute(self, transaction_id: str, reason: str) -> dict:
        """Start an issuing dispute against a posted capture.

        Args:
            transaction_id: ixn_ id of the capture.
            reason: Dispute reason.

        Returns:
            The created dispute.
        """
        if reason not in ("duplicate", "fraudulent", "product_not_received",
                          "product_unacceptable", "subscription_canceled", "unrecognized"):
            return _err("invalid_request_error", "validation_error",
                        "Invalid dispute reason", "reason")
        txn = self.config.transactions.get(transaction_id)
        if txn is None:
            return _err("resource_missing", "transaction_not_found",
                        f"No such transaction: '{transaction_id}'", "transaction_id")
        if txn.type != "capture" or txn.status != "posted":
            return _err("invalid_request_error", "transaction_not_disputable",
                        "Transaction is not a posted capture", "transaction_id")
        for d in self.config.disputes.values():
            if d.transaction == transaction_id and d.status in ("under_review", "won", "lost", "expired"):
                return _err("invalid_request_error", "duplicate_dispute",
                            f"Transaction already disputed: '{transaction_id}'", "transaction_id")
        did = self._next_id("idp_")
        now = self._now_ts()
        evidence_due = _add_days(self._today(), self.config.profile.dispute_evidence_days)
        disp = IssuingDispute(
            id=did,
            reason=reason,
            amount=txn.amount,
            currency=txn.currency,
            transaction=transaction_id,
            card=txn.card,
            status="under_review",
            evidence=DisputeEvidence(reason=reason),
            submitted_at=None,
            evidence_due_at=evidence_due,
            balance_transactions=[],
            created=now,
            updated=now,
            metadata={},
        )
        self.config.disputes[did] = disp
        txn.dispute = did
        return _dispute_to_dict(disp)

    @tool
    def update_dispute_evidence(self, dispute_id: str, evidence: Optional[dict] = None) -> dict:
        """Amend evidence on an under_review dispute.

        Args:
            dispute_id: idp_ id.
            evidence: Evidence object.

        Returns:
            The updated dispute.
        """
        disp = self.config.disputes.get(dispute_id)
        if disp is None:
            return _err("resource_missing", "dispute_not_found",
                        f"No such dispute: '{dispute_id}'", "dispute_id")
        if disp.status != "under_review":
            return _err("invalid_request_error", "dispute_not_submittable",
                        f"Dispute cannot be updated in state '{disp.status}'", "dispute_id")
        if disp.submitted_at is not None:
            return _err("invalid_request_error", "dispute_not_submittable",
                        "Evidence cannot be amended after a dispute has been submitted", "dispute_id")
        if evidence:
            ev = disp.evidence
            for k in ("cancelation_policy", "cancelation_rebuttal", "fraudulent",
                      "service_not_as_described", "unrecognized", "showing_new_evidence"):
                if k in evidence:
                    setattr(ev, k, evidence[k])
            if "reason" in evidence:
                ev.reason = evidence["reason"]
            disp.evidence = ev
        disp.updated = self._now_ts()
        return _dispute_to_dict(disp)

    @tool
    def submit_dispute(self, dispute_id: str) -> dict:
        """Submit a dispute to the card network.

        Args:
            dispute_id: idp_ id.

        Returns:
            The updated dispute.
        """
        disp = self.config.disputes.get(dispute_id)
        if disp is None:
            return _err("resource_missing", "dispute_not_found",
                        f"No such dispute: '{dispute_id}'", "dispute_id")
        if disp.status != "under_review":
            return _err("invalid_request_error", "dispute_not_submittable",
                        f"Dispute cannot be submitted in state '{disp.status}'", "dispute_id")
        if disp.evidence_due_at and _days_between(self._today(), disp.evidence_due_at) < 0:
            return _err("invalid_request_error", "dispute_submit_expired",
                        f"Dispute evidence was due {disp.evidence_due_at} and can no longer be submitted",
                        "dispute_id")
        disp.submitted_at = self._now_ts()
        disp.updated = self._now_ts()
        return _dispute_to_dict(disp)

    def _resolve_dispute(self, disp: IssuingDispute, new_status: str, cfg=None) -> None:
        """Post the ledger entries/transaction for a dispute resolution."""
        cfg = cfg if cfg is not None else self.config
        now = self._now_ts()
        bt = self._next_txn_balance_ref(cfg)
        cardholder = None
        orig = cfg.transactions.get(disp.transaction)
        if orig:
            cardholder = orig.cardholder
        fa = cfg.financial_account
        if new_status == "lost":
            signed = -disp.amount
            fa.current_balance = max(0, fa.current_balance - disp.amount)
            fa.available_balance = max(0, fa.available_balance - disp.amount)
            fa.balance.issued.available = max(0, fa.balance.issued.available - disp.amount)
            fa.balance.cash.available = max(0, fa.balance.cash.available - disp.amount)
        else:  # won | expired
            signed = disp.amount
            fa.current_balance += disp.amount
            fa.available_balance += disp.amount
            fa.balance.issued.available += disp.amount
            fa.balance.cash.available += disp.amount
        txn = Transaction(
            id=self._next_id("ixn_", cfg),
            type="dispute_loss" if new_status == "lost" else "dispute",
            status="posted",
            amount=signed,
            currency=disp.currency,
            authorization=None,
            card=disp.card,
            cardholder=cardholder,
            balance_transaction=bt,
            dispute=disp.id,
            merchant_amount=disp.amount,
            merchant_currency=disp.currency,
            merchant_data=MerchantData(),
            purchase_details=PurchaseDetails(),
            created=now,
            metadata={},
        )
        cfg.transactions[txn.id] = txn
        disp.balance_transactions.append(txn.id)
        disp.status = new_status
        disp.updated = now

    @tool
    def record_dispute_outcome(self, dispute_id: str, outcome: str) -> dict:
        """Record the network decision on a dispute and post ledger entries.

        Args:
            dispute_id: idp_ id.
            outcome: won | lost | expired.

        Returns:
            The resolved dispute.
        """
        disp = self.config.disputes.get(dispute_id)
        if disp is None:
            return _err("resource_missing", "dispute_not_found",
                        f"No such dispute: '{dispute_id}'", "dispute_id")
        if outcome not in ("won", "lost", "expired"):
            return _err("invalid_request_error", "invalid_outcome", "Invalid outcome", "outcome")
        if disp.status != "under_review":
            return _err("invalid_request_error", "invalid_outcome",
                        "Dispute outcome can only be recorded in under_review state", "dispute_id")
        new_status = {"won": "won", "lost": "lost", "expired": "expired"}[outcome]
        self._resolve_dispute(disp, new_status)
        return _dispute_to_dict(disp)

    @tool
    def list_disputes(self, status: Optional[str] = None, transaction: Optional[str] = None,
                      reason: Optional[str] = None, limit: int = 10,
                      starting_after: Optional[str] = None,
                      dispute_id: Optional[str] = None) -> dict:
        """List disputes, or fetch one by id.

        Args:
            status: dispute status filter.
            transaction: ixn_ filter.
            reason: dispute reason filter.
            limit: Max results.
            starting_after: Pagination cursor.
            dispute_id: If given, return just this dispute.

        Returns:
            Paginated dispute list or single dispute.
        """
        if dispute_id is not None:
            disp = self.config.disputes.get(dispute_id)
            if disp is None:
                return _err("resource_missing", "dispute_not_found",
                            f"No such dispute: '{dispute_id}'", "dispute_id")
            return _dispute_to_dict(disp)
        if status and status not in ("under_review", "lost", "won", "expired"):
            return _err("invalid_request_error", "parameter_invalid",
                        "Invalid status", "status")
        rows = list(self.config.disputes.values())
        if status:
            rows = [r for r in rows if r.status == status]
        if transaction:
            rows = [r for r in rows if r.transaction == transaction]
        if reason:
            rows = [r for r in rows if r.reason == reason]
        rows.sort(key=lambda r: r.id)
        if starting_after:
            seen = False
            rows = [r for r in rows if (seen := seen or r.id == starting_after) and r.id != starting_after]
        data = [{"id": r.id, "object": r.object, "reason": r.reason, "amount": r.amount,
                 "currency": r.currency, "transaction": r.transaction, "card": r.card,
                 "status": r.status, "submit_attempts": None, "created": r.created}
                for r in rows[:limit]]
        return _list_env(data, len(rows) > limit, "/v1/issuing/disputes")

    @tool
    def get_balance(self) -> dict:
        """Return the program financial account balances.

        Returns:
            The full financial account.
        """
        return _balance_to_dict(self.config.financial_account)

    @tool
    def close_statement(self, period_end: str) -> dict:
        """Close the current open statement period.

        Args:
            period_end: End date of the period to close.

        Returns:
            The closed statement.
        """
        open_start = self.config.next_period_start
        # validate period_end: should be the current open period end
        try:
            date.fromisoformat(period_end)
        except ValueError:
            return _err("invalid_request_error", "invalid_period",
                        "period_end must be a valid YYYY-MM-DD date", "period_end")
        # The open period is from open_start up to period_end where period_end is
        # today (the close). Verify period_end >= open_start.
        if _days_between(open_start, period_end) < 0:
            return _err("invalid_request_error", "invalid_period",
                        "period_end is before the open period start", "period_end")
        for st in self.config.statements.values():
            if st.period.interval_start == open_start and st.status in ("closed", "settled"):
                return _err("invalid_request_error", "statement_already_closed",
                            f"Statement for period ending {period_end} is already closed", "period_end")

        approved = 0
        disputed = 0
        for txn in self.config.transactions.values():
            if txn.status != "posted":
                continue
            if txn.type == "capture":
                approved += txn.amount
            elif txn.type == "refund":
                approved -= txn.amount
            elif txn.type in ("dispute", "dispute_loss"):
                disputed += txn.amount
        total = approved + disputed
        sid = self._next_id("ist_")
        due = _add_days(self._today(), self.config.profile.statement_due_after_close_days)
        statement = Statement(
            id=sid,
            period=StatementPeriod(interval_start=open_start, interval_end=period_end),
            currency=self.config.profile.default_currency,
            subtotals=StatementSubtotals(
                unheld=0, processing=approved, disputed=disputed,
                approved=approved, declined=0, total=total,
            ),
            total=total,
            status="closed",
            due_at=due,
            created=self._now_ts(),
        )
        self.config.statements[sid] = statement
        self.config.next_period_start = period_end
        return _statement_to_dict(statement)

    @tool
    def run_network_settlement(self, statement_id: str) -> dict:
        """Run network settlement for a closed statement.

        Args:
            statement_id: ist_ id of the closed statement.

        Returns:
            The settled statement with settlements.
        """
        statement = self.config.statements.get(statement_id)
        if statement is None:
            return _err("resource_missing", "statement_not_found",
                        f"No such statement: '{statement_id}'", "statement_id")
        if statement.status == "open":
            return _err("invalid_request_error", "statement_not_closed",
                        "Statement must be closed before settlement", "statement_id")
        if statement.status == "settled":
            return _err("invalid_request_error", "statement_already_settled",
                        "Statement is already settled", "statement_id")
        bins = set()
        for txn in self.config.transactions.values():
            card = self.config.cards.get(txn.card or "")
            if card and card.last4:
                bins.add(card.last4)
        if not bins:
            bins = {"4242"}
        net = statement.total
        clearing = self._today()
        funding_due = _add_days(clearing, self.config.profile.settlement_funding_due_days)
        settlements = []
        for b in sorted(bins):
            sh_id = self._next_id("ish_")
            sh = Settlement(
                id=sh_id,
                bin=b,
                amount=net,
                transaction_amount=net,
                currency=self.config.profile.default_currency,
                merchant_bank_account="ba_1G4sYaIpkPZc3VQBpUDTFQZZ",
                clearing_date=clearing,
                funding_due_at=funding_due,
                status="funded",
                created=self._now_ts(),
            )
            self.config.settlements[sh_id] = sh
            settlements.append(_settlement_to_dict(sh))
        fa = self.config.financial_account
        fa.current_balance += net
        fa.available_balance += net
        fa.balance.issued.available += net
        fa.balance.cash.available += net
        statement.status = "settled"
        statement.settlements = settlements
        return _statement_to_dict(statement)

    @tool
    def list_deadlines(self, kind: Optional[str] = None, subject_id: Optional[str] = None,
                       horizon_days: Optional[int] = None, include_overdue: bool = True,
                       as_of: Optional[str] = None) -> dict:
        """Recompute the derived deadline inventory.

        Args:
            kind: Deadline kind filter.
            subject_id: Filter by subject id.
            horizon_days: Only show deadlines within this many days.
            include_overdue: Whether to include overdue deadlines.
            as_of: Override computation date.

        Returns:
            Array of deadline objects.
        """
        today = as_of or self._today()
        try:
            date.fromisoformat(today)
        except ValueError:
            return _err("invalid_request_error", "parameter_invalid",
                        "as_of must be a valid date", "as_of")
        return self._compute_deadlines(self.config, today, kind, subject_id,
                                       horizon_days, include_overdue)

    def _compute_deadlines(self, cfg, today: str, kind: Optional[str],
                           subject_id: Optional[str], horizon_days: Optional[int],
                           include_overdue: bool) -> dict:
        """Derive the deadline inventory against `cfg` as of `today` (read-only)."""
        deadlines = []
        for card in cfg.cards.values():
            if card.type == "physical" and card.status == "inactive" and card.activation_expiry:
                dr = _days_between(today, card.activation_expiry)
                deadlines.append({
                    "deadline_id": f"dl_card_activation_{card.id}",
                    "kind": "card_activation", "subject_type": "card",
                    "subject_id": card.id,
                    "basis_at": _add_days(card.activation_expiry, -cfg.profile.card_activation_days),
                    "due_at": card.activation_expiry,
                    "days_remaining": dr, "status": _deadline_status(dr),
                    "consequence": "Unactivated physical card auto-cancels (expired_unactivated)",
                })
        for card in cfg.cards.values():
            ch = cfg.cardholders.get(card.cardholder)
            if card.status in ("active", "inactive") and ch and ch.status == "blocked":
                deadlines.append({
                    "deadline_id": f"dl_card_blocked_{card.id}",
                    "kind": "card_blocked", "subject_type": "card", "subject_id": card.id,
                    "basis_at": today, "due_at": today,
                    "days_remaining": 0, "status": "open",
                    "consequence": "Card is blocked via cardholder; authorizations will decline",
                })
        for disp in cfg.disputes.values():
            if disp.status == "under_review":
                if disp.evidence_due_at:
                    dr = _days_between(today, disp.evidence_due_at)
                    deadlines.append({
                        "deadline_id": f"dl_dispute_evidence_{disp.id}",
                        "kind": "dispute_evidence", "subject_type": "dispute",
                        "subject_id": disp.id,
                        "basis_at": today, "due_at": disp.evidence_due_at,
                        "days_remaining": dr, "status": _deadline_status(dr),
                        "consequence": "Dispute auto-resolves to expired if evidence not submitted by due date",
                    })
                if disp.submitted_at is not None and disp.evidence_due_at:
                    od_due = _add_days(disp.evidence_due_at, cfg.profile.dispute_evidence_days)
                    dr = _days_between(today, od_due)
                    deadlines.append({
                        "deadline_id": f"dl_dispute_outcome_{disp.id}",
                        "kind": "dispute_outcome", "subject_type": "dispute",
                        "subject_id": disp.id,
                        "basis_at": disp.evidence_due_at, "due_at": od_due,
                        "days_remaining": dr, "status": _deadline_status(dr),
                        "consequence": "Network outcome pending for submitted dispute",
                    })
        for st in cfg.statements.values():
            if st.status == "closed":
                dr = _days_between(today, st.due_at)
                deadlines.append({
                    "deadline_id": f"dl_statement_due_{st.id}",
                    "kind": "statement_due", "subject_type": "statement",
                    "subject_id": st.id,
                    "basis_at": today, "due_at": st.due_at,
                    "days_remaining": dr, "status": _deadline_status(dr),
                    "consequence": "Statement must be funded via network settlement by due date",
                })
        for sh in cfg.settlements.values():
            if sh.status in ("created", "cleared") and sh.funding_due_at:
                dr = _days_between(today, sh.funding_due_at)
                deadlines.append({
                    "deadline_id": f"dl_settlement_funding_{sh.id}",
                    "kind": "settlement_funding", "subject_type": "settlement",
                    "subject_id": sh.id,
                    "basis_at": sh.clearing_date, "due_at": sh.funding_due_at,
                    "days_remaining": dr, "status": _deadline_status(dr),
                    "consequence": "Settlement funding due from the network",
                })
        if kind:
            deadlines = [d for d in deadlines if d["kind"] == kind]
        if subject_id:
            deadlines = [d for d in deadlines if d["subject_id"] == subject_id]
        if not include_overdue:
            deadlines = [d for d in deadlines if d["status"] != "overdue"]
        if horizon_days is not None:
            deadlines = [d for d in deadlines if d["days_remaining"] <= horizon_days]
        deadlines.sort(key=lambda d: (d["due_at"], d["deadline_id"]))
        return {"deadlines": deadlines}

    @tool
    def advance_time(self, target_date: str) -> dict:
        """Advance the scenario clock and apply time-driven transitions.

        Moves `current_time` to the given date and executes the transitions
        that become due (unactivated physical card auto-cancel, unsubmitted
        dispute auto-expire) against the live state.

        Args:
            target_date: New current date YYYY-MM-DD.

        Returns:
            Summary of transitions applied and the new current time.
        """
        try:
            date.fromisoformat(target_date)
        except ValueError:
            return _err("invalid_request_error", "parameter_invalid",
                        "target_date must be a valid date", "target_date")
        current_date = self._today()
        if _days_between(current_date, target_date) < 0:
            return _err("invalid_request_error", "invalid_time",
                        "target_date is before the current date", "target_date")
        # Run time-driven transitions against live state before advancing the
        # clock past the target date.
        self._run_time_driven_transitions(target_date)
        # Move the clock forward (same day read as a no-op advance).
        self.config.current_time = f"{target_date}T00:00:00Z"
        transitions = []
        for card in self.config.cards.values():
            if (card.type == "physical" and card.status == "canceled"
                    and card.cancellation_reason == "expired_unactivated"):
                transitions.append({"subject_type": "card", "subject_id": card.id,
                                    "kind": "card_activation", "status": "canceled"})
        for disp in self.config.disputes.values():
            if disp.status == "expired" and disp.submitted_at is None:
                transitions.append({"subject_type": "dispute", "subject_id": disp.id,
                                    "kind": "dispute_evidence", "status": "expired"})
        return {"current_time": self.config.current_time,
                "transitions": transitions}

    @tool
    def check_compliance(self, as_of_date: Optional[str] = None, horizon_days: int = 30) -> dict:
        """Sweep obligations and reconcile the financial account.

        Args:
            as_of_date: Date for the sweep.
            horizon_days: Projection horizon.

        Returns:
            Compliance projection with violations and balance reconciliation.
        """
        today = as_of_date or self._today()
        try:
            date.fromisoformat(today)
        except ValueError:
            return _err("invalid_request_error", "parameter_invalid",
                        "as_of_date must be a valid date", "as_of_date")
        from copy import deepcopy
        snapshot = deepcopy(self.config)
        self._run_time_driven_transitions(today, snapshot)
        fa = snapshot.financial_account
        held = self._holds_total(snapshot)
        expected_available = fa.current_balance - held
        reconciled = fa.available_balance == expected_available
        deadlines_resp = self._compute_deadlines(
            snapshot, today, None, None, horizon_days, True)
        violations = [d for d in deadlines_resp["deadlines"] if d["status"] in ("due", "overdue")]
        for card in snapshot.cards.values():
            ch = snapshot.cardholders.get(card.cardholder)
            if card.status == "active" and ch and ch.status == "blocked":
                violations.append({
                    "deadline_id": f"dl_card_blocked_{card.id}", "kind": "card_blocked",
                    "subject_type": "card", "subject_id": card.id, "due_at": today,
                    "days_remaining": 0, "status": "open",
                    "consequence": "Cardholder blocked; future authorizations will decline",
                })
        return {
            "reconciled": reconciled,
            "balance_reconciliation": {
                "current_balance": fa.current_balance,
                "held": held,
                "available_balance": fa.available_balance,
                "expected_available_balance": expected_available,
            },
            "violations": violations,
        }


# ---------------------------------------------------------------------------
# Module helpers
# ---------------------------------------------------------------------------

def _err(etype: str, code: str, message: str, param: str) -> dict:
    return {"error": {"type": etype, "code": code, "message": message,
                      "param": param, "request_id": "req_OWDf4Mb5QdrvgM"}}


def _list_env(data: list, has_more: bool, url: str) -> dict:
    return {"object": "list", "data": data, "has_more": has_more, "url": url}


def _validate_spending_controls(sc: Optional[dict]) -> None:
    if not sc:
        return
    for lim in sc.get("spending_limits") or []:
        amt = lim.get("amount")
        interval = lim.get("interval")
        if amt is None or amt <= 0:
            raise ValueError("spending_limits amount must be positive")
        if interval is not None and interval not in ("all_time", "daily", "weekly", "monthly", "per_authorization"):
            raise ValueError("invalid spending limit interval")


def _build_spending_controls(sc: Optional[dict]) -> CardholderSpendingControls:
    sc = sc or {}
    return CardholderSpendingControls(
        allowed_categories=sc.get("allowed_categories") or [],
        blocked_categories=sc.get("blocked_categories") or [],
        spending_limits=sc.get("spending_limits") or [],
    )


def _build_card_controls(sc: Optional[dict]) -> CardSpendingControls:
    if not sc:
        return CardSpendingControls()
    return CardSpendingControls(
        allowed_categories=sc.get("allowed_categories"),
        blocked_categories=sc.get("blocked_categories"),
        spending_limits=sc.get("spending_limits") or [],
    )


def _was_inactive(card: Card) -> bool:
    return card.type == "physical" and card.activation_expiry is not None


def _valid_transition(current: str, target: str) -> bool:
    if current in ("lost", "stolen"):
        return False
    if target in ("lost", "stolen"):
        return current == "active"
    if target == "canceled":
        return current in ("inactive", "active")
    if target == "active":
        return current in ("inactive",)
    if target == "inactive":
        return current in ("active",)
    return False


def _cardholder_to_dict(ch: Cardholder) -> dict:
    billing = {"address": {"city": ch.billing.city, "country": ch.billing.country,
                           "line1": ch.billing.line1, "line2": ch.billing.line2,
                           "postal_code": ch.billing.postal_code, "state": ch.billing.state}}
    return {
        "id": ch.id, "object": ch.object, "type": ch.type, "name": ch.name,
        "email": ch.email, "phone_number": ch.phone_number, "billing": billing,
        "individual": ch.individual, "company": ch.company,
        "spending_controls": {
            "allowed_categories": ch.spending_controls.allowed_categories,
            "blocked_categories": ch.spending_controls.blocked_categories,
            "spending_limits": ch.spending_controls.spending_limits,
        },
        "status": ch.status, "metadata": ch.metadata, "created": ch.created,
    }


def _card_to_dict(c: Card) -> dict:
    return {
        "id": c.id, "object": c.object, "brand": c.brand, "type": c.type,
        "name": c.name, "last4": c.last4, "exp_month": c.exp_month,
        "exp_year": c.exp_year, "cvc": c.cvc, "cardholder": c.cardholder,
        "status": c.status, "cancellation_reason": c.cancellation_reason,
        "spending_controls": {
            "allowed_categories": c.spending_controls.allowed_categories,
            "blocked_categories": c.spending_controls.blocked_categories,
            "spending_limits": c.spending_controls.spending_limits,
        },
        "shipping": c.shipping.model_dump() if c.shipping else None,
        "replaced_by": c.replaced_by, "replacement_for": c.replacement_for,
        "activation_expiry": c.activation_expiry, "metadata": c.metadata,
        "created": c.created,
    }


def _auth_to_dict(a: Authorization) -> dict:
    return {
        "id": a.id, "object": a.object, "status": a.status, "approved": a.approved,
        "authorization_method": a.authorization_method, "card": a.card,
        "cardholder": a.cardholder, "amount": a.amount, "held_amount": a.held_amount,
        "total_amount": a.total_amount, "currency": a.currency,
        "requesting_currency": a.requesting_currency,
        "merchant_data": {
            "category": a.merchant_data.category,
            "category_code": a.merchant_data.category_code,
            "name": a.merchant_data.name, "city": a.merchant_data.city,
            "state": a.merchant_data.state, "postal_code": a.merchant_data.postal_code,
            "country": a.merchant_data.country,
        },
        "declined_reason": a.declined_reason,
        "is_held_amount_controllable": a.is_held_amount_controllable,
        "pending_request": {
            "amount": a.pending_request.amount,
            "amount_details": a.pending_request.amount_details,
            "currency": a.pending_request.currency,
            "is_amount_controllable": a.pending_request.is_amount_controllable,
            "merchant_data": a.pending_request.merchant_data,
        },
        "request_history": a.request_history, "created": a.created,
    }


def _txn_to_dict(t: Transaction) -> dict:
    return {
        "id": t.id, "object": t.object, "type": t.type, "status": t.status,
        "amount": t.amount, "currency": t.currency, "authorization": t.authorization,
        "card": t.card, "cardholder": t.cardholder,
        "balance_transaction": t.balance_transaction, "dispute": t.dispute,
        "merchant_amount": t.merchant_amount, "merchant_currency": t.merchant_currency,
        "merchant_data": {"name": t.merchant_data.name, "category": t.merchant_data.category},
        "purchase_details": t.purchase_details.model_dump(),
        "metadata": t.metadata, "created": t.created,
    }


def _dispute_to_dict(d: IssuingDispute) -> dict:
    return {
        "id": d.id, "object": d.object, "reason": d.reason, "amount": d.amount,
        "currency": d.currency, "transaction": d.transaction, "card": d.card,
        "status": d.status, "submitted_at": d.submitted_at,
        "evidence_due_at": d.evidence_due_at,
        "evidence": d.evidence.model_dump(),
        "balance_transactions": d.balance_transactions,
        "metadata": d.metadata, "created": d.created, "updated": d.updated,
    }


def _balance_to_dict(fa: FinancialAccount) -> dict:
    # Derive the cash/issued blocks from the accounting identity available = current - held.
    held = fa.balance.issued.held
    available = fa.current_balance - held
    return {
        "id": fa.id, "object": fa.object, "currency": fa.currency,
        "balance": {
            "cash": {"available": available, "held": held},
            "issued": {"available": available, "held": held},
        },
        "current_balance": fa.current_balance,
        "available_balance": fa.available_balance,
        "created": fa.created,
    }


def _statement_to_dict(s: Statement) -> dict:
    return {
        "id": s.id, "object": s.object,
        "period": {"interval_start": s.period.interval_start,
                   "interval_end": s.period.interval_end},
        "currency": s.currency,
        "subtotals": {
            "unheld": s.subtotals.unheld, "processing": s.subtotals.processing,
            "disputed": s.subtotals.disputed, "approved": s.subtotals.approved,
            "declined": s.subtotals.declined, "total": s.subtotals.total,
        },
        "total": s.total, "status": s.status, "due_at": s.due_at,
        "settlements": s.settlements, "created": s.created,
    }


def _settlement_to_dict(sh: Settlement) -> dict:
    return {
        "id": sh.id, "object": sh.object, "bin": sh.bin, "amount": sh.amount,
        "transaction_amount": sh.transaction_amount, "currency": sh.currency,
        "merchant_bank_account": sh.merchant_bank_account,
        "clearing_date": sh.clearing_date, "funding_due_at": sh.funding_due_at,
        "status": sh.status, "created": sh.created,
    }


def _deadline_status(days_remaining: int) -> str:
    if days_remaining < 0:
        return "overdue"
    if days_remaining == 0:
        return "due"
    return "open"


TOOL_CLASS = IssuingCardOperationsDesk