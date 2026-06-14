

## 1. Gap Analysis

### What gap I identified and why it matters

The existing catalogue contains two environments: **ShoppingCart** (ecommerce — product browsing, cart management, checkout, order creation) and **PaymentGateway** (finance — one-time payment processing, refunds, disputes). These cover the "buy" and "pay" phases of a transaction. However, there is a massive gap: **recurring revenue management**.

Modern businesses — especially SaaS platforms, subscription boxes, membership sites, and content platforms — don't just process one-off payments. They operate on recurring billing models with complex lifecycles: free trials, monthly/annual plans, upgrades/downgrades, proration, dunning (failed payment retry), usage-based billing, coupons, and credit notes. This is a **natural counterpart** to the PaymentGateway: every business that accepts payments eventually needs recurring billing.

The Stripe Billing ecosystem (one of the world's most widely adopted billing platforms) provides an incredibly rich, well-documented API surface that perfectly fills this gap. It introduces entirely new concepts not covered by the existing environments: subscription state machines, invoice lifecycles, proration mathematics, dunning cycles, usage-based metering, and customer credit balances.

### Why Subscription Billing won over other candidates
- **Travel Booking (Amadeus)**: Rich domain, but the booking flow is more linear (search → price → book → manage) with fewer interconnected state machines. The subscription domain has far richer state transitions and more complex business rules.
- **Order Fulfillment/Shipping**: Natural counterpart to ShoppingCart, but has a simpler lifecycle (assigned → picked → packed → shipped → delivered) compared to subscription billing's deep state machine.
- **Subscription Billing** wins because of its **density of interconnected entities**, **complex state machines**, **real-world relevance**, and **close relationship to the existing PaymentGateway** (they're from the same Stripe ecosystem and often used together).

---

## 2. Direction

- **Name**: `SubscriptionBilling`
- **Domain**: finance
- **Description**: A full-featured subscription billing and recurring payment management environment modeled on the Stripe Billing API. Users can create products and prices (one-time and recurring), manage customers, create subscriptions with multiple items and trial periods, handle plan changes with automatic proration, generate and pay invoices, apply coupons and promotion codes, issue credit notes, manage customer credit balances, and track usage-based billing. Includes realistic subscription state machines (incomplete → trialing → active → past_due → canceled/unpaid), invoice lifecycle (draft → open → paid/uncollectible/void), dunning (payment retry) logic, and proration calculations.

---

## 3. Research Findings

### Key Insight: Stripe Billing is an entire product ecosystem
Stripe Billing is not just a few subscription endpoints — it's a sophisticated system with **reservations**: multiple resource types interacting through strict state machines. The API reference (docs.stripe.com/api) documents over 15 distinct resource types in the Billing category alone.

### Resource hierarchy
The core hierarchy flows: **Products → Prices → Subscriptions → Invoices → Payments**. But the real complexity is in the interconnections:
- A **Subscription** references a **Customer**, contains multiple **SubscriptionItems** (each pointing to a **Price**), and generates **Invoices**
- An **Invoice** contains **InvoiceItems** (from subscription renewals or ad-hoc charges) and can have **Discounts** (from **Coupons**)
- A **CreditNote** adjusts a finalized **Invoice** and can create a **CustomerBalanceTransaction**
- **UsageRecords** report metered usage against **SubscriptionItems** with **prices** that have `usage_type=metered`

### Subscription States (from Stripe API docs)
The subscription status field is an enum with values: `incomplete`, `incomplete_expired`, `trialing`, `active`, `past_due`, `canceled`, `unpaid`, `paused`. The state machine:
- `incomplete` → `active` (payment succeeds) | `incomplete_expired` (no payment within 23h)
- `trialing` → `active` (trial ends, payment succeeds) | `trialing` (trial continues)
- `active` → `past_due` (payment fails) | `active` (continues) | `canceled` (canceled)
- `past_due` → `active` (payment succeeds) | `canceled`/`unpaid` (retries exhausted)
- `canceled` (terminal) | `unpaid` (terminal, no further invoices)

### Invoice States (from Stripe API docs)
The invoice status is: `draft`, `open`, `paid`, `uncollectible`, `void`. The lifecycle:
- `draft` → `open` (finalized, payment pending) | `draft` (deleted)
- `open` → `paid` (payment succeeds) | `uncollectible` (marked bad debt) | `void` (voided)
- `paid` (terminal) | `uncollectible` (terminal) | `void` (terminal)

### Proration (from docs.stripe.com/billing/subscriptions/prorations)
When a subscription is upgraded/downgraded mid-cycle, Stripe calculates prorated credits and charges:
- Unused time on old price → credit
- Remaining time on new price → charge
- Proration uses the current billing period's start/end times
- Can be controlled via `proration_behavior` (create_prorations, always_invoice, none)

### Dunning (from Stripe docs)
When invoice payment fails, Stripe automatically retries based on configured dunning rules (e.g., 3 attempts: 1hr, 12hr, 24hr later). If all attempts fail, the subscription moves to `past_due` and eventually `canceled` or `unpaid`.

### Usage-Based Billing (from Stripe docs)
Subscription items with `usage_type=metered` allow reporting usage via `Usage Records`. The price can use `tiers_mode=graduated` or `volume` for tiered pricing. Usage is reset each billing period.

---

## 4. Entity Analysis

### Product
- **Purpose**: Describes a good or service offered to customers (e.g., "Gold Plan", "Premium")
- **Key fields**:
  - `id` (string) — Unique identifier, prefixed `prod_`
  - `name` (string) — Display name
  - `description` (string, nullable) — Product description
  - `active` (boolean) — Whether the product can be used for new purchases
  - `metadata` (object) — Key-value store
  - `created` (timestamp) — Creation time
  - `type` (enum: `service` or `good`) — Product type
- **Relationships**: Has many Prices; belongs to no other entity (top-level)

### Price
- **Purpose**: Defines the unit cost, currency, and billing cycle for a Product
- **Key fields**:
  - `id` (string) — Unique identifier, prefixed `price_`
  - `product` (string) — ID of the parent Product
  - `active` (boolean) — Whether can be used for new purchases
  - `currency` (string) — Three-letter ISO currency code
  - `unit_amount` (integer, nullable) — Amount in smallest currency unit
  - `type` (enum: `one_time` or `recurring`)
  - `recurring` (object, nullable) — Contains `interval` (day/week/month/year), `interval_count` (integer), `usage_type` (licensed/metered), `trial_period_days` (nullable integer)
  - `billing_scheme` (enum: `per_unit` or `tiered`)
  - `tiers` (array, nullable) — Tiered pricing: `{up_to, unit_amount, flat_amount}`
  - `tax_behavior` (enum: inclusive/exclusive/unspecified)
  - `metadata` (object)
- **Relationships**: Belongs to a Product; used by SubscriptionItems

### Customer
- **Purpose**: Represents a customer who purchases subscriptions
- **Key fields**:
  - `id` (string) — Unique identifier, prefixed `cus_`
  - `email` (string) — Customer email
  - `name` (string, nullable) — Full name
  - `balance` (integer) — Credit/debit balance in smallest currency unit (positive = credit to apply, negative = amount due)
  - `currency` (string, nullable) — Default currency
  - `metadata` (object)
  - `created` (timestamp)
- **Relationships**: Has many Subscriptions, Invoices, CreditNotes; has a Balance derived from CustomerBalanceTransactions

### Subscription
- **Purpose**: A recurring billing agreement for a customer
- **Key fields**:
  - `id` (string) — Unique identifier, prefixed `sub_`
  - `customer` (string) — ID of the Customer
  - `status` (enum: incomplete, incomplete_expired, trialing, active, past_due, canceled, unpaid, paused)
  - `items` (array) — List of SubscriptionItems
  - `current_period_start` (timestamp) — Start of current billing period
  - `current_period_end` (timestamp) — End of current billing period
  - `start_date` (timestamp) — When the subscription started
  - `trial_start` (timestamp, nullable) — Trial period start
  - `trial_end` (timestamp, nullable) — Trial period end
  - `cancel_at` (timestamp, nullable) — Scheduled cancellation date
  - `cancel_at_period_end` (boolean) — Cancel at end of current period
  - `canceled_at` (timestamp, nullable)
  - `ended_at` (timestamp, nullable)
  - `latest_invoice` (string, nullable) — Most recent Invoice ID
  - `collection_method` (enum: charge_automatically, send_invoice)
  - `days_until_due` (integer, nullable) — For send_invoice
  - `default_payment_method` (string, nullable)
  - `metadata` (object)
  - `billing_cycle_anchor` (timestamp) — Date the billing cycle anchors to
  - `proration_behavior` (enum: create_prorations, always_invoice, none)
  - `pause_collection` (object, nullable)
- **State machine** (see Research Findings above)
- **Relationships**: Belongs to a Customer; has many SubscriptionItems; generates Invoices

### SubscriptionItem
- **Purpose**: An individual line item within a Subscription, linking to a Price
- **Key fields**:
  - `id` (string) — prefixed `si_`
  - `subscription` (string) — Parent Subscription ID
  - `price` (object) — The Price object (inline or by reference)
  - `quantity` (integer, nullable) — Number of units
  - `metadata` (object)
  - `current_period_start` (timestamp)
  - `current_period_end` (timestamp)
  - `tax_rates` (array, nullable)
- **Relationships**: Belongs to a Subscription; references a Price

### Invoice
- **Purpose**: Statement of amounts owed by a customer, generated from a Subscription or manually
- **Key fields**:
  - `id` (string) — prefixed `in_` (preview: `upcoming_in_`)
  - `customer` (string) — Customer ID
  - `subscription` (string, nullable) — Related Subscription ID
  - `status` (enum: draft, open, paid, uncollectible, void)
  - `collection_method` (enum: charge_automatically, send_invoice)
  - `currency` (enum)
  - `amount_due` (integer) — Amount due (total minus customer balance)
  - `amount_paid` (integer)
  - `amount_remaining` (integer)
  - `total` (integer) — Total after discounts and taxes
  - `subtotal` (integer) — Total before discounts and taxes
  - `lines` (object) — List of Invoice Line Items
  - `discounts` (array, nullable) — Applied coupon discounts
  - `period_start` (timestamp) — Service period start
  - `period_end` (timestamp) — Service period end
  - `created` (timestamp)
  - `due_date` (timestamp, nullable) — For send_invoice
  - `attempt_count` (integer) — Number of payment attempts
  - `attempted` (boolean) — Whether payment was attempted
  - `next_payment_attempt` (timestamp, nullable)
  - `auto_advance` (boolean) — Whether to auto-advance state
  - `hosted_invoice_url` (string, nullable) — URL for customer payment page
  - `metadata` (object)
  - `status_transitions` (object) — Timestamps for each status change
  - `billing_reason` (enum: subscription_cycle, subscription_create, subscription_update, manual, etc.)
- **State machine**: Draft → (finalize) → Open → (pay) → Paid | Open → (mark_uncollectible) → Uncollectible | Draft/Open → (void) → Void
- **Relationships**: Belongs to a Customer; optionally belongs to a Subscription; has Line Items; can be adjusted by CreditNotes

### InvoiceItem
- **Purpose**: Ad-hoc charges added to an Invoice (used for one-off charges or proration adjustments)
- **Key fields**:
  - `id` (string) — prefixed `ii_`
  - `invoice` (string, nullable) — Invoice ID (null if pending)
  - `customer` (string) — Customer ID
  - `subscription` (string, nullable) — Related Subscription
  - `amount` (integer) — Amount in smallest currency unit
  - `currency` (enum)
  - `description` (string, nullable)
  - `period` (object) — `{start, end}` service period
  - `metadata` (object)
  - `proration` (boolean) — Whether this is from proration
  - `quantity` (integer, nullable)
- **Relationships**: Belongs to Customer; optionally attached to Invoice and/or Subscription

### Coupon
- **Purpose**: A discount configuration (percent-off or amount-off)
- **Key fields**:
  - `id` (string) — Unique identifier
  - `amount_off` (integer, nullable) — Fixed amount discount
  - `percent_off` (float, nullable) — Percentage discount (0-100)
  - `currency` (string, nullable) — Required if amount_off set
  - `duration` (enum: forever, once, repeating)
  - `duration_in_months` (integer, nullable) — Required if duration=repeating
  - `name` (string, nullable) — Display name
  - `valid` (boolean) — Whether the coupon is still valid
  - `max_redemptions` (integer, nullable) — Maximum number of times redeemable
  - `redeem_by` (timestamp, nullable) — Expiration
  - `times_redeemed` (integer) — Counter
  - `metadata` (object)
- **Relationships**: Can be applied to Subscriptions and Invoices

### PromotionCode
- **Purpose**: A customer-facing code linked to a Coupon (e.g., "SUMMER20")
- **Key fields**:
  - `id` (string) — prefixed `promo_`
  - `code` (string) — The customer-facing code
  - `coupon` (object) — The underlying Coupon
  - `active` (boolean)
  - `expires_at` (timestamp, nullable)
  - `max_redemptions` (integer, nullable)
  - `times_redeemed` (integer)
  - `metadata` (object)
- **Relationships**: Belongs to a Coupon; can be redeemed by Customers

### CreditNote
- **Purpose**: Adjusts an invoice's amount after finalization (refund or credit)
- **Key fields**:
  - `id` (string) — prefixed `cn_`
  - `invoice` (string) — The Invoice being credited
  - `customer` (string) — Customer ID
  - `status` (enum: issued, void)
  - `reason` (enum: duplicate, fraudulent, order_change, product_unsatisfactory, nullable)
  - `amount` (integer) — Credit amount
  - `total` (integer) — Total including tax
  - `subtotal` (integer) — Amount excluding tax
  - `currency` (enum)
  - `lines` (object) — Line items being credited
  - `memo` (string, nullable) — Customer-facing note
  - `metadata` (object)
  - `refunds` (array) — Associated refunds (link to PaymentGateway)
  - `customer_balance_transaction` (string, nullable)
  - `type` (enum: pre_payment, post_payment)
- **Relationships**: Belongs to an Invoice and Customer; may link to PaymentGateway refunds; creates CustomerBalanceTransaction

### CustomerBalanceTransaction
- **Purpose**: Represents a change to a customer's credit/debit balance
- **Key fields**:
  - `id` (string) — prefixed `cbtxn_`
  - `customer` (string) — Customer ID
  - `amount` (integer) — Positive = credit, negative = debit
  - `currency` (enum)
  - `type` (enum: adjustment, credit_note, invoice_too_large, invoice_too_small, etc.)
  - `created` (timestamp)
  - `metadata` (object)
  - `credit_note` (string, nullable) — Related CreditNote
  - `invoice` (string, nullable) — Related Invoice
- **Relationships**: Belongs to a Customer; may relate to CreditNote or Invoice

### UsageRecord
- **Purpose**: Reports customer usage for metered billing
- **Key fields**:
  - `id` (string) — prefixed `mbur_`
  - `subscription_item` (string) — SubscriptionItem ID
  - `quantity` (integer) — Units consumed
  - `timestamp` (positive integer) — When usage occurred
  - `action` (enum: increment, set) — How to apply the quantity
  - `metadata` (object)
- **Relationships**: Belongs to a SubscriptionItem

### UsageRecordSummary
- **Purpose**: Aggregated usage for a subscription item period
- **Key fields**:
  - `id` (string)
  - `subscription_item` (string)
  - `period` (object) — `{start, end}`
  - `total_usage` (integer)
  - `invoice` (string, nullable)

---

## 5. Tool Analysis

### Product Tools

| Tool | Description | Key Parameters |
|------|-------------|----------------|
| `create_product(name, description, active, metadata, type)` | Creates a new product | `name` (str, req), `description` (str), `active` (bool, default=true), `type` (enum: service/good, default=service) |
| `update_product(product_id, name, description, active, metadata)` | Updates a product | `product_id` (str, req) |
| `retrieve_product(product_id)` | Retrieves a product | `product_id` (str, req) |
| `list_products(active, limit, starting_after)` | Lists all products | `active` (bool), `limit` (int, 1-100) |
| `delete_product(product_id)` | Deletes a product (if no prices) | `product_id` (str, req) |

### Price Tools

| Tool | Description | Key Parameters |
|------|-------------|----------------|
| `create_price(product, unit_amount, currency, recurring, nickname, active, tax_behavior, metadata, billing_scheme, tiers)` | Creates a price for a product | `product` (str, req), `unit_amount` (int, req unless tiered), `currency` (str, req), `recurring` (dict: {interval, interval_count, usage_type, trial_period_days}) |
| `update_price(price_id, nickname, active, metadata, tax_behavior)` | Updates a price | `price_id` (str, req) |
| `retrieve_price(price_id)` | Retrieves a price | `price_id` (str, req) |
| `list_prices(product, active, currency, type, limit)` | Lists prices; optionally filtered by product | `product` (str), `active` (bool), `type` (one_time/recurring) |

### Customer Tools

| Tool | Description | Key Parameters |
|------|-------------|----------------|
| `create_customer(email, name, balance, currency, metadata)` | Creates a customer | `email` (str, req), `name` (str), `balance` (int, default=0) |
| `update_customer(customer_id, email, name, balance, metadata)` | Updates a customer | `customer_id` (str, req) |
| `retrieve_customer(customer_id)` | Retrieves a customer | `customer_id` (str, req) |
| `list_customers(email, limit)` | Lists customers | `email` (str) for filtering |
| `delete_customer(customer_id)` | Deletes a customer | `customer_id` (str, req) |

### Subscription Tools

| Tool | Description | Key Parameters |
|------|-------------|----------------|
| `create_subscription(customer, items, trial_end, trial_period_days, billing_cycle_anchor, collection_method, days_until_due, default_payment_method, coupon, promotion_code, metadata, payment_behavior, backdate_start_date, cancel_at, cancel_at_period_end)` | Creates a subscription with items | `customer` (str, req), `items` (list of {price, quantity}, req), `trial_period_days` (int), `payment_behavior` (enum) |
| `update_subscription(subscription_id, items, proration_behavior, coupon, promotion_code, metadata, payment_behavior, trial_end)` | Updates a subscription (triggers proration) | `subscription_id` (str, req), `proration_behavior` (enum) |
| `retrieve_subscription(subscription_id)` | Retrieves a subscription | `subscription_id` (str, req) |
| `list_subscriptions(customer, status, limit)` | Lists subscriptions, filtered by customer/status | `status` (enum) |
| `cancel_subscription(subscription_id, invoice_now, prorate)` | Cancels a subscription immediately or at period end | `subscription_id` (str, req) |
| `resume_subscription(subscription_id, billing_cycle_anchor)` | Resumes a paused subscription | `subscription_id` (str, req) |

### Subscription Item Tools

| Tool | Description | Key Parameters |
|------|-------------|----------------|
| `create_subscription_item(subscription, price, quantity, payment_behavior, proration_behavior, metadata)` | Adds an item to existing subscription | `subscription` (str, req), `price` (str, req), `quantity` (int) |
| `update_subscription_item(item_id, price, quantity, payment_behavior, proration_behavior, metadata)` | Updates a subscription item | `item_id` (str, req) |
| `retrieve_subscription_item(item_id)` | Retrieves a subscription item | `item_id` (str, req) |
| `list_subscription_items(subscription, limit)` | Lists items for a subscription | `subscription` (str, req) |
| `delete_subscription_item(item_id, proration_behavior, payment_behavior)` | Removes an item (triggers proration) | `item_id` (str, req) |

### Invoice Tools

| Tool | Description | Key Parameters |
|------|-------------|----------------|
| `create_invoice(customer, subscription, collection_method, days_until_due, metadata, description, auto_advance)` | Creates a draft invoice | `customer` (str, req) |
| `finalize_invoice(invoice_id, auto_advance)` | Finalizes a draft invoice → open | `invoice_id` (str, req) |
| `pay_invoice(invoice_id, payment_method)` | Attempts payment for open invoice → paid | `invoice_id` (str, req) |
| `mark_invoice_uncollectible(invoice_id)` | Marks open invoice as uncollectible | `invoice_id` (str, req) |
| `void_invoice(invoice_id)` | Voids draft or open invoice | `invoice_id` (str, req) |
| `retrieve_invoice(invoice_id)` | Retrieves an invoice | `invoice_id` (str, req) |
| `list_invoices(customer, status, limit)` | Lists invoices | `status` (enum) |
| `upcoming_invoice(customer, subscription)` | Previews upcoming invoice | `customer` (str, req) |
| `send_invoice(invoice_id)` | Sends invoice for manual payment (send_invoice) | `invoice_id` (str, req) |
| `delete_invoice(invoice_id)` | Deletes draft invoice only | `invoice_id` (str, req) |

### Invoice Item Tools

| Tool | Description | Key Parameters |
|------|-------------|----------------|
| `create_invoice_item(customer, amount, currency, invoice, subscription, description, period, metadata)` | Creates an invoice item | `customer` (str, req), `amount` (int, req), `currency` (str, req) |
| `update_invoice_item(item_id, amount, description, metadata)` | Updates an invoice item | `item_id` (str, req) |
| `retrieve_invoice_item(item_id)` | Retrieves an invoice item | `item_id` (str, req) |
| `list_invoice_items(customer, invoice, limit)` | Lists invoice items | `invoice` (str) |
| `delete_invoice_item(item_id)` | Deletes pending invoice item | `item_id` (str, req) |

### Coupon Tools

| Tool | Description | Key Parameters |
|------|-------------|----------------|
| `create_coupon(percent_off, amount_off, currency, duration, duration_in_months, name, max_redemptions, redeem_by, metadata)` | Creates a coupon | `percent_off` (float) **or** `amount_off`+`currency` (required), `duration` (enum, default=once) |
| `update_coupon(coupon_id, name, metadata)` | Updates a coupon (limited fields) | `coupon_id` (str, req) |
| `retrieve_coupon(coupon_id)` | Retrieves a coupon | `coupon_id` (str, req) |
| `list_coupons(created, limit)` | Lists coupons | — |
| `delete_coupon(coupon_id)` | Deletes a coupon | `coupon_id` (str, req) |

### Promotion Code Tools

| Tool | Description | Key Parameters |
|------|-------------|----------------|
| `create_promotion_code(coupon, code, active, max_redemptions, expires_at, metadata)` | Creates a promotion code from a coupon | `coupon` (str, req), `code` (str, auto-generated if omitted) |
| `update_promotion_code(code_id, active, metadata)` | Updates a promotion code | `code_id` (str, req) |
| `retrieve_promotion_code(code_id)` | Retrieves a promotion code | `code_id` (str, req) |
| `list_promotion_codes(coupon, code, active, limit)` | Lists promotion codes | `coupon` (str), `code` (str), `active` (bool) |

### Credit Note Tools

| Tool | Description | Key Parameters |
|------|-------------|----------------|
| `create_credit_note(invoice, reason, amount, memo, metadata)` | Creates a credit note for an invoice | `invoice` (str, req), `reason` (enum), `amount` (int, defaults to invoice total) |
| `update_credit_note(credit_note_id, memo, metadata)` | Updates a credit note's memo/metadata | `credit_note_id` (str, req) |
| `retrieve_credit_note(credit_note_id)` | Retrieves a credit note | `credit_note_id` (str, req) |
| `list_credit_notes(invoice, customer, limit)` | Lists credit notes | `invoice` (str), `customer` (str) |
| `void_credit_note(credit_note_id)` | Voids a credit note (issued → void) | `credit_note_id` (str, req) |

### Customer Balance Tools

| Tool | Description | Key Parameters |
|------|-------------|----------------|
| `create_customer_balance_transaction(customer, amount, currency, description, metadata)` | Creates a manual balance adjustment | `customer` (str, req), `amount` (int, req; positive=credit) |
| `list_customer_balance_transactions(customer, limit)` | Lists balance changes | `customer` (str, req) |

### Usage Record Tools

| Tool | Description | Key Parameters |
|------|-------------|----------------|
| `create_usage_record(subscription_item, quantity, timestamp, action, metadata)` | Records usage for a metered subscription item | `subscription_item` (str, req), `quantity` (int, req), `timestamp` (int, req), `action` (enum: increment/set) |
| `list_usage_record_summaries(subscription_item, limit)` | Lists usage summaries for a subscription item | `subscription_item` (str, req) |

### Subscription Schedule Tools (advanced)

| Tool | Description | Key Parameters |
|------|-------------|----------------|
| `create_subscription_schedule(customer, start_date, end_behavior, phases, metadata)` | Creates a subscription schedule with phases | `customer` (str, req), `phases` (list of phase objects) |
| `cancel_subscription_schedule(schedule_id)` | Cancels a schedule | `schedule_id` (str, req) |
| `release_subscription_schedule(schedule_id)` | Releases a schedule (creates subscription) | `schedule_id` (str, req) |

---

## 6. Sources

| URL | What it contributed |
|-----|-------------------|
| [docs.stripe.com/api/subscriptions](https://docs.stripe.com/api/subscriptions) | Complete Subscription object definition, all subscription CRUD endpoints, status enum, state transitions, create/update/cancel/resume parameters |
| [docs.stripe.com/api/subscriptions/object](https://docs.stripe.com/api/subscriptions/object) | Full Subscription object schema with all fields, example JSON response, billing mode details |
| [docs.stripe.com/api/invoices](https://docs.stripe.com/api/invoices) | Complete Invoice resource — all endpoints (create, finalize, pay, mark_uncollectible, void, send, delete), invoice object attributes, status enum, lifecycle documentation, auto_advance behavior |
| [docs.stripe.com/api/invoices/object](https://docs.stripe.com/api/invoices/object) | Full Invoice object schema, status_transitions, billing_reason enum, collection_method enum |
| [docs.stripe.com/api/prices](https://docs.stripe.com/api/prices) | Price resource — create/update/retrieve/list/search, recurring sub-object, billing_scheme, tiered pricing, type enum (one_time/recurring) |
| [docs.stripe.com/api/plans](https://docs.stripe.com/api/plans) | Plan resource (legacy but still in use), interval enum, product relationship |
| [docs.stripe.com/api/coupons](https://docs.stripe.com/api/coupons) | Coupon resource — percent_off vs amount_off, duration enum (forever/once/repeating), max_redemptions, redeem_by, valid flag |
| [docs.stripe.com/api/credit_notes](https://docs.stripe.com/api/credit_notes) | Credit Note resource — create/update/retrieve/list/void, reason enum, status (issued/void), credit_note_line_item object |
| [docs.stripe.com/api/subscription_items](https://docs.stripe.com/api/subscription_items) | Subscription Item resource — CRUD, price/quantity/subscription relationship, payment_behavior during updates |
| [docs.stripe.com/api/promotion_codes](https://docs.stripe.com/api/promotion_codes) | Promotion Code resource — code/coupon relationship, active/expires_at/max_redemptions |
| [docs.stripe.com/api/customer_balance_transactions](https://docs.stripe.com/api/customer_balance_transactions) | Customer Balance Transaction — type enum, relationship to credit_notes and invoices |
| [docs.stripe.com/api/usage_records](https://docs.stripe.com/api/usage_records) | Usage Record — create with action (increment/set), usage_record_summaries |
| [docs.stripe.com/billing/subscriptions/prorations](https://docs.stripe.com/billing/subscriptions/prorations) | Proration calculation logic, proration_behavior options, credit/charge mechanics |
| [docs.stripe.com/billing/subscriptions/coupons](https://docs.stripe.com/billing/subscriptions/coupons) | How coupons interact with subscriptions and invoices |
| [docs.stripe.com/invoicing/customer/balance](https://docs.stripe.com/invoicing/customer/balance) | Customer credit balance mechanics, automatic application to invoices |
| [docs.stripe.com/api/invoiceitems](https://docs.stripe.com/api/invoiceitems) | Invoice Item resource — ad-hoc charges, proration indicators |
| [docs.stripe.com/api/subscription_schedules](https://docs.stripe.com/api/subscription_schedules) | Subscription Schedule — phases, complex billing patterns |

---

## 7. Design Decisions

### 7.1 Model the modern Prices API (not legacy Plans API)
Stripe now recommends the Prices API over the legacy Plans API. The environment should model Prices as the primary pricing entity. Plans can be optionally included for backward compatibility, represented as a simplified wrapper around a Price.

### 7.2 Subscription creation triggers automatic invoice generation
In the real Stripe API, creating a subscription with `collection_method=charge_automatically` immediately creates and (if `payment_behavior` allows) attempts payment on the first invoice. The environment must simulate this: `create_subscription` should internally create an Invoice, attempt payment, and set the subscription status accordingly (active if payment succeeds, incomplete if it fails).

### 7.3 Include pre-loaded test data
Following the pattern of PaymentGateway (test cards), this environment should include pre-loaded Products and Prices for common scenarios:
- A "Basic" plan ($10/month, licensed)
- A "Premium" plan ($25/month, licensed)
- An "Enterprise" plan ($100/month, licensed)
- A "Metered API" plan ($0.10/request, metered with tiers)
- A "Storage" plan ($5/GB/month, metered)

Also include pre-loaded test customers and a test coupon (e.g., "WELCOME20" = 20% off, forever).

### 7.4 Simulate time-based billing cycles
Subscriptions track `current_period_start` and `current_period_end`. The environment should use a simulated clock that advances on specific tool calls (like `advance_time(days)` or automatically during invoice operations) so that billing cycles, trial periods, and dunning windows can be tested without waiting real time.

### 7.5 Invoice auto-finalization behavior
In real Stripe, invoices with `auto_advance=true` are automatically finalized ~1 hour after creation. The environment should simulate this on a configurable time scale or expose a `process_pending_invoices()` tool that advances all pending draft invoices to open status.

### 7.6 Dunning simulation
When an invoice payment fails, the real Stripe retries based on configured rules. The environment should implement a dunning mechanism with configurable retry schedule (e.g., immediate, 1 day, 3 days, 7 days). Failed retries should transition the Subscription to `past_due` and eventually `canceled`/`unpaid`.

### 7.7 Proration calculation
When a subscription is updated mid-cycle (adding/removing items, changing quantities), the environment must calculate proration:
- Credit for unused portion of old price
- Charge for remaining portion of new price
- Create proration InvoiceItems with `proration=true`
This is one of the most complex and valuable behaviors to simulate.

### 7.8 Integration interface with PaymentGateway
The environment should expose an internal hook where the PaymentGateway environment's payment methods can be used. Invoice payment should attempt to use the customer's default payment method, and the result should determine whether the invoice is paid or requires action. This creates a natural integration path between the two environments.

---

## 8. Complexity Additions

### 8.1 Strict state machine enforcement with validation errors
Beyond the real API's behavior, the environment should enforce state transitions with clear error messages:
- Attempting to pay an already-paid invoice → error: "Invoice is already paid."
- Attempting to cancel an already-canceled subscription → error: "Subscription is already canceled."
- Attempting to delete an invoice that isn't in `draft` status → error: "Only draft invoices can be deleted."
- Attempting to add items to a `canceled` subscription → error: "Cannot modify a canceled subscription."

These guardrails increase the pedagogical value by teaching correct API usage.

### 8.2 Realistic error codes and messages
Following Stripe's error format, errors should include:
```json
{
  "type": "invalid_request_error",
  "code": "subscription_canceled",
  "message": "This subscription has already been canceled.",
  "param": "id",
  "status": 400
}
```

### 8.3 Proration edge cases
- **Zero-amount proration**: When old price and new price have the same unit amount and same quantity, no proration invoice items should be created.
- **Negative credits**: If a customer has more credit than the invoice total, the invoice should be marked as paid with amount_due=0, and excess credit should remain in the customer balance.
- **Rounding**: Proration amounts should be integer (smallest currency unit) with proper rounding. For example, a $10/month plan canceled 15 days into a 30-day month should credit $5.00 (not $4.99999).

### 8.4 Concurrent modification prevention
Each entity should have a `metadata` field. Additionally, the subscription's `latest_invoice` field should be automatically maintained — when a new invoice is generated, this field updates. This allows verification of the subscription-invoice relationship.

### 8.5 Pagination simulation
List operations (list_subscriptions, list_invoices, etc.) should support pagination with `limit`, `starting_after`, and `has_more` in responses, mirroring the real Stripe API.

### 8.6 Coupon redemption limits and expiration
Coupons should track `times_redeemed` and enforce `max_redemptions` — once the limit is reached, new applications of the coupon should fail. Similarly, `redeem_by` should be checked — expired coupons cannot be applied.

### 8.7 Multi-currency support
Prices and invoices should support multiple currencies (USD, EUR, GBP, etc.). The environment should validate that invoice line items use the same currency as the invoice, and that coupons with `amount_off` match the invoice currency.

### 8.8 Trial period edge cases
- Creating a subscription with `trial_period_days=30` should set `status=trialing` and `trial_end` = created + 30 days.
- During the trial, no invoice payment should be attempted.
- When the trial ends, a subscription with `collection_method=charge_automatically` should create and attempt to pay the first invoice.
- If no default payment method exists, the subscription should enter `past_due` status.

### 8.9 Billing cycle anchor management
The `billing_cycle_anchor` allows setting a custom billing date. The environment should support:
- Setting a future anchor (first invoice is prorated to the anchor date)
- Unbilled invoice items accumulating until the anchor
- `billing_cycle_anchor=now` to reset the cycle

### 8.10 Invoice line item grouping
Invoice lines should be organized following Stripe's ordering:
1. Pending invoice items (including prorations) in reverse chronological order
2. Subscription items in reverse chronological order
3. Invoice items added after invoice creation in chronological order

This level of detail makes the environment highly realistic for testing billing integrations.

