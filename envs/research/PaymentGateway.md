## 1. Existing-Environment Analysis

**Covered domains and systems:**
- **ip** (DnsManager) — DNS resolution management via Route 53: hosted zones, record sets, health checks, DNSSEC, CIDR-based routing.
- **resource** (CloudFrontCDN) — content delivery network: distributions, origins, cache behaviors, geo-restrictions, invalidations.
- **resource** (CloudVM) — virtual compute infrastructure: instances, volumes, snapshots, images, security groups, key pairs.

**Thin or missing coverage:**
- **Domain gaps**: The following domains have zero environments: `social_media`, `finance`, `academic`, `legal`, `health`, `business`, `security`, `code`, `energy`, `environment`, `agriculture`, `travel`, `film`, `gaming`.
- **Functional gaps**: No environment covers financial transactions/payments, identity/access management, databases, object storage, messaging/queues, serverless computing, monitoring, or anything in the travel, legal, or health domains.
- **Complexity gap**: None of the existing environments require the agent to manage a multi-step state machine with asynchronous state transitions, holds, refunds, disputes, and fraud detection — all characteristic of payment processing.

---

## 2. Proposed Research Directions

### Direction A: PaymentGateway (Finance domain)
A payment processing environment modeled on the Stripe API. Agents manage customers, payment methods, and the full payment lifecycle (authorization, capture, refund, dispute). Extremely rich state machine (PaymentIntent has 7+ states), cross-entity dependencies (PaymentIntent → Charge → Refund → Dispute), strict field constraints, and realistic error scenarios (card declines, insufficient funds, authentication required, expired authorization).

### Direction B: FlightBooking (Travel domain)
A travel booking system modeled on Amadeus/GDS APIs. Agents search flights, create PNRs, apply fare rules, manage tickets with time limits, handle cancellations and exchanges. Rich constraints around fare classes, booking codes, ticketing deadlines, and inventory holds.

### Direction C: IAMManager (Security domain)
An identity and access management system modeled on AWS IAM. Agents create users, groups, roles, and policies with complex policy evaluation logic, permission boundaries, service-linked roles, and cross-account trust relationships.

### Commitment: **PaymentGateway (Finance domain)**

**Why this direction:**
1. **No existing finance environment** — this opens an entirely new domain.
2. **Stripe's PaymentIntent lifecycle** is a textbook state machine (requires_payment_method → requires_confirmation → requires_action → processing → requires_capture → succeeded/canceled) that demands multi-step reasoning.
3. **Rich cross-entity dependencies** — PaymentIntents create Charges; Charges generate BalanceTransactions; Charges can be refunded (partially or fully) or disputed; Disputes have evidence submission deadlines and multi-stage resolution. Refunds have their own state machine (pending → succeeded/failed/canceled).
4. **Real-world constraints** — auth-and-capture with 7-day authorization expiry, partial capture limits, currency minimums, statement descriptor character limits, metadata size caps, idempotency keys preventing duplicate charges, rate limits.
5. **Realistic failure modes** — card declined (dozens of decline codes), insufficient funds, expired card, authentication_required (3DS), fraud detection, locked objects.
6. **Complexity comparable to existing environments** — matches DnsManager's routing policies and CloudFront's lifecycle rules in sophistication.

---

## 3. Overview

**PaymentGateway** is a payment processing platform modeled on the Stripe API. It enables agents to:

1. Manage **Customer** profiles (buyers).
2. Create and manage **PaymentMethod** instruments (cards, bank accounts).
3. Create **PaymentIntent** objects that track each payment through a multi-state lifecycle.
4. Confirm PaymentIntents to produce **Charge** records (money movement).
5. Use separate authorization-and-capture for holds (e.g., for hotels/car rentals).
6. Issue **Refund** requests against captured charges (full or partial).
7. Handle **Dispute** (chargeback) lifecycle — evidence submission, response deadlines, win/lose resolution.
8. Query **Balance** and **BalanceTransaction** records for account activity.

**Core resources and relationships:**

```
Customer ──> PaymentMethod
Customer ──> PaymentIntent (optional customer association)
PaymentIntent ──> Charge (one or more, on successful confirmation)
Charge ──> Refund (zero or more, full or partial)
Charge ──> Dispute (zero or one)
Charge ──> BalanceTransaction (one)
Refund  ──> BalanceTransaction (one)
```

---

## 4. Research Findings

### 4.1 PaymentIntent Lifecycle (Source: Stripe docs)

The PaymentIntent is the central resource. Its states form a directed graph:

```
requires_payment_method
    │ (attach payment method)
    ▼
requires_confirmation
    │ (confirm)
    ▼
requires_action (if 3DS needed) ──> processing (after auth)
    │                                   │
    ▼                                   ▼
processing (async methods)       requires_capture (if manual capture)
    │                                   │
    ▼                                   ▼
succeeded ◄────────────────────────  succeeded
    │
    ├── canceled (before succeeded/processing)
    └── requires_payment_method (on failure, retryable)
```

Key behaviors:
- `capture_method: automatic` — on confirm, automatically captures.
- `capture_method: manual` — on confirm, enters `requires_capture` state. Must call `capture` within 7 days or authorization expires.
- `setup_future_usage: off_session` — saves card for future recurring payments.
- Partial capture allowed (capture less than full amount), remaining amount can be uncaptured or released.
- Multicapture: capture a single PaymentIntent up to 10 times (for split shipments).

### 4.2 Charge Object (Source: Stripe API Reference)

- Created automatically when PaymentIntent is confirmed successfully.
- Fields: id, amount, amount_captured, amount_refunded, captured, currency, customer, description, disputed, failure_code, failure_message, fraud_details, outcome, paid, payment_method, receipt_email, refunded, status (succeeded/pending/failed).
- `captured` boolean indicates whether the charge was captured (automatic or manual).
- `refunded` boolean + `amount_refunded` integer track partial refunds.
- `disputed` boolean indicates active dispute.
- `outcome` object includes `network_status`, `reason`, `risk_level`, `risk_score`, `seller_message`, `type`.

### 4.3 Refund Object (Source: Stripe API Reference)

- Created against a Charge or PaymentIntent.
- Can be partial (up to remaining unrefunded amount) or full.
- Statuses: `pending`, `requires_action`, `succeeded`, `failed`, `canceled`.
- Reasons: `duplicate`, `fraudulent`, `requested_by_customer`, `expired_uncaptured_charge`.
- Failed refunds have `failure_reason` explaining why.
- Cancel a refund only while in `pending` status.

### 4.4 Dispute Object (Source: Stripe API Reference)

- Triggered when a cardholder contests a charge.
- Statuses: `warning_needs_response`, `warning_under_review`, `warning_closed`, `needs_response`, `under_review`, `won`, `lost`, `prevented`.
- Reasons: `bank_cannot_process`, `duplicate`, `fraudulent`, `general`, `product_not_received`, `product_unacceptable`, `subscription_canceled`, `unrecognized`, etc.
- Evidence submission: 20+ evidence fields (receipt, shipping doc, customer communication, etc.), combined 150,000 character limit.
- `evidence_details.due_by` — deadline timestamp.
- `submit` boolean — stage evidence first, then submit.
- Dispute fees are deducted from balance when dispute is created.
- Won disputes: funds returned, but dispute fee may or may not be refunded.
- Cannot refund a disputed charge.

### 4.5 Customer Object (Source: Stripe API Reference)

- Represents a buyer. Fields: id, address, balance, created, currency, default_source, delinquent, description, email, invoice_prefix, name, phone, shipping, tax_exempt.
- `balance` — credit balance in cents (positive = credit owed to customer).
- Can have multiple PaymentMethods attached (max limit per customer).
- Can be deleted; deletion fails if the customer has uncaptured charges, undelivered invoices, or active subscriptions.

### 4.6 PaymentMethod Object (Source: Stripe API Reference)

- Represents a payment instrument. Fields: id, billing_details, card (brand, country, exp_month, exp_year, fingerprint, funding, last4, network, three_d_secure), customer, metadata, type.
- Types: card, us_bank_account, sepa_debit, ideal, etc. (50+).
- Attach/detach from Customer.
- Card-specific fields: brand (visa, mastercard, amex, discover), funding (credit, debit, prepaid, unknown), three_d_secure (optional, with authenticated status).
- `allow_redisplay` — enum for reuse consent.

### 4.7 Balance & BalanceTransaction (Source: Stripe API Reference)

- Balance represents available + pending funds in each currency.
- BalanceTransaction records every financial event (charge, refund, dispute, payout, fee).
- Each BalanceTransaction has: id, amount, currency, description, fee, fee_details, net, source (linked charge/refund/etc.), status (available/pending), type.

### 4.8 Rate Limits & Constraints (Source: Stripe docs)

- Global rate limit: 100 req/s (live), 25 req/s (test).
- Per-endpoint: 25 req/s.
- PaymentIntent updates: 1000/hr per PaymentIntent object.
- Idempotency keys: up to 255 chars, reuse returns same result for same parameters, different parameters returns error (`idempotency_key_in_use`).
- Minimum charge amount: $0.50 USD or equivalent.
- Maximum charge amount: 8 digits of minor currency units.
- Statement descriptor: 22 chars max, no `< > ' " *`, not all digits.
- Evidence fields: combined 150,000 character limit.
- Authorization expiry: 7 days for automatic capture_method, 7 days for manual capture before authorization expires.
- Lock timeout: 429 error when concurrent requests conflict on same object.

### 4.9 Error Types (Source: Stripe Error Codes)

- **Card decline errors**: `card_declined`, `expired_card`, `insufficient_funds`, `incorrect_cvc`, `incorrect_number`, `incorrect_address`, `incorrect_zip`, `invalid_cvc`, `invalid_expiry_month`, `invalid_expiry_year`, `processing_error`, `authentication_required`, `currency_not_supported` (decline_code provides specifics).
- **Validation errors**: `parameter_invalid_empty`, `parameter_invalid_integer`, `parameter_missing`, `parameter_unknown`, `parameters_exclusive`.
- **State errors**: `charge_already_captured`, `charge_already_refunded`, `charge_disputed`, `charge_expired_for_capture`, `payment_intent_unexpected_state`, `refund_disputed_payment`.
- **Resource errors**: `resource_missing`, `resource_already_exists`.
- **Rate limit**: `rate_limit` with 429 status, `Stripe-Rate-Limited-Reason` header.

### 4.10 Idempotency (Source: Stripe docs)

- Every write request should carry an `Idempotency-Key` header (string, 1-255 chars).
- Same key + same parameters = same result returned (safe retry).
- Same key + different parameters = `idempotency_key_in_use` error.
- Keys persist for at least 24 hours.

---

## 5. Entities

### 5.1 Customer
**Purpose**: Represents a buyer who can make payments.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| customer_id | string | Auto-generated, format `cus_[a-zA-Z0-9]{14,}` | — | Unique identifier |
| name | string | Max 256 chars, optional | null | Full name or business name |
| email | string | Max 512 chars, must be valid email format | null | Customer email address |
| phone | string | Max 20 chars | null | Customer phone number |
| description | string | Max 256 chars | "" | Arbitrary description |
| balance | integer | Positive = credit owed to customer, negative = amount due, in cents | 0 | Credit/debit balance applied to next payment |
| currency | string | 3-letter ISO code, lowercase | null | Default currency for balance |
| delinquent | boolean | — | false | Whether the customer has an unpaid past-due invoice |
| preferred_locales | list[string] | Max 10 items, each 2-5 chars (language codes) | [] | Languages the customer prefers |
| tax_exempt | string | One of: `none`, `exempt`, `reverse` | "none" | Tax exemption status |
| created_at | integer (timestamp) | Auto-set on creation | — | Unix timestamp of creation |
| livemode | boolean | — | true | Whether this is a live (vs test) mode object |

### 5.2 PaymentMethod
**Purpose**: A payment instrument (credit card, bank account, etc.) saved to a customer or used standalone.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| payment_method_id | string | Auto-generated, format `pm_[a-zA-Z0-9]{14,}` | — | Unique identifier |
| customer_id | string | FK to Customer, nullable | null | Customer this PM is attached to |
| type | string | Must be one of: `card`, `us_bank_account`, `sepa_debit`, `ideal` | — | Type of payment method |
| billing_details.name | string | Max 256 chars | null | Billing name |
| billing_details.email | string | Max 512 chars | null | Billing email |
| billing_details.phone | string | Max 20 chars | null | Billing phone |
| billing_details.address.line1 | string | Max 500 chars | null | Address line 1 |
| billing_details.address.city | string | Max 256 chars | null | City |
| billing_details.address.state | string | Max 256 chars | null | State |
| billing_details.address.postal_code | string | Max 60 chars | null | ZIP/postal code |
| billing_details.address.country | string | 2-letter ISO country code | null | Country |
| card.brand | string | One of: `visa`, `mastercard`, `amex`, `discover`, `diners`, `jcb`, `unionpay` | — | Card brand (only for type=card) |
| card.last4 | string | Exactly 4 digits | — | Last 4 digits of card number |
| card.exp_month | integer | 1-12 | — | Expiration month |
| card.exp_year | integer | Current year to current+20 | — | Expiration year |
| card.funding | string | One of: `credit`, `debit`, `prepaid`, `unknown` | "unknown" | Card funding type |
| card.country | string | 2-letter ISO | — | Country of card issuance |
| card.fingerprint | string | Auto-generated unique hash | — | Unique card identifier for deduplication |
| card.three_d_secure | string | One of: `required`, `optional`, `not_supported`, `authenticated`, `attempted` | null | 3D Secure authentication status |
| allow_redisplay | string | One of: `always`, `limited`, `unspecified` | "unspecified" | Consent for reusing payment method |
| created_at | integer (timestamp) | Auto-set | — | Unix timestamp |
| livemode | boolean | — | true | Live or test mode |

### 5.3 PaymentIntent
**Purpose**: The central object tracking a payment from creation through completion. This is the primary resource agents interact with.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| payment_intent_id | string | Auto-generated, format `pi_[a-zA-Z0-9]{14,}` | — | Unique identifier |
| amount | integer | Positive, in smallest currency unit (cents). Min = 50 (USD), max = 99,999,999 | — | Amount to collect |
| amount_capturable | integer | Auto-calculated, read-only | 0 | Amount that can still be captured (for manual capture) |
| amount_received | integer | Auto-calculated, read-only | 0 | Amount already captured |
| currency | string | 3-letter ISO code, lowercase. Must be a supported currency (see Reference Data) | — | Currency of the payment |
| customer_id | string | FK to Customer, nullable | null | Customer this payment is for |
| description | string | Max 256 chars | "" | Description shown on receipts |
| metadata | map[string,string] | Max 20 key-value pairs, each key ≤ 40 chars, each value ≤ 500 chars | {} | Arbitrary metadata |
| payment_method_id | string | FK to PaymentMethod, nullable | null | Payment method to charge |
| payment_method_types | list[string] | At least 1 item. Allowed: `card`, `us_bank_account`, `sepa_debit`, `ideal` | ["card"] | Payment method types allowed |
| capture_method | string | One of: `automatic`, `manual` | "automatic" | Whether to capture immediately or hold (auth only) |
| confirmation_method | string | One of: `automatic`, `manual` | "automatic" | How the payment is confirmed |
| setup_future_usage | string | One of: `on_session`, `off_session`, null | null | Indicates if payment method should be saved for future |
| statement_descriptor | string | Max 22 chars, no `< > ' " *`, not all digits | null | Text on customer statement (non-card charges) |
| statement_descriptor_suffix | string | Max 22 chars (combined with prefix), same char restrictions | null | Suffix for card charges |
| receipt_email | string | Max 800 chars, valid email format | null | Email to send receipt to |
| status | string | See state machine in Complexity Design | "requires_payment_method" | Current payment status |
| last_payment_error | dict | Nullable, contains charge/trace info | null | Details of last failed attempt |
| cancellation_reason | string | One of: `duplicate`, `fraudulent`, `requested_by_customer`, `abandoned`, `failed_invoice`, `void_invoice`, `automatic` | null | Why payment was canceled |
| client_secret | string | Auto-generated, format `pi_[...]_secret_[...]` | — | Secret key for client-side confirmation |
| created_at | integer (timestamp) | Auto-set | — | Unix timestamp |
| livemode | boolean | — | true | Live or test mode |

### 5.4 Charge
**Purpose**: A successful money movement. Created when a PaymentIntent is confirmed and funds are captured or authorized.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| charge_id | string | Auto-generated, format `ch_[a-zA-Z0-9]{14,}` | — | Unique identifier |
| payment_intent_id | string | FK to PaymentIntent, nullable | null | Parent PaymentIntent |
| amount | integer | In cents, positive | — | Total charge amount |
| amount_captured | integer | In cents, ≤ amount | 0 | Amount successfully captured |
| amount_refunded | integer | In cents, ≤ amount_captured | 0 | Amount refunded so far |
| captured | boolean | — | false | Whether charge has been captured |
| currency | string | 3-letter ISO | — | Currency |
| customer_id | string | FK to Customer, nullable | null | Customer charged |
| description | string | Max 256 chars | "" | Description |
| disputed | boolean | — | false | Whether charge is disputed |
| failure_code | string | Nullable | null | Error code if failed |
| failure_message | string | Nullable | null | Human-readable failure message |
| fraud_details | map[string,string] | Keys: `stripe_report` (value: `fraudulent`/`safe`), `user_report` (value: `fraudulent`/`safe`) | {} | Fraud reporting |
| metadata | map[string,string] | Same constraints as PaymentIntent metadata | {} | Key-value metadata |
| outcome.network_status | string | One of: `approved_by_network`, `declined_by_network`, `not_sent_to_network`, `reversed_after_approval` | — | Card network decision |
| outcome.reason | string | Nullable, decline reason code | null | Why network declined |
| outcome.risk_level | string | One of: `normal`, `elevated`, `highest`, `not_assessed`, `unknown` | "normal" | Fraud risk level |
| outcome.risk_score | integer | 0-100 | null | Numeric risk score |
| outcome.seller_message | string | Nullable | null | Human-readable outcome |
| paid | boolean | — | — | Whether charge was paid |
| payment_method_id | string | FK to PaymentMethod | — | Payment method used |
| receipt_email | string | Nullable, max 800 chars | null | Receipt destination |
| receipt_number | string | Auto-generated | — | Unique receipt reference |
| refunded | boolean | — | false | Whether fully refunded |
| status | string | One of: `succeeded`, `pending`, `failed` | — | Charge status |
| created_at | integer (timestamp) | Auto-set | — | Unix timestamp |

### 5.5 Refund
**Purpose**: A full or partial refund of a captured charge.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| refund_id | string | Auto-generated, format `re_[a-zA-Z0-9]{14,}` | — | Unique identifier |
| charge_id | string | FK to Charge | — | Charge being refunded |
| payment_intent_id | string | FK to PaymentIntent, nullable | null | PaymentIntent being refunded |
| amount | integer | In cents, positive, ≤ remaining unrefunded amount on charge | — | Amount to refund |
| currency | string | 3-letter ISO, must match charge currency | — | Currency |
| description | string | Max 256 chars | "" | Display text (non-card refunds only) |
| metadata | map[string,string] | Same constraints | {} | Key-value pairs |
| reason | string | One of: `duplicate`, `fraudulent`, `requested_by_customer`, `expired_uncaptured_charge`, null | null | Reason for refund |
| status | string | One of: `pending`, `requires_action`, `succeeded`, `failed`, `canceled` | "pending" | Refund status |
| failure_reason | string | Nullable | null | Why refund failed |
| created_at | integer (timestamp) | Auto-set | — | Unix timestamp |

### 5.6 Dispute
**Purpose**: A chargeback — when a cardholder questions a charge with their bank.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| dispute_id | string | Auto-generated, format `du_[a-zA-Z0-9]{14,}` | — | Unique identifier |
| charge_id | string | FK to Charge | — | Disputed charge |
| payment_intent_id | string | FK to PaymentIntent, nullable | null | Parent PaymentIntent |
| amount | integer | In cents, could differ from charge amount (fx, partial) | — | Disputed amount |
| currency | string | 3-letter ISO | — | Currency |
| reason | string | One of: `bank_cannot_process`, `check_returned`, `credit_not_processed`, `customer_initiated`, `debit_not_authorized`, `duplicate`, `fraudulent`, `general`, `incorrect_account_details`, `insufficient_funds`, `product_not_received`, `product_unacceptable`, `subscription_canceled`, `unrecognized` | — | Cardholder's reason |
| status | string | One of: `warning_needs_response`, `warning_under_review`, `warning_closed`, `needs_response`, `under_review`, `won`, `lost`, `prevented` | "needs_response" | Current dispute status |
| evidence | dict | Contains 20+ evidence fields (see below), combined char limit 150,000 | {} | Evidence to respond |
| evidence_details.due_by | integer (timestamp) | Deadline for evidence submission | — | Evidence due timestamp |
| evidence_details.has_evidence | boolean | — | false | Whether evidence has been submitted |
| evidence_details.past_due | boolean | — | false | Whether past the deadline |
| evidence_details.submission_count | integer | 0+ | 0 | Times evidence submitted |
| is_charge_refundable | boolean | — | true | Whether charge can still be refunded |
| metadata | map[string,string] | Same constraints | {} | Key-value pairs |
| created_at | integer (timestamp) | Auto-set | — | Unix timestamp |

**Evidence fields** (in the `evidence` dict): access_activity_log, billing_address, cancellation_policy, cancellation_policy_disclosure, cancellation_rebuttal, customer_communication, customer_email_address, customer_name, customer_purchase_ip, customer_signature, duplicate_charge_documentation, duplicate_charge_explanation, duplicate_charge_id, product_description, receipt, refund_policy, refund_policy_disclosure, refund_refusal_explanation, service_date, service_documentation, shipping_address, shipping_carrier, shipping_date, shipping_documentation, shipping_tracking_number, uncategorized_file, uncategorized_text. All are nullable strings (max 2MB each, combined 150,000 char limit).

### 5.7 Balance
**Purpose**: Summary of available and pending funds per currency.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| currency | string | 3-letter ISO | — | Currency |
| available | list[dict] | Each dict has `amount` (integer) and `source_types` (map) | — | Funds available for payout |
| pending | list[dict] | Each dict has `amount` (integer) and `source_types` (map) | — | Funds being processed |
| livemode | boolean | — | true | Live or test |

### 5.8 BalanceTransaction
**Purpose**: Individual financial event on the account balance.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| balance_transaction_id | string | Auto-generated, format `txn_[a-zA-Z0-9]{14,}` | — | Unique identifier |
| amount | integer | In cents, negative for debits (refunds, fees) | — | Net amount of the transaction |
| currency | string | 3-letter ISO | — | Currency |
| description | string | Nullable | null | Human-readable description |
| fee | integer | In cents, 0+ | 0 | Stripe fee |
| fee_details | list[dict] | Each has `amount`, `currency`, `type`, `description` | [] | Fee breakdown |
| net | integer | = amount - fee (positive = inflow, negative = outflow) | — | Net impact on balance |
| source_id | string | Links to related object ID (charge_id, refund_id, etc.) | — | Source of this transaction |
| source_type | string | One of: `charge`, `refund`, `dispute`, `payout`, `fee`, `adjustment`, `transfer`, `other` | — | Category of transaction |
| status | string | One of: `available`, `pending` | "pending" | Settlement status |
| type | string | Specific type: `charge`, `refund`, `dispute`, `dispute_reversal`, `payout`, `payout_failure`, `fee`, `adjustment`, `application_fee`, `transfer`, `transfer_reversal` | — | Detailed transaction type |
| created_at | integer (timestamp) | Auto-set | — | Unix timestamp |

---

## 6. Tools

### 6.1 create_customer
- **Parameters**: name (string, null), email (string, null), phone (string, null), description (string, ""), balance (integer, 0), currency (string, null), preferred_locales (list[string], []), tax_exempt (string, "none"), metadata (map, {})
- **Behavior**: Creates a new Customer. Validates email format (if provided), currency code (if provided), tax_exempt is one of allowed values.
- **Returns**: The created Customer object.
- **Errors**: `parameter_invalid_empty` (if name is blank), `parameter_invalid_string_empty` (if email is empty string), `email_invalid` (if email format invalid), `parameter_missing` (if required fields missing).

### 6.2 retrieve_customer
- **Parameters**: customer_id (string)
- **Behavior**: Retrieves a Customer by ID.
- **Returns**: Customer object.
- **Errors**: `resource_missing` (customer not found).

### 6.3 update_customer
- **Parameters**: customer_id (string), plus any mutable Customer fields (name, email, phone, description, balance, currency, preferred_locales, tax_exempt, metadata)
- **Behavior**: Updates specified fields on an existing Customer. Only provided fields are changed.
- **Returns**: Updated Customer object.
- **Errors**: `resource_missing`, `email_invalid`, `parameter_invalid_empty`.

### 6.4 delete_customer
- **Parameters**: customer_id (string)
- **Behavior**: Deletes a Customer. Fails if the customer has any uncaptured PaymentIntents, unpaid invoices, or active subscriptions. Detaches all PaymentMethods.
- **Returns**: Confirmation with customer_id and `deleted: true`.
- **Errors**: `resource_missing`, `customer_max_payment_methods` (if fails cleanup), generic deletion validation.

### 6.5 list_customers
- **Parameters**: limit (integer, 1-100, default 10), starting_after (string, null), ending_before (string, null), email (string, null, for filtering)
- **Behavior**: Lists Customers with cursor-based pagination.
- **Returns**: List of Customer objects with `has_more` boolean.

### 6.6 create_payment_method
- **Parameters**: type (string, required), billing_details (dict, {}), metadata (map, {}), card (dict, null — with `number`, `exp_month`, `exp_year`, `cvc` fields), us_bank_account (dict, null), sepa_debit (dict, null), ideal (dict, null), allow_redisplay (string, "unspecified")
- **Behavior**: Creates a PaymentMethod. For type=card, validates card number via Luhn algorithm, exp_month (1-12), exp_year (current to current+20). Returns `card.last4` and `card.brand` derived from the number. For type=us_bank_account, validates routing_number and account_number format.
- **Returns**: Created PaymentMethod object (with sensitive fields masked — never returns full card number).
- **Errors**: `parameter_missing` (type required), `invalid_number` (card number fails Luhn check), `invalid_expiry_month`, `invalid_expiry_year`, `expired_card` (if expiry in past), `incorrect_cvc` (if CVC not 3 or 4 digits), `routing_number_invalid`, `parameter_invalid_empty`.

### 6.7 retrieve_payment_method
- **Parameters**: payment_method_id (string)
- **Behavior**: Retrieves a PaymentMethod by ID.
- **Returns**: PaymentMethod object.
- **Errors**: `resource_missing`.

### 6.8 update_payment_method
- **Parameters**: payment_method_id (string), billing_details (dict, null), metadata (map, null), allow_redisplay (string, null)
- **Behavior**: Updates mutable fields on a PaymentMethod. Card details cannot be changed after creation.
- **Returns**: Updated PaymentMethod object.
- **Errors**: `resource_missing`, `payment_method_invalid_parameter`.

### 6.9 attach_payment_method
- **Parameters**: payment_method_id (string), customer_id (string)
- **Behavior**: Attaches a PaymentMethod to a Customer. The PaymentMethod must not already be attached to a different Customer. If it is, it is detached from the old customer first. Validates customer max payment methods limit (default: 50).
- **Returns**: Updated PaymentMethod with customer_id set.
- **Errors**: `resource_missing`, `customer_max_payment_methods`, `payment_method_unexpected_state`.

### 6.10 detach_payment_method
- **Parameters**: payment_method_id (string)
- **Behavior**: Detaches a PaymentMethod from its Customer. The PaymentMethod can no longer be used for payments but is not deleted.
- **Returns**: Updated PaymentMethod with customer_id = null.
- **Errors**: `resource_missing`.

### 6.11 list_payment_methods
- **Parameters**: customer_id (string, null — if provided, lists only PMs for that customer), type (string, null — filter by type), limit (integer, 1-100, 10), starting_after (string, null)
- **Behavior**: Lists PaymentMethods, optionally filtered by customer and type.
- **Returns**: List of PaymentMethod objects with `has_more`.

### 6.12 create_payment_intent
- **Parameters**: amount (integer, required), currency (string, required), customer_id (string, null), payment_method_id (string, null), payment_method_types (list[string], ["card"]), capture_method (string, "automatic"), confirmation_method (string, "automatic"), setup_future_usage (string, null), description (string, ""), statement_descriptor (string, null), statement_descriptor_suffix (string, null), receipt_email (string, null), metadata (map, {}), idempotency_key (string, 1-255 chars, required but generated if omitted)
- **Behavior**: Creates a PaymentIntent in `requires_payment_method` status. Validates amount (≥ 50 for USD or equivalent minimum), currency is supported, capture_method and confirmation_method are valid, statement_descriptor meets character restrictions. If `payment_method_id` is provided and belongs to a customer, attaches it. If `setup_future_usage` is set and `customer_id` is not provided, returns an error.
- **Returns**: PaymentIntent object.
- **Errors**: `parameter_missing` (amount, currency), `amount_too_small`, `amount_too_large`, `currency_not_supported` (unsupported currency), `parameter_invalid_empty`, `parameter_invalid_integer`, `payment_intent_invalid_parameter`, `resource_missing` (customer/payment_method not found).

### 6.13 retrieve_payment_intent
- **Parameters**: payment_intent_id (string)
- **Behavior**: Retrieves a PaymentIntent by ID.
- **Returns**: PaymentIntent object.
- **Errors**: `resource_missing`.

### 6.14 update_payment_intent
- **Parameters**: payment_intent_id (string), plus mutable fields (amount, currency, description, metadata, payment_method_id, payment_method_types, capture_method, setup_future_usage, statement_descriptor, statement_descriptor_suffix, receipt_email)
- **Behavior**: Updates a PaymentIntent. Cannot update amount if status is `succeeded`, `processing`, `canceled`, or `requires_capture` (unless the update reduces amount_capturable). Cannot update currency after creation. Updating amount may trigger `payment_intent_amount_reconfirmation_required`.
- **Returns**: Updated PaymentIntent.
- **Errors**: `resource_missing`, `payment_intent_unexpected_state`, `payment_intent_invalid_parameter`, `payment_intent_amount_reconfirmation_required`.

### 6.15 confirm_payment_intent
- **Parameters**: payment_intent_id (string), payment_method_id (string, null — uses existing or default), receipt_email (string, null), return_url (string, null), setup_future_usage (string, null), mandate_data (dict, null), off_session (boolean, false), error_on_requires_action (boolean, false), idempotency_key (string, auto-generated)
- **Behavior**: Confirms the PaymentIntent, transitioning it through the lifecycle. If no payment_method_id provided and none is set, fails. If the payment method requires 3DS authentication (`requires_action` status), returns the PI with `next_action` details unless `error_on_requires_action=true` (which fails immediately). If `capture_method=automatic`, captures immediately and creates a Charge. If `capture_method=manual`, places an authorization hold (enters `requires_capture`). Sets `off_session=true` to indicate the customer is not present (may result in authentication_required error).
- **Returns**: PaymentIntent with updated status.
- **Errors**: `resource_missing`, `payment_intent_unexpected_state` (wrong state), `payment_method_customer_decline`, `payment_intent_authentication_failure`, `authentication_required` (if error_on_requires_action), `card_declined`, `expired_card`, `incorrect_cvc`, `processing_error`, `insufficient_funds`.

### 6.16 capture_payment_intent
- **Parameters**: payment_intent_id (string), amount_to_capture (integer, null — if null, captures full amount_capturable), idempotency_key (string, auto-generated)
- **Behavior**: Captures funds for a PaymentIntent in `requires_capture` status. If amount_to_capture is less than amount_capturable, performs a partial capture (remaining amount stays as capturable or can be uncaptured later). Creates a Charge record. Fails if the 7-day authorization window has expired.
- **Returns**: PaymentIntent with updated status and amounts.
- **Errors**: `resource_missing`, `payment_intent_unexpected_state` (not requires_capture), `charge_expired_for_capture` (auth expired), `charge_already_captured`, `amount_too_small` (partial capture below minimum), `invalid_charge_amount`.

### 6.17 cancel_payment_intent
- **Parameters**: payment_intent_id (string), cancellation_reason (string, null — one of `duplicate`, `fraudulent`, `requested_by_customer`, `abandoned`), idempotency_key (string, auto-generated)
- **Behavior**: Cancels a PaymentIntent. Can only cancel if status is not `succeeded`, `processing`, or `canceled`. If `capture_method=manual` and status is `requires_capture`, cancels releases the authorization hold. Sets status to `canceled`.
- **Returns**: Canceled PaymentIntent.
- **Errors**: `resource_missing`, `payment_intent_unexpected_state` (already succeeded/processing/canceled).

### 6.18 list_payment_intents
- **Parameters**: customer_id (string, null — filter), limit (integer, 1-100, 10), starting_after (string, null), ending_before (string, null)
- **Behavior**: Lists PaymentIntents with cursor-based pagination.
- **Returns**: List of PaymentIntent objects with `has_more`.

### 6.19 create_refund
- **Parameters**: charge_id (string, mutually exclusive with payment_intent_id), payment_intent_id (string, mutually exclusive with charge_id), amount (integer, null — if null, refunds full remaining amount), reason (string, null — one of `duplicate`, `fraudulent`, `requested_by_customer`), metadata (map, {}), idempotency_key (string, auto-generated)
- **Behavior**: Creates a refund against a charge. Validates charge exists, is captured, not disputed. If `amount` > remaining_unrefunded, fails. Creates Refund with status `pending`. Also creates a corresponding BalanceTransaction. If the charge is disputed, fails with `refund_disputed_payment`.
- **Returns**: Refund object.
- **Errors**: `resource_missing` (charge/PI not found), `charge_already_refunded` (fully refunded), `invalid_charge_amount` (amount > remaining), `refund_disputed_payment`, `charge_disputed`.

### 6.20 retrieve_refund
- **Parameters**: refund_id (string)
- **Behavior**: Retrieves a Refund by ID.
- **Returns**: Refund object.
- **Errors**: `resource_missing`.

### 6.21 update_refund
- **Parameters**: refund_id (string), metadata (map, null)
- **Behavior**: Updates metadata on a refund.
- **Returns**: Updated Refund object.
- **Errors**: `resource_missing`.

### 6.22 cancel_refund
- **Parameters**: refund_id (string)
- **Behavior**: Cancels a pending refund. Only works if status is `pending`. Sets status to `canceled`.
- **Returns**: Canceled Refund object.
- **Errors**: `resource_missing`, `status_transition_invalid` (refund not pending).

### 6.23 list_refunds
- **Parameters**: charge_id (string, null — filter), payment_intent_id (string, null — filter), limit (integer, 1-100, 10), starting_after (string, null)
- **Behavior**: Lists Refunds with pagination.
- **Returns**: List of Refund objects with `has_more`.

### 6.24 retrieve_dispute
- **Parameters**: dispute_id (string)
- **Behavior**: Retrieves a Dispute by ID.
- **Returns**: Dispute object.
- **Errors**: `resource_missing`.

### 6.25 update_dispute
- **Parameters**: dispute_id (string), evidence (dict, null — partial update submits all fields), metadata (map, null), submit (boolean, false)
- **Behavior**: Updates evidence or metadata on a dispute. If `evidence` is provided, all fields in the evidence hash are submitted for review (replaces existing). If `submit=true`, immediately submits evidence to the issuer for review — status transitions to `under_review`. If `submit=false`, evidence is staged (visible in API but not yet submitted). Combined evidence character count must be ≤ 150,000. Validates that the dispute is in `needs_response` or `warning_needs_response` status.
- **Returns**: Updated Dispute object.
- **Errors**: `resource_missing`, `status_transition_invalid` (wrong status), `parameter_invalid_integer` (evidence too large).

### 6.26 close_dispute
- **Parameters**: dispute_id (string)
- **Behavior**: Accepts the dispute — acknowledges the chargeback and forgoes submitting evidence. Status transitions to `lost`. The disputed amount and fee remain debited.
- **Returns**: Closed Dispute object.
- **Errors**: `resource_missing`, `status_transition_invalid` (already resolved).

### 6.27 list_disputes
- **Parameters**: limit (integer, 1-100, 10), starting_after (string, null), ending_before (string, null)
- **Behavior**: Lists Disputes with pagination.
- **Returns**: List of Dispute objects with `has_more`.

### 6.28 retrieve_balance
- **Parameters**: (none)
- **Behavior**: Retrieves the account balance, showing available and pending funds per currency.
- **Returns**: Balance object.

### 6.29 list_balance_transactions
- **Parameters**: payout_id (string, null — filter), limit (integer, 1-100, 10), starting_after (string, null), ending_before (string, null), type (string, null — filter by type)
- **Behavior**: Lists BalanceTransactions (all financial events) with pagination.
- **Returns**: List of BalanceTransaction objects with `has_more`.

---

## 7. Complexity Design

### 7.1 Resource Lifecycles and State Machines

**PaymentIntent State Machine:**

```
                        ┌─────────────────────────────────────┐
                        │                                     │
                        ▼                                     │
  ┌──────────────────────────────────────────────┐           │
  │              requires_payment_method          │────►cancel│
  └──────┬─────────────────────▲─────────────────┘           │
         │                     │                               │
         │ (attach PM)  (failure/retry)                        │
         ▼                     │                               │
  ┌──────────────────────────────────────────────┐           │
  │           requires_confirmation               │────►cancel│
  └──────┬─────────────────────▲─────────────────┘           │
         │                     │                               │
         │ (confirm)     (authentication failure)              │
         ▼                     │                               │
  ┌──────────────────────────────────────────────┐           │
  │              requires_action                   │────►cancel│
  │         (3DS authentication needed)            │           │
  └──────┬────────────────────────────────────────┘           │
         │                                                      │
         │ (auth completed)                                     │
         ▼                                                      │
  ┌──────────────────────────────────────────────┐           │
  │              processing                       │────►cancel│
  │         (async methods: bank debits)          │  (limited)│
  └──────┬─────────────────────┬─────────────────┘           │
         │                     │                               │
         │ (automatic          │ (manual                        │
         │  capture)           │  capture)                      │
         ▼                     ▼                               │
  ┌────────────────┐  ┌──────────────────────┐               │
  │                │  │                      │               │
  │   succeeded    │  │  requires_capture     │────►cancel    │
  │                │  │  (within 7 days)      │               │
  └────────────────┘  └──────┬───────────────┘               │
                             │                                │
                             │ (capture)                       │
                             ▼                                │
                      ┌────────────────┐                     │
                      │                │                     │
                      │   succeeded    │                     │
                      │                │                     │
                      └────────────────┘                     │
                                                              │
                 (cancel at any time before succeeded/        │
                  processing when permitted)                  │
                  ────────────────────────────────────────────┘
```

**Refund State Machine:**
```
pending ──► succeeded
   │            │
   ├──► failed  │
   │            │
   └──► canceled
```

**Dispute State Machine:**
```
warning_needs_response ──► warning_under_review ──► warning_closed
       │                          │
       ▼                          ▼
needs_response ──► under_review ──► won / lost
       │                          │
       └──► (close_dispute) ──► lost
```

### 7.2 Rules

**R1 — Authorization Expiry** (Realistic scenario: A hotel places a $500 authorization hold on a guest's card at check-in. If the guest doesn't complete checkout within 7 days, the hold expires and the hotel cannot capture the funds. The hotel must create a new PaymentIntent or contact the guest.)
- If a PaymentIntent with `capture_method=manual` remains in `requires_capture` status for more than 7 simulated days (7 environment steps/turns), any subsequent `capture_payment_intent` call fails with `charge_expired_for_capture`. The PaymentIntent transitions to `canceled`.

**R2 — Partial Capture Limits** (Realistic scenario: An online retailer authorizes $200 for an order but ships items in two batches. They capture $120 for the first shipment, then $80 for the second. Later they realize they need to capture an additional $10 for shipping — but the remaining capturable amount is only $0.)
- A PaymentIntent in `requires_capture` can be partially captured. Each capture reduces `amount_capturable`. The sum of all captures cannot exceed the original `amount`. After a partial capture, `amount_capturable` reflects the remaining. Once amount_capturable reaches 0, the PaymentIntent transitions to `succeeded`. Multicapture is limited to 10 capture operations per PaymentIntent.

**R3 — Refund Limits Against Disputed Charges** (Realistic scenario: A customer disputes a $100 charge with their bank. While the dispute is active, the merchant cannot issue a refund through the API — they must resolve the dispute first.)
- If a Charge has `disputed=true` and the associated Dispute is in any active status (`needs_response`, `under_review`, `warning_*`), calling `create_refund` on that charge fails with `refund_disputed_payment`. The charge can only be refunded if the Dispute is resolved (won, lost, warning_closed) or closed.

**R4 — Full Refund Prevents Further Partial Refunds** (Realistic scenario: A customer returns a $50 item for a full refund. Later they find they also need a partial refund on a different line item of the same order — but that charge is already fully refunded. They must work outside the system.)
- If `amount_refunded` on a Charge equals `amount_captured` (charge is fully refunded), any further `create_refund` with that charge_id fails with `charge_already_refunded`.

**R5 — Refund Cancellation Timing** (Realistic scenario: A merchant accidentally initiates a $200 refund but catches the mistake seconds later. The refund is still `pending` and can be canceled. However, if the refund has already transitioned to `succeeded`, the money has left the account and cannot be canceled.)
- A Refund can only be canceled when its `status` is `pending`. Once `succeeded` or `failed`, the `cancel_refund` call fails with `status_transition_invalid`.

**R6 — Dispute Evidence Deadline** (Realistic scenario: A merchant receives a chargeback notice with a due date 7 days out. They spend 5 days gathering tracking records and customer communications, then submit evidence on day 6. If they miss the deadline, the dispute is automatically lost.)
- Each Dispute has an `evidence_details.due_by` timestamp set at creation (7 environment steps from now). If `submit=true` is not called before the deadline, the status automatically transitions to `lost` and `evidence_details.past_due=true`. Any subsequent `update_dispute` call with submit=true fails.

**R7 — Statement Descriptor Restrictions** (Realistic scenario: A subscription service tries to set "SUPER SALE * 50% OFF!" as the statement descriptor, but the special characters (* and !) and the fact that it contains a percentage cause the API to reject it.)
- When creating/updating PaymentIntent with `statement_descriptor` or `statement_descriptor_suffix`, the value must be ≤ 22 characters, must not contain `<`, `>`, `'`, `"`, or `*`, and must not consist entirely of digits (e.g., "1234567890123456" is rejected).

**R8 — Off-Session Payment Authentication** (Realistic scenario: A SaaS platform attempts to charge a customer's saved card for a monthly subscription while the customer is offline. The bank requires 3DS authentication but the customer isn't present to complete it, so the charge is declined.)
- When `confirm_payment_intent` is called with `off_session=true` and the payment method requires 3DS authentication, the confirmation fails with `authentication_required`. The status remains `requires_payment_method`. The merchant must use `off_session=false` and have the customer authenticate, or use a different payment method.

**R9 — Customer Deletion Guardrails** (Realistic scenario: A business tries to delete a customer who has an active subscription and an uncaptured PaymentIntent. The system refuses because deleting would orphan financial records.)
- `delete_customer` fails if the Customer has any PaymentIntent with status not in `canceled`, `succeeded`, or `failed` (i.e., active/uncaptured intents). It also fails if there are any unpaid invoices. All PaymentMethods must be detachable.

**R10 — Fraudulent Refund Blocklist** (Realistic scenario: A merchant marks a refund reason as `fraudulent`. The card and email used in that payment are automatically added to a blocklist, preventing them from being used for future payments until manually removed.)
- When a refund is created with `reason=fraudulent`, the system flags the associated card fingerprint and customer email (if available) as blocked. Future `create_payment_intent` calls using a PaymentMethod whose `card.fingerprint` matches a blocked fingerprint fail with `card_decline_rate_limit_exceeded`. Future customer creation with a blocked email is rejected with `email_invalid`.

### 7.3 Dependencies

**D1 — PaymentIntent Requires Valid Customer** (Scenario: A developer creates a PaymentIntent referencing a customer_id that belongs to a deleted customer. The creation fails.)
- `create_payment_intent` with a `customer_id` must validate that the Customer exists and is not deleted. Failure: `resource_missing`.

**D2 — Capture Requires Authorization** (Scenario: A PaymentIntent is in `requires_payment_method` status (never confirmed), but a developer tries to call `capture_payment_intent` on it. The system rejects the call because there's no authorization.)
- `capture_payment_intent` requires the PaymentIntent status to be `requires_capture`. Any other status returns `payment_intent_unexpected_state`.

**D3 — Refund Requires Captured Charge** (Scenario: A merchant tries to refund a charge that was created with `captured=false` and never captured. There's nothing to refund — the funds were never actually moved.)
- `create_refund` validates that the Charge has `captured=true`. If `captured=false`, returns `charge_already_refunded` (or similar state error).

**D4 — Refund Amount ≤ Remaining Unrefunded** (Scenario: A charge of $100 has already been refunded $70. A merchant tries to refund $40 more. The sum ($110) exceeds the original amount, so the system rejects it.)
- `create_refund` checks that `amount + charge.amount_refunded ≤ charge.amount_captured`. If exceeded, returns `invalid_charge_amount`.

**D5 — Dispute Requires Charge** (Scenario: A dispute can only exist against a captured charge. A developer cannot create a dispute manually — it is automatically generated when a cardholder contests a charge.)
- Disputes are not directly created through tools. They are automatically generated by the environment when a charge is marked as disputed (simulated background process). Each Dispute must reference an existing, captured Charge.

**D6 — PaymentMethod <-> Customer Consistency** (Scenario: A PaymentMethod is attached to Customer A. A PaymentIntent for Customer B uses that PaymentMethod. The system must ensure that the PaymentMethod belongs to the Customer on the intent.)
- `confirm_payment_intent` validates that if both `customer_id` and `payment_method_id` are set on the PaymentIntent, the PaymentMethod's `customer_id` matches the PaymentIntent's `customer_id`. If mismatched, returns `payment_intent_incompatible_payment_method`.

**D7 — Currency Consistency Across Refunds** (Scenario: A charge was made in `usd`. A developer tries to create a refund in `eur`. The system rejects because the currencies must match.)
- `create_refund` validates that the specified or implied currency matches the Charge's currency. The refund inherits the charge currency. Cannot specify a different currency.

**D8 — Idempotency Key Integrity** (Scenario: A network issue causes a `create_payment_intent` request to be sent twice with the same idempotency key but different `amount` values. The system detects the conflict and rejects the second request, preventing accidental duplicate charges.)
- If an idempotency key is reused with different parameters than the original request, the tool returns `idempotency_key_in_use`. With the same parameters, it returns the previously created object (safe retry).

**D9 — Balance Consistency** (Scenario: After processing charges, refunds, and disputes, a merchant queries the balance. The sum of all BalanceTransactions should equal the available + pending amounts.)
- Every charge, refund, dispute, and fee creates exactly one BalanceTransaction. The Balance is derived by summing available and pending BalanceTransactions per currency. BalanceTransactions with `type=charge` are positive (available), `type=refund` are negative (available), `type=dispute` are negative (pending until resolved).

### 7.4 Constraints

**C1 — Amount Range** A charge amount must be at least 50 (in smallest currency unit) for USD and most currencies, and at most 99,999,999 (8 digits). Below 50 returns `amount_too_small`. Above 99,999,999 returns `amount_too_large`.

**C2 — PaymentMethod per Customer Limit** A single Customer can have at most 50 attached PaymentMethods. Exceeding returns `customer_max_payment_methods`.

**C3 — Metadata Key-Value Limits** The metadata map on any resource: max 20 keys, each key ≤ 40 characters, each value ≤ 500 characters, total ≤ 2,000 characters. Keys must be unique. Empty values allowed (set to empty string). Exceeding returns `parameter_invalid_integer` or `parameter_invalid_string_empty`.

**C4 — Evidence Character Limit** The combined character count of all evidence fields on a Dispute must be ≤ 150,000 characters. Exceeding returns `parameter_invalid_integer`.

**C5 — Statement Descriptor Construction** The final statement descriptor displayed on the customer's statement = account statement descriptor prefix + " * " + statement_descriptor_suffix (for card charges). The total cannot exceed 22 characters. When using statement_descriptor (non-card charges), the value itself must be ≤ 22 chars.

**C6 — Currency Support** Only 135+ specific currencies are supported (see Reference Data). Using a non-supported currency returns `currency_not_supported`. Zero-decimal currencies (JPY, KRW, VND, etc.) must have amounts that are whole numbers in their native unit (no minor units).

**C7 — PaymentMethod Type Restrictions** Only four payment method types are enabled: `card`, `us_bank_account`, `sepa_debit`, `ideal`. Attempting to use any other type returns `payment_method_unsupported_type`.

**C8 — Authorization > Capture Time Window** A PaymentIntent in `requires_capture` has a 7-step (turn) window to capture before the authorization expires (see R1). The environment tracks steps/turns as the proxy for time.

**C9 — Concurrent Operation Locking** If two `confirm_payment_intent` or `capture_payment_intent` calls are made on the same PaymentIntent simultaneously (within the same turn), the second call receives a `lock_timeout` error (429). The object is locked by the first operation.

**C10 — Multicapture Limit** A single PaymentIntent can be captured at most 10 times across all partial captures. Exceeding returns `charge_already_captured`.

---

## 8. Reference Data

### 8.1 Supported Currencies (subset of Stripe's 135+)

| Currency Code | Name | Zero-Decimal |
|---|---|---|
| usd | US Dollar | false |
| eur | Euro | false |
| gbp | British Pound | false |
| jpy | Japanese Yen | true |
| cad | Canadian Dollar | false |
| aud | Australian Dollar | false |
| chf | Swiss Franc | false |
| cny | Chinese Yuan | false |
| sek | Swedish Krona | false |
| nok | Norwegian Krone | false |
| dkk | Danish Krone | false |
| nzd | New Zealand Dollar | false |
| inr | Indian Rupee | false |
| brl | Brazilian Real | false |
| hkd | Hong Kong Dollar | false |
| sgd | Singapore Dollar | false |
| krw | South Korean Won | true |
| zar | South African Rand | false |
| mxn | Mexican Peso | false |
| try | Turkish Lira | false |
| rub | Russian Ruble | false |
| pln | Polish Zloty | false |
| thb | Thai Baht | false |
| idr | Indonesian Rupiah | false |
| myr | Malaysian Ringgit | false |
| php | Philippine Peso | false |
| czk | Czech Koruna | false |
| ils | Israeli Shekel | false |
| clp | Chilean Peso | true |
| aed | UAE Dirham | false |
| vnd | Vietnamese Dong | true |

### 8.2 Card Test Numbers

| Card Number | Brand | Funding | Expiry | CVC | Behavior |
|---|---|---|---|---|---|
| 4242424242424242 | visa | credit | 12/30 | 123 | Success |
| 4000056655665556 | visa | debit | 12/30 | 123 | Success |
| 5555555555554444 | mastercard | credit | 12/30 | 123 | Success |
| 2223003122003222 | mastercard | credit | 12/30 | 123 | Success |
| 378282246310005 | amex | credit | 12/30 | 1234 | Success |
| 371449635398431 | amex | credit | 12/30 | 1234 | Success |
| 6011111111111117 | discover | credit | 12/30 | 123 | Success |
| 4000000000000002 | visa | credit | 12/30 | 123 | card_declined (generic) |
| 4000000000009995 | visa | credit | 12/30 | 123 | insufficient_funds |
| 4000000000000069 | visa | credit | 12/30 | 123 | expired_card |
| 4000000000000127 | visa | credit | 12/30 | 123 | incorrect_cvc |
| 4000000000000119 | visa | credit | 12/30 | 123 | processing_error |
| 4000002760003184 | visa | credit | 12/30 | 123 | requires_action (3DS needed) |
| 4000008260003178 | visa | credit | 12/30 | 123 | disputed (charge triggers dispute later) |
| 4000000000003220 | visa | credit | 12/30 | 123 | cvc_check_failed |
| 4000000000003238 | visa | credit | 12/30 | 123 | address_line1_check_failed |
| 4000000000003246 | visa | credit | 12/30 | 123 | address_zip_check_failed |
| 4000000000003253 | visa | credit | 12/30 | 123 | address_line1_and_zip_check_failed |
| 4000000000002685 | visa | credit | 12/30 | 123 | charge_declined (high risk) |

### 8.3 Dispute Categories

| Reason Code | Description | Common Evidence Needed |
|---|---|---|
| fraudulent | Cardholder claims they didn't authorize | IP logs, shipping tracking, customer communication, 3DS data |
| product_not_received | Customer didn't receive goods | Shipping tracking, delivery confirmation, customer communication |
| product_unacceptable | Product was defective/misrepresented | Product description, return policy, customer communication, refund policy |
| duplicate | Customer was charged twice | Duplicate charge documentation, refund of duplicate |
| credit_not_processed | Return was accepted but refund not issued | Refund policy, refund transaction record |
| unrecognized | Customer doesn't recognize the charge | Receipt, customer email, product description |
| subscription_canceled | Subscription canceled but charge continued | Cancellation policy, customer communication, cancellation confirmation |
| insufficient_funds | Customer claims they couldn't afford it | (Rarely winnable) — service date, cancellation policy |
| bank_cannot_process | Bank-side processing issue | Receipt, customer communication |
| general | Catch-all reason | All available evidence |

### 8.4 Decline Codes

| Decline Code | Meaning | HTTP Status |
|---|---|---|
| generic_decline | Card declined for unspecified reason | 402 |
| insufficient_funds | Card has insufficient funds | 402 |
| expired_card | Card has expired | 402 |
| stolen_card | Card reported stolen | 402 |
| lost_card | Card reported lost | 402 |
| invalid_cvc | CVC check failed | 402 |
| invalid_expiry_month | Expiry month invalid | 402 |
| invalid_expiry_year | Expiry year invalid | 402 |
| invalid_number | Card number invalid | 402 |
| incorrect_cvc | CVC incorrect | 402 |
| incorrect_number | Card number incorrect | 402 |
| incorrect_address | Address verification failed | 402 |
| incorrect_zip | ZIP code verification failed | 402 |
| pickup_card | Card issuer says pick up card | 402 |
| transaction_not_allowed | Card doesn't support this transaction | 402 |
| duplicate_transaction | Duplicate transaction detected | 402 |
| card_not_supported | Card type not supported | 402 |
| currency_not_supported | Currency not supported for this card | 402 |
| call_issuer | Card issuer requires phone call | 402 |
| authentication_required | 3DS authentication needed | 402 |

---

## 9. Sources

| URL | Contribution |
|---|---|
| https://docs.stripe.com/api/charges | Charge object definition, creation parameters, capture workflow, all charge fields and constraints |
| https://docs.stripe.com/api/payment_intents | PaymentIntent object definition (extracted partially due to size), confirmation flow, capture method |
| https://docs.stripe.com/payments/paymentintents/lifecycle | Complete PaymentIntent state machine lifecycle table — all 7 states and transitions |
| https://docs.stripe.com/api/customers | Customer object definition, creation/update/delete parameters, field constraints like name (256), email (512) |
| https://docs.stripe.com/api/payment_methods | PaymentMethod object definition, 50+ types, card details, attach/detach workflow |
| https://docs.stripe.com/api/refunds | Refund object, statuses (pending/succeeded/failed/canceled), partial refund rules, reasons enum |
| https://docs.stripe.com/api/disputes | Dispute object, statuses (needs_response, under_review, won, lost, etc.), evidence fields, close/accept workflow |
| https://docs.stripe.com/disputes/how-disputes-work | Full dispute lifecycle — pre-dispute inquiries, fee structure, evidence deadlines, multi-dispute scenarios, late wins |
| https://docs.stripe.com/rate-limits | Rate limits (100/s global, 25/s per endpoint, 1000/hr per PI), concurrent limits, lock timeouts, 429 handling |
| https://docs.stripe.com/api/idempotent_requests | Idempotency key rules (1-255 chars), same-key-same-result, conflict errors |
| https://docs.stripe.com/api/errors | HTTP status codes, error types (402 for declines, 404 for missing resources, 429 for rate limits) |
| https://docs.stripe.com/error-codes | Full list of 100+ error codes including card declines, state errors, validation errors |
| https://docs.stripe.com/currencies | Supported currencies (135+), zero-decimal currency list, minimum charge amounts |
| https://stripe.dev/blog/building-a-mental-model-for-stripe-payments | Mental model overview: tokenization → authorization → capture → settlement, async state management, webhook importance |
| https://docs.stripe.com/api/payment_intents/capture | Capture endpoint details, partial capture, authorization expiry (7 days) |
| https://docs.stripe.com/connect | Connect multi-party payment orchestration (informational — referenced but not modeled in scope) |