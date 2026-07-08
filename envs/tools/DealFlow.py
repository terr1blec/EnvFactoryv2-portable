from pydantic import BaseModel, Field, model_validator
from typing import Dict, List, Optional, Any
from src.utils.decorator import tool
import re

# ──────────────────────────────────────────────
# Stage / Probability / Forecast definitions
# ──────────────────────────────────────────────
STAGE_MAP = {
    "Prospecting":           {"probability": 10,  "forecast_category": "Pipeline",  "is_closed": False, "is_won": False},
    "Qualification":         {"probability": 20,  "forecast_category": "Pipeline",  "is_closed": False, "is_won": False},
    "Needs Analysis":        {"probability": 30,  "forecast_category": "Pipeline",  "is_closed": False, "is_won": False},
    "Value Proposition":     {"probability": 50,  "forecast_category": "Best Case", "is_closed": False, "is_won": False},
    "Id. Decision Makers":   {"probability": 60,  "forecast_category": "Best Case", "is_closed": False, "is_won": False},
    "Perception Analysis":   {"probability": 70,  "forecast_category": "Best Case", "is_closed": False, "is_won": False},
    "Proposal/Price Quote":  {"probability": 80,  "forecast_category": "Commit",    "is_closed": False, "is_won": False},
    "Negotiation/Review":    {"probability": 90,  "forecast_category": "Commit",    "is_closed": False, "is_won": False},
    "Closed Won":            {"probability": 100, "forecast_category": "Closed",    "is_closed": True,  "is_won": True},
    "Closed Lost":           {"probability": 0,   "forecast_category": "Closed",    "is_closed": True,  "is_won": False},
}

ACCOUNT_TYPES = ["Prospect", "Customer-Direct", "Customer-Channel", "Channel Partner", "Reseller"]
LEAD_STATUSES = ["Open-Not Contacted", "Working-Contacted", "Closed-Converted", "Closed-Not Converted"]
LEAD_SOURCES = ["Web", "Phone Referral", "Partner Referral", "Purchased List", "Other"]
OPPORTUNITY_TYPES = ["New Business", "Existing Business", "Upgrade"]
QUOTE_STATUSES = ["Draft", "In Review", "Approved", "Rejected", "Presented", "Ordered"]
ORDER_STATUSES = ["Draft", "Activated", "Completed", "Canceled"]
CAMPAIGN_TYPES = ["Email", "Webinar", "Trade Show", "Social Media", "Direct Mail", "Other"]
CAMPAIGN_STATUSES = ["Planned", "In Progress", "Completed", "Aborted"]
TASK_STATUSES = ["Not Started", "In Progress", "Completed", "Deferred"]
TASK_PRIORITIES = ["High", "Normal", "Low"]
APPROVAL_STATUSES = ["Pending", "Approved", "Rejected", "Recalled"]

DISCOUNT_MAX_NO_APPROVAL = 40
DISCOUNT_ABSOLUTE_MAX = 90

# ──────────────────────────────────────────────
# Pydantic models
# ──────────────────────────────────────────────

class User(BaseModel):
    user_id: str = Field(default="", description="Auto-generated unique identifier, prefix usr_")
    username: str = Field(default="", pattern=r"^[a-zA-Z0-9]{3,80}$", description="Login name, 3-80 chars, alphanumeric, unique")
    first_name: str = Field(default="", min_length=1, max_length=50, description="Given name, 1-50 chars")
    last_name: str = Field(default="", min_length=1, max_length=50, description="Family name, 1-50 chars")
    email: str = Field(default="", max_length=254, description="Valid email, unique")
    is_active: bool = Field(default=True, description="Whether user can log in")
    manager_id: Optional[str] = Field(default=None, description="FK to User, nullable")
    profile_id: Optional[str] = Field(default=None, description="FK to Profile, nullable")


class Profile(BaseModel):
    profile_id: str = Field(default="", description="Auto-generated, prefix pro_")
    name: str = Field(default="", min_length=1, max_length=100, description="1-100 chars, unique")
    permissions: Dict[str, Any] = Field(default={}, description="Key permissions map")


class Account(BaseModel):
    account_id: str = Field(default="", description="Auto-generated, prefix acc_")
    name: str = Field(default="", min_length=1, max_length=255, description="1-255 chars, required, case-insensitive unique")
    type: str = Field(default="Prospect", description="Picklist: Prospect, Customer-Direct, etc.")
    industry: Optional[str] = Field(default=None, description="Picklist from reference, nullable")
    annual_revenue: Optional[float] = Field(default=None, ge=0, description=">=0, nullable")
    number_of_employees: Optional[int] = Field(default=None, ge=0, description=">=0, nullable")
    billing_street: Optional[str] = Field(default=None, max_length=255, description="1-255 chars, nullable")
    billing_city: Optional[str] = Field(default=None, max_length=50, description="1-50 chars, nullable")
    billing_state: Optional[str] = Field(default=None, pattern=r"^[A-Z]{2}$", description="2-char state code, nullable")
    billing_postal_code: Optional[str] = Field(default=None, min_length=5, max_length=10, description="5-10 chars, nullable")
    billing_country: Optional[str] = Field(default=None, pattern=r"^[A-Z]{2}$", description="ISO alpha-2 code, nullable")
    phone: Optional[str] = Field(default=None, min_length=10, max_length=20, description="10-20 chars, nullable")
    website: Optional[str] = Field(default=None, max_length=255, description="Valid URL, max 255 chars, nullable")
    parent_id: Optional[str] = Field(default=None, description="FK to Account, self-referential, nullable")
    owner_id: str = Field(default="", description="FK to User")
    description: str = Field(default="", max_length=32000, description="Max 32,000 chars")
    is_active: bool = Field(default=True, description="Whether account is active")
    created_at: str = Field(default="", description="ISO 8601 timestamp")


class Contact(BaseModel):
    contact_id: str = Field(default="", description="Auto-generated, prefix con_")
    account_id: str = Field(default="", description="FK to Account, required")
    first_name: str = Field(default="", min_length=1, max_length=50, description="1-50 chars, required")
    last_name: str = Field(default="", min_length=1, max_length=50, description="1-50 chars, required")
    email: Optional[str] = Field(default=None, max_length=80, description="Valid email, max 80 chars, nullable")
    phone: Optional[str] = Field(default=None, min_length=10, max_length=20, description="10-20 chars, nullable")
    title: Optional[str] = Field(default=None, max_length=128, description="1-128 chars, nullable")
    department: Optional[str] = Field(default=None, max_length=100, description="1-100 chars, nullable")
    birthdate: Optional[str] = Field(default=None, description="ISO 8601 date, past, nullable")
    lead_source: Optional[str] = Field(default=None, description="Picklist from reference, nullable")
    reports_to_id: Optional[str] = Field(default=None, description="FK to Contact, nullable")
    owner_id: str = Field(default="", description="FK to User")
    is_active: bool = Field(default=True, description="Whether contact is active")
    created_at: str = Field(default="", description="ISO 8601 timestamp")


class Lead(BaseModel):
    lead_id: str = Field(default="", description="Auto-generated, prefix lea_")
    first_name: Optional[str] = Field(default=None, min_length=1, max_length=50, description="1-50 chars, nullable")
    last_name: str = Field(default="", min_length=1, max_length=50, description="1-50 chars, required")
    company: str = Field(default="", min_length=1, max_length=255, description="1-255 chars, required")
    status: str = Field(default="Open-Not Contacted", description="Picklist: Open-Not Contacted, Working-Contacted, Closed-Converted, Closed-Not Converted")
    email: Optional[str] = Field(default=None, max_length=80, description="Valid email, max 80 chars, nullable")
    phone: Optional[str] = Field(default=None, min_length=10, max_length=20, description="10-20 chars, nullable")
    title: Optional[str] = Field(default=None, max_length=128, description="1-128 chars, nullable")
    industry: Optional[str] = Field(default=None, description="Picklist from reference, nullable")
    annual_revenue: Optional[float] = Field(default=None, ge=0, description=">=0, nullable")
    lead_source: str = Field(default="Other", description="Picklist: Web, Phone Referral, etc.")
    rating: Optional[str] = Field(default=None, description="Picklist: Hot, Warm, Cold, nullable")
    is_converted: bool = Field(default=False, description="Read-only, whether lead has been converted")
    converted_account_id: Optional[str] = Field(default=None, description="FK to Account, read-only, nullable")
    converted_contact_id: Optional[str] = Field(default=None, description="FK to Contact, read-only, nullable")
    converted_opportunity_id: Optional[str] = Field(default=None, description="FK to Opportunity, read-only, nullable")
    converted_date: Optional[str] = Field(default=None, description="ISO 8601 date, read-only, nullable")
    owner_id: str = Field(default="", description="FK to User")
    description: str = Field(default="", max_length=32000, description="Max 32,000 chars")
    created_at: str = Field(default="", description="ISO 8601 timestamp")


class Opportunity(BaseModel):
    opportunity_id: str = Field(default="", description="Auto-generated, prefix opp_")
    name: str = Field(default="", min_length=1, max_length=255, description="1-255 chars, required")
    account_id: Optional[str] = Field(default=None, description="FK to Account, nullable")
    stage_name: str = Field(default="Prospecting", description="Picklist from sales process, required")
    close_date: str = Field(default="", description="ISO 8601 date, required")
    amount: Optional[float] = Field(default=None, ge=0, description=">=0, nullable")
    probability: float = Field(default=10, ge=0, le=100, description="0-100")
    expected_revenue: float = Field(default=0, ge=0, description="Computed: amount*probability/100, read-only")
    forecast_category: str = Field(default="Pipeline", description="Computed from stage, read-only")
    lead_source: Optional[str] = Field(default=None, description="Picklist from reference, nullable")
    type: str = Field(default="New Business", description="Picklist: New Business, Existing Business, Upgrade")
    next_step: Optional[str] = Field(default=None, max_length=255, description="Max 255 chars, nullable")
    is_closed: bool = Field(default=False, description="Computed from stage, read-only")
    is_won: bool = Field(default=False, description="Computed from stage, read-only")
    owner_id: str = Field(default="", description="FK to User")
    pricebook2_id: Optional[str] = Field(default=None, description="FK to Pricebook2, nullable")
    synced_quote_id: Optional[str] = Field(default=None, description="FK to Quote, nullable")
    description: str = Field(default="", max_length=32000, description="Max 32,000 chars")
    created_at: str = Field(default="", description="ISO 8601 timestamp")
    is_probability_manual: bool = Field(default=False, description="Whether probability was manually overridden; persist across stage changes")


class OpportunityLineItem(BaseModel):
    opportunity_line_item_id: str = Field(default="", description="Auto-generated, prefix oli_")
    opportunity_id: str = Field(default="", description="FK to Opportunity, required")
    pricebook_entry_id: str = Field(default="", description="FK to PricebookEntry, required")
    product2_id: str = Field(default="", description="FK to Product2, denormalized")
    quantity: float = Field(default=1, gt=0, description=">0, required")
    unit_price: float = Field(default=0, ge=0, description=">=0, required")
    total_price: float = Field(default=0, ge=0, description="Computed: quantity*unit_price, read-only")
    discount_percent: float = Field(default=0, ge=0, le=100, description="0-100, nullable")
    description: str = Field(default="", max_length=255, description="Max 255 chars")


class Product2(BaseModel):
    product2_id: str = Field(default="", description="Auto-generated, prefix prd_")
    name: str = Field(default="", min_length=1, max_length=255, description="1-255 chars, required")
    product_code: str = Field(default="", min_length=1, max_length=100, description="1-100 chars, unique, required")
    description: str = Field(default="", max_length=32000, description="Max 32,000 chars")
    is_active: bool = Field(default=True, description="Whether product is sellable")
    family: Optional[str] = Field(default=None, description="Picklist from reference, nullable")


class Pricebook2(BaseModel):
    pricebook2_id: str = Field(default="", description="Auto-generated, prefix pb_")
    name: str = Field(default="", min_length=1, max_length=255, description="1-255 chars, required, unique")
    description: str = Field(default="", max_length=32000, description="Max 32,000 chars")
    is_active: bool = Field(default=True, description="Whether price book is active")
    is_standard: bool = Field(default=False, description="Read-only, whether this is the standard price book")


class PricebookEntry(BaseModel):
    pricebook_entry_id: str = Field(default="", description="Auto-generated, prefix pbe_")
    pricebook2_id: str = Field(default="", description="FK to Pricebook2, required")
    product2_id: str = Field(default="", description="FK to Product2, required")
    unit_price: float = Field(default=0, gt=0, description=">0, required")
    is_active: bool = Field(default=True, description="Whether entry is active")
    use_standard_price: bool = Field(default=False, description="Whether to use standard price book's price")


class Quote(BaseModel):
    quote_id: str = Field(default="", description="Auto-generated, prefix qte_")
    name: str = Field(default="", min_length=1, max_length=255, description="1-255 chars, required")
    opportunity_id: str = Field(default="", description="FK to Opportunity, required")
    pricebook2_id: str = Field(default="", description="FK to Pricebook2, required")
    status: str = Field(default="Draft", description="Picklist: Draft, In Review, Approved, Rejected, Presented, Ordered")
    grand_total: float = Field(default=0, ge=0, description="Computed, read-only")
    discount_percent: float = Field(default=0, ge=0, le=100, description="0-100, nullable")
    billing_street: Optional[str] = Field(default=None, max_length=255, description="Max 255 chars, nullable")
    billing_city: Optional[str] = Field(default=None, max_length=50, description="Max 50 chars, nullable")
    billing_state: Optional[str] = Field(default=None, pattern=r"^[A-Z]{2}$", description="2-char state code, nullable")
    billing_postal_code: Optional[str] = Field(default=None, min_length=5, max_length=10, description="5-10 chars, nullable")
    billing_country: Optional[str] = Field(default=None, pattern=r"^[A-Z]{2}$", description="ISO alpha-2, nullable")
    description: str = Field(default="", max_length=32000, description="Max 32,000 chars")
    created_at: str = Field(default="", description="ISO 8601 timestamp")


class QuoteLineItem(BaseModel):
    quote_line_item_id: str = Field(default="", description="Auto-generated, prefix qli_")
    quote_id: str = Field(default="", description="FK to Quote, required")
    pricebook_entry_id: str = Field(default="", description="FK to PricebookEntry, required")
    product2_id: str = Field(default="", description="FK to Product2, denormalized")
    quantity: float = Field(default=1, gt=0, description=">0, required")
    unit_price: float = Field(default=0, ge=0, description=">=0, required")
    total_price: float = Field(default=0, ge=0, description="Computed, read-only")
    discount_percent: float = Field(default=0, ge=0, le=100, description="0-100, nullable")


class OrderItem(BaseModel):
    order_item_id: str = Field(default="", description="Auto-generated, prefix oit_")
    order_id: str = Field(default="", description="FK to Order, required")
    pricebook_entry_id: str = Field(default="", description="FK to PricebookEntry, required")
    product2_id: str = Field(default="", description="FK to Product2, denormalized")
    quantity: float = Field(default=1, gt=0, description=">0, required")
    unit_price: float = Field(default=0, ge=0, description=">=0, required")
    total_price: float = Field(default=0, ge=0, description="Computed, read-only")
    discount_percent: float = Field(default=0, ge=0, le=100, description="0-100, nullable")


class Order(BaseModel):
    order_id: str = Field(default="", description="Auto-generated, prefix ord_")
    account_id: str = Field(default="", description="FK to Account, required")
    opportunity_id: Optional[str] = Field(default=None, description="FK to Opportunity, nullable")
    quote_id: Optional[str] = Field(default=None, description="FK to Quote, nullable")
    status: str = Field(default="Draft", description="Picklist: Draft, Activated, Completed, Canceled")
    effective_date: str = Field(default="", description="ISO 8601 date, required")
    total_amount: float = Field(default=0, ge=0, description="Computed, read-only")
    description: str = Field(default="", max_length=32000, description="Max 32,000 chars")
    activated_at: Optional[str] = Field(default=None, description="ISO 8601, nullable")
    created_at: str = Field(default="", description="ISO 8601 timestamp")


class Campaign(BaseModel):
    campaign_id: str = Field(default="", description="Auto-generated, prefix cmp_")
    name: str = Field(default="", min_length=1, max_length=255, description="1-255 chars, required")
    type: str = Field(default="Other", description="Picklist: Email, Webinar, Trade Show, etc.")
    status: str = Field(default="Planned", description="Picklist: Planned, In Progress, Completed, Aborted")
    start_date: Optional[str] = Field(default=None, description="ISO 8601 date, nullable")
    end_date: Optional[str] = Field(default=None, description="ISO 8601 date, after start, nullable")
    budgeted_cost: Optional[float] = Field(default=None, ge=0, description=">=0, nullable")
    actual_cost: Optional[float] = Field(default=None, ge=0, description=">=0, nullable")
    expected_revenue: Optional[float] = Field(default=None, ge=0, description=">=0, nullable")
    expected_response: Optional[float] = Field(default=None, ge=0, le=100, description="0-100, nullable")
    owner_id: str = Field(default="", description="FK to User")
    description: str = Field(default="", max_length=32000, description="Max 32,000 chars")
    created_at: str = Field(default="", description="ISO 8601 timestamp")


class CampaignMember(BaseModel):
    campaign_member_id: str = Field(default="", description="Auto-generated, prefix cmb_")
    campaign_id: str = Field(default="", description="FK to Campaign, required")
    lead_id: Optional[str] = Field(default=None, description="FK to Lead, mutually exclusive with contact_id, nullable")
    contact_id: Optional[str] = Field(default=None, description="FK to Contact, mutually exclusive with lead_id, nullable")
    status: str = Field(default="Sent", description="Picklist per campaign, default 'Sent'")
    has_responded: bool = Field(default=False, description="Whether member has responded")
    response_date: Optional[str] = Field(default=None, description="ISO 8601 date, nullable")
    created_at: str = Field(default="", description="ISO 8601 timestamp")


class Task(BaseModel):
    task_id: str = Field(default="", description="Auto-generated, prefix tsk_")
    subject: str = Field(default="", min_length=1, max_length=255, description="1-255 chars, required")
    status: str = Field(default="Not Started", description="Picklist: Not Started, In Progress, Completed, Deferred")
    priority: str = Field(default="Normal", description="Picklist: High, Normal, Low")
    who_id: Optional[str] = Field(default=None, description="FK to Lead or Contact, nullable")
    what_id: Optional[str] = Field(default=None, description="FK to Account/Opportunity, nullable")
    activity_date: Optional[str] = Field(default=None, description="ISO 8601 date, nullable")
    description: str = Field(default="", max_length=32000, description="Max 32,000 chars")
    owner_id: str = Field(default="", description="FK to User")
    is_closed: bool = Field(default=False, description="Whether completed")
    created_at: str = Field(default="", description="ISO 8601 timestamp")


class ApprovalSubmission(BaseModel):
    approval_submission_id: str = Field(default="", description="Auto-generated, prefix aps_")
    target_object_type: str = Field(default="", description="e.g., 'Opportunity'")
    target_record_id: str = Field(default="", description="FK to the submitted record")
    status: str = Field(default="Pending", description="Picklist: Pending, Approved, Rejected, Recalled")
    submitted_by_id: str = Field(default="", description="FK to User")
    approver_id: Optional[str] = Field(default=None, description="FK to User, nullable")
    comments: str = Field(default="", max_length=32000, description="Max 32,000 chars")
    is_locked: bool = Field(default=True, description="Whether target record is locked")
    created_at: str = Field(default="", description="ISO 8601 timestamp")


# ──────────────────────────────────────────────────────────
# Main scenario model
# ──────────────────────────────────────────────────────────
class DealFlowScenario(BaseModel):
    current_time: str = Field(default="2025-01-01T00:00:00Z", description="Current time as ISO-8601 string")
    current_user_id: str = Field(default="usr_0000001", description="Acting user for default ownership")

    counters: Dict[str, int] = Field(default_factory=lambda: {
        "usr": 1, "pro": 1, "acc": 1, "con": 1, "lea": 1, "opp": 1, "oli": 1,
        "prd": 1, "pb": 1, "pbe": 1, "qte": 1, "qli": 1, "ord": 1, "oit": 1,
        "cmp": 1, "cmb": 1, "tsk": 1, "aps": 1
    })

    users: Dict[str, User] = Field(default={})
    profiles: Dict[str, Profile] = Field(default={})
    accounts: Dict[str, Account] = Field(default={})
    contacts: Dict[str, Contact] = Field(default={})
    leads: Dict[str, Lead] = Field(default={})
    opportunities: Dict[str, Opportunity] = Field(default={})
    opportunity_line_items: Dict[str, OpportunityLineItem] = Field(default={})
    products: Dict[str, Product2] = Field(default={})
    pricebooks: Dict[str, Pricebook2] = Field(default_factory=lambda: {
        "pb_standard": Pricebook2(
            pricebook2_id="pb_standard",
            name="Standard Price Book",
            description="Standard price book",
            is_active=True,
            is_standard=True
        )
    })
    pricebook_entries: Dict[str, PricebookEntry] = Field(default={})
    quotes: Dict[str, Quote] = Field(default={})
    quote_line_items: Dict[str, QuoteLineItem] = Field(default={})
    orders: Dict[str, Order] = Field(default={})
    order_items: Dict[str, OrderItem] = Field(default={})
    campaigns: Dict[str, Campaign] = Field(default={})
    campaign_members: Dict[str, CampaignMember] = Field(default={})
    tasks: Dict[str, Task] = Field(default={})
    approval_submissions: Dict[str, ApprovalSubmission] = Field(default={})


DATABASE_SCHEMA = [
    User, Profile, Account, Contact, Lead, Opportunity, OpportunityLineItem,
    Product2, Pricebook2, PricebookEntry, Quote, QuoteLineItem, OrderItem, Order,
    Campaign, CampaignMember, Task, ApprovalSubmission, DealFlowScenario
]


# ──────────────────────────────────────────────────────────
# Environment class
# ──────────────────────────────────────────────────────────
class DealFlow:
    """CRM environment inspired by Salesforce."""

    def __init__(self, config: dict):
        self.config = DealFlowScenario(**config)

    # ── helpers ────────────────────────────────────────────

    def _generate_id(self, prefix: str) -> str:
        c = self.config.counters.get(prefix, 1)
        self.config.counters[prefix] = c + 1
        return f"{prefix}_{c:07d}"

    def _now(self) -> str:
        return self.config.current_time

    def _get_user(self, user_id: str, required: bool = True) -> Optional[User]:
        u = self.config.users.get(user_id)
        if required and u is None:
            raise ValueError(f"User not found: {user_id}")
        return u

    def _get_account(self, account_id: str) -> Account:
        a = self.config.accounts.get(account_id)
        if a is None:
            raise ValueError(f"Account not found: {account_id}")
        return a

    def _get_contact(self, contact_id: str) -> Contact:
        c = self.config.contacts.get(contact_id)
        if c is None:
            raise ValueError(f"Contact not found: {contact_id}")
        return c

    def _get_lead(self, lead_id: str) -> Lead:
        l = self.config.leads.get(lead_id)
        if l is None:
            raise ValueError(f"Lead not found: {lead_id}")
        return l

    def _get_opportunity(self, opp_id: str) -> Opportunity:
        o = self.config.opportunities.get(opp_id)
        if o is None:
            raise ValueError(f"Opportunity not found: {opp_id}")
        return o

    def _get_product2(self, product2_id: str) -> Product2:
        p = self.config.products.get(product2_id)
        if p is None:
            raise ValueError(f"Product not found: {product2_id}")
        return p

    def _get_pricebook(self, pb_id: str) -> Pricebook2:
        p = self.config.pricebooks.get(pb_id)
        if p is None:
            raise ValueError(f"Pricebook not found: {pb_id}")
        return p

    def _get_pricebook_entry(self, pbe_id: str) -> PricebookEntry:
        p = self.config.pricebook_entries.get(pbe_id)
        if p is None:
            raise ValueError(f"PricebookEntry not found: {pbe_id}")
        return p

    def _get_quote(self, quote_id: str) -> Quote:
        q = self.config.quotes.get(quote_id)
        if q is None:
            raise ValueError(f"Quote not found: {quote_id}")
        return q

    def _get_campaign(self, campaign_id: str) -> Campaign:
        c = self.config.campaigns.get(campaign_id)
        if c is None:
            raise ValueError(f"Campaign not found: {campaign_id}")
        return c

    def _is_email_valid(self, email: str) -> bool:
        return bool(re.match(r'^[^@\s]+@[^@\s]+\.[^@\s]+$', email))

    def _validate_email(self, email: Optional[str], max_len: int = 254):
        if email is not None:
            if len(email) > max_len:
                raise ValueError(f"Email exceeds {max_len} characters")
            if not self._is_email_valid(email):
                raise ValueError(f"Invalid email format: {email}")

    def _check_account_name_unique(self, name: str, exclude_id: Optional[str] = None):
        name_lower = name.lower()
        for aid, a in self.config.accounts.items():
            if exclude_id and aid == exclude_id:
                continue
            if a.name.lower() == name_lower:
                raise ValueError(f"Account name already exists (case-insensitive): {name}")

    def _check_account_depth(self, account_id: str, visited: Optional[set] = None) -> int:
        if visited is None:
            visited = set()
        if account_id in visited:
            raise ValueError("Circular reference detected in account hierarchy")
        visited.add(account_id)
        a = self._get_account(account_id)
        if a.parent_id is None:
            return 1
        if a.parent_id == account_id:
            raise ValueError("Account cannot be its own parent")
        if len(visited) > 500:
            raise ValueError("Account hierarchy depth exceeds 500 levels")
        return 1 + self._check_account_depth(a.parent_id, visited)

    def _validate_account_parent(self, parent_id: Optional[str], current_id: Optional[str] = None):
        if parent_id is None:
            return
        parent = self._get_account(parent_id)
        if not parent.is_active:
            raise ValueError(f"Parent account {parent_id} is not active")
        visited = set()
        if current_id:
            visited.add(current_id)
        self._check_account_depth(parent_id, visited)

    def _has_active_children(self, account_id: str) -> bool:
        for aid, a in self.config.accounts.items():
            if a.parent_id == account_id and a.is_active:
                return True
        return False

    def _apply_stage(self, opp: Opportunity, stage_name: str,
                     override_probability: Optional[float] = None,
                     is_probability_from_creation: bool = False):
        """Apply a stage transition.

        - Always updates forecast_category, is_closed, is_won.
        - If override_probability is provided explicitly, use it and mark manual.
        - If is_probability_from_creation (initial creation), always set the stage default.
        - Otherwise (stage change without explicit probability nor manual override):
          set probability to stage default.
        - If probability is not provided and is_probability_manual is True, keep existing.
        """
        stage = STAGE_MAP.get(stage_name)
        if stage is None:
            raise ValueError(f"Invalid stage name: {stage_name}")
        opp.stage_name = stage_name

        if is_probability_from_creation:
            # Creation always uses stage default and marks as non-manual
            opp.probability = stage["probability"]
            opp.is_probability_manual = False
        elif override_probability is not None:
            # Explicit probability provided: use it and mark manual
            opp.probability = override_probability
            opp.is_probability_manual = True
        elif opp.is_probability_manual:
            # Manual override was previously set; preserve existing probability
            pass
        else:
            # No manual override, no creation flag: set to stage default
            opp.probability = stage["probability"]
            opp.is_probability_manual = False

        # Terminal stages (Closed Won / Closed Lost) must use stage-defined probability,
        # overriding any manual override from non-terminal stages
        if stage["is_closed"]:
            opp.probability = stage["probability"]
            opp.is_probability_manual = False

        opp.forecast_category = stage["forecast_category"]
        opp.is_closed = stage["is_closed"]
        opp.is_won = stage["is_won"]
        amount = opp.amount or 0
        opp.expected_revenue = amount * opp.probability / 100.0

    def _is_locked(self, record_id: str) -> bool:
        """Check if a record is locked by a pending approval submission."""
        for sid, sub in self.config.approval_submissions.items():
            if sub.target_record_id == record_id and sub.status == "Pending":
                return True
        return False

    def _has_discount_approval(self, record_id: str) -> bool:
        """Check if a record has an approved ApprovalSubmission for discount > 40%."""
        for sid, sub in self.config.approval_submissions.items():
            if sub.target_record_id == record_id and sub.status == "Approved":
                return True
        return False

    def _validate_discount(self, discount_percent: float, record_id: str,
                           fallback_record_id: Optional[str] = None):
        """Validate discount against policy. record_id is the target being validated.

        If the direct target does not have an approved submission, fallback_record_id
        (e.g. the linked opportunity) can be checked as well.
        """
        if discount_percent > DISCOUNT_ABSOLUTE_MAX:
            raise ValueError(f"Discount {discount_percent}% exceeds maximum allowed {DISCOUNT_ABSOLUTE_MAX}%")
        if discount_percent > DISCOUNT_MAX_NO_APPROVAL:
            if self._has_discount_approval(record_id):
                return
            if fallback_record_id is not None and self._has_discount_approval(fallback_record_id):
                return
            raise ValueError(
                f"Discount {discount_percent}% exceeds {DISCOUNT_MAX_NO_APPROVAL}% "
                f"and requires an approved approval submission"
            )

    def _validate_quote_status_transition(self, current: str, new: str):
        transitions = {
            "Draft": ["In Review", "Rejected"],
            "In Review": ["Approved", "Rejected"],
            "Approved": ["Presented"],
            "Rejected": ["Draft"],
            "Presented": ["Ordered"],
            "Ordered": [],
        }
        allowed = transitions.get(current, [])
        if new not in allowed:
            raise ValueError(f"Cannot transition quote from '{current}' to '{new}'")

    def _validate_order_status_transition(self, current: str, new: str):
        transitions = {
            "Draft": ["Activated"],
            "Activated": ["Completed", "Canceled"],
            "Completed": [],
            "Canceled": [],
        }
        allowed = transitions.get(current, [])
        if new not in allowed:
            raise ValueError(f"Cannot transition order from '{current}' to '{new}'")

    def _recompute_quote_grand_total(self, quote_id: str):
        q = self._get_quote(quote_id)
        total = 0.0
        for qli in self.config.quote_line_items.values():
            if qli.quote_id == quote_id:
                total += qli.total_price
        if q.discount_percent > 0:
            total = total * (1 - q.discount_percent / 100.0)
        q.grand_total = total

    def _paginate(self, items: list, page: int, per_page: int) -> dict:
        total = len(items)
        start = (page - 1) * per_page
        end = start + per_page
        page_items = items[start:end]
        return {
            "data": page_items,
            "page": page,
            "per_page": per_page,
            "total": total,
            "total_pages": (total + per_page - 1) // per_page if per_page > 0 else 0,
        }

    # ── Account tools ──────────────────────────────────────

    @tool
    def create_account(self, name: str, type: str = "Prospect", industry: Optional[str] = None,
                       annual_revenue: Optional[float] = None, number_of_employees: Optional[int] = None,
                       billing_street: Optional[str] = None, billing_city: Optional[str] = None,
                       billing_state: Optional[str] = None, billing_postal_code: Optional[str] = None,
                       billing_country: Optional[str] = None, phone: Optional[str] = None,
                       website: Optional[str] = None, parent_id: Optional[str] = None,
                       owner_id: Optional[str] = None, description: str = "") -> dict:
        """Creates a new Account. Validates parent_id if provided (no circular reference). Default type: Prospect. Owner defaults to acting user.

        Args:
            name: Account name, 1-255 chars, case-insensitive unique.
            type: Picklist: Prospect, Customer-Direct, Customer-Channel, Channel Partner, Reseller.
            industry: Industry picklist, nullable.
            annual_revenue: Annual revenue, >=0.
            number_of_employees: Number of employees, >=0.
            billing_street: Billing street address, max 255.
            billing_city: Billing city, max 50.
            billing_state: 2-char state code.
            billing_postal_code: 5-10 chars.
            billing_country: ISO alpha-2 code.
            phone: Phone number, 10-20 chars.
            website: URL, max 255.
            parent_id: FK to Account, nullable.
            owner_id: FK to User, defaults to current_user_id.
            description: Max 32,000 chars.

        Returns:
            The created Account object.
        """
        aid = self._generate_id("acc")
        if type not in ACCOUNT_TYPES:
            raise ValueError(f"Invalid account type: {type}. Must be one of {ACCOUNT_TYPES}")
        if owner_id is None:
            owner_id = self.config.current_user_id
        self._get_user(owner_id)
        self._check_account_name_unique(name)

        if billing_state is not None and not re.match(r'^[A-Z]{2}$', billing_state):
            raise ValueError("billing_state must be a 2-letter uppercase code")
        if billing_country is not None and not re.match(r'^[A-Z]{2}$', billing_country):
            raise ValueError("billing_country must be an ISO alpha-2 code")
        if phone is not None and (len(phone) < 10 or len(phone) > 20):
            raise ValueError("phone must be 10-20 characters")
        if website is not None:
            if len(website) > 255:
                raise ValueError("website must be max 255 characters")

        self._validate_account_parent(parent_id)

        acc = Account(
            account_id=aid,
            name=name,
            type=type,
            industry=industry,
            annual_revenue=annual_revenue,
            number_of_employees=number_of_employees,
            billing_street=billing_street,
            billing_city=billing_city,
            billing_state=billing_state,
            billing_postal_code=billing_postal_code,
            billing_country=billing_country,
            phone=phone,
            website=website,
            parent_id=parent_id,
            owner_id=owner_id,
            description=description,
            is_active=True,
            created_at=self._now(),
        )
        self.config.accounts[aid] = acc
        return acc.model_dump()

    @tool
    def get_account(self, account_id: str) -> dict:
        """Retrieves a full Account by ID.

        Args:
            account_id: The Account ID.

        Returns:
            The Account object.
        """
        a = self._get_account(account_id)
        return a.model_dump()

    @tool
    def update_account(self, account_id: str, name: Optional[str] = None, type: Optional[str] = None,
                       industry: Optional[str] = None, annual_revenue: Optional[float] = None,
                       number_of_employees: Optional[int] = None, billing_street: Optional[str] = None,
                       billing_city: Optional[str] = None, billing_state: Optional[str] = None,
                       billing_postal_code: Optional[str] = None, billing_country: Optional[str] = None,
                       phone: Optional[str] = None, website: Optional[str] = None,
                       parent_id: Optional[str] = None, owner_id: Optional[str] = None,
                       description: Optional[str] = None) -> dict:
        """Updates mutable fields. Cannot introduce circular parent_id chain.

        Args:
            account_id: The Account ID to update.
            name: New name (case-insensitive unique).
            type: New type picklist.
            industry: New industry.
            annual_revenue: New annual revenue, >=0.
            number_of_employees: New employee count, >=0.
            billing_street: New street.
            billing_city: New city.
            billing_state: New state.
            billing_postal_code: New postal code.
            billing_country: New country.
            phone: New phone.
            website: New website.
            parent_id: New parent (validated for cycles).
            owner_id: New owner.
            description: New description.

        Returns:
            The updated Account object.
        """
        a = self._get_account(account_id)
        if name is not None:
            self._check_account_name_unique(name, exclude_id=account_id)
            a.name = name
        if type is not None:
            if type not in ACCOUNT_TYPES:
                raise ValueError(f"Invalid account type: {type}")
            a.type = type
        if industry is not None:
            a.industry = industry
        if annual_revenue is not None:
            if annual_revenue < 0:
                raise ValueError("annual_revenue must be >= 0")
            a.annual_revenue = annual_revenue
        if number_of_employees is not None:
            if number_of_employees < 0:
                raise ValueError("number_of_employees must be >= 0")
            a.number_of_employees = number_of_employees
        if billing_street is not None:
            a.billing_street = billing_street
        if billing_city is not None:
            a.billing_city = billing_city
        if billing_state is not None:
            if not re.match(r'^[A-Z]{2}$', billing_state):
                raise ValueError("billing_state must be a 2-letter uppercase code")
            a.billing_state = billing_state
        if billing_postal_code is not None:
            a.billing_postal_code = billing_postal_code
        if billing_country is not None:
            if not re.match(r'^[A-Z]{2}$', billing_country):
                raise ValueError("billing_country must be an ISO alpha-2 code")
            a.billing_country = billing_country
        if phone is not None:
            if len(phone) < 10 or len(phone) > 20:
                raise ValueError("phone must be 10-20 characters")
            a.phone = phone
        if website is not None:
            if len(website) > 255:
                raise ValueError("website must be max 255 characters")
            a.website = website
        if parent_id is not None:
            self._validate_account_parent(parent_id, current_id=account_id)
            a.parent_id = parent_id
        if owner_id is not None:
            self._get_user(owner_id)
            a.owner_id = owner_id
        if description is not None:
            if len(description) > 32000:
                raise ValueError("description exceeds 32,000 characters")
            a.description = description
        return a.model_dump()

    @tool
    def delete_account(self, account_id: str) -> dict:
        """Soft-deletes (is_active=false). Fails if account has Contacts, Opportunities, or Orders.

        Args:
            account_id: The Account ID to delete.

        Returns:
            Confirmation message.
        """
        a = self._get_account(account_id)
        for c in self.config.contacts.values():
            if c.account_id == account_id:
                raise ValueError(f"Cannot delete account {account_id}: it has associated Contacts")
        for o in self.config.opportunities.values():
            if o.account_id == account_id:
                raise ValueError(f"Cannot delete account {account_id}: it has associated Opportunities")
        for o in self.config.orders.values():
            if o.account_id == account_id:
                raise ValueError(f"Cannot delete account {account_id}: it has associated Orders")
        if self._has_active_children(account_id):
            raise ValueError(f"Cannot delete account {account_id}: it has active child accounts")
        a.is_active = False
        return {"message": f"Account {account_id} deactivated", "account_id": account_id}

    @tool
    def list_accounts(self, page: int = 1, per_page: int = 200, type: Optional[str] = None,
                      industry: Optional[str] = None, parent_id: Optional[str] = None,
                      owner_id: Optional[str] = None) -> dict:
        """Returns paginated list of Accounts filtered by optional criteria.

        Args:
            page: Page number, default 1.
            per_page: Items per page, default 200.
            type: Filter by account type.
            industry: Filter by industry.
            parent_id: Filter by parent account.
            owner_id: Filter by owner.

        Returns:
            Paginated result with data and metadata.
        """
        items = list(self.config.accounts.values())
        if type:
            items = [a for a in items if a.type == type]
        if industry:
            items = [a for a in items if a.industry == industry]
        if parent_id:
            items = [a for a in items if a.parent_id == parent_id]
        if owner_id:
            items = [a for a in items if a.owner_id == owner_id]
        items.sort(key=lambda a: a.created_at, reverse=True)
        return self._paginate([a.model_dump() for a in items], page, per_page)

    # ── Contact tools ──────────────────────────────────────

    @tool
    def create_contact(self, account_id: str, first_name: str, last_name: str,
                       email: Optional[str] = None, phone: Optional[str] = None,
                       title: Optional[str] = None, department: Optional[str] = None,
                       birthdate: Optional[str] = None, lead_source: Optional[str] = None,
                       reports_to_id: Optional[str] = None,
                       owner_id: Optional[str] = None) -> dict:
        """Creates a Contact under an existing active Account. Validates email uniqueness.

        Args:
            account_id: FK to an active Account.
            first_name: 1-50 chars, required.
            last_name: 1-50 chars, required.
            email: Valid email, max 80 chars, nullable.
            phone: 10-20 chars, nullable.
            title: 1-128 chars, nullable.
            department: 1-100 chars, nullable.
            birthdate: ISO 8601 date, past, nullable.
            lead_source: Picklist, nullable.
            reports_to_id: FK to Contact, nullable.
            owner_id: FK to User, defaults to current_user_id.

        Returns:
            The created Contact object.
        """
        cid = self._generate_id("con")
        acc = self._get_account(account_id)
        if not acc.is_active:
            raise ValueError(f"Account {account_id} is not active")
        if owner_id is None:
            owner_id = self.config.current_user_id
        self._get_user(owner_id)

        self._validate_email(email, 80)

        if phone is not None and (len(phone) < 10 or len(phone) > 20):
            raise ValueError("phone must be 10-20 characters")
        if reports_to_id is not None:
            self._get_contact(reports_to_id)

        if email is not None:
            for c in self.config.contacts.values():
                if c.email and c.email.lower() == email.lower():
                    raise ValueError(f"Email {email} already used by contact {c.contact_id}")

        contact = Contact(
            contact_id=cid,
            account_id=account_id,
            first_name=first_name,
            last_name=last_name,
            email=email,
            phone=phone,
            title=title,
            department=department,
            birthdate=birthdate,
            lead_source=lead_source,
            reports_to_id=reports_to_id,
            owner_id=owner_id,
            is_active=True,
            created_at=self._now(),
        )
        self.config.contacts[cid] = contact
        return contact.model_dump()

    @tool
    def get_contact(self, contact_id: str) -> dict:
        """Retrieves a full Contact by ID.

        Args:
            contact_id: The Contact ID.

        Returns:
            The Contact object.
        """
        c = self._get_contact(contact_id)
        return c.model_dump()

    @tool
    def update_contact(self, contact_id: str, first_name: Optional[str] = None,
                       last_name: Optional[str] = None, email: Optional[str] = None,
                       phone: Optional[str] = None, title: Optional[str] = None,
                       department: Optional[str] = None, birthdate: Optional[str] = None,
                       lead_source: Optional[str] = None, reports_to_id: Optional[str] = None,
                       owner_id: Optional[str] = None) -> dict:
        """Updates mutable fields of a Contact.

        Args:
            contact_id: Contact ID to update.
            first_name: New first name.
            last_name: New last name.
            email: New email (unique).
            phone: New phone.
            title: New title.
            department: New department.
            birthdate: New birthdate.
            lead_source: New lead source.
            reports_to_id: New manager contact.
            owner_id: New owner.

        Returns:
            The updated Contact object.
        """
        c = self._get_contact(contact_id)
        if first_name is not None:
            c.first_name = first_name
        if last_name is not None:
            c.last_name = last_name
        if email is not None:
            self._validate_email(email, 80)
            for other in self.config.contacts.values():
                if other.contact_id != contact_id and other.email and other.email.lower() == email.lower():
                    raise ValueError(f"Email {email} already used by contact {other.contact_id}")
            c.email = email
        if phone is not None:
            if len(phone) < 10 or len(phone) > 20:
                raise ValueError("phone must be 10-20 characters")
            c.phone = phone
        if title is not None:
            c.title = title
        if department is not None:
            c.department = department
        if birthdate is not None:
            c.birthdate = birthdate
        if lead_source is not None:
            c.lead_source = lead_source
        if reports_to_id is not None:
            self._get_contact(reports_to_id)
            c.reports_to_id = reports_to_id
        if owner_id is not None:
            self._get_user(owner_id)
            c.owner_id = owner_id
        return c.model_dump()

    @tool
    def delete_contact(self, contact_id: str) -> dict:
        """Hard-deletes a Contact.

        Args:
            contact_id: The Contact ID to delete.

        Returns:
            Confirmation message.
        """
        c = self._get_contact(contact_id)
        del self.config.contacts[contact_id]
        return {"message": f"Contact {contact_id} deleted", "contact_id": contact_id}

    @tool
    def list_contacts(self, page: int = 1, per_page: int = 200, account_id: Optional[str] = None,
                      email: Optional[str] = None, owner_id: Optional[str] = None) -> dict:
        """Returns paginated list of Contacts.

        Args:
            page: Page number, default 1.
            per_page: Items per page, default 200.
            account_id: Filter by account.
            email: Filter by email.
            owner_id: Filter by owner.

        Returns:
            Paginated result.
        """
        items = list(self.config.contacts.values())
        if account_id:
            items = [c for c in items if c.account_id == account_id]
        if email:
            items = [c for c in items if c.email and c.email.lower() == email.lower()]
        if owner_id:
            items = [c for c in items if c.owner_id == owner_id]
        items.sort(key=lambda c: c.created_at, reverse=True)
        return self._paginate([c.model_dump() for c in items], page, per_page)

    # ── Lead tools ─────────────────────────────────────────

    @tool
    def create_lead(self, last_name: str, company: str, first_name: Optional[str] = None,
                    status: str = "Open-Not Contacted", email: Optional[str] = None,
                    phone: Optional[str] = None, title: Optional[str] = None,
                    industry: Optional[str] = None, annual_revenue: Optional[float] = None,
                    lead_source: str = "Other", rating: Optional[str] = None,
                    owner_id: Optional[str] = None, description: str = "") -> dict:
        """Creates a new Lead with default status Open-Not Contacted.

        Args:
            last_name: 1-50 chars, required.
            company: 1-255 chars, required.
            first_name: 1-50 chars, nullable.
            status: Picklist from lead statuses.
            email: Valid email, max 80, nullable.
            phone: 10-20 chars, nullable.
            title: 1-128 chars, nullable.
            industry: Picklist, nullable.
            annual_revenue: >=0, nullable.
            lead_source: Picklist, default Other.
            rating: Hot/Warm/Cold, nullable.
            owner_id: FK to User, defaults to current_user_id.
            description: Max 32K.

        Returns:
            The created Lead object.
        """
        lid = self._generate_id("lea")
        if status not in LEAD_STATUSES:
            raise ValueError(f"Invalid lead status: {status}")
        if lead_source not in LEAD_SOURCES:
            raise ValueError(f"Invalid lead source: {lead_source}")
        if rating is not None and rating not in ("Hot", "Warm", "Cold"):
            raise ValueError(f"Invalid rating: {rating}")
        if owner_id is None:
            owner_id = self.config.current_user_id
        self._get_user(owner_id)
        self._validate_email(email, 80)
        if phone is not None and (len(phone) < 10 or len(phone) > 20):
            raise ValueError("phone must be 10-20 characters")

        lead = Lead(
            lead_id=lid,
            first_name=first_name,
            last_name=last_name,
            company=company,
            status=status,
            email=email,
            phone=phone,
            title=title,
            industry=industry,
            annual_revenue=annual_revenue,
            lead_source=lead_source,
            rating=rating,
            is_converted=False,
            owner_id=owner_id,
            description=description,
            created_at=self._now(),
        )
        self.config.leads[lid] = lead
        return lead.model_dump()

    @tool
    def get_lead(self, lead_id: str) -> dict:
        """Retrieves a full Lead by ID.

        Args:
            lead_id: The Lead ID.

        Returns:
            The Lead object.
        """
        l = self._get_lead(lead_id)
        return l.model_dump()

    @tool
    def update_lead(self, lead_id: str, first_name: Optional[str] = None,
                    last_name: Optional[str] = None, company: Optional[str] = None,
                    status: Optional[str] = None, email: Optional[str] = None,
                    phone: Optional[str] = None, title: Optional[str] = None,
                    industry: Optional[str] = None, annual_revenue: Optional[float] = None,
                    lead_source: Optional[str] = None, rating: Optional[str] = None,
                    owner_id: Optional[str] = None, description: Optional[str] = None) -> dict:
        """Updates mutable fields. Status transitions validated. Converted leads allow limited updates.

        Args:
            lead_id: Lead ID to update.
            first_name: New first name.
            last_name: New last name.
            company: New company.
            status: New status (picklist).
            email: New email.
            phone: New phone.
            title: New title.
            industry: New industry.
            annual_revenue: New annual revenue.
            lead_source: New lead source.
            rating: New rating.
            owner_id: New owner.
            description: New description.

        Returns:
            The updated Lead object.
        """
        l = self._get_lead(lead_id)
        if l.is_converted:
            allowed_fields = ["description"]
            changed = any(v is not None for k, v in
                         [("first_name", first_name), ("last_name", last_name), ("company", company),
                          ("status", status), ("email", email), ("phone", phone), ("title", title),
                          ("industry", industry), ("annual_revenue", annual_revenue),
                          ("lead_source", lead_source), ("rating", rating), ("owner_id", owner_id)])
            if changed:
                raise ValueError("Cannot modify most fields on a converted lead")
            if description is not None:
                l.description = description
            return l.model_dump()

        if first_name is not None:
            l.first_name = first_name
        if last_name is not None:
            l.last_name = last_name
        if company is not None:
            l.company = company
        if status is not None:
            if status not in LEAD_STATUSES:
                raise ValueError(f"Invalid lead status: {status}")
            l.status = status
        if email is not None:
            self._validate_email(email, 80)
            l.email = email
        if phone is not None:
            if len(phone) < 10 or len(phone) > 20:
                raise ValueError("phone must be 10-20 characters")
            l.phone = phone
        if title is not None:
            l.title = title
        if industry is not None:
            l.industry = industry
        if annual_revenue is not None:
            if annual_revenue < 0:
                raise ValueError("annual_revenue must be >= 0")
            l.annual_revenue = annual_revenue
        if lead_source is not None:
            if lead_source not in LEAD_SOURCES:
                raise ValueError(f"Invalid lead source: {lead_source}")
            l.lead_source = lead_source
        if rating is not None:
            if rating not in ("Hot", "Warm", "Cold"):
                raise ValueError(f"Invalid rating: {rating}")
            l.rating = rating
        if owner_id is not None:
            self._get_user(owner_id)
            l.owner_id = owner_id
        if description is not None:
            if len(description) > 32000:
                raise ValueError("description exceeds 32,000 characters")
            l.description = description
        return l.model_dump()

    @tool
    def delete_lead(self, lead_id: str) -> dict:
        """Deletes a lead. Fails if lead is converted (is_converted=true).

        Args:
            lead_id: The Lead ID to delete.

        Returns:
            Confirmation message.
        """
        l = self._get_lead(lead_id)
        if l.is_converted:
            raise ValueError("Cannot delete a converted lead")
        del self.config.leads[lead_id]
        return {"message": f"Lead {lead_id} deleted", "lead_id": lead_id}

    @tool
    def list_leads(self, page: int = 1, per_page: int = 200, status: Optional[str] = None,
                   lead_source: Optional[str] = None, owner_id: Optional[str] = None,
                   is_converted: Optional[bool] = None) -> dict:
        """Returns paginated list of Leads.

        Args:
            page: Page number.
            per_page: Items per page.
            status: Filter by status.
            lead_source: Filter by lead source.
            owner_id: Filter by owner.
            is_converted: Filter by conversion status.

        Returns:
            Paginated result.
        """
        items = list(self.config.leads.values())
        if status:
            items = [l for l in items if l.status == status]
        if lead_source:
            items = [l for l in items if l.lead_source == lead_source]
        if owner_id:
            items = [l for l in items if l.owner_id == owner_id]
        if is_converted is not None:
            items = [l for l in items if l.is_converted == is_converted]
        items.sort(key=lambda l: l.created_at, reverse=True)
        return self._paginate([l.model_dump() for l in items], page, per_page)

    @tool
    def convert_lead(self, lead_id: str, converted_status: str,
                     account_id: Optional[str] = None, contact_id: Optional[str] = None,
                     create_opportunity: bool = True, opportunity_name: Optional[str] = None,
                     opportunity_stage: Optional[str] = None,
                     opportunity_close_date: Optional[str] = None) -> dict:
        """Atomic lead conversion. Creates or reuses Account and Contact, optionally creates Opportunity. Migrates CampaignMembers. All-or-nothing transaction.

        Args:
            lead_id: The Lead to convert.
            converted_status: Must be 'Closed-Converted'.
            account_id: Optional existing Account to reuse.
            contact_id: Optional existing Contact to reuse.
            create_opportunity: Whether to create an Opportunity.
            opportunity_name: Name for new Opportunity.
            opportunity_stage: Stage for new Opportunity.
            opportunity_close_date: Close date for new Opportunity.

        Returns:
            Dictionary with converted lead, account, contact, and optionally opportunity.
        """
        lead = self._get_lead(lead_id)
        if lead.is_converted:
            raise ValueError("LeadAlreadyConverted: Lead is already converted")

        if converted_status != "Closed-Converted":
            raise ValueError("converted_status must be 'Closed-Converted'")

        # ── Validate all inputs before mutating state ──
        # Validate existing account if provided
        existing_account = None
        if account_id is not None:
            existing_account = self._get_account(account_id)
            if not existing_account.is_active:
                raise ValueError(f"Account {account_id} is not active")

        # Validate existing contact if provided
        existing_contact = None
        if contact_id is not None:
            existing_contact = self._get_contact(contact_id)

        # Validate opportunity parameters up front
        if create_opportunity:
            opp_stage = opportunity_stage or "Prospecting"
            if opp_stage not in STAGE_MAP:
                raise ValueError(f"Invalid opportunity stage: {opp_stage}")
        else:
            opp_stage = None

        # Check that company name does not conflict if we need to create a new account
        if account_id is None:
            self._check_account_name_unique(lead.company)

        # ── Save snapshots of records we may modify, for rollback ──
        # Capture original lead fields
        lead_snapshot = lead.model_dump()
        # Capture original campaign member states (those linked to this lead)
        campaign_member_snapshots = {}
        affected_cm_ids = []
        contact_member_snapshots = {}  # snapshots of contact members that may be updated
        for cm_id, cm in self.config.campaign_members.items():
            if cm.lead_id == lead_id:
                campaign_member_snapshots[cm_id] = cm.model_dump()
                affected_cm_ids.append(cm_id)

        # ── Build all new records in memory first (no mutations yet) ──
        new_account = existing_account
        newly_created_account_id = None
        if account_id is None:
            new_aid = self._generate_id("acc")
            newly_created_account_id = new_aid
            new_account = Account(
                account_id=new_aid,
                name=lead.company,
                type="Prospect",
                industry=lead.industry,
                annual_revenue=lead.annual_revenue,
                owner_id=lead.owner_id,
                description=f"Converted from lead {lead_id}",
                is_active=True,
                created_at=self._now(),
            )

        new_contact = existing_contact
        newly_created_contact_id = None
        if contact_id is None:
            new_cid = self._generate_id("con")
            newly_created_contact_id = new_cid
            new_contact = Contact(
                contact_id=new_cid,
                account_id=new_account.account_id,
                first_name=lead.first_name or lead.last_name,
                last_name=lead.last_name,
                email=lead.email,
                phone=lead.phone,
                title=lead.title,
                lead_source=lead.lead_source,
                owner_id=lead.owner_id,
                description=f"Converted from lead {lead_id}",
                is_active=True,
                created_at=self._now(),
            )

        new_opp = None
        newly_created_opp_id = None
        if create_opportunity:
            opp_name = opportunity_name or f"Opportunity from {lead.company}"
            opp_close = opportunity_close_date or self._now()[:10]

            new_oid = self._generate_id("opp")
            newly_created_opp_id = new_oid
            new_opp = Opportunity(
                opportunity_id=new_oid,
                name=opp_name,
                account_id=new_account.account_id,
                stage_name=opp_stage,
                close_date=opp_close,
                owner_id=lead.owner_id,
                description=f"Converted from lead {lead_id}",
                created_at=self._now(),
            )
            self._apply_stage(new_opp, opp_stage,
                              override_probability=STAGE_MAP[opp_stage]["probability"],
                              is_probability_from_creation=True)

        # ── Detect potential duplicate campaign members before mutating ──
        # Snapshot contact members that may be updated during migration
        if newly_created_contact_id is not None or contact_id is not None:
            target_contact_id = newly_created_contact_id if contact_id is None else contact_id
            for cm_id, cm in self.config.campaign_members.items():
                if cm.contact_id == target_contact_id:
                    contact_member_snapshots[cm_id] = cm.model_dump()

        # ── Now atomically persist all records ──
        try:
            if newly_created_account_id is not None:
                self.config.accounts[newly_created_account_id] = new_account
            if newly_created_contact_id is not None:
                self.config.contacts[newly_created_contact_id] = new_contact
            if newly_created_opp_id is not None:
                self.config.opportunities[newly_created_opp_id] = new_opp

            # Migrate CampaignMembers - merge lead status into existing contact member or migrate
            migrated_members = []
            for cm_id in list(affected_cm_ids):
                cm = self.config.campaign_members[cm_id]
                target_contact_id = newly_created_contact_id if contact_id is None else contact_id
                # Check if the contact already has a member in this campaign
                existing_contact_member = None
                for other_id, other_cm in self.config.campaign_members.items():
                    if other_id != cm_id and other_cm.campaign_id == cm.campaign_id and other_cm.contact_id == target_contact_id:
                        existing_contact_member = other_cm
                        break
                if existing_contact_member is not None:
                    # Merge: update the existing contact member with the lead member's status
                    existing_contact_member.status = cm.status
                    existing_contact_member.has_responded = cm.has_responded
                    if cm.has_responded and cm.response_date:
                        existing_contact_member.response_date = cm.response_date
                    # Delete the lead member
                    del self.config.campaign_members[cm_id]
                    migrated_members.append(existing_contact_member.model_dump())
                else:
                    # Normal migration
                    cm.lead_id = None
                    cm.contact_id = new_contact.contact_id
                    migrated_members.append(cm.model_dump())

            # Mark lead as converted
            lead.is_converted = True
            lead.converted_account_id = new_account.account_id
            lead.converted_contact_id = new_contact.contact_id
            if new_opp is not None:
                lead.converted_opportunity_id = new_opp.opportunity_id
            lead.converted_date = self._now()[:10]
            lead.status = "Closed-Converted"

        except Exception:
            # Rollback: restore all snapshots
            # Remove newly created records
            if newly_created_account_id is not None:
                self.config.accounts.pop(newly_created_account_id, None)
            if newly_created_contact_id is not None:
                self.config.contacts.pop(newly_created_contact_id, None)
            if newly_created_opp_id is not None:
                self.config.opportunities.pop(newly_created_opp_id, None)
            # Restore campaign members to their original state (lead members)
            for cm_id, snapshot in campaign_member_snapshots.items():
                self.config.campaign_members[cm_id] = CampaignMember(**snapshot)
            # Restore contact members that were modified
            for cm_id, snapshot in contact_member_snapshots.items():
                self.config.campaign_members[cm_id] = CampaignMember(**snapshot)
            # Restore lead fields from snapshot (revert all mutations)
            for key, value in lead_snapshot.items():
                setattr(lead, key, value)
            raise

        result = {
            "lead": lead.model_dump(),
            "account": new_account.model_dump(),
            "contact": new_contact.model_dump(),
            "migrated_campaign_members": migrated_members,
        }
        if new_opp is not None:
            result["opportunity"] = new_opp.model_dump()
        return result

    # ── Opportunity tools ──────────────────────────────────

    @tool
    def create_opportunity(self, name: str, close_date: str, stage_name: str = "Prospecting",
                           account_id: Optional[str] = None, amount: Optional[float] = None,
                           lead_source: Optional[str] = None, type: str = "New Business",
                           next_step: Optional[str] = None, owner_id: Optional[str] = None,
                           pricebook2_id: Optional[str] = None, description: str = "") -> dict:
        """Creates an Opportunity with initial stage, probability, and forecast category computed from stage.

        Args:
            name: 1-255 chars, required.
            close_date: ISO 8601 date, required.
            stage_name: Picklist from sales process.
            account_id: FK to Account, nullable.
            amount: >=0, nullable.
            lead_source: Picklist, nullable.
            type: New Business/Existing Business/Upgrade.
            next_step: Max 255 chars, nullable.
            owner_id: FK to User.
            pricebook2_id: FK to Pricebook2, nullable.
            description: Max 32K.

        Returns:
            The created Opportunity object.
        """
        oid = self._generate_id("opp")
        if stage_name not in STAGE_MAP:
            raise ValueError(f"Invalid stage name: {stage_name}")
        if type not in OPPORTUNITY_TYPES:
            raise ValueError(f"Invalid opportunity type: {type}")
        if owner_id is None:
            owner_id = self.config.current_user_id
        self._get_user(owner_id)
        if account_id is not None:
            self._get_account(account_id)
        if pricebook2_id is not None:
            self._get_pricebook(pricebook2_id)

        opp = Opportunity(
            opportunity_id=oid,
            name=name,
            account_id=account_id,
            stage_name=stage_name,
            close_date=close_date,
            amount=amount,
            owner_id=owner_id,
            lead_source=lead_source,
            type=type,
            next_step=next_step,
            pricebook2_id=pricebook2_id,
            description=description,
            created_at=self._now(),
        )
        # For creation, explicitly set probability to stage default (create=true)
        self._apply_stage(opp, stage_name,
                          override_probability=STAGE_MAP[stage_name]["probability"],
                          is_probability_from_creation=True)
        self.config.opportunities[oid] = opp
        return opp.model_dump()

    @tool
    def get_opportunity(self, opportunity_id: str) -> dict:
        """Retrieves full Opportunity with computed fields.

        Args:
            opportunity_id: The Opportunity ID.

        Returns:
            The Opportunity object.
        """
        o = self._get_opportunity(opportunity_id)
        return o.model_dump()

    @tool
    def update_opportunity(self, opportunity_id: str, name: Optional[str] = None,
                           account_id: Optional[str] = None, stage_name: Optional[str] = None,
                           close_date: Optional[str] = None, amount: Optional[float] = None,
                           probability: Optional[float] = None, lead_source: Optional[str] = None,
                           type: Optional[str] = None, next_step: Optional[str] = None,
                           owner_id: Optional[str] = None, pricebook2_id: Optional[str] = None,
                           description: Optional[str] = None) -> dict:
        """Updates mutable fields. Stage change recomputes probability/forecast. Fails if record is locked under approval.

        Args:
            opportunity_id: Opportunity ID.
            name: New name.
            account_id: New account.
            stage_name: New stage.
            close_date: New close date.
            amount: New amount.
            probability: Manual probability override (0-100).
            lead_source: New lead source.
            type: New type.
            next_step: New next step.
            owner_id: New owner.
            pricebook2_id: New pricebook.
            description: New description.

        Returns:
            The updated Opportunity object.
        """
        o = self._get_opportunity(opportunity_id)
        if self._is_locked(opportunity_id):
            raise ValueError(f"RecordLocked: Opportunity {opportunity_id} is locked under approval")

        if stage_name is not None and o.is_closed:
            if o.is_won or o.stage_name == "Closed Lost":
                raise ValueError(f"Cannot change stage from terminal state '{o.stage_name}'")

        if name is not None:
            o.name = name
        if account_id is not None:
            self._get_account(account_id)
            o.account_id = account_id
        if stage_name is not None:
            if stage_name not in STAGE_MAP:
                raise ValueError(f"Invalid stage name: {stage_name}")
            # Pass override_probability for stage change
            self._apply_stage(o, stage_name, override_probability=probability)
        if close_date is not None:
            if o.is_won:
                raise ValueError("Cannot change close_date after opportunity is Closed Won")
            o.close_date = close_date
        if amount is not None:
            if amount < 0:
                raise ValueError("amount must be >= 0")
            o.amount = amount
        if probability is not None:
            if probability < 0 or probability > 100:
                raise ValueError("probability must be between 0 and 100")
            o.probability = probability
            o.is_probability_manual = True
        if lead_source is not None:
            o.lead_source = lead_source
        if type is not None:
            if type not in OPPORTUNITY_TYPES:
                raise ValueError(f"Invalid opportunity type: {type}")
            o.type = type
        if next_step is not None:
            o.next_step = next_step
        if owner_id is not None:
            self._get_user(owner_id)
            o.owner_id = owner_id
        if pricebook2_id is not None:
            self._get_pricebook(pricebook2_id)
            o.pricebook2_id = pricebook2_id
        if description is not None:
            if len(description) > 32000:
                raise ValueError("description exceeds 32,000 characters")
            o.description = description

        amt = o.amount or 0
        o.expected_revenue = amt * o.probability / 100.0
        return o.model_dump()

    @tool
    def delete_opportunity(self, opportunity_id: str) -> dict:
        """Deletes an opportunity. Fails if it has Quotes/Orders or is under active approval.

        Args:
            opportunity_id: The Opportunity ID to delete.

        Returns:
            Confirmation message.
        """
        o = self._get_opportunity(opportunity_id)
        if self._is_locked(opportunity_id):
            raise ValueError(f"Cannot delete opportunity {opportunity_id}: it is locked under approval")
        for q in self.config.quotes.values():
            if q.opportunity_id == opportunity_id:
                raise ValueError(f"Cannot delete opportunity {opportunity_id}: it has associated Quotes")
        for ord_obj in self.config.orders.values():
            if ord_obj.opportunity_id == opportunity_id:
                raise ValueError(f"Cannot delete opportunity {opportunity_id}: it has associated Orders")
        oli_to_remove = [oli_id for oli_id, oli in self.config.opportunity_line_items.items()
                         if oli.opportunity_id == opportunity_id]
        for oli_id in oli_to_remove:
            del self.config.opportunity_line_items[oli_id]
        del self.config.opportunities[opportunity_id]
        return {"message": f"Opportunity {opportunity_id} deleted", "opportunity_id": opportunity_id}

    @tool
    def list_opportunities(self, page: int = 1, per_page: int = 200,
                           account_id: Optional[str] = None, stage_name: Optional[str] = None,
                           owner_id: Optional[str] = None, is_closed: Optional[bool] = None,
                           close_date_from: Optional[str] = None,
                           close_date_to: Optional[str] = None) -> dict:
        """Paginated list of Opportunities with optional filters.

        Args:
            page: Page number.
            per_page: Items per page.
            account_id: Filter by account.
            stage_name: Filter by stage.
            owner_id: Filter by owner.
            is_closed: Filter by closed status.
            close_date_from: Filter close_date >= this date.
            close_date_to: Filter close_date <= this date.

        Returns:
            Paginated result.
        """
        items = list(self.config.opportunities.values())
        if account_id:
            items = [o for o in items if o.account_id == account_id]
        if stage_name:
            items = [o for o in items if o.stage_name == stage_name]
        if owner_id:
            items = [o for o in items if o.owner_id == owner_id]
        if is_closed is not None:
            items = [o for o in items if o.is_closed == is_closed]
        if close_date_from:
            items = [o for o in items if o.close_date >= close_date_from]
        if close_date_to:
            items = [o for o in items if o.close_date <= close_date_to]
        items.sort(key=lambda o: o.created_at, reverse=True)
        return self._paginate([o.model_dump() for o in items], page, per_page)

    @tool
    def add_product_to_opportunity(self, opportunity_id: str, pricebook_entry_id: str,
                                    quantity: float = 1, unit_price: Optional[float] = None,
                                    discount_percent: float = 0, description: str = "") -> dict:
        """Adds a product line item to an opportunity. Requires opportunity to have a pricebook. Validates pricebook_entry belongs to that pricebook. Fails if opportunity is locked under approval.

        Args:
            opportunity_id: Opportunity ID.
            pricebook_entry_id: PricebookEntry ID.
            quantity: >0, default 1.
            unit_price: Override price, >=0. If None, uses entry unit_price.
            discount_percent: 0-100, default 0.
            description: Max 255 chars.

        Returns:
            The created OpportunityLineItem.
        """
        opp = self._get_opportunity(opportunity_id)
        # Lock check: cannot add products while opportunity is under approval
        if self._is_locked(opportunity_id):
            raise ValueError(f"RecordLocked: Opportunity {opportunity_id} is locked under approval")

        if opp.pricebook2_id is None:
            raise ValueError(f"Opportunity {opportunity_id} has no pricebook set")

        pbe = self._get_pricebook_entry(pricebook_entry_id)
        if pbe.pricebook2_id != opp.pricebook2_id:
            raise ValueError(
                f"PricebookEntry {pricebook_entry_id} belongs to pricebook {pbe.pricebook2_id}, "
                f"not opportunity's pricebook {opp.pricebook2_id}"
            )

        self._validate_discount(discount_percent, opportunity_id)

        prod = self._get_product2(pbe.product2_id)
        actual_price = unit_price if unit_price is not None else pbe.unit_price
        if actual_price < 0:
            raise ValueError("unit_price must be >= 0")

        oli_id = self._generate_id("oli")
        total_before_discount = quantity * actual_price
        total_price = total_before_discount * (1 - discount_percent / 100.0)

        oli = OpportunityLineItem(
            opportunity_line_item_id=oli_id,
            opportunity_id=opportunity_id,
            pricebook_entry_id=pricebook_entry_id,
            product2_id=pbe.product2_id,
            quantity=quantity,
            unit_price=actual_price,
            total_price=total_price,
            discount_percent=discount_percent,
            description=description,
        )
        self.config.opportunity_line_items[oli_id] = oli
        return oli.model_dump()

    @tool
    def get_opportunity_products(self, opportunity_id: str) -> dict:
        """Returns list of OpportunityLineItems for an opportunity.

        Args:
            opportunity_id: The Opportunity ID.

        Returns:
            List of line items.
        """
        self._get_opportunity(opportunity_id)
        items = [oli.model_dump() for oli in self.config.opportunity_line_items.values()
                 if oli.opportunity_id == opportunity_id]
        return {"opportunity_id": opportunity_id, "line_items": items}

    @tool
    def update_opportunity_product(self, opportunity_line_item_id: str,
                                    quantity: Optional[float] = None,
                                    unit_price: Optional[float] = None,
                                    discount_percent: Optional[float] = None,
                                    description: Optional[str] = None) -> dict:
        """Updates a line item's quantity, unit_price, discount_percent, or description.

        Args:
            opportunity_line_item_id: Line item ID.
            quantity: >0.
            unit_price: >=0.
            discount_percent: 0-100.
            description: Max 255 chars.

        Returns:
            The updated OpportunityLineItem.
        """
        oli = self.config.opportunity_line_items.get(opportunity_line_item_id)
        if oli is None:
            raise ValueError(f"OpportunityLineItem not found: {opportunity_line_item_id}")

        if self._is_locked(oli.opportunity_id):
            raise ValueError(f"RecordLocked: Opportunity {oli.opportunity_id} is locked under approval")

        if quantity is not None:
            if quantity <= 0:
                raise ValueError("quantity must be > 0")
            oli.quantity = quantity
        if unit_price is not None:
            if unit_price < 0:
                raise ValueError("unit_price must be >= 0")
            oli.unit_price = unit_price
        if discount_percent is not None:
            self._validate_discount(discount_percent, oli.opportunity_id)
            oli.discount_percent = discount_percent
        if description is not None:
            if len(description) > 255:
                raise ValueError("description exceeds 255 characters")
            oli.description = description

        total_before = oli.quantity * oli.unit_price
        oli.total_price = total_before * (1 - oli.discount_percent / 100.0)
        return oli.model_dump()

    @tool
    def remove_opportunity_product(self, opportunity_line_item_id: str) -> dict:
        """Removes a line item from an opportunity.

        Args:
            opportunity_line_item_id: Line item ID to remove.

        Returns:
            Confirmation message.
        """
        oli = self.config.opportunity_line_items.get(opportunity_line_item_id)
        if oli is None:
            raise ValueError(f"OpportunityLineItem not found: {opportunity_line_item_id}")
        if self._is_locked(oli.opportunity_id):
            raise ValueError(f"RecordLocked: Opportunity {oli.opportunity_id} is locked under approval")
        del self.config.opportunity_line_items[opportunity_line_item_id]
        return {"message": f"OpportunityLineItem {opportunity_line_item_id} removed",
                "opportunity_line_item_id": opportunity_line_item_id}

    @tool
    def compute_forecast(self, owner_id: str, period: Optional[str] = None,
                         stage_filter: Optional[str] = None) -> dict:
        """Computes forecast summary for a user/territory for a given period.

        Args:
            owner_id: User to compute forecast for.
            period: YYYY-MM format to filter by close_date.
            stage_filter: Optional stage to filter by.

        Returns:
            Forecast summary with amounts and counts.
        """
        self._get_user(owner_id)
        opps = [o for o in self.config.opportunities.values() if o.owner_id == owner_id]

        if period:
            opps = [o for o in opps if o.close_date.startswith(period)]
        if stage_filter:
            opps = [o for o in opps if o.stage_name == stage_filter]

        total_amount = sum(o.amount or 0 for o in opps)
        total_expected = sum(o.expected_revenue for o in opps)
        weighted_amount = sum((o.amount or 0) * o.probability / 100.0 for o in opps)

        return {
            "owner_id": owner_id,
            "period": period,
            "stage_filter": stage_filter,
            "total_opportunities": len(opps),
            "total_amount": total_amount,
            "total_expected_revenue": total_expected,
            "weighted_amount": weighted_amount,
            "opportunities": [{"opportunity_id": o.opportunity_id, "name": o.name,
                               "stage": o.stage_name, "amount": o.amount,
                               "probability": o.probability, "expected_revenue": o.expected_revenue}
                              for o in opps],
        }

    # ── Product tools ──────────────────────────────────────

    @tool
    def create_product(self, name: str, product_code: str, standard_price: float,
                       description: str = "", is_active: bool = True,
                       family: Optional[str] = None) -> dict:
        """Creates a Product2. Automatically creates a PricebookEntry in the Standard Pricebook with the provided standard_price.

        Args:
            name: Product name, 1-255 chars.
            product_code: Unique product code, 1-100 chars.
            standard_price: Price for the Standard Pricebook entry (>0).
            description: Max 32K.
            is_active: Whether product is sellable, default True.
            family: Picklist, nullable.

        Returns:
            Dictionary with created Product2 and its standard PricebookEntry.
        """
        pid = self._generate_id("prd")
        for p in self.config.products.values():
            if p.product_code == product_code:
                raise ValueError(f"Product code already exists: {product_code}")

        if standard_price <= 0:
            raise ValueError("standard_price must be > 0")

        prod = Product2(
            product2_id=pid,
            name=name,
            product_code=product_code,
            description=description,
            is_active=is_active,
            family=family,
        )
        self.config.products[pid] = prod

        pbe_id = self._generate_id("pbe")
        pbe = PricebookEntry(
            pricebook_entry_id=pbe_id,
            pricebook2_id="pb_standard",
            product2_id=pid,
            unit_price=standard_price,
            is_active=True,
            use_standard_price=False,
        )
        self.config.pricebook_entries[pbe_id] = pbe

        return {
            "product": prod.model_dump(),
            "standard_pricebook_entry": pbe.model_dump(),
        }

    @tool
    def get_product(self, product2_id: str) -> dict:
        """Retrieves a Product2 by ID.

        Args:
            product2_id: The Product2 ID.

        Returns:
            The Product2 object.
        """
        p = self._get_product2(product2_id)
        return p.model_dump()

    @tool
    def update_product(self, product2_id: str, name: Optional[str] = None,
                       product_code: Optional[str] = None, description: Optional[str] = None,
                       is_active: Optional[bool] = None, family: Optional[str] = None) -> dict:
        """Updates mutable fields of a Product2.

        Args:
            product2_id: Product ID.
            name: New name.
            product_code: New code (unique).
            description: New description.
            is_active: New active status.
            family: New family.

        Returns:
            The updated Product2.
        """
        p = self._get_product2(product2_id)
        if name is not None:
            p.name = name
        if product_code is not None:
            for other in self.config.products.values():
                if other.product2_id != product2_id and other.product_code == product_code:
                    raise ValueError(f"Product code already exists: {product_code}")
            p.product_code = product_code
        if description is not None:
            if len(description) > 32000:
                raise ValueError("description exceeds 32,000 characters")
            p.description = description
        if is_active is not None:
            p.is_active = is_active
        if family is not None:
            p.family = family
        return p.model_dump()

    @tool
    def list_products(self, page: int = 1, per_page: int = 200,
                      family: Optional[str] = None, is_active: Optional[bool] = None) -> dict:
        """Paginated list of Products.

        Args:
            page: Page number.
            per_page: Items per page.
            family: Filter by family.
            is_active: Filter by active status.

        Returns:
            Paginated result.
        """
        items = list(self.config.products.values())
        if family:
            items = [p for p in items if p.family == family]
        if is_active is not None:
            items = [p for p in items if p.is_active == is_active]
        items.sort(key=lambda p: p.name)
        return self._paginate([p.model_dump() for p in items], page, per_page)

    # ── Pricebook tools ────────────────────────────────────

    @tool
    def create_pricebook(self, name: str, description: str = "", is_active: bool = True) -> dict:
        """Creates a custom Pricebook2. The 'Standard Price Book' is system-managed.

        Args:
            name: Unique name, 1-255 chars.
            description: Max 32K.
            is_active: Default True.

        Returns:
            The created Pricebook2.
        """
        pb_id = self._generate_id("pb")
        for pb in self.config.pricebooks.values():
            if pb.name.lower() == name.lower():
                raise ValueError(f"Pricebook name already exists: {name}")

        pb = Pricebook2(
            pricebook2_id=pb_id,
            name=name,
            description=description,
            is_active=is_active,
            is_standard=False,
        )
        self.config.pricebooks[pb_id] = pb
        return pb.model_dump()

    @tool
    def get_pricebook(self, pricebook2_id: str) -> dict:
        """Retrieves a Pricebook2 with entry count.

        Args:
            pricebook2_id: The Pricebook2 ID.

        Returns:
            Pricebook2 with entry_count.
        """
        pb = self._get_pricebook(pricebook2_id)
        entry_count = sum(1 for pbe in self.config.pricebook_entries.values()
                          if pbe.pricebook2_id == pricebook2_id)
        result = pb.model_dump()
        result["entry_count"] = entry_count
        return result

    @tool
    def add_pricebook_entry(self, pricebook2_id: str, product2_id: str,
                             unit_price: Optional[float] = None,
                             is_active: bool = True,
                             use_standard_price: bool = False) -> dict:
        """Adds a product to a pricebook. For non-standard pricebooks, the product must have a standard pricebook entry. If use_standard_price is true, unit_price is ignored.

        Args:
            pricebook2_id: The Pricebook2 ID.
            product2_id: The Product2 ID.
            unit_price: >0, required unless use_standard_price.
            is_active: Default True.
            use_standard_price: If True, use standard pricebook's price.

        Returns:
            The created PricebookEntry.
        """
        pb = self._get_pricebook(pricebook2_id)
        prod = self._get_product2(product2_id)

        if pb.is_standard and use_standard_price:
            raise ValueError("Cannot use_standard_price on the standard pricebook itself")

        for pbe in self.config.pricebook_entries.values():
            if pbe.pricebook2_id == pricebook2_id and pbe.product2_id == product2_id:
                raise ValueError(f"Product {product2_id} already has an entry in pricebook {pricebook2_id}")

        if use_standard_price:
            std_pbe = None
            for pbe in self.config.pricebook_entries.values():
                if pbe.pricebook2_id == "pb_standard" and pbe.product2_id == product2_id and pbe.is_active:
                    std_pbe = pbe
                    break
            if std_pbe is None:
                raise ValueError("ProductNotInStandardPricebook: Product has no active standard pricebook entry")
            actual_price = std_pbe.unit_price
        else:
            if unit_price is None or unit_price <= 0:
                raise ValueError("unit_price must be > 0 when not using standard price")
            actual_price = unit_price

        if not pb.is_standard:
            has_std = any(
                pbe.pricebook2_id == "pb_standard" and pbe.product2_id == product2_id and pbe.is_active
                for pbe in self.config.pricebook_entries.values()
            )
            if not has_std:
                raise ValueError("ProductNotInStandardPricebook: Product has no active standard pricebook entry")

        pbe_id = self._generate_id("pbe")
        entry = PricebookEntry(
            pricebook_entry_id=pbe_id,
            pricebook2_id=pricebook2_id,
            product2_id=product2_id,
            unit_price=actual_price,
            is_active=is_active,
            use_standard_price=use_standard_price,
        )
        self.config.pricebook_entries[pbe_id] = entry
        return entry.model_dump()

    @tool
    def list_pricebook_entries(self, pricebook2_id: str, product2_id: Optional[str] = None,
                                is_active: Optional[bool] = None) -> dict:
        """Lists PricebookEntries for a given pricebook.

        Args:
            pricebook2_id: The Pricebook2 ID.
            product2_id: Filter by product.
            is_active: Filter by active status.

        Returns:
            List of PricebookEntries.
        """
        self._get_pricebook(pricebook2_id)
        items = [pbe for pbe in self.config.pricebook_entries.values()
                 if pbe.pricebook2_id == pricebook2_id]
        if product2_id:
            items = [pbe for pbe in items if pbe.product2_id == product2_id]
        if is_active is not None:
            items = [pbe for pbe in items if pbe.is_active == is_active]
        return {"pricebook2_id": pricebook2_id, "entries": [pbe.model_dump() for pbe in items]}

    # ── Quote tools ────────────────────────────────────────

    @tool
    def create_quote(self, opportunity_id: str, name: str, pricebook2_id: str,
                     status: str = "Draft", discount_percent: float = 0,
                     description: str = "") -> dict:
        """Creates a Quote linked to an Opportunity. Copies billing address from Account. Optionally sets synced_quote_id on opportunity. Validates quote-level discount_percent. Fails if opportunity is locked under approval.

        Args:
            opportunity_id: FK to Opportunity.
            name: Quote name, 1-255 chars.
            pricebook2_id: FK to Pricebook2.
            status: Picklist from quote statuses.
            discount_percent: Quote-level discount, 0-100, default 0.
            description: Max 32K.

        Returns:
            The created Quote object.
        """
        qid = self._generate_id("qte")
        opp = self._get_opportunity(opportunity_id)

        # Lock check: cannot create quote for an opportunity under approval
        if self._is_locked(opportunity_id):
            raise ValueError(f"RecordLocked: Opportunity {opportunity_id} is locked under approval")

        pb = self._get_pricebook(pricebook2_id)

        if status not in QUOTE_STATUSES:
            raise ValueError(f"Invalid quote status: {status}")

        # Validate discount at quote level; fall back to opportunity's discount approvals
        self._validate_discount(discount_percent, qid, fallback_record_id=opp.opportunity_id)

        billing_street = None
        billing_city = None
        billing_state = None
        billing_postal_code = None
        billing_country = None
        if opp.account_id:
            acc = self._get_account(opp.account_id)
            billing_street = acc.billing_street
            billing_city = acc.billing_city
            billing_state = acc.billing_state
            billing_postal_code = acc.billing_postal_code
            billing_country = acc.billing_country

        quote = Quote(
            quote_id=qid,
            name=name,
            opportunity_id=opportunity_id,
            pricebook2_id=pricebook2_id,
            status=status,
            grand_total=0,
            discount_percent=discount_percent,
            billing_street=billing_street,
            billing_city=billing_city,
            billing_state=billing_state,
            billing_postal_code=billing_postal_code,
            billing_country=billing_country,
            description=description,
            created_at=self._now(),
        )
        self.config.quotes[qid] = quote
        self._recompute_quote_grand_total(qid)

        opp.synced_quote_id = qid
        return quote.model_dump()

    @tool
    def get_quote(self, quote_id: str) -> dict:
        """Retrieves a Quote with grand_total computed.

        Args:
            quote_id: The Quote ID.

        Returns:
            The Quote object.
        """
        q = self._get_quote(quote_id)
        self._recompute_quote_grand_total(quote_id)
        return q.model_dump()

    @tool
    def update_quote(self, quote_id: str, name: Optional[str] = None,
                     discount_percent: Optional[float] = None,
                     billing_street: Optional[str] = None,
                     billing_city: Optional[str] = None,
                     billing_state: Optional[str] = None,
                     billing_postal_code: Optional[str] = None,
                     billing_country: Optional[str] = None,
                     description: Optional[str] = None) -> dict:
        """Updates mutable fields of a Quote. Fails if record is locked under approval or if quote is Ordered. Validates discount_percent.

        Args:
            quote_id: Quote ID to update.
            name: New quote name.
            discount_percent: New quote-level discount (0-100), validated against policy.
            billing_street: New billing street.
            billing_city: New billing city.
            billing_state: New billing state.
            billing_postal_code: New billing postal code.
            billing_country: New billing country.
            description: New description.

        Returns:
            The updated Quote object.
        """
        q = self._get_quote(quote_id)
        # Lock check: prevent edits while record is under approval
        if self._is_locked(quote_id):
            raise ValueError(f"RecordLocked: Quote {quote_id} is locked under approval")

        # Ordered quotes are terminal and cannot be modified
        if q.status == "Ordered":
            raise ValueError(f"Cannot modify quote {quote_id}: status is 'Ordered'")

        if name is not None:
            q.name = name
        if discount_percent is not None:
            opp = self._get_opportunity(q.opportunity_id)
            self._validate_discount(discount_percent, quote_id, fallback_record_id=opp.opportunity_id)
            q.discount_percent = discount_percent
            self._recompute_quote_grand_total(quote_id)
        if billing_street is not None:
            q.billing_street = billing_street
        if billing_city is not None:
            q.billing_city = billing_city
        if billing_state is not None:
            if not re.match(r'^[A-Z]{2}$', billing_state):
                raise ValueError("billing_state must be a 2-letter uppercase code")
            q.billing_state = billing_state
        if billing_postal_code is not None:
            q.billing_postal_code = billing_postal_code
        if billing_country is not None:
            if not re.match(r'^[A-Z]{2}$', billing_country):
                raise ValueError("billing_country must be an ISO alpha-2 code")
            q.billing_country = billing_country
        if description is not None:
            if len(description) > 32000:
                raise ValueError("description exceeds 32,000 characters")
            q.description = description
        return q.model_dump()

    @tool
    def update_quote_status(self, quote_id: str, status: str) -> dict:
        """Updates quote status with transition validation. Ordered requires opportunity Closed Won. Fails if locked under approval.

        Args:
            quote_id: Quote ID.
            status: New status.

        Returns:
            The updated Quote object.
        """
        q = self._get_quote(quote_id)
        if self._is_locked(quote_id):
            raise ValueError(f"RecordLocked: Quote {quote_id} is locked under approval")

        self._validate_quote_status_transition(q.status, status)

        if status == "Ordered":
            opp = self._get_opportunity(q.opportunity_id)
            if not opp.is_won:
                raise ValueError("Cannot set quote to Ordered: opportunity is not Closed Won")

        # Validate quote-level discount if it exceeds threshold
        if q.discount_percent > DISCOUNT_MAX_NO_APPROVAL:
            opp = self._get_opportunity(q.opportunity_id)
            self._validate_discount(q.discount_percent, quote_id, fallback_record_id=opp.opportunity_id)

        q.status = status
        if status == "Ordered":
            self._recompute_quote_grand_total(quote_id)
        return q.model_dump()

    @tool
    def add_quote_line_item(self, quote_id: str, pricebook_entry_id: str,
                             quantity: float = 1, unit_price: Optional[float] = None,
                             discount_percent: float = 0) -> dict:
        """Adds a line item to a quote. Price must come from quote's pricebook. Fails if quote is Ordered.

        Args:
            quote_id: Quote ID.
            pricebook_entry_id: PricebookEntry ID.
            quantity: >0, default 1.
            unit_price: >=0, required.
            discount_percent: 0-100, default 0.

        Returns:
            The created QuoteLineItem.
        """
        q = self._get_quote(quote_id)
        # Lock check: prevent adding line items while quote is under approval
        if self._is_locked(quote_id):
            raise ValueError(f"RecordLocked: Quote {quote_id} is locked under approval")

        # Ordered quotes are terminal and cannot be modified
        if q.status == "Ordered":
            raise ValueError(f"Cannot add line items to quote {quote_id}: status is 'Ordered'")

        pbe = self._get_pricebook_entry(pricebook_entry_id)

        if pbe.pricebook2_id != q.pricebook2_id:
            raise ValueError(
                f"PricebookEntry {pricebook_entry_id} belongs to pricebook {pbe.pricebook2_id}, "
                f"not quote's pricebook {q.pricebook2_id}"
            )

        opp = self._get_opportunity(q.opportunity_id)
        self._validate_discount(discount_percent, quote_id, fallback_record_id=opp.opportunity_id)

        actual_price = unit_price if unit_price is not None else pbe.unit_price
        if actual_price < 0:
            raise ValueError("unit_price must be >= 0")

        qli_id = self._generate_id("qli")
        total_before = quantity * actual_price
        total_price = total_before * (1 - discount_percent / 100.0)

        qli = QuoteLineItem(
            quote_line_item_id=qli_id,
            quote_id=quote_id,
            pricebook_entry_id=pricebook_entry_id,
            product2_id=pbe.product2_id,
            quantity=quantity,
            unit_price=actual_price,
            total_price=total_price,
            discount_percent=discount_percent,
        )
        self.config.quote_line_items[qli_id] = qli
        self._recompute_quote_grand_total(quote_id)
        return qli.model_dump()

    @tool
    def list_quote_line_items(self, quote_id: str) -> dict:
        """Lists all line items for a quote.

        Args:
            quote_id: The Quote ID.

        Returns:
            List of QuoteLineItems.
        """
        self._get_quote(quote_id)
        items = [qli.model_dump() for qli in self.config.quote_line_items.values()
                 if qli.quote_id == quote_id]
        return {"quote_id": quote_id, "line_items": items}

    # ── Order tools ────────────────────────────────────────

    @tool
    def create_order_from_quote(self, quote_id: str) -> dict:
        """Creates an Order from a Presented or Ordered quote. Sets quote status to Ordered. Requires opportunity Closed Won. Copies quote line items to order items. Fails if quote is locked under approval.

        Args:
            quote_id: The Quote ID.

        Returns:
            The created Order object with its OrderItems.
        """
        q = self._get_quote(quote_id)
        # Lock check: cannot create order from quote under approval
        if self._is_locked(quote_id):
            raise ValueError(f"RecordLocked: Quote {quote_id} is locked under approval")

        if q.status not in ("Presented", "Ordered"):
            raise ValueError(f"Quote status must be 'Presented' or 'Ordered', got '{q.status}'")

        # Prevent duplicate order creation from the same quote
        for existing_order in self.config.orders.values():
            if existing_order.quote_id == quote_id:
                raise ValueError(f"An order already exists for quote {quote_id}")

        opp = self._get_opportunity(q.opportunity_id)
        if not opp.is_won:
            raise ValueError("Opportunity must be Closed Won to create an order from a quote")

        q.status = "Ordered"
        self._recompute_quote_grand_total(quote_id)

        oid = self._generate_id("ord")
        order = Order(
            order_id=oid,
            account_id=opp.account_id or "",
            opportunity_id=opp.opportunity_id,
            quote_id=quote_id,
            status="Draft",
            effective_date=self._now()[:10],
            total_amount=q.grand_total,
            description=f"Order from quote {quote_id}",
            created_at=self._now(),
        )
        self.config.orders[oid] = order

        # Create OrderItems from QuoteLineItems
        order_items_created = []
        for qli in self.config.quote_line_items.values():
            if qli.quote_id == quote_id:
                oit_id = self._generate_id("oit")
                oi = OrderItem(
                    order_item_id=oit_id,
                    order_id=oid,
                    pricebook_entry_id=qli.pricebook_entry_id,
                    product2_id=qli.product2_id,
                    quantity=qli.quantity,
                    unit_price=qli.unit_price,
                    total_price=qli.total_price,
                    discount_percent=qli.discount_percent,
                )
                self.config.order_items[oit_id] = oi
                order_items_created.append(oi.model_dump())

        result = order.model_dump()
        result["order_items"] = order_items_created
        return result

    @tool
    def update_order_status(self, order_id: str, status: str) -> dict:
        """Updates order status with transition validation. Sets activated_at when moving to Activated.

        Args:
            order_id: Order ID.
            status: New status (Draft, Activated, Completed, Canceled).

        Returns:
            The updated Order object.
        """
        order = self.config.orders.get(order_id)
        if order is None:
            raise ValueError(f"Order not found: {order_id}")
        self._validate_order_status_transition(order.status, status)
        order.status = status
        if status == "Activated":
            order.activated_at = self._now()
        return order.model_dump()

    # ── Campaign tools ─────────────────────────────────────

    @tool
    def create_campaign(self, name: str, type: str = "Other", status: str = "Planned",
                        start_date: Optional[str] = None, end_date: Optional[str] = None,
                        budgeted_cost: Optional[float] = None, actual_cost: Optional[float] = None,
                        expected_revenue: Optional[float] = None, expected_response: Optional[float] = None,
                        owner_id: Optional[str] = None, description: str = "") -> dict:
        """Creates a new Campaign.

        Args:
            name: Campaign name, 1-255 chars.
            type: Picklist: Email, Webinar, Trade Show, etc.
            status: Picklist: Planned, In Progress, Completed, Aborted.
            start_date: ISO date, nullable.
            end_date: ISO date, after start, nullable.
            budgeted_cost: >=0, nullable.
            actual_cost: >=0, nullable.
            expected_revenue: >=0, nullable.
            expected_response: 0-100, nullable.
            owner_id: FK to User.
            description: Max 32K.

        Returns:
            The created Campaign.
        """
        cid = self._generate_id("cmp")
        if type not in CAMPAIGN_TYPES:
            raise ValueError(f"Invalid campaign type: {type}")
        if status not in CAMPAIGN_STATUSES:
            raise ValueError(f"Invalid campaign status: {status}")
        if owner_id is None:
            owner_id = self.config.current_user_id
        self._get_user(owner_id)

        camp = Campaign(
            campaign_id=cid,
            name=name,
            type=type,
            status=status,
            start_date=start_date,
            end_date=end_date,
            budgeted_cost=budgeted_cost,
            actual_cost=actual_cost,
            expected_revenue=expected_revenue,
            expected_response=expected_response,
            owner_id=owner_id,
            description=description,
            created_at=self._now(),
        )
        self.config.campaigns[cid] = camp
        return camp.model_dump()

    @tool
    def get_campaign(self, campaign_id: str) -> dict:
        """Retrieves a Campaign with computed rollups (members, responses).

        Args:
            campaign_id: The Campaign ID.

        Returns:
            Campaign with rollup data.
        """
        camp = self._get_campaign(campaign_id)
        members = [cm for cm in self.config.campaign_members.values() if cm.campaign_id == campaign_id]
        result = camp.model_dump()
        result["total_members"] = len(members)
        result["total_responded"] = sum(1 for cm in members if cm.has_responded)
        return result

    @tool
    def update_campaign(self, campaign_id: str, name: Optional[str] = None,
                        type: Optional[str] = None, status: Optional[str] = None,
                        start_date: Optional[str] = None, end_date: Optional[str] = None,
                        budgeted_cost: Optional[float] = None, actual_cost: Optional[float] = None,
                        expected_revenue: Optional[float] = None, expected_response: Optional[float] = None,
                        owner_id: Optional[str] = None, description: Optional[str] = None) -> dict:
        """Updates mutable Campaign fields.

        Args:
            campaign_id: Campaign ID.
            name: New name.
            type: New type.
            status: New status.
            start_date: New start date.
            end_date: New end date.
            budgeted_cost: New budget.
            actual_cost: New actual cost.
            expected_revenue: New expected revenue.
            expected_response: New expected response rate.
            owner_id: New owner.
            description: New description.

        Returns:
            The updated Campaign.
        """
        camp = self._get_campaign(campaign_id)
        if name is not None:
            camp.name = name
        if type is not None:
            if type not in CAMPAIGN_TYPES:
                raise ValueError(f"Invalid campaign type: {type}")
            camp.type = type
        if status is not None:
            if status not in CAMPAIGN_STATUSES:
                raise ValueError(f"Invalid campaign status: {status}")
            camp.status = status
        if start_date is not None:
            camp.start_date = start_date
        if end_date is not None:
            camp.end_date = end_date
        if budgeted_cost is not None:
            if budgeted_cost < 0:
                raise ValueError("budgeted_cost must be >= 0")
            camp.budgeted_cost = budgeted_cost
        if actual_cost is not None:
            if actual_cost < 0:
                raise ValueError("actual_cost must be >= 0")
            camp.actual_cost = actual_cost
        if expected_revenue is not None:
            if expected_revenue < 0:
                raise ValueError("expected_revenue must be >= 0")
            camp.expected_revenue = expected_revenue
        if expected_response is not None:
            if expected_response < 0 or expected_response > 100:
                raise ValueError("expected_response must be 0-100")
            camp.expected_response = expected_response
        if owner_id is not None:
            self._get_user(owner_id)
            camp.owner_id = owner_id
        if description is not None:
            if len(description) > 32000:
                raise ValueError("description exceeds 32,000 characters")
            camp.description = description
        return camp.model_dump()

    @tool
    def list_campaigns(self, page: int = 1, per_page: int = 200,
                       type: Optional[str] = None, status: Optional[str] = None,
                       owner_id: Optional[str] = None) -> dict:
        """Paginated list of Campaigns.

        Args:
            page: Page number.
            per_page: Items per page.
            type: Filter by type.
            status: Filter by status.
            owner_id: Filter by owner.

        Returns:
            Paginated result.
        """
        items = list(self.config.campaigns.values())
        if type:
            items = [c for c in items if c.type == type]
        if status:
            items = [c for c in items if c.status == status]
        if owner_id:
            items = [c for c in items if c.owner_id == owner_id]
        items.sort(key=lambda c: c.created_at, reverse=True)
        return self._paginate([c.model_dump() for c in items], page, per_page)

    @tool
    def add_campaign_member(self, campaign_id: str, lead_id: Optional[str] = None,
                             contact_id: Optional[str] = None, status: str = "Sent") -> dict:
        """Adds a Lead or Contact to a campaign. Enforces uniqueness per (campaign, lead) or (campaign, contact). Performs email-based deduplication: if the same person (by email) already exists as a member of the opposite type, the existing member is updated to point to the new ID instead of creating a duplicate. Also detects same-type duplicates where two records share the same email.

        Args:
            campaign_id: Campaign ID.
            lead_id: FK to Lead, mutually exclusive with contact_id.
            contact_id: FK to Contact, mutually exclusive with lead_id.
            status: Default 'Sent'.

        Returns:
            The created/updated CampaignMember.
        """
        self._get_campaign(campaign_id)
        if lead_id is None and contact_id is None:
            raise ValueError("Must specify either lead_id or contact_id")
        if lead_id is not None and contact_id is not None:
            raise ValueError("lead_id and contact_id are mutually exclusive")

        # Email-based deduplication
        if lead_id is not None:
            lead = self._get_lead(lead_id)
            # Check exact lead_id uniqueness first
            for cm in self.config.campaign_members.values():
                if cm.campaign_id == campaign_id and cm.lead_id == lead_id:
                    raise ValueError(f"DuplicateMember: Lead {lead_id} is already a member of campaign {campaign_id}")

            # Check if a contact member exists with same email
            if lead.email:
                for cm_id, cm in list(self.config.campaign_members.items()):
                    if cm.campaign_id == campaign_id and cm.contact_id is not None and cm.lead_id is None:
                        contact = self.config.contacts.get(cm.contact_id)
                        if contact and contact.email and contact.email.lower() == lead.email.lower():
                            # Update existing member to point to this lead
                            cm.lead_id = lead_id
                            cm.contact_id = None
                            return cm.model_dump()

            # Also check if another lead with the same email is already a member
            if lead.email:
                for cm in self.config.campaign_members.values():
                    if cm.campaign_id == campaign_id and cm.lead_id is not None and cm.lead_id != lead_id:
                        other_lead = self.config.leads.get(cm.lead_id)
                        if other_lead and other_lead.email and other_lead.email.lower() == lead.email.lower():
                            raise ValueError(
                                f"DuplicateMember: Lead with email {lead.email} is already a "
                                f"member of campaign {campaign_id} via lead {cm.lead_id}"
                            )

        if contact_id is not None:
            contact = self._get_contact(contact_id)
            # Check exact contact_id uniqueness first
            for cm in self.config.campaign_members.values():
                if cm.campaign_id == campaign_id and cm.contact_id == contact_id:
                    raise ValueError(f"DuplicateMember: Contact {contact_id} is already a member of campaign {campaign_id}")

            # Check if a lead member exists with same email
            if contact.email:
                for cm_id, cm in list(self.config.campaign_members.items()):
                    if cm.campaign_id == campaign_id and cm.lead_id is not None and cm.contact_id is None:
                        lead = self.config.leads.get(cm.lead_id)
                        if lead and lead.email and lead.email.lower() == contact.email.lower():
                            # Update existing member to point to this contact
                            cm.contact_id = contact_id
                            cm.lead_id = None
                            return cm.model_dump()

            # Also check if another contact with the same email is already a member
            if contact.email:
                for cm in self.config.campaign_members.values():
                    if cm.campaign_id == campaign_id and cm.contact_id is not None and cm.contact_id != contact_id:
                        other_contact = self.config.contacts.get(cm.contact_id)
                        if other_contact and other_contact.email and other_contact.email.lower() == contact.email.lower():
                            raise ValueError(
                                f"DuplicateMember: Contact with email {contact.email} is already a "
                                f"member of campaign {campaign_id} via contact {cm.contact_id}"
                            )

        cm_id = self._generate_id("cmb")
        member = CampaignMember(
            campaign_member_id=cm_id,
            campaign_id=campaign_id,
            lead_id=lead_id,
            contact_id=contact_id,
            status=status,
            has_responded=False,
            created_at=self._now(),
        )
        self.config.campaign_members[cm_id] = member
        return member.model_dump()

    @tool
    def update_campaign_member_status(self, campaign_member_id: str, status: str) -> dict:
        """Updates member status. If new status has has_responded=true and previous didn't, sets response_date.

        Args:
            campaign_member_id: CampaignMember ID.
            status: New status.

        Returns:
            The updated CampaignMember.
        """
        cm = self.config.campaign_members.get(campaign_member_id)
        if cm is None:
            raise ValueError(f"CampaignMember not found: {campaign_member_id}")
        was_responded = cm.has_responded
        cm.status = status
        if not was_responded:
            cm.has_responded = True
            cm.response_date = self._now()[:10]
        return cm.model_dump()

    @tool
    def list_campaign_members(self, campaign_id: str, status: Optional[str] = None,
                               has_responded: Optional[bool] = None) -> dict:
        """Paginated list of campaign members.

        Args:
            campaign_id: Campaign ID (required).
            status: Filter by status.
            has_responded: Filter by response status.

        Returns:
            List of campaign members.
        """
        self._get_campaign(campaign_id)
        items = [cm for cm in self.config.campaign_members.values() if cm.campaign_id == campaign_id]
        if status:
            items = [cm for cm in items if cm.status == status]
        if has_responded is not None:
            items = [cm for cm in items if cm.has_responded == has_responded]
        return {"campaign_id": campaign_id, "members": [cm.model_dump() for cm in items]}

    # ── Task tools ─────────────────────────────────────────

    @tool
    def create_task(self, subject: str, status: str = "Not Started", priority: str = "Normal",
                    who_id: Optional[str] = None, what_id: Optional[str] = None,
                    activity_date: Optional[str] = None, description: str = "",
                    owner_id: Optional[str] = None) -> dict:
        """Creates a Task linked to a Lead/Contact (who_id) and/or a record (what_id).

        Args:
            subject: 1-255 chars, required.
            status: Picklist: Not Started, In Progress, Completed, Deferred.
            priority: Picklist: High, Normal, Low.
            who_id: FK to Lead or Contact.
            what_id: FK to Account/Opportunity/etc.
            activity_date: ISO date.
            description: Max 32K.
            owner_id: FK to User.

        Returns:
            The created Task.
        """
        tid = self._generate_id("tsk")
        if status not in TASK_STATUSES:
            raise ValueError(f"Invalid task status: {status}")
        if priority not in TASK_PRIORITIES:
            raise ValueError(f"Invalid task priority: {priority}")
        if owner_id is None:
            owner_id = self.config.current_user_id
        self._get_user(owner_id)

        task = Task(
            task_id=tid,
            subject=subject,
            status=status,
            priority=priority,
            who_id=who_id,
            what_id=what_id,
            activity_date=activity_date,
            description=description,
            owner_id=owner_id,
            is_closed=(status == "Completed"),
            created_at=self._now(),
        )
        self.config.tasks[tid] = task
        return task.model_dump()

    @tool
    def update_task(self, task_id: str, subject: Optional[str] = None,
                    status: Optional[str] = None, priority: Optional[str] = None,
                    who_id: Optional[str] = None, what_id: Optional[str] = None,
                    activity_date: Optional[str] = None, description: Optional[str] = None,
                    owner_id: Optional[str] = None) -> dict:
        """Updates mutable Task fields.

        Args:
            task_id: Task ID.
            subject: New subject.
            status: New status.
            priority: New priority.
            who_id: New who_id.
            what_id: New what_id.
            activity_date: New activity date.
            description: New description.
            owner_id: New owner.

        Returns:
            The updated Task.
        """
        task = self.config.tasks.get(task_id)
        if task is None:
            raise ValueError(f"Task not found: {task_id}")
        if subject is not None:
            task.subject = subject
        if status is not None:
            if status not in TASK_STATUSES:
                raise ValueError(f"Invalid task status: {status}")
            task.status = status
            task.is_closed = (status == "Completed")
        if priority is not None:
            if priority not in TASK_PRIORITIES:
                raise ValueError(f"Invalid task priority: {priority}")
            task.priority = priority
        if who_id is not None:
            task.who_id = who_id
        if what_id is not None:
            task.what_id = what_id
        if activity_date is not None:
            task.activity_date = activity_date
        if description is not None:
            if len(description) > 32000:
                raise ValueError("description exceeds 32,000 characters")
            task.description = description
        if owner_id is not None:
            self._get_user(owner_id)
            task.owner_id = owner_id
        return task.model_dump()

    @tool
    def list_tasks(self, page: int = 1, per_page: int = 200,
                   who_id: Optional[str] = None, what_id: Optional[str] = None,
                   status: Optional[str] = None, owner_id: Optional[str] = None,
                   is_closed: Optional[bool] = None) -> dict:
        """Paginated list of Tasks.

        Args:
            page: Page number.
            per_page: Items per page.
            who_id: Filter by who_id.
            what_id: Filter by what_id.
            status: Filter by status.
            owner_id: Filter by owner.
            is_closed: Filter by closed status.

        Returns:
            Paginated result.
        """
        items = list(self.config.tasks.values())
        if who_id:
            items = [t for t in items if t.who_id == who_id]
        if what_id:
            items = [t for t in items if t.what_id == what_id]
        if status:
            items = [t for t in items if t.status == status]
        if owner_id:
            items = [t for t in items if t.owner_id == owner_id]
        if is_closed is not None:
            items = [t for t in items if t.is_closed == is_closed]
        items.sort(key=lambda t: t.created_at, reverse=True)
        return self._paginate([t.model_dump() for t in items], page, per_page)

    # ── Approval tools ─────────────────────────────────────

    @tool
    def submit_for_approval(self, target_object_type: str, target_record_id: str,
                             comments: str = "", approver_id: Optional[str] = None) -> dict:
        """Submits a record for approval. Creates ApprovalSubmission, locks target record. Use manager chain if no approver_id.

        Args:
            target_object_type: e.g., 'Opportunity'.
            target_record_id: FK to the record.
            comments: Max 32K.
            approver_id: Optional specific approver.

        Returns:
            The created ApprovalSubmission.
        """
        if target_object_type == "Opportunity":
            self._get_opportunity(target_record_id)
        elif target_object_type == "Quote":
            self._get_quote(target_record_id)
        else:
            raise ValueError(f"Unsupported target_object_type: {target_object_type}")

        for sub in self.config.approval_submissions.values():
            if sub.target_record_id == target_record_id and sub.status == "Pending":
                raise ValueError(f"Record {target_record_id} already has a pending approval submission")

        if approver_id is None:
            current_user = self._get_user(self.config.current_user_id)
            if current_user.manager_id:
                approver_id = current_user.manager_id
            else:
                approver_id = self.config.current_user_id

        aid = self._generate_id("aps")
        submission = ApprovalSubmission(
            approval_submission_id=aid,
            target_object_type=target_object_type,
            target_record_id=target_record_id,
            status="Pending",
            submitted_by_id=self.config.current_user_id,
            approver_id=approver_id,
            comments=comments,
            is_locked=True,
            created_at=self._now(),
        )
        self.config.approval_submissions[aid] = submission
        return submission.model_dump()

    @tool
    def approve_record(self, approval_submission_id: str, comments: str = "") -> dict:
        """Approves a pending approval submission. Only the designated approver can approve. Sets status to Approved, unlocks target record.

        Args:
            approval_submission_id: ApprovalSubmission ID.
            comments: Additional comments.

        Returns:
            The updated ApprovalSubmission.
        """
        sub = self.config.approval_submissions.get(approval_submission_id)
        if sub is None:
            raise ValueError(f"ApprovalSubmission not found: {approval_submission_id}")
        if sub.status != "Pending":
            raise ValueError(f"Cannot approve: submission status is '{sub.status}', expected 'Pending'")

        # Only the designated approver can approve
        if sub.approver_id != self.config.current_user_id:
            raise ValueError(
                f"Current user {self.config.current_user_id} is not the designated approver "
                f"{sub.approver_id} for this submission"
            )

        sub.status = "Approved"
        sub.is_locked = False
        if comments:
            sub.comments = (sub.comments + "\n" + comments).strip()
        return sub.model_dump()

    @tool
    def reject_record(self, approval_submission_id: str, comments: str = "") -> dict:
        """Rejects a pending approval submission. Only the designated approver can reject. Sets status to Rejected, unlocks target record.

        Args:
            approval_submission_id: ApprovalSubmission ID.
            comments: Rejection comments.

        Returns:
            The updated ApprovalSubmission.
        """
        sub = self.config.approval_submissions.get(approval_submission_id)
        if sub is None:
            raise ValueError(f"ApprovalSubmission not found: {approval_submission_id}")
        if sub.status != "Pending":
            raise ValueError(f"Cannot reject: submission status is '{sub.status}', expected 'Pending'")

        # Only the designated approver can reject
        if sub.approver_id != self.config.current_user_id:
            raise ValueError(
                f"Current user {self.config.current_user_id} is not the designated approver "
                f"{sub.approver_id} for this submission"
            )

        sub.status = "Rejected"
        sub.is_locked = False
        if comments:
            sub.comments = (sub.comments + "\n" + comments).strip()
        return sub.model_dump()

    @tool
    def recall_approval(self, approval_submission_id: str, comments: str = "") -> dict:
        """Recalls a pending approval. Only the original submitter can recall. Sets status to Recalled, unlocks target record.

        Args:
            approval_submission_id: ApprovalSubmission ID.
            comments: Recall comments.

        Returns:
            The updated ApprovalSubmission.
        """
        sub = self.config.approval_submissions.get(approval_submission_id)
        if sub is None:
            raise ValueError(f"ApprovalSubmission not found: {approval_submission_id}")
        if sub.submitted_by_id != self.config.current_user_id:
            raise ValueError("Only the original submitter can recall this approval")
        if sub.status != "Pending":
            raise ValueError(f"Cannot recall: submission status is '{sub.status}', expected 'Pending'")

        sub.status = "Recalled"
        sub.is_locked = False
        if comments:
            sub.comments = (sub.comments + "\n" + comments).strip()
        return sub.model_dump()

    @tool
    def get_approval_submission(self, approval_submission_id: str) -> dict:
        """Retrieves an ApprovalSubmission by ID.

        Args:
            approval_submission_id: The ApprovalSubmission ID.

        Returns:
            The ApprovalSubmission object.
        """
        sub = self.config.approval_submissions.get(approval_submission_id)
        if sub is None:
            raise ValueError(f"ApprovalSubmission not found: {approval_submission_id}")
        return sub.model_dump()


TOOL_CLASS = DealFlow
