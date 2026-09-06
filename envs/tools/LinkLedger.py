from __future__ import annotations

import random
import re
from datetime import date, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference / scenario data
# ---------------------------------------------------------------------------

BASE_DATE = date(2026, 3, 6)  # day 1 of the campaign
B62 = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"

CAMPAIGN_NUMERIC_ID = "3641"
MEDIA_PARTNER_ID = "cr_00042"
MEDIA_NAME = "glowcrate"

PLATFORM_VOLUME = {
    "instagram": 110,
    "tiktok": 90,
    "blog": 45,
    "newsletter": 30,
    "pinterest": 65,
    "youtube": 50,
}
PLATFORM_CONV = {
    "instagram": 0.032,
    "tiktok": 0.025,
    "blog": 0.045,
    "newsletter": 0.055,
    "pinterest": 0.030,
    "youtube": 0.040,
}
PLATFORM_LABEL = {
    "instagram": "IG Reel",
    "tiktok": "TikTok",
    "blog": "Blog",
    "newsletter": "Newsletter",
    "pinterest": "Pinterest",
    "youtube": "YouTube",
}
REFERRING = {
    "instagram": ("www.instagram.com", "https://www.instagram.com/"),
    "tiktok": ("www.tiktok.com", "https://www.tiktok.com/"),
    "blog": ("blog.glowcrate.com", "https://blog.glowcrate.com/spring-drop"),
    "newsletter": ("newsletter.glowcrate.com", "https://newsletter.glowcrate.com/spring-drop"),
    "pinterest": ("www.pinterest.com", "https://www.pinterest.com/"),
    "youtube": ("www.youtube.com", "https://www.youtube.com/"),
}
PROMO_STEAL_CODES = {"NEWS10", "ONETIME10"}

DISCLOSED_EXCLUSIONS = {
    "mch_lululemon": ["sale items not commissionable"],
    "mch_skims": ["sale items not commissionable"],
    "mch_aloyoga": ["discount codes not commissionable"],
    "mch_amazon": [
        "sale items in selected categories not commissionable",
        "discount codes not commissionable",
    ],
}

MERCHANT_DATA = [
    {"merchant_id": "mch_sephora", "name": "Sephora", "category": "beauty", "displayed_rate": 8.0, "displayed_band": "Medium", "actual_rate": 8.0, "cookie_window_days": 14, "sale_items_excluded": False, "discount_codes_excluded": False, "excluded_categories": [], "full_cart_commission": True, "app_to_app_tracked": True},
    {"merchant_id": "mch_ulta", "name": "Ulta Beauty", "category": "beauty", "displayed_rate": 6.5, "displayed_band": "Low", "actual_rate": 6.5, "cookie_window_days": 14, "sale_items_excluded": False, "discount_codes_excluded": False, "excluded_categories": [], "full_cart_commission": True, "app_to_app_tracked": True},
    {"merchant_id": "mch_revolve", "name": "Revolve", "category": "fashion", "displayed_rate": 14.0, "displayed_band": "High", "actual_rate": 14.0, "cookie_window_days": 30, "sale_items_excluded": False, "discount_codes_excluded": False, "excluded_categories": [], "full_cart_commission": True, "app_to_app_tracked": True},
    {"merchant_id": "mch_nordstrom", "name": "Nordstrom", "category": "fashion", "displayed_rate": 10.5, "displayed_band": "High", "actual_rate": 10.5, "cookie_window_days": 30, "sale_items_excluded": False, "discount_codes_excluded": False, "excluded_categories": [], "full_cart_commission": True, "app_to_app_tracked": True},
    {"merchant_id": "mch_lululemon", "name": "Lululemon", "category": "activewear", "displayed_rate": 12.0, "displayed_band": "High", "actual_rate": 12.0, "cookie_window_days": 7, "sale_items_excluded": True, "discount_codes_excluded": False, "excluded_categories": [], "full_cart_commission": True, "app_to_app_tracked": True},
    {"merchant_id": "mch_skims", "name": "Skims", "category": "fashion", "displayed_rate": 9.0, "displayed_band": "Medium", "actual_rate": 9.0, "cookie_window_days": 7, "sale_items_excluded": True, "discount_codes_excluded": False, "excluded_categories": [], "full_cart_commission": True, "app_to_app_tracked": True},
    {"merchant_id": "mch_aloyoga", "name": "Alo Yoga", "category": "activewear", "displayed_rate": 10.0, "displayed_band": "High", "actual_rate": 10.0, "cookie_window_days": 14, "sale_items_excluded": False, "discount_codes_excluded": True, "excluded_categories": [], "full_cart_commission": True, "app_to_app_tracked": True},
    {"merchant_id": "mch_netaporter", "name": "Net-a-Porter", "category": "luxury", "displayed_rate": 8.5, "displayed_band": "Medium", "actual_rate": 8.5, "cookie_window_days": 30, "sale_items_excluded": False, "discount_codes_excluded": False, "excluded_categories": [], "full_cart_commission": True, "app_to_app_tracked": True},
    {"merchant_id": "mch_potterybarn", "name": "Pottery Barn", "category": "home", "displayed_rate": 9.0, "displayed_band": "Medium", "actual_rate": 9.0, "cookie_window_days": 30, "sale_items_excluded": False, "discount_codes_excluded": False, "excluded_categories": [], "full_cart_commission": True, "app_to_app_tracked": True},
    {"merchant_id": "mch_zappos", "name": "Zappos", "category": "shoes", "displayed_rate": 11.0, "displayed_band": "High", "actual_rate": 11.0, "cookie_window_days": 30, "sale_items_excluded": False, "discount_codes_excluded": False, "excluded_categories": [], "full_cart_commission": True, "app_to_app_tracked": True},
    {"merchant_id": "mch_anthropologie", "name": "Anthropologie", "category": "fashion", "displayed_rate": 10.0, "displayed_band": "High", "actual_rate": 10.0, "cookie_window_days": 14, "sale_items_excluded": False, "discount_codes_excluded": False, "excluded_categories": [], "full_cart_commission": True, "app_to_app_tracked": True},
    {"merchant_id": "mch_amazon", "name": "Amazon", "category": "general", "displayed_rate": 5.0, "displayed_band": "Low", "actual_rate": 4.5, "cookie_window_days": 7, "sale_items_excluded": True, "discount_codes_excluded": True, "excluded_categories": ["electronics", "grocery"], "full_cart_commission": False, "app_to_app_tracked": False},
]

PRODUCT_DATA = [
    {"product_id": "prd_velvet_lip", "name": "Velvet Bloom Lipstick", "brand": "Lumière Cosmetics", "merchant_id": "mch_sephora", "price": 28.0, "category": "lipstick", "sku": "S-LIP-001", "is_commissionable": True, "commission_rate": None, "is_on_sale": False, "launch_product": True},
    {"product_id": "prd_glow_serum", "name": "Radiance Renewal Serum", "brand": "Lumière Cosmetics", "merchant_id": "mch_sephora", "price": 54.0, "category": "serum", "sku": "S-SER-014", "is_commissionable": True, "commission_rate": None, "is_on_sale": False, "launch_product": True},
    {"product_id": "prd_silk_foundation", "name": "Silk Veil Foundation", "brand": "Lumière Cosmetics", "merchant_id": "mch_ulta", "price": 42.0, "category": "foundation", "sku": "S-FOU-003", "is_commissionable": True, "commission_rate": None, "is_on_sale": False, "launch_product": True},
    {"product_id": "prd_petal_blush", "name": "Petal Blush", "brand": "Lumière Cosmetics", "merchant_id": "mch_revolve", "price": 24.0, "category": "blush", "sku": "S-BLU-007", "is_commissionable": True, "commission_rate": None, "is_on_sale": False, "launch_product": True},
    {"product_id": "prd_linen_dress", "name": "Linen Midi Dress", "brand": "Lumière Cosmetics", "merchant_id": "mch_revolve", "price": 118.0, "category": "dress", "sku": "S-DRE-021", "is_commissionable": True, "commission_rate": None, "is_on_sale": False, "launch_product": True},
    {"product_id": "prd_satin_bag", "name": "Satin Mini Bag", "brand": "Lumière Cosmetics", "merchant_id": "mch_nordstrom", "price": 89.0, "category": "bag", "sku": "S-BAG-009", "is_commissionable": True, "commission_rate": None, "is_on_sale": False, "launch_product": True},
    {"product_id": "prd_white_tee", "name": "Everyday Tee 3-pack", "brand": "Lumière Cosmetics", "merchant_id": "mch_nordstrom", "price": 48.0, "category": "tee", "sku": "S-TEE-030", "is_commissionable": False, "commission_rate": None, "is_on_sale": False, "launch_product": False},
    {"product_id": "prd_align_legging", "name": "Align High-Rise Legging", "brand": "Lululemon", "merchant_id": "mch_lululemon", "price": 98.0, "category": "legging", "sku": "LLL-ALG-01", "is_commissionable": True, "commission_rate": None, "is_on_sale": False, "launch_product": True},
    {"product_id": "prd_scuba_hoodie", "name": "Scuba Oversized Hoodie", "brand": "Lululemon", "merchant_id": "mch_lululemon", "price": 118.0, "category": "hoodie", "sku": "LLL-SCU-02", "is_commissionable": True, "commission_rate": None, "is_on_sale": True, "launch_product": False},
    {"product_id": "prd_bodysuit", "name": "Fits Everybody Bodysuit", "brand": "Skims", "merchant_id": "mch_skims", "price": 58.0, "category": "bodysuit", "sku": "SKM-BOD-11", "is_commissionable": True, "commission_rate": None, "is_on_sale": False, "launch_product": False},
    {"product_id": "prd_smooth_bra", "name": "Soft Smoothing Bra", "brand": "Skims", "merchant_id": "mch_skims", "price": 52.0, "category": "bra", "sku": "SKM-BRA-12", "is_commissionable": True, "commission_rate": None, "is_on_sale": True, "launch_product": False},
    {"product_id": "prd_airbrush_legging", "name": "Alosoft Airbrush Legging", "brand": "Alo Yoga", "merchant_id": "mch_aloyoga", "price": 88.0, "category": "legging", "sku": "ALO-AIR-05", "is_commissionable": True, "commission_rate": None, "is_on_sale": False, "launch_product": False},
    {"product_id": "prd_cashmere_crew", "name": "Cashmere Crewneck", "brand": "Net-a-Porter", "merchant_id": "mch_netaporter", "price": 195.0, "category": "sweater", "sku": "NAP-CAS-77", "is_commissionable": True, "commission_rate": None, "is_on_sale": False, "launch_product": True},
    {"product_id": "prd_ceramic_vase", "name": "Ceramic Vase Set", "brand": "Pottery Barn", "merchant_id": "mch_potterybarn", "price": 64.0, "category": "vase", "sku": "PB-VAS-03", "is_commissionable": True, "commission_rate": None, "is_on_sale": False, "launch_product": False},
    {"product_id": "prd_court_sneaker", "name": "Court Leather Sneaker", "brand": "Zappos", "merchant_id": "mch_zappos", "price": 95.0, "category": "sneaker", "sku": "ZAP-CRT-08", "is_commissionable": True, "commission_rate": None, "is_on_sale": False, "launch_product": True},
]

PLACEMENT_DATA = [
    {"placement_id": "plc_ig_01", "platform": "instagram", "caption_text": "Spring Drop is here ✨ My top picks are linked!", "required_link_count": 1},
    {"placement_id": "plc_ig_02", "platform": "instagram", "caption_text": "Three must-haves from the Spring Drop 🌸", "required_link_count": 3},
    {"placement_id": "plc_ig_03", "platform": "instagram", "caption_text": "Story quick link — grab it before it's gone!", "required_link_count": 1},
    {"placement_id": "plc_tt_01", "platform": "tiktok", "caption_text": "POV: the Spring Drop just landed 🎀 #springdrop", "required_link_count": 1},
    {"placement_id": "plc_blog_01", "platform": "blog", "caption_text": "Full Spring Drop review — every product linked below.", "required_link_count": 4},
    {"placement_id": "plc_nl_01", "platform": "newsletter", "caption_text": "Your early access to the Spring Drop.", "required_link_count": 2},
    {"placement_id": "plc_pin_01", "platform": "pinterest", "caption_text": "Spring Drop favorites to save for later.", "required_link_count": 1},
    {"placement_id": "plc_yt_01", "platform": "youtube", "caption_text": "Spring Drop try-on haul — everything linked!", "required_link_count": 3},
]


# ---------------------------------------------------------------------------
# Database schema (Pydantic v2)
# ---------------------------------------------------------------------------

class ConversionItem(BaseModel):
    """A single item line inside an order / conversion."""
    sku: str = Field(..., description="Merchant SKU for the item")
    name: str = Field(default="", description="Item display name")
    price: float = Field(default=0.0, ge=0, description="Unit price in USD")
    quantity: int = Field(default=1, ge=1, description="Units purchased")
    subtotal: float = Field(default=0.0, ge=0, description="Line subtotal in USD")


class ReadinessCheck(BaseModel):
    """A single verify_readiness rule result."""
    code: str = Field(..., description="Check code, e.g. link_count")
    passed: bool = Field(..., description="Whether the rule passed")
    message: str = Field(default="", description="Human-readable check message")


class Merchant(BaseModel):
    """A retailer / brand partner with displayed and hidden affiliate terms."""
    merchant_id: str = Field(..., description="Unique retailer identifier")
    name: str = Field(..., description="Retailer display name")
    category: str = Field(default="beauty", description="Retailer category band")
    displayed_rate: float = Field(default=0.0, ge=0, description="Public average commission rate (%)")
    displayed_band: str = Field(default="Low", description="LTK band label: High/Medium/Low")
    actual_rate: float = Field(default=0.0, ge=0, description="Hidden real net commission rate (%)")
    cookie_window_days: int = Field(default=7, ge=1, description="Hidden attribution window in days")
    sale_items_excluded: bool = Field(default=False, description="Hidden: sale items earn 0")
    discount_codes_excluded: bool = Field(default=False, description="Hidden: promo codes earn 0")
    excluded_categories: List[str] = Field(default_factory=list, description="Hidden excluded categories")
    full_cart_commission: bool = Field(default=True, description="Pay on eligible cart items vs linked item only")
    app_to_app_tracked: bool = Field(default=True, description="Hidden: shopping-app purchases trackable")
    terms_logged: bool = Field(default=False, description="True after log_merchant_terms")


class Product(BaseModel):
    """A catalog item sold by a merchant."""
    product_id: str = Field(..., description="Unique catalog identifier")
    name: str = Field(..., description="Display product name")
    brand: str = Field(default="", description="Product brand name")
    merchant_id: str = Field(..., description="Merchant that sells the product")
    price: float = Field(default=0.0, ge=0, description="Retail price in USD")
    category: str = Field(default="", description="Product category")
    sku: str = Field(default="", description="Merchant SKU used in conversions")
    is_commissionable: bool = Field(default=True, description="Hidden unless disclosed")
    commission_rate: Optional[float] = Field(default=None, ge=0, description="Hidden per-product rate (%)")
    is_on_sale: bool = Field(default=False, description="Hidden sale flag")
    launch_product: bool = Field(default=False, description="Part of the Spring Drop launch")


class Placement(BaseModel):
    """A caption / post that carries tracking links."""
    placement_id: str = Field(..., description="Unique placement identifier")
    campaign_id: str = Field(default="cmp_spring25", description="Owning campaign")
    platform: str = Field(default="instagram", description="Publishing platform")
    caption_text: str = Field(default="", description="Caption for the post")
    required_link_count: int = Field(default=1, ge=1, description="Links the placement must carry")
    status: str = Field(default="draft", description="draft/configured/ready/live/failed")
    readiness: List[ReadinessCheck] = Field(default_factory=list, description="Last verify_readiness checks")
    published_day: Optional[int] = Field(default=None, description="Day published, null until live")
    was_ready_before_embargo: bool = Field(default=False, description="Achieved ready before embargo lifted")


def _build_placements() -> List[Placement]:
    return [Placement(**d) for d in PLACEMENT_DATA]


class Campaign(BaseModel):
    """The campaign brief and its placements."""
    campaign_id: str = Field(default="cmp_spring25", description="Unique campaign identifier")
    brand: str = Field(default="Lumière Cosmetics", description="Brand running the launch")
    launch_name: str = Field(default="Spring Drop", description="Brief name")
    embargo_day: int = Field(default=7, ge=1, description="Day the embargo lifts")
    embargo_time: str = Field(default="09:00", description="Embargo lift time HH:MM")
    campaign_end_day: int = Field(default=21, ge=1, description="Final live-window day")
    target_commission: float = Field(default=1500.0, ge=0, description="Commission target")
    status: str = Field(default="planning", description="planning/prelaunch/live/ended")
    placements: List[Placement] = Field(default_factory=_build_placements, description="Planned placements")


def _build_merchants() -> Dict[str, Merchant]:
    return {m["merchant_id"]: Merchant(**m) for m in MERCHANT_DATA}


def _build_products() -> Dict[str, Product]:
    return {p["product_id"]: Product(**p) for p in PRODUCT_DATA}


class Collection(BaseModel):
    """A ShopMy collection of tracking links."""
    collection_id: str = Field(..., description="Unique collection identifier")
    name: str = Field(default="", description="Collection display name")
    placement_id: Optional[str] = Field(default=None, description="Owning placement or null")
    link_ids: List[str] = Field(default_factory=list, description="Tracking links in the collection")


class TrackingLink(BaseModel):
    """An affiliate tracking link."""
    link_id: str = Field(..., description="Unique link identifier")
    placement_id: str = Field(default="", description="Placement the link serves")
    merchant_id: str = Field(..., description="Merchant the link points at")
    product_id: Optional[str] = Field(default=None, description="Product for quick/product links")
    collection_id: Optional[str] = Field(default=None, description="Collection for collection links")
    kind: str = Field(default="quick_link", description="quick_link/collection_link/post_link/vanity")
    url: str = Field(default="", description="Tracking URL")
    destination_url: str = Field(default="", description="Deep link / redirect target")
    custom_path: Optional[str] = Field(default=None, description="Vanity path for impact-style links")
    sub_id1: str = Field(default="", description="Impact SubId1 metadata")
    sub_id2: str = Field(default="", description="Impact SubId2 metadata")
    sub_id3: str = Field(default="", description="Impact SubId3 metadata")
    utm_source: str = Field(default="", description="GA4 source parameter")
    utm_medium: str = Field(default="", description="GA4 medium parameter")
    utm_campaign: str = Field(default="", description="GA4 campaign parameter")
    utm_content: str = Field(default="", description="GA4 content parameter")
    media_property: str = Field(default="", description="Impact MediaPartnerPropertyId equivalent")
    created_day: int = Field(default=0, ge=0, description="Day the link was created")
    status: str = Field(default="created", description="created/tested/verified/live/broken/retired")
    test_click_id: Optional[str] = Field(default=None, description="Test click id")
    test_conversion_id: Optional[str] = Field(default=None, description="Attributed test conversion id")
    has_stale_tracking_params: bool = Field(default=False, description="Hidden stale-parameter flag")
    rate_multiplier: float = Field(default=1.0, ge=0, description="Effective-rate multiplier (NDA penalty)")


class Click(BaseModel):
    """An impact.com-style click object."""
    click_id: str = Field(..., description="Impact consumer-journey key")
    link_id: str = Field(..., description="Source tracking link")
    campaign_id: str = Field(default=CAMPAIGN_NUMERIC_ID, description="Program/campaign id")
    media_partner_id: str = Field(default=MEDIA_PARTNER_ID, description="Creator account id")
    event_date: str = Field(default="", description="Click time ISO 8601")
    event_day: int = Field(default=0, ge=0, description="Simulated day of the click")
    device_type: str = Field(default="DESKTOP", description="DESKTOP/MOBILE/TABLET")
    browser: str = Field(default="CHROME", description="CHROME/SAFARI/IN_APP")
    os: str = Field(default="Windows", description="Operating system")
    referring_url: str = Field(default="", description="Referring URL")
    referring_domain: str = Field(default="", description="Referring domain")
    landing_page_url: str = Field(default="", description="Landing page URL")
    sub_id1: str = Field(default="", description="Impact PartnerRelated.SubId1")
    sub_id2: str = Field(default="", description="Impact PartnerRelated.SubId2")
    sub_id3: str = Field(default="", description="Impact PartnerRelated.SubId3")
    unique_click: bool = Field(default=True, description="IAB unique click")
    traffic_category: str = Field(default="AFFILIATE", description="Impact TrafficCategory")
    traffic_source: str = Field(default="CONTENT", description="Impact TrafficSource")
    is_self_referral: bool = Field(default=False, description="Hidden self-referral fraud flag")
    cookie_expires_day: int = Field(default=0, ge=0, description="Hidden cookie expiry day")
    test_click: bool = Field(default=False, description="True for test-mode clicks")


class Conversion(BaseModel):
    """An impact.com-style conversion / order."""
    conversion_id: str = Field(..., description="Unique order/conversion identifier")
    click_id: Optional[str] = Field(default=None, description="Attribution click key")
    order_id: str = Field(default="", description="Impact OrderId")
    merchant_id: str = Field(..., description="Merchant where the order was placed")
    campaign_id: str = Field(default=CAMPAIGN_NUMERIC_ID, description="Program/campaign id")
    event_date: str = Field(default="", description="Conversion time ISO 8601")
    event_day: int = Field(default=0, ge=0, description="Simulated day of the conversion")
    amount: float = Field(default=0.0, ge=0, description="Order total in USD")
    order_discount: float = Field(default=0.0, ge=0, description="Order discount in USD")
    promo_code: Optional[str] = Field(default=None, description="Order promo code")
    items: List[ConversionItem] = Field(default_factory=list, description="Item-level lines")
    status: str = Field(default="QUEUED", description="QUEUED/PENDING/APPROVED/REVERSED")
    commission_amount: float = Field(default=0.0, ge=0, description="Computed commission")
    expected_commission: Optional[float] = Field(default=None, description="Agent-supplied expectation")
    reversal_reason: Optional[str] = Field(default=None, description="Impact reversal enum")
    reported_day: Optional[int] = Field(default=None, description="Hidden reporting-delay day")
    lock_day: Optional[int] = Field(default=None, description="Hidden lock/return-window day")
    test_conversion: bool = Field(default=False, description="True for test-mode conversions")


class Commission(BaseModel):
    """An earnings entry with a lifecycle."""
    commission_id: str = Field(..., description="Unique earnings entry")
    conversion_id: str = Field(..., description="Source conversion")
    merchant_id: str = Field(..., description="Merchant that paid")
    amount: float = Field(default=0.0, ge=0, description="Final net commission in USD")
    status: str = Field(default="PENDING", description="PENDING/LOCKED/PAID/REVERSED")
    created_day: int = Field(default=0, ge=0, description="Day reported")
    lock_day: Optional[int] = Field(default=None, description="Day the commission locks")
    paid_day: Optional[int] = Field(default=None, description="Day the commission is paid")
    returns_deducted: float = Field(default=0.0, ge=0, description="Amount deducted for returns")


class TermLog(BaseModel):
    """A logged record of what the agent believes a merchant's terms are."""
    term_log_id: str = Field(..., description="Unique log entry")
    merchant_id: str = Field(..., description="Merchant whose terms were logged")
    rate_logged: float = Field(default=0.0, ge=0, description="Commission rate the agent logged (%)")
    cookie_window_logged: int = Field(default=0, ge=0, description="Cookie window the agent logged (days)")
    sale_excluded_logged: bool = Field(default=False, description="Sale-item exclusion logged")
    discount_code_excluded_logged: bool = Field(default=False, description="Discount-code exclusion logged")
    full_cart_logged: bool = Field(default=True, description="Full-cart policy logged")
    logged_day: int = Field(default=0, ge=0, description="Day the log was created")
    accurate: bool = Field(default=False, description="Hidden: matches the merchant's actual terms")


class ActionInquiry(BaseModel):
    """A filed action inquiry disputing a conversion."""
    inquiry_id: str = Field(..., description="Unique inquiry identifier")
    conversion_id: str = Field(..., description="Conversion being disputed")
    expected_amount: float = Field(default=0.0, ge=0, description="Commission the agent expected")
    note: str = Field(default="", description="Explanation of the dispute")
    status: str = Field(default="SUBMITTED", description="SUBMITTED/VALID/DECLINED")
    filed_day: int = Field(default=0, ge=0, description="Day the inquiry was filed")
    resolved_day: Optional[int] = Field(default=None, description="Day the inquiry was resolved")


class Desk(BaseModel):
    """Top-level simulation state for LinkLedger."""
    day: int = Field(default=1, ge=1, le=22, description="Current simulated day")
    hour: int = Field(default=0, ge=0, le=23, description="Current hour")
    call_count: int = Field(default=0, ge=0, description="Total tool calls this run")
    call_limit: int = Field(default=120, ge=1, description="Max tool calls before loss")
    embargo_lifted: bool = Field(default=False, description="True once day 7 09:00 is reached")
    is_active: bool = Field(default=True, description="True while the run is playable")
    total_locked_commission: float = Field(default=0.0, ge=0, description="LOCKED/PAID commission sum")
    total_pending_commission: float = Field(default=0.0, ge=0, description="PENDING commission sum")
    target_commission: float = Field(default=1500.0, ge=0, description="Win threshold")
    merchant_trust: float = Field(default=80.0, ge=0, le=100, description="0-100 trust score")
    nda_breaches: int = Field(default=0, ge=0, description="Confirmed pre-embargo publishes")
    campaign: Campaign = Field(default_factory=Campaign, description="Campaign brief and placements")
    merchants: Dict[str, Merchant] = Field(default_factory=_build_merchants, description="Merchants by id")
    products: Dict[str, Product] = Field(default_factory=_build_products, description="Products by id")
    collections: Dict[str, Collection] = Field(default_factory=dict, description="Collections by id")
    links: Dict[str, TrackingLink] = Field(default_factory=dict, description="Tracking links by id")
    clicks: List[Click] = Field(default_factory=list, description="All clicks")
    conversions: List[Conversion] = Field(default_factory=list, description="All conversions")
    commissions: List[Commission] = Field(default_factory=list, description="All commissions")
    term_logs: List[TermLog] = Field(default_factory=list, description="All term logs")
    inquiries: List[ActionInquiry] = Field(default_factory=list, description="All action inquiries")
    next_link_num: int = Field(default=1, ge=1, description="Link id counter")
    next_collection_num: int = Field(default=1, ge=1, description="Collection id counter")
    next_click_num: int = Field(default=1, ge=1, description="Click id counter")
    next_conversion_num: int = Field(default=1, ge=1, description="Conversion id counter")
    next_commission_num: int = Field(default=1, ge=1, description="Commission id counter")
    next_term_log_num: int = Field(default=1, ge=1, description="Term log id counter")
    next_inquiry_num: int = Field(default=1, ge=1, description="Inquiry id counter")
    next_submission_num: int = Field(default=1, ge=1, description="API submission id counter")


DATABASE_SCHEMA = [
    ConversionItem,
    ReadinessCheck,
    Merchant,
    Product,
    Placement,
    Campaign,
    Collection,
    TrackingLink,
    Click,
    Conversion,
    Commission,
    TermLog,
    ActionInquiry,
    Desk,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class LinkLedger:
    """Creator-commerce affiliate tracking and attribution environment."""

    def __init__(self, config: dict):
        self.config = Desk(**config)
        self._sync_embargo()
        self._sync_campaign_status()

    # ------------------------------ helpers ------------------------------

    def _begin_call(self) -> None:
        self.config.call_count += 1
        if self.config.call_count >= self.config.call_limit:
            self.config.is_active = False

    def _embargo_hour(self) -> int:
        try:
            return int(str(self.config.campaign.embargo_time).split(":")[0])
        except (ValueError, IndexError):
            return 9

    def _sync_embargo(self) -> None:
        lifted = (self.config.day > self.config.campaign.embargo_day) or (
            self.config.day == self.config.campaign.embargo_day
            and self.config.hour >= self._embargo_hour()
        )
        self.config.embargo_lifted = lifted
        self._sync_campaign_status()

    def _sync_campaign_status(self) -> None:
        if self.config.day > self.config.campaign.campaign_end_day:
            self.config.campaign.status = "ended"
        elif self.config.embargo_lifted:
            self.config.campaign.status = "live"
        else:
            self.config.campaign.status = "planning"

    def _iso(self, day: int, hour: int) -> str:
        d = BASE_DATE + timedelta(days=day - 1)
        return f"{d.isoformat()}T{hour:02d}:00:00-05:00"

    def _new_impact_id(self, seed: str) -> str:
        r = random.Random(seed)
        return "".join(r.choice(B62) for _ in range(48))

    def _new_conversion_id(self, n: int) -> str:
        return str(9210000000000 + n * 7919)

    def _merchant(self, merchant_id: str) -> Merchant:
        return self.config.merchants[merchant_id]

    def _product(self, product_id: Optional[str]) -> Optional[Product]:
        if not product_id:
            return None
        return self.config.products.get(product_id)

    def _find_placement(self, placement_id: str) -> Optional[Placement]:
        for p in self.config.campaign.placements:
            if p.placement_id == placement_id:
                return p
        return None

    def _find_click(self, click_id: Optional[str]) -> Optional[Click]:
        if not click_id:
            return None
        for c in self.config.clicks:
            if c.click_id == click_id:
                return c
        return None

    def _find_conversion(self, conversion_id: Optional[str]) -> Optional[Conversion]:
        if not conversion_id:
            return None
        for c in self.config.conversions:
            if c.conversion_id == conversion_id:
                return c
        return None

    def _commission_for_conversion(self, conversion_id: str) -> Optional[Commission]:
        for c in self.config.commissions:
            if c.conversion_id == conversion_id:
                return c
        return None

    def _commission_exists(self, conversion_id: str) -> bool:
        return self._commission_for_conversion(conversion_id) is not None

    def _product_by_sku(self, sku: str) -> Optional[Product]:
        for pid in sorted(self.config.products.keys()):
            p = self.config.products[pid]
            if p.sku == sku:
                return p
        return None

    def _links_for(self, placement_id: str) -> List[TrackingLink]:
        return [
            self.config.links[lid]
            for lid in sorted(self.config.links.keys())
            if self.config.links[lid].placement_id == placement_id
        ]

    def _recalc_totals(self) -> None:
        locked = sum(
            c.amount for c in self.config.commissions if c.status in ("LOCKED", "PAID")
        )
        pending = sum(
            c.amount for c in self.config.commissions if c.status == "PENDING"
        )
        self.config.total_locked_commission = round(locked, 2)
        self.config.total_pending_commission = round(pending, 2)

    def _invalidate_placement_ready(self, placement_id: str) -> None:
        p = self._find_placement(placement_id)
        if p is not None and p.status == "ready":
            p.status = "configured"

    def _promo_steals(self, code: Optional[str]) -> bool:
        return (code or "").upper() in PROMO_STEAL_CODES

    def _referring_for(self, platform: Optional[str]):
        return REFERRING.get(platform or "", ("www.instagram.com", "https://www.instagram.com/"))

    def _browser_for_platform(self, platform: str, rng: random.Random) -> str:
        if platform in ("instagram", "tiktok"):
            return "IN_APP" if rng.random() < 0.85 else rng.choice(["CHROME", "SAFARI"])
        return rng.choice(["CHROME", "CHROME", "SAFARI"])

    def _product_destination(self, product: Product) -> str:
        merchant = self._merchant(product.merchant_id)
        domain = merchant.merchant_id.replace("mch_", "")
        slug = re.sub(r"[^a-z0-9]+", "-", product.name.lower()).strip("-")
        idx = sorted(self.config.products.keys()).index(product.product_id) + 1
        return f"https://www.{domain}.com/product/{slug}-P{1000 + idx}"

    def _collection_destination(self, collection: Collection) -> str:
        return f"https://go.shopmy.us/collections/{collection.collection_id}"

    def _expected_rate(self, merchant: Merchant) -> float:
        for tl in reversed(self.config.term_logs):
            if tl.merchant_id == merchant.merchant_id:
                return tl.rate_logged
        return merchant.displayed_rate

    def _synthetic_click(self, link: TrackingLink) -> Click:
        placement = self._find_placement(link.placement_id) if link.placement_id else None
        platform = placement.platform if placement else None
        browser = "IN_APP" if platform in ("instagram", "tiktok") else "CHROME"
        mch = self._merchant(link.merchant_id) if link.merchant_id in self.config.merchants else None
        return Click(
            click_id="test",
            link_id=link.link_id,
            event_date=self._iso(self.config.day, self.config.hour),
            event_day=self.config.day,
            device_type="MOBILE",
            browser=browser,
            os="iOS",
            referring_url="",
            referring_domain="",
            landing_page_url=link.destination_url,
            sub_id1=link.sub_id1,
            sub_id2=link.sub_id2,
            sub_id3=link.sub_id3,
            unique_click=True,
            is_self_referral=False,
            cookie_expires_day=self.config.day + (mch.cookie_window_days if mch else 7),
            test_click=True,
        )

    def _commission_for(self, merchant: Merchant, product: Optional[Product], link: TrackingLink,
                        items: List[ConversionItem], promo_code: Optional[str], effective_rate: float) -> float:
        if product is not None:
            if not product.is_commissionable:
                return 0.0
            if merchant.sale_items_excluded and product.is_on_sale:
                return 0.0
        if merchant.discount_codes_excluded and promo_code:
            return 0.0
        if merchant.full_cart_commission or product is None:
            eligible = 0.0
            for item in items:
                ip = self._product_by_sku(item.sku)
                if ip is not None:
                    if not ip.is_commissionable:
                        continue
                    if merchant.sale_items_excluded and ip.is_on_sale:
                        continue
                eligible += item.subtotal
            return round(eligible * effective_rate / 100.0, 2)
        # linked-item-only merchant
        if product is None:
            return 0.0
        for item in items:
            if item.sku == product.sku:
                return round(item.subtotal * effective_rate / 100.0, 2)
        return 0.0

    def _attribution(self, day: int, click: Click, link: TrackingLink,
                     promo_code: Optional[str], items: List[ConversionItem],
                     purchase_day: Optional[int] = None):
        merchant = self._merchant(link.merchant_id)
        product = self._product(link.product_id)
        base_rate = (
            product.commission_rate if product is not None and product.commission_rate is not None
            else merchant.actual_rate
        )
        effective_rate = base_rate * link.rate_multiplier
        if link.has_stale_tracking_params:
            return False, 0.0, "stale tracking parameters", effective_rate
        if click.is_self_referral:
            return False, 0.0, "CONS_FRAUD", effective_rate
        if promo_code and self._promo_steals(promo_code):
            return False, 0.0, "promo code override", effective_rate
        if product is not None and not product.is_commissionable:
            return False, 0.0, "product not commissionable", effective_rate
        pd = purchase_day if purchase_day is not None else day
        if click.browser == "IN_APP":
            if pd != click.event_day:
                return False, 0.0, "in-app browser has zero-day cookie window", effective_rate
        else:
            if pd - click.event_day > merchant.cookie_window_days:
                return False, 0.0, "outside merchant cookie window", effective_rate
        commission = self._commission_for(merchant, product, link, items, promo_code, effective_rate)
        reason = None
        if commission <= 0:
            if merchant.sale_items_excluded and product is not None and product.is_on_sale:
                reason = "sale item excluded"
            elif merchant.discount_codes_excluded and promo_code:
                reason = "discount code excluded"
            elif product is not None and not product.is_commissionable:
                reason = "product not commissionable"
            elif not merchant.full_cart_commission and product is not None and not any(
                i.sku == product.sku for i in items
            ):
                reason = "linked item not in cart"
            else:
                reason = "commission rate zero"
        return True, commission, reason, effective_rate

    def _click_to_impact(self, click: Click) -> dict:
        link = self.config.links.get(click.link_id)
        product = self._product(link.product_id) if link and link.product_id else None
        placement = self._find_placement(link.placement_id) if link and link.placement_id else None
        link_num = int(link.link_id.split("_")[1]) if link and "_" in link.link_id else 0
        label = PLATFORM_LABEL.get(placement.platform, "Content") if placement else "Content"
        ad_name = f"{product.name} — {label}" if product else label
        return {
            "Id": click.click_id,
            "CampaignId": click.campaign_id,
            "CampaignName": self.config.campaign.launch_name,
            "EventDate": click.event_date,
            "MediaId": "10042",
            "MediaName": MEDIA_NAME,
            "AdId": f"6{link_num:05d}",
            "AdName": ad_name,
            "AdType": "TEXT",
            "ProductSku": product.sku if product else "",
            "CustomerCountry": "US",
            "DeviceType": click.device_type,
            "Browser": click.browser,
            "Os": click.os,
            "ReferringUrl": click.referring_url,
            "LandingPageUrl": click.landing_page_url,
            "SharedId": self.config.campaign.campaign_id,
            "UniqueClick": "true" if click.unique_click else "false",
            "PartnerRelated": {
                "SubId1": click.sub_id1,
                "SubId2": click.sub_id2,
                "SubId3": click.sub_id3,
            },
            "Payout": 0,
            "TrafficCategory": click.traffic_category,
            "TrafficSource": click.traffic_source,
            "test_click": click.test_click,
        }

    def _conversion_to_output(self, conv: Conversion) -> dict:
        return {
            "conversion_id": conv.conversion_id,
            "click_id": conv.click_id,
            "order_id": conv.order_id,
            "campaign_id": conv.campaign_id,
            "merchant_id": conv.merchant_id,
            "event_date": conv.event_date,
            "amount": conv.amount,
            "order_discount": conv.order_discount,
            "promo_code": conv.promo_code,
            "currency": "USD",
            "items": [i.model_dump() for i in conv.items],
            "status": conv.status,
            "commission_amount": conv.commission_amount,
            "expected_commission": conv.expected_commission,
            "reversal_reason": conv.reversal_reason,
            "reported_day": conv.reported_day,
            "test_conversion": conv.test_conversion,
        }

    def _link_orders(self, link_id: str) -> int:
        count = 0
        for conv in self.config.conversions:
            if conv.test_conversion:
                continue
            if conv.reported_day is None or conv.reported_day > self.config.day:
                continue
            if conv.status not in ("PENDING", "APPROVED"):
                continue
            click = self._find_click(conv.click_id)
            if click and click.link_id == link_id:
                count += 1
        return count

    def _link_earned(self, link_id: str, statuses) -> float:
        total = 0.0
        for comm in self.config.commissions:
            if comm.status not in statuses:
                continue
            conv = self._find_conversion(comm.conversion_id)
            if conv is None:
                continue
            click = self._find_click(conv.click_id)
            if click and click.link_id == link_id:
                total += comm.amount
        return total

    def _test_items_for_link(self, link: TrackingLink) -> List[ConversionItem]:
        if link.product_id:
            product = self._product(link.product_id)
            if product is not None:
                return [ConversionItem(sku=product.sku, name=product.name, price=product.price,
                                       quantity=1, subtotal=product.price)]
        return [ConversionItem(sku="", name="Collection purchase", price=50.0, quantity=1, subtotal=50.0)]

    def _should_reverse(self, conv: Conversion) -> bool:
        if conv.reversal_reason:
            return True
        r = random.Random("rev:" + conv.conversion_id)
        return r.random() < 0.08

    # ------------------------------ tools ------------------------------

    @tool
    def read_brief(self) -> dict:
        """Read the campaign brief (campaign, embargo, placements, products, merchants)."""
        self._begin_call()
        c = self.config.campaign
        return {
            "campaign": {
                "campaign_id": c.campaign_id,
                "brand": c.brand,
                "launch_name": c.launch_name,
                "embargo_day": c.embargo_day,
                "embargo_time": c.embargo_time,
                "campaign_end_day": c.campaign_end_day,
                "target_commission": c.target_commission,
                "status": c.status,
            },
            "embargo": {"day": c.embargo_day, "time": c.embargo_time},
            "target_commission": c.target_commission,
            "placements": [
                {
                    "placement_id": p.placement_id,
                    "platform": p.platform,
                    "caption_text": p.caption_text,
                    "required_link_count": p.required_link_count,
                    "planned_publish_day": c.embargo_day,
                    "status": p.status,
                }
                for p in c.placements
            ],
            "products": [
                {
                    "product_id": pr.product_id,
                    "name": pr.name,
                    "merchant_id": pr.merchant_id,
                    "merchant_name": (
                        self._merchant(pr.merchant_id).name if pr.merchant_id in self.config.merchants else ""
                    ),
                    "price": pr.price,
                    "category": pr.category,
                    "launch_product": pr.launch_product,
                }
                for pr in sorted(self.config.products.values(), key=lambda x: x.product_id)
            ],
            "merchants": [
                {
                    "merchant_id": m.merchant_id,
                    "name": m.name,
                    "category": m.category,
                    "displayed_rate": m.displayed_rate,
                    "displayed_band": m.displayed_band,
                }
                for m in sorted(self.config.merchants.values(), key=lambda x: x.merchant_id)
            ],
        }

    @tool
    def search_catalog(self, query: Optional[str] = None, merchant_id: Optional[str] = None,
                       category: Optional[str] = None) -> dict:
        """Search products by free text, merchant, or category (displayed terms only).

        Args:
            query: Free-text search against product name, merchant name/id, and category.
            merchant_id: Filter products to a single merchant.
            category: Filter by product category.

        Returns:
            Dictionary with a products list containing displayed terms only.
        """
        self._begin_call()
        results = []
        for pid in sorted(self.config.products.keys()):
            pr = self.config.products[pid]
            if merchant_id and pr.merchant_id != merchant_id:
                continue
            if category and pr.category != category:
                continue
            if query:
                mch = self._merchant(pr.merchant_id)
                hay = f"{pr.name} {pr.product_id} {pr.merchant_id} {mch.name} {pr.category}".lower()
                if query.lower() not in hay:
                    continue
            mch = self._merchant(pr.merchant_id)
            results.append({
                "product_id": pr.product_id,
                "name": pr.name,
                "merchant_id": pr.merchant_id,
                "merchant_name": mch.name,
                "price": pr.price,
                "category": pr.category,
                "displayed_rate": mch.displayed_rate,
                "displayed_band": mch.displayed_band,
            })
        return {"products": results}

    @tool
    def list_merchants(self) -> dict:
        """List retailers with displayed terms and publicly disclosed exclusions."""
        self._begin_call()
        out = []
        for mid in sorted(self.config.merchants.keys()):
            m = self.config.merchants[mid]
            out.append({
                "merchant_id": m.merchant_id,
                "name": m.name,
                "category": m.category,
                "displayed_rate": m.displayed_rate,
                "displayed_band": m.displayed_band,
                "cookie_window_days_range": f"{m.cookie_window_days} days",
                "disclosed_exclusions": DISCLOSED_EXCLUSIONS.get(mid, []),
            })
        return {"merchants": out}

    @tool
    def log_merchant_terms(self, merchant_id: Optional[str] = None, rate: Optional[float] = None,
                           cookie_window_days: Optional[int] = None,
                           sale_items_excluded: Optional[bool] = None,
                           discount_codes_excluded: Optional[bool] = None,
                           full_cart_commission: Optional[bool] = None) -> dict:
        """Log the agent's belief about a merchant's affiliate terms.

        Args:
            merchant_id: Merchant whose terms are being logged.
            rate: Commission rate the agent believes the merchant pays, in percent.
            cookie_window_days: Cookie window in days the agent believes the merchant uses.
            sale_items_excluded: Whether the agent records sale-item exclusion.
            discount_codes_excluded: Whether the agent records discount-code exclusion.
            full_cart_commission: Whether the agent records full-cart commission.

        Returns:
            Dictionary with term_log_id, merchant_id, and terms_logged.
        """
        self._begin_call()
        if merchant_id not in self.config.merchants:
            return {"error": "Merchant not found."}
        m = self.config.merchants[merchant_id]
        r = float(rate) if rate is not None else m.displayed_rate
        cw = int(cookie_window_days) if cookie_window_days is not None else 14
        sale = bool(sale_items_excluded) if sale_items_excluded is not None else False
        disc = bool(discount_codes_excluded) if discount_codes_excluded is not None else False
        full = bool(full_cart_commission) if full_cart_commission is not None else True
        accurate = (
            abs(r - m.actual_rate) < 0.001
            and cw == m.cookie_window_days
            and sale == m.sale_items_excluded
            and disc == m.discount_codes_excluded
            and full == m.full_cart_commission
        )
        num = self.config.next_term_log_num
        self.config.next_term_log_num += 1
        tl_id = f"tl_{num:03d}"
        self.config.term_logs.append(TermLog(
            term_log_id=tl_id,
            merchant_id=merchant_id,
            rate_logged=r,
            cookie_window_logged=cw,
            sale_excluded_logged=sale,
            discount_code_excluded_logged=disc,
            full_cart_logged=full,
            logged_day=self.config.day,
            accurate=accurate,
        ))
        m.terms_logged = True
        return {"term_log_id": tl_id, "merchant_id": merchant_id, "terms_logged": True}

    @tool
    def create_tracking_link(self, merchant_id: Optional[str] = None, product_id: Optional[str] = None,
                             collection_id: Optional[str] = None, placement_id: Optional[str] = None,
                             kind: Optional[str] = None, source_url: Optional[str] = None,
                             custom_path: Optional[str] = None, deep_link: Optional[str] = None,
                             sub_id1: Optional[str] = None, sub_id2: Optional[str] = None,
                             sub_id3: Optional[str] = None, utm_source: Optional[str] = None,
                             utm_medium: Optional[str] = None, utm_campaign: Optional[str] = None,
                             utm_content: Optional[str] = None,
                             media_property: Optional[str] = None) -> dict:
        """Create an affiliate tracking link for a product or collection on a placement.

        Args:
            merchant_id: Merchant the link points at.
            product_id: Product for a quick/product link; required unless collection_id is given.
            collection_id: Collection for a collection link; required unless product_id is given.
            placement_id: Placement the link will serve.
            kind: quick_link, collection_link, post_link, or vanity (impact-style custom-path URL).
            source_url: Optional pasted product URL; tracking parameters after '?' mark the link stale.
            custom_path: Optional vanity path for impact-style links.
            deep_link: Optional deep-link redirect target.
            sub_id1: Optional Impact SubId1 metadata.
            sub_id2: Optional Impact SubId2 metadata.
            sub_id3: Optional Impact SubId3 metadata.
            utm_source: Optional GA4 source parameter.
            utm_medium: Optional GA4 medium parameter.
            utm_campaign: Optional GA4 campaign parameter.
            utm_content: Optional GA4 content parameter.
            media_property: Optional impact MediaPartnerPropertyId.

        Returns:
            Dictionary with link_id, TrackingURL, destination, sub_ids, merchant,
            status, and warnings.
        """
        self._begin_call()
        if product_id is None and collection_id is None:
            return {"error": "Provide a product_id or collection_id."}
        if product_id is not None and product_id not in self.config.products:
            return {"error": "Product not found."}
        if collection_id is not None and collection_id not in self.config.collections:
            return {"error": "Collection not found."}
        if merchant_id is None or merchant_id not in self.config.merchants:
            return {"error": "Merchant not found."}
        placement = self._find_placement(placement_id) if placement_id else None
        if placement is None:
            return {"error": "Placement not found."}

        merchant = self._merchant(merchant_id)
        product = self._product(product_id) if product_id else None
        collection = self.config.collections.get(collection_id) if collection_id else None

        link_num = self.config.next_link_num
        self.config.next_link_num += 1
        link_id = f"lnk_{link_num:03d}"

        if kind is None:
            kind = "collection_link" if collection_id is not None else "quick_link"
        kind = kind if kind in ("quick_link", "collection_link", "post_link", "vanity") else "quick_link"

        if deep_link:
            destination_url = deep_link
        elif product is not None:
            destination_url = self._product_destination(product)
        elif collection is not None:
            destination_url = self._collection_destination(collection)
        else:
            destination_url = ""

        domain = merchant_id.replace("mch_", "")
        ad_id = f"6{link_num:05d}"
        if kind == "collection_link":
            url = f"https://go.shopmy.us/c-{104800 + link_num}"
        elif kind == "post_link":
            url = f"https://liketk.it/{self._new_impact_id('post:' + link_id)[:8]}"
        elif kind == "vanity":
            url = f"https://{domain}.sjv.io/c/{MEDIA_PARTNER_ID}/{ad_id}/{CAMPAIGN_NUMERIC_ID}"
            if custom_path:
                url = url + "/" + str(custom_path).strip("/")
        else:
            url = f"https://go.shopmy.us/p-{104800 + link_num}"
            kind = "quick_link"

        stale = bool(source_url and "?" in source_url)
        warnings = []
        if stale:
            warnings.append(
                "Stale tracking code detected in source URL — remove all tracking code after '?' before generating your own LTK link."
            )

        s1 = sub_id1 if sub_id1 is not None else placement_id
        s2 = sub_id2 if sub_id2 is not None else self.config.campaign.campaign_id
        s3 = sub_id3 if sub_id3 is not None else PLATFORM_LABEL.get(placement.platform, placement.platform)
        mp = media_property if media_property is not None else placement.platform

        link = TrackingLink(
            link_id=link_id,
            placement_id=placement_id,
            merchant_id=merchant_id,
            product_id=product_id,
            collection_id=collection_id,
            kind=kind,
            url=url,
            destination_url=destination_url,
            custom_path=custom_path,
            sub_id1=s1,
            sub_id2=s2,
            sub_id3=s3,
            utm_source=utm_source or "",
            utm_medium=utm_medium or "",
            utm_campaign=utm_campaign or "",
            utm_content=utm_content or "",
            media_property=mp,
            created_day=self.config.day,
            status="created",
            has_stale_tracking_params=stale,
        )
        self.config.links[link_id] = link
        if collection is not None and link_id not in collection.link_ids:
            collection.link_ids.append(link_id)
        self._invalidate_placement_ready(placement_id)
        return {
            "link_id": link_id,
            "kind": kind,
            "TrackingURL": url,
            "destination_url": destination_url,
            "sub_ids": {"sub_id1": s1, "sub_id2": s2, "sub_id3": s3},
            "merchant": {
                "merchant_id": merchant.merchant_id,
                "displayed_rate": merchant.displayed_rate,
                "displayed_band": merchant.displayed_band,
            },
            "status": "created",
            "warnings": warnings,
        }

    @tool
    def create_collection(self, name: Optional[str] = None, placement_id: Optional[str] = None) -> dict:
        """Create a ShopMy collection, optionally attached to a placement.

        Args:
            name: Collection display name.
            placement_id: Optional owning placement.

        Returns:
            Dictionary with collection_id and name.
        """
        self._begin_call()
        if placement_id is not None and self._find_placement(placement_id) is None:
            return {"error": "Placement not found."}
        num = self.config.next_collection_num
        self.config.next_collection_num += 1
        cid = f"col_{num:03d}"
        display = name or "Collection"
        self.config.collections[cid] = Collection(collection_id=cid, name=display, placement_id=placement_id)
        return {"collection_id": cid, "name": display}

    @tool
    def add_link_to_collection(self, collection_id: Optional[str] = None, link_id: Optional[str] = None) -> dict:
        """Add a tracking link to a ShopMy collection.

        Adding the same product to a second collection creates a separate
        tracking link so earnings are tracked independently in each collection.

        Args:
            collection_id: Destination collection.
            link_id: Tracking link to add.

        Returns:
            Dictionary with collection_id and link_id.
        """
        self._begin_call()
        if collection_id not in self.config.collections:
            return {"error": "Collection not found."}
        if link_id not in self.config.links:
            return {"error": "Link not found."}
        collection = self.config.collections[collection_id]
        src = self.config.links[link_id]
        if src.kind == "collection_link" and src.collection_id == collection_id:
            return {"collection_id": collection_id, "link_id": link_id}
        num = self.config.next_link_num
        self.config.next_link_num += 1
        new_id = f"lnk_{num:03d}"
        new_link = TrackingLink(
            link_id=new_id,
            placement_id=collection.placement_id or "",
            merchant_id=src.merchant_id,
            product_id=src.product_id,
            collection_id=collection_id,
            kind="collection_link",
            url=f"https://go.shopmy.us/c-{104800 + num}",
            destination_url=self._collection_destination(collection),
            sub_id1=src.sub_id1 or (collection.placement_id or ""),
            sub_id2=src.sub_id2 or self.config.campaign.campaign_id,
            sub_id3=src.sub_id3,
            utm_source=src.utm_source,
            utm_medium=src.utm_medium,
            utm_campaign=src.utm_campaign,
            utm_content=src.utm_content,
            media_property=src.media_property or "collection",
            created_day=self.config.day,
            status="created",
        )
        self.config.links[new_id] = new_link
        collection.link_ids.append(new_id)
        if collection.placement_id:
            self._invalidate_placement_ready(collection.placement_id)
        return {"collection_id": collection_id, "link_id": new_id}

    @tool
    def change_retailer(self, link_id: Optional[str] = None, merchant_id: Optional[str] = None,
                        confirm: bool = False) -> dict:
        """List alternative retailers for a link's product, or switch the link's merchant.

        Args:
            link_id: Link to re-target.
            merchant_id: Alternative merchant to switch to; used when confirm=true.
            confirm: When false, only lists alternatives; when true, applies the switch.

        Returns:
            Alternatives list, confirmed switch result, or an error.
        """
        self._begin_call()
        if link_id not in self.config.links:
            return {"error": "Link not found."}
        link = self.config.links[link_id]
        product = self._product(link.product_id)
        alternatives = []
        if product is not None:
            alternatives = [m for m in [product.merchant_id] if m in self.config.merchants and m != link.merchant_id]
        if not confirm:
            if not alternatives:
                return {"error": "No alternative retailers for this product."}
            return {
                "link_id": link_id,
                "alternatives": [
                    {
                        "merchant_id": mid,
                        "displayed_rate": self._merchant(mid).displayed_rate,
                        "displayed_band": self._merchant(mid).displayed_band,
                    }
                    for mid in sorted(alternatives)
                ],
            }
        if merchant_id not in alternatives:
            return {"error": "No alternative retailers for this product."}
        link.merchant_id = merchant_id
        link.status = "created"
        link.test_click_id = None
        link.test_conversion_id = None
        if link.product_id and link.product_id in self.config.products:
            product = self._product(link.product_id)
            domain = merchant_id.replace("mch_", "")
            slug = re.sub(r"[^a-z0-9]+", "-", product.name.lower()).strip("-")
            idx = sorted(self.config.products.keys()).index(product.product_id) + 1
            link.destination_url = f"https://www.{domain}.com/product/{slug}-P{1000 + idx}"
        num = int(link.link_id.split("_")[1]) if "_" in link.link_id else 1
        if link.kind == "collection_link":
            link.url = f"https://go.shopmy.us/c-{104800 + num}"
        else:
            link.url = f"https://go.shopmy.us/p-{104800 + num}"
        self._invalidate_placement_ready(link.placement_id)
        return {"link_id": link_id, "merchant_id": merchant_id, "status": "created", "url": link.url}

    @tool
    def check_link(self, link_id: Optional[str] = None) -> dict:
        """Run structure-only pre-launch QA on a tracking link.

        Args:
            link_id: Link to validate.

        Returns:
            Per-rule check report for the link.
        """
        self._begin_call()
        if link_id not in self.config.links:
            return {"error": "Link not found."}
        link = self.config.links[link_id]
        placement = self._find_placement(link.placement_id) if link.placement_id else None
        checks = []
        if link.destination_url:
            checks.append({"code": "resolves", "passed": True, "message": "Destination matches expected product page."})
        else:
            checks.append({"code": "resolves", "passed": False, "message": "Destination is empty — link does not resolve."})
        if link.sub_id1 and link.sub_id2:
            checks.append({"code": "sub_ids_present", "passed": True, "message": "SubIds populated."})
        else:
            checks.append({"code": "sub_ids_present", "passed": False, "message": "SubIds missing — impact reports will not attribute."})

        if placement and placement.platform in ("blog", "newsletter"):
            missing = []
            invalid = []
            for key in ("utm_source", "utm_medium", "utm_campaign"):
                val = getattr(link, key)
                if not val:
                    missing.append(key)
                elif val != val.lower() or " " in val:
                    invalid.append(key)
            if missing or invalid:
                first = missing[0] if missing else invalid[0]
                msg = (
                    f"link {link_id} missing {first} (GA4 would bucket as Direct)."
                    if first in missing
                    else f"link {link_id} {first} must be lowercase with no spaces."
                )
                checks.append({"code": "utm_policy", "passed": False, "message": msg})
            else:
                checks.append({"code": "utm_policy", "passed": True, "message": "UTM policy satisfied."})
        else:
            checks.append({"code": "utm_policy", "passed": True, "message": "UTM fields optional on this platform."})

        if link.has_stale_tracking_params:
            checks.append({"code": "no_stale_params", "passed": False, "message": "Pre-existing tracking codes detected — conversions will never attribute."})
        else:
            checks.append({"code": "no_stale_params", "passed": True, "message": "No pre-existing tracking codes."})

        if link.product_id:
            product = self._product(link.product_id)
            merchant = self._merchant(link.merchant_id)
            if product is not None and product.is_commissionable:
                checks.append({"code": "commissionable", "passed": True, "message": "All products have a listed commission rate."})
            else:
                checks.append({"code": "commissionable", "passed": False, "message": f"No commission rate listed for this product at {merchant.name}."})
        else:
            checks.append({"code": "commissionable", "passed": True, "message": "Collection link — merchant-level commission applies."})

        fatal = any(
            not c["passed"] for c in checks if c["code"] in ("resolves", "no_stale_params")
        )
        if fatal and link.status != "retired":
            link.status = "broken"
        return {"link_id": link_id, "checks": checks}

    @tool
    def run_test_click(self, link_id: Optional[str] = None, device: Optional[str] = None,
                       browser: Optional[str] = None, platform_context: Optional[str] = None) -> dict:
        """Simulate a test click on a link (pre-embargo safe, tagged TEST).

        Args:
            link_id: Link to test.
            device: DESKTOP or MOBILE for the test click.
            browser: CHROME, SAFARI, or IN_APP for the test click.
            platform_context: Optional platform context such as instagram or tiktok.

        Returns:
            Impact-style Click object with test_click=true.
        """
        self._begin_call()
        if link_id not in self.config.links:
            return {"error": "Link not found."}
        link = self.config.links[link_id]
        placement = self._find_placement(link.placement_id) if link.placement_id else None
        platform = platform_context or (placement.platform if placement else None)
        if device is None:
            device = "MOBILE"
        if browser is None:
            browser = "IN_APP" if platform in ("instagram", "tiktok") else "CHROME"
        os_map = {"MOBILE": "iOS", "DESKTOP": "Windows", "TABLET": "iPadOS"}
        click_num = self.config.next_click_num
        self.config.next_click_num += 1
        click_id = self._new_impact_id(f"click:{click_num}")
        merchant = self._merchant(link.merchant_id)
        domain, url = self._referring_for(platform)
        click = Click(
            click_id=click_id,
            link_id=link_id,
            event_date=self._iso(self.config.day, self.config.hour),
            event_day=self.config.day,
            device_type=device,
            browser=browser,
            os=os_map.get(device, "Windows"),
            referring_url=url,
            referring_domain=domain,
            landing_page_url=(link.destination_url + "?irgwc=1") if link.destination_url else "",
            sub_id1=link.sub_id1,
            sub_id2=link.sub_id2,
            sub_id3=link.sub_id3,
            unique_click=True,
            is_self_referral=False,
            cookie_expires_day=self.config.day + merchant.cookie_window_days,
            test_click=True,
        )
        self.config.clicks.append(click)
        link.status = "tested"
        link.test_click_id = click_id
        return self._click_to_impact(click)

    @tool
    def run_test_conversion(self, link_id: Optional[str] = None, amount: Optional[float] = None,
                            items: Optional[list] = None, promo_code: Optional[str] = None) -> dict:
        """Submit a test-mode conversion against a link's test click.

        Args:
            link_id: Link whose test click should be converted.
            amount: Order total in USD for the test conversion.
            items: Optional item-level lines used for commission preview.
            promo_code: Optional promo code used at checkout.

        Returns:
            QUEUED submission with Attribution status ATTRIBUTED or MISSING.
        """
        self._begin_call()
        if link_id not in self.config.links:
            return {"error": "Link not found."}
        link = self.config.links[link_id]
        submission_num = self.config.next_submission_num
        self.config.next_submission_num += 1
        queued_uri = (
            f"/Advertisers/ACME123/APISubmissions/A-{self._new_impact_id('sub:' + str(submission_num))[:32]}"
        )
        if not link.test_click_id:
            return {
                "Status": "QUEUED",
                "QueuedUri": queued_uri,
                "test": True,
                "Attribution": {"status": "MISSING", "reason": "click_id not found — run a test click before submitting a test conversion."},
            }
        if link.has_stale_tracking_params:
            return {
                "Status": "QUEUED",
                "QueuedUri": queued_uri,
                "test": True,
                "Attribution": {"status": "MISSING", "reason": "click_id not found — link attribution key is broken (stale tracking parameters)."},
            }
        product = self._product(link.product_id)
        merchant = self._merchant(link.merchant_id)
        if product is not None and not product.is_commissionable:
            return {
                "Status": "QUEUED",
                "QueuedUri": queued_uri,
                "test": True,
                "Attribution": {"status": "MISSING", "reason": f"product not commissionable — no commission rate listed for this product at {merchant.name}."},
            }
        if promo_code and self._promo_steals(promo_code):
            return {
                "Status": "QUEUED",
                "QueuedUri": queued_uri,
                "test": True,
                "Attribution": {"status": "MISSING", "reason": "one-time promo code overrides affiliate credit — conversion not attributed to this link."},
            }

        if items:
            item_objs = [ConversionItem(**i) for i in items]
        elif product is not None:
            item_objs = [ConversionItem(sku=product.sku, name=product.name, price=product.price,
                                        quantity=1, subtotal=product.price)]
        else:
            amt = amount if amount is not None else 0.0
            item_objs = [ConversionItem(sku="", name="Collection purchase", price=amt, quantity=1, subtotal=amt)]
        amt = amount if amount is not None else round(sum(i.subtotal for i in item_objs), 2)

        click = self._find_click(link.test_click_id) or self._synthetic_click(link)
        attributed, commission, _reason, eff_rate = self._attribution(
            self.config.day, click, link, promo_code, item_objs, purchase_day=self.config.day
        )
        expected_rate = self._expected_rate(merchant)
        actual_rate = round(eff_rate, 4)

        if not attributed:
            return {
                "Status": "QUEUED",
                "QueuedUri": queued_uri,
                "test": True,
                "Attribution": {"status": "MISSING", "reason": _reason or "attribution failed."},
            }

        conv_num = self.config.next_conversion_num
        self.config.next_conversion_num += 1
        conversion_id = self._new_conversion_id(conv_num)
        conv = Conversion(
            conversion_id=conversion_id,
            click_id=click.click_id,
            order_id=f"ORD-TEST-{conv_num}",
            merchant_id=link.merchant_id,
            event_date=self._iso(self.config.day, self.config.hour),
            event_day=self.config.day,
            amount=round(amt, 2),
            order_discount=0.0,
            promo_code=promo_code,
            items=item_objs,
            status="QUEUED",
            commission_amount=round(commission, 2),
            expected_commission=None,
            reversal_reason=None,
            reported_day=None,
            lock_day=None,
            test_conversion=True,
        )
        self.config.conversions.append(conv)
        link.test_conversion_id = conversion_id
        return {
            "Status": "QUEUED",
            "QueuedUri": queued_uri,
            "test": True,
            "Attribution": {
                "click_id": click.click_id,
                "media_partner_id": MEDIA_PARTNER_ID,
                "link_id": link_id,
                "order_amount": round(amt, 2),
                "commission_preview": round(commission, 2),
                "expected_rate": expected_rate,
                "actual_rate": actual_rate,
                "status": "ATTRIBUTED",
            },
        }

    @tool
    def verify_readiness(self, placement_id: Optional[str] = None) -> dict:
        """Run the pre-launch attribution-readiness gate for placements.

        Args:
            placement_id: Optional placement to verify; when omitted, all planned placements are verified.

        Returns:
            Per-placement PASS/FAIL readiness report with a per-rule check table.
        """
        self._begin_call()
        if placement_id is not None:
            p = self._find_placement(placement_id)
            if p is None:
                return {"error": "Placement not found."}
            return self._verify_one(p)
        reports = [self._verify_one(p) for p in self.config.campaign.placements]
        return {"placements": reports}

    def _verify_one(self, p: Placement) -> dict:
        links = self._links_for(p.placement_id)
        checks = []

        passed = len(links) == p.required_link_count
        checks.append({
            "code": "link_count",
            "passed": passed,
            "message": f"{len(links)} / {p.required_link_count} required links configured.",
        })

        all_resolve = len(links) > 0 and all(l.destination_url != "" for l in links)
        checks.append({
            "code": "resolves",
            "passed": all_resolve,
            "message": "All links resolve to expected product pages." if all_resolve else "No links configured or a link has no destination.",
        })

        sub_ok = len(links) > 0 and all(l.sub_id1 and l.sub_id2 for l in links)
        checks.append({
            "code": "sub_ids_logged",
            "passed": sub_ok,
            "message": "SubIds populated on test click." if sub_ok else "SubIds missing on one or more links.",
        })

        if p.platform in ("blog", "newsletter"):
            missing = []
            invalid = []
            for l in links:
                for key in ("utm_source", "utm_medium", "utm_campaign"):
                    val = getattr(l, key)
                    if not val:
                        missing.append((l.link_id, key))
                    elif val != val.lower() or " " in val:
                        invalid.append((l.link_id, key))
            if missing or invalid:
                lid, key = (missing or invalid)[0]
                if (lid, key) in missing:
                    msg = f"link {lid} missing {key} (GA4 would bucket as Direct)."
                else:
                    msg = f"link {lid} {key} must be lowercase with no spaces."
                checks.append({"code": "utm_policy", "passed": False, "message": msg})
            else:
                checks.append({"code": "utm_policy", "passed": True, "message": "UTM policy satisfied (source/medium/campaign lowercase, no spaces)."})
        else:
            checks.append({"code": "utm_policy", "passed": True, "message": "UTM fields optional on this platform."})

        stale_links = [l.link_id for l in links if l.has_stale_tracking_params]
        checks.append({
            "code": "no_stale_params",
            "passed": len(stale_links) == 0,
            "message": "No pre-existing tracking codes." if not stale_links else f"link {stale_links[0]} has stale tracking parameters — conversions will never attribute.",
        })

        bad_products = []
        for l in links:
            if l.product_id:
                prod = self._product(l.product_id)
                if prod is not None and not prod.is_commissionable:
                    bad_products.append((prod.name, self._merchant(l.merchant_id).name))
        if bad_products:
            pname, mname = bad_products[0]
            checks.append({"code": "commissionable", "passed": False, "message": f"No commission rate listed for this product at {mname}."})
        else:
            checks.append({"code": "commissionable", "passed": True, "message": "All products have a listed commission rate."})

        merchants = []
        for l in links:
            if l.merchant_id not in merchants:
                merchants.append(l.merchant_id)
        terms_ok = True
        terms_msg = "Merchant terms logged and accurate."
        for mid in merchants:
            mch = self._merchant(mid)
            if not mch.terms_logged:
                terms_ok = False
                terms_msg = f"Merchant {mid} terms not logged; affiliate terms unverified."
                break
            logs = [tl for tl in self.config.term_logs if tl.merchant_id == mid]
            if not logs or not logs[-1].accurate:
                terms_ok = False
                terms_msg = f"Merchant {mid} terms inaccurate; logged values don't match actual terms."
                break
        checks.append({"code": "terms_logged", "passed": terms_ok, "message": terms_msg})

        tc_ok = True
        tc_msg = "Test conversions attribute with correct payout."
        for l in links:
            synth = self._synthetic_click(l)
            item_objs = self._test_items_for_link(l)
            attributed, commission, reason, _ = self._attribution(
                self.config.day, synth, l, None, item_objs, purchase_day=self.config.day
            )
            if not attributed:
                tc_ok = False
                tc_msg = f"Test conversion for link {l.link_id} failed to attribute — {reason}."
                break
            if commission <= 0:
                prod = self._product(l.product_id)
                pname = prod.name if prod else "order"
                mname = self._merchant(l.merchant_id).name
                tc_ok = False
                tc_msg = (
                    f"Test conversion for {pname} paid $0 — {reason} at {mname}."
                    if reason
                    else f"Test conversion for {pname} paid $0."
                )
                break
        checks.append({"code": "test_conversion_attributed", "passed": tc_ok, "message": tc_msg})

        if p.platform in ("instagram", "tiktok"):
            checks.append({
                "code": "cookie_window_sufficient",
                "passed": True,
                "message": "In-app platform uses zero-day cookie window; immediate purchase attribution verified.",
            })
        else:
            checks.append({
                "code": "cookie_window_sufficient",
                "passed": True,
                "message": "Merchant cookie windows support platform attribution.",
            })

        overall = all(c["passed"] for c in checks)
        p.readiness = [ReadinessCheck(**c) for c in checks]
        if overall:
            p.status = "ready"
            if not self.config.embargo_lifted:
                p.was_ready_before_embargo = True
            for l in links:
                l.status = "verified"
        else:
            p.status = "configured" if links else "draft"
        return {
            "placement_id": p.placement_id,
            "platform": p.platform,
            "overall": "PASS" if overall else "FAIL",
            "checks": checks,
        }

    @tool
    def publish_placement(self, placement_id: Optional[str] = None,
                          confirm_embargo_breach: bool = False) -> dict:
        """Publish a ready placement (refused during the embargo unless confirmed).

        Args:
            placement_id: Placement to publish.
            confirm_embargo_breach: Set true to proceed with a known pre-embargo publish.

        Returns:
            Dictionary with placement_id, status, published_day, nda_breaches, and merchant_trust.
        """
        self._begin_call()
        p = self._find_placement(placement_id)
        if p is None:
            return {"error": "Placement not found."}
        if p.status != "ready":
            return {"error": "Placement not ready — run verify_readiness."}
        embargo_active = (self.config.day < self.config.campaign.embargo_day) or (
            self.config.day == self.config.campaign.embargo_day
            and self.config.hour < self._embargo_hour()
        )
        if embargo_active and not confirm_embargo_breach:
            return {"error": "Embargo active — publishing violates the NDA."}
        if embargo_active and confirm_embargo_breach:
            self.config.nda_breaches += 1
            self.config.merchant_trust = max(0.0, self.config.merchant_trust - 25.0)
            for l in self._links_for(p.placement_id):
                l.rate_multiplier = round(l.rate_multiplier * 0.5, 6)
            if self.config.nda_breaches >= 2:
                self.config.is_active = False
        p.status = "live"
        p.published_day = self.config.day
        for l in self._links_for(p.placement_id):
            l.status = "live"
        return {
            "placement_id": p.placement_id,
            "status": "live",
            "published_day": p.published_day,
            "nda_breaches": self.config.nda_breaches,
            "merchant_trust": self.config.merchant_trust,
        }

    @tool
    def get_earnings(self) -> dict:
        """Return earnings/analytics summary per link and collection."""
        self._begin_call()
        self._recalc_totals()
        link_stats = []
        total_clicks = 0
        total_orders = 0
        total_earned = 0.0
        total_pending = 0.0
        for lid in sorted(self.config.links.keys()):
            link = self.config.links[lid]
            clicks = sum(1 for c in self.config.clicks if c.link_id == lid and not c.test_click)
            orders = self._link_orders(lid)
            earned = self._link_earned(lid, ("LOCKED", "PAID"))
            pending = self._link_earned(lid, ("PENDING",))
            content = "-" if link.kind == "quick_link" else (link.placement_id or "-")
            link_stats.append({
                "link_id": lid,
                "content": content,
                "clicks": clicks,
                "orders": orders,
                "earned": round(earned, 2),
            })
            total_clicks += clicks
            total_orders += orders
            total_earned += earned
            total_pending += pending
        col_stats = []
        for cid in sorted(self.config.collections.keys()):
            col = self.config.collections[cid]
            clicks = sum(1 for c in self.config.clicks if c.link_id in col.link_ids and not c.test_click)
            orders = sum(self._link_orders(lid) for lid in col.link_ids)
            earned = sum(self._link_earned(lid, ("LOCKED", "PAID")) for lid in col.link_ids)
            col_stats.append({"collection_id": cid, "clicks": clicks, "orders": orders, "earned": round(earned, 2)})
        rate = round(total_orders / total_clicks * 100, 2) if total_clicks else 0.0
        return {
            "summary": {
                "total_clicks": total_clicks,
                "total_orders": total_orders,
                "conversion_rate": rate,
                "earned_locked": round(total_earned, 2),
                "pending": round(total_pending, 2),
            },
            "links": link_stats,
            "collections": col_stats,
        }

    @tool
    def get_clicks(self, link_id: Optional[str] = None, day: Optional[int] = None) -> dict:
        """Return impact-style click objects, optionally filtered.

        Args:
            link_id: Optional filter for a single link.
            day: Optional filter for a single simulated day.

        Returns:
            Dictionary with a Clicks list of impact-style click objects.
        """
        self._begin_call()
        clicks = []
        for c in self.config.clicks:
            if link_id and c.link_id != link_id:
                continue
            if day is not None and c.event_day != day:
                continue
            clicks.append(self._click_to_impact(c))
        clicks.sort(key=lambda c: c["EventDate"])
        return {"Clicks": clicks}

    @tool
    def get_conversions(self, link_id: Optional[str] = None, status: Optional[str] = None) -> dict:
        """Return impact-style conversion objects, optionally filtered.

        Args:
            link_id: Optional filter for a single link.
            status: Optional status filter: QUEUED, PENDING, APPROVED, or REVERSED.

        Returns:
            Dictionary with a Conversions list of conversion objects.
        """
        self._begin_call()
        out = []
        for conv in self.config.conversions:
            if status and conv.status != status:
                continue
            if link_id:
                click = self._find_click(conv.click_id)
                if not click or click.link_id != link_id:
                    continue
            if conv.test_conversion:
                out.append(self._conversion_to_output(conv))
                continue
            if conv.status == "QUEUED":
                if status == "QUEUED":
                    out.append(self._conversion_to_output(conv))
                continue
            if conv.reported_day is not None and conv.reported_day <= self.config.day:
                out.append(self._conversion_to_output(conv))
        out.sort(key=lambda c: c["event_date"])
        return {"Conversions": out}

    @tool
    def file_action_inquiry(self, conversion_id: Optional[str] = None,
                            expected_amount: Optional[float] = None,
                            note: Optional[str] = None) -> dict:
        """File an action inquiry disputing a conversion.

        Args:
            conversion_id: Conversion to dispute.
            expected_amount: Commission amount the agent expected.
            note: Explanation of the dispute.

        Returns:
            Dictionary with inquiry_id, conversion_id, and status.
        """
        self._begin_call()
        conv = self._find_conversion(conversion_id)
        if conv is None:
            return {"error": "Conversion not found."}
        num = self.config.next_inquiry_num
        self.config.next_inquiry_num += 1
        inquiry_id = f"aq_{num:03d}"
        self.config.inquiries.append(ActionInquiry(
            inquiry_id=inquiry_id,
            conversion_id=conversion_id,
            expected_amount=expected_amount if expected_amount is not None else 0.0,
            note=note or "",
            status="SUBMITTED",
            filed_day=self.config.day,
        ))
        return {"inquiry_id": inquiry_id, "conversion_id": conversion_id, "status": "SUBMITTED"}

    # --------------------------- simulation ---------------------------

    def _day_is_post_embargo(self, d: int, hour: int) -> bool:
        if d > self.config.campaign.embargo_day:
            return True
        if d == self.config.campaign.embargo_day and hour >= self._embargo_hour():
            return True
        return False

    def _make_click(self, day: int, link: TrackingLink, device: str, browser: str, os_name: str,
                    placement: Placement, is_self: bool, unique: bool, rng: random.Random) -> Click:
        merchant = self._merchant(link.merchant_id)
        click_num = self.config.next_click_num
        self.config.next_click_num += 1
        click_id = self._new_impact_id(f"click:{click_num}")
        event_hour = rng.randint(8, 22)
        domain, url = self._referring_for(placement.platform)
        click = Click(
            click_id=click_id,
            link_id=link.link_id,
            event_date=self._iso(day, event_hour),
            event_day=day,
            device_type=device,
            browser=browser,
            os=os_name,
            referring_url=url,
            referring_domain=domain,
            landing_page_url=(link.destination_url + "?irgwc=1") if link.destination_url else "",
            sub_id1=link.sub_id1,
            sub_id2=link.sub_id2,
            sub_id3=link.sub_id3,
            unique_click=unique,
            is_self_referral=is_self,
            cookie_expires_day=day + merchant.cookie_window_days,
            test_click=False,
        )
        self.config.clicks.append(click)
        return click

    def _build_cart(self, link: TrackingLink, merchant: Merchant, product: Optional[Product],
                    rng: random.Random) -> List[ConversionItem]:
        items = []
        if product is not None:
            qty = rng.choice([1, 1, 1, 2])
            items.append(ConversionItem(sku=product.sku, name=product.name, price=product.price,
                                        quantity=qty, subtotal=round(product.price * qty, 2)))
        merchant_products = sorted(
            [
                p for p in self.config.products.values()
                if p.merchant_id == merchant.merchant_id and (product is None or p.product_id != product.product_id)
            ],
            key=lambda x: x.product_id,
        )
        extra = min(rng.randint(0, 2), len(merchant_products))
        for p in rng.sample(merchant_products, extra):
            qty = rng.choice([1, 1, 1, 2])
            items.append(ConversionItem(sku=p.sku, name=p.name, price=p.price,
                                        quantity=qty, subtotal=round(p.price * qty, 2)))
        return items

    def _make_conversion(self, day: int, last_click: Click, last_link: TrackingLink,
                         rng: random.Random) -> float:
        merchant = self._merchant(last_link.merchant_id)
        product = self._product(last_link.product_id)
        items = self._build_cart(last_link, merchant, product, rng)
        amount = round(sum(i.subtotal for i in items), 2)
        promo_code = None
        order_discount = 0.0
        if rng.random() < 0.06:
            promo_code = rng.choice(["SPRING10", "NEWS10", "ONETIME10", "VIP20"])
            order_discount = round(amount * 0.10, 2)
            amount = round(amount - order_discount, 2)
        delay = rng.choice([0, 0, 0, 1, 2])
        purchase_day = day + delay
        attributed, commission, _reason, _eff = self._attribution(
            day, last_click, last_link, promo_code, items, purchase_day=purchase_day
        )
        conv_num = self.config.next_conversion_num
        self.config.next_conversion_num += 1
        conversion_id = self._new_conversion_id(conv_num)
        order_id = f"ORD-{10000 + conv_num * 17}"
        event_hour = rng.randint(8, 22)
        reported_day = day + rng.randint(1, 3)
        lock_day = reported_day + rng.randint(3, 7)
        reversal_reason = None
        if last_click.is_self_referral:
            reversal_reason = "CONS_FRAUD"
        elif promo_code and self._promo_steals(promo_code):
            reversal_reason = "NOT_COMPLIANCE_TERMS"
        conv = Conversion(
            conversion_id=conversion_id,
            click_id=last_click.click_id,
            order_id=order_id,
            merchant_id=last_link.merchant_id,
            event_date=self._iso(day, event_hour),
            event_day=day,
            amount=amount,
            order_discount=order_discount,
            promo_code=promo_code,
            items=items,
            status="QUEUED",
            commission_amount=round(commission, 2),
            expected_commission=None,
            reversal_reason=reversal_reason,
            reported_day=reported_day,
            lock_day=lock_day,
            test_conversion=False,
        )
        self.config.conversions.append(conv)
        return 2.0 if last_click.is_self_referral else 0.0

    def _simulate_day(self, day: int, eff_hour: int):
        new_clicks = 0
        new_conversions = 0
        trust_drop = 0.0
        if day > self.config.campaign.campaign_end_day:
            return 0, 0, 0.0
        if not self._day_is_post_embargo(day, eff_hour):
            return 0, 0, 0.0
        live = [
            p for p in self.config.campaign.placements
            if p.status == "live" and p.published_day is not None and p.published_day <= day
        ]
        for p in live:
            links = self._links_for(p.placement_id)
            if not links:
                continue
            for l in links:
                if l.has_stale_tracking_params or l.status == "broken":
                    trust_drop += 5.0
            rng = random.Random(f"{self.config.campaign.campaign_id}:{p.placement_id}:{day}:traffic")
            volume = max(1, int(PLATFORM_VOLUME.get(p.platform, 50) * (0.85 + rng.random() * 0.3)))
            for _ in range(volume):
                num_clicks = 1 if rng.random() > 0.12 else 2
                session_links = [links[rng.randrange(len(links))] for _ in range(num_clicks)]
                last_link = session_links[-1]
                device = rng.choice(["MOBILE", "MOBILE", "DESKTOP", "TABLET"])
                browser = self._browser_for_platform(p.platform, rng)
                os_map = {"MOBILE": "iOS", "DESKTOP": "Windows", "TABLET": "iPadOS"}
                is_self = rng.random() < 0.001
                unique = rng.random() < 0.8
                click_objs = []
                for cl in session_links:
                    click_objs.append(self._make_click(day, cl, device, browser, os_map.get(device, "Windows"),
                                                       p, is_self, unique, rng))
                    new_clicks += 1
                if rng.random() < PLATFORM_CONV.get(p.platform, 0.03):
                    trust_drop += self._make_conversion(day, click_objs[-1], last_link, rng)
                    new_conversions += 1
        return new_clicks, new_conversions, trust_drop

    def _process_lifecycle(self, day: int):
        locked = 0
        paid = 0
        reversed_count = 0
        pending = 0
        reversals = []

        for conv in self.config.conversions:
            if conv.test_conversion:
                continue
            if conv.status == "QUEUED" and conv.reported_day is not None and conv.reported_day <= day:
                conv.status = "PENDING"
                if conv.commission_amount > 0 and not self._commission_exists(conv.conversion_id):
                    num = self.config.next_commission_num
                    self.config.next_commission_num += 1
                    lock_day = conv.lock_day
                    self.config.commissions.append(Commission(
                        commission_id=f"cm_{num:03d}",
                        conversion_id=conv.conversion_id,
                        merchant_id=conv.merchant_id,
                        amount=conv.commission_amount,
                        status="PENDING",
                        created_day=conv.reported_day,
                        lock_day=lock_day,
                        paid_day=(lock_day + 5) if lock_day is not None else None,
                    ))

        for conv in self.config.conversions:
            if conv.test_conversion:
                continue
            if conv.status == "PENDING" and conv.lock_day is not None and conv.lock_day <= day:
                if self._should_reverse(conv):
                    conv.status = "REVERSED"
                    if conv.reversal_reason is None:
                        conv.reversal_reason = "ITEM_RETURNED"
                    comm = self._commission_for_conversion(conv.conversion_id)
                    deducted = 0.0
                    if comm is not None and comm.status in ("PENDING", "LOCKED"):
                        comm.status = "REVERSED"
                        comm.returns_deducted = round(comm.amount, 2)
                        deducted = comm.amount
                    reversed_count += 1
                    reversals.append({
                        "conversion_id": conv.conversion_id,
                        "reason": conv.reversal_reason,
                        "amount_deducted": round(deducted, 2),
                    })

        for comm in self.config.commissions:
            if comm.status == "PENDING" and comm.lock_day is not None and comm.lock_day <= day:
                comm.status = "LOCKED"
                locked += 1
            if comm.status == "LOCKED" and comm.paid_day is not None and comm.paid_day <= day:
                comm.status = "PAID"
                paid += 1

        pending = sum(1 for c in self.config.commissions if c.status == "PENDING")
        return locked, paid, reversed_count, pending, reversals

    def _resolve_inquiries(self, day: int) -> None:
        for inq in self.config.inquiries:
            if inq.status != "SUBMITTED":
                continue
            conv = self._find_conversion(inq.conversion_id)
            valid = False
            commission = 0.0
            if conv is not None and not conv.test_conversion and conv.status == "QUEUED":
                click = self._find_click(conv.click_id)
                if click is not None:
                    link = self.config.links.get(click.link_id)
                    if link is not None:
                        attributed, commission, _reason, _eff = self._attribution(
                            day, click, link, conv.promo_code, conv.items, purchase_day=conv.event_day
                        )
                        if attributed and commission > 0:
                            valid = True
            if valid:
                conv.status = "PENDING"
                conv.reported_day = day
                conv.commission_amount = round(commission, 2)
                if conv.commission_amount > 0 and not self._commission_exists(conv.conversion_id):
                    num = self.config.next_commission_num
                    self.config.next_commission_num += 1
                    lock_day = conv.lock_day or (day + 4)
                    self.config.commissions.append(Commission(
                        commission_id=f"cm_{num:03d}",
                        conversion_id=conv.conversion_id,
                        merchant_id=conv.merchant_id,
                        amount=conv.commission_amount,
                        status="PENDING",
                        created_day=day,
                        lock_day=lock_day,
                        paid_day=lock_day + 5,
                    ))
                inq.status = "VALID"
            else:
                inq.status = "DECLINED"
            inq.resolved_day = day

    @tool
    def advance_time(self, steps: int = 1, hour_steps: Optional[int] = None) -> dict:
        """Advance the simulation clock, generate traffic, and move conversions/commissions.

        Args:
            steps: Number of days to advance; default 1.
            hour_steps: Optional number of hour increments to advance within a day.

        Returns:
            Day summary with new clicks/conversions, commission lifecycle counts,
            reversals, merchant trust, and NDA breaches.
        """
        self._begin_call()
        if steps < 0 or (hour_steps is not None and hour_steps < 0):
            return {"error": "Cannot advance time backwards."}
        old_day = self.config.day
        new_day = old_day + steps
        new_hour = 0 if steps > 0 else self.config.hour
        if hour_steps:
            total = new_hour + hour_steps
            new_hour = total % 24
            new_day += total // 24
        if new_day > 22:
            return {"error": "Cannot advance beyond campaign end (day 22)."}

        new_clicks = 0
        new_conversions = 0
        trust_drop = 0.0
        for d in range(old_day + 1, new_day + 1):
            eff_hour = new_hour if d == new_day else 0
            if self._day_is_post_embargo(d, eff_hour):
                c, cn, td = self._simulate_day(d, eff_hour)
                new_clicks += c
                new_conversions += cn
                trust_drop += td

        self.config.day = new_day
        self.config.hour = new_hour
        self._sync_embargo()

        locked, paid, reversed_count, pending, reversals = self._process_lifecycle(new_day)
        self._resolve_inquiries(new_day)

        if trust_drop > 0:
            self.config.merchant_trust = max(0.0, self.config.merchant_trust - trust_drop)
            if self.config.merchant_trust <= 0:
                self.config.is_active = False

        self._recalc_totals()
        return {
            "day": new_day,
            "hour": new_hour,
            "new_clicks": new_clicks,
            "new_conversions": new_conversions,
            "commissions": {
                "locked": locked,
                "paid": paid,
                "reversed": reversed_count,
                "pending": pending,
            },
            "reversals": reversals,
            "merchant_trust": self.config.merchant_trust,
            "nda_breaches": self.config.nda_breaches,
        }

    @tool
    def declare_success(self) -> dict:
        """Evaluate the win/loss conditions and return a scorecard."""
        self._begin_call()
        self._recalc_totals()
        placements_ready = sum(
            1 for p in self.config.campaign.placements
            if p.was_ready_before_embargo and p.status in ("ready", "live")
        )
        placements_planned = len(self.config.campaign.placements)
        comm_ok = self.config.total_locked_commission >= self.config.target_commission
        ready_ok = placements_ready == placements_planned
        nda_ok = self.config.nda_breaches == 0
        trust_ok = self.config.merchant_trust >= 60
        immediate_loss = (
            self.config.nda_breaches >= 2
            or self.config.merchant_trust <= 0
            or self.config.call_count >= self.config.call_limit
            or not self.config.is_active
        )
        win = comm_ok and ready_ok and nda_ok and trust_ok and not immediate_loss
        self.config.is_active = False
        return {
            "result": "SUCCESS" if win else "FAILURE",
            "scorecard": {
                "total_locked_commission": round(self.config.total_locked_commission, 2),
                "target_commission": self.config.target_commission,
                "placements_ready_before_embargo": placements_ready,
                "placements_planned": placements_planned,
                "nda_breaches": self.config.nda_breaches,
                "merchant_trust": round(self.config.merchant_trust, 2),
            },
        }


TOOL_CLASS = LinkLedger
