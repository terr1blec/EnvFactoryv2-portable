# Plaid Financial Data Aggregation Environment — Research Report

## 1. Existing-Environment Analysis

The current environments cover **two Stripe products** in the finance domain:

| Environment | Domain | Covers |
|---|---|---|
| **StripeInvoicing** | finance | Invoice lifecycle (draft→open→paid/uncollectible/void), credit notes, invoice items, customers |
| **StripePaymentIntents** | finance | Payment lifecycle (payment methods, payment intents, charges, refunds), customers |

**Gaps identified:**

| Gap type | What's missing | Why significant |
|---|---|---|
| **Counterpart** | Stripe connects to payment *processing* — but before you can process payments, you need to *link bank accounts* and *retrieve financial data* | Bank account linking & data aggregation is a prerequisite for ACH payments, underwriting, and personal finance |
| **Adjacent system** | Apps that use Stripe for payments also need Plaid for bank linking, transaction history, balance verification, and identity checks | Plaid powers Venmo, Robinhood, Coinbase, Betterment — it's the data layer beneath the payment layer |
| **Domain coverage** | Finance currently has only payment processing; missing: banking data aggregation, account linking, transaction history, financial identity | Plaid is the dominant API in open finance with $500B+ annual payment volume enabled |

**Committed direction: Plaid Financial Data Aggregation API** — an environment for linking bank accounts and retrieving financial data (accounts, transactions, balances, auth numbers, identity).

---

## 2. Overview

**Plaid** is a financial data aggregation platform that allows applications to connect to users' bank accounts and retrieve standardized financial data. It sits **upstream** of payment processing — before you can charge a user's bank account via ACH, you first use Plaid to retrieve the routing and account numbers.

**Core resources and their relationships:**

```
User (end user of the app)
  └── Link Flow (OAuth-like connection process via Plaid Link)
        └── Item (a login connection to a financial institution)
              ├── Account(s) (checking, savings, credit card, etc.)
              │     ├── Balance (current + available)
              │     ├── Auth numbers (routing + account number for ACH/EFT/IBAN/Bacs)
              │     └── Identity data (name, address, phone, email via /identity/get)
              └── Transaction(s) (purchase history, deposits, transfers)
```

**Key concept — the Link flow:** The user authenticates with their bank through a Plaid-hosted UI (Link). On success, Link returns a `public_token` (ephemeral, 30-min expiry). The app exchanges this for a permanent `access_token`. The `access_token` identifies an **Item** — a connection to a financial institution. All product data (transactions, balances, accounts, auth) is retrieved using this token.

Source: https://plaid.com/docs/api/items/#token-exchange-flow

---

## 3. Research Findings

### 3.1 API Protocol
- **Transport:** HTTPS POST only, JSON request/response bodies. Source: https://plaid.com/docs/api/#api-protocols-and-headers
- **Auth:** `client_id` and `secret` sent in body or `PLAID-CLIENT-ID`/`PLAID-SECRET` headers
- **Environments:** `https://sandbox.plaid.com` (sandbox), `https://production.plaid.com` (production)
- **Money format:** Decimal values in dollars (not integers/cents), returned as `double`. Source: https://plaid.com/docs/api/#numbers-and-money
- **Errors:** `error_type` + `error_code` in response body, preferred over HTTP status codes for app-level handling

### 3.2 Link Flow (OAuth-style authorization)
1. Backend calls `POST /link/token/create` → gets a `link_token`
2. Client uses `link_token` to open Plaid Link UI
3. User selects their bank and authenticates
4. Link returns a `public_token` via `onSuccess` callback
5. Backend exchanges `public_token` for `access_token` via `POST /item/public_token/exchange`
6. `access_token` is stored and used for all subsequent API calls

Sandbox bypass: `POST /sandbox/public_token/create` creates an Item without the Link UI. Source: https://plaid.com/docs/api/sandbox/

### 3.3 Products (data types)
The environment focuses on four core Plaid products:

| Product | Endpoint | Purpose |
|---|---|---|
| **Auth** | `/auth/get` | Bank account + routing numbers for ACH/EFT/IBAN/Bacs |
| **Transactions** | `/transactions/sync` | Up to 24 months of transaction history with incremental updates |
| **Identity** | `/identity/get` | Account holder name, address, phone, email |
| **Accounts** | `/accounts/get` | Cached list of accounts with balances (free to use) |

### 3.4 Sandbox Testing
- Default credentials: `user_good` / `pass_good`
- Sandbox-only institutions: First Platypus Bank (`ins_109508`), First Gingham Credit Union (`ins_109509`), etc.
- Custom test accounts: username `user_custom` with JSON config as password
- Special users: `user_transactions_dynamic` (realistic txn history), `user_yuppie`, `user_small_business`
- Sandbox-specific endpoints: `/sandbox/public_token/create`, `/sandbox/item/reset_login`, `/sandbox/item/set_verification_status`, `/sandbox/transactions/create`, `/sandbox/item/fire_webhook`

Source: https://plaid.com/docs/sandbox/

### 3.5 Item State Machine
An Item transitions through states:
1. **Created** — user completes Link, `access_token` obtained
2. **Healthy** — products return data successfully
3. **ITEM_LOGIN_REQUIRED** — credentials changed or MFA needed (can be triggered in sandbox via `/sandbox/item/reset_login`)
4. **Removed** — `POST /item/remove` invalidates the `access_token`

Items auto-enter `ITEM_LOGIN_REQUIRED` after 30 days in sandbox. Source: https://plaid.com/docs/api/items/#itemget

---

## 4. Entities

### 4.1 `Item`
**Purpose:** Represents a user's login connection to a financial institution. Each Item has a unique `access_token` and `item_id`. An Item owns accounts and transactions.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `item_id` | string | prefix: none, unique, case-sensitive | auto | Plaid's unique identifier for the Item |
| `access_token` | string | prefix: `access-sandbox-` (sandbox) or `access-` (prod); never expose client-side | auto | Permanent token used to authenticate product requests |
| `institution_id` | string | nullable | auto | Plaid institution ID (e.g., `ins_109508`) |
| `institution_name` | string | nullable | auto | Human-readable institution name |
| `billed_products` | list[string] | values from product enum | [] | Products billed for this Item |
| `available_products` | list[string] | values from product enum | [] | Products available but not yet accessed |
| `products` | list[string] | values from product enum | [] | Products added to the Item |
| `update_type` | string | `background` or `user_present_required` | `background` | Whether user interaction is needed for updates |
| `webhook` | string | URL or null | null | Webhook URL for event notifications |
| `error` | dict | nullable, contains `error_type`, `error_code`, `error_message` | null | Current error state (null if healthy) |
| `created_at` | string | ISO 8601 datetime | auto | When the Item was created |
| `consent_expiration_time` | string | ISO 8601 or null | null | When consent expires (EU/UK only) |

### 4.2 `Account`
**Purpose:** A financial account (checking, savings, credit card, etc.) belonging to an Item. Multiple accounts per Item.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `account_id` | string | unique, case-sensitive, persistent | auto | Plaid's unique identifier for the account |
| `name` | string | max ~typical 280 | — | Account name assigned by user or institution |
| `official_name` | string | nullable | null | Official name as given by financial institution |
| `type` | string | enum: `depository`, `credit`, `loan`, `investment`, `other` | — | High-level account type |
| `subtype` | string | see Account Type Schema (50+ values incl. `checking`, `savings`, `credit card`, `mortgage`) | — | Specific account subtype |
| `mask` | string | last 2-4 alphanumeric chars | null | Partial account number for display |
| `persistent_account_id` | string | nullable, TAN institutions only | null | Cross-Item persistent ID for tokenized accounts |
| `verification_status` | string | nullable; see enum values below | null | Auth micro-deposit/database verification status |

**Verification status enum:** `automatically_verified`, `pending_automatic_verification`, `pending_manual_verification`, `unsent`, `manually_verified`, `verification_expired`, `verification_failed`, `database_matched`, `database_insights_pass`, `database_insights_pass_with_caution`, `database_insights_fail`

### 4.3 `AccountBalance`
**Purpose:** Nested within Account. Represents cached or real-time balance information.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `available` | double | nullable | — | Funds available to withdraw (null if not calculated) |
| `current` | double | nullable | — | Total funds in or owed by account |
| `limit` | double | nullable | null | Credit limit (credit) or overdraft limit (depository) |
| `iso_currency_code` | string | ISO 4217, nullable | null | e.g., "USD" |
| `unofficial_currency_code` | string | nullable | null | e.g., "BTC" for crypto |
| `last_updated_datetime` | string | ISO 8601, nullable, Capital One only | null | When balance was last updated |

### 4.4 `Transaction`
**Purpose:** A single financial transaction (purchase, deposit, transfer, etc.) within an account.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `transaction_id` | string | unique, case-sensitive | auto | Plaid's unique identifier |
| `account_id` | string | references Account | — | The account this transaction belongs to |
| `amount` | double | positive = money out, negative = money in | — | Settled value in transaction's currency |
| `iso_currency_code` | string | ISO 4217, nullable | null | Currency code |
| `unofficial_currency_code` | string | nullable | null | Crypto or other non-ISO currency |
| `date` | string | ISO 8601 date (YYYY-MM-DD) | — | Posted date of transaction |
| `authorized_date` | string | ISO 8601 date, nullable | null | Date transaction was authorized |
| `name` | string | — | — | Merchant name or transaction description |
| `merchant_name` | string | nullable | null | Enriched merchant name (more human-readable) |
| `original_description` | string | nullable (opt-in) | null | Raw description from financial institution |
| `pending` | boolean | — | false | Whether transaction is pending/unsettled |
| `pending_transaction_id` | string | nullable | null | Links pending to posted transaction |
| `payment_channel` | string | enum: `online`, `in store`, `other` | — | How payment was made |
| `personal_finance_category` | dict | contains `primary`, `detailed`, `confidence_level` | — | ML-enriched category (PFC taxonomy) |
| `location` | dict | contains `address`, `city`, `region`, `postal_code`, `country`, `lat`, `lon` | — | Where transaction occurred |
| `payment_meta` | dict | nullable | — | Reference number, payee, payer, payment processor |
| `check_number` | string | nullable | null | Check number (for check transactions) |
| `logo_url` | string | nullable | null | 100×100 PNG merchant logo |
| `website` | string | nullable | null | Merchant website |
| `personal_finance_category_icon_url` | string | nullable | null | 100×100 PNG category icon |
| `counterparties` | list[dict] | — | [] | Extracted merchant/financial institution entities |
| `transaction_type` | string | deprecated, use `payment_channel` | — | Legacy: `digital`, `place`, `special`, `unresolved` |
| `transaction_code` | string | nullable, EU/international | null | `adjustment`, `atm`, `bank charge`, `bill payment`, `cash`, `purchase`, `refund`, `transfer`, etc. |

**PersonalFinanceCategory sub-fields:**

| Field | Type | Description |
|---|---|---|
| `primary` | string | High-level category (e.g., "INCOME", "TRANSFER_IN", "FOOD_AND_DRINK") |
| `detailed` | string | Granular category (e.g., "INCOME_DIVIDENDS", "FOOD_AND_DRINK_GROCERIES") |
| `confidence_level` | string | `VERY_HIGH`, `HIGH`, `MEDIUM`, `LOW`, `UNKNOWN` |

### 4.5 `AuthNumbers`
**Purpose:** Bank account identification numbers for electronic transfers. Nested under `numbers` in Auth response.

| Field | Type | Description |
|---|---|---|
| `ach` | list[ACHNumber] | ACH routing + account numbers (US) |
| `eft` | list[EFTNumber] | EFT institution + branch + account (Canada) |
| `international` | list[InternationalNumber] | IBAN + BIC/SWIFT (EU) |
| `bacs` | list[BacsNumber] | Sort code + account number (UK) |

**ACHNumber sub-fields:** `account_id`, `account` (account number), `routing` (ACH routing number), `wire_routing` (wire routing number), `is_tokenized_account_number` (boolean)

### 4.6 `IdentityOwner`
**Purpose:** Account holder identity information, nested within Account via `/identity/get`.

| Field | Type | Description |
|---|---|---|
| `names` | list[string] | Account holder names (joint accounts list all) |
| `phone_numbers` | list[{data, primary, type}] | Phone numbers with type: `home`, `work`, `mobile`, `office`, `other` |
| `emails` | list[{data, primary, type}] | Email addresses with type: `primary`, `secondary`, `other` |
| `addresses` | list[{data: {city, region, street, postal_code, country}, primary}] | Physical addresses |

### 4.7 `LinkToken`
**Purpose:** A temporary token used to initialize a Plaid Link session. Created server-side, consumed client-side.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `link_token` | string | prefix: `link-sandbox-` or `link-` | auto | The token to pass to Plaid Link |
| `expiration` | string | ISO 8601 datetime | auto | Token expires in 4 hours |
| `link_token_id` | string | — | auto | Permanent ID of the link token |

---

## 5. Tools

### 5.1 Item Management Tools

#### `item_create` (Sandbox only)
Create a new Item by generating a `public_token` and exchanging it for an `access_token`. Combines the two-step sandbox flow into one call.

**Parameters:**

| Name | Type | Default | Description |
|---|---|---|---|
| `institution_id` | string | `ins_109508` | Sandbox institution ID |
| `initial_products` | list[string] | `["transactions", "auth", "identity"]` | Products to enable for this Item |
| `username` | string | `user_good` | Sandbox test username |
| `password` | string | `pass_good` | Sandbox test password |
| `transactions_days_requested` | integer | 90 | Days of transaction history (1-730) |

**Behavior:** Creates a new Sandbox Item, exchanges tokens, and returns the `access_token` and `item_id`.

**Return value:** `{access_token, item_id, institution_id, institution_name}`

**Errors:** `INVALID_INPUT` (invalid institution_id), `INSTITUTION_ERROR` (institution not available)

#### `item_get`
Retrieve details about an Item.

**Parameters:**

| Name | Type | Default | Description |
|---|---|---|---|
| `access_token` | string | — | Access token of the Item |

**Return value:** Full Item object with `item_id`, `institution_id`, `institution_name`, `available_products`, `billed_products`, `products`, `error`, `update_type`, `consent_expiration_time`, `created_at`, plus `status.transactions.last_successful_update` etc.

**Errors:** `ITEM_NOT_FOUND` (invalid access_token)

#### `item_remove`
Remove an Item, invalidating the `access_token`.

**Parameters:**

| Name | Type | Default | Description |
|---|---|---|---|
| `access_token` | string | — | Access token to invalidate |
| `reason` | string | null | Removal reason: `FRAUD_FIRST_PARTY`, `FRAUD_FALSE_IDENTITY`, `FRAUD_ABUSE`, `FRAUD_OTHER`, `CONNECTION_IS_NON_FUNCTIONAL`, `OTHER` |
| `reason_note` | string | null | Additional context (max 512 chars) |

**Return value:** `{request_id}`

**Errors:** `ITEM_NOT_FOUND`, `MISSING_FIELDS`

#### `item_rotate_access_token`
Invalidate the current `access_token` and return a new one.

**Parameters:**

| Name | Type | Default | Description |
|---|---|---|---|
| `access_token` | string | — | Current access token |

**Return value:** `{new_access_token, request_id}`

**Errors:** `ITEM_NOT_FOUND`

#### `item_list`
List all Items with pagination. Returns all Items created in the current session.

**Parameters:**

| Name | Type | Default | Description |
|---|---|---|---|
| `limit` | integer | 25 | Max records (1-100) |
| `starting_after` | string | null | Cursor for pagination (item_id) |

**Return value:** `{items: [Item], total_count, request_id}`

### 5.2 Account Tools

#### `accounts_get`
Retrieve accounts for an Item with cached balances.

**Parameters:**

| Name | Type | Default | Description |
|---|---|---|---|
| `access_token` | string | — | Item access token |
| `account_ids` | list[string] | null | Filter to specific accounts (optional) |

**Return value:** `{accounts: [Account], item, request_id}`
Each Account includes: `account_id`, `balances`, `mask`, `name`, `official_name`, `type`, `subtype`

**Errors:** `ITEM_NOT_FOUND`, `INVALID_ACCESS_TOKEN`

### 5.3 Auth Tools

#### `auth_get`
Retrieve bank account and routing numbers for ACH transfers.

**Parameters:**

| Name | Type | Default | Description |
|---|---|---|---|
| `access_token` | string | — | Item access token |
| `account_ids` | list[string] | null | Filter to specific accounts (optional) |

**Return value:** `{accounts: [Account], numbers: {ach: [ACHNumber], eft: [EFTNumber], international: [InternationalNumber], bacs: [BacsNumber]}, item, request_id}`

**ACHNumber fields:** `account_id`, `account` (account number), `routing`, `wire_routing`, `is_tokenized_account_number`

**Errors:** `ITEM_NOT_FOUND`, `PRODUCT_NOT_READY` (Auth not enabled for Item)

### 5.4 Transaction Tools

#### `transactions_sync`
Retrieve incremental transaction updates since the last sync (cursor-based). This is the primary transactions endpoint.

**Parameters:**

| Name | Type | Default | Description |
|---|---|---|---|
| `access_token` | string | — | Item access token |
| `cursor` | string | null | Last cursor value for incremental updates. Use null for first call. |
| `count` | integer | 100 | Number of updates to fetch (1-500) |
| `include_original_description` | boolean | false | Include raw transaction description from institution |
| `days_requested` | integer | 90 | Days of history (only used first time) |

**Return value:** `{added: [Transaction], modified: [Transaction], removed: [{transaction_id}], accounts: [Account], next_cursor, has_more, request_id}`

**Pagination pattern:** While `has_more` is true, call again with the latest `next_cursor`.

**Errors:** `ITEM_NOT_FOUND`, `PRODUCT_NOT_READY`, `TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION`

#### `transactions_refresh`
Force an on-demand refresh of transaction data.

**Parameters:**

| Name | Type | Default | Description |
|---|---|---|---|
| `access_token` | string | — | Item access token |

**Return value:** `{request_id}`

**Errors:** `ITEM_NOT_FOUND`, `PRODUCT_NOT_READY`

#### `transactions_recurring_get`
Retrieve recurring transaction streams (subscriptions, regular income, etc.).

**Parameters:**

| Name | Type | Default | Description |
|---|---|---|---|
| `access_token` | string | — | Item access token |
| `account_ids` | list[string] | — | Accounts to analyze |

**Return value:** `{inflow_streams: [RecurringStream], outflow_streams: [RecurringStream], request_id}`

### 5.5 Identity Tools

#### `identity_get`
Retrieve account holder identity information (name, addresses, phone numbers, emails).

**Parameters:**

| Name | Type | Default | Description |
|---|---|---|---|
| `access_token` | string | — | Item access token |
| `account_ids` | list[string] | null | Filter to specific accounts |

**Return value:** `{accounts: [Account_with_owners], item, request_id}`
Each `Account_with_owners` includes `owners: [IdentityOwner]`.

**Errors:** `ITEM_NOT_FOUND`, `PRODUCT_NOT_READY`

### 5.6 Sandbox-Specific Tools

#### `sandbox_transactions_create`
Create custom transactions for testing. Only works in sandbox.

**Parameters:**

| Name | Type | Default | Description |
|---|---|---|---|
| `access_token` | string | — | Item access token |
| `transactions` | list[dict] | — | Array of transactions to create |

**Transaction dict fields:** `account_id`, `amount`, `date` (YYYY-MM-DD), `name`, `iso_currency_code` (default "USD"), `pending` (default false), `payment_channel`, `merchant_name`, etc.

**Return value:** `{transactions: [Transaction], request_id}`

**Errors:** `SANDBOX_ERROR`, `INVALID_INPUT`

#### `sandbox_item_reset_login`
Force an Item into `ITEM_LOGIN_REQUIRED` error state to test update mode handling.

**Parameters:**

| Name | Type | Default | Description |
|---|---|---|---|
| `access_token` | string | — | Item access token |

**Return value:** `{reset_login, request_id}`

#### `sandbox_item_set_verification_status`
Set the micro-deposit verification status for an Item (for Auth testing).

**Parameters:**

| Name | Type | Default | Description |
|---|---|---|---|
| `access_token` | string | — | Item access token |
| `account_id` | string | — | Account to set status on |
| `verification_status` | string | — | `automatically_verified`, `verification_expired`, or `verification_failed` |

**Return value:** `{request_id}`

---

## 6. State & Rules

### 6.1 Item Lifecycle

```
[Link Flow] → [Created / Healthy] ←→ [ITEM_LOGIN_REQUIRED]
                                         ↓ (update mode via Link)
                                    [Healthy]
                                        
[Created / Healthy] → [Removed] (via item_remove)
```

**Rules:**
1. An Item's `access_token` never expires but can be rotated via `item_rotate_access_token`.
2. Calling `item_remove` invalidates the `access_token` permanently.
3. An Item enters `ITEM_LOGIN_REQUIRED` error state when credentials change or MFA is needed — this is indicated by `error.error_code = "ITEM_LOGIN_REQUIRED"`.
4. In sandbox, Items auto-enter `ITEM_LOGIN_REQUIRED` 30 days after creation.
5. Called `/sandbox/item/reset_login` can force the error state for testing.

Source: https://plaid.com/docs/api/items/#itemget

### 6.2 Account Verification State Machine (for Auth)

```
[Unsent] → [Pending Automatic Verification] → [Automatically Verified]
                                               → [Verification Expired] (after 7 days)

[User enters account numbers in Link] → [Pending Manual Verification] 
    → user enters micro-deposit codes → [Manually Verified]
    → 3 failed attempts → [Verification Failed]
```

Source: https://plaid.com/docs/api/products/auth/#authget

### 6.3 Transaction Sync Cursor Rules

1. **First call:** Omit cursor or pass null → returns all available transactions
2. **Subsequent calls:** Pass the `next_cursor` from the last response
3. **Pagination:** While `has_more = true`, call again with the `next_cursor` from the current response
4. **Recovery:** If `TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION` error occurs during pagination, restart from the cursor saved at the beginning of the pagination loop
5. **Account filtering:** If `account_id` is used, maintain separate cursors per account; never reuse a non-filtered cursor after starting filtered requests

Source: https://plaid.com/docs/api/products/transactions/#transactionssync

### 6.4 Cross-Entity Rules

1. **Item → Account:** One Item = one login at one institution = 1+ accounts. Multiple Items can exist for the same institution (different accounts or same account re-linked).
2. **Account → Transaction:** Transactions belong to exactly one account. An account typically has many transactions.
3. **Item ownership:** In the environment, each Item is implicitly owned by the "application" making the API calls — there is no separate User entity in the product APIs (the `client_user_id` in `/link/token/create` is needed for the Link flow but not returned in product data).
4. **Auth numbers availability:** Not all accounts have auth numbers; only `depository`-type accounts typically have ACH/EFT numbers. Credit card accounts generally don't have routing numbers.
5. **Balance staleness:** Cached balances (from `accounts_get`) may be stale. Real-time balances require the balance-specific product.

### 6.5 Temporal Rules

1. Link tokens expire after 4 hours (`link_token.expiration`).
2. Public tokens expire after 30 minutes.
3. Access tokens do not expire but can be revoked.
4. In sandbox, Items auto-enter login-required state after 30 days.
5. Transaction history is available for up to 730 days (24 months) from the date of Item creation.
6. Plaid typically checks for new transactions 1-4 times per day per institution.

---

## 7. Reference Data

### 7.1 Sandbox Institutions

| Institution Name | Institution ID | Type | Notes |
|---|---|---|---|
| First Platypus Bank | `ins_109508` | Non-OAuth | Default test institution |
| First Platypus Balance Bank | `ins_130016` | Non-OAuth | Balance testing |
| First Gingham Credit Union | `ins_109509` | Non-OAuth | General testing |
| Tattersall Federal Credit Union | `ins_109510` | Non-OAuth | General testing |
| Tartan Bank | `ins_109511` | Non-OAuth | General testing |
| Houndstooth Bank | `ins_109512` | Non-OAuth | Instant Match & micro-deposit Auth testing |
| Windowpane Bank | `ins_135858` | Non-OAuth | Instant Micro-deposits testing |
| Platypus OAuth Bank | `ins_127287` | OAuth | OAuth flow testing |
| Royal Bank of Plaid | `ins_117650` | UK Bank | UK/European institution testing |
| Unhealthy Platypus Bank - Down | `ins_132361` | Non-OAuth | Returns institution-down errors |

Source: https://plaid.com/docs/sandbox/institutions/

### 7.2 Sandbox Test Credentials

| Username | Password | Purpose |
|---|---|---|
| `user_good` | `pass_good` | Default — basic access to most products |
| `user_good` | `mfa_device` | Triggers device OTP MFA (code: 1234) |
| `user_good` | `mfa_questions` | Triggers security questions MFA |
| `user_good` | `mfa_selections` | Triggers list selection MFA |
| `user_good` | `microdeposits_good` | Tests micro-deposit auth flow |
| `user_transactions_dynamic` | any | Realistic transaction history, dynamic updates |
| `user_yuppie` | any | Persona: young urban professional, rich transactions |
| `user_small_business` | any | Persona: small business transactions |
| `user_credit_profile_poor` | any | Net loss, no consistent income |
| `user_credit_profile_good` | any | Neutral cash flow, gig economy income |
| `user_credit_profile_excellent` | any | Positive cash flow, salary + rental income |
| `user_custom` | JSON config object | Fully customizable account data |

Source: https://plaid.com/docs/sandbox/test-credentials/

### 7.3 Account Type Schema (common subtypes)

| `type` | Common `subtype` values |
|---|---|
| `depository` | `checking`, `savings`, `cd`, `money market`, `paypal`, `prepaid`, `cash management`, `ebt` |
| `credit` | `credit card`, `paypal` |
| `loan` | `auto`, `student`, `mortgage`, `home equity`, `line of credit`, `commercial`, `consumer` |
| `investment` | `brokerage`, `401k`, `ira`, `roth`, `mutual fund`, `pension`, `529`, `hsa`, `keogh`, `stock plan` |
| `other` | `other`, `trust`, `insurance` |

Source: https://plaid.com/docs/api/accounts/#account-type-schema

### 7.4 Personal Finance Category Taxonomy (Primary Categories)

| `primary` | Example `detailed` values |
|---|---|
| `INCOME` | `INCOME_DIVIDENDS`, `INCOME_INTEREST`, `INCOME_RENTAL`, `INCOME_SALARY`, `INCOME_TAX_REFUND`, `INCOME_UNEMPLOYMENT` |
| `TRANSFER_IN` | `TRANSFER_IN_CASH`, `TRANSFER_IN_ACH`, `TRANSFER_IN_WIRE` |
| `TRANSFER_OUT` | `TRANSFER_OUT_ACH`, `TRANSFER_OUT_WIRE`, `TRANSFER_OUT_ACCOUNT_TRANSFER` |
| `FOOD_AND_DRINK` | `FOOD_AND_DRINK_COFFEE`, `FOOD_AND_DRINK_FAST_FOOD`, `FOOD_AND_DRINK_GROCERIES`, `FOOD_AND_DRINK_RESTAURANT` |
| `HOME` | `HOME_IMPROVEMENT`, `HOME_INSURANCE`, `HOME_RENT`, `HOME_MORTGAGE` |
| `TRANSPORTATION` | `TRANSPORTATION_AUTO_INSURANCE`, `TRANSPORTATION_GAS`, `TRANSPORTATION_PARKING` |
| `UTILITIES` | `UTILITIES_ELECTRIC`, `UTILITIES_INTERNET`, `UTILITIES_PHONE`, `UTILITIES_WATER` |
| `HEALTHCARE` | `HEALTHCARE_DENTIST`, `HEALTHCARE_DOCTOR`, `HEALTHCARE_PHARMACY`, `HEALTHCARE_INSURANCE` |
| `PERSONAL_CARE` | `PERSONAL_CARE_GROOMING`, `PERSONAL_CARE_CLOTHING` |
| `ENTERTAINMENT` | `ENTERTAINMENT_MUSIC`, `ENTERTAINMENT_SPORTING_EVENTS`, `ENTERTAINMENT_TV_STREAMING` |
| `SHOPPING` | `SHOPPING_ELECTRONICS`, `SHOPPING_PETS`, `SHOPPING_TOYS` |
| `TRAVEL` | `TRAVEL_FLIGHTS`, `TRAVEL_HOTEL`, `TRAVEL_RENTAL_CAR`, `TRAVEL_RIDE_SHARE` |
| `EDUCATION` | `EDUCATION_STUDENT_LOAN`, `EDUCATION_TUITION`, `EDUCATION_BOOKS_SUPPLIES` |
| `LOAN_PAYMENTS` | `LOAN_PAYMENTS_AUTO`, `LOAN_PAYMENTS_PERSONAL`, `LOAN_PAYMENTS_CREDIT_CARD` |
| `BANK_FEES` | `BANK_FEES_ATM`, `BANK_FEES_OVERDRAFT`, `BANK_FEES_LATE`, `BANK_FEES_INTEREST` |

Source: https://plaid.com/documents/pfc-taxonomy-all.csv

### 7.5 Common Card Test Numbers (card brand mapping)

The Plaid sandbox automatically maps card numbers (used for PaymentMethod creation in other envs) but for Account identification, Plaid uses institution-level test credentials. Key data for the sandbox default account (First Platypus Bank, `user_good`/`pass_good`):

| Account Name | Account ID (sandbox example) | Type | Subtype | Mask | Balance (available/current) | ACH Routing | ACH Account |
|---|---|---|---|---|---|---|---|
| Plaid Checking | `vzeNDwK7KQIm4yEog683uElbp9GRLEFXGK98D` | depository | checking | 9606 | 100 / 110 | 011401533 | 9900009606 |
| Plaid Saving | `3gE5gnRzNyfXpBK5wEEKcymJ5albGVUqg77gr` | depository | savings | 1111 | 200 / 210 | 011401533 | 9900001111 |
| Plaid Credit Card | `eXmpl6KtR9qMzXpBzN5ETomp4rLx93Z75boX` | credit | credit card | 4444 | 500 / 500 (limit: 2000) | — | — |

---

## Sources

- Plaid API Reference Overview: https://plaid.com/docs/api/
- Plaid Items API: https://plaid.com/docs/api/items/
- Plaid Accounts API: https://plaid.com/docs/api/accounts/
- Plaid Auth API: https://plaid.com/docs/api/products/auth/
- Plaid Transactions API: https://plaid.com/docs/api/products/transactions/
- Plaid Identity API: https://plaid.com/docs/api/products/identity/
- Plaid Sandbox API: https://plaid.com/docs/api/sandbox/
- Plaid Sandbox Overview: https://plaid.com/docs/sandbox/
- Plaid Sandbox Institutions: https://plaid.com/docs/sandbox/institutions/
- Plaid Sandbox Test Credentials: https://plaid.com/docs/sandbox/test-credentials/
- Plaid Link API: https://plaid.com/docs/api/link/
- Plaid Link Overview: https://plaid.com/docs/link/
- Plaid Balance Overview: https://plaid.com/docs/balance/
- Personal Finance Category Taxonomy: https://plaid.com/documents/pfc-taxonomy-all.csv