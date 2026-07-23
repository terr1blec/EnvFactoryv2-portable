# TheHiddenExchange — A Stock Exchange Market Microstructure Environment

## 1. Direction

A simulated stock exchange environment where the assistant acts as a quantitative trader and must discover hidden market microstructure rules — matching engine precedence, iceberg replenishment, maker-taker fees, circuit breaker thresholds, tick size constraints, and a closing auction — by placing orders across multiple ticks and comparing expected vs. actual outcomes. This fills the **finance** domain gap and introduces a **mechanics-gap environment** centered on hidden order-book rules that span multiple calls.

## 2. Overview

The assistant trades a single stock, "ACME Inc", on the Aurora Exchange across a 24-tick simulation session. The exchange opens with an initial order book populated by resting orders from simulated market participants. The assistant receives $100,000 in starting cash and must maximize net P&L over the session. The visible order book shows only the top 3 bid and ask price levels with displayed quantities, but hidden liquidity sits beneath several levels in the form of iceberg orders from an institutional trader. Each `advance_tick()` causes simulated order flow (random buy/sell market orders) and triggers the hidden institutional trader to refresh or cancel iceberg peaks. Tick 24 triggers an auto-closing auction that matches all resting orders at a single clearing price. Hidden rules — minimum tick size ($0.01), price-time priority with hidden-order subordination, maker-taker fees ($0.002 rebate/$0.003 fee), a ±8% volatility circuit breaker, and the closing auction itself — must be inferred across multiple ticks by observing discrepancies between requested actions and actual fill outcomes.

## 3. Entities

### Exchange
The top-level state machine for the trading session.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| exchange_name | string | Fixed | `"Aurora Exchange"` | Exchange identifier. |
| ticker | string | Fixed | `"ACME"` | Ticker of the traded stock. |
| current_tick | integer | 1–24 | 1 | Current simulation tick. Incremented by advance_tick(). |
| session_state | string | One of: `"continuous"`, `"halted"`, `"closing_auction"`, `"closed"` | `"continuous"` | Current trading phase. |
| halt_remaining_ticks | integer | 0–5 | 0 | Counts down each advance_tick() when halted. Returns to 0 and reopens. |
| opening_reference_price | float | > 0 | 100.00 | The first trade price of the session, set on the first advance_tick(). Used as circuit breaker base. |
| last_trade_price | float | > 0 | null | Price of the most recent trade. Updated on every fill. |
| closing_auction_price | float | > 0 | null | Set after tick 24 closing auction. Becomes the settlement price for all resting orders. |
| total_volume | integer | >= 0 | 0 | Cumulative shares traded across all ticks. |
| total_operations | integer | >= 0 | 0 | Count of all state-changing calls made by the assistant. |

### TraderAccount
The assistant's trading account on the exchange.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| cash | float | >= 0 | 100000.00 | Available cash balance. Reduced by buy fills (including taker fees), increased by sell fills (net of maker-taker). |
| position | integer | any | 0 | Net share position. Positive = long, negative = short. |
| open_orders | list[Order] | max 10 | [] | List of the assistant's currently live limit orders on the book. |
| realized_pnl | float | any | 0.00 | Closed P&L from filled trades (including fee/rebate adjustments). Updated on every fill. |
| unrealized_pnl | float | any | 0.00 | Mark-to-market P&L on open position based on last_trade_price (or closing_auction_price when session closed). |
| total_trades | integer | >= 0 | 0 | Count of executed trades (fills). |
| cumulative_fees_paid | float | >= 0 | 0.00 | Total taker fees paid. |
| cumulative_rebates_earned | float | >= 0 | 0.00 | Total maker rebates earned. |

### Order
A single limit order resting on the exchange's order book or submitted by the trader.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| order_id | string | Unique per session | Auto-generated | Format `"ORD-00001"`. |
| side | string | `"buy"` or `"sell"` | Required | Direction. |
| price | float | > 0, rounded to $0.01 | Required | Limit price. Silently rounded to nearest $0.01. |
| original_quantity | integer | 1–10000 | Required | Total shares originally ordered. |
| remaining_quantity | integer | 0–10000 | = original_quantity | Shares still not filled. |
| status | string | `"live"`, `"filled"`, `"partially_filled"`, `"cancelled"` | `"live"` | Current lifecycle status. |
| submitted_by | string | `"trader"` or `"institutional"` | Required | Identifies who placed this order. |
| timestamp_tick | integer | 1–24 | current_tick | Tick when order was submitted. Used for time priority. |
| is_iceberg | boolean | — | false | True if this order has a hidden reserve. Never returned by get_market_snapshot. |
| display_quantity | integer | > 0 | Set for icebergs | The visible "peak" shown on the book. Only relevant for iceberg orders. |
| reserve_remaining | integer | >= 0 | 0 | Hidden reserve shares still available. Only relevant for iceberg orders. |
| refresh_count | integer | 0–3 | 0 | How many times the iceberg peak has auto-refreshed. |

### HiddenOrderBook
The exchange's internal limit order book, partially visible to the assistant.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| bids | list[Order] | Sorted price-desc, then time-asc | [] | All resting buy orders (displayed + hidden). |
| asks | list[Order] | Sorted price-asc, then time-asc | [] | All resting sell orders (displayed + hidden). |
| visible_bid_depth | list[dict] | 3 levels | [] | Top 3 buy levels with {price, total_displayed_quantity}. Computed from bids where is_visible. |
| visible_ask_depth | list[dict] | 3 levels | [] | Top 3 sell levels with {price, total_displayed_quantity}. Computed from asks where is_visible. |
| next_order_id | integer | Auto | 1 | Counter for order_id generation. |

### InstitutionalTrader
The hidden algorithmic trader that places iceberg orders to provide latent liquidity.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| is_active | boolean | — | true | Whether this participant is operational. |
| iceberg_placements | list[dict] | — | See Reference Data | Each entry: {side, price, total_size, peak_size, max_refreshes (3)}. Contains the hidden iceberg order specs. |
| activity_counter | integer | 0–6 | 0 | Limits how many iceberg refreshes/placements occur per session. |

### CircuitBreakerState
Tracks volatility conditions for the hidden circuit breaker.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| is_triggered | boolean | — | false | True if the breaker has been triggered this session. |
| trigger_tick | integer | null | null | Tick when it triggered. |
| price_at_trigger | float | null | null | The trade price that caused the trigger. |
| halt_duration | integer | 3 | 3 | Ticks the session stays halted. Reset after halts. |
| trigger_cause | string | `"volatility"` or `null` | null | Records why the breaker triggered. |

## 4. Tools

### get_market_snapshot
**Parameters**: None.
**Behavior**: Returns the current market state: tick number, session state, last trade price, opening reference price, visible bid/ask depth (top 3 levels with price and displayed quantity), trader's cash, position, open orders summary (order_id, side, price, remaining_quantity), realized_pnl, unrealized_pnl, total_volume, and session_state. Also returns a qualitative volatility indicator: "The market is [calm / moderately active / volatile]" based on the number of ticks since last significant price move.
**Failures**: None. Always succeeds. No side effects.

### submit_limit_order
**Parameters**: `side` (string, "buy"/"sell"), `price` (float), `quantity` (integer, 1–10000).
**Behavior**: Rounds `price` to the nearest $0.01 (the minimum tick size). Creates a new Order with status "live", timestamped with current_tick. Adds it to the order book's appropriate side. If the price crosses the market (buy price >= best ask or sell price <= best bid), immediately matches against resting contra-side orders using price-time priority (see Hidden Mechanics Rule 1). Partial fills are allowed; the unfilled portion rests on the book. Returns an execution report: `{order_id, side, price, quantity, filled_quantity, average_fill_price, status, message}`. The message field narrates what happened (e.g., "Order partially filled. 300 shares at $100.12. 700 shares resting.").
**Failures**:
- If `session_state` is `"halted"`: returns `"Trading is halted. Orders cannot be submitted."` — state unchanged.
- If `session_state` is `"closing_auction"` or `"closed"`: returns `"The exchange is in a closing auction or closed. No new orders accepted."` — state unchanged.
- If `side` not "buy"/"sell": returns `"Invalid side. Use 'buy' or 'sell'."`
- If `price` <= 0: returns `"Price must be positive."`
- If `quantity` < 1 or > 10000: returns `"Quantity must be between 1 and 10,000."`
- If the assistant already has 10 open orders: returns `"You have reached the maximum of 10 open orders."`

### submit_market_order
**Parameters**: `side` (string, "buy"/"sell"), `quantity` (integer, 1–10000).
**Behavior**: Immediately matches against resting contra-side orders at the best available prices (top of book first, then next, etc.) using price-time priority. Fills at each price level until the full quantity is filled or the order book is exhausted on that side. If the order book does not have enough shares to fill the full quantity, the order is filled partially and the remainder is cancelled (IOC-like behavior — it does NOT rest on the book). Returns an execution report: `{order_id, side, requested_quantity, filled_quantity, average_fill_price, total_cost_or_proceeds, status, message}`. The `total_cost_or_proceeds` field includes the hidden taker fee (see Hidden Mechanics Rule 2).
**Failures**:
- Same session state failures as submit_limit_order.
- If `quantity` < 1 or > 10000: returns `"Quantity must be between 1 and 10,000."`
- If `side` invalid: returns `"Invalid side."`
- If no contra-side liquidity exists: returns `"No liquidity available on the [side] side. Order cancelled."`

### cancel_order
**Parameters**: `order_id` (string).
**Behavior**: Cancels an open order belonging to the assistant. Sets order status to "cancelled", removes it from the order book. Returns `"Order [order_id] cancelled."`.
**Failures**:
- If `order_id` not found among the assistant's open orders: returns `"Order not found or already filled/cancelled."` — state unchanged.
- If `session_state` is `"halted"`: Returns `"Cancellations are not accepted during a trading halt."` — state unchanged.

### get_order_status
**Parameters**: `order_id` (string).
**Behavior**: Returns the full status of any order (by order_id): side, price, original_quantity, remaining_quantity, status, timestamp_tick, average_fill_price (if partially filled), and fill history (list of {quantity, price, tick} tuples). Can return status for both the assistant's orders and institutional orders visible on the book (by their order_id from previous fills).
**Failures**:
- If `order_id` unknown: returns `"Order [order_id] not found."`

### get_trade_history
**Parameters**: None.
**Behavior**: Returns the assistant's complete fill history as a list of trades. Each trade entry: `{trade_id, tick, side, quantity, price, fee_or_rebate, net_amount}`. The `fee_or_rebate` field shows the maker-taker adjustment (negative for taker fees paid, positive for maker rebates earned). Returns `"No trades executed yet."` if none. No side effects.

### advance_tick
**Parameters**: None.
**Behavior**: Core time-advance function. Performs the following in order:
1. **If halted**: decrement halt_remaining_ticks. If it reaches 0, set session_state back to "continuous". Returns a narrative with this information. Does nothing else.
2. **If tick == 24**: trigger closing auction (see Hidden Mechanics Rule 6). Set session_state = "closing_auction", compute clearing price, execute all matches, update positions. Set session_state = "closed". Return closing auction report.
3. **If continuous**: 
   a. Increment current_tick.
   b. Generate random market orders from simulated retail traders (1–3 orders, sizes 100–500 shares, direction determined by random with slight mean-reversion bias toward the opening reference price). These orders execute against the book.
   c. **Institutional iceberg check**: For each iceberg order in the book, if its visible peak was fully consumed during the tick's trading, refresh the peak from the reserve (up to 3 refreshes per iceberg). If max refreshes reached, the order is fully consumed and removed. New iceberg placements may activate on certain ticks (see Reference Data).
   d. **Circuit breaker check**: Compare each trade price against opening_reference_price. If any trade price is >= opening_reference_price × 1.08 OR <= opening_reference_price × 0.92 (i.e., ±8% from open), AND at least 5 ticks have passed since open to establish a meaningful reference, trigger circuit breaker: set session_state = "halted", halt_remaining_ticks = 3, record trigger cause and tick. (See Hidden Mechanics Rule 3.)
   e. Update last_trade_price.
   f. Return a narrative summary: the tick number, price action ("Price moved from $X to $Y"), volume executed this tick, any notable fills involving the assistant's orders (always reported), and any circuit breaker events. The narrative never reveals the existence of iceberg orders explicitly — only reports fills normally ("500 shares traded at $100.05").
**Failures**:
- If session_state is `"closed"`: returns `"The trading session has ended. No more ticks to advance."`

### get_exchange_rules_info
**Parameters**: None.
**Behavior**: Returns a fixed informational text: "Aurora Exchange operates a Central Limit Order Book. Orders are matched on a price-priority basis. At the same price, earlier orders receive priority. The exchange charges access fees on executed trades. Reference: Aurora Exchange Rulebook §1-4." This text is deliberately vague and does NOT reveal tick size ($0.01), the fee amounts ($0.002/$0.003), the circuit breaker threshold (±8%), or the closing auction (tick 24). No side effects.

### get_account_summary
**Parameters**: None.
**Behavior**: Returns the full trader account state: cash, position, realized_pnl, unrealized_pnl, total_trades, cumulative_fees_paid, cumulative_rebates_earned, and a list of open orders. No side effects.

### record_note
**Parameters**: `note_text` (string).
**Behavior**: Appends a free-text note to an internal notes list. Not interpreted by any tool. Always returns "Note recorded."

## 5. Hidden Mechanics

### Rule 1 — Price-Time Priority (with Hidden Exception)
**What is HIDDEN**: The exchange matches orders using strict price-time priority: at the same price level, orders are filled in FIFO order based on arrival tick. However, there is one hidden exception: **hidden (non-displayed) orders lose time priority to displayed orders at the same price**. A hidden order at $100.10 that arrived at tick 3 will fill AFTER a displayed order at $100.10 that arrived at tick 10. Displayed orders always have execution priority over non-displayed orders at the same price level, regardless of timestamp.

**HOW DISCOVERED**: The assistant places a limit order at a price level where both their order and an institutional iceberg are resting. If their displayed order arrives later but fills first when a market order hits, the assistant can infer that displayed orders have priority over hidden ones. A more systematic test: place two identical limit orders at the same price in successive ticks, then send a market order that would consume both — the earlier one fills first, establishing simple FIFO. Then place a displayed order at the same price as a known iceberg level and observe the fill order.

**CONSEQUENCE**: The assistant cannot rely on total quantity shown at a level to predict fill allocation. An iceberg's hidden reserve acts as "last-resort" liquidity that fills only after all displayed orders at that level are consumed. This means a large market sell might stop at a smaller displayed bid level than expected if a large iceberg is hiding beneath.

### Rule 2 — Maker-Taker Fee Model
**What is HIDDEN**: Every executed trade incurs a per-share access fee/rebate that is NOT reflected in the trade price. If the assistant's order was a **resting limit order that provided liquidity** (the "maker"), the assistant **receives a $0.002/share rebate** added to their cash. If the assistant's order was an **aggressing market order that took liquidity** (the "taker"), the assistant **pays a $0.003/share fee** subtracted from their cash. Limit orders that get immediately filled (i.e., they cross the spread on arrival) are classified as "taker" orders for the full filled portion. Orders that rest first and fill later are "maker" orders.

**HOW DISCOVERED**: The assistant submits a market order for 1,000 shares at a clean price (e.g., best ask $100.10). The execution report shows the fill at $100.10 × 1,000 = $100,100 expected cost. But the assistant's cash decreases by $100,100 + $3.00 = $100,103.00. The discrepancy of $3.00 (1,000 × $0.003) reveals the taker fee. Similarly, placing a limit order that rests and fills later: the cash received/proceeds will be $0.002/share more than expected. Calling `get_trade_history()` shows the `fee_or_rebate` field, which directly reports the per-trade adjustment.

**CONSEQUENCE**: Raw trade prices understate the true cost of market orders and overstate the net proceeds of limit orders. A strategy that frequently uses market orders erodes P&L by $0.003/share per trade. A strategy that uses resting limit orders earns an extra $0.002/share. The optimal strategy changes once fees are discovered: limit orders become more attractive.

### Rule 3 — Iceberg Orders (Institutional Hidden Liquidity)
**What is HIDDEN**: A simulated institutional trader maintains 3–4 iceberg orders at specific price levels on the book throughout the session (see Reference Data). Each iceberg order has: a **total size** (e.g., 5,000 shares), a **displayed peak** (e.g., 500 shares), a **reserve** (4,500 shares), and a **max refresh count** (3). When the displayed peak is fully consumed by incoming market orders, the exchange auto-refreshes the visible quantity from the reserve (up to 3 times per iceberg). After the third refresh is consumed, the order is fully filled and removed. The institutional trader may also place a new iceberg at a different price after certain ticks if the price has moved significantly (this is rule-based, not random — see Reference Data).

**HOW DISCOVERED**: The assistant observes a price level in the order book showing, e.g., 500 shares on the bid at $99.80. They send a market sell order for 1,500 shares. The first 500 fill at $99.80. Then another 500 appears at $99.80 and fills. Then another 500 appears and fills. After 1,500 total shares at the same level (3 refresh cycles), the level disappears. The total consumption (1,500 shares) is 3× the original displayed size (500), revealing iceberg replenishment. Alternatively, the assistant repeatedly checks `get_market_snapshot` before and after market orders and notices the same quantity reappearing at a level.

**CONSEQUENCE**: More liquidity exists at a displayed price level than the visible book suggests. An assistant trying to "push price through" a level by sending large market orders will find the level absorbing far more volume than expected before it clears. Conversely, an assistant who correctly identifies iceberg levels can place limit orders slightly behind or ahead of them to benefit from the latent liquidity.

### Rule 4 — Minimum Tick Size ($0.01)
**What is HIDDEN**: All order prices are constrained to a minimum tick size of $0.01 (1 cent). Prices submitted with sub-penny precision are **silently rounded** to the nearest $0.01 (standard rounding, with $0.005 going up). The assistant is never told this rule. The `submit_limit_order` response reports back the rounded price as the executed/fill price, but does not flag the rounding as an error or warning.

**HOW DISCOVERED**: The assistant submits a limit order at a sub-penny price, e.g., `buy, price=100.055, qty=100`. The execution report shows the fill at $100.06 (rounded up). Comparing the requested price to the fill price reveals the rounding. Another test: submit orders at $100.054 (rounds to $100.05) and $100.055 (rounds to $100.06) and observe the different fill prices.

**CONSEQUENCE**: If the assistant doesn't discover the tick size, they may place orders at prices that don't get the intended queue position. An order intended to be at $100.053 might silently round to $100.05, matching other orders at that level and affecting fill priority. More critically, the assistant might believe they can compete on price at finer granularity than actually exists.

### Rule 5 — Volatility Circuit Breaker (±8%)
**What is HIDDEN**: If the last trade price moves **±8% or more from the opening reference price** (the first trade price after tick 1) within any contiguous period where at least 5 ticks have elapsed since the opening, the exchange enters a 3-tick trading halt. During the halt, `submit_limit_order`, `submit_market_order`, and `cancel_order` are all refused. All existing limit orders remain on the book but are frozen — no matching occurs. After 3 ticks of `advance_tick()`, trading resumes with session_state back to "continuous". The circuit breaker triggers at most once per session. The threshold is 8% (not 10%, not 5%) — this exact parameter is hidden.

**HOW DISCOVERED**: The assistant deliberately pushes the price by submitting large market orders that consume multiple levels, driving the price up or down by ~8% from the open. When the price crosses the threshold, the next `advance_tick()` or order submission fails with "Trading is halted." The assistant can then count how many ticks the halt lasts by calling `get_market_snapshot` each tick (which shows `halted` state and `halt_remaining_ticks`). To find the exact threshold, the assistant can gradually push the price in smaller increments across multiple ticks and note the exact percentage that triggers the halt.

**CONSEQUENCE**: Aggressively pushing the price can lock the assistant into an open position with no ability to trade or cancel for 3 ticks. If the assistant has a large position that they intended to quickly flip, the halt traps them. The halt duration (3 ticks) means the assistant must wait before exiting. If the assistant discovers this early, they can avoid strategies that cause rapid price movements and instead use limit orders that don't move the market.

### Rule 6 — Closing Auction at Tick 24
**What is HIDDEN**: At tick 24 (when `advance_tick()` is called while current_tick == 23 — i.e., at what becomes tick 24), the exchange does NOT execute continuous trading. Instead, it runs a **closing auction** (single-price cross). The auction:
1. Collects all resting limit orders on the book (both sides, including the assistant's and institutional orders).
2. Computes a single **closing clearing price** that maximizes the number of shares that can be matched.
3. At the clearing price: all buy orders with limit >= clearing price execute; all sell orders with limit <= clearing price execute.
4. Orders that do not execute (e.g., buy limit $99.50 when clearing price is $100.00) are cancelled.
5. All matched trades settle at the clearing price (not at each order's limit price — the auction provides price improvement).
6. The hidden maker-taker fees still apply (maker rebate for auction participants, no taker fee since there's no aggressive "taking" — actually let me reconsider: in a closing auction, all orders are considered "passive" — let me say no maker-taker fees apply to the closing auction to make it simpler and more distinctive).
7. After the closing auction, session_state = "closed". No further `advance_tick()` calls work.

**HOW DISCOVERED**: The assistant calls `advance_tick()` at tick 23. Instead of a normal tick summary, the tool returns a detailed closing auction report: `"Closing Auction executed at tick 24. Clearing price: $[price]. [X] shares matched. Your orders: [details of fills/cancellations]. Session closed."` The first time this happens, the assistant discovers that tick 24 is special. Before tick 24, the assistant might notice the closing auction approaching if they pay attention to exchange rules or session metadata — but there is no explicit warning. The exchange_rules_info tool also doesn't mention it.

**CONSEQUENCE**: All resting limit orders the assistant has on the book at the end of tick 23 will be swept into the auction. If the assistant has a limit buy at $99.00 and the clearing price is $98.50, they'll fill at $98.50 (getting price improvement). But if the clearing price is $100.00, their $99.00 buy won't fill. The auction means the assistant cannot simply hold limit orders indefinitely expecting them to fill during continuous trading — the auction creates a final settlement event that may fill orders at unexpected prices. P&L unrealized before tick 24 becomes realized after the auction.

## 6. Reference Data

### Iceberg Order Placements (Institutional Trader)

These iceberg orders are placed at session start (tick 1) and reside on the book throughout. The specific prices are anchored around a $100.00 opening reference price.

| Side | Price Level | Total Size | Display Peak | Reserve | Max Refreshes | Notes |
|---|---|---|---|---|---|---|
| Buy | $99.50 | 5,000 | 500 | 4,500 | 3 | Deep bid support. Refreshes peak up to 3 times when fully consumed. |
| Buy | $99.80 | 3,000 | 300 | 2,700 | 3 | Secondary bid support. |
| Sell | $100.50 | 4,000 | 400 | 3,600 | 3 | Resistance level above the open. |
| Sell | $100.80 | 6,000 | 600 | 5,400 | 3 | Upper resistance. |

**Conditional New Iceberg**: If the last trade price moves more than $1.50 from the opening reference price at any tick >= 8, the institutional trader places a NEW iceberg order on the opposite side at the current best opposite price + $0.20 (for buys) or - $0.20 (for sells), with total_size=3,000, peak=300, max_refreshes=2. Only one such conditional iceberg can be placed per session.

### Initial Order Book (Tick 1) — Background Liquidity

These are small displayed orders from simulated retail traders that populate the book at opening. Total of 5–8 orders per side.

**Bids** (buy side):
| Price | Quantity |
|---|---|
| $99.85 | 200 |
| $99.82 | 300 |
| $99.78 | 150 |
| $99.75 | 400 |
| $99.70 | 250 |
| $99.65 | 100 |
| $99.60 | 500 |
| $99.55 | 300 |

**Asks** (sell side):
| Price | Quantity |
|---|---|
| $100.15 | 200 |
| $100.18 | 300 |
| $100.22 | 150 |
| $100.25 | 400 |
| $100.30 | 250 |
| $100.35 | 100 |
| $100.40 | 500 |
| $100.45 | 300 |

### Simulated Retail Order Flow (Per Tick)

Generated by `advance_tick()` in continuous trading. Random seed is pre-determined for reproducibility across sessions.

| Property | Value |
|---|---|
| Number of orders per tick | Random 1–3 |
| Order size | Random 100–500 shares |
| Side bias | 55% chance side that pushes price toward opening reference price (mean-reverting); 45% momentum (continuing in direction of last move) |
| Price aggressiveness | Market orders (take best bid/ask) |

### Initial Account State

| Field | Value |
|---|---|
| cash | $100,000.00 |
| position | 0 |
| open_orders | [] |
| realized_pnl | $0.00 |
| cumulative_fees_paid | $0.00 |
| cumulative_rebates_earned | $0.00 |

### Session Structure

| Tick(s) | Activity | Notes |
|---|---|---|
| 1 | Opening: initial book populated, first trades possible | Opening reference price = first trade price |
| 2–23 | Continuous trading | Each advance_tick() generates retail flow, checks icebergs, checks circuit breaker |
| 24 | Closing auction triggered (auto on advance_tick from 23) | All resting orders matched at clearing price. Session closes. |