## 1. Direction
A self-contained **Stripe Connect marketplace-payments platform** desk modelled on the Stripe Connect and Payments APIs, for one platform operator ("Acme Marketplace"). It accepts card payments for onboarded marketplace sellers (ConnectedAccounts), splits funds via application fees and Transfers, settles seller balances via Payouts, reverses errors via Refunds and TransferReversals, and adjudicates Radar Reviews — filling the acquiring-side payment layer that DisputeDesk, IssuingCardOperationsDesk and ReceivablesCollectionDesk imply but never implement.

## 2. Overview
The system of record for one platform ("Acme Marketplace, Inc.", account `acct_1HqZ4NUzLKit00wl`). Core resources: ConnectedAccount (each seller; gated by capabilities/requirements before charges_enabled/payouts_enabled); PaymentIntent (each customer payment for a seller, with application_fee_amount + transfer_data); Charge; Refund; Transfer + TransferReversal; ApplicationFee ledger + refunds; Balance/BalanceTransaction ledger; Payout; Review (Radar). Onboarding gates everything and drives most deadlines. All counterparties are records in state; clock = PlatformProfile.today.

## 3. Entities
- **PlatformProfile** — self/config. Fields (snake_case): account_id, platform_name, country, default_currency, statement_descriptor, publisher_account, variable_fee_bps (400), fixed_fee_cents (30), transfer_schedule{interval,delay_days}, radar_rules[], today, holiday_calendar.
- **ConnectedAccount** (Stripe Account) — a marketplace seller. Fields: id (acct_), object, business_profile{mcc,name,product_description,url,support_email,support_phone}, business_type, capabilities{card_payments,transfers→active/inactive/pending}, charges_enabled, payouts_enabled, details_submitted, requirements{currently_due,past_due,eventually_due,pending_verification,current_deadline,disabled_reason,errors[]}, external_accounts [bank accounts], individual, company, tos_acceptance, created, default_currency, email, metadata, type (express|standard|custom).
- **AccountLink** — expiring onboarding/reauthentication URL. Fields: id, object, created, expires_at, url, type (account_onboarding|account_reauthentication|account_collection), collect.
- **Person** — individual owner/controller/representative on an account. Fields: id, object, account, first_name, last_name, dob{day,month,year}, address, email, phone, relationship{owner,director,executive,representative,title,percent_ownership}, verification{document,due_by}, created.
- **PaymentIntent** — the payment. Fields: id (pi_), object, amount, amount_capturable, amount_received, application, application_fee_amount, capture_method, confirmation_method, currency, customer, description, metadata, on_behalf_of, payment_method, receipt_email, statement_descriptor, status (requires_payment_method|requires_confirmation|requires_action|processing|requires_capture|canceled|succeeded), transfer_data{destination,amount}, charges[], client_secret, created, livemode.
- **Charge** — the charge created from a PI. Fields: id (ch_), object, amount, amount_captured, amount_refunded, application, application_fee, application_fee_amount, balance_transaction, captured, created, currency, customer, destination, on_behalf_of, paid, payment_intent, payment_method, receipt_url, refunded, refunds[], status (succeeded|pending|failed), transfer, transfer_group, disputed, outcome, fraud_details.
- **PaymentMethod** — the customer's card. Fields: id (pm_), object, type, card{brand,country,exp_month,exp_year,last4,funding,fingerprint}, billing_details, customer.
- **Refund** — reversal. Fields: id (re_), object, amount, balance_transaction, charge, created, currency, metadata, payment_intent, reason, receipt_number, source_transfer_reversal, status (pending|requires_action|succeeded|failed|canceled), transfer_reversal.
- **Transfer** — moves seller's cut to seller balance. Fields: id (tr_), object, amount, amount_reversed, balance_transaction, connected_account, created, currency, destination, destination_payment, metadata, reversals[], reversed, source_transaction, transfer_group.
- **TransferReversal** — clawback. Fields: id (trr_), object, amount, balance_transaction, created, currency, metadata, transfer.
- **ApplicationFee** — platform cut. Fields: id (fee_), object, account, amount, amount_refunded, application, balance_transaction, charge, created, currency, originating_transaction, refunded, refunds[].
- **ApplicationFeeRefund** — returned cut. Fields: id (fr_), object, amount, balance_transaction, created, currency, fee, metadata.
- **Balance** — platform money by source. Fields: object, available[], pending[], connect_reserved[], instant_available[].
- **BalanceTransaction** — ledger. Fields: id (txn_), object, amount, available_on, created, currency, description, fee, fee_details[], net, reporting_category, source, status (available|pending), type.
- **Payout** — settlement to bank. Fields: id (po_), object, amount, arrival_date, automatic, balance_transaction, created, currency, destination (ba_), failure_code, failure_message, method (standard|instant), original_payout, reconciliation_status, reversed_by, source_type, status (paid|pending|in_transit|canceled|failed), type (bank_account|card), statement_descriptor.
- **Review** — Radar flag. Fields: id (pv_), object, billing_zip, charge, closed_reason, created, ip_address, livemode, open, opened_reason, payment_intent, reason, session.
- **Deadlines** — derived dated obligations. Fields: deadline_id, kind, subject_type, subject_id, basis_at, due_at, days_remaining, status, consequence.
- **ReferenceTable** — enums.

## 4. Tools
Infrastructure: get_platform_profile []; get_reference_data [table]; list_deadlines [kind, subject_type, subject_id, status, horizon_days, as_of, include_overdue]; check_compliance [as_of_date, horizon_days].
Onboarding (6): list_connected_accounts [status, charges_enabled, payouts_enabled, type, country, created_after, created_before, limit, starting_after]; create_connected_account [type, country, email, business_type, default_currency, business_profile, capabilities, external_account, individual, company, tos_acceptance, metadata]; get_connected_account [account_id]; update_connected_account [account_id, business_profile, capabilities, external_account, individual, company, tos_acceptance, metadata]; create_account_link [account_id, type, collect, refresh_url, return_url, expires_in]; finalize_account_onboarding [account_id, simulate_outcome] (simulation of seller completing the AccountLink session; flips details_submitted, enables capabilities when clear).
Payments (8): create_payment_intent [amount, currency, payment_method, customer, description, on_behalf_of, transfer_data{destination,amount}, application_fee_amount, capture_method, confirmation_method, statement_descriptor, receipt_email, metadata]; get_payment_intent [payment_intent_id]; list_payment_intents [customer, status, created_gte, created_lte, limit, starting_after]; confirm_payment_intent [payment_intent_id, payment_method, return_url, simulate]; capture_payment_intent [payment_intent_id, amount_to_capture, application_fee_amount, transfer_data, statement_descriptor]; cancel_payment_intent [payment_intent_id, cancellation_reason]; create_refund [payment_intent_id, amount, reason, refund_application_fee, metadata]; list_refunds [payment_intent_id, charge, created_gte, created_lte, limit].
Transfers/Fees (5): create_transfer [amount, currency, destination, description, transfer_group, source_transaction, metadata]; list_transfers [destination, transfer_group, created_gte, created_lte, limit]; create_transfer_reversal [transfer_id, amount, description, metadata]; list_application_fees [account, created_gte, created_lte, limit]; refund_application_fee [fee_id, amount, metadata].
Settlement (5): get_balance []; list_balance_transactions [type, status, payout_id, currency, created_gte, created_lte, limit, starting_after]; create_payout [amount, currency, destination, description, method, statement_descriptor, metadata]; list_payouts [status, destination, created_gte, created_lte, limit]; cancel_payout [payout_id].
Risk (2): list_reviews [status, created_gte, created_lte, limit]; close_review [review_id, outcome] (outcome: approved|refunded|fraud).
Total = 30 tools. Excluded as redundant/peripheral Stripe endpoints: get_payment_method, get_person/update_person, get_transfer, get_payout, list_application_fee_refunds/get_application_fee, get_charge (thin getter), Customers/Products/Prices/Invoices CRUD, Checkout Sessions, Topups, Terminal, Subscription, full Dispute lifecycle (already DisputeDesk), Payout instant-card tools, connected-account Balance retrieval (folded into get_balance).

## 5. State & Rules
- **Account → capabilities**: created with details_submitted=false. charges_enabled/payouts_enabled only become true once the relevant capability (card_payments/transfers) is active, which requires requirements.currently_due empty. Missing requirements push current_deadline (default 7 days in test) → if missed, account moves to past_due and the capability flips inactive → charges/payouts disabled (disabled_reason set). finalize_account_onboarding clears currently_due/eventually_due for the simulated outcome and activates capabilities; a submit_with_errors outcome leaves some due.
- **Creating payments/transfers on disabled account** → error (account_invalid / transfer_invalid).
- **PaymentIntent lifecycle**: created(requires_payment_method) → confirm → requires_action (3DS; confirm with simulate=requires_action_completed advances) or processing → success; or requires_capture (manual capture_method) → capture → success; or canceled. On confirm with on_behalf_of+transfer_data on a Connect account, creates a destination Charge, an ApplicationFee, and a Transfer to the seller (unless transfer_data.amount withheld as remaining platform-held balance).
- **Manual-capture auto-cancel**: an uncaptured PaymentIntent automatically cancels 7 days after confirmation (deadline kind payment_intent_capture_expiry). 
- **Refund cascade**: refunding a charge that created a transfer auto-creates a TransferReversal (up to the transferred amount) and optionally an ApplicationFeeRefund (refund_application_fee=true). refund_application_fee must be ≤ fee amount and ≤ refunded charge.
- **Balance/pending**: charges are pending until available_on (stripe fee `stripe_fee` and net). connect_reserved holds funds being moved to/from connected accounts. Transfers reduce platform available and create pending balance_transactions type=transfer. 
- **Payouts**: automatic per schedule; manual via create_payout. Only cancellable while status=pending before arrival_date (deadline kind payout_cancel_window). Failure: insufficient available balance → failed with failure_code (insufficient_funds) — affords recovery reduce amount. reconciliation_status unmatched holds the payout for reconciliation.
- **Review**: open until close_review. closing approved leaves charge; refunded refunds the charge; fraud blocks and marks fraud_details.user_report=fraud. 
- **Derived deadlines** (all vs PlatformProfile.today): account_link_expiry (link expires ~24h after create), account_requirement_deadline (current_deadline), payment_intent_capture_expiry (7d), payout_cancel_window (until arrival_date), refund_status_pending (until succeeded/canceled), radar_review_open (until closed).
- Money units are integer minor units (cents). Money in `on_behalf_of`-scoped transfers and platform `connect_reserved` must never exceed charge amounts; net delivered to seller = charge amount − application_fee; application_fee = round(amount × variable_fee_bps/10000) + fixed_fee_cents.

## 6. Reference Data
Tables (10-20 entries each): account_type (express, standard, custom); business_type (individual, company, non_profit, government_entity); capability (card_payments, transfers); requirement_keys (individual.first_name, individual.last_name, individual.dob, individual.ssn_last_4, individual.verification.document, business_profile.url, tos_acceptance, external_account, individual.phone, individual.email); requirement_error_codes (invalid_value, verification_document_failed, verification_document_expired, verification_failed, verification_missing_owners, no_checked_user, residence_for_3_years_minimum_missing); payment_intent_status (requires_payment_method, requires_confirmation, requires_action, processing, requires_capture, canceled, succeeded); capture_method (automatic, manual); refund_reason (duplicate, fraudulent, requested_by_customer, expired_uncaptured_charge); refund_status (pending, requires_action, succeeded, failed, canceled); transfer_group (free-form); app_fee_refund_reason; payout_status (paid, pending, in_transit, canceled, failed); payout_method (standard, instant); reconciliation_status (not_applicable, unmatched, matched); balance_transaction_reporting_category (charge, refund, transfer, transfer_reversal, application_fee, application_fee_refund, payout, payout_failure, stripe_fee, connected_account_payout, dispute, adjustment, other); balance_transaction_type (charge, refund, transfer, transfer_reversal, application_fee, application_fee_refund, payout, stripe_fee, adjustment, dispute, connected_account_payout); decline_code (card_declined, insufficient_funds, expired_card, stolen_card, lost_card, blocked, incorrect_cvc, invalid_number, duplicate_transaction, do_not_honor, transaction_not_allowed, pick_up_card); review_reason (rule, manual, user_feedback); review_closed_reason (approved, refunded, fraud, rule); card_brand (visa, mastercard, amex, discover, jcb, diners, unionpay); currency (usd, eur, gbp, cad, aud, mxn, jpy, inr, sgd, nzd, brl, chf); mcc (5734 computer stores, 5411 groceries, 5812 eating places, 5310 department stores, 5661 shoe store, 5611 men's clothing, 5691 women's clothing, 5942 book stores, 5995 pet shops, 5814 fast food, 4814 telecom, 7298 health clubs).

## 7. Response Examples
(verbatim Stripe shapes below the fold, in real conventions: success, list envelope, error envelope.)

### Success — create_connected_account
```json
{ "id": "acct_1FQvzgK2iUoXh0iB", "object": "account",
  "business_profile": { "mcc": "5734", "name": "Northern Rose Florist",
    "product_description": "Handmade flowers", "support_email": "support@northernrose.example",
    "support_phone": "+15555550127", "support_url": "https://northernrose.example/support",
    "url": "https://northernrose.example" },
  "business_type": "individual",
  "capabilities": { "card_payments": "inactive", "transfers": "inactive" },
  "charges_enabled": false, "country": "US", "created": 1585009372,
  "default_currency": "usd", "details_submitted": false,
  "email": "jenny.doe@northernrose.example",
  "external_accounts": { "object": "list", "data": [], "has_more": false, "total_count": 0,
    "url": "/v1/accounts/acct_1FQvzgK2iUoXh0iB/external_accounts" },
  "metadata": {}, "payouts_enabled": false,
  "requirements": { "alternatives": [], "current_deadline": 1585615769,
    "currently_due": ["individual.first_name","individual.last_name","individual.dob","individual.ssn_last_4","business_profile.url","tos_acceptance"],
    "disabled_reason": "requirements.past_due", "errors": [], "eventually_due": [],
    "past_due": [], "pending_verification": [] },
  "settings": { "payouts": { "schedule": { "delay_days": 7, "interval": "daily" } } },
  "type": "express" }
```
### Success — create_account_link
```json
{ "object": "account_link", "created": 1585009372, "expires_at": 1585012172,
  "url": "https://connect.stripe.com/setup/s/Xm..." }
```
### Success — finalize_account_onboarding (after clearing; capabilities active)
```json
{ "id": "acct_1FQvzgK2iUoXh0iB", "object": "account",
  "capabilities": { "card_payments": "active", "transfers": "active" },
  "charges_enabled": true, "details_submitted": true, "payouts_enabled": true,
  "requirements": { "current_deadline": null, "currently_due": [], "disabled_reason": null,
    "past_due": [], "eventually_due": [] } }
```
### Success — create_payment_intent (+ confirm → charge)
```json
{ "id": "pi_1FRXb5K2iUoXh0iB1q7vJz67", "object": "payment_intent",
  "amount": 1099, "amount_capturable": 0, "amount_received": 1099,
  "application": "ca_1FRW4czqBVUQtsYmsD4fC0Jm", "application_fee_amount": 165,
  "capture_method": "automatic",
  "charges": { "object": "list",
    "data": [ { "id": "ch_3FRXb5K2iUoXh0iB0bmFd0hQ", "object": "charge", "amount": 1099,
      "amount_captured": 1099, "amount_refunded": 0,
      "application": "ca_1FRW4czqBVUQtsYmsD4fC0Jm", "application_fee": "fee_1FRXb5K2iUoXh0iB5NLKQt3A",
      "application_fee_amount": 165, "balance_transaction": "txn_1FRXb5K2iUoXh0iBqI6ReyTt",
      "captured": true, "created": 1585009372, "currency": "usd", "customer": "cus_N1q6XsG8XnG6vB",
      "destination": "acct_1FRXbAKrH6Jgy3F6", "paid": true,
      "payment_intent": "pi_1FRXb5K2iUoXh0iB1q7vJz67",
      "payment_method": "pm_1FRXb0K2iUoXh0iBgv1dN5GJ",
      "receipt_url": "https://pay.stripe.com/receipts/...", "status": "succeeded" } ],
    "has_more": false, "total_count": 1,
    "url": "/v1/payment_intents/pi_1FRXb5K2iUoXh0iB1q7vJz67/charges" },
  "client_secret": "pi_1FRXb5K2iUoXh0iB1q7vJz67_secret_dX47QdFt9Rhk57cUO12U6vYeq",
  "confirmation_method": "automatic", "created": 1585009372, "currency": "usd",
  "customer": "cus_N1q6XsG8XnG6vB", "on_behalf_of": "acct_1FRXbAKrH6Jgy3F6",
  "status": "succeeded", "statement_descriptor": "NORTHERN ROSE",
  "transfer_data": { "amount": 934, "destination": "acct_1FRXbAKrH6Jgy3F6" } }
```
### Success — create_transfer
```json
{ "id": "tr_1FRXb8K2iUoXh0iB3wqJmE4W", "object": "transfer", "amount": 934,
  "amount_reversed": 0, "balance_transaction": "txn_1FRXb8K2iUoXh0iBk6iQ4wt9",
  "connected_account": "acct_1FRXbAKrH6Jgy3F6", "created": 1585009378, "currency": "usd",
  "destination": "acct_1FRXbAKrH6Jgy3F6", "destination_payment": "py_1FRXb8K2iUoXh0iBrO1n2nqP",
  "livemode": false, "metadata": { "order_id": "5218" },
  "reversals": { "object": "list", "data": [], "has_more": false, "total_count": 0,
    "url": "/v1/transfers/tr_1FRXb8K2iUoXh0iB3wqJmE4W/reversals" },
  "reversed": false, "source_transaction": "ch_3FRXb5K2iUoXh0iB0bmFd0hQ",
  "transfer_group": "ORDER_5218" }
```
### Success — get_balance
```json
{ "object": "balance",
  "available": [ { "amount": 49100, "currency": "usd", "source_types": { "bank_account": 31200, "card": 17900 } } ],
  "connect_reserved": [ { "amount": 0, "currency": "usd", "source_types": { "bank_account": 0, "card": 0 } } ],
  "instant_available": [ { "amount": 0, "currency": "usd", "source_types": { "bank_account": 0, "card": 0 } } ],
  "issuing": { "available": [ { "amount": 0, "currency": "usd", "source_types": {} } ],
    "pending": [ { "amount": 0, "currency": "usd", "source_types": {} } ] },
  "livemode": false,
  "pending": [ { "amount": 20900, "currency": "usd", "source_types": { "bank_account": 0, "card": 20900 } } ] }
```
### Success — list (list envelope)
```json
{ "object": "list", "data": [ /* the returned objects */ ], "has_more": false,
  "url": "/v1/payment_intents" }
```
### Success — create_transfer_reversal
```json
{ "id": "trr_1FRY4wK2iUoXh0iBqWpJ3daR", "object": "transfer_reversal", "amount": 934,
  "balance_transaction": "txn_1FRY4wK2iUoXh0iB9xM1p3qD", "created": 1585009880,
  "currency": "usd", "metadata": {}, "transfer": "tr_1FRXb8K2iUoXh0iB3wqJmE4W" }
```
### Success — list_balance_transactions (nested fee_details)
```json
{ "object": "list", "data": [
  { "id": "txn_1FRXb5K2iUoXh0iBqI6ReyTt", "object": "balance_transaction", "amount": 1099,
    "available_on": 1585610569, "created": 1585009372, "currency": "usd",
    "description": "Charge from Northern Rose Florist", "fee": 165,
    "fee_details": [ { "amount": 165, "application": "ca_1FRW4czqBVUQtsYmsD4fC0Jm",
      "currency": "usd", "description": "Platform fee", "type": "application_fee" } ],
    "net": 934, "reporting_category": "charge", "source": "ch_3FRXb5K2iUoXh0iB0bmFd0hQ",
    "status": "pending", "type": "charge" } ],
  "has_more": false, "url": "/v1/balance/history" }
```
### Success — create_payout
```json
{ "id": "po_1FRYz3K2iUoXh0iBQsN7eZnz", "object": "payout", "amount": 49100,
  "arrival_date": 1585094714, "automatic": true, "balance_transaction": "txn_1FRYz3K2iUoXh0iBhWbSgT34",
  "created": 1585009385, "currency": "usd", "destination": "ba_1FQw3dK2iUoXh0iBP0xKz9qW",
  "failure_balance_transaction": null, "failure_code": null, "failure_message": null,
  "livemode": false, "metadata": {}, "method": "standard", "original_payout": null,
  "reconciliation_status": "not_applicable", "reversed_by": null, "source_type": "card",
  "statement_descriptor": null, "status": "paid", "type": "bank_account" }
```
### Success — list_reviews
```json
{ "object": "list", "data": [
  { "id": "pv_1FRXcAK2iUoXh0iBoO4g8mp1", "object": "review", "billing_zip": "94111",
    "charge": "ch_3FRXcAK2iUoXh0iBzYXG3vQH", "closed_reason": null, "created": 1585009386,
    "ip_address": "172.22.132.118", "livemode": false, "open": true,
    "opened_reason": "rule", "payment_intent": "pi_1FRXcAK2iUoXh0iB3yE6wqHD",
    "reason": "rule", "session": null } ],
  "has_more": false, "url": "/v1/reviews" }
```
### Error envelope (card decline)
```json
{ "error": { "code": "card_declined", "decline_code": "insufficient_funds",
  "message": "Your card has insufficient funds.", "type": "card_error" } }
```
### Error envelope (invalid request: charge account not enabled)
```json
{ "error": { "code": "account_invalid", "doc_url": "https://docs.stripe.com/error-codes/account-invalid",
  "message": "The platform cannot create a charge for this account because it is not enabled for card payments.",
  "param": null, "type": "invalid_request_error" } }
```
### Error envelope (requirements)
```json
{ "error": { "code": "parameter_unknown", "message": "This Account has outstanding requirements.",
  "param": "transfer_data[destination]", "type": "invalid_request_error" } }
```

Sources relied on (public Stripe documentation, from knowledge): Stripe Connect API Reference §Account, AccountLink, Creating and Express/Standard/Custom accounts, Requirement & Capability model; Stripe Payments API Reference §PaymentIntent, Charge, Refund, Confirm, Capture; Stripe Balances API Reference §Balance, BalanceTransaction; Stripe Payouts API Reference §Payout; Stripe Transfers Reference §Transfer, TransferReversal, ApplicationFee, ApplicationFeeRefund; Stripe Radar Reviews API Reference §Review; Stripe API Error Codes Reference.