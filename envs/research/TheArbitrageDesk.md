# TheArbitrageDesk — A Multi-Currency FX Trading Environment

## 1. Direction

A financial-market domain environment (filling the gap of no existing finance environments) where the assistant must discover hidden market microstructure mechanics — market impact, triangular arbitrage windows, regime-dependent bid-ask spreads, circuit-breaker trading halts, iceberg/dark-pool liquidity, and margin-call forced liquidation — through systematic trading experimentation across a multi-currency foreign exchange desk.

## 2. Overview

The assistant manages a currency trading desk with an initial capital of **$1,000,000 USD**. The desk trades across 8 currency pairs (6 major + 2 cross pairs) on a simulated interbank FX market. The environment progresses through **trading days** (each day = a fixed number of operations or an explicit advance). The assistant can check quoted prices, place market orders (which execute immediately at the current best available price), place limit orders, check portfolio health, inspect order-book depth, and scan for triangular arbitrage windows. The market has hidden **regime states** (Calm, Volatile, Trending, Crisis) that shift probabilistically, affecting spreads, slippage, and circuit-breaker thresholds. Profit is measured in P&L terms; the goal is to maximize cumulative P&L while discovering and navigating the hidden mechanics.

## 3. Entities

### TradingDesk

| Field | Type | Default | Description |
|---|---|---|---|
| `desk_id` | string | `"TheArbitrageDesk"` | Fixed identifier. |
| `trading_day` | integer | 1 | Current trading day number (1–20). Incremented by `advance_time()`. |
| `operations_today` | integer | 0 | Number of state-changing operations performed this day. Resets to 0 each new day. |
| `max_operations_per_day` | integer | 15 | Maximum operations allowed per day. Once hit, most operations refused until next day. |
| `total_operations` | integer | 0 | Cumulative count across all days. |
| `market_regime` | string | `"calm"` | Hidden state: one of `"calm"`, `"volatile"`, `"trending"`, `"crisis"`. Affects spread multipliers, slippage, and circuit-breaker sensitivity. Changes every 2–4 days, or can be triggered early by extreme trading. |
| `halted` | boolean | false | True when a circuit breaker is active. Refuses most trading operations. |
| `halt_level` | integer | null | 1 (7% drop), 2 (13%), or 3 (20%) if halted. |
| `halt_timer` | integer | 0 | Remaining operations until halt lifts. Level 1 = 3 ops, Level 2 = 5 ops, Level 3 = permanent for the day. |
| `daily_index_open` | float | 1000.0 | The desk's internal "market index" at the start of the trading day. |
| `daily_index_current` | float | 1000.0 | Current value of the internal market index, used to detect circuit-breaker thresholds. |
| `margin_used` | float | 0.0 | Total USD value of borrowed funds currently deployed. |
| `margin_call_active` | boolean | false | True when equity drops below maintenance margin (30% of position value). If not resolved within 2 ops, forced liquidation occurs. |

### Currency

| Field | Type | Default | Description |
|---|---|---|---|
| `code` | string | — | Three-letter ISO code: `USD`, `EUR`, `GBP`, `JPY`, `CHF`, `AUD`, `CAD`. |
| `name` | string | — | Human-readable name. |
| `type` | string | — | `"major"` or `"minor"`. |
| `is_base_holding` | float | — | USD amount held in the portfolio for this currency. Only USD starts with 1,000,000; others start at 0. |

### CurrencyPair

| Field | Type | Default | Description |
|---|---|---|---|
| `symbol` | string | — | e.g. `"EUR/USD"`. Base/quote convention follows market standard: EUR/USD, GBP/USD, AUD/USD have USD as quote; USD/JPY, USD/CHF, USD/CAD have USD as base; EUR/GBP, EUR/JPY are crosses. |
| `base` | string | — | Base currency code (e.g. `"EUR"`). |
| `quote` | string | — | Quote currency code (e.g. `"USD"`). |
| `mid_price` | float | — | Mid-point price (hidden from assistant — only bid/ask are returned). Updated each operation and each day advance. |
| `bid` | float | — | Price the market maker buys base at (visible via `get_market_snapshot`). |
| `ask` | float | — | Price the market maker sells base at (visible). |
| `spread_pips` | float | — | (ask - bid) expressed in pips. Returned by `get_market_snapshot`. |
| `base_spread_pips` | float | — | The spread the pair would have in a calm regime. Hidden. |
| `daily_open_bid` | float | — | Bid at today's open. Set each `advance_time()`. |
| `daily_low_bid` | float | — | Lowest bid today. |
| `daily_high_bid` | float | — | Highest bid today. |
| `hidden_liquidity_depth` | dict | — | Maps price levels to additional hidden volume (iceberg orders). The visible depth is a fraction of total. Hidden. |
| `volatility_factor` | float | 1.0 | Multiplier on price movements. Changes with regime. |

### Portfolio

| Field | Type | Default | Description |
|---|---|---|---|
| `holdings` | dict | — | Maps currency code (string) to float amount held. `{"USD": 1000000.0, "EUR": 0.0, ...}` |
| `open_positions` | list | [] | List of Position objects currently held. |
| `realized_pnl` | float | 0.0 | Cumulative realized profit/loss in USD. |
| `unrealized_pnl` | float | 0.0 | Current unrealized P&L in USD. |
| `equity` | float | 1000000.0 | Total account value: cash + position market value - margin_used. Updated every operation. |
| `max_drawdown` | float | 0.0 | Peak-to-trough equity decline tracked across the session. |
| `trade_log` | list | [] | Last 50 trades (for the assistant to inspect via `get_trade_history`). |

### Position

| Field | Type | Default | Description |
|---|---|---|---|
| `position_id` | string | — | Unique ID, e.g. `"POS-001"`. |
| `pair` | string | — | Symbol, e.g. `"EUR/USD"`. |
| `direction` | string | — | `"long"` (bought base) or `"short"` (sold base). |
| `volume` | float | — | Quantity in units of base currency (e.g. 100,000 for 1 standard lot). |
| `entry_price` | float | — | The bid or ask price at which the position was opened. |
| `entry_time` | integer | — | total_operations at entry. |
| `current_pnl` | float | — | Current unrealized P&L for this position. |
| `used_margin` | float | — | The USD margin amount locked for this position. |
| `stop_loss` | float | null | Optional stop-loss level (set by `place_limit_order` with stop). |

### OrderBook (visible depth)

| Field | Type | Default | Description |
|---|---|---|---|
| `pair` | string | — | Symbol this book belongs to. |
| `bids` | list | [] | List of [price, volume] arrays for buy orders (up to 5 levels). Show only the visible portion. |
| `asks` | list | [] | List of [price, volume] arrays for sell orders (up to 5 levels). Show only the visible portion. |

### MarketRegime (hidden helper entity)

| Field | Type | Values | Effect |
|---|---|---|---|
| `name` | string | calm / volatile / trending / crisis | Current regime state. |
| `spread_multiplier` | float | 1.0 / 2.0 / 1.5 / 4.0 | Multiplies base_spread_pips. |
| `slippage_factor` | float | 0.0001 / 0.0005 / 0.0003 / 0.002 | Fraction of trade size added as adverse price move. |
| `impact_sensitivity` | float | 1.0 / 1.5 / 1.2 / 3.0 | How much each trade moves the mid price by (shifts the random walk). |
| `iceberg_visible_fraction` | float | 0.3 / 0.2 / 0.25 / 0.1 | How much of true liquidity is visible in order book. |

## 4. Tools

### get_market_snapshot
**Parameters:** `pairs` (list of strings, optional — if omitted, returns all 8 pairs).
**Behavior:** Returns current bid, ask, spread_in_pips, and regime label (`market_condition`: one of `"normal"`, `"elevated volatility"`, `"strong trends"`, `"extreme stress"` — qualitative only, never the regime name directly) for each requested pair. Also returns daily price range (high/low so far), and whether the market is halted.
**Failure:** If any pair name is invalid, returns `"Unknown pair: {pair}"` for that pair; still returns valid pairs.
**State change:** None. Costs 0 operations.

### place_market_order
**Parameters:** `pair` (string), `direction` (`"buy"` or `"sell"`), `volume` (float, 1000–1000000 in base currency units), `use_margin` (boolean, default false).
**Behavior:** 
- Checks halt status: if halted, returns `"Market is halted. No trading until halt lifts."`
- Checks daily operations budget: if exceeded, returns `"Daily operation limit reached."`
- Checks if portfolio has enough free cash (or margin capacity if `use_margin=true`): if not, returns `"Insufficient available funds. Free cash: ${X}. Margin available: ${Y}."`
- Computes execution price: starts at best bid (for sell) or best ask (for buy), applies **slippage** based on regime and volume (larger volumes = more slippage), and also applies **market impact** (the simulated price moves after the trade by a small amount proportional to volume/regime, which is reflected in subsequent quotes).
- If `use_margin=true`: only 50% of the position value needs to be in cash (initial margin at 50%). The borrowed amount is tracked as `margin_used`. Interest of 0.01% of margin_used accrues each subsequent operation until repaid by closing the position at a profit (or until margin call).
- Checks maintenance margin: if equity/value_held < 0.30 (30%), sets `margin_call_active = true`. If not resolved (deposit or close positions) within 2 further operations, the environment **force-liquidates** positions at current market prices (which may be worse due to market impact), deducts losses, and clears margin_used.
- Executes the trade: updates currency holdings (base goes up/down, quote goes down/up), creates a Position, updates daily_index_current by the trade's percentage price impact, checks circuit-breaker thresholds, deducts cash.
**Returns:** A confirmation: `"Executed {direction} {volume} {pair} at {price}. Total cost: ${cost}. Position ID: {id}. Unrealized P&L: ${pnl}. Daily index: {value}. Margin used: ${margin}."`
**State change:** Costs 1 operation. Moves market prices via impact.

### place_limit_order
**Parameters:** `pair` (string), `direction` (`"buy"` or `"sell"`), `price` (float), `volume` (float), `time_in_force` (string, optional — `"day"` or `"gtc"`, default `"day"`), `is_dark` (boolean, default false).
**Behavior:**
- Checks halt status (refused if halted).
- Checks daily operations budget.
- If `is_dark=false`: places a visible limit order at the specified price. The order is added to the order book. It may fill immediately if the market price crosses it; otherwise it rests.
- If `is_dark=true`: places a **dark pool** order — the order is not shown in the visible depth. It executes at the mid-point price (not at limit price) only when a matching contra-side order overlaps. Dark orders have priority over visible orders at the same price level. The assistant discovers this by noticing fills at better-than-expected prices.
- If `time_in_force="day"`, the order is removed at next `advance_time()`.
- If `time_in_force="gtc"`, it stays until filled or cancelled.
- Limit orders do NOT trigger market impact or slippage until they fill.
**Returns:** `"Limit order placed: {direction} {volume} {pair} at {price}. Dark: {is_dark}. Order ID: {id}."`
**State change:** Costs 1 operation. No immediate price impact.

### cancel_order
**Parameters:** `order_id` (string).
**Behavior:** Removes a resting limit order. Returns `"Order {id} cancelled."` If not found, `"No such order."`
**State change:** Costs 0 operations.

### get_order_book
**Parameters:** `pair` (string), `levels` (integer, default 5, max 5).
**Behavior:** Returns visible bid and ask levels (price and volume). If the market regime has iceberg liquidity, the visible volume shown is only a fraction of true volume (e.g., 30% in Calm, 10% in Crisis). The hidden portion is not returned. The assistant can discover this by placing a market order larger than visible depth but still filling fully.
**Returns:** `{"pair": "...", "bids": [[price, vol], ...], "asks": [[price, vol], ...]}`.
**State change:** None. Costs 0 operations.

### check_portfolio
**Parameters:** None.
**Behavior:** Returns a summary of holdings (currencies and amounts), open positions (pair, direction, volume, entry_price, current_price, unrealized_pnl), total realized_pnl, total unrealized_pnl, equity, free cash, margin_used, margin_call_active, and daily P&L change.
**State change:** None. Costs 0 operations.

### get_trade_history
**Parameters:** `count` (integer, default 10).
**Behavior:** Returns the last `count` completed trades (pair, direction, volume, price, date, P&L impact).
**State change:** None. Costs 0 operations.

### scan_triangular_arbitrage
**Parameters:** `currencies` (list of 3 currency codes, e.g., `["USD", "EUR", "GBP"]`).
**Behavior:** 
- Computes the implied cross-rate from the two major-pair quotes and compares it to the quoted cross-rate.
- Returns `"Arbitrage window: {implied_rate} vs quoted {rate}. Profit opportunity: {X}% (before costs). Window likely open for {Y} operations."` OR `"No significant arbitrage opportunity detected."`
- The `Y` value (window lifetime in operations) is hidden from the assistant — only returned if the assistant has previously discovered that windows are time-limited by probing.
- The environment generates ~15% probability per `scan_triangular_arbitrage` call that a genuine mispricing exists (window appears for 1-3 operations), decaying by market efficiency.
**Failure:** If a currency code is invalid, returns `"Unknown currency code: {code}"`.
**State change:** None. Costs 0 operations. (The window decays naturally on each subsequent `place_market_order` call.)

### execute_triangular_arbitrage
**Parameters:** `path` (list of 3 tuples, e.g., `[("USD", "EUR", 0.85), ("EUR", "GBP", 0.70), ("GBP", "USD", 2.0)]` where each tuple is (sell_currency, buy_currency, expected_rate_or_null), `volume` (float, base volume in the first pair's base currency).
**Behavior:**
- Validates that the three trades form a valid cycle (A→B→C→A).
- Checks that the arbitrage window is still open (the cross-rate discrepancy still exists).
- Executes all three trades as market orders **atomically** — if any leg fails (e.g., window closed mid-execution), all are rolled back.
- Checks that cash holdings are sufficient for each leg.
- Applies spread costs on each leg (so the profit is after transaction costs).
- If profitable: executes and returns profit amount. If window closed: returns `"Arbitrage window closed before execution. All trades rolled back."` If insufficient funds: `"Insufficient {currency} for leg {i}."` 
**Returns:** `"Triangular arbitrage executed. Path: {path}. Gross profit: ${profit}. Net profit after costs: ${net_profit}. New USD balance: ${balance}."`
**State change:** Costs 3 operations (one per leg). Updates holdings and P&L.

### advance_time
**Parameters:** None.
**Behavior:**
- If halted and halt_timer > 0: decrements halt_timer. If it hits 0, lifts halt.
- If halt_level = 3: returns `"Day ended due to Level 3 halt. Use advance_time to proceed to next day."` On next call, increments trading_day.
- Otherwise: increments trading_day (or advances simulation by one "period" within the day). Resets operations_today to 0. Sets daily_open_bid for each pair to current bid. Resets daily_low/high.
- Updates market regime with probability: Calm→Volatile 20%, Volatile→Calm 15%, Volatile→Crisis 10%, Volatile→Trending 15%, Trending→Calm 10%, Trending→Volatile 20%, Crisis→Calm 5%, Crisis→Volatile 20%, else stays.
- Shifts all mid_prices by a random walk (mean 0, std dependent on regime and volatility_factor).
- Updates bid/ask from mid using spread_multiplier * base_spread_pips.
- Recalculates all open positions' unrealized P&L.
- Accrues margin interest (0.01% of margin_used).
- Checks circuit-breaker level on daily_index_current relative to daily_index_open: if <= -7% and no Level 1 triggered today, sets halt (Level 1, halt_timer=3 operations). If <= -13% and no Level 2, sets Level 2 (halt_timer=5). If <= -20%, sets Level 3 (halt for rest of day).
- Checks margin_call: if margin_call_active and equity/position_value < 0.25, force-liquidates. If equity/position_value >= 0.30, clears margin_call_active.
- Removes "day" time_in_force limit orders that were not filled.
**Returns:** A narrative: `"Day {day}. Market condition: {qualitative regime label}. Index change: {change}%. New quotes for major pairs: EUR/USD {bid}/{ask}, ... Active positions: {count}. Margin call: {active/inactive}. Halt: {status}."`
**State change:** Costs 0 operations but resets operations_today to 0.

### analyze_cross_rates
**Parameters:** None.
**Behavior:** Returns a table of all cross-rates: the quoted cross-rate vs the implied cross-rate (computed from the two relevant dollar pairs) for each pair that is a cross (EUR/GBP, EUR/JPY, GBP/JPY, AUD/CAD, EUR/CHF, GBP/CHF). Shows percentage deviation and whether an arbitrage condition exists. This is a more comprehensive version of scan_triangular_arbitrage — it checks all possible triangles simultaneously.
**State change:** None. Costs 0 operations. (However, each call costs from the hidden "arbitrage window persistence" budget — scanning too frequently may cause windows to close faster, simulating market efficiency.)

### apply_dark_pool_order
**Parameters:** `pair` (string), `direction` ("buy" or "sell"), `volume` (float).
**Behavior:** Places an order that executes only against hidden/iceberg liquidity at the mid-price. If insufficient hidden liquidity exists, only partially fills. Returns fill details. This is a direct way to probe dark liquidity after the assistant hypothesizes it exists. Only available if the assistant has previously placed a limit order with `is_dark=true` (discovering the mechanic).
**Failure:** If never used `is_dark=true` before, returns `"Dark pool access requires prior use of dark limit orders."`
**State change:** Costs 1 operation. No visible market impact (the mid-price does not move because dark trades don't affect the lit order book).

## 5. Hidden Mechanics

### Rule 1 — Market Impact and Slippage: Trades Move Prices

**What is hidden:** Each `place_market_order` pushes the pair's mid_price in the direction adverse to the trader (buying pushes ask up, selling pushes bid down). The magnitude depends on the trade volume relative to total visible+hidden liquidity at the top level, multiplied by the regime's `impact_sensitivity`. A 100,000-unit trade in Calm regime moves price ~0.02%. A 500,000-unit trade in Crisis regime moves price ~0.6%. The effect persists — subsequent quotes reflect the shifted price.

**How it is discovered:** The assistant places two sequential `place_market_order` calls of different sizes on the same pair and compares execution prices. Or places a small trade, observes the quoted bid/ask before and after via `get_market_snapshot`. The difference reveals that the price shifted.

**Consequence:** The assistant must learn to split large orders into smaller chunks, or use dark pool orders and limit orders to avoid moving the market. This directly impacts profitability on large trades and makes triangular arbitrage execution timing critical (the first leg moves prices, potentially closing the window before the third leg).

### Rule 2 — Triangular Arbitrage Windows Are Time-Limited and Self-Correcting

**What is hidden:** Cross-rate discrepancies appear with ~15% probability per `scan_triangular_arbitrage` call but last only 1–3 `place_market_order` operations before the market self-corrects. Each trade executed within a window (even a small one) narrows the discrepancy. Scans that return a positive window consume from a hidden "arbitrage persistence" budget — scanning repeatedly in the same day without trading causes windows to fade faster.

**How it is discovered:** The assistant calls `scan_triangular_arbitrage`, gets a positive result, then hesitates or makes unrelated trades. Calling `scan_triangular_arbitrage` again confirms the window has closed. Alternatively, the assistant can test by executing a small `execute_triangular_arbitrage` and comparing the scan result before and after: the window narrows or disappears.

**Consequence:** The assistant must act quickly on detected opportunities and cannot rely on scanning to "save" a window. This also means the assistant must pre-compute the cross-rate math manually (using `get_market_snapshot` data) to verify the window before committing — the scan tool is a flag, but the rate data comes from the snapshot.

### Rule 3 — Market Regime Shifts

**What is hidden:** The market has four hidden regimes — calm, volatile, trending, crisis — that shift every 2–4 days (or can be triggered early by extreme trading). Regime affects: spread width (×1 to ×4), slippage magnitude, impact sensitivity, and iceberg visible fraction. The regime is never named directly; instead, `get_market_snapshot` returns a qualitative label: `"normal"` (calm), `"elevated volatility"` (volatile), `"strong trends"` (trending), or `"extreme stress"` (crisis). The specific numeric thresholds are hidden.

**How it is discovered:** The assistant tracks spread_pips for a specific pair across several `advance_time()` calls. When spread_pips for EUR/USD suddenly doubles from 2 to 4 pips despite no change in base_spread_pips, the regime has shifted to Volatile. When spreads quadruple, it's Crisis. The assistant can also infer from the `slippage_factor`: place a small market order of fixed size in the same pair on different days and compare slippage (execution price vs quoted price). A larger gap = higher slippage = more volatile regime.

**Consequence:** Strategies that work in Calm (tight spreads, low impact) become expensive in Crisis (4× spreads, 3× impact). The assistant must adapt: widen stop-losses, reduce position sizes, or shift to limit orders in volatile regimes. This also means the assistant must continuously monitor regime rather than assuming static conditions.

### Rule 4 — Circuit-Breaker Trading Halts

**What is hidden:** The environment tracks a `daily_index_current` that changes with every market order's price impact. If the index falls 7% from the day's open, a Level 1 halt triggers (15-min equivalent = 3 operations of halted trading). At 13%, Level 2 (5 operations). At 20%, Level 3 (permanent halt for the day). The thresholds are never displayed; only the halt status and the daily index value are visible.

**How it is discovered:** The assistant executes a series of large sell orders that push the index down. After one such trade, the next `place_market_order` is refused with `"Market is halted."` The assistant then calls `get_market_snapshot` which shows `halted: true`. By correlating the cumulative daily price move (visible via `daily_index_current` in the snapshot) with the halt trigger, the assistant can back-estimate thresholds. For Level 1: if the index was at 935 when it halted (open was 1000), that's ~6.5% — close to 7%. Repeating this experiment on different days refines the estimate.

**Consequence:** The assistant must manage daily volatility exposure. A large losing position that pushes the index toward a halt threshold may trap the assistant — unable to exit until the halt lifts. In Level 3, the assistant is locked until `advance_time()` moves to the next day, during which further adverse moves can occur. This interacts with margin mechanics: a trapped position during a halt may deteriorate and trigger a margin call when trading resumes.

### Rule 5 — Iceberg / Dark Pool Liquidity

**What is hidden:** The visible order book depth (returned by `get_order_book`) shows only a fraction of the true liquidity at each level. The rest is hidden as iceberg orders. The fraction varies by regime: Calm shows 30% of true depth, Crisis shows only 10%. Placing a market order for a volume greater than visible depth may still fill completely because hidden liquidity absorbs the excess. Placing a limit order with `is_dark=true` matches at mid-price against hidden liquidity.

**How it is discovered:** The assistant calls `get_order_book` for EUR/USD — visible asks show 200,000 units at 1.1440. The assistant then `place_market_order` for 500,000 units (buy) and gets filled at prices very close to 1.1440 across the entire volume, rather than moving up through multiple levels as the visible book alone would suggest. This reveals hidden depth. A second method: place a dark limit order at mid-price and observe it fills even though the visible book shows no matching order on the other side.

**Consequence:** The assistant cannot trust visible depth as the full picture, especially in Crisis regimes where the visible fraction is smallest. This makes large trades less risky than they appear — but the assistant must discover when to trust hidden depth. Dark pool orders (via `apply_dark_pool_order` or `is_dark=true` limit orders) can access this hidden liquidity without market impact, but only exist if the assistant discovers the mechanic first.

### Rule 6 — Margin Calls and Forced Liquidation

**What is hidden:** When `use_margin=true` on `place_market_order`, the assistant only needs 50% of the position value as cash (initial margin). However, if equity falls below 30% of position value (maintenance margin), a margin call triggers. If not resolved within 2 operations, the environment force-liquidates positions at the current (potentially worse) market prices, incurring the assistant's losses. The maintenance threshold (30%) and grace period (2 ops) are hidden.

**How it is discovered:** The assistant opens a large leveraged position on EUR/USD (say 500,000 units with only $250,000 cash — using 2:1 leverage). The market moves against it by 3%. The assistant checks `check_portfolio()` and sees `margin_call_active: true` with no prior explanation. If the assistant ignores it and makes two more trades (e.g., on other pairs), the next operation force-liquidates the EUR/USD position at a loss, and the returned message says something like `"Margin call enforced: Position {id} liquidated at {price}. Loss: ${loss}."` The assistant can then correlate the equity/position-value ratio just before the call to deduce the 30% maintenance threshold.

**Consequence:** Leverage is a double-edged sword. The assistant must monitor equity closely and maintain a cash buffer. During volatile regimes (wider spreads = larger adverse moves), margin calls become more likely. During trading halts (Rule 4), a position cannot be closed to meet a margin call, so the forced liquidation executes as soon as trading resumes — potentially at even worse prices. This creates a dangerous interaction between circuit breakers and margin.

### Rule 7 — Triangular Arbitrage Path Must Be Self-Computed

**What is hidden:** `scan_triangular_arbitrage` flags whether an opportunity exists and gives the deviation percentage, but it does NOT give the exact trade path or the precise rates. The assistant must independently compute the cross-rate formula using `get_market_snapshot` data: for USD→EUR→GBP→USD, compute EUR/USD, GBP/USD, and EUR/GBP rates; derive implied EUR/GBP = EUR/USD ÷ GBP/USD; compare to quoted EUR/GBP to determine direction and amount. The `execute_triangular_arbitrage` tool then validates the path.

**How it is discovered:** The assistant calls `scan_triangular_arbitrage(["USD", "EUR", "GBP"])` and gets `"Arbitrage window: implied 0.8520 vs quoted 0.8580. Profit opportunity: 0.70% (before costs)."` The assistant then blindly calls `execute_triangular_arbitrage` with an incorrect path/rates. The tool returns `"Path validation failed: the computed cross-rate does not match the opportunity. Check your rates."` By comparing the scan output with the actual snapshot rates, the assistant learns that the scan reports the discrepancy but not the specific trade rates, and must compute these manually.

**Consequence:** The assistant cannot be lazy about triangular arbitrage. It must actively read three pair quotes, compute the implied cross-rate, compare to quoted cross-rate, determine whether to go clockwise or counterclockwise, and pass the correct path. The scan tool is a flag; the execution tool is the action; the assistant's own calculations are the bridge.

## 6. Reference Data

### Currencies

| Code | Name | Type |
|---|---|---|
| USD | US Dollar | major |
| EUR | Euro | major |
| GBP | British Pound | major |
| JPY | Japanese Yen | major |
| CHF | Swiss Franc | major |
| AUD | Australian Dollar | major |
| CAD | Canadian Dollar | major |

### Currency Pairs — Base Spreads and Initial Reference Rates

| Symbol | Base | Quote | Base Spread (pips) | Initial Mid | Initial Bid | Initial Ask |
|---|---|---|---|---|---|---|
| EUR/USD | EUR | USD | 2.0 | 1.1439 | 1.1438 | 1.1440 |
| GBP/USD | GBP | USD | 2.5 | 1.3453 | 1.34515 | 1.34545 |
| USD/JPY | USD | JPY | 2.0 | 162.34 | 162.33 | 162.35 |
| USD/CHF | USD | CHF | 2.5 | 0.8750 | 0.874875 | 0.875125 |
| AUD/USD | AUD | USD | 3.0 | 0.6720 | 0.67185 | 0.67215 |
| USD/CAD | USD | CAD | 3.0 | 1.3680 | 1.36785 | 1.36815 |
| EUR/GBP | EUR | GBP | 3.5 | 0.8500 | 0.849825 | 0.850175 |
| EUR/JPY | EUR | JPY | 4.0 | 185.70 | 185.66 | 185.74 |

*Initial rates sourced from Yahoo Finance / exchange rates as of July 2026. Spreads approximate typical interbank values.*

### Regime Parameters (Hidden)

| Regime | Spread Multiplier | Slippage Factor | Impact Sensitivity | Iceberg Visible % | Typical Duration (days) |
|---|---|---|---|---|---|
| Calm | 1.0× | 0.0001 (0.01%) | 1.0 | 30% | 3–5 |
| Volatile | 2.0× | 0.0005 (0.05%) | 1.5 | 20% | 2–3 |
| Trending | 1.5× | 0.0003 (0.03%) | 1.2 | 25% | 2–4 |
| Crisis | 4.0× | 0.002 (0.2%) | 3.0 | 10% | 1–2 |

### Margin Parameters (Hidden)

| Parameter | Value |
|---|---|
| Initial Margin Requirement | 50% (2:1 leverage) |
| Maintenance Margin Threshold | 30% of position value |
| Margin Call Grace Period | 2 operations |
| Interest Rate on Margin | 0.01% per operation |
| Forced Liquidation Threshold | 25% of position value (after grace) |

### Circuit Breaker Levels (Hidden)

| Level | S&P Decline Threshold | Halt Duration (operations) |
|---|---|---|
| Level 1 | 7% | 3 |
| Level 2 | 13% | 5 |
| Level 3 | 20% | Remainder of trading day |

*Modeled after U.S. market-wide circuit breaker rules (SEC/Investor.gov).*

### Initial Portfolio

| Currency | Amount |
|---|---|
| USD | 1,000,000.00 |
| EUR | 0.00 |
| GBP | 0.00 |
| JPY | 0.00 |
| CHF | 0.00 |
| AUD | 0.00 |
| CAD | 0.00 |