"""PortfolioBook: portfolio book of record for the Tidewater Investment Club's simulated market desk."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

OPERATOR = "tidewater_portfolio_administrator"
PM = "tidewater_portfolio_manager"
NY = timezone(timedelta(hours=-4))

CURRENCIES = [
    {"code": "USD", "minor_units": 2},
    {"code": "EUR", "minor_units": 2},
    {"code": "GBP", "minor_units": 2},
    {"code": "CAD", "minor_units": 2},
    {"code": "JPY", "minor_units": 0},
]
CURRENCY_CODES = [c["code"] for c in CURRENCIES]

ASSET_CLASSES = ["us_equity", "digital_asset", "currency_pair", "fund_unit"]
SIDES = ["buy", "sell"]
VALIDITY_TYPES = ["day", "gtc"]
INSTRUCTION_STATUSES = [
    "draft", "awaiting_approval", "approved", "refused", "withdrawn", "expired", "discarded",
]
APPROVAL_STATUSES = ["live", "withdrawn", "expired", "superseded", "refused"]
REFUSAL_REASON_CODES = [
    "insufficient_cash",
    "insufficient_settled_position",
    "quantity_exceeds_request",
    "limit_price_outside_request",
    "evidence_not_standing",
    "evidence_interval_mismatch",
    "quote_currency_not_usd",
    "currency_mismatch",
    "not_awaiting_approval",
    "validity_expired",
    "instrument_not_on_watchlist",
    "duplicate_approval",
]
SETTLEMENT_KINDS = ["market_execution", "fund_subscription", "fund_redemption"]
CASH_DIRECTIONS = ["debit", "credit"]
WATCHLIST_REMOVAL_REASONS = [
    "no_longer_followed", "wrong_instrument", "retired_by_marketfeed", "replaced_by_other_entry",
]
SERIES_STATUSES = ["active", "superseded", "retracted"]
CITATION_STANDINGS = ["standing", "withdrawn", "superseded"]

MARKET_DATA_THROUGH = "2026-07-17"
QUARTER_END = "2026-09-30"
OPENING_INSTANT = "2026-07-20T14:00:00+00:00"
CASH_SCALE = Decimal("0.01")
QTY_SCALE = Decimal("0.00000001")
DAY_CUTOFF_LOCAL_HOUR = 16


class ApiError(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        err = {"code": self.code, "message": self.message}
        if self.field is not None:
            err["field"] = self.field
        return {"error": err}


# ---------------------------------------------------------------- helpers


def dec(value: str, field: str) -> Decimal:
    if not isinstance(value, str):
        raise ApiError("invalid_number", f"{field} must be a decimal string.", field)
    try:
        d = Decimal(value.strip())
    except (InvalidOperation, AttributeError):
        raise ApiError("invalid_number", f"{field} must be a decimal string.", field)
    if not d.is_finite():
        raise ApiError("invalid_number", f"{field} must be a finite decimal.", field)
    try:
        d.quantize(QTY_SCALE)
    except (InvalidOperation, ValueError, ArithmeticError):
        raise ApiError(
            "invalid_number",
            f"{field} is outside the supported decimal range; supply an ordinary finite decimal value.",
            field,
        )
    return d


def money(d: Decimal) -> str:
    return format(d.quantize(CASH_SCALE, rounding=ROUND_HALF_UP), "f")


def qty(d: Decimal) -> str:
    return format(d.quantize(QTY_SCALE, rounding=ROUND_HALF_UP), "f")


def parse_instant(value: str, field: str) -> datetime:
    if not isinstance(value, str):
        raise ApiError("invalid_instant", f"{field} must be an ISO-8601 instant with a UTC offset.", field)
    try:
        dt = datetime.fromisoformat(value.strip())
    except ValueError:
        raise ApiError("invalid_instant", f"{field} must be an ISO-8601 instant with a UTC offset.", field)
    if dt.tzinfo is None:
        raise ApiError("invalid_instant", f"{field} must be an ISO-8601 instant with a UTC offset.", field)
    return dt


def parse_date(value: str, field: str) -> date:
    if not isinstance(value, str):
        raise ApiError("invalid_date", f"{field} must be a calendar date in YYYY-MM-DD form.", field)
    text = value.strip()
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        raise ApiError("invalid_date", f"{field} must be a calendar date in YYYY-MM-DD form.", field)
    if parsed.isoformat() != text:
        raise ApiError("invalid_date", f"{field} must be a calendar date in YYYY-MM-DD form.", field)
    return parsed


def iso_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")


def ny_local(dt: datetime) -> str:
    return dt.astimezone(NY).strftime("%Y-%m-%dT%H:%M:%S-04:00")


def ny_date_of(instant: str) -> str:
    return parse_instant(instant, "instant").astimezone(NY).date().isoformat()


# ---------------------------------------------------------------- state models


class ClubCashAccount(BaseModel):
    account_ref: str
    currency: Literal["USD"] = "USD"
    opened_at: str
    opening_cash_usd: str
    opening_date: str


class WatchlistEntry(BaseModel):
    watchlist_entry_ref: str
    symbol: str
    quote_currency: str
    asset_class: Literal["us_equity", "digital_asset", "currency_pair", "fund_unit"]
    instrument_name: str
    status: Literal["active", "removed"]
    added_at: str
    added_by: str = OPERATOR
    removed_at: Optional[str] = None
    removal_reason_code: Optional[
        Literal[
            "no_longer_followed", "wrong_instrument", "retired_by_marketfeed", "replaced_by_other_entry",
        ]
    ] = None


class Position(BaseModel):
    symbol: str
    quote_currency: str
    asset_class: Literal["us_equity", "digital_asset", "currency_pair", "fund_unit"]
    opening_quantity: str
    opening_avg_cost_quote_currency: str
    opening_cost_basis_usd: str
    opened_at: str


class Instruction(BaseModel):
    instruction_ref: str
    side: Literal["buy", "sell"]
    symbol: str
    quote_currency: str
    asset_class: Literal["us_equity", "digital_asset", "currency_pair"]
    quantity: str
    limit_price: str
    limit_currency: str
    validity_type: Literal["day", "gtc"]
    validity_end_date: Optional[str] = None
    rationale_text: str
    series_ref: str
    interval_start: str
    interval_end: str
    series_quote_currency: str
    citation_ref: str
    cited_version: str
    status: Literal[
        "draft", "awaiting_approval", "approved", "refused", "withdrawn", "expired", "discarded",
    ] = "draft"
    refusal_reason_code: Optional[str] = None
    refusal_note: Optional[str] = None
    submitted_at: Optional[str] = None
    decided_at: Optional[str] = None
    approval_ref: Optional[str] = None
    created_at: str
    updated_at: str


class InstructionEvidenceCheck(BaseModel):
    check_ref: str
    instruction_ref: str
    series_ref: str
    series_status_at_check: Literal["active", "superseded", "retracted"]
    interval_start: str
    interval_end: str
    news_citation_ref: str
    citation_standing_at_check: Literal["standing", "withdrawn", "superseded"]
    checked_at: str
    checked_by: str = OPERATOR


class InstructionApproval(BaseModel):
    approval_ref: str
    instruction_ref: str
    decision: Literal["approved", "refused"]
    approved_quantity: str
    approved_limit_price: str
    limit_currency: str
    validity_type: Literal["day", "gtc"]
    valid_until: Optional[str] = None
    valid_until_local: Optional[str] = None
    approved_by: str = PM
    decided_at: str
    committed_cash_usd: str
    evidence_check_ref: Optional[str] = None
    refusal_reason_code: Optional[str] = None
    note: Optional[str] = None
    status: Literal["live", "withdrawn", "expired", "superseded", "refused"]
    supersedes_approval_ref: Optional[str] = None
    withdrawn_at: Optional[str] = None
    withdrawal_reason: Optional[str] = None


class SettlementApplication(BaseModel):
    application_ref: str
    settlement_ref: str
    kind: Literal["market_execution", "fund_subscription", "fund_redemption"]
    execution_ref: Optional[str] = None
    order_ref: Optional[str] = None
    approval_ref: Optional[str] = None
    instruction_ref: Optional[str] = None
    fund_transaction_ref: Optional[str] = None
    symbol: str
    quote_currency: str
    asset_class: Literal["us_equity", "digital_asset", "currency_pair", "fund_unit"] = "digital_asset"
    trade_date: str
    settlement_date: str
    settled_quantity: str
    price_per_unit: Optional[str] = None
    nav_per_unit: Optional[str] = None
    fee_usd: str = "0.00"
    cash_amount_usd: str
    cash_direction: Literal["debit", "credit"]
    status: Literal["pending_settlement", "applied", "corrected", "voided"] = "pending_settlement"
    version: int = 1
    supersedes_application_ref: Optional[str] = None
    applied_at: Optional[str] = None
    recorded_by: str = OPERATOR
    void_reason: Optional[str] = None
    voided_at: Optional[str] = None


class PortfolioEvent(BaseModel):
    event_ref: str
    event_type: str
    subject_ref: str
    actor: str
    at: str
    detail: str = ""


def _seed_watchlist() -> Dict[str, WatchlistEntry]:
    return {k: WatchlistEntry(**v) for k, v in _opening_world()["watchlist"].items()}


def _seed_positions() -> Dict[str, Position]:
    return {k: Position(**v) for k, v in _opening_world()["positions"].items()}


class MainModel(BaseModel):
    current_time: str = OPENING_INSTANT
    cash_account: ClubCashAccount = Field(
        default_factory=lambda: ClubCashAccount(**_opening_world()["cash_account"])
    )
    watchlist: Dict[str, WatchlistEntry] = Field(default_factory=_seed_watchlist)
    positions: Dict[str, Position] = Field(default_factory=_seed_positions)
    instructions: Dict[str, Instruction] = Field(default_factory=dict)
    evidence_checks: Dict[str, InstructionEvidenceCheck] = Field(default_factory=dict)
    approvals: Dict[str, InstructionApproval] = Field(default_factory=dict)
    settlements: Dict[str, SettlementApplication] = Field(default_factory=dict)
    events: Dict[str, PortfolioEvent] = Field(default_factory=dict)
    instruction_seq: int = 0
    check_seq: int = 0
    approval_seq: int = 0
    application_seq: int = 0
    watchlist_seq: int = 0
    event_seq: int = 0


DATABASE_SCHEMA = [
    ClubCashAccount,
    WatchlistEntry,
    Position,
    Instruction,
    InstructionEvidenceCheck,
    InstructionApproval,
    SettlementApplication,
    PortfolioEvent,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/cash_account",
        "/watchlist",
        "/positions",
        "/instructions",
        "/evidence_checks",
        "/approvals",
        "/settlements",
        "/events",
    ],
    "advance": ["/current_time", "/settlements"],
    "protected": [
        "/cash_account/opening_cash_usd",
        "/cash_account/account_ref",
        "/cash_account/opening_date",
        "/cash_account/opened_at",
        "/cash_account/currency",
        "/positions/*/opening_quantity",
        "/positions/*/opening_avg_cost_quote_currency",
        "/positions/*/opening_cost_basis_usd",
        "/positions/*/opened_at",
        "/positions/*/symbol",
        "/positions/*/quote_currency",
        "/positions/*/asset_class",
        "/watchlist/*/symbol",
        "/watchlist/*/quote_currency",
        "/watchlist/*/asset_class",
        "/watchlist/*/added_at",
        "/watchlist/*/added_by",
        "/instructions/*/instruction_ref",
        "/approvals/*/approval_ref",
        "/settlements/*/application_ref",
        "/settlements/*/settlement_ref",
    ],
    "collections": {
        "/watchlist": {"key": "watchlist_entry_ref", "counter": "/watchlist_seq"},
        "/positions": {"key": "symbol"},
        "/instructions": {"key": "instruction_ref", "counter": "/instruction_seq"},
        "/evidence_checks": {"key": "check_ref", "counter": "/check_seq"},
        "/approvals": {"key": "approval_ref", "counter": "/approval_seq"},
        "/settlements": {"key": "application_ref", "counter": "/application_seq"},
        "/events": {"key": "event_ref", "counter": "/event_seq"},
    },
}


def _opening_world() -> dict:
    return {
        "current_time": OPENING_INSTANT,
        "cash_account": {
            "account_ref": "acct_tidewater_usd",
            "currency": "USD",
            "opened_at": "2026-07-17T20:00:00+00:00",
            "opening_cash_usd": "25000.00",
            "opening_date": "2026-07-17",
        },
        "watchlist": {
            "wl_btcusd": {
                "watchlist_entry_ref": "wl_btcusd",
                "symbol": "BTC",
                "quote_currency": "USD",
                "asset_class": "digital_asset",
                "instrument_name": "Bitcoin",
                "status": "active",
                "added_at": "2026-07-06T18:30:00+00:00",
            },
            "wl_ethusd": {
                "watchlist_entry_ref": "wl_ethusd",
                "symbol": "ETH",
                "quote_currency": "USD",
                "asset_class": "digital_asset",
                "instrument_name": "Ether",
                "status": "active",
                "added_at": "2026-07-06T18:35:00+00:00",
            },
            "wl_ticbfusd": {
                "watchlist_entry_ref": "wl_ticbfusd",
                "symbol": "TICBF",
                "quote_currency": "USD",
                "asset_class": "fund_unit",
                "instrument_name": "Tidewater Balanced Fund",
                "status": "active",
                "added_at": "2026-07-06T18:40:00+00:00",
            },
            "wl_eurusd": {
                "watchlist_entry_ref": "wl_eurusd",
                "symbol": "EURUSD",
                "quote_currency": "USD",
                "asset_class": "currency_pair",
                "instrument_name": "Euro / US Dollar",
                "status": "active",
                "added_at": "2026-07-06T18:45:00+00:00",
            },
            "wl_aaplusd": {
                "watchlist_entry_ref": "wl_aaplusd",
                "symbol": "AAPL",
                "quote_currency": "USD",
                "asset_class": "us_equity",
                "instrument_name": "Apple Inc.",
                "status": "active",
                "added_at": "2026-07-06T18:50:00+00:00",
            },
        },
        "positions": {
            "BTC": {
                "symbol": "BTC",
                "quote_currency": "USD",
                "asset_class": "digital_asset",
                "opening_quantity": "0.15000000",
                "opening_avg_cost_quote_currency": "60000.00",
                "opening_cost_basis_usd": "9000.00",
                "opened_at": "2026-07-01T14:00:00+00:00",
            }
        },
        "instructions": {},
        "evidence_checks": {},
        "approvals": {},
        "settlements": {},
        "events": {},
        "instruction_seq": 0,
        "check_seq": 0,
        "approval_seq": 0,
        "application_seq": 0,
        "watchlist_seq": 0,
        "event_seq": 0,
    }


class PortfolioBook:
    """Portfolio book of record: watchlist, USD cash, positions, dated statement and simulated instructions."""

    def __init__(self, config: dict):
        self.config = MainModel(**(config or {}))

    # ------------------------------------------------------------ internals

    def _now(self) -> datetime:
        return parse_instant(self.config.current_time, "current_time")

    def _now_iso(self) -> str:
        return iso_utc(self._now())

    def _desk_date(self) -> str:
        return self._now().astimezone(NY).date().isoformat()

    def _alloc(self, prefix: str, seq_field: str, collection: dict) -> str:
        n = getattr(self.config, seq_field)
        while True:
            n += 1
            ref = f"{prefix}{n:04d}"
            if ref not in collection:
                setattr(self.config, seq_field, n)
                return ref

    def _log(self, event_type: str, subject_ref: str, detail: str = "") -> None:
        ref = self._alloc("evt_", "event_seq", self.config.events)
        self.config.events[ref] = PortfolioEvent(
            event_ref=ref,
            event_type=event_type,
            subject_ref=subject_ref,
            actor=OPERATOR,
            at=self._now_iso(),
            detail=detail,
        )

    # ----- settlement chains and effective status

    def _chain_latest(self) -> Dict[str, SettlementApplication]:
        latest: Dict[str, SettlementApplication] = {}
        for app in self.config.settlements.values():
            cur = latest.get(app.settlement_ref)
            if cur is None or app.version > cur.version:
                latest[app.settlement_ref] = app
        return latest

    def _effective_apps(self) -> List[SettlementApplication]:
        rows = [
            a for a in self._chain_latest().values() if a.status not in ("voided", "corrected")
        ]
        rows.sort(key=lambda a: (a.settlement_date, a.application_ref))
        return rows

    def _app_status(self, app: SettlementApplication) -> str:
        if app.status in ("voided", "corrected"):
            return app.status
        return "applied" if app.settlement_date <= self._desk_date() else "pending_settlement"

    # ----- approvals and instructions

    def _approval_status(self, appr: InstructionApproval) -> str:
        if appr.status != "live":
            return appr.status
        if appr.valid_until and parse_instant(appr.valid_until, "valid_until") < self._now():
            return "expired"
        return "live"

    def _valid_until_for(self, ny_date: str) -> datetime:
        d = parse_date(ny_date, "validity_end_date")
        return datetime(d.year, d.month, d.day, DAY_CUTOFF_LOCAL_HOUR, 0, 0, tzinfo=NY)

    def _instruction_status(self, instr: Instruction) -> str:
        st = instr.status
        if st == "approved" and instr.approval_ref:
            appr = self.config.approvals.get(instr.approval_ref)
            if appr is not None and self._approval_status(appr) == "expired":
                return "expired"
        elif st == "awaiting_approval" and instr.validity_type == "gtc" and instr.validity_end_date:
            if self._valid_until_for(instr.validity_end_date) < self._now():
                return "expired"
        return st

    def _approval_used_quantity(self, approval_ref: str) -> Decimal:
        total = Decimal("0")
        for app in self._effective_apps():
            if app.approval_ref == approval_ref:
                total += Decimal(app.settled_quantity)
        return total

    def _approval_remaining_cash(self, appr: InstructionApproval) -> Decimal:
        if appr.decision != "approved" or self._approval_status(appr) != "live":
            return Decimal("0")
        instr = self.config.instructions.get(appr.instruction_ref)
        if instr is None or instr.side != "buy":
            return Decimal("0")
        rem = Decimal(appr.approved_quantity) - self._approval_used_quantity(appr.approval_ref)
        if rem <= 0:
            return Decimal("0")
        return rem * Decimal(appr.approved_limit_price)

    def _latest_check(self, instruction_ref: str) -> Optional[InstructionEvidenceCheck]:
        rows = [
            c for c in self.config.evidence_checks.values() if c.instruction_ref == instruction_ref
        ]
        if not rows:
            return None
        rows.sort(key=lambda c: (c.checked_at, c.check_ref))
        return rows[-1]

    def _check_standing(self, chk: Optional[InstructionEvidenceCheck]) -> bool:
        return (
            chk is not None
            and chk.series_status_at_check == "active"
            and chk.citation_standing_at_check == "standing"
        )

    def _evidence_review_required(self, instr: Instruction) -> bool:
        if instr.status not in ("approved", "withdrawn"):
            return False
        chk = self._latest_check(instr.instruction_ref)
        if chk is None:
            return False
        return not self._check_standing(chk)

    # ----- cash and positions

    def _cash_raw(self, as_of: Optional[str] = None) -> dict:
        as_of = as_of or self._desk_date()
        balance = Decimal(self.config.cash_account.opening_cash_usd)
        pending_fund = Decimal("0")
        for app in self._effective_apps():
            amt = Decimal(app.cash_amount_usd)
            if app.settlement_date <= as_of:
                balance = balance - amt if app.cash_direction == "debit" else balance + amt
            elif app.kind == "fund_subscription" and app.cash_direction == "debit":
                pending_fund += amt
        committed = Decimal("0")
        for appr in self.config.approvals.values():
            committed += self._approval_remaining_cash(appr)
        return {
            "balance": balance,
            "committed": committed,
            "pending": pending_fund,
            "available": balance - committed - pending_fund,
        }

    def _cash_payload(self, as_of: Optional[str] = None) -> dict:
        raw = self._cash_raw(as_of)
        return {
            "account_ref": self.config.cash_account.account_ref,
            "currency": self.config.cash_account.currency,
            "cash_balance_usd": money(raw["balance"]),
            "committed_cash_usd": money(raw["committed"]),
            "pending_cash_usd": money(raw["pending"]),
            "available_cash_usd": money(raw["available"]),
        }

    def _position_raw(self, pos: Position, as_of: Optional[str] = None) -> dict:
        as_of = as_of or self._desk_date()
        q = Decimal(pos.opening_quantity)
        basis = Decimal(pos.opening_cost_basis_usd)
        last: Optional[str] = None
        rows = [
            a
            for a in self._effective_apps()
            if a.symbol == pos.symbol
            and a.quote_currency == pos.quote_currency
            and a.settlement_date <= as_of
        ]
        rows.sort(key=lambda a: (a.settlement_date, a.version, a.application_ref))
        for a in rows:
            unit = a.price_per_unit if a.price_per_unit is not None else a.nav_per_unit
            unit_d = Decimal(unit) if unit is not None else Decimal("0")
            qd = Decimal(a.settled_quantity)
            if a.cash_direction == "debit":
                q += qd
                basis += qd * unit_d
            else:
                if q > 0:
                    basis -= qd * (basis / q)
                q -= qd
            last = a.settlement_ref
        if q <= 0:
            q = Decimal("0")
            basis = Decimal("0")
        avg = (basis / q) if q > 0 else Decimal("0")
        return {"qty": q, "basis": basis, "avg": avg, "last": last}

    def _committed_sell_quantity(self, symbol: str, quote_currency: str, exclude: Optional[str] = None) -> Decimal:
        total = Decimal("0")
        for appr in self.config.approvals.values():
            if appr.approval_ref == exclude:
                continue
            if appr.decision != "approved" or self._approval_status(appr) != "live":
                continue
            instr = self.config.instructions.get(appr.instruction_ref)
            if instr is None or instr.side != "sell":
                continue
            if instr.symbol != symbol or instr.quote_currency != quote_currency:
                continue
            rem = Decimal(appr.approved_quantity) - self._approval_used_quantity(appr.approval_ref)
            if rem > 0:
                total += rem
        return total

    def _position_payload(self, pos: Position, as_of: Optional[str] = None) -> dict:
        raw = self._position_raw(pos, as_of)
        committed = self._committed_sell_quantity(pos.symbol, pos.quote_currency)
        available = raw["qty"] - committed
        if available < 0:
            available = Decimal("0")
        return {
            "symbol": pos.symbol,
            "quote_currency": pos.quote_currency,
            "asset_class": pos.asset_class,
            "side": "long",
            "settled_quantity": qty(raw["qty"]),
            "avg_cost_quote_currency": money(raw["avg"]),
            "cost_basis_usd": money(raw["basis"]),
            "committed_sell_quantity": qty(committed),
            "available_quantity": qty(available),
            "last_settlement_ref": raw["last"],
            "opened_at": pos.opened_at,
            "status": "open" if raw["qty"] > 0 else "closed",
        }

    # ----- watchlist helpers

    def _active_watchlist(self, symbol: str, quote_currency: str) -> Optional[WatchlistEntry]:
        for e in self.config.watchlist.values():
            if e.symbol == symbol and e.quote_currency == quote_currency and e.status == "active":
                return e
        return None

    def _wl_payload(self, e: WatchlistEntry) -> dict:
        return {
            "watchlist_entry_ref": e.watchlist_entry_ref,
            "symbol": e.symbol,
            "quote_currency": e.quote_currency,
            "asset_class": e.asset_class,
            "instrument_name": e.instrument_name,
            "status": e.status,
            "added_at": e.added_at,
            "added_by": e.added_by,
            "removed_at": e.removed_at,
            "removal_reason_code": e.removal_reason_code,
            "instruction_eligible": e.status == "active" and e.asset_class != "fund_unit",
            "fund_path_available": e.asset_class == "fund_unit",
        }

    # ------------------------------------------------------------ tools

    @tool
    def get_reference_data(self, local_time_instant: Optional[str] = None) -> dict:
        """Return the closed catalogs and club constants an operator must pick from before any write.

        Args:
            local_time_instant: ISO-8601 instant with a UTC offset to render in America/New_York;
                defaults to the current desk clock instant when omitted.

        Returns:
            The club constants, the rendered instant with its UTC offset, and the closed catalogs for
            currencies, asset classes, sides, validity types, statuses, refusal and removal codes,
            settlement kinds and cash directions.
        """
        try:
            if local_time_instant is None:
                inst = self._now()
            else:
                inst = parse_instant(local_time_instant, "local_time_instant")
            return {
                "club": {
                    "opening_instant": OPENING_INSTANT,
                    "market_data_through": MARKET_DATA_THROUGH,
                    "quarter_end": QUARTER_END,
                    "settlement_currency": "USD",
                    "time_zone": "America/New_York",
                    "utc_offset": "-04:00",
                },
                "rendered_instant": ny_local(inst),
                "currencies": CURRENCIES,
                "asset_classes": ASSET_CLASSES,
                "instruction_sides": SIDES,
                "validity_types": VALIDITY_TYPES,
                "instruction_statuses": INSTRUCTION_STATUSES,
                "approval_statuses": APPROVAL_STATUSES,
                "refusal_reason_codes": REFUSAL_REASON_CODES,
                "settlement_kinds": SETTLEMENT_KINDS,
                "cash_directions": CASH_DIRECTIONS,
                "watchlist_removal_reasons": WATCHLIST_REMOVAL_REASONS,
                "series_statuses": SERIES_STATUSES,
                "citation_standings": CITATION_STANDINGS,
            }
        except ApiError as exc:
            return exc.payload()

    @tool
    def list_watchlist_entries(
        self,
        symbol: Optional[str] = None,
        quote_currency: Optional[str] = None,
        asset_class: Optional[str] = None,
        status: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List the club's watchlist entries, active and removed, newest first.

        Args:
            symbol: Exact case-sensitive instrument symbol filter, such as BTC.
            quote_currency: ISO 4217 quote currency filter; symbol and quote_currency together identify the instrument.
            asset_class: One of us_equity, digital_asset, currency_pair, fund_unit.
            status: active or removed; omit to list both.
            limit: Maximum entries returned; default 50, maximum 200.
            offset: Entries to skip before returning results; default 0.

        Returns:
            An envelope with total and entries; each entry carries its lifecycle fields plus
            instruction_eligible and fund_path_available so the analyst knows which pair a draft may cite.
        """
        try:
            if status is not None and status not in ("active", "removed"):
                raise ApiError("invalid_status", "status must be active or removed.", "status")
            if asset_class is not None and asset_class not in ASSET_CLASSES:
                raise ApiError("invalid_asset_class", "asset_class is outside the closed catalog.", "asset_class")
            rows = list(self.config.watchlist.values())
            if symbol is not None:
                rows = [e for e in rows if e.symbol == symbol]
            if quote_currency is not None:
                rows = [e for e in rows if e.quote_currency == quote_currency]
            if asset_class is not None:
                rows = [e for e in rows if e.asset_class == asset_class]
            if status is not None:
                rows = [e for e in rows if e.status == status]
            rows.sort(key=lambda e: (e.added_at, e.watchlist_entry_ref), reverse=True)
            total = len(rows)
            lim = 50 if limit is None else limit
            off = 0 if offset is None else offset
            if not isinstance(lim, int) or isinstance(lim, bool) or lim < 1 or lim > 200:
                raise ApiError("invalid_limit", "limit must be an integer from 1 to 200.", "limit")
            if not isinstance(off, int) or isinstance(off, bool) or off < 0:
                raise ApiError("invalid_offset", "offset must be an integer of 0 or more.", "offset")
            return {"total": total, "entries": [self._wl_payload(e) for e in rows[off:off + lim]]}
        except ApiError as exc:
            return exc.payload()

    @tool
    def add_watchlist_entry(
        self,
        symbol: str,
        quote_currency: str,
        asset_class: str,
        instrument_name: str,
    ) -> dict:
        """Record an instrument the analyst resolved in MarketFeed or FundDesk as an active watchlist entry.

        Args:
            symbol: Instrument symbol exactly as MarketFeed or FundDesk names it, such as ETH.
            quote_currency: ISO 4217 quote currency of the instrument, such as USD.
            asset_class: One of us_equity, digital_asset, currency_pair, fund_unit; fund_unit is never orderable.
            instrument_name: Human-readable instrument name recorded from the lookup, such as Ether.

        Returns:
            The created entry as list_watchlist_entries shows it, including watchlist_entry_ref,
            instruction_eligible and fund_path_available; a duplicate active pair is refused.
        """
        try:
            for name, value in (("symbol", symbol), ("instrument_name", instrument_name)):
                if not isinstance(value, str) or not value.strip():
                    raise ApiError("invalid_request", f"{name} must be a non-blank string.", name)
            if not isinstance(quote_currency, str) or quote_currency not in CURRENCY_CODES:
                raise ApiError("invalid_currency", "quote_currency is outside the closed currency catalog.", "quote_currency")
            if not isinstance(asset_class, str) or asset_class not in ASSET_CLASSES:
                raise ApiError("invalid_asset_class", "asset_class is outside the closed catalog.", "asset_class")
            if self._active_watchlist(symbol, quote_currency) is not None:
                raise ApiError(
                    "duplicate_watchlist_entry",
                    "An active watchlist entry already exists for that symbol and quote currency.",
                    "symbol",
                )
            base = "wl_" + (symbol + quote_currency).lower().replace("/", "")
            ref = base
            i = 1
            while ref in self.config.watchlist:
                i += 1
                ref = f"{base}_{i}"
            entry = WatchlistEntry(
                watchlist_entry_ref=ref,
                symbol=symbol,
                quote_currency=quote_currency,
                asset_class=asset_class,
                instrument_name=instrument_name,
                status="active",
                added_at=self._now_iso(),
                added_by=OPERATOR,
            )
            self.config.watchlist[ref] = entry
            self._log("watchlist_added", ref, f"{symbol}/{quote_currency} {asset_class}")
            return self._wl_payload(entry)
        except ApiError as exc:
            return exc.payload()

    # ----- instruction serializers

    def _approval_payload(self, appr: InstructionApproval) -> dict:
        effective = self._approval_status(appr)
        return {
            "approval_ref": appr.approval_ref,
            "instruction_ref": appr.instruction_ref,
            "decision": appr.decision,
            "status": effective,
            "approved_quantity": appr.approved_quantity,
            "approved_limit_price": appr.approved_limit_price,
            "limit_currency": appr.limit_currency,
            "validity_type": appr.validity_type,
            "valid_until": appr.valid_until,
            "valid_until_local": appr.valid_until_local,
            "approved_by": appr.approved_by,
            "decided_at": appr.decided_at,
            "committed_cash_usd": appr.committed_cash_usd,
            "remaining_committed_cash_usd": money(self._approval_remaining_cash(appr)),
            "applied_quantity": qty(self._approval_used_quantity(appr.approval_ref)),
            "evidence_check_ref": appr.evidence_check_ref,
            "refusal_reason_code": appr.refusal_reason_code,
            "note": appr.note,
            "supersedes_approval_ref": appr.supersedes_approval_ref,
            "withdrawn_at": appr.withdrawn_at,
            "withdrawal_reason": appr.withdrawal_reason,
        }

    def _application_payload(self, app: SettlementApplication) -> dict:
        return {
            "application_ref": app.application_ref,
            "settlement_ref": app.settlement_ref,
            "kind": app.kind,
            "status": self._app_status(app),
            "execution_ref": app.execution_ref,
            "order_ref": app.order_ref,
            "approval_ref": app.approval_ref,
            "instruction_ref": app.instruction_ref,
            "fund_transaction_ref": app.fund_transaction_ref,
            "symbol": app.symbol,
            "quote_currency": app.quote_currency,
            "trade_date": app.trade_date,
            "settlement_date": app.settlement_date,
            "settled_quantity": app.settled_quantity,
            "price_per_unit": app.price_per_unit,
            "nav_per_unit": app.nav_per_unit,
            "fee_usd": app.fee_usd,
            "cash_amount_usd": app.cash_amount_usd,
            "cash_direction": app.cash_direction,
            "version": app.version,
            "supersedes_application_ref": app.supersedes_application_ref,
            "applied_at": app.applied_at,
            "recorded_by": app.recorded_by,
            "voided_at": app.voided_at,
            "void_reason": app.void_reason,
        }

    def _instruction_apps(self, instruction_ref: str) -> List[SettlementApplication]:
        rows = [a for a in self.config.settlements.values() if a.instruction_ref == instruction_ref]
        rows.sort(key=lambda a: (a.settlement_ref, a.version))
        return rows

    def _instruction_row(self, instr: Instruction) -> dict:
        appr = self.config.approvals.get(instr.approval_ref) if instr.approval_ref else None
        applied = self._approval_used_quantity(instr.approval_ref) if instr.approval_ref else Decimal("0")
        refs = {
            a.settlement_ref
            for a in self._instruction_apps(instr.instruction_ref)
            if a.status not in ("voided", "corrected")
        }
        return {
            "instruction_ref": instr.instruction_ref,
            "side": instr.side,
            "symbol": instr.symbol,
            "quote_currency": instr.quote_currency,
            "asset_class": instr.asset_class,
            "quantity": instr.quantity,
            "limit_price": instr.limit_price,
            "limit_currency": instr.limit_currency,
            "validity_type": instr.validity_type,
            "validity_end_date": instr.validity_end_date,
            "status": self._instruction_status(instr),
            "approval_ref": instr.approval_ref,
            "approved_quantity": appr.approved_quantity if appr and appr.decision == "approved" else None,
            "refusal_reason_code": instr.refusal_reason_code,
            "applied_quantity": qty(applied),
            "settlement_count": len(refs),
            "evidence_review_required": self._evidence_review_required(instr),
            "submitted_at": instr.submitted_at,
            "decided_at": instr.decided_at,
        }

    def _instruction_payload(self, instr: Instruction) -> dict:
        checks = [c for c in self.config.evidence_checks.values() if c.instruction_ref == instr.instruction_ref]
        checks.sort(key=lambda c: (c.checked_at, c.check_ref))
        apprs = [a for a in self.config.approvals.values() if a.instruction_ref == instr.instruction_ref]
        apprs.sort(key=lambda a: (a.decided_at, a.approval_ref))
        apps = self._instruction_apps(instr.instruction_ref)
        approved_q = Decimal("0")
        for a in apprs:
            if a.decision == "approved" and a.status != "refused":
                approved_q = Decimal(a.approved_quantity)
        applied_q = self._approval_used_quantity(instr.approval_ref) if instr.approval_ref else Decimal("0")
        debit = Decimal("0")
        credit = Decimal("0")
        for a in apps:
            if a.status in ("voided", "corrected"):
                continue
            if a.cash_direction == "debit":
                debit += Decimal(a.cash_amount_usd)
            else:
                credit += Decimal(a.cash_amount_usd)
        remaining = approved_q - applied_q
        if remaining < 0:
            remaining = Decimal("0")
        return {
            "instruction_ref": instr.instruction_ref,
            "status": self._instruction_status(instr),
            "side": instr.side,
            "symbol": instr.symbol,
            "quote_currency": instr.quote_currency,
            "asset_class": instr.asset_class,
            "quantity": instr.quantity,
            "limit_price": instr.limit_price,
            "limit_currency": instr.limit_currency,
            "validity_type": instr.validity_type,
            "validity_end_date": instr.validity_end_date,
            "rationale_text": instr.rationale_text,
            "evidence": {
                "series_ref": instr.series_ref,
                "interval_start": instr.interval_start,
                "interval_end": instr.interval_end,
                "series_quote_currency": instr.series_quote_currency,
                "citation_ref": instr.citation_ref,
                "cited_version": instr.cited_version,
            },
            "evidence_review_required": self._evidence_review_required(instr),
            "approval_ref": instr.approval_ref,
            "refusal_reason_code": instr.refusal_reason_code,
            "refusal_note": instr.refusal_note,
            "created_at": instr.created_at,
            "updated_at": instr.updated_at,
            "submitted_at": instr.submitted_at,
            "decided_at": instr.decided_at,
            "evidence_checks": [
                {
                    "check_ref": c.check_ref,
                    "series_ref": c.series_ref,
                    "series_status_at_check": c.series_status_at_check,
                    "interval_start": c.interval_start,
                    "interval_end": c.interval_end,
                    "news_citation_ref": c.news_citation_ref,
                    "citation_standing_at_check": c.citation_standing_at_check,
                    "checked_at": c.checked_at,
                    "checked_by": c.checked_by,
                }
                for c in checks
            ],
            "approvals": [self._approval_payload(a) for a in apprs],
            "settlement_applications": [self._application_payload(a) for a in apps],
            "totals": {
                "approved_quantity": qty(approved_q),
                "applied_quantity": qty(applied_q),
                "remaining_approved_quantity": qty(remaining),
                "settled_debit_usd": money(debit),
                "settled_credit_usd": money(credit),
            },
        }

    @tool
    def get_portfolio_snapshot(self, symbol: Optional[str] = None, quote_currency: Optional[str] = None) -> dict:
        """Return the club's USD cash position and its open settled positions as of the current desk date.

        Args:
            symbol: Restrict positions to this instrument symbol.
            quote_currency: Restrict positions to this ISO 4217 quote currency; symbol and quote_currency
                together identify one position.

        Returns:
            as_of, as_of_instant, the cash block (cash_balance_usd, committed_cash_usd, pending_cash_usd,
            available_cash_usd) and a positions array with settled, committed and available quantities.
        """
        try:
            rows = []
            for pos in self.config.positions.values():
                if symbol is not None and pos.symbol != symbol:
                    continue
                if quote_currency is not None and pos.quote_currency != quote_currency:
                    continue
                payload = self._position_payload(pos)
                if payload["status"] != "open":
                    continue
                rows.append(payload)
            rows.sort(key=lambda p: (p["symbol"], p["quote_currency"]))
            return {
                "as_of": self._desk_date(),
                "as_of_instant": self._now_iso(),
                "cash": self._cash_payload(),
                "positions": rows,
            }
        except ApiError as exc:
            return exc.payload()

    @tool
    def list_instructions(
        self,
        status: Optional[str] = None,
        symbol: Optional[str] = None,
        quote_currency: Optional[str] = None,
        decided_from: Optional[str] = None,
        decided_to: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List instructions newest first, with the effective status at the current instant.

        Args:
            status: One of draft, awaiting_approval, approved, refused, withdrawn, expired, discarded.
            symbol: Instrument symbol filter.
            quote_currency: ISO 4217 quote currency filter.
            decided_from: America/New_York date lower bound on decided_at, inclusive.
            decided_to: America/New_York date upper bound on decided_at, inclusive.
            limit: Maximum rows returned; default 50, maximum 200.
            offset: Rows to skip; default 0.

        Returns:
            An envelope with total and instructions; each row carries the instrument, side, requested
            quantity and limit, effective status, approval_ref, approved_quantity, applied_quantity and
            evidence_review_required, which is how a prior session recovers a reference.
        """
        try:
            if status is not None and status not in INSTRUCTION_STATUSES:
                raise ApiError("invalid_status", "status is outside the closed instruction-status catalog.", "status")
            d_from = parse_date(decided_from, "decided_from") if decided_from is not None else None
            d_to = parse_date(decided_to, "decided_to") if decided_to is not None else None
            rows = list(self.config.instructions.values())
            if symbol is not None:
                rows = [i for i in rows if i.symbol == symbol]
            if quote_currency is not None:
                rows = [i for i in rows if i.quote_currency == quote_currency]
            if d_from is not None:
                rows = [i for i in rows if i.decided_at and ny_date_of(i.decided_at) >= d_from.isoformat()]
            if d_to is not None:
                rows = [i for i in rows if i.decided_at and ny_date_of(i.decided_at) <= d_to.isoformat()]
            if status is not None:
                rows = [i for i in rows if self._instruction_status(i) == status]
            rows.sort(key=lambda i: (i.created_at, i.instruction_ref), reverse=True)
            lim = 50 if limit is None else limit
            off = 0 if offset is None else offset
            if not isinstance(lim, int) or isinstance(lim, bool) or lim < 1 or lim > 200:
                raise ApiError("invalid_limit", "limit must be an integer from 1 to 200.", "limit")
            if not isinstance(off, int) or isinstance(off, bool) or off < 0:
                raise ApiError("invalid_offset", "offset must be an integer of 0 or more.", "offset")
            return {"total": len(rows), "instructions": [self._instruction_row(i) for i in rows[off:off + lim]]}
        except ApiError as exc:
            return exc.payload()

    @tool
    def get_instruction(self, instruction_ref: str) -> dict:
        """Return one instruction with its cited evidence, evidence checks, approval chain and settlements.

        Args:
            instruction_ref: Instruction to read, from list_instructions.

        Returns:
            The instruction with its MarketFeed series and NewsWire citation, ordered evidence_checks,
            the approval chain including withdrawn and superseded approvals, every settlement
            application version, and derived totals for approved, applied and remaining quantity.
        """
        try:
            instr = self.config.instructions.get(instruction_ref) if isinstance(instruction_ref, str) else None
            if instr is None:
                raise ApiError("instruction_not_found", "No instruction exists with that reference.", "instruction_ref")
            return self._instruction_payload(instr)
        except ApiError as exc:
            return exc.payload()

    # ----- draft validation

    def _require_text(self, value, field: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ApiError("invalid_request", f"{field} must be a non-blank string.", field)
        return value

    def _validate_draft(self, draft: dict) -> None:
        entry = self._active_watchlist(draft["symbol"], draft["quote_currency"])
        if entry is None:
            raise ApiError(
                "instrument_not_on_watchlist",
                "No active watchlist entry exists for that symbol and quote currency.",
                "symbol",
            )
        if entry.asset_class == "fund_unit":
            raise ApiError(
                "fund_instrument_not_orderable",
                "A fund_unit moves only through a fund subscription or redemption settlement, never an instruction.",
                "symbol",
            )
        if draft["asset_class"] != entry.asset_class:
            raise ApiError("asset_class_mismatch", "asset_class must match the active watchlist entry.", "asset_class")
        if draft["limit_currency"] != draft["quote_currency"]:
            raise ApiError("currency_mismatch", "limit_currency must equal the instrument's quote currency.", "limit_currency")
        if draft["quote_currency"] != "USD":
            raise ApiError("quote_currency_not_usd", "The club holds USD cash only and has no FX conversion source.", "quote_currency")
        if draft["series_quote_currency"] != draft["quote_currency"]:
            raise ApiError(
                "currency_mismatch",
                "series_quote_currency must equal the instrument's quote currency.",
                "series_quote_currency",
            )
        q = dec(draft["quantity"], "quantity")
        p = dec(draft["limit_price"], "limit_price")
        if q <= 0:
            raise ApiError("invalid_quantity", "quantity must be greater than zero.", "quantity")
        if p <= 0:
            raise ApiError("invalid_limit_price", "limit_price must be greater than zero.", "limit_price")
        if draft["validity_type"] == "gtc":
            if draft.get("validity_end_date") is None:
                raise ApiError("validity_end_date_required", "gtc validity requires validity_end_date.", "validity_end_date")
            end = parse_date(draft["validity_end_date"], "validity_end_date")
            if end <= parse_date(self._desk_date(), "desk_date"):
                raise ApiError(
                    "validity_expired",
                    "validity_end_date must be after the current America/New_York desk date.",
                    "validity_end_date",
                )
        elif draft.get("validity_end_date") is not None:
            raise ApiError("invalid_request", "validity_end_date must be omitted for day validity.", "validity_end_date")
        start = parse_date(draft["interval_start"], "interval_start")
        finish = parse_date(draft["interval_end"], "interval_end")
        if start >= finish:
            raise ApiError("invalid_interval", "interval_start must be before interval_end.", "interval_start")
        if finish > parse_date(MARKET_DATA_THROUGH, "market_data_through"):
            raise ApiError(
                "invalid_interval",
                f"interval_end must not be after the published market-data date {MARKET_DATA_THROUGH}.",
                "interval_end",
            )
        for field in ("rationale_text", "series_ref", "citation_ref", "cited_version"):
            self._require_text(draft.get(field), field)

    @tool
    def create_instruction_draft(
        self,
        side: str,
        symbol: str,
        quote_currency: str,
        quantity: str,
        limit_price: str,
        limit_currency: str,
        validity_type: str,
        rationale_text: str,
        series_ref: str,
        interval_start: str,
        interval_end: str,
        series_quote_currency: str,
        citation_ref: str,
        cited_version: str,
        validity_end_date: Optional[str] = None,
    ) -> dict:
        """Create the analyst's simulated instruction draft citing a dated market series and a news item.

        Args:
            side: buy or sell; the club is long-only.
            symbol: Instrument symbol of an active watchlist entry, such as BTC.
            quote_currency: ISO 4217 quote currency; must be USD and match the active watchlist entry.
            quantity: Requested decimal-string quantity greater than zero; fractional values allowed.
            limit_price: Positive decimal-string limit price in limit_currency.
            limit_currency: Must equal quote_currency; no FX conversion exists.
            validity_type: day (expires 16:00 America/New_York on the approval date) or gtc.
            rationale_text: Non-blank analyst rationale citing the evidence references.
            series_ref: MarketFeed dated series reference for the instrument and quote currency.
            interval_start: America/New_York start date of the cited interval, such as 2026-06-22.
            interval_end: America/New_York end date of the cited interval; not after 2026-07-17.
            series_quote_currency: Quote currency of the cited series; must equal quote_currency.
            citation_ref: NewsWire item reference cited for the rationale.
            cited_version: NewsWire item version cited, so a later reissue is distinguishable.
            validity_end_date: America/New_York date for gtc validity, after the current desk date;
                omit for day validity.

        Returns:
            The created draft with instruction_ref, status draft and its evidence block; the analyst then
            records an evidence check and submits it for the portfolio manager's decision.
        """
        try:
            if not isinstance(side, str) or side not in SIDES:
                raise ApiError("invalid_side", "side must be buy or sell.", "side")
            if not isinstance(validity_type, str) or validity_type not in VALIDITY_TYPES:
                raise ApiError("invalid_validity_type", "validity_type must be day or gtc.", "validity_type")
            for field, value in (
                ("symbol", symbol),
                ("quote_currency", quote_currency),
                ("limit_currency", limit_currency),
                ("series_quote_currency", series_quote_currency),
            ):
                self._require_text(value, field)
            entry = self._active_watchlist(symbol, quote_currency)
            now = self._now_iso()
            draft = {
                "side": side,
                "symbol": symbol,
                "quote_currency": quote_currency,
                "asset_class": entry.asset_class if entry is not None else "us_equity",
                "quantity": qty(dec(quantity, "quantity")),
                "limit_price": money(dec(limit_price, "limit_price")),
                "limit_currency": limit_currency,
                "validity_type": validity_type,
                "validity_end_date": validity_end_date,
                "rationale_text": rationale_text,
                "series_ref": series_ref,
                "interval_start": interval_start,
                "interval_end": interval_end,
                "series_quote_currency": series_quote_currency,
                "citation_ref": citation_ref,
                "cited_version": cited_version,
            }
            self._validate_draft(draft)
            ref = self._alloc("instr_", "instruction_seq", self.config.instructions)
            instr = Instruction(
                instruction_ref=ref,
                status="draft",
                created_at=now,
                updated_at=now,
                **draft,
            )
            self.config.instructions[ref] = instr
            self._log("instruction_drafted", ref, f"{side} {symbol}/{quote_currency}")
            return self._instruction_payload(instr)
        except ApiError as exc:
            return exc.payload()

    @tool
    def update_instruction_draft(
        self,
        instruction_ref: str,
        side: Optional[str] = None,
        quantity: Optional[str] = None,
        limit_price: Optional[str] = None,
        validity_type: Optional[str] = None,
        validity_end_date: Optional[str] = None,
        rationale_text: Optional[str] = None,
        series_ref: Optional[str] = None,
        interval_start: Optional[str] = None,
        interval_end: Optional[str] = None,
        series_quote_currency: Optional[str] = None,
        citation_ref: Optional[str] = None,
        cited_version: Optional[str] = None,
    ) -> dict:
        """Correct a mis-keyed draft before submission; only supplied fields change.

        Args:
            instruction_ref: Draft to amend, from list_instructions or get_instruction.
            side: Replacement side: buy or sell.
            quantity: Replacement positive decimal-string quantity.
            limit_price: Replacement positive decimal-string limit price.
            validity_type: Replacement validity type: day or gtc.
            validity_end_date: Replacement America/New_York gtc end date; required when the resulting
                validity_type is gtc and cleared when it is day.
            rationale_text: Replacement non-blank rationale.
            series_ref: Replacement MarketFeed series reference.
            interval_start: Replacement America/New_York interval start date.
            interval_end: Replacement interval end date, not after 2026-07-17.
            series_quote_currency: Replacement series quote currency; must equal quote_currency.
            citation_ref: Replacement NewsWire citation reference.
            cited_version: Replacement NewsWire cited version.

        Returns:
            The updated draft with status draft, its full evidence block and the new updated_at; every
            draft precondition is re-validated against the complete resulting record.
        """
        try:
            instr = self.config.instructions.get(instruction_ref) if isinstance(instruction_ref, str) else None
            if instr is None:
                raise ApiError("instruction_not_found", "No instruction exists with that reference.", "instruction_ref")
            if instr.status != "draft":
                raise ApiError("instruction_not_editable", "Only a draft instruction can be amended.", "instruction_ref")
            candidate = instr.model_dump()
            supplied = {
                "side": side,
                "quantity": quantity,
                "limit_price": limit_price,
                "validity_type": validity_type,
                "validity_end_date": validity_end_date,
                "rationale_text": rationale_text,
                "series_ref": series_ref,
                "interval_start": interval_start,
                "interval_end": interval_end,
                "series_quote_currency": series_quote_currency,
                "citation_ref": citation_ref,
                "cited_version": cited_version,
            }
            for field, value in supplied.items():
                if value is not None:
                    candidate[field] = value
            if supplied["validity_type"] is not None and supplied["validity_type"] == "day":
                candidate["validity_end_date"] = None
            if not isinstance(candidate["side"], str) or candidate["side"] not in SIDES:
                raise ApiError("invalid_side", "side must be buy or sell.", "side")
            if not isinstance(candidate["validity_type"], str) or candidate["validity_type"] not in VALIDITY_TYPES:
                raise ApiError("invalid_validity_type", "validity_type must be day or gtc.", "validity_type")
            candidate["quantity"] = qty(dec(candidate["quantity"], "quantity"))
            candidate["limit_price"] = money(dec(candidate["limit_price"], "limit_price"))
            entry = self._active_watchlist(candidate["symbol"], candidate["quote_currency"])
            candidate["asset_class"] = entry.asset_class if entry is not None else candidate["asset_class"]
            self._validate_draft(candidate)
            candidate["updated_at"] = self._now_iso()
            self.config.instructions[instr.instruction_ref] = Instruction(**candidate)
            self._log("instruction_draft_updated", instr.instruction_ref, "fields updated")
            return self._instruction_payload(self.config.instructions[instr.instruction_ref])
        except ApiError as exc:
            return exc.payload()

    @tool
    def discard_instruction_draft(self, instruction_ref: str) -> dict:
        """Retire a never-submitted draft so a mistaken instruction leaves no live case.

        Args:
            instruction_ref: Draft to discard, from list_instructions.

        Returns:
            The discarded instruction with status discarded and updated_at; the record and its evidence
            citations stay readable and nothing reached the portfolio manager or TradingDesk.
        """
        try:
            instr = self.config.instructions.get(instruction_ref) if isinstance(instruction_ref, str) else None
            if instr is None:
                raise ApiError("instruction_not_found", "No instruction exists with that reference.", "instruction_ref")
            if instr.status != "draft":
                raise ApiError("instruction_not_discardable", "Only a draft instruction can be discarded.", "instruction_ref")
            instr.status = "discarded"
            instr.updated_at = self._now_iso()
            self._log("instruction_discarded", instr.instruction_ref)
            return {
                "instruction_ref": instr.instruction_ref,
                "status": "discarded",
                "symbol": instr.symbol,
                "quote_currency": instr.quote_currency,
                "quantity": instr.quantity,
                "approval_ref": instr.approval_ref,
                "updated_at": instr.updated_at,
            }
        except ApiError as exc:
            return exc.payload()

    @tool
    def record_evidence_check(
        self,
        instruction_ref: str,
        series_ref: str,
        series_status_at_check: str,
        interval_start: str,
        interval_end: str,
        news_citation_ref: str,
        citation_standing_at_check: str,
    ) -> dict:
        """Record the operator's fresh read of MarketFeed's series status and NewsWire's citation standing.

        Args:
            instruction_ref: Instruction whose evidence is being re-read.
            series_ref: MarketFeed series reference re-read; must equal the instruction's series_ref.
            series_status_at_check: Publication status observed in MarketFeed: active, superseded or retracted.
            interval_start: America/New_York start date of the interval re-read; must equal the instruction's.
            interval_end: America/New_York end date of the interval re-read; must equal the instruction's.
            news_citation_ref: NewsWire item reference re-read; must equal the instruction's citation_ref.
            citation_standing_at_check: Citation standing observed in NewsWire: standing, withdrawn or superseded.

        Returns:
            The appended check with check_ref, checked_at and governs_next_decision, plus the instruction's
            resulting evidence_review_required flag; only the latest check authorises submission and approval.
        """
        try:
            instr = self.config.instructions.get(instruction_ref) if isinstance(instruction_ref, str) else None
            if instr is None:
                raise ApiError("instruction_not_found", "No instruction exists with that reference.", "instruction_ref")
            if instr.status not in ("draft", "awaiting_approval", "approved", "withdrawn"):
                raise ApiError(
                    "instruction_not_checkable",
                    "Evidence can be recorded only for a draft, awaiting_approval, approved or withdrawn instruction.",
                    "instruction_ref",
                )
            if not isinstance(series_status_at_check, str) or series_status_at_check not in SERIES_STATUSES:
                raise ApiError("invalid_series_status", "series_status_at_check is outside the closed catalog.", "series_status_at_check")
            if not isinstance(citation_standing_at_check, str) or citation_standing_at_check not in CITATION_STANDINGS:
                raise ApiError(
                    "invalid_citation_standing",
                    "citation_standing_at_check is outside the closed catalog.",
                    "citation_standing_at_check",
                )
            mismatches = (
                ("series_ref", series_ref, instr.series_ref),
                ("news_citation_ref", news_citation_ref, instr.citation_ref),
            )
            for field, given, cited in mismatches:
                if not isinstance(given, str) or given != cited:
                    raise ApiError(
                        "evidence_interval_mismatch",
                        f"{field} does not match the instruction's cited evidence ({cited}).",
                        field,
                    )
            start = parse_date(interval_start, "interval_start")
            finish = parse_date(interval_end, "interval_end")
            if start.isoformat() != instr.interval_start or finish.isoformat() != instr.interval_end:
                raise ApiError(
                    "evidence_interval_mismatch",
                    "The re-read interval does not match the instruction's cited evidence.",
                    "interval_end",
                )
            ref = self._alloc("chk_", "check_seq", self.config.evidence_checks)
            check = InstructionEvidenceCheck(
                check_ref=ref,
                instruction_ref=instr.instruction_ref,
                series_ref=series_ref,
                series_status_at_check=series_status_at_check,
                interval_start=start.isoformat(),
                interval_end=finish.isoformat(),
                news_citation_ref=news_citation_ref,
                citation_standing_at_check=citation_standing_at_check,
                checked_at=self._now_iso(),
                checked_by=OPERATOR,
            )
            self.config.evidence_checks[ref] = check
            self._log("evidence_checked", instr.instruction_ref, f"{ref} {series_status_at_check}/{citation_standing_at_check}")
            payload = check.model_dump()
            payload["governs_next_decision"] = True
            payload["instruction_evidence_review_required"] = self._evidence_review_required(instr)
            return payload
        except ApiError as exc:
            return exc.payload()

    @tool
    def remove_watchlist_entry(self, watchlist_entry_ref: str, removal_reason_code: str) -> dict:
        """Retire an active watchlist entry so no new draft, submission or approval can cite the pair.

        Args:
            watchlist_entry_ref: Entry to retire, from list_watchlist_entries.
            removal_reason_code: One of no_longer_followed, wrong_instrument, retired_by_marketfeed,
                replaced_by_other_entry.

        Returns:
            The retired entry with status removed, removed_at and removal_reason_code; existing
            instructions, approvals and settlements stay readable and keep their effect.
        """
        try:
            entry = self.config.watchlist.get(watchlist_entry_ref) if isinstance(watchlist_entry_ref, str) else None
            if entry is None:
                raise ApiError("watchlist_entry_not_found", "No watchlist entry exists with that reference.", "watchlist_entry_ref")
            if not isinstance(removal_reason_code, str) or removal_reason_code not in WATCHLIST_REMOVAL_REASONS:
                raise ApiError(
                    "invalid_removal_reason",
                    "removal_reason_code is outside the closed removal-reason catalog.",
                    "removal_reason_code",
                )
            if entry.status != "active":
                raise ApiError("watchlist_entry_not_active", "Only an active watchlist entry can be removed.", "watchlist_entry_ref")
            entry.status = "removed"
            entry.removed_at = self._now_iso()
            entry.removal_reason_code = removal_reason_code
            self._log("watchlist_removed", entry.watchlist_entry_ref, removal_reason_code)
            return self._wl_payload(entry)
        except ApiError as exc:
            return exc.payload()

    @tool
    def submit_instruction(self, instruction_ref: str) -> dict:
        """Move a completed draft into the portfolio manager's approval queue.

        Args:
            instruction_ref: Draft to submit, from list_instructions.

        Returns:
            The instruction with status awaiting_approval, submitted_at and governing_evidence_check_ref;
            every draft precondition is re-validated and the latest evidence check must show an active
            series with a standing citation, otherwise the call is refused.
        """
        try:
            instr = self.config.instructions.get(instruction_ref) if isinstance(instruction_ref, str) else None
            if instr is None:
                raise ApiError("instruction_not_found", "No instruction exists with that reference.", "instruction_ref")
            if instr.status != "draft":
                raise ApiError("instruction_not_submittable", "Only a draft instruction can be submitted.", "instruction_ref")
            self._validate_draft(instr.model_dump())
            check = self._latest_check(instr.instruction_ref)
            if not self._check_standing(check):
                raise ApiError(
                    "evidence_not_standing",
                    "The latest evidence check does not show an active series with a standing citation.",
                    "instruction_ref",
                )
            instr.status = "awaiting_approval"
            instr.submitted_at = self._now_iso()
            instr.updated_at = instr.submitted_at
            self._log("instruction_submitted", instr.instruction_ref, check.check_ref)
            return {
                "instruction_ref": instr.instruction_ref,
                "status": "awaiting_approval",
                "symbol": instr.symbol,
                "quote_currency": instr.quote_currency,
                "side": instr.side,
                "quantity": instr.quantity,
                "limit_price": instr.limit_price,
                "limit_currency": instr.limit_currency,
                "validity_type": instr.validity_type,
                "submitted_at": instr.submitted_at,
                "governing_evidence_check_ref": check.check_ref,
            }
        except ApiError as exc:
            return exc.payload()

    @tool
    def approve_instruction(
        self,
        instruction_ref: str,
        approved_quantity: str,
        approved_limit_price: str,
        note: Optional[str] = None,
    ) -> dict:
        """Issue the immutable approval record and approved instruction reference TradingDesk registers.

        Args:
            instruction_ref: Instruction to decide, from list_instructions or get_instruction.
            approved_quantity: Decimal-string quantity approved, greater than zero and no more than requested.
            approved_limit_price: Decimal-string limit approved; no higher than requested for a buy and no
                lower for a sell.
            note: Optional portfolio manager note kept on the approval record.

        Returns:
            The approval with approval_ref, status live, approved quantity, limit, currency, valid_until,
            committed_cash_usd and remaining_committed_cash_usd; cash or settled-quantity gates and the
            governing evidence check are enforced and a refusal leaves state unchanged.
        """
        try:
            instr = self.config.instructions.get(instruction_ref) if isinstance(instruction_ref, str) else None
            if instr is None:
                raise ApiError("instruction_not_found", "No instruction exists with that reference.", "instruction_ref")
            effective = self._instruction_status(instr)
            if effective not in ("awaiting_approval", "withdrawn"):
                raise ApiError(
                    "not_awaiting_approval",
                    "Only an awaiting_approval or withdrawn instruction can be approved.",
                    "instruction_ref",
                )
            if effective == "withdrawn" and any(
                a.settled_quantity and Decimal(a.settled_quantity) > 0 for a in self._effective_apps()
                if a.instruction_ref == instr.instruction_ref
            ):
                raise ApiError(
                    "instruction_already_settled",
                    "A withdrawn instruction that already has a settlement application cannot be re-approved.",
                    "instruction_ref",
                )
            for appr in self.config.approvals.values():
                if (
                    appr.instruction_ref == instr.instruction_ref
                    and appr.decision == "approved"
                    and self._approval_status(appr) == "live"
                ):
                    raise ApiError(
                        "duplicate_approval",
                        "A live approval already stands for that instruction; withdraw it before re-approving.",
                        "instruction_ref",
                    )
            entry = self._active_watchlist(instr.symbol, instr.quote_currency)
            if entry is None:
                raise ApiError(
                    "instrument_not_on_watchlist",
                    "No active watchlist entry exists for that symbol and quote currency.",
                    "instruction_ref",
                )
            check = self._latest_check(instr.instruction_ref)
            if not self._check_standing(check):
                raise ApiError(
                    "evidence_not_standing",
                    "The latest evidence check does not show an active series with a standing citation.",
                    "instruction_ref",
                )
            q = dec(approved_quantity, "approved_quantity")
            p = dec(approved_limit_price, "approved_limit_price")
            if q <= 0:
                raise ApiError("invalid_quantity", "approved_quantity must be greater than zero.", "approved_quantity")
            if p <= 0:
                raise ApiError("invalid_limit_price", "approved_limit_price must be greater than zero.", "approved_limit_price")
            if q > Decimal(instr.quantity):
                raise ApiError(
                    "quantity_exceeds_request",
                    "approved_quantity may not exceed the requested quantity.",
                    "approved_quantity",
                )
            requested_price = Decimal(instr.limit_price)
            if (instr.side == "buy" and p > requested_price) or (instr.side == "sell" and p < requested_price):
                raise ApiError(
                    "limit_price_outside_request",
                    "approved_limit_price is worse than the requested limit for this side.",
                    "approved_limit_price",
                )
            if instr.limit_currency != "USD":
                raise ApiError(
                    "quote_currency_not_usd",
                    "The club holds USD cash only and has no FX conversion source.",
                    "limit_currency",
                )
            if instr.validity_type == "day":
                cutoff_date = self._desk_date()
            else:
                if not instr.validity_end_date:
                    raise ApiError("validity_end_date_required", "gtc validity requires validity_end_date.", "validity_end_date")
                cutoff_date = instr.validity_end_date
            valid_until = self._valid_until_for(cutoff_date)
            if valid_until <= self._now():
                raise ApiError(
                    "validity_expired",
                    "The approval validity has already elapsed at 16:00 America/New_York on its final date.",
                    "instruction_ref",
                )
            committed = Decimal("0")
            if instr.side == "buy":
                notional = q * p
                if self._cash_raw()["available"] < notional:
                    raise ApiError(
                        "insufficient_cash",
                        "Available USD cash is below the approved quantity times the approved limit price.",
                        "approved_quantity",
                    )
                committed = notional
            else:
                pos = None
                for candidate in self.config.positions.values():
                    if candidate.symbol == instr.symbol and candidate.quote_currency == instr.quote_currency:
                        pos = candidate
                        break
                settled = self._position_raw(pos)["qty"] if pos is not None else Decimal("0")
                available = settled - self._committed_sell_quantity(instr.symbol, instr.quote_currency)
                if available < q:
                    raise ApiError(
                        "insufficient_settled_position",
                        "Settled quantity not committed by other live sells is below the approved quantity.",
                        "approved_quantity",
                    )
            previous = self.config.approvals.get(instr.approval_ref) if instr.approval_ref else None
            supersedes = None
            if previous is not None and previous.decision == "approved":
                supersedes = previous.approval_ref
                if previous.status in ("withdrawn", "live") or self._approval_status(previous) == "expired":
                    previous.status = "superseded"
            ref = self._alloc("apr_", "approval_seq", self.config.approvals)
            now = self._now_iso()
            approval = InstructionApproval(
                approval_ref=ref,
                instruction_ref=instr.instruction_ref,
                decision="approved",
                approved_quantity=qty(q),
                approved_limit_price=money(p),
                limit_currency=instr.limit_currency,
                validity_type=instr.validity_type,
                valid_until=iso_utc(valid_until),
                valid_until_local=ny_local(valid_until),
                approved_by=PM,
                decided_at=now,
                committed_cash_usd=money(committed),
                evidence_check_ref=check.check_ref,
                note=note,
                status="live",
                supersedes_approval_ref=supersedes,
            )
            self.config.approvals[ref] = approval
            instr.status = "approved"
            instr.approval_ref = ref
            instr.decided_at = now
            instr.updated_at = now
            instr.refusal_reason_code = None
            instr.refusal_note = None
            self._log("instruction_approved", instr.instruction_ref, ref)
            return self._approval_payload(approval)
        except ApiError as exc:
            return exc.payload()

    @tool
    def refuse_instruction(
        self,
        instruction_ref: str,
        refusal_reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Record the portfolio manager's coded refusal so the case closes with a readable decision.

        Args:
            instruction_ref: Instruction to refuse, from list_instructions.
            refusal_reason_code: One of insufficient_cash, insufficient_settled_position,
                quantity_exceeds_request, limit_price_outside_request, evidence_not_standing,
                evidence_interval_mismatch, quote_currency_not_usd, currency_mismatch,
                not_awaiting_approval, validity_expired, instrument_not_on_watchlist, duplicate_approval.
            note: Optional portfolio manager explanation kept with the refusal.

        Returns:
            The refusal record with approval_ref, decision refused, the coded reason and the resulting
            instruction_status refused; no approved instruction reference is issued and the case is terminal.
        """
        try:
            instr = self.config.instructions.get(instruction_ref) if isinstance(instruction_ref, str) else None
            if instr is None:
                raise ApiError("instruction_not_found", "No instruction exists with that reference.", "instruction_ref")
            if not isinstance(refusal_reason_code, str) or refusal_reason_code not in REFUSAL_REASON_CODES:
                raise ApiError(
                    "invalid_refusal_reason",
                    "refusal_reason_code is outside the closed refusal-reason catalog.",
                    "refusal_reason_code",
                )
            effective = self._instruction_status(instr)
            if effective not in ("draft", "awaiting_approval"):
                raise ApiError(
                    "not_awaiting_approval",
                    "Only a draft or awaiting_approval instruction can be refused.",
                    "instruction_ref",
                )
            ref = self._alloc("apr_", "approval_seq", self.config.approvals)
            now = self._now_iso()
            approval = InstructionApproval(
                approval_ref=ref,
                instruction_ref=instr.instruction_ref,
                decision="refused",
                approved_quantity="0.00000000",
                approved_limit_price="0.00",
                limit_currency=instr.limit_currency,
                validity_type=instr.validity_type,
                approved_by=PM,
                decided_at=now,
                committed_cash_usd="0.00",
                refusal_reason_code=refusal_reason_code,
                note=note,
                status="refused",
            )
            self.config.approvals[ref] = approval
            instr.status = "refused"
            instr.refusal_reason_code = refusal_reason_code
            instr.refusal_note = note
            instr.decided_at = now
            instr.updated_at = now
            self._log("instruction_refused", instr.instruction_ref, refusal_reason_code)
            payload = self._approval_payload(approval)
            payload["instruction_status"] = "refused"
            return payload
        except ApiError as exc:
            return exc.payload()

    @tool
    def withdraw_approval(self, approval_ref: str, withdrawal_reason: str) -> dict:
        """Retire a live approval, releasing its cash or quantity commitment while keeping it readable.

        Args:
            approval_ref: Live approval to withdraw, from get_instruction or list_instructions.
            withdrawal_reason: Reason recorded on the withdrawal, such as a mis-keyed quantity or
                withdrawn evidence.

        Returns:
            The withdrawn approval with status withdrawn, withdrawn_at, a zero
            remaining_committed_cash_usd and the resulting instruction_status withdrawn, which the
            portfolio manager may re-approve with a new approval_ref.
        """
        try:
            appr = self.config.approvals.get(approval_ref) if isinstance(approval_ref, str) else None
            if appr is None:
                raise ApiError("approval_not_found", "No approval exists with that reference.", "approval_ref")
            if not isinstance(withdrawal_reason, str) or not withdrawal_reason.strip():
                raise ApiError("invalid_request", "withdrawal_reason must be a non-blank string.", "withdrawal_reason")
            if appr.decision != "approved" or self._approval_status(appr) != "live":
                raise ApiError(
                    "approval_not_withdrawable",
                    "Only a live approval can be withdrawn.",
                    "approval_ref",
                )
            if self._approval_used_quantity(appr.approval_ref) > 0:
                raise ApiError(
                    "approval_not_withdrawable",
                    "An approval with applied settlement quantity cannot be withdrawn; correct or void the settlement first.",
                    "approval_ref",
                )
            appr.status = "withdrawn"
            appr.withdrawn_at = self._now_iso()
            appr.withdrawal_reason = withdrawal_reason
            instr = self.config.instructions.get(appr.instruction_ref)
            if instr is not None and instr.status == "approved":
                instr.status = "withdrawn"
                instr.updated_at = appr.withdrawn_at
            self._log("approval_withdrawn", appr.approval_ref, withdrawal_reason)
            payload = self._approval_payload(appr)
            payload["instruction_status"] = instr.status if instr is not None else None
            return payload
        except ApiError as exc:
            return exc.payload()

    # ----- settlement internals

    def _clone(self) -> "PortfolioBook":
        other = PortfolioBook.__new__(PortfolioBook)
        other.config = MainModel(**self.config.model_dump())
        return other

    def _ensure_position(self, symbol: str, quote_currency: str, asset_class: str) -> Position:
        pos = self.config.positions.get(symbol)
        if pos is not None:
            if pos.quote_currency != quote_currency:
                raise ApiError(
                    "position_key_conflict",
                    "A position already exists for that symbol in another quote currency.",
                    "quote_currency",
                )
            return pos
        pos = Position(
            symbol=symbol,
            quote_currency=quote_currency,
            asset_class=asset_class,
            opening_quantity="0.00000000",
            opening_avg_cost_quote_currency="0.00",
            opening_cost_basis_usd="0.00",
            opened_at=self._now_iso(),
        )
        self.config.positions[symbol] = pos
        return pos

    def _validate_settlement_fields(self, app: SettlementApplication) -> None:
        if not isinstance(app.kind, str) or app.kind not in SETTLEMENT_KINDS:
            raise ApiError("invalid_kind", "kind is outside the closed settlement-kind catalog.", "kind")
        if not isinstance(app.cash_direction, str) or app.cash_direction not in CASH_DIRECTIONS:
            raise ApiError("invalid_cash_direction", "cash_direction must be debit or credit.", "cash_direction")
        for field in ("settlement_ref", "symbol", "quote_currency"):
            self._require_text(getattr(app, field), field)
        trade = parse_date(app.trade_date, "trade_date")
        settle = parse_date(app.settlement_date, "settlement_date")
        if settle < trade:
            raise ApiError("invalid_settlement_date", "settlement_date may not be before trade_date.", "settlement_date")
        if trade.isoformat() > self._desk_date():
            raise ApiError("invalid_trade_date", "trade_date may not be after the current desk date.", "trade_date")
        q = dec(app.settled_quantity, "settled_quantity")
        if q <= 0:
            raise ApiError("invalid_quantity", "settled_quantity must be greater than zero.", "settled_quantity")
        amount = dec(app.cash_amount_usd, "cash_amount_usd")
        if amount <= 0:
            raise ApiError("invalid_amount", "cash_amount_usd must be greater than zero.", "cash_amount_usd")
        if dec(app.fee_usd, "fee_usd") < 0:
            raise ApiError("invalid_amount", "fee_usd may not be negative.", "fee_usd")
        if app.kind == "market_execution":
            if not isinstance(app.approval_ref, str) or not app.approval_ref:
                raise ApiError("approval_ref_required", "A market execution requires the approval_ref it settles.", "approval_ref")
            appr = self.config.approvals.get(app.approval_ref)
            if appr is None:
                raise ApiError("approval_not_found", "No approval exists with that reference.", "approval_ref")
            if appr.decision != "approved":
                raise ApiError("approval_not_approved", "The approval was a refusal and settles nothing.", "approval_ref")
            if self._approval_status(appr) not in ("live", "expired"):
                raise ApiError(
                    "approval_not_dispatchable",
                    "Only a live or expired approval accepts settlement applications.",
                    "approval_ref",
                )
            instr = self.config.instructions.get(appr.instruction_ref)
            if instr is None:
                raise ApiError("instruction_not_found", "The approval's instruction is missing.", "approval_ref")
            if instr.symbol != app.symbol or instr.quote_currency != app.quote_currency:
                raise ApiError(
                    "instrument_mismatch",
                    "The settlement instrument does not match the approved instruction.",
                    "symbol",
                )
            if trade.isoformat() < ny_date_of(appr.decided_at):
                raise ApiError(
                    "invalid_trade_date",
                    "trade_date may not be before the approval's decision date.",
                    "trade_date",
                )
            expected = "debit" if instr.side == "buy" else "credit"
            if app.cash_direction != expected:
                raise ApiError(
                    "direction_mismatch",
                    f"A {instr.side} execution must carry cash_direction {expected}.",
                    "cash_direction",
                )
            if app.price_per_unit is None:
                raise ApiError("price_required", "A market execution requires price_per_unit.", "price_per_unit")
            if dec(app.price_per_unit, "price_per_unit") <= 0:
                raise ApiError("invalid_price", "price_per_unit must be greater than zero.", "price_per_unit")
            app.instruction_ref = instr.instruction_ref
            app.fund_transaction_ref = None
            app.nav_per_unit = None
            app.asset_class = instr.asset_class
        else:
            if not isinstance(app.fund_transaction_ref, str) or not app.fund_transaction_ref.strip():
                raise ApiError("fund_transaction_ref_required", "A fund settlement requires a FundDesk fund_transaction_ref.", "fund_transaction_ref")
            if app.nav_per_unit is None:
                raise ApiError("nav_required", "A fund settlement requires nav_per_unit from FundDesk.", "nav_per_unit")
            if dec(app.nav_per_unit, "nav_per_unit") <= 0:
                raise ApiError("invalid_nav", "nav_per_unit must be greater than zero.", "nav_per_unit")
            expected = "debit" if app.kind == "fund_subscription" else "credit"
            if app.cash_direction != expected:
                raise ApiError(
                    "direction_mismatch",
                    f"A {app.kind} must carry cash_direction {expected}.",
                    "cash_direction",
                )
            fund = None
            for entry in self.config.watchlist.values():
                if entry.symbol == app.symbol and entry.quote_currency == app.quote_currency and entry.asset_class == "fund_unit":
                    fund = entry
                    break
            if fund is None:
                raise ApiError(
                    "instrument_not_on_watchlist",
                    "No fund_unit watchlist entry exists for that symbol and quote currency.",
                    "symbol",
                )
            app.approval_ref = None
            app.instruction_ref = None
            app.execution_ref = None
            app.order_ref = None
            app.price_per_unit = None
            app.asset_class = "fund_unit"

    def _finalize_settlement(self, application_ref: str) -> SettlementApplication:
        app = self.config.settlements[application_ref]
        desk = self._desk_date()
        if app.settlement_date <= desk:
            app.status = "applied"
            app.applied_at = self._now_iso()
        else:
            app.status = "pending_settlement"
            app.applied_at = None
        if app.approval_ref:
            appr = self.config.approvals.get(app.approval_ref)
            if appr is not None and appr.decision == "approved":
                if self._approval_used_quantity(appr.approval_ref) > Decimal(appr.approved_quantity):
                    raise ApiError(
                        "quantity_exceeds_approval",
                        "Cumulative settled quantity for that approval would exceed its approved quantity.",
                        "settled_quantity",
                    )
        as_of = max(desk, app.settlement_date)
        if self._cash_raw(as_of)["balance"] < 0:
            raise ApiError(
                "insufficient_cash",
                "The debit would drive USD cash below zero; the club account may not go negative.",
                "cash_amount_usd",
            )
        pos = self.config.positions.get(app.symbol)
        if app.cash_direction == "credit" and pos is None:
            raise ApiError("insufficient_position", "No settled position exists for that instrument.", "settled_quantity")
        if pos is not None and self._position_raw(pos, as_of)["qty"] < 0:
            raise ApiError("insufficient_position", "The settled quantity would fall below zero.", "settled_quantity")
        return app

    def _settlement_effect(self, app: SettlementApplication) -> dict:
        as_of = max(self._desk_date(), app.settlement_date)
        pos = self.config.positions.get(app.symbol)
        position_after = None
        if pos is not None:
            raw = self._position_raw(pos, as_of)
            position_after = {
                "symbol": pos.symbol,
                "quote_currency": pos.quote_currency,
                "settled_quantity": qty(raw["qty"]),
                "avg_cost_quote_currency": money(raw["avg"]),
                "cost_basis_usd": money(raw["basis"]),
                "last_settlement_ref": raw["last"],
                "status": "open" if raw["qty"] > 0 else "closed",
            }
        return {"cash_after": self._cash_payload(), "position_after": position_after}

    @tool
    def record_settlement(
        self,
        settlement_ref: str,
        kind: str,
        symbol: str,
        quote_currency: str,
        trade_date: str,
        settlement_date: str,
        settled_quantity: str,
        cash_amount_usd: str,
        cash_direction: str,
        fee_usd: Optional[str] = None,
        approval_ref: Optional[str] = None,
        execution_ref: Optional[str] = None,
        order_ref: Optional[str] = None,
        price_per_unit: Optional[str] = None,
        fund_transaction_ref: Optional[str] = None,
        nav_per_unit: Optional[str] = None,
    ) -> dict:
        """Record one SettlementDesk settlement and apply its cash and quantity effect on its settlement date.

        Args:
            settlement_ref: SettlementDesk settlement reference; unique across every version and the
                idempotency key for this call.
            kind: market_execution, fund_subscription or fund_redemption.
            symbol: Instrument symbol the settlement moves, matching the approval or fund_unit entry.
            quote_currency: ISO 4217 quote currency of the instrument.
            trade_date: America/New_York trade date supplied by SettlementDesk; not after the desk date.
            settlement_date: America/New_York date cash and quantity move; never before trade_date; a
                later date is held pending_settlement with no effect until it arrives.
            settled_quantity: Positive decimal-string quantity settled; fund units for fund kinds.
            cash_amount_usd: Positive decimal-string USD cash amount supplied by SettlementDesk; applied
                as given and never recomputed.
            cash_direction: debit or credit; a buy or subscription must debit, a sell or redemption credit.
            fee_usd: Decimal-string USD fee; a cash expense that does not change cost basis. Default 0.00.
            approval_ref: Approved instruction reference settled by a market_execution; omit for fund kinds.
            execution_ref: TradingDesk execution reference for a market_execution; omit for fund kinds.
            order_ref: TradingDesk order reference for a market_execution; omit for fund kinds.
            price_per_unit: Execution price per unit for a market_execution; omit for fund kinds.
            fund_transaction_ref: FundDesk transaction reference for fund kinds; omit for market executions.
            nav_per_unit: FundDesk dated NAV per unit for fund kinds; omit for market executions.

        Returns:
            The application with application_ref, version, computed status and the resulting cash_after and
            position_after blocks; a duplicate settlement_ref, over-approved quantity, wrong direction or a
            debit below zero cash is refused and changes nothing.
        """
        try:
            if not isinstance(settlement_ref, str) or not settlement_ref.strip():
                raise ApiError("invalid_request", "settlement_ref must be a non-blank string.", "settlement_ref")
            if not isinstance(kind, str) or kind not in SETTLEMENT_KINDS:
                raise ApiError("invalid_kind", "kind is outside the closed settlement-kind catalog.", "kind")
            if not isinstance(cash_direction, str) or cash_direction not in CASH_DIRECTIONS:
                raise ApiError("invalid_cash_direction", "cash_direction must be debit or credit.", "cash_direction")
            for existing in self.config.settlements.values():
                if existing.settlement_ref == settlement_ref:
                    raise ApiError(
                        "duplicate_settlement_ref",
                        "A settlement with that reference is already recorded; correct it instead of re-recording.",
                        "settlement_ref",
                    )
            clone = self._clone()
            ref = clone._alloc("app_", "application_seq", clone.config.settlements)
            app = SettlementApplication(
                application_ref=ref,
                settlement_ref=settlement_ref,
                kind=kind if isinstance(kind, str) else "",
                execution_ref=execution_ref,
                order_ref=order_ref,
                approval_ref=approval_ref,
                fund_transaction_ref=fund_transaction_ref,
                symbol=symbol if isinstance(symbol, str) else "",
                quote_currency=quote_currency if isinstance(quote_currency, str) else "",
                trade_date=trade_date if isinstance(trade_date, str) else "",
                settlement_date=settlement_date if isinstance(settlement_date, str) else "",
                settled_quantity=settled_quantity if isinstance(settled_quantity, str) else "",
                price_per_unit=price_per_unit,
                nav_per_unit=nav_per_unit,
                fee_usd=money(dec(fee_usd, "fee_usd")) if fee_usd is not None else "0.00",
                cash_amount_usd=cash_amount_usd if isinstance(cash_amount_usd, str) else "",
                cash_direction=cash_direction if isinstance(cash_direction, str) else "",
                status="pending_settlement",
                version=1,
                recorded_by=OPERATOR,
            )
            clone.config.settlements[ref] = app
            clone._validate_settlement_fields(app)
            if app.cash_direction == "debit":
                clone._ensure_position(app.symbol, app.quote_currency, app.asset_class)
            clone._finalize_settlement(ref)
            effect = clone._settlement_effect(app)
            clone._log("settlement_recorded", ref, f"{kind} {settlement_ref} {app.status}")
            self.config = clone.config
            payload = self._application_payload(self.config.settlements[ref])
            payload.update(effect)
            return payload
        except ApiError as exc:
            return exc.payload()
        except ValidationError as exc:
            return {
                "error": {
                    "code": "invalid_settlement",
                    "message": "The settlement fields are invalid; check kind, cash_direction and the decimal values.",
                }
            }

    @tool
    def correct_settlement(
        self,
        application_ref: str,
        trade_date: Optional[str] = None,
        settlement_date: Optional[str] = None,
        settled_quantity: Optional[str] = None,
        cash_amount_usd: Optional[str] = None,
        fee_usd: Optional[str] = None,
        price_per_unit: Optional[str] = None,
        nav_per_unit: Optional[str] = None,
    ) -> dict:
        """Supersede a settlement version with a corrected version, keeping the original readable.

        Args:
            application_ref: Latest application version to supersede, from get_instruction or the
                record_settlement result.
            trade_date: Replacement America/New_York trade date.
            settlement_date: Replacement America/New_York settlement date, not before the trade date.
            settled_quantity: Replacement positive decimal-string settled quantity.
            cash_amount_usd: Replacement positive decimal-string USD cash amount.
            fee_usd: Replacement decimal-string USD fee.
            price_per_unit: Replacement execution price for a market_execution.
            nav_per_unit: Replacement FundDesk NAV per unit for fund kinds.

        Returns:
            The new version with application_ref, version and supersedes_application_ref, the predecessor
            marked corrected, and the recomputed cash_after and position_after; all settlement gates are
            re-validated with the predecessor's contribution removed.
        """
        try:
            pred = self.config.settlements.get(application_ref) if isinstance(application_ref, str) else None
            if pred is None:
                raise ApiError("application_not_found", "No settlement application exists with that reference.", "application_ref")
            latest = self._chain_latest().get(pred.settlement_ref)
            if latest is None or latest.application_ref != pred.application_ref:
                raise ApiError(
                    "application_not_correctable",
                    "Only the latest version of a settlement can be corrected.",
                    "application_ref",
                )
            if self._app_status(pred) not in ("applied", "pending_settlement"):
                raise ApiError(
                    "application_not_correctable",
                    "Only the latest applied or pending version of a settlement can be corrected.",
                    "application_ref",
                )
            clone = self._clone()
            clone_pred = clone.config.settlements[pred.application_ref]
            clone_pred.status = "corrected"
            candidate = clone_pred.model_dump()
            for field, value in (
                ("trade_date", trade_date),
                ("settlement_date", settlement_date),
                ("settled_quantity", settled_quantity),
                ("cash_amount_usd", cash_amount_usd),
                ("fee_usd", fee_usd),
                ("price_per_unit", price_per_unit),
                ("nav_per_unit", nav_per_unit),
            ):
                if value is not None:
                    candidate[field] = value
            if fee_usd is not None:
                candidate["fee_usd"] = money(dec(fee_usd, "fee_usd"))
            candidate["application_ref"] = clone._alloc("app_", "application_seq", clone.config.settlements)
            candidate["version"] = clone_pred.version + 1
            candidate["supersedes_application_ref"] = clone_pred.application_ref
            candidate["status"] = "pending_settlement"
            candidate["applied_at"] = None
            candidate["voided_at"] = None
            candidate["void_reason"] = None
            new_app = SettlementApplication(**candidate)
            clone.config.settlements[new_app.application_ref] = new_app
            clone._validate_settlement_fields(new_app)
            if new_app.cash_direction == "debit":
                clone._ensure_position(new_app.symbol, new_app.quote_currency, new_app.asset_class)
            clone._finalize_settlement(new_app.application_ref)
            effect = clone._settlement_effect(new_app)
            clone._log("settlement_corrected", new_app.application_ref, pred.application_ref)
            self.config = clone.config
            payload = self._application_payload(self.config.settlements[new_app.application_ref])
            payload["predecessor_status"] = "corrected"
            payload.update(effect)
            return payload
        except ApiError as exc:
            return exc.payload()
        except ValidationError as exc:
            return {
                "error": {
                    "code": "invalid_settlement",
                    "message": "The corrected settlement fields are invalid; check the decimal values.",
                }
            }

    @tool
    def void_settlement(self, application_ref: str, void_reason: str) -> dict:
        """Void a settlement version, reversing its cash and quantity effect while keeping it readable.

        Args:
            application_ref: Latest application version to void, from get_instruction.
            void_reason: Reason recorded on the voided application, such as a duplicate or wrong instruction.

        Returns:
            The voided application with status voided, voided_at, the reason and the recomputed cash_after;
            the approval stays live for a corrected resubmission and a later version cannot be voided.
        """
        try:
            app = self.config.settlements.get(application_ref) if isinstance(application_ref, str) else None
            if app is None:
                raise ApiError("application_not_found", "No settlement application exists with that reference.", "application_ref")
            if not isinstance(void_reason, str) or not void_reason.strip():
                raise ApiError("invalid_request", "void_reason must be a non-blank string.", "void_reason")
            latest = self._chain_latest().get(app.settlement_ref)
            if latest is None or latest.application_ref != app.application_ref:
                raise ApiError(
                    "application_not_voidable",
                    "Only the latest version of a settlement can be voided.",
                    "application_ref",
                )
            if self._app_status(app) not in ("applied", "pending_settlement"):
                raise ApiError(
                    "application_not_voidable",
                    "Only the latest applied or pending version of a settlement can be voided.",
                    "application_ref",
                )
            clone = self._clone()
            target = clone.config.settlements[app.application_ref]
            target.status = "voided"
            target.voided_at = clone._now_iso()
            target.void_reason = void_reason
            as_of = max(clone._desk_date(), target.settlement_date)
            if clone._cash_raw(as_of)["balance"] < 0:
                raise ApiError(
                    "insufficient_cash",
                    "Voiding this credit would drive USD cash below zero.",
                    "application_ref",
                )
            pos = clone.config.positions.get(target.symbol)
            if pos is not None and clone._position_raw(pos, as_of)["qty"] < 0:
                raise ApiError("insufficient_position", "Voiding this debit would drive the settled quantity below zero.", "application_ref")
            effect = clone._settlement_effect(target)
            clone._log("settlement_voided", target.application_ref, void_reason)
            self.config = clone.config
            payload = self._application_payload(self.config.settlements[target.application_ref])
            appr = self.config.approvals.get(target.approval_ref) if target.approval_ref else None
            payload["approval_remaining_committed_cash_usd"] = (
                money(self._approval_remaining_cash(appr)) if appr is not None else "0.00"
            )
            payload.update(effect)
            return payload
        except ApiError as exc:
            return exc.payload()

    @tool
    def get_statement(
        self,
        statement_date: str,
        marks: Optional[List[Dict[str, str]]] = None,
    ) -> dict:
        """Compute the dated portfolio statement for one America/New_York statement date.

        Args:
            statement_date: America/New_York calendar date the statement covers; not after the current
                desk date. Cash movements are only settlements dated on that exact date.
            marks: Optional cited valuations, each an object with symbol, quote_currency, series_ref,
                price_date and close (decimal string) from MarketFeed, or FundDesk NAV for fund_unit.

        Returns:
            opening_cash_usd, the day's cash_movements with every linked instruction, order, execution,
            approval and settlement reference, closing_cash_usd, committed and available cash,
            pending_settlements, dated positions with any supplied mark, and mark_citations.
        """
        try:
            target = parse_date(statement_date, "statement_date").isoformat()
            if target > self._desk_date():
                raise ApiError(
                    "statement_date_in_future",
                    "The statement date may not be after the current desk date.",
                    "statement_date",
                )
            mark_rows: List[dict] = []
            if marks is not None:
                if not isinstance(marks, list):
                    raise ApiError("invalid_marks", "marks must be an array of mark objects.", "marks")
                for mark in marks:
                    if not isinstance(mark, dict):
                        raise ApiError("invalid_marks", "Each mark must be an object.", "marks")
                    for key in ("symbol", "quote_currency", "series_ref", "price_date", "close"):
                        if key not in mark:
                            raise ApiError("invalid_marks", f"Each mark requires {key}.", "marks")
                    for key in ("symbol", "quote_currency", "series_ref"):
                        self._require_text(mark[key], key)
                    price_date = parse_date(mark["price_date"], "price_date").isoformat()
                    close = dec(mark["close"], "close")
                    if close <= 0:
                        raise ApiError("invalid_marks", "A mark close must be greater than zero.", "marks")
                    pos = self.config.positions.get(mark["symbol"])
                    if pos is None or pos.quote_currency != mark["quote_currency"]:
                        raise ApiError(
                            "mark_without_position",
                            "A mark may only value an instrument the club holds.",
                            "marks",
                        )
                    mark_rows.append(
                        {
                            "symbol": mark["symbol"],
                            "quote_currency": mark["quote_currency"],
                            "series_ref": mark["series_ref"],
                            "price_date": price_date,
                            "close": money(close),
                        }
                    )
            opening = Decimal(self.config.cash_account.opening_cash_usd)
            movements: List[dict] = []
            pending: List[dict] = []
            closing = opening
            for app in self._effective_apps():
                amount = Decimal(app.cash_amount_usd)
                if app.settlement_date < target:
                    closing = closing - amount if app.cash_direction == "debit" else closing + amount
            opening_cash = closing
            for app in self._effective_apps():
                if app.settlement_date == target:
                    amount = Decimal(app.cash_amount_usd)
                    closing = closing - amount if app.cash_direction == "debit" else closing + amount
                    movements.append(
                        {
                            "settlement_ref": app.settlement_ref,
                            "application_ref": app.application_ref,
                            "kind": app.kind,
                            "execution_ref": app.execution_ref,
                            "order_ref": app.order_ref,
                            "approval_ref": app.approval_ref,
                            "instruction_ref": app.instruction_ref,
                            "fund_transaction_ref": app.fund_transaction_ref,
                            "cash_direction": app.cash_direction,
                            "amount_usd": money(amount),
                            "fee_usd": app.fee_usd,
                            "symbol": app.symbol,
                            "quote_currency": app.quote_currency,
                            "settled_quantity": app.settled_quantity,
                        }
                    )
                elif app.settlement_date > target:
                    pending.append(
                        {
                            "settlement_ref": app.settlement_ref,
                            "application_ref": app.application_ref,
                            "kind": app.kind,
                            "symbol": app.symbol,
                            "quote_currency": app.quote_currency,
                            "settlement_date": app.settlement_date,
                            "cash_direction": app.cash_direction,
                            "cash_amount_usd": app.cash_amount_usd,
                            "settled_quantity": app.settled_quantity,
                        }
                    )
            cash = self._cash_raw()
            positions: List[dict] = []
            for pos in self.config.positions.values():
                raw = self._position_raw(pos, target)
                if raw["qty"] <= 0:
                    continue
                row = {
                    "symbol": pos.symbol,
                    "quote_currency": pos.quote_currency,
                    "asset_class": pos.asset_class,
                    "settled_quantity": qty(raw["qty"]),
                    "avg_cost_quote_currency": money(raw["avg"]),
                    "cost_basis_usd": money(raw["basis"]),
                    "last_settlement_ref": raw["last"],
                    "status": "open",
                }
                for mark in mark_rows:
                    if mark["symbol"] == pos.symbol and mark["quote_currency"] == pos.quote_currency:
                        close = Decimal(mark["close"])
                        value = raw["qty"] * close
                        row["series_ref"] = mark["series_ref"]
                        row["price_date"] = mark["price_date"]
                        row["close"] = mark["close"]
                        row["market_value"] = money(value)
                        row["unrealized_pl"] = money(value - raw["basis"])
                positions.append(row)
            positions.sort(key=lambda p: (p["symbol"], p["quote_currency"]))
            movements.sort(key=lambda m: (m["settlement_ref"], m["application_ref"]))
            pending.sort(key=lambda p: (p["settlement_date"], p["settlement_ref"]))
            return {
                "statement_date": target,
                "generated_at": self._now_iso(),
                "opening_cash_usd": money(opening_cash),
                "cash_movements": movements,
                "closing_cash_usd": money(closing),
                "committed_cash_usd": money(cash["committed"]),
                "pending_cash_usd": money(cash["pending"]),
                "available_cash_usd": money(closing - cash["committed"] - cash["pending"]),
                "pending_settlements": pending,
                "positions": positions,
                "mark_citations": mark_rows,
            }
        except ApiError as exc:
            return exc.payload()


def _as_model(state: Union[dict, MainModel]) -> MainModel:
    return state if isinstance(state, MainModel) else MainModel(**state)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed and Advance writes."""
    prev = _as_model(before)
    nxt = _as_model(after)
    for entry in nxt.watchlist.values():
        old = prev.watchlist.get(entry.watchlist_entry_ref)
        if old is not None and old.symbol != entry.symbol:
            raise ValueError(
                f"watchlist {entry.watchlist_entry_ref}: symbol would change from {old.symbol} to "
                f"{entry.symbol}; accepted value is the recorded instrument identity {old.symbol}/{old.quote_currency}"
            )
    for key, pos in nxt.positions.items():
        if key != pos.symbol:
            raise ValueError(
                f"position {key}: key must equal the symbol field ({pos.symbol}); "
                "accepted value is one row per symbol"
            )
    for ref, app in nxt.settlements.items():
        if ref != app.application_ref:
            raise ValueError(
                f"settlement {ref}: key must equal application_ref ({app.application_ref}); "
                "accepted value is the application reference as key"
            )
        if app.cash_direction == "debit" and app.symbol not in nxt.positions:
            raise ValueError(
                f"settlement {ref}: symbol {app.symbol} has no position row; "
                "accepted values are symbols already present in /positions"
            )
    if nxt.cash_account.account_ref != prev.cash_account.account_ref:
        raise ValueError(
            f"cash_account: account_ref would change from {prev.cash_account.account_ref}; "
            "the club holds one immutable USD account"
        )


def advance(state: dict, new_time: str) -> dict:
    """Move the desk clock forward and settle any settlement whose date has arrived."""
    model = _as_model(state)
    book = PortfolioBook.__new__(PortfolioBook)
    book.config = model
    book.config.current_time = iso_utc(parse_instant(new_time, "new_time"))
    desk = book._desk_date()
    for app in book._chain_latest().values():
        if app.status in ("voided", "corrected"):
            continue
        if app.settlement_date <= desk and app.status != "applied":
            app.status = "applied"
            app.applied_at = book._now_iso()
        elif app.settlement_date > desk and app.status == "applied":
            app.status = "pending_settlement"
            app.applied_at = None
    return book.config.model_dump()


TOOL_CLASS = PortfolioBook
