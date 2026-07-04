# SubscriptionManagement — Research Report

## 1. Existing-Environment Analysis

**Current coverage by domain:**
| Domain | Environments | Depth |
|--------|-------------|-------|
| **finance** | PaymentProcessing (Stripe-like) | Deep — full lifecycle for charges, refunds, disputes |
| **resource** | CloudInfrastructure (AWS-like) | Deep — VPCs, instances, volumes, snapshots |
| **travel** | ActivityBooking, CarRental, CorporateTravelBooking, FlightBooking, HotelBooking | 5 environments, extremely deep coverage |

**Gaps identified:**

1. **Domain underrepresentation:** Of the 16 available domains, only 3 have environments. Entirely uncovered domains include: `social_media`, `legal`, `health`, `business`, `security`, `ip`, `code`, `energy`, `environment`, `agriculture`, `film`, `gaming`.

2. **Natural counterpart gap:** PaymentProcessing simulates a Stripe-like one-time payment gateway, but Stripe's most powerful and complex product is **Stripe Billing** — its subscription and recurring billing platform. This is the most natural extension of the existing finance environment. In production, Stripe Payments and Stripe Billing are used together; the PaymentProcessing environment provides the payment primitives that a subscription system would consume.

3. **Complexity gap:** Subscriptions introduce challenges absent from one-time payments: recurring billing cycles, proration math for mid-cycle changes, tiered/graduated pricing models, dunning (failed payment recovery), metered/usage-based billing, coupon discount interaction with proration, trial-to-paid conversion, and invoice lifecycle management. This represents a significant step up in complexity from PaymentProcessing.

## 2. Proposed Research Directions

### Candidate Directions

1. **SubscriptionManagement** (domain: `finance`) — A Stripe Billing / Recurly / Chargebee-inspired subscription management platform. Covers products, plans with multiple pricing models (flat, per-seat, tiered, usage-based), subscriptions with state machine (trialing → active → past_due → canceled), coupons/discounts, invoice lifecycle, proration engine, dunning, and metered usage recording. Natural counterpart to PaymentProcessing.

2. **ECommercePlatform** (domain: `business`) — A Shopify-like platform with products, inventory, carts, orders, shipping, returns. Adjacent to PaymentProcessing but not a direct counterpart.

3. **HealthRecords** (domain: `health`) — An EHR/practice management system with patients, appointments, prescriptions, lab results, billing codes. Entirely new domain.

### Committed Direction: **SubscriptionManagement** (domain: `finance`)

**Why:** It is the clear, natural counterpart to PaymentProcessing (Stripe Payments → Stripe Billing). The two systems would interoperate naturally — subscriptions generate invoices that need payment, and PaymentProcessing handles the actual payment execution. The complexity is genuine and deep: proration calculations, tiered pricing math, dunning schedules, coupon/discount interactions with mid-cycle changes, and usage-based billing all model real-world SaaS billing challenges. It also fills a significant gap — recurring billing is one of the most important fintech domains, and no existing environment covers it.

## 3. Overview

**SubscriptionManagement** simulates a Stripe Billing / Recurly / Chargebee-style subscription billing platform. The system lets businesses define **Products** (what they sell) and **Plans** (how much, how often, and via what pricing model). **Customers** subscribe to plans, creating **Subscriptions** that follow a defined state machine through trials, active billing, payment failures, and eventual cancellation. **Coupons** provide discount logic (percentage or fixed amount, with duration controls). **Invoices** are generated at billing cycle boundaries and track line items, taxes, discounts, and payment status. **Usage Records** let metered plans track consumption. A **Proration** engine handles mid-cycle upgrades/downgrades, and a **Dunning** process retries failed payments on a schedule before eventual cancellation.

### Core Resources and Relationships

```
Customer ── owns ──> Subscription ── generates ──> Invoice
                         │                              │
                    has items                      has line items
                         │                              │
               SubscriptionItem ── priced via ──> Price (part of Plan)
                         │
               [if metered] UsageRecord

Customer <── applies ── Coupon (discount)
Coupon ── applies to ──> Subscription or Invoice

Plan ── belongs to ──> Product
Plan ── has ──> Prices (per-currency)
Plan ── can have ──> AddOns
```

## 4. Research Findings

### Stripe Billing (Primary Source)

**Products & Prices (Plans)** — Stripe's modern Billing API uses Products (what you sell) and Prices (how much and how often). Legacy Plans API still exists. Prices can be:
- **`one_time`** or **`recurring`** (with interval: day/week/month/year and interval_count)
- **`billing_scheme`**: `per_unit` (flat rate) or `tiered`
- **`tiers_mode`**: `volume` (single tier price applies to all units) or `graduated` (each bracket priced separately)
- **`usage_type`**: `licensed` (pre-paid quantity) or `metered` (post-paid usage)
- **`transform_quantity`**: divide/round usage for per-seat models

**Subscription Lifecycle** — Statuses: `incomplete` → `incomplete_expired` | `trialing` → `active` ↔ `past_due` → `canceled` | `unpaid` | `paused`
- A subscription has **items** (SubscriptionItem), each linking to a Price with a quantity
- `collection_method`: `charge_automatically` or `send_invoice`
- `billing_cycle_anchor`: when the first billing period starts
- `cancel_at_period_end`: flag to cancel at natural period end without proration
- `trial_end` / `trial_period_days`: free trial before first charge
- Max 500 active/scheduled subscriptions per customer
- Max 20 subscription items per subscription

**Prorations** — Triggered by: changing items, changing price, changing quantity, adding trial, changing billing_cycle_anchor, setting cancel_at mid-period. Three `proration_behavior` values:
- `create_prorations` (default): creates proration invoice items, only invoices immediately under certain conditions
- `always_invoice`: bills the proration immediately as a new invoice
- `none`: no proration
- Proration calculation: credits unused time on old price, charges for remaining time on new price. Granularity: down to the second by default.
- Proration invoice items have `discountable=false` — discounts are embedded in the proration amount, not applied separately.

**Coupons** — Can be `percent_off` or `amount_off` (with currency). Duration: `once`, `forever`, or `repeating` (with `duration_in_months`). Optional: `max_redemptions`, `redeem_by`, `applies_to` (specific products).
- Applied at subscription or invoice level
- `duration=once` coupon is consumed on first invoice and then removed from subscription.discounts
- Discounts changing alone (without item/quantity changes) does NOT trigger prorations

**Invoices** — Status: `draft` → `open` → `paid` | `uncollectible` | `void`
- Generated automatically by subscriptions at period boundaries
- `lines`: array of line items (pending invoice items, subscription items, prorations)
- `amount_due`, `amount_paid`, `amount_remaining`, `total`, `subtotal`
- `auto_advance`: whether Stripe auto-finalizes and attempts payment
- `hosted_invoice_url`: customer-facing payment page

**Usage-Based (Metered) Billing** — Usage Records created against a SubscriptionItem with `quantity`, `timestamp`, `action` (`increment` or `set`). Timestamp must be within current billing period. Stripe sums usage across billing period and invoices at period end.

**Dunning / Smart Retries** — Stripe automatically retries failed subscription payments. Smart Retries use ML to find optimal retry times. Configurable retry schedules (e.g., 1 day, 3 days, 7 days, then cancel). Recovery includes email notifications and card updater.

**Subscription Schedules** — Allow defining phases (up to 10) that automatically transition over time (e.g., 3 months at 50% off, then full price). Each phase can have its own items, coupons, and proration_behavior.

### Recurly / Chargebee (Supporting Sources)

- Plans can have **add-ons** (optional extra charges attached to a subscription)
- **Ramp pricing**: price changes over time on a predefined schedule
- **Price segments**: market/currency-specific pricing without creating new plans
- **Dunning campaigns**: configurable retry schedules with different escalation rules
- **Credit prorations**: negative invoice items for downgrades, with reconciliation against original debits
- **Multi-frequency billing**: different items on a subscription can have different billing periods

### System Design Insights

- Plans should be **immutable** after use (new price = new plan) — prevents historical invoice inconsistencies
- Invoices are **historical records** — never edited after finalization
- The billing engine is a **state machine** with scheduled jobs for period boundaries
- Proration uses the **Strategy pattern** — different algorithms for different billing modes
- Idempotency is critical for charge processing to prevent double-charging

## 5. Entities

### Product
**Purpose:** Represents a good or service that can be sold via subscription.
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| product_id | string | prefix `prod_`, auto-generated | — | Unique identifier |
| name | string | max 200 chars | — | Display name for the product |
| description | string | max 500 chars | null | Description of the product |
| is_active | boolean | — | true | Whether the product can be used for new plans |
| metadata | dict | max 20 keys | {} | Key-value pairs |
| created_at | string | ISO 8601 | — | Creation timestamp |

### Plan
**Purpose:** Defines a pricing model for a product — how much to charge, how often, and what pricing scheme to use. Immutable after subscription creation.
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| plan_id | string | prefix `plan_`, auto-generated | — | Unique identifier |
| product_id | string | FK to Product | — | The product this plan prices |
| nickname | string | max 100 chars | null | Internal description, not shown to customers |
| currency | string | ISO 4217, lowercase | usd | Currency for all prices |
| interval | string | one of: day, week, month, year | month | Billing frequency |
| interval_count | integer | 1-365 | 1 | Number of intervals between billings |
| billing_scheme | string | per_unit or tiered | per_unit | Pricing calculation method |
| unit_amount | integer | >= 0, nullable | null | Per-unit price in cents (if per_unit) |
| tiers | list[dict] | nullable | null | Tier boundaries [{up_to, unit_amount, flat_amount}] |
| tiers_mode | string | volume or graduated, nullable | null | How tiers are calculated |
| usage_type | string | licensed or metered | licensed | Whether billing is pre-paid or usage-based |
| trial_period_days | integer | 0-730 | 0 | Free trial days before first charge |
| is_active | boolean | — | true | Whether plan can be used for new subscriptions |
| metadata | dict | max 20 keys | {} | Key-value pairs |
| created_at | string | ISO 8601 | — | Creation timestamp |

### AddOn
**Purpose:** An optional extra charge that can be attached to a subscription alongside the base plan (e.g., extra storage, premium support).
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| addon_id | string | prefix `addon_` | — | Unique identifier |
| plan_id | string | FK to Plan | — | The plan this add-on belongs to |
| name | string | max 200 chars | — | Display name |
| unit_amount | integer | >= 0 | — | Price per unit in cents |
| currency | string | ISO 4217 | — | Currency |
| billing_scheme | string | per_unit or tiered | per_unit | Pricing model for this add-on |
| tiers | list[dict] | nullable | null | Tiered pricing structure (if tiered) |
| quantity_default | integer | >= 0 | 1 | Default quantity when added |
| quantity_min | integer | >= 0 | 0 | Minimum quantity |
| quantity_max | integer | nullable | null | Maximum quantity |
| is_active | boolean | — | true | Whether add-on is available |
| created_at | string | ISO 8601 | — | Creation timestamp |

### Customer
**Purpose:** The entity that subscribes to plans and receives invoices.
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| customer_id | string | prefix `cus_` | — | Unique identifier |
| name | string | max 256 chars | — | Full name or business name |
| email | string | max 512 chars | — | Email address |
| phone | string | max 20 chars | null | Phone number |
| balance | integer | — | 0 | Credit balance in cents (positive = credit owed to customer) |
| currency | string | ISO 4217 | usd | Default currency |
| delinquent | boolean | — | false | Whether the customer has an unpaid invoice |
| created_at | string | ISO 8601 | — | Creation timestamp |
| metadata | dict | max 50 keys | {} | Key-value pairs |

### Subscription
**Purpose:** Links a customer to a plan (or plans) with a recurring billing arrangement. The central stateful resource.
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| subscription_id | string | prefix `sub_` | — | Unique identifier |
| customer_id | string | FK to Customer | — | The subscribing customer |
| status | string | enum: incomplete, incomplete_expired, trialing, active, past_due, canceled, unpaid, paused | — | Current lifecycle status |
| currency | string | ISO 4217 | usd | Billing currency |
| collection_method | string | charge_automatically or send_invoice | charge_automatically | How payment is collected |
| billing_cycle_anchor | integer | Unix timestamp | — | Start of the first billing period |
| current_period_start | integer | Unix timestamp | — | Start of current billing period |
| current_period_end | integer | Unix timestamp | — | End of current billing period |
| trial_start | integer | Unix timestamp, nullable | null | When trial started |
| trial_end | integer | Unix timestamp, nullable | null | When trial ends |
| cancel_at_period_end | boolean | — | false | Whether to cancel at period end |
| canceled_at | integer | Unix timestamp, nullable | null | When cancellation occurred |
| ended_at | integer | Unix timestamp, nullable | null | When subscription ended/terminated |
| default_payment_method | string | nullable | null | Default payment method for charges |
| latest_invoice_id | string | FK to Invoice, nullable | null | Most recent invoice generated |
| metadata | dict | max 20 keys | {} | Key-value pairs |
| created_at | string | ISO 8601 | — | Creation timestamp |

### SubscriptionItem
**Purpose:** A single line on a subscription linking a price/quantity to the subscription.
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| item_id | string | prefix `si_` | — | Unique identifier |
| subscription_id | string | FK to Subscription | — | Parent subscription |
| plan_id | string | FK to Plan | — | The plan being subscribed to |
| addon_id | string | FK to AddOn, nullable | null | Add-on if this item is an add-on |
| quantity | integer | >= 0 | 1 | Number of units |
| current_period_start | integer | Unix timestamp | — | Start of billing period for this item |
| current_period_end | integer | Unix timestamp | — | End of billing period for this item |
| metadata | dict | max 20 keys | {} | Key-value pairs |
| created_at | string | ISO 8601 | — | Creation timestamp |

### Coupon
**Purpose:** Discount logic that can be applied to subscriptions or invoices.
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| coupon_id | string | auto-generated readable code | — | Unique identifier (e.g., SUMMER25) |
| name | string | max 40 chars | null | Display name for customers |
| percent_off | float | 0-100, nullable | null | Percentage discount |
| amount_off | integer | >= 0, nullable | null | Fixed amount discount in cents |
| currency | string | ISO 4217, required if amount_off | null | Currency for amount_off |
| duration | string | once, forever, or repeating | once | How long the discount lasts |
| duration_in_months | integer | 1-12, required if repeating | null | Months if duration=repeating |
| max_redemptions | integer | >= 0, nullable | null | Maximum times this coupon can be redeemed |
| redeem_by | integer | Unix timestamp, nullable | null | Expiry date for the coupon |
| times_redeemed | integer | >= 0, auto-tracked | 0 | Number of times used |
| applies_to_products | list[string] | nullable | null | Product IDs this coupon applies to (null = all) |
| is_valid | boolean | — | true | Whether coupon is still valid |
| created_at | string | ISO 8601 | — | Creation timestamp |

### Discount
**Purpose:** Tracks application of a coupon to a specific customer or subscription.
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| discount_id | string | prefix `di_` | — | Unique identifier |
| coupon_id | string | FK to Coupon | — | The coupon applied |
| customer_id | string | FK to Customer, nullable | null | Customer-level discount |
| subscription_id | string | FK to Subscription, nullable | null | Subscription-level discount |
| start_date | integer | Unix timestamp | — | When discount started |
| end_date | integer | Unix timestamp, nullable | null | When discount ends (if duration-limited) |
| coupon_snapshot | dict | — | — | Copy of coupon attributes at time of application |

### Invoice
**Purpose:** A bill generated for a customer, typically by a subscription at period boundaries.
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| invoice_id | string | prefix `in_` | — | Unique identifier |
| customer_id | string | FK to Customer | — | Customer being billed |
| subscription_id | string | FK to Subscription, nullable | null | Subscription that generated this invoice |
| status | string | draft, open, paid, uncollectible, void | draft | Invoice lifecycle status |
| number | string | auto-incrementing | — | Human-readable invoice number |
| currency | string | ISO 4217 | usd | Currency |
| subtotal | integer | — | 0 | Total before discounts and taxes |
| total_discounts | integer | — | 0 | Total discount amount |
| total_taxes | integer | — | 0 | Total tax amount |
| total | integer | — | 0 | Grand total (subtotal - discounts + taxes) |
| amount_due | integer | — | 0 | Amount remaining to be paid |
| amount_paid | integer | — | 0 | Amount already paid |
| amount_remaining | integer | — | 0 | Amount still owed |
| collection_method | string | charge_automatically or send_invoice | charge_automatically | How payment is handled |
| billing_reason | string | subscription_cycle, subscription_create, subscription_update, manual | — | Why this invoice was generated |
| period_start | integer | Unix timestamp | — | Start of billing period |
| period_end | integer | Unix timestamp | — | End of billing period |
| auto_advance | boolean | — | true | Whether to auto-finalize and attempt payment |
| hosted_invoice_url | string | nullable | null | URL for customer payment page |
| invoice_pdf | string | nullable | null | PDF download URL |
| paid_at | integer | Unix timestamp, nullable | null | When invoice was paid |
| voided_at | integer | Unix timestamp, nullable | null | When invoice was voided |
| created_at | string | ISO 8601 | — | Creation timestamp |
| metadata | dict | max 50 keys | {} | Key-value pairs |

### InvoiceLineItem
**Purpose:** An individual line within an invoice, representing a specific charge, credit, or proration.
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| line_item_id | string | prefix `il_` | — | Unique identifier |
| invoice_id | string | FK to Invoice | — | Parent invoice |
| description | string | max 500 chars | — | What this line is for |
| amount | integer | — | 0 | Line amount in cents (can be negative for credits) |
| currency | string | ISO 4217 | usd | Currency |
| quantity | integer | >= 0 | 1 | Unit count |
| unit_amount | integer | — | 0 | Per-unit price |
| period_start | integer | Unix timestamp | — | Service period start for this line |
| period_end | integer | Unix timestamp | — | Service period end for this line |
| is_proration | boolean | — | false | Whether this line is a proration adjustment |
| is_discountable | boolean | — | true | Whether discounts can apply to this line |
| discount_amounts | list[dict] | — | [] | Discount allocations [{discount_id, amount}] |
| plan_id | string | FK to Plan, nullable | null | Plan this line relates to |
| subscription_item_id | string | FK to SubscriptionItem, nullable | null | Subscription item this line relates to |
| type | string | subscription, invoice_item, proration, adjustment | subscription | Category of line item |

### UsageRecord
**Purpose:** Reports customer consumption for metered (usage-based) billing.
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| record_id | string | prefix `mbur_` | — | Unique identifier |
| subscription_item_id | string | FK to SubscriptionItem | — | The metered subscription item |
| quantity | integer | >= 0 | — | Usage quantity |
| timestamp | integer | Unix timestamp, must be within current period | — | When usage occurred |
| action | string | increment or set | increment | How to combine with existing records |
| created_at | string | ISO 8601 | — | Creation timestamp |

### DunningAttempt
**Purpose:** Tracks retry attempts for failed invoice payments.
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| attempt_id | string | prefix `dun_` | — | Unique identifier |
| invoice_id | string | FK to Invoice | — | Invoice being retried |
| subscription_id | string | FK to Subscription | — | Affected subscription |
| attempt_number | integer | 1-based | — | Which retry attempt this is |
| status | string | pending, succeeded, failed | pending | Outcome of the attempt |
| scheduled_at | integer | Unix timestamp | — | When this attempt is scheduled |
| attempted_at | integer | Unix timestamp, nullable | null | When the attempt was made |
| error_code | string | nullable | null | Reason for failure (if any) |
| created_at | string | ISO 8601 | — | Creation timestamp |

## 6. Tools

### Product & Plan Management

**`create_product`** — Creates a new product. Returns Product object.
- Parameters: `name` (string, required), `description` (string, optional), `metadata` (dict, default {})
- Errors: `PRODUCT_NAME_EXISTS` (duplicate name)

**`list_products`** — Lists all active products, optionally filtered.
- Parameters: `is_active` (boolean, optional), `limit` (int, 1-100, default 20), `starting_after` (string, optional)
- Errors: None

**`create_plan`** — Creates a pricing plan for a product. Validates pricing model consistency. Returns Plan object.
- Parameters: `product_id` (string, required), `nickname` (string, optional), `currency` (string, default "usd"), `interval` (string: day/week/month/year, required), `interval_count` (int, default 1), `billing_scheme` (string: per_unit/tiered, default "per_unit"), `unit_amount` (int, required if per_unit), `tiers` (list[dict], required if tiered), `tiers_mode` (string: volume/graduated, required if tiered), `usage_type` (string: licensed/metered, default "licensed"), `trial_period_days` (int, default 0), `metadata` (dict, default {})
- Errors: `INVALID_CURRENCY`, `INVALID_TIER_STRUCTURE` (tiers must be contiguous, last tier must have up_to="inf"), `METERED_REQUIRES_USAGE_TYPE`, `PRODUCT_NOT_FOUND`, `INVALID_INTERVAL`

**`update_plan`** — Updates mutable plan fields. Cannot change pricing fields after any subscription uses this plan. Returns Plan object.
- Parameters: `plan_id` (string, required), `is_active` (boolean, optional), `nickname` (string, optional), `metadata` (dict, optional)
- Errors: `PLAN_LOCKED` (cannot change pricing), `PLAN_NOT_FOUND`

**`list_plans`** — Lists plans, optionally filtered by product.
- Parameters: `product_id` (string, optional), `is_active` (boolean, optional), `limit` (int, 1-100, default 20)
- Errors: None

**`create_addon`** — Creates an add-on for a plan. Returns AddOn object.
- Parameters: `plan_id` (string, required), `name` (string, required), `unit_amount` (int, required), `currency` (string, required), `billing_scheme` (string, default "per_unit"), `tiers` (list[dict], optional), `quantity_default` (int, default 1), `quantity_min` (int, default 0), `quantity_max` (int, optional), `metadata` (dict, default {})
- Errors: `PLAN_NOT_FOUND`, `INVALID_TIER_STRUCTURE`

### Customer Management

**`create_customer`** — Creates a new customer. Returns Customer object.
- Parameters: `name` (string, max 256, required), `email` (string, max 512, required), `phone` (string, max 20, optional), `currency` (string, default "usd"), `metadata` (dict, default {})
- Errors: `INVALID_EMAIL`

**`update_customer`** — Updates customer fields. Returns Customer object.
- Parameters: `customer_id` (string, required), `name`, `email`, `phone`, `metadata` (all optional)
- Errors: `CUSTOMER_NOT_FOUND`

**`retrieve_customer`** — Returns Customer object.
- Parameters: `customer_id` (string, required)
- Errors: `CUSTOMER_NOT_FOUND`

**`list_customers`** — Lists customers with pagination.
- Parameters: `limit` (int, 1-100, default 10), `starting_after` (string, optional), `email` (string, optional)
- Errors: None

### Coupon Management

**`create_coupon`** — Creates a coupon with discount rules. Requires either percent_off or amount_off. Returns Coupon object.
- Parameters: `percent_off` (float, 0-100, optional), `amount_off` (int, optional), `currency` (string, required if amount_off), `name` (string, max 40, optional), `duration` (string: once/forever/repeating, default "once"), `duration_in_months` (int, required if repeating), `max_redemptions` (int, optional), `redeem_by` (int/timestamp, optional), `applies_to_products` (list[string], optional)
- Errors: `MISSING_DISCOUNT_VALUE` (neither percent_off nor amount_off), `BOTH_DISCOUNT_VALUES` (both provided), `INVALID_CURRENCY`

**`update_coupon`** — Updates mutable coupon fields. Returns Coupon object.
- Parameters: `coupon_id` (string, required), `name`, `max_redemptions`, `redeem_by`, `metadata` (all optional)
- Errors: `COUPON_NOT_FOUND`

**`list_coupons`** — Lists coupons with pagination.
- Parameters: `is_valid` (boolean, optional), `limit` (int, 1-100, default 20)
- Errors: None

### Subscription Operations (Core)

**`create_subscription`** — Creates a subscription for a customer on a plan. Generates first invoice (free trial = $0 invoice, otherwise charges immediately if collection_method=charge_automatically). Returns Subscription object.
- Parameters: `customer_id` (string, required), `items` (list[dict], required — [{plan_id, addon_id?, quantity?}]), `currency` (string, default "usd"), `collection_method` (string, default "charge_automatically"), `trial_period_days` (int, default 0), `trial_end` (int/timestamp, optional, overrides trial_period_days), `billing_cycle_anchor` (int/timestamp, optional), `coupon_ids` (list[string], optional), `metadata` (dict, default {})
- Errors: `CUSTOMER_NOT_FOUND`, `PLAN_NOT_FOUND`, `PLAN_INACTIVE`, `ADDON_INVALID_FOR_PLAN`, `MAX_SUBSCRIPTIONS_EXCEEDED` (>500 active per customer), `MAX_ITEMS_EXCEEDED` (>20 items), `INVALID_COUPON`, `COUPON_EXPIRED`, `COUPON_EXHAUSTED`, `METERED_REQUIRES_QUANTITY`, `INVALID_CURRENCY_MISMATCH`

**`update_subscription`** — Changes subscription items, quantity, coupons, or settings. Triggers proration if items/quantity change. Supports proration_behavior parameter. Returns Subscription object.
- Parameters: `subscription_id` (string, required), `items` (list[dict], optional — [{item_id?, plan_id?, addon_id?, quantity?, price?}]), `coupon_ids` (list[string], optional — pass [] to remove coupons), `trial_end` (int or "now", optional), `proration_behavior` (string: create_prorations/always_invoice/none, default "create_prorations"), `collection_method` (string, optional), `cancel_at_period_end` (boolean, optional), `metadata` (dict, optional)
- Errors: `SUBSCRIPTION_NOT_FOUND`, `SUBSCRIPTION_TERMINAL` (canceled/unpaid/expired), `PLAN_NOT_FOUND`, `ADDON_INVALID`, `INVALID_PRORATION_BEHAVIOR`, `INVALID_QUANTITY`

**`cancel_subscription`** — Cancels a subscription. Options: immediately (refunds unused time) or at period end (no proration). Returns Subscription object.
- Parameters: `subscription_id` (string, required), `cancel_at_period_end` (boolean, default false — if false, cancels immediately), `proration_behavior` (string, default "create_prorations" — only if immediate), `metadata` (dict, optional)
- Errors: `SUBSCRIPTION_NOT_FOUND`, `SUBSCRIPTION_ALREADY_CANCELED`

**`retrieve_subscription`** — Returns full Subscription object with items.
- Parameters: `subscription_id` (string, required)
- Errors: `SUBSCRIPTION_NOT_FOUND`

**`list_subscriptions`** — Lists subscriptions with filters.
- Parameters: `customer_id` (string, optional), `status` (string, optional), `plan_id` (string, optional), `limit` (int, 1-100, default 20), `starting_after` (string, optional)
- Errors: None

### Subscription Item Management

**`add_subscription_item`** — Adds a new item (plan/add-on) to an existing subscription. Triggers proration. Returns updated Subscription.
- Parameters: `subscription_id` (string, required), `plan_id` (string, required), `addon_id` (string, optional), `quantity` (int, default 1), `proration_behavior` (string, default "create_prorations")
- Errors: `SUBSCRIPTION_NOT_FOUND`, `ITEM_LIMIT_EXCEEDED`

**`update_subscription_item`** — Changes quantity or price on an item. Triggers proration.
- Parameters: `item_id` (string, required), `quantity` (int, optional), `proration_behavior` (string, default "create_prorations")
- Errors: `ITEM_NOT_FOUND`, `INVALID_QUANTITY`

**`remove_subscription_item`** — Removes an item from a subscription. Triggers proration credit.
- Parameters: `item_id` (string, required), `proration_behavior` (string, default "create_prorations")
- Errors: `ITEM_NOT_FOUND`, `LAST_ITEM` (cannot remove the last item — cancel subscription instead)

### Usage Recording

**`create_usage_record`** — Records usage for a metered subscription item. Returns UsageRecord.
- Parameters: `subscription_item_id` (string, required), `quantity` (int, required), `timestamp` (int, optional, default "now"), `action` (string: increment/set, default "increment")
- Errors: `ITEM_NOT_FOUND`, `ITEM_NOT_METERED`, `TIMESTAMP_OUTSIDE_PERIOD`, `USAGE_RATE_LIMIT_EXCEEDED`

**`get_usage_summary`** — Returns total usage for a subscription item in the current period.
- Parameters: `subscription_item_id` (string, required)
- Returns: `{total_quantity: int, records_count: int, period_start: timestamp, period_end: timestamp}`
- Errors: `ITEM_NOT_FOUND`, `ITEM_NOT_METERED`

### Invoice Operations

**`preview_invoice`** — Previews what the upcoming invoice would look like. Can simulate subscription changes without applying them. Returns Invoice object (prefixed with `upcoming_in_`).
- Parameters: `customer_id` (string, optional), `subscription_id` (string, optional), `items` (list[dict], optional — simulated item changes), `coupon_ids` (list[string], optional), `proration_date` (int/timestamp, optional)
- Errors: `CUSTOMER_NOT_FOUND`, `SUBSCRIPTION_NOT_FOUND`

**`finalize_invoice`** — Finalizes a draft invoice, transitioning it to open. Triggers payment attempt if auto_advance=true. Returns Invoice.
- Parameters: `invoice_id` (string, required)
- Errors: `INVOICE_NOT_FOUND`, `INVOICE_NOT_DRAFT`, `INVOICE_ALREADY_FINALIZED`

**`pay_invoice`** — Attempts to pay an open invoice. Simulates payment with configurable success rate (90%). Returns Invoice.
- Parameters: `invoice_id` (string, required), `payment_method` (string, optional — defaults to customer's default)
- Errors: `INVOICE_NOT_FOUND`, `INVOICE_NOT_OPEN`, `INVOICE_ALREADY_PAID`, `PAYMENT_FAILED`, `NO_PAYMENT_METHOD`

**`void_invoice`** — Voids an open invoice (marks as uncollectible without payment). Returns Invoice.
- Parameters: `invoice_id` (string, required)
- Errors: `INVOICE_NOT_FOUND`, `INVOICE_NOT_OPEN`, `INVOICE_ALREADY_PAID`

**`retrieve_invoice`** — Returns full Invoice object with line items.
- Parameters: `invoice_id` (string, required)
- Errors: `INVOICE_NOT_FOUND`

**`list_invoices`** — Lists invoices with filters.
- Parameters: `customer_id` (string, optional), `subscription_id` (string, optional), `status` (string, optional), `date_from` (string/date, optional), `date_to` (string/date, optional), `limit` (int, 1-100, default 20), `starting_after` (string, optional)
- Errors: None

### Discount Management

**`apply_coupon_to_subscription`** — Applies a coupon to a subscription. Does not trigger proration by itself. Returns Discount object.
- Parameters: `subscription_id` (string, required), `coupon_id` (string, required)
- Errors: `SUBSCRIPTION_NOT_FOUND`, `COUPON_NOT_FOUND`, `COUPON_EXPIRED`, `COUPON_EXHAUSTED`, `COUPON_ALREADY_APPLIED`

**`remove_coupon_from_subscription`** — Removes discount from subscription.
- Parameters: `subscription_id` (string, required), `discount_id` (string, required)
- Errors: `SUBSCRIPTION_NOT_FOUND`, `DISCOUNT_NOT_FOUND`

### Dunning / Payment Recovery

**`get_dunning_attempts`** — Gets the dunning retry history for an invoice.
- Parameters: `invoice_id` (string, required)
- Returns: list of DunningAttempt objects
- Errors: `INVOICE_NOT_FOUND`

**`retry_invoice`** — Manually triggers a retry attempt for a past_due invoice.
- Parameters: `invoice_id` (string, required)
- Errors: `INVOICE_NOT_FOUND`, `INVOICE_NOT_PAST_DUE`, `MAX_RETRIES_EXCEEDED` (after 4 failed attempts)

### Simulation / Admin

**`advance_time`** — Simulates time passing, triggering billing cycle events. Useful for testing trial-to-paid, dunning, and renewal scenarios.
- Parameters: `subscription_id` (string, optional — advance for specific sub), `days` (int, 1-365, required), `process_events` (boolean, default true — whether to generate invoices, process dunning)
- Errors: None (admin-only diagnostic tool)

## 7. Complexity Design

### Subscription State Machine

```
    create (with trial)         trial ends
  ┌────────────────► TRIALING ────────────────┐
  │                                            ▼
  │  create (no trial)                    ACTIVE ◄──────────┐
  │       │                                  │              │
  │       ▼                                  │ manual retry │
  │  INCOMPLETE ──► first invoice paid ──────┘              │
  │       │                                  │              │
  │  23 hrs, no pay                         payment fails   │
  │       ▼                                  ▼              │
  │  INCOMPLETE_EXPIRED [terminal]       PAST_DUE ──────────┘
  │                                  │         │
  │                            retries exhausted   customer pays
  │                                  │         │
  │                                  ▼         └──────► back to ACTIVE
  │                              CANCELED [terminal]
  │                                  │
  │                            UNPAID [terminal, no more invoices]
  │
  cancel_at_period_end=true ──► stays ACTIVE until period_end ──► CANCELED

  ACTIVE ──► cancel immediately ──► (proration credit) ──► CANCELED
```

### Rules

1. **Plan Immutability Rule:** Once a subscription references a plan, the plan's pricing fields (unit_amount, tiers, billing_scheme, interval, interval_count, currency, usage_type) cannot be modified. New pricing requires a new plan. This ensures historical invoices remain accurate.

2. **Trial-to-Paid Conversion:** When a trial ends, if the customer has no default payment method, the subscription enters `paused` status instead of `active`. It stays paused, not generating invoices, until a payment method is attached and the subscription is explicitly resumed.

3. **Coupon Duration Enforcement:** A `duration=once` coupon is consumed on the first invoice it applies to and automatically removed from the subscription. A `duration=repeating` coupon applies for exactly `duration_in_months` months of invoices, then is removed. A `duration=forever` coupon remains until explicitly removed.

4. **Proration and Discount Rules:** Prorated invoice line items have `is_discountable=false`. The proration amount already reflects the effective discount — discounts are embedded in the proration calculation, not applied on top. Only non-proration lines receive separate discount line items.

5. **Dunning Escalation Schedule:** After a payment fails (invoice transitions to open but unpaid), a subscription enters `past_due`. The system schedules 4 retry attempts: Day 1, Day 3, Day 7, Day 14 from the initial failure. If all 4 fail, the subscription transitions to `canceled` (or `unpaid` depending on settings). The invoice remains open.

6. **Metered Billing Post-Paid Model:** For `usage_type=metered` items, the subscription does NOT charge upfront. Usage is accumulated throughout the billing period via UsageRecords. At period end, the invoice line item quantity equals the sum of all usage records for that period, and the customer is billed for actual consumption.

7. **Mid-Period Cancel (Immediate) Proration:** Immediately canceling a subscription mid-period generates a proration credit for unused time. This credit appears as a negative line item on the next invoice. The `proration_behavior` parameter controls whether this credit is invoiced immediately (`always_invoice`) or applied to the next invoice (`create_prorations`).

8. **Coupon Redemption Guard:** A coupon with `max_redemptions` set will reject application once `times_redeemed >= max_redemptions`. A coupon with `redeem_by` set will reject if the current time is past that timestamp. A coupon with `applies_to_products` will only apply if the subscription's plan's product is in that list.

9. **Item Limit:** A subscription cannot exceed 20 SubscriptionItems (plans + add-ons combined). Attempting to add an item beyond this limit fails with `ITEM_LIMIT_EXCEEDED`.

10. **Last Item Guard:** A subscription must have at least one item. Attempting to remove the last item fails with `LAST_ITEM`. The user must cancel the subscription instead.

### Dependencies

- **create_subscription** must check: customer exists, plan exists and is_active, items don't exceed max 20, coupon exists and is_valid and not expired and not exhausted and product-scope matches (if applies_to_products is set), trial_period_days ≤ 730, metered items must have quantity=0 (usage is post-paid).
- **update_subscription** with items change: if items/quantity changed AND proration_behavior is not "none", the system must recompute the current billing period's charges. It calculates: (remaining days / total days) × unit_amount × quantity for old items and new items, generating proration line items (negative credit + positive charge).
- **pay_invoice** depends on: invoice status must be "open", invoice must have amount_due > 0 (or it's already considered paid), subscription must not be in terminal state. Payment reduces amount_remaining. If amount_remaining reaches 0, transitions subscription from past_due back to active.
- **finalize_invoice** depends on: invoice must be "draft". After finalization, if auto_advance=true AND collection_method=charge_automatically, immediately attempts payment. If payment fails, invoice stays "open" and subscription transitions to "past_due" (dunning begins).
- **create_usage_record** depends on: subscription_item exists, item's plan has usage_type=metered, timestamp is within the item's current_period_start and current_period_end, subscription is active or trialing (not past_due/canceled).
- **cancel_subscription** (immediate): generates proration for unused time. If proration_behavior=always_invoice, immediately creates an invoice for the credit. Releases the subscription's items back to available inventory (simulated).
- **apply_coupon_to_subscription** depends on: coupon valid, coupon not expired, coupon not exhausted, coupon's applies_to_products (if set) includes the plan's product, coupon not already applied to this subscription (prevents double-dipping).

### Constraints

- **Field-level:** `name` max 200 chars (Product), `email` max 512 chars (Customer), `metadata` max 50 keys (Customer) or 20 keys (others), `interval_count` max 365 (Plan), `trial_period_days` max 730 (Plan), `quantity` max 9999999 (SubscriptionItem), `percent_off` 0-100 exclusive (Coupon — can't be exactly 0 or 100), `amount_off` min 1 cent (Coupon), customer balance max ±99999999 cents.
- **Structural:** A Customer can have max 500 active subscriptions. A Subscription can have max 20 items. A Plan's tiers must be contiguous with increasing `up_to` values and the last tier must have `up_to="inf"`. An Invoice cannot be modified after finalization (immutable historical record). A Product must have at least one active Plan to be listed as available.
- **Currency Consistency:** All items in a single subscription must use the same currency (defined at subscription level from the first plan's currency). A coupon with `amount_off` must have a currency that matches the subscription's currency.
- **Metered/Licensed Separation:** A subscription cannot mix `usage_type=metered` and `usage_type=licensed` items — the entire subscription is one billing mode per the plan's definition. Actually, in Stripe you can mix them, so let's allow it but metered items will always have quantity locked at 0 (quantity is derived from usage records).
- **Proration Date Anchor:** When previewing prorations and then applying them, the same `proration_date` must be used to ensure the calculation matches. If omitted, the system uses the current time (which may drift and cause mismatches).
- **Invoice Auto-Advance Guard:** An invoice with `auto_advance=false` will NOT automatically finalize or attempt payment. The user must explicitly call `finalize_invoice` and then `pay_invoice`. This models Stripe's behavior for manual invoicing workflows.

## 8. Reference Data

### Products
| product_id | name | description |
|-----------|------|-------------|
| prod_pro | Pro Plan | Professional tier for small teams |
| prod_basic | Basic | Entry-level individual plan |
| prod_enterprise | Enterprise | Full-featured for organizations |
| prod_storage | Storage Add-on | Extra storage space |
| prod_api | API Access | Programmatic access tier |
| prod_premium | Premium | All features including support |
| prod_team | Team Plan | Collaborative team workspace |
| prod_analytics | Analytics Module | Advanced reporting add-on |

### Plans
| plan_id | product_id | nickname | currency | interval | interval_count | unit_amount | billing_scheme | usage_type | trial_period_days |
|---------|-----------|----------|----------|----------|---------------|-------------|---------------|------------|-------------------|
| plan_basic_monthly | prod_basic | Basic Monthly | usd | month | 1 | 999 | per_unit | licensed | 14 |
| plan_basic_yearly | prod_basic | Basic Yearly | usd | year | 1 | 9990 | per_unit | licensed | 14 |
| plan_pro_monthly | prod_pro | Pro Monthly | usd | month | 1 | 2999 | per_unit | licensed | 14 |
| plan_pro_yearly | prod_pro | Pro Yearly | usd | year | 1 | 29990 | per_unit | licensed | 14 |
| plan_enterprise_monthly | prod_enterprise | Enterprise Monthly | usd | month | 1 | 9999 | per_unit | licensed | 0 |
| plan_enterprise_yearly | prod_enterprise | Enterprise Yearly | usd | year | 1 | 99990 | per_unit | licensed | 0 |
| plan_api_metered | prod_api | API Per-Request | usd | month | 1 | 50 | per_unit | metered | 30 |
| plan_team_seat | prod_team | Team Per-Seat | usd | month | 1 | 1500 | per_unit | licensed | 7 |
| plan_storage_tiered | prod_storage | Storage Tiered | usd | month | 1 | 0 | tiered | metered | 0 |
| plan_premium_monthly | prod_premium | Premium Monthly | usd | month | 1 | 4999 | per_unit | licensed | 7 |
| plan_analytics_addon | prod_analytics | Analytics Add-on | usd | month | 1 | 1999 | per_unit | licensed | 0 |

### Tiers for `plan_storage_tiered` (volume mode, graduated)
```
[up_to: 100, unit_amount: 0],          // first 100 GB free
[up_to: 1000, unit_amount: 100],       // 101-1000 GB at $1.00/GB
[up_to: 10000, unit_amount: 80],       // 1001-10000 GB at $0.80/GB
[up_to: "inf", unit_amount: 50]        // >10000 GB at $0.50/GB
```

### AddOns
| addon_id | plan_id | name | unit_amount | quantity_max |
|----------|---------|------|-------------|-------------|
| addon_extra_users | plan_basic_monthly | Additional User | 500 | 10 |
| addon_extra_users | plan_basic_yearly | Additional User | 5000 | 10 |
| addon_extra_users | plan_pro_monthly | Additional User | 500 | 50 |
| addon_extra_users | plan_pro_yearly | Additional User | 5000 | 50 |
| addon_premium_support | plan_pro_monthly | Premium Support | 999 | 1 |
| addon_premium_support | plan_pro_yearly | Premium Support | 9990 | 1 |
| addon_extra_storage | plan_basic_monthly | Extra 10GB Storage | 299 | 5 |
| addon_extra_storage | plan_basic_yearly | Extra 10GB Storage | 2990 | 5 |
| addon_audit_logs | plan_enterprise_monthly | Audit Logs | 0 | 1 |
| addon_audit_logs | plan_enterprise_yearly | Audit Logs | 0 | 1 |

### Coupons
| coupon_id | name | percent_off | amount_off | duration | duration_in_months | max_redemptions | applies_to_products |
|-----------|------|-------------|------------|----------|-------------------|-----------------|---------------------|
| SUMMER25 | Summer Sale 25% | 25.0 | null | once | null | 1000 | null |
| WELCOME10 | Welcome 10% | 10.0 | null | repeating | 3 | null | [prod_basic, prod_pro] |
| ANNUAL50 | Annual 50% Off | 50.0 | null | forever | null | null | null |
| FIVE_OFF | $5 Discount | null | 500 | once | null | 500 | null |
| STARTER20 | Starter 20% | 20.0 | null | forever | null | 100 | [prod_basic] |
| TEAMFRIEND | Team Discount $10 | null | 1000 | once | null | 50 | [prod_team] |
| MIGRATE50 | Migration 50% Year | 50.0 | null | repeating | 12 | 200 | [prod_pro, prod_enterprise] |
| VIP100 | VIP Full Month Free | 100.0 | null | once | null | 10 | null |
| ACADEMIC | Academic 30% Off | 30.0 | null | forever | null | null | null |
| BLACKFRIDAY | Black Friday 40% | 40.0 | null | once | null | 500 | null |

### Invoice Status Transitions (Lookup)
| Current Status | Valid Next Statuses | Conditions |
|---------------|-------------------|------------|
| draft | open, void | Finalization transitions to open. Void transitions to void |
| open | paid, uncollectible, void | Payment transitions to paid. Marking uncollectible. Voiding |
| paid | — | Terminal state |
| uncollectible | void | Can still be voided |
| void | — | Terminal state |

### Subscription Status Transitions (Lookup)
| Current Status | Valid Next Statuses | Trigger |
|---------------|-------------------|---------|
| incomplete | active, incomplete_expired | First invoice paid (→active); 23hr timeout (→incomplete_expired) |
| incomplete_expired | — | Terminal |
| trialing | active, paused, canceled | Trial ends (→active if PM exists, →paused if not); user cancels |
| active | past_due, canceled, trialing | Payment fails (→past_due); user cancels; admin resets to trial |
| past_due | active, canceled, unpaid | Payment succeeds (→active); retries exhausted (→canceled or unpaid) |
| canceled | — | Terminal |
| unpaid | — | Terminal (no more invoices generated) |
| paused | active | Payment method added and resumed |

### Dunning Schedule (Lookup)
| Attempt # | Days After Failure | Action |
|-----------|-------------------|--------|
| 1 | 1 | First retry attempt |
| 2 | 3 | Second retry with email notification |
| 3 | 7 | Third retry with escalation email |
| 4 | 14 | Final retry before cancellation |

## 9. Sources

| URL | Contribution |
|-----|-------------|
| https://docs.stripe.com/products-prices/pricing-models | Four core pricing models (flat rate, per-seat, tiered, usage-based) and how they map to Products and Prices |
| https://docs.stripe.com/api/plans | Plan object definition, create/update/retrieve/list/delete endpoints, all plan fields with constraints and defaults |
| https://docs.stripe.com/api/subscriptions | Full Subscription object definition with all statuses, lifecycle, create/update/cancel operations, items structure, and billing_cycle_anchor mechanics |
| https://docs.stripe.com/api/coupons | Coupon object with percent_off/amount_off, duration (once/forever/repeating), max_redemptions, redeem_by, and applies_to logic |
| https://docs.stripe.com/billing/subscriptions/prorations | Comprehensive guide on proration triggers, calculation logic, proration_behavior values (create_prorations/always_invoice/none), discount+proration interaction, and preview patterns |
| https://docs.stripe.com/api/invoices/object | Full Invoice object definition with statuses (draft/open/paid/uncollectible/void), line items, period tracking, auto_advance, billing_reason, and payment fields |
| https://docs.stripe.com/api/invoice-line-item/object | InvoiceLineItem structure with proration flag, discountable flag, discount_amounts, period, and type categorization |
| https://docs.stripe.com/billing/subscriptions/quantities | Quantity management for subscriptions, multiple items per subscription, transform_quantity for per-seat models |
| https://docs.stripe.com/billing/revenue-recovery/smart-retries | Smart Retries dunning system: ML-driven retry timing, retry schedules, declined payment recovery |
| https://docs.stripe.com/billing/revenue-recovery | Revenue recovery overview: retries, email notifications, card updater, and automation recipes |
| https://docs.stripe.com/api/usage_records | UsageRecord object definition, create with quantity/timestamp/action (increment/set), per-period constraints |
| https://docs.stripe.com/billing/subscriptions/usage-based-legacy/recording-usage | Legacy usage recording: best practices, idempotency, clock drift handling, rate limits |
| https://docs.stripe.com/billing/subscriptions/trials | Trial configuration: trial_end parameter, trial_period_days, trial behavior when payment method missing, trial_will_end events |
| https://docs.stripe.com/api/subscription_items/update | SubscriptionItem update endpoint with quantity, price change, billing_thresholds options |
| https://docs.stripe.com/billing/subscriptions/subscription-schedules | Subscription schedules with phases, phase transition prorations, duration-based phase length |
| https://docs.recurly.com/recurly-subscriptions/docs/add-ons | Add-on entity design: plan-level vs subscription-level, quantity, unit_amount, tiers |
| https://docs.recurly.com/recurly-subscriptions/docs/plans | Recurly plan structure: billing cycles, pricing models (fixed/ramp/usage), price segments |
| https://apidocs.chargebee.com/docs/api/subscriptions | Chargebee subscription lifecycle: states, billing frequencies, item price compatibility, dunning campaigns |
| https://www.techinterview.org/post/3233462880/system-design-subscription-billing-system/ | System design patterns: idempotent charges, state machine design, subscription lifecycle states, billing engine cron job, proration math, dunning retry schedule |
| https://akcoding.com/projects/production-ready-billing-subscription-database-schema/ | Database schema patterns: immutable plans, historical invoices, append-only payments, tenant isolation |
| https://interviewloop.app/learn/low-level-design/161-design-a-subscription-management-system | State pattern for subscription lifecycle, Strategy pattern for proration, dunning with exponential backoff |