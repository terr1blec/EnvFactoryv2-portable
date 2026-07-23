1. **Direction** — **TheOrderFlow**: a limit-order-book trading environment in the Finance domain (completely absent from the existing set) where the assistant discovers hidden market-microstructure mechanics — iceberg orders, cumulative market impact, hidden volatility regimes, and position-dependent margin constraints — through iterative experimentation.

2. **Overview** — The assistant manages a trading account on a simulated electronic exchange trading a single stock (ticker: ACORN). Each round, the assistant can view the order book (top N levels of bids and asks with visible sizes), submit limit or market orders, cancel resting orders, and check their portfolio. The environment advances through rounds on command; each round simulates a short trading interval during which the exchange processes incoming orders from a background "market" (a simple simulation of random order flow). The assistant's goal is to maximize cumulative P&L while discovering the hidden rules that govern iceberg liquidity, price impact, regime switching, and margin usage. Success requires the assistant to infer these rules through experimentation — not through any explicit documentation.

3. **Entities**

### Exchange
- **purpose**: Central state of the simulated trading venue; tracks round, price, regime, spread, and accumulated impact.
- **fields**:
  - `round_number` — integer, 1–50. Incremented by `advance_round()`. Determines background flow intensity and regime transition schedule.
  - `mid_price` — float, starts at 100.00. The reference price for the stock. Changed by market impact and regime drift.
  - `spread` — float, 0.10–2.00 (in dollars). The gap between best bid and best ask. Hidden regime determines base spread; actual spread fluctuates around it.
  - `regime` — string, one of `'calm'`, `'volatile'`, `'trending_up'`, `'trending_down'`. HIDDEN — never returned by any tool. Must be inferred from spread behavior and price drift.
  - `cumulative_impact` — float, starts at 0.0. Tracks net permanent price impact from the assistant's market orders. Decays slowly each round. Subtly affects fill prices.
  - `background_volume` — integer, 500–3000 per round. Number of shares randomly traded by background participants each round. Higher in volatile regime.
  - `luld_band` — float, 5% of mid_price. Price band beyond which the exchange halts. If mid_price moves more than 5% in either direction from starting price (100.00), a circuit-breaker pause occurs.

### OrderBook
- **purpose**: The visible limit order book showing buy (bid) and sell (ask) interest at multiple price levels.
- **fields**:
  - `bids` — list of dicts, each with `price` (float), `visible_size` (integer), `order_id` (string). Sorted descending by price. Only the visible tip of any iceberg order is shown here.
  - `asks` — list of dicts, same structure. Sorted ascending by price.
  - `hidden_bids` — list of dicts, HIDDEN (never returned). Each has `price`, `total_size`, `remaining_size`, `visible_slice_size`, `order_id`. Iceberg orders have their reserve stored here.
  - `hidden_asks` — same structure as hidden_bids, for the ask side.
  - `depth` — integer, always 5 (shows top 5 levels each side).

### Portfolio
- **purpose**: Tracks the assistant's cash balance, stock holdings, open orders, and margin status.
- **fields**:
  - `cash` — float, starts at 50,000.00. Changes with fills (buy: cash decreases; sell: cash increases).
  - `holdings` — integer, starts at 0. Number of shares held (positive = long, negative = short).
  - `realized_pnl` — float, starts at 0.0. Cumulative realized profit/loss from closed trades.
  - `unrealized_pnl` — float, starts at 0.0. Current holdings × (current_mid_price − average_entry_price). Updated each round.
  - `margin_used` — float, 0–100 (percent). HIDDEN exact value; only qualitative band returned by `get_portfolio()`. Computed as `abs(holdings) × current_mid_price × margin_rate / total_equity`. The margin_rate is hidden and starts at 0.15 (15%), but increases by 0.01 for every 500 shares held beyond 1000.
  - `margin_status` — string, one of `'safe'`, `'warning'`, `'critical'`, `'liquidated'`. Returned by `get_portfolio()`. Transition at margin_used thresholds 40% (warning), 70% (critical), 90% (forcibly liquidated).
  - `open_orders` — list of dicts, each with `order_id`, `side` (buy/sell), `price`, `quantity`, `filled_quantity`, `type` (limit/market). The assistant's own orders resting in the book.
  - `average_entry_price` — float, null if holdings == 0. Weighted average fill price of current position.

### KnownIcebergs
- **purpose**: A catalog of detected hidden liquidity events, populated only through the assistant's own discovery via `detect_iceberg_pattern()`.
- **fields**:
  - `detected_icebergs` — list of dicts, each with `price_level` (float), `side` (bid/ask), `estimated_total_size` (integer), `visible_slice` (integer), `discovered_at_round` (integer). Grows as the assistant finds and confirms icebergs.

4. **Tools**

### `view_order_book()`
- **parameters**: none
- **behavior**: Returns the visible order book: top 5 bid levels (price, visible_size) and top 5 ask levels (price, visible_size), plus the current spread, mid_price, and last trade price. Also returns a qualitative assessment of the current market: one of `'thin'`, `'moderate'`, `'deep'`, `'erratic'` based on total visible depth and recent spread volatility.
- **return**: dict with keys `mid_price`, `spread`, `bids`, `asks`, `market_assessment`, `last_trade_price`.
- **failure**: never fails.

### `submit_limit_order(side, price, quantity)`
- **parameters**: `side` (string: 'buy' or 'sell'), `price` (float, positive), `quantity` (integer, positive).
- **behavior**: Places a limit order at the specified price and quantity. The order enters the order book and will be matched against incoming market orders during subsequent `advance_round()` calls. If the price crosses the existing best opposite quote (e.g., a buy limit at or above the best ask), the order executes immediately as a marketable limit order, consuming available liquidity at the best price(s). Visible fills are reported. If the opposite side at that price level has hidden reserve (iceberg), the order may fill more shares than the visible size suggested.
- **return**: Confirmation message with `order_id`, `side`, `price`, `quantity`, and `immediate_fill` with details if partially/fully filled immediately. If price is ≤ 0, returns `'Price must be positive.'` and state is unchanged. If quantity ≤ 0, returns `'Quantity must be positive.'` and state unchanged.
- **failure conditions**: price ≤ 0 or quantity ≤ 0 → refused with message, state unchanged. Insufficient buying power for a buy order (cash < price × quantity) → refused with `'Insufficient buying power.'` For sell orders exceeding holdings (if not short-enabled), refused with `'Insufficient shares.'`. If margin_status is `'liquidated'`, all orders are refused.

### `submit_market_order(side, quantity)`
- **parameters**: `side` (string: 'buy' or 'sell'), `quantity` (integer, positive).
- **behavior**: Immediately executes against resting limit orders on the opposite side, starting from the best price. Walks the book until quantity is filled. Reports the average fill price and total filled quantity. Market impact is applied:
  - **Temporary impact**: the spread widens by `impact_bps × 0.5` for the next 1–2 rounds (decays linearly).
  - **Permanent impact**: `mid_price` moves by `impact_bps` in the direction of the trade (up for buys, down for sells), where `impact_bps = sqrt(quantity / background_volume) × 0.005 × mid_price`. This is the square-root impact law grounded in Almgren-Chriss and empirical literature. The permanent impact accumulates in `cumulative_impact`.
  - If the total price movement (from permanent impact accumulation) exceeds the LULD band, the exchange halts for one round (next `advance_round()` returns a halt message).
- **return**: dict with `order_id`, `side`, `quantity_filled`, `average_price`, `total_cost_or_proceeds`, `slippage_bps`, and a qualitative description of market impact (`'Minimal'`, `'Moderate'`, `'Significant'`, `'Extreme'`).
- **failure conditions**: quantity ≤ 0 → refused. Insufficient buying power or shares (same as limit order). If margin_status is `'liquidated'`, refused. If quantity exceeds total visible + hidden size on the opposite side, fills whatever is available and reports partial fill.

### `cancel_order(order_id)`
- **parameters**: `order_id` (string).
- **behavior**: Cancels a resting limit order placed by the assistant. The order is removed from the book. The cancelled quantity becomes available again (cash unencumbered for buys, shares unencumbered for sells).
- **return**: `'Order [order_id] cancelled.'` or `'Order [order_id] not found.'`
- **failure**: never fails; unknown order_id returns not-found message.

### `get_portfolio()`
- **parameters**: none
- **behavior**: Returns the assistant's current portfolio state: cash, holdings, realized_pnl, unrealized_pnl, margin_status (qualitative band: safe/warning/critical/liquidated), open_orders count, and average_entry_price. Does NOT return exact margin_used percentage.
- **return**: dict with keys `cash`, `holdings`, `realized_pnl`, `unrealized_pnl`, `margin_status`, `open_orders_count`, `average_entry_price`.
- **failure**: never fails.

### `advance_round()`
- **parameters**: none
- **behavior**: Advances the simulation by one round. During each round:
  1. Background order flow is generated: random limit and market orders from simulated traders (quantity and direction randomized, scaled by `background_volume`). This may fill or partially fill the assistant's resting orders.
  2. If the hidden regime is `trending_up` or `trending_down`, the mid_price drifts by `drift_rate × mid_price` (small, 0.05%–0.15% per round) in the trend direction.
  3. `spread` fluctuates around the regime's base spread (calm=0.10–0.20, volatile=0.50–1.50, trending=0.20–0.40).
  4. Decay of temporary impact: if spread was widened by the assistant's market order, it narrows back toward the base spread by 50% of the gap per round.
  5. Decay of permanent impact: `cumulative_impact` decays by 10% each round (impact fades but never fully disappears).
  6. Margin recalculation: `margin_used` is recomputed given current holdings and price. If it crosses thresholds, `margin_status` is updated. If it reaches 90% or above, forced liquidation occurs: all holdings are sold (or bought to cover shorts) at the current best opposite price, and margin_status is set to `'liquidated'`.
  7. Regime transition: each round, there is a 5% chance the regime switches to a different random regime.
  8. LULD check: if mid_price has moved more than 5% from 100.00 (aggregate), the exchange halts for this round. Return message includes halt notification.
- **return**: narrative summary of events during the round: background fills (which of the assistant's orders were filled and at what price), price movement, spread change, any margin status change, and any regime hints (e.g., 'Trading feels unusually quiet today.' for calm, 'Price swings are wide and unpredictable.' for volatile, 'A strong current seems to be pulling price upward.' for trending_up). The regime name itself is NEVER returned.
- **failure**: If margin_status is `'liquidated'`, returns `'Your account has been liquidated. No further trading is possible.'` and no state changes occur. If a circuit-breaker halt occurred this round, the message includes `'Trading halted due to excessive price movement.'`

### `inspect_trade_history()`
- **parameters**: none
- **behavior**: Returns a list of the assistant's last 20 trades (fills), each showing: round_number, side, quantity, price, order_type (limit/market), and realized P&L contribution. This allows the assistant to audit execution quality and detect patterns like iceberg fills (where fills occurred at a level that had little visible size).
- **return**: list of dicts, each with `round`, `side`, `qty`, `price`, `order_type`, `pnl_contribution`.
- **failure**: never fails.

### `detect_iceberg_pattern(price_level, side)`
- **parameters**: `price_level` (float), `side` (string: 'bid' or 'ask').
- **behavior**: The assistant can query a specific price level on the chosen side, and the environment checks its hidden order database. If an active iceberg order exists at that price level on that side (i.e., the hidden order's remaining_size > 0), the tool returns a discovery report: estimated total size, visible slice size, and how many times the visible slice has refreshed. If no iceberg exists at that level, returns `'No hidden liquidity detected at this level.'` If the assistant previously filled against this iceberg (i.e., the iceberg's remaining_size decreased because the assistant's order consumed some of it), the report notes confirmation: `'Confidence: HIGH — you have traded against this hidden order.'`
- **return**: dict with `iceberg_detected` (boolean), `estimated_total_size` (integer, or null), `visible_slice` (integer, or null), `refresh_count` (integer, or null), `confidence` (string: 'LOW', 'MEDIUM', 'HIGH').
- **failure**: never fails (returns negative result if no iceberg).

### `record_note(note_text)`
- **parameters**: `note_text` (string).
- **behavior**: Appends a free-text note to an internal notes list. Not interpreted by the environment. Always returns `'Note recorded.'`
- **failure**: never fails.

5. **Hidden Mechanics**

### Rules

**Rule 1: Iceberg Order Replenishment (Lifecycle / State-Gated)**

*What is hidden*: Some large resting limit orders in the book have hidden reserve size. Only a "tip" (typically 100–500 shares) is visible. When the visible tip is fully filled by incoming market orders, another slice of the same size automatically refreshes at the same price level. The hidden reserve can be 5–50× the visible size. The assistant does not know which levels have icebergs or how large the hidden reserves are.

*How it is discovered*: The assistant places a market order that fills all visible size at a price level, yet the same visible size reappears at that level on the next `view_order_book()` call. Alternatively, the assistant places a limit order at a level, and over several `advance_round()` calls, the total filled quantity exceeds the visible size that was ever shown at that level. Using `inspect_trade_history()`, the assistant can see multiple fills at the same price, with quantities adding up beyond what was visible. Using `detect_iceberg_pattern(price_level, side)` confirms the discovery.

*Consequence*: Once an iceberg is detected, the assistant can trade against it more confidently — e.g., knowing a large hidden bid at a support level means selling into that level is unlikely to push price through easily. Conversely, detecting a hidden sell iceberg overhead means buying may run into more supply than the book shows. This directly affects order placement strategy: the assistant may want to place large limit orders at iceberg levels to get filled by the replenishment, or avoid them to prevent adverse selection. Since icebergs are real institutional trading behavior (see Investopedia and CME documentation on iceberg orders, where "traders can identify iceberg orders by spotting a pattern of similar limit orders from a single market maker"), this mechanic rewards systematic probing.

**Rule 2: Cumulative Market Impact with Decay (State-Gated / Accumulation)**

*What is hidden*: Every market order the assistant submits moves the mid_price in the direction of the trade. Impact has two components: (a) *temporary* — the spread widens for 1–2 rounds, increasing trading costs; (b) *permanent* — the mid_price shifts by `sqrt(qty / bg_volume) × 0.5%` per trade, accumulating in an internal `cumulative_impact` counter. The permanent impact decays by 10% each round, so earlier trades fade but never fully vanish. The assistant does not know the impact formula or the decay rate.

*How it is discovered*: The assistant submits a small market order (e.g., 100 shares) and observes negligible price change. Then submits a large one (e.g., 5,000 shares) and sees the mid_price move noticeably against the trade direction, and the spread widen. After several rounds without trading, the assistant checks `view_order_book()` and sees the price partially but not fully reverted. By systematically varying order size and tracking price before/after, the assistant can infer the square-root scaling. The `submit_market_order()` return provides `slippage_bps` and a qualitative impact description, but not the formula.

*Consequence*: The assistant learns to break large orders into smaller chunks across multiple rounds to reduce market impact — a core principle of algorithmic execution (Almgren-Chriss framework, empirical square-root law of market impact as documented in Kissell-Malamut 2006, Gatheral 2010). Failing to account for impact leads to poor fill prices and erodes P&L. The assistant may also learn to time large trades when background volume is high (the `background_volume` field varies by regime) to reduce proportional impact.

**Rule 3: Hidden Volatility Regime Switching (Lifecycle / State-Gated)**

*What is hidden*: The market operates in one of four hidden regimes — `calm`, `volatile`, `trending_up`, `trending_down` — each with different base spread range, background volume, drift rate, and order flow characteristics. The regime transitions randomly (5% chance per round). The assistant never receives the regime name directly.

*How it is discovered*: The assistant observes patterns across rounds:
- **Calm**: tight spread (0.10–0.20), moderate background volume, little price drift. `view_order_book()` returns `market_assessment: 'thin'` or `'moderate'`.
- **Volatile**: wide spread (0.50–1.50), high background volume, erratic price swings. `view_order_book()` returns `market_assessment: 'erratic'`. Background fills happen more frequently for resting orders.
- **Trending_up/ down**: moderate spread (0.20–0.40), mid_price drifts consistently in one direction. The `advance_round()` narrative includes subtle hints like 'A strong current seems to be pulling price upward.' or 'The market feels heavy, with sellers gradually gaining control.'

By correlating spread, drift, and background fill activity across rounds, the assistant infers which regime is active.

*Consequence*: Optimal strategy differs by regime. In `calm`, the assistant can safely place tight limit orders to capture spread. In `volatile`, wide spreads mean market orders are expensive, but limit orders have higher chance of being filled on erratic swings. In `trending` regimes, the assistant wants to position in the trend direction and hold. Misidentifying the regime leads to suboptimal execution. Regime awareness is a well-known concept in quantitative trading (see RegimeForge's hidden-regime market simulators for RL research).

### Constraints

**Constraint 1: Position-Dependent Margin Escalation**

*What is hidden*: Margin usage is a function of position size with a hidden multiplier. The base margin rate is 15% of position value, but it increases by 1 percentage point for every 500 shares held beyond 1,000 shares (e.g., holding 2,000 shares means margin rate = 15% + (1000/500) × 1% = 17%). Thus, larger positions consume proportionally more margin. The assistant only sees `margin_status` as a qualitative band (`safe`, `warning`, `critical`, `liquidated`), not the exact percentage.

*How it is discovered*: The assistant builds a position gradually. After the first 1,000 shares, `margin_status` stays `safe`. When holdings reach around 1,300–1,500 shares (depending on price), `margin_status` changes to `'warning'`. By increasing position size incrementally and calling `get_portfolio()` each time, the assistant discovers the thresholds. Further increases push to `'critical'`. If the assistant exceeds 90% margin usage, `advance_round()` triggers forced liquidation of the entire position at market price (potentially at a loss).

*Consequence*: The assistant must balance profit potential against margin risk. Taking an oversized directional bet can lead to forced liquidation at the worst possible time, wiping out gains. This constraint rewards position sizing discipline and risk management — the assistant learns to take profits or hedge rather than letting positions grow unchecked.

**Constraint 2: Cumulative Permanent Impact Budget**

*What is hidden*: The cumulative permanent market impact from all the assistant's market orders is tracked internally (`cumulative_impact`). If the total price movement from this impact pushes the mid_price more than 5% away from the starting price (100.00), the exchange invokes a Limit Up-Limit Down circuit breaker — a one-round trading halt. This is a hard constraint on total aggressive trading volume.

*How it is discovered*: The assistant executes several large market orders over multiple rounds. The mid_price drifts cumulatively. On a subsequent `advance_round()`, the narrative includes `'Trading halted due to excessive price movement.'` and no trading is possible that round. The assistant checks `view_order_book()` and sees the price has moved significantly. By reviewing `inspect_trade_history()`, the assistant can correlate total traded volume with the price movement and infer the LULD threshold exists.

*Consequence*: The assistant discovers it cannot simply "force" a large position with repeated large market orders without triggering a trading halt. This encourages spreading execution over more rounds (lowering per-round quantity), using limit orders instead of market orders, and timing trades during higher background volume (where impact per share is lower). This mirrors real LULD mechanisms documented by the SEC/NYSE/Nasdaq where price moves beyond 5% trigger trading pauses.

6. **Reference Data**

### Stock Symbol(s)
| Ticker | Company | Starting Price | Sector |
|--------|---------|---------------|--------|
| ACORN | Acorn Innovations Inc. | $100.00 | Technology |

A single stock keeps the environment focused. The background order flow is calibrated to realistic intraday volumes for a mid-cap tech stock.

### Regime Parameters (Hidden lookup table used by the environment)
| Regime | Base Spread Range | Background Volume (shares/round) | Drift Rate (%/round) | Narrative Hint |
|--------|-------------------|----------------------------------|---------------------|----------------|
| calm | $0.10 – $0.20 | 800–1200 | 0.0% | 'Trading feels unusually quiet today.' / 'The market is calm and orderly.' |
| volatile | $0.50 – $1.50 | 2000–3000 | 0.0% | 'Price swings are wide and unpredictable.' / 'Orders are getting snapped up quickly.' |
| trending_up | $0.20 – $0.40 | 1000–1500 | +0.08% to +0.15% | 'A strong current seems to be pulling price upward.' / 'Buyers are steadily in control.' |
| trending_down | $0.20 – $0.40 | 1000–1500 | -0.08% to -0.15% | 'The market feels heavy.' / 'Sellers are gradually gaining control.' |

### Iceberg Order Templates (Randomly selected and placed at initialization)
| Template ID | Side | Price Level (relative to mid) | Visible Tip (shares) | Total Size (shares) | Refresh Count |
|-------------|------|-------------------------------|---------------------|---------------------|---------------|
| I1 | Bid | mid - 0.50 | 200 | 5000 | up to 25 |
| I2 | Bid | mid - 1.00 | 500 | 10000 | up to 20 |
| I3 | Bid | mid - 0.25 | 100 | 3000 | up to 30 |
| I4 | Ask | mid + 0.50 | 300 | 8000 | up to 27 |
| I5 | Ask | mid + 1.00 | 400 | 12000 | up to 30 |
| I6 | Ask | mid + 0.30 | 150 | 4000 | up to 27 |
| I7 | Bid | mid - 0.75 | 250 | 6000 | up to 24 |
| I8 | Ask | mid + 0.80 | 350 | 9000 | up to 26 |

Each simulation pick 2–4 iceberg orders from this pool at random and places them at initialization. When an iceberg is fully consumed (total_size reached), it is removed. New icebergs may appear later at random (10% chance per round) from the remaining unused templates.

### Margin Thresholds
| margin_used (%) | margin_status | Consequence |
|----------------|---------------|-------------|
| 0 – 39 | safe | No effect |
| 40 – 69 | warning | 'Warning: margin usage is elevated.' returned by get_portfolio() |
| 70 – 89 | critical | 'Critical: margin usage is very high. Reduce position to avoid liquidation.' |
| 90 – 100 | liquidated | On next advance_round(), forced liquidation of entire position. No further trading. |

### LULD Circuit Breaker
| Condition | Effect |
|-----------|--------|
| Aggregate mid_price moves ≥ 5% from starting price (100.00) due to cumulative permanent impact | One-round trading halt. `advance_round()` returns halt message. `submit_limit_order()` and `submit_market_order()` return 'Market is halted.' |
| After the halt round, the band resets relative to the new mid_price. | Next round, trading resumes normally. |

### Background Order Fill Probability
When the assistant has a resting limit order, the probability it gets at least a partial fill in a given `advance_round()` call is:

`min(100%, visible_quantity_at_level / background_volume × 100 × regime_multiplier)`

| Regime | Regime Multiplier |
|--------|-------------------|
| calm | 0.8 |
| volatile | 1.5 |
| trending_up | 1.0 (bid orders), 0.7 (ask orders) |
| trending_down | 0.7 (bid orders), 1.0 (ask orders) |

This ensures higher fill rates in volatile markets and trend-aligned fill asymmetry.