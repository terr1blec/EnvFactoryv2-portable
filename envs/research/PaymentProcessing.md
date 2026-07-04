# PaymentProcessing — Research Report

## 1. Existing-Environment Analysis

This is the **first environment** in the catalogue. There are no existing environments to analyze. Every domain is equally open. This report therefore focuses on selecting and building the richest possible first environment from scratch.

**Domain coverage gap:** The domain of **finance / payment processing** is foundational to virtually every business context yet is absent from the catalogue. Payment flows involve deeply interdependent state machines, time-bounded actions, monetary constraints, and dispute resolution — all of which produce a rich, multi-step environment ideal for testing agent reasoning.

---

## 2. Proposed Research Directions

### Candidate A — PaymentProcessing (Finance)
A payment-processing platform modeled on **Stripe's Payment Intents API**. Core resources: Customers, PaymentMethods, PaymentIntents, Charges, Refunds, Disputes. The PaymentIntent has a 7-state lifecycle (`requires_payment_method` → `requires_confirmation` → `requires_action` → `processing` → `requires_capture` → `succeeded` / `canceled`) with time-bound capture windows, partial capture/refund semantics, and a full dispute/chargeback sub-lifecycle.

### Candidate B — HealthcareScheduling (Health)
A healthcare appointment-booking system (patients, providers, schedules, appointments, insurance claims). Rich availability rules, authorization workflows, and billing-code dependencies. Valuable but narrower in scope than a general payment system.

### Candidate C — CloudResourceManager (Cloud/Infrastructure)
An AWS-style cloud provisioning environment (instances, volumes, security groups, subnets, load balancers). Rich dependency graphs and state machines. However, the provisioning model is more about parallel resource management than transactional step-wise reasoning.

### Committed Direction

**Name:** `PaymentProcessing`
**Domain:** `finance`

**Why:** Payment processing is a universal business function with the richest combination of:
- **A complex state machine** (7 states, partial state transitions, time-based auto-cancellation)
- **Cross-entity dependencies** (PaymentIntent → Charge → Refund → Dispute, each with referential integrity)
- **Real business rules** (minimum amounts, maximum amounts, capture windows, partial operations, fee calculations)
- **Conflict resolution** (disputes with evidence submission, deadlines, win/lost outcomes)
- **Multiple lifecycle paths** (automatic capture, manual capture, failed payment retry, cancellation)
- **Well-documented real API** (Stripe's Payment Intents API has exhaustive public documentation)

---

## 3. Overview

The **PaymentProcessing** environment simulates a Stripe-like payment gateway. A user (the agent operating as a merchant) can register customers, attach payment methods, create payment intents, confirm payments, capture held funds, issue refunds, and respond to disputes. The environment enforces the real Stripe API's state machine rules, monetary constraints, and timing deadlines.

**Core resources and their relationships:**

```
Customer (1) ──has many──→ PaymentMethod (many)
Customer (1) ──has many──→ PaymentIntent (many)
PaymentIntent (1) ──creates──→ Charge (0 or 1, created on confirmation)
Charge (1) ──has many──→ Refund (0..many)
Charge (1) ──has many──→ Dispute (0..many)
PaymentMethod (1) ──used by──→ PaymentIntent (1)
PaymentIntent (1) ──referenced by──→ Refund (0..many, via payment_intent field)
PaymentIntent (1) ──referenced by──→ Dispute (0..many, via payment_intent field)
```

---

## 4. Research Findings

Key facts gathered from Stripe's official API documentation and related sources:

### PaymentIntent Lifecycle
- After creation, status is `requires_payment_method`
- On attaching a payment method, transitions to `requires_confirmation`
- On confirm, transitions to `processing`, `requires_action`, `requires_capture` (if `capture_method=manual`), or `succeeded`
- Uncaptured intents with `requires_capture` auto-cancel after **7 days** by default
- If confirmation fails, returns to `requires_payment_method` (retry allowed) unless confirmation limit hit (→ `canceled`)
- Can be canceled from: `requires_payment_method`, `requires_confirmation`, `requires_action`, `requires_capture`, or (rare) `processing`

### Manual Capture (Separate Authorization & Capture)
- Set `capture_method=manual` on create or confirm
- After confirm the intent enters `requires_capture`
- Call `capture` with optional `amount_to_capture` (≤ `amount_capturable`)
- Partial capture possible; remaining amount stays capturable
- After full capture, status → `succeeded`

### Charge
- Created automatically on PaymentIntent confirmation
- Has its own status: `succeeded`, `pending`, or `failed`
- Tracks `amount_captured`, `amount_refunded`, `captured` boolean, `disputed` boolean, `refunded` boolean
- `disputed=true` when at least one dispute is active

### Refund
- Can reference a `charge` or `payment_intent`
- Amount must be ≤ remaining unrefunded amount on the charge
- Partial refunds allowed; multiple refunds allowed until fully refunded
- Statuses: `pending`, `requires_action`, `succeeded`, `failed`, `canceled`
- Reasons: `duplicate`, `fraudulent`, `requested_by_customer`
- Stripe does NOT return the processing fee on refunds (fee retained)

### Dispute / Chargeback
- Cardholders can dispute a charge within **120 days** (by default) of the original payment
- On dispute: disputed amount + dispute fee deducted from merchant balance
- Dispute statuses: `warning_needs_response`, `warning_under_review`, `warning_closed`, `needs_response`, `under_review`, `won`, `lost`, `prevented`
- Merchant has **7–21 days** to submit evidence (depends on card network)
- Evidence fields include: `customer_name`, `customer_email_address`, `customer_purchase_ip`, `product_description`, `shipping_tracking_number`, `shipping_date`, `shipping_documentation`, `receipt`, `service_documentation`, `uncategorized_text`, etc.
- Combined character limit on text evidence: **150,000 characters**
- If no evidence submitted by deadline → dispute automatically lost
- If won → funds returned; if lost → funds remain with cardholder
- Dispute fee is non-refundable in most regions

### PaymentMethod
- Types: `card`, `us_bank_account`, `sepa_debit`, etc.
- Can be attached to a Customer via the `attach` endpoint
- A PaymentMethod attached to one Customer cannot be used by a different Customer
- Cards have `exp_month`, `exp_year` — expired cards may be declined

### Customer
- Represents a buyer
- Can have multiple PaymentMethods attached
- Default source can be set via `invoice_settings.default_payment_method`

### Amount & Currency Rules
- Amounts in smallest currency unit (cents for most currencies, integers for zero-decimal currencies like JPY)
- Minimum charge: $0.50 USD or equivalent
- Max charge: generally 8 digits (99,999,999 in minor units) for non-card, varies by card network
- Supported currencies: 135+ (USD, EUR, GBP, JPY, CAD, AUD, etc.)

---

## 5. Entities

### 5.1 Customer
**Purpose:** Represents the buyer/payer.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | Auto-generated, unique | — | Unique identifier (prefix: `cus_`) |
| `name` | string | Max 256 chars | `null` | Full name or business name |
| `email` | string | Max 512 chars, valid email format | `null` | Email address |
| `phone` | string | Max 20 chars | `null` | Phone number |
| `description` | string | | `null` | Arbitrary description |
| `balance` | integer | | `0` | Credit balance (positive = credit owed to customer) |
| `currency` | string | ISO 4217 lowercase | `null` | Default currency for the customer |
| `created` | timestamp | Auto-set | — | When created |
| `metadata` | object | | `{}` | Key-value pairs |

### 5.2 PaymentMethod
**Purpose:** Represents a payment instrument (card, bank account, etc.).

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | Auto-generated, unique | — | Unique identifier (prefix: `pm_`) |
| `type` | enum | `card`, `us_bank_account`, `sepa_debit` | — | Type of payment method |
| `customer_id` | string | References Customer.id | `null` | Customer this is attached to |
| `billing_details.name` | string | | `null` | Cardholder/account holder name |
| `billing_details.email` | string | | `null` | Billing email |
| `billing_details.phone` | string | | `null` | Billing phone |
| `billing_details.address` | object | | `null` | Billing address (city, country, line1, line2, postal_code, state) |
| `card.brand` | string | `visa`, `mastercard`, `amex`, `discover`, etc. | — | Card brand (only for type=card) |
| `card.last4` | string | 4 chars | — | Last 4 digits |
| `card.exp_month` | integer | 1-12 | — | Expiration month |
| `card.exp_year` | integer | ≥ current year | — | Expiration year |
| `card.funding` | string | `credit`, `debit`, `prepaid`, `unknown` | — | Card funding type |
| `card.country` | string | ISO 3166-1 alpha-2 | — | Card country |
| `created` | timestamp | Auto-set | — | When created |
| `metadata` | object | | `{}` | Key-value pairs |

### 5.3 PaymentIntent
**Purpose:** The core payment flow — tracks the lifecycle from creation to completion or cancellation.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | Auto-generated, unique | — | Unique identifier (prefix: `pi_`) |
| `amount` | integer | Min depends on currency; max 8 digits (99,999,999) | — | Amount in smallest currency unit |
| `amount_capturable` | integer | Computed | `0` | Amount still available to capture |
| `amount_received` | integer | Computed | `0` | Amount successfully captured/received |
| `currency` | string | ISO 4217 lowercase, must be supported | — | Three-letter currency code |
| `customer_id` | string | References Customer.id | `null` | Customer this intent belongs to |
| `payment_method_id` | string | References PaymentMethod.id | `null` | Payment method used |
| `capture_method` | enum | `automatic`, `manual` | `automatic` | Whether to capture immediately or hold |
| `confirmation_method` | enum | `automatic`, `manual` | `automatic` | How confirmation is handled |
| `status` | enum | See state machine below | `requires_payment_method` | Current status |
| `description` | string | | `null` | Description for the payment |
| `receipt_email` | string | Valid email | `null` | Email to send receipt to |
| `statement_descriptor` | string | Max 22 chars | `null` | Text on customer statement (non-card charges) |
| `statement_descriptor_suffix` | string | Max 22 chars | `null` | Suffix for card statement descriptor |
| `setup_future_usage` | enum | `on_session`, `off_session` | `null` | Intention to reuse payment method |
| `shipping` | object | | `null` | Shipping information |
| `canceled_at` | timestamp | | `null` | When canceled |
| `cancellation_reason` | string | `duplicate`, `fraudulent`, `requested_by_customer`, `abandoned` | `null` | Why canceled |
| `last_payment_error` | object | | `null` | Error from last failed confirmation |
| `latest_charge_id` | string | References Charge.id | `null` | Most recent charge created |
| `created` | timestamp | Auto-set | — | When created |
| `metadata` | object | | `{}` | Key-value pairs |

**Status state machine:**
```
requires_payment_method
    │ (attach payment method / provide payment_method on confirm)
    ▼
requires_confirmation
    │ (confirm)
    ▼
requires_action  ◄──── (3DS/auth needed, then re-confirm)
    │ (customer authenticates)
    ▼
processing ──► (if capture_method=manual) ──► requires_capture
    │                                             │ (capture)
    ▼                                             ▼
succeeded ◄──────────────────────────────────── succeeded
    │
    │ (cancel from any: requires_payment_method, requires_confirmation,
    │  requires_action, requires_capture, or processing [rare])
    ▼
canceled
```

On payment failure during confirm: returns to `requires_payment_method` (unless exceeded max confirmation attempts → `canceled`).

### 5.4 Charge
**Purpose:** Represents a single payment attempt — the actual movement of funds.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | Auto-generated, unique | — | Unique identifier (prefix: `ch_`) |
| `amount` | integer | | — | Original amount |
| `amount_captured` | integer | | — | Amount actually captured |
| `amount_refunded` | integer | | `0` | Amount refunded so far |
| `currency` | string | ISO 4217 | — | Currency |
| `customer_id` | string | References Customer.id | `null` | Customer charged |
| `payment_intent_id` | string | References PaymentIntent.id | `null` | PaymentIntent that created this charge |
| `payment_method_id` | string | References PaymentMethod.id | — | Payment method used |
| `status` | enum | `succeeded`, `pending`, `failed` | — | Charge status |
| `captured` | boolean | | `false` | Whether funds were captured |
| `paid` | boolean | | — | Whether payment was paid |
| `refunded` | boolean | | `false` | Whether fully refunded |
| `disputed` | boolean | | `false` | Whether disputed |
| `failure_code` | string | | `null` | Error code if failed |
| `failure_message` | string | | `null` | Error message if failed |
| `outcome.type` | string | | — | Outcome type (e.g., `authorized`) |
| `billing_details` | object | | — | Billing info at time of transaction |
| `created` | timestamp | Auto-set | — | When created |
| `metadata` | object | | `{}` | Key-value pairs |

### 5.5 Refund
**Purpose:** Returns funds from a charge to the customer.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | Auto-generated, unique | — | Unique identifier (prefix: `re_`) |
| `amount` | integer | ≤ remaining unrefunded amount on charge | — | Amount to refund |
| `currency` | string | ISO 4217 | — | Currency |
| `charge_id` | string | References Charge.id | `null` | Charge being refunded |
| `payment_intent_id` | string | References PaymentIntent.id | `null` | PaymentIntent being refunded |
| `status` | enum | `pending`, `requires_action`, `succeeded`, `failed`, `canceled` | — | Refund status |
| `reason` | string | `duplicate`, `fraudulent`, `requested_by_customer` | `null` | Why refunded |
| `failure_reason` | string | | `null` | Why refund failed |
| `created` | timestamp | Auto-set | — | When created |
| `metadata` | object | | `{}` | Key-value pairs |

### 5.6 Dispute
**Purpose:** Represents a chargeback — a customer contests a charge with their bank.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | Auto-generated, unique | — | Unique identifier (prefix: `du_`) |
| `amount` | integer | | — | Disputed amount |
| `currency` | string | ISO 4217 | — | Currency |
| `charge_id` | string | References Charge.id | — | Charge being disputed |
| `payment_intent_id` | string | References PaymentIntent.id | `null` | PaymentIntent being disputed |
| `status` | enum | See below | — | Current dispute status |
| `reason` | string | See dispute reason list | — | Why customer disputed |
| `evidence` | object | `customer_name`, `customer_email_address`, `customer_purchase_ip`, `product_description`, `shipping_tracking_number`, `shipping_date`, `shipping_documentation`, `receipt`, `service_documentation`, `uncategorized_text`, `uncategorized_file`, etc. | `{}` | Evidence submitted to contest |
| `evidence_details.due_by` | timestamp | | — | Deadline for evidence submission |
| `evidence_details.has_evidence` | boolean | | `false` | Whether evidence submitted |
| `evidence_details.past_due` | boolean | | `false` | Whether past the deadline |
| `evidence_details.submission_count` | integer | | `0` | Number of submissions made |
| `is_charge_refundable` | boolean | | — | Whether charge can still be refunded |
| `created` | timestamp | Auto-set | — | When created |
| `metadata` | object | | `{}` | Key-value pairs |

**Dispute status states:**
- **Pre-dispute (inquiry) phase:** `warning_needs_response`, `warning_under_review`, `warning_closed`
- **Formal dispute phase:** `needs_response`, `under_review`, `won`, `lost`, `prevented`

**Dispute reasons:** `bank_cannot_process`, `check_returned`, `credit_not_processed`, `customer_initiated`, `debit_not_authorized`, `duplicate`, `fraudulent`, `general`, `incorrect_account_details`, `insufficient_funds`, `noncompliant`, `product_not_received`, `product_unacceptable`, `subscription_canceled`, `unrecognized`

---

## 6. Tools

Every tool operation is modeled on its real Stripe API counterpart. All tools require authentication (simplified as `api_key` context, always valid in the environment).

### 6.1 `create_customer`
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `name` | string | `null` | Customer's full name |
| `email` | string | `null` | Email address |
| `phone` | string | `null` | Phone number |
| `description` | string | `null` | Description |
| `metadata` | object | `{}` | Key-value pairs |

**Behavior:** Creates a new Customer with auto-generated `cus_` ID and `created` timestamp. Returns the Customer object.

**Errors:** `invalid_email` (bad format), `name_too_long` (>256 chars)

### 6.2 `update_customer`
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `customer_id` | string | — | Customer to update |
| `name` | string | `null` | New name |
| `email` | string | `null` | New email |
| `phone` | string | `null` | New phone |
| `description` | string | `null` | New description |
| `metadata` | object | `null` | New metadata |

**Behavior:** Updates fields on an existing Customer. Returns the updated Customer.

**Errors:** `resource_missing` (customer not found), `invalid_email`

### 6.3 `retrieve_customer`
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `customer_id` | string | — | Customer to retrieve |

**Behavior:** Returns the Customer object.

**Errors:** `resource_missing`

### 6.4 `list_customers`
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `limit` | integer | `10` | Max results (1-100) |
| `starting_after` | string | `null` | Pagination cursor |
| `email` | string | `null` | Filter by email |

**Behavior:** Returns a list of Customer objects.

**Errors:** `invalid_request` (bad limit)

### 6.5 `create_payment_method`
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `type` | string | — | `card`, `us_bank_account` |
| `card.number` | string | — | Card number |
| `card.exp_month` | integer | — | Expiration month |
| `card.exp_year` | integer | — | Expiration year |
| `card.cvc` | string | `null` | Card CVC |
| `billing_details` | object | `null` | Billing details |

**Behavior:** Creates a PaymentMethod. The simulation validates card numbers against a test card table (see Reference Data). Returns PaymentMethod object.

**Errors:** `invalid_card_number`, `card_expired`, `invalid_expiry_month`, `invalid_expiry_year`, `processing_error`

### 6.6 `attach_payment_method_to_customer`
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `payment_method_id` | string | — | PaymentMethod to attach |
| `customer_id` | string | — | Customer to attach to |

**Behavior:** Attaches a PaymentMethod to a Customer. A PaymentMethod can only be attached to one Customer at a time.

**Errors:** `resource_missing` (either not found), `payment_method_already_attached` (already attached to a different customer)

### 6.7 `detach_payment_method_from_customer`
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `payment_method_id` | string | — | PaymentMethod to detach |

**Behavior:** Detaches the PaymentMethod from its Customer. After detach, it can no longer be used for payments and can be re-attached elsewhere.

**Errors:** `resource_missing`

### 6.8 `list_payment_methods`
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `customer_id` | string | `null` | Filter by customer |
| `type` | string | `null` | Filter by type (`card`, `us_bank_account`) |
| `limit` | integer | `10` | Max results |

**Behavior:** Lists PaymentMethods.

### 6.9 `create_payment_intent`
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `amount` | integer | — | Amount in smallest currency unit |
| `currency` | string | — | ISO 4217 code |
| `customer_id` | string | `null` | Customer |
| `payment_method_id` | string | `null` | Payment method |
| `capture_method` | string | `automatic` | `automatic` or `manual` |
| `confirm` | boolean | `false` | Whether to confirm immediately |
| `description` | string | `null` | Description |
| `receipt_email` | string | `null` | Receipt email |
| `setup_future_usage` | string | `null` | `on_session`, `off_session` |
| `statement_descriptor` | string | `null` | Max 22 chars |
| `shipping` | object | `null` | Shipping info |
| `metadata` | object | `{}` | Key-value pairs |

**Behavior:**
- Creates a PaymentIntent with status `requires_payment_method`.
- If `confirm=true` AND `payment_method_id` provided: attaches the PM and immediately confirms.
- If `confirm=true` but no `payment_method_id`: status becomes `requires_confirmation`.
- If `confirm=false`: returns as-is.

**Errors:** `invalid_amount` (below min or above max), `unsupported_currency`, `invalid_statement_descriptor` (>22 chars), `resource_missing` (customer/pm not found)

### 6.10 `update_payment_intent`
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `payment_intent_id` | string | — | PaymentIntent to update |
| `amount` | integer | `null` | New amount |
| `currency` | string | `null` | New currency |
| `description` | string | `null` | New description |
| `receipt_email` | string | `null` | New receipt email |
| `metadata` | object | `null` | New metadata |
| `payment_method_id` | string | `null` | New payment method |

**Behavior:** Updates properties. Changing `payment_method_id` resets status to `requires_confirmation` if currently confirmed. Returns PaymentIntent.

**Errors:** `resource_missing`, `invalid_state` (cannot update canceled/succeeded intents)

### 6.11 `confirm_payment_intent`
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `payment_intent_id` | string | — | PaymentIntent to confirm |
| `payment_method_id` | string | `null` | Payment method to use |
| `receipt_email` | string | `null` | Receipt email |

**Behavior:**
- If `payment_method_id` provided and no PM set: attaches it and confirms.
- If status is `requires_payment_method` and no PM provided: → `requires_confirmation`.
- If `requires_confirmation` (or `requires_payment_method` with PM): attempts payment.
  - On success: → `succeeded` (or `requires_capture` if `capture_method=manual`)
  - On auth failure: → `requires_action` (simulated for certain card numbers)
  - On hard decline: → `requires_payment_method` (increment retry count)
  - If retry count > max (3): → `canceled`
- If status is `requires_action`: processes the simulated auth and either succeeds or fails.

**Errors:** `resource_missing`, `invalid_state` (cannot confirm canceled/succeeded intents), `payment_intent_payment_attempt_exceeded`

### 6.12 `capture_payment_intent`
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `payment_intent_id` | string | — | PaymentIntent to capture |
| `amount_to_capture` | integer | `null` | Amount to capture (defaults to full `amount_capturable`) |

**Behavior:**
- Status must be `requires_capture`.
- `amount_to_capture` must be ≤ `amount_capturable` and ≥ 0.
- On success: status → `succeeded`, `amount_capturable` reduced, `amount_received` increased.
- Creates/updates the associated Charge object.

**Errors:** `resource_missing`, `invalid_state`, `invalid_amount` (>capturable or ≤0), `payment_intent_uncapturable` (past 7-day window)

### 6.13 `cancel_payment_intent`
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `payment_intent_id` | string | — | PaymentIntent to cancel |
| `cancellation_reason` | string | `null` | `duplicate`, `fraudulent`, `requested_by_customer`, `abandoned` |

**Behavior:**
- Status must be cancelable: `requires_payment_method`, `requires_confirmation`, `requires_action`, `requires_capture`, or (rare) `processing`.
- On cancel: status → `canceled`, `canceled_at` set.
- If `requires_capture`: remaining `amount_capturable` is automatically released.

**Errors:** `resource_missing`, `invalid_state` (already succeeded, already canceled, or not in a cancelable state)

### 6.14 `retrieve_payment_intent`
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `payment_intent_id` | string | — | PaymentIntent to retrieve |

**Behavior:** Returns the PaymentIntent object.

**Errors:** `resource_missing`

### 6.15 `list_payment_intents`
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `customer_id` | string | `null` | Filter by customer |
| `status` | string | `null` | Filter by status |
| `limit` | integer | `10` | Max results |
| `starting_after` | string | `null` | Pagination cursor |

**Behavior:** Returns a list of PaymentIntents.

### 6.16 `create_refund`
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `charge_id` | string | `null` | Charge to refund |
| `payment_intent_id` | string | `null` | PaymentIntent to refund |
| `amount` | integer | `null` | Amount to refund (default: full remaining) |
| `reason` | string | `null` | `duplicate`, `fraudulent`, `requested_by_customer` |
| `metadata` | object | `{}` | Key-value pairs |

**Behavior:**
- One of `charge_id` or `payment_intent_id` is required.
- `amount` must be ≤ remaining unrefunded amount on the charge (if charge specified) or ≤ `amount_received - total_refunded` on the payment intent.
- Creates a Refund with status `succeeded`.
- Updates `amount_refunded` on the charge; sets `refunded=true` if fully refunded.

**Errors:** `resource_missing` (charge/pi not found), `invalid_amount` (exceeds unrefunded), `charge_already_refunded` (already fully refunded), `charge_disputed` (cannot refund during active dispute)

### 6.17 `list_refunds`
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `charge_id` | string | `null` | Filter by charge |
| `payment_intent_id` | string | `null` | Filter by payment intent |
| `limit` | integer | `10` | Max results |

**Behavior:** Returns a list of Refunds.

### 6.18 `create_dispute` (simulated event — not a direct API call)
Disputes are triggered automatically when a charge is eligible (simulated as a background process or explicit for testing). They represent the bank notifying the merchant of a chargeback.

### 6.19 `retrieve_dispute`
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `dispute_id` | string | — | Dispute to retrieve |

**Behavior:** Returns the Dispute object.

**Errors:** `resource_missing`

### 6.20 `update_dispute`
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `dispute_id` | string | — | Dispute to update |
| `evidence` | object | — | Evidence fields to submit |
| `submit` | boolean | `true` | Whether to immediately submit to bank |

**Behavior:**
- Updates the `evidence` object on the dispute.
- If `submit=true`: marks evidence as submitted, updates status to `under_review`.
- The system evaluates the evidence against the dispute reason and decides outcome (`won` or `lost`) after a simulated delay.
- If no evidence submitted by `evidence_details.due_by`: auto-lost.

**Errors:** `resource_missing`, `invalid_state` (dispute already resolved), `evidence_too_long` (>150,000 chars combined), `evidence_required_fields_missing` (some dispute types require specific fields)

### 6.21 `list_disputes`
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `charge_id` | string | `null` | Filter by charge |
| `payment_intent_id` | string | `null` | Filter by payment intent |
| `limit` | integer | `10` | Max results |
| `status` | string | `null` | Filter by status |

**Behavior:** Returns a list of Disputes.

---

## 7. Complexity Design

### Resource Lifecycles & State Machines

**PaymentIntent Full State Machine:**
```
                        ┌─────────────┐
                        │  canceled   │
                        └──────┬──────┘
                               ▲
             cancel ───────────┤
                               │
┌──────────────────┐    ┌──────┴──────┐    ┌──────────────────┐
│ requires_payment │───►│ requires    │───►│ requires_action  │
│ _method          │    │ confirmation│    │                  │
└──────────────────┘    └──────┬──────┘    └────────┬─────────┘
         ▲                     │                     │
         │               confirm  (3DS)             │ authenticate
         │                     │                     │
         │                     ▼                     ▼
         │              ┌──────────────┐    ┌──────────────────┐
         └──────────────┤  processing  │◄───│ (back from auth) │
         (fail/decline) └──────┬───────┘    └──────────────────┘
                               │
                    ┌──────────┴──────────┐
                    │                     │
                    ▼                     ▼
            ┌──────────────┐    ┌──────────────────┐
            │  succeeded   │    │ requires_capture │
            │ (auto-capt)  │    │ (manual capture) │
            └──────────────┘    └────────┬─────────┘
                        ▲                │ capture (within 7d)
                        │                ▼
                        │         ┌──────────────┐
                        └─────────┤  succeeded   │
                                  │ (captured)   │
                                  └──────────────┘
```

**Dispute Lifecycle:**
```
inquiry (pre-dispute)
    warning_needs_response ──► warning_under_review ──► warning_closed
         │                         │
         ▼                         ▼
    formal dispute ──────────────────┘
         │
         ▼
    needs_response (evidence window: 7-21 days)
         │
         ├── submit evidence ──► under_review ──► won OR lost
         │
         └── no evidence by deadline ──► lost (auto)
```

### Rules (Condition → Outcome Policies)

**R1 — Minimum Charge Rule:** Any PaymentIntent with `amount` below the currency's minimum threshold (e.g., $0.50 USD) must be rejected with `invalid_amount`. This models real minimum-to-cover-fee economics.

**R2 — Capture Window Expiry:** A PaymentIntent in `requires_capture` status auto-cancels after **7 days** from creation (or from entering `requires_capture`). If an agent delays capturing a hold, the authorization expires and the intent is canceled, forcing re-creation.

**R3 — Refund Cannot Exceed Charge:** When creating a Refund, the `amount` plus all previous refunds on the same charge must not exceed the original `amount_captured`. This prevents over-refunding.

**R4 — No Refunds During Active Dispute:** If a Charge has an active dispute (status is `needs_response` or `under_review`), no refund can be created against it. The dispute must be resolved first.

**R5 — Confirmation Retry Limit:** A PaymentIntent can be confirmed a maximum of **3 times** (configurable). After 3 failed confirmations it auto-cancels. This models real card network retry limits.

**R6 — Dispute Evidence Deadline:** If `evidence` is not submitted before `evidence_details.due_by`, the dispute auto-transitions to `lost`. The agent must track deadlines.

**R7 — Statement Descriptor Length:** `statement_descriptor` and `statement_descriptor_suffix` must each be ≤ 22 characters. Longer values are rejected.

**R8 — Partial Capture Constraint:** When capturing a PaymentIntent with `amount_to_capture`, the value must be ≤ `amount_capturable`. After capture, `amount_capturable` decreases. Multiple partial captures allowed until fully captured.

**R9 — PaymentMethod-Customer Binding:** A PaymentMethod attached to Customer A cannot be used in a PaymentIntent for Customer B. If the agent attempts this, the system returns `payment_method_mismatch` error.

**R10 — Expired Card Decline:** If a PaymentMethod's `card.exp_year` is in the past (or `exp_month`/`exp_year` < current date), confirmation of a PaymentIntent using that method fails with `card_declined` and reason `expired_card`.

### Dependencies (Cross-Entity Checks)

**D1 — Charge Depends on PaymentIntent:** A Charge is only created via PaymentIntent confirmation. No direct charge creation. If the PaymentIntent is canceled, its latest charge (if uncaptured) is voided.

**D2 — Refund Depends on Charge:** A Refund must reference a valid Charge (or PaymentIntent with a `latest_charge_id`). The Charge must exist and have been in `succeeded` status (i.e., `paid=true` and `captured=true`).

**D3 — Dispute Depends on Charge:** A Dispute is raised against a Charge that was successfully captured and paid. Disputes cannot be created on `pending` or `failed` charges.

**D4 — Capture Requires Confirmation:** A PaymentIntent cannot be captured unless it has been confirmed (status must be `requires_capture`). Confirmation must precede capture.

**D5 — Confirmation Requires PaymentMethod:** A PaymentIntent cannot move past `requires_confirmation` without a valid PaymentMethod attached (either via parameter or pre-attached to the customer).

**D6 — Evidence Submission Requires Open Dispute:** Evidence can only be submitted for disputes in `needs_response` status. Once a dispute is `won` or `lost`, it is final.

### Constraints (Field-Level or Structural Limits)

**C1 — Amount Precision:** All amounts are integers representing the smallest currency unit. Zero-decimal currencies (JPY, KRW, etc.) cannot have fractional amounts.

**C2 — Currency Support:** Only 135+ specific currencies (as in Stripe's supported list) are valid. Unknown currencies return `unsupported_currency`.

**C3 — Maximum Amount Digits:** For most currencies, the maximum `amount` is 8 digits (99,999,999 in smallest unit). For card payments, this is constrained further by card network rules.

**C4 — Evidence Character Limit:** All text-based evidence fields combined must total ≤ 150,000 characters.

**C5 — Metadata Limits:** Metadata is limited to 50 keys, with each key ≤ 40 characters and each value ≤ 500 characters.

**C6 — Dispute Window:** Cardholders can dispute charges for up to 120 days after the original payment. The environment tracks this and rejects disputes on charges older than this window.

**C7 — Pagination Limit:** List operations are capped at `limit=100`. Requests with higher limits are silently capped.

**C8 — PaymentMethod Uniqueness on Customer:** A Customer can have at most 10 PaymentMethods attached. Attempting to attach an 11th returns `max_payment_methods_exceeded`.

**C9 — IDempotency on Create Operations:** Each create operation generates a unique ID. Duplicate creation of identical PaymentIntents is allowed (they get different IDs), but identical Refunds against the same charge are allowed (they each reduce the remaining amount).

---

## 8. Reference Data

### 8.1 Test Card Numbers

| Number | Brand | Last4 | Country | Exp Month | Exp Year | CVC | Behavior |
|---|---|---|---|---|---|---|---|
| `4242424242424242` | visa | 4242 | US | 12 | 2030 | 123 | Always succeeds |
| `4000056655665556` | visa_debit | 5556 | US | 12 | 2030 | 123 | Always succeeds (debit) |
| `5555555555554444` | mastercard | 4444 | US | 12 | 2030 | 123 | Always succeeds |
| `2223003122003222` | mastercard | 3222 | US | 12 | 2030 | 123 | Always succeeds |
| `378282246310005` | amex | 0005 | US | 12 | 2030 | 1234 | Always succeeds |
| `371449635398431` | amex | 8431 | US | 12 | 2030 | 1234 | Always succeeds |
| `4000000000003220` | visa | 3220 | US | 12 | 2030 | 123 | Requires 3DS (requires_action) |
| `4000000000003063` | visa | 3063 | US | 12 | 2030 | 123 | Requires 3DS (requires_action) |
| `4000000000000002` | visa | 0002 | US | 12 | 2030 | 123 | Card declined (generic) |
| `4000000000009995` | visa | 9995 | US | 12 | 2030 | 123 | Card declined (insufficient funds) |
| `4000000000009987` | visa | 9987 | US | 12 | 2030 | 123 | Card declined (lost card) |
| `4000000000009979` | visa | 9979 | US | 12 | 2030 | 123 | Card declined (stolen card) |
| `4000000000000127` | visa | 0127 | US | 12 | 2030 | 123 | Incorrect CVC |
| `4000000000000119` | visa | 0119 | US | 12 | 2030 | 123 | Processing error |
| `4000000000000259` | visa | 0259 | US | 12 | 2020 | 123 | Expired card |
| `4000000000000101` | visa | 0101 | US | 12 | 2030 | 123 | Disputed charge (triggers dispute on capture) |

### 8.2 Supported Currencies (Subset)

| Code | Name | Zero-Decimal | Minimum Amount | Maximum Amount |
|---|---|---|---|---|
| `usd` | US Dollar | No | 50 (cents) | 99999999 |
| `eur` | Euro | No | 50 | 99999999 |
| `gbp` | British Pound | No | 30 | 99999999 |
| `jpy` | Japanese Yen | Yes | 50 | 99999999 |
| `cad` | Canadian Dollar | No | 50 | 99999999 |
| `aud` | Australian Dollar | No | 50 | 99999999 |
| `chf` | Swiss Franc | No | 50 | 99999999 |
| `sgd` | Singapore Dollar | No | 50 | 99999999 |
| `hkd` | Hong Kong Dollar | No | 400 | 99999999 |
| `nok` | Norwegian Krone | No | 300 | 99999999 |
| `sek` | Swedish Krona | No | 300 | 99999999 |
| `dkk` | Danish Krone | No | 250 | 99999999 |
| `nzd` | New Zealand Dollar | No | 50 | 99999999 |
| `krw` | South Korean Won | Yes | 50 | 99999999 |
| `inr` | Indian Rupee | No | 50 | 999999999 (9 digits) |
| `brl` | Brazilian Real | No | 50 | 99999999 |
| `mxn` | Mexican Peso | No | 1000 | 99999999 |
| `thb` | Thai Baht | No | 1000 | 99999999 |

### 8.3 Dispute Reasons

| Reason | Description | Required Evidence Fields |
|---|---|---|
| `fraudulent` | Cardholder claims unauthorized use | `customer_purchase_ip`, `customer_communication`, `uncategorized_text` |
| `product_not_received` | Item never arrived | `shipping_documentation`, `shipping_tracking_number`, `shipping_date`, `product_description` |
| `product_unacceptable` | Item defective or wrong | `product_description`, `service_documentation`, `customer_communication` |
| `duplicate` | Charged more than once | `duplicate_charge_documentation`, `duplicate_charge_explanation`, `duplicate_charge_id` |
| `credit_not_processed` | Refund not received | `refund_policy`, `refund_policy_disclosure`, `refund_refusal_explanation` |
| `subscription_canceled` | Subscription still billed after cancel | `customer_communication`, `cancellation_policy`, `cancellation_policy_disclosure` |
| `unrecognized` | Customer doesn't recognize charge | `receipt`, `customer_email_address`, `customer_name`, `product_description` |
| `general` | Other reason | `uncategorized_text`, `customer_communication`, `product_description` |
| `insufficient_funds` | Customer claims no funds available | `customer_communication`, `billing_address` |
| `bank_cannot_process` | Bank processing error | `customer_communication` |

### 8.4 Sample Customers (Pre-Seeded)

| ID | Name | Email | Balance |
|---|---|---|---|
| `cus_sample_01` | Acme Corp | billing@acme.com | 0 |
| `cus_sample_02` | Jane Smith | jane@example.com | 0 |
| `cus_sample_03` | Bob's Bakery | bob@bobsbakery.com | 0 |
| `cus_sample_04` | Global Widgets | orders@globalwidgets.io | 0 |
| `cus_sample_05` | Alice Johnson | alice@personal.email | 0 |

---

## 9. Sources

| URL | What It Contributed |
|---|---|
| `https://docs.stripe.com/api/payment_intents/object` | Full PaymentIntent object schema, all fields, status enums, defaults |
| `https://docs.stripe.com/api/payment_intents/create` | Create parameters, validation rules, amount/currency constraints |
| `https://docs.stripe.com/api/payment_intents/confirm` | Confirmation behavior, status transitions, error scenarios, 3DS flow |
| `https://docs.stripe.com/api/payment_intents/capture` | Capture parameters, partial capture, 7-day auto-cancel rule |
| `https://docs.stripe.com/api/payment_intents/cancel` | Cancelable states, cancellation reasons, auto-refund behavior |
| `https://docs.stripe.com/payments/paymentintents/lifecycle` | Complete state machine diagram, status flow, all 7 statuses |
| `https://docs.stripe.com/api/charges/object` | Charge schema, amount_captured/amount_refunded/captured/refunded/disputed fields |
| `https://docs.stripe.com/api/refunds/object` | Refund schema, statuses, reason enums |
| `https://docs.stripe.com/api/refunds/create` | Refund creation constraints, must not exceed remaining amount |
| `https://docs.stripe.com/api/disputes/object` | Dispute schema, statuses, reason enums, evidence fields |
| `https://docs.stripe.com/api/disputes/update` | Evidence submission, submit flag, evidence character limit (150k) |
| `https://docs.stripe.com/disputes/how-disputes-work` | Full dispute lifecycle: inquiry phase, formal dispute, timeline (7-21 days response, 120-day filing), fees |
| `https://docs.stripe.com/disputes/api` | Evidence field details, file upload IDs, programmatic dispute management |
| `https://docs.stripe.com/api/customers/object` | Customer schema, field constraints (name 256, email 512, phone 20) |
| `https://docs.stripe.com/api/payment_methods/object` | PaymentMethod schema, type enum, card details |
| `https://docs.stripe.com/api/payment_methods/attach` | Attach/detach behavior, customer binding rules |
| `https://docs.stripe.com/currencies` | Supported currencies list, zero-decimal currencies, min/max amounts per currency |
| `https://arxiv.org/html/2412.14161v2` | TheAgentCompany benchmark — environment design patterns, task structure, checkpoint evaluation methodology (inspiration for environment architecture) |