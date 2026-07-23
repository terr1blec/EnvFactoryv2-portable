"""
BlockDesk — Institutional Order Lifecycle Simulation
====================================================
A single-module environment: Pydantic v2 schema + BlockDesk tool class.
"""

from __future__ import annotations

import math
import random
from typing import Dict, List, Optional, Union, Any

from pydantic import BaseModel, Field
from src.utils.decorator import tool

# ──────────────────────────────────────────────────────────────────
#  Reference Data Constants
# ──────────────────────────────────────────────────────────────────

STOCK_INFO: Dict[str, Dict[str, Any]] = {
    "AAPL":  {"price": 198.50, "adv": 55_000_000, "cap": "Mega"},
    "MSFT":  {"price": 425.20, "adv": 25_000_000, "cap": "Mega"},
    "GOOGL": {"price": 175.30, "adv": 30_000_000, "cap": "Mega"},
    "AMZN":  {"price": 185.00, "adv": 40_000_000, "cap": "Mega"},
    "NVDA":  {"price": 880.00, "adv": 50_000_000, "cap": "Mega"},
    "TSLA":  {"price": 245.60, "adv": 100_000_000, "cap": "Mega"},
    "JPM":   {"price": 195.00, "adv": 8_000_000, "cap": "Large"},
    "V":     {"price": 275.00, "adv": 10_000_000, "cap": "Large"},
    "UNH":   {"price": 530.00, "adv": 4_000_000, "cap": "Large"},
    "XOM":   {"price": 115.00, "adv": 15_000_000, "cap": "Large"},
    "COST":  {"price": 720.00, "adv": 2_500_000, "cap": "Large"},
    "NKE":   {"price": 95.00,  "adv": 12_000_000, "cap": "Large"},
    "MCD":   {"price": 290.00, "adv": 3_500_000, "cap": "Large"},
    "DIS":   {"price": 110.00, "adv": 14_000_000, "cap": "Large"},
    "CRM":   {"price": 280.00, "adv": 7_000_000, "cap": "Large"},
    "INTC":  {"price": 42.00,  "adv": 30_000_000, "cap": "Large"},
    "AMD":   {"price": 165.00, "adv": 35_000_000, "cap": "Large"},
    "BA":    {"price": 185.00, "adv": 6_000_000, "cap": "Large"},
    "WMT":   {"price": 168.00, "adv": 7_500_000, "cap": "Large"},
    "PG":    {"price": 165.00, "adv": 5_000_000, "cap": "Large"},
}

VENUE_INFO: Dict[str, Dict[str, Any]] = {
    "NYSE":  {"name": "New York Stock Exchange",   "market_share": 0.25, "latency_bps": 0.1, "capacity": 30_000},
    "NASDAQ": {"name": "NASDAQ",                    "market_share": 0.25, "latency_bps": 0.1, "capacity": 30_000},
    "BATS":  {"name": "Cboe BZX Exchange",          "market_share": 0.20, "latency_bps": 0.2, "capacity": 24_000},
    "ARCX":  {"name": "NYSE Arca",                  "market_share": 0.18, "latency_bps": 0.2, "capacity": 21_600},
    "IEX":   {"name": "IEX Exchange",               "market_share": 0.04, "latency_bps": 0.3, "capacity": 4_800},
    "MEMX":  {"name": "Members Exchange",           "market_share": 0.05, "latency_bps": 0.3, "capacity": 6_000},
    "EDGX":  {"name": "Cboe EDGX Exchange",         "market_share": 0.03, "latency_bps": 0.3, "capacity": 3_600},
}

SUB_ACCOUNTS: List[str] = [
    "FUND-A", "FUND-B", "FUND-C", "FUND-D",
    "SEP-ACCT", "SMA-01", "SMA-02",
]

RESTRICTED_SYMBOLS: List[str] = ["GME", "AMC", "BB", "PLTR"]

# VWAP intraday volume curve per tick (78 ticks, sums to 1.0).
# Derived from §6.4 of the research report.
def _build_vwap_curve() -> List[float]:
    curve: List[float] = [0.0] * 78
    # Ticks 0–5  (open ramp,  6 ticks × 0.025 = 0.15)
    for i in range(6):
        curve[i] = 0.025
    # Ticks 6–15 (10 ticks × 0.02 = 0.20)
    for i in range(6, 16):
        curve[i] = 0.02
    # Ticks 16–35 (20 ticks × 0.0075 = 0.15)
    for i in range(16, 36):
        curve[i] = 0.0075
    # Ticks 36–40 (5 ticks × 0.01 = 0.05)
    for i in range(36, 41):
        curve[i] = 0.01
    # Ticks 41–55 (15 ticks × 0.01 = 0.15)
    for i in range(41, 56):
        curve[i] = 0.01
    # Ticks 56–65 (10 ticks × 0.015 = 0.15)
    for i in range(56, 66):
        curve[i] = 0.015
    # Ticks 66–72 (7 ticks × 0.1/7 ≈ 0.0142857 = 0.10)
    val_66_72 = 0.1 / 7.0
    for i in range(66, 73):
        curve[i] = val_66_72
    # Ticks 73–77 (5 ticks × 0.01 = 0.05)
    for i in range(73, 78):
        curve[i] = 0.01
    return curve

VWAP_VOLUME_CURVE: List[float] = _build_vwap_curve()

# ──────────────────────────────────────────────────────────────────
#  Pydantic v2 Models (Database Schema)
# ──────────────────────────────────────────────────────────────────

class ParentOrder(BaseModel):
    """A large institutional parent order that must be worked over time."""
    order_id: str = Field(..., description="Unique order identifier, read-only.")
    symbol: str = Field(..., description="Stock ticker being traded (from reference universe).")
    side: str = Field(..., description="BUY or SELL.")
    total_quantity: int = Field(..., ge=1_000, le=500_000, description="Total shares in the parent order.")
    limit_price: Optional[float] = Field(default=None, ge=0, description="Optional price limit; null if none.")
    arrival_price: float = Field(default=0.0, ge=0, description="Midpoint quote at staging time, read-only.")
    ord_status: str = Field(default="New", description="FIX OrdStatus: New, PartiallyFilled, Filled, Rejected, Canceled.")
    filled_quantity: int = Field(default=0, ge=0, description="Cumulative shares filled.")
    leaves_quantity: int = Field(default=0, ge=0, description="Remaining shares to fill (total - filled).")
    avg_fill_price: float = Field(default=0.0, ge=0, description="Volume-weighted average fill price.")
    total_notional: float = Field(default=0.0, description="Sum of (fill_price × fill_quantity).")
    is_staged: bool = Field(default=False, description="Whether the order has been staged in the OMS.")
    is_released: bool = Field(default=False, description="Whether the order has passed compliance.")
    is_allocated: bool = Field(default=False, description="Whether fills have been allocated to sub-accounts.")
    is_affirmed: bool = Field(default=False, description="Whether the trade has been affirmed.")
    is_settled: bool = Field(default=False, description="Whether settlement has completed (T+1).")
    compliance_reject_reason: Optional[str] = Field(default=None, description="Reason if rejected by compliance.")
    execution_algo: Optional[str] = Field(default=None, description="Hidden algo: TWAP, VWAP, or POV. Never returned to agent.")
    trade_date: int = Field(default=0, ge=0, description="Trading day (tick epoch) when staged.")


class ChildOrder(BaseModel):
    """A single slice of the parent sent to a venue."""
    child_id: str = Field(..., description="Unique child order identifier.")
    parent_id: str = Field(..., description="Foreign key to ParentOrder.")
    quantity: int = Field(..., gt=0, description="Number of shares in this child slice.")
    venue: str = Field(..., description="Venue code (e.g. NYSE, NASDAQ).")
    status: str = Field(default="Working", description="Working, Filled, PartiallyFilled, or Rejected.")
    filled_quantity: int = Field(default=0, ge=0, description="How many shares of this child have filled.")
    avg_fill_price: Optional[float] = Field(default=None, ge=0, description="Average price of fills on this child.")
    created_at: int = Field(default=0, ge=0, description="The tick when this child was routed.")


class Fill(BaseModel):
    """An individual execution (a trade) on a child order."""
    fill_id: str = Field(..., description="Unique fill identifier.")
    child_id: str = Field(..., description="Foreign key to ChildOrder.")
    parent_id: str = Field(..., description="Foreign key to ParentOrder.")
    quantity: int = Field(..., gt=0, description="Shares executed in this fill.")
    price: float = Field(..., gt=0, description="Execution price.")
    tick: int = Field(..., ge=0, description="The tick at which the fill occurred.")


class Position(BaseModel):
    """The firm's holdings and cash position for a symbol."""
    symbol: str = Field(..., description="Stock symbol (primary key).")
    settled_shares: int = Field(default=0, ge=0, description="Shares that have legally settled (T+1).")
    unsettled_shares: int = Field(default=0, ge=0, description="Shares filled but not yet settled.")
    settled_cash: float = Field(default=0.0, description="Cash available from settled trades.")
    unsettled_cash: float = Field(default=0.0, description="Cash committed to unsettled purchases.")

    @property
    def total_shares(self) -> int:
        return self.settled_shares + self.unsettled_shares

    @property
    def total_cash(self) -> float:
        return self.settled_cash + self.unsettled_cash


class MarketClock(BaseModel):
    """Simulated time dimension."""
    current_tick: int = Field(default=0, ge=0, description="Current tick within the trading day (0–77).")
    current_day: int = Field(default=0, ge=0, description="Trading day counter.")
    ticks_per_day: int = Field(default=78, ge=1, description="6.5-hour day at 5 min/tick.")

    @property
    def is_market_open(self) -> bool:
        return self.current_tick < self.ticks_per_day

    @property
    def time_label(self) -> str:
        total_minutes = 570 + self.current_tick * 5  # 09:30 = 570 min
        hours = (total_minutes // 60) % 24
        minutes = total_minutes % 60
        return f"{hours:02d}:{minutes:02d}"


class Venue(BaseModel):
    """A trading destination where child orders can be routed."""
    venue_code: str = Field(..., description="Unique venue code (e.g. NYSE).")
    name: str = Field(..., description="Full exchange name.")
    is_active: bool = Field(default=True, description="Whether the venue is accepting orders.")


class Allocation(BaseModel):
    """A post-trade split of fills to a sub-account."""
    allocation_id: str = Field(..., description="Unique allocation identifier.")
    parent_id: str = Field(..., description="Foreign key to ParentOrder.")
    account_code: str = Field(..., description="Sub-account receiving shares.")
    shares: int = Field(..., gt=0, description="Number of shares allocated.")
    is_affirmed: bool = Field(default=False, description="Whether this allocation has been affirmed.")


class BlockDeskState(BaseModel):
    """Top-level state model holding the complete simulation state."""
    clock: MarketClock = Field(default_factory=MarketClock)
    orders: Dict[str, ParentOrder] = Field(default={}, description="Parent orders keyed by order_id.")
    children: Dict[str, ChildOrder] = Field(default={}, description="Child orders keyed by child_id.")
    fills: List[Fill] = Field(default=[], description="All fills in chronological order.")
    positions: Dict[str, Position] = Field(default={}, description="Positions keyed by symbol.")
    allocations: List[Allocation] = Field(default=[], description="All allocations.")

    # Deterministic ID generators
    order_counter: int = Field(default=0, ge=0, description="Counter for generating order IDs.")
    child_counter: int = Field(default=0, ge=0, description="Counter for generating child IDs.")
    fill_counter: int = Field(default=0, ge=0, description="Counter for generating fill IDs.")
    allocation_counter: int = Field(default=0, ge=0, description="Counter for generating allocation IDs.")

    # Deterministic RNG seed (incremented on each use)
    rng_seed: int = Field(default=42, description="Seed for deterministic pseudo-randomness.")

    # Current quote prices (symbol -> current_price)
    quotes: Dict[str, float] = Field(default={}, description="Current simulated price per symbol.")

    # Execution algo internal state per order (never exposed)
    algo_state: Dict[str, Dict[str, Any]] = Field(default={}, description="Internal algo state per parent order.")

    # Venue daily fill tracking (venue_code -> shares filled today)
    venue_daily_fill: Dict[str, int] = Field(default={}, description="Shares filled per venue on current day.")
    venue_daily_capacities: Dict[str, int] = Field(
        default={k: v["capacity"] for k, v in VENUE_INFO.items()},
        description="Daily fill capacity per venue.",
    )

    # Track which day the venue_fill counters are for
    venue_fill_day: int = Field(default=0, ge=0, description="Day for which venue_daily_fill applies.")


DATABASE_SCHEMA = [
    ParentOrder,
    ChildOrder,
    Fill,
    Position,
    MarketClock,
    Venue,
    Allocation,
    BlockDeskState,
]

# ──────────────────────────────────────────────────────────────────
#  Environment Class
# ──────────────────────────────────────────────────────────────────

class BlockDesk:
    """Institutional order lifecycle simulation.

    The agent plays an execution trader and must carry a parent order
    through staging, compliance release, routing child slices with a
    hidden execution algorithm, collecting fills over simulated time,
    allocating to sub-accounts, affirming with the counterparty, and
    settling at T+1.
    """

    def __init__(self, config: dict):
        """Initialise the environment; ALL state lives in self.config."""
        self.config = BlockDeskState(**config)
        self._init_quotes()

    # ── Private helpers ──────────────────────────────────────────

    def _init_quotes(self) -> None:
        """Populate quotes from reference data if not already set."""
        if not self.config.quotes:
            for sym, info in STOCK_INFO.items():
                self.config.quotes[sym] = info["price"]

    def _next_order_id(self) -> str:
        self.config.order_counter += 1
        return f"ORD-{self.config.order_counter:04d}"

    def _next_child_id(self) -> str:
        self.config.child_counter += 1
        return f"CHILD-{self.config.child_counter:04d}"

    def _next_fill_id(self) -> str:
        self.config.fill_counter += 1
        return f"FILL-{self.config.fill_counter:04d}"

    def _next_alloc_id(self) -> str:
        self.config.allocation_counter += 1
        return f"ALLOC-{self.config.allocation_counter:04d}"

    def _get_rng(self) -> random.Random:
        """Return a seeded RNG; increment seed for next call (deterministic)."""
        rng = random.Random(self.config.rng_seed)
        self.config.rng_seed += 1
        return rng

    def _get_or_create_position(self, symbol: str) -> Position:
        if symbol not in self.config.positions:
            self.config.positions[symbol] = Position(symbol=symbol)
        return self.config.positions[symbol]

    def _update_parent_fill_state(self, order: ParentOrder) -> None:
        """Recompute derived fields on the parent after a fill."""
        if order.filled_quantity > 0:
            order.avg_fill_price = order.total_notional / order.filled_quantity
        order.leaves_quantity = order.total_quantity - order.filled_quantity
        if order.filled_quantity >= order.total_quantity:
            order.ord_status = "Filled"
            order.filled_quantity = order.total_quantity
            order.leaves_quantity = 0
        elif order.filled_quantity > 0:
            order.ord_status = "PartiallyFilled"
        else:
            order.ord_status = "New"

    def _reset_venue_fills_if_new_day(self) -> None:
        """Reset venue fill counters when the trading day changes."""
        if self.config.clock.current_day != self.config.venue_fill_day:
            self.config.venue_daily_fill = {vc: 0 for vc in VENUE_INFO}
            self.config.venue_fill_day = self.config.clock.current_day

    def _compute_algo_fill(self, order: ParentOrder, tick: int) -> float:
        """Compute how many shares the algo wants to fill on this tick.

        Returns a float (may be fractional); the caller distributes it
        across working children.
        """
        algo_state = self.config.algo_state.get(order.order_id)
        if algo_state is None:
            return 0.0

        algo_type = algo_state["algo_type"]
        remaining = order.leaves_quantity

        if remaining <= 0:
            return 0.0

        if algo_type == "TWAP":
            # fill slice_size every interval_ticks ticks
            interval = algo_state["interval_ticks"]
            slice_size = algo_state["slice_size"]
            if tick % interval == 0:
                # Include any carry-over from previous ticks
                carry = algo_state.get("carry_over", 0.0)
                total = slice_size + carry
                fill_qty = min(total, remaining)
                algo_state["carry_over"] = total - fill_qty
                return fill_qty
            else:
                return 0.0

        elif algo_type == "VWAP":
            curve = algo_state["volume_curve"]
            total_curve = sum(curve[tick:])  # remaining curve sum
            if total_curve <= 0:
                return 0.0
            proportion = curve[tick] / total_curve if tick < len(curve) else 0.0
            raw = remaining * proportion
            return max(raw, 500.0)  # min_slice = 500

        elif algo_type == "POV":
            rate = algo_state["participation_rate"]
            adv = STOCK_INFO.get(order.symbol, {}).get("adv", 25_000_000)
            curve = VWAP_VOLUME_CURVE
            tick_idx = min(tick, len(curve) - 1)
            market_vol = adv * curve[tick_idx]
            raw = market_vol * rate
            fill_qty = max(raw, 100.0)   # min_slice = 100
            fill_qty = min(fill_qty, 15_000.0)  # max_slice = 15,000
            return min(fill_qty, remaining)

        return 0.0

    def _get_venue_remaining_capacity(self, venue_code: str) -> int:
        """Return remaining fill capacity for a venue on the current day."""
        self._reset_venue_fills_if_new_day()
        cap = self.config.venue_daily_capacities.get(venue_code, 0)
        used = self.config.venue_daily_fill.get(venue_code, 0)
        return max(0, cap - used)

    def _record_venue_fill(self, venue_code: str, qty: int) -> None:
        """Record a fill quantity against a venue."""
        self._reset_venue_fills_if_new_day()
        self.config.venue_daily_fill[venue_code] = (
            self.config.venue_daily_fill.get(venue_code, 0) + qty
        )

    def _distribute_fills_for_tick(self, tick: int) -> int:
        """Process all working children and generate fills for one tick.

        Returns the number of fills generated.
        """
        fills_this_tick = 0
        # Collect working children grouped by parent
        parent_children: Dict[str, List[ChildOrder]] = {}
        for child in self.config.children.values():
            if child.status not in ("Working", "PartiallyFilled"):
                continue
            # Check if child still has remaining quantity
            if child.filled_quantity >= child.quantity:
                continue
            parent_children.setdefault(child.parent_id, []).append(child)

        for parent_id, children in parent_children.items():
            order = self.config.orders.get(parent_id)
            if order is None or order.ord_status in ("Filled", "Rejected", "Canceled"):
                continue
            if order.leaves_quantity <= 0:
                continue

            # How many shares does the algo want to fill this tick?
            algo_qty = self._compute_algo_fill(order, tick)
            if algo_qty <= 0:
                continue

            # Distribute among children (proportional to remaining)
            total_child_remaining = sum(
                c.quantity - c.filled_quantity for c in children
            )
            if total_child_remaining <= 0:
                continue

            remaining_to_fill = algo_qty

            # Sort children by some deterministic order (by child_id)
            sorted_children = sorted(children, key=lambda c: c.child_id)

            for child in sorted_children:
                if remaining_to_fill <= 0:
                    break
                cr = child.quantity - child.filled_quantity
                if cr <= 0:
                    continue

                # Proportion of this child
                proportion = cr / total_child_remaining
                child_share = algo_qty * proportion
                child_share = min(child_share, cr, remaining_to_fill)

                if child_share <= 0:
                    continue

                # Check venue capacity
                venue_code = child.venue
                venue_remaining = self._get_venue_remaining_capacity(venue_code)
                venue_allowed = min(child_share, venue_remaining)
                if venue_allowed <= 0:
                    continue

                # Get current price for the symbol
                price = self.config.quotes.get(order.symbol, order.arrival_price)

                # Create fill
                fill_qty = int(venue_allowed)  # Integer shares
                if fill_qty <= 0:
                    continue

                fill_id = self._next_fill_id()
                fill = Fill(
                    fill_id=fill_id,
                    child_id=child.child_id,
                    parent_id=parent_id,
                    quantity=fill_qty,
                    price=price,
                    tick=tick,
                )
                self.config.fills.append(fill)

                # Update child
                child.filled_quantity += fill_qty
                if child.filled_quantity >= child.quantity:
                    child.status = "Filled"
                    child.filled_quantity = child.quantity
                else:
                    child.status = "PartiallyFilled"

                # Update child avg price
                if child.avg_fill_price is None:
                    child.avg_fill_price = price
                else:
                    child.avg_fill_price = (
                        (child.avg_fill_price * (child.filled_quantity - fill_qty) + price * fill_qty)
                        / child.filled_quantity
                    )

                # Update parent
                order.filled_quantity += fill_qty
                order.total_notional += fill_qty * price

                # Update position (buy: increase shares, decrease cash)
                pos = self._get_or_create_position(order.symbol)
                if order.side == "BUY":
                    pos.unsettled_shares += fill_qty
                    pos.unsettled_cash -= fill_qty * price
                else:  # SELL
                    pos.unsettled_shares -= fill_qty
                    pos.unsettled_cash += fill_qty * price

                # Track venue fill
                self._record_venue_fill(venue_code, fill_qty)

                remaining_to_fill -= fill_qty
                fills_this_tick += 1

                # Recalc total_child_remaining for remaining children
                total_child_remaining = sum(
                    max(0, c.quantity - c.filled_quantity) for c in sorted_children
                )
                if total_child_remaining <= 0:
                    break

            # Update parent state after all children processed
            self._update_parent_fill_state(order)

        return fills_this_tick

    def _evolve_prices(self, ticks: int) -> None:
        """Advance simulated prices by a number of ticks using geometric random walk."""
        rng = self._get_rng()
        volatility = 0.0015  # 0.15% tick-to-tick volatility
        for _ in range(ticks):
            for symbol in self.config.quotes:
                current = self.config.quotes[symbol]
                # Geometric random walk: price * exp(N(0, vol^2))
                shock = rng.gauss(0, volatility)
                new_price = current * math.exp(shock)
                # Ensure price stays positive
                new_price = max(new_price, 0.01)
                self.config.quotes[symbol] = new_price

    def _advance_one_tick(self) -> int:
        """Advance the clock by exactly one tick and process fills.

        Fills are generated at the CURRENT tick (before incrementing).
        Then prices evolve and the tick counter advances.

        Returns the number of fills generated this tick.
        """
        clock = self.config.clock
        current_tick_before = clock.current_tick

        # Generate fills for the CURRENT tick using current prices
        fills_count = self._distribute_fills_for_tick(current_tick_before)

        # Evolve prices for the next tick
        self._evolve_prices(1)

        # Increment tick
        clock.current_tick += 1

        # If tick reaches ticks_per_day, roll to next day
        if clock.current_tick >= clock.ticks_per_day:
            clock.current_tick = 0
            clock.current_day += 1
            # Reset venue fills for new day
            self.config.venue_daily_fill = {vc: 0 for vc in VENUE_INFO}
            self.config.venue_fill_day = clock.current_day

        return fills_count

    # ── Tools ────────────────────────────────────────────────────

    @tool
    def stage_order(
        self,
        symbol: str,
        side: str,
        quantity: int,
        limit_price: Optional[float] = None,
    ) -> dict:
        """Stage a new parent order in the OMS.

        Creates a ParentOrder with ord_status="New", sets the arrival_price
        to the current simulated quote midpoint, and sets is_staged=True.

        Args:
            symbol: Stock ticker from the reference universe.
            side: "BUY" or "SELL".
            quantity: Number of shares (1,000 to 500,000).
            limit_price: Optional price limit (ignored for compliance but
                enforced during routing). Default None.

        Returns:
            Dict with order_id, symbol, side, quantity, arrival_price,
            ord_status, is_staged.
        """
        # Validation
        if symbol not in STOCK_INFO:
            return {"error": "unknown_symbol", "message": f"Symbol {symbol} is not in the reference universe."}
        if side not in ("BUY", "SELL"):
            return {"error": "invalid_side", "message": "Side must be BUY or SELL."}
        if quantity < 1_000 or quantity > 500_000:
            return {"error": "invalid_quantity", "message": "Quantity must be between 1,000 and 500,000."}

        # Get arrival price from current quote
        arrival_price = self.config.quotes.get(symbol, STOCK_INFO[symbol]["price"])

        order_id = self._next_order_id()
        order = ParentOrder(
            order_id=order_id,
            symbol=symbol,
            side=side,
            total_quantity=quantity,
            limit_price=limit_price,
            arrival_price=arrival_price,
            ord_status="New",
            filled_quantity=0,
            leaves_quantity=quantity,
            avg_fill_price=0.0,
            total_notional=0.0,
            is_staged=True,
            is_released=False,
            is_allocated=False,
            is_affirmed=False,
            is_settled=False,
            compliance_reject_reason=None,
            execution_algo=None,
            trade_date=self.config.clock.current_day,
        )
        self.config.orders[order_id] = order

        return {
            "order_id": order_id,
            "symbol": symbol,
            "side": side,
            "quantity": quantity,
            "arrival_price": arrival_price,
            "ord_status": "New",
            "is_staged": True,
        }

    @tool
    def release_order(self, order_id: str) -> dict:
        """Pass a staged order through pre-trade compliance and release it.

        Performs fat-finger check (quantity > 10% of ADV) and restricted
        symbol check. On success, assigns a random execution algo (TWAP,
        VWAP, or POV) — never returned to the agent.

        Args:
            order_id: ID of the staged parent order.

        Returns:
            Dict with order_id, ord_status, is_released, compliance, message.
        """
        order = self.config.orders.get(order_id)
        if order is None:
            return {"error": "not_found", "message": "Order not found."}

        if not order.is_staged:
            return {"error": "not_staged", "message": "Order must be staged before release."}

        if order.is_released:
            return {"error": "already_released", "message": "Order is already released."}

        if order.ord_status in ("Rejected", "Canceled"):
            return {"error": "order_terminal", "message": "Order is in a terminal state."}

        # Pre-trade compliance checks
        adv = STOCK_INFO.get(order.symbol, {}).get("adv", 25_000_000)
        # Fat-finger check: quantity > 10% of ADV
        if order.total_quantity > 0.10 * adv:
            order.ord_status = "Rejected"
            order.compliance_reject_reason = "fat_finger"
            return {
                "error": "compliance_rejected",
                "reason": "fat_finger",
                "message": "Order quantity exceeds 10% of ADV. Flagged as potential fat-finger error. Stage a smaller order.",
            }

        # Restricted symbol check
        if order.symbol in RESTRICTED_SYMBOLS:
            order.ord_status = "Rejected"
            order.compliance_reject_reason = "restricted_symbol"
            return {
                "error": "compliance_rejected",
                "reason": "restricted_symbol",
                "message": "Symbol is on the restricted trading list.",
            }

        # Compliance passed — assign random execution algo
        rng = self._get_rng()
        algo_choice = rng.choice(["TWAP", "VWAP", "POV"])
        order.execution_algo = algo_choice
        order.is_released = True
        order.ord_status = "New"

        # Set up algo internal state
        algo_state: Dict[str, Any] = {"algo_type": algo_choice}

        if algo_choice == "TWAP":
            interval_ticks = 2
            # Expected trading ticks remaining in the day starting from current tick
            ticks_remaining = 78 - self.config.clock.current_tick
            if ticks_remaining <= 0:
                ticks_remaining = 78
            num_slices = max(1, ticks_remaining // interval_ticks)
            slice_size = order.total_quantity / num_slices
            algo_state["interval_ticks"] = interval_ticks
            algo_state["slice_size"] = slice_size
            algo_state["carry_over"] = 0.0

        elif algo_choice == "VWAP":
            algo_state["volume_curve"] = VWAP_VOLUME_CURVE[:]
            algo_state["min_slice"] = 500

        elif algo_choice == "POV":
            algo_state["participation_rate"] = 0.10
            algo_state["min_slice"] = 100
            algo_state["max_slice"] = 15_000

        self.config.algo_state[order_id] = algo_state

        return {
            "order_id": order_id,
            "ord_status": "New",
            "is_released": True,
            "compliance": "passed",
            "message": "Order released for execution.",
        }

    @tool
    def route_order(self, order_id: str, venue: str, quantity: int) -> dict:
        """Route a child slice of the parent order to a specific venue.

        Preconditions: parent must be released, not terminal, market open,
        and price within limit if set. Creates a ChildOrder with status
        Working; fills appear only when advance_clock is called.

        Args:
            order_id: ID of the released parent order.
            venue: Venue code (e.g. NYSE, NASDAQ, BATS, ARCX).
            quantity: Size of this child slice (>0 and <= leaves_quantity).

        Returns:
            Dict with child_id, order_id, venue, quantity, status,
            filled_quantity, message.
        """
        order = self.config.orders.get(order_id)
        if order is None:
            return {"error": "not_found", "message": "Order not found."}

        if not order.is_released:
            return {"error": "not_released", "message": "Order must be released before routing."}

        if order.ord_status in ("Filled", "Rejected", "Canceled"):
            return {"error": "order_terminal", "message": "Order is in a terminal state."}

        if not self.config.clock.is_market_open:
            return {"error": "market_closed", "message": "Cannot route when market is closed."}

        if venue not in VENUE_INFO:
            return {"error": "invalid_venue", "message": f"Venue '{venue}' is not a valid venue code."}

        if quantity <= 0:
            return {"error": "invalid_quantity", "message": "Quantity must be positive."}

        if quantity > order.leaves_quantity:
            return {"error": "exceeds_remaining", "message": "Quantity exceeds remaining leaves quantity."}

        # Check limit price
        if order.limit_price is not None:
            current_price = self.config.quotes.get(order.symbol, order.arrival_price)
            bid = current_price - 0.01  # spread is $0.02, so bid = mid - 0.01
            ask = current_price + 0.01
            if order.side == "BUY" and ask > order.limit_price:
                return {
                    "error": "price_limit_exceeded",
                    "message": "Current market price exceeds the order's limit price.",
                }
            elif order.side == "SELL" and bid < order.limit_price:
                return {
                    "error": "price_limit_exceeded",
                    "message": "Current market price is below the order's limit price.",
                }

        # Also check if venue is active
        venue_active = VENUE_INFO.get(venue, {}).get("is_active", True)
        if not venue_active:
            return {"error": "venue_inactive", "message": f"Venue '{venue}' is not currently active."}

        # Create child order
        child_id = self._next_child_id()
        child = ChildOrder(
            child_id=child_id,
            parent_id=order_id,
            quantity=quantity,
            venue=venue,
            status="Working",
            filled_quantity=0,
            avg_fill_price=None,
            created_at=self.config.clock.current_tick,
        )
        self.config.children[child_id] = child

        # Update order status if needed
        if order.ord_status == "New":
            order.ord_status = "PartiallyFilled"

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
        """Return all fills for the given parent that have occurred up to the current tick.

        Does NOT consume fills — repeated calls return the same data if
        no new ticks have passed.

        Args:
            order_id: ID of the parent order.

        Returns:
            Dict with order_id, ord_status, filled_quantity, leaves_quantity,
            avg_fill_price, and a list of fills.
        """
        order = self.config.orders.get(order_id)
        if order is None:
            return {"error": "not_found", "message": "Order not found."}

        fills_list = [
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
            "avg_fill_price": order.avg_fill_price,
            "fills": fills_list,
        }

    @tool
    def allocate(self, order_id: str, allocations: list) -> dict:
        """Split the filled shares across sub-accounts post-execution.

        Precondition: parent must be fully filled (ord_status="Filled")
        and not already allocated. Sum of allocation shares must equal
        filled_quantity exactly.

        Args:
            order_id: ID of the filled parent order.
            allocations: List of dicts, e.g. [{"account_code": "FUND-A", "shares": 10000}, ...].

        Returns:
            Dict with order_id, is_allocated, allocations list.
        """
        order = self.config.orders.get(order_id)
        if order is None:
            return {"error": "not_found", "message": "Order not found."}

        if order.ord_status != "Filled":
            return {"error": "not_filled", "message": "Cannot allocate until order is fully filled."}

        if order.is_allocated:
            return {"error": "already_allocated", "message": "Order is already allocated."}

        # Validate allocations
        total_shares = 0
        for alloc in allocations:
            account_code = alloc.get("account_code", "")
            if account_code not in SUB_ACCOUNTS:
                return {"error": "invalid_account", "message": f"Account '{account_code}' is not a valid sub-account."}
            shares = alloc.get("shares", 0)
            if not isinstance(shares, int) or shares <= 0:
                return {"error": "invalid_shares", "message": "Each allocation must have positive integer shares."}
            total_shares += shares

        if total_shares != order.filled_quantity:
            return {
                "error": "allocation_mismatch",
                "message": "Allocation shares must sum to the filled quantity.",
            }

        # Create allocations
        alloc_objs = []
        for alloc in allocations:
            alloc_id = self._next_alloc_id()
            a = Allocation(
                allocation_id=alloc_id,
                parent_id=order_id,
                account_code=alloc["account_code"],
                shares=alloc["shares"],
                is_affirmed=False,
            )
            self.config.allocations.append(a)
            alloc_objs.append({"account_code": a.account_code, "shares": a.shares})

        order.is_allocated = True

        return {
            "order_id": order_id,
            "is_allocated": True,
            "allocations": alloc_objs,
        }

    @tool
    def affirm(self, order_id: str) -> dict:
        """Affirm the trade details with the counterparty.

        Precondition: order must be allocated (is_allocated=True).

        Args:
            order_id: ID of the allocated parent order.

        Returns:
            Dict with order_id, is_affirmed, message.
        """
        order = self.config.orders.get(order_id)
        if order is None:
            return {"error": "not_found", "message": "Order not found."}

        if not order.is_allocated:
            return {"error": "not_allocated", "message": "Must allocate before affirming."}

        if order.is_affirmed:
            return {"error": "already_affirmed", "message": "Order is already affirmed."}

        order.is_affirmed = True

        # Mark all allocations for this parent as affirmed
        for alloc in self.config.allocations:
            if alloc.parent_id == order_id:
                alloc.is_affirmed = True

        return {
            "order_id": order_id,
            "is_affirmed": True,
            "message": "Trade affirmed.",
        }

    @tool
    def settle(self, order_id: str) -> dict:
        """Settle the trade at T+1, vesting legal ownership.

        Precondition: order must be affirmed (is_affirmed=True) AND the
        current tick must be at or past trade_date + 78 ticks (next
        trading day).

        Args:
            order_id: ID of the affirmed parent order.

        Returns:
            Dict with settlement details including slippage metric.
        """
        order = self.config.orders.get(order_id)
        if order is None:
            return {"error": "not_found", "message": "Order not found."}

        if not order.is_affirmed:
            return {"error": "not_affirmed", "message": "Must affirm before settling."}

        if order.is_settled:
            return {"error": "already_settled", "message": "Order is already settled."}

        # Check T+1: settlement requires being on a new trading day.
        # trade_date = day the order was staged; settlement day = trade_date + 1.
        settlement_day = order.trade_date + 1
        if self.config.clock.current_day < settlement_day:
            return {
                "error": "too_early",
                "message": "Settlement is T+1. Advance the clock to the next trading day.",
            }

        # Perform settlement: move unsettled -> settled in Position
        pos = self._get_or_create_position(order.symbol)
        filled_qty = order.filled_quantity
        total_cost = order.total_notional

        if order.side == "BUY":
            # Shares vest from unsettled to settled
            pos.settled_shares += filled_qty
            pos.unsettled_shares -= filled_qty
            # Cash spent moves from unsettled-committed to settled-finalised
            pos.settled_cash -= total_cost
            pos.unsettled_cash += total_cost
        else:  # SELL
            # Shares delivered from unsettled to settled
            pos.settled_shares -= filled_qty
            pos.unsettled_shares += filled_qty
            # Cash proceeds move from unsettled-pending to settled-available
            pos.settled_cash += total_cost
            pos.unsettled_cash -= total_cost

        order.is_settled = True

        # Compute slippage
        arrival = order.arrival_price
        avg_fill = order.avg_fill_price if order.filled_quantity > 0 else arrival
        if arrival > 0:
            if order.side == "BUY":
                # Positive slippage = bought at higher price than arrival (bad)
                slippage_bps = ((avg_fill - arrival) / arrival) * 10_000
            else:
                # For sell: positive slippage = sold at higher price than arrival (good)
                slippage_bps = ((arrival - avg_fill) / arrival) * 10_000
        else:
            slippage_bps = 0.0

        return {
            "order_id": order_id,
            "is_settled": True,
            "symbol": order.symbol,
            "filled_quantity": order.filled_quantity,
            "avg_fill_price": avg_fill,
            "arrival_price": arrival,
            "slippage_bps": round(slippage_bps, 2),
            "total_cost": order.total_notional,
            "settlement_date": settlement_day,
            "message": "Trade settled.",
        }

    @tool
    def get_position(self, symbol: Optional[str] = None) -> dict:
        """Query current position and cash balances.

        Args:
            symbol: Optional stock symbol; if None returns all positions.

        Returns:
            Dict with a "positions" list containing position details.
        """
        if symbol is not None:
            pos = self.config.positions.get(symbol)
            if pos is None:
                return {"positions": []}
            return {
                "positions": [
                    {
                        "symbol": pos.symbol,
                        "settled_shares": pos.settled_shares,
                        "unsettled_shares": pos.unsettled_shares,
                        "total_shares": pos.settled_shares + pos.unsettled_shares,
                        "settled_cash": pos.settled_cash,
                        "unsettled_cash": pos.unsettled_cash,
                        "total_cash": pos.settled_cash + pos.unsettled_cash,
                    }
                ]
            }
        else:
            result = []
            # Sort by symbol for determinism
            for sym in sorted(self.config.positions.keys()):
                pos = self.config.positions[sym]
                result.append({
                    "symbol": pos.symbol,
                    "settled_shares": pos.settled_shares,
                    "unsettled_shares": pos.unsettled_shares,
                    "total_shares": pos.settled_shares + pos.unsettled_shares,
                    "settled_cash": pos.settled_cash,
                    "unsettled_cash": pos.unsettled_cash,
                    "total_cash": pos.settled_cash + pos.unsettled_cash,
                })
            return {"positions": result}

    @tool
    def advance_clock(self, ticks: int) -> dict:
        """Advance the simulated market clock forward.

        For each tick, processes fills on working child orders according
        to the hidden execution algorithm. If the clock passes the close
        (tick >= 78), the market closes and rolls to the next day.

        Args:
            ticks: Number of ticks to advance (1–78).

        Returns:
            Dict with current_tick, current_day, time_label, is_market_open,
            fills_this_interval, message.
        """
        if ticks < 1 or ticks > 78:
            return {"error": "invalid_ticks", "message": "Ticks must be between 1 and 78."}

        total_fills = 0
        for _ in range(ticks):
            fills_gen = self._advance_one_tick()
            total_fills += fills_gen

        clock = self.config.clock

        return {
            "current_tick": clock.current_tick,
            "current_day": clock.current_day,
            "time_label": clock.time_label,
            "is_market_open": clock.is_market_open,
            "fills_this_interval": total_fills,
            "message": f"Clock advanced {ticks} tick(s).",
        }


TOOL_CLASS = BlockDesk
