"""SettlementDesk - post-trade settlement desk of the Tidewater Investment Club.

The signed-in settlement clerk records TradingDesk executions and FundDesk fund
transactions, confirms trade and settlement dates, books USD cash, quantities and
fees, and issues the settlement_ref that PortfolioBook applies to cash and positions.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from src.utils.decorator import tool

TIME_ZONE = "America/New_York"
SETTLEMENT_CURRENCY = "USD"
RECORDED_BY = "settlement_clerk"
CENT = Decimal("0.01")
ZERO = Decimal("0")

HOLIDAY_NAMES: Dict[str, str] = {
    "2026-01-01": "New Year's Day",
    "2026-01-19": "Martin Luther King Jr. Day",
    "2026-02-16": "Washington's Birthday",
    "2026-05-25": "Memorial Day",
    "2026-06-19": "Juneteenth",
    "2026-07-03": "Independence Day (observed)",
    "2026-09-07": "Labor Day",
    "2026-10-12": "Columbus Day",
    "2026-11-11": "Veterans Day",
    "2026-11-26": "Thanksgiving Day",
    "2026-12-25": "Christmas Day",
}
HOLIDAY_DATES = {date.fromisoformat(key) for key in HOLIDAY_NAMES}

SETTLEMENT_CYCLES: List[Dict[str, str]] = [
    {
        "asset_class": "equity",
        "condition": "all",
        "cycle_code": "T1",
        "business_days": 1,
        "basis": "SEC Rule 15c6-1 regular way",
    },
    {
        "asset_class": "currency_pair",
        "condition": "symbol USD/CAD or USDCAD",
        "cycle_code": "T1",
        "business_days": 1,
        "basis": "North American spot convention",
    },
    {
        "asset_class": "currency_pair",
        "condition": "all other pairs",
        "cycle_code": "T2",
        "business_days": 2,
        "basis": "spot FX convention",
    },
    {
        "asset_class": "digital_asset",
        "condition": "all",
        "cycle_code": "T0",
        "business_days": 0,
        "basis": "atomic same-day convention",
    },
    {
        "asset_class": "fund",
        "condition": "subscription or redemption",
        "cycle_code": "T1",
        "business_days": 1,
        "basis": "fund cash convention",
    },
]

KINDS = ["market_execution", "fund_subscription", "fund_redemption"]
STATUSES = ["pending_settlement", "settled", "voided"]
UPSTREAM_STANDINGS = [
    "standing",
    "execution_corrected",
    "execution_voided",
    "nav_restated",
    "nav_withdrawn",
]
CASH_DIRECTIONS = ["debit", "credit"]
CORRECTION_REASONS = ["wrong_settlement_date", "execution_corrected", "nav_restated"]
VOID_REASONS = [
    "wrong_execution",
    "wrong_fund_transaction",
    "execution_voided",
    "nav_withdrawn",
    "duplicate_settlement",
]


class DeskError(ValueError):
    """Controlled refusal carrying the public error envelope fields."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


class DeskBase(BaseModel):
    """Shared base model that refuses non-finite floats in stored state."""

    model_config = ConfigDict(allow_inf_nan=False)


def _dec(value) -> Decimal:
    try:
        parsed = Decimal(str(value))
    except (ArithmeticError, ValueError):
        raise ValueError(f"{value!r} is not a decimal number.")
    if not parsed.is_finite():
        raise ValueError(f"{value!r} is not a finite decimal number.")
    return parsed


def _money(value: Decimal) -> Decimal:
    try:
        rounded = value.quantize(CENT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ArithmeticError, ValueError):
        raise DeskError(
            "invalid_amount", "The cash amount is outside the representable range.", None
        )
    try:
        as_float = float(rounded)
    except (OverflowError, ValueError):
        as_float = math.inf
    if not rounded.is_finite() or not math.isfinite(as_float):
        raise DeskError(
            "invalid_amount", "The cash amount is outside the representable range.", None
        )
    return rounded


def _gross_cash(quantity, price) -> Decimal:
    return _money(_dec(quantity) * _dec(price))


def _net_effect(gross: Decimal, fee: Decimal, direction: str) -> Decimal:
    return _money(gross + fee) if direction == "debit" else _money(gross - fee)


def _parse_date(value, field: str) -> date:
    if not isinstance(value, str):
        raise DeskError("invalid_date", f"{field} must be a date string in YYYY-MM-DD format.", field)
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        raise DeskError("invalid_date", f"{field} must be a valid calendar date in YYYY-MM-DD format.", field)
    if parsed.isoformat() != value:
        raise DeskError("invalid_date", f"{field} must be written exactly as YYYY-MM-DD.", field)
    return parsed


def _parse_instant(value, field: str) -> datetime:
    if not isinstance(value, str) or value == "":
        raise DeskError("invalid_instant", f"{field} must be an ISO-8601 instant string.", field)
    text = value
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise DeskError(
            "invalid_instant",
            f"{field} must be an ISO-8601 instant with a UTC offset or Z, e.g. 2026-07-20T13:52:00Z.",
            field,
        )
    if parsed.tzinfo is None:
        raise DeskError("invalid_instant", f"{field} must include a UTC offset or Z.", field)
    return parsed.astimezone(timezone.utc)


def _iso_z(moment: datetime) -> str:
    text = moment.astimezone(timezone.utc).isoformat()
    if text.endswith("+00:00"):
        return text[:-6] + "Z"
    return text


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _ny_offset_hours(moment: datetime) -> int:
    year = moment.astimezone(timezone.utc).year
    start = datetime.combine(_nth_sunday(year, 3, 2), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=7)
    end = datetime.combine(_nth_sunday(year, 11, 1), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=6)
    return -4 if start <= moment.astimezone(timezone.utc) < end else -5


def _to_ny(moment: datetime) -> datetime:
    return moment.astimezone(timezone(timedelta(hours=_ny_offset_hours(moment))))


def _ny_date(moment: datetime) -> date:
    return _to_ny(moment).date()


def _is_business_day(day: date) -> bool:
    return day.weekday() < 5 and day not in HOLIDAY_DATES


def _add_business_days(day: date, count: int) -> date:
    current = day
    remaining = count
    while remaining > 0:
        current = current + timedelta(days=1)
        if _is_business_day(current):
            remaining -= 1
    return current


def _cycle_for(asset_class: str, symbol: str) -> tuple:
    if asset_class == "digital_asset":
        return "T0", 0
    if asset_class == "currency_pair":
        normalised = symbol.replace("/", "").replace("-", "").replace("_", "").upper()
        return ("T1", 1) if normalised == "USDCAD" else ("T2", 2)
    return "T1", 1


def _text(value, field: str) -> str:
    if not isinstance(value, str):
        raise DeskError("invalid_argument", f"{field} must be a string.", field)
    if value == "":
        raise DeskError("invalid_argument", f"{field} must not be empty.", field)
    return value


def _opt_text(value, field: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise DeskError("invalid_argument", f"{field} must be a string or null.", field)
    return value


def _number(value, field: str, *, gt: Optional[Decimal] = None, ge: Optional[Decimal] = None) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise DeskError("invalid_argument", f"{field} must be a JSON number.", field)
    try:
        finite = math.isfinite(value)
    except (OverflowError, ValueError, TypeError):
        finite = False
    if not finite:
        raise DeskError("invalid_argument", f"{field} must be a finite number.", field)
    parsed = _dec(value)
    if not parsed.is_finite():
        raise DeskError("invalid_argument", f"{field} must be a finite number.", field)
    try:
        as_float = float(parsed)
    except (OverflowError, ValueError):
        as_float = math.inf
    if not math.isfinite(as_float):
        raise DeskError("invalid_argument", f"{field} must be a finite number.", field)
    if gt is not None and parsed <= gt:
        raise DeskError("invalid_argument", f"{field} must be greater than {gt}.", field)
    if ge is not None and parsed < ge:
        raise DeskError("invalid_argument", f"{field} must be {ge} or more.", field)
    return parsed


def _int_arg(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise DeskError("invalid_argument", f"{field} must be an integer.", field)
    return value


class PriorExecutionVersion(DeskBase):
    version: int
    filled_quantity: float
    price: float
    fee_usd: float
    executed_at: str
    trade_date: str
    superseded_at: str


class ExecutionHandoff(DeskBase):
    execution_ref: str = Field(description="TradingDesk execution identifier.")
    order_ref: str = Field(description="TradingDesk order the execution belongs to.")
    approval_ref: str = Field(description="PortfolioBook approved instruction reference.")
    symbol: str = Field(description="Instrument symbol as executed.")
    quote_currency: str = Field(description="Quote currency of the instrument.")
    asset_class: Literal["equity", "currency_pair", "digital_asset"] = Field(
        description="Asset class selecting the settlement cycle."
    )
    side: Literal["buy", "sell"] = Field(description="Buy settles as a USD debit, sell as a credit.")
    filled_quantity: float = Field(gt=0, description="Filled quantity in instrument units.")
    price: float = Field(gt=0, description="Execution price per unit in the quote currency.")
    fee_usd: float = Field(ge=0, description="Venue fee in USD.")
    trade_date: str = Field(description="Trade date in America/New_York, YYYY-MM-DD.")
    executed_at: str = Field(description="Execution instant, ISO-8601.")
    venue_trade_ref: str = Field(description="Simulated venue trade reference.")
    status: Literal["active", "voided"] = "active"
    version: int = 1
    prior_versions: List[PriorExecutionVersion] = Field(default_factory=list)
    void_reason: Optional[str] = None
    settlement_ref: Optional[str] = None
    recorded_at: str
    updated_at: str


class NavHistoryEntry(DeskBase):
    nav_per_unit: float
    nav_status: Literal["published", "restated", "withdrawn"]
    note: Optional[str] = None
    received_at: str


class FundTransactionHandoff(DeskBase):
    fund_transaction_ref: str = Field(description="FundDesk fund transaction reference.")
    kind: Literal["subscription", "redemption"] = Field(description="Fixes the cash direction.")
    fund_symbol: str = Field(description="Balanced fund symbol.")
    quote_currency: Literal["USD"] = "USD"
    approval_ref: Optional[str] = None
    units: float = Field(gt=0, description="Fund units subscribed or redeemed.")
    nav_per_unit: float = Field(gt=0, description="Published dated NAV per unit in USD.")
    nav_date: str = Field(description="Valuation date of the published NAV, YYYY-MM-DD.")
    nav_status: Literal["published", "restated", "withdrawn"] = "published"
    nav_history: List[NavHistoryEntry] = Field(default_factory=list)
    order_received_at: str = Field(description="Instant FundDesk received the order.")
    trade_date: str = Field(description="Fund order trade date in America/New_York.")
    fee_usd: float = Field(ge=0, description="Fund fee in USD.")
    settlement_ref: Optional[str] = None
    recorded_at: str
    updated_at: str


class PriorSettlementVersion(DeskBase):
    version: int
    status: Literal["pending_settlement", "settled", "voided"]
    trade_date: str
    settlement_date: str
    settled_quantity: float
    price_per_unit: Optional[float] = None
    nav_per_unit: Optional[float] = None
    fee_usd: float
    cash_amount_usd: float
    net_cash_effect_usd: float
    upstream_standing: str
    correction_reason: Optional[str] = None
    superseded_at: str


class SettlementRecord(DeskBase):
    settlement_ref: str = Field(description="Desk-assigned STL-<year>-<6-digit sequence>.")
    kind: Literal["market_execution", "fund_subscription", "fund_redemption"]
    status: Literal["pending_settlement", "settled", "voided"] = "pending_settlement"
    symbol: str
    quote_currency: str
    asset_class: Literal["equity", "currency_pair", "digital_asset", "fund"]
    execution_ref: Optional[str] = None
    order_ref: Optional[str] = None
    approval_ref: Optional[str] = None
    fund_transaction_ref: Optional[str] = None
    side: Optional[Literal["buy", "sell"]] = None
    price_per_unit: Optional[float] = None
    nav_per_unit: Optional[float] = None
    nav_date: Optional[str] = None
    executed_at: Optional[str] = None
    trade_date: str
    settlement_cycle_code: Literal["T0", "T1", "T2"]
    standard_settlement_date: str
    settlement_date: str
    settled_quantity: float
    gross_cash_usd: float
    fee_usd: float
    cash_amount_usd: float
    cash_direction: Literal["debit", "credit"]
    net_cash_effect_usd: float
    version: int = 1
    prior_versions: List[PriorSettlementVersion] = Field(default_factory=list)
    correction_reason: Optional[str] = None
    void_reason: Optional[str] = None
    upstream_standing: Literal[
        "standing",
        "execution_corrected",
        "execution_voided",
        "nav_restated",
        "nav_withdrawn",
    ] = "standing"
    recorded_at: str
    recorded_by: str = RECORDED_BY
    settled_at: Optional[str] = None


class SettlementEvent(DeskBase):
    event_ref: str
    subject_type: Literal["settlement", "execution_handoff", "fund_transaction_handoff"]
    subject_ref: str
    event_code: Literal[
        "handoff_recorded",
        "handoff_corrected",
        "handoff_voided",
        "nav_restated",
        "nav_withdrawn",
        "upstream_flagged",
        "settlement_recorded",
        "settlement_confirmed",
        "settlement_corrected",
        "settlement_voided",
    ]
    at: str
    actor: str = RECORDED_BY
    note: Optional[str] = None
    version_after: int


class SettlementCalendarEntry(DeskBase):
    date: str = Field(description="Calendar date YYYY-MM-DD.")
    day_type: Literal["business_day", "weekend", "holiday"]
    holiday_name: Optional[str] = None


def _default_holidays() -> Dict[str, SettlementCalendarEntry]:
    return {
        key: SettlementCalendarEntry(date=key, day_type="holiday", holiday_name=name)
        for key, name in HOLIDAY_NAMES.items()
    }


class MainModel(DeskBase):
    current_time: str = "2026-07-20T14:00:00+00:00"
    settlement_seq: int = 0
    event_seq: int = 0
    executions: Dict[str, ExecutionHandoff] = Field(default_factory=dict)
    fund_transactions: Dict[str, FundTransactionHandoff] = Field(default_factory=dict)
    settlements: Dict[str, SettlementRecord] = Field(default_factory=dict)
    events: Dict[str, SettlementEvent] = Field(default_factory=dict)
    holidays: Dict[str, SettlementCalendarEntry] = Field(default_factory=_default_holidays)


AUTHORING_POLICY = {
    "seed": ["/executions", "/fund_transactions"],
    "advance": ["/executions", "/fund_transactions"],
    "protected": [
        "/current_time",
        "/executions/*/execution_ref",
        "/executions/*/recorded_at",
        "/fund_transactions/*/fund_transaction_ref",
        "/fund_transactions/*/recorded_at",
    ],
    "collections": {
        "/executions": {"key": "execution_ref"},
        "/fund_transactions": {"key": "fund_transaction_ref"},
        "/settlements": {
            "key": "settlement_ref",
            "counter": "/settlement_seq",
            "counter_pattern": r"STL-\d{4}-(\d{6})",
        },
        "/events": {
            "key": "event_ref",
            "counter": "/event_seq",
            "counter_pattern": r"SEV-\d{4}-(\d{6})",
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits: links, copies and derived amounts."""
    executions = after.get("executions") or {}
    funds = after.get("fund_transactions") or {}
    settlements = after.get("settlements") or {}
    events = after.get("events") or {}

    for key, row in executions.items():
        if row.get("execution_ref") != key:
            raise ValueError(f"execution {key}: execution_ref must equal the collection key {key}.")
        linked = row.get("settlement_ref")
        if linked:
            record = settlements.get(linked)
            if record is None:
                raise ValueError(
                    f"execution {key} field settlement_ref references unknown settlement {linked}; "
                    f"use an existing settlement reference or null."
                )
            if record.get("status") == "voided":
                raise ValueError(
                    f"execution {key} field settlement_ref must not reference voided settlement {linked}; "
                    f"use a pending_settlement or settled reference, or null."
                )
            if record.get("execution_ref") != key:
                raise ValueError(
                    f"execution {key} field settlement_ref points at settlement {linked} which settles "
                    f"execution {record.get('execution_ref')}."
                )

    for key, row in funds.items():
        if row.get("fund_transaction_ref") != key:
            raise ValueError(f"fund transaction {key}: fund_transaction_ref must equal the collection key {key}.")
        linked = row.get("settlement_ref")
        if linked:
            record = settlements.get(linked)
            if record is None:
                raise ValueError(
                    f"fund transaction {key} field settlement_ref references unknown settlement {linked}; "
                    f"use an existing settlement reference or null."
                )
            if record.get("status") == "voided":
                raise ValueError(
                    f"fund transaction {key} field settlement_ref must not reference voided settlement "
                    f"{linked}; use a pending_settlement or settled reference, or null."
                )
            if record.get("fund_transaction_ref") != key:
                raise ValueError(
                    f"fund transaction {key} field settlement_ref points at settlement {linked} which settles "
                    f"fund transaction {record.get('fund_transaction_ref')}."
                )

    for key, record in settlements.items():
        if record.get("settlement_ref") != key:
            raise ValueError(f"settlement {key}: settlement_ref must equal the collection key {key}.")
        execution_ref = record.get("execution_ref")
        fund_ref = record.get("fund_transaction_ref")
        if execution_ref:
            handoff = executions.get(execution_ref)
            if handoff is None:
                raise ValueError(
                    f"settlement {key} field execution_ref references unknown execution {execution_ref}."
                )
            if record.get("price_per_unit") is None:
                raise ValueError(
                    f"settlement {key} field price_per_unit must be a number for a market settlement."
                )
            if record.get("upstream_standing") == "standing" and _dec(
                record.get("settled_quantity")
            ) != _dec(handoff.get("filled_quantity")):
                raise ValueError(
                    f"settlement {key} field settled_quantity {record.get('settled_quantity')} must equal "
                    f"execution {execution_ref} filled_quantity {handoff.get('filled_quantity')} while the "
                    f"record is standing."
                )
            direction = "debit" if handoff.get("side") == "buy" else "credit"
            expected = _gross_cash(record.get("settled_quantity"), record.get("price_per_unit"))
        elif fund_ref:
            handoff = funds.get(fund_ref)
            if handoff is None:
                raise ValueError(
                    f"settlement {key} field fund_transaction_ref references unknown fund transaction {fund_ref}."
                )
            if record.get("nav_per_unit") is None:
                raise ValueError(
                    f"settlement {key} field nav_per_unit must be a number for a fund settlement."
                )
            if record.get("upstream_standing") == "standing" and _dec(
                record.get("settled_quantity")
            ) != _dec(handoff.get("units")):
                raise ValueError(
                    f"settlement {key} field settled_quantity {record.get('settled_quantity')} must equal "
                    f"fund transaction {fund_ref} units {handoff.get('units')} while the record is standing."
                )
            direction = "debit" if handoff.get("kind") == "subscription" else "credit"
            expected = _gross_cash(record.get("settled_quantity"), record.get("nav_per_unit"))
        else:
            raise ValueError(
                f"settlement {key} must reference either an execution_ref or a fund_transaction_ref."
            )
        if record.get("cash_direction") != direction:
            raise ValueError(
                f"settlement {key} field cash_direction {record.get('cash_direction')} must be {direction} "
                f"for its source fact."
            )
        if _dec(record.get("gross_cash_usd")) != expected:
            raise ValueError(
                f"settlement {key} field gross_cash_usd {record.get('gross_cash_usd')} must equal "
                f"{expected} (settled quantity times price)."
            )
        if _dec(record.get("cash_amount_usd")) != expected:
            raise ValueError(
                f"settlement {key} field cash_amount_usd {record.get('cash_amount_usd')} must equal the gross "
                f"consideration {expected}."
            )
        net = _net_effect(expected, _dec(record.get("fee_usd")), direction)
        if _dec(record.get("net_cash_effect_usd")) != net:
            raise ValueError(
                f"settlement {key} field net_cash_effect_usd {record.get('net_cash_effect_usd')} must equal "
                f"{net} for a {direction} of gross {expected} and fee {record.get('fee_usd')}."
            )

    for key, event in events.items():
        if event.get("event_ref") != key:
            raise ValueError(f"event {key}: event_ref must equal the collection key {key}.")
        subject_type = event.get("subject_type")
        subject_ref = event.get("subject_ref")
        if subject_type == "settlement" and subject_ref not in settlements:
            raise ValueError(f"event {key} field subject_ref references unknown settlement {subject_ref}.")
        if subject_type == "execution_handoff" and subject_ref not in executions:
            raise ValueError(f"event {key} field subject_ref references unknown execution {subject_ref}.")
        if subject_type == "fund_transaction_handoff" and subject_ref not in funds:
            raise ValueError(f"event {key} field subject_ref references unknown fund transaction {subject_ref}.")


def advance(state: dict, new_time: str) -> dict:
    """Runtime clock advance. Settlements stay pending until confirm_settlement runs."""
    updated = dict(state)
    updated["current_time"] = new_time
    return updated


class SettlementDesk:
    """Post-trade settlement desk serving the signed-in settlement clerk."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers
    def _now_dt(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _now_iso(self) -> str:
        return _iso_z(self._now_dt())

    def _today(self) -> date:
        return _ny_date(self._now_dt())

    def _refuse(self, exc: DeskError) -> dict:
        return {"error": {"code": exc.code, "message": exc.message, "field": exc.field}}

    def _page(self, limit, offset, default_limit: int = 20):
        if limit is None:
            size = default_limit
        else:
            size = _int_arg(limit, "limit")
            if size < 1 or size > 100:
                raise DeskError("invalid_filter", "limit must be between 1 and 100.", "limit")
        if offset is None:
            start = 0
        else:
            start = _int_arg(offset, "offset")
            if start < 0:
                raise DeskError("invalid_filter", "offset must be 0 or more.", "offset")
        return size, start

    def _record_event(self, subject_type: str, subject_ref: str, event_code: str, note, version_after: int):
        year = self._now_dt().year
        seq = self.config.event_seq
        while True:
            seq += 1
            ref = f"SEV-{year}-{seq:06d}"
            if ref not in self.config.events:
                break
        event = SettlementEvent(
            event_ref=ref,
            subject_type=subject_type,
            subject_ref=subject_ref,
            event_code=event_code,
            at=self._now_iso(),
            note=note,
            version_after=version_after,
        )
        self.config.event_seq = seq
        self.config.events[ref] = event
        return event

    def _events_for(self, subject_type: str, subject_ref: str) -> List[SettlementEvent]:
        events = [
            event
            for event in self.config.events.values()
            if event.subject_type == subject_type and event.subject_ref == subject_ref
        ]
        events.sort(key=lambda item: item.event_ref)
        return events

    def _peek_settlement_ref(self):
        year = self._now_dt().year
        seq = self.config.settlement_seq
        while True:
            seq += 1
            ref = f"STL-{year}-{seq:06d}"
            if ref not in self.config.settlements:
                return seq, ref

    def _live_settlement_for_execution(self, execution_ref: str):
        linked = self.config.executions[execution_ref].settlement_ref if execution_ref in self.config.executions else None
        if linked and linked in self.config.settlements:
            record = self.config.settlements[linked]
            if record.status in ("pending_settlement", "settled"):
                return record
        for record in self.config.settlements.values():
            if record.execution_ref == execution_ref and record.status in ("pending_settlement", "settled"):
                return record
        return None

    def _live_settlement_for_fund(self, fund_transaction_ref: str):
        linked = (
            self.config.fund_transactions[fund_transaction_ref].settlement_ref
            if fund_transaction_ref in self.config.fund_transactions
            else None
        )
        if linked and linked in self.config.settlements:
            record = self.config.settlements[linked]
            if record.status in ("pending_settlement", "settled"):
                return record
        for record in self.config.settlements.values():
            if record.fund_transaction_ref == fund_transaction_ref and record.status in (
                "pending_settlement",
                "settled",
            ):
                return record
        return None

    def _standard_date(self, trade_date: str, asset_class: str, symbol: str):
        cycle, days = _cycle_for(asset_class, symbol)
        standard = _add_business_days(_parse_date(trade_date, "trade_date"), days)
        return cycle, standard

    def _execution_payload(self, handoff: ExecutionHandoff) -> dict:
        cycle, standard = self._standard_date(handoff.trade_date, handoff.asset_class, handoff.symbol)
        live = self._live_settlement_for_execution(handoff.execution_ref)
        settled = float(live.settled_quantity) if live is not None else 0.0
        return {
            "execution_ref": handoff.execution_ref,
            "order_ref": handoff.order_ref,
            "approval_ref": handoff.approval_ref,
            "symbol": handoff.symbol,
            "quote_currency": handoff.quote_currency,
            "asset_class": handoff.asset_class,
            "side": handoff.side,
            "filled_quantity": handoff.filled_quantity,
            "price": handoff.price,
            "fee_usd": handoff.fee_usd,
            "trade_date": handoff.trade_date,
            "executed_at": handoff.executed_at,
            "venue_trade_ref": handoff.venue_trade_ref,
            "version": handoff.version,
            "status": handoff.status,
            "void_reason": handoff.void_reason,
            "prior_versions": [entry.model_dump() for entry in handoff.prior_versions],
            "settlement_ref": live.settlement_ref if live is not None else None,
            "settled_quantity": settled,
            "unsettled_quantity": float(_dec(handoff.filled_quantity) - _dec(settled)),
            "settlement_cycle_code": cycle,
            "standard_settlement_date": standard.isoformat(),
            "recorded_at": handoff.recorded_at,
            "updated_at": handoff.updated_at,
        }

    def _fund_payload(self, handoff: FundTransactionHandoff) -> dict:
        cycle, standard = self._standard_date(handoff.trade_date, "fund", handoff.fund_symbol)
        live = self._live_settlement_for_fund(handoff.fund_transaction_ref)
        settled = float(live.settled_quantity) if live is not None else 0.0
        return {
            "fund_transaction_ref": handoff.fund_transaction_ref,
            "kind": handoff.kind,
            "fund_symbol": handoff.fund_symbol,
            "quote_currency": handoff.quote_currency,
            "approval_ref": handoff.approval_ref,
            "units": handoff.units,
            "nav_per_unit": handoff.nav_per_unit,
            "nav_date": handoff.nav_date,
            "nav_status": handoff.nav_status,
            "nav_history": [entry.model_dump() for entry in handoff.nav_history],
            "order_received_at": handoff.order_received_at,
            "trade_date": handoff.trade_date,
            "fee_usd": handoff.fee_usd,
            "settlement_ref": live.settlement_ref if live is not None else None,
            "settled_units": settled,
            "unsettled_units": float(_dec(handoff.units) - _dec(settled)),
            "settlement_cycle_code": cycle,
            "standard_settlement_date": standard.isoformat(),
            "cash_direction": "debit" if handoff.kind == "subscription" else "credit",
            "recorded_at": handoff.recorded_at,
            "updated_at": handoff.updated_at,
        }

    def _settlement_payload(self, record: SettlementRecord) -> dict:
        return {
            "settlement_ref": record.settlement_ref,
            "kind": record.kind,
            "status": record.status,
            "symbol": record.symbol,
            "quote_currency": record.quote_currency,
            "asset_class": record.asset_class,
            "execution_ref": record.execution_ref,
            "order_ref": record.order_ref,
            "approval_ref": record.approval_ref,
            "fund_transaction_ref": record.fund_transaction_ref,
            "side": record.side,
            "price_per_unit": record.price_per_unit,
            "nav_per_unit": record.nav_per_unit,
            "nav_date": record.nav_date,
            "executed_at": record.executed_at,
            "trade_date": record.trade_date,
            "settlement_cycle_code": record.settlement_cycle_code,
            "standard_settlement_date": record.standard_settlement_date,
            "settlement_date": record.settlement_date,
            "settled_quantity": record.settled_quantity,
            "gross_cash_usd": record.gross_cash_usd,
            "fee_usd": record.fee_usd,
            "cash_amount_usd": record.cash_amount_usd,
            "cash_direction": record.cash_direction,
            "net_cash_effect_usd": record.net_cash_effect_usd,
            "version": record.version,
            "prior_versions": [entry.model_dump() for entry in record.prior_versions],
            "correction_reason": record.correction_reason,
            "void_reason": record.void_reason,
            "upstream_standing": record.upstream_standing,
            "recorded_at": record.recorded_at,
            "recorded_by": record.recorded_by,
            "settled_at": record.settled_at,
        }

    def _settlement_list_row(self, record: SettlementRecord) -> dict:
        return {
            "settlement_ref": record.settlement_ref,
            "kind": record.kind,
            "status": record.status,
            "symbol": record.symbol,
            "quote_currency": record.quote_currency,
            "asset_class": record.asset_class,
            "execution_ref": record.execution_ref,
            "order_ref": record.order_ref,
            "approval_ref": record.approval_ref,
            "fund_transaction_ref": record.fund_transaction_ref,
            "trade_date": record.trade_date,
            "standard_settlement_date": record.standard_settlement_date,
            "settlement_date": record.settlement_date,
            "settled_quantity": record.settled_quantity,
            "cash_amount_usd": record.cash_amount_usd,
            "fee_usd": record.fee_usd,
            "cash_direction": record.cash_direction,
            "net_cash_effect_usd": record.net_cash_effect_usd,
            "version": record.version,
            "upstream_standing": record.upstream_standing,
            "void_reason": record.void_reason,
            "recorded_at": record.recorded_at,
            "settled_at": record.settled_at,
        }

    def _execution_blockers(self, handoff: ExecutionHandoff) -> List[str]:
        blockers: List[str] = []
        if handoff.status == "voided":
            blockers.append("execution_voided")
        if self._live_settlement_for_execution(handoff.execution_ref) is not None:
            blockers.append("execution_already_settled")
        try:
            if _parse_instant(handoff.executed_at, "executed_at") > self._now_dt():
                blockers.append("executed_at_after_current_time")
        except DeskError:
            blockers.append("invalid_executed_at")
        return blockers

    def _fund_blockers(self, handoff: FundTransactionHandoff) -> List[str]:
        blockers: List[str] = []
        if handoff.nav_status == "withdrawn":
            blockers.append("nav_withdrawn")
        if self._live_settlement_for_fund(handoff.fund_transaction_ref) is not None:
            blockers.append("fund_transaction_already_settled")
        try:
            if _parse_instant(handoff.order_received_at, "order_received_at") > self._now_dt():
                blockers.append("order_received_after_current_time")
        except DeskError:
            blockers.append("invalid_order_received_at")
        if handoff.kind == "redemption":
            gross = _gross_cash(handoff.units, handoff.nav_per_unit)
            if _dec(handoff.fee_usd) > gross:
                blockers.append("redemption_fee_exceeds_gross")
        return blockers

    # ------------------------------------------------------------- discovery
    @tool
    def get_reference_data(self) -> dict:
        """Returns the closed catalogues this desk validates against and the current business date.

        Read-only. Gives the settlement cycles per asset class, accepted settlement kinds, statuses,
        upstream standings, cash directions, correction and void reason codes, the single settlement
        currency, the 2026 US market holidays used in business-day arithmetic, and current_time
        rendered in America/New_York so the clerk knows which date counts as today.

        Returns:
            A dict with current_time_utc, current_time_local, current_date_local, time_zone and the
            catalogue lists settlement_cycles, kinds, statuses, upstream_standings, cash_directions,
            correction_reasons, void_reasons, settlement_currencies and holidays_2026.
        """
        now = self._now_dt()
        return {
            "current_time_utc": _iso_z(now),
            "current_time_local": _to_ny(now).isoformat(),
            "current_date_local": _ny_date(now).isoformat(),
            "time_zone": TIME_ZONE,
            "settlement_cycles": [dict(entry) for entry in SETTLEMENT_CYCLES],
            "kinds": list(KINDS),
            "statuses": list(STATUSES),
            "upstream_standings": list(UPSTREAM_STANDINGS),
            "cash_directions": list(CASH_DIRECTIONS),
            "correction_reasons": list(CORRECTION_REASONS),
            "void_reasons": list(VOID_REASONS),
            "settlement_currencies": [{"code": SETTLEMENT_CURRENCY, "minor_units": 2}],
            "holidays_2026": [
                {"date": day.isoformat(), "name": HOLIDAY_NAMES[day.isoformat()]}
                for day in sorted(HOLIDAY_DATES)
            ],
        }

    @tool
    def list_settlement_queue(
        self,
        queue_type: Optional[
            Literal[
                "execution_awaiting_settlement",
                "fund_transaction_awaiting_settlement",
                "pending_settlement_due",
                "pending_settlement_not_due",
            ]
        ] = None,
        symbol: Optional[str] = None,
        due_on_or_before: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Lists the clerk's work queue: unsettled handoffs plus pending settlements.

        Read-only. Rows are executions with no live settlement, fund transactions with no live
        settlement, and pending settlements whose settlement date has or has not yet arrived, each
        carrying its derived due date and any blockers so it can be handed to settle_execution,
        settle_fund_transaction or confirm_settlement.

        Args:
            queue_type: Optional filter, one of execution_awaiting_settlement,
                fund_transaction_awaiting_settlement, pending_settlement_due,
                pending_settlement_not_due; omit for all four.
            symbol: Optional exact instrument or fund symbol, e.g. BTC-USD or TICBAL.
            due_on_or_before: Optional inclusive upper bound YYYY-MM-DD on the row's due_on date.
            limit: Page size 1-100; default 20.
            offset: Rows to skip; default 0.

        Returns:
            A dict with total, limit, offset and rows, each row carrying queue_type, subject_ref,
            due_on, blockers and either execution or fund_transaction or settlement details.
        """
        try:
            size, start = self._page(limit, offset)
            symbol_filter = _opt_text(symbol, "symbol")
            if due_on_or_before is None:
                due_bound = None
            else:
                due_bound = _parse_date(due_on_or_before, "due_on_or_before").isoformat()
            today = self._today().isoformat()
            rows: List[dict] = []

            for handoff in self.config.executions.values():
                if handoff.status != "active":
                    continue
                if self._live_settlement_for_execution(handoff.execution_ref) is not None:
                    continue
                payload = self._execution_payload(handoff)
                rows.append(
                    {
                        "queue_type": "execution_awaiting_settlement",
                        "subject_ref": handoff.execution_ref,
                        "symbol": handoff.symbol,
                        "due_on": payload["standard_settlement_date"],
                        "blockers": self._execution_blockers(handoff),
                        "execution": payload,
                    }
                )

            for handoff in self.config.fund_transactions.values():
                if self._live_settlement_for_fund(handoff.fund_transaction_ref) is not None:
                    continue
                payload = self._fund_payload(handoff)
                rows.append(
                    {
                        "queue_type": "fund_transaction_awaiting_settlement",
                        "subject_ref": handoff.fund_transaction_ref,
                        "symbol": handoff.fund_symbol,
                        "due_on": payload["standard_settlement_date"],
                        "blockers": self._fund_blockers(handoff),
                        "fund_transaction": payload,
                    }
                )

            for record in self.config.settlements.values():
                if record.status != "pending_settlement":
                    continue
                kind = "pending_settlement_due" if record.settlement_date <= today else "pending_settlement_not_due"
                rows.append(
                    {
                        "queue_type": kind,
                        "subject_ref": record.settlement_ref,
                        "symbol": record.symbol,
                        "due_on": record.settlement_date,
                        "blockers": (
                            []
                            if record.upstream_standing == "standing"
                            else [record.upstream_standing]
                        ),
                        "settlement": self._settlement_list_row(record),
                    }
                )

            if queue_type is not None:
                if queue_type not in (
                    "execution_awaiting_settlement",
                    "fund_transaction_awaiting_settlement",
                    "pending_settlement_due",
                    "pending_settlement_not_due",
                ):
                    raise DeskError(
                        "invalid_filter",
                        "queue_type is not one of the documented values.",
                        "queue_type",
                    )
                rows = [row for row in rows if row["queue_type"] == queue_type]
            if symbol_filter is not None:
                rows = [row for row in rows if row["symbol"] == symbol_filter]
            if due_bound is not None:
                rows = [row for row in rows if row["due_on"] <= due_bound]

            rows.sort(key=lambda row: (row["due_on"], row["subject_ref"], row["queue_type"]))
            return {
                "total": len(rows),
                "limit": size,
                "offset": start,
                "rows": rows[start : start + size],
            }
        except DeskError as exc:
            return self._refuse(exc)

    @tool
    def list_handoffs(
        self,
        subject_type: Literal["execution", "fund_transaction"],
        symbol: Optional[str] = None,
        order_ref: Optional[str] = None,
        reference: Optional[str] = None,
        status: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Finds any execution or fund transaction already recorded locally, settled or not.

        Read-only. Returns the local handoff rows with their current version, upstream status, live
        settlement reference and settled/unsettled quantities, newest receipt first.

        Args:
            subject_type: Required: execution or fund_transaction.
            symbol: Optional exact instrument symbol (executions) or fund symbol (fund transactions).
            order_ref: Optional TradingDesk order reference; valid only for executions.
            reference: Optional exact execution_ref or fund_transaction_ref to look up.
            status: Optional upstream status: active or voided for executions; published, restated or
                withdrawn for fund transactions.
            limit: Page size 1-100; default 20.
            offset: Rows to skip; default 0.

        Returns:
            A dict with subject_type, total, limit, offset and handoffs, each row carrying the
            handoff fields plus settlement_ref, settled_quantity and unsettled_quantity.
        """
        try:
            if subject_type not in ("execution", "fund_transaction"):
                raise DeskError(
                    "invalid_subject_type",
                    "subject_type must be execution or fund_transaction.",
                    "subject_type",
                )
            size, start = self._page(limit, offset)
            symbol_filter = _opt_text(symbol, "symbol")
            order_filter = _opt_text(order_ref, "order_ref")
            ref_filter = _opt_text(reference, "reference")
            status_filter = _opt_text(status, "status")

            if subject_type == "execution":
                allowed = ("active", "voided")
                if status_filter is not None and status_filter not in allowed:
                    raise DeskError(
                        "invalid_filter",
                        "status for an execution must be active or voided.",
                        "status",
                    )
                rows = [self._execution_payload(item) for item in self.config.executions.values()]
                if ref_filter is not None:
                    rows = [row for row in rows if row["execution_ref"] == ref_filter]
                if order_filter is not None:
                    rows = [row for row in rows if row["order_ref"] == order_filter]
            else:
                allowed = ("published", "restated", "withdrawn")
                if status_filter is not None and status_filter not in allowed:
                    raise DeskError(
                        "invalid_filter",
                        "status for a fund transaction must be published, restated or withdrawn.",
                        "status",
                    )
                if order_filter is not None:
                    raise DeskError(
                        "invalid_filter",
                        "order_ref applies only when subject_type is execution.",
                        "order_ref",
                    )
                rows = [self._fund_payload(item) for item in self.config.fund_transactions.values()]
                if ref_filter is not None:
                    rows = [row for row in rows if row["fund_transaction_ref"] == ref_filter]

            if symbol_filter is not None:
                key = "symbol" if subject_type == "execution" else "fund_symbol"
                rows = [row for row in rows if row[key] == symbol_filter]
            if status_filter is not None:
                status_key = "status" if subject_type == "execution" else "nav_status"
                rows = [row for row in rows if row[status_key] == status_filter]

            rows.sort(key=lambda row: (row["recorded_at"], row.get("execution_ref") or row.get("fund_transaction_ref")), reverse=True)
            return {
                "subject_type": subject_type,
                "total": len(rows),
                "limit": size,
                "offset": start,
                "handoffs": rows[start : start + size],
            }
        except DeskError as exc:
            return self._refuse(exc)

    @tool
    def get_order_settlement_summary(self, order_ref: str) -> dict:
        """Coverage readback for one TradingDesk order: every execution and its settlement.

        Read-only. Shows each recorded execution with its current version, filled quantity, live
        settlement reference and status, settled and unsettled quantities and any upstream flag, plus
        the order's total filled, total settled and unsettled remainder.

        Args:
            order_ref: TradingDesk order reference carried on the execution handoffs, e.g.
                ORD-2026-0031.

        Returns:
            A dict with order_ref, symbol, approval_ref, total_filled_quantity,
            total_settled_quantity, unsettled_quantity, cancelled_quantity (always null: this desk
            holds no order record) and the executions list.
        """
        try:
            reference = _text(order_ref, "order_ref")
            matches = [item for item in self.config.executions.values() if item.order_ref == reference]
            if not matches:
                raise DeskError(
                    "unknown_order",
                    f"No execution handoff exists for order reference {reference}.",
                    "order_ref",
                )
            matches.sort(key=lambda item: (item.recorded_at, item.execution_ref))
            total_filled = ZERO
            total_settled = ZERO
            executions: List[dict] = []
            for handoff in matches:
                payload = self._execution_payload(handoff)
                live = self._live_settlement_for_execution(handoff.execution_ref)
                total_filled += _dec(handoff.filled_quantity)
                total_settled += _dec(payload["settled_quantity"])
                executions.append(
                    {
                        "execution_ref": handoff.execution_ref,
                        "version": handoff.version,
                        "status": handoff.status,
                        "filled_quantity": handoff.filled_quantity,
                        "price": handoff.price,
                        "fee_usd": handoff.fee_usd,
                        "trade_date": handoff.trade_date,
                        "standard_settlement_date": payload["standard_settlement_date"],
                        "settlement_ref": live.settlement_ref if live is not None else None,
                        "settlement_status": live.status if live is not None else None,
                        "upstream_standing": live.upstream_standing if live is not None else None,
                        "settled_quantity": payload["settled_quantity"],
                        "unsettled_quantity": payload["unsettled_quantity"],
                    }
                )
            first = matches[0]
            return {
                "order_ref": reference,
                "symbol": first.symbol,
                "approval_ref": first.approval_ref,
                "total_filled_quantity": float(total_filled),
                "total_settled_quantity": float(total_settled),
                "unsettled_quantity": float(total_filled - total_settled),
                "cancelled_quantity": None,
                "executions": executions,
            }
        except DeskError as exc:
            return self._refuse(exc)
    # -------------------------------------------------------------- handoffs in
    @tool
    def record_execution_handoff(
        self,
        execution_ref: str,
        order_ref: str,
        approval_ref: str,
        symbol: str,
        quote_currency: str,
        asset_class: Literal["equity", "currency_pair", "digital_asset"],
        side: Literal["buy", "sell"],
        filled_quantity: float,
        price: float,
        fee_usd: float,
        trade_date: str,
        executed_at: str,
        venue_trade_ref: str,
    ) -> dict:
        """Records TradingDesk's execution locally so it can be previewed and settled.

        Writes a new execution handoff at version 1 with status active and appends a
        handoff_recorded event. Refuses a duplicate execution_ref, a non-positive filled quantity or
        price, a negative fee, an executed_at later than the current instant, or a trade_date that is
        not the America/New_York calendar date of executed_at. A cancelled order remainder has no
        execution, so it is never recorded here.

        Args:
            execution_ref: Execution reference from TradingDesk, e.g. EXE-2026-0007.
            order_ref: TradingDesk order reference, e.g. ORD-2026-0031.
            approval_ref: PortfolioBook approved instruction reference, e.g. APR-2026-0012.
            symbol: Executed instrument symbol, e.g. BTC-USD, VTI or USD/CAD.
            quote_currency: Quote currency of the instrument, e.g. USD or CAD.
            asset_class: equity, currency_pair or digital_asset; selects T1, T1/T2 or T0.
            side: buy (USD debit) or sell (USD credit).
            filled_quantity: Filled quantity in instrument units, greater than 0.
            price: Execution price per unit in the quote currency, greater than 0.
            fee_usd: Venue fee in USD, 0 or more.
            trade_date: Trade date YYYY-MM-DD in America/New_York.
            executed_at: Execution instant, ISO-8601 with offset or Z.
            venue_trade_ref: Simulated venue trade reference kept for audit.

        Returns:
            The stored handoff with version, status, settlement_ref (null), settled and unsettled
            quantities plus its derived settlement_cycle_code and standard_settlement_date.
        """
        try:
            ref = _text(execution_ref, "execution_ref")
            order = _text(order_ref, "order_ref")
            approval = _text(approval_ref, "approval_ref")
            sym = _text(symbol, "symbol")
            quote = _text(quote_currency, "quote_currency")
            venue = _text(venue_trade_ref, "venue_trade_ref")
            if asset_class not in ("equity", "currency_pair", "digital_asset"):
                raise DeskError(
                    "invalid_asset_class",
                    "asset_class must be equity, currency_pair or digital_asset.",
                    "asset_class",
                )
            if side not in ("buy", "sell"):
                raise DeskError("invalid_side", "side must be buy or sell.", "side")
            if ref in self.config.executions:
                raise DeskError(
                    "duplicate_execution",
                    f"Execution {ref} is already recorded at version "
                    f"{self.config.executions[ref].version}; use record_execution_correction for a "
                    f"higher version.",
                    "execution_ref",
                )
            quantity = _number(filled_quantity, "filled_quantity", gt=ZERO)
            unit_price = _number(price, "price", gt=ZERO)
            fee = _number(fee_usd, "fee_usd", ge=ZERO)
            trade_day = _parse_date(trade_date, "trade_date")
            executed_dt = _parse_instant(executed_at, "executed_at")
            if executed_dt > self._now_dt():
                raise DeskError(
                    "executed_at_in_future",
                    f"executed_at {executed_at} is later than current_time {self._now_iso()}.",
                    "executed_at",
                )
            ny_day = _ny_date(executed_dt)
            if ny_day != trade_day:
                raise DeskError(
                    "trade_date_mismatch",
                    f"trade_date {trade_date} is not the America/New_York date {ny_day.isoformat()} "
                    f"of executed_at {executed_at}.",
                    "trade_date",
                )
            now_iso = self._now_iso()
            handoff = ExecutionHandoff(
                execution_ref=ref,
                order_ref=order,
                approval_ref=approval,
                symbol=sym,
                quote_currency=quote,
                asset_class=asset_class,
                side=side,
                filled_quantity=float(quantity),
                price=float(unit_price),
                fee_usd=float(fee),
                trade_date=trade_day.isoformat(),
                executed_at=_iso_z(executed_dt),
                venue_trade_ref=venue,
                status="active",
                version=1,
                prior_versions=[],
                void_reason=None,
                settlement_ref=None,
                recorded_at=now_iso,
                updated_at=now_iso,
            )
            self.config.executions[ref] = handoff
            self._record_event("execution_handoff", ref, "handoff_recorded", None, 1)
            return self._execution_payload(handoff)
        except DeskError as exc:
            return self._refuse(exc)

    @tool
    def record_execution_correction(
        self,
        execution_ref: str,
        version: int,
        filled_quantity: float,
        price: float,
        fee_usd: float,
        trade_date: str,
        executed_at: str,
        venue_trade_ref: Optional[str] = None,
    ) -> dict:
        """Mirrors TradingDesk's correction of an execution under the same execution_ref.

        Writes a strictly higher version with the corrected quantity, price, fee, trade date and
        instant, pushing the prior values onto prior_versions, and re-derives the standard settlement
        date. A live settlement built on the prior values is flagged execution_corrected with an
        upstream_flagged event; its stored amounts stay untouched until correct_settlement runs.
        Refuses a version that is not strictly greater, a voided handoff, and a filled quantity below
        an already settled quantity.

        Args:
            execution_ref: Handoff identity previously recorded.
            version: TradingDesk's new version, strictly greater than the stored version.
            filled_quantity: Corrected filled quantity, greater than 0.
            price: Corrected price per unit, greater than 0.
            fee_usd: Corrected fee in USD, 0 or more.
            trade_date: Corrected trade date YYYY-MM-DD in America/New_York.
            executed_at: Corrected execution instant, ISO-8601, not later than current_time.
            venue_trade_ref: Corrected venue trade reference; omit to keep the stored one.

        Returns:
            The updated handoff with version, prior_versions, derived cycle and standard settlement
            date, plus settlement_ref and settlement_upstream_standing for any affected settlement.
        """
        try:
            ref = _text(execution_ref, "execution_ref")
            handoff = self.config.executions.get(ref)
            if handoff is None:
                raise DeskError(
                    "unknown_execution",
                    f"No execution handoff exists for reference {ref}; record it with "
                    f"record_execution_handoff first.",
                    "execution_ref",
                )
            if handoff.status == "voided":
                raise DeskError(
                    "already_voided",
                    f"Execution {ref} is voided and cannot be corrected; TradingDesk's replacement "
                    f"facts arrive as a new execution_ref.",
                    "execution_ref",
                )
            new_version = _int_arg(version, "version")
            if new_version <= handoff.version:
                raise DeskError(
                    "version_not_increasing",
                    f"version {new_version} is not greater than the stored version {handoff.version}.",
                    "version",
                )
            quantity = _number(filled_quantity, "filled_quantity", gt=ZERO)
            unit_price = _number(price, "price", gt=ZERO)
            fee = _number(fee_usd, "fee_usd", ge=ZERO)
            trade_day = _parse_date(trade_date, "trade_date")
            executed_dt = _parse_instant(executed_at, "executed_at")
            if executed_dt > self._now_dt():
                raise DeskError(
                    "executed_at_in_future",
                    f"executed_at {executed_at} is later than current_time {self._now_iso()}.",
                    "executed_at",
                )
            ny_day = _ny_date(executed_dt)
            if ny_day != trade_day:
                raise DeskError(
                    "trade_date_mismatch",
                    f"trade_date {trade_date} is not the America/New_York date {ny_day.isoformat()} "
                    f"of executed_at {executed_at}.",
                    "trade_date",
                )
            live = self._live_settlement_for_execution(ref)
            settled = _dec(live.settled_quantity) if live is not None else ZERO
            if quantity < settled:
                raise DeskError(
                    "quantity_below_settled",
                    f"filled_quantity {quantity} is below the already settled quantity {settled} on "
                    f"settlement {live.settlement_ref if live is not None else None}.",
                    "filled_quantity",
                )
            if venue_trade_ref is not None:
                venue = _text(venue_trade_ref, "venue_trade_ref")
            else:
                venue = handoff.venue_trade_ref
            now_iso = self._now_iso()
            prior = PriorExecutionVersion(
                version=handoff.version,
                filled_quantity=handoff.filled_quantity,
                price=handoff.price,
                fee_usd=handoff.fee_usd,
                executed_at=handoff.executed_at,
                trade_date=handoff.trade_date,
                superseded_at=now_iso,
            )
            handoff.prior_versions = list(handoff.prior_versions) + [prior]
            handoff.filled_quantity = float(quantity)
            handoff.price = float(unit_price)
            handoff.fee_usd = float(fee)
            handoff.executed_at = _iso_z(executed_dt)
            handoff.trade_date = trade_day.isoformat()
            handoff.venue_trade_ref = venue
            handoff.version = new_version
            handoff.updated_at = now_iso
            self._record_event(
                "execution_handoff",
                ref,
                "handoff_corrected",
                f"TradingDesk version {new_version} restated the execution facts",
                new_version,
            )
            if live is not None:
                live.upstream_standing = "execution_corrected"
                self._record_event(
                    "settlement",
                    live.settlement_ref,
                    "upstream_flagged",
                    f"Execution {ref} was corrected to version {new_version}",
                    live.version,
                )
            payload = self._execution_payload(handoff)
            payload["settlement_ref"] = live.settlement_ref if live is not None else None
            payload["settlement_upstream_standing"] = (
                live.upstream_standing if live is not None else None
            )
            return payload
        except DeskError as exc:
            return self._refuse(exc)

    @tool
    def record_execution_void(self, execution_ref: str, void_reason: str) -> dict:
        """Mirrors TradingDesk voiding an execution so the clerk stops treating it as settleable.

        Writes status voided with the supplied reason and appends a handoff_voided event. A live
        settlement on the execution is flagged execution_voided with an upstream_flagged event; the
        settlement must then be retired with void_settlement. Refuses an unknown or already voided
        handoff.

        Args:
            execution_ref: Handoff identity previously recorded.
            void_reason: TradingDesk's void reason, e.g. erroneous_execution, busted_trade or
                duplicate_execution.

        Returns:
            The voided handoff summary with version, void_reason, settlement_ref,
            settlement_status, settlement_upstream_standing and unsettled_quantity.
        """
        try:
            ref = _text(execution_ref, "execution_ref")
            reason = _text(void_reason, "void_reason")
            handoff = self.config.executions.get(ref)
            if handoff is None:
                raise DeskError(
                    "unknown_execution",
                    f"No execution handoff exists for reference {ref}.",
                    "execution_ref",
                )
            if handoff.status == "voided":
                raise DeskError(
                    "already_voided", f"Execution {ref} is already voided.", "execution_ref"
                )
            now_iso = self._now_iso()
            handoff.status = "voided"
            handoff.void_reason = reason
            handoff.updated_at = now_iso
            self._record_event(
                "execution_handoff", ref, "handoff_voided", reason, handoff.version
            )
            live = self._live_settlement_for_execution(ref)
            if live is not None:
                live.upstream_standing = "execution_voided"
                self._record_event(
                    "settlement",
                    live.settlement_ref,
                    "upstream_flagged",
                    f"Execution {ref} was voided: {reason}",
                    live.version,
                )
            payload = self._execution_payload(handoff)
            return {
                "execution_ref": ref,
                "version": handoff.version,
                "status": handoff.status,
                "void_reason": handoff.void_reason,
                "settlement_ref": live.settlement_ref if live is not None else None,
                "settlement_status": live.status if live is not None else None,
                "settlement_upstream_standing": live.upstream_standing if live is not None else None,
                "unsettled_quantity": payload["unsettled_quantity"],
                "updated_at": handoff.updated_at,
            }
        except DeskError as exc:
            return self._refuse(exc)

    @tool
    def record_fund_transaction(
        self,
        fund_transaction_ref: str,
        kind: Literal["subscription", "redemption"],
        fund_symbol: str,
        quote_currency: str,
        units: float,
        nav_per_unit: float,
        nav_date: str,
        order_received_at: str,
        trade_date: str,
        fee_usd: float,
        approval_ref: Optional[str] = None,
    ) -> dict:
        """Records FundDesk's subscription or redemption with its dated published NAV.

        Writes a fund transaction handoff with nav_status published and appends a handoff_recorded
        event. Refuses a duplicate reference, a non-USD quote currency, a non-positive unit count or
        NAV, a nav_date later than trade_date, an order_received_at later than the current instant, a
        trade_date that is not the America/New_York date of order_received_at, and a redemption fee
        above gross proceeds. No market order or execution is involved.

        Args:
            fund_transaction_ref: FundDesk fund transaction reference, e.g. FND-2026-0044.
            kind: subscription or redemption; fixes the cash direction.
            fund_symbol: Balanced fund symbol from FundDesk, e.g. TICBAL.
            quote_currency: Must be USD; this desk settles no other cash currency.
            units: Fund units subscribed or redeemed, greater than 0.
            nav_per_unit: Published dated NAV per unit in USD, greater than 0.
            nav_date: Valuation date YYYY-MM-DD of that NAV; not later than trade_date.
            order_received_at: Instant FundDesk received the order, ISO-8601.
            trade_date: Fund order trade date YYYY-MM-DD in America/New_York.
            fee_usd: Fund fee in USD, 0 or more; for a redemption no more than gross proceeds.
            approval_ref: Optional PortfolioBook approved instruction reference for the fund decision.

        Returns:
            The stored transaction with nav_status, settlement_ref (null), settled_units, its derived
            settlement_cycle_code, standard_settlement_date and cash_direction.
        """
        try:
            ref = _text(fund_transaction_ref, "fund_transaction_ref")
            symbol = _text(fund_symbol, "fund_symbol")
            currency = _text(quote_currency, "quote_currency")
            if kind not in ("subscription", "redemption"):
                raise DeskError(
                    "invalid_kind", "kind must be subscription or redemption.", "kind"
                )
            if currency != SETTLEMENT_CURRENCY:
                raise DeskError(
                    "invalid_currency",
                    f"quote_currency {currency} is not supported; fund cash settles in USD only.",
                    "quote_currency",
                )
            if ref in self.config.fund_transactions:
                raise DeskError(
                    "duplicate_fund_transaction",
                    f"Fund transaction {ref} is already recorded; use record_fund_nav_update for a "
                    f"NAV restatement or withdrawal.",
                    "fund_transaction_ref",
                )
            unit_count = _number(units, "units", gt=ZERO)
            nav = _number(nav_per_unit, "nav_per_unit", gt=ZERO)
            fee = _number(fee_usd, "fee_usd", ge=ZERO)
            nav_day = _parse_date(nav_date, "nav_date")
            trade_day = _parse_date(trade_date, "trade_date")
            received_dt = _parse_instant(order_received_at, "order_received_at")
            if nav_day > trade_day:
                raise DeskError(
                    "nav_date_after_trade_date",
                    f"nav_date {nav_day.isoformat()} is later than trade_date {trade_day.isoformat()}.",
                    "nav_date",
                )
            if received_dt > self._now_dt():
                raise DeskError(
                    "order_received_at_in_future",
                    f"order_received_at {order_received_at} is later than current_time "
                    f"{self._now_iso()}.",
                    "order_received_at",
                )
            ny_day = _ny_date(received_dt)
            if ny_day != trade_day:
                raise DeskError(
                    "trade_date_mismatch",
                    f"trade_date {trade_date} is not the America/New_York date "
                    f"{ny_day.isoformat()} of order_received_at {order_received_at}.",
                    "trade_date",
                )
            gross = _gross_cash(unit_count, nav)
            if kind == "redemption" and fee > gross:
                raise DeskError(
                    "fee_exceeds_gross",
                    f"fee_usd {fee} exceeds the gross proceeds {gross} of the redemption.",
                    "fee_usd",
                )
            approval = _opt_text(approval_ref, "approval_ref")
            now_iso = self._now_iso()
            handoff = FundTransactionHandoff(
                fund_transaction_ref=ref,
                kind=kind,
                fund_symbol=symbol,
                quote_currency="USD",
                approval_ref=approval,
                units=float(unit_count),
                nav_per_unit=float(nav),
                nav_date=nav_day.isoformat(),
                nav_status="published",
                nav_history=[],
                order_received_at=_iso_z(received_dt),
                trade_date=trade_day.isoformat(),
                fee_usd=float(fee),
                settlement_ref=None,
                recorded_at=now_iso,
                updated_at=now_iso,
            )
            self.config.fund_transactions[ref] = handoff
            self._record_event("fund_transaction_handoff", ref, "handoff_recorded", None, 1)
            return self._fund_payload(handoff)
        except DeskError as exc:
            return self._refuse(exc)

    @tool
    def record_fund_nav_update(
        self,
        fund_transaction_ref: str,
        nav_status: Literal["published", "restated", "withdrawn"],
        nav_per_unit: Optional[float] = None,
        nav_date: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Mirrors FundDesk restating or withdrawing the NAV of a recorded fund transaction.

        Replaces nav_per_unit and nav_date, sets nav_status, pushes the previous NAV onto nav_history
        and appends a nav_restated, nav_withdrawn or handoff_corrected event. A live settlement on the
        transaction is flagged nav_restated or nav_withdrawn with an upstream_flagged event and its
        stored amounts stay untouched until correct_settlement or void_settlement runs. Refuses an
        unknown transaction, a nav_date later than trade_date, a restatement or restoration without a
        NAV value and date, and a withdrawal without a note.

        Args:
            fund_transaction_ref: Handoff identity previously recorded.
            nav_status: restated, withdrawn, or published to restore a withdrawn transaction.
            nav_per_unit: Replacement NAV per unit in USD; required unless nav_status is withdrawn.
            nav_date: Valuation date YYYY-MM-DD of the replacement NAV; required unless withdrawn
                and never later than trade_date.
            note: FundDesk's stated reason; required when nav_status is withdrawn.

        Returns:
            The updated transaction with nav_status, nav_history, settlement_ref and
            settlement_upstream_standing for any affected settlement.
        """
        try:
            ref = _text(fund_transaction_ref, "fund_transaction_ref")
            handoff = self.config.fund_transactions.get(ref)
            if handoff is None:
                raise DeskError(
                    "unknown_fund_transaction",
                    f"No fund transaction handoff exists for reference {ref}; record it with "
                    f"record_fund_transaction first.",
                    "fund_transaction_ref",
                )
            if nav_status not in ("published", "restated", "withdrawn"):
                raise DeskError(
                    "invalid_nav_status",
                    "nav_status must be published, restated or withdrawn.",
                    "nav_status",
                )
            note_text = _opt_text(note, "note")
            trade_day = _parse_date(handoff.trade_date, "trade_date")
            if nav_status == "withdrawn":
                if note_text is None or note_text.strip() == "":
                    raise DeskError(
                        "note_required",
                        "note is required when nav_status is withdrawn; state FundDesk's reason.",
                        "note",
                    )
                if nav_per_unit is not None:
                    _number(nav_per_unit, "nav_per_unit", gt=ZERO)
                if nav_date is not None:
                    _parse_date(nav_date, "nav_date")
                new_nav = _dec(handoff.nav_per_unit)
                new_nav_date = handoff.nav_date
            else:
                if nav_per_unit is None or nav_date is None:
                    raise DeskError(
                        "nav_not_published",
                        "nav_per_unit and nav_date are required: a fund settlement must name a "
                        "published dated NAV.",
                        "nav_per_unit" if nav_per_unit is None else "nav_date",
                    )
                new_nav = _number(nav_per_unit, "nav_per_unit", gt=ZERO)
                nav_day = _parse_date(nav_date, "nav_date")
                if nav_day > trade_day:
                    raise DeskError(
                        "nav_date_after_trade_date",
                        f"nav_date {nav_day.isoformat()} is later than trade_date "
                        f"{trade_day.isoformat()}.",
                        "nav_date",
                    )
                new_nav_date = nav_day.isoformat()
            now_iso = self._now_iso()
            previous = NavHistoryEntry(
                nav_per_unit=handoff.nav_per_unit,
                nav_status=handoff.nav_status,
                note=None,
                received_at=handoff.updated_at,
            )
            handoff.nav_history = list(handoff.nav_history) + [previous]
            handoff.nav_per_unit = float(new_nav)
            handoff.nav_date = new_nav_date
            handoff.nav_status = nav_status
            handoff.updated_at = now_iso
            if nav_status == "withdrawn":
                event_code = "nav_withdrawn"
                standing = "nav_withdrawn"
            elif nav_status == "restated":
                event_code = "nav_restated"
                standing = "nav_restated"
            else:
                event_code = "handoff_corrected"
                standing = None
            self._record_event("fund_transaction_handoff", ref, event_code, note_text, 1)
            live = self._live_settlement_for_fund(ref)
            if live is not None and standing is not None:
                live.upstream_standing = standing
                self._record_event(
                    "settlement",
                    live.settlement_ref,
                    "upstream_flagged",
                    f"Fund transaction {ref} NAV is now {nav_status}",
                    live.version,
                )
            payload = self._fund_payload(handoff)
            payload["settlement_ref"] = live.settlement_ref if live is not None else None
            payload["settlement_upstream_standing"] = (
                live.upstream_standing if live is not None else None
            )
            return payload
        except DeskError as exc:
            return self._refuse(exc)

    # ---------------------------------------------------------------- pre-flight
    @tool
    def preview_settlement(
        self,
        execution_ref: Optional[str] = None,
        fund_transaction_ref: Optional[str] = None,
        settlement_date: Optional[str] = None,
    ) -> dict:
        """Dry run for one execution or fund transaction: cycle, dates, cash and blockers.

        Read-only. Accepts exactly one of execution_ref or fund_transaction_ref plus an optional
        proposed settlement_date, and derives the cycle code, standard settlement date, settled
        quantity, gross cash, fee, direction, net cash effect and the status a record would take.
        Nothing is written.

        Args:
            execution_ref: Execution handoff to preview; mutually exclusive with
                fund_transaction_ref.
            fund_transaction_ref: Fund transaction handoff to preview; mutually exclusive with
                execution_ref.
            settlement_date: Optional proposed settlement date YYYY-MM-DD to validate; it must be a
                US business day on or after the standard date. Omit to see the standard date only.

        Returns:
            A dict with subject_ref, kind, symbol, trade_date, settlement_cycle_code,
            standard_settlement_date, proposed and accepted settlement_date, would_be_status,
            settled_quantity, price or NAV, gross_cash_usd, fee_usd, cash_direction,
            net_cash_effect_usd and a blockers list.
        """
        try:
            if (execution_ref is None) == (fund_transaction_ref is None):
                raise DeskError(
                    "invalid_subject",
                    "Provide exactly one of execution_ref or fund_transaction_ref.",
                    "fund_transaction_ref" if execution_ref is not None else "execution_ref",
                )
            today = self._today()
            proposed = (
                None if settlement_date is None else _parse_date(settlement_date, "settlement_date")
            )
            blockers: List[str] = []
            if execution_ref is not None:
                ref = _text(execution_ref, "execution_ref")
                handoff = self.config.executions.get(ref)
                if handoff is None:
                    raise DeskError(
                        "unknown_execution",
                        f"No execution handoff exists for reference {ref}.",
                        "execution_ref",
                    )
                cycle, standard = self._standard_date(
                    handoff.trade_date, handoff.asset_class, handoff.symbol
                )
                trade_day = _parse_date(handoff.trade_date, "trade_date")
                blockers.extend(self._execution_blockers(handoff))
                direction = "debit" if handoff.side == "buy" else "credit"
                quantity = _dec(handoff.filled_quantity)
                price_value = _dec(handoff.price)
                gross = _gross_cash(quantity, price_value)
                fee = _dec(handoff.fee_usd)
                subject = {
                    "subject_type": "execution",
                    "subject_ref": ref,
                    "kind": "market_execution",
                    "symbol": handoff.symbol,
                    "quote_currency": handoff.quote_currency,
                    "asset_class": handoff.asset_class,
                    "price_per_unit": float(price_value),
                    "nav_per_unit": None,
                    "nav_date": None,
                }
            else:
                ref = _text(fund_transaction_ref, "fund_transaction_ref")
                handoff = self.config.fund_transactions.get(ref)
                if handoff is None:
                    raise DeskError(
                        "unknown_fund_transaction",
                        f"No fund transaction handoff exists for reference {ref}.",
                        "fund_transaction_ref",
                    )
                cycle, standard = self._standard_date(handoff.trade_date, "fund", handoff.fund_symbol)
                trade_day = _parse_date(handoff.trade_date, "trade_date")
                blockers.extend(self._fund_blockers(handoff))
                direction = "debit" if handoff.kind == "subscription" else "credit"
                quantity = _dec(handoff.units)
                gross = _gross_cash(quantity, _dec(handoff.nav_per_unit))
                fee = _dec(handoff.fee_usd)
                subject = {
                    "subject_type": "fund_transaction",
                    "subject_ref": ref,
                    "kind": (
                        "fund_subscription" if handoff.kind == "subscription" else "fund_redemption"
                    ),
                    "symbol": handoff.fund_symbol,
                    "quote_currency": handoff.quote_currency,
                    "asset_class": "fund",
                    "price_per_unit": None,
                    "nav_per_unit": handoff.nav_per_unit,
                    "nav_date": handoff.nav_date,
                }

            if proposed is None:
                accepted = standard
            else:
                accepted = proposed
                if not _is_business_day(proposed):
                    blockers.append("settlement_date_not_a_business_day")
                if proposed < trade_day:
                    blockers.append("settlement_date_before_trade_date")
                if proposed < standard:
                    blockers.append("settlement_date_before_standard_date")
            would_be_status = "settled" if accepted <= today else "pending_settlement"
            return {
                **subject,
                "trade_date": trade_day.isoformat(),
                "settlement_cycle_code": cycle,
                "standard_settlement_date": standard.isoformat(),
                "proposed_settlement_date": None if proposed is None else proposed.isoformat(),
                "settlement_date": accepted.isoformat(),
                "would_be_status": would_be_status,
                "settled_quantity": float(quantity),
                "gross_cash_usd": float(gross),
                "fee_usd": float(fee),
                "cash_amount_usd": float(gross),
                "cash_direction": direction,
                "net_cash_effect_usd": float(_net_effect(gross, fee, direction)),
                "blockers": blockers,
            }
        except DeskError as exc:
            return self._refuse(exc)

    # ----------------------------------------------------------- core lifecycle
    @tool
    def settle_execution(
        self,
        execution_ref: str,
        settled_quantity: float,
        price_per_unit: float,
        fee_usd: float,
        trade_date: str,
        settlement_date: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Records the dated USD settlement for one execution and issues its settlement_ref.

        Writes a settlement record linked to the execution handoff and appends a
        settlement_recorded event. The clerk confirms the venue's facts and cannot overwrite them:
        settled_quantity, price_per_unit, fee_usd and trade_date must equal the handoff values. The
        record is settled when its settlement date is on or before today in America/New_York,
        otherwise pending_settlement. Refuses a voided execution, a second live settlement, a
        settlement date that is not a US business day on or after the standard date, and any
        mismatch.

        Args:
            execution_ref: Execution handoff reference, e.g. EXE-2026-0007.
            settled_quantity: Quantity settled; must equal the handoff filled_quantity.
            price_per_unit: Price per unit; must equal the handoff price.
            fee_usd: USD fee; must equal the handoff fee_usd.
            trade_date: Trade date YYYY-MM-DD; must equal the handoff trade_date.
            settlement_date: Optional confirmed settlement date YYYY-MM-DD; a business day on or
                after the standard date. Defaults to the standard date.
            note: Optional clerk note stored on the settlement_recorded event.

        Returns:
            The complete settlement record with settlement_ref, status, dates, gross cash, fee,
            cash_direction, net_cash_effect_usd and version, ready for PortfolioBook.
        """
        try:
            ref = _text(execution_ref, "execution_ref")
            handoff = self.config.executions.get(ref)
            if handoff is None:
                raise DeskError(
                    "unknown_execution",
                    f"No execution handoff exists for reference {ref}; record it with "
                    f"record_execution_handoff first.",
                    "execution_ref",
                )
            if handoff.status == "voided":
                raise DeskError(
                    "execution_voided",
                    f"Execution {ref} is voided and cannot be settled.",
                    "execution_ref",
                )
            existing = self._live_settlement_for_execution(ref)
            if existing is not None:
                raise DeskError(
                    "duplicate_settlement",
                    f"Execution {ref} already holds live settlement {existing.settlement_ref} with "
                    f"status {existing.status}; void it before settling again.",
                    "execution_ref",
                )
            if _parse_instant(handoff.executed_at, "executed_at") > self._now_dt():
                raise DeskError(
                    "executed_at_in_future",
                    f"executed_at {handoff.executed_at} is later than current_time "
                    f"{self._now_iso()}.",
                    "execution_ref",
                )
            quantity = _number(settled_quantity, "settled_quantity", gt=ZERO)
            price_value = _number(price_per_unit, "price_per_unit", gt=ZERO)
            fee = _number(fee_usd, "fee_usd", ge=ZERO)
            trade_day = _parse_date(trade_date, "trade_date")
            if quantity != _dec(handoff.filled_quantity):
                raise DeskError(
                    "handoff_fact_mismatch",
                    f"settled_quantity {quantity} does not equal the execution filled_quantity "
                    f"{handoff.filled_quantity}.",
                    "settled_quantity",
                )
            if price_value != _dec(handoff.price):
                raise DeskError(
                    "handoff_fact_mismatch",
                    f"price_per_unit {price_value} does not equal the execution price "
                    f"{handoff.price}.",
                    "price_per_unit",
                )
            if fee != _dec(handoff.fee_usd):
                raise DeskError(
                    "handoff_fact_mismatch",
                    f"fee_usd {fee} does not equal the execution fee_usd {handoff.fee_usd}.",
                    "fee_usd",
                )
            if trade_day.isoformat() != handoff.trade_date:
                raise DeskError(
                    "handoff_fact_mismatch",
                    f"trade_date {trade_day.isoformat()} does not equal the execution trade_date "
                    f"{handoff.trade_date}.",
                    "trade_date",
                )
            cycle, standard = self._standard_date(
                handoff.trade_date, handoff.asset_class, handoff.symbol
            )
            if settlement_date is None:
                confirmed = standard
            else:
                confirmed = _parse_date(settlement_date, "settlement_date")
                if not _is_business_day(confirmed):
                    raise DeskError(
                        "settlement_date_not_business_day",
                        f"settlement_date {confirmed.isoformat()} is not a US business day; pick a "
                        f"business day on or after {standard.isoformat()}.",
                        "settlement_date",
                    )
                if confirmed < trade_day:
                    raise DeskError(
                        "settlement_date_before_trade_date",
                        f"settlement_date {confirmed.isoformat()} is earlier than trade_date "
                        f"{trade_day.isoformat()}.",
                        "settlement_date",
                    )
                if confirmed < standard:
                    raise DeskError(
                        "settlement_date_before_standard_date",
                        f"settlement_date {confirmed.isoformat()} is earlier than the {cycle} "
                        f"standard date {standard.isoformat()}; a later business day is allowed.",
                        "settlement_date",
                    )
            gross = _gross_cash(quantity, price_value)
            direction = "debit" if handoff.side == "buy" else "credit"
            net = _net_effect(gross, fee, direction)
            status = "settled" if confirmed <= self._today() else "pending_settlement"
            now_iso = self._now_iso()
            seq, new_ref = self._peek_settlement_ref()
            record = SettlementRecord(
                settlement_ref=new_ref,
                kind="market_execution",
                status=status,
                symbol=handoff.symbol,
                quote_currency=handoff.quote_currency,
                asset_class=handoff.asset_class,
                execution_ref=handoff.execution_ref,
                order_ref=handoff.order_ref,
                approval_ref=handoff.approval_ref,
                fund_transaction_ref=None,
                side=handoff.side,
                price_per_unit=float(price_value),
                nav_per_unit=None,
                nav_date=None,
                executed_at=handoff.executed_at,
                trade_date=handoff.trade_date,
                settlement_cycle_code=cycle,
                standard_settlement_date=standard.isoformat(),
                settlement_date=confirmed.isoformat(),
                settled_quantity=float(quantity),
                gross_cash_usd=float(gross),
                fee_usd=float(fee),
                cash_amount_usd=float(gross),
                cash_direction=direction,
                net_cash_effect_usd=float(net),
                version=1,
                prior_versions=[],
                correction_reason=None,
                void_reason=None,
                upstream_standing="standing",
                recorded_at=now_iso,
                recorded_by=RECORDED_BY,
                settled_at=now_iso if status == "settled" else None,
            )
            self.config.settlements[new_ref] = record
            self.config.settlement_seq = seq
            handoff.settlement_ref = new_ref
            handoff.updated_at = now_iso
            self._record_event(
                "settlement", new_ref, "settlement_recorded", _opt_text(note, "note"), 1
            )
            return self._settlement_payload(record)
        except DeskError as exc:
            return self._refuse(exc)

    @tool
    def settle_fund_transaction(
        self,
        fund_transaction_ref: str,
        settled_units: float,
        nav_per_unit: float,
        nav_date: str,
        fee_usd: float,
        trade_date: str,
        settlement_date: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Records the dated USD settlement of a FundDesk subscription or redemption at its NAV.

        Writes a settlement record linked to the fund transaction handoff and appends a
        settlement_recorded event; no market order or execution is involved. settled_units, the NAV,
        its valuation date, the fee and the trade date must equal the handoff values, and the cash
        direction comes from the kind (subscription debit, redemption credit). The record is settled
        when its settlement date is on or before today in America/New_York, otherwise
        pending_settlement. Refuses an unpublished or withdrawn NAV, a second live settlement, a
        redemption fee above gross proceeds, and a settlement date that is not a business day on or
        after the standard date.

        Args:
            fund_transaction_ref: Fund transaction handoff reference, e.g. FND-2026-0044.
            settled_units: Fund units settled; must equal the handoff units.
            nav_per_unit: NAV per unit used; must equal the published NAV on the handoff.
            nav_date: Valuation date YYYY-MM-DD of that NAV; must equal the handoff nav_date.
            fee_usd: USD fee; must equal the handoff fee_usd.
            trade_date: Fund trade date YYYY-MM-DD; must equal the handoff trade_date.
            settlement_date: Optional confirmed settlement date YYYY-MM-DD; a business day on or
                after the standard date. Defaults to the standard date.
            note: Optional clerk note stored on the settlement_recorded event.

        Returns:
            The complete settlement record with settlement_ref, status, dates, gross cash, fee,
            cash_direction, net_cash_effect_usd and version, ready for PortfolioBook.
        """
        try:
            ref = _text(fund_transaction_ref, "fund_transaction_ref")
            handoff = self.config.fund_transactions.get(ref)
            if handoff is None:
                raise DeskError(
                    "unknown_fund_transaction",
                    f"No fund transaction handoff exists for reference {ref}; record it with "
                    f"record_fund_transaction first.",
                    "fund_transaction_ref",
                )
            if handoff.nav_status == "withdrawn":
                raise DeskError(
                    "nav_withdrawn",
                    f"Fund transaction {ref} has no published NAV; it stays in the queue until "
                    f"FundDesk publishes a NAV.",
                    "fund_transaction_ref",
                )
            existing = self._live_settlement_for_fund(ref)
            if existing is not None:
                raise DeskError(
                    "duplicate_settlement",
                    f"Fund transaction {ref} already holds live settlement "
                    f"{existing.settlement_ref} with status {existing.status}; void it before "
                    f"settling again.",
                    "fund_transaction_ref",
                )
            if _parse_instant(handoff.order_received_at, "order_received_at") > self._now_dt():
                raise DeskError(
                    "order_received_at_in_future",
                    f"order_received_at {handoff.order_received_at} is later than current_time "
                    f"{self._now_iso()}.",
                    "fund_transaction_ref",
                )
            units = _number(settled_units, "settled_units", gt=ZERO)
            nav = _number(nav_per_unit, "nav_per_unit", gt=ZERO)
            fee = _number(fee_usd, "fee_usd", ge=ZERO)
            nav_day = _parse_date(nav_date, "nav_date")
            trade_day = _parse_date(trade_date, "trade_date")
            if units != _dec(handoff.units):
                raise DeskError(
                    "handoff_fact_mismatch",
                    f"settled_units {units} does not equal the fund transaction units "
                    f"{handoff.units}.",
                    "settled_units",
                )
            if nav != _dec(handoff.nav_per_unit) or nav_day.isoformat() != handoff.nav_date:
                raise DeskError(
                    "nav_mismatch",
                    f"nav_per_unit {nav} dated {nav_day.isoformat()} does not equal the published "
                    f"NAV {handoff.nav_per_unit} dated {handoff.nav_date}.",
                    "nav_per_unit",
                )
            if fee != _dec(handoff.fee_usd):
                raise DeskError(
                    "handoff_fact_mismatch",
                    f"fee_usd {fee} does not equal the fund transaction fee_usd {handoff.fee_usd}.",
                    "fee_usd",
                )
            if trade_day.isoformat() != handoff.trade_date:
                raise DeskError(
                    "handoff_fact_mismatch",
                    f"trade_date {trade_day.isoformat()} does not equal the fund transaction "
                    f"trade_date {handoff.trade_date}.",
                    "trade_date",
                )
            gross = _gross_cash(units, nav)
            direction = "debit" if handoff.kind == "subscription" else "credit"
            if direction == "credit" and fee > gross:
                raise DeskError(
                    "fee_exceeds_gross",
                    f"fee_usd {fee} exceeds the gross proceeds {gross} of the redemption.",
                    "fee_usd",
                )
            cycle, standard = self._standard_date(handoff.trade_date, "fund", handoff.fund_symbol)
            if settlement_date is None:
                confirmed = standard
            else:
                confirmed = _parse_date(settlement_date, "settlement_date")
                if not _is_business_day(confirmed):
                    raise DeskError(
                        "settlement_date_not_business_day",
                        f"settlement_date {confirmed.isoformat()} is not a US business day; pick a "
                        f"business day on or after {standard.isoformat()}.",
                        "settlement_date",
                    )
                if confirmed < trade_day:
                    raise DeskError(
                        "settlement_date_before_trade_date",
                        f"settlement_date {confirmed.isoformat()} is earlier than trade_date "
                        f"{trade_day.isoformat()}.",
                        "settlement_date",
                    )
                if confirmed < standard:
                    raise DeskError(
                        "settlement_date_before_standard_date",
                        f"settlement_date {confirmed.isoformat()} is earlier than the {cycle} "
                        f"standard date {standard.isoformat()}; a later business day is allowed.",
                        "settlement_date",
                    )
            net = _net_effect(gross, fee, direction)
            status = "settled" if confirmed <= self._today() else "pending_settlement"
            now_iso = self._now_iso()
            seq, new_ref = self._peek_settlement_ref()
            record = SettlementRecord(
                settlement_ref=new_ref,
                kind="fund_subscription" if handoff.kind == "subscription" else "fund_redemption",
                status=status,
                symbol=handoff.fund_symbol,
                quote_currency=handoff.quote_currency,
                asset_class="fund",
                execution_ref=None,
                order_ref=None,
                approval_ref=handoff.approval_ref,
                fund_transaction_ref=handoff.fund_transaction_ref,
                side=None,
                price_per_unit=None,
                nav_per_unit=float(nav),
                nav_date=nav_day.isoformat(),
                executed_at=None,
                trade_date=handoff.trade_date,
                settlement_cycle_code=cycle,
                standard_settlement_date=standard.isoformat(),
                settlement_date=confirmed.isoformat(),
                settled_quantity=float(units),
                gross_cash_usd=float(gross),
                fee_usd=float(fee),
                cash_amount_usd=float(gross),
                cash_direction=direction,
                net_cash_effect_usd=float(net),
                version=1,
                prior_versions=[],
                correction_reason=None,
                void_reason=None,
                upstream_standing="standing",
                recorded_at=now_iso,
                recorded_by=RECORDED_BY,
                settled_at=now_iso if status == "settled" else None,
            )
            self.config.settlements[new_ref] = record
            self.config.settlement_seq = seq
            handoff.settlement_ref = new_ref
            handoff.updated_at = now_iso
            self._record_event(
                "settlement", new_ref, "settlement_recorded", _opt_text(note, "note"), 1
            )
            return self._settlement_payload(record)
        except DeskError as exc:
            return self._refuse(exc)

    @tool
    def confirm_settlement(self, settlement_ref: str) -> dict:
        """Moves a pending_settlement record to settled once its settlement date has arrived.

        Writes status settled with settled_at at the current instant and appends a
        settlement_confirmed event, so a Monday trade settling Tuesday completes without rewriting
        the record. Refuses a settlement date still ahead of today in America/New_York, an already
        settled record and a voided record.

        Args:
            settlement_ref: Settlement reference to confirm, e.g. STL-2026-000021.

        Returns:
            The updated record with status, settlement_date, settled_quantity, cash_amount_usd,
            fee_usd, cash_direction, net_cash_effect_usd, version and settled_at.
        """
        try:
            ref = _text(settlement_ref, "settlement_ref")
            record = self.config.settlements.get(ref)
            if record is None:
                raise DeskError(
                    "unknown_settlement",
                    f"No settlement exists for reference {ref}.",
                    "settlement_ref",
                )
            if record.status == "voided":
                raise DeskError(
                    "settlement_voided",
                    f"Settlement {ref} is voided and cannot be confirmed.",
                    "settlement_ref",
                )
            if record.status == "settled":
                raise DeskError(
                    "already_settled",
                    f"Settlement {ref} is already settled as of {record.settled_at}.",
                    "settlement_ref",
                )
            if record.upstream_standing in ("execution_voided", "nav_withdrawn"):
                raise DeskError(
                    "not_confirmable",
                    f"Settlement {ref} is flagged {record.upstream_standing}; void it with "
                    f"void_settlement instead of confirming it.",
                    "settlement_ref",
                )
            today = self._today()
            if _parse_date(record.settlement_date, "settlement_date") > today:
                raise DeskError(
                    "settlement_date_not_reached",
                    f"settlement_date {record.settlement_date} has not arrived; today in "
                    f"America/New_York is {today.isoformat()}.",
                    "settlement_ref",
                )
            now_iso = self._now_iso()
            record.status = "settled"
            record.settled_at = now_iso
            self._record_event(
                "settlement", ref, "settlement_confirmed", None, record.version
            )
            return {
                "settlement_ref": record.settlement_ref,
                "kind": record.kind,
                "status": record.status,
                "symbol": record.symbol,
                "settlement_date": record.settlement_date,
                "settled_quantity": record.settled_quantity,
                "cash_amount_usd": record.cash_amount_usd,
                "fee_usd": record.fee_usd,
                "cash_direction": record.cash_direction,
                "net_cash_effect_usd": record.net_cash_effect_usd,
                "version": record.version,
                "upstream_standing": record.upstream_standing,
                "settled_at": record.settled_at,
            }
        except DeskError as exc:
            return self._refuse(exc)

    @tool
    def correct_settlement(
        self,
        settlement_ref: str,
        correction_reason: Literal["wrong_settlement_date", "execution_corrected", "nav_restated"],
        settlement_date: str,
        settled_quantity: float,
        fee_usd: float,
        trade_date: str,
        price_per_unit: Optional[float] = None,
        nav_per_unit: Optional[float] = None,
        nav_date: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Supersedes a settlement version while keeping the same settlement_ref resolvable.

        Writes a new version with corrected dates, quantity, price or NAV, pushes the prior version
        onto prior_versions, recomputes gross cash, net cash effect and status from the corrected
        inputs and current_time, resets upstream_standing to standing and appends a
        settlement_corrected event. The supplied quantity, price or NAV, fee and trade date must
        agree with the current handoff, so the caller cannot override the venue's facts. Refuses a
        voided record, a record flagged execution_voided or nav_withdrawn, a reason that does not
        match the flag, and a settlement date that is not a business day on or after the standard
        date.

        Args:
            settlement_ref: Settlement reference to supersede, e.g. STL-2026-000021.
            correction_reason: wrong_settlement_date, execution_corrected or nav_restated; must
                match the record's current upstream flag.
            settlement_date: Corrected settlement date YYYY-MM-DD; a business day on or after the
                derived standard date.
            settled_quantity: Corrected settled quantity or fund units; must agree with the current
                handoff.
            fee_usd: Corrected USD fee; must agree with the current handoff.
            trade_date: Corrected trade date YYYY-MM-DD; must agree with the current handoff.
            price_per_unit: Corrected execution price; required for a market settlement.
            nav_per_unit: Corrected NAV per unit; required for a fund settlement.
            nav_date: Corrected NAV valuation date YYYY-MM-DD; required for a fund settlement.
            note: Optional clerk note stored on the settlement_corrected event.

        Returns:
            The corrected record with version, prior_versions, correction_reason, recomputed gross
            and net amounts, status and upstream_standing.
        """
        try:
            ref = _text(settlement_ref, "settlement_ref")
            record = self.config.settlements.get(ref)
            if record is None:
                raise DeskError(
                    "unknown_settlement",
                    f"No settlement exists for reference {ref}.",
                    "settlement_ref",
                )
            if record.status == "voided":
                raise DeskError(
                    "settlement_voided",
                    f"Settlement {ref} is voided and cannot be corrected.",
                    "settlement_ref",
                )
            if record.upstream_standing in ("execution_voided", "nav_withdrawn"):
                raise DeskError(
                    "not_correctable",
                    f"Settlement {ref} is flagged {record.upstream_standing} and must be voided "
                    f"rather than corrected.",
                    "settlement_ref",
                )
            if correction_reason not in CORRECTION_REASONS:
                raise DeskError(
                    "invalid_correction_reason",
                    "correction_reason must be wrong_settlement_date, execution_corrected or "
                    "nav_restated.",
                    "correction_reason",
                )
            expected_reason = {
                "execution_corrected": "execution_corrected",
                "nav_restated": "nav_restated",
                "standing": "wrong_settlement_date",
            }[record.upstream_standing]
            if correction_reason != expected_reason:
                raise DeskError(
                    "correction_reason_mismatch",
                    f"correction_reason {correction_reason} does not match the record's upstream "
                    f"standing {record.upstream_standing}; use {expected_reason}.",
                    "correction_reason",
                )
            quantity = _number(settled_quantity, "settled_quantity", gt=ZERO)
            fee = _number(fee_usd, "fee_usd", ge=ZERO)
            trade_day = _parse_date(trade_date, "trade_date")
            confirmed = _parse_date(settlement_date, "settlement_date")
            note_text = _opt_text(note, "note")
            if price_per_unit is not None:
                _number(price_per_unit, "price_per_unit", gt=ZERO)
            if nav_per_unit is not None:
                _number(nav_per_unit, "nav_per_unit", gt=ZERO)
            if nav_date is not None:
                _parse_date(nav_date, "nav_date")
            direction = record.cash_direction

            if record.kind == "market_execution":
                handoff = self.config.executions.get(record.execution_ref or "")
                if handoff is None:
                    raise DeskError(
                        "unknown_execution",
                        f"Settlement {ref} references execution {record.execution_ref} which is not "
                        f"recorded on this desk.",
                        "settlement_ref",
                    )
                if price_per_unit is None:
                    raise DeskError(
                        "missing_price",
                        "price_per_unit is required when correcting a market settlement.",
                        "price_per_unit",
                    )
                price_value = _number(price_per_unit, "price_per_unit", gt=ZERO)
                if quantity != _dec(handoff.filled_quantity):
                    raise DeskError(
                        "handoff_fact_mismatch",
                        f"settled_quantity {quantity} does not equal the current execution "
                        f"filled_quantity {handoff.filled_quantity}.",
                        "settled_quantity",
                    )
                if price_value != _dec(handoff.price):
                    raise DeskError(
                        "handoff_fact_mismatch",
                        f"price_per_unit {price_value} does not equal the current execution price "
                        f"{handoff.price}.",
                        "price_per_unit",
                    )
                if fee != _dec(handoff.fee_usd):
                    raise DeskError(
                        "handoff_fact_mismatch",
                        f"fee_usd {fee} does not equal the current execution fee_usd "
                        f"{handoff.fee_usd}.",
                        "fee_usd",
                    )
                if trade_day.isoformat() != handoff.trade_date:
                    raise DeskError(
                        "handoff_fact_mismatch",
                        f"trade_date {trade_day.isoformat()} does not equal the current execution "
                        f"trade_date {handoff.trade_date}.",
                        "trade_date",
                    )
                cycle, standard = self._standard_date(
                    handoff.trade_date, handoff.asset_class, handoff.symbol
                )
                gross = _gross_cash(quantity, price_value)
                new_price: Optional[float] = float(price_value)
                new_nav: Optional[float] = None
                new_nav_date: Optional[str] = None
            else:
                handoff = self.config.fund_transactions.get(record.fund_transaction_ref or "")
                if handoff is None:
                    raise DeskError(
                        "unknown_fund_transaction",
                        f"Settlement {ref} references fund transaction "
                        f"{record.fund_transaction_ref} which is not recorded on this desk.",
                        "settlement_ref",
                    )
                if handoff.nav_status == "withdrawn":
                    raise DeskError(
                        "nav_withdrawn",
                        f"Fund transaction {handoff.fund_transaction_ref} has no published NAV; "
                        f"settlement {ref} must be voided rather than corrected.",
                        "settlement_ref",
                    )
                if nav_per_unit is None or nav_date is None:
                    raise DeskError(
                        "missing_nav",
                        "nav_per_unit and nav_date are required when correcting a fund settlement.",
                        "nav_per_unit" if nav_per_unit is None else "nav_date",
                    )
                nav_value = _number(nav_per_unit, "nav_per_unit", gt=ZERO)
                nav_day = _parse_date(nav_date, "nav_date")
                if quantity != _dec(handoff.units):
                    raise DeskError(
                        "handoff_fact_mismatch",
                        f"settled_quantity {quantity} does not equal the current fund transaction "
                        f"units {handoff.units}.",
                        "settled_quantity",
                    )
                if nav_value != _dec(handoff.nav_per_unit) or nav_day.isoformat() != handoff.nav_date:
                    raise DeskError(
                        "nav_mismatch",
                        f"nav_per_unit {nav_value} dated {nav_day.isoformat()} does not equal the "
                        f"currently published NAV {handoff.nav_per_unit} dated {handoff.nav_date}.",
                        "nav_per_unit",
                    )
                if fee != _dec(handoff.fee_usd):
                    raise DeskError(
                        "handoff_fact_mismatch",
                        f"fee_usd {fee} does not equal the current fund transaction fee_usd "
                        f"{handoff.fee_usd}.",
                        "fee_usd",
                    )
                if trade_day.isoformat() != handoff.trade_date:
                    raise DeskError(
                        "handoff_fact_mismatch",
                        f"trade_date {trade_day.isoformat()} does not equal the current fund "
                        f"transaction trade_date {handoff.trade_date}.",
                        "trade_date",
                    )
                gross = _gross_cash(quantity, nav_value)
                if direction == "credit" and fee > gross:
                    raise DeskError(
                        "fee_exceeds_gross",
                        f"fee_usd {fee} exceeds the gross proceeds {gross} of the redemption.",
                        "fee_usd",
                    )
                cycle, standard = self._standard_date(
                    handoff.trade_date, "fund", handoff.fund_symbol
                )
                new_price = None
                new_nav = float(nav_value)
                new_nav_date = nav_day.isoformat()

            if not _is_business_day(confirmed):
                raise DeskError(
                    "settlement_date_not_business_day",
                    f"settlement_date {confirmed.isoformat()} is not a US business day; pick a "
                    f"business day on or after {standard.isoformat()}.",
                    "settlement_date",
                )
            if confirmed < trade_day:
                raise DeskError(
                    "settlement_date_before_trade_date",
                    f"settlement_date {confirmed.isoformat()} is earlier than trade_date "
                    f"{trade_day.isoformat()}.",
                    "settlement_date",
                )
            if confirmed < standard:
                raise DeskError(
                    "settlement_date_before_standard_date",
                    f"settlement_date {confirmed.isoformat()} is earlier than the {cycle} standard "
                    f"date {standard.isoformat()}; a later business day is allowed.",
                    "settlement_date",
                )
            net = _net_effect(gross, fee, direction)
            status = "settled" if confirmed <= self._today() else "pending_settlement"
            now_iso = self._now_iso()
            prior = PriorSettlementVersion(
                version=record.version,
                status=record.status,
                trade_date=record.trade_date,
                settlement_date=record.settlement_date,
                settled_quantity=record.settled_quantity,
                price_per_unit=record.price_per_unit,
                nav_per_unit=record.nav_per_unit,
                fee_usd=record.fee_usd,
                cash_amount_usd=record.cash_amount_usd,
                net_cash_effect_usd=record.net_cash_effect_usd,
                upstream_standing=record.upstream_standing,
                correction_reason=record.correction_reason,
                superseded_at=now_iso,
            )
            record.prior_versions = list(record.prior_versions) + [prior]
            record.version = record.version + 1
            record.status = status
            record.trade_date = trade_day.isoformat()
            record.settlement_cycle_code = cycle
            record.standard_settlement_date = standard.isoformat()
            record.settlement_date = confirmed.isoformat()
            record.settled_quantity = float(quantity)
            record.price_per_unit = new_price
            record.nav_per_unit = new_nav
            record.nav_date = new_nav_date
            record.gross_cash_usd = float(gross)
            record.fee_usd = float(fee)
            record.cash_amount_usd = float(gross)
            record.net_cash_effect_usd = float(net)
            record.correction_reason = correction_reason
            record.upstream_standing = "standing"
            record.settled_at = now_iso if status == "settled" else None
            self._record_event(
                "settlement", ref, "settlement_corrected", note_text or correction_reason, record.version
            )
            return self._settlement_payload(record)
        except DeskError as exc:
            return self._refuse(exc)

    @tool
    def void_settlement(
        self,
        settlement_ref: str,
        void_reason: Literal[
            "wrong_execution",
            "wrong_fund_transaction",
            "execution_voided",
            "nav_withdrawn",
            "duplicate_settlement",
        ],
        note: Optional[str] = None,
    ) -> dict:
        """Retires a settlement and releases its source handoff for a correct settlement.

        Writes status voided with the reason, clears the live settlement link on the source execution
        or fund transaction so it can be settled afresh under a new settlement_ref, and appends a
        settlement_voided event. The record and its prior versions stay readable and the reference is
        never reused. A voided settlement can never be confirmed or corrected again. Use this for a
        wrong execution or fund transaction, a duplicate, an execution that was voided, or a
        withdrawn NAV.

        Args:
            settlement_ref: Settlement reference to retire, e.g. STL-2026-000021.
            void_reason: wrong_execution, wrong_fund_transaction, execution_voided, nav_withdrawn or
                duplicate_settlement.
            note: Optional clerk note stored on the settlement_voided event.

        Returns:
            The voided record with void_reason, status, upstream_standing, amounts and dates, plus
            released_handoff showing the source reference, its status, settlement_ref,
            settled_quantity and unsettled_quantity.
        """
        try:
            ref = _text(settlement_ref, "settlement_ref")
            record = self.config.settlements.get(ref)
            if record is None:
                raise DeskError(
                    "unknown_settlement",
                    f"No settlement exists for reference {ref}.",
                    "settlement_ref",
                )
            if record.status == "voided":
                raise DeskError(
                    "already_voided", f"Settlement {ref} is already voided.", "settlement_ref"
                )
            if void_reason not in VOID_REASONS:
                raise DeskError(
                    "invalid_void_reason",
                    "void_reason must be one of the documented void reasons.",
                    "void_reason",
                )
            note_text = _opt_text(note, "note")
            now_iso = self._now_iso()
            record.status = "voided"
            record.void_reason = void_reason
            record.settled_at = None
            self._record_event(
                "settlement", ref, "settlement_voided", note_text or void_reason, record.version
            )
            released: dict = {}
            if record.kind == "market_execution":
                handoff = self.config.executions.get(record.execution_ref or "")
                if handoff is not None:
                    if handoff.settlement_ref == ref:
                        handoff.settlement_ref = None
                    handoff.updated_at = now_iso
                    payload = self._execution_payload(handoff)
                    released = {
                        "subject_type": "execution",
                        "subject_ref": handoff.execution_ref,
                        "status": handoff.status,
                        "settlement_ref": payload["settlement_ref"],
                        "settled_quantity": payload["settled_quantity"],
                        "unsettled_quantity": payload["unsettled_quantity"],
                    }
            else:
                handoff = self.config.fund_transactions.get(record.fund_transaction_ref or "")
                if handoff is not None:
                    if handoff.settlement_ref == ref:
                        handoff.settlement_ref = None
                    handoff.updated_at = now_iso
                    payload = self._fund_payload(handoff)
                    released = {
                        "subject_type": "fund_transaction",
                        "subject_ref": handoff.fund_transaction_ref,
                        "status": handoff.nav_status,
                        "settlement_ref": payload["settlement_ref"],
                        "settled_quantity": payload["settled_units"],
                        "unsettled_quantity": payload["unsettled_units"],
                    }
            result = self._settlement_payload(record)
            result["released_handoff"] = released
            return result
        except DeskError as exc:
            return self._refuse(exc)

    # ------------------------------------------------------------------- reads
    @tool
    def get_settlement(self, settlement_ref: str) -> dict:
        """Full readback of one settlement by reference, including lineage and event trail.

        Read-only. Returns the current version with all dates, quantities, gross and fee amounts,
        cash direction, net cash effect, upstream standing, correction or void reason, the prior
        versions, and the append-only events recorded for this settlement_ref. A voided record stays
        readable with its reason and full history.

        Args:
            settlement_ref: Settlement reference issued by settle_execution or
                settle_fund_transaction, e.g. STL-2026-000021.

        Returns:
            The full settlement record plus cash_amount_interpretation and the events list; use
            settlement_ref, status and cash_amount_usd when handing the reference to PortfolioBook.
        """
        try:
            ref = _text(settlement_ref, "settlement_ref")
            record = self.config.settlements.get(ref)
            if record is None:
                raise DeskError(
                    "unknown_settlement",
                    f"No settlement exists for reference {ref}.",
                    "settlement_ref",
                )
            result = self._settlement_payload(record)
            result["cash_amount_interpretation"] = (
                "gross consideration; fee_usd is stated separately and net_cash_effect_usd is the "
                "net magnitude"
            )
            result["events"] = [
                {
                    "event_ref": event.event_ref,
                    "event_code": event.event_code,
                    "at": event.at,
                    "actor": event.actor,
                    "note": event.note,
                    "version_after": event.version_after,
                }
                for event in self._events_for("settlement", ref)
            ]
            return result
        except DeskError as exc:
            return self._refuse(exc)

    @tool
    def list_settlements(
        self,
        status: Optional[str] = None,
        kind: Optional[str] = None,
        symbol: Optional[str] = None,
        execution_ref: Optional[str] = None,
        order_ref: Optional[str] = None,
        fund_transaction_ref: Optional[str] = None,
        settlement_date_from: Optional[str] = None,
        settlement_date_to: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Reconciliation search across settlements, live or voided.

        Read-only. Filters are conjunctive and the settlement-date window is inclusive on both
        bounds; rows are the current version of each record, newest recorded first, showing status,
        gross amount, fee, direction and upstream standing.

        Args:
            status: Optional pending_settlement, settled or voided.
            kind: Optional market_execution, fund_subscription or fund_redemption.
            symbol: Optional exact instrument or fund symbol.
            execution_ref: Optional source execution reference.
            order_ref: Optional source order reference.
            fund_transaction_ref: Optional source fund transaction reference.
            settlement_date_from: Optional inclusive lower bound YYYY-MM-DD on settlement_date.
            settlement_date_to: Optional inclusive upper bound YYYY-MM-DD on settlement_date.
            limit: Page size 1-100; default 20.
            offset: Rows to skip; default 0.

        Returns:
            A dict with total, limit, offset and settlements, each row carrying settlement_ref,
            status, dates, settled_quantity, cash_amount_usd, fee_usd, cash_direction and
            net_cash_effect_usd.
        """
        try:
            size, start = self._page(limit, offset)
            status_filter = _opt_text(status, "status")
            if status_filter is not None and status_filter not in STATUSES:
                raise DeskError(
                    "invalid_filter",
                    "status must be pending_settlement, settled or voided.",
                    "status",
                )
            kind_filter = _opt_text(kind, "kind")
            if kind_filter is not None and kind_filter not in KINDS:
                raise DeskError(
                    "invalid_filter",
                    "kind must be market_execution, fund_subscription or fund_redemption.",
                    "kind",
                )
            symbol_filter = _opt_text(symbol, "symbol")
            execution_filter = _opt_text(execution_ref, "execution_ref")
            order_filter = _opt_text(order_ref, "order_ref")
            fund_filter = _opt_text(fund_transaction_ref, "fund_transaction_ref")
            if settlement_date_from is None:
                low = None
            else:
                low = _parse_date(settlement_date_from, "settlement_date_from").isoformat()
            if settlement_date_to is None:
                high = None
            else:
                high = _parse_date(settlement_date_to, "settlement_date_to").isoformat()
            if low is not None and high is not None and low > high:
                raise DeskError(
                    "invalid_filter",
                    "settlement_date_from is later than settlement_date_to.",
                    "settlement_date_from",
                )
            rows = [self._settlement_list_row(item) for item in self.config.settlements.values()]
            if status_filter is not None:
                rows = [row for row in rows if row["status"] == status_filter]
            if kind_filter is not None:
                rows = [row for row in rows if row["kind"] == kind_filter]
            if symbol_filter is not None:
                rows = [row for row in rows if row["symbol"] == symbol_filter]
            if execution_filter is not None:
                rows = [row for row in rows if row["execution_ref"] == execution_filter]
            if order_filter is not None:
                rows = [row for row in rows if row["order_ref"] == order_filter]
            if fund_filter is not None:
                rows = [row for row in rows if row["fund_transaction_ref"] == fund_filter]
            if low is not None:
                rows = [row for row in rows if row["settlement_date"] >= low]
            if high is not None:
                rows = [row for row in rows if row["settlement_date"] <= high]
            rows.sort(key=lambda row: (row["recorded_at"], row["settlement_ref"]), reverse=True)
            return {
                "total": len(rows),
                "limit": size,
                "offset": start,
                "settlements": rows[start : start + size],
            }
        except DeskError as exc:
            return self._refuse(exc)

    @tool
    def list_settlement_events(
        self,
        subject_type: Optional[str] = None,
        subject_ref: Optional[str] = None,
        event_code: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Reads the append-only audit trail across settlements and handoffs.

        Read-only. Events are ordered by event_ref ascending. subject_type plus subject_ref scope
        the trail to one settlement, execution handoff or fund transaction handoff, and event_code
        filters by kind of event. Refuses a subject_ref that does not exist.

        Args:
            subject_type: Optional settlement, execution_handoff or fund_transaction_handoff.
            subject_ref: Optional settlement_ref, execution_ref or fund_transaction_ref.
            event_code: Optional handoff_recorded, handoff_corrected, handoff_voided, nav_restated,
                nav_withdrawn, upstream_flagged, settlement_recorded, settlement_confirmed,
                settlement_corrected or settlement_voided.
            limit: Page size 1-100; default 50.
            offset: Rows to skip; default 0.

        Returns:
            A dict with total, limit, offset and events, each row carrying event_ref, subject_type,
            subject_ref, event_code, at, actor, note and version_after.
        """
        try:
            size, start = self._page(limit, offset, default_limit=50)
            type_filter = _opt_text(subject_type, "subject_type")
            if type_filter is not None and type_filter not in (
                "settlement",
                "execution_handoff",
                "fund_transaction_handoff",
            ):
                raise DeskError(
                    "invalid_filter",
                    "subject_type must be settlement, execution_handoff or "
                    "fund_transaction_handoff.",
                    "subject_type",
                )
            ref_filter = _opt_text(subject_ref, "subject_ref")
            code_filter = _opt_text(event_code, "event_code")
            if code_filter is not None and code_filter not in (
                "handoff_recorded",
                "handoff_corrected",
                "handoff_voided",
                "nav_restated",
                "nav_withdrawn",
                "upstream_flagged",
                "settlement_recorded",
                "settlement_confirmed",
                "settlement_corrected",
                "settlement_voided",
            ):
                raise DeskError(
                    "invalid_filter", "event_code is not one of the documented event codes.", "event_code"
                )
            if ref_filter is not None:
                exists = (
                    ref_filter in self.config.settlements
                    or ref_filter in self.config.executions
                    or ref_filter in self.config.fund_transactions
                )
                if not exists:
                    raise DeskError(
                        "unknown_subject",
                        f"No subject exists for reference {ref_filter}.",
                        "subject_ref",
                    )
            events = sorted(self.config.events.values(), key=lambda item: item.event_ref)
            if type_filter is not None:
                events = [item for item in events if item.subject_type == type_filter]
            if ref_filter is not None:
                events = [item for item in events if item.subject_ref == ref_filter]
            if code_filter is not None:
                events = [item for item in events if item.event_code == code_filter]
            rows = [item.model_dump() for item in events]
            return {
                "total": len(rows),
                "limit": size,
                "offset": start,
                "events": rows[start : start + size],
            }
        except DeskError as exc:
            return self._refuse(exc)


DATABASE_SCHEMA = [
    PriorExecutionVersion,
    ExecutionHandoff,
    NavHistoryEntry,
    FundTransactionHandoff,
    PriorSettlementVersion,
    SettlementRecord,
    SettlementEvent,
    SettlementCalendarEntry,
    MainModel,
]

TOOL_CLASS = SettlementDesk

