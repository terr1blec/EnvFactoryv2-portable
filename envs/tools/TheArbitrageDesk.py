from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Union

from src.utils.decorator import tool


# Database Schema
class Position(BaseModel):
    """An open forex position."""
    position_id: str = Field(..., description="Unique position identifier")
    pair: str = Field(..., description="Currency pair (e.g. EUR/USD)")
    direction: str = Field(..., description="Long or short")
    volume: float = Field(..., ge=0, description="Volume in lots")
    entry_price: float = Field(..., ge=0, description="Entry price")
    entry_time: int = Field(..., ge=0, description="Entry timestamp")
    current_pnl: float = Field(default=0.0, description="Current unrealised PnL")
    used_margin: float = Field(default=0.0, ge=0, description="Margin tied up by this position")


class Order(BaseModel):
    """A pending order (limit, stop, take-profit, stop-loss)."""
    order_id: str = Field(..., description="Unique order identifier")
    pair: str = Field(..., description="Currency pair")
    order_type: str = Field(..., description="Order type: limit, stop, tp, sl")
    direction: str = Field(..., description="Buy or sell")
    volume: float = Field(..., ge=0, description="Volume in lots")
    price: float = Field(..., ge=0, description="Target price")
    position_id: Optional[str] = Field(default=None, description="Position this order is linked to, if any")


class Trade(BaseModel):
    """A completed trade record."""
    trade_id: str = Field(..., description="Unique trade identifier")
    pair: str = Field(..., description="Currency pair")
    direction: str = Field(..., description="Long or short")
    volume: float = Field(..., ge=0, description="Volume in lots")
    entry_price: float = Field(..., ge=0, description="Entry price")
    exit_price: Optional[float] = Field(default=None, ge=0, description="Exit price (None if still open)")
    entry_time: int = Field(..., ge=0, description="Entry timestamp")
    exit_time: Optional[int] = Field(default=None, ge=0, description="Exit timestamp")
    pnl: float = Field(default=0.0, description="Realised profit / loss")
    closed: bool = Field(default=False, description="Whether the trade is closed")


class ArbWindow(BaseModel):
    """A tracked triangular arbitrage window with decay lifetime."""
    window_id: str = Field(..., description="Unique window identifier")
    triangle: str = Field(..., description="Description of the triangle")
    direction: str = Field(..., description="Arbitrage direction")
    lifetime: int = Field(..., ge=0, description="Operations remaining before window closes")


class CurrencyPair(BaseModel):
    """Market data for a currency pair."""
    pair: str = Field(..., description="Currency pair name e.g. EUR/USD")
    bid: float = Field(..., ge=0, description="Current bid price")
    ask: float = Field(..., ge=0, description="Current ask price")
    spread: float = Field(default=0.0001, ge=0, description="Current spread")
    daily_high: float = Field(default=0.0, ge=0, description="Today's high")
    daily_low: float = Field(default=0.0, ge=0, description="Today's low")
    volume_24h: float = Field(default=0.0, ge=0, description="24h volume")
    liquidity_depth: Dict[str, float] = Field(
        default_factory=dict,
        description="Price levels to visible volume"
    )
    ask_liquidity_depth: Dict[str, float] = Field(
        default_factory=dict,
        description="Ask-side price levels to visible volume"
    )
    hidden_liquidity_depth: Dict[str, float] = Field(
        default_factory=dict,
        exclude=True,
        description="Price levels to hidden volume (iceberg orders)"
    )


class ForexTradingDesk(BaseModel):
    """Top-level model holding the full forex trading desk state."""
    current_time: int = Field(default=36000, ge=0, description="Current time in seconds since midnight")
    day: int = Field(default=2, ge=1, description="Trading day of the simulated month")
    capital: float = Field(default=1_000_000.0, ge=0, description="Available capital in USD")
    equity: float = Field(default=1_000_000.0, ge=0, description="Total equity (capital + unrealised PnL)")
    used_margin: float = Field(default=0.0, ge=0, description="Margin currently in use")
    margin_ratio: float = Field(default=0.02, ge=0, le=1, description="Margin requirement ratio")
    next_position_id: int = Field(default=1, ge=1, description="Counter for generating position IDs")
    next_order_id: int = Field(default=1, ge=1, description="Counter for generating order IDs")
    next_trade_id: int = Field(default=1, ge=1, description="Counter for generating trade IDs")
    next_window_id: int = Field(default=1, ge=1, description="Counter for generating arb window IDs")
    positions: Dict[str, Position] = Field(default={}, description="Open positions keyed by position_id")
    orders: Dict[str, Order] = Field(default={}, description="Pending orders keyed by order_id")
    trades: List[Trade] = Field(default=[], description="Completed trade records")
    arbitrage_windows: Dict[str, ArbWindow] = Field(default={}, description="Active arbitrage windows with remaining lifetime")
    regime_label: str = Field(default="normal", description="Current market regime: normal, elevated_volatility, strong_trends, extreme_stress")
    regime_timer: int = Field(default=0, ge=0, description="Ticks since last regime change")
    regime_last_change_day: int = Field(default=2, ge=1, description="Day of last regime change")
    daily_index_open: float = Field(default=0.0, description="Opening composite index level (avg pct return from prior close)")
    daily_index_current: float = Field(default=0.0, description="Current composite index level (avg pct return from open)")
    pair_open_bids: Dict[str, float] = Field(default={}, description="Opening bid price for each pair at day start")
    halt_level: int = Field(default=0, ge=0, le=3, description="Circuit-breaker halt level: 0=none, 1=7%, 2=13%, 3=20%")
    halt_timer: int = Field(default=0, ge=0, description="Operations remaining in a trading halt")
    margin_call_active: bool = Field(default=False, description="Whether a margin call is currently active")
    margin_call_timer: int = Field(default=0, ge=0, description="Operations remaining before forced liquidation")
    rng_counter: int = Field(default=0, exclude=True, ge=0, description="Internal counter for deterministic RNG")
    currency_pairs: Dict[str, CurrencyPair] = Field(
        default={
            "EUR/USD": CurrencyPair(pair="EUR/USD", bid=1.1045, ask=1.1047, daily_high=1.1080, daily_low=1.1020, volume_24h=85000.0),
            "GBP/USD": CurrencyPair(pair="GBP/USD", bid=1.2635, ask=1.2638, daily_high=1.2670, daily_low=1.2610, volume_24h=62000.0),
            "USD/JPY": CurrencyPair(pair="USD/JPY", bid=151.20, ask=151.23, daily_high=151.60, daily_low=150.80, volume_24h=74000.0),
            "USD/CHF": CurrencyPair(pair="USD/CHF", bid=0.8820, ask=0.8823, daily_high=0.8850, daily_low=0.8790, volume_24h=38000.0),
            "AUD/USD": CurrencyPair(pair="AUD/USD", bid=0.6585, ask=0.6588, daily_high=0.6610, daily_low=0.6560, volume_24h=42000.0),
            "USD/CAD": CurrencyPair(pair="USD/CAD", bid=1.3605, ask=1.3608, daily_high=1.3640, daily_low=1.3580, volume_24h=45000.0),
            "NZD/USD": CurrencyPair(pair="NZD/USD", bid=0.6010, ask=0.6013, daily_high=0.6035, daily_low=0.5985, volume_24h=18000.0),
            "EUR/JPY": CurrencyPair(pair="EUR/JPY", bid=166.85, ask=166.89, daily_high=167.30, daily_low=166.40, volume_24h=32000.0),
        },
        description="Available currency pairs and their market data"
    )


DATABASE_SCHEMA = [Position, Order, Trade, ArbWindow, CurrencyPair, ForexTradingDesk]


# Environment Class
class ForexDesk:
    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = ForexTradingDesk(**config)
        # Populate liquidity depth for each currency pair on init
        self._populate_depth_levels()
        # Record opening bids for each pair
        for pn, cp in self.config.currency_pairs.items():
            self.config.pair_open_bids[pn] = cp.bid
        self._update_daily_index()

    def _populate_depth_levels(self):
        """Populate realistic bid/ask depth levels for each currency pair."""
        for pair_name, cp in self.config.currency_pairs.items():
            bid_levels = {}
            ask_levels = {}
            hidden_levels = {}
            mid = (cp.bid + cp.ask) / 2
            pip_size = 0.01 if "JPY" in pair_name else 0.0001
            num_levels = 5
            for i in range(1, num_levels + 1):
                bid_price = round(mid - i * pip_size * 5, 4 if pip_size < 0.01 else 2)
                bid_vol = round(1000000 / (i * 1.5), 0)
                bid_levels[str(bid_price)] = bid_vol
                ask_price = round(mid + i * pip_size * 5, 4 if pip_size < 0.01 else 2)
                ask_vol = round(1000000 / (i * 1.5), 0)
                ask_levels[str(ask_price)] = ask_vol
                hidden_price = round(mid + (i - 3) * pip_size * 2, 4 if pip_size < 0.01 else 2)
                hidden_vol = round(200000 / i, 0)
                hidden_levels[str(hidden_price)] = hidden_vol
            cp.liquidity_depth = bid_levels
            cp.ask_liquidity_depth = ask_levels
            cp.hidden_liquidity_depth = hidden_levels

    def _deterministic_rand(self, seed_extra: int = 0) -> float:
        """Return a deterministic pseudo-random number in [0,1)."""
        self.config.rng_counter += 1
        seed_val = (self.config.rng_counter * 1000003 + seed_extra * 7919 + 12345) & 0x7FFFFFFF
        seed_val = (seed_val * 1103515245 + 12345) & 0x7FFFFFFF
        return seed_val / 0x7FFFFFFF

    def _update_pair_prices(self, interval_seconds: int):
        """Apply a deterministic random walk to all currency pair prices."""
        regime_mult = {
            "normal": 1.0,
            "elevated_volatility": 2.5,
            "strong_trends": 1.8,
            "extreme_stress": 4.0,
        }
        spread_mult = {
            "normal": 1.0,
            "elevated_volatility": 2.0,
            "strong_trends": 1.5,
            "extreme_stress": 4.0,
        }
        for pair_name, cp in self.config.currency_pairs.items():
            base_vol = 0.001
            mult = regime_mult.get(self.config.regime_label, 1.0)
            base_spread = 0.0001
            if "JPY" in pair_name:
                base_spread = 0.01
            target_spread = round(base_spread * spread_mult.get(self.config.regime_label, 1.0), 6)
            ticks = max(1, interval_seconds // 60)
            total_drift = 0.0
            for _ in range(min(ticks, 20)):
                r1 = self._deterministic_rand(ord(pair_name[0]) + ord(pair_name[-1]))
                r2 = self._deterministic_rand(ord(pair_name[1]) + ord(pair_name[2]))
                drift = (r1 + r2 - 1.0) * base_vol * mult * cp.bid
                total_drift += drift
            new_bid = round(cp.bid + total_drift, 6)
            if new_bid <= 0:
                new_bid = cp.bid * 0.99
            cp.bid = new_bid
            cp.spread = target_spread
            cp.ask = round(new_bid + cp.spread, 6)
            if cp.bid > cp.daily_high:
                cp.daily_high = cp.bid
            if cp.bid < cp.daily_low:
                cp.daily_low = cp.bid
        self._update_daily_index()

    def _update_daily_index(self):
        """Recalculate the composite daily index as the average percentage
        return from each pair's opening bid. This normalizes across pairs
        with vastly different price scales, making the 7%/13%/20% circuit
        breaker thresholds reachable."""
        total_pct = 0.0
        count = 0
        for pn, cp in self.config.currency_pairs.items():
            open_bid = self.config.pair_open_bids.get(pn)
            if open_bid and open_bid > 0:
                pct_return = (cp.bid - open_bid) / open_bid
                total_pct += pct_return
                count += 1
        if count > 0:
            self.config.daily_index_current = round(total_pct / count * 100, 4)

    def _update_regime(self):
        """Update the market regime label based on day boundaries."""
        self.config.regime_timer += 1
        vol_sum = 0.0
        for cp in self.config.currency_pairs.values():
            vol_sum += abs(cp.bid - cp.daily_high) / max(cp.daily_high, 0.0001)
        avg_vol = vol_sum / max(len(self.config.currency_pairs), 1)
        if avg_vol > 0.05:
            new_regime = "extreme_stress"
        elif avg_vol > 0.025:
            new_regime = "elevated_volatility"
        elif avg_vol > 0.015:
            new_regime = "strong_trends"
        else:
            new_regime = "normal"
        days_since_change = self.config.day - self.config.regime_last_change_day
        if new_regime != self.config.regime_label and days_since_change >= 2:
            self.config.regime_label = new_regime
            self.config.regime_timer = 0
            self.config.regime_last_change_day = self.config.day

    def _check_circuit_breakers(self):
        """Check daily index drop levels and set halt status.
        Returns True if trading should be blocked."""
        if self.config.halt_timer > 0:
            self.config.halt_timer -= 1
            if self.config.halt_timer <= 0 and self.config.halt_level > 0 and self.config.halt_level < 3:
                self.config.halt_level = 0
            return self.config.halt_level > 0
        if self.config.daily_index_open <= 0:
            return False
        # daily_index is already a percentage, so 0.20 means index is down 0.20%
        drop = -self.config.daily_index_current  # positive when index is negative (below open)
        if drop >= 0.20 and self.config.halt_level < 3:
            self.config.halt_level = 3
            self.config.halt_timer = 86400
            return True
        elif drop >= 0.13 and self.config.halt_level < 2:
            self.config.halt_level = 2
            self.config.halt_timer = 5
            return True
        elif drop >= 0.07 and self.config.halt_level < 1:
            self.config.halt_level = 1
            self.config.halt_timer = 3
            return True
        return False

    def _check_margin_call(self):
        """Check equity-to-used-margin ratio and trigger margin call if below 30%."""
        total_position_value = 0.0
        for pos in self.config.positions.values():
            pair_data = self._get_pair(pos.pair)
            price = pair_data.bid if pos.direction == "long" else pair_data.ask
            total_position_value += pos.volume * 100000 * price
        if total_position_value <= 0:
            self.config.margin_call_active = False
            self.config.margin_call_timer = 0
            return
        equity_ratio = self.config.equity / total_position_value
        if equity_ratio < 0.30:
            if not self.config.margin_call_active:
                self.config.margin_call_active = True
                self.config.margin_call_timer = 2
            else:
                self.config.margin_call_timer -= 1
                if self.config.margin_call_timer <= 0:
                    self._force_liquidate_all()
        else:
            self.config.margin_call_active = False
            self.config.margin_call_timer = 0

    def _force_liquidate_all(self):
        """Force-close all open positions at current market prices."""
        pos_ids = list(self.config.positions.keys())
        for pid in pos_ids:
            pos = self.config.positions.pop(pid)
            pair_data = self._get_pair(pos.pair)
            exit_price = pair_data.bid if pos.direction == "long" else pair_data.ask
            pip_value = 0.01 if "JPY" in pos.pair else 0.0001
            if pos.direction == "long":
                pnl = (exit_price - pos.entry_price) / pip_value * pos.volume * 10
            else:
                pnl = (pos.entry_price - exit_price) / pip_value * pos.volume * 10
            pnl = round(pnl, 2)
            self.config.capital = round(self.config.capital + pnl, 2)
            trade_id = self._generate_trade_id()
            trade = Trade(
                trade_id=trade_id,
                pair=pos.pair,
                direction=pos.direction,
                volume=pos.volume,
                entry_price=pos.entry_price,
                exit_price=exit_price,
                entry_time=pos.entry_time,
                exit_time=self.config.current_time,
                pnl=pnl,
                closed=True,
            )
            self.config.trades.append(trade)
        self.config.margin_call_active = False
        self.config.margin_call_timer = 0
        self._recalculate_equity_and_margin()

    def _get_pair(self, pair: str) -> CurrencyPair:
        """Get a currency pair, raising ValueError if unknown."""
        if pair not in self.config.currency_pairs:
            raise ValueError(f"Unknown currency pair: {pair}")
        return self.config.currency_pairs[pair]

    def _generate_position_id(self) -> str:
        """Generate a deterministic position ID."""
        pos_id = f"pos_{self.config.next_position_id}"
        self.config.next_position_id += 1
        return pos_id

    def _generate_order_id(self) -> str:
        """Generate a deterministic order ID."""
        ord_id = f"ord_{self.config.next_order_id}"
        self.config.next_order_id += 1
        return ord_id

    def _generate_trade_id(self) -> str:
        """Generate a deterministic trade ID."""
        trd_id = f"trd_{self.config.next_trade_id}"
        self.config.next_trade_id += 1
        return trd_id

    def _generate_window_id(self) -> str:
        """Generate a deterministic arbitrage window ID."""
        wid = f"arb_{self.config.next_window_id}"
        self.config.next_window_id += 1
        return wid

    def _recalculate_equity_and_margin(self):
        """Recalculate equity and used margin from all open positions."""
        total_pnl = 0.0
        total_margin = 0.0
        for pos in self.config.positions.values():
            pair_data = self._get_pair(pos.pair)
            if pos.direction == "long":
                current_price = pair_data.bid
            else:
                current_price = pair_data.ask
            pip_value = 0.0001
            if "JPY" in pos.pair:
                pip_value = 0.01
            if pos.direction == "long":
                pnl = (current_price - pos.entry_price) / pip_value * pos.volume * 10
            else:
                pnl = (pos.entry_price - current_price) / pip_value * pos.volume * 10
            pos.current_pnl = round(pnl, 2)
            total_pnl += pos.current_pnl
            total_margin += pos.used_margin

        self.config.used_margin = round(total_margin, 2)
        self.config.equity = round(self.config.capital + total_pnl, 2)
        self._check_margin_call()

    def _decay_arbitrage_windows(self):
        """Decrement all arbitrage window lifetimes; remove expired windows."""
        expired = []
        for wid, w in self.config.arbitrage_windows.items():
            w.lifetime -= 1
            if w.lifetime <= 0:
                expired.append(wid)
        for wid in expired:
            del self.config.arbitrage_windows[wid]

    @tool
    def get_market_summary(self) -> dict:
        """Return a summary of the current market state for all currency pairs.

        Returns:
            Dictionary with current time, day, capital, equity, used margin,
            regime info, halt status, margin call status, and pair summaries.
        """
        pairs_summary = []
        for pair_name in sorted(self.config.currency_pairs.keys()):
            cp = self.config.currency_pairs[pair_name]
            pairs_summary.append({
                "pair": cp.pair,
                "bid": cp.bid,
                "ask": cp.ask,
                "spread": cp.spread,
                "daily_high": cp.daily_high,
                "daily_low": cp.daily_low,
            })
        return {
            "current_time": self.config.current_time,
            "day": self.config.day,
            "capital": self.config.capital,
            "equity": self.config.equity,
            "used_margin": self.config.used_margin,
            "margin_ratio": self.config.margin_ratio,
            "market_conditions": self.config.regime_label,
            "halt_level": self.config.halt_level,
            "halt_timer": self.config.halt_timer,
            "margin_call_active": self.config.margin_call_active,
            "daily_index_open": self.config.daily_index_open,
            "daily_index_current": self.config.daily_index_current,
            "pairs": pairs_summary,
        }

    @tool
    def open_position(self, pair: str, direction: str, volume: float, iceberg: bool = False) -> dict:
        """Open a new position in the specified currency pair.

        Args:
            pair: Currency pair name (e.g. EUR/USD).
            direction: 'long' or 'short'.
            volume: Volume in lots.
            iceberg: If True, access hidden liquidity (dark order). Default False.

        Returns:
            Dictionary with the new position_id, entry_price, used_margin,
            and whether hidden liquidity was used.
        """
        if self._check_circuit_breakers():
            raise ValueError(
                f"Trading halted at level {self.config.halt_level}. "
                f"Cannot open new positions."
            )

        pair_data = self._get_pair(pair)
        if direction not in ("long", "short"):
            raise ValueError("Direction must be 'long' or 'short'")

        entry_price = pair_data.ask if direction == "long" else pair_data.bid
        notional = volume * 100000
        margin_needed = notional * self.config.margin_ratio

        available_margin = self.config.equity - self.config.used_margin
        if margin_needed > available_margin:
            raise ValueError(
                f"Insufficient margin. Need {margin_needed:.2f}, "
                f"available {available_margin:.2f}"
            )

        # If iceberg dark order, consume hidden liquidity
        hidden_used = False
        if iceberg:
            hidden = pair_data.hidden_liquidity_depth
            if hidden:
                prices = sorted(hidden.keys(), key=lambda x: abs(float(x) - entry_price))
                if prices:
                    best_price = prices[0]
                    vol_at_price = hidden[best_price]
                    if vol_at_price > 0:
                        consume = min(volume * 100000, vol_at_price)
                        new_vol = vol_at_price - consume
                        if new_vol <= 0:
                            del hidden[best_price]
                        else:
                            hidden[best_price] = new_vol
                        hidden_used = True

        pos_id = self._generate_position_id()
        position = Position(
            position_id=pos_id,
            pair=pair,
            direction=direction,
            volume=volume,
            entry_price=entry_price,
            entry_time=self.config.current_time,
            used_margin=margin_needed,
        )
        self.config.positions[pos_id] = position
        self._recalculate_equity_and_margin()
        return {
            "position_id": pos_id,
            "entry_price": entry_price,
            "used_margin": round(margin_needed, 2),
            "iceberg_used": hidden_used,
        }

    @tool
    def close_position(self, position_id: str) -> dict:
        """Close an open position and record the trade.

        Args:
            position_id: ID of the position to close.

        Returns:
            Dictionary with the trade_id, realised_pnl, and exit_price.
        """
        if position_id not in self.config.positions:
            raise ValueError(f"Position {position_id} not found")

        self._check_circuit_breakers()

        pos = self.config.positions.pop(position_id)
        pair_data = self._get_pair(pos.pair)
        exit_price = pair_data.bid if pos.direction == "long" else pair_data.ask

        pip_value = 0.0001
        if "JPY" in pos.pair:
            pip_value = 0.01
        if pos.direction == "long":
            pnl = (exit_price - pos.entry_price) / pip_value * pos.volume * 10
        else:
            pnl = (pos.entry_price - exit_price) / pip_value * pos.volume * 10
        pnl = round(pnl, 2)

        self.config.capital = round(self.config.capital + pnl, 2)

        trade_id = self._generate_trade_id()
        trade = Trade(
            trade_id=trade_id,
            pair=pos.pair,
            direction=pos.direction,
            volume=pos.volume,
            entry_price=pos.entry_price,
            exit_price=exit_price,
            entry_time=pos.entry_time,
            exit_time=self.config.current_time,
            pnl=pnl,
            closed=True,
        )
        self.config.trades.append(trade)
        self._recalculate_equity_and_margin()
        return {
            "trade_id": trade_id,
            "realised_pnl": pnl,
            "exit_price": exit_price,
        }

    @tool
    def place_limit_order(self, pair: str, direction: str, volume: float, price: float, is_dark: bool = False) -> dict:
        """Place a limit order at a specified price.

        Args:
            pair: Currency pair name.
            direction: 'buy' or 'sell'.
            volume: Volume in lots.
            price: Target limit price.
            is_dark: If True, order accesses hidden liquidity pool when executed.

        Returns:
            Dictionary with the order_id and order details.
        """
        self._get_pair(pair)
        if direction not in ("buy", "sell"):
            raise ValueError("Direction must be 'buy' or 'sell'")

        ord_id = self._generate_order_id()
        order_type = "dark_limit" if is_dark else "limit"
        order = Order(
            order_id=ord_id,
            pair=pair,
            order_type=order_type,
            direction=direction,
            volume=volume,
            price=price,
        )
        self.config.orders[ord_id] = order
        return {"order_id": ord_id, "pair": pair, "direction": direction, "volume": volume, "price": price, "is_dark": is_dark}

    @tool
    def cancel_order(self, order_id: str) -> dict:
        """Cancel a pending order.

        Args:
            order_id: ID of the order to cancel.

        Returns:
            Dictionary confirming cancellation.
        """
        if order_id not in self.config.orders:
            raise ValueError(f"Order {order_id} not found")
        order = self.config.orders.pop(order_id)
        return {"order_id": order_id, "cancelled": True}

    @tool
    def place_market_order(self, pair: str, direction: str, volume: float) -> dict:
        """Place a market order that executes immediately, with price impact.

        Args:
            pair: Currency pair name.
            direction: 'buy' or 'sell'.
            volume: Volume in lots.

        Returns:
            Dictionary with fill_price, volume, and price_impact.
        """
        if self._check_circuit_breakers():
            raise ValueError(
                f"Trading halted at level {self.config.halt_level}. "
                f"Cannot execute market orders."
            )
        pair_data = self._get_pair(pair)
        if direction not in ("buy", "sell"):
            raise ValueError("Direction must be 'buy' or 'sell'")

        notional = volume * 100000
        margin_needed = notional * self.config.margin_ratio

        # Check margin BEFORE any price mutation
        available_margin = self.config.equity - self.config.used_margin
        if margin_needed > available_margin:
            raise ValueError(
                f"Insufficient margin. Need {margin_needed:.2f}, "
                f"available {available_margin:.2f}"
            )

        if direction == "buy":
            fill_price = pair_data.ask
            depth = pair_data.ask_liquidity_depth
        else:
            fill_price = pair_data.bid
            depth = pair_data.liquidity_depth

        top_visible = list(depth.values())[0] if depth else 0
        hidden = pair_data.hidden_liquidity_depth
        top_hidden = list(hidden.values())[0] if hidden else 0
        total_top_liquidity = top_visible + top_hidden
        impact_ratio = volume / max(total_top_liquidity, 1)
        impact_ratio = min(impact_ratio, 0.5)
        pip_size = 0.01 if "JPY" in pair else 0.0001
        impact_mult = {
            "normal": 1.0,
            "elevated_volatility": 2.0,
            "strong_trends": 1.5,
            "extreme_stress": 3.0,
        }
        regime_impact = impact_mult.get(self.config.regime_label, 1.0)
        price_impact = round(impact_ratio * pip_size * 20 * regime_impact, 6)

        if direction == "buy":
            new_ask = round(pair_data.ask + price_impact, 6)
            pair_data.ask = new_ask
            fill_price = pair_data.ask
            pair_data.spread = round(new_ask - pair_data.bid, 6)
        else:
            new_bid = round(pair_data.bid - price_impact, 6)
            if new_bid > 0:
                pair_data.bid = new_bid
            fill_price = pair_data.bid
            pair_data.spread = round(pair_data.ask - new_bid, 6)

        # No need to recompute margin_needed since it didn't change
        pos_direction = "long" if direction == "buy" else "short"
        pos_id = self._generate_position_id()
        position = Position(
            position_id=pos_id,
            pair=pair,
            direction=pos_direction,
            volume=volume,
            entry_price=fill_price,
            entry_time=self.config.current_time,
            used_margin=margin_needed,
        )
        self.config.positions[pos_id] = position
        self._recalculate_equity_and_margin()

        self._update_daily_index()
        return {
            "fill_price": fill_price,
            "volume": volume,
            "price_impact": price_impact,
            "position_id": pos_id,
        }

    @tool
    def deposit_capital(self, amount: float) -> dict:
        """Deposit additional capital into the trading account.

        Args:
            amount: Amount of capital to deposit (must be positive).

        Returns:
            Dictionary with updated capital and equity.
        """
        if amount <= 0:
            raise ValueError("Deposit amount must be positive")
        self.config.capital = round(self.config.capital + amount, 2)
        self._recalculate_equity_and_margin()
        return {
            "capital": self.config.capital,
            "equity": self.config.equity,
            "margin_call_active": self.config.margin_call_active,
        }

    @tool
    def scan_triangular_arbitrage(self) -> dict:
        """Scan for triangular arbitrage opportunities among the available
        currency pairs. Each discovered window has a limited lifetime (1-3
        operations) and decays with each scan or trade. The tool only flags
        the direction without providing exact rates.

        Returns:
            Dictionary with active arbitrage windows (flags only, no exact rates).
        """
        # Decay existing windows
        self._decay_arbitrage_windows()

        opportunities = []
        pairs = self.config.currency_pairs

        # Check EUR/JPY vs synthetic from EUR/USD * USD/JPY
        if "EUR/JPY" in pairs and "EUR/USD" in pairs and "USD/JPY" in pairs:
            actual = (pairs["EUR/JPY"].bid + pairs["EUR/JPY"].ask) / 2
            synthetic = ((pairs["EUR/USD"].bid + pairs["EUR/USD"].ask) / 2 *
                         (pairs["USD/JPY"].bid + pairs["USD/JPY"].ask) / 2)
            if synthetic and actual > 0:
                deviation = (actual - synthetic) / synthetic
                if abs(deviation) > 0.001:
                    direction = "buy_arb" if deviation < 0 else "sell_arb"
                    triangle_desc = "EUR/USD -> USD/JPY -> EUR/JPY"
                    # Check if this window already exists
                    exists = any(
                        w.triangle == triangle_desc for w in self.config.arbitrage_windows.values()
                    )
                    if not exists:
                        wid = self._generate_window_id()
                        lifetime = self._deterministic_rand(int(abs(deviation) * 10000))
                        lifetime = max(1, min(3, int(lifetime * 3) + 1))
                        window = ArbWindow(
                            window_id=wid,
                            triangle=triangle_desc,
                            direction=direction,
                            lifetime=lifetime,
                        )
                        self.config.arbitrage_windows[wid] = window
                        opportunities.append({
                            "window_id": wid,
                            "triangle": triangle_desc,
                            "direction": direction,
                            "lifetime_remaining": lifetime,
                        })

        # Check EUR/GBP cross
        if "GBP/USD" in pairs and "EUR/USD" in pairs:
            eur_usd = (pairs["EUR/USD"].bid + pairs["EUR/USD"].ask) / 2
            gbp_usd = (pairs["GBP/USD"].bid + pairs["GBP/USD"].ask) / 2
            if eur_usd > 0 and gbp_usd > 0:
                triangle_desc = "EUR/USD -> GBP/USD -> EUR/GBP"
                exists = any(
                    w.triangle == triangle_desc for w in self.config.arbitrage_windows.values()
                )
                if not exists:
                    wid = self._generate_window_id()
                    lifetime = max(1, min(3, int(self._deterministic_rand(42) * 3) + 1))
                    window = ArbWindow(
                        window_id=wid,
                        triangle=triangle_desc,
                        direction="reference_cross",
                        lifetime=lifetime,
                    )
                    self.config.arbitrage_windows[wid] = window
                    opportunities.append({
                        "window_id": wid,
                        "triangle": triangle_desc,
                        "direction": "reference_cross",
                        "lifetime_remaining": lifetime,
                    })

        # Check USD/CHF cross
        if "USD/CHF" in pairs and "EUR/USD" in pairs and "EUR/CHF" not in pairs:
            triangle_desc = "EUR/USD -> USD/CHF -> EUR/CHF"
            exists = any(
                w.triangle == triangle_desc for w in self.config.arbitrage_windows.values()
            )
            if not exists:
                wid = self._generate_window_id()
                lifetime = max(1, min(3, int(self._deterministic_rand(77) * 3) + 1))
                window = ArbWindow(
                    window_id=wid,
                    triangle=triangle_desc,
                    direction="reference_cross",
                    lifetime=lifetime,
                )
                self.config.arbitrage_windows[wid] = window
                opportunities.append({
                    "window_id": wid,
                    "triangle": triangle_desc,
                    "direction": "reference_cross",
                    "lifetime_remaining": lifetime,
                })

        # Include existing active windows that haven't expired
        for w in self.config.arbitrage_windows.values():
            already_listed = any(o["window_id"] == w.window_id for o in opportunities)
            if not already_listed and w.lifetime > 0:
                opportunities.append({
                    "window_id": w.window_id,
                    "triangle": w.triangle,
                    "direction": w.direction,
                    "lifetime_remaining": w.lifetime,
                })

        return {"opportunities": opportunities}

    @tool
    def analyze_cross_rates(self) -> dict:
        """Analyze all cross-rate deviations between currency pairs.

        Returns:
            Dictionary with cross-rate analyses.
        """
        analyses = []
        pairs = self.config.currency_pairs

        triangles = [
            ("EUR/USD", "USD/JPY", "EUR/JPY"),
            ("EUR/USD", "GBP/USD", None),
            ("GBP/USD", "USD/JPY", None),
        ]

        for base_pair, quote_pair, direct_cross in triangles:
            if base_pair in pairs and quote_pair in pairs:
                bp = pairs[base_pair]
                qp = pairs[quote_pair]
                mid_bp = (bp.bid + bp.ask) / 2
                mid_qp = (qp.bid + qp.ask) / 2

                if direct_cross:
                    implied = mid_bp * mid_qp
                    if direct_cross in pairs:
                        actual = (pairs[direct_cross].bid + pairs[direct_cross].ask) / 2
                        deviation = (actual - implied) / implied * 100 if implied > 0 else 0
                        analyses.append({
                            "cross": direct_cross,
                            "implied_rate": round(implied, 4),
                            "actual_rate": round(actual, 4),
                            "deviation_pct": round(deviation, 4),
                        })
                else:
                    if base_pair == "EUR/USD" and quote_pair == "GBP/USD":
                        implied = mid_bp / mid_qp
                        analyses.append({
                            "cross": "EUR/GBP",
                            "implied_rate": round(implied, 4),
                            "actual_rate": None,
                            "deviation_pct": None,
                        })
                    elif base_pair == "GBP/USD" and quote_pair == "USD/JPY":
                        implied = mid_bp * mid_qp
                        analyses.append({
                            "cross": "GBP/JPY",
                            "implied_rate": round(implied, 4),
                            "actual_rate": None,
                            "deviation_pct": None,
                        })

        return {"cross_rates": analyses}

    @tool
    def get_l2_depth(self, pair: str) -> dict:
        """Get the level-2 order book depth for a currency pair,
        including visible bid/ask levels and a fraction of hidden levels
        (30% in calm regime, 10% in crisis).

        Args:
            pair: Currency pair name.

        Returns:
            Dictionary with bid levels, ask levels, and visible hidden levels.
        """
        pair_data = self._get_pair(pair)
        # Only reveal a fraction of hidden depth based on regime
        reveal_fraction = 0.30 if self.config.regime_label == "normal" else 0.10
        visible_hidden = {}
        for price, vol in pair_data.hidden_liquidity_depth.items():
            visible_hidden[price] = round(vol * reveal_fraction, 0)
        return {
            "pair": pair,
            "bid_levels": pair_data.liquidity_depth,
            "ask_levels": pair_data.ask_liquidity_depth,
            "hidden_levels": visible_hidden,
        }

    @tool
    def advance_time(self, seconds: int) -> dict:
        """Advance the simulation time forward, updating prices with a
        deterministic random walk and checking market conditions.

        Args:
            seconds: Number of seconds to advance.

        Returns:
            Dictionary with updated current_time, day, and regime_label.
        """
        old_day = self.config.day
        self.config.current_time += seconds
        while self.config.current_time >= 86400:
            self.config.current_time -= 86400
            self.config.day += 1
        if self.config.day != old_day:
            # On day change, record open bids and reset daily index open
            for pn, cp in self.config.currency_pairs.items():
                self.config.pair_open_bids[pn] = cp.bid
                cp.daily_high = max(cp.bid, cp.ask)
                cp.daily_low = min(cp.bid, cp.ask)
            self.config.daily_index_open = 0.0  # new day starts at 0% return
        self._update_pair_prices(seconds)
        self._update_regime()
        self._check_circuit_breakers()
        self._decay_arbitrage_windows()
        self._recalculate_equity_and_margin()
        return {
            "current_time": self.config.current_time,
            "day": self.config.day,
            "regime_label": self.config.regime_label,
        }

    @tool
    def get_positions(self) -> dict:
        """List all open positions with current PnL.

        Returns:
            Dictionary with a list of open positions.
        """
        positions_list = []
        for pid in sorted(self.config.positions.keys()):
            pos = self.config.positions[pid]
            positions_list.append({
                "position_id": pos.position_id,
                "pair": pos.pair,
                "direction": pos.direction,
                "volume": pos.volume,
                "entry_price": pos.entry_price,
                "entry_time": pos.entry_time,
                "current_pnl": pos.current_pnl,
                "used_margin": pos.used_margin,
            })
        return {"positions": positions_list}

    @tool
    def get_trade_history(self) -> dict:
        """Retrieve completed trade history.

        Returns:
            Dictionary with a list of closed trades.
        """
        trades_list = []
        for t in self.config.trades:
            trades_list.append({
                "trade_id": t.trade_id,
                "pair": t.pair,
                "direction": t.direction,
                "volume": t.volume,
                "entry_price": t.entry_price,
                "exit_price": t.exit_price,
                "entry_time": t.entry_time,
                "exit_time": t.exit_time,
                "pnl": t.pnl,
            })
        return {"trades": trades_list}

    @tool
    def dump_state(self) -> dict:
        """Dump the entire current state (for debugging/replay).

        Returns:
            Dictionary representing the full current state.
        """
        return self.config.model_dump()


TOOL_CLASS = ForexDesk
