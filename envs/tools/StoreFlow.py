from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any, Union, Set
from src.utils.decorator import tool

# ============================================================
# Database Schema — Entity Models
# ============================================================

class Store(BaseModel):
    """Store configuration."""
    store_id: str = Field(default="str_1", description="Auto-prefixed unique store identifier.")
    name: str = Field(default="My Store", description="Store name (1-255 chars, unique).")
    email: str = Field(default="store@example.com", description="Store contact email.")
    domain: str = Field(default="mystore.myshopify.com", description="Store domain.")
    currency: str = Field(default="USD", description="Default currency ISO 4217.")
    money_format: str = Field(default="${{amount}}", description="Display format.")
    timezone: str = Field(default="America/New_York", description="IANA timezone.")
    weight_unit: str = Field(default="kg", description="Default weight unit.")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp.")


class Product(BaseModel):
    """A sellable product entity."""
    product_id: str = Field(default="", description="Auto-prefixed unique product identifier.")
    title: str = Field(default="", min_length=1, max_length=255, description="Product name.")
    body_html: str = Field(default="", max_length=65536, description="HTML description.")
    vendor: str = Field(default="", max_length=255, description="Manufacturer/supplier.")
    product_type: str = Field(default="", max_length=255, description="Categorization.")
    status: str = Field(default="draft", pattern=r"^(active|draft|archived)$", description="Publication state.")
    tags: List[str] = Field(default=[], description="Search/filter tags.")
    handle: str = Field(default="", max_length=255, description="Auto-generated URL slug.")
    published_at: Optional[str] = Field(default=None, description="ISO 8601 nullable.")
    options: List[dict] = Field(default=[], description="Max 3 options, each dict with name and values.")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp.")
    updated_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp.")


class ProductVariant(BaseModel):
    """A specific variation of a product."""
    variant_id: str = Field(default="", description="Auto-prefixed unique variant identifier.")
    product_id: str = Field(default="", description="FK to Product.")
    title: str = Field(default="", description="Auto-generated title.")
    price: float = Field(default=0.0, ge=0, description="Selling price.")
    compare_at_price: Optional[float] = Field(default=None, ge=0, description="Original price.")
    sku: Optional[str] = Field(default=None, max_length=50, description="Stock-keeping unit.")
    barcode: Optional[str] = Field(default=None, max_length=50, description="UPC/ISBN/EAN.")
    weight: float = Field(default=0.0, ge=0, description="Weight value.")
    weight_unit: str = Field(default="kg", description="Weight unit.")
    requires_shipping: bool = Field(default=True, description="Whether shipping needed.")
    taxable: bool = Field(default=True, description="Whether item is taxable.")
    inventory_policy: str = Field(default="deny", pattern=r"^(deny|continue)$", description="Backorder policy.")
    inventory_management: Optional[str] = Field(default="shopify", description="Inventory tracking system.")
    option1: str = Field(default="", max_length=255, description="First option value.")
    option2: Optional[str] = Field(default=None, max_length=255, description="Second option value.")
    option3: Optional[str] = Field(default=None, max_length=255, description="Third option value.")
    inventory_item_id: str = Field(default="", description="FK to InventoryItem.")
    position: int = Field(default=1, ge=1, description="Display order.")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp.")
    updated_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp.")


class InventoryItem(BaseModel):
    """An inventory tracking item."""
    inventory_item_id: str = Field(default="", description="Auto-prefixed unique inventory identifier.")
    sku: Optional[str] = Field(default=None, max_length=50, description="Stock-keeping unit.")
    tracked: bool = Field(default=True, description="Whether inventory is tracked.")
    requires_shipping: bool = Field(default=True, description="Whether physical shipping needed.")
    cost: Optional[float] = Field(default=None, ge=0, description="Unit cost.")
    country_code_of_origin: Optional[str] = Field(default=None, description="ISO 3166-1 alpha-2.")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp.")
    updated_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp.")


class Location(BaseModel):
    """A physical location for inventory."""
    location_id: str = Field(default="", description="Auto-prefixed unique location identifier.")
    name: str = Field(default="", max_length=255, description="Location name.")
    address1: str = Field(default="", max_length=255, description="Street address.")
    address2: Optional[str] = Field(default=None, description="Secondary address.")
    city: str = Field(default="", max_length=100, description="City.")
    province: Optional[str] = Field(default=None, description="State/province.")
    country_code: str = Field(default="", description="ISO 3166-1 alpha-2.")
    zip: str = Field(default="", max_length=20, description="Postal code.")
    phone: Optional[str] = Field(default=None, description="Contact phone.")
    is_active: bool = Field(default=True, description="Whether location is active.")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp.")


class InventoryLevel(BaseModel):
    """Stock level for an inventory item at a location."""
    inventory_item_id: str = Field(default="", description="FK to InventoryItem.")
    location_id: str = Field(default="", description="FK to Location.")
    available: int = Field(default=0, ge=0, description="Quantity available to sell.")
    reserved: int = Field(default=0, ge=0, description="Quantity reserved.")
    incoming: int = Field(default=0, ge=0, description="Quantity expected.")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp.")
    updated_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp.")


class Collection(BaseModel):
    """A grouping of products."""
    collection_id: str = Field(default="", description="Auto-prefixed unique collection identifier.")
    title: str = Field(default="", max_length=255, description="Collection name.")
    body_html: str = Field(default="", max_length=65536, description="Description.")
    handle: str = Field(default="", max_length=255, description="Auto-generated URL slug.")
    collection_type: str = Field(default="manual", pattern=r"^(manual|smart)$", description="Collection type.")
    published_at: Optional[str] = Field(default=None, description="ISO 8601 nullable.")
    sort_order: str = Field(default="manual", description="Sort key.")
    rules: List[dict] = Field(default=[], description="Smart collection rules.")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp.")
    updated_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp.")


class Customer(BaseModel):
    """A store customer account."""
    customer_id: str = Field(default="", description="Auto-prefixed unique customer identifier.")
    first_name: str = Field(default="", max_length=100, description="Given name.")
    last_name: str = Field(default="", max_length=100, description="Family name.")
    email: str = Field(default="", description="Unique email.")
    phone: Optional[str] = Field(default=None, description="E.164 format.")
    accepts_marketing: bool = Field(default=False, description="Marketing consent.")
    default_address_id: Optional[str] = Field(default=None, description="FK to Address.")
    note: str = Field(default="", max_length=5000, description="Staff note.")
    tax_exempt: bool = Field(default=False, description="Tax exemption.")
    state: str = Field(default="enabled", pattern=r"^(enabled|disabled|declined|invited)$", description="Account state.")
    total_spent: float = Field(default=0.0, ge=0, description="Lifetime spend.")
    orders_count: int = Field(default=0, ge=0, description="Number of orders.")
    verified_email: bool = Field(default=True, description="Email confirmed.")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp.")
    updated_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp.")


class Address(BaseModel):
    """A customer address."""
    address_id: str = Field(default="", description="Auto-prefixed unique address identifier.")
    customer_id: str = Field(default="", description="FK to Customer.")
    address1: str = Field(default="", max_length=255, description="Street address.")
    address2: Optional[str] = Field(default=None, description="Secondary address.")
    city: str = Field(default="", max_length=100, description="City.")
    province: Optional[str] = Field(default=None, description="State/province.")
    country_code: str = Field(default="", description="ISO 3166-1 alpha-2.")
    zip: str = Field(default="", max_length=20, description="Postal code.")
    phone: Optional[str] = Field(default=None, description="E.164 nullable.")
    first_name: Optional[str] = Field(default=None, description="Recipient first name.")
    last_name: Optional[str] = Field(default=None, description="Recipient last name.")
    is_default: bool = Field(default=False, description="Whether default address.")


class Order(BaseModel):
    """A customer order."""
    order_id: str = Field(default="", description="Auto-prefixed unique order identifier.")
    order_number: int = Field(default=0, ge=0, description="Auto-increment human-readable number.")
    customer_id: Optional[str] = Field(default=None, description="FK to Customer.")
    email: str = Field(default="", description="Customer email.")
    financial_status: str = Field(default="pending", description="Payment status.")
    fulfillment_status: str = Field(default="unfulfilled", description="Fulfillment status.")
    currency: str = Field(default="USD", description="ISO 4217.")
    subtotal_price: float = Field(default=0.0, ge=0, description="Computed subtotal.")
    total_shipping: float = Field(default=0.0, ge=0, description="Computed shipping.")
    total_tax: float = Field(default=0.0, ge=0, description="Computed tax.")
    total_discounts: float = Field(default=0.0, ge=0, description="Computed discounts.")
    total_price: float = Field(default=0.0, ge=0, description="Computed grand total.")
    shipping_address_id: Optional[str] = Field(default=None, description="FK to Address.")
    billing_address_id: Optional[str] = Field(default=None, description="FK to Address.")
    note: str = Field(default="", max_length=5000, description="Customer note.")
    cancel_reason: Optional[str] = Field(default=None, description="Reason if cancelled.")
    cancelled_at: Optional[str] = Field(default=None, description="ISO 8601 nullable.")
    closed_at: Optional[str] = Field(default=None, description="ISO 8601 nullable.")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp.")
    updated_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp.")
    applied_discount_code_ids: List[str] = Field(default=[], description="Discount code IDs applied to this order.")


class OrderLineItem(BaseModel):
    """A single line item on an order."""
    line_item_id: str = Field(default="", description="Auto-prefixed unique identifier.")
    order_id: str = Field(default="", description="FK to Order.")
    variant_id: Optional[str] = Field(default=None, description="FK to ProductVariant.")
    product_id: Optional[str] = Field(default=None, description="FK to Product.")
    title: str = Field(default="", description="Product title at time of order.")
    quantity: int = Field(default=1, ge=1, le=9999, description="Quantity ordered.")
    price: float = Field(default=0.0, ge=0, description="Unit price.")
    total_discount: float = Field(default=0.0, ge=0, description="Discount allocated.")
    requires_shipping: bool = Field(default=True, description="Default true.")
    taxable: bool = Field(default=True, description="Default true.")
    sku: Optional[str] = Field(default=None, description="SKU at time of order.")
    fulfilled_quantity: int = Field(default=0, ge=0, description="Quantity already fulfilled.")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp.")


class FulfillmentOrder(BaseModel):
    """A fulfillment grouping for an order."""
    fulfillment_order_id: str = Field(default="", description="Auto-prefixed unique identifier.")
    order_id: str = Field(default="", description="FK to Order.")
    location_id: str = Field(default="", description="FK to Location.")
    status: str = Field(default="open", description="State: open/in_progress/closed/cancelled/incomplete.")
    request_status: str = Field(default="unsubmitted", description="Submission state.")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp.")
    updated_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp.")


class Fulfillment(BaseModel):
    """A fulfillment record."""
    fulfillment_id: str = Field(default="", description="Auto-prefixed unique identifier.")
    fulfillment_order_id: Optional[str] = Field(default=None, description="FK to FulfillmentOrder.")
    order_id: str = Field(default="", description="FK to Order.")
    location_id: str = Field(default="", description="FK to Location.")
    status: str = Field(default="pending", description="State: pending/open/success/cancelled/error/failure.")
    tracking_number: Optional[str] = Field(default=None, description="Carrier tracking number.")
    tracking_url: Optional[str] = Field(default=None, description="Tracking URL.")
    tracking_company: Optional[str] = Field(default=None, description="Carrier name.")
    line_items: List[dict] = Field(default=[], description="Items fulfilled: [{line_item_id, quantity}].")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp.")
    updated_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp.")


class PriceRule(BaseModel):
    """A discount pricing rule."""
    price_rule_id: str = Field(default="", description="Auto-prefixed unique identifier.")
    title: str = Field(default="", max_length=255, description="Internal name.")
    target_type: str = Field(default="line_item", pattern=r"^(line_item|shipping_line)$", description="Target type.")
    target_selection: str = Field(default="all", pattern=r"^(all|entitled)$", description="Target selection.")
    allocation_method: str = Field(default="each", pattern=r"^(each|across)$", description="Allocation method.")
    value_type: str = Field(default="", pattern=r"^(fixed_amount|percentage)$", description="Value type.")
    value: float = Field(default=0.0, ge=0, description="Discount amount or percentage.")
    customer_selection: str = Field(default="all", pattern=r"^(all|prerequisite)$", description="Customer selection.")
    prerequisite_subtotal_min: Optional[float] = Field(default=None, ge=0, description="Minimum subtotal required.")
    prerequisite_quantity_min: Optional[int] = Field(default=None, ge=1, description="Minimum item quantity.")
    prerequisite_shipping_price_min: Optional[float] = Field(default=None, ge=0, description="Minimum shipping price.")
    entitled_product_ids: List[str] = Field(default=[], description="Products discount applies to.")
    entitled_collection_ids: List[str] = Field(default=[], description="Collections discount applies to.")
    usage_limit: Optional[int] = Field(default=None, ge=1, le=999999, description="Max total uses.")
    once_per_customer: bool = Field(default=False, description="Limit to once per customer.")
    starts_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 start.")
    ends_at: Optional[str] = Field(default=None, description="ISO 8601 nullable end.")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp.")
    updated_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp.")


class DiscountCode(BaseModel):
    """A redeemable discount code."""
    discount_code_id: str = Field(default="", description="Auto-prefixed unique identifier.")
    price_rule_id: str = Field(default="", description="FK to PriceRule.")
    code: str = Field(default="", max_length=255, description="Case-insensitive unique code.")
    usage_count: int = Field(default=0, ge=0, description="Times redeemed.")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp.")
    updated_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp.")


class Refund(BaseModel):
    """A refund transaction."""
    refund_id: str = Field(default="", description="Auto-prefixed unique identifier.")
    order_id: str = Field(default="", description="FK to Order.")
    total_refunded: float = Field(default=0.0, ge=0, description="Total amount refunded.")
    restock: bool = Field(default=True, description="Whether to restock returned items.")
    note: str = Field(default="", max_length=5000, description="Reason.")
    transactions: List[dict] = Field(default=[], description="Payment transactions.")
    refund_line_items: List[dict] = Field(default=[], description="Line items refunded.")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp.")


class ReturnRequest(BaseModel):
    """A request to return items."""
    return_request_id: str = Field(default="", description="Auto-prefixed unique identifier.")
    order_id: str = Field(default="", description="FK to Order.")
    status: str = Field(default="requested", pattern=r"^(requested|declined|open|closed|cancelled)$", description="Status.")
    line_items: List[dict] = Field(default=[], description="Items to return.")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp.")
    updated_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp.")


class ShippingRate(BaseModel):
    """A shipping rate definition."""
    shipping_rate_id: str = Field(default="", description="Auto-prefixed unique identifier.")
    name: str = Field(default="", max_length=255, description="Rate name.")
    price: float = Field(default=0.0, ge=0, description="Flat rate cost.")
    min_weight: Optional[float] = Field(default=None, ge=0, description="Weight range minimum.")
    max_weight: Optional[float] = Field(default=None, ge=0, description="Weight range maximum.")
    min_price: Optional[float] = Field(default=None, ge=0, description="Subtotal range minimum.")
    max_price: Optional[float] = Field(default=None, ge=0, description="Subtotal range maximum.")
    country_codes: Optional[List[str]] = Field(default=None, description="Applicable countries.")
    is_free_shipping: bool = Field(default=False, description="Whether free shipping.")


# ============================================================
# Main Scenario Model
# ============================================================

class StoreFlowScenario(BaseModel):
    """Top-level scenario model holding the full StoreFlow state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current time as ISO-8601 string.")

    # ID counters
    counters: Dict[str, int] = Field(default={
        "store": 1, "product": 0, "variant": 0, "inventory_item": 0,
        "location": 0, "collection": 0, "customer": 0, "address": 0,
        "order": 0, "line_item": 0, "fulfillment_order": 0, "fulfillment": 0,
        "price_rule": 0, "discount_code": 0, "refund": 0, "return_request": 0,
        "shipping_rate": 0
    })

    # Store (single)
    store: Store = Field(default_factory=Store, description="Store configuration.")

    # Data stores
    products: Dict[str, Product] = Field(default={}, description="Products keyed by product_id.")
    variants: Dict[str, ProductVariant] = Field(default={}, description="Variants keyed by variant_id.")
    inventory_items: Dict[str, InventoryItem] = Field(default={}, description="Inventory items keyed by inventory_item_id.")
    locations: Dict[str, Location] = Field(default={}, description="Locations keyed by location_id.")
    inventory_levels: Dict[str, InventoryLevel] = Field(default={}, description="Inventory levels keyed by '{inv_item_id}|{loc_id}'.")
    collections: Dict[str, Collection] = Field(default={}, description="Collections keyed by collection_id.")
    collection_memberships: Dict[str, List[str]] = Field(default={}, description="collection_id -> [product_id, ...]")
    customers: Dict[str, Customer] = Field(default={}, description="Customers keyed by customer_id.")
    addresses: Dict[str, Address] = Field(default={}, description="Addresses keyed by address_id.")
    orders: Dict[str, Order] = Field(default={}, description="Orders keyed by order_id.")
    order_line_items: Dict[str, OrderLineItem] = Field(default={}, description="Line items keyed by line_item_id.")
    fulfillment_orders: Dict[str, FulfillmentOrder] = Field(default={}, description="Fulfillment orders keyed by fulfillment_order_id.")
    fulfillments: Dict[str, Fulfillment] = Field(default={}, description="Fulfillments keyed by fulfillment_id.")
    price_rules: Dict[str, PriceRule] = Field(default={}, description="Price rules keyed by price_rule_id.")
    discount_codes: Dict[str, DiscountCode] = Field(default={}, description="Discount codes keyed by discount_code_id.")
    refunds: Dict[str, Refund] = Field(default={}, description="Refunds keyed by refund_id.")
    return_requests: Dict[str, ReturnRequest] = Field(default={}, description="Return requests keyed by return_request_id.")
    shipping_rates: Dict[str, ShippingRate] = Field(default={
        "shr_1": ShippingRate(shipping_rate_id="shr_1", name="Standard", price=5.00, min_weight=0.0, max_weight=10.0, min_price=0.0, max_price=None, country_codes=None),
        "shr_2": ShippingRate(shipping_rate_id="shr_2", name="Expedited", price=12.00, min_weight=0.0, max_weight=10.0, min_price=0.0, max_price=None, country_codes=None),
        "shr_3": ShippingRate(shipping_rate_id="shr_3", name="Overnight", price=25.00, min_weight=0.0, max_weight=5.0, min_price=0.0, max_price=None, country_codes=None),
        "shr_4": ShippingRate(shipping_rate_id="shr_4", name="Free Shipping", price=0.00, min_weight=0.0, max_weight=1.0, min_price=50.0, max_price=None, country_codes=None, is_free_shipping=True),
        "shr_5": ShippingRate(shipping_rate_id="shr_5", name="Heavy Item", price=15.00, min_weight=10.0, max_weight=50.0, min_price=0.0, max_price=None, country_codes=None),
        "shr_6": ShippingRate(shipping_rate_id="shr_6", name="International Standard", price=20.00, min_weight=0.0, max_weight=10.0, min_price=0.0, max_price=None, country_codes=["US"]),
        "shr_7": ShippingRate(shipping_rate_id="shr_7", name="International Express", price=35.00, min_weight=0.0, max_weight=10.0, min_price=0.0, max_price=None, country_codes=["US"]),
    }, description="Shipping rates reference table.")

    # Order number counter
    order_number_counter: int = Field(default=0, description="Auto-increment order number counter.")

    # Collection of fulfilled return line item tracking for return eligibility
    # order_id -> {line_item_id: total_returned_qty}
    returned_quantities: Dict[str, Dict[str, int]] = Field(default={}, description="Track returned quantities per order line item.")


DATABASE_SCHEMA = [
    Store, Product, ProductVariant, InventoryItem, Location, InventoryLevel,
    Collection, Customer, Address, Order, OrderLineItem, FulfillmentOrder,
    Fulfillment, PriceRule, DiscountCode, Refund, ReturnRequest, ShippingRate,
    StoreFlowScenario
]


# ============================================================
# Environment Class
# ============================================================

class StoreFlow:
    """Shopify-inspired e-commerce platform managing products, variants,
    multi-location inventory, collections, customers, orders, fulfillments,
    discounts, returns/refunds, and shipping rates."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = StoreFlowScenario(**config)

    # ---------- Internal Helpers ----------

    def _next_id(self, prefix: str) -> str:
        """Generate a new auto-incremented ID with the given prefix."""
        mapping = {
            "str": "store", "prd": "product", "var": "variant",
            "inv": "inventory_item", "loc": "location", "col": "collection",
            "cst": "customer", "adr": "address", "ord": "order",
            "li": "line_item", "flo": "fulfillment_order", "ful": "fulfillment",
            "prr": "price_rule", "dsc": "discount_code", "ref": "refund",
            "rtr": "return_request", "shr": "shipping_rate",
        }
        key = mapping.get(prefix, prefix)
        self.config.counters[key] += 1
        return f"{prefix}_{self.config.counters[key]}"

    def _now(self) -> str:
        """Return the current time string from config."""
        return self.config.current_time

    def _generate_handle(self, title: str) -> str:
        """Generate a URL-safe handle from a title."""
        import re
        handle = title.lower().strip()
        handle = re.sub(r'[^a-z0-9\s-]', '', handle)
        handle = re.sub(r'[\s-]+', '-', handle)
        return handle[:255]

    def _get_product_total_refunded(self, order_id: str) -> float:
        """Sum refund amounts for an order."""
        total = 0.0
        for r in self.config.refunds.values():
            if r.order_id == order_id:
                total += r.total_refunded
        return total

    def _get_order_refunded_line_qty(self, order_id: str, line_item_id: str) -> int:
        """Get total quantity refunded for a specific line item.
        Only counts approved/closed return requests, not pending ones."""
        total = 0
        for r in self.config.refunds.values():
            if r.order_id == order_id:
                for rli in r.refund_line_items:
                    if rli.get("line_item_id") == line_item_id:
                        total += rli.get("quantity", 0)
        # Only count return requests that have been approved (open or closed)
        for rr in self.config.return_requests.values():
            if rr.order_id == order_id and rr.status in ("open", "closed"):
                for li in rr.line_items:
                    if li.get("line_item_id") == line_item_id:
                        total += li.get("quantity", 0)
        return total

    def _find_best_location(self, variant_id: str, needed_qty: int) -> Optional[str]:
        """Find the location with lowest ID that has sufficient inventory for a variant."""
        variant = self.config.variants.get(variant_id)
        if not variant:
            return None
        inv_item_id = variant.inventory_item_id
        for loc_id in sorted(self.config.locations.keys()):
            loc = self.config.locations[loc_id]
            if not loc.is_active:
                continue
            key = f"{inv_item_id}|{loc_id}"
            level = self.config.inventory_levels.get(key)
            if level and level.available >= needed_qty:
                return loc_id
        return None

    def _smart_collection_matches(self, product: Product, rules: List[dict]) -> bool:
        """Check if a product matches all rules of a smart collection."""
        if not rules:
            return True
        for rule in rules:
            col = rule.get("column", "")
            rel = rule.get("relation", "")
            cond = rule.get("condition", "")
            val = self._get_product_field(product, col)
            if not self._evaluate_rule(val, rel, cond):
                return False
        return True

    def _get_product_field(self, product: Product, column: str) -> Any:
        """Extract a product field value for smart collection rule evaluation."""
        col_map = {
            "title": product.title,
            "type": product.product_type,
            "vendor": product.vendor,
            "tag": product.tags,
        }
        if column in col_map:
            return col_map[column]
        if column in ("price", "variant_price"):
            prices = []
            for v in self.config.variants.values():
                if v.product_id == product.product_id:
                    prices.append(v.price)
            return min(prices) if prices else 0
        if column == "weight":
            weights = []
            for v in self.config.variants.values():
                if v.product_id == product.product_id:
                    weights.append(v.weight)
            return min(weights) if weights else 0
        return None

    def _evaluate_rule(self, value: Any, relation: str, condition: str) -> bool:
        """Evaluate a single smart collection rule condition."""
        try:
            if relation == "equals":
                if isinstance(value, list):
                    return condition in value
                return str(value).lower() == condition.lower()
            elif relation == "not_equals":
                if isinstance(value, list):
                    return condition not in value
                return str(value).lower() != condition.lower()
            elif relation == "contains":
                if isinstance(value, list):
                    return any(condition.lower() in str(v).lower() for v in value)
                return condition.lower() in str(value).lower()
            elif relation == "not_contains":
                if isinstance(value, list):
                    return all(condition.lower() not in str(v).lower() for v in value)
                return condition.lower() not in str(value).lower()
            elif relation == "greater_than":
                return float(value) > float(condition)
            elif relation == "less_than":
                return float(value) < float(condition)
            elif relation == "starts_with":
                return str(value).lower().startswith(condition.lower())
            elif relation == "ends_with":
                return str(value).lower().endswith(condition.lower())
        except (ValueError, TypeError):
            return False
        return False

    def _get_collection_product_ids(self, collection: Collection) -> List[str]:
        """Get all product IDs belonging to a collection."""
        if collection.collection_type == "manual":
            return self.config.collection_memberships.get(collection.collection_id, [])
        else:
            result = []
            for prod in self.config.products.values():
                if prod.status == "active" and self._smart_collection_matches(prod, collection.rules):
                    result.append(prod.product_id)
            return result

    def _customer_has_used_price_rule(self, customer_id: str, price_rule_id: str) -> bool:
        """Check if a customer has ever used a discount code linked to the given price rule."""
        for o in self.config.orders.values():
            if o.customer_id == customer_id and o.applied_discount_code_ids:
                for dc_id in o.applied_discount_code_ids:
                    dc = self.config.discount_codes.get(dc_id)
                    if dc and dc.price_rule_id == price_rule_id:
                        return True
        return False

    def _apply_discounts(self, order: Order, line_items: List[OrderLineItem],
                         discount_codes: List[str], customer_id: Optional[str]) -> float:
        """Apply discount codes to an order. Returns total discount amount."""
        total_discount = 0.0
        subtotal = sum(li.price * li.quantity for li in line_items)

        for code_str in discount_codes:
            # Find discount code (case-insensitive)
            dc = None
            for d in self.config.discount_codes.values():
                if d.code.lower() == code_str.lower():
                    dc = d
                    break
            if not dc:
                continue  # silently skip invalid codes per spec

            pr = self.config.price_rules.get(dc.price_rule_id)
            if not pr:
                continue

            # Validate temporal window
            if self.config.current_time < pr.starts_at:
                continue
            if pr.ends_at and self.config.current_time > pr.ends_at:
                continue

            # Validate usage limit
            if pr.usage_limit is not None and dc.usage_count >= pr.usage_limit:
                continue

            # Validate once_per_customer
            if pr.once_per_customer and customer_id:
                if self._customer_has_used_price_rule(customer_id, pr.price_rule_id):
                    continue

            # Validate customer_selection
            if pr.customer_selection == "prerequisite":
                if not customer_id:
                    continue  # no customer, can't meet prerequisite
                # Require at least 1 previous order for this customer
                customer = self.config.customers.get(customer_id)
                if not customer or customer.orders_count < 1:
                    continue

            # Validate prerequisite conditions
            if pr.prerequisite_subtotal_min is not None and subtotal < pr.prerequisite_subtotal_min:
                continue
            if pr.prerequisite_quantity_min is not None:
                total_qty = sum(li.quantity for li in line_items)
                if total_qty < pr.prerequisite_quantity_min:
                    continue

            # Validate entitled products/collections
            if pr.target_selection == "entitled":
                entitled_product_ids = set(pr.entitled_product_ids)
                entitled_collection_ids = set(pr.entitled_collection_ids)
                has_entitled = False
                for li in line_items:
                    if li.product_id in entitled_product_ids:
                        has_entitled = True
                        break
                    for col_id, col in self.config.collections.items():
                        if col_id in entitled_collection_ids:
                            col_prods = self._get_collection_product_ids(col)
                            if li.product_id in col_prods:
                                has_entitled = True
                                break
                    if has_entitled:
                        break
                if not has_entitled:
                    continue

            # Calculate discount
            if pr.value_type == "fixed_amount":
                discount = min(pr.value, subtotal - total_discount)
            else:
                discount = (pr.value / 100.0) * (subtotal - total_discount)
                discount = min(discount, subtotal - total_discount)

            total_discount += discount

            # Increment usage count
            dc.usage_count += 1
            dc.updated_at = self._now()

            # Track this discount code as applied to the order
            if dc.discount_code_id not in order.applied_discount_code_ids:
                order.applied_discount_code_ids.append(dc.discount_code_id)

        return round(total_discount, 2)

    def _create_inventory_item_for_variant(self, variant: ProductVariant) -> str:
        """Create an InventoryItem for a variant and return its ID."""
        inv_id = self._next_id("inv")
        inv_item = InventoryItem(
            inventory_item_id=inv_id,
            sku=variant.sku,
            tracked=True,
            requires_shipping=variant.requires_shipping,
            cost=None,
            country_code_of_origin=None,
            created_at=self._now(),
            updated_at=self._now(),
        )
        self.config.inventory_items[inv_id] = inv_item

        for loc_id, loc in self.config.locations.items():
            if loc.is_active:
                key = f"{inv_id}|{loc_id}"
                if key not in self.config.inventory_levels:
                    self.config.inventory_levels[key] = InventoryLevel(
                        inventory_item_id=inv_id,
                        location_id=loc_id,
                        available=0,
                        reserved=0,
                        incoming=0,
                        created_at=self._now(),
                        updated_at=self._now(),
                    )

        return inv_id

    def _update_fulfillment_status(self, order: Order):
        """Recalculate and set fulfillment_status on an order."""
        line_items = [li for li in self.config.order_line_items.values() if li.order_id == order.order_id]
        if not line_items:
            order.fulfillment_status = "unfulfilled"
            return
        total_qty = sum(li.quantity for li in line_items)
        fulfilled_qty = sum(li.fulfilled_quantity for li in line_items)
        if fulfilled_qty == 0:
            order.fulfillment_status = "unfulfilled"
        elif fulfilled_qty < total_qty:
            order.fulfillment_status = "partial"
        else:
            order.fulfillment_status = "fulfilled"

    def _days_between(self, date1: str, date2: str) -> float:
        """Compute approximate days between two ISO-8601 date strings."""
        try:
            d1_str = date1[:10] if 'T' in date1 else date1
            d2_str = date2[:10] if 'T' in date2 else date2
            from datetime import datetime
            d1 = datetime.strptime(d1_str, "%Y-%m-%d")
            d2 = datetime.strptime(d2_str, "%Y-%m-%d")
            return (d2 - d1).days
        except Exception:
            return 0

    # ================================================================
    # TOOLS: Products
    # ================================================================

    @tool
    def create_product(self, title: str, body_html: str = "", vendor: str = "",
                       product_type: str = "", status: str = "draft", tags: Optional[List[str]] = None,
                       options: Optional[List[dict]] = None, variants: Optional[List[dict]] = None,
                       published: bool = False) -> dict:
        """Creates a new product with variants.

        Args:
            title: Product name (1-255 chars).
            body_html: HTML description.
            vendor: Manufacturer/supplier.
            product_type: Categorization.
            status: active/draft/archived.
            tags: Max 250 tags, each max 255 chars.
            options: Up to 3 option definitions [{name, values}].
            variants: Explicit variant list [{price, sku, option1, ...}].
            published: Publish immediately.

        Returns:
            Dictionary with created product and its variants.
        """
        if tags is None:
            tags = []
        if options is None:
            options = []
        if variants is None:
            variants = []

        if len(tags) > 250:
            raise ValueError("Too many tags; max 250.")
        for t in tags:
            if len(t) > 255:
                raise ValueError(f"Tag too long: '{t}'")
        if len(options) > 3:
            raise ValueError("Max 3 options allowed.")
        for opt in options:
            if not opt.get("values"):
                raise ValueError(f"Option '{opt.get('name', '')}' must have non-empty values.")

        effective_status = status
        if published:
            effective_status = "active"

        prod_id = self._next_id("prd")
        handle = self._generate_handle(title)

        created_variants = []

        if options and options[0].get("values"):
            from itertools import product as iter_product
            opt_names = [o["name"] for o in options]
            opt_values_list = [o["values"] for o in options]
            combinations = list(iter_product(*opt_values_list))

            if len(combinations) > 100:
                raise ValueError("Variant matrix would exceed 100 variants.")

            if variants:
                for i, combo in enumerate(combinations):
                    v_data = variants[i] if i < len(variants) else {}
                    var_title = " / ".join(combo)
                    v = ProductVariant(
                        variant_id=self._next_id("var"),
                        product_id=prod_id,
                        title=var_title,
                        price=float(v_data.get("price", 0.0)),
                        sku=v_data.get("sku"),
                        barcode=v_data.get("barcode"),
                        weight=float(v_data.get("weight", 0.0)),
                        weight_unit=v_data.get("weight_unit", "kg"),
                        requires_shipping=v_data.get("requires_shipping", True),
                        taxable=v_data.get("taxable", True),
                        inventory_policy=v_data.get("inventory_policy", "deny"),
                        option1=combo[0] if len(combo) > 0 else "",
                        option2=combo[1] if len(combo) > 1 else None,
                        option3=combo[2] if len(combo) > 2 else None,
                        inventory_item_id="",
                        position=i + 1,
                        created_at=self._now(),
                        updated_at=self._now(),
                    )
                    v.inventory_item_id = self._create_inventory_item_for_variant(v)
                    created_variants.append(v)
            else:
                for i, combo in enumerate(combinations):
                    var_title = " / ".join(combo)
                    v = ProductVariant(
                        variant_id=self._next_id("var"),
                        product_id=prod_id,
                        title=var_title,
                        price=0.0,
                        option1=combo[0] if len(combo) > 0 else "",
                        option2=combo[1] if len(combo) > 1 else None,
                        option3=combo[2] if len(combo) > 2 else None,
                        inventory_item_id="",
                        position=i + 1,
                        created_at=self._now(),
                        updated_at=self._now(),
                    )
                    v.inventory_item_id = self._create_inventory_item_for_variant(v)
                    created_variants.append(v)
        else:
            v_data = variants[0] if variants else {}
            v = ProductVariant(
                variant_id=self._next_id("var"),
                product_id=prod_id,
                title="Default Title",
                price=float(v_data.get("price", 0.0)),
                sku=v_data.get("sku"),
                barcode=v_data.get("barcode"),
                weight=float(v_data.get("weight", 0.0)),
                weight_unit=v_data.get("weight_unit", "kg"),
                requires_shipping=v_data.get("requires_shipping", True),
                taxable=v_data.get("taxable", True),
                inventory_policy=v_data.get("inventory_policy", "deny"),
                option1="Default",
                option2=None,
                option3=None,
                inventory_item_id="",
                position=1,
                created_at=self._now(),
                updated_at=self._now(),
            )
            v.inventory_item_id = self._create_inventory_item_for_variant(v)
            created_variants.append(v)

        if effective_status == "active":
            if not any(v.price > 0 for v in created_variants):
                for v in created_variants:
                    self.config.variants.pop(v.variant_id, None)
                    inv_id = v.inventory_item_id
                    if inv_id:
                        self.config.inventory_items.pop(inv_id, None)
                        keys_to_remove = [k for k in self.config.inventory_levels if k.startswith(f"{inv_id}|")]
                        for k in keys_to_remove:
                            self.config.inventory_levels.pop(k, None)
                raise ValueError("Cannot create product as active: at least one variant must have a price > 0.")

        product = Product(
            product_id=prod_id,
            title=title,
            body_html=body_html,
            vendor=vendor,
            product_type=product_type,
            status=effective_status,
            tags=tags,
            handle=handle,
            published_at=self._now() if published or effective_status == "active" else None,
            options=options,
            created_at=self._now(),
            updated_at=self._now(),
        )
        self.config.products[prod_id] = product

        for v in created_variants:
            self.config.variants[v.variant_id] = v

        return {
            "product": product.model_dump(),
            "variants": [v.model_dump() for v in created_variants],
        }

    @tool
    def get_product(self, product_id: str) -> dict:
        """Returns full product details including variants and options.

        Args:
            product_id: Product identifier.

        Returns:
            Dictionary with product and its variants.
        """
        product = self.config.products.get(product_id)
        if not product:
            raise ValueError(f"Product '{product_id}' not found.")
        variants = [v.model_dump() for v in self.config.variants.values()
                    if v.product_id == product_id]
        return {"product": product.model_dump(), "variants": variants}

    @tool
    def update_product(self, product_id: str, title: Optional[str] = None,
                       body_html: Optional[str] = None, vendor: Optional[str] = None,
                       product_type: Optional[str] = None, tags: Optional[List[str]] = None,
                       status: Optional[str] = None) -> dict:
        """Updates mutable product fields with status transition validation.

        Args:
            product_id: Product identifier.
            title: New title.
            body_html: New description.
            vendor: New vendor.
            product_type: New product type.
            tags: New tags.
            status: New status (active/draft/archived).

        Returns:
            Updated product dictionary.
        """
        product = self.config.products.get(product_id)
        if not product:
            raise ValueError(f"Product '{product_id}' not found.")

        if title is not None:
            product.title = title
            product.handle = self._generate_handle(title)
        if body_html is not None:
            product.body_html = body_html
        if vendor is not None:
            product.vendor = vendor
        if product_type is not None:
            product.product_type = product_type
        if tags is not None:
            if len(tags) > 250:
                raise ValueError("Too many tags; max 250.")
            product.tags = tags

        if status is not None:
            old_status = product.status
            new_status = status

            if old_status == "draft" and new_status == "active":
                product_variants = [v for v in self.config.variants.values()
                                    if v.product_id == product_id]
                if not product_variants:
                    raise ValueError("Cannot publish: product has no variants.")
                if all(v.price <= 0 for v in product_variants):
                    raise ValueError("Cannot publish: at least one variant must have a price > 0.")
                product.published_at = self._now()

            elif old_status == "active" and new_status == "archived":
                for o in self.config.orders.values():
                    if o.cancelled_at:
                        continue
                    if o.fulfillment_status in ("unfulfilled", "partial"):
                        for li in self.config.order_line_items.values():
                            if li.order_id == o.order_id:
                                v = self.config.variants.get(li.variant_id or "")
                                if v and v.product_id == product_id:
                                    raise ValueError(
                                        f"Cannot archive: product has open unfulfilled order '{o.order_id}'.")

            elif old_status == "active" and new_status == "draft":
                # Fail if product has any completed orders (excluding cancelled)
                for o in self.config.orders.values():
                    if o.cancelled_at:
                        continue
                    if o.fulfillment_status in ("fulfilled", "restocked") or o.closed_at:
                        for li in self.config.order_line_items.values():
                            if li.order_id == o.order_id:
                                v = self.config.variants.get(li.variant_id or "")
                                if v and v.product_id == product_id:
                                    raise ValueError(
                                        f"Cannot set to draft: product has completed order '{o.order_id}'.")

            product.status = new_status

        product.updated_at = self._now()
        return product.model_dump()

    @tool
    def delete_product(self, product_id: str) -> dict:
        """Soft-deletes product by setting status=archived. Fails if product
        has active (non-cancelled) orders referencing any of its variants.

        Args:
            product_id: Product identifier.

        Returns:
            Dictionary confirming deletion.
        """
        product = self.config.products.get(product_id)
        if not product:
            raise ValueError(f"Product '{product_id}' not found.")

        variant_ids = {v.variant_id for v in self.config.variants.values()
                       if v.product_id == product_id}
        for o in self.config.orders.values():
            if o.cancelled_at:
                continue
            for li in self.config.order_line_items.values():
                if li.order_id == o.order_id and li.variant_id in variant_ids:
                    raise ValueError(
                        f"Cannot delete product '{product_id}': active order '{o.order_id}' references it.")

        product.status = "archived"
        product.updated_at = self._now()
        return {"deleted": True, "product_id": product_id}

    @tool
    def list_products(self, status: Optional[str] = None, vendor: Optional[str] = None,
                      product_type: Optional[str] = None, collection_id: Optional[str] = None,
                      published_at_min: Optional[str] = None, published_at_max: Optional[str] = None,
                      created_at_min: Optional[str] = None, created_at_max: Optional[str] = None,
                      limit: int = 50, page: int = 1,
                      fields: Optional[List[str]] = None) -> dict:
        """Paginated product list with filters.

        Args:
            status: Filter by status.
            vendor: Filter by vendor.
            product_type: Filter by product type.
            collection_id: Filter by collection.
            published_at_min: ISO 8601 lower bound.
            published_at_max: ISO 8601 upper bound.
            created_at_min: ISO 8601 lower bound.
            created_at_max: ISO 8601 upper bound.
            limit: Page size (1-250).
            page: Page number.
            fields: Sparse field list.

        Returns:
            Dictionary with products list and pagination info.
        """
        products = list(self.config.products.values())

        if status:
            products = [p for p in products if p.status == status]
        if vendor:
            products = [p for p in products if p.vendor == vendor]
        if product_type:
            products = [p for p in products if p.product_type == product_type]
        if collection_id:
            col = self.config.collections.get(collection_id)
            if col:
                col_prod_ids = set(self._get_collection_product_ids(col))
                products = [p for p in products if p.product_id in col_prod_ids]
        if published_at_min:
            products = [p for p in products if p.published_at and p.published_at >= published_at_min]
        if published_at_max:
            products = [p for p in products if p.published_at and p.published_at <= published_at_max]
        if created_at_min:
            products = [p for p in products if p.created_at >= created_at_min]
        if created_at_max:
            products = [p for p in products if p.created_at <= created_at_max]

        total = len(products)
        start = (page - 1) * limit
        end = start + limit
        page_products = products[start:end]

        result = []
        for p in page_products:
            d = p.model_dump()
            if fields:
                d = {k: v for k, v in d.items() if k in fields}
            result.append(d)

        return {
            "products": result,
            "total": total,
            "page": page,
            "limit": limit,
        }

    # ================================================================
    # TOOLS: Variants
    # ================================================================

    @tool
    def create_variant(self, product_id: str, price: float = 0.0, sku: Optional[str] = None,
                       barcode: Optional[str] = None, weight: float = 0,
                       weight_unit: str = "kg", option1: Optional[str] = None,
                       option2: Optional[str] = None, option3: Optional[str] = None,
                       inventory_policy: str = "deny", requires_shipping: bool = True,
                       taxable: bool = True, inventory_management: Optional[str] = "shopify") -> dict:
        """Adds a variant to an existing product.

        Args:
            product_id: Parent product ID.
            price: Selling price (>=0).
            sku: Stock-keeping unit.
            barcode: UPC/EAN/ISBN.
            weight: Physical weight.
            weight_unit: lb/kg/oz/g.
            option1: First option value (required).
            option2: Second option value.
            option3: Third option value.
            inventory_policy: deny/continue.
            requires_shipping: Whether shipping needed.
            taxable: Whether taxable.
            inventory_management: shopify/null.

        Returns:
            Created variant dictionary.
        """
        product = self.config.products.get(product_id)
        if not product:
            raise ValueError(f"Product '{product_id}' not found.")
        if product.status == "archived":
            raise ValueError("Cannot add variant to archived product.")

        existing_variants = [v for v in self.config.variants.values() if v.product_id == product_id]
        if len(existing_variants) >= 100:
            raise ValueError("Max 100 variants per product.")

        if product.options:
            if option1 is None:
                raise ValueError("option1 is required when product has options.")

        var_id = self._next_id("var")
        pos = max((v.position for v in existing_variants), default=0) + 1

        parts = [option1 or ""]
        if option2:
            parts.append(option2)
        if option3:
            parts.append(option3)
        var_title = " / ".join(p for p in parts if p)

        v = ProductVariant(
            variant_id=var_id,
            product_id=product_id,
            title=var_title or "Default Title",
            price=price,
            sku=sku,
            barcode=barcode,
            weight=weight,
            weight_unit=weight_unit,
            requires_shipping=requires_shipping,
            taxable=taxable,
            inventory_policy=inventory_policy,
            inventory_management=inventory_management,
            option1=option1 or "",
            option2=option2,
            option3=option3,
            inventory_item_id="",
            position=pos,
            created_at=self._now(),
            updated_at=self._now(),
        )
        v.inventory_item_id = self._create_inventory_item_for_variant(v)
        self.config.variants[var_id] = v

        product.updated_at = self._now()
        return v.model_dump()

    @tool
    def get_variant(self, variant_id: str) -> dict:
        """Returns variant details.

        Args:
            variant_id: Variant identifier.

        Returns:
            Variant dictionary.
        """
        v = self.config.variants.get(variant_id)
        if not v:
            raise ValueError(f"Variant '{variant_id}' not found.")
        return v.model_dump()

    @tool
    def update_variant(self, variant_id: str, price: Optional[float] = None,
                       sku: Optional[str] = None, barcode: Optional[str] = None,
                       weight: Optional[float] = None, weight_unit: Optional[str] = None,
                       inventory_policy: Optional[str] = None,
                       requires_shipping: Optional[bool] = None,
                       taxable: Optional[bool] = None) -> dict:
        """Updates mutable variant fields.

        Args:
            variant_id: Variant identifier.
            price: New price.
            sku: New SKU.
            barcode: New barcode.
            weight: New weight.
            weight_unit: New weight unit.
            inventory_policy: New policy (deny/continue).
            requires_shipping: New shipping flag.
            taxable: New taxable flag.

        Returns:
            Updated variant dictionary.
        """
        v = self.config.variants.get(variant_id)
        if not v:
            raise ValueError(f"Variant '{variant_id}' not found.")

        product = self.config.products.get(v.product_id)
        if product and product.status == "archived":
            raise ValueError("Cannot update variant of archived product.")

        if price is not None:
            v.price = price
        if sku is not None:
            v.sku = sku
        if barcode is not None:
            v.barcode = barcode
        if weight is not None:
            v.weight = weight
        if weight_unit is not None:
            v.weight_unit = weight_unit
        if inventory_policy is not None:
            v.inventory_policy = inventory_policy
        if requires_shipping is not None:
            v.requires_shipping = requires_shipping
        if taxable is not None:
            v.taxable = taxable

        v.updated_at = self._now()
        if product:
            product.updated_at = self._now()
        return v.model_dump()

    @tool
    def delete_variant(self, variant_id: str) -> dict:
        """Deletes a variant. Fails if referenced by any order line items.

        Args:
            variant_id: Variant identifier.

        Returns:
            Dictionary confirming deletion.
        """
        v = self.config.variants.get(variant_id)
        if not v:
            raise ValueError(f"Variant '{variant_id}' not found.")

        for li in self.config.order_line_items.values():
            if li.variant_id == variant_id:
                raise ValueError(f"Cannot delete variant '{variant_id}': referenced by order line item '{li.line_item_id}'.")

        inv_id = v.inventory_item_id
        if inv_id:
            self.config.inventory_items.pop(inv_id, None)
            keys_to_remove = [k for k in self.config.inventory_levels if k.startswith(f"{inv_id}|")]
            for k in keys_to_remove:
                self.config.inventory_levels.pop(k, None)

        del self.config.variants[variant_id]

        product = self.config.products.get(v.product_id)
        if product:
            product.updated_at = self._now()

        return {"deleted": True, "variant_id": variant_id}

    @tool
    def list_variants(self, product_id: str) -> dict:
        """Lists all variants for a product.

        Args:
            product_id: Product identifier.

        Returns:
            Dictionary with variants list.
        """
        if product_id not in self.config.products:
            raise ValueError(f"Product '{product_id}' not found.")
        variants = [v.model_dump() for v in self.config.variants.values()
                    if v.product_id == product_id]
        return {"variants": variants}

    # ================================================================
    # TOOLS: Locations
    # ================================================================

    @tool
    def create_location(self, name: str, address1: str, address2: Optional[str] = None,
                        city: str = "", province: Optional[str] = None,
                        country_code: str = "", zip: str = "",
                        phone: Optional[str] = None) -> dict:
        """Creates a new location. Max 1000 locations per store.

        Args:
            name: Location name.
            address1: Street address.
            address2: Secondary address.
            city: City.
            province: State/province.
            country_code: ISO alpha-2.
            zip: Postal code.
            phone: Contact phone.

        Returns:
            Created location dictionary.
        """
        if len(self.config.locations) >= 1000:
            raise ValueError("Max 1000 locations per store.")

        loc_id = self._next_id("loc")
        loc = Location(
            location_id=loc_id,
            name=name,
            address1=address1,
            address2=address2,
            city=city,
            province=province,
            country_code=country_code,
            zip=zip,
            phone=phone,
            is_active=True,
            created_at=self._now(),
        )
        self.config.locations[loc_id] = loc

        for inv_id in self.config.inventory_items:
            key = f"{inv_id}|{loc_id}"
            if key not in self.config.inventory_levels:
                self.config.inventory_levels[key] = InventoryLevel(
                    inventory_item_id=inv_id,
                    location_id=loc_id,
                    available=0,
                    reserved=0,
                    incoming=0,
                    created_at=self._now(),
                    updated_at=self._now(),
                )

        return loc.model_dump()

    @tool
    def get_location(self, location_id: str) -> dict:
        """Returns location details and inventory count.

        Args:
            location_id: Location identifier.

        Returns:
            Location dictionary with inventory count.
        """
        loc = self.config.locations.get(location_id)
        if not loc:
            raise ValueError(f"Location '{location_id}' not found.")
        data = loc.model_dump()
        inv_count = sum(1 for k in self.config.inventory_levels if k.endswith(f"|{location_id}"))
        data["inventory_count"] = inv_count
        return data

    @tool
    def list_locations(self, limit: int = 50, page: int = 1) -> dict:
        """Lists all locations (paginated).

        Args:
            limit: Page size.
            page: Page number.

        Returns:
            Dictionary with locations list and pagination.
        """
        locs = sorted(self.config.locations.values(), key=lambda x: x.location_id)
        total = len(locs)
        start = (page - 1) * limit
        end = start + limit
        return {
            "locations": [l.model_dump() for l in locs[start:end]],
            "total": total,
            "page": page,
            "limit": limit,
        }

    # ================================================================
    # TOOLS: Inventory Levels
    # ================================================================

    @tool
    def get_inventory_level(self, inventory_item_id: str, location_id: str) -> dict:
        """Returns available, reserved, incoming quantities for an inventory item at a location.

        Args:
            inventory_item_id: FK to InventoryItem.
            location_id: FK to Location.

        Returns:
            Inventory level dictionary.
        """
        key = f"{inventory_item_id}|{location_id}"
        level = self.config.inventory_levels.get(key)
        if not level:
            return {
                "inventory_item_id": inventory_item_id,
                "location_id": location_id,
                "available": 0,
                "reserved": 0,
                "incoming": 0,
            }
        return level.model_dump()

    @tool
    def set_inventory_level(self, inventory_item_id: str, location_id: str,
                            available: int, disconnect_on_zero: bool = False) -> dict:
        """Sets the available quantity for an inventory item at a location.

        Args:
            inventory_item_id: FK to InventoryItem.
            location_id: FK to Location.
            available: Quantity to set, >= 0.
            disconnect_on_zero: Remove level if set to 0.

        Returns:
            Updated inventory level dictionary.
        """
        if inventory_item_id not in self.config.inventory_items:
            raise ValueError(f"InventoryItem '{inventory_item_id}' not found.")
        if location_id not in self.config.locations:
            raise ValueError(f"Location '{location_id}' not found.")
        if available < 0:
            raise ValueError("Available quantity cannot be negative.")

        key = f"{inventory_item_id}|{location_id}"

        if available == 0 and disconnect_on_zero:
            self.config.inventory_levels.pop(key, None)
            return {"disconnected": True, "inventory_item_id": inventory_item_id, "location_id": location_id}

        level = self.config.inventory_levels.get(key)
        if level:
            level.available = available
            level.updated_at = self._now()
        else:
            level = InventoryLevel(
                inventory_item_id=inventory_item_id,
                location_id=location_id,
                available=available,
                reserved=0,
                incoming=0,
                created_at=self._now(),
                updated_at=self._now(),
            )
            self.config.inventory_levels[key] = level

        return level.model_dump()

    @tool
    def adjust_inventory_level(self, inventory_item_id: str, location_id: str,
                               adjustment: int, reason: str = "") -> dict:
        """Increases or decreases available quantity.

        Args:
            inventory_item_id: FK to InventoryItem.
            location_id: FK to Location.
            adjustment: Can be negative (decrease).
            reason: Explanation for change.

        Returns:
            Updated inventory level dictionary.
        """
        key = f"{inventory_item_id}|{location_id}"
        level = self.config.inventory_levels.get(key)
        if not level:
            raise ValueError(f"No inventory level found for item '{inventory_item_id}' at location '{location_id}'.")

        new_available = level.available + adjustment
        if new_available < 0:
            variant = None
            for v in self.config.variants.values():
                if v.inventory_item_id == inventory_item_id:
                    variant = v
                    break
            if variant and variant.inventory_policy == "deny":
                raise ValueError(
                    f"Cannot adjust below 0: variant '{variant.variant_id}' has inventory_policy='deny'.")
            if not variant or variant.inventory_policy != "continue":
                raise ValueError("Resulting available would be negative.")

        level.available = new_available
        level.updated_at = self._now()
        return level.model_dump()

    @tool
    def transfer_inventory(self, inventory_item_id: str, from_location_id: str,
                           to_location_id: str, quantity: int) -> dict:
        """Moves inventory between locations.

        Args:
            inventory_item_id: Item to transfer.
            from_location_id: Source location.
            to_location_id: Destination location.
            quantity: Quantity to transfer.

        Returns:
            Dictionary with from/to levels.
        """
        src_key = f"{inventory_item_id}|{from_location_id}"
        dst_key = f"{inventory_item_id}|{to_location_id}"

        src_level = self.config.inventory_levels.get(src_key)
        if not src_level or src_level.available < quantity:
            raise ValueError(f"Insufficient available at source location.")

        dst_level = self.config.inventory_levels.get(dst_key)
        if not dst_level:
            dst_level = InventoryLevel(
                inventory_item_id=inventory_item_id,
                location_id=to_location_id,
                available=0,
                reserved=0,
                incoming=0,
                created_at=self._now(),
                updated_at=self._now(),
            )
            self.config.inventory_levels[dst_key] = dst_level

        src_level.available -= quantity
        src_level.updated_at = self._now()
        dst_level.available += quantity
        dst_level.updated_at = self._now()

        return {
            "from": src_level.model_dump(),
            "to": dst_level.model_dump(),
        }

    @tool
    def list_inventory_levels(self, inventory_item_id: str) -> dict:
        """Lists inventory levels for an inventory item across all locations.

        Args:
            inventory_item_id: FK to InventoryItem.

        Returns:
            Dictionary with inventory levels list.
        """
        levels = []
        for key, level in self.config.inventory_levels.items():
            if key.startswith(f"{inventory_item_id}|"):
                levels.append(level.model_dump())
        return {"inventory_levels": levels}

    # ================================================================
    # TOOLS: Collections
    # ================================================================

    @tool
    def create_collection(self, title: str, body_html: str = "",
                          collection_type: str = "manual", sort_order: str = "manual",
                          rules: Optional[List[dict]] = None,
                          published: bool = False) -> dict:
        """Creates a collection (manual or smart).

        Args:
            title: Collection name.
            body_html: Description.
            collection_type: manual/smart.
            sort_order: Sort key.
            rules: Smart collection rules [{column, relation, condition}].
            published: Whether to publish.

        Returns:
            Created collection dictionary.
        """
        if rules is None:
            rules = []
        col_id = self._next_id("col")
        col = Collection(
            collection_id=col_id,
            title=title,
            body_html=body_html,
            handle=self._generate_handle(title),
            collection_type=collection_type,
            published_at=self._now() if published else None,
            sort_order=sort_order,
            rules=rules if collection_type == "smart" else [],
            created_at=self._now(),
            updated_at=self._now(),
        )
        self.config.collections[col_id] = col
        if collection_type == "manual":
            self.config.collection_memberships[col_id] = []

        return col.model_dump()

    @tool
    def get_collection(self, collection_id: str) -> dict:
        """Returns collection with product count.

        Args:
            collection_id: Collection identifier.

        Returns:
            Collection dictionary with product count.
        """
        col = self.config.collections.get(collection_id)
        if not col:
            raise ValueError(f"Collection '{collection_id}' not found.")
        data = col.model_dump()
        data["product_count"] = len(self._get_collection_product_ids(col))
        return data

    @tool
    def update_collection(self, collection_id: str, title: Optional[str] = None,
                          body_html: Optional[str] = None, sort_order: Optional[str] = None,
                          rules: Optional[List[dict]] = None,
                          published: Optional[bool] = None) -> dict:
        """Updates collection fields.

        Args:
            collection_id: Collection identifier.
            title: New title.
            body_html: New description.
            sort_order: New sort order.
            rules: New rules (only if smart).
            published: Publish status.

        Returns:
            Updated collection dictionary.
        """
        col = self.config.collections.get(collection_id)
        if not col:
            raise ValueError(f"Collection '{collection_id}' not found.")

        if title is not None:
            col.title = title
            col.handle = self._generate_handle(title)
        if body_html is not None:
            col.body_html = body_html
        if sort_order is not None:
            col.sort_order = sort_order
        if rules is not None:
            if col.collection_type == "manual":
                col.collection_type = "smart"
                col.rules = rules
                self.config.collection_memberships.pop(collection_id, None)
            else:
                col.rules = rules
        if published is not None:
            if published:
                col.published_at = self._now()
            else:
                col.published_at = None

        col.updated_at = self._now()
        return col.model_dump()

    @tool
    def delete_collection(self, collection_id: str) -> dict:
        """Deletes collection. Does not delete products.

        Args:
            collection_id: Collection identifier.

        Returns:
            Dictionary confirming deletion.
        """
        if collection_id not in self.config.collections:
            raise ValueError(f"Collection '{collection_id}' not found.")
        del self.config.collections[collection_id]
        self.config.collection_memberships.pop(collection_id, None)
        return {"deleted": True, "collection_id": collection_id}

    @tool
    def add_product_to_collection(self, collection_id: str, product_id: str) -> dict:
        """Adds a product to a manual collection.

        Args:
            collection_id: Collection identifier.
            product_id: Product identifier.

        Returns:
            Updated collection product list.
        """
        col = self.config.collections.get(collection_id)
        if not col:
            raise ValueError(f"Collection '{collection_id}' not found.")
        if col.collection_type == "smart":
            raise ValueError("Cannot add product to smart collection.")

        if product_id not in self.config.products:
            raise ValueError(f"Product '{product_id}' not found.")

        members = self.config.collection_memberships.setdefault(collection_id, [])
        if product_id not in members:
            members.append(product_id)

        col.updated_at = self._now()
        return {"collection_id": collection_id, "product_ids": members}

    @tool
    def remove_product_from_collection(self, collection_id: str, product_id: str) -> dict:
        """Removes a product from a manual collection.

        Args:
            collection_id: Collection identifier.
            product_id: Product identifier.

        Returns:
            Updated collection product list.
        """
        col = self.config.collections.get(collection_id)
        if not col:
            raise ValueError(f"Collection '{collection_id}' not found.")
        if col.collection_type == "smart":
            raise ValueError("Cannot remove product from smart collection.")

        members = self.config.collection_memberships.get(collection_id, [])
        if product_id in members:
            members.remove(product_id)

        col.updated_at = self._now()
        return {"collection_id": collection_id, "product_ids": members}

    @tool
    def list_collections(self, collection_type: Optional[str] = None,
                         title: Optional[str] = None,
                         published_at_min: Optional[str] = None,
                         published_at_max: Optional[str] = None,
                         limit: int = 50, page: int = 1) -> dict:
        """Paginated list of collections.

        Args:
            collection_type: manual/smart.
            title: Partial title search.
            published_at_min: ISO 8601 lower bound.
            published_at_max: ISO 8601 upper bound.
            limit: Page size.
            page: Page number.

        Returns:
            Dictionary with collections list and pagination.
        """
        cols = list(self.config.collections.values())
        if collection_type:
            cols = [c for c in cols if c.collection_type == collection_type]
        if title:
            cols = [c for c in cols if title.lower() in c.title.lower()]
        if published_at_min:
            cols = [c for c in cols if c.published_at and c.published_at >= published_at_min]
        if published_at_max:
            cols = [c for c in cols if c.published_at and c.published_at <= published_at_max]

        total = len(cols)
        start = (page - 1) * limit
        end = start + limit
        return {
            "collections": [c.model_dump() for c in cols[start:end]],
            "total": total,
            "page": page,
            "limit": limit,
        }

    @tool
    def list_collection_products(self, collection_id: str, limit: int = 50, page: int = 1) -> dict:
        """Returns products in a collection (paginated).

        Args:
            collection_id: Collection identifier.
            limit: Page size.
            page: Page number.

        Returns:
            Dictionary with products list and pagination.
        """
        col = self.config.collections.get(collection_id)
        if not col:
            raise ValueError(f"Collection '{collection_id}' not found.")
        prod_ids = self._get_collection_product_ids(col)
        products = [self.config.products[pid].model_dump()
                    for pid in prod_ids if pid in self.config.products]
        total = len(products)
        start = (page - 1) * limit
        end = start + limit
        return {
            "products": products[start:end],
            "total": total,
            "page": page,
            "limit": limit,
        }

    # ================================================================
    # TOOLS: Customers
    # ================================================================

    @tool
    def create_customer(self, first_name: str, last_name: str, email: str,
                        phone: Optional[str] = None, accepts_marketing: bool = False,
                        verified_email: bool = True, note: str = "",
                        tax_exempt: bool = False) -> dict:
        """Creates a new customer account. Email must be unique.

        Args:
            first_name: Given name.
            last_name: Family name.
            email: Unique email.
            phone: E.164 format.
            accepts_marketing: Marketing consent.
            verified_email: Email verified.
            note: Staff note.
            tax_exempt: Tax exemption.

        Returns:
            Created customer dictionary.
        """
        for c in self.config.customers.values():
            if c.email.lower() == email.lower():
                raise ValueError(f"DuplicateEmailError: Email '{email}' already exists.")

        cst_id = self._next_id("cst")
        customer = Customer(
            customer_id=cst_id,
            first_name=first_name,
            last_name=last_name,
            email=email,
            phone=phone,
            accepts_marketing=accepts_marketing,
            verified_email=verified_email,
            note=note,
            tax_exempt=tax_exempt,
            state="enabled",
            total_spent=0.0,
            orders_count=0,
            created_at=self._now(),
            updated_at=self._now(),
        )
        self.config.customers[cst_id] = customer
        return customer.model_dump()

    @tool
    def get_customer(self, customer_id: str) -> dict:
        """Returns customer with order summary.

        Args:
            customer_id: Customer identifier.

        Returns:
            Customer dictionary.
        """
        c = self.config.customers.get(customer_id)
        if not c:
            raise ValueError(f"Customer '{customer_id}' not found.")
        data = c.model_dump()
        data["orders"] = [
            o.model_dump() for o in self.config.orders.values()
            if o.customer_id == customer_id
        ]
        return data

    @tool
    def update_customer(self, customer_id: str, first_name: Optional[str] = None,
                        last_name: Optional[str] = None, email: Optional[str] = None,
                        phone: Optional[str] = None, accepts_marketing: Optional[bool] = None,
                        note: Optional[str] = None, tax_exempt: Optional[bool] = None) -> dict:
        """Updates mutable customer fields.

        Args:
            customer_id: Customer identifier.
            first_name: New first name.
            last_name: New last name.
            email: New email.
            phone: New phone.
            accepts_marketing: Marketing consent.
            note: New note.
            tax_exempt: Tax exemption.

        Returns:
            Updated customer dictionary.
        """
        c = self.config.customers.get(customer_id)
        if not c:
            raise ValueError(f"Customer '{customer_id}' not found.")

        if email is not None and email.lower() != c.email.lower():
            for other in self.config.customers.values():
                if other.customer_id != customer_id and other.email.lower() == email.lower():
                    raise ValueError(f"Email '{email}' already in use.")
            c.email = email
        if first_name is not None:
            c.first_name = first_name
        if last_name is not None:
            c.last_name = last_name
        if phone is not None:
            c.phone = phone
        if accepts_marketing is not None:
            c.accepts_marketing = accepts_marketing
        if note is not None:
            c.note = note
        if tax_exempt is not None:
            c.tax_exempt = tax_exempt

        c.updated_at = self._now()
        return c.model_dump()

    @tool
    def list_customers(self, state: Optional[str] = None, email: Optional[str] = None,
                       phone: Optional[str] = None, orders_count_min: Optional[int] = None,
                       orders_count_max: Optional[int] = None,
                       total_spent_min: Optional[float] = None,
                       total_spent_max: Optional[float] = None,
                       limit: int = 50, page: int = 1) -> dict:
        """Paginated list of customers with filters.

        Args:
            state: Filter by state.
            email: Exact email.
            phone: Exact phone.
            orders_count_min: Minimum orders.
            orders_count_max: Maximum orders.
            total_spent_min: Minimum total spent.
            total_spent_max: Maximum total spent.
            limit: Page size.
            page: Page number.

        Returns:
            Dictionary with customers list and pagination.
        """
        customers = list(self.config.customers.values())
        if state:
            customers = [c for c in customers if c.state == state]
        if email:
            customers = [c for c in customers if c.email.lower() == email.lower()]
        if phone:
            customers = [c for c in customers if c.phone == phone]
        if orders_count_min is not None:
            customers = [c for c in customers if c.orders_count >= orders_count_min]
        if orders_count_max is not None:
            customers = [c for c in customers if c.orders_count <= orders_count_max]
        if total_spent_min is not None:
            customers = [c for c in customers if c.total_spent >= total_spent_min]
        if total_spent_max is not None:
            customers = [c for c in customers if c.total_spent <= total_spent_max]

        total = len(customers)
        start = (page - 1) * limit
        end = start + limit
        return {
            "customers": [c.model_dump() for c in customers[start:end]],
            "total": total,
            "page": page,
            "limit": limit,
        }

    @tool
    def search_customers(self, query: str, limit: int = 50, page: int = 1) -> dict:
        """Full-text search across name, email, phone.

        Args:
            query: Search query.
            limit: Page size.
            page: Page number.

        Returns:
            Dictionary with matching customers and pagination.
        """
        q = query.lower()
        results = []
        for c in self.config.customers.values():
            if (q in c.first_name.lower() or q in c.last_name.lower() or
                q in c.email.lower() or (c.phone and q in c.phone)):
                results.append(c)

        total = len(results)
        start = (page - 1) * limit
        end = start + limit
        return {
            "customers": [c.model_dump() for c in results[start:end]],
            "total": total,
            "page": page,
            "limit": limit,
        }

    # ================================================================
    # TOOLS: Customer Addresses
    # ================================================================

    @tool
    def create_customer_address(self, customer_id: str, address1: str,
                                address2: Optional[str] = None, city: str = "",
                                province: Optional[str] = None,
                                country_code: str = "", zip: str = "",
                                phone: Optional[str] = None,
                                first_name: Optional[str] = None,
                                last_name: Optional[str] = None,
                                is_default: bool = False) -> dict:
        """Adds an address to a customer.

        Args:
            customer_id: Owning customer.
            address1: Street address.
            address2: Secondary address.
            city: City.
            province: State/province.
            country_code: ISO alpha-2.
            zip: Postal code.
            phone: Phone at this address.
            first_name: Recipient first name.
            last_name: Recipient last name.
            is_default: Set as default.

        Returns:
            Created address dictionary.
        """
        if customer_id not in self.config.customers:
            raise ValueError(f"Customer '{customer_id}' not found.")

        adr_id = self._next_id("adr")

        if is_default:
            for a in self.config.addresses.values():
                if a.customer_id == customer_id:
                    a.is_default = False
                    if a.address_id == self.config.customers[customer_id].default_address_id:
                        self.config.customers[customer_id].default_address_id = None

        address = Address(
            address_id=adr_id,
            customer_id=customer_id,
            address1=address1,
            address2=address2,
            city=city,
            province=province,
            country_code=country_code,
            zip=zip,
            phone=phone,
            first_name=first_name,
            last_name=last_name,
            is_default=is_default,
        )
        self.config.addresses[adr_id] = address

        if is_default:
            self.config.customers[customer_id].default_address_id = adr_id

        self.config.customers[customer_id].updated_at = self._now()
        return address.model_dump()

    @tool
    def list_customer_addresses(self, customer_id: str) -> dict:
        """Returns all addresses for a customer.

        Args:
            customer_id: Customer identifier.

        Returns:
            Dictionary with addresses list.
        """
        if customer_id not in self.config.customers:
            raise ValueError(f"Customer '{customer_id}' not found.")
        addresses = [
            a.model_dump() for a in self.config.addresses.values()
            if a.customer_id == customer_id
        ]
        return {"addresses": addresses}

    @tool
    def set_default_address(self, customer_id: str, address_id: str) -> dict:
        """Sets one address as default for the customer.

        Args:
            customer_id: Customer identifier.
            address_id: Address to set as default.

        Returns:
            Updated customer dictionary.
        """
        if customer_id not in self.config.customers:
            raise ValueError(f"Customer '{customer_id}' not found.")
        addr = self.config.addresses.get(address_id)
        if not addr or addr.customer_id != customer_id:
            raise ValueError(f"Address '{address_id}' not found for this customer.")

        for a in self.config.addresses.values():
            if a.customer_id == customer_id:
                a.is_default = False

        addr.is_default = True
        self.config.customers[customer_id].default_address_id = address_id
        self.config.customers[customer_id].updated_at = self._now()
        return self.config.customers[customer_id].model_dump()

    # ================================================================
    # TOOLS: Orders
    # ================================================================

    @tool
    def create_order(self, line_items: List[dict], customer_id: Optional[str] = None,
                     email: Optional[str] = None,
                     shipping_address: Optional[dict] = None,
                     billing_address: Optional[dict] = None,
                     financial_status: str = "pending",
                     inventory_behaviour: str = "bypass",
                     send_receipt: bool = False, note: str = "",
                     discount_codes: Optional[List[str]] = None) -> dict:
        """Creates a new order with line items.

        Args:
            line_items: [{variant_id, quantity, price?}].
            customer_id: Existing customer.
            email: Customer email.
            shipping_address: Shipping address dict.
            billing_address: Billing address dict.
            financial_status: pending/authorized/paid.
            inventory_behaviour: bypass/decrement_ignoring_policy/decrement_obeying_policy.
            send_receipt: Send confirmation email.
            note: Customer note.
            discount_codes: Codes to apply.

        Returns:
            Created order dictionary with line items.
        """
        if discount_codes is None:
            discount_codes = []

        if customer_id:
            customer = self.config.customers.get(customer_id)
            if not customer:
                raise ValueError(f"Customer '{customer_id}' not found.")
            if customer.state == "disabled":
                raise ValueError(f"Customer '{customer_id}' is disabled; cannot create order.")
            if customer.state == "declined" and financial_status != "paid":
                raise ValueError(f"Customer '{customer_id}' is declined; order must be pre-paid (financial_status='paid').")
            if customer.state == "invited":
                raise ValueError(f"Customer '{customer_id}' is invited; cannot create order.")

        created_line_items = []
        order_subtotal = 0.0
        total_weight = 0.0

        for li_data in line_items:
            variant_id = li_data.get("variant_id")
            qty = li_data.get("quantity", 1)
            if not variant_id:
                raise ValueError("Each line item must have a variant_id.")

            variant = self.config.variants.get(variant_id)
            if not variant:
                raise ValueError(f"Variant '{variant_id}' not found.")

            product = self.config.products.get(variant.product_id)
            if not product or product.status != "active":
                raise ValueError(f"Product '{variant.product_id}' is not published.")

            unit_price = li_data.get("price", variant.price)
            if unit_price is None:
                unit_price = variant.price

            li_id = self._next_id("li")
            line_item = OrderLineItem(
                line_item_id=li_id,
                order_id="",
                variant_id=variant_id,
                product_id=variant.product_id,
                title=product.title,
                quantity=qty,
                price=float(unit_price),
                total_discount=0.0,
                requires_shipping=variant.requires_shipping,
                taxable=variant.taxable,
                sku=variant.sku,
                fulfilled_quantity=0,
                created_at=self._now(),
            )
            created_line_items.append(line_item)
            order_subtotal += float(unit_price) * qty
            total_weight += variant.weight * qty

        # Handle inventory
        if inventory_behaviour != "bypass":
            for li in created_line_items:
                variant = self.config.variants.get(li.variant_id or "")
                if not variant:
                    continue
                inv_item_id = variant.inventory_item_id
                needed = li.quantity

                if inventory_behaviour == "decrement_obeying_policy":
                    if variant.inventory_policy == "continue":
                        found_loc = False
                        for loc_id in sorted(self.config.locations.keys()):
                            loc = self.config.locations[loc_id]
                            if not loc.is_active:
                                continue
                            key = f"{inv_item_id}|{loc_id}"
                            level = self.config.inventory_levels.get(key)
                            if level is not None:
                                level.available -= needed
                                level.updated_at = self._now()
                                found_loc = True
                                break
                        if not found_loc:
                            for loc_id in sorted(self.config.locations.keys()):
                                loc = self.config.locations[loc_id]
                                if loc.is_active:
                                    key = f"{inv_item_id}|{loc_id}"
                                    level = InventoryLevel(
                                        inventory_item_id=inv_item_id,
                                        location_id=loc_id,
                                        available=-needed,
                                        reserved=0,
                                        incoming=0,
                                        created_at=self._now(),
                                        updated_at=self._now(),
                                    )
                                    self.config.inventory_levels[key] = level
                                    break
                    else:
                        # policy == "deny": only decrement available stock
                        # Try to accumulate needed quantity across all locations
                        for loc_id in sorted(self.config.locations.keys()):
                            if needed <= 0:
                                break
                            loc = self.config.locations[loc_id]
                            if not loc.is_active:
                                continue
                            key = f"{inv_item_id}|{loc_id}"
                            level = self.config.inventory_levels.get(key)
                            if level and level.available > 0:
                                take = min(needed, level.available)
                                level.available -= take
                                level.updated_at = self._now()
                                needed -= take

                        if needed > 0:
                            raise ValueError(f"Insufficient inventory for variant '{variant.variant_id}' overall (policy='deny').")

                elif inventory_behaviour == "decrement_ignoring_policy":
                    for loc_id in sorted(self.config.locations.keys()):
                        if needed <= 0:
                            break
                        loc = self.config.locations[loc_id]
                        if not loc.is_active:
                            continue
                        key = f"{inv_item_id}|{loc_id}"
                        level = self.config.inventory_levels.get(key)
                        if level and level.available > 0:
                            take = min(needed, level.available)
                            level.available -= take
                            level.updated_at = self._now()
                            needed -= take

        # Create order
        order_id = self._next_id("ord")
        self.config.order_number_counter += 1
        order_number = self.config.order_number_counter

        shipping_address_id = None
        billing_address_id = None
        if shipping_address:
            adr_id = self._next_id("adr")
            addr = Address(
                address_id=adr_id,
                customer_id=customer_id or "",
                address1=shipping_address.get("address1", ""),
                address2=shipping_address.get("address2"),
                city=shipping_address.get("city", ""),
                province=shipping_address.get("province"),
                country_code=shipping_address.get("country_code", ""),
                zip=shipping_address.get("zip", ""),
                phone=shipping_address.get("phone"),
                first_name=shipping_address.get("first_name"),
                last_name=shipping_address.get("last_name"),
                is_default=False,
            )
            self.config.addresses[adr_id] = addr
            shipping_address_id = adr_id

        if billing_address:
            adr_id = self._next_id("adr")
            addr = Address(
                address_id=adr_id,
                customer_id=customer_id or "",
                address1=billing_address.get("address1", ""),
                address2=billing_address.get("address2"),
                city=billing_address.get("city", ""),
                province=billing_address.get("province"),
                country_code=billing_address.get("country_code", ""),
                zip=billing_address.get("zip", ""),
                phone=billing_address.get("phone"),
                first_name=billing_address.get("first_name"),
                last_name=billing_address.get("last_name"),
                is_default=False,
            )
            self.config.addresses[adr_id] = addr
            billing_address_id = adr_id

        if not email and customer_id:
            customer = self.config.customers.get(customer_id)
            if customer:
                email = customer.email
        if not email:
            email = ""

        order = Order(
            order_id=order_id,
            order_number=order_number,
            customer_id=customer_id,
            email=email,
            financial_status=financial_status,
            fulfillment_status="unfulfilled",
            currency="USD",
            subtotal_price=round(order_subtotal, 2),
            total_shipping=0.0,
            total_tax=0.0,
            total_discounts=0.0,
            total_price=round(order_subtotal, 2),
            shipping_address_id=shipping_address_id,
            billing_address_id=billing_address_id,
            note=note,
            applied_discount_code_ids=[],
            created_at=self._now(),
            updated_at=self._now(),
        )

        self.config.orders[order_id] = order

        for li in created_line_items:
            li.order_id = order_id
            self.config.order_line_items[li.line_item_id] = li

        if discount_codes:
            discount_amount = self._apply_discounts(order, created_line_items, discount_codes, customer_id)
            order.total_discounts = round(discount_amount, 2)
            order.total_price = round(order.subtotal_price - order.total_discounts + order.total_shipping + order.total_tax, 2)
            order.updated_at = self._now()

        for li in created_line_items:
            if li.requires_shipping and li.variant_id:
                variant = self.config.variants.get(li.variant_id)
                if variant:
                    needed = li.quantity
                    inv_item_id = variant.inventory_item_id

                    best_loc = self._find_best_location(li.variant_id, needed)
                    if best_loc:
                        existing_fo = None
                        for fo in self.config.fulfillment_orders.values():
                            if fo.order_id == order_id and fo.location_id == best_loc and fo.status == "open":
                                existing_fo = fo
                                break

                        if not existing_fo:
                            flo_id = self._next_id("flo")
                            fo = FulfillmentOrder(
                                fulfillment_order_id=flo_id,
                                order_id=order_id,
                                location_id=best_loc,
                                status="open",
                                request_status="unsubmitted",
                                created_at=self._now(),
                                updated_at=self._now(),
                            )
                            self.config.fulfillment_orders[flo_id] = fo

        if customer_id:
            c = self.config.customers.get(customer_id)
            if c:
                c.orders_count += 1
                c.total_spent = round(c.total_spent + order.total_price, 2)
                c.updated_at = self._now()

        return {
            "order": order.model_dump(),
            "line_items": [li.model_dump() for li in created_line_items],
        }

    @tool
    def get_order(self, order_id: str) -> dict:
        """Returns full order with line items, fulfillments, transactions, refunds.

        Args:
            order_id: Order identifier.

        Returns:
            Full order dictionary.
        """
        order = self.config.orders.get(order_id)
        if not order:
            raise ValueError(f"Order '{order_id}' not found.")
        data = order.model_dump()
        data["line_items"] = [
            li.model_dump() for li in self.config.order_line_items.values()
            if li.order_id == order_id
        ]
        data["fulfillments"] = [
            f.model_dump() for f in self.config.fulfillments.values()
            if f.order_id == order_id
        ]
        data["refunds"] = [
            r.model_dump() for r in self.config.refunds.values()
            if r.order_id == order_id
        ]
        return data

    @tool
    def update_order(self, order_id: str, note: Optional[str] = None,
                     email: Optional[str] = None,
                     shipping_address: Optional[dict] = None) -> dict:
        """Updates order note, shipping address, email.

        Args:
            order_id: Order identifier.
            note: New note.
            email: New email.
            shipping_address: New shipping address dict.

        Returns:
            Updated order dictionary.
        """
        order = self.config.orders.get(order_id)
        if not order:
            raise ValueError(f"Order '{order_id}' not found.")

        if note is not None:
            order.note = note
        if email is not None:
            order.email = email
        if shipping_address is not None:
            # Replace the shipping address entirely with a new address object
            adr_id = self._next_id("adr")
            addr = Address(
                address_id=adr_id,
                customer_id=order.customer_id or "",
                address1=shipping_address.get("address1", ""),
                address2=shipping_address.get("address2"),
                city=shipping_address.get("city", ""),
                province=shipping_address.get("province"),
                country_code=shipping_address.get("country_code", ""),
                zip=shipping_address.get("zip", ""),
                phone=shipping_address.get("phone"),
                first_name=shipping_address.get("first_name"),
                last_name=shipping_address.get("last_name"),
                is_default=False,
            )
            self.config.addresses[adr_id] = addr
            order.shipping_address_id = adr_id

        order.updated_at = self._now()
        return order.model_dump()

    @tool
    def close_order(self, order_id: str) -> dict:
        """Marks order as closed. Fails if already closed or cancelled.

        Args:
            order_id: Order identifier.

        Returns:
            Updated order dictionary.
        """
        order = self.config.orders.get(order_id)
        if not order:
            raise ValueError(f"Order '{order_id}' not found.")
        if order.closed_at:
            raise ValueError(f"Order '{order_id}' is already closed.")
        if order.cancelled_at:
            raise ValueError(f"Order '{order_id}' is cancelled.")

        order.closed_at = self._now()
        order.updated_at = self._now()
        return order.model_dump()

    @tool
    def reopen_order(self, order_id: str) -> dict:
        """Re-opens a closed order.

        Args:
            order_id: Order identifier.

        Returns:
            Updated order dictionary.
        """
        order = self.config.orders.get(order_id)
        if not order:
            raise ValueError(f"Order '{order_id}' not found.")
        if not order.closed_at:
            raise ValueError(f"Order '{order_id}' is not closed.")

        order.closed_at = None
        order.updated_at = self._now()
        return order.model_dump()

    @tool
    def cancel_order(self, order_id: str, cancel_reason: str,
                     restock: bool = True, email: Optional[str] = None,
                     note: str = "") -> dict:
        """Cancels order. Requires cancel_reason.

        Args:
            order_id: Order identifier.
            cancel_reason: customer/fraud/inventory/declined/other.
            restock: Restock inventory.
            email: Send cancellation notice.
            note: Staff note.

        Returns:
            Cancelled order dictionary.
        """
        order = self.config.orders.get(order_id)
        if not order:
            raise ValueError(f"Order '{order_id}' not found.")
        if order.cancelled_at:
            raise ValueError(f"Order '{order_id}' is already cancelled.")

        allowed_reasons = ["customer", "fraud", "inventory", "declined", "other"]
        if cancel_reason not in allowed_reasons:
            raise ValueError(f"Invalid cancel_reason. Must be one of: {', '.join(allowed_reasons)}")

        if restock:
            for li in self.config.order_line_items.values():
                if li.order_id == order_id:
                    unfulfilled = li.quantity - li.fulfilled_quantity
                    if unfulfilled > 0 and li.variant_id:
                        variant = self.config.variants.get(li.variant_id)
                        if variant:
                            inv_item_id = variant.inventory_item_id
                            # Find the first fulfillment order for this order
                            fo = next((fo for fo in self.config.fulfillment_orders.values() if fo.order_id == order_id), None)
                            if fo:
                                key = f"{inv_item_id}|{fo.location_id}"
                                level = self.config.inventory_levels.get(key)
                                if level:
                                    level.available += unfulfilled
                                    level.updated_at = self._now()

        if order.financial_status in ("paid", "partially_refunded"):
            order.financial_status = "refunded"
        elif order.financial_status in ("pending", "authorized"):
            order.financial_status = "voided"

        order.cancel_reason = cancel_reason
        order.cancelled_at = self._now()
        order.note = (order.note + "\n" + note).strip() if note else order.note
        order.updated_at = self._now()

        return order.model_dump()

    @tool
    def list_orders(self, status: str = "any",
                    financial_status: Optional[str] = None,
                    fulfillment_status: Optional[str] = None,
                    customer_id: Optional[str] = None,
                    created_at_min: Optional[str] = None,
                    created_at_max: Optional[str] = None,
                    limit: int = 50, page: int = 1) -> dict:
        """Paginated order list with filters.

        Args:
            status: open/closed/cancelled/any.
            financial_status: Payment status filter.
            fulfillment_status: Fulfillment status filter.
            customer_id: Customer ID filter.
            created_at_min: ISO 8601 lower bound.
            created_at_max: ISO 8601 upper bound.
            limit: Page size.
            page: Page number.

        Returns:
            Dictionary with orders list and pagination.
        """
        orders = list(self.config.orders.values())

        if status == "open":
            orders = [o for o in orders if not o.closed_at and not o.cancelled_at]
        elif status == "closed":
            orders = [o for o in orders if o.closed_at and not o.cancelled_at]
        elif status == "cancelled":
            orders = [o for o in orders if o.cancelled_at]

        if financial_status:
            orders = [o for o in orders if o.financial_status == financial_status]
        if fulfillment_status:
            orders = [o for o in orders if o.fulfillment_status == fulfillment_status]
        if customer_id:
            orders = [o for o in orders if o.customer_id == customer_id]
        if created_at_min:
            orders = [o for o in orders if o.created_at >= created_at_min]
        if created_at_max:
            orders = [o for o in orders if o.created_at <= created_at_max]

        total = len(orders)
        start = (page - 1) * limit
        end = start + limit
        return {
            "orders": [o.model_dump() for o in orders[start:end]],
            "total": total,
            "page": page,
            "limit": limit,
        }

    # ================================================================
    # TOOLS: Fulfillments
    # ================================================================

    @tool
    def create_fulfillment(self, fulfillment_order_id: str, location_id: str,
                           tracking_number: Optional[str] = None,
                           tracking_company: Optional[str] = None,
                           tracking_url: Optional[str] = None,
                           notify_customer: bool = True,
                           line_items: Optional[List[dict]] = None) -> dict:
        """Creates a fulfillment for items in a fulfillment order.

        Args:
            fulfillment_order_id: Fulfillment order to act on.
            location_id: Fulfilling location.
            tracking_number: Carrier tracking number.
            tracking_company: Carrier name.
            tracking_url: Tracking URL.
            notify_customer: Send shipment notification.
            line_items: [{fulfillment_order_line_item_id, quantity}].

        Returns:
            Created fulfillment dictionary.
        """
        if line_items is None:
            line_items = []

        fo = self.config.fulfillment_orders.get(fulfillment_order_id)
        if not fo:
            raise ValueError(f"FulfillmentOrder '{fulfillment_order_id}' not found.")
        if fo.status in ("closed", "cancelled"):
            raise ValueError(
                f"Cannot create fulfillment: FulfillmentOrder '{fulfillment_order_id}' is already '{fo.status}'.")

        order = self.config.orders.get(fo.order_id)
        if order and order.cancelled_at:
            raise ValueError(f"Order '{fo.order_id}' is cancelled.")

        if location_id not in self.config.locations:
            raise ValueError(f"Location '{location_id}' not found.")

        if not tracking_number and not tracking_company and not tracking_url:
            raise ValueError("At least one tracking detail required.")

        if not line_items:
            for li in self.config.order_line_items.values():
                if li.order_id == fo.order_id:
                    unfulfilled = li.quantity - li.fulfilled_quantity
                    if unfulfilled > 0:
                        line_items.append({
                            "fulfillment_order_line_item_id": li.line_item_id,
                            "quantity": unfulfilled,
                        })

        for fi in line_items:
            li_id = fi.get("fulfillment_order_line_item_id", fi.get("line_item_id"))
            qty = fi.get("quantity", 0)
            li = self.config.order_line_items.get(li_id)
            if li:
                li.fulfilled_quantity += qty

        if order:
            self._update_fulfillment_status(order)
            order.updated_at = self._now()

        order_line_items = [li for li in self.config.order_line_items.values() if li.order_id == fo.order_id]
        all_fulfilled = all(li.fulfilled_quantity >= li.quantity for li in order_line_items)
        if all_fulfilled:
            fo.status = "closed"
        else:
            fo.status = "in_progress"
        fo.updated_at = self._now()

        ful_id = self._next_id("ful")
        fulfillment = Fulfillment(
            fulfillment_id=ful_id,
            fulfillment_order_id=fulfillment_order_id,
            order_id=fo.order_id,
            location_id=location_id,
            status="success",
            tracking_number=tracking_number,
            tracking_url=tracking_url,
            tracking_company=tracking_company,
            line_items=[{"line_item_id": fi.get("fulfillment_order_line_item_id", fi.get("line_item_id")),
                         "quantity": fi.get("quantity", 0)} for fi in line_items],
            created_at=self._now(),
            updated_at=self._now(),
        )
        self.config.fulfillments[ful_id] = fulfillment

        return fulfillment.model_dump()

    @tool
    def get_fulfillment(self, fulfillment_id: str) -> dict:
        """Returns fulfillment details.

        Args:
            fulfillment_id: Fulfillment identifier.

        Returns:
            Fulfillment dictionary.
        """
        f = self.config.fulfillments.get(fulfillment_id)
        if not f:
            raise ValueError(f"Fulfillment '{fulfillment_id}' not found.")
        return f.model_dump()

    @tool
    def update_fulfillment_tracking(self, fulfillment_id: str,
                                    tracking_number: Optional[str] = None,
                                    tracking_company: Optional[str] = None,
                                    tracking_url: Optional[str] = None) -> dict:
        """Updates tracking information on an existing fulfillment.

        Args:
            fulfillment_id: Fulfillment identifier.
            tracking_number: New tracking number.
            tracking_company: New carrier name.
            tracking_url: New tracking URL.

        Returns:
            Updated fulfillment dictionary.
        """
        f = self.config.fulfillments.get(fulfillment_id)
        if not f:
            raise ValueError(f"Fulfillment '{fulfillment_id}' not found.")
        if f.status not in ("pending", "open"):
            raise ValueError(f"Cannot update tracking on fulfillment with status '{f.status}'.")

        if tracking_number is not None:
            f.tracking_number = tracking_number
        if tracking_company is not None:
            f.tracking_company = tracking_company
        if tracking_url is not None:
            f.tracking_url = tracking_url

        f.updated_at = self._now()
        return f.model_dump()

    @tool
    def cancel_fulfillment(self, fulfillment_id: str) -> dict:
        """Cancels a fulfillment in 'pending' or 'open' state. Restocks items.

        Args:
            fulfillment_id: Fulfillment identifier.

        Returns:
            Updated fulfillment dictionary.
        """
        f = self.config.fulfillments.get(fulfillment_id)
        if not f:
            raise ValueError(f"Fulfillment '{fulfillment_id}' not found.")
        if f.status in ("success", "cancelled", "error", "failure"):
            raise ValueError(f"Cannot cancel fulfillment with status '{f.status}'.")

        # Restock items
        for fi in f.line_items:
            li_id = fi.get("line_item_id")
            qty = fi.get("quantity", 0)
            li = self.config.order_line_items.get(li_id)
            if li and li.variant_id:
                variant = self.config.variants.get(li.variant_id)
                if variant:
                    inv_item_id = variant.inventory_item_id
                    key = f"{inv_item_id}|{f.location_id}"
                    level = self.config.inventory_levels.get(key)
                    if level:
                        level.available += qty
                        level.updated_at = self._now()
                    else:
                        # Create level if missing
                        level = InventoryLevel(
                            inventory_item_id=inv_item_id,
                            location_id=f.location_id,
                            available=qty,
                            reserved=0,
                            incoming=0,
                            created_at=self._now(),
                            updated_at=self._now(),
                        )
                        self.config.inventory_levels[key] = level
                li.fulfilled_quantity -= qty

        f.status = "cancelled"
        f.updated_at = self._now()

        # Update fulfillment order - only allow changing if not already closed/cancelled
        fo = self.config.fulfillment_orders.get(f.fulfillment_order_id or "")
        if fo and fo.status not in ("closed", "cancelled"):
            fo.status = "cancelled"
            fo.updated_at = self._now()

        order = self.config.orders.get(f.order_id)
        if order:
            self._update_fulfillment_status(order)
            order.updated_at = self._now()

        return f.model_dump()

    @tool
    def cancel_fulfillment_order(self, fulfillment_order_id: str) -> dict:
        """Cancels a fulfillment order. Only allowed if in 'open' or 'in_progress'
        state and no fulfillments exist.

        Args:
            fulfillment_order_id: Fulfillment order to cancel.

        Returns:
            Updated fulfillment order dictionary.
        """
        fo = self.config.fulfillment_orders.get(fulfillment_order_id)
        if not fo:
            raise ValueError(f"FulfillmentOrder '{fulfillment_order_id}' not found.")

        if fo.status in ("closed", "cancelled"):
            raise ValueError(
                f"Cannot cancel FulfillmentOrder '{fulfillment_order_id}': already '{fo.status}'.")

        # Check if any fulfillments exist for this fulfillment order
        existing_fulfillments = [
            f for f in self.config.fulfillments.values()
            if f.fulfillment_order_id == fulfillment_order_id
        ]
        if existing_fulfillments:
            raise ValueError(
                f"Cannot cancel FulfillmentOrder '{fulfillment_order_id}': "
                f"has {len(existing_fulfillments)} existing fulfillment(s). "
                "Cancel individual fulfillments first.")

        fo.status = "cancelled"
        fo.updated_at = self._now()
        return fo.model_dump()

    @tool
    def list_fulfillments(self, order_id: str) -> dict:
        """Lists fulfillments for an order.

        Args:
            order_id: Order identifier.

        Returns:
            Dictionary with fulfillments list.
        """
        fulfillments = [
            f.model_dump() for f in self.config.fulfillments.values()
            if f.order_id == order_id
        ]
        return {"fulfillments": fulfillments}

    @tool
    def list_fulfillment_orders(self, order_id: str) -> dict:
        """Lists fulfillment orders for an order.

        Args:
            order_id: Order identifier.

        Returns:
            Dictionary with fulfillment orders list.
        """
        fos = [
            fo.model_dump() for fo in self.config.fulfillment_orders.values()
            if fo.order_id == order_id
        ]
        return {"fulfillment_orders": fos}

    # ================================================================
    # TOOLS: Price Rules & Discount Codes
    # ================================================================

    @tool
    def create_price_rule(self, title: str, value_type: str, value: float,
                          target_type: str = "line_item",
                          target_selection: str = "all",
                          allocation_method: str = "each",
                          customer_selection: str = "all",
                          prerequisite_subtotal_min: Optional[float] = None,
                          prerequisite_quantity_min: Optional[int] = None,
                          entitled_product_ids: Optional[List[str]] = None,
                          entitled_collection_ids: Optional[List[str]] = None,
                          usage_limit: Optional[int] = None,
                          once_per_customer: bool = False,
                          starts_at: Optional[str] = None,
                          ends_at: Optional[str] = None) -> dict:
        """Creates a price rule defining discount logic.

        Args:
            title: Internal name.
            value_type: fixed_amount/percentage.
            value: Discount amount or percentage.
            target_type: line_item/shipping_line.
            target_selection: all/entitled.
            allocation_method: each/across.
            customer_selection: all/prerequisite.
            prerequisite_subtotal_min: Minimum subtotal.
            prerequisite_quantity_min: Minimum quantity.
            entitled_product_ids: Products discount applies to.
            entitled_collection_ids: Collections discount applies to.
            usage_limit: Max total redemptions.
            once_per_customer: Once per customer limit.
            starts_at: When active (ISO 8601).
            ends_at: When expires (ISO 8601).

        Returns:
            Created price rule dictionary.
        """
        if entitled_product_ids is None:
            entitled_product_ids = []
        if entitled_collection_ids is None:
            entitled_collection_ids = []

        if usage_limit is not None and usage_limit < 1:
            raise ValueError("usage_limit must be >= 1.")
        if ends_at and starts_at and ends_at <= starts_at:
            raise ValueError("ends_at must be after starts_at.")

        pr_id = self._next_id("prr")
        pr = PriceRule(
            price_rule_id=pr_id,
            title=title,
            target_type=target_type,
            target_selection=target_selection,
            allocation_method=allocation_method,
            value_type=value_type,
            value=value,
            customer_selection=customer_selection,
            prerequisite_subtotal_min=prerequisite_subtotal_min,
            prerequisite_quantity_min=prerequisite_quantity_min,
            entitled_product_ids=entitled_product_ids,
            entitled_collection_ids=entitled_collection_ids,
            usage_limit=usage_limit,
            once_per_customer=once_per_customer,
            starts_at=starts_at or self._now(),
            ends_at=ends_at,
            created_at=self._now(),
            updated_at=self._now(),
        )
        self.config.price_rules[pr_id] = pr
        return pr.model_dump()

    @tool
    def get_price_rule(self, price_rule_id: str) -> dict:
        """Returns price rule details.

        Args:
            price_rule_id: Price rule identifier.

        Returns:
            Price rule dictionary.
        """
        pr = self.config.price_rules.get(price_rule_id)
        if not pr:
            raise ValueError(f"PriceRule '{price_rule_id}' not found.")
        return pr.model_dump()

    @tool
    def update_price_rule(self, price_rule_id: str, title: Optional[str] = None,
                          value_type: Optional[str] = None, value: Optional[float] = None,
                          usage_limit: Optional[int] = None,
                          once_per_customer: Optional[bool] = None,
                          starts_at: Optional[str] = None,
                          ends_at: Optional[str] = None) -> dict:
        """Updates mutable price rule fields.

        Args:
            price_rule_id: Price rule identifier.
            title: New title.
            value_type: New value type.
            value: New value.
            usage_limit: New usage limit.
            once_per_customer: New once-per-customer flag.
            starts_at: New start date.
            ends_at: New end date.

        Returns:
            Updated price rule dictionary.
        """
        pr = self.config.price_rules.get(price_rule_id)
        if not pr:
            raise ValueError(f"PriceRule '{price_rule_id}' not found.")

        if title is not None:
            pr.title = title
        if value_type is not None:
            pr.value_type = value_type
        if value is not None:
            pr.value = value
        if usage_limit is not None:
            total_usage = sum(dc.usage_count for dc in self.config.discount_codes.values()
                             if dc.price_rule_id == price_rule_id)
            if usage_limit < total_usage:
                raise ValueError(
                    f"Cannot set usage_limit to {usage_limit}; current usage is {total_usage}.")
            pr.usage_limit = usage_limit
        if once_per_customer is not None:
            pr.once_per_customer = once_per_customer
        if starts_at is not None:
            pr.starts_at = starts_at
        if ends_at is not None:
            if pr.starts_at and ends_at <= pr.starts_at:
                raise ValueError("ends_at must be after starts_at.")
            pr.ends_at = ends_at

        pr.updated_at = self._now()
        return pr.model_dump()

    @tool
    def delete_price_rule(self, price_rule_id: str) -> dict:
        """Deletes a price rule and all associated discount codes.
        Fails if usage_count > 0.

        Args:
            price_rule_id: Price rule identifier.

        Returns:
            Dictionary confirming deletion.
        """
        pr = self.config.price_rules.get(price_rule_id)
        if not pr:
            raise ValueError(f"PriceRule '{price_rule_id}' not found.")

        total_usage = sum(dc.usage_count for dc in self.config.discount_codes.values()
                         if dc.price_rule_id == price_rule_id)
        if total_usage > 0:
            raise ValueError(
                f"Cannot delete price rule '{price_rule_id}': usage_count={total_usage} > 0.")

        codes_to_delete = [dc_id for dc_id, dc in self.config.discount_codes.items()
                          if dc.price_rule_id == price_rule_id]
        for dc_id in codes_to_delete:
            del self.config.discount_codes[dc_id]

        del self.config.price_rules[price_rule_id]
        return {"deleted": True, "price_rule_id": price_rule_id}

    @tool
    def list_price_rules(self, created_at_min: Optional[str] = None,
                         created_at_max: Optional[str] = None,
                         starts_at_min: Optional[str] = None,
                         starts_at_max: Optional[str] = None,
                         ends_at_min: Optional[str] = None,
                         ends_at_max: Optional[str] = None,
                         limit: int = 50, page: int = 1) -> dict:
        """Paginated list of price rules.

        Args:
            created_at_min: ISO 8601 lower bound.
            created_at_max: ISO 8601 upper bound.
            starts_at_min: ISO 8601 lower bound.
            starts_at_max: ISO 8601 upper bound.
            ends_at_min: ISO 8601 lower bound.
            ends_at_max: ISO 8601 upper bound.
            limit: Page size.
            page: Page number.

        Returns:
            Dictionary with price rules list and pagination.
        """
        rules = list(self.config.price_rules.values())
        if created_at_min:
            rules = [r for r in rules if r.created_at >= created_at_min]
        if created_at_max:
            rules = [r for r in rules if r.created_at <= created_at_max]
        if starts_at_min:
            rules = [r for r in rules if r.starts_at >= starts_at_min]
        if starts_at_max:
            rules = [r for r in rules if r.starts_at <= starts_at_max]
        if ends_at_min:
            rules = [r for r in rules if r.ends_at and r.ends_at >= ends_at_min]
        if ends_at_max:
            rules = [r for r in rules if r.ends_at and r.ends_at <= ends_at_max]

        total = len(rules)
        start = (page - 1) * limit
        end = start + limit
        return {
            "price_rules": [r.model_dump() for r in rules[start:end]],
            "total": total,
            "page": page,
            "limit": limit,
        }

    @tool
    def create_discount_code(self, price_rule_id: str, code: str) -> dict:
        """Creates a discount code linked to a price rule.

        Args:
            price_rule_id: Parent price rule.
            code: Case-insensitive, 1-255 chars, unique.

        Returns:
            Created discount code dictionary.
        """
        if price_rule_id not in self.config.price_rules:
            raise ValueError(f"PriceRule '{price_rule_id}' not found.")

        for dc in self.config.discount_codes.values():
            if dc.code.lower() == code.lower():
                raise ValueError(f"Discount code '{code}' already exists.")

        dc_id = self._next_id("dsc")
        dc = DiscountCode(
            discount_code_id=dc_id,
            price_rule_id=price_rule_id,
            code=code,
            usage_count=0,
            created_at=self._now(),
            updated_at=self._now(),
        )
        self.config.discount_codes[dc_id] = dc
        return dc.model_dump()

    @tool
    def get_discount_code(self, discount_code_id: str) -> dict:
        """Returns discount code with usage count.

        Args:
            discount_code_id: Discount code identifier.

        Returns:
            Discount code dictionary.
        """
        dc = self.config.discount_codes.get(discount_code_id)
        if not dc:
            raise ValueError(f"DiscountCode '{discount_code_id}' not found.")
        return dc.model_dump()

    @tool
    def delete_discount_code(self, discount_code_id: str) -> dict:
        """Deletes discount code. Does not affect usage count or price rule.

        Args:
            discount_code_id: Discount code identifier.

        Returns:
            Dictionary confirming deletion.
        """
        if discount_code_id not in self.config.discount_codes:
            raise ValueError(f"DiscountCode '{discount_code_id}' not found.")
        del self.config.discount_codes[discount_code_id]
        return {"deleted": True, "discount_code_id": discount_code_id}

    @tool
    def list_discount_codes(self, price_rule_id: str, limit: int = 50, page: int = 1) -> dict:
        """Lists discount codes for a price rule (paginated).

        Args:
            price_rule_id: Price rule identifier.
            limit: Page size.
            page: Page number.

        Returns:
            Dictionary with discount codes list and pagination.
        """
        if price_rule_id not in self.config.price_rules:
            raise ValueError(f"PriceRule '{price_rule_id}' not found.")
        codes = [dc.model_dump() for dc in self.config.discount_codes.values()
                if dc.price_rule_id == price_rule_id]
        total = len(codes)
        start = (page - 1) * limit
        end = start + limit
        return {
            "discount_codes": codes[start:end],
            "total": total,
            "page": page,
            "limit": limit,
        }

    # ================================================================
    # TOOLS: Return Requests
    # ================================================================

    @tool
    def create_return_request(self, order_id: str, line_items: List[dict]) -> dict:
        """Creates a return request for items in an order.

        Args:
            order_id: Original order.
            line_items: [{line_item_id, quantity, reason}].

        Returns:
            Created return request dictionary.
        """
        order = self.config.orders.get(order_id)
        if not order:
            raise ValueError(f"Order '{order_id}' not found.")
        if order.cancelled_at:
            raise ValueError("Cannot create return request for cancelled order.")

        for rq in line_items:
            li_id = rq.get("line_item_id")
            qty = rq.get("quantity", 0)
            li = self.config.order_line_items.get(li_id)
            if not li:
                raise ValueError(f"Line item '{li_id}' not found.")
            if li.order_id != order_id:
                raise ValueError(f"Line item '{li_id}' does not belong to order '{order_id}'.")

            if li.fulfilled_quantity <= 0:
                raise ValueError(f"Line item '{li_id}' has no fulfilled quantity.")

            already_returned = self._get_order_refunded_line_qty(order_id, li_id)
            returnable = li.fulfilled_quantity - already_returned
            if returnable <= 0:
                raise ValueError(f"Line item '{li_id}' has already been fully returned.")
            if qty > returnable:
                raise ValueError(
                    f"Cannot return {qty} of line item '{li_id}'; only {returnable} remaining.")

        # Check 30-day window from the latest fulfillment date of the line items being returned
        max_days_since_fulfillment = 0
        for rq in line_items:
            li_id = rq.get("line_item_id")
            qty = rq.get("quantity", 0)
            # Find the latest fulfillment for this line item
            latest_fulfillment_date = None
            for f in self.config.fulfillments.values():
                if f.order_id == order_id:
                    for fi in f.line_items:
                        if fi.get("line_item_id") == li_id and fi.get("quantity", 0) > 0:
                            if latest_fulfillment_date is None or f.created_at > latest_fulfillment_date:
                                latest_fulfillment_date = f.created_at
            if latest_fulfillment_date:
                days = self._days_between(latest_fulfillment_date, self.config.current_time)
                if days > max_days_since_fulfillment:
                    max_days_since_fulfillment = days

        if max_days_since_fulfillment > 30:
            raise ValueError(
                f"Return request must be within 30 days of fulfillment. "
                f"Latest fulfillment was {max_days_since_fulfillment:.0f} days ago.")

        rr_id = self._next_id("rtr")
        rr = ReturnRequest(
            return_request_id=rr_id,
            order_id=order_id,
            status="requested",
            line_items=line_items,
            created_at=self._now(),
            updated_at=self._now(),
        )
        self.config.return_requests[rr_id] = rr
        return rr.model_dump()

    @tool
    def approve_return(self, return_request_id: str) -> dict:
        """Approves a return request. Changes status to 'open'.

        Args:
            return_request_id: Return request identifier.

        Returns:
            Updated return request dictionary.
        """
        rr = self.config.return_requests.get(return_request_id)
        if not rr:
            raise ValueError(f"ReturnRequest '{return_request_id}' not found.")
        if rr.status != "requested":
            raise ValueError(f"Cannot approve return with status '{rr.status}'.")
        rr.status = "open"
        rr.updated_at = self._now()
        return rr.model_dump()

    @tool
    def decline_return(self, return_request_id: str, reason: str) -> dict:
        """Rejects return request with a reason. Changes status to 'declined'.

        Args:
            return_request_id: Return request identifier.
            reason: Reason for decline.

        Returns:
            Updated return request dictionary.
        """
        rr = self.config.return_requests.get(return_request_id)
        if not rr:
            raise ValueError(f"ReturnRequest '{return_request_id}' not found.")
        if rr.status != "requested":
            raise ValueError(f"Cannot decline return with status '{rr.status}'.")
        rr.status = "declined"
        rr.updated_at = self._now()
        return rr.model_dump()

    # ================================================================
    # TOOLS: Refunds
    # ================================================================

    @tool
    def create_refund(self, order_id: str,
                      refund_line_items: Optional[List[dict]] = None,
                      refund_shipping: bool = False, note: str = "",
                      restock: bool = True) -> dict:
        """Creates a refund for an order.

        Args:
            order_id: Order to refund.
            refund_line_items: [{line_item_id, quantity, restock_type}].
            refund_shipping: Whether to refund shipping.
            note: Reason for refund.
            restock: Whether to restock items.

        Returns:
            Created refund dictionary.
        """
        if refund_line_items is None:
            refund_line_items = []

        order = self.config.orders.get(order_id)
        if not order:
            raise ValueError(f"Order '{order_id}' not found.")

        if order.financial_status not in ("paid", "partially_refunded"):
            raise ValueError(
                f"Cannot refund order with financial_status '{order.financial_status}'. "
                "Must be 'paid' or 'partially_refunded'.")

        already_refunded = self._get_product_total_refunded(order_id)
        remaining = round(order.total_price - already_refunded, 2)

        if remaining <= 0:
            raise ValueError("Order is already fully refunded.")

        refund_amount = 0.0
        for rli in refund_line_items:
            li_id = rli.get("line_item_id")
            qty = rli.get("quantity", 0)
            li = self.config.order_line_items.get(li_id)
            if li and li.order_id == order_id:
                refund_amount += li.price * qty

        if refund_shipping:
            refund_amount += order.total_shipping

        refund_amount = round(refund_amount, 2)

        if refund_amount > remaining:
            raise ValueError(
                f"Refund amount {refund_amount} exceeds remaining unrefunded balance {remaining}.")

        if restock:
            for rli in refund_line_items:
                li_id = rli.get("line_item_id")
                qty = rli.get("quantity", 0)
                li = self.config.order_line_items.get(li_id)
                if li and li.variant_id:
                    variant = self.config.variants.get(li.variant_id)
                    if variant:
                        inv_item_id = variant.inventory_item_id
                        # Find the fulfillment that fulfilled this line item
                        for f in self.config.fulfillments.values():
                            if f.order_id == order_id:
                                for fi in f.line_items:
                                    if fi.get("line_item_id") == li_id:
                                        key = f"{inv_item_id}|{f.location_id}"
                                        level = self.config.inventory_levels.get(key)
                                        if level:
                                            level.available += qty
                                            level.updated_at = self._now()
                                        break

        ref_id = self._next_id("ref")
        refund = Refund(
            refund_id=ref_id,
            order_id=order_id,
            total_refunded=refund_amount,
            restock=restock,
            note=note,
            transactions=[{"amount": refund_amount, "parent_id": order_id}],
            refund_line_items=refund_line_items,
            created_at=self._now(),
        )
        self.config.refunds[ref_id] = refund

        new_refunded_total = already_refunded + refund_amount
        if new_refunded_total >= order.total_price:
            order.financial_status = "refunded"
        else:
            order.financial_status = "partially_refunded"
        order.updated_at = self._now()

        return refund.model_dump()

    @tool
    def get_refund(self, refund_id: str) -> dict:
        """Returns refund details.

        Args:
            refund_id: Refund identifier.

        Returns:
            Refund dictionary.
        """
        r = self.config.refunds.get(refund_id)
        if not r:
            raise ValueError(f"Refund '{refund_id}' not found.")
        return r.model_dump()

    @tool
    def list_refunds(self, order_id: str) -> dict:
        """Lists refunds for an order.

        Args:
            order_id: Order identifier.

        Returns:
            Dictionary with refunds list.
        """
        refunds = [
            r.model_dump() for r in self.config.refunds.values()
            if r.order_id == order_id
        ]
        return {"refunds": refunds}

    # ================================================================
    # TOOLS: Shipping Rates
    # ================================================================

    @tool
    def get_shipping_rates(self, order_id: str) -> dict:
        """Returns available shipping rates for an order.

        Args:
            order_id: Order to get rates for.

        Returns:
            Dictionary with shipping rates list.
        """
        order = self.config.orders.get(order_id)
        if not order:
            raise ValueError(f"Order '{order_id}' not found.")

        total_weight = 0.0
        for li in self.config.order_line_items.values():
            if li.order_id == order_id:
                if li.variant_id:
                    variant = self.config.variants.get(li.variant_id)
                    if variant:
                        total_weight += variant.weight * li.quantity

        country_code = None
        if order.shipping_address_id:
            addr = self.config.addresses.get(order.shipping_address_id)
            if addr:
                country_code = addr.country_code

        subtotal = order.subtotal_price

        matching_rates = []
        for rate in self.config.shipping_rates.values():
            if rate.country_codes is not None:
                if not country_code or country_code not in rate.country_codes:
                    continue
            if rate.min_weight is not None and total_weight < rate.min_weight:
                continue
            if rate.max_weight is not None and total_weight > rate.max_weight:
                continue
            if rate.min_price is not None and subtotal < rate.min_price:
                continue
            if rate.max_price is not None and subtotal > rate.max_price:
                continue
            matching_rates.append(rate.model_dump())

        if not matching_rates:
            matching_rates.append({
                "shipping_rate_id": "fallback",
                "name": "Standard Shipping",
                "price": 5.00,
                "min_weight": None,
                "max_weight": None,
                "min_price": None,
                "max_price": None,
                "country_codes": None,
                "is_free_shipping": False,
            })

        return {"shipping_rates": matching_rates}


TOOL_CLASS = StoreFlow
