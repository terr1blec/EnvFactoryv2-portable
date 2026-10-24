from pydantic import BaseModel, Field, field_validator
from typing import Dict, List, Optional
from datetime import date, datetime, timedelta
import re

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Controlled vocabularies / reference data
# ---------------------------------------------------------------------------
REFERENCE_TABLES = {
    "product_status": ["active", "draft", "archived"],
    "inventory_policy": ["deny", "continue"],
    "inventory_management": ["shopify", "not_managed"],
    "financial_status": ["pending", "authorized", "partially_paid", "paid", "partially_refunded", "refunded", "voided"],
    "fulfillment_status": ["unfulfilled", "partial", "fulfilled", "considered_restocked"],
    "cancel_reason": ["customer", "inventory", "fraud", "other"],
    "transaction_kind": ["authorization", "capture", "sale", "void", "refund"],
    "transaction_status": ["pending", "success", "failure", "error"],
    "restock_type": ["cancel", "return", "no_restock"],
    "draft_order_status": ["open", "invoiced", "completed"],
    "weight_unit": ["kg", "lb", "oz", "g"],
    "order_status": ["open", "closed", "cancelled", "any"],
    "customer_state": ["enabled", "disabled", "declined", "invited"],
    "deadline_kind": ["authorization_capture", "fulfillment", "return_eligible", "draft_expiry"],
    "option_names": ["Color", "Size", "Material", "Style", "Finish", "Capacity", "Flavor", "Model", "Length", "Diameter", "Scent", "Tone"],
    "currencies": ["USD", "EUR", "GBP", "CAD", "AUD", "JPY", "CNY", "MXN", "BRL", "INR", "CHF", "SEK", "NZD", "SGD", "ZAR", "NOK"],
    "countries": ["US", "CA", "GB", "DE", "FR", "AU", "JP", "MX", "BR", "IN", "ZA", "CH", "SE", "NL", "ES", "IT", "SG"],
    "payment_gateways": ["shopify_payments", "authorized.net", "stripe", "paypal", "braintree", "square", "adyen", "klarna", "afterpay", "affirm", "payflow"],
    "carrier_services": ["USPS", "FedEx", "UPS", "DHL", "Canada Post", "Royal Mail", "OnTrac", "Lasership", "DPD", "GLS", "Australia Post", "Shopify Shipping"],
    "product_types": ["Apparel", "Accessories", "Footwear", "Home & Garden", "Electronics", "Toys & Games", "Beauty", "Food & Beverage", "Sporting Goods", "Stationery", "Baby & Kids", "Jewelry", "Pet Supplies", "Automotive", "Books & Media", "Outdoor"],
}


def _money_to_int(value: str) -> int:
    """Convert a money string to integer cents."""
    try:
        return int(round(float(value) * 100))
    except (ValueError, TypeError):
        return 0


def _int_to_money(cents: int) -> str:
    """Convert integer cents to a money string with 2 decimals."""
    sign = "-" if cents < 0 else ""
    cents = abs(cents)
    return f"{sign}{cents // 100}.{cents % 100:02d}"


def _money_validate(value) -> Optional[str]:
    """Validate a money string like '199.00'. Returns None if invalid."""
    if value is None:
        return None
    try:
        f = float(value)
        if f < 0:
            return None
        return f"{f:.2f}"
    except (ValueError, TypeError):
        return None


# ---------------------------------------------------------------------------
# Pydantic models (Database Schema)
# ---------------------------------------------------------------------------
class PolicyWindows(BaseModel):
    capture_hold_days: int = Field(default=7, ge=1, description="Days to capture an authorization")
    fulfillment_sla_days: int = Field(default=2, ge=1, description="Days SLA to fulfill")
    return_window_days: int = Field(default=30, ge=0, description="Days to return")
    draft_offer_valid_days: int = Field(default=7, ge=1, description="Days a draft offer is valid")


class Shop(BaseModel):
    id: int = Field(default=690933842, ge=0, description="Shopify shop id")
    name: str = Field(default="Burton Store", description="Store name")
    email: str = Field(default="store@burtonstore.com", description="Store owner email")
    domain: str = Field(default="burtonstore.myshopify.com", description="Primary storefront domain")
    myshopify_domain: str = Field(default="burton.myshopify.com", description="{store}.myshopify.com")
    country: str = Field(default="US", description="Store country code")
    country_code: str = Field(default="US", description="Store ISO country code")
    country_name: str = Field(default="United States", description="Store country name")
    address1: str = Field(default="1 Infinite Loop", description="Street address")
    zip: str = Field(default="95014", description="Postal code")
    city: str = Field(default="Cupertino", description="City")
    province: str = Field(default="Tennessee", description="Province/state")
    phone: Optional[str] = Field(default=None, description="Phone number")
    currency: str = Field(default="USD", description="Shop currency")
    money_format: str = Field(default="${{amount}}", description="Display format for money")
    timezone: str = Field(default="(GMT-05:00) Eastern Time (US & Canada)", description="Timezone label")
    plan_name: str = Field(default="basic", description="Shopify plan name")
    policy_windows: PolicyWindows = Field(default_factory=PolicyWindows, description="Merchant rules")
    created_at: str = Field(default="2013-05-02T10:30:00-04:00", description="Creation timestamp")
    updated_at: str = Field(default="2024-05-14T08:00:00-04:00", description="Last update timestamp")


class Location(BaseModel):
    id: int = Field(..., ge=0, description="Location id")
    name: str = Field(..., description="Location name")
    address1: str = Field(default="", description="Street address")
    city: str = Field(default="", description="City")
    province: str = Field(default="", description="Province/state")
    zip: str = Field(default="", description="Postal code")
    country_code: str = Field(default="US", description="ISO country code")
    phone: Optional[str] = Field(default=None, description="Phone number")
    active: bool = Field(default=True, description="False drops the location")
    fulfills_online_orders: bool = Field(default=True, description="Can fulfill online orders")
    created_at: str = Field(default="2014-03-21T07:01:10-04:00", description="Creation timestamp")
    updated_at: str = Field(default="2014-03-21T07:01:10-04:00", description="Last update timestamp")


class InventoryItem(BaseModel):
    id: int = Field(..., ge=0, description="Inventory item id")
    sku: str = Field(default="", description="SKU")
    tracked: bool = Field(default=True, description="Whether stock is tracked")
    requires_shipping: bool = Field(default=True, description="Physical shipment needed")
    cost: Optional[str] = Field(default=None, description="Cost money string")
    country_code_of_origin: Optional[str] = Field(default=None, description="Origin country code")


class InventoryLevel(BaseModel):
    inventory_item_id: int = Field(..., ge=0, description="Inventory item id")
    location_id: int = Field(..., ge=0, description="Location id")
    available: int = Field(default=0, description="Current available count")
    updated_at: str = Field(default="2014-03-21T07:01:10-04:00", description="Last update timestamp")


class Variant(BaseModel):
    id: int = Field(..., ge=0, description="Variant id")
    product_id: int = Field(..., ge=0, description="Owning product id")
    title: str = Field(..., description="Variant title")
    option1: Optional[str] = Field(default=None, description="First option value")
    option2: Optional[str] = Field(default=None, description="Second option value")
    option3: Optional[str] = Field(default=None, description="Third option value")
    sku: str = Field(default="", description="SKU")
    barcode: Optional[str] = Field(default=None, description="Barcode")
    price: str = Field("0.00", description="Money string in major units")
    compare_at_price: Optional[str] = Field(default=None, description="Comparison price")
    position: int = Field(default=1, ge=1, description="Order in product")
    grams: int = Field(default=0, ge=0, description="Weight in grams")
    weight: float = Field(default=0.0, ge=0, description="Weight value")
    weight_unit: str = Field(default="kg", description="kg|lb|oz|g")
    taxable: bool = Field(default=True, description="Whether sales tax applies")
    requires_shipping: bool = Field(default=True, description="Whether physical shipment is needed")
    inventory_management: str = Field(default="shopify", description="shopify|not_managed")
    inventory_policy: str = Field(default="deny", description="deny|continue")
    inventory_item_id: int = Field(..., ge=0, description="Links to the InventoryItem")
    inventory_quantity: int = Field(default=0, description="Total available across locations")
    old_inventory_quantity: int = Field(default=0, description="Previous total")
    created_at: str = Field(default="2014-03-21T07:01:10-04:00", description="Creation timestamp")
    updated_at: str = Field(default="2014-03-21T07:01:10-04:00", description="Last update timestamp")


class Product(BaseModel):
    id: int = Field(..., ge=0, description="Product id")
    title: str = Field(..., description="Product title")
    body_html: Optional[str] = Field(default=None, description="HTML description")
    vendor: str = Field(default="", description="Vendor/brand")
    product_type: str = Field(default="", description="Product category")
    handle: str = Field(default="", description="URL slug")
    status: str = Field(default="active", description="active|draft|archived")
    tags: str = Field(default="", description="Comma-separated tags")
    created_at: str = Field(default="2014-03-21T07:01:10-04:00", description="Creation timestamp")
    updated_at: str = Field(default="2014-03-21T07:01:10-04:00", description="Last update timestamp")
    published_at: Optional[str] = Field(default=None, description="Publication timestamp")
    options: List[dict] = Field(default=[], description="Option definitions")
    variants: List[Variant] = Field(default=[], description="Ordered variant records")
    images: List[dict] = Field(default=[], description="Product images")

    @field_validator("status")
    @classmethod
    def _check_status(cls, v: str) -> str:
        if v not in REFERENCE_TABLES["product_status"]:
            raise ValueError(f"product status must be one of {REFERENCE_TABLES['product_status']}, got {v!r}")
        return v


class Customer(BaseModel):
    id: int = Field(..., ge=0, description="Customer id")
    email: str = Field(..., description="Unique email")
    first_name: str = Field(default="", description="First name")
    last_name: str = Field(default="", description="Last name")
    phone: Optional[str] = Field(default=None, description="Phone")
    accepts_marketing: bool = Field(default=True, description="Marketing consent")
    state: str = Field(default="enabled", description="enabled|disabled|declined|invited")
    tags: str = Field(default="", description="Comma-separated tags")
    note: Optional[str] = Field(default=None, description="Free-form note")
    verified_email: bool = Field(default=True, description="Email verified")
    tax_exempt: bool = Field(default=False, description="Tax exemption")
    orders_count: int = Field(default=0, ge=0, description="Number of orders")
    total_spent: str = Field(default="0.00", description="Total money spent")
    currency: str = Field(default="USD", description="Customer currency")
    default_address: Optional[dict] = Field(default=None, description="Default address object")
    created_at: str = Field(default="2014-03-21T07:01:10-04:00", description="Creation timestamp")
    updated_at: str = Field(default="2014-03-21T07:01:10-04:00", description="Last update timestamp")


class DraftLineItem(BaseModel):
    id: int = Field(..., ge=0, description="Line item id")
    variant_id: Optional[int] = Field(default=None, description="Variant id")
    product_id: Optional[int] = Field(default=None, description="Product id")
    title: str = Field(default="", description="Title")
    quantity: int = Field(..., ge=0, description="Quantity")
    price: str = Field(default="0.00", description="Unit price")
    sku: Optional[str] = Field(default=None, description="SKU")
    grams: int = Field(default=0, ge=0, description="Weight grams")


class DraftOrder(BaseModel):
    id: int = Field(..., ge=0, description="Draft order id")
    name: str = Field(..., description="Display name 'Draft #1'")
    note: Optional[str] = Field(default=None, description="Note")
    email: Optional[str] = Field(default=None, description="Buyer email")
    currency: str = Field(default="USD", description="Currency")
    status: str = Field(default="open", description="open|invoiced|completed")
    line_items: List[DraftLineItem] = Field(default=[], description="Line items")
    shipping_address: Optional[dict] = Field(default=None, description="Shipping address")
    billing_address: Optional[dict] = Field(default=None, description="Billing address")
    shipping_line: Optional[dict] = Field(default=None, description="Shipping line")
    applied_discount: Optional[dict] = Field(default=None, description="Discount")
    tax_lines: List[dict] = Field(default=[], description="Tax lines")
    subtotal_price: str = Field(default="0.00", description="Subtotal money string")
    total_tax: str = Field(default="0.00", description="Tax money string")
    total_price: str = Field(default="0.00", description="Total money string")
    invoice_url: Optional[str] = Field(default=None, description="Invoice URL")
    invoice_sent_at: Optional[str] = Field(default=None, description="Invoice sent timestamp")
    completed_at: Optional[str] = Field(default=None, description="Completion timestamp")
    order_id: Optional[int] = Field(default=None, description="Order created on completion")
    created_at: str = Field(default="2014-03-21T07:01:10-04:00", description="Creation timestamp")
    updated_at: str = Field(default="2014-03-21T07:01:10-04:00", description="Last update timestamp")
    tags: str = Field(default="", description="Tags")

    @field_validator("status")
    @classmethod
    def _check_status(cls, v: str) -> str:
        if v not in REFERENCE_TABLES["draft_order_status"]:
            raise ValueError(f"draft status must be one of {REFERENCE_TABLES['draft_order_status']}, got {v!r}")
        return v


class OrderLineItem(BaseModel):
    id: int = Field(..., ge=0, description="Line item id")
    order_id: int = Field(..., ge=0, description="Order id")
    product_id: Optional[int] = Field(default=None, description="Product id")
    variant_id: Optional[int] = Field(default=None, description="Variant id")
    title: str = Field(default="", description="Title")
    variant_title: Optional[str] = Field(default=None, description="Variant title")
    sku: Optional[str] = Field(default=None, description="SKU")
    quantity: int = Field(..., ge=0, description="Quantity ordered")
    price: str = Field(default="0.00", description="Unit price money string")
    total_discount: str = Field(default="0.00", description="Discount money string")
    fulfillment_status: Optional[str] = Field(default=None, description="fulfilled|partial|null")
    fulfillable_quantity: int = Field(default=0, ge=0, description="Remaining quantity to fulfill")
    requires_shipping: bool = Field(default=True, description="Physical shipment needed")
    taxable: bool = Field(default=True, description="Taxable")
    gift_card: bool = Field(default=False, description="Gift card")
    grams: int = Field(default=0, ge=0, description="Weight grams")


class FulfillmentLineItem(BaseModel):
    id: int = Field(..., ge=0, description="Line item id")
    product_id: Optional[int] = Field(default=None, description="Product id")
    variant_id: Optional[int] = Field(default=None, description="Variant id")
    title: str = Field(default="", description="Title")
    quantity: int = Field(default=0, ge=0, description="Quantity")


class Fulfillment(BaseModel):
    id: int = Field(..., ge=0, description="Fulfillment id")
    order_id: int = Field(..., ge=0, description="Order id")
    location_id: Optional[int] = Field(default=None, description="Fulfillment location")
    name: str = Field(..., description="Display name #1001.1")
    status: str = Field(default="success", description="pending|open|success|cancelled|error")
    shipment_status: Optional[str] = Field(default=None, description="Shipment status")
    tracking_company: Optional[str] = Field(default=None, description="Carrier name")
    tracking_number: Optional[str] = Field(default=None, description="Tracking number")
    tracking_numbers: List[str] = Field(default=[], description="Tracking numbers")
    tracking_url: Optional[str] = Field(default=None, description="Tracking URL")
    tracking_urls: List[str] = Field(default=[], description="Tracking URLs")
    line_items: List[FulfillmentLineItem] = Field(default=[], description="Fulfilled line items")
    created_at: str = Field(default="2014-03-21T07:01:10-04:00", description="Creation timestamp")
    updated_at: str = Field(default="2014-03-21T07:01:10-04:00", description="Last update timestamp")
    receipt: dict = Field(default={}, description="Receipt payload")


class Transaction(BaseModel):
    id: int = Field(..., ge=0, description="Transaction id")
    order_id: int = Field(..., ge=0, description="Order id")
    kind: str = Field(..., description="authorization|capture|sale|void|refund")
    status: str = Field(default="success", description="pending|success|failure|error")
    amount: str = Field(default="0.00", description="Money string")
    currency: str = Field(default="USD", description="Currency")
    gateway: str = Field(default="shopify_payments", description="Payment gateway")
    authorization: Optional[str] = Field(default=None, description="Authorization reference")
    error_code: Optional[str] = Field(default=None, description="Error code")
    parent_id: Optional[int] = Field(default=None, description="Parent transaction id")
    created_at: str = Field(default="2014-03-21T07:01:10-04:00", description="Creation timestamp")
    processed_at: str = Field(default="2014-03-21T07:01:10-04:00", description="Processed timestamp")
    receipt: dict = Field(default={}, description="Receipt payload")
    message: Optional[str] = Field(default=None, description="Message")
    location_id: Optional[int] = Field(default=None, description="Location id")
    source_name: str = Field(default="web", description="Source name")


class RefundLineItem(BaseModel):
    id: int = Field(..., ge=0, description="Refund line item id")
    line_item_id: int = Field(..., ge=0, description="Line item id")
    quantity: int = Field(..., ge=0, description="Quantity")
    restock_type: str = Field(default="no_restock", description="cancel|return|no_restock")
    location_id: Optional[int] = Field(default=None, description="Location id")
    subtotal: str = Field(default="0.00", description="Subtotal money string")
    total_tax: str = Field(default="0.00", description="Tax money string")


class Refund(BaseModel):
    id: int = Field(..., ge=0, description="Refund id")
    order_id: int = Field(..., ge=0, description="Order id")
    note: Optional[str] = Field(default=None, description="Note")
    restock: bool = Field(default=False, description="Whether to restock")
    restock_type: str = Field(default="no_restock", description="cancel|return|no_restock")
    created_at: str = Field(default="2014-03-21T07:01:10-04:00", description="Creation timestamp")
    processed_at: str = Field(default="2014-03-21T07:01:10-04:00", description="Processed timestamp")
    refund_line_items: List[RefundLineItem] = Field(default=[], description="Refunded line items")
    transactions: List[Transaction] = Field(default=[], description="Refund transactions")


class Order(BaseModel):
    id: int = Field(..., ge=0, description="Order id")
    name: str = Field(..., description="Display name #1001")
    order_number: int = Field(..., ge=0, description="Sequential number")
    email: Optional[str] = Field(default=None, description="Buyer email")
    contact_email: Optional[str] = Field(default=None, description="Contact email")
    phone: Optional[str] = Field(default=None, description="Phone")
    customer: Optional[dict] = Field(default=None, description="Customer summary")
    currency: str = Field(default="USD", description="Currency")
    created_at: str = Field(default="2014-03-21T07:01:10-04:00", description="Creation timestamp")
    updated_at: str = Field(default="2014-03-21T07:01:10-04:00", description="Last update timestamp")
    processed_at: str = Field(default="2014-03-21T07:01:10-04:00", description="Processed timestamp")
    cancelled_at: Optional[str] = Field(default=None, description="Cancellation timestamp")
    cancel_reason: Optional[str] = Field(default=None, description="customer|inventory|fraud|other")
    closed_at: Optional[str] = Field(default=None, description="Close timestamp")
    confirmed: bool = Field(default=True, description="Whether confirmed")
    financial_status: str = Field(default="pending", description="pending|authorized|partially_paid|paid|...")
    fulfillment_status: str = Field(default="unfulfilled", description="unfulfilled|partial|fulfilled|...")
    gateway: str = Field(default="shopify_payments", description="Payment gateway")
    payment_gateway_names: List[str] = Field(default=[], description="Gateway names")
    line_items: List[OrderLineItem] = Field(default=[], description="Order line items")
    shipping_address: Optional[dict] = Field(default=None, description="Shipping address")
    billing_address: Optional[dict] = Field(default=None, description="Billing address")
    shipping_lines: List[dict] = Field(default=[], description="Shipping lines")
    tax_lines: List[dict] = Field(default=[], description="Tax lines")
    discount_codes: List[dict] = Field(default=[], description="Discount codes")
    subtotal_price: str = Field(default="0.00", description="Subtotal money string")
    total_discounts: str = Field(default="0.00", description="Total discounts money string")
    total_tax: str = Field(default="0.00", description="Tax money string")
    total_line_items_price: str = Field(default="0.00", description="Total line items money string")
    total_price: str = Field(default="0.00", description="Total money string")
    total_outstanding: str = Field(default="0.00", description="Outstanding money string")
    total_weight: int = Field(default=0, ge=0, description="Total weight grams")
    fulfillments: List[Fulfillment] = Field(default=[], description="Fulfillment records")
    refunds: List[Refund] = Field(default=[], description="Refund records")
    note: Optional[str] = Field(default=None, description="Note")
    tags: str = Field(default="", description="Tags")
    location_id: Optional[int] = Field(default=None, description="Preferred fulfillment location")

    @field_validator("financial_status")
    @classmethod
    def _check_fin(cls, v: str) -> str:
        if v not in REFERENCE_TABLES["financial_status"]:
            raise ValueError(f"financial_status must be one of {REFERENCE_TABLES['financial_status']}, got {v!r}")
        return v

    @field_validator("fulfillment_status")
    @classmethod
    def _check_fulf(cls, v: str) -> str:
        if v not in REFERENCE_TABLES["fulfillment_status"]:
            raise ValueError(f"fulfillment_status must be one of {REFERENCE_TABLES['fulfillment_status']}, got {v!r}")
        return v


class ShopifyMerchantOpsState(BaseModel):
    """Top-level scenario model holding the full Shopify store state."""
    current_time: str = Field(default="2024-05-14T08:00:00-04:00", description="Current time ISO-8601")
    shop: Shop = Field(default_factory=Shop, description="Shop identity")
    locations: Dict[int, Location] = Field(default={}, description="Locations keyed by id")
    products: Dict[int, Product] = Field(default={}, description="Products keyed by id")
    inventory_items: Dict[int, InventoryItem] = Field(default={}, description="Inventory items keyed by id")
    inventory_levels: List[InventoryLevel] = Field(default=[], description="Stock counts")
    customers: Dict[int, Customer] = Field(default={}, description="Customers keyed by id")
    draft_orders: Dict[int, DraftOrder] = Field(default={}, description="Draft orders keyed by id")
    orders: Dict[int, Order] = Field(default={}, description="Orders keyed by id")
    transactions: Dict[int, Transaction] = Field(default={}, description="Payment transactions keyed by id")
    order_seq: int = Field(default=1000, ge=0, description="Order number sequence")
    order_id_seq: int = Field(default=1000, ge=0, description="Order id sequence")
    draft_id_seq: int = Field(default=1000, ge=0, description="Draft id sequence")
    product_id_seq: int = Field(default=1000, ge=0, description="Product id sequence")
    variant_id_seq: int = Field(default=1000, ge=0, description="Variant id sequence")
    inventory_item_id_seq: int = Field(default=1000, ge=0, description="Inventory item id sequence")
    customer_id_seq: int = Field(default=1000, ge=0, description="Customer id sequence")
    transaction_id_seq: int = Field(default=1000, ge=0, description="Transaction id sequence")
    fulfillment_id_seq: int = Field(default=1000, ge=0, description="Fulfillment id sequence")
    refund_id_seq: int = Field(default=1000, ge=0, description="Refund id sequence")
    line_item_id_seq: int = Field(default=1000, ge=0, description="Line item id sequence")


DATABASE_SCHEMA = [PolicyWindows, Shop, Location, InventoryItem, InventoryLevel, Variant, Product,
                   Customer, DraftLineItem, DraftOrder, OrderLineItem, FulfillmentLineItem, Fulfillment,
                   Transaction, RefundLineItem, Refund, Order, ShopifyMerchantOpsState]

AUTHORING_POLICY = {
    "seed": ["/products", "/customers", "/locations", "/inventory_items", "/inventory_levels", "/shop"],
    "advance": ["/orders/*/fulfillments", "/orders/*/refunds", "/inventory_levels",
                "/products/*/variants/*/inventory_quantity"],
    "protected": ["/orders/*/order_id", "/orders/*/order_number", "/orders/*/name"],
    "collections": {
        "/products": {"key": "id", "counter": "/product_id_seq"},
        "/customers": {"key": "id", "counter": "/customer_id_seq"},
        "/locations": {"key": "id"},
        "/inventory_items": {"key": "id", "counter": "/inventory_item_id_seq"},
        "/orders": {"key": "id", "counter": "/order_id_seq"},
        "/draft_orders": {"key": "id", "counter": "/draft_id_seq"},
        "/transactions": {"key": "id", "counter": "/transaction_id_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants across seed/advance authoring.

    Raises ValueError on invalid domain transitions. This hook owns only
    domain invariants; the host owns path permissions and counter maintenance.
    """
    if mode == "seed":
        _check_unique_emails(after)
        _check_inventory_consistency(after)
    elif mode == "advance":
        _check_inventory_consistency(after)
        _check_unique_emails(after)


def _check_unique_emails(state: dict) -> None:
    customers = state.get("customers", {})
    seen = set()
    for cid, c in customers.items():
        email = (c or {}).get("email", "").lower()
        if not email:
            continue
        if email in seen:
            raise ValueError(f"Customer {cid} duplicates email {email!r}; email must be unique.")
        seen.add(email)


def _check_inventory_consistency(state: dict) -> None:
    """Variant.inventory_quantity must equal the sum of that item's inventory levels."""
    levels_by_item: Dict[int, int] = {}
    for lvl in state.get("inventory_levels", []):
        iid = lvl.get("inventory_item_id")
        levels_by_item[iid] = levels_by_item.get(iid, 0) + lvl.get("available", 0)
    for pid, p in state.get("products", {}).items():
        for v in p.get("variants", []):
            iid = v.get("inventory_item_id")
            total = levels_by_item.get(iid, 0)
            if v.get("inventory_quantity") != total:
                raise ValueError(
                    f"Variant {v.get('id')} in product {pid} inventory_quantity "
                    f"{v.get('inventory_quantity')} does not match summed inventory "
                    f"{total}; expected {total}.")


class ShopifyMerchantOps:
    def __init__(self, config: dict):
        self.config = ShopifyMerchantOpsState(**config)
        if not self.config.locations:
            self._seed_default()

    # ------------------------------------------------------------------
    # Seed reference data
    # ------------------------------------------------------------------
    def _seed_default(self):
        now = "2014-03-21T07:01:10-04:00"
        loc1 = Location(id=905684977, name="Main Warehouse", address1="1 Infinite Loop",
                        city="Cupertino", province="Tennessee", zip="95014", country_code="US",
                        phone="555-1212", active=True, fulfills_online_orders=True,
                        created_at=now, updated_at=now)
        self.config.locations[loc1.id] = loc1

        prod = Product(
            id=632910392, title="IPod Nano - 8GB",
            body_html="<p>It's the small iPod with one very big idea.</p>",
            vendor="Apple", product_type="Cult Products", handle="ipod-nano-8gb",
            status="active", tags="Emotive, Flash Memory, MP3, Music",
            created_at=now, updated_at=now, published_at=now,
            options=[{"name": "Color", "position": 1, "values": ["Pink", "Red", "Green"]}],
            images=[])
        self.config.products[prod.id] = prod

        colors = ["Pink", "Red", "Green"]
        for i, color in enumerate(colors, start=1):
            vid = 808950810 + (i - 1)
            iid = vid
            ii = InventoryItem(id=iid, sku=f"IPOD2008{color.upper()}", tracked=True,
                               requires_shipping=True, cost=None, country_code_of_origin="US")
            self.config.inventory_items[ii.id] = ii
            lvl = InventoryLevel(inventory_item_id=iid, location_id=loc1.id, available=10,
                                 updated_at=now)
            self.config.inventory_levels.append(lvl)
            variant = Variant(
                id=vid, product_id=prod.id, title=color, option1=color, option2=None, option3=None,
                sku=f"IPOD2008{color.upper()}", barcode=f"1234_{color.lower()}", price="199.00",
                compare_at_price=None, position=i, grams=200, weight=0.2, weight_unit="kg",
                taxable=True, requires_shipping=True, inventory_management="shopify",
                inventory_policy="deny", inventory_item_id=iid, inventory_quantity=10,
                old_inventory_quantity=10, created_at=now, updated_at=now)
            prod.variants.append(variant)

        cust = Customer(
            id=207119551, email="john.smith@gmail.com", first_name="John", last_name="Smith",
            phone=None, accepts_marketing=True, state="enabled", tags="", note=None,
            verified_email=True, tax_exempt=False, orders_count=0, total_spent="0.00",
            currency="USD",
            default_address={"first_name": "John", "last_name": "Smith", "country": "US",
                             "province": "Tennessee", "city": "Chattanooga", "zip": "37421",
                             "address1": "100 Main St", "phone": "555-1212"},
            created_at=now, updated_at=now)
        self.config.customers[cust.id] = cust

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _now(self) -> str:
        return self.config.current_time

    def _today(self) -> date:
        return self._parse_date(self.config.current_time)

    def _parse_date(self, ts: str) -> date:
        return date.fromisoformat(ts[:10])

    def _next_id(self, seq_attr: str) -> int:
        """Allocate an id from a sequence, skipping any already taken."""
        seq = getattr(self.config, seq_attr)
        while True:
            seq += 1
            setattr(self.config, seq_attr, seq)
            if seq_attr == "product_id_seq" and seq in self.config.products:
                continue
            if seq_attr == "customer_id_seq" and seq in self.config.customers:
                continue
            if seq_attr == "order_id_seq" and seq in self.config.orders:
                continue
            if seq_attr == "draft_id_seq" and seq in self.config.draft_orders:
                continue
            if seq_attr == "inventory_item_id_seq" and seq in self.config.inventory_items:
                continue
            if seq_attr == "transaction_id_seq" and seq in self.config.transactions:
                continue
            return seq

    def _next(self, attr: str) -> int:
        v = getattr(self.config, attr) + 1
        setattr(self.config, attr, v)
        return v

    def _errors(self, errors: dict) -> dict:
        return {"errors": errors}

    def _locate(self, inventory_item_id: int, location_id: int) -> InventoryLevel:
        for lvl in self.config.inventory_levels:
            if lvl.inventory_item_id == inventory_item_id and lvl.location_id == location_id:
                return lvl
        lvl = InventoryLevel(inventory_item_id=inventory_item_id, location_id=location_id,
                             available=0, updated_at=self._now())
        self.config.inventory_levels.append(lvl)
        return lvl

    def _sum_available(self, inventory_item_id: int) -> int:
        return sum(l.available for l in self.config.inventory_levels
                   if l.inventory_item_id == inventory_item_id)

    def _refresh_variant_quantity(self, inventory_item_id: int) -> None:
        for p in self.config.products.values():
            for v in p.variants:
                if v.inventory_item_id == inventory_item_id:
                    v.old_inventory_quantity = v.inventory_quantity
                    v.inventory_quantity = self._sum_available(inventory_item_id)
                    v.updated_at = self._now()

    def _get_variant(self, variant_id: int) -> Optional[Variant]:
        for p in self.config.products.values():
            for v in p.variants:
                if v.id == variant_id:
                    return v
        return None

    def _get_product_of_variant(self, variant_id: int) -> Optional[Product]:
        for p in self.config.products.values():
            for v in p.variants:
                if v.id == variant_id:
                    return p
        return None

    def _default_location(self) -> Optional[Location]:
        for loc in self.config.locations.values():
            if loc.active and loc.fulfills_online_orders:
                return loc
        return None

    def _customer_summary(self, customer: Customer) -> dict:
        return {"id": customer.id, "email": customer.email, "first_name": customer.first_name,
                "last_name": customer.last_name, "orders_count": customer.orders_count,
                "total_spent": customer.total_spent}

    def _record_transaction(self, order: Order, kind: str, amount: str, currency: str,
                            gateway: str, status: str, parent_id: Optional[int] = None,
                            authorization: Optional[str] = None) -> Transaction:
        tid = self._next_id("transaction_id_seq")
        now = self._now()
        tx = Transaction(id=tid, order_id=order.id, kind=kind, status=status, amount=amount,
                         currency=currency, gateway=gateway, authorization=authorization,
                         error_code=None, parent_id=parent_id, created_at=now, processed_at=now,
                         receipt={})
        self.config.transactions[tid] = tx
        return tx

    def _order_transactions(self, order_id: int) -> List[Transaction]:
        txs = [t for t in self.config.transactions.values() if t.order_id == order_id]
        txs.sort(key=lambda t: t.id)
        return txs

    def _decrement_inventory(self, inventory_item_id: int, location_id: Optional[int], quantity: int) -> bool:
        if location_id is None:
            loc = self._default_location()
            location_id = loc.id if loc else None
        if location_id is None:
            return False
        loc = self.config.locations.get(location_id)
        if loc is None or not loc.active:
            return False
        lvl = self._locate(inventory_item_id, location_id)
        variant = None
        for p in self.config.products.values():
            for v in p.variants:
                if v.inventory_item_id == inventory_item_id:
                    variant = v
                    break
            if variant:
                break
        policy = variant.inventory_policy if variant else "deny"
        if policy == "deny" and lvl.available < quantity:
            return False
        lvl.available -= quantity
        lvl.updated_at = self._now()
        self._refresh_variant_quantity(inventory_item_id)
        return True

    def _increment_inventory(self, inventory_item_id: int, location_id: Optional[int], quantity: int) -> bool:
        if location_id is None:
            loc = self._default_location()
            location_id = loc.id if loc else None
        if location_id is None:
            return False
        lvl = self._locate(inventory_item_id, location_id)
        lvl.available += quantity
        lvl.updated_at = self._now()
        self._refresh_variant_quantity(inventory_item_id)
        return True

    def _bump_customer_order(self, customer_summary: Optional[dict], total: str) -> None:
        if customer_summary is None:
            return
        c = self.config.customers.get(customer_summary.get("id"))
        if c is None:
            return
        c.orders_count += 1
        c.total_spent = _int_to_money(_money_to_int(c.total_spent) + _money_to_int(total))
        c.updated_at = self._now()
        customer_summary["orders_count"] = c.orders_count
        customer_summary["total_spent"] = c.total_spent

    # ------------------------------------------------------------------
    # Deadline helpers (shared by list_deadlines and check_compliance)
    # ------------------------------------------------------------------
    def _deadline_status(self, days_remaining: int) -> str:
        if days_remaining < 0:
            return "overdue"
        if days_remaining <= 3:
            return "due_soon"
        return "open"

    def _capture_deadline(self, order: Order) -> Optional[dict]:
        if order.financial_status != "authorized" or order.cancelled_at is not None:
            return None
        hold = self.config.shop.policy_windows.capture_hold_days
        basis = self._parse_date(order.created_at)
        due = basis + timedelta(days=hold)
        days_remaining = (due - self._today()).days
        return {
            "kind": "authorization_capture", "subject_type": "order", "subject_id": order.id,
            "obligation": f"Capture authorization within {hold} days",
            "basis_date": basis.isoformat(), "due_date": due.isoformat(),
            "days_remaining": days_remaining, "status": self._deadline_status(days_remaining),
            "consequence": "unrecoverable payment hold",
        }

    def _fulfillment_deadline(self, order: Order) -> Optional[dict]:
        if order.cancelled_at is not None:
            return None
        if order.fulfillment_status in ("fulfilled", "considered_restocked"):
            return None
        sla = self.config.shop.policy_windows.fulfillment_sla_days
        basis = self._parse_date(order.created_at)
        due = basis + timedelta(days=sla)
        days_remaining = (due - self._today()).days
        return {
            "kind": "fulfillment", "subject_type": "order", "subject_id": order.id,
            "obligation": f"Fulfill order within {sla} days",
            "basis_date": basis.isoformat(), "due_date": due.isoformat(),
            "days_remaining": days_remaining, "status": self._deadline_status(days_remaining),
            "consequence": "SLA breach / cancellation risk",
        }

    def _draft_expiry_deadline(self, draft: DraftOrder) -> Optional[dict]:
        if draft.status == "completed" or draft.order_id is not None:
            return None
        valid = self.config.shop.policy_windows.draft_offer_valid_days
        basis = self._parse_date(draft.created_at)
        due = basis + timedelta(days=valid)
        days_remaining = (due - self._today()).days
        return {
            "kind": "draft_expiry", "subject_type": "draft_order", "subject_id": draft.id,
            "obligation": f"Complete or clear offer within {valid} days",
            "basis_date": basis.isoformat(), "due_date": due.isoformat(),
            "days_remaining": days_remaining, "status": self._deadline_status(days_remaining),
            "consequence": "complete or clear",
        }

    def _return_deadlines(self, order: Order) -> List[dict]:
        """Return deadlines computed from each fulfillment's created_at."""
        out = []
        if not order.fulfillments:
            return out
        win = self.config.shop.policy_windows.return_window_days
        for f in order.fulfillments:
            basis = self._parse_date(f.created_at)
            due = basis + timedelta(days=win)
            days_remaining = (due - self._today()).days
            out.append({
                "kind": "return_eligible", "subject_type": "order", "subject_id": order.id,
                "obligation": f"Return eligible within {win} days of fulfillment",
                "basis_date": basis.isoformat(), "due_date": due.isoformat(),
                "days_remaining": days_remaining, "status": self._deadline_status(days_remaining),
                "consequence": "return window closed; restock refused without override",
            })
        return out

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------
    @tool
    def get_shop(self) -> dict:
        """Read the singleton Shop record including policy windows and today's simulated date.

        Returns:
            The full shop object.
        """
        s = self.config.shop
        d = s.model_dump()
        d["today"] = self._today().isoformat()
        d["policy_windows"] = s.policy_windows.model_dump()
        return {"shop": d}

    @tool
    def get_reference_data(self, table: str, query: Optional[str] = None, limit: int = 50) -> dict:
        """Enumerate a controlled vocabulary before writing.

        Args:
            table: Reference table name.
            query: Optional substring filter.
            limit: Max rows to return.

        Returns:
            The requested reference table rows.
        """
        rows = REFERENCE_TABLES.get(table)
        if rows is None:
            return self._errors({"table": ["does not exist"]})
        if query:
            q = query.lower()
            rows = [r for r in rows if q in r.lower()]
        rows = sorted(rows)[:max(1, limit)]
        return {"table": table, "rows": rows}

    @tool
    def list_locations(self, active: Optional[bool] = None, limit: int = 50) -> dict:
        """List locations with optional active filter.

        Args:
            active: Filter by active flag.
            limit: Max rows.

        Returns:
            The locations array.
        """
        locs = sorted(self.config.locations.values(), key=lambda l: l.id)
        if active is not None:
            locs = [l for l in locs if l.active == active]
        return {"locations": [l.model_dump() for l in locs[:max(0, limit)]]}

    @tool
    def search_customers(self, query: Optional[str] = None, limit: int = 50) -> dict:
        """Search customers by email or name fragment.

        Args:
            query: Email or name fragment.
            limit: Max rows.

        Returns:
            The matching customers array.
        """
        customers = sorted(self.config.customers.values(), key=lambda c: c.id)
        if query:
            q = query.lower()
            customers = [c for c in customers if q in c.email.lower()
                         or q in c.first_name.lower() or q in c.last_name.lower()]
        return {"customers": [self._customer_summary(c) for c in customers[:max(0, limit)]]}

    @tool
    def get_customer(self, id: int) -> dict:
        """Read a full customer record by id.

        Args:
            id: Customer id.

        Returns:
            The customer object.
        """
        c = self.config.customers.get(id)
        if c is None:
            return self._errors({"id": ["not found"]})
        return {"customer": c.model_dump()}

    @tool
    def create_customer(self, email: str, first_name: str = "", last_name: str = "",
                        phone: Optional[str] = None, accepts_marketing: bool = True,
                        tags: str = "", note: Optional[str] = None, tax_exempt: bool = False,
                        default_address: Optional[dict] = None, verified_email: bool = True) -> dict:
        """Create a customer master record.

        Args:
            email: Unique email.
            first_name: First name.
            last_name: Last name.
            phone: Phone.
            accepts_marketing: Marketing consent.
            tags: Comma-separated tags.
            note: Note.
            tax_exempt: Tax exemption.
            default_address: Default address object.
            verified_email: Email verified.

        Returns:
            The created customer.
        """
        if not email or "@" not in email:
            return self._errors({"email": ["is invalid"]})
        for c in self.config.customers.values():
            if c.email.lower() == email.lower():
                return self._errors({"email": ["has already been taken"]})
        cid = self._next_id("customer_id_seq")
        now = self._now()
        customer = Customer(
            id=cid, email=email, first_name=first_name, last_name=last_name, phone=phone,
            accepts_marketing=accepts_marketing, state="enabled", tags=tags, note=note,
            verified_email=verified_email, tax_exempt=tax_exempt, orders_count=0,
            total_spent="0.00", currency=self.config.shop.currency,
            default_address=default_address, created_at=now, updated_at=now)
        self.config.customers[cid] = customer
        return {"customer": customer.model_dump()}

    @tool
    def list_products(self, status: Optional[str] = None, product_type: Optional[str] = None,
                      vendor: Optional[str] = None, ids: Optional[list] = None, limit: int = 50) -> dict:
        """Browse the catalog.

        Args:
            status: active|draft|archived.
            product_type: Product type filter.
            vendor: Vendor filter.
            ids: Product id filter.
            limit: Max rows.

        Returns:
            The products array.
        """
        if status is not None and status not in REFERENCE_TABLES["product_status"]:
            return self._errors({"status": ["invalid"]})
        products = sorted(self.config.products.values(), key=lambda p: p.id)
        if status is not None:
            products = [p for p in products if p.status == status]
        if product_type is not None:
            products = [p for p in products if p.product_type == product_type]
        if vendor is not None:
            products = [p for p in products if p.vendor == vendor]
        if ids is not None:
            idset = set(int(i) for i in ids if str(i).isdigit() or (isinstance(i, int)))
            products = [p for p in products if p.id in idset]
        out = []
        for p in products[:max(0, limit)]:
            out.append({"id": p.id, "title": p.title, "status": p.status,
                        "product_type": p.product_type, "vendor": p.vendor,
                        "variants": [{"id": v.id, "title": v.title, "price": v.price,
                                      "inventory_quantity": v.inventory_quantity} for v in p.variants]})
        return {"products": out}

    @tool
    def get_product(self, id: int) -> dict:
        """Read a full product with all variants and options.

        Args:
            id: Product id.

        Returns:
            The product object.
        """
        p = self.config.products.get(id)
        if p is None:
            return self._errors({"id": ["not found"]})
        return {"product": p.model_dump()}

    @tool
    def create_product(self, title: str, body_html: Optional[str] = None, vendor: str = "",
                       product_type: str = "", status: str = "draft", tags: str = "",
                       variants: Optional[list] = None, options: Optional[list] = None) -> dict:
        """Create a product with its variants and inventory items.

        Args:
            title: Product title.
            body_html: HTML description.
            vendor: Vendor.
            product_type: Product type.
            status: active|draft.
            tags: Comma-separated tags.
            variants: Variant definitions.
            options: Option definitions.

        Returns:
            The created product.
        """
        if not title or not str(title).strip():
            return self._errors({"title": ["can't be blank"]})
        if status not in ("active", "draft"):
            return self._errors({"status": ["invalid"]})
        variants = variants or []
        if not variants:
            return self._errors({"variants": ["must have at least one variant"]})
        for v in variants:
            if not isinstance(v, dict):
                return self._errors({"variants": ["each variant must be an object"]})
            if not v.get("title"):
                return self._errors({"variants": [{"title": ["can't be blank"]}]})
            price = _money_validate(v.get("price"))
            if price is None:
                return self._errors({"variants": [{"price": ["is invalid"]}]})
            if v.get("inventory_policy", "deny") not in REFERENCE_TABLES["inventory_policy"]:
                return self._errors({"inventory_policy": ["invalid"]})
            if v.get("inventory_management", "shopify") not in REFERENCE_TABLES["inventory_management"]:
                return self._errors({"inventory_management": ["invalid"]})
            if v.get("weight_unit", "kg") not in REFERENCE_TABLES["weight_unit"]:
                return self._errors({"weight_unit": ["invalid"]})
        for opt in (options or []):
            if not isinstance(opt, dict):
                return self._errors({"options": ["each option must be an object"]})

        pid = self._next_id("product_id_seq")
        now = self._now()
        handle = re.sub(r"[^a-z0-9\-]", "", title.lower().replace(" ", "-").replace("&", "and")).strip("-")
        prod = Product(
            id=pid, title=title, body_html=body_html, vendor=vendor or "",
            product_type=product_type, handle=handle, status=status, tags=tags,
            created_at=now, updated_at=now,
            published_at=now if status == "active" else None,
            options=options or [], variants=[], images=[])
        self.config.products[pid] = prod

        for i, vdata in enumerate(variants, start=1):
            vid = self._next_id("variant_id_seq")
            iid = self._next_id("inventory_item_id_seq")
            sku = vdata.get("sku", "")
            ii = InventoryItem(id=iid, sku=sku, tracked=True,
                               requires_shipping=vdata.get("requires_shipping", True),
                               cost=None, country_code_of_origin=None)
            self.config.inventory_items[ii.id] = ii
            variant = Variant(
                id=vid, product_id=pid, title=vdata.get("title"),
                option1=vdata.get("option1"), option2=vdata.get("option2"),
                option3=vdata.get("option3"), sku=sku,
                barcode=vdata.get("barcode"), price=_money_validate(vdata.get("price")),
                compare_at_price=vdata.get("compare_at_price"),
                position=i, grams=vdata.get("grams", int(round(vdata.get("weight", 0) * 1000))
                                            if vdata.get("weight_unit", "kg") == "kg" else 0),
                weight=vdata.get("weight", 0.0), weight_unit=vdata.get("weight_unit", "kg"),
                taxable=vdata.get("taxable", True),
                requires_shipping=vdata.get("requires_shipping", True),
                inventory_management=vdata.get("inventory_management", "shopify"),
                inventory_policy=vdata.get("inventory_policy", "deny"),
                inventory_item_id=iid, inventory_quantity=0, old_inventory_quantity=0,
                created_at=now, updated_at=now)
            prod.variants.append(variant)
        return {"product": prod.model_dump()}

    @tool
    def update_product(self, id: int, title: Optional[str] = None, body_html: Optional[str] = None,
                       vendor: Optional[str] = None, product_type: Optional[str] = None,
                       status: Optional[str] = None, tags: Optional[str] = None) -> dict:
        """Edit product-level metadata.

        Args:
            id: Product id.
            title: New title.
            body_html: New description.
            vendor: New vendor.
            product_type: New product type.
            status: active|draft|archived.
            tags: New tags.

        Returns:
            The updated product.
        """
        p = self.config.products.get(id)
        if p is None:
            return self._errors({"id": ["not found"]})
        if status is not None and status not in REFERENCE_TABLES["product_status"]:
            return self._errors({"status": ["invalid"]})
        if title is not None:
            if not str(title).strip():
                return self._errors({"title": ["can't be blank"]})
            p.title = title
            p.handle = re.sub(r"[^a-z0-9\-]", "", title.lower().replace(" ", "-").replace("&", "and")).strip("-")
        if body_html is not None:
            p.body_html = body_html
        if vendor is not None:
            p.vendor = vendor
        if product_type is not None:
            p.product_type = product_type
        if tags is not None:
            p.tags = tags
        if status is not None:
            p.status = status
            if status == "active" and p.published_at is None:
                p.published_at = self._now()
            elif status == "archived":
                p.published_at = None
        p.updated_at = self._now()
        return {"product": p.model_dump()}

    @tool
    def archive_product(self, id: int) -> dict:
        """Terminally archive a product.

        Args:
            id: Product id.

        Returns:
            The archived product.
        """
        p = self.config.products.get(id)
        if p is None:
            return self._errors({"id": ["not found"]})
        if p.status == "archived":
            return self._errors({"status": ["already archived"]})
        p.status = "archived"
        p.published_at = None
        p.updated_at = self._now()
        return {"product": p.model_dump()}

    @tool
    def create_variant(self, product_id: int, title: str, price: str, sku: Optional[str] = None,
                       barcode: Optional[str] = None, option1: Optional[str] = None,
                       inventory_policy: str = "deny", inventory_management: str = "shopify",
                       weight: float = 0.0, weight_unit: str = "kg", taxable: bool = True,
                       requires_shipping: bool = True) -> dict:
        """Add a sellable variant with its inventory item to a product.

        Args:
            product_id: Owning product id.
            title: Variant title.
            price: Price money string.
            sku: SKU.
            barcode: Barcode.
            option1: Option 1 value.
            inventory_policy: deny|continue.
            inventory_management: shopify|not_managed.
            weight: Weight.
            weight_unit: kg|lb|oz|g.
            taxable: Taxable.
            requires_shipping: Requires shipping.

        Returns:
            The created variant.
        """
        p = self.config.products.get(product_id)
        if p is None:
            return self._errors({"product_id": ["not found"]})
        if not title:
            return self._errors({"title": ["can't be blank"]})
        price_str = _money_validate(price)
        if price_str is None:
            return self._errors({"price": ["is invalid"]})
        if inventory_policy not in REFERENCE_TABLES["inventory_policy"]:
            return self._errors({"inventory_policy": ["invalid"]})
        if inventory_management not in REFERENCE_TABLES["inventory_management"]:
            return self._errors({"inventory_management": ["invalid"]})
        if weight_unit not in REFERENCE_TABLES["weight_unit"]:
            return self._errors({"weight_unit": ["invalid"]})
        if weight < 0:
            return self._errors({"weight": ["must be non-negative"]})
        vid = self._next_id("variant_id_seq")
        iid = self._next_id("inventory_item_id_seq")
        now = self._now()
        ii = InventoryItem(id=iid, sku=sku or "", tracked=True, requires_shipping=requires_shipping,
                           cost=None, country_code_of_origin=None)
        self.config.inventory_items[ii.id] = ii
        pos = (max(v.position for v in p.variants) + 1) if p.variants else 1
        grams = int(round(weight * 1000)) if weight_unit == "kg" else int(round(weight))
        variant = Variant(
            id=vid, product_id=product_id, title=title, option1=option1, option2=None, option3=None,
            sku=sku or "", barcode=barcode, price=price_str, compare_at_price=None, position=pos,
            grams=grams, weight=weight, weight_unit=weight_unit, taxable=taxable,
            requires_shipping=requires_shipping, inventory_management=inventory_management,
            inventory_policy=inventory_policy, inventory_item_id=iid, inventory_quantity=0,
            old_inventory_quantity=0, created_at=now, updated_at=now)
        p.variants.append(variant)
        p.updated_at = now
        return {"variant": variant.model_dump()}

    @tool
    def update_variant(self, id: int, price: Optional[str] = None,
                       compare_at_price: Optional[str] = None, sku: Optional[str] = None,
                       barcode: Optional[str] = None, inventory_policy: Optional[str] = None) -> dict:
        """Edit variant pricing, SKU, barcode, and inventory policy.

        Args:
            id: Variant id.
            price: New price.
            compare_at_price: Comparison price.
            sku: New SKU.
            barcode: New barcode.
            inventory_policy: deny|continue.

        Returns:
            The updated variant.
        """
        variant = self._get_variant(id)
        if variant is None:
            return self._errors({"id": ["not found"]})
        new_price = variant.price
        if price is not None:
            p = _money_validate(price)
            if p is None:
                return self._errors({"price": ["is invalid"]})
            new_price = p
        new_cp = variant.compare_at_price
        if compare_at_price is not None:
            cp = _money_validate(compare_at_price)
            if cp is None:
                return self._errors({"compare_at_price": ["is invalid"]})
            new_cp = cp
        if inventory_policy is not None:
            if inventory_policy not in REFERENCE_TABLES["inventory_policy"]:
                return self._errors({"inventory_policy": ["invalid"]})
        variant.price = new_price
        variant.compare_at_price = new_cp
        if sku is not None:
            variant.sku = sku
            if variant.inventory_item_id in self.config.inventory_items:
                self.config.inventory_items[variant.inventory_item_id].sku = sku
        if barcode is not None:
            variant.barcode = barcode
        if inventory_policy is not None:
            variant.inventory_policy = inventory_policy
        variant.updated_at = self._now()
        prod = self._get_product_of_variant(id)
        if prod:
            prod.updated_at = self._now()
        return {"variant": variant.model_dump()}

    @tool
    def set_inventory_level(self, inventory_item_id: int, location_id: int, available: int) -> dict:
        """Set available stock for one inventory item at one location to an exact count.

        Args:
            inventory_item_id: Inventory item id.
            location_id: Location id.
            available: Exact available count.

        Returns:
            The inventory level.
        """
        if inventory_item_id not in self.config.inventory_items:
            return self._errors({"inventory_item_id": ["not found"]})
        loc = self.config.locations.get(location_id)
        if loc is None or not loc.active:
            return self._errors({"location_id": ["unavailable or inactive"]})
        if available < 0:
            return self._errors({"available": ["must be non-negative"]})
        lvl = self._locate(inventory_item_id, location_id)
        if lvl.available != available:
            lvl.available = available
            lvl.updated_at = self._now()
            self._refresh_variant_quantity(inventory_item_id)
        return {"inventory_level": lvl.model_dump()}

    @tool
    def adjust_inventory_level(self, inventory_item_id: int, location_id: int,
                               available_adjustment: int) -> dict:
        """Apply a signed delta to available stock.

        Args:
            inventory_item_id: Inventory item id.
            location_id: Location id.
            available_adjustment: Signed delta.

        Returns:
            The inventory level.
        """
        if inventory_item_id not in self.config.inventory_items:
            return self._errors({"inventory_item_id": ["not found"]})
        loc = self.config.locations.get(location_id)
        if loc is None or not loc.active:
            return self._errors({"location_id": ["unavailable or inactive"]})
        lvl = self._locate(inventory_item_id, location_id)
        lvl.available += available_adjustment
        lvl.updated_at = self._now()
        self._refresh_variant_quantity(inventory_item_id)
        return {"inventory_level": lvl.model_dump()}

    @tool
    def list_inventory_levels(self, inventory_item_id: Optional[int] = None,
                              location_id: Optional[int] = None, limit: int = 50) -> dict:
        """List per-location stock levels, optionally filtered by item and/or location.

        Args:
            inventory_item_id: Only return levels for this inventory item.
            location_id: Only return levels held at this location.
            limit: Maximum number of levels to return.

        Returns:
            The matching inventory levels with inventory_item_id, location_id,
            available and updated_at.
        """
        levels = sorted(self.config.inventory_levels,
                        key=lambda l: (l.inventory_item_id, l.location_id))
        if inventory_item_id is not None:
            levels = [l for l in levels if l.inventory_item_id == inventory_item_id]
        if location_id is not None:
            levels = [l for l in levels if l.location_id == location_id]
        cap = max(0, limit) if isinstance(limit, int) else 0
        return {"inventory_levels": [l.model_dump() for l in levels[:cap]]}

    def _draft_totals(self, draft: DraftOrder) -> None:
        subtotal = sum(_money_to_int(li.price) * li.quantity for li in draft.line_items)
        draft.subtotal_price = _int_to_money(subtotal)
        draft.total_tax = "0.00"
        draft.total_price = _int_to_money(subtotal)

    @tool
    def create_draft_order(self, email: Optional[str] = None, customer_found: Optional[dict] = None,
                           line_items: Optional[list] = None, shipping_address: Optional[dict] = None,
                           shipping_line: Optional[dict] = None, note: Optional[str] = None,
                           tags: str = "") -> dict:
        """Create an open draft offer for a customer.

        Args:
            email: Buyer email.
            customer_found: Customer reference object.
            line_items: Line items {variant_id, quantity}.
            shipping_address: Shipping address.
            shipping_line: Shipping line.
            note: Note.
            tags: Tags.

        Returns:
            The created draft order.
        """
        line_items = line_items or []
        if not line_items:
            return self._errors({"line_items": ["must have at least one line item"]})
        for li in line_items:
            if not isinstance(li, dict):
                return self._errors({"line_items": ["each line item must be an object"]})
        prepared = []
        for li in line_items:
            vid = li.get("variant_id")
            qty = li.get("quantity", 0)
            variant = self._get_variant(vid) if vid is not None else None
            if variant is None:
                return self._errors({"variant": ["does not exist"]})
            if not isinstance(qty, int) or qty < 1:
                return self._errors({"line_items": [{"quantity": ["must be >= 1"]}]})
            if variant.inventory_policy == "deny":
                if self._sum_available(variant.inventory_item_id) < qty:
                    return self._errors({"line_items": ["not available for order creation"]})
            prepared.append((variant, qty))

        did = self._next_id("draft_id_seq")
        now = self._now()
        cust = None
        if customer_found:
            cid = customer_found.get("id") or customer_found.get("customer_id")
            cust = self.config.customers.get(cid) if cid else None
            if cust is None and customer_found.get("email"):
                for c in self.config.customers.values():
                    if c.email == customer_found["email"]:
                        cust = c
                        break
        draft = DraftOrder(
            id=did, name=f"Draft #{did}", note=note, email=email or (cust.email if cust else None),
            currency=self.config.shop.currency, status="open", line_items=[],
            shipping_address=shipping_address, shipping_line=shipping_line, applied_discount=None,
            tax_lines=[], subtotal_price="0.00", total_tax="0.00", total_price="0.00",
            invoice_url=f"https://{self.config.shop.myshopify_domain}/invoices/{did}",
            invoice_sent_at=None, completed_at=None, order_id=None, created_at=now, updated_at=now,
            tags=tags)
        for variant, qty in prepared:
            product = self._get_product_of_variant(variant.id)
            draft.line_items.append(DraftLineItem(
                id=self._next("line_item_id_seq"), variant_id=variant.id,
                product_id=product.id if product else None, title=product.title if product else "",
                quantity=qty, price=variant.price, sku=variant.sku, grams=variant.grams))
        self._draft_totals(draft)
        self.config.draft_orders[did] = draft
        return {"draft_order": draft.model_dump()}

    @tool
    def get_draft_order(self, id: int) -> dict:
        """Read a draft order.

        Args:
            id: Draft order id.

        Returns:
            The draft order.
        """
        d = self.config.draft_orders.get(id)
        if d is None:
            return self._errors({"id": ["not found"]})
        return {"draft_order": d.model_dump()}

    @tool
    def complete_draft_order(self, id: int, payment_pending: bool = False) -> dict:
        """Convert a completed draft into an order.

        Args:
            id: Draft order id.
            payment_pending: Mark payment as pending.

        Returns:
            The updated draft order.
        """
        draft = self.config.draft_orders.get(id)
        if draft is None:
            return self._errors({"id": ["not found"]})
        if draft.status == "completed" or draft.order_id is not None:
            return self._errors({"base": ["draft already completed"]})
        for li in draft.line_items:
            if li.variant_id is None:
                continue
            variant = self._get_variant(li.variant_id)
            if variant is None:
                return self._errors({"variant": ["does not exist"]})
            if variant.inventory_policy == "deny":
                if self._sum_available(variant.inventory_item_id) < li.quantity:
                    return self._errors({"line_items": ["not available for order creation"]})

        now = self._now()
        order_id = self._next_id("order_id_seq")
        order_number = self._next("order_seq")
        location_id = self._default_location().id if self._default_location() else None

        # Determine customer
        customer_summary = None
        email = draft.email
        if email:
            for c in self.config.customers.values():
                if c.email == email:
                    customer_summary = self._customer_summary(c)
                    break

        line_items = []
        weight = 0
        subtotal = 0
        for li in draft.line_items:
            variant = self._get_variant(li.variant_id) if li.variant_id else None
            product = self._get_product_of_variant(li.variant_id) if li.variant_id else None
            ol = OrderLineItem(
                id=self._next("line_item_id_seq"), order_id=order_id,
                product_id=product.id if product else None,
                variant_id=variant.id if variant else None,
                title=product.title if product else "",
                variant_title=variant.title if variant else None,
                sku=variant.sku if variant else None,
                quantity=li.quantity, price=li.price, total_discount="0.00",
                fulfillment_status=None, fulfillable_quantity=li.quantity,
                requires_shipping=variant.requires_shipping if variant else True,
                taxable=variant.taxable if variant else True, gift_card=False,
                grams=variant.grams if variant else 0)
            line_items.append(ol)
            weight += ol.grams * ol.quantity
            subtotal += _money_to_int(ol.price) * ol.quantity

        # Decrement inventory
        for li in draft.line_items:
            if li.variant_id is None:
                continue
            variant = self._get_variant(li.variant_id)
            if variant is None:
                continue
            self._decrement_inventory(variant.inventory_item_id, location_id, li.quantity)

        order = Order(
            id=order_id, name=f"#{order_number}", order_number=order_number,
            email=email, contact_email=email, phone=None, customer=customer_summary,
            currency=self.config.shop.currency, created_at=now, updated_at=now, processed_at=now,
            cancelled_at=None, cancel_reason=None, closed_at=None, confirmed=True,
            financial_status="pending", fulfillment_status="unfulfilled",
            gateway="shopify_payments", payment_gateway_names=["shopify_payments"],
            line_items=line_items, shipping_address=draft.shipping_address,
            billing_address=draft.billing_address,
            shipping_lines=[{"id": self._next("line_item_id_seq"), "title": "Ground", "price": "0.00",
                             "code": "Ground", "source": "shopify", "carrier_identifier": None}]
            if draft.shipping_line else [],
            tax_lines=[], discount_codes=[], subtotal_price=draft.subtotal_price,
            total_discounts="0.00", total_line_items_price=draft.subtotal_price,
            total_tax=draft.total_tax, total_price=draft.total_price,
            total_outstanding=draft.total_price, total_weight=weight,
            fulfillments=[], refunds=[], note=draft.note, tags=draft.tags, location_id=location_id)
        self.config.orders[order_id] = order
        self._bump_customer_order(customer_summary, order.total_price)
        if customer_summary:
            order.customer = self._customer_summary(self.config.customers[customer_summary["id"]])

        draft.status = "completed"
        draft.completed_at = now
        draft.order_id = order_id
        draft.updated_at = now
        return {"draft_order": draft.model_dump()}

    @tool
    def create_order(self, customer: Optional[dict] = None, line_items: Optional[list] = None,
                     shipping_address: Optional[dict] = None, billing_address: Optional[dict] = None,
                     shipping_lines: Optional[list] = None, note: Optional[str] = None,
                     tags: str = "", financial_status: str = "pending", send_receipt: bool = False,
                     inventory_behaviour: str = "decrement") -> dict:
        """Create an order directly.

        Args:
            customer: Customer object or customer_id.
            line_items: Line items {variant_id, quantity}.
            shipping_address: Shipping address.
            billing_address: Billing address.
            shipping_lines: Shipping lines.
            note: Note.
            tags: Tags.
            financial_status: pending|authorized|paid.
            send_receipt: Send receipt.
            inventory_behaviour: decrement|bypass.

        Returns:
            The created order.
        """
        if financial_status not in ("pending", "authorized", "paid"):
            return self._errors({"financial_status": ["invalid"]})
        if inventory_behaviour not in ("decrement", "bypass"):
            return self._errors({"inventory_behaviour": ["invalid"]})
        line_items = line_items or []
        if not line_items:
            return self._errors({"line_items": ["must have at least one line item"]})
        for li in line_items:
            if not isinstance(li, dict):
                return self._errors({"line_items": ["each line item must be an object"]})
        for sl in (shipping_lines or []):
            if not isinstance(sl, dict):
                return self._errors({"shipping_lines": ["each shipping line must be an object"]})

        customer_summary = None
        if customer:
            cid = customer.get("id") or customer.get("customer_id")
            cust = self.config.customers.get(cid) if cid else None
            if cust is None and customer.get("email"):
                for c in self.config.customers.values():
                    if c.email == customer["email"]:
                        cust = c
                        break
            if cust is not None:
                customer_summary = self._customer_summary(cust)
                if shipping_address is None and cust.default_address:
                    shipping_address = cust.default_address

        prepared = []
        for li in line_items:
            vid = li.get("variant_id")
            qty = li.get("quantity", 0)
            variant = self._get_variant(vid) if vid is not None else None
            if variant is None:
                return self._errors({"variant": ["does not exist"]})
            if not isinstance(qty, int) or qty < 1:
                return self._errors({"line_items": [{"quantity": ["must be >= 1"]}]})
            if inventory_behaviour == "decrement" and variant.inventory_policy == "deny":
                if self._sum_available(variant.inventory_item_id) < qty:
                    return self._errors({"line_items": ["not available for order creation"]})
            prepared.append((variant, qty))

        now = self._now()
        order_id = self._next_id("order_id_seq")
        order_number = self._next("order_seq")
        location_id = self._default_location().id if self._default_location() else None

        # Decrement inventory first (atomic precondition)
        for variant, qty in prepared:
            if inventory_behaviour == "bypass":
                continue
            ok = self._decrement_inventory(variant.inventory_item_id, location_id, qty)
            if not ok:
                return self._errors({"line_items": ["not available for order creation"]})

        line_models = []
        weight = 0
        subtotal = 0
        for variant, qty in prepared:
            product = self._get_product_of_variant(variant.id)
            ol = OrderLineItem(
                id=self._next("line_item_id_seq"), order_id=order_id,
                product_id=product.id if product else None, variant_id=variant.id,
                title=product.title if product else "", variant_title=variant.title,
                sku=variant.sku, quantity=qty, price=variant.price, total_discount="0.00",
                fulfillment_status=None, fulfillable_quantity=qty,
                requires_shipping=variant.requires_shipping, taxable=variant.taxable,
                gift_card=False, grams=variant.grams)
            line_models.append(ol)
            weight += ol.grams * qty
            subtotal += _money_to_int(ol.price) * qty

        total = _int_to_money(subtotal)
        order = Order(
            id=order_id, name=f"#{order_number}", order_number=order_number,
            email=(customer_summary.get("email") if customer_summary else None),
            contact_email=(customer_summary.get("email") if customer_summary else None),
            phone=None, customer=customer_summary, currency=self.config.shop.currency,
            created_at=now, updated_at=now, processed_at=now, cancelled_at=None,
            cancel_reason=None, closed_at=None, confirmed=True,
            financial_status=financial_status, fulfillment_status="unfulfilled",
            gateway="shopify_payments", payment_gateway_names=["shopify_payments"],
            line_items=line_models, shipping_address=shipping_address,
            billing_address=billing_address,
            shipping_lines=shipping_lines if shipping_lines else
                [{"id": self._next("line_item_id_seq"), "title": "Ground", "price": "0.00",
                  "code": "Ground", "source": "shopify", "carrier_identifier": None}],
            tax_lines=[], discount_codes=[], subtotal_price=total,
            total_discounts="0.00", total_line_items_price=total,
            total_tax="0.00", total_price=total, total_outstanding=total, total_weight=weight,
            fulfillments=[], refunds=[], note=note, tags=tags, location_id=location_id)
        self.config.orders[order_id] = order

        if customer_summary:
            self._bump_customer_order(customer_summary, total)
            order.customer = self._customer_summary(self.config.customers[customer_summary["id"]])

        if financial_status == "paid":
            self._record_transaction(order, kind="sale", amount=total,
                                     currency=self.config.shop.currency,
                                     gateway="shopify_payments", status="success")
            order.total_outstanding = "0.00"
        elif financial_status == "authorized":
            self._record_transaction(order, kind="authorization", amount=total,
                                     currency=self.config.shop.currency,
                                     gateway="shopify_payments", status="success")
        return {"order": order.model_dump()}

    @tool
    def list_orders(self, status: str = "any", financial_status: Optional[str] = None,
                    fulfillment_status: Optional[str] = None, created_at_min: Optional[str] = None,
                    created_at_max: Optional[str] = None, ids: Optional[list] = None,
                    limit: int = 50) -> dict:
        """Browse orders by status and filters.

        Args:
            status: open|closed|cancelled|any.
            financial_status: Filter by financial status.
            fulfillment_status: Filter by fulfillment status.
            created_at_min: Lower bound timestamp.
            created_at_max: Upper bound timestamp.
            ids: Filter by order ids.
            limit: Max rows.

        Returns:
            The orders array.
        """
        if status not in REFERENCE_TABLES["order_status"]:
            return self._errors({"status": ["invalid"]})
        if financial_status is not None and financial_status not in REFERENCE_TABLES["financial_status"]:
            return self._errors({"financial_status": ["invalid"]})
        if fulfillment_status is not None and fulfillment_status not in REFERENCE_TABLES["fulfillment_status"]:
            return self._errors({"fulfillment_status": ["invalid"]})

        orders = sorted(self.config.orders.values(), key=lambda o: o.id)
        if status == "open":
            orders = [o for o in orders if o.cancelled_at is None and o.closed_at is None]
        elif status == "closed":
            orders = [o for o in orders if o.closed_at is not None and o.cancelled_at is None]
        elif status == "cancelled":
            orders = [o for o in orders if o.cancelled_at is not None]
        if financial_status is not None:
            orders = [o for o in orders if o.financial_status == financial_status]
        if fulfillment_status is not None:
            orders = [o for o in orders if o.fulfillment_status == fulfillment_status]
        if created_at_min is not None:
            orders = [o for o in orders if o.created_at >= created_at_min]
        if created_at_max is not None:
            orders = [o for o in orders if o.created_at <= created_at_max]
        if ids is not None:
            idset = set(int(i) for i in ids if str(i).isdigit() or (isinstance(i, int)))
            orders = [o for o in orders if o.id in idset]
        return {"orders": [o.model_dump() for o in orders[:max(0, limit)]]}

    @tool
    def get_order(self, id: int) -> dict:
        """Read a full order including line items, fulfillments, and refunds.

        Args:
            id: Order id.

        Returns:
            The order object.
        """
        o = self.config.orders.get(id)
        if o is None:
            return self._errors({"id": ["not found"]})
        return {"order": o.model_dump()}

    @tool
    def capture_payment(self, id: int, amount: str, kind: str, currency: Optional[str] = None,
                        gateway: str = "shopify_payments", authorization: Optional[str] = None,
                        parent_id: Optional[int] = None) -> dict:
        """Capture an authorization or a sale to move an order to paid.

        Partial captures are supported; each successful capture subtracts its amount from the outstanding balance.
        Amounts above that balance are refused, and paid, cancelled, partially refunded,
        refunded and voided orders are not capturable.

        Args:
            id: Order id.
            amount: Money string to capture.
            kind: capture|sale.
            currency: Currency.
            gateway: Payment gateway.
            authorization: Authorization reference.
            parent_id: Parent transaction id.

        Returns:
            The transaction.
        """
        order = self.config.orders.get(id)
        if order is None:
            return self._errors({"id": ["not found"]})
        if kind not in ("capture", "sale"):
            return self._errors({"kind": ["invalid"]})
        amount_str = _money_validate(amount)
        if amount_str is None:
            return self._errors({"amount": ["is invalid"]})
        if order.cancelled_at is not None:
            return self._errors({"base": ["order not capturable"]})
        if order.financial_status in ("paid", "partially_refunded", "refunded", "voided"):
            return self._errors({"base": ["order not capturable"]})
        if kind == "capture":
            if order.financial_status not in ("authorized", "partially_paid"):
                return self._errors({"base": ["order not capturable"]})
            hold = self.config.shop.policy_windows.capture_hold_days
            due = self._parse_date(order.created_at) + timedelta(days=hold)
            if self._today() > due:
                return self._errors({"base": ["authorization expired"]})
        elif kind == "sale":
            if order.financial_status != "pending":
                return self._errors({"base": ["order not capturable"]})
        outstanding = _money_to_int(order.total_outstanding)
        amt = _money_to_int(amount_str)
        if amt > outstanding:
            return self._errors({"amount": ["exceeds outstanding balance"]})
        tx = self._record_transaction(order, kind=kind, amount=amount_str,
                                      currency=currency or self.config.shop.currency,
                                      gateway=gateway, status="success",
                                      parent_id=parent_id, authorization=authorization or "Authorization")
        if amt >= outstanding:
            order.financial_status = "paid"
            order.total_outstanding = "0.00"
        else:
            order.financial_status = "partially_paid"
            order.total_outstanding = _int_to_money(outstanding - amt)
        order.updated_at = self._now()
        return {"transaction": tx.model_dump()}

    @tool
    def void_payment(self, id: int, amount: str, parent_id: Optional[int] = None, kind: str = "void") -> dict:
        """Void a pending or authorized order.

        Args:
            id: Order id.
            amount: Money string to void.
            parent_id: Parent transaction id.
            kind: void.

        Returns:
            The transaction.
        """
        order = self.config.orders.get(id)
        if order is None:
            return self._errors({"id": ["not found"]})
        amount_str = _money_validate(amount)
        if amount_str is None:
            return self._errors({"amount": ["is invalid"]})
        if order.financial_status not in ("pending", "authorized"):
            return self._errors({"base": ["order not voidable"]})
        tx = self._record_transaction(order, kind="void", amount=amount_str,
                                      currency=self.config.shop.currency,
                                      gateway="shopify_payments", status="success", parent_id=parent_id)
        order.financial_status = "voided"
        order.total_outstanding = "0.00"
        order.updated_at = self._now()
        return {"transaction": tx.model_dump()}

    @tool
    def list_order_transactions(self, id: int) -> dict:
        """List all transactions for an order.

        Args:
            id: Order id.

        Returns:
            The transactions array.
        """
        order = self.config.orders.get(id)
        if order is None:
            return self._errors({"id": ["not found"]})
        txs = [t for t in self.config.transactions.values() if t.order_id == id]
        txs.sort(key=lambda t: t.id)
        return {"transactions": [t.model_dump() for t in txs]}

    @tool
    def fulfill_order(self, order_id: int, line_items: Optional[list] = None,
                      location_id: Optional[int] = None, tracking_company: Optional[str] = None,
                      tracking_number: Optional[str] = None, notify_customer: bool = False) -> dict:
        """Fulfill all or selected line items from a location.

        Args:
            order_id: Order id.
            line_items: Line items {id, quantity} to fulfill.
            location_id: Fulfillment location id.
            tracking_company: Carrier.
            tracking_number: Tracking number.
            notify_customer: Notify customer.

        Returns:
            The fulfillment.
        """
        order = self.config.orders.get(order_id)
        if order is None:
            return self._errors({"order_id": ["not found"]})
        if order.cancelled_at is not None:
            return self._errors({"base": ["cannot fulfill cancelled order"]})
        if location_id is None:
            location_id = order.location_id or (self._default_location().id if self._default_location() else None)
        loc = self.config.locations.get(location_id)
        if loc is None or not loc.active:
            return self._errors({"location_id": ["unavailable or inactive"]})
        for spec in (line_items or []):
            if not isinstance(spec, dict):
                return self._errors({"line_items": ["each line item must be an object"]})

        include_all = not line_items or len(line_items) == 0
        fulfill_map: Dict[int, int] = {}
        for ol in order.line_items:
            remaining = ol.fulfillable_quantity
            if remaining <= 0:
                continue
            if include_all:
                fulfill_map[ol.id] = remaining
            else:
                for spec in line_items:
                    if spec.get("id") == ol.id:
                        qty = spec.get("quantity", remaining)
                        if not isinstance(qty, int) or qty < 1:
                            return self._errors({"line_items": [{"quantity": ["must be >= 1"]}]})
                        fulfill_map[ol.id] = min(qty, remaining)
        if not fulfill_map:
            return self._errors({"base": ["nothing to fulfill"]})

        # Check inventory & decrement atomically
        for ol in order.line_items:
            if ol.id not in fulfill_map:
                continue
            qty = fulfill_map[ol.id]
            variant = self._get_variant(ol.variant_id) if ol.variant_id else None
            if variant is None:
                return self._errors({"variant": ["does not exist"]})
            lvl = self._locate(variant.inventory_item_id, location_id)
            if lvl.available < qty:
                return self._errors({"inventory": ["insufficient at location"]})
        for ol in order.line_items:
            if ol.id not in fulfill_map:
                continue
            qty = fulfill_map[ol.id]
            variant = self._get_variant(ol.variant_id) if ol.variant_id else None
            if variant is not None:
                lvl = self._locate(variant.inventory_item_id, location_id)
                lvl.available -= qty
                lvl.updated_at = self._now()
                self._refresh_variant_quantity(variant.inventory_item_id)

        now = self._now()
        fnum = len(order.fulfillments) + 1
        fid = self._next_id("fulfillment_id_seq")
        fline_items = []
        for ol in order.line_items:
            if ol.id in fulfill_map:
                product = self._get_product_of_variant(ol.variant_id) if ol.variant_id else None
                fline_items.append(FulfillmentLineItem(
                    id=ol.id, product_id=product.id if product else None,
                    variant_id=ol.variant_id, title=ol.title, quantity=fulfill_map[ol.id]))
        tracking_urls = []
        if tracking_number:
            base = f"https://track.{str(tracking_company).lower()}.com" if tracking_company else "https://track.example.com"
            tracking_urls = [f"{base}/{tracking_number}"]
        fulfillment = Fulfillment(
            id=fid, order_id=order_id, location_id=location_id,
            name=f"#{order.order_number}.{fnum}", status="success",
            shipment_status=None, tracking_company=tracking_company,
            tracking_number=tracking_number,
            tracking_numbers=[tracking_number] if tracking_number else [],
            tracking_url=tracking_urls[0] if tracking_urls else None,
            tracking_urls=tracking_urls, line_items=fline_items, created_at=now, updated_at=now)
        order.fulfillments.append(fulfillment)

        for ol in order.line_items:
            if ol.id in fulfill_map:
                ol.fulfillable_quantity -= fulfill_map[ol.id]
                ol.fulfillment_status = "fulfilled" if ol.fulfillable_quantity == 0 else "partial"
        all_fulfilled = all(ol.fulfillable_quantity == 0 for ol in order.line_items)
        order.fulfillment_status = "fulfilled" if all_fulfilled else "partial"
        order.updated_at = now
        return {"fulfillment": fulfillment.model_dump()}

    @tool
    def cancel_order(self, id: int, reason: str = "other", restock: bool = True,
                     email: Optional[str] = None) -> dict:
        """Cancel an open order.

        Args:
            id: Order id.
            reason: customer|inventory|fraud|other.
            restock: Restock inventory.
            email: Notify email.

        Returns:
            The cancelled order.
        """
        order = self.config.orders.get(id)
        if order is None:
            return self._errors({"id": ["not found"]})
        if order.cancelled_at is not None:
            return self._errors({"base": ["order already cancelled"]})
        if reason not in REFERENCE_TABLES["cancel_reason"]:
            return self._errors({"reason": ["invalid"]})
        now = self._now()
        if restock:
            for ol in order.line_items:
                variant = self._get_variant(ol.variant_id) if ol.variant_id else None
                if variant is None:
                    continue
                # restock the unfulfilled (available-to-sell) quantity
                if ol.fulfillable_quantity > 0:
                    self._increment_inventory(variant.inventory_item_id, order.location_id, ol.fulfillable_quantity)
        order.cancelled_at = now
        order.cancel_reason = reason
        if order.financial_status in ("pending", "authorized"):
            order.financial_status = "voided"
            order.total_outstanding = "0.00"
        order.updated_at = now
        return {"order": order.model_dump()}

    @tool
    def close_order(self, id: int) -> dict:
        """Archivally close an order.

        Args:
            id: Order id.

        Returns:
            The closed order.
        """
        order = self.config.orders.get(id)
        if order is None:
            return self._errors({"id": ["not found"]})
        if order.closed_at is not None:
            return self._errors({"base": ["order already closed"]})
        if order.cancelled_at is not None:
            return self._errors({"base": ["cannot close cancelled order"]})
        order.closed_at = self._now()
        order.updated_at = self._now()
        return {"order": order.model_dump()}

    @tool
    def create_refund(self, id: int, note: Optional[str] = None, restock: bool = False,
                      restock_type: str = "no_restock", refund_line_items: Optional[list] = None,
                      transactions: Optional[list] = None, restock_override: bool = False) -> dict:
        """Refund all or part of an order.

        Args:
            id: Order id.
            note: Note.
            restock: Restock inventory.
            restock_type: cancel|return|no_restock.
            refund_line_items: Refunded line items.
            transactions: Refund transactions.
            restock_override: Bypass return-window check.

        Returns:
            The refund.
        """
        order = self.config.orders.get(id)
        if order is None:
            return self._errors({"id": ["not found"]})
        if order.cancelled_at is not None:
            return self._errors({"base": ["order already cancelled"]})
        refund_line_items = refund_line_items or []
        if not refund_line_items:
            return self._errors({"refund_line_items": ["must have at least one line item"]})
        if restock_type not in REFERENCE_TABLES["restock_type"]:
            return self._errors({"restock_type": ["invalid"]})
        for spec in (refund_line_items or []):
            if not isinstance(spec, dict):
                return self._errors({"refund_line_items": ["each line item must be an object"]})
        for spec in (transactions or []):
            if not isinstance(spec, dict):
                return self._errors({"transactions": ["each transaction must be an object"]})
        refunded_counts = self._refunded_quantities(order)

        # Refundable cap is the amount actually paid, not total_outstanding,
        # so paid orders can be refunded and partially_refunded -> refunded
        # progressions are reachable.
        refundable = 0
        for tx in self._order_transactions(order.id):
            if tx.kind in ("sale", "capture") and tx.status == "success":
                refundable += _money_to_int(tx.amount)
            elif tx.kind == "refund" and tx.status == "success":
                refundable -= _money_to_int(tx.amount)
        if refundable <= 0:
            refundable = _money_to_int(order.total_price)
        plan = []
        total_plan = 0
        for spec in refund_line_items:
            oli = None
            for ol in order.line_items:
                if ol.id == spec.get("line_item_id"):
                    oli = ol
                    break
            if oli is None:
                return self._errors({"line_item_id": [f"{spec.get('line_item_id')} not found"]})
            qty = spec.get("quantity", 0)
            if not isinstance(qty, int) or qty < 1:
                return self._errors({"quantity": ["must be >= 1"]})
            already = refunded_counts.get(oli.id, 0)
            max_qty = oli.quantity - already
            if qty > max_qty:
                return self._errors({"quantity": [f"exceeds refundable quantity {max_qty}"]})
            rtype = spec.get("restock_type", restock_type)
            if rtype not in REFERENCE_TABLES["restock_type"]:
                return self._errors({"restock_type": ["invalid"]})
            subtotal = _money_to_int(oli.price) * qty
            total_plan += subtotal
            plan.append({"oli": oli, "qty": qty, "restock_type": rtype,
                         "location_id": spec.get("location_id"),
                         "subtotal": _int_to_money(subtotal)})

        tx_amount = 0
        tx_specs = transactions or []
        for txspec in tx_specs:
            amt = _money_validate(txspec.get("amount"))
            if amt is None:
                return self._errors({"transactions": [{"amount": ["is invalid"]}]})
            tx_amount += _money_to_int(amt)

        actual_refund = total_plan if total_plan > 0 else tx_amount
        if actual_refund > refundable:
            return self._errors({"base": ["refund exceeds refundable amount"]})

        # Return-window check
        for entry in plan:
            if restock and entry["restock_type"] in ("return", "cancel") and not restock_override:
                fulfilled_at = None
                for f in order.fulfillments:
                    for fl in f.line_items:
                        if fl.id == entry["oli"].id:
                            fulfilled_at = f.created_at
                if fulfilled_at is not None:
                    win = self.config.shop.policy_windows.return_window_days
                    due = self._parse_date(fulfilled_at) + timedelta(days=win)
                    if self._today() > due:
                        return self._errors({"base": ["return window closed"]})

        # Increment inventory for restocked entries
        for entry in plan:
            if restock and entry["restock_type"] in ("return", "cancel"):
                variant = self._get_variant(entry["oli"].variant_id) if entry["oli"].variant_id else None
                if variant is not None:
                    loc_id = entry["location_id"] or order.location_id
                    self._increment_inventory(variant.inventory_item_id, loc_id, entry["qty"])

        now = self._now()
        rid = self._next_id("refund_id_seq")
        refund_txs = []
        if not tx_specs:
            if actual_refund > 0:
                refund_txs.append({"amount": _int_to_money(actual_refund), "gateway": "shopify_payments",
                                   "parent_id": None})
        else:
            for txspec in tx_specs:
                refund_txs.append({"amount": _money_validate(txspec["amount"]),
                                   "gateway": txspec.get("gateway", "shopify_payments"),
                                   "parent_id": txspec.get("parent_id")})

        rli_models = [RefundLineItem(
            id=self._next("line_item_id_seq"), line_item_id=e["oli"].id, quantity=e["qty"],
            restock_type=e["restock_type"], location_id=e["location_id"] or order.location_id,
            subtotal=e["subtotal"], total_tax="0.00") for e in plan]
        tx_models = [self._record_transaction(order, kind="refund", amount=t["amount"],
                                              currency=self.config.shop.currency,
                                              gateway=t["gateway"], status="success",
                                              parent_id=t["parent_id"]) for t in refund_txs]
        refund = Refund(id=rid, order_id=order.id, note=note, restock=restock,
                        restock_type=restock_type, created_at=now, processed_at=now,
                        refund_line_items=rli_models, transactions=tx_models)
        order.refunds.append(refund)

        new_outstanding = refundable - actual_refund
        if new_outstanding <= 0:
            order.financial_status = "refunded"
        elif order.financial_status in ("paid", "partially_refunded"):
            order.financial_status = "partially_refunded"

        # considered_restocked if all fulfilled lines are restocked via return/cancel
        if order.fulfillment_status == "fulfilled":
            all_restocked = True
            for ol in order.line_items:
                if ol.fulfillable_quantity < ol.quantity:  # a fulfilled line
                    recovered = sum(rr.quantity for r in order.refunds
                                    for rr in r.refund_line_items
                                    if rr.line_item_id == ol.id and rr.restock_type in ("return", "cancel"))
                    fulfilled_qty = ol.quantity - ol.fulfillable_quantity
                    if recovered < fulfilled_qty:
                        all_restocked = False
                        break
            if all_restocked:
                order.fulfillment_status = "considered_restocked"
        order.updated_at = now
        return {"refund": refund.model_dump()}

    def _refunded_quantities(self, order: Order) -> Dict[int, int]:
        counts: Dict[int, int] = {}
        for refund in order.refunds:
            for rli in refund.refund_line_items:
                counts[rli.line_item_id] = counts.get(rli.line_item_id, 0) + rli.quantity
        return counts

    @tool
    def list_deadlines(self, kind: Optional[str] = None, subject_id: Optional[int] = None,
                       horizon_days: Optional[int] = None, include_overdue: bool = True) -> dict:
        """Compute the derived obligation inventory.

        Args:
            kind: authorization_capture|fulfillment|return_eligible|draft_expiry.
            subject_id: Filter by subject id.
            horizon_days: Include deadlines within this many days.
            include_overdue: Include overdue deadlines.

        Returns:
            The deadlines array.
        """
        valid_kinds = REFERENCE_TABLES["deadline_kind"]
        if kind is not None and kind not in valid_kinds:
            return self._errors({"kind": ["invalid"]})
        deadlines = []
        dlid = 0
        for order in sorted(self.config.orders.values(), key=lambda o: o.id):
            cap = self._capture_deadline(order)
            if cap:
                deadlines.append(cap)
            ful = self._fulfillment_deadline(order)
            if ful:
                deadlines.append(ful)
            for ret in self._return_deadlines(order):
                deadlines.append(ret)
        for draft in sorted(self.config.draft_orders.values(), key=lambda d: d.id):
            de = self._draft_expiry_deadline(draft)
            if de:
                deadlines.append(de)
        out = []
        for d in deadlines:
            if kind is not None and d["kind"] != kind:
                continue
            if subject_id is not None and d["subject_id"] != subject_id:
                continue
            if horizon_days is not None and d["days_remaining"] > horizon_days:
                continue
            if not include_overdue and d["status"] == "overdue":
                continue
            dlid += 1
            out.append({"deadline_id": dlid, **d})
        out.sort(key=lambda d: (d["subject_id"], d["kind"]))
        return {"deadlines": out}

    @tool
    def check_compliance(self, order_id: Optional[int] = None, horizon_days: Optional[int] = None) -> dict:
        """Recompute all clocks across the store or one order.

        Args:
            order_id: Restrict to one order.
            horizon_days: Only flag obligations within this many days.

        Returns:
            The findings array.
        """
        if order_id is not None and order_id not in self.config.orders:
            return self._errors({"order_id": ["not found"]})
        today = self._today()
        findings = []
        orders = [self.config.orders[order_id]] if order_id is not None else list(self.config.orders.values())
        for order in sorted(orders, key=lambda o: o.id):
            cap = self._capture_deadline(order)
            if cap and cap["status"] == "overdue":
                findings.append({"subject_id": order.id, "kind": "authorization_capture",
                                 "status": "overdue", "due_date": cap["due_date"],
                                 "consequence": "unrecoverable payment hold"})
            ful = self._fulfillment_deadline(order)
            if ful and ful["status"] == "overdue":
                findings.append({"subject_id": order.id, "kind": "fulfillment",
                                 "status": "overdue", "due_date": ful["due_date"],
                                 "consequence": "SLA breach / cancellation risk"})
        if order_id is None:
            for draft in sorted(self.config.draft_orders.values(), key=lambda d: d.id):
                de = self._draft_expiry_deadline(draft)
                if de and de["status"] == "overdue":
                    findings.append({"subject_id": draft.id, "kind": "draft_expiry",
                                     "status": "overdue", "due_date": de["due_date"],
                                     "consequence": "complete or clear"})
        # Inventory oversell under deny
        for p in sorted(self.config.products.values(), key=lambda x: x.id):
            for v in p.variants:
                if v.inventory_policy == "deny" and v.inventory_quantity < 0:
                    findings.append({"subject_id": v.id, "kind": "inventory_oversell",
                                     "status": "overdue", "due_date": None,
                                     "consequence": "negative inventory under deny policy"})
        return {"findings": findings}


TOOL_CLASS = ShopifyMerchantOps