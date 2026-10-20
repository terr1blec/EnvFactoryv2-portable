1. **Direction** — **ConsumerCreditCardServicingDesk**: a US consumer revolving-credit card account servicing desk for one card issuer, reproducing the Regulation Z open-end credit billing lifecycle (12 CFR Part 1026) and the Credit Card Accountability Responsibility and Disclosure Act (CARD Act, Pub. L. 111-24). It fills a clear gap: every existing finance environment covers deposits, payroll, receivables, payables, cards as a *payment program*, or fixed lending, but none owns the recurring **monthly billing-cycle**, **APR/finance-charge**, **minimum-payment**, and **Reg Z §1026.13 billing-error** lifecycle of a revolving credit line.

2. **Overview** — The desk operates one issuer's consumer credit-card portfolio. The **CreditCardAccount** is the central state machine: credit limit and available credit, an APR schedule per balance bucket (purchases / balance transfers / cash advances, plus a penalty APR), a grace period, and a delinquency ladder. **CardTransactions** (purchases, cash advances, balance transfers, credits, fees) post to the account and are grouped into **BillingCycles**, each closed by **close_billing_cycle** into a **PeriodicStatement** (§1026.7) that carries the computed **FinanceCharge**, the **minimum payment due**, the due date, and the §1026.54 minimum-payment warning; statements must be delivered ≥21 days before the due date (§1026.7(b)(2), §1026.10(b)). Inbound **Payments** are applied per §1026.53 (excess over minimum to the highest-APR bucket). Statutory protections are first-class records: **BillingErrorClaim** (§1026.13, 60-day notice, 30-day acknowledgement, two-billing-cycle / ≤90-day resolution), **UnauthorizedUse** (§1026.12(b), $50 cap, 60-day report window), and **RateChange** (APR increases gated by §1026.55 — no increase in the first 12 months, cause-required thereafter — with a 45-day advance notice). Fees are capped by §1026.52 (late $25/$35, over-limit only if opted in and at most once per cycle, no inactivity fee). Every dated obligation is derived on demand against `BankProfile.today` and a business-day calendar, surfacing through a **Deadline** inventory and a **check_compliance** audit sweep. Counterparties (cardholders, merchants, credit bureaus) are in-state records.

3. **Entities**
   - **BankProfile** — singleton seed (issuer identity + clock). Fields: `bank_id` (str), `bank_name` (str), `card_issuer_id` (str), `default_currency` ("USD"), `business_day_calendar` (list), `today` (date), `periodic_statement_lead_days` (=21, §1026.7(b)(2)), `billing_error_notice_days` (=60, §1026.13(b)(1)), `billing_error_ack_days` (=30, §1026.13(d)(1)), `billing_error_resolution_cycles` (=2, §1026.13(d)(1)), `billing_error_resolution_max_days` (=90), `credit_within_cycles` (=1, §1026.13(e)), `unauthorized_report_days` (=60, §1026.12(b)(3)), `unauthorized_liability_cap_usd` (=50), `late_fee_first_usd` (=25), `late_fee_subsequent_usd` (=35, §1026.52(b)(1)(ii)), `overlimit_fee_usd` (=25), `returned_payment_fee_usd` (=30), `no_apr_increase_first_months` (=12, §1026.55(b)), `rate_increase_notice_days` (=45, §1026.9(c)(2)), `penalty_apr_delinquency_days` (=60, §1026.55(b)(4)), `delinquency_report_first_days` (=60, §1026.57), `charge_off_days` (=180), `min_payment_floor_usd` (=35), `min_payment_percent` (0.01), `grace_days_default` (=25), `fee_dispute_freeze` (bool). Every derived date computes against `today`.
   - **Cardholder** — counterparty master; owner of one or more card accounts. Fields: `cardholder_id` (str), `full_name` (str), `email` (str), `tax_id_masked` (str), `primary_address` (obj), `dob_masked` (str), `status` (enum active/blocked), `credit_bureau_id` (str), `created_at`.
   - **CreditCardAccount** — the core record and primary state machine. Fields: `card_account_id` (str), `cardholder_id` (str), `masked_pan` (str), `status` (enum `open_requested`→`active`→`restricted`/`frozen`→`charge_off_closed`/`closed`), `credit_limit_usd` (dec>0), `available_credit_usd` (dec), `overlimit_opt_in` (bool, default false), `overlimit_active` (bool), `grace_days` (int, default 25), `billing_cycle_day` (int 1-28), `open_date` (date), `closed_date` (date|null), `rewards_points_balance` (int), `aprs` (obj of `purchase_apr_bps`/`balance_transfer_apr_bps`/`cash_advance_apr_bps`/`penalty_apr_bps`), `penalty_apr_applied` (bool), `delinquency_days` (int), `delinquency_bucket` (enum current/del_30/del_60/del_90/del_120), `last_statement_period_end` (date|null), `payment_due_date` (date|null), `minimum_payment_due_usd` (dec), `current_balance` (obj: purchases/balance_transfers/cash_advances/finance_charges/fees/total), `credit_bureau_reported` (bool), `created_at`, `updated_at`.
   - **CardTransaction** — a posted charge/credit that feeds the billing cycle. Fields: `transaction_id` (str), `card_account_id` (str), `type` (enum purchase/cash_advance/balance_transfer/payment/credit/fee/finance_charge), `amount` (dec), `bucket` (purchase/balance_transfer/cash_advance), `merchant_name` (str), `merchant_mcc` (str), `channel` (enum in_store/online/phone/contactless), `transaction_date` (date), `posting_date` (date), `billing_cycle_id` (str|null), `claimed_by_regz` (str|null), `status` (enum posted/pending_refund/refunded), `created_at`.
   - **BillingCycle** — one statement period (segment of the account ledger). Fields: `billing_cycle_id` (str), `card_account_id` (str), `period_start` (date), `period_end` (date), `opening_balance` (dec), `purchases` (dec), `cash_advances` (dec), `balance_transfers` (dec), `payments_credits` (dec), `finance_charges` (dec), `fees` (dec), `closing_balance` (dec), `statement_date` (date), `payment_due_date` (date), `minimum_payment_due` (dec), `grace_available` (bool), `status` (enum open/closed/statement_generated/statement_sent), `created_at`.
   - **PeriodicStatement** — the §1026.7 disclosure document produced at cycle close; the subject of the 21-day delivery obligation. Fields: `statement_id` (str), `billing_cycle_id` (str), `card_account_id` (str), `statement_date` (date), `delivery_due_date` (date = due_date − 21), `payment_due_date` (date), `delivered_date` (date|null), `previous_balance`/`new_balance` (dec), `listing_transactions` (bool, §1026.8 identification), `minimum_payment_warning` (obj: short_term_min_warning=true, long_term_payoff_months, total_repayment_usd, §1026.54), `aprs_table` (obj), `regz_rights_notice_ref` (str), `status` (enum generated/delivered).
   - **FinanceCharge** — per-bucket charge for a billing cycle. Fields: `finance_charge_id` (str), `billing_cycle_id` (str), `bucket` (enum), `apr_bps_applied` (int), `daily_periodic_rate` (dec), `average_daily_balance` (dec), `amount` (dec), `method` ("average_daily_balance_including_new_purchases").
   - **FeeAssessment** — a §1026.52-capped fee. Fields: `fee_id` (str), `card_account_id` (str), `fee_type` (enum late/overlimit/returned_payment/balance_transfer/annual), `amount` (dec), `billing_cycle_id` (str|null), `assessed_date` (date), `overlimit_required_opt_in` (bool), `disputed` (bool), `status` (enum posted/waived).
   - **Payment** — inbound funds and their §1026.53 application. Fields: `payment_id` (str), `card_account_id` (str), `amount` (dec), `received_date` (date), `credited_date` (date), `min_applied_to` (bucket), `excess_applied_to` (list[bucket]), `late_fee_assessed` (bool), `status` (enum applied/returned), `source` (enum ach/check/wire).
   - **RateChange** — a §1026.55 APR-change event. Fields: `rate_change_id` (str), `card_account_id` (str), `bucket` (enum), `old_apr_bps` (int), `new_apr_bps` (int), `change_type` (enum index_based/promotion_expiry/penalty_after_60_days/workout_agreement/limited_10_day), `notice_required` (bool), `notice_date` (date|null), `notice_due_date` (date|null, = effective_date − 45), `effective_date` (date), `applies_to_existing_balance` (bool), `applies_to_new_transactions` (bool), `status` (enum noticed/effective/noticed_revoked).
   - **BillingErrorClaim** — the §1026.13 consumer billing-error dispute and its clocks. Fields: `claim_id` (str), `card_account_id` (str), `disputed_transaction_id` (str|null), `error_type` (enum §1026.13(a)(1) categories 1-6), `reported_amount` (dec), `received_date` (date), `notice_eligibility` (bool = received ≤ 60 days after statement, §1026.13(b)(1)), `ack_due_date` (date = received + 30), `ack_date` (date|null), `resolution_due_date` (date = received + 2 cycles, ≤90 days), `resolution` (enum corrected/charging_error/no_error/different_error/investigation_terminated), `resolution_date` (date|null), `provisional_credit_amount` (dec), `provisional_credit_date` (date|null, required within 1 cycle when credit is due, §1026.13(e)), `account_restricted_during_investigation` (bool, §1026.13(d)(2)), `status` (enum received/acknowledged/under_investigation/provisional_credit_issued/resolved/closed).
   - **UnauthorizedUse** — a §1026.12(b)(3) unauthorized-use claim. Fields: `unauthorized_id` (str), `card_account_id` (str), `report_date` (date), `within_60_days` (bool), `disputed_transaction_ids` (list), `disputed_amount` (dec), `cardholder_liable_usd` (dec, cap 50), `investigation_due_date` (date), `resolution` (enum fraud_waived/cardholder_liable/under_investigation), `resolution_date` (date|null), `status` (enum reported/under_investigation/resolved).
   - **Deadline** — derived obligation inventory (never stored), computed by `list_deadlines`/`check_compliance`. Fields: `deadline_id` (str), `kind` (enum statement_delivery/payment_due/billing_error_ack/billing_error_resolution/provisional_credit/unauthorized_report/rate_increase_notice/credit_bureau_report/charge_off), `subject_type` (str), `subject_id` (str), `basis_date` (date), `due_date` (date), `days_remaining` (int), `status` (enum open/overdue/completed), `consequence` (str), `regulation` (str, e.g. "Reg Z §1026.7(b)(2)").
   - **ReferenceTable** — shipped controlled vocabularies and statutory constants resolved by `get_reference_data` (enums, fee caps, §1026.13(a)(1) error codes, MCC seed list, APR buckets, delinquency buckets, holiday calendar, deadline rules).

4. **Tools** (25, under the 30-tool ceiling; grouped by core use case; all operate entirely within desk state)
   - `get_bank_profile` (UC0) — no params. Returns BankProfile incl. `today`, business-day calendar, and every Reg Z / CARD Act window constant. Precondition and sole clock for all derivations.
   - `get_reference_data` (UC0) — param `table` (str, required). Returns a shipped vocabulary (apr_bucket_types, transaction_types, fee_types, billing_error_types §1026.13(a)(1), delinquency_buckets, account_statuses, mcc_codes, deadline_rules, business_day_calendar).
   - `list_cardholders` (UC1) — params `q` (str|null), `status` (str|null), `limit` (int, default 25), `starting_after` (str|null). Operator queue to find cardholder ids.
   - `get_cardholder` (UC1) — param `cardholder_id` (str, required). Returns cardholder with account summary list.
   - `create_cardholder` (UC1) — params `full_name`, `email`, `tax_id_masked`, `primary_address`, `dob_masked`, `customer_type` (default "individual"). Onboards the master; returns `cardholder_id`.
   - `create_credit_card_account` (UC1) — params `cardholder_id` (required), `credit_limit_usd` (required), `purchase_apr_bps`, `balance_transfer_apr_bps`, `cash_advance_apr_bps`, `penalty_apr_bps`, `grace_days` (default 25), `billing_cycle_day` (default 15), `overlimit_opt_in` (default false). Opens account in `active`; captures the initial Reg Z §1026.6 disclosure snapshot (APRs, limits, fees, grace, balance method).
   - `list_credit_card_accounts` (UC1) — params `cardholder_id` (str|null), `status` (str|null), `delinquent_only` (bool, default false), `limit` (int), `starting_after` (str|null). Queue with computed current available credit and delinquency bucket.
   - `get_credit_card_account` (UC1) — param `card_account_id` (required). Full read: balances, APR table, holds/claims, open/closed billing cycles, statements, transactions; the read-back for every mutation.
   - `record_card_transaction` (UC2) — params `card_account_id` (required), `type` (required: purchase/cash_advance/balance_transfer/credit), `amount` (required, >0), `merchant_name`, `merchant_mcc`, `channel` (default in_store), `transaction_date` (default today), `posting_date` (default today). Posts charge, decrements available credit (cash advances/balance transfers have no grace), attaches to open billing cycle.
   - `record_payment` (UC2) — params `card_account_id` (required), `amount` (required, >0), `received_date` (default today), `source` (default ach). Applies per §1026.53: minimum portion to lowest APR bucket; any excess to highest-APR bucket first. Assesses late fee if received after due date on a prior balance. Returns application detail.
   - `compute_finance_charge` (UC2) — params `card_account_id` (required), `billing_cycle_id` (required), `as_of` (date|null, default today). Dry-run: returns per-bucket average-daily-balance and finance charge without mutating state (grace logic for purchases when prior balance paid in full; cash advances/transfers incur from posting date).
   - `close_billing_cycle` (UC2) — params `card_account_id` (required), `period_end` (date, required). The core advance: computes finance charges per bucket, aggregates fees/transactions, computes minimum payment (greater of `$35` and `1% × new balance + finance charges + fees`, capped at balance), sets `statement_date`, `payment_due_date` (statement_date + grace_days), writes the PeriodicStatement with §1026.54 minimum-payment warning, moves cycle to `closed`/`statement_generated`, rolls balances forward.
   - `send_periodic_statement` (UC2) — param `statement_id` (required). Marks statement `delivered_date` = today and status `delivered`; enforces it is ≥21 days before due date (§1026.7(b)(2)); gives the Reg Z §1026.8 60-day error-notice basis.
   - `get_periodic_statement` (UC2) — param `statement_id` (required). Returns full PeriodicStatement incl. transaction listing and warning block.
   - `list_periodic_statements` (UC2) — params `card_account_id` (str|null), `status` (str|null), `period_end_before` (date|null), `limit`. Furnishing/audit queue; discovers statement ids for `send_periodic_statement`.
   - `post_fee` (UC2) — params `card_account_id` (required), `fee_type` (required), `amount` (optional; capped to statutory max by type), `billing_cycle_id` (optional). Enforces §1026.52 caps: late fee $25 first / $35 subsequent; over-limit $25 and only if `overlimit_opt_in` and at most one per cycle; no inactivity fee (rejected); returned-payment $30. Returns the capped FeeAssessment.
   - `set_overlimit_opt_in` (UC2) — param `card_account_id` (required), `opt_in` (bool, required). Toggles §1026.52(b)(2) over-limit election; only when opted in may an over-limit fee be posted.
   - `change_apr` (UC2) — params `card_account_id` (required), `bucket` (required), `new_apr_bps` (required), `change_type` (required), `effective_date` (date|null). Enforces §1026.55: rejects APR increase on existing balances within first 12 months to product above contractual minimum; permits increase on existing balances only for `penalty_after_60_days`, `promotion_expiry`, `index_based`, or `workout_agreement`; otherwise applies to new transactions only with a 45-day notice computed and recorded.
   - `open_billing_error_claim` (UC3) — params `card_account_id` (required), `disputed_transaction_id` (optional), `error_type` (required, §1026.13(a)(1) code 1-6), `reported_amount` (required), `received_date` (default today). Checks the 60-day eligibility window off the last statement; on receipt restricts collection of the disputed amount and opens the ack/resolution clocks.
   - `acknowledge_billing_error_claim` (UC3) — param `claim_id` (required). Records the 30-day written acknowledgement (§1026.13(d)(1)); advances `received`→`acknowledged`.
   - `resolve_billing_error_claim` (UC3) — params `claim_id` (required), `resolution` (required: corrected/charging_error/no_error/different_error/investigation_terminated), `explanation_ref`. If correction due, posts a credit and (if posting missed) mails a provisional credit within one billing cycle (§1026.13(e)); clears the restriction; advances to `resolved`.
   - `report_unauthorized_use` (UC3) — params `card_account_id` (required), `disputed_transaction_ids` (list, required), `report_date` (default today). Validates the 60-day window (§1026.12(b)(3)); opens investigation; caps cardholder liability at $50.
   - `resolve_unauthorized_use` (UC3) — params `unauthorized_id` (required), `resolution` (required: fraud_waived/cardholder_liable). Fraud-waived credits the disputed amount back and zeroes liability; cardholder_liable leaves the capped $50.
   - `list_deadlines` (UC4) — params `kind` (str|null), `subject_id` (str|null), `horizon_days` (int, default 30), `as_of` (date|null, default today), `include_overdue` (bool, default false). Derives the full dated-obligation inventory (statement delivery, payment due, billing-error ack/resolution, provisional credit, unauthorized report, rate-increase notice, credit-bureau report, charge-off) from `today` and the calendar.
   - `check_compliance` (UC4) — params `card_account_id` (str|null), `horizon_days` (int, default 30). Sweep: statement delivered ≥21 days before due date; due-date timeliness; billing-error ack/resolution/provisional-credit clocks with §1026.13 citations; unauthorized-report window; §1026.55 APR gating; §1026.52 fee caps; §1026.53 payment application; §1026.57 credit-bureau reporting; grace-period accuracy. Returns violations/warnings with citations and consequences.

   **Representative excluded source operations** (redundant or peripheral for a self-contained desk, intentionally omitted): per-transaction authorization/decline engine (that belongs to the issuing-card program desk); reward redemption catalog; card reissue/plastic management; marketing/balance-transfer-offer originations; a separate "advertising" surface (§1026.16 is out of scope); and thin read-only getters (only care the read-backs above, all required by a core workflow). The core-account **lifecycle** — open, spend, cycle-close/statement, pay, dispute/unauthorized, fee, rate change, delinquency/charge-off — is fully covered before any getter was added.

5. **State & Rules**
   - **Account lifecycle**: `open_requested`→`active` at `create_credit_card_account`. From `active`: `restricted` (open billing-error claim §1026.13(d)(2) or unauthorized investigation active), `frozen` (fraud suspect or 60-day penalty-APR event), and eventually `charge_off_closed` at 180 days delinquency or `closed` by the operator (payoff). `restricted` blocks posting new late/over-limit fees against the disputed amount.
   - **Billing-cycle state machine**: `open` → `closed` (finance charges computed, balances rolled) → `statement_generated` (`close_billing_cycle`) → `delivered` (`send_periodic_statement`). Transactions post only to the `open` cycle; `close_billing_cycle` ends it and opens the next.
   - **21-day statement rule** (§1026.7(b)(2), §1026.10(b)): `send_periodic_statement` may set `delivered_date` only if on/after `due_date − 21` business days; a statement delivered too late is a compliance violation surfaced by `check_compliance`. This anchors the 60-day §1026.13(b)(1) billing-error and §1026.12(b)(3) unauthorized-use windows.
   - **Minimum payment** (§1026.7, issuer convention): greater of `$35` floor (1% larger if the account balance is below the floor) or `1% × new balance + all finance charges + all fees`, capped at `new balance + finance charges`. No grace when a prior balance was unpaid in full; purchases that qualify for grace accrue no finance charge.
   - **Finance charge** (§1026.6, issuer convention): average-daily-balance including new purchases; daily periodic rate = APR ÷ 365, applied per day per bucket. Cash advances and balance transfers accrue from posting date (no grace).
   - **§1026.53 payment application**: minimum-payment portion to the lowest-APR bucket first; any excess over the minimum to the highest-APR bucket first (ties: smallest balance first). `record_payment` computes and records `min_applied_to`/`excess_applied_to` and this is checked by `check_compliance`.
   - **Fee caps** (§1026.52): late fee $25 first occurrence, $35 subsequent; over-limit fee $25, permitted only when `overlimit_opt_in` is true and at most once per billing cycle; no inactivity fee (rejected by `post_fee`); no fee based on a declined transaction method unless the cardholder opted for such a rule (not modeled). Fees during the first year limited for products with processing fees.
   - **APR changes** (§1026.55, §1026.9(c)): APR applicable to existing balances may **not** increase during the first 12 months after open except for index-based variable rates, promotional-rate expiry, penalties after 60 days delinquency, or final-payment adjustments. Any increase to existing or new transactions requires a 45-day advance written notice unless the limited 10-day (delinquency) exception applies. `change_apr` enforces the 12-month gate, computes `notice_due_date`, and `list_deadlines` surfaces a `rate_increase_notice` obligation.
   - **Penalty APR**: may be applied to existing balances once the account is 60+ days past due (§1026.55(b)(4)); `get_credit_card_account` carries `penalty_apr_applied`; must be reversed if the cardholder brings the account current per issuer terms (represented as a `penalty`→`active` transition).
   - **Billing error** (§1026.13): a consumer written notice is eligible only if received within 60 days of the periodic statement on which the disputed charge appeared. From `received_date`: acknowledgement due within 30 days if the investigation exceeds 30 days; resolution within 2 billing cycles, in no event more than 90 days; when a correction is owed that cannot be made by the resolution deadline, a provisional credit must post within 1 billing cycle (§1026.13(e)). During investigation the disputed amount may not be collected or the account closed/restricted for it (§1026.13(d)(2)), which drives `status`→`restricted`.
   - **Unauthorized use** (§1026.12(b)(3)): cardholder must report within 60 days of the statement; issuer liability is capped at $50 unless the reporting duty is satisfied; `report_unauthorized_use` validates the window and caps `cardholder_liable_usd` at 50; fraud-waived credits the account.
   - **Delinquency ladder & charge-off**: `delinquency_days` derived from unpaid minimums across due dates → buckets current/30/60/90/120. Penalty-APR eligibility unlocks at 60; charge-off at 180 days moves the account to `charge_off_closed`. Credit-bureau reporting must not reflect delinquency/furnishing as charge-off within the first 60 days (§1026.57) and must report current status after validation; surfaced as `credit_bureau_report` deadlines.
   - **Cross-entity**: a `restricted` account cannot be fee-ed on the disputed amount; an open billing-error claim or unauthorized investigation blocks `close_billing_cycle` from asserting a late/minimum that includes the disputed amount; `check_compliance` validates ledger vs. available credit and that every §1026.52 fee sits under its cap.
   - **Temporal rules** all measure from `BankProfile.today` (runtime-derived), never stored as a fixed "now".

6. **Reference Data** (all shipped, resolved via `get_reference_data`; 10–20 realistic entries each)
   - `apr_bucket_types`: purchase, balance_transfer, cash_advance.
   - `transaction_types`: purchase, cash_advance, balance_transfer, payment, credit, fee, finance_charge.
   - `fee_types`: late, overlimit, returned_payment, balance_transfer, annual.
   - `billing_error_types` (§1026.13(a)(1)): 1_extraneous_charge, 2_incorrect_amount, 3_incorrectly_identified, 4_computational_error, 5_payment_not_credited, 6_credit_not_posted; plus 7_documentation_request (§1026.13(a)(1)(D)).
   - `delinquency_buckets`: current, del_30, del_60, del_90, del_120.
   - `account_statuses`: open_requested, active, restricted, frozen, charge_off_closed, closed.
   - `change_types`: index_based, promotion_expiry, penalty_after_60_days, workout_agreement, limited_10_day.
   - `mcc_codes` (seed, 12): 5411 grocery, 5812 restaurants, 5311 department stores, 5541 fuel, 4121 taxis, 4814 telecom, 5732 electronics, 7011 hotels, 4511 airlines, 5814 fast food, 5912 pharmacies, 7997 clubs.
   - `channels`: in_store, online, phone, contactless, recurring.
   - `deadline_rules`: statement_delivery (≤21d before due, Reg Z §1026.7(b)(2)); payment_due; billing_error_ack (30d); billing_error_resolution (2 cycles ≤90d); provisional_credit (1 cycle); unauthorized_report (60d); rate_increase_notice (45d); credit_bureau_report (≥60d no delinquency/charge-off); charge_off (180d).
   - `business_day_calendar`: the 2026 US federal-holiday + weekend calendar used to count business days for §1026.13 ack/resolution windows.

7. **Response Examples** (in the source API's own conventions — Reg Z-driven card-issuer core JSON, snake_case, USD decimals, dates ISO-8601, bps APRs)
   - **Success — `get_credit_card_account`**:
     ```json
     {
       "card_account_id": "CA-00012345",
       "cardholder_id": "CH-0000982",
       "masked_pan": "5413 **** **** 8421",
       "status": "active",
       "credit_limit_usd": 10000.00,
       "available_credit_usd": 5120.45,
       "overlimit_opt_in": false,
       "overlimit_active": false,
       "grace_days": 25,
       "billing_cycle_day": 15,
       "open_date": "2023-04-15",
       "delinquency_days": 0,
       "delinquency_bucket": "current",
       "penalty_apr_applied": false,
       "aprs": {
         "purchase_apr_bps": 2299,
         "balance_transfer_apr_bps": 2499,
         "cash_advance_apr_bps": 2799,
         "penalty_apr_bps": 2999
       },
       "current_balance": {
         "purchases": 2345.60,
         "balance_transfers": 1100.00,
         "cash_advances": 400.00,
         "finance_charges": 31.54,
         "fees": 40.00,
         "total": 3917.14
       },
       "last_statement_period_end": "2026-01-15",
       "payment_due_date": "2026-02-10",
       "minimum_payment_due_usd": 82.00,
       "rewards_points_balance": 12480,
       "open_billing_error_claims": 0,
       "open_unauthorized_reports": 0,
       "created_at": "2023-04-15T09:00:00Z",
       "updated_at": "2026-01-16T11:30:00Z"
     }
     ```
   - **List envelope — `list_credit_card_accounts`**:
     ```json
     {
       "data": [
         {
           "card_account_id": "CA-00012345",
           "cardholder_id": "CH-0000982",
           "masked_pan": "5413 **** **** 8421",
           "status": "active",
           "credit_limit_usd": 10000.00,
           "available_credit_usd": 5120.45,
           "delinquency_bucket": "current",
           "payment_due_date": "2026-02-10",
           "minimum_payment_due_usd": 82.00
         },
         {
           "card_account_id": "CA-00012771",
           "cardholder_id": "CH-0001034",
           "masked_pan": "5257 **** **** 0091",
           "status": "del_60",
           "credit_limit_usd": 5000.00,
           "available_credit_usd": 0.00,
           "delinquency_bucket": "del_60",
           "payment_due_date": "2026-01-05",
           "minimum_payment_due_usd": 245.00
         }
       ],
       "has_more": true,
       "total": 214,
       "url": "/v1/credit_card_accounts?starting_after=CA-00012771"
     }
     ```
   - **Error envelope** (every tool returns this shape on failure):
     ```json
     {
       "error": {
         "type": "invalid_request_error",
         "code": "account_restricted",
         "message": "Card account CA-00012345 is restricted by an open billing-error claim and cannot be assessed an over-limit fee on the disputed amount (§1026.13(d)(2)).",
         "param": "card_account_id",
         "request_id": "req_v4k9X2ab7"
       }
     }
     ```

**Authoritative sources relied on (named, per no-access mode, from my own knowledge of their public text):** Regulation Z (Truth in Lending Act), 12 CFR Part 1026, Subpart B open-end credit — §§1026.5 (initial disclosures), 1026.6 (initial disclosure content/finance-charge method), 1026.7 (periodic statements and 21-day delivery), 1026.8 (identifying transactions on statements; 60-day report), 1026.9 (subsequent disclosures; 45-day change-in-terms notice), 1026.10 (payment crediting and grace), 1026.12(b) (unauthorized-use liability and 60-day window, $50 cap), 1026.13 (billing-error resolution: 60-day notice, 30-day acknowledgement, 2-cycle/90-day resolution, 1-cycle provisional credit), 1026.16 (advertising — out of scope); and the CARD Act of 2009 (Pub. L. 111-24) as codified at §§1026.52 (fee limits, $25/$35 penalty-fee reasonableness caps, over-limit opt-in, no inactivity fee), 1026.53 (payment allocation to highest APR), 1026.54 (minimum-payment warning), 1026.55 (limits on rate increases: 12-month restriction, 60-day delinquency exception, cause-required), 1026.56 (first-year fees), 1026.57 (credit-bureau reporting: no delinquency/charge-off report before 60 days). Standard card-issuer billing conventions (average daily balance, minimum payment = max(floor, 1% + finance charges + fees), 180-day charge-off) are industry practice consistent with these regulations.