# ShoppingCart Environment — Research Report

---

## 1. Gap Analysis

**Current coverage**: No environments exist yet. This is the first environment to be generated.

**The gap**: E-commerce shopping cart functionality is a fundamental component of online retail systems. It provides a comprehensive test case for:
- CRUD operations on cart items
- State management (active cart vs checked out)
- Price calculations with discounts and shipping
- Inventory management
- Order creation from cart

**Why it matters**: Shopping carts are one of the most common web application features. An environment that simulates a full shopping cart lifecycle provides valuable agent training for real-world e-commerce development.

---

## 2. Direction

| Field | Value |
|---|---|
| **Environment name** | `ShoppingCart` |
| **Domain** | `ecommerce` |
| **Description** | A full-featured e-commerce shopping cart environment with product management, cart operations, coupon discounts, and checkout functionality |

---

## 3. Research Findings

### Real-world Systems Studied
- WooCommerce Store API (cart endpoints)
- Shopify (product/order resources)
- Stripe (checkout session states)
- Square (draft/order state)

### Key Insights
1. **Cart Lifecycle**: Carts transition from "active" to "checked_out" state
2. **Line Items**: Cart items reference products with quantity and price snapshots
3. **Totals Calculation**: Subtotal, discounts, shipping, tax, and grand total
4. **Coupon System**: Percentage or fixed amount discounts with minimum order requirements
5. **Checkout Process**: Cart becomes immutable order, inventory decremented

---

## 4. Entity Analysis

### Product
- id, name, description, price (cents), sku, stock_quantity, requires_shipping

### Cart
- id, status (active/checked_out), currency, total_items_price, total_discount, total_shipping, total_tax, total_price, created_at, updated_at

### CartItem
- id, cart_id, product_id, product_name, sku, unit_price, quantity, total_price

### Coupon
- code, discount_type (percentage/fixed_amount), discount_value, minimum_order_amount, is_active

### Customer
- id, email, first_name, last_name, billing_address, shipping_address, phone

### Order
- id, cart_id, customer_id, currency, total_items_price, total_discount, total_shipping, total_tax, total_price, line_items, created_at, status

---

## 5. Tool Analysis

### create_cart(customer_id, email)
- Creates new empty cart with status "active"
- Creates linked Customer entity
- Returns cart object

### get_cart(cart_id)
- Retrieves full cart with line items, coupons, customer info, totals
- Returns null if not found

### list_products()
- Returns all available products
- Products are immutable, loaded via scenario

### add_cart_item(cart_id, product_id, quantity)
- Adds product to cart or increases quantity
- Validates product exists and has sufficient stock
- Recalculates cart totals

### update_cart_item_quantity(cart_id, item_id, quantity)
- Updates quantity to absolute value
- Removes item if quantity is 0
- Validates against stock

### remove_cart_item(cart_id, item_id)
- Removes line item entirely
- Recalculates cart totals

### apply_coupon(cart_id, coupon_code)
- Validates coupon exists, is active, meets minimum order
- Calculates discount (percentage or fixed)
- Updates cart totals

### remove_coupon(cart_id)
- Removes applied coupon
- Resets discount to zero

### update_customer_info(cart_id, first_name, last_name, phone, billing_address, shipping_address)
- Updates customer details
- Calculates shipping if needed

### checkout(cart_id)
- Validates cart is active, has items, has customer email
- Decrements product stock
- Creates immutable Order
- Sets cart status to "checked_out"

### get_order(order_id)
- Retrieves order by ID

---

## 6. Sources

- WooCommerce REST API documentation
- Shopify Admin API reference
- Stripe Checkout Session API
- Square Orders API

---

## 7. Design Decisions

1. **Prices in cents**: Avoid floating point issues
2. **Immutable orders**: Orders are snapshots, not affected by later changes
3. **Scenario loading**: All state enters via load_scenario, no external API calls
4. **Pydantic models**: Type safety and validation for all entities
