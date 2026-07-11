# Stripe Payments (Finance Domain)

## 1. Direction
**Stripe Payments** — a faithful reproduction of Stripe's REST API for payment processing, filling the **finance** domain gap. No existing environment covers payment lifecycles, money movement, or financial state machines.

## 2. Overview
Stripe Payments lets an agent accept, manage, and dispute payments. The core resource is the **PaymentIntent**, which guides a payment from creation through optional 3D Secure authentication to success or failure. Each PaymentIntent creates at most one successful **Charge** — the record of money moving into the account. Charges can be **Refunded** (partially or fully), and customers can **Dispute** charges with their bank. **Customers** store contact info and saved **PaymentMethods** (cards, bank accounts, etc.). The environment models the full PaymentIntent state machine (`requires_payment_method` → `requires_confirmation` → `requires_action` → `processing` → `requires_capture` → `succeeded`/`canceled`) and the subordinate lifecycles of charges, refunds, and disputes.

**Primary sources:** [Stripe API Reference](https://docs.stripe.com/api), [Payment Intents API](https://docs.stripe.com/payments/payment-intents), [PaymentIntent lifecycle](https://docs.stripe.com/payments/paymentintents/lifecycle), [Payment status mapping](https://docs.stripe.com/payments/payment-intents/verifying-status), [Charge object](https://docs.stripe.com/api/charges/object), [Refund object](https://docs.stripe.com/api/refunds/object), [Dispute object](https://docs.stripe.com/api/disputes/object), [Customer object](https://docs.stripe.com/api/customers/object), [PaymentMethod object](https://docs.stripe.com/api/payment_methods/object).

## 3. Entities

### 3.1 Customer
**Purpose:** Represents a customer you can charge. Holds contact info and acts as a container for saved payment methods.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | Pattern: `cus_` prefix + alphanumeric, auto-generated | — | Unique identifier. |
| `name` | string or null | Max 256 chars | null | Full name or business name. |
| `email` | string or null | Max 512 chars | null | Email address. |
| `phone` | string or null | Max 20 chars | null | Phone number. |
| `description` | string or null | Max 500 chars | null | Arbitrary description. |
| `address` | object or null | `{line1, line2, city, state, postal_code, country}` | null | Customer's address. |
| `shipping` | object or null | `{name, phone, address}` | null | Shipping information. |
| `balance` | integer | ≥ 0 | 0 | Credit balance (in smallest currency unit). |
| `currency` | string or null | ISO 4217 lowercase | null | Currency for the balance. |
| `delinquent` | boolean | — | false | Whether the customer has an unpaid invoice. |
| `created` | timestamp (Unix) | Auto-set | — | When created. Immutable. |
| `metadata` | dict | Up to 50 keys, each key/value max 500 chars | {} | Key-value store. |
| `invoice_prefix` | string | Auto-generated | — | Prefix for invoice numbers. |
| `tax_exempt` | enum | `"none"`, `"exempt"`, `"reverse"` | `"none"` | Tax exemption status. |

**Source:** [Stripe Customer object](https://docs.stripe.com/api/customers/object)

### 3.2 PaymentIntent
**Purpose:** The core payment tracking object. One PaymentIntent per order/customer session. Tracks payment from creation through authentication to completion, with a well-defined state machine.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | Pattern: `pi_` prefix + alphanumeric, auto-generated | — | Unique identifier. |
| `amount` | integer | Min $0.50 USD equivalent in smallest currency unit, 8 digits max | — | Amount to collect. |
| `amount_capturable` | integer | Auto-computed | 0 | Amount still capturable (if capture_method=manual). |
| `amount_received` | integer | Auto-computed | 0 | Amount received so far. |
| `currency` | string | ISO 4217 lowercase, must be supported | — | Three-letter currency code. |
| `status` | enum | See state machine below | `"requires_payment_method"` | Current status. |
| `capture_method` | enum | `"automatic"` or `"manual"` | `"automatic"` | When to capture payment. |
| `confirmation_method` | enum | `"automatic"` or `"manual"` | `"automatic"` | How to confirm. |
| `client_secret` | string | Auto-generated | — | Secret key for client-side confirmation. |
| `customer` | string or null | References Customer.id | null | Customer this PaymentIntent is for. |
| `description` | string or null | Max 500 chars | null | Description. |
| `payment_method` | string or null | References PaymentMethod.id | null | Payment method used. |
| `payment_method_types` | list[string] | Each from supported PM types | `["card"]` | Allowed payment methods. |
| `receipt_email` | string or null | Max 800 chars | null | Email for receipt. |
| `shipping` | object or null | — | null | Shipping information. |
| `statement_descriptor` | string or null | Max 22 chars | null | Statement descriptor. |
| `statement_descriptor_suffix` | string or null | Max 22 chars | null | Suffix appended to account prefix. |
| `last_payment_error` | object or null | — | null | Error from last failed attempt. |
| `latest_charge` | string or null | References Charge.id | null | Most recent charge created. |
| `next_action` | object or null | — | null | Next action required (e.g., 3DS redirect). |
| `canceled_at` | timestamp or null | — | null | When canceled. |
| `cancellation_reason` | string or null | `"duplicate"`, `"fraudulent"`, `"requested_by_customer"`, `"abandoned"` | null | Why canceled. |
| `created` | timestamp (Unix) | Auto-set | — | When created. Immutable. |
| `metadata` | dict | — | {} | Key-value store. |

**Source:** [Stripe PaymentIntent object](https://docs.stripe.com/api/payment_intents/object), [PaymentIntent lifecycle](https://docs.stripe.com/payments/paymentintents/lifecycle)

### 3.3 Charge
**Purpose:** A single attempt to move money into the account. Created when a PaymentIntent is confirmed (or directly in legacy flows). Each PaymentIntent creates at most one successful charge.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | Pattern: `ch_` prefix + alphanumeric, auto-generated | — | Unique identifier. |
| `amount` | integer | Same constraints as PaymentIntent.amount | — | Amount charged. |
| `amount_captured` | integer | ≤ amount | 0 | Amount captured (can be less than amount for partial capture). |
| `amount_refunded` | integer | ≥ 0 | 0 | Amount refunded. |
| `currency` | string | ISO 4217 lowercase | — | Currency. |
| `status` | enum | `"succeeded"`, `"pending"`, `"failed"` | `"succeeded"` | Payment status. |
| `captured` | boolean | — | true | Whether charge has been captured. |
| `paid` | boolean | — | true | Whether payment was successfully completed. |
| `refunded` | boolean | — | false | Fully refunded? |
| `disputed` | boolean | — | false | Has an active dispute? |
| `balance_transaction` | string or null | — | null | ID of balance transaction. |
| `billing_details` | object | — | — | Billing info at time of transaction. |
| `customer` | string or null | References Customer.id | null | Customer charged. |
| `description` | string or null | Max 500 chars | null | Description. |
| `failure_code` | string or null | — | null | Error code if failed. |
| `failure_message` | string or null | — | null | Error message if failed. |
| `outcome` | object or null | `{network_status, reason, risk_level, risk_score, seller_message, type}` | null | Outcome details. |
| `payment_intent` | string or null | References PaymentIntent.id | null | Parent PaymentIntent. |
| `payment_method` | string or null | References PaymentMethod.id | — | Payment method used. |
| `payment_method_details` | object or null | — | null | Payment method details at time of charge. |
| `receipt_email` | string or null | Max 800 chars | null | Email receipt sent to. |
| `receipt_number` | string or null | — | null | Receipt number. |
| `receipt_url` | string or null | — | null | URL to downloadable receipt. |
| `shipping` | object or null | — | null | Shipping info. |
| `statement_descriptor` | string or null | Max 22 chars | null | Statement descriptor. |
| `created` | timestamp (Unix) | Auto-set | — | When created. Immutable. |
| `metadata` | dict | — | {} | Key-value store. |

**Source:** [Stripe Charge object](https://docs.stripe.com/api/charges/object)

### 3.4 Refund
**Purpose:** Refunds a charge partially or fully. Funds go back to the original payment method. Created via the Refunds API after a charge succeeds.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | Pattern: `re_` prefix + alphanumeric, auto-generated | — | Unique identifier. |
| `amount` | integer | ≤ remaining unrefunded amount of charge | — | Amount refunded (smallest currency unit). |
| `currency` | string | ISO 4217 lowercase | — | Currency. |
| `charge` | string or null | References Charge.id | null | Charge being refunded. |
| `payment_intent` | string or null | References PaymentIntent.id | null | PaymentIntent being refunded. |
| `status` | enum | `"pending"`, `"requires_action"`, `"succeeded"`, `"failed"`, `"canceled"` | `"succeeded"` | Refund status. |
| `reason` | string or null | `"duplicate"`, `"fraudulent"`, `"requested_by_customer"`, or null | null | Reason for refund. |
| `failure_balance_transaction` | string or null | — | null | Balance transaction describing failure impact. |
| `failure_reason` | string or null | — | null | Reason refund failed. |
| `created` | timestamp (Unix) | Auto-set | — | When created. Immutable. |
| `metadata` | dict | — | {} | Key-value store. |

**Source:** [Stripe Refund object](https://docs.stripe.com/api/refunds/object)

### 3.5 Dispute
**Purpose:** Occurs when a customer questions a charge with their card issuer. Requires evidence submission to contest.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | Pattern: `du_` prefix + alphanumeric, auto-generated | — | Unique identifier. |
| `amount` | integer | Usually the disputed amount (smallest currency unit) | — | Amount disputed. |
| `currency` | string | ISO 4217 lowercase | — | Currency. |
| `charge` | string | References Charge.id | — | Charge being disputed. |
| `payment_intent` | string or null | References PaymentIntent.id | null | PaymentIntent being disputed. |
| `status` | enum | See dispute state machine | `"warning_needs_response"` | Current dispute status. |
| `reason` | string | One of: `"bank_cannot_process"`, `"check_returned"`, `"credit_not_processed"`, `"customer_initiated"`, `"debit_not_authorized"`, `"duplicate"`, `"fraudulent"`, `"general"`, `"incorrect_account_details"`, `"insufficient_funds"`, `"noncompliant"`, `"product_not_received"`, `"product_unacceptable"`, `"subscription_canceled"`, `"unrecognized"` | — | Reason given by cardholder. |
| `evidence` | object | See Dispute evidence object below | — | Evidence submitted to contest the dispute. |
| `evidence_details` | object | `{due_by, has_evidence, past_due, submission_count}` | — | Submission status. |
| `is_charge_refundable` | boolean | — | true | Whether the charge can be refunded. |
| `created` | timestamp (Unix) | Auto-set | — | When created. Immutable. |
| `metadata` | dict | — | {} | Key-value store. |

**Evidence sub-object fields:** `access_activity_log`, `billing_address`, `cancellation_policy`, `cancellation_policy_disclosure`, `cancellation_rebuttal`, `customer_communication`, `customer_email_address`, `customer_name`, `customer_purchase_ip`, `customer_signature`, `duplicate_charge_documentation`, `duplicate_charge_explanation`, `duplicate_charge_id`, `product_description`, `receipt`, `refund_policy`, `refund_policy_disclosure`, `refund_refusal_explanation`, `service_date`, `service_documentation`, `shipping_address`, `shipping_carrier`, `shipping_date`, `shipping_documentation`, `shipping_tracking_number`, `uncategorized_file`, `uncategorized_text`. All nullable.

**Source:** [Stripe Dispute object](https://docs.stripe.com/api/disputes/object)

### 3.6 PaymentMethod
**Purpose:** Stores payment method details (card, bank account, etc.) securely. Can be attached to a Customer for reuse.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | Pattern: `pm_` prefix + alphanumeric, auto-generated | — | Unique identifier. |
| `type` | enum | `"card"`, `"us_bank_account"`, etc. | — | Payment method type. |
| `customer` | string or null | References Customer.id | null | Customer this PM is saved to. |
| `billing_details` | object | `{address, email, name, phone}` | — | Billing information. |
| `card` | object or null | Present if type=card: `{brand, country, exp_month, exp_year, last4, funding, networks, three_d_secure_usage}` | null | Card details (masked). |
| `us_bank_account` | object or null | Present if type=us_bank_account: `{bank_name, last4, routing_number, account_type}` | null | Bank account details (masked). |
| `created` | timestamp (Unix) | Auto-set | — | When created. Immutable. |
| `metadata` | dict | — | {} | Key-value store. |
| `livemode` | boolean | — | false | Live mode flag. |

**Source:** [Stripe PaymentMethod object](https://docs.stripe.com/api/payment_methods/object)

## 4. Tools

### 4.1 Customer Tools

#### `create_customer`
Creates a new customer. Returns the Customer object (status 200).
- Parameters: `name` (string, optional), `email` (string, optional), `phone` (string, optional), `description` (string, optional), `address` (object, optional), `shipping` (object, optional), `payment_method` (string, optional — PM ID to attach), `metadata` (dict, optional)
- Errors: 400 (invalid parameters)
- **Source:** [Create a customer](https://docs.stripe.com/api/customers/create)

#### `get_customer`
Retrieves a customer by ID.
- Parameters: `customer` (string, required)
- Returns: Customer object. Errors: 404 (not found)
- **Source:** [Retrieve a customer](https://docs.stripe.com/api/customers/retrieve)

#### `update_customer`
Updates a customer. Same mutable fields as create.
- Parameters: `customer` (string, required), plus same optional fields as create_customer
- Returns: updated Customer. Errors: 404, 400
- **Source:** [Update a customer](https://docs.stripe.com/api/customers/update)

#### `list_customitors`
Lists all customers, sorted by creation (newest first).
- Parameters: `limit` (integer, 1-100, default 10), `email` (string, optional — exact match filter)
- Returns: `{object: "list", data: [Customer], has_more: boolean}`
- **Source:** [List all customers](https://docs.stripe.com/api/customers/list)

#### `delete_customer`
Permanently deletes a customer. Cannot be undone.
- Parameters: `customer` (string, required)
- Returns: `{id, object: "customer", deleted: true}`. Errors: 404
- **Source:** [Delete a customer](https://docs.stripe.com/api/customers/delete)

### 4.2 PaymentIntent Tools

#### `create_payment_intent`
Creates a PaymentIntent. Accepts `confirm=true` to create and confirm in one call.
- Parameters:
  - `amount` (integer, required)
  - `currency` (string, required)
  - `customer` (string, optional)
  - `description` (string, optional)
  - `payment_method` (string, optional)
  - `payment_method_types` (list[string], default ["card"])
  - `capture_method` (enum: "automatic"|"manual", default "automatic")
  - `confirm` (boolean, default false) — if true, also confirms
  - `receipt_email` (string, optional)
  - `shipping` (object, optional)
  - `statement_descriptor` (string, optional)
  - `metadata` (dict, optional)
- Returns: PaymentIntent object (status 200). Errors: 400 (invalid params)
- **Source:** [Create a PaymentIntent](https://docs.stripe.com/api/payment_intents/create)

#### `get_payment_intent`
Retrieves a PaymentIntent by ID.
- Parameters: `payment_intent` (string, required)
- Returns: PaymentIntent. Errors: 404
- **Source:** [Retrieve a PaymentIntent](https://docs.stripe.com/api/payment_intents/retrieve)

#### `update_payment_intent`
Updates a PaymentIntent. Can change amount, description, metadata, etc.
- Parameters: `payment_intent` (string, required), plus optional: `amount`, `currency`, `description`, `metadata`, `receipt_email`, `shipping`, `payment_method`, `statement_descriptor`
- Returns: updated PaymentIntent. Errors: 404, 400
- **Source:** [Update a PaymentIntent](https://docs.stripe.com/api/payment_intents/update)

#### `list_payment_intents`
Lists PaymentIntents.
- Parameters: `limit` (integer, 1-100, default 10), `customer` (string, optional — filter by customer)
- Returns: `{object: "list", data: [PaymentIntent], has_more: boolean}`
- **Source:** [List all PaymentIntents](https://docs.stripe.com/api/payment_intents/list)

#### `confirm_payment_intent`
Confirms the PaymentIntent with a payment method. Attempts to initiate the payment.
- Precondition: status must be `requires_payment_method` or `requires_confirmation`. If the confirmation limit is reached (variable upper bound), transitions to `canceled`.
- Parameters: `payment_intent` (string, required), `payment_method` (string, optional), `return_url` (string, optional)
- Behavior: If successful and capture_method=automatic → status becomes `succeeded` and a Charge is created. If 3DS required → status becomes `requires_action` with `next_action`. If payment fails → status becomes `requires_payment_method` (retryable) or `canceled` (if limit reached). If capture_method=manual → status becomes `requires_capture`.
- Returns: PaymentIntent with new status. Errors: 400 (bad state), 402 (payment failed)
- **Source:** [Confirm a PaymentIntent](https://docs.stripe.com/api/payment_intents/confirm)

#### `capture_payment_intent`
Captures funds for a PaymentIntent with `capture_method=manual`.
- Precondition: status must be `requires_capture`.
- Parameters: `payment_intent` (string, required), `amount_to_capture` (integer, optional — partial capture)
- Behavior: Transitions status to `succeeded` (or `partially_funded` edge case), creates a Charge if not already created.
- Returns: PaymentIntent. Errors: 400 (bad state)
- **Source:** [Capture a PaymentIntent](https://docs.stripe.com/api/payment_intents/capture)

#### `cancel_payment_intent`
Cancels a PaymentIntent. Only cancelable from: `requires_payment_method`, `requires_capture`, `requires_confirmation`, `requires_action`, or `processing`.
- Parameters: `payment_intent` (string, required), `cancellation_reason` (enum: "duplicate"|"fraudulent"|"requested_by_customer"|"abandoned", optional)
- Behavior: Sets status to `canceled`, sets `canceled_at` and `cancellation_reason`. If `requires_capture`, remaining `amount_capturable` is automatically refunded.
- Returns: PaymentIntent with status "canceled". Errors: 400 (not in cancelable state)
- **Source:** [Cancel a PaymentIntent](https://docs.stripe.com/api/payment_intents/cancel)

### 4.3 Charge Tools

#### `get_charge`
Retrieves a charge.
- Parameters: `charge` (string, required)
- Returns: Charge object. Errors: 404
- **Source:** [Retrieve a charge](https://docs.stripe.com/api/charges/retrieve)

#### `list_charges`
Lists charges.
- Parameters: `limit` (integer, 1-100, default 10), `customer` (string, optional — filter by customer), `payment_intent` (string, optional)
- Returns: `{object: "list", data: [Charge], has_more: boolean}`
- **Source:** [List all charges](https://docs.stripe.com/api/charges/list)

#### `capture_charge`
(Legacy) Captures an uncaptured charge.
- Parameters: `charge` (string, required), `amount` (integer, optional — partial capture)
- Returns: Charge object. Errors: 404, 400
- **Source:** [Capture a charge](https://docs.stripe.com/api/charges/capture)

### 4.4 Refund Tools

#### `create_refund`
Refunds a charge (partially or fully). Must specify either `charge` or `payment_intent`.
- Parameters: `charge` (string, optional), `payment_intent` (string, optional), `amount` (integer, optional — partial refund), `reason` (enum: "duplicate"|"fraudulent"|"requested_by_customer", optional), `metadata` (dict, optional)
- Precondition: The charge must not be fully refunded, and the refund amount must not exceed the remaining unrefunded balance.
- Behavior: Creates a Refund object. Updates the charge's `amount_refunded` and `refunded` (if fully refunded) fields.
- Returns: Refund object. Errors: 400 (already refunded or amount too high), 404 (charge not found)
- **Source:** [Create a refund](https://docs.stripe.com/api/refunds/create)

#### `get_refund`
Retrieves a refund.
- Parameters: `refund` (string, required)
- Returns: Refund object. Errors: 404
- **Source:** [Retrieve a refund](https://docs.stripe.com/api/refunds/retrieve)

#### `list_refunds`
Lists refunds.
- Parameters: `limit` (integer, 1-100, default 10), `charge` (string, optional)
- Returns: `{object: "list", data: [Refund], has_more: boolean}`
- **Source:** [List all refunds](https://docs.stripe.com/api/refunds/list)

### 4.5 Dispute Tools

#### `get_dispute`
Retrieves a dispute.
- Parameters: `dispute` (string, required)
- Returns: Dispute object. Errors: 404
- **Source:** [Retrieve a dispute](https://docs.stripe.com/api/disputes/retrieve)

#### `update_dispute`
Updates dispute with evidence. Submits evidence if `submit=true`.
- Parameters: `dispute` (string, required), `evidence` (object, optional — see evidence sub-fields in Dispute entity), `metadata` (dict, optional), `submit` (boolean, default true)
- Behavior: Updates evidence fields. If `submit=true` (default), submits evidence to the bank for review. Status then transitions to `under_review`.
- Returns: Dispute object. Errors: 404, 400
- **Source:** [Update a dispute](https://docs.stripe.com/api/disputes/update)

#### `list_disputes`
Lists disputes.
- Parameters: `limit` (integer, 1-100, default 10), `charge` (string, optional), `payment_intent` (string, optional)
- Returns: `{object: "list", data: [Dispute], has_more: boolean}`
- **Source:** [List all disputes](https://docs.stripe.com/api/disputes/list)

#### `close_dispute`
Closes a dispute without submitting evidence (effectively accepting the loss).
- Parameters: `dispute` (string, required)
- Behavior: Status transitions to `lost`.
- Returns: Dispute object. Errors: 404, 400
- **Source:** [Close a dispute](https://docs.stripe.com/api/disputes/close)

### 4.6 PaymentMethod Tools

#### `create_payment_method`
Creates a PaymentMethod.
- Parameters: `type` (enum, required — e.g., "card", "us_bank_account"), `card` (object, optional — contains token or details), `billing_details` (object, optional), `metadata` (dict, optional)
- Returns: PaymentMethod object. Errors: 400
- **Source:** [Create a PaymentMethod](https://docs.stripe.com/api/payment_methods/create)

#### `get_payment_method`
Retrieves a PaymentMethod.
- Parameters: `payment_method` (string, required)
- Returns: PaymentMethod. Errors: 404
- **Source:** [Retrieve a PaymentMethod](https://docs.stripe.com/api/payment_methods/retrieve)

#### `attach_payment_method_to_customer`
Attaches a PaymentMethod to a Customer.
- Parameters: `payment_method` (string, required), `customer` (string, required)
- Behavior: Sets the PM's `customer` field to the given Customer ID. If the customer had a `default_source` or `invoice_settings.default_payment_method`, this does NOT automatically update it.
- Returns: PaymentMethod. Errors: 404, 400
- **Source:** [Attach a PaymentMethod](https://docs.stripe.com/api/payment_methods/attach)

#### `detach_payment_method_from_customer`
Detaches a PaymentMethod from a Customer.
- Parameters: `payment_method` (string, required)
- Behavior: Sets `customer` to null. The PM can no longer be used for future payments.
- Returns: PaymentMethod with `customer: null`. Errors: 404
- **Source:** [Detach a PaymentMethod](https://docs.stripe.com/api/payment_methods/detach)

#### `list_payment_methods`
Lists PaymentMethods for a customer, filtered by type.
- Parameters: `customer` (string, required), `type` (enum, required — e.g., "card"), `limit` (integer, 1-100, default 10)
- Returns: `{object: "list", data: [PaymentMethod], has_more: boolean}`
- **Source:** [List PaymentMethods](https://docs.stripe.com/api/payment_methods/list)

## 5. State & Rules

### 5.1 PaymentIntent State Machine

The PaymentIntent `status` field transitions as follows:

```
                    ┌─────────────────────────────────────┐
                    │          requires_payment_method     │◄──────────────────┐
                    └────────────┬────────────────────────┘                   │
                                 │ (attach PM + confirm)                     │
                                 v                                            │
                    ┌────────────────────────────┐                            │
                    │   requires_confirmation     │                           │
                    └────────────┬───────────────┘                           │
                                 │ (confirm called)                          │
                                 v                                            │
                    ┌────────────────────────────┐                            │
                    │       requires_action       │── (3DS authenticated) ────┤
                    └────────────┬───────────────┘     (back to confirm)      │
                                 │ (action handled)                           │
                                 v                                            │
                    ┌────────────────────────────┐                            │
                    │         processing          │ (async PMs like bank debt)│
                    └────────────┬───────────────┘                           │
                                 │ (async completes)                         │
                                 v                                            │
            ┌────────────────────────────────────┐                           │
            │        requires_capture             │  (if manual capture)      │
            └────────────────┬───────────────────┘                           │
                             │ (capture called)                              │
                             v                                               │
                    ┌────────────────────────────┐                           │
                    │         succeeded            │                          │
                    └────────────────────────────┘                           │
                                                                             │
                    ┌────────────────────────────┐                           │
                    │         canceled            │ (from several states)     │
                    └────────────────────────────┘                           │
                                                                             │
  Failure during confirm/processing ◄──────────── requires_payment_method ───┘
                                                                 (retryable)
```

**Transition rules (src: [PaymentIntent lifecycle](https://docs.stripe.com/payments/paymentintents/lifecycle), [Payment status mapping](https://docs.stripe.com/payments/payment-intents/verifying-status)):**

1. **`requires_payment_method`** → `requires_confirmation`: When a payment method is set and confirmation is initiated.
2. **`requires_confirmation`** → `requires_action`: When 3DS or other authentication is required.
3. **`requires_action`** → `requires_confirmation`: After authentication is completed; server must re-confirm if `confirmation_method=manual`.
4. **`requires_confirmation`** → `processing`: For async payment methods (bank debits, etc.).
5. **`requires_confirmation`** → `succeeded`: For card payments with automatic capture.
6. **`requires_confirmation`** → `requires_capture`: If `capture_method=manual`.
7. **`processing`** → `succeeded` or `requires_payment_method` (on failure).
8. **`requires_capture`** → `succeeded`: When `capture_payment_intent` is called.
9. **Any cancelable state** → `canceled`: When `cancel_payment_intent` is called.
10. **`requires_payment_method`** → stays in `requires_payment_method` on failure (retryable).
11. **`requires_confirmation`** → `canceled` if the confirmation limit is reached.

**Cancelable states:** `requires_payment_method`, `requires_capture`, `requires_confirmation`, `requires_action`, `processing` (rare).

### 5.2 Charge Lifecycle
- Created automatically when a PaymentIntent succeeds (or transitions to `requires_capture` with a charge).
- Status: `succeeded` | `pending` | `failed`.
- A charge can be partially refunded up to `amount` total. Once fully refunded, `refunded=true`.
- A charge can be disputed at any time after it succeeds (see Dispute lifecycle).
- **Source:** [Charge object](https://docs.stripe.com/api/charges/object)

### 5.3 Refund Lifecycle
- Status transitions: `pending` → `succeeded` | `failed` | `canceled`.
- A charge cannot be refunded for more than the original amount minus previous refunds.
- If a charge is fully refunded, no further refunds can be created on it.
- **Source:** [Refund object](https://docs.stripe.com/api/refunds/object)

### 5.4 Dispute State Machine

```
warning_needs_response  →  warning_under_review  →  warning_closed
        │                         │
        ▼                         ▼
needs_response  →  under_review  →  won  |  lost
        │                         │
        └── (close_dispute) ──────┘  →  lost
```

**Status definitions (src: [Dispute object](https://docs.stripe.com/api/disputes/object)):**

- `warning_needs_response`: Inquiry; merchant should respond.
- `warning_under_review`: Inquiry under review after response.
- `warning_closed`: Inquiry closed without formal dispute.
- `needs_response`: Formal dispute requiring evidence.
- `under_review`: Evidence submitted; bank reviewing.
- `won`: Dispute resolved in merchant's favor.
- `lost`: Dispute resolved in customer's favor (funds withdrawn).
- `prevented`: Dispute prevented before becoming a formal chargeback.

### 5.5 Cross-Entity Rules

1. **PaymentIntent → Charge**: At most one successful charge per PaymentIntent. The `latest_charge` field references it.
2. **Charge → Refund**: A charge can have multiple partial refunds. Total refunded ≤ charge amount.
3. **Charge → Dispute**: A charge can have multiple disputes (rare, but possible). Disputes reference the charge.
4. **Customer → PaymentIntent**: A PaymentIntent can optionally be associated with a Customer via `customer` field.
5. **Customer → PaymentMethod**: A PaymentMethod can be attached to exactly one customer at a time (detaching removes the association).
6. **Metadata constraint**: Up to 50 keys per object, each key/value max 500 characters.
7. **Amount conventions**: All monetary amounts are integers in the **smallest currency unit** (cents for USD, yen for JPY — zero-decimal currencies have no fractional unit). Minimum charge: $0.50 USD equivalent.
8. **Timestamp format**: All timestamps are Unix epoch seconds (integers).

### 5.6 Temporal Rules
- PaymentIntent `created` and Charge `created` are immutable after creation.
- Refund `created` is immutable.
- Dispute has `evidence_details.due_by` — a Unix timestamp deadline for submitting evidence.
- PaymentIntent `canceled_at` is set once on cancellation and never cleared.
- PaymentIntent `amount_capturable` is dynamic — it is:
  - The full amount when in `requires_capture` state (no charge yet).
  - Reduced after a partial capture.
  - Zero after full capture or cancellation.

## 6. Reference Data

### 6.1 Supported Currencies (Common Subset)
ISO 4217 three-letter codes in lowercase. Environment should support at least these 20.

| Code | Currency | Zero-Decimal |
|---|---|---|
| `usd` | US Dollar | No |
| `eur` | Euro | No |
| `gbp` | British Pound | No |
| `jpy` | Japanese Yen | Yes |
| `cad` | Canadian Dollar | No |
| `aud` | Australian Dollar | No |
| `chf` | Swiss Franc | No |
| `cny` | Chinese Renminbi | No |
| `sek` | Swedish Krona | No |
| `nok` | Norwegian Krone | No |
| `dkk` | Danish Krone | No |
| `nzd` | New Zealand Dollar | No |
| `sgd` | Singapore Dollar | No |
| `hkd` | Hong Kong Dollar | No |
| `krw` | South Korean Won | Yes |
| `inr` | Indian Rupee | No |
| `brl` | Brazilian Real | No |
| `zar` | South African Rand | No |
| `mxn` | Mexican Peso | No |
| `try` | Turkish Lira | No |

**Source:** [Stripe supported currencies](https://docs.stripe.com/currencies)

### 6.2 Card Brand Enum
Used in `payment_method_details.card.brand` on Charge objects and `payment_method.card.brand`.

| Brand | Description |
|---|---|
| `visa` | Visa |
| `mastercard` | Mastercard |
| `amex` | American Express |
| `discover` | Discover |
| `diners` | Diners Club |
| `jcb` | JCB |
| `unionpay` | UnionPay |
| `unknown` | Unknown brand |

### 6.3 Dispute Reason Enum
| Reason | Description |
|---|---|
| `bank_cannot_process` | Bank could not process |
| `check_returned` | Check returned |
| `credit_not_processed` | Credit not processed |
| `customer_initiated` | Customer initiated |
| `debit_not_authorized` | Debit not authorized |
| `duplicate` | Duplicate charge |
| `fraudulent` | Fraudulent charge |
| `general` | General dispute |
| `incorrect_account_details` | Incorrect account details |
| `insufficient_funds` | Insufficient funds |
| `noncompliant` | Non-compliant |
| `product_not_received` | Product not received |
| `product_unacceptable` | Product unacceptable |
| `subscription_canceled` | Subscription canceled |
| `unrecognized` | Unrecognized charge |

**Source:** [Dispute object](https://docs.stripe.com/api/disputes/object)

### 6.4 PaymentMethod Type Enum (Subset for the Environment)
| Type | Description |
|---|---|
| `card` | Credit/debit card |
| `us_bank_account` | US bank account (ACH) |
| `link` | Link wallet |

The environment can start with these three for simplicity.

### 6.5 Test Card Numbers (for simulated payments)
| Number | Brand | Result |
|---|---|---|
| `4242424242424242` | Visa | Success |
| `4000056655665556` | Visa (debit) | Success |
| `5555555555554444` | Mastercard | Success |
| `2223003122003222` | Mastercard (2-series) | Success |
| `378282246310005` | Amex | Success |
| `4000000000003220` | Visa | 3DS required (requires_action) |
| `4000000000000002` | Visa | Charge declined |
| `4000000000009995` | Visa | Charge declined (insufficient funds) |
| `4000000000009987` | Visa | Charge declined (lost card) |
| `4000000000009979` | Visa | Charge declined (stolen card) |

**Source:** [Stripe test card numbers](https://docs.stripe.com/testing)