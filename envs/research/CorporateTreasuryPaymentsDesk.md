1. **Direction**

**CorporateTreasuryPaymentsDesk** — the money-movement and reconciliation desk of a single corporate treasury department, faithfully reproducing the Modern Treasury payment-order / return / reversal / expected-payment API model ([MT], the Modern Treasury API reference at docs.moderntreasury.com). It fills the gap that no existing environment owns: actually moving and tracking money across banking rails (ACH, wire, check), handling inbound ACH returns, and running positive-pay verification on counterparty-initiated debits — the treasury-side counterpart to the receivables (Stripe) desk and the payroll-dispersal desk already in the catalogue.

2. **Overview**

The desk moves money between the company's **InternalAccounts** and counterparty **BankAccounts** by posting **PaymentOrders**, routing them through a dollar-tiered **approval workflow**, submitting them to the bank, and tracking each attempt to settlement [MT:Payment Orders]. It also owns inbound money movement: **ACHReturns** of posted credits (which must be reprocessed or the order voided within NACHA windows) and **counterparty-initiated ACH debits**, which must be reconciled against **ExpectedPayments** (positive pay) before funds leave the account [MT:Returns, MT:Expected Payments, NACHA]. Erroneous payments are corrected with **Reversals** [MT:Reversals]. Counterparty bank accounts are onboarded and verified via **micro-deposits** before high-value payments are permitted [MT:Bank Accounts]. Every dated obligation (micro-deposit expiry, ACH return window, expected-payment verification, stale-order action) is derived on demand against `DeskProfile.today`. The company's treasury position is the running balance on each InternalAccount; the full double-entry general ledger (Modern Treasury's separate "Ledger" product) is intentionally out of scope.

3. **Entities**

**DeskProfile** — the single desk identity and configuration that every derivation reads.
- `desk_id` (uuid, PK) — internal key.
- `treasury_org_name` (string) — e.g. "Atlas Foods, Inc. Treasury".
- `default_currency` (string, default `"USD"` [enums:currencies]) — native currency of new orders and accounts.
- `default_payment_type` (string, default `"ach"`) — default rail.
- `first_approval_limit_usd` (int, default `250000`) — single-approver ceiling; orders above fall to second level [MT:payment approval].
- `second_approval_limit_usd` (int, default `1000000`) — two-approver ceiling; above is blocked pending legal sign-off.
- `micro_deposit_verification_days` (int, default `30`) — window to complete a micro-deposit verification after starting it [MT:bank account verification].
- `ach_return_horizon_days` (int, default `60`) — max look-back for flagging an inbound ACH return [NACHA:return timeframes].
- `positive_pay_dispute_days` (int, default `2`) — business days allowed to dispute a single/double-attempt expected payment before it ejects to the gross-exception queue.
- `policy_windows` (map) — named windows the deadline inventory references.
- `today` (date) — the simulated current date every `days_remaining`/`due_at` computation reads.

**Counterparty** — the party the treasury transacts with; the owner of the bank accounts that receive (or source) funds [MT:Counterparties].
- `id` (uuid, PK) — e.g. `1a1bc6d2-…`.
- `object` (enum, default `"counterparty"`).
- `live_mode` (bool).
- `name` (string) — display name.
- `type` (enum `business|individual`, default `business`) [enums:counterparty_types]. Verified accounts of `individual` parties are subject to the same single-attempt positive-pay rule.
- `email` (string).
- `legal_entity_type` (string) — e.g. `"LLC"`.
- `metadata` (map).
- `created_at` / `updated_at` (ISO-8601).

**BankAccount** (external, counterparty-side account) [MT:Bank Accounts]
- `id` (uuid, PK) — e.g. `a5c2f9e1-…`.
- `object` (enum, default `"external_account"`).
- `counterparty_id` (uuid FK→Counterparty).
- `name` (string) — account label.
- `bank_name` (string).
- `account_type` (enum `checking|savings`, default `checking`).
- `account_number` (string) — entered raw; only last4 persisted in read-back.
- `routing_number` (string) — 9-digit ABA routing number.
- `status` (enum `pending|verified|failed`, default `pending`) [MT:bank account status].
- `verification` (object):
  - `micro_deposit_amounts` (array[2] of int cents) — the two deposited amounts when plain-text/RawRTP verification is used [MT:micro-deposits].
  - `verification_started_at` (datetime).
  - `verification_expires_at` (datetime) — `started_at + micro_deposit_verification_days`.
  - `verification_status` (enum `pending|awaiting_amounts|verified|failed`, default `pending`).
- `metadata` (map).
- `created_at` / `updated_at`.

**InternalAccount** — the company's own account; the treasury-position ledger holder [MT:Internal Accounts].
- `id` (uuid, PK) — e.g. `4e0f8cde-…`.
- `object` (enum, default `"internal_account"`).
- `name` (string).
- `currency` (string, default `"USD"`).
- `current_balance` (int, minor units) — running position after all settled orders/returns/debits/reversals.
- `available_balance` (int) — `current_balance` net of still-processing outbound orders.
- `account_number` / `routing_number` (string).
- `created_at` / `updated_at`.

**PaymentOrder** — the instruction to move money; the desk's central state machine [MT:Payment Orders].
- `id` (uuid, PK) — e.g. `b8de4b0a-…`.
- `object` (enum, default `"payment_order"`).
- `live_mode` (bool).
- `status` (enum `needs_approval|approved|submitted|processing|settled|needs_review|failed|returned|reversed`) [MT:payment order statuses].
- `type` (enum `ach|wire|check`, default `ach`) [enums:payment_types].
- `direction` (enum `credit|debit`, default `credit`) — credit pushes money out to a counterparty (the common case); debit (ACH only) pulls from a verified counterparty account.
- `source_account` (uuid FK→InternalAccount).
- `receiving_account` (uuid FK→BankAccount).
- `counterparty_id` (uuid FK→Counterparty).
- `amount` (int, minor units) — e.g. `250000` = $2,500.00.
- `currency` (string, default `"USD"`).
- `effective_date` (date) — the date the funds should move; can be future.
- `process_on` (date) — earliest date the order may be submitted; defaults to `effective_date`.
- `credit_type` (string, nullable) — e.g. `"ccd"`, `"ppd"`, `"web"` for ACH [MT:credit types].
- `approvals` (map) — `{first_approved_by, second_approved_by, approved_at}`.
- `attempt_count` (int, default `0`) — number of submissions [MT:payment order attempts].
- `return_reason` (string, nullable) — set when `status == returned` [NACHA].
- `return_ids` (array) — linked ACHReturns. [MT:Returns].
- `reversal_ids` (array) — linked Reversals [MT:Reversals].
- `metadata` (map).
- `created_at` / `updated_at`.

**PaymentOrderAttempt** — one submission of an order to the bank; carries the failure that drives the needs_review branch [MT:payment order attempts].
- `id` (uuid, PK).
- `payment_order_id` (uuid FK→PaymentOrder).
- `attempt_number` (int).
- `status` (enum `submitted|processing|settled|failed`) [MT:attempt statuses].
- `submitted_at` (datetime).
- `error` (string, nullable) — e.g. `"routing_error"`, `"insufficient_funds"` [enums:error_codes].
- `fee` (int minor units) — bank fee for the attempt.

**ACHReturn** — an inbound return event on a previously-settled or submitted credit [MT:Returns, NACHA return codes].
- `id` (uuid, PK).
- `payable_id`/`payment_order_id` (uuid FK→PaymentOrder).
- `returnable_payment_type` (enum, default `"payment_order"`) [MT:returnable types].
- `return_reason` (string) — NACHA code, e.g. `R01`, `R02`, `R05`, `R07` [enums:return_reasons].
- `return_reason_notes` (string) — human description.
- `transaction_reference` (string) — bank trace/reference.
- `amount` (int minor units).
- `currency` (string).
- `status` (enum `pending|processing|settled|failed`) [MT:return statuses].
- `received_at` (datetime).
- `created_at` / `updated_at`.

**Reversal** — reversal of a settled/returned payment to pull the money back or correct a mistake [MT:Reversals].
- `id` (uuid, PK).
- `payment_order_id` (uuid FK→PaymentOrder).
- `reversal_reason` (enum `duplicate|incorrect_amount|unauthorized|stop_payment|other`) [enums:reversal_reasons].
- `amount` (int minor units) — defaults to the order amount.
- `currency` (string).
- `status` (enum `pending|processing|settled|failed`) [MT:reversal statuses].
- `created_at` / `updated_at`.

**ExpectedPayment** — a positive-pay expectation for a counterparty-initiated (pull) ACH debit against an internal account [MT:Expected Payments].
- `id` (uuid, PK).
- `object` (enum, default `"expected_payment"`).
- `payment_order_id` (uuid FK→PaymentOrder, nullable) — set when the desk itself posted the debit.
- `direction` (enum, default `"debit"`) [MT:expected payment directions].
- `type` (enum `ach`, default) [MT:expected payment types].
- `currency` (string).
- `amount` (int minor units) — the exact expected debit, when known.
- `amount_lower_bound` / `amount_upper_bound` (int) — tolerance window; defaults to ±10% when only an estimate is known.
- `counterparty_id` (uuid FK→Counterparty).
- `internal_account_id` (uuid FK→InternalAccount).
- `verification_status` (enum `single_attempt|double_attempt|duplicate`) [MT:expected payment verification statuses].
- `status` (enum `unverified|pending|verified|exception`) [MT:expected payment statuses].
- `posted_at` (datetime, nullable) — when the matching debit actually hit the account.
- `created_at` / `updated_at`.

**Deadline** — the derived dated obligation inventory; never stored, computed on demand against `DeskProfile.today` [deadline derivation pattern used by the other desks].
- `deadline_id` (uuid) — derived key.
- `kind` (enum `micro_deposit_expiry|ach_return_window|positive_pay_dispute|approval_pending|payment_process|stale_order|payment_failed_action`).
- `subject_type` (enum `bank_account|payment_order|return|expected_payment|reversal`).
- `subject_id` (uuid).
- `basis_field` / `basis_at` (string / datetime) — what clock was started.
- `due_at` (datetime) — derived deadline.
- `days_remaining` (int) — sign-wrapped from `today`.
- `status` (enum `open|due|overdue`).
- `consequence` (string) — e.g. "Bank account reverts to unverified and must be re-verified".]

4. **Tools** (29)

Enumerations of every tool's parameters, behavior, return and errors follow. Each maps to a Modern Treasury endpoint ([MT:…]) and serves one of five core use cases (UC1 counterparty bank-account onboarding; UC2 payment-order approve→submit→settle; UC3 ACH-return handling; UC4 positive-pay; UC5 ledger-position reconciliation and the deadline inventory).

**get_desk_profile** — UC preconditions. Params: none. Behavior: returns DeskProfile, supplying `today`, approval limits, micro-deposit and positive-pay windows, and the default currency/rail read by every other tool. Return: `DeskProfile`. Errors: none. Source [MT:authentication/config].

**get_reference_data** — UC all. Params: `table` (one of `return_reasons`, `payment_types`, `directions`, `account_types`, `counterparty_types`, `reversal_reasons`, `verification_statuses`, `order_statuses`, `error_codes`, `currencies`, `credit_types`, `deadline_categories`). Behavior: returns the shipped code table (10–20 rows each). Return: `{"table":..., "items":[...]}`. Errors: `invalid_param` for unknown table. [MT:enum reference].

**list_counterparties** — UC1 discovery. Params: `name`, `type`, `limit` (default 20), `cursor`. Behavior: page of counterparties. Return: paged list envelope `{data, has_more, object:"list"}`. Errors: `invalid_param`. [MT:GET /api/counterparties].

**get_counterparty** — UC1. Params: `counterparty_id`. Behavior: full counterparty with its bank accounts nested. Return: Counterparty. Errors: `not_found`. [MT:GET /api/counterparties/{id}].

**create_counterparty** — UC1. Params: `name`, `type` (default business), `email`, `legal_entity_type`, `metadata`. Behavior: creates the record. Return: Counterparty (id). Errors: `invalid_param` (missing name). [MT:POST /api/counterparties].

**list_counterparty_accounts** — UC1. Params: `counterparty_id`, `status`, `limit`, `cursor`. Return: paged list of BankAccount. Errors: `not_found`. [MT:GET /api/counterparties/{id}/bank_accounts].

**get_counterparty_account** — UC1/UC4/UC5. Params: `bank_account_id`. Behavior: read a BankAccount incl. verification block and routable status. Return: BankAccount. Errors: `not_found`. [MT:GET bank_accounts/{id}].

**create_counterparty_account** — UC1. Params: `counterparty_id`, `name`, `bank_name`, `account_type` (default checking), `account_number`, `routing_number`, `verification_mechanism` (`plaid` | `micro_deposits`). Behavior: creates BankAccount in `status=pending`; if `micro_deposits`, triggers two simulated micro-deposits into it, records `verification_started_at` and `verification_expires_at = today + micro_deposit_verification_days`, and sets `verification_status=awaiting_amounts`. Return: BankAccount. Errors: `invalid_param` (bad routing number), `duplicate_account`. [MT:POST /api/bank_accounts].

**start_bank_account_verification** — UC1. Params: `bank_account_id`. Behavior: (re)starts micro-deposit verification; resets expiry window. Return: BankAccount with `verification.verification_status=awaiting_amounts`. Errors: `invalid_state` if already verified. [MT:bank account verification].

**complete_bank_account_verification** — UC1. Params: `bank_account_id`, `micro_deposit_amounts` (array of two ints). Behavior: matches the two supplied amounts against `verification.micro_deposit_amounts`. Match → `status=verified`, `verification_status=verified`; mismatch → `verification_status=failed` (three failures on the same verification permanently fail it). Attempted after `verification_expires_at` → rejected, account must be re-started. Return: BankAccount. Errors: `invalid_param`, `expired_verification`, `verification_failed`. [MT:micro-deposit verification].

**list_internal_accounts** — UC2/UC5 discovery. Params: `limit`, `cursor`. Return: paged InternalAccounts. Errors: none. [MT:GET /api/internal_accounts].

**get_internal_account** — UC5. Params: `internal_account_id`. Behavior: read current and available balances. Return: InternalAccount. Errors: `not_found`. [MT:GET internal_accounts/{id}].

**create_payment_order** — UC2. Params: `type` (default ach), `direction` (default credit), `source_account`, `receiving_account`, `counterparty_id`, `amount`, `currency` (default), `effective_date`, `process_on`, `credit_type`, `metadata`. Behavior: validates the accounts (internal account exists; for `direction=debit` the receiving BankAccount must be `verified`), computes `status`: `needs_approval` if `amount <= first_approval_limit`, else `needs_approval` pending first approval; blocks orders `> second_approval_limit` until a legal-signoff flag. Return: PaymentOrder (status `needs_approval`). Errors: `invalid_param` (amount ≤ 0), `unverified_account` (debit to unverified account), `over_approval_limit`. [MT:POST /api/payment_orders].

**get_payment_order** — UC2/UC3/UC5 verification read. Params: `payment_order_id`. Behavior: full order incl. nested attempts, returns, reversals. Return: PaymentOrder. Errors: `not_found`. [MT:GET payment_orders/{id}].

**list_payment_orders** — UC2/UC5 queue. Params: `status`, `internal_account_id`, `counterparty_id`, `effective_date_from/to`, `limit`, `cursor`. Return: paged PaymentOrders. Errors: `invalid_param`. [MT:GET /api/payment_orders].

**update_payment_order** — UC2 correction. Params: `payment_order_id`, `amount`, `effective_date`, `process_on`, `credit_type`, `metadata`. Behavior: allowed only while `status=needs_approval`; amends and recomputes approval tier if amount changed; clears any staged approvals. Return: PaymentOrder. Errors: `invalid_state` if not `needs_approval`. [MT:PATCH payment_orders/{id}].

**approve_payment_order** — UC2. Params: `payment_order_id`, `approver`, `approver_role` (`analyst` | `treasurer` | `controller` | `cfO`/`legal`). Behavior: records one approval. `amount <= first_approval_limit` → becomes `approved` after one. Above first limit → needs a second approval by a higher role; above second limit → requires `legal` sign-off too. Once fully approved `status=approved` and the `approval_pending` deadline closes. Return: PaymentOrder. Errors: `invalid_state` (not `needs_approval`), `invalid_approver` (self/role conflict - the same person cannot both create and single-approve), `over_approval_limit`. [MT:payment order approval].

**submit_payment_order** — UC2 advance. Params: `payment_order_id`, `simulate_bank` (default true). Behavior: requires `status=approved` and `today >= process_on`. Creates a PaymentOrderAttempt (`submitted`), sets the order `submitted`; on success advances the attempt and then the order to `processing`; when the bank accepts it settles → `status=settled`, `attempt_count+1`, posts ledger movement (source InternalAccount balance down). Failure (e.g. `routing_error`) → attempt `failed`, order `status=failed` (or `needs_review` if retryable once), opens a `payment_failed_action` deadline. Return: PaymentOrder + attempt payload. Errors: `invalid_state` (not approved), `too_early` (before process_on), `insufficient_funds`, `routing_error`. [MT:POST payment_orders/{id}/submit].

**reject_payment_order** — UC2 decision path. Params: `payment_order_id`, `reason`. Behavior: terminal for that version — order moves to `failed` and the approval inventory closes; the desk may `create_payment_order` a corrected one. Return: PaymentOrder. Errors: `invalid_state` if not `needs_approval`. [MT:payment order decline/void flow].

**list_returns** — UC3 discovery. Params: `payment_order_id`, `status`, `limit`, `cursor`. Behavior: page of ACHReturns, usually keyed to one order. Return: paged list. Errors: none. [MT:GET /api/returns].

**get_return** — UC3. Params: `return_id`. Behavior: read a return and its linked order/attempt. Return: ACHReturn. Errors: `not_found`. [MT:GET returns/{id}].

**reprocess_returned_payment** — UC3 core advance. Params: `return_id`, `action` (`reprocess` | `void`), `metadata`. Behavior: a returned order has `status=returned` and its `return_reason` set. `reprocess` → the desk re-issues a new PaymentOrder for the same amount to the same (must be re-verified) account and marks the original return `settled`; stale-returns rule: a return surfaced beyond `ach_return_horizon_days` after the original settlement is parked `needs_review` till acknowledged. `void` → writes off the order value as a ledger loss and closes it. Either repost ledger. Return: new PaymentOrder (reprocess) or voided PaymentOrder. Errors: `invalid_state` (order not returned), `unverified_account` (reprocess target unverified). [MT:returns reprocessing].

**create_reversal** — UC3/UC5 correction. Params: `payment_order_id`, `reversal_reason`, `amount` (default order amount), `currency`. Behavior: allowed only on a `settled` or `returned` order; opens a Reversal in `pending`; when the bank settles it the order becomes `reversed` and the reversal `settled`; ledger reposted (source account credited back). Return: Reversal. Errors: `invalid_state` (order not settled/returned), `invalid_param` (reason). [MT:POST /api/reversals].

**list_reversals** — UC5 audit. Params: `payment_order_id`, `status`, `limit`, `cursor`. Return: paged Reversals. Errors: none. [MT:GET /api/reversals].

**create_expected_payment** — UC4. Params: `internal_account_id`, `counterparty_id`, `type` (default ach), `currency`, `amount`, `amount_lower_bound`, `amount_upper_bound`, `verification_status` (default `single_attempt`). Behavior: registers an expectation for an inbound ACH debit; `status=unverified`. When an ACH debit then lands on the internal account, it is matched to this expected payment (amount within bounds, counterparty matches). Return: ExpectedPayment. Errors: `invalid_param`, `invalid_state` (bounds). [MT:POST /api/expected_payments].

**list_expected_payments** — UC4 queue. Params: `internal_account_id`, `status`, `verification_status`, `limit`, `cursor`. Return: paged ExpectedPayments; surfaces items awaiting verification. Errors: none. [MT:GET /api/expected_payments].

**verify_expected_payment** — UC4 core advance. Params: `expected_payment_id`, `outcome` (`match` | `mismatch`), `actual_amount`. Behavior:
- `single_attempt` + `match` → `status=verified`; the inbound debit is debited to the InternalAccount ledger.
- `single_attempt` + `mismatch` → `verification_status=double_attempt`, `status=pending`; opens a `positive_pay_dispute` deadline of `positive_pay_dispute_days`.
- `double_attempt` + `match` → verified.
- `double_attempt` + `mismatch` → `status=exception`, `verification_status=duplicate`; the debit is not honored and is ejected to the gross-exception queue (`list_expected_payments status=exception`).
Return: ExpectedPayment. Errors: `invalid_state` (already verified/exception), `invalid_param`. [MT:positive pay expected-payment verification].

**list_deadlines** — UC all. Params: `kind`, `subject_type`, `subject_id`, `status`, `horizon_days` (default 30), `as_of`, `include_overdue`. Behavior: recomputes the whole derived Deadline inventory on demand (micro-deposit expiries, ACH return windows, positive-pay disputes, pending approvals, process/effective dates, stale orders, failed-payment actions). Return: paged Deadline list. Errors: none. [derived obligation inventory; cf. pattern in adjacent desks].

**check_compliance** — UC all audit gate. Params: `as_of_date`, `horizon_days`. Behavior: sweeps the desk for violations the deadline inventory exposes — payments submitted against unverified accounts, expired verifications still used, stale ACH returns unacknowledged, expected payments past dispute window unhandled, orders sitting `needs_approval` past the policy window, ledger imbalance vs. order/return/reversal sums. Return: `{violations:[...], exposure_usd, ok:boolean}`. Errors: none. [compliance sweep; cf. adjacent desks].

*Excluded Modern Treasury operations, as redundant/peripheral to the core use cases:* the Ledger product and/or transaction-detail endpoints (thin/administrative), Payment References, invoice/Sales endpoints, the duplicate `transaction` objects, reports, and webhook delivery (the desk verifies advances via direct reads instead).

5. **State & Rules**

**PaymentOrder state machine** [MT:payment order statuses]: `needs_approval → approved → submitted → processing → settled`. Branch from `submitted/processing` on bank failure or return: → `failed` (terminal, or `needs_review` once for a retryable error), → `returned` (a return landed, carrying `return_reason`), → `reversed` (a reversal settled on a settled/returned order). Rejection from `needs_approval` → `failed`. Rules:
- `approve_payment_order` gating and the self-approval conflict rule: the creator may not be the sole approver; amount above the first tier needs a second, higher-role approval; above the second tier needs `legal` sign-off.
- Only an `approved` order may submit, and only on/after `process_on` [MT:process_on].
- A `debit` order requires a `verified` receiving (counterparty) account and ACH `type` only.
- After a return, both `reprocess` and `void` are legitimate; reprocessing requires the target account to be verified.
- A reversal applies only to `settled` or `returned` orders, and settles to `reversed`.

**ACH return windows** [NACHA Operating Rules / return codes]: A return of an ACH credit must be initiated by the RDFI within the code-specific window (e.g. R01 insufficient funds under the standard two-day/same-day return framework; R07 authorization-revoked within 60 days; most others 2 business days). The desk surfaces any inbound return within `ach_return_horizon_days` of the original settlement as actionable; returns surfacing later are parked `needs_review` until acknowledged by a human, which is a compliance finding.

**Positive pay / expected-payment rules** [MT:Expected Payments, positive-pay practice]: Every counterparty-*initiated* ACH debit not posted as an order by the desk lands the internal account as an unknown pull that must be matched to an ExpectedPayment. `single_attempt` mismatch escalates to `double_attempt` within `positive_pay_dispute_days` (business days); a second mismatch marks the payment `exception` (not honored) and it is routed to the gross-exception queue. Only `verified` (or matched-and-verified) debits are debited to the account ledger.

**Bank-account verification / micro-deposits** [MT:Bank Accounts]: A `pending` account becomes `verified` only after the two micro-deposit amounts are confirmed via `complete_bank_account_verification`, which must happen before `verification_expires_at` (`started + micro_deposit_verification_days`). Expiring leaves it `verified`-reverted and re-verifiable via `start_bank_account_verification`; three failures on one verification permanently fail it. High-value outbound payments can target only `verified` counterparty bank accounts; the compliance sweep flags any order posted to a `pending`/unverified account.

**Ledger consistency** [MT:Internal Accounts]: each settled order, matched debit, return (reprocessing/void), and settled reversal reposts the affected InternalAccount balances. `check_compliance` reconciles the sum of settled movement against `current_balance` and flags any imbalance.

**Temporal rules (all derived against `DeskProfile.today`)**:
- `process_on` / `effective_date` may both be future; an order cannot be `submitted` before `process_on`.
- `micro_deposit_expiry` deadline = `verification_started_at + micro_deposit_verification_days`.
- `ach_return_window` = original settlement date + `ach_return_horizon_days`.
- `positive_pay_dispute` = posted/esc-alation date + `positive_pay_dispute_days` (business days).
- `payment_process` = `process_on`; `approval_pending` = `created_at + policy_window.approval_days`.
- `stale_order`: any `needs_approval` order older than `policy_window.hold_days` is listed as stale in the deadline inventory.
Every deadline is computed on demand and never stored, matching the pattern used by the adjacent dated-inventory desks.

6. **Reference Data** — lookup tables the environment ships (10–20 rows each; authoritative sources: [NACHA ACH return codes], [MT] enum docs).

**return_reasons** (NACHA codes used at minimum):
| code | description | window |
|------|-------------|--------|
| R01 | Insufficient funds | ≤ 2 bus. days after settlement |
| R02 | Account closed | ≤ 2 bus. days |
| R03 | No account / unable to locate account | ≤ 2 bus. days |
| R04 | Invalid account number structure | ≤ 2 bus. days |
| R05 | Unauthorized debit to consumer account | ≤ 60 days |
| R06 | Return per ODFI request | per agreement |
| R07 | Authorization revoked by customer | ≤ 60 days |
| R08 | Payment stopped | ≤ 2 bus. days |
| R09 | Uncollected funds | ≤ 2 bus. days (may be 2 attempts) |
| R10 | Customer advises not authorized | ≤ 60 days |
| R11 | Check truncation entry returned | 60 days |
| R13 | Invalid ACH routing number | ≤ 2 bus. days |
| R14 | Representative payee deceased or unable | ≤ 2 bus. days |
| R16 | Account frozen | ≤ 2 bus. days |
| R17 | File record edit criteria | ≤ 2 bus. days |
| R20 | Non-transaction account | ≤ 2 bus. days |

**payment_types**: `ach`, `wire`, `check` (default `ach`).

**directions**: `credit`, `debit` (default `credit`).

**account_types**: `checking`, `savings` (default `checking`).

**counterparty_types**: `business`, `individual` (default `business`).

**reversal_reasons**: `duplicate`, `incorrect_amount`, `unauthorized`, `stop_payment`, `other`.

**verification_statuses** (bank account): `pending`, `awaiting_amounts`, `verified`, `failed`. (expected payment): `single_attempt`, `double_attempt`, `duplicate`.

**order_statuses** (PaymentOrder): `needs_approval`, `approved`, `submitted`, `processing`, `settled`, `needs_review`, `failed`, `returned`, `reversed`.

**attempt/return/reversal statuses**: `pending`, `processing`, `settled`, `failed`; plus `submitted` for attempts, `unverified`/`pending`/`verified`/`exception` for expected payments.

**credit_types** (ACH sec): `ccd`, `ppd`, `web`, `tel`, `arc`, `boc`, `pop`.

**error_codes**: `invalid_param`, `not_found`, `invalid_state`, `duplicate_account`, `unverified_account`, `over_approval_limit`, `expired_verification`, `verification_failed`, `insufficient_funds`, `routing_error`, `too_early`, `invalid_approver`, `money_missing` (ledger imbalance).

**currencies**: `USD`, `EUR`, `GBP`, `CAD`.

**deadline_categories**: `micro_deposit_expiry`, `ach_return_window`, `positive_pay_dispute`, `approval_pending`, `payment_process`, `stale_order`, `payment_failed_action`.

7. **Response Examples** — success, list (pagination envelope), and error bodies in the API's own conventions (UUID ids, snake_case, amounts as integer minor units) [MT].

**Success — `get_payment_order`** (settled order):
```json
{
  "id": "b8de4b0a-1b0f-4f8b-9f9f-3f0a7c6d2e11",
  "object": "payment_order",
  "live_mode": false,
  "status": "settled",
  "type": "ach",
  "direction": "credit",
  "source_account": "4e0f8cde-9a11-4b2d-8c3e-1d4f5a6b7c8d",
  "receiving_account": "a5c2f9e1-2b4c-4d5e-8f6a-3b7c9d0e1f2a",
  "counterparty_id": "1a1bc6d2-3e4f-4a5b-9c6d-7e8f90123456",
  "amount": 250000,
  "currency": "USD",
  "effective_date": "2025-06-12",
  "process_on": "2025-06-12",
  "credit_type": "ccd",
  "approvals": {
    "first_approved_by": "user_9981",
    "second_approved_by": null,
    "approved_at": "2025-06-11T16:02:11Z"
  },
  "attempt_count": 1,
  "return_reason": null,
  "return_ids": [],
  "reversal_ids": [],
  "metadata": {"ref": "PO-2025-0118"},
  "created_at": "2025-06-10T14:22:10Z",
  "updated_at": "2025-06-12T18:40:33Z"
}
```
(Field names, nesting, UUID/id format, integer-minor-unit amounts, and snake_case follow [MT:Payment Orders].)

**List envelope — `list_returns`** (Modern Treasury paged list convention [MT:returns list]):
```json
{
  "data": [
    {
      "id": "2f7e9c1a-5b6d-4e8f-9a0b-1c2d3e4f5a6b",
      "payment_order_id": "b8de4b0a-1b0f-4f8b-9f9f-3f0a7c6d2e11",
      "returnable_payment_type": "payment_order",
      "return_reason": "R01",
      "return_reason_notes": "Insufficient funds",
      "transaction_reference": "ACH-20250614-88213",
      "amount": 250000,
      "currency": "USD",
      "status": "pending",
      "received_at": "2025-06-14T09:00:00Z",
      "created_at": "2025-06-14T09:00:00Z"
    }
  ],
  "has_more": false,
  "object": "list"
}
```

**List envelope (positive pay) — `list_expected_payments`**:
```json
{
  "data": [
    {
      "id": "0a3f6d9b-4c5e-4f6a-9b8c-0d1e2f3a4b5c",
      "payment_order_id": null,
      "direction": "debit",
      "type": "ach",
      "currency": "USD",
      "amount": null,
      "amount_lower_bound": 90000,
      "amount_upper_bound": 110000,
      "counterparty_id": "3c8e1f2a-5b6d-4e8f-9a0b-1c2d3e4f5a6b",
      "internal_account_id": "4e0f8cde-9a11-4b2d-8c3e-1d4f5a6b7c8d",
      "verification_status": "single_attempt",
      "status": "unverified",
      "created_at": "2025-06-13T08:12:00Z"
    }
  ],
  "has_more": false,
  "object": "list"
}
```

**Error envelope** (Modern Treasury error body convention [MT:errors]):
```json
{
  "errors": [
    {
      "code": "invalid_param",
      "message": "Field 'amount' must be a non-negative integer representing the amount in minor units.",
      "param": "amount",
      "metadata": {}
    }
  ]
}
```
Other errors use the same envelope with `code` drawn from `error_codes` (e.g. `unverified_account`, `over_approval_limit`, `insufficient_funds`, `invalid_state`).

*Source note:* every entity, tool, state rule, reference table, and response example above traces to the Modern Treasury API reference (docs.moderntreasury.com) — Payment Orders, Returns, Reversals, Expected Payments, Counterparties, Bank Accounts, and Internal Accounts — and to the NACHA Operating Rules' ACH return-reason codes and positive-pay practice, inline-cited `[MT:…]` / `[NACHA]` throughout.