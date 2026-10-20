# IssuingCardOperationsDesk

## 1. Direction
An issuing-side card-program operations desk for one card issuer / program manager, reproducing the Stripe Issuing API (`/v1/issuing/*`) object model. This fills the issuing-side gap that is the direct counterpart to the existing acquiring-side `DisputeDesk`: it owns the full card → authorization → transaction → dispute → statement/settlement lifecycle for the program's own issued cards, entirely self-contained (the merchant is a state record that submits purchases as simulated counterparty events).

## 2. Overview
The desk manages a single card program that issues physical and virtual cards to cardholders (individuals and companies). When a cardholder uses a card, a merchant submits an **Authorization** (a simulated counterparty purchase event); if the card, cardholder, and spending controls permit it, the desk operator **approves or declines** it, placing a hold on the program FinancialAccount. On merchant settlement the hold is captured into a posted **Transaction** (capture), or reversed by a **Refund**. Cardholders can contest posted transactions, which the operator escalates into an issuing **Dispute** with evidence, submits to the card network, and settles by network outcome. Each month the operator **closes a Statement** over posted transactions and **runs the network settlement** that funds the program. Every dated obligation (card activation window, dispute evidence deadline, statement due date, settlement funding due date) is a derived `Deadline` computed against `DeskProfile.today`. All records, reference data, and merchant counterparties ship with the environment, so every workflow completes self-contained. Currency amounts are in minor units (integers). Source: **Stripe Issuing API reference** (`/v1/issuing/cardholders`, `/v1/issuing/cards`, `/v1/issuing/authorizations`, `/v1/issuing/transactions`, `/v1/issuing/disputes`, `/v1/issuing/settlements`) and the **Stripe API error codes** reference.

## 3. Entities

### DeskProfile
The program identity and the seed for every derived clock. `today`, policy windows, and cadence all read here.
| field | type | constraints | description |
|---|---|---|---|
| profile_id | string | pk, `dsk_...` | Program identity |
| program_name | string | | Issuer/program display name |
| default_currency | string | `usd` | Default program currency |
| merchant_approval | bool | default `true` | Whether pending authorizations require operator approval |
| card_activation_days | int | default 90 | Window to activate an unactivated physical card before it expires |
| dispute_evidence_days | int | default 14 | Network deadline to submit dispute evidence before auto-loss |
| statement_due_after_close_days | int | default 14 | Days after statement close to settle |
| settlement_funding_due_days | int | default 2 | Network funding due after settlement clearing date |
| statement_schedule | string | `monthly` | Statement cadence |
| today | date | simulated | Current operational date; basis for all derivations |

### Cardholder
The person/company the cards belong to. Holds default spending controls applied to all its cards unless overridden.
| field | type | constraints | description |
|---|---|---|---|
| id | string | `ich_...` | Stripe object id |
| object | string | `issuing.cardholder` | |
| type | enum | `individual`\|`company` | Cardholder type |
| name | string | | Display name |
| email | string | | |
| phone_number | string | | |
| billing | object | address block | Billing address {city,country,line1,line2,postal_code,state} |
| individual | object | | {first_name, last_name, dob, ssn_last_4} for `individual` |
| company | object | | {tax_id} for `company` |
| spending_controls | object | | default controls: allowed_categories, blocked_categories, spending_limits |
| status | enum | `active`\|`blocked`\|`pending` | default `active` |
| created | timestamp | | |
| metadata | object | | |

### Card
A physical or virtual payment card issued to a cardholder. Its status gates all authorization.
| field | type | constraints | description |
|---|---|---|---|
| id | string | `ic_...` | Stripe object id |
| object | string | `issuing.card` | |
| brand | enum | `visa`\|`mastercard`\|`amex` | |
| type | enum | `physical`\|`virtual` | |
| name | string | | Cardholder display name on card |
| last4 | string | 4 digits | Last four digit for activation |
| exp_month / exp_year | int | | Expiry |
| cvc | string | masked | |
| cardholder | string | `ich_...` | Owner |
| status | enum | `active`\|`inactive`\|`canceled`\|`lost`\|`stolen` | Lifecycle status |
| cancellation_reason | string | nullable | e.g. `expired_unactivated` |
| spending_controls | object | | card level: allowed/blocked categories, spending_limits |
| shipping | object | | physical-only delivery/address |
| replaced_by / replacement_for | string | nullable | replacement link |
| activation_expiry | date | nullable | derived from DeskProfile.card_activation_days |
| created | timestamp | | |
| metadata | object | | |

### Authorization
The central state machine of a card transaction: the merchant's request to reserve funds.
| field | type | constraints | description |
|---|---|---|---|
| id | string | `iauth_...` | Stripe object id |
| object | string | `issuing.authorization` | |
| status | enum | `pending`\|`approved`\|`declined` | lifecycle |
| approved | bool | | approved field |
| authorization_method | enum | `chip`\|`contactless`\|`keyed_in`\|`online`\|`swipe` | |
| card | string | `ic_...` | |
| cardholder | string | `ich_...` | |
| amount | int | minor units | amount held, in `currency` |
| held_amount | int | | hold amount placed on balance |
| total_amount | int | | total captured after all settlements |
| currency | string | `usd` | |
| requesting_currency | string | | merchant currency |
| merchant_data | object | | {category, category_code, name, city, state, postal_code, country} |
| declined_reason | string | nullable | e.g. `card_not_active`, `invalid_amount`, `blocked_category`, `cardholder_blocked`, `spending_control_violation`, `declined` |
| is_held_amount_controllable | bool | | whether capture amount is operator-controllable |
| pending_request | object | | {amount, amount_details, currency, is_amount_controllable, merchant_data} |
| request_history | array | | append-only approve/decline log |
| created | timestamp | | |

### Transaction
A posted money movement on a card: capture, refund, or dispute adjustment.
| field | type | constraints | description |
|---|---|---|---|
| id | string | `ixn_...` | Stripe object id |
| object | string | `issuing.transaction` | |
| type | enum | `capture`\|`refund`\|`cash_withdrawal`\|`dispute`\|`dispute_loss` | |
| status | enum | `pending`\|`posted` | `posted` once seen in the statement period |
| amount | int | minor units | signed by type (capture/debit negative to balance, refund positive) |
| currency | string | `usd` | |
| authorization | string | `iauth_...` | source auth |
| card / cardholder | string | | |
| merchant_data | object | | |
| merchant_amount / merchant_currency | | | capture amount in merchant currency |
| balance_transaction | string | `txn_...` | ledger post reference |
| dispute | string | nullable | dispute id if disputed |
| purchase_details | object | | flight/fuel/lodging/receipt |
| created | timestamp | | |

### IssuingDispute
A cardholder contest of a posted transaction, escalated to the card network.
| field | type | constraints | description |
|---|---|---|---|
| id | string | `idp_...` | Stripe object id |
| object | string | `issuing.dispute` | |
| reason | enum | `duplicate`\|`fraudulent`\|`product_not_received`\|`product_unacceptable`\|`subscription_canceled`\|`unrecognized` | |
| amount | int | | in `currency` |
| currency | string | `usd` | |
| transaction | string | `ixn_...` | disputed transaction |
| card | string | `ic_...` | |
| status | enum | `under_review`\|`lost`\|`won`\|`expired` | lifecycle |
| evidence | object | | {cancelation_policy, fraud... , reason, service_not_as_described, ...} plus operator fields |
| submitted_at | timestamp | nullable | set on submit |
| evidence_due_at | date | nullable | derived from submission/creation + dispute_evidence_days |
| balance_transactions | array | | posted ledger on resolution |
| created / updated | timestamp | | |

### FinancialAccount
The program balance ledger that every hold, capture, refund, dispute win/loss, and settlement posts against.
| field | type | constraints | description |
|---|---|---|---|
| id | string | `fa_...` | Stripe financial account id |
| object | string | `financial_account` | |
| currency | string | `usd` | |
| balance | object | | {cash:{available, held}, issued:{available, held}} |
| current_balance | int | | settled program balance |
| available_balance | int | | funds available (excl. holds) |
| created | timestamp | | |

### Statement
A monthly period closing over posted transactions; the statement carries the totals the operator settles.
| field | type | constraints | description |
|---|---|---|---|
| id | string | `ist_...` | Stripe issuing statement id |
| object | string | `issuing.statement` | |
| period | object | | {interval_start, interval_end} |
| currency | string | `usd` | |
| subtotals | object | | {unheld, processing, disputed, approved, declined, total} |
| total | int | | net amount due to/from network |
| status | enum | `open`\|`closed`\|`settled` | lifecycle |
| due_at | date | nullable | statement_due_after_close_days after close |
| created | timestamp | | |

### Settlement
A per-bin network settlement funding the program for captured/refunded amounts in a closed statement.
| field | type | constraints | description |
|---|---|---|---|
| id | string | `ish_...` | Stripe issuing settlement id |
| object | string | `issuing.settlement` | |
| bin | string | | card BIN |
| amount | int | | net settled amount |
| transaction_amount | int | | gross |
| currency | string | `usd` | |
| merchant_bank_account | string | | program funding account |
| clearing_date | date | | |
| funding_due_at | date | nullable | clearing + settlement_funding_due_days |
| status | enum | `created`\|`cleared`\|`funded` | lifecycle |
| created | timestamp | | |

### Deadline
Derived dated obligation; never stored, computed on demand against `DeskProfile.today`.
| field | type | description |
|---|---|---|
| deadline_id | string | |
| kind | enum | `card_activation`, `card_blocked`, `dispute_evidence`, `dispute_outcome`, `statement_due`, `settlement_funding` |
| subject_type / subject_id | string | |
| basis_at / due_at | date | |
| days_remaining | int | signed |
| status | enum | `open`\|`due`\|`overdue` |
| consequence | string | |

### ReferenceTable
Ships every controlled vocabulary. Source: Stripe Issuing reference + MCC category list.
| field | type | description |
|---|---|---|
| table | string | |
| data | array | |

## 4. Tools
All tools return Stripe-cased JSON. Amounts are minor-unit integers. Every mutation returns the mutated object read back for verification.

**get_desk_profile** () → returns `DeskProfile` with `today`. Source: desk configuration seed.

**get_reference_data** (table) → returns the requested reference table. Errors: `invalid_request_error` if unknown table. Source: shrinking vocabularies.

**list_cardholders** (type, status, limit=10, starting_after) → paginated cardholder list `{object:"list", data:[...], has_more, url}`. Errors: `invalid_request_error`. Source: `GET /v1/issuing/cardholders`.

**get_cardholder** (cardholder_id) → full Cardholder. Errors: `resource_missing` `code: cardholder_not_found`. Source: `GET /v1/issuing/cardholders/{id}`.

**create_cardholder** (type, name, email, phone_number, billing, individual, company, spending_controls, metadata) → creates Cardholder with `status: pending` (!) default → returned; the operator must set to `active` before cards can be used; if no individual/company matches type → `invalid_request_error`. When active it seeds no statement. Errors: `validation_error`. Source: `POST /v1/issuing/cardholders`.

**update_cardholder** (cardholder_id, status, spending_controls) → update; `status: blocked` immediately blocks all its cards and declines future auths; `status: active` unblocks. Errors: `cardholder_not_found`. Source: `POST /v1/issuing/cardholders/{id}`.

**list_cards** (cardholder, status, type, limit, starting_after) → paginated card list. Source: `GET /v1/issuing/cards`.

**get_card** (card_id) → full Card incl. status, spending_controls, activation_expiry. Errors: `card_not_found`. Source: `GET /v1/issuing/cards/{id}`.

**create_card** (cardholder, type, brand, name, spending_controls, shipping, metadata) → creates Card in `inactive` (physical starts inactive until activated; virtual starts `active`); last4, exp, cvc, activation_expiry returned to support activation. Errors: `cardholder_not_found`; `cardholder_blocked` if owner blocked. Source: `POST /v1/issuing/cards`.

**update_card** (card_id, status, spending_controls, cancellation_reason) → state advance: `inactive→active` (activate by last4 not needed — operator sets status), `active→inactive` (block), `inactive/active→canceled` (cancel), `→lost`, `→stolen`. `lost`/`stolen` are terminal card states that cancel the card. Also edits spending_controls. Errors: `invalid_card_state`, `card_not_found`. Source: `POST /v1/issuing/cards/{id}`.

**list_authorizations** (status, card, created_after, created_before, limit, starting_after) → paginated authorizations; the approval work queue. Errors: `invalid_request_error`. Source: `GET /v1/issuing/authorizations`.

**get_authorization** (authorization_id) → one Authorization with merchant_data, pending_request, request_history. Errors: `issuing_authorization_not_found`. Source: `GET /v1/issuing/authorizations/{id}`.

**simulate_purchase** (card_id, amount, currency, merchant {name, category, city, state, postal_code, country}, authorization_method="chip") → the environment counterparty for an inbound merchant authorization event. Creates a `pending` Authorization, checks card status and controls:
- if card `inactive`/`canceled`/`lost`/`stolen`, or cardholder `blocked`, or category in `blocked_categories` / not in `allowed_categories`, or amount exceeds a `per_authorization`/interval spending limit → returns an already-`declined` Authorization (approved=false) with `declined_reason`, no hold.
- otherwise → hold placed (available_balance decreases by `amount`), status `pending`; if `DeskProfile.merchant_approval=false` it auto-approves rather than pending.
Errors: `card_not_found`. Source: the Issuing webhook `issuing_authorization.created` event representation, exposed as a desk action.

**approve_authorization** (authorization_id) → sets `approved=true`, `status=approved`, appends to `request_history`, leaves the hold in place. Errors: `invalid_authorization_state` if already declined/approved. Source: `POST /v1/issuing/authorizations/{id}/approve`.

**decline_authorization** (authorization_id) → sets `status=declined`, `approved=false`, releases the hold (restores available_balance). Errors: `invalid_authorization_state`. Source: `POST /v1/issuing/authorizations/{id}/decline`.

**list_transactions** (card, authorization, type, status, limit, starting_after) → paginated transaction list. Source: `GET /v1/issuing/transactions`.

**get_transaction** (transaction_id) → one Transaction with merchant_data, dispute link, purchase_details. Errors: `transaction_not_found`. Source: `GET /v1/issuing/transactions/{id}`.

**capture_transaction** (authorization_id, amount) → merchant settlement of an approved/pending auth. Requires the auth `approved` (pending auths may not capture). Posts a Transaction `type=capture` `status=posted`, reduces the FinancialAccount available balance by `amount`, releases the remaining hold, and sets `total_amount` on the auth. If `amount` differs from `held_amount`, remainder is released back to available / overcapture posted with flag. Errors: `invalid_authorization_state`, `amount_exceeds_hold`. Source: capture/settlement step of the auth→transaction flow (`issuing_transaction.created` with type capture).

**refund_transaction** (transaction_id, amount) → posts a Transaction `type=refund` `status=posted`, credits available_balance by `amount`. Refund cannot exceed the original capture. Errors: `transaction_not_found`, `invalid_refund_amount`. Source: `issuing_transaction.created` type refund.

**create_dispute** (transaction_id, reason) → validates the transaction is a posted `capture` and not already disputed, then creates `IssuingDispute` status `under_review` with `evidence_due_at` (creation + dispute_evidence_days). Errors: `transaction_not_disputable`, `duplicate_dispute`, `transaction_not_found`. Source: `POST /v1/issuing/disputes`.

**update_dispute_evidence** (dispute_id, evidence {cancelation_policy, cancelation_rebuttal, fraudulent, service_not_as_described, unrecognized, showing_new_evidence}) → amends evidence on an `under_review` dispute. Errors: `dispute_not_found`, `dispute_not_submittable`. Source: `POST /v1/issuing/disputes/{id}`.

**submit_dispute** (dispute_id) → submits to the network; sets `submitted_at`, starts the network response window; if `now > evidence_due_at` → `declined_on_arrival` style auto-window error unless already past (the gate refuses submission, `dispute_past_due`). Errors: `dispute_not_found`, `dispute_submit_expired`. Source: `POST /v1/issuing/disputes/{id}/submit`.

**record_dispute_outcome** (dispute_id, outcome won|lost|expired) → the network counterparty decision. `won`/`expired_as_won`: credit available_balance by dispute amount, post a `dispute` transaction, resolve dispute to `won`/`expired`. `lost`: post a `dispute_loss` transaction (debit), resolve to `lost`. Errors: `dispute_not_found`; `invalid_outcome` if not under_review. Source: issuing dispute resolution event.

**list_disputes** (status, transaction, reason, limit, starting_after, dispute_id) → paginated disputes; if `dispute_id` given returns that single dispute with nested evidence/balance_transactions. Source: `GET /v1/issuing/disputes` + `GET /v1/issuing/disputes/{id}`.

**get_balance** () → FinancialAccount with `{cash:{available,held}, issued:{available,held}}`, current_balance, available_balance. The ledger read-back for every reconcile. Source: financial-account balance read.

**close_statement** (period_end) → materializes the monthly Statement over posted captures/refunds/disputes for the period, computes subtotals (approved, declined, unheld, processing, disputed, total), sets `status=closed`, `due_at` (close + statement_due_after_close_days), returns Statement. Only the current open period may close; the next period opens. Errors: `statement_already_closed`, `invalid_period`. Source: issuing statement period close.

**run_network_settlement** (statement_id) → for the closed statement, creates Settlement(s) per BIN with `amount` = net settled, sets `clearing_date`, `funding_due_at`, posts funding into the FinancialAccount when `funded`, marks statement `settled`. Errors: `statement_not_closed`, `statement_already_settled`, `settlement_not_found`. Source: `/v1/issuing/settlements/*` and the settlement/capture funding step.

**list_deadlines** (kind, subject_id, horizon_days, include_overdue, as_of) → recomputes the derived `Deadline` inventory on demand: card_activation expiries, blocked-card auth risk, dispute evidence wedges, dispute outcome windows, statement due dates, settlement funding due dates. Source: derived from the DeskProfile windows.

**check_compliance** (as_of_date, horizon_days) → sweep: lists every open/overdue obligation with consequence, reconciles the FinancialAccount against posted transactions + holds, and reports cards whose status/activation risks future declines. Returns a violations array. Source: issuing compliance projection.

**Representative source operations excluded as redundant/peripheral:** `POST /v1/issuing/cards/{id}/details` (PAN/CVC provisioning — the core workflows activate by `last4`, so full PAN retrieval is a peripheral provisioning step outside the spec); `POST /v1/issuing/transactions/{id}` (metadata-only update of a transaction, no lifecycle advance); `GET/POST /v1/issuing/settlements/{id}` per-settlement read/update (folded into `run_network_settlement` and `get_balance`); `POST /v1/financial_accounts` (the program's FinancialAccount is seeded as the single account, not operator-created); list-vs-get splits folded (`get_dispute` into `list_disputes` by id; single statement read returns from `close_statement`). The desk keeps the full card lifecycle, auth approval, capture/refund, dispute, and statement/settlement workflows.

## 5. State & Rules
All date math derives from `DeskProfile.today`; deadlines are never stored.

**Card lifecycle.** `create_card` yields a physical card in `inactive` and a virtual card in `active`. Only `active` cards can authorize. `update_card` advances:
- `inactive → active` (activation),
- `active ↔ inactive` (block/unblock),
- `inactive/active → canceled`,
- `active → lost`, `active → stolen` (terminal cancel states; `replaced_by`/`replacement_for` may link a replacement card).
Physical cards sealed in `inactive` have `activation_expiry = created + card_activation_days`; if not activated by then they auto-cancel with `cancellation_reason=expired_unactivated` (a derived `card_activation` deadline). A `canceled/lost/stolen` card declines every authorization. `update_cardholder(status=blocked)` blocks all the holder's cards and future auths at once.

**Authorization machine.** Merchant submits via `simulate_purchase` → Authorization `pending` + hold. Hard blocks (card not active, cardholder blocked, blocked/disallowed MCC category, spending-limit breach) return the Authorization already `declined` with a `declined_reason` and no hold. Otherwise `pending` waits for the operator: `approve_authorization` sets `approved=true` (hold kept); `decline_authorization` sets `status=declined` and releases the hold. An auth is distinct from any transaction until merchant settlement.

**Capture / refund.** `capture_transaction` on an `approved` auth posts a `type=capture` `posted` Transaction, debits available_balance by the captured amount, releases the remaining hold to available, and raises the auth's `total_amount`. Unheld remission is released back. `refund_transaction` posts `type=refund`, credits available_balance, capped at the original capture. Captures and refunds reassign into the statement period in which they post.

**Spending controls.** Cardholder `spending_controls` are the default; card-level `spending_controls` override. Rules: `blocked_categories` and `allowed_categories` (MCC category lists) gate each authorization; `spending_limits` is an array of `{amount, interval, categories}` where `interval ∈ {all_time, daily, weekly, monthly, per_authorization}`. Any limit exceeded (or a malformed `amount <= 0`) denies the auth with `spending_control_violation` / `invalid_amount`.

**Dispute machine.** Only a `posted` `capture` transaction may be disputed, once. `create_dispute` → `under_review` with `evidence_due_at = created + dispute_evidence_days`. Operator amends evidence; `submit_dispute` must occur by `evidence_due_at` (else `dispute_submit_expired` and the dispute auto-resolves to `expired` at that date). `record_dispute_outcome`:
- `won` (or `expired`) → credit available_balance, post `type=dispute` transaction, resolve `won`/`expired`,
- `lost` → debit available_balance, post `type=dispute_loss`, resolve `lost`.
Statuses are terminal after outcome.

**Statement & settlement.** Statements are monthly (`statement_schedule`). `close_statement(period_end)` freezes the period and computes subtotals including `unheld` (held-but-unsettled) and `processing`; `due_at = close + statement_due_after_close_days`. `run_network_settlement` creates a per-BIN Settlement with `clearing_date`, sets `funding_due_at = clearing_date + settlement_funding_due_days`, and on funding credits the FinancialAccount and flips the statement to `settled`. A statement cannot be settled before it is closed, nor settled twice, and the financial balance cannot go below zero through authorized holds (a `insufficient_balance` decline surfaces for holds exceeding available funds).

**Accounting identity.** FinancialAccount holds = sum of outstanding auth holds; available_balance always equals `current_balance − holds`; posted captures/refunds/dispute results are reconciled in `check_compliance`.

## 6. Reference Data
### MCC categories (10–20 representative; full Stripe issuing category list is the authority)
fast_food_restaurants, taxicabs_limousines, automobile_rental_agencies, hotels_motels_resorts, airlines_air_carriers, department_stores, grocery_stores_supermarkets, drug_stores_pharmacies, book_stores, computer_software_stores, computer_services, telecommunication_equipment_and_telephone_sales, government_services, legal_services_attorneys, accounting_bookkeeping_services, medical_services_health_practitioners, veterinary_services, public_golf_courses, restaurants, miscellaneous_general_merchandise.

### Card brand
visa, mastercard, amex.

### Card type
physical, virtual.

### Card status
active, inactive, canceled, lost, stolen.

### Cardholder type
individual, company.

### Cardholder status
active, blocked, pending.

### Authorization method
chip, contactless, keyed_in, online, swipe.

### Authorization status
pending, approved, declined.

### Decline reason
card_not_active, cardholder_blocked, blocked_category, disallowed_category, spending_control_violation, invalid_amount, insufficient_balance, declined.

### Transaction type
capture, refund, cash_withdrawal, dispute, dispute_loss.

### Transaction status
pending, posted.

### Dispute reason
duplicate, fraudulent, product_not_received, product_unacceptable, subscription_canceled, unrecognized.

### Dispute status
under_review, lost, won, expired.

### Spending-limit interval
all_time, daily, weekly, monthly, per_authorization.

### Deadline kind
card_activation, card_blocked, dispute_evidence, dispute_outcome, statement_due, settlement_funding.

## 7. Response Examples
All bodies follow Stripe Issuing API JSON conventions (camelCase, minor-unit integers, `object` discriminator, Stripe `list` pagination envelope).

**Create cardholder — success** (`POST /v1/issuing/cardholders`, returned by `create_cardholder`):
```json
{
  "id": "ich_1G4sYaIpkPZc3VQBaQnVOjkM",
  "object": "issuing.cardholder",
  "type": "individual",
  "name": "Jenny Rosen",
  "email": "jenny.rosen@example.com",
  "phone_number": "+18008675309",
  "billing": {
    "address": {
      "city": "San Francisco", "country": "US",
      "line1": "1234 Main Street", "line2": null,
      "postal_code": "94110", "state": "CA"
    }
  },
  "individual": { "first_name": "Jenny", "last_name": "Rosen" },
  "company": null,
  "spending_controls": {
    "allowed_categories": [], "blocked_categories": ["fast_food_restaurants"],
    "spending_limits": []
  },
  "status": "active",
  "metadata": {},
  "created": 1587406506
}
```

**Create card — success** (returned by `create_card`):
```json
{
  "id": "ic_1G4sYaIpkPZc3VQBBhYdUN3N",
  "object": "issuing.card",
  "brand": "visa",
  "type": "physical",
  "name": "Jenny Rosen",
  "last4": "4242",
  "exp_month": 4,
  "exp_year": 2029,
  "cvc": "121",
  "cardholder": "ich_1G4sYaIpkPZc3VQBaQnVOjkM",
  "status": "inactive",
  "cancellation_reason": null,
  "activation_expiry": "2020-05-15",
  "spending_controls": {
    "allowed_categories": null,
    "blocked_categories": ["fast_food_restaurants"],
    "spending_limits": [
      { "amount": 1000, "categories": ["fast_food_restaurants"], "interval": "per_authorization" }
    ]
  },
  "replaced_by": null, "replacement_for": null,
  "metadata": {}, "created": 1587409120
}
```

**Simulate purchase → pending authorization** (returned by `simulate_purchase`; the approval work item):
```json
{
  "id": "iauth_1G4sYaIpkPZc3VQBDbORXfQ",
  "object": "issuing.authorization",
  "status": "pending",
  "approved": false,
  "authorization_method": "chip",
  "card": "ic_1G4sYaIpkPZc3VQBBhYdUN3N",
  "cardholder": "ich_1G4sYaIpkPZc3VQBaQnVOjkM",
  "amount": 1575,
  "held_amount": 1575,
  "total_amount": 0,
  "currency": "usd",
  "requesting_currency": "usd",
  "merchant_data": {
    "category": "taxicabs_limousines", "category_code": "4121",
    "name": "Saddle Creek Cab Co", "city": "San Francisco",
    "state": "CA", "postal_code": "94110", "country": "US"
  },
  "declined_reason": null,
  "is_held_amount_controllable": false,
  "pending_request": {
    "amount": 1575, "currency": "usd",
    "is_amount_controllable": false,
    "merchant_data": { "category": "taxicabs_limousines", "name": "Saddle Creek Cab Co" }
  },
  "request_history": [],
  "created": 1587413431
}
```

**List pagination envelope** (returned by every list tool, e.g. `list_authorizations`):
```json
{
  "object": "list",
  "data": [ { "id": "iauth_1G4sYaIpkPZc3VQBDbORXfQ", "object": "issuing.authorization", "...": "..." } ],
  "has_more": false,
  "url": "/v1/issuing/authorizations"
}
```

**Approved + captured transaction — success** (returned by `capture_transaction`):
```json
{
  "id": "ixn_1G4sYaIpkPZc3VQBPAJVYxwO",
  "object": "issuing.transaction",
  "type": "capture",
  "status": "posted",
  "amount": 1575,
  "currency": "usd",
  "authorization": "iauth_1G4sYaIpkPZc3VQBDbORXfQ",
  "card": "ic_1G4sYaIpkPZc3VQBBhYdUN3N",
  "cardholder": "ich_1G4sYaIpkPZc3VQBaQnVOjkM",
  "balance_transaction": "txn_1G4sYaIpkPZc3VQB5cbnHskS",
  "dispute": null,
  "merchant_amount": 1575, "merchant_currency": "usd",
  "merchant_data": { "name": "Saddle Creek Cab Co", "category": "taxicabs_limousines" },
  "purchase_details": { "flight": null, "fuel": null, "lodging": null, "receipt": [] },
  "metadata": {}, "created": 1587414193
}
```

**Issuing dispute — success** (returned by `create_dispute` / `list_disputes` by id):
```json
{
  "id": "idp_1G5KvCIpkPZc3VQBpUDTFQW7",
  "object": "issuing.dispute",
  "reason": "unrecognized",
  "amount": 1575,
  "currency": "usd",
  "transaction": "ixn_1G4sYaIpkPZc3VQBPAJVYxwO",
  "card": "ic_1G4sYaIpkPZc3VQBBhYdUN3N",
  "status": "under_review",
  "submitted_at": null,
  "evidence_due_at": "2020-04-29",
  "evidence": { "cancelation_policy": null, "unrecognized": null, "reason": "unrecognized" },
  "balance_transactions": [],
  "metadata": {}, "created": 1595893262, "updated": 1595893262
}
```

**Balance** (returned by `get_balance`):
```json
{
  "id": "fa_1G4sYaIpkPZc3VQB5cbnHskS",
  "object": "financial_account",
  "currency": "usd",
  "balance": {
    "cash": { "available": 250000, "held": 1575 },
    "issued": { "available": 250000, "held": 1575 }
  },
  "current_balance": 251575,
  "available_balance": 250000,
  "created": 1587400000
}
```

**Error envelope** (Stripe error convention, returned by every failing tool):
```json
{
  "error": {
    "type": "invalid_request_error",
    "code": "card_not_found",
    "message": "No such issuing card: 'ic_invalid'",
    "param": "card_id",
    "request_id": "req_OWDf4Mb5QdrvgM"
  }
}
```
Distinct HTTP-level outcomes map to `type` (`invalid_request_error`, `card_error` for declined authorizations, `resource_missing` for missing ids) with issuing `code`s such as `card_not_found`, `cardholder_not_found`, `issuing_authorization_not_found`, `transaction_not_found`, `dispute_not_found`, `insufficient_balance`, `card_declined`.

**Deadline inventory** (returned by `list_deadlines`):
```json
[
  {
    "deadline_id": "dl_card_activation_ic_1G4sYaIpkPZc3VQBBhYdUN3N",
    "kind": "card_activation",
    "subject_type": "card", "subject_id": "ic_1G4sYaIpkPZc3VQBBhYdUN3N",
    "basis_at": "2020-04-15", "due_at": "2020-05-15",
    "days_remaining": 2, "status": "open",
    "consequence": "Unactivated physical card auto-cancels (expired_unactivated)"
  }
]
```