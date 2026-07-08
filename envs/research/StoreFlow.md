# StoreFlow — E-Commerce Platform Research Report

## 1. Existing-Environment Analysis

**Domains covered and key environments:**
| Domain | Environment | What It Models |
|--------|-------------|----------------|
| academic | LearnHub | Canvas LMS |
| business | DealFlow | Salesforce CRM |
| code | DevPlatform | GitHub |
| energy | GridFlow | DERM (solar/battery) |
| film | CinemaPro | Movie theater booking |
| finance | PaymentGate, PaymentGateway, PaymentHub, PaymentProcessing, SubManager, SubscriptionManagement | Stripe payments & billing |
| gaming | GameStore | Steam |
| health | HealthBridge | HL7 FHIR EHR |
| ip | DnsManager | AWS Route 53 |
| legal | DocketPro | Legal practice management + e-filing |
| resource | BucketManager, CloudFrontCDN, CloudInfraManager, CloudInfrastructure, CloudVM | AWS S3, CloudFront, EC2 |
| security | IAManager | AWS IAM |
| social_media | SocialConnect | X/Twitter |
| travel | ActivityBooking, CarRental, CarRentalLegacy, CorporateTravelBooking, FlightBooking, FlightHub, HotelBooking, HotelBookingLegacy, RailConnect, TrainBooking, TravelGuard | Travel booking (GDS) |

**Domains with zero coverage:** `agriculture`, `environment`

**Key gap identified:** Despite having a CRM (DealFlow), payment processing (PaymentGate/PaymentHub), and multiple travel-booking systems, there is **no e-commerce platform** — no environment that manages products with variants, multi-location inventory, shopping carts, checkout workflows, order fulfillment, shipping, returns/refunds, discount codes, or customer accounts. This is a massive domain with rich, real-world complexity.

---

## 2. Proposed Research Directions

### Candidate A: **StoreFlow** — E-Commerce Platform (Shopify-inspired)
**Domain:** business / resource  
**Value:** A full e-commerce platform covering products with variants/options, multi-warehouse inventory, shopping cart + checkout, orders with payment capture, fulfillment/shipping, returns/refunds, discount codes/coupons, customer accounts, and collections. This is the single largest gap; it connects naturally to DealFlow (CRM → customers), PaymentGate (payment processing), and BucketManager (product images/media assets).

### Candidate B: **AgriManage** — Farm Management Platform
**Domain:** agriculture  
**Value:** The agriculture domain is entirely empty. A farm management system could cover fields, crops, planting/harvesting schedules, irrigation, equipment, inventory, supplier/order management, and regulatory compliance. Rich complexity with seasonal constraints, soil/weather dependencies, and supply-chain logistics.

### Candidate C: **EnvMonitor** — Environmental Monitoring Platform
**Domain:** environment  
**Value:** The environment domain is also empty. An environmental monitoring system could cover sensors/sampling stations, air/water quality measurements, emissions tracking, compliance reporting, permit management, and alert thresholds with regulatory rules.

### COMMITTED DIRECTION: **StoreFlow** (E-Commerce Platform)
**Why:** The e-commerce domain offers the richest complexity and the most natural cross-entity dependencies:
- Products → Variants → Inventory → Locations forms a deep hierarchy
- Shopping Cart → Checkout → Order → Payment → Fulfillment → Refund is a multi-step lifecycle with state machines at every stage
- Discount codes have stacking rules, minimum-order prerequisites, and entitlement conditions
- Returns have eligibility windows, restocking fees, and disposition rules
- Multi-location inventory introduces allocation, reservation, and transfer logic
- The Shopify API is exceptionally well-documented and provides a realistic foundation
- No existing environment covers any part of this domain, making it the biggest gap

**Name:** StoreFlow  
**Domain:** business

---

## 3. Overview

StoreFlow is a Shopify-inspired e-commerce platform that allows merchants to:
- Manage **Products** with up to 3 customizable **options** (e.g., Size, Color) and 100 **variants** (each combination of option values)
- Track **inventory** across multiple **locations** (warehouses) with per-location stock levels, reservation, and transfer
- Organize products into **collections** (manual and rule-based smart collections)
- Create **discounts** with **price rules** (percentage, fixed-amount, free shipping) and **discount codes** or automatic discounts, with prerequisites (minimum subtotal, customer eligibility) and usage limits
- Manage **customer accounts** with addresses and order history
- Process **orders** through a **checkout** lifecycle: cart → draft order → order → fulfillment → refund
- **Fulfill** orders from selected locations, with tracking, partial fulfillment, and cancellation
- Handle **returns** with eligibility rules, restocking, and refunds
- Configure **shipping** rates (flat, weight-based, price-based, free-shipping)

### Core Resources & Relationships
```
Product ──1:N──> ProductVariant ──1:1──> InventoryItem ──1:N──> InventoryLevel ──N:1──> Location
Product ──N:M──> Collection
Customer ──1:N──> Address
Customer ──1:N──> Order
Order ──1:N──> FulfillmentOrder ──1:N──> Fulfillment
Order ──1:N──> Refund
PriceRule ──1:N──> DiscountCode
PriceRule ──N:M──> Product / ProductVariant / Collection (entitlements)
```

---

## 4. Research Findings

### The Shopify API (REST Admin API)

**Products (shopify.dev/docs/api/admin-rest/latest/resources/product):**
- A product has a `title` (name), `body_html` (description), `vendor`, `product_type`, `status` (active/draft/archived), `tags` (comma-separated, max 250, each 255 chars), `handle` (auto-generated URL slug)
- Products have up to 3 `options` (e.g., Color, Size, Material), each with `name` and `values`
- Products have variants; each variant is a specific combination of option values
- Products belong to collections (manual or smart/rule-based)
- Products can have images; the default variant gets a price of 0.00

**Product Variants (shopify.dev/docs/api/admin-rest/latest/resources/product-variant):**
- Each variant has `price`, `compare_at_price`, `sku`, `barcode`, `weight`, `weight_unit`, `inventory_policy` (deny/continue), `inventory_management` (shopify/null), `requires_shipping`, `taxable`
- Each variant links to an `inventory_item_id` (1:1 relationship)
- Max 100 variants per product
- Option values map to `option1`, `option2`, `option3` fields
- `inventory_quantity` is deprecated; use InventoryLevel API

**Inventory (shopify.dev/docs/api/admin-rest/latest/resources/inventorylevel):**
- `InventoryItem`: represents a physical good; has `sku`, `tracked`, `requires_shipping`, `cost`
- `InventoryLevel`: connects an inventory item to a location with `available` quantity
- `Location`: a warehouse, retail store, or other physical place
- When an order is created, inventory is decremented at the lowest-ID location that stocks the item
- Fulfillment rebalances inventory if fulfillment location differs from decrement location
- Maximum 1000 locations per shop

**Orders (shopify.dev/docs/api/admin-rest/latest/resources/order):**
- Order has `line_items` (with variant_id, quantity, price), `shipping_address`, `billing_address`, `customer`, `financial_status` (pending/authorized/partially_paid/paid/partially_refunded/refunded/voided), `fulfillment_status` (fulfilled/null/partial/restocked)
- Orders have `discount_applications` and `discount_allocations`
- Orders can be created, updated, closed, re-opened, cancelled
- `total_price`, `subtotal_price`, `total_tax`, `total_discounts` computed fields
- `inventory_behaviour` controls how inventory is handled on order creation (bypass/decrement_ignoring_policy/decrement_obeying_policy)
- Cancellation requires a `cancel_reason` (customer/fraud/inventory/declined/other)

**Fulfillments (shopify.dev/docs/api/admin-rest/latest/resources/fulfillment):**
- `FulfillmentOrder` represents a group of items to be fulfilled from one location
- `Fulfillment` represents the completed work; has `tracking_number`, `tracking_url`, `tracking_company`, `line_items`
- `FulfillmentOrder` lifecycle: OPEN → IN_PROGRESS → CLOSED → CANCELLED
- `Fulfillment` status: pending → open → success → cancelled → error → failure
- Fulfillments can be created, cancelled, updated with tracking

**Price Rules & Discounts (shopify.dev/docs/api/admin-rest/latest/resources/pricerule):**
- `PriceRule` defines the discount logic: `target_type` (line_item/shipping_line), `target_selection` (all/entitled), `allocation_method` (each/across), `value_type` (fixed_amount/percentage), `value`, `customer_selection` (all/prerequisite)
- Entitlements: `entitled_product_ids`, `entitled_variant_ids`, `entitled_collection_ids`, `entitled_country_ids`
- Prerequisites: `prerequisite_subtotal_range`, `prerequisite_quantity_range`, `prerequisite_shipping_price_range`, `prerequisite_to_entitlement_quantity_ratio`, `prerequisite_to_entitlement_purchase`
- `usage_limit` (max uses), `once_per_customer` (bool), `starts_at`, `ends_at`
- `DiscountCode` belongs to a `PriceRule`; has `code` (case-insensitive), `usage_count`

**Returns (shopify.dev/docs/api/admin-graphql/latest/mutations/returnProcess):**
- Return lifecycle: REQUESTED → OPEN → CLOSED / CANCELLED
- `ReturnLineItem` with quantity, restock preference
- Disposition: restock, keep, donate, dispose, repair
- Refund can be issued with `financialTransfer.issueRefund`

---

## 5. Entities

### Store
The merchant's shop. A single store context holds configuration.
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| store_id | string | auto prefix `str_` | — | Unique store identifier |
| name | string | 1-255 chars, unique | — | Store name |
| email | string | valid email | — | Store contact email |
| domain | string | 1-255 chars, unique | — | Store domain |
| currency | string | ISO 4217 | "USD" | Default currency |
| money_format | string | 1-50 chars | "${{amount}}" | Display format |
| timezone | string | IANA timezone | "America/New_York" | Store timezone |
| weight_unit | string | "lb", "kg", "oz", "g" | "kg" | Default weight unit |
| created_at | string | ISO 8601 | — | Creation timestamp |

### Product
A sellable item with options that define its variants.
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| product_id | string | auto prefix `prd_` | — | Unique product identifier |
| title | string | 1-255 chars, required | — | Product name |
| body_html | string | max 65536 chars | "" | HTML description |
| vendor | string | 1-255 chars | "" | Manufacturer/supplier name |
| product_type | string | 1-255 chars | "" | Categorization |
| status | string | active/draft/archived | "draft" | Publication state |
| tags | list[string] | max 250 tags, each ≤255 chars | [] | Search/filter tags |
| handle | string | auto-generated from title, 1-255 chars | — | URL-friendly slug |
| published_at | string | ISO 8601, nullable | null | When published |
| options | list[dict] | max 3 options, each with name + values | [] | e.g. [{name: "Color", values: ["Red", "Blue"]}] |
| created_at | string | ISO 8601 | — | Creation timestamp |
| updated_at | string | ISO 8601 | — | Last update timestamp |

### ProductVariant
A specific version of a product defined by option values.
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| variant_id | string | auto prefix `var_` | — | Unique variant identifier |
| product_id | string | FK to Product, required | — | Parent product |
| title | string | auto-generated | — | e.g. "Blue / Large" |
| price | float | >= 0, max 2 decimals | 0.00 | Selling price |
| compare_at_price | float | >= 0, nullable | null | Original/comparison price |
| sku | string | 1-50 chars, nullable | null | Stock-keeping unit |
| barcode | string | 1-50 chars, nullable | null | UPC, ISBN, EAN |
| weight | float | >= 0 | 0 | Weight value |
| weight_unit | string | "lb", "kg", "oz", "g" | "kg" | Weight unit |
| requires_shipping | boolean | — | true | Whether shipping is needed |
| taxable | boolean | — | true | Whether item is taxable |
| inventory_policy | string | "deny" or "continue" | "deny" | Allow purchase when out of stock |
| inventory_management | string | "shopify" or null | "shopify" | Track inventory |
| option1 | string | max 255 chars | "" | First option value |
| option2 | string | max 255 chars, nullable | null | Second option value |
| option3 | string | max 255 chars, nullable | null | Third option value |
| inventory_item_id | string | FK to InventoryItem | — | Backend inventory reference |
| position | integer | 1+ | 1 | Display order |
| created_at | string | ISO 8601 | — | Creation timestamp |
| updated_at | string | ISO 8601 | — | Last update timestamp |

### InventoryItem
A physical good tracked across locations.
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| inventory_item_id | string | auto prefix `inv_` | — | Unique inventory item identifier |
| sku | string | 1-50 chars, nullable | null | Stock-keeping unit |
| tracked | boolean | — | true | Whether inventory is tracked |
| requires_shipping | boolean | — | true | Whether physical shipping needed |
| cost | float | >= 0, nullable | null | Unit cost |
| country_code_of_origin | string | ISO 3166-1 alpha-2, nullable | null | Origin country |
| created_at | string | ISO 8601 | — | Creation timestamp |
| updated_at | string | ISO 8601 | — | Last update timestamp |

### Location
A physical place where inventory is stocked.
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| location_id | string | auto prefix `loc_` | — | Unique location identifier |
| name | string | 1-255 chars | — | Display name |
| address1 | string | 1-255 chars | — | Street address |
| address2 | string | 1-255 chars, nullable | null | Secondary address |
| city | string | 1-100 chars | — | City |
| province | string | 1-100 chars, nullable | null | State/province |
| country_code | string | ISO 3166-1 alpha-2 | — | Country |
| zip | string | 1-20 chars | — | Postal code |
| phone | string | nullable | null | Contact phone |
| is_active | boolean | — | true | Whether location is active |
| created_at | string | ISO 8601 | — | Creation timestamp |

### InventoryLevel
The quantity of an inventory item at a specific location.
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| inventory_item_id | string | FK to InventoryItem | — | The inventory item |
| location_id | string | FK to Location | — | The location |
| available | integer | >= 0 | 0 | Quantity available to sell |
| reserved | integer | >= 0 | 0 | Quantity reserved in open orders |
| incoming | integer | >= 0 | 0 | Quantity expected (in transit) |
| created_at | string | ISO 8601 | — | Creation timestamp |
| updated_at | string | ISO 8601 | — | Last update timestamp |

### Collection
A grouping of products (manual or smart).
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| collection_id | string | auto prefix `col_` | — | Unique collection identifier |
| title | string | 1-255 chars | — | Collection name |
| body_html | string | max 65536 chars | "" | Description |
| handle | string | auto-generated, 1-255 chars | — | URL slug |
| collection_type | string | "manual" or "smart" | "manual" | How products are selected |
| published_at | string | ISO 8601, nullable | null | When published |
| sort_order | string | "alpha-asc", "alpha-desc", "best-selling", "created", "created-desc", "manual", "price-asc", "price-desc" | "manual" | Product ordering |
| rules | list[dict] | for smart collections, max 10 rules | [] | Conditions: {column, relation, condition} |
| created_at | string | ISO 8601 | — | Creation timestamp |
| updated_at | string | ISO 8601 | — | Last update timestamp |

### Customer
A buyer account.
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| customer_id | string | auto prefix `cst_` | — | Unique customer identifier |
| first_name | string | 1-100 chars | — | Given name |
| last_name | string | 1-100 chars | — | Family name |
| email | string | valid email, unique | — | Login email |
| phone | string | E.164, nullable | null | Contact phone |
| accepts_marketing | boolean | — | false | Email marketing consent |
| default_address_id | string | FK to Address, nullable | null | Default shipping/billing address |
| note | string | max 5000 chars | "" | Staff note |
| tax_exempt | boolean | — | false | Tax exemption |
| state | string | "enabled", "disabled", "declined", "invited" | "enabled" | Account state |
| total_spent | float | >= 0, computed | 0 | Lifetime spend |
| orders_count | integer | >= 0, computed | 0 | Number of orders |
| verified_email | boolean | — | true | Whether email is confirmed |
| created_at | string | ISO 8601 | — | Creation timestamp |
| updated_at | string | ISO 8601 | — | Last update timestamp |

### Address
A customer's shipping or billing address.
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| address_id | string | auto prefix `adr_` | — | Unique address identifier |
| customer_id | string | FK to Customer | — | Owning customer |
| address1 | string | 1-255 chars | — | Street address |
| address2 | string | 1-255 chars, nullable | null | Secondary address |
| city | string | 1-100 chars | — | City |
| province | string | 1-100 chars, nullable | null | State/province |
| country_code | string | ISO 3166-1 alpha-2 | — | Country |
| zip | string | 1-20 chars | — | Postal code |
| phone | string | E.164, nullable | null | Phone at this address |
| first_name | string | 1-100 chars, nullable | null | Recipient first name |
| last_name | string | 1-100 chars, nullable | null | Recipient last name |
| is_default | boolean | — | false | Whether this is the default address |

### Order
A customer's purchase request.
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| order_id | string | auto prefix `ord_` | — | Unique order identifier |
| order_number | integer | auto-increment | — | Human-readable order number |
| customer_id | string | FK to Customer, nullable | null | Customer who placed the order |
| email | string | valid email | — | Customer email |
| financial_status | string | "pending", "authorized", "partially_paid", "paid", "partially_refunded", "refunded", "voided" | "pending" | Payment status |
| fulfillment_status | string | "unfulfilled", "partial", "fulfilled", "restocked" | "unfulfilled" | Fulfillment status |
| currency | string | ISO 4217 | "USD" | Order currency |
| subtotal_price | float | >= 0, computed | — | Total before shipping/taxes/discounts |
| total_shipping | float | >= 0, computed | — | Shipping cost |
| total_tax | float | >= 0, computed | — | Total tax |
| total_discounts | float | >= 0, computed | — | Total discounts applied |
| total_price | float | >= 0, computed | — | Grand total |
| shipping_address_id | string | FK to Address, nullable | null | Shipping address |
| billing_address_id | string | FK to Address, nullable | null | Billing address |
| note | string | max 5000 chars | "" | Customer note |
| cancel_reason | string | "customer"/"fraud"/"inventory"/"declined"/"other", nullable | null | Cancellation reason |
| cancelled_at | string | ISO 8601, nullable | null | When cancelled |
| closed_at | string | ISO 8601, nullable | null | When closed |
| created_at | string | ISO 8601 | — | Creation timestamp |
| updated_at | string | ISO 8601 | — | Last update timestamp |

### OrderLineItem
An individual item within an order.
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| line_item_id | string | auto prefix `li_` | — | Unique line item identifier |
| order_id | string | FK to Order | — | Parent order |
| variant_id | string | FK to ProductVariant, nullable | null | Purchased variant |
| product_id | string | FK to Product, nullable | null | Purchased product |
| title | string | 1-255 chars | — | Product title at time of order |
| quantity | integer | 1-9999 | 1 | Quantity ordered |
| price | float | >= 0 | — | Unit price at time of order |
| total_discount | float | >= 0 | 0 | Discount allocated to this line |
| requires_shipping | boolean | — | true | Whether line requires shipping |
| taxable | boolean | — | true | Whether line is taxable |
| sku | string | 1-50 chars, nullable | null | SKU at time of order |
| fulfilled_quantity | integer | 0+ | 0 | Quantity already fulfilled |
| created_at | string | ISO 8601 | — | Creation timestamp |

### FulfillmentOrder
A group of items to be fulfilled from one location.
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| fulfillment_order_id | string | auto prefix `flo_` | — | Unique identifier |
| order_id | string | FK to Order | — | Parent order |
| location_id | string | FK to Location | — | Fulfilling location |
| status | string | "open", "in_progress", "closed", "cancelled", "incomplete" | "open" | Current state |
| request_status | string | "unsubmitted", "submitted", "accepted", "rejected" | "unsubmitted" | Fulfillment request state |
| created_at | string | ISO 8601 | — | Creation timestamp |
| updated_at | string | ISO 8601 | — | Last update timestamp |

### Fulfillment
The completed work of shipping items.
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| fulfillment_id | string | auto prefix `ful_` | — | Unique identifier |
| fulfillment_order_id | string | FK to FulfillmentOrder, nullable | null | Source fulfillment order |
| order_id | string | FK to Order | — | Parent order |
| location_id | string | FK to Location | — | Where fulfilled from |
| status | string | "pending", "open", "success", "cancelled", "error", "failure" | "pending" | Current state |
| tracking_number | string | 1-100 chars, nullable | null | Carrier tracking number |
| tracking_url | string | valid URL, nullable | null | Tracking URL |
| tracking_company | string | 1-100 chars, nullable | null | Carrier name |
| line_items | list[dict] | — | [] | Items fulfilled: [{line_item_id, quantity}] |
| created_at | string | ISO 8601 | — | Creation timestamp |
| updated_at | string | ISO 8601 | — | Last update timestamp |

### PriceRule
The logic behind a discount.
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| price_rule_id | string | auto prefix `prr_` | — | Unique identifier |
| title | string | 1-255 chars | — | Internal name |
| target_type | string | "line_item" or "shipping_line" | "line_item" | What the discount applies to |
| target_selection | string | "all" or "entitled" | "all" | Whether limited to entitled items |
| allocation_method | string | "each" or "across" | "each" | How discount is distributed |
| value_type | string | "fixed_amount" or "percentage" | — | Discount type |
| value | float | >= 0, percentage 0-100 | — | Discount amount/percentage |
| customer_selection | string | "all" or "prerequisite" | "all" | Who qualifies |
| prerequisite_subtotal_min | float | >= 0, nullable | null | Minimum order subtotal required |
| prerequisite_quantity_min | integer | >= 1, nullable | null | Minimum item quantity required |
| prerequisite_shipping_price_min | float | >= 0, nullable | null | Minimum shipping price required |
| entitled_product_ids | list[string] | max 100, nullable | [] | Products discount applies to |
| entitled_collection_ids | list[string] | max 100, nullable | [] | Collections discount applies to |
| usage_limit | integer | 1-999999, nullable | null | Max total uses |
| once_per_customer | boolean | — | false | Limit to once per customer |
| starts_at | string | ISO 8601 | — | When discount becomes active |
| ends_at | string | ISO 8601, after starts_at, nullable | null | When discount expires |
| created_at | string | ISO 8601 | — | Creation timestamp |
| updated_at | string | ISO 8601 | — | Last update timestamp |

### DiscountCode
A redeemable code linked to a PriceRule.
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| discount_code_id | string | auto prefix `dsc_` | — | Unique identifier |
| price_rule_id | string | FK to PriceRule | — | Parent price rule |
| code | string | 1-255 chars, case-insensitive unique | — | Redeemable code |
| usage_count | integer | >= 0, computed | 0 | Times redeemed |
| created_at | string | ISO 8601 | — | Creation timestamp |
| updated_at | string | ISO 8601 | — | Last update timestamp |

### Refund
A financial reversal of part or all of an order.
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| refund_id | string | auto prefix `ref_` | — | Unique identifier |
| order_id | string | FK to Order | — | Original order |
| total_refunded | float | >= 0, computed | — | Total amount refunded |
| restock | boolean | — | true | Whether to restock returned items |
| note | string | max 5000 chars | "" | Refund note |
| transactions | list[dict] | — | [] | Payment transactions: [{amount, parent_id}] |
| refund_line_items | list[dict] | — | [] | Line items refunded: [{line_item_id, quantity, restock_type}] |
| created_at | string | ISO 8601 | — | Creation timestamp |

### ReturnRequest
A customer's request to return items (pre-refund).
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| return_request_id | string | auto prefix `rtr_` | — | Unique identifier |
| order_id | string | FK to Order | — | Original order |
| status | string | "requested", "declined", "open", "closed", "cancelled" | "requested" | Return lifecycle state |
| line_items | list[dict] | — | [] | Items to return: [{line_item_id, quantity, reason}] |
| created_at | string | ISO 8601 | — | Creation timestamp |
| updated_at | string | ISO 8601 | — | Last update timestamp |

### ShippingZone / ShippingRate (Reference)
Predefined shipping configuration.
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| shipping_rate_id | string | auto prefix `shr_` | — | Unique identifier |
| name | string | 1-255 chars | — | e.g. "Standard", "Express" |
| price | float | >= 0 | — | Flat rate cost |
| min_weight | float | >= 0, nullable | null | Weight range minimum |
| max_weight | float | >= 0, nullable | null | Weight range maximum |
| min_price | float | >= 0, nullable | null | Subtotal range minimum |
| max_price | float | >= 0, nullable | null | Subtotal range maximum |
| country_codes | list[string] | ISO alpha-2 codes, nullable | null | Applicable countries (null = all) |
| is_free_shipping | boolean | — | false | Whether this is a free shipping rate |

---

## 6. Tools

### Product Management

**create_product** — Creates a new product in `draft` status. Automatically creates one default variant with price=0. If `variants` or `options` are supplied, creates the full variant matrix. Validates: max 3 options, max 100 variants, option values non-empty.
| Param | Type | Default | Description |
|-------|------|---------|-------------|
| title | string | required | Product name (1-255 chars) |
| body_html | string | "" | HTML description |
| vendor | string | "" | Manufacturer/supplier |
| product_type | string | "" | Categorization |
| status | string | "draft" | active/draft/archived |
| tags | list[string] | [] | Max 250 tags |
| options | list[dict] | [] | [{name, values}] |
| variants | list[dict] | [] | [{price, sku, option1, ...}] |
| published | boolean | false | Whether to publish immediately |

**get_product** — Returns full product with variants and options.

**update_product** — Updates mutable fields. Cannot change `options` if variants already exist. Status transitions: draft→active (publishes), active→archived (unpublishes), archived→draft.

**delete_product** — Soft-deletes (sets status=archived). Fails if product has active orders.

**list_products** — Paginated list. Filters: status, vendor, product_type, collection_id, published_at range, created_at range. Fields param for sparse response.

### Variant Management

**create_variant** — Adds a variant to an existing product. Max 100 variants per product. If new option value is introduced, it must match existing option names.
| Param | Type | Default | Description |
|-------|------|---------|-------------|
| product_id | string | required | Parent product |
| price | float | 0.00 | Selling price |
| sku | string | null | Stock-keeping unit |
| barcode | string | null | UPC/EAN/ISBN |
| weight | float | 0 | Physical weight |
| weight_unit | string | "kg" | lb/kg/oz/g |
| option1 | string | required | First option value |
| option2 | string | null | Second option value |
| option3 | string | null | Third option value |
| inventory_policy | string | "deny" | deny/continue |
| requires_shipping | boolean | true | Whether shipping needed |
| taxable | boolean | true | Whether taxable |
| inventory_management | string | "shopify" | shopify/null |

**get_variant** — Returns variant details.

**update_variant** — Updates mutable variant fields.

**delete_variant** — Deletes variant. Fails if variant has any order line items referencing it.

**list_variants** — Lists all variants for a product.

### Inventory & Location Management

**create_location** — Creates a new warehouse/retail location. Max 1000 locations.
| Param | Type | Default | Description |
|-------|------|---------|-------------|
| name | string | required | Location name |
| address1 | string | required | Street address |
| address2 | string | null | Secondary |
| city | string | required | City |
| province | string | null | State/province |
| country_code | string | required | ISO alpha-2 |
| zip | string | required | Postal code |
| phone | string | null | Contact phone |

**get_location** — Returns location details and inventory count.

**list_locations** — Lists all locations.

**get_inventory_level** — Returns available, reserved, incoming for (inventory_item_id, location_id).
| Param | Type | Default | Description |
|-------|------|---------|-------------|
| inventory_item_id | string | required | FK to InventoryItem |
| location_id | string | required | FK to Location |

**set_inventory_level** — Sets the available quantity for an inventory item at a location. If `disconnect_on_zero` is true and quantity is 0, the inventory level is removed.
| Param | Type | Default | Description |
|-------|------|---------|-------------|
| inventory_item_id | string | required | FK to InventoryItem |
| location_id | string | required | FK to Location |
| available | integer | required | >= 0, quantity to set |
| disconnect_on_zero | boolean | false | Remove level if set to 0 |

**adjust_inventory_level** — Increases or decreases available quantity.
| Param | Type | Default | Description |
|-------|------|---------|-------------|
| inventory_item_id | string | required | FK to InventoryItem |
| location_id | string | required | FK to Location |
| adjustment | integer | required | Can be negative (decrease) |
| reason | string | "" | Explanation for the change |

**transfer_inventory** — Moves inventory between locations. Creates a transfer record.
| Param | Type | Default | Description |
|-------|------|---------|-------------|
| inventory_item_id | string | required | Item to transfer |
| from_location_id | string | required | Source location |
| to_location_id | string | required | Destination location |
| quantity | integer | required | 1+, <= available at source |

**list_inventory_levels** — Lists inventory levels for an inventory item across all locations.

### Collection Management

**create_collection** — Creates a manual or smart collection.
| Param | Type | Default | Description |
|-------|------|---------|-------------|
| title | string | required | Collection name |
| body_html | string | "" | Description |
| collection_type | string | "manual" | manual/smart |
| sort_order | string | "manual" | Sort key |
| rules | list[dict] | [] | Smart collection rules [{column, relation, condition}] |
| published | boolean | false | Whether to publish |

**get_collection** — Returns collection with product count.

**update_collection** — Updates collection fields. If changing from manual to smart, existing products are replaced by rule evaluation.

**delete_collection** — Deletes collection. Does not delete products.

**add_product_to_collection** — Adds a product to a manual collection.

**remove_product_from_collection** — Removes a product from a manual collection.

**list_collections** — Paginated list; filters: collection_type, title, published_at.

**list_collection_products** — Returns products in a collection.

### Customer Management

**create_customer** — Creates a new customer account.
| Param | Type | Default | Description |
|-------|------|---------|-------------|
| first_name | string | required | Given name |
| last_name | string | required | Family name |
| email | string | required | Unique email |
| phone | string | null | E.164 format |
| accepts_marketing | boolean | false | Marketing consent |
| verified_email | boolean | true | Whether email verified |
| note | string | "" | Staff note |
| tax_exempt | boolean | false | Tax exemption |

**get_customer** — Returns customer with order summary.

**update_customer** — Updates mutable customer fields.

**list_customers** — Paginated list. Filters: state, email, phone, orders_count range, total_spent range.

**search_customers** — Full-text search across name, email, phone.

**create_customer_address** — Adds address to customer.
| Param | Type | Default | Description |
|-------|------|---------|-------------|
| customer_id | string | required | Owning customer |
| address1 | string | required | Street |
| city | string | required | City |
| country_code | string | required | ISO alpha-2 |
| zip | string | required | Postal code |
| is_default | boolean | false | Set as default |

**list_customer_addresses** — Returns all addresses for a customer.

**set_default_address** — Sets one address as default.

### Order Management

**create_order** — Creates a new order. If `inventory_behaviour` is "decrement_obeying_policy" or "decrement_ignoring_policy", inventory is decremented. Creates FulfillmentOrders automatically. If payment is provided, processes payment capture.
| Param | Type | Default | Description |
|-------|------|---------|-------------|
| line_items | list[dict] | required | [{variant_id, quantity, price?}] |
| customer_id | string | null | Existing customer |
| email | string | null | Customer email |
| shipping_address | dict | null | Shipping address |
| billing_address | dict | null | Billing address |
| financial_status | string | "pending" | pending/authorized/paid |
| inventory_behaviour | string | "bypass" | bypass/decrement_ignoring_policy/decrement_obeying_policy |
| send_receipt | boolean | false | Send confirmation email |
| note | string | "" | Customer note |
| discount_codes | list[string] | [] | Codes to apply |

**get_order** — Returns full order with line items, fulfllments, transactions, refunds.

**update_order** — Updates order note, shipping address, email. Cannot change line items or quantities (must cancel and recreate).

**close_order** — Marks order as closed. Fails if order is already closed or cancelled.

**reopen_order** — Re-opens a closed order.

**cancel_order** — Cancels an order. If `restock` is true, restocks all unfulfilled line items. Requires `cancel_reason`.
| Param | Type | Default | Description |
|-------|------|---------|-------------|
| order_id | string | required | Order to cancel |
| cancel_reason | string | required | customer/fraud/inventory/declined/other |
| restock | boolean | true | Whether to restock inventory |
| email | string | null | Send cancellation notice |
| note | string | "" | Staff note |

**list_orders** — Paginated list. Filters: status (open/closed/cancelled/any), financial_status, fulfillment_status, customer_id, created_at range.

### Fulfillment Management

**create_fulfillment** — Creates a fulfillment for items in a fulfillment order. Requires `location_id` and at least one tracking detail. Fails if fulfillment order is already closed or cancelled. Transitions fulfillment order status accordingly.
| Param | Type | Default | Description |
|-------|------|---------|-------------|
| fulfillment_order_id | string | required | Fulfillment order to act on |
| location_id | string | required | Location fulfilling |
| tracking_number | string | null | Carrier tracking number |
| tracking_company | string | null | Carrier name |
| tracking_url | string | null | Tracking URL |
| notify_customer | boolean | true | Send shipment notification |
| line_items | list[dict] | [] | [{fulfillment_order_line_item_id, quantity}] |

**get_fulfillment** — Returns fulfillment details.

**update_fulfillment_tracking** — Updates tracking information on an existing fulfillment.

**cancel_fulfillment** — Cancels a fulfillment in `pending` or `open` state. Restocks items.

**list_fulfillments** — Lists fulfillments for an order.

**list_fulfillment_orders** — Lists fulfillment orders for an order.

### Discount Management

**create_price_rule** — Creates a price rule defining discount logic.
| Param | Type | Default | Description |
|-------|------|---------|-------------|
| title | string | required | Internal name |
| target_type | string | "line_item" | line_item/shipping_line |
| target_selection | string | "all" | all/entitled |
| allocation_method | string | "each" | each/across |
| value_type | string | required | fixed_amount/percentage |
| value | float | required | Discount amount or percentage |
| customer_selection | string | "all" | all/prerequisite |
| prerequisite_subtotal_min | float | null | Minimum subtotal |
| prerequisite_quantity_min | integer | null | Minimum quantity |
| entitled_product_ids | list[string] | [] | Products discount applies to |
| entitled_collection_ids | list[string] | [] | Collections discount applies to |
| usage_limit | integer | null | Max total redemptions |
| once_per_customer | boolean | false | Once per customer limit |
| starts_at | string | required | When active |
| ends_at | string | null | When expires |

**get_price_rule** — Returns price rule details.

**update_price_rule** — Updates mutable fields. Cannot change usage_limit to a value lower than current usage_count.

**delete_price_rule** — Deletes a price rule and all associated discount codes.

**list_price_rules** — Paginated list. Filters: created_at, starts_at, ends_at.

**create_discount_code** — Creates a discount code linked to a price rule. Code must be unique.
| Param | Type | Default | Description |
|-------|------|---------|-------------|
| price_rule_id | string | required | Parent price rule |
| code | string | required | Case-insensitive, 1-255 chars, unique |

**get_discount_code** — Returns discount code with usage count.

**delete_discount_code** — Deletes discount code.

**list_discount_codes** — Lists discount codes for a price rule.

### Return & Refund Management

**create_return_request** — Creates a return request for items in an order. Validates: order is not cancelled, items are within the return window (default 30 days from fulfillment), items have not already been returned.
| Param | Type | Default | Description |
|-------|------|---------|-------------|
| order_id | string | required | Original order |
| line_items | list[dict] | required | [{line_item_id, quantity, reason}] |

**approve_return** — Approves a return request. Provides shipping label. Status → "open".

**decline_return** — Rejects return request with reason.

**create_refund** — Creates a refund for an order. Optionally restocks items. Can be partial.
| Param | Type | Default | Description |
|-------|------|---------|-------------|
| order_id | string | required | Order to refund |
| refund_line_items | list[dict] | [] | [{line_item_id, quantity, restock_type}] |
| refund_shipping | boolean | false | Whether to refund shipping |
| note | string | "" | Reason for refund |
| restock | boolean | true | Whether to restock items |

**get_refund** — Returns refund details.

**list_refunds** — Lists refunds for an order.

### Shipping

**get_shipping_rates** — Returns available shipping rates for an order based on weight, destination, and subtotal. Reads from the shipping rates reference table.
| Param | Type | Default | Description |
|-------|------|---------|-------------|
| order_id | string | required | Order to get rates for |

---

## 7. Complexity Design

### Resource Lifecycles & State Machines

**Product Status Machine:**
```
draft ──(publish)──> active ──(archive)──> archived
  ^                    |                    |
  └────(duplicate)─────┘                    │
  <──────────(unarchive)────────────────────┘
```
- Transition `draft → active`: Requires at least one variant with price > 0.
- Transition `active → archived`: Fails if product has open orders with unfulfilled items.
- Transition `archived → draft`: Allowed; product is not visible on store.
- Transition `active → draft`: Fails if product has any completed orders (can only go to draft from active if never ordered).

**Order Financial Status Machine:**
```
pending ──(authorize)──> authorized ──(capture)──> paid
  │                         │              │
  └──(void)──> voided       │              ├──(partial refund)──> partially_refunded
                            │              └──(full refund)──> refunded
                            └──(void)──> voided
```
- `pending → authorized`: Payment authorized but not captured.
- `authorized → paid`: Payment captured. Inventory decremented if using decrement_obeying_policy.
- `paid → refunded`: Full refund processed. Inventory restocked if specified. Terminal state.
- `paid → partially_refunded`: Partial refund; further refunds possible.
- `pending → voided`: Payment voided before capture.
- `authorized → voided`: Authorization released.

**Order Fulfillment Status Machine:**
```
unfulfilled ──(partial fulfillment)──> partial ──(remaining fulfilled)──> fulfilled
     │                                       │
     └──────(full fulfillment)───────────────┘
     │
     └──(cancel + restock)──> restocked
```
- `unfulfilled → fulfilled`: All line items fulfilled.
- `unfulfilled → partial`: At least one but not all line items fulfilled.
- `partial → fulfilled`: Remaining items fulfilled.
- `any → restocked`: Order cancelled and all items restocked.

**FulfillmentOrder Status Machine:**
```
open ──(start)──> in_progress ──(complete)──> closed
  │                   │
  └──(cancel)─────────┴──(cancel)──> cancelled
```
- `open`: Ready to be fulfilled.
- `in_progress`: Fulfillment work started.
- `closed`: All items fulfilled.
- `cancelled`: No longer needed (e.g., order cancelled).
- Cannot cancel an `in_progress` fulfillment order if a fulfillment exists; must cancel the fulfillment first.

**Return Status Machine:**
```
requested ──(approve)──> open ──(process)──> closed
    │                      │
    └──(decline)──> declined │
                             └──(cancel)──> cancelled
```
- `requested`: Customer submitted return request.
- `open`: Return approved, customer can ship items back.
- `closed`: Return processed (items restocked/disposed, refund issued).
- `declined`: Return rejected.
- `cancelled`: Return cancelled before processing.

---

### Rules (Condition → Outcome Policies)

**R1 — Price Rule Stacking Governance:** An order may have at most one discount code applied plus at most one automatic discount. If two automatic discounts target the same line items, only the higher-value discount applies. Percentage discounts stack multiplicatively with fixed-amount discounts.

**R2 — Inventory Reservation on Order Creation:** When an order is created with `inventory_behaviour=decrement_obeying_policy`, inventory is decremented only if the variant's `inventory_policy` is not "continue". When `decrement_ignoring_policy` is used, inventory is decremented regardless. If available quantity is insufficient, the order creation fails with an `InsufficientInventory` error.

**R3 — Fulfillment Location Routing:** When an order is created, fulfillment orders are routed to the location that has the lowest ID among those with sufficient available inventory for each line item. If no single location can fulfill all items, multiple fulfillment orders are created splitting by location.

**R4 — Discount Code Uniqueness & Usage Caps:** A discount code is case-insensitive unique across the store. Once `usage_count` reaches `usage_limit`, the code can no longer be applied to new orders. If `once_per_customer` is true, a customer who has already used the code cannot use it again, even on different orders.

**R5 — Customer Account State Restrictions:** A customer with `state=disabled` cannot place new orders (create_order fails). A customer with `state=declined` (payment declined multiple times) can only place pre-paid orders. An `invited` customer can browse but cannot purchase until the invitation is accepted (state transitions to `enabled`).

**R6 — Product Publication & Visibility:** A product with `status=draft` or `status=archived` cannot appear in search results or be added to a cart by new orders. Published products can only be added to orders if `published_at` is not null and is in the past.

**R7 — Return Eligibility Window:** A return request can only be created within 30 calendar days of the fulfillment date. If the order has never been fulfilled (e.g., digital goods), the window is measured from the order creation date. A return for items that have already been refunded is rejected.

**R8 — Shipping Zone Resolution:** When computing shipping rates for an order, the system selects rates where the order's subtotal falls within the rate's `min_price`/`max_price` range, the order's total weight falls within `min_weight`/`max_weight` range, and the destination country is in `country_codes` (or country_codes is null, meaning all countries). If no rates match, a fallback rate is applied at a default price.

**R9 — Subscription-Based Product Restriction (Future):** Products with `requires_shipping=false` and `taxable=false` that have no weight and price 0 are considered "service products" and cannot be added to an order with physical products in the same transaction.

---

### Dependencies (Cross-Entity Checks)

**D1 — Variant Operations Require Valid Product:** Creating, updating, or deleting a variant requires the parent product to exist. If the product is `archived`, variants cannot be created or have their price changed.

**D2 — Inventory Adjustments Require Valid Location & InventoryItem:** Setting or adjusting inventory requires both `inventory_item_id` and `location_id` to reference existing entities. Transfers require sufficient available quantity at the source location.

**D3 — Order Creation Requires Variant Existence & Active Status:** Each `variant_id` in an order's line items must reference an existing, active variant whose parent product is published (active status, published_at in past). Inactive or archived variants are rejected.

**D4 — Fulfillment Requires Order in Non-Cancelled State:** Creating a fulfillment for an order fails if the order's `cancelled_at` is not null, or if the order's `financial_status` is `pending` (unless payment is not required for the items, e.g., price=0).

**D5 — Discount Code Application Requires Valid Price Rule:** Applying a discount code to an order validates that the PriceRule's `starts_at` has passed and `ends_at` (if set) has not passed, `usage_limit` is not reached, and `customer_selection` prerequisites are met. Free shipping discount codes can only apply if `target_type=shipping_line`.

**D6 — Refund Requires Paid Status:** A refund can only be created against an order with `financial_status=paid` or `financial_status=partially_refunded`. Refunding more than the remaining unrefunded amount (total_price - sum of previous refunds) fails.

**D7 — Collection Product Addition Requires Manual Collection Type:** `add_product_to_collection` fails if the collection's `collection_type` is "smart". Smart collections evaluate rules dynamically and do not support manual product assignment.

**D8 — Return Request Requires Fulfilled Items:** A return request for a line item fails if the line item's `fulfilled_quantity` is 0 (item was never fulfilled). The maximum returnable quantity per line item is `fulfilled_quantity` minus any previously returned quantity.

---

### Constraints (Field-Level or Structural Limits)

**C1 — Product Variant Limit:** Each product can have at most 3 options (defined as `option1`, `option2`, `option3` on variants) and at most 100 variants. Creating an option that would generate more than 100 variants fails.

**C2 — Maximum Product Tags:** A product can have at most 250 tags. Each tag is limited to 255 characters.

**C3 — Inventory Level Non-Negativity:** The `available` field on an InventoryLevel can never be negative. Any operation that would result in negative available inventory is rejected unless the variant's `inventory_policy` is "continue".

**C4 — Order Line Item Quantity Ceiling:** A single line item in an order cannot have `quantity` > 9999. An order cannot have more than 500 line items.

**C5 — Price Decimal Precision:** All monetary values (price, total_price, etc.) are limited to 2 decimal places. Percentage discount values can have up to 2 decimal places.

**C6 — Discount Code Uniqueness:** Discount codes are case-insensitive unique across the entire store. Creating a code that differs only in case from an existing code fails.

**C7 — Fulfillment Order Cancellation Guard:** A FulfillmentOrder with `status=closed` cannot be cancelled. A FulfillmentOrder with `status=in_progress` can only be cancelled if no fulfillments exist against it.

**C8 — Maximum Locations:** A store cannot have more than 1000 locations.

**C9 — Price Rule Duration Constraint:** `ends_at` on a PriceRule must be after `starts_at`. A PriceRule cannot be deleted if `usage_count` > 0.

**C10 — Customer Email Uniqueness:** Customer email must be unique across the store. Attempting to create a customer with an existing email returns `DuplicateEmailError`.

---

## 8. Reference Data

### Product Types (picklist)
Electronics, Clothing, Home & Garden, Books, Sports, Toys, Food & Beverages, Health & Beauty, Automotive, Office Supplies, Pet Supplies, Jewelry, Music, Software, Digital Downloads, Services, Other

### Tags (sample)
new_arrival, best_seller, on_sale, clearance, seasonal, eco_friendly, handmade, limited_edition, pre_order, back_in_stock, exclusive, bundle, gift_wrap, organic, vegan

### Smart Collection Rule Columns & Relations
| Column | Allowed Relations | Description |
|--------|-------------------|-------------|
| title | contains, not_contains, equals, not_equals, starts_with, ends_with | Product title |
| type | equals, not_equals | Product type |
| vendor | equals, not_equals | Vendor name |
| price | greater_than, less_than, equals, not_equals | Variant price |
| tag | contains, not_contains | Product tag |
| weight | greater_than, less_than | Variant weight |
| variant_inventory | greater_than, less_than | Available inventory |
| variant_compare_at_price | greater_than, less_than | Compare-at price |

### Countries (shipping zones)
US, CA, GB, DE, FR, IT, ES, AU, JP, BR, MX, IN, CN, KR, NL, SE, CH, NO, DK, FI, BE, AT, IE, PT, PL, SG, HK, NZ, AE, SA, IL, ZA, AR, CL, CO

### Shipping Rates (sample)
| Name | Price | Conditions |
|------|-------|-----------|
| Standard (5-8 business days) | $5.99 | subtotal < $50, weight < 5kg |
| Express (2-3 business days) | $14.99 | weight < 5kg |
| Overnight (1 business day) | $29.99 | weight < 2kg |
| Free Economy (7-12 business days) | $0.00 | subtotal >= $50 |
| International Standard | $12.99 | non-US destinations, weight < 2kg |
| International Express | $29.99 | non-US destinations, weight < 5kg |

### Sample Products (10 products for seeding)
1. "Classic Cotton T-Shirt" — Clothing, vendor: FashionWear, price $29.99, variants: S/M/L/XL in Black/White/Navy
2. "Wireless Bluetooth Headphones" — Electronics, vendor: SoundPro, price $89.99, one variant
3. "Organic Green Tea (50 bags)" — Food & Beverages, vendor: TeaHaven, price $12.99
4. "Stainless Steel Water Bottle 750ml" — Home & Garden, vendor: EcoLife, price $24.99, variants: Black/Silver/Green
5. "Yoga Mat Premium 6mm" — Sports, vendor: FitFlex, price $39.99, variants: Purple/Blue/Teal/Black
6. "USB-C Charging Cable 2m" — Electronics, vendor: TechGear, price $9.99, variants: White/Black
7. "Scented Candle - Vanilla Bean" — Home & Garden, vendor: CozyGlow, price $18.99
8. "Leather Wallet RFID Blocking" — Accessories, vendor: LeatherCraft, price $49.99, variants: Brown/Black
9. "Protein Bars Variety Pack (12)" — Food & Beverages, vendor: FitFuel, price $29.99
10. "Board Game - Strategy King" — Toys, vendor: GameCrafters, price $34.99

### Locations (sample)
1. "Main Warehouse" — 100 Industrial Blvd, Portland, OR, US
2. "East Coast Fulfillment" — 50 Commerce Dr, Newark, NJ, US
3. "West Coast Returns Center" — 25 Logistics Way, Los Angeles, CA, US
4. "UK Distribution Hub" — 15 Trade Street, London, GB
5. "Retail Store — Downtown" — 200 Main Street, Portland, OR, US

---

## 9. Sources

| Source | What It Contributed |
|--------|---------------------|
| shopify.dev/docs/api/admin-rest/latest/resources/product | Full Product entity definition (fields, constraints, status machine, options/variants relationship) |
| shopify.dev/docs/api/admin-rest/latest/resources/product-variant | Variant entity definition (price, inventory_policy, weight, SKU, option mapping, max 100 variants) |
| shopify.dev/docs/api/admin-rest/latest/resources/order | Order entity (financial_status, fulfillment_status state machines, cancellation, line_items structure) |
| shopify.dev/docs/api/admin-rest/latest/resources/inventorylevel | InventoryLevel/Location/InventoryItem relationship model, multi-location inventory management |
| shopify.dev/docs/api/admin-rest/latest/resources/fulfillment | Fulfillment and FulfillmentOrder lifecycle (open→in_progress→closed/cancelled) |
| shopify.dev/docs/api/admin-rest/latest/resources/fulfillmentorder | Fulfillment order routing, request_status lifecycle, fulfillment location assignment |
| shopify.dev/docs/api/admin-rest/latest/resources/pricerule | PriceRule entity (target_type, value_type, entitlements, prerequisites, usage limits) |
| shopify.dev/docs/api/admin-rest/latest/resources/discountcode | DiscountCode entity (code uniqueness, usage_count, relationship to PriceRule) |
| shopify.dev/docs/api/admin-graphql/latest/mutations/refundcreate | Refund creation, restocking behavior, partial refund support |
| shopify.dev/docs/api/admin-graphql/latest/mutations/returnProcess | Return lifecycle (requested→open→closed), dispositions, reverse fulfillment |
| shopify.dev/docs/api/admin-graphql/latest/enums/OrderReturnStatus | Order aggregated return status enum |
| shopify.dev/docs/apps/build/orders-fulfillment/returns-apps | Returns lifecycle best practices, eligibility windows, refund processing |
| shopify.dev/docs/api/admin-rest/latest/resources/product-variant | Deprecated inventory_quantity, compare_at_price, barcode, fulfillment_service fields |
| shopify.dev/docs/api/admin-rest/latest/resources/inventoryitem | InventoryItem definition (tracked, requires_shipping, cost, SKU) |
| magento/devdocs inventory architecture | Multi-source inventory model (sources/stocks), reservation system, salable quantity computation |
| woocommerce API data model (synchub.io) | Order status mapping, coupon/discount structure, customer data model, order-item relationship |