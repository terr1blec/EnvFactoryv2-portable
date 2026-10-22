from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Literal
from datetime import datetime, date, timedelta, timezone
from zoneinfo import ZoneInfo
import re

from src.utils.decorator import tool

ET = ZoneInfo("America/New_York")
UTC = timezone.utc

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

class DeskProfile(BaseModel):
    """Desk identity and policy seed."""
    desk_id: str = Field(default="bd_main", description="Broker-dealer desk identifier.")
    broker_name: str = Field(default="Acme Clearing LLC", description="Broker-dealer legal name.")
    account_number: str = Field(default="ASPYUKNL6M1F7", description="Alpaca-style account number.")
    market_multiplier: int = Field(default=4, ge=1, description="Reg-T day-trading buying-power multiplier.")
    settlement_cycle_calendar_days: int = Field(default=1, ge=1, description="Business days to settle equity trades (1 under SEC 15c6-1).")
    pdt_min_equity: int = Field(default=25000, ge=0, description="Equity threshold for PDT classification.")
    pdt_max_day_trades: int = Field(default=3, ge=1, description="Day trades in rolling 5 business days that trigger PDT.")
    extended_hours_enabled: bool = Field(default=False, description="Whether the desk may route pre/post-market orders.")
    default_currency: str = Field(default="USD", description="Account currency.")
    account_id: str = Field(default="e2cd5b78-5b5a-4b1a-9d14-0027e3eaa000", description="Stable account uuid.")
    created_at: str = Field(default="2022-10-11T00:00:00Z", description="Account open date.")


class Asset(BaseModel):
    """Reference record for one tradable US equity."""
    id: str = Field(..., description="Asset uuid.")
    symbol: str = Field(..., description="Ticker.")
    name: str = Field(..., description="Company name.")
    exchange: str = Field(..., description="Listing venue.")
    asset_class: str = Field(default="us_equity", description="us_equity.")
    tradable: bool = Field(default=True, description="Whether the desk may route orders on it.")
    marginable: bool = Field(default=True, description="Whether it qualifies for Reg-T margin.")
    shortable: bool = Field(default=True, description="Whether the client may short it.")
    status: Literal["active", "inactive"] = Field(default="active", description="active or inactive.")
    price: str = Field(..., description="Simulated current market price.")
    bid: str = Field(..., description="Simulated best bid.")
    ask: str = Field(..., description="Simulated best ask.")
    lastday_price: str = Field(..., description="Prior close.")


class Order(BaseModel):
    """An instruction to buy or sell a listed equity."""
    id: str = Field(..., description="Order uuid.")
    client_order_id: str = Field(..., description="Idempotency key.")
    created_at: str = Field(..., description="Order creation timestamp.")
    updated_at: str = Field(..., description="Last update timestamp.")
    submitted_at: Optional[str] = Field(default=None, description="Submission timestamp.")
    filled_at: Optional[str] = Field(default=None, description="Timestamp when fully filled.")
    canceled_at: Optional[str] = Field(default=None, description="Timestamp when canceled.")
    expired_at: Optional[str] = Field(default=None, description="Timestamp when expired.")
    failed_at: Optional[str] = Field(default=None, description="Timestamp when failed/rejected.")
    replaced_at: Optional[str] = Field(default=None, description="Timestamp when replaced.")
    replaced_by: Optional[str] = Field(default=None, description="id of successor order, else null.")
    replaces: Optional[str] = Field(default=None, description="id of the order this order replaced, else null.")
    asset_id: str = Field(..., description="Asset uuid.")
    symbol: str = Field(..., description="Ticker.")
    asset_class: str = Field(default="us_equity", description="us_equity.")
    notional: Optional[str] = Field(default=None, description="Dollar amount for notional market buys.")
    qty: Optional[str] = Field(default=None, description="Target quantity.")
    filled_qty: str = Field(default="0", description="Quantity that has filled.")
    filled_avg_price: Optional[str] = Field(default=None, description="VWAP of fills.")
    order_class: Literal["simple", "bracket", "oco", "oto"] = Field(default="simple", description="Order class.")
    order_type: Literal["market", "limit", "stop", "stop_limit", "trailing_stop"] = Field(default="market", description="Order type.")
    type: Literal["market", "limit", "stop", "stop_limit", "trailing_stop"] = Field(default="market", description="Per-leg type.")
    side: Literal["buy", "sell"] = Field(..., description="buy or sell.")
    time_in_force: Literal["day", "gtc", "opg", "cls", "ioc", "fok"] = Field(default="day", description="Time in force.")
    limit_price: Optional[str] = Field(default=None, description="Limit price.")
    stop_price: Optional[str] = Field(default=None, description="Stop price.")
    trail_price: Optional[str] = Field(default=None, description="Trailing-stop dollar offset.")
    trail_percent: Optional[str] = Field(default=None, description="Trailing-stop percent offset.")
    extended_hours: bool = Field(default=False, description="Route outside regular session.")
    legs: Optional[List["Order"]] = Field(default=None, description="Nested legs for bracket orders.")
    status: Literal["new", "accepted", "partially_filled", "filled", "done_for_day", "canceled", "expired", "replaced", "rejected", "failed", "pending_cancel", "pending_replace", "suspended", "stopped"] = Field(default="new", description="Order status.")
    fail_message: str = Field(default="", description="Reason on failed/rejected.")
    hwm: Optional[str] = Field(default=None, description="Trailing-stop high-water mark.")
    lmt_price: Optional[str] = Field(default=None, description="Trailing-stop bookkeeping limit.")
    execution_venue: Optional[str] = Field(default=None, description="Where the fill executed.")
    is_closing: bool = Field(default=False, description="Whether this order is a position-closing order.")


class Execution(BaseModel):
    """One fill produced by an order."""
    id: str = Field(..., description="Execution uuid.")
    order_id: str = Field(..., description="Parent order id.")
    symbol: str = Field(..., description="Ticker.")
    side: Literal["buy", "sell"] = Field(..., description="buy or sell.")
    qty: str = Field(..., description="Quantity filled.")
    price: str = Field(..., description="Execution price.")
    trade_value: str = Field(..., description="qty x price in USD.")
    transaction_fee: str = Field(default="0.00", description="Exchange/execution fee.")
    net_amount: str = Field(..., description="Trade value plus/minus fees.")
    execution_time: str = Field(..., description="Time of fill.")
    average_fill_price: str = Field(..., description="Order cumulative VWAP after this execution.")


class Position(BaseModel):
    """Open quantity plus cost basis in each symbol."""
    asset_id: str = Field(..., description="Asset uuid.")
    symbol: str = Field(..., description="Ticker.")
    exchange: str = Field(..., description="Listing venue.")
    asset_class: str = Field(default="us_equity", description="us_equity.")
    avg_entry_price: str = Field(..., description="Average cost basis.")
    qty: str = Field(..., description="Current quantity.")
    side: Literal["long", "short"] = Field(..., description="long or short.")
    cost_basis: str = Field(..., description="Original basis.")
    current_price: str = Field(..., description="Live mark.")
    lastday_price: str = Field(..., description="Prior close.")
    qty_available: str = Field(..., description="Quantity free to trade.")
    bought_avg_price: Optional[str] = Field(default=None, description="Average buy price for longs.")
    bought_date: Optional[str] = Field(default=None, description="Date longs were bought.")
    sells_avg_price: Optional[str] = Field(default=None, description="Average sell price for shorts.")
    sells_date: Optional[str] = Field(default=None, description="Date shorts were sold.")
    is_closing: bool = Field(default=False, description="Terminal closed-marker on a zeroed position.")


class Settlement(BaseModel):
    """T+1 clearing-and-settlement record netted against NSCC."""
    id: str = Field(..., description="Settlement uuid.")
    trade_date: str = Field(..., description="Execution date (T).")
    settle_date: str = Field(..., description="trade_date + 1 business day.")
    symbol: str = Field(..., description="Ticker.")
    side: Literal["buy", "sell"] = Field(..., description="buy or sell.")
    quantity: str = Field(..., description="Net shares due.")
    amount: str = Field(..., description="Cash due (credit for sales, debit for buys).")
    status: Literal["pending", "settled", "failed"] = Field(default="pending", description="Settlement status.")
    settled_at: Optional[str] = Field(default=None, description="When the clearing house settled it.")
    counterparty: str = Field(default="NSCC", description="Clearing counterparty.")


class CashTransaction(BaseModel):
    """Account cash ledger row."""
    id: str = Field(..., description="Transaction uuid.")
    type: Literal["trade_buy", "trade_sell", "dividend", "split_adjustment", "fee", "margin_interest", "initial_deposit"] = Field(..., description="Transaction type.")
    symbol: Optional[str] = Field(default=None, description="Related security.")
    asset_id: Optional[str] = Field(default=None, description="Related asset id.")
    amount: str = Field(..., description="Signed value in USD.")
    trade_date: Optional[str] = Field(default=None, description="For trade-derived rows.")
    settle_date: Optional[str] = Field(default=None, description="For trade-derived rows.")
    recorded_at: str = Field(..., description="Ledger time.")
    available_after: str = Field(..., description="Account cash after the post.")


class CorporateAction(BaseModel):
    """Issuer/depository announcement the desk must apply."""
    id: str = Field(..., description="Action uuid.")
    symbol: str = Field(..., description="Ticker.")
    type: Literal["dividend", "split", "name_change", "merger"] = Field(..., description="Action type.")
    amount: str = Field(default="", description="Cash per share or split ratio old:new.")
    ex_date: str = Field(..., description="Ex-dividend/ex-split date.")
    record_date: str = Field(..., description="Record date fixing entitled shares.")
    pay_date: str = Field(..., description="Payment/effective date.")
    status: Literal["announced", "applied"] = Field(default="announced", description="announced or applied.")
    description: str = Field(default="", description="Free-text description.")


class BrokerageTradingSettlementDeskModel(BaseModel):
    """Top-level scenario model holding the full desk state."""
    current_time: str = Field(default="2024-06-03T14:30:00Z", description="Current simulated time (ISO 8601 UTC).")
    profile: DeskProfile = Field(default_factory=DeskProfile, description="Desk identity and policy seed.")
    assets: Dict[str, Asset] = Field(default={}, description="Tradable asset universe keyed by symbol.")
    orders: Dict[str, Order] = Field(default={}, description="Orders keyed by id.")
    executions: Dict[str, Execution] = Field(default={}, description="Executions keyed by id.")
    positions: Dict[str, Position] = Field(default={}, description="Positions keyed by symbol.")
    settlements: Dict[str, Settlement] = Field(default={}, description="Settlements keyed by id.")
    cash_transactions: Dict[str, CashTransaction] = Field(default={}, description="Cash ledger keyed by id.")
    corporate_actions: Dict[str, CorporateAction] = Field(default={}, description="Corporate actions keyed by id.")
    order_seq: int = Field(default=0, description="Order id sequence.")
    execution_seq: int = Field(default=0, description="Execution id sequence.")
    settlement_seq: int = Field(default=0, description="Settlement id sequence.")
    cash_seq: int = Field(default=0, description="Cash transaction id sequence.")
    action_seq: int = Field(default=0, description="Corporate action id sequence.")
    reference_tables: Dict[str, List[dict]] = Field(default={}, description="Controlled vocabularies keyed by table name.")
    holiday_calendar: List[str] = Field(default=[], description="US market holidays (YYYY-MM-DD).")
    seed_cash: str = Field(default="21824.25", description="Initial settled cash balance.")


DATABASE_SCHEMA = [
    DeskProfile, Asset, Order, Execution, Position, Settlement, CashTransaction,
    CorporateAction, BrokerageTradingSettlementDeskModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/profile/account_number", "/profile/desk_id", "/profile/broker_name",
        "/profile/market_multiplier", "/profile/settlement_cycle_calendar_days",
        "/profile/pdt_min_equity", "/profile/pdt_max_day_trades",
        "/profile/created_at", "/profile/account_id",
        "/assets", "/holiday_calendar", "/reference_tables", "/seed_cash",
        "/corporate_actions", "/positions",
    ],
    "advance": ["/current_time", "/orders", "/executions", "/settlements", "/cash_transactions"],
    "protected": [
        "/orders/*/id", "/orders/*/client_order_id", "/orders/*/asset_id",
        "/orders/*/symbol", "/orders/*/side", "/orders/*/order_type",
        "/orders/*/created_at",
        "/executions/*/id", "/executions/*/order_id", "/executions/*/symbol",
        "/settlements/*/id", "/settlements/*/symbol",
        "/cash_transactions/*/id",
        "/corporate_actions/*/id", "/corporate_actions/*/symbol",
        "/assets/*/id", "/assets/*/symbol",
    ],
    "collections": {
        "/orders": {"key": "id", "counter": "/order_seq"},
        "/executions": {"key": "id", "counter": "/execution_seq"},
        "/settlements": {"key": "id", "counter": "/settlement_seq"},
        "/cash_transactions": {"key": "id", "counter": "/cash_seq"},
        "/corporate_actions": {"key": "id", "counter": "/action_seq"},
        "/assets": {"key": "symbol", "counter": None},
        "/positions": {"key": "symbol", "counter": None},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for author edits (Seed/Advance)."""
    if "positions" in after and "positions" in before:
        for sym, pdata in after["positions"].items():
            if sym in before["positions"]:
                before_q = float(before["positions"][sym].get("qty", "0") or "0")
                after_q = float(pdata.get("qty", "0") or "0")
                if before_q != 0 and after_q == 0 and before_q > 0:
                    pass  # closing is a legitimate zeroing of a position
    pass


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class BrokerageTradingSettlementDesk:
    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        cfg = dict(config)
        model = BrokerageTradingSettlementDeskModel(**cfg)
        if not model.reference_tables:
            model.reference_tables = self._default_reference_tables()
        if not model.holiday_calendar:
            model.holiday_calendar = self._default_holidays()
        if not model.assets:
            model.assets = self._seed_assets()
        if not model.cash_transactions:
            # Seed the initial deposit
            now = model.current_time
            model.cash_transactions["00000000-0000-0000-0000-000000000000"] = CashTransaction(
                id="00000000-0000-0000-0000-000000000000",
                type="initial_deposit",
                amount=model.seed_cash,
                recorded_at=now,
                available_after=model.seed_cash,
            )
        if not model.corporate_actions:
            model.corporate_actions = {
                "c0000000-0000-0000-0000-0000000000aa": CorporateAction(
                    id="c0000000-0000-0000-0000-0000000000aa",
                    symbol="AAPL", type="dividend", amount="0.25",
                    ex_date="2024-06-01", record_date="2024-06-01",
                    pay_date="2024-06-10", status="announced",
                    description="Quarterly cash dividend of $0.25 per share."),
                "c0000000-0000-0000-0000-0000000000bb": CorporateAction(
                    id="c0000000-0000-0000-0000-0000000000bb",
                    symbol="NVDA", type="split", amount="1:2",
                    ex_date="2024-06-02", record_date="2024-06-02",
                    pay_date="2024-06-02", status="announced",
                    description="2-for-1 forward stock split."),
                "c0000000-0000-0000-0000-0000000000cc": CorporateAction(
                    id="c0000000-0000-0000-0000-0000000000cc",
                    symbol="INTC", type="name_change", amount="",
                    ex_date="2024-06-01", record_date="2024-06-01",
                    pay_date="2024-06-01", status="announced",
                    description="INTL"),
            }
        self.config = model

    # ------------------------------------------------------------------
    # Reference data / seeds
    # ------------------------------------------------------------------

    def _default_holidays(self) -> List[str]:
        return ["2024-01-01", "2024-01-15", "2024-02-19", "2024-03-29",
                "2024-05-27", "2024-06-19", "2024-07-04", "2024-09-02",
                "2024-11-28", "2024-12-25", "2025-01-01", "2025-01-20",
                "2025-02-17", "2025-04-18", "2025-05-26", "2025-06-19",
                "2025-07-04", "2025-09-01", "2025-11-27", "2025-12-25",
                "2022-11-24", "2022-12-26"]

    def _default_reference_tables(self) -> Dict[str, List[dict]]:
        return {
            "order_statuses": [{"value": v} for v in
                ["new", "partially_filled", "filled", "done_for_day", "canceled",
                 "expired", "replaced", "pending_cancel", "pending_replace",
                 "accepted", "pending_new", "accepted_for_bidding", "rejected",
                 "suspended", "stopped"]],
            "time_in_force": [{"value": v} for v in ["day", "gtc", "opg", "cls", "ioc", "fok"]],
            "order_types": [{"value": v} for v in ["market", "limit", "stop", "stop_limit", "trailing_stop"]],
            "order_sides": [{"value": v} for v in ["buy", "sell"]],
            "order_classes": [{"value": v} for v in ["simple", "bracket", "oco", "oto"]],
            "asset_classes": [{"value": "us_equity"}],
            "asset_status": [{"value": v} for v in ["active", "inactive"]],
            "exchanges": [{"value": v} for v in ["NYSE", "NASDAQ", "ARCA", "AMEX", "BATS", "IEX"]],
            "account_status": [{"value": v} for v in
                ["ONBOARDING", "SUBMISSION_FAILED", "SUBMITTED", "ACCOUNT_UPDATED",
                 "APPROVAL_PENDING", "ACTIVE", "REJECTED", "CLOSED"]],
            "corporate_action_types": [{"value": v} for v in ["dividend", "split", "name_change", "merger"]],
            "cash_transaction_types": [{"value": v} for v in
                ["trade_buy", "trade_sell", "dividend", "split_adjustment", "fee",
                 "margin_interest", "initial_deposit"]],
            "settlement_status": [{"value": v} for v in ["pending", "settled", "failed"]],
        }

    def _seed_assets(self) -> Dict[str, Asset]:
        data = [
            # symbol, name, exchange, price, bid, ask, lastday
            ("AAPL", "Apple Inc.", "NASDAQ", "194.03", "194.00", "194.05", "193.10"),
            ("MSFT", "Microsoft Corporation", "NASDAQ", "424.30", "424.25", "424.35", "423.00"),
            ("GOOGL", "Alphabet Inc.", "NASDAQ", "176.05", "176.00", "176.10", "175.40"),
            ("AMZN", "Amazon.com Inc.", "NASDAQ", "185.10", "185.05", "185.15", "184.00"),
            ("NVDA", "NVIDIA Corporation", "NASDAQ", "120.40", "120.35", "120.45", "119.20"),
            ("META", "Meta Platforms Inc.", "NASDAQ", "505.20", "505.10", "505.30", "502.50"),
            ("TSLA", "Tesla Inc.", "NASDAQ", "177.50", "177.40", "177.60", "175.90"),
            ("JPM", "JPMorgan Chase & Co.", "NYSE", "205.30", "205.25", "205.35", "204.20"),
            ("V", "Visa Inc.", "NYSE", "275.60", "275.55", "275.65", "274.40"),
            ("DIS", "The Walt Disney Company", "NYSE", "102.15", "102.10", "102.20", "101.30"),
            ("NFLX", "Netflix Inc.", "NASDAQ", "640.10", "640.00", "640.20", "636.00"),
            ("AMD", "Advanced Micro Devices", "NASDAQ", "162.80", "162.70", "162.90", "161.00"),
            ("INTC", "Intel Corporation", "NASDAQ", "30.45", "30.40", "30.50", "30.10"),
            ("F", "Ford Motor Company", "NYSE", "12.30", "12.28", "12.32", "12.15"),
            ("KO", "The Coca-Cola Company", "NYSE", "61.50", "61.45", "61.55", "61.00"),
            ("T", "AT&T Inc.", "NYSE", "17.90", "17.88", "17.92", "17.70"),
            ("BA", "The Boeing Company", "NYSE", "178.20", "178.10", "178.30", "176.50"),
            ("ORCL", "Oracle Corporation", "NYSE", "142.60", "142.55", "142.65", "141.80"),
        ]
        result = {}
        for i, (sym, name, exch, price, bid, ask, lastday) in enumerate(data):
            result[sym] = Asset(
                id=self._uuid(i),
                symbol=sym,
                name=name,
                exchange=exch,
                asset_class="us_equity",
                tradable=True,
                marginable=True,
                shortable=True,
                status="active",
                price=price,
                bid=bid,
                ask=ask,
                lastday_price=lastday,
            )
        return result

    # ------------------------------------------------------------------
    # Deterministic ID helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _uuid(n: int) -> str:
        """Deterministic UUID-shaped string from a counter (no crypto)."""
        hexs = f"{n:032x}"
        return (f"{hexs[0:8]}-{hexs[8:12]}-{hexs[12:16]}-"
                f"{hexs[16:20]}-{hexs[20:32]}")

    def _next_order_id(self) -> str:
        while True:
            self.config.order_seq += 1
            cand = self._uuid(self.config.order_seq)
            if cand not in self.config.orders:
                return cand

    def _next_execution_id(self) -> str:
        while True:
            self.config.execution_seq += 1
            cand = self._uuid(self.config.execution_seq)
            if cand not in self.config.executions:
                return cand

    def _next_settlement_id(self) -> str:
        while True:
            self.config.settlement_seq += 1
            cand = self._uuid(self.config.settlement_seq)
            if cand not in self.config.settlements:
                return cand

    def _next_cash_id(self) -> str:
        while True:
            self.config.cash_seq += 1
            cand = self._uuid(self.config.cash_seq)
            if cand not in self.config.cash_transactions:
                return cand

    def _next_action_id(self) -> str:
        while True:
            self.config.action_seq += 1
            cand = self._uuid(self.config.action_seq)
            if cand not in self.config.corporate_actions:
                return cand

    def _existing_cash_ids(self) -> set:
        return set(self.config.cash_transactions.keys())

    # ------------------------------------------------------------------
    # Time / calendar helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _parse_time(ts: str) -> datetime:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(UTC)

    def _now(self) -> str:
        return self.config.current_time

    def _today(self) -> str:
        return self._parse_time(self.config.current_time).strftime("%Y-%m-%d")

    def _is_holiday(self, d: date) -> bool:
        return d.strftime("%Y-%m-%d") in set(self.config.holiday_calendar)

    def _is_weekend(self, d: date) -> bool:
        return d.weekday() >= 5

    def _next_business_day(self, d: date) -> date:
        nd = d + timedelta(days=1)
        while self._is_weekend(nd) or self._is_holiday(nd):
            nd += timedelta(days=1)
        return nd

    def _business_days_before(self, d: date, n: int) -> List[date]:
        """Return the n business days strictly before d, oldest to newest."""
        res = []
        cur = d - timedelta(days=1)
        while len(res) < n:
            if not self._is_weekend(cur) and not self._is_holiday(cur):
                res.insert(0, cur)
            cur -= timedelta(days=1)
        return res

    def _trade_date_of(self, ts: str) -> str:
        return self._parse_time(ts).strftime("%Y-%m-%d")

    def _utc(self, dt: datetime) -> str:
        return dt.astimezone().strftime("%Y-%m-%dT%H:%M:%SZ") if dt.tzinfo else dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    def _bump_time(self, ts: str, seconds: int = 1) -> str:
        return self._parse_time(ts).isoformat().replace("+00:00", "Z")

    # ------------------------------------------------------------------
    # Market session helpers
    # ------------------------------------------------------------------

    def _session_hours(self):
        return {"open": "09:30", "close": "16:00", "extended_open": None, "extended_close": None}

    def _is_market_open(self, ts: str) -> bool:
        dt = self._parse_time(ts)
        et = dt.astimezone(ET)
        d = et.date()
        if self._is_weekend(d) or self._is_holiday(d):
            return False
        t = et.hour * 60 + et.minute + et.second / 60.0
        open_m = 9 * 60 + 30
        close_m = 16 * 60
        return open_m <= t < close_m

    def _next_session_open(self, from_dt=None) -> datetime:
        if from_dt is None:
            from_dt = self._parse_time(self._now())
        et = from_dt.astimezone(ET)
        day = et.date()
        for _ in range(8):
            if not self._is_weekend(day) and not self._is_holiday(day):
                return self._to_et(day, 9, 30)
            day += timedelta(days=1)
        return self._to_et(day, 9, 30)

    def _next_session_close(self, from_dt=None) -> datetime:
        if from_dt is None:
            from_dt = self._parse_time(self._now())
        et = from_dt.astimezone(ET)
        day = et.date()
        if not self._is_weekend(day) and not self._is_holiday(day) and \
                (et.hour * 60 + et.minute + et.second / 60.0) < 16 * 60:
            return self._to_et(day, 16, 0)
        day = day + timedelta(days=1)
        for _ in range(8):
            if not self._is_weekend(day) and not self._is_holiday(day):
                return self._to_et(day, 16, 0)
            day += timedelta(days=1)
        return self._to_et(day, 16, 0)

    @staticmethod
    def _to_et(d: date, h: int, m: int) -> datetime:
        return datetime(d.year, d.month, d.day, h, m, 0, tzinfo=ET)

    def _et_now(self):
        return self._parse_time(self._now()).astimezone(ET)

    # ------------------------------------------------------------------
    # Money helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _f(x) -> str:
        return f"{float(x):.2f}"

    @staticmethod
    def _num(s) -> float:
        return float(s) if s is not None and s != "" else 0.0

    @staticmethod
    def _is_zero_qty(q: str) -> bool:
        if q is None or q == "":
            return True
        fq = float(q)
        return fq <= 0 or q == "0.00"

    # ------------------------------------------------------------------
    # Account projection / margin
    # ------------------------------------------------------------------

    def _long_market_value(self) -> float:
        total = 0.0
        for pos in self.config.positions.values():
            if pos.side == "long" and not self._is_zero_qty(pos.qty):
                total += self._num(pos.qty) * self._num(self.config.assets[pos.symbol].price if pos.symbol in self.config.assets else pos.current_price)
        return total

    def _short_market_value(self) -> float:
        total = 0.0
        for pos in self.config.positions.values():
            if pos.side == "short" and not self._is_zero_qty(pos.qty):
                total += self._num(pos.qty) * self._num(self.config.assets[pos.symbol].price if pos.symbol in self.config.assets else pos.current_price)
        return total

    def _settled_cash(self) -> float:
        """Cash available after pending sells are excluded and buys debited."""
        cash = self._num(self.config.seed_cash)
        # roll all cash transactions
        for txn in self.config.cash_transactions.values():
            cash = self._num(txn.available_after)
        return cash

    def _net_cash_ledger(self) -> float:
        """Current cash from the ledger's last available_after."""
        if not self.config.cash_transactions:
            return self._num(self.config.seed_cash)
        return self._num(list(self.config.cash_transactions.values())[-1].available_after)

    def _cash(self) -> float:
        return self._net_cash_ledger()

    def _mark_price(self, symbol: str) -> float:
        if symbol in self.config.assets:
            return self._num(self.config.assets[symbol].price)
        for pos in self.config.positions.values():
            if pos.symbol == symbol:
                return self._num(pos.current_price)
        return 0.0

    def _position_equity(self) -> float:
        """Long MV - Short MV (equity value of positions)."""
        return self._long_market_value() - self._short_market_value()

    def _maintenance_margin_required(self) -> float:
        """25% of long MV + 30% of short MV."""
        return 0.25 * self._long_market_value() + 0.30 * self._short_market_value()

    def _initial_margin_required(self) -> float:
        return 0.50 * self._long_market_value() + 0.50 * self._short_market_value()

    def _unsettled_sale_proceeds(self) -> float:
        """Pending sell settlements that gated out of buying power."""
        total = 0.0
        for s in self.config.settlements.values():
            if s.side == "sell" and s.status == "pending":
                total += self._num(s.amount)  # amount is positive credit for sells
        return total

    def _pending_buy_debits(self) -> float:
        total = 0.0
        for s in self.config.settlements.values():
            if s.side == "buy" and s.status == "pending":
                total += abs(self._num(s.amount))
        return total

    def _daytrade_count(self) -> int:
        """Count distinct symbols with round-trip buy+sell in any single session within rolling 5 business days."""
        today = date.fromisoformat(self._today())
        window = self._business_days_before(today, 5)
        window_dates = {d.strftime("%Y-%m-%d") for d in window} | {today.strftime("%Y-%m-%d")}
        # Collect executed orders in window grouped by (date)
        by_day = {}
        for o in self.config.orders.values():
            if o.status == "filled" and o.filled_qty != "0" and o.filled_at:
                td = self._trade_date_of(o.filled_at)
                if td in window_dates:
                    by_day.setdefault(td, set())
                    by_day[td].add((o.symbol, o.side))
        count = 0
        for td, symsides in by_day.items():
            bought = {s for s, side in symsides if side == "buy"}
            sold = {s for s, side in symsides if side == "sell"}
            count += len(bought & sold)
        return count

    def _has_failed_settlement(self) -> bool:
        return any(s.status == "failed" for s in self.config.settlements.values())

    def _build_account(self) -> dict:
        cash = self._cash()
        long_mv = self._long_market_value()
        short_mv = self._short_market_value()
        portfolio_value = long_mv + short_mv + cash
        maintenance = self._maintenance_margin_required()
        initial = self._initial_margin_required()
        equity = portfolio_value - maintenance
        marginable_equity = long_mv  # Reg-T: marginable long equity

        pdt = self._is_pattern_day_trader()
        suspended = False
        if pdt and equity < self.config.profile.pdt_min_equity:
            suspended = True

        multiplier = self.config.profile.market_multiplier
        # buying power general
        buying_power = cash + multiplier * max(0.0, equity - maintenance)
        regt = cash + marginable_equity
        # Reg-T settled cash excludes unsettled sale proceeds
        settled_cash = cash - self._unsettled_sale_proceeds()
        regt = settled_cash + marginable_equity
        daytrading_bp = 4 * max(0.0, equity - maintenance) if (pdt or suspended) else 0.0
        non_marginable = settled_cash
        has_failed_settlement = self._has_failed_settlement()

        account = {
            "id": self.config.profile.account_id,
            "account_number": self.config.profile.account_number,
            "status": "ACTIVE",
            "currency": self.config.profile.default_currency,
            "cash": self._f(cash),
            "portfolio_value": self._f(portfolio_value),
            "equity": self._f(equity),
            "long_market_value": self._f(long_mv),
            "short_market_value": self._f(short_mv),
            "buying_power": self._f(buying_power),
            "regt_buying_power": self._f(regt),
            "daytrading_buying_power": self._f(daytrading_bp),
            "non_marginable_buying_power": self._f(non_marginable),
            "initial_margin": self._f(initial),
            "maintenance_margin": self._f(maintenance),
            "sma": self._f(regt),
            "multiplier": str(multiplier),
            "pattern_day_trader": pdt,
            "trading_blocked": (equity < maintenance) or has_failed_settlement,
            "transfers_blocked": False,
            "account_blocked": False,
            "trade_suspended_by_pat": suspended,
            "shorting_enabled": True,
            "daytrade_count": self._daytrade_count(),
            "created_at": self.config.profile.created_at,
            "last_equity": self._f(self._last_equity()),
        }
        return account

    def _last_equity(self) -> float:
        # last settled equity: portfolio_value prior to today's positions. Simplify to seed.
        return self._num("302998.30")

    def _is_pattern_day_trader(self) -> bool:
        return self._daytrade_count() > self.config.profile.pdt_max_day_trades

    # ------------------------------------------------------------------
    # Position helpers
    # ------------------------------------------------------------------

    def _apply_fill_to_position(self, symbol: str, side: str, qty: float, price: float, trade_date: str, is_closing: bool = False):
        asset = self.config.assets.get(symbol)
        if asset is None:
            return
        pos = self.config.positions.get(symbol)
        if pos is None:
            pos = Position(
                asset_id=asset.id,
                symbol=symbol,
                exchange=asset.exchange,
                asset_class="us_equity",
                avg_entry_price=self._f(price),
                qty="0",
                side="long",
                cost_basis="0.00",
                current_price=asset.price,
                lastday_price=asset.lastday_price,
                qty_available="0",
            )
            self.config.positions[symbol] = pos

        cur_qty = self._num(pos.qty)
        cur_side = pos.side

        if side == "buy":
            if cur_side == "long":
                new_qty = cur_qty + qty
                new_cost = self._num(pos.cost_basis) + qty * price
                new_avg = new_cost / new_qty if new_qty else 0.0
                pos.qty = self._f(new_qty)
                pos.avg_entry_price = self._f(new_avg)
                pos.cost_basis = self._f(new_cost)
                pos.side = "long"
                pos.bought_avg_price = self._f(new_avg)
                pos.bought_date = trade_date
                pos.qty_available = self._f(self._num(pos.qty_available) + qty)
            else:
                new_qty = cur_qty - qty
                if new_qty >= 0:
                    pos.qty = self._f(new_qty)
                    if new_qty == 0:
                        pos.is_closing = True
                    pos.cost_basis = self._f(self._num(pos.cost_basis) - qty * price if new_qty > 0 else 0.0)
                    if new_qty > 0:
                        pos.avg_entry_price = self._f(self._num(pos.sells_avg_price) or self._num(pos.avg_entry_price))
                    pos.side = "short"
                else:
                    remaining = -new_qty
                    pos.qty = self._f(remaining)
                    pos.side = "long"
                    pos.avg_entry_price = self._f(price)
                    pos.cost_basis = self._f(remaining * price)
                    pos.bought_avg_price = self._f(price)
                    pos.bought_date = trade_date
                    pos.qty_available = self._f(self._num(pos.qty_available) + remaining)
        else:  # sell
            if cur_side == "short":
                new_qty = cur_qty + qty
                new_cost = self._num(pos.cost_basis) + qty * price
                new_avg = new_cost / new_qty if new_qty else 0.0
                pos.qty = self._f(new_qty)
                pos.avg_entry_price = self._f(new_avg)
                pos.cost_basis = self._f(new_cost)
                pos.side = "short"
                pos.sells_avg_price = self._f(new_avg)
                pos.sells_date = trade_date
            else:
                new_qty = cur_qty - qty
                if new_qty >= 0:
                    pos.qty = self._f(new_qty)
                    pos.side = "long"
                    if new_qty == 0:
                        pos.is_closing = True
                    pos.cost_basis = self._f(self._num(pos.cost_basis) - qty * price if new_qty > 0 else 0.0)
                    pos.qty_available = self._f(max(0.0, self._num(pos.qty_available) - qty))
                else:
                    remaining = -new_qty
                    pos.qty = self._f(remaining)
                    pos.side = "short"
                    pos.avg_entry_price = self._f(price)
                    pos.cost_basis = self._f(remaining * price)
                    pos.sells_avg_price = self._f(price)
                    pos.sells_date = trade_date

        # current mark
        pos.current_price = asset.price
        pos.lastday_price = asset.lastday_price

    # ------------------------------------------------------------------
    # Fill helper (creates Execution, Settlement, CashTransaction, mutates position/order)
    # ------------------------------------------------------------------

    def _record_fill(self, order: Order, qty: float, price: float):
        """Atomically record one execution + settlement + cash transaction, and mutate position."""
        now = self._now()
        trade_date = self._trade_date_of(now)
        settle_date = self._next_business_day(date.fromisoformat(trade_date)).strftime("%Y-%m-%d")

        exec_id = self._next_execution_id()
        trade_value = qty * price
        fee = max(0.01, trade_value * 0.0001)  # ~$0.01 per $100
        net_amount = trade_value + fee if order.side == "buy" else trade_value - fee

        # update order
        prev_filled = self._num(order.filled_qty)
        new_filled = prev_filled + qty
        prev_vwap = self._num(order.filled_avg_price) if order.filled_avg_price and order.filled_avg_price != "" else 0.0
        new_vwap = ((prev_vwap * prev_filled) + (price * qty)) / new_filled if new_filled else 0.0
        order.filled_qty = self._f(new_filled)
        order.filled_avg_price = self._f(new_vwap)
        order.updated_at = now
        if new_filled >= self._num(order.qty or order.filled_qty) and order.filled_qty == (order.qty or order.filled_qty):
            order.status = "filled"
            order.filled_at = now
        else:
            order.status = "partially_filled"

        # account cash
        cash_before = self._cash()
        if order.side == "buy":
            cash_after = cash_before - net_amount
        else:
            cash_after = cash_before + net_amount
        cash_after = round(cash_after, 2)

        cash_txn = CashTransaction(
            id=self._next_cash_id(),
            type="trade_buy" if order.side == "buy" else "trade_sell",
            symbol=order.symbol,
            asset_id=order.asset_id,
            amount=self._f(-net_amount) if order.side == "buy" else self._f(net_amount),
            trade_date=trade_date,
            settle_date=settle_date,
            recorded_at=now,
            available_after=self._f(cash_after),
        )
        self.config.cash_transactions[cash_txn.id] = cash_txn
        # update seed_cash to reflect actual ledger
        self._sync_seed_cash()

        # settlement
        stlm = Settlement(
            id=self._next_settlement_id(),
            trade_date=trade_date,
            settle_date=settle_date,
            symbol=order.symbol,
            side=order.side,
            quantity=self._f(qty),
            amount=self._f(-net_amount) if order.side == "buy" else self._f(net_amount),
            status="pending",
            counterparty="NSCC",
        )
        self.config.settlements[stlm.id] = stlm

        # position mutation
        self._apply_fill_to_position(order.symbol, order.side, qty, price, trade_date, order.is_closing)

        exec_row = Execution(
            id=exec_id,
            order_id=order.id,
            symbol=order.symbol,
            side=order.side,
            qty=self._f(qty),
            price=self._f(price),
            trade_value=self._f(trade_value),
            transaction_fee=self._f(fee),
            net_amount=self._f(net_amount),
            execution_time=now,
            average_fill_price=self._f(new_vwap),
        )
        self.config.executions[exec_id] = exec_row
        return exec_row

    def _sync_seed_cash(self):
        """Keep seed_cash aligned to the latest ledger cash."""
        self.config.seed_cash = self._f(self._net_cash_ledger())

    # ------------------------------------------------------------------
    # Order work helper (deterministic feed)
    # ------------------------------------------------------------------

    def _work_order(self, order: Order) -> Order:
        """Work the deterministic fill feed for a simple order. Model config already updated on fill."""
        asset = self.config.assets.get(order.symbol)
        if asset is None:
            return order
        if order.status != "accepted":
            return order

        remaining = self._num(order.qty) - self._num(order.filled_qty)
        if remaining <= 0:
            order.status = "filled"
            if not order.filled_at:
                order.filled_at = self._now()
            order.updated_at = self._now()
            return order

        ask = self._num(asset.ask)
        bid = self._num(asset.bid)
        mark = self._num(asset.price)
        now = self._now()

        # Determine fill eligibility by order type
        fills_at = None
        order_type = order.order_type
        if order_type == "market":
            fills_at = ask if order.side == "buy" else bid
        elif order_type == "limit":
            lp = self._num(order.limit_price)
            if order.side == "buy" and ask <= lp:
                fills_at = ask
            elif order.side == "sell" and bid >= lp:
                fills_at = bid
        elif order_type == "stop":
            sp = self._num(order.stop_price)
            triggered = (order.side == "buy" and ask >= sp) or (order.side == "sell" and bid <= sp)
            if triggered:
                fills_at = ask if order.side == "buy" else bid
        elif order_type == "stop_limit":
            sp = self._num(order.stop_price)
            lp = self._num(order.limit_price)
            triggered = (order.side == "buy" and ask >= sp) or (order.side == "sell" and bid <= sp)
            if triggered:
                if order.side == "buy" and ask <= lp:
                    fills_at = ask
                elif order.side == "sell" and bid >= lp:
                    fills_at = bid
        elif order_type == "trailing_stop":
            # Approximate: fill at market if current mark is favorable relative to hwm
            if order.side == "buy":
                hwm = self._num(order.hwm) if order.hwm else mark
                offset = self._num(order.trail_price) if order.trail_price else (self._num(order.trail_percent) / 100.0 * hwm)
                if mark <= hwm - offset or (order.hwm is None):
                    fills_at = ask
                order.hwm = self._f(max(hwm, mark))
            else:
                hwm = self._num(order.hwm) if order.hwm else mark
                offset = self._num(order.trail_price) if order.trail_price else (self._num(order.trail_percent) / 100.0 * hwm)
                if mark >= hwm + offset or (order.hwm is None):
                    fills_at = bid
                order.hwm = self._f(min(hwm, mark) if order.hwm else hwm)

        tif = order.time_in_force
        if fills_at is not None:
            self._record_fill(order, remaining, fills_at)
            order.updated_at = self._now()
        else:
            if tif == "ioc" or tif == "fok":
                order.status = "filled" if order.filled_qty == order.qty else "canceled"
                if order.status == "canceled":
                    order.canceled_at = self._now()
                order.updated_at = self._now()
            elif tif == "day":
                order.status = "done_for_day"
                order.updated_at = self._now()
            elif tif == "gtc":
                order.status = "accepted"
                order.updated_at = self._now()
            else:  # opg, cls don't fill in regular momentum here
                if order.filled_qty == "0":
                    order.status = "done_for_day"
                    order.updated_at = self._now()
        return order

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def get_desk_profile(self) -> dict:
        """Return the desk identity, settlement cycle, PDT thresholds, and reference date.

        Args:
            None.

        Returns:
            Desk profile dictionary with today computed from the clock.
        """
        p = self.config.profile
        return {
            "desk_id": p.desk_id,
            "broker_name": p.broker_name,
            "account_number": p.account_number,
            "market_multiplier": p.market_multiplier,
            "settlement_cycle_calendar_days": p.settlement_cycle_calendar_days,
            "pdt_min_equity": p.pdt_min_equity,
            "pdt_max_day_trades": p.pdt_max_day_trades,
            "extended_hours_enabled": p.extended_hours_enabled,
            "default_currency": p.default_currency,
            "today": self._today(),
        }

    @tool
    def get_clock(self) -> dict:
        """Return the market clock projection (open/next open/close, session hours, holidays).

        Args:
            None.

        Returns:
            Clock projection dictionary.
        """
        now = self._now()
        return {
            "timestamp": now,
            "is_open": self._is_market_open(now),
            "next_open": self._to_iso(self._next_session_open()),
            "next_close": self._to_iso(self._next_session_close()),
            "session_hours": self._session_hours(),
            "holiday_calendar": sorted(self.config.holiday_calendar),
        }

    @staticmethod
    def _to_iso(dt: datetime) -> str:
        return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    @tool
    def get_reference_data(self, table: str = None) -> dict:
        """Resolve a controlled vocabulary table.

        Args:
            table: Name of the reference table to resolve.

        Returns:
            dict with 'table' and 'rows'. Unknown table returns an error envelope.
        """
        valid_tables = ", ".join(sorted(self.config.reference_tables.keys()))
        if table not in self.config.reference_tables:
            return {"success": False, "code": 42210000, "message": "unknown reference table",
                    "description": ("The requested table does not exist. Valid tables: "
                                    + valid_tables + ".")}
        return {"table": table, "rows": self.config.reference_tables[table]}

    @tool
    def get_account(self) -> dict:
        """Return the account projection (cash, buying power, margin, PDT posture).

        Args:
            None.

        Returns:
            Account projection dictionary.
        """
        return self._build_account()

    @tool
    def search_assets(self, status: str = None, asset_class: str = None,
                      exchange: str = None, symbol: str = None, limit: int = 25) -> dict:
        """Search the tradable asset universe.

        Args:
            status: active or inactive filter.
            asset_class: us_equity filter.
            exchange: Listing venue filter.
            symbol: Ticker substring filter.
            limit: Maximum rows to return (default 25).

        Returns:
            List of matching Asset rows (bare array).
        """
        results = []
        for sym in sorted(self.config.assets.keys()):
            a = self.config.assets[sym]
            if status and a.status != status:
                continue
            if asset_class and a.asset_class != asset_class:
                continue
            if exchange and a.exchange != exchange:
                continue
            if symbol and symbol.upper() not in a.symbol:
                continue
            results.append(self._asset_row(sym))
            if len(results) >= limit:
                break
        return results

    def _asset_row(self, sym: str) -> dict:
        a = self.config.assets[sym]
        return {
            "id": a.id,
            "symbol": a.symbol,
            "name": a.name,
            "exchange": a.exchange,
            "asset_class": a.asset_class,
            "tradable": a.tradable,
            "marginable": a.marginable,
            "shortable": a.shortable,
            "status": a.status,
            "price": a.price,
            "bid": a.bid,
            "ask": a.ask,
        }

    @tool
    def get_asset(self, symbol_or_asset_id: str = None) -> dict:
        """Read one asset including live bid/ask.

        Args:
            symbol_or_asset_id: Ticker symbol or asset uuid.

        Returns:
            Asset row, or error envelope if not found.
        """
        if not symbol_or_asset_id:
            return {"success": False, "code": 42210000, "message": "symbol required",
                    "description": "A symbol or asset id must be provided."}
        s = symbol_or_asset_id.upper()
        if s in self.config.assets:
            return self._asset_row(s)
        # search by id
        for sym, a in self.config.assets.items():
            if a.id == symbol_or_asset_id:
                return self._asset_row(sym)
        return {"success": False, "code": 40410000, "message": "symbol not found",
                "description": "No asset exists for the given symbol or id."}

    @tool
    def create_order(self, symbol: str = None, side: str = None, qty: str = None,
                     notional: str = None, time_in_force: str = "day", type: str = "market",
                     limit_price: str = None, stop_price: str = None, trail_price: str = None,
                     trail_percent: str = None, client_order_id: str = None,
                     extended_hours: bool = False) -> dict:
        """Place an order to buy or sell an equity and work it to fill/reject.

        Args:
            symbol: Ticker to trade.
            side: buy or sell.
            qty: Target quantity.
            notional: Dollar amount for notional market buy.
            time_in_force: day/gtc/opg/cls/ioc/fok (default day).
            type: market/limit/stop/stop_limit/trailing_stop (default market).
            limit_price: Limit price.
            stop_price: Stop price.
            trail_price: Trailing-stop dollar offset.
            trail_percent: Trailing-stop percent offset.
            client_order_id: Idempotency key.
            extended_hours: Allow routing outside regular session.

        Returns:
            The resulting Order.
        """
        if not symbol or not side:
            return {"success": False, "code": 42210000, "message": "invalid_request",
                    "description": "symbol and side are required."}
        symbol = symbol.upper()
        side_enum = side if side in ("buy", "sell") else None
        if side_enum is None:
            return {"success": False, "code": 42210000, "message": "invalid side",
                    "description": "side must be buy or sell."}

        if client_order_id:
            for oid, o in self.config.orders.items():
                if o.client_order_id == client_order_id:
                    return self._order_row(oid)

        asset = self.config.assets.get(symbol)
        if asset is None:
            return {"success": False, "code": 42210000, "message": "invalid symbol",
                    "description": f"No asset exists for {symbol}."}
        if not asset.tradable:
            return {"success": False, "code": 42210000, "message": "invalid symbol",
                    "description": f"Asset {symbol} is not tradable."}

        # Validate TIF
        valid_tif = {"day", "gtc", "opg", "cls", "ioc", "fok"}
        if time_in_force not in valid_tif:
            return {"success": False, "code": 42210000, "message": "invalid time_in_force",
                    "description": f"time_in_force must be one of {sorted(valid_tif)}."}
        # Validate type
        valid_type = {"market", "limit", "stop", "stop_limit", "trailing_stop"}
        if type not in valid_type:
            return {"success": False, "code": 42210000, "message": "invalid order type",
                    "description": f"type must be one of {sorted(valid_type)}."}

        # Resolve qty / notional
        if qty is not None and notional is not None:
            return {"success": False, "code": 42210000, "message": "qty and notional mutually exclusive",
                    "description": "Provide either qty or notional, not both."}
        if qty is None and notional is None:
            return {"success": False, "code": 42210000, "message": "invalid_request",
                    "description": "qty or notional is required."}
        try:
            qty_f = float(qty) if qty is not None else None
        except ValueError:
            return {"success": False, "code": 42210000, "message": "invalid qty",
                    "description": "qty must be numeric."}
        try:
            notional_f = float(notional) if notional is not None else None
        except ValueError:
            return {"success": False, "code": 42210000, "message": "invalid notional",
                    "description": "notional must be numeric."}

        # Market session check
        now = self._now()
        market_open = self._is_market_open(now)
        is_ext = extended_hours or self.config.profile.extended_hours_enabled
        if not market_open and not is_ext and time_in_force not in ("opg", "cls"):
            return {"success": False, "code": 42110000, "message": "market closed",
                    "description": "The market is currently closed. Use extended_hours or an opg/cls order."}

        # Account restrictions
        account = self._build_account()
        if account["account_blocked"] or (account["trading_blocked"] and not self._is_closing_request(side, symbol)):
            return {"success": False, "code": 40310000, "message": "account restricted",
                    "description": "Trading is blocked."}
        if account["trade_suspended_by_pat"] and not self._is_closing_request(side, symbol):
            return {"success": False, "code": 40310000, "message": "account restricted",
                    "description": "Pattern day trading restriction: only closing transactions allowed."}

        # Resolve notional market buy into qty at the ask, then continue as a qty order
        if qty_f is None and type == "market" and side_enum == "buy" and notional_f is not None:
            if notional_f <= 0:
                return {"success": False, "code": 42210000, "message": "invalid notional",
                        "description": "notional must be positive."}
            ref_price = self._num(asset.ask)
            qty_f = notional_f / ref_price

        # Buying power check (buy side)
        if side_enum == "buy":
            ref_price = self._num(asset.ask)
            notional_check = notional_f if notional_f is not None else (qty_f * ref_price)
            if qty_f is not None and qty_f <= 0:
                return {"success": False, "code": 42210000, "message": "invalid qty",
                        "description": "qty must be positive."}
            bp = self._num(account["buying_power"])
            regt_bp = self._num(account["regt_buying_power"])
            effective_bp = bp
            if account["pattern_day_trader"] or account["trade_suspended_by_pat"]:
                effective_bp = self._num(account["daytrading_buying_power"]) if self._num(account["daytrading_buying_power"]) > 0 else bp
            else:
                effective_bp = regt_bp
            if notional_check > effective_bp - 0.001:
                return {"success": False, "code": 40312000, "message": "insufficient buying power",
                        "description": "Unable to process order. The specified quantity and price would exceed the account's available buying power."}

        # Sell opening/extending short requires marginable + shorting enabled
        if side_enum == "sell":
            pos = self.config.positions.get(symbol)
            will_short = False
            if pos is None:
                will_short = True
            elif pos.side == "long" and qty_f is not None and qty_f > self._num(pos.qty):
                will_short = True
            elif pos.side == "short":
                will_short = True
            if will_short and (not asset.shortable or not account["shorting_enabled"]):
                return {"success": False, "code": 40310000, "message": "shorting not enabled",
                        "description": "Shorting is not enabled for this asset."}

        # ID allocation
        order_id = self._next_order_id()
        created_at = self._bump_time(now)
        client_oid = client_order_id or order_id

        order = Order(
            id=order_id,
            client_order_id=client_oid,
            created_at=created_at,
            updated_at=created_at,
            submitted_at=created_at,
            asset_id=asset.id,
            symbol=symbol,
            asset_class="us_equity",
            notional=self._f(notional_f) if notional_f is not None and type != "market" else None,
            qty=self._f(qty_f) if qty_f is not None else None,
            filled_qty="0",
            filled_avg_price=None,
            order_class="simple",
            order_type=type,
            type=type,
            side=side_enum,
            time_in_force=time_in_force,
            limit_price=limit_price,
            stop_price=stop_price,
            trail_price=trail_price,
            trail_percent=trail_percent,
            extended_hours=extended_hours,
            status="new",
            fail_message="",
            execution_venue=None,
        )
        self.config.orders[order_id] = order
        # Accepted then worked
        order.status = "accepted"
        order.updated_at = self._bump_time(order.updated_at)
        self._work_order(order)
        return self._order_row(order_id)

    def _is_closing_request(self, side: str, symbol: str) -> bool:
        """Whether an order is a closing transaction (reduces qty toward zero)."""
        pos = self.config.positions.get(symbol)
        if pos is None:
            return False
        if pos.side == "long" and side == "sell":
            return True
        if pos.side == "short" and side == "buy":
            return True
        return False

    def _order_row(self, oid: str) -> dict:
        o = self.config.orders[oid]
        return {
            "id": o.id,
            "client_order_id": o.client_order_id,
            "created_at": o.created_at,
            "updated_at": o.updated_at,
            "submitted_at": o.submitted_at,
            "filled_at": o.filled_at,
            "canceled_at": o.canceled_at,
            "expired_at": o.expired_at,
            "failed_at": o.failed_at,
            "replaced_at": o.replaced_at,
            "replaced_by": o.replaced_by,
            "replaces": o.replaces,
            "asset_id": o.asset_id,
            "symbol": o.symbol,
            "asset_class": o.asset_class,
            "notional": o.notional,
            "qty": o.qty,
            "filled_qty": o.filled_qty,
            "filled_avg_price": o.filled_avg_price,
            "order_class": o.order_class,
            "order_type": o.order_type,
            "type": o.type,
            "side": o.side,
            "time_in_force": o.time_in_force,
            "limit_price": o.limit_price,
            "stop_price": o.stop_price,
            "trail_price": o.trail_price,
            "trail_percent": o.trail_percent,
            "extended_hours": o.extended_hours,
            "legs": o.legs,
            "status": o.status,
            "fail_message": o.fail_message,
            "execution_venue": o.execution_venue,
        }

    @tool
    def get_order(self, order_id: str = None) -> dict:
        """Read one order by id or client_order_id.

        Args:
            order_id: Order uuid or client_order_id.

        Returns:
            The Order, or error envelope.
        """
        if not order_id:
            return {"success": False, "code": 42210000, "message": "order_id required",
                    "description": "An order id must be provided."}
        if order_id in self.config.orders:
            return self._order_row(order_id)
        for oid, o in self.config.orders.items():
            if o.client_order_id == order_id:
                return self._order_row(oid)
        return {"success": False, "code": 40410000, "message": "order not found",
                "description": "No order exists for the given id."}

    @tool
    def list_orders(self, status: str = None, side: str = None, symbol: str = None,
                    after: str = None, until: str = None, limit: int = 50) -> dict:
        """List orders matching filters (newest first).

        Args:
            status: Filter by order status.
            side: Filter by side.
            symbol: Filter by ticker.
            after: Only created after this ISO timestamp.
            until: Only created before this ISO timestamp.
            limit: Maximum rows.

        Returns:
            List of Order rows.
        """
        results = []
        ids = sorted(self.config.orders.keys(),
                     key=lambda i: self.config.orders[i].created_at, reverse=True)
        for oid in ids:
            o = self.config.orders[oid]
            if status and o.status != status:
                continue
            if side and o.side != side:
                continue
            if symbol and o.symbol != symbol.upper():
                continue
            if after and o.created_at < after:
                continue
            if until and o.created_at >= until:
                continue
            results.append(self._order_row(oid))
            if len(results) >= limit:
                break
        return results

    @tool
    def cancel_order(self, order_id: str = None) -> dict:
        """Cancel an open order.

        Args:
            order_id: Order uuid.

        Returns:
            The canceled Order, or error envelope if not cancelable.
        """
        if not order_id or order_id not in self.config.orders:
            return {"success": False, "code": 40410000, "message": "order not found",
                    "description": "No order exists for the given id."}
        o = self.config.orders[order_id]
        if o.status not in ("new", "accepted", "partially_filled"):
            return {"success": False, "code": 42210000, "message": "order not cancelable",
                    "description": f"Order in status {o.status} is not cancelable."}
        o.status = "canceled"
        o.canceled_at = self._now()
        o.updated_at = self._now()
        return self._order_row(order_id)

    @tool
    def cancel_all_orders(self) -> dict:
        """Cancel all open orders.

        Args:
            None.

        Returns:
            List of canceled Orders.
        """
        canceled = []
        now = self._now()
        for oid, o in list(self.config.orders.items()):
            if o.status in ("new", "accepted", "partially_filled"):
                o.status = "canceled"
                o.canceled_at = now
                o.updated_at = now
                canceled.append(self._order_row(oid))
        return canceled

    @tool
    def replace_order(self, order_id: str = None, qty: str = None, limit_price: str = None,
                      stop_price: str = None, trail_price: str = None,
                      trail_percent: str = None) -> dict:
        """Replace an open order with a linked successor.

        Args:
            order_id: Order uuid to replace.
            qty: New target quantity.
            limit_price: New limit price.
            stop_price: New stop price.
            trail_price: New trail offset.
            trail_percent: New trail percent.

        Returns:
            The successor Order, or error envelope.
        """
        if not order_id or order_id not in self.config.orders:
            return {"success": False, "code": 40410000, "message": "order not found",
                    "description": "No order exists for the given id."}
        orig = self.config.orders[order_id]
        if orig.status not in ("new", "accepted", "partially_filled"):
            return {"success": False, "code": 42210000, "message": "order not replaceable",
                    "description": f"Order in status {orig.status} is not replaceable."}

        new_qty = qty if qty is not None else orig.qty
        carried = orig.filled_qty

        new_id = self._next_order_id()
        now = self._bump_time(self._now())
        succ = Order(
            id=new_id,
            client_order_id=new_id,
            created_at=now,
            updated_at=now,
            submitted_at=now,
            asset_id=orig.asset_id,
            symbol=orig.symbol,
            asset_class=orig.asset_class,
            qty=self._f(self._num(new_qty)) if new_qty is not None else None,
            notional=orig.notional,
            filled_qty=carried,
            filled_avg_price=orig.filled_avg_price,
            order_class=orig.order_class,
            order_type=orig.order_type,
            type=orig.type,
            side=orig.side,
            time_in_force=orig.time_in_force,
            limit_price=limit_price if limit_price is not None else orig.limit_price,
            stop_price=stop_price if stop_price is not None else orig.stop_price,
            trail_price=trail_price if trail_price is not None else orig.trail_price,
            trail_percent=trail_percent if trail_percent is not None else orig.trail_percent,
            extended_hours=orig.extended_hours,
            status="new",
            replaces=orig.id,
            is_closing=orig.is_closing,
        )
        self.config.orders[new_id] = succ
        orig.status = "replaced"
        orig.replaced_at = now
        orig.replaced_by = new_id
        orig.updated_at = now
        succ.status = "accepted"
        succ.updated_at = self._bump_time(succ.updated_at)
        self._work_order(succ)
        return self._order_row(new_id)

    @tool
    def list_executions(self, order_id: str = None, symbol: str = None,
                        from_: str = None, to: str = None, limit: int = 50) -> dict:
        """List the fills ledger.

        Args:
            order_id: Filter by parent order id.
            symbol: Filter by ticker.
            from_: Only executions at/after this timestamp.
            to: Only executions before this timestamp.
            limit: Maximum rows.

        Returns:
            List of Execution rows (newest first).
        """
        rows = [self._execution_row(eid) for eid in self.config.executions]
        if order_id:
            rows = [r for r in rows if r["order_id"] == order_id]
        if symbol:
            rows = [r for r in rows if r["symbol"] == symbol.upper()]
        if from_:
            rows = [r for r in rows if r["execution_time"] >= from_]
        if to:
            rows = [r for r in rows if r["execution_time"] < to]
        rows.sort(key=lambda r: r["execution_time"], reverse=True)
        return rows[:limit]

    def _execution_row(self, eid: str) -> dict:
        e = self.config.executions[eid]
        return {
            "id": e.id,
            "order_id": e.order_id,
            "symbol": e.symbol,
            "side": e.side,
            "qty": e.qty,
            "price": e.price,
            "trade_value": e.trade_value,
            "transaction_fee": e.transaction_fee,
            "net_amount": e.net_amount,
            "execution_time": e.execution_time,
            "average_fill_price": e.average_fill_price,
        }

    def _position_row(self, symbol: str) -> dict:
        pos = self.config.positions[symbol]
        asset = self.config.assets.get(symbol)
        current = self._mark_price(symbol)
        mv = self._num(pos.qty) * current if pos.side == "long" else self._num(pos.qty) * current
        signed_mv = mv if pos.side == "long" else -mv
        cb = self._num(pos.cost_basis)
        upl = (mv - cb) if pos.side == "long" else (cb - mv)
        uplpc = (upl / cb * 100.0) if cb else 0.0
        lastday = self._num(pos.lastday_price)
        intraday = (current - lastday) * self._num(pos.qty) if pos.side == "long" else (lastday - current) * self._num(pos.qty)
        intraday_pc = (intraday / (lastday * self._num(pos.qty)) * 100.0) if lastday and self._num(pos.qty) else 0.0
        change_today = current - lastday
        return {
            "asset_id": pos.asset_id,
            "symbol": pos.symbol,
            "exchange": pos.exchange,
            "asset_class": pos.asset_class,
            "avg_entry_price": pos.avg_entry_price,
            "qty": pos.qty,
            "side": pos.side,
            "market_value": self._f(signed_mv),
            "cost_basis": pos.cost_basis,
            "unrealized_pl": self._f(upl),
            "unrealized_plpc": self._f(uplpc),
            "unrealized_intraday_pl": self._f(intraday),
            "unrealized_intraday_plpc": self._f(intraday_pc),
            "current_price": pos.current_price,
            "lastday_price": pos.lastday_price,
            "change_today": self._f(change_today),
            "qty_available": pos.qty_available,
            "bought_avg_price": pos.bought_avg_price,
            "bought_date": pos.bought_date,
            "sells_avg_price": pos.sells_avg_price,
            "sells_date": pos.sells_date,
            "is_closing": pos.is_closing and self._is_zero_qty(pos.qty),
        }

    @tool
    def get_position(self, symbol: str = None) -> dict:
        """Read one open position with P&L.

        Args:
            symbol: Ticker.

        Returns:
            Position row, or 4042 refusal if none.
        """
        if not symbol:
            return {"success": False, "code": 42210000, "message": "symbol required",
                    "description": "A symbol must be provided."}
        symbol = symbol.upper()
        if symbol not in self.config.positions or self._is_zero_qty(self.config.positions[symbol].qty):
            return {"success": False, "code": 4042, "message": "position does not exist",
                    "description": "There is no open position for this symbol."}
        return self._position_row(symbol)

    @tool
    def list_positions(self) -> dict:
        """List open positions.

        Args:
            None.

        Returns:
            List of open Position rows.
        """
        result = []
        for sym in sorted(self.config.positions.keys()):
            pos = self.config.positions[sym]
            if self._is_zero_qty(pos.qty):
                continue
            result.append(self._position_row(sym))
        return result

    @tool
    def close_position(self, symbol: str = None) -> dict:
        """Liquidate an open position entirely with an opposite market order.

        Args:
            symbol: Ticker of the position to close.

        Returns:
            The liquidation Order, or 4042 refusal.
        """
        if not symbol:
            return {"success": False, "code": 42210000, "message": "symbol required",
                    "description": "A symbol must be provided."}
        symbol = symbol.upper()
        pos = self.config.positions.get(symbol)
        if pos is None or self._is_zero_qty(pos.qty):
            return {"success": False, "code": 4042, "message": "position does not exist",
                    "description": "There is no open position for this symbol."}
        closing_side = "sell" if pos.side == "long" else "buy"
        qty = pos.qty
        result = self.create_order(
            symbol=symbol,
            side=closing_side,
            qty=qty,
            time_in_force="day",
            type="market",
        )
        if "code" in result and "error" not in result:
            # refusal - pass through
            return result
        return result

    @tool
    def list_settlements(self, status: str = None, trade_date_from: str = None,
                         trade_date_to: str = None) -> dict:
        """List the T+1 settlement net ledger.

        Args:
            status: pending/settled/failed filter.
            trade_date_from: Only settlements with trade_date at/after this date.
            trade_date_to: Only settlements with trade_date before this date.

        Returns:
            List of Settlement rows (newest first).
        """
        rows = []
        for sid in sorted(self.config.settlements.keys(),
                          key=lambda i: self.config.settlements[i].trade_date, reverse=True):
            s = self.config.settlements[sid]
            if status and s.status != status:
                continue
            if trade_date_from and s.trade_date < trade_date_from:
                continue
            if trade_date_to and s.trade_date >= trade_date_to:
                continue
            rows.append({
                "id": s.id,
                "trade_date": s.trade_date,
                "settle_date": s.settle_date,
                "symbol": s.symbol,
                "side": s.side,
                "quantity": s.quantity,
                "amount": s.amount,
                "status": s.status,
                "settled_at": s.settled_at,
                "counterparty": s.counterparty,
            })
        return rows

    @tool
    def list_cash_transactions(self, type: str = None, from_: str = None,
                               to: str = None) -> dict:
        """List the account cash ledger.

        Args:
            type: Cash transaction type filter.
            from_: Only recorded at/after this timestamp.
            to: Only recorded before this timestamp.

        Returns:
            List of CashTransaction rows (newest first).
        """
        rows = []
        for tid in sorted(self.config.cash_transactions.keys(),
                          key=lambda i: self.config.cash_transactions[i].recorded_at, reverse=True):
            t = self.config.cash_transactions[tid]
            if type and t.type != type:
                continue
            if from_ and t.recorded_at < from_:
                continue
            if to and t.recorded_at >= to:
                continue
            rows.append({
                "id": t.id,
                "type": t.type,
                "symbol": t.symbol,
                "asset_id": t.asset_id,
                "amount": t.amount,
                "trade_date": t.trade_date,
                "settle_date": t.settle_date,
                "recorded_at": t.recorded_at,
                "available_after": t.available_after,
            })
        return rows

    @tool
    def list_corporate_actions(self, symbol: str = None, type: str = None,
                               status: str = None) -> dict:
        """List inbound corporate actions.

        Args:
            symbol: Ticker filter.
            type: Type filter.
            status: announced/applied filter.

        Returns:
            List of CorporateAction rows.
        """
        rows = []
        for aid in sorted(self.config.corporate_actions.keys()):
            a = self.config.corporate_actions[aid]
            if symbol and a.symbol != symbol.upper():
                continue
            if type and a.type != type:
                continue
            if status and a.status != status:
                continue
            rows.append({
                "id": a.id,
                "symbol": a.symbol,
                "type": a.type,
                "amount": a.amount,
                "ex_date": a.ex_date,
                "record_date": a.record_date,
                "pay_date": a.pay_date,
                "status": a.status,
                "description": a.description,
            })
        return rows

    @tool
    def apply_corporate_action(self, corporate_action_id: str = None) -> dict:
        """Apply a corporate action on/after its ex/pay date.

        Args:
            corporate_action_id: Corporate action uuid.

        Returns:
            The applied CorporateAction.
        """
        if not corporate_action_id or corporate_action_id not in self.config.corporate_actions:
            return {"success": False, "code": 40410000, "message": "corporate action not found",
                    "description": "No corporate action exists for the given id."}
        a = self.config.corporate_actions[corporate_action_id]
        today = date.fromisoformat(self._today())
        if a.status == "applied":
            return {
                "id": a.id, "symbol": a.symbol, "type": a.type, "amount": a.amount,
                "ex_date": a.ex_date, "record_date": a.record_date, "pay_date": a.pay_date,
                "status": a.status, "description": a.description,
            }
        ex = date.fromisoformat(a.ex_date)
        if today < ex:
            return {"success": False, "code": 42210000, "message": "corporate action not yet applicable",
                    "description": "The ex date has not yet been reached; the action cannot be applied."}

        if a.type == "split":
            old_sym = a.symbol
            old_new = a.amount.split(":")
            old_ratio = float(old_new[0])
            new_ratio = float(old_new[1])
            if old_sym in self.config.positions:
                pos = self.config.positions[old_sym]
                qty = self._num(pos.qty)
                new_qty = qty * new_ratio / old_ratio
                new_avg = self._num(pos.avg_entry_price) * old_ratio / new_ratio
                pos.qty = self._f(new_qty)
                pos.avg_entry_price = self._f(new_avg)
                pos.cost_basis = self._f(self._num(pos.cost_basis) * (new_qty / qty) if qty else 0.0)
                pos.qty_available = self._f(self._num(pos.qty_available) * new_ratio / old_ratio)
            # zero-value split adjustment
            cash_txn = CashTransaction(
                id=self._next_cash_id(),
                type="split_adjustment",
                symbol=old_sym,
                amount="0.00",
                recorded_at=self._now(),
                available_after=self._f(self._cash()),
            )
            self.config.cash_transactions[cash_txn.id] = cash_txn
        elif a.type == "dividend":
            shares = 0.0
            if a.symbol in self.config.positions:
                pos = self.config.positions[a.symbol]
                shares = self._num(pos.qty)
            credit = shares * self._num(a.amount)
            if credit > 0:
                cash_after = self._f(self._cash() + credit)
                cash_txn = CashTransaction(
                    id=self._next_cash_id(),
                    type="dividend",
                    symbol=a.symbol,
                    amount=self._f(credit),
                    recorded_at=self._now(),
                    available_after=cash_after,
                )
                self.config.cash_transactions[cash_txn.id] = cash_txn
                self._sync_seed_cash()
        elif a.type in ("name_change", "merger"):
            old_sym = a.symbol
            new_sym = a.description.strip() if a.description.strip() else old_sym
            if old_sym in self.config.positions:
                pos = self.config.positions[old_sym]
                pos.symbol = new_sym
                self.config.positions[new_sym] = pos
                del self.config.positions[old_sym]
            for s in self.config.settlements.values():
                if s.symbol == old_sym and s.status != "settled":
                    s.symbol = new_sym
            for o in self.config.orders.values():
                if o.symbol == old_sym:
                    o.symbol = new_sym
            if old_sym in self.config.assets:
                asset = self.config.assets.pop(old_sym)
                asset.symbol = new_sym
                self.config.assets[new_sym] = asset

        a.status = "applied"
        return {
            "id": a.id, "symbol": a.symbol, "type": a.type, "amount": a.amount,
            "ex_date": a.ex_date, "record_date": a.record_date, "pay_date": a.pay_date,
            "status": a.status, "description": a.description,
        }

    @tool
    def list_deadlines(self, kind: str = None, due_from: str = None, due_to: str = None,
                       status: str = None, horizon_days: int = 30) -> dict:
        """List the derived dated-obligation inventory.

        Args:
            kind: Filter by deadline kind.
            due_from: Only due at/after this date.
            due_to: Only due before this date.
            status: due/due_soon/overdue/satisfied filter.
            horizon_days: Only within this many days (default 30).

        Returns:
            List of Deadline rows.
        """
        today = date.fromisoformat(self._today())
        rows = []

        # settlement_due
        seq = 0
        for sid in sorted(self.config.settlements.keys()):
            s = self.config.settlements[sid]
            if s.status != "pending":
                continue
            seq += 1
            due = date.fromisoformat(s.settle_date)
            dr = (due - today).days
            status_s = self._deadline_status(dr)
            consequence = ("Sale proceeds remain unavailable to Reg-T buying power until this settles."
                           if s.side == "sell" else "Buy debit settles against cash at T+1.")
            rows.append({
                "deadline_id": f"set-{seq:04d}",
                "kind": "settlement_due",
                "subject_type": "settlement",
                "subject_id": s.id,
                "trade_date": s.trade_date,
                "due_at": s.settle_date,
                "days_remaining": dr,
                "status": status_s,
                "consequence": consequence,
            })

        # ex_date / pay_date for announced actions
        for aid in sorted(self.config.corporate_actions.keys()):
            a = self.config.corporate_actions[aid]
            if a.status != "announced":
                continue
            ex = date.fromisoformat(a.ex_date)
            ex_dr = (ex - today).days
            rows.append({
                "deadline_id": f"ex-{aid[:4]}",
                "kind": "ex_date",
                "subject_type": "corporate_action",
                "subject_id": a.id,
                "due_at": a.ex_date,
                "days_remaining": ex_dr,
                "status": self._deadline_status(ex_dr),
                "consequence": "Position adjustment or cash crediting pending application.",
            })
            pay = date.fromisoformat(a.pay_date)
            pay_dr = (pay - today).days
            rows.append({
                "deadline_id": f"pay-{aid[:4]}",
                "kind": "pay_date",
                "subject_type": "corporate_action",
                "subject_id": a.id,
                "due_at": a.pay_date,
                "days_remaining": pay_dr,
                "status": self._deadline_status(pay_dr),
                "consequence": "Dividend cash crediting on pay date.",
            })

        # margin_call
        account = self._build_account()
        if (self._num(account["equity"]) < self._num(account["maintenance_margin"])) or self._has_failed_settlement():
            rows.append({
                "deadline_id": "mgn-0001",
                "kind": "margin_call",
                "subject_type": "account",
                "subject_id": self.config.profile.account_id,
                "due_at": self._today(),
                "days_remaining": 0,
                "status": "due",
                "consequence": "failed settlement or equity below maintenance margin: trading_blocked until resolved.",
            })

        # sell_to_cover for uncovered shorts
        for sym in sorted(self.config.positions.keys()):
            pos = self.config.positions[sym]
            if pos.side == "short" and self._num(pos.qty) > 0:
                rows.append({
                    "deadline_id": f"stc-{sym[:4]}",
                    "kind": "sell_to_cover",
                    "subject_type": "position",
                    "subject_id": sym,
                    "due_at": self._today(),
                    "days_remaining": 0,
                    "status": "due",
                    "consequence": "Short position requires delivery coverage; failure triggers settlement failed + margin call.",
                })

        # pdt_window
        window_dates = self._business_days_before(today, 5)
        if window_dates:
            window_end = window_dates[-1]
            dr = (window_end - today).days
            rows.append({
                "deadline_id": "pdt-0001",
                "kind": "pdt_window",
                "subject_type": "account",
                "subject_id": self.config.profile.account_id,
                "trade_date": window_end.strftime("%Y-%m-%d"),
                "due_at": window_end.strftime("%Y-%m-%d"),
                "days_remaining": dr,
                "status": self._deadline_status(dr),
                "consequence": "Rolling 5-business-day day-trade window for PDT reclassification.",
            })

        # Filter
        filtered = []
        for r in rows:
            if kind and r["kind"] != kind:
                continue
            if due_from and r["due_at"] < due_from:
                continue
            if due_to and r["due_at"] >= due_to:
                continue
            if status and r["status"] != status:
                continue
            if r["days_remaining"] > horizon_days:
                continue
            filtered.append(r)
        filtered.sort(key=lambda r: r["due_at"])
        return filtered

    @staticmethod
    def _deadline_status(dr: int) -> str:
        if dr < 0:
            return "overdue"
        if dr == 0:
            return "due"
        if dr <= 2:
            return "due_soon"
        return "satisfied"

    @tool
    def check_compliance(self, as_of_date: str = None) -> dict:
        """Run a desk-wide rule sweep.

        Args:
            as_of_date: Projection date; defaults to today.

        Returns:
            List of violations.
        """
        violations = []
        account = self._build_account()

        # Margin call: equity below maintenance, or any failed settlement (which
        # keeps trading_blocked until the delivery/cash shortfall is resolved).
        margin_call = (self._num(account["equity"]) < self._num(account["maintenance_margin"])) or self._has_failed_settlement()
        if margin_call:
            violations.append({
                "subject_type": "account",
                "subject_id": account["id"],
                "rule": "maintenance_margin",
                "level": "error",
                "detail": (f"equity {account['equity']} is below the maintenance margin {account['maintenance_margin']}"
                            if self._num(account["equity"]) < self._num(account["maintenance_margin"])
                            else "a settlement failed on delivery/cash shortfall, forcing a margin call"),
                "remedy": "Cover the short or fund the cash shortfall to clear the failed settlement and lift trading_blocked",
                "citation": "FINRA 4210",
            })

        # Overdue settlements
        today = date.fromisoformat(self._today())
        for sid in sorted(self.config.settlements.keys()):
            s = self.config.settlements[sid]
            if s.status == "pending" and date.fromisoformat(s.settle_date) < today:
                violations.append({
                    "subject_type": "settlement",
                    "subject_id": s.id,
                    "rule": "settlement_due",
                    "level": "error",
                    "detail": f"Settlement {s.side} {s.symbol} due {s.settle_date} is overdue",
                    "remedy": "Fund the delivery/cash shortfall to settle",
                    "citation": "SEC 15c6-1",
                })

        # Failed settlements
        for sid in sorted(self.config.settlements.keys()):
            s = self.config.settlements[sid]
            if s.status == "failed":
                violations.append({
                    "subject_type": "settlement",
                    "subject_id": s.id,
                    "rule": "settlement_failed",
                    "level": "error",
                    "detail": f"Settlement {s.symbol} {s.side} failed on delivery",
                    "remedy": "Cover the short or fund the shortfall",
                    "citation": "NSCC",
                })

        # PDT window
        if self._daytrade_count() > self.config.profile.pdt_max_day_trades:
            violations.append({
                "subject_type": "account",
                "subject_id": account["id"],
                "rule": "pattern_day_trader",
                "level": "error",
                "detail": f"daytrade_count {account['daytrade_count']} exceeds pdt_max_day_trades {self.config.profile.pdt_max_day_trades}",
                "remedy": "Maintain equity above $25,000 or reduce day trades",
                "citation": "FINRA 4210",
            })

        # trade suspended
        if account["trade_suspended_by_pat"]:
            violations.append({
                "subject_type": "account",
                "subject_id": account["id"],
                "rule": "trade_suspended_by_pat",
                "level": "warning",
                "detail": "Only closing transactions accepted while equity below pdt_min_equity",
                "remedy": "Deposit cash to raise equity above pdt_min_equity",
                "citation": "FINRA 4210",
            })

        # Uncovered short deliveries
        for sym in sorted(self.config.positions.keys()):
            pos = self.config.positions[sym]
            if pos.side == "short" and self._num(pos.qty) > 0:
                violations.append({
                    "subject_type": "position",
                    "subject_id": sym,
                    "rule": "short_delivery",
                    "level": "warning",
                    "detail": f"Short position {sym} requires delivery coverage",
                    "remedy": "Buy to cover the short position",
                    "citation": "NSCC",
                })

        return violations

    @tool
    def advance_clock(self, target: str = None) -> dict:
        """Advance the simulated clock and process time-driven transitions.

        Args:
            target: ISO date or datetime after current_time.

        Returns:
            The new Clock projection.
        """
        if not target:
            return {"success": False, "code": 42210000, "message": "invalid target time",
                    "description": "Target must be after the current clock time."}
        tgt = target.replace("Z", "+00:00")
        if "T" not in tgt:
            tgt = tgt + "T00:00:00+00:00"
        try:
            target_dt = datetime.fromisoformat(tgt)
        except ValueError:
            return {"success": False, "code": 42210000, "message": "invalid target time",
                    "description": "Target must be a valid ISO date or datetime."}
        now_dt = self._parse_time(self._now())
        if target_dt <= now_dt:
            return {"success": False, "code": 42210000, "message": "invalid target time",
                    "description": "Target must be after the current clock time."}
        new_ts = target_dt.isoformat().replace("+00:00", "Z")
        old_date = date.fromisoformat(self._today())
        self.config.current_time = new_ts
        new_date = date.fromisoformat(self._today())

        # 1. Settle pending settlements whose settle_date reached; re-evaluate
        #    previously failed settlements once the short/cash shortfall is resolved.
        for sid in list(self.config.settlements.keys()):
            s = self.config.settlements[sid]
            if date.fromisoformat(s.settle_date) > new_date:
                continue
            # The delivery/cash failure condition still holds for this settlement.
            current_failure = False
            if s.side == "sell":
                pos = self.config.positions.get(s.symbol)
                if pos is not None and pos.side == "short" and self._num(pos.qty) > 0:
                    current_failure = True
            elif s.side == "buy":
                if self._cash() < abs(self._num(s.amount)) - 0.001:
                    current_failure = True
            if s.status == "pending":
                if current_failure:
                    s.status = "failed"
                else:
                    s.status = "settled"
                    s.settled_at = new_ts
            elif s.status == "failed" and not current_failure:
                # The short is now covered (or the cash funded), so the delivery/cash
                # shortfall block lifts and this settlement settles on this advance.
                s.status = "settled"
                s.settled_at = new_ts

        # 2. Expire 90-day gtc orders
        for oid in list(self.config.orders.keys()):
            o = self.config.orders[oid]
            if o.time_in_force == "gtc" and o.status in ("accepted", "new", "partially_filled"):
                created = date.fromisoformat(self._parse_time(o.created_at).strftime("%Y-%m-%d"))
                if (new_date - created).days >= 90:
                    o.status = "expired"
                    o.expired_at = new_ts
                    o.updated_at = new_ts

        return self.get_clock()


TOOL_CLASS = BrokerageTradingSettlementDesk