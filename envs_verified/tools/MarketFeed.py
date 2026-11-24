"""MarketFeed: simulated market-data desk for the Tidewater Investment Club.

The module holds the complete MarketFeed state (instrument master, dated daily
price-series publications, quote snapshots and the closed reference catalogues)
plus the public tools the signed-in market-data operator uses to publish, correct
and read that data. It holds no watchlists, cash, positions, orders or fund NAVs.
"""

from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, ConfigDict, Field

from src.utils.decorator import tool

BarInput = Dict[str, Union[float, int, str, None]]
ScalarInput = Union[str, int, float, None]

DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]

ASSET_CLASSES = ("equity", "currency_pair", "digital_asset")
DIGITAL_BASE_CODES = ("BTC", "ETH")
EXCHANGE_CALENDAR = {
    "XNYS": "US_EQUITY",
    "XNAS": "US_EQUITY",
    "FX_OTC": "FX_24_5",
    "CRYPTO": "CRYPTO_24_7",
}
EXCHANGE_FOR_CLASS = {
    "equity": ("XNYS", "XNAS"),
    "currency_pair": ("FX_OTC",),
    "digital_asset": ("CRYPTO",),
}
PRECISION_RANGE = {"equity": (2, 2), "currency_pair": (4, 6), "digital_asset": (2, 8)}
SERIES_STATUSES = ("active", "superseded", "retracted")
QUOTE_STATUSES = ("current", "superseded")


# ---------------------------------------------------------------------------
# reference catalogues (closed, seeded once)
# ---------------------------------------------------------------------------
def _seed_asset_classes() -> List[dict]:
    return [
        {"asset_class": "equity", "label": "Equity", "has_volume": True, "has_adjusted_close": True},
        {
            "asset_class": "currency_pair",
            "label": "Currency pair",
            "has_volume": False,
            "has_adjusted_close": False,
        },
        {
            "asset_class": "digital_asset",
            "label": "Digital asset",
            "has_volume": True,
            "has_adjusted_close": False,
        },
    ]


def _seed_currencies() -> List[dict]:
    rows = [
        ("USD", "United States Dollar", 2),
        ("CAD", "Canadian Dollar", 2),
        ("EUR", "Euro", 2),
        ("GBP", "Pound Sterling", 2),
        ("JPY", "Japanese Yen", 0),
        ("CHF", "Swiss Franc", 2),
        ("AUD", "Australian Dollar", 2),
    ]
    return [{"code": c, "name": n, "minor_units": u} for c, n, u in rows]


def _seed_exchanges() -> List[dict]:
    return [
        {
            "exchange_code": "XNYS",
            "name": "New York Stock Exchange",
            "timezone": "America/New_York",
            "calendar_code": "US_EQUITY",
        },
        {
            "exchange_code": "XNAS",
            "name": "Nasdaq",
            "timezone": "America/New_York",
            "calendar_code": "US_EQUITY",
        },
        {
            "exchange_code": "FX_OTC",
            "name": "Off-exchange foreign exchange",
            "timezone": "UTC",
            "calendar_code": "FX_24_5",
        },
        {
            "exchange_code": "CRYPTO",
            "name": "Digital-asset market",
            "timezone": "UTC",
            "calendar_code": "CRYPTO_24_7",
        },
    ]


def _seed_calendars() -> List[dict]:
    return [
        {
            "calendar_code": "US_EQUITY",
            "trading_days": "Mon-Fri",
            "session_open_local": "09:30",
            "session_close_local": "16:00",
            "timezone": "America/New_York",
            "holidays": ["2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25"],
        },
        {
            "calendar_code": "FX_24_5",
            "trading_days": "Mon-Fri",
            "session_open_local": "00:00",
            "session_close_local": "24:00",
            "timezone": "UTC",
            "holidays": [],
        },
        {
            "calendar_code": "CRYPTO_24_7",
            "trading_days": "Mon-Sun",
            "session_open_local": "00:00",
            "session_close_local": "24:00",
            "timezone": "UTC",
            "holidays": [],
        },
    ]


# ---------------------------------------------------------------------------
# seed instruments, series and quotes (opening world)
# ---------------------------------------------------------------------------
_SEED_INSTRUMENT_ROWS = [
    ("AAPL", "USD", "Apple Inc.", "equity", None, "XNAS", "US_EQUITY", 2),
    ("MSFT", "USD", "Microsoft Corporation", "equity", None, "XNAS", "US_EQUITY", 2),
    ("EUR/USD", "USD", "Euro / US Dollar", "currency_pair", "EUR", "FX_OTC", "FX_24_5", 5),
    ("BTC/USD", "USD", "Bitcoin", "digital_asset", "BTC", "CRYPTO", "CRYPTO_24_7", 2),
    ("GBP/USD", "USD", "British Pound / US Dollar", "currency_pair", "GBP", "FX_OTC", "FX_24_5", 5),
]

_BAR_ROWS = {
    "AAPL": [
        ("2026-07-13", 208.10, 210.40, 207.55, 209.80, 48200000.0, 209.80),
        ("2026-07-14", 209.95, 212.30, 209.10, 211.75, 51100000.0, 211.75),
        ("2026-07-15", 211.60, 213.05, 210.20, 210.90, 44600000.0, 210.90),
        ("2026-07-16", 210.55, 212.80, 209.95, 212.35, 47800000.0, 212.35),
        ("2026-07-17", 212.50, 214.60, 211.85, 214.10, 52300000.0, 214.10),
    ],
    "MSFT": [
        ("2026-07-13", 502.30, 506.10, 500.90, 505.20, 22100000.0, 505.20),
        ("2026-07-14", 505.40, 509.85, 504.10, 508.60, 24500000.0, 508.60),
        ("2026-07-15", 508.20, 510.05, 504.70, 506.10, 23800000.0, 506.10),
        ("2026-07-16", 506.35, 511.20, 505.80, 510.45, 25900000.0, 510.45),
        ("2026-07-17", 510.60, 514.30, 509.40, 513.25, 27400000.0, 513.25),
    ],
    "EUR/USD": [
        ("2026-07-13", 1.15720, 1.16010, 1.15625, 1.15905, None, None),
        ("2026-07-14", 1.15910, 1.16240, 1.15835, 1.16120, None, None),
        ("2026-07-15", 1.16125, 1.16380, 1.15960, 1.16045, None, None),
        ("2026-07-16", 1.16050, 1.16295, 1.15890, 1.15990, None, None),
        ("2026-07-17", 1.15980, 1.16410, 1.15855, 1.16245, None, None),
    ],
    "BTC/USD": [
        ("2026-07-13", 63250.40, 63980.40, 63010.55, 63500.10, 24510.75, None),
        ("2026-07-14", 63500.10, 64420.85, 63250.30, 64180.60, 26840.20, None),
        ("2026-07-15", 64180.60, 64810.25, 63520.15, 63740.90, 25120.55, None),
        ("2026-07-16", 63740.90, 64720.45, 63390.70, 64710.20, 23470.10, None),
        ("2026-07-17", 64710.20, 65340.00, 64180.75, 65120.40, 19870.25, None),
    ],
    "GBP/USD": [
        ("2026-07-13", 1.33820, 1.34150, 1.33690, 1.34010, None, None),
        ("2026-07-14", 1.34005, 1.34420, 1.33915, 1.34280, None, None),
        ("2026-07-15", 1.34275, 1.34510, 1.33860, 1.33950, None, None),
        ("2026-07-16", 1.33945, 1.34300, 1.33780, 1.34165, None, None),
        ("2026-07-17", 1.34170, 1.34595, 1.34025, 1.34440, None, None),
    ],
}

_SEED_SERIES_ROWS = [
    ("SER-0001", "AAPL", "USD"),
    ("SER-0002", "MSFT", "USD"),
    ("SER-0003", "EUR/USD", "USD"),
    ("SER-0004", "BTC/USD", "USD"),
    ("SER-0005", "GBP/USD", "USD"),
]

_SEED_QUOTE_ROWS = [
    {
        "quote_ref": "QTE-0001", "symbol": "AAPL", "quote_currency": "USD",
        "last_trading_day": "2026-07-17", "price": 214.10, "open": 212.50, "high": 214.60,
        "low": 211.85, "previous_close": 212.35, "volume": 52300000.0, "bid": None,
        "ask": None, "as_of": "2026-07-17T20:30:00+00:00",
    },
    {
        "quote_ref": "QTE-0002", "symbol": "MSFT", "quote_currency": "USD",
        "last_trading_day": "2026-07-17", "price": 513.25, "open": 510.60, "high": 514.30,
        "low": 509.40, "previous_close": 510.45, "volume": 27400000.0, "bid": None,
        "ask": None, "as_of": "2026-07-17T20:30:00+00:00",
    },
    {
        "quote_ref": "QTE-0003", "symbol": "EUR/USD", "quote_currency": "USD",
        "last_trading_day": "2026-07-17", "price": 1.16245, "open": 1.15980, "high": 1.16410,
        "low": 1.15855, "previous_close": 1.15990, "volume": None, "bid": 1.16240,
        "ask": 1.16250, "as_of": "2026-07-18T00:05:00+00:00",
    },
    {
        "quote_ref": "QTE-0004", "symbol": "BTC/USD", "quote_currency": "USD",
        "last_trading_day": "2026-07-17", "price": 65120.40, "open": 64710.20, "high": 65340.00,
        "low": 64180.75, "previous_close": 63500.10, "volume": 19870.25, "bid": None,
        "ask": None, "as_of": "2026-07-18T00:05:00+00:00",
    },
    {
        "quote_ref": "QTE-0005", "symbol": "GBP/USD", "quote_currency": "USD",
        "last_trading_day": "2026-07-17", "price": 1.34440, "open": 1.34170, "high": 1.34595,
        "low": 1.34025, "previous_close": 1.34165, "volume": None, "bid": 1.34435,
        "ask": 1.34445, "as_of": "2026-07-18T00:05:00+00:00",
    },
]


def _seed_instruments() -> Dict[str, "Instrument"]:
    out: Dict[str, Instrument] = {}
    for symbol, qc, name, cls, base, exch, cal, prec in _SEED_INSTRUMENT_ROWS:
        inst = Instrument(
            symbol=symbol,
            quote_currency=qc,
            name=name,
            asset_class=cls,
            base_currency=base,
            exchange_code=exch,
            trading_calendar_code=cal,
            price_precision=prec,
            status="active",
            retired_at=None,
            retirement_reason=None,
            created_at="2026-07-06T13:00:00+00:00",
            updated_at="2026-07-06T13:00:00+00:00",
        )
        out[f"{symbol}|{qc}"] = inst
    return out


def _seed_bars(symbol: str, quote_currency: str) -> List["DailyBar"]:
    return [
        DailyBar(
            date=row[0],
            open=row[1],
            high=row[2],
            low=row[3],
            close=row[4],
            volume=row[5],
            adjusted_close=row[6],
            currency=quote_currency,
            bar_status="final",
            correction_reason=None,
            corrected_at=None,
            revisions=[],
        )
        for row in _BAR_ROWS[symbol]
    ]


def _seed_series() -> Dict[str, "PriceSeriesPublication"]:
    out: Dict[str, PriceSeriesPublication] = {}
    for ref, symbol, qc in _SEED_SERIES_ROWS:
        bars = _seed_bars(symbol, qc)
        out[ref] = PriceSeriesPublication(
            series_ref=ref,
            symbol=symbol,
            quote_currency=qc,
            interval_start=bars[0].date,
            interval_end=bars[-1].date,
            source="Alpha Vantage daily",
            as_of="2026-07-18T20:10:00+00:00",
            published_at="2026-07-18T20:15:00+00:00",
            bar_count=len(bars),
            status="active",
            supersedes=None,
            superseded_by=None,
            revision_reason=None,
            retracted_at=None,
            retraction_reason=None,
            bars=bars,
        )
    return out


def _seed_quotes() -> Dict[str, "Quote"]:
    out: Dict[str, Quote] = {}
    for row in _SEED_QUOTE_ROWS:
        change = round(row["price"] - row["previous_close"], 8)
        pct = round((row["price"] - row["previous_close"]) / row["previous_close"] * 100.0, 4)
        out[row["quote_ref"]] = Quote(
            change=change, change_percent=pct, status="current", superseded_by=None, **row
        )
    return out


# ---------------------------------------------------------------------------
# calendar / parsing helpers
# ---------------------------------------------------------------------------
def _parse_instant(value: object) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _fmt_instant(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _parse_date(value: object) -> Optional[date]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    try:
        parsed = datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None
    if parsed.isoformat() != text:
        return None
    return parsed


def _number(value: object) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def _nth_sunday(year: int, month: int, nth: int) -> date:
    first = date(year, month, 1)
    first_sunday = first + timedelta(days=(6 - first.weekday()) % 7)
    return first_sunday + timedelta(days=7 * (nth - 1))


def _ny_offset_hours(day: date) -> int:
    if _nth_sunday(day.year, 3, 2) <= day < _nth_sunday(day.year, 11, 1):
        return -4
    return -5


def _is_trading_day(calendar: "TradingCalendar", day: date) -> bool:
    if day.isoformat() in calendar.holidays:
        return False
    if calendar.calendar_code == "CRYPTO_24_7":
        return True
    return day.weekday() < 5


def _session_close_utc(calendar: "TradingCalendar", day: date) -> datetime:
    if calendar.calendar_code == "US_EQUITY":
        local_close = datetime(day.year, day.month, day.day, 16, 0, tzinfo=timezone.utc)
        return local_close - timedelta(hours=_ny_offset_hours(day))
    midnight = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    return midnight + timedelta(days=1)


def _trading_days(calendar: "TradingCalendar", start: date, end: date) -> List[str]:
    out: List[str] = []
    cursor = start
    while cursor <= end:
        if _is_trading_day(calendar, cursor):
            out.append(cursor.isoformat())
        cursor += timedelta(days=1)
    return out


def _calendar_days(start: date, end: date) -> List[str]:
    out: List[str] = []
    cursor = start
    while cursor <= end:
        out.append(cursor.isoformat())
        cursor += timedelta(days=1)
    return out


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------
class AssetClass(BaseModel):
    asset_class: Literal["equity", "currency_pair", "digital_asset"] = Field(
        description="Closed asset-class code."
    )
    label: str = Field(description="Human-readable label.")
    has_volume: bool = Field(description="Whether bars and quotes of this class carry volume.")
    has_adjusted_close: bool = Field(description="Whether bars of this class carry adjusted_close.")


class Currency(BaseModel):
    code: str = Field(description="ISO 4217 alphabetic code.")
    name: str = Field(description="Currency name.")
    minor_units: int = Field(description="Decimal places of the currency's minor unit.", ge=0)


class Exchange(BaseModel):
    exchange_code: str = Field(description="Exchange or market code.")
    name: str = Field(description="Exchange name.")
    timezone: str = Field(description="IANA time zone of the venue.")
    calendar_code: str = Field(description="Trading calendar the venue follows.")


class TradingCalendar(BaseModel):
    calendar_code: str = Field(description="Calendar code.")
    trading_days: str = Field(description="Trading weekdays.")
    session_open_local: str = Field(description="Session open in the calendar's local time.")
    session_close_local: str = Field(description="Session close in the calendar's local time.")
    timezone: str = Field(description="IANA time zone the session times are stated in.")
    holidays: List[str] = Field(default_factory=list, description="Dated non-trading days.")


class Instrument(BaseModel):
    symbol: str = Field(description="Vendor-style ticker; BASE/QUOTE for pairs and digital assets.")
    quote_currency: str = Field(description="ISO 4217 code every price of this instrument uses.")
    name: str = Field(description="Display name.")
    asset_class: Literal["equity", "currency_pair", "digital_asset"] = Field(
        description="Closed asset class."
    )
    base_currency: Optional[str] = Field(
        default=None, description="ISO 4217 base code for a pair, BTC/ETH for a digital asset, null for equity."
    )
    exchange_code: Literal["XNYS", "XNAS", "FX_OTC", "CRYPTO"] = Field(description="Venue code.")
    trading_calendar_code: Literal["US_EQUITY", "FX_24_5", "CRYPTO_24_7"] = Field(
        description="Calendar derived from the venue."
    )
    price_precision: int = Field(description="Decimal places for published prices.", ge=0, le=8)
    status: Literal["active", "retired"] = Field(default="active", description="active or retired.")
    retired_at: Optional[str] = Field(default=None, description="ISO 8601 instant of retirement.")
    retirement_reason: Optional[str] = Field(default=None, description="Retained retirement reason.")
    created_at: str = Field(description="ISO 8601 instant the instrument was published.")
    updated_at: str = Field(description="ISO 8601 instant of the latest change.")


class BarRevision(BaseModel):
    replaced_at: str = Field(description="ISO 8601 instant the value set was replaced.")
    reason: str = Field(description="Correction reason recorded with the replacement.")
    open: float = Field(description="Replaced open price.")
    high: float = Field(description="Replaced high price.")
    low: float = Field(description="Replaced low price.")
    close: float = Field(description="Replaced close price.")
    volume: Optional[float] = Field(default=None, description="Replaced volume.")
    adjusted_close: Optional[float] = Field(default=None, description="Replaced adjusted close.")


class DailyBar(BaseModel):
    date: str = Field(description="Trading date YYYY-MM-DD in the instrument's calendar.")
    open: float = Field(description="Opening price in the quote currency.")
    high: float = Field(description="Session high in the quote currency.")
    low: float = Field(description="Session low in the quote currency.")
    close: float = Field(description="Closing price in the quote currency.")
    volume: Optional[float] = Field(default=None, description="Volume, null for currency pairs.")
    adjusted_close: Optional[float] = Field(
        default=None, description="Adjusted close, equities only."
    )
    currency: str = Field(description="Quote currency echoed on every price.")
    bar_status: Literal["final", "corrected"] = Field(default="final", description="final or corrected.")
    correction_reason: Optional[str] = Field(default=None, description="Latest correction reason.")
    corrected_at: Optional[str] = Field(default=None, description="ISO 8601 instant of the latest correction.")
    revisions: List[BarRevision] = Field(default_factory=list, description="Prior value sets, newest first.")


class PriceSeriesPublication(BaseModel):
    series_ref: str = Field(description="Stable citation identifier SER-nnnn.")
    symbol: str = Field(description="Instrument ticker.")
    quote_currency: str = Field(description="Currency of every price in the publication.")
    interval_start: str = Field(description="Inclusive first trading date YYYY-MM-DD.")
    interval_end: str = Field(description="Inclusive last trading date YYYY-MM-DD.")
    source: str = Field(description="Named feed or vendor transcribed.")
    as_of: str = Field(description="ISO 8601 instant the data were observed.")
    published_at: str = Field(description="ISO 8601 instant the publication was recorded.")
    bar_count: int = Field(description="Number of bars in the publication.", ge=0)
    status: Literal["active", "superseded", "retracted"] = Field(
        default="active", description="active, superseded or retracted."
    )
    supersedes: Optional[str] = Field(default=None, description="Replaced publication, otherwise null.")
    superseded_by: Optional[str] = Field(default=None, description="Replacing publication, otherwise null.")
    revision_reason: Optional[str] = Field(default=None, description="Why the publication replaced another.")
    retracted_at: Optional[str] = Field(default=None, description="ISO 8601 instant of retraction.")
    retraction_reason: Optional[str] = Field(default=None, description="Retained retraction reason.")
    bars: List[DailyBar] = Field(default_factory=list, description="Bars ascending by date.")


class Quote(BaseModel):
    quote_ref: str = Field(description="Stable snapshot identifier QTE-nnnn.")
    symbol: str = Field(description="Instrument ticker.")
    quote_currency: str = Field(description="Currency of every price in the quote.")
    last_trading_day: str = Field(description="Trading date of the price YYYY-MM-DD.")
    price: float = Field(description="Latest price in the quote currency.")
    open: Optional[float] = Field(default=None, description="Session open, nullable.")
    high: Optional[float] = Field(default=None, description="Session high, nullable.")
    low: Optional[float] = Field(default=None, description="Session low, nullable.")
    previous_close: float = Field(description="Prior session close in the quote currency.")
    change: float = Field(description="Derived price minus previous_close.")
    change_percent: float = Field(description="Derived percent change, 4 decimals.")
    volume: Optional[float] = Field(default=None, description="Volume, null for currency pairs.")
    bid: Optional[float] = Field(default=None, description="Bid price, currency pairs only.")
    ask: Optional[float] = Field(default=None, description="Ask price, currency pairs only.")
    as_of: str = Field(description="ISO 8601 observation instant.")
    status: Literal["current", "superseded"] = Field(default="current", description="current or superseded.")
    superseded_by: Optional[str] = Field(default=None, description="Newer snapshot, otherwise null.")


class MarketFeedState(BaseModel):
    model_config = ConfigDict(validate_default=True)

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="ISO 8601 instant the desk treats as now.",
    )
    asset_classes: List[AssetClass] = Field(default_factory=_seed_asset_classes)
    currencies: List[Currency] = Field(default_factory=_seed_currencies)
    exchanges: List[Exchange] = Field(default_factory=_seed_exchanges)
    calendars: List[TradingCalendar] = Field(default_factory=_seed_calendars)
    instruments: Dict[str, Instrument] = Field(default_factory=_seed_instruments)
    series: Dict[str, PriceSeriesPublication] = Field(default_factory=_seed_series)
    quotes: Dict[str, Quote] = Field(default_factory=_seed_quotes)
    series_seq: int = Field(default=5, description="Last issued series number.")
    quote_seq: int = Field(default=5, description="Last issued quote number.")


DATABASE_SCHEMA = [
    AssetClass,
    Currency,
    Exchange,
    TradingCalendar,
    Instrument,
    BarRevision,
    DailyBar,
    PriceSeriesPublication,
    Quote,
    MarketFeedState,
]

AUTHORING_POLICY = {
    "seed": [
        "/asset_classes",
        "/currencies",
        "/exchanges",
        "/calendars",
        "/instruments",
        "/series",
        "/quotes",
    ],
    "advance": [],
    "protected": ["/current_time", "/series_seq", "/quote_seq"],
    "collections": {
        "/series": {"key": "series_ref", "counter": "/series_seq", "counter_prefix": "SER-"},
        "/quotes": {"key": "quote_ref", "counter": "/quote_seq", "counter_prefix": "QTE-"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits of the MarketFeed state."""
    instruments = after.get("instruments") or {}
    series = after.get("series") or {}
    quotes = after.get("quotes") or {}

    active_series: Dict[str, str] = {}
    for ref, pub in series.items():
        symbol = pub.get("symbol")
        qc = pub.get("quote_currency")
        inst = instruments.get(f"{symbol}|{qc}")
        if inst is None:
            raise ValueError(
                f"series {ref}: instrument {symbol} {qc} is not in the instrument master; "
                "publish the instrument before its series"
            )
        if inst.get("quote_currency") != qc:
            raise ValueError(
                f"series {ref}: quote_currency {qc} must equal instrument quote currency "
                f"{inst.get('quote_currency')}"
            )
        bars = pub.get("bars") or []
        if pub.get("bar_count") != len(bars):
            raise ValueError(
                f"series {ref}: bar_count {pub.get('bar_count')} must equal the {len(bars)} bars listed"
            )
        dates = [bar.get("date") for bar in bars]
        if dates != sorted(dates) or len(set(dates)) != len(dates):
            raise ValueError(f"series {ref}: bar dates must be unique and ascending; got {dates}")
        if bars and (pub.get("interval_start") != dates[0] or pub.get("interval_end") != dates[-1]):
            raise ValueError(
                f"series {ref}: interval {pub.get('interval_start')}..{pub.get('interval_end')} "
                f"must equal first/last bar date {dates[0]}..{dates[-1]}"
            )
        for bar in bars:
            if bar.get("currency") != qc:
                raise ValueError(
                    f"series {ref}: bar {bar.get('date')} currency {bar.get('currency')} must be {qc}"
                )
            low = bar.get("low")
            high = bar.get("high")
            for key in ("open", "high", "low", "close"):
                value = bar.get(key)
                if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
                    raise ValueError(
                        f"series {ref}: bar {bar.get('date')} {key} must be a positive number, got {value!r}"
                    )
            if low > min(bar.get("open"), bar.get("close")) or high < max(
                bar.get("open"), bar.get("close")
            ):
                raise ValueError(
                    f"series {ref}: bar {bar.get('date')} needs low <= open/close <= high; "
                    f"got low {low}, high {high}"
                )
        if pub.get("status") == "active":
            key = f"{symbol}|{qc}"
            if key in active_series:
                raise ValueError(
                    f"series {ref}: instrument {symbol} {qc} already has active publication "
                    f"{active_series[key]}; the new publication must supersede it"
                )
            active_series[key] = ref

    current_quotes: Dict[str, str] = {}
    for ref, quote in quotes.items():
        symbol = quote.get("symbol")
        qc = quote.get("quote_currency")
        if f"{symbol}|{qc}" not in instruments:
            raise ValueError(
                f"quote {ref}: instrument {symbol} {qc} is not in the instrument master"
            )
        price = quote.get("price")
        previous = quote.get("previous_close")
        if not isinstance(price, (int, float)) or price <= 0:
            raise ValueError(f"quote {ref}: price must be positive, got {price!r}")
        if not isinstance(previous, (int, float)) or previous <= 0:
            raise ValueError(f"quote {ref}: previous_close must be positive, got {previous!r}")
        expected_change = round(price - previous, 8)
        if abs((quote.get("change") or 0.0) - expected_change) > 1e-6:
            raise ValueError(
                f"quote {ref}: change {quote.get('change')} must equal price - previous_close "
                f"= {expected_change}"
            )
        expected_pct = round((price - previous) / previous * 100.0, 4)
        if abs((quote.get("change_percent") or 0.0) - expected_pct) > 1e-4:
            raise ValueError(
                f"quote {ref}: change_percent {quote.get('change_percent')} must equal "
                f"{expected_pct} derived from price and previous_close"
            )
        if quote.get("status") == "current":
            key = f"{symbol}|{qc}"
            if key in current_quotes:
                raise ValueError(
                    f"quote {ref}: instrument {symbol} {qc} already has current quote "
                    f"{current_quotes[key]}; a new snapshot must supersede it"
                )
            current_quotes[key] = ref

    for ref, old in (before.get("series") or {}).items():
        new = series.get(ref)
        if new is None:
            raise ValueError(f"series {ref}: publications are retained; they cannot be deleted")
        if old.get("status") != "active" and new.get("status") == "active":
            raise ValueError(
                f"series {ref}: status {old.get('status')} is terminal and cannot return to active"
            )
        for field in ("symbol", "quote_currency", "interval_start", "interval_end", "source"):
            if old.get(field) != new.get(field):
                raise ValueError(
                    f"series {ref}: {field} is immutable ({old.get(field)!r} -> {new.get(field)!r})"
                )
        old_bars = old.get("bars") or []
        new_bars = new.get("bars") or []
        if len(old_bars) != len(new_bars):
            raise ValueError(
                f"series {ref}: bar count {len(old_bars)} is immutable; the edit would leave "
                f"{len(new_bars)} bars"
            )
        for old_bar, new_bar in zip(old_bars, new_bars):
            if old_bar.get("date") != new_bar.get("date"):
                raise ValueError(
                    f"series {ref}: bar date {old_bar.get('date')} cannot become {new_bar.get('date')}"
                )
            if len(new_bar.get("revisions") or []) < len(old_bar.get("revisions") or []):
                raise ValueError(
                    f"series {ref}: bar {old_bar.get('date')} revision history cannot be removed"
                )

    for ref, old in (before.get("quotes") or {}).items():
        new = quotes.get(ref)
        if new is None:
            raise ValueError(f"quote {ref}: snapshots are retained; they cannot be deleted")
        if old.get("status") == "superseded" and new.get("status") != "superseded":
            raise ValueError(f"quote {ref}: a superseded snapshot cannot become current again")
        for field in ("symbol", "quote_currency", "last_trading_day", "as_of"):
            if old.get(field) != new.get(field):
                raise ValueError(
                    f"quote {ref}: {field} is immutable ({old.get(field)!r} -> {new.get(field)!r})"
                )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
class MarketFeed:
    """Simulated market-data desk of the Tidewater Investment Club."""

    def __init__(self, config: dict):
        self.config = MarketFeedState(**config)

    # -- infrastructure ---------------------------------------------------
    def _error(self, code: str, message: str, field: Optional[str] = None) -> dict:
        return {"error": {"code": code, "message": message, "field": field}}

    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        return parsed if parsed is not None else datetime(2026, 7, 20, 14, 0, tzinfo=timezone.utc)

    def _commit(self, state: MarketFeedState) -> None:
        self.config = MarketFeedState(**state.model_dump())

    def _calendar(self, state: MarketFeedState, code: str) -> Optional[TradingCalendar]:
        for calendar in state.calendars:
            if calendar.calendar_code == code:
                return calendar
        return None

    def _currency_codes(self, state: MarketFeedState) -> List[str]:
        return [row.code for row in state.currencies]

    def _instrument(self, state: MarketFeedState, symbol: str, quote_currency: str) -> Optional[Instrument]:
        return state.instruments.get(f"{symbol}|{quote_currency}")

    def _active_publication(
        self, state: MarketFeedState, symbol: str, quote_currency: str
    ) -> Optional[PriceSeriesPublication]:
        for pub in state.series.values():
            if (
                pub.symbol == symbol
                and pub.quote_currency == quote_currency
                and pub.status == "active"
            ):
                return pub
        return None

    def _current_quote(
        self, state: MarketFeedState, symbol: str, quote_currency: str
    ) -> Optional[Quote]:
        for quote in state.quotes.values():
            if (
                quote.symbol == symbol
                and quote.quote_currency == quote_currency
                and quote.status == "current"
            ):
                return quote
        return None

    def _next_series_ref(self, state: MarketFeedState) -> str:
        number = state.series_seq
        while True:
            number += 1
            ref = f"SER-{number:04d}"
            if ref not in state.series:
                state.series_seq = number
                return ref

    def _next_quote_ref(self, state: MarketFeedState) -> str:
        number = state.quote_seq
        while True:
            number += 1
            ref = f"QTE-{number:04d}"
            if ref not in state.quotes:
                state.quote_seq = number
                return ref

    # -- serializers ------------------------------------------------------
    def _bar_public(self, bar: DailyBar) -> dict:
        return {
            "date": bar.date,
            "open": bar.open,
            "high": bar.high,
            "low": bar.low,
            "close": bar.close,
            "volume": bar.volume,
            "adjusted_close": bar.adjusted_close,
            "currency": bar.currency,
            "bar_status": bar.bar_status,
            "correction_reason": bar.correction_reason,
            "corrected_at": bar.corrected_at,
            "revisions": [
                {
                    "replaced_at": rev.replaced_at,
                    "reason": rev.reason,
                    "open": rev.open,
                    "high": rev.high,
                    "low": rev.low,
                    "close": rev.close,
                    "volume": rev.volume,
                    "adjusted_close": rev.adjusted_close,
                }
                for rev in bar.revisions
            ],
        }

    def _series_summary(self, pub: PriceSeriesPublication) -> dict:
        return {
            "series_ref": pub.series_ref,
            "symbol": pub.symbol,
            "quote_currency": pub.quote_currency,
            "interval_start": pub.interval_start,
            "interval_end": pub.interval_end,
            "source": pub.source,
            "as_of": pub.as_of,
            "published_at": pub.published_at,
            "bar_count": pub.bar_count,
            "status": pub.status,
            "supersedes": pub.supersedes,
            "superseded_by": pub.superseded_by,
            "revision_reason": pub.revision_reason,
        }

    def _series_public(self, pub: PriceSeriesPublication) -> dict:
        record = self._series_summary(pub)
        record["retracted_at"] = pub.retracted_at
        record["retraction_reason"] = pub.retraction_reason
        record["bars"] = [self._bar_public(bar) for bar in pub.bars]
        return record

    def _quote_public(self, quote: Quote) -> dict:
        return {
            "quote_ref": quote.quote_ref,
            "symbol": quote.symbol,
            "quote_currency": quote.quote_currency,
            "last_trading_day": quote.last_trading_day,
            "price": quote.price,
            "open": quote.open,
            "high": quote.high,
            "low": quote.low,
            "previous_close": quote.previous_close,
            "change": quote.change,
            "change_percent": quote.change_percent,
            "volume": quote.volume,
            "bid": quote.bid,
            "ask": quote.ask,
            "as_of": quote.as_of,
            "status": quote.status,
            "superseded_by": quote.superseded_by,
        }

    def _instrument_public(self, state: MarketFeedState, inst: Instrument) -> dict:
        active = self._active_publication(state, inst.symbol, inst.quote_currency)
        current = self._current_quote(state, inst.symbol, inst.quote_currency)
        return {
            "symbol": inst.symbol,
            "quote_currency": inst.quote_currency,
            "name": inst.name,
            "asset_class": inst.asset_class,
            "base_currency": inst.base_currency,
            "exchange_code": inst.exchange_code,
            "trading_calendar_code": inst.trading_calendar_code,
            "price_precision": inst.price_precision,
            "status": inst.status,
            "retired_at": inst.retired_at,
            "retirement_reason": inst.retirement_reason,
            "created_at": inst.created_at,
            "updated_at": inst.updated_at,
            "active_series": (
                None
                if active is None
                else {
                    "series_ref": active.series_ref,
                    "interval_start": active.interval_start,
                    "interval_end": active.interval_end,
                    "bar_count": active.bar_count,
                    "as_of": active.as_of,
                }
            ),
            "current_quote_ref": None if current is None else current.quote_ref,
        }

    # -- shared validation ------------------------------------------------
    def _validate_listing(
        self,
        state: MarketFeedState,
        symbol: ScalarInput,
        quote_currency: ScalarInput,
        asset_class: ScalarInput,
        exchange_code: ScalarInput,
        price_precision: ScalarInput,
    ):
        """Return (error, base_currency) for a proposed instrument listing."""
        codes = self._currency_codes(state)
        if asset_class not in ASSET_CLASSES:
            return (
                self._error(
                    "invalid_asset_class",
                    "asset_class must be one of equity, currency_pair, digital_asset",
                    "asset_class",
                ),
                None,
            )
        if not isinstance(symbol, str) or not symbol.strip():
            return self._error("invalid_symbol", "symbol must be a non-empty ticker", "symbol"), None
        if not isinstance(quote_currency, str) or quote_currency not in codes:
            return (
                self._error(
                    "unknown_currency",
                    f"quote_currency {quote_currency!r} is not an ISO 4217 code in the reference catalogue",
                    "quote_currency",
                ),
                None,
            )
        base: Optional[str] = None
        if asset_class == "equity":
            if "/" in symbol:
                return (
                    self._error(
                        "invalid_symbol",
                        f"equity symbol {symbol!r} must be a plain ticker without '/'",
                        "symbol",
                    ),
                    None,
                )
        else:
            parts = symbol.split("/")
            if len(parts) != 2 or not parts[0] or not parts[1]:
                return (
                    self._error(
                        "invalid_symbol",
                        f"{asset_class} symbol {symbol!r} must be BASE/QUOTE",
                        "symbol",
                    ),
                    None,
                )
            base = parts[0]
            if parts[1] != quote_currency:
                return (
                    self._error(
                        "invalid_symbol",
                        f"symbol quote part {parts[1]!r} must equal quote_currency {quote_currency}",
                        "symbol",
                    ),
                    None,
                )
            if asset_class == "currency_pair" and base not in codes:
                return (
                    self._error(
                        "unknown_currency",
                        f"base currency {base!r} is not an ISO 4217 code in the reference catalogue",
                        "symbol",
                    ),
                    None,
                )
            if asset_class == "digital_asset" and base not in codes and base not in DIGITAL_BASE_CODES:
                return (
                    self._error(
                        "unknown_currency",
                        f"base asset {base!r} must be BTC, ETH or an ISO 4217 code",
                        "symbol",
                    ),
                    None,
                )
        allowed = EXCHANGE_FOR_CLASS[asset_class]
        if exchange_code not in allowed:
            return (
                self._error(
                    "invalid_exchange_for_asset_class",
                    f"exchange_code {exchange_code!r} is not valid for {asset_class}; "
                    f"use one of {', '.join(allowed)}",
                    "exchange_code",
                ),
                None,
            )
        low, high = PRECISION_RANGE[asset_class]
        if (
            isinstance(price_precision, bool)
            or not isinstance(price_precision, int)
            or not low <= price_precision <= high
        ):
            return (
                self._error(
                    "invalid_price_precision",
                    f"price_precision for {asset_class} must be an integer between {low} and {high}",
                    "price_precision",
                ),
                None,
            )
        return None, base

    def _name_error(self, name: ScalarInput):
        if not isinstance(name, str) or not 1 <= len(name) <= 120:
            return self._error("invalid_name", "name must be 1-120 characters", "name")
        return None

    def _build_bars(
        self,
        inst: Instrument,
        calendar: TradingCalendar,
        raw_bars: Optional[List[BarInput]],
        start: date,
        end: date,
        as_of: datetime,
    ):
        """Validate caller bar rows and return (error, List[DailyBar])."""
        if not isinstance(raw_bars, list) or not raw_bars:
            return self._error("invalid_bars", "bars must be a non-empty array of bar objects", "bars"), None
        parsed: List[DailyBar] = []
        seen: List[str] = []
        previous: Optional[date] = None
        for index, row in enumerate(raw_bars):
            prefix = f"bars[{index}]"
            if not isinstance(row, dict):
                return self._error("invalid_bars", f"{prefix} must be a bar object", prefix), None
            day = _parse_date(row.get("date"))
            if day is None:
                return (
                    self._error(
                        "invalid_bar_date",
                        f"{prefix}.date must be a calendar date YYYY-MM-DD, got {row.get('date')!r}",
                        f"{prefix}.date",
                    ),
                    None,
                )
            key = day.isoformat()
            if key in seen:
                return (
                    self._error(
                        "duplicate_bar_date",
                        f"{prefix}.date {key} appears more than once; each trading date may carry one bar",
                        f"{prefix}.date",
                    ),
                    None,
                )
            if previous is not None and day <= previous:
                return (
                    self._error(
                        "unsorted_bars",
                        f"{prefix}.date {key} must be later than the preceding bar date {previous.isoformat()}",
                        f"{prefix}.date",
                    ),
                    None,
                )
            seen.append(key)
            previous = day
            if not _is_trading_day(calendar, day):
                return (
                    self._error(
                        "non_trading_day",
                        f"bar date {key} is not a trading day on calendar {calendar.calendar_code}",
                        f"{prefix}.date",
                    ),
                    None,
                )
            if as_of < _session_close_utc(calendar, day):
                return (
                    self._error(
                        "future_dated_bar",
                        f"bar date {key} is not a completed session at as_of {_fmt_instant(as_of)}",
                        f"{prefix}.date",
                    ),
                    None,
                )
            prices: Dict[str, float] = {}
            for field in ("open", "high", "low", "close"):
                value = _number(row.get(field))
                if value is None or value <= 0:
                    return (
                        self._error(
                            "non_positive_price",
                            f"{prefix}.{field} must be a finite positive number in {inst.quote_currency}",
                            f"{prefix}.{field}",
                        ),
                        None,
                    )
                prices[field] = value
            if prices["low"] > min(prices["open"], prices["close"]) or prices["high"] < max(
                prices["open"], prices["close"]
            ):
                return (
                    self._error(
                        "inconsistent_bar",
                        f"{prefix} needs low <= open and close <= high; got low {prices['low']}, "
                        f"open {prices['open']}, close {prices['close']}, high {prices['high']}",
                        prefix,
                    ),
                    None,
                )
            volume_raw = row.get("volume")
            volume: Optional[float] = None
            if inst.asset_class == "currency_pair":
                if volume_raw is not None:
                    return (
                        self._error(
                            "invalid_volume",
                            f"{prefix}.volume must be null for a currency_pair; FX daily data carry no volume",
                            f"{prefix}.volume",
                        ),
                        None,
                    )
            else:
                volume = _number(volume_raw)
                if volume is None or volume < 0:
                    return (
                        self._error(
                            "invalid_volume",
                            f"{prefix}.volume is required for a {inst.asset_class} bar and must be a non-negative number",
                            f"{prefix}.volume",
                        ),
                        None,
                    )
            adjusted_raw = row.get("adjusted_close")
            adjusted: Optional[float] = None
            if inst.asset_class != "equity":
                if adjusted_raw is not None:
                    return (
                        self._error(
                            "invalid_adjusted_close",
                            f"{prefix}.adjusted_close must be null for a {inst.asset_class}; only equities carry one",
                            f"{prefix}.adjusted_close",
                        ),
                        None,
                    )
            elif adjusted_raw is not None:
                adjusted = _number(adjusted_raw)
                if adjusted is None or adjusted <= 0:
                    return (
                        self._error(
                            "non_positive_price",
                            f"{prefix}.adjusted_close must be a finite positive number",
                            f"{prefix}.adjusted_close",
                        ),
                        None,
                    )
            parsed.append(
                DailyBar(
                    date=key,
                    open=prices["open"],
                    high=prices["high"],
                    low=prices["low"],
                    close=prices["close"],
                    volume=volume,
                    adjusted_close=adjusted,
                    currency=inst.quote_currency,
                    bar_status="final",
                    correction_reason=None,
                    corrected_at=None,
                    revisions=[],
                )
            )
        if parsed[0].date != start.isoformat():
            return (
                self._error(
                    "interval_bar_mismatch",
                    f"interval_start {start.isoformat()} must equal the earliest bar date {parsed[0].date}",
                    "interval_start",
                ),
                None,
            )
        if parsed[-1].date != end.isoformat():
            return (
                self._error(
                    "interval_bar_mismatch",
                    f"interval_end {end.isoformat()} must equal the latest bar date {parsed[-1].date}",
                    "interval_end",
                ),
                None,
            )
        return None, parsed

    def _date_window(self, start_raw: ScalarInput, end_raw: ScalarInput):
        """Return (error, start_date, end_date) for a requested interval."""
        start = _parse_date(start_raw)
        if start is None:
            return (
                self._error(
                    "invalid_date",
                    f"start_date must be a calendar date YYYY-MM-DD, got {start_raw!r}",
                    "start_date",
                ),
                None,
                None,
            )
        end = _parse_date(end_raw)
        if end is None:
            return (
                self._error(
                    "invalid_date",
                    f"end_date must be a calendar date YYYY-MM-DD, got {end_raw!r}",
                    "end_date",
                ),
                None,
                None,
            )
        if start > end:
            return (
                self._error(
                    "invalid_interval",
                    f"start_date {start.isoformat()} must be on or before end_date {end.isoformat()}",
                    "start_date",
                ),
                None,
                None,
            )
        if (end - start).days + 1 > 366:
            return (
                self._error(
                    "interval_too_large",
                    f"the requested interval spans {(end - start).days + 1} days; the maximum is 366",
                    "end_date",
                ),
                None,
                None,
            )
        return None, start, end

    # === public tools ===

    @tool
    def list_reference_data(
        self,
        section: Literal["asset_classes", "currencies", "exchanges", "calendars"],
    ) -> dict:
        """Read one closed reference catalogue needed to interpret instruments.

        Args:
            section: Catalogue to return: asset_classes (volume and adjusted-close
                capability), currencies (ISO 4217 code, name, minor units), exchanges
                (venue, time zone, calendar) or calendars (trading weekdays, session
                hours, time zone and dated holidays).

        Returns:
            {section, count, items} where items are the catalogue rows; calendars carry
            their holidays list so missing trading dates can be told from closed markets.
        """
        if section == "asset_classes":
            items = [row.model_dump() for row in self.config.asset_classes]
        elif section == "currencies":
            items = [row.model_dump() for row in self.config.currencies]
        elif section == "exchanges":
            items = [row.model_dump() for row in self.config.exchanges]
        elif section == "calendars":
            items = [row.model_dump() for row in self.config.calendars]
        else:
            return self._error(
                "invalid_section",
                "section must be one of asset_classes, currencies, exchanges, calendars",
                "section",
            )
        return {"section": section, "count": len(items), "items": items}

    @tool
    def search_instruments(
        self,
        query: Optional[str] = None,
        asset_class: Optional[Literal["equity", "currency_pair", "digital_asset"]] = None,
        quote_currency: Optional[str] = None,
        status: Literal["active", "retired", "all"] = "active",
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """Search the instrument master to resolve an exact symbol plus quote currency.

        Args:
            query: Symbol or name fragment matched case-insensitively as a substring.
            asset_class: Restrict to equity, currency_pair or digital_asset.
            quote_currency: ISO 4217 quote currency the instrument must be priced in.
            status: active (default), retired, or all.
            limit: Page size 1-100.
            offset: Zero-based offset into the ordered result set.

        Returns:
            {count, total, offset, results} ordered by symbol then quote currency; each row
            carries asset class, quote currency, venue, status, active_series_ref and
            current_quote_ref. Funds and NAVs are never present.
        """
        if asset_class is not None and asset_class not in ASSET_CLASSES:
            return self._error(
                "invalid_asset_class",
                "asset_class must be one of equity, currency_pair, digital_asset",
                "asset_class",
            )
        if status not in ("active", "retired", "all"):
            return self._error("invalid_status", "status must be active, retired or all", "status")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            return self._error("invalid_limit", "limit must be an integer between 1 and 100", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return self._error("invalid_offset", "offset must be a non-negative integer", "offset")
        needle = query.lower() if isinstance(query, str) else None
        rows: List[dict] = []
        for inst in self.config.instruments.values():
            if asset_class is not None and inst.asset_class != asset_class:
                continue
            if quote_currency is not None and inst.quote_currency != quote_currency:
                continue
            if status != "all" and inst.status != status:
                continue
            if needle is not None and needle not in inst.symbol.lower() and needle not in inst.name.lower():
                continue
            rows.append(self._instrument_public(self.config, inst))
        rows.sort(key=lambda row: (row["symbol"], row["quote_currency"]))
        page = rows[offset : offset + limit]
        for row in page:
            active = row.pop("active_series")
            row["active_series_ref"] = None if active is None else active["series_ref"]
            row["active_series_interval"] = (
                None
                if active is None
                else {"start": active["interval_start"], "end": active["interval_end"]}
            )
        return {"count": len(page), "total": len(rows), "offset": offset, "results": page}

    @tool
    def get_instrument(
        self,
        symbol: str,
        quote_currency: str,
        exchange_code: Optional[str] = None,
    ) -> dict:
        """Read one instrument's identity, class, calendar and current data coverage.

        Args:
            symbol: Instrument ticker exactly as published, e.g. BTC/USD.
            quote_currency: ISO 4217 quote currency completing the identity.
            exchange_code: Optional venue guard; a different venue is refused.

        Returns:
            The full instrument with active_series (series_ref, interval, bar_count, as_of)
            and current_quote_ref, both null when nothing is published yet. A symbol
            published only in another quote currency is instrument_not_found.
        """
        inst = self._instrument(self.config, symbol, quote_currency)
        if inst is None:
            return self._error(
                "instrument_not_found",
                f"no instrument {symbol} quoted in {quote_currency} is published",
                "symbol",
            )
        if exchange_code is not None and exchange_code != inst.exchange_code:
            return self._error(
                "exchange_mismatch",
                f"instrument {symbol} {quote_currency} is listed on {inst.exchange_code}, not {exchange_code}",
                "exchange_code",
            )
        return self._instrument_public(self.config, inst)

    @tool
    def publish_instrument(
        self,
        symbol: str,
        quote_currency: str,
        name: str,
        asset_class: Literal["equity", "currency_pair", "digital_asset"],
        exchange_code: str,
        price_precision: int,
    ) -> dict:
        """Publish a new active instrument so dated series and quotes can attach to it.

        Args:
            symbol: Plain ticker for equity (AAPL); BASE/QUOTE for currency_pair (EUR/USD)
                and digital_asset (BTC/USD).
            quote_currency: ISO 4217 code every price of the instrument will use; part of
                the immutable identity.
            name: Display name, 1-120 characters.
            asset_class: equity, currency_pair or digital_asset; fund and NAV types are refused.
            exchange_code: XNYS/XNAS for equity, FX_OTC for a currency pair, CRYPTO for a
                digital asset; the trading calendar is derived from it.
            price_precision: Decimal places for prices: 2 for equity, 4-6 for a pair, 2-8
                for a digital asset.

        Returns:
            The created instrument with active_series and current_quote_ref null. Refuses a
            duplicate symbol plus quote currency with 409 duplicate_instrument.
        """
        error, base = self._validate_listing(
            self.config, symbol, quote_currency, asset_class, exchange_code, price_precision
        )
        if error is not None:
            return error
        name_error = self._name_error(name)
        if name_error is not None:
            return name_error
        if self._instrument(self.config, symbol, quote_currency) is not None:
            return self._error(
                "duplicate_instrument",
                f"instrument {symbol} quoted in {quote_currency} already exists; correct it or publish a different identity",
                "symbol",
            )
        state = MarketFeedState(**self.config.model_dump())
        now = _fmt_instant(self._now())
        inst = Instrument(
            symbol=symbol,
            quote_currency=quote_currency,
            name=name,
            asset_class=asset_class,
            base_currency=base,
            exchange_code=exchange_code,
            trading_calendar_code=EXCHANGE_CALENDAR[exchange_code],
            price_precision=price_precision,
            status="active",
            retired_at=None,
            retirement_reason=None,
            created_at=now,
            updated_at=now,
        )
        state.instruments[f"{symbol}|{quote_currency}"] = inst
        self._commit(state)
        return self._instrument_public(self.config, self.config.instruments[f"{symbol}|{quote_currency}"])

    @tool
    def correct_instrument(
        self,
        symbol: str,
        quote_currency: str,
        name: Optional[str] = None,
        exchange_code: Optional[str] = None,
        asset_class: Optional[Literal["equity", "currency_pair", "digital_asset"]] = None,
        price_precision: Optional[int] = None,
    ) -> dict:
        """Correct a mis-keyed instrument without changing its symbol plus quote currency.

        Args:
            symbol: Instrument ticker identifying the record.
            quote_currency: Quote currency completing the instrument identity.
            name: New display name, 1-120 characters.
            exchange_code: XNYS, XNAS, FX_OTC or CRYPTO; accepted only while the instrument
                has no publication and no quote, because the calendar would change.
            asset_class: equity, currency_pair or digital_asset; accepted only while the
                instrument has no publication and no quote.
            price_precision: New decimal places, bounded by the asset class.

        Returns:
            The corrected instrument with updated_at set to the current instant. Series refs
            already cited keep pointing at the same asset and quote currency.
        """
        inst = self._instrument(self.config, symbol, quote_currency)
        if inst is None:
            return self._error(
                "instrument_not_found",
                f"no instrument {symbol} quoted in {quote_currency} is published",
                "symbol",
            )
        if inst.status == "retired":
            return self._error(
                "instrument_retired",
                f"instrument {symbol} {quote_currency} is retired and can no longer be corrected",
                "symbol",
            )
        if name is None and exchange_code is None and asset_class is None and price_precision is None:
            return self._error(
                "no_fields_to_update",
                "supply at least one of name, exchange_code, asset_class, price_precision",
                None,
            )
        has_evidence = (
            self._active_publication(self.config, symbol, quote_currency) is not None
            or any(
                pub.symbol == symbol and pub.quote_currency == quote_currency
                for pub in self.config.series.values()
            )
            or any(
                quote.symbol == symbol and quote.quote_currency == quote_currency
                for quote in self.config.quotes.values()
            )
        )
        if (exchange_code is not None or asset_class is not None) and has_evidence:
            return self._error(
                "identity_in_use",
                f"instrument {symbol} {quote_currency} already has a publication or quote, so its "
                "exchange_code and asset_class are frozen; publish a new instrument instead",
                "exchange_code" if exchange_code is not None else "asset_class",
            )
        new_class = inst.asset_class if asset_class is None else asset_class
        new_exchange = inst.exchange_code if exchange_code is None else exchange_code
        new_precision = inst.price_precision if price_precision is None else price_precision
        new_name = inst.name if name is None else name
        error, base = self._validate_listing(
            self.config, symbol, quote_currency, new_class, new_exchange, new_precision
        )
        if error is not None:
            return error
        name_error = self._name_error(new_name)
        if name_error is not None:
            return name_error
        state = MarketFeedState(**self.config.model_dump())
        updated = state.instruments[f"{symbol}|{quote_currency}"].model_copy(deep=True)
        updated.name = new_name
        updated.asset_class = new_class
        updated.exchange_code = new_exchange
        updated.trading_calendar_code = EXCHANGE_CALENDAR[new_exchange]
        updated.price_precision = new_precision
        updated.base_currency = base
        updated.updated_at = _fmt_instant(self._now())
        state.instruments[f"{symbol}|{quote_currency}"] = updated
        self._commit(state)
        return self._instrument_public(self.config, self.config.instruments[f"{symbol}|{quote_currency}"])

    @tool
    def retire_instrument(
        self,
        symbol: str,
        quote_currency: str,
        retirement_reason: str,
    ) -> dict:
        """Retire an instrument from further data publication while keeping history readable.

        Args:
            symbol: Instrument ticker to retire.
            quote_currency: Quote currency completing the instrument identity.
            retirement_reason: Why the instrument is retired, 1-200 characters; retained.

        Returns:
            The retired instrument with retired_at and retirement_reason plus its active_series
            and current_quote_ref. Retirement is terminal: later series or quote publications
            are refused and re-listing needs a different symbol plus quote currency.
        """
        inst = self._instrument(self.config, symbol, quote_currency)
        if inst is None:
            return self._error(
                "instrument_not_found",
                f"no instrument {symbol} quoted in {quote_currency} is published",
                "symbol",
            )
        if inst.status == "retired":
            return self._error(
                "already_retired",
                f"instrument {symbol} {quote_currency} was already retired at {inst.retired_at}",
                "symbol",
            )
        if not isinstance(retirement_reason, str) or not 1 <= len(retirement_reason) <= 200:
            return self._error(
                "invalid_reason", "retirement_reason must be 1-200 characters", "retirement_reason"
            )
        state = MarketFeedState(**self.config.model_dump())
        now = _fmt_instant(self._now())
        updated = state.instruments[f"{symbol}|{quote_currency}"].model_copy(deep=True)
        updated.status = "retired"
        updated.retired_at = now
        updated.retirement_reason = retirement_reason
        updated.updated_at = now
        state.instruments[f"{symbol}|{quote_currency}"] = updated
        self._commit(state)
        return self._instrument_public(self.config, self.config.instruments[f"{symbol}|{quote_currency}"])

    @tool
    def publish_price_series(
        self,
        symbol: str,
        quote_currency: str,
        interval_start: str,
        interval_end: str,
        source: str,
        as_of: DateTimeStr,
        bars: List[BarInput],
        revision_reason: Optional[str] = None,
    ) -> dict:
        """Publish one immutable dated daily-bar series and supersede the prior active one.

        Args:
            symbol: Instrument ticker to attach the series to.
            quote_currency: Quote currency of the instrument; every bar price uses it.
            interval_start: First trading date covered, YYYY-MM-DD; must equal the earliest bar.
            interval_end: Last trading date covered, YYYY-MM-DD; must equal the latest bar.
            source: Named feed or vendor transcribed, e.g. "Alpha Vantage daily".
            as_of: ISO 8601 instant the data were observed; no later than the current instant
                and at or after completion of interval_end.
            bars: Ascending bar objects with date (YYYY-MM-DD), open, high, low, close, volume
                (null for a currency pair) and adjusted_close (equities only, else null).
            revision_reason: Why this publication replaces the instrument's prior active
                publication; required when one exists.

        Returns:
            The publication with its new series_ref (SER-nnnn), supersedes/superseded_by links
            and bars. Gaps inside the interval are allowed and appear as missing_dates on reads.
        """
        inst = self._instrument(self.config, symbol, quote_currency)
        if inst is None:
            return self._error(
                "instrument_not_found",
                f"no instrument {symbol} quoted in {quote_currency} is published",
                "symbol",
            )
        if inst.status == "retired":
            return self._error(
                "instrument_retired",
                f"instrument {symbol} {quote_currency} is retired and accepts no new price series",
                "symbol",
            )
        calendar = self._calendar(self.config, inst.trading_calendar_code)
        if calendar is None:
            return self._error(
                "calendar_not_found",
                f"trading calendar {inst.trading_calendar_code} is not in the reference catalogue",
                None,
            )
        error, start, end = self._date_window(interval_start, interval_end)
        if error is not None:
            return error
        if not isinstance(source, str) or not 1 <= len(source) <= 120:
            return self._error("invalid_source", "source must be 1-120 characters", "source")
        observed = _parse_instant(as_of)
        if observed is None:
            return self._error(
                "invalid_as_of",
                f"as_of must be an ISO 8601 instant with a time zone, got {as_of!r}",
                "as_of",
            )
        if observed > self._now():
            return self._error(
                "invalid_as_of",
                f"as_of {_fmt_instant(observed)} is later than the current instant {self.config.current_time}",
                "as_of",
            )
        error, parsed_bars = self._build_bars(inst, calendar, bars, start, end, observed)
        if error is not None:
            return error
        previous = self._active_publication(self.config, symbol, quote_currency)
        if previous is not None and (
            not isinstance(revision_reason, str) or not 1 <= len(revision_reason) <= 200
        ):
            return self._error(
                "revision_reason_required",
                f"active publication {previous.series_ref} exists for {symbol} {quote_currency}; "
                "supply a revision_reason of 1-200 characters to supersede it",
                "revision_reason",
            )
        state = MarketFeedState(**self.config.model_dump())
        new_ref = self._next_series_ref(state)
        publication = PriceSeriesPublication(
            series_ref=new_ref,
            symbol=symbol,
            quote_currency=quote_currency,
            interval_start=parsed_bars[0].date,
            interval_end=parsed_bars[-1].date,
            source=source,
            as_of=_fmt_instant(observed),
            published_at=_fmt_instant(self._now()),
            bar_count=len(parsed_bars),
            status="active",
            supersedes=None if previous is None else previous.series_ref,
            superseded_by=None,
            revision_reason=None if previous is None else revision_reason,
            retracted_at=None,
            retraction_reason=None,
            bars=parsed_bars,
        )
        if previous is not None:
            old = state.series[previous.series_ref].model_copy(deep=True)
            old.status = "superseded"
            old.superseded_by = new_ref
            state.series[previous.series_ref] = old
        state.series[new_ref] = publication
        self._commit(state)
        return self._series_public(self.config.series[new_ref])

    @tool
    def correct_price_bar(
        self,
        series_ref: str,
        date: str,
        correction_reason: str,
        open: Optional[float] = None,
        high: Optional[float] = None,
        low: Optional[float] = None,
        close: Optional[float] = None,
        volume: Optional[float] = None,
        adjusted_close: Optional[float] = None,
    ) -> dict:
        """Correct one bar inside an active publication, keeping its series_ref and date.

        Args:
            series_ref: Publication identifier SER-nnnn from a publish, list or interval read.
            date: Trading date of the bar to correct, YYYY-MM-DD; must already exist.
            correction_reason: Why the bar is corrected, 1-200 characters; retained on the bar
                and on the revision entry.
            open: Corrected open in the quote currency; omit to keep the stored value.
            high: Corrected high in the quote currency; omit to keep the stored value.
            low: Corrected low in the quote currency; omit to keep the stored value.
            close: Corrected close in the quote currency; omit to keep the stored value.
            volume: Corrected volume; digital assets and equities only.
            adjusted_close: Corrected adjusted close; equities only.

        Returns:
            {series_ref, symbol, quote_currency, status, bar} where bar carries bar_status
            corrected and its revisions list with the replaced value set. Superseded or
            retracted publications are frozen evidence and are refused.
        """
        if not isinstance(series_ref, str) or series_ref not in self.config.series:
            return self._error(
                "series_not_found",
                f"no publication {series_ref!r} exists; use list_series_publications to recover a reference",
                "series_ref",
            )
        publication = self.config.series[series_ref]
        if publication.status != "active":
            return self._error(
                "series_not_current",
                f"publication {series_ref} is {publication.status}; its bars are frozen evidence",
                "series_ref",
            )
        day = _parse_date(date)
        if day is None:
            return self._error(
                "invalid_date", f"date must be a calendar date YYYY-MM-DD, got {date!r}", "date"
            )
        target = next((bar for bar in publication.bars if bar.date == day.isoformat()), None)
        if target is None:
            return self._error(
                "bar_not_found",
                f"publication {series_ref} has no bar dated {day.isoformat()}",
                "date",
            )
        if not isinstance(correction_reason, str) or not 1 <= len(correction_reason) <= 200:
            return self._error(
                "invalid_reason", "correction_reason must be 1-200 characters", "correction_reason"
            )
        inst = self._instrument(self.config, publication.symbol, publication.quote_currency)
        if inst is None:
            return self._error(
                "instrument_not_found",
                f"publication {series_ref} refers to an instrument that is not in the master",
                "series_ref",
            )
        supplied = {
            "open": open,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
            "adjusted_close": adjusted_close,
        }
        if all(value is None for value in supplied.values()):
            return self._error(
                "no_fields_to_update",
                "supply at least one of open, high, low, close, volume, adjusted_close",
                None,
            )
        values = {
            "open": target.open,
            "high": target.high,
            "low": target.low,
            "close": target.close,
            "volume": target.volume,
            "adjusted_close": target.adjusted_close,
        }
        for field, raw in supplied.items():
            if raw is None:
                continue
            number = _number(raw)
            if number is None or number < 0:
                return self._error(
                    "invalid_number",
                    f"{field} must be a finite non-negative number, got {raw!r}",
                    field,
                )
            values[field] = number
        for field in ("open", "high", "low", "close"):
            if values[field] <= 0:
                return self._error(
                    "non_positive_price",
                    f"{field} must be positive in {publication.quote_currency}; got {values[field]}",
                    field,
                )
        if values["low"] > min(values["open"], values["close"]) or values["high"] < max(
            values["open"], values["close"]
        ):
            return self._error(
                "inconsistent_bar",
                f"bar {target.date} needs low <= open and close <= high; got low {values['low']}, "
                f"open {values['open']}, close {values['close']}, high {values['high']}",
                None,
            )
        if inst.asset_class == "currency_pair":
            if values["volume"] is not None or values["adjusted_close"] is not None:
                return self._error(
                    "invalid_volume",
                    f"bar {target.date} belongs to a currency_pair and carries no volume or adjusted close",
                    "volume",
                )
        elif inst.asset_class == "digital_asset":
            if values["volume"] is None:
                return self._error(
                    "invalid_volume",
                    f"bar {target.date} of a digital_asset requires a volume",
                    "volume",
                )
            if values["adjusted_close"] is not None:
                return self._error(
                    "invalid_adjusted_close",
                    f"bar {target.date} of a digital_asset carries no adjusted_close",
                    "adjusted_close",
                )
        else:
            if values["volume"] is None:
                return self._error(
                    "invalid_volume", f"bar {target.date} of an equity requires a volume", "volume"
                )
        state = MarketFeedState(**self.config.model_dump())
        now = _fmt_instant(self._now())
        bar = next(bar for bar in state.series[series_ref].bars if bar.date == target.date)
        revision = BarRevision(
            replaced_at=now,
            reason=correction_reason,
            open=bar.open,
            high=bar.high,
            low=bar.low,
            close=bar.close,
            volume=bar.volume,
            adjusted_close=bar.adjusted_close,
        )
        bar.open = values["open"]
        bar.high = values["high"]
        bar.low = values["low"]
        bar.close = values["close"]
        bar.volume = values["volume"]
        bar.adjusted_close = values["adjusted_close"]
        bar.bar_status = "corrected"
        bar.correction_reason = correction_reason
        bar.corrected_at = now
        bar.revisions = [revision] + list(bar.revisions)
        self._commit(state)
        stored = self.config.series[series_ref]
        return {
            "series_ref": stored.series_ref,
            "symbol": stored.symbol,
            "quote_currency": stored.quote_currency,
            "status": stored.status,
            "bar": self._bar_public(
                next(bar for bar in stored.bars if bar.date == target.date)
            ),
        }

    @tool
    def retract_price_series(
        self,
        series_ref: str,
        retraction_reason: str,
    ) -> dict:
        """Withdraw a whole publication as wrong, without publishing a successor.

        Args:
            series_ref: Active publication to withdraw, e.g. SER-0004.
            retraction_reason: Why the publication is withdrawn, 1-200 characters; retained.

        Returns:
            The publication marked retracted with retracted_at and retraction_reason; its bars
            stay readable. Interval reads stop using it, and a replacement published later
            carries supersedes null. Superseded or retracted publications are refused.
        """
        if not isinstance(series_ref, str) or series_ref not in self.config.series:
            return self._error(
                "series_not_found",
                f"no publication {series_ref!r} exists; use list_series_publications to recover a reference",
                "series_ref",
            )
        publication = self.config.series[series_ref]
        if publication.status != "active":
            return self._error(
                "series_not_current",
                f"publication {series_ref} is already {publication.status}",
                "series_ref",
            )
        if not isinstance(retraction_reason, str) or not 1 <= len(retraction_reason) <= 200:
            return self._error(
                "invalid_reason", "retraction_reason must be 1-200 characters", "retraction_reason"
            )
        state = MarketFeedState(**self.config.model_dump())
        now = _fmt_instant(self._now())
        updated = state.series[series_ref].model_copy(deep=True)
        updated.status = "retracted"
        updated.retracted_at = now
        updated.retraction_reason = retraction_reason
        state.series[series_ref] = updated
        self._commit(state)
        return self._series_public(self.config.series[series_ref])

    # -- interval read helpers -------------------------------------------
    def _range_stats(self, bars: List[DailyBar]) -> Optional[dict]:
        if not bars:
            return None
        first = bars[0].close
        last = bars[-1].close
        change = round(last - first, 8)
        percent = round(change / first * 100.0, 4) if first else 0.0
        return {
            "first_close": first,
            "last_close": last,
            "interval_high": max(bar.high for bar in bars),
            "interval_low": min(bar.low for bar in bars),
            "close_change": change,
            "close_change_percent": percent,
            "bar_count": len(bars),
        }

    def _window_dates(
        self, calendar: TradingCalendar, start: date, end: date
    ) -> Tuple[List[str], List[str]]:
        trading = _trading_days(calendar, start, end)
        every = _calendar_days(start, end)
        closed = [day for day in every if day not in trading]
        return trading, closed

    @tool
    def read_interval_history(
        self,
        symbol: str,
        quote_currency: str,
        start_date: str,
        end_date: str,
        asset_class: Optional[Literal["equity", "currency_pair", "digital_asset"]] = None,
    ) -> dict:
        """Read dated daily bars and interval range statistics for one instrument.

        Args:
            symbol: Instrument ticker, e.g. BTC/USD.
            quote_currency: ISO 4217 quote currency; must be the instrument's own quote
                currency, because no conversion or cross rate is ever inferred.
            start_date: Inclusive first date of the requested interval, YYYY-MM-DD.
            end_date: Inclusive last date of the requested interval, YYYY-MM-DD.
            asset_class: Optional guard; a different class is refused.

        Returns:
            {series_ref, ... , bars, interval_range, missing_dates, non_trading_dates,
            coverage_complete, coverage_note}. Only the active publication is used; a window
            with no covered bars is a success with bars [] and interval_range null.
        """
        inst = self._instrument(self.config, symbol, quote_currency)
        if inst is None:
            return self._error(
                "instrument_not_found",
                f"no instrument {symbol} quoted in {quote_currency} is published",
                "symbol",
            )
        if asset_class is not None and asset_class != inst.asset_class:
            return self._error(
                "asset_class_mismatch",
                f"instrument {symbol} {quote_currency} is a {inst.asset_class}, not {asset_class}",
                "asset_class",
            )
        error, start, end = self._date_window(start_date, end_date)
        if error is not None:
            return error
        calendar = self._calendar(self.config, inst.trading_calendar_code)
        if calendar is None:
            return self._error(
                "calendar_not_found",
                f"trading calendar {inst.trading_calendar_code} is not in the reference catalogue",
                None,
            )
        requested = {"start": start.isoformat(), "end": end.isoformat()}
        trading_days, closed_days = self._window_dates(calendar, start, end)
        publication = self._active_publication(self.config, symbol, quote_currency)
        if publication is None:
            return {
                "series_ref": None,
                "symbol": inst.symbol,
                "name": inst.name,
                "asset_class": inst.asset_class,
                "quote_currency": inst.quote_currency,
                "trading_calendar_code": inst.trading_calendar_code,
                "series_status": None,
                "requested_interval": requested,
                "covered_interval": None,
                "coverage_complete": False,
                "coverage_note": "No active publication overlaps the requested interval",
                "bar_count": 0,
                "bars": [],
                "interval_range": None,
                "missing_dates": [],
                "non_trading_dates": closed_days,
            }
        pub_start = _parse_date(publication.interval_start)
        pub_end = _parse_date(publication.interval_end)
        bars = [
            bar
            for bar in publication.bars
            if start <= (_parse_date(bar.date) or start) <= end
        ]
        bars.sort(key=lambda bar: bar.date)
        if not bars:
            return {
                "series_ref": publication.series_ref,
                "symbol": inst.symbol,
                "name": inst.name,
                "asset_class": inst.asset_class,
                "quote_currency": inst.quote_currency,
                "trading_calendar_code": inst.trading_calendar_code,
                "series_status": publication.status,
                "requested_interval": requested,
                "covered_interval": None,
                "coverage_complete": False,
                "coverage_note": (
                    f"No active publication overlaps the requested interval; "
                    f"active publication {publication.series_ref} covers "
                    f"{publication.interval_start}..{publication.interval_end}"
                ),
                "bar_count": 0,
                "bars": [],
                "interval_range": None,
                "missing_dates": [],
                "non_trading_dates": closed_days,
            }
        covered_start = max(start, pub_start) if pub_start else start
        covered_end = min(end, pub_end) if pub_end else end
        present = [bar.date for bar in bars]
        missing = [day for day in trading_days if day not in present]
        complete = covered_start <= start and covered_end >= end and not missing
        if complete:
            note = f"Full requested interval covered by active publication {publication.series_ref}"
        elif missing:
            note = (
                f"Active publication {publication.series_ref} has no bar on {len(missing)} "
                f"trading day(s) in the window"
            )
        else:
            note = (
                f"Active publication {publication.series_ref} covers only "
                f"{covered_start.isoformat()}..{covered_end.isoformat()}"
            )
        return {
            "series_ref": publication.series_ref,
            "symbol": inst.symbol,
            "name": inst.name,
            "asset_class": inst.asset_class,
            "quote_currency": inst.quote_currency,
            "trading_calendar_code": inst.trading_calendar_code,
            "series_status": publication.status,
            "requested_interval": requested,
            "covered_interval": {
                "start": covered_start.isoformat(),
                "end": covered_end.isoformat(),
            },
            "coverage_complete": complete,
            "coverage_note": note,
            "bar_count": len(bars),
            "bars": [self._bar_public(bar) for bar in bars],
            "interval_range": self._range_stats(bars),
            "missing_dates": missing,
            "non_trading_dates": closed_days,
        }

    @tool
    def get_series_publication(self, series_ref: str) -> dict:
        """Re-verify a cited publication by reference, whatever its status.

        Args:
            series_ref: Publication identifier, e.g. SER-0004.

        Returns:
            The publication with interval, source, as_of, published_at, status, supersedes and
            superseded_by links, retraction fields and every bar including corrections and
            revision history, so a downstream citation can be checked after supersession.
        """
        if not isinstance(series_ref, str) or series_ref not in self.config.series:
            return self._error(
                "series_not_found",
                f"no publication {series_ref!r} exists; use list_series_publications to recover a reference",
                "series_ref",
            )
        return self._series_public(self.config.series[series_ref])

    @tool
    def list_series_publications(
        self,
        symbol: Optional[str] = None,
        quote_currency: Optional[str] = None,
        status: Optional[Literal["active", "superseded", "retracted"]] = None,
        published_from: Optional[DateTimeStr] = None,
        published_to: Optional[DateTimeStr] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """List series publications to recover a series_ref and see which are current.

        Args:
            symbol: Instrument ticker filter; must be paired with quote_currency.
            quote_currency: Quote currency filter, paired with symbol.
            status: active, superseded or retracted; omit for all statuses.
            published_from: Inclusive ISO 8601 lower bound on published_at.
            published_to: Inclusive ISO 8601 upper bound on published_at.
            limit: Page size 1-100.
            offset: Zero-based offset into the ordered result set.

        Returns:
            {count, total, offset, results} ordered by published_at descending then series_ref;
            each row is a summary without bars. An instrument with no publications returns
            count 0 rather than an error.
        """
        if (symbol is None) != (quote_currency is None):
            return self._error(
                "missing_quote_currency",
                "symbol and quote_currency must be supplied together",
                "quote_currency" if quote_currency is None else "symbol",
            )
        if status is not None and status not in SERIES_STATUSES:
            return self._error(
                "invalid_status", "status must be active, superseded or retracted", "status"
            )
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            return self._error("invalid_limit", "limit must be an integer between 1 and 100", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return self._error("invalid_offset", "offset must be a non-negative integer", "offset")
        lower = None
        if published_from is not None:
            lower = _parse_instant(published_from)
            if lower is None:
                return self._error(
                    "invalid_date",
                    f"published_from must be an ISO 8601 instant, got {published_from!r}",
                    "published_from",
                )
        upper = None
        if published_to is not None:
            upper = _parse_instant(published_to)
            if upper is None:
                return self._error(
                    "invalid_date",
                    f"published_to must be an ISO 8601 instant, got {published_to!r}",
                    "published_to",
                )
        rows: List[dict] = []
        for pub in self.config.series.values():
            if symbol is not None and (pub.symbol != symbol or pub.quote_currency != quote_currency):
                continue
            if status is not None and pub.status != status:
                continue
            stamp = _parse_instant(pub.published_at)
            if lower is not None and (stamp is None or stamp < lower):
                continue
            if upper is not None and (stamp is None or stamp > upper):
                continue
            rows.append(self._series_summary(pub))
        rows.sort(key=lambda row: row["series_ref"])
        rows.sort(key=lambda row: (_parse_instant(row["published_at"]) or self._now()), reverse=True)
        page = rows[offset : offset + limit]
        return {"count": len(page), "total": len(rows), "offset": offset, "results": page}

    @tool
    def check_interval_coverage(
        self,
        symbol: str,
        quote_currency: str,
        start_date: str,
        end_date: str,
    ) -> dict:
        """Check whether the active publication covers a window before citing it.

        Args:
            symbol: Instrument ticker.
            quote_currency: ISO 4217 quote currency of the instrument.
            start_date: Inclusive first date of the window, YYYY-MM-DD.
            end_date: Inclusive last date of the window, YYYY-MM-DD.

        Returns:
            {has_active_publication, series_ref, covered_interval, coverage_complete,
            trading_day_count, missing_dates, non_trading_dates, note}. No bars are returned;
            an instrument with no active publication still succeeds with series_ref null.
        """
        inst = self._instrument(self.config, symbol, quote_currency)
        if inst is None:
            return self._error(
                "instrument_not_found",
                f"no instrument {symbol} quoted in {quote_currency} is published",
                "symbol",
            )
        error, start, end = self._date_window(start_date, end_date)
        if error is not None:
            return error
        calendar = self._calendar(self.config, inst.trading_calendar_code)
        if calendar is None:
            return self._error(
                "calendar_not_found",
                f"trading calendar {inst.trading_calendar_code} is not in the reference catalogue",
                None,
            )
        trading_days, closed_days = self._window_dates(calendar, start, end)
        publication = self._active_publication(self.config, symbol, quote_currency)
        base = {
            "symbol": inst.symbol,
            "quote_currency": inst.quote_currency,
            "trading_calendar_code": inst.trading_calendar_code,
            "requested_interval": {"start": start.isoformat(), "end": end.isoformat()},
            "trading_day_count": len(trading_days),
            "non_trading_dates": closed_days,
        }
        if publication is None:
            base.update(
                {
                    "has_active_publication": False,
                    "series_ref": None,
                    "covered_interval": None,
                    "coverage_complete": False,
                    "missing_dates": [],
                    "note": (
                        f"{symbol} {quote_currency} has no active publication; publish a price "
                        "series before citing this interval"
                    ),
                }
            )
            return base
        pub_start = _parse_date(publication.interval_start) or start
        pub_end = _parse_date(publication.interval_end) or end
        present = [bar.date for bar in publication.bars]
        missing = [
            {"date": day, "reason": "not_published"}
            for day in trading_days
            if day not in present
        ]
        covered_start = max(start, pub_start)
        covered_end = min(end, pub_end)
        complete = covered_start <= start and covered_end >= end and not missing
        if complete:
            note = (
                f"Active publication {publication.series_ref} covers all "
                f"{len(trading_days)} trading days in the window"
            )
        else:
            note = (
                f"Active publication {publication.series_ref} covers "
                f"{covered_start.isoformat()}..{covered_end.isoformat()} and is missing "
                f"{len(missing)} trading day(s) in the requested window"
            )
        base.update(
            {
                "has_active_publication": True,
                "series_ref": publication.series_ref,
                "covered_interval": {
                    "start": covered_start.isoformat(),
                    "end": covered_end.isoformat(),
                },
                "coverage_complete": complete,
                "missing_dates": missing,
                "note": note,
            }
        )
        return base

    @tool
    def publish_quote(
        self,
        symbol: str,
        quote_currency: str,
        last_trading_day: str,
        price: float,
        previous_close: float,
        as_of: DateTimeStr,
        open: Optional[float] = None,
        high: Optional[float] = None,
        low: Optional[float] = None,
        volume: Optional[float] = None,
        bid: Optional[float] = None,
        ask: Optional[float] = None,
    ) -> dict:
        """Record a new latest-price snapshot and supersede the instrument's previous quote.

        Args:
            symbol: Instrument ticker.
            quote_currency: ISO 4217 quote currency; must equal the instrument's own currency.
            last_trading_day: Trading date of the price, YYYY-MM-DD; must be a completed
                session at as_of.
            price: Latest price in the quote currency; positive.
            previous_close: Prior session close in the quote currency; positive; used to
                derive change and change_percent.
            as_of: ISO 8601 instant the operator observed the snapshot; no later than the
                current instant.
            open: Session open in the quote currency; optional.
            high: Session high in the quote currency; optional.
            low: Session low in the quote currency; optional.
            volume: Session volume; required for equity and digital_asset, refused for a
                currency pair.
            bid: Bid price; currency pairs only.
            ask: Ask price; currency pairs only and at least the bid.

        Returns:
            The new current quote with derived change and change_percent; the prior snapshot
            is marked superseded and links to it. get_quote then reads it as current.
        """
        inst = self._instrument(self.config, symbol, quote_currency)
        if inst is None:
            return self._error(
                "instrument_not_found",
                f"no instrument {symbol} quoted in {quote_currency} is published",
                "symbol",
            )
        if inst.status == "retired":
            return self._error(
                "instrument_retired",
                f"instrument {symbol} {quote_currency} is retired and accepts no new quotes",
                "symbol",
            )
        if quote_currency != inst.quote_currency:
            return self._error(
                "quote_currency_mismatch",
                f"instrument {symbol} is priced in {inst.quote_currency}, not {quote_currency}",
                "quote_currency",
            )
        calendar = self._calendar(self.config, inst.trading_calendar_code)
        if calendar is None:
            return self._error(
                "calendar_not_found",
                f"trading calendar {inst.trading_calendar_code} is not in the reference catalogue",
                None,
            )
        day = _parse_date(last_trading_day)
        if day is None:
            return self._error(
                "invalid_date",
                f"last_trading_day must be a calendar date YYYY-MM-DD, got {last_trading_day!r}",
                "last_trading_day",
            )
        if not _is_trading_day(calendar, day):
            return self._error(
                "non_trading_day",
                f"last_trading_day {day.isoformat()} is not a trading day on calendar {calendar.calendar_code}",
                "last_trading_day",
            )
        observed = _parse_instant(as_of)
        if observed is None:
            return self._error(
                "invalid_as_of",
                f"as_of must be an ISO 8601 instant with a time zone, got {as_of!r}",
                "as_of",
            )
        if observed > self._now():
            return self._error(
                "invalid_as_of",
                f"as_of {_fmt_instant(observed)} is later than the current instant {self.config.current_time}",
                "as_of",
            )
        if observed < _session_close_utc(calendar, day):
            return self._error(
                "future_dated_quote",
                f"the session of {day.isoformat()} is not complete at as_of {_fmt_instant(observed)}",
                "last_trading_day",
            )
        price_value = _number(price)
        if price_value is None or price_value <= 0:
            return self._error(
                "non_positive_price", f"price must be a finite positive number, got {price!r}", "price"
            )
        previous_value = _number(previous_close)
        if previous_value is None or previous_value <= 0:
            return self._error(
                "non_positive_price",
                f"previous_close must be a finite positive number, got {previous_close!r}",
                "previous_close",
            )
        extras: Dict[str, Optional[float]] = {}
        for field, raw in (("open", open), ("high", high), ("low", low)):
            if raw is None:
                extras[field] = None
                continue
            value = _number(raw)
            if value is None or value <= 0:
                return self._error(
                    "non_positive_price",
                    f"{field} must be a finite positive number, got {raw!r}",
                    field,
                )
            extras[field] = value
        if extras["low"] is not None and extras["low"] > price_value:
            return self._error(
                "inconsistent_quote", f"low {extras['low']} must not exceed price {price_value}", "low"
            )
        if extras["high"] is not None and extras["high"] < price_value:
            return self._error(
                "inconsistent_quote", f"high {extras['high']} must be at least price {price_value}", "high"
            )
        if (
            extras["open"] is not None
            and extras["low"] is not None
            and extras["high"] is not None
            and not extras["low"] <= extras["open"] <= extras["high"]
        ):
            return self._error(
                "inconsistent_quote",
                f"open {extras['open']} must lie between low {extras['low']} and high {extras['high']}",
                "open",
            )
        volume_value: Optional[float] = None
        if inst.asset_class == "currency_pair":
            if volume is not None:
                return self._error(
                    "invalid_volume",
                    "volume must be omitted for a currency_pair; FX snapshots carry no volume",
                    "volume",
                )
        else:
            volume_value = _number(volume)
            if volume_value is None or volume_value < 0:
                return self._error(
                    "invalid_volume",
                    f"volume is required for a {inst.asset_class} quote and must be a non-negative number",
                    "volume",
                )
        bid_value: Optional[float] = None
        ask_value: Optional[float] = None
        if inst.asset_class != "currency_pair":
            if bid is not None or ask is not None:
                return self._error(
                    "invalid_bid_ask",
                    f"bid and ask are supplied for currency_pair snapshots only, not {inst.asset_class}",
                    "bid",
                )
        else:
            if bid is not None:
                bid_value = _number(bid)
                if bid_value is None or bid_value <= 0:
                    return self._error(
                        "non_positive_price", f"bid must be a finite positive number, got {bid!r}", "bid"
                    )
            if ask is not None:
                ask_value = _number(ask)
                if ask_value is None or ask_value <= 0:
                    return self._error(
                        "non_positive_price", f"ask must be a finite positive number, got {ask!r}", "ask"
                    )
            if bid_value is not None and ask_value is not None and ask_value < bid_value:
                return self._error(
                    "invalid_bid_ask",
                    f"ask {ask_value} must be at least bid {bid_value}",
                    "ask",
                )
        state = MarketFeedState(**self.config.model_dump())
        new_ref = self._next_quote_ref(state)
        previous_quote = self._current_quote(state, symbol, quote_currency)
        quote = Quote(
            quote_ref=new_ref,
            symbol=symbol,
            quote_currency=quote_currency,
            last_trading_day=day.isoformat(),
            price=price_value,
            open=extras["open"],
            high=extras["high"],
            low=extras["low"],
            previous_close=previous_value,
            change=round(price_value - previous_value, 8),
            change_percent=round((price_value - previous_value) / previous_value * 100.0, 4),
            volume=volume_value,
            bid=bid_value,
            ask=ask_value,
            as_of=_fmt_instant(observed),
            status="current",
            superseded_by=None,
        )
        if previous_quote is not None:
            old = state.quotes[previous_quote.quote_ref].model_copy(deep=True)
            old.status = "superseded"
            old.superseded_by = new_ref
            state.quotes[previous_quote.quote_ref] = old
        state.quotes[new_ref] = quote
        self._commit(state)
        return self._quote_public(self.config.quotes[new_ref])

    @tool
    def get_quote(
        self,
        symbol: str,
        quote_currency: str,
        include_superseded: bool = False,
    ) -> dict:
        """Read an instrument's current latest-price snapshot with its trading date.

        Args:
            symbol: Instrument ticker.
            quote_currency: ISO 4217 quote currency of the instrument.
            include_superseded: When true, also return prior snapshots in superseded_quotes,
                newest first.

        Returns:
            {symbol, quote_currency, quote, superseded_quotes, note}; quote is null with an
            explanatory note when nothing is published. A retired instrument still returns its
            last snapshot.
        """
        inst = self._instrument(self.config, symbol, quote_currency)
        if inst is None:
            return self._error(
                "instrument_not_found",
                f"no instrument {symbol} quoted in {quote_currency} is published",
                "symbol",
            )
        current = self._current_quote(self.config, symbol, quote_currency)
        history: List[dict] = []
        if include_superseded:
            older = [
                quote
                for quote in self.config.quotes.values()
                if quote.symbol == symbol
                and quote.quote_currency == quote_currency
                and quote.status == "superseded"
            ]
            older.sort(key=lambda quote: (_parse_instant(quote.as_of) or self._now()), reverse=True)
            older.sort(key=lambda quote: quote.quote_ref, reverse=True)
            older.sort(key=lambda quote: (_parse_instant(quote.as_of) or self._now()), reverse=True)
            history = [self._quote_public(quote) for quote in older]
        return {
            "symbol": inst.symbol,
            "quote_currency": inst.quote_currency,
            "quote": None if current is None else self._quote_public(current),
            "superseded_quotes": history,
            "note": (
                None
                if current is not None
                else f"No quote has been published for {symbol} {quote_currency} yet"
            ),
        }

    @tool
    def list_quotes(
        self,
        symbol: Optional[str] = None,
        quote_currency: Optional[str] = None,
        status: Optional[Literal["current", "superseded"]] = None,
        last_trading_day_from: Optional[str] = None,
        last_trading_day_to: Optional[str] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """List quote snapshots across the master or for one instrument.

        Args:
            symbol: Instrument ticker filter; must be paired with quote_currency.
            quote_currency: Quote currency filter, paired with symbol.
            status: current or superseded; omit for all.
            last_trading_day_from: Inclusive lower bound on last_trading_day, YYYY-MM-DD.
            last_trading_day_to: Inclusive upper bound on last_trading_day, YYYY-MM-DD.
            limit: Page size 1-100.
            offset: Zero-based offset into the ordered result set.

        Returns:
            {count, total, offset, results} ordered by as_of descending then quote_ref, each row
            the full quote with derived change, change_percent and superseded_by. An empty
            filter result returns count 0 rather than an error.
        """
        if (symbol is None) != (quote_currency is None):
            return self._error(
                "missing_quote_currency",
                "symbol and quote_currency must be supplied together",
                "quote_currency" if quote_currency is None else "symbol",
            )
        if status is not None and status not in QUOTE_STATUSES:
            return self._error("invalid_status", "status must be current or superseded", "status")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            return self._error("invalid_limit", "limit must be an integer between 1 and 100", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return self._error("invalid_offset", "offset must be a non-negative integer", "offset")
        lower = None
        if last_trading_day_from is not None:
            lower = _parse_date(last_trading_day_from)
            if lower is None:
                return self._error(
                    "invalid_date",
                    f"last_trading_day_from must be a calendar date YYYY-MM-DD, got {last_trading_day_from!r}",
                    "last_trading_day_from",
                )
        upper = None
        if last_trading_day_to is not None:
            upper = _parse_date(last_trading_day_to)
            if upper is None:
                return self._error(
                    "invalid_date",
                    f"last_trading_day_to must be a calendar date YYYY-MM-DD, got {last_trading_day_to!r}",
                    "last_trading_day_to",
                )
        if lower is not None and upper is not None and lower > upper:
            return self._error(
                "invalid_interval",
                "last_trading_day_from must be on or before last_trading_day_to",
                "last_trading_day_from",
            )
        rows: List[Quote] = []
        for quote in self.config.quotes.values():
            if symbol is not None and (quote.symbol != symbol or quote.quote_currency != quote_currency):
                continue
            if status is not None and quote.status != status:
                continue
            day = _parse_date(quote.last_trading_day)
            if lower is not None and (day is None or day < lower):
                continue
            if upper is not None and (day is None or day > upper):
                continue
            rows.append(quote)
        rows.sort(key=lambda quote: quote.quote_ref, reverse=True)
        rows.sort(key=lambda quote: (_parse_instant(quote.as_of) or self._now()), reverse=True)
        page = [self._quote_public(quote) for quote in rows[offset : offset + limit]]
        return {"count": len(page), "total": len(rows), "offset": offset, "results": page}


TOOL_CLASS = MarketFeed
