"""TheOrderFlow — A simulated electronic exchange trading environment.

Hidden market-microstructure mechanics:
- Iceberg orders with hidden reserve replenishment
- Cumulative market impact (sqrt-law) with decay
- Hidden volatility regime switching
- Position-dependent margin escalation
- LULD circuit breaker
"""

from pydantic import BaseModel, Field
from typing import List, Optional
import math
import random

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

ICEBERG_TEMPLATES = [
    {"id": 1, "side": "bid", "price_offset": -0.50, "visible_slice": 200, "total_size": 5000},
    {"id": 2, "side": "bid", "price_offset": -1.00, "visible_slice": 500, "total_size": 10000},
    {"id": 3, "side": "bid", "price_offset": -0.25, "visible_slice": 100, "total_size": 3000},
    {"id": 4, "side": "ask", "price_offset": 0.50, "visible_slice": 300, "total_size": 8000},
    {"id": 5, "side": "ask", "price_offset": 1.00, "visible_slice": 400, "total_size": 12000},
    {"id": 6, "side": "ask", "price_offset": 0.30, "visible_slice": 150, "total_size": 4000},
    {"id": 7, "side": "bid", "price_offset": -0.75, "visible_slice": 250, "total_size": 6000},
    {"id": 8, "side": "ask", "price_offset": 0.80, "visible_slice": 350, "total_size": 9000},
]

REGIME_PARAMS = {
    "calm": {
        "spread_min": 0.10, "spread_max": 0.20,
        "bg_vol_min": 800, "bg_vol_max": 1200,
        "drift_rate": 0.0,
        "narrative_hints": [
            "Trading feels unusually quiet today.",
            "The market is calm and orderly.",
        ],
        "fill_mult_bid": 0.8, "fill_mult_ask": 0.8,
    },
    "volatile": {
        "spread_min": 0.50, "spread_max": 1.50,
        "bg_vol_min": 2000, "bg_vol_max": 3000,
        "drift_rate": 0.0,
        "narrative_hints": [
            "Price swings are wide and unpredictable.",
            "Orders are getting snapped up quickly.",
        ],
        "fill_mult_bid": 1.5, "fill_mult_ask": 1.5,
    },
    "trending_up": {
        "spread_min": 0.20, "spread_max": 0.40,
        "bg_vol_min": 1000, "bg_vol_max": 1500,
        "drift_rate": 0.0011,  # 0.11% per round average
        "narrative_hints": [
            "A strong current seems to be pulling price upward.",
            "Buyers are steadily in control.",
        ],
        "fill_mult_bid": 1.0, "fill_mult_ask": 0.7,
    },
    "trending_down": {
        "spread_min": 0.20, "spread_max": 0.40,
        "bg_vol_min": 1000, "bg_vol_max": 1500,
        "drift_rate": -0.0011,
        "narrative_hints": [
            "The market feels heavy.",
            "Sellers are gradually gaining control.",
        ],
        "fill_mult_bid": 0.7, "fill_mult_ask": 1.0,
    },
}

REGIMES = ["calm", "volatile", "trending_up", "trending_down"]

MARGIN_BASE_RATE = 0.15
MARGIN_INCREMENT = 0.01       # per 500 shares beyond 1000
MARGIN_THRESHOLD_SHARES = 1000
MARGIN_STEP_SHARES = 500

LIQUIDATION_THRESHOLD = 0.90  # 90%
CRITICAL_THRESHOLD = 0.70
WARNING_THRESHOLD = 0.40

LULD_PCT = 0.05               # 5% band from starting price
STARTING_PRICE = 100.00

MAX_ROUNDS = 50


# ---------------------------------------------------------------------------
# Database Schema — Pydantic v2 Models
# ---------------------------------------------------------------------------

class HiddenOrder(BaseModel):
    """An iceberg/hidden resting order tracked internally."""
    price: float = Field(..., description="Price level")
    total_size: int = Field(..., ge=1, description="Total reserve size (shares)")
    remaining_size: int = Field(..., ge=0, description="Shares still in reserve")
    visible_slice_size: int = Field(..., ge=1, description="Size of each visible tip (shares)")
    order_id: str = Field(..., description="Unique identifier for this hidden order")
    template_id: int = Field(..., description="Template ID from ICEBERG_TEMPLATES")
    refresh_count: int = Field(default=0, ge=0, description="Number of times the visible tip has refreshed")


class OrderBookLevel(BaseModel):
    """A single price level in the visible order book."""
    price: float = Field(..., description="Price level")
    visible_size: int = Field(..., ge=0, description="Visible shares at this level")
    order_id: str = Field(default="", description="Aggregate order identifier")


class OpenOrder(BaseModel):
    """A resting order placed by the assistant."""
    order_id: str = Field(..., description="Unique order ID")
    side: str = Field(..., pattern="^(buy|sell)$", description="Order side")
    price: float = Field(..., ge=0, description="Limit price")
    quantity: int = Field(..., ge=0, description="Original quantity")
    filled_quantity: int = Field(default=0, ge=0, description="Quantity already filled")
    type: str = Field(default="limit", pattern="^(limit|market)$", description="Order type")


class TradeRecord(BaseModel):
    """A single fill in the assistant's trade history."""
    round: int = Field(..., ge=1, description="Round number when fill occurred")
    side: str = Field(..., pattern="^(buy|sell)$", description="Side of the trade")
    qty: int = Field(..., description="Shares filled")
    price: float = Field(..., ge=0, description="Fill price")
    order_type: str = Field(..., pattern="^(limit|market)$", description="Order type that generated the fill")
    pnl_contribution: float = Field(..., description="Realized P&L contribution of this fill")


class DetectedIcebergEntry(BaseModel):
    """A detected iceberg recorded by the assistant."""
    price_level: float = Field(..., description="Price level where iceberg was detected")
    side: str = Field(..., pattern="^(bid|ask)$", description="Side of the book")
    estimated_total_size: int = Field(..., ge=1, description="Estimated total reserve size")
    visible_slice: int = Field(..., ge=1, description="Visible tip size")
    discovered_at_round: int = Field(..., ge=1, description="Round when first detected")


class TheOrderFlowConfig(BaseModel):
    """Complete environment state — all fields have defaults for empty-dict init."""

    # ---------- Exchange ----------
    round_number: int = Field(default=1, ge=1, le=MAX_ROUNDS, description="Current round")
    mid_price: float = Field(default=STARTING_PRICE, ge=0.01, description="Reference mid price")
    spread: float = Field(default=0.15, ge=0.01, le=5.0, description="Current bid-ask spread")
    regime: str = Field(default="calm", exclude=True, description="Hidden regime (never returned directly)")
    cumulative_impact: float = Field(default=0.0, ge=0.0, exclude=True, description="Accumulated permanent price impact (dollars)")
    background_volume: int = Field(default=1000, ge=100, le=5000, description="Background shares traded per round")
    start_price: float = Field(default=STARTING_PRICE, description="Starting mid_price for LULD check")
    temporary_impact: float = Field(default=0.0, ge=0.0, description="Additional spread width from temporary impact")
    temporary_impact_remaining: int = Field(default=0, ge=0, description="Rounds of temporary impact remaining")
    last_trade_price: float = Field(default=STARTING_PRICE, description="Price of last trade")

    # ---------- Order Book ----------
    bids: List[OrderBookLevel] = Field(default=[], description="Top 5 bid levels (visible)")
    asks: List[OrderBookLevel] = Field(default=[], description="Top 5 ask levels (visible)")
    hidden_bids: List[HiddenOrder] = Field(default=[], exclude=True, description="Hidden iceberg bid orders (internal)")
    hidden_asks: List[HiddenOrder] = Field(default=[], exclude=True, description="Hidden iceberg ask orders (internal)")

    # ---------- Portfolio ----------
    cash: float = Field(default=50000.0, ge=0.0, description="Cash balance")
    holdings: int = Field(default=0, description="Shares held (positive=long, negative=short)")
    realized_pnl: float = Field(default=0.0, description="Cumulative realized P&L")
    unrealized_pnl: float = Field(default=0.0, description="Unrealized P&L on current holdings")
    margin_used: float = Field(default=0.0, ge=0.0, le=1.0, exclude=True, description="Margin usage (fraction, hidden exact value)")
    margin_status: str = Field(default="safe", description="Qualitative margin band")
    open_orders: List[OpenOrder] = Field(default=[], description="Assistant's resting orders")
    average_entry_price: Optional[float] = Field(default=None, description="Weighted average entry price (null if flat)")

    # ---------- Known Icebergs ----------
    detected_icebergs: List[DetectedIcebergEntry] = Field(default=[], description="Icebergs detected by assistant")

    # ---------- Internal ----------
    trade_history: List[TradeRecord] = Field(default=[], description="Last 20+ trades (fills)")
    notes: List[str] = Field(default=[], description="Assistant's free-text notes")
    order_counter: int = Field(default=0, description="Monotonic counter for order ID generation")
    random_seed: int = Field(default=42, description="Seed for deterministic RNG")
    random_calls: int = Field(default=0, description="RNG call counter for deterministic sequences")
    liquidated: bool = Field(default=False, description="Whether account has been forcibly liquidated")
    halted: bool = Field(default=False, description="Whether exchange is halted this round due to LULD")
    available_template_ids: List[int] = Field(
        default=[1, 2, 3, 4, 5, 6, 7, 8],
        description="Iceberg template IDs not yet used",
    )


DATABASE_SCHEMA = [
    HiddenOrder,
    OrderBookLevel,
    OpenOrder,
    TradeRecord,
    DetectedIcebergEntry,
    TheOrderFlowConfig,
]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class TheOrderFlow:
    """Simulated electronic exchange for a single stock (ACORN).

    The assistant manages a trading account, places orders, and discovers
    hidden market-microstructure mechanics through experimentation.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = TheOrderFlowConfig(**config)

        # If this is a fresh initialization (empty or default config),
        # populate the order book and place icebergs.
        if self.config.round_number == 1 and not self.config.bids:
            self._initialize_book()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _rng(self) -> random.Random:
        """Return a deterministic RNG seeded from the current counter."""
        seed = self.config.random_seed + self.config.random_calls
        self.config.random_calls += 1
        return random.Random(seed)

    def _randint(self, a: int, b: int) -> int:
        """Deterministic randint."""
        return self._rng().randint(a, b)

    def _uniform(self, a: float, b: float) -> float:
        """Deterministic uniform."""
        return self._rng().uniform(a, b)

    def _choice(self, seq: list):
        """Deterministic choice."""
        return self._rng().choice(seq)

    def _sample(self, population: list, k: int):
        """Deterministic sample."""
        return self._rng().sample(population, k)

    def _next_order_id(self, prefix: str = "O") -> str:
        """Generate a unique deterministic order ID."""
        self.config.order_counter += 1
        return f"{prefix}{self.config.order_counter}"

    def _regime_params(self) -> dict:
        """Return parameter dict for the current regime."""
        return REGIME_PARAMS[self.config.regime]

    def _get_margin_rate(self) -> float:
        """Compute the effective margin rate based on position size."""
        abs_holdings = abs(self.config.holdings)
        extra_blocks = max(0, abs_holdings - MARGIN_THRESHOLD_SHARES)
        extra_steps = extra_blocks // MARGIN_STEP_SHARES
        rate = MARGIN_BASE_RATE + extra_steps * MARGIN_INCREMENT
        return min(rate, 1.0)

    def _calc_margin_used(self) -> float:
        """Compute margin_used as a fraction (0–1)."""
        abs_holdings = abs(self.config.holdings)
        if abs_holdings == 0:
            return 0.0
        # Equity = cash + holdings * mid_price (works for both long and short)
        equity = self.config.cash + self.config.holdings * self.config.mid_price
        if equity <= 0:
            return 1.0
        margin_rate = self._get_margin_rate()
        position_value = abs_holdings * self.config.mid_price
        margin_required = position_value * margin_rate
        used = margin_required / equity
        return min(used, 1.0)

    def _update_margin_status(self) -> str:
        """Recalculate margin and update margin_status. Returns new status."""
        self.config.margin_used = self._calc_margin_used()
        used = self.config.margin_used
        if used >= LIQUIDATION_THRESHOLD:
            self.config.margin_status = "liquidated"
        elif used >= CRITICAL_THRESHOLD:
            self.config.margin_status = "critical"
        elif used >= WARNING_THRESHOLD:
            self.config.margin_status = "warning"
        else:
            self.config.margin_status = "safe"
        return self.config.margin_status

    def _assess_market(self) -> str:
        """Qualitative market assessment based on visible depth and spread."""
        total_bid_size = sum(lev.visible_size for lev in self.config.bids)
        total_ask_size = sum(lev.visible_size for lev in self.config.asks)
        total_visible = total_bid_size + total_ask_size
        if self.config.regime == "volatile":
            return "erratic"
        if total_visible < 2000:
            return "thin"
        if total_visible < 5000:
            return "moderate"
        return "deep"

    def _record_trade(self, side: str, qty: int, price: float, order_type: str,
                      pnl_contrib: float) -> None:
        """Append a trade to the history, keeping last 20."""
        record = TradeRecord(
            round=self.config.round_number,
            side=side,
            qty=qty,
            price=price,
            order_type=order_type,
            pnl_contribution=pnl_contrib,
        )
        self.config.trade_history.append(record)
        # Keep only last 20
        if len(self.config.trade_history) > 20:
            self.config.trade_history = self.config.trade_history[-20:]

    def _fill_open_order(self, order: OpenOrder, fill_qty: int, fill_price: float) -> None:
        """Partially or fully fill a resting open order."""
        order.filled_quantity += fill_qty
        # Compute P&L contribution
        pnl_contrib = 0.0
        if order.side == "buy":
            cost = fill_qty * fill_price
            self.config.cash -= cost
            if self.config.holdings >= 0:
                # Increasing long position
                total_qty = self.config.holdings + fill_qty
                total_cost = (self.config.holdings * (self.config.average_entry_price or 0.0)) + cost
                self.config.average_entry_price = total_cost / total_qty if total_qty > 0 else None
            else:
                # Reducing short position (buying to cover)
                pnl_contrib = (self.config.average_entry_price or fill_price) - fill_price
                pnl_contrib *= fill_qty
                self.config.realized_pnl += pnl_contrib
                if abs(self.config.holdings) <= fill_qty:
                    self.config.average_entry_price = None
                # else: average_entry_price stays for remaining short
            self.config.holdings += fill_qty
        else:  # sell
            proceeds = fill_qty * fill_price
            self.config.cash += proceeds
            if self.config.holdings <= 0:
                # Increasing short position
                total_qty = abs(self.config.holdings) + fill_qty
                total_cost = (abs(self.config.holdings) * (self.config.average_entry_price or 0.0)) + (fill_qty * fill_price)
                self.config.average_entry_price = total_cost / total_qty if total_qty > 0 else None
                self.config.holdings -= fill_qty
            else:
                # Reducing long position
                pnl_contrib = fill_price - (self.config.average_entry_price or fill_price)
                pnl_contrib *= fill_qty
                self.config.realized_pnl += pnl_contrib
                self.config.holdings -= fill_qty
                if self.config.holdings == 0:
                    self.config.average_entry_price = None

        # Record the trade
        self._record_trade(order.side, fill_qty, fill_price, order.type, pnl_contrib)
        self._update_margin_status()

    def _find_iceberg_at_level(self, price: float, side: str) -> Optional[HiddenOrder]:
        """Find an active hidden order at the given price and side."""
        pool = self.config.hidden_bids if side == "bid" else self.config.hidden_asks
        for ho in pool:
            if abs(ho.price - price) < 0.001 and ho.remaining_size > 0:
                return ho
        return None

    def _replenish_iceberg_slice(self, ho: HiddenOrder) -> bool:
        """Replenish the visible slice of an iceberg. Returns True if replenished."""
        if ho.remaining_size <= 0:
            return False
        slice_take = min(ho.visible_slice_size, ho.remaining_size)
        ho.remaining_size -= slice_take
        ho.refresh_count += 1
        return True

    # ------------------------------------------------------------------
    # Order Book Construction
    # ------------------------------------------------------------------

    def _initialize_book(self) -> None:
        """Build the initial order book and place icebergs."""
        rng = self._rng()
        mid = self.config.mid_price

        # Pick 2–4 iceberg templates
        n_icebergs = rng.randint(2, 4)
        chosen_ids = rng.sample(self.config.available_template_ids, n_icebergs)
        for tid in chosen_ids:
            self.config.available_template_ids.remove(tid)

        # Build hidden orders from templates
        for tid in chosen_ids:
            tmpl = next(t for t in ICEBERG_TEMPLATES if t["id"] == tid)
            price = mid + tmpl["price_offset"]
            ho = HiddenOrder(
                price=round(price, 2),
                total_size=tmpl["total_size"],
                remaining_size=tmpl["total_size"] - tmpl["visible_slice"],
                visible_slice_size=tmpl["visible_slice"],
                order_id=self._next_order_id("H"),
                template_id=tid,
                refresh_count=0,
            )
            if tmpl["side"] == "bid":
                self.config.hidden_bids.append(ho)
            else:
                self.config.hidden_asks.append(ho)

        # Build visible book levels
        self._rebuild_visible_book()

        # Set background volume based on regime
        rp = self._regime_params()
        self.config.background_volume = rng.randint(rp["bg_vol_min"], rp["bg_vol_max"])

        # Set initial spread
        self.config.spread = round(rng.uniform(rp["spread_min"], rp["spread_max"]), 2)

    def _rebuild_visible_book(self) -> None:
        """Rebuild the visible top-5 levels from hidden orders and synthetic levels."""
        mid = self.config.mid_price
        rng = self._rng()

        # Build bid levels from hidden_bids + synthetic levels
        bid_levels = {}
        for ho in self.config.hidden_bids:
            if ho.remaining_size > 0 or ho.visible_slice_size > 0:
                vis = ho.visible_slice_size
                if vis > 0:
                    bid_levels[ho.price] = bid_levels.get(ho.price, 0) + vis

        # Add synthetic bid levels (non-iceberg) to fill out the book
        bid_prices = sorted(bid_levels.keys(), reverse=True)
        # Generate additional levels below existing ones
        if not bid_prices:
            # No iceberg bids; generate levels
            for i in range(5):
                p = mid - 0.10 - i * 0.10
                sz = rng.randint(200, 1500)
                bid_levels[round(p, 2)] = sz
        else:
            # Ensure we have at least 5 levels
            lowest = min(bid_prices)
            additional = 5 - len(bid_levels)
            if additional > 0:
                for i in range(additional):
                    p = lowest - 0.10 * (i + 1)
                    sz = rng.randint(200, 1500)
                    bid_levels[round(p, 2)] = sz

        # Build ask levels
        ask_levels = {}
        for ho in self.config.hidden_asks:
            if ho.remaining_size > 0 or ho.visible_slice_size > 0:
                vis = ho.visible_slice_size
                if vis > 0:
                    ask_levels[ho.price] = ask_levels.get(ho.price, 0) + vis

        ask_prices = sorted(ask_levels.keys())
        if not ask_prices:
            for i in range(5):
                p = mid + 0.10 + i * 0.10
                sz = rng.randint(200, 1500)
                ask_levels[round(p, 2)] = sz
        else:
            highest = max(ask_prices)
            additional = 5 - len(ask_levels)
            if additional > 0:
                for i in range(additional):
                    p = highest + 0.10 * (i + 1)
                    sz = rng.randint(200, 1500)
                    ask_levels[round(p, 2)] = sz

        # Sort and take top 5
        sorted_bids = sorted(bid_levels.items(), key=lambda x: -x[0])[:5]
        sorted_asks = sorted(ask_levels.items(), key=lambda x: x[0])[:5]

        self.config.bids = [
            OrderBookLevel(price=p, visible_size=s, order_id=self._next_order_id("LV"))
            for p, s in sorted_bids
        ]
        self.config.asks = [
            OrderBookLevel(price=p, visible_size=s, order_id=self._next_order_id("LV"))
            for p, s in sorted_asks
        ]

    def _get_best_bid(self) -> float:
        """Return the best bid price, or mid - spread/2 if no bids."""
        if self.config.bids:
            return self.config.bids[0].price
        return self.config.mid_price - self.config.spread / 2

    def _get_best_ask(self) -> float:
        """Return the best ask price, or mid + spread/2 if no asks."""
        if self.config.asks:
            return self.config.asks[0].price
        return self.config.mid_price + self.config.spread / 2

    def _check_luld(self) -> bool:
        """Check if LULD band is breached. Returns True if halted this round."""
        price_move = abs(self.config.mid_price - self.config.start_price)
        if price_move >= LULD_PCT * self.config.start_price:
            self.config.halted = True
            return True
        return False

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def view_order_book(self) -> dict:
        """Return the visible order book with top 5 bid and ask levels.

        Returns:
            Dictionary with mid_price, spread, bids (list of {price, visible_size}),
            asks (list of {price, visible_size}), market_assessment, last_trade_price.
        """
        bids_out = [
            {"price": lev.price, "visible_size": lev.visible_size}
            for lev in self.config.bids
        ]
        asks_out = [
            {"price": lev.price, "visible_size": lev.visible_size}
            for lev in self.config.asks
        ]
        return {
            "mid_price": self.config.mid_price,
            "spread": self.config.spread,
            "bids": bids_out,
            "asks": asks_out,
            "market_assessment": self._assess_market(),
            "last_trade_price": self.config.last_trade_price,
        }

    @tool
    def submit_limit_order(self, side: str, price: float, quantity: int) -> dict:
        """Place a limit order on the given side at the given price and quantity.

        If the price crosses the best opposite quote, the order executes immediately
        as a marketable limit order, consuming available liquidity (visible + iceberg).

        Args:
            side: 'buy' or 'sell'.
            price: Limit price in USD (must be positive).
            quantity: Number of shares (must be positive).

        Returns:
            Confirmation dict with order_id, side, price, quantity, immediate_fill.
            On error, returns a string error message.
        """
        # Validation
        if self.config.liquidated:
            return "Your account has been liquidated. No further trading is possible."
        if self.config.halted:
            return "Market is halted."
        if price <= 0:
            return "Price must be positive."
        if quantity <= 0:
            return "Quantity must be positive."

        if side == "buy":
            cost = price * quantity
            if cost > self.config.cash:
                return "Insufficient buying power."
        else:  # sell
            if quantity > self.config.holdings:
                return "Insufficient shares to sell."

        order_id = self._next_order_id("L")
        order = OpenOrder(
            order_id=order_id,
            side=side,
            price=price,
            quantity=quantity,
            type="limit",
        )

        # Check for immediate fill (marketable limit order)
        immediate_fill = None
        if side == "buy" and self.config.asks:
            best_ask = self.config.asks[0].price
            if price >= best_ask:
                immediate_fill = self._execute_marketable_buy(order, price)
        elif side == "sell" and self.config.bids:
            best_bid = self.config.bids[0].price
            if price <= best_bid:
                immediate_fill = self._execute_marketable_sell(order, price)

        if immediate_fill is not None and order.filled_quantity >= order.quantity:
            # Fully filled; don't add to open orders
            return {
                "order_id": order_id,
                "side": side,
                "price": price,
                "quantity": quantity,
                "immediate_fill": immediate_fill,
            }

        # Add remaining to open orders
        remaining = order.quantity - order.filled_quantity
        if remaining > 0:
            # Create a new order for the unfilled portion
            rest_order = OpenOrder(
                order_id=order_id,
                side=side,
                price=price,
                quantity=remaining,
                type="limit",
            )
            self.config.open_orders.append(rest_order)

        return {
            "order_id": order_id,
            "side": side,
            "price": price,
            "quantity": quantity,
            "immediate_fill": immediate_fill,
        }

    def _execute_marketable_buy(self, order: OpenOrder, max_price: float) -> dict:
        """Execute a marketable buy order, walking the ask book."""
        total_filled = 0
        total_cost = 0.0
        fill_details = []
        remaining = order.quantity - order.filled_quantity

        # Walk asks (visible levels)
        asks_to_remove = []
        for i, ask_lev in enumerate(self.config.asks):
            if remaining <= 0:
                break
            if ask_lev.price > max_price:
                break

            # Check for iceberg at this level
            iceberg = self._find_iceberg_at_level(ask_lev.price, "ask")
            available = ask_lev.visible_size

            if iceberg and iceberg.remaining_size > 0:
                # Include hidden reserve
                available += iceberg.remaining_size

            fill_qty = min(remaining, available)
            if fill_qty <= 0:
                continue

            fill_price = ask_lev.price
            total_filled += fill_qty
            total_cost += fill_qty * fill_price
            remaining -= fill_qty

            # Reduce visible size
            vis_consume = min(fill_qty, ask_lev.visible_size)
            ask_lev.visible_size -= vis_consume

            # Consume iceberg reserve (if fill exceeded visible size)
            iced_qty = fill_qty - vis_consume
            if iceberg and iced_qty > 0 and iceberg.remaining_size > 0:
                consume = min(iced_qty, iceberg.remaining_size)
                iceberg.remaining_size -= consume

            fill_details.append({"price": fill_price, "qty": fill_qty})

            # Check if level is depleted
            if ask_lev.visible_size <= 0:
                asks_to_remove.append(i)

            # Replenish iceberg if visible depleted and reserve remains
            if iceberg and ask_lev.visible_size <= 0 and iceberg.remaining_size > 0:
                replenish = min(iceberg.visible_slice_size, iceberg.remaining_size)
                if replenish > 0:
                    ask_lev.visible_size = replenish
                    iceberg.remaining_size -= replenish
                    iceberg.refresh_count += 1

        # Remove depleted levels
        for idx in reversed(asks_to_remove):
            if idx < len(self.config.asks):
                self.config.asks.pop(idx)

        if total_filled > 0:
            avg_price = total_cost / total_filled
            self.config.last_trade_price = avg_price

            # Update holdings and cash BEFORE computing average entry price
            old_holdings = self.config.holdings
            self.config.holdings += total_filled
            self.config.cash -= total_cost

            # Update average entry price
            if old_holdings >= 0:
                # Going long or increasing long position
                if self.config.average_entry_price is None:
                    self.config.average_entry_price = avg_price
                else:
                    total_qty = self.config.holdings
                    total_cost_basis = (old_holdings * self.config.average_entry_price) + total_cost
                    self.config.average_entry_price = total_cost_basis / total_qty if total_qty > 0 else None
            else:
                # Reducing short position
                short_size = abs(old_holdings)
                covered = min(total_filled, short_size)
                if covered > 0:
                    pnl = ((self.config.average_entry_price or avg_price) - avg_price) * covered
                    self.config.realized_pnl += pnl
                if self.config.holdings >= 0:
                    self.config.average_entry_price = None
                # If we went past flat to long, the extra is a new long position
                extra_long = self.config.holdings if self.config.holdings > 0 else 0
                if extra_long > 0:
                    # The covered part had avg_entry_price, the extra is at avg_price
                    self.config.average_entry_price = avg_price

            # Record fills with per-fill P&L contribution
            # (P&L realized only when reducing a short position)
            running_covered = 0
            total_covered = max(0, min(total_filled, abs(old_holdings)) if old_holdings < 0 else 0)
            for det in fill_details:
                pnl_contrib = 0.0
                if total_covered > 0 and running_covered < total_covered:
                    # This fill partially covers the short
                    cover_qty = min(det["qty"], total_covered - running_covered)
                    pnl_contrib = ((self.config.average_entry_price or det["price"]) - det["price"]) * cover_qty
                    running_covered += cover_qty
                self._record_trade("buy", det["qty"], det["price"], "limit", pnl_contrib)
                order.filled_quantity += det["qty"]

            self._update_margin_status()
            self._rebuild_visible_book()

        return {
            "filled_qty": total_filled,
            "average_price": round(total_cost / total_filled, 2) if total_filled > 0 else 0,
            "total_cost": round(total_cost, 2),
        }

    def _execute_marketable_sell(self, order: OpenOrder, min_price: float) -> dict:
        """Execute a marketable sell order, walking the bid book."""
        total_filled = 0
        total_proceeds = 0.0
        fill_details = []
        remaining = order.quantity - order.filled_quantity

        bids_to_remove = []
        for i, bid_lev in enumerate(self.config.bids):
            if remaining <= 0:
                break
            if bid_lev.price < min_price:
                break

            iceberg = self._find_iceberg_at_level(bid_lev.price, "bid")
            available = bid_lev.visible_size
            if iceberg and iceberg.remaining_size > 0:
                available += iceberg.remaining_size

            fill_qty = min(remaining, available)
            if fill_qty <= 0:
                continue

            fill_price = bid_lev.price
            total_filled += fill_qty
            total_proceeds += fill_qty * fill_price
            remaining -= fill_qty

            vis_consume = min(fill_qty, bid_lev.visible_size)
            bid_lev.visible_size -= vis_consume

            iced_qty = fill_qty - vis_consume
            if iceberg and iced_qty > 0 and iceberg.remaining_size > 0:
                consume = min(iced_qty, iceberg.remaining_size)
                iceberg.remaining_size -= consume

            fill_details.append({"price": fill_price, "qty": fill_qty})

            if bid_lev.visible_size <= 0:
                bids_to_remove.append(i)

            if iceberg and bid_lev.visible_size <= 0 and iceberg.remaining_size > 0:
                replenish = min(iceberg.visible_slice_size, iceberg.remaining_size)
                if replenish > 0:
                    bid_lev.visible_size = replenish
                    iceberg.remaining_size -= replenish
                    iceberg.refresh_count += 1

        for idx in reversed(bids_to_remove):
            if idx < len(self.config.bids):
                self.config.bids.pop(idx)

        if total_filled > 0:
            avg_price = total_proceeds / total_filled
            self.config.last_trade_price = avg_price

            # Update holdings and cash
            old_holdings = self.config.holdings
            self.config.holdings -= total_filled
            self.config.cash += total_proceeds

            # Update average entry price and realized P&L
            if old_holdings <= 0:
                # Going short or increasing short position
                short_size = abs(old_holdings)
                if self.config.average_entry_price is None:
                    self.config.average_entry_price = avg_price
                else:
                    total_qty = short_size + total_filled
                    total_cost_basis = (short_size * self.config.average_entry_price) + (total_filled * avg_price)
                    self.config.average_entry_price = total_cost_basis / total_qty if total_qty > 0 else None
            else:
                # Reducing long position
                sold = min(total_filled, old_holdings)
                if sold > 0:
                    pnl = (avg_price - (self.config.average_entry_price or avg_price)) * sold
                    self.config.realized_pnl += pnl
                if self.config.holdings <= 0:
                    self.config.average_entry_price = None
                # If we went past flat to short
                extra_short = abs(self.config.holdings) if self.config.holdings < 0 else 0
                if extra_short > 0:
                    self.config.average_entry_price = avg_price

            # Record fills with per-fill P&L contribution
            # (P&L realized only when reducing a long position)
            running_sold = 0
            total_sold = max(0, min(total_filled, old_holdings) if old_holdings > 0 else 0)
            for det in fill_details:
                pnl_contrib = 0.0
                if total_sold > 0 and running_sold < total_sold:
                    sell_qty = min(det["qty"], total_sold - running_sold)
                    pnl_contrib = (det["price"] - (self.config.average_entry_price or det["price"])) * sell_qty
                    running_sold += sell_qty
                self._record_trade("sell", det["qty"], det["price"], "limit", pnl_contrib)
                order.filled_quantity += det["qty"]

            self._update_margin_status()
            self._rebuild_visible_book()

        return {
            "filled_qty": total_filled,
            "average_price": round(total_proceeds / total_filled, 2) if total_filled > 0 else 0,
            "total_proceeds": round(total_proceeds, 2),
        }

    @tool
    def submit_market_order(self, side: str, quantity: int) -> dict:
        """Execute a market order immediately against resting orders.

        Walks the book on the opposite side to fill the requested quantity.
        Applies temporary spread widening and permanent mid_price movement
        (sqrt-law market impact).

        Args:
            side: 'buy' or 'sell'.
            quantity: Number of shares (must be positive).

        Returns:
            Dict with order_id, side, quantity_filled, average_price,
            total_cost_or_proceeds, slippage_bps, impact_description.
            On error, returns a string error message.
        """
        if self.config.liquidated:
            return "Your account has been liquidated. No further trading is possible."
        if self.config.halted:
            return "Market is halted."
        if quantity <= 0:
            return "Quantity must be positive."

        # Check buying power / shares
        if side == "buy":
            # Estimate cost using best ask
            if not self.config.asks:
                return "No asks in the book to buy from."
            est_price = self.config.asks[0].price
            est_cost = est_price * quantity
            if est_cost > self.config.cash:
                return "Insufficient buying power."
        else:
            if quantity > self.config.holdings:
                return "Insufficient shares to sell."

        order_id = self._next_order_id("M")
        order = OpenOrder(
            order_id=order_id,
            side=side,
            price=0.0,
            quantity=quantity,
            type="market",
        )

        rng = self._rng()

        if side == "buy":
            result = self._execute_marketable_buy(order, float("inf"))
        else:
            result = self._execute_marketable_sell(order, 0.0)

        filled_qty = result.get("filled_qty", 0)
        if filled_qty == 0:
            return {
                "order_id": order_id,
                "side": side,
                "quantity_filled": 0,
                "average_price": 0,
                "total_cost_or_proceeds": 0,
                "slippage_bps": 0,
                "impact_description": "No liquidity available.",
            }

        avg_price = result.get("average_price", 0)
        total_val = result.get("total_cost", result.get("total_proceeds", 0))

        # Market impact calculation (sqrt-law)
        bg_vol = max(self.config.background_volume, 1)
        impact_bps = math.sqrt(quantity / bg_vol) * 0.005
        impact_amount = impact_bps * self.config.mid_price

        # Permanent impact: move mid_price
        if side == "buy":
            self.config.mid_price += impact_amount
        else:
            self.config.mid_price -= impact_amount
        self.config.mid_price = round(self.config.mid_price, 2)
        self.config.cumulative_impact += impact_amount

        # Temporary impact: widen spread
        temp_impact = impact_amount * 0.5
        self.config.temporary_impact += temp_impact
        self.config.temporary_impact_remaining = 2  # lasts 2 rounds
        self.config.spread = round(self.config.spread + temp_impact, 2)

        # Slippage in bps
        if side == "buy":
            slippage_bps = round((avg_price - self._get_best_bid()) / self._get_best_bid() * 10000, 2) if self._get_best_bid() > 0 else 0
        else:
            slippage_bps = round((self._get_best_ask() - avg_price) / self._get_best_ask() * 10000, 2) if self._get_best_ask() > 0 else 0

        # Qualitative impact description
        impact_ratio = impact_amount / max(self.config.mid_price, 0.01)
        if impact_ratio < 0.001:
            impact_desc = "Minimal"
        elif impact_ratio < 0.003:
            impact_desc = "Moderate"
        elif impact_ratio < 0.005:
            impact_desc = "Significant"
        else:
            impact_desc = "Extreme"

        self._update_margin_status()
        self._rebuild_visible_book()

        return {
            "order_id": order_id,
            "side": side,
            "quantity_filled": filled_qty,
            "average_price": round(avg_price, 2),
            "total_cost_or_proceeds": round(total_val, 2),
            "slippage_bps": slippage_bps,
            "impact_description": impact_desc,
        }

    @tool
    def cancel_order(self, order_id: str) -> str:
        """Cancel a resting limit order by order_id.

        Args:
            order_id: The order ID to cancel.

        Returns:
            Success or not-found message.
        """
        for i, o in enumerate(self.config.open_orders):
            if o.order_id == order_id:
                self.config.open_orders.pop(i)
                return f"Order {order_id} cancelled."
        return f"Order {order_id} not found."

    @tool
    def get_portfolio(self) -> dict:
        """Return the assistant's current portfolio state.

        Returns:
            Dict with cash, holdings, realized_pnl, unrealized_pnl,
            margin_status, open_orders_count, average_entry_price.
        """
        # Update unrealized P&L
        if self.config.holdings != 0 and self.config.average_entry_price is not None:
            self.config.unrealized_pnl = round(
                self.config.holdings * (self.config.mid_price - self.config.average_entry_price), 2
            )
        else:
            self.config.unrealized_pnl = 0.0

        return {
            "cash": round(self.config.cash, 2),
            "holdings": self.config.holdings,
            "realized_pnl": round(self.config.realized_pnl, 2),
            "unrealized_pnl": round(self.config.unrealized_pnl, 2),
            "margin_status": self.config.margin_status,
            "open_orders_count": len(self.config.open_orders),
            "average_entry_price": self.config.average_entry_price,
        }

    @tool
    def advance_round(self) -> str:
        """Advance the simulation by one round.

        Processes background order flow, updates mid_price (regime drift,
        impact decay), recalculates margin, checks LULD, and may trigger
        forced liquidation.

        Returns:
            Narrative summary string of events during the round.
        """
        if self.config.liquidated:
            return "Your account has been liquidated. No further trading is possible."

        # Check for LULD halt
        if self.config.halted:
            self.config.halted = False  # Reset halt after one round
            return "Trading halted due to excessive price movement."

        self.config.round_number += 1
        if self.config.round_number > MAX_ROUNDS:
            self.config.round_number = MAX_ROUNDS
            return "Maximum rounds reached."

        rng = self._rng()
        rp = self._regime_params()
        narrative_parts = []

        # 1. Process background order flow (fill assistant's resting orders)
        fill_events = []
        orders_to_remove = []
        for i, o in enumerate(self.config.open_orders):
            if o.filled_quantity >= o.quantity:
                orders_to_remove.append(i)
                continue

            remaining = o.quantity - o.filled_quantity

            # Find matching side in the book
            if o.side == "buy":
                matching_levels = [a for a in self.config.asks if a.price <= o.price]
            else:
                matching_levels = [b for b in self.config.bids if b.price >= o.price]

            for level in matching_levels:
                if remaining <= 0:
                    break

                # Fill probability: visible / bg_vol * regime_multiplier (capped at 1.0)
                fill_prob = min(1.0, level.visible_size / max(self.config.background_volume, 1) * rp[f"fill_mult_{'bid' if o.side == 'sell' else 'ask'}"])

                if rng.random() < fill_prob:
                    # Determine fill quantity (random portion of remaining or level size)
                    fill_qty = min(remaining, level.visible_size)
                    if fill_qty > 0:
                        # Check for iceberg replenishment
                        iceberg_side = "ask" if o.side == "buy" else "bid"
                        iceberg = self._find_iceberg_at_level(level.price, iceberg_side)

                        if iceberg and iceberg.remaining_size > 0:
                            # More available from iceberg
                            extra = min(remaining - fill_qty, iceberg.remaining_size)
                            fill_qty += extra
                            iceberg.remaining_size -= extra

                        fill_price = level.price
                        self._fill_open_order(o, fill_qty, fill_price)
                        fill_events.append(f"Order {o.order_id} filled {fill_qty} @ ${fill_price:.2f}")
                        remaining -= fill_qty

                        # Replenish iceberg if visible depleted
                        if iceberg and level.visible_size <= fill_qty and iceberg.remaining_size > 0:
                            replenish = min(iceberg.visible_slice_size, iceberg.remaining_size)
                            if replenish > 0:
                                level.visible_size = replenish
                                iceberg.remaining_size -= replenish
                                iceberg.refresh_count += 1

            if o.filled_quantity >= o.quantity:
                orders_to_remove.append(i)

        # Remove fully filled orders (in reverse)
        for idx in sorted(orders_to_remove, reverse=True):
            if idx < len(self.config.open_orders):
                self.config.open_orders.pop(idx)

        if fill_events:
            narrative_parts.append("Background fills: " + "; ".join(fill_events) + ".")

        # 2. Regime drift
        drift = rp["drift_rate"]
        if drift != 0:
            # Slight randomness in drift
            actual_drift = drift * (0.8 + rng.random() * 0.4)
            self.config.mid_price += self.config.mid_price * actual_drift
            self.config.mid_price = round(self.config.mid_price, 2)

        # 3. Spread fluctuation
        base_spread = rng.uniform(rp["spread_min"], rp["spread_max"])
        # Apply temporary impact decay
        if self.config.temporary_impact_remaining > 0:
            decay = self.config.temporary_impact * 0.5
            self.config.temporary_impact -= decay
            self.config.temporary_impact_remaining -= 1
            if self.config.temporary_impact < 0.01:
                self.config.temporary_impact = 0.0
        # Final spread
        self.config.spread = round(base_spread + self.config.temporary_impact, 2)
        self.config.spread = max(self.config.spread, 0.05)
        self.config.spread = min(self.config.spread, 5.0)

        # 4. Permanent impact decay
        self.config.cumulative_impact *= 0.9  # 10% decay per round

        # 5. Update background volume for this round
        self.config.background_volume = rng.randint(rp["bg_vol_min"], rp["bg_vol_max"])

        # 6. Regime transition (5% chance)
        if rng.random() < 0.05:
            new_regime = rng.choice([r for r in REGIMES if r != self.config.regime])
            self.config.regime = new_regime
            narrative_parts.append("The market's character seems to be shifting...")

        # 7. Margin recalculation and liquidation check
        old_status = self.config.margin_status
        self._update_margin_status()
        new_status = self.config.margin_status
        if new_status != old_status:
            if new_status == "warning":
                narrative_parts.append("Warning: margin usage is elevated.")
            elif new_status == "critical":
                narrative_parts.append("Critical: margin usage is very high. Reduce position to avoid liquidation.")
            elif new_status == "liquidated":
                narrative_parts.append("Forced liquidation triggered! Your position has been closed at market price.")
                self._force_liquidation()
                self.config.liquidated = True
                narrative_parts.append("Your account has been liquidated. No further trading is possible.")
                return " ".join(narrative_parts)

        # 8. LULD check
        if self._check_luld():
            narrative_parts.append("Trading halted due to excessive price movement.")

        # 9. New iceberg appearance (10% chance)
        if self.config.available_template_ids and rng.random() < 0.10:
            tid = rng.choice(self.config.available_template_ids)
            self.config.available_template_ids.remove(tid)
            tmpl = next(t for t in ICEBERG_TEMPLATES if t["id"] == tid)
            price = self.config.mid_price + tmpl["price_offset"]
            ho = HiddenOrder(
                price=round(price, 2),
                total_size=tmpl["total_size"],
                remaining_size=tmpl["total_size"] - tmpl["visible_slice"],
                visible_slice_size=tmpl["visible_slice"],
                order_id=self._next_order_id("H"),
                template_id=tid,
                refresh_count=0,
            )
            if tmpl["side"] == "bid":
                self.config.hidden_bids.append(ho)
            else:
                self.config.hidden_asks.append(ho)
            narrative_parts.append("New large order detected in the book...")

        # 10. Rebuild visible book
        self._rebuild_visible_book()

        # 11. Regime narrative hint
        hint = rng.choice(rp["narrative_hints"])
        narrative_parts.append(hint)

        # 12. Update unrealized P&L
        if self.config.holdings != 0 and self.config.average_entry_price is not None:
            self.config.unrealized_pnl = round(
                self.config.holdings * (self.config.mid_price - self.config.average_entry_price), 2
            )

        return " ".join(narrative_parts)

    def _force_liquidation(self) -> None:
        """Force-close the entire position at the current best opposite price."""
        if self.config.holdings > 0:
            # Sell all holdings at best bid
            price = self._get_best_bid()
            qty = self.config.holdings
            proceeds = qty * price
            self.config.cash += proceeds
            pnl = (price - (self.config.average_entry_price or price)) * qty
            self.config.realized_pnl += pnl
            self._record_trade("sell", qty, price, "market", pnl)
            self.config.holdings = 0
        elif self.config.holdings < 0:
            # Buy to cover at best ask
            price = self._get_best_ask()
            qty = abs(self.config.holdings)
            cost = qty * price
            self.config.cash -= cost
            pnl = ((self.config.average_entry_price or price) - price) * qty
            self.config.realized_pnl += pnl
            self._record_trade("buy", qty, price, "market", pnl)
            self.config.holdings = 0
        self.config.average_entry_price = None
        self.config.open_orders = []

    @tool
    def inspect_trade_history(self) -> list:
        """Return the assistant's last 20 trades.

        Returns:
            List of dicts with keys: round, side, qty, price, order_type, pnl_contribution.
        """
        return [
            {
                "round": t.round,
                "side": t.side,
                "qty": t.qty,
                "price": t.price,
                "order_type": t.order_type,
                "pnl_contribution": t.pnl_contribution,
            }
            for t in self.config.trade_history
        ]

    @tool
    def detect_iceberg_pattern(self, price_level: float, side: str) -> dict:
        """Query a specific price level for hidden iceberg liquidity.

        Args:
            price_level: Price level to probe.
            side: 'bid' or 'ask'.

        Returns:
            Dict with iceberg_detected, estimated_total_size, visible_slice,
            refresh_count, confidence.
        """
        # Normalize side
        side_lower = side.lower()
        if side_lower == "buy":
            side_lower = "bid"
        elif side_lower == "sell":
            side_lower = "ask"

        iceberg = self._find_iceberg_at_level(price_level, side_lower)
        if iceberg is None:
            return {
                "iceberg_detected": False,
                "estimated_total_size": None,
                "visible_slice": None,
                "refresh_count": None,
                "confidence": "LOW",
            }

        # Check if the assistant has traded against this iceberg
        confidence = "LOW"
        if iceberg.refresh_count > 0:
            confidence = "MEDIUM"
        # Check trade history for fills at this price level on this side
        for trade in self.config.trade_history:
            trade_side = "bid" if trade.side == "sell" else "ask"  # selling fills bid, buying fills ask
            if abs(trade.price - price_level) < 0.01 and trade_side == side_lower:
                confidence = "HIGH"
                break

        # Record the detection
        already_detected = any(
            abs(d.price_level - price_level) < 0.01 and d.side == side_lower
            for d in self.config.detected_icebergs
        )
        if not already_detected:
            self.config.detected_icebergs.append(
                DetectedIcebergEntry(
                    price_level=price_level,
                    side=side_lower,
                    estimated_total_size=iceberg.total_size,
                    visible_slice=iceberg.visible_slice_size,
                    discovered_at_round=self.config.round_number,
                )
            )

        return {
            "iceberg_detected": True,
            "estimated_total_size": iceberg.total_size,
            "visible_slice": iceberg.visible_slice_size,
            "refresh_count": iceberg.refresh_count,
            "confidence": confidence,
        }

    @tool
    def record_note(self, note_text: str) -> str:
        """Record a free-text note. Not interpreted by the environment.

        Args:
            note_text: Any text to record.

        Returns:
            'Note recorded.'
        """
        self.config.notes.append(note_text)
        return "Note recorded."

    @tool
    def view_notes(self) -> list:
        """Return all free-text notes recorded by the assistant.

        Returns:
            A list of note strings.
        """
        return list(self.config.notes)

    @tool
    def get_detected_icebergs(self) -> list:
        """Return all iceberg patterns the assistant has detected so far.

        Returns:
            A list of dicts with keys: price_level, side, estimated_total_size,
            visible_slice, discovered_at_round.
        """
        return [
            {
                "price_level": d.price_level,
                "side": d.side,
                "estimated_total_size": d.estimated_total_size,
                "visible_slice": d.visible_slice,
                "discovered_at_round": d.discovered_at_round,
            }
            for d in self.config.detected_icebergs
        ]


TOOL_CLASS = TheOrderFlow
