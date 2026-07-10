# Stripe Payment Intents API — Environment Specification

---

## 1. Existing-Environment Analysis

There are **no existing environments** — this is the first environment being generated. Since there is no catalogue to analyze for gaps, I have selected a well-documented, real-world API from the **Finance** domain that will serve as a strong foundation:

**Chosen direction: Stripe Payment Intents API** (domain: `finance`)

The Stripe Payments ecosystem is the most widely used online payment processing API, and its Payment Intents API is the modern, recommended payment flow. It features:
- A rich **state machine** with 6+ statuses
- Multiple cooperating **entities** (PaymentIntent, Customer, PaymentMethod, Charge, Refund)
- Clear **CRUD + lifecycle operations** per entity
- Well-documented real-world **business rules** (amounts in smallest currency units, capture methods, refund limits)
- An official **OpenAPI description** and SDKs in 7+ languages

---

## 2. Overview

The **Stripe Payment Intents API** enables merchants to collect payments online. A **PaymentIntent** represents the intent to collect payment from a customer and tracks the payment's status through its lifecycle.

### Core Resources and Their Relationships

```
Customer ──1:N──> PaymentMethod
Customer ──1:N──> PaymentIntent
PaymentIntent ──1:1──> Charge (on success)
PaymentIntent ──1:N──> Refund (via Charge)
PaymentMethod ──N:M──> PaymentIntent (attached at confirmation)
```

**Flow:**
1. Create a **Customer** (optional, to save payment methods)
2. Attach or create a **PaymentMethod** for the customer
3. Create a **PaymentIntent** with amount + currency
4. **Confirm** the PaymentIntent (optionally attaching a PaymentMethod)
5. On success, a **Charge** is created automatically
6. Optionally **Refund** the charge (in full or partially)

Source: [Stripe API Reference — Payment Intents](https://docs.stripe.com/api/payment_intents), [Stripe Tour of the API](https://docs.stripe.com/payments-api/tour.md)

---

## 3. Research Findings

### 3.1 Lifecycle / State Machine

From the official lifecycle documentation at [docs.stripe.com/payments/paymentintents/lifecycle](https://docs.stripe.com/payments/paymentintents/lifecycle):

| Status | Description |
|---|---|
| `requires_payment_method` | Initial state after creation. No payment method attached yet. |
| `requires_confirmation` | Payment method is attached. Ready to confirm. (Often skipped) |
| `requires_action` | Additional auth needed (e.g., 3D Secure). |
| `processing` | Asynchronous payment method (bank debits) — may take days. |
| `requires_capture` | Manual capture mode — funds authorized but not captured. |
| `succeeded` | Payment completed. Funds in account. |
| `canceled` | Payment canceled before success. Irreversible. |

If a payment attempt **fails**, the status returns to `requires_payment_method` for retry.

### 3.2 Amounts and Currencies

- All amounts are in the **smallest currency unit** (cents for USD, yen for JPY) — integers only.
- **135+ currencies** supported. Zero-decimal currencies (JPY, KRW, etc.) don't multiply by 100.
- Source: [Stripe Currencies Documentation](https://docs.stripe.com/currencies)

### 3.3 Payment Methods

- Type field with 58+ payment method types (card, us_bank_account, ideal, sepa_debit, etc.)
- For this environment: focus on **`card`** type (Visa, Mastercard, etc.) as the canonical example.
- Source: [Stripe PaymentMethod Object](https://docs.stripe.com/api/payment_methods/object)

### 3.4 Charges

- Created automatically upon successful PaymentIntent confirmation.
- Can be **captured** (in manual capture mode) or created already captured.
- Have `status`: `succeeded`, `pending`, `failed`.
- Source: [Stripe Charge Object](https://docs.stripe.com/api/charges/object)

### 3.5 Refunds

- Created against a Charge (or PaymentIntent).
- Partial refunds are allowed — multiple refunds until full amount refunded.
- Statuses: `pending`, `requires_action`, `succeeded`, `failed`, `canceled`.
- Source: [Stripe Refund Object](https://docs.stripe.com/api/refunds/object)

---

## 4. Entities

### 4.1 `customer`

**Purpose:** Represents a customer of your business. Stores contact info, saved payment methods, and balance.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | auto-generated (prefix `cus_`) | — | Unique identifier |
| `name` | string | max 500 chars | null | Customer's full name |
| `email` | string | valid email, max 512 chars | null | Email address |
| `phone` | string | max 50 chars | null | Phone number |
| `description` | string | max 500 chars | null | Arbitrary description |
| `balance` | integer | — | 0 | Account balance in cents (negative = credit) |
| `currency` | string | ISO 4217 lowercase, nullable | null | Default currency for billing |
| `delinquent` | boolean | — | false | Whether customer has unpaid invoices |
| `address` | object | see Address sub-fields | null | Mailing address |
| `metadata` | map | key: string (max 40 chars), value: string (max 500 chars) | {} | Key-value store |
| `created` | timestamp | auto-set, Unix epoch seconds | — | Creation time |
| `livemode` | boolean | — | false | Whether in live mode |

**Address sub-fields:** `city`, `country` (ISO 3166-1 alpha-2), `line1`, `line2`, `postal_code`, `state` — all nullable strings.

Source: [Stripe Customer Object](https://docs.stripe.com/api/customers/object)

---

### 4.2 `payment_method`

**Purpose:** Represents a payment method (card, bank account, wallet, etc.) that can be used for payments.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | auto-generated (prefix `pm_`) | — | Unique identifier |
| `type` | string (enum) | one of: `card`, `us_bank_account`, etc. | — | Type of payment method |
| `customer` | string | ref to `customer.id`, nullable | null | Customer this PM is saved to |
| `billing_details` | object | see below | — | Billing information |
| `card` | object (nullable) | present when `type=card` | null | Card-specific details |
| `metadata` | map | key-value pairs | {} | Key-value store |
| `created` | timestamp | Unix epoch seconds | — | Creation time |
| `livemode` | boolean | — | false | Live mode flag |

**`billing_details` sub-fields:** `address` (object with city, country, line1, line2, postal_code, state), `email`, `name`, `phone` — all nullable.

**`card` sub-fields (when type is `card`):**
| Field | Type | Description |
|---|---|---|
| `brand` | string enum | `visa`, `mastercard`, `amex`, `discover`, `diners`, `jcb`, `unionpay`, `unknown` |
| `last4` | string | Last 4 digits of card number |
| `exp_month` | integer | Expiration month (1-12) |
| `exp_year` | integer | Expiration year (e.g., 2027) |
| `fingerprint` | string | Uniquely identifies this card number |
| `funding` | string enum | `credit`, `debit`, `prepaid`, `unknown` |
| `country` | string | Issuing country (ISO 3166-1 alpha-2) |
| `checks` | object | AVS/CVC check results: `address_line1_check`, `address_postal_code_check`, `cvc_check` (each: `pass`, `fail`, `unavailable`, `unchecked`) |

Source: [Stripe PaymentMethod Object](https://docs.stripe.com/api/payment_methods/object)

---

### 4.3 `payment_intent`

**Purpose:** The core entity — tracks a payment from creation through to success or failure.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | auto-generated (prefix `pi_`) | — | Unique identifier |
| `amount` | integer | min varies by currency (e.g., $0.50 USD), max 8 digits (99,999,999) | — | Amount in smallest currency unit |
| `amount_capturable` | integer | computed, ≤ amount | 0 | Amount still capturable |
| `amount_received` | integer | computed, ≤ amount | 0 | Amount received so far |
| `currency` | string | ISO 4217 lowercase, supported currency | — | Three-letter currency code |
| `customer` | string (nullable) | ref to `customer.id` | null | Customer this PI is for |
| `payment_method` | string (nullable) | ref to `payment_method.id` | null | Payment method used/attached |
| `status` | string (enum) | see state machine | `requires_payment_method` | Current status |
| `capture_method` | string (enum) | `automatic`, `manual` | `automatic` | When to capture funds |
| `confirmation_method` | string (enum) | `automatic`, `manual` | `automatic` | How to confirm |
| `description` | string | max 500 chars | null | Description |
| `receipt_email` | string | valid email, max 800 chars | null | Email for receipt |
| `statement_descriptor` | string | max 22 chars | null | Statement descriptor |
| `statement_descriptor_suffix` | string | max 22 chars | null | Statement descriptor suffix |
| `last_payment_error` | object (nullable) | — | null | Error from last failed attempt |
| `cancellation_reason` | string (nullable) | enum: `duplicate`, `fraudulent`, `requested_by_customer`, `abandoned`, `failed_invoice` | null | Why canceled |
| `metadata` | map | key-value pairs | {} | Key-value store |
| `created` | timestamp | Unix epoch seconds | — | Creation time |
| `livemode` | boolean | — | false | Live mode flag |

**`last_payment_error` sub-fields (when present):** `type` (string: `api_error`, `card_error`, `idempotency_error`, `invalid_request_error`, `rate_limit_error`), `code` (string: `card_declined`, `expired_card`, `incorrect_cvc`, `processing_error`, `insufficient_funds`, etc.), `message` (string), `charge` (nullable string reference to Charge ID).

Source: [Stripe PaymentIntent Object](https://docs.stripe.com/api/payment_intents/object)

---

### 4.4 `charge`

**Purpose:** Represents a single attempt to move money into the merchant's Stripe account. Created automatically when a PaymentIntent succeeds.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | auto-generated (prefix `ch_`) | — | Unique identifier |
| `amount` | integer | — | — | Amount in smallest currency unit |
| `amount_captured` | integer | ≤ amount | — | Amount captured |
| `amount_refunded` | integer | ≤ amount_captured | 0 | Amount refunded |
| `currency` | string | ISO 4217 lowercase | — | Currency code |
| `customer` | string (nullable) | ref to `customer.id` | null | Customer this charge is for |
| `payment_intent` | string (nullable) | ref to `payment_intent.id` | null | Parent PaymentIntent |
| `payment_method` | string (nullable) | ref to `payment_method.id` | null | Payment method used |
| `status` | string (enum) | `succeeded`, `pending`, `failed` | — | Status of the charge |
| `captured` | boolean | — | true | Whether charge has been captured |
| `paid` | boolean | — | true | Whether charge was paid |
| `refunded` | boolean | — | false | Whether fully refunded |
| `disputed` | boolean | — | false | Whether disputed |
| `billing_details` | object | same as PaymentMethod | — | Billing info at time of transaction |
| `outcome` | object (nullable) | — | null | Network outcome details |
| `failure_code` | string (nullable) | — | null | Failure code if failed |
| `failure_message` | string (nullable) | — | null | Failure message if failed |
| `receipt_email` | string (nullable) | — | null | Email receipt was sent to |
| `receipt_url` | string (nullable) | — | null | URL for receipt |
| `created` | timestamp | Unix epoch seconds | — | Creation time |

**`outcome` sub-fields:** `network_status` (string enum: `approved_by_network`, `declined_by_network`, `not_sent_to_network`, `reversed_after_approval`), `reason` (nullable string), `risk_level` (string enum: `normal`, `elevated`, `highest`, `not_assessed`, `unknown`), `risk_score` (nullable integer), `seller_message` (string), `type` (string enum: `authorized`, `manual_review`, `issuer_declined`, `blocked`, `invalid`).

Source: [Stripe Charge Object](https://docs.stripe.com/api/charges/object)

---

### 4.5 `refund`

**Purpose:** Represents a refund of a charge, either full or partial.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | auto-generated (prefix `re_`) | — | Unique identifier |
| `amount` | integer | > 0, ≤ remaining unrefunded amount | — | Amount refunded in smallest currency unit |
| `charge` | string (nullable) | ref to `charge.id` | null | Charge being refunded |
| `payment_intent` | string (nullable) | ref to `payment_intent.id` | null | PaymentIntent being refunded |
| `currency` | string | ISO 4217 lowercase | — | Currency code |
| `status` | string (enum) | `pending`, `requires_action`, `succeeded`, `failed`, `canceled` | — | Status of the refund |
| `reason` | string (nullable) | enum: `duplicate`, `fraudulent`, `requested_by_customer`, `expired_uncaptured_charge` | null | Reason for refund |
| `failure_reason` | string (nullable) | — | null | Why refund failed (if failed) |
| `metadata` | map | key-value pairs | {} | Key-value store |
| `created` | timestamp | Unix epoch seconds | — | Creation time |

Source: [Stripe Refund Object](https://docs.stripe.com/api/refunds/object)

---

## 5. Tools

### 5.1 Customer Tools

#### `customer_create`
**Purpose:** Create a new customer.

| Parameter | Type | Default | Description |
|---|---|---|---|
| `name` | string | null | Customer's full name |
| `email` | string | null | Email address |
| `phone` | string | null | Phone number |
| `description` | string | null | Arbitrary description |
| `balance` | integer | 0 | Initial account balance (cents) |
| `currency` | string | null | Default currency |
| `address` | object | null | Mailing address |
| `metadata` | map | {} | Key-value pairs |

**Returns:** The created `customer` object.
**Errors:** `invalid_request_error` if email malformed.

#### `customer_retrieve`
**Purpose:** Retrieve a customer by ID.

| Parameter | Type | Default | Description |
|---|---|---|---|
| `customer` | string | — | Customer ID (`cus_xxx`) |

**Returns:** The `customer` object.
**Errors:** `resource_missing` if not found.

#### `customer_update`
**Purpose:** Update a customer's properties.

| Parameter | Type | Default | Description |
|---|---|---|---|
| `customer` | string | — | Customer ID |
| `name` | string | null (no change) | New full name |
| `email` | string | null (no change) | New email |
| `phone` | string | null (no change) | New phone |
| `description` | string | null (no change) | New description |
| `balance` | integer | null (no change) | New balance |
| `address` | object | null (no change) | New address |
| `metadata` | map | null (no change) | New metadata |

**Returns:** The updated `customer` object.
**Errors:** `resource_missing` if not found.

#### `customer_list`
**Purpose:** List all customers (with pagination).

| Parameter | Type | Default | Description |
|---|---|---|---|
| `limit` | integer | 10 | Max records to return (1-100) |
| `starting_after` | string | null | Cursor for pagination |
| `email` | string | null | Filter by exact email |

**Returns:** List of `customer` objects.

#### `customer_delete`
**Purpose:** Delete a customer. Cannot delete customers with non-zero balance.

| Parameter | Type | Default | Description |
|---|---|---|---|
| `customer` | string | — | Customer ID |

**Returns:** `{id, deleted: true}`.
**Errors:** `resource_missing` if not found; `invalid_request_error` if balance ≠ 0.

Sources: [Stripe Customers API](https://docs.stripe.com/api/customers)

---

### 5.2 PaymentMethod Tools

#### `payment_method_create`
**Purpose:** Create a card payment method.

| Parameter | Type | Default | Description |
|---|---|---|---|
| `type` | string (enum) | — | Must be `card` |
| `card[number]` | string | — | Card number (e.g., "4242424242424242") |
| `card[exp_month]` | integer | — | Expiration month (1-12) |
| `card[exp_year]` | integer | — | Expiration year (e.g., 2027) |
| `card[cvc]` | string | null | CVC code |
| `billing_details` | object | null | Name, address, email, phone |
| `metadata` | map | {} | Key-value pairs |

**Returns:** The created `payment_method` object.
**Errors:** `card_error` if card declined or invalid.

#### `payment_method_retrieve`
**Purpose:** Retrieve a payment method by ID.

| Parameter | Type | Default | Description |
|---|---|---|---|
| `payment_method` | string | — | PaymentMethod ID (`pm_xxx`) |

**Returns:** The `payment_method` object.
**Errors:** `resource_missing` if not found.

#### `payment_method_attach`
**Purpose:** Attach a payment method to a customer.

| Parameter | Type | Default | Description |
|---|---|---|---|
| `payment_method` | string | — | PaymentMethod ID |
| `customer` | string | — | Customer ID |

**Returns:** The `payment_method` object with customer set.
**Errors:** `resource_missing` if not found.

#### `payment_method_detach`
**Purpose:** Detach a payment method from a customer.

| Parameter | Type | Default | Description |
|---|---|---|---|
| `payment_method` | string | — | PaymentMethod ID |

**Returns:** The `payment_method` object with customer set to null.

#### `payment_method_list`
**Purpose:** List payment methods for a customer.

| Parameter | Type | Default | Description |
|---|---|---|---|
| `customer` | string | — | Customer ID |
| `type` | string | `card` | Filter by type |
| `limit` | integer | 10 | Max records |

**Returns:** List of `payment_method` objects.

Sources: [Stripe PaymentMethods API](https://docs.stripe.com/api/payment_methods)

---

### 5.3 PaymentIntent Tools

#### `payment_intent_create`
**Purpose:** Create a new PaymentIntent.

| Parameter | Type | Default | Description |
|---|---|---|---|
| `amount` | integer | — | Amount in smallest currency unit |
| `currency` | string | — | ISO 4217 lowercase currency code |
| `customer` | string | null | Customer ID |
| `payment_method` | string | null | PaymentMethod ID to attach |
| `capture_method` | string | `automatic` | `automatic` or `manual` |
| `confirmation_method` | string | `automatic` | `automatic` or `manual` |
| `description` | string | null | Description |
| `receipt_email` | string | null | Email for receipt |
| `statement_descriptor` | string | null | Max 22 chars |
| `statement_descriptor_suffix` | string | null | Max 22 chars |
| `metadata` | map | {} | Key-value pairs |

**Returns:** Created `payment_intent` object with `status: "requires_payment_method"`.
**Errors:** `invalid_request_error` if amount invalid or currency unsupported.

#### `payment_intent_retrieve`
**Purpose:** Retrieve a PaymentIntent by ID.

| Parameter | Type | Default | Description |
|---|---|---|---|
| `payment_intent` | string | — | PaymentIntent ID (`pi_xxx`) |

**Returns:** The `payment_intent` object.
**Errors:** `resource_missing` if not found.

#### `payment_intent_update`
**Purpose:** Update a PaymentIntent (e.g., change amount, add metadata).

| Parameter | Type | Default | Description |
|---|---|---|---|
| `payment_intent` | string | — | PaymentIntent ID |
| `amount` | integer | null (no change) | New amount |
| `currency` | string | null (no change) | New currency |
| `description` | string | null (no change) | New description |
| `receipt_email` | string | null (no change) | New receipt email |
| `metadata` | map | null (no change) | New metadata |
| `statement_descriptor` | string | null (no change) | New statement descriptor |
| `statement_descriptor_suffix` | string | null (no change) | New suffix |

**Returns:** Updated `payment_intent` object.
**Errors:** `invalid_request_error` if status is `succeeded` or `canceled`.

#### `payment_intent_confirm`
**Purpose:** Confirm the PaymentIntent, attempting to complete the payment.

| Parameter | Type | Default | Description |
|---|---|---|---|
| `payment_intent` | string | — | PaymentIntent ID |
| `payment_method` | string | null | PaymentMethod to use |
| `receipt_email` | string | null | Override receipt email |

**Behavior:** If `payment_method` is provided, attaches it first. Attempts to charge. On success, creates a `charge` and sets status to `succeeded`. If 3D Secure required, sets status to `requires_action`. On failure, returns to `requires_payment_method`.

**Returns:** The `payment_intent` object with updated status.
**Errors:** `card_error` if card declined; `invalid_request_error` if already succeeded/canceled.

#### `payment_intent_cancel`
**Purpose:** Cancel a PaymentIntent.

| Parameter | Type | Default | Description |
|---|---|---|---|
| `payment_intent` | string | — | PaymentIntent ID |
| `cancellation_reason` | string | null | `duplicate`, `fraudulent`, `requested_by_customer`, `abandoned` |

**Behavior:** Can only cancel if status is `requires_payment_method`, `requires_confirmation`, `requires_action`, or `processing` (for certain payment methods). Irreversible.

**Returns:** The `payment_intent` object with `status: "canceled"`.
**Errors:** `invalid_request_error` if status is `succeeded` or already `canceled`.

#### `payment_intent_capture`
**Purpose:** Capture funds from a PaymentIntent in manual capture mode.

| Parameter | Type | Default | Description |
|---|---|---|---|
| `payment_intent` | string | — | PaymentIntent ID |
| `amount_to_capture` | integer | null (full amount) | Amount to capture (partial capture) |

**Behavior:** Only valid when `status == "requires_capture"`. Captures authorized funds. On success, sets status to `succeeded`.

**Returns:** The `payment_intent` object.
**Errors:** `invalid_request_error` if status ≠ `requires_capture`.

#### `payment_intent_list`
**Purpose:** List all PaymentIntents.

| Parameter | Type | Default | Description |
|---|---|---|---|
| `customer` | string | null | Filter by customer |
| `limit` | integer | 10 | Max records (1-100) |
| `starting_after` | string | null | Cursor |
| `created` | object | null | Filter by creation time range `{gt, gte, lt, lte}` |

**Returns:** List of `payment_intent` objects.

Sources: [Stripe PaymentIntents API](https://docs.stripe.com/api/payment_intents)

---

### 5.4 Charge Tools

#### `charge_retrieve`
**Purpose:** Retrieve a charge by ID.

| Parameter | Type | Default | Description |
|---|---|---|---|
| `charge` | string | — | Charge ID (`ch_xxx`) |

**Returns:** The `charge` object.
**Errors:** `resource_missing` if not found.

#### `charge_list`
**Purpose:** List all charges.

| Parameter | Type | Default | Description |
|---|---|---|---|
| `customer` | string | null | Filter by customer |
| `payment_intent` | string | null | Filter by PaymentIntent |
| `limit` | integer | 10 | Max records (1-100) |
| `starting_after` | string | null | Cursor |
| `created` | object | null | Filter by creation time |

**Returns:** List of `charge` objects.

#### `charge_update`
**Purpose:** Update a charge's metadata/description.

| Parameter | Type | Default | Description |
|---|---|---|---|
| `charge` | string | — | Charge ID |
| `description` | string | null (no change) | New description |
| `metadata` | map | null (no change) | New metadata |
| `receipt_email` | string | null (no change) | New receipt email |

**Returns:** Updated `charge` object.
**Errors:** `resource_missing` if not found.

Sources: [Stripe Charges API](https://docs.stripe.com/api/charges)

---

### 5.5 Refund Tools

#### `refund_create`
**Purpose:** Refund a charge (full or partial).

| Parameter | Type | Default | Description |
|---|---|---|---|
| `charge` | string | null | Charge ID to refund |
| `payment_intent` | string | null | PaymentIntent ID to refund (alternative to charge) |
| `amount` | integer | null (full amount) | Amount to refund in smallest currency unit |
| `reason` | string | null | `duplicate`, `fraudulent`, `requested_by_customer` |
| `metadata` | map | {} | Key-value pairs |

**Behavior:** One of `charge` or `payment_intent` must be provided. Cannot refund more than the remaining unrefunded amount.

**Returns:** The created `refund` object.
**Errors:** `invalid_request_error` if already fully refunded, or amount exceeds remaining balance.

#### `refund_retrieve`
**Purpose:** Retrieve a refund by ID.

| Parameter | Type | Default | Description |
|---|---|---|---|
| `refund` | string | — | Refund ID (`re_xxx`) |

**Returns:** The `refund` object.
**Errors:** `resource_missing` if not found.

#### `refund_update`
**Purpose:** Update a refund's metadata.

| Parameter | Type | Default | Description |
|---|---|---|---|
| `refund` | string | — | Refund ID |
| `metadata` | map | null (no change) | New metadata |

**Returns:** Updated `refund` object.

#### `refund_list`
**Purpose:** List all refunds.

| Parameter | Type | Default | Description |
|---|---|---|---|
| `charge` | string | null | Filter by charge |
| `payment_intent` | string | null | Filter by PaymentIntent |
| `limit` | integer | 10 | Max records (1-100) |
| `starting_after` | string | null | Cursor |

**Returns:** List of `refund` objects.

#### `refund_cancel`
**Purpose:** Cancel a refund with `pending` status.

| Parameter | Type | Default | Description |
|---|---|---|---|
| `refund` | string | — | Refund ID |

**Behavior:** Only works if refund `status == "pending"`.
**Returns:** Updated `refund` object with `status: "canceled"`.
**Errors:** `invalid_request_error` if status ≠ `pending`.

Sources: [Stripe Refunds API](https://docs.stripe.com/api/refunds)

---

## 6. State & Rules

### 6.1 PaymentIntent State Machine

```
                    ┌─────────────────────────────┐
                    │  requires_payment_method     │◄────┐
                    └──────────┬──────────────────┘     │
                               │ attach PM              │ payment failure
                               ▼                        │
                    ┌─────────────────────────────┐    │
                    │  requires_confirmation      │────┘
                    └──────────┬──────────────────┘
                               │ confirm
                               ▼
                    ┌─────────────────────────────┐
                    │  requires_action            │
                    │  (3D Secure needed)         │
                    └──────────┬──────────────────┘
                               │ authentication
                               ▼
          ┌──────────────────────────────────────┐
          │              processing              │
          │   (async payment methods only)       │
          └──────────┬───────────────┬───────────┘
                     │               │
                     ▼               ▼
          ┌─────────────────┐  ┌─────────────────┐
          │ requires_capture│  │   succeeded     │
          │ (manual capture)│  │                 │
          └──────────┬──────┘  └────────┬────────┘
                     │ capture          │
                     ▼                  │
          ┌─────────────────┐           │
          │   succeeded     │◄──────────┘
          └─────────────────┘

     Any state EXCEPT succeeded/processing:
          ──cancel──► canceled (irreversible)
```

**Transition Rules:**
- **create** → `requires_payment_method`
- **confirm** (with PM, no 3DS) → `succeeded` (creates Charge)
- **confirm** (with PM, 3DS needed) → `requires_action`
- **confirm** (async PM) → `processing`
- **confirm** (manual capture) → `requires_capture`
- **confirm** (fails) → `requires_payment_method`
- **cancel** (from `requires_payment_method`, `requires_confirmation`, `requires_action`) → `canceled`
- **capture** (from `requires_capture`) → `succeeded`
- **3DS authentication complete** (from `requires_action`) → `succeeded` or `processing` or `requires_capture`

### 6.2 Refund State Machine

```
pending ──► succeeded
pending ──► failed
pending ──► canceled  (via cancel tool)
pending ──► requires_action ──► succeeded
```

### 6.3 Cross-Entity Rules

1. **A PaymentIntent can have at most one successful Charge.** Once a PaymentIntent reaches `succeeded`, no further charges can be created from it.

2. **A Charge can have multiple Refunds.** Partial refunds accumulate; `charge.amount_refunded` tracks the total. When `amount_refunded >= amount`, `charge.refunded` becomes `true` and no more refunds are allowed.

3. **Refund amount limits.** A refund's amount cannot exceed `charge.amount - charge.amount_refunded`.

4. **PaymentMethod to Customer binding.** A PaymentMethod is either unattached (no customer) or attached to exactly one customer. Before attaching to a different customer, it must be detached first.

5. **Manual capture flow.** If `capture_method=manual`, confirming the PaymentIntent authorizes the funds but doesn't capture them. The `payment_intent_capture` tool must be called within a limited time window (typically 7 days) or the authorization expires.

6. **Amount consistency.** The `amount` field on a PaymentIntent cannot be changed after confirmation or if status is `succeeded` or `canceled`.

7. **Currency consistency.** A PaymentIntent's currency cannot be changed after creation.

8. **Minimum amount.** The minimum charge amount is $0.50 USD (or equivalent in other currencies). Source: [Stripe PaymentIntent docs](https://docs.stripe.com/api/payment_intents/create)

9. **Maximum amount.** Amount supports up to eight digits (max 99,999,999 in smallest currency unit).

### 6.4 Temporal Rules

- Uncaptured authorizations **expire after 7 days** (the Charge status changes, and the PaymentIntent moves from `requires_capture` back to `requires_payment_method`).
- Refunds typically complete within **5-10 business days** for card payments, but for the environment, refunds transition from `pending` to `succeeded` almost immediately.

---

## 7. Reference Data

### 7.1 Supported Currencies (20 common entries)

Based on [Stripe Supported Currencies](https://docs.stripe.com/currencies):

| Code | Name | Decimal Places | Zero-decimal? |
|---|---|---|---|
| `usd` | US Dollar | 2 | No |
| `eur` | Euro | 2 | No |
| `gbp` | British Pound | 2 | No |
| `cad` | Canadian Dollar | 2 | No |
| `aud` | Australian Dollar | 2 | No |
| `jpy` | Japanese Yen | 0 | **Yes** |
| `cny` | Chinese Renminbi Yuan | 2 | No |
| `inr` | Indian Rupee | 2 | No |
| `brl` | Brazilian Real | 2 | No |
| `chf` | Swiss Franc | 2 | No |
| `sek` | Swedish Krona | 2 | No |
| `nok` | Norwegian Krone | 2 | No |
| `dkk` | Danish Krone | 2 | No |
| `sgd` | Singapore Dollar | 2 | No |
| `hkd` | Hong Kong Dollar | 2 | No |
| `krw` | South Korean Won | 0 | **Yes** |
| `mxn` | Mexican Peso | 2 | No |
| `nzd` | New Zealand Dollar | 2 | No |
| `thb` | Thai Baht | 2 | No |
| `zar` | South African Rand | 2 | No |

### 7.2 Card Brands

| Brand | Code | Description |
|---|---|---|
| Visa | `visa` | Starts with 4 |
| Mastercard | `mastercard` | Starts with 51-55, 2221-2720 |
| American Express | `amex` | Starts with 34, 37 |
| Discover | `discover` | Starts with 6011, 65 |
| Diners Club | `diners` | Starts with 300-305, 36, 38 |
| JCB | `jcb` | Starts with 3528-3589 |
| UnionPay | `unionpay` | Starts with 62 |
| Unknown | `unknown` | Unrecognized card brand |

### 7.3 Test Card Numbers (for simulation)

| Number | Brand | Result |
|---|---|---|
| `4242424242424242` | Visa | Succeeds |
| `4000056655665556` | Visa (debit) | Succeeds |
| `5555555555554444` | Mastercard | Succeeds |
| `2223003122003222` | Mastercard | Succeeds |
| `378282246310005` | American Express | Succeeds |
| `6011111111111117` | Discover | Succeeds |
| `4000000000000002` | Visa | Charge declined |
| `4000000000009995` | Visa | Insufficient funds |
| `4000000000003220` | Visa | 3D Secure required |
| `4000000000003063` | Visa | CVC check fails |
| `4000000000000127` | Visa | Incorrect CVC |
| `4000000000000069` | Visa | Expired card |
| `4000000000000119` | Visa | Processing error |
| `4000002500003155` | Visa | Requires PIN |
| `4000002760003184` | Visa | Requires online PIN |
| `4000008260003178` | Visa | Requires 3DS 2 |

Source: [Stripe Testing documentation](https://docs.stripe.com/testing)

### 7.4 Error Codes for Charge Attempts

| Code | Meaning |
|---|---|
| `card_declined` | Generic decline |
| `expired_card` | Card has expired |
| `incorrect_cvc` | CVC code is incorrect |
| `incorrect_number` | Card number is invalid |
| `invalid_cvc` | CVC format invalid |
| `invalid_expiry_month` | Expiry month invalid |
| `invalid_expiry_year` | Expiry year invalid |
| `invalid_number` | Card number format invalid |
| `processing_error` | Processing error |
| `insufficient_funds` | Insufficient funds |
| `fraudulent` | Fraud risk block |
| `stolen_card` | Card reported stolen |
| `lost_card` | Card reported lost |
| `currency_not_supported` | Currency not supported by card |

### 7.5 PaymentIntent Cancellation Reasons

| Reason | Description |
|---|---|
| `duplicate` | Payment was a duplicate |
| `fraudulent` | Payment was fraudulent |
| `requested_by_customer` | Customer requested cancellation |
| `abandoned` | Customer abandoned the payment |
| `failed_invoice` | Invoice payment failed (auto-cancel) |

---

### Primary Sources

1. [Stripe API Reference — Payment Intents](https://docs.stripe.com/api/payment_intents)
2. [Stripe PaymentIntent Lifecycle](https://docs.stripe.com/payments/paymentintents/lifecycle)
3. [Stripe PaymentIntent Object](https://docs.stripe.com/api/payment_intents/object)
4. [Stripe Customer Object](https://docs.stripe.com/api/customers/object)
5. [Stripe PaymentMethod Object](https://docs.stripe.com/api/payment_methods/object)
6. [Stripe Charge Object](https://docs.stripe.com/api/charges/object)
7. [Stripe Refund Object](https://docs.stripe.com/api/refunds/object)
8. [Stripe Supported Currencies](https://docs.stripe.com/currencies)
9. [Stripe Tour of the API](https://docs.stripe.com/payments-api/tour.md)
10. [Stripe Testing — Test Cards](https://docs.stripe.com/testing)