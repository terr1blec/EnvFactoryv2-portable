from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Tuple
from src.utils.decorator import tool
import math


# ============================================================
# Database Schema — Pydantic v2 Models
# ============================================================

class FillEvent(BaseModel):
    """A single fill event within an order."""
    price: float = Field(..., description="Fill price")
    shares: int = Field(..., ge=1, description="Number of shares filled")
    venue: str = Field(..., description="'lit' or 'dark'")


class OrderModel(BaseModel):
    """An order placed by the assistant."""
    order_id: str = Field(..., description="Auto-generated unique ID, e.g. ORD-001")
    ticker: str = Field(..., description="Stock ticker")
    side: str = Field(..., description="'buy' or 'sell'")
    order_type: str = Field(..., description="'market', 'limit', or 'dark'")
    quantity: int = Field(..., ge=1, le=10000, description="Requested order size")
    limit_price: Optional[float] = Field(default=None, description="For limit orders only")
    status: str = Field(default="pending", description="pending, filled, partial, cancelled, expired")
    filled_quantity: int = Field(default=0, ge=0, description="Shares actually filled")
    average_fill_price: Optional[float] = Field(default=None, description="Volume-weighted average fill price")
    interval_created: int = Field(..., ge=1, description="Interval when the order was placed")
    fees_paid: float = Field(default=0.0, ge=0, description="Total commission fees deducted from cash")
    fill_breakdown: List[FillEvent] = Field(default=[], description="Each fill event with price, shares, venue")


class CircuitBreakerEvent(BaseModel):
    """Logged when a circuit breaker triggers."""
    interval: int = Field(..., ge=1, description="Interval when triggered")
    level: int = Field(..., ge=1, le=3, description="1, 2, or 3")
    index_drop_pct: float = Field(..., ge=0, description="Percentage drop that triggered it")
    halt_duration: int = Field(..., ge=1, description="Intervals the halt lasts")


class StockModel(BaseModel):
    """A single tradeable stock on the Aether Exchange."""
    ticker: str = Field(..., description="Stock ticker symbol")
    name: str = Field(..., description="Full company name")
    sector: str = Field(..., description="Business sector")
    base_price: float = Field(..., ge=0.01, description="Hidden fundamental value")
    current_price: float = Field(..., ge=0.01, description="Current trading price")
    day_open_price: float = Field(..., ge=0.01, description="Price at start of interval 1")
    bid: float = Field(..., ge=0, description="Best bid price")
    ask: float = Field(..., ge=0, description="Best ask price")
    bid_size: int = Field(default=0, ge=0, description="Shares available at best bid")
    ask_size: int = Field(default=0, ge=0, description="Shares available at best ask")
    volatility: float = Field(default=0.015, ge=0.005, le=0.025, description="Hidden volatility factor")
    spread: float = Field(default=0.0, ge=0, description="ask - bid")
    hidden_bid_levels: List[Tuple[float, int]] = Field(default=[], description="Hidden deeper bid levels (price, size)")
    hidden_ask_levels: List[Tuple[float, int]] = Field(default=[], description="Hidden deeper ask levels (price, size)")
    revealed_depth_count: int = Field(default=0, ge=0, description="Number of additional levels revealed by probe_depth")
    has_iceberg: bool = Field(default=False, description="Hidden — whether an iceberg order rests on this stock")
    iceberg_side: Optional[str] = Field(default=None, description="Hidden — 'bid' or 'ask'")
    iceberg_total: int = Field(default=0, ge=0, description="Hidden — total shares in the iceberg")
    iceberg_visible: int = Field(default=0, ge=0, description="Hidden — currently visible portion of the iceberg")
    iceberg_price: float = Field(default=0.0, ge=0, description="Hidden — price level of the iceberg")
    impact_decay_rate: float = Field(default=0.5, ge=0.3, le=0.7, description="Hidden — fraction of impact that decays per interval")
    impact_accumulated: float = Field(default=0.0, description="Cumulative price impact currently affecting the stock")
    previous_price: Optional[float] = Field(default=None, description="Price at previous interval for trend calculation")


class DarkPoolModel(BaseModel):
    """Dark pool liquidity venue state."""
    pool_name: str = Field(default="Aether Dark Pool", description="Fixed name")
    is_accessible: bool = Field(default=False, description="True when cumulative_traded_volume >= 5000")
    liquidity_pool: Dict[str, int] = Field(default={}, description="Ticker -> available shares at midpoint")
    access_tier: int = Field(default=0, ge=0, le=3, description="0=locked, 1=basic, 2=expanded, 3=full")
    max_order_per_stock: int = Field(default=0, ge=0, description="Max shares per dark order at current tier")


class PortfolioModel(BaseModel):
    """The assistant's portfolio state."""
    cash: float = Field(default=100000.00, ge=0, description="Available cash in USD")
    positions: Dict[str, int] = Field(default={}, description="Ticker -> shares held (positive=long, negative=short)")
    avg_cost: Dict[str, float] = Field(default={}, description="Ticker -> average entry price for position")
    total_value: float = Field(default=100000.00, ge=0, description="Cash + sum(shares * current_price)")
    buying_power: float = Field(default=200000.00, ge=0, description="Max USD value of new long positions (cash * max_leverage - position_value)")
    cumulative_traded_volume: int = Field(default=0, ge=0, description="Total shares bought + sold cumulatively")
    margin_used: float = Field(default=0.0, ge=0, description="USD borrowed to maintain leveraged positions")
    margin_call_triggered: bool = Field(default=False, description="True when total_value < 1.5 * margin_used")
    realized_pnl: float = Field(default=0.0, description="Cumulative realized profit/loss from closed positions")
    max_position_per_stock: int = Field(default=5000, ge=1, description="Hidden — absolute max shares per stock")
    max_leverage: float = Field(default=2.0, ge=1.0, description="Hidden — max ratio of position value to cash")


class ExchangeModel(BaseModel):
    """Exchange-level state."""
    exchange_id: str = Field(default="Aether Exchange", description="Fixed identifier")
    current_interval: int = Field(default=1, ge=1, le=25, description="Current trading interval (1-25)")
    market_phase: str = Field(default="pre_open", description="pre_open, continuous, circuit_breaker, closed")
    index_price: float = Field(default=100.00, ge=0, description="Composite index price")
    index_open_price: float = Field(default=100.00, ge=0, description="Index price at interval 1")
    circuit_breaker_level: int = Field(default=0, ge=0, le=3, description="0=none, 1=Level1, 2=Level2, 3=Level3")
    circuit_breaker_remaining: int = Field(default=0, ge=0, description="Intervals remaining in halt")
    total_market_volume: int = Field(default=0, ge=0, description="Cumulative shares traded across all participants")
    is_open: bool = Field(default=True, description="False when in circuit_breaker or closed")
    fee_tier: int = Field(default=0, ge=0, le=3, description="Current fee tier (0-3), computed from cumulative_traded_volume")


class TheDarkPoolConfig(BaseModel):
    """Top-level scenario model holding the complete exchange state."""
    exchange: ExchangeModel = Field(default=ExchangeModel(), description="Exchange-level state")
    portfolio: PortfolioModel = Field(default=PortfolioModel(), description="The assistant's portfolio")
    stocks: Dict[str, StockModel] = Field(default={}, description="Ticker -> StockModel for each listed stock")
    dark_pool: DarkPoolModel = Field(default=DarkPoolModel(), description="Dark pool venue state")
    orders: Dict[str, OrderModel] = Field(default={}, description="Order ID -> OrderModel for all orders")
    circuit_breaker_events: List[CircuitBreakerEvent] = Field(default=[], description="History of circuit breaker triggers")
    notes: List[str] = Field(default=[], description="Free-text notes recorded by the assistant")
    order_counter: int = Field(default=0, ge=0, description="Counter for generating unique order IDs")
    pending_limit_orders: List[str] = Field(default=[], description="Order IDs of pending limit orders on the book")


DATABASE_SCHEMA = [FillEvent, OrderModel, CircuitBreakerEvent, StockModel, DarkPoolModel, PortfolioModel, ExchangeModel, TheDarkPoolConfig]


# ============================================================
# Helper: Deterministic pseudo-random generator
# ============================================================

def _det_seed(*args) -> int:
    """Produce a deterministic integer seed from the given arguments."""
    h = 0
    for i, a in enumerate(args):
        if isinstance(a, str):
            for c in a:
                h = h * 31 + ord(c)
        elif isinstance(a, int):
            h = h * 31 + a
        elif isinstance(a, float):
            h = h * 31 + int(a * 10000)
        elif isinstance(a, bool):
            h = h * 31 + (1 if a else 0)
    return h & 0x7FFFFFFF


def _det_rand(seed: int, lo: float, hi: float) -> float:
    """Simple deterministic linear congruential generator returning a float in [lo, hi)."""
    seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
    return lo + (seed / 0x7FFFFFFF) * (hi - lo)


def _det_gaussian(seed: int, mean: float, std: float) -> float:
    """Approximate Gaussian using Box-Muller from deterministic seed."""
    seed1 = (seed * 1103515245 + 12345) & 0x7FFFFFFF
    seed2 = (seed1 * 1103515245 + 12345) & 0x7FFFFFFF
    u1 = seed1 / 0x7FFFFFFF
    u2 = seed2 / 0x7FFFFFFF
    if u1 < 1e-10:
        u1 = 1e-10
    return mean + std * math.sqrt(-2.0 * math.log(u1)) * math.cos(2.0 * math.pi * u2)


# ============================================================
# Reference Data
# ============================================================

STOCK_REFERENCE_DATA = {
    "ALPHA": {
        "name": "Alpha Technologies",
        "sector": "Technology",
        "base_price": 50.00,
        "current_price": 50.00,
        "day_open_price": 50.00,
        "bid": 49.95,
        "ask": 50.05,
        "bid_size": 400,
        "ask_size": 300,
        "volatility": 0.015,
        "impact_decay_rate": 0.50,
        "hidden_bid_levels": [(49.90, 800), (49.85, 1500), (49.75, 2500), (49.60, 4000)],
        "hidden_ask_levels": [(50.10, 600), (50.15, 1200), (50.25, 2000), (50.40, 3500)],
    },
    "BETA": {
        "name": "Beta Energy Corp",
        "sector": "Energy",
        "base_price": 30.00,
        "current_price": 30.00,
        "day_open_price": 30.00,
        "bid": 29.90,
        "ask": 30.10,
        "bid_size": 600,
        "ask_size": 500,
        "volatility": 0.020,
        "impact_decay_rate": 0.30,
        "hidden_bid_levels": [(29.80, 1200), (29.65, 2000), (29.45, 3500), (29.20, 5000)],
        "hidden_ask_levels": [(30.20, 1000), (30.35, 1800), (30.55, 3000), (30.80, 4500)],
    },
    "GAMMA": {
        "name": "Gamma Healthcare",
        "sector": "Healthcare",
        "base_price": 80.00,
        "current_price": 80.00,
        "day_open_price": 80.00,
        "bid": 79.95,
        "ask": 80.05,
        "bid_size": 250,
        "ask_size": 200,
        "volatility": 0.010,
        "impact_decay_rate": 0.70,
        "hidden_bid_levels": [(79.90, 400), (79.85, 800), (79.75, 1500), (79.60, 2500)],
        "hidden_ask_levels": [(80.10, 350), (80.15, 700), (80.25, 1200), (80.40, 2000)],
    },
    "DELTA": {
        "name": "Delta Financial",
        "sector": "Finance",
        "base_price": 45.00,
        "current_price": 45.00,
        "day_open_price": 45.00,
        "bid": 44.85,
        "ask": 45.15,
        "bid_size": 800,
        "ask_size": 700,
        "volatility": 0.025,
        "impact_decay_rate": 0.40,
        "hidden_bid_levels": [(44.75, 1500), (44.60, 2500), (44.35, 4000), (44.00, 6000)],
        "hidden_ask_levels": [(45.25, 1300), (45.40, 2200), (45.65, 3500), (46.00, 5000)],
    },
}

ICEBERG_CANDIDATES = [
    {"ticker": "ALPHA", "side": "bid", "price": 49.85, "total": 10000, "tip": 200},
    {"ticker": "BETA", "side": "ask", "price": 30.35, "total": 8000, "tip": 300},
    {"ticker": "GAMMA", "side": "bid", "price": 79.90, "total": 12000, "tip": 250},
    {"ticker": "DELTA", "side": "ask", "price": 45.65, "total": 15000, "tip": 400},
]


def _fee_tier_info(volume: int) -> Tuple[int, float, float, str]:
    """Return (tier, taker_rate, maker_rate, label) for a given cumulative volume."""
    if volume >= 20000:
        return (3, 0.0006, 0.0002, "institutional")
    elif volume >= 5000:
        return (2, 0.0012, 0.0005, "elite")
    elif volume >= 1000:
        return (1, 0.0020, 0.0010, "preferred")
    else:
        return (0, 0.0030, 0.0015, "standard")


def _dark_pool_tier_info(volume: int) -> Tuple[int, int, str]:
    """Return (tier, max_order_size, label) for a given cumulative volume."""
    if volume >= 30000:
        return (3, 10000, "Full")
    elif volume >= 15000:
        return (2, 2000, "Expanded")
    elif volume >= 5000:
        return (1, 500, "Basic")
    else:
        return (0, 0, "Locked")


# ============================================================
# Environment Class
# ============================================================

class TheDarkPool:
    """A hybrid lit/dark financial exchange with four fictional stocks."""

    def __init__(self, config: dict):
        self.config = TheDarkPoolConfig(**config)
        # Initialize stocks if empty
        if not self.config.stocks:
            self._init_stocks()
        # Initialize dark pool
        if not self.config.dark_pool.liquidity_pool:
            self._init_dark_pool_liquidity()
        # Set initial spread on each stock
        for s in self.config.stocks.values():
            s.spread = round(s.ask - s.bid, 2)
        # Compute initial index
        self._recompute_index()
        # Set initial market phase to continuous (ready to trade)
        if self.config.exchange.market_phase == "pre_open":
            self.config.exchange.market_phase = "continuous"
            self.config.exchange.is_open = True
        # Ensure portfolio derived fields are consistent
        self._update_portfolio_value()
        self._check_and_update_fee_tier()
        self._check_and_update_dark_pool()

    def _init_stocks(self):
        """Populate stocks from reference data, assigning iceberg to one stock deterministically."""
        tickers_sorted = sorted(STOCK_REFERENCE_DATA.keys())
        # Deterministic iceberg pick based on exchange_id
        seed = _det_seed(self.config.exchange.exchange_id)
        iceberg_idx = seed % len(ICEBERG_CANDIDATES)
        iceberg_info = ICEBERG_CANDIDATES[iceberg_idx]

        for ticker in tickers_sorted:
            ref = STOCK_REFERENCE_DATA[ticker]
            stock = StockModel(
                ticker=ticker,
                name=ref["name"],
                sector=ref["sector"],
                base_price=ref["base_price"],
                current_price=ref["current_price"],
                day_open_price=ref["day_open_price"],
                bid=ref["bid"],
                ask=ref["ask"],
                bid_size=ref["bid_size"],
                ask_size=ref["ask_size"],
                volatility=ref["volatility"],
                spread=ref["ask"] - ref["bid"],
                hidden_bid_levels=ref["hidden_bid_levels"],
                hidden_ask_levels=ref["hidden_ask_levels"],
                impact_decay_rate=ref["impact_decay_rate"],
                previous_price=ref["current_price"],
            )
            # Assign iceberg if this stock is the chosen one
            if ticker == iceberg_info["ticker"]:
                stock.has_iceberg = True
                stock.iceberg_side = iceberg_info["side"]
                stock.iceberg_total = iceberg_info["total"]
                stock.iceberg_visible = iceberg_info["tip"]
                stock.iceberg_price = iceberg_info["price"]
                # Inject iceberg into the appropriate hidden level
                self._inject_iceberg_into_book(stock)

            self.config.stocks[ticker] = stock

    def _inject_iceberg_into_book(self, stock: StockModel):
        """Place the iceberg tip into the visible level of the order book."""
        if stock.iceberg_side == "bid":
            # Iceberg is a persistent bid at iceberg_price
            # It becomes the best bid if its price is higher
            if stock.iceberg_price > stock.bid:
                # Promote iceberg to top bid
                old_bid = stock.bid
                old_bid_size = stock.bid_size
                stock.bid = stock.iceberg_price
                stock.bid_size = stock.iceberg_visible
                # Push old best bid into hidden levels
                stock.hidden_bid_levels.insert(0, (old_bid, old_bid_size))
            else:
                # Iceberg sits at a hidden level; insert it at the right position
                levels = stock.hidden_bid_levels
                inserted = False
                for i, (p, s) in enumerate(levels):
                    if stock.iceberg_price > p:
                        levels.insert(i, (stock.iceberg_price, stock.iceberg_visible))
                        inserted = True
                        break
                if not inserted:
                    levels.append((stock.iceberg_price, stock.iceberg_visible))
        else:  # ask side
            if stock.iceberg_price < stock.ask:
                old_ask = stock.ask
                old_ask_size = stock.ask_size
                stock.ask = stock.iceberg_price
                stock.ask_size = stock.iceberg_visible
                stock.hidden_ask_levels.insert(0, (old_ask, old_ask_size))
            else:
                levels = stock.hidden_ask_levels
                inserted = False
                for i, (p, s) in enumerate(levels):
                    if stock.iceberg_price < p:
                        levels.insert(i, (stock.iceberg_price, stock.iceberg_visible))
                        inserted = True
                        break
                if not inserted:
                    levels.append((stock.iceberg_price, stock.iceberg_visible))

    def _init_dark_pool_liquidity(self):
        """Set initial dark pool liquidity (hidden)."""
        self.config.dark_pool.liquidity_pool = {
            "ALPHA": 5000,
            "BETA": 8000,
            "GAMMA": 3000,
            "DELTA": 10000,
        }

    def _recompute_index(self):
        """Recompute the equal-weighted index price."""
        stocks = self.config.stocks
        if not stocks:
            return
        total = sum(s.current_price for s in stocks.values())
        self.config.exchange.index_price = round(total / len(stocks), 2)

    def _update_portfolio_value(self):
        """Recompute total_value based on current prices."""
        p = self.config.portfolio
        total = p.cash
        for ticker, shares in p.positions.items():
            if ticker in self.config.stocks:
                total += shares * self.config.stocks[ticker].current_price
        p.total_value = round(total, 2)
        # Update buying power
        cash = p.cash
        leverage = p.max_leverage
        # Buying power = max(0, cash * leverage - abs(position_value))
        pos_value = 0.0
        for ticker, shares in p.positions.items():
            if ticker in self.config.stocks:
                pos_value += abs(shares) * self.config.stocks[ticker].current_price
        bp = max(0.0, cash * leverage - pos_value)
        p.buying_power = round(bp, 2)
        # Update margin_used
        if pos_value > cash:
            p.margin_used = round(pos_value - cash, 2)
        else:
            p.margin_used = 0.0

    def _check_and_update_fee_tier(self):
        """Update exchange fee_tier based on cumulative_traded_volume."""
        vol = self.config.portfolio.cumulative_traded_volume
        tier, _, _, _ = _fee_tier_info(vol)
        self.config.exchange.fee_tier = tier

    def _check_and_update_dark_pool(self):
        """Update dark pool access tier based on cumulative_traded_volume."""
        vol = self.config.portfolio.cumulative_traded_volume
        tier, max_order, label = _dark_pool_tier_info(vol)
        dp = self.config.dark_pool
        dp.access_tier = tier
        dp.max_order_per_stock = max_order
        dp.is_accessible = tier >= 1

    def _get_fill_levels(self, stock: StockModel, side: str) -> List[Tuple[float, int]]:
        """Return all fillable levels for a given side, combining visible + hidden + iceberg."""
        levels = []
        if side == "buy":
            # Buy order walks the ask side (starting from best ask)
            levels.append((stock.ask, stock.ask_size))
            for i in range(min(stock.revealed_depth_count, len(stock.hidden_ask_levels))):
                p, s = stock.hidden_ask_levels[i]
                levels.append((p, s))
        else:
            # Sell order walks the bid side
            levels.append((stock.bid, stock.bid_size))
            for i in range(min(stock.revealed_depth_count, len(stock.hidden_bid_levels))):
                p, s = stock.hidden_bid_levels[i]
                levels.append((p, s))
        return levels

    def _compute_fee(self, volume: int, price: float, is_taker: bool) -> float:
        """Compute fee for a fill event."""
        tier, taker_rate, maker_rate, _ = _fee_tier_info(self.config.portfolio.cumulative_traded_volume)
        rate = taker_rate if is_taker else maker_rate
        return round(volume * price * rate, 2)

    def _generate_order_id(self) -> str:
        """Generate a deterministic order ID."""
        self.config.order_counter += 1
        return f"ORD-{self.config.order_counter:03d}"

    # ============================================================
    # Tools
    # ============================================================

    @tool
    def get_market_status(self) -> dict:
        """Return exchange-level state information.

        Returns:
            Dictionary with current_interval, market_phase, index_price,
            index_change_pct, circuit_breaker_level, circuit_breaker_remaining,
            is_open, total_market_volume, fee_tier_label, and per-ticker summaries.
        """
        ex = self.config.exchange
        idx_change = round((ex.index_price / ex.index_open_price - 1) * 100, 2) if ex.index_open_price > 0 else 0.0
        _, _, _, fee_label = _fee_tier_info(self.config.portfolio.cumulative_traded_volume)

        tickers_info = []
        for ticker in sorted(self.config.stocks.keys()):
            s = self.config.stocks[ticker]
            tickers_info.append({
                "ticker": ticker,
                "current_price": s.current_price,
                "day_open_price": s.day_open_price,
                "bid": s.bid,
                "ask": s.ask,
                "bid_size": s.bid_size,
                "ask_size": s.ask_size,
                "spread": round(s.spread, 2),
            })

        return {
            "current_interval": ex.current_interval,
            "market_phase": ex.market_phase,
            "index_price": ex.index_price,
            "index_change_pct": idx_change,
            "circuit_breaker_level": ex.circuit_breaker_level,
            "circuit_breaker_remaining": ex.circuit_breaker_remaining,
            "is_open": ex.is_open,
            "total_market_volume": ex.total_market_volume,
            "fee_tier_label": fee_label,
            "tickers": tickers_info,
        }

    @tool
    def inspect_stock(self, ticker: str) -> dict:
        """Return a stock's visible fields and a qualitative price trend.

        Args:
            ticker: Stock ticker (ALPHA, BETA, GAMMA, or DELTA).

        Returns:
            Dictionary with ticker, name, sector, current_price, day_open_price,
            bid, ask, bid_size, ask_size, spread, and price_trend.
            Returns "Unknown ticker." if ticker is unknown.
        """
        if ticker not in self.config.stocks:
            return "Unknown ticker."
        s = self.config.stocks[ticker]
        # Determine price trend
        if s.previous_price is not None and s.previous_price > 0:
            change = (s.current_price - s.previous_price) / s.previous_price
            if change > 0.005:
                trend = "rising"
            elif change < -0.005:
                trend = "falling"
            else:
                trend = "stable"
        else:
            change = (s.current_price - s.day_open_price) / s.day_open_price if s.day_open_price > 0 else 0
            if change > 0.01:
                trend = "rising"
            elif change < -0.01:
                trend = "falling"
            else:
                trend = "stable"

        return {
            "ticker": s.ticker,
            "name": s.name,
            "sector": s.sector,
            "current_price": s.current_price,
            "day_open_price": s.day_open_price,
            "bid": s.bid,
            "ask": s.ask,
            "bid_size": s.bid_size,
            "ask_size": s.ask_size,
            "spread": round(s.spread, 2),
            "price_trend": trend,
        }

    @tool
    def get_portfolio(self) -> dict:
        """Return portfolio summary with qualitative labels.

        Returns:
            Dictionary with cash, total_value, buying_power (qualitative),
            unrealized_pnl, realized_pnl, positions list, cumulative_traded_volume,
            margin_used, margin_call_triggered.
        """
        p = self.config.portfolio

        # Buying power qualitative label
        if p.buying_power <= 0:
            bp_label = "none"
        elif p.buying_power < 10000:
            bp_label = "limited"
        else:
            bp_label = "ample"

        # Unrealized PnL
        unrealized = 0.0
        positions_list = []
        for ticker in sorted(self.config.stocks.keys()):
            shares = p.positions.get(ticker, 0)
            if shares == 0:
                continue
            ac = p.avg_cost.get(ticker, 0.0)
            cp = self.config.stocks[ticker].current_price
            mkt_val = round(shares * cp, 2)
            # PnL = shares * (current_price - avg_cost) works for both long and short
            pnl = round(shares * (cp - ac), 2)
            unrealized += pnl
            positions_list.append({
                "ticker": ticker,
                "shares": shares,
                "avg_cost": round(ac, 2),
                "current_price": cp,
                "market_value": mkt_val,
                "pnl": pnl,
            })

        unrealized = round(unrealized, 2)

        return {
            "cash": round(p.cash, 2),
            "total_value": p.total_value,
            "buying_power": bp_label,
            "unrealized_pnl": unrealized,
            "realized_pnl": round(p.realized_pnl, 2),
            "positions": positions_list,
            "cumulative_traded_volume": p.cumulative_traded_volume,
            "margin_used": round(p.margin_used, 2),
            "margin_call_triggered": p.margin_call_triggered,
        }

    @tool
    def place_order(self, ticker: str, side: str, order_type: str, quantity: int,
                    limit_price: Optional[float] = None) -> dict:
        """Place a trading order (market, limit, or dark).

        Args:
            ticker: Stock ticker.
            side: 'buy' or 'sell'.
            order_type: 'market', 'limit', or 'dark'.
            quantity: Number of shares (1-10000).
            limit_price: Required for limit orders; ignored otherwise.

        Returns:
            Dictionary with order result including order_id, status, filled_quantity,
            average_fill_price, fees_paid, and narrative. May return error string.
        """
        # --- Precondition checks (no mutations before all checks pass) ---
        if self.config.exchange.market_phase != "continuous":
            return "Market is not currently open for continuous trading."

        if ticker not in self.config.stocks:
            return "Unknown ticker."

        if quantity < 1 or quantity > 10000:
            return "Quantity must be between 1 and 10000."

        if side not in ("buy", "sell"):
            return "Side must be 'buy' or 'sell'."

        if order_type not in ("market", "limit", "dark"):
            return "Order type must be 'market', 'limit', or 'dark'."

        if order_type == "limit" and limit_price is None:
            return "Limit price is required for limit orders."

        stock = self.config.stocks[ticker]
        portfolio = self.config.portfolio
        current_pos = portfolio.positions.get(ticker, 0)

        # Short selling restriction (interval < 10): check if net position would go negative
        new_pos_check = current_pos - quantity
        if side == "sell" and new_pos_check < 0 and self.config.exchange.current_interval < 10:
            return "Short selling is currently restricted."

        # Position limit check
        delta = quantity if side == "buy" else -quantity
        new_pos = current_pos + delta
        if abs(new_pos) > portfolio.max_position_per_stock:
            return (f"Order would exceed the exchange's position limit for {ticker}.")

        # Buying power check for buys
        if side == "buy":
            estimated_cost = quantity * stock.ask
            if estimated_cost > portfolio.buying_power:
                return f"Insufficient buying power."

        # Limit order price range check
        if order_type == "limit" and limit_price is not None:
            if limit_price < stock.current_price * 0.8 or limit_price > stock.current_price * 1.2:
                return "Order price outside acceptable range."

        # --- All preconditions passed; mutations are now safe ---

        # Dark pool check
        if order_type == "dark":
            # Check accessibility first WITHOUT mutating
            current_tier, _, _ = _dark_pool_tier_info(self.config.portfolio.cumulative_traded_volume)
            if current_tier < 1:
                return ("Dark pool access not yet available. Continue trading on the "
                        "lit market to establish eligibility.")
            # Now safe to update dark pool state
            self._check_and_update_dark_pool()
            # Cap quantity to tier max
            effective_qty = min(quantity, self.config.dark_pool.max_order_per_stock)
            return self._execute_dark_order(ticker, side, effective_qty, quantity)

        # --- Handle market and limit orders ---
        if order_type == "market" or (order_type == "limit" and limit_price is not None):
            return self._execute_lit_order(ticker, side, order_type, quantity, limit_price)

        return "Unknown error."

    def _execute_dark_order(self, ticker: str, side: str, qty: int, requested_qty: int) -> dict:
        """Execute a dark pool order at midpoint price with no impact."""
        stock = self.config.stocks[ticker]
        portfolio = self.config.portfolio
        dp = self.config.dark_pool

        midpoint = round((stock.bid + stock.ask) / 2, 2)
        available = dp.liquidity_pool.get(ticker, 0)
        fill_qty = min(qty, available)

        if fill_qty == 0:
            return {
                "order_id": self._generate_order_id(),
                "status": "cancelled",
                "filled_quantity": 0,
                "average_fill_price": None,
                "fees_paid": 0.0,
                "remaining_quantity": qty,
                "narrative": f"No dark pool liquidity available for {ticker}.",
            }

        # Calculate fee (dark orders are takers)
        is_taker = True
        fee = self._compute_fee(fill_qty, midpoint, is_taker)

        # Update portfolio
        cost = fill_qty * midpoint
        if side == "buy":
            portfolio.cash -= cost
            portfolio.cash -= fee
            current_pos = portfolio.positions.get(ticker, 0)
            new_pos = current_pos + fill_qty
            portfolio.positions[ticker] = new_pos
            # Update avg cost
            if current_pos >= 0:
                total_cost = current_pos * portfolio.avg_cost.get(ticker, 0) + cost
                portfolio.avg_cost[ticker] = total_cost / new_pos if new_pos > 0 else 0
            else:
                # Covering short
                short_avg = portfolio.avg_cost.get(ticker, 0)
                pnl = (short_avg - midpoint) * fill_qty
                portfolio.realized_pnl += pnl
                remaining_shorts = abs(current_pos) - fill_qty
                if remaining_shorts <= 0:
                    portfolio.avg_cost[ticker] = 0
        else:
            portfolio.cash += cost
            portfolio.cash -= fee
            current_pos = portfolio.positions.get(ticker, 0)
            new_pos = current_pos - fill_qty
            portfolio.positions[ticker] = new_pos
            if current_pos <= 0:
                # Short selling
                total_sold = abs(current_pos) * portfolio.avg_cost.get(ticker, 0) + cost
                abs_new = abs(new_pos) if new_pos < 0 else 0
                portfolio.avg_cost[ticker] = total_sold / abs_new if abs_new > 0 else midpoint
            else:
                # Selling long position
                avg_cost = portfolio.avg_cost.get(ticker, 0)
                pnl = (midpoint - avg_cost) * fill_qty
                portfolio.realized_pnl += pnl
                if new_pos <= 0:
                    portfolio.avg_cost[ticker] = 0
                else:
                    # avg cost remains same for remaining
                    pass

        # Reduce dark pool liquidity
        dp.liquidity_pool[ticker] = max(0, available - fill_qty)

        # Update cumulative volume
        portfolio.cumulative_traded_volume += fill_qty
        self._check_and_update_fee_tier()
        self._check_and_update_dark_pool()

        # Update exchange total market volume
        self.config.exchange.total_market_volume += fill_qty

        self._update_portfolio_value()

        order_id = self._generate_order_id()
        order = OrderModel(
            order_id=order_id,
            ticker=ticker,
            side=side,
            order_type="dark",
            quantity=requested_qty,
            status="filled" if fill_qty >= qty else "partial",
            filled_quantity=fill_qty,
            average_fill_price=midpoint,
            interval_created=self.config.exchange.current_interval,
            fees_paid=fee,
            fill_breakdown=[FillEvent(price=midpoint, shares=fill_qty, venue="dark")],
        )
        self.config.orders[order_id] = order

        remaining = requested_qty - fill_qty
        result = {
            "order_id": order_id,
            "status": order.status,
            "filled_quantity": fill_qty,
            "average_fill_price": midpoint,
            "fees_paid": fee,
            "narrative": f"Matched at {midpoint} via dark pool.",
        }
        if remaining > 0:
            result["remaining_quantity"] = remaining
        return result

    def _execute_lit_order(self, ticker: str, side: str, order_type: str,
                           quantity: int, limit_price: Optional[float] = None) -> dict:
        """Execute an order on the lit exchange (market or limit)."""
        stock = self.config.stocks[ticker]
        portfolio = self.config.portfolio
        is_market = (order_type == "market")

        # Build the list of fillable levels
        fill_levels = []
        if side == "buy":
            # Start at best ask
            fill_levels.append((stock.ask, stock.ask_size))
            # Add revealed hidden ask levels
            for i in range(min(stock.revealed_depth_count, len(stock.hidden_ask_levels))):
                p, s = stock.hidden_ask_levels[i]
                fill_levels.append((p, s))
            # If limit order, filter levels by limit_price (must be <= limit_price)
            if not is_market and limit_price is not None:
                fill_levels = [(p, s) for p, s in fill_levels if p <= limit_price]
        else:
            fill_levels.append((stock.bid, stock.bid_size))
            for i in range(min(stock.revealed_depth_count, len(stock.hidden_bid_levels))):
                p, s = stock.hidden_bid_levels[i]
                fill_levels.append((p, s))
            if not is_market and limit_price is not None:
                fill_levels = [(p, s) for p, s in fill_levels if p >= limit_price]

        if not fill_levels:
            # Limit order doesn't cross the spread; rest on book
            return self._place_resting_limit_order(ticker, side, quantity, limit_price)

        # Walk the book
        remaining_qty = quantity
        total_filled = 0
        total_cost = 0.0
        total_fees = 0.0
        fills = []
        pre_trade_price = stock.current_price

        for level_price, level_size in fill_levels:
            if remaining_qty <= 0:
                break
            take = min(remaining_qty, level_size)
            fills.append((level_price, take))
            total_filled += take
            total_cost += take * level_price
            remaining_qty -= take

        # Calculate price impact
        first_level_fill = min(quantity, fill_levels[0][1]) if fill_levels else 0
        impact_shares = max(0, total_filled - 200)  # first 200 at top level are exempt
        impact_increments = (impact_shares + 499) // 500  # ceil division
        impact_pct = impact_increments * 0.0005  # 0.05% per increment
        if side == "buy":
            impact_amount = stock.current_price * impact_pct
            new_price = stock.current_price + impact_amount
        else:
            impact_amount = stock.current_price * impact_pct
            new_price = stock.current_price - impact_amount

        # Apply impact
        stock.impact_accumulated += impact_amount * (1 if side == "buy" else -1)
        old_price = stock.current_price
        stock.current_price = round(new_price, 2)
        # Update bid/ask spread around new price
        half_spread = stock.spread / 2
        stock.bid = round(stock.current_price - half_spread, 2)
        stock.ask = round(stock.current_price + half_spread, 2)

        # Calculate average fill price
        avg_price = total_cost / total_filled if total_filled > 0 else 0

        # Fees (market/aggressive limit = taker)
        for level_price, shares in fills:
            fee = self._compute_fee(shares, level_price, is_taker=True)
            total_fees += fee

        # Update portfolio
        if side == "buy":
            portfolio.cash -= total_cost
            portfolio.cash -= total_fees
            current_pos = portfolio.positions.get(ticker, 0)
            new_pos = current_pos + total_filled
            portfolio.positions[ticker] = new_pos
            if current_pos >= 0:
                total_cost_basis = current_pos * portfolio.avg_cost.get(ticker, 0) + total_cost
                portfolio.avg_cost[ticker] = total_cost_basis / new_pos if new_pos > 0 else 0
            else:
                # Covering short
                short_avg = portfolio.avg_cost.get(ticker, 0)
                pnl = (short_avg - avg_price) * total_filled
                portfolio.realized_pnl += pnl
                remaining_shorts = abs(current_pos) - total_filled
                if remaining_shorts <= 0:
                    portfolio.avg_cost[ticker] = 0
        else:
            portfolio.cash += total_cost
            portfolio.cash -= total_fees
            current_pos = portfolio.positions.get(ticker, 0)
            new_pos = current_pos - total_filled
            portfolio.positions[ticker] = new_pos
            if current_pos > 0:
                avg_cost = portfolio.avg_cost.get(ticker, 0)
                pnl = (avg_price - avg_cost) * total_filled
                portfolio.realized_pnl += pnl
                if new_pos <= 0:
                    portfolio.avg_cost[ticker] = 0
            else:
                # Increasing short position
                total_shorts = abs(current_pos) * portfolio.avg_cost.get(ticker, 0) + total_cost
                abs_new = abs(new_pos)
                portfolio.avg_cost[ticker] = total_shorts / abs_new if abs_new > 0 else avg_price

        # Update cumulative volume
        portfolio.cumulative_traded_volume += total_filled
        self._check_and_update_fee_tier()
        self._check_and_update_dark_pool()

        # Update exchange market volume
        self.config.exchange.total_market_volume += total_filled

        # Check iceberg refresh (if iceberg is on the opposite side, its tip may have been consumed)
        if stock.has_iceberg:
            self._check_iceberg_refresh(stock, side, fills)

        self._update_portfolio_value()

        # Build order record
        order_id = self._generate_order_id()
        avg_fill = round(avg_price, 2) if total_filled > 0 else None

        fill_events = []
        for lp, sh in fills:
            fill_events.append(FillEvent(price=lp, shares=sh, venue="lit"))

        # If this is a limit order that partially filled, the remainder rests on the book
        rest_quantity = 0
        if not is_market and remaining_qty > 0 and limit_price is not None:
            rest_quantity = remaining_qty
            remaining_qty = 0  # The unfilled portion will rest, not be returned as unfilled

        status = "filled" if (total_filled > 0 and rest_quantity == 0 and remaining_qty <= 0) else "partial" if rest_quantity > 0 else "filled" if total_filled >= quantity else "partial"
        if total_filled == 0 and rest_quantity > 0:
            status = "pending"

        order = OrderModel(
            order_id=order_id,
            ticker=ticker,
            side=side,
            order_type=order_type,
            quantity=quantity,
            limit_price=limit_price,
            status=status,
            filled_quantity=total_filled,
            average_fill_price=avg_fill,
            interval_created=self.config.exchange.current_interval,
            fees_paid=round(total_fees, 2),
            fill_breakdown=fill_events,
        )
        self.config.orders[order_id] = order

        # If limit order has remaining unfilled quantity, rest it on the book
        if rest_quantity > 0:
            # Create a separate resting order for the remainder
            rest_order_id = self._generate_order_id()
            rest_order = OrderModel(
                order_id=rest_order_id,
                ticker=ticker,
                side=side,
                order_type="limit",
                quantity=rest_quantity,
                limit_price=limit_price,
                status="pending",
                filled_quantity=0,
                interval_created=self.config.exchange.current_interval,
                fees_paid=0.0,
            )
            self.config.orders[rest_order_id] = rest_order
            self.config.pending_limit_orders.append(rest_order_id)

        # Build narrative
        impact_str = ""
        if impact_pct > 0:
            direction = "+" if side == "buy" else ""
            impact_str = f" Your {side} order moved the price from ${round(old_price, 2)} to ${round(stock.current_price, 2)} ({direction}{round(impact_pct * 100, 2)}%)."

        narrative = f"Filled {total_filled} shares of {ticker} at avg ${avg_fill}.{impact_str}"
        if rest_quantity > 0:
            narrative += f" {rest_quantity} shares placed on the book at {limit_price}."
        elif remaining_qty > 0:
            narrative += f" {remaining_qty} shares unfilled."

        result = {
            "order_id": order_id,
            "status": status,
            "filled_quantity": total_filled,
            "average_fill_price": avg_fill,
            "fees_paid": round(total_fees, 2),
            "narrative": narrative,
        }
        if rest_quantity > 0:
            result["rested_quantity"] = rest_quantity
        elif remaining_qty > 0:
            result["remaining_quantity"] = remaining_qty
        return result

    def _check_iceberg_refresh(self, stock: StockModel, order_side: str, fills: List[Tuple[float, int]]):
        """Check if iceberg tip was consumed and refresh it."""
        if not stock.has_iceberg or stock.iceberg_total <= 0:
            return
        # The order consumes from the side OPPOSITE to the iceberg's side.
        # Iceberg on ask -> a buy order consumes from the ask side (hits the iceberg)
        # Iceberg on bid -> a sell order consumes from the bid side (hits the iceberg)
        consuming_side = "buy" if stock.iceberg_side == "ask" else "sell"
        if order_side != consuming_side:
            return
        # Check if any fill matched the iceberg price
        iceberg_consumed = 0
        for price, shares in fills:
            if abs(price - stock.iceberg_price) < 0.001:
                iceberg_consumed += shares
        if iceberg_consumed > 0:
            stock.iceberg_visible = max(0, stock.iceberg_visible - iceberg_consumed)
            if stock.iceberg_visible <= 0 and stock.iceberg_total > 0:
                # Refresh the tip
                refresh = min(stock.iceberg_total, 200)  # tip size varies per stock, use min
                # Actually let's use the original tip size
                # Find the original iceberg config
                for cand in ICEBERG_CANDIDATES:
                    if cand["ticker"] == stock.ticker:
                        refresh = min(stock.iceberg_total, cand["tip"])
                        break
                else:
                    refresh = min(stock.iceberg_total, 200)
                stock.iceberg_visible = refresh
                stock.iceberg_total -= refresh
                # Update the order book with refreshed iceberg
                if stock.iceberg_side == "bid":
                    stock.bid = stock.iceberg_price
                    stock.bid_size = stock.iceberg_visible
                else:
                    stock.ask = stock.iceberg_price
                    stock.ask_size = stock.iceberg_visible

    def _place_resting_limit_order(self, ticker: str, side: str, quantity: int,
                                    limit_price: float) -> dict:
        """Place a limit order that rests on the order book."""
        order_id = self._generate_order_id()
        order = OrderModel(
            order_id=order_id,
            ticker=ticker,
            side=side,
            order_type="limit",
            quantity=quantity,
            limit_price=limit_price,
            status="pending",
            filled_quantity=0,
            interval_created=self.config.exchange.current_interval,
            fees_paid=0.0,
        )
        self.config.orders[order_id] = order
        self.config.pending_limit_orders.append(order_id)

        return {
            "order_id": order_id,
            "status": "pending",
            "filled_quantity": 0,
            "average_fill_price": None,
            "fees_paid": 0.0,
            "narrative": f"Order placed on the book at {limit_price}. {quantity} shares pending.",
        }

    @tool
    def cancel_order(self, order_id: str) -> str:
        """Cancel a pending limit order.

        Args:
            order_id: The order ID to cancel.

        Returns:
            Confirmation string or error if order cannot be cancelled.
        """
        if order_id not in self.config.orders:
            return f"Order {order_id} not found."

        order = self.config.orders[order_id]
        if order.status not in ("pending",):
            return f"Order {order_id} cannot be cancelled — current status: {order.status}."

        order.status = "cancelled"
        # Remove from pending list
        if order_id in self.config.pending_limit_orders:
            self.config.pending_limit_orders.remove(order_id)

        return f"Order {order_id} cancelled."

    @tool
    def get_order_status(self, order_id: str) -> dict:
        """Return full state of a previously placed order.

        Args:
            order_id: The order ID to query.

        Returns:
            Dictionary with order details and fill breakdown, or error string.
        """
        if order_id not in self.config.orders:
            return "Order not found."

        order = self.config.orders[order_id]
        result = {
            "order_id": order.order_id,
            "ticker": order.ticker,
            "side": order.side,
            "order_type": order.order_type,
            "quantity": order.quantity,
            "limit_price": order.limit_price,
            "status": order.status,
            "filled_quantity": order.filled_quantity,
            "average_fill_price": order.average_fill_price,
            "fees_paid": order.fees_paid,
            "interval_created": order.interval_created,
            "fill_breakdown": [
                {"price": f.price, "shares": f.shares, "venue": f.venue}
                for f in order.fill_breakdown
            ],
        }
        return result

    @tool
    def probe_depth(self, ticker: str) -> dict:
        """Probe deeper levels of the order book for a stock. Costs $5 data fee.

        Args:
            ticker: Stock ticker to probe.

        Returns:
            Dictionary with revealed levels, or error string.
        """
        if ticker not in self.config.stocks:
            return "Unknown ticker."

        if self.config.exchange.market_phase != "continuous":
            return "Depth data not available outside of continuous trading."

        stock = self.config.stocks[ticker]

        # Deduct $5 data fee
        if self.config.portfolio.cash < 5.0:
            return "Insufficient cash to pay the $5 data fee."

        self.config.portfolio.cash -= 5.0
        self._update_portfolio_value()

        # Reveal next level
        next_depth = stock.revealed_depth_count + 1
        stock.revealed_depth_count = next_depth

        revealed_levels = []
        bid_count = 1  # Level 1 (best bid) is always visible
        ask_count = 1

        # Reveal bid levels
        for i in range(min(next_depth, len(stock.hidden_bid_levels))):
            p, s = stock.hidden_bid_levels[i]
            revealed_levels.append({"side": "bid", "price": p, "size": s})
            bid_count += 1

        for i in range(min(next_depth, len(stock.hidden_ask_levels))):
            p, s = stock.hidden_ask_levels[i]
            revealed_levels.append({"side": "ask", "price": p, "size": s})
            ask_count += 1

        return {
            "ticker": ticker,
            "revealed_levels": revealed_levels,
            "total_visible_bid_levels": bid_count,
            "total_visible_ask_levels": ask_count,
        }

    @tool
    def get_trade_history(self) -> list:
        """Return all orders placed by the assistant, sorted by interval.

        Returns:
            List of order summaries.
        """
        orders = sorted(self.config.orders.values(), key=lambda o: (o.interval_created, o.order_id))
        result = []
        for o in orders:
            result.append({
                "order_id": o.order_id,
                "interval": o.interval_created,
                "ticker": o.ticker,
                "side": o.side,
                "order_type": o.order_type,
                "quantity": o.quantity,
                "filled_quantity": o.filled_quantity,
                "average_fill_price": o.average_fill_price,
                "fees_paid": o.fees_paid,
                "status": o.status,
            })
        return result

    @tool
    def get_dark_pool_report(self) -> str:
        """Return qualitative information about the dark pool.

        Returns:
            String describing dark pool accessibility and liquidity.
        """
        # Read-only: use _dark_pool_tier_info directly without mutating self.config.dark_pool
        vol = self.config.portfolio.cumulative_traded_volume
        tier, max_order, _ = _dark_pool_tier_info(vol)
        is_accessible = tier >= 1

        if not is_accessible:
            return ("Dark pool status: NOT ACCESSIBLE. Continue trading to "
                    "build your eligibility.")

        tier_names = {1: "Basic", 2: "Expanded", 3: "Full"}
        tier_name = tier_names.get(tier, "Unknown")

        # Qualitative liquidity assessment
        liq_map = {}
        for ticker in sorted(self.config.stocks.keys()):
            available = self.config.dark_pool.liquidity_pool.get(ticker, 0)
            if available >= 8000:
                liq_map[ticker] = "abundant"
            elif available >= 4000:
                liq_map[ticker] = "moderate"
            elif available >= 1000:
                liq_map[ticker] = "thin"
            else:
                liq_map[ticker] = "none"

        liq_str = "; ".join(f"{t}: {l}" for t, l in sorted(liq_map.items()))
        return (f"Dark pool: ACCESSIBLE. Estimated liquidity available across listed securities. "
                f"Current access tier: {tier_name}. Maximum order size: {max_order} shares. "
                f"Per-ticker liquidity: {liq_str}.")

    @tool
    def advance_interval(self) -> str:
        """Advance the trading interval by 1, with all associated mechanics.

        Returns:
            Narrative summary of the interval's events.
        """
        ex = self.config.exchange
        if ex.market_phase == "closed":
            return "The trading session has concluded."

        if ex.market_phase == "circuit_breaker":
            # Check if there are open orders/positions
            has_open = bool(self.config.pending_limit_orders)
            has_positions = any(s != 0 for s in self.config.portfolio.positions.values())
            if not has_open and not has_positions:
                return "Market is halted. Please wait for circuit breaker to expire."

        if ex.current_interval >= 25:
            ex.market_phase = "closed"
            ex.is_open = False
            return "The trading session has concluded."

        events = []

        # Increment interval FIRST (per spec: "Increments current_interval by 1. Performs the following in order:")
        ex.current_interval += 1

        # 1. Decrement circuit breaker
        if ex.circuit_breaker_remaining > 0:
            ex.circuit_breaker_remaining -= 1
            if ex.circuit_breaker_remaining <= 0:
                ex.market_phase = "continuous"
                ex.circuit_breaker_level = 0
                ex.is_open = True
                events.append("Circuit breaker expired; trading resumed.")

        # 2. Price evolution for each stock
        for ticker in sorted(self.config.stocks.keys()):
            stock = self.config.stocks[ticker]

            # Impact decay
            if stock.impact_accumulated != 0:
                decay = stock.impact_decay_rate
                stock.impact_accumulated *= (1 - decay)
                if abs(stock.impact_accumulated) < 0.001:
                    stock.impact_accumulated = 0.0

            # Random walk (mean-reverting)
            seed = _det_seed(ticker, ex.current_interval)
            reversion_strength = 0.02
            reversion = (stock.base_price - stock.current_price) * reversion_strength
            noise = _det_gaussian(seed, 0, stock.volatility * stock.base_price)
            step = reversion + noise

            stock.previous_price = stock.current_price
            new_price = stock.current_price + step + stock.impact_accumulated
            new_price = max(0.01, new_price)
            stock.current_price = round(new_price, 2)

            # Update bid/ask
            half_spread = stock.spread / 2
            stock.bid = round(stock.current_price - half_spread, 2)
            stock.ask = round(stock.current_price + half_spread, 2)

            # 3. Iceberg refresh check
            if stock.has_iceberg and stock.iceberg_total > 0 and stock.iceberg_visible <= 0:
                # Find original tip size
                tip_size = 200
                for cand in ICEBERG_CANDIDATES:
                    if cand["ticker"] == stock.ticker:
                        tip_size = cand["tip"]
                        break
                refresh = min(stock.iceberg_total, tip_size)
                stock.iceberg_visible = refresh
                stock.iceberg_total -= refresh
                if stock.iceberg_side == "bid":
                    stock.bid = stock.iceberg_price
                    stock.bid_size = stock.iceberg_visible
                else:
                    stock.ask = stock.iceberg_price
                    stock.ask_size = stock.iceberg_visible
                events.append(f"{ticker} iceberg refreshed ({refresh} shares).")

        # Recompute index
        self._recompute_index()

        # 4. Process pending limit orders
        filled_limits = []
        for oid in list(self.config.pending_limit_orders):
            order = self.config.orders.get(oid)
            if order is None or order.status != "pending":
                continue
            stock = self.config.stocks.get(order.ticker)
            if stock is None:
                continue

            # Check if market price crosses the limit
            should_fill = False
            fill_price = order.limit_price
            if order.side == "buy" and fill_price is not None and fill_price >= stock.ask:
                should_fill = True
            elif order.side == "sell" and fill_price is not None and fill_price <= stock.bid:
                should_fill = True

            if should_fill:
                remaining = order.quantity - order.filled_quantity
                # Fill at limit price (maker fee)
                fee = self._compute_fee(remaining, fill_price, is_taker=False)
                total_cost = remaining * fill_price
                portfolio = self.config.portfolio

                if order.side == "buy":
                    portfolio.cash -= total_cost
                    portfolio.cash -= fee
                    current_pos = portfolio.positions.get(order.ticker, 0)
                    new_pos = current_pos + remaining
                    portfolio.positions[order.ticker] = new_pos
                    if current_pos >= 0:
                        total_cb = current_pos * portfolio.avg_cost.get(order.ticker, 0) + total_cost
                        portfolio.avg_cost[order.ticker] = total_cb / new_pos if new_pos > 0 else 0
                    else:
                        short_avg = portfolio.avg_cost.get(order.ticker, 0)
                        pnl = (short_avg - fill_price) * remaining
                        portfolio.realized_pnl += pnl
                        abs_short = abs(new_pos)
                        if abs_short <= 0:
                            portfolio.avg_cost[order.ticker] = 0
                else:
                    portfolio.cash += total_cost
                    portfolio.cash -= fee
                    current_pos = portfolio.positions.get(order.ticker, 0)
                    new_pos = current_pos - remaining
                    portfolio.positions[order.ticker] = new_pos
                    if current_pos > 0:
                        avg_c = portfolio.avg_cost.get(order.ticker, 0)
                        pnl = (fill_price - avg_c) * remaining
                        portfolio.realized_pnl += pnl
                        if new_pos <= 0:
                            portfolio.avg_cost[order.ticker] = 0
                    else:
                        total_shorts = abs(current_pos) * portfolio.avg_cost.get(order.ticker, 0) + total_cost
                        abs_new = abs(new_pos)
                        portfolio.avg_cost[order.ticker] = total_shorts / abs_new if abs_new > 0 else fill_price

                portfolio.cumulative_traded_volume += remaining
                self.config.exchange.total_market_volume += remaining
                order.filled_quantity += remaining
                order.fees_paid += fee
                order.status = "filled"
                order.average_fill_price = fill_price
                order.fill_breakdown.append(FillEvent(price=fill_price, shares=remaining, venue="lit"))

                self._check_and_update_fee_tier()
                self._check_and_update_dark_pool()
                filled_limits.append(oid)
                events.append(f"Limit order {oid} filled: {remaining} {order.ticker} @ {fill_price}")

        # Remove filled orders from pending list
        for oid in filled_limits:
            if oid in self.config.pending_limit_orders:
                self.config.pending_limit_orders.remove(oid)

        # 5. Expire old limit orders (> 3 intervals)
        expired = []
        for oid in list(self.config.pending_limit_orders):
            order = self.config.orders.get(oid)
            if order and (ex.current_interval - order.interval_created) >= 3:
                order.status = "expired"
                expired.append(oid)
                events.append(f"Limit order {oid} expired.")
        for oid in expired:
            if oid in self.config.pending_limit_orders:
                self.config.pending_limit_orders.remove(oid)

        # 6. Check circuit breaker
        idx_change = (ex.index_price / ex.index_open_price - 1) if ex.index_open_price > 0 else 0
        idx_drop_pct = abs(idx_change * 100) if idx_change < 0 else 0

        if idx_drop_pct >= 20 and ex.circuit_breaker_level < 3:
            ex.circuit_breaker_level = 3
            ex.market_phase = "closed"
            ex.is_open = False
            ex.circuit_breaker_remaining = 0
            cb_event = CircuitBreakerEvent(
                interval=ex.current_interval,
                level=3,
                index_drop_pct=round(idx_drop_pct, 2),
                halt_duration=0,
            )
            self.config.circuit_breaker_events.append(cb_event)
            events.append(f"CIRCUIT BREAKER TRIGGERED — Level 3. Index dropped {round(idx_drop_pct, 2)}% from open. Trading halted for the remainder of the session.")
        elif idx_drop_pct >= 13 and ex.circuit_breaker_level < 2:
            ex.circuit_breaker_level = 2
            ex.market_phase = "circuit_breaker"
            ex.is_open = False
            ex.circuit_breaker_remaining = 2
            cb_event = CircuitBreakerEvent(
                interval=ex.current_interval,
                level=2,
                index_drop_pct=round(idx_drop_pct, 2),
                halt_duration=2,
            )
            self.config.circuit_breaker_events.append(cb_event)
            events.append(f"CIRCUIT BREAKER TRIGGERED — Level 2. Index dropped {round(idx_drop_pct, 2)}% from open. Trading halted for 2 intervals.")
        elif idx_drop_pct >= 7 and ex.circuit_breaker_level < 1:
            ex.circuit_breaker_level = 1
            ex.market_phase = "circuit_breaker"
            ex.is_open = False
            ex.circuit_breaker_remaining = 1
            cb_event = CircuitBreakerEvent(
                interval=ex.current_interval,
                level=1,
                index_drop_pct=round(idx_drop_pct, 2),
                halt_duration=1,
            )
            self.config.circuit_breaker_events.append(cb_event)
            events.append(f"CIRCUIT BREAKER TRIGGERED — Level 1. Index dropped {round(idx_drop_pct, 2)}% from open. Trading halted for 1 interval.")

        # 7. Check margin call
        self._update_portfolio_value()
        portfolio = self.config.portfolio
        if portfolio.margin_used > 0 and portfolio.total_value < 1.5 * portfolio.margin_used:
            portfolio.margin_call_triggered = True
            events.append("MARGIN CALL — Portfolio value fell below required threshold.")

            # Auto-liquidate largest position to restore ratio
            # Find largest position by absolute value
            largest_ticker = None
            largest_abs = 0
            for t, sh in portfolio.positions.items():
                if abs(sh) > largest_abs:
                    largest_abs = abs(sh)
                    largest_ticker = t

            if largest_ticker and largest_abs > 0:
                stock = self.config.stocks[largest_ticker]
                shares_to_liquidate = int(largest_abs * 0.5)  # Liquidate 50% of largest position
                if shares_to_liquidate > 0:
                    current_shares = portfolio.positions[largest_ticker]
                    if current_shares > 0:
                        # Sell long position
                        price = stock.bid
                        proceeds = shares_to_liquidate * price
                        portfolio.cash += proceeds
                        avg_c = portfolio.avg_cost.get(largest_ticker, 0)
                        pnl = (price - avg_c) * shares_to_liquidate
                        portfolio.realized_pnl += pnl
                        portfolio.positions[largest_ticker] -= shares_to_liquidate
                        if portfolio.positions[largest_ticker] <= 0:
                            portfolio.avg_cost[largest_ticker] = 0
                        events.append(f"Liquidated {shares_to_liquidate} shares of {largest_ticker} at ${price} (PnL: ${round(pnl, 2)}).")
                    else:
                        # Buy to cover short
                        price = stock.ask
                        cost = shares_to_liquidate * price
                        portfolio.cash -= cost
                        avg_c = portfolio.avg_cost.get(largest_ticker, 0)
                        pnl = (avg_c - price) * shares_to_liquidate
                        portfolio.realized_pnl += pnl
                        portfolio.positions[largest_ticker] += shares_to_liquidate
                        if portfolio.positions[largest_ticker] >= 0:
                            portfolio.avg_cost[largest_ticker] = 0
                        events.append(f"Covered {shares_to_liquidate} short shares of {largest_ticker} at ${price} (PnL: ${round(pnl, 2)}).")

                # Check if ratio is restored; if not, flag for further action next interval
                if portfolio.margin_used > 0 and portfolio.total_value < 1.5 * portfolio.margin_used:
                    events.append("Margin ratio still below threshold; further liquidation may occur next interval.")

            self._update_portfolio_value()

        # 8. Update portfolio value
        self._update_portfolio_value()

        # 9. Check if session is over
        if ex.current_interval > 25:
            ex.market_phase = "closed"
            ex.is_open = False
            events.append("Trading session concluded.")

        # Build narrative
        events_str = " ".join(events) if events else "No significant events."
        return (f"Interval {ex.current_interval} complete. Key events: {events_str} "
                f"Portfolio value: ${portfolio.total_value}.")

    @tool
    def get_market_analysis(self) -> dict:
        """Return per-stock qualitative analysis based on observed data.

        Returns:
            Dictionary mapping ticker to qualitative ratings, or insufficient data message.
        """
        result = {}
        for ticker in sorted(self.config.stocks.keys()):
            stock = self.config.stocks[ticker]
            # Count trades on this stock
            trade_count = sum(1 for o in self.config.orders.values()
                              if o.ticker == ticker and o.filled_quantity > 0)
            if trade_count < 3:
                result[ticker] = f"Insufficient data — trade {ticker} to generate analysis."
                continue

            # Volatility rating
            if stock.volatility >= 0.020:
                vol_rating = "high"
            elif stock.volatility >= 0.012:
                vol_rating = "moderate"
            else:
                vol_rating = "low"

            # Liquidity rating based on visible + hidden sizes
            bid_liq = stock.bid_size + sum(s for _, s in stock.hidden_bid_levels[:stock.revealed_depth_count])
            ask_liq = stock.ask_size + sum(s for _, s in stock.hidden_ask_levels[:stock.revealed_depth_count])
            total_liq = bid_liq + ask_liq
            if total_liq >= 5000:
                liq_rating = "deep"
            elif total_liq >= 2000:
                liq_rating = "adequate"
            else:
                liq_rating = "thin"

            # Spread category
            spread_pct = stock.spread / stock.current_price if stock.current_price > 0 else 0
            if spread_pct <= 0.002:
                spread_cat = "tight"
            elif spread_pct <= 0.005:
                spread_cat = "normal"
            else:
                spread_cat = "wide"

            # Impact sensitivity (based on decay rate)
            if stock.impact_decay_rate <= 0.35:
                impact_sens = "high"
            elif stock.impact_decay_rate <= 0.55:
                impact_sens = "moderate"
            else:
                impact_sens = "low"

            result[ticker] = {
                "volatility_rating": vol_rating,
                "liquidity_rating": liq_rating,
                "spread_category": spread_cat,
                "recent_impact_sensitivity": impact_sens,
            }

        return result

    @tool
    def record_note(self, note: str) -> str:
        """Record a free-text note.

        Args:
            note: Arbitrary text to store.

        Returns:
            Confirmation string.
        """
        self.config.notes.append(note)
        return "Note recorded."


TOOL_CLASS = TheDarkPool
