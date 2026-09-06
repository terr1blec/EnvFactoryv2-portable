"""SampleDesk — PR sample-request and outreach tracking environment.

A product-review creator researches brands and PR contacts, composes and sends
pitch emails, tracks each request through the outreach lifecycle, confirms
shipments, receives samples, publishes reviews, and earns Earned Media Value
within a 30-day campaign.

The module exposes a Pydantic v2 state schema (``SampleDeskScenario``) and an
environment class (``SampleDesk``) that is loadable with an empty config dict.
"""

from __future__ import annotations

import random
import re
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------- #
# Reference data / constants
# --------------------------------------------------------------------------- #

AGENT_EMAIL = "reviewer@samplechannel.com"
DEFAULT_SHIPPING_FEE = 12.50
PRODUCTION_COST = 40.0
REVIEW_BASE_REACH = 20000
CONTENT_EFFORT = 0.8
DEFECT_PENALTY = 0.35
DEADLINE_PENALTY = 5.0

CATEGORIES = [
    "Skincare", "Beauty", "Coffee & Tea", "Outdoor Gear", "Consumer Electronics",
    "Snacks & Food", "Home Fragrance", "Fitness", "Supplements", "Apparel",
    "Home Goods", "Pet Care",
]

SPAM_WORDS = [
    "free", "urgent", "100%", "guarantee", "act now", "limited time",
    "winner", "cash", "no cost", "double your", "risk-free", "click here", "!!!",
]

PERSONALIZATION_TOKENS = [
    "{{first_name}}", "{{last_name}}", "{{role}}", "{{brand_name}}",
    "{{product_name}}", "{{category}}", "{{city}}", "{{country}}", "{{greeting}}",
]

PLATFORM_MULTIPLIERS = {"blog": 8.0, "youtube": 12.0, "instagram": 6.0, "tiktok": 10.0}

# Email statuses that count as "sent" for analytics / funnel purposes.
SENT_STATUSES = {
    "sent", "delivered", "opened", "clicked", "replied", "bounced",
    "dropped", "spamreport", "issue", "unsubscribed", "unknown",
}

# Terminal-ish statuses for duplicate-request checks.
TERMINAL_REQUEST_STATUSES = {"declined", "expired", "withdrawn", "review_published", "lost_in_transit"}

# Statuses where a request can no longer be followed up / replied to.
RESOLVED_REQUEST_STATUSES = TERMINAL_REQUEST_STATUSES | {
    "approved", "replied_positive", "replied_negative", "sample_shipped",
    "sample_received",
}

OPEN_REQUEST_STATUSES = {"draft", "sent", "awaiting_reply", "paused"}

CTA_PHRASES = [
    "let me know", "would love", "hope to hear", "please reply", "get back to me",
    "look forward", "click here", "sign up", "check it out", "reach out", "feel free to",
]

SIGNATURE_PHRASES = ["best", "sincerely", "regards", "thanks", "thank you", "cheers", "warmly"]


# --------------------------------------------------------------------------- #
# Reference seed data (brands / contacts / products)
# --------------------------------------------------------------------------- #

REFERENCE_BRANDS = {
    "brd_001": {"brand_id": "brd_001", "name": "Lumina Skincare", "category": "Skincare",
                "website": "https://luminaskincare.com", "sample_policy": "reviews_only",
                "min_followers": 0, "covers_shipping": False, "response_speed": 2, "is_active": True},
    "brd_002": {"brand_id": "brd_002", "name": "BrewWorks Coffee", "category": "Coffee & Tea",
                "website": "https://brewworks.coffee", "sample_policy": "gifting_open",
                "min_followers": 0, "covers_shipping": True, "response_speed": 1, "is_active": True},
    "brd_003": {"brand_id": "brd_003", "name": "NorthPeak Outdoor", "category": "Outdoor Gear",
                "website": "https://northpeak.com", "sample_policy": "influencer_threshold",
                "min_followers": 10000, "covers_shipping": False, "response_speed": 4, "is_active": True},
    "brd_004": {"brand_id": "brd_004", "name": "PixelGadget", "category": "Consumer Electronics",
                "website": "https://pixelgadget.com", "sample_policy": "paid_partnerships_only",
                "min_followers": 25000, "covers_shipping": False, "response_speed": 3, "is_active": True},
    "brd_005": {"brand_id": "brd_005", "name": "TerraBites Snacks", "category": "Snacks & Food",
                "website": "https://terrabites.com", "sample_policy": "gifting_open",
                "min_followers": 0, "covers_shipping": True, "response_speed": 2, "is_active": True},
    "brd_006": {"brand_id": "brd_006", "name": "Solace Candles", "category": "Home Fragrance",
                "website": "https://solacecandles.com", "sample_policy": "reviews_only",
                "min_followers": 0, "covers_shipping": False, "response_speed": 5, "is_active": True},
    "brd_007": {"brand_id": "brd_007", "name": "Kinetik Fitness", "category": "Fitness",
                "website": "https://kinetikfitness.com", "sample_policy": "influencer_threshold",
                "min_followers": 5000, "covers_shipping": False, "response_speed": 3, "is_active": True},
    "brd_008": {"brand_id": "brd_008", "name": "Verde Botanicals", "category": "Beauty",
                "website": "https://verdebotanicals.com", "sample_policy": "gifting_open",
                "min_followers": 0, "covers_shipping": True, "response_speed": 1, "is_active": True},
    "brd_009": {"brand_id": "brd_009", "name": "ArcLight Audio", "category": "Consumer Electronics",
                "website": "https://arclightaudio.com", "sample_policy": "paid_partnerships_only",
                "min_followers": 50000, "covers_shipping": False, "response_speed": 4, "is_active": True},
    "brd_010": {"brand_id": "brd_010", "name": "DailyDose Vitamins", "category": "Supplements",
                "website": "https://dailydose.vitamins", "sample_policy": "reviews_only",
                "min_followers": 0, "covers_shipping": False, "response_speed": 2, "is_active": True},
}

REFERENCE_CONTACTS = {
    "con_001": {"contact_id": "con_001", "brand_id": "brd_001", "first_name": "Maya",
                "last_name": "Chen", "email": "maya@luminaskincare.com", "title": "PR Manager",
                "city": "New York", "country": "US", "categories": ["Skincare", "Beauty"],
                "email_quality_score": "high", "response_probability": 0.65,
                "personalization_sensitivity": 0.8,
                "notes": "Prefers personalized pitches that mention the product.", "last_pitched_at": None},
    "con_002": {"contact_id": "con_002", "brand_id": "brd_001", "first_name": "Dan",
                "last_name": "Okafor", "email": "dan@luminaskincare.com", "title": "Communications Lead",
                "city": "Los Angeles", "country": "US", "categories": ["Skincare"],
                "email_quality_score": "high", "response_probability": 0.30,
                "personalization_sensitivity": 0.4, "notes": "", "last_pitched_at": None},
    "con_003": {"contact_id": "con_003", "brand_id": "brd_002", "first_name": "Lena",
                "last_name": "Fischer", "email": "lena@brewworks.coffee", "title": "Founder & PR",
                "city": "Seattle", "country": "US", "categories": ["Coffee & Tea"],
                "email_quality_score": "high", "response_probability": 0.70,
                "personalization_sensitivity": 0.9,
                "notes": "Responds best to quick, friendly pitches.", "last_pitched_at": None},
    "con_004": {"contact_id": "con_004", "brand_id": "brd_003", "first_name": "Tom",
                "last_name": "Reyes", "email": "tom@northpeak.com", "title": "Brand Partnerships",
                "city": "Denver", "country": "US", "categories": ["Outdoor Gear"],
                "email_quality_score": "medium", "response_probability": 0.35,
                "personalization_sensitivity": 0.6, "notes": "", "last_pitched_at": None},
    "con_005": {"contact_id": "con_005", "brand_id": "brd_004", "first_name": "Priya",
                "last_name": "Nair", "email": "priya@pixelgadget.com", "title": "PR Specialist",
                "city": "San Francisco", "country": "US", "categories": ["Consumer Electronics"],
                "email_quality_score": "high", "response_probability": 0.40,
                "personalization_sensitivity": 0.7, "notes": "", "last_pitched_at": None},
    "con_006": {"contact_id": "con_006", "brand_id": "brd_005", "first_name": "Sam",
                "last_name": "Whitfield", "email": "sam@terrabites.com", "title": "Marketing & PR",
                "city": "Austin", "country": "US", "categories": ["Snacks & Food"],
                "email_quality_score": "high", "response_probability": 0.55,
                "personalization_sensitivity": 0.5,
                "notes": "Loves snack collaborations; mention the flavor.", "last_pitched_at": None},
    "con_007": {"contact_id": "con_007", "brand_id": "brd_006", "first_name": "Grace",
                "last_name": "Liu", "email": "grace@solacecandles.com", "title": "Owner",
                "city": "Portland", "country": "US", "categories": ["Home Fragrance"],
                "email_quality_score": "low", "response_probability": 0.25,
                "personalization_sensitivity": 0.3, "notes": "", "last_pitched_at": None},
    "con_008": {"contact_id": "con_008", "brand_id": "brd_007", "first_name": "Aisha",
                "last_name": "Rahman", "email": "aisha@kinetikfitness.com", "title": "PR Manager",
                "city": "Chicago", "country": "US", "categories": ["Fitness"],
                "email_quality_score": "high", "response_probability": 0.45,
                "personalization_sensitivity": 0.6, "notes": "", "last_pitched_at": None},
    "con_009": {"contact_id": "con_009", "brand_id": "brd_008", "first_name": "Marco",
                "last_name": "Silva", "email": "marco@verdebotanicals.com", "title": "Influencer Relations",
                "city": "Miami", "country": "US", "categories": ["Beauty"],
                "email_quality_score": "high", "response_probability": 0.60,
                "personalization_sensitivity": 0.8,
                "notes": "Strong interest in clean beauty products.", "last_pitched_at": None},
    "con_010": {"contact_id": "con_010", "brand_id": "brd_009", "first_name": "Julia",
                "last_name": "Kwan", "email": "julia@arclightaudio.com", "title": "Head of Comms",
                "city": "Toronto", "country": "CA", "categories": ["Consumer Electronics"],
                "email_quality_score": "high", "response_probability": 0.20,
                "personalization_sensitivity": 0.5, "notes": "", "last_pitched_at": None},
    "con_011": {"contact_id": "con_011", "brand_id": "brd_010", "first_name": "Nate",
                "last_name": "Brooks", "email": "nate@dailydose.vitamins", "title": "PR Coordinator",
                "city": "Boulder", "country": "US", "categories": ["Supplements"],
                "email_quality_score": "medium", "response_probability": 0.50,
                "personalization_sensitivity": 0.7, "notes": "", "last_pitched_at": None},
    "con_012": {"contact_id": "con_012", "brand_id": "brd_002", "first_name": "Erin",
                "last_name": "Hall", "email": "erin@brewworks.coffee", "title": "Media Contact",
                "city": "Seattle", "country": "US", "categories": ["Coffee & Tea"],
                "email_quality_score": "medium", "response_probability": 0.15,
                "personalization_sensitivity": 0.2, "notes": "", "last_pitched_at": None},
}

REFERENCE_PRODUCTS = {
    "prd_001": {"product_id": "prd_001", "brand_id": "brd_001", "name": "Lumina Glow Serum",
                "category": "Skincare", "retail_price": 48.0, "emv_base": 8.0,
                "release_date": None, "sample_stock": 20, "is_active": True},
    "prd_002": {"product_id": "prd_002", "brand_id": "brd_001", "name": "Lumina Night Cream",
                "category": "Skincare", "retail_price": 62.0, "emv_base": 10.0,
                "release_date": None, "sample_stock": 12, "is_active": True},
    "prd_003": {"product_id": "prd_003", "brand_id": "brd_002", "name": "Single-Origin Roast Box",
                "category": "Coffee & Tea", "retail_price": 29.0, "emv_base": 6.0,
                "release_date": None, "sample_stock": 25, "is_active": True},
    "prd_004": {"product_id": "prd_004", "brand_id": "brd_002", "name": "Pour-Over Starter Kit",
                "category": "Coffee & Tea", "retail_price": 55.0, "emv_base": 9.0,
                "release_date": None, "sample_stock": 8, "is_active": True},
    "prd_005": {"product_id": "prd_005", "brand_id": "brd_003", "name": "Summit 3-Season Tent",
                "category": "Outdoor Gear", "retail_price": 349.0, "emv_base": 14.0,
                "release_date": None, "sample_stock": 5, "is_active": True},
    "prd_006": {"product_id": "prd_006", "brand_id": "brd_003", "name": "TrailStride Hiking Boots",
                "category": "Outdoor Gear", "retail_price": 149.0, "emv_base": 9.0,
                "release_date": None, "sample_stock": 10, "is_active": True},
    "prd_007": {"product_id": "prd_007", "brand_id": "brd_004", "name": "PixelGadget Smart Watch",
                "category": "Consumer Electronics", "retail_price": 199.0, "emv_base": 12.0,
                "release_date": None, "sample_stock": 6, "is_active": True},
    "prd_008": {"product_id": "prd_008", "brand_id": "brd_004", "name": "PixelGadget Earbuds Pro",
                "category": "Consumer Electronics", "retail_price": 129.0, "emv_base": 8.0,
                "release_date": None, "sample_stock": 10, "is_active": True},
    "prd_009": {"product_id": "prd_009", "brand_id": "brd_005", "name": "Chili-Mango Snack Packs",
                "category": "Snacks & Food", "retail_price": 12.0, "emv_base": 4.0,
                "release_date": None, "sample_stock": 30, "is_active": True},
    "prd_010": {"product_id": "prd_010", "brand_id": "brd_006", "name": "Cedar & Sage Candle",
                "category": "Home Fragrance", "retail_price": 32.0, "emv_base": 5.0,
                "release_date": None, "sample_stock": 15, "is_active": True},
    "prd_011": {"product_id": "prd_011", "brand_id": "brd_007", "name": "Kinetik Resistance Bands",
                "category": "Fitness", "retail_price": 39.0, "emv_base": 5.0,
                "release_date": None, "sample_stock": 18, "is_active": True},
    "prd_012": {"product_id": "prd_012", "brand_id": "brd_007", "name": "Kinetik Yoga Mat Pro",
                "category": "Fitness", "retail_price": 79.0, "emv_base": 7.0,
                "release_date": None, "sample_stock": 9, "is_active": True},
    "prd_013": {"product_id": "prd_013", "brand_id": "brd_008", "name": "Verde Botanical Facial Oil",
                "category": "Beauty", "retail_price": 44.0, "emv_base": 7.0,
                "release_date": None, "sample_stock": 14, "is_active": True},
    "prd_014": {"product_id": "prd_014", "brand_id": "brd_009", "name": "ArcLight Noise-Cancel Headphones",
                "category": "Consumer Electronics", "retail_price": 299.0, "emv_base": 15.0,
                "release_date": None, "sample_stock": 4, "is_active": True},
    "prd_015": {"product_id": "prd_015", "brand_id": "brd_010", "name": "DailyDose Multivitamin",
                "category": "Supplements", "retail_price": 24.0, "emv_base": 5.0,
                "release_date": None, "sample_stock": 22, "is_active": True},
    "prd_016": {"product_id": "prd_016", "brand_id": "brd_010", "name": "DailyDose Sleep Gummies",
                "category": "Supplements", "retail_price": 19.0, "emv_base": 4.0,
                "release_date": None, "sample_stock": 18, "is_active": True},
}


# --------------------------------------------------------------------------- #
# Database schema
# --------------------------------------------------------------------------- #

class Campaign(BaseModel):
    """A 30-day sample-request campaign with goals, budget, and reputation."""

    campaign_id: str = Field(..., description="Unique identifier, prefix cmp_, immutable.")
    name: str = Field(..., description="Internal campaign name, 1-255 characters.")
    status: str = Field(default="planned", description="Lifecycle state: planned/active/completed/aborted.")
    start_date: str = Field(..., description="ISO 8601 start date, day 1.")
    end_date: str = Field(..., description="ISO 8601 deadline; reviews after this do not count toward goals.")
    goal_reviews: int = Field(default=4, ge=1, description="Required published reviews by end_date.")
    goal_emv: float = Field(default=30000.0, ge=0, description="Required total Earned Media Value.")
    budget: float = Field(default=600.0, gt=0, description="Total spend cap in USD.")
    budget_spent: float = Field(default=0.0, ge=0, description="Sum of shipping fees paid and production costs.")
    reputation: float = Field(default=80.0, ge=0, le=100, description="Sender reputation 0-100.")
    total_emv: float = Field(default=0.0, ge=0, description="Sum of published content EMV.")


class Brand(BaseModel):
    """A brand in the PR sample catalog."""

    brand_id: str = Field(..., description="Unique identifier, prefix brd_, immutable.")
    name: str = Field(..., description="Brand name, unique.")
    category: str = Field(..., description="Industry segment from the Category table.")
    website: Optional[str] = Field(default=None, description="Public URL.")
    sample_policy: str = Field(..., description="SamplePolicy: reviews_only/gifting_open/influencer_threshold/paid_partnerships_only.")
    min_followers: int = Field(default=0, ge=0, description="Hidden minimum audience size required.")
    covers_shipping: bool = Field(default=False, description="Hidden flag; if true brand pays shipping.")
    response_speed: int = Field(default=2, ge=1, le=5, description="Hidden median reply latency in days.")
    is_active: bool = Field(default=True, description="Whether the brand accepts sample requests.")


class Contact(BaseModel):
    """A PR/communications contact at a brand."""

    contact_id: str = Field(..., description="Unique identifier, prefix con_, immutable.")
    brand_id: str = Field(..., description="Foreign key to the employing Brand.")
    first_name: str = Field(..., description="First name, usable in {{first_name}} token.")
    last_name: str = Field(..., description="Last name, usable in {{last_name}} token.")
    email: str = Field(..., description="Valid PR contact email address.")
    title: str = Field(..., description="Role at the brand.")
    city: str = Field(default="", description="Contact city, usable in tokens.")
    country: str = Field(default="", description="ISO alpha-2 country code, usable in tokens.")
    categories: List[str] = Field(default_factory=list, description="Topics covered, at most 3.")
    email_quality_score: str = Field(default="medium", description="Hidden deliverability prediction: high/medium/low.")
    response_probability: float = Field(default=0.4, ge=0.0, le=1.0, description="Hidden base reply chance.")
    personalization_sensitivity: float = Field(default=0.5, ge=0.0, le=1.0, description="Hidden token sensitivity 0.0-1.0.")
    notes: str = Field(default="", description="Shared relationship notes, max 5000 chars.")
    last_pitched_at: Optional[str] = Field(default=None, description="ISO date of last pitch, nullable.")


class Product(BaseModel):
    """A product in a brand's sample catalog."""

    product_id: str = Field(..., description="Unique identifier, prefix prd_, immutable.")
    brand_id: str = Field(..., description="Foreign key to the owning Brand.")
    name: str = Field(..., description="Product name, usable in {{product_name}} token.")
    category: str = Field(..., description="Segment from the Category table.")
    retail_price: float = Field(..., gt=0, description="Retail value in USD.")
    emv_base: float = Field(..., ge=0, description="Estimated media value multiplier.")
    release_date: Optional[str] = Field(default=None, description="ISO 8601 release date, nullable.")
    sample_stock: int = Field(default=0, ge=0, le=30, description="Hidden remaining sample units.")
    is_active: bool = Field(default=True, description="Whether the product is on the sample catalog.")


class ShippingAddress(BaseModel):
    """A confirmed shipping address for a sample."""

    street: str = Field(default="", description="Street address line.")
    city: str = Field(default="", description="City.")
    zip: str = Field(default="", description="Postal / ZIP code.")
    country: str = Field(default="", description="ISO alpha-2 country code.")


class SampleRequest(BaseModel):
    """A tracked sample request through the full outreach lifecycle."""

    request_id: str = Field(..., description="Unique identifier, prefix req_, immutable.")
    campaign_id: str = Field(..., description="Foreign key to the owning Campaign.")
    contact_id: str = Field(..., description="Foreign key to the Contact who was emailed.")
    product_id: str = Field(..., description="Foreign key to the Product requested.")
    status: str = Field(default="draft", description="Tracked request status.")
    initial_email_id: Optional[str] = Field(default=None, description="First email on the thread.")
    expected_emv: float = Field(default=0.0, ge=0, description="Projected EMV at request creation.")
    shipping_fee: float = Field(default=0.0, ge=0, description="Shipping fee charged to budget when not covered.")
    shipping_address: Optional[ShippingAddress] = Field(default=None, description="Confirmed shipping address, nullable.")
    sample_condition: Optional[str] = Field(default=None, description="excellent/good/defective, nullable until receipt.")
    deadline: Optional[str] = Field(default=None, description="ISO date, default approval + 14 days.")
    arrived_at: Optional[str] = Field(default=None, description="ISO datetime when the shipped sample arrived.")
    ship_delay_applied: bool = Field(default=False, description="Whether an incomplete-address ship delay was applied.")
    deadline_penalized: bool = Field(default=False, description="Whether the missed-deadline reputation penalty was applied.")
    created_at: str = Field(..., description="ISO 8601 creation timestamp.")
    updated_at: str = Field(..., description="ISO 8601 last-updated timestamp.")


class Email(BaseModel):
    """A request or follow-up message to a PR contact."""

    email_id: str = Field(..., description="Unique identifier, prefix eml_, immutable.")
    request_id: Optional[str] = Field(default=None, description="Foreign key to the SampleRequest thread.")
    contact_id: str = Field(..., description="Foreign key to the recipient Contact.")
    subject: str = Field(default="", description="Subject line, locked after first send on the thread.")
    body: str = Field(default="", description="Message body, may contain personalization tokens.")
    personalization_tokens: List[str] = Field(default_factory=list, description="Tokens used in the body.")
    link_count: int = Field(default=0, ge=0, description="Number of URLs in the body.")
    has_attachment: bool = Field(default=False, description="Whether a media kit attachment is included.")
    status: str = Field(default="draft", description="Email lifecycle status.")
    is_follow_up: bool = Field(default=False, description="True for follow-up emails.")
    follow_up_number: int = Field(default=0, ge=0, description="0 = initial, 1 = first follow-up, 2 = second.")
    scheduled_at: Optional[str] = Field(default=None, description="ISO datetime for scheduled sends.")
    sent_at: Optional[str] = Field(default=None, description="ISO datetime when sent.")
    opened_at: Optional[str] = Field(default=None, description="ISO datetime when opened.")
    clicked_at: Optional[str] = Field(default=None, description="ISO datetime when clicked.")
    replied_at: Optional[str] = Field(default=None, description="ISO datetime when replied.")
    sg_message_id: Optional[str] = Field(default=None, description="SendGrid-style message id.")


class EmailEvent(BaseModel):
    """A delivery/engagement event log per email."""

    event_id: str = Field(..., description="Unique identifier, prefix evt_, immutable.")
    email_id: str = Field(..., description="Foreign key to the parent Email.")
    event_name: str = Field(..., description="SendGrid event type.")
    timestamp: str = Field(..., description="ISO 8601 event timestamp.")
    reason: Optional[str] = Field(default=None, description="Optional reason, e.g. spam filter.")
    url: Optional[str] = Field(default=None, description="Destination URL for click events.")


class Reply(BaseModel):
    """An inbound reply from a PR contact."""

    reply_id: str = Field(..., description="Unique identifier, prefix rpl_, immutable.")
    email_id: str = Field(..., description="Foreign key to the Email that was replied to.")
    request_id: str = Field(..., description="Foreign key to the SampleRequest thread.")
    from_email: str = Field(..., description="Sender email of the reply.")
    body: str = Field(..., description="Reply text visible to the agent.")
    type: str = Field(..., description="Classified intent: positive/negative/question/auto.")
    received_at: str = Field(..., description="ISO 8601 timestamp when the reply arrived.")


class ContentPiece(BaseModel):
    """A published review of a received sample."""

    content_id: str = Field(..., description="Unique identifier, prefix cnt_, immutable.")
    request_id: str = Field(..., description="Foreign key to the SampleRequest that supplied the sample.")
    product_id: str = Field(..., description="Foreign key to the reviewed Product.")
    platform: str = Field(..., description="blog/youtube/instagram/tiktok.")
    title: str = Field(..., description="Review title, 1-255 chars.")
    status: str = Field(default="planned", description="planned during creation, published after publish_review.")
    quality_score: float = Field(default=0.0, ge=0, le=1, description="Computed 0-1 review quality score.")
    estimated_reach: int = Field(default=0, ge=0, description="Estimated audience reached.")
    emv: float = Field(default=0.0, ge=0, description="Computed Earned Media Value.")
    published_at: Optional[str] = Field(default=None, description="ISO datetime when published.")


class PendingEvent(BaseModel):
    """A deterministic scheduled simulation event processed by advance_time."""

    event_id: str = Field(..., description="Unique identifier, prefix pnd_, immutable.")
    event_type: str = Field(..., description="email_delivery/email_open/email_click/reply/ship/arrive/expire.")
    at: str = Field(..., description="ISO datetime when the event triggers.")
    ref_id: str = Field(..., description="Email or request id the event refers to.")
    outcome: Optional[str] = Field(default=None, description="Delivery outcome for email_delivery events.")
    reply_type: Optional[str] = Field(default=None, description="Reply type for reply events.")
    tracking_blocked: Optional[bool] = Field(default=None, description="Whether tracking is blocked for delivered email.")


class SampleDeskScenario(BaseModel):
    """Top-level state for the SampleDesk environment."""

    current_time: str = Field(default="2025-04-01T09:00:00Z", description="Current simulated ISO datetime.")
    seed: int = Field(default=20250401, ge=0, description="Deterministic RNG seed.")
    rng_counter: int = Field(default=0, ge=0, description="Deterministic RNG call counter.")
    creator_followers: int = Field(default=15000, ge=0, description="Hidden audience size of the creator.")
    next_campaign_id: int = Field(default=1, ge=1, description="Counter for campaign ids.")
    next_request_id: int = Field(default=1, ge=1, description="Counter for request ids.")
    next_email_id: int = Field(default=1, ge=1, description="Counter for email ids.")
    next_event_id: int = Field(default=1, ge=1, description="Counter for email event ids.")
    next_reply_id: int = Field(default=1, ge=1, description="Counter for reply ids.")
    next_content_id: int = Field(default=1, ge=1, description="Counter for content ids.")
    next_pending_id: int = Field(default=1, ge=1, description="Counter for pending event ids.")
    next_msg_seq: int = Field(default=1, ge=1, description="Counter for SendGrid-style message ids.")
    campaigns: Dict[str, Campaign] = Field(default_factory=dict, description="Campaigns keyed by campaign_id.")
    brands: Dict[str, Brand] = Field(
        default_factory=lambda: {bid: Brand(**b) for bid, b in REFERENCE_BRANDS.items()},
        description="Brands keyed by brand_id.",
    )
    contacts: Dict[str, Contact] = Field(
        default_factory=lambda: {cid: Contact(**c) for cid, c in REFERENCE_CONTACTS.items()},
        description="Contacts keyed by contact_id.",
    )
    products: Dict[str, Product] = Field(
        default_factory=lambda: {pid: Product(**p) for pid, p in REFERENCE_PRODUCTS.items()},
        description="Products keyed by product_id.",
    )
    requests: Dict[str, SampleRequest] = Field(default_factory=dict, description="Requests keyed by request_id.")
    emails: Dict[str, Email] = Field(default_factory=dict, description="Emails keyed by email_id.")
    email_events: Dict[str, EmailEvent] = Field(default_factory=dict, description="Email events keyed by event_id.")
    replies: Dict[str, Reply] = Field(default_factory=dict, description="Replies keyed by reply_id.")
    contents: Dict[str, ContentPiece] = Field(default_factory=dict, description="Content pieces keyed by content_id.")
    pending_events: Dict[str, PendingEvent] = Field(default_factory=dict, description="Scheduled events keyed by event_id.")


DATABASE_SCHEMA = [
    Campaign,
    Brand,
    Contact,
    Product,
    ShippingAddress,
    SampleRequest,
    Email,
    EmailEvent,
    Reply,
    ContentPiece,
    PendingEvent,
    SampleDeskScenario,
]


# --------------------------------------------------------------------------- #
# Environment class
# --------------------------------------------------------------------------- #

class SampleDesk:
    """PR sample-request and outreach tracking environment."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = SampleDeskScenario(**config)

    # ------------------------------------------------------------------ #
    # Deterministic RNG helpers
    # ------------------------------------------------------------------ #

    def _roll(self) -> float:
        """Return a deterministic float in [0, 1) derived from state."""
        rng = random.Random(f"{self.config.seed}:{self.config.rng_counter}")
        self.config.rng_counter += 1
        return rng.random()

    def _roll_int(self, lo: int, hi: int) -> int:
        """Return a deterministic integer in [lo, hi] derived from state."""
        rng = random.Random(f"{self.config.seed}:{self.config.rng_counter}")
        self.config.rng_counter += 1
        return rng.randint(lo, hi)

    # ------------------------------------------------------------------ #
    # Time helpers
    # ------------------------------------------------------------------ #

    def _parse_dt(self, s: str) -> datetime:
        return datetime.fromisoformat(s.replace("Z", ""))

    def _fmt_dt(self, dt: datetime) -> str:
        return dt.strftime("%Y-%m-%dT%H:%M:%S") + "Z"

    def _parse_date(self, s: str) -> date:
        return date.fromisoformat(s)

    def _fmt_date(self, d: date) -> str:
        return d.isoformat()

    def _today(self) -> date:
        return self._parse_dt(self.config.current_time).date()

    def _today_str(self) -> str:
        return self._fmt_date(self._today())

    # ------------------------------------------------------------------ #
    # Small helpers
    # ------------------------------------------------------------------ #

    def _err(self, name: str, message: str):
        raise ValueError(f"{name}: {message}")

    def _round(self, value: float) -> float:
        return round(float(value), 2)

    def _campaign_for_request(self, request: SampleRequest) -> Optional[Campaign]:
        return self.config.campaigns.get(request.campaign_id)

    def _campaign_for_email(self, email: Email) -> Optional[Campaign]:
        if not email.request_id:
            return None
        request = self.config.requests.get(email.request_id)
        if request is None:
            return None
        return self.config.campaigns.get(request.campaign_id)

    def _ensure_campaign_active(self, campaign: Campaign) -> None:
        if campaign.status == "planned" and self._today() >= self._parse_date(campaign.start_date):
            campaign.status = "active"

    def _adjust_reputation(self, email: Email, delta: float) -> None:
        campaign = self._campaign_for_email(email)
        if campaign is not None:
            campaign.reputation = max(0.0, min(100.0, campaign.reputation + delta))

    def _link_count(self, body: str) -> int:
        return len(re.findall(r"https?://\S+", body or ""))

    def _has_cta(self, body: str) -> bool:
        low = (body or "").lower()
        return any(p in low for p in CTA_PHRASES)

    def _has_signature(self, body: str) -> bool:
        low = (body or "").lower()
        return any(p in low for p in SIGNATURE_PHRASES)

    def _spam_word_hits(self, email: Email) -> List[str]:
        subject = (email.subject or "").lower()
        body = (email.body or "").lower()
        hits = []
        for word in SPAM_WORDS:
            if word in subject or word in body:
                hits.append(word)
        return sorted(set(hits))

    def _spam_score(self, email: Email) -> float:
        subject = (email.subject or "").lower()
        body = (email.body or "").lower()
        hits = 0
        subject_hits = 0
        for word in SPAM_WORDS:
            if word in subject:
                hits += 1
                subject_hits += 1
            if word in body:
                hits += 1
        score = 0.03 * hits
        if subject_hits >= 2:
            score += 0.35
        if re.search(r"\b[A-Z]{3,}\b", email.subject or ""):
            score += 0.05
        if (email.link_count or 0) > 5:
            score += 0.15
        if email.has_attachment and email.follow_up_number == 0:
            score += 0.10
        campaign = self._campaign_for_email(email)
        if campaign is not None and campaign.reputation < 60:
            score += 0.05
        return min(score, 0.6)

    def _resolve_token_value(self, token: str, contact: Contact, brand: Brand, product: Product) -> str:
        if token == "{{first_name}}":
            return contact.first_name
        if token == "{{last_name}}":
            return contact.last_name
        if token == "{{role}}":
            return contact.title
        if token == "{{brand_name}}":
            return brand.name
        if token == "{{product_name}}":
            return product.name
        if token == "{{category}}":
            return product.category
        if token == "{{city}}":
            return contact.city
        if token == "{{country}}":
            return contact.country
        if token == "{{greeting}}":
            return "Hi"
        return ""

    def _resolved_body(self, email: Email) -> str:
        """Render the email body with personalization tokens replaced."""
        if not email.request_id:
            return email.body
        request = self.config.requests.get(email.request_id)
        if request is None:
            return email.body
        contact = self.config.contacts.get(request.contact_id)
        product = self.config.products.get(request.product_id)
        brand = self.config.brands.get(contact.brand_id) if contact else None
        if contact is None or product is None or brand is None:
            return email.body
        text = email.body
        for token in PERSONALIZATION_TOKENS:
            value = self._resolve_token_value(token, contact, brand, product)
            text = text.replace(token, value)
        return text

    def _has_blank_tokens(self, email: Email) -> bool:
        if not email.request_id:
            return False
        request = self.config.requests.get(email.request_id)
        if request is None:
            return False
        contact = self.config.contacts.get(request.contact_id)
        product = self.config.products.get(request.product_id)
        brand = self.config.brands.get(contact.brand_id) if contact else None
        if contact is None or product is None or brand is None:
            return False
        for token in email.personalization_tokens or []:
            value = self._resolve_token_value(token, contact, brand, product)
            if not value.strip():
                return True
        return False

    def _personalization_factor(self, email: Email) -> float:
        contact = self.config.contacts.get(email.contact_id)
        if contact is None:
            return 1.0
        tokens = set(email.personalization_tokens or [])
        key = 0
        if "{{first_name}}" in tokens:
            key += 1
        if "{{brand_name}}" in tokens:
            key += 1
        if "{{product_name}}" in tokens:
            key += 1
        sens = contact.personalization_sensitivity
        if key >= 3:
            return 1.0 + 0.5 * sens
        if key == 2:
            return 1.0 + 0.4 * sens
        if key == 1:
            return 1.0 + 0.2 * sens
        return 1.0

    def _open_probability(self, email: Email) -> float:
        campaign = self._campaign_for_email(email)
        rep = campaign.reputation if campaign is not None else 80.0
        base = 0.75
        factor = self._personalization_factor(email)
        rep_factor = 0.6 if rep < 60 else 1.0
        spam_factor = 0.9 if self._spam_score(email) > 0 else 1.0
        return min(0.95, base * factor * rep_factor * spam_factor)

    def _reply_probability(self, email: Email) -> float:
        contact = self.config.contacts.get(email.contact_id)
        if contact is None:
            return 0.2
        campaign = self._campaign_for_email(email)
        rep = campaign.reputation if campaign is not None else 80.0
        base = contact.response_probability
        factor = self._personalization_factor(email)
        rep_factor = 0.6 if rep < 60 else 1.0
        follow_factor = 1.0
        if email.is_follow_up and "follow up" in (email.body or "").lower():
            follow_factor = 0.5
        blank_factor = 0.9 if self._has_blank_tokens(email) else 1.0
        return min(0.95, base * factor * rep_factor * follow_factor * blank_factor)

    def _reply_latency(self, email: Email) -> int:
        contact = self.config.contacts.get(email.contact_id)
        brand = self.config.brands.get(contact.brand_id) if contact else None
        speed = brand.response_speed if brand else 3
        return max(1, speed + self._roll_int(-1, 1))

    def _roll_reply_type(self, email: Email) -> str:
        r = self._roll()
        if r < 0.45:
            return "positive"
        if r < 0.70:
            return "question"
        if r < 0.85:
            return "negative"
        return "auto"

    def _roll_delivery(self, email: Email) -> str:
        contact = self.config.contacts.get(email.contact_id)
        quality = contact.email_quality_score if contact else "medium"
        spam = self._spam_score(email)
        bounce = 0.02 + (0.25 if quality == "low" else 0.05 if quality == "medium" else 0.0) + spam * 0.3
        dropped = 0.01 + spam * 0.1
        spamreport = spam * 0.5
        unsubscribe = 0.01 + spam * 0.1
        issue = 0.01 + spam * 0.1
        campaign = self._campaign_for_email(email)
        if campaign is not None and campaign.reputation < 60:
            bounce += 0.05
        total = bounce + dropped + spamreport + unsubscribe + issue
        if total > 0.9:
            scale = 0.9 / total
            bounce *= scale
            dropped *= scale
            spamreport *= scale
            unsubscribe *= scale
            issue *= scale
            total = 0.9
        r = self._roll()
        if r < bounce:
            return "bounce"
        if r < bounce + dropped:
            return "dropped"
        if r < bounce + dropped + spamreport:
            return "spamreport"
        if r < bounce + dropped + spamreport + unsubscribe:
            return "unsubscribe"
        if r < total:
            return "issue"
        return "delivered"

    # ------------------------------------------------------------------ #
    # Event scheduling / processing helpers
    # ------------------------------------------------------------------ #

    def _create_event(self, event_name: str, email_id: str, dt: datetime, reason: Optional[str] = None,
                      url: Optional[str] = None) -> str:
        event_id = f"evt_{self.config.next_event_id:03d}"
        self.config.next_event_id += 1
        self.config.email_events[event_id] = EmailEvent(
            event_id=event_id, email_id=email_id, event_name=event_name,
            timestamp=self._fmt_dt(dt), reason=reason, url=url,
        )
        return event_id

    def _schedule(self, event_type: str, at: str, ref_id: str, outcome: Optional[str] = None,
                  reply_type: Optional[str] = None, tracking_blocked: Optional[bool] = None) -> str:
        event_id = f"pnd_{self.config.next_pending_id:03d}"
        self.config.next_pending_id += 1
        self.config.pending_events[event_id] = PendingEvent(
            event_id=event_id, event_type=event_type, at=at, ref_id=ref_id,
            outcome=outcome, reply_type=reply_type, tracking_blocked=tracking_blocked,
        )
        return event_id

    def _decline_request(self, email: Email, at: str) -> None:
        if not email.request_id:
            return
        request = self.config.requests.get(email.request_id)
        if request is not None and request.status in ("draft", "sent", "awaiting_reply", "paused"):
            request.status = "declined"
            request.updated_at = at

    def _reply_body(self, reply_type: str, contact: Contact, product: Product) -> str:
        if reply_type == "positive":
            return f"Hi! Thanks for reaching out — we would love to send the {product.name} for your review."
        if reply_type == "negative":
            return "Thanks for your interest, but we are unable to send a sample at this time."
        if reply_type == "question":
            return f"Happy to send the {product.name} — could you confirm your shipping address and audience size?"
        return "Thanks for your email. This is an automated acknowledgement; the team will get back to you shortly."

    def _gating_passes(self, request: SampleRequest, contact: Contact, brand: Brand, product: Product) -> bool:
        if not brand.is_active or not product.is_active:
            return False
        if product.sample_stock <= 0:
            return False
        if self.config.creator_followers < brand.min_followers:
            return False
        if brand.sample_policy == "paid_partnerships_only":
            return False
        return True

    def _address_complete(self, address: ShippingAddress) -> bool:
        return bool(address.street and address.city and address.zip and address.country)

    def _process_pending(self, ev: PendingEvent) -> None:
        if ev.event_type == "email_delivery":
            self._process_delivery(ev)
        elif ev.event_type == "email_open":
            email = self.config.emails.get(ev.ref_id)
            if email is not None and email.status in ("delivered", "unknown"):
                self._create_event("open", email.email_id, self._parse_dt(ev.at))
                email.status = "opened"
                email.opened_at = ev.at
        elif ev.event_type == "email_click":
            email = self.config.emails.get(ev.ref_id)
            if email is not None and email.status in ("opened", "clicked"):
                self._create_event("click", email.email_id, self._parse_dt(ev.at),
                                   url="https://samplechannel.com/reviews")
                email.status = "clicked"
                email.clicked_at = ev.at
        elif ev.event_type == "reply":
            self._process_reply(ev)
        elif ev.event_type == "ship":
            self._process_ship(ev)
        elif ev.event_type == "arrive":
            request = self.config.requests.get(ev.ref_id)
            if request is not None and request.status == "sample_shipped":
                request.arrived_at = ev.at
                request.updated_at = ev.at
        elif ev.event_type == "expire":
            request = self.config.requests.get(ev.ref_id)
            if request is not None and request.status == "lost_in_transit":
                request.status = "expired"
                request.updated_at = ev.at

    def _process_delivery(self, ev: PendingEvent) -> None:
        email = self.config.emails.get(ev.ref_id)
        if email is None:
            return
        dt = self._parse_dt(ev.at)
        outcome = ev.outcome or "delivered"
        if outcome == "delivered":
            self._create_event("delivered", email.email_id, dt)
            email.status = "unknown" if ev.tracking_blocked else "delivered"
            if ev.tracking_blocked:
                for pid in list(self.config.pending_events.keys()):
                    pe = self.config.pending_events[pid]
                    if pe.ref_id == email.email_id and pe.event_type in ("email_open", "email_click"):
                        del self.config.pending_events[pid]
            if email.request_id:
                request = self.config.requests.get(email.request_id)
                if request is not None and request.status in ("draft", "sent"):
                    request.status = "awaiting_reply"
                    request.updated_at = ev.at
        elif outcome == "bounce":
            self._create_event("bounce", email.email_id, dt, reason="500 unknown recipient")
            email.status = "bounced"
            self._adjust_reputation(email, -3.0)
            self._decline_request(email, ev.at)
        elif outcome == "dropped":
            self._create_event("dropped", email.email_id, dt, reason="spam filter")
            email.status = "dropped"
            self._decline_request(email, ev.at)
        elif outcome == "spamreport":
            self._create_event("spamreport", email.email_id, dt, reason="spam filter")
            email.status = "spamreport"
            self._adjust_reputation(email, -8.0)
            self._decline_request(email, ev.at)
        elif outcome == "issue":
            self._create_event("bounce", email.email_id, dt, reason="delivery issue")
            email.status = "issue"
            self._decline_request(email, ev.at)
        elif outcome == "unsubscribe":
            self._create_event("unsubscribe", email.email_id, dt, reason="recipient unsubscribed")
            email.status = "unsubscribed"
            self._adjust_reputation(email, -6.0)
            self._decline_request(email, ev.at)

    def _process_reply(self, ev: PendingEvent) -> None:
        email = self.config.emails.get(ev.ref_id)
        if email is None:
            return
        request = self.config.requests.get(email.request_id)
        if request is None:
            return
        if request.status in RESOLVED_REQUEST_STATUSES or request.status == "approved" or \
                request.status in ("sample_shipped", "sample_received"):
            return
        contact = self.config.contacts.get(request.contact_id)
        product = self.config.products.get(request.product_id)
        brand = self.config.brands.get(contact.brand_id) if contact else None
        if contact is None or product is None or brand is None:
            return
        reply_type = ev.reply_type or "positive"
        body = self._reply_body(reply_type, contact, product)
        reply_id = f"rpl_{300 + self.config.next_reply_id}"
        self.config.next_reply_id += 1
        self.config.replies[reply_id] = Reply(
            reply_id=reply_id, email_id=email.email_id, request_id=request.request_id,
            from_email=contact.email, body=body, type=reply_type, received_at=ev.at,
        )
        email.status = "replied"
        email.replied_at = ev.at
        request.updated_at = ev.at
        if reply_type == "positive":
            request.status = "replied_positive"
            if self._gating_passes(request, contact, brand, product):
                request.status = "approved"
                approval_date = self._parse_date(ev.at[:10])
                request.deadline = self._fmt_date(approval_date + timedelta(days=14))
                product.sample_stock = max(0, product.sample_stock - 1)
                self._adjust_reputation(email, 1.0)
                ship_delay = brand.response_speed + 1
                ship_at = self._parse_dt(ev.at) + timedelta(days=ship_delay)
                self._schedule("ship", self._fmt_dt(ship_at), request.request_id)
            else:
                request.status = "declined"
        elif reply_type == "question":
            request.status = "paused"
        elif reply_type == "negative":
            request.status = "declined"
        else:  # auto
            if request.status in ("sent",):
                request.status = "awaiting_reply"

    def _process_ship(self, ev: PendingEvent) -> None:
        request = self.config.requests.get(ev.ref_id)
        if request is None or request.status != "approved":
            return
        contact = self.config.contacts.get(request.contact_id)
        brand = self.config.brands.get(contact.brand_id) if contact else None
        if contact is None or brand is None:
            return
        ev_dt = self._parse_dt(ev.at)
        if request.shipping_address is None:
            # Brand is waiting for a confirmed shipping address.
            self._schedule("ship", self._fmt_dt(ev_dt + timedelta(days=2)), request.request_id)
            return
        if not request.ship_delay_applied and not self._address_complete(request.shipping_address):
            request.ship_delay_applied = True
            request.updated_at = ev.at
            if self._roll() < 0.10:
                request.status = "lost_in_transit"
                request.updated_at = ev.at
                self._schedule("expire", self._fmt_dt(ev_dt + timedelta(days=1)), request.request_id)
                return
            self._schedule("ship", self._fmt_dt(ev_dt + timedelta(days=2)), request.request_id)
            return
        if not brand.covers_shipping and request.shipping_fee > 0:
            campaign = self.config.campaigns.get(request.campaign_id)
            if campaign is not None:
                campaign.budget_spent = self._round(campaign.budget_spent + request.shipping_fee)
        request.status = "sample_shipped"
        request.updated_at = ev.at
        transit = self._roll_int(2, 4)
        self._schedule("arrive", self._fmt_dt(ev_dt + timedelta(days=transit)), request.request_id)

    # ------------------------------------------------------------------ #
    # Public output builders
    # ------------------------------------------------------------------ #

    def _brand_public(self, brand: Brand) -> dict:
        return {
            "brand_id": brand.brand_id,
            "name": brand.name,
            "category": brand.category,
            "website": brand.website,
            "sample_policy": brand.sample_policy,
            "is_active": brand.is_active,
        }

    def _product_public(self, product: Product) -> dict:
        return {
            "product_id": product.product_id,
            "brand_id": product.brand_id,
            "name": product.name,
            "category": product.category,
            "retail_price": product.retail_price,
            "emv_base": product.emv_base,
            "release_date": product.release_date,
            "is_active": product.is_active,
        }

    def _contact_summary(self, contact: Contact) -> dict:
        brand = self.config.brands.get(contact.brand_id)
        return {
            "contact_id": contact.contact_id,
            "first_name": contact.first_name,
            "last_name": contact.last_name,
            "title": contact.title,
            "brand_name": brand.name if brand else contact.brand_id,
            "city": contact.city,
            "categories": list(contact.categories),
            "last_pitched_at": contact.last_pitched_at,
        }

    def _suggestions(self, email: Email) -> List[dict]:
        suggestions = []
        subject = email.subject or ""
        body = email.body or ""
        tokens = email.personalization_tokens or []
        if not subject.strip():
            suggestions.append({"severity": "red", "message": "Subject line missing"})
        else:
            suggestions.append({"severity": "green", "message": "Subject line present"})
        if tokens:
            suggestions.append({"severity": "green", "message": f"Personalized with {len(tokens)} tokens"})
        else:
            suggestions.append({"severity": "red", "message": "No personalization tokens used"})
        hits = self._spam_word_hits(email)
        if hits:
            suggestions.append({"severity": "red", "message": f"Spam-trigger words found: {', '.join(hits)}"})
        else:
            suggestions.append({"severity": "green", "message": "No spam-trigger words detected"})
        if (email.link_count or 0) > 4:
            suggestions.append({"severity": "yellow", "message": "More than 4 links in the body"})
        if not self._has_cta(body):
            suggestions.append({"severity": "yellow", "message": "Consider adding a clear call-to-action"})
        if not self._has_signature(body):
            suggestions.append({"severity": "yellow", "message": "Consider adding a signature"})
        return suggestions

    def _email_dict(self, email: Email, with_suggestions: bool = True) -> dict:
        result = {
            "email_id": email.email_id,
            "request_id": email.request_id,
            "contact_id": email.contact_id,
            "subject": email.subject,
            "body": self._resolved_body(email),
            "personalization_tokens": list(email.personalization_tokens),
            "has_attachment": email.has_attachment,
            "status": email.status,
            "link_count": email.link_count,
        }
        if email.scheduled_at:
            result["scheduled_at"] = email.scheduled_at
        if with_suggestions:
            result["suggestions"] = self._suggestions(email)
        return result

    def _sent_email_dict(self, email: Email) -> dict:
        return {
            "email_id": email.email_id,
            "request_id": email.request_id,
            "contact_id": email.contact_id,
            "subject": email.subject,
            "status": email.status,
            "is_follow_up": email.is_follow_up,
            "follow_up_number": email.follow_up_number,
            "sg_message_id": email.sg_message_id,
            "sent_at": email.sent_at,
            "suggestions": self._suggestions(email),
        }

    def _request_dict(self, request: SampleRequest) -> dict:
        return {
            "request_id": request.request_id,
            "campaign_id": request.campaign_id,
            "contact_id": request.contact_id,
            "product_id": request.product_id,
            "status": request.status,
            "initial_email_id": request.initial_email_id,
            "expected_emv": request.expected_emv,
            "shipping_fee": request.shipping_fee,
            "shipping_address": request.shipping_address.model_dump() if request.shipping_address else None,
            "deadline": request.deadline,
            "created_at": request.created_at,
            "updated_at": request.updated_at,
        }

    # ------------------------------------------------------------------ #
    # Tools
    # ------------------------------------------------------------------ #

    @tool
    def create_campaign(self, name: Optional[str] = None, start_date: Optional[str] = None,
                        end_date: Optional[str] = None, goal_reviews: int = 4,
                        goal_emv: float = 30000.0, budget: float = 600.0) -> dict:
        """Create a new sample-request campaign.

        Args:
            name: Internal campaign name.
            start_date: ISO 8601 start date (defaults to the current simulated day).
            end_date: ISO 8601 deadline date (defaults to start + 30 days).
            goal_reviews: Required published reviews by end_date.
            goal_emv: Required total Earned Media Value.
            budget: Total spend cap in USD.

        Returns:
            Dictionary with the created Campaign.
        """
        if goal_reviews < 1:
            self._err("InvalidGoal", "goal_reviews must be at least 1.")
        if budget <= 0:
            self._err("InvalidBudget", "budget must be greater than 0.")
        if start_date:
            try:
                start = self._parse_date(start_date)
            except ValueError:
                self._err("DateRangeInvalid", f"Invalid start_date: {start_date}")
        else:
            start = self._today()
        if end_date:
            try:
                end = self._parse_date(end_date)
            except ValueError:
                self._err("DateRangeInvalid", f"Invalid end_date: {end_date}")
        else:
            end = start + timedelta(days=30)
        if end <= start:
            self._err("DateRangeInvalid", "end_date must be after start_date.")
        campaign_id = f"cmp_{self.config.next_campaign_id:03d}"
        self.config.next_campaign_id += 1
        campaign = Campaign(
            campaign_id=campaign_id,
            name=name if name else "Spring Review Season",
            status="planned",
            start_date=self._fmt_date(start),
            end_date=self._fmt_date(end),
            goal_reviews=goal_reviews,
            goal_emv=goal_emv,
            budget=budget,
            budget_spent=0.0,
            reputation=80.0,
            total_emv=0.0,
        )
        self.config.campaigns[campaign_id] = campaign
        return {"campaign": campaign.model_dump()}

    @tool
    def search_contacts(self, brand_id: Optional[str] = None, title: Optional[str] = None,
                        category: Optional[str] = None, city: Optional[str] = None,
                        country: Optional[str] = None, min_email_quality: Optional[str] = None,
                        q: Optional[str] = None) -> dict:
        """Search the media database for PR contacts.

        Args:
            brand_id: Filter by brand id.
            title: Filter by title or role.
            category: Filter by covered category.
            city: Filter by city.
            country: Filter by ISO alpha-2 country.
            min_email_quality: Public minimum email quality filter (high/medium/low).
            q: Free-text name search.

        Returns:
            Paginated contact summaries with total; never exposes hidden fields.
        """
        if min_email_quality is not None and min_email_quality not in ("high", "medium", "low"):
            self._err("InvalidFilter", "min_email_quality must be high, medium, or low.")
        if category is not None and category not in CATEGORIES:
            self._err("InvalidFilter", f"Unknown category: {category}")
        results = []
        for cid in sorted(self.config.contacts.keys()):
            contact = self.config.contacts[cid]
            if brand_id is not None and contact.brand_id != brand_id:
                continue
            if title is not None and title.lower() not in (contact.title or "").lower():
                continue
            if category is not None and category not in contact.categories:
                continue
            if city is not None and city.lower() != (contact.city or "").lower():
                continue
            if country is not None and country.upper() != (contact.country or "").upper():
                continue
            if min_email_quality is not None:
                rank = {"low": 1, "medium": 2, "high": 3}
                if rank.get(contact.email_quality_score, 1) < rank[min_email_quality]:
                    continue
            if q:
                haystack = f"{contact.first_name} {contact.last_name}".lower()
                if q.lower() not in haystack:
                    continue
            results.append(self._contact_summary(contact))
        return {"contacts": results, "total": len(results)}

    @tool
    def get_contact(self, contact_id: str) -> dict:
        """Return a full contact profile.

        Args:
            contact_id: ID of the contact to retrieve.

        Returns:
            Full public profile including notes, last_pitched_at, and past requests.
        """
        contact = self.config.contacts.get(contact_id)
        if contact is None:
            self._err("ContactNotFound", f"Unknown contact_id: {contact_id}")
        past_requests = []
        for rid in sorted(self.config.requests.keys()):
            req = self.config.requests[rid]
            if req.contact_id == contact_id:
                past_requests.append({
                    "request_id": req.request_id,
                    "product_id": req.product_id,
                    "status": req.status,
                    "created_at": req.created_at,
                })
        return {
            "contact_id": contact.contact_id,
            "brand_id": contact.brand_id,
            "first_name": contact.first_name,
            "last_name": contact.last_name,
            "email": contact.email,
            "title": contact.title,
            "city": contact.city,
            "country": contact.country,
            "categories": list(contact.categories),
            "notes": contact.notes,
            "last_pitched_at": contact.last_pitched_at,
            "past_requests": past_requests,
        }

    @tool
    def list_brands(self) -> dict:
        """List brands in the catalog.

        Args:
            None.

        Returns:
            Public brand summaries; never exposes hidden fields.
        """
        return {"brands": [self._brand_public(self.config.brands[bid]) for bid in sorted(self.config.brands.keys())]}

    @tool
    def get_brand(self, brand_id: str) -> dict:
        """Return one brand summary.

        Args:
            brand_id: ID of the brand to retrieve.

        Returns:
            Public brand summary; never exposes hidden fields.
        """
        brand = self.config.brands.get(brand_id)
        if brand is None:
            self._err("BrandNotFound", f"Unknown brand_id: {brand_id}")
        return {"brand": self._brand_public(brand)}

    @tool
    def list_products(self, brand_id: str) -> dict:
        """List the product catalog for a brand.

        Args:
            brand_id: ID of the brand whose products to list.

        Returns:
            Public product summaries; never exposes sample_stock.
        """
        if brand_id not in self.config.brands:
            self._err("BrandNotFound", f"Unknown brand_id: {brand_id}")
        products = [self._product_public(p) for pid, p in sorted(self.config.products.items()) if p.brand_id == brand_id]
        return {"products": products}

    @tool
    def get_product(self, product_id: str) -> dict:
        """Return one product summary.

        Args:
            product_id: ID of the product to retrieve.

        Returns:
            Public product summary; never exposes sample_stock.
        """
        product = self.config.products.get(product_id)
        if product is None:
            self._err("ProductNotFound", f"Unknown product_id: {product_id}")
        return {"product": self._product_public(product)}

    @tool
    def create_request(self, campaign_id: str, contact_id: str, product_id: str) -> dict:
        """Register a new sample request and its initial email draft.

        Args:
            campaign_id: Owning campaign.
            contact_id: Contact to email.
            product_id: Product to request.

        Returns:
            Dictionary with the created SampleRequest.
        """
        campaign = self.config.campaigns.get(campaign_id)
        if campaign is None:
            self._err("CampaignNotFound", f"Unknown campaign_id: {campaign_id}")
        contact = self.config.contacts.get(contact_id)
        if contact is None:
            self._err("ContactNotFound", f"Unknown contact_id: {contact_id}")
        product = self.config.products.get(product_id)
        if product is None:
            self._err("ProductNotFound", f"Unknown product_id: {product_id}")
        if not product.is_active:
            self._err("ProductInactive", f"Product is not active: {product_id}")
        if contact.last_pitched_at:
            try:
                days_since = (self._today() - self._parse_date(contact.last_pitched_at)).days
            except ValueError:
                days_since = 999
            if 0 <= days_since < 7:
                self._err("RecentlyPitched", f"Contact {contact_id} was pitched within the last 7 days.")
        for req in self.config.requests.values():
            if req.contact_id == contact_id and req.product_id == product_id and req.status not in TERMINAL_REQUEST_STATUSES:
                self._err("DuplicateRequest", "An open request already exists for this contact and product.")
        request_id = f"req_{1000 + self.config.next_request_id}"
        self.config.next_request_id += 1
        email_id = f"eml_{2000 + self.config.next_email_id}"
        self.config.next_email_id += 1
        brand = self.config.brands.get(contact.brand_id)
        shipping_fee = 0.0 if (brand is not None and brand.covers_shipping) else DEFAULT_SHIPPING_FEE
        expected_emv = self._round(product.retail_price * product.emv_base)
        now = self.config.current_time
        request = SampleRequest(
            request_id=request_id,
            campaign_id=campaign_id,
            contact_id=contact_id,
            product_id=product_id,
            status="draft",
            initial_email_id=email_id,
            expected_emv=expected_emv,
            shipping_fee=shipping_fee,
            shipping_address=None,
            created_at=now,
            updated_at=now,
        )
        self.config.requests[request_id] = request
        email = Email(
            email_id=email_id,
            request_id=request_id,
            contact_id=contact_id,
            subject="",
            body="",
            personalization_tokens=[],
            link_count=0,
            has_attachment=False,
            status="draft",
            is_follow_up=False,
            follow_up_number=0,
        )
        self.config.emails[email_id] = email
        return self._request_dict(request)

    @tool
    def compose_email(self, request_id: str, subject: Optional[str] = None,
                      body: Optional[str] = None, personalization_tokens: Optional[List[str]] = None,
                      has_attachment: bool = False, scheduled_at: Optional[str] = None) -> dict:
        """Draft or update the email for a request.

        Args:
            request_id: Thread whose email draft is being composed.
            subject: Subject line, 1-150 chars.
            body: Email body, max 10000 chars.
            personalization_tokens: Tokens used in the body.
            has_attachment: Whether to include an attachment.
            scheduled_at: Optional future send time.

        Returns:
            Email draft with Prowly-style sending suggestions.
        """
        request = self.config.requests.get(request_id)
        if request is None:
            self._err("RequestNotFound", f"Unknown request_id: {request_id}")
        email = None
        for e in self.config.emails.values():
            if e.request_id == request_id and e.status in ("draft", "scheduled"):
                email = e
                break
        if email is None:
            thread = [e for e in self.config.emails.values() if e.request_id == request_id and e.sent_at]
            if thread and subject is not None:
                initial = sorted(thread, key=lambda e: e.email_id)[0]
                if subject != initial.subject:
                    self._err("ReadOnlySubject", "The subject line is locked after the first send on the thread.")
            self._err("EmailNotFound", f"No draft email found for request {request_id}.")
        if subject is None or not subject.strip():
            self._err("MissingSubject", "A subject line is required.")
        if len(subject) > 150:
            self._err("SubjectTooLong", "Subject must be at most 150 characters.")
        body_text = body if body is not None else ""
        if len(body_text) > 10000:
            self._err("BodyTooLong", "Body must be at most 10000 characters.")
        tokens = personalization_tokens if personalization_tokens is not None else []
        for token in tokens:
            if token not in PERSONALIZATION_TOKENS:
                self._err("UnknownToken", f"Unknown personalization token: {token}")
        if scheduled_at is not None:
            try:
                self._parse_dt(scheduled_at)
            except ValueError:
                self._err("InvalidSchedule", f"Invalid scheduled_at: {scheduled_at}")
        email.subject = subject
        email.body = body_text
        email.personalization_tokens = list(tokens)
        email.has_attachment = bool(has_attachment)
        email.link_count = self._link_count(body_text)
        if scheduled_at is not None:
            email.status = "scheduled"
            email.scheduled_at = scheduled_at
        else:
            email.status = "draft"
            email.scheduled_at = None
        return self._email_dict(email, with_suggestions=True)

    @tool
    def send_email(self, email_id: str) -> dict:
        """Send a draft or due scheduled email.

        Args:
            email_id: ID of the email to send.

        Returns:
            Sent email with sg_message_id and sending suggestions.
        """
        email = self.config.emails.get(email_id)
        if email is None:
            self._err("EmailNotFound", f"Unknown email_id: {email_id}")
        if email.status == "bounced":
            self._err("EmailBouncedBeforeSend", "This email has already bounced.")
        if email.status not in ("draft", "scheduled"):
            self._err("EmailNotDraft", "Only draft or scheduled emails can be sent.")
        campaign = self._campaign_for_email(email)
        if campaign is None:
            self._err("CampaignNotFound", "The email is not attached to a campaign.")
        self._ensure_campaign_active(campaign)
        if campaign.status != "active":
            self._err("CampaignInactive", "The campaign is not active.")
        if campaign.budget_spent > campaign.budget:
            self._err("BudgetExceeded", "Campaign budget has been exceeded.")
        if email.scheduled_at:
            try:
                scheduled_dt = self._parse_dt(email.scheduled_at)
            except ValueError:
                self._err("InvalidSchedule", f"Invalid scheduled_at: {email.scheduled_at}")
            if scheduled_dt > self._parse_dt(self.config.current_time):
                return {
                    "email_id": email.email_id,
                    "request_id": email.request_id,
                    "contact_id": email.contact_id,
                    "subject": email.subject,
                    "status": "scheduled",
                    "scheduled_at": email.scheduled_at,
                    "note": "Email is scheduled for a future time; it will send when time advances.",
                }
        return self._do_send(email)

    def _do_send(self, email: Email) -> dict:
        """Internal send routine; deterministic and shared by send paths."""
        now_dt = self._parse_dt(self.config.current_time)
        now_str = self._fmt_dt(now_dt)
        email.status = "sent"
        email.sent_at = now_str
        email.sg_message_id = f"14c5d75ce93.dfd.64b469.filter{self.config.next_msg_seq:04d}"
        self.config.next_msg_seq += 1
        self._create_event("processed", email.email_id, now_dt)
        request = self.config.requests.get(email.request_id)
        if request is not None:
            if email.is_follow_up:
                if request.status in ("draft", "sent"):
                    request.status = "awaiting_reply"
            else:
                if request.status == "draft":
                    request.status = "sent"
                    request.initial_email_id = email.email_id
                    contact = self.config.contacts.get(email.contact_id)
                    if contact is not None:
                        contact.last_pitched_at = self._today_str()
            request.updated_at = now_str
        # Mass-identical-pitch reputation penalty.
        campaign = self._campaign_for_email(email)
        if campaign is not None:
            body = email.body or ""
            today = now_str[:10]
            same_day = [
                e for e in self.config.emails.values()
                if e.sent_at and e.sent_at[:10] == today
                and (e.body or "") == body and e.status in SENT_STATUSES
            ]
            n = len(same_day)
            if n > 3:
                penalty = 2.0 * (n - 3)
                campaign.reputation = max(0.0, campaign.reputation - penalty)
        outcome = self._roll_delivery(email)
        delivery_dt = now_dt + timedelta(minutes=2)
        if outcome == "delivered":
            tracking_blocked = False
            contact = self.config.contacts.get(email.contact_id)
            if contact is not None and contact.email_quality_score == "low":
                tracking_blocked = self._roll() < 0.3
            self._schedule("email_delivery", self._fmt_dt(delivery_dt), email.email_id,
                           outcome="delivered", tracking_blocked=tracking_blocked)
            if not tracking_blocked:
                open_prob = self._open_probability(email)
                if self._roll() < open_prob:
                    open_dt = delivery_dt + timedelta(hours=self._roll_int(1, 8))
                    self._schedule("email_open", self._fmt_dt(open_dt), email.email_id)
                    if (email.link_count or 0) > 0:
                        click_prob = min(0.7, 0.35 + 0.05 * (email.link_count or 0))
                        if self._roll() < click_prob:
                            click_dt = open_dt + timedelta(hours=self._roll_int(1, 6))
                            self._schedule("email_click", self._fmt_dt(click_dt), email.email_id)
            reply_prob = self._reply_probability(email)
            if self._roll() < reply_prob:
                latency = self._reply_latency(email)
                reply_dt = now_dt + timedelta(days=latency)
                reply_type = self._roll_reply_type(email)
                self._schedule("reply", self._fmt_dt(reply_dt), email.email_id, reply_type=reply_type)
        else:
            self._schedule("email_delivery", self._fmt_dt(delivery_dt), email.email_id, outcome=outcome)
        return self._sent_email_dict(email)

    @tool
    def get_email_activity(self, email_id: str) -> dict:
        """Return SendGrid-style email activity for one email.

        Args:
            email_id: ID of the email to inspect.

        Returns:
            Message summary and ordered events array.
        """
        email = self.config.emails.get(email_id)
        if email is None:
            self._err("EmailNotFound", f"Unknown email_id: {email_id}")
        contact = self.config.contacts.get(email.contact_id)
        to_email = contact.email if contact else ""
        if email.status in ("draft", "scheduled") or email.sent_at is None:
            return {"messages": [{
                "from_email": AGENT_EMAIL,
                "msg_id": email.sg_message_id,
                "subject": email.subject,
                "to_email": to_email,
                "status": "processed",
                "opens_count": 0,
                "clicks_count": 0,
                "last_event_time": None,
                "events": [],
            }]}
        events = sorted(
            [e for e in self.config.email_events.values() if e.email_id == email_id],
            key=lambda e: e.timestamp,
        )
        opens = sum(1 for e in events if e.event_name == "open")
        clicks = sum(1 for e in events if e.event_name == "click")
        if any(e.event_name in ("bounce", "dropped", "spamreport", "unsubscribe") for e in events):
            status = "not_delivered"
        elif any(e.event_name == "delivered" for e in events):
            status = "delivered"
        else:
            status = "processed"
        events_out = []
        for e in events:
            d = {"event_name": e.event_name, "processed": e.timestamp}
            if e.event_name == "open":
                d["is_unique"] = True
            if e.url:
                d["url"] = e.url
            if e.reason:
                d["reason"] = e.reason
            events_out.append(d)
        last_event_time = events[-1].timestamp if events else None
        return {"messages": [{
            "from_email": AGENT_EMAIL,
            "msg_id": email.sg_message_id,
            "subject": email.subject,
            "to_email": to_email,
            "status": status,
            "opens_count": opens,
            "clicks_count": clicks,
            "last_event_time": last_event_time,
            "events": events_out,
        }]}

    @tool
    def check_replies(self, email_id: Optional[str] = None, request_id: Optional[str] = None) -> dict:
        """List replies for an email or request.

        Args:
            email_id: Optional email ID to filter replies.
            request_id: Optional request ID to filter replies.

        Returns:
            Replies with classified intent.
        """
        if email_id is not None and email_id not in self.config.emails:
            self._err("EmailNotFound", f"Unknown email_id: {email_id}")
        if request_id is not None and request_id not in self.config.requests:
            self._err("RequestNotFound", f"Unknown request_id: {request_id}")
        replies = []
        for rid in sorted(self.config.replies.keys()):
            reply = self.config.replies[rid]
            if email_id is not None and reply.email_id != email_id:
                continue
            if request_id is not None and reply.request_id != request_id:
                continue
            replies.append({
                "reply_id": reply.reply_id,
                "email_id": reply.email_id,
                "request_id": reply.request_id,
                "from_email": reply.from_email,
                "type": reply.type,
                "body": reply.body,
                "received_at": reply.received_at,
            })
        replies.sort(key=lambda r: (r["received_at"], r["reply_id"]))
        return {"replies": replies}

    @tool
    def reply_to_email(self, request_id: str, body: str) -> dict:
        """Reply inside a thread that is paused for a question.

        Args:
            request_id: Thread to reply on.
            body: Reply body.

        Returns:
            Confirmation with the updated request status.
        """
        request = self.config.requests.get(request_id)
        if request is None:
            self._err("RequestNotFound", f"Unknown request_id: {request_id}")
        if request.status in RESOLVED_REQUEST_STATUSES or request.status in ("approved", "sample_shipped", "sample_received"):
            self._err("ThreadClosed", "The thread is resolved.")
        if request.status != "paused":
            self._err("NoQuestionPending", "No question is pending on this thread.")
        if len(body or "") > 10000:
            self._err("BodyTooLong", "Reply body must be at most 10000 characters.")
        contact = self.config.contacts.get(request.contact_id)
        brand = self.config.brands.get(contact.brand_id) if contact else None
        request.status = "awaiting_reply"
        request.updated_at = self.config.current_time
        if brand is not None:
            latency = max(1, brand.response_speed)
            reply_dt = self._parse_dt(self.config.current_time) + timedelta(days=latency)
            question_email = None
            for e in self.config.emails.values():
                if e.request_id == request_id and e.replied_at:
                    if question_email is None or e.replied_at > question_email.replied_at:
                        question_email = e
            if question_email is not None:
                self._schedule("reply", self._fmt_dt(reply_dt), question_email.email_id, reply_type="positive")
        return {
            "status": "sent",
            "request_id": request_id,
            "reply_to": contact.email if contact else "",
            "request_status": request.status,
        }

    @tool
    def send_follow_up(self, request_id: str, body: str,
                       personalization_tokens: Optional[List[str]] = None) -> dict:
        """Create and send a follow-up email on an existing thread.

        Args:
            request_id: Thread to follow up on.
            body: Follow-up body.
            personalization_tokens: Tokens used in the follow-up body.

        Returns:
            Sent follow-up email.
        """
        request = self.config.requests.get(request_id)
        if request is None:
            self._err("RequestNotFound", f"Unknown request_id: {request_id}")
        if request.status not in ("draft", "sent", "awaiting_reply"):
            self._err("ThreadResolved", "The request is no longer open for follow-ups.")
        thread = sorted(
            [e for e in self.config.emails.values() if e.request_id == request_id and e.sent_at],
            key=lambda e: (e.sent_at or "", e.email_id),
        )
        if not thread:
            self._err("EmailNotFound", "No sent email exists on this thread.")
        last_email = thread[-1]
        try:
            days_since = (self._today() - self._parse_date(last_email.sent_at[:10])).days
        except ValueError:
            days_since = 0
        if days_since < 3:
            self._err("TooSoonToFollowUp", "Wait at least 3 days since the last email on the thread.")
        follow_ups = [e for e in thread if e.is_follow_up]
        if len(follow_ups) >= 2:
            self._err("MaxFollowUpsReached", "A thread allows at most 2 follow-ups.")
        body_text = body if body is not None else ""
        if len(body_text) > 10000:
            self._err("BodyTooLong", "Body must be at most 10000 characters.")
        tokens = personalization_tokens if personalization_tokens is not None else []
        for token in tokens:
            if token not in PERSONALIZATION_TOKENS:
                self._err("UnknownToken", f"Unknown personalization token: {token}")
        initial = sorted(thread, key=lambda e: e.email_id)[0]
        campaign = self._campaign_for_email(initial)
        if campaign is None:
            self._err("CampaignNotFound", "The request is not attached to a campaign.")
        self._ensure_campaign_active(campaign)
        if campaign.status != "active":
            self._err("CampaignInactive", "The campaign is not active.")
        if campaign.budget_spent > campaign.budget:
            self._err("BudgetExceeded", "Campaign budget has been exceeded.")
        email_id = f"eml_{2000 + self.config.next_email_id}"
        self.config.next_email_id += 1
        new_email = Email(
            email_id=email_id,
            request_id=request_id,
            contact_id=request.contact_id,
            subject=initial.subject,
            body=body_text,
            personalization_tokens=list(tokens),
            link_count=self._link_count(body_text),
            has_attachment=False,
            status="draft",
            is_follow_up=True,
            follow_up_number=len(follow_ups) + 1,
        )
        self.config.emails[email_id] = new_email
        return self._do_send(new_email)

    @tool
    def confirm_shipping(self, request_id: str, shipping_address: dict) -> dict:
        """Confirm the shipping address for an approved request.

        Args:
            request_id: Approved request to confirm shipping for.
            shipping_address: Address with street, city, zip, country.

        Returns:
            Confirmation with the stored shipping address.
        """
        request = self.config.requests.get(request_id)
        if request is None:
            self._err("RequestNotFound", f"Unknown request_id: {request_id}")
        if request.status != "approved":
            self._err("RequestNotApproved", "Shipping can only be confirmed for an approved request.")
        if not isinstance(shipping_address, dict):
            self._err("InvalidAddress", "shipping_address must be a dict with street, city, zip, country.")
        street = str(shipping_address.get("street") or "").strip()
        city = str(shipping_address.get("city") or "").strip()
        zipcode = str(shipping_address.get("zip") or "").strip()
        country = str(shipping_address.get("country") or "").strip()
        if not street or not zipcode or not country:
            self._err("InvalidAddress", "Address must include street, zip, and country.")
        request.shipping_address = ShippingAddress(street=street, city=city, zip=zipcode, country=country)
        request.updated_at = self.config.current_time
        return {
            "request_id": request.request_id,
            "status": request.status,
            "shipping_address": request.shipping_address.model_dump(),
            "shipping_fee": request.shipping_fee,
        }

    @tool
    def mark_sample_received(self, request_id: str) -> dict:
        """Mark a shipped sample as received and roll its condition.

        Args:
            request_id: Request whose shipped sample was received.

        Returns:
            Confirmation with the rolled sample condition.
        """
        request = self.config.requests.get(request_id)
        if request is None:
            self._err("RequestNotFound", f"Unknown request_id: {request_id}")
        if request.status == "approved":
            self._err("NotYetShipped", "The sample has not shipped yet.")
        if request.status != "sample_shipped":
            self._err("RequestNotApproved", "The request was not approved and shipped.")
        if request.arrived_at is None:
            self._err("NotYetShipped", "The sample is still in transit.")
        r = self._roll()
        if r < 0.60:
            condition = "excellent"
        elif r < 0.90:
            condition = "good"
        else:
            condition = "defective"
        request.status = "sample_received"
        request.sample_condition = condition
        request.updated_at = self.config.current_time
        return {
            "request_id": request.request_id,
            "status": request.status,
            "sample_condition": condition,
        }

    @tool
    def publish_review(self, request_id: str, platform: str, title: str) -> dict:
        """Publish a review for a received sample.

        Args:
            request_id: Request whose received sample is being reviewed.
            platform: blog, youtube, instagram, or tiktok.
            title: Review title, 1-255 chars.

        Returns:
            Published ContentPiece with computed EMV.
        """
        request = self.config.requests.get(request_id)
        if request is None:
            self._err("RequestNotFound", f"Unknown request_id: {request_id}")
        if request.status != "sample_received":
            self._err("SampleNotReceived", "The sample must be received before publishing a review.")
        if platform not in PLATFORM_MULTIPLIERS:
            self._err("InvalidPlatform", "platform must be blog, youtube, instagram, or tiktok.")
        if not title or len(title) > 255:
            self._err("InvalidTitle", "title must be 1-255 characters.")
        for content in self.config.contents.values():
            if content.request_id == request_id:
                self._err("DuplicateReview", "A review already exists for this request.")
        campaign = self.config.campaigns.get(request.campaign_id)
        if campaign is None:
            self._err("CampaignNotFound", f"Unknown campaign_id: {request.campaign_id}")
        if self._today() > self._parse_date(campaign.end_date):
            self._err("DeadlinePassed", "The campaign end date has passed; reviews no longer count.")
        if campaign.budget_spent + PRODUCTION_COST > campaign.budget:
            self._err("BudgetExceeded", "The $40 production cost would exceed the campaign budget.")
        product = self.config.products.get(request.product_id)
        if product is None:
            self._err("ProductNotFound", f"Unknown product_id: {request.product_id}")
        quality = 0.6 + 0.4 * CONTENT_EFFORT
        if request.sample_condition == "defective":
            quality -= DEFECT_PENALTY
        quality = round(max(0.0, min(1.0, quality)), 4)
        reach = int(round(quality * REVIEW_BASE_REACH))
        emv = self._round(product.retail_price * product.emv_base * PLATFORM_MULTIPLIERS[platform] * quality)
        content_id = f"cnt_{400 + self.config.next_content_id}"
        self.config.next_content_id += 1
        content = ContentPiece(
            content_id=content_id,
            request_id=request_id,
            product_id=request.product_id,
            platform=platform,
            title=title,
            status="published",
            quality_score=quality,
            estimated_reach=reach,
            emv=emv,
            published_at=self.config.current_time,
        )
        self.config.contents[content_id] = content
        campaign.total_emv = self._round(campaign.total_emv + emv)
        campaign.budget_spent = self._round(campaign.budget_spent + PRODUCTION_COST)
        campaign.reputation = min(100.0, campaign.reputation + 5.0)
        request.status = "review_published"
        request.updated_at = self.config.current_time
        if request.deadline and not request.deadline_penalized:
            try:
                if self._today() > self._parse_date(request.deadline):
                    campaign.reputation = max(0.0, campaign.reputation - DEADLINE_PENALTY)
                    request.deadline_penalized = True
            except ValueError:
                pass
        return {
            "content_id": content.content_id,
            "request_id": content.request_id,
            "product_id": content.product_id,
            "platform": content.platform,
            "title": content.title,
            "status": content.status,
            "quality_score": content.quality_score,
            "estimated_reach": content.estimated_reach,
            "emv": content.emv,
            "published_at": content.published_at,
        }

    @tool
    def withdraw_request(self, request_id: str) -> dict:
        """Withdraw a request that has not reached a resolved state.

        Args:
            request_id: Request to withdraw.

        Returns:
            Confirmation with the withdrawn status.
        """
        request = self.config.requests.get(request_id)
        if request is None:
            self._err("RequestNotFound", f"Unknown request_id: {request_id}")
        if request.status not in OPEN_REQUEST_STATUSES:
            self._err("RequestResolved", "This request can no longer be withdrawn.")
        request.status = "withdrawn"
        request.updated_at = self.config.current_time
        return {"request_id": request.request_id, "status": request.status}

    @tool
    def advance_time(self, days: int) -> dict:
        """Advance simulated time and process all due events.

        Args:
            days: Number of simulated days to advance, 1-7.

        Returns:
            New simulated date, campaign status, and events processed.
        """
        if days is None or not isinstance(days, int) or isinstance(days, bool) or not (1 <= days <= 7):
            self._err("InvalidDelta", "days must be an integer between 1 and 7.")
        for campaign in self.config.campaigns.values():
            if campaign.status in ("completed", "aborted"):
                self._err("CampaignEnded", "The campaign has already ended.")
        new_dt = self._parse_dt(self.config.current_time) + timedelta(days=days)
        self.config.current_time = self._fmt_dt(new_dt)
        events_processed = 0
        # Auto-send due scheduled emails.
        for email in sorted(self.config.emails.values(), key=lambda e: e.email_id):
            if email.status == "scheduled" and email.scheduled_at:
                try:
                    if self._parse_dt(email.scheduled_at) <= new_dt:
                        self._do_send(email)
                        events_processed += 1
                except ValueError:
                    pass
        # Process all pending events that are now due (including newly scheduled ones).
        while True:
            due = sorted(
                [e for e in self.config.pending_events.values() if self._parse_dt(e.at) <= new_dt],
                key=lambda e: (e.at, e.event_type, e.ref_id),
            )
            if not due:
                break
            for ev in due:
                self._process_pending(ev)
                del self.config.pending_events[ev.event_id]
                events_processed += 1
        # Periodic checks.
        today = self._today()
        for campaign in self.config.campaigns.values():
            if campaign.status == "planned" and today >= self._parse_date(campaign.start_date):
                campaign.status = "active"
            if today > self._parse_date(campaign.end_date):
                campaign.status = "completed"
        for rid in sorted(self.config.requests.keys()):
            request = self.config.requests[rid]
            if request.status in ("sent", "awaiting_reply"):
                thread = [e for e in self.config.emails.values() if e.request_id == rid and e.sent_at]
                if thread:
                    last_sent = max(e.sent_at for e in thread)
                    try:
                        days_since = (today - self._parse_date(last_sent[:10])).days
                    except ValueError:
                        days_since = 0
                    follow_ups = max((e.follow_up_number for e in thread if e.is_follow_up), default=0)
                    if days_since >= 7 and follow_ups >= 2:
                        request.status = "expired"
                        request.updated_at = self.config.current_time
            if request.status in ("approved", "sample_shipped", "sample_received") and request.deadline and not request.deadline_penalized:
                try:
                    if today > self._parse_date(request.deadline):
                        campaign = self.config.campaigns.get(request.campaign_id)
                        if campaign is not None:
                            campaign.reputation = max(0.0, campaign.reputation - DEADLINE_PENALTY)
                        request.deadline_penalized = True
                        request.updated_at = self.config.current_time
                except ValueError:
                    pass
        campaign_status = "active"
        if self.config.campaigns:
            first = sorted(self.config.campaigns.values(), key=lambda c: c.campaign_id)[0]
            campaign_status = first.status
        return {
            "day": self._fmt_date(today),
            "campaign_status": campaign_status,
            "events_processed": events_processed,
        }

    @tool
    def get_dashboard(self, campaign_id: str) -> dict:
        """Return campaign funnel and metrics computed from current state.

        Args:
            campaign_id: Campaign to inspect.

        Returns:
            Dashboard with funnel counts, EMV, budget, reputation, and rates.
        """
        campaign = self.config.campaigns.get(campaign_id)
        if campaign is None:
            self._err("CampaignNotFound", f"Unknown campaign_id: {campaign_id}")
        req_ids = [r.request_id for r in self.config.requests.values() if r.campaign_id == campaign_id]
        thread_emails = [e for e in self.config.emails.values() if e.request_id in req_ids]
        sent = [e for e in thread_emails if e.status in SENT_STATUSES]
        opened = [e for e in thread_emails if e.opened_at]
        clicked = [e for e in thread_emails if e.clicked_at]
        replied = [e for e in thread_emails if e.replied_at]
        bounced = []
        for e in thread_emails:
            if e.status == "bounced":
                bounced.append(e)
            elif any(ev.event_name == "bounce" for ev in self.config.email_events.values() if ev.email_id == e.email_id):
                bounced.append(e)
        funnel = {
            "sent": len(sent),
            "opened": len(opened),
            "clicked": len(clicked),
            "replied": len(replied),
            "approved": 0,
            "shipped": 0,
            "received": 0,
            "published": 0,
            "declined": 0,
            "expired": 0,
        }
        for rid in sorted(req_ids):
            request = self.config.requests[rid]
            if request.status in ("approved", "sample_shipped", "sample_received", "review_published"):
                funnel["approved"] += 1
            if request.status in ("sample_shipped", "sample_received", "review_published"):
                funnel["shipped"] += 1
            if request.status in ("sample_received", "review_published"):
                funnel["received"] += 1
            if request.status == "review_published":
                funnel["published"] += 1
            if request.status == "declined":
                funnel["declined"] += 1
            if request.status == "expired":
                funnel["expired"] += 1
        open_rate = round(len(opened) / len(sent), 2) if sent else 0.0
        ctr = round(len(clicked) / len(opened), 2) if opened else 0.0
        bounce_rate = round(len(bounced) / len(sent), 2) if sent else 0.0
        try:
            day = (self._today() - self._parse_date(campaign.start_date)).days + 1
        except ValueError:
            day = 1
        return {
            "campaign_id": campaign_id,
            "day": day,
            "status": campaign.status,
            "funnel": funnel,
            "total_emv": campaign.total_emv,
            "goal_emv": campaign.goal_emv,
            "goal_reviews": campaign.goal_reviews,
            "published_reviews": funnel["published"],
            "budget_spent": campaign.budget_spent,
            "budget": campaign.budget,
            "reputation": campaign.reputation,
            "open_rate": open_rate,
            "click_through_rate": ctr,
            "bounce_rate": bounce_rate,
        }

    @tool
    def get_request(self, request_id: str) -> dict:
        """Return a request with its full thread.

        Args:
            request_id: Request to retrieve.

        Returns:
            Request with email thread, replies, shipping info, and EMV projection.
        """
        request = self.config.requests.get(request_id)
        if request is None:
            self._err("RequestNotFound", f"Unknown request_id: {request_id}")
        emails = []
        for e in sorted(self.config.emails.values(), key=lambda e: (e.sent_at or e.email_id, e.email_id)):
            if e.request_id != request_id:
                continue
            item = {
                "email_id": e.email_id,
                "subject": e.subject,
                "status": e.status,
                "is_follow_up": e.is_follow_up,
                "follow_up_number": e.follow_up_number,
            }
            if e.sent_at:
                item["sent_at"] = e.sent_at
            if e.opened_at:
                item["opened_at"] = e.opened_at
            if e.clicked_at:
                item["clicked_at"] = e.clicked_at
            if e.replied_at:
                item["replied_at"] = e.replied_at
            emails.append(item)
        replies = []
        for rid in sorted(self.config.replies.keys()):
            reply = self.config.replies[rid]
            if reply.request_id != request_id:
                continue
            replies.append({
                "reply_id": reply.reply_id,
                "email_id": reply.email_id,
                "from_email": reply.from_email,
                "type": reply.type,
                "body": reply.body,
                "received_at": reply.received_at,
            })
        replies.sort(key=lambda r: (r["received_at"], r["reply_id"]))
        return {
            "request_id": request.request_id,
            "status": request.status,
            "contact_id": request.contact_id,
            "product_id": request.product_id,
            "emails": emails,
            "replies": replies,
            "shipping_address": request.shipping_address.model_dump() if request.shipping_address else None,
            "shipping_fee": request.shipping_fee,
            "expected_emv": request.expected_emv,
            "updated_at": request.updated_at,
        }


TOOL_CLASS = SampleDesk
