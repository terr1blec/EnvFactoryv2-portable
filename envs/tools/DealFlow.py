"""
DealFlow — A Salesforce-Inspired CRM Environment
"""
from pydantic import BaseModel, Field, field_validator
from typing import Dict, List, Optional, Any, Tuple
import re
import copy
from datetime import datetime, timedelta

from src.utils.decorator import tool

# =============================================================================
# CONSTANTS & REFERENCE DATA
# =============================================================================

LEAD_STATUS_VALUES = [
    "Open-Not Contacted", "Working-Contacted", "Closed-Converted", "Closed-Not Converted"
]

LEAD_STATUS_HAS_RESPONDED_MAP = {
    "Sent": False, "Opened": False, "Responded": True, "Registered": True,
    "Attended": True, "Purchased": True, "Declined": False, "Bounced": False
}

INDUSTRY_VALUES = [
    "Agriculture", "Apparel", "Banking", "Biotechnology", "Chemicals",
    "Communications", "Construction", "Consulting", "Education", "Electronics",
    "Energy", "Engineering", "Entertainment", "Environmental", "Finance",
    "Food & Beverage", "Government", "Healthcare", "Hospitality", "Insurance",
    "Legal", "Manufacturing", "Media", "Not for Profit", "Pharmaceuticals",
    "Real Estate", "Retail", "Software", "Technology", "Telecommunications",
    "Transportation", "Utilities", "Other"
]

LEAD_SOURCE_VALUES = [
    "Web", "Phone Referral", "Purchased List", "Partner", "Trade Show",
    "Email", "Webinar", "Conference", "Other"
]

ACCOUNT_TYPE_VALUES = [
    "Prospect", "Customer-Direct", "Customer-Channel", "Partner",
    "Competitor", "Influencer", "Other"
]

PRODUCT_FAMILY_VALUES = [
    "Hardware", "Software", "Services", "Subscription", "Consumable", "Accessory", "Other"
]

CAMPAIGN_TYPE_VALUES = [
    "Email", "Webinar", "Trade Show", "Content", "Social Media", "Direct Mail", "Event", "Other"
]

CAMPAIGN_STATUS_VALUES = ["Planned", "In Progress", "Completed", "Aborted"]

CAMPAIGN_MEMBER_STATUS_DEFAULTS = [
    ("Sent", False), ("Opened", False), ("Responded", True), ("Registered", True),
    ("Attended", True), ("Purchased", True), ("Declined", False), ("Bounced", False)
]

TASK_STATUS_VALUES = ["Not Started", "In Progress", "Completed", "Deferred"]
TASK_PRIORITY_VALUES = ["High", "Normal", "Low"]

QUOTE_STATUS_VALUES = ["Draft", "In Review", "Approved", "Rejected", "Presented", "Ordered"]
ORDER_STATUS_VALUES = ["Draft", "Activated", "Completed", "Canceled"]

COUNTRY_CODES = [
    "US", "CA", "GB", "DE", "FR", "JP", "AU", "IN", "BR", "MX",
    "SG", "NL", "SE", "CH", "IT", "ES", "NZ", "HK", "KR", "ZA"
]

OPPORTUNITY_STAGES = [
    {"stage_name": "Prospecting", "type": "Open", "probability": 10.0, "forecast_category": "Pipeline"},
    {"stage_name": "Qualification", "type": "Open", "probability": 20.0, "forecast_category": "Pipeline"},
    {"stage_name": "Needs Analysis", "type": "Open", "probability": 40.0, "forecast_category": "Pipeline"},
    {"stage_name": "Value Proposition", "type": "Open", "probability": 60.0, "forecast_category": "Best Case"},
    {"stage_name": "Id. Decision Makers", "type": "Open", "probability": 70.0, "forecast_category": "Best Case"},
    {"stage_name": "Perception Analysis", "type": "Open", "probability": 80.0, "forecast_category": "Commit"},
    {"stage_name": "Proposal/Price Quote", "type": "Open", "probability": 90.0, "forecast_category": "Commit"},
    {"stage_name": "Negotiation/Review", "type": "Open", "probability": 95.0, "forecast_category": "Commit"},
    {"stage_name": "Closed Won", "type": "Closed Won", "probability": 100.0, "forecast_category": "Closed"},
    {"stage_name": "Closed Lost", "type": "Closed Lost", "probability": 0.0, "forecast_category": "Omitted"},
]

OPPORTUNITY_STAGE_MAP = {s["stage_name"]: s for s in OPPORTUNITY_STAGES}

SAMPLE_PRODUCTS = [
    ("PRO-SaaS-Basic", "Basic SaaS Subscription", "Subscription", 99.00),
    ("PRO-SaaS-Pro", "Pro SaaS Subscription", "Subscription", 299.00),
    ("PRO-SaaS-Enterprise", "Enterprise SaaS Subscription", "Subscription", 999.00),
    ("HW-SRV-100", "Edge Server 100", "Hardware", 2499.00),
    ("HW-SRV-200", "Edge Server 200", "Hardware", 4999.00),
    ("HW-RTR-X", "Network Router X", "Hardware", 799.00),
    ("SW-LIC-BASE", "Base License", "Software", 149.00),
    ("SW-LIC-PREMIUM", "Premium License", "Software", 499.00),
    ("SVC-ONBOARD", "Onboarding Service", "Services", 1500.00),
    ("SVC-TRAINING", "Team Training", "Services", 2999.00),
    ("SVC-CONSULT-DAY", "Consulting Day", "Services", 1999.00),
    ("SUB-SUPPORT-B", "Basic Support (1yr)", "Subscription", 499.00),
    ("SUB-SUPPORT-P", "Premium Support (1yr)", "Subscription", 1499.00),
    ("ACC-CABLE-KIT", "Cable Accessory Kit", "Accessory", 49.00),
    ("ACC-MOUNT-KIT", "Mounting Kit", "Accessory", 79.00),
]

# =============================================================================
# DATABASE SCHEMA — Pydantic v2 Models
# =============================================================================

class Profile(BaseModel):
    profile_id: str = Field(default="", description="Unique identifier auto-generated with prefix 'pro_'")
    name: str = Field(default="", description="Profile name; 1-100 chars; unique")
    permissions: Dict[str, bool] = Field(default={}, description="Key-value map of permission flags")


class User(BaseModel):
    user_id: str = Field(default="", description="Unique identifier auto-generated with prefix 'usr_'")
    username: str = Field(default="", description="Login name; 3-80 chars alphanumeric; unique")
    first_name: str = Field(default="", description="Given name; 1-50 chars")
    last_name: str = Field(default="", description="Family name; 1-50 chars")
    email: str = Field(default="", description="Valid email format; unique")
    is_active: bool = Field(default=True, description="Whether user can log in")
    manager_id: Optional[str] = Field(default=None, description="FK to User (manager)")
    profile_id: str = Field(default="Standard User", description="FK to Profile")

    @field_validator("username")
    @classmethod
    def validate_username(cls, v: str) -> str:
        if not re.match(r"^[a-zA-Z0-9]{3,80}$", v):
            raise ValueError("Username must be 3-80 alphanumeric characters")
        return v

    @field_validator("first_name")
    @classmethod
    def validate_first_name(cls, v: str) -> str:
        if not v or len(v) > 50:
            raise ValueError("First name must be 1-50 characters")
        return v

    @field_validator("last_name")
    @classmethod
    def validate_last_name(cls, v: str) -> str:
        if not v or len(v) > 50:
            raise ValueError("Last name must be 1-50 characters")
        return v

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", v):
            raise ValueError("Email must be a valid email format")
        return v


class Account(BaseModel):
    account_id: str = Field(default="", description="Unique identifier auto-generated with prefix 'acc_'")
    name: str = Field(default="", description="Account name; 1-255 chars; case-insensitive unique")
    type: str = Field(default="Prospect", description="Account type picklist")
    industry: Optional[str] = Field(default=None, description="Industry picklist from reference data")
    annual_revenue: Optional[float] = Field(default=None, ge=0, description="Annual revenue estimate; ≥0")
    number_of_employees: Optional[int] = Field(default=None, ge=0, description="Employee count; ≥0")
    billing_street: Optional[str] = Field(default=None, description="Billing street address; max 255 chars")
    billing_city: Optional[str] = Field(default=None, description="Billing city; max 50 chars")
    billing_state: Optional[str] = Field(default=None, description="Billing state 2-char code")
    billing_postal_code: Optional[str] = Field(default=None, description="Billing postal code; 5-10 chars")
    billing_country: Optional[str] = Field(default=None, description="ISO 3166-1 alpha-2 country code")
    phone: Optional[str] = Field(default=None, description="Primary phone; 10-20 chars")
    website: Optional[str] = Field(default=None, description="Company website URL; max 255 chars")
    parent_id: Optional[str] = Field(default=None, description="FK to Account (self-referential parent hierarchy)")
    owner_id: str = Field(default="", description="FK to User (record owner)")
    description: str = Field(default="", description="Free text; max 32,000 chars")
    is_active: bool = Field(default=True, description="Whether account is active")
    created_at: str = Field(default="", description="ISO 8601 creation timestamp")

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        if not v or len(v) > 255:
            raise ValueError("Account name must be 1-255 characters")
        return v

    @field_validator("billing_state")
    @classmethod
    def validate_billing_state(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not re.match(r"^[A-Z]{2}$", v):
            raise ValueError("Billing state must be a 2-letter code")
        return v

    @field_validator("billing_postal_code")
    @classmethod
    def validate_billing_postal_code(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and (len(v) < 5 or len(v) > 10):
            raise ValueError("Billing postal code must be 5-10 characters")
        return v

    @field_validator("billing_country")
    @classmethod
    def validate_billing_country(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not re.match(r"^[A-Z]{2}$", v):
            raise ValueError("Billing country must be a 2-letter ISO code")
        return v

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and (len(v) < 10 or len(v) > 20):
            raise ValueError("Phone must be 10-20 characters")
        return v

    @field_validator("billing_street")
    @classmethod
    def validate_billing_street(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and len(v) > 255:
            raise ValueError("Billing street must be at most 255 characters")
        return v

    @field_validator("billing_city")
    @classmethod
    def validate_billing_city(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and len(v) > 50:
            raise ValueError("Billing city must be at most 50 characters")
        return v


class Contact(BaseModel):
    contact_id: str = Field(default="", description="Unique identifier auto-generated with prefix 'con_'")
    account_id: str = Field(default="", description="FK to Account (primary account); required")
    first_name: str = Field(default="", description="Given name; 1-50 chars; required")
    last_name: str = Field(default="", description="Family name; 1-50 chars; required")
    email: Optional[str] = Field(default=None, description="Valid email; max 80 chars; nullable")
    phone: Optional[str] = Field(default=None, description="Phone; 10-20 chars; nullable")
    title: Optional[str] = Field(default=None, description="Job title; 1-128 chars; nullable")
    department: Optional[str] = Field(default=None, description="Department; 1-100 chars; nullable")
    birthdate: Optional[str] = Field(default=None, description="ISO 8601 date; must be in past; nullable")
    lead_source: Optional[str] = Field(default=None, description="Picklist from reference data; nullable")
    reports_to_id: Optional[str] = Field(default=None, description="FK to Contact (manager); nullable")
    owner_id: str = Field(default="", description="FK to User; record owner")
    is_active: bool = Field(default=True, description="Whether contact is active")
    created_at: str = Field(default="", description="ISO 8601 creation timestamp")

    @field_validator("first_name")
    @classmethod
    def validate_first_name(cls, v: str) -> str:
        if not v or len(v) > 50:
            raise ValueError("First name must be 1-50 characters")
        return v

    @field_validator("last_name")
    @classmethod
    def validate_last_name(cls, v: str) -> str:
        if not v or len(v) > 50:
            raise ValueError("Last name must be 1-50 characters")
        return v

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            if len(v) > 80:
                raise ValueError("Email must be at most 80 characters")
            if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", v):
                raise ValueError("Email must be a valid email format")
        return v

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and (len(v) < 10 or len(v) > 20):
            raise ValueError("Phone must be 10-20 characters")
        return v

    @field_validator("title")
    @classmethod
    def validate_title(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and (not v or len(v) > 128):
            raise ValueError("Title must be 1-128 characters")
        return v

    @field_validator("department")
    @classmethod
    def validate_department(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and (not v or len(v) > 100):
            raise ValueError("Department must be 1-100 characters")
        return v

    @field_validator("birthdate")
    @classmethod
    def validate_birthdate(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            if not re.match(r"^\d{4}-\d{2}-\d{2}$", v):
                raise ValueError("Birthdate must be in ISO 8601 date format (YYYY-MM-DD)")
        return v


class Lead(BaseModel):
    lead_id: str = Field(default="", description="Unique identifier auto-generated with prefix 'lea_'")
    first_name: Optional[str] = Field(default=None, description="Given name; 1-50 chars; nullable")
    last_name: str = Field(default="", description="Family name; 1-50 chars; required")
    company: str = Field(default="", description="Lead's company name; 1-255 chars; required")
    status: str = Field(default="Open-Not Contacted", description="Lead status picklist")
    email: Optional[str] = Field(default=None, description="Valid email; max 80 chars; nullable")
    phone: Optional[str] = Field(default=None, description="Phone; 10-20 chars; nullable")
    title: Optional[str] = Field(default=None, description="Job title; 1-128 chars; nullable")
    industry: Optional[str] = Field(default=None, description="Industry picklist from reference data; nullable")
    annual_revenue: Optional[float] = Field(default=None, ge=0, description="Lead's company revenue; ≥0; nullable")
    lead_source: str = Field(default="Other", description="Lead source picklist")
    rating: Optional[str] = Field(default=None, description="Rating: Hot, Warm, Cold; nullable")
    is_converted: bool = Field(default=False, description="Read-only; whether lead has been converted")
    converted_account_id: Optional[str] = Field(default=None, description="Read-only; FK to Account")
    converted_contact_id: Optional[str] = Field(default=None, description="Read-only; FK to Contact")
    converted_opportunity_id: Optional[str] = Field(default=None, description="Read-only; FK to Opportunity")
    converted_date: Optional[str] = Field(default=None, description="Read-only; ISO 8601 date of conversion")
    owner_id: str = Field(default="", description="FK to User; record owner")
    description: str = Field(default="", description="Max 32,000 chars")
    created_at: str = Field(default="", description="ISO 8601 creation timestamp")

    @field_validator("first_name")
    @classmethod
    def validate_first_name(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and (not v or len(v) > 50):
            raise ValueError("First name must be 1-50 characters")
        return v

    @field_validator("last_name")
    @classmethod
    def validate_last_name(cls, v: str) -> str:
        if not v or len(v) > 50:
            raise ValueError("Last name must be 1-50 characters")
        return v

    @field_validator("company")
    @classmethod
    def validate_company(cls, v: str) -> str:
        if not v or len(v) > 255:
            raise ValueError("Company must be 1-255 characters")
        return v

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            if len(v) > 80:
                raise ValueError("Email must be at most 80 characters")
            if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", v):
                raise ValueError("Email must be a valid email format")
        return v

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and (len(v) < 10 or len(v) > 20):
            raise ValueError("Phone must be 10-20 characters")
        return v

    @field_validator("title")
    @classmethod
    def validate_title(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and (not v or len(v) > 128):
            raise ValueError("Title must be 1-128 characters")
        return v


class Opportunity(BaseModel):
    opportunity_id: str = Field(default="", description="Unique identifier auto-generated with prefix 'opp_'")
    name: str = Field(default="", description="Opportunity name; 1-255 chars; required")
    account_id: Optional[str] = Field(default=None, description="FK to Account; nullable")
    stage_name: str = Field(default="Prospecting", description="Stage in sales process")
    close_date: str = Field(default="", description="ISO 8601 close date; required")
    amount: Optional[float] = Field(default=None, ge=0, description="Estimated deal amount; ≥0; nullable")
    probability: float = Field(default=10.0, ge=0, le=100, description="Win probability 0-100")
    expected_revenue: Optional[float] = Field(default=None, ge=0, description="Read-only computed amount × probability")
    forecast_category: str = Field(default="Pipeline", description="Read-only; derived from stage")
    lead_source: Optional[str] = Field(default=None, description="Picklist from reference data; nullable")
    type: str = Field(default="New Business", description="Picklist: New Business, Existing Business, Upgrade")
    next_step: Optional[str] = Field(default=None, description="Description of next action; max 255 chars")
    is_closed: bool = Field(default=False, description="Read-only; true if stage type is Closed")
    is_won: bool = Field(default=False, description="Read-only; true if stage is Closed Won")
    owner_id: str = Field(default="", description="FK to User; record owner")
    pricebook2_id: Optional[str] = Field(default=None, description="FK to Pricebook2; required to add products")
    synced_quote_id: Optional[str] = Field(default=None, description="FK to Quote; primary quote")
    description: str = Field(default="", description="Max 32,000 chars")
    created_at: str = Field(default="", description="ISO 8601 creation timestamp")

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        if not v or len(v) > 255:
            raise ValueError("Opportunity name must be 1-255 characters")
        return v

    @field_validator("next_step")
    @classmethod
    def validate_next_step(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and len(v) > 255:
            raise ValueError("Next step must be at most 255 characters")
        return v


class OpportunityLineItem(BaseModel):
    opportunity_line_item_id: str = Field(default="", description="Unique identifier auto-generated with prefix 'oli_'")
    opportunity_id: str = Field(default="", description="FK to Opportunity; required")
    pricebook_entry_id: str = Field(default="", description="FK to PricebookEntry; required")
    product2_id: str = Field(default="", description="FK to Product2 (denormalized)")
    quantity: float = Field(default=1, gt=0, description="Number of units; >0")
    unit_price: float = Field(default=0, ge=0, description="Price per unit; ≥0")
    total_price: float = Field(default=0, ge=0, description="Read-only computed quantity × unit_price")
    discount_percent: float = Field(default=0, ge=0, le=100, description="Discount percentage 0-100")
    description: str = Field(default="", description="Max 255 chars")


class Product2(BaseModel):
    product2_id: str = Field(default="", description="Unique identifier auto-generated with prefix 'prd_'")
    name: str = Field(default="", description="Product name; 1-255 chars; required")
    product_code: str = Field(default="", description="Stock-keeping code; 1-100 chars; unique")
    description: str = Field(default="", description="Max 32,000 chars")
    is_active: bool = Field(default=True, description="Whether product is sellable")
    family: Optional[str] = Field(default=None, description="Product family picklist; nullable")

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        if not v or len(v) > 255:
            raise ValueError("Product name must be 1-255 characters")
        return v

    @field_validator("product_code")
    @classmethod
    def validate_product_code(cls, v: str) -> str:
        if not v or len(v) > 100:
            raise ValueError("Product code must be 1-100 characters")
        return v


class Pricebook2(BaseModel):
    pricebook2_id: str = Field(default="", description="Unique identifier auto-generated with prefix 'pb_'")
    name: str = Field(default="", description="Pricebook name; 1-255 chars; required")
    description: str = Field(default="", description="Max 32,000 chars")
    is_active: bool = Field(default=True, description="Whether pricebook is active")
    is_standard: bool = Field(default=False, description="Read-only; true for system Standard Pricebook")


class PricebookEntry(BaseModel):
    pricebook_entry_id: str = Field(default="", description="Unique identifier auto-generated with prefix 'pbe_'")
    pricebook2_id: str = Field(default="", description="FK to Pricebook2; required")
    product2_id: str = Field(default="", description="FK to Product2; required")
    unit_price: float = Field(default=0, gt=0, description="Price for this product in this pricebook; >0")
    is_active: bool = Field(default=True, description="Whether this entry is active")
    use_standard_price: bool = Field(default=False, description="Whether to use standard pricebook's price")


class Quote(BaseModel):
    quote_id: str = Field(default="", description="Unique identifier auto-generated with prefix 'qte_'")
    name: str = Field(default="", description="Quote name; 1-255 chars; required")
    opportunity_id: str = Field(default="", description="FK to Opportunity; required")
    pricebook2_id: str = Field(default="", description="FK to Pricebook2; required")
    status: str = Field(default="Draft", description="Quote status picklist")
    grand_total: float = Field(default=0, ge=0, description="Read-only computed sum of line totals")
    discount_percent: float = Field(default=0, ge=0, le=100, description="Overall discount percent 0-100")
    billing_street: Optional[str] = Field(default=None, description="Billing street address; max 255 chars")
    billing_city: Optional[str] = Field(default=None, description="Billing city; max 50 chars")
    billing_state: Optional[str] = Field(default=None, description="Billing state 2-char code")
    billing_postal_code: Optional[str] = Field(default=None, description="Billing postal code; 5-10 chars")
    billing_country: Optional[str] = Field(default=None, description="ISO alpha-2 country code")
    description: str = Field(default="", description="Max 32,000 chars")
    created_at: str = Field(default="", description="ISO 8601 creation timestamp")

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        if not v or len(v) > 255:
            raise ValueError("Quote name must be 1-255 characters")
        return v

    @field_validator("billing_state")
    @classmethod
    def validate_billing_state(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not re.match(r"^[A-Z]{2}$", v):
            raise ValueError("Billing state must be a 2-letter code")
        return v

    @field_validator("billing_postal_code")
    @classmethod
    def validate_billing_postal_code(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and (len(v) < 5 or len(v) > 10):
            raise ValueError("Billing postal code must be 5-10 characters")
        return v

    @field_validator("billing_country")
    @classmethod
    def validate_billing_country(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not re.match(r"^[A-Z]{2}$", v):
            raise ValueError("Billing country must be a 2-letter ISO code")
        return v

    @field_validator("billing_street")
    @classmethod
    def validate_billing_street(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and len(v) > 255:
            raise ValueError("Billing street must be at most 255 characters")
        return v

    @field_validator("billing_city")
    @classmethod
    def validate_billing_city(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and len(v) > 50:
            raise ValueError("Billing city must be at most 50 characters")
        return v


class QuoteLineItem(BaseModel):
    quote_line_item_id: str = Field(default="", description="Unique identifier auto-generated with prefix 'qli_'")
    quote_id: str = Field(default="", description="FK to Quote; required")
    pricebook_entry_id: str = Field(default="", description="FK to PricebookEntry; required")
    product2_id: str = Field(default="", description="FK to Product2 (denormalized)")
    quantity: float = Field(default=1, gt=0, description="Quantity; >0")
    unit_price: float = Field(default=0, ge=0, description="Unit price; ≥0")
    total_price: float = Field(default=0, ge=0, description="Read-only computed quantity × unit_price")
    discount_percent: float = Field(default=0, ge=0, le=100, description="Discount percentage 0-100")


class Order(BaseModel):
    order_id: str = Field(default="", description="Unique identifier auto-generated with prefix 'ord_'")
    account_id: str = Field(default="", description="FK to Account; required")
    opportunity_id: Optional[str] = Field(default=None, description="FK to Opportunity; nullable")
    quote_id: Optional[str] = Field(default=None, description="FK to Quote; nullable")
    status: str = Field(default="Draft", description="Order status picklist")
    effective_date: str = Field(default="", description="ISO 8601 date; required")
    total_amount: float = Field(default=0, ge=0, description="Read-only computed sum of order item totals")
    description: str = Field(default="", description="Max 32,000 chars")
    activated_at: Optional[str] = Field(default=None, description="ISO 8601 timestamp when activated")
    created_at: str = Field(default="", description="ISO 8601 creation timestamp")


class OrderItem(BaseModel):
    order_item_id: str = Field(default="", description="Unique identifier auto-generated with prefix 'oit_'")
    order_id: str = Field(default="", description="FK to Order; required")
    product2_id: str = Field(default="", description="FK to Product2; required")
    quantity: float = Field(default=1, gt=0, description="Quantity; >0")
    unit_price: float = Field(default=0, ge=0, description="Unit price; ≥0")
    total_price: float = Field(default=0, ge=0, description="Read-only computed quantity × unit_price")
    description: str = Field(default="", description="Max 255 chars")


class Campaign(BaseModel):
    campaign_id: str = Field(default="", description="Unique identifier auto-generated with prefix 'cmp_'")
    name: str = Field(default="", description="Campaign name; 1-255 chars; required")
    type: str = Field(default="Other", description="Campaign type picklist")
    status: str = Field(default="Planned", description="Campaign status picklist")
    start_date: Optional[str] = Field(default=None, description="ISO 8601 start date; nullable")
    end_date: Optional[str] = Field(default=None, description="ISO 8601 end date; after start; nullable")
    budgeted_cost: Optional[float] = Field(default=None, ge=0, description="Planned cost; ≥0; nullable")
    actual_cost: Optional[float] = Field(default=None, ge=0, description="Actual cost; ≥0; nullable")
    expected_revenue: Optional[float] = Field(default=None, ge=0, description="Expected revenue; ≥0; nullable")
    expected_response: Optional[float] = Field(default=None, ge=0, le=100, description="Expected response rate % 0-100; nullable")
    owner_id: str = Field(default="", description="FK to User; campaign owner")
    description: str = Field(default="", description="Max 32,000 chars")
    created_at: str = Field(default="", description="ISO 8601 creation timestamp")

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        if not v or len(v) > 255:
            raise ValueError("Campaign name must be 1-255 characters")
        return v


class CampaignMember(BaseModel):
    campaign_member_id: str = Field(default="", description="Unique identifier auto-generated with prefix 'cmb_'")
    campaign_id: str = Field(default="", description="FK to Campaign; required")
    lead_id: Optional[str] = Field(default=None, description="FK to Lead; mutually exclusive with contact_id")
    contact_id: Optional[str] = Field(default=None, description="FK to Contact; mutually exclusive with lead_id")
    status: str = Field(default="Sent", description="Member's current status")
    has_responded: bool = Field(default=False, description="Whether member has responded")
    response_date: Optional[str] = Field(default=None, description="ISO 8601 date when responded")
    created_at: str = Field(default="", description="ISO 8601 creation timestamp")


class Task(BaseModel):
    task_id: str = Field(default="", description="Unique identifier auto-generated with prefix 'tsk_'")
    subject: str = Field(default="", description="Task subject; 1-255 chars; required")
    status: str = Field(default="Not Started", description="Task status picklist")
    priority: str = Field(default="Normal", description="Priority: High, Normal, Low")
    who_id: Optional[str] = Field(default=None, description="FK to Lead or Contact; nullable")
    what_id: Optional[str] = Field(default=None, description="FK to Account/Opportunity/etc.; nullable")
    activity_date: Optional[str] = Field(default=None, description="Due date ISO 8601; nullable")
    description: str = Field(default="", description="Max 32,000 chars")
    owner_id: str = Field(default="", description="FK to User; task owner")
    is_closed: bool = Field(default=False, description="Whether completed")
    created_at: str = Field(default="", description="ISO 8601 creation timestamp")

    @field_validator("subject")
    @classmethod
    def validate_subject(cls, v: str) -> str:
        if not v or len(v) > 255:
            raise ValueError("Task subject must be 1-255 characters")
        return v


class ApprovalSubmission(BaseModel):
    approval_submission_id: str = Field(default="", description="Unique identifier auto-generated with prefix 'aps_'")
    target_object_type: str = Field(default="", description="Type of record submitted (e.g., 'Opportunity')")
    target_record_id: str = Field(default="", description="FK to the submitted record")
    status: str = Field(default="Pending", description="Approval status: Pending, Approved, Rejected, Recalled")
    submitted_by_id: str = Field(default="", description="FK to User who submitted")
    approver_id: Optional[str] = Field(default=None, description="FK to User assigned to approve")
    comments: str = Field(default="", description="Max 32,000 chars")
    is_locked: bool = Field(default=True, description="Whether the target record is locked")
    created_at: str = Field(default="", description="ISO 8601 creation timestamp")


# =============================================================================
# MAIN STATE MODEL
# =============================================================================

class DealFlowState(BaseModel):
    """Top-level state model holding the complete DealFlow CRM state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current time as ISO-8601 string")
    acting_user_id: str = Field(default="usr_0000000000000001", description="Default acting user ID")
    next_id_counter: int = Field(default=1, description="Counter for deterministic ID generation")

    profiles: Dict[str, Profile] = Field(default={}, description="Profiles keyed by profile_id")
    users: Dict[str, User] = Field(default={}, description="Users keyed by user_id")
    accounts: Dict[str, Account] = Field(default={}, description="Accounts keyed by account_id")
    contacts: Dict[str, Contact] = Field(default={}, description="Contacts keyed by contact_id")
    leads: Dict[str, Lead] = Field(default={}, description="Leads keyed by lead_id")
    opportunities: Dict[str, Opportunity] = Field(default={}, description="Opportunities keyed by opportunity_id")
    opportunity_line_items: Dict[str, OpportunityLineItem] = Field(default={}, description="OLIs keyed by opportunity_line_item_id")
    products: Dict[str, Product2] = Field(default={}, description="Products keyed by product2_id")
    pricebooks: Dict[str, Pricebook2] = Field(default={}, description="Pricebooks keyed by pricebook2_id")
    pricebook_entries: Dict[str, PricebookEntry] = Field(default={}, description="Pricebook entries keyed by pricebook_entry_id")
    quotes: Dict[str, Quote] = Field(default={}, description="Quotes keyed by quote_id")
    quote_line_items: Dict[str, QuoteLineItem] = Field(default={}, description="Quote line items keyed by quote_line_item_id")
    orders: Dict[str, Order] = Field(default={}, description="Orders keyed by order_id")
    order_items: Dict[str, OrderItem] = Field(default={}, description="Order items keyed by order_item_id")
    campaigns: Dict[str, Campaign] = Field(default={}, description="Campaigns keyed by campaign_id")
    campaign_members: Dict[str, CampaignMember] = Field(default={}, description="Campaign members keyed by campaign_member_id")
    tasks: Dict[str, Task] = Field(default={}, description="Tasks keyed by task_id")
    approval_submissions: Dict[str, ApprovalSubmission] = Field(default={}, description="Approval submissions keyed by approval_submission_id")

    # Pre-populated data
    standard_pricebook_id: str = Field(default="", description="ID of the system Standard Pricebook")
    email_to_contact: Dict[str, str] = Field(default={}, description="Email → contact_id lookup")
    email_to_lead: Dict[str, str] = Field(default={}, description="Email → lead_id lookup")
    username_to_user: Dict[str, str] = Field(default={}, description="Username → user_id lookup")
    name_to_account: Dict[str, str] = Field(default={}, description="Lowercase name → account_id lookup")
    code_to_product: Dict[str, str] = Field(default={}, description="product_code → product2_id lookup")

DATABASE_SCHEMA = [
    Profile, User, Account, Contact, Lead, Opportunity, OpportunityLineItem,
    Product2, Pricebook2, PricebookEntry, Quote, QuoteLineItem, Order, OrderItem,
    Campaign, CampaignMember, Task, ApprovalSubmission, DealFlowState
]


# =============================================================================
# ENVIRONMENT CLASS
# =============================================================================

class DealFlow:
    """DealFlow CRM environment — inspired by Salesforce Sales Cloud."""

    def __init__(self, config: dict):
        self.config = DealFlowState(**config)
        # Initialize standard pricebook and default user if needed
        self._initialize()

    def _initialize(self):
        """Ensure standard entities exist (default user, standard pricebook)."""
        # Create a default admin user if none exists
        if not self.config.users:
            uid = self._gen_id("usr_", self.config.next_id_counter)
            self.config.next_id_counter += 1
            self.config.users[uid] = User(
                user_id=uid,
                username="admin",
                first_name="System",
                last_name="Admin",
                email="admin@dealflow.local",
                is_active=True,
                manager_id=None,
                profile_id="Standard User"
            )
            self.config.username_to_user["admin"] = uid
            self.config.acting_user_id = uid

        # Create standard pricebook if it doesn't exist
        if not self.config.pricebooks or all(not pb.is_standard for pb in self.config.pricebooks.values()):
            sbid = self._gen_id("pb_", self.config.next_id_counter)
            self.config.next_id_counter += 1
            self.config.pricebooks[sbid] = Pricebook2(
                pricebook2_id=sbid,
                name="Standard Price Book",
                description="System-managed standard price book",
                is_active=True,
                is_standard=True
            )
            self.config.standard_pricebook_id = sbid

        # Create sample products with standard pricebook entries
        if not self.config.products:
            for code, pname, family, price in SAMPLE_PRODUCTS:
                pid = self._gen_id("prd_", self.config.next_id_counter)
                self.config.next_id_counter += 1
                self.config.products[pid] = Product2(
                    product2_id=pid,
                    name=pname,
                    product_code=code,
                    description="",
                    is_active=True,
                    family=family
                )
                self.config.code_to_product[code] = pid
                # Standard pricebook entry
                pbeid = self._gen_id("pbe_", self.config.next_id_counter)
                self.config.next_id_counter += 1
                self.config.pricebook_entries[pbeid] = PricebookEntry(
                    pricebook_entry_id=pbeid,
                    pricebook2_id=self.config.standard_pricebook_id,
                    product2_id=pid,
                    unit_price=price,
                    is_active=True,
                    use_standard_price=False
                )

    def _gen_id(self, prefix: str, counter: int) -> str:
        """Generate a deterministic ID with given prefix and counter."""
        return f"{prefix}{counter:016d}"

    def _next_id(self, prefix: str) -> str:
        """Generate and consume the next deterministic ID."""
        cid = self._gen_id(prefix, self.config.next_id_counter)
        self.config.next_id_counter += 1
        return cid

    def _now(self) -> str:
        return self.config.current_time

    def _today_date(self) -> str:
        return self.config.current_time[:10]

    def _get_user(self, user_id: str) -> User:
        if user_id not in self.config.users:
            raise ValueError(f"InvalidOwnerId: User '{user_id}' not found")
        return self.config.users[user_id]

    def _get_account(self, account_id: str) -> Account:
        if account_id not in self.config.accounts:
            raise ValueError(f"AccountNotFound: Account '{account_id}' not found")
        return self.config.accounts[account_id]

    def _get_contact(self, contact_id: str) -> Contact:
        if contact_id not in self.config.contacts:
            raise ValueError(f"ContactNotFound: Contact '{contact_id}' not found")
        return self.config.contacts[contact_id]

    def _get_lead(self, lead_id: str) -> Lead:
        if lead_id not in self.config.leads:
            raise ValueError(f"LeadNotFound: Lead '{lead_id}' not found")
        return self.config.leads[lead_id]

    def _get_opportunity(self, opportunity_id: str) -> Opportunity:
        if opportunity_id not in self.config.opportunities:
            raise ValueError(f"OpportunityNotFound: Opportunity '{opportunity_id}' not found")
        return self.config.opportunities[opportunity_id]

    def _get_product(self, product2_id: str) -> Product2:
        if product2_id not in self.config.products:
            raise ValueError(f"ProductNotFound: Product '{product2_id}' not found")
        return self.config.products[product2_id]

    def _get_pricebook(self, pricebook2_id: str) -> Pricebook2:
        if pricebook2_id not in self.config.pricebooks:
            raise ValueError(f"PricebookNotFound: Pricebook '{pricebook2_id}' not found")
        return self.config.pricebooks[pricebook2_id]

    def _get_quote(self, quote_id: str) -> Quote:
        if quote_id not in self.config.quotes:
            raise ValueError(f"QuoteNotFound: Quote '{quote_id}' not found")
        return self.config.quotes[quote_id]

    def _get_campaign(self, campaign_id: str) -> Campaign:
        if campaign_id not in self.config.campaigns:
            raise ValueError(f"CampaignNotFound: Campaign '{campaign_id}' not found")
        return self.config.campaigns[campaign_id]

    def _get_pricebook_entry(self, pbe_id: str) -> PricebookEntry:
        if pbe_id not in self.config.pricebook_entries:
            raise ValueError(f"PricebookEntryNotFound: Entry '{pbe_id}' not found")
        return self.config.pricebook_entries[pbe_id]

    def _check_discount(self, discount_percent: float, record_id: Optional[str] = None,
                        record_type: Optional[str] = None) -> None:
        """Validate discount percentage against approval rules."""
        if discount_percent > 90:
            raise ValueError("DiscountRejected: Discount over 90% is rejected outright")
        if discount_percent > 40:
            # Check if there's an approved approval submission for this record
            approved = False
            if record_id and record_type:
                for sub in self.config.approval_submissions.values():
                    if (sub.target_record_id == record_id
                            and sub.target_object_type == record_type
                            and sub.status == "Approved"):
                        approved = True
                        break
            if not approved:
                raise ValueError(
                    f"DiscountRequiresApproval: Discount {discount_percent}% exceeds 40% "
                    "threshold and requires an approved approval submission"
                )

    def _check_record_locked(self, record_type: str, record_id: str) -> None:
        """Check if a record is locked by an active approval submission."""
        for sub in self.config.approval_submissions.values():
            if (sub.target_object_type == record_type
                    and sub.target_record_id == record_id
                    and sub.status == "Pending"):
                raise ValueError(f"RecordLocked: Record '{record_id}' is locked under approval")

    def _paginate(self, items: list, page: int, per_page: int) -> dict:
        """Return a paginated result dict."""
        total = len(items)
        total_pages = max(1, (total + per_page - 1) // per_page)
        start = (page - 1) * per_page
        end = start + per_page
        page_items = items[start:end]
        return {
            "items": page_items,
            "page": page,
            "per_page": per_page,
            "total": total,
            "total_pages": total_pages
        }

    def _validate_lead_status_transition(self, current: str, new: str) -> None:
        """Validate lead status transitions."""
        if current == new:
            return
        if current == "Closed-Converted":
            raise ValueError("InvalidTransition: Cannot transition from Closed-Converted")
        if current == "Closed-Not Converted":
            # Can reopen to Working-Contacted
            if new not in ["Working-Contacted"]:
                raise ValueError(
                    f"InvalidTransition: Cannot transition from {current} to {new}"
                )
        if new == "Closed-Converted":
            # Only allowed via convert_lead, not update
            raise ValueError(
                "InvalidTransition: Use convert_lead to set Closed-Converted status"
            )

    def _apply_opportunity_stage(self, opp: Opportunity, stage_name: str) -> None:
        """Apply stage-derived computed fields to an opportunity."""
        stage_info = OPPORTUNITY_STAGE_MAP.get(stage_name)
        if not stage_info:
            raise ValueError(f"InvalidStageName: '{stage_name}' is not a valid stage")
        opp.stage_name = stage_name
        opp.forecast_category = stage_info["forecast_category"]
        opp.is_closed = stage_info["type"] in ("Closed Won", "Closed Lost")
        opp.is_won = stage_info["type"] == "Closed Won"

    def _compute_opportunity_fields(self, opp: Opportunity) -> None:
        """Recalculate expected_revenue."""
        if opp.amount is not None and opp.probability is not None:
            opp.expected_revenue = opp.amount * opp.probability / 100.0
        else:
            opp.expected_revenue = None

    def _check_circular_parent(self, account_id: str, parent_id: Optional[str],
                                visited: Optional[set] = None) -> None:
        """Check if setting parent_id on account_id would create a cycle."""
        if visited is None:
            visited = set()
        if account_id in visited:
            raise ValueError("CircularReference: This parent assignment would create a cycle")
        visited.add(account_id)
        if parent_id is None:
            return
        if parent_id == account_id:
            raise ValueError("CircularReference: Account cannot be its own parent")
        parent = self.config.accounts.get(parent_id)
        if not parent:
            raise ValueError("InvalidParentId: Parent account not found")
        if parent.parent_id:
            self._check_circular_parent(parent_id, parent.parent_id, visited)

    # =========================================================================
    # ACCOUNT TOOLS
    # =========================================================================

    @tool
    def create_account(self, name: str, type: str = "Prospect",
                       industry: Optional[str] = None,
                       annual_revenue: Optional[float] = None,
                       number_of_employees: Optional[int] = None,
                       billing_street: Optional[str] = None,
                       billing_city: Optional[str] = None,
                       billing_state: Optional[str] = None,
                       billing_postal_code: Optional[str] = None,
                       billing_country: Optional[str] = None,
                       phone: Optional[str] = None,
                       website: Optional[str] = None,
                       parent_id: Optional[str] = None,
                       owner_id: Optional[str] = None,
                       description: str = "") -> dict:
        """Creates a new Account.

        Args:
            name: Account name; case-insensitive unique.
            type: Account type picklist; default 'Prospect'.
            industry: Industry picklist value; nullable.
            annual_revenue: Annual revenue estimate; ≥0; nullable.
            number_of_employees: Employee count; ≥0; nullable.
            billing_street: Billing street address; max 255 chars; nullable.
            billing_city: Billing city; max 50 chars; nullable.
            billing_state: Billing state 2-char code; nullable.
            billing_postal_code: Billing postal code 5-10 chars; nullable.
            billing_country: ISO 3166-1 alpha-2 country code; nullable.
            phone: Primary phone 10-20 chars; nullable.
            website: Company website URL; max 255 chars; nullable.
            parent_id: FK to parent Account; nullable; must not create cycle.
            owner_id: FK to User; defaults to acting user if omitted.
            description: Account description; defaults to ''.

        Returns:
            Account object.
        """
        # Validate name uniqueness (case-insensitive)
        name_lower = name.lower().strip()
        if name_lower in self.config.name_to_account:
            raise ValueError(f"DuplicateName: Account '{name}' already exists")

        # Validate owner
        if owner_id is None:
            owner_id = self.config.acting_user_id
        self._get_user(owner_id)

        # Validate parent if provided
        if parent_id is not None:
            self._get_account(parent_id)

        # Create account
        aid = self._next_id("acc_")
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
            created_at=self._now()
        )

        # Check circular reference
        if parent_id is not None:
            self._check_circular_parent(aid, parent_id)

        self.config.accounts[aid] = acc
        self.config.name_to_account[name_lower] = aid
        return acc.model_dump()

    @tool
    def get_account(self, account_id: str) -> dict:
        """Retrieves a full Account object by its account_id.

        Args:
            account_id: Unique identifier of the Account.

        Returns:
            Account object.
        """
        acc = self._get_account(account_id)
        return acc.model_dump()

    @tool
    def update_account(self, account_id: str, name: Optional[str] = None,
                       type: Optional[str] = None,
                       industry: Optional[str] = None,
                       annual_revenue: Optional[float] = None,
                       number_of_employees: Optional[int] = None,
                       billing_street: Optional[str] = None,
                       billing_city: Optional[str] = None,
                       billing_state: Optional[str] = None,
                       billing_postal_code: Optional[str] = None,
                       billing_country: Optional[str] = None,
                       phone: Optional[str] = None,
                       website: Optional[str] = None,
                       parent_id: Optional[str] = None,
                       owner_id: Optional[str] = None,
                       description: Optional[str] = None) -> dict:
        """Updates mutable fields of an Account.

        Args:
            account_id: ID of the Account to update.
            name: New name if provided.
            type: New type picklist value.
            industry: New industry.
            annual_revenue: New annual revenue.
            number_of_employees: New employee count.
            billing_street: New billing street.
            billing_city: New billing city.
            billing_state: New billing state.
            billing_postal_code: New billing postal code.
            billing_country: New billing country.
            phone: New phone.
            website: New website.
            parent_id: New parent ID; nullable.
            owner_id: New owner ID.
            description: New description.

        Returns:
            Updated Account object.
        """
        acc = self._get_account(account_id)

        if name is not None and name.lower().strip() != acc.name.lower().strip():
            name_lower = name.lower().strip()
            # Check if another account already has this name
            existing = self.config.name_to_account.get(name_lower)
            if existing is not None and existing != account_id:
                raise ValueError(f"DuplicateName: Account '{name}' already exists")
            # Remove old name mapping
            del self.config.name_to_account[acc.name.lower().strip()]
            self.config.name_to_account[name_lower] = account_id
            acc.name = name

        if type is not None:
            acc.type = type
        if industry is not None:
            acc.industry = industry
        if annual_revenue is not None:
            acc.annual_revenue = annual_revenue
        if number_of_employees is not None:
            acc.number_of_employees = number_of_employees
        if billing_street is not None:
            acc.billing_street = billing_street
        if billing_city is not None:
            acc.billing_city = billing_city
        if billing_state is not None:
            acc.billing_state = billing_state
        if billing_postal_code is not None:
            acc.billing_postal_code = billing_postal_code
        if billing_country is not None:
            acc.billing_country = billing_country
        if phone is not None:
            acc.phone = phone
        if website is not None:
            acc.website = website
        if owner_id is not None:
            self._get_user(owner_id)
            acc.owner_id = owner_id
        if description is not None:
            acc.description = description

        if parent_id is not None:
            # Set parent first, then check cycle — if cycle detected, roll back
            old_parent = acc.parent_id
            acc.parent_id = parent_id
            try:
                self._check_circular_parent(account_id, parent_id)
            except ValueError:
                acc.parent_id = old_parent
                raise

        return acc.model_dump()

    @tool
    def delete_account(self, account_id: str) -> dict:
        """Soft-deletes an Account by setting is_active=false.

        Args:
            account_id: ID of the Account to soft-delete.

        Returns:
            Success confirmation.
        """
        acc = self._get_account(account_id)

        # Check for dependent records
        for c in self.config.contacts.values():
            if c.account_id == account_id and c.is_active:
                raise ValueError("AccountHasDependents: Account has active Contacts")
        for o in self.config.opportunities.values():
            if o.account_id == account_id:
                raise ValueError("AccountHasDependents: Account has Opportunities")
        for o in self.config.orders.values():
            if o.account_id == account_id:
                raise ValueError("AccountHasDependents: Account has Orders")

        acc.is_active = False
        return {"success": True, "account_id": account_id}

    @tool
    def list_accounts(self, page: int = 1, per_page: int = 20,
                      type: Optional[str] = None,
                      industry: Optional[str] = None,
                      parent_id: Optional[str] = None,
                      owner_id: Optional[str] = None) -> dict:
        """Returns a paginated list of Accounts filtered by optional parameters.

        Args:
            page: Page number (1-indexed); default 1.
            per_page: Records per page; default 20.
            type: Filter by Account type.
            industry: Filter by industry.
            parent_id: Filter by parent account ID.
            owner_id: Filter by owner ID.

        Returns:
            Paginated list of Account objects.
        """
        items = list(self.config.accounts.values())
        if type is not None:
            items = [a for a in items if a.type == type]
        if industry is not None:
            items = [a for a in items if a.industry == industry]
        if parent_id is not None:
            items = [a for a in items if a.parent_id == parent_id]
        if owner_id is not None:
            items = [a for a in items if a.owner_id == owner_id]
        items.sort(key=lambda a: a.account_id)
        return self._paginate([a.model_dump() for a in items], page, per_page)

    # =========================================================================
    # CONTACT TOOLS
    # =========================================================================

    @tool
    def create_contact(self, account_id: str, first_name: str, last_name: str,
                       email: Optional[str] = None, phone: Optional[str] = None,
                       title: Optional[str] = None, department: Optional[str] = None,
                       birthdate: Optional[str] = None,
                       lead_source: Optional[str] = None,
                       reports_to_id: Optional[str] = None,
                       owner_id: Optional[str] = None) -> dict:
        """Creates a new Contact under an Account.

        Args:
            account_id: FK to Account; must be active.
            first_name: Given name; 1-50 chars; required.
            last_name: Family name; 1-50 chars; required.
            email: Valid email; max 80 chars; nullable.
            phone: Phone 10-20 chars; nullable.
            title: Job title; 1-128 chars; nullable.
            department: Department; 1-100 chars; nullable.
            birthdate: ISO 8601 date; must be in past; nullable.
            lead_source: Lead source picklist; nullable.
            reports_to_id: FK to Contact (manager); nullable.
            owner_id: FK to User; defaults to acting user.

        Returns:
            Contact object.
        """
        acc = self._get_account(account_id)
        if not acc.is_active:
            raise ValueError("InvalidAccountId: Account is not active")

        if owner_id is None:
            owner_id = self.config.acting_user_id
        self._get_user(owner_id)

        if email is not None:
            if email in self.config.email_to_contact:
                raise ValueError(f"DuplicateEmail: Contact with email '{email}' already exists")

        if reports_to_id is not None:
            self._get_contact(reports_to_id)

        cid = self._next_id("con_")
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
            created_at=self._now()
        )
        self.config.contacts[cid] = contact
        if email is not None:
            self.config.email_to_contact[email] = cid
        return contact.model_dump()

    @tool
    def get_contact(self, contact_id: str) -> dict:
        """Retrieves a full Contact object by its contact_id.

        Args:
            contact_id: Unique identifier of the Contact.

        Returns:
            Contact object.
        """
        c = self._get_contact(contact_id)
        return c.model_dump()

    @tool
    def update_contact(self, contact_id: str, account_id: Optional[str] = None,
                       first_name: Optional[str] = None,
                       last_name: Optional[str] = None,
                       email: Optional[str] = None,
                       phone: Optional[str] = None,
                       title: Optional[str] = None,
                       department: Optional[str] = None,
                       birthdate: Optional[str] = None,
                       lead_source: Optional[str] = None,
                       reports_to_id: Optional[str] = None,
                       owner_id: Optional[str] = None) -> dict:
        """Updates mutable fields of a Contact.

        Args:
            contact_id: ID of the Contact to update.
            account_id: New account ID; must be active.
            first_name: New first name.
            last_name: New last name.
            email: New email.
            phone: New phone.
            title: New title.
            department: New department.
            birthdate: New birthdate.
            lead_source: New lead source.
            reports_to_id: New reports-to contact ID.
            owner_id: New owner ID.

        Returns:
            Updated Contact object.
        """
        c = self._get_contact(contact_id)

        if account_id is not None:
            acc = self._get_account(account_id)
            if not acc.is_active:
                raise ValueError("InvalidAccountId: Account is not active")
            c.account_id = account_id

        if first_name is not None:
            c.first_name = first_name
        if last_name is not None:
            c.last_name = last_name
        if email is not None:
            if email != c.email:
                # Remove old email mapping
                if c.email is not None and c.email in self.config.email_to_contact:
                    if self.config.email_to_contact[c.email] == contact_id:
                        del self.config.email_to_contact[c.email]
                # Check new email uniqueness
                if email in self.config.email_to_contact:
                    raise ValueError(f"DuplicateEmail: Contact with email '{email}' already exists")
                self.config.email_to_contact[email] = contact_id
            c.email = email
        if phone is not None:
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
        """Deletes (removes) a Contact.

        Args:
            contact_id: ID of the Contact to delete.

        Returns:
            Success confirmation.
        """
        c = self._get_contact(contact_id)
        # Remove from email lookup
        if c.email is not None and c.email in self.config.email_to_contact:
            if self.config.email_to_contact[c.email] == contact_id:
                del self.config.email_to_contact[c.email]
        del self.config.contacts[contact_id]
        return {"success": True, "contact_id": contact_id}

    @tool
    def list_contacts(self, page: int = 1, per_page: int = 20,
                      account_id: Optional[str] = None,
                      email: Optional[str] = None,
                      owner_id: Optional[str] = None) -> dict:
        """Returns a paginated list of Contacts filtered by optional parameters.

        Args:
            page: Page number (1-indexed); default 1.
            per_page: Records per page; default 20.
            account_id: Filter by account ID.
            email: Filter by email.
            owner_id: Filter by owner ID.

        Returns:
            Paginated list of Contact objects.
        """
        items = list(self.config.contacts.values())
        if account_id is not None:
            items = [c for c in items if c.account_id == account_id]
        if email is not None:
            items = [c for c in items if c.email == email]
        if owner_id is not None:
            items = [c for c in items if c.owner_id == owner_id]
        items.sort(key=lambda c: c.contact_id)
        return self._paginate([c.model_dump() for c in items], page, per_page)

    # =========================================================================
    # LEAD TOOLS
    # =========================================================================

    @tool
    def create_lead(self, last_name: str, company: str,
                    first_name: Optional[str] = None,
                    status: str = "Open-Not Contacted",
                    email: Optional[str] = None,
                    phone: Optional[str] = None,
                    title: Optional[str] = None,
                    industry: Optional[str] = None,
                    annual_revenue: Optional[float] = None,
                    lead_source: str = "Other",
                    rating: Optional[str] = None,
                    owner_id: Optional[str] = None,
                    description: str = "") -> dict:
        """Creates a new Lead.

        Args:
            last_name: Family name; 1-50 chars; required.
            company: Lead's company; 1-255 chars; required.
            first_name: Given name; 1-50 chars; nullable.
            status: Lead status; default 'Open-Not Contacted'.
            email: Valid email; max 80 chars; nullable.
            phone: Phone 10-20 chars; nullable.
            title: Job title; 1-128 chars; nullable.
            industry: Industry picklist; nullable.
            annual_revenue: Annual revenue; ≥0; nullable.
            lead_source: Lead source picklist; default 'Other'.
            rating: Rating: Hot, Warm, Cold; nullable.
            owner_id: FK to User; defaults to acting user.
            description: Max 32,000 chars; defaults to ''.

        Returns:
            Lead object.
        """
        if owner_id is None:
            owner_id = self.config.acting_user_id
        self._get_user(owner_id)

        if email is not None and email in self.config.email_to_lead:
            raise ValueError(f"DuplicateEmail: Lead with email '{email}' already exists")

        lid = self._next_id("lea_")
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
            created_at=self._now()
        )
        self.config.leads[lid] = lead
        if email is not None:
            self.config.email_to_lead[email] = lid
        return lead.model_dump()

    @tool
    def get_lead(self, lead_id: str) -> dict:
        """Retrieves a full Lead object by its lead_id.

        Args:
            lead_id: Unique identifier of the Lead.

        Returns:
            Lead object.
        """
        l = self._get_lead(lead_id)
        return l.model_dump()

    @tool
    def update_lead(self, lead_id: str,
                    first_name: Optional[str] = None,
                    last_name: Optional[str] = None,
                    company: Optional[str] = None,
                    status: Optional[str] = None,
                    email: Optional[str] = None,
                    phone: Optional[str] = None,
                    title: Optional[str] = None,
                    industry: Optional[str] = None,
                    annual_revenue: Optional[float] = None,
                    lead_source: Optional[str] = None,
                    rating: Optional[str] = None,
                    owner_id: Optional[str] = None,
                    description: Optional[str] = None) -> dict:
        """Updates mutable fields of a Lead.

        Args:
            lead_id: ID of the Lead to update.
            first_name: New first name.
            last_name: New last name.
            company: New company.
            status: New status; must follow allowed transitions.
            email: New email.
            phone: New phone.
            title: New title.
            industry: New industry.
            annual_revenue: New annual revenue.
            lead_source: New lead source.
            rating: New rating.
            owner_id: New owner ID.
            description: New description.

        Returns:
            Updated Lead object.
        """
        l = self._get_lead(lead_id)

        if l.is_converted:
            # Only limited fields can be updated on converted leads
            allowed = {"owner_id", "description"}
            changes = {k for k, v in locals().items()
                      if k in ("first_name", "last_name", "company", "status",
                               "email", "phone", "title", "industry",
                               "annual_revenue", "lead_source", "rating")
                      and v is not None}
            if changes - allowed:
                raise ValueError("LeadConvertedReadOnly: Converted lead fields cannot be modified")
            if owner_id is not None:
                self._get_user(owner_id)
                l.owner_id = owner_id
            if description is not None:
                l.description = description
            return l.model_dump()

        if status is not None:
            self._validate_lead_status_transition(l.status, status)
            l.status = status

        if first_name is not None:
            l.first_name = first_name
        if last_name is not None:
            l.last_name = last_name
        if company is not None:
            l.company = company
        if email is not None:
            if email != l.email:
                if l.email is not None and l.email in self.config.email_to_lead:
                    if self.config.email_to_lead[l.email] == lead_id:
                        del self.config.email_to_lead[l.email]
                if email in self.config.email_to_lead:
                    raise ValueError(f"DuplicateEmail: Lead with email '{email}' already exists")
                self.config.email_to_lead[email] = lead_id
            l.email = email
        if phone is not None:
            l.phone = phone
        if title is not None:
            l.title = title
        if industry is not None:
            l.industry = industry
        if annual_revenue is not None:
            l.annual_revenue = annual_revenue
        if lead_source is not None:
            l.lead_source = lead_source
        if rating is not None:
            l.rating = rating
        if owner_id is not None:
            self._get_user(owner_id)
            l.owner_id = owner_id
        if description is not None:
            l.description = description

        return l.model_dump()

    @tool
    def delete_lead(self, lead_id: str) -> dict:
        """Deletes a Lead.

        Args:
            lead_id: ID of the Lead to delete.

        Returns:
            Success confirmation.
        """
        l = self._get_lead(lead_id)
        if l.is_converted:
            raise ValueError("LeadAlreadyConverted: Cannot delete a converted Lead")
        if l.email is not None and l.email in self.config.email_to_lead:
            if self.config.email_to_lead[l.email] == lead_id:
                del self.config.email_to_lead[l.email]
        del self.config.leads[lead_id]
        return {"success": True, "lead_id": lead_id}

    @tool
    def list_leads(self, page: int = 1, per_page: int = 20,
                   status: Optional[str] = None,
                   lead_source: Optional[str] = None,
                   owner_id: Optional[str] = None,
                   is_converted: Optional[bool] = None) -> dict:
        """Returns a paginated list of Leads filtered by optional parameters.

        Args:
            page: Page number; default 1.
            per_page: Records per page; default 20.
            status: Filter by status.
            lead_source: Filter by lead source.
            owner_id: Filter by owner.
            is_converted: Filter by conversion status.

        Returns:
            Paginated list of Lead objects.
        """
        items = list(self.config.leads.values())
        if status is not None:
            items = [l for l in items if l.status == status]
        if lead_source is not None:
            items = [l for l in items if l.lead_source == lead_source]
        if owner_id is not None:
            items = [l for l in items if l.owner_id == owner_id]
        if is_converted is not None:
            items = [l for l in items if l.is_converted == is_converted]
        items.sort(key=lambda l: l.lead_id)
        return self._paginate([l.model_dump() for l in items], page, per_page)

    @tool
    def convert_lead(self, lead_id: str,
                     account_id: Optional[str] = None,
                     contact_id: Optional[str] = None,
                     create_opportunity: bool = True,
                     opportunity_name: Optional[str] = None,
                     opportunity_stage: Optional[str] = None,
                     opportunity_close_date: Optional[str] = None,
                     converted_status: str = "Closed-Converted") -> dict:
        """Atomically converts a Lead into Account, Contact, and optionally Opportunity.

        Args:
            lead_id: ID of the Lead to convert.
            account_id: Existing Account ID to reuse; optional.
            contact_id: Existing Contact ID to reuse; optional.
            create_opportunity: Whether to create an Opportunity; default true.
            opportunity_name: Custom Opportunity name; optional.
            opportunity_stage: Stage for new Opportunity; optional.
            opportunity_close_date: Close date for new Opportunity; optional.
            converted_status: Status to set on Lead after conversion.

        Returns:
            Dict with account_id, contact_id, opportunity_id (or null), lead_id, success.
        """
        l = self._get_lead(lead_id)
        if l.is_converted:
            raise ValueError("LeadAlreadyConverted: This Lead has already been converted")

        # Validate converted_status
        if converted_status != "Closed-Converted":
            raise ValueError(f"InvalidConvertedStatus: '{converted_status}' is not a valid converted status")

        # Save original state for rollback
        original_state = copy.deepcopy(self.config.model_dump())

        try:
            # 1. Handle Account
            new_account_id = account_id
            if new_account_id is None:
                # Create new Account from Lead
                aid = self._next_id("acc_")
                new_acc = Account(
                    account_id=aid,
                    name=l.company,
                    type="Prospect",
                    industry=l.industry,
                    annual_revenue=l.annual_revenue,
                    billing_street=None,
                    billing_city=None,
                    billing_state=None,
                    billing_postal_code=None,
                    billing_country=None,
                    phone=l.phone,
                    website=None,
                    parent_id=None,
                    owner_id=l.owner_id,
                    description="",
                    is_active=True,
                    created_at=self._now()
                )
                self.config.accounts[aid] = new_acc
                self.config.name_to_account[l.company.lower().strip()] = aid
                new_account_id = aid
            else:
                acc = self._get_account(new_account_id)
                if not acc.is_active:
                    raise ValueError("InvalidAccountId: Account is not active")

            # 2. Handle Contact
            new_contact_id = contact_id
            if new_contact_id is None:
                cid = self._next_id("con_")
                new_contact = Contact(
                    contact_id=cid,
                    account_id=new_account_id,
                    first_name=l.first_name or "",
                    last_name=l.last_name,
                    email=l.email,
                    phone=l.phone,
                    title=l.title,
                    department=None,
                    birthdate=None,
                    lead_source=l.lead_source,
                    reports_to_id=None,
                    owner_id=l.owner_id,
                    is_active=True,
                    created_at=self._now()
                )
                self.config.contacts[cid] = new_contact
                if l.email is not None:
                    self.config.email_to_contact[l.email] = cid
                new_contact_id = cid
            else:
                self._get_contact(new_contact_id)

            # 3. Handle Opportunity
            new_opportunity_id = None
            if create_opportunity:
                opp_name = opportunity_name or f"{l.company} - {l.last_name}"
                opp_stage = opportunity_stage or "Prospecting"
                opp_close = opportunity_close_date or (self._today_date())
                oid = self._next_id("opp_")
                stage_info = OPPORTUNITY_STAGE_MAP.get(opp_stage)
                if not stage_info:
                    raise ValueError(f"InvalidStageName: '{opp_stage}' is not a valid stage")
                new_opp = Opportunity(
                    opportunity_id=oid,
                    name=opp_name,
                    account_id=new_account_id,
                    stage_name=opp_stage,
                    close_date=opp_close,
                    amount=None,
                    probability=stage_info["probability"],
                    expected_revenue=None,
                    forecast_category=stage_info["forecast_category"],
                    lead_source=l.lead_source,
                    type="New Business",
                    next_step=None,
                    is_closed=stage_info["type"] in ("Closed Won", "Closed Lost"),
                    is_won=stage_info["type"] == "Closed Won",
                    owner_id=l.owner_id,
                    pricebook2_id=None,
                    synced_quote_id=None,
                    description="",
                    created_at=self._now()
                )
                self.config.opportunities[oid] = new_opp
                new_opportunity_id = oid

            # 4. Migrate CampaignMembers from Lead to Contact
            members_to_update = []
            for cm in list(self.config.campaign_members.values()):
                if cm.lead_id == lead_id:
                    members_to_update.append(cm.campaign_member_id)
            for cmid in members_to_update:
                cm = self.config.campaign_members[cmid]
                cm.lead_id = None
                cm.contact_id = new_contact_id

            # 5. Update Lead record
            l.is_converted = True
            l.status = converted_status
            l.converted_account_id = new_account_id
            l.converted_contact_id = new_contact_id
            l.converted_opportunity_id = new_opportunity_id
            l.converted_date = self._today_date()

        except Exception as e:
            # Rollback: restore original state
            self.config = DealFlowState(**original_state)
            raise e

        return {
            "success": True,
            "lead_id": lead_id,
            "account_id": new_account_id,
            "contact_id": new_contact_id,
            "opportunity_id": new_opportunity_id
        }

    # =========================================================================
    # OPPORTUNITY TOOLS
    # =========================================================================

    @tool
    def create_opportunity(self, name: str, close_date: str,
                           account_id: Optional[str] = None,
                           stage_name: str = "Prospecting",
                           amount: Optional[float] = None,
                           lead_source: Optional[str] = None,
                           type: str = "New Business",
                           next_step: Optional[str] = None,
                           owner_id: Optional[str] = None,
                           pricebook2_id: Optional[str] = None,
                           description: str = "") -> dict:
        """Creates a new Opportunity.

        Args:
            name: Opportunity name; 1-255 chars; required.
            close_date: ISO 8601 close date; required.
            account_id: FK to Account; nullable.
            stage_name: Stage in sales process; default 'Prospecting'.
            amount: Estimated deal amount; ≥0; nullable.
            lead_source: Lead source picklist; nullable.
            type: Opportunity type; default 'New Business'.
            next_step: Next action description; max 255 chars; nullable.
            owner_id: FK to User; defaults to acting user.
            pricebook2_id: FK to Pricebook2; nullable.
            description: Max 32,000 chars; defaults to ''.

        Returns:
            Opportunity object.
        """
        if owner_id is None:
            owner_id = self.config.acting_user_id
        self._get_user(owner_id)

        if account_id is not None:
            self._get_account(account_id)

        stage_info = OPPORTUNITY_STAGE_MAP.get(stage_name)
        if not stage_info:
            raise ValueError(f"InvalidStageName: '{stage_name}' is not a valid stage")

        # Validate close_date is not more than 90 days in the past
        current = datetime.fromisoformat(self._today_date())
        cutoff = (current - timedelta(days=90)).strftime("%Y-%m-%d")
        if close_date < cutoff:
            raise ValueError(
                "CloseDateTooFarInPast: Close date cannot be more than 90 days in the past"
            )

        oid = self._next_id("opp_")
        opp = Opportunity(
            opportunity_id=oid,
            name=name,
            account_id=account_id,
            stage_name=stage_name,
            close_date=close_date,
            amount=amount,
            probability=stage_info["probability"],
            expected_revenue=None,
            forecast_category=stage_info["forecast_category"],
            lead_source=lead_source,
            type=type,
            next_step=next_step,
            is_closed=stage_info["type"] in ("Closed Won", "Closed Lost"),
            is_won=stage_info["type"] == "Closed Won",
            owner_id=owner_id,
            pricebook2_id=pricebook2_id,
            synced_quote_id=None,
            description=description,
            created_at=self._now()
        )
        self._compute_opportunity_fields(opp)
        self.config.opportunities[oid] = opp
        return opp.model_dump()

    @tool
    def get_opportunity(self, opportunity_id: str) -> dict:
        """Retrieves a full Opportunity object with computed fields.

        Args:
            opportunity_id: Unique identifier of the Opportunity.

        Returns:
            Opportunity object.
        """
        opp = self._get_opportunity(opportunity_id)
        return opp.model_dump()

    @tool
    def update_opportunity(self, opportunity_id: str,
                           name: Optional[str] = None,
                           account_id: Optional[str] = None,
                           stage_name: Optional[str] = None,
                           close_date: Optional[str] = None,
                           amount: Optional[float] = None,
                           probability: Optional[float] = None,
                           lead_source: Optional[str] = None,
                           type: Optional[str] = None,
                           next_step: Optional[str] = None,
                           owner_id: Optional[str] = None,
                           pricebook2_id: Optional[str] = None,
                           description: Optional[str] = None) -> dict:
        """Updates mutable fields of an Opportunity.

        Args:
            opportunity_id: ID of the Opportunity to update.
            name: New name.
            account_id: New account ID.
            stage_name: New stage name.
            close_date: New close date; rejected if stage is Closed Won/Lost.
            amount: New amount.
            probability: Manual probability override 0-100.
            lead_source: New lead source.
            type: New type.
            next_step: New next step.
            owner_id: New owner ID.
            pricebook2_id: New pricebook ID.
            description: New description.

        Returns:
            Updated Opportunity object.
        """
        opp = self._get_opportunity(opportunity_id)

        # Check if locked
        self._check_record_locked("Opportunity", opportunity_id)

        if account_id is not None:
            self._get_account(account_id)
            opp.account_id = account_id

        # Capture terminal state BEFORE any mutation
        was_terminal_before = opp.is_won or opp.stage_name == "Closed Lost"

        # Handle stage change
        stage_changed = False
        if stage_name is not None and stage_name != opp.stage_name:
            stage_info = OPPORTUNITY_STAGE_MAP.get(stage_name)
            if not stage_info:
                raise ValueError(f"InvalidStageName: '{stage_name}' is not a valid stage")
            # Validate transitions (no leaving terminal stages)
            if opp.is_won or (opp.is_closed and opp.stage_name == "Closed Lost"):
                raise ValueError("InvalidStageTransition: Cannot transition from a terminal stage")
            opp.stage_name = stage_name
            opp.forecast_category = stage_info["forecast_category"]
            opp.is_closed = stage_info["type"] in ("Closed Won", "Closed Lost")
            opp.is_won = stage_info["type"] == "Closed Won"
            # Auto-set probability from stage unless overridden
            if probability is None:
                opp.probability = stage_info["probability"]
            stage_changed = True

        # Manual probability override
        if probability is not None:
            opp.probability = probability

        # Close date handling (uses pre-mutation terminal check)
        if close_date is not None:
            if was_terminal_before:
                raise ValueError("CloseDateFrozen: Close date is frozen for Closed Won/Lost opportunities")
            opp.close_date = close_date

        if name is not None:
            opp.name = name
        if amount is not None:
            opp.amount = amount
        if lead_source is not None:
            opp.lead_source = lead_source
        if type is not None:
            opp.type = type
        if next_step is not None:
            opp.next_step = next_step
        if owner_id is not None:
            self._get_user(owner_id)
            opp.owner_id = owner_id
        if pricebook2_id is not None:
            opp.pricebook2_id = pricebook2_id
        if description is not None:
            opp.description = description

        # Recompute expected_revenue
        self._compute_opportunity_fields(opp)

        return opp.model_dump()

    @tool
    def delete_opportunity(self, opportunity_id: str) -> dict:
        """Deletes an Opportunity.

        Args:
            opportunity_id: ID of the Opportunity to delete.

        Returns:
            Success confirmation.
        """
        opp = self._get_opportunity(opportunity_id)

        # Check for dependents
        for q in self.config.quotes.values():
            if q.opportunity_id == opportunity_id:
                raise ValueError("OpportunityHasDependents: Opportunity has Quotes")
        for o in self.config.orders.values():
            if o.opportunity_id == opportunity_id:
                raise ValueError("OpportunityHasDependents: Opportunity has Orders")

        # Check if locked
        self._check_record_locked("Opportunity", opportunity_id)

        # Clean up line items
        items_to_del = [oli_id for oli_id, oli in self.config.opportunity_line_items.items()
                       if oli.opportunity_id == opportunity_id]
        for oli_id in items_to_del:
            del self.config.opportunity_line_items[oli_id]

        del self.config.opportunities[opportunity_id]
        return {"success": True, "opportunity_id": opportunity_id}

    @tool
    def list_opportunities(self, page: int = 1, per_page: int = 20,
                           account_id: Optional[str] = None,
                           stage_name: Optional[str] = None,
                           owner_id: Optional[str] = None,
                           is_closed: Optional[bool] = None,
                           close_date_from: Optional[str] = None,
                           close_date_to: Optional[str] = None) -> dict:
        """Returns a paginated list of Opportunities filtered by optional parameters.

        Args:
            page: Page number; default 1.
            per_page: Records per page; default 20.
            account_id: Filter by account ID.
            stage_name: Filter by stage name.
            owner_id: Filter by owner.
            is_closed: Filter by closed status.
            close_date_from: Filter close date after or on this date.
            close_date_to: Filter close date on or before this date.

        Returns:
            Paginated list of Opportunity objects.
        """
        items = list(self.config.opportunities.values())
        if account_id is not None:
            items = [o for o in items if o.account_id == account_id]
        if stage_name is not None:
            items = [o for o in items if o.stage_name == stage_name]
        if owner_id is not None:
            items = [o for o in items if o.owner_id == owner_id]
        if is_closed is not None:
            items = [o for o in items if o.is_closed == is_closed]
        if close_date_from is not None:
            items = [o for o in items if o.close_date >= close_date_from]
        if close_date_to is not None:
            items = [o for o in items if o.close_date <= close_date_to]
        items.sort(key=lambda o: o.opportunity_id)
        return self._paginate([o.model_dump() for o in items], page, per_page)

    @tool
    def add_product_to_opportunity(self, opportunity_id: str,
                                    pricebook_entry_id: str,
                                    quantity: float,
                                    unit_price: Optional[float] = None,
                                    discount_percent: float = 0,
                                    description: str = "") -> dict:
        """Adds a product OpportunityLineItem to an Opportunity.

        Args:
            opportunity_id: ID of the Opportunity.
            pricebook_entry_id: FK to PricebookEntry; required.
            quantity: Number of units; >0; required.
            unit_price: Optional override of pricebook unit price.
            discount_percent: Discount percentage 0-100; defaults to 0.
            description: Line item description; max 255 chars; defaults to ''.

        Returns:
            OpportunityLineItem object.
        """
        opp = self._get_opportunity(opportunity_id)
        if opp.pricebook2_id is None:
            raise ValueError("OpportunityHasNoPricebook: Opportunity must have a pricebook2_id set")

        pbe = self._get_pricebook_entry(pricebook_entry_id)
        if pbe.pricebook2_id != opp.pricebook2_id:
            raise ValueError("PricebookMismatch: PricebookEntry must belong to the opportunity's pricebook")

        if quantity <= 0:
            raise ValueError("QuantityMustBePositive: Quantity must be > 0")

        if unit_price is None:
            unit_price = pbe.unit_price

        # Check discount rules
        self._check_discount(discount_percent, opportunity_id, "Opportunity")

        oli_id = self._next_id("oli_")
        total_price = quantity * unit_price
        oli = OpportunityLineItem(
            opportunity_line_item_id=oli_id,
            opportunity_id=opportunity_id,
            pricebook_entry_id=pricebook_entry_id,
            product2_id=pbe.product2_id,
            quantity=quantity,
            unit_price=unit_price,
            total_price=total_price,
            discount_percent=discount_percent,
            description=description
        )
        self.config.opportunity_line_items[oli_id] = oli
        return oli.model_dump()

    @tool
    def get_opportunity_products(self, opportunity_id: str) -> list:
        """Retrieves all OpportunityLineItem records for an Opportunity.

        Args:
            opportunity_id: ID of the Opportunity.

        Returns:
            List of OpportunityLineItem objects.
        """
        self._get_opportunity(opportunity_id)
        items = [oli.model_dump() for oli in self.config.opportunity_line_items.values()
                if oli.opportunity_id == opportunity_id]
        items.sort(key=lambda x: x["opportunity_line_item_id"])
        return items

    @tool
    def update_opportunity_product(self, opportunity_line_item_id: str,
                                    quantity: Optional[float] = None,
                                    unit_price: Optional[float] = None,
                                    discount_percent: Optional[float] = None,
                                    description: Optional[str] = None) -> dict:
        """Updates an OpportunityLineItem.

        Args:
            opportunity_line_item_id: ID of the line item to update.
            quantity: New quantity; >0.
            unit_price: New unit price; ≥0.
            discount_percent: New discount percent 0-100.
            description: New description.

        Returns:
            Updated OpportunityLineItem object.
        """
        if opportunity_line_item_id not in self.config.opportunity_line_items:
            raise ValueError("LineItemNotFound: OpportunityLineItem not found")
        oli = self.config.opportunity_line_items[opportunity_line_item_id]

        if quantity is not None:
            if quantity <= 0:
                raise ValueError("QuantityMustBePositive: Quantity must be > 0")
            oli.quantity = quantity
        if unit_price is not None:
            oli.unit_price = unit_price
        if discount_percent is not None:
            self._check_discount(discount_percent, oli.opportunity_id, "Opportunity")
            oli.discount_percent = discount_percent
        if description is not None:
            oli.description = description

        oli.total_price = oli.quantity * oli.unit_price
        return oli.model_dump()

    @tool
    def remove_opportunity_product(self, opportunity_line_item_id: str) -> dict:
        """Removes an OpportunityLineItem from the Opportunity.

        Args:
            opportunity_line_item_id: ID of the line item to remove.

        Returns:
            Success confirmation.
        """
        if opportunity_line_item_id not in self.config.opportunity_line_items:
            raise ValueError("LineItemNotFound: OpportunityLineItem not found")
        del self.config.opportunity_line_items[opportunity_line_item_id]
        return {"success": True, "opportunity_line_item_id": opportunity_line_item_id}

    @tool
    def compute_forecast(self, owner_id: str, period: str,
                          stage_filter: Optional[str] = None) -> dict:
        """Computes a forecast summary for a user for a given month period.

        Args:
            owner_id: User ID for whom to compute forecast.
            period: YYYY-MM format for the forecast month.
            stage_filter: Optional stage to filter opportunities.

        Returns:
            Dict with forecast metrics.
        """
        self._get_user(owner_id)
        # Parse period: YYYY-MM
        if not re.match(r"^\d{4}-\d{2}$", period):
            raise ValueError("InvalidPeriod: Period must be in YYYY-MM format")

        year, month = period.split("-")
        # Filter opportunities owned by this user with close_date in this month
        relevant = []
        for opp in self.config.opportunities.values():
            if opp.owner_id != owner_id:
                continue
            if not opp.close_date.startswith(period):
                continue
            if stage_filter is not None and opp.stage_name != stage_filter:
                continue
            relevant.append(opp)

        total_pipeline_amount = 0.0
        weighted_amount = 0.0
        commit_amount = 0.0
        closed_won_amount = 0.0
        closed_lost_count = 0

        for opp in relevant:
            amt = opp.amount or 0.0
            if not opp.is_closed:
                total_pipeline_amount += amt
                weighted_amount += amt * opp.probability / 100.0
                if opp.forecast_category == "Commit":
                    commit_amount += amt
            elif opp.is_won:
                closed_won_amount += amt
            else:
                closed_lost_count += 1

        return {
            "owner_id": owner_id,
            "period": period,
            "total_pipeline_amount": total_pipeline_amount,
            "weighted_amount": weighted_amount,
            "commit_amount": commit_amount,
            "closed_won_amount": closed_won_amount,
            "closed_lost_count": closed_lost_count
        }

    # =========================================================================
    # PRODUCT & PRICEBOOK TOOLS
    # =========================================================================

    @tool
    def create_product(self, name: str, product_code: str,
                       description: str = "",
                       is_active: bool = True,
                       family: Optional[str] = None,
                       standard_unit_price: Optional[float] = None) -> dict:
        """Creates a new Product2 and optionally its standard PricebookEntry.

        Args:
            name: Product name; 1-255 chars; required.
            product_code: Product code; 1-100 chars; required; must be unique.
            description: Product description; defaults to ''.
            is_active: Whether product is sellable; default true.
            family: Product family picklist; nullable.
            standard_unit_price: Unit price for the standard pricebook entry; optional.

        Returns:
            Product2 object.
        """
        # Validate unique product code
        if product_code in self.config.code_to_product:
            raise ValueError(f"DuplicateProductCode: Product code '{product_code}' already exists")

        pid = self._next_id("prd_")
        prod = Product2(
            product2_id=pid,
            name=name,
            product_code=product_code,
            description=description,
            is_active=is_active,
            family=family
        )
        self.config.products[pid] = prod
        self.config.code_to_product[product_code] = pid

        # Create standard pricebook entry if unit_price provided
        if standard_unit_price is not None:
            # Ensure standard pricebook exists
            if not self.config.standard_pricebook_id or \
               self.config.standard_pricebook_id not in self.config.pricebooks:
                # Create standard pricebook
                sbid = self._gen_id("pb_", self.config.next_id_counter)
                self.config.next_id_counter += 1
                self.config.pricebooks[sbid] = Pricebook2(
                    pricebook2_id=sbid,
                    name="Standard Price Book",
                    description="System-managed standard price book",
                    is_active=True,
                    is_standard=True
                )
                self.config.standard_pricebook_id = sbid

            pbeid = self._next_id("pbe_")
            pbe = PricebookEntry(
                pricebook_entry_id=pbeid,
                pricebook2_id=self.config.standard_pricebook_id,
                product2_id=pid,
                unit_price=standard_unit_price,
                is_active=True,
                use_standard_price=False
            )
            self.config.pricebook_entries[pbeid] = pbe

        return prod.model_dump()

    @tool
    def get_product(self, product2_id: str) -> dict:
        """Retrieves a full Product2 object by its product2_id.

        Args:
            product2_id: Unique identifier of the Product.

        Returns:
            Product2 object.
        """
        prod = self._get_product(product2_id)
        return prod.model_dump()

    @tool
    def update_product(self, product2_id: str,
                       name: Optional[str] = None,
                       product_code: Optional[str] = None,
                       description: Optional[str] = None,
                       is_active: Optional[bool] = None,
                       family: Optional[str] = None) -> dict:
        """Updates mutable fields of a Product2.

        Args:
            product2_id: ID of the Product to update.
            name: New name.
            product_code: New product code.
            description: New description.
            is_active: New active status.
            family: New family.

        Returns:
            Updated Product2 object.
        """
        prod = self._get_product(product2_id)

        if product_code is not None and product_code != prod.product_code:
            if product_code in self.config.code_to_product:
                raise ValueError(f"DuplicateProductCode: Product code '{product_code}' already exists")
            # Remove old code mapping
            del self.config.code_to_product[prod.product_code]
            self.config.code_to_product[product_code] = product2_id
            prod.product_code = product_code

        if name is not None:
            prod.name = name
        if description is not None:
            prod.description = description
        if is_active is not None:
            prod.is_active = is_active
        if family is not None:
            prod.family = family

        return prod.model_dump()

    @tool
    def list_products(self, page: int = 1, per_page: int = 20,
                      family: Optional[str] = None,
                      is_active: Optional[bool] = None) -> dict:
        """Returns a paginated list of Product2 objects.

        Args:
            page: Page number; default 1.
            per_page: Records per page; default 20.
            family: Filter by product family.
            is_active: Filter by active status.

        Returns:
            Paginated list of Product2 objects.
        """
        items = list(self.config.products.values())
        if family is not None:
            items = [p for p in items if p.family == family]
        if is_active is not None:
            items = [p for p in items if p.is_active == is_active]
        items.sort(key=lambda p: p.product2_id)
        return self._paginate([p.model_dump() for p in items], page, per_page)

    @tool
    def create_pricebook(self, name: str, description: str = "",
                         is_active: bool = True) -> dict:
        """Creates a new Pricebook2.

        Args:
            name: Pricebook name; 1-255 chars; required; must be unique.
            description: Description; defaults to ''.
            is_active: Whether active; default true.

        Returns:
            Pricebook2 object.
        """
        # Check uniqueness
        name_lower = name.lower().strip()
        for pb in self.config.pricebooks.values():
            if pb.name.lower().strip() == name_lower:
                raise ValueError(f"DuplicateName: Pricebook '{name}' already exists")

        # Cannot create a Standard Price Book manually
        if name_lower == "standard price book":
            raise ValueError("DuplicateName: Cannot create a pricebook named 'Standard Price Book'")

        pbid = self._next_id("pb_")
        pb = Pricebook2(
            pricebook2_id=pbid,
            name=name,
            description=description,
            is_active=is_active,
            is_standard=False
        )
        self.config.pricebooks[pbid] = pb
        return pb.model_dump()

    @tool
    def get_pricebook(self, pricebook2_id: str) -> dict:
        """Retrieves a Pricebook2 object with its entry count.

        Args:
            pricebook2_id: Unique identifier of the Pricebook.

        Returns:
            Pricebook2 object.
        """
        pb = self._get_pricebook(pricebook2_id)
        result = pb.model_dump()
        # Count active entries
        entry_count = sum(
            1 for e in self.config.pricebook_entries.values()
            if e.pricebook2_id == pricebook2_id and e.is_active
        )
        result["active_entry_count"] = entry_count
        return result

    @tool
    def add_pricebook_entry(self, pricebook2_id: str, product2_id: str,
                             unit_price: Optional[float] = None,
                             is_active: bool = True,
                             use_standard_price: bool = False) -> dict:
        """Adds a product to a pricebook with a unit price.

        Args:
            pricebook2_id: ID of the Pricebook.
            product2_id: ID of the Product.
            unit_price: Unit price; >0 (required unless use_standard_price=true).
            is_active: Whether entry is active; default true.
            use_standard_price: If true, unit_price is ignored and standard price used.

        Returns:
            PricebookEntry object.
        """
        pb = self._get_pricebook(pricebook2_id)
        prod = self._get_product(product2_id)

        if not prod.is_active:
            raise ValueError("ProductNotFound: Product is not active")

        # Check for duplicate entry
        for e in self.config.pricebook_entries.values():
            if e.pricebook2_id == pricebook2_id and e.product2_id == product2_id:
                raise ValueError("DuplicateEntry: Product already has an entry in this pricebook")

        # If not standard pricebook, check standard pricebook entry exists
        if not pb.is_standard:
            has_standard = False
            for e in self.config.pricebook_entries.values():
                pb_obj = self.config.pricebooks.get(e.pricebook2_id)
                if pb_obj and pb_obj.is_standard and e.product2_id == product2_id and e.is_active:
                    has_standard = True
                    break
            if not has_standard:
                raise ValueError(
                    "ProductNotInStandardPricebook: Product must have an active "
                    "standard pricebook entry before adding to custom pricebooks"
                )

        # Determine unit price
        if use_standard_price:
            # Find standard price
            std_price = None
            for e in self.config.pricebook_entries.values():
                pb_obj = self.config.pricebooks.get(e.pricebook2_id)
                if pb_obj and pb_obj.is_standard and e.product2_id == product2_id and e.is_active:
                    std_price = e.unit_price
                    break
            if std_price is None:
                raise ValueError("ProductNotInStandardPricebook: No active standard pricebook entry found")
            final_price = std_price
        else:
            if unit_price is None:
                raise ValueError("MissingUnitPrice: unit_price is required when not using standard price")
            final_price = unit_price

        pbeid = self._next_id("pbe_")
        pbe = PricebookEntry(
            pricebook_entry_id=pbeid,
            pricebook2_id=pricebook2_id,
            product2_id=product2_id,
            unit_price=final_price,
            is_active=is_active,
            use_standard_price=use_standard_price
        )
        self.config.pricebook_entries[pbeid] = pbe
        return pbe.model_dump()

    @tool
    def list_pricebook_entries(self, pricebook2_id: str,
                                product2_id: Optional[str] = None,
                                is_active: Optional[bool] = None) -> list:
        """Lists PricebookEntry records for a given pricebook.

        Args:
            pricebook2_id: ID of the Pricebook.
            product2_id: Filter by product.
            is_active: Filter by active status.

        Returns:
            List of PricebookEntry objects.
        """
        self._get_pricebook(pricebook2_id)
        items = [e for e in self.config.pricebook_entries.values()
                if e.pricebook2_id == pricebook2_id]
        if product2_id is not None:
            items = [e for e in items if e.product2_id == product2_id]
        if is_active is not None:
            items = [e for e in items if e.is_active == is_active]
        items.sort(key=lambda e: e.pricebook_entry_id)
        return [e.model_dump() for e in items]

    # =========================================================================
    # QUOTE TOOLS
    # =========================================================================

    @tool
    def create_quote(self, opportunity_id: str, name: str, pricebook2_id: str,
                     status: str = "Draft", description: str = "") -> dict:
        """Creates a new Quote linked to an Opportunity.

        Args:
            opportunity_id: FK to Opportunity; required.
            name: Quote name; 1-255 chars; required.
            pricebook2_id: FK to Pricebook2; required.
            status: Quote status; default 'Draft'.
            description: Quote notes; defaults to ''.

        Returns:
            Quote object.
        """
        opp = self._get_opportunity(opportunity_id)
        self._get_pricebook(pricebook2_id)

        # Copy billing address from the Opportunity's Account
        billing_street = None
        billing_city = None
        billing_state = None
        billing_postal_code = None
        billing_country = None
        if opp.account_id and opp.account_id in self.config.accounts:
            acc = self.config.accounts[opp.account_id]
            billing_street = acc.billing_street
            billing_city = acc.billing_city
            billing_state = acc.billing_state
            billing_postal_code = acc.billing_postal_code
            billing_country = acc.billing_country

        qid = self._next_id("qte_")
        quote = Quote(
            quote_id=qid,
            name=name,
            opportunity_id=opportunity_id,
            pricebook2_id=pricebook2_id,
            status=status,
            grand_total=0,
            discount_percent=0,
            billing_street=billing_street,
            billing_city=billing_city,
            billing_state=billing_state,
            billing_postal_code=billing_postal_code,
            billing_country=billing_country,
            description=description,
            created_at=self._now()
        )
        self.config.quotes[qid] = quote

        # Set synced_quote_id on opportunity if not already set
        if opp.synced_quote_id is None:
            opp.synced_quote_id = qid

        return quote.model_dump()

    @tool
    def get_quote(self, quote_id: str) -> dict:
        """Retrieves a full Quote object with computed grand_total.

        Args:
            quote_id: Unique identifier of the Quote.

        Returns:
            Quote object.
        """
        q = self._get_quote(quote_id)
        # Compute grand_total
        total = sum(
            qli.total_price for qli in self.config.quote_line_items.values()
            if qli.quote_id == quote_id
        )
        q.grand_total = total
        return q.model_dump()

    def _recompute_quote_total(self, quote_id: str) -> None:
        """Recalculate grand_total for a quote."""
        q = self.config.quotes.get(quote_id)
        if q:
            total = sum(
                qli.total_price for qli in self.config.quote_line_items.values()
                if qli.quote_id == quote_id
            )
            q.grand_total = total

    @tool
    def update_quote_status(self, quote_id: str, status: str,
                             description: Optional[str] = None) -> dict:
        """Updates the status of a Quote.

        Args:
            quote_id: ID of the Quote.
            status: New status value; required.
            description: Optional new description.

        Returns:
            Updated Quote object.
        """
        q = self._get_quote(quote_id)

        # Validate transition
        valid_transitions = {
            "Draft": ["In Review"],
            "In Review": ["Approved", "Rejected"],
            "Approved": ["Presented", "Rejected"],
            "Rejected": ["Draft"],
            "Presented": ["Ordered"],
            "Ordered": []
        }
        allowed = valid_transitions.get(q.status, [])
        if status not in allowed and status != q.status:
            raise ValueError(f"InvalidTransition: Cannot transition from '{q.status}' to '{status}'")

        # G30: Draft → In Review requires at least one line item
        if q.status == "Draft" and status == "In Review":
            has_items = any(qli.quote_id == quote_id for qli in self.config.quote_line_items.values())
            if not has_items:
                raise ValueError("InvalidTransition: Quote must have at least one line item to enter In Review")

        if status == "Ordered":
            # Check that the opportunity is Closed Won
            opp = self._get_opportunity(q.opportunity_id)
            if not opp.is_won:
                raise ValueError("OpportunityNotReady: Associated Opportunity must be Closed Won")

        q.status = status
        if description is not None:
            q.description = description

        return q.model_dump()

    @tool
    def add_quote_line_item(self, quote_id: str, pricebook_entry_id: str,
                             quantity: float,
                             unit_price: Optional[float] = None,
                             discount_percent: float = 0) -> dict:
        """Adds a line item to a Quote.

        Args:
            quote_id: ID of the Quote.
            pricebook_entry_id: FK to PricebookEntry; required.
            quantity: Number of units; >0; required.
            unit_price: Unit price; if not provided, uses pricebook entry unit_price.
            discount_percent: Discount percentage 0-100; defaults to 0.

        Returns:
            QuoteLineItem object.
        """
        q = self._get_quote(quote_id)
        pbe = self._get_pricebook_entry(pricebook_entry_id)

        if pbe.pricebook2_id != q.pricebook2_id:
            raise ValueError("PricebookMismatch: PricebookEntry must belong to the quote's pricebook")

        if quantity <= 0:
            raise ValueError("QuantityMustBePositive: Quantity must be > 0")

        if unit_price is None:
            unit_price = pbe.unit_price

        # Check discount rules
        self._check_discount(discount_percent, quote_id, "Quote")

        qli_id = self._next_id("qli_")
        total_price = quantity * unit_price
        qli = QuoteLineItem(
            quote_line_item_id=qli_id,
            quote_id=quote_id,
            pricebook_entry_id=pricebook_entry_id,
            product2_id=pbe.product2_id,
            quantity=quantity,
            unit_price=unit_price,
            total_price=total_price,
            discount_percent=discount_percent
        )
        self.config.quote_line_items[qli_id] = qli
        self._recompute_quote_total(quote_id)
        return qli.model_dump()

    @tool
    def list_quote_line_items(self, quote_id: str) -> list:
        """Retrieves all line items for a Quote.

        Args:
            quote_id: ID of the Quote.

        Returns:
            List of QuoteLineItem objects.
        """
        self._get_quote(quote_id)
        items = [qli.model_dump() for qli in self.config.quote_line_items.values()
                if qli.quote_id == quote_id]
        items.sort(key=lambda x: x["quote_line_item_id"])
        return items

    @tool
    def create_order_from_quote(self, quote_id: str) -> dict:
        """Creates an Order from an approved/ordered Quote.

        Args:
            quote_id: ID of the Quote to convert.

        Returns:
            Order object.
        """
        q = self._get_quote(quote_id)

        if q.status not in ("Presented", "Ordered"):
            raise ValueError("QuoteNotApproved: Quote must have status 'Presented' or 'Ordered'")

        opp = self._get_opportunity(q.opportunity_id)
        if not opp.is_won:
            raise ValueError("OpportunityNotClosedWon: Associated Opportunity must be Closed Won")

        # Check if order already exists for this quote
        for o in self.config.orders.values():
            if o.quote_id == quote_id:
                raise ValueError("QuoteAlreadyOrdered: An Order already exists for this Quote")

        # Get account from opportunity
        account_id = opp.account_id
        if account_id is None:
            raise ValueError("OpportunityNotReady: Opportunity must have an account")

        oid = self._next_id("ord_")
        order = Order(
            order_id=oid,
            account_id=account_id,
            opportunity_id=q.opportunity_id,
            quote_id=quote_id,
            status="Draft",
            effective_date=self._today_date(),
            total_amount=0,
            description="",
            activated_at=None,
            created_at=self._now()
        )
        self.config.orders[oid] = order

        # Create OrderItems from QuoteLineItems
        total_amount = 0
        for qli in self.config.quote_line_items.values():
            if qli.quote_id == quote_id:
                oit_id = self._next_id("oit_")
                oi = OrderItem(
                    order_item_id=oit_id,
                    order_id=oid,
                    product2_id=qli.product2_id,
                    quantity=qli.quantity,
                    unit_price=qli.unit_price,
                    total_price=qli.total_price,
                    description=""
                )
                self.config.order_items[oit_id] = oi
                total_amount += qli.total_price

        order.total_amount = total_amount

        # Update quote status to Ordered
        q.status = "Ordered"

        return order.model_dump()

    # =========================================================================
    # CAMPAIGN TOOLS
    # =========================================================================

    @tool
    def create_campaign(self, name: str, type: str = "Other",
                        status: str = "Planned",
                        start_date: Optional[str] = None,
                        end_date: Optional[str] = None,
                        budgeted_cost: Optional[float] = None,
                        actual_cost: Optional[float] = None,
                        expected_revenue: Optional[float] = None,
                        expected_response: Optional[float] = None,
                        owner_id: Optional[str] = None,
                        description: str = "") -> dict:
        """Creates a new Campaign.

        Args:
            name: Campaign name; 1-255 chars; required.
            type: Campaign type; default 'Other'.
            status: Campaign status; default 'Planned'.
            start_date: Start date ISO 8601; nullable.
            end_date: End date ISO 8601; must be after start; nullable.
            budgeted_cost: Planned cost; ≥0; nullable.
            actual_cost: Actual cost; ≥0; nullable.
            expected_revenue: Expected revenue; ≥0; nullable.
            expected_response: Expected response rate % 0-100; nullable.
            owner_id: FK to User; defaults to acting user.
            description: Description; defaults to ''.

        Returns:
            Campaign object.
        """
        if owner_id is None:
            owner_id = self.config.acting_user_id
        self._get_user(owner_id)

        cid = self._next_id("cmp_")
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
            created_at=self._now()
        )
        self.config.campaigns[cid] = camp
        return camp.model_dump()

    @tool
    def get_campaign(self, campaign_id: str) -> dict:
        """Retrieves a Campaign with computed rollup counts.

        Args:
            campaign_id: Unique identifier of the Campaign.

        Returns:
            Campaign object (including computed fields).
        """
        camp = self._get_campaign(campaign_id)
        result = camp.model_dump()
        # Compute rollups
        members = [m for m in self.config.campaign_members.values()
                   if m.campaign_id == campaign_id]
        result["number_of_members"] = len(members)
        result["number_of_responses"] = sum(1 for m in members if m.has_responded)
        return result

    @tool
    def update_campaign(self, campaign_id: str,
                        name: Optional[str] = None,
                        type: Optional[str] = None,
                        status: Optional[str] = None,
                        start_date: Optional[str] = None,
                        end_date: Optional[str] = None,
                        budgeted_cost: Optional[float] = None,
                        actual_cost: Optional[float] = None,
                        expected_revenue: Optional[float] = None,
                        expected_response: Optional[float] = None,
                        owner_id: Optional[str] = None,
                        description: Optional[str] = None) -> dict:
        """Updates mutable fields of a Campaign.

        Args:
            campaign_id: ID of the Campaign to update.
            name: New name.
            type: New type.
            status: New status.
            start_date: New start date.
            end_date: New end date.
            budgeted_cost: New budgeted cost.
            actual_cost: New actual cost.
            expected_revenue: New expected revenue.
            expected_response: New expected response.
            owner_id: New owner ID.
            description: New description.

        Returns:
            Updated Campaign object.
        """
        camp = self._get_campaign(campaign_id)

        if name is not None:
            camp.name = name
        if type is not None:
            camp.type = type
        if status is not None:
            camp.status = status
        if start_date is not None:
            camp.start_date = start_date
        if end_date is not None:
            camp.end_date = end_date
        if budgeted_cost is not None:
            camp.budgeted_cost = budgeted_cost
        if actual_cost is not None:
            camp.actual_cost = actual_cost
        if expected_revenue is not None:
            camp.expected_revenue = expected_revenue
        if expected_response is not None:
            camp.expected_response = expected_response
        if owner_id is not None:
            self._get_user(owner_id)
            camp.owner_id = owner_id
        if description is not None:
            camp.description = description

        return camp.model_dump()

    @tool
    def list_campaigns(self, page: int = 1, per_page: int = 20,
                       type: Optional[str] = None,
                       status: Optional[str] = None,
                       owner_id: Optional[str] = None) -> dict:
        """Returns a paginated list of Campaigns.

        Args:
            page: Page number; default 1.
            per_page: Records per page; default 20.
            type: Filter by campaign type.
            status: Filter by status.
            owner_id: Filter by owner.

        Returns:
            Paginated list.
        """
        items = list(self.config.campaigns.values())
        if type is not None:
            items = [c for c in items if c.type == type]
        if status is not None:
            items = [c for c in items if c.status == status]
        if owner_id is not None:
            items = [c for c in items if c.owner_id == owner_id]
        items.sort(key=lambda c: c.campaign_id)
        return self._paginate([c.model_dump() for c in items], page, per_page)

    @tool
    def add_campaign_member(self, campaign_id: str,
                             lead_id: Optional[str] = None,
                             contact_id: Optional[str] = None,
                             status: str = "Sent") -> dict:
        """Adds a Lead or Contact as a member of a Campaign.

        Args:
            campaign_id: ID of the Campaign; required.
            lead_id: ID of the Lead; mutually exclusive with contact_id; nullable.
            contact_id: ID of the Contact; mutually exclusive with lead_id; nullable.
            status: Member status; default 'Sent'.

        Returns:
            CampaignMember object.
        """
        camp = self._get_campaign(campaign_id)

        if (lead_id is None and contact_id is None) or (lead_id is not None and contact_id is not None):
            raise ValueError("BothProvided: Exactly one of lead_id or contact_id must be provided")

        if lead_id is not None:
            self._get_lead(lead_id)
            # Check uniqueness
            for m in self.config.campaign_members.values():
                if m.campaign_id == campaign_id and m.lead_id == lead_id:
                    raise ValueError("DuplicateMember: This Lead is already a member of this campaign")
        if contact_id is not None:
            self._get_contact(contact_id)
            for m in self.config.campaign_members.values():
                if m.campaign_id == campaign_id and m.contact_id == contact_id:
                    raise ValueError("DuplicateMember: This Contact is already a member of this campaign")

        cmid = self._next_id("cmb_")
        has_responded = LEAD_STATUS_HAS_RESPONDED_MAP.get(status, False)
        cm = CampaignMember(
            campaign_member_id=cmid,
            campaign_id=campaign_id,
            lead_id=lead_id,
            contact_id=contact_id,
            status=status,
            has_responded=has_responded,
            response_date=self._today_date() if has_responded else None,
            created_at=self._now()
        )
        self.config.campaign_members[cmid] = cm
        return cm.model_dump()

    @tool
    def update_campaign_member_status(self, campaign_member_id: str,
                                       status: str) -> dict:
        """Updates the status of a CampaignMember.

        Args:
            campaign_member_id: ID of the CampaignMember.
            status: New status; required.

        Returns:
            Updated CampaignMember object.
        """
        if campaign_member_id not in self.config.campaign_members:
            raise ValueError("MemberNotFound: CampaignMember not found")
        cm = self.config.campaign_members[campaign_member_id]

        new_has_responded = LEAD_STATUS_HAS_RESPONDED_MAP.get(status, False)
        if new_has_responded and not cm.has_responded:
            cm.has_responded = True
            cm.response_date = self._today_date()
        elif not new_has_responded:
            cm.has_responded = False

        cm.status = status
        return cm.model_dump()

    @tool
    def list_campaign_members(self, campaign_id: str,
                               status: Optional[str] = None,
                               has_responded: Optional[bool] = None) -> list:
        """Lists CampaignMembers for a given campaign.

        Args:
            campaign_id: ID of the Campaign; required.
            status: Filter by status.
            has_responded: Filter by response flag.

        Returns:
            List of CampaignMember objects.
        """
        self._get_campaign(campaign_id)
        items = [m for m in self.config.campaign_members.values()
                if m.campaign_id == campaign_id]
        if status is not None:
            items = [m for m in items if m.status == status]
        if has_responded is not None:
            items = [m for m in items if m.has_responded == has_responded]
        items.sort(key=lambda m: m.campaign_member_id)
        return [m.model_dump() for m in items]

    # =========================================================================
    # ACTIVITY TOOLS
    # =========================================================================

    @tool
    def create_task(self, subject: str,
                    status: str = "Not Started",
                    priority: str = "Normal",
                    who_id: Optional[str] = None,
                    what_id: Optional[str] = None,
                    activity_date: Optional[str] = None,
                    description: str = "",
                    owner_id: Optional[str] = None) -> dict:
        """Creates a new Task.

        Args:
            subject: Task subject; 1-255 chars; required.
            status: Task status; default 'Not Started'.
            priority: Task priority; default 'Normal'.
            who_id: FK to Lead or Contact; nullable.
            what_id: FK to Account, Opportunity, etc.; nullable.
            activity_date: Due date ISO 8601; nullable.
            description: Task details; defaults to ''.
            owner_id: FK to User; defaults to acting user.

        Returns:
            Task object.
        """
        if owner_id is None:
            owner_id = self.config.acting_user_id
        self._get_user(owner_id)

        # Validate who_id
        if who_id is not None:
            if who_id.startswith("lea_"):
                self._get_lead(who_id)
            elif who_id.startswith("con_"):
                self._get_contact(who_id)
            else:
                raise ValueError("InvalidWhoId: who_id must reference a Lead or Contact")

        # Validate what_id
        if what_id is not None:
            supported = ["acc_", "opp_", "qte_", "ord_", "cmp_"]
            if not any(what_id.startswith(p) for p in supported):
                raise ValueError("InvalidWhatId: what_id must reference a supported object type")

        tid = self._next_id("tsk_")
        is_closed = (status == "Completed")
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
            is_closed=is_closed,
            created_at=self._now()
        )
        self.config.tasks[tid] = task
        return task.model_dump()

    @tool
    def update_task(self, task_id: str,
                    subject: Optional[str] = None,
                    status: Optional[str] = None,
                    priority: Optional[str] = None,
                    who_id: Optional[str] = None,
                    what_id: Optional[str] = None,
                    activity_date: Optional[str] = None,
                    description: Optional[str] = None,
                    owner_id: Optional[str] = None) -> dict:
        """Updates mutable fields of a Task.

        Args:
            task_id: ID of the Task to update.
            subject: New subject.
            status: New status.
            priority: New priority.
            who_id: New who_id.
            what_id: New what_id.
            activity_date: New activity date.
            description: New description.
            owner_id: New owner ID.

        Returns:
            Updated Task object.
        """
        if task_id not in self.config.tasks:
            raise ValueError("TaskNotFound: Task not found")
        task = self.config.tasks[task_id]

        if subject is not None:
            task.subject = subject
        if status is not None:
            task.status = status
            task.is_closed = (status == "Completed")
        if priority is not None:
            task.priority = priority
        if who_id is not None:
            task.who_id = who_id
        if what_id is not None:
            task.what_id = what_id
        if activity_date is not None:
            task.activity_date = activity_date
        if description is not None:
            task.description = description
        if owner_id is not None:
            self._get_user(owner_id)
            task.owner_id = owner_id

        return task.model_dump()

    @tool
    def list_tasks(self, page: int = 1, per_page: int = 20,
                   who_id: Optional[str] = None,
                   what_id: Optional[str] = None,
                   status: Optional[str] = None,
                   owner_id: Optional[str] = None,
                   is_closed: Optional[bool] = None) -> dict:
        """Returns a paginated list of Tasks.

        Args:
            page: Page number; default 1.
            per_page: Records per page; default 20.
            who_id: Filter by who_id (Lead/Contact).
            what_id: Filter by what_id (Account/Opportunity).
            status: Filter by status.
            owner_id: Filter by owner.
            is_closed: Filter by closed status.

        Returns:
            Paginated list of Task objects.
        """
        items = list(self.config.tasks.values())
        if who_id is not None:
            items = [t for t in items if t.who_id == who_id]
        if what_id is not None:
            items = [t for t in items if t.what_id == what_id]
        if status is not None:
            items = [t for t in items if t.status == status]
        if owner_id is not None:
            items = [t for t in items if t.owner_id == owner_id]
        if is_closed is not None:
            items = [t for t in items if t.is_closed == is_closed]
        items.sort(key=lambda t: t.task_id)
        return self._paginate([t.model_dump() for t in items], page, per_page)

    # =========================================================================
    # APPROVAL TOOLS
    # =========================================================================

    @tool
    def submit_for_approval(self, target_object_type: str,
                             target_record_id: str,
                             comments: str = "",
                             approver_id: Optional[str] = None) -> dict:
        """Submits a record for approval.

        Args:
            target_object_type: Type of record (e.g., 'Opportunity'); required.
            target_record_id: ID of the record to submit; required.
            comments: Submission comments; defaults to ''.
            approver_id: Specific approver User ID; optional.

        Returns:
            ApprovalSubmission object.
        """
        # Validate target object exists
        if target_object_type == "Opportunity":
            self._get_opportunity(target_record_id)
        else:
            raise ValueError(f"ObjectTypeNotSupported: '{target_object_type}' is not approval-enabled")

        # Check if already submitted and pending
        for sub in self.config.approval_submissions.values():
            if (sub.target_object_type == target_object_type
                    and sub.target_record_id == target_record_id
                    and sub.status == "Pending"):
                raise ValueError("AlreadySubmitted: This record already has a pending approval submission")

        # Determine approver
        if approver_id is None:
            # Use record owner's manager or default queue
            if target_object_type == "Opportunity":
                opp = self.config.opportunities[target_record_id]
                owner = self.config.users.get(opp.owner_id)
                if owner and owner.manager_id:
                    approver_id = owner.manager_id
                else:
                    # Default to acting user as queue
                    approver_id = self.config.acting_user_id
        else:
            self._get_user(approver_id)

        aid = self._next_id("aps_")
        sub = ApprovalSubmission(
            approval_submission_id=aid,
            target_object_type=target_object_type,
            target_record_id=target_record_id,
            status="Pending",
            submitted_by_id=self.config.acting_user_id,
            approver_id=approver_id,
            comments=comments,
            is_locked=True,
            created_at=self._now()
        )
        self.config.approval_submissions[aid] = sub
        return sub.model_dump()

    @tool
    def approve_record(self, approval_submission_id: str,
                        comments: str = "") -> dict:
        """Approves a pending approval submission.

        Args:
            approval_submission_id: ID of the approval submission.
            comments: Approval comments; optional.

        Returns:
            Updated ApprovalSubmission object.
        """
        if approval_submission_id not in self.config.approval_submissions:
            raise ValueError("SubmissionNotFound: Approval submission not found")
        sub = self.config.approval_submissions[approval_submission_id]

        if sub.status != "Pending":
            raise ValueError("NotPending: Only pending submissions can be approved")

        sub.status = "Approved"
        sub.comments = comments
        sub.is_locked = False  # Unlock the target record

        return sub.model_dump()

    @tool
    def reject_record(self, approval_submission_id: str,
                       comments: str = "") -> dict:
        """Rejects a pending approval submission.

        Args:
            approval_submission_id: ID of the approval submission.
            comments: Rejection comments; optional.

        Returns:
            Updated ApprovalSubmission object.
        """
        if approval_submission_id not in self.config.approval_submissions:
            raise ValueError("SubmissionNotFound: Approval submission not found")
        sub = self.config.approval_submissions[approval_submission_id]

        if sub.status != "Pending":
            raise ValueError("NotPending: Only pending submissions can be rejected")

        sub.status = "Rejected"
        sub.comments = comments
        sub.is_locked = False  # Unlock the target record

        return sub.model_dump()

    @tool
    def recall_approval(self, approval_submission_id: str,
                         comments: str = "") -> dict:
        """Recalls a pending approval submission.

        Args:
            approval_submission_id: ID of the approval submission.
            comments: Recall comments; optional.

        Returns:
            Updated ApprovalSubmission object.
        """
        if approval_submission_id not in self.config.approval_submissions:
            raise ValueError("SubmissionNotFound: Approval submission not found")
        sub = self.config.approval_submissions[approval_submission_id]

        if sub.status != "Pending":
            raise ValueError("NotPending: Only pending submissions can be recalled")

        # Only the submitter can recall
        if sub.submitted_by_id != self.config.acting_user_id:
            raise ValueError("NotSubmitter: Only the submitter can recall this approval")

        sub.status = "Recalled"
        sub.comments = comments
        sub.is_locked = False  # Unlock the target record

        return sub.model_dump()

    @tool
    def get_order(self, order_id: str) -> dict:
        """Retrieves a full Order object by its order_id.

        Args:
            order_id: Unique identifier of the Order.

        Returns:
            Order object.
        """
        if order_id not in self.config.orders:
            raise ValueError(f"OrderNotFound: Order '{order_id}' not found")
        return self.config.orders[order_id].model_dump()

    @tool
    def list_orders(self, page: int = 1, per_page: int = 20,
                    account_id: Optional[str] = None,
                    status: Optional[str] = None,
                    opportunity_id: Optional[str] = None) -> dict:
        """Returns a paginated list of Orders filtered by optional parameters.

        Args:
            page: Page number (1-indexed); default 1.
            per_page: Records per page; default 20.
            account_id: Filter by account ID.
            status: Filter by order status.
            opportunity_id: Filter by opportunity ID.

        Returns:
            Paginated list of Order objects.
        """
        items = list(self.config.orders.values())
        if account_id is not None:
            items = [o for o in items if o.account_id == account_id]
        if status is not None:
            items = [o for o in items if o.status == status]
        if opportunity_id is not None:
            items = [o for o in items if o.opportunity_id == opportunity_id]
        items.sort(key=lambda o: o.order_id)
        return self._paginate([o.model_dump() for o in items], page, per_page)

    @tool
    def get_order_items(self, order_id: str) -> list:
        """Retrieves all OrderItem records for an Order.

        Args:
            order_id: ID of the Order.

        Returns:
            List of OrderItem objects.
        """
        if order_id not in self.config.orders:
            raise ValueError(f"OrderNotFound: Order '{order_id}' not found")
        items = [oi.model_dump() for oi in self.config.order_items.values()
                if oi.order_id == order_id]
        items.sort(key=lambda x: x["order_item_id"])
        return items

    @tool
    def get_pricebook_entry(self, pricebook_entry_id: str) -> dict:
        """Retrieves a full PricebookEntry object by its pricebook_entry_id.

        Args:
            pricebook_entry_id: Unique identifier of the PricebookEntry.

        Returns:
            PricebookEntry object.
        """
        pbe = self._get_pricebook_entry(pricebook_entry_id)
        return pbe.model_dump()

    @tool
    def get_approval_submission(self, approval_submission_id: str) -> dict:
        """Retrieves a full ApprovalSubmission object.

        Args:
            approval_submission_id: Unique identifier of the approval submission.

        Returns:
            ApprovalSubmission object.
        """
        if approval_submission_id not in self.config.approval_submissions:
            raise ValueError("SubmissionNotFound: Approval submission not found")
        sub = self.config.approval_submissions[approval_submission_id]
        return sub.model_dump()


TOOL_CLASS = DealFlow
