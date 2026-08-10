# 1. Direction

A faithful reproduction of the **Stripe Payments API** (the Payment Intents + Customers + Payment Methods + Charges + Refunds + Disputes + Events resource family), filling the gap of a *finance / payments* domain environment with a rich, real-world state machine (the PaymentIntent lifecycle) driven entirely by documented test cards, test payment methods, error codes, and webhook events. All behavior, objects, and parameters trace to `docs.stripe.com/api` (Payment Intents, Customers, Payment Methods, Charges, Refunds, Disputes, Errors, Events) and `docs.stripe.com/testing`.

# 2. Overview

The environment simulates Stripe's server-side REST API (`https://api.stripe.com/v1`). An agent acts as the merchant backend: it creates **Customers**, creates **PaymentMethods** (or uses Stripe's prepackaged `pm_card_*` test methods), creates and confirms **PaymentIntents**, captures/cancels them, inspects the resulting **Charges**, issues **Refunds**, responds to **Disputes**, and reads **Events** (webhook snapshots) to observe asynchronous transitions. The core resource is the **PaymentIntent**, which "guides you through the process of collecting a payment from your customer" and transitions through a documented state machine (`requires_payment_method → requires_confirmation → requires_action → processing → requires_capture → succeeded | canceled`). PaymentIntent confirmation creates a **Charge** (a single money movement attempt); refunds of that charge create **Refund** objects; cards with special test numbers deterministically produce declines, 3DS challenges, disputes, and async refunds, so every branch of the state machine is reachable and verifiable. Source: [Payment Intents API](https://docs.stripe.com/payments/payment-intents), [The PaymentIntent object](https://docs.stripe.com/api/payment_intents/object), [How PaymentIntents work](https://docs.stripe.com/payments/paymentintents/lifecycle).

# 3. Entities

All object IDs use Stripe's real prefixes: `cus_`, `pm_`, `pi_`, `ch_`, `re_`, `du_`, `evt_`, `txn_`. Timestamps are Unix seconds. Amounts are integers in the smallest currency unit. Source for every entity: the corresponding "object" page of the [Stripe API reference](https://docs.stripe.com/api).

## 3.1 Customer
Purpose: represents a customer of the business; used to save payment methods and associate charges. Source: [The Customer object](https://docs.stripe.com/api/customers/object).

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | `cus_` + alphanumeric; unique | Unique identifier. |
| `object` | string | always `"customer"` | Object type. |
| `address` | object \| null | default null | `{city, country, line1, line2, postal_code, state}`. |
| `balance` | integer | default 0 | Current balance (credit/debit applied to invoices). |
| `created` | timestamp | set server-side | Unix seconds. |
| `currency` | string \| null | default null | Currency the customer can be charged in. |
| `default_source` | string \| null | default null | ID of default source (legacy). |
| `delinquent` | boolean | default false | Whether the customer has failed to pay. |
| `description` | string \| null | default null | Arbitrary string. |
| `email` | string \| null | max 512 chars | Customer email. |
| `invoice_prefix` | string | auto-generated (e.g. `"0759376C"`) | Prefix for invoice numbers. |
| `invoice_settings` | object | `{custom_fields: null, default_payment_method: null, footer: null, rendering_options: null}` | Invoice preferences. |
| `livemode` | boolean | always `false` in this env | Test mode. |
| `metadata` | map | ≤50 keys; keys ≤40 chars; values ≤500 chars | Key-value data. |
| `name` | string \| null | max 256 chars | Full name / business name. |
| `next_invoice_sequence` | integer | default 1 | Next invoice number. |
| `phone` | string \| null | max 20 chars | Phone number. |
| `preferred_locales` | array<string> | default [] | Preferred display languages. |
| `shipping` | object \| null | default null | Mailing/shipping address. |
| `tax_exempt` | enum | default `"none"` | `none` \| `exempt` \| `reverse`. |
| `test_clock` | string \| null | default null | Test clock ID (unused in env). |

## 3.2 PaymentMethod
Purpose: "represent your customer's payment instruments" — reusable instrument details (e.g., a card) attachable to a Customer and usable on a PaymentIntent. Source: [The PaymentMethod object](https://docs.stripe.com/api/payment_methods/object), [card example](https://docs.stripe.com/api/payment_methods/list).

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | `pm_` + alphanumeric; unique | Unique identifier. |
| `object` | string | always `"payment_method"` | Object type. |
| `billing_details` | object | `{address:{city,country,line1,line2,postal_code,state}, email, name, phone}` all nullable | Billing info. |
| `card` | object \| null | present when `type=card` | Card details, see below. |
| `created` | timestamp | set server-side | Unix seconds. |
| `customer` | string \| null | null until attached | Customer this PM is saved to. |
| `livemode` | boolean | always `false` | Test mode. |
| `metadata` | map | default {} | Key-value data. |
| `type` | enum | this env: `card` (others listed but out of scope) | PM type; an extra hash matching the type name is included. |
| `allow_redisplay` | enum | default `"unspecified"` | `always` \| `limited` \| `unspecified`. |

`card` sub-hash (verbatim example below in §7): `brand` (`visa`\|`amex`\|`mastercard`\|`discover`\|`jcb`\|`diners`\|`unionpay`\|`unknown`), `checks` (`{address_line1_check, address_postal_code_check, cvc_check}` → `pass`\|`fail`\|`unavailable`\|`unchecked`), `country` (2-letter ISO), `exp_month` (2-digit), `exp_year` (4-digit), `fingerprint`, `funding` (`credit`\|`debit`\|`prepaid`\|`unknown`), `generated_from`, `last4`, `networks` (`{available:[...], preferred:null}`), `three_d_secure_usage` (`{supported:true|false}`), `wallet` (null). Source: [PaymentMethod card object](https://docs.stripe.com/api/payment_methods/object#payment_method_object-card).

## 3.3 PaymentIntent
Purpose: "guides you through the process of collecting a payment from your customer… creates at most one successful charge." Source: [The PaymentIntent object](https://docs.stripe.com/api/payment_intents/object).

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | `pi_` + alphanumeric; unique | Unique identifier. |
| `object` | string | always `"payment_intent"` | Object type. |
| `amount` | integer | required; positive; min $0.50 USD equivalent; ≤ 8 digits | Amount to collect, in smallest currency unit. |
| `amount_capturable` | integer | derived | Amount that can still be captured. |
| `amount_received` | integer | derived | Amount collected so far. |
| `amount_details` | object | default `{"tip": {}}` | Amount breakdown. |
| `automatic_payment_methods` | object \| null | `{enabled: bool, allow_redirects: "always"\|"never"\|null}` | Auto-enable compatible PMs from Dashboard. |
| `canceled_at` | timestamp \| null | null until canceled | When canceled. |
| `cancellation_reason` | enum \| null | user: `duplicate`, `fraudulent`, `requested_by_customer`, `abandoned`; internal: `failed_invoice`, `void_invoice`, `automatic`, `expired` | Why canceled. |
| `capture_method` | enum | default `"automatic"` | `automatic` \| `automatic_async` \| `manual`. |
| `client_secret` | string | `pi_..._secret_...` | Secret for client-side completion. |
| `confirmation_method` | enum | default `"automatic"` | `automatic` \| `manual`. |
| `created` | timestamp | set server-side | Unix seconds. |
| `currency` | enum | required; supported ISO code lowercase | Charge currency. |
| `customer` | string \| null | default null | Owning Customer ID. |
| `description` | string \| null | default null | Arbitrary string. |
| `last_payment_error` | error object \| null | cleared on update | Error from previous confirmation. |
| `latest_charge` | string \| null | null until first confirmation attempt | Latest Charge ID. |
| `livemode` | boolean | always `false` | Test mode. |
| `metadata` | map | default {} | Key-value data. |
| `next_action` | object \| null | present only in `requires_action` | `{type, redirect_to_url?, use_stripe_sdk?}` — see §7. |
| `payment_method` | string \| null | default null | PaymentMethod to use. |
| `payment_method_options` | object | e.g. `{card: {installments:null, mandate_options:null, network:null, request_three_d_secure:"automatic"}, link:{persistent_token:null}}` | PM-specific options. |
| `payment_method_types` | array<string> | default `["card"]` (or auto from `automatic_payment_methods`) | Allowed PM types. |
| `processing` | object \| null | null until async processing | Processing state for async PMs. |
| `receipt_email` | string \| null | default null | Receipt recipient. |
| `review` | string \| null | default null | Radar review ID. |
| `setup_future_usage` | enum \| null | `on_session` \| `off_session` | Save PM for future use. |
| `shipping` | object \| null | default null | Shipping info. |
| `source` | string \| null | default null | Legacy source ID. |
| `statement_descriptor` | string \| null | ≤22 chars; no `<>'"*`; not all digits; non-card only | Statement text for non-card charges. |
| `statement_descriptor_suffix` | string \| null | same limits; card charges only | Dynamic suffix appended to account prefix. |
| `status` | enum | see lifecycle §5 | `requires_payment_method`, `requires_confirmation`, `requires_action`, `processing`, `requires_capture`, `canceled`, `succeeded`. |
| `transfer_data` / `transfer_group` | object \| string \| null | default null (Connect-only) | Connect fields, always null in env. |

## 3.4 Charge
Purpose: "represents a single attempt to move money into your Stripe account. PaymentIntent confirmation is the most common way to create Charges." Source: [The Charge object](https://docs.stripe.com/api/charges/object).

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | `ch_` + alphanumeric; unique | Unique identifier. |
| `object` | string | always `"charge"` | Object type. |
| `amount` | integer | positive | Amount attempted, smallest unit. |
| `amount_captured` | integer | derived | Captured portion. |
| `amount_refunded` | integer | derived, default 0 | Refunded portion. |
| `balance_transaction` | string \| null | `txn_...` | Balance impact ID. |
| `billing_details` | object | `{address, email, name, phone}` | Billing info at transaction time. |
| `calculated_statement_descriptor` | string \| null | e.g. `"Stripe"` | Final computed descriptor. |
| `captured` | boolean | default true | Whether captured. |
| `created` | timestamp | set server-side | Unix seconds. |
| `currency` | enum | supported ISO code | Charge currency. |
| `customer` | string \| null | default null | Customer ID. |
| `description` | string \| null | default null | Arbitrary string. |
| `disputed` | boolean | default false | Whether disputed. |
| `failure_code` / `failure_message` | string \| null | null when succeeded | Failure details. |
| `fraud_details` | object | default {} | Radar fraud info. |
| `livemode` | boolean | always `false` | Test mode. |
| `metadata` | map | default {} | Key-value data (copied from PI at creation). |
| `outcome` | object \| null | e.g. `{network_status:"approved_by_network", reason:null, risk_level:"normal", risk_score:32, seller_message:"Payment complete.", type:"authorized"}` | Authorization outcome. |
| `paid` | boolean | derived | Whether paid. |
| `payment_intent` | string \| null | `pi_...` | Creating PaymentIntent. |
| `payment_method` | string | `pm_...` or `card_...` | PM used. |
| `payment_method_details` | object \| null | `{type:"card", card:{brand, checks, country, exp_month, exp_year, fingerprint, funding, last4, network, three_d_secure, wallet}}` | PM details at transaction time. |
| `receipt_email` / `receipt_number` / `receipt_url` | string \| null | null in test mode | Receipt fields. |
| `refunded` | boolean | derived | True only when fully refunded. |
| `status` | enum | `succeeded` \| `pending` \| `failed` | Payment status. |
| `statement_descriptor` / `statement_descriptor_suffix` | string \| null | see limits in §3.3 | Statement fields. |

## 3.5 Refund
Purpose: "allow you to refund a previously created charge that isn't refunded yet." Source: [The Refund object](https://docs.stripe.com/api/refunds/object).

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | `re_` + alphanumeric; unique | Unique identifier. |
| `object` | string | always `"refund"` | Object type. |
| `amount` | integer | positive; ≤ remaining unrefunded on charge | Amount refunded, smallest unit. |
| `balance_transaction` | string \| null | `txn_...` | Balance impact. |
| `charge` | string | `ch_...` | Charged that is refunded. |
| `created` | timestamp | set server-side | Unix seconds. |
| `currency` | enum | supported ISO code | Refund currency. |
| `destination_details` | object \| null | e.g. `{type:"card", card:{reference, reference_status, reference_type:"acquirer_reference_number", type:"refund"}}` | Destination detail. |
| `failure_reason` | string \| null | null unless failed | Why refund failed. |
| `metadata` | map | default {} | Key-value data. |
| `payment_intent` | string \| null | `pi_...` | Refunded PaymentIntent. |
| `reason` | enum \| null | user: `duplicate`, `fraudulent`, `requested_by_customer`; internal: `expired_uncaptured_charge` | Refund reason. |
| `receipt_number` | string \| null | default null | Receipt number. |
| `status` | enum | `pending` \| `requires_action` \| `succeeded` \| `failed` \| `canceled` | Refund status (async for some cards, see §5). |

## 3.6 Dispute
Purpose: "occurs when a customer questions your charge with their card issuer. When this happens, you have the opportunity to respond… with evidence." Source: [The Dispute object](https://docs.stripe.com/api/disputes/object).

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | `du_` + alphanumeric; unique | Unique identifier. |
| `object` | string | always `"dispute"` | Object type. |
| `amount` | integer | disputed amount | Usually the charge amount. |
| `balance_transactions` | array | default [] | Balance impact list. |
| `charge` | string | `ch_...` | Disputed charge. |
| `created` | timestamp | set server-side | Unix seconds. |
| `currency` | enum | supported ISO code | Dispute currency. |
| `evidence` | object | all-null hash (see §7) | Evidence fields for response. |
| `evidence_details` | object | `{due_by, has_evidence:false, past_due:false, submission_count:0}` | Response deadline & status. |
| `is_charge_refundable` | boolean | default true | Whether charge can be refunded. |
| `livemode` | boolean | always `false` | Test mode. |
| `metadata` | map | default {} | Key-value data. |
| `payment_intent` | string \| null | `pi_...` | Disputed PaymentIntent. |
| `reason` | enum | see §6.6 | Cardholder's stated reason. |
| `status` | enum | `warning_needs_response`, `warning_under_review`, `warning_closed`, `needs_response`, `under_review`, `won`, `lost`, `prevented` | Dispute state. |

## 3.7 Event (webhook snapshot)
Purpose: represents an event Stripe sends to webhook endpoints when objects change; agents poll these to observe async transitions. Source: [Types of events](https://docs.stripe.com/api/events/types), [The Event object](https://docs.stripe.com/api/events/object).

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | `evt_` + alphanumeric; unique | Unique identifier. |
| `object` | string | always `"event"` | Object type. |
| `api_version` | string | e.g. `"2025-03-31.basil"` | API version. |
| `created` | timestamp | set server-side | Unix seconds. |
| `data` | object | `{object: <the changed resource>, previous_attributes: {...}\|null}` | Event payload. |
| `livemode` | boolean | always `false` | Test mode. |
| `pending_webhooks` | integer | default 0 | Number of pending webhook deliveries. |
| `request` | object \| null | `{id: "req_...", idempotency_key: ...\|null}` | Originating request. |
| `type` | enum | see §6.7 | Event type (`resource.event` naming). |

## 3.8 BalanceTransaction (derived, minimal)
Purpose: "describes the impact of this charge on your account balance"; minted for charges and refunds so `balance_transaction` IDs resolve. Source: [Balance Transactions API](https://docs.stripe.com/api/balance_transactions). Minimal fields: `id` (`txn_...`), `object` (`"balance_transaction"`), `amount` (integer; negative for refunds), `currency`, `created`, `description` (nullable), `fee` (integer, default 0), `net` (integer = amount − fee), `status` (`pending`\|`available`), `type` (`charge`\|`refund`\|`payout`\|...). The env only needs to mint and return these two fields' presence in Charge/Refund responses; a `retrieve_balance_transaction` tool is included for completeness.

# 4. Tools

Every tool maps to a real Stripe REST endpoint; method + path given. Auth is a test-mode API key (`sk_test_...`); idempotency keys are honored on all `POST` (see §5). All list endpoints return the list envelope `{object:"list", url, has_more, data}`; all creates/updates return the full object; all errors return the error envelope (§7.8).

## 4.1 Customers
| Tool | Endpoint | Parameters | Behavior / Return / Errors |
|---|---|---|---|
| `create_customer` | POST /v1/customers | `name`, `email` (≤512), `description`, `phone` (≤20), `address` {line1,line2,city,state,postal_code,country}, `shipping`, `metadata`, `payment_method` (attach on create), `balance`, `tax_exempt` | Creates a Customer; returns the Customer object. Errors: `invalid_request_error` on bad params (source: [Create a customer](https://docs.stripe.com/api/customers/create)). |
| `retrieve_customer` | GET /v1/customers/:id | `id` | Returns the Customer. 404 `resource_missing` if not found. |
| `update_customer` | POST /v1/customers/:id | any create param | Returns updated Customer. |
| `delete_customer` | DELETE /v1/customers/:id | `id` | Returns `{id, object:"customer", deleted:true}`. 404 if missing. |
| `list_customers` | GET /v1/customers | `limit` (1–100, default 10), `starting_after`, `ending_before`, `email`, `created[gt/gte/lt/lte]` | Returns list envelope of Customers, most recent first. |

## 4.2 PaymentMethods
| Tool | Endpoint | Parameters | Behavior / Return / Errors |
|---|---|---|---|
| `create_payment_method` | POST /v1/payment_methods | `type` (required; `card` in env), `card[number]`, `card[exp_month]`, `card[exp_year]`, `card[cvc]`, `billing_details[name/email/phone/address]`, `metadata` | Tokenizes a card; returns a PaymentMethod. Card number determines brand/last4/fingerprint and outcome behavior (§5.3). Errors: `invalid_request_error` for invalid number/expiry/CVC (e.g. Luhn-failing `4242424242424241` → `incorrect_number`). Source: [Create a PaymentMethod](https://docs.stripe.com/api/payment_methods/create). |
| `retrieve_payment_method` | GET /v1/payment_methods/:id | `id` | Returns PaymentMethod; 404 if missing. |
| `update_payment_method` | POST /v1/payment_methods/:id | `billing_details`, `metadata` | Returns updated PaymentMethod. |
| `list_payment_methods` | GET /v1/payment_methods | `type` (e.g. `card`), `customer` (required when listing a customer's), `limit`, `starting_after`, `ending_before` | List envelope. Source: [List PaymentMethods](https://docs.stripe.com/api/payment_methods/list). |
| `attach_payment_method` | POST /v1/payment_methods/:id/attach | `id`, `customer` (required) | Sets `customer` on the PM; returns it. Error if already attached to a different customer. Source: [Attach](https://docs.stripe.com/api/payment_methods/attach). |
| `detach_payment_method` | POST /v1/payment_methods/:id/detach | `id` | Clears `customer` (card PMs are not deleted); returns PM. Emits `payment_method.detached`. Source: [Detach](https://docs.stripe.com/api/payment_methods/detach). |

Prepackaged test PMs (`pm_card_visa`, `pm_card_declined`, …) may be passed directly to `payment_method` on create/confirm — the env must materialize them on demand with the documented card details (§6.2). Source: [Test cards / prepackaged PaymentMethods](https://docs.stripe.com/testing).

## 4.3 PaymentIntents
| Tool | Endpoint | Parameters | Behavior / Return / Errors |
|---|---|---|---|
| `create_payment_intent` | POST /v1/payment_intents | `amount` (required), `currency` (required), `payment_method_types[]`, `automatic_payment_methods[enabled]`, `automatic_payment_methods[allow_redirects]`, `capture_method`, `confirmation_method`, `customer`, `description`, `metadata`, `receipt_email`, `setup_future_usage`, `shipping`, `statement_descriptor`, `statement_descriptor_suffix`, `payment_method`, `confirm` (bool, default false), and if `confirm=true` also `off_session`, `return_url`, `error_on_requires_action`, `use_stripe_sdk` | Returns PaymentIntent with `status=requires_payment_method` (or transitions per confirm when `confirm=true`). Errors: `invalid_request_error` for missing amount/currency or unsupported currency. Source: [Create a PaymentIntent](https://docs.stripe.com/api/payment_intents/create). |
| `retrieve_payment_intent` | GET /v1/payment_intents/:id | `id` | Returns PaymentIntent; 404 if missing. |
| `update_payment_intent` | POST /v1/payment_intents/:id | amount, currency, description, metadata, payment_method, receipt_email, setup_future_usage, shipping, statement_descriptor(_suffix) | Updates without confirming; clearing `last_payment_error`; updating `payment_method` requires re-confirmation. Source: [Update](https://docs.stripe.com/api/payment_intents/update). |
| `list_payment_intents` | GET /v1/payment_intents | `limit`, `starting_after`, `ending_before`, `customer`, `created[...]` | List envelope, newest first. |
| `confirm_payment_intent` | POST /v1/payment_intents/:id/confirm | `id`, `payment_method`, `return_url`, `use_stripe_sdk`, `off_session`, `error_on_requires_action`, `capture_method`, `mandate_data`, `metadata` | Attempts payment; see §5.2 for the full transition table. Returns resulting PaymentIntent, or an error envelope embedding `payment_intent` on decline. Source: [Confirm a PaymentIntent](https://docs.stripe.com/api/payment_intents/confirm). |
| `cancel_payment_intent` | POST /v1/payment_intents/:id/cancel | `id`, `cancellation_reason` (`duplicate`\|`fraudulent`\|`requested_by_customer`\|`abandoned`) | Sets `status=canceled`, sets `canceled_at`, `cancellation_reason`; refunds remaining `amount_capturable` if `requires_capture`; returns PaymentIntent. Errors (`invalid_request_error`/`canceled` state) if not cancelable. Source: [Cancel](https://docs.stripe.com/api/payment_intents/cancel). |
| `capture_payment_intent` | POST /v1/payment_intents/:id/capture | `id`, `amount_to_capture` (≤ `amount_capturable`; default full), `statement_descriptor(_suffix)`, `metadata` | Only valid when `status=requires_capture`; returns PaymentIntent with `status=succeeded`, `amount_received=amount_to_capture`. Errors if not capturable or invalid amount. Source: [Capture](https://docs.stripe.com/api/payment_intents/capture). |

## 4.4 Charges (read-only in this env; creation is via PI confirmation)
| Tool | Endpoint | Parameters | Behavior / Return / Errors |
|---|---|---|---|
| `retrieve_charge` | GET /v1/charges/:id | `id` | Returns Charge; 404 if missing. |
| `list_charges` | GET /v1/charges | `customer`, `payment_intent`, `limit`, `starting_after`, `ending_before`, `created[...]` | List envelope. Source: [List all charges](https://docs.stripe.com/api/charges/list). |

## 4.5 Refunds
| Tool | Endpoint | Parameters | Behavior / Return / Errors |
|---|---|---|---|
| `create_refund` | POST /v1/refunds | `charge` (or `payment_intent`), `amount` (≤ remaining unrefunded), `reason` (`duplicate`\|`fraudulent`\|`requested_by_customer`), `metadata`, `instructions_email` | Refunds the charge; increments `charge.amount_refunded`; sets `refunded=true` when fully refunded; returns Refund (immediate `succeeded`, or async `pending`/`failed` for special cards, §5.5). Errors: `invalid_request_error` if already fully refunded or amount exceeds remaining. Source: [Create a refund](https://docs.stripe.com/api/refunds/create). |
| `retrieve_refund` | GET /v1/refunds/:id | `id` | Returns Refund. |
| `update_refund` | POST /v1/refunds/:id | `metadata` | Returns updated Refund. |
| `list_refunds` | GET /v1/refunds | `charge`, `payment_intent`, `limit`, `starting_after`, `ending_before` | List envelope. |
| `cancel_refund` | POST /v1/refunds/:id/cancel | `id` | Cancels a `pending` refund (only async-pending card refunds are cancelable); sets `status=canceled`. Errors if not cancelable. Source: [Cancel a refund](https://docs.stripe.com/api/refunds/cancel), [Testing async refunds](https://docs.stripe.com/testing). |

## 4.6 Disputes
| Tool | Endpoint | Parameters | Behavior / Return / Errors |
|---|---|---|---|
| `retrieve_dispute` | GET /v1/disputes/:id | `id` | Returns Dispute; 404 if missing. |
| `update_dispute` | POST /v1/disputes/:id | `evidence[uncategorized_text]` (and other evidence fields), `submit` (bool, default true) | Stages/submits evidence; when submitted, `status` → `under_review`; outcome simulated per evidence string (§5.6). Returns Dispute. Source: [Update a dispute](https://docs.stripe.com/api/disputes/update). |
| `list_disputes` | GET /v1/disputes | `charge`, `payment_intent`, `limit`, `starting_after`, `ending_before`, `created[...]` | List envelope. |
| `close_dispute` | POST /v1/disputes/:id/close | `id` | Closes an inquiry (`warning_needs_response` → `warning_closed`). Source: [Close a dispute](https://docs.stripe.com/api/disputes/close). |

## 4.7 Events & Balance
| Tool | Endpoint | Parameters | Behavior / Return / Errors |
|---|---|---|---|
| `list_events` | GET /v1/events | `type`, `created[...]`, `limit`, `starting_after`, `ending_before` | List envelope of Event objects (newest first). Source: [List events](https://docs.stripe.com/api/events/list). |
| `retrieve_event` | GET /v1/events/:id | `id` | Returns Event; 404 if missing. |
| `retrieve_balance_transaction` | GET /v1/balance_transactions/:id | `id` | Returns BalanceTransaction; 404 if missing. Source: [Balance Transactions](https://docs.stripe.com/api/balance_transactions). |

# 5. State & Rules

## 5.1 PaymentIntent lifecycle (the core state machine)
States and transitions, verbatim from [How PaymentIntents work](https://docs.stripe.com/payments/paymentintents/lifecycle) and [The PaymentIntent object](https://docs.stripe.com/api/payment_intents/object#payment_intent_object-status):

- `requires_payment_method` — initial state after create. Attach/assign a payment method, or confirm with one.
- `requires_confirmation` — PM attached but not confirmed (most integrations skip this by confirming with the PM).
- `requires_action` — customer must complete an action (3DS, redirect). `next_action` is populated.
- `processing` — async payment method (bank debit, voucher) in flight; result unknown.
- `requires_capture` — confirmed with `capture_method=manual`; funds authorized, not captured.
- `succeeded` — payment complete; funds available.
- `canceled` — canceled before terminal state; releases held funds; irreversible.

**Transition rules (from [Confirm a PaymentIntent](https://docs.stripe.com/api/payment_intents/confirm)):**
1. `confirm` with no required auth + `capture_method=automatic` → `succeeded`, `latest_charge` created, `amount_received=amount`.
2. `confirm` with no required auth + `capture_method=manual` → `requires_capture` with `amount_capturable=amount`.
3. `confirm` with card requiring 3DS → `requires_action` with `next_action`. For `confirmation_method=automatic`, after the (simulated) customer completes 3DS the PI moves on automatically; for `confirmation_method=manual`, after 3DS completes the PI returns to `requires_confirmation` and the server must re-confirm explicitly.
4. `confirm` declined (card error) → PI returns to `requires_payment_method`, `last_payment_error` populated, `payment_intent.payment_failed` event fires.
5. `cancel` allowed from `requires_payment_method`, `requires_confirmation`, `requires_action`, `requires_capture` (and `processing` only for bank-debit PMs). After cancel, "no additional charges are made… and any operations on the PaymentIntent fail with an error."
6. Confirmation limit: "There is a variable upper limit on how many times a PaymentIntent can be confirmed. After this limit is reached, any further calls… transition the PaymentIntent to the `canceled` state." (Env: implement a fixed documented-ish cap, e.g. 10 attempts.)
7. Uncaptured PIs auto-cancel 7 days after creation (`cancellation_reason=expired`) — [Capture a PaymentIntent](https://docs.stripe.com/api/payment_intents/capture).
8. "A PaymentIntent… ultimately creates at most one successful charge"; retries create multiple Charge objects, but only the successful one counts (`amount_received` reflects it).

## 5.2 Simulation of external actors (required for a single-agent env)
Because Stripe's real flow relies on the customer (Stripe.js, 3DS, redirects) and card networks, the env must deterministically simulate them:
- **3DS challenge**: confirm with a 3DS-requiring card → `requires_action` + `next_action`; the env then simulates the customer completing the challenge (a short tick or an explicit "advance time" step), transitioning per rule 3 above and firing `payment_intent.requires_action` then `payment_intent.succeeded` (or `payment_intent.payment_failed` for card `4000008400001629` "3DS succeeded then declined").
- **Async payment methods / delayed notification**: after `processing`, after a delay, the PI moves to `succeeded` or back to `requires_payment_method` (`payment_intent.processing`, then `payment_intent.succeeded` / `payment_intent.payment_failed`). Source: [Testing async payment methods](https://docs.stripe.com/testing).
- **Disputes**: after a charge succeeds with a dispute test card, a Dispute is created asynchronously (`charge.dispute.created`), see §5.6.
- **Async refunds**: special cards create `pending` → `succeeded` / `failed` refunds with `refund.updated` / `refund.failed` events (§5.5).

## 5.3 Card test-number resolution
When a `card[number]` is tokenized (or a `pm_card_*` is used), the env resolves brand, `last4`, `fingerprint`, `country`, `funding`, `exp_month/year` from the number, and registers the card's **outcome behavior** from the official table (§6.1): success, specific decline code, 3DS-required, dispute-triggering, async refund behavior, or Radar-blocked. Note: "You can't attach cards that simulate issuer declines to a Customer object" ([Test card numbers](https://docs.stripe.com/testing)).

## 5.4 Cross-entity rules
- Amounts are positive integers in the smallest currency unit; min charge ≈ $0.50 USD equivalent; max 8 digits ([The PaymentIntent object](https://docs.stripe.com/api/payment_intents/object)).
- `capture` amount ≤ `amount_capturable`; `refund` amount ≤ `amount − amount_refunded`; fully-refunded charges can't be refunded again ([Create a refund](https://docs.stripe.com/api/refunds/create)).
- A PaymentMethod attached to Customer A cannot be used on a PaymentIntent for Customer B ([The PaymentIntent object](https://docs.stripe.com/api/payment_intents/object)).
- `setup_future_usage` (`on_session`/`off_session`) attaches the PM to the Customer after confirmation completes ([setup_future_usage](https://docs.stripe.com/api/payment_intents/object#payment_intent_object-setup_future_usage)).
- `statement_descriptor` (non-card) vs `statement_descriptor_suffix` (card) — setting the wrong one for a card charge returns an error; 22-char limit; forbidden chars `<>'"*`; not all digits ([Statement descriptors](https://docs.stripe.com/get-started/account/statement-descriptors)).
- Metadata: ≤50 keys, keys ≤40 chars, values ≤500 chars, no `[` `]` in keys ([Metadata](https://docs.stripe.com/api/metadata)).
- When a PI creates a charge, PI metadata is copied to the charge; later PI metadata updates don't change existing charges ([Storing information in metadata](https://docs.stripe.com/payments/payment-intents/creating-payment-intents#storing-information-in-metadata)).
- Idempotency: `Idempotency-Key` header on POST requests; server caches the first response (status+body) for the key for ≥24h and replays it; reusing a key with different params → `idempotency_error` (HTTP 409). Source: [Idempotent requests](https://docs.stripe.com/api/idempotent_requests).
- HTTP statuses: 200 OK; 400 bad request; 401 unauthorized; 402 request failed (card declined); 403 forbidden; 404 not found; 409 conflict; 429 too many requests; 5xx server errors ([Errors](https://docs.stripe.com/api/errors)).

## 5.5 Refund lifecycle
`create_refund` normally returns `status=succeeded` immediately. Exceptions ([Testing](https://docs.stripe.com/testing)):
- Card `4000000000007726` (async success): refund starts `pending`, then becomes `succeeded` (fires `refund.created`, `refund.updated`).
- Card `4000000000005126` (async failure): refund starts `succeeded`, then becomes `failed` (fires `refund.failed`).
- `pending` refunds are cancelable within a simulated window (`POST /v1/refunds/:id/cancel` → `status=canceled`).

## 5.6 Dispute lifecycle
- Triggered automatically by dispute test cards after charge success: `status=needs_response` (or `warning_needs_response` for inquiry cards), `evidence_details.due_by` set (env default: 7 days from creation, matching typical network timelines; the docs example shows a due-by ~19 days out — either is acceptable as long as `due_by` is surfaced), `has_evidence=false`, `submission_count=0`. Events: `charge.dispute.created`, then `charge.dispute.updated`.
- `update_dispute` with `evidence[uncategorized_text]=winning_evidence` → eventually `won`; `losing_evidence` → `lost`; `escalate_inquiry_evidence` (on inquiry) → upgrade to full dispute then `lost`. When evidence submitted: `status=under_review`, `submission_count+=1`, `has_evidence=true`. Source: [Testing disputes / evidence](https://docs.stripe.com/testing).
- Status flow: `needs_response → under_review → won|lost`; inquiry flow: `warning_needs_response → warning_under_review → warning_closed` (or escalate → full dispute). Source: [The Dispute object](https://docs.stripe.com/api/disputes/object).

## 5.7 Webhook events the env must emit (observable via list/retrieve events)
`payment_intent.created`, `payment_intent.amount_capturable_updated`, `payment_intent.processing`, `payment_intent.succeeded`, `payment_intent.payment_failed`, `payment_intent.requires_action`, `payment_intent.canceled`, `charge.succeeded`, `charge.refunded`, `charge.expired`, `charge.dispute.created`, `charge.dispute.updated`, `charge.dispute.closed`, `refund.created`, `refund.updated`, `refund.failed`, `customer.created`, `customer.updated`, `customer.deleted`, `payment_method.attached`, `payment_method.detached`. Source: [Types of events](https://docs.stripe.com/api/events/types) (all listed there).

# 6. Reference Data

## 6.1 Test cards — outcomes (source: [Test card numbers](https://docs.stripe.com/testing))
| Description | Number | Error code / behavior |
|---|---|---|
| Visa success | `4242424242424242` | succeeds; 3DS-capable but unregistered |
| Visa debit success | `4000056655665556` | succeeds |
| Mastercard success | `5555555555554444` | succeeds |
| Mastercard 2-series | `2223003122003222` | succeeds |
| Amex success | `378282246310005` | succeeds; 4-digit CVC; 3DS-unsupported |
| Discover success | `6011111111111117` | succeeds |
| JCB success | `3566002020360505` | succeeds |
| Generic decline | `4000000000000002` | `card_declined` / `generic_decline` |
| Insufficient funds | `4000000000009995` | `card_declined` / `insufficient_funds` |
| Lost card | `4000000000009987` | `card_declined` / `lost_card` |
| Stolen card | `4000000000009979` | `card_declined` / `stolen_card` |
| Expired card | `4000000000000069` | `expired_card` |
| Incorrect CVC | `4000000000000127` | `incorrect_cvc` |
| Processing error | `4000000000000119` | `processing_error` |
| Incorrect number | `4242424242424241` | `incorrect_number` (fails Luhn) |
| Card velocity exceeded | `4000000000006975` | `card_declined` / `card_velocity_exceeded` |
| Attaches, then declines | `4000000000000341` | attach ok, charge fails |
| Always blocked (Radar) | `4100000000000019` | blocked, `card_error` fraud |
| Highest risk | `4000000000004954` | risk_level highest; may be blocked |
| CVC check fail | `4000000000000101` | CVC check fails |
| Postal check fail | `4000000000000036` | postal check fails |
| Fraud dispute | `4000000000000259` | charge succeeds, then disputed (fraudulent) |
| Product not received | `4000000000002685` | charge succeeds, then disputed |
| Inquiry | `4000000000001976` | charge succeeds, then inquiry |
| Early fraud warning | `4000000000005423` | EFW only |
| Async refund success | `4000000000007726` | refund `pending` → `succeeded` |
| Async refund failure | `4000000000005126` | refund `succeeded` → `failed` |
| Bypass pending balance | `4000000000000077` | funds available immediately |

## 6.2 3DS test cards (source: [Testing 3DS](https://docs.stripe.com/testing))
| Description | Number | Behavior |
|---|---|---|
| Requires 3DS (IE) | `4000000000003220` | 3DS required; success after auth |
| Requires 3DS (US) | `4000008400000027` | 3DS required; success after auth |
| Requires 3DS, declines after auth | `4000008400001629` | 3DS then `card_declined` |
| Requires 3DS, lookup error | `4000008400001280` | 3DS lookup fails; `card_declined` |
| Authenticate w/o setup | `4000002500003155` | off-session requires 3DS unless set up; on-session always requires 3DS |
| Always authenticate | `4000002760003184` | 3DS required for all transactions |
| Set up, off-session OK | `4000003800000446` | off-session succeeds; on-session requires 3DS |
| 3DS then insufficient funds | `4000008260003178` | auth required; always `insufficient_funds` |
| 3DS frictionless | `4000000032200000` | 3DS required; frictionless success |

## 6.3 Prepackaged test PaymentMethods (source: [Testing](https://docs.stripe.com/testing), "test code" section)
`pm_card_visa`, `pm_card_visa_debit`, `pm_card_mastercard`, `pm_card_mastercard_debit`, `pm_card_amex`, `pm_card_amex_three_d_secure`, `pm_card_discover`, `pm_card_diners`, `pm_card_jcb`, `pm_card_unionpay`, `pm_card_chargeDeclined`, `pm_card_visa_chargeDeclined`, `pm_card_declined`, `pm_card_avsFail`, `pm_card_cvcCheckFail`, `pm_card_expired`, `pm_card_processingError`, `pm_card_threeDSecure2Required`. Each resolves to the same card/brand/last4 and outcome as its number (§6.1/§6.2), with `last4` matching the printed suffix (e.g. `pm_card_visa` → Visa `4242`).

## 6.4 Supported currencies (sample; source: [Currencies](https://docs.stripe.com/currencies))
`usd` (2dp), `eur` (2dp), `gbp` (2dp), `cad` (2dp), `aud` (2dp), `nzd` (2dp), `sgd` (2dp), `hkd` (2dp), `chf` (2dp), `dkk` (2dp), `nok` (2dp), `sek` (2dp), `mxn` (2dp), `brl` (2dp), `inr` (2dp), `jpy` (zero-decimal), `krw` (zero-decimal). Amounts are in the smallest unit (e.g. `jpy` amount 100 = ¥100).

## 6.5 Cancellation reasons (source: [The PaymentIntent object](https://docs.stripe.com/api/payment_intents/object#payment_intent_object-cancellation_reason))
User-provided on cancel: `duplicate`, `fraudulent`, `requested_by_customer`, `abandoned`. System-generated: `failed_invoice`, `void_invoice`, `automatic`, `expired`.

## 6.6 Dispute reasons (source: [The Dispute object](https://docs.stripe.com/api/disputes/object#dispute_object-reason))
`bank_cannot_process`, `check_returned`, `credit_not_processed`, `customer_initiated`, `debit_not_authorized`, `duplicate`, `fraudulent`, `general`, `incorrect_account_details`, `insufficient_funds`, `noncompliant`, `product_not_received`, `product_unacceptable`, `subscription_canceled`, `unrecognized`.

## 6.7 Core webhook event types (source: [Types of events](https://docs.stripe.com/api/events/types))
`payment_intent.created`, `payment_intent.amount_capturable_updated`, `payment_intent.processing`, `payment_intent.succeeded`, `payment_intent.payment_failed`, `payment_intent.requires_action`, `payment_intent.canceled`, `charge.succeeded`, `charge.refunded`, `charge.expired`, `charge.dispute.created`, `charge.dispute.updated`, `charge.dispute.closed`, `refund.created`, `refund.updated`, `refund.failed`, `customer.created`, `customer.updated`, `customer.deleted`, `payment_method.attached`, `payment_method.detached`.

## 6.8 Error codes & decline codes (sources: [Errors](https://docs.stripe.com/api/errors), [Test cards](https://docs.stripe.com/testing), [Declines](https://docs.stripe.com/declines))
Error types: `api_error`, `card_error`, `idempotency_error`, `invalid_request_error`. Error codes used by env: `card_declined`, `expired_card`, `incorrect_cvc`, `incorrect_number`, `processing_error`, `amount_too_large`, `amount_too_small`, `authentication_required`, `resource_missing`, `invalid_request_error`. Decline codes (for `card_declined`): `generic_decline`, `insufficient_funds`, `lost_card`, `stolen_card`, `card_velocity_exceeded`.

# 7. Response Examples

## 7.1 Create a PaymentIntent (verbatim from [Create a PaymentIntent](https://docs.stripe.com/api/payment_intents/create))
```json
{
  "id": "pi_3MtwBwLkdIwHu7ix28a3tqPa",
  "object": "payment_intent",
  "amount": 2000,
  "amount_capturable": 0,
  "amount_details": { "tip": {} },
  "amount_received": 0,
  "application": null,
  "application_fee_amount": null,
  "automatic_payment_methods": { "enabled": true },
  "canceled_at": null,
  "cancellation_reason": null,
  "capture_method": "automatic",
  "client_secret": "pi_3MtwBwLkdIwHu7ix28a3tqPa_secret_YrKJUKribcBjcG8HVhfZluoGH",
  "confirmation_method": "automatic",
  "created": 1680800504,
  "currency": "usd",
  "customer": null,
  "description": null,
  "last_payment_error": null,
  "latest_charge": null,
  "livemode": false,
  "metadata": {},
  "next_action": null,
  "on_behalf_of": null,
  "payment_method": null,
  "payment_method_options": {
    "card": { "installments": null, "mandate_options": null, "network": null, "request_three_d_secure": "automatic" },
    "link": { "persistent_token": null }
  },
  "payment_method_types": ["card", "link"],
  "processing": null,
  "receipt_email": null,
  "review": null,
  "setup_future_usage": null,
  "shipping": null,
  "source": null,
  "statement_descriptor": null,
  "statement_descriptor_suffix": null,
  "status": "requires_payment_method",
  "transfer_data": null,
  "transfer_group": null
}
```

## 7.2 Confirm a PaymentIntent → succeeded (verbatim from [Confirm a PaymentIntent](https://docs.stripe.com/api/payment_intents/confirm))
Request: `POST /v1/payment_intents/pi_.../confirm` with `payment_method=pm_card_visa`, `return_url=https://www.example.com`.
```json
{
  "id": "pi_3MtweELkdIwHu7ix0Dt0gF2H",
  "object": "payment_intent",
  "amount": 2000,
  "amount_capturable": 0,
  "amount_received": 2000,
  "application": null,
  "application_fee_amount": null,
  "automatic_payment_methods": { "enabled": true },
  "canceled_at": null,
  "cancellation_reason": null,
  "capture_method": "automatic",
  "client_secret": "pi_3MtweELkdIwHu7ix0Dt0gF2H_secret_ALlpPMIZse0ac8YzPxkMkFgGC",
  "confirmation_method": "automatic",
  "created": 1680802258,
  "currency": "usd",
  "customer": null,
  "description": null,
  "last_payment_error": null,
  "latest_charge": "ch_3MtweELkdIwHu7ix05lnLAFd",
  "livemode": false,
  "metadata": {},
  "next_action": null,
  "payment_method": "pm_1MtweELkdIwHu7ixxrsejPtG",
  "payment_method_types": ["card", "link"],
  "processing": null,
  "receipt_email": null,
  "review": null,
  "setup_future_usage": null,
  "shipping": null,
  "source": null,
  "statement_descriptor": null,
  "statement_descriptor_suffix": null,
  "status": "succeeded",
  "transfer_data": null,
  "transfer_group": null
}
```

## 7.3 Confirm → requires_action (3DS) — assembled from documented `next_action` fields
`next_action` is "present… [when] the customer [must] fulfill a payment using the provided source", with `type` one of `redirect_to_url`, `use_stripe_sdk`, etc. (`use_stripe_sdk` contents are opaque, for Stripe.js only; `redirect_to_url` has `{url, return_url}`) — sources: [PaymentIntent object](https://docs.stripe.com/api/payment_intents/object#payment_intent_object-next_action), [next_action.type](https://docs.stripe.com/api/payment_intents/object#payment_intent_object-next_action-type), [RedirectToUrl SDK docs](https://stripe.dev/stripe-android/payments-core/com.stripe.android.model/-stripe-intent/-next-action-data/-redirect-to-url/index.html).
```json
{
  "id": "pi_3MtweELkdIwHu7ix0Dt0gF2H",
  "object": "payment_intent",
  "amount": 2000,
  "amount_received": 0,
  "status": "requires_action",
  "client_secret": "pi_3MtweELkdIwHu7ix0Dt0gF2H_secret_ALlpPMIZse0ac8YzPxkMkFgGC",
  "confirmation_method": "automatic",
  "latest_charge": "ch_3MtweELkdIwHu7ix05lnLAFd",
  "payment_method": "pm_1MtweELkdIwHu7ixxrsejPtG",
  "next_action": {
    "type": "use_stripe_sdk",
    "use_stripe_sdk": { "type": "three_d_secure_redirect", "stripe_js": "https://js.stripe.com/v3/three_d_secure_2/...", "source": "src_..." }
  }
}
```
When the merchant passes `use_stripe_sdk=false` (manual 3DS), the same state returns `next_action` of type `redirect_to_url` with `{ "url": "https://hooks.stripe.com/redirect/authenticate/...", "return_url": "https://www.example.com" }`.

## 7.4 Confirm → declined (error envelope with embedded PI) — assembled from [Errors](https://docs.stripe.com/api/errors) attributes (`type`, `code`, `decline_code`, `message`, `charge`, `payment_intent`) and [Test cards](https://docs.stripe.com/testing)
HTTP 402, body:
```json
{
  "error": {
    "type": "card_error",
    "code": "card_declined",
    "decline_code": "generic_decline",
    "message": "Your card was declined.",
    "charge": "ch_3MtweELkdIwHu7ix05lnLAFd",
    "payment_intent": {
      "id": "pi_3MtweELkdIwHu7ix0Dt0gF2H",
      "object": "payment_intent",
      "status": "requires_payment_method",
      "amount": 2000,
      "currency": "usd",
      "last_payment_error": {
        "type": "card_error",
        "code": "card_declined",
        "decline_code": "generic_decline",
        "message": "Your card was declined.",
        "charge": "ch_3MtweELkdIwHu7ix05lnLAFd"
      },
      "latest_charge": "ch_3MtweELkdIwHu7ix05lnLAFd"
    }
  }
}
```

## 7.5 Cancel a PaymentIntent (assembled from [Cancel](https://docs.stripe.com/api/payment_intents/cancel); same object shape as create/confirm with status changed)
```json
{
  "id": "pi_3MtwBwLkdIwHu7ix28a3tqPa",
  "object": "payment_intent",
  "amount": 2000,
  "amount_capturable": 0,
  "amount_received": 0,
  "canceled_at": 1680805000,
  "cancellation_reason": "requested_by_customer",
  "capture_method": "automatic",
  "confirmation_method": "automatic",
  "created": 1680800504,
  "currency": "usd",
  "customer": null,
  "livemode": false,
  "metadata": {},
  "payment_method": null,
  "payment_method_types": ["card"],
  "status": "canceled"
}
```

## 7.6 Capture a PaymentIntent (assembled from [Capture](https://docs.stripe.com/api/payment_intents/capture); returns PI with `status="succeeded"`)
```json
{
  "id": "pi_3MtwBwLkdIwHu7ix28a3tqPa",
  "object": "payment_intent",
  "amount": 2000,
  "amount_capturable": 0,
  "amount_received": 2000,
  "capture_method": "manual",
  "confirmation_method": "automatic",
  "currency": "usd",
  "latest_charge": "ch_3MtweELkdIwHu7ix05lnLAFd",
  "payment_method": "pm_1MtweELkdIwHu7ixxrsejPtG",
  "status": "succeeded"
}
```

## 7.7 Create a Customer (verbatim from [Create a customer](https://docs.stripe.com/api/customers/create))
```json
{
  "id": "cus_NffrFeUfNV2Hib",
  "object": "customer",
  "address": null,
  "balance": 0,
  "created": 1680893993,
  "currency": null,
  "default_source": null,
  "delinquent": false,
  "description": null,
  "email": "jennyrosen@example.com",
  "invoice_prefix": "0759376C",
  "invoice_settings": {
    "custom_fields": null,
    "default_payment_method": null,
    "footer": null,
    "rendering_options": null
  },
  "livemode": false,
  "metadata": {},
  "name": "Jenny Rosen",
  "next_invoice_sequence": 1,
  "phone": null,
  "preferred_locales": [],
  "shipping": null,
  "tax_exempt": "none",
  "test_clock": null
}
```

## 7.8 List PaymentMethods of a customer (card example, verbatim from [List PaymentMethods](https://docs.stripe.com/api/payment_methods/list))
```json
{
  "object": "list",
  "url": "/v1/payment_methods",
  "has_more": false,
  "data": [
    {
      "id": "pm_1NO6mA2eZvKYlo2CEydeHsKT",
      "object": "payment_method",
      "billing_details": {
        "address": { "city": null, "country": null, "line1": null, "line2": null, "postal_code": null, "state": null },
        "email": null,
        "name": null,
        "phone": null
      },
      "card": {
        "brand": "visa",
        "checks": { "address_line1_check": null, "address_postal_code_check": null, "cvc_check": "unchecked" },
        "country": "US",
        "exp_month": 8,
        "exp_year": 2024,
        "fingerprint": "Xt5EWLLDS7FJjR1c",
        "funding": "credit",
        "generated_from": null,
        "last4": "4242",
        "networks": { "available": ["visa"], "preferred": null },
        "three_d_secure_usage": { "supported": true },
        "wallet": null
      },
      "created": 1687991030,
      "customer": "cus_9s6XKzkNRiz8i3",
      "livemode": false,
      "metadata": {},
      "type": "card"
    }
  ]
}
```

## 7.9 Create a refund (verbatim from [Create a refund](https://docs.stripe.com/api/refunds/create))
```json
{
  "id": "re_1Nispe2eZvKYlo2Cd31jOCgZ",
  "object": "refund",
  "amount": 1000,
  "balance_transaction": "txn_1Nispe2eZvKYlo2CYezqFhEx",
  "charge": "ch_1NirD82eZvKYlo2CIvbtLWuY",
  "created": 1692942318,
  "currency": "usd",
  "destination_details": {
    "card": {
      "reference": "123456789012",
      "reference_status": "available",
      "reference_type": "acquirer_reference_number",
      "type": "refund"
    },
    "type": "card"
  },
  "metadata": {},
  "payment_intent": "pi_1GszsK2eZvKYlo2CfhZyoZLp",
  "reason": null,
  "receipt_number": null,
  "source_transfer_reversal": null,
  "status": "succeeded",
  "transfer_reversal": null
}
```

## 7.10 Charge created by confirmation (verbatim from [The Charge object](https://docs.stripe.com/api/charges/object))
```json
{
  "id": "ch_3MmlLrLkdIwHu7ix0snN0B15",
  "object": "charge",
  "amount": 1099,
  "amount_captured": 1099,
  "amount_refunded": 0,
  "balance_transaction": "txn_3MmlLrLkdIwHu7ix0uke3Ezy",
  "billing_details": {
    "address": { "city": null, "country": null, "line1": null, "line2": null, "postal_code": null, "state": null },
    "email": null,
    "name": null,
    "phone": null
  },
  "calculated_statement_descriptor": "Stripe",
  "captured": true,
  "created": 1679090539,
  "currency": "usd",
  "customer": null,
  "description": null,
  "disputed": false,
  "failure_code": null,
  "failure_message": null,
  "fraud_details": {},
  "livemode": false,
  "metadata": {},
  "outcome": {
    "network_status": "approved_by_network",
    "reason": null,
    "risk_level": "normal",
    "risk_score": 32,
    "seller_message": "Payment complete.",
    "type": "authorized"
  },
  "paid": true,
  "payment_intent": null,
  "payment_method": "card_1MmlLrLkdIwHu7ixIJwEWSNR",
  "payment_method_details": {
    "card": {
      "brand": "visa",
      "checks": { "address_line1_check": null, "address_postal_code_check": null, "cvc_check": null },
      "country": "US",
      "exp_month": 3,
      "exp_year": 2024,
      "fingerprint": "mToisGZ01V71BCos",
      "funding": "credit",
      "last4": "4242",
      "network": "visa",
      "three_d_secure": null,
      "wallet": null
    },
    "type": "card"
  },
  "receipt_email": null,
  "receipt_number": null,
  "receipt_url": "https://pay.stripe.com/receipts/payment/...",
  "refunded": false,
  "status": "succeeded"
}
```

## 7.11 Dispute created by dispute test card (verbatim from [The Dispute object](https://docs.stripe.com/api/disputes/object))
```json
{
  "id": "du_1MtJUT2eZvKYlo2CNaw2HvEv",
  "object": "dispute",
  "amount": 1000,
  "balance_transactions": [],
  "charge": "ch_1AZtxr2eZvKYlo2CJDX8whov",
  "created": 1680651737,
  "currency": "usd",
  "evidence": {
    "access_activity_log": null, "billing_address": null, "cancellation_policy": null,
    "cancellation_policy_disclosure": null, "cancellation_rebuttal": null, "customer_communication": null,
    "customer_email_address": null, "customer_name": null, "customer_purchase_ip": null,
    "customer_signature": null, "duplicate_charge_documentation": null, "duplicate_charge_explanation": null,
    "duplicate_charge_id": null, "product_description": null, "receipt": null, "refund_policy": null,
    "refund_policy_disclosure": null, "refund_refusal_explanation": null, "service_date": null,
    "service_documentation": null, "shipping_address": null, "shipping_carrier": null, "shipping_date": null,
    "shipping_documentation": null, "shipping_tracking_number": null, "uncategorized_file": null,
    "uncategorized_text": null
  },
  "evidence_details": { "due_by": 1682294399, "has_evidence": false, "past_due": false, "submission_count": 0 },
  "is_charge_refundable": true,
  "livemode": false,
  "metadata": {},
  "payment_intent": null,
  "reason": "general",
  "status": "warning_needs_response"
}
```

## 7.12 Webhook event (`payment_intent.succeeded`) — assembled from [The Event object](https://docs.stripe.com/api/events/object) shape and [Types of events](https://docs.stripe.com/api/events/types)
```json
{
  "id": "evt_3MtweELkdIwHu7ix0Dt0gF2H",
  "object": "event",
  "api_version": "2025-03-31.basil",
  "created": 1680802258,
  "data": {
    "object": { "id": "pi_3MtweELkdIwHu7ix0Dt0gF2H", "object": "payment_intent", "status": "succeeded", "amount": 2000, "currency": "usd" },
    "previous_attributes": { "status": "requires_action" }
  },
  "livemode": false,
  "pending_webhooks": 0,
  "request": { "id": "req_3MtweELkdIwHu7ix", "idempotency_key": null },
  "type": "payment_intent.succeeded"
}
```

## 7.13 List envelope shape (verbatim from [List all charges](https://docs.stripe.com/api/charges/list))
```json
{ "object": "list", "url": "/v1/charges", "has_more": false, "data": [ /* Charge objects, most recent first */ ] }
```