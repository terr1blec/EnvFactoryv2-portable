# 1. Direction

Build a **YNAB (You Need A Budget) API environment** — the first environment in the catalogue — filling the personal-finance/budgeting gap. The user guidance (Kyoto trip budget against student-loan payments with savings-target tracking) maps directly onto YNAB's authentic data model: a *plan* (the "spreadsheet workspace": a grid of categories × months), *accounts* (checking/savings/student-loan liability), *category groups* ("Kyoto Trip", "Loan Payments", "Savings"), *categories* with **targets** (`goal_target`, `goal_target_date`, `goal_type`), *transactions*, *scheduled transactions* (recurring loan payment), and *money movements* (category-to-category reallocation). Everything below reproduces the real YNAB API v1 (`https://api.ynab.com/v1`) as documented on api.ynab.com and in the official `ynab-sdk-python` model/API docs.

# 2. Overview

YNAB is a REST, JSON, HTTPS-secured API. The plan is the top-level container: accounts, category groups, categories, payees, transactions, scheduled transactions, months, and money movements all belong to a plan. All responses are wrapped in `data`, all errors in `error`. Monetary amounts use **milliunits** (1,000 milliunits = 1 currency unit); since v1.82.0 every amount also has `..._formatted` (e.g. `"$1,234.56"`) and `..._currency` (decimal float) twins. Reads are mostly GETs; writes are POST/PATCH/PUT/DELETE on the resources above. The workspace is the *monthly grid*: each **Category** carries `budgeted` (Assigned), `activity`, and `balance` (Available) for a given month, and each **Month** aggregates `income`, `budgeted`, `activity`, and `to_be_budgeted` (Ready to Assign). **Targets** are stored on the category itself (`goal_type`, `goal_target`, `goal_target_date`, `goal_percentage_complete`, `goal_under_funded`, `goal_overall_left`, …) and are created/updated through the same `create_category`/`update_category` calls — this is the savings-target tracking primitive. Recurring obligations (the student-loan payment) are modeled as **scheduled transactions** with a `frequency` and `date_next`.

Sources: https://api.ynab.com/ (API overview, response format, errors, rate limits), https://api.ynab.com/v1 (endpoint list), https://github.com/ynab/ynab-sdk-python/tree/main/docs (authoritative OpenAPI-generated models and endpoint docs).

# 3. Entities

Only entities required by the core use cases. Field lists are the authentic fields from the OpenAPI spec (via `ynab-sdk-python/docs/*.md`); all amounts are `int` milliunits unless noted.

### Plan (a.k.a. Budget)
Top-level container; one plan = one "spreadsheet workspace".
- `id` (uuid) — plan id. Aliases `last-used` and `default` accepted in path params (OAuth default-plan selection).
- `name` (str)
- `last_modified_on` (datetime, optional) — last change from any client.
- `first_month` (date, optional) — earliest plan month; `last_month` (date, optional) — latest plan month.
- `date_format` (object, optional) — `{ "format": str }` (e.g. `"MM/DD/YYYY"`).
- `currency_format` (object, optional) — see Reference Data.
- Plan detail additionally embeds arrays: `accounts` (AccountBase), `payees` (Payee), `payee_locations`, `category_groups` (CategoryGroup), `categories` (CategoryBase), `months` (MonthDetailBase), `transactions`, `subtransactions`, `scheduled_transactions`, `scheduled_subtransactions`.

Sources: https://raw.githubusercontent.com/ynab/ynab-sdk-python/main/docs/PlanDetail.md, https://raw.githubusercontent.com/ynab/ynab-sdk-python/main/docs/PlanSummary.md.

### Account
Cash/bank/credit/debt position, tracked per plan.
- `id` (uuid), `name` (str), `type` (AccountType enum, 13 values incl. `studentLoan` — see Reference Data)
- `on_budget` (bool) — whether the account participates in the budget (tracking/liability accounts are off-budget).
- `closed` (bool), `note` (str, optional)
- `balance`, `cleared_balance`, `uncleared_balance` (int milliunits) + `..._formatted`/`..._currency` twins
- `transfer_payee_id` (uuid) — the payee to use to transfer money **to** this account.
- `direct_import_linked` (bool, optional), `direct_import_in_error` (bool, optional), `last_reconciled_at` (datetime, optional)
- `debt_interest_rates`, `debt_minimum_payments`, `debt_escrow_amounts` (dict, optional) — used for debt/loan accounts.
- `deleted` (bool) — deleted entities only returned in delta requests.

**SaveAccount** (create input): `name` (str, required), `type` (SaveAccountType enum — only `checking`, `savings`, `cash`, `creditCard`, `otherAsset`, `otherLiability`; `studentLoan` is read-only from linked/legacy accounts), `balance` (int milliunits).

Sources: https://raw.githubusercontent.com/ynab/ynab-sdk-python/main/docs/Account.md, https://raw.githubusercontent.com/ynab/ynab-sdk-python/main/docs/SaveAccount.md, https://raw.githubusercontent.com/ynab/ynab-sdk-python/main/docs/AccountType.md, https://raw.githubusercontent.com/ynab/ynab-sdk-python/main/docs/SaveAccountType.md.

### CategoryGroup
Column headers in the budget grid (e.g., "Kyoto Trip").
- `id` (uuid), `name` (str), `hidden` (bool), `internal` (bool), `deleted` (bool)
- Create input **SaveCategoryGroup**: `name` (str, required, max 50 chars).

Sources: https://raw.githubusercontent.com/ynab/ynab-sdk-python/main/docs/CategoryGroup.md, https://raw.githubusercontent.com/ynab/ynab-sdk-python/main/docs/SaveCategoryGroup.md.

### Category
A row in the budget grid; carries the savings target.
- `id` (uuid), `category_group_id` (uuid), `category_group_name` (str, optional), `name` (str), `hidden` (bool), `internal` (bool)
- `note` (str, optional), `original_category_group_id` (uuid, deprecated, always null)
- **Month amounts** (per current month in list endpoints): `budgeted` (Assigned), `activity`, `balance` (Available) + formatted/currency twins.
- **Target fields**: `goal_type` (str, optional; `TB`=Target Category Balance, `TBD`=Target Category Balance by Date, `MF`=Monthly Funding, `NEED`=Plan Your Spending), `goal_needs_whole_amount` (bool, optional; NEED rollover: true=Set Aside, false=Refill), `goal_day` (int, optional), `goal_cadence` (int, optional; 0-14), `goal_cadence_frequency` (int, optional), `goal_creation_month` (date, optional), `goal_target` (int milliunits, optional), `goal_target_month` (date, deprecated), `goal_target_date` (date, optional), `goal_percentage_complete` (int, optional), `goal_months_to_budget` (int, optional), `goal_under_funded` (int, optional), `goal_overall_funded` (int, optional), `goal_overall_left` (int, optional), `goal_snoozed_at` (datetime, optional) — all with formatted/currency twins where monetary.
- `deleted` (bool)

**SaveCategory** (create/update input): `name` (str, optional), `note` (str, optional), `category_group_id` (uuid, optional; internal groups not allowed), `goal_target` (int, optional; if set and no target exists, **creates a monthly goal** — defaulting to `NEED`, or `MF` for Credit Card Payment categories; passing `null` removes any existing target), `goal_target_date` (date, optional), `goal_needs_whole_amount` (bool, optional; NEED only), `goal_frequency` (str, optional; configures a recurring `NEED` target; requires `goal_target`; cannot combine with `goal_target_date`; not supported for Credit Card Payment categories).

Sources: https://raw.githubusercontent.com/ynab/ynab-sdk-python/main/docs/Category.md, https://raw.githubusercontent.com/ynab/ynab-sdk-python/main/docs/SaveCategory.md.

### Payee
Counterparty on transactions (airline, ryokan, tea school, lender…).
- `id` (uuid), `name` (str), `transfer_account_id` (str, optional — set only for transfer payees, pointing at the destination account), `deleted` (bool)
- Create input **PostPayee**: `name` (str).

Sources: https://raw.githubusercontent.com/ynab/ynab-sdk-python/main/docs/Payee.md, https://raw.githubusercontent.com/ynab/ynab-sdk-python/main/docs/PostPayee.md.

### Transaction
A movement of money in/out of an account, categorized to a category. Two shapes:
- **NewTransaction** (create/update input): `account_id` (uuid, optional), `date` (ISO date; **future dates not permitted** — use scheduled transactions), `amount` (int milliunits; inflows positive, outflows negative), `payee_id` (uuid, optional; use the destination account's `transfer_payee_id` to make a transfer), `payee_name` (str, optional; resolves or creates a payee when `payee_id` is null), `category_id` (uuid, optional; `null` + `subtransactions` array = split transaction; Credit Card Payment categories ignored), `memo` (str, optional), `cleared` (enum: `cleared`/`uncleared`/`reconciled`), `approved` (bool, default false), `flag_color` (enum, optional), `subtransactions` (list of SaveSubTransaction: `amount`, `payee_id`?, `payee_name`?, `category_id`?, `memo`?), `import_id` (str, optional; format `YNAB:[milliunit_amount]:[iso_date]:[occurrence]`; enables matching/duplicate detection).
- **HybridTransaction** (read shape; also covers subtransactions): adds `id`, `transfer_account_id`, `transfer_transaction_id`, `matched_transaction_id`, `import_payee_name`, `import_payee_name_original`, `debt_transaction_type`, `deleted`, `type` (`transaction`|`subtransaction`), `parent_transaction_id`, `account_name`, `payee_name`, `category_name` (=`'Split'` for splits), plus `amount_formatted`/`amount_currency`.

Sources: https://raw.githubusercontent.com/ynab/ynab-sdk-python/main/docs/NewTransaction.md, https://raw.githubusercontent.com/ynab/ynab-sdk-python/main/docs/HybridTransaction.md, https://raw.githubusercontent.com/ynab/ynab-sdk-python/main/docs/SaveSubTransaction.md.

### ScheduledTransaction
A future-dated, recurring transaction (e.g., monthly student-loan payment, monthly transfer into the trip savings account).
- `id`, `date_first` (date), `date_next` (date), `frequency` (enum — see Reference Data), `amount` (int milliunits), `memo`?, `flag_color`?, `flag_name`?, `account_id`, `payee_id`?, `category_id`?, `subtransactions` (list), plus `account_name`, `payee_name`, `category_name`, `amount_formatted`, `amount_currency`.

Source: https://raw.githubusercontent.com/ynab/ynab-sdk-python/main/docs/ScheduledTransactionSummary.md and the scheduled-transaction response example in the API docs (https://context7.com/websites/api_ynab/llms.txt).

### Month
One month of the budget grid.
- `month` (date, first of month), `note`?, `income` (int; total to "Inflow: Ready to Assign"), `budgeted` (int; total Assigned), `activity` (int; total transactions excluding Ready to Assign), `to_be_budgeted` (int; Ready to Assign available), `age_of_money` (int, optional), `deleted` (bool), plus formatted/currency twins.
- Month detail (`get_plan_month`) additionally returns `categories` (list of Category with amounts specific to that month).

Sources: https://raw.githubusercontent.com/ynab/ynab-sdk-python/main/docs/MonthDetail.md, https://raw.githubusercontent.com/ynab/ynab-sdk-python/main/docs/MonthSummary.md.

### MoneyMovement / MoneyMovementGroup
A logged reallocation of money between categories within a month (e.g., moving surplus Airfare funds to Lodging). Read-only in the API.
- MoneyMovement: `id`, `month`?, `moved_at` (datetime)?, `note`?, `money_movement_group_id`?, `performed_by_user_id`?, `from_category_id`?, `to_category_id`?, `amount` (int), `amount_formatted`?, `amount_currency`?.
- MoneyMovementGroup: `id`, `group_created_at` (datetime), `month`, `note`?, `performed_by_user_id`?.

Sources: https://raw.githubusercontent.com/ynab/ynab-sdk-python/main/docs/MoneyMovement.md, https://raw.githubusercontent.com/ynab/ynab-sdk-python/main/docs/MoneyMovementGroup.md, and the money-movement response examples in the API docs.

# 4. Tools

28 tools, each a faithful reproduction of a real YNAB v1 endpoint. Base URL `https://api.ynab.com/v1`; auth `Authorization: Bearer <token>`; all responses wrapped per §7. `plan_id` on every scoped endpoint also accepts `"last-used"` and `"default"`. Tools are grouped by core use case.

**A. Discover the workspace**
1. `get_plans` — GET `/plans`. Lists plans (id, name, last_modified_on, first_month, last_month). Params: `include_accounts` (bool, optional). 200 | 404.
2. `get_plan` — GET `/plans/{plan_id}`. Full plan export (all nested entity arrays). Params: `plan_id`, `last_knowledge_of_server` (int, optional, delta). 200 | 404.
3. `get_plan_settings` — GET `/plans/{plan_id}/settings`. Returns `settings.date_format` and `settings.currency_format` (for formatting milliunits in USD). Params: `plan_id`. 200 | 404.
4. `get_plan_months` — GET `/plans/{plan_id}/months`. All month summaries; verifies income/activity/to_be_budgeted over time. Params: `plan_id`, `last_knowledge_of_server`?. 200 | 404.

**B. Manage accounts (bank/savings/loan accounts)**
5. `get_accounts` — GET `/plans/{plan_id}/accounts`. Params: `plan_id`, `last_knowledge_of_server`?. 200 | 404.
6. `create_account` — POST `/plans/{plan_id}/accounts`. Body `{ "account": { "name", "type", "balance" } }` (SaveAccount). 201 | 400.
   *(Peripheral excluded: `GET /accounts/{account_id}` thin getter — covered by `get_accounts`.)*

**C. Structure the budget (groups, categories, targets)**
7. `get_categories` — GET `/plans/{plan_id}/categories`. Categories grouped by group; amounts for the **current** month. Params: `plan_id`, `last_knowledge_of_server`?. 200 | 404.
8. `get_category` — GET `/plans/{plan_id}/categories/{category_id}`. Single category (current month) incl. target fields. 200 | 404.
9. `get_month_category` — GET `/plans/{plan_id}/months/{month}/categories/{category_id}`. Category amounts for a specific month (e.g., the trip month). Params: `month` (`YYYY-MM-01` or `"current"`). 200 | 404.
10. `create_category_group` — POST `/plans/{plan_id}/category_groups`. Body `{ "category_group": { "name" } }`. 201 | 400.
11. `create_category` — POST `/plans/{plan_id}/categories`. Body `{ "category": SaveCategory }` — creates category, optionally with a target (`goal_target`, `goal_target_date`, `goal_frequency`). 201 | 400.
12. `update_category` — PATCH `/plans/{plan_id}/categories/{category_id}`. Body `{ "category": SaveCategory }` — **the savings-target control**: set/change `goal_target`, `goal_target_date`, `goal_needs_whole_amount`, `goal_frequency`, or pass `goal_target: null` to remove a target. 200 | 400.
13. `update_month_category` — PATCH `/plans/{plan_id}/months/{month}/categories/{category_id}`. Body `{ "month_category": { "budgeted": int } }` — the Assigned (budgeted) amount for a month; **only `budgeted` is honored**, other fields ignored. 200 | 400.
   *(Peripheral excluded: `PATCH /category_groups/{id}` rename, `GET /months/{month}/categories` list — covered by `get_categories`/`get_month_category`.)*

**D. Payees**
14. `get_payees` — GET `/plans/{plan_id}/payees`. Params: `plan_id`, `last_knowledge_of_server`?. 200 | 404.
15. `create_payee` — POST `/plans/{plan_id}/payees`. Body `{ "payee": { "name" } }` (PostPayee). 201 | 400.
   *(Peripheral excluded: `GET/PATCH /payees/{id}` thin getter/rename — renaming is also achievable via `payee_name` on transaction save.)*

**E. Track spending (transactions)**
16. `get_transactions` — GET `/plans/{plan_id}/transactions`. Params: `since_date`? (defaults to one year ago), `until_date`?, `type`? (`"uncategorized"` | `"unapproved"`), `last_knowledge_of_server`?. Excludes pending. 200 | 400 | 404.
17. `get_transactions_by_account` — GET `/plans/{plan_id}/accounts/{account_id}/transactions`. Same params; verifies a specific account's activity. 200 | 404.
18. `get_transactions_by_category` — GET `/plans/{plan_id}/categories/{category_id}/transactions`. Same params; returns HybridTransactions (includes split subtransactions). 200 | 404.
19. `get_transactions_by_month` — GET `/plans/{plan_id}/months/{month}/transactions`. Same params. 200 | 404.
20. `create_transaction` — POST `/plans/{plan_id}/transactions`. Body `{ "transaction": NewTransaction }` (single) **or** `{ "transactions": [NewTransaction, …] }` (bulk). Future dates rejected (400). Returns created id(s), `duplicate_import_ids`. 201 | 400 | 409 (same account + same `import_id` already exists).
21. `update_transaction` — PUT `/plans/{plan_id}/transactions/{transaction_id}`. Body `{ "transaction": ExistingTransaction }`. 200 | 400.
22. `delete_transaction` — DELETE `/plans/{plan_id}/transactions/{transaction_id}`. Recovery path for mis-entered transactions. 200 | 404.
   *(Peripheral excluded: `GET /transactions/{id}` thin getter, bulk `PATCH /transactions`, `GET /payees/{id}/transactions`, `POST /transactions/import` — import needs linked bank accounts.)*

**F. Model recurring obligations (student-loan payment, monthly saving)**
23. `get_scheduled_transactions` — GET `/plans/{plan_id}/scheduled_transactions`. Params: `plan_id`, `last_knowledge_of_server`?. 200 | 404.
24. `create_scheduled_transaction` — POST `/plans/{plan_id}/scheduled_transactions`. Body `{ "scheduled_transaction": { date_first, frequency, amount, account_id, payee_id?, category_id?, subtransactions? } }`. 201 | 400.
25. `update_scheduled_transaction` — PUT `/plans/{plan_id}/scheduled_transactions/{scheduled_transaction_id}`. 200 | 400.
26. `delete_scheduled_transaction` — DELETE `/plans/{plan_id}/scheduled_transactions/{scheduled_transaction_id}`. 200 | 404.
   *(Peripheral excluded: `GET /scheduled_transactions/{id}` thin getter.)*

**G. Verify effects (month & reallocation)**
27. `get_plan_month` — GET `/plans/{plan_id}/months/{month}`. Month detail with per-month `categories` (budgeted/activity/balance per category) — the core verification view for the trip month. Params: `plan_id`, `month`. 200 | 404.
28. `get_money_movements` — GET `/plans/{plan_id}/money_movements`. Category-to-category reallocation log (read-only); verifies reallocation history. 200 | 404.
   *(Peripheral excluded: `GET /money_movement_groups`, `GET /months/{month}/money_movements(_groups)` — redundant variants; `GET /user` — auth bootstrap only.)*

# 5. State & Rules

- **Milliunits**: all monetary ints are milliunits (1,000 = $1.00); `..._formatted`/`..._currency` twins are returned alongside (v1.82.0+). Dates are ISO 8601 full-date; timestamps UTC (https://api.ynab.com/#data-formats).
- **Response wrapper**: success `{ "data": { <resource>: … } }`; empty fields serialized as `null`, never omitted; list endpoints on delta-capable resources also return `server_knowledge` (https://api.ynab.com/#response-format).
- **Delta requests**: `get_plan`, `get_accounts`, `get_categories`, `get_plan_months`, `get_payees`, `get_scheduled_transactions`, `get_transactions` accept `last_knowledge_of_server`; only changed entities returned; **deleted entities appear only in delta responses**.
- **Rate limiting**: 200 requests/hour per access token, rolling window; excess → `429 too_many_requests` (https://api.ynab.com/#rate-limiting).
- **Category math per month**: `balance` (Available) = prior Available + `budgeted` (Assigned) + `activity` (transactions in month). `budgeted` is only writable via `update_month_category`; `activity`/`balance` are derived from transactions — never directly settable.
- **Month aggregation**: month `income` = transactions categorized to "Inflow: Ready to Assign"; `activity` excludes those; `to_be_budgeted` = Ready to Assign available. Overspending drives Available negative; targets report `goal_under_funded`/`goal_overall_left`.
- **Transactions**:
  - Future dates are **not** permitted on `create_transaction` (400) — use scheduled transactions.
  - Transfers between accounts are transactions whose `payee_id` equals the destination account's `transfer_payee_id`; a transfer creates a paired transaction on the other side (`transfer_transaction_id`).
  - Splits: `category_id: null` + `subtransactions` (amounts must sum to parent `amount`); split parent `category_name` = "Split".
  - Credit Card Payment categories are ignored if supplied.
  - `import_id` format `YNAB:[milliunit_amount]:[iso_date]:[occurrence]`; duplicate (account, import_id) → `409 conflict`.
  - List endpoints exclude pending transactions; `payee_name` on save resolves a matching payee or creates a new payee.
- **Targets**: setting `goal_target` on a category without a target **creates** a target (default `NEED`, or `MF` for Credit Card Payment); `goal_target: null` **removes** it; `goal_frequency` requires `goal_target` and excludes `goal_target_date`; `goal_needs_whole_amount` only valid for `NEED` (Set Aside vs Refill). Target completion is computed: `goal_percentage_complete`, `goal_under_funded`, `goal_overall_funded`, `goal_overall_left` (https://raw.githubusercontent.com/ynab/ynab-sdk-python/main/docs/Category.md).
- **Accounts**: only `SaveAccountType` values (checking/savings/cash/creditCard/otherAsset/otherLiability) can be created via API; `studentLoan` accounts exist in plan data but are not API-creatable — seed them in the environment. `on_budget` balances roll into Ready to Assign; off-budget loan accounts track debt (negative balance).
- **Scheduled transactions**: `date_first` is the first occurrence; `date_next` advances per `frequency`; deleting removes the future series.
- **Errors** (id, name, detail in `error`): 400 `bad_request`; 401 `not_authorized`; 403.1 `subscription_lapsed`, 403.2 `trial_expired`, 403.3 `unauthorized_scope` (read-only token used on a write), 403.4 `data_limit_reached`; 404.1 `not_found`, 404.2 `resource_not_found`; 409 `conflict`; 429 `too_many_requests`; 500 `internal_server_error`; 503 `service_unavailable` (https://api.ynab.com/#errors).
- **Temporal rule**: categories' default amounts are for the *current plan month (UTC)*; to reason about the trip month (e.g., 2026-11), always call `get_plan_month`/`get_month_category` with an explicit month.

# 6. Reference Data

**AccountType** (13) — https://raw.githubusercontent.com/ynab/ynab-sdk-python/main/docs/AccountType.md: `checking`, `savings`, `cash`, `creditCard`, `lineOfCredit`, `otherAsset`, `otherLiability`, `mortgage`, `autoLoan`, `studentLoan`, `personalLoan`, `medicalDebt`, `otherDebt`.
**SaveAccountType** (6) — `checking`, `savings`, `cash`, `creditCard`, `otherAsset`, `otherLiability`.
**goal_type** (4) — https://raw.githubusercontent.com/ynab/ynab-sdk-python/main/docs/Category.md: `TB` Target Category Balance, `TBD` Target Category Balance by Date, `MF` Monthly Funding, `NEED` Plan Your Spending.
**ScheduledTransaction frequency** — https://context7.com/websites/api_ynab/llms.txt (scheduled transaction response example): `never`, `daily`, `weekly`, `everyOtherWeek`, `twiceAMonth`, `every4Weeks`, `monthly`, `everyOtherMonth`, `every3Months`, `every4Months`, `twiceAYear`, `yearly`, `everyOtherYear`, `every3Years`.
**TransactionClearedStatus** (3): `cleared`, `uncleared`, `reconciled`. **TransactionFlagColor** (6): `red`, `orange`, `yellow`, `green`, `blue`, `purple`. (SDK enums `TransactionClearedStatus.md`, `TransactionFlagColor.md`.)

**Seeded plan — "Kyoto 2026"** (env-specific realistic data for the scenario; amounts in milliunits):
- CurrencyFormat (USD): `{ "iso_code": "USD", "example_format": "$1,234.56", "decimal_digits": 2, "decimal_separator": ".", "symbol_first": true, "group_separator": ",", "currency_symbol": "$", "display_symbol": true }` (https://raw.githubusercontent.com/ynab/ynab-sdk-python/main/docs/CurrencyFormat.md); DateFormat `MM/DD/YYYY`.
- Accounts: `Everyday Checking` (checking, on_budget, balance 3,200,000), `Kyoto Trip Savings` (savings, on_budget, 900,000), `Student Loan — Navient` (studentLoan, off-budget, balance −24,500,000).
- Category groups: `Kyoto Trip`, `Loan Payments`, `Savings Targets`, plus YNAB defaults `Immediate Obligations`, `True Expenses`, `Quality of Life Goals`, `Just for Fun`.
- Categories & targets (goal_target milliunits):
  - `Airfare` (Kyoto Trip) — goal_type `TBD`, goal_target 1,500,000, goal_target_date 2026-09-01 *(models the $600–$1,500 range; agent may lower target)*
  - `Tea Ceremony` (Kyoto Trip) — goal_type `TBD`, goal_target 50,000, goal_target_date 2026-10-01 *(~$50)*
  - `Lodging — Ryokan & Hotel` (Kyoto Trip) — goal_type `TBD`, goal_target 1,800,000, goal_target_date 2026-10-01
  - `Food & Dining` (Kyoto Trip) — goal_type `NEED`, goal_target 600,000, goal_frequency `monthly` *(trip months only)*
  - `Daily Transport & Tickets` (Kyoto Trip) — goal_type `NEED`, goal_target 150,000
  - `Shopping & Souvenirs` (Kyoto Trip) — goal_type `TB`, goal_target 200,000
  - `Student Loan Payment` (Loan Payments) — goal_type `MF`, goal_target 320,000 (monthly, vs. income)
  - `Emergency Fund` (Savings Targets) — goal_type `TB`, goal_target 1,000,000, goal_percentage_complete ~42
  - `Trip Buffer` (Savings Targets) — goal_type `TB`, goal_target 300,000
- Scheduled transactions: `Student Loan Payment` −320,000 to `Everyday Checking`, frequency `monthly`, category `Student Loan Payment`; `Trip Savings Transfer` −200,000 to `Everyday Checking` → transfer payee of `Kyoto Trip Savings`, frequency `monthly`, category `Ready to Assign`.
- Payees (seed, 14): `United Airlines`, `ANA (All Nippon Airways)`, `Expedia`, `Ryokan Kinoe Kyoto`, `The Westin Miyako Kyoto`, `Urasenke Tea School`, `Ichiran Ramen`, `Nishiki Market`, `7-Eleven Japan`, `JR West`, `Kyoto City Bus`, `Navient (Student Loans)`, `Paycheck — Employer`, `Transfer: Kyoto Trip Savings`.

# 7. Response Examples

**GET /plans** — verbatim from https://api.ynab.com/ quick start:
```json
HTTP/1.1 200 OK
Content-Type: application/json; charset=utf-8
{
  "data": {
    "plans": [
      {
        "id": "6ee704d9-ee24-4c36-b1a6-cb8ccf6a216c",
        "name": "My Plan",
        "last_modified_on": "2017-12-01T12:40:37.867Z",
        "first_month": "2017-11-01",
        "last_month": "2017-11-01"
      }
    ]
  }
}
```

**GET /plans/{plan_id}/settings** — verbatim response example from the API docs (https://context7.com/websites/api_ynab/llms.txt):
```json
{
  "data": {
    "settings": {
      "date_format": { "format": "string" },
      "currency_format": {
        "iso_code": "string", "example_format": "string", "decimal_digits": 1,
        "decimal_separator": "string", "symbol_first": true, "group_separator": "string",
        "currency_symbol": "string", "display_symbol": true
      }
    }
  }
}
```

**POST /plans/{plan_id}/accounts** — verbatim request & 201 response example from the API docs:
```json
// Request
{ "account": { "name": "", "type": "checking", "balance": 1 } }
// 201 Response
{
  "data": {
    "account": {
      "id": "123e4567-e89b-12d3-a456-426614174000", "name": "string", "type": "checking",
      "on_budget": true, "closed": false, "note": null, "balance": 1,
      "cleared_balance": 1, "uncleared_balance": 1, "transfer_payee_id": null,
      "direct_import_linked": false, "direct_import_in_error": false,
      "last_reconciled_at": null, "debt_original_balance": null,
      "debt_interest_rates": null, "debt_minimum_payments": null,
      "debt_escrow_amounts": null, "deleted": false,
      "balance_formatted": "string", "balance_currency": 1,
      "cleared_balance_formatted": "string", "cleared_balance_currency": 1,
      "uncleared_balance_formatted": "string", "uncleared_balance_currency": 1
    }
  }
}
```

**GET /plans/{plan_id}/categories** — verbatim response example (grouped categories; goal fields added per Category schema; https://context7.com/websites/api_ynab/llms.txt):
```json
{
  "data": {
    "category_groups": [
      {
        "id": "123e4567-e89b-12d3-a456-426614174000", "name": "Kyoto Trip",
        "hidden": false, "internal": false, "deleted": false,
        "categories": [
          {
            "id": "123e4567-e89b-12d3-a456-426614174000",
            "category_group_id": "123e4567-e89b-12d3-a456-426614174000",
            "category_group_name": "Kyoto Trip", "name": "Airfare",
            "hidden": false, "internal": false, "original_category_group_id": null,
            "note": null, "budgeted": 400000, "activity": -1240000, "balance": 260000,
            "goal_type": "TBD", "goal_target": 1500000, "goal_target_date": "2026-09-01",
            "goal_creation_month": "2026-01-01", "goal_percentage_complete": 89,
            "goal_months_to_budget": 9, "goal_under_funded": 0,
            "goal_overall_funded": 1500000, "goal_overall_left": 0,
            "deleted": false,
            "budgeted_formatted": "$4,000.00", "budgeted_currency": 4000.0,
            "activity_formatted": "-$12,400.00", "activity_currency": -12400.0,
            "balance_formatted": "$2,600.00", "balance_currency": 2600.0,
            "goal_target_formatted": "$15,000.00", "goal_target_currency": 15000.0,
            "goal_under_funded_formatted": "$0.00", "goal_under_funded_currency": 0.0,
            "goal_overall_funded_formatted": "$15,000.00", "goal_overall_funded_currency": 15000.0,
            "goal_overall_left_formatted": "$0.00", "goal_overall_left_currency": 0.0
          }
        ]
      }
    ],
    "server_knowledge": 1
  }
}
```

**GET /plans/{plan_id}/months/{month}** — verbatim response example from the API docs:
```json
{
  "data": {
    "month": {
      "month": "2026-11-01", "note": null, "income": 3400000, "budgeted": 3220000,
      "activity": -1860000, "to_be_budgeted": 180000, "age_of_money": 87,
      "deleted": false,
      "income_formatted": "$34,000.00", "income_currency": 34000.0,
      "budgeted_formatted": "$32,200.00", "budgeted_currency": 32200.0,
      "activity_formatted": "-$18,600.00", "activity_currency": -18600.0,
      "to_be_budgeted_formatted": "$1,800.00", "to_be_budgeted_currency": 1800.0,
      "categories": [ "…per-month Category objects (see Category schema)…" ]
    }
  }
}
```

**GET /plans/{plan_id}/accounts/{account_id}/transactions** — verbatim response example from the API docs:
```json
{
  "data": {
    "transactions": [
      {
        "id": "string", "date": "2026-07-17", "amount": -1240000, "memo": null,
        "cleared": "cleared", "approved": true, "flag_color": "red", "flag_name": null,
        "account_id": "123e4567-e89b-12d3-a456-426614174000", "payee_id": null,
        "amount_formatted": "string", "amount_currency": -12400.0
      }
    ],
    "server_knowledge": 1
  }
}
```

**GET /plans/{plan_id}/scheduled_transactions/{scheduled_transaction_id}** — verbatim response example from the API docs:
```json
{
  "data": {
    "scheduled_transaction": {
      "id": "123e4567-e89b-12d3-a456-426614174000",
      "date_first": "2026-08-15", "date_next": "2026-08-15", "frequency": "monthly",
      "amount": -320000, "memo": null, "flag_color": "red", "flag_name": null,
      "account_id": "123e4567-e89b-12d3-a456-426614174000", "payee_id": null,
      "amount_formatted": "string", "amount_currency": -3200.0,
      "account_name": "string", "payee_name": null, "category_name": null,
      "subtransactions": []
    }
  }
}
```

**POST /plans/{plan_id}/transactions** — request shape derived from the NewTransaction schema (no verbatim example published; response shape per SaveTransactionsResponse → `data.transaction_ids`, `data.duplicate_import_ids`):
```json
// Request (single, split example)
{
  "transaction": {
    "account_id": "…checking id…", "date": "2026-09-01", "amount": -1240000,
    "payee_id": "…United Airlines id…", "category_id": null,
    "cleared": "cleared", "approved": true, "memo": "RT airfare SFO-KIX",
    "subtransactions": [
      { "amount": -620000, "category_id": "…Airfare id…" },
      { "amount": -620000, "category_id": "…Airfare id…", "memo": "return leg" }
    ]
  }
}
```

**Error response** — verbatim from https://api.ynab.com/#response-format:
```json
{ "error": { "id": "404.2", "name": "resource_not_found", "detail": "The specified resource was not found." } }
```

**Delta response** — verbatim from https://api.ynab.com/#deltas:
```json
{
  "data": {
    "server_knowledge": 101,
    "plan": {
      "id": "16da87a0-66c7-442f-8216-a3daf9cb82a8",
      "accounts": [
        { "id": "ea0c0ace-1a8c-4692-9e1d-0a21fe67f10a", "name": "Renamed Checking Account",
          "type": "checking", "on_budget": true, "closed": false, "note": null, "balance": 20000 }
      ]
    }
  }
}
```

**OAuth token response** — verbatim from https://api.ynab.com/#oauth:
```json
{ "access_token": "0cd3d1c4-1107-11e8-b642-0ed5f89f718b", "token_type": "bearer", "expires_in": 7200, "refresh_token": "13ae9632-1107-11e8-b642-0ed5f89f718b" }
```