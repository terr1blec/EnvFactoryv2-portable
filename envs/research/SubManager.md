# SubManager — Stripe Subscription & Billing Environment

## 1. Existing-Environment Analysis

### Existing Coverage
- **PaymentHub** (finance): Covers Stripe's one-time payment primitives — Customers, PaymentMethods, PaymentIntents, Charges, Refunds, Disputes, BalanceTransactions. Implements a full state machine for payment intents, fraud detection via test cards, and dispute lifecycle.
- **CloudInfraManager** (resource): Covers AWS EC2 — Instances, SecurityGroups, KeyPairs, AMIs.

### Gaps Identified
The most significant gap is **recurring billing / subscription management**. PaymentHub handles single charges and captures, but the entire Stripe Billing system — Products, Prices, Subscriptions, Invoices, Invoice Items, Coupons, PromotionCodes, prorations, dunning, usage records — is completely uncovered. This is a **counterpart** gap: PaymentHub covers one-time payments; subscriptions are the natural recurring counterpart. It's also an **adjacent system** gap: any real-world payments setup needs both one-time and recurring billing. Finally, it's a **complexity gap**: subscriptions involve state machines (8 statuses), cross-entity dependencies (subscriptions ↔ invoices ↔ payment intents), proration math, discount stacking rules, and dunning retry logic — far richer than a simple charge.

### Other Possible Gaps (Not Chosen)
- **Travel domain**: flight/hotel booking systems (no existing travel coverage)
- **Healthcare/medical**: appointment scheduling, EHR (no existing health coverage)
- **E-commerce/catalog**: order management (adjacent to payment, but too similar)

---

## 2. Proposed Research Directions

### Direction A: SubManager — Stripe Subscriptions & Billing (Chosen)
**Name**: `SubManager`
**Domain**: `finance`

Full Stripe Billing API covering Products, Prices (one-time and recurring), Subscriptions (with 8-status state machine), Invoices (draft→open→paid/uncollectible/void), Invoice Items, Coupons, PromotionCodes, prorations, and dunning retry logic.

**Why chosen**: This is the most natural and impactful extension of PaymentHub. PaymentHub covers one-time payments; SubManager covers recurring billing. Together they form a complete payment platform. The subscription domain offers rich complexity: state machines with branching logic, proration calculations based on time-in-period, discount stacking with ordering rules, dunning retry scheduling, and cross-entity constraints that force multi-step reasoning. No existing environment covers any of this.

### Direction B: Cloud Networking (Not Chosen)
VPC, subnets, route tables, internet gateways. Adjacent to CloudInfraManager but less complex.

### Direction C: Identity & Access Management (Not Chosen)
GCP/AWS IAM with roles, policies, service accounts. Complex but less well-defined API surface.

---

## 3. Overview

**SubManager** simulates Stripe's Billing API for subscription management. It enables users to:
- Create **Products** and **Prices** (one-time or recurring with daily/weekly/monthly/yearly intervals)
- Create **Subscriptions** with a full 8-status lifecycle: `incomplete` → `incomplete_expired` | `trialing` | `active` | `past_due` | `unpaid` | `canceled` | `paused`
- Create **Coupons** (percent or amount off, with duration: once/forever/repeating) and **PromotionCodes** (customer-facing codes that map to coupons)
- Generate **Invoices** (draft → open → paid/uncollectible/void) with automated **proration** for mid-cycle plan changes
- Use **Invoice Items** for one-off charges or credits
- Simulate **dunning**: configurable retry attempts on failed invoice payments
- Track **Subscription Items** (price + quantity per subscription)
- **Preview prorations** before committing changes

### Core Resources & Relationships
```
Customer ──┐
           ├── Subscription ── Subscription Items ── Price ── Product
           │         │                 │
           │         ├── Invoice (auto-generated per cycle)
           │         │       └── Invoice Line Items
           │         │       └── Invoice Items (manual additions)
           │         │
           │         └── Discount (from Coupon/PromotionCode)
           │
           ├── Coupon ── PromotionCode
           └── PaymentMethod (from PaymentHub)
```

---

## 4. Research Findings

### 4.1 Subscription Status Machine (from Stripe API docs and solmaz.io)
```
trialing ──→ active ──→ past_due ──→ unpaid
               ↑            │            │
               │            ↓            │
               │         canceled ←──────┘
               │
incomplete ──→ active (if paid within 23h)
        └──→ incomplete_expired (terminal, if not paid)
        
paused ←── (trial ends without payment method)
   │
   └──→ active (resumed)
```
Key transitions:
- `incomplete`: initial state before first payment. Must be paid within 23h.
- `incomplete_expired`: terminal state if first invoice unpaid for 23h.
- `trialing`: trial period active, no payment required yet. Auto-transitions to `active` when trial ends.
- `active`: subscription in good standing. Payments succeeding.
- `past_due`: payment failed, retries active. Configure retry schedule (smart retries).
- `unpaid`: retries exhausted, subscription suspended but not canceled. Can recover by paying.
- `canceled`: terminal. Cannot be updated except metadata/cancellation_details.
- `paused`: trial ended without payment method. No invoices generated.

### 4.2 Proration Logic (from Stripe prorations docs)
- When changing price/quantity mid-cycle, Stripe prorates: credits unused time on old price, charges for remaining time on new price.
- Proration granularity: by default to the second (simulated as day-level in environment).
- `proration_behavior`: `create_prorations` (default, creates proration invoice items, invoiced at next cycle), `always_invoice` (immediately creates invoice for prorations), `none` (no proration).
- Prorations are `discountable=false` — discounts apply only to non-proration line items.
- Preview prorations via `create_preview` endpoint before committing changes.
- Coupon changes alone do NOT trigger prorations — only price/quantity/billing-cycle changes do.

### 4.3 Dunning / Failed Payment Handling
- For `charge_automatically` subscriptions: Stripe retries payment on a configurable schedule (smart retries).
- After retries exhausted: subscription transitions to `unpaid` or `canceled` (configurable).
- For `send_invoice`: customer has until `due_date` to pay, then becomes `past_due`.

### 4.4 Invoice Lifecycle (from Stripe API)
```
draft ──→ open (finalized) ──→ paid
                │                   │
                ├──→ uncollectible ──┘
                └──→ void
```
- Invoice items can only be added to draft invoices.
- Finalizing an invoice transitions it to `open` and attempts payment (if auto_advance).
- Paying an invoice creates a PaymentIntent/PaymentHub charge under the hood.
- Voiding is permanent and can only be done on finalized (open) invoices.

### 4.5 Coupon & Discount Rules (from Stripe API)
- Coupon types: `percent_off` (0 < percent ≤ 100) or `amount_off` (fixed amount, requires currency).
- Duration: `once` (first invoice only), `forever` (all invoices), `repeating` (for `duration_in_months` months).
- Max 20 discounts per subscription.
- Discounts stack sequentially — order matters when mixing `percent_off` and `amount_off`.
- A coupon with `duration=once` is consumed after the invoice it applies to finalizes — it's removed from subscription.discounts.
- PromotionCodes: customer-facing strings, can be restricted to specific customers, first-time orders, min amounts, or expiration dates.

### 4.6 Subscription Items
- Each subscription has one or more items (max 20).
- Each item has a price, quantity, and metadata.
- Items have `current_period_start` and `current_period_end` timestamps.
- Changing items (add/remove/update price or quantity) triggers prorations.

### 4.7 Invoice Items
- One-off charges or credits attached to a customer's next invoice.
- Can be created standalone (attached to next invoice) or assigned to a specific draft invoice.
- Max 250 invoice items per invoice.
- Negative amounts create credits.

---

## 5. Entities

### Product
**Purpose**: A good or service sold. Can have multiple prices.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| id | string | prefix `prod_`, auto-generated | | Unique identifier |
| name | string | 1-255 chars, required | | Product name |
| description | string | 0-500 chars | null | Product description |
| active | boolean | | true | Whether available for purchase |
| default_price_id | string | must reference an existing Price | null | Default price for this product |
| metadata | dict | max 20 keys | {} | Key-value metadata |
| created | string | ISO 8601, auto | | Creation timestamp |

### Price
**Purpose**: Defines the cost (unit amount, currency, billing interval) for a product.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| id | string | prefix `price_`, auto-generated | | Unique identifier |
| product_id | string | must reference existing Product | | The product this price belongs to |
| active | boolean | | true | Whether usable for new purchases |
| currency | string | ISO 4217 lowercase (usd, eur, gbp) | "usd" | Currency code |
| unit_amount | integer | > 0 for paid, = 0 for free | | Amount in smallest currency unit |
| type | enum | "one_time" or "recurring" | "recurring" | Whether one-time purchase or subscription |
| recurring_interval | enum | "day", "week", "month", "year" | "month" | Billing frequency (only if type=recurring) |
| recurring_interval_count | integer | 1-365 | 1 | Number of intervals between bills |
| recurring_usage_type | enum | "licensed" or "metered" | "licensed" | Licensed = fixed qty, metered = usage-based |
| trial_period_days | integer | 0-365 | null | Number of trial days |
| metadata | dict | max 20 keys | {} | Key-value metadata |
| created | string | ISO 8601, auto | | Creation timestamp |

### Subscription
**Purpose**: A recurring billing agreement between a customer and a product/price.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| id | string | prefix `sub_`, auto-generated | | Unique identifier |
| customer_id | string | must reference existing Customer | | The customer |
| status | enum | see state machine below | "incomplete" | Current lifecycle status |
| collection_method | enum | "charge_automatically" or "send_invoice" | "charge_automatically" | Payment collection method |
| days_until_due | integer | 1-365 | null | Days until due (for send_invoice) |
| currency | string | ISO 4217 | "usd" | Subscription currency |
| current_period_start | string | ISO 8601, computed | | Start of current billing period |
| current_period_end | string | ISO 8601, computed | | End of current billing period |
| start_date | string | ISO 8601, auto | | When subscription started |
| ended_at | string | ISO 8601 | null | When subscription ended (canceled, etc.) |
| trial_start | string | ISO 8601 | null | Trial period start |
| trial_end | string | ISO 8601 | null | Trial period end |
| latest_invoice_id | string | references Invoice | null | Most recent invoice |
| default_payment_method_id | string | references PaymentMethod | null | Default payment method |
|cancel_at_period_end | boolean | | false | If true, cancels at period end |
| canceled_at | string | ISO 8601 | null | When canceled |
| cancellation_reason | string | max 500 chars | null | Reason for cancellation |
| metadata | dict | max 20 keys | {} | Key-value metadata |
| created | string | ISO 8601, auto | | Creation timestamp |

**Status machine**: `incomplete` → `incomplete_expired` (if first invoice unpaid > 23 simulated hours) | `active` (if first invoice paid) | `trialing` (if trial specified). `trialing` → `active` (trial ends). `active` → `past_due` (payment fails). `past_due` → `active` (payment later succeeds) | `unpaid` (retries exhausted) | `canceled`. `unpaid` → `active` (pay overdue invoice). `paused` (trial ends, no payment method) → `active` (resume). `canceled` = terminal.

### SubscriptionItem
**Purpose**: An individual line item within a subscription, linking a price to a quantity.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| id | string | prefix `si_`, auto-generated | | Unique identifier |
| subscription_id | string | references Subscription | | Parent subscription |
| price_id | string | references Price | | The price for this item |
| quantity | integer | 1-999999 | 1 | Number of units |
| current_period_start | string | ISO 8601, computed | | Current billing period start for this item |
| current_period_end | string | ISO 8601, computed | | Current billing period end for this item |
| metadata | dict | max 20 keys | {} | Key-value metadata |
| created | string | ISO 8601, auto | | Creation timestamp |

### Invoice
**Purpose**: Represents a bill generated by a subscription (or standalone). Tracks payment status.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| id | string | prefix `in_`, auto-generated | | Unique identifier |
| customer_id | string | references Customer | | The customer being billed |
| subscription_id | string | references Subscription | null | The subscription if invoice is from subscription |
| status | enum | "draft", "open", "paid", "uncollectible", "void" | "draft" | Invoice lifecycle status |
| collection_method | enum | "charge_automatically", "send_invoice" | "charge_automatically" | How payment is collected |
| currency | string | ISO 4217 | "usd" | Currency |
| amount_due | integer | computed | | Total amount to collect |
| amount_paid | integer | computed, 0 initially | | How much has been paid |
| amount_remaining | integer | computed | | amount_due - amount_paid |
| subtotal | integer | computed | | Total before discounts |
| total | integer | computed | | Final total after discounts |
| attempt_count | integer | 0-99 | 0 | Number of payment attempts |
| attempted | boolean | | false | Whether payment was attempted |
| next_payment_attempt | string | ISO 8601 | null | Next automatic retry time |
| auto_advance | boolean | | true | Whether Stripe auto-advances collection |
| due_date | string | ISO 8601 | null | Due date (for send_invoice) |
| hosted_invoice_url | string | | null | URL for customer to view/pay |
| invoice_pdf | string | | null | PDF download URL |
| period_start | string | ISO 8601, computed | | Billing period start |
| period_end | string | ISO 8601, computed | | Billing period end |
| billing_reason | enum | "subscription_create", "subscription_update", "subscription_cycle", "manual" | | Why this invoice was created |
| metadata | dict | max 20 keys | {} | Key-value metadata |
| created | string | ISO 8601, auto | | Creation timestamp |

**Status transitions**: `draft` → (finalize) → `open` → (pay) → `paid` | (mark_uncollectible) → `uncollectible` | (void) → `void`. `open` invoices can only be paid or voided.

### InvoiceItem
**Purpose**: A one-off charge or credit that appears on an invoice.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| id | string | prefix `ii_`, auto-generated | | Unique identifier |
| customer_id | string | references Customer | | Customer to bill |
| invoice_id | string | references Invoice | null | Specific invoice to attach to (null = next invoice) |
| subscription_id | string | references Subscription | null | If related to a subscription change |
| amount | integer | | | Amount in smallest currency unit (negative = credit) |
| currency | string | ISO 4217 | "usd" | Currency |
| description | string | 0-500 chars | null | Line item description |
| discountable | boolean | | true | Whether discounts can apply to this item |
| proration | boolean | | false | Whether this was auto-created as a proration |
| period_start | string | ISO 8601 | | Service period start |
| period_end | string | ISO 8601 | | Service period end |
| metadata | dict | max 20 keys | {} | Key-value metadata |
| created | string | ISO 8601, auto | | Creation timestamp |

### Coupon
**Purpose**: A discount definition that can be applied to subscriptions.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| id | string | auto-generated or user-specified | | Unique identifier |
| name | string | 0-40 chars | null | Display name |
| percent_off | float | 0.1-100.0 | null | Percentage discount (mutually exclusive with amount_off) |
| amount_off | integer | > 0 | null | Fixed amount discount (mutually exclusive with percent_off) |
| currency | string | ISO 4217 | "usd" | Currency for amount_off |
| duration | enum | "once", "forever", "repeating" | "once" | How long discount applies |
| duration_in_months | integer | 1-12 | null | Required if duration=repeating |
| max_redemptions | integer | 1-999999 | null | Max total redemptions across all customers |
| redeem_by | string | ISO 8601 | null | Expiration timestamp |
| valid | boolean | | true | Whether coupon is usable |
| times_redeemed | integer | computed, 0 initially | | Number of times redeemed |
| metadata | dict | max 20 keys | {} | Key-value metadata |
| created | string | ISO 8601, auto | | Creation timestamp |

### PromotionCode
**Purpose**: A customer-facing code that maps to a coupon for redemption.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| id | string | prefix `promo_`, auto-generated | | Unique identifier |
| code | string | unique across active codes, case-insensitive, 1-500 chars, alphanumeric + dashes | auto-generated | Customer-facing code string |
| coupon_id | string | references Coupon | | The underlying coupon |
| active | boolean | | true | Whether this code can be redeemed |
| customer_id | string | references Customer | null | Restrict to specific customer |
| first_time_transaction | boolean | | false | Only valid for customers with no previous payments |
| minimum_amount | integer | 0-999999 | null | Minimum amount required to use code |
| minimum_amount_currency | string | ISO 4217 | null | Currency for minimum amount |
| expires_at | string | ISO 8601 | null | When this code expires (cannot exceed coupon's redeem_by) |
| max_redemptions | integer | 1-999999 | null | How many times this specific code can be redeemed |
| times_redeemed | integer | computed, 0 initially | | Number of times this code was redeemed |
| metadata | dict | max 20 keys | {} | Key-value metadata |
| created | string | ISO 8601, auto | | Creation timestamp |

### Discount (inline relationship object)
**Purpose**: Represents the application of a coupon/promotion code to a subscription or invoice.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| coupon_id | string | references Coupon | | The coupon applied |
| promotion_code_id | string | references PromotionCode | null | The promotion code used (if any) |
| customer_id | string | references Customer | | Customer who received the discount |
| subscription_id | string | references Subscription | null | Subscription this discount is on |
| start | string | ISO 8601, auto | | When the discount started applying |
| end | string | ISO 8601 | null | When the discount ended (for `once` duration after consumption) |

---

## 6. Tools

### Product Tools

#### product_create
- **Parameters**: name (required), description, active (default true), metadata (default {})
- **Behavior**: Creates a new Product. Validates name length (1-255). Returns the Product object.
- **Errors**: `invalid_request` (name missing/too long)
- **Returns**: Product object

#### product_retrieve
- **Parameters**: product_id (required)
- **Behavior**: Retrieves a Product by ID.
- **Errors**: `resource_missing` (not found)
- **Returns**: Product object

#### product_update
- **Parameters**: product_id, name, description, active, metadata (all optional)
- **Behavior**: Updates a Product. Only provided fields are changed.
- **Errors**: `resource_missing` (not found)
- **Returns**: Updated Product object

#### product_list
- **Parameters**: limit (1-100, default 10), starting_after, ending_before
- **Behavior**: Lists Products with cursor-based pagination.
- **Returns**: List object with {data: [Product], has_more: bool}

### Price Tools

#### price_create
- **Parameters**: product_id (required), currency (default "usd"), unit_amount (required), type (default "recurring"), recurring_interval (default "month"), recurring_interval_count (default 1), recurring_usage_type (default "licensed"), trial_period_days (null), nickname, active (default true), metadata (default {})
- **Behavior**: Creates a new Price. Validates product exists. For recurring type, requires interval. If trial_period_days is set, type must be recurring.
- **Errors**: `invalid_request` (product not found, missing interval for recurring, invalid interval, unit_amount ≤ 0 for non-free price)
- **Returns**: Price object

#### price_retrieve
- **Parameters**: price_id (required)
- **Behavior**: Retrieves a Price by ID.
- **Errors**: `resource_missing` (not found)
- **Returns**: Price object

#### price_update
- **Parameters**: price_id, active, nickname, metadata (all optional)
- **Behavior**: Updates a Price. Currency, unit_amount, type, recurring_* cannot be changed after creation.
- **Errors**: `resource_missing` (not found)
- **Returns**: Updated Price object

#### price_list
- **Parameters**: limit, starting_after, ending_before, product_id (filter by product), active (filter by active status), type (filter by type)
- **Behavior**: Lists Prices with pagination and optional filtering.
- **Returns**: List object

### Subscription Tools

#### subscription_create
- **Parameters**: customer_id (required), items (required, list of {price_id, quantity} max 20), currency (default "usd"), collection_method (default "charge_automatically"), days_until_due (null), default_payment_method_id (null), trial_period_days (null), proration_behavior (default "create_prorations"), cancel_at_period_end (default false), metadata (default {})
- **Behavior**: Creates a subscription. Validates customer exists. Validates each item's price exists and is active/recurring. Sets initial status to `incomplete`. If trial_period_days > 0, sets status to `trialing` with trial_start/trial_end. Creates subscription items. Creates initial Invoice (draft) for the first billing period. If collection_method=charge_automatically, finalizes the invoice (→open) and attempts payment immediately. Payment success → status becomes `active` and invoice becomes `paid`. Payment fails (based on test card behavior) → status stays `incomplete`, invoice stays `open`.
- **Errors**: `invalid_request` (customer not found, price not found, price not recurring, invalid items format), `resource_missing`
- **Returns**: Subscription object (with nested items and latest_invoice)

#### subscription_retrieve
- **Parameters**: subscription_id (required)
- **Behavior**: Retrieves a Subscription by ID.
- **Errors**: `resource_missing` (not found)
- **Returns**: Full Subscription object with items

#### subscription_update
- **Parameters**: subscription_id (required), items (optional, list of {id?, price_id, quantity}), default_payment_method_id, collection_method, days_until_due, cancel_at_period_end, proration_behavior (default "create_prorations"), proration_date (optional), metadata (optional)
- **Behavior**: Updates an existing subscription. Cannot update if status is `canceled` or `incomplete_expired`. If status is `incomplete`, limited to metadata and default_payment_method updates. If items change (price/quantity changes, items added/removed), triggers proration:
  - `proration_behavior=create_prorations` (default): creates proration invoice items (credit for old, debit for new) that will be invoiced at next billing cycle.
  - `proration_behavior=always_invoice`: creates prorations AND immediately generates an invoice.
  - `proration_behavior=none`: no prorations; new price applies from next billing cycle.
  - Proration calculation: credit = (remaining_time/total_period) × old_unit_amount × old_quantity; debit = (remaining_time/total_period) × new_unit_amount × new_quantity; net = debit - credit. If net > 0, customer owes; if net < 0, customer has credit.
- **Errors**: `resource_missing` (not found), `invalid_request` (cannot update canceled/incomplete_expired subscription, invalid items, price not recurring)
- **Returns**: Updated Subscription object

#### subscription_cancel
- **Parameters**: subscription_id (required), cancellation_reason (optional), cancel_at_period_end (default false), invoice_now (default false), prorate (default true)
- **Behavior**: Cancels a subscription. If cancel_at_period_end is true and subscription is active: sets cancel_at_period_end=true, subscription continues until period end then transitions to canceled. Otherwise: immediately cancels, status → `canceled`, ended_at set. If invoice_now and prorate: generates a final prorated invoice. Once canceled, only metadata and cancellation_details can be updated.
- **Errors**: `resource_missing` (not found), `invalid_request` (already canceled)
- **Returns**: Subscription object with status=canceled

#### subscription_list
- **Parameters**: limit, starting_after, ending_before, customer_id (filter), status (filter)
- **Behavior**: Lists Subscriptions with pagination and optional filters.
- **Returns**: List object

#### subscription_resume
- **Parameters**: subscription_id (required), billing_cycle_anchor (default "now"), proration_behavior (default "create_prorations")
- **Behavior**: Resumes a paused subscription. Only valid when status=paused and collection_method=charge_automatically. Creates an invoice for the resumed period. If invoice is paid or marked uncollectible → status becomes `active`.
- **Errors**: `resource_missing` (not found), `invalid_request` (not paused, wrong collection method)
- **Returns**: Subscription object

### Subscription Item Tools

#### subscription_item_update
- **Parameters**: subscription_item_id (required), quantity (optional), price_id (optional), metadata (optional)
- **Behavior**: Updates a subscription item's quantity or price. Same proration rules as subscription_update.
- **Errors**: `resource_missing` (not found), `invalid_request` (cannot modify items of canceled subscription)
- **Returns**: SubscriptionItem object

#### subscription_item_delete
- **Parameters**: subscription_item_id (required), proration_behavior (default "create_prorations")
- **Behavior**: Removes an item from its subscription. Generates prorations if within current billing period.
- **Errors**: `resource_missing` (not found), `invalid_request` (last item on subscription — cannot have zero items)
- **Returns**: Deleted SubscriptionItem object

### Invoice Tools

#### invoice_create
- **Parameters**: customer_id (required), subscription_id (optional), collection_method (default "charge_automatically"), days_until_due (null), auto_advance (default false), description, metadata (default {})
- **Behavior**: Creates a draft invoice for a customer. If subscription_id is provided, only pending invoice items for that subscription are included.
- **Errors**: `resource_missing` (customer not found)
- **Returns**: Invoice object (status=draft)

#### invoice_retrieve
- **Parameters**: invoice_id (required)
- **Behavior**: Retrieves an invoice by ID.
- **Errors**: `resource_missing`
- **Returns**: Invoice object with line items

#### invoice_finalize
- **Parameters**: invoice_id (required), auto_advance (optional)
- **Behavior**: Finalizes a draft invoice. Transitions status to `open`. If auto_advance is true and collection_method=charge_automatically, immediately attempts payment (creates Charge via PaymentHub). On success: status→paid. On failure: status stays open, attempt_count increments.
- **Errors**: `resource_missing`, `invalid_request` (not in draft status)
- **Returns**: Updated Invoice object

#### invoice_pay
- **Parameters**: invoice_id (required)
- **Behavior**: Attempts payment on an open invoice. Uses the customer's default payment method (or subscription's). Creates a Charge. On success: status→paid, amount_paid=amount_due. On failure: increments attempt_count, subscription (if linked) may transition to past_due. Can pay with a negative amount (credit invoice) to mark as paid without charging.
- **Errors**: `resource_missing`, `invalid_request` (not in open status, no payment method), `payment_failed` (card declined)
- **Returns**: Updated Invoice object

#### invoice_void
- **Parameters**: invoice_id (required)
- **Behavior**: Voids a finalized invoice (status=open). Cannot be undone. Sets status→void.
- **Errors**: `resource_missing`, `invalid_request` (not in open status)
- **Returns**: Updated Invoice object

#### invoice_mark_uncollectible
- **Parameters**: invoice_id (required)
- **Behavior**: Marks an open invoice as uncollectible (status→uncollectible). For subscription invoices, if this is the latest invoice and it's marked uncollectible, the subscription may return to active (if past_due) or stay as-is.
- **Errors**: `resource_missing`, `invalid_request` (not in open status)
- **Returns**: Updated Invoice object

#### invoice_list
- **Parameters**: limit, starting_after, ending_before, customer_id, subscription_id, status (filter)
- **Behavior**: Lists Invoices with pagination and filtering.
- **Returns**: List object

#### invoice_upcoming_preview
- **Parameters**: customer_id (required), subscription_id (optional), items (optional, for previewing changes), proration_date (optional)
- **Behavior**: Previews what the next invoice would look like, including prorations if items are changed. Does NOT create or modify any resources. Returns an Invoice-like preview object (id prefixed with `upcoming_in_`).
- **Errors**: `resource_missing` (customer not found)
- **Returns**: Invoice preview object (status="draft", id prefix "upcoming_in_")

### Invoice Item Tools

#### invoice_item_create
- **Parameters**: customer_id (required), amount (required, can be negative for credit), currency (default "usd"), invoice_id (optional — attaches to specific draft invoice), subscription_id (optional), description, discountable (default true), period_start, period_end, metadata (default {})
- **Behavior**: Creates a one-off invoice item. If invoice_id is provided, attached to that invoice (must be in draft status). Otherwise, added to the customer's next pending invoice.
- **Errors**: `resource_missing` (customer not found, invoice not found), `invalid_request` (invoice not draft)
- **Returns**: InvoiceItem object

#### invoice_item_retrieve
- **Parameters**: invoice_item_id (required)
- **Behavior**: Retrieves an invoice item by ID.
- **Errors**: `resource_missing`
- **Returns**: InvoiceItem object

#### invoice_item_update
- **Parameters**: invoice_item_id (required), amount, description, period_start, period_end, metadata
- **Behavior**: Updates an invoice item. Only allowed if the invoice it belongs to is still in draft status, or if it hasn't been assigned to an invoice yet.
- **Errors**: `resource_missing`, `invalid_request` (invoice already finalized)
- **Returns**: Updated InvoiceItem object

#### invoice_item_delete
- **Parameters**: invoice_item_id (required)
- **Behavior**: Deletes an invoice item. Only allowed if the invoice it belongs to is still in draft status.
- **Errors**: `resource_missing`, `invalid_request` (invoice already finalized)
- **Returns**: Deleted confirmation

#### invoice_item_list
- **Parameters**: limit, starting_after, ending_before, customer_id, invoice_id
- **Returns**: List object

### Coupon Tools

#### coupon_create
- **Parameters**: percent_off (or amount_off + currency), duration (default "once"), duration_in_months (required if duration=repeating), name, max_redemptions, redeem_by, metadata
- **Behavior**: Creates a coupon. Must specify either percent_off (0.1-100) or amount_off (> 0). If duration=repeating, duration_in_months is required (1-12).
- **Errors**: `invalid_request` (missing percent_off/amount_off, both specified, invalid values)
- **Returns**: Coupon object

#### coupon_retrieve
- **Parameters**: coupon_id
- **Errors**: `resource_missing`
- **Returns**: Coupon object

#### coupon_update
- **Parameters**: coupon_id, name, metadata
- **Behavior**: Only name and metadata can be updated after creation.
- **Errors**: `resource_missing`
- **Returns**: Updated Coupon object

#### coupon_list
- **Parameters**: limit, starting_after, ending_before
- **Returns**: List object

#### coupon_delete
- **Parameters**: coupon_id
- **Behavior**: Deletes the coupon. Prevents future applications but does not remove existing discounts.
- **Errors**: `resource_missing`
- **Returns**: Deleted confirmation

### Promotion Code Tools

#### promotion_code_create
- **Parameters**: coupon_id (required), code (optional, auto-generated if not provided), active (default true), customer_id (optional), first_time_transaction (default false), minimum_amount (optional), minimum_amount_currency, expires_at, max_redemptions, metadata
- **Behavior**: Creates a promotion code linked to a coupon. Code must be unique across all active codes for the same customer scope. Validates code characters (alphanumeric, dashes). If customer_id is set, the code can only be used by that customer.
- **Errors**: `invalid_request` (coupon not found, code already exists for scope, expires_at after coupon.redeem_by, max_redemptions > coupon.max_redemptions)
- **Returns**: PromotionCode object

#### promotion_code_retrieve
- **Parameters**: promotion_code_id
- **Errors**: `resource_missing`
- **Returns**: PromotionCode object

#### promotion_code_update
- **Parameters**: promotion_code_id, active, metadata, restrictions (limited set of fields)
- **Behavior**: Only active, metadata, and restrictions can be updated.
- **Errors**: `resource_missing`
- **Returns**: Updated PromotionCode object

#### promotion_code_list
- **Parameters**: limit, starting_after, ending_before, coupon_id, code (exact match), active
- **Returns**: List object

### Discount Application (via subscription_create/update)

Discounts are applied through the `discounts