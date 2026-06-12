
# Payment Gateway Environment — Research Report

---

## 1. Gap Analysis

**Current coverage**: The catalogue contains exactly one environment — **ShoppingCart** (ecommerce). It models the cart lifecycle up to and including checkout, at which point the cart transitions to an immutable order and inventory is decremented.

**The gap**: The natural counterpart to a shopping cart is the **payment processing pipeline** that the checkout triggers. In any real e-commerce system, checkout creates an order and **then** the payment must be authorized, captured, potentially refunded, and possibly disputed. The ShoppingCart environment explicitly references Stripe (checkout sessions), Shopify, and Square — all payment-aware systems — but stops at the order-creation boundary. There is no environment that allows an LLM agent to exercise the post-checkout payment lifecycle: creating a payment intent, confirming it with a payment method, handling capture, issuing refunds, and responding to disputes.

**Why it matters**: Payment processing is a high-stakes, stateful, multi-step workflow with real-world consequences. It is one of the most common tasks developers integrate via APIs (Stripe alone processes hundreds of billions of dollars annually). An environment that simulates the full payment lifecycle — including failure modes, partial refunds, and dispute workflows — provides far more valuable agent training than simply reading payment docs.

---

## 2. Direction

| Field | Value |
|---|---|
| **Environment name** | `PaymentGateway` |
| **Domain** | `finance` (with cross-cutting relevance to `ecommerce`) |
| **Description** | A full-featured payment processing gateway environment modeled on Stripe's Payment Intents API, PayPal's Payments v2 API, and Square's Payments API. An agent can create payment intents, attach payment methods, confirm captures, issue full or partial refunds, handle disputes with evidence submission, and inspect the full transaction ledger. The environment simulates realistic state-machine transitions, validation rules, and error conditions. |

---

## 3. Research Findings

### 3.1 The industry-standard payment data model (Stripe)

The dominant modern architecture centers on the **PaymentIntent** object (Stripe API, 2019+), which tracks a payment through a well-defined state machine. Before PaymentIntents, Stripe's legacy Charges API was the standard. PayPal uses a similar **Authorizations → Captures → Refunds** hierarchy. Square has a **Payment** object with analogous lifecycle.

**Key design principle**: Payments are no longer single-shot "charge" operations. They are multi-step workflows with explicit status transitions.

### 3.2 The PaymentIntent state machine (Stripe)

From Stripe's official lifecycle documentation ([source](https://docs.stripe.com/payments/paymentintents/lifecycle)):

```
requires_payment_method
       │
       ▼ (attach payment method)
requires_confirmation
       │
       ▼ (confirm)
requires_action (if 3DS/etc needed)
       │
       ▼ (customer authenticates)
processing (async methods only)
       │
       ▼
succeeded ─── or ─── requires_capture (if manual capture)
                           │
                           ▼ (capture)
                        succeeded
```

A PaymentIntent can also transition to `canceled` from any pre-success state.

### 3.3 Auth-and-capture vs. automatic capture

Both Stripe and PayPal support a **two-phase model**:
1. **Authorize** — place a hold on the customer's funds (status: `requires_capture` in Stripe; status `CREATED` in PayPal authorizations)
2. **Capture** — actually collect the funds (status: `succeeded` in Stripe; status `COMPLETED` in PayPal captures)

PayPal authorizations have a strict 29-day validity window with a 3-day honor period. ([source](https://developer.paypal.com/docs/api/payments/v2/#authorizations_capture))

### 3.4 Refund model

Refunds are applied to **captures** (not to PaymentIntents directly), though Stripe allows creating a refund by PaymentIntent ID for convenience.

**Full refund**: Returns the entire captured amount. After full refund, a charge/ capture cannot be refunded again.
**Partial refund**: A capture can be partially refunded multiple times as long as `amount_refunded < amount_captured`.

Refund statuses: `pending`, `requires_action`, `succeeded`, `failed`, `canceled` (Stripe).
Refund reasons: `duplicate`, `fraudulent`, `requested_by_customer`, `expired_uncaptured_charge`. ([source](https://docs.stripe.com/api/refunds/object))

### 3.5 Dispute/Chargeback model

Disputes (Stripe terminology) or Chargebacks (PayPal terminology) occur when a customer questions a charge with their card issuer.

**Stripe dispute lifecycle** ([source](https://docs.stripe.com/api/disputes/object)):
- Statuses: `warning_needs_response`, `warning_under_review`, `warning_closed`, `needs_response`, `under_review`, `won`, `lost`, `prevented`
- The merchant can submit evidence (shipping proof, customer communications, refund policy, etc.)
- If won: funds stay with merchant. If lost: funds are deducted.

**PayPal dispute lifecycle** ([source](https://developer.paypal.com/docs/disputes/disputes-reference/)):
- Stages: INQUIRY → CHARGEBACK → PRE_ARBITRATION → ARBITRATION → RESOLVED
- The merchant can: make an offer, provide evidence, accept the claim, appeal
- 20-day inquiry period before escalation

### 3.6 PayPal's Authorization → Capture → Refund hierarchy

PayPal Payments v2 API ([source](https://developer.paypal.com/docs/api/payments/v2/)) structures payments as:
1. **Authorization** — `POST /v2/payments/authorizations/{id}/capture`
2. **Capture** — `POST /v2/payments/captures/{id}/refund`
3. **Refund** — Read via `GET /v2/payments/refunds/{id}`

Each has HATEOAS links for navigation, which is a good pattern for discoverable API design.

### 3.7 Square Payment data model

Square ([source](https://developer.squareup.com/reference/square/objects)) uses a **Payment** object with:
- `source_id` (card token)
- `amount_money`
- `status` (APPROVED, COMPLETED, CANCELED, FAILED)
- `refund_ids` → links to Refund objects
- `risk_evaluation` object for fraud assessment

### 3.8 Braintree transaction model

Braintree (PayPal-owned, [source](https://developer.paypal.com/braintree/docs/guides/transactions/python)) uses a **Transaction** object with statuses:
- `authorized`, `submitted_for_settlement`, `settling`, `settled`, `voided`, `refunded`, `failed`, `gateway_rejected`, `processor_declined`

A `sale` creates an authorization; `submit_for_settlement` triggers capture; `refund` requires a settled transaction.

---

## 4. Entity Analysis

### 4.1 `PaymentIntent`
The central entity tracking a payment from creation to completion.

| Field | Type | Description |
|---|---|---|
| `id` | string (UUID) | Unique identifier for the PaymentIntent (e.g., `pi_abc123`) |
| `amount` | integer | Amount in smallest currency unit (cents) |
| `amount_received` | integer | Amount actually captured so far |
| `amount_refunded` | integer | Amount refunded so far |
| `currency` | string (ISO 4217) | Three-letter currency code, e.g., `usd` |
| `status` | enum | One of: `requires_payment_method`, `requires_confirmation`, `requires_action`, `processing`, `requires_capture`, `succeeded`, `canceled`, `failed` |
| `customer_id` | string (nullable) | Optional customer identifier |
| `payment_method_id` | string (nullable) | The payment method used |
| `description` | string (nullable) | Arbitrary description |
| `metadata` | dict | Key-value store for additional info |
| `capture_method` | enum | `automatic` or `manual` |
| `created_at` | timestamp | When the PaymentIntent was created |
| `latest_charge_id` | string (nullable) | ID of the most recent charge attempt |

### 4.2 `Charge`
Represents a single attempt to capture funds.

| Field | Type | Description |
|---|---|---|
| `id` | string (UUID) | Unique identifier (e.g., `ch_xyz789`) |
| `payment_intent_id` | string | Parent PaymentIntent ID |
| `amount` | integer | Amount in smallest currency unit |
| `amount_captured` | integer | How much was actually captured |
| `amount_refunded` | integer | How much has been refunded |
| `currency` | string | ISO 4217 currency code |
| `captured` | boolean | Whether this charge was fully captured |
| `paid` | boolean | Whether payment succeeded |
| `refunded` | boolean | Whether fully refunded |
| `status` | enum | `succeeded`, `pending`, `failed` |
| `payment_method_details` | object | Masked card info (brand, last4, exp_month, exp_year) |
| `billing_details` | object | Billing address info |
| `failure_code` | string (nullable) | Machine-readable error code |
| `failure_message` | string (nullable) | Human-readable error message |
| `created_at` | timestamp | When the charge was created |

### 4.3 `Refund`
Represents returning funds to the customer.

| Field | Type | Description |
|---|---|---|
| `id` | string (UUID) | Unique identifier (e.g., `re_def456`) |
| `charge_id` | string | The charge being refunded |
| `payment_intent_id` | string (nullable) | Convenience reference to PaymentIntent |
| `amount` | integer | Refund amount in smallest currency unit |
| `currency` | string | ISO 4217 currency code |
| `status` | enum | `pending`, `requires_action`, `succeeded`, `failed`, `canceled` |
| `reason` | enum (nullable) | `duplicate`, `fraudulent`, `requested_by_customer`, `expired_uncaptured_charge` |
| `created_at` | timestamp | When the refund was created |

### 4.4 `Dispute`
Represents a customer challenging a charge.

| Field | Type | Description |
|---|---|---|
| `id` | string (UUID) | Unique identifier (e.g., `du_ghi012`) |
| `charge_id` | string | The disputed charge |
| `payment_intent_id` | string (nullable) | Parent PaymentIntent ID |
| `amount` | integer | Disputed amount in smallest currency unit |
| `currency` | string | ISO 4217 currency code |
| `reason` | enum | `fraudulent`, `product_not_received`, `product_unacceptable`, `duplicate`, `general`, etc. |
| `status` | enum | `needs_response`, `under_review`, `won`, `lost`, `warning_needs_response`, `warning_closed`, `prevented` |
| `evidence` | object | Structured evidence fields (product_description, shipping_documentation, etc.) |
| `evidence_due_by` | timestamp | Deadline for evidence submission |
| `created_at` | timestamp | When the dispute was opened |

### 4.5 `PaymentMethod`
Represents a saved payment instrument (card, etc.).

| Field | Type | Description |
|---|---|---|
| `id` | string (UUID) | Unique identifier (e.g., `pm_jkl345`) |
| `type` | enum | `card`, `paypal`, `bank_account` |
| `card_brand` | string (nullable) | `visa`, `mastercard`, etc. |
| `card_last4` | string (nullable) | Last 4 digits of card number |
| `card_exp_month` | integer (nullable) | Expiry month |
| `card_exp_year` | integer (nullable) | Expiry year |
| `billing_details` | object | Billing address |
| `customer_id` | string (nullable) | Customer who owns this |
| `created_at` | timestamp | When saved |

### 4.6 Entity Relationships

```
Customer
   │
   ├── owns many PaymentMethods
   │
   └── PaymentIntent (one per transaction attempt)
            │
            ├── has many Charges (at most one succeeded)
            │         │
            │         ├── has many Refunds (sum <= Charge.amount_captured)
            │         │
            │         └── has at most one Dispute
            │
            └── uses one PaymentMethod
```

---

## 5. Tool Analysis

### 5.1 PaymentIntent Tools

#### `create_payment_intent`
**Purpose**: Create a new payment intent to begin a payment flow.
**Parameters**:
| Parameter | Type | Required | Description |
|---|---|---|---|
| `amount` | integer | Yes | Amount in smallest currency unit (e.g., 2000 = $20.00) |
| `currency` | string | Yes | ISO 4217 code (e.g., `usd`, `eur`) |
| `capture_method` | enum | No | `automatic` (default) or `manual` |
| `customer_id` | string | No | Optional customer reference |
| `description` | string | No | Free-text description |
| `metadata` | dict | No | Key-value metadata |
**Returns**: `PaymentIntent` object.
**Side effects**: Creates a new PaymentIntent in `requires_payment_method` status. If `capture_method=manual`, eventual confirmation puts it in `requires_capture`. If `automatic`, confirmation transitions it to `succeeded`.

#### `update_payment_intent`
**Purpose**: Modify amount, description, metadata, or payment method on an existing PaymentIntent before confirmation.
**Parameters**: `payment_intent_id` (required), `amount`, `description`, `metadata`, `payment_method_id` (all optional).
**Returns**: Updated `PaymentIntent`.
**Side effects**: Validates that status is not `succeeded` or `canceled`. Updating `payment_method` resets confirmation status.

#### `confirm_payment_intent`
**Purpose**: Confirm the PaymentIntent with a payment method, triggering the actual payment processing.
**Parameters**:
| Parameter | Type | Required | Description |
|---|---|---|---|
| `payment_intent_id` | string | Yes | ID of the intent to confirm |
| `payment_method_id` | string | Yes | Payment method to charge |
**Returns**: `PaymentIntent` with updated status.
**Side effects**:
- If `capture_method=automatic`: transitions to `processing` then `succeeded`, creating a `Charge` with `captured=true`
- If `capture_method=manual`: transitions to `requires_capture`
- If card is declined: transitions to `requires_payment_method` (retry allowed)
- If 3DS required: transitions to `requires_action`

#### `capture_payment_intent`
**Purpose**: Capture funds on a confirmed PaymentIntent in `requires_capture` status (auth-and-capture model).
**Parameters**:
| Parameter | Type | Required | Description |
|---|---|---|---|
| `payment_intent_id` | string | Yes | ID of the intent |
| `amount_to_capture` | integer | No | If omitted, captures full amount; partial capture supported |
**Returns**: `PaymentIntent` with status `succeeded`.
**Side effects**: Creates a Charge with `captured=true`. Updates `amount_received`. If full amount already captured, returns error.

#### `cancel_payment_intent`
**Purpose**: Cancel a PaymentIntent that hasn't succeeded yet.
**Parameters**: `payment_intent_id` (required).
**Returns**: `PaymentIntent` with status `canceled`.
**Side effects**: Only allowed when status is one of: `requires_payment_method`, `requires_confirmation`, `requires_action`, `requires_capture`. Releases any pending holds.

### 5.2 Charge Tools

#### `retrieve_charge`
**Purpose**: Get details about a specific charge.
**Parameters**: `charge_id` (required).
**Returns**: `Charge` object.

#### `list_charges`
**Purpose**: List charges, optionally filtered by PaymentIntent.
**Parameters**: `payment_intent_id` (optional filter).
**Returns**: Array of `Charge` objects.

### 5.3 Refund Tools

#### `create_refund`
**Purpose**: Issue a refund against a captured charge.
**Parameters**:
| Parameter | Type | Required | Description |
|---|---|---|---|
| `charge_id` | string | Yes* | The charge to refund (*or `payment_intent_id`) |
| `payment_intent_id` | string | Yes* | Alternative to `charge_id` |
| `amount` | integer | No | If omitted, full refund. If specified, partial. |
| `reason` | string | No | `duplicate`, `fraudulent`, `requested_by_customer` |
**Returns**: `Refund` object.
**Side effects**:
- Creates a Refund with `status=pending` → transitions to `succeeded`
- Updates `Charge.amount_refunded` and `PaymentIntent.amount_refunded`
- If full refund: sets `Charge.refunded=true`
- Partial refund allowed as long as `amount + existing refunds <= charge.amount_captured`
- Cannot refund a charge that is fully refunded or that failed

#### `list_refunds`
**Purpose**: List all refunds, optionally filtered.
**Parameters**: `charge_id` or `payment_intent_id` (optional).
**Returns**: Array of `Refund` objects.

### 5.4 Dispute Tools

#### `create_dispute`
**Purpose**: Simulate a customer opening a dispute against a charge. (In production this happens via the card network; in the environment the agent or system triggers it.)
**Parameters**:
| Parameter | Type | Required | Description |
|---|---|---|---|
| `charge_id` | string | Yes | The charge to dispute |
| `reason` | enum | Yes | `fraudulent`, `product_not_received`, `product_unacceptable`, `duplicate`, `general` |
**Returns**: `Dispute` object.
**Side effects**: Creates a Dispute with `status=needs_response`. Sets `Charge.disputed=true`. Starts a timer for evidence submission.

#### `submit_dispute_evidence`
**Purpose**: Submit evidence to contest a dispute.
**Parameters**:
| Parameter | Type | Required | Description |
|---|---|---|---|
| `dispute_id` | string | Yes | ID of the dispute |
| `evidence` | object | Yes | Fields: `product_description`, `customer_communication`, `shipping_documentation`, `shipping_tracking_number`, `receipt`, `refund_policy`, etc. |
**Returns**: `Dispute` with updated evidence.
**Side effects**: Transitions dispute to `under_review`. After internal review, it resolves to `won` or `lost`.

#### `accept_dispute`
**Purpose**: Accept liability for a dispute (forgoes evidence submission, refunds the amount).
**Parameters**: `dispute_id` (required).
**Returns**: `Dispute` with status `lost`.
**Side effects**: Automatically creates a refund for the disputed amount. Closes the dispute.

#### `list_disputes`
**Purpose**: List all disputes, optionally filtered by status.
**Parameters**: `status` (optional filter).
**Returns**: Array of `Dispute` objects.

### 5.5 PaymentMethod Tools

#### `create_payment_method`
**Purpose**: Create a payment method (card) for testing.
**Parameters**:
| Parameter | Type | Required | Description |
|---|---|---|---|
| `type` | enum | Yes | `card` |
| `card_number` | string | Yes | Test card number (e.g., `4242424242424242`) |
| `exp_month` | integer | Yes | Expiry month |
| `exp_year` | integer | Yes | Expiry year |
| `cvc` | string | No | CVC code |
| `billing_details` | object | No | Address info |
**Returns**: `PaymentMethod` object (with masked card data).
**Side effects**: Creates a reusable payment method. Some test numbers trigger specific behaviors (e.g., `4000000000000002` = declined, `4000002500003155` = requires 3DS).

#### `list_payment_methods`
**Purpose**: List available payment methods.
**Parameters**: None.
**Returns**: Array of `PaymentMethod` objects.

### 5.6 Transaction History Tool

#### `get_balance`
**Purpose**: Show the current merchant balance and recent transaction summary.
**Parameters**: None.
**Returns**: Object with `available_balance`, `pending_balance`, `total_volume`, `total_fees`, `recent_transactions` array.

---

## 6. Sources

| URL | What it contributed |
|---|---|
| [Stripe PaymentIntent API Reference](https://docs.stripe.com/api/payment_intents/object) | Complete field definitions, status enum, create/update/confirm operations for the central PaymentIntent entity |
| [Stripe Charge API Reference](https://docs.stripe.com/api/charges/object) | Charge entity fields, capture model, dispute/refund relationships, billing_details, failure modes |
| [Stripe Refund API Reference](https://docs.stripe.com/api/refunds/object) | Refund entity fields, full vs partial refund semantics, reason codes, lifecycles |
| [Stripe Dispute API Reference](https://docs.stripe.com/api/disputes/object) | Dispute entity, evidence structure, status lifecycle (warning → needs_response → under_review → won/lost) |
| [Stripe PaymentIntent Lifecycle](https://docs.stripe.com/payments/paymentintents/lifecycle) | State machine diagram and explanation: requires_payment_method → requires_confirmation → requires_action → processing → requires_capture → succeeded |
| [PayPal Payments v2 API](https://developer.paypal.com/docs/api/payments/v2/) | Authorization → Capture → Refund hierarchy, HATEOAS links, capture/void/reauthorize operations, seller_receivable_breakdown |
| [PayPal Disputes Lifecycle Reference](https://developer.paypal.com/docs/disputes/disputes-reference/) | Dispute stages: INQUIRY → CHARGEBACK → PRE_ARBITRATION → ARBITRATION → RESOLVED, available actions per stage |
| [PayPal Orders Capture](https://developer.paypal.com/serversdk/php/models/structures/orders-capture) | Order capture mechanics, final_capture semantics |
| [Square API Objects Index](https://developer.squareup.com/reference/square/objects) | Square Payment object structure, risk_evaluation, refund_ids relationship |
| [Square Payments API CreatePayment](https://developer.paypal.com/braintree/docs/guides/transactions/python) | source_id, idempotency key pattern |
| [Braintree Transaction Guide](https://developer.paypal.com/braintree/docs/guides/transactions/python) | Transaction statuses: authorized, submitted_for_settlement, settling, settled, voided, refunded |
| [Stripe Blog: Mental Model for Payments](https://stripe.dev/blog/building-a-mental-model-for-stripe-payments) | Conceptual overview of PaymentIntent as state machine, webhook synchronization |

---

## 7. Design Decisions

### 7.1 Centering on PaymentIntent (not Charge)
**Decision**: The primary entity is `PaymentIntent`, with `Charge` as a sub-entity, following Stripe's modern architecture (introduced 2019). This is the industry direction — PayPal's Orders API and Adyen's Checkout API also use intent-based workflows. It allows the environment to model the full auth-and-capture lifecycle cleanly.

### 7.2 Auth-and-capture as a core workflow
**Decision**: Support both `capture_method=automatic` (one-step) and `capture_method=manual` (two-step auth+ capture). The two-phase model is critical for many real-world use cases (fulfillment before capture, delayed settlement). PayPal's authorization → capture flow and Braintree's `submit_for_settlement` pattern both validate this.

### 7.3 Partial refunds as first-class
**Decision**: Allow multiple partial refunds against a single charge, with cumulative tracking via `amount_refunded`. This matches Stripe's behavior where a charge can be partially refunded repeatedly until fully refunded, at which point further refunds return an error.

### 7.4 Dispute workflow with evidence submission
**Decision**: Include a realistic dispute lifecycle with structured evidence fields, status transitions, and configurable outcomes (`won`/`lost`). PayPal's multi-stage lifecycle (Inquiry → Claim → Settlement) and Stripe's evidence `due_by` deadline were both considered. The simplified model captures the key decision point (submit evidence or accept) without over-complicating the state machine.

### 7.5 Pre-loaded test payment methods with behavior triggers
**Decision**: Include a set of pre-loaded card numbers that cause specific behaviors (e.g., `4242424242424242` = success, `4000000000000002` = decline, `4000002500003155` = 3DS required). This is directly modeled on Stripe's test card system and enables agents to exercise error/edge cases without needing real payment instruments.

### 7.6 Idempotency and error states
**Decision**: Key operations validate state-machine transitions and return appropriate errors (e.g., "Cannot refund a charge that has been fully refunded," "Cannot confirm a PaymentIntent that has already succeeded," "Cannot cancel a PaymentIntent in processing status"). These error conditions are essential for agent training — real payment APIs are strict about state validity.

### 7.7 Domain classification: `finance`
**Decision**: Although the environment is the natural counterpart to `ecommerce` ShoppingCart, its primary domain is `finance` because payment processing is fundamentally a financial operation — it involves monetary amounts, currency handling, ledgers, settlement, and dispute resolution. The existing `finance` domain has no payment-specific sub-domain yet, so this fills a natural slot there while being composable with the `ecommerce` ShoppingCart environment.

### 7.8 Relationship to ShoppingCart
**Decision**: The `PaymentGateway` environment is designed as a **standalone** environment that does not depend on ShoppingCart entities. However, the natural integration flow is: an agent using ShoppingCart would complete checkout → receive an order → then use PaymentGateway to `create_payment_intent` with the order's total, attach a payment method, confirm, and optionally handle refunds or disputes later. The metadata field on PaymentIntent/Charge allows passing order IDs for cross-reference.
