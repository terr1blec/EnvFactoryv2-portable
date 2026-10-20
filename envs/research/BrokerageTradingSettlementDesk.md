# BrokerageTradingSettlementDesk — Research Report

## 1. Direction
A single US broker-dealer's trading, clearing and settlement desk that reproduces the **Alpaca Markets Trading API v2** object model (Account, Clock, Asset, Order, Position, corporate actions) for order execution and portfolio tracking, overlaid with the **real US equity post-trade lifecycle** mandated by the **SEC 15c6-1 T+1 settlement cycle (effective May 28, 2024)**, **FINRA/Reg T margin and Pattern Day Trader rules**, and **DTCC NSCC trade-compare / depository delivery** conventions. It fills the finance-domain gap left by the existing environments, which all stop at *payments and accounting* (Stripe AR, QBO AP, corporate treasury money movement) and never touch *securities trading and settlement*.

## 2. Overview
The desk is the trade-side system of record behind one brokerage account (retail-margin model). Its central resource is the **Order** — the instruction to buy or sell a listed equity — which is routed from placement through validated states to execution on a simulated market feed, producing **Executions (fills)**. Fills mutate the **Position** ledger (long/short, quantity, cost basis, realized/unrealized P&L) and the **Account** (cash, buying power, margin indicators, PDT posture). Every fill is **net-settled against the NSCC clearing house at T+1** (trade date + 1 business day), which gates Reg-T **cash availability** for re-deployment. **Corporate actions** (dividends, splits, name changes, mergers) are received from the issuer/depository feed, recorded against a record date, and applied to positions and cash on their ex/pay dates. A **Clock** supplies the real market session calendar, and a derived **deadline inventory** and compliance sweep expose every dated obligation (settlement due, PDT rolloff, ex-dividend, margin calls). All records, counterparties (the clearing firm/DTCC, the issuer paying a dividend) and reference data (the tradable symbol universe, the corporate-action feed) live in the desk's own state, so every workflow completes self-contained.

Sources relied on (no web access this run): the **Alpaca Trading API v2 public documentation** (orders, positions, account, clock, assets, corporate_actions endpoints), **SEC Rule 15c6-1** (T+1 settlement), **FINRA margin and Pattern Day Trader rules**, **Regulation T (12 CFR Part 220)** buying-power mechanics, and **DTCC/NSCC** clearing-and-settlement conventions.

## 3. Entities
All quantities, prices and amounts follow Alpaca's convention and are **stringly-typed** to preserve precision; timestamps are ISO 8601 UTC.

### DeskProfile
The single desk identity and policy seed; every derivation (session hours, settlement cycle, PDT threshold, buying-power multiplier) reads from it.
| field | type | constraint / default | description |
|---|---|---|---|
| desk_id | string | required | Broker-dealer desk identifier (e.g. `bd_main`). |
| broker_name | string | required | Broker-dealer legal name (e.g. "Acme Clearing LLC"). |
| account_number | string | required, e.g. `ASPY...` | The Alpaca-style account number the desk services. |
| market_multiplier | number | default 4 | Reg-T day-trading buying-power multiplier for PDT accounts (Alpaca `multiplier`). |
| settlement_cycle_calendar_days | int | default 1 | Business days to settle equity trades; **1** under SEC 15c6-1. |
| pdt_min_equity | number | default 25000 | Equity threshold for Pattern Day Trader classification. |
| pdt_max_day_trades | int | default 3 | Day trades in rolling 5 business days that trigger PDT. |
| extended_hours_enabled | bool | default false | Whether the desk may route pre/post-market orders. |
| default_currency | string | default `USD` | Account currency. |
| today | date | simulated now | The desk's reference date; every derived clock/date is computed against it. |

### Clock
The real market-session clock (Alpaca `GET /v2/clock`). It is a live projection, not user-editable.
| field | type | description |
|---|---|---|
| timestamp | datetime | Current simulated timestamp. |
| is_open | bool | Whether the market is currently in a regular session. |
| next_open | datetime | Start of the next regular session (9:30 ET). |
| next_close | datetime | End of the next regular session (16:00 ET) |
| session_hours | object | Regular / extended session open-close for today. |
| holiday_calendar | list | US market holidays feeding is_open/next_open. |

### Asset
A reference record for one tradable equity (Alpaca `GET /v2/assets/{symbol}`).
| field | type | description |
|---|---|---|
| id | uuid | Asset id. |
| symbol | string | Ticker (e.g. `AAPL`). |
| name | string | Company name. |
| exchange | string | Listing venue (e.g. `NASDAQ`, `NYSE`, `ARCA`). |
| asset_class | string | `us_equity`. |
| tradable | bool | Whether the desk may route buy/sell orders on it. |
| marginable | bool | Whether it qualifies for margin (Reg T). |
| shortable | bool | Whether client may short it. |
| status | string | `active` / `inactive`. |
| price | string | Simulated current market price used to work fills. |
| bid | string | Simulated best bid. |
| ask | string | Simulated best ask. |

### Account
The desk's portfolio projection and margin posture (Alpaca `GET /v2/account`). Read-only projection computed from positions + cash.
| field | type | description |
|---|---|---|
| id | uuid | Account id (stable). |
| account_number | string | Brokerage account number (`ASPY...`). |
| status | string | `ACTIVE` / `ACCOUNT_UPDATED` / etc. |
| currency | string | `USD`. |
| cash | string | Net settle cash. |
| portfolio_value | string | equity incl. position value. |
| equity | string | `portfolio_value - maintenance_margin` post-debit. |
| long_market_value | string | Market value of long positions. |
| short_market_value | string | Market value of short positions (absolute). |
| buying_power | string | General buying power (`cash + multiplier*maintenance excess`). |
| regt_buying_power | string | Reg-T buying power (`cash + marginable equity`). |
| daytrading_buying_power | string | PDT buying power (4× maintenance excess when flagged). |
| non_marginable_buying_power | string | Cash-only. |
| initial_margin | string | Required initial margin. |
| maintenance_margin | string | Required maintenance margin. |
| sma | string | Special Memorandum Account. |
| multiplier | string | The account's buying-power multiplier. |
| pattern_day_trader | bool | PDT flagged. |
| trading_blocked | bool | Orders blocked. |
| transfers_blocked | bool | Transfers blocked. |
| account_blocked | bool | Full block. |
| trade_suspended_by_pat | bool | Trading restricted to closing transactions (PDT). |
| shorting_enabled | bool | Shorts allowed. |
| daytrade_count | int | Day trades in the rolling 5-business-day window. |
| created_at | datetime | Account open date. |
| last_equity | string | Prior session equity (settled). |

### Order
The desk's central state machine — an instruction to trade (Alpaca `POST/GET /v2/orders`).
| field | type | description |
|---|---|---|
| id | uuid | Order id. |
| client_order_id | uuid | Idempotency key supplied by the desk. |
| created_at / updated_at / submitted_at / filled_at / canceled_at / expired_at / failed_at / replaced_at | datetime|null | State timestamps. |
| replaced_by / replaces | uuid|null | Links for the replace chain. |
| asset_id / symbol / asset_class | string | Security identity. |
| qty | string|null | Target quantity (required except for notional market buys). |
| notional | string|null | Dollar amount (notional-only market buy). |
| filled_qty | string | Quantity that has filled. |
| filled_avg_price | string | VWAP of fills, string. |
| order_class | string | `simple` / `bracket` / `oco` / `oto`. |
| order_type | string | `market`, `limit`, `stop`, `stop_limit`, `trailing_stop`. |
| type | string | Per-leg type (mirrors order_type for simple). |
| side | string | `buy` / `sell` (sell may be long or short). |
| time_in_force | string | `day`, `gtc`, `opg`, `cls`, `ioc`, `fok`. |
| limit_price / stop_price / trail_price / trail_percent | string|null | Price parameters by type. |
| extended_hours | bool | Route outside 9:30–16:00 ET. |
| legs | list|null | Nested legs for bracket orders. |
| status | string | See State & Rules lifecycle. |
| fail_message | string | Reason on `failed` / `rejected`. |
| hwm / lmt_price | string|null | Trailing-stop bookkeeping. |
| execution_venue | string|null | Where the fill executed (ICS simulation label). |

### Execution
One fill produced by an order; the atomic trade that the clearing house nets.
| field | type | description |
|---|---|---|
| id | uuid | Execution id. |
| order_id | uuid | Parent order. |
| symbol | string | Ticker. |
| side | string | `buy` / `sell`. |
| qty | string | Quantity filled in this execution. |
| price | string | Execution price (string). |
| trade_value | string | `qty*price` in USD. |
| transaction_fee | string | Exchange/exec fee. |
| net_amount | string | Trade value plus/minus fees and estimated commission. |
| execution_time | datetime | Time of fill. |
| average_fill_price | string | Order cumulative VWAP after this execution. |

### Position
Open quantity + cost basis in each symbol (Alpaca `GET /v2/positions`).
| field | type | description |
|---|---|---|
| asset_id / symbol / exchange / asset_class | string | Security identity. |
| avg_entry_price | string | Average cost basis (string). |
| qty | string | Current quantity. |
| side | string | `long` / `short`. |
| market_value | string | `qty × current price`. |
| cost_basis | string | Original basis. |
| unrealized_pl | string | `market_value − cost_basis`. |
| unrealized_plpc | string | Percentage form. |
| unrealized_intraday_pl | string | vs prior close. |
| unrealized_intraday_plpc | string | % form. |
| current_price | string | Live mark. |
| lastday_price | string | Prior close. |
| change_today | string | Day change. |
| qty_available | string | Quantity free to trade. |
| bought_avg_price / bought_date | string/date | When/how longs were bought. |
| sells_avg_price / sells_date | string/date | When/how shorts were sold. |
| is_closing | bool | Terminal closed-marker on a zeroed position. |

### Settlement
The T+1 clearing-and-settlement record netted against the NSCC counterparty; the desk's counterparty ledger.
| field | type | description |
|---|---|---|
| id | uuid | Settlement id. |
| trade_date | date | Execution date (T). |
| settle_date | date | `trade_date + 1` business day under SEC 15c6-1. |
| symbol / side | string | Trade identity. |
| quantity | string | Net shares due. |
| amount | string | Cash due (credit for sales, debit for buys). |
| status | string | `pending` → `settled` (or `failed` on a delivery exception). |
| settled_at | datetime|null | When the clearing house settled it. |
| counterparty | string | `NSCC` (clearing counterparty) |

### CashTransaction
The account cash ledger.
| field | type | description |
|---|---|---|
| id | uuid | Transaction id. |
| type | string | `trade_buy`, `trade_sell`, `dividend`, `split_adjustment`, `fee`, `margin_interest`, `initial_deposit`. |
| symbol / asset_id | string|null | Related security. |
| amount | string | Signed value in USD. |
| trade_date / settle_date | date|null | For trade-derived rows. |
| recorded_at | datetime | Ledger time. |
| available_after | string | Account `cash` after the post. |

### CorporateAction
An issuer/depository announcement the desk must apply to positions and cash.
| field | type | description |
|---|---|---|
| id | uuid | Action id. |
| symbol | string | Ticker. |
| type | string | `dividend`, `split`, `name_change`, `merger`. |
| amount | string|null | Cash per share (dividend) or split ratio `old:new`. |
| ex_date | date | Ex-dividend/ex-split date. |
| record_date | date | Record date. |
| pay_date | date | Payment/effective date. |
| status | string | `announced` → `applied` (pay_date reached). |
| description | string | Free-text. |

### Deadline
Derived dated-obligation row (never stored; computed against `DeskProfile.today`).
| field | type | description |
|---|---|---|
| deadline_id | string | Stable derived id. |
| kind | string | `settlement_due`, `pdt_window`, `margin_call`, `ex_date`, `pay_date`, `sell_to_cover`. |
| subject_type / subject_id | string | Owning record (settlement/position/action). |
| due_at | date | When the obligation lands. |
| days_remaining | int | `due_at − today`. |
| status | string | `due`, `due_soon`, `overdue`, `satisfied`. |
| consequence | string | Margin call, buying-power lock, cash crediting. |

### ReferenceTable
Shipped controlled vocabularies (see Reference Data).

## 4. Tools
22 tools. Representative excluded Alpaca operations: `PATCH /v2/account`-style account updates (accounts aren't mutated via the trade API), portfolio-history reporting, `GET /v2/activities` detail pages, crypto/IKBR endpoints, and the trailing-stop `trail_offset`-margin variants — all redundant or peripheral to the core lifecycle. Every listed tool either discovers a valid identifier, advances core state, verifies an effect, or provides the necessary recovery path.

**Discovery / context**
1. `get_desk_profile` — load desk identity, settlement cycle, PDT thresholds, multiplier, `today`. *(params: none → DeskProfile)*
2. `get_clock` — return whether the market is open, next open/close, and the holiday calendar; gates `create_order` session rules. *(→ Clock)*
3. `get_reference_data` — resolve enum tables. *(param: `table` → ReferenceTable rows)*
4. `get_account` — return the account projection (cash, buying power, PDT posture, daytrade_count). *(→ Account)*

**Asset discovery**
5. `search_assets` — find a tradable symbol. *(params: `status`, `asset_class`, `exchange`, `symbol` → Asset[])*
6. `get_asset` — read one asset incl. tradable/marginable/shortable/price used by `create_order` validation and fill pricing. *(param: `symbol_or_asset_id` → Asset)*

**Order lifecycle (execution)**
7. `create_order` — place an order; validates tradability, session, TIF, price, buying power and PDT, returns the order (immediately `accepted`, then worked to fill/reject). *(params: `symbol`, `qty` (or `notional`), `side`, `time_in_force` (default `day`), `type` (default `market`), `limit_price`, `stop_price`, `trail_price`, `trail_percent`, `client_order_id`, `extended_hours` → Order)*. Errors: `42110000` market closed; `42210000` invalid symbol; `40312000` insufficient buying power; `40310000` account restricted.
8. `get_order` — read one order with full state + fills. *(param: `order_id` | `client_order_id` → Order)*
9. `list_orders` — queue/audit view. *(params: `status`, `side`, `symbol`, `after`, `until`, `limit` → Order[])*
10. `cancel_order` — cancel an open `new/partially_filled/accepted` order; returns the order in `canceled`. *(param: `order_id` → Order)*
11. `cancel_all_orders` — cancel all open orders; returns array of canceled Orders.
12. `replace_order` — change qty/limit/stop/trail while an order is open; closes the old order (`replaced`) and opens a successor linked by `replaced_by`/`replaces`. *(params: `order_id`, `qty`, `limit_price`, `stop_price`, `trail_price`, `trail_percent` → Order)*
13. `list_executions` — the fills ledger for audit and trade-compare. *(params: `order_id`, `symbol`, `from`, `to`, `limit` → Execution[])*

**Positions**
14. `get_position` — read one open position with P&L and `qty_available`. *(param: `symbol` → Position | `4042` none)*
15. `list_positions` — portfolio view; ids feed `close_position`. *(→ Position[])*
16. `close_position` — liquidate an open position by market order; sets `is_closing` and nets to zero. *(param: `symbol` → Order)*

**Clearing & settlement / cash**
17. `list_settlements` — show pending/settled T+1 nets by trade date or status; the counterparty reconciliation view. *(params: `status`, `trade_date_from`, `trade_date_to` → Settlement[])*
18. `list_cash_transactions` — the cash ledger, including dividend credits. *(params: `type`, `from`, `to` → CashTransaction[])*

**Corporate actions**
19. `list_corporate_actions` — inbound issuer/depository announcements to apply (by symbol/type/status). *(params: `symbol`, `type`, `status` → CorporateAction[])*
20. `apply_corporate_action` — apply an action (on/after its ex/pay date): multiply position qty and rebase `avg_entry_price` on a split, credit cash on a dividend, rename symbol. *(param: `corporate_action_id` → CorporateAction)*

**Compliance / deadlines**
21. `list_deadlines` — the derived dated-obligation inventory. *(params: `kind`, `due_from`, `due_to`, `status`, `horizon_days` → Deadline[])*
22. `check_compliance` — desk-wide rule sweep: validates settlement, PDT windows, margin calls, holdings delivery and account blocks, with citations and remedies. *(params: `as_of_date` → violations[])*

## 5. State & Rules

**Market session (Clock).** Regular session is 9:30–16:00 ET on weekdays excluding US market holidays. `market`/`day`/`gtc` orders submitted when closed reject with `42110000` unless `extended_hours=true`. `opg` fills at open crossing; `cls` at closing; `ioc` and `fok` cancel any unfilled remainder immediately.

**Order lifecycle.** `new → accepted → (partially_filled) → filled`; shelved branch `accepted → done_for_day`; terminal `canceled`, `expired`, `rejected`, `failed` (with `fail_message`); replace path `accepted/partially_filled → replaced` linking to the successor. A `gtc` order that reaches its 90-day desk horizon `expired`.

**Fill model.** A market buy fills at the asset's current `ask`, a sell at the current `bid` (simulated deterministic feed, small per-trade price movement from prior close). A limit buy fills only if `ask ≤ limit_price`; a sell only if `bid ≥ limit_price`; otherwise a day limit order is `done_for_day` and a `gtc` limit stays open. Stop/stop-limit orders trigger (and are converted to market/limit) only when the mark crosses the stop. IOC/FOK validate full-fill feasibility first.

**T+1 settlement (SEC 15c6-1).** Every execution creates a `Settlement` with `settle_date = next_business_day(trade_date)`. Until settled, sale proceeds are **unavailable** (Reg-T hold) and buy debits reduce `cash` at execution even though settlement is pending. `list_settlements`/`check_compliance` reconcile the `NSCC` net; a short delivery or cash shortfall marks a settlement `failed` and flags a margin/maintenance call.

**Buying power & margin (Reg T / FINRA).** At order entry the desk prevents over-extension:
- `regt_buying_power = cash + marginable_equity`;
- `daytrading_buying_power = 4 × (equity − maintenance_margin)` when flagged;
- `buying_power` combines intraday margin leverage.
A `buy` order is rejected `40312000` if `notional` exceeds the applicable buying power. A `sell` to close a short is disallowed unless the asset is `marginable` and `shorting_enabled`.

**Pattern Day Trader (FINRA).** Count `day trades` (round-trip same-symbol buy+sell in one session). If `daytrade_count > 3` within the rolling 5 business days, the account becomes `pattern_day_trader`. If `equity < $25,000`, `trade_suspended_by_pat=true`: only **closing transactions** are accepted and buying power uses the PDT multiplier — these restrictions lift once equity recovers above threshold (the trade-suspension deadline is a derived inventory item).

**Positions.** A fill opens or adjusts a matching long/short position: `avg_entry_price` recomputes on buys, `qty_available` reduces on opening trades. A sell exceeding long quantity flips/extends the short. `close_position` nets to zero and marks `is_closing`.

**Corporate actions.** `dividend`: on `pay_date` credit `amount × shares` held on `record_date` as a CashTransaction; `apply_corporate_action` fails before `ex_date`. `split` (e.g. `2:1`): on `ex_date` multiply position `qty`, divide `avg_entry_price` by ratio, and write a `split_adjustment` cash row (zero value). `symbol` updates on `name_change`.

**Deadline inventory (derived against `today`).** Kinds and consequences:
- `settlement_due` — pending T+1 settlement; consequence: sale proceeds locked from buying power so `regt_buying_power` understates `cash`.
- `pdt_window` — the 5-business-day day-trade window; consequence: reclassification and trade suspension when triggered.
- `margin_call` — equity below maintenance margin; consequence: `trading_blocked` until topped up.
- `ex_date` / `pay_date` — pending corporate actions; consequence: cash credit or position adjustment pending application.
- `sell_to_cover` — short position requiring delivery coverage; consequence: `settlement failed` + margin call.

Errors follow Alpaca's envelope: a non-2xx HTTP status with a `{"code": <int>, "message": <string>, "description": <string>}` body.

## 6. Reference Data
Ships ~12 tables, 10–20 rows each, aligned to Alpaca enums:
- `order_statuses`: `new, partall y_filled, filled, done_for_day, canceled, expired, replaced, pending_cancel, pending_replace, accepted, pending_new, accepted_for_bidding, rejected, suspended, stopped`.
- `time_in_force`: `day, gtc, opg, cls, ioc, fok`.
- `order_types`: `market, limit, stop, stop_limit, trailing_stop`.
- `order_sides`: `buy, sell`.
- `order_classes`: `simple, bracket, oco, oto`.
- `asset_classes`: `us_equity`.
- `asset_status`: `active, inactive`.
- `exchanges`: `NYSE, NASDAQ, ARCA, AMEX, BATS, IEX`.
- `account_status`: `ONBOARDING, SUBMISSION_FAILED, SUBMITTED, ACCOUNT_UPDATED, APPROVAL_PENDING, ACTIVE, REJECTED, CLOSED`.
- `corporate_action_types`: `dividend, split, name_change, merger`.
- `cash_transaction_types`: `trade_buy, trade_sell, dividend, split_adjustment, fee, margin_interest, initial_deposit`.
- `settlement_status`: `pending, settled, failed`.
- `sample_symbols` (tradable universe seed, ~18 rows): `AAPL, MSFT, GOOGL, AMZN, NVDA, META, TSLA, JPM, V, DIS, NFLX, AMD, INTC, F, KO, T, BA, ORCL` each with name, exchange, `tradable/marginable/shortable` flags and a seed closing price.

## 7. Response Examples
All JSON uses Alpaca conventions: **order objects camelCase**, **account/position/settlement snake_case**, **quantities and prices as strings**, **lists returned as bare JSON arrays**, timestamps ISO 8601.

**create_order — a filled market buy (success)**
```json
{
  "id": "61e69015-8549-4bfd-b9c3-01e75843f47d",
  "client_order_id": "904837e3-3b76-47ec-b432-046db621571b",
  "created_at": "2024-06-03T13:30:00Z",
  "updated_at": "2024-06-03T13:30:01Z",
  "submitted_at": "2024-06-03T13:30:00Z",
  "filled_at": "2024-06-03T13:30:01Z",
  "expired_at": null,
  "canceled_at": null,
  "failed_at": null,
  "replaced_at": null,
  "replaced_by": null,
  "replaces": null,
  "asset_id": "b0b6dd9d-8b9b-48a9-ba46-b9d26906e69f",
  "symbol": "AAPL",
  "asset_class": "us_equity",
  "notional": null,
  "qty": "10",
  "filled_qty": "10",
  "filled_avg_price": "194.03",
  "order_class": "simple",
  "order_type": "market",
  "type": "market",
  "side": "buy",
  "time_in_force": "day",
  "limit_price": null,
  "stop_price": null,
  "trail_price": null,
  "trail_percent": null,
  "extended_hours": false,
  "legs": null,
  "status": "filled",
  "fail_message": "",
  "execution_venue": "ICS"
}
```

**list_orders (list envelope — a bare JSON array)** returns the same object shape; a two-item excerpt:
```json
[
  { "id": "…f47d", "symbol": "AAPL", "side": "buy", "status": "filled", "filled_avg_price": "194.03" },
  { "id": "…9c2a", "symbol": "MSFT", "side": "sell", "time_in_force": "day", "status": "canceled", "canceled_at": "2024-06-03T15:02:00Z" }
]
```

**get_account (projection)**
```json
{
  "id": "e2cd5b78-5b5a-4b1a-9d14-0027e3eaa000",
  "account_number": "ASPYUKNL6M1F7",
  "status": "ACTIVE",
  "currency": "USD",
  "cash": "21824.25",
  "portfolio_value": "306344.14",
  "equity": "306344.14",
  "long_market_value": "284519.89",
  "short_market_value": "0.00",
  "buying_power": "284519.89",
  "regt_buying_power": "101852.42",
  "daytrading_buying_power": "0.00",
  "non_marginable_buying_power": "21824.25",
  "initial_margin": "20384.38",
  "maintenance_margin": "15288.29",
  "sma": "101852.42",
  "multiplier": "4",
  "pattern_day_trader": false,
  "trading_blocked": false,
  "transfers_blocked": false,
  "account_blocked": false,
  "trade_suspended_by_pat": false,
  "shorting_enabled": true,
  "daytrade_count": 1,
  "created_at": "2022-10-11T00:00:00Z",
  "last_equity": "302998.30"
}
```

**Corporate action — a cash dividend credit after `apply_corporate_action`**
```json
{
  "id": "79f1d3ca-9b61-47a0-b2d1-7a2bdee90111",
  "symbol": "KO",
  "type": "dividend",
  "amount": "0.485",
  "ex_date": "2024-11-27",
  "record_date": "2024-11-29",
  "pay_date": "2024-12-13",
  "status": "applied",
  "description": "Q4 2024 regular cash dividend"
}
```

**Error envelope (Alpaca convention)** — insufficient buying power on a buy order:
```json
{
  "code": 40312000,
  "message": "insufficient buying power",
  "description": "Unable to process order. The specified quantity and price would exceed the account's available buying power."
}
```

**list_deadlines (derived dated-obligation inventory)** — excerpt in the deadline shape shared across all desks:
```json
[
  {
    "deadline_id": "set-0001",
    "kind": "settlement_due",
    "subject_type": "settlement",
    "subject_id": "8d2a…c1",
    "trade_date": "2024-06-03",
    "due_at": "2024-06-04",
    "days_remaining": 1,
    "status": "due_soon",
    "consequence": "Sale proceeds remain unavailable to Reg-T buying power until this settles."
  }
]
```
**check_compliance** returns a list of violations, each `{ "subject_type", "subject_id", "rule", "level": "error"|"warning", "detail", "remedy", "citation" }`.