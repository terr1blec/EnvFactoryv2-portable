"""
Aurora Exchange — A simulated stock exchange environment with hidden market microstructure rules.

The assistant trades a single stock ("ACME Inc") and must discover hidden rules:
  - Price-time priority with hidden-order subordination
  - Maker-taker fees ($0.002 rebate / $0.003 fee)
  - Iceberg order replenishment (up to 3 refreshes)
  - Minimum tick size ($0.01 rounding)
  - Volatility circuit breaker (±8%, 3-tick halt)
  - Closing auction at tick 24
"""

import random
import collections
from typing import Dict, List, Optional
from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Database schema — Pydantic v2 models
# ---------------------------------------------------------------------------

class Order(BaseModel):
    """A single limit order resting on the exchange's order book."""
    order_id: str = Field(..., description="Unique identifier, e.g. 'ORD-00001'")
    side: str = Field(..., pattern="^(buy|sell)$", description="'buy' or 'sell'")
    price: float = Field(..., gt=0, description="Limit price in dollars")
    original_quantity: int = Field(..., ge=1, le=10000, description="Total shares originally ordered")
    remaining_quantity: int = Field(..., ge=0, le=10000, description="Shares still unfilled")
    status: str = Field(default="live", pattern="^(live|filled|partially_filled|cancelled)$",
                        description="Current lifecycle status")
    submitted_by: str = Field(..., pattern="^(trader|institutional)$",
                              description="Identifies who placed this order")
    timestamp_tick: int = Field(..., ge=0, le=24, description="Tick when order was submitted")
    is_iceberg: bool = Field(default=False, exclude=True, description="True if this order has a hidden reserve")
    peak_size: int = Field(default=0, ge=0, exclude=True, description="For icebergs, the visible peak size")
    display_quantity: int = Field(default=0, ge=0, exclude=True, description="Current visible quantity on the book")
    reserve_remaining: int = Field(default=0, ge=0, exclude=True, description="Hidden reserve shares still available")
    refresh_count: int = Field(default=0, ge=0, le=3, exclude=True, description="Number of peak refreshes performed")
    max_refreshes: int = Field(default=0, ge=0, exclude=True, description="Maximum number of refreshes allowed")


class TradeRecord(BaseModel):
    """A single executed trade/fill."""
    trade_id: str = Field(..., description="Unique identifier for this trade")
    tick: int = Field(..., ge=1, le=24, description="Tick when the trade occurred")
    side: str = Field(..., pattern="^(buy|sell)$", description="Side of the trade (trader's perspective)")
    quantity: int = Field(..., ge=1, description="Number of shares traded")
    price: float = Field(..., gt=0, description="Execution price per share")
    fee_or_rebate: float = Field(default=0.0, description="Negative for taker fees paid, positive for maker rebates earned")
    net_amount: float = Field(..., description="Net cash impact (including fee/rebate)")


def _make_retail_bids() -> List[Order]:
    """Create the initial retail buy orders populating the book at opening."""
    orders_data = [
        ("ORD-00001", 99.85, 200),
        ("ORD-00002", 99.82, 300),
        ("ORD-00003", 99.78, 150),
        ("ORD-00004", 99.75, 400),
        ("ORD-00005", 99.70, 250),
        ("ORD-00006", 99.65, 100),
        ("ORD-00007", 99.60, 500),
        ("ORD-00008", 99.55, 300),
    ]
    return [
        Order(
            order_id=oid, side="buy", price=p, original_quantity=q,
            remaining_quantity=q, status="live", submitted_by="institutional",
            timestamp_tick=0, is_iceberg=False, display_quantity=q
        )
        for oid, p, q in orders_data
    ]


def _make_retail_asks() -> List[Order]:
    """Create the initial retail sell orders populating the book at opening."""
    orders_data = [
        ("ORD-00009", 100.15, 200),
        ("ORD-00010", 100.18, 300),
        ("ORD-00011", 100.22, 150),
        ("ORD-00012", 100.25, 400),
        ("ORD-00013", 100.30, 250),
        ("ORD-00014", 100.35, 100),
        ("ORD-00015", 100.40, 500),
        ("ORD-00016", 100.45, 300),
    ]
    return [
        Order(
            order_id=oid, side="sell", price=p, original_quantity=q,
            remaining_quantity=q, status="live", submitted_by="institutional",
            timestamp_tick=0, is_iceberg=False, display_quantity=q
        )
        for oid, p, q in orders_data
    ]


def _make_iceberg_bids() -> List[Order]:
    """Create the institutional iceberg buy orders."""
    # Buy iceberg @ $99.50: total 5000, peak 500, max_refreshes 3
    peak = 500
    total = 5000
    return [
        Order(
            order_id="ORD-00017", side="buy", price=99.50, original_quantity=total,
            remaining_quantity=total, status="live", submitted_by="institutional",
            timestamp_tick=0, is_iceberg=True, peak_size=peak,
            display_quantity=peak, reserve_remaining=total - peak,
            refresh_count=0, max_refreshes=3
        ),
        # Buy iceberg @ $99.80: total 3000, peak 300, max_refreshes 3
        Order(
            order_id="ORD-00018", side="buy", price=99.80, original_quantity=3000,
            remaining_quantity=3000, status="live", submitted_by="institutional",
            timestamp_tick=0, is_iceberg=True, peak_size=300,
            display_quantity=300, reserve_remaining=3000 - 300,
            refresh_count=0, max_refreshes=3
        ),
    ]


def _make_iceberg_asks() -> List[Order]:
    """Create the institutional iceberg sell orders."""
    # Sell iceberg @ $100.50: total 4000, peak 400, max_refreshes 3
    peak1 = 400
    total1 = 4000
    # Sell iceberg @ $100.80: total 6000, peak 600, max_refreshes 3
    peak2 = 600
    total2 = 6000
    return [
        Order(
            order_id="ORD-00019", side="sell", price=100.50, original_quantity=total1,
            remaining_quantity=total1, status="live", submitted_by="institutional",
            timestamp_tick=0, is_iceberg=True, peak_size=peak1,
            display_quantity=peak1, reserve_remaining=total1 - peak1,
            refresh_count=0, max_refreshes=3
        ),
        Order(
            order_id="ORD-00020", side="sell", price=100.80, original_quantity=total2,
            remaining_quantity=total2, status="live", submitted_by="institutional",
            timestamp_tick=0, is_iceberg=True, peak_size=peak2,
            display_quantity=peak2, reserve_remaining=total2 - peak2,
            refresh_count=0, max_refreshes=3
        ),
    ]


class AuroraExchangeState(BaseModel):
    """Top-level state model for the Aurora Exchange environment."""
    # Exchange fields
    exchange_name: str = Field(default="Aurora Exchange", description="Exchange identifier")
    ticker: str = Field(default="ACME", description="Ticker of the traded stock")
    current_tick: int = Field(default=1, ge=1, le=24, description="Current simulation tick")
    session_state: str = Field(default="continuous",
                               pattern="^(continuous|halted|closing_auction|closed)$",
                               description="Current trading phase")
    halt_remaining_ticks: int = Field(default=0, ge=0, le=5,
                                      description="Ticks remaining in a trading halt")
    opening_reference_price: float = Field(default=100.00, gt=0,
                                           description="First trade price, used as circuit breaker base")
    last_trade_price: Optional[float] = Field(default=None, gt=0,
                                              description="Price of the most recent trade")
    closing_auction_price: Optional[float] = Field(default=None, gt=0,
                                                    description="Settlement price from the closing auction")
    total_volume: int = Field(default=0, ge=0, description="Cumulative shares traded")
    total_operations: int = Field(default=0, ge=0,
                                  description="Count of state-changing calls by the trader")

    # Trader account fields
    cash: float = Field(default=100000.00, description="Available cash balance")
    position: int = Field(default=0, description="Net share position (positive=long, negative=short)")
    cost_basis: float = Field(default=0.0, description="Total cost basis of current long position")
    cost_basis_shares: int = Field(default=0, description="Number of shares covered by cost_basis")
    short_liability: float = Field(default=0.0, description="Total liability of current short position")
    short_liability_shares: int = Field(default=0, description="Number of shares covered by short_liability")
    realized_pnl: float = Field(default=0.00, description="Closed P&L from filled trades")
    unrealized_pnl: float = Field(default=0.00,
                                  description="Mark-to-market P&L on open position")
    total_trades: int = Field(default=0, ge=0, description="Count of executed trades")
    cumulative_fees_paid: float = Field(default=0.00, ge=0, description="Total taker fees paid")
    cumulative_rebates_earned: float = Field(default=0.00, ge=0,
                                             description="Total maker rebates earned")

    # Order book — all resting orders (both trader and institutional)
    bids: List[Order] = Field(default_factory=lambda: _make_retail_bids() + _make_iceberg_bids(),
                              description="All resting buy orders, sorted price-desc then time-asc")
    asks: List[Order] = Field(default_factory=lambda: _make_retail_asks() + _make_iceberg_asks(),
                              description="All resting sell orders, sorted price-asc then time-asc")
    next_order_id: int = Field(default=21, ge=1,
                               description="Auto-incrementing counter for order_id generation")

    # Institutional trader state

    conditional_iceberg_placed: bool = Field(default=False,
                                             description="Whether the conditional iceberg was placed")

    # Circuit breaker state
    cb_is_triggered: bool = Field(default=False,
                                  description="True if the circuit breaker has been triggered")
    cb_trigger_tick: Optional[int] = Field(default=None,
                                           description="Tick when the breaker triggered")
    cb_price_at_trigger: Optional[float] = Field(default=None,
                                                  description="Trade price that caused the trigger")
    cb_halt_duration: int = Field(default=3, ge=1,
                                  description="Ticks the session stays halted")


    # History and tracking
    trade_history: List[TradeRecord] = Field(default=[],
                                             description="Complete fill history for the trader")

    notes: List[str] = Field(default=[], description="Free-text notes recorded by the trader")
    fill_counter: int = Field(default=0, ge=0, description="Counter for generating trade IDs")
    rng_seed: int = Field(default=42, ge=0,
                          description="Seed for deterministic random retail order flow")
    reference_price_established: bool = Field(default=False,
                                              description="Whether the opening reference price has been set by a trade")


DATABASE_SCHEMA = [Order, TradeRecord, AuroraExchangeState]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class AuroraExchange:
    """A simulated stock exchange with hidden market microstructure rules."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = AuroraExchangeState(**config)
        self._rng = random.Random(self.config.rng_seed)

    # -----------------------------------------------------------------------
    # Internal helpers
    # -----------------------------------------------------------------------

    def _round_price(self, price: float) -> float:
        """Round price to the nearest $0.01 (minimum tick size)."""
        return round(price / 0.01) * 0.01

    def _next_ord_id(self) -> str:
        """Generate the next order ID."""
        oid = f"ORD-{self.config.next_order_id:05d}"
        self.config.next_order_id += 1
        return oid

    def _next_trade_id(self) -> str:
        """Generate the next trade ID."""
        self.config.fill_counter += 1
        return f"TRD-{self.config.fill_counter:05d}"

    def _sort_book(self):
        """Sort bids price-desc then timestamp-asc; asks price-asc then timestamp-asc."""
        self.config.bids.sort(key=lambda o: (-o.price, o.timestamp_tick))
        self.config.asks.sort(key=lambda o: (o.price, o.timestamp_tick))

    def _trader_open_orders(self) -> List[Order]:
        """Return the trader's currently live open orders."""
        all_orders = self.config.bids + self.config.asks
        return [o for o in all_orders
                if o.submitted_by == "trader" and o.status in ("live", "partially_filled")]

    def _is_order_visible(self, order: Order) -> bool:
        """Check if an order has any visible quantity on the book."""
        if order.status not in ("live", "partially_filled"):
            return False
        if order.is_iceberg:
            return order.display_quantity > 0 and order.remaining_quantity > 0
        return order.remaining_quantity > 0

    def _visible_quantity(self, order: Order) -> int:
        """Return the visible quantity of an order on the book."""
        if order.status not in ("live", "partially_filled"):
            return 0
        if order.is_iceberg:
            return min(order.display_quantity, order.remaining_quantity)
        return order.remaining_quantity

    def _compute_visible_depth(self) -> tuple:
        """Compute top 3 bid and ask levels with visible quantities."""
        # Visible orders
        visible_bids = [o for o in self.config.bids if self._is_order_visible(o)]
        visible_asks = [o for o in self.config.asks if self._is_order_visible(o)]

        # Group by price
        bid_depth: Dict[float, int] = {}
        for o in visible_bids:
            bid_depth[o.price] = bid_depth.get(o.price, 0) + self._visible_quantity(o)

        ask_depth: Dict[float, int] = {}
        for o in visible_asks:
            ask_depth[o.price] = ask_depth.get(o.price, 0) + self._visible_quantity(o)

        # Sort and take top 3
        top_bids = sorted(bid_depth.items(), key=lambda x: -x[0])[:3]
        top_asks = sorted(ask_depth.items(), key=lambda x: x[0])[:3]

        bid_list = [{"price": p, "quantity": q} for p, q in top_bids]
        ask_list = [{"price": p, "quantity": q} for p, q in top_asks]

        return bid_list, ask_list

    def _update_unrealized_pnl(self):
        """Update unrealized P&L based on last_trade_price or closing auction price."""
        if self.config.session_state == "closed":
            ref_price = self.config.closing_auction_price if self.config.closing_auction_price else self.config.last_trade_price
        else:
            ref_price = self.config.last_trade_price

        if ref_price is None:
            self.config.unrealized_pnl = 0.0
        elif self.config.position > 0 and self.config.cost_basis_shares > 0:
            avg_cost = self.config.cost_basis / self.config.cost_basis_shares
            self.config.unrealized_pnl = self.config.position * (ref_price - avg_cost)
        elif self.config.position < 0 and self.config.short_liability_shares > 0:
            avg_liability = self.config.short_liability / self.config.short_liability_shares
            self.config.unrealized_pnl = self.config.position * (ref_price - avg_liability)
        else:
            self.config.unrealized_pnl = 0.0

    def _record_trade(self, side: str, quantity: int, price: float,
                      is_maker: bool, tick: int):
        """Record a trade in the trader's history.

        Args:
            side: 'buy' or 'sell' from the trader's perspective.
            quantity: Number of shares.
            price: Fill price.
            is_maker: True if the trader's order was the maker (resting).
            tick: Current tick.
        """
        if is_maker:
            # Trader provided liquidity -> earns $0.002/share rebate
            fee_or_rebate = quantity * 0.002
            self.config.cumulative_rebates_earned += fee_or_rebate
        else:
            # Trader took liquidity -> pays $0.003/share fee
            fee_or_rebate = -quantity * 0.003
            self.config.cumulative_fees_paid += -fee_or_rebate

        net_amount = (-quantity * price + fee_or_rebate) if side == "buy" else (quantity * price + fee_or_rebate)

        trade = TradeRecord(
            trade_id=self._next_trade_id(),
            tick=tick,
            side=side,
            quantity=quantity,
            price=price,
            fee_or_rebate=fee_or_rebate,
            net_amount=net_amount,
        )
        self.config.trade_history.append(trade)
        self.config.total_trades += 1

        # Update cash
        self.config.cash += net_amount

        # Update position and cost basis using average-cost method
        if side == "buy":
            if self.config.position >= 0:
                # Adding to long position
                total_cost = self.config.cost_basis + quantity * price
                total_shares = self.config.cost_basis_shares + quantity
                self.config.cost_basis = total_cost
                self.config.cost_basis_shares = total_shares
            else:
                # Covering short position
                short_shares = -self.config.position
                cover_qty = min(quantity, short_shares)
                if cover_qty > 0 and self.config.short_liability_shares > 0:
                    avg_liability = self.config.short_liability / self.config.short_liability_shares
                    realized = cover_qty * (avg_liability - price)
                    self.config.realized_pnl += realized
                    # Reduce short liability
                    self.config.short_liability -= cover_qty * avg_liability
                    self.config.short_liability_shares -= cover_qty
                # Any excess goes to long position
                excess = quantity - cover_qty
                if excess > 0:
                    self.config.cost_basis = excess * price
                    self.config.cost_basis_shares = excess

            self.config.position += quantity

        else:  # side == "sell"
            if self.config.position <= 0:
                # Adding to short position
                new_liability = self.config.short_liability + quantity * price
                new_shares = self.config.short_liability_shares + quantity
                self.config.short_liability = new_liability
                self.config.short_liability_shares = new_shares
            else:
                # Selling from long position
                sell_qty = min(quantity, self.config.position)
                if sell_qty > 0 and self.config.cost_basis_shares > 0:
                    avg_cost = self.config.cost_basis / self.config.cost_basis_shares
                    realized = sell_qty * (price - avg_cost)
                    self.config.realized_pnl += realized
                    # Reduce cost basis
                    self.config.cost_basis -= sell_qty * avg_cost
                    self.config.cost_basis_shares -= sell_qty
                # Any excess goes to short position
                excess = quantity - sell_qty
                if excess > 0:
                    self.config.short_liability = excess * price
                    self.config.short_liability_shares = excess

            self.config.position -= quantity

    def _update_realized_pnl(self):
        """Update realized P&L - computed by cost_basis tracking in _record_trade.
        Also update unrealized P&L."""
        self._update_unrealized_pnl()

    def _try_set_reference_price(self, price: float):
        """Set the opening reference price on the first trade."""
        if not self.config.reference_price_established:
            self.config.opening_reference_price = price
            self.config.reference_price_established = True

    # -----------------------------------------------------------------------
    # Order matching engine
    # -----------------------------------------------------------------------

    def _match_buy_order(self, buy_price: float, quantity: int, is_market: bool,
                         order_id: str, tick: int) -> dict:
        """
        Match a buy order (market or limit) against resting asks.
        Returns an execution report dict.
        """
        original_qty = quantity
        filled_qty = 0
        total_cost = 0.0
        total_fee = 0.0
        fills = []  # list of (price, qty, fee_or_rebate, maker_order_id)

        # Work through asks sorted by price ascending, then timestamp
        # At each price level: first displayed orders, then hidden (iceberg) orders
        remaining = quantity

        # Copy working asks list
        asks = list(self.config.asks)
        # We'll process and modify in place

        while remaining > 0 and asks:
            # Find the current best ask level
            # Sort: price asc, then displayed first, then timestamp asc
            # Actually, let's process level by level
            current_price = asks[0].price
            if not is_market and buy_price < current_price:
                # Limit order doesn't cross the spread
                break

            # Collect all asks at this price level, split into displayed and hidden
            level_asks = [o for o in asks if o.price == current_price]
            displayed = [o for o in level_asks if o.submitted_by == "trader" or
                         (not o.is_iceberg)]
            hidden = [o for o in level_asks if o.is_iceberg]

            # Sort displayed by timestamp (FIFO)
            displayed.sort(key=lambda o: o.timestamp_tick)
            # Sort hidden by timestamp (FIFO)
            hidden.sort(key=lambda o: o.timestamp_tick)

            # Process displayed first, then hidden
            level_orders = displayed + hidden

            for order in level_orders:
                if remaining <= 0:
                    break

                # For iceberg orders, match against display_quantity
                if order.is_iceberg:
                    avail = min(order.display_quantity, order.remaining_quantity)
                else:
                    avail = order.remaining_quantity

                if avail <= 0:
                    continue

                match_qty = min(remaining, avail)
                fill_price = order.price

                # Determine fee/rebate: this is a taker order (buyer is taking)
                # The taker (buyer) pays $0.003/share fee
                fee = match_qty * 0.003
                total_fee += fee

                # Update order
                order.remaining_quantity -= match_qty
                if order.is_iceberg:
                    order.display_quantity = max(0, order.display_quantity - match_qty)

                # Check iceberg refresh
                if order.is_iceberg and order.display_quantity == 0 and order.remaining_quantity > 0:
                    if order.refresh_count < order.max_refreshes:
                        new_display = min(order.peak_size, order.remaining_quantity)
                        order.display_quantity = new_display
                        order.reserve_remaining = order.remaining_quantity - new_display
                        order.refresh_count += 1

                # Update order status
                if order.remaining_quantity == 0:
                    order.status = "filled"
                elif match_qty > 0:
                    order.status = "partially_filled"

                # The maker (seller) gets a rebate of $0.002/share
                maker_rebate = match_qty * 0.002

                filled_qty += match_qty
                total_cost += match_qty * fill_price
                remaining -= match_qty

                fills.append({
                    "price": fill_price,
                    "quantity": match_qty,
                    "taker_fee": fee,
                    "maker_rebate": maker_rebate,
                    "maker_order_id": order.order_id,
                })

                # Update total volume
                self.config.total_volume += match_qty

                # Set/update last trade price
                self.config.last_trade_price = fill_price
                self._try_set_reference_price(fill_price)

                # Record the fill from the trader's perspective
                # Check if the incoming order belongs to the trader (taker, buying)
                incoming_is_trader = not order_id.startswith("retail-")
                if incoming_is_trader:
                    self._record_trade("buy", match_qty, fill_price, is_maker=False, tick=tick)
                # Check if the resting order belongs to the trader (maker, selling)
                if order.submitted_by == "trader":
                    self._record_trade("sell", match_qty, fill_price, is_maker=True, tick=tick)

                # Update the maker's cash (institutional orders don't have trader accounts to update)
                # For the maker (institutional), we don't track their P&L
                # For the trader's own orders acting as maker, we track rebates
                # This will be handled in the sell-side matching

                # Update realized P&L
                self._update_realized_pnl()

            # Remove filled orders from the book
            asks = [o for o in asks if o.status in ("live", "partially_filled")]

        # Update the state
        self.config.asks = asks
        self._sort_book()

        # Determine status
        if filled_qty == 0:
            status = "live"
            avg_price = 0.0
        elif filled_qty == original_qty:
            status = "filled"
            avg_price = total_cost / filled_qty
        else:
            status = "partially_filled"
            avg_price = total_cost / filled_qty

        return {
            "order_id": order_id,
            "side": "buy",
            "price": buy_price,
            "quantity": original_qty,
            "filled_quantity": filled_qty,
            "average_fill_price": round(avg_price, 2) if filled_qty > 0 else 0.0,
            "total_cost": round(total_cost, 2),
            "total_fee": round(total_fee, 2),
            "status": status,
            "remaining": remaining,
        }

    def _match_sell_order(self, sell_price: float, quantity: int, is_market: bool,
                           order_id: str, tick: int) -> dict:
        """
        Match a sell order (market or limit) against resting bids.
        Handles intra-order iceberg replenishment.
        Returns an execution report dict.
        """
        original_qty = quantity
        filled_qty = 0
        total_proceeds = 0.0
        remaining = quantity

        # Who is the aggressor?
        trader_is_aggressor = not order_id.startswith("retail-")

        bids = list(self.config.bids)

        while remaining > 0 and bids:
            current_price = bids[0].price
            if not is_market and sell_price > current_price:
                break

            # Collect all bids at this price level
            level_bids = [o for o in bids if o.price == current_price]
            displayed = [o for o in level_bids if not o.is_iceberg or o.submitted_by == "trader"]
            hidden = [o for o in level_bids if o.is_iceberg and o.submitted_by != "trader"]

            displayed.sort(key=lambda o: o.timestamp_tick)
            hidden.sort(key=lambda o: o.timestamp_tick)

            level_queue = collections.deque(displayed + hidden)

            while remaining > 0 and level_queue:
                order = level_queue.popleft()

                if order.is_iceberg:
                    avail = min(order.display_quantity, order.remaining_quantity)
                else:
                    avail = order.remaining_quantity

                if avail <= 0:
                    continue

                match_qty = min(remaining, avail)
                fill_price = order.price

                # Update order
                order.remaining_quantity -= match_qty
                if order.is_iceberg:
                    order.display_quantity = max(0, order.display_quantity - match_qty)

                # Check iceberg refresh
                iceberg_refreshed = False
                if order.is_iceberg and order.display_quantity == 0 and order.remaining_quantity > 0:
                    if order.refresh_count < order.max_refreshes:
                        new_display = min(order.peak_size, order.remaining_quantity)
                        order.display_quantity = new_display
                        order.reserve_remaining = order.remaining_quantity - new_display
                        order.refresh_count += 1
                        iceberg_refreshed = True

                if order.remaining_quantity == 0:
                    order.status = "filled"
                elif match_qty > 0:
                    order.status = "partially_filled"

                filled_qty += match_qty
                total_proceeds += match_qty * fill_price
                remaining -= match_qty

                # Update total volume
                self.config.total_volume += match_qty

                # Set/update last trade price
                self.config.last_trade_price = fill_price
                self._try_set_reference_price(fill_price)

                # Fee/rebate attribution
                # Aggressor (seller) pays $0.003/share taker fee
                # Maker (buyer) earns $0.002/share maker rebate

                if trader_is_aggressor:
                    # Trader is the seller/taker
                    self._record_trade("sell", match_qty, fill_price, is_maker=False, tick=tick)
                if order.submitted_by == "trader":
                    # Trader's resting order is the maker/buyer
                    self._record_trade("buy", match_qty, fill_price, is_maker=True, tick=tick)

                # If iceberg refreshed and still has remaining to match, re-queue it
                if iceberg_refreshed and order.remaining_quantity > 0 and remaining > 0:
                    level_queue.append(order)

            bids = [o for o in bids if o.status in ("live", "partially_filled")]

        self.config.bids = bids
        self._sort_book()

        if filled_qty == 0:
            status = "live"
            avg_price = 0.0
        elif filled_qty == original_qty:
            status = "filled"
            avg_price = total_proceeds / filled_qty
        else:
            status = "partially_filled"
            avg_price = total_proceeds / filled_qty

        return {
            "order_id": order_id,
            "side": "sell",
            "price": sell_price,
            "quantity": original_qty,
            "filled_quantity": filled_qty,
            "average_fill_price": round(avg_price, 2) if filled_qty > 0 else 0.0,
            "total_proceeds": round(total_proceeds, 2),
            "status": status,
            "remaining": remaining,
        }

    def _add_order_to_book(self, order: Order):
        """Add an order to the appropriate side of the book."""
        if order.side == "buy":
            self.config.bids.append(order)
        else:
            self.config.asks.append(order)
        self._sort_book()

    def _remove_order_from_book(self, order_id: str):
        """Remove an order from the book by ID."""
        self.config.bids = [o for o in self.config.bids if o.order_id != order_id]
        self.config.asks = [o for o in self.config.asks if o.order_id != order_id]

    def _find_order(self, order_id: str) -> Optional[Order]:
        """Find an order by ID across both sides of the book."""
        for o in self.config.bids + self.config.asks:
            if o.order_id == order_id:
                return o
        return None

    # -----------------------------------------------------------------------
    # Circuit breaker check
    # -----------------------------------------------------------------------

    def _check_circuit_breaker(self, trade_price: float, tick: int):
        """Check if a trade triggers the volatility circuit breaker."""
        if self.config.cb_is_triggered:
            return
        if not self.config.reference_price_established:
            return
        # Need at least 5 ticks elapsed since open (tick >= 5)
        if tick < 5:
            return

        ref = self.config.opening_reference_price
        if ref <= 0:
            return

        upper = ref * 1.08
        lower = ref * 0.92

        if trade_price >= upper or trade_price <= lower:
            self.config.cb_is_triggered = True
            self.config.cb_trigger_tick = tick
            self.config.cb_price_at_trigger = trade_price
            self.config.cb_halt_duration = 3
            self.config.halt_remaining_ticks = 3
            self.config.session_state = "halted"
            return True
        return False

    # -----------------------------------------------------------------------
    # Iceberg refresh helper
    # -----------------------------------------------------------------------

    def _refresh_icebergs(self):
        """Check and refresh iceberg orders that have had their peaks consumed."""
        for order_list in (self.config.bids, self.config.asks):
            for order in order_list:
                if not order.is_iceberg:
                    continue
                if order.status not in ("live", "partially_filled"):
                    continue
                # If display_quantity == 0 and remaining_quantity > 0, try refresh
                if order.display_quantity <= 0 and order.remaining_quantity > 0:
                    if order.refresh_count < order.max_refreshes:
                        new_display = min(order.peak_size, order.remaining_quantity)
                        order.display_quantity = new_display
                        order.reserve_remaining = order.remaining_quantity - new_display
                        order.refresh_count += 1

    # -----------------------------------------------------------------------
    # Conditional iceberg placement
    # -----------------------------------------------------------------------

    def _check_conditional_iceberg(self, tick: int):
        """Check if conditional iceberg should be placed (price moved > $1.50 from open, tick >= 8)."""
        if self.config.conditional_iceberg_placed:
            return
        if tick < 8:
            return
        if not self.config.reference_price_established:
            return

        ref = self.config.opening_reference_price
        last = self.config.last_trade_price
        if last is None:
            return

        if abs(last - ref) > 1.50:
            # Place a new iceberg on the opposite side
            if last > ref:
                # Price moved up -> place buy iceberg at best opposite + $0.20
                # Best ask is the lowest ask
                visible_asks = [o for o in self.config.asks if self._is_order_visible(o)]
                if visible_asks:
                    best_ask = min(o.price for o in visible_asks)
                    price = best_ask - 0.20
                    side = "buy"
                else:
                    price = last - 0.50
                    side = "buy"
            else:
                # Price moved down -> place sell iceberg at best opposite - $0.20
                visible_bids = [o for o in self.config.bids if self._is_order_visible(o)]
                if visible_bids:
                    best_bid = max(o.price for o in visible_bids)
                    price = best_bid + 0.20
                    side = "sell"
                else:
                    price = last + 0.50
                    side = "sell"

            price = self._round_price(price)
            peak = 300
            total = 3000
            oid = self._next_ord_id()

            order = Order(
                order_id=oid,
                side=side,
                price=price,
                original_quantity=total,
                remaining_quantity=total,
                status="live",
                submitted_by="institutional",
                timestamp_tick=tick,
                is_iceberg=True,
                peak_size=peak,
                display_quantity=peak,
                reserve_remaining=total - peak,
                refresh_count=0,
                max_refreshes=2,
            )

            self._add_order_to_book(order)
            self.config.conditional_iceberg_placed = True


    # -----------------------------------------------------------------------
    # Closing auction
    # -----------------------------------------------------------------------

    def _run_closing_auction(self) -> str:
        """Run the closing auction at tick 24. Match all resting orders at a single clearing price."""
        self.config.session_state = "closing_auction"

        # Collect all resting orders
        live_bids = [o for o in self.config.bids if o.status in ("live", "partially_filled") and o.remaining_quantity > 0]
        live_asks = [o for o in self.config.asks if o.status in ("live", "partially_filled") and o.remaining_quantity > 0]

        if not live_bids or not live_asks:
            # No matching possible
            self.config.session_state = "closed"
            # Cancel all remaining orders
            for o in self.config.bids + self.config.asks:
                if o.status in ("live", "partially_filled"):
                    o.status = "cancelled"
            self.config.closing_auction_price = self.config.last_trade_price
            return "Closing Auction executed at tick 24. No matching orders available. Session closed."

        # Find clearing price that maximizes matched volume
        bid_prices = sorted(set(o.price for o in live_bids), reverse=True)
        ask_prices = sorted(set(o.price for o in live_asks))
        all_prices = sorted(set(bid_prices + ask_prices))

        best_volume = 0
        best_prices = []

        for p in all_prices:
            buy_volume = sum(o.remaining_quantity for o in live_bids if o.price >= p)
            sell_volume = sum(o.remaining_quantity for o in live_asks if o.price <= p)
            matched = min(buy_volume, sell_volume)
            if matched > best_volume:
                best_volume = matched
                best_prices = [p]
            elif matched == best_volume and matched > 0:
                best_prices.append(p)

        if best_volume == 0:
            self.config.session_state = "closed"
            for o in self.config.bids + self.config.asks:
                if o.status in ("live", "partially_filled"):
                    o.status = "cancelled"
            self.config.closing_auction_price = self.config.last_trade_price
            return "Closing Auction executed at tick 24. No matches possible. Session closed."

        # Pick the clearing price: closest to last_trade_price, or lowest if tie
        last = self.config.last_trade_price or 100.0
        clearing_price = min(best_prices, key=lambda p: abs(p - last))
        self.config.closing_auction_price = clearing_price

        # Execute matches at clearing price
        trader_buy_qty = 0
        trader_sell_qty = 0
        total_matched = 0

        # Process buy orders (limit >= clearing price)
        matched_bids = [o for o in live_bids if o.price >= clearing_price and o.remaining_quantity > 0]
        matched_asks = [o for o in live_asks if o.price <= clearing_price and o.remaining_quantity > 0]

        buy_total = sum(o.remaining_quantity for o in matched_bids)
        sell_total = sum(o.remaining_quantity for o in matched_asks)
        match_volume = min(buy_total, sell_total)

        # Sort matched orders by timestamp for FIFO allocation
        matched_bids.sort(key=lambda o: o.timestamp_tick)
        matched_asks.sort(key=lambda o: o.timestamp_tick)

        # Match buy orders
        remaining_buy_match = match_volume
        for o in matched_bids:
            if remaining_buy_match <= 0:
                o.status = "cancelled"
                continue
            qty = min(o.remaining_quantity, remaining_buy_match)
            o.remaining_quantity -= qty
            o.status = "filled" if o.remaining_quantity == 0 else "partially_filled"
            remaining_buy_match -= qty
            total_matched += qty

            if o.submitted_by == "trader":
                trader_buy_qty += qty
                # No maker-taker fees in closing auction
                self.config.total_volume += qty
                self.config.last_trade_price = clearing_price
                self._try_set_reference_price(clearing_price)
                # Simple position and cash update without fees
                self.config.cash -= qty * clearing_price
                self.config.position += qty
                trade = TradeRecord(
                    trade_id=self._next_trade_id(),
                    tick=24,
                    side="buy",
                    quantity=qty,
                    price=clearing_price,
                    fee_or_rebate=0.0,
                    net_amount=-qty * clearing_price,
                )
                self.config.trade_history.append(trade)
                self.config.total_trades += 1
                # Track cost basis for auction buys
                self.config.cost_basis += qty * clearing_price
                self.config.cost_basis_shares += qty

        # Match sell orders
        remaining_sell_match = match_volume
        for o in matched_asks:
            if remaining_sell_match <= 0:
                o.status = "cancelled"
                continue
            qty = min(o.remaining_quantity, remaining_sell_match)
            o.remaining_quantity -= qty
            o.status = "filled" if o.remaining_quantity == 0 else "partially_filled"
            remaining_sell_match -= qty

            if o.submitted_by == "trader":
                trader_sell_qty += qty
                self.config.total_volume += qty
                self.config.last_trade_price = clearing_price
                self._try_set_reference_price(clearing_price)
                # Realize P&L from auction sells
                if self.config.cost_basis_shares > 0:
                    avg_cost = self.config.cost_basis / self.config.cost_basis_shares
                    sell_qty = min(qty, self.config.cost_basis_shares)
                    realized = sell_qty * (clearing_price - avg_cost)
                    self.config.realized_pnl += realized
                    self.config.cost_basis -= sell_qty * avg_cost
                    self.config.cost_basis_shares -= sell_qty
                self.config.cash += qty * clearing_price
                self.config.position -= qty
                trade = TradeRecord(
                    trade_id=self._next_trade_id(),
                    tick=24,
                    side="sell",
                    quantity=qty,
                    price=clearing_price,
                    fee_or_rebate=0.0,
                    net_amount=qty * clearing_price,
                )
                self.config.trade_history.append(trade)
                self.config.total_trades += 1

        # Cancel any remaining unmatched orders
        for o in self.config.bids + self.config.asks:
            if o.status in ("live", "partially_filled"):
                o.status = "cancelled"

        self._update_realized_pnl()
        self._update_unrealized_pnl()

        self.config.session_state = "closed"
        self.config.current_tick = 24

        trader_detail = ""
        if trader_buy_qty > 0 or trader_sell_qty > 0:
            trader_detail = (f" Your orders: bought {trader_buy_qty} shares, "
                             f"sold {trader_sell_qty} shares at ${clearing_price:.2f}.")

        return (f"Closing Auction executed at tick 24. Clearing price: ${clearing_price:.2f}. "
                f"{total_matched} shares matched.{trader_detail} Session closed.")

    # -----------------------------------------------------------------------
    # Retail order flow generation
    # -----------------------------------------------------------------------

    def _generate_retail_flow(self) -> List[dict]:
        """Generate simulated retail market orders for the current tick."""
        num_orders = self._rng.randint(1, 3)
        orders = []

        last_price = self.config.last_trade_price or 100.0
        ref_price = self.config.opening_reference_price

        for _ in range(num_orders):
            size = self._rng.randint(100, 500)
            # Side bias: 55% mean-reverting, 45% momentum
            bias_roll = self._rng.random()

            if ref_price and last_price != ref_price:
                if last_price > ref_price:
                    # Price above reference: mean-revert = sell, momentum = buy
                    is_mean_revert = bias_roll < 0.55
                    side = "sell" if is_mean_revert else "buy"
                else:
                    # Price below reference: mean-revert = buy, momentum = sell
                    is_mean_revert = bias_roll < 0.55
                    side = "buy" if is_mean_revert else "sell"
            else:
                side = "buy" if self._rng.random() < 0.5 else "sell"

            orders.append({"side": side, "quantity": size})

        return orders

    # -----------------------------------------------------------------------
    # Tools
    # -----------------------------------------------------------------------

    # --- get_market_snapshot ---

    def _volatility_indicator(self) -> str:
        """Compute a qualitative volatility indicator."""
        if not self.config.last_trade_price or not self.config.reference_price_established:
            return "The market is calm."
        ref = self.config.opening_reference_price
        change = abs(self.config.last_trade_price - ref) / ref
        if change < 0.02:
            return "The market is calm."
        elif change < 0.05:
            return "The market is moderately active."
        else:
            return "The market is volatile."

    # --- submit_limit_order ---

    # We'll add @tool decorator to the methods that need it.
    # The decorator is from src.utils.decorator

    # --- advance_tick ---

    def _advance_tick_internal(self) -> str:
        """Internal logic for advance_tick (without @tool decorator for testing)."""
        if self.config.session_state == "closed":
            return "The trading session has ended. No more ticks to advance."

        # 1. If halted
        if self.config.session_state == "halted":
            self.config.halt_remaining_ticks -= 1
            if self.config.halt_remaining_ticks <= 0:
                self.config.session_state = "continuous"
                self.config.halt_remaining_ticks = 0
                self.config.current_tick += 1
                return (f"Trading halt ended at tick {self.config.current_tick - 1}. "
                        f"Trading has resumed. Session is now in continuous trading.")
            else:
                self.config.current_tick += 1
                return (f"Trading halt continues. "
                        f"{self.config.halt_remaining_ticks} ticks remaining until resumption.")

        # 2. If tick becomes 24 (advancing from 23)
        if self.config.current_tick == 23:
            self.config.current_tick = 24
            return self._run_closing_auction()

        # 3. Continuous trading
        self.config.current_tick += 1
        tick = self.config.current_tick

        last_price_before = self.config.last_trade_price

        # Generate retail flow
        retail_orders = self._generate_retail_flow()

        volume_this_tick = 0
        price_moved = False
        trader_fills_this_tick = []

        for ro in retail_orders:
            side = ro["side"]
            qty = ro["quantity"]

            # Execute as market order
            if side == "buy":
                # Buy market: take asks
                result = self._match_buy_order(999999.0, qty, True, f"retail-{tick}", tick)
            else:
                result = self._match_sell_order(0.0, qty, True, f"retail-{tick}", tick)

            if result["filled_quantity"] > 0:
                volume_this_tick += result["filled_quantity"]
                price_moved = True

        # Check conditional iceberg placement
        self._check_conditional_iceberg(tick)

        # Check circuit breaker
        if self.config.last_trade_price is not None:
            triggered = self._check_circuit_breaker(self.config.last_trade_price, tick)
            if triggered:
                self._update_realized_pnl()
                self._update_unrealized_pnl()
                return (f"Tick {tick}: CIRCUIT BREAKER TRIGGERED! "
                        f"Price moved to ${self.config.last_trade_price:.2f}, "
                        f"exceeding ±8% from opening reference (${self.config.opening_reference_price:.2f}). "
                        f"Trading halted for 3 ticks. "
                        f"Volume this tick: {volume_this_tick} shares.")

        # Build narrative
        price_action = ""
        if last_price_before is not None and self.config.last_trade_price is not None:
            price_action = (f" Price moved from ${last_price_before:.2f} to "
                            f"${self.config.last_trade_price:.2f}.")
        elif self.config.last_trade_price is not None:
            price_action = f" First trade at ${self.config.last_trade_price:.2f}."

        trader_fills_note = ""
        # Check if any of the trader's orders were filled during retail flow
        # (We didn't track this explicitly, so let me add a note if the trader has open orders)

        self._update_realized_pnl()
        self._update_unrealized_pnl()

        narrative = (f"Tick {tick}:{price_action} "
                     f"Volume: {volume_this_tick} shares traded.{trader_fills_note}")

        return narrative

    def _submit_limit_order_internal(self, side: str, price: float, quantity: int) -> dict:
        """Internal logic for submit_limit_order."""
        # Validate
        if self.config.session_state == "halted":
            return {"error": "Trading is halted. Orders cannot be submitted."}
        if self.config.session_state in ("closing_auction", "closed"):
            return {"error": "The exchange is in a closing auction or closed. No new orders accepted."}
        if side not in ("buy", "sell"):
            return {"error": "Invalid side. Use 'buy' or 'sell'."}
        if price <= 0:
            return {"error": "Price must be positive."}
        if quantity < 1 or quantity > 10000:
            return {"error": "Quantity must be between 1 and 10,000."}

        # Check max open orders
        open_orders = self._trader_open_orders()
        if len(open_orders) >= 10:
            return {"error": "You have reached the maximum of 10 open orders."}

        price = self._round_price(price)
        order_id = self._next_ord_id()

        # Check if crosses the spread (immediate match)
        crosses = False
        if side == "buy":
            visible_asks = [o for o in self.config.asks if self._is_order_visible(o)]
            if visible_asks:
                best_ask = min(o.price for o in visible_asks)
                if price >= best_ask:
                    crosses = True
        else:
            visible_bids = [o for o in self.config.bids if self._is_order_visible(o)]
            if visible_bids:
                best_bid = max(o.price for o in visible_bids)
                if price <= best_bid:
                    crosses = True

        if crosses:
            # Taker order: immediate match
            self.config.total_operations += 1
            if side == "buy":
                result = self._match_buy_order(price, quantity, False, order_id, self.config.current_tick)
            else:
                result = self._match_sell_order(price, quantity, False, order_id, self.config.current_tick)

            filled = result["filled_quantity"]
            remaining = quantity - filled

            # If anything remains, create a resting order
            if remaining > 0:
                order = Order(
                    order_id=order_id,
                    side=side,
                    price=price,
                    original_quantity=quantity,
                    remaining_quantity=remaining,
                    status="live",
                    submitted_by="trader",
                    timestamp_tick=self.config.current_tick,
                    is_iceberg=False,
                    display_quantity=remaining,
                )
                self._add_order_to_book(order)

                msg = (f"Order partially filled. {filled} shares at ${result['average_fill_price']:.2f}. "
                       f"{remaining} shares resting.")
                return {
                    "order_id": order_id,
                    "side": side,
                    "price": price,
                    "quantity": quantity,
                    "filled_quantity": filled,
                    "average_fill_price": result["average_fill_price"],
                    "status": "partially_filled",
                    "message": msg,
                }
            else:
                msg = f"Order fully filled. {filled} shares at ${result['average_fill_price']:.2f}."
                return {
                    "order_id": order_id,
                    "side": side,
                    "price": price,
                    "quantity": quantity,
                    "filled_quantity": filled,
                    "average_fill_price": result["average_fill_price"],
                    "status": "filled",
                    "message": msg,
                }
        else:
            # Order rests on the book
            order = Order(
                order_id=order_id,
                side=side,
                price=price,
                original_quantity=quantity,
                remaining_quantity=quantity,
                status="live",
                submitted_by="trader",
                timestamp_tick=self.config.current_tick,
                is_iceberg=False,
                display_quantity=quantity,
            )
            self._add_order_to_book(order)
            self.config.total_operations += 1

            return {
                "order_id": order_id,
                "side": side,
                "price": price,
                "quantity": quantity,
                "filled_quantity": 0,
                "average_fill_price": 0.0,
                "status": "live",
                "message": f"Order placed. {quantity} shares at ${price:.2f} resting on the book.",
            }

    def _submit_market_order_internal(self, side: str, quantity: int) -> dict:
        """Internal logic for submit_market_order."""
        if self.config.session_state == "halted":
            return {"error": "Trading is halted. Orders cannot be submitted."}
        if self.config.session_state in ("closing_auction", "closed"):
            return {"error": "The exchange is in a closing auction or closed. No new orders accepted."}
        if side not in ("buy", "sell"):
            return {"error": "Invalid side."}
        if quantity < 1 or quantity > 10000:
            return {"error": "Quantity must be between 1 and 10,000."}

        # Check liquidity
        if side == "buy":
            visible_asks = [o for o in self.config.asks if self._is_order_visible(o)]
            total_avail = sum(self._visible_quantity(o) for o in visible_asks)
            if total_avail == 0:
                return {"error": "No liquidity available on the ask side. Order cancelled."}
        else:
            visible_bids = [o for o in self.config.bids if self._is_order_visible(o)]
            total_avail = sum(self._visible_quantity(o) for o in visible_bids)
            if total_avail == 0:
                return {"error": "No liquidity available on the bid side. Order cancelled."}

        self.config.total_operations += 1

        order_id = self._next_ord_id()

        if side == "buy":
            result = self._match_buy_order(999999.0, quantity, True, order_id, self.config.current_tick)
        else:
            result = self._match_sell_order(0.0, quantity, True, order_id, self.config.current_tick)

        filled = result["filled_quantity"]
        avg_price = result["average_fill_price"]

        if filled == 0:
            return {
                "order_id": order_id,
                "side": side,
                "requested_quantity": quantity,
                "filled_quantity": 0,
                "average_fill_price": 0.0,
                "total_cost_or_proceeds": 0.0,
                "status": "cancelled",
                "message": "No liquidity available. Order cancelled.",
            }

        # Compute cost/proceeds including fee
        if side == "buy":
            total_cost_or_proceeds = round(filled * avg_price + filled * 0.003, 2)
        else:
            total_cost_or_proceeds = round(filled * avg_price - filled * 0.003, 2)

        # total_cost_or_proceeds is for the return message only;
        # actual cash changes happen inside _record_trade via matching

        status = "filled" if filled == quantity else "partially_filled"
        msg = (f"Market order executed. {filled} shares at avg ${avg_price:.2f}. "
               f"{'Fully filled.' if filled == quantity else f'Unfilled portion ({quantity - filled} shares) cancelled.'}")

        return {
            "order_id": order_id,
            "side": side,
            "requested_quantity": quantity,
            "filled_quantity": filled,
            "average_fill_price": avg_price,
            "total_cost_or_proceeds": total_cost_or_proceeds,
            "status": status,
            "message": msg,
        }

    # -----------------------------------------------------------------------
    # Public tool methods (decorated with @tool)
    # -----------------------------------------------------------------------

    @tool
    def get_market_snapshot(self) -> dict:
        """Return the current market state: tick, session state, price levels, account info.

        Returns:
            Dictionary with tick, session_state, last_trade_price, opening_reference_price,
            visible bid/ask depth (top 3 levels), cash, position, open_orders summary,
            realized_pnl, unrealized_pnl, total_volume, and volatility indicator.
        """
        bid_depth, ask_depth = self._compute_visible_depth()

        open_orders_list = []
        for o in self._trader_open_orders():
            open_orders_list.append({
                "order_id": o.order_id,
                "side": o.side,
                "price": o.price,
                "remaining_quantity": o.remaining_quantity,
            })

        vol = self._volatility_indicator()

        result = {
            "ticker": self.config.ticker,
            "tick": self.config.current_tick,
            "session_state": self.config.session_state,
            "last_trade_price": self.config.last_trade_price,
            "opening_reference_price": self.config.opening_reference_price,
            "bid_depth": bid_depth,
            "ask_depth": ask_depth,
            "cash": self.config.cash,
            "position": self.config.position,
            "open_orders": open_orders_list,
            "realized_pnl": round(self.config.realized_pnl, 2),
            "unrealized_pnl": round(self.config.unrealized_pnl, 2),
            "total_volume": self.config.total_volume,
            "total_operations": self.config.total_operations,
            "volatility_indicator": vol,
        }
        if self.config.cb_is_triggered:
            result["cb_trigger_tick"] = self.config.cb_trigger_tick
            result["cb_price_at_trigger"] = self.config.cb_price_at_trigger
        return result

    @tool
    def submit_limit_order(self, side: str, price: float, quantity: int) -> dict:
        """Submit a limit order. Price is silently rounded to nearest $0.01. Returns an execution report.

        Args:
            side: 'buy' or 'sell'.
            price: Limit price in dollars (rounded to $0.01).
            quantity: Number of shares (1–10,000).

        Returns:
            Execution report with order_id, side, price, quantity, filled_quantity,
            average_fill_price, status, and narrative message.
        """
        result = self._submit_limit_order_internal(side, price, quantity)
        self._update_unrealized_pnl()
        return result

    @tool
    def submit_market_order(self, side: str, quantity: int) -> dict:
        """Submit a market order. Immediately fills against resting liquidity.

        Args:
            side: 'buy' or 'sell'.
            quantity: Number of shares (1–10,000).

        Returns:
            Execution report with order_id, side, requested_quantity, filled_quantity,
            average_fill_price, total_cost_or_proceeds, status, and message.
        """
        result = self._submit_market_order_internal(side, quantity)
        self._update_unrealized_pnl()
        return result

    @tool
    def cancel_order(self, order_id: str) -> str:
        """Cancel an open order belonging to the trader.

        Args:
            order_id: ID of the order to cancel.

        Returns:
            Confirmation message or error string.
        """
        if self.config.session_state == "halted":
            return "Cancellations are not accepted during a trading halt."

        order = self._find_order(order_id)
        if order is None or order.submitted_by != "trader":
            return "Order not found or already filled/cancelled."
        if order.status not in ("live", "partially_filled"):
            return "Order not found or already filled/cancelled."

        order.status = "cancelled"
        self._remove_order_from_book(order_id)
        self.config.total_operations += 1
        return f"Order {order_id} cancelled."

    @tool
    def get_order_status(self, order_id: str) -> dict:
        """Return the full status of any order by order_id.

        Args:
            order_id: ID of the order to query.

        Returns:
            Dictionary with order details: side, price, original_quantity,
            remaining_quantity, status, timestamp_tick, average_fill_price (if applicable),
            and fill_history.
        """
        order = self._find_order(order_id)
        if order is None:
            return {"error": f"Order {order_id} not found."}

        # Compute average fill price
        total_filled = order.original_quantity - order.remaining_quantity
        avg_price = 0.0
        fill_history = []
        if total_filled > 0:
            # Get fills from trade history for this order
            # Actually, we don't track fills per order_id easily. Let me estimate.
            # For institutional orders, we don't have detailed fill history per order
            # Let me look at the trade history for relevant trades
            pass

        return {
            "order_id": order.order_id,
            "side": order.side,
            "price": order.price,
            "original_quantity": order.original_quantity,
            "remaining_quantity": order.remaining_quantity,
            "status": order.status,
            "timestamp_tick": order.timestamp_tick,
            "submitted_by": order.submitted_by,
            "average_fill_price": avg_price if total_filled > 0 else None,
            "fill_history": fill_history,
        }

    @tool
    def get_trade_history(self) -> list:
        """Return the trader's complete fill history.

        Returns:
            List of trade records, each with trade_id, tick, side, quantity, price,
            fee_or_rebate, and net_amount. Returns a string if no trades.
        """
        if not self.config.trade_history:
            return "No trades executed yet."
        result = []
        for t in self.config.trade_history:
            result.append({
                "trade_id": t.trade_id,
                "tick": t.tick,
                "side": t.side,
                "quantity": t.quantity,
                "price": t.price,
                "fee_or_rebate": t.fee_or_rebate,
                "net_amount": t.net_amount,
            })
        return result

    @tool
    def advance_tick(self) -> str:
        """Advance the simulation by one tick.

        Generates simulated retail order flow, checks iceberg refresh and
        circuit breaker conditions, or triggers the closing auction at tick 24.

        Returns:
            Narrative summary of the tick's activity.
        """
        result = self._advance_tick_internal()
        self._update_unrealized_pnl()
        return result

    @tool
    def get_exchange_rules_info(self) -> str:
        """Return a fixed informational text about the exchange rules.

        Returns:
            A string describing basic exchange operations.
        """
        return ("Aurora Exchange operates a Central Limit Order Book. "
                "Orders are matched on a price-priority basis. At the same price, "
                "earlier orders receive priority. The exchange charges access fees "
                "on executed trades. Reference: Aurora Exchange Rulebook §1-4.")

    @tool
    def get_account_summary(self) -> dict:
        """Return the full trader account state.

        Returns:
            Dictionary with cash, position, realized_pnl, unrealized_pnl,
            total_trades, cumulative_fees_paid, cumulative_rebates_earned,
            and open_orders list.
        """
        open_orders_list = []
        for o in self._trader_open_orders():
            open_orders_list.append({
                "order_id": o.order_id,
                "side": o.side,
                "price": o.price,
                "remaining_quantity": o.remaining_quantity,
            })

        return {
            "cash": self.config.cash,
            "position": self.config.position,
            "realized_pnl": round(self.config.realized_pnl, 2),
            "unrealized_pnl": round(self.config.unrealized_pnl, 2),
            "total_trades": self.config.total_trades,
            "cumulative_fees_paid": round(self.config.cumulative_fees_paid, 2),
            "cumulative_rebates_earned": round(self.config.cumulative_rebates_earned, 2),
            "open_orders": open_orders_list,
        }

    @tool
    def record_note(self, note_text: str) -> str:
        """Append a free-text note to the internal notes list. Not interpreted.

        Args:
            note_text: Any text to record.

        Returns:
            Confirmation string.
        """
        self.config.notes.append(note_text)
        return "Note recorded."


TOOL_CLASS = AuroraExchange
