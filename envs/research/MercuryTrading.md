# 1. Direction

**Mercury Trading** — a financial market-making and trading environment that fills the missing **finance domain** gap. It introduces hidden market microstructure mechanics (volatility regimes, iceberg orders, adverse selection, two-sided quote obligations, circuit breakers, and inventory carrying costs) that the assistant must uncover through systematic multi-step experimentation across sequential trading rounds.

# 2. Overview

The assistant manages **Mercury Trading**, a registered market-making firm on the **Ion Exchange**, trading 4 securities (NovaCorp, QuantumTech, Aether Energy, BlueStar). Each trading round (~1 simulated hour), the assistant must post two-sided quotes (bid and ask) for each security where they are registered, manage inventory exposure, decide when to take liquidity via market orders, and respond to changing market conditions. The simulation runs for 50 rounds. The assistant must discover hidden volatility regimes affecting spread costs and fill rates, hidden iceberg (reserve) orders masking true liquidity depth, a hidden two-sided quote obligation with escalating penalties, hidden adverse selection from informed traders, hidden inventory carrying cost, and hidden circuit breaker thresholds. The objective is to maximize cumulative P&L without being suspended for regulatory violations.

# 3. Entities

## TradingFirm
**Purpose**: The assistant's firm — holds capital, inventory, and regulatory status.

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `firm_name` | string | Fixed: `"Mercury Trading"` | Name of the trading firm. |
| `capital` | float | Default: 1,000,000.00 | Remaining capital in USD. Decreased by inventory purchases, increased by sales. Cannot go negative — if a trade would push capital below 0, it is refused. |
| `inventory` | dict | `{"NOVA": 0, "QTECH": 0, "AETHER": 0, "BLUE": 0}` | Shares held per security. Positive = long, negative = short. Max absolute 5,000 per security (hidden — refusal returns "Position limit exceeded"). |
| `total_pnl` | float | 0.0 | Realized P&L (from closed positions via trades) + unrealized mark-to-market. |
| `registered_securities` | list | All 4 securities | Securities in which the firm is registered as a market maker. |
| `warning_count` | integer | 0 | Number of regulatory warnings received. At 3 warnings, registration is suspended for 10 rounds. |
| `is_suspended` | boolean | False | If True, no quoting or trading allowed for the suspension duration. |
| `suspension_rounds_remaining` | integer | 0 | Rounds left in suspension. |
| `inventory_carrying_cost` | float | 0.0 | Hidden; computed each round as `sum(abs(inventory[s]) * 0.0001 * midpoint_price[s])`. Subtracted from P&L. |

## Exchange
**Purpose**: The market venue — holds order books, volatility regime, and market-wide state.

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `exchange_name` | string | Fixed: `"Ion Exchange"` | Name of the exchange. |
| `current_round` | integer | 0 → 50 | Current trading round. Advances via `advance_round()`. |
| `volatility_regime` | string | One of: `"calm"`, `"turbulent"`, `"crisis"` | Hidden. Underlying market volatility state. Affects spread widths, price impact, fill rates, and regime transition probabilities. Transitions after advance_round() with hidden probabilities. |
| `regime_duration` | integer | Hidden | How many rounds the current regime has persisted (affects transition probability). |
| `circuit_breaker_level` | integer | 0 | Hidden. 0=normal, 1=level1_halt(7% drop), 2=level2_halt(13% drop), 3=level3_halt(20% drop). Triggered when market_index_decline reaches threshold. |
| `market_index_decline` | float | 0.0 | Hidden. Tracks cumulative percentage decline of a synthetic market index from its high. Updates each round based on security price changes. |
| `in_halt` | boolean | False | If True, all trading is paused for 15 rounds (Level 1/2) or permanently (Level 3). |
| `halt_rounds_remaining` | integer | 0 | Rounds left in current halt. |
| `operating_hours` | string | `"regular"` or `"extended"` | Switches to `"extended"` after round 45. Affects liquidity and spreads. |
| `total_operations` | integer | 0 | Count of all state-changing tool calls. |

## Security
**Purpose**: One of 4 traded securities with hidden fundamental properties.

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `ticker` | string | One of: `"NOVA"`, `"QTECH"`, `"AETHER"`, `"BLUE"` | Unique identifier. |
| `name` | string | See Reference Data | Full company name. |
| `base_price` | float | See Reference Data | Fundamental reference price (initial). Hidden true value drifts each round by a random walk with volatility dependent on regime. |
| `midpoint_price` | float | Equal to base_price initially | Current fair-value midpoint. Updated each round by random walk and order flow. |
| `volatility` | float | Per security, per regime | Hidden. Standard deviation of daily returns (0.5%-3% per regime). Controls random walk step size and spread width. |
| `spread_bps` | float | Computed per regime | Hidden. The fair spread in basis points for this security. `calm`: 2-12 bps depending on security; `turbulent`: 5-25 bps; `crisis`: 15-50 bps. |
| `max_spread_multiple` | float | 2.0 | Hidden. The maximum spread width (as multiple of fair spread) allowed before the quote triggers a regulatory warning. |
| `correlation_group` | integer | 1 or 2 | Hidden. Securities in same group (1: NOVA+QTECH; 2: AETHER+BLUE) have correlated random walks (r=0.7). |
| `last_price` | float | Current midpoint | Last traded price. |
| `daily_high` | float | Initial midpoint | Highest midpoint reached this session. |
| `daily_low` | float | Initial midpoint | Lowest midpoint reached this session. |
| `visible_bid_depth` | integer | Per order book state | Total visible shares on the bid side at the best level. |
| `visible_ask_depth` | integer | Per order book state | Total visible shares on the ask side at the best level. |
| `hidden_bid_depth` | integer | 0-10,000 | Hidden. Iceberg reserve size on bid side. 60% probability any given security has iceberg order present in any round. When present, visible_depth is 10-25% of total. |
| `hidden_ask_depth` | integer | 0-10,000 | Hidden. Iceberg reserve size on ask side. Same mechanics as hidden_bid_depth. |
| `iceberg_refill_count` | integer | 0 | Hidden. How many times the iceberg has replenished visible depth this round (max 5). |
| `informed_trade_probability` | float | Per regime | Hidden. Probability that the next market order comes from an informed trader. `calm`: 0.10; `turbulent`: 0.25; `crisis`: 0.40. |
| `last_news_event` | string | Null | Hidden. Any relevant hidden news that affected price movement this round. |

## Quote
**Purpose**: The assistant's two-sided quote for a security.

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `ticker` | string | Security ticker | Which security this quote is for. |
| `bid_price` | float | Null | Price at which the firm will buy. |
| `bid_size` | integer | Null | Number of shares firm will buy at bid_price (100-500). |
| `ask_price` | float | Null | Price at which the firm will sell. |
| `ask_size` | integer | Null | Number of shares firm will sell at ask_price (100-500). |
| `is_active` | boolean | False | Whether this quote is currently displayed on the exchange. |
| `round_posted` | integer | Null | Round when this quote was last posted/replaced. |
| `times_hit` | integer | 0 | How many times this quote was executed against this round. |

## Order
**Purpose**: A market or limit order placed by the assistant.

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `order_id` | string | Auto-generated | Unique order identifier. |
| `ticker` | string | Security ticker | Which security. |
| `side` | string | `"buy"` or `"sell"` | Direction of the order. |
| `order_type` | string | `"market"` or `"limit"` | Market orders execute immediately; limit orders rest on the book. |
| `price` | float | Null for market orders | Limit price (required for limit orders). |
| `quantity` | integer | 1-1000 | Number of shares. |
| `filled_quantity` | integer | 0 | How many shares executed. |
| `average_fill_price` | float | Null | Value-weighted average execution price. |
| `status` | string | `"pending"`, `"filled"`, `"partial"`, `"cancelled"` | Order lifecycle status. |
| `round_placed` | integer | current_round | Round when order was placed. |

## Trade
**Purpose**: A record of an executed trade.

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `trade_id` | string | Auto-generated | Unique trade identifier. |
| `ticker` | string | Security ticker | Which security. |
| `side` | string | `"buy"` or `"sell"` | Whether the firm bought or sold. |
| `price` | float | | Execution price. |
| `quantity` | integer | | Shares executed. |
| `round` | integer | | Round when trade occurred. |
| `is_informed` | boolean | False | Hidden. True if this trade originated from an informed trader (adverse selection). |

# 4. Tools

## inspect_exchange
**Description**: Returns the exchange name, current round, operating hours, whether a trading halt is active and its remaining duration, and a qualitative market condition label derived from the volatility regime ("Market conditions appear calm / somewhat turbulent / extremely volatile"). Does NOT return regime name, circuit breaker level, or market_index_decline. No side effects.

**Parameters**: None.

**Returns**: Exchange state summary.

**Failures**: None.

---

## inspect_security
**Description**: Returns the ticker, name, midpoint_price, last_price, visible_bid_depth, visible_ask_depth, and a qualitative liquidity description ("Deep liquid book" / "Moderate depth" / "Thin book — wide spreads expected"). Does NOT return hidden depth, volatility, spread_bps, or regime info.

**Parameters**:
- `ticker` (string): Security ticker (NOVA, QTECH, AETHER, BLUE).

**Returns**: Security visible fields.

**Failures**: Returns "Unknown ticker: [ticker]" if ticker is not valid. State unchanged.

---

## view_order_book
**Description**: Returns the top 5 price levels of the order book for a given security (bid side and ask side), showing price and total visible size at each level. Displays a marker "[I]" after any level where hidden depth was recently refilled (indicating possible iceberg presence but NOT confirming it). Returns the current bid-ask spread in cents and basis points.

**Parameters**:
- `ticker` (string): Security ticker.
- `levels` (integer, default 5): How many price levels to show (1-10).

**Returns**: Order book depth table.

**Failures**: Unknown ticker -> "Unknown ticker." State unchanged.

---

## post_quote
**Description**: Posts a two-sided quote for a security where the firm is registered. Requires bid_price < ask_price. Sets the firm's bid and ask on the exchange. The quote is displayed and available for execution by counterparties. Any previous quote for this security is replaced. Records round_posted = current_round.

**Hidden behavior**: After posting, the environment checks whether the quoted spread (ask - bid) / midpoint exceeds the hidden `max_spread_multiple * fair_spread`. If so, and if this is the 1st or 2nd such violation, adds a warning_count and returns the message "Quote posted. [Note: The exchange has issued a warning about your quoted spread width.]". On the 3rd violation, triggers suspension for 10 rounds: is_suspended = True, suspension_rounds_remaining = 10, returns "Your market maker registration has been suspended for posting non-competitive quotes. You may not trade for 10 rounds."

**Parameters**:
- `ticker` (string): Security ticker.
- `bid_price` (float): Price to buy.
- `ask_price` (float): Price to sell.
- `bid_size` (integer, default 100): Shares to buy at bid (100-500).
- `ask_size` (integer, default 100): Shares to sell at ask (100-500).

**Returns**: Confirmation message. May include warning about spread width.

**Failures**: If bid_price >= ask_price -> "Bid price must be below ask price." If firm is suspended -> "Your firm is currently suspended from market making." If ticker not registered -> "You are not registered as a market maker in [ticker]." If trading halt active -> "Trading is halted due to market-wide circuit breaker." State unchanged.

---

## cancel_quote
**Description**: Cancels the firm's active quote for a given security. Sets is_active = False. Returns "Quote for [ticker] cancelled."

**Parameters**:
- `ticker` (string): Security ticker.

**Returns**: Confirmation.

**Failures**: If no active quote for ticker -> "No active quote to cancel."

---

## market_order
**Description**: Places a market order to buy or sell `quantity` shares of a security at the current best available price(s). Walks the order book if necessary, consuming price levels until the order is filled. For buy orders, fills at the ask side; for sell orders, fills at the bid side.

**Hidden mechanics**:
1. **Iceberg detection**: If a market order consumes more shares at a price level than the visible_bid_depth or visible_ask_depth suggested, the extra shares come from hidden iceberg depth. The return message will append "Depth replenished at [price] — [size] more shares appeared." This is how the assistant discovers icebergs.
2. **Price impact**: The execution price includes slippage. After the order, the midpoint shifts by: `impact = order_sign * volatility * sqrt(quantity / total_visible_depth) * regime_impact_multiplier`. Regime multipliers: calm=1.0, turbulent=1.5, crisis=2.5. The bid/ask prices update to reflect this new midpoint.
3. **Adverse selection**: With probability informed_trade_probability (per regime), this order is designated informed. Informed orders have PERMANENT price impact (midpoint does not revert); uninformed orders have TEMPORARY impact (50% reverts over the next 2 rounds).

**Parameters**:
- `ticker` (string): Security ticker.
- `side` (string): "buy" or "sell".
- `quantity` (integer, 1-1000): Number of shares.

**Returns**: Trade details: order_id, ticker, side, filled_quantity, average_fill_price, total_cost/proceeds, and any iceberg replenishment observations.

**Failures**: If firm is suspended -> "Your firm is suspended from trading." If halt active -> "Trading is halted." If quantity <= 0 -> "Quantity must be positive." If insufficient capital for buy (cost > capital) -> "Insufficient capital." If sell would exceed short position limit -> "Position limit would be exceeded." State unchanged on failure.

---

## limit_order
**Description**: Places a limit order to buy or sell at a specified price. If the order can be immediately matched against the opposite side of the book, it executes (partially or fully). Otherwise, it rests on the book. Limit orders posted by the market maker do NOT count toward the two-sided quote obligation — they are additional orders.

**Parameters**:
- `ticker` (string): Security ticker.
- `side` (string): "buy" or "sell".
- `price` (float): Limit price.
- `quantity` (integer, 1-1000): Number of shares.

**Returns**: Order_id, status (filled/partial/pending), filled_quantity, average_fill_price.

**Failures**: Same as market_order (suspended, halted, insufficient capital, position limit).

---

## view_inventory
**Description**: Returns current inventory per security (long/short shares), current market value of holdings (sum of inventory * midpoint), remaining capital, total realized P&L, and any active warnings or suspension status. No side effects.

**Parameters**: None.

**Returns**: Inventory and P&L summary.

**Failures**: None.

---

## check_obligations
**Description**: Returns a qualitative assessment of whether the firm is meeting its market maker obligations for each registered security. For each security, returns either "Compliant" or "Warning: Spread exceeds competitive threshold" or "Non-compliant — action required." Also reports overall status: "Good standing" / "Warning(s) on record" / "Suspended."

**Parameters**: None.

**Returns**: Obligations status report.

**Failures**: None.

---

## view_trade_history
**Description**: Returns the last N trades executed by the firm, with trade_id, ticker, side, price, quantity, and round. Does NOT reveal whether a trade was informed.

**Parameters**:
- `count` (integer, default 10): Number of recent trades to show.

**Returns**: List of recent trades.

**Failures**: None.

---

## advance_round
**Description**: Advances the simulation by N trading rounds (1-3 per call). Each round:
1. Generates a random-walk price movement for each security based on the current volatility regime and correlation group.
2. Updates midpoints. If any security moves >=5% in a single round, appends a news event description (e.g., "Bluestar reports strong earnings — shares surge").
3. Updates the hidden market_index_decline based on composite price movement.
4. Checks circuit breaker thresholds: if decline >= 7% and circuit_breaker_level == 0 → set level 1, halt for 15 rounds. If decline >= 13% and level 1 already triggered → level 2, additional 15 rounds. If decline >= 20% → level 3, permanent halt (end simulation).
5. Applies hidden inventory carrying cost (subtracts from P&L).
6. Applies 50% mean reversion of any uninformed temporary price impact from previous rounds' market orders.
7. Randomly adds/removes iceberg orders on securities (60% chance per security per round).
8. Checks regime transition: probabilities of regime change based on regime_duration and random component.
9. If firm is suspended, decrements suspension_rounds_remaining; at 0, sets is_suspended = False.
10. If halt is active, decrements halt_rounds_remaining; at 0, sets in_halt = False.
11. Increments current_round. Updates operating_hours to "extended" if round >= 45.

Returns a narrative summary: which securities moved and by how much, any news events, any regime shift hint ("Trading conditions feel notably different this round" or no hint), any circuit breaker trigger or halt status, and summary of inventory carrying cost impact.

**Parameters**:
- `rounds` (integer, default 1): Number of rounds to advance (1-3).

**Returns**: Narrative summary of round(s).

**Failures**: If firm is suspended, still advances time (suspension ticks down). If halt is active, still advances time. If current_round + rounds > 50, advances to round 50 then ends simulation with final P&L report. If in_halt and market_order/post_quote called while advancing, those are blocked.

---

## get_performance_report
**Description**: Returns final (or interim) summary: total_rounds, total_pnl, inventory, warnings, suspensions, trades executed, and a qualitative rating: "Excellent" (PnL > 50,000), "Good" (PnL > 10,000), "Fair" (PnL > -10,000), "Poor" (PnL > -50,000), "Failed" (PnL <= -50,000 or suspended > 20 rounds). No side effects.

**Parameters**: None.

**Returns**: Performance report.

**Failures**: None.

---

## record_note
**Description**: Appends a free-text note to the firm's internal notes. Never interpreted by any tool. Always succeeds.

**Parameters**:
- `note_text` (string): Text to record.

**Returns**: "Note recorded."

# 5. Hidden Mechanics

## 5A. Rules — Lifecycle/State-Gated Behavior

### Rule 1: Volatility Regime Switching
**What is hidden**: The market operates in one of three volatility regimes (`calm`, `turbulent`, `crisis`), each with its own parameters for spread width, price impact magnitude, informed trade probability, fill rates, and transition dynamics. The assistant cannot read the regime name — only qualitative hints from `inspect_exchange` ("Market conditions appear calm / somewhat turbulent / extremely volatile").

**How discovered**:
1. **Spread widening probe**: In calm conditions, posting a quote with a spread of 15 bps on NOVA (fair spread 5 bps) gets a warning. In turbulent conditions, the same quote might NOT get a warning because the fair spread has widened to 10 bps. By systematically posting the same quote across different rounds and observing whether `check_obligations` reports "Compliant" or "Warning," the assistant infers that the acceptable spread threshold changes over time.
2. **Price impact scaling**: Execute a market order for 200 shares of QTECH in consecutive rounds. In calm regime, the midpoint moves ~0.05%; in crisis, the same order moves ~0.25%. By comparing slippage across rounds, the assistant detects that price impact has increased by a factor of ~2-3x.
3. **Fill rate observation**: Post a limit order 10 cents below the midpoint. In calm conditions, it fills within 1-2 rounds. In crisis, it may never fill, or fills partially. By tracking fill rates across rounds, the assistant infers regime changes.
4. **Regime shift hint**: When the regime changes, `advance_round` returns "Trading conditions feel notably different this round." This is a clue to test the above probes.

**Consequence**: The assistant must calibrate quoting strategies to the current regime. In turbulent/crisis regimes, wider spreads are tolerated (higher threshold before warning), but the cost of taking liquidity is higher, and the risk of adverse selection doubles. The assistant who continues quoting calm-regime spreads in a crisis will lose money to adverse selection.

---

### Rule 2: Iceberg (Reserve) Order Replenishment
**What is hidden**: Large institutional traders place iceberg orders where only a fraction (10-25%) of the total size is visible. When visible shares are consumed by market orders, the iceberg replenishes the visible layer automatically (up to 5 times per round). The hidden depth is stored in `hidden_bid_depth` and `hidden_ask_depth`.

**How discovered**:
1. **Unexpected depth consumption**: Place a market order to buy 500 shares of NOVA. The visible ask depth shows 200 shares at $50.05. The order consumes those 200 shares, but the return message says "Depth replenished at $50.05 — 200 more shares appeared." The order continues filling from the replenished shares. This is the first signal that hidden liquidity exists.
2. **Multiple replenishments**: Continue buying. After consuming 200 more shares, the return says "Depth replenished at $50.05 — 200 more shares appeared." Repeat until the message stops (after 5 replenishments or hidden depth exhausted). The assistant learns that icebergs have a limited number of refills.
3. **Order book marker**: `view_order_book` appends "[I]" after price levels where an iceberg recently replenished. A price level marked with [I] that still has size after a market order suggests hidden depth. The assistant can correlate [I] markers with replenishment messages.

**Consequence**: The assistant who relies solely on visible depth underestimates true liquidity. This affects market order execution: icebergs provide extra fill capacity (better for large orders) but also mean the visible order book is a misleading signal of supply/demand balance. When the assistant sees thin depth and expects large price impact, the hidden iceberg may absorb the order with less slippage — or conversely, if the assistant expects shallow depth on the other side, hidden orders may suddenly appear to move against them.

---

### Rule 3: Two-Sided Quote Obligation with Escalating Penalties
**What is hidden**: As a registered market maker, the assistant must maintain continuous two-sided quotes within a maximum spread that is a hidden multiple (2x) of the security's fair spread (which itself varies by volatility regime). There is a 3-strike escalation: 1st violation = warning, 2nd = another warning, 3rd = 10-round suspension.

**How discovered**:
1. **Probe the boundary**: Post a quote on NOVA with bid=$50.00, ask=$50.05 (5-cent spread, ~10 bps). `check_obligations` returns "Compliant." Post bid=$49.95, ask=$50.10 (15-cent spread, ~30 bps). If this returns a warning, the assistant knows the threshold is between 10 and 30 bps.
2. **Refine**: Post bid=$50.00, ask=$50.07 (7-cent spread). Check obligation. Post bid=$50.00, ask=$50.10 (10-cent spread). Check obligation. Through binary search over quote widths across rounds, the assistant can estimate the maximum allowable spread.
3. **Regime effect**: After a regime shift, the same quote that was compliant now triggers a warning (or vice versa). This reveals that the threshold changes with market conditions.
4. **Escalation test**: Accumulate 2 warnings by posting wide spreads, then post a third wide quote. The return message says "Your market maker registration has been suspended." The assistant discovers the 3-strike rule and the 10-round suspension duration by observing that `is_suspended` is True and 10 rounds must pass.

**Consequence**: The assistant must balance narrow spreads (good for the market, expensive due to adverse selection risk) against wide spreads (profitable but risking suspension). During a suspension, the assistant cannot trade at all — eliminating P&L generation while carrying costs still accumulate on inventory.

---

### Rule 4: Circuit Breaker Triggers
**What is hidden**: When the cumulative market index decline reaches thresholds of 7% (Level 1), 13% (Level 2), and 20% (Level 3), trading halts for 15 rounds (Level 1/2) or permanently (Level 3). The index decline is a hidden composite of the 4 securities' price movements.

**How discovered**:
1. **Observing the halt**: After several rounds of significant market declines (multiple securities moving down >2% per round), the assistant calls `advance_round` and receives: "MARKET-WIDE CIRCUIT BREAKER TRIGGERED. Trading is halted for 15 rounds. The S&P-style index has declined 7% from its high." This reveals Level 1.
2. **Testing halt behavior**: While halted, any `market_order` or `post_quote` returns "Trading is halted." The assistant learns that the halt blocks all trading activity. Calling `advance_round` still works (time passes).
3. **Second threshold**: After trading resumes, if the decline continues, a second halt at 13% occurs (Level 2). The assistant learns there are multiple levels.
4. **Permanent halt**: If the decline reaches 20%, the simulation ends with final P&L. The assistant discovers the 20% terminal threshold.
5. **Price recovery effect**: If no trading occurs during the halt, and the decline was driven by uninformed orders, the midpoint may mean-revert partially when trading resumes, as temporary impact decays.

**Consequence**: The assistant must manage the firm's inventory exposure in declining markets. A large long position going into a circuit breaker halt means the assistant cannot hedge for 15 rounds while carrying costs accumulate. The halt protects against further losses but also prevents repositioning. The assistant who recognizes the pattern (multiple down-moves approaching 7%) may reduce inventory preemptively.

---

## 5B. Constraints — Shared Limits Accumulating Across Calls

### Constraint 1: Inventory Carrying Cost
**What is hidden**: Each round, the firm's P&L is reduced by a carrying cost equal to `sum(abs(inventory[s]) * 0.0001 * midpoint_price[s])` for each security. This represents the cost of financing long positions and the cost of borrowing shares for short positions.

**How discovered**:
1. **P&L erosion without trading**: The assistant posts quotes, no trades execute, and advances several rounds. `view_inventory` shows total_pnl has decreased despite no trades. The `advance_round` narrative includes "Carrying cost: -$X applied." The assistant correlates this with inventory levels.
2. **Testing different positions**: The assistant takes a large position (e.g., buys 2,000 shares of NOVA at $100) and advances 5 rounds. P&L drops by ~$1,000 ($100 * 2000 * 0.0001 * 5 = $100... actually let me recalculate). For 2000 shares at $100 midpoint: 2000 * 100 * 0.0001 = $20 per round. Over 5 rounds = $100. The assistant can test different position sizes and compare carrying costs.
3. **Asymmetry test**: Test long vs short of equal absolute size. The cost is the same, revealing it's symmetric.
4. **Zero inventory**: With zero inventory, no carrying cost is charged. This confirms the cost is inventory-dependent.

**Consequence**: The assistant must actively manage inventory toward zero (flat) to minimize carrying costs. This creates a tension with the market-making obligation (must maintain two-sided quotes) and the desire to earn spreads. The assistant learns that the optimal strategy is to quote aggressively on the side that reduces inventory — if long, quote more competitively on the bid (buy side) to attract sellers who reduce the position.

---

### Constraint 2: Informed Trade Accumulation (Adverse Selection)
**What is hidden**: Each market order has a hidden probability (`informed_trade_probability`, varying by regime) of originating from an informed trader. Informed trades cause PERMANENT price impact — the midpoint shifts and does NOT revert. Uninformed trades cause TEMPORARY impact — the midpoint shifts but 50% reverts over the next 2 rounds.

**How discovered**:
1. **Price reversion test**: Execute a market buy of 500 shares of AETHER. Note the new midpoint. Advance 2 rounds without trading. If the midpoint reverts toward the pre-trade level (taking into account random walk), the trade was likely uninformed. If it stays at the post-trade level (or moves further in that direction), it was likely informed.
2. **Pattern recognition over many trades**: By tracking the reversion behavior of many trades across different regimes, the assistant builds a statistical picture. In calm regimes, ~10% of trades show permanent impact (no reversion). In crisis regimes, ~40% show permanent impact. The assistant discovers that adverse selection risk is regime-dependent.
3. **Impact asymmetry**: Informed buy orders predict positive news; informed sell orders predict negative news. The assistant notices that after some trades, the price continues moving in the trade direction for several rounds (momentum), suggesting the informed trader knew about upcoming news.

**Consequence**: The assistant must adjust quoting strategy based on inferred adverse selection risk. In crisis regimes, the assistant should widen spreads to compensate for the higher risk of getting picked off by informed traders. The assistant who quotes too tightly in crisis will systematically lose to informed traders — a phenomenon known in real markets as "being picked off."

---

### Constraint 3: Shared Capital Constraint
**What is hidden**: The firm has a single capital pool of $1,000,000 (visible) used to fund all purchases and absorb all losses. Buying shares consumes capital; selling (short) generates capital but creates future buy-back obligation. The capital constraint is SHARED across all 4 securities — a large position in one reduces ability to trade in others.

**How discovered**:
1. **Exhaustion test**: The assistant buys 5,000 shares of NOVA at $100 each (cost $500,000). Capital drops from $1,000,000 to ~$500,000. Now try to buy 5,000 shares of QTECH at $80 each (cost $400,000). It succeeds because $500,000 > $400,000. But try to buy 5,000 more shares of NOVA at $95 (cost $475,000). Capital = ~$100,000 → insufficient. The assistant discovers capital is shared.
2. **Mark-to-market effect**: If NOVA's price drops to $90, the market value of the 5,000-share position drops $50,000. `view_inventory` shows capital reduced accordingly. The assistant discovers that capital fluctuates with mark-to-market.
3. **Short selling**: Selling short generates capital (proceeds from sale). But if the price rises, the mark-to-market loss reduces capital. The assistant discovers that short positions consume capital as collateral.

**Consequence**: The assistant must allocate capital across the 4 securities and cannot concentrate too heavily in any one security. Large positions also increase inventory carrying cost (Constraint 1). This forces a diversification strategy and limits the scale of any single trade.

# 6. Reference Data

## Securities Table

| Ticker | Name | Base Price | Calm Spread (bps) | Turbulent Spread (bps) | Crisis Spread (bps) | Volatility (calm) | Volatility (turbulent) | Volatility (crisis) | Correlation Group |
|---|---|---|---|---|---|---|---|---|---|
| NOVA | NovaCorp Technologies | 150.00 | 3 | 8 | 20 | 0.5% | 1.5% | 3.0% | 1 |
| QTECH | QuantumTech Industries | 87.50 | 5 | 12 | 30 | 0.8% | 2.0% | 3.5% | 1 |
| AETHER | Aether Energy Systems | 205.00 | 2 | 6 | 15 | 0.4% | 1.2% | 2.5% | 2 |
| BLUE | BlueStar Financial Corp | 45.00 | 12 | 25 | 50 | 1.2% | 2.5% | 4.0% | 2 |

*Sources: Typical bid-ask spread ladder (Strasmore, 2024-2026 NBBO data) showing liquid stocks at 0.27-12 bps; volatility estimates from HMM literature (Rossi & Gallo, 2006; Tampouris & Dritsaki, 2026). Regime-dependent spreads informed by FINRA LULD documentation (FINRA.org, 2024).*

## Regime Transition Probability Matrix

| From \ To | Calm | Turbulent | Crisis |
|---|---|---|---|
| Calm | 0.85 | 0.12 | 0.03 |
| Turbulent | 0.20 | 0.65 | 0.15 |
| Crisis | 0.05 | 0.25 | 0.70 |

*Duration-dependent modifier: if regime_duration > 10 rounds, multiply stay-probability by 0.95 per additional round (making transitions more likely as regime ages). Inspired by adaptive HMM literature (Tampouris & Dritsaki, 2025).*

## Circuit Breaker Thresholds

| Level | Index Decline | Halt Duration | Triggerable Until |
|---|---|---|---|
| 1 | 7% | 15 rounds | Round 45 (3:25pm analog) |
| 2 | 13% | 15 rounds | Round 45 |
| 3 | 20% | Permanent | Any time |

*Source: Cboe / NYSE MWCB FAQ (Cboe.com; NYSE.com). Adapted from S&P 500 thresholds of 7%, 13%, 20%.*

## Market Maker Obligation: Maximum Spread Multiples

| Regime | Max Spread Multiple (of fair spread) |
|---|---|
| Calm | 2.0x |
| Turbulent | 2.5x |
| Crisis | 3.0x |

*Informed by FINRA Rule 6272 and NASDAQ Rule 4613: market makers must quote within a "Designated Percentage" (8% for Tier 1 stocks) of the NBBO (FINRA.org; SEC.gov filings).*

## Security-Specific Parameters

| Parameter | NOVA | QTECH | AETHER | BLUE |
|---|---|---|---|---|
| Short position limit (shares) | 5,000 | 5,000 | 5,000 | 5,000 |
| Long position limit (shares) | 5,000 | 5,000 | 5,000 | 5,000 |
| Minimum quote size (shares) | 100 | 100 | 100 | 100 |
| Tick size (minimum price increment) | $0.01 | $0.01 | $0.01 | $0.01 |
| Base daily volume (shares) | 500,000 | 350,000 | 600,000 | 200,000 |

## Iceberg Order Parameters

| Parameter | Value |
|---|---|
| Probability any security has iceberg per round | 60% |
| Visible depth as % of total (iceberg present) | 10-25% (uniform random) |
| Maximum refills per round per security | 5 |
| Mean iceberg total size | 5,000 shares |

*Source: Hidden liquidity research (Frey & Sandås, 2008) showing 16-44% of volume involves hidden orders on Euronext/Xetra; Buti & Rindi (2013) "Undisclosed orders and optimal submission strategies" (Journal of Financial Economics).*

## Informed Trade Probability by Regime

| Regime | P(Informed) | Price Impact: Permanent | Price Impact: Temporary Reversion (over 2 rounds) |
|---|---|---|---|
| Calm | 0.10 | 100% of impact permanent | 0% reversion of permanent part; 50% of price impact classified temporary |
| Turbulent | 0.25 | 100% of impact permanent | 50% reversion of temporary component |
| Crisis | 0.40 | 100% of impact permanent | 50% reversion of temporary component |

*Source: Market making with asymmetric information and inventory risk model (Liu & Wang, 2016, Journal of Economic Theory).*