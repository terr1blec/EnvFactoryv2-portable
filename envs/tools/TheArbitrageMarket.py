from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Tuple
from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

class IcebergOrder(BaseModel):
    """An iceberg order with a visible portion and a hidden reserve."""
    order_id: int = Field(..., ge=0, description="Unique order ID")
    side: str = Field(..., pattern="^(buy|sell)$", description="Order side: buy or sell")
    price: float = Field(..., ge=0, description="Limit price")
    visible_size: int = Field(default=0, ge=0, description="Currently visible quantity")
    hidden_size: int = Field(default=0, ge=0, description="Hidden reserve quantity")
    peak_size: int = Field(default=0, ge=0, description="Maximum visible portion per peak")
    total_quantity: int = Field(default=0, ge=0, description="Original total quantity")
    filled_quantity: int = Field(default=0, ge=0, description="Quantity already filled")
    venue: str = Field(..., description="Venue where the order lives")
    security: str = Field(..., description="Security symbol")


class Level(BaseModel):
    """A price level in the order book (combined visible + hidden)."""
    price: float = Field(..., ge=0, description="Price level")
    total_volume: int = Field(default=0, ge=0, description="Total volume at this level")
    order_ids: List[int] = Field(default=[], description="IDs of orders at this level")


class OrderBookSide(BaseModel):
    """One side (bids or asks) of an order book for a venue/security pair."""
    levels: List[Level] = Field(default=[], description="Price levels, sorted best-first")


class OrderBook(BaseModel):
    """Full order book for one security on one venue."""
    bids: OrderBookSide = Field(default_factory=OrderBookSide, description="Buy-side levels")
    asks: OrderBookSide = Field(default_factory=OrderBookSide, description="Sell-side levels")


class VenueState(BaseModel):
    """State for a single trading venue."""
    name: str = Field(..., description="Venue name")
    maker_fee: float = Field(default=0.0, ge=0, exclude=True, description="Maker rebate (negative) or fee")
    taker_fee: float = Field(default=0.002, ge=0, exclude=True, description="Taker fee as decimal")
    latency_ms: float = Field(default=0.0, ge=0, exclude=True, description="One-way latency in milliseconds")
    order_books: Dict[str, OrderBook] = Field(default={}, description="Order book per security")


class SecurityState(BaseModel):
    """Reference data for a security."""
    symbol: str = Field(..., description="Ticker symbol")
    name: str = Field(default="", description="Full name")


class ImpactRecord(BaseModel):
    """Tracks the cumulative order-flow imbalance for square-root price impact."""
    cum_buy_volume: float = Field(default=0.0, ge=0, description="Cumulative buy-side notional")
    cum_sell_volume: float = Field(default=0.0, ge=0, description="Cumulative sell-side notional")
    last_update_time: str = Field(default="", description="Time of last update")
    current_impact_bps: float = Field(default=0.0, description="Current price impact in basis points")


class ArbitrageOpportunity(BaseModel):
    """Record of a detected arbitrage opportunity."""
    security: str = Field(..., description="Security symbol")
    buy_venue: str = Field(..., description="Venue to buy on")
    sell_venue: str = Field(..., description="Venue to sell on")
    buy_price: float = Field(..., ge=0, description="Best ask on buy venue")
    sell_price: float = Field(..., ge=0, description="Best bid on sell venue")
    spread_bps: float = Field(0.0, description="Gross spread in basis points")
    net_spread_bps: float = Field(0.0, description="Net spread after fees in basis points")
    max_volume: int = Field(0, ge=0, description="Maximum tradeable volume")


class TheArbitrageMarketState(BaseModel):
    """Top-level state model for the arbitrage market simulation."""
    current_time: str = Field(default="2024-01-01T09:30:00Z", description="Current simulation time")
    next_order_id: int = Field(default=1, ge=1, description="Auto-incrementing order ID counter")

    venues: Dict[str, VenueState] = Field(default={}, description="Venue states keyed by name")
    securities: Dict[str, SecurityState] = Field(default={}, description="Security reference data keyed by symbol")

    orders: Dict[int, IcebergOrder] = Field(default={}, description="All orders keyed by order ID")

    impact_map: Dict[str, Dict[str, ImpactRecord]] = Field(
        default={},
        description="Impact records keyed by [venue][security]"
    )
    impact_scale: float = Field(
        default=0.01,
        ge=0,
        description="Square-root price impact scaling factor"
    )


    # Predefined venue and security sets
    VENUE_NAMES: List[str] = Field(
        default=["Alpha", "Beta", "Gamma"],
        exclude=True,
        description="Ordered list of venue names"
    )
    SECURITY_SYMBOLS: List[str] = Field(
        default=["TEC", "GRN", "STB"],
        exclude=True,
        description="List of available security symbols"
    )


DATABASE_SCHEMA = [IcebergOrder, Level, OrderBookSide, OrderBook, VenueState,
                   SecurityState, ImpactRecord, ArbitrageOpportunity,
                   TheArbitrageMarketState]

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
IMPACT_DECAY_HALFLIFE = 5  # Used in _apply_price_impact for exponential decay


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class TheArbitrageMarket:
    """Multi-exchange market microstructure simulation with iceberg orders,
    latency differentials, cross-exchange arbitrage, and square-root price impact.
    """

    def __init__(self, config: dict):
        self.config = TheArbitrageMarketState(**config)

        # Initialize default venues if missing
        if not self.config.venues:
            for vname in self.config.VENUE_NAMES:
                self.config.venues[vname] = VenueState(
                    name=vname,
                    maker_fee=0.0,
                    taker_fee=0.002,
                    latency_ms={"Alpha": 0.5, "Beta": 2.0, "Gamma": 5.0}.get(vname, 1.0),
                    order_books={sym: OrderBook() for sym in self.config.SECURITY_SYMBOLS}
                )

        # Initialize default securities if missing
        if not self.config.securities:
            names = {"TEC": "TechCorp", "GRN": "GreenEnergy", "STB": "StableFund"}
            for sym in self.config.SECURITY_SYMBOLS:
                self.config.securities[sym] = SecurityState(symbol=sym, name=names.get(sym, sym))

        # Initialize impact records for every venue/security pair
        if not self.config.impact_map:
            for vname in self.config.VENUE_NAMES:
                self.config.impact_map[vname] = {}
                for sym in self.config.SECURITY_SYMBOLS:
                    self.config.impact_map[vname][sym] = ImpactRecord(
                        last_update_time=self.config.current_time
                    )

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _best_price(self, venue: str, security: str, side: str) -> Optional[float]:
        """Return the best price for a side (bids or asks) on a venue/security."""
        ob = self.config.venues[venue].order_books[security]
        levels = ob.bids.levels if side == "buy" else ob.asks.levels
        if not levels:
            return None
        return levels[0].price

    def _total_volume_at_price(self, venue: str, security: str, side: str, price: float) -> int:
        """Return total volume at a given price level."""
        ob = self.config.venues[venue].order_books[security]
        levels = ob.bids.levels if side == "buy" else ob.asks.levels
        for lvl in levels:
            if abs(lvl.price - price) < 1e-9:
                return lvl.total_volume
        return 0

    def _rebuild_levels(self, venue: str, security: str, side: str) -> None:
        """Rebuild price levels from orders for a given side."""
        ob = self.config.venues[venue].order_books[security]
        target_side = ob.bids if side == "buy" else ob.asks

        # Collect all prices and volumes
        price_map: Dict[float, Dict] = {}
        for oid, order in self.config.orders.items():
            if order.venue == venue and order.security == security and order.side == side:
                remaining = order.visible_size + order.hidden_size
                if remaining > 0:
                    if order.price not in price_map:
                        price_map[order.price] = {"price": order.price, "total_volume": 0, "order_ids": []}
                    price_map[order.price]["total_volume"] += remaining
                    price_map[order.price]["order_ids"].append(oid)

        # Sort: bids descending, asks ascending
        reverse_sort = (side == "buy")
        sorted_prices = sorted(price_map.keys(), reverse=reverse_sort)

        levels = []
        for p in sorted_prices:
            levels.append(Level(**price_map[p]))

        target_side.levels = levels


    def _net_latency(self, venue_a: str, venue_b: str) -> float:
        """Return the effective round-trip latency between two venues."""
        return (
            self.config.venues[venue_a].latency_ms +
            self.config.venues[venue_b].latency_ms
        )

    def _apply_price_impact(self, venue: str, security: str, side: str,
                            volume: int, price: float) -> float:
        """Apply square-root price impact and decay, returning the adjusted price.

        Impact follows: impact_bps = impact_scale * sqrt(cum_imbalance)
        where cum_imbalance is the cumulative net notional in the direction of trade.
        Impact decays exponentially with each event (half-life = IMPACT_DECAY_HALFLIFE).
        """
        rec = self.config.impact_map[venue][security]
        notional = volume * price

        # --- Decay the existing impact ---
        # We model decay as: impact *= 0.5 ** (1 / half-life) per event
        decay_factor = 0.5 ** (1.0 / IMPACT_DECAY_HALFLIFE)
        rec.current_impact_bps *= decay_factor
        rec.cum_buy_volume *= decay_factor
        rec.cum_sell_volume *= decay_factor

        # --- Add the new flow ---
        if side == "buy":
            rec.cum_buy_volume += notional
        else:
            rec.cum_sell_volume += notional

        net_flow = rec.cum_buy_volume - rec.cum_sell_volume
        raw_impact_bps = self.config.impact_scale * (abs(net_flow) ** 0.5)

        # Direction: buys push price up, sells push price down
        direction = 1.0 if net_flow >= 0 else -1.0
        rec.current_impact_bps = direction * raw_impact_bps

        # Adjust the price: for buys we pay more (add impact), for sells we receive less (subtract)
        adjusted_price = price * (1.0 + rec.current_impact_bps / 10000.0)
        return adjusted_price

    def _melt_iceberg(self, order_id: int) -> None:
        """Replenish the visible portion of an iceberg order if hidden reserve exists."""
        order = self.config.orders[order_id]
        if order.hidden_size > 0 and order.visible_size < order.peak_size:
            needed = order.peak_size - order.visible_size
            replenish = min(needed, order.hidden_size)
            order.visible_size += replenish
            order.hidden_size -= replenish

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def place_iceberg_order(self, venue: str, security: str, side: str,
                            price: float, total_quantity: int,
                            peak_size: int) -> dict:
        """Place an iceberg (reserve) order on a venue.

        Only the peak_size portion is visible; the rest is hidden until
        the visible portion is filled.

        Args:
            venue: Venue name (Alpha, Beta, or Gamma).
            security: Security symbol (TEC, GRN, or STB).
            side: 'buy' or 'sell'.
            price: Limit price.
            total_quantity: Total quantity to trade.
            peak_size: Maximum visible quantity at any time.

        Returns:
            Dictionary with order_id, venue, security, side, price,
            visible_size, and hidden_size.
        """
        if venue not in self.config.venues:
            raise ValueError(f"Unknown venue: {venue}")
        if security not in self.config.securities:
            raise ValueError(f"Unknown security: {security}")
        if side not in ("buy", "sell"):
            raise ValueError("side must be 'buy' or 'sell'")
        if total_quantity <= 0:
            raise ValueError("total_quantity must be positive")
        if peak_size <= 0:
            raise ValueError("peak_size must be positive")
        if price < 0:
            raise ValueError("price must be non-negative")

        visible = min(peak_size, total_quantity)
        hidden = total_quantity - visible

        oid = self.config.next_order_id
        self.config.next_order_id += 1

        order = IcebergOrder(
            order_id=oid,
            side=side,
            price=price,
            visible_size=visible,
            hidden_size=hidden,
            peak_size=peak_size,
            total_quantity=total_quantity,
            filled_quantity=0,
            venue=venue,
            security=security,
        )
        self.config.orders[oid] = order
        self._rebuild_levels(venue, security, side)

        return {
            "order_id": oid,
            "venue": venue,
            "security": security,
            "side": side,
            "price": price,
            "visible_size": visible,
            "hidden_size": hidden,
        }

    @tool
    def cancel_order(self, order_id: int) -> dict:
        """Cancel a resting order and remove it from the book.

        Args:
            order_id: The unique ID of the order to cancel.

        Returns:
            Dictionary confirming cancellation with the order_id and
            remaining quantity (visible+hidden) that was removed.
        """
        if order_id not in self.config.orders:
            raise ValueError(f"Order {order_id} not found")

        order = self.config.orders[order_id]
        remaining = order.visible_size + order.hidden_size
        venue = order.venue
        security = order.security
        side = order.side

        del self.config.orders[order_id]
        self._rebuild_levels(venue, security, side)

        return {
            "order_id": order_id,
            "cancelled": True,
            "remaining_quantity": remaining,
        }

    @tool
    def execute_trade(self, taker_venue: str, maker_venue: str,
                      security: str, side: str, volume: int) -> dict:
        """Execute a trade where the taker hits a resting order on a venue.

        Supports cross-venue execution (arbitrage) by converting the
        maker_venue order and applying venue-specific fees and latency.

        Args:
            taker_venue: Venue initiating the trade.
            maker_venue: Venue where the resting order resides.
            security: Security symbol.
            side: 'buy' or 'sell' from the taker's perspective.
            volume: Number of units to trade.

        Returns:
            Dictionary with execution details including price, fees,
            impact-adjusted price, and net cash flow.
        """
        if maker_venue not in self.config.venues:
            raise ValueError(f"Unknown maker venue: {maker_venue}")
        if taker_venue not in self.config.venues:
            raise ValueError(f"Unknown taker venue: {taker_venue}")
        if security not in self.config.securities:
            raise ValueError(f"Unknown security: {security}")
        if volume <= 0:
            raise ValueError("volume must be positive")

        # Determine which side of the book we're taking
        maker_side = "sell" if side == "buy" else "buy"

        ob = self.config.venues[maker_venue].order_books[security]
        levels = ob.asks.levels if side == "buy" else ob.bids.levels

        if not levels:
            raise ValueError(f"No resting liquidity for {side} on {maker_venue}/{security}")

        # Best price
        best_level = levels[0]
        exec_price = best_level.price

        # Find orders at this price level and fill them
        remaining_volume = volume
        total_filled = 0
        total_cost = 0.0
        filled_order_ids = []

        orders_at_price = sorted(best_level.order_ids)
        for oid in orders_at_price:
            if remaining_volume <= 0:
                break
            order = self.config.orders.get(oid)
            if order is None:
                continue

            available = order.visible_size + order.hidden_size
            if available <= 0:
                continue

            fill = min(remaining_volume, available)
            # Take from visible first, then hidden
            if fill <= order.visible_size:
                order.visible_size -= fill
            else:
                remaining_visible_fill = fill - order.visible_size
                order.visible_size = 0
                order.hidden_size -= remaining_visible_fill

            order.filled_quantity += fill
            remaining_volume -= fill
            total_filled += fill
            total_cost += fill * exec_price
            filled_order_ids.append(oid)

            # Melt iceberg: replenish visible from hidden
            self._melt_iceberg(oid)

            # If order fully filled, remove it
            if order.filled_quantity >= order.total_quantity:
                del self.config.orders[oid]

        if total_filled == 0:
            raise ValueError("Could not fill any volume")

        # Apply price impact at the maker venue
        adjusted_price = self._apply_price_impact(
            maker_venue, security, side, total_filled, exec_price
        )

        # Rebuild levels
        self._rebuild_levels(maker_venue, security, maker_side)

        # Compute fees
        # Taker pays taker_fee on taker_venue, maker pays maker_fee on maker_venue
        notional = total_filled * exec_price
        taker_fee_cost = notional * self.config.venues[taker_venue].taker_fee
        maker_fee_cost = notional * self.config.venues[maker_venue].maker_fee

        # Net cash depends on trade side
        if side == "buy":
            # Taker buys: pays notional + taker fee; maker sells: receives notional - maker fee
            taker_net = -(notional + taker_fee_cost)
            maker_net = notional - maker_fee_cost
        else:
            # Taker sells: receives notional - taker fee; maker buys: pays notional + maker fee
            taker_net = notional - taker_fee_cost
            maker_net = -(notional + maker_fee_cost)

        # Round-trip latency (internal, not exposed)
        _ = self._net_latency(taker_venue, maker_venue)

        return {
            "taker_venue": taker_venue,
            "maker_venue": maker_venue,
            "security": security,
            "side": side,
            "volume": total_filled,
            "price": exec_price,
            "impact_adjusted_price": round(adjusted_price, 6),
            "notional": notional,
            "taker_net_cash": round(taker_net, 4),
            "maker_net_cash": round(maker_net, 4),
            "filled_order_ids": filled_order_ids,
        }

    @tool
    def check_arbitrage(self, security: str) -> dict:
        """Scan all venue pairs for cross-exchange arbitrage opportunities.

        Compares best bid and ask across venues, accounting for fees and latency.

        Args:
            security: Security symbol to scan.

        Returns:
            Dictionary with a list of arbitrage opportunities found, each
            containing venue pair, prices, spreads, and max volume.
        """
        if security not in self.config.securities:
            raise ValueError(f"Unknown security: {security}")

        # Collect best bids and asks per venue
        venue_bids: Dict[str, Tuple[Optional[float], Optional[int]]] = {}
        venue_asks: Dict[str, Tuple[Optional[float], Optional[int]]] = {}

        for vname in self.config.VENUE_NAMES:
            bid_price = self._best_price(vname, security, "buy")
            ask_price = self._best_price(vname, security, "sell")
            bid_vol = 0
            ask_vol = 0
            if bid_price is not None:
                bid_vol = self._total_volume_at_price(vname, security, "buy", bid_price)
            if ask_price is not None:
                ask_vol = self._total_volume_at_price(vname, security, "sell", ask_price)
            venue_bids[vname] = (bid_price, bid_vol)
            venue_asks[vname] = (ask_price, ask_vol)

        opportunities = []

        for buy_v in self.config.VENUE_NAMES:
            ask_price, ask_vol = venue_asks[buy_v]
            if ask_price is None or ask_vol == 0:
                continue
            for sell_v in self.config.VENUE_NAMES:
                if buy_v == sell_v:
                    continue
                bid_price, bid_vol = venue_bids[sell_v]
                if bid_price is None or bid_vol == 0:
                    continue

                # Gross spread
                gross_spread_bps = ((bid_price - ask_price) / ask_price) * 10000
                if gross_spread_bps <= 0:
                    continue

                # Net spread after fees
                buy_taker_fee = self.config.venues[buy_v].taker_fee
                sell_taker_fee = self.config.venues[sell_v].taker_fee
                net_spread_bps = gross_spread_bps - (buy_taker_fee + sell_taker_fee) * 10000

                if net_spread_bps <= 0:
                    continue

                max_vol = min(ask_vol, bid_vol)

                opp = ArbitrageOpportunity(
                    security=security,
                    buy_venue=buy_v,
                    sell_venue=sell_v,
                    buy_price=ask_price,
                    sell_price=bid_price,
                    spread_bps=round(gross_spread_bps, 4),
                    net_spread_bps=round(net_spread_bps, 4),
                    max_volume=max_vol,
                )
                opportunities.append(opp)

        # Sort deterministically
        opportunities.sort(key=lambda o: (o.buy_venue, o.sell_venue))

        return {
            "security": security,
            "opportunities": [
                {
                    "buy_venue": o.buy_venue,
                    "sell_venue": o.sell_venue,
                    "buy_price": o.buy_price,
                    "sell_price": o.sell_price,
                    "spread_bps": o.spread_bps,
                    "net_spread_bps": o.net_spread_bps,
                    "max_volume": o.max_volume,
                }
                for o in opportunities
            ],
            "num_opportunities": len(opportunities),
        }


TOOL_CLASS = TheArbitrageMarket
