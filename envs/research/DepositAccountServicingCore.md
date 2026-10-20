# 1. Direction
A single US retail bank's consumer **deposit-account servicing core**: it owns the checking/savings deposit ledger and enforces Regulation CC (check funds availability & exception holds), Regulation E (consumer EFT error resolution with provisional credit), and Regulation DD (Truth in Savings disclosures and periodic statements). It fills the finance-domain gap where every existing desk names "bank accounts" as radios, but none owns the *consumer bank's* deposit ledger with the account-owner lifecycle and the consumer-protection clocks (Reg CC §229, Reg E §1005, Reg DD §1030, NACHA). Self-contained: customers, the ACH/check clearing world and regulators are records subject to the operator's actions, and every workflow (open→hold→error claim→statement→close) completes alone against the simulated BankProfile.today clock.

# 2. Overview
The desk runs one retail bank's deposit operations. The **DepositAccount** is the central state machine (open → active → [restricted/frozen] → closed) that carries a ledger balance, an available balance net of Reg CC funds holds, an interest rate, and an overdraft posture; every posted **Transaction** moves ledger money and, for deposited checks, spawns Reg CC **FundsHold** records that gate a portion of availability. When a consumer disputes a transaction, the desk opens a **RegEClaim** against the transaction and runs the §1005.11 investigation clock (acknowledge, provisional credit, resolution). Periodic **Statements** are furnished with the required Reg E error-notice and Reg DD disclosures. Regulators, the ACH network, and consumers are counterparty records whose inputs arrive as posted transactions, error notices, or regulatory demands; all dated obligations derive on demand from BankProfile.today and the business-day calendar.

# 3. Entities
Every entity below is a persisted record the implementation must store and return in the response shapes of §7.

## BankProfile (singleton seed)
Holds the bank identity, the simulated clock, the business-day calendar, and every statutory window constant the desk derives deadlines from.
- `bank_id` str — edge routing / supervisory id.
- `bank_name` str.
- `default_currency` str = "usd".
- `routing_number` str — ABA routing, shredded for outward reference.
- `business_day_calendar` list — ref to the holiday table in reference data.
- `statement_schedule` enum — default statement cycle for new accounts.
- `reg_e_investigation_business_days` int = 10 (§1005.11).
- `reg_e_extension_calendar_days` int = 45 (§1005.11(c)(2)).
- `reg_e_report_business_days` int = 3 (§1005.11(c)(3)).
- `reg_e_ack_business_days` int = 10 (§1005.11(b)).
- `reg_cc_next_day_amount` int = 200 (§229.10/229.12 first-$200 portion; §229.13 keeps $200 available).
- `reg_cc_general_availability_day` int = 2 (remaining after first $200, second business day, §229.12).
- `reg_cc_exception_business_days` int = 7 (§229.13(d) large-deposit/repeated-overdraft/reasonable-cause hold period).
- `reg_cc_large_deposit_threshold` int = 5525 (§229.13(c)(1) inflation-adjusted threshold, 2023 FDIC figure, USD).
- `overdraft_fee` int, `nsf_fee` int — per-item fee amounts (Reg DD disclosed to the consumer).
- `monthly_service_fee` int, `min_balance_to_waive` int.
- `max_report_reg_e_window_days` int = 60 (consumer must report within 60 days, §1005.11(b)(1)(i)).
- `today` date — the simulated current date.

## Customer
The account owner; counterparty master the operator onboarded.
- `customer_id` str — `cus_…`.
- `full_name`, `email`, `phone_masked` str.
- `tax_id_masked` str.
- `primary_address` object (line1, city, state, postal, country).
- `customer_type` enum `individual`|`joint`.
- `date_opened` date.
- `account_ids` list[str] — open deposit accounts.
- `status` enum `active`|`deceased`|`inactive`.
- `created_at`, `updated_at` timestamps.

## DepositAccount
The core record and primary state machine.
- `account_id` str — `acct_…`.
- `customer_id` str.
- `account_number_masked` str — last-4 only shown on wire/statement docs.
- `account_type` enum `checking`|`savings`|`money_market`|`certificate_of_deposit`.
- `status` enum `open_requested`|`active`|`restricted`|`frozen`|`closed` (§ described in 5).
- `open_date`, `closed_date` nullable date.
- `ledger_balance` int (minor units).
- `available_balance` int — derived = `ledger_balance − hold_amount` (see rules).
- `hold_amount` int — current sum of unexpired, unreleased Reg CC holds.
- `currency` str = "usd".
- `interest_rate_bps` int — annual rate basis points.
- `apy_bps` int — annual percentage yield for Reg DD disclosure.
- `minimum_balance_to_waive` int.
- `overdraft_coverage` enum `none`|`standard` (a standard OD program enabling auto fee on paying).
- `freeze_reason` str nullable — when frozen/restricted.
- `statement_cycle` enum `monthly_first`|`monthly_fifteenth`|`monthly_end`.
- `last_statement_period_end` date.
- `initial_disclosure_id` str — the Reg DD snapshot created at opening.
- `created_at`, `updated_at`.

## Transaction
One posted (ledger-affecting) money movement. The event source for Reg E claims and Reg CC holds.
- `transaction_id` str — `txn_…`.
- `account_id` str.
- `type` enum `deposit_cash`|`deposit_check`|`deposit_electronic`|`deposit_wire`|`deposit_transfer`|`withdrawal_atm`|`withdrawal_debit_card`|`withdrawal_check_cleared`|`withdrawal_ach_debit`|`withdrawal_transfer`|`fee_overdraft`|`fee_nsf`|`fee_monthly_service`|`interest`|`adjustment`|`provisional_credit`|`reverse_provisional_credit`|`reg_e_correction`.
- `amount` int — signed minor units (positive credit, negative debit).
- `posted_date` date — business-day ledger post.
- `effective_date` date — per the item.
- `status` enum `posted`|`held` (a held deposited check's not-yet-available portion)…
- `descriptor` str — e.g. "ACH DEBIT VENDOR".
- `source_institution` str nullable — drawee/OTP for check clearing; the counterparty ref.
- `check_number` str nullable.
- `hold_id` str nullable — link to a spawned FundsHold for check deposits.
- `claim_ids` list[str] — Reg E claims referring to it.
- `created_at`.

## FundsHold
A Reg CC availability restriction on a deposited check, reducing `available_balance` until release.
- `hold_id` str — `hold_…`.
- `deposit_transaction_id` str.
- `account_id` str.
- `hold_type` enum `next_day_component`|`general_portion`|`exception_large`|`exception_new_account`|`exception_repeated_overdraft`|`exception_reasonable_cause`.
- `amount` int — restricted minor units.
- `placed_date` date.
- `release_date` date (business-day schedule from type).
- `notice_required` bool — true for all exception holds (§229.13(g)).
- `notice_sent_date` date nullable — Reg CC notice must be given by end of business day after deposit (§229.13(g)).
- `status` enum `pending`|`released`|`partially_released`.
- `released_amount`, `released_date` nullable.

## RegEClaim
The §1005.11 consumer error-notice record and its investigation clock.
- `claim_id` str — `reg_e_…`.
- `account_id`, `customer_id` str.
- `disputed_transaction_id` str nullable.
- `error_type` enum `unauthorized_transfer`|`incorrect_amount`|`amount_not_credited`|`transmitted_to_wrong_account`|`consumer_error_not_processed`|`erroneous_documentation` (§1005.11(a)(1)).
- `reported_amount` int — amount the consumer says is in error (minor units).
- `received_date` date — the day of the notice (starts the clock).
- `commencement_note` — how received (`oral`|`written`|`electronic`).
- `written_confirmation_due_date` date nullable — must be in writing within 10 business days of an oral notice if the institution chooses to require it (§1005.11(b)(2)).
- `acknowledge_due_date` date = `received_date` + 10 business days.
- `inspection_due_date` date = `received_date` + 10 business days (standard investigation).
- `extension_applied` bool — true when provisional credit is being used to allow the 45-day extension.
- `extended_due_date` date = +45 calendar days when extension applied.
- `provisional_credit_amount` int nullable — the §1005.11(c)(2)(i) credit.
- `provisional_credit_date` date nullable.
- `resolution` enum nullable `corrected`|`no_error`|`different_error` (§1005.11(c)(3)).
- `resolution_date`, `report_due_date` (= resolution + 3 business days), `report_sent_date` date nullable.
- `explanation_ref` str — text supporting a no-error/different-error conclusion.
- `status` enum `received`|`acknowledged`|`provisional_credit_issued`|`resolved_corrected`|`resolved_no_error`|`closed`.

## Statement
The periodic Reg E/DD disclosure document; also fixes the 60-day Reg E error-reporting window.
- `statement_id` str — `stmt_…`.
- `account_id` str.
- `period_start`, `period_end` date.
- `opening_balance`, `closing_balance` int.
- `credits_total`, `debits_total`, `fees_total`, `interest_total` int.
- `transactions` list — transaction snapshots in period.
- `reg_e_error_notice_rights_included` bool — must be true when furnished (§1005.9/§1005.7(b)(5)).
- `disclosure_snapshot_ref` — the Reg DD terms in effect for the period (rates, fees).
- `gap_date` = `period_end`.
- `furnish_due_date` date — must be mailed/delivered within a reasonable, disclosed cycle (definition: by a set business day after period end, disclosed in §1030.6).
- `furnished_date`, `status` enum `open`|`generated`|`furnished`.

## Disclosure (Reg DD snapshot)
The Truth-in-Savings terms snapshot taken at account opening and kept on each statement.
- `disclosure_id` str.
- `account_id` str.
- `account_type` str.
- `apy_bps`, `interest_rate_bps` int.
- `compounding`, `crediting` enum.
- `balance_computation` enum `daily`|`average_daily`.
- `fee_schedule` object — monthly service, overdraft, NSF, stop-payment, wire, returned-item fees.
- `minimum_balance_required` int.
- `effective_date` date.

## Deadline
Derived dated-obligation inventory row, never stored; computed on demand against BankProfile.today and the business-day calendar.
- `deadline_id`, `kind` (held-fund release, Reg E report, Reg E acknowledge, statement furnish, closure hold, fee), `subject_type` (`deposit_account`|`reg_e_claim`|`funds_hold`|`statement`), `subject_id`, `basis_date`, `due_date`, `days_remaining`, `status` (`upcoming`|`due_today`|`overdue`|`satisfied`), `consequence`, `regulation`.

## ReferenceTable
Shipped controlled vocabularies and statutory constants resolved by `get_reference_data`.

# 4. Tools
Selected operations (27). Every tool either discovers a valid id, advances a core state, verifies an effect, or is the recovery path. Representative source operations deliberately **excluded** as redundant/peripheral: a separate "get_disclosure" getter (the disclosure is returned by create_deposit_account and embedded in statements), a separate "update_account_type"/"change_terms" (Reg DD change-in-terms is out of the six core UCs and heavy), a "reverse_transaction" adjuster (adjustments are handled inside resolve_reg_e_claim/record_withdrawal corrections), and a redundant deposit/withdrawal list vs. `list_transactions`.

- **get_bank_profile** — UC0 bootstrap. *params:* none. Returns BankProfile incl. today, calendar, and all window constants; seeds every derived date downstream.
- **get_reference_data** — *params:* `table` (account_types, transaction_types, reg_e_error_types, reg_cc_hold_types, status enum sets, statement_schedules, currencies, business_day_holidays, deadline_rules). Returns validated enums/constants for building valid tool payloads.
- **list_customers** — *params:* `q`, `status`, `limit`, `starting_after`. Discover customer ids for account opening.
- **get_customer** — *params:* `customer_id`. Full customer with open account summary.
- **create_customer** — *params:* full_name, email, phone_masked, tax_id_masked, primary_address, customer_type. Creates `cus_…`.
- **list_deposit_accounts** — *params:* customer_id, account_type, status, limit, starting_after. The operator queue; returns each with derived available balance.
- **get_deposit_account** — *params:* `account_id`. Full account with balances, holds, open claims, statements, disclosure, transactions.
- **create_deposit_account** — UC1. *params:* customer_id, account_type, interest_rate_bps, apy_bps, statement_cycle, overdraft_coverage, initial_deposit_amount (minor units), **overdraft post**…, metadata. Opens the account (`open_requested`), posts `initial_deposit` as a same-cash deposit available next business day, writes the Reg DD `Disclosure` snapshot, and returns account + disclosure. Fails if customer not `active`.
- **record_deposit** — UC2. *params:* account_id, amount, type (deposit_check|deposit_cash|deposit_electronic|deposit_wire|...), + `check_source`, `check_number`. Posts credit to ledger, computes Reg CC availability (see 5), and for a check spawns FundsHold(s) with release dates; returns transaction + holds + updated account. `available_balance` reflects only released portions.
- **compute_funds_availability** — UC2. *params:* account_id, amount, type, plus hold-context params (new_account flag, large deposited ) — **no mutation**, dry-run that returns the computed availability schedule (which portion next-day $200, general remainder by day 2, or exception hold to day 7) and any required Reg CC notice. Superset/walk-through used before posting.
- **create_exception_hold** — UC2. *params:* deposit_transaction_id, hold_type (large|new_account|repeated_overdraft|reasonable_cause), amount, notice_sent_date. Posts the FundsHold, sets the §229.13 7-business-day (or new-account) release date, sets `notice_required=true`, reduces available balance. Fails if the exception predicates aren't met.
- **release_funds_hold** — UC2. *params:* hold_id. Release a hold on/after its release_date (or manually when funds collected early); moves status to released and raises available_balance by amount.
- **list_funds_holds** — *params:* account_id, status, release_after, limit. Discover active holds; supplies hold ids for release/audit.
- **record_withdrawal** — UC2/UC4. *params:* account_id, amount, type (withdrawal_atm|debit_card|check_cleared|ach_debit|transfer), descriptor. Debits ledger; validates against `available_balance` (not ledger). If insufficient and `overdraft_coverage=standard`, posts `fee_overdraft` and allows the negative; if no coverage, posts `fee_nsf` and declines. Returns the transaction(s).
- **record_reg_e_claim** — UC3. *params:* account_id, disputed_transaction_id, error_type, reported_amount, received_date, received_via. Opens `received`, sets acknowledge_due + investigation_due (+10 business days) and computes the 60-day eligibility window from the statement/transaction date.
- **acknowledge_reg_e_claim** — UC3. *params:* claim_id, reason (_'investigation will exceed 10 business days'_ or _'request written confirmation of oral notice'_), confirmation_requested (bool). Sends the required acknowledgment and, for oral notices, asks for writing within 10 business days; sets status `acknowledged`.
- **issue_provisional_credit** — UC3. *params:* claim_id, amount. Credits `provisional_credit_amount` to the account (status `provisional_credit_issued`), sets the 45-day extended due date, `extension_applied=true`.
- **resolve_reg_e_claim** — UC3. *params:* claim_id, resolution (`corrected`|`no_error`|`different_error`), explanation_ref. On `corrected`: posts a `reg_e_correction` that reverses the disputed debit (or credits reported amount) meanwhile the provisional credit stays; on `no_error`/`different_error`: posts a `reverse_provisional_credit` debit back (with explanation provided), sets report_due (+3 business days), status terminal. Returns claim + resulting transactions.
- **list_reg_e_claims** — UC3. *params:* account_id, status, error_type, due_before. The §1005.11 queue; supplies claim ids.
- **generate_statement** — UC5. *params:* account_id, period_end. Computes period totals from posted transactions, writes the `Statement` (status generated) with the embedded Reg E notice rights and the Reg DD snapshot, and sets furnish_due_date from the disclosed cycle. Opens the 60-day reporting window for any transaction in the period (reference rule only).
- **send_statement** — UC5. *params:* statement_id. Marks furnished with `furnished_date`; the proof the periodic Reg E/DD obligation completed.
- **list_statements** — UC4/UC5. *params:* account_id, status, period_end_before, limit. Audit/furnish queue by id.
- **close_account** — UC6. *params:* account_id, reason, payout_type (`transfer`|`check`), transfer_destination optional. Validates no pending exception holds and pay out remaining `available_balance` (net of holds); posts the closing transfer/check debit, sets status `closed`, `closed_date`, opens a final statement. Blocks if a Reg E claim or exception hold is open (recovery: resolve first).
- **list_deadlines** — *params:* kind, subject_type, subject_id, horizon_days, as_of, include_overdue. Derived inventory: any hold release date, any Reg E acknowledge/investigation/report/report-send date, statement furnish date, closure payout, fees due.
- **check_compliance** — UC-audit. *params:* as_of_date, horizon_days. Sweeps every clock: holds past release-date not released, Reg E due dates missed (with §1005 citations), statements not furnished, available-balance reconciles to ledger−holds, Reg DD disclosures present on open accounts, and returns violations/warnings with consequences and citations.

# 5. State & Rules

## DepositAccount lifecycle
`open_requested` → (create_deposit_account, with initial deposit + disclosure) → **`active`**. An account may be moved to `restricted` (internal, e.g. legal hold / suspicion) or `frozen` (Reg E dispute that exceeds provisional-credit mechanics / regulatory freeze) via `record_withdrawal`-adjacent events or by the compliance gate; while `restricted`/`frozen`, `record_withdrawal` and `close_account` are blocked, but credits (`record_deposit`) and Reg E resolutions still post. `close_account` → **`closed`** (terminal) once holds are released and Reg E claims resolved; final statement issued. No reopen tool (a closed account is re-opened as a new account; simple and avoids a redundant getter).

## Reg CC funds availability (on every check deposit)
Per 12 CFR §229:
- **Next-day (§229.10):** cash and electronic payments are fully available next business day; on-us checks up to $200 next day, remainder §229.12.
- **General (§229.12):** first **$200** of any non-exempt deposited item is available **next business day**; the remainder is available by the **second business day**. (Post-2010, local/nonlocal distinction removed.)
- **Exception holds (§229.13):** **new accounts** (first 30 days, per §229.13(a)), **large deposits** exceeding the threshold (§229.13(c)(1), $5,525 seed, replaced annually), **repeated overdrafts** (§229.13(d)(1)), and **reasonable cause** (§229.13(d)(2)) permit holding the portion above the first $200 up to the **7th business day**; the first $200 stays next-day. **New-account** exception may hold to the **9th business day** (controlled by the reference `reg_cc_exception_business_days` plus the new-account special). Every exception hold requires **written notice** by the end of the business day following the deposit (§229.13(g)); the desk records `notice_sent_date` in `create_exception_hold`.
- **Derivation:** `available_balance = ledger_balance − sum(pending holds)`. Holds release on their scheduled business day (`release_funds_hold`) and are surfaced in `list_deadlines`.

## Reg E error resolution (§1005.11)
- **Notice:** a consumer error notice received on `received_date` (oral or written) starts the clock. The bank must determine whether an error occurred within **10 business days** (§1005.11(b)(1)); it must provide a written acknowledgment within 10 business days if it will not resolve within that time (§1005.11(b)).
- **45-day extension (§1005.11(c)(2)):** when the bank **provisionally credits** the disputed amount (incl. finance charges) within the 10 business days, it may extend the investigation to **45 calendar days**.
- **Report (§1005.11(c)(3)):** within **3 business days** of concluding the investigation the bank must report the result; for a no-error/different-error finding it must give a written explanation and supporting evidence, and may reverse the provisional credit.
- **60-day (§1005.11(b)(1)(i)):** the consumer's notice must be received within 60 days of the transmittal/statement giving them notice; a claim outside the window is eligible for refusal with reason.
- These clocks are **business days**, advanced over the shipped holiday calendar against `BankProfile.today`.

## Overdraft / NSFs (UC4)
Withdrawals validate against `available_balance`, not ledger. If funds are insufficient: with `overdraft_coverage=standard`, the item pays into a negative ledger and a `fee_overdraft` posts; without coverage, the item is declined and a `fee_nsf` posts. Both fees are in the Reg DD disclosure. Reg E `unauthorized_transfer` claims over a debit-card/ACH debit reapportion the set-off per §1005.6 consumer-liability caps ($50 if reported within 2 business days; $500 if within 60 days) — surfaced in `resolve_reg_e_claim` as a decision factor but the desk records the correction per §1005.11, keeping the identity for the $50/$500 cap computation.

## Statements & disclosure (UC5)
Monthly periodic statement (Reg DD §1030.6) must be **furnished** within the disclosed cycle after period end, and **must include** the Reg E error-notice and error-resolution-rights disclosure (§1005.7(b)(5)). The Reg DD disclosure snapshot is generated at `open` (§1030.4) and embedded on each statement.

## Cross-entity invariants
- One Reg E claim per (transaction-id) open at a time; a resolved claim is terminal and cannot be reopened.
- A `close_account` on an account with an open exception hold or open Reg E claim fails with a clear prerequisite error.
- `list_deadlines`/`check_compliance` derive hold release, Reg E due dates, and statement furnish dates from `BankProfile.today` + the business-day calendar; never store them.

# 6. Reference Data
Ship each as a 10–20 row table resolved via `get_reference_data`.

**account_types:** checking, savings, money_market, certificate_of_deposit, (each with default interest_bps, apy_bps, min_balance_to_waive, statement_cycle).

**transaction_types:** deposit_cash, deposit_check, deposit_electronic, deposit_wire, deposit_transfer, withdrawal_atm, withdrawal_debit_card, withdrawal_check_cleared, withdrawal_ach_debit, withdrawal_transfer, fee_overdraft, fee_nsf, fee_monthly_service, interest, adjustment, provisional_credit, reverse_provisional_credit, reg_e_correction, initial_deposit.

**reg_e_error_types:** unauthorized_transfer, incorrect_amount, amount_not_credited, transmitted_to_wrong_account, consumer_error_not_processed, erroneous_documentation (§1005.11(a)(1)).

**reg_cc_hold_types:** next_day_component, general_portion, exception_large, exception_new_account, exception_repeated_overdraft, exception_reasonable_cause, (each with release-day rule and notice-required flag).

**reg_e_claim_status:** received, acknowledged, provisional_credit_issued, resolved_corrected, resolved_no_error, closed.

**account_status:** open_requested, active, restricted, frozen, closed.

**statement_schedules:** monthly_first, monthly_fifteenth, monthly_end, (each with a disclosed furnish-basis like `first_business_day_after_15th`).

**currencies:** usd, eur, gbp, cad, (desk defaults usd).

**business_day_holidays:** New Year's Day, MLK Birthday, Presidents' Day, Memorial Day, Juneteenth, Independence Day, Labor Day, Columbus Day, Veterans Day, Thanksgiving, Christmas (the Fed's observed dates).

**deadline_rules:** reg_e_investigation_business_days=10, reg_e_extension_calendar_days=45, reg_e_report_business_days=3, reg_e_ack_business_days=10, reg_e_60day_window_days=60, reg_cc_next_day_amount=200, reg_cc_general_availability_day=2, reg_cc_exception_business_days=7, reg_cc_new_account_hold_days=9, reg_cc_large_deposit_threshold=5525, reg_cc_min_limit_usd=100, overdraft_fee=35, nsf_fee=35, monthly_service_fee=12, annual_interest_period=365.

**reg_dd_disclosure_fields:** apy, interest_rate, compounding_frequency, crediting_frequency, balance_computation_method, minimum_balance, fee_schedule, overdraft_fee, monthly_service_fee.

# 7. Response Examples
Bodies follow the desk's own JSON/snake_case conventions (modelled on a core-banking API). Money is integer minor units (`amount: 12000` = $120.00).

**Success — create_deposit_account (UC1):**
```json
{
  "object": "deposit_account",
  "id": "acct_5f3K-", 
  "customer": "cus_1aB",
  "account_type": "checking",
  "status": "active",
  "ledger_balance": 25000,
  "hold_amount": 0,
  "available_balance": 25000,
  "currency": "usd",
  "interest_rate_bps": 50,
  "apy_bps": 50,
  "overdraft_coverage": "standard",
  "statement_cycle": "monthly_first",
  "initial_disclosure": {
    "object": "disclosure",
    "disclosure_id": "disc_7c",
    "account_type": "checking",
    "apy_bps": 50,
    "interest_rate_bps": 50,
    "compounding": "daily",
    "crediting": "monthly",
    "balance_computation": "average_daily",
    "minimum_balance_to_waive": 50000,
    "fee_schedule": {"monthly_service": 1200, "overdraft": 3500, "nsf": 3500},
    "effective_date": "2026-01-15"
  },
  "created_at": "2026-01-15T09:00:00Z"
}
```

**Success — record_deposit (UC2, holds returned):**
```json
{
  "object": "transaction",
  "id": "txn_9d2",
  "account": "acct_5f3K-",
  "type": "deposit_check",
  "amount": 150000,
  "effective_date": "2026-01-20",
  "posted_date": "2026-01-20",
  "status": "posted",
  "source_institution": "First-Drawee Bank (ABA 021·)",
  "check_number": "1023",
  "holds": [
    {
      "object": "funds_hold",
      "id": "hold_aa11",
      "hold_type": "next_day_component",
      "amount": 20000,
      "placed_date": "2026-01-20",
      "release_date": "2026-01-21",
      "notice_required": false,
      "status": "pending"
    },
    {
      "object": "funds_hold",
      "id": "hold_bb22",
      "hold_type": "general_portion",
      "amount": 130000,
      "placed_date": "2026-01-20",
      "release_date": "2026-01-22",
      "notice_required": false,
      "status": "pending"
    }
  ]
}
```
get_deposit_account then returns `"ledger_balance": 175000, "hold_amount": 150000, "available_balance": 25000` until the next-business-day release of the $200 portion.

**List envelope — list_deposit_accounts / list_transactions / list_funds_holds / list_reg_e_claims:**
```json
{
  "object": "list",
  "url": "/v1/deposit_accounts",
  "has_more": true,
  "ending_before": "acct_9",
  "starting_after": "acct_1",
  "data": [ { "object": "deposit_account", "account_id": "acct_5f3K-", "customer": "cus_1aB", "account_type": "checking", "status": "active", "ledger_balance": 175000, "hold_amount": 0, "available_balance": 175000, "currency": "usd" } ]
}
```

**Success — record_reg_e_claim (UC3, clocks):**
```json
{
  "object": "reg_e_claim",
  "id": "reg_e_33",
  "account": "acct_5f3K-",
  "disputed_transaction": "txn_9d2",
  "error_type": "unauthorized_transfer",
  "reported_amount": 3450,
  "received_date": "2026-01-28",
  "acknowledge_due_date": "2026-02-11",
  "investigation_due_date": "2026-02-11",
  "extension_applied": false,
  "extended_due_date": null,
  "provisional_credit_amount": null,
  "resolution": null,
  "report_due_date": null,
  "status": "received"
}
```

**Error envelope (API convention; e.g. reject / prerequisite / clock violations):**
```json
{
  "object": "error",
  "code": "reg_cc_notice_missing",
  "message": "An exception hold requires written notice by the end of the next business day; notice_sent_date is required for hold_type=exception_large.",
  "param": "notice_sent_date",
  "doc_url": "https://docs.bank.example/err/reg_cc_notice_missing",
  "status_code": 400
}
```

*Regulation citations relied upon (public FRB/CFPB texts known as 12 CFR Part 229, 12 CFR Part 1005, 12 CFR Part 1030; the NACHA Operating Rules for ACH debit/credit settlement dates; and the FDIC’s annually published Regulation CC inflation-adjusted large-deposit threshold, $5,525 for 2023) — these named sources define every clock, threshold, state and disclosure element above.*