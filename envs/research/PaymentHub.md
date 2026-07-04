## 1. Existing-Environment Analysis

This is the first environment to be generated — there are no existing environments. The domain landscape is wide open. Given the available domains (`finance`, `general`, `resource`, `social_media`, `academic`, `legal`, `health`, `business`, `security`, `ip`, `code`, `energy`, `environment`, `agriculture`, `travel`, `film`, `gaming`), the **finance** domain is a strong candidate for a first environment because payment processing is a foundational capability — almost every system that handles money can be built on top of it.

## 2. Proposed Research Directions

### Direction A: PaymentHub (Stripe‑inspired Payment Processing)
A full payment-intent lifecycle environment based on Stripe's API. Covers customers, payment methods, payment intents, charges, refunds, disputes, and balance transactions. Rich state machine with 7+ statuses, manual/automatic capture, partial refunds, dispute evidence workflows, and fraud prevention rules.

### Direction B: Plaid‑style Banking & Transactions
A financial-account linking environment. Focuses on linking bank accounts, fetching transactions, checking balances, and handling authentication flows (OAuth, micro-deposits). Less state-machine richness than PaymentHub, more about data retrieval.

### Direction C: Amadeus‑style Flight Booking
A travel booking system with flight search, fare pricing, booking creation, ticketing, and cancellation. Stateful booking lifecycle. However, this is more narrow in scope compared to a general payment system.

### Chosen Direction: **PaymentHub** (Domain: `finance`)

**Why**: Payment processing is the most foundational finance environment. It exposes:
- A **rich state machine** (PaymentIntent with 7 statuses and complex valid transitions)
- **Cross-entity dependencies** (PaymentIntent → Customer → PaymentMethod → Charge → Refund → Dispute)
- **Realistic constraints** (minimum amounts, currency rules, partial captures, confirmation limits)
- **Complex error handling** (card declines with specific codes, fraud scoring, 3DS authentication)
- **Multiple lifecycle paths** (automatic vs manual capture, full vs partial refunds, dispute evidence submission)

This gives the environment high replay value — an agent must navigate many branching scenarios.

## 3. Overview

**PaymentHub** models a payment-processing API inspired by Stripe's Payment Intents API. A merchant can register customers, attach payment methods, create payment intents that track a payment from inception to completion (or failure), capture or refund funds, handle disputes, and inspect balance impact.

### Core Resources and Relationships

```
Customer (1) ──has_many──> PaymentMethod
Customer (1) ──has_many──> PaymentIntent
PaymentMethod (1) ──used_by──> PaymentIntent (at confirmation time)
PaymentIntent (1) ──creates──> Charge (on success/manual-capture)
Charge (1) ──has_many──> Refund
Charge (1) ──has_one──> Dispute (if cardholder contests)
Charge / Refund / Dispute ──creates──> BalanceTransaction
```

### Lifecycle Summary

```
PaymentIntent Status Flow:

                    ┌──────────────────────────────────────────────┐
                    │                                              │
                    ▼                                              │
requires_payment_method ──> requires_confirmation ──> requires_action
                    │                                  │           │
                    │                                  ▼           ▼
                    │                              processing  (succeeded│requires_capture)
                    │                                  │               
                    └──────────────────────────────────┘               
                                                                      
Any of {requires_payment_method, requires_capture, requires_confirmation, requires_action} ──> canceled
processing ──> succeeded  (async payment methods) / canceled (if cancellation window allows)
requires_capture ──> succeeded  (on capture)
```

## 4. Research Findings

**Source**: Stripe API Reference (docs.stripe.com/api)

### Entities & Their Fields

**Customer**
- `id` (string): Unique identifier, prefixed `cus_`
- `name` (string, nullable, max 256 chars): Full name or business name
- `email` (string, nullable, max 512 chars): Email address
- `phone` (string, nullable, max 20 chars): Phone number
- `description` (string, nullable): Arbitrary string
- `address` (object, nullable): Street, city, state, postal_code, country
- `shipping` (object, nullable): Same address shape
- `metadata` (map string→string): Key-value store
- `balance` (integer): Account balance in smallest currency unit (can be negative)
- `currency` (string, nullable): Default currency
- `created` (timestamp): Creation time
- `delinquent` (boolean): Whether customer has unpaid invoices
- `default_source` (string, nullable, expandable): Default payment source

**PaymentMethod**
- `id` (string): Unique identifier, prefixed `pm_`
- `type` (enum): `card`, `us_bank_account`, `sepa_debit`, etc. (50+ types)
- `billing_details` (object): name, email, phone, address
- `card` (object, nullable): brand, last4, exp_month, exp_year, fingerprint, country, funding
- `us_bank_account` (object, nullable): account_holder_type, account_type, bank_name, last4, routing_number
- `customer` (string, nullable, expandable): Customer this PM is attached to
- `metadata` (map string→string)
- `created` (timestamp)
- `allow_redisplay` (enum): `unspecified`, `always`, `limited`, `never`

**PaymentIntent**
- `id` (string): Unique identifier, prefixed `pi_`
- `amount` (integer): Amount in smallest currency unit (e.g., 1000 = $10.00). Min $0.50 USD equivalent. Max 8 digits (99,999,999).
- `amount_capturable` (integer): Remaining amount that can be captured
- `amount_received` (integer): Amount already captured
- `currency` (enum): Three-letter ISO code (lowercase), e.g., `usd`, `eur`, `jpy`
- `customer` (string, nullable, expandable): Customer ID
- `payment_method` (string, nullable, expandable): Payment method used
- `status` (enum): `requires_payment_method`, `requires_confirmation`, `requires_action`, `processing`, `requires_capture`, `succeeded`, `canceled`
- `capture_method` (enum): `automatic` (default) or `manual`
- `confirmation_method` (enum): `automatic` (default) or `manual`
- `client_secret` (string, nullable): Used for client-side confirmation
- `description` (string, nullable)
- `receipt_email` (string, nullable)
- `statement_descriptor` (string, nullable, max 22 chars)
- `statement_descriptor_suffix` (string, nullable, max 22 chars)
- `setup_future_usage` (enum, nullable): `on_session`, `off_session`
- `shipping` (object, nullable)
- `metadata` (map string→string)
- `last_payment_error` (object, nullable): Contains error details if last confirmation failed
- `latest_charge` (string, nullable, expandable): ID of the Charge object created
- `next_action` (object, nullable): Type and details of next required action (e.g., redirect_to_url)
- `cancellation_reason` (string, nullable): `duplicate`, `fraudulent`, `requested_by_customer`, `abandoned`
- `canceled_at` (timestamp, nullable)
- `created` (timestamp)

**Charge** (legacy, created by PaymentIntent)
- `id` (string): Unique identifier, prefixed `ch_`
- `amount` (integer): Amount charged
- `amount_captured` (integer): Amount captured
- `amount_refunded` (integer): Amount refunded
- `currency` (enum)
- `customer` (string, nullable, expandable)
- `payment_intent` (string, nullable, expandable)
- `payment_method` (string, nullable)
- `status` (enum): `succeeded`, `pending`, `failed`
- `captured` (boolean)
- `refunded` (boolean): True only if fully refunded
- `disputed` (boolean)
- `description` (string, nullable)
- `receipt_email` (string, nullable)
- `receipt_url` (string, nullable)
- `failure_code` (string, nullable)
- `failure_message` (string, nullable)
- `outcome` (object): network_status, reason, risk_level, risk_score, seller_message, type
- `payment_method_details` (object): card brand, last4, etc.
- `metadata` (map string→string)
- `created` (timestamp)

**Refund**
- `id` (string): Unique identifier, prefixed `re_`
- `amount` (integer): Amount refunded
- `charge` (string, expandable): Charge this refund belongs to
- `payment_intent` (string, nullable, expandable)
- `currency` (enum)
- `status` (string): `pending`, `requires_action`, `succeeded`, `failed`, `canceled`
- `reason` (string, nullable): `duplicate`, `fraudulent`, `requested_by_customer`
- `failure_reason` (string, nullable): `expired_or_canceled_card`, `lost_or_stolen_card`, etc.
- `metadata` (map string→string)
- `created` (timestamp)

**Dispute**
- `id` (string): Unique identifier, prefixed `du_`
- `amount` (integer): Disputed amount
- `charge` (string, expandable)
- `payment_intent` (string, nullable, expandable)
- `currency` (enum)
- `reason` (string): `fraudulent`, `product_not_received`, `product_unacceptable`, `duplicate`, `unrecognized`, `general`, etc.
- `status` (enum): `warning_needs_response`, `warning_under_review`, `warning_closed`, `needs_response`, `under_review`, `won`, `lost`, `prevented`
- `evidence` (object): Fields for evidence submission (product_description, customer_name, customer_email, billing_address, shipping_address, shipping_tracking_number, receipt, etc.)
- `evidence_details` (object): `due_by` (timestamp), `has_evidence` (boolean), `past_due` (boolean), `submission_count` (int)
- `is_charge_refundable` (boolean)
- `metadata` (map string→string)
- `created` (timestamp)

**BalanceTransaction**
- `id` (string): Unique identifier, prefixed `txn_`
- `amount` (integer): Gross amount (positive = funds charged, negative = funds sent out)
- `currency` (enum)
- `net` (integer): Net impact (amount - fee)
- `fee` (integer): Fees paid
- `fee_details` (array of objects): Breakdown of fees
- `type` (enum): `charge`, `refund`, `payment`, `payment_refund`, `payout`, `stripe_fee`, `adjustment`, etc.
- `status` (string): `available` or `pending`
- `source` (string, nullable, expandable): ID of the source object
- `description` (string, nullable)
- `created` (timestamp)

### Key Rules from Stripe API

1. **Minimum charge amount**: $0.50 USD equivalent in the charge currency.
2. **Statement descriptor limit**: Max 22 characters.
3. **Confirmation limit**: There is a variable upper limit on how many times a PaymentIntent can be confirmed. After that, it transitions to `canceled`.
4. **Automatic expiry**: Uncaptured PaymentIntents are canceled after 7 days by default.
5. **Partial capture**: `amount_to_capture` can be less than `amount_capturable`. Can capture multiple times until full amount is captured.
6. **Partial refund**: Can refund a charge multiple times until the entire charge is refunded.
7. **Full refund = charge.refunded = true**. Only partial refunds keep charge.refunded = false.
8. **Dispute evidence**: Combined character count of all evidence fields limited to 150,000.
9. **Customer email max length**: 512 characters. Name max length: 256 characters. Phone max length: 20 characters.
10. **Zero-decimal currencies**: JPY, KRW, etc. — amounts are not multiplied by 100.

### Test Scenarios (from Stripe test cards)

| Scenario | Card Number | Behavior |
|---|---|---|
| Success | 4242424242424242 | Payment succeeds |
| Generic decline | 4000000000000002 | card_declined / generic_decline |
| Insufficient funds | 4000000000009995 | card_declined / insufficient_funds |
| Lost card | 4000000000009987 | card_declined / lost_card |
| Stolen card | 4000000000009979 | card_declined / stolen_card |
| Expired card | 4000000000000069 | expired_card |
| Incorrect CVC | 4000000000000127 | incorrect_cvc |
| Processing error | 4000000000000119 | processing_error |
| Highest risk | 4000000000004954 | Risk level "highest" |
| Elevated risk | 4000000000009235 | Risk level "elevated" |
| Dispute (fraud) | 4000000000000259 | Charge succeeds, then disputed as fraud |
| Dispute (product not received) | 4000000000002685 | Charge succeeds, then disputed |
| Async refund (success) | 4000000000007726 | Refund starts as pending, then succeeded |
| Async refund (failure) | 4000000000005126 | Refund starts as succeeded, then failed |
| 3DS required | 4000002500003155 | Requires authentication |
| 3DS always | 4000002760003184 | Always requires authentication |

## 5. Entities

### Customer
- **Purpose**: Represents a buyer or account holder. Customers can own payment methods and payment intents.
- **Fields**:

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string (auto-generated, prefix `cus_`) | Unique, read-only | Auto | Unique identifier |
| name | string | nullable, max 256 chars | null | Full name or business name |
| email | string | nullable, max 512 chars, must contain @ | null | Email address |
| phone | string | nullable, max 20 chars | null | Phone number |
| description | string | nullable, max 500 chars | null | Arbitrary description |
| address_city | string | nullable, max 100 chars | null | Address city |
| address_country | string | nullable, ISO 2-letter code | null | Address country |
| address_line1 | string | nullable, max 200 chars | null | Address line 1 |
| address_line2 | string | nullable, max 200 chars | null | Address line 2 |
| address_postal_code | string | nullable, max 20 chars | null | Address postal code |
| address_state | string | nullable, max 100 chars | null | Address state |
| balance | integer | default 0 | 0 | Account balance in smallest currency unit |
| currency | string | nullable, ISO 4217 lowercase | null | Default currency |
| delinquent | boolean | default false | false | Whether customer has unpaid obligations |
| metadata | map(string→string) | max 50 keys, each key/value max 500 chars | {} | Custom key-value data |
| created | timestamp (auto) | Read-only | Auto | Creation timestamp |

### PaymentMethod
- **Purpose**: Represents a saved payment instrument (card, bank account). Can be attached to a Customer.
- **Fields**:

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string (auto-generated, prefix `pm_`) | Unique, read-only | Auto | Unique identifier |
| type | enum | One of: `card`, `us_bank_account` | Required | Type of payment method |
| customer_id | string | nullable, must reference existing Customer | null | Customer this PM is attached to |
| card_last4 | string | nullable, exactly 4 digits | null | Last 4 digits of card number |
| card_brand | string | nullable, one of: `visa`, `mastercard`, `amex`, `discover`, `jcb`, `diners`, `unionpay`, `unknown` | null | Card brand |
| card_exp_month | integer | nullable, 1-12 | null | Card expiration month |
| card_exp_year | integer | nullable, 2024-2034 | null | Card expiration year |
| card_fingerprint | string | nullable, auto | null | Unique card fingerprint |
| card_funding | string | nullable, one of: `credit`, `debit`, `prepaid`, `unknown` | null | Card funding type |
| card_country | string | nullable, ISO 2-letter code | null | Card issuing country |
| us_bank_account_last4 | string | nullable, exactly 4 digits | null | Last 4 digits of bank account |
| us_bank_account_routing | string | nullable, exactly 9 digits | null | Routing number |
| us_bank_account_holder_type | string | nullable, one of: `individual`, `company` | null | Bank account holder type |
| us_bank_account_type | string | nullable, one of: `checking`, `savings` | null | Bank account type |
| billing_details_name | string | nullable, max 256 chars | null | Name on the payment method |
| billing_details_email | string | nullable, max 512 chars | null | Email on the payment method |
| billing_details_phone | string | nullable, max 20 chars | null | Phone on the payment method |
| metadata | map(string→string) | max 50 keys | {} | Custom key-value data |
| created | timestamp (auto) | Read-only | Auto | Creation timestamp |

### PaymentIntent
- **Purpose**: The core object that tracks a payment from creation through confirmation, potential authentication, capture, and completion. Implements a state machine.
- **Fields**:

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string (auto-generated, prefix `pi_`) | Unique, read-only | Auto | Unique identifier |
| amount | integer | Min: amount equivalent to $0.50 USD. Max: 99,999,999 (8 digits). Must be > 0. | Required | Amount in smallest currency unit |
| amount_capturable | integer | Read-only, computed | 0 | Amount still available for capture |
| amount_received | integer | Read-only, computed | 0 | Amount already captured/received |
| currency | string | ISO 4217 lowercase, must be supported | Required | Three-letter currency code |
| customer_id | string | nullable | null | Customer this PI belongs to |
| payment_method_id | string | nullable, must reference an existing PM | null | Payment method used |
| status | enum | Read-only. One of: `requires_payment_method`, `requires_confirmation`, `requires_action`, `processing`, `requires_capture`, `succeeded`, `canceled` | `requires_payment_method` | Current status in the state machine |
| capture_method | enum | `automatic` or `manual` | `automatic` | How the payment should be captured |
| confirmation_method | enum | `automatic` or `manual` | `automatic` | How confirmation should be handled |
| description | string | nullable, max 500 chars | null | Arbitrary description |
| receipt_email | string | nullable, max 800 chars | null | Email to send receipt to |
| statement_descriptor | string | nullable, max 22 chars | null | Text on customer statement |
| statement_descriptor_suffix | string | nullable, max 22 chars | null | Suffix for card charges |
| setup_future_usage | string | nullable, one of: `on_session`, `off_session` | null | Indicates future payment intent |
| shipping_name | string | nullable | null | Shipping recipient name |
| shipping_address | object | nullable, same shape as address | null | Shipping address |
| shipping_carrier | string | nullable | null | Shipping carrier |
| shipping_tracking_number | string | nullable | null | Tracking number |
| metadata | map(string→string) | max 50 keys | {} | Custom key-value data |
| last_payment_error_code | string | nullable, read-only | null | Error code from last failed confirmation |
| last_payment_error_message | string | nullable, read-only | null | Error message from last failed confirmation |
| latest_charge_id | string | nullable, read-only | null | ID of the Charge created |
| cancellation_reason | string | nullable, one of: `duplicate`, `fraudulent`, `requested_by_customer`, `abandoned` | null | Reason for cancellation |
| canceled_at | timestamp | nullable, read-only | null | When the PI was canceled |
| created | timestamp (auto) | Read-only | Auto | Creation timestamp |

### Charge
- **Purpose**: Represents a successful payment capture. Created when a PaymentIntent succeeds (if automatic capture) or when captured (if manual capture).
- **Fields**:

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string (auto-generated, prefix `ch_`) | Unique, read-only | Auto | Unique identifier |
| amount | integer | Read-only | - | Amount charged |
| amount_captured | integer | Read-only, ≤ amount | - | Amount successfully captured |
| amount_refunded | integer | Read-only, ≤ amount_captured | 0 | Amount refunded so far |
| currency | string | Read-only | - | Currency |
| customer_id | string | nullable, read-only | null | Customer charged |
| payment_intent_id | string | Read-only | - | Parent PaymentIntent ID |
| payment_method_id | string | nullable, read-only | null | Payment method used |
| status | enum | Read-only: `succeeded`, `pending`, `failed` | - | Status of the charge |
| captured | boolean | Read-only | true (auto capture), false (manual) | Whether the charge was captured |
| refunded | boolean | Read-only | false | True if fully refunded |
| disputed | boolean | Read-only | false | Whether this charge is disputed |
| description | string | nullable, max 500 chars | null | Description |
| receipt_email | string | nullable | null | Email for receipt |
| receipt_url | string | nullable, read-only, auto | null | URL to view receipt |
| failure_code | string | nullable, read-only | null | Failure code if failed |
| failure_message | string | nullable, read-only | null | Failure message if failed |
| outcome_network_status | string | nullable, read-only | null | Network status from card network |
| outcome_risk_level | string | nullable: `normal`, `elevated`, `highest` | null | Risk assessment level |
| outcome_risk_score | integer | 0-100, read-only | null | Risk score |
| billing_details_name | string | nullable | null | Billing name |
| billing_details_email | string | nullable | null | Billing email |
| payment_method_details_brand | string | nullable, read-only | null | Card brand used |
| payment_method_details_last4 | string | nullable, read-only | null | Last 4 digits of card |
| metadata | map(string→string) | max 50 keys | {} | Custom key-value data |
| created | timestamp (auto) | Read-only | Auto | Creation timestamp |

### Refund
- **Purpose**: Represents returning funds to the customer. Can be partial or full.
- **Fields**:

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string (auto-generated, prefix `re_`) | Unique, read-only | Auto | Unique identifier |
| amount | integer | Must be > 0, ≤ remaining unrefunded amount on charge | Required | Amount to refund |
| charge_id | string | Must reference an existing Charge | Required | Charge being refunded |
| payment_intent_id | string | nullable, read-only | null | PaymentIntent being refunded |
| currency | string | Read-only | - | Currency |
| status | enum | Read-only: `pending`, `succeeded`, `failed`, `canceled` | `pending` | Current status |
| reason | string | nullable, one of: `duplicate`, `fraudulent`, `requested_by_customer` | null | Reason for refund |
| failure_reason | string | nullable, read-only | null | Why the refund failed |
| metadata | map(string→string) | max 50 keys | {} | Custom key-value data |
| created | timestamp (auto) | Read-only | Auto | Creation timestamp |

### Dispute
- **Purpose**: Represents a cardholder's challenge to a charge. Requires evidence submission to resolve.
- **Fields**:

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string (auto-generated, prefix `du_`) | Unique, read-only | Auto | Unique identifier |
| amount | integer | Read-only | - | Disputed amount |
| charge_id | string | Read-only, expandable | - | Charge being disputed |
| payment_intent_id | string | nullable, read-only | null | PaymentIntent being disputed |
| currency | string | Read-only | - | Currency |
| reason | string | Read-only: `fraudulent`, `product_not_received`, `product_unacceptable`, `duplicate`, `unrecognized`, `general`, `bank_cannot_process`, `insufficient_funds`, etc. | - | Reason given by cardholder |
| status | enum | Read-only: `warning_needs_response`, `warning_under_review`, `warning_closed`, `needs_response`, `under_review`, `won`, `lost`, `prevented` | `warning_needs_response` | Current status |
| evidence_product_description | string | nullable, part of evidence object | null | Description of product/service |
| evidence_customer_name | string | nullable | null | Customer name evidence |
| evidence_customer_email | string | nullable | null | Customer email evidence |
| evidence_billing_address | string | nullable | null | Billing address evidence |
| evidence_shipping_address | string | nullable | null | Shipping address evidence |
| evidence_shipping_tracking | string | nullable | null | Tracking number evidence |
| evidence_receipt | string | nullable | null | Receipt details |
| evidence_uncategorized_text | string | nullable, combined with all other evidence fields must not exceed 150,000 chars | null | Additional evidence text |
| evidence_details_due_by | timestamp | Read-only | Auto | Deadline to submit evidence |
| evidence_details_has_evidence | boolean | Read-only | false | Whether evidence has been submitted |
| evidence_details_past_due | boolean | Read-only | false | Whether the due date has passed |
| evidence_details_submission_count | integer | Read-only, max 10 | 0 | Number of evidence submissions |
| metadata | map(string→string) | max 50 keys | {} | Custom key-value data |
| created | timestamp (auto) | Read-only | Auto | Creation timestamp |

### BalanceTransaction
- **Purpose**: Records every monetary impact on the merchant's balance. Automatically created when charges, refunds, or disputes occur.
- **Fields**:

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string (auto-generated, prefix `txn_`) | Unique, read-only | Auto | Unique identifier |
| amount | integer | Read-only | - | Gross amount (positive = incoming, negative = outgoing) |
| currency | string | Read-only | - | Currency |
| net | integer | Read-only | - | Net impact (amount - fee) |
| fee | integer | Read-only | 0 | Fees assessed |
| fee_details | array | Read-only | [] | Breakdown of fees |
| type | enum | Read-only: `charge`, `refund`, `payment_refund`, `stripe_fee`, `payment`, `payout`, `adjustment` | - | Transaction type |
| status | enum | Read-only: `available`, `pending` | `pending` | Whether funds are available |
| source_id | string | nullable, read-only | null | ID of the source object (charge/refund) |
| description | string | nullable, read-only | null | Description |
| created | timestamp (auto) | Read-only | Auto | Creation timestamp |

## 6. Tools

### Customer Tools

#### `customer_create(name, email, phone, description, address_city, address_country, address_line1, address_line2, address_postal_code, address_state, balance, currency, metadata)`
- **Parameters**: All optional except no required params (name recommended). `balance`: integer, default 0. `currency`: string, nullable. `metadata`: map.
- **Behavior**: Creates a new Customer. If `payment_method` is not provided, no default source is set.
- **Returns**: Customer object.
- **Errors**: `invalid_request_error` if email is malformed (>512 chars, no @). `invalid_request_error` if name >256 chars. `invalid_request_error` if phone >20 chars.

#### `customer_update(customer_id, name, email, phone, description, address, balance, currency, metadata)`
- **Parameters**: `customer_id` (required), plus any subset of other fields.
- **Behavior**: Updates specified fields. Leaves unspecified fields unchanged.
- **Returns**: Updated Customer object.
- **Errors**: `resource_missing` if customer_id not found. Same field validations as create.

#### `customer_retrieve(customer_id)`
- **Parameters**: `customer_id` (required).
- **Behavior**: Fetches a customer by ID.
- **Returns**: Customer object.
- **Errors**: `resource_missing` if not found.

#### `customer_list(limit, starting_after, ending_before)`
- **Parameters**: `limit` (integer, 1-100, default 10), pagination cursors.
- **Behavior**: Lists customers.
- **Returns**: `{object: "list", data: [Customer], has_more: boolean}`.

### PaymentMethod Tools

#### `payment_method_create(type, card_number, card_exp_month, card_exp_year, card_cvc, billing_details_name, billing_details_email, billing_details_phone, us_bank_account_account_number, us_bank_account_routing_number, us_bank_account_account_holder_type, us_bank_account_account_type, metadata)`
- **Parameters**: `type` (required, one of: `card`, `us_bank_account`). For `card`: `card_number` (required), `card_exp_month` (required), `card_exp_year` (required), `card_cvc` (optional). For `us_bank_account`: `us_bank_account_account_number` (required), `us_bank_account_routing_number` (required), other bank fields optional.
- **Behavior**: Creates a PaymentMethod. Card numbers from the [Reference Data](#reference-data) table trigger specific behaviors.
- **Returns**: PaymentMethod object.
- **Errors**: `invalid_request_error` if card number fails Luhn check. `invalid_request_error` if exp_year is in the past. `invalid_request_error` if exp_month not 1-12.

#### `payment_method_attach(payment_method_id, customer_id)`
- **Parameters**: Both required.
- **Behavior**: Attaches a PaymentMethod to a Customer.
- **Returns**: PaymentMethod object (with customer_id set).
- **Errors**: `resource_missing` if either ID not found. `invalid_request_error` if already attached to a different customer.

#### `payment_method_detach(payment_method_id)`
- **Parameters**: `payment_method_id` (required).
- **Behavior**: Detaches from customer. Can still be used until the customer explicitly removes it.
- **Returns**: PaymentMethod object (customer_id set to null).
- **Errors**: `resource_missing` if not found.

#### `payment_method_update(payment_method_id, billing_details, metadata)`
- **Parameters**: `payment_method_id` (required), plus optional billing details and metadata.
- **Behavior**: Updates a PaymentMethod. Must be attached to a customer to be updated.
- **Returns**: Updated PaymentMethod.
- **Errors**: `resource_missing`, `invalid_request_error` if not attached to a customer.

#### `payment_method_retrieve(payment_method_id)`
- **Parameters**: `payment_method_id`.
- **Returns**: PaymentMethod object.

### PaymentIntent Tools

#### `payment_intent_create(amount, currency, customer_id, payment_method_id, capture_method, confirmation_method, description, receipt_email, statement_descriptor, statement_descriptor_suffix, setup_future_usage, shipping_name, shipping_address, metadata, confirm)`
- **Parameters**: `amount` (required, integer > 0, minimum varies by currency), `currency` (required, supported ISO code). All others optional. `confirm` (boolean, default false): if true, attempts to confirm immediately with provided payment_method.
- **Behavior**: Creates a PaymentIntent in `requires_payment_method` status. If `confirm=true` and `payment_method_id` is provided, immediately attempts confirmation.
- **Returns**: PaymentIntent object.
- **Errors**: `invalid_request_error` if amount below minimum. `invalid_request_error` if unsupported currency. `invalid_request_error` if statement_descriptor > 22 chars.

#### `payment_intent_retrieve(payment_intent_id)`
- **Parameters**: `payment_intent_id`.
- **Returns**: PaymentIntent object.

#### `payment_intent_update(payment_intent_id, amount, currency, customer_id, payment_method_id, description, receipt_email, setup_future_usage, shipping, metadata)`
- **Parameters**: `payment_intent_id` (required), plus any subset of other fields.
- **Behavior**: Updates fields on an existing PaymentIntent. Changing payment_method_id may require re-confirmation. Cannot update status directly.
- **Returns**: Updated PaymentIntent.
- **Errors**: `invalid_request_error` if PI is already in terminal state (succeeded/canceled).

#### `payment_intent_confirm(payment_intent_id, payment_method_id, receipt_email, return_url)`
- **Parameters**: `payment_intent_id` (required). `payment_method_id` (optional — attaches to PI). `return_url` (optional, for redirect-based auth).
- **Behavior**: Confirms the PaymentIntent. The PI must be in `requires_payment_method` or `requires_confirmation` status.
  - If `capture_method=automatic` and payment succeeds: status → `succeeded`, Charge created.
  - If `capture_method=manual` and payment succeeds: status → `requires_capture`, Charge created (uncaptured).
  - If 3DS required: status → `requires_action`.
  - If payment fails: status → `requires_payment_method`, `last_payment_error` set.
  - If confirmation limit reached: status → `canceled`.
  - Card number determines success/failure behavior (see test card table).
- **Returns**: PaymentIntent object.
- **Errors**: `invalid_request_error` if PI not in confirmable state. `card_declined` with specific decline code. `processing_error`.

#### `payment_intent_capture(payment_intent_id, amount_to_capture, metadata)`
- **Parameters**: `payment_intent_id` (required). `amount