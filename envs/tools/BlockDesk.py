"""BlockDesk — Institutional Order Lifecycle Simulation.

A buy-side execution trading environment where the agent stages, releases,
routes, fills, allocates, affirms, and settles a large parent order while
inferring a hidden execution algorithm from the fill stream.
"""

import math
import random
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field
from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Reference data (constants)
# ---------------------------------------------------------------------------

STOCKS = {
    "AAPL": {"price": 198.50, "adv": 55_000_000, "cap": "Mega"},
    "MSFT": {"price": 425.20, "adv": 25_000_000, "cap": "Mega"},
    "GOOGL": {"price": 175.30, "adv": 30_000_000, "cap": "Mega"},
    "AMZN": {"price": 185.00, "adv": 40_000_000, "cap": "Mega"},
    "NVDA": {"price": 880.00, "adv": 50_000_000, "cap": "Mega"},
    "TSLA": {"price": 245.60, "adv": 100_000_000, "cap": "Mega"},
    "JPM": {"price": 195.00, "adv": 8_000_000, "cap": "Large"},
    "V": {"price": 275.00, "adv": 10_000_000, "cap": "Large"},
    "UNH": {"price": 530.00, "adv": 4_000_000, "cap": "Large"},
    "XOM": {"price": 115.00, "adv": 15_000_000, "cap": "Large"},
    "COST": {"price": 720.00, "adv": 2_500_000, "cap": "Large"},
    "NKE": {"price": 95.00, "adv": 12_000_000, "cap": "Large"},
    "MCD": {"price": 290.00, "adv": 3_500_000, "cap": "Large"},
    "DIS": {"price": 110.00, "adv": 14_000_000, "cap": "Large"},
    "CRM": {"price": 280.00, "adv": 7_000_000, "cap": "Large"},
    "INTC": {"price": 42.00, "adv": 30_000_000, "cap": "Large"},
    "AMD": {"price": 165.00, "adv": 35_000_000, "cap": "Large"},
    "BA": {"price": 185.00, "adv": 6_000_000, "cap": "Large"},
    "WMT": {"price": 168.00, "adv": 7_500_000, "cap": "Large"},
    "PG": {"price": 165.00, "adv": 5_000_000, "cap": "Large"},
}

VENUES = {
    "NYSE": {"name": "New York Stock Exchange", "share": 0.25, "latency": 0.1},
    "NASDAQ": {"name": "NASDAQ", "share": 0.25, "latency": 0.1},
    "BATS": {"name": "Cboe BZX Exchange", "share": 0.20, "latency": 0.2},
    "ARCX": {"name": "NYSE Arca", "share": 0.18, "latency": 0.2},
    "IEX": {"name": "IEX Exchange", "share": 0.04, "latency": 0.3},
    "MEMX": {"name": "Members Exchange", "share": 0.05, "latency": 0.3},
    "EDGX": {"name": "Cboe EDGX Exchange", "share": 0.03, "latency": 0.3},
}

SUB_ACCOUNTS = [
    "FUND-A", "FUND-B", "FUND-C", "FUND-D",
    "SEP-ACCT", "SMA-01", "SMA-02",
]

RESTRICTED_SYMBOLS = {"GME", "AMC", "BB", "PLTR"}

# VWAP intraday volume curve — normalized proportions for each of 78 ticks
VWAP_VOLUME_CURVE = (
    [0.0300] * 6 +        # ticks  0-5   Open        (3% each, 18%)
    [0.0200] * 10 +       # ticks  6-15             (2% each, 20%)
    [0.0075] * 20 +       # ticks 16-35  Midday     (0.75% each, 15%)
    [0.0100] * 5 +        # ticks 36-40  Lunch      (1% each, 5%)
    [0.0100] * 15 +       # ticks 41-55             (1% each, 15%)
    [0.0150] * 10 +       # ticks 56-65             (1.5% each, 15%)
    [0.0167] * 7 +        # ticks 66-72  Close ramp (1.67% each, ~11.7%)
    [0.0100] * 5          # ticks 73-77  Close/MOC  (1% each, 5%)
)  # total ≈ 104.7% — will be normalized in code

# Normalise to sum exactly 1.0
_vol_total = sum(VWAP_VOLUME_CURVE)
VWAP_VOLUME_CURVE = tuple(v / _vol_total for v in VWAP_VOLUME_CURVE)

# Daily venue fill capacity per stock (proportional to market share)
# Total pool = 100 000 shares per day per stock
VENUE_DAILY_CAPACITY: Dict[str, int] = {
    code: int(round(info["share"] * 100_000))
    for code, info in VENUES.items()
}

TICKS_PER_DAY = 78
BID_ASK_SPREAD = 0.02
TICK_VOLATILITY = 0.0015  # 0.15 % per tick


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------

class ParentOrder(BaseModel):
    """A large institutional order that must be worked over time."""
    order_id: str = Field(..., description="Unique identifier for this parent order.")
    symbol: str = Field(..., description="Stock ticker being traded.")
    side: str = Field(..., description="'BUY' or 'SELL'.")
    total_quantity: int = Field(..., ge=1_000, le=500_000, description="Total shares.")
    limit_price: Optional[float] = Field(None, gt=0, description="Optional price limit.")
    arrival_price: float = Field(0.0, description="Midpoint quote at staging time.")
    ord_status: str = Field("New", description="FIX OrdStatus.")
    filled_quantity: int = Field(0, ge=0, description="Cumulative shares filled.")
    leaves_quantity: int = Field(0, ge=0, description="Remaining shares to fill.")
    avg_fill_price: float = Field(0.0, description="Volume-weighted average fill price.")
    total_notional: float = Field(0.0, description="Sum of fill_price * fill_quantity.")
    is_staged: bool = Field(False, description="Staged in OMS.")
    is_released: bool = Field(False, description="Passed compliance.")
    is_allocated: bool = Field(False, description="Fills allocated to sub-accounts.")
    is_affirmed: bool = Field(False, description="Trade affirmed with counterparty.")
    is_settled: bool = Field(False, description="Settlement completed.")
    compliance_reject_reason: Optional[str] = Field(None, description="Rejection reason.")
    execution_algo: Optional[str] = Field(None, description="Internal: TWAP, VWAP, or POV.")
    algo_params: dict = Field(default={}, description="Internal algo parameters.")
    trade_date: int = Field(0, description="Tick epoch when staged.")


class ChildOrder(BaseModel):
    """A single slice of the parent sent to a venue."""
    child_id: str = Field(..., description="Unique identifier for this child order.")
    parent_id: str = Field(..., description="Foreign key to parent order.")
    quantity: int = Field(..., gt=0, description="Number of shares in this slice.")
    venue: str = Field(..., description="Destination venue code.")
    status: str = Field("Working", description="Current state of the child.")
    filled_quantity: int = Field(0, ge=0, description="Shares filled so far.")
    avg_fill_price: Optional[float] = Field(None, description="Average fill price.")
    created_at: int = Field(0, description="Tick at which this child was routed.")


class Fill(BaseModel):
    """An individual execution on a child order."""
    fill_id: str = Field(..., description="Unique fill identifier.")
    child_id: str = Field(..., description="Foreign key to child order.")
    parent_id: str = Field(..., description="Foreign key to parent order.")
    quantity: int = Field(..., gt=0, description="Shares filled.")
    price: float = Field(..., gt=0, description="Execution price.")
    tick: int = Field(..., description="Tick at which the fill occurred.")


class Position(BaseModel):
    """Firm's current holdings and cash for one symbol."""
    symbol: str = Field(..., description="Stock symbol.")
    settled_shares: int = Field(0, ge=0, description="Legally settled shares (T+1).")
    unsettled_shares: int = Field(0, ge=0, description="Filled but not yet settled.")
    settled_cash: float = Field(0.0, description="Cash from settled trades.")
    unsettled_cash: float = Field(0.0, description="Cash committed to unsettled purchases.")

    @property
    def total_shares(self) -> int:
        return self.settled_shares + self.unsettled_shares

    @property
    def total_cash(self) -> float:
        return self.settled_cash + self.unsettled_cash


class Allocation(BaseModel):
    """Post-trade split of fills to a sub-account."""
    allocation_id: str = Field(..., description="Unique allocation identifier.")
    parent_id: str = Field(..., description="Foreign key to parent order.")
    account_code: str = Field(..., description="Sub-account code.")
    shares: int = Field(..., gt=0, description="Shares allocated.")
    is_affirmed: bool = Field(False, description="Whether this allocation is affirmed.")


class MarketClock(BaseModel):
    """Simulated time dimension."""
    current_tick: int = Field(0, ge=0, description="Current time tick (~5 min each).")
    ticks_per_day: int = Field(TICKS_PER_DAY, description="Ticks per trading day.")
    current_day: int = Field(0, description="Trading day counter.")

    @property
    def is_market_open(self) -> bool:
        return self.current_tick < self.ticks_per_day

    @property
    def time_label(self) -> str:
        total_minutes = 9 * 60 + 30 + self.current_tick * 5
        h = total_minutes // 60
        m = total_minutes % 60
        return f"{h:02d}:{m:02d}"


class BlockDeskState(BaseModel):
    """Top-level state for the BlockDesk environment.

    All state lives here so that model_dump() captures the full scenario.
    """
    clock: MarketClock = Field(default_factory=MarketClock)
    orders: Dict[str, ParentOrder] = Field(default={}, description="All parent orders keyed by order_id.")
    children: Dict[str, ChildOrder] = Field(default={}, description="All child orders keyed by child_id.")
    fills: List[Fill] = Field(default=[], description="All fills in order of occurrence.")
    positions: Dict[str, Position] = Field(default={}, description="Positions keyed by symbol.")
    allocations: Dict[str, Allocation] = Field(default={}, description="Allocations keyed by allocation_id.")
    current_prices: Dict[str, float] = Field(default={}, description="Current simulated midpoint prices per symbol.")
    venue_fill_today: Dict[str, int] = Field(default={}, description="Cumulative fills per venue on current day.")
    order_counter: int = Field(0, description="Counter for generating order IDs.")
    child_counter: int = Field(0, description="Counter for generating child IDs.")
    fill_counter: int = Field(0, description="Counter for generating fill IDs.")
    allocation_counter: int = Field(0, description="Counter for generating allocation IDs.")
    rng_seed: int = Field(42, description="Seed for deterministic randomness.")


DATABASE_SCHEMA = [
    ParentOrder, ChildOrder, Fill, Position, Allocation, MarketClock, BlockDeskState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class BlockDesk:
    """Institutional order lifecycle simulation.

    The agent plays an execution trader who must carry a large parent order
    through staging, compliance release, child routing, fill collection,
    allocation, affirmation, and T+1 settlement.
    """

    def __init__(self, config: dict) -> None:
        self.config = BlockDeskState(**config)
        # Initialise current prices from reference data
        if not self.config.current_prices:
            for sym, info in STOCKS.items():
                self.config.current_prices[sym] = info["price"]
        # Initialise positions
        if not self.config.positions:
            for sym in STOCKS:
                self.config.positions[sym] = Position(symbol=sym)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _rng(self) -> random.Random:
        """Return a seeded Random instance and increment the seed for the next call."""
        rng = random.Random(self.config.rng_seed)
        self.config.rng_seed += 1
        return rng

    def _next_order_id(self) -> str:
        self.config.order_counter += 1
        return f"ORD-{self.config.order_counter:04d}"

    def _next_child_id(self) -> str:
        self.config.child_counter += 1
        return f"CHILD-{self.config.child_counter:04d}"

    def _next_fill_id(self) -> str:
        self.config.fill_counter += 1
        return f"FILL-{self.config.fill_counter:04d}"

    def _next_allocation_id(self) -> str:
        self.config.allocation_counter += 1
        return f"ALLOC-{self.config.allocation_counter:04d}"

    def _get_quote(self, symbol: str) -> tuple:
        """Return (bid, ask, midpoint) for a symbol."""
        mid = self.config.current_prices.get(symbol, STOCKS.get(symbol, {}).get("price", 100.0))
        half = BID_ASK_SPREAD / 2.0
        return mid - half, mid + half, mid

    def _update_prices(self, ticks: int) -> None:
        """Advance simulated prices by *ticks* ticks (geometric random walk)."""
        rng = self._rng()
        for sym in self.config.current_prices:
            price = self.config.current_prices[sym]
            for _ in range(ticks):
                # Geometric Brownian motion: zero drift, volatility per tick
                price *= math.exp(rng.gauss(0, TICK_VOLATILITY))
            self.config.current_prices[sym] = round(price, 2)

    def _apply_fill(self, parent: ParentOrder, child: ChildOrder,
                    fill_qty: int, fill_price: float, tick: int) -> Fill:
        """Record a fill and update all relevant state."""
        fill = Fill(
            fill_id=self._next_fill_id(),
            child_id=child.child_id,
            parent_id=parent.order_id,
            quantity=fill_qty,
            price=fill_price,
            tick=tick,
        )
        self.config.fills.append(fill)

        # Update child
        old_filled = child.filled_quantity
        new_filled = old_filled + fill_qty
        if child.avg_fill_price is None or old_filled == 0:
            child.avg_fill_price = fill_price
        else:
            child.avg_fill_price = (
                (old_filled * child.avg_fill_price + fill_qty * fill_price) / new_filled
            )
        child.filled_quantity = new_filled
        if child.filled_quantity >= child.quantity:
            child.status = "Filled"
        elif new_filled > 0:
            child.status = "PartiallyFilled"

        # Update parent
        parent.filled_quantity += fill_qty
        parent.total_notional += fill_qty * fill_price
        parent.leaves_quantity = parent.total_quantity - parent.filled_quantity
        if parent.filled_quantity > 0:
            parent.avg_fill_price = parent.total_notional / parent.filled_quantity
        if parent.filled_quantity >= parent.total_quantity:
            parent.ord_status = "Filled"
            parent.leaves_quantity = 0
        elif parent.filled_quantity > 0:
            parent.ord_status = "PartiallyFilled"

        # Update venue fill counter
        venue = child.venue
        self.config.venue_fill_today[venue] = self.config.venue_fill_today.get(venue, 0) + fill_qty

        # Update position (buy side adds shares, deducts cash as unsettled)
        pos = self.config.positions[parent.symbol]
        if parent.side == "BUY":
            pos.unsettled_shares += fill_qty
            pos.unsettled_cash -= fill_qty * fill_price
        else:
            # SELL: shares are removed, cash added
            # For a sell, we reduce settled shares first, then unsettled
            reduce = fill_qty
            from_settled = min(pos.settled_shares, reduce)
            pos.settled_shares -= from_settled
            reduce -= from_settled
            pos.unsettled_shares -= min(pos.unsettled_shares, reduce)
            pos.unsettled_cash += fill_qty * fill_price

        return fill

    def _process_algo_fills(self, parent: ParentOrder, tick: int) -> int:
        """Process one tick's worth of fills for a parent's working children.

        Returns the number of fills generated.
        """
        algo = parent.execution_algo
        if algo is None:
            return 0

        # Gather all working children for this parent
        working = [
            c for c in self.config.children.values()
            if c.parent_id == parent.order_id and c.status == "Working" and c.filled_quantity < c.quantity
        ]
        if not working:
            return 0

        total_child_remaining = sum(c.quantity - c.filled_quantity for c in working)
        if total_child_remaining <= 0:
            return 0

        # Determine how many shares the algo wants to fill this tick
        params = parent.algo_params
        fill_volume = 0

        if algo == "TWAP":
            # Every interval_ticks ticks, fill slice_size shares total across children
            interval = params.get("interval_ticks", 2)
            slice_size = params.get("slice_size", parent.total_quantity // (TICKS_PER_DAY // interval))
            # Check if this tick is a slice tick
            if tick % interval == 0:
                fill_volume = min(slice_size, total_child_remaining)
            else:
                fill_volume = 0

        elif algo == "VWAP":
            # Fill according to volume curve proportion
            day_tick = tick % TICKS_PER_DAY
            volume_proportion = VWAP_VOLUME_CURVE[min(day_tick, TICKS_PER_DAY - 1)]
            # Scale: each tick fills a proportion of the total quantity
            target = int(parent.total_quantity * volume_proportion)
            min_slice = params.get("min_slice", 500)
            fill_volume = max(min_slice, min(target, total_child_remaining))
            # Don't exceed remaining
            fill_volume = min(fill_volume, total_child_remaining)

        elif algo == "POV":
            # Fixed % of simulated market volume (which follows the VWAP curve)
            participation = params.get("participation_rate", 0.10)
            day_tick = tick % TICKS_PER_DAY
            volume_proportion = VWAP_VOLUME_CURVE[min(day_tick, TICKS_PER_DAY - 1)]
            # Simulated market volume for this stock at this tick
            adv = STOCKS.get(parent.symbol, {}).get("adv", 25_000_000)
            market_vol_this_tick = int(adv * volume_proportion)
            target = int(market_vol_this_tick * participation)
            max_slice = params.get("max_slice", 15_000)
            min_slice = params.get("min_slice", 100)
            fill_volume = max(min_slice, min(target, max_slice, total_child_remaining))

        if fill_volume <= 0:
            return 0

        # Distribute fill_volume among working children, respecting venue capacity
        fills_generated = 0
        remaining = fill_volume

        # Sort children to distribute fairly
        for child in sorted(working, key=lambda c: c.child_id):
            if remaining <= 0:
                break
            child_remaining = child.quantity - child.filled_quantity
            if child_remaining <= 0:
                continue

            # Check venue capacity for today
            venue_cap = VENUE_DAILY_CAPACITY.get(child.venue, 10_000)
            used = self.config.venue_fill_today.get(child.venue, 0)
            available_capacity = max(0, venue_cap - used)
            if available_capacity <= 0:
                continue

            # How much to allocate to this child
            share = min(child_remaining, remaining, available_capacity)
            if share <= 0:
                continue

            # Get fill price — use current ask for BUY, bid for SELL
            bid, ask, mid = self._get_quote(parent.symbol)
            fill_price = ask if parent.side == "BUY" else bid
            # Small noise on fill price
            rng = self._rng()
            fill_price *= (1 + rng.gauss(0, 0.0001))
            fill_price = round(fill_price, 2)

            self._apply_fill(parent, child, share, fill_price, tick)
            remaining -= share
            fills_generated += 1

        return fills_generated

    def _process_clock_advance(self, ticks: int) -> int:
        """Advance the clock and process algo fills for each tick.

        Returns the total number of fills generated.
        """
        total_fills = 0
        clock = self.config.clock

        for _ in range(ticks):
            # If market is currently closed, roll to new day first
            if clock.current_tick >= TICKS_PER_DAY:
                clock.current_tick = 0
                clock.current_day += 1
                self.config.venue_fill_today = {}

            # Advance one tick
            clock.current_tick += 1

            # If this tick pushes past market close, stay at closed state
            if clock.current_tick >= TICKS_PER_DAY:
                clock.current_tick = TICKS_PER_DAY
                continue

            # Market is open — process fills for this tick
            if clock.current_tick >= TICKS_PER_DAY:
                # Market closes (debug)
                clock.current_tick = 0
                clock.current_day += 1
                self.config.venue_fill_today = {}

            for order in self.config.orders.values():
                if not order.is_released:
                    continue
                if order.ord_status in ("Filled", "Rejected", "Canceled"):
                    continue

                total_fills += self._process_algo_fills(order, clock.current_tick)

        # Update simulated prices for the ticks advanced
        # (prices move even on ticks that generate no fills)
        self._update_prices(ticks)

        return total_fills

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def stage_order(self, symbol: str, side: str, quantity: int,
                    limit_price: Optional[float] = None) -> dict:
        """Stage a new parent order in the OMS.

        Creates the order with status 'New', records the arrival price,
        and sets is_staged=True. The order cannot be routed until released.

        Args:
            symbol: Stock ticker from the reference universe.
            side: 'BUY' or 'SELL'.
            quantity: Total shares for this order, between 1,000 and 500,000.
            limit_price: Optional price limit (must be > 0 if provided).

        Returns:
            Dictionary with the order summary, or an error dict.
        """
        # Validation
        if symbol not in STOCKS:
            return {"error": "unknown_symbol", "message": f"Symbol {symbol} is not in the reference universe."}
        if side not in ("BUY", "SELL"):
            return {"error": "invalid_side", "message": "Side must be BUY or SELL."}
        if quantity < 1_000 or quantity > 500_000:
            return {"error": "invalid_quantity", "message": "Quantity must be between 1,000 and 500,000."}
        if limit_price is not None and limit_price <= 0:
            return {"error": "invalid_limit", "message": "Limit price must be positive."}

        # Determine arrival price from current quote midpoint
        _, _, mid = self._get_quote(symbol)

        order_id = self._next_order_id()

        order = ParentOrder(
            order_id=order_id,
            symbol=symbol,
            side=side,
            total_quantity=quantity,
            limit_price=limit_price,
            arrival_price=round(mid, 2),
            ord_status="New",
            filled_quantity=0,
            leaves_quantity=quantity,
            is_staged=True,
            trade_date=self.config.clock.current_day,
        )
        self.config.orders[order_id] = order

        return {
            "order_id": order_id,
            "symbol": symbol,
            "side": side,
            "quantity": quantity,
            "arrival_price": round(mid, 2),
            "ord_status": "New",
            "is_staged": True,
        }

    @tool
    def release_order(self, order_id: str) -> dict:
        """Pass a staged order through pre-trade compliance and release it.

        Runs fat-finger and restricted-symbol checks. On success, secretly
        assigns a random execution algo (TWAP, VWAP, or POV).

        Args:
            order_id: The parent order ID to release.

        Returns:
            Success or error dict.
        """
        if order_id not in self.config.orders:
            return {"error": "not_found"}

        order = self.config.orders[order_id]

        if not order.is_staged:
            return {"error": "not_staged", "message": "Order must be staged before release."}
        if order.is_released:
            return {"error": "already_released", "message": "Order is already released."}
        if order.ord_status in ("Rejected", "Canceled"):
            return {"error": "order_terminal", "message": "Order is in a terminal state."}

        # Compliance checks
        symbol = order.symbol
        adv = STOCKS.get(symbol, {}).get("adv", 25_000_000)

        # Fat-finger: quantity > 10% of ADV
        if order.total_quantity > adv * 0.10:
            order.ord_status = "Rejected"
            order.compliance_reject_reason = "fat_finger"
            return {
                "error": "compliance_rejected",
                "reason": "fat_finger",
                "message": "Order quantity exceeds 10% of ADV. Flagged as potential fat-finger error. Stage a smaller order.",
            }

        # Restricted symbol
        if symbol in RESTRICTED_SYMBOLS:
            order.ord_status = "Rejected"
            order.compliance_reject_reason = "restricted_symbol"
            return {
                "error": "compliance_rejected",
                "reason": "restricted_symbol",
                "message": "Symbol is on the restricted trading list.",
            }

        # Compliance passed — assign hidden algo
        rng = self._rng()
        algo = rng.choice(["TWAP", "VWAP", "POV"])
        order.execution_algo = algo
        order.is_released = True

        # Set algo params
        if algo == "TWAP":
            interval = 2
            duration_ticks = TICKS_PER_DAY
            slice_size = max(1, order.total_quantity // max(1, duration_ticks // interval))
            order.algo_params = {
                "interval_ticks": interval,
                "slice_size": slice_size,
            }
        elif algo == "VWAP":
            order.algo_params = {
                "min_slice": 500,
                "volume_curve": list(VWAP_VOLUME_CURVE),
            }
        elif algo == "POV":
            order.algo_params = {
                "participation_rate": 0.10,
                "min_slice": 100,
                "max_slice": 15_000,
            }

        return {
            "order_id": order_id,
            "ord_status": "New",
            "is_released": True,
            "compliance": "passed",
            "message": "Order released for execution.",
        }

    @tool
    def route_order(self, order_id: str, venue: str, quantity: int) -> dict:
        """Route a child slice of the parent order to a venue.

        The child enters with status 'Working' and fills over future ticks
        via advance_clock, governed by the hidden execution algorithm.

        Args:
            order_id: Parent order ID.
            venue: Venue code (e.g. 'NYSE', 'NASDAQ').
            quantity: Size of this child slice (> 0 and ≤ leaves_quantity).

        Returns:
            Child order summary or error dict.
        """
        if order_id not in self.config.orders:
            return {"error": "not_found"}

        order = self.config.orders[order_id]

        # Precondition checks
        if not order.is_released:
            return {"error": "not_released", "message": "Order must be released before routing."}
        if order.ord_status in ("Filled", "Rejected", "Canceled"):
            return {"error": "order_terminal", "message": f"Order is in terminal state: {order.ord_status}."}
        if order.leaves_quantity <= 0:
            return {"error": "order_terminal", "message": "Order has no remaining shares."}

        clock = self.config.clock
        if not clock.is_market_open:
            return {"error": "market_closed", "message": "Cannot route when market is closed."}

        if venue not in VENUES:
            return {"error": "invalid_venue", "message": f"Venue '{venue}' is not a valid venue."}

        if quantity <= 0:
            return {"error": "invalid_quantity", "message": "Quantity must be positive."}
        if quantity > order.leaves_quantity:
            return {"error": "exceeds_remaining", "message": f"Quantity {quantity} exceeds remaining leaves {order.leaves_quantity}."}

        # Price limit check
        if order.limit_price is not None:
            _, ask, _ = self._get_quote(order.symbol)
            if order.side == "BUY" and ask > order.limit_price:
                return {
                    "error": "price_limit_exceeded",
                    "message": "Current market price exceeds the order's limit price.",
                }
            bid, _, _ = self._get_quote(order.symbol)
            if order.side == "SELL" and bid < order.limit_price:
                return {
                    "error": "price_limit_exceeded",
                    "message": "Current market price is below the order's limit price.",
                }

        # Create child order
        child_id = self._next_child_id()
        child = ChildOrder(
            child_id=child_id,
            parent_id=order_id,
            quantity=quantity,
            venue=venue,
            status="Working",
            filled_quantity=0,
            created_at=clock.current_tick,
        )
        self.config.children[child_id] = child

        return {
            "child_id": child_id,
            "order_id": order_id,
            "venue": venue,
            "quantity": quantity,
            "status": "Working",
            "filled_quantity": 0,
            "message": "Child order working.",
        }

    @tool
    def report_fills(self, order_id: str) -> dict:
        """Return all fills for a parent order.

        Also returns the parent's current status, filled quantity, leaves,
        and average fill price.

        Args:
            order_id: Parent order ID.

        Returns:
            Dictionary with fills list and order summary.
        """
        if order_id not in self.config.orders:
            return {"error": "not_found"}

        order = self.config.orders[order_id]

        order_fills = [
            {
                "fill_id": f.fill_id,
                "child_id": f.child_id,
                "quantity": f.quantity,
                "price": f.price,
                "tick": f.tick,
            }
            for f in self.config.fills
            if f.parent_id == order_id
        ]

        return {
            "order_id": order_id,
            "ord_status": order.ord_status,
            "filled_quantity": order.filled_quantity,
            "leaves_quantity": order.leaves_quantity,
            "avg_fill_price": round(order.avg_fill_price, 2) if order.avg_fill_price else 0.0,
            "fills": order_fills,
        }

    @tool
    def allocate(self, order_id: str, allocations: list) -> dict:
        """Distribute filled shares of a fully-filled parent to sub-accounts.

        Args:
            order_id: Parent order ID.
            allocations: List of dicts with 'account_code' (str) and 'shares' (int).

        Returns:
            Allocation summary or error dict.
        """
        if order_id not in self.config.orders:
            return {"error": "not_found"}

        order = self.config.orders[order_id]

        if order.ord_status != "Filled":
            return {"error": "not_filled", "message": "Cannot allocate until order is fully filled."}
        if order.is_allocated:
            return {"error": "already_allocated", "message": "Order is already allocated."}

        # Validate allocations
        total_alloc_shares = sum(a["shares"] for a in allocations)
        if total_alloc_shares != order.filled_quantity:
            return {
                "error": "allocation_mismatch",
                "message": "Allocation shares must sum to the filled quantity.",
            }

        for alloc in allocations:
            if alloc["account_code"] not in SUB_ACCOUNTS:
                return {"error": "invalid_account", "message": f"Unknown account code: {alloc['account_code']}."}
            if alloc["shares"] <= 0:
                return {"error": "invalid_shares", "message": "Allocation shares must be positive."}

        # Create allocations
        created = []
        for alloc in allocations:
            a_id = self._next_allocation_id()
            allocation = Allocation(
                allocation_id=a_id,
                parent_id=order_id,
                account_code=alloc["account_code"],
                shares=alloc["shares"],
                is_affirmed=False,
            )
            self.config.allocations[a_id] = allocation
            created.append({"account_code": alloc["account_code"], "shares": alloc["shares"]})

        order.is_allocated = True

        return {
            "order_id": order_id,
            "is_allocated": True,
            "allocations": created,
        }

    @tool
    def affirm(self, order_id: str) -> dict:
        """Affirm the trade details with the counterparty.

        Args:
            order_id: Parent order ID.

        Returns:
            Affirmation summary or error dict.
        """
        if order_id not in self.config.orders:
            return {"error": "not_found"}

        order = self.config.orders[order_id]

        if not order.is_allocated:
            return {"error": "not_allocated", "message": "Must allocate before affirming."}
        if order.is_affirmed:
            return {"error": "already_affirmed", "message": "Trade is already affirmed."}

        order.is_affirmed = True

        # Mark all allocations for this parent as affirmed
        for alloc in self.config.allocations.values():
            if alloc.parent_id == order_id:
                alloc.is_affirmed = True

        return {
            "order_id": order_id,
            "is_affirmed": True,
            "message": "Trade affirmed.",
        }

    @tool
    def settle(self, order_id: str) -> dict:
        """Settle the trade at T+1, transferring shares and cash to settled.

        Args:
            order_id: Parent order ID.

        Returns:
            Settlement summary with slippage metrics or error dict.
        """
        if order_id not in self.config.orders:
            return {"error": "not_found"}

        order = self.config.orders[order_id]

        if not order.is_affirmed:
            return {"error": "not_affirmed", "message": "Must affirm before settling."}
        if order.is_settled:
            return {"error": "already_settled", "message": "Trade is already settled."}

        # Check T+1: current day must be > trade_date
        # Actually, the clock could be on a new day (current_day > trade_date)
        # or current_tick could be >= 0 of the next day. Since day rolls at tick 78,
        # the condition is: current_day > trade_date
        clock = self.config.clock
        settlement_threshold = order.trade_date + 1

        if clock.current_day < settlement_threshold:
            return {
                "error": "too_early",
                "message": "Settlement is T+1. Advance the clock to the next trading day.",
            }

        # Settlement: transfer unsettled to settled in position
        pos = self.config.positions[order.symbol]
        cost = order.total_notional

        if order.side == "BUY":
            # On fill:  unsettled_shares += qty, unsettled_cash -= cost
            # On settle: shares become settled, cash becomes final
            pos.settled_shares += order.filled_quantity
            pos.unsettled_shares -= order.filled_quantity
            # unsettled_cash is negative (cash committed); move to settled
            pos.settled_cash += pos.unsettled_cash
            pos.unsettled_cash = 0.0
        else:
            # SELL: On fill, shares removed from inventory, cash added to unsettled_cash
            # On settle: cash becomes final (no share changes — already removed on fill)
            pos.settled_cash += pos.unsettled_cash
            pos.unsettled_cash = 0.0

        order.is_settled = True

        # Compute slippage in bps
        arrival = order.arrival_price
        avg_fill = order.avg_fill_price
        if arrival > 0 and avg_fill > 0:
            if order.side == "BUY":
                slippage_bps = ((avg_fill - arrival) / arrival) * 10_000
            else:
                slippage_bps = ((arrival - avg_fill) / arrival) * 10_000
        else:
            slippage_bps = 0.0

        return {
            "order_id": order_id,
            "is_settled": True,
            "symbol": order.symbol,
            "filled_quantity": order.filled_quantity,
            "avg_fill_price": round(avg_fill, 2),
            "arrival_price": round(arrival, 2),
            "slippage_bps": round(slippage_bps, 2),
            "total_cost": round(cost, 2),
            "settlement_date": settlement_threshold,
            "message": "Trade settled.",
        }

    @tool
    def get_position(self, symbol: Optional[str] = None) -> dict:
        """Query current position and cash balances.

        Args:
            symbol: Optional stock symbol to filter. None returns all positions.

        Returns:
            Dictionary with positions list.
        """
        positions = []
        syms = [symbol] if symbol is not None else list(self.config.positions.keys())
        syms = sorted(syms)
        for sym in syms:
            if sym not in self.config.positions:
                continue
            pos = self.config.positions[sym]
            positions.append({
                "symbol": pos.symbol,
                "settled_shares": pos.settled_shares,
                "unsettled_shares": pos.unsettled_shares,
                "total_shares": pos.total_shares,
                "settled_cash": round(pos.settled_cash, 2),
                "unsettled_cash": round(pos.unsettled_cash, 2),
                "total_cash": round(pos.total_cash, 2),
            })

        return {"positions": positions}

    @tool
    def advance_clock(self, ticks: int) -> dict:
        """Advance the simulated market clock forward.

        Each tick represents ~5 minutes. Working child orders are processed
        by the hidden execution algorithm, potentially producing fills.

        Args:
            ticks: Number of ticks to advance (1–78).

        Returns:
            Summary of the clock state and fills this interval.
        """
        if ticks < 1 or ticks > TICKS_PER_DAY:
            return {
                "error": "invalid_ticks",
                "message": f"Ticks must be between 1 and {TICKS_PER_DAY}.",
            }

        fills_before = len(self.config.fills)
        self._process_clock_advance(ticks)
        fills_after = len(self.config.fills)
        fills_this_interval = fills_after - fills_before

        clock = self.config.clock

        return {
            "current_tick": clock.current_tick,
            "current_day": clock.current_day,
            "time_label": clock.time_label,
            "is_market_open": clock.is_market_open,
            "fills_this_interval": fills_this_interval,
            "message": f"Clock advanced {ticks} tick(s).",
        }


TOOL_CLASS = BlockDesk
