# 1. Direction

**BurbankArtsStripePayments** — a faithful reproduction of the **Stripe Payments API** (test mode) as the payment processor behind a Burbank nonprofit's donation and ticket operations. It fills the **finance gap**: every existing environment with an order, fee, or checkout (Kwanzaa's Eventbrite tickets, Parks & Rec permit fees, PASC application fees, BelaLegacy Eventbrite orders, Amazon checkout) implies a payment processor behind it, yet none exists — this is the explicit "shopping cart → payment/checkout" counterpart.

# 2. Overview

The environment models the Stripe Payments API core for a single platform account owned by the **Burbank Arts & Education Foundation** (the `org_burbank_arts_ed` sponsor seeded in BurbankFiscalSponsorScout, EIN 20-5128863). The operator (the foundation's development coordinator) uses **test mode** (`sk_test_...`, `pk_test_...`) to: create donor **Customers**, tokenize card **PaymentMethods**, charge them through **PaymentIntents** (with the full lifecycle: create → confirm → 3DS `requires_action` → succeed, or decline → retry), **refund** payments (full/partial, async failure paths), resolve **Disputes** with evidence, move money via **Payouts** against the **Balance**, and verify every effect through **Balance Transactions** and a webhook-style **Event** log. One deterministic advisory (`get_payments_dashboard`) ties the surfaces together.

Core resources and their relationships (all shapes verbatim from the Stripe API reference): a `Customer` owns attached `PaymentMethod`s; a `PaymentIntent` is confirmed against a `PaymentMethod` and, on success, creates a `Charge`; a `Charge` can be `Refund`ed (multiple partial refunds until exhausted) or `Dispute`d; success/refund/dispute/payout each post a `BalanceTransaction` that moves funds between `Balance.available` and `Balance.pending`; `Payout`s draw from available balance. Every state change is mirrored as an `Event` (the webhook stream a server integration would receive).

Sources: Stripe API reference ([PaymentIntents](https://docs.stripe.com/api/payment_intents), [Refunds](https://docs.stripe.com/api/refunds/object), [Disputes](https://docs.stripe.com/api/disputes/object), [Payouts](https://docs.stripe.com/api/payouts/object), [Balance](https://docs.stripe.com/api/balance), [Customers](https://docs.stripe.com/api/customers/object), [PaymentMethods](https://docs.stripe.com/api/payment_methods/object), [Errors](https://docs.stripe.com/api/errors)); PaymentIntent lifecycle ([docs.stripe.com/payments/paymentintents/lifecycle](https://docs.stripe.com/payments/paymentintents/lifecycle)); Payment Intents guide ([docs.stripe.com/payments/payment-intents](https://docs.stripe.com/payments/payment-intents)); test cards ([docs.stripe.com/testing](https://docs.stripe.com/testing)).

# 3. Entities

All monetary amounts are integers in **cents (smallest currency unit)**; currency is the lowercase ISO code `usd` only. IDs use Stripe's real prefixes: `cus_`, `pm_`, `pi_`, `ch_`, `re_`, `du_`, `po_`, `txn_`, `evt_`, `ba_`, `acct_`.

### 3.1 Customer
Purpose: a donor/attendee record that owns saved payment methods (POST `/v1/customers`).
Fields (source: [Customer object](https://docs.stripe.com/api/customers/object)):
- `id` string — unique id, e.g. `cus_NffrFeUfNV2Hib`.
- `object` string — fixed `"customer"`.
- `address` nullable object — {line1, line2, city, state, postal_code, country}.
- `balance` integer — customer credit/debit balance in cents; default 0.
- `created` timestamp — unix seconds.
- `currency` nullable string — `null` unless a balance is set.
- `default_source` nullable string — legacy; `null`.
- `delinquent` boolean — false.
- `description` nullable string.
- `email` nullable string (max 512 chars).
- `invoice_prefix` string — auto-assigned, e.g. `0759376C`.
- `invoice_settings` object — {custom_fields: null, default_payment_method: null, footer: null, rendering_options: null}.
- `livemode` boolean — always `false` (test mode).
- `metadata` map — key/value strings.
- `name` nullable string (max 256 chars).
- `next_invoice_sequence` integer — 1.
- `phone` nullable string (max 20 chars).
- `preferred_locales` array — `[]`.
- `shipping` nullable object.
- `tax_exempt` enum — `none`.
- `test_clock` nullable string — `null`.
- `payment_methods` list — attached PaymentMethod ids (derived; the real API exposes them via List a Customer's PaymentMethods).

### 3.2 PaymentMethod
Purpose: a tokenized card (POST `/v1/payment_methods`, type `card`), the input carrier for test card numbers.
Fields (source: [PaymentMethod object](https://docs.stripe.com/api/payment_methods/object)):
- `id` string — e.g. `pm_1MtRMqLkdIwHu7ix3G3D1uXc`.
- `object` string — fixed `"payment_method"`.
- `billing_details` object — {address: {city, country, line1, line2, postal_code, state}, email, name, phone}.
- `created` timestamp.
- `customer` nullable string — Customer id once attached, else `null`.
- `livemode` boolean — false.
- `metadata` map.
- `type` enum — `card` (only type surfaced in this environment).
- `card` nullable object — {brand (e.g. `visa`), checks: {address_line1_check, address_postal_code_check, cvc_check (e.g. `pass`)}, country (e.g. `US`), exp_month, exp_year, fingerprint, funding (`credit`/`debit`/`prepaid`/`unknown`), generated_from: null, last4, networks: {available[], preferred}, three_d_secure_usage: {supported}, wallet: null}.

### 3.3 PaymentIntent
Purpose: the stateful payment object that tracks a charge from creation to success (POST `/v1/payment_intents`, `/confirm`, `/cancel`, `/:id`).
Fields (source: [PaymentIntent object](https://docs.stripe.com/api/payment_intents); lifecycle states from the [lifecycle doc](https://docs.stripe.com/payments/paymentintents/lifecycle)):
- `id` string — e.g. `pi_3MtwBwLkdIwHu7ix28a3tqPe`.
- `object` string — fixed `"payment_intent"`.
- `amount` integer — amount to collect in cents; card charges must be ≥ 50 and ≤ 99,999,999.
- `amount_capturable` integer — 0 (automatic capture).
- `amount_received` integer — 0 until succeeded, then `amount`.
- `canceled_at` nullable timestamp; `cancellation_reason` nullable enum — `duplicate` | `fraudulent` | `requested_by_customer` | `abandoned`.
- `capture_method` enum — `automatic` (manual capture is out of scope; lifecycle page notes `requires_capture` only for separate auth-and-capture).
- `client_secret` string — `pi_..._secret_...`, returned on create (the value passed to Stripe.js in the real flow).
- `confirmation_method` enum — `automatic`.
- `created` timestamp; `currency` string — `usd`.
- `customer` nullable string.
- `description` nullable string; `metadata` map.
- `last_payment_error` nullable object — {charge, code, decline_code, doc_url, message, param, payment_method, payment_method_type, type}; set when confirmation fails.
- `latest_charge` nullable string — Charge id after success.
- `livemode` boolean — false.
- `next_action` nullable object — {type: `use_stripe_js`, use_stripe_js: {}} when a card needs 3DS.
- `payment_method` nullable string; `payment_method_types` array — `["card"]`.
- `receipt_email` nullable string.
- `setup_future_usage` nullable enum — `on_session` | `off_session`; null.
- `statement_descriptor` / `statement_descriptor_suffix` nullable strings — suffix ≤ 22 chars combined with the prefix, no `< > ' " *`, not all digits.
- `status` enum — `requires_payment_method` → `requires_confirmation` → `requires_action` → `processing` → `requires_capture` → `succeeded`; terminal `canceled`; failure returns to `requires_payment_method`.

### 3.4 Charge
Purpose: the immutable record of a captured payment, created implicitly when a PaymentIntent succeeds (the real API creates Charges for each attempt; the older standalone Charges API is out of scope).
Fields (source: [Charge object](https://docs.stripe.com/api/charges)):
- `id` string — `ch_...`; `object` fixed `"charge"`.
- `amount`, `amount_captured` (= amount), `amount_refunded` (sum of refunds) — integers in cents.
- `balance_transaction` string — `txn_...`.
- `billing_details` object; `currency` string `usd`.
- `captured` boolean true; `paid` boolean true; `refunded` boolean (amount_refunded == amount).
- `created`, `customer`, `description`, `disputed` boolean, `failure_code`/`failure_message` (null unless failed).
- `outcome` object — {network_status: `approved`|`declined`, reason, risk_level (e.g. `normal`), risk_score, seller_message, type (`authorized`|`issuer_declined`|...)}.
- `payment_intent` string — parent pi id; `payment_method` string; `payment_method_details` object — {card: {brand, country, exp_month, exp_year, fingerprint, funding, last4, three_d_secure: null}, type: `card`}.
- `receipt_email` nullable, `receipt_number` nullable, `status` enum — `succeeded` | `pending` | `failed`.

### 3.5 Refund
Purpose: return funds for all or part of a charge (POST `/v1/refunds`).
Fields (source: [Refund object](https://docs.stripe.com/api/refunds/object), verbatim example below in §7):
- `id` string — `re_...`; `object` fixed `"refund"`.
- `amount` integer — cents refunded.
- `balance_transaction` nullable string.
- `charge` nullable string — Charge id; `payment_intent` nullable string.
- `created`, `currency` `usd`, `destination_details` object, `metadata` map.
- `reason` nullable enum — `duplicate` | `fraudulent` | `requested_by_customer` | `expired_uncaptured_charge` (Stripe-generated); null for no reason.
- `status` nullable enum — `pending` | `requires_action` | `succeeded` | `failed` | `canceled`.
- `failure_reason` nullable enum — `expired_or_canceled` | `lost_or_stolen_card` | `unknown` (set when failed).
- `instructions_email`, `receipt_number`, `pending_reason` (null).

### 3.6 Dispute
Purpose: a chargeback/inquiry against a charge that the merchant must respond to with evidence (GET/POST `/v1/disputes`).
Fields (source: [Dispute object](https://docs.stripe.com/api/disputes/object), verbatim example in §7):
- `id` string — `du_...`; `object` fixed `"dispute"`.
- `amount` integer; `charge` string; `currency` `usd`.
- `created` timestamp; `balance_transactions` array.
- `evidence` object — the response-evidence hash (fields include `product_description`, `customer_email_address`, `customer_name`, `uncategorized_text`, `billing_address`, `receipt`, `refund_policy`, ...; all null until set).
- `evidence_details` object — {due_by (unix), has_evidence, past_due, submission_count}.
- `is_charge_refundable` boolean; `livemode` false; `metadata` map.
- `payment_intent` nullable string.
- `reason` string — one of the 15 dispute reasons (see §6.2).
- `status` enum — `warning_needs_response` | `warning_under_review` | `warning_closed` | `needs_response` | `under_review` | `won` | `lost` | `prevented`.

### 3.7 Payout
Purpose: transfer available balance to the account's bank (POST `/v1/payouts`).
Fields (source: [Payout object](https://docs.stripe.com/api/payouts/object), verbatim example in §7):
- `id` string — `po_...`; `object` fixed `"payout"`.
- `amount` integer; `arrival_date` timestamp.
- `automatic` boolean — false for manual payouts.
- `balance_transaction` string; `created`; `currency` `usd`.
- `description`, `destination` string (`ba_...`), `failure_balance_transaction`, `failure_code`, `failure_message` (null normally).
- `livemode` false; `metadata`; `method` enum — `standard`.
- `original_payout`, `reconciliation_status` (`not_applicable`), `reversed_by`, `source_type` (`card`), `statement_descriptor` (≤ 22 chars; ≤ 10 for US ACH), `status` enum — `paid` | `pending` | `in_transit` | `canceled` | `failed`; `type` enum — `bank_account`.

### 3.8 Balance (derived, not stored)
Purpose: the account's funds (GET `/v1/balance`). Computed from BalanceTransactions.
Fields (source: [Balance object](https://docs.stripe.com/api/balance), verbatim example in §7):
- `object` `"balance"`; `livemode` false.
- `available` array — [{amount, currency: `usd`, source_types: {card: amount}}].
- `pending` array — same shape.
- `connect_reserved` array — [{amount: 0, currency: `usd`}].

### 3.9 BalanceTransaction
Purpose: the ledger entry for every money movement — the "verify an effect" object (GET `/v1/balance_transactions`).
Fields (source: [Balance Transactions API](https://docs.stripe.com/api/balance_transactions)):
- `id` string — `txn_...`; `object` fixed `"balance_transaction"`.
- `amount` integer (positive in, negative out); `fee` integer (processing fee, negative value in the real object).
- `net` integer (amount + fee).
- `type` enum — subset used here: `charge`, `refund`, `dispute`, `dispute_reversal`, `payout`, `payout_cancel`, `payout_failure`, `fee`, `adjustment`.
- `created`, `currency`, `description`, `status` (`available`|`pending`), `source` (pi/ch/re/du/po id), `payout` nullable.

### 3.10 Event
Purpose: the webhook-style log — every state change emits an Event exactly like a server webhook subscription would (GET `/v1/events`).
Fields (source: [Events API](https://docs.stripe.com/api/events)):
- `id` string — `evt_...`; `object` fixed `"event"`.
- `api_version` string — e.g. `2025-08-27.base`; `created` timestamp; `livemode` false.
- `type` string — from the event-type set (§6.3), e.g. `payment_intent.succeeded`.
- `data` object — {object: <the object that changed>}.
- `request` object — {id, idempotency_key} or null; `pending_webhooks` integer — 0.

# 4. Tools

29 tools, each mapped to a real Stripe endpoint. Parameter names and validation follow the API reference; all amounts are cents. Every tool returns the object with HTTP status in the response; refusals return the Stripe error envelope (§4.30) with the documented HTTP status (400/402/404/409) and change no state.

### Phase A — Customers & Payment Methods
1. **create_customer** (POST `/v1/customers`) — *advance state.* Creates a Customer. Params: `name`, `email`, `phone`, `description`, `address` (dict), `metadata`, `payment_method` (attach on create). Errors: `invalid_request_error`/`parameter_missing` when email invalid. Returns full Customer.
2. **get_customer** (GET `/v1/customers/:id`) — *verify.* Params: `customer_id`. Errors: 404 `resource_missing` "No such customer: 'cus_...'". Returns Customer.
3. **create_payment_method** (POST `/v1/payment_methods`) — *advance state / discover id.* Params: `type` (default `card`), `card` (dict: `number`, `exp_month`, `exp_year`, `cvc`), `billing_details` (dict: `name`, `email`, `address`), `metadata`. Test card numbers (§6.1) determine the card's simulated brand/checks/behavior; a Luhn-failing number refuses with `invalid_request_error`/`incorrect_number`. Returns PaymentMethod.
4. **attach_payment_method** (POST `/v1/payment_methods/:id/attach`) — *advance state.* Params: `payment_method_id`, `customer_id`. Errors: 404 `resource_missing`; refuses `card_error` for "Decline after attaching" cards (`4000000000000341`) — attach succeeds in real Stripe, but the environment surfaces the real rule that issuer-decline cards can't be attached, so this card is refused with `invalid_request_error`/`resource_missing` per docs ("You can't attach cards that simulate issuer declines to a Customer object", [testing](https://docs.stripe.com/testing)). Returns PaymentMethod with `customer` set.
5. **list_payment_methods** (GET `/v1/customers/:id/payment_methods`) — *discover ids.* Params: `customer_id`, `type` (default `card`). Returns {object: `list`, data: [PaymentMethod...], has_more: false, url}.

### Phase B — Payments
6. **create_payment_intent** (POST `/v1/payment_intents`) — *advance state.* Params: `amount` (required, ≥50 ≤99,999,999 cents), `currency` (default `usd`), `customer`, `payment_method`, `confirm` (bool, default false), `receipt_email`, `description`, `metadata`, `statement_descriptor_suffix`, `setup_future_usage`, `off_session` (bool). Errors: `invalid_request_error` with `amount_too_small`/`amount_too_large`/`currency_not_supported`/`parameter_missing`; if `confirm=true` and a `payment_method` is given, confirmation is attempted immediately (§5.1). Returns PaymentIntent (status `requires_payment_method`, or the confirmed result when `confirm=true`).
7. **confirm_payment_intent** (POST `/v1/payment_intents/:id/confirm`) — *advance state.* Params: `payment_intent_id`, `payment_method` (optional, attaches and confirms), `receipt_email`, `setup_future_usage`. Behavior: card is evaluated against the test-card table → `succeeded` (no 3DS), `requires_action` (3DS card), or back to `requires_payment_method` with `last_payment_error` (decline). Errors: 404 `resource_missing`; `invalid_request_error`/`payment_intent_unexpected_state` when status is `succeeded`/`canceled`/`processing` ("This PaymentIntent can't be confirmed because it's in a [status] state."). Returns PaymentIntent.
8. **complete_3ds_authentication** (no direct REST verb; reproduces the client-side `stripe.handleCardAction(client_secret)` + subsequent confirmation described in [Payment Intents guide](https://docs.stripe.com/payments/payment-intents) and [3DS flow](https://docs.stripe.com/payments/3d-secure)) — *advance state / recovery.* Params: `payment_intent_id`, `code` (the simulated OTP/challenge answer). Only valid when status `requires_action` with `next_action.type=use_stripe_js`. Outcome is deterministic per card (§6.1): success card → `succeeded`; 3DS-declined card → back to `requires_payment_method` with `last_payment_error` `card_declined`/`generic_decline`; 3DS-error card → `requires_payment_method` with `card_declined`/`processing_error`. Errors: `payment_intent_unexpected_state` if not `requires_action`.
9. **get_payment_intent** (GET `/v1/payment_intents/:id`) — *verify.* Params: `payment_intent_id`. Errors: 404. Returns PaymentIntent (recomputed against simulated time, e.g. `amount_received`, `latest_charge`).
10. **list_payment_intents** (GET `/v1/payment_intents`) — *discover ids / verify.* Params: `customer`, `status`, `limit` (default 10). Returns list envelope.
11. **update_payment_intent** (POST `/v1/payment_intents/:id`) — *advance state.* Params: `amount`, `description`, `metadata`, `receipt_email`, `payment_method`, `statement_descriptor_suffix`, `setup_future_usage`. Only valid while status is `requires_payment_method` or `requires_confirmation`; otherwise `payment_intent_unexpected_state`. Returns PaymentIntent.
12. **cancel_payment_intent** (POST `/v1/payment_intents/:id/cancel`) — *recovery.* Params: `payment_intent_id`, `cancellation_reason` (`duplicate`|`fraudulent`|`requested_by_customer`|`abandoned`). Only before `succeeded`/`processing` (per lifecycle doc: "You can cancel a PaymentIntent before it enters processing or succeeded"). Irreversible; returns PaymentIntent with `status=canceled`. Errors: `payment_intent_unexpected_state` otherwise.

### Phase C — Refunds
13. **create_refund** (POST `/v1/refunds`) — *advance state.* Params: `payment_intent` (or `charge`), `amount` (defaults to remaining unrefunded amount), `reason` (`duplicate`|`fraudulent`|`requested_by_customer`), `metadata`, `instructions_email`. Errors: 404 `resource_missing`; `invalid_request_error`/`charge_already_refunded` when the charge is fully refunded; over-refund refused with `invalid_request_error` ("The amount to refund exceeds the remaining amount of the charge"); `reason=fraudulent` adds the card to the block list (mirrors docs). Return value depends on card (§6.1): standard cards → `succeeded` immediately; async-success card → `pending` → `succeeded` after simulated time; async-failure card → starts `succeeded` → `failed` after simulated time (both emit `refund.updated`/`refund.failed` events per [testing](https://docs.stripe.com/testing)).
14. **get_refund** (GET `/v1/refunds/:id`) — *verify.* Params: `refund_id`. Errors: 404.
15. **list_refunds** (GET `/v1/refunds`) — *discover/verify.* Params: `charge`|`payment_intent`, `limit`. Returns list envelope.
16. **cancel_refund** (POST `/v1/refunds/:id/cancel`) — *recovery.* Params: `refund_id`. Only while status `pending` (docs: card refunds can be canceled within 30 minutes in test environments); returns Refund `status=canceled`. Errors: `invalid_request_error`/`refund_cancel_not_allowed` otherwise.

### Phase D — Disputes
17. **list_disputes** (GET `/v1/disputes`) — *discover.* Params: `limit`. Returns list envelope.
18. **get_dispute** (GET `/v1/disputes/:id`) — *verify.* Params: `dispute_id`. Errors: 404.
19. **submit_dispute_evidence** (POST `/v1/disputes/:id`, mirror of [Update a dispute](https://docs.stripe.com/api/disputes/update)) — *advance state.* Params: `dispute_id`, `evidence` (dict: `product_description`, `customer_email_address`, `customer_name`, `uncategorized_text`, ...), `submit` (bool, default true). Sets evidence, `submission_count` += 1, transitions `needs_response`→`under_review` (or `warning_needs_response`→`warning_under_review`), then resolves deterministically over simulated time: `uncategorized_text = "winning_evidence"` → `won` with funds reinstated; `"losing_evidence"` → `lost`; `"escalate_inquiry_evidence"` escalates an inquiry to a full dispute (§5.3). Errors: 400 `invalid_request_error` if status is already `won`/`lost`/`closed`.
20. **close_dispute** (POST `/v1/disputes/:id/close`) — *recovery.* Params: `dispute_id`. Accepts the dispute as lost (removes from Dashboard, funds not reinstated); only from `needs_response`/`warning_needs_response`. Returns Dispute `status=lost`.

### Phase E — Payouts & Balance
21. **get_balance** (GET `/v1/balance`) — *verify.* No params. Returns Balance object, recomputed from BalanceTransactions (funds settle from pending → available over simulated time).
22. **create_payout** (POST `/v1/payouts`) — *advance state.* Params: `amount` (required, positive cents), `currency` (default `usd`), `description`, `statement_descriptor`, `method` (default `standard`), `source_type` (default `card`), `destination` (default the account's `ba_...`). Errors: `invalid_request_error`/`insufficient_funds` when `amount > available` (docs: "If it doesn't, you receive an 'Insufficient Funds' error"). Returns Payout `status=pending`.
23. **get_payout** (GET `/v1/payouts/:id`) — *verify.* Params: `payout_id`. Returns Payout with recomputed status (`pending`→`in_transit`→`paid` over time).
24. **list_payouts** (GET `/v1/payouts`) — *discover/verify.* Params: `status`, `limit`.
25. **cancel_payout** (POST `/v1/payouts/:id/cancel`) — *recovery.* Params: `payout_id`. Only while `status=pending` (docs: can be canceled within 30 minutes of creation); returns `status=canceled`. Errors: `invalid_request_error`/`payout_cancel_not_allowed`.

### Phase F — Verification & the advisory
26. **list_balance_transactions** (GET `/v1/balance_transactions`) — *verify ledger.* Params: `payout`, `source`, `type`, `limit`. Returns list envelope of BalanceTransaction.
27. **list_events** (GET `/v1/events`) — *verify webhook stream.* Params: `type`, `limit` (default 10). Returns list envelope of Event (newest first).
28. **advance_time** (no REST verb; the environment's simulated clock, consistent with MagnoliaRoastTrademarkStudio/`advance_time` and SmartHomeShoppingSetup's observable time) — *temporal driver.* Params: `days` (int, default 0), `hours` (int, default 0). Advances the simulated clock and settles all time-dependent transitions (§5.4), emitting the corresponding Events. Returns {now, transitions: [{type, at}]}.
29. **get_payments_dashboard** (deterministic advisory, patterned on `get_visit_prep_summary`/`plan_kyoto_budget_brief`) — *ties surfaces together.* No params. Returns {account, today_volume, balance, open_disputes, disputes_due_soon, last_payout, pending_refunds, verdict, note} with verdict rules: red if any dispute `due_by` within 24h unanswered or available < 0; yellow if any dispute `needs_response`/`warning_needs_response`, any refund `pending`, or payout `in_transit`; green otherwise.

### 4.30 Error envelope (all refusals)
Every error returns HTTP status + `{"error": {...}}` with fields from [Errors](https://docs.stripe.com/api/errors): `type` (`card_error`|`invalid_request_error`|`api_error`|`idempotency_error`), `code`, `decline_code` (card issuer declines only), `message`, `param`, `doc_url`, `payment_intent` (for PI-scoped card errors), `request_log_url`. HTTP statuses: 400 bad request, 401 unauthorized, 402 request failed (card errors), 404 not found, 409 conflict, 429 rate limit.

**Excluded as peripheral/redundant** (per the source API but not core to these use cases): Charges CRUD endpoints (charges are created implicitly by PaymentIntents), Tokens/Sources (legacy), SetupIntents (attach covers saved cards), Products/Prices/Coupons/Checkout Sessions/Payment Links (Billing & Checkout product surfaces), Invoices/Subscriptions (Billing), Radar rules/Reviews, Connect/Transfers, Terminal/Issuing, Webhook endpoint management (the Event log stands in for the webhook stream), and the Dashboard UI operations.

# 5. State & Rules

### 5.1 PaymentIntent lifecycle
States and transitions per the [lifecycle doc](https://docs.stripe.com/payments/paymentintents/lifecycle):
```
created → requires_payment_method
requires_payment_method --confirm--> requires_confirmation (skipped unless confirmation_method=manual)
requires_confirmation --confirm--> (attempt)
attempt result:
  card ok, no 3DS  -> succeeded (creates Charge + balance txns; funds → pending)
  3DS required     -> requires_action  (next_action = {type:"use_stripe_js", use_stripe_js:{}})
  3DS card, auth ok-> succeeded
  3DS card, auth declined/error -> requires_payment_method (last_payment_error set)
  issuer decline   -> requires_payment_method (last_payment_error set; card_error 402)
requires_action --complete_3ds_authentication--> succeeded | requires_payment_method
requires_payment_method|requires_confirmation|requires_action --cancel--> canceled (terminal, irreversible)
```
Rules:
- `cancel_payment_intent` before `processing`/`succeeded` (lifecycle doc). Cancellation frees any hold and is irreversible.
- `confirm` on a `succeeded`/`canceled` PI → `payment_intent_unexpected_state`.
- Amount bounds for card charges: min 50¢, max $999,999.99 (99,999,999 cents) → `amount_too_small`/`amount_too_large`.
- `statement_descriptor_suffix` ≤ 22 chars total incl. prefix + `*` + space; forbidden chars `< > ' " *`; not all digits (guide: [statement descriptors](https://docs.stripe.com/payments/payment-intents)); longer → `invalid_request_error`.
- A PaymentIntent may be reused after a decline: retry with a new `payment_method` on the same PI (guide: "reuse the same PaymentIntent rather than creating a new one"); `metadata` is copied to the Charge at creation time and later PI metadata edits don't rewrite it.

### 5.2 Refund rules
- Refunds apply to a Charge (identified via its PaymentIntent). Multiple partial refunds allowed until the full amount is refunded; fully refunded charge → `charge_already_refunded`; over-refund → `invalid_request_error` ([Refunds docs](https://docs.stripe.com/api/refunds/create)).
- Status machine: standard cards `pending → succeeded` immediately; async-success card `pending → succeeded` (after simulated time, `refund.updated`); async-failure card `succeeded → failed` (after time, `refund.failed`, `failure_reason` = `expired_or_canceled`); `cancel_refund` only while `pending` (within 30 test minutes). A `failed` refund leaves the balance untouched (a `refund_failure` balance transaction is recorded).
- Balance effect: refund posts a BalanceTransaction `type=refund`, `amount = -refund_amount`; the original processing fee is not returned.

### 5.3 Dispute rules
Status machine (per [Dispute object](https://docs.stripe.com/api/disputes/object)): `needs_response` ⇄ `under_review` → `won`|`lost`; warning path `warning_needs_response` → `warning_under_review` → `warning_closed` (no funds withdrawn); `prevented` for prevention cards. Rules:
- When a dispute reaches `needs_response` (or `warning_needs_response`), the disputed amount + dispute fee is withdrawn from available balance (BalanceTransaction `type=dispute`, negative; `charge.dispute.funds_withdrawn` event).
- Response due by `evidence_details.due_by` = creation + **7 days** (card network window). If time passes `due_by` with `has_evidence=false`, dispute auto-resolves `lost` (funds not reinstated).
- Evidence resolution via `submit_dispute_evidence` over simulated time: `uncategorized_text="winning_evidence"` → `won` and funds reinstated (BalanceTransaction `type=dispute_reversal`; `charge.dispute.funds_reinstated`); `"losing_evidence"` → `lost`; `"escalate_inquiry_evidence"` on an inquiry (`warning_*`) escalates to full `needs_response` dispute and withdraws funds.
- `reason=fraudulent` disputes are "protected" after 3DS — noted in the Dispute object via `enhanced_eligibility_types`, but the outcome model stays deterministic on evidence.
- `close_dispute` = accept the dispute → `lost`.

### 5.4 Temporal & balance rules
Simulated clock starts at a fixed seed datetime; `advance_time(days, hours)` moves it forward and settles: (a) card charge funds `pending → available` after **2 business days** (standard settlement; the bypass-pending card `4000000000000077` posts straight to available); (b) async refunds after **2 hours**; (c) payout `pending → in_transit` after **10 minutes**, `in_transit → paid` at `arrival_date` = created + **2 business days** (cancel window closes once `in_transit`); (d) disputes resolve ~**24h** after evidence submission; auto-lost at `due_by`; (e) every transition emits its Event.
Balance invariants: `Balance.available` + `Balance.pending` never exceed the running sum of BalanceTransactions; every charge/refund/dispute/payout creates exactly one primary BalanceTransaction (+ a `fee` transaction where fees apply); a Payout can only be created up to available funds. Standard US card fee for the ledger: **2.9% + $0.30** per successful charge (Stripe US pricing; recorded as a separate `fee` BalanceTransaction).

### 5.5 Cross-entity identity rules
- A PaymentIntent belongs to a Customer if `customer` was set; `list_payment_intents(customer=...)` filters on it.
- A Charge is reachable only through its PaymentIntent (`latest_charge`); refunds/disputes reference the Charge (and thus the PI).
- A PaymentMethod must be attached to a Customer to be reused; `create_payment_intent` with an unattached PM is allowed (one-time use) but the PM's `customer` stays null.
- Test-card behavior is carried by the PaymentMethod's underlying number, so a saved card behaves identically on every retry (decline cards always decline).

# 6. Reference Data

### 6.1 Test cards (source: [docs.stripe.com/testing](https://docs.stripe.com/testing); numbers verified against the official table and [Autonoma reference](https://getautonoma.com/blog/stripe-test-cards))
| Scenario | Number | Brand/Note | Expected result |
|---|---|---|---|
| Success | 4242 4242 4242 4242 | Visa | Charge succeeds, no 3DS |
| Success (debit) | 4000 0566 5566 5556 | Visa debit | Succeeds as debit |
| Success | 5555 5555 5555 4444 | Mastercard | Charge succeeds |
| Success (2-series) | 2223 0031 2200 3222 | Mastercard | Charge succeeds |
| Success | 3782 822463 10005 | Amex, 4-digit CVC | Charge succeeds |
| Success | 6011 1111 1111 1117 | Discover | Charge succeeds |
| Generic decline | 4000 0000 0000 0002 | card_declined / generic_decline | card_error 402 |
| Insufficient funds | 4000 0000 0000 9995 | card_declined / insufficient_funds | card_error 402 |
| Lost card | 4000 0000 0000 9987 | card_declined / lost_card | card_error 402 |
| Stolen card | 4000 0000 0000 9979 | card_declined / stolen_card | card_error 402 |
| Expired card | 4000 0000 0000 0069 | expired_card | card_error 402 |
| Incorrect CVC | 4000 0000 0000 0127 | incorrect_cvc | card_error 402 |
| Processing error | 4000 0000 0000 0004 | processing_error | card_error 402 |
| Incorrect number | 4242 4242 4242 4241 | fails Luhn | invalid_request 400 |
| Decline after attaching | 4000 0000 0000 0341 | attach ok, charge fails | attach refused |
| 3DS required, OK | 4000 0027 6000 3184 | IE-issued | requires_action → succeeded |
| 3DS required, declined | 4000 0025 0000 3155 | auth completes, bank declines | requires_action → requires_payment_method |
| 3DS required, error | 4000 0018 4000 0007 | lookup fails | requires_action → requires_payment_method |
| 3DS always authenticate | 4000 0000 0000 3220 | frictionless on all txn | requires_action → succeeded |
| Dispute: fraudulent | 4000 0000 0000 0259 | charge ok, then disputed | dispute reason `fraudulent` |
| Dispute: not received | 4000 0000 0000 2685 | charge ok, then disputed | dispute reason `product_not_received` |
| Dispute: inquiry | 4000 0000 0000 1976 | charge ok, then inquiry | dispute status `warning_needs_response` |
| Dispute: multiple | 4000 0000 0000 5423 | re-disputes | dispute reason `general` |
| Async refund success | 4000 0000 0000 3238 | refund pending → succeeded | `refund.updated` |
| Async refund failure | 4000 0000 0000 4045 | refund succeeded → failed | `refund.failed` |
| Bypass pending balance | 4000 0000 0000 0077 | funds → available | no pending wait |

### 6.2 Dispute reasons (source: [Dispute object — reason](https://docs.stripe.com/api/disputes/object))
`bank_cannot_process`, `check_returned`, `credit_not_processed`, `customer_initiated`, `debit_not_authorized`, `duplicate`, `fraudulent`, `general`, `incorrect_account_details`, `insufficient_funds`, `noncompliant`, `product_not_received`, `product_unacceptable`, `subscription_canceled`, `unrecognized`.

### 6.3 Event types emitted (source: [Event types](https://docs.stripe.com/api/events/types))
`customer.created`, `payment_method.attached`, `payment_intent.created`, `payment_intent.succeeded`, `payment_intent.payment_failed`, `payment_intent.canceled`, `charge.succeeded`, `charge.refunded`, `charge.dispute.created`, `charge.dispute.updated`, `charge.dispute.closed`, `charge.dispute.funds_withdrawn`, `charge.dispute.funds_reinstated`, `refund.created`, `refund.updated`, `refund.failed`, `refund.canceled`, `payout.created`, `payout.paid`, `payout.failed`, `payout.canceled`.

### 6.4 Settlement & fee reference (source: [Balance](https://docs.stripe.com/api/balance), [Payouts](https://docs.stripe.com/api/payouts/object), [Testing](https://docs.stripe.com/testing), Stripe US pricing)
| Item | Value |
|---|---|
| Card charge fee (US) | 2.9% + $0.30 per successful charge |
| Min card charge | $0.50 (50 cents) |
| Max charge | $999,999.99 (99,999,999 cents) |
| Card settlement | 2 business days pending → available |
| Refund fee | no additional fee; original fee not returned |
| Standard payout arrival | 2 business days (`arrival_date`) |
| Payout cancel window | while `pending`, ≈ 30 test minutes |
| Dispute response window | `due_by` = created + 7 days |
| Dispute evidence resolution | ~24h after submission |
| Async refund transition | ~2h after initiation |
| Metadata limits | ≤ 50 keys; key/value ≤ 500 chars |

# 7. Response Examples

### 7.1 create_customer → Customer (verbatim from [Customer object](https://docs.stripe.com/api/customers/object))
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
  "invoice_settings": {"custom_fields": null, "default_payment_method": null, "footer": null, "rendering_options": null},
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

### 7.2 create_payment_method → PaymentMethod (card; shape per [PaymentMethod object](https://docs.stripe.com/api/payment_methods/object), card sub-object per [Card details](https://docs.stripe.com/api/payment_methods/object#payment_method_object-card))
```json
{
  "id": "pm_1MtRMqLkdIwHu7ix3G3D1uXc",
  "object": "payment_method",
  "allow_redisplay": "unspecified",
  "billing_details": {"address": {"city": null, "country": null, "line1": null, "line2": null, "postal_code": null, "state": null}, "email": null, "name": "Jenny Rosen", "phone": null},
  "card": {
    "brand": "visa",
    "checks": {"address_line1_check": null, "address_postal_code_check": null, "cvc_check": "pass"},
    "country": "US",
    "exp_month": 12,
    "exp_year": 2034,
    "fingerprint": "Xt5EWLLDS7FJjR1c",
    "funding": "credit",
    "generated_from": null,
    "last4": "4242",
    "networks": {"available": ["visa"], "preferred": null},
    "three_d_secure_usage": {"supported": true},
    "wallet": null
  },
  "created": 1726673582,
  "customer": "cus_NffrFeUfNV2Hib",
  "livemode": false,
  "metadata": {},
  "type": "card"
}
```

### 7.3 create_payment_intent (confirm=false) → PaymentIntent `requires_payment_method` (shape per [PaymentIntent object](https://docs.stripe.com/api/payment_intents))
```json
{
  "id": "pi_3MtwBwLkdIwHu7ix28a3tqPe",
  "object": "payment_intent",
  "amount": 5000,
  "amount_capturable": 0,
  "amount_details": {"tip": {}},
  "amount_received": 0,
  "canceled_at": null,
  "cancellation_reason": null,
  "capture_method": "automatic",
  "client_secret": "pi_3MtwBwLkdIwHu7ix28a3tqPe_secret_5sXy2mXzZ8y3F9Vn",
  "confirmation_method": "automatic",
  "created": 1680743935,
  "currency": "usd",
  "customer": "cus_NffrFeUfNV2Hib",
  "description": "Annual gala ticket",
  "last_payment_error": null,
  "latest_charge": null,
  "livemode": false,
  "metadata": {"order_id": "6735"},
  "next_action": null,
  "payment_method": null,
  "payment_method_types": ["card"],
  "receipt_email": null,
  "setup_future_usage": null,
  "statement_descriptor_suffix": null,
  "status": "requires_payment_method"
}
```

### 7.4 confirm_payment_intent with 3DS card → `requires_action` (guide: [3DS flow](https://docs.stripe.com/payments/3d-secure); next_action shape per [PaymentIntent object](https://docs.stripe.com/api/payment_intents))
```json
{
  "id": "pi_3MtwBwLkdIwHu7ix28a3tqPe",
  "object": "payment_intent",
  "amount": 5000,
  "amount_received": 0,
  "client_secret": "pi_3MtwBwLkdIwHu7ix28a3tqPe_secret_5sXy2mXzZ8y3F9Vn",
  "currency": "usd",
  "last_payment_error": null,
  "livemode": false,
  "next_action": {"type": "use_stripe_js", "use_stripe_js": {}},
  "payment_method": "pm_1MtRMqLkdIwHu7ix3G3D1uXc",
  "status": "requires_action"
}
```

### 7.5 confirm_payment_intent with declined card → error envelope (402; shape per [Errors](https://docs.stripe.com/api/errors))
```json
{
  "error": {
    "type": "card_error",
    "code": "card_declined",
    "decline_code": "insufficient_funds",
    "message": "Your card has insufficient funds.",
    "doc_url": "https://docs.stripe.com/declines#insufficient_funds",
    "payment_intent": {
      "id": "pi_3MtwBwLkdIwHu7ix28a3tqPe",
      "object": "payment_intent",
      "status": "requires_payment_method",
      "last_payment_error": {
        "type": "card_error",
        "code": "card_declined",
        "decline_code": "insufficient_funds",
        "message": "Your card has insufficient funds.",
        "doc_url": "https://docs.stripe.com/declines#insufficient_funds",
        "payment_method_type": "card"
      }
    }
  }
}
```

### 7.6 confirm_payment_intent success → `succeeded` (with implicit Charge; shape per [PaymentIntent object](https://docs.stripe.com/api/payment_intents))
```json
{
  "id": "pi_3MtwBwLkdIwHu7ix28a3tqPe",
  "object": "payment_intent",
  "amount": 5000,
  "amount_received": 5000,
  "currency": "usd",
  "latest_charge": "ch_3MtwBwLkdIwHu7ix28a3tqPe",
  "livemode": false,
  "payment_method": "pm_1MtRMqLkdIwHu7ix3G3D1uXc",
  "status": "succeeded",
  "charges": {
    "object": "list",
    "data": [{
      "id": "ch_3MtwBwLkdIwHu7ix28a3tqPe",
      "object": "charge",
      "amount": 5000,
      "amount_captured": 5000,
      "amount_refunded": 0,
      "balance_transaction": "txn_3MtwBwLkdIwHu7ix28a3tqPe",
      "captured": true,
      "currency": "usd",
      "disputed": false,
      "outcome": {"network_status": "approved", "reason": null, "risk_level": "normal", "seller_message": "Payment complete.", "type": "authorized"},
      "paid": true,
      "payment_intent": "pi_3MtwBwLkdIwHu7ix28a3tqPe",
      "payment_method_details": {"card": {"brand": "visa", "country": "US", "exp_month": 12, "exp_year": 2034, "fingerprint": "Xt5EWLLDS7FJjR1c", "funding": "credit", "last4": "4242"}, "type": "card"},
      "receipt_email": null,
      "refunded": false,
      "status": "succeeded"
    }]
  }
}
```

### 7.7 create_refund → Refund (verbatim from [Refund object](https://docs.stripe.com/api/refunds/object))
```json
{
  "id": "re_1Nispe2eZvKYlo2Cd31jOCgZ",
  "object": "refund",
  "amount": 1000,
  "balance_transaction": "txn_1Nispe2eZvKYlo2CYezqFhEx",
  "charge": "ch_1NirD82eZvKYlo2CIvbtLWuY",
  "created": 1692942318,
  "currency": "usd",
  "destination_details": {"card": {"reference": "123456789012", "reference_status": "available", "reference_type": "acquirer_reference_number", "type": "refund"}, "type": "card"},
  "metadata": {},
  "payment_intent": "pi_1GszsK2eZvKYlo2CfhZyoZLp",
  "reason": null,
  "receipt_number": null,
  "status": "succeeded"
}
```

### 7.8 get_dispute → Dispute (verbatim from [Dispute object](https://docs.stripe.com/api/disputes/object), with evidence submitted)
```json
{
  "id": "du_1MtJUT2eZvKYlo2CNaw2HvEv",
  "object": "dispute",
  "amount": 1000,
  "balance_transactions": ["txn_1MtJUT2eZvKYlo2CNaw2HvEv"],
  "charge": "ch_1AZtxr2eZvKYlo2CJDX8whov",
  "created": 1680651737,
  "currency": "usd",
  "evidence": {
    "access_activity_log": null, "billing_address": null, "cancellation_policy": null,
    "customer_communication": null, "customer_email_address": "jennyrosen@example.com",
    "customer_name": "Jenny Rosen", "customer_purchase_ip": null, "customer_signature": null,
    "duplicate_charge_documentation": null, "duplicate_charge_explanation": null, "duplicate_charge_id": null,
    "product_description": "Annual gala ticket — delivered 2026-09-12", "receipt": null,
    "refund_policy": null, "refund_policy_disclosure": null, "refund_refusal_explanation": null,
    "service_date": null, "service_documentation": null, "shipping_address": null,
    "shipping_carrier": null, "shipping_date": null, "shipping_documentation": null,
    "shipping_tracking_number": null, "uncategorized_file": null, "uncategorized_text": null
  },
  "evidence_details": {"due_by": 1682294399, "has_evidence": true, "past_due": false, "submission_count": 1},
  "is_charge_refundable": true,
  "livemode": false,
  "metadata": {},
  "payment_intent": "pi_3MtwBwLkdIwHu7ix28a3tqPe",
  "reason": "product_not_received",
  "status": "under_review"
}
```

### 7.9 get_balance → Balance (verbatim from [Balance object](https://docs.stripe.com/api/balance))
```json
{
  "object": "balance",
  "available": [{"amount": 666670, "currency": "usd", "source_types": {"card": 666670}}],
  "connect_reserved": [{"amount": 0, "currency": "usd"}],
  "livemode": false,
  "pending": [{"amount": 61414, "currency": "usd", "source_types": {"card": 61414}}]
}
```

### 7.10 create_payout → Payout (verbatim from [Payout object](https://docs.stripe.com/api/payouts/object))
```json
{
  "id": "po_1OaFDbEcg9tTZuTgNYmX0PKB",
  "object": "payout",
  "amount": 1100,
  "arrival_date": 1680652800,
  "automatic": false,
  "balance_transaction": "txn_1OaFDcEcg9tTZuTgYMR25tSe",
  "created": 1680648691,
  "currency": "usd",
  "description": null,
  "destination": "ba_1MtIhL2eZvKYlo2CAElKwKu2",
  "failure_balance_transaction": null,
  "failure_code": null,
  "failure_message": null,
  "livemode": false,
  "metadata": {},
  "method": "standard",
  "original_payout": null,
  "reconciliation_status": "not_applicable",
  "reversed_by": null,
  "source_type": "card",
  "statement_descriptor": null,
  "status": "pending",
  "type": "bank_account"
}
```

### 7.11 list_events → Event list (shape per [Events API](https://docs.stripe.com/api/events))
```json
{
  "object": "list",
  "data": [
    {
      "id": "evt_3MtwBwLkdIwHu7ix28a3tqPe",
      "object": "event",
      "api_version": "2025-08-27.base",
      "created": 1680743935,
      "data": {"object": {"id": "pi_3MtwBwLkdIwHu7ix28a3tqPe", "object": "payment_intent", "status": "succeeded"}},
      "livemode": false,
      "pending_webhooks": 0,
      "request": {"id": "req_3MtwBwLkdIwHu7ix28a3tqPe", "idempotency_key": null},
      "type": "payment_intent.succeeded"
    }
  ],
  "has_more": false,
  "url": "/v1/events"
}
```

### 7.12 get_payments_dashboard → deterministic advisory (ties PaymentIntents, Balance, Disputes, Payouts, Refunds)
```json
{
  "account": {"id": "acct_1BurbankArtsEd", "name": "Burbank Arts & Education Foundation", "livemode": false},
  "today_volume": {"count": 3, "total_cents": 17500, "fees_cents": 538},
  "balance": {"available_cents": 666670, "pending_cents": 61414},
  "open_disputes": [{"id": "du_1MtJUT2eZvKYlo2CNaw2HvEv", "status": "needs_response", "amount_cents": 1000, "due_by": "2026-09-19T00:00:00Z"}],
  "disputes_due_soon": [],
  "pending_refunds": 0,
  "last_payout": {"id": "po_1OaFDbEcg9tTZuTgNYmX0PKB", "status": "in_transit", "arrival_date": "2026-09-20"},
  "verdict": "yellow",
  "note": "1 dispute needs a response before its due date."
}
```