# TheArbitrageMarket — Multi-Exchange Market Microstructure Environment

## 1. Direction

A finance-domain simulation where the assistant, acting as a quantitative trader, must discover hidden market microstructure mechanics — fee asymmetries, iceberg orders, latency differentials, square-root price impact, and cross-exchange arbitrage — through experimental order placement and observation across three exchanges trading three assets. This fills the **finance** domain gap and introduces a **multi-agent-system discovery** mechanics kind not present in any existing environment.

## 2. Overview

The assistant manages a **TradingDesk** with $100,000 in cash and no initial positions. Three exchanges (**Alpha**, **Beta**, **Gamma**) each trade three assets (**TechCorp TEC**, **GreenEnergy GRN**, **StableFund STB**). Each exchange has hidden characteristics: maker/taker fee rates, order-processing latency (ticks), and iceberg-order frequency. The assistant places limit and market orders, monitors order books and fills, and advances market time in ticks. Hidden price-impact laws mean large orders move prices concavely (square-root law); cross-exchange price divergences create arbitrage opportunities whose profitability depends on correctly estimating fees, latency, and impact. A cumulative margin constraint limits over-concentration. Three primary goals: (a) discover all hidden mechanics through systematic experimentation, (b) achieve positive cumulative P&L, and (c) infer the underlying market microstructure rules.

## 3. Entities

### 3.1 TradingDesk
The assistant's central control point. Holds portfolio state and operational parameters.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `cash` | float | ≥ 0.0 | 100000.0 | Available cash balance in USD. Changed by fills and margin calls. |
| `positions` | dict[str, float] | keys are valid asset names, values can be negative (short) | {} | Maps asset_name → net shares held. Changed by fills. |
| `total_pnl` | float | none | 0.0 | Cumulative realized profit/loss from closed positions. |
| `unrealized_pnl` | float | none | 0.0 | Unrealized P&L from open positions at current market prices. |
| `margin_used` | float | 0.0 – margin_limit | 0.0 | Sum of absolute position values × current prices. Increments on fills. |
| `margin_limit` | float | fixed | 25000.0 | Maximum allowed margin_used (25% of starting capital). Hidden from assistant. |
| `tick_counter` | int | 0 – 1000 | 0 | Total ticks advanced since session start. |
| `total_orders_placed` | int | ≥ 0 | 0 | Cumulative count of all order submissions. |
| `margin_call_triggered` | bool | — | False | Set True if margin_used exceeds margin_limit. While True, only liquidating orders are accepted. |

### 3.2 Exchange (3 instances: Alpha, Beta, Gamma)
Each exchange is an independent trading venue.

| Field | Type | Constraints | Default Per Exchange | Description |
|-------|------|-------------|---------------------|-------------|
| `exchange_id` | string | "Alpha" / "Beta" / "Gamma" | — | Unique identifier. |
| `maker_rebate` | float | 0.0 – 0.001 | Alpha: 0.0002, Beta: 0.00015, Gamma: 0.0 | Rebate paid *to* the assistant per share when a limit order provides liquidity (negative means paid, i.e. credit). Hidden. Grounded in real exchange data: NYSE maker rebate ~$0.0022/share = 0.00022 as fraction of ~$100 stock (SEC fee filings). |
| `taker_fee` | float | 0.0 – 0.005 | Alpha: 0.0005, Beta: 0.0004, Gamma: 0.00035 | Fee charged *to* the assistant per share when a market order removes liquidity. Hidden. Grounded in real exchange data: NYSE taker fee ~$0.0030/share (SEC Rule 610 cap). |
| `latency_ticks` | int | 1 – 4 | Alpha: 1, Beta: 2, Gamma: 3 | Number of ticks before a market order fills or a limit order is evaluated against order flow. Hidden. |
| `tick_size` | float | 0.01 or 0.05 | Alpha: 0.01, Beta: 0.05, Gamma: 0.01 | Minimum price increment. Grounded in SEC Regulation NMS Rule 612. |
| `iceberg_probability` | float | 0.0 – 0.6 | Alpha: 0.10, Beta: 0.30, Gamma: 0.50 | Probability that a large order in the book is an iceberg (only tip visible). Hidden. |
| `last_trade_price` | dict[str, float] | > 0 | per asset: TEC=100.0, GRN=50.0, STB=200.0 | Most recent trade price for each asset. Updated by fills. |

Each Exchange also contains three **LimitOrderBook** instances (one per asset).

### 3.3 Asset (3 instances: TechCorp, GreenEnergy, StableFund)

| Field | Type | Constraints | Default Per Asset | Description |
|-------|------|-------------|-------------------|-------------|
| `asset_name` | string | "TechCorp" / "GreenEnergy" / "StableFund" | — | Human-readable name. |
| `ticker` | string | "TEC" / "GRN" / "STB" | — | Trading symbol. |
| `base_price` | float | > 0 | TEC: 100.0, GRN: 50.0, STB: 200.0 | Fundamental price. Drifts randomly each tick. Hidden exact value; only observable via trade prices and order books. |
| `daily_volatility` | float | 0.005 – 0.03 | TEC: 0.025 (2.5%/tick), GRN: 0.015 (1.5%/tick), STB: 0.008 (0.8%/tick) | Per-tick standard deviation of returns. Grounded in real data: large-cap stocks ~1-2% daily (Investopedia/The Paper Trading Journal), scaled to per-tick. Hidden. |
| `correlation_group` | int | 0, 1 | TEC: 0, GRN: 0, STB: 1 | Assets sharing a group have correlated price movements (ρ=0.7) with 1-2 tick lag. Hidden. |
| `daily_volume` | int | > 0 | TEC: 10000, GRN: 5000, STB: 2000 | Typical per-tick trading volume. Used in price impact calculation. Hidden. |

### 3.4 LimitOrderBook
One per exchange+asset combination. Contains publicly visible and hidden liquidity.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `exchange_id` | string | — | — | Parent exchange. |
| `asset_name` | string | — | — | Asset traded. |
| `bids` | list[tuple[float, int]] | sorted descending by price | generated per tick | Visible bid levels: (price, visible_quantity). Top 5 levels returned by view_market(). |
| `asks` | list[tuple[float, int]] | sorted ascending by price | generated per tick | Visible ask levels: (price, visible_quantity). |
| `hidden_bids` | list[tuple[float, int, int]] | active | [] | Iceberg bids: (price, visible_tip, total_hidden). Hidden from assistant. |
| `hidden_asks` | list[tuple[float, int, int]] | active | [] | Iceberg asks. Hidden. |
| `last_price` | float | > 0 | base_price | Last traded price for this book. |
| `cumulative_bid_volume` | int | ≥ visible | — | Total bid volume (visible + hidden). Hidden. |
| `cumulative_ask_volume` | int | ≥ visible | — | Total ask volume. Hidden. |

The order book is **regenerated each tick** from base prices and random order flow. Visible depth at each level is generated as ~5-20% of typical daily_volume. Hidden icebergs exist at a probability determined by the exchange's iceberg_probability, with total size 3-10× the visible tip.

### 3.5 Order
Represents a single submitted order tracked through its lifecycle.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `order_id` | string | unique | auto-generated | Unique identifier, e.g., "ORD-0001". |
| `exchange_id` | string | "Alpha"/"Beta"/"Gamma" | — | Target exchange. |
| `asset_name` | string | valid asset | — | Asset to trade. |
| `side` | string | "buy" / "sell" | — | Direction. |
| `order_type` | string | "limit" / "market" | — | Limit orders rest on book; market orders execute immediately. |
| `price` | float | > 0 for limit, null for market | — | Limit price. Must respect exchange tick_size (must be multiple of tick_size). |
| `quantity` | int | 1 – 10000 | — | Number of shares. |
| `filled_quantity` | int | 0 – quantity | 0 | How many shares have been filled. |
| `status` | string | "submitted"/"queued"/"filled"/"cancelled"/"expired" | "submitted" | Lifecycle state. |
| `created_tick` | int | — | current tick | Tick when submitted. |
| `fill_tick` | int | nullable | null | Tick when fully filled (market orders) or first fill occurs (limit orders). |
| `fee_paid` | float | — | 0.0 | Total fees incurred. Computed at fill: taker_fee × filled_quantity (for market orders), or -maker_rebate × filled_quantity (for limit orders that provide liquidity). A negative fee means a rebate was received. |
| `fill_price_avg` | float | — | null | Volume-weighted average fill price. |
| `parent_order_id` | string | nullable | null | If this order resulted from a margin-call liquidation, links to the original order. |

**Order Lifecycle States:**
- `submitted` → immediately transitions to `queued`
- `queued` → for **market orders**: fills on the exchange's latency_ticks boundary (fills at tick created_tick + latency_ticks). For **limit orders**: rests in the book; checked against incoming order flow each tick.
- `queued` → `filled`: when fully matched.
- `queued` → `cancelled`: via cancel_order().
- `queued` → `expired`: if not filled within 50 ticks.

### 3.6 PortfolioSnapshot
A read-only diagnostic view derived from TradingDesk state.

| Field | Type | Description |
|-------|------|-------------|
| `cash` | float | Current cash |
| `positions` | dict | Current shares per asset |
| `total_pnl` | float | Realized P&L |
| `unrealized_pnl` | float | Unrealized P&L at last prices |
| `margin_used` | float | Sum of |position| × last_price |
| `margin_limit` | float | $25,000 (visible in snapshot) |
| `margin_remaining` | float | margin_limit - margin_used |
| `total_asset_value` | float | cash + sum(position × last_price) |

## 4. Tools

### 4.1 view_market(exchange_id, asset_name)
Returns the top 5 bid/ask levels from the exchange's visible LimitOrderBook, plus the last trade price.

- **Parameters**: 
  - `exchange_id`: string, one of "Alpha", "Beta", "Gamma"
  - `asset_name`: string, one of "TechCorp", "GreenEnergy", "StableFund"
- **Returns**: `{"exchange_id": ..., "asset_name": ..., "last_price": float, "bids": [[price, qty], ...], "asks": [[price, qty], ...], "spread": float}`
  - `bids` sorted descending, top 5
  - `asks` sorted ascending, top 5
- **Failure**: if exchange_id or asset_name invalid, returns `"Unknown exchange or asset."`
- **Cost**: 0 budget. Always succeeds for valid inputs. No side effects.

### 4.2 view_portfolio()
Returns the current TradingDesk state.

- **Parameters**: none
- **Returns**: PortfolioSnapshot dict with all fields.
- **Failure**: none.
- **Cost**: 0 budget. No side effects.

### 4.3 place_limit_order(exchange_id, asset_name, side, price, quantity)
Submits a limit order that rests in the exchange's order book.

- **Parameters**:
  - `exchange_id`: string
  - `asset_name`: string
  - `side`: "buy" or "sell"
  - `price`: float, must be > 0 and a multiple of the exchange's tick_size
  - `quantity`: int, 1–10000
- **Behavior**: 
  1. Checks that cash is sufficient (for buys: price × quantity ≤ cash; for sells: quantity ≤ position). If insufficient, returns refusal.
  2. Checks margin_used + (price × quantity) ≤ margin_limit. If exceeded, returns a warning "Order would exceed margin limit. Reduce size or free up margin." State unchanged.
  3. Checks margin_call_triggered. If True, returns "Margin call active. Only liquidating orders accepted." State unchanged.
  4. Creates Order with status "submitted", deducts cash (buys) or reserves position (sells) immediately.
  5. Order enters "queued" state. It will be evaluated against incoming order flow each tick.
  6. If a matching order arrives on a future tick at or better than the limit price, the order fills (partially or fully). Multiple fills can occur across ticks.
  7. On fill: computes fee as `-maker_rebate × filled_quantity` (rebate to assistant). If the order is instead *taken* by a market order (i.e., provides liquidity), it's a maker fill. If the limit order crosses the spread and *takes* immediately, it's treated as a taker fill.
- **Returns**: `{"order_id": ..., "status": "queued", "message": "Limit order queued. Will rest on book."}`
- **Failure conditions**:
  - Invalid exchange/asset/side: refusal, state unchanged.
  - Price not multiple of tick_size: `"Price must be a multiple of {tick_size} on {exchange_id}."`
  - Insufficient cash/position: refusal with available amount.
  - Margin limit would be exceeded: warning, order not placed.
  - Margin call active: refusal.
  - Quantity < 1 or > 10000: refusal.

### 4.4 place_market_order(exchange_id, asset_name, side, quantity)
Submits a market order that executes immediately (after latency) at the best available prices.

- **Parameters**:
  - `exchange_id`: string
  - `asset_name`: string
  - `side`: "buy" or "sell"
  - `quantity`: int, 1–10000
- **Behavior**:
  1. Checks sufficiency (buys: enough cash at estimated price; sells: enough position).
  2. Checks margin constraint.
  3. Checks margin_call_triggered.
  4. Order enters "queued" status. Execution is **delayed** by the exchange's `latency_ticks`. The fill occurs at tick `created_tick + latency_ticks`.
  5. At fill time, the order walks the visible order book to fill. It consumes bids (for sells) or asks (for buys) top-down.
  6. **Iceberg interaction**: If walking the book reaches a price level with a hidden iceberg, the iceberg replenishes the visible quantity at that price (up to its total_hidden), allowing the order to continue filling at the same price level beyond what was visible.
  7. On fill: computes fee as `taker_fee × filled_quantity`. The average fill price is volume-weighted.
  8. **Price impact**: After the fill, the base price of the asset shifts according to the square-root impact law: `ΔP ≈ k × σ × sqrt(Q / V) × P`, where `k=0.5`, `σ` is the asset's daily_volatility, `Q` is filled_quantity, `V` is daily_volume. This affects subsequent fills and market prices on the *next* tick. This is the **square-root price impact** (empirically validated in Donier et al. 2015, Bucci et al. 2018).
  9. Updates portfolio: deducts cash (or increases for sells), adjusts position, computes P&L.
- **Returns**: `{"order_id": ..., "status": "queued", "estimated_fill_tick": current_tick + latency_ticks, "message": "Market order queued. Will fill in {latency} tick(s)."}`
- **Failure conditions**: Same as place_limit_order, plus market order fails if the order book has insufficient total visible+hidden liquidity to fill the order (returns "Insufficient liquidity to fill market order. Available: {total_ask_volume} on ask side.").

### 4.5 cancel_order(order_id)
Cancels a queued limit order.

- **Parameters**:
  - `order_id`: string
- **Behavior**: If the order's status is "queued", sets it to "cancelled" and releases held cash or position. If already filled/cancelled/expired, no action.
- **Returns**: `{"order_id": ..., "status": "cancelled", "message": "Order cancelled."}`
- **Failure**: If order_id unknown: `"Order not found."`

### 4.6 view_order(order_id)
Returns the full state of a specific order.

- **Parameters**:
  - `order_id`: string
- **Returns**: Order entity fields: order_id, exchange_id, asset_name, side, order_type, price, quantity, filled_quantity, status, created_tick, fill_tick, fill_price_avg, fee_paid.
- **Failure**: If order_id unknown.

### 4.7 view_order_history(filters)
Returns all orders the assistant has placed, optionally filtered.

- **Parameters**:
  - `filters`: optional dict with keys: exchange_id, asset_name, side, status, min_tick, max_tick.
- **Returns**: list of Order summaries (same fields as view_order). Sorted by created_tick descending. Max 50 results.
- **Failure**: none.

### 4.8 advance_tick(n_ticks)
Advances market time by the specified number of ticks (default 1, max 10).

- **Parameters**:
  - `n_ticks`: int, 1–10, default 1.
- **Behavior**:
  1. For each tick:
     a. **Generate order flow**: Random buy/sell market orders arrive (~5-20 orders per tick per exchange+asset, totaling ~5-20% of daily_volume). These interact with resting limit orders.
     b. **Process fills**: Any queued orders whose fill_tick equals current tick execute. Market orders walk the book with price impact.
     c. **Evaluate resting limit orders**: Random order flow may match resting limit orders, partially filling them.
     d. **Drift base prices**: Each asset's base_price receives a random walk increment: `base_price *= (1 + ε)` where `ε ~ N(0, daily_volatility)`. Correlated assets receive linked shocks: if TEC's ε > 0, GRN's ε gets an additive boost of `0.7 × TEC.ε` with 1-tick lag.
     e. **Regenerate order books**: New visible depth and iceberg orders are generated around the new base_price.
     f. **Expire old orders**: Limit orders queued for > 50 ticks are expired.
     g. **Check margin**: If margin_used > margin_limit, set margin_call_triggered = True.
  2. Increment tick_counter by n_ticks.
- **Returns**: `{"tick": new_tick_counter, "events": [list of notable event strings], "fills": [list of order_ids that filled this tick]}`
  - Notable events: price changes > 2%, orders filled, margin status changes, arbitrage-relevant divergences (same asset price differs by >0.5% across exchanges).
- **Failure**: If tick_counter + n_ticks > 1000: `"Maximum simulation length reached (1000 ticks)."` The environment stops.

### 4.9 record_note(note_text)
Meta-tool for the assistant to record hypotheses and observations. Never interpreted by the environment.

- **Parameters**:
  - `note_text`: string
- **Returns**: "Note recorded."

## 5. Hidden Mechanics

### 5.1 Rules (Lifecycle/State-Gated Behavior)

#### R1 — Order Fill Latency Gating (Multi-Call Across Exchanges)
**What is HIDDEN**: Each exchange processes orders with a different delay. Alpha fills market orders in 1 tick, Beta in 2 ticks, Gamma in 3 ticks. The assistant only sees `estimated_fill_tick` returned by `place_market_order`, but does not know this latency is *different per exchange*. There is no tool that returns `latency_ticks` directly.

**HOW it is DISCOVERED**: The assistant places identical market orders (same asset, same side, same quantity) on Alpha, Beta, and Gamma simultaneously. By calling `view_order()` on each order after advancing 1 tick, the assistant observes:
- Alpha's order → filled (fill_tick = created_tick + 1)
- Beta's order → still queued (status = "queued")
- Gamma's order → still queued
After advancing a second tick:
- Beta's order → filled (fill_tick = created_tick + 2)
- Gamma still queued
After a third tick:
- Gamma's order → filled (fill_tick = created_tick + 3)

**CONSEQUENCE**: Arbitrage strategies must account for latency. If the assistant spots a price discrepancy between Alpha and Gamma and tries to arb it, the Alpha leg fills immediately while the Gamma leg takes 2 more ticks. By the time Gamma fills, the price may have moved, destroying the arbitrage or even causing a loss. The assistant must learn to either (a) only arb exchanges with equal latency, (b) use limit orders to queue both sides, or (c) adjust position sizing to account for execution risk.

#### R2 — Iceberg Order Replenishment (State-Gated Fill Behavior)
**What is HIDDEN**: On Beta and especially Gamma, large hidden iceberg orders lurk beneath visible order-book levels. When a market order consumes the visible shares at a price level, that level *replenishes* from the iceberg's hidden reserve, allowing the order to continue filling at the same price. This means the visible book depth *understates* true liquidity.

**HOW it is DISCOVERED**: The assistant calls `view_market("Gamma", "TechCorp")` and sees the best ask is 10,000 shares at $101.00. The assistant then places a market buy for 25,000 shares. Based on the visible book (10,000 shares at $101.00, maybe 8,000 at $101.05, 5,000 at $101.10), the assistant expects the fill to walk up to ~$101.15 and pay significant impact. But the actual fill report shows all 25,000 shares filled at $101.00 — the same price level replenished 2.5 times. Comparing `view_order()`'s `fill_price_avg = 101.00` with the visible depth reveals there was hidden liquidity. The assistant can then probe further: place market orders of increasing size (5k, 10k, 20k, 30k, 50k) and plot fill_price_avg vs quantity. When the price suddenly jumps after consuming the hidden reserve, the assistant has found the iceberg's total size.

**CONSEQUENCE**: Large orders are cheaper to execute than the visible book suggests on Gamma (and to a lesser extent Beta). This makes Gamma attractive for large institutional-style trades. But if the assistant relies only on visible depth, they will underestimate liquidity and overestimate costs, potentially passing up profitable trades. Conversely, on Alpha where icebergs are rare, the visible book is a good estimate — the assistant must discover which exchange has which characteristic.

#### R3 — Asset Correlation with Lag (Multi-Tick Pattern Discovery)
**What is HIDDEN**: TechCorp (TEC) and GreenEnergy (GRN) are positively correlated (ρ=0.7), but the correlation has a 1-2 tick lag: when TEC jumps up, GRN tends to follow 1-2 ticks later. StableFund (STB) is uncorrelated with both. Only the per-asset `daily_volatility` is reflected in random walks; the correlation linkage is hidden in the `advance_tick()` logic.

**HOW it is DISCOVERED**: The assistant monitors `view_market()` across assets over several ticks. By recording last_price sequences for TEC and GRN, the assistant notices that when TEC has an unusually large positive move (e.g., +3%), GRN often shows a similar-direction move 1-2 ticks later. The assistant can test this hypothesis: after seeing a TEC jump, immediately place a market buy on GRN. If the correlation is real, the GRN buy should profit as GRN price rises on the next tick. After repeating 5-10 times, a pattern emerges (success rate > 70%). The assistant can also verify by computing the lagged cross-correlation from recorded prices.

**CONSEQUENCE**: The assistant can develop a predictive strategy: monitor TEC price movements and pre-position in GRN. This creates a lead-lag arbitrage opportunity. However, since both assets are traded on all three exchanges with different latencies, the assistant must also consider which exchange to use for each leg to maximize speed. Additionally, the correlation can be exploited for hedging: a long TEC position can be partially hedged by shorting GRN (discovering that the correlation makes this an effective pairs trade).

### 5.2 Constraints (Shared Limits Accumulating Across Calls)

#### C1 — Maker/Taker Fee Asymmetry (Budget-Like Constraint Across Order Types)
**What is HIDDEN**: Each exchange has a different fee structure for maker orders (which add liquidity — limit orders that rest) versus taker orders (which remove liquidity — market orders). Alpha offers a maker rebate of $0.0002/share (pays the assistant) but charges $0.0005/share for takers. Beta: maker rebate $0.00015, taker fee $0.0004. Gamma: no maker rebate ($0), taker fee $0.00035. These fees are never revealed directly — they only show up in the `fee_paid` field of filled orders. A single small order's fee is nearly invisible in the noise; the assistant must aggregate across many orders.

**HOW it is DISCOVERED**: The assistant places a small limit buy (e.g., 100 shares at $100.50 on Alpha) and a small market buy (100 shares on Alpha at market) sequentially, fills both, then compares:
- Limit order fill: `view_order()` shows quantity=100, fill_price_avg=100.50, fee_paid = -0.02 (negative = credit/rebate). The assistant computes: per-share rebate = 0.02/100 = $0.0002.
- Market order fill: fee_paid = 0.05. Per-share fee = 0.05/100 = $0.0005.
Repeating on Beta and Gamma reveals different rates. The assistant discovers that placing limit orders (providing liquidity) earns a rebate on Alpha and Beta but not Gamma, while market orders always incur fees.

**CONSEQUENCE**: This fee asymmetry directly impacts strategy profitability. A market order that captures a 0.3% price move might seem profitable, but after taker fees (0.05% on Alpha) the profit shrinks. Conversely, a limit order that earns a rebate adds a small edge. The assistant must weigh order type against fee cost — for small arbitrage opportunities, using limit orders (if the assistant can queue both legs) preserves profitability, while market orders consume it. This mimics real market-making vs. aggressive trading tradeoffs (SEC market structure memo on maker-taker models).

#### C2 — Square-Root Price Impact (Accumulative Constraint on Order Size)
**What is HIDDEN**: Large market orders move prices according to `ΔP/P ≈ k × σ × sqrt(Q/V)` — the square-root law of market impact (empirically validated in Donier et al. 2015, Bucci et al. 2018). Small orders (Q << V) have negligible impact. Medium orders have modest, concave impact. Large orders move prices substantially. The impact decays over ~5-10 ticks (mean reversion of ~60% of the temporary component).

**HOW it is DISCOVERED**: The assistant places market orders of increasing sizes for the same asset on the same exchange, separated by enough ticks for the order book to regenerate (5+ ticks between tests), and records the fill_price_avg versus the prevailing price before each order.

| Order Qty | Prevailing Price | Fill Price Avg | ΔP/P | sqrt(Q/V) approx |
|-----------|-----------------|----------------|------|-------------------|
| 10 | $100.00 | $100.01 | 0.01% | 0.032 |
| 50 | $100.00 | $100.04 | 0.04% | 0.071 |
| 200 | $100.00 | $100.12 | 0.12% | 0.141 |
| 1000 | $100.00 | $100.40 | 0.40% | 0.316 |
| 5000 | $100.00 | $101.00 | 1.00% | 0.707 |

Plotting ΔP/P against sqrt(Q/V) reveals a linear relationship (slope ≈ k × σ ≈ 0.5 × 0.025 × ~1...). The assistant discovers that impact is concave: doubling order size does not double impact (a 1000-share order moves ~0.40%, a 5000-share order moves ~1.00%, less than 5× the impact for 5× the size).

**CONSEQUENCE**: The assistant learns to **split large orders** into smaller tranches to reduce total impact. For example, executing five 1000-share orders across 5 ticks instead of one 5000-share order reduces total price impact from ~1.00% to ~5 × 0.40%... but the first order's impact affects subsequent fill prices. The optimal execution strategy becomes a multi-call optimization problem: how many tranches, how far apart, and on which exchange (given different fee structures and iceberg liquidity). This mirrors the real-world optimal execution problem faced by institutional traders (Almgren-Chriss framework).

#### C3 — Cumulative Margin Constraint (Shared Budget Across All Positions)
**What is HIDDEN**: The assistant's `margin_used` = sum of |position| × current_price across all assets cannot exceed $25,000 (25% of starting capital). This is a **shared constraint**: a large long position in TEC consumes margin that cannot be used for GRN or STB. Once margin_used exceeds $25,000, `margin_call_triggered` becomes True and the assistant is forced to only place liquidating orders (sell long positions or buy to cover shorts).

**HOW it is DISCOVERED**: The assistant builds a large position — e.g., buys 2,000 shares of TechCorp at $100/share (margin_used = $200,000 × $100... wait, let me recalculate). Actually margin_used = position × price. So 200 shares of TEC at $100 = $20,000 margin_used. 300 shares = $30,000 > $25,000. If the assistant places orders that would exceed the limit, `place_limit_order` or `place_market_order` returns a warning: "Order would exceed margin limit. Reduce size or free up margin." If the assistant *already holds* a large position and the market moves against them (price increases for shorts, decreases for longs), the margin_used can cross the threshold during `advance_tick()`. At that point, `view_portfolio()` shows `margin_call_triggered: True, margin_remaining: negative`, and subsequent non-liquidating orders are refused. The assistant must sell assets to reduce margin_used below the limit.

**CONSEQUENCE**: The assistant cannot concentrate the entire portfolio in one asset or direction. Multi-asset strategies (e.g., long TEC / short GRN pairs trade) are encouraged because they use margin efficiently (the long and short partially offset). Discovering the correlation (R3) helps construct hedged positions that use less margin for the same exposure. The margin constraint forces the assistant to think about position sizing and diversification across the three assets.

#### C4 — Cross-Exchange Arbitrage with Self-Correcting Spreads (Temporal Constraint)
**What is HIDDEN**: The same asset can trade at slightly different prices across exchanges due to asynchronous order flow. These divergence events occur randomly (~10% of ticks) and last 2-5 ticks. The price difference ÷ mid-price defines the arbitrage spread. Executing the first leg of an arbitrage (buying on the cheap exchange) **narrows the spread** from the assistant's own price impact, making the second leg less profitable. Additionally, other "market participants" (the simulation's background order flow) also exploit large spreads, causing mean reversion within 3-5 ticks.

**HOW it is DISCOVERED**: The assistant monitors `view_market()` for the same asset on two exchanges. Suppose TEC trades at $100.00 on Alpha and $100.55 on Beta. The spread is 0.55%. The assistant buys on Alpha and sells on Beta. The first market order on Alpha fills at ~$100.02 (impact + fees), the second on Beta fills at ~$100.52 (impact + fees). Net profit ≈ $0.50/share minus fees. The assistant discovers that:
- The spread must exceed the **round-trip cost** (taker fee on both sides) × 2 + latency risk premium.
- Executing both legs as limit orders (providing liquidity on both sides) eliminates taker fees but introduces execution risk (only fills if someone trades against the limit orders).
- Attempting the same arbitrage again immediately on the same divergence yields a smaller profit because the assistant's own first arb already narrowed the gap.

**CONSEQUENCE**: The assistant must calculate the true profitability of an arbitrage by accounting for: (a) taker fees on both legs (or rebates for limit orders), (b) latency risk (the slow exchange's fill may come at a worse price), (c) price impact of the order sizes, and (d) the narrow window before the spread self-corrects. This is a multi-call optimization: choose exchange pair, order types, and sizes to maximize expected profit. The richest learning comes from trying different combinations and observing which ones work.

## 6. Reference Data

### 6.1 Exchange Fee Schedules (Hidden from assistant, used by environment)

| Exchange | Maker Rebate ($/share) | Taker Fee ($/share) | Latency (ticks) | Tick Size ($) | Iceberg Probability |
|----------|----------------------|-------------------|-----------------|---------------|-------------------|
| Alpha    | 0.0002 (rebate)     | 0.0005            | 1               | 0.01          | 0.10               |
| Beta     | 0.00015 (rebate)    | 0.0004            | 2               | 0.05          | 0.30               |
| Gamma    | 0.0                  | 0.00035           | 3               | 0.01          | 0.50               |

*Grounding:* Real exchange maker rebates range from $0.0016-$0.0027/share on NYSE/Nasdaq (SEC filings, Cboe BZX fee schedule 2024). These values are scaled down by ~10× for simulation purposes since our prices are ~$50-200 vs. real stocks at similar levels, and to make discovery require multiple observations to distinguish from noise.

### 6.2 Asset Reference Data

| Asset | Ticker | Base Price ($) | Daily Volatility (σ) | Daily Volume (V) | Correlation Group |
|-------|--------|---------------|---------------------|------------------|-------------------|
| TechCorp | TEC  | 100.00       | 0.025 (2.5%)       | 10,000           | 0                 |
| GreenEnergy | GRN | 50.00       | 0.015 (1.5%)       | 5,000            | 0                 |
| StableFund | STB  | 200.00       | 0.008 (0.8%)       | 2,000            | 1                 |

*Grounding:* Large-cap stock daily volatility ~1-2% (Investopedia, The Paper Trading Journal 2026). TEC is modeled after high-growth tech (like NVDA at 2.24% daily σ). GRN is mid-volatility (like GOOG at 1.88%). STB is low-volatility (like BRK.B at 0.92%). Daily_volume values are scaled for simulation; real stocks trade millions of shares/day.

### 6.3 Initial Order Book Generation Parameters (Used by environment each tick)

| Asset | Typical Bid-Ask Spread | Typical Depth per Level | Iceberg Tip Size | Iceberg Hidden Size |
|-------|----------------------|----------------------|-----------------|-------------------|
| TEC | $0.05-0.15 | 500-2000 shares | 500-2000 shares | 3,000-15,000 shares |
| GRN | $0.03-0.10 | 300-1000 shares | 300-1000 shares | 1,500-8,000 shares |
| STB | $0.10-0.30 | 100-500 shares | 100-500 shares | 500-3,000 shares |

### 6.4 Price Impact Calibration (Square-Root Law Parameters)

Constant `k = 0.50` (within empirically observed range of 0.3-1.0 from Donier et al. 2015). Impact formula: `ΔP = k × σ × sqrt(Q / V) × P`. Impact decays exponentially with half-life of 5 ticks (so ~60% of temporary impact decays within 5 ticks of the order fill, per empirical findings of Brokmann et al. 2014).

### 6.5 Correlation Parameters (For Hidden Rule R3)

TechCorp → GreenEnergy lagged correlation: `ρ = 0.7` with lag of 1-2 ticks. Specifically: if TEC's random shock ε at tick t exceeds 1.5σ, then GRN's base_price at tick t+1 receives an additive `+0.7 × ε × P_TEC(t) / P_GRN(t)` directional boost (regardless of GRN's own random shock). StableFund has no cross-asset correlation.

### 6.6 Margin Constraint Parameters

`margin_limit = $25,000` (25% of starting $100,000 capital). This is approximately aligned with FINRA's 25% maintenance margin requirement for long positions (FINRA margin rules). The constraint applies to the sum of absolute position values across all assets: `margin_used = Σ |position_i| × price_i`.

### 6.7 Simulation Parameters

| Parameter | Value | Description |
|-----------|-------|-------------|
| Starting cash | $100,000 | Initial buying power |
| Max ticks | 1,000 | Total simulation horizon |
| Max orders per tick per exchange+asset | 5-20 | Background order flow that matches against resting limit orders |
| Limit order expiry | 50 ticks | Orders expire if unfilled |
| Order book depth visible | 5 levels per side | What view_market() returns |
| Price divergence probability | ~10% of ticks | Probability of cross-exchange price divergence > 0.3% |
| Divergence duration | 2-5 ticks | How long a price divergence persists before self-correcting |
| Tick size Alpha/Gamma | $0.01 | Minimum price increment (SEC Rule 612 standard for stocks >$1) |
| Tick size Beta | $0.05 | Wider increment — mimics certain alternative venues |