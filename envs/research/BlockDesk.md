# BlockDesk — Institutional Order Lifecycle Simulation

## 1. Direction
BlockDesk fills the **finance-domain state-machine gap**: no existing environment models an institutional order lifecycle as an ordered state machine with hidden execution-algo mechanics. It is a counterpart to MainlineOracle (pure inductive logic) and SignalBreak (cryptanalysis) — a world where the agent must discover procedural constraints (pre-trade compliance, state-gated operations), infer a hidden execution algorithm from the fill stream, and navigate the provisional-until-settled trap of T+1 settlement.

## 2. Overview
The agent plays an execution trader at a buy-side firm. A portfolio manager has decided to buy a large block (e.g. 50,000 shares of MSFT). The agent must carry this **parent order** through the full lifecycle: stage it in the OMS, release it through pre-trade compliance, route child slices to a venue under a chosen execution algorithm, collect fills over simulated time, allocate the executed shares to sub-accounts, affirm the trade with the counterparty, and finally settle it at T+1 to vest legal ownership. The environment simulates a **market clock** that the agent advances in ticks. The core hidden mechanic is the **execution algorithm** — TWAP, VWAP, or POV — which shapes how the parent gets filled slice by slice as the agent calls `route_order` and `advance_clock`. The agent must infer which algo is running to decide whether to adjust pace, change slices, or accept the fill stream. A post-trade outcome metric (average fill price vs. arrival price) is computed at settlement but never returned mid-stream — the agent only sees fills, quotes, and remaining quantity.

## 3. Entities

### 3.1 `ParentOrder`
The large institutional order that must be worked over time.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `order_id` | string | unique, read-only, set on creation | auto-generated | Unique identifier for this parent order. |
| `symbol` | string | one of the reference stock symbols | — | Ticker being traded (e.g. "MSFT", "AAPL"). |
| `side` | string | "BUY" or "SELL" | — | Direction of the order. |
| `total_quantity` | integer | 10,000–500,000 | — | Total number of shares the parent order represents. |
| `limit_price` | float | optional, > 0 | null | Price limit; if set, child orders will not execute above (buy) or below (sell) this price. |
| `arrival_price` | float | read-only, set on `stage_order` | — | The midpoint quote at the time the order was staged. Used to compute post-trade slippage. |
| `ord_status` | string | see OrdStatus enum below | "New" | FIX OrdStatus (tag 39): "New", "PartiallyFilled", "Filled", "Rejected", "Canceled". |
| `filled_quantity` | integer | 0 <= filled <= total | 0 | Cumulative shares filled across all child slices. |
| `leaves_quantity` | integer | total - filled | total_quantity | Remaining shares to fill. |
| `avg_fill_price` | float | read-only, computed as total_notional / filled_quantity | 0.0 | Volume-weighted average price of all fills so far. |
| `total_notional` | float | read-only | 0.0 | Sum of (fill_price * fill_quantity) for all fills. |
| `is_staged` | boolean | default False | False | Whether the order has been staged in the OMS. |
| `is_released` | boolean | default False | False | Whether the order has passed compliance and is released for trading. |
| `is_allocated` | boolean | default False | False | Whether fills have been allocated to sub-accounts. |
| `is_affirmed` | boolean | default False | False | Whether the trade has been affirmed with the counterparty. |
| `is_settled` | boolean | default False | False | Whether settlement has completed (T+1). |
| `compliance_reject_reason` | string or null | set only when status becomes "Rejected" | null | Reason if compliance check fails (e.g. "fat_finger", "restricted_symbol", "concentration_limit"). |
| `execution_algo` | string | "TWAP", "VWAP", or "POV" | randomly chosen on `release_order` | The hidden algo assigned at release time. Not exposed to the agent; must be inferred. |
| `algo_params` | dict | internal, not exposed | — | For TWAP: slice_count, interval_ticks. For VWAP: volume_curve (hidden). For POV: participation_rate. |
| `trade_date` | integer | set on `stage_order` | current tick | The trade date (tick epoch). |

**OrdStatus enum**: `"New"` → `"PartiallyFilled"` → `"Filled"` (terminal). Also `"Rejected"` and `"Canceled"` (terminal, from compliance failure or cancel).

### 3.2 `ChildOrder`
A single slice of the parent sent to a venue.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `child_id` | string | unique | auto-generated | Identifier for this child order. |
| `parent_id` | string | foreign key to ParentOrder | — | Which parent this belongs to. |
| `quantity` | integer | > 0 | — | Number of shares in this slice. |
| `venue` | string | one of the venue codes | — | Destination venue code (e.g. "NYSE", "NASDAQ", "BATS", "ARCX"). |
| `status` | string | "Working", "Filled", "PartiallyFilled", "Rejected" | "Working" | Current state of the child. |
| `filled_quantity` | integer | 0 <= filled <= quantity | 0 | How many shares of this child have filled so far. |
| `avg_fill_price` | float | read-only | null | Average price of fills on this child order. |
| `created_at` | integer | read-only | current tick | The tick at which this child was routed. |

### 3.4 `Fill`
An individual execution (a trade) on a child order.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `fill_id` | string | unique | auto-generated | Fill identifier. |
| `child_id` | string | foreign key to ChildOrder | — | Which child this fill belongs to. |
| `parent_id` | string | foreign key to ParentOrder | — | Which parent this fill belongs to. |
| `quantity` | integer | > 0 | — | Shares filled in this execution. |
| `price` | float | > 0 | — | Price at which this fill executed. |
| `tick` | integer | read-only | current tick | The tick at which the fill occurred. |

### 3.5 `Position`
The firm's current holdings and cash position.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `symbol` | string | primary key | — | Stock symbol. |
| `settled_shares` | integer | >= 0 | 0 | Shares that have legally settled (T+1). |
| `unsettled_shares` | integer | >= 0 | 0 | Shares that have filled but not yet settled (same-day). |
| `settled_cash` | float | — | 0.0 | Cash available to withdraw (from settled trades). |
| `unsettled_cash` | float | — | 0.0 | Cash committed to unsettled purchases (non-withdrawable). |
| `total_shares` | integer | settled + unsettled | 0 | Convenience sum. |
| `total_cash` | float | settled + unsettled | 0.0 | Convenience sum. |

### 3.6 `MarketClock`
The simulated time dimension.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `current_tick` | integer | >= 0 | 0 | The current time tick. Each tick represents ~5 minutes of market time. |
| `ticks_per_day` | integer | fixed | 78 | 6.5-hour trading day at 5 min/tick = 78 ticks. |
| `current_day` | integer | 0 | 0 | Trading day counter (trade_date). |
| `is_market_open` | boolean | depends on tick | True | Whether the market is currently accepting orders. |
| `time_label` | string | derived | "09:30" | Human-readable time label for the current tick. |

### 3.7 `ExecutionAlgo` (hidden — internal only, not exposed as an entity the agent can query)
Internal state that governs how fills materialize over time.

| Field | Type | Description |
|---|---|---|
| `algo_type` | string | "TWAP", "VWAP", or "POV" |
| `slice_schedule` | list[int] | Pre-computed or live-computed quantities per tick interval. |
| `current_slice_index` | int | Which slice in the schedule is next. |
| `interval_ticks` | int | Number of ticks between slices (TWAP: 1–3 ticks; VWAP: dynamic; POV: per-tick). |
| `volume_curve` | list[float] | Hidden intraday volume proportion per tick (for VWAP). |
| `participation_rate` | float | Fixed % of simulated live market volume (for POV, e.g. 0.10 = 10%). |

### 3.8 `Venue`
A trading destination where child orders can be routed.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `venue_code` | string | unique code | — | Short code: "NYSE", "NASDAQ", "BATS", "ARCX". |
| `name` | string | — | — | Full exchange name. |
| `is_active` | boolean | — | True | Whether the venue is accepting orders. |
| `latency_bps` | float | — | — | Notional cost penalty in bps for routing here (simulated). |

### 3.9 `Allocation`
A post-trade split of fills to a sub-account.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `allocation_id` | string | unique | auto-generated | Allocation identifier. |
| `parent_id` | string | foreign key to ParentOrder | — | Which parent this allocation is for. |
| `account_code` | string | one of the reference sub-accounts | — | Sub-account receiving shares (e.g. "FUND-A", "FUND-B"). |
| `shares` | integer | > 0 | — | Number of shares allocated to this account. |
| `is_affirmed` | boolean | — | False | Whether this allocation has been affirmed. |

## 4. Tools

### 4.1 `stage_order(symbol, side, quantity, limit_price=None)`
Stage a new parent order in the OMS.

**Parameters**:
- `symbol` (string, required) — Stock ticker.
- `side` (string, required) — "BUY" or "SELL".
- `quantity` (integer, required) — Number of shares (must be between 1,000 and 500,000).
- `limit_price` (float, optional, default null) — Price limit for the order.

**Behavior**:
Creates a new ParentOrder with ord_status="New", sets the arrival_price to the simulated current quote midpoint for that symbol, and sets is_staged=True. The order is now visible as "staged" but cannot be routed yet.

**Return**: `{ "order_id": str, "symbol": str, "side": str, "quantity": int, "arrival_price": float, "ord_status": "New", "is_staged": True }`

**Failures**:
- If symbol is not in the reference stock list → returns `{"error": "unknown_symbol", "message": "Symbol XYZ is not in the reference universe."}`. State unchanged.
- If quantity < 1,000 or > 500,000 → returns `{"error": "invalid_quantity", "message": "Quantity must be between 1,000 and 500,000."}`. State unchanged.
- If side is not "BUY" or "SELL" → returns `{"error": "invalid_side", "message": "Side must be BUY or SELL."}`. State unchanged.

### 4.2 `release_order(order_id)`
Pass the staged order through pre-trade compliance checks and release it for execution.

**Parameters**:
- `order_id` (string, required) — The parent order to release.

**Behavior**:
Checks that the order is staged. Runs pre-trade compliance: fat-finger check (is quantity > 10% of the symbol's average daily volume? If so, reject with "fat_finger"), restricted-list check (some symbols are restricted for buy-side; if the symbol is on the restricted list, reject with "restricted_symbol"). If compliance passes, sets is_released=True and internally assigns a random execution algo (TWAP, VWAP, or POV). The assigned algo is NOT returned to the agent. If the order has a limit_price, it is recorded for later price checks.

**Return**: `{ "order_id": str, "ord_status": "New", "is_released": True, "compliance": "passed", "message": "Order released for execution." }`

**Failures**:
- If order_id does not exist → `{"error": "not_found"}`. State unchanged.
- If order is not staged → `{"error": "not_staged", "message": "Order must be staged before release."}`. State unchanged.
- If already released → `{"error": "already_released", "message": "Order is already released."}`. State unchanged.
- If compliance fails fat-finger → `{"error": "compliance_rejected", "reason": "fat_finger", "message": "Order quantity exceeds 10% of ADV. Flagged as potential fat-finger error. Stage a smaller order."}`. Order ord_status becomes "Rejected". Terminal state.
- If compliance fails restricted symbol → `{"error": "compliance_rejected", "reason": "restricted_symbol", "message": "Symbol is on the restricted trading list."}`. Order ord_status becomes "Rejected". Terminal state.

### 4.3 `route_order(order_id, venue, quantity)`
Route a child slice of the parent order to a specific venue.

**Parameters**:
- `order_id` (string, required) — The parent order.
- `venue` (string, required) — Venue code from the reference venues.
- `quantity` (integer, required) — Size of this child slice (must be > 0 and <= leaves_quantity).

**Behavior**:
Preconditions: (a) the parent must be released (is_released=True); (b) the parent must not be "Filled" or "Rejected" or "Canceled"; (c) the market must be open; (d) if a limit_price was set, the simulated best-ask (for buys) must be <= limit_price (otherwise the child is rejected at the venue). If all preconditions pass, a ChildOrder is created with status="Working". The child is NOT filled immediately — it enters the venue's order book and will fill over future ticks as `advance_clock` is called (governed by the hidden algo).

**Return**: `{ "child_id": str, "order_id": str, "venue": str, "quantity": int, "status": "Working", "filled_quantity": 0, "message": "Child order working." }`

**Failures**:
- Precondition violations:
  - Not released → `{"error": "not_released", "message": "Order must be released before routing."}`. State unchanged.
  - Already filled/canceled/rejected → `{"error": "order_terminal"}`. State unchanged.
  - Market closed → `{"error": "market_closed", "message": "Cannot route when market is closed."}`. State unchanged.
  - Price limit breached → `{"error": "price_limit_exceeded", "message": "Current market price exceeds the order's limit price."}`. Child rejected; parent continues.
- Invalid venue → `{"error": "invalid_venue"}`. State unchanged.
- quantity > leaves_quantity → `{"error": "exceeds_remaining"}`. State unchanged.

### 4.4 `report_fills(order_id)`
Poll for fills that have occurred since the last check.

**Parameters**:
- `order_id` (string, required) — The parent order.

**Behavior**:
Returns all Fill objects for the given parent that have occurred up to the current tick, grouped by child. Does NOT mark fills as "read" — calling it twice returns the same fills if no new ticks have passed. This is the agent's window into how the algo is pacing execution.

**Return**: `{ "order_id": str, "ord_status": str, "filled_quantity": int, "leaves_quantity": int, "avg_fill_price": float, "fills": [ { "fill_id": str, "child_id": str, "quantity": int, "price": float, "tick": int }, ... ] }`

**Failures**: None (always succeeds for valid order_id, returns empty fills list).

### 4.5 `allocate(order_id, allocations)`
Split the filled shares across sub-accounts post-execution.

**Parameters**:
- `order_id` (string, required) — The parent order.
- `allocations` (list of dict, required) — Each dict: `{"account_code": str, "shares": int}`. Sum of shares must equal the parent's filled_quantity exactly.

**Behavior**:
Precondition: parent must have ord_status="Filled" (fully filled). Must not already be allocated. Creates Allocation entities for each account_code. Sets is_allocated=True.

**Return**: `{ "order_id": str, "is_allocated": True, "allocations": [{"account_code": str, "shares": int}, ...] }`

**Failures**:
- Order not fully filled → `{"error": "not_filled", "message": "Cannot allocate until order is fully filled."}`. State unchanged.
- Already allocated → `{"error": "already_allocated"}`. State unchanged.
- Sum of allocation shares != filled_quantity → `{"error": "allocation_mismatch", "message": "Allocation shares must sum to the filled quantity."}`. State unchanged.
- Invalid account_code → `{"error": "invalid_account"}`. State unchanged.

### 4.6 `affirm(order_id)`
Affirm the trade details with the counterparty.

**Parameters**:
- `order_id` (string, required) — The parent order.

**Behavior**:
Precondition: order must be allocated (is_allocated=True). Simulates the DTCC affirmation process. Sets is_affirmed=True on the parent and all its allocations.

**Return**: `{ "order_id": str, "is_affirmed": True, "message": "Trade affirmed." }`

**Failures**:
- Not allocated → `{"error": "not_allocated", "message": "Must allocate before affirming."}`. State unchanged.
- Already affirmed → `{"error": "already_affirmed"}`. State unchanged.

### 4.7 `settle(order_id)`
Settle the trade at T+1, vesting legal ownership.

**Parameters**:
- `order_id` (string, required) — The parent order.

**Behavior**:
Precondition: order must be affirmed (is_affirmed=True) AND the current tick must be at or past the settlement date (trade_date + 1 day in ticks, i.e. trade_date + 78 ticks — the next day's open). If the clock is at trade_date (same day), settlement is refused — the agent must call `advance_clock` past the settlement threshold. On success, transfers shares from unsettled to settled in the Position, making the cash settled and withdrawable. Sets is_settled=True. Computes and returns the final outcome metric: slippage = avg_fill_price vs. arrival_price (in bps).

**Return**: `{ "order_id": str, "is_settled": True, "symbol": str, "filled_quantity": int, "avg_fill_price": float, "arrival_price": float, "slippage_bps": float, "total_cost": float, "settlement_date": int, "message": "Trade settled." }`

**Failures**:
- Not affirmed → `{"error": "not_affirmed", "message": "Must affirm before settling."}`. State unchanged.
- Already settled → `{"error": "already_settled"}`. State unchanged.
- Clock not yet at T+1 → `{"error": "too_early", "message": "Settlement is T+1. Advance the clock to the next trading day."}`. State unchanged.

### 4.8 `get_position(symbol=None)`
Query current position and cash balances.

**Parameters**:
- `symbol` (string, optional, default null) — If provided, returns position for that symbol only; otherwise returns all positions.

**Behavior**:
Returns the Position state for the requested symbol(s). This is where the **provisional-until-settled** trap lives: before settlement, unsettled_shares > 0 and unsettled_cash > 0 but settled_shares and settled_cash remain unchanged. The agent sees shares in the position but they are not yet legally owned; cash has been deducted but is not yet withdrawable.

**Return**: `{ "positions": [ { "symbol": str, "settled_shares": int, "unsettled_shares": int, "total_shares": int, "settled_cash": float, "unsettled_cash": float, "total_cash": float }, ... ] }`

**Failures**: None.

### 4.9 `advance_clock(ticks)`
Advance the simulated market clock forward.

**Parameters**:
- `ticks` (integer, required, 1–78) — Number of ticks to advance (each tick = ~5 min market time). Must be positive and cannot exceed 78 in a single call.

**Behavior**:
Advances the market clock by the specified number of ticks. For each tick advanced, the environment:
1. Checks all working ChildOrders and, according to the hidden algo, may produce fills.
2. Updates ParentOrder ord_status (to PartiallyFilled or Filled) as fills accumulate.
3. Updates the simulated quote prices (random walk around the arrival price with slight drift).
4. If the clock passes beyond market close (tick >= 78 in a day), the market closes; routing is refused until the next day. The clock automatically rolls to the next trading day at tick 0 and day+1.
5. At the open of the next trading day (tick 78 → tick 0, day+1), any fills from the previous day become eligible for settlement (T+1).

**Return**: `{ "current_tick": int, "current_day": int, "time_label": str, "is_market_open": bool, "fills_this_interval": int, "message": "Clock advanced N ticks." }`

**Failures**:
- ticks < 1 or > 78 → `{"error": "invalid_ticks", "message": "Ticks must be between 1 and 78."}`. State unchanged.

## 5. Hidden Mechanics

### 5.1 Rules (State-Gated Behavior)

#### R1. Staged → Released → Routed (Pre-Trade Compliance Gate)
**What is hidden**: A freshly `stage_order`d order cannot be routed. The agent must know to call `release_order` first. If they call `route_order` on a non-released order, it is refused with an explanatory message. Additionally, `release_order` itself embeds compliance checks — a fat-finger rule (quantity > 10% of the symbol's ADV triggers rejection) and a restricted-symbol rule — that the agent must discover through failed attempts.

**How discovered**: The agent calls `route_order` immediately after `stage_order`, without calling `release_order`. The environment returns `{"error": "not_released", "message": "Order must be released before routing."}`. The agent then tries `release_order` and either succeeds or, if the order is too large or the symbol restricted, receives a compliance rejection describing the rule.

**Consequence**: The agent learns the OMS workflow: orders follow Staged → Released → Working states. A compliance failure is terminal — the agent must `stage_order` again with different parameters (smaller size or different symbol). This is an interaction-complexity element spanning at least two calls.

#### R2. Fill-Only-After-Allocation → Allocate → Affirm → Settle
**What is hidden**: After the parent is fully filled, the agent cannot skip straight to `settle`. The trade must pass through three post-trade stages in order: (1) `allocate` the fills to sub-accounts, (2) `affirm` the trade details with the counterparty, (3) `settle` at T+1. Calling `settle` before `allocate` or `affirm` returns a refusal. Calling `allocate` before the order is fully filled also returns a refusal.

**How discovered**: The agent gets the order to Filled status, then calls `settle` directly. The environment returns `{"error": "not_affirmed"}` (or `"not_allocated"` depending on what was missed). The agent then tries `allocate`, which works, then calls `settle` again and gets `{"error": "not_affirmed"}`. The agent calls `affirm`, then `settle` — and now faces the clock barrier (settlement requires T+1).

**Consequence**: The agent learns the post-trade sequence. This spans 3–5 calls (allocate, affirm, advance_clock, settle, get_position to verify) and reveals the full trade lifecycle.

#### R3. Settlement Requires T+1 (The Stale-State Trap)
**What is hidden**: Even after all fills are collected and the trade is affirmed, `settle` fails if the clock is still on trade date. The agent must `advance_clock` past the settlement threshold (trade_date + 78 ticks = next day's open). Until then, `get_position` shows the shares and cash as *unsettled* — the agent sees them in the position but they are not legally owned; cash is deducted but non-withdrawable.

**How discovered**: After a successful `affirm`, the agent calls `settle` on the same day. Refused with `{"error": "too_early", "message": "Settlement is T+1. Advance the clock to the next trading day."}`. The agent calls `get_position` and sees `unsettled_shares > 0` but `settled_shares = 0`. The agent calls `advance_clock(78)` to move to the next day, then `settle` succeeds.

**Consequence**: The agent internalizes that position data is *provisional* until settlement. This is a multi-call trap spanning execution, clock advancement, position query, and settlement — at least 4 calls.

### 5.2 Constraints (Shared Budgets and Accumulating Limits)

#### C1. The Execution Algorithm Shapes the Fill Stream (Delayed-Effect Discovery)
**What is hidden**: When `release_order` succeeds, the environment randomly assigns one of three execution algorithms (TWAP, VWAP, POV) to the parent. The agent is NOT told which one. As the agent repeatedly calls `route_order` + `advance_clock`, the fill stream reveals the algo's signature pattern:

- **TWAP**: fills arrive in equal-sized slices at regular intervals (e.g. every 2 ticks, ~5,000 shares each). Predictable, clock-like. If the agent routes a child of size X, and the algo expects Y per interval, only Y fills each tick regardless of X — extra quantity carries over. The agent sees: `[5000, 5000, 5000, ...]` at equal tick gaps.

- **VWAP**: fill sizes vary following a hidden U-shaped intraday volume curve. Early ticks (market open) and late ticks (market close) produce larger fills; midday ticks produce smaller fills. The agent sees: `[8000, 3000, 2000, 2000, 5000, 7000]` — the pattern mirrors the simulated volume profile.

- **POV**: fills are a fixed percentage (e.g. 10%) of a simulated "market volume" that varies per tick. The agent sees fills that rise and fall with market activity, but as a constant fraction. If the agent routes a child that is larger than the POV slice, only the POV amount fills; the rest queues.

**How discovered**: The agent routes a child order, advances the clock 1–3 ticks, calls `report_fills`, and examines the quantity-per-tick pattern. After 5–10 ticks of data, the signature is distinguishable:
- Const-equal slices → TWAP.
- U-shaped variation → VWAP.
- Variable but proportional to a hidden volume curve → POV.
The agent can also test by routing a very large child vs. a small child and observing whether the fill rate per tick changes (POV changes with market volume, TWAP is fixed).

**Consequence**: The agent must choose a strategy based on the inferred algo. If TWAP: the agent knows exactly when the order will complete and can plan accordingly. If VWAP: the agent should route larger children at open/close. If POV: the agent can accelerate completion by routing during high-volume ticks (which they can detect by comparing fill sizes across ticks). This is the central exploratory challenge — it spans 5–15 calls (multiple route+advance+report cycles) to identify.

#### C2. Cumulative Fill Budget Per Venue
**What is hidden**: Each venue has a hidden daily fill capacity (simulating each venue's liquidity for that stock). Once the total fill quantity routed to a venue exceeds its capacity, subsequent child orders to that venue fill at reduced rates or not at all (simulating liquidity depletion). The capacities are proportional to the reference data's venue market shares (e.g. NYSE ~25%, NASDAQ ~25%, BATS ~20%, ARCX ~15%).

**How discovered**: The agent routes several large children to a single venue, gets good fills initially, then observes that fills slow or stop on that venue while other venues continue to fill normally. The agent tests by switching venues and seeing fills resume.

**Consequence**: The agent learns to diversify routing across venues. This is a multi-call discovery (5+ calls) that interacts with C1 — the algo's slice generation must be balanced across venues to achieve full fill.

#### C3. Market Hours Constraint
**What is hidden**: The market operates 6.5 hours (78 ticks) per day. If the agent does not fill the order before the close, routing stops. The agent must either finish before close or wait until the next day (advance_clock through the close).

**How discovered**: The agent advances the clock past tick 78. The next `route_order` call returns `{"error": "market_closed"}`. Advancing more ticks rolls to the next day.

**Consequence**: The agent must manage the order's completion within the trading day(s). This interacts with C1 — the algo's pace may not complete a large order in one day (especially POV at low participation rates), forcing the agent to decide whether to adjust the algo (impossible — fixed at release) or accept carry-over to day 2 where the fill patterns resume.

## 6. Reference Data

### 6.1 Stock Universe

| Symbol | Company | Price | ADV (shares) | Market Cap |
|---|---|---|---|---|
| AAPL | Apple Inc. | 198.50 | 55,000,000 | Mega |
| MSFT | Microsoft Corp. | 425.20 | 25,000,000 | Mega |
| GOOGL | Alphabet Inc. | 175.30 | 30,000,000 | Mega |
| AMZN | Amazon.com Inc. | 185.00 | 40,000,000 | Mega |
| NVDA | NVIDIA Corp. | 880.00 | 50,000,000 | Mega |
| TSLA | Tesla Inc. | 245.60 | 100,000,000 | Mega |
| JPM | JPMorgan Chase | 195.00 | 8,000,000 | Large |
| V | Visa Inc. | 275.00 | 10,000,000 | Large |
| UNH | UnitedHealth Group | 530.00 | 4,000,000 | Large |
| XOM | Exxon Mobil Corp. | 115.00 | 15,000,000 | Large |
| COST | Costco Wholesale | 720.00 | 2,500,000 | Large |
| NKE | Nike Inc. | 95.00 | 12,000,000 | Large |
| MCD | McDonald's Corp. | 290.00 | 3,500,000 | Large |
| DIS | Walt Disney Co. | 110.00 | 14,000,000 | Large |
| CRM | Salesforce Inc. | 280.00 | 7,000,000 | Large |
| INTC | Intel Corp. | 42.00 | 30,000,000 | Large |
| AMD | Advanced Micro Devices | 165.00 | 35,000,000 | Large |
| BA | Boeing Co. | 185.00 | 6,000,000 | Large |
| WMT | Walmart Inc. | 168.00 | 7,500,000 | Large |
| PG | Procter & Gamble | 165.00 | 5,000,000 | Large |

### 6.2 Venues

| Code | Name | Market Share % | Latency bps |
|---|---|---|---|
| NYSE | New York Stock Exchange | 25% | 0.1 |
| NASDAQ | NASDAQ | 25% | 0.1 |
| BATS | Cboe BZX Exchange | 20% | 0.2 |
| ARCX | NYSE Arca | 18% | 0.2 |
| IEX | IEX Exchange | 4% | 0.3 |
| MEMX | Members Exchange | 5% | 0.3 |
| EDGX | Cboe EDGX Exchange | 3% | 0.3 |

### 6.3 Sub-Accounts (for allocation)

| Account Code | Description |
|---|---|
| FUND-A | Large Cap Growth Fund |
| FUND-B | Core Equity Fund |
| FUND-C | Technology Sector Fund |
| FUND-D | Dividend Income Fund |
| SEP-ACCT | Separate Account Alpha |
| SMA-01 | SMA Client 01 |
| SMA-02 | SMA Client 02 |

### 6.4 VWAP Intraday Volume Curve (per tick, normalized)
Hidden profile used by the VWAP algo. Each tick's proportion of total daily volume.

| Tick Range | Time | Volume % of Day |
|---|---|---|
| 0–5 | 09:30–09:55 (Open) | 15% (3% per tick) |
| 6–15 | 09:55–10:45 | 20% (2% per tick) |
| 16–35 | 10:45–12:25 (Midday) | 15% (0.75% per tick) |
| 36–40 | 12:25–12:50 (Lunch trough) | 5% (1% per tick) |
| 41–55 | 12:50–14:20 | 15% (1% per tick) |
| 56–65 | 14:20–15:10 | 15% (1.5% per tick) |
| 66–72 | 15:10–15:50 (Close ramp) | 10% (≈1.67% per tick) |
| 73–77 | 15:50–16:00 (Close/MOC) | 5% (1% per tick) |

### 6.5 Restricted Symbols (for compliance)
`["GME", "AMC", "BB", "PLTR"]` — These symbols are on the firm's restricted trading list and `release_order` will reject orders for them.

### 6.6 Default Algo Parameters (hidden — used by environment, not exposed)

| Algo | Parameter | Value |
|---|---|---|
| TWAP | slice_interval_ticks | 2 |
| TWAP | slice_size | parent_quantity / (duration_ticks / 2) |
| VWAP | volume_curve | from §6.4 above |
| VWAP | min_slice | 500 shares |
| POV | participation_rate | 0.10 (10%) |
| POV | min_slice | 100 shares |
| POV | max_slice | 15,000 shares |

### 6.7 Quote Simulation Parameters
Arrival price = the reference price from §6.1. Subsequent ticks: price follows a geometric random walk with zero drift and 0.15% tick-to-tick volatility (≈20 bps per tick standard deviation), simulating typical intraday noise. The bid-ask spread is fixed at $0.02 per share for all stocks.