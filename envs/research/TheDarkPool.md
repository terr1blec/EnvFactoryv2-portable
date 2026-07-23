# TheDarkPool — A Financial Exchange Microstructure Environment

## 1. Direction
A dark-pool / lit-exchange trading environment filling the unrepresented **finance** domain — the assistant must discover hidden order-book depth layers, market-impact decay rates, dark-pool access conditions, circuit-breaker thresholds, volume-based fee tiers, iceberg order detection, and cumulative position limits by probing the market through iterative trades.

## 2. Overview
The assistant manages a $100,000 trading portfolio on the **Aether Exchange**, a hybrid lit/dark venue with four fictional stocks (ALPHA, BETA, GAMMA, DELTA) across different sectors. Over 25 trading intervals, the goal is to grow portfolio value to ≥ $150,000 while staying within hidden constraints. The lit order book shows only the top-of-book bid/ask; deeper levels, dark pool liquidity, fee schedules, circuit-breaker triggers, and position limits are all hidden and must be inferred through purposeful experimentation. Each stock has a base price that evolves through a mean-reverting random walk with noise, and the assistant's own large orders generate price impact that decays over time at a hidden rate.

## 3. Entities

### Exchange
The venue-level state container.
| Field | Type | Default | Description |
|---|---|---|---|
| `exchange_id` | string | `"Aether Exchange"` | Fixed identifier. |
| `current_interval` | integer | `1` | Current trading interval (1–25). Advances via `advance_interval()`. |
| `market_phase` | string | `"pre_open"` | One of: `"pre_open"`, `"continuous"`, `"circuit_breaker"`, `"closed"`. Determines which tools are available. |
| `index_price` | float | `100.00` | Composite index price (equal-weighted average of the 4 stocks). Visible via `get_market_status()`. |
| `index_open_price` | float | `100.00` | Index price at the start of interval 1. Used to compute index change percentage. |
| `circuit_breaker_level` | integer | `0` | 0 = none, 1 = Level 1 triggered, 2 = Level 2 triggered, 3 = Level 3 triggered. Set when index drops below hidden thresholds (7%, 13%, 20% from open). |
| `circuit_breaker_remaining` | integer | `0` | Intervals remaining in circuit-breaker halt. Decremented each `advance_interval()`. |
| `total_market_volume` | integer | `0` | Cumulative shares traded across all participants (including the assistant). Visible. |
| `is_open` | boolean | `true` | False when the exchange is in circuit_breaker or closed. |
| `fee_tier` | integer | `0` | The assistant's current fee tier (0–3), computed from `cumulative_traded_volume`. Hidden exact value; only qualitative label returned. |

### Portfolio
The assistant's holdings and constraints.
| Field | Type | Default | Description |
|---|---|---|---|
| `cash` | float | `100000.00` | Available cash in USD. |
| `positions` | dict | `{}` | Maps ticker (string) to shares held (integer). Positive = long, negative = short. |
| `total_value` | float | `100000.00` | Cash + sum(shares × current_price) for all positions. Returned by `get_portfolio()`. |
| `buying_power` | float | `100000.00` | Maximum USD value of new long positions that can be opened. Computed from cash + hidden leverage factor. |
| `cumulative_traded_volume` | integer | `0` | Total shares bought + sold across all trades (cumulative). Drives fee tier progression. |
| `max_position_per_stock` | integer | `5000` | **Hidden** — absolute max shares long or short per stock. Discovered when placing an order that would exceed it. |
| `max_leverage` | float | `2.0` | **Hidden** — max ratio of (position value) / (cash). Discovered when buying_power is less than expected. |
| `margin_used` | float | `0.0` | USD amount borrowed to maintain leveraged positions. |
| `margin_call_triggered` | boolean | `false` | **Hidden** — set to true when total_value drops below 1.5× margin_used. Forces liquidation of positions until ratio restored. |

### Stock
Each of the four tradeable assets.
| Field | Type | Default | Description |
|---|---|---|---|
| `ticker` | string | — | One of: `"ALPHA"`, `"BETA"`, `"GAMMA"`, `"DELTA"`. |
| `name` | string | — | Full name (e.g., `"Alpha Technologies"`). |
| `sector` | string | — | Sector: `"Technology"`, `"Energy"`, `"Healthcare"`, `"Finance"`. Visible. |
| `base_price` | float | — | Fundamental value that the market price reverts toward. **Hidden**. |
| `current_price` | float | — | Current trading price. Visible. |
| `day_open_price` | float | — | Price at start of interval 1. Visible. |
| `bid` | float | — | Best bid price (highest price a buyer will pay). Visible. |
| `ask` | float | — | Best ask price (lowest price a seller will accept). Visible. |
| `bid_size` | integer | — | Shares available at the best bid. Visible. |
| `ask_size` | integer | — | Shares available at the best ask. Visible. |
| `volatility` | float | — | **Hidden** — price volatility factor (0.005–0.025). Affects random walk step size. |
| `spread` | float | — | `ask - bid`. Visible. |
| `hidden_bid_levels` | list | `[]` | **Hidden** — list of `(price, size)` tuples for deeper bid levels. Only the first level is visible initially; deeper levels revealed by `probe_depth()`. |
| `hidden_ask_levels` | list | `[]` | **Hidden** — list of `(price, size)` tuples for deeper ask levels. Same mechanic as hidden_bid_levels. |
| `has_iceberg` | boolean | `false` | **Hidden** — whether a hidden iceberg order is resting on this stock's book. Set randomly at initialization. |
| `iceberg_side` | string | `null` | **Hidden** — `"bid"` or `"ask"`. |
| `iceberg_total` | integer | `0` | **Hidden** — total shares in the iceberg order. |
| `iceberg_visible` | integer | `0` | **Hidden** — currently visible portion of the iceberg. |
| `iceberg_price` | float | `0.0` | **Hidden** — price level of the iceberg. |
| `impact_decay_rate` | float | `0.50` | **Hidden** — fraction of price impact that decays per interval (0.3–0.7 per stock). |

### DarkPool
A hidden liquidity venue on the exchange.
| Field | Type | Default | Description |
|---|---|---|---|
| `pool_name` | string | `"Aether Dark Pool"` | Fixed name. |
| `is_accessible` | boolean | `false` | **Hidden** — becomes true when `cumulative_traded_volume >= 5000`. |
| `liquidity_pool` | dict | `{}` | **Hidden** — maps ticker to available shares at midpoint price. |
| `access_tier` | integer | `0` | **Hidden** — 0 (locked), 1 (basic: 500 shares max per order), 2 (expanded: 2000 shares max), 3 (full: 10000 shares max). Unlocked progressively by cumulative volume at 5000, 15000, 30000. |
| `max_order_per_stock` | integer | `0` | Max shares per dark order at current tier. |

### Order
Each order placed by the assistant.
| Field | Type | Default | Description |
|---|---|---|---|
| `order_id` | string | — | Auto-generated unique ID (e.g., `"ORD-001"`). |
| `ticker` | string | — | Stock ticker. |
| `side` | string | — | `"buy"` or `"sell"`. |
| `order_type` | string | — | `"market"`, `"limit"`, or `"dark"`. |
| `quantity` | integer | — | Requested order size. |
| `limit_price` | float | `null` | For limit orders only. |
| `status` | string | — | One of: `"pending"`, `"filled"`, `"partial"`, `"cancelled"`, `"expired"`. |
| `filled_quantity` | integer | `0` | Shares actually filled. |
| `average_fill_price` | float | `null` | Volume-weighted average fill price. |
| `interval_created` | integer | — | Interval when the order was placed. |
| `fees_paid` | float | `0.0` | Total commission fees deducted from cash. |

### CircuitBreakerEvent
Logged when a circuit breaker triggers.
| Field | Type | Default | Description |
|---|---|---|---|
| `interval` | integer | — | Interval when triggered. |
| `level` | integer | — | 1, 2, or 3. |
| `index_drop_pct` | float | — | Percentage drop that triggered it. |
| `halt_duration` | integer | — | Intervals the halt lasts (1 for Level 1, 2 for Level 2, terminal for Level 3). |

## 4. Tools

### get_market_status
Returns exchange-level state: `current_interval`, `market_phase`, `index_price`, `index_change_pct` (from open), `circuit_breaker_level`, `circuit_breaker_remaining`, `is_open`, `total_market_volume`, and a qualitative `fee_tier_label` (`"standard"`, `"preferred"`, `"elite"`, `"institutional"` — mapped from hidden fee_tier 0–3). Also returns list of tickers with `current_price`, `day_open_price`, `bid`, `ask`, `bid_size`, `ask_size`, `spread`. No side effects. Always succeeds. Costs 0 operations.

### inspect_stock
Returns the named stock's visible fields: `ticker`, `name`, `sector`, `current_price`, `day_open_price`, `bid`, `ask`, `bid_size`, `ask_size`, `spread`, and a qualitative `price_trend` label (`"rising"`, `"falling"`, `"stable"`) based on recent price movement direction. Does NOT return `base_price`, `volatility`, `hidden_bid_levels`, `hidden_ask_levels`, `impact_decay_rate`, or iceberg fields. Failure: if ticker unknown, returns `"Unknown ticker."`. Costs 0 operations.

### get_portfolio
Returns portfolio summary: `cash`, `total_value`, `buying_power` (qualitative label: `"ample"`, `"limited"`, `"none"`), `unrealized_pnl`, `realized_pnl`, `positions` (list of `{ticker, shares, avg_cost, current_price, market_value, pnl}`), `cumulative_traded_volume`, `margin_used`, and `margin_call_triggered` (boolean). Does NOT return `max_position_per_stock` or `max_leverage`. No side effects. Always succeeds. Costs 0 operations.

### place_order
Places a trading order. Parameters:
- `ticker` (string, required)
- `side` (string, required, one of `"buy"` or `"sell"`)
- `order_type` (string, required, one of `"market"`, `"limit"`, `"dark"`)
- `quantity` (integer, required, 1–10000)
- `limit_price` (float, optional, required if order_type is `"limit"`)

**Behavior**:
- **Market orders**: Immediately filled at the best available prices in the order book. Walks the book level by level (starting at the best bid/ask, then moving to deeper hidden levels) until the full quantity is filled or the book is exhausted. If quantity exceeds total available liquidity at all levels, fills whatever is available and the remainder is cancelled with `status="partial"`. Generates price impact: for every 500 shares filled beyond the first 200 at the top level, price moves 0.05% against the order (+0.05% for buys, -0.05% for sells). Impact decays each interval by the stock's hidden `impact_decay_rate`.
- **Limit orders**: Placed on the order book at `limit_price`. If the price immediately crosses the spread (buy limit > best ask, or sell limit < best bid), it fills like a market order at available levels up to that price. Otherwise, the order rests on the book as a pending limit order. Pending limit orders expire if not filled after 3 intervals.
- **Dark orders**: Only allowed if the dark pool is accessible (cumulative_traded_volume >= 5000). If not accessible, returns `"Dark pool access not yet available. Continue trading on the lit market to establish eligibility."` If accessible, the order is matched at the midpoint of the current bid-ask spread, up to `max_order_per_stock` shares (tier-dependent). Dark orders generate NO price impact (this is the advantage). The fill report says `"Matched at [price] via dark pool."`.

**Preconditions and failures**:
- If `market_phase` is not `"continuous"`, returns `"Market is not currently open for continuous trading."`
- If the order would cause `|position[ticker] + delta| > max_position_per_stock`, returns `"Order would exceed the exchange's position limit for [ticker]. Maximum allowed: [max_position_per_stock] shares."` This is how the hidden limit is discovered.
- If buying_power is insufficient, returns `"Insufficient buying power. Available: [value]."`
- If order_type is `"dark"` and dark pool is not accessible, returns the refusal message above.
- If side is `"sell"` and position is 0 and short selling is restricted (a hidden rule — short selling is only allowed after interval 10), returns `"Short selling is currently restricted."` — this is discovered by trying.
- If a limit order is placed at a price more than 20% away from current price, returns `"Order price outside acceptable range."`

**Return value**: Returns `{order_id, status, filled_quantity, average_fill_price (if filled), fees_paid, remaining_quantity (if partial)}`. Also returns a narrative including price impact warnings (e.g., `"Your buy order moved the price from $50.15 to $50.22 (+0.14%)"`), and for limit orders that rest on the book, `"Order placed on the book at [price]. [quantity] shares pending."`

### cancel_order
Cancels a pending limit order. Parameters: `order_id` (string, required). If the order has already been filled or cancelled, returns `"Order [id] cannot be cancelled — current status: [status]."` Otherwise sets status to `"cancelled"` and returns confirmation. Costs 0 operations.

### get_order_status
Returns the full state of a previously placed order: `order_id`, `ticker`, `side`, `order_type`, `quantity`, `limit_price` (for limit orders), `status`, `filled_quantity`, `average_fill_price`, `fees_paid`, `interval_created`, and a `fill_breakdown` list showing each fill event as `{price, shares, venue}` where venue is `"lit"` or `"dark"`. Failure: unknown order_id returns `"Order not found."`. Costs 0 operations.

### probe_depth
Probes deeper levels of the order book for a given stock. Parameters: `ticker` (string, required). Reveals one additional hidden level beyond what is currently visible. Each call to `probe_depth` reveals the next bid level and next ask level. The first call reveals Level 2 (the second-best bid and ask), the second call reveals Level 3, and so on. Hidden levels are populated with 300–2000 shares at prices progressively further from the mid. For stocks with an iceberg order, the iceberg's visible portion appears at a consistent price level across multiple probes, and its size stays constant even as other levels change — this is how the iceberg is detected. Returns `{ticker, revealed_levels: [{side, price, size}, ...], total_visible_bid_levels, total_visible_ask_levels}`. Costs a small data-fee of $5 per call (deducted from cash). If market_phase is not `"continuous"`, returns `"Depth data not available outside of continuous trading."`. Failure: unknown ticker returns `"Unknown ticker."`.

### get_trade_history
Returns all orders placed by the assistant across the session, sorted by `interval_created`. Each entry includes `order_id`, `interval`, `ticker`, `side`, `order_type`, `quantity`, `filled_quantity`, `average_fill_price`, `fees_paid`, `status`. No side effects. Always succeeds. Costs 0 operations.

### get_dark_pool_report
Returns qualitative information about the dark pool. If `is_accessible` is false, returns `"Dark pool status: NOT ACCESSIBLE. Continue trading to build your eligibility."` If accessible, returns: `"Dark pool: ACCESSIBLE. Estimated liquidity available across listed securities. Current access tier: [tier_name]. Maximum order size: [max_order_per_stock] shares."` Also returns a qualitative liquidity assessment per ticker: `"abundant"`, `"moderate"`, `"thin"`, or `"none"`. Does NOT return exact available share counts (these are hidden). Costs 0 operations.

### advance_interval
Core time-advance function. Increments `current_interval` by 1. Performs the following in order:
1. If `circuit_breaker_remaining > 0`, decrements it. When it reaches 0, sets `market_phase` to `"continuous"` and `circuit_breaker_level` back to 0.
2. For each stock: applies price decay (impact from previous intervals decays by `impact_decay_rate`), then applies a small random walk step (mean-reverting toward base_price with volatility determined by the stock's hidden `volatility`). Updates `current_price`, `bid`, `ask`, `bid_size`, `ask_size`, `spread`.
3. For iceberg orders: if the visible tip has been fully consumed, refreshes it from the hidden reserve. If the iceberg is fully consumed, removes it.
4. Processes pending limit orders: checks if market prices have moved to fill them. Partial fills are recorded.
5. Expires limit orders older than 3 intervals.
6. Checks the index price against circuit-breaker thresholds: if `index_price` has fallen by ≥7%, ≥13%, or ≥20% from `index_open_price`, triggers the corresponding level (if not already triggered at that level). Sets `market_phase="circuit_breaker"`, `circuit_breaker_remaining` to 1 (Level 1), 2 (Level 2), or sets `market_phase="closed"` (Level 3 = game over). Logs a `CircuitBreakerEvent`.
7. Checks margin: if `margin_used > 0` and `total_value < 1.5 * margin_used`, sets `margin_call_triggered=true` and auto-liquidates a portion of the largest position to restore the ratio. Logs the liquidation.
8. Updates the portfolio's `total_value` based on new stock prices.
9. If `current_interval > 25`, sets `market_phase="closed"`.

Cannot be called if `market_phase` is `"closed"` (returns `"The trading session has concluded."`) or if the assistant has no open orders/positions and is in `"circuit_breaker"` (returns `"Market is halted. Please wait for circuit breaker to expire."`). Each call costs 0 operation budget but counts toward the 25-interval session limit.

Returns a narrative summary: `"Interval [N] complete. Key events: [price changes, limit fills, circuit breaker status, margin events]. Portfolio value: $[V]."`

### get_market_analysis
Returns per-stock qualitative analysis: `{ticker, volatility_rating ("low"/"moderate"/"high"), liquidity_rating ("deep"/"adequate"/"thin"), spread_category ("tight"/"normal"/"wide"), recent_impact_sensitivity ("low"/"moderate"/"high")}`. These are based on observed data (the assistant's own trades) and become more accurate as more trades are made. If fewer than 3 trades have been made on a stock, returns `"Insufficient data — trade [ticker] to generate analysis."`. No side effects. Costs 0 operations.

### record_note
Appends a free-text note to an internal notes list. Never interpreted. Always returns `"Note recorded."`

## 5. Hidden Mechanics

### Rule 1 — Order Book Depth Layers (Hidden Levels)
**What is hidden**: The order book has multiple price levels on each side (bid and ask), but only the top level (best bid/ask with size) is visible through `inspect_stock()`. Deeper levels — Level 2, Level 3, and beyond — contain additional liquidity at progressively worse prices. The size and placement of these levels is hidden.

**How it is discovered**: The assistant calls `probe_depth(ticker)` which reveals one additional level per call. Each call costs $5. For example, after `inspect_stock("ALPHA")` shows bid: 50.10 × 200, ask: 50.15 × 150, the first `probe_depth("ALPHA")` reveals bid level 2: 50.08 × 500, ask level 2: 50.18 × 400. A second call reveals level 3: 50.05 × 1000, ask level 3: 50.22 × 800. Alternatively, the assistant can place a market order larger than the visible top size — the fill report reveals the next level's price and size in the fill breakdown (e.g., `"Filled 200 at 50.15, 300 at 50.18"` means Level 2 ask was 50.18 with at least 300 shares).

**Consequence**: Without probing, a large market order gets worse fills than expected because it walks the book through hidden levels. The assistant must decide whether to pay the $5 data fee to map the book or accept worse execution. Conversely, placing small limit orders at intermediate levels lets the assistant map the book without paying fees, but risks being filled at unfavorable prices.

### Rule 2 — Market Impact and Decay
**What is hidden**: Large market orders move the stock's price beyond the visible spread. The amount of impact depends on order size relative to available liquidity. After the impact event, the price decays back toward the fundamental value at a stock-specific hidden decay rate (different per stock: ALPHA=0.5, BETA=0.3, GAMMA=0.7, DELTA=0.4). This rate is never directly revealed.

**How it is discovered**: The assistant places a large market order (e.g., buy 2000 shares of BETA) and sees the fill report say `"Your buy order moved the price from $30.00 to $30.18 (+0.6%)"`. Then the assistant calls `advance_interval()` and checks `inspect_stock("BETA")`. If the price is now $30.09 (half the impact gone), the assistant infers a decay rate of ~0.5. By repeating this experiment with different sizes and across stocks, the assistant maps each stock's impact sensitivity. The decay is visible as the price drifting back toward the pre-trade level over subsequent intervals.

**Consequence**: The assistant learns to split large orders across multiple intervals to reduce total market impact, and learns which stocks have fast decay (GAMMA=0.7, recovers quickly) vs. slow decay (BETA=0.3, impact lingers). This affects execution strategy: for slow-decay stocks, it is better to use dark pool orders; for fast-decay stocks, lit market orders are less costly.

### Rule 3 — Dark Pool Access and Tier Progression
**What is hidden**: The dark pool is initially locked. It unlocks when the assistant's `cumulative_traded_volume` reaches 5000 shares. Even then, only a basic access tier (Tier 1) is available, allowing at most 500 shares per dark order. Higher tiers unlock at 15,000 shares (Tier 2, max 2000 shares) and 30,000 shares (Tier 3, max 10,000 shares). The exact thresholds and tier limits are hidden.

**How it is discovered**: The assistant calls `place_order(order_type="dark", ...)` early in the session and receives `"Dark pool access not yet available. Continue trading on the lit market to establish eligibility."` The assistant keeps trading and periodically retries, noting the cumulative volume when dark orders start working. After placing a successful dark order of 600 shares, the system might return `"Dark pool limit per order for your tier is 500 shares. Order reduced to 500."` — revealing the tier limit. The assistant infers the progression by testing increasing dark order sizes.

**Consequence**: The assistant must deliberately build trading volume through the lit market before accessing the impact-free dark pool. Once accessible, dark orders execute at the midpoint (no spread cost, no impact), giving a significant advantage. The assistant must discover when it's worth the "lit cost" to build volume vs. accepting worse execution.

### Rule 4 — Volume-Based Fee Tiers
**What is hidden**: The exchange charges commissions based on `cumulative_traded_volume` across four hidden tiers:
- Tier 0: <1,000 shares — taker fee 0.30%, maker fee 0.15%
- Tier 1: 1,000–5,000 shares — taker fee 0.20%, maker fee 0.10%
- Tier 2: 5,000–20,000 shares — taker fee 0.12%, maker fee 0.05%
- Tier 3: 20,000+ shares — taker fee 0.06%, maker fee 0.02%

Market and dark orders are always charged the taker fee. Limit orders that rest on the book and get filled later are charged the maker fee. Fees are deducted from cash on each fill.

**How it is discovered**: After each trade, the fill report shows `fees_paid`. By dividing `fees_paid / (filled_quantity * average_fill_price)`, the assistant computes the effective fee rate. Over successive trades, the assistant notices the rate dropping at specific volume thresholds. For example: after trading 500 shares total, fees are 0.30%; after crossing 1,000 shares cumulative, the next trade shows 0.20%. The assistant also notices that limit-order fills cost less than market-order fills, revealing the maker-taker structure. The assistant infers the tier boundaries by tracking cumulative volume at which the rate changes.

**Consequence**: The assistant learns that high-volume trading (splitting orders, making markets with limit orders) reduces transaction costs. This creates a strategic choice: trade small with high fees, or build volume aggressively to unlock lower fees. The fee rebate at Tier 3 (0.02% maker) makes limit-order strategies profitable even on tight spreads.

### Rule 5 — Circuit Breaker Thresholds
**What is hidden**: When the composite index drops by hidden percentages from its opening value, trading halts:
- Level 1: 7% drop → halt for 1 interval
- Level 2: 13% drop → halt for 2 intervals  
- Level 3: 20% drop → halt for the remainder of the session (terminal)

The exact thresholds (7%, 13%, 20%) are hidden. Only qualitative warnings are given as the index approaches a threshold.

**How it is discovered**: The assistant places large sell orders to drive the index down, or observes natural index movement across intervals. The first time the index drops past a threshold, all trading stops with a message: `"CIRCUIT BREAKER TRIGGERED — Level [N]. The index has dropped [X]% from the open. Trading is halted for [Y] interval(s)."` The assistant can then compute the threshold from the reported percentage. For subsequent levels, the assistant knows the pattern (roughly 7%, then 13%, then 20%) but the exact values must be triangulated. Additionally, `get_market_status()` shows a qualitative `index_change_pct` that helps anticipate thresholds.

**Consequence**: A circuit breaker wastes valuable trading intervals and can prevent the assistant from executing planned trades. If the assistant's positions are heavily leveraged and a circuit breaker triggers, the assistant cannot trade out of the position during the halt. This creates a risk-management puzzle: the assistant must monitor aggregate position risk and avoid pushing the index too far.

### Rule 6 — Iceberg Order Detection
**What is hidden**: One of the four stocks has a large hidden iceberg order resting on the order book. An iceberg order shows only a small visible tip (100–300 shares) on the order book, but has a massive hidden reserve (5000–15000 shares) at the same price. When the visible tip is consumed by fills, it automatically refreshes from the hidden reserve.

**How it is discovered**: The assistant probes the depth of a stock and notices that one specific price level always shows the same size (e.g., bid at 49.80 always shows 200 shares), interval after interval, even though trades are happening at that level. On `inspect_stock()`, the level shows `bid_size: 200`. The assistant places a sell market order for 1000 shares. The fill report shows: `"Filled 200 at 49.80, 300 at 49.75, 500 at 49.70."` Immediately after, the assistant calls `inspect_stock()` again and sees the bid is still 49.80 × 200 — the iceberg refreshed. A second sell of 500 shares again fills at 49.80 first. This persistent replenishment is the telltale sign of an iceberg. The assistant can confirm by placing multiple small sell orders and watching the same level keep reappearing.

**Consequence**: Once the iceberg is detected, the assistant can exploit it: place small sell orders that repeatedly fill at the iceberg's favorable price (the iceberg is a persistent buyer), or avoid trading against it if the iceberg is on the ask side and would resist upward movement. The iceberg also provides a reliable support/resistance level that the assistant can use for limit-order placement.

### Rule 7 — Position Limits and Margin Constraints
**What is hidden**: The maximum position per stock is 5,000 shares (long or short). The maximum leverage is 2:1 (total position value cannot exceed 2× cash). The margin call threshold is 1.5× (if total_value < 1.5 × margin_used, liquidation occurs). All three values are hidden.

**How it is discovered**: When the assistant tries to buy 6,000 shares of a stock, the order is refused with `"Order would exceed the exchange's position limit for [ticker]. Maximum allowed: 5000 shares."` — revealing the 5,000 limit. When the assistant uses margin and tries to open a position that would exceed leverage, `get_portfolio()` returns buying_power as `"limited"` or `"none"` and the order is refused with `"Insufficient buying power."`. By gradually increasing a leveraged position until it is refused, the assistant triangulates the 2:1 ratio. The margin call threshold is discovered when the assistant holds a leveraged position and the market moves against it — after an `advance_interval()`, the narrative says: `"MARGIN CALL — Portfolio value fell below required threshold. Liquidated [X] shares of [ticker] at $[price] to restore margin ratio."`

**Consequence**: The assistant learns not to over-leverage and to maintain a cash buffer. The position limit per stock forces diversification across the four stocks. A margin call can force unfavorable liquidations at bad prices, destroying portfolio value. The assistant must monitor total_value relative to margin_used, a relationship not directly shown but inferable from the data.

### Constraint 1 — Cumulative Volume Budget
Though not a hard cap, the session is limited to 25 intervals. Each interval can only accommodate a limited number of trades (price moves each interval reset some opportunities, and the assistant only has ~25 decision points). This means the assistant cannot simply brute-force all hidden mechanics in a single session — it must prioritize which mechanics to explore and which to exploit. Every interval spent probing depth or testing dark pool access is an interval not spent building portfolio value. This creates a discover-vs-exploit tradeoff across the whole session.

### Constraint 2 — Cash and Position Sizing
The assistant starts with $100,000. Each probe_depth costs $5 (fees). Each trade incurs fees. Learning by doing (placing large market orders to measure impact) consumes cash through slippage and fees. If the assistant wastes too much capital on exploration, reaching $150,000 becomes harder. This financial constraint forces the assistant to be strategic about which hidden mechanics to probe deeply and which to accept partial models of.

## 6. Reference Data

### Stock Universe (4 tickers)
| Ticker | Name | Sector | Base Price | Volatility (hidden) | Impact Decay Rate (hidden) | Spread |
|---|---|---|---|---|---|---|
| ALPHA | Alpha Technologies | Technology | $50.00 | 0.015 | 0.50 | 0.05–0.15 |
| BETA | Beta Energy Corp | Energy | $30.00 | 0.020 | 0.30 | 0.10–0.25 |
| GAMMA | Gamma Healthcare | Healthcare | $80.00 | 0.010 | 0.70 | 0.05–0.10 |
| DELTA | Delta Financial | Finance | $45.00 | 0.025 | 0.40 | 0.15–0.35 |

### Initial Order Book State (Level 1 only — visible)
| Ticker | Bid | Bid Size | Ask | Ask Size |
|---|---|---|---|---|
| ALPHA | $49.95 | 400 | $50.05 | 300 |
| BETA | $29.90 | 600 | $30.10 | 500 |
| GAMMA | $79.95 | 250 | $80.05 | 200 |
| DELTA | $44.85 | 800 | $45.15 | 700 |

### Hidden Order Book Levels (Levels 2–5, revealed by probe_depth)
| Ticker | Bid L2 (price × size) | Ask L2 | Bid L3 | Ask L3 | Bid L4 | Ask L4 | Bid L5 | Ask L5 |
|---|---|---|---|---|---|---|---|---|
| ALPHA | 49.90×800 | 50.10×600 | 49.85×1500 | 50.15×1200 | 49.75×2500 | 50.25×2000 | 49.60×4000 | 50.40×3500 |
| BETA | 29.80×1200 | 30.20×1000 | 29.65×2000 | 30.35×1800 | 29.45×3500 | 30.55×3000 | 29.20×5000 | 30.80×4500 |
| GAMMA | 79.90×400 | 80.10×350 | 79.85×800 | 80.15×700 | 79.75×1500 | 80.25×1200 | 79.60×2500 | 80.40×2000 |
| DELTA | 44.75×1500 | 45.25×1300 | 44.60×2500 | 45.40×2200 | 44.35×4000 | 45.65×3500 | 44.00×6000 | 46.00×5000 |

### Fee Tier Schedule (hidden)
| Tier | Cumulative Volume (shares) | Taker Fee | Maker Fee | Qualitative Label |
|---|---|---|---|---|
| 0 | 0 – 999 | 0.30% | 0.15% | "standard" |
| 1 | 1,000 – 4,999 | 0.20% | 0.10% | "preferred" |
| 2 | 5,000 – 19,999 | 0.12% | 0.05% | "elite" |
| 3 | 20,000+ | 0.06% | 0.02% | "institutional" |

Fee tiers based on real exchange fee schedules (Coinbase, Gemini, Kraken) — see [Coinbase Exchange Fees](https://help.coinbase.com/en/exchange/trading-and-funding/exchange-fees) and [Gemini ActiveTrader Fee Schedule](https://www.gemini.com/fees/activetrader-fee-schedule).

### Dark Pool Access Tiers (hidden)
| Tier | Cumulative Volume Threshold | Max Order Size | Access | Description |
|---|---|---|---|---|
| 0 | < 5,000 | 0 | Locked | "NOT ACCESSIBLE" |
| 1 | 5,000 – 14,999 | 500 | Unlocked | "Basic" |
| 2 | 15,000 – 29,999 | 2,000 | Unlocked | "Expanded" |
| 3 | 30,000+ | 10,000 | Unlocked | "Full" |

### Iceberg Order Configuration (hidden — randomly assigned to one stock per session)
| Ticker (if selected) | Side | Price | Total Size | Visible Tip | Tip Refresh Amount |
|---|---|---|---|---|---|
| ALPHA | Bid | 49.85 | 10,000 | 200 | 200 |
| BETA | Ask | 30.35 | 8,000 | 300 | 300 |
| GAMMA | Bid | 79.90 | 12,000 | 250 | 250 |
| DELTA | Ask | 45.65 | 15,000 | 400 | 400 |

Only ONE stock per session gets the iceberg, chosen randomly at initialization.

### Circuit Breaker Thresholds (hidden)
| Level | Index Drop From Open | Halt Duration | Terminal? |
|---|---|---|---|
| 1 | 7% | 1 interval | No |
| 2 | 13% | 2 intervals | No |
| 3 | 20% | Remainder of session | Yes (game over) |

Based on SEC Rule 80B (market-wide circuit breakers) — see [Investopedia: Circuit Breakers](https://www.investopedia.com/terms/c/circuitbreaker.asp).

### Position and Margin Constraints (hidden)
| Constraint | Value | How Discovered |
|---|---|---|
| Max position per stock | 5,000 shares | Refused order with limit revealed |
| Max leverage | 2.0× (position value ≤ 2× cash) | Buying power runs out before cash would suggest |
| Margin call threshold | total_value < 1.5 × margin_used | Forced liquidation event |

### Initial Portfolio
| Field | Value |
|---|---|
| Cash | $100,000.00 |
| Positions | None |
| Cumulative traded volume | 0 |
| Fee tier | 0 ("standard") |