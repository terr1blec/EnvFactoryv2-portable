"""
Mercury Trading Environment — Financial Market-Making Simulation

Database schema (Pydantic v2) plus environment class with agent-facing tools.
"""

from __future__ import annotations

import math
import random
from typing import Dict, List, Optional

from pydantic import BaseModel, Field
from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Helper types for order-book internals
# ---------------------------------------------------------------------------

class OrderBookLevel(BaseModel):
    """A single price level on the order book (bid or ask side)."""
    price: float = Field(..., description="Price level")
    visible_size: int = Field(..., ge=0, description="Visible shares at this level")
    hidden_size: int = Field(default=0, ge=0, description="Iceberg reserve shares (hidden)")
    refills_used: int = Field(default=0, ge=0, le=5, description="Number of times visible depth was replenished this round")
    has_iceberg_marker: bool = Field(default=False, description="Whether [I] marker should be shown")


class OrderBookDepth(BaseModel):
    """Full order book for one security."""
    ticker: str = Field(..., description="Security ticker")
    levels_bid: List[OrderBookLevel] = Field(default=[], description="Bid levels (best first)")
    levels_ask: List[OrderBookLevel] = Field(default=[], description="Ask levels (best first)")
    spread_cents: float = Field(default=0.0, description="Best bid-ask spread in cents")
    spread_bps: float = Field(default=0.0, description="Best bid-ask spread in basis points")


# ---------------------------------------------------------------------------
# Entity models
# ---------------------------------------------------------------------------

class TradingFirm(BaseModel):
    """The assistant's firm state."""
    firm_name: str = Field(default="Mercury Trading", description="Name of the trading firm")
    capital: float = Field(default=1_000_000.00, ge=0, description="Remaining capital in USD")
    inventory: Dict[str, int] = Field(
        default_factory=lambda: {"NOVA": 0, "QTECH": 0, "AETHER": 0, "BLUE": 0},
        description="Shares held per security (positive = long, negative = short)"
    )
    total_pnl: float = Field(default=0.0, description="Realized + unrealized P&L")
    registered_securities: List[str] = Field(
        default_factory=lambda: ["NOVA", "QTECH", "AETHER", "BLUE"],
        description="Securities the firm is registered as a market maker in"
    )
    warning_count: int = Field(default=0, ge=0, le=3, description="Regulatory warnings received")
    is_suspended: bool = Field(default=False, description="Whether the firm is suspended from trading")
    suspension_rounds_remaining: int = Field(default=0, ge=0, description="Rounds left in suspension")
    notes: List[str] = Field(default=[], description="Internal notes (free text)")


class Exchange(BaseModel):
    """Market venue state."""
    exchange_name: str = Field(default="Ion Exchange", description="Name of the exchange")
    current_round: int = Field(default=0, ge=0, le=50, description="Current trading round")
    volatility_regime: str = Field(default="calm", description="Hidden. calm / turbulent / crisis")
    regime_duration: int = Field(default=0, ge=0, description="Rounds the current regime has persisted")
    circuit_breaker_level: int = Field(default=0, ge=0, le=3, description="0=normal, 1/2/3=halt level")
    market_index_decline: float = Field(default=0.0, ge=0, description="Cumulative index % decline from high")
    in_halt: bool = Field(default=False, description="Whether trading is halted")
    halt_rounds_remaining: int = Field(default=0, ge=0, description="Rounds left in halt")
    operating_hours: str = Field(default="regular", description="regular or extended")
    total_operations: int = Field(default=0, ge=0, description="Count of state-changing tool calls")
    index_high: float = Field(default=1.0, description="Highest index value seen")
    rng_counter: int = Field(default=0, ge=0, description="Deterministic RNG counter")


class Security(BaseModel):
    """One of the 4 traded securities."""
    ticker: str = Field(..., description="Security ticker (NOVA, QTECH, AETHER, BLUE)")
    name: str = Field(default="", description="Full company name")
    base_price: float = Field(..., ge=0, description="Fundamental reference price")
    midpoint_price: float = Field(..., ge=0, description="Current fair-value midpoint")
    last_price: float = Field(..., ge=0, description="Last traded price")
    daily_high: float = Field(..., ge=0, description="Highest midpoint this session")
    daily_low: float = Field(..., ge=0, description="Lowest midpoint this session")
    volatility_calm: float = Field(default=0.005, ge=0, description="Volatility in calm regime")
    volatility_turbulent: float = Field(default=0.015, ge=0, description="Volatility in turbulent regime")
    volatility_crisis: float = Field(default=0.030, ge=0, description="Volatility in crisis regime")
    spread_bps_calm: float = Field(default=3.0, ge=0, description="Fair spread bps in calm regime")
    spread_bps_turbulent: float = Field(default=8.0, ge=0, description="Fair spread bps in turbulent regime")
    spread_bps_crisis: float = Field(default=20.0, ge=0, description="Fair spread bps in crisis regime")
    correlation_group: int = Field(default=1, ge=1, le=2, description="Correlation group (1=NOVA+QTECH, 2=AETHER+BLUE)")
    visible_bid_depth: int = Field(default=0, ge=0, description="Total visible shares at best bid level")
    visible_ask_depth: int = Field(default=0, ge=0, description="Total visible shares at best ask level")
    hidden_bid_depth: int = Field(default=0, ge=0, description="Hidden iceberg reserve on bid side")
    hidden_ask_depth: int = Field(default=0, ge=0, description="Hidden iceberg reserve on ask side")
    iceberg_refill_count: int = Field(default=0, ge=0, le=5, description="Times iceberg replenished this round")
    informed_trade_probability: float = Field(default=0.10, ge=0, le=1, description="Probability next market order is informed")
    last_news_event: Optional[str] = Field(default=None, description="News event description for this round")
    # Temporary price impact tracking
    temp_impact: float = Field(default=0.0, description="Accumulated temporary price impact")
    temp_impact_rounds: int = Field(default=0, ge=0, description="Rounds remaining for temporary impact reversion")


class Quote(BaseModel):
    """Two-sided quote posted by the firm for a security."""
    ticker: str = Field(..., description="Security ticker")
    bid_price: Optional[float] = Field(default=None, description="Price to buy")
    bid_size: int = Field(default=100, ge=100, le=500, description="Shares to buy at bid")
    ask_price: Optional[float] = Field(default=None, description="Price to sell")
    ask_size: int = Field(default=100, ge=100, le=500, description="Shares to sell at ask")
    is_active: bool = Field(default=False, description="Whether this quote is displayed on the exchange")
    round_posted: Optional[int] = Field(default=None, description="Round when quote was posted/replaced")
    times_hit: int = Field(default=0, ge=0, description="Times this quote was executed against this round")


class Order(BaseModel):
    """An order placed by the firm."""
    order_id: str = Field(..., description="Unique order identifier")
    ticker: str = Field(..., description="Security ticker")
    side: str = Field(..., description="'buy' or 'sell'")
    order_type: str = Field(..., description="'market' or 'limit'")
    price: Optional[float] = Field(default=None, description="Limit price (null for market)")
    quantity: int = Field(..., ge=1, le=1000, description="Number of shares")
    filled_quantity: int = Field(default=0, ge=0, description="Shares executed")
    average_fill_price: Optional[float] = Field(default=None, description="Value-weighted avg fill price")
    status: str = Field(default="pending", description="pending/filled/partial/cancelled")
    round_placed: int = Field(..., ge=0, description="Round when order was placed")


class Trade(BaseModel):
    """A record of an executed trade."""
    trade_id: str = Field(..., description="Unique trade identifier")
    ticker: str = Field(..., description="Security ticker")
    side: str = Field(..., description="'buy' or 'sell' (firm's perspective)")
    price: float = Field(..., description="Execution price")
    quantity: int = Field(..., description="Shares executed")
    round: int = Field(..., ge=0, description="Round when trade occurred")
    is_informed: bool = Field(default=False, description="Hidden. Whether trade was from an informed trader")


# ---------------------------------------------------------------------------
# Reference data constants
# ---------------------------------------------------------------------------

SECURITY_META = {
    "NOVA": {
        "name": "NovaCorp Technologies",
        "base_price": 150.00,
        "vol_calm": 0.005, "vol_turbulent": 0.015, "vol_crisis": 0.030,
        "spread_calm": 3.0, "spread_turbulent": 8.0, "spread_crisis": 20.0,
        "corr_group": 1,
    },
    "QTECH": {
        "name": "QuantumTech Industries",
        "base_price": 87.50,
        "vol_calm": 0.008, "vol_turbulent": 0.020, "vol_crisis": 0.035,
        "spread_calm": 5.0, "spread_turbulent": 12.0, "spread_crisis": 30.0,
        "corr_group": 1,
    },
    "AETHER": {
        "name": "Aether Energy Systems",
        "base_price": 205.00,
        "vol_calm": 0.004, "vol_turbulent": 0.012, "vol_crisis": 0.025,
        "spread_calm": 2.0, "spread_turbulent": 6.0, "spread_crisis": 15.0,
        "corr_group": 2,
    },
    "BLUE": {
        "name": "BlueStar Financial Corp",
        "base_price": 45.00,
        "vol_calm": 0.012, "vol_turbulent": 0.025, "vol_crisis": 0.040,
        "spread_calm": 12.0, "spread_turbulent": 25.0, "spread_crisis": 50.0,
        "corr_group": 2,
    },
}

REGIME_TRANSITION_PROBS = {
    "calm":      {"calm": 0.85, "turbulent": 0.12, "crisis": 0.03},
    "turbulent": {"calm": 0.20, "turbulent": 0.65, "crisis": 0.15},
    "crisis":    {"calm": 0.05, "turbulent": 0.25, "crisis": 0.70},
}

MAX_SPREAD_MULTIPLE = {"calm": 2.0, "turbulent": 2.5, "crisis": 3.0}

INFORMED_PROB = {"calm": 0.10, "turbulent": 0.25, "crisis": 0.40}

PRICE_IMPACT_REGIME_MULT = {"calm": 1.0, "turbulent": 1.5, "crisis": 2.5}

POSITION_LIMIT = 5000

CARRY_COST_RATE = 0.0001

# ---------------------------------------------------------------------------
# Main state model
# ---------------------------------------------------------------------------

class MercuryState(BaseModel):
    """Complete state of the Mercury Trading environment."""
    firm: TradingFirm = Field(default_factory=TradingFirm, description="The trading firm")
    exchange: Exchange = Field(default_factory=Exchange, description="The exchange / market venue")
    securities: Dict[str, Security] = Field(
        default_factory=lambda: {
            ticker: Security(
                ticker=ticker,
                name=meta["name"],
                base_price=meta["base_price"],
                midpoint_price=meta["base_price"],
                last_price=meta["base_price"],
                daily_high=meta["base_price"],
                daily_low=meta["base_price"],
                volatility_calm=meta["vol_calm"],
                volatility_turbulent=meta["vol_turbulent"],
                volatility_crisis=meta["vol_crisis"],
                spread_bps_calm=meta["spread_calm"],
                spread_bps_turbulent=meta["spread_turbulent"],
                spread_bps_crisis=meta["spread_crisis"],
                correlation_group=meta["corr_group"],
            )
            for ticker, meta in SECURITY_META.items()
        },
        description="All securities keyed by ticker"
    )
    quotes: Dict[str, Quote] = Field(
        default_factory=lambda: {
            ticker: Quote(ticker=ticker) for ticker in ["NOVA", "QTECH", "AETHER", "BLUE"]
        },
        description="Active quotes per security"
    )
    order_books: Dict[str, OrderBookDepth] = Field(
        default_factory=dict,
        description="Current order book depth per security"
    )
    orders: List[Order] = Field(default=[], description="All orders placed")
    trades: List[Trade] = Field(default=[], description="All trades executed")
    order_counter: int = Field(default=0, ge=0, description="Order ID counter")
    trade_counter: int = Field(default=0, ge=0, description="Trade ID counter")


DATABASE_SCHEMA = [
    OrderBookLevel,
    OrderBookDepth,
    TradingFirm,
    Exchange,
    Security,
    Quote,
    Order,
    Trade,
    MercuryState,
]

# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class MercuryTrading:
    """Mercury Trading market-making simulation environment."""

    def __init__(self, config: dict):
        self.config = MercuryState(**config)

    # ------------------------------------------------------------------
    # Deterministic RNG helper
    # ------------------------------------------------------------------

    def _next_rng(self) -> random.Random:
        """Return a seeded Random instance and advance the counter."""
        seed = self.config.exchange.rng_counter
        self.config.exchange.rng_counter += 1
        return random.Random(seed)

    # ------------------------------------------------------------------
    # Security helpers
    # ------------------------------------------------------------------

    def _get_spread_bps(self, sec: Security, regime: str) -> float:
        """Return the fair spread in basis points for a security in the given regime."""
        if regime == "calm":
            return sec.spread_bps_calm
        elif regime == "turbulent":
            return sec.spread_bps_turbulent
        else:
            return sec.spread_bps_crisis

    def _get_volatility(self, sec: Security, regime: str) -> float:
        """Return the volatility for a security in the given regime."""
        if regime == "calm":
            return sec.volatility_calm
        elif regime == "turbulent":
            return sec.volatility_turbulent
        else:
            return sec.volatility_crisis

    def _fair_spread_dollars(self, sec: Security, regime: str) -> float:
        """Compute the fair spread in dollars = midpoint * spread_bps / 10000."""
        return sec.midpoint_price * self._get_spread_bps(sec, regime) / 10000.0

    def _max_allowed_spread_dollars(self, sec: Security, regime: str) -> float:
        """Maximum allowed spread before a warning."""
        return self._fair_spread_dollars(sec, regime) * MAX_SPREAD_MULTIPLE[regime]

    def _market_condition_label(self, regime: str) -> str:
        """Qualitative label for inspect_exchange."""
        if regime == "calm":
            return "Market conditions appear calm"
        elif regime == "turbulent":
            return "Market conditions appear somewhat turbulent"
        else:
            return "Market conditions appear extremely volatile"

    def _liquidity_label(self, visible_depth: int) -> str:
        """Qualitative liquidity description."""
        if visible_depth >= 5000:
            return "Deep liquid book"
        elif visible_depth >= 1000:
            return "Moderate depth"
        else:
            return "Thin book \u2014 wide spreads expected"

    # ------------------------------------------------------------------
    # Normal random variate via Box-Muller (deterministic)
    # ------------------------------------------------------------------

    def _box_miller(self, rng: random.Random) -> float:
        """Generate a standard normal random variable."""
        u1 = rng.random()
        u2 = rng.random()
        if u1 == 0.0:
            u1 = 1e-12
        return math.sqrt(-2.0 * math.log(u1)) * math.cos(2.0 * math.pi * u2)

    # ------------------------------------------------------------------
    # Order book generation
    # ------------------------------------------------------------------

    def _generate_order_book(self, sec: Security, regime: str):
        """Generate or regenerate the order book for a security."""
        ticker = sec.ticker
        midpoint = sec.midpoint_price
        spread_dollars = self._fair_spread_dollars(sec, regime)
        tick_size = 0.01

        # Best bid and ask (rounded to nearest tick)
        half_spread = spread_dollars / 2.0
        best_bid = round((midpoint - half_spread) / tick_size) * tick_size
        best_ask = round((midpoint + half_spread) / tick_size) * tick_size
        if best_bid >= best_ask:
            best_bid = best_ask - tick_size

        # Base daily volume to scale depth
        base_daily_volume = {"NOVA": 500000, "QTECH": 350000, "AETHER": 600000, "BLUE": 200000}
        bdv = base_daily_volume.get(ticker, 500000)
        base_depth = max(100, int(bdv / 5000))

        rng = self._next_rng()

        # Generate bid levels
        bid_levels: List[OrderBookLevel] = []
        price = best_bid
        for _ in range(10):
            visible = max(100, int(base_depth * (0.5 + rng.random() * 1.0)))
            bid_levels.append(OrderBookLevel(price=price, visible_size=visible))
            price = round((price - tick_size) / tick_size) * tick_size

        # Generate ask levels
        ask_levels: List[OrderBookLevel] = []
        price = best_ask
        for _ in range(10):
            visible = max(100, int(base_depth * (0.5 + rng.random() * 1.0)))
            ask_levels.append(OrderBookLevel(price=price, visible_size=visible))
            price = round((price + tick_size) / tick_size) * tick_size

        # Iceberg logic: 60% chance each side independently has a hidden order
        iceberg_prob = 0.60

        sec.hidden_bid_depth = 0
        sec.hidden_ask_depth = 0
        sec.iceberg_refill_count = 0

        # Bid side iceberg
        if rng.random() < iceberg_prob:
            total_hidden = int(rng.random() * 10000) + 100  # 100-10100
            visible_pct = 0.10 + rng.random() * 0.15
            if len(bid_levels) > 0:
                bl = bid_levels[0]
                old_visible = bl.visible_size
                total_shares = int(old_visible / visible_pct) if visible_pct > 0 else old_visible
                total_shares = max(old_visible, total_shares)
                visible_new = min(old_visible, total_shares)
                hidden_new = total_shares - visible_new
                bl.visible_size = visible_new
                bl.hidden_size = hidden_new
                bl.has_iceberg_marker = False
                sec.hidden_bid_depth = hidden_new

        # Ask side iceberg (use separate rng to maintain deterministic sequence)
        rng2 = self._next_rng()
        if rng2.random() < iceberg_prob:
            total_hidden = int(rng2.random() * 10000) + 100
            visible_pct = 0.10 + rng2.random() * 0.15
            if len(ask_levels) > 0:
                al = ask_levels[0]
                old_visible = al.visible_size
                total_shares = int(old_visible / visible_pct) if visible_pct > 0 else old_visible
                total_shares = max(old_visible, total_shares)
                visible_new = min(old_visible, total_shares)
                hidden_new = total_shares - visible_new
                al.visible_size = visible_new
                al.hidden_size = hidden_new
                al.has_iceberg_marker = False
                sec.hidden_ask_depth = hidden_new

        # Update visible bid/ask depth
        if len(bid_levels) > 0:
            sec.visible_bid_depth = bid_levels[0].visible_size
        else:
            sec.visible_bid_depth = 0

        if len(ask_levels) > 0:
            sec.visible_ask_depth = ask_levels[0].visible_size
        else:
            sec.visible_ask_depth = 0

        spread_cents = round((best_ask - best_bid) * 100, 2)
        spread_bps_val = round((best_ask - best_bid) / midpoint * 10000, 2) if midpoint > 0 else 0

        order_book = OrderBookDepth(
            ticker=ticker,
            levels_bid=bid_levels,
            levels_ask=ask_levels,
            spread_cents=spread_cents,
            spread_bps=spread_bps_val,
        )
        self.config.order_books[ticker] = order_book

    # ------------------------------------------------------------------
    # P&L update
    # ------------------------------------------------------------------

    def _update_pnl(self):
        """Update total_pnl = capital + market_value_of_inventory - initial_capital."""
        firm = self.config.firm
        total_mv = 0.0
        for ticker in ["NOVA", "QTECH", "AETHER", "BLUE"]:
            sec = self.config.securities[ticker]
            total_mv += firm.inventory[ticker] * sec.midpoint_price
        firm.total_pnl = firm.capital + total_mv - 1_000_000.0

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def inspect_exchange(self) -> dict:
        """Return the exchange state summary.

        Returns:
            Dictionary with exchange name, current round, operating hours,
            halt status, and qualitative market condition label.
        """
        exch = self.config.exchange
        return {
            "exchange_name": exch.exchange_name,
            "current_round": exch.current_round,
            "operating_hours": exch.operating_hours,
            "in_halt": exch.in_halt,
            "halt_rounds_remaining": exch.halt_rounds_remaining if exch.in_halt else 0,
            "market_conditions": self._market_condition_label(exch.volatility_regime),
        }

    @tool
    def inspect_security(self, ticker: str) -> dict:
        """Return visible fields for a security.

        Args:
            ticker: Security ticker (NOVA, QTECH, AETHER, BLUE).

        Returns:
            Security visible fields including midpoint, last price, visible depth,
            and liquidity description.
        """
        ticker = ticker.upper()
        if ticker not in self.config.securities:
            return f"Unknown ticker: {ticker}"
        if ticker not in self.config.order_books:
            sec = self.config.securities[ticker]
            self._generate_order_book(sec, self.config.exchange.volatility_regime)
        sec = self.config.securities[ticker]
        return {
            "ticker": sec.ticker,
            "name": sec.name,
            "midpoint_price": round(sec.midpoint_price, 2),
            "last_price": round(sec.last_price, 2),
            "visible_bid_depth": sec.visible_bid_depth,
            "visible_ask_depth": sec.visible_ask_depth,
            "liquidity": self._liquidity_label(max(sec.visible_bid_depth, sec.visible_ask_depth)),
        }

    @tool
    def view_order_book(self, ticker: str, levels: int = 5) -> dict:
        """Return the top N levels of the order book for a security.

        Args:
            ticker: Security ticker.
            levels: Number of price levels to show (1-10).

        Returns:
            Order book depth table with bid and ask levels, spread info.
        """
        ticker = ticker.upper()
        if ticker not in self.config.securities:
            return "Unknown ticker."

        levels = max(1, min(10, levels))

        sec = self.config.securities[ticker]
        if ticker not in self.config.order_books:
            self._generate_order_book(sec, self.config.exchange.volatility_regime)

        ob = self.config.order_books[ticker]

        bid_rows = []
        for i, bl in enumerate(ob.levels_bid[:levels]):
            marker = " [I]" if bl.has_iceberg_marker else ""
            bid_rows.append({
                "level": i + 1,
                "price": round(bl.price, 2),
                "size": bl.visible_size,
                "marker": marker.strip(),
            })

        ask_rows = []
        for i, al in enumerate(ob.levels_ask[:levels]):
            marker = " [I]" if al.has_iceberg_marker else ""
            ask_rows.append({
                "level": i + 1,
                "price": round(al.price, 2),
                "size": al.visible_size,
                "marker": marker.strip(),
            })

        return {
            "ticker": ticker,
            "midpoint": round(sec.midpoint_price, 2),
            "spread_cents": ob.spread_cents,
            "spread_bps": ob.spread_bps,
            "bid_levels": bid_rows,
            "ask_levels": ask_rows,
        }

    @tool
    def post_quote(self, ticker: str, bid_price: float, ask_price: float,
                   bid_size: int = 100, ask_size: int = 100) -> dict:
        """Post a two-sided quote for a registered security.

        Args:
            ticker: Security ticker.
            bid_price: Price to buy at.
            ask_price: Price to sell at (must be > bid_price).
            bid_size: Number of shares to buy (100-500).
            ask_size: Number of shares to sell (100-500).

        Returns:
            Confirmation message, may include warning about spread width.
        """
        ticker = ticker.upper()
        exch = self.config.exchange
        firm = self.config.firm

        if ticker not in self.config.securities:
            return f"Unknown ticker: {ticker}"

        if firm.is_suspended:
            return "Your firm is currently suspended from market making."

        if exch.in_halt:
            return "Trading is halted due to market-wide circuit breaker."

        if ticker not in firm.registered_securities:
            return f"You are not registered as a market maker in {ticker}."

        if bid_price >= ask_price:
            return "Bid price must be below ask price."

        bid_size = max(100, min(500, int(bid_size)))
        ask_size = max(100, min(500, int(ask_size)))

        exch.total_operations += 1

        sec = self.config.securities[ticker]

        quote = self.config.quotes[ticker]
        quote.bid_price = bid_price
        quote.bid_size = bid_size
        quote.ask_price = ask_price
        quote.ask_size = ask_size
        quote.is_active = True
        quote.round_posted = exch.current_round
        quote.times_hit = 0

        # Check spread width against hidden threshold
        regime = exch.volatility_regime
        quoted_spread = ask_price - bid_price
        max_spread = self._max_allowed_spread_dollars(sec, regime)

        msg = f"Quote posted for {ticker}: bid {bid_price} x {bid_size}, ask {ask_price} x {ask_size}"

        if quoted_spread > max_spread:
            firm.warning_count += 1
            if firm.warning_count >= 3:
                firm.is_suspended = True
                firm.suspension_rounds_remaining = 10
                return f"Your market maker registration has been suspended for posting non-competitive quotes. You may not trade for 10 rounds."
            else:
                msg += " [Note: The exchange has issued a warning about your quoted spread width.]"

        return msg

    @tool
    def cancel_quote(self, ticker: str) -> str:
        """Cancel the firm's active quote for a security.

        Args:
            ticker: Security ticker.

        Returns:
            Confirmation message.
        """
        ticker = ticker.upper()
        if ticker not in self.config.quotes:
            return "No active quote to cancel."

        quote = self.config.quotes[ticker]
        if not quote.is_active:
            return "No active quote to cancel."

        quote.is_active = False
        self.config.exchange.total_operations += 1
        return f"Quote for {ticker} cancelled."

    @tool
    def market_order(self, ticker: str, side: str, quantity: int) -> dict:
        """Place a market order to buy or sell shares.

        Args:
            ticker: Security ticker.
            side: 'buy' or 'sell'.
            quantity: Number of shares (1-1000).

        Returns:
            Trade details including order_id, filled quantity, average price,
            total cost/proceeds, and iceberg observations.
        """
        ticker = ticker.upper()
        side = side.lower()
        exch = self.config.exchange
        firm = self.config.firm

        if ticker not in self.config.securities:
            return f"Unknown ticker: {ticker}"

        if firm.is_suspended:
            return "Your firm is suspended from trading."

        if exch.in_halt:
            return "Trading is halted."

        quantity = int(quantity)
        if quantity <= 0:
            return "Quantity must be positive."
        quantity = min(1000, quantity)

        sec = self.config.securities[ticker]
        if ticker not in self.config.order_books:
            self._generate_order_book(sec, exch.volatility_regime)

        ob = self.config.order_books[ticker]

        if side == "buy":
            levels = ob.levels_ask
            direction_sign = 1
        elif side == "sell":
            levels = ob.levels_bid
            direction_sign = -1
        else:
            return "Side must be 'buy' or 'sell'."

        if not levels:
            return f"No liquidity available for {ticker} on the {'ask' if side == 'buy' else 'bid'} side."

        # Walk the book
        remaining = quantity
        total_cost = 0.0
        total_shares_filled = 0
        iceberg_observations: List[str] = []

        level_idx = 0
        while remaining > 0 and level_idx < len(levels):
            level = levels[level_idx]
            fill_at_this_level = min(remaining, level.visible_size)

            if fill_at_this_level > 0:
                total_cost += fill_at_this_level * level.price
                total_shares_filled += fill_at_this_level
                level.visible_size -= fill_at_this_level
                remaining -= fill_at_this_level

                # Check for iceberg replenishment
                if level.hidden_size > 0 and level.refills_used < 5:
                    replenish = min(level.hidden_size, level.visible_size + fill_at_this_level)
                    replenish = min(replenish, level.hidden_size)
                    if replenish > 0:
                        level.visible_size += replenish
                        level.hidden_size -= replenish
                        level.refills_used += 1
                        level.has_iceberg_marker = True
                        if side == "buy":
                            sec.hidden_ask_depth = level.hidden_size
                        else:
                            sec.hidden_bid_depth = level.hidden_size
                        sec.iceberg_refill_count = min(sec.iceberg_refill_count + 1, 5)
                        iceberg_observations.append(
                            f"Depth replenished at {round(level.price, 2)} \u2014 {replenish} more shares appeared."
                        )

                if level.visible_size == 0 and remaining > 0:
                    level_idx += 1
            else:
                level_idx += 1

        if total_shares_filled == 0:
            return f"No {side} liquidity available for {ticker}."

        avg_price = total_cost / total_shares_filled

        # Update firm inventory and capital
        inv_change = total_shares_filled if side == "buy" else -total_shares_filled
        new_inventory = firm.inventory[ticker] + inv_change

        if abs(new_inventory) > POSITION_LIMIT:
            return "Position limit would be exceeded."

        if side == "buy":
            if total_cost > firm.capital:
                return "Insufficient capital."
            firm.capital -= total_cost
        else:
            firm.capital += total_cost

        firm.inventory[ticker] = new_inventory
        sec.last_price = avg_price

        # Determine if this trade is from an informed trader
        rng = self._next_rng()
        is_informed = rng.random() < sec.informed_trade_probability

        # Price impact
        regime = exch.volatility_regime
        vol = self._get_volatility(sec, regime)
        total_visible_depth = max(1, sum(l.visible_size for l in levels))
        impact_magnitude = vol * math.sqrt(quantity / total_visible_depth) * PRICE_IMPACT_REGIME_MULT[regime]
        impact = direction_sign * impact_magnitude * sec.midpoint_price

        if is_informed:
            sec.midpoint_price += impact
        else:
            sec.midpoint_price += impact
            sec.temp_impact += impact
            sec.temp_impact_rounds = 2

        sec.daily_high = max(sec.daily_high, sec.midpoint_price)
        sec.daily_low = min(sec.daily_low, sec.midpoint_price)

        if ob.levels_bid:
            sec.visible_bid_depth = ob.levels_bid[0].visible_size
        else:
            sec.visible_bid_depth = 0

        if ob.levels_ask:
            sec.visible_ask_depth = ob.levels_ask[0].visible_size
        else:
            sec.visible_ask_depth = 0

        # Record order
        order_id = f"ORD-{self.config.order_counter}"
        self.config.order_counter += 1

        order = Order(
            order_id=order_id,
            ticker=ticker,
            side=side,
            order_type="market",
            price=None,
            quantity=quantity,
            filled_quantity=total_shares_filled,
            average_fill_price=avg_price,
            status="filled" if remaining == 0 else "partial",
            round_placed=exch.current_round,
        )
        self.config.orders.append(order)

        # Record trade
        trade_id = f"TRD-{self.config.trade_counter}"
        self.config.trade_counter += 1

        trade = Trade(
            trade_id=trade_id,
            ticker=ticker,
            side=side,
            price=avg_price,
            quantity=total_shares_filled,
            round=exch.current_round,
            is_informed=is_informed,
        )
        self.config.trades.append(trade)

        self._update_pnl()
        exch.total_operations += 1

        result: dict = {
            "order_id": order_id,
            "trade_id": trade_id,
            "ticker": ticker,
            "side": side,
            "filled_quantity": total_shares_filled,
            "average_fill_price": round(avg_price, 2),
        }
        if side == "buy":
            result["total_cost"] = round(total_cost, 2)
        else:
            result["total_proceeds"] = round(total_cost, 2)

        if iceberg_observations:
            result["iceberg_observations"] = iceberg_observations

        return result

    @tool
    def limit_order(self, ticker: str, side: str, price: float, quantity: int) -> dict:
        """Place a limit order.

        Args:
            ticker: Security ticker.
            side: 'buy' or 'sell'.
            price: Limit price.
            quantity: Number of shares (1-1000).

        Returns:
            Order details including status.
        """
        ticker = ticker.upper()
        side = side.lower()
        exch = self.config.exchange
        firm = self.config.firm

        if ticker not in self.config.securities:
            return f"Unknown ticker: {ticker}"

        if firm.is_suspended:
            return "Your firm is suspended from trading."

        if exch.in_halt:
            return "Trading is halted."

        quantity = int(quantity)
        if quantity <= 0:
            return "Quantity must be positive."
        quantity = min(1000, quantity)

        sec = self.config.securities[ticker]
        if ticker not in self.config.order_books:
            self._generate_order_book(sec, exch.volatility_regime)

        ob = self.config.order_books[ticker]

        order_id = f"ORD-{self.config.order_counter}"
        self.config.order_counter += 1

        filled_qty = 0
        total_cost = 0.0
        status = "pending"

        if side == "buy":
            for al in ob.levels_ask:
                if al.price <= price:
                    match_qty = min(quantity - filled_qty, al.visible_size)
                    if match_qty > 0:
                        total_cost += match_qty * al.price
                        filled_qty += match_qty
                        al.visible_size -= match_qty

                        # Iceberg replenishment check
                        if al.hidden_size > 0 and al.refills_used < 5:
                            replenish = min(al.hidden_size, al.visible_size + match_qty)
                            replenish = min(replenish, al.hidden_size)
                            if replenish > 0:
                                al.visible_size += replenish
                                al.hidden_size -= replenish
                                al.refills_used += 1
                                al.has_iceberg_marker = True
                                sec.hidden_ask_depth = al.hidden_size
                                sec.iceberg_refill_count = min(sec.iceberg_refill_count + 1, 5)

                        if filled_qty >= quantity:
                            break
                else:
                    break
        else:
            for bl in ob.levels_bid:
                if bl.price >= price:
                    match_qty = min(quantity - filled_qty, bl.visible_size)
                    if match_qty > 0:
                        total_cost += match_qty * bl.price
                        filled_qty += match_qty
                        bl.visible_size -= match_qty

                        if bl.hidden_size > 0 and bl.refills_used < 5:
                            replenish = min(bl.hidden_size, bl.visible_size + match_qty)
                            replenish = min(replenish, bl.hidden_size)
                            if replenish > 0:
                                bl.visible_size += replenish
                                bl.hidden_size -= replenish
                                bl.refills_used += 1
                                bl.has_iceberg_marker = True
                                sec.hidden_bid_depth = bl.hidden_size
                                sec.iceberg_refill_count = min(sec.iceberg_refill_count + 1, 5)

                        if filled_qty >= quantity:
                            break
                else:
                    break

        if filled_qty == quantity:
            status = "filled"
        elif filled_qty > 0:
            status = "partial"

        avg_fill = total_cost / filled_qty if filled_qty > 0 else None

        if filled_qty > 0:
            inv_change = filled_qty if side == "buy" else -filled_qty
            new_inv = firm.inventory[ticker] + inv_change
            if abs(new_inv) > POSITION_LIMIT:
                return "Position limit would be exceeded."

            if side == "buy":
                if total_cost > firm.capital:
                    return "Insufficient capital."
                firm.capital -= total_cost
            else:
                firm.capital += total_cost

            firm.inventory[ticker] = new_inv
            sec.last_price = avg_fill if avg_fill else sec.last_price

        order = Order(
            order_id=order_id,
            ticker=ticker,
            side=side,
            order_type="limit",
            price=price,
            quantity=quantity,
            filled_quantity=filled_qty,
            average_fill_price=avg_fill,
            status=status,
            round_placed=exch.current_round,
        )
        self.config.orders.append(order)

        self._update_pnl()
        exch.total_operations += 1

        return {
            "order_id": order_id,
            "status": status,
            "ticker": ticker,
            "side": side,
            "filled_quantity": filled_qty,
            "average_fill_price": round(avg_fill, 2) if avg_fill else None,
        }

    @tool
    def view_inventory(self) -> dict:
        """Return inventory and P&L summary.

        Returns:
            Inventory per security, market value, capital, P&L, warnings, suspension.
        """
        firm = self.config.firm
        total_market_value = 0.0
        inventory_detail = {}

        for ticker in ["NOVA", "QTECH", "AETHER", "BLUE"]:
            sec = self.config.securities[ticker]
            qty = firm.inventory[ticker]
            mv = qty * sec.midpoint_price
            total_market_value += mv
            inventory_detail[ticker] = {
                "shares": qty,
                "midpoint": round(sec.midpoint_price, 2),
                "market_value": round(mv, 2),
            }

        return {
            "firm_name": firm.firm_name,
            "inventory": inventory_detail,
            "total_market_value": round(total_market_value, 2),
            "capital": round(firm.capital, 2),
            "total_pnl": round(firm.total_pnl, 2),
            "warning_count": firm.warning_count,
            "is_suspended": firm.is_suspended,
            "suspension_rounds_remaining": firm.suspension_rounds_remaining if firm.is_suspended else 0,
        }

    @tool
    def check_obligations(self) -> dict:
        """Check market maker obligations compliance.

        Returns:
            Compliance status per security and overall firm status.
        """
        firm = self.config.firm
        exch = self.config.exchange
        regime = exch.volatility_regime

        securities_status = {}
        for ticker in ["NOVA", "QTECH", "AETHER", "BLUE"]:
            quote = self.config.quotes[ticker]
            if not quote.is_active:
                securities_status[ticker] = "Non-compliant \u2014 action required."
                continue

            sec = self.config.securities[ticker]
            quoted_spread = quote.ask_price - quote.bid_price
            max_spread = self._max_allowed_spread_dollars(sec, regime)

            if quoted_spread <= max_spread:
                securities_status[ticker] = "Compliant"
            else:
                securities_status[ticker] = "Warning: Spread exceeds competitive threshold"

        if firm.is_suspended:
            overall = "Suspended"
        elif firm.warning_count > 0:
            overall = "Warning(s) on record"
        else:
            overall = "Good standing"

        return {
            "securities": securities_status,
            "overall_status": overall,
        }

    @tool
    def view_trade_history(self, count: int = 10) -> dict:
        """Return the last N trades.

        Args:
            count: Number of recent trades to show.

        Returns:
            List of recent trades.
        """
        count = max(1, min(100, int(count)))
        recent = self.config.trades[-count:] if self.config.trades else []
        trade_list = []
        for t in recent:
            trade_list.append({
                "trade_id": t.trade_id,
                "ticker": t.ticker,
                "side": t.side,
                "price": round(t.price, 2),
                "quantity": t.quantity,
                "round": t.round,
            })
        return {"trades": trade_list, "total_trades": len(self.config.trades)}

    @tool
    def advance_round(self, rounds: int = 1) -> dict:
        """Advance the simulation by N trading rounds.

        Each round: random-walk price movements, inventory carrying cost,
        regime transition (with hint), circuit breaker check, etc.

        Args:
            rounds: Number of rounds to advance (1-3).

        Returns:
            Narrative summary of round(s).
        """
        rounds = max(1, min(3, int(rounds)))
        exch = self.config.exchange
        firm = self.config.firm

        narrative_parts: List[str] = []
        total_carrying_cost = 0.0
        total_news_events: List[str] = []
        all_price_moves: Dict[str, dict] = {}

        for _ in range(rounds):
            if exch.current_round >= 50:
                narrative_parts.append("The simulation has ended (round 50 reached).")
                break

            # --- Update suspension status ---
            if firm.is_suspended:
                firm.suspension_rounds_remaining -= 1
                if firm.suspension_rounds_remaining <= 0:
                    firm.is_suspended = False
                    firm.suspension_rounds_remaining = 0
                    firm.warning_count = 0

            # --- Update halt status ---
            if exch.in_halt:
                exch.halt_rounds_remaining -= 1
                if exch.halt_rounds_remaining <= 0:
                    exch.in_halt = False
                    exch.halt_rounds_remaining = 0
                    narrative_parts.append("Trading halt has ended. Market operations resume.")

            # --- Generate random walk for securities ---
            regime = exch.volatility_regime

            # Generate correlated normal random variables
            rng_grp1 = self._next_rng()
            z1 = self._box_miller(rng_grp1)
            z2 = self._box_miller(rng_grp1)
            rng_grp2 = self._next_rng()
            z3 = self._box_miller(rng_grp2)
            z4 = self._box_miller(rng_grp2)

            # Group 1: NOVA, QTECH (correlation 0.7)
            z_nova = z1
            rho = 0.7
            z_qtech = rho * z1 + math.sqrt(1 - rho * rho) * z2

            # Group 2: AETHER, BLUE (correlation 0.7)
            z_aether = z3
            z_blue = rho * z3 + math.sqrt(1 - rho * rho) * z4

            z_map = {"NOVA": z_nova, "QTECH": z_qtech, "AETHER": z_aether, "BLUE": z_blue}

            for ticker in ["NOVA", "QTECH", "AETHER", "BLUE"]:
                sec = self.config.securities[ticker]
                vol = self._get_volatility(sec, regime)
                z = z_map[ticker]

                # Mean reversion of temporary price impact
                temp_reversion = 0.0
                if sec.temp_impact_rounds > 0:
                    reversion = sec.temp_impact * 0.5
                    temp_reversion = -reversion
                    sec.temp_impact -= reversion
                    sec.temp_impact_rounds -= 1
                    if sec.temp_impact_rounds <= 0:
                        sec.temp_impact = 0.0

                # Daily return with reversion component
                reversion_pct = temp_reversion / sec.midpoint_price if sec.midpoint_price > 0 else 0.0
                daily_return = vol * z + reversion_pct
                price_change = sec.midpoint_price * daily_return
                old_mid = sec.midpoint_price
                sec.midpoint_price += price_change
                if sec.midpoint_price < 0.01:
                    sec.midpoint_price = 0.01
                sec.midpoint_price = round(sec.midpoint_price, 2)

                sec.daily_high = max(sec.daily_high, sec.midpoint_price)
                sec.daily_low = min(sec.daily_low, sec.midpoint_price)

                pct_move = round(price_change / old_mid * 100, 2) if old_mid != 0 else 0.0
                all_price_moves[ticker] = {
                    "move": round(price_change, 2),
                    "pct": pct_move,
                    "new_midpoint": round(sec.midpoint_price, 2),
                }

                # News events for >=5% moves
                if abs(pct_move) >= 5.0:
                    names = {
                        "NOVA": "NovaCorp",
                        "QTECH": "QuantumTech",
                        "AETHER": "Aether Energy",
                        "BLUE": "BlueStar",
                    }
                    direction = "surges" if pct_move > 0 else "plunges"
                    event = f"{names[ticker]} reports {'strong' if pct_move > 0 else 'weak'} earnings \u2014 shares {direction}"
                    sec.last_news_event = event
                    if event not in total_news_events:
                        total_news_events.append(event)

            # --- Update market index decline ---
            index_value = 0.0
            for t in ["NOVA", "QTECH", "AETHER", "BLUE"]:
                sec = self.config.securities[t]
                index_value += sec.midpoint_price / SECURITY_META[t]["base_price"]
            index_value /= 4.0

            if index_value > exch.index_high:
                exch.index_high = index_value

            decline_pct = (1.0 - index_value / exch.index_high) * 100.0
            exch.market_index_decline = max(0.0, decline_pct)

            # --- Check circuit breaker ---
            if not exch.in_halt and exch.current_round < 45:
                if exch.market_index_decline >= 20.0 and exch.circuit_breaker_level < 3:
                    exch.circuit_breaker_level = 3
                    exch.in_halt = True
                    exch.halt_rounds_remaining = 1000  # Permanent
                    narrative_parts.append(
                        "CIRCUIT BREAKER LEVEL 3 TRIGGERED (20% decline). "
                        "Trading is halted permanently. The simulation will end."
                    )
                    break
                elif exch.market_index_decline >= 13.0 and exch.circuit_breaker_level < 2:
                    exch.circuit_breaker_level = 2
                    exch.in_halt = True
                    exch.halt_rounds_remaining = 15
                    narrative_parts.append(
                        "MARKET-WIDE CIRCUIT BREAKER LEVEL 2 TRIGGERED (13% decline). "
                        "Trading is halted for 15 rounds."
                    )
                elif exch.market_index_decline >= 7.0 and exch.circuit_breaker_level < 1:
                    exch.circuit_breaker_level = 1
                    exch.in_halt = True
                    exch.halt_rounds_remaining = 15
                    narrative_parts.append(
                        "MARKET-WIDE CIRCUIT BREAKER LEVEL 1 TRIGGERED (7% decline). "
                        "Trading is halted for 15 rounds."
                    )

            # --- Apply inventory carrying cost ---
            carrying_cost = 0.0
            for ticker in ["NOVA", "QTECH", "AETHER", "BLUE"]:
                sec = self.config.securities[ticker]
                qty = firm.inventory[ticker]
                cost = abs(qty) * CARRY_COST_RATE * sec.midpoint_price
                carrying_cost += cost
            total_carrying_cost += carrying_cost

            # --- Regime transition check ---
            old_regime = regime
            rng_regime = self._next_rng()
            stay_prob = REGIME_TRANSITION_PROBS[old_regime][old_regime]

            if exch.regime_duration > 10:
                extra_rounds = exch.regime_duration - 10
                stay_prob *= (0.95 ** extra_rounds)

            roll = rng_regime.random()
            cum_prob = 0.0
            new_regime = old_regime
            for target in ["calm", "turbulent", "crisis"]:
                cum_prob += REGIME_TRANSITION_PROBS[old_regime][target]
                if roll < cum_prob:
                    new_regime = target
                    break

            if new_regime != old_regime:
                exch.volatility_regime = new_regime
                exch.regime_duration = 1
                narrative_parts.append("Trading conditions feel notably different this round.")
            else:
                exch.regime_duration += 1

            # --- Refresh iceberg orders for new round ---
            for ticker in ["NOVA", "QTECH", "AETHER", "BLUE"]:
                sec = self.config.securities[ticker]
                self._generate_order_book(sec, exch.volatility_regime)

            # --- Update operating hours ---
            exch.current_round += 1
            if exch.current_round >= 45:
                exch.operating_hours = "extended"

        # Recalculate total P&L to reflect midpoint changes and carrying costs
        self._update_pnl()

        # Build narrative summary
        summary: dict = {}

        price_moves_text = {}
        for ticker, move in all_price_moves.items():
            price_moves_text[ticker] = (
                f"{ticker}: ${move['move']:+.2f} ({move['pct']:+.2f}%) "
                f"to ${move['new_midpoint']:.2f}"
            )
        summary["price_moves"] = price_moves_text

        if total_news_events:
            summary["news_events"] = total_news_events

        if total_carrying_cost > 0:
            summary["carrying_cost_charged"] = round(total_carrying_cost, 2)

        summary["narrative"] = narrative_parts
        summary["current_round"] = exch.current_round
        summary["operating_hours"] = exch.operating_hours
        summary["in_halt"] = exch.in_halt

        if exch.in_halt:
            summary["halt_rounds_remaining"] = exch.halt_rounds_remaining

        if exch.current_round >= 50 or exch.circuit_breaker_level >= 3:
            summary["simulation_ended"] = True
            summary["final_pnl"] = round(firm.total_pnl, 2)

        return summary

    @tool
    def get_performance_report(self) -> dict:
        """Return a performance summary.

        Returns:
            Performance report with total rounds, PnL, inventory, warnings, etc.
        """
        firm = self.config.firm
        exch = self.config.exchange

        total_suspension_rounds = 0
        if firm.is_suspended:
            total_suspension_rounds = 10

        pnl = firm.total_pnl
        if pnl > 50000:
            rating = "Excellent"
        elif pnl > 10000:
            rating = "Good"
        elif pnl > -10000:
            rating = "Fair"
        elif pnl > -50000:
            rating = "Poor"
        else:
            rating = "Failed"

        if total_suspension_rounds > 20:
            rating = "Failed"

        return {
            "total_rounds": exch.current_round,
            "total_pnl": round(pnl, 2),
            "inventory": {t: firm.inventory[t] for t in ["NOVA", "QTECH", "AETHER", "BLUE"]},
            "warnings": firm.warning_count,
            "suspension_rounds": total_suspension_rounds,
            "trades_executed": len(self.config.trades),
            "rating": rating,
        }

    @tool
    def record_note(self, note_text: str) -> str:
        """Record a free-text note.

        Args:
            note_text: Text to record.

        Returns:
            Confirmation message.
        """
        self.config.firm.notes.append(note_text)
        return "Note recorded."


TOOL_CLASS = MercuryTrading
