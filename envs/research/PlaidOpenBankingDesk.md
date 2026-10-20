## 1. Direction

An operations desk for a single consumer fintech reproducing the **Plaid financial-data (open banking) API** object model. It fills a genuine gap in the finance domain: no existing environment models consumer-permissioned access to *external* bank accounts owned at *other* institutions. The nearest analogues (DepositAccountServicingCore, CorporateTreasuryPaymentsDesk, ReceivablesCollectionDesk) are institutions that own or bill their own accounts; this environment is the **account-aggregation platform** — the counterparty that connects a user's accounts at a third-party bank through a Link session, reads account/balance/transaction/identity/auth data, verifies account ownership via micro-deposits, and runs the Item lifecycle (product activation, refresh, re-authentication, consent expiry, unlink) against a Plaid-shaped dated-obligation inventory.

## 2. Overview

The desk belongs to one fintech ("Acme Financial"). Its core resource is the **Item** — a single bank connection belonging to a desk **User**, created when a Link session completes and a public token is exchanged for an access token. Each Item exposes **Accounts** (with balances), **Transactions** (delivered through a cursor-based incremental sync), **Auth** records (routing/account numbers plus micro-deposit account-ownership verification), and **Identity** records. **Institutions** (the banks) are reference data; bank-side events (new transactions posted, credentials expired, new accounts available, consent pending expiry) arrive through an inbound **WebhookEvent** feed and are processed to advance Item state. The dated-obligation inventory drives operational deadlines: Link-token expiry, micro-deposit verification windows, balance-refresh staleness, transaction-sync staleness, login-required re-authentication, and consent expiry. Everything completes within the environment's own state and clock; institutions and bank events are in-state records.

## 3. Entities

All fields are snake_case. Money is in USD float currency-units (Plaid convention); timestamps are ISO-8601 UTC.

**DeskProfile** — singleton seed holding fintech identity, product set, policy windows, and the clock. `desk_id`, `company_name` ("Acme Financial"), `base_products` (list), `link_token_expiration_minutes` (default 240, max 43200), `micro_deposit_verification_hours` (default 2), `micro_deposit_max_attempts` (default 3), `balance_staleness_hours` (default 24), `sync_staleness_days` (default 1), `login_required_reauth_days` (default 7), `consent_notice_days` (default 7), `consent_duration_days` (default 180), `webhook_base_url`, `today` (datetime), `business_day_calendar`, `update_type_default` ("background").

**User** — the fintech end-user whose external accounts are connected. `user_id` (uuid), `full_name`, `email`, `phone_number_masked`, `country_code`, `status` (active|inactive), `item_ids`, `created_at`, `updated_at`.

**LinkSession** — one Link session; expiry gates exchange. `link_session_id`, `link_token_id`, `link_token` (masked), `user_id`, `institution_id` (nullable), `products`, `country_codes`, `language`, `redirect_uri`, `webhook`, `status` (created|completed|expired|cancelled), `public_token` (on completion), `selected_account_ids`, `created_at`, `expiration` (datetime), `completed_at`.

**Item** — the connection to one institution; central state machine. `item_id`, `user_id`, `institution_id`, `access_token` (masked; rotated by `rotate_access_token`), `billed_products`, `available_products`, `update_type` ("background"|"user_present"), `webhook` (url), `error` (nullable `{error_type,error_code,error_message,status,display_message}`), `consent_expiration_time` (nullable datetime), `account_ids`, `status` (active|login_required|consent_expiring|removed), `created_at`, `updated_at`.

**Account** — an account at the connected institution, with balances and auth state. `account_id`, `item_id`, `user_id`, `institution_id`, `name`, `official_name`, `mask`, `type`, `subtype`, `iso_currency_code`, `unofficial_currency_code`, `balances` `{available,current,limit}`, `persistent_account_id`, `verification_status` (nullable), `ownership_verified` (bool), `created_at`, `updated_at`.

**AuthVerification** — the micro-deposit account-ownership verification of one account. `verification_id`, `item_id`, `account_id`, `status` (verification_pending|verification_expired|verified|verification_failed), `method` ("microdeposits"), `created_at`, `sent_at`, `expires_at`, `deposit_amounts` (two string amounts), `attempts_remaining` (default 3), `confirmation_payload_id`.

**Transaction** — one posted/authorized transaction, delivered and updated through cursor sync. `transaction_id`, `item_id`, `account_id`, `user_id`, `name`, `merchant_name`, `amount` (signed float), `iso_currency_code`, `unofficial_currency_code`, `category` (array), `category_id`, `personal_finance_category` `{primary,detailed,confidence_level}`, `date` (YYYY-MM-DD), `datetime`, `authorized_date`, `authorized_datetime`, `check_number`, `pending` (bool), `pending_transaction_id`, `transaction_code` (nullable), `transaction_type`, `location`, `payment_meta`, `account_owner` (nullable), `sync_state` (added|modified|removed), `synced_at`.

**IdentityRecord** — PII returned for an account. `identity_id`, `item_id`, `account_id`, `names[]`, `emails[]` `{data,primary,type}`, `phone_numbers[]` `{data,primary,type}`, `addresses[]` `{data:{street,city,region,postal_code,country}, primary}`, `dob`, `created_at`.

**WebhookEvent** — inbound Plaid/bank event that advances Item state. `event_id`, `webhook_type`, `webhook_code`, `item_id`, `event_body` (json), `received_at`, `status` (pending|acknowledged|processed), `processed_at`, `error_ref`.

**Deadline** — derived dated-obligation inventory (never stored). `deadline_id`, `kind`, `subject_type`, `subject_id`, `basis_at`, `due_at`, `days_remaining`, `status`, `consequence`, `source`.

**Institution** — reference bank offered in Link. `institution_id`, `name`, `url`, `country_codes[]`, `products[]`, `routing_numbers`, `oauth` (bool), `status` (withdrawn|live).

**ReferenceTable** — shipped controlled vocabularies. `table`, `entries`.

## 4. Tools

Each tool specifies its use case, parameters, behavior, returns, and errors. All errors use the Plaid error envelope (§7). Representative excluded source endpoints are named at the end.

**Discovery & config**
1. `get_desk_profile` — read config + `today`. params: none. Returns DeskProfile.
2. `get_reference_data` — vocab tables. params: `table`. Returns `{table, entries}`.
3. `list_institutions` — find a bank for Link. params: `country_codes`, `products`, `offset`, `count`. Returns `{institutions:[...], total_instances}`.
4. `get_institution` — single institution. params: `institution_id`. Returns Institution.
5. `list_users` — operator queue. params: `status`, `query`, `cursor`. Returns `{users:[...]}`.
6. `get_user` — user + item summary. params: `user_id`. Returns User with `items`.
7. `create_user` — onboard consumer. params: `full_name`, `email`, `phone_number_masked`, `country_code`. Returns User.

**Connect a bank (Link → Item)** — the platform's defining workflow
8. `create_link_token` — create a Link session. params: `user_id`, `client_name` (default "Acme Financial"), `products`, `language` ("en"), `country_codes`, `institution_id` (optional), `webhook` (optional), `redirect_uri`, `expiration_minutes` (default from DeskProfile). Returns `{link_token, expiration, link_session_id, request_id}`.
9. `simulate_link_completion` — simulate the user finishing Link: if no institution chosen at token creation, select one from the catalogue, "enter credentials" (simulated), choose accounts, submit. params: `link_session_id`, `accounts_selected` (list of {name, selected, type, subtype}), `outcome` ("success"|"credentials_error"|"timed_out"). On success sets status=completed, produces a one-time `public_token`; on credentials_error the session may be retried; on expiry returns EXPIRED_LINK_TOKEN. Returns `{public_token, link_session_id, status}`.
10. `exchange_public_token` — swap the public token for an access token and create the Item, activating its products. params: `public_token`. Returns `{access_token (masked), item_id, request_id}`. Errors: INVALID_PUBLIC_TOKEN, EXPIRED_PUBLIC_TOKEN, ITEM_LOGIN_REQUIRED.

**Item management**
11. `get_item` — read item detail including error and consent. params: `item_id`. Returns `{item:{...}, request_id}`.
12. `list_items` — items by user/status. params: `user_id`, `status`, `cursor`. Returns `{items:[...]}`.
13. `update_item_webhook` — set the item's webhook URL. params: `item_id`, `webhook`. Returns `{item:{webhook,...}, request_id}`.
14. `rotate_access_token` — invalidate the current access token and mint a new one. params: `item_id`. Returns `{new_access_token (masked), request_id}`. Errors: ITEM_NOT_FOUND.
15. `remove_item` — unlink (terminal). params: `item_id`. Returns `{request_id}`. Subsequent reads return ITEM_NOT_FOUND.
16. `reauthenticate_item` — complete a login-required re-auth through Link. params: `item_id`, `outcome` ("repaired"|"failed"|"still_login_required"). On "repaired" clears error, emits LOGIN_REPAIRED event, status→active; on "temporary_error" leaves login_required and ITS the reauth deadline. Returns `{item, repair_state, request_id}`.

**Account & balance reads**
17. `accounts_get` — accounts of an item with cached balances. params: `item_id`. Returns `{accounts:[...], item, request_id}`.
18. `get_balance` — balances of selected accounts; optional live force warns on staleness. params: `item_id`, `account_ids`, `live` (bool). Returns `{accounts:[...], item, request_id}`.
19. `refresh_balance` — request an async live balance refresh. params: `item_id`, `account_ids`. Returns `{request_id}`; completion (on clock advance) updates balances and emits a BALANCE `REFRESH_COMPLETE`/`REFRESH_ERROR` webhook. Errors: PRODUCT_NOT_READY.

**Auth / ownership verification**
20. `auth_get` — return account numbers (routing, account, optional wire_routing) for an item's accounts. params: `item_id`, `account_ids`. Returns `{accounts:[...], numbers:[...], item, request_id}`.
21. `initiate_auth_verification` — send two micro-deposits to an account to prove ownership; starts the verification clock. params: `item_id`, `account_id`. Returns `{verification:{...}, request_id}`.
22. `verify_micro_deposits` — confirm the two deposit amounts; limited attempts before expiry. params: `verification_id`, `amounts` (two decimal strings), `entity_account_id` (optional). Success sets `verification_status=verified`, `ownership_verified=true`; wrong amounts decrement `attempts_remaining`; expiry → `verification_expired` (re-invoke `initiate_auth_verification`). Returns `{verification, request_id}`.

**Identity**
23. `get_identity` — return identity PII for an item's accounts. params: `item_id`. Returns `{accounts:[...], identity:[{account_id, names, emails, phone_numbers, addresses}], item, request_id}`.

**Transactions pipeline**
24. `transactions_sync` — incremental cursor-based sync. params: `item_id`, `cursor` (optional; first call empty), `count` (default 100). Returns `{added:[...], modified:[...], removed:[{transaction_id, removed_date}], next_cursor, has_more, request_id}`. Cursor must be re-used non-descending; PRODUCT_NOT_READY until initial/historical data ready.
25. `list_webhook_events` — the inbound event feed. params: `status`, `webhook_type`, `webhook_code`, `item_id`. Returns `{events:[...]}`.
26. `process_webhook_event` — apply one inbound event and advance Item state: SYNC_UPDATES_AVAILABLE marks a sync due (drives a `transactions_sync_due` deadline); ITEM_LOGIN_REQUIRED sets status=login_required + error; ITEM_PENDING_EXPIRATION / PENDING_EXPIRATION sets consent_expiring; LOGIN_REPAIRED clears error; NEW_ACCOUNTS_AVAILABLE adds accounts. params: `event_id`. Returns `{event, resulting_item_status, request_id}`.

**Clock & audit**
27. `advance_desk_clock` — roll `today` forward to `target_datetime` and generate pending bank-side events for all items (new/updated transactions for background-update items, login-required triggers on credential foul-ups, consent expiry notices, async balance refresh completions). params: `target_datetime`. Returns `{new_today, events_generated:[...]}`.
28. `list_deadlines` — the dated obligation inventory against `today`. params: `kind`, `subject_id`, `horizon_days`, `status`. Returns `{deadlines:[...]}`.
29. `check_compliance` — sweep for overdue obligations and Item anomalies (expired link tokens unredeemed, micro-deposit verifications overdue, stale balances, stale syncs, login-required beyond reauth window, consent expired, removed items still queried). params: `horizon_days`. Returns `{violations, warnings, requests}`.

**Excluded source endpoints** (redundant/peripheral): `investments_holdings_get`, `investments_transactions_get`, `liabilities_get` (brokerage/liability products outside the commerce narrative — not in `base_products`); `asset_report/*` (document generation); `transfer/*`, `signal/*`, `partner/*` (money movement / risk scoring / partner sharing external to data reading); `transactions_enrich` (needs a remote rich-data store); `income_verification/*` (external payroll verification); `identity_match` (subsumed by `get_identity`); `item_public_token_create` (partner transfer); OAuth `application` endpoints (registration).

## 5. State & Rules

**Item lifecycle (Plaid).** `active` → (ITEM_LOGIN_REQUIRED event or a bank/watchdog failure) `login_required` → `reauthenticate_item(repaired)` → `active`; or (PENDING_EXPIRATION ≥ 7 days before `consent_expiration_time`) `consent_expiring` → re-auth/re-consent → `active`. `remove_item` → `removed` (terminal). A `login_required` item exposes `error {error_type:"ITEM_ERROR", error_code:"ITEM_LOGIN_REQUIRED", ...}` on `get_item` and fails `accounts_get`, `get_balance`, `auth_get`, `identity_get`, and `transactions_sync` until repaired. Re-auth that fails keeps `login_required` and resets the reauth deadline.

**Product activation (Plaid).** Products requested at link are billed on the item once the connected institution returns data; until then they appear only in `available_products`. Reads validate the product is billed (`PRODUCT_NOT_ENABLED` otherwise). `transactions_sync` returns `PRODUCT_NOT_READY` until INITIAL_UPDATE/HISTORICAL_UPDATE data is available.

**Link token rules (Plaid).** A link token is valid until `expiration` (default 240 min, cap 30 days) and usable once. `simulate_link_completion` after expiry raises `EXPIRED_LINK_TOKEN`; `exchange_public_token` consumes the `public_token` once.

**Cursor sync (Plaid).** `transactions_sync` reuses `next_cursor` non-descending; it returns `added`, `modified`, `removed`, plus `next_cursor` and `has_more`. When `has_more` is true the operator drains with the returned cursor. A `SYNC_UPDATES_AVAILABLE` webhook (with a `transaction_syncs` payload of `account_ids` and `deleted` flags) marks that item as having a sync due.

**Micro-deposit verification clock (Plaid Auth).** Two micro-deposits are posted to the account; the verification expires at `expires_at` (default `sent_at` + 2h); the user must enter the two amounts within `attempts_remaining` (default 3) tries before expiry. Success → `verification_status=verified`, `ownership_verified=true`; expiry → `verification_expired` and a fresh `initiate_auth_verification` is required.

**Consent expiry (Plaid consent-based OAuth).** `consent_expiration_time` defaults to item creation + `consent_duration_days` (180). A PENDING_EXPIRATION webhook fires `consent_notice_days` (7) before; the item must be re-consented before expiry or access lapses (status `consent_expiring`, then `login_required`).

**Refresh semantics (Plaid).** `get_balance` returns cached balances; `refresh_balance` is async, returns a `request_id`, and on completion (via `advance_desk_clock`) updates balances and emits a BALANCE-type webhook (`REFRESH_COMPLETE` / `REFRESH_ERROR`). Balances older than `balance_staleness_hours` produce a `balance_refresh_due` deadline.

**Derived deadlines** (computed on demand against DeskProfile.today): `link_token_expiry` (session.expiration); `micro_deposit_verification` (verification.expires_at); `balance_refresh_due` (last refresh vs balance_staleness_hours); `transactions_sync_due` (last SYNC_UPDATES_AVAILABLE older than sync_staleness_days); `login_required_reauth` (login_required_set_at + login_required_reauth_days); `consent_expiry` (consent_expiration_time) and `consent_notice` (consent_expiration_time − consent_notice_days). All are recomputed, never stored.

## 6. Reference Data

**institutions** (~12): ins_109508 "Plaid Checking" [US] (oauth=false) products [auth,balance,transactions,identity]; ins_109509 "Plaid Savings" [US] (auth,balance,transactions); ins_109510 "Plaid Credit Card" [US] (balance,transactions); ins_109511 "Plaid CD" [US] (balance,transactions); ins_128983 "First Platypus Bank" [US] (oauth=true) (auth,balance,transactions); ins_128988 "Tangerine" [CA] (balance,transactions,identity); ins_10 "Wells Fargo" [US] (oauth=true) (auth,balance,transactions,identity); ins_13 "U.S. Bank" [US] (oauth=true) (auth,balance,transactions,identity); ins_16 "JPMorgan Chase" [US] (auth,balance,transactions,identity); ins_56 "Ally Bank" [US] (balance,transactions); ins_117258 "TSB Bank" [GB] (balance,transactions); ins_117262 "Barclays" [GB] (oauth=true) (balance,transactions).

**products** (10): auth, balance, transactions, identity, investments, liabilities, income_verification, asset_report, transfer, signal.

**account_types** (6): depository, loan, investment, credit, brokerage, other. **account_subtypes** (14): checking, savings, credit_card, money_market, cd, student, prepaid, paypal, line_of_credit, auto, home_equity, mortgage, brokerage, 401k.

**transaction_type** (4): place, digital, special, transfer. **transaction_code** (11 + null): adjust, atm, bank charge, bill payment, cash, cashback, fee, interest, overdraft, purchase, payment, transfer.

**transaction_category** (top-level, ~14): Automotive; Banks; Community; Food and Drink; Healthcare; Interest; Payment; Recreation; Service; Shops; Tax; Transfer; Travel; Utilities.

**personal_finance_category** (sample ~12): TRANSPORTATION:general_transportation; TRANSPORTATION:taxi; FOOD_AND_DRINK:restaurant; FOOD_AND_DRINK:coffee_shop; ENTERTAINMENT:video_games; TRAVEL:flights; SERVICES:general_services; BILLS_AND_UTILITIES:phone; RENT_AND_UTILITIES:rent; RENT_AND_UTILITIES:utilities; LOAN_PAYMENTS:loan_payments; GENERAL_MERCHANDISE:pet_supplies; INCOME:paycheck; INCOME:interest_income.

**webhook_types** (10): TRANSACTIONS, ITEM, BALANCE, AUTH, IDENTITY, LIABILITIES, ASSETS, TRANSFER, SIGNAL, INVESTMENTS_TRANSACTIONS. **webhook_codes** (11): SYNC_UPDATES_AVAILABLE, INITIAL_UPDATE, HISTORICAL_UPDATE, ITEM_LOGIN_REQUIRED, ITEM_ERROR, ITEM_PENDING_EXPIRATION, PENDING_EXPIRATION, LOGIN_REPAIRED, NEW_ACCOUNTS_AVAILABLE, REFRESH_COMPLETE, REFRESH_ERROR.

**error_types** (7): INVALID_INPUT, INVALID_REQUEST, INVALID_RESULT, ITEM_ERROR, RATE_LIMIT_EXCEEDED, API_ERROR, PLAID_ERROR. **error_codes** (12): INVALID_ACCESS_TOKEN, EXPIRED_ACCESS_TOKEN, ITEM_LOGIN_REQUIRED, ITEM_NOT_FOUND, PRODUCT_NOT_READY, ITEM_PRODUCT_NOT_ENABLED, INVALID_PUBLIC_TOKEN, EXPIRED_PUBLIC_TOKEN, INVALID_LINK_TOKEN, EXPIRED_LINK_TOKEN, ITEM_USER_CREDENTIALS_NEEDED, ACCOUNTS_LIMIT_REACHED.

**verification_status** (~10): pending_automatic_verification, pending_manual_verification, manually_verified, automatic_verified, verification_expired, verification_failed, database_match, database_insufficient_information, pending_verification, verified.

**countries** (12): US, CA, GB, FR, ES, IE, NL, DE, PT, BE, AT, DK, SE, NO, FI, IT.

## 7. Response Examples

All bodies follow the Plaid REST conventions (`request_id` on every response; `item.today`-derived times are ISO-8601 UTC in the desk clock).

**create_link_token success**
```json
{
  "expiration": "2026-06-25T00:00:00Z",
  "link_token": "link-sandbox-8c49c185-381a-4e9f-b81e-8855e1adef93",
  "link_session_id": "lnk_sess_9f2e31c0",
  "request_id": "c09e5S"
}
```

**simulate_link_completion success (produces the one-time public token)**
```json
{
  "link_session_id": "lnk_sess_9f2e31c0",
  "public_token": "public-sandbox-9f2e31c0-91b1-40ba-95ec-00c8ef42c7d9",
  "status": "completed"
}
```

**exchange_public_token success (creates the Item)**
```json
{
  "access_token": "access-sandbox-b00d5f3f-9f3a-4f1e-8ac1-7b96d0c3e8e2",
  "item_id": "DwglXrl38lcEPfkQn5ZDlDhxWmrzVK3qnlvzZ",
  "request_id": "45QSn"
}
```

**get_item success**
```json
{
  "item": {
    "available_products": ["balance", "identity", "transactions"],
    "billed_products": ["auth", "transactions"],
    "consent_expiration_time": "2026-12-24T00:00:00Z",
    "created_at": "2026-06-25T00:00:00Z",
    "error": null,
    "institution_id": "ins_109508",
    "item_id": "DwglXrl38lcEPfkQn5ZDlDhxWmrzVK3qnlvzZ",
    "update_type": "background",
    "webhook": "https://acme.example.com/plaid/hooks"
  },
  "request_id": "45QSn"
}
```

**accounts_get success (list envelope)**
```json
{
  "accounts": [
    {
      "account_id": "BxBXxLj1m4HMXBm9WZZmCWVbPjX16EHwv99vp",
      "balances": {
        "available": 231.12,
        "current": 231.12,
        "iso_currency_code": "USD",
        "limit": null,
        "unofficial_currency_code": null
      },
      "mask": "0000",
      "name": "Plaid Checking",
      "official_name": "Plaid Gold Standard 0% Interest Checking",
      "subtype": "checking",
      "type": "depository"
    }
  ],
  "item": {
    "available_products": ["balance", "identity", "transactions"],
    "billed_products": ["transactions"],
    "consent_expiration_time": "2026-12-24T00:00:00Z",
    "created_at": "2026-06-25T00:00:00Z",
    "error": null,
    "institution_id": "ins_109508",
    "item_id": "DwglXrl38lcEPfkQn5ZDlDhxWmrzVK3qnlvzZ",
    "update_type": "background",
    "webhook": "https://acme.example.com/plaid/hooks"
  },
  "request_id": "hV6lp"
}
```

**transactions_sync success (cursor pagination envelope)**
```json
{
  "added": [
    {
      "account_id": "BxBXxLj1m4HMXBm9WZZmCWVbPjX16EHwv99vp",
      "account_owner": null,
      "amount": 2307.21,
      "authorized_date": "2026-06-24",
      "authorized_datetime": null,
      "category": ["Shops", "Computers and Electronics"],
      "category_id": "19013000",
      "check_number": null,
      "date": "2026-06-25",
      "datetime": null,
      "iso_currency_code": "USD",
      "location": {"address": null, "city": null, "country": null, "lat": null, "lon": null, "postal_code": null, "region": null, "store_number": null},
      "merchant_name": "Uber",
      "name": "Uber",
      "payment_meta": {"by_order_of": null, "payee": null, "payer": null, "payment_method": null, "payment_processor": null, "ppd_id": null, "reason": null, "reference_number": null},
      "pending": false,
      "pending_transaction_id": null,
      "personal_finance_category": {"confidence_level": "HIGH", "detailed": "GENERAL_MERCHANDISE:ELECTRONICS", "primary": "GENERAL_MERCHANDISE"},
      "transaction_code": null,
      "transaction_id": "lPNjeW1nR6CDn5okmGQ6hEpMo4lLNoSrzqDZV",
      "transaction_type": "special",
      "unofficial_currency_code": null
    }
  ],
  "modified": [],
  "removed": [],
  "next_cursor": "CgP3eYWE7vOVs5vV1Bf6XO3YUxZVUXk5LzbcYUsAPQxveGpxAWtGUEZTVEJZ1TEEEVdNXEIOMDFFenFtd0rahQ",
  "has_more": false,
  "request_id": "45QSn"
}
```

**auth_get success (ownership numbers)**
```json
{
  "accounts": [
    {
      "account_id": "BxBXxLj1m4HMXBm9WZZmCWVbPjX16EHwv99vp",
      "balances": {"available": 231.12, "current": 231.12, "iso_currency_code": "USD", "limit": null, "unofficial_currency_code": null},
      "mask": "0000",
      "name": "Plaid Checking",
      "official_name": "Plaid Gold Standard 0% Interest Checking",
      "subtype": "checking",
      "type": "depository"
    }
  ],
  "numbers": [
    {
      "account": "9900009606",
      "account_id": "BxBXxLj1m4HMXBm9WZZmCWVbPjX16EHwv99vp",
      "routing": "011401533",
      "wire_routing": "021000021"
    }
  ],
  "item": {"item_id": "DwglXrl38lcEPfkQn5ZDlDhxWmrzVK3qnlvzZ", "billed_products": ["auth", "transactions"], "...": "…"},
  "request_id": "45QSn"
}
```

**Error envelope (all tools)**
```json
{
  "display_message": null,
  "error_code": "ITEM_LOGIN_REQUIRED",
  "error_message": "Trying to link to the item requires authentication",
  "error_type": "ITEM_ERROR",
  "request_id": "45QSn",
  "suggested_action": "Use Link to re-authenticate the item; see the Plaid re-authentication documentation."
}
```

These shapes are reproduced from the Plaid REST API documentation (plaid.com/docs/api) — specifically `POST /link/token/create`, `POST /item/public_token/exchange`, `POST /item/get`, `POST /accounts/get`, `POST /transactions/sync`, `POST /auth/get`, and the standard Plaid error object — so the environment's tools return the real API's field names, casing, nesting, ID formats (`ins_..., access-sandbox-..., item_id`, masked bearer tokens), money units (USD float), timestamps (ISO-8601 UTC), and status enums.