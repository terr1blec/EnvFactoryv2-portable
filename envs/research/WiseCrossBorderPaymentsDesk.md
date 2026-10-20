# Research Report — WiseCrossBorderPaymentsDesk

## 1. Direction

A single business customer's cross-border payments and borderless multi-currency cash desk on the Wise Platform, reproducing the Wise public API (docs.wise.com) object model — Profiles, borderless Accounts, per-currency Balances, Quotes, Recipients, Transfers, currency conversion, and Batch transfers — over the real cross-border money-movement lifecycle.

It fills the one genuinely absent counterpart in the finance catalogue. The finance domain already covers payables (QBO), receivables (Stripe Invoicing), domestic ACH treasury with positive pay, payroll, cards, lending, brokerage, insurance, and trade finance — but **no existing environment moves money across borders, holds clean multi-currency cash, prices a foreign-exchange quote, or tracks a cross-border payment to settlement and delivery**. This desk is the natural complement of the domestic-ACH **CorporateTreasuryPaymentsDesk** and the "money leaves the country" leg that sits beside Payables/Receivables.

This is my own research from knowledge of the Wise Platform API public documentation (the "Wise API reference" at docs.wise.com, covering `GET /v1/profiles`, `GET /v1/accounts`, `GET /v1/balances`, `GET /v1/currency-pairs`, `POST /v1/quotes`, `GET /v1/quotes/{id}`, `POST /v1/accounts`, `POST /v1/validate-account`, `POST /v1/transfers`, `GET /v1/transfers/{id}`, `POST /v1/transfers/{id}/payments`, `POST /v1/transfers/{id}/cancel`, `GET /v1/transfers/{id}/timeline`, `POST /v1/batch-transfers`, `GET /v1/batch-transfers/{id}`, `POST /v1/batch-transfers/{id}/payments`). No web access was available in this run; every endpoint, field, rule, and response body below traces to that publicly documented API as I know it.

## 2. Overview

The environment is one **business customer's system of record** for managing its money on the Wise Platform. The customer holds a **Business Profile** and a set of **borderless Accounts** (one per currency), each backed by an **AVAILABLE Balance**. To pay a counterparty abroad the operator (the desk user — the customer's treasury/payments operator or a Wise Platform partner acting for the customer) follows the canonical Wise flow:

1. **Price** — `create_quote` computes the current `rate`, the Wise `fee`, and the available `paymentOptions` with `estimatedDelivery`, converting a `sourceAmount` in a source currency into a `targetAmount` in the target currency. A `FIXED`-rate quote guarantees a `guaranteedTargetAmount` for a short clock window; an `INDICATIVE` quote gives a live estimate.
2. **Recipient** — `create_recipient` adds the payee's bank/payment details as a **Recipient** (Wise "Account") and `validate_recipient` confirms the details are usable.
3. **Transfer** — `create_transfer` opens a **Transfer** against the quote, in `incoming_payment_waiting`. `fund_transfer` advances it by paying from a Borderless Balance (`BALANCE`) or by returning bank-transfer instructions (`BANK_TRANSFER`).
4. **Track** — the operator follows the **status lifecycle** (`incoming_payment_waiting → processing → funds_converted → outgoing_payment_sent → completed`, with `cancelled`/`declined` branches) and reads the **timeline** of milestones and the delivery estimate.
5. **Convert** — the same transfer machinery moves money between the customer's own currencies by quoting with a target borderless account (`convert_balance`), and multiple payouts sharing one quote run as a **Batch transfer**.

All counterparty state — recipients, transfer statuses, payment options, delivery estimates, compliance holds — lives in desk state. `DeskProfile.today`/the simulated clock drive quote expiry, funding deadlines, delivery estimates, and a derived **Deadline** inventory, so every workflow completes self-contained with no external service, webhook, or credential.

## 3. Entities

Only entities required by the selected core use cases are modelled.

### DeskProfile
`role`: desk identity and the single simulated clock from which every quote expiry, funding deadline, and delivery estimate is derived.
- `desk_id` (string, default `"WISE-DESK-0001"`) — desk identifier.
- `desk_name` (string, default `"Wise Platform Desk"`).
- `base_currency` (string, default `"USD"`).
- `profile_id` (int) — default BUSINESS profile used when a tool is called without `profile_id`.
- `today` (date) — the simulated current date.
- `now_utc` (datetime, ISO 8601 UTC) — the simulated current instant; every derived clock reads this.
- `clock_advance_seconds` (int, default 1) — how far each tool call advances `now_utc`.
- `guaranteed_rate_window_seconds` (int, default 180) — how long a FIXED quote's rate is held.
- `auto_cancel_after_days` (int, default 45) — How long an unfunded transfer may sit in `incoming_payment_waiting` before automatic cancellation.
- `fee_table_ref` (string) — key into the shipped `fee_schedule` reference table.
- `supported_currency_pairs` (list) — the currency pairs Wise prices for this customer.
- `compliance_review_probability` (float, default 0.0) — probability a funded transfer is flagged for compliance review (deterministic in seeded cases).

### Profile
`role`: one of the customer's Wise profiles (Business is the operative one).
- `id` (int) — Wise profile id.
- `type` (string: `PERSONAL`|`BUSINESS`).
- `firstName`, `lastName` (string) — personal only.
- `businessName` (string) — business only.
- `email` (string).
- `avatar` (string, nullable).
- `createdAt` (datetime).
- `active` (bool).

### BorderlessAccount
`role`: a Wise borderless multi-currency account the customer holds in one currency; the target for conversions and the holder of balances.
- `id` (int) — Wise account id.
- `profileId` (int).
- `currency` (string).
- `name` (string, e.g. "Business").
- `type` (string: `STANDARD`|`WALLET`).
- `status` (string: `ACTIVE`|`INACTIVE`).
- `updatedAt` (datetime).

### Balance
`role`: per-currency cash the customer holds, the funding source for transfers and conversions.
- `id` (int) — Wise balance id.
- `profileId` (int).
- `currency` (string).
- `amount` (number) — available amount in minor precision as a decimal.
- `type` (string: `AVAILABLE`) — only AVAILABLE balances are usable for funding.
- `status` (string: `ACTIVE`|`INACTIVE`).
- `createdAt` (datetime).

### Recipient (Wise "Account", the payee)
`role`: the counterparty's bank/payment details; every payout targets one recipient.
- `id` (int) — Wise account id.
- `profileId` (int).
- `accountHolderName` (string).
- `currency` (string).
- `country` (string, ISO-2).
- `type` (string) — scheme key, e.g. `iban`, `sort_code`, `aba`, `swift`, `bic`, `ach`.
- `channel` (string: `BANK_TRANSFER`|`SWIFT`|`SEPA`|`LOCAL`|`BALANCE`|`CARD`).
- `details` (object) — scheme-specific bank fields (e.g. `{iban, address}`, `{routingNumber, accountNumber, accountType, address}`, `{swiftCode, iban, ...}`).
- `legalType` (string: `PRIVATE`|`BUSINESS`).
- `fees` (object) — per-channel fee info returned by Wise.
- `validatedAt` (datetime, nullable).
- `status` (string: `valid`|`invalid`).
- `createdAt` (datetime).

### Quote
`role`: a dated price for converting source→target; the basis of a transfer.
- `id` (int) — Wise quote id.
- `uuid` (string) — the quote key a transfer references.
- `sourceCurrency`, `targetCurrency` (string).
- `sourceAmount` (number) — amount in source currency (or null when target-priced).
- `targetAmount` (number) — amount in target currency (or null when source-priced).
- `rate` (number) — applied rate.
- `rateWithoutFee` (number).
- `rateType` (string: `FIXED`|`INDICATIVE`) — FIXED when quoted with a target amount.
- `fee` (number) — the Wise fee in the source/payable currency.
- `payableAmount` (number) — total the customer pays (sourceAmount + fee for fee-in-source).
- `guaranteedTargetAmount` (number, nullable) — the guaranteed payout when `rateType=FIXED`.
- `paymentOptions` (list) — each item: `payIn`, `payOut`, `estimatedDelivery`, `smartPrice`, `notSupported`.
- `priceSetId` (int).
- `createdTime`, `expiresTime` (datetime).
- `status` (string: `ACTIVE`|`EXPIRED`|`USED`).

### Transfer
`role`: the central state machine — a cross-border payment (or own-currency conversion) from creation to completion/cancellation.
- `id` (int) — Wise transfer id.
- `uuid` (string).
- `quoteUuid` (string) — the quote the transfer uses.
- `customerTransactionId` (string) — the customer's idempotency key.
- `profileId` (int).
- `sourceCurrency`, `targetCurrency` (string).
- `sourceValue` (number) — source currency amount debited.
- `targetValue` (number) — target currency amount to pay out.
- `rate` (number).
- `totalFee` (number).
- `status` (string) — one of `incoming_payment_waiting`|`processing`|`funds_converted`|`outgoing_payment_sent`|`funds_converted_out`|`completed`|`cancelled`|`declined`.
- `targetAccount` (int, nullable) — recipient id, or the customer's own borderless account id for a conversion.
- `sourceBalance` (int, nullable) — the balance used to pay for it.
- `reference` (string).
- `created` (datetime).
- `estimatedDelivery` (string) — human delivery estimate.
- `complianceReview` (bool) — true when a compliance hold pauses the transfer.
- `error` (object, nullable) — decline reason.
- `payments` (list) — the TransferPayment records.
- `timeline` (list) — TimelineEvent records.

### TransferPayment
`role`: a funding record of a transfer.
- `id` (int).
- `type` (string: `BALANCE`|`BANK_TRANSFER`|`CARD`) — the funding method.
- `state` (string: `TRANSFER_PAYMENT_INITIATED`|`...`) — payment state.
- `currency` (string).
- `amount` (number).

### BatchTransfer
`role`: a group of payouts that share one quote and execute together.
- `id` (int) — Wise batch id.
- `profile` (int) — profile id.
- `quoteUuid` (string) — the shared quote.
- `name` (string) — batch name.
- `sourceBalance` (int, nullable) — the funding balance.
- `status` (string: `IN_PROGRESS`|`COMPLETED`|`CANCELLED`).
- `transfers` (list) — the child Transfer records.
- `created` (datetime).

### TimelineEvent
`role`: one milestone in a transfer's tracking history.
- `title` (string), e.g. "Transfer received".
- `context` (string) — the transfer status at that milestone.
- `status` (string: `COMPLETED`|`IN_PROGRESS`).
- `timestamp` (datetime), `date` (string, formatted).

### Deadline
`role`: derived dated-obligation row surfaced to the operator.
- `deadline_id` (string).
- `category` (string: `quote_expiry`|`funding_due`|`delivery_estimate`|`batch_run`).
- `subject_type`, `subject_id` (string).
- `obligation` (string) — human description.
- `basis_at` (datetime).
- `due_at` (datetime).
- `days_remaining` (number).
- `status` (string: `upcoming`|`due_soon`|`overdue`).
- `consequence` (string).

### ReferenceTable
`role`: shipped controlled vocabularies every tool validates against.
- `table` (string), `code` (string), `description` (string), `attributes` (object), `terminal` (bool).

## 4. Tools

One environment, self-contained. 25 tools (under the 30 ceiling), each mapping to a Wise API operation. Tools that only discover a valid identifier, advance core state, verify an effect, or recover are selected; thin getters and admin endpoints are excluded (see "Excluded" note below).

- `get_desk_profile` — **goal**: return DeskProfile (`today`, `now_utc`, quote window, fee table, supported pairs) so every dated rule is known. **params**: none. **return**: DeskProfile. **errors**: none.
- `get_reference_data` — **goal**: return valid codes for a shipped table. **params**: `table` (string). **return**: ReferenceTable rows. **errors**: `TABLE_NOT_FOUND` for an unknown table.
- `list_profiles` — **goal**: discover the customer's profiles to obtain a `profile_id` (Wise `GET /v1/profiles`). **params**: `limit` (int, default 20). **return**: `Profile[]`. **errors**: none.
- `list_accounts` — **goal**: discover borderless Accounts to find target accounts for conversions and balance holdings. **params**: `profile_id` (int, default desk profile), `currency` (string, optional), `limit` (int, default 20). **return**: `BorderlessAccount[]`. **errors**: none.
- `list_balances` — **goal**: inspect per-currency AVAILABLE cash before quoting/funding (Wise `GET /v1/balances`). **params**: `profile_id` (int, default desk profile), `currency` (string, optional), `limit` (int, default 20). **return**: `Balance[]`. **errors**: none.
- `get_balance` — **goal**: read a single balance including current amount. **params**: `balance_id` (int). **return**: `Balance`. **errors**: `BALANCE_NOT_FOUND`.
- `get_currency_pair` — **goal**: report the live indicative rate for a pair and whether it is supported (Wise `GET /v1/currency-pairs`). **params**: `source` (string), `target` (string). **return**: `{source, target, rate, rateType, supported}`. **errors**: `PAIR_NOT_SUPPORTED` when not in `supported_currency_pairs`.
- `create_quote` — **goal**: price a source→target transfer, returning rate/fee/payment options/delivery estimate (Wise `POST /v1/quotes`). **params**: `source_currency` (string), `target_currency` (string), `source_amount` (number, optional), `target_amount` (number, optional), `target_account_id` (int, optional — locks payment options), `rate_type` (string, optional: default `INDICATIVE`; passing `target_amount` forces `FIXED`), `pay_in` (string, optional), `pay_out` (string, optional), `profile_id` (int, default desk profile). Give exactly one of `source_amount`/`target_amount`. **behavior**: compute `rate` from the pair's indicative rate with any account fee adjustment; compute `fee` from the fee_schedule; when `target_amount` is provided set `rateType=FIXED`, lock `guaranteedTargetAmount = targetAmount`, set `expiresTime = now + guaranteed_rate_window_seconds`; else `rateType=INDICATIVE`, `expiresTime` null. Set `payableAmount = sourceAmount + fee`. Populate `paymentOptions` from the target currency's channels with `estimatedDelivery`. **return**: `Quote`. **errors**: `VALIDATION_ERROR` (neither/both amounts), `PAIR_NOT_SUPPORTED`, `FEE_SCHEDULE_MISSING`.
- `get_quote` — **goal**: re-read a quote's rate/fee/window/status (Wise `GET /v1/quotes/{id}`). **params**: `quote_id` (int). **return**: `Quote`. **errors**: `QUOTE_NOT_FOUND`.
- `list_recipients` — **goal**: find a payee's recipient id (Wise `GET /v1/accounts`). **params**: `profile_id` (int, default desk profile), `currency` (string, optional), `query` (string, optional), `limit` (int, default 20). **return**: `Recipient[]`. **errors**: none.
- `get_recipient` — **goal**: read a recipient's details and validation status. **params**: `recipient_id` (int). **return**: `Recipient`. **errors**: `RECIPIENT_NOT_FOUND`.
- `create_recipient` — **goal**: add a counterparty's bank/payment details (Wise `POST /v1/accounts`). **params**: `profile_id` (int, default desk profile), `account_holder_name` (string), `currency` (string), `country` (string), `type` (string), `details` (object), `legal_type` (string, default `PRIVATE`). **behavior**: create the Recipient, set `status=invalid` until validated; infer `channel` from `type`/`currency`/`country`. **return**: `Recipient`. **errors**: `VALIDATION_ERROR` (missing/invalid bank fields for the scheme).
- `validate_recipient` — **goal**: confirm the recipient's details are valid before funding (Wise `POST /v1/validate-account`). **params**: `recipient_id` (int). **behavior**: run scheme checks (e.g., IBAN checksum, ABA/US routing shape, sort code); set `status=valid|invalid` and `validatedAt`. **return**: `{recipient, validation}`. **errors**: none (invalid detail yields `status=invalid` in the body, not an error).
- `create_transfer` — **goal**: open a transfer against a quote (Wise `POST /v1/transfers`). **params**: `target_account_id` (int), `quote_uuid` (string), `customer_transaction_id` (string), `reference` (string, optional), `source_balance_id` (int, optional), `profile_id` (int, default desk profile). **behavior**: require an ACTIVE quote (reject EXPIRED/USED); require a valid target account; create the Transfer in `incoming_payment_waiting`; set `sourceValue/targetValue/rate/totalFee` from the quote; mark the quote `USED`; expose `estimatedDelivery` from the chosen payment option. `customer_transaction_id` is idempotent (reuses an existing transfer). **return**: `Transfer`. **errors**: `QUOTE_EXPIRED`, `QUOTE_USED`, `INVALID_TARGET_ACCOUNT`, `DUPLICATE_TRANSACTION` (same `customer_transaction_id` with different payload).
- `get_transfer` — **goal**: read status, amounts, payments, compliance hold, timeline (Wise `GET /v1/transfers/{id}`). **params**: `transfer_id` (int). **return**: `Transfer`. **errors**: `TRANSFER_NOT_FOUND`.
- `list_transfers` — **goal**: the work queue of transfers by profile/status (Wise `GET /v1/transfers`). **params**: `profile_id` (int, default desk profile), `status` (string, optional), `since` (datetime, optional), `limit` (int, default 20). **return**: `Transfer[]`. **errors**: none.
- `fund_transfer` — **goal**: advance a transfer by paying from a Balance or fetching bank-transfer instructions (Wise `POST /v1/transfers/{id}/payments`). **params**: `transfer_id` (int), `payment_type` (string: `BALANCE`|`BANK_TRANSFER`), `source_balance_id` (int, required for `BALANCE`). **behavior**: for `BALANCE`, debit the source balance by `payableAmount` (reject if insufficient), write a TransferPayment (`BALANCE`, `TRANSFER_PAYMENT_INITIATED`), and advance status to `processing`; on deterministic compliance seeds set `complianceReview=true` and hold in `processing`. For `BANK_TRANSFER`, return the customer's funding instructions, leave the transfer in `incoming_payment_waiting` (funds expected), and TTL the transfer for late arrival. **return**: `{payments, status, bankInstructions?}`. **errors**: `INSUFFICIENT_BALANCE`, `TRANSFER_STATE_INVALID` (not pending), `BALANCE_NOT_FOUND`.
- `cancel_transfer` — **goal**: cancel a funded transfer before funds leave (Wise `POST /v1/transfers/{id}/cancel`). **params**: `transfer_id` (int), `reason` (string, optional). **behavior**: allowed only while `incoming_payment_waiting` (for `BANK_TRANSFER`) or before conversion completes; refunds any debited balance to its AVAILABLE balance; set `status=cancelled`. **return**: `Transfer`. **errors**: `CANCELLATION_WINDOW_EXPIRED` (once conversion started).
- `list_transfer_timeline` — **goal**: read the tracking milestones of a transfer (Wise `GET /v1/transfers/{id}/timeline`). **params**: `transfer_id` (int). **return**: `TimelineEvent[]`. **errors**: `TRANSFER_NOT_FOUND`.
- `convert_balance` — **goal**: move money between the customer's own currencies — quote with a target borderless account, create and fund the transfer, target a borderless account (Wise conversion pattern). **params**: `source_balance_id` (int), `target_currency` (string), `amount` (number), `reference` (string, optional), `profile_id` (int, default desk profile). **behavior**: find the target borderless account in `target_currency`; create a FIXED quote (targetAmount derived at the rate), create a transfer with `targetAccount` = the borderless account id, then fund from `source_balance`. Advance statuses to `completed` on the same lifecycle. Credit the target balance. **return**: `Transfer`. **errors**: `TARGET_ACCOUNT_NOT_FOUND`, `INSUFFICIENT_BALANCE`, `IDENTICAL_CURRENCIES`.
- `create_batch_transfer` — **goal**: open a batch that shares one quote (Wise `POST /v1/batch-transfers`). **params**: `profile_id` (int, default desk profile), `quote_uuid` (string), `name` (string), `source_balance_id` (int, optional). **behavior**: require an ACTIVE quote; create the batch in `IN_PROGRESS`; the quote is held by the batch. **return**: `BatchTransfer`. **errors**: `QUOTE_EXPIRED`, `QUOTE_USED`.
- `get_batch_transfer` — **goal**: read a batch and its child transfers (Wise `GET /v1/batch-transfers/{id}`). **params**: `batch_id` (int). **return**: `BatchTransfer`. **errors**: `BATCH_NOT_FOUND`.
- `fund_batch_transfer` — **goal**: execute all batch payments from a balance (Wise `POST /v1/batch-transfers/{id}/payments`). **params**: `batch_id` (int), `source_balance_id` (int). **behavior**: validate the batch is `IN_PROGRESS` and the quote is still active; debit the balance by the sum of `payableAmount`s (reject if insufficient); create each child transfer (its own `customerTransactionId`), fund in `BALANCE` mode, and advance to `processing`→`completed` per the lifecycle; mark the batch `COMPLETED`. **return**: `BatchTransfer`. **errors**: `INSUFFICIENT_BALANCE`, `BATCH_STATE_INVALID`, `QUOTE_EXPIRED`.
- `list_deadlines` — **goal**: derived dated inventory: `quote_expiry`, `funding_due`, `delivery_estimate`, `batch_run` obligations vs `now_utc`. **params**: `category` (string, optional), `subject_id` (int, optional), `horizon_days` (int, default 30), `include_overdue` (bool, default true). **return**: `Deadline[]`. **errors**: none.
- `check_compliance` — **goal**: audit gate recomputing all clocks and cross-checks — expired/unused quotes, unfunded-over-grace transfers, compliance holds pending, batch quote coverage, balance sufficiency. **params**: `transfer_id` (int, optional), `batch_id` (int, optional), `as_of` (datetime, default `now`). **return**: `{status, findings[]}` where findings carry `level` (`error`|`warning`), `rule`, `message`, `remediation`. **errors**: none.

**Excluded source operations** (redundant or peripheral for the selected core use cases): address/personal-details mutation endpoints; `GET /v1/account-requirements` (folded into `validate_recipient`); `POST /v1/point-payments`; `GET /v1/transfers/{id}/delivery-information` (folded into timeline/delivery); webhook subscription endpoints (`POST /v1/subscriptions`); `GET /v1/activity`; `GET /v1/rates` (folded into `get_currency_pair`); the list form of `GET /v1/currency-pairs` (shipped as reference data); onboarding/KYC admin methods; and account-closing/admin operations.

## 5. State & Rules

**Transfer status machine** (canonical Wise lifecycle). `create_transfer` opens a transfer in `incoming_payment_waiting`. `fund_transfer` (`BALANCE`) debits the balance and moves it to `processing`. On conversion the status advances `processing → funds_converted`; on payout dispatch `funds_converted → outgoing_payment_sent`; then for bank payouts `outgoing_payment_sent → funds_converted_out → completed`. A deterministic compliance seed may hold a transfer in `processing` with `complianceReview=true` until a later fund/tick clears it; a failed compliance check drives a `declined` terminal state with an `error` body. `cancel_transfer` is allowed only from `incoming_payment_waiting` (BANK_TRANSFER, funds not yet converted) and moves the transfer to `cancelled`, refunding any debited balance. From `funds_converted` onward cancellation is refused (`CANCELLATION_WINDOW_EXPIRED`).

**Quote validity**. A `FIXED` quote holds its rate for `guaranteed_rate_window_seconds` (default 180 of clock) after `createdTime`; `create_transfer` or `fund_batch_transfer` against an EXPIRED quote fails with `QUOTE_EXPIRED`. An `INDICATIVE` quote has no guarantee and is usable until superseded. A quote becomes `USED` the moment its transfer (or batch) is created and cannot back a second transfer (`QUOTE_USED`).

**Funding deadline (temporal)**. A transfer may sit in `incoming_payment_waiting` for at most `auto_cancel_after_days` (default 45) from creation; the environment auto-cancels it at that point. `fund_transfer` with `BANK_TRANSFER` leaves funds uncredited and the transfer waits; late credit beyond the deadline advances to cancel/refund.

**Fee & payable rules**. `fee` is computed from the shipped `fee_schedule` (a fixed fee plus a small basis-point margin above mid-market, with a per-currency minimum). `payableAmount = sourceAmount + fee` (fee-in-source). `rateWithoutFee` equals the rate before the margin; `targetAmount = rate × sourceAmount`; `guaranteedTargetAmount` equals `targetAmount` when FIXED. `totalFee` on a transfer equals the quote fee.

**Balance rules**. Funding and conversion debit the source AVAILABLE balance only if its `amount` covers the `payableAmount`/credited amount, else `INSUFFICIENT_BALANCE`. A `convert_balance` requires a target borderless account in a different currency; its payout credits that balance on completion. Only `AVAILABLE`/`ACTIVE` balances are usable.

**Temporal rules (derived on demand from DeskProfile.now_utc)**. `quote_expiry` at `createdTime + guaranteed_rate_window_seconds`; `funding_due` at `created + auto_cancel_after_days`; `delivery_estimate` from the transfer's payment option (e.g. "by 4pm" today, or a 2-day estimate); `batch_run` at the shared quote's expiry. All appear in `list_deadlines` and are verified by `check_compliance`.

## 6. Reference Data

Shipped tables, 10-20 realistic entries each.

**`currency`** (code, name, digits): `GBP` British pound 2; `EUR` Euro 2; `USD` US dollar 2; `CAD` Canadian dollar 2; `AUD` Australian dollar 2; `NZD` New Zealand dollar 2; `PLN` Polish złoty 2; `SEK` Swedish krona 2; `DKK` Danish krone 2; `NOK` Norwegian krone 2; `CZK` Czech koruna 2; `HUF` Hungarian forint 2; `RON` Romanian leu 2; `BGN` Bulgarian lev 2; `CHF` Swiss franc 2; `JPY` Japanese yen 0; `TRY` Turkish lira 2; `INR` Indian rupee 2; `SGD` Singapore dollar 2; `HKD` Hong Kong dollar 2.

**`currency_pair`** (source, target, indicative_rate, supports_fixed): `GBP→EUR` 1.1745 true; `EUR→USD` 1.0870 true; `GBP→USD` 1.2750 true; `USD→EUR` 0.9200 true; `USD→JPY` 151.25 false; `GBP→INR` 106.10 true; `EUR→PLN` 4.3200 true; `USD→CAD` 1.3670 true; `AUD→USD` 0.6530 true; `GBP→CHF` 1.1180 true; `EUR→CZK` 25.40 true; `USD→TRY` 32.60 false; `NZD→USD` 0.6090 true; `SEK→EUR` 0.0884 true; `JPY→GBP` 0.00524 false. (A pair not listed is `PAIR_NOT_SUPPORTED`.)

**`rate_type`**: `FIXED`, `INDICATIVE`.

**`payment_type`**: `BALANCE`, `BANK_TRANSFER`, `CARD`, `SWIFT`.

**`channel`** (pay-in/pay-out): `BALANCE`, `CARD`, `BANK_TRANSFER`, `SWIFT`, `SEPA`, `LOCAL`. `estimatedDelivery` hints per channel: `"by 4pm"`, `"by tomorrow"`, `"in 2 days"`, `"in 3-5 days"`.

**`profile_type`**: `PERSONAL`, `BUSINESS`.

**`status`** (transfer statuses): `incoming_payment_waiting`, `processing`, `funds_converted`, `outgoing_payment_sent`, `funds_converted_out`, `completed`, `cancelled`, `declined`. Recipient status: `valid`, `invalid`. Quote status: `ACTIVE`, `EXPIRED`, `USED`.

**`fee_schedule`** (source_currency, fixed_fee, percent, min_charge): `GBP` 2.86 0.34% 0.50; `EUR` 3.57 0.41% 0.50; `USD` 3.57 0.43% 0.75; `CAD` 5.00 0.34% 0.75; `AUD` 4.50 0.34% 1.00; `JPY` 757 0.55% 20; `INR` 300 0.38% 0.50; `PLN` 12.34 0.30% 1.00; `CHF` 3.57 0.36% 0.50; `SEK` 37.50 0.36% 5.00.

**`rate_type_deadline` / `deadline_rule`** (category, rule, default, consequence): `quote_expiry` `guaranteed_rate_window_seconds` 180 "rate no longer guaranteed; re-quote"; `funding_due` `auto_cancel_after_days` 45 "unfunded transfer auto-cancelled"; `delivery_estimate` from payment option "payout arrives by estimate"; `batch_run` quote expiry "batch must execute before quote expires".

## 7. Response Examples

Shapes follow Wise API conventions from the public documentation (ISO-8601 UTC timestamps, numeric amounts and rates, dashed UUIDs, numeric object ids).

**`create_quote` 200** (FIXED via `target_amount`):
```json
{
  "id": 123,
  "uuid": "9f7c2e81-4a6d-4c9a-9f20-5b1d3e7a0c41",
  "sourceCurrency": "GBP",
  "targetCurrency": "EUR",
  "rate": 1.1745,
  "createdTime": "2024-03-01T09:00:00.000Z",
  "rateType": "FIXED",
  "sourceAmount": 1000.00,
  "targetAmount": 1174.50,
  "fee": 3.57,
  "rateWithoutFee": 1.1788,
  "payableAmount": 1003.57,
  "guaranteedTargetAmount": 1174.50,
  "paymentOptions": [
    { "payOut": "BANK_TRANSFER", "payIn": "BALANCE", "estimatedDelivery": "by 4pm", "smartPrice": true, "notSupported": false },
    { "payOut": "BANK_TRANSFER", "payIn": "CARD", "estimatedDelivery": "by 4pm", "smartPrice": false, "notSupported": false }
  ],
  "priceSetId": 1,
  "expiresTime": "2024-03-01T09:03:00.000Z",
  "status": "ACTIVE"
}
```

**`create_transfer` 200**:
```json
{
  "id": 456,
  "uuid": "b3f6a9d2-3c8e-4f1a-8d0b-9a2c1f3e7b50",
  "quoteUuid": "9f7c2e81-4a6d-4c9a-9f20-5b1d3e7a0c41",
  "customerTransactionId": "pay-2024-0001",
  "profileId": 789,
  "sourceCurrency": "GBP",
  "targetCurrency": "EUR",
  "sourceValue": 1003.57,
  "targetValue": 1174.50,
  "rate": 1.1745,
  "totalFee": 3.57,
  "status": "incoming_payment_waiting",
  "targetAccount": 333,
  "sourceBalance": 1001,
  "reference": "Invoice #8812",
  "created": "2024-03-01T09:02:00.000Z",
  "estimatedDelivery": "by 4pm",
  "complianceReview": false,
  "payments": [],
  "timeline": [
    { "title": "Transfer created", "context": "incoming_payment_waiting", "status": "COMPLETED", "timestamp": "2024-03-01T09:02:00.000Z", "date": "1 Mar 2024" }
  ]
}
```

**`fund_transfer` 201 (payment_type=BALANCE)**:
```json
{
  "payments": [
    { "id": 812, "type": "BALANCE", "state": "TRANSFER_PAYMENT_INITIATED", "currency": "GBP", "amount": 1003.57 }
  ],
  "status": "processing"
}
```
A follow-up `get_transfer` shows `funds_converted → outgoing_payment_sent → completed` as the clock advances, each stage writing a TimelineEvent.

**`get_transfer` 200 (completed)**:
```json
{
  "id": 456,
  "quoteUuid": "9f7c2e81-4a6d-4c9a-9f20-5b1d3e7a0c41",
  "customerTransactionId": "pay-2024-0001",
  "sourceCurrency": "GBP",
  "targetCurrency": "EUR",
  "sourceValue": 1003.57,
  "targetValue": 1174.50,
  "rate": 1.1745,
  "totalFee": 3.57,
  "status": "completed",
  "estimatedDelivery": "by 4pm",
  "complianceReview": false,
  "payments": [
    { "id": 812, "type": "BALANCE", "state": "TRANSFER_PAYMENT_INITIATED", "currency": "GBP", "amount": 1003.57 }
  ],
  "timeline": [
    { "title": "Transfer created", "context": "incoming_payment_waiting", "status": "COMPLETED", "timestamp": "2024-03-01T09:02:00.000Z", "date": "1 Mar 2024" },
    { "title": "Payment received", "context": "processing", "status": "COMPLETED", "timestamp": "2024-03-01T09:02:30.000Z", "date": "1 Mar 2024" },
    { "title": "Money converted", "context": "funds_converted", "status": "COMPLETED", "timestamp": "2024-03-01T09:03:00.000Z", "date": "1 Mar 2024" },
    { "title": "Sent to recipient bank", "context": "outgoing_payment_sent", "status": "COMPLETED", "timestamp": "2024-03-01T09:04:00.000Z", "date": "1 Mar 2024" },
    { "title": "Funds received", "context": "completed", "status": "COMPLETED", "timestamp": "2024-03-01T09:05:00.000Z", "date": "1 Mar 2024" }
  ]
}
```

**`list_balances` 200** (Wise `GET /v1/balances` envelope — a top-level array):
```json
[
  { "id": 1001, "profileId": 789, "currency": "GBP", "amount": 2517.35, "type": "AVAILABLE", "status": "ACTIVE", "createdAt": "2023-11-04T00:00:00.000Z" },
  { "id": 1002, "profileId": 789, "currency": "EUR", "amount": 1174.50, "type": "AVAILABLE", "status": "ACTIVE", "createdAt": "2023-11-04T00:00:00.000Z" },
  { "id": 1003, "profileId": 789, "currency": "USD", "amount": 0.00, "type": "AVAILABLE", "status": "ACTIVE", "createdAt": "2023-11-04T00:00:00.000Z" }
]
```

**`create_recipient` 200** (Wise `POST /v1/accounts`):
```json
{
  "id": 333,
  "profileId": 789,
  "accountHolderName": "Acme Supplies GmbH",
  "currency": "EUR",
  "country": "DE",
  "type": "iban",
  "channel": "BANK_TRANSFER",
  "details": {
    "iban": "DE89 3704 0044 0532 0130 00",
    "address": { "city": "Berlin", "countryCode": "DE", "postCode": "10115" }
  },
  "legalType": "BUSINESS",
  "fees": { "transferwise": 0 },
  "validatedAt": "2024-03-01T08:50:00.000Z",
  "status": "valid",
  "createdAt": "2024-03-01T08:48:00.000Z"
}
```

**Error envelope 400** (Wise `VALIDATION_ERROR` convention used by `create_transfer` when the quote has expired):
```json
{
  "timestamp": "2024-03-01T09:04:00.000Z",
  "status": 400,
  "error": "Bad Request",
  "errorName": "VALIDATION_ERROR",
  "message": "Validation failed",
  "path": "/v1/transfers",
  "violations": [
    { "property": "quoteUuid", "message": "quote has expired" }
  ]
}
```

**`convert_balance` returned `Transfer` (own-currency conversion onto a borderless account)**:
```json
{
  "id": 468,
  "quoteUuid": "7c1a95d0-6b4e-4a3f-9d2c-5f8e0a1b3c60",
  "customerTransactionId": "conv-2024-0221",
  "sourceCurrency": "GBP",
  "targetCurrency": "EUR",
  "sourceValue": 1003.57,
  "targetValue": 1174.50,
  "rate": 1.1745,
  "totalFee": 3.57,
  "status": "completed",
  "targetAccount": 388,
  "sourceBalance": 1001,
  "reference": "Treasury top-up",
  "created": "2024-03-01T10:00:00.000Z",
  "complianceReview": false,
  "payments": [ { "id": 819, "type": "BALANCE", "state": "TRANSFER_PAYMENT_INITIATED", "currency": "GBP", "amount": 1003.57 } ]
}
```

**`create_batch_transfer` / `get_batch_transfer` 200** (partial, with child transfers truncated):
```json
{
  "id": 777,
  "profile": 789,
  "quoteUuid": "9f7c2e81-4a6d-4c9a-9f20-5b1d3e7a0c41",
  "name": "March supplier payroll",
  "sourceBalance": 1001,
  "status": "COMPLETED",
  "created": "2024-03-01T09:10:00.000Z",
  "transfers": [
    { "id": 590, "status": "completed", "sourceCurrency": "GBP", "targetCurrency": "EUR", "targetValue": 1174.50, "targetAccount": 333 },
    { "id": 591, "status": "completed", "sourceCurrency": "GBP", "targetCurrency": "USD", "targetValue": 975.00, "targetAccount": 335 }
  ]
}
```

References: the Wise Platform public API documentation (docs.wise.com) — Profiles, borderless Accounts, Balances, Quote (`POST /v1/quotes`), Accounts/Recipients, Transfers, Transfer payments and cancel, Timeline, Batch transfers, and Currency pairs, including the status lifecycle, FIXED vs INDICATIVE rates (`guaranteedTargetAmount`), payment-option `estimatedDelivery`, and the `VALIDATION_ERROR` envelope used above.