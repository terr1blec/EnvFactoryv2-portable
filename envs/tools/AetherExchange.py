"""
AetherExchange — A hybrid lit/dark financial exchange environment.
"""
import math
import random
from typing import Dict, List, Optional, Tuple

from pydantic import BaseModel, Field
from src.utils.decorator import tool


# ============================================================
# Database Schema — Pydantic v2 Models
# ============================================================

class FillEvent(BaseModel):
    """A single fill event within an order."""
    price: float = Field(..., description="Fill price per share")
    shares: int = Field(..., ge=1, description="Number of shares filled")
    venue: str = Field(..., pattern="^(lit|dark)$", description="Venue where fill occurred")


class Order(BaseModel):
    """A trading order placed by the assistant."""
    order_id: str = Field(..., description="Unique order identifier (e.g. ORD-001)")
    ticker: str = Field(..., description="Stock ticker")
    side: str = Field(..., pattern="^(buy|sell)$", description="Order side")
    order_type: str = Field(..., pattern="^(market|limit|dark)$", description="Order type")
    quantity: int = Field(..., ge=1, le=10000, description="Requested order size")
    limit_price: Optional[float] = Field(default=None, description="Limit price (limit orders only)")
    status: str = Field(default="pending", pattern="^(pending|filled|partial|cancelled|expired)$", description="Order status")
    filled_quantity: int = Field(default=0, ge=0, description="Shares actually filled")
    average_fill_price: Optional[float] = Field(default=None, description="Volume-weighted average fill price")
    interval_created: int = Field(..., ge=1, description="Interval when the order was placed")
    fees_paid: float = Field(default=0.0, ge=0.0, description="Total commission fees deducted")
    fill_breakdown: List[FillEvent] = Field(default_factory=list, description="Per-fill event details")
    remaining_quantity: int = Field(default=0, ge=0, description="Shares still pending (for partial fills)")


class Stock(BaseModel):
    """A single tradeable stock on the exchange."""
    ticker: str = Field(..., pattern="^(ALPHA|BETA|GAMMA|DELTA)$", description="Stock ticker symbol")
    name: str = Field(..., description="Full company name")
    sector: str = Field(..., description="Sector (Technology, Energy, Healthcare, Finance)")
    base_price: float = Field(..., ge=0.01, description="Hidden fundamental value")
    current_price: float = Field(..., ge=0.01, description="Current trading price (mid)")
    day_open_price: float = Field(..., ge=0.01, description="Price at start of interval 1")
    bid: float = Field(..., ge=0.0, description="Best bid price")
    ask: float = Field(..., ge=0.0, description="Best ask price")
    bid_size: int = Field(..., ge=0, description="Shares available at best bid")
    ask_size: int = Field(..., ge=0, description="Shares available at best ask")
    volatility: float = Field(default=0.015, ge=0.005, le=0.025, description="Hidden volatility factor")
    spread: float = Field(..., ge=0.0, description="ask - bid")
    hidden_bid_levels: List[List[float]] = Field(default_factory=list, description="Hidden deeper bid levels [[price, size], ...]")
    hidden_ask_levels: List[List[float]] = Field(default_factory=list, description="Hidden deeper ask levels [[price, size], ...]")
    visible_depth_count: int = Field(default=1, ge=1, description="Number of levels currently visible (1 = top only)")
    has_iceberg: bool = Field(default=False, description="Hidden; whether an iceberg order rests on this book")
    iceberg_side: Optional[str] = Field(default=None, description="Hidden; 'bid' or 'ask'")
    iceberg_total: int = Field(default=0, ge=0, description="Hidden; total shares in iceberg")
    iceberg_visible: int = Field(default=0, ge=0, description="Hidden; currently visible tip size")
    iceberg_price: float = Field(default=0.0, description="Hidden; price of the iceberg")
    impact_decay_rate: float = Field(default=0.5, ge=0.3, le=0.7, description="Hidden; impact decay fraction per interval")
    impact_offset: float = Field(default=0.0, description="Hidden; current price impact from past trades")
    previous_price: float = Field(default=0.0, description="Hidden; price from previous interval for trend detection")
    trades_count: int = Field(default=0, ge=0, description="Hidden; number of trades recorded on this stock")


class DarkPool(BaseModel):
    """The hidden dark pool liquidity venue."""
    pool_name: str = Field(default="Aether Dark Pool", description="Fixed name")
    is_accessible: bool = Field(default=False, description="Hidden; true when cumulative_traded_volume >= 5000")
    liquidity_pool: Dict[str, int] = Field(default_factory=lambda: {
        "ALPHA": 5000, "BETA": 8000, "GAMMA": 3000, "DELTA": 10000
    }, description="Hidden; maps ticker to available shares at midpoint")
    access_tier: int = Field(default=0, ge=0, le=3, description="Hidden; 0=locked, 3=full")
    max_order_per_stock: int = Field(default=0, ge=0, description="Max shares per dark order at current tier")


class CircuitBreakerEvent(BaseModel):
    """Logged when a circuit breaker triggers."""
    interval: int = Field(..., ge=1, description="Interval when triggered")
    level: int = Field(..., ge=1, le=3, description="1, 2, or 3")
    index_drop_pct: float = Field(..., ge=0.0, description="Percentage drop that triggered it")
    halt_duration: int = Field(..., ge=0, description="Intervals the halt lasts")


class Portfolio(BaseModel):
    """The assistant's trading portfolio and constraints."""
    cash: float = Field(default=100000.00, ge=0.0, description="Available cash in USD")
    positions: Dict[str, int] = Field(default_factory=dict, description="Ticker -> shares held (positive=long, negative=short)")
    avg_cost: Dict[str, float] = Field(default_factory=dict, description="Ticker -> average cost basis per share")
    total_value: float = Field(default=100000.00, ge=0.0, description="Cash + sum(shares * current_price)")
    buying_power: float = Field(default=100000.00, ge=0.0, description="Max USD for new long positions under leverage cap")
    cumulative_traded_volume: int = Field(default=0, ge=0, description="Total shares bought+sold across all trades")
    max_position_per_stock: int = Field(default=5000, ge=1, description="Hidden; absolute max shares per stock")
    max_leverage: float = Field(default=2.0, ge=1.0, description="Hidden; max ratio of position value / cash")
    margin_used: float = Field(default=0.0, ge=0.0, description="USD borrowed to maintain leveraged positions")
    margin_call_triggered: bool = Field(default=False, description="Hidden; true when total_value < 1.5*margin_used")
    realized_pnl: float = Field(default=0.0, description="Cumulative realized profit/loss")
    unrealized_pnl: float = Field(default=0.0, description="Unrealized PnL from open positions")


class Exchange(BaseModel):
    """The exchange-level state container."""
    exchange_id: str = Field(default="Aether Exchange", description="Fixed exchange identifier")
    current_interval: int = Field(default=1, ge=1, le=25, description="Current trading interval (1-25)")
    market_phase: str = Field(default="pre_open", pattern="^(pre_open|continuous|circuit_breaker|closed)$", description="Market phase gate")
    index_price: float = Field(default=100.00, ge=0.0, description="Equal-weighted composite of the four stocks")
    index_open_price: float = Field(default=100.00, ge=0.0, description="Index price at start of interval 1")
    circuit_breaker_level: int = Field(default=0, ge=0, le=3, description="0=none, 1-3=triggered level")
    circuit_breaker_remaining: int = Field(default=0, ge=0, description="Intervals remaining in halt")
    total_market_volume: int = Field(default=0, ge=0, description="Cumulative shares traded across all participants")
    is_open: bool = Field(default=True, description="False when circuit_breaker or closed")
    fee_tier: int = Field(default=0, ge=0, le=3, description="Hidden; current fee tier (0-3)")
    order_counter: int = Field(default=0, ge=0, description="Hidden; counter for generating order IDs")
    orders: Dict[str, Order] = Field(default_factory=dict, description="All orders placed, keyed by order_id")
    circuit_breaker_events: List[CircuitBreakerEvent] = Field(default_factory=list, description="History of CB events")
    notes: List[str] = Field(default_factory=list, description="Free-text notes recorded by assistant")
    rng_counter: int = Field(default=0, ge=0, description="Internal RNG counter for deterministic randomness")


class AetherExchangeState(BaseModel):
    """Top-level scenario model holding the full exchange environment state.

    Constructing with empty dict `{}` yields a fully initialized state.
    """
    exchange: Exchange = Field(default_factory=Exchange, description="Exchange-level state")
    portfolio: Portfolio = Field(default_factory=Portfolio, description="Assistant's portfolio")
    stocks: Dict[str, Stock] = Field(default_factory=dict, description="Stock universe keyed by ticker")
    dark_pool: DarkPool = Field(default_factory=DarkPool, description="Dark pool venue")


DATABASE_SCHEMA = [
    FillEvent,
    Order,
    Stock,
    DarkPool,
    CircuitBreakerEvent,
    Portfolio,
    Exchange,
    AetherExchangeState,
]


# ============================================================
# Fee & Tier Constants (hidden reference data)
# ============================================================

FEE_TIER_THRESHOLDS = [
    (0, 0.0030, 0.0015),   # Tier 0: < 1,000  — taker 0.30%, maker 0.15%
    (1000, 0.0020, 0.0010),  # Tier 1: 1,000–4,999
    (5000, 0.0012, 0.0005),  # Tier 2: 5,000–19,999
    (20000, 0.0006, 0.0002), # Tier 3: 20,000+
]

FEE_TIER_LABELS = ["standard", "preferred", "elite", "institutional"]

DARK_TIER_THRESHOLDS = [
    (0, 0, 0),
    (5000, 1, 500),
    (15000, 2, 2000),
    (30000, 3, 10000),
]

CIRCUIT_BREAKER_THRESHOLDS = [
    (7.0, 1, 1),
    (13.0, 2, 2),
    (20.0, 3, 0),  # Level 3 = terminal (halt_duration=0 means rest of session)
]

# Stock reference data
STOCK_INIT = {
    "ALPHA": {
        "name": "Alpha Technologies",
        "sector": "Technology",
        "base_price": 50.00,
        "volatility": 0.015,
        "decay": 0.50,
        "bid": 49.95, "bid_size": 400,
        "ask": 50.05, "ask_size": 300,
        "hidden_bids": [[49.90, 800], [49.85, 1500], [49.75, 2500], [49.60, 4000]],
        "hidden_asks": [[50.10, 600], [50.15, 1200], [50.25, 2000], [50.40, 3500]],
    },
    "BETA": {
        "name": "Beta Energy Corp",
        "sector": "Energy",
        "base_price": 30.00,
        "volatility": 0.020,
        "decay": 0.30,
        "bid": 29.90, "bid_size": 600,
        "ask": 30.10, "ask_size": 500,
        "hidden_bids": [[29.80, 1200], [29.65, 2000], [29.45, 3500], [29.20, 5000]],
        "hidden_asks": [[30.20, 1000], [30.35, 1800], [30.55, 3000], [30.80, 4500]],
    },
    "GAMMA": {
        "name": "Gamma Healthcare",
        "sector": "Healthcare",
        "base_price": 80.00,
        "volatility": 0.010,
        "decay": 0.70,
        "bid": 79.95, "bid_size": 250,
        "ask": 80.05, "ask_size": 200,
        "hidden_bids": [[79.90, 400], [79.85, 800], [79.75, 1500], [79.60, 2500]],
        "hidden_asks": [[80.10, 350], [80.15, 700], [80.25, 1200], [80.40, 2000]],
    },
    "DELTA": {
        "name": "Delta Financial",
        "sector": "Finance",
        "base_price": 45.00,
        "volatility": 0.025,
        "decay": 0.40,
        "bid": 44.85, "bid_size": 800,
        "ask": 45.15, "ask_size": 700,
        "hidden_bids": [[44.75, 1500], [44.60, 2500], [44.35, 4000], [44.00, 6000]],
        "hidden_asks": [[45.25, 1300], [45.40, 2200], [45.65, 3500], [46.00, 5000]],
    },
}

# Iceberg is always on ALPHA (bid side) for determinism
ICEBERG_STOCK = "ALPHA"
ICEBERG_SIDE = "bid"
ICEBERG_PRICE = 49.85
ICEBERG_TOTAL = 10000
ICEBERG_TIP = 200


# ============================================================
# Environment Class
# ============================================================

class AetherExchange:
    """A hybrid lit/dark financial exchange with four fictional stocks.

    The assistant manages a $100,000 portfolio over 25 trading intervals,
    aiming to grow it to >= $150,000 while uncovering hidden mechanics.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        # Build stocks from reference data
        stocks_data = {}
        for ticker, sd in STOCK_INIT.items():
            mid = (sd["bid"] + sd["ask"]) / 2.0
            stock = Stock(
                ticker=ticker,
                name=sd["name"],
                sector=sd["sector"],
                base_price=sd["base_price"],
                current_price=mid,
                day_open_price=mid,
                bid=sd["bid"],
                ask=sd["ask"],
                bid_size=sd["bid_size"],
                ask_size=sd["ask_size"],
                volatility=sd["volatility"],
                spread=round(sd["ask"] - sd["bid"], 4),
                hidden_bid_levels=sd["hidden_bids"],
                hidden_ask_levels=sd["hidden_asks"],
                impact_decay_rate=sd["decay"],
                previous_price=mid,
            )
            stocks_data[ticker] = stock

        # Assign iceberg to the designated stock
        if ICEBERG_STOCK in stocks_data:
            stk = stocks_data[ICEBERG_STOCK]
            stk.has_iceberg = True
            stk.iceberg_side = ICEBERG_SIDE
            stk.iceberg_total = ICEBERG_TOTAL
            stk.iceberg_visible = ICEBERG_TIP
            stk.iceberg_price = ICEBERG_PRICE
            # Inject iceberg into the appropriate hidden level
            if ICEBERG_SIDE == "bid":
                # Replace or add at the iceberg price level
                found = False
                for i, level in enumerate(stk.hidden_bid_levels):
                    if abs(level[0] - ICEBERG_PRICE) < 0.001:
                        stk.hidden_bid_levels[i] = [ICEBERG_PRICE, ICEBERG_TIP]
                        found = True
                        break
                if not found:
                    stk.hidden_bid_levels.insert(0, [ICEBERG_PRICE, ICEBERG_TIP])
            else:
                found = False
                for i, level in enumerate(stk.hidden_ask_levels):
                    if abs(level[0] - ICEBERG_PRICE) < 0.001:
                        stk.hidden_ask_levels[i] = [ICEBERG_PRICE, ICEBERG_TIP]
                        found = True
                        break
                if not found:
                    stk.hidden_ask_levels.insert(0, [ICEBERG_PRICE, ICEBERG_TIP])

        # Compute initial index price (equal-weighted)
        prices = [s.current_price for s in stocks_data.values()]
        index_price = sum(prices) / len(prices)

        # Build the full state
        raw_state = {
            "exchange": {"index_price": index_price, "index_open_price": index_price},
            "portfolio": {},
            "stocks": stocks_data,
            "dark_pool": {},
        }
        # Merge user config on top
        merged = {**raw_state, **config}
        # Let user override stocks if provided
        if "stocks" in config:
            merged_stocks = {}
            for k, v in stocks_data.items():
                if k in config["stocks"]:
                    merged_stocks[k] = config["stocks"][k]
                else:
                    merged_stocks[k] = v
            merged["stocks"] = merged_stocks

        self.config = AetherExchangeState(**merged)

    # ----- Internal helpers -----

    def _rng(self) -> random.Random:
        """Return a deterministic RNG seeded from the current rng_counter."""
        seed = f"{self.config.exchange.exchange_id}_{self.config.exchange.rng_counter}"
        self.config.exchange.rng_counter += 1
        return random.Random(seed)

    def _randint(self, a: int, b: int) -> int:
        """Deterministic randint."""
        return self._rng().randint(a, b)

    def _uniform(self, a: float, b: float) -> float:
        """Deterministic uniform."""
        return self._rng().uniform(a, b)

    def _gauss(self, mu: float, sigma: float) -> float:
        """Deterministic gauss."""
        return self._rng().gauss(mu, sigma)

    def _get_fee_tier(self, volume: int) -> int:
        """Determine fee tier from cumulative traded volume."""
        tier = 0
        for i, (threshold, _, _) in enumerate(FEE_TIER_THRESHOLDS):
            if volume >= threshold:
                tier = i
        return tier

    def _get_fee_rates(self) -> tuple:
        """Return (taker_fee_rate, maker_fee_rate) for current tier."""
        tier = self._get_fee_tier(self.config.portfolio.cumulative_traded_volume)
        _, taker, maker = FEE_TIER_THRESHOLDS[tier]
        return taker, maker

    def _compute_buying_power(self) -> float:
        """Compute max new long position value under leverage cap."""
        cash = self.config.portfolio.cash
        max_pos_value = cash * self.config.portfolio.max_leverage
        # Subtract current position market value (long positions)
        current_long_value = 0.0
        for ticker, shares in self.config.portfolio.positions.items():
            if shares > 0:
                stock = self.config.stocks[ticker]
                current_long_value += shares * stock.current_price
        # Available buying power
        bp = max(0.0, max_pos_value - current_long_value)
        return round(bp, 2)

    def _compute_total_value(self) -> float:
        """Recompute total portfolio value from cash + positions."""
        cash = self.config.portfolio.cash
        pos_value = 0.0
        for ticker, shares in self.config.portfolio.positions.items():
            stock = self.config.stocks.get(ticker)
            if stock:
                pos_value += shares * stock.current_price
        total = cash + pos_value
        return round(total, 2)

    def _compute_margin_used(self) -> float:
        """Compute margin used (borrowed funds)."""
        cash = self.config.portfolio.cash
        total_val = self._compute_total_value()
        # If total_value > cash, the difference is margin
        margin = max(0.0, total_val - cash)
        return round(margin, 2)

    def _compute_unrealized_pnl(self) -> float:
        """Compute unrealized PnL from open positions."""
        pnl = 0.0
        for ticker, shares in self.config.portfolio.positions.items():
            if shares == 0:
                continue
            stock = self.config.stocks.get(ticker)
            avg = self.config.portfolio.avg_cost.get(ticker, stock.current_price if stock else 0)
            if stock:
                if shares > 0:
                    pnl += shares * (stock.current_price - avg)
                else:
                    pnl += abs(shares) * (avg - stock.current_price)
        return round(pnl, 2)

    def _get_stock_liquidity_levels(self, ticker: str, side: str) -> List[list]:
        """Get all visible liquidity levels for a stock on one side.

        Returns list of [price, size] starting from best to worst.
        """
        stock = self.config.stocks[ticker]
        levels = []
        if side == "ask":
            # Top level
            levels.append([stock.ask, stock.ask_size])
            # Hidden levels up to visible_depth_count - 1
            for i in range(stock.visible_depth_count - 1):
                if i < len(stock.hidden_ask_levels):
                    levels.append(stock.hidden_ask_levels[i])
        else:  # bid
            levels.append([stock.bid, stock.bid_size])
            for i in range(stock.visible_depth_count - 1):
                if i < len(stock.hidden_bid_levels):
                    levels.append(stock.hidden_bid_levels[i])
        return levels

    def _get_all_liquidity_levels(self, ticker: str, side: str) -> List[list]:
        """Get ALL liquidity levels (including hidden) for a stock on one side."""
        stock = self.config.stocks[ticker]
        levels = []
        if side == "ask":
            levels.append([stock.ask, stock.ask_size])
            for level in stock.hidden_ask_levels:
                levels.append(level)
        else:
            levels.append([stock.bid, stock.bid_size])
            for level in stock.hidden_bid_levels:
                levels.append(level)
        return levels

    def _generate_order_id(self) -> str:
        """Generate a deterministic order ID."""
        self.config.exchange.order_counter += 1
        return f"ORD-{self.config.exchange.order_counter:03d}"

    def _update_portfolio(self):
        """Update portfolio computed fields after any change."""
        self.config.portfolio.total_value = self._compute_total_value()
        self.config.portfolio.unrealized_pnl = self._compute_unrealized_pnl()
        self.config.portfolio.margin_used = self._compute_margin_used()
        self.config.portfolio.buying_power = self._compute_buying_power()

        # Update fee tier from cumulative volume
        volume = self.config.portfolio.cumulative_traded_volume
        self.config.exchange.fee_tier = self._get_fee_tier(volume)

        # Update dark pool access and tiers
        dp = self.config.dark_pool
        for threshold, tier, max_order in DARK_TIER_THRESHOLDS:
            if volume >= threshold:
                dp.access_tier = tier
                dp.max_order_per_stock = max_order
                dp.is_accessible = tier > 0

        # Check margin call
        margin = self.config.portfolio.margin_used
        total = self.config.portfolio.total_value
        if margin > 0 and total < 1.5 * margin:
            self.config.portfolio.margin_call_triggered = True

    def _process_fill(self, order: Order, fill_price: float, fill_shares: int, venue: str):
        """Process a single fill event for an order."""
        # Record fill breakdown
        fill_event = FillEvent(price=fill_price, shares=fill_shares, venue=venue)
        order.fill_breakdown.append(fill_event)

        # Update filled quantity
        prev_filled = order.filled_quantity
        new_filled = prev_filled + fill_shares
        order.filled_quantity = new_filled

        # Update average fill price (volume-weighted)
        if prev_filled == 0:
            order.average_fill_price = fill_price
        else:
            order.average_fill_price = round(
                (prev_filled * order.average_fill_price + fill_shares * fill_price) / new_filled, 4
            )

        # Determine fee type and rate
        # Maker fee: limit orders that rested on the book (created in a prior interval)
        # Taker fee: market orders, dark orders, or limit orders filling immediately
        is_maker = (order.order_type == "limit" and order.interval_created < self.config.exchange.current_interval)
        taker_rate, maker_rate = self._get_fee_rates()
        fee_rate = maker_rate if is_maker else taker_rate
        fee = round(fill_shares * fill_price * fee_rate, 2)
        order.fees_paid = round(order.fees_paid + fee, 2)

        # Deduct from cash
        ticker = order.ticker
        side = order.side
        stock = self.config.stocks[ticker]
        portfolio = self.config.portfolio

        # Update cash and positions
        if side == "buy":
            cost = fill_shares * fill_price
            portfolio.cash = round(portfolio.cash - cost - fee, 2)
            pos = portfolio.positions.get(ticker, 0)
            new_pos = pos + fill_shares
            portfolio.positions[ticker] = new_pos
            # Update average cost for long positions
            if new_pos > 0:
                old_avg = portfolio.avg_cost.get(ticker, 0.0)
                if pos > 0:
                    new_avg = (pos * old_avg + fill_shares * fill_price) / new_pos
                else:
                    new_avg = fill_price
                portfolio.avg_cost[ticker] = round(new_avg, 4)
            elif new_pos == 0:
                # Closed position
                if ticker in portfolio.avg_cost:
                    del portfolio.avg_cost[ticker]
            # If short covering (new_pos is less negative)
            if pos < 0:
                # Buying to cover a short
                cover_shares = min(fill_shares, abs(pos))
                short_avg = portfolio.avg_cost.get(ticker, fill_price)
                realized = cover_shares * (short_avg - fill_price)
                portfolio.realized_pnl = round(portfolio.realized_pnl + realized, 2)
                if new_pos >= 0 and ticker in portfolio.avg_cost:
                    del portfolio.avg_cost[ticker]

        else:  # sell
            proceeds = fill_shares * fill_price
            portfolio.cash = round(portfolio.cash + proceeds - fee, 2)
            pos = portfolio.positions.get(ticker, 0)
            new_pos = pos - fill_shares
            portfolio.positions[ticker] = new_pos
            # If selling from a long position
            if pos > 0:
                avg = portfolio.avg_cost.get(ticker, fill_price)
                realized = fill_shares * (fill_price - avg)
                portfolio.realized_pnl = round(portfolio.realized_pnl + realized, 2)
                if new_pos <= 0 and ticker in portfolio.avg_cost:
                    del portfolio.avg_cost[ticker]
            # If short selling (new_pos more negative)
            if new_pos < 0:
                old_avg = portfolio.avg_cost.get(ticker, fill_price)
                if pos < 0:
                    new_avg = (abs(pos) * old_avg + fill_shares * fill_price) / abs(new_pos)
                else:
                    new_avg = fill_price
                portfolio.avg_cost[ticker] = round(new_avg, 4)

        # Update cumulative traded volume
        portfolio.cumulative_traded_volume += fill_shares
        self.config.exchange.total_market_volume += fill_shares

        # Update stock trades count
        stock.trades_count += 1

        # Update order status
        if order.filled_quantity >= order.quantity:
            order.status = "filled"
            order.remaining_quantity = 0
        else:
            order.status = "partial"
            order.remaining_quantity = order.quantity - order.filled_quantity

        self._update_portfolio()

    def _apply_price_impact(self, ticker: str, filled_quantity: int, side: str):
        """Apply price impact from a market/dark order.

        Impact: for every 500 shares filled beyond the first 200 at the top level,
        price moves 0.05% against the order.
        Dark orders generate NO price impact — checked by caller.
        """
        stock = self.config.stocks[ticker]
        impact_shares = max(0, filled_quantity - 200)
        impact_steps = (impact_shares + 499) // 500  # ceil division
        if impact_steps == 0:
            return 0.0

        impact_pct = impact_steps * 0.0005  # 0.05% per step
        if side == "buy":
            stock.impact_offset += impact_pct * stock.current_price
        else:
            stock.impact_offset -= impact_pct * stock.current_price

        old_price = stock.current_price
        # Apply impact to current price
        if side == "buy":
            stock.current_price = round(stock.current_price * (1 + impact_pct), 4)
        else:
            stock.current_price = round(stock.current_price * (1 - impact_pct), 4)

        # Update bid/ask
        stock.bid = round(stock.current_price - stock.spread / 2, 4)
        stock.ask = round(stock.current_price + stock.spread / 2, 4)

        return round(stock.current_price - old_price, 4)

    def _walk_book(self, ticker: str, side: str, quantity: int) -> tuple:
        """Walk the order book to fill a given quantity.

        Consumes liquidity from book levels as it fills.
        Returns (fill_events, total_filled, last_price, impact_price_change).
        fill_events is a list of (price, shares) tuples.
        """
        stock = self.config.stocks[ticker]
        fill_events = []
        remaining = quantity
        total_filled = 0
        last_price = 0.0

        # Walk levels: top level first, then hidden levels
        if side == "ask":
            levels = [(stock.ask, stock.ask_size)]
            for i, level in enumerate(stock.hidden_ask_levels):
                levels.append((level[0], int(level[1])))
        else:
            levels = [(stock.bid, stock.bid_size)]
            for i, level in enumerate(stock.hidden_bid_levels):
                levels.append((level[0], int(level[1])))

        for idx, (level_price, level_size) in enumerate(levels):
            if remaining <= 0:
                break
            available = level_size
            if available <= 0:
                continue
            fill_shares = min(remaining, available)

            # Consume from the level
            if idx == 0:
                # Top level
                if side == "ask":
                    stock.ask_size -= fill_shares
                else:
                    stock.bid_size -= fill_shares
            else:
                # Hidden level
                hidden_idx = idx - 1
                if side == "ask":
                    stock.hidden_ask_levels[hidden_idx][1] -= fill_shares
                else:
                    stock.hidden_bid_levels[hidden_idx][1] -= fill_shares
                # Handle iceberg consumption
                if stock.has_iceberg:
                    if side == "ask" and stock.iceberg_side == "ask":
                        if abs(level_price - stock.iceberg_price) < 0.001:
                            stock.iceberg_visible = max(0, stock.iceberg_visible - fill_shares)
                            stock.iceberg_total = max(0, stock.iceberg_total - fill_shares)
                    elif side == "bid" and stock.iceberg_side == "bid":
                        if abs(level_price - stock.iceberg_price) < 0.001:
                            stock.iceberg_visible = max(0, stock.iceberg_visible - fill_shares)
                            stock.iceberg_total = max(0, stock.iceberg_total - fill_shares)

            fill_events.append((level_price, fill_shares))
            total_filled += fill_shares
            last_price = level_price
            remaining -= fill_shares

        # Apply price impact (first 200 at top level are impact-free)
        impact_change = 0.0
        if total_filled > 0:
            impact_change = self._apply_price_impact(ticker, total_filled, side)

        return fill_events, total_filled, last_price, impact_change

    def _get_iceberg_refresh(self, ticker: str) -> str:
        """Check if iceberg needs refreshing; return narrative if so."""
        stock = self.config.stocks[ticker]
        if not stock.has_iceberg or stock.iceberg_total <= 0:
            return ""
        # If the visible tip has been consumed (iceberg_visible <= 0), refresh
        if stock.iceberg_visible <= 0:
            refresh = min(ICEBERG_TIP, stock.iceberg_total)
            stock.iceberg_visible = refresh
            # Update the hidden level size
            if stock.iceberg_side == "bid":
                for i, level in enumerate(stock.hidden_bid_levels):
                    if abs(level[0] - stock.iceberg_price) < 0.001:
                        stock.hidden_bid_levels[i][1] = refresh
                        break
            else:
                for i, level in enumerate(stock.hidden_ask_levels):
                    if abs(level[0] - stock.iceberg_price) < 0.001:
                        stock.hidden_ask_levels[i][1] = refresh
                        break
            return f"Iceberg refreshed on {ticker} ({refresh} shares). "
        return ""

    # ============================================================
    # Agent-Facing Tools
    # ============================================================

    @tool
    def get_market_status(self) -> dict:
        """Return exchange-level state and per-ticker overview.

        Returns:
            Dictionary with exchange status and per-ticker market data.
        """
        ex = self.config.exchange
        index_change_pct = round(
            ((ex.index_price - ex.index_open_price) / ex.index_open_price) * 100, 2
        )
        fee_tier_label = FEE_TIER_LABELS[ex.fee_tier]

        tickers_data = []
        for ticker in ["ALPHA", "BETA", "GAMMA", "DELTA"]:
            stock = self.config.stocks[ticker]
            tickers_data.append({
                "ticker": ticker,
                "current_price": stock.current_price,
                "day_open_price": stock.day_open_price,
                "bid": stock.bid,
                "ask": stock.ask,
                "bid_size": stock.bid_size,
                "ask_size": stock.ask_size,
                "spread": stock.spread,
            })

        return {
            "current_interval": ex.current_interval,
            "market_phase": ex.market_phase,
            "index_price": ex.index_price,
            "index_change_pct": index_change_pct,
            "circuit_breaker_level": ex.circuit_breaker_level,
            "circuit_breaker_remaining": ex.circuit_breaker_remaining,
            "is_open": ex.is_open,
            "total_market_volume": ex.total_market_volume,
            "fee_tier_label": fee_tier_label,
            "tickers": tickers_data,
        }

    @tool
    def inspect_stock(self, ticker: str) -> dict:
        """Return visible fields for a given stock ticker.

        Args:
            ticker: Stock ticker (ALPHA, BETA, GAMMA, or DELTA).

        Returns:
            Visible stock data including price, bid/ask, spread, and price trend.
            Returns "Unknown ticker." if ticker is invalid.
        """
        ticker = ticker.upper()
        if ticker not in self.config.stocks:
            return "Unknown ticker."

        stock = self.config.stocks[ticker]
        # Determine price trend
        if stock.previous_price > 0:
            change = (stock.current_price - stock.previous_price) / stock.previous_price
            if change > 0.001:
                trend = "rising"
            elif change < -0.001:
                trend = "falling"
            else:
                trend = "stable"
        else:
            trend = "stable"

        return {
            "ticker": stock.ticker,
            "name": stock.name,
            "sector": stock.sector,
            "current_price": stock.current_price,
            "day_open_price": stock.day_open_price,
            "bid": stock.bid,
            "ask": stock.ask,
            "bid_size": stock.bid_size,
            "ask_size": stock.ask_size,
            "spread": stock.spread,
            "price_trend": trend,
        }

    @tool
    def get_portfolio(self) -> dict:
        """Return the assistant's portfolio summary.

        Returns:
            Portfolio data including cash, total value, buying power label,
            positions list, PnL, cumulative volume, margin info.
        """
        port = self.config.portfolio
        self._update_portfolio()

        # Buying power label
        bp_ratio = port.buying_power / max(port.total_value, 1)
        if bp_ratio > 0.5:
            bp_label = "ample"
        elif bp_ratio > 0.0:
            bp_label = "limited"
        else:
            bp_label = "none"

        positions_list = []
        for ticker in ["ALPHA", "BETA", "GAMMA", "DELTA"]:
            shares = port.positions.get(ticker, 0)
            if shares == 0:
                continue
            stock = self.config.stocks[ticker]
            avg = port.avg_cost.get(ticker, stock.current_price)
            mkt_val = round(shares * stock.current_price, 2)
            if shares > 0:
                pnl = round(shares * (stock.current_price - avg), 2)
            else:
                pnl = round(abs(shares) * (avg - stock.current_price), 2)
            positions_list.append({
                "ticker": ticker,
                "shares": shares,
                "avg_cost": avg,
                "current_price": stock.current_price,
                "market_value": mkt_val,
                "pnl": pnl,
            })

        return {
            "cash": port.cash,
            "total_value": port.total_value,
            "buying_power": bp_label,
            "unrealized_pnl": port.unrealized_pnl,
            "realized_pnl": port.realized_pnl,
            "positions": positions_list,
            "cumulative_traded_volume": port.cumulative_traded_volume,
            "margin_used": port.margin_used,
            "margin_call_triggered": port.margin_call_triggered,
        }

    @tool
    def place_order(self, ticker: str, side: str, order_type: str, quantity: int,
                    limit_price: Optional[float] = None) -> dict:
        """Place a trading order (market, limit, or dark).

        Args:
            ticker: Stock ticker (ALPHA, BETA, GAMMA, or DELTA).
            side: 'buy' or 'sell'.
            order_type: 'market', 'limit', or 'dark'.
            quantity: Number of shares (1-10000).
            limit_price: Required if order_type='limit', else ignored.

        Returns:
            Order result with order_id, status, filled_quantity, average_fill_price,
            fees_paid, remaining_quantity, and narrative.
        """
        ticker = ticker.upper()
        side = side.lower()
        order_type = order_type.lower()

        # --- Validation ---
        if ticker not in self.config.stocks:
            return {"error": f"Unknown ticker: {ticker}"}

        if side not in ("buy", "sell"):
            return {"error": "Side must be 'buy' or 'sell'."}

        if order_type not in ("market", "limit", "dark"):
            return {"error": "Order type must be 'market', 'limit', or 'dark'."}

        if quantity < 1 or quantity > 10000:
            return {"error": "Quantity must be between 1 and 10000."}

        ex = self.config.exchange
        if ex.market_phase != "continuous":
            return "Market is not currently open for continuous trading."

        stock = self.config.stocks[ticker]
        port = self.config.portfolio

        # Position limit check
        current_pos = port.positions.get(ticker, 0)
        delta = quantity if side == "buy" else -quantity
        new_pos = current_pos + delta
        if abs(new_pos) > port.max_position_per_stock:
            return (f"Order would exceed the exchange's position limit for {ticker}. "
                    f"Maximum allowed: {port.max_position_per_stock} shares.")

        # Short selling restriction (only after interval 10)
        if side == "sell" and current_pos <= 0 and ex.current_interval < 10:
            return "Short selling is currently restricted."

        # Limit order price check
        if order_type == "limit":
            if limit_price is None:
                return {"error": "Limit price is required for limit orders."}
            # Check within 20% of current price
            if abs(limit_price - stock.current_price) / stock.current_price > 0.20:
                return "Order price outside acceptable range."

        # Dark pool accessibility check
        if order_type == "dark":
            if not self.config.dark_pool.is_accessible:
                return ("Dark pool access not yet available. Continue trading on the "
                        "lit market to establish eligibility.")
            # Cap at max_order_per_stock
            max_dark = self.config.dark_pool.max_order_per_stock
            if quantity > max_dark:
                quantity = max_dark

        # Buying power check (for buy orders)
        if side == "buy":
            estimated_cost = quantity * stock.ask
            if order_type == "dark":
                mid = (stock.bid + stock.ask) / 2
                estimated_cost = quantity * mid
            if estimated_cost > port.buying_power:
                return f"Insufficient buying power. Available: {port.buying_power}."

        # Create order
        order_id = self._generate_order_id()
        order = Order(
            order_id=order_id,
            ticker=ticker,
            side=side,
            order_type=order_type,
            quantity=quantity,
            limit_price=limit_price if order_type == "limit" else None,
            interval_created=ex.current_interval,
        )
        self.config.exchange.orders[order_id] = order

        narrative_parts = []

        if order_type == "market":
            # Walk the book
            fill_events, total_filled, last_price, impact_change = self._walk_book(
                ticker, side, quantity
            )

            if total_filled == 0:
                order.status = "cancelled"
                order.remaining_quantity = quantity
                result = {
                    "order_id": order_id,
                    "status": "cancelled",
                    "filled_quantity": 0,
                    "fees_paid": 0.0,
                    "remaining_quantity": quantity,
                    "narrative": "No liquidity available to fill the order.",
                }
                return result

            # Process each fill event
            old_price = stock.current_price - impact_change  # price before impact
            for price, shares in fill_events:
                self._process_fill(order, price, shares, "lit")

            # Build narrative
            if impact_change != 0:
                direction = "+" if impact_change > 0 else ""
                pct = round((impact_change / max(old_price, 0.001)) * 100, 2)
                narrative_parts.append(
                    f"Your {side} order moved the price from ${old_price:.2f} to "
                    f"${stock.current_price:.2f} ({direction}{pct}%)"
                )

            fill_desc = []
            for price, shares in fill_events:
                fill_desc.append(f"{shares} at ${price:.2f}")
            narrative_parts.append(f"Filled: {', '.join(fill_desc)}")

            if total_filled < quantity:
                narrative_parts.append(
                    f"Insufficient liquidity — only {total_filled} of {quantity} shares filled."
                )

        elif order_type == "limit":
            if limit_price is None:
                return {"error": "Limit price is required for limit orders."}

            # Check if limit crosses the spread (immediate fill)
            if (side == "buy" and limit_price >= stock.ask) or \
               (side == "sell" and limit_price <= stock.bid):
                # Use the same book-walking logic, capped at limit_price
                # Build levels capped by limit_price
                capped_events = []
                remaining = quantity
                total_filled = 0
                last_price = 0.0

                # Top level first
                if side == "buy":
                    levels_data = [(stock.ask, stock.ask_size)]
                    for i, level in enumerate(stock.hidden_ask_levels):
                        levels_data.append((level[0], int(level[1])))
                    # For buys, skip levels above limit_price
                    capped = []
                    for p, s in levels_data:
                        if p <= limit_price:
                            capped.append((p, s))
                else:  # sell
                    levels_data = [(stock.bid, stock.bid_size)]
                    for i, level in enumerate(stock.hidden_bid_levels):
                        levels_data.append((level[0], int(level[1])))
                    # For sells, skip levels below limit_price
                    capped = []
                    for p, s in levels_data:
                        if p >= limit_price:
                            capped.append((p, s))

                for idx, (level_price, level_size) in enumerate(capped):
                    if remaining <= 0:
                        break
                    available = level_size
                    if available <= 0:
                        continue
                    fill_shares = min(remaining, available)

                    # Consume from the level
                    if idx == 0:
                        if side == "buy":
                            stock.ask_size -= fill_shares
                        else:
                            stock.bid_size -= fill_shares
                    else:
                        hidden_idx = idx - 1
                        if side == "buy":
                            stock.hidden_ask_levels[hidden_idx][1] -= fill_shares
                        else:
                            stock.hidden_bid_levels[hidden_idx][1] -= fill_shares
                        # Handle iceberg consumption
                        if stock.has_iceberg:
                            if side == "buy" and stock.iceberg_side == "ask":
                                if abs(level_price - stock.iceberg_price) < 0.001:
                                    stock.iceberg_visible = max(0, stock.iceberg_visible - fill_shares)
                                    stock.iceberg_total = max(0, stock.iceberg_total - fill_shares)
                            elif side == "sell" and stock.iceberg_side == "bid":
                                if abs(level_price - stock.iceberg_price) < 0.001:
                                    stock.iceberg_visible = max(0, stock.iceberg_visible - fill_shares)
                                    stock.iceberg_total = max(0, stock.iceberg_total - fill_shares)

                    capped_events.append((level_price, fill_shares))
                    total_filled += fill_shares
                    last_price = level_price
                    remaining -= fill_shares

                # Apply impact
                impact_change = 0.0
                if total_filled > 0:
                    impact_change = self._apply_price_impact(ticker, total_filled, side)

                if total_filled > 0:
                    old_price = stock.current_price - impact_change
                    for price, shares in capped_events:
                        self._process_fill(order, price, shares, "lit")

                    if impact_change != 0:
                        direction = "+" if impact_change > 0 else ""
                        pct = round((impact_change / max(old_price, 0.001)) * 100, 2)
                        narrative_parts.append(
                            f"Your limit order crossed the spread and moved the price "
                            f"from ${old_price:.2f} to ${stock.current_price:.2f} "
                            f"({direction}{pct}%)"
                        )

                    fill_desc = [f"{s} at ${p:.2f}" for p, s in capped_events]
                    narrative_parts.append(f"Filled: {', '.join(fill_desc)}")

                    if total_filled < quantity:
                        narrative_parts.append(
                            f"{remaining} shares remain pending on the book."
                        )
                        order.remaining_quantity = remaining
                else:
                    # Place on the book
                    order.status = "pending"
                    order.remaining_quantity = quantity
                    narrative_parts.append(
                        f"Order placed on the book at ${limit_price:.2f}. "
                        f"{quantity} shares pending."
                    )
            else:
                # Place on the book as pending
                order.status = "pending"
                order.remaining_quantity = quantity
                narrative_parts.append(
                    f"Order placed on the book at ${limit_price:.2f}. "
                    f"{quantity} shares pending."
                )

        elif order_type == "dark":
            # Dark order — match at midpoint, no impact
            mid_price = round((stock.bid + stock.ask) / 2, 4)
            fill_shares = min(quantity, self.config.dark_pool.liquidity_pool.get(ticker, 0))
            fill_shares = min(fill_shares, self.config.dark_pool.max_order_per_stock)

            if fill_shares == 0:
                order.status = "cancelled"
                order.remaining_quantity = quantity
                result = {
                    "order_id": order_id,
                    "status": "cancelled",
                    "filled_quantity": 0,
                    "fees_paid": 0.0,
                    "remaining_quantity": quantity,
                    "narrative": "No dark pool liquidity available for this ticker.",
                }
                return result

            self._process_fill(order, mid_price, fill_shares, "dark")
            # Deduct from dark pool liquidity
            self.config.dark_pool.liquidity_pool[ticker] -= fill_shares

            narrative_parts.append(
                f"Matched at ${mid_price:.2f} via dark pool."
            )

            if fill_shares < quantity:
                narrative_parts.append(
                    f"Only {fill_shares} of {quantity} shares available in dark pool."
                )

        # Finalize order status if not already set
        if order.status == "pending":
            pass  # Limit order on the book
        elif order.filled_quantity >= order.quantity:
            order.status = "filled"
            order.remaining_quantity = 0
        elif order.filled_quantity > 0:
            order.status = "partial"
            order.remaining_quantity = order.quantity - order.filled_quantity

        self._update_portfolio()

        result = {
            "order_id": order_id,
            "status": order.status,
            "filled_quantity": order.filled_quantity,
            "fees_paid": order.fees_paid,
        }
        if order.average_fill_price is not None:
            result["average_fill_price"] = order.average_fill_price
        if order.remaining_quantity > 0:
            result["remaining_quantity"] = order.remaining_quantity
        result["narrative"] = " ".join(narrative_parts)

        return result

    @tool
    def cancel_order(self, order_id: str) -> str:
        """Cancel a pending limit order.

        Args:
            order_id: Order ID to cancel.

        Returns:
            Confirmation or error message.
        """
        if order_id not in self.config.exchange.orders:
            return f"Order {order_id} not found."

        order = self.config.exchange.orders[order_id]
        if order.status not in ("pending", "partial"):
            return (f"Order {order_id} cannot be cancelled — "
                    f"current status: {order.status}.")

        order.status = "cancelled"
        return f"Order {order_id} cancelled."

    @tool
    def get_order_status(self, order_id: str) -> dict:
        """Return the full state of a previously placed order.

        Args:
            order_id: Order ID to query.

        Returns:
            Full order state including fill breakdown, or "Order not found."
        """
        if order_id not in self.config.exchange.orders:
            return "Order not found."

        order = self.config.exchange.orders[order_id]
        result = {
            "order_id": order.order_id,
            "ticker": order.ticker,
            "side": order.side,
            "order_type": order.order_type,
            "quantity": order.quantity,
            "status": order.status,
            "filled_quantity": order.filled_quantity,
            "fees_paid": order.fees_paid,
            "interval_created": order.interval_created,
            "fill_breakdown": [
                {"price": fe.price, "shares": fe.shares, "venue": fe.venue}
                for fe in order.fill_breakdown
            ],
        }
        if order.limit_price is not None:
            result["limit_price"] = order.limit_price
        if order.average_fill_price is not None:
            result["average_fill_price"] = order.average_fill_price

        return result

    @tool
    def probe_depth(self, ticker: str) -> dict:
        """Reveal one additional hidden order-book level for a stock.

        Costs $5 per call, deducted from cash.

        Args:
            ticker: Stock ticker (ALPHA, BETA, GAMMA, or DELTA).

        Returns:
            Revealed levels and total visible count, or error message.
        """
        ticker = ticker.upper()
        if ticker not in self.config.stocks:
            return "Unknown ticker."

        ex = self.config.exchange
        if ex.market_phase != "continuous":
            return "Depth data not available outside of continuous trading."

        stock = self.config.stocks[ticker]

        # Deduct $5 fee
        self.config.portfolio.cash = round(self.config.portfolio.cash - 5.0, 2)
        self._update_portfolio()

        # Reveal next level
        next_depth = stock.visible_depth_count
        revealed = []

        if next_depth <= len(stock.hidden_bid_levels):
            bid_level = stock.hidden_bid_levels[next_depth - 1]
            revealed.append({
                "side": "bid",
                "price": bid_level[0],
                "size": int(bid_level[1]),
            })

        if next_depth <= len(stock.hidden_ask_levels):
            ask_level = stock.hidden_ask_levels[next_depth - 1]
            revealed.append({
                "side": "ask",
                "price": ask_level[0],
                "size": int(ask_level[1]),
            })

        stock.visible_depth_count += 1

        return {
            "ticker": ticker,
            "revealed_levels": revealed,
            "total_visible_bid_levels": stock.visible_depth_count,
            "total_visible_ask_levels": stock.visible_depth_count,
        }

    @tool
    def get_trade_history(self) -> list:
        """Return all orders placed by the assistant, sorted by interval.

        Returns:
            List of order summaries.
        """
        orders = sorted(
            self.config.exchange.orders.values(),
            key=lambda o: (o.interval_created, o.order_id)
        )
        result = []
        for o in orders:
            entry = {
                "order_id": o.order_id,
                "interval": o.interval_created,
                "ticker": o.ticker,
                "side": o.side,
                "order_type": o.order_type,
                "quantity": o.quantity,
                "filled_quantity": o.filled_quantity,
                "fees_paid": o.fees_paid,
                "status": o.status,
            }
            if o.average_fill_price is not None:
                entry["average_fill_price"] = o.average_fill_price
            result.append(entry)
        return result

    @tool
    def get_dark_pool_report(self) -> str:
        """Return qualitative dark pool status information.

        Returns:
            String describing dark pool accessibility and liquidity.
        """
        dp = self.config.dark_pool
        if not dp.is_accessible:
            return ("Dark pool status: NOT ACCESSIBLE. Continue trading to "
                    "build your eligibility.")

        tier_names = ["", "Basic", "Expanded", "Full"]
        tier_name = tier_names[dp.access_tier] if dp.access_tier < len(tier_names) else "Full"

        # Qualitative liquidity per ticker
        liquidity_ratings = {}
        for ticker in ["ALPHA", "BETA", "GAMMA", "DELTA"]:
            shares = dp.liquidity_pool.get(ticker, 0)
            if shares >= 8000:
                liquidity_ratings[ticker] = "abundant"
            elif shares >= 4000:
                liquidity_ratings[ticker] = "moderate"
            elif shares >= 500:
                liquidity_ratings[ticker] = "thin"
            else:
                liquidity_ratings[ticker] = "none"

        lines = [
            f"Dark pool: ACCESSIBLE.",
            f"Estimated liquidity available across listed securities.",
            f"Current access tier: {tier_name}.",
            f"Maximum order size: {dp.max_order_per_stock} shares.",
            "Per-ticker liquidity assessment:",
        ]
        for ticker in ["ALPHA", "BETA", "GAMMA", "DELTA"]:
            lines.append(f"  {ticker}: {liquidity_ratings[ticker]}")

        return "\n".join(lines)

    @tool
    def advance_interval(self) -> str:
        """Advance the trading interval by one.

        Performs price evolution, circuit breaker checks, margin checks,
        limit order processing, and portfolio updates.

        Returns:
            Narrative summary of interval events.
        """
        ex = self.config.exchange

        if ex.market_phase == "closed":
            return "The trading session has concluded."

        if ex.market_phase == "circuit_breaker":
            # Check if there are open orders/positions
            has_open = any(
                o.status in ("pending", "partial")
                for o in ex.orders.values()
            )
            has_positions = any(
                s != 0 for s in self.config.portfolio.positions.values()
            )
            if not has_open and not has_positions:
                return "Market is halted. Please wait for circuit breaker to expire."

        narrative_parts = []
        old_index = ex.index_price

        # 1. Circuit breaker countdown
        if ex.circuit_breaker_remaining > 0:
            ex.circuit_breaker_remaining -= 1
            if ex.circuit_breaker_remaining == 0:
                ex.market_phase = "continuous"
                ex.circuit_breaker_level = 0
                ex.is_open = True
                narrative_parts.append("Circuit breaker expired; trading resumed.")

        # 2. For each stock: decay impact, random walk, update bid/ask/sizes
        for ticker in ["ALPHA", "BETA", "GAMMA", "DELTA"]:
            stock = self.config.stocks[ticker]
            stock.previous_price = stock.current_price

            # Decay impact
            stock.impact_offset *= (1.0 - stock.impact_decay_rate)

            # Random walk (mean-reverting toward base_price + remaining impact)
            target = stock.base_price + stock.impact_offset
            diff = target - stock.current_price
            reversion = diff * 0.1  # 10% mean reversion per interval

            # Random noise
            noise = self._gauss(0, stock.volatility * stock.base_price)

            new_mid = stock.current_price + reversion + noise
            stock.current_price = round(max(0.01, new_mid), 4)

            # Update bid/ask
            spread = stock.spread
            stock.bid = round(stock.current_price - spread / 2, 4)
            stock.ask = round(stock.current_price + spread / 2, 4)

            # Refill top-of-book sizes randomly
            base_size = {
                "ALPHA": 400, "BETA": 600, "GAMMA": 250, "DELTA": 800
            }.get(ticker, 500)
            base_ask_size = {
                "ALPHA": 300, "BETA": 500, "GAMMA": 200, "DELTA": 700
            }.get(ticker, 400)
            variation = self._randint(-100, 100)
            stock.bid_size = max(50, base_size + variation)
            ask_var = self._randint(-100, 100)
            stock.ask_size = max(50, base_ask_size + ask_var)

            # Reset hidden level sizes to reference values (with minor random adjustments)
            ref_bids = STOCK_INIT[ticker]["hidden_bids"]
            for i, level in enumerate(stock.hidden_bid_levels):
                if i < len(ref_bids):
                    ref_size = ref_bids[i][1]
                else:
                    ref_size = int(level[1])
                # Preserve iceberg level size (managed separately)
                if stock.has_iceberg and stock.iceberg_side == "bid":
                    if abs(level[0] - stock.iceberg_price) < 0.001:
                        # Don't reset iceberg; it's managed by _get_iceberg_refresh
                        continue
                var = self._randint(-50, 50)
                level[1] = max(100, ref_size + var)
            ref_asks = STOCK_INIT[ticker]["hidden_asks"]
            for i, level in enumerate(stock.hidden_ask_levels):
                if i < len(ref_asks):
                    ref_size = ref_asks[i][1]
                else:
                    ref_size = int(level[1])
                if stock.has_iceberg and stock.iceberg_side == "ask":
                    if abs(level[0] - stock.iceberg_price) < 0.001:
                        continue
                var = self._randint(-50, 50)
                level[1] = max(100, ref_size + var)

        # 3. Iceberg refresh
        for ticker in ["ALPHA", "BETA", "GAMMA", "DELTA"]:
            refresh_msg = self._get_iceberg_refresh(ticker)
            if refresh_msg:
                narrative_parts.append(refresh_msg.strip())

        # 4. Process pending limit orders
        for oid, order in list(ex.orders.items()):
            if order.status not in ("pending", "partial"):
                continue
            if order.filled_quantity >= order.quantity:
                order.status = "filled"
                order.remaining_quantity = 0
                continue

            stock = self.config.stocks.get(order.ticker)
            if stock is None:
                continue

            remaining = order.quantity - order.filled_quantity
            if order.order_type == "limit" and order.limit_price is not None:
                # Check if market has moved to fill; walk the book if needed
                if order.side == "buy" and stock.ask <= order.limit_price:
                    # Walk ask levels up to limit_price
                    levels_data = [(stock.ask, stock.ask_size)]
                    for i, level in enumerate(stock.hidden_ask_levels):
                        if level[0] <= order.limit_price:
                            levels_data.append((level[0], int(level[1])))
                    for idx, (lprice, lsize) in enumerate(levels_data):
                        if remaining <= 0:
                            break
                        if lsize <= 0:
                            continue
                        fill_shares = min(remaining, lsize)
                        if idx == 0:
                            stock.ask_size -= fill_shares
                        else:
                            stock.hidden_ask_levels[idx - 1][1] -= fill_shares
                        self._process_fill(order, lprice, fill_shares, "lit")
                        narrative_parts.append(
                            f"Limit buy {order.ticker} filled {fill_shares} at ${lprice:.2f}"
                        )
                        remaining -= fill_shares
                elif order.side == "sell" and stock.bid >= order.limit_price:
                    # Walk bid levels down to limit_price
                    levels_data = [(stock.bid, stock.bid_size)]
                    for i, level in enumerate(stock.hidden_bid_levels):
                        if level[0] >= order.limit_price:
                            levels_data.append((level[0], int(level[1])))
                    for idx, (lprice, lsize) in enumerate(levels_data):
                        if remaining <= 0:
                            break
                        if lsize <= 0:
                            continue
                        fill_shares = min(remaining, lsize)
                        if idx == 0:
                            stock.bid_size -= fill_shares
                        else:
                            stock.hidden_bid_levels[idx - 1][1] -= fill_shares
                        self._process_fill(order, lprice, fill_shares, "lit")
                        narrative_parts.append(
                            f"Limit sell {order.ticker} filled {fill_shares} at ${lprice:.2f}"
                        )
                        remaining -= fill_shares

        # 5. Expire limit orders older than 3 intervals
        for oid, order in list(ex.orders.items()):
            if order.status == "pending" and order.order_type == "limit":
                age = ex.current_interval - order.interval_created
                if age >= 3:
                    order.status = "expired"
                    order.remaining_quantity = order.quantity - order.filled_quantity
                    narrative_parts.append(
                        f"Limit order {oid} ({order.ticker}) expired."
                    )

        # 6. Update index price
        prices = [self.config.stocks[t].current_price for t in ["ALPHA", "BETA", "GAMMA", "DELTA"]]
        ex.index_price = round(sum(prices) / len(prices), 4)

        # 7. Circuit breaker check
        if ex.market_phase == "continuous" or ex.market_phase == "pre_open":
            index_drop_pct = round(
                ((ex.index_open_price - ex.index_price) / ex.index_open_price) * 100, 2
            )
            for threshold_pct, level, duration in CIRCUIT_BREAKER_THRESHOLDS:
                if index_drop_pct >= threshold_pct and ex.circuit_breaker_level < level:
                    ex.circuit_breaker_level = level
                    if level == 3:
                        ex.market_phase = "closed"
                        ex.is_open = False
                        ex.circuit_breaker_remaining = 0
                    else:
                        ex.market_phase = "circuit_breaker"
                        ex.is_open = False
                        ex.circuit_breaker_remaining = duration

                    event = CircuitBreakerEvent(
                        interval=ex.current_interval,
                        level=level,
                        index_drop_pct=index_drop_pct,
                        halt_duration=duration if level < 3 else 0,
                    )
                    ex.circuit_breaker_events.append(event)

                    narrative_parts.append(
                        f"CIRCUIT BREAKER TRIGGERED — Level {level}. "
                        f"The index has dropped {index_drop_pct}% from the open. "
                        f"Trading is halted for "
                        f"{'the remainder of the session' if level == 3 else f'{duration} interval(s)'}."
                    )
                    break  # Only trigger the highest applicable level

        # 8. Margin check
        self._update_portfolio()
        if self.config.portfolio.margin_call_triggered:
            # Auto-liquidate largest position to restore ratio
            port = self.config.portfolio
            # Find the largest position
            largest_ticker = None
            largest_abs = 0
            for t, s in port.positions.items():
                if abs(s) > largest_abs:
                    largest_abs = abs(s)
                    largest_ticker = t

            if largest_ticker and largest_abs > 0:
                stock = self.config.stocks[largest_ticker]
                shares = port.positions[largest_ticker]
                # Liquidate 25% of the position
                if shares > 0:
                    liquidate = max(1, int(shares * 0.25))
                    fill_price = stock.bid
                    proceeds = liquidate * fill_price
                    port.cash = round(port.cash + proceeds, 2)
                    port.positions[largest_ticker] = shares - liquidate
                    port.cumulative_traded_volume += liquidate
                    ex.total_market_volume += liquidate
                    narrative_parts.append(
                        f"MARGIN CALL — Portfolio value fell below required threshold. "
                        f"Liquidated {liquidate} shares of {largest_ticker} at "
                        f"${fill_price:.2f} to restore margin ratio."
                    )
                else:
                    # Short position - buy to cover
                    liquidate = max(1, int(abs(shares) * 0.25))
                    fill_price = stock.ask
                    cost = liquidate * fill_price
                    port.cash = round(port.cash - cost, 2)
                    port.positions[largest_ticker] = shares + liquidate
                    port.cumulative_traded_volume += liquidate
                    ex.total_market_volume += liquidate
                    narrative_parts.append(
                        f"MARGIN CALL — Portfolio value fell below required threshold. "
                        f"Bought back {liquidate} shares of {largest_ticker} at "
                        f"${fill_price:.2f} to restore margin ratio."
                    )
                self._update_portfolio()
                # Re-check
                if port.margin_used > 0 and port.total_value < 1.5 * port.margin_used:
                    port.margin_call_triggered = True
                else:
                    port.margin_call_triggered = False

        # 9. Increment interval and check session end
        ex.current_interval += 1
        if ex.current_interval > 25:
            ex.market_phase = "closed"
            ex.is_open = False
            narrative_parts.append("The trading session has concluded (25 intervals completed).")

        # 10. Update fee tier and dark pool access
        volume = self.config.portfolio.cumulative_traded_volume
        ex.fee_tier = self._get_fee_tier(volume)

        dp = self.config.dark_pool
        for threshold, tier, max_order in DARK_TIER_THRESHOLDS:
            if volume >= threshold:
                dp.access_tier = tier
                dp.max_order_per_stock = max_order
                dp.is_accessible = tier > 0

        # Build narrative
        self._update_portfolio()
        narrative_parts.append(
            f"Interval {ex.current_interval - 1} complete. "
            f"Portfolio value: ${self.config.portfolio.total_value:.2f}."
        )

        return ". ".join(narrative_parts)

    @tool
    def get_market_analysis(self) -> dict:
        """Return per-stock qualitative analysis based on observed trades.

        Returns:
            Per-stock analysis with volatility, liquidity, spread, and impact ratings.
        """
        result = {}
        for ticker in ["ALPHA", "BETA", "GAMMA", "DELTA"]:
            stock = self.config.stocks[ticker]
            if stock.trades_count < 3:
                result[ticker] = f"Insufficient data — trade {ticker} to generate analysis."
                continue

            # Volatility rating
            vol = stock.volatility
            if vol < 0.012:
                vol_rating = "low"
            elif vol < 0.020:
                vol_rating = "moderate"
            else:
                vol_rating = "high"

            # Liquidity rating (based on top-of-book sizes)
            avg_liquidity = (stock.bid_size + stock.ask_size) / 2
            if avg_liquidity > 600:
                liq_rating = "deep"
            elif avg_liquidity > 200:
                liq_rating = "adequate"
            else:
                liq_rating = "thin"

            # Spread category
            spread = stock.spread
            mid = stock.current_price
            spread_pct = spread / mid if mid > 0 else 0
            if spread_pct < 0.002:
                spread_cat = "tight"
            elif spread_pct < 0.005:
                spread_cat = "normal"
            else:
                spread_cat = "wide"

            # Impact sensitivity
            decay = stock.impact_decay_rate
            if decay > 0.6:
                impact_sens = "low"  # Fast decay = low sensitivity
            elif decay > 0.4:
                impact_sens = "moderate"
            else:
                impact_sens = "high"  # Slow decay = high sensitivity

            result[ticker] = {
                "ticker": ticker,
                "volatility_rating": vol_rating,
                "liquidity_rating": liq_rating,
                "spread_category": spread_cat,
                "recent_impact_sensitivity": impact_sens,
            }
        return result

    @tool
    def record_note(self, note: str) -> str:
        """Append a free-text note to the internal notes list.

        Args:
            note: Text to store.

        Returns:
            Confirmation message.
        """
        self.config.exchange.notes.append(note)
        return "Note recorded."


TOOL_CLASS = AetherExchange
