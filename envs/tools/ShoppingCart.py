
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



import uuid
from typing import Dict, List, Optional, Any


class ShoppingCart:
    """A full-featured e-commerce shopping cart environment."""

    def __init__(self):
        """Initialize the shopping cart environment with empty state."""
        self.products: Dict[str, Product] = {}
        self.coupons: Dict[str, Coupon] = {}
        self.customers: Dict[str, Customer] = {}
        self.carts: Dict[str, Cart] = {}
        self.cart_items: Dict[str, CartItem] = {}
        self.orders: Dict[str, Order] = {}
        self.current_time: str = ""
        self._customer_cart: Dict[str, str] = {}

    def load_scenario(self, scenario: dict) -> None:
        """
        Load scenario data into the environment.
        """
        model = ShoppingCartScenario(**scenario)
        self.products = model.products
        self.coupons = model.coupons
        self.customers = model.customers
        self.carts = model.carts
        self.cart_items = model.cart_items
        self.orders = model.orders
        self.current_time = model.current_time
        self._customer_cart = {}

    def save_scenario(self) -> dict:
        """
        Save current state as a scenario dictionary.
        """
        return {
            "products": {pid: p.model_dump() for pid, p in self.products.items()},
            "coupons": {code: c.model_dump() for code, c in self.coupons.items()},
            "customers": {cid: c.model_dump() for cid, c in self.customers.items()},
            "carts": {cid: c.model_dump() for cid, c in self.carts.items()},
            "cart_items": {iid: i.model_dump() for iid, i in self.cart_items.items()},
            "orders": {oid: o.model_dump() for oid, o in self.orders.items()},
            "current_time": self.current_time,
        }

    def create_cart(self, customer_id: str, email: str) -> dict:
        """
        Create a new empty cart for a customer, abandoning any previous active cart.
        """
        if customer_id not in self.customers:
            self.customers[customer_id] = Customer(
                id=customer_id,
                email=email,
                first_name="",
                last_name="",
                billing_address={},
                shipping_address={},
                phone="",
            )
        else:
            self.customers[customer_id].email = email

        if customer_id in self._customer_cart:
            old_cart_id = self._customer_cart[customer_id]
            del self._customer_cart[customer_id]

        cart_id = str(uuid.uuid4())
        cart = Cart(
            id=cart_id,
            status="active",
            currency="USD",
            total_items_price=0,
            total_discount=0,
            total_shipping=0,
            total_tax=0,
            total_price=0,
            created_at=self.current_time,
            updated_at=self.current_time,
        )
        self.carts[cart_id] = cart
        self._customer_cart[customer_id] = cart_id
        return cart.model_dump()

    def get_cart(self, cart_id: str) -> Optional[dict]:
        """
        Retrieve a cart by its ID, or None if not found.
        """
        cart = self.carts.get(cart_id)
        return cart.model_dump() if cart else None

    def list_products(self) -> List[dict]:
        """
        Return all available products.
        """
        return [p.model_dump() for p in self.products.values()]

    def add_cart_item(self, cart_id: str, product_id: str, quantity: int = 1) -> dict:
        """
        Add a product to the cart, increasing quantity if already present.
        """
        cart = self.carts.get(cart_id)
        if not cart or cart.status != "active":
            raise ValueError("Cart not found or not active")

        product = self.products.get(product_id)
        if not product:
            raise ValueError("Product not found")

        existing_item = None
        for item in self.cart_items.values():
            if item.cart_id == cart_id and item.product_id == product_id:
                existing_item = item
                break

        new_quantity = (existing_item.quantity if existing_item else 0) + quantity
        if product.stock_quantity < new_quantity:
            raise ValueError("Insufficient stock")

        if existing_item:
            existing_item.quantity = new_quantity
            existing_item.total_price = existing_item.unit_price * new_quantity
        else:
            item_id = str(uuid.uuid4())
            new_item = CartItem(
                id=item_id,
                cart_id=cart_id,
                product_id=product.id,
                product_name=product.name,
                sku=product.sku,
                unit_price=product.price,
                quantity=quantity,
                total_price=product.price * quantity,
            )
            self.cart_items[item_id] = new_item

        self._recalc_cart_totals(cart)
        cart.updated_at = self.current_time
        return cart.model_dump()

    def update_cart_item_quantity(self, cart_id: str, item_id: str, quantity: int) -> dict:
        """
        Update the absolute quantity of a line item; remove if quantity is 0.
        """
        cart = self.carts.get(cart_id)
        if not cart or cart.status != "active":
            raise ValueError("Cart not found or not active")

        item = self.cart_items.get(item_id)
        if not item or item.cart_id != cart_id:
            raise ValueError("Line item not found in this cart")

        if quantity == 0:
            return self.remove_cart_item(cart_id, item_id)

        product = self.products.get(item.product_id)
        if not product or product.stock_quantity < quantity:
            raise ValueError("Insufficient stock")

        item.quantity = quantity
        item.total_price = item.unit_price * quantity
        self._recalc_cart_totals(cart)
        cart.updated_at = self.current_time
        return cart.model_dump()

    def remove_cart_item(self, cart_id: str, item_id: str) -> dict:
        """
        Remove a line item from the cart.
        """
        cart = self.carts.get(cart_id)
        if not cart or cart.status != "active":
            raise ValueError("Cart not found or not active")

        item = self.cart_items.get(item_id)
        if not item or item.cart_id != cart_id:
            raise ValueError("Line item not found in this cart")

        del self.cart_items[item_id]
        self._recalc_cart_totals(cart)
        cart.updated_at = self.current_time
        return cart.model_dump()

    def apply_coupon(self, cart_id: str, coupon_code: str) -> dict:
        """
        Apply a discount coupon to the cart.
        """
        cart = self.carts.get(cart_id)
        if not cart or cart.status != "active":
            raise ValueError("Cart not found or not active")

        if cart.total_discount > 0:
            raise ValueError("A coupon is already applied to this cart")

        coupon = self.coupons.get(coupon_code)
        if not coupon or not coupon.is_active:
            raise ValueError("Invalid or inactive coupon")

        if cart.total_items_price < coupon.minimum_order_amount:
            raise ValueError("Cart total does not meet the minimum order amount for this coupon")

        if coupon.discount_type == "percentage":
            discount = (cart.total_items_price * coupon.discount_value) // 100
        else:
            discount = coupon.discount_value

        cart.total_discount = discount
        self._recalc_cart_totals(cart)
        cart.updated_at = self.current_time
        return cart.model_dump()

    def remove_coupon(self, cart_id: str) -> dict:
        """
        Remove the currently applied coupon from the cart.
        """
        cart = self.carts.get(cart_id)
        if not cart or cart.status != "active":
            raise ValueError("Cart not found or not active")

        cart.total_discount = 0
        self._recalc_cart_totals(cart)
        cart.updated_at = self.current_time
        return cart.model_dump()

    def update_customer_info(
        self,
        cart_id: str,
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
        phone: Optional[str] = None,
        billing_address: Optional[Dict[str, str]] = None,
        shipping_address: Optional[Dict[str, str]] = None,
    ) -> dict:
        """
        Update customer details and recalculate shipping cost.
        """
        cart = self.carts.get(cart_id)
        if not cart or cart.status != "active":
            raise ValueError("Cart not found or not active")

        customer_id = None
        for cid, ccart_id in self._customer_cart.items():
            if ccart_id == cart_id:
                customer_id = cid
                break
        if not customer_id:
            raise ValueError("No customer associated with this cart")

        customer = self.customers[customer_id]
        if first_name is not None:
            customer.first_name = first_name
        if last_name is not None:
            customer.last_name = last_name
        if phone is not None:
            customer.phone = phone
        if billing_address is not None:
            customer.billing_address = billing_address
        if shipping_address is not None:
            customer.shipping_address = shipping_address

        needs_shipping = False
        for item in self.cart_items.values():
            if item.cart_id == cart_id:
                product = self.products.get(item.product_id)
                if product and product.requires_shipping:
                    needs_shipping = True
                    break

        if needs_shipping and customer.shipping_address:
            cart.total_shipping = 599
        else:
            cart.total_shipping = 0

        self._recalc_cart_totals(cart)
        cart.updated_at = self.current_time
        return cart.model_dump()

    def checkout(self, cart_id: str) -> dict:
        """
        Complete the purchase, create an order, and update inventory.
        """
        cart = self.carts.get(cart_id)
        if not cart or cart.status != "active":
            raise ValueError("Cart not found or not active")

        cart_line_items = [item for item in self.cart_items.values() if item.cart_id == cart_id]
        if not cart_line_items:
            raise ValueError("Cart is empty")

        customer_id = None
        for cid, ccart_id in self._customer_cart.items():
            if ccart_id == cart_id:
                customer_id = cid
                break
        if not customer_id:
            raise ValueError("No customer associated with this cart")
        customer = self.customers.get(customer_id)
        if not customer or not customer.email:
            raise ValueError("Customer email is required for checkout")

        for item in cart_line_items:
            product = self.products.get(item.product_id)
            if not product or product.stock_quantity < item.quantity:
                raise ValueError(f"Insufficient stock for product {item.product_id}")
            product.stock_quantity -= item.quantity

        taxable_amount = cart.total_items_price - cart.total_discount
        tax = (taxable_amount * 8) // 100
        cart.total_tax = tax
        self._recalc_cart_totals(cart)

        order_id = cart_id
        order = Order(
            id=order_id,
            cart_id=cart_id,
            customer_id=customer_id,
            currency=cart.currency,
            total_items_price=cart.total_items_price,
            total_discount=cart.total_discount,
            total_shipping=cart.total_shipping,
            total_tax=cart.total_tax,
            total_price=cart.total_price,
            line_items=[item.model_dump() for item in cart_line_items],
            created_at=self.current_time,
            status="confirmed",
        )
        self.orders[order_id] = order

        cart.status = "checked_out"
        cart.updated_at = self.current_time

        return order.model_dump()

    def get_order(self, order_id: str) -> Optional[dict]:
        """
        Retrieve an order by its ID, or None if not found.
        """
        order = self.orders.get(order_id)
        return order.model_dump() if order else None

    def _recalc_cart_totals(self, cart: Cart) -> None:
        """
        Recalculate total_items_price and total_price for a cart.
        """
        items = [item for item in self.cart_items.values() if item.cart_id == cart.id]
        cart.total_items_price = sum(item.total_price for item in items)
        cart.total_price = (
            cart.total_items_price
            - cart.total_discount
            + cart.total_shipping
            + cart.total_tax
        )
