
from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any

# Section 1: Database Schema

class Product(BaseModel):
    """Represents a product available in the store."""
    id: str = Field(..., description="Unique product identifier")
    name: str = Field(..., description="Product display name")
    description: str = Field(..., description="Product description")
    price: int = Field(..., ge=0, description="Unit price in cents (must be non-negative)")
    sku: str = Field(..., description="Stock keeping unit code")
    stock_quantity: int = Field(..., ge=0, description="Available inventory count (must be non-negative)")
    requires_shipping: bool = Field(..., description="Whether the item needs shipping")


class Cart(BaseModel):
    """Represents a shopping cart."""
    id: str = Field(..., description="Unique cart identifier")
    status: str = Field(default="active", pattern=r"^(active|checked_out)$", description="Cart lifecycle state: active or checked_out")
    currency: str = Field(default="USD", description="ISO 4217 currency code")
    total_items_price: int = Field(default=0, ge=0, description="Sum of line item totals before discounts/shipping/tax, in cents")
    total_discount: int = Field(default=0, ge=0, description="Total discount amount applied via coupons, in cents")
    total_shipping: int = Field(default=0, ge=0, description="Calculated shipping cost, in cents")
    total_tax: int = Field(default=0, ge=0, description="Calculated tax amount, in cents")
    total_price: int = Field(default=0, ge=0, description="Grand total (items - discount + shipping + tax), in cents")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")
    updated_at: str = Field(..., description="ISO 8601 last-updated timestamp")


class CartItem(BaseModel):
    """Represents a line item within a cart."""
    id: str = Field(..., description="Unique line item identifier within the cart")
    cart_id: str = Field(..., description="ID of the parent cart")
    product_id: str = Field(..., description="ID of the product")
    product_name: str = Field(..., description="Snapshot of product name at time of addition")
    sku: str = Field(..., description="Snapshot of product SKU")
    unit_price: int = Field(..., ge=0, description="Price per unit in cents")
    quantity: int = Field(..., ge=0, description="Number of units in the cart")
    total_price: int = Field(..., ge=0, description="unit_price * quantity, in cents")


class Coupon(BaseModel):
    """Represents a discount coupon."""
    code: str = Field(..., description="Unique coupon code string")
    discount_type: str = Field(..., pattern=r"^(percentage|fixed_amount)$", description="Type of discount: percentage or fixed_amount")
    discount_value: int = Field(..., ge=0, description="Percentage value (e.g., 10 = 10%) or amount in cents")
    minimum_order_amount: int = Field(default=0, ge=0, description="Minimum total_items_price required to apply, in cents; 0 means no minimum")
    is_active: bool = Field(default=True, description="Whether the coupon is currently valid")


class Customer(BaseModel):
    """Represents a customer with address and contact information."""
    id: str = Field(..., description="Unique customer identifier")
    email: str = Field(..., description="Customer email address")
    first_name: Optional[str] = Field(default="", description="Customer first name")
    last_name: Optional[str] = Field(default="", description="Customer last name")
    billing_address: Dict[str, str] = Field(default={}, description="Billing address with keys: address_1, address_2, city, state, postcode, country")
    shipping_address: Dict[str, str] = Field(default={}, description="Shipping address with keys: address_1, address_2, city, state, postcode, country")
    phone: Optional[str] = Field(default="", description="Customer phone number")


class Order(BaseModel):
    """Represents an immutable order created after checkout."""
    id: str = Field(..., description="Unique order identifier (derived from cart ID)")
    cart_id: str = Field(..., description="ID of the cart that was checked out")
    customer_id: str = Field(..., description="ID of the associated customer")
    currency: str = Field(default="USD", description="ISO 4217 currency code")
    total_items_price: int = Field(..., ge=0, description="Snapshot of total items price at checkout, in cents")
    total_discount: int = Field(..., ge=0, description="Snapshot of total discount applied, in cents")
    total_shipping: int = Field(..., ge=0, description="Snapshot of shipping cost, in cents")
    total_tax: int = Field(..., ge=0, description="Snapshot of tax amount, in cents")
    total_price: int = Field(..., ge=0, description="Grand total paid, in cents")
    line_items: List[Dict[str, Any]] = Field(..., description="List of line item snapshots, each containing the CartItem fields at checkout")
    created_at: str = Field(..., description="ISO 8601 order creation timestamp")
    status: str = Field(default="confirmed", pattern=r"^(confirmed|fulfilled|cancelled)$", description="Order status: confirmed, fulfilled, cancelled")


class ShoppingCartScenario(BaseModel):
    """Main scenario model for the e-commerce shopping cart environment."""
    products: Dict[str, Product] = Field(
        default={
            "PROD-001": {"id": "PROD-001", "name": "Wireless Bluetooth Headphones", "description": "Over-ear noise cancelling headphones with 30-hour battery life.", "price": 7999, "sku": "WH-1000XM4", "stock_quantity": 25, "requires_shipping": True},
            "PROD-002": {"id": "PROD-002", "name": "USB-C Charging Cable", "description": "Fast charging USB-C cable, 6ft length.", "price": 1299, "sku": "CAB-USB-C-6FT", "stock_quantity": 200, "requires_shipping": True},
            "PROD-003": {"id": "PROD-003", "name": "Organic Cotton T-Shirt", "description": "Unisex organic cotton t-shirt in various colors.", "price": 2499, "sku": "TSHIRT-ORG-M", "stock_quantity": 100, "requires_shipping": True},
            "PROD-004": {"id": "PROD-004", "name": "Python Programming Book", "description": "Comprehensive guide to Python 3, paperback edition.", "price": 3999, "sku": "BOOK-PYTHON3", "stock_quantity": 50, "requires_shipping": True},
            "PROD-005": {"id": "PROD-005", "name": "Stainless Steel Water Bottle", "description": "Double-wall insulated water bottle, 750ml.", "price": 1999, "sku": "BOTL-SS-750", "stock_quantity": 150, "requires_shipping": True},
            "PROD-006": {"id": "PROD-006", "name": "Bluetooth Portable Speaker", "description": "Compact speaker with deep bass and 12-hour playback.", "price": 4999, "sku": "SPK-PORT-BT", "stock_quantity": 40, "requires_shipping": True},
            "PROD-007": {"id": "PROD-007", "name": "Desk LED Lamp", "description": "Adjustable LED desk lamp with 5 brightness levels.", "price": 3999, "sku": "LAMP-LED-DSK", "stock_quantity": 80, "requires_shipping": True},
            "PROD-008": {"id": "PROD-008", "name": "Wireless Mouse", "description": "Ergonomic wireless mouse with USB receiver.", "price": 1499, "sku": "MOUSE-WL-ERG", "stock_quantity": 120, "requires_shipping": True},
            "PROD-009": {"id": "PROD-009", "name": "HD Webcam", "description": "1080p HD USB webcam with built-in microphone.", "price": 5999, "sku": "WEBCAM-1080P", "stock_quantity": 35, "requires_shipping": True},
            "PROD-010": {"id": "PROD-010", "name": "External Hard Drive 1TB", "description": "Portable 1TB USB 3.0 external hard drive.", "price": 5499, "sku": "HDD-EXT-1TB", "stock_quantity": 60, "requires_shipping": True},
            "PROD-011": {"id": "PROD-011", "name": "Yoga Mat", "description": "Eco-friendly non-slip yoga mat, 6mm thickness.", "price": 2999, "sku": "MAT-YOGA-6MM", "stock_quantity": 90, "requires_shipping": True},
            "PROD-012": {"id": "PROD-012", "name": "Stainless Steel Cutlery Set", "description": "Set of 4 forks, knives, spoons, and teaspoons.", "price": 4499, "sku": "CUTL-SS-SET4", "stock_quantity": 70, "requires_shipping": True},
            "PROD-013": {"id": "PROD-013", "name": "Smartphone Case", "description": "Durable shockproof case for popular models.", "price": 1699, "sku": "CASE-SMPH-001", "stock_quantity": 180, "requires_shipping": True},
            "PROD-014": {"id": "PROD-014", "name": "Coffee Beans 1kg", "description": "Single-origin Arabica whole beans, medium roast.", "price": 1899, "sku": "COFF-BEAN-1KG", "stock_quantity": 200, "requires_shipping": True},
            "PROD-015": {"id": "PROD-015", "name": "Notebook Set", "description": "Pack of 3 ruled hard-cover notebooks.", "price": 1299, "sku": "NTBK-SET3", "stock_quantity": 300, "requires_shipping": True}
        },
        description="Pre-loaded product catalog"
    )
    coupons: Dict[str, Coupon] = Field(
        default={
            "SAVE10": {"code": "SAVE10", "discount_type": "percentage", "discount_value": 10, "minimum_order_amount": 5000, "is_active": True},
            "FREESHIP50": {"code": "FREESHIP50", "discount_type": "fixed_amount", "discount_value": 599, "minimum_order_amount": 5000, "is_active": True},
            "WELCOME5": {"code": "WELCOME5", "discount_type": "percentage", "discount_value": 5, "minimum_order_amount": 0, "is_active": True},
            "BUNDLE20": {"code": "BUNDLE20", "discount_type": "percentage", "discount_value": 20, "minimum_order_amount": 10000, "is_active": True},
            "FLAT500": {"code": "FLAT500", "discount_type": "fixed_amount", "discount_value": 500, "minimum_order_amount": 3000, "is_active": True},
            "HOLIDAY15": {"code": "HOLIDAY15", "discount_type": "percentage", "discount_value": 15, "minimum_order_amount": 5000, "is_active": False},
            "LOYALTY10": {"code": "LOYALTY10", "discount_type": "percentage", "discount_value": 10, "minimum_order_amount": 0, "is_active": True},
            "NEWUSER50": {"code": "NEWUSER50", "discount_type": "fixed_amount", "discount_value": 500, "minimum_order_amount": 2500, "is_active": True}
        },
        description="Pre-loaded coupons"
    )
    customers: Dict[str, Customer] = Field(
        default={},
        description="Customers indexed by ID"
    )
    carts: Dict[str, Cart] = Field(
        default={},
        description="Active/checked-out carts indexed by Cart ID"
    )
    cart_items: Dict[str, CartItem] = Field(
        default={},
        description="Line items indexed by item ID"
    )
    orders: Dict[str, Order] = Field(
        default={},
        description="Immutable orders indexed by Order ID"
    )
    current_time: str = Field(
        default="2025-04-11T00:00:00Z",
        description="Current simulation time in ISO 8601 format"
    )


Scenario_Schema = [Product, Cart, CartItem, Coupon, Customer, Order, ShoppingCartScenario]
