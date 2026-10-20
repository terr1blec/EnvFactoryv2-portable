# 1. Direction

**SecuritiesLendingOperationsDesk** — a prime-brokerage / agent-lender equity **securities-lending and collateral-management desk** reproducing the ISLA Global Master Securities Lending Agreement (GMSLA 2010) operating lifecycle, overlaid with US SEC Regulation SHO (17 CFR 242.203–204) locate and close-out duties and Rule 13f-2 (Form SH) monthly short-position reporting. It fills a clear finance-domain gap: the two existing equity-brokerage desks hold lendable listed securities but stop at holding positions; no environment locates, lends, collateralizes, marks-to-market, manufactures dividend entitlements, returns, or buy-in-recovers a securities loan. Here all of that runs to completion against counterparties (beneficial-owner lenders, borrower brokers, custodians) that live entirely in desk state.

# 2. Overview

The desk is the lending agent (SecuritiesLendingOperationsDesk) for beneficial-owner lender clients (mutual funds, pension funds) and the matching counterparty to borrower brokers and hedge funds. The operator first discovers lendable inventory (Instrument) and counterparties (Counterparty) on each side. It then executes and settles a securities loan (SecuritiesLoan) against cash or non-cash collateral (CollateralPosition). Each Valuation Date it marks the loaned securities and the collateral to market (Valuation) and, where the secured party is under- or over-collateralized, issues and settles MarginCall variation top-ups or returns. When the issuer declares a CorporateAction on loaned securities, the desk protects the lender's entitlement either by a ManufacturedPayment from the borrower or by a mandatory return through the record/ex date (ReturnInstruction). Fees and rebates are computed and settled (compute_loan_fee / record_fee_settlement), writes posting CashTransaction journal lines. Failed returns are recovered via BuyIn. Every date-sensitive duty (margin-call settlement window, manufactured-payment day, mandatory recall record date, T+1 return, 13f-2 monthly filing, buy-in window) is a derived Deadline computed on demand against DeskProfile.today and the SIFMA business-day calendar. All records, parties, reference data, and events ship with the environment; every workflow completes self-contained with no external service or credential.

# 3. Entities

### DeskProfile
Singleton desk identity and policy seed from which every derivation (valuation time, margin ratios, benchmarks, windows, business-day calendar, `today`) is computed.
- `desk_id`: str — unique. Default `"SLD-0001"`.
- `firm_name`: str — desk legal name. Default `"Meridian Prime Services"`.
- `role`: enum `AGENT_LENDER|PRINCIPAL` — default `AGENT_LENDER`.
- `gmsla_version`: str — default `"2010"`.
- `default_currency`: str — default `"USD"`.
- `valuation_currency`: str — default `"USD"`.
- `valuation_time`: str — SIFMA mark time. Default `"16:00:00-05:00"`.
- `interest_benchmark`: enum `SOFR|FEDFUNDS|SONIA` — default `SOFR` (cash-collateral rebate benchmark).
- `benchmark_rate_bps`: int — SOFR proxy; default `532` (i.e. 5.32%).
- `margin_ratios`: map collage — `{"CASH":"100.00%","GOV_DEBT":"102.00%","EQUITY":"105.00%"}`.
- `cash_collateral_loan_value_pct`: str — default `"100.00%"`.
- `min_margin_topup_amount_minor`: int — floor under a margin top-up amount; default `25000`.
- `policy_windows`: map — `{"manufactured_payment_settlement_days":0,"return_settlement_days":1,"margin_call_settlement_hours":24,"buyin_dispute_days":5,"recall_settlement_days":1}`.
- `holiday_calendar`: list of dates — SIFMA/US business days (shipped).
- `today`: date — simulated current date (using `DeskProfile.today`).

### Instrument
Lendable listed-equity reference record that supplies tradable/lendable flags, current simulated price, demand class, and borrow-fee/rebate reference.
- `instrument_id`: str — unique `ins_...`.
- `symbol`: str — e.g. `"AAPL"`.
- `issuer`: str.
- `isin`: str; `cusip`: str.
- `asset_class`: str — default `"EQUITY"`.
- `listed_exchange`: str — `"NASDAQ"|"NYSE"`.
- `lendable_status`: enum `LENDABLE|NOT_LENDABLE` — default `LENDABLE`.
- `available_quantity`: int — shares available to lend (drives Reg SHO locate).
- `demand_classification`: enum `GC|BENCHMARK|HTB`.
- `fee_rate_bps`: int — non-cash borrow fee in bps; e.g. 13 for GC, 750 for HTB.
- `rebate_rate_bps`: int — cash-collateral rebate in bps.
- `utilization_pct`: int — of lendable inventory out on loan.
- `current_price_minor`: int — USD minor units (cents).
- `price_currency`: str — `"USD"`.
- `collateral_eligible`: bool.
- `corporate_actions`: list of `corporate_action_id`.

### Counterparty
Beneficial-owner lender, borrower, or custodian on the desk.
- `counterparty_id`: str — unique `cpy_...`.
- `name`: str.
- `type`: enum `BORROWER|LENDER_OWNER|CUSTODIAN`.
- `sector`: str.
- `legal_entity`: str.
- `credit_rating`: str — S&P/Moody's (e.g. `"AA-"`).
- `agreement_type`: enum `GMSLA_2010|MSLA` — default `GMSLA_2010`.
- `agreement_date`: date.
- `base_currency`: str — `"USD"`.
- `default_margin_ratio`: str — applied when a loan does not override it.
- `sanctioned`: bool.
- `status`: enum `ACTIVE|SUSPENDED`.

### SecuritiesLoan
The central aggregate record of record governing the borrowing and its collateral, fees, entitlements, and returns.
- `loan_id`: str — unique `slo_...`.
- `loan_reference`: str — short desk reference.
- `borrower_id`, `lender_id`, `custodian_id`: counterparty ids.
- `instrument_id`: str; `symbol`: str.
- `loan_type`: enum `OPEN|TERM`.
- `qty`: int — booked quantity; `remaining_qty`: int; `returned_qty`: int.
- `loaned_value_minor`: int — current market value of loaned securities.
- `collateral_type`: enum `CASH|NON_CASH`.
- `fee_rate_bps`: int; `rebate_rate_bps`: int; `negotiated_rate_bps`: int.
- `open_date`: date; `settlement_date`: date; `return_date`: date; `term_end_date`: date (TERM only).
- `status`: enum `PENDING_SETTLEMENT|SETTLED|MARGIN_CALL_PENDING|ON_CALL|RETURNED_PARTIAL|RETURNED|CLOSED|BUY_IN|CANCELED`.
- `collateral_value_minor`: int; `margin_required_minor`: int; `margin_shortfall_minor`: int.
- `gross_amount_minor`: int; `net_amount_minor`: int; `cumulative_fee_minor`: int.
- `collateral_positions`: list of `CollateralPosition`; `manufactured_payments`: list of `ManufacturedPayment`; `returns`: list of `ReturnInstruction`.
- `corporate_action_status`: enum `NONE|PENDING_RETURN|MANUFACTURED_PAYMENT`.
- `created_at`, `updated_at`: datetime.

### CollateralPosition
A tranche of posted collateral (cash or securities).
- `collateral_id`: str — unique `col_...`.
- `loan_id`: str.
- `collateral_type`: enum `CASH|GOV_DEBT|EQUITY`.
- `instrument_id`: str, optional (non-cash).
- `quantity`: int (non-cash).
- `unit_price_minor`: int.
- `value_minor`: int — market value before haircut.
- `haircut_bps`: int — e.g. 0 (cash), 200 (gov), 500 (equity).
- `accounted_value_minor`: int — value after haircut.
- `margin_ratio`: str — ratio applied.
- `status`: enum `POSTED|RETURNED`.
- `posted_at`: datetime.

### Valuation
Daily mark of both legs.
- `valuation_id`: str — unique `val_...`.
- `loan_id`: str.
- `valuation_date`: date.
- `security_price_minor`: int; `security_value_minor`: int.
- `collateral_value_minor`: int.
- `margin_required_minor`: int.
- `margin_shortfall_minor`: int — positive = under-collateralized.
- `status`: enum `COLLATERAL_OK|UNDER_COLLATERALIZED|OVER_COLLATERALIZED`.
- `created_at`: datetime.

### MarginCall
A demand to top up (or instruction to return) variation margin.
- `margin_call_id`: str — unique `mcl_...`.
- `loan_id`: str.
- `valuation_date`: date.
- `amount_due_minor`: int.
- `amount_covered_minor`: int.
- `amount_uncovered_minor`: int.
- `status`: enum `ISSUED|COVERED|DEFAULTED`.
- `issue_time`: datetime; `due_by`: datetime (24h window); `responded_at`: datetime.

### CorporateAction
Inbound issuer event on a lendable instrument.
- `corporate_action_id`: str — unique `ca_...`.
- `instrument_id`: str; `symbol`: str.
- `type`: enum `CASH_DIVIDEND|STOCK_DIVIDEND|SPLIT|MERGER|RIGHTS`.
- `ex_date`: date; `record_date`: date; `pay_date`: date.
- `amount_per_share_minor`: int (cash dividend).
- `ratio`: str (split, e.g. `"2:1"`).
- `status`: enum `ANNOUNCED|APPLIED|PROCESSED`.
- `on_loan_impact`: enum `NONE|MANUFACTURED_PAYMENT|MANDATORY_RETURN`.
- `description`: str.

### ManufacturedPayment
The equivalent distribution the borrower must deliver to the lender on the distribution's payment day (GMSLA).
- `mp_id`: str — unique `mpr_...`.
- `loan_id`: str; `corporate_action_id`: str.
- `type`: enum `DIVIDEND|INTEREST|OTHER`.
- `gross_amount_minor`: int; `tax_withheld_minor`: int; `net_amount_minor`: int.
- `ex_date`: date; `record_date`: date; `pay_date`: date.
- `status`: enum `CALCULATED|DUE|PAID`.
- `paid_at`: datetime.

### ReturnInstruction
A request/order to return loaned securities.
- `return_id`: str — unique `ret_...`.
- `loan_id`: str.
- `type`: enum `PARTIAL|FULL|RECALL|TERM_END|CORP_ACTION`.
- `quantity`: int.
- `status`: enum `PENDING|DUE|SETTLED|FAILED`.
- `requested_date`: date; `due_date`: date; `returned_at`: datetime.

### BuyIn
A market purchase of equivalent securities after a return fail.
- `buy_in_id`: str — unique `buy_...`.
- `loan_id`: str.
- `quantity`: int.
- `trigger`: enum `RETURN_FAIL|CORP_ACTION_FAIL`.
- `purchase_price_minor`: int; `amount_minor`: int; `difference_minor`: int — extra cost owed by borrower.
- `status`: enum `INITIATED|FILLED|SETTLED`.
- `initiated_at`: datetime; `settled_at`: datetime.

### CashTransaction
The desk cash journal entry for fees, rebates, manufactured payments, and variation margin.
- `cash_txn_id`: str — unique `ctx_...`.
- `loan_id`: str.
- `type`: enum `FEE|REBATE|MANUFACTURED_PAYMENT|VARIATION_MARGIN`.
- `amount_minor`: int; `currency`: str; `direction`: enum `CREDIT|DEBIT`.
- `booked_at`: datetime.

### Deadline
Derived dated-obligation row computed on demand against `DeskProfile.today`; never stored.
- `deadline_id`, `kind` (enum `MARGIN_CALL|MANUFACTURED_PAYMENT|RETURN|RECALL|TERM_END|BUY_IN|13F2_REPORT`), `loan_id`, `subject`, `basis_date`, `due_date`, `days_remaining`, `status` (`PENDING|DUE|OVERDUE`), `consequence`.

### ReferenceTable
Shipped controlled vocabularies (collateral types, loan statuses, corporate action types, demand classes, terms, return types, buy-in triggers, deadline kinds, sample instruments/rates) read via `get_reference_data`.

### DeskEvent
Append-only audit ledger — every state advance appends a row; consumed by `check_compliance` and `list_loan_events`-style reads.

# 4. Tools (30)

**Discovery / context**
- `get_desk_profile()` — load desk identity, margin ratios, benchmark, policy windows, holiday calendar, `today`. Return: `DeskProfile`. Errors: none.
- `get_reference_data(table, query?, limit?)` — return a controlled vocabulary (collateral types, statuses, enums, sample instruments). Return: `{table, rows}`.
- `search_instruments(symbol?, demand_classification?, lendable_status?, limit?)` — discover lendable symbols by filters; feeds `open_loan` and locate. Return: list of `Instrument`. Errors: `ENTITY_NOT_FOUND` if none match.
- `get_instrument(instrument_id_or_symbol)` — read one instrument incl. available_quantity and current_price. Errors: `ENTITY_NOT_FOUND`.
- `list_counterparties(type?, status?, limit?)` — counterparty queue for `open_loan`. Return: list of `Counterparty`.
- `get_counterparty(counterparty_id)` — read one counterparty incl. credit_rating, status. Errors: `ENTITY_NOT_FOUND`.

**Loan lifecycle**
- `open_loan(instrument_id, borrower_id, lender_id, custodian_id?, loan_type, quantity, collateral_type, fee_rate_bps?, rebate_rate_bps?, negotiated_rate_bps?, term_end_date?)` — core advance. Validates lendable status, available_quantity (Reg SHO locate), counterparty status, and collateral eligibility, then executes the loan in `PENDING_SETTLEMENT`. Return: `SecuritiesLoan`. Errors: `LOAN_LOCATE_UNAVAILABLE`, `COUNTERPARTY_INACTIVE`, `INSTRUMENT_NOT_LENDABLE`, `INSUFFICIENT_AVAILABLE`, `INVALID_PARAMETER`.
- `get_loan(loan_id)` — read the aggregate with nested collateral, manufactured payments, returns. Errors: `ENTITY_NOT_FOUND`.
- `list_loans(status?, symbol?, borrower_id?, lender_id?, from?, to?, limit?)` — discovery queue incl. `next_deadline`. Return: envelope.
- `settle_loan(loan_id, settled_at?)` — T+1 settle: move court securities and post initially required collateral; status → `SETTLED`. Errors: `INVALID_STATE` unless `PENDING_SETTLEMENT`.
- `cancel_loan(loan_id, reason)` — cancel before settle; status → `CANCELED`. Errors: `INVALID_STATE` if already settled.
- `request_loan_return(loan_id, quantity?, type?, due_date?)` — operator issues a return instruction (partial/full) on behalf of a party; sets `due_date` as T+1 for open loans; status → `ON_CALL` for recall-type. Errors: `INVALID_STATE`, `QUANTITY_EXCEEDS_REMAINING`.
- `record_loan_return(return_id, quantity_received, received_at?)` — borrower delivers; decrements `remaining_qty`, decreases collateral, computes fee through the return date; part-return keeps loan `SETTLED`, full return → `RETURNED`. Errors: `INVALID_STATE`, `QUANTITY_MISMATCH`.
- `recall_loan(loan_id, reason?)` — lender-directed mandatory return (e.g., to sell or for corporate-action entitlement); creates a ReturnInstruction of type `RECALL` due T+1. Errors: `INVALID_STATE`.
- `close_loan(loan_id, reason)` — fully close a `RETURNED` loan after fee/manufactured payments settled. Errors: `INVALID_STATE`, `OUTSTANDING_OBLIGATION` if manufactured payments or margin unsettled.

**Collateral & valuation**
- `post_collateral(loan_id, collateral_type, instrument_id?, quantity?, amount_minor?)` — borrower posts collateral; computes accounted value after haircut; updates `collateral_value_minor` and collateral positions. Errors: `INVALID_STATE`, `INSUFFICIENT_COLLATERAL_VALUE`.
- `return_collateral(collateral_id, reason)` — return excess/matched collateral to borrower; only when `margin_shortfall <= 0`. Errors: `INVALID_STATE`, `MARGIN_SHORTFALL_OUTSTANDING`.
- `run_daily_valuation(loan_id, security_price_minor?, as_of?)` — mark both legs at `valuation_time`; produce `Valuation` and set `margin_required`, `margin_shortfall`; status `UNDER_COLLATERALIZED|OVER_COLLATERALIZED|COLLATERAL_OK`. Return: `Valuation`. Errors: `INVALID_STATE` unless `SETTLED`.
- `issue_margin_call(loan_id, amount_due_minor?)` — raise a `MarginCall` for the current shortfall with 24h `due_by`. Errors: `MARGIN_CALL_ALREADY_ISSUED`, `NO_SHORTFALL`.
- `respond_to_margin_call(margin_call_id, amount_covered_minor, collateral_id?)` — borrower covers; `COVERED` if shortfall eliminated; posts a CashTransaction of type `VARIATION_MARGIN`. Errors: `INVALID_STATE`, `INSUFFICIENT_COVER`; if window elapsed → `DEFAULTED`.

**Corporate actions & entitlements**
- `list_corporate_actions(instrument_id?, type?, status?, from_ex_date?, to_ex_date?)` — inbound issuer announcements to apply. Return: list.
- `apply_corporate_action(corporate_action_id)` — apply to the instrument and any open loans: set `on_loan_impact` (`MANUFACTURED_PAYMENT` for cash dividend, `MANDATORY_RETURN` for a record-date block / split that needs return). If `MANDATORY_RETURN`, raise a `RECALL` ReturnInstruction due before record date. Errors: `INVALID_STATE`, `NO_OPEN_LOAN`.
- `calculate_manufactured_payment(loan_id, corporate_action_id)` — compute gross/withheld/net manufactured payment for the on-loan quantity as of record date. Errors: `NO_ENTITLEMENT`, `INVALID_STATE`.
- `process_manufactured_payment(mp_id, net_amount_received?, paid_at?)` — borrower delivers the manufactured payment on `pay_date`; status → `PAID`; posts a CashTransaction to lender. Errors: `PAYMENT_OVERDUE`, `INVALID_STATE`.

**Fees & settlement**
- `compute_loan_fee(loan_id, as_of?)` — accrue fee/rebate: cash collateral `fee = loaned_value × (benchmark − rebate)/360 × days`; non-cash `fee = loaned_value × fee_rate_bps/10000/360 × days`. Return `{gross_amount_minor, net_amount_minor, cumulative_fee_minor}`. Errors: `INVALID_STATE`.
- `record_fee_settlement(loan_id, amount_minor?, paid_at?)` — post a `CashTransaction` type `FEE`/`REBATE` and update `cumulative_fee_minor`. Errors: `INVALID_STATE`.

**Buy-in recovery**
- `create_buy_in(return_id?, loan_id?, quantity, reason)` — after a return fail on `due_date`, initiate a market purchase; status → `BUY_IN`. Errors: `INVALID_STATE`, `RETURN_NOT_FAILED`.
- `resolve_buy_in(buy_in_id, purchase_price_minor, settled_at?)` — record the purchase price, compute `difference_minor` owed by borrower, settle; status → `SETTLED`. Errors: `INVALID_STATE`.

**Compliance & deadlines**
- `list_deadlines(kind?, loan_id?, from_due?, to_due?, horizon_days?, include_overdue?)` — derived obligation inventory (margin calls, manufactured payments, returns/recalls, term ends, buy-in disputes, 13f-2). Return: envelope.
- `check_compliance(loan_id?, as_of_date?, horizon_days?)` — audit gate: verify locates on every open loan (Reg SHO 203(b)(1)), manufactured payments delivered by pay-date (GMSLA), margin shortfalls settled within the 24h window, returns due before record/ex dates met, and the monthly 13f-2 report status. Return: list of violations with citations and consequences. Errors: none.

**Excluded as redundant/peripheral**: no admin/bulk instrument-upload endpoints, no per-custodian regulatory-report downloads, no thin getters for every child (history reads via `get_loan` nested and `DeskEvent`), no price-feed admin (prices arrive as seeded instrument prices/valuation inputs).

# 5. State & Rules

**Loan state machine (SecuritiesLoan.status):**
`PENDING_SETTLEMENT → SETTLED → (MARGIN_CALL_PENDING | ON_CALL | RETURNED_PARTIAL) → RETURNED → CLOSED`, plus `CANCELED` (only before settle) and `BUY_IN` (from a pending or failed return/corp-action).

**Locate / Reg SHO 203(b)(1):** `open_loan` must satisfy `quantity ≤ available_quantity` for the instrument, with a debited "located" earmark on `available_quantity` at execution. Any attempted borrow beyond availability fails with `LOAN_LOCATE_UNAVAILABLE`.

**Margin mechanics (GMSLA):** On each Valuation Date the desk computes `margin_required = security_value × margin_ratio[collateral_type]`. `margin_shortfall = margin_required − collateral_value_accounted`. If `shortfall > min_margin_topup_amount_minor`, a `MarginCall` is due within `policy_windows.margin_call_settlement_hours` (24h); unresolved margin calls move the loan to `MARGIN_CALL_PENDING` and `check_compliance` flags a violation. Excess collateral can be returned only when shortfall ≤ 0.

**Fee & rebate settlement:** Cash collateral: accrued `fee = loaned_value × (benchmark_rate_bps − rebate_rate_bps)/10000 × days/360` (lender earns when the shareholder-of-record rebate is below benchmark; borrower pays when negative spread). Non-cash collateral: borrower pays `loaned_value × fee_rate_bps/10000 × days/360`. Fees accrue daily and are settled by `record_fee_settlement`.

**Corporate-action entitlement (GMSLA paras 5 and 15):** For a cash dividend on loaned securities, `apply_corporate_action` sets `on_loan_impact = MANUFACTURED_PAYMENT`; the borrower must deliver the manufactured payment on `pay_date` (0-day window). For actions that block the lender from receiving the entitlement (splits, rights, record-date blocks), `on_loan_impact = MANDATORY_RETURN` and a recall ReturnInstruction is raised due on/ before the record date; if the borrower fails to return by then, the borrower must manufacture the entitlement or face a buy-in.

**Return & recall rules:** Open loans are returnable on T+1 notice (`return_settlement_days = 1`). TERM loans are returnable no earlier than `term_end_date` absent a mutual close. Return requests decrement `remaining_qty` only on physical delivery (`record_loan_return`). A `RECALL` return due before a record/ex date is verified in `check_compliance`.

**Buy-in:** If a return (including a mandatory corporate-action return) is not delivered by `due_date` (`return_status = FAILED`), the desk may `create_buy_in`; after the buy-in fills, `difference_minor` (price delta above the loan/locate price plus costs) is charged to the borrower (GMSLA buy-in provisions).

**13f-2 report:** The desk, as a reporting agent over its lendable book, produces a monthly short-position/loan-balance reporting obligation due within 14 calendar days of each month end; surfaced as a `Deadline` of kind `13F2_REPORT` and enforced in `check_compliance`.

**Temporal:** all due dates/windows are computed against `DeskProfile.today` and the `holiday_calendar`, so deadlines are "now"-relative and shift deterministically when `today` advances.

# 6. Reference Data

**Lendable instruments (demand class, fee, rebate, price, availability):**
- AAPL — GC — fee 13bps / rebate 30bps — $2,1000.00 — avail 5,000,000
- MSFT — GC — fee 13bps / rebate 30bps — $4,1500.00 — avail 4,200,000
- NVDA — BENCHMARK — fee 25bps / rebate 15bps — $9,5000.00 — avail 800,000
- TSLA — BENCHMARK — fee 30bps / rebate 12bps — $2,5400.00 — avail 1,200,000
- AMZN — GC — fee 15bps / rebate 28bps — $1,8600.00 — avail 3,000,000
- GOOGL — GC — fee 14bps / rebate 29bps — $1,7400.00 — avail 2,800,000
- GME — HTB — fee 750bps / rebate −200bps — $2,505.00 — avail 60,000
- AMC — HTB — fee 900bps / rebate −250bps — $3,420.00 — avail 45,000
- PLTR — BENCHMARK — fee 40bps / rebate 8bps — $2,180.00 — avail 900,000
- JPM — GC — fee 12bps / rebate 31bps — $2,0500.00 — avail 2,200,000

**Collateral types & margin ratios:** CASH 100.00%; GOV_DEBT 102.00% (haircut 200bps); EQUITY 105.00% (haircut 500bps).

**Loan statuses:** PENDING_SETTLEMENT, SETTLED, MARGIN_CALL_PENDING, ON_CALL, RETURNED_PARTIAL, RETURNED, CLOSED, BUY_IN, CANCELED.

**Corporate action types:** CASH_DIVIDEND, STOCK_DIVIDEND, SPLIT, MERGER, RIGHTS.

**Manufactured payment statuses:** CALCULATED, DUE, PAID.

**Margin call statuses:** ISSUED, COVERED, DEFAULTED.

**Return types:** PARTIAL, FULL, RECALL, TERM_END, CORP_ACTION.

**Buy-in triggers:** RETURN_FAIL, CORP_ACTION_FAIL.

**Deadline kinds:** MARGIN_CALL, MANUFACTURED_PAYMENT, RETURN, RECALL, TERM_END, BUY_IN, 13F2_REPORT.

**Benchmark:** SOFR 532bps.

# 7. Response Examples

**`open_loan` success (API convention, ids fabricated):**
```json
{
  "loan_id": "slo_1a2b3c",
  "loan_reference": "SL-2024-00117",
  "borrower_id": "cpy_brw_01",
  "lender_id": "cpy_ldr_04",
  "custodian_id": "cpy_cst_02",
  "instrument_id": "ins_aapl",
  "symbol": "AAPL",
  "loan_type": "OPEN",
  "quantity": 50000,
  "qty": 50000,
  "remaining_qty": 50000,
  "collateral_type": "CASH",
  "fee_rate_bps": 13,
  "rebate_rate_bps": 30,
  "collateral_value_minor": 105000000,
  "loaned_value_minor": 105000000,
  "margin_required_minor": 105000000,
  "margin_shortfall_minor": 0,
  "status": "PENDING_SETTLEMENT",
  "open_date": "2024-06-17",
  "settlement_date": "2024-06-18",
  "return_date": null,
  "created_at": "2024-06-17T09:31:00-04:00"
}
```

**`list_loans` envelope:**
```json
{
  "data": [
    {
      "loan_id": "slo_1a2b3c",
      "symbol": "AAPL",
      "status": "PENDING_SETTLEMENT",
      "collateral_type": "CASH",
      "next_deadline": {
        "kind": "RETURN",
        "subject": "Any-party open-return window",
        "basis_date": "2024-06-18",
        "due_date": "2024-06-19",
        "days_remaining": 2
      }
    }
  ],
  "meta": {
    "total_results": 1,
    "page": 1,
    "limit": 50,
    "valuation_date": "2024-06-17"
  }
}
```

**Error envelope (all tools):**
```json
{
  "error": {
    "code": "LOAN_LOCATE_UNAVAILABLE",
    "message": "Requested 50000 shares of GME exceed available lendable quantity 60000; Reg SHO locate cannot be satisfied.",
    "request_id": "req_9f8e7d",
    "loan_id": null,
    "status": 422
  }
}
```

**`check_compliance` violation row:**
```json
{
  "violations": [
    {
      "rule": "GMSLA-2010 Margin",
      "loan_id": "slo_9x8y7z",
      "severity": "SEVERE",
      "finding": "MarginCall mcl_002 outstanding 24h+ after issue; loan is UNDER_COLLATERALIZED",
      "consequence": "Borrower default event; desk may close loan and buy in collateral"
    }
  ],
  "as_of_date": "2024-06-17"
}
```