# PaymentGate — Payment Processing Environment Research Report

## 1. Existing-Environment Analysis

**Current coverage by domain:**

| Domain | Environments | What they cover |
|--------|-------------|-----------------|
| **ip** | DnsManager | DNS management (Route 53) — hosted zones, records, health checks, DNSSEC, CIDR routing |
| **resource** | CloudFrontCDN | CDN (CloudFront) — distributions, origins, cache behaviors, geo-restrictions, SSL |
| **resource** | CloudVM | Cloud compute (EC2) — VMs, storage, snapshots, images, security groups, key pairs |

**Coverage gaps identified:**

1. **Domain gap — no `finance` environment exists.** All current environments are infrastructure-focused (networking, compute, CDN). A payment-processing environment would open an entirely new domain with unique complexity: financial transactions, dispute lifecycles, fraud detection, fund flows, and strict regulatory/compliance rules.

2. **Counterpart gap — no payment/checkout system.** The existing environments provision infrastructure and serve content, but none handle the transaction layer that would logically sit above them (e.g., charging for CloudVM instances, paying for CloudFront data transfer). A payment system is a natural counterpart.

3. **Complexity gap — state-machine richness.** The existing environments have 2-to-5-state entity lifecycles (e.g., `pending → insync`, `InProgress → Deployed`). Payment processing offers 7+ state transitions per entity, with branching paths (success, failure, requires_action, canceled), and timed expiration windows — a substantially richer complexity surface.

4. **Adjacent-system gaps** — CloudVM + CloudFrontCDN + DnsManager all belong to the AWS ecosystem, but there is no **IAM** (security domain) for access control or **S3** (resource domain) for object storage. A `security`-domain environment (IAM) would be the most direct counterpart to the existing AWS trio.

---

## 2. Proposed Research Directions

### Direction A: **PaymentGate** (domain: `finance`)
A payment processing environment modeled on the **Stripe API**. Core resources: Customers, PaymentIntents, Charges, Refunds, Disputes, Balance Transactions, and Reviews. The environment captures the full payment lifecycle — authorization, capture, refund, dispute, chargeback — layered with fraud detection (Radar risk scoring), manual review queues, and multi-step state machines with timed expirations.

**Why it's valuable:** (a) Completely uncovered domain. (b) Extremely rich real-world API with excellent documentation. (c) Multiple interacting entities with branching state machines (PaymentIntent has 7 statuses). (d) Natural complexity from financial rules: refund limits, dispute evidence windows, capture-expiry timers, fraud risk scoring. (e) Realistic failure modes: card declines, insufficient funds, expired authorizations, 3D Secure authentication.

### Direction B: **AccessGuard** (domain: `security`)
An identity-and-access-management environment modeled on **AWS IAM**. Entities: Users, Groups, Roles, Policies (identity-based, resource-based, permissions boundaries), and Policy Simulator. Complexity comes from policy evaluation logic (explicit deny > allow > default deny), permission boundaries, cross-account role assumptions, and session policies.

**Why less preferred:** While IAM has rich combinatorial complexity in policy evaluation, the entity state machines are relatively simple (create/update/delete only). Fewer multi-step workflows than payment processing.

### Direction C: **SkyBooking** (domain: `travel`)
A flight-booking environment modeled on **Amadeus/NDC APIs**. Core resources: Flights, Bookings, Passengers, FareRules, AncillaryServices. Complexity from fare-class rules, cancellation penalties, itinerary pricing rules, seat availability, and multi-city booking constraints.

**Why less preferred:** Travel APIs are less centralized than payment APIs; multiple competing standards (NDC, EDIFACT, proprietary). Less mature RESTful documentation compared to Stripe.

### ✅ Committed Direction: **PaymentGate** (domain: `finance`)

**Rationale:** Payment processing offers the richest state machine complexity among the candidates, has a single dominant real-world API (Stripe) with world-class documentation, introduces an entirely new domain (`finance`), and provides natural complexity through financial rules, timed operations, risk scoring, and multi-step dispute handling. The environment will test an agent's ability to navigate branching state transitions, respect monetary constraints, handle idempotency, manage interdependent entity lifecycles, and respond to time-sensitive operations (e.g., capture windows, dispute evidence deadlines).

---

## 3. Overview

**PaymentGate** models a payment-processing platform based on the **Stripe API**. The system processes card payments from end to end: creating customers, setting up payment intents, confirming charges, handling refunds, managing disputes (chargebacks), tracking balance impact, and reviewing flagged transactions.

**Core resources and their relationships:**

```
Customer ── holds ──> PaymentMethod (abstracted)
                      │
                      └──┐
PaymentIntent ──confirms──> Charge
                              │
                       ┌──────┼──────┐
                       ▼      ▼      ▼
                    Refund  Dispute  Review
                       │      │        │
                       └──────┴────────┘
                              ▼
                    BalanceTransaction (ledger)
```

- **Customer** — represents a buyer. PaymentIntents are created for customers.
- **PaymentIntent** — tracks a payment from creation through to success/failure. Supports automatic and manual capture. Stores the amount, currency, and payment method.
- **Charge** — created when a PaymentIntent is confirmed. Represents a single attempt to move money. Charges can be captured (if using manual capture), refunded, or disputed.
- **Refund** — returns funds from a captured charge. Supports partial refunds; total refunded amount cannot exceed the captured amount.
- **Dispute** — a cardholder challenges a charge with their issuing bank. Has a strict evidence-submission deadline. Outcome is `won` or `lost`.
- **Review** — a payment flagged by the fraud detection system as elevated-risk, placed in a manual review queue. Must be approved or the charge is reversed.
- **BalanceTransaction** — a ledger entry recording every financial impact on the account (charges, refunds, disputes, fees).

**Fraud detection (Radar)** is a cross-cutting concern: every charge receives a risk score (0–100) and risk level (`normal`, `elevated`, `highest`). High-risk charges are automatically blocked; elevated-risk ones are placed in the review queue.

---

## 4. Research Findings

### 4.1 The PaymentIntent Lifecycle (State Machine)

The PaymentIntent is the central entity in the modern Stripe API (replacing the deprecated Charges API). Its lifecycle has 7 states:

1. **requires_payment_method** — Created, no payment method attached yet. Can update amount/currency.
2. **requires_confirmation** — Payment method attached, ready to confirm. (Most integrations skip this by providing payment method at confirmation time.)
3. **requires_action** — Additional authentication needed (e.g., 3D Secure). The next_action field indicates what's needed.
4. **processing** — Payment is processing asynchronously (bank debits, etc.). For card payments with automatic capture, this is transient.
5. **requires_capture** — (Only with `capture_method=manual`) Funds authorized but not yet captured. The charge is created in an uncaptured state. Must be captured within 7 days (default) or the authorization expires.
6. **succeeded** — Payment completed successfully. Funds are in the account (pending settlement).
7. **canceled** — Canceled before reaching processing/succeeded. Irreversible.

*Key transitions:*
- `confirm()` from requires_payment_method or requires_confirmation → may become requires_action, processing, requires_capture, or succeeded
- `capture()` from requires_capture → succeeded (or processing for async methods)
- `cancel()` from requires_payment_method, requires_confirmation, or requires_action → canceled

### 4.2 Authorization and Capture (Two-Phase Payments)

Setting `capture_method=manual` on a PaymentIntent creates a two-phase flow:
1. **Authorization**: Confirming the PaymentIntent authorizes a hold on the card (creates a Charge with `captured=false`).
2. **Capture**: A separate `capture` call moves the funds. The capture must happen within the authorization window (default 7 days). After that, `charge_expired_for_capture` error is raised.

Partial capture is possible (capture less than the full authorized amount). Multiple captures are possible (multi-capture) up to the authorized amount.

### 4.3 Refund Rules

- A charge can be refunded partially multiple times, as long as the total refunded amount ≤ the captured amount.
- Once fully refunded, `charge.refunded=true` and no further refunds are allowed.
- Refund statuses: `pending`, `requires_action`, `succeeded`, `failed`, `canceled`.
- Refunds for `fraudulent` reason add the card and email to block lists.
- Disputed charges cannot be refunded directly (`refund_disputed_payment` error).
- The Stripe processing fee is *not* refunded; the merchant absorbs it.

### 4.4 Dispute Lifecycle

1. **Pre-dispute**: Early Fraud Warning (EFW) signals potential fraud before a formal dispute.
2. **Inquiry** (some card networks): A request for information. If unanswered, it escalates to a formal chargeback.
3. **Formal dispute (`needs_response`)**: The issuer debits the disputed amount + dispute fee from the merchant's account. The merchant has 7–21 days (varies by network) to submit evidence.
4. **Under review**: Evidence submitted, issuer evaluates (60–75 days typically).
5. **Resolution**: `won` (funds returned) or `lost` (funds remain with cardholder).

Dispute statuses: `warning_needs_response`, `warning_under_review`, `warning_closed`, `needs_response`, `under_review`, `won`, `lost`, `prevented`.

Evidence types include: product_description, customer_signature, receipt, shipping_documentation, refund_policy, customer_communication, cancellation_policy, and more (25+ fields).

### 4.5 Fraud Detection (Radar)

Every payment receives:
- **risk_score** (0–100 integer, available with Radar for Fraud Teams)
- **risk_level**: `normal`, `elevated`, `highest`, `not_assessed`, `unknown`

Built-in rules:
- `highest` risk → automatically blocked
- `elevated` risk → placed in manual review queue (creates a Review object)
- `normal` risk → approved

Custom rules can be written (e.g., "block if country=NG AND amount>10000").

### 4.6 Error and Decline Codes

The Stripe API returns structured errors with `type`, `code`, and `decline_code`:

**Card decline codes** (subset): `insufficient_funds`, `expired_card`, `incorrect_cvc`, `incorrect_number`, `processing_error`, `card_declined`, `authentication_required`, `stolen_card`, `lost_card`, `pickup_card`, `do_not_honor`, `transaction_not_allowed`.

**API error codes** (subset): `amount_too_small`, `amount_too_large`, `charge_already_refunded`, `charge_disputed`, `charge_already_captured`, `charge_expired_for_capture`, `capture_charge_authorization_expired`, `payment_intent_unexpected_state`, `payment_intent_authentication_failure`, `refund_disputed_payment`, `balance_insufficient`.

### 4.7 Amount and Currency Rules

- Amounts are specified in the **smallest currency unit** (cents for USD, yen for JPY).
- Over 135 supported currencies.
- Zero-decimal currencies (JPY, KRW, etc.) — amount is the actual value (500 = 500 yen).
- Minimum charge: $0.50 USD equivalent.
- Maximum charge: 8 digits for most currencies (99,999,999 in smallest unit = $999,999.99).
- Statement descriptors: 22-character limit, cannot contain `<`, `>`, `'`, `"`, `*`, and cannot be entirely numeric.

---

## 5. Entities

### 5.1 Customer
**Purpose:** Represents a buyer — the entity being charged.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `customer_id` | string | Auto-generated, format `cus_` + alphanumeric | — | Unique identifier |
| `name` | string | max 256 chars | null | Full name or business name |
| `email` | string | max 512 chars, valid email format | null | Email address |
| `phone` | string | max 20 chars | null | Phone number |
| `description` | string | max 512 chars | null | Arbitrary description |
| `address` | dict | `{line1, line2, city, state, postal_code, country}` | null | Billing address |
| `shipping` | dict | `{name, phone, address}` | null | Shipping information |
| `balance` | integer | negative values = credit | 0 | Account balance in smallest currency unit (credit to customer) |
| `currency` | string (enum) | lowercase ISO 4217 | null | Default currency for credits |
| `metadata` | dict | key-value pairs, max 20 keys, each key max 40 chars, each value max 500 chars | {} | Structured key-value store |
| `created_at` | timestamp | ISO 8601 | — | Creation timestamp |

### 5.2 PaymentIntent
**Purpose:** Tracks the entire lifecycle of a payment from creation through confirmation to completion.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `payment_intent_id` | string | Auto-generated, format `pi_` + alphanumeric | — | Unique identifier |
| `customer_id` | string (nullable) | FK to Customer | null | The customer this payment is for |
| `amount` | integer | min depends on currency (~50 USD cents equiv), max 8 digits (99,999,999) | — | Amount in smallest currency unit |
| `currency` | string (enum) | lowercase ISO 4217 from supported list | — | Three-letter currency code |
| `status` | string (enum) | One of: `requires_payment_method`, `requires_confirmation`, `requires_action`, `processing`, `requires_capture`, `succeeded`, `canceled` | `requires_payment_method` | Current state in the lifecycle |
| `capture_method` | string (enum) | `automatic` or `manual` | `automatic` | When to capture funds |
| `confirmation_method` | string (enum) | `automatic` or `manual` | `automatic` | How to confirm |
| `payment_method` | string (nullable) | Valid payment method ID | null | Attached payment method |
| `description` | string | max 512 chars | null | Description shown in dashboard |
| `statement_descriptor` | string (nullable) | max 22 chars, no special chars, not all digits | null | Text on customer's bank statement |
| `statement_descriptor_suffix` | string (nullable) | max 22 chars combined with prefix | null | Suffix appended to account's prefix |
| `metadata` | dict | Same as Customer | {} | Structured metadata |
| `setup_future_usage` | string (enum, nullable) | `on_session`, `off_session`, or null | null | Indicates if payment method should be saved |
| `receipt_email` | string (nullable) | max 800 chars | null | Email for receipt |
| `shipping` | dict (nullable) | `{name, phone, address, carrier, tracking_number}` | null | Shipping info |
| `next_action` | dict (nullable) | `{type, ...}` | null | Next step required (e.g., 3D Secure) |
| `last_payment_error` | dict (nullable) | `{type, code, decline_code, message}` | null | Error details if payment failed |
| `cancellation_reason` | string (enum, nullable) | `duplicate`, `fraudulent`, `requested_by_customer`, `abandoned`, `failed_invoice`, `void_invoice`, `automatic` | null | Why the intent was canceled |
| `amount_capturable` | integer | 0 ≤ amount_capturable ≤ amount | — | Amount remaining to be captured (only in `requires_capture` state) |
| `created_at` | timestamp | ISO 8601 | — | Creation timestamp |
| `client_secret` | string | Auto-generated | — | Secret key for client-side confirmation |

### 5.3 Charge
**Purpose:** Represents a single attempt to move money into the merchant's account. Created when a PaymentIntent is confirmed.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `charge_id` | string | Auto-generated, format `ch_` + alphanumeric | — | Unique identifier |
| `payment_intent_id` | string (nullable) | FK to PaymentIntent | null | Parent PaymentIntent |
| `customer_id` | string (nullable) | FK to Customer | null | Customer charged |
| `amount` | integer | Positive integer | — | Amount intended to be collected |
| `amount_captured` | integer | 0 ≤ amount_captured ≤ amount | — | Amount actually captured |
| `amount_refunded` | integer | 0 ≤ amount_refunded ≤ amount_captured | — | Amount refunded so far |
| `currency` | string (enum) | Same as PaymentIntent | — | Currency |
| `captured` | boolean | — | true | Whether the charge has been captured |
| `refunded` | boolean | — | false | Whether fully refunded |
| `disputed` | boolean | — | false | Whether the charge is/was disputed |
| `status` | string (enum) | `succeeded`, `pending`, `failed` | — | Payment outcome status |
| `paid` | boolean | — | — | Whether payment succeeded |
| `failure_code` | string (nullable) | From decline codes list | null | Reason for failure |
| `failure_message` | string (nullable) | Human-readable | null | Failure description |
| `outcome` | dict | `{network_status, reason, risk_level, risk_score, seller_message, type}` | — | Risk assessment and network result |
| `billing_details` | dict | `{address, email, name, phone}` | — | Billing info at time of transaction |
| `payment_method_details` | dict (nullable) | `{type, card: {brand, last4, exp_month, exp_year, ...}}` | null | Payment method details at time of charge |
| `statement_descriptor` | string (nullable) | max 22 chars | null | Statement descriptor used |
| `receipt_email` | string (nullable) | max 800 chars | null | Receipt destination |
| `receipt_url` | string (nullable) | URL | null | Link to hosted receipt |
| `metadata` | dict | Same as PaymentIntent | {} | Structured metadata (copied from PaymentIntent at creation) |
| `created_at` | timestamp | ISO 8601 | — | Creation timestamp |

### 5.4 Refund
**Purpose:** Returns funds from a charge to the customer.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `refund_id` | string | Auto-generated, format `re_` + alphanumeric | — | Unique identifier |
| `charge_id` | string (nullable) | FK to Charge | null | Charge being refunded |
| `payment_intent_id` | string (nullable) | FK to PaymentIntent | null | PaymentIntent being refunded |
| `amount` | integer | ≤ remaining unrefunded amount of charge | — | Amount to refund in smallest currency unit |
| `currency` | string (enum) | Must match charge currency | — | Currency |
| `status` | string (enum) | `pending`, `requires_action`, `succeeded`, `failed`, `canceled` | — | Current refund status |
| `reason` | string (enum, nullable) | `duplicate`, `fraudulent`, `requested_by_customer`, or null | null | Reason for the refund |
| `failure_reason` | string (nullable) | e.g., `expired_or_canceled_card`, `insufficient_funds` | null | Why the refund failed |
| `metadata` | dict | Same pattern | {} | Structured metadata |
| `created_at` | timestamp | ISO 8601 | — | Creation timestamp |

### 5.5 Dispute
**Purpose:** Represents a cardholder challenging a charge with their issuing bank.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `dispute_id` | string | Auto-generated, format `du_` + alphanumeric | — | Unique identifier |
| `charge_id` | string | FK to Charge | — | The disputed charge |
| `payment_intent_id` | string (nullable) | FK to PaymentIntent | null | Parent PaymentIntent |
| `amount` | integer | May differ from charge amount | — | Disputed amount |
| `currency` | string (enum) | ISO 4217 | — | Currency |
| `status` | string (enum) | `warning_needs_response`, `warning_under_review`, `warning_closed`, `needs_response`, `under_review`, `won`, `lost`, `prevented` | — | Current dispute status |
| `reason` | string (enum) | `bank_cannot_process`, `check_returned`, `credit_not_processed`, `customer_initiated`, `debit_not_authorized`, `duplicate`, `fraudulent`, `general`, `incorrect_account_details`, `insufficient_funds`, `noncompliant`, `product_not_received`, `product_unacceptable`, `subscription_canceled`, `unrecognized` | — | Reason cardholder gave |
| `evidence` | dict | 25+ subfields; combined char count ≤ 150,000 | — | Evidence submission for response |
| `evidence_details` | dict | `{due_by, has_evidence, past_due, submission_count}` | — | Evidence submission status |
| `is_charge_refundable` | boolean | — | true | Whether the charge can still be refunded |
| `metadata` | dict | Same pattern | {} | Structured metadata |
| `created_at` | timestamp | ISO 8601 | — | Creation timestamp |

### 5.6 Review
**Purpose:** Represents a payment flagged by fraud detection that requires manual human review.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `review_id` | string | Auto-generated, format `prv_` + alphanumeric | — | Unique identifier |
| `charge_id` | string (nullable) | FK to Charge | null | Associated charge |
| `payment_intent_id` | string | FK to PaymentIntent | — | Associated PaymentIntent |
| `open` | boolean | — | true | Whether review still needs action |
| `reason` | string (enum) | `rule`, `manual`, `approved`, `refunded`, `refunded_as_fraud`, `disputed`, `redacted`, `canceled`, `payment_never_settled`, `acknowledged` | — | Why review is open/closed |
| `closed_reason` | string (enum, nullable) | `approved`, `refunded`, `refunded_as_fraud`, `disputed`, `redacted`, `canceled`, `payment_never_settled`, `acknowledged` | null | How the review was resolved |
| `billing_zip` | string (nullable) | — | null | Billing postal code from the payment |
| `ip_address` | string (nullable) | IPv4 or IPv6 | null | IP address of the customer |
| `created_at` | timestamp | ISO 8601 | — | Creation timestamp |

### 5.7 BalanceTransaction
**Purpose:** A ledger entry recording every financial impact on the merchant's account balance.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `balance_transaction_id` | string | Auto-generated, format `txn_` + alphanumeric | — | Unique identifier |
| `amount` | integer | Positive = funds collected, negative = funds sent out | — | Gross amount in smallest currency unit |
| `currency` | string (enum) | ISO 4217 | — | Currency |
| `net` | integer | = amount - fee | — | Net impact on balance |
| `fee` | integer | ≥ 0 | — | Fees paid for this transaction |
| `fee_details` | list[dict] | Each: `{amount, type, description, application}` | [] | Breakdown of fees |
| `status` | string (enum) | `available` or `pending` | — | Whether funds are available for payout |
| `type` | string (enum) | `charge`, `refund`, `payment`, `payment_refund`, `payment_failure_refund`, `stripe_fee`, `adjustment`, `payout`, `transfer`, `dispute`, etc. | — | Transaction type |
| `source` | string (nullable) | ID of the source object (charge, refund, etc.) | null | Which object caused this transaction |
| `description` | string (nullable) | max 512 chars | null | Human-readable description |
| `available_on` | timestamp | ISO 8601 | — | Date funds become available for payout |
| `created_at` | timestamp | ISO 8601 | — | Creation timestamp |

---

## 6. Tools

### Customer Tools

| Tool | Parameters | Behavior | Returns | Errors |
|------|-----------|----------|---------|--------|
| `create_customer` | `name` (optional), `email` (optional), `phone` (optional), `description` (optional), `address` (optional, dict), `shipping` (optional, dict), `metadata` (optional, dict) | Creates a new customer record. | Customer object with auto-generated `customer_id` and `created_at`. | `email_invalid` if email format is bad. |
| `update_customer` | `customer_id` (required), plus any subset of: `name`, `email`, `phone`, `description`, `address`, `shipping`, `metadata` | Updates mutable fields on an existing customer. Only provided fields are changed; omitted fields retain their current values. | Updated Customer object. | `resource_missing` if customer_id not found. |
| `retrieve_customer` | `customer_id` (required) | Fetches a single customer by ID. | Customer object. | `resource_missing` if not found. |
| `list_customers` | `limit` (optional, default 10, max 100), `starting_after` (optional), `ending_before` (optional) | Lists customers with cursor-based pagination, most recent first. | `{data: [Customer...], has_more: boolean}` | — |
| `delete_customer` | `customer_id` (required) | Permanently deletes a customer. Does not delete associated charges or refunds. | `{deleted: true, customer_id}` | `resource_missing` if not found. |

### PaymentIntent Tools

| Tool | Parameters | Behavior | Returns | Errors |
|------|-----------|----------|---------|--------|
| `create_payment_intent` | `amount` (required, integer), `currency` (required, enum), `customer_id` (optional), `capture_method` (optional, `automatic`/`manual`, default `automatic`), `description` (optional), `statement_descriptor` (optional), `statement_descriptor_suffix` (optional), `metadata` (optional), `receipt_email` (optional), `shipping` (optional), `setup_future_usage` (optional) | Creates a new PaymentIntent in `requires_payment_method` status. Validates amount ≥ minimum, ≤ maximum for currency. Generates `client_secret` for client-side use. | PaymentIntent object with status `requires_payment_method`. | `amount_too_small`, `amount_too_large`, `invalid_charge_amount`, `parameter_invalid_empty` (missing amount/currency). |
| `update_payment_intent` | `payment_intent_id` (required), plus any mutable fields (`amount`, `currency`, `description`, `statement_descriptor`, `statement_descriptor_suffix`, `metadata`, `receipt_email`, `shipping`, `setup_future_usage`) | Updates mutable fields. Cannot change amount if already confirmed. Cannot change fields if status is `succeeded`, `processing`, or `canceled`. | Updated PaymentIntent object. | `payment_intent_unexpected_state` if in wrong status, `resource_missing` if invalid ID. |
| `confirm_payment_intent` | `payment_intent_id` (required), `payment_method` (optional, string), `return_url` (optional) | Confirms the PaymentIntent. If `payment_method` is provided, attaches it first. Validates the payment method against the amount/currency. On success: if `capture_method=automatic`, status → `succeeded` (creates Charge); if `capture_method=manual`, status → `requires_capture` (creates uncaptured Charge). If 3DS needed, status → `requires_action`. On failure, status → `requires_payment_method` with `last_payment_error` set. | PaymentIntent object with updated status. | `payment_intent_unexpected_state` if not in confirmable state, `payment_intent_authentication_failure` if auth fails, `card_declined` with `decline_code` for declines, `incorrect_cvc`, `expired_card`, `insufficient_funds`, `processing_error`. |
| `capture_payment_intent` | `payment_intent_id` (required), `amount_to_capture` (optional, integer — partial capture) | Captures funds from an authorized but uncaptured PaymentIntent. Status must be `requires_capture`. Sets `amount_captured` on the associated Charge. Partial captures are allowed (reduces `amount_capturable`). | PaymentIntent with status → `succeeded`. | `payment_intent_unexpected_state` if not in `requires_capture`, `charge_expired_for_capture` if authorization expired (>7 days), `amount_too_large` if amount_to_capture > amount_capturable. |
| `retrieve_payment_intent` | `payment_intent_id` (required) | Fetches a single PaymentIntent by ID. | PaymentIntent object. | `resource_missing` if not found. |
| `list_payment_intents` | `customer_id` (optional), `limit` (optional, default 10, max 100), `starting_after` (optional), `ending_before` (optional) | Lists PaymentIntents, optionally filtered by customer. | `{data: [PaymentIntent...], has_more: boolean}` | — |
| `cancel_payment_intent` | `payment_intent_id` (required), `cancellation_reason` (optional, enum: `duplicate`, `fraudulent`, `requested_by_customer`, `abandoned`) | Cancels a PaymentIntent. Can only be canceled from `requires_payment_method`, `requires_confirmation`, or `requires_action` states. Cannot be canceled if in `processing`, `succeeded`, or `requires_capture` (unless `capture_method=manual` — some networks allow cancellation of uncaptured intents). Irreversible. | PaymentIntent with status → `canceled`. | `payment_intent_unexpected_state` if in non-cancelable state. |

### Refund Tools

| Tool | Parameters | Behavior | Returns | Errors |
|------|-----------|----------|---------|--------|
| `create_refund` | `charge_id` (mutually exclusive with `payment_intent_id`), `payment_intent_id` (mutually exclusive with `charge_id`), `amount` (optional, integer — partial refund), `reason` (optional, enum: `duplicate`, `fraudulent`, `requested_by_customer`), `metadata` (optional) | Creates a refund against a charge or PaymentIntent. If no amount specified, refunds the full remaining amount. If `amount` < remaining, creates a partial refund. Multiple partial refunds allowed until fully refunded. `fraudulent` reason adds card/email to block lists. | Refund object with status `pending` (transitions to `succeeded` or `failed`). | `charge_already_refunded` if charge is fully refunded, `charge_disputed` if charge is disputed (use dispute flow instead), `refund_disputed_payment` if disputed, `amount_too_large` if amount > remaining unrefunded, `resource_missing` if charge/PI not found. |
| `update_refund` | `refund_id` (required), `metadata` (optional) | Updates metadata on a pending or existing refund. | Updated Refund object. | `resource_missing` if not found. |
| `retrieve_refund` | `refund_id` (required) | Fetches a single refund. | Refund object. | `resource_missing` if not found. |
| `list_refunds` | `charge_id` (optional), `payment_intent_id` (optional), `limit` (optional), `starting_after` (optional), `ending_before` (optional) | Lists refunds, optionally filtered by charge or PaymentIntent. | `{data: [Refund...], has_more: boolean}` | — |
| `cancel_refund` | `refund_id` (required) | Cancels a refund that is still in `pending` status. Cannot cancel a refund that has already reached `succeeded` or `failed`. | Refund with status → `canceled`. | `status_transition_invalid` if not in pending state. |

### Dispute Tools

| Tool | Parameters | Behavior | Returns | Errors |
|------|-----------|----------|---------|--------|
| `retrieve_dispute` | `dispute_id` (required) | Fetches a single dispute. | Dispute object with `evidence_details` showing due_by date and submission count. | `resource_missing` if not found. |
| `update_dispute` | `dispute_id` (required), `evidence` (optional, dict with >25 subfields), `metadata` (optional), `submit` (optional, boolean, default false) | Updates evidence on a dispute. If `submit=true`, immediately submits evidence to the bank for review. If `submit=false`, evidence is staged (visible in API/dashboard but not yet submitted). Key evidence fields: `product_description`, `customer_signature`, `receipt`, `shipping_documentation`, `shipping_tracking_number`, `customer_communication`, `refund_policy`, `cancellation_policy`, `uncategorized_text`, etc. Maximum 150,000 characters total across all evidence fields. | Updated Dispute object. If submitted, status transitions from `needs_response` to `under_review`. | `resource_missing` if not found, `status_transition_invalid` if dispute isn't in `needs_response` state (e.g., already decided). |
| `list_disputes` | `charge_id` (optional), `payment_intent_id` (optional), `limit` (optional), `starting_after` (optional), `ending_before` (optional) | Lists disputes, optionally filtered. | `{data: [Dispute...], has_more: boolean}` | — |
| `close_dispute` | `dispute_id` (required) | Accepts the dispute (merchant concedes). Status changes from `needs_response` to `lost`. No evidence is submitted; the merchant accepts the loss of funds and dispute fee. | Dispute with status → `lost`. | `status_transition_invalid` if dispute is not in `needs_response` state. |

### Balance & Ledger Tools

| Tool | Parameters | Behavior | Returns | Errors |
|------|-----------|----------|---------|--------|
| `retrieve_balance` | None | Returns the current account balance, including `available` (funds ready for payout) and `pending` (funds not yet available) amounts per currency. | `{object: "balance", available: [{amount, currency}], pending: [{amount, currency}]}` | — |
| `list_balance_transactions` | `type` (optional, filter by transaction type), `payout_id` (optional), `currency` (optional), `limit` (optional), `starting_after` (optional), `ending_before` (optional) | Lists balance transactions (ledger entries). Each entry records the financial impact of a charge, refund, dispute, fee, or payout. | `{data: [BalanceTransaction...], has_more: boolean}` | — |
| `retrieve_balance_transaction` | `balance_transaction_id` (required) | Fetches a single balance transaction. | BalanceTransaction object. | `resource_missing` if not found. |

### Review/Fraud Tools

| Tool | Parameters | Behavior | Returns | Errors |
|------|-----------|----------|---------|--------|
| `list_reviews` | `limit` (optional, default 10, max 100), `starting_after` (optional), `ending_before` (optional) | Lists all open reviews (payments flagged for manual review due to elevated risk). Only returns reviews with `open=true`. | `{data: [Review...], has_more: boolean}` | — |
| `retrieve_review` | `review_id` (required) | Fetches a single review. | Review object with details about the flagged payment. | `resource_missing` if not found. |
| `approve_review` | `review_id` (required) | Approves the review, closing it and removing it from the open list. The associated charge proceeds normally (funds are not blocked). Sets `open=false` and `closed_reason=approved`. | Approved Review object. | `status_transition_invalid` if review is already closed. |

---

## 7. Complexity Design

### 7.1 Resource Lifecycles & State Machines

**PaymentIntent State Machine:**

```
                    ┌──────────────────────────────────────┐
                    │                                      │
                    ▼                                      │
        ┌──────────────────────┐                           │
        │ requires_payment_    │── confirm() ──┐           │
        │ method               │               │           │
        └──────────────────────┘               │           │
                │    ▲                          ▼           │
        update()│    │                  ┌────────────────┐ │
                ▼    │                  │ requires_      │ │
        ┌──────────────────────┐        │ confirmation   │ │
        │ (updated, stays in   │        └───────┬────────┘ │
        │ same state)          │                │          │
        └──────────────────────┘        confirm()│          │
                                                ▼          │
                                       ┌────────────────┐  │
                                       │ requires_action│──┘
                                       └───────┬────────┘  │
                                       3DS auth OK│        │
                                                ▼          │
                                       ┌────────────────┐  │
                                       │ processing     │──┘
                                       └───────┬────────┘     (async methods only)
                                               │
                                  ┌────────────┼────────────┐
                                  │            │            │
                                  ▼            ▼            ▼
                          ┌───────────┐ ┌───────────┐ ┌───────────┐
                          │ succeeded │ │ requires_ │ │ canceled  │
                          │           │ │ capture   │ │           │
                          └───────────┘ └─────┬─────┘ └───────────┘
                                              │
                                      capture()│ (within 7 days)
                                              ▼
                                      ┌───────────┐
                                      │ succeeded │
                                      └───────────┘
```

**Dispute State Machine:**

```
warning_needs_response → warning_under_review → warning_closed
         │                                               
         ▼ (escalated)                                  
needs_response ──(submit evidence)──→ under_review ──→ won
         │                                      └──→ lost
         │                                         
         └──(close_dispute)──→ lost                
```

### 7.2 Rules (Condition → Outcome Policies)

**R1: Capture window expiration.** A PaymentIntent in `requires_capture` status must be captured within 7 days (simulated as a configurable duration, or by the environment automatically transitioning expired intents). After expiration, `capture_payment_intent` fails with `charge_expired_for_capture`. The associated uncaptured charge is automatically voided.

**R2: Refund limits.** A charge can be refunded multiple times only until `amount_refunded == amount_captured`. Attempting to refund beyond this fails with `charge_already_refunded`. If `reason=fraudulent`, the system adds the card fingerprint and email to an internal block list; subsequent payment attempts from the same card fingerprint are automatically rejected with `card_declined`.

**R3: Dispute blocks refund.** A disputed charge cannot be refunded through the normal refund flow. Attempting to do so returns `charge_disputed`. The merchant must resolve the dispute (win/lose/close) before the charge can be refunded.

**R4: Risk-level auto-actions.** Every charge receives a `risk_level`:
- `highest` (score ≥ 80): PaymentIntent confirmation fails immediately with status `requires_payment_method` and `last_payment_error.type=card_error`, `last_payment_error.code=card_declined`, `last_payment_error.decline_code=do_not_honor`. No Charge is created.
- `elevated` (score 40–79): Confirmation succeeds, but a `Review` object is automatically created with `open=true`. The charge's funds are held in a pending/unavailable state until the review is approved via `approve_review`. If not approved within 48 hours (simulated), the charge is automatically reversed.
- `normal` (score 0–39): Confirmation proceeds normally.

**R5: Currency minimum amount.** The `amount` must be ≥ the currency's minimum (e.g., $0.50 USD = 50 in smallest unit for USD). Smaller amounts fail with `amount_too_small`.

**R6: Statement descriptor constraints.** `statement_descriptor` and `statement_descriptor_suffix` combined must be ≤ 22 characters. Cannot contain `<`, `>`, `'`, `"`, `*`. Cannot be purely numeric. Violations return `parameter_invalid_string`.

**R7: Duplicate PaymentIntent prevention.** If a PaymentIntent is created with identical `amount` + `currency` + `customer_id` within the same session context (tracked by metadata key), the system returns the existing PaymentIntent rather than creating a duplicate (idempotency by metadata convention).

### 7.3 Dependencies (Cross-Entity Checks)

**D1: Charge requires PaymentIntent (or legacy direct-creation path).** A Charge cannot exist without a parent PaymentIntent. When `confirm_payment_intent` succeeds, it auto-creates a Charge. The Charge inherits metadata from the PaymentIntent at creation time — subsequent PaymentIntent metadata updates do not propagate.

**D2: Refund requires Charge.** `create_refund` must reference either a `charge_id` or `payment_intent_id`. If referencing a PaymentIntent, the system resolves the most recent successful Charge on that intent. If the PaymentIntent has no successful Charge, the call fails with `resource_missing`.

**D3: Capture requires authorized-but-uncaptured PaymentIntent.** `capture_payment_intent` checks that the PaymentIntent has status `requires_capture`. Also checks that the associated Charge has `captured=false` and that the authorization period has not expired.

**D4: Dispute requires Charge.** A Dispute is created by the system (not the merchant) when a cardholder initiates a chargeback through their bank. The Dispute references the `charge_id`. The system auto-creates the Dispute and debits the merchant's available balance.

**D5: Dispute evidence deadline.** `update_dispute` with `submit=true` checks `evidence_details.due_by`. If the current time exceeds `due_by`, the evidence submission is rejected and the dispute status automatically advances to `lost` (past due).

**D6: Review approval unblocks funds.** When a Review is created (for elevated-risk charges), the associated charge's funds remain pending. `approve_review` transitions the charge's balance transaction from `pending` to `available`.

**D7: Fraudulent refund triggers block list.** Creating a refund with `reason=fraudulent` checks the charge's payment method details. The card fingerprint and customer email (if present) are added to the system's block lists. Subsequent PaymentIntent confirmations using a blocked card fingerprint fail with `card_declined` (decline_code: `do_not_honor`).

### 7.4 Constraints (Field-Level or Structural Limits)

**C1: Maximum amount digits.** The `amount` field on PaymentIntent and Charge supports up to 8 digits for most currencies (99,999,999 in smallest unit = $999,999.99). For JPY and other zero-decimal currencies, the maximum is still 8 digits (99,999,999 JPY). Charges exceeding this fail with `amount_too_large`.

**C2: Zero-decimal currency handling.** For currencies where `zero_decimal=true` (JPY, KRW, etc.), the amount is the actual value (e.g., 500 = 500 yen, not 5.00 yen). The system must distinguish zero-decimal from two-decimal currencies when validating amounts.

**C3: Partial capture cannot exceed authorized amount.** The `amount_to_capture` parameter in `capture_payment_intent` must be ≤ the PaymentIntent's `amount_capturable` field. After a partial capture, `amount_capturable` is reduced. The sum of all partial captures cannot exceed the original authorized amount.

**C4: Maximum metadata size.** Each metadata key is max 40 characters, each value max 500 characters. Maximum 20 key-value pairs per object. Total metadata size for a single object must not exceed 10,000 characters.

**C5: Pagination limits.** All `list_*` tools return a maximum of 100 items per page (default 10). Uses cursor-based pagination with `starting_after` and `ending_before` — page numbers are not supported.

**C6: Concurrent modification protection.** Updates to PaymentIntent, Charge, Refund, and Dispute use optimistic concurrency. The system checks that the object's timestamp hasn't changed since the last retrieval (simulated via version tracking). If a concurrent modification is detected, the update fails and the caller must re-retrieve the object.

**C7: Refund reason constraints.** The `reason` field on `create_refund` accepts only three merchant-specified values: `duplicate`, `fraudulent`, `requested_by_customer`. Other values (`expired_uncaptured_charge`) are set by the system only.

**C8: Balance sufficiency for refunds (Connect-style).** When creating a refund, the system checks that the merchant's available balance (in the charge's currency) is sufficient to cover the refund amount. If the balance is insufficient (can happen if funds have been paid out), the refund still succeeds but creates a negative balance tracked as a receivable.

---

## 8. Reference Data

### 8.1 Risk Scoring Lookup Table (Fraud Detection)

| Card Fingerprint Prefix | Brand | Country | Default Risk Score | Risk Level | Notes |
|------------------------|-------|---------|-------------------|------------|-------|
| `mToisGZ01V71BCos` | visa | US | 23 | normal | Standard US card |
| `abc123def456` | visa | US | 92 | highest | Known fraudulent pattern |
| `def789ghi012` | mastercard | US | 68 | elevated | High-risk pattern (rapid transactions) |
| `xyz987abc654` | visa | NG | 85 | highest | High-risk geography + velocity |
| `qwerty123456` | mastercard | GB | 15 | normal | Standard UK card |
| `asdfgh789012` | amex | US | 45 | elevated | First-time customer, large amount |
| `zxcvbn345678` | discover | US | 10 | normal | Established customer, low amount |
| `poiuyt098765` | visa | RU | 78 | elevated | Geopolitical risk region |
| `lkjhgf456789` | mastercard | BR | 55 | elevated | Cross-border transaction |
| `mnbvcx321654` | visa | JP | 12 | normal | Standard Japanese card |
| `qazwsx654321` | visa | US | 95 | highest | Multiple prior chargebacks |
| `edcrfv789123` | mastercard | DE | 20 | normal | Standard EU card |
| `tgbyhn987654` | amex | CA | 35 | normal | Standard Canadian card |
| `ujmik,321098` | visa | CN | 72 | elevated | High-risk geography |
| `wsxzaq654789` | discover | US | 8 | normal | Corporate card, established pattern |

### 8.2 Supported Currencies (Subset for Testing)

| Currency Code | Name | Zero Decimal | Minimum Amount (in smallest unit) |
|--------------|------|-------------|----------------------------------|
| `usd` | US Dollar | false | 50 |
| `eur` | Euro | false | 50 |
| `gbp` | British Pound | false | 30 |
| `jpy` | Japanese Yen | true | 50 |
| `cad` | Canadian Dollar | false | 50 |
| `aud` | Australian Dollar | false | 50 |
| `brl` | Brazilian Real | false | 50 |
| `chf` | Swiss Franc | false | 50 |
| `cny` | Chinese Yuan | false | 50 |
| `dkk` | Danish Krone | false | 250 |
| `hkd` | Hong Kong Dollar | false | 400 |
| `inr` | Indian Rupee | false | 50 |
| `krw` | South Korean Won | true | 50 |
| `mxn` | Mexican Peso | false | 1000 |
| `nok` | Norwegian Krone | false | 300 |
| `nzd` | New Zealand Dollar | false | 50 |
| `sek` | Swedish Krona | false | 300 |
| `sgd` | Singapore Dollar | false | 50 |
| `thb` | Thai Baht | false | 1000 |
| `zar` | South African Rand | false | 50 |

### 8.3 Dispute Reasons Table

| Reason Code | Description | Suggested Evidence |
|-------------|-------------|-------------------|
| `bank_cannot_process` | Bank could not process the transaction | Transaction record, bank confirmation |
| `check_returned` | Check was returned unpaid | Check image, bank notice |
| `credit_not_processed` | Customer didn't receive credit/refund | Refund transaction record |
| `customer_initiated` | Customer filed a dispute | Customer communication records |
| `debit_not_authorized` | Customer claims no authorization | Signed authorization, IP logs |
| `duplicate` | Customer was charged twice | Proof of only one charge |
| `fraudulent` | Card was used without permission | CVV confirmation, AVS match, 3DS data |
| `general` | General dispute | Receipt, shipping confirmation, proof of delivery |
| `incorrect_account_details` | Wrong account charged | Account records, customer verification |
| `insufficient_funds` | Insufficient funds (pre-approval issue) | Authorization record |
| `product_not_received` | Customer didn't receive goods | Tracking number, delivery confirmation |
| `product_unacceptable` | Goods were damaged/not as described | Product description, return policy, refund offer |
| `subscription_canceled` | Subscription was not properly canceled | Cancellation record, refund offer |
| `unrecognized` | Customer doesn't recognize charge | Receipt, transaction details, customer contact |

### 8.4 Card Test Fingerprints (Simulated)

| Brand | Last4 | Expiry | CVC Check | ZIP Check | Behavior |
|-------|-------|--------|-----------|-----------|----------|
| visa | 4242 | 12/25 | pass | pass | Standard success |
| visa | 4000 | 12/25 | pass | pass | Always risk_level=highest (blocked) |
| visa | 4100 | 12/25 | pass | pass | Always risk_level=elevated (requires review) |
| mastercard | 5555 | 12/25 | pass | pass | Standard success |
| mastercard | 5100 | 12/25 | fail | pass | CVC check fails |
| amex | 3782 | 12/25 | pass | pass | Standard success |
| visa | 4005 | 12/25 | pass | pass | Charge succeeds, always disputed after 2 minutes (system creates dispute) |
| discover | 6011 | 12/25 | pass | fail | ZIP check fails |
| visa | 4001 | 01/20 | pass | pass | Expired card |
| mastercard | 5105 | 12/25 | pass | pass | Insufficient funds (decline) |

---

## 9. Sources

| URL | Contribution |
|-----|-------------|
| `https://docs.stripe.com/api/charges/object` | Charge entity fields, deprecated Charges API, create/update/retrieve endpoints, status values, outcome/risk attributes |
| `https://docs.stripe.com/api/refunds` | Refund entity fields, create/update/retrieve/cancel endpoints, partial refund rules, reason enum, status transitions |
| `https://docs.stripe.com/api/disputes/object` | Dispute entity fields, status enum, evidence fields (25+ subfields), update/retrieve endpoints, reason enum |
| `https://docs.stripe.com/disputes/how-disputes-work` | Full dispute lifecycle — pre-dispute (EFW, inquiry), formal dispute, evidence submission timeline (7-21 days), resolution, fees, partial amounts |
| `https://docs.stripe.com/payments/paymentintents/lifecycle` | PaymentIntent state machine (7 states), transitions between states, confirm/capture/cancel behavior, 3DS/requires_action handling |
| `https://docs.stripe.com/payments/payment-intents` | PaymentIntents API overview, create/confirm flow, client_secret, setup_future_usage, statement_descriptor rules, metadata behavior |
| `https://docs.stripe.com/api/payment_intents/capture` | Capture behavior for manual capture method, partial capture, multi-capture, authorization expiry (7 days) |
| `https://docs.stripe.com/api/customers/object` | Customer entity fields, create/update/retrieve/delete endpoints, address/shipping structures |
| `https://docs.stripe.com/api/balance_transactions/object` | BalanceTransaction entity types (charge, refund, payment, dispute, etc.), status (available/pending), fee_details structure |
| `https://docs.stripe.com/radar/risk-evaluation` | Fraud detection — risk scores (0-100), risk levels (normal/elevated/highest), built-in rules, outcome object fields |
| `https://docs.stripe.com/radar/reviews` | Review queue — open reviews, approve/reject flow, Review object fields |
| `https://docs.stripe.com/api/radar/reviews/object` | Review entity fields (open, reason, closed_reason, billing_zip, ip_address), retrieve/list/approve endpoints |
| `https://docs.stripe.com/error-codes` | Comprehensive list of all API error codes (200+), card decline codes, type/decline_code structure |
| `https://docs.stripe.com/declines/codes` | Card decline codes — insufficient_funds, expired_card, incorrect_cvc, stolen_card, etc. |
| `https://docs.stripe.com/currencies` | Supported currencies (135+), zero-decimal vs two-decimal distinction, minimum amounts per currency, maximum charge amounts |