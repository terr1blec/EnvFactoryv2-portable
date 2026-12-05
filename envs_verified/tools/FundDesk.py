"""FundDesk — the fund administrator's desk for the Tidewater Investment Club's
balanced fund TICBX.

Simulated money only. Fund transactions are separate from market orders: no
limit price, no partial fill, no execution and no venue. NAVs are struck for the
16:00 America/New_York close of each NYSE business day; under the simulator's
strike adaptation the administrator may publish the current local valuation date
before its close (strike_at records the close, published_at the actual clock),
and a published NAV is priceable immediately. Likewise the register settlement
effect may be recorded before the calendar settlement_date arrives; the
settlement_date itself is never changed by that recording.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

UTC = timezone.utc
NY_OFFSET_HOURS = -4  # America/New_York, EDT, July 2026

NAV_DP = 4
UNIT_DP = 3
CASH_DP = 2

HOLIDAYS_2026 = [
    "2026-01-01",
    "2026-01-19",
    "2026-02-16",
    "2026-04-03",
    "2026-05-25",
    "2026-06-19",
    "2026-07-03",
    "2026-09-07",
    "2026-11-26",
    "2026-12-25",
]

ORDER_KINDS = ["subscription", "redemption"]
ORDER_STATUSES = ["draft", "received", "priced", "cancelled"]
TRANSACTION_STATUSES = ["confirmed", "superseded", "cancelled", "pricing_invalid", "settled"]
NAV_STATUSES = ["published", "restated", "withdrawn"]
CASH_DIRECTIONS = ["debit_club_cash", "credit_club_cash"]
SETTLEMENT_CYCLE_CODES = ["T+1"]
ORDER_CANCELLATION_REASON_CODES = [
    "club_request",
    "duplicate_order",
    "wrong_units",
    "wrong_amount",
    "wrong_kind",
    "wrong_fund",
    "approval_withdrawn_upstream",
    "superseded_by_corrected_order",
]
TRANSACTION_CANCELLATION_REASON_CODES = [
    "club_request",
    "duplicate_order",
    "wrong_units",
    "wrong_amount",
    "wrong_kind",
    "wrong_fund",
    "approval_withdrawn_upstream",
    "nav_withdrawn",
    "superseded_by_corrected_order",
]
EVENT_CODES = [
    "order_drafted",
    "order_updated",
    "order_draft_discarded",
    "order_received",
    "trade_date_rederived",
    "order_cancelled",
    "nav_published",
    "nav_restated",
    "nav_withdrawn",
    "transaction_priced",
    "transaction_repriced",
    "transaction_cancelled",
    "transaction_pricing_invalid",
    "units_settled",
]

FUND_SYMBOL = "TICBX"
ACCOUNT_REF = "TIC-FUND-001"


# ---------------------------------------------------------------------------
# Decimal helpers
# ---------------------------------------------------------------------------

def _q(value: Decimal, dp: int) -> Decimal:
    return value.quantize(Decimal(1).scaleb(-dp), rounding=ROUND_HALF_UP)


def _floor(value: Decimal, dp: int) -> Decimal:
    return value.quantize(Decimal(1).scaleb(-dp), rounding=ROUND_DOWN)


def _dec(value: float) -> Decimal:
    return Decimal(repr(value))


def _f(value: Decimal) -> float:
    return float(value)


_MAX_ABS = 1e15


def _is_finite_number(value) -> bool:
    """True only for a finite JSON number (int or float, never bool) in range."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        as_float = float(value)
    except (OverflowError, ValueError):
        return False
    return math.isfinite(as_float) and abs(as_float) <= _MAX_ABS


# ---------------------------------------------------------------------------
# Calendar helpers
# ---------------------------------------------------------------------------

def _parse_date(text: str) -> date:
    """Parse a strict YYYY-MM-DD calendar date; raise ValueError otherwise."""
    if not isinstance(text, str):
        raise ValueError("date must be a YYYY-MM-DD string")
    parsed = date.fromisoformat(text)
    if parsed.isoformat() != text:
        raise ValueError("date must be an unpadded-free YYYY-MM-DD value")
    return parsed


def _parse_instant(text: str) -> datetime:
    """Parse an ISO-8601 instant and return it as an aware UTC datetime."""
    if not isinstance(text, str):
        raise ValueError("instant must be an ISO-8601 string")
    raw = text.strip()
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    parsed = datetime.fromisoformat(raw)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _fmt_instant(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_business_day(day: date) -> bool:
    if day.weekday() >= 5:
        return False
    return day.isoformat() not in HOLIDAYS_2026


def _next_business_day(day: date) -> date:
    cursor = day + timedelta(days=1)
    while not _is_business_day(cursor):
        cursor = cursor + timedelta(days=1)
    return cursor


def _cut_off_instant(day: date) -> datetime:
    """The 16:00 America/New_York close of `day`, as a UTC instant."""
    local = datetime(day.year, day.month, day.day, 16, 0, 0, tzinfo=timezone(timedelta(hours=NY_OFFSET_HOURS)))
    return local.astimezone(UTC)


def _derive_trade_date(received_at: datetime) -> date:
    """First NYSE valuation date whose 16:00 ET cut-off has not passed."""
    local = received_at.astimezone(timezone(timedelta(hours=NY_OFFSET_HOURS)))
    candidate = local.date()
    if not _is_business_day(candidate) or local >= _cut_off_instant(candidate).astimezone(
        timezone(timedelta(hours=NY_OFFSET_HOURS))
    ):
        candidate = candidate + timedelta(days=1)
        while not _is_business_day(candidate):
            candidate = candidate + timedelta(days=1)
    return candidate


def _business_days_between(start: date, end: date) -> List[date]:
    out: List[date] = []
    cursor = start
    while cursor <= end:
        if _is_business_day(cursor):
            out.append(cursor)
        cursor = cursor + timedelta(days=1)
    return out


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------

class Fund(BaseModel):
    fund_symbol: str = Field(description="Five-letter fund code, TICBX.")
    fund_name: str = Field(description="Tidewater Balanced Fund.")
    quote_currency: str = Field(description="USD; the fund's base, pricing and cash currency.")
    asset_class: str = Field(description="fund_unit.")
    nav_precision: int = Field(description="Decimal places stored for NAV per unit.")
    unit_precision: int = Field(description="Decimal places stored for fund units.")
    cash_precision: int = Field(description="Decimal places stored for USD cash.")
    valuation_frequency: str = Field(description="daily_business_day.")
    cut_off_local: str = Field(description="16:00 in time_zone.")
    time_zone: str = Field(description="America/New_York.")
    settlement_cycle_code: str = Field(description="T+1.")
    redemption_payment_limit_days: int = Field(description="Redemption proceeds due within 7 days.")
    fee_policy: str = Field(description="no_load.")
    inception_date: str = Field(description="2024-01-02.")
    status: Literal["active", "closed_to_new", "closed"] = Field(description="Fund status.")
    created_at: str = Field(description="Creation instant, UTC.")
    updated_at: str = Field(description="Last change instant, UTC.")


class FundAccount(BaseModel):
    account_ref: str = Field(description="The club's fund shareholder account.")
    holder_name: str = Field(description="Tidewater Investment Club.")
    fund_symbol: str = Field(description="TICBX.")
    quote_currency: str = Field(description="USD.")
    settled_units: float = Field(ge=0, description="Registered units, 3 dp.")
    pending_subscription_units: float = Field(ge=0, description="Priced subscription units awaiting settlement.")
    pending_redemption_units: float = Field(ge=0, description="Priced redemption units awaiting settlement.")
    available_units: float = Field(ge=0, description="settled_units minus pending_redemption_units.")
    last_transaction_ref: Optional[str] = Field(default=None, description="Most recent transaction to move the register.")
    updated_at: str = Field(description="Last register movement, UTC.")


class NavPublication(BaseModel):
    nav_ref: str = Field(description="NAV-TICBX-YYYYMMDD-<version>.")
    fund_symbol: str = Field(description="TICBX.")
    quote_currency: str = Field(description="USD.")
    valuation_date: str = Field(description="Valuation date, YYYY-MM-DD.")
    nav_per_unit: float = Field(description="NAV per unit, 4 dp.")
    prior_nav_per_unit: Optional[float] = Field(default=None, description="Prior live NAV per unit, 4 dp.")
    change_per_unit: Optional[float] = Field(default=None, description="Change per unit, 4 dp.")
    change_percent: Optional[float] = Field(default=None, description="Change percent, 4 dp.")
    total_net_assets_usd: float = Field(description="Fund net assets, USD, 2 dp.")
    units_outstanding: float = Field(description="Fund units outstanding, 3 dp.")
    strike_at: str = Field(description="valuation_date 16:00 America/New_York, UTC.")
    published_at: str = Field(description="Actual publication instant, UTC.")
    source: str = Field(description="administrator.")
    status: Literal["published", "restated", "withdrawn"] = Field(description="Version status.")
    version: int = Field(ge=1, description="Version within the valuation date.")
    supersedes_nav_ref: Optional[str] = Field(default=None, description="Replaced version, if any.")
    superseded_by_nav_ref: Optional[str] = Field(default=None, description="Replacing version, if any.")
    restatement_reason: Optional[str] = Field(default=None, description="Required on a restated version.")
    withdrawal_reason: Optional[str] = Field(default=None, description="Required on a withdrawn version.")
    materiality_flag: Optional[Literal["at_or_above_half_percent", "below_half_percent"]] = Field(
        default=None, description="Informational restatement materiality."
    )
    published_by: str = Field(description="Actor that published the version.")


class FundOrder(BaseModel):
    order_ref: str = Field(description="FO-YYYYMMDD-NNNN.")
    kind: Literal["subscription", "redemption"] = Field(description="subscription or redemption.")
    fund_symbol: str = Field(description="TICBX.")
    quote_currency: str = Field(description="USD.")
    account_ref: str = Field(description="The club's fund shareholder account.")
    approval_ref: Optional[str] = Field(default=None, description="PortfolioBook approved instruction reference.")
    requested_units: Optional[float] = Field(default=None, description="Units requested, 3 dp.")
    requested_amount_usd: Optional[float] = Field(default=None, description="USD amount requested, 2 dp.")
    received_at: Optional[str] = Field(default=None, description="Receipt instant, UTC.")
    cut_off_at: Optional[str] = Field(default=None, description="trade_date 16:00 America/New_York, UTC.")
    trade_date: Optional[str] = Field(default=None, description="Derived trade date, YYYY-MM-DD.")
    status: Literal["draft", "received", "priced", "cancelled"] = Field(description="Order status.")
    nav_ref: Optional[str] = Field(default=None, description="NAV used to price the order.")
    fund_transaction_ref: Optional[str] = Field(default=None, description="Transaction issued from the order.")
    note: Optional[str] = Field(default=None, description="Free-form note.")
    cancellation_reason_code: Optional[str] = Field(default=None, description="Closed cancellation reason code.")
    cancelled_at: Optional[str] = Field(default=None, description="Cancellation instant, UTC.")
    version: int = Field(ge=1, description="Order version.")
    created_at: str = Field(description="Creation instant, UTC.")
    updated_at: str = Field(description="Last accepted change, UTC.")


class FundTransaction(BaseModel):
    fund_transaction_ref: str = Field(description="FT-YYYYMMDD-NNNN; stable across repricings.")
    version: int = Field(ge=1, description="Version within the reference.")
    order_ref: str = Field(description="Originating FundOrder.")
    kind: Literal["subscription", "redemption"] = Field(description="subscription or redemption.")
    fund_symbol: str = Field(description="TICBX.")
    quote_currency: str = Field(description="USD.")
    account_ref: str = Field(description="The club's fund shareholder account.")
    approval_ref: Optional[str] = Field(default=None, description="Approved instruction reference copied from the order.")
    trade_date: str = Field(description="Trade date, YYYY-MM-DD.")
    nav_ref: str = Field(description="NAV version used to price this version.")
    nav_date: str = Field(description="valuation_date of nav_ref.")
    nav_per_unit: float = Field(description="NAV per unit, 4 dp.")
    units: float = Field(description="Transaction units, 3 dp.")
    gross_cash_usd: float = Field(description="USD 2 dp.")
    fee_usd: float = Field(description="USD 2 dp, 0.00 under no_load.")
    net_cash_usd: float = Field(description="USD 2 dp.")
    cash_direction: Literal["debit_club_cash", "credit_club_cash"] = Field(description="Cash direction.")
    settlement_cycle_code: str = Field(description="T+1.")
    settlement_date: str = Field(description="Next NYSE business day after trade_date.")
    status: Literal["confirmed", "superseded", "cancelled", "pricing_invalid", "settled"] = Field(
        description="Transaction version status."
    )
    basis: Literal["amount", "units"] = Field(description="Pricing basis of the order.")
    supersedes_version: Optional[int] = Field(default=None, description="Replaced version.")
    repricing_reason: Optional[str] = Field(default=None, description="Required on a repriced version.")
    pricing_basis_nav_ref: Optional[str] = Field(default=None, description="NAV reference the reprice was based on.")
    cancellation_reason_code: Optional[str] = Field(default=None, description="Closed cancellation reason code.")
    priced_at: str = Field(description="Pricing instant, UTC.")
    priced_by: str = Field(description="Actor that priced the version.")
    handed_off_at: Optional[str] = Field(default=None, description="Handoff instant, UTC.")
    settled_at: Optional[str] = Field(default=None, description="Register settlement instant, UTC.")
    settlement_ref: Optional[str] = Field(default=None, description="SettlementDesk settlement reference.")


class FundOrderEvent(BaseModel):
    event_ref: str = Field(description="EVT-NNNNNN.")
    subject_type: Literal["fund", "nav", "order", "transaction", "account"] = Field(description="Subject kind.")
    subject_ref: str = Field(description="Identifier of the subject record.")
    event_code: str = Field(description="Closed event code.")
    at: str = Field(description="Event instant, UTC.")
    actor: str = Field(description="Actor that produced the event.")
    note: Optional[str] = Field(default=None, description="Optional event note.")
    version_after: int = Field(ge=1, description="Subject version after the event.")


class DiscardedDraft(BaseModel):
    order_ref: str = Field(description="Retired draft reference; never lodged.")
    discarded_at: str = Field(description="Discard instant, UTC.")


class MainModel(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Current instant, ISO-8601 UTC.")
    operator: str = Field(default="fund_administrator", description="The signed-in fund administrator.")
    funds: Dict[str, Fund] = Field(default_factory=dict, description="Funds by symbol.")
    accounts: Dict[str, FundAccount] = Field(default_factory=dict, description="Shareholder register by account_ref.")
    nav_publications: Dict[str, NavPublication] = Field(default_factory=dict, description="NAV versions by nav_ref.")
    fund_orders: Dict[str, FundOrder] = Field(default_factory=dict, description="Orders by order_ref.")
    fund_transactions: Dict[str, FundTransaction] = Field(
        default_factory=dict, description="Transaction versions by '<ref>#<version>'."
    )
    events: List[FundOrderEvent] = Field(default_factory=list, description="Append-only event trail.")
    discarded_drafts: Dict[str, DiscardedDraft] = Field(default_factory=dict, description="Retired never-lodged drafts.")
    order_seq: int = Field(default=0, ge=0, description="Order id counter.")
    transaction_seq: int = Field(default=0, ge=0, description="Transaction id counter.")
    event_seq: int = Field(default=0, ge=0, description="Event id counter.")


DATABASE_SCHEMA = [Fund, FundAccount, NavPublication, FundOrder, FundTransaction, FundOrderEvent, DiscardedDraft, MainModel]

AUTHORING_POLICY = {
    "seed": ["/funds", "/accounts", "/nav_publications", "/current_time"],
    "advance": [],
    "protected": [
        "/fund_orders",
        "/fund_transactions",
        "/events",
        "/discarded_drafts",
        "/order_seq",
        "/transaction_seq",
        "/event_seq",
    ],
    "collections": {
        "/funds": {"key": "fund_symbol"},
        "/accounts": {"key": "account_ref"},
        "/nav_publications": {"key": "nav_ref"},
    },
}


# ---------------------------------------------------------------------------
# Opening fixtures
# ---------------------------------------------------------------------------

def _opening_navs() -> Dict[str, NavPublication]:
    rows = [
        ("2026-07-13", "25.1904", "24.9811", "46415841.65", "1842600.421", "2026-07-13T20:04:11Z"),
        ("2026-07-14", "25.2288", "25.1904", "46486597.50", "1842600.421", "2026-07-14T20:03:52Z"),
        ("2026-07-15", "25.2011", "25.2288", "46435557.47", "1842600.421", "2026-07-15T20:05:07Z"),
        ("2026-07-16", "25.2457", "25.2011", "46517737.45", "1842600.421", "2026-07-16T20:04:38Z"),
        ("2026-07-17", "25.2786", "25.2457", "46578359.00", "1842600.421", "2026-07-17T20:04:31Z"),
    ]
    out: Dict[str, NavPublication] = {}
    for valuation_date, nav, prior, net_assets, units, published_at in rows:
        day = _parse_date(valuation_date)
        nav_d = Decimal(nav)
        prior_d = Decimal(prior) if prior else None
        change = _q(nav_d - prior_d, NAV_DP) if prior_d is not None else None
        pct = _q(change / prior_d * Decimal(100), NAV_DP) if prior_d is not None and change is not None else None
        nav_ref = "NAV-TICBX-" + valuation_date.replace("-", "") + "-1"
        out[nav_ref] = NavPublication(
            nav_ref=nav_ref,
            fund_symbol=FUND_SYMBOL,
            quote_currency="USD",
            valuation_date=valuation_date,
            nav_per_unit=_f(nav_d),
            prior_nav_per_unit=_f(prior_d) if prior_d is not None else None,
            change_per_unit=_f(change) if change is not None else None,
            change_percent=_f(pct) if pct is not None else None,
            total_net_assets_usd=float(net_assets),
            units_outstanding=float(units),
            strike_at=_fmt_instant(_cut_off_instant(day)),
            published_at=published_at,
            source="administrator",
            status="published",
            version=1,
            published_by="fund_administrator",
        )
    return out


def _opening_state() -> dict:
    return {
        "current_time": "2026-07-20T14:00:00+00:00",
        "operator": "fund_administrator",
        "funds": {
            FUND_SYMBOL: Fund(
                fund_symbol=FUND_SYMBOL,
                fund_name="Tidewater Balanced Fund",
                quote_currency="USD",
                asset_class="fund_unit",
                nav_precision=NAV_DP,
                unit_precision=UNIT_DP,
                cash_precision=CASH_DP,
                valuation_frequency="daily_business_day",
                cut_off_local="16:00",
                time_zone="America/New_York",
                settlement_cycle_code="T+1",
                redemption_payment_limit_days=7,
                fee_policy="no_load",
                inception_date="2024-01-02",
                status="active",
                created_at="2024-01-02T15:00:00Z",
                updated_at="2024-01-02T15:00:00Z",
            )
        },
        "accounts": {
            ACCOUNT_REF: FundAccount(
                account_ref=ACCOUNT_REF,
                holder_name="Tidewater Investment Club",
                fund_symbol=FUND_SYMBOL,
                quote_currency="USD",
                settled_units=0.0,
                pending_subscription_units=0.0,
                pending_redemption_units=0.0,
                available_units=0.0,
                last_transaction_ref=None,
                updated_at="2026-07-20T14:00:00Z",
            )
        },
        "nav_publications": _opening_navs(),
        "fund_orders": {},
        "fund_transactions": {},
        "events": [],
        "discarded_drafts": {},
        "order_seq": 0,
        "transaction_seq": 0,
        "event_seq": 0,
    }


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring; host owns path permissions."""
    funds = after.get("funds") or {}
    accounts = after.get("accounts") or {}
    navs = after.get("nav_publications") or {}

    for account_ref, account in accounts.items():
        if account.get("account_ref") != account_ref:
            raise ValueError(
                f"account {account_ref}: account_ref field must equal its key {account_ref!r}"
            )
        if account.get("fund_symbol") not in funds:
            raise ValueError(
                f"account {account_ref}: fund_symbol {account.get('fund_symbol')!r} must be one of "
                f"{sorted(funds)}"
            )
        settled = Decimal(str(account.get("settled_units", 0)))
        pending_red = Decimal(str(account.get("pending_redemption_units", 0)))
        expected = settled - pending_red
        if expected < 0:
            raise ValueError(
                f"account {account_ref}: pending_redemption_units {pending_red} must not exceed "
                f"settled_units {settled}"
            )
        if Decimal(str(account.get("available_units", 0))) != expected:
            raise ValueError(
                f"account {account_ref}: available_units must equal settled_units minus "
                f"pending_redemption_units ({expected})"
            )

    live_by_date: Dict[str, str] = {}
    for nav_ref, nav in navs.items():
        if nav.get("nav_ref") != nav_ref:
            raise ValueError(f"nav {nav_ref}: nav_ref field must equal its key {nav_ref!r}")
        if nav.get("fund_symbol") not in funds:
            raise ValueError(
                f"nav {nav_ref}: fund_symbol {nav.get('fund_symbol')!r} must be one of {sorted(funds)}"
            )
        nav_value = Decimal(str(nav.get("nav_per_unit")))
        if nav_value <= 0:
            raise ValueError(f"nav {nav_ref}: nav_per_unit must be positive")
        assets = Decimal(str(nav.get("total_net_assets_usd")))
        units = Decimal(str(nav.get("units_outstanding")))
        if units <= 0:
            raise ValueError(f"nav {nav_ref}: units_outstanding must be positive")
        if _q(assets / units, NAV_DP) != _q(nav_value, NAV_DP):
            raise ValueError(
                f"nav {nav_ref}: nav_per_unit {nav_value} must equal total_net_assets_usd / "
                f"units_outstanding rounded to {NAV_DP} dp ({_q(assets / units, NAV_DP)})"
            )
        is_current = not nav.get("superseded_by_nav_ref")
        if is_current:
            valuation_date = nav.get("valuation_date")
            if valuation_date in live_by_date:
                raise ValueError(
                    f"nav {nav_ref}: valuation_date {valuation_date} already has current version "
                    f"{live_by_date[valuation_date]}; exactly one live NAV per valuation date"
                )
            live_by_date[valuation_date] = nav_ref
            if nav.get("status") not in ("published", "restated", "withdrawn"):
                raise ValueError(
                    f"nav {nav_ref}: current version status must be published, restated or withdrawn"
                )

    for nav_ref, nav in navs.items():
        prior_ref = nav.get("supersedes_nav_ref")
        if prior_ref:
            if prior_ref not in navs:
                raise ValueError(f"nav {nav_ref}: supersedes_nav_ref {prior_ref!r} does not resolve")
            if navs[prior_ref].get("superseded_by_nav_ref") != nav_ref:
                raise ValueError(
                    f"nav {nav_ref}: supersedes {prior_ref} but that version's "
                    f"superseded_by_nav_ref is {navs[prior_ref].get('superseded_by_nav_ref')!r}"
                )
            if navs[prior_ref].get("valuation_date") != nav.get("valuation_date"):
                raise ValueError(
                    f"nav {nav_ref}: a restatement must keep valuation_date "
                    f"{navs[prior_ref].get('valuation_date')}"
                )

    for order_ref, order in (after.get("fund_orders") or {}).items():
        if order.get("order_ref") != order_ref:
            raise ValueError(f"order {order_ref}: order_ref field must equal its key {order_ref!r}")
        units = order.get("requested_units")
        amount = order.get("requested_amount_usd")
        if (units is None) == (amount is None):
            raise ValueError(
                f"order {order_ref}: exactly one of requested_units / requested_amount_usd must be set"
            )
        if order.get("kind") == "redemption" and units is None:
            raise ValueError(f"order {order_ref}: a redemption requires requested_units")

    for key, txn in (after.get("fund_transactions") or {}).items():
        expected_key = f"{txn.get('fund_transaction_ref')}#{txn.get('version')}"
        if key != expected_key:
            raise ValueError(f"transaction {key}: must be keyed as '<ref>#<version>' ({expected_key})")
        if txn.get("order_ref") not in (after.get("fund_orders") or {}):
            raise ValueError(
                f"transaction {key}: order_ref {txn.get('order_ref')!r} must be an existing order"
            )
        nav_ref = txn.get("nav_ref")
        if nav_ref not in navs:
            raise ValueError(f"transaction {key}: nav_ref {nav_ref!r} does not resolve")
        if navs[nav_ref].get("valuation_date") != txn.get("trade_date"):
            raise ValueError(
                f"transaction {key}: trade_date {txn.get('trade_date')} must equal nav_ref "
                f"valuation_date {navs[nav_ref].get('valuation_date')}"
            )


class FundDesk:
    """FundDesk environment for the Tidewater Investment Club balanced fund TICBX."""

    def __init__(self, config: dict):
        if not config:
            config = _opening_state()
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _now_str(self) -> str:
        return _fmt_instant(self._now())

    def _err(self, code: str, message: str, field: Optional[str] = None) -> dict:
        error = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        return {"error": error}

    def _next_event_ref(self) -> str:
        self.config.event_seq += 1
        return "EVT-%06d" % self.config.event_seq

    def _event(
        self,
        subject_type: str,
        subject_ref: str,
        event_code: str,
        version_after: int,
        note: Optional[str] = None,
        at: Optional[str] = None,
    ) -> None:
        self.config.events.append(
            FundOrderEvent(
                event_ref=self._next_event_ref(),
                subject_type=subject_type,
                subject_ref=subject_ref,
                event_code=event_code,
                at=at or self._now_str(),
                actor=self.config.operator,
                note=note,
                version_after=version_after,
            )
        )

    def _allocate_order_ref(self, trade_day: Optional[date] = None) -> str:
        day = trade_day or self._now().date()
        taken = set(self.config.fund_orders) | set(self.config.discarded_drafts)
        while True:
            self.config.order_seq += 1
            candidate = "FO-%s-%04d" % (day.strftime("%Y%m%d"), self.config.order_seq)
            if candidate not in taken:
                return candidate

    def _allocate_transaction_ref(self, trade_day: date) -> str:
        taken = {t.fund_transaction_ref for t in self.config.fund_transactions.values()}
        while True:
            self.config.transaction_seq += 1
            candidate = "FT-%s-%04d" % (trade_day.strftime("%Y%m%d"), self.config.transaction_seq)
            if candidate not in taken:
                return candidate

    def _fund(self, fund_symbol: str) -> Optional[Fund]:
        return self.config.funds.get(fund_symbol)

    def _account(self, account_ref: str, fund_symbol: str) -> Optional[FundAccount]:
        account = self.config.accounts.get(account_ref)
        if account is None or account.fund_symbol != fund_symbol:
            return None
        return account

    def _recompute_available(self, account: FundAccount) -> None:
        available = _q(Decimal(repr(account.settled_units)) - Decimal(repr(account.pending_redemption_units)), UNIT_DP)
        account.available_units = _f(max(available, Decimal("0")))

    def _current_nav_for_date(self, valuation_date: str) -> Optional[NavPublication]:
        for nav in self.config.nav_publications.values():
            if nav.valuation_date == valuation_date and nav.superseded_by_nav_ref is None:
                return nav
        return None

    def _latest_live_nav(self, fund_symbol: str) -> Optional[NavPublication]:
        best: Optional[NavPublication] = None
        for nav in self.config.nav_publications.values():
            if nav.fund_symbol != fund_symbol or nav.superseded_by_nav_ref is not None:
                continue
            if nav.status == "withdrawn":
                continue
            if best is None or nav.valuation_date > best.valuation_date:
                best = nav
        return best

    def _prior_live_nav(self, fund_symbol: str, valuation_date: str) -> Optional[NavPublication]:
        best: Optional[NavPublication] = None
        for nav in self.config.nav_publications.values():
            if nav.fund_symbol != fund_symbol or nav.superseded_by_nav_ref is not None:
                continue
            if nav.valuation_date >= valuation_date:
                continue
            if best is None or nav.valuation_date > best.valuation_date:
                best = nav
        return best

    def _versions(self, transaction_ref: str) -> List[FundTransaction]:
        rows = [t for t in self.config.fund_transactions.values() if t.fund_transaction_ref == transaction_ref]
        rows.sort(key=lambda t: t.version)
        return rows

    def _live_transaction(self, transaction_ref: str) -> Optional[FundTransaction]:
        rows = self._versions(transaction_ref)
        if not rows:
            return None
        live = rows[-1]
        if live.status == "superseded":
            return None
        return live

    def _txn_key(self, transaction_ref: str, version: int) -> str:
        return "%s#%d" % (transaction_ref, version)

    def _txn_payload(self, txn: FundTransaction) -> dict:
        return {
            "fund_transaction_ref": txn.fund_transaction_ref,
            "version": txn.version,
            "order_ref": txn.order_ref,
            "kind": txn.kind,
            "fund_symbol": txn.fund_symbol,
            "quote_currency": txn.quote_currency,
            "account_ref": txn.account_ref,
            "approval_ref": txn.approval_ref,
            "trade_date": txn.trade_date,
            "nav_ref": txn.nav_ref,
            "nav_date": txn.nav_date,
            "nav_per_unit": txn.nav_per_unit,
            "units": txn.units,
            "gross_cash_usd": txn.gross_cash_usd,
            "fee_usd": txn.fee_usd,
            "net_cash_usd": txn.net_cash_usd,
            "cash_direction": txn.cash_direction,
            "settlement_cycle_code": txn.settlement_cycle_code,
            "settlement_date": txn.settlement_date,
            "status": txn.status,
            "supersedes_version": txn.supersedes_version,
            "repricing_reason": txn.repricing_reason,
            "pricing_basis_nav_ref": txn.pricing_basis_nav_ref,
            "cancellation_reason_code": txn.cancellation_reason_code,
            "priced_at": txn.priced_at,
            "settled_at": txn.settled_at,
            "settlement_ref": txn.settlement_ref,
        }

    def _account_payload(self, account: FundAccount) -> dict:
        return {
            "settled_units": account.settled_units,
            "pending_subscription_units": account.pending_subscription_units,
            "pending_redemption_units": account.pending_redemption_units,
            "available_units": account.available_units,
        }

    def _order_payload(self, order: FundOrder) -> dict:
        return {
            "order_ref": order.order_ref,
            "kind": order.kind,
            "fund_symbol": order.fund_symbol,
            "quote_currency": order.quote_currency,
            "account_ref": order.account_ref,
            "approval_ref": order.approval_ref,
            "requested_units": order.requested_units,
            "requested_amount_usd": order.requested_amount_usd,
            "received_at": order.received_at,
            "cut_off_at": order.cut_off_at,
            "trade_date": order.trade_date,
            "status": order.status,
            "nav_ref": order.nav_ref,
            "fund_transaction_ref": order.fund_transaction_ref,
            "cancellation_reason_code": order.cancellation_reason_code,
            "cancelled_at": order.cancelled_at,
            "version": order.version,
            "created_at": order.created_at,
            "updated_at": order.updated_at,
        }

    def _has_precision(self, value: float, dp: int) -> bool:
        exponent = _dec(value).normalize().as_tuple().exponent
        if not isinstance(exponent, int):
            return True
        return -exponent <= dp

    def _nav_payload(self, nav: NavPublication) -> dict:
        return {
            "nav_ref": nav.nav_ref,
            "fund_symbol": nav.fund_symbol,
            "quote_currency": nav.quote_currency,
            "valuation_date": nav.valuation_date,
            "nav_per_unit": nav.nav_per_unit,
            "prior_nav_per_unit": nav.prior_nav_per_unit,
            "change_per_unit": nav.change_per_unit,
            "change_percent": nav.change_percent,
            "total_net_assets_usd": nav.total_net_assets_usd,
            "units_outstanding": nav.units_outstanding,
            "strike_at": nav.strike_at,
            "published_at": nav.published_at,
            "source": nav.source,
            "status": nav.status,
            "version": nav.version,
            "supersedes_nav_ref": nav.supersedes_nav_ref,
            "superseded_by_nav_ref": nav.superseded_by_nav_ref,
            "restatement_reason": nav.restatement_reason,
            "withdrawal_reason": nav.withdrawal_reason,
            "materiality_flag": nav.materiality_flag,
        }

    # -- reference and discovery reads --------------------------------------

    @tool
    def get_reference_data(self, calendar_year: Optional[int] = None) -> dict:
        """Return FundDesk's closed catalogs, fund conventions and the current local clock.

        Args:
            calendar_year: Four-digit year whose NYSE valuation dates and holidays to list;
                defaults to the local year of the current instant (2026).

        Returns:
            success with the current UTC and America/New_York instants, the day's cut-off,
            the closed status/reason/event code catalogs, precision rules and the year's
            holidays and valuation dates. Error code invalid_parameter for a bad year.
        """
        now = self._now()
        local = now.astimezone(timezone(timedelta(hours=NY_OFFSET_HOURS)))
        year = calendar_year if calendar_year is not None else local.year
        if not isinstance(year, int) or isinstance(year, bool) or not (1900 <= year <= 2999):
            return self._err("invalid_parameter", "calendar_year must be a four-digit year", "calendar_year")
        local_day = local.date()
        holidays = [h for h in HOLIDAYS_2026 if h.startswith(str(year))]
        valuation_dates: List[str] = []
        cursor = date(year, 1, 1)
        end = date(year, 12, 31)
        while cursor <= end:
            if _is_business_day(cursor):
                valuation_dates.append(cursor.isoformat())
            cursor = cursor + timedelta(days=1)
        next_business = _next_business_day(local_day) if _is_business_day(local_day) else _derive_trade_date(now)
        return {
            "success": True,
            "current_time_utc": _fmt_instant(now),
            "local_time": local.isoformat(),
            "time_zone": "America/New_York",
            "local_date": local_day.isoformat(),
            "is_business_day": _is_business_day(local_day),
            "cut_off_at": _fmt_instant(_cut_off_instant(local_day)),
            "cut_off_local": "16:00",
            "next_valuation_date": next_business.isoformat(),
            "order_kinds": ORDER_KINDS,
            "order_statuses": ORDER_STATUSES,
            "transaction_statuses": TRANSACTION_STATUSES,
            "nav_statuses": NAV_STATUSES,
            "cash_directions": CASH_DIRECTIONS,
            "settlement_cycle_codes": SETTLEMENT_CYCLE_CODES,
            "order_cancellation_reason_codes": ORDER_CANCELLATION_REASON_CODES,
            "transaction_cancellation_reason_codes": TRANSACTION_CANCELLATION_REASON_CODES,
            "event_codes": EVENT_CODES,
            "fee_policy": "no_load",
            "precisions": {"nav_per_unit": NAV_DP, "units": UNIT_DP, "cash_usd": CASH_DP},
            "redemption_payment_limit_days": 7,
            "calendar_year": year,
            "holidays": holidays,
            "valuation_dates": valuation_dates,
            "strike_adaptation": (
                "The desk may publish the current local valuation date before its 16:00 close: "
                "strike_at records the close and published_at the actual clock, and the published "
                "NAV is priceable immediately."
            ),
            "settlement_adaptation": (
                "The register settlement effect may be recorded before the calendar settlement_date "
                "arrives; settlement_date is never changed by that recording."
            ),
        }

    @tool
    def list_funds(self, fund_symbol: Optional[str] = None, quote_currency: Optional[str] = None) -> dict:
        """List the funds this desk administers with their conventions and NAV coverage.

        Args:
            fund_symbol: Five-letter fund code to filter on, e.g. `TICBX`; omitted returns all funds.
            quote_currency: Quote currency filter; only `USD` exists for this fund.

        Returns:
            success with `items` (fund conventions, status, first and latest live valuation date,
            latest live NAV summary) and `total`. An unknown filter value yields an empty `items`.
        """
        items: List[dict] = []
        for symbol in sorted(self.config.funds):
            fund = self.config.funds[symbol]
            if fund_symbol is not None and fund.fund_symbol != fund_symbol:
                continue
            if quote_currency is not None and fund.quote_currency != quote_currency:
                continue
            live = [
                n for n in self.config.nav_publications.values()
                if n.fund_symbol == symbol and n.superseded_by_nav_ref is None and n.status != "withdrawn"
            ]
            dates = sorted(n.valuation_date for n in live)
            latest = self._latest_live_nav(symbol)
            items.append({
                "fund_symbol": fund.fund_symbol,
                "fund_name": fund.fund_name,
                "quote_currency": fund.quote_currency,
                "asset_class": fund.asset_class,
                "status": fund.status,
                "nav_precision": fund.nav_precision,
                "unit_precision": fund.unit_precision,
                "cash_precision": fund.cash_precision,
                "valuation_frequency": fund.valuation_frequency,
                "cut_off_local": fund.cut_off_local,
                "time_zone": fund.time_zone,
                "settlement_cycle_code": fund.settlement_cycle_code,
                "redemption_payment_limit_days": fund.redemption_payment_limit_days,
                "fee_policy": fund.fee_policy,
                "inception_date": fund.inception_date,
                "first_valuation_date": dates[0] if dates else None,
                "latest_valuation_date": dates[-1] if dates else None,
                "latest_nav": None if latest is None else {
                    "nav_ref": latest.nav_ref,
                    "valuation_date": latest.valuation_date,
                    "nav_per_unit": latest.nav_per_unit,
                    "status": latest.status,
                },
            })
        return {"success": True, "items": items, "total": len(items)}

    @tool
    def list_nav_publications(
        self,
        fund_symbol: str,
        from_date: str,
        to_date: str,
        include_superseded: Optional[bool] = None,
    ) -> dict:
        """Read dated NAVs for a valuation-date window, plus the dates still missing one.

        Args:
            fund_symbol: Fund code from list_funds, `TICBX`.
            from_date: First valuation date of the window, `YYYY-MM-DD`.
            to_date: Last valuation date of the window, `YYYY-MM-DD`, inclusive.
            include_superseded: When true, also return retired versions and the full version
                chain for a single-date lookup; defaults to false.

        Returns:
            success with `items` (current NAVs ascending: nav_ref, valuation date, NAV per unit,
            prior, change, net assets, units outstanding, strike and publication instants, status,
            version), `superseded_items`, `missing_valuation_dates` and `total`. Error code
            invalid_parameter for a bad window or unknown fund.
        """
        fund = self._fund(fund_symbol)
        if fund is None:
            return self._err("fund_not_found", "no fund exists with that fund_symbol", "fund_symbol")
        try:
            start = _parse_date(from_date)
        except (ValueError, TypeError):
            return self._err("invalid_parameter", "from_date must be a calendar date in YYYY-MM-DD form", "from_date")
        try:
            end = _parse_date(to_date)
        except (ValueError, TypeError):
            return self._err("invalid_parameter", "to_date must be a calendar date in YYYY-MM-DD form", "to_date")
        if start > end:
            return self._err("invalid_parameter", "from_date must not be later than to_date", "from_date")
        if (end - start).days > 366:
            return self._err("invalid_parameter", "the window must not exceed 366 days", "to_date")
        with_superseded = bool(include_superseded)
        rows = [n for n in self.config.nav_publications.values() if n.fund_symbol == fund_symbol]
        items = [
            n for n in rows
            if n.superseded_by_nav_ref is None and n.status != "withdrawn" and from_date <= n.valuation_date <= to_date
        ]
        items.sort(key=lambda n: n.valuation_date)
        superseded: List[dict] = []
        if with_superseded:
            retired = [n for n in rows if n.superseded_by_nav_ref is not None and from_date <= n.valuation_date <= to_date]
            retired.sort(key=lambda n: (n.valuation_date, n.version))
            superseded = [self._nav_payload(n) for n in retired]
        current_dates = {n.valuation_date for n in items}
        missing: List[dict] = []
        for day in _business_days_between(start, end):
            iso = day.isoformat()
            if iso in current_dates:
                continue
            current = self._current_nav_for_date(iso)
            reason = "withdrawn" if current is not None and current.status == "withdrawn" else "not_yet_published"
            missing.append({"valuation_date": iso, "reason": reason})
        return {
            "success": True,
            "fund_symbol": fund.fund_symbol,
            "quote_currency": fund.quote_currency,
            "from_date": from_date,
            "to_date": to_date,
            "items": [self._nav_payload(n) for n in items],
            "superseded_items": superseded,
            "missing_valuation_dates": missing,
            "total": len(items),
        }

    @tool
    def publish_nav(
        self,
        fund_symbol: str,
        valuation_date: str,
        nav_per_unit: float,
        total_net_assets_usd: float,
        units_outstanding: float,
    ) -> dict:
        """Publish the NAV per unit for one NYSE business-day valuation date.

        Args:
            fund_symbol: Fund code from list_funds, `TICBX`.
            valuation_date: The NYSE business day the NAV belongs to, `YYYY-MM-DD`; it becomes
                the trade date of any order priced on it. Not a weekend or listed holiday, not
                later than the current local date, and not earlier than the last live NAV date.
            nav_per_unit: NAV per unit in USD, at most 4 dp; must equal net assets / units
                outstanding rounded to 4 dp.
            total_net_assets_usd: Fund net assets in USD, at most 2 dp, positive.
            units_outstanding: Fund units outstanding, at most 3 dp, positive.

        Returns:
            success with the new NAV version (nav_ref, valuation date, NAV per unit, prior NAV,
            change and change percent, net assets, units, strike_at, published_at, status, version).
            Error codes: fund_not_found, not_a_valuation_date, future_valuation_date,
            out_of_sequence_valuation_date, nav_already_live, invalid_nav, inconsistent_nav_inputs.
        """
        fund = self._fund(fund_symbol)
        if fund is None:
            return self._err("fund_not_found", "no fund exists with that fund_symbol", "fund_symbol")
        try:
            day = _parse_date(valuation_date)
        except (ValueError, TypeError):
            return self._err("invalid_parameter", "valuation_date must be a calendar date in YYYY-MM-DD form", "valuation_date")
        for name, value in (("nav_per_unit", nav_per_unit), ("total_net_assets_usd", total_net_assets_usd), ("units_outstanding", units_outstanding)):
            if not _is_finite_number(value):
                return self._err("invalid_nav", f"{name} must be a finite number", name)
        nav_d = _dec(float(nav_per_unit))
        assets_d = _dec(float(total_net_assets_usd))
        units_d = _dec(float(units_outstanding))
        if not _is_business_day(day):
            return self._err("not_a_valuation_date", f"{valuation_date} is not an NYSE valuation date", "valuation_date")
        local_today = self._now().astimezone(timezone(timedelta(hours=NY_OFFSET_HOURS))).date()
        if day > local_today:
            return self._err("future_valuation_date", f"{valuation_date} is later than the current local date", "valuation_date")
        latest = self._latest_live_nav(fund_symbol)
        if latest is not None and day.isoformat() < latest.valuation_date:
            return self._err(
                "out_of_sequence_valuation_date",
                f"{valuation_date} is earlier than the latest live NAV valuation date {latest.valuation_date}",
                "valuation_date",
            )
        current = self._current_nav_for_date(day.isoformat())
        if current is not None and current.status != "withdrawn":
            return self._err(
                "nav_already_live",
                f"a live NAV already exists for {valuation_date}; use restate_nav",
                "valuation_date",
            )
        if nav_d <= 0 or assets_d <= 0 or units_d <= 0:
            return self._err("invalid_nav", "nav_per_unit, total_net_assets_usd and units_outstanding must be positive", "nav_per_unit")
        if not self._has_precision(float(nav_per_unit), NAV_DP):
            return self._err("invalid_nav", f"nav_per_unit must be stated at no more than {NAV_DP} decimal places", "nav_per_unit")
        if not self._has_precision(float(total_net_assets_usd), CASH_DP):
            return self._err("invalid_nav", f"total_net_assets_usd must be stated at no more than {CASH_DP} decimal places", "total_net_assets_usd")
        if not self._has_precision(float(units_outstanding), UNIT_DP):
            return self._err("invalid_nav", f"units_outstanding must be stated at no more than {UNIT_DP} decimal places", "units_outstanding")
        if _q(assets_d / units_d, NAV_DP) != _q(nav_d, NAV_DP):
            return self._err(
                "inconsistent_nav_inputs",
                "nav_per_unit must equal total_net_assets_usd / units_outstanding rounded to 4 dp",
                "nav_per_unit",
            )
        prior = self._prior_live_nav(fund_symbol, day.isoformat())
        prior_nav = _f(_q(_dec(prior.nav_per_unit), NAV_DP)) if prior is not None else None
        nav_value = _f(_q(nav_d, NAV_DP))
        change = _f(_q(Decimal(repr(nav_value)) - Decimal(repr(prior_nav)), NAV_DP)) if prior_nav is not None else None
        pct = None
        if prior_nav is not None and change is not None:
            pct = _f(_q(Decimal(repr(change)) / Decimal(repr(prior_nav)) * Decimal(100), NAV_DP))
        existing_versions = [n.version for n in self.config.nav_publications.values() if n.valuation_date == day.isoformat()]
        version = (max(existing_versions) + 1) if existing_versions else 1
        nav_ref = "NAV-%s-%s-%d" % (fund_symbol, day.strftime("%Y%m%d"), version)
        now_str = self._now_str()
        nav = NavPublication(
            nav_ref=nav_ref,
            fund_symbol=fund_symbol,
            quote_currency=fund.quote_currency,
            valuation_date=day.isoformat(),
            nav_per_unit=nav_value,
            prior_nav_per_unit=prior_nav,
            change_per_unit=change,
            change_percent=pct,
            total_net_assets_usd=_f(_q(assets_d, CASH_DP)),
            units_outstanding=_f(_q(units_d, UNIT_DP)),
            strike_at=_fmt_instant(_cut_off_instant(day)),
            published_at=now_str,
            source="administrator",
            status="published",
            version=version,
            supersedes_nav_ref=current.nav_ref if current is not None else None,
            superseded_by_nav_ref=None,
            published_by=self.config.operator,
        )
        if current is not None:
            current.superseded_by_nav_ref = nav_ref
        self.config.nav_publications[nav_ref] = nav
        fund.updated_at = now_str
        self._event("nav", nav_ref, "nav_published", version, note=f"valuation date {nav.valuation_date}")
        return self._nav_payload(nav)

    @tool
    def restate_nav(
        self,
        nav_ref: str,
        nav_per_unit: float,
        total_net_assets_usd: float,
        units_outstanding: float,
        restatement_reason: str,
    ) -> dict:
        """Replace a live NAV with a corrected version for the same valuation date.

        Args:
            nav_ref: The live NAV version being replaced, from list_nav_publications or a
                transaction's nav_ref; it must be the current version of its valuation date and
                not withdrawn.
            nav_per_unit: Corrected NAV per unit in USD, at most 4 dp, positive, and equal to net
                assets / units outstanding rounded to 4 dp.
            total_net_assets_usd: Corrected fund net assets in USD, at most 2 dp.
            units_outstanding: Corrected units outstanding, at most 3 dp.
            restatement_reason: Required explanation stored on the new version and its event.

        Returns:
            success with `nav` (the new version: nav_ref, valuation date, NAV, prior, change,
            status restated, version, supersedes_nav_ref, materiality_flag), the
            `affected_fund_transaction_refs` now pricing_invalid and `reprice_required`.
            Error codes: nav_not_found, nav_not_current, nav_withdrawn, missing_reason,
            inconsistent_nav_inputs, no_change.
        """
        nav = self.config.nav_publications.get(nav_ref) if isinstance(nav_ref, str) else None
        if nav is None:
            return self._err("nav_not_found", "no NAV exists with that nav_ref", "nav_ref")
        if nav.superseded_by_nav_ref is not None:
            return self._err("nav_not_current", "nav_ref is not the current version for its valuation date", "nav_ref")
        if nav.status == "withdrawn":
            return self._err(
                "nav_withdrawn",
                "nav_ref is withdrawn; publish a new NAV for that valuation date instead",
                "nav_ref",
            )
        if not isinstance(restatement_reason, str) or not restatement_reason.strip():
            return self._err("missing_reason", "restatement_reason is required", "restatement_reason")
        for name, value in (("nav_per_unit", nav_per_unit), ("total_net_assets_usd", total_net_assets_usd), ("units_outstanding", units_outstanding)):
            if not _is_finite_number(value):
                return self._err("inconsistent_nav_inputs", f"{name} must be a finite number", name)
        nav_d = _dec(float(nav_per_unit))
        assets_d = _dec(float(total_net_assets_usd))
        units_d = _dec(float(units_outstanding))
        if nav_d <= 0 or assets_d <= 0 or units_d <= 0:
            return self._err("inconsistent_nav_inputs", "the corrected values must all be positive", "nav_per_unit")
        if not (
            self._has_precision(float(nav_per_unit), NAV_DP)
            and self._has_precision(float(total_net_assets_usd), CASH_DP)
            and self._has_precision(float(units_outstanding), UNIT_DP)
        ):
            return self._err(
                "inconsistent_nav_inputs",
                f"nav_per_unit is 4 dp, total_net_assets_usd 2 dp and units_outstanding 3 dp",
                "nav_per_unit",
            )
        if _q(assets_d / units_d, NAV_DP) != _q(nav_d, NAV_DP):
            return self._err(
                "inconsistent_nav_inputs",
                "nav_per_unit must equal total_net_assets_usd / units_outstanding rounded to 4 dp",
                "nav_per_unit",
            )
        new_value = _f(_q(nav_d, NAV_DP))
        new_assets = _f(_q(assets_d, CASH_DP))
        new_units = _f(_q(units_d, UNIT_DP))
        if new_value == nav.nav_per_unit and new_assets == nav.total_net_assets_usd and new_units == nav.units_outstanding:
            return self._err("no_change", "the corrected values equal the replaced version; nothing to restate", "nav_per_unit")
        old_value = Decimal(repr(nav.nav_per_unit))
        move = abs(Decimal(repr(new_value)) - old_value)
        materiality = "at_or_above_half_percent" if move / old_value >= Decimal("0.005") else "below_half_percent"
        prior = self._prior_live_nav(nav.fund_symbol, nav.valuation_date)
        prior_nav = _f(_q(_dec(prior.nav_per_unit), NAV_DP)) if prior is not None else None
        change = _f(_q(Decimal(repr(new_value)) - Decimal(repr(prior_nav)), NAV_DP)) if prior_nav is not None else None
        pct = None
        if prior_nav is not None and change is not None:
            pct = _f(_q(Decimal(repr(change)) / Decimal(repr(prior_nav)) * Decimal(100), NAV_DP))
        version = nav.version + 1
        new_ref = "NAV-%s-%s-%d" % (nav.fund_symbol, nav.valuation_date.replace("-", ""), version)
        while new_ref in self.config.nav_publications:
            version += 1
            new_ref = "NAV-%s-%s-%d" % (nav.fund_symbol, nav.valuation_date.replace("-", ""), version)
        now_str = self._now_str()
        replacement = NavPublication(
            nav_ref=new_ref,
            fund_symbol=nav.fund_symbol,
            quote_currency=nav.quote_currency,
            valuation_date=nav.valuation_date,
            nav_per_unit=new_value,
            prior_nav_per_unit=prior_nav,
            change_per_unit=change,
            change_percent=pct,
            total_net_assets_usd=new_assets,
            units_outstanding=new_units,
            strike_at=nav.strike_at,
            published_at=now_str,
            source="administrator",
            status="restated",
            version=version,
            supersedes_nav_ref=nav.nav_ref,
            superseded_by_nav_ref=None,
            restatement_reason=restatement_reason.strip(),
            materiality_flag=materiality,
            published_by=self.config.operator,
        )
        nav.superseded_by_nav_ref = new_ref
        self.config.nav_publications[new_ref] = replacement
        fund = self.config.funds.get(nav.fund_symbol)
        if fund is not None:
            fund.updated_at = now_str
        self._event("nav", new_ref, "nav_restated", version, note=restatement_reason.strip())
        affected = self._invalidate_transactions_on_nav(nav.nav_ref)
        return {
            "success": True,
            "nav": self._nav_payload(replacement),
            "affected_fund_transaction_refs": affected,
            "reprice_required": bool(affected),
        }

    def _invalidate_transactions_on_nav(self, old_nav_ref: str) -> List[str]:
        """Mark confirmed live transactions priced on `old_nav_ref` pricing_invalid."""
        affected: List[str] = []
        for ref in sorted({t.fund_transaction_ref for t in self.config.fund_transactions.values()}):
            live = self._live_transaction(ref)
            if live is None or live.status != "confirmed" or live.nav_ref != old_nav_ref:
                continue
            live.status = "pricing_invalid"
            affected.append(ref)
            self._event(
                "transaction",
                ref,
                "transaction_pricing_invalid",
                live.version,
                note=f"priced on {old_nav_ref}, which is no longer reliable",
            )
        return affected

    @tool
    def withdraw_nav(self, nav_ref: str, withdrawal_reason: str) -> dict:
        """Withdraw a NAV that must not be relied on.

        Args:
            nav_ref: The live NAV version to withdraw; it must be the current version of its
                valuation date and not already withdrawn.
            withdrawal_reason: Required explanation stored on the version and its event.

        Returns:
            success with `nav` (nav_ref, valuation date, NAV per unit, status withdrawn, version,
            withdrawal_reason), the `affected_fund_transaction_refs` now pricing_invalid and
            `reprice_required`. Error codes: nav_not_found, nav_not_current, nav_withdrawn,
            missing_reason.
        """
        nav = self.config.nav_publications.get(nav_ref) if isinstance(nav_ref, str) else None
        if nav is None:
            return self._err("nav_not_found", "no NAV exists with that nav_ref", "nav_ref")
        if nav.superseded_by_nav_ref is not None:
            return self._err("nav_not_current", "nav_ref is not the current version for its valuation date", "nav_ref")
        if nav.status == "withdrawn":
            return self._err("nav_withdrawn", "nav_ref is already withdrawn", "nav_ref")
        if not isinstance(withdrawal_reason, str) or not withdrawal_reason.strip():
            return self._err("missing_reason", "withdrawal_reason is required", "withdrawal_reason")
        nav.status = "withdrawn"
        nav.withdrawal_reason = withdrawal_reason.strip()
        now_str = self._now_str()
        fund = self.config.funds.get(nav.fund_symbol)
        if fund is not None:
            fund.updated_at = now_str
        self._event("nav", nav_ref, "nav_withdrawn", nav.version, note=withdrawal_reason.strip())
        affected = self._invalidate_transactions_on_nav(nav.nav_ref)
        return {
            "success": True,
            "nav": {
                "nav_ref": nav.nav_ref,
                "valuation_date": nav.valuation_date,
                "nav_per_unit": nav.nav_per_unit,
                "status": nav.status,
                "version": nav.version,
                "withdrawal_reason": nav.withdrawal_reason,
            },
            "affected_fund_transaction_refs": affected,
            "reprice_required": bool(affected),
        }

    # -- order lifecycle ----------------------------------------------------

    def _check_quantity(self, kind: str, units, amount) -> Optional[dict]:
        """Validate the exactly-one-of units/amount rule for a kind."""
        if (units is None) == (amount is None):
            return self._err(
                "invalid_quantity_spec",
                "supply exactly one of requested_units or requested_amount_usd; a redemption requires requested_units",
                "requested_units",
            )
        if kind == "redemption" and units is None:
            return self._err(
                "invalid_quantity_spec",
                "a redemption must be stated in requested_units, not requested_amount_usd",
                "requested_units",
            )
        if units is not None:
            if not _is_finite_number(units):
                return self._err("invalid_quantity", "requested_units must be a finite number", "requested_units")
            if float(units) <= 0:
                return self._err("invalid_quantity", "requested_units must be greater than zero", "requested_units")
            if not self._has_precision(float(units), UNIT_DP):
                return self._err("invalid_quantity", f"requested_units must be stated at no more than {UNIT_DP} decimal places", "requested_units")
        if amount is not None:
            if not _is_finite_number(amount):
                return self._err("invalid_quantity", "requested_amount_usd must be a finite number", "requested_amount_usd")
            if float(amount) <= 0:
                return self._err("invalid_quantity", "requested_amount_usd must be greater than zero", "requested_amount_usd")
            if not self._has_precision(float(amount), CASH_DP):
                return self._err("invalid_quantity", f"requested_amount_usd must be stated at no more than {CASH_DP} decimal places", "requested_amount_usd")
        return None

    def _check_fund_status(self, fund: Fund, kind: str) -> Optional[dict]:
        if fund.status == "closed":
            return self._err("fund_closed", f"{fund.fund_symbol} is closed and accepts no orders", "fund_symbol")
        if fund.status == "closed_to_new" and kind == "subscription":
            return self._err(
                "fund_closed_to_new",
                f"{fund.fund_symbol} is closed to new subscriptions but accepts redemptions",
                "kind",
            )
        return None

    @tool
    def create_fund_order(
        self,
        kind: Literal["subscription", "redemption"],
        fund_symbol: str,
        approval_ref: Optional[str] = None,
        requested_units: Optional[float] = None,
        requested_amount_usd: Optional[float] = None,
    ) -> dict:
        """Stage the club's subscription or redemption request as a draft order.

        Args:
            kind: `subscription` or `redemption`.
            fund_symbol: Fund code from list_funds, `TICBX`.
            approval_ref: PortfolioBook's approved instruction reference to carry with the
                request; optional at draft stage but required before the order can be received.
            requested_units: Units to buy or redeem, at most 3 dp, greater than zero; required for
                a redemption and an alternative to requested_amount_usd for a subscription.
            requested_amount_usd: USD amount to subscribe, at most 2 dp, greater than zero;
                subscriptions only and mutually exclusive with requested_units.

        Returns:
            success with the draft order (order_ref, kind, fund, quote currency, account_ref,
            approval_ref, requested units/amount, null trade fields, status draft, version).
            Error codes: fund_not_found, fund_closed, fund_closed_to_new, invalid_quantity_spec,
            invalid_quantity.
        """
        fund = self._fund(fund_symbol) if isinstance(fund_symbol, str) else None
        if fund is None:
            return self._err("fund_not_found", "no fund exists with that fund_symbol", "fund_symbol")
        if kind not in ORDER_KINDS:
            return self._err("invalid_parameter", "kind must be subscription or redemption", "kind")
        if approval_ref is not None and not isinstance(approval_ref, str):
            return self._err("invalid_parameter", "approval_ref must be a string", "approval_ref")
        status_error = self._check_fund_status(fund, kind)
        if status_error is not None:
            return status_error
        quantity_error = self._check_quantity(kind, requested_units, requested_amount_usd)
        if quantity_error is not None:
            return quantity_error
        account = self._account(ACCOUNT_REF, fund.fund_symbol)
        if account is None:
            return self._err("account_not_found", "the club's fund account is not registered", "fund_symbol")
        now_str = self._now_str()
        order_ref = self._allocate_order_ref()
        order = FundOrder(
            order_ref=order_ref,
            kind=kind,
            fund_symbol=fund.fund_symbol,
            quote_currency=fund.quote_currency,
            account_ref=account.account_ref,
            approval_ref=approval_ref if isinstance(approval_ref, str) and approval_ref.strip() else None,
            requested_units=_f(_q(_dec(float(requested_units)), UNIT_DP)) if requested_units is not None else None,
            requested_amount_usd=_f(_q(_dec(float(requested_amount_usd)), CASH_DP)) if requested_amount_usd is not None else None,
            received_at=None,
            cut_off_at=None,
            trade_date=None,
            status="draft",
            nav_ref=None,
            fund_transaction_ref=None,
            note=None,
            cancellation_reason_code=None,
            cancelled_at=None,
            version=1,
            created_at=now_str,
            updated_at=now_str,
        )
        self.config.fund_orders[order_ref] = order
        self._event("order", order_ref, "order_drafted", order.version, note=f"{kind} draft")
        return {"success": True, **self._order_payload(order)}

    @tool
    def update_fund_order(
        self,
        order_ref: str,
        kind: Optional[Literal["subscription", "redemption"]] = None,
        approval_ref: Optional[str] = None,
        requested_units: Optional[float] = None,
        requested_amount_usd: Optional[float] = None,
        received_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
    ) -> dict:
        """Correct a draft or received-but-unpriced fund order.

        Args:
            order_ref: Order identifier from create_fund_order or list_fund_orders.
            kind: Corrected kind, `subscription` or `redemption`; omitted keeps the current kind.
            approval_ref: Corrected approved instruction reference; omitted keeps the current one.
            requested_units: Corrected units at most 3 dp; supplying it clears requested_amount_usd.
            requested_amount_usd: Corrected USD amount at most 2 dp for a subscription; supplying
                it clears requested_units.
            received_at: Corrected receipt instant (ISO-8601) for a `received` order; re-derives
                trade_date and cut_off_at. Refused on a draft, and refused when the derived trade
                date's cut-off has already passed, so a firm order is never re-dated backwards.

        Returns:
            success with the corrected order (order_ref, kind, approval_ref, requested units/amount,
            received_at, cut_off_at, trade_date, status, version) and `previous_trade_date` when the
            trade date moved. Error codes: order_not_found, order_not_amendable, order_not_received,
            invalid_quantity_spec, invalid_quantity, fund_closed, fund_closed_to_new,
            future_received_at, cut_off_passed, invalid_parameter.
        """
        order = self.config.fund_orders.get(order_ref) if isinstance(order_ref, str) else None
        if order is None:
            return self._err("order_not_found", "no order exists with that reference", "order_ref")
        if order.status in ("priced", "cancelled"):
            return self._err(
                "order_not_amendable",
                "a priced or cancelled order cannot be updated; use reprice_fund_transaction or cancel_fund_transaction",
                "order_ref",
            )
        if received_at is not None and order.status != "received":
            return self._err("order_not_received", "received_at is only accepted on a received order; receive the order instead", "received_at")
        if approval_ref is not None and not isinstance(approval_ref, str):
            return self._err("invalid_parameter", "approval_ref must be a string", "approval_ref")
        new_kind = kind if kind is not None else order.kind
        if new_kind not in ORDER_KINDS:
            return self._err("invalid_parameter", "kind must be subscription or redemption", "kind")
        fund = self._fund(order.fund_symbol)
        if fund is None:
            return self._err("fund_not_found", "the order's fund no longer resolves", "order_ref")
        status_error = self._check_fund_status(fund, new_kind)
        if status_error is not None:
            return status_error
        new_units = order.requested_units
        new_amount = order.requested_amount_usd
        if requested_units is not None:
            new_units = requested_units
            new_amount = None
        if requested_amount_usd is not None:
            new_amount = requested_amount_usd
            new_units = None
        quantity_error = self._check_quantity(new_kind, new_units, new_amount)
        if quantity_error is not None:
            return quantity_error
        new_received: Optional[str] = order.received_at
        new_trade_date = order.trade_date
        new_cut_off = order.cut_off_at
        previous_trade_date = order.trade_date
        rederived = False
        if received_at is not None:
            try:
                instant = _parse_instant(received_at)
            except (ValueError, TypeError):
                return self._err("invalid_parameter", "received_at must be an ISO-8601 instant", "received_at")
            if instant > self._now():
                return self._err("future_received_at", "received_at must not be later than the current instant", "received_at")
            trade_day = _derive_trade_date(instant)
            derived_cut_off = _cut_off_instant(trade_day)
            if derived_cut_off <= self._now():
                return self._err(
                    "cut_off_passed",
                    "received_at re-derives a trade date whose cut-off has already passed; a firm order "
                    "cannot be re-dated into a closed valuation date - price it and cancel the transaction instead",
                    "received_at",
                )
            new_received = _fmt_instant(instant)
            new_trade_date = trade_day.isoformat()
            new_cut_off = _fmt_instant(derived_cut_off)
            rederived = True
        now_str = self._now_str()
        order.kind = new_kind
        if approval_ref is not None:
            order.approval_ref = approval_ref if approval_ref.strip() else None
        order.requested_units = _f(_q(_dec(float(new_units)), UNIT_DP)) if new_units is not None else None
        order.requested_amount_usd = _f(_q(_dec(float(new_amount)), CASH_DP)) if new_amount is not None else None
        order.received_at = new_received
        order.trade_date = new_trade_date
        order.cut_off_at = new_cut_off
        order.version += 1
        order.updated_at = now_str
        self._event("order", order.order_ref, "order_updated", order.version, note=f"kind {order.kind}")
        payload = self._order_payload(order)
        if rederived:
            payload["previous_trade_date"] = previous_trade_date
            if previous_trade_date != order.trade_date:
                self._event(
                    "order",
                    order.order_ref,
                    "trade_date_rederived",
                    order.version,
                    note=f"{previous_trade_date} -> {order.trade_date}",
                )
        return {"success": True, **payload}

    @tool
    def discard_fund_order(self, order_ref: str) -> dict:
        """Remove a never-received draft so it leaves no lodged order or register effect.

        Args:
            order_ref: Draft order identifier to remove; only a `draft` can be discarded.

        Returns:
            success with order_ref, status `discarded` and discarded_at. The reference is retired
            as never-lodged and cannot be received or priced. Error codes: order_not_found,
            order_not_draft.
        """
        order = self.config.fund_orders.get(order_ref) if isinstance(order_ref, str) else None
        if order is None:
            return self._err("order_not_found", "no order exists with that reference", "order_ref")
        if order.status != "draft":
            return self._err(
                "order_not_draft",
                "only a draft order can be discarded; use cancel_fund_order for a lodged order",
                "order_ref",
            )
        now_str = self._now_str()
        del self.config.fund_orders[order_ref]
        self.config.discarded_drafts[order_ref] = DiscardedDraft(order_ref=order_ref, discarded_at=now_str)
        self._event("order", order_ref, "order_draft_discarded", order.version, note="draft never lodged")
        return {"success": True, "order_ref": order_ref, "status": "discarded", "discarded_at": now_str}

    @tool
    def receive_fund_order(
        self,
        order_ref: str,
        received_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
    ) -> dict:
        """Lodge a draft order at the fund, fixing its trade date under forward pricing.

        Args:
            order_ref: Draft order identifier from create_fund_order.
            received_at: Instant the request reached the fund (ISO-8601); defaults to the current
                clock instant and must not be later than it.

        Returns:
            success with order_ref, status `received`, kind, fund, account_ref, approval_ref,
            requested units/amount, received_at, derived trade_date, cut_off_at and version. The
            order stays received until price_fund_transaction. Error codes: order_not_found,
            order_not_draft, missing_approval_ref, invalid_quantity_spec, invalid_quantity,
            fund_closed, fund_closed_to_new, future_received_at.
        """
        order = self.config.fund_orders.get(order_ref) if isinstance(order_ref, str) else None
        if order is None:
            return self._err("order_not_found", "no order exists with that reference", "order_ref")
        if order.status != "draft":
            return self._err("order_not_draft", "only a draft order can be received", "order_ref")
        if not order.approval_ref:
            return self._err("missing_approval_ref", "approval_ref is required before an order can be received", "approval_ref")
        quantity_error = self._check_quantity(order.kind, order.requested_units, order.requested_amount_usd)
        if quantity_error is not None:
            return quantity_error
        fund = self._fund(order.fund_symbol)
        if fund is None:
            return self._err("fund_not_found", "the order's fund no longer resolves", "order_ref")
        status_error = self._check_fund_status(fund, order.kind)
        if status_error is not None:
            return status_error
        if received_at is not None:
            try:
                instant = _parse_instant(received_at)
            except (ValueError, TypeError):
                return self._err("invalid_parameter", "received_at must be an ISO-8601 instant", "received_at")
        else:
            instant = self._now()
        if instant > self._now():
            return self._err("future_received_at", "received_at must not be later than the current instant", "received_at")
        trade_day = _derive_trade_date(instant)
        order.received_at = _fmt_instant(instant)
        order.trade_date = trade_day.isoformat()
        order.cut_off_at = _fmt_instant(_cut_off_instant(trade_day))
        order.status = "received"
        order.version += 1
        order.updated_at = self._now_str()
        self._event("order", order.order_ref, "order_received", order.version, note=f"trade date {order.trade_date}")
        return {
            "success": True,
            "order_ref": order.order_ref,
            "status": order.status,
            "kind": order.kind,
            "fund_symbol": order.fund_symbol,
            "quote_currency": order.quote_currency,
            "account_ref": order.account_ref,
            "approval_ref": order.approval_ref,
            "requested_units": order.requested_units,
            "requested_amount_usd": order.requested_amount_usd,
            "received_at": order.received_at,
            "trade_date": order.trade_date,
            "cut_off_at": order.cut_off_at,
            "version": order.version,
        }

    @tool
    def cancel_fund_order(
        self,
        order_ref: str,
        cancellation_reason_code: Literal[
            "club_request",
            "duplicate_order",
            "wrong_units",
            "wrong_amount",
            "wrong_kind",
            "wrong_fund",
            "approval_withdrawn_upstream",
            "superseded_by_corrected_order",
        ],
    ) -> dict:
        """Cancel a lodged but unpriced order while the current instant is before its cut-off.

        Args:
            order_ref: Lodged, unpriced order identifier; the order must be `received`.
            cancellation_reason_code: One of club_request, duplicate_order, wrong_units,
                wrong_amount, wrong_kind, wrong_fund, approval_withdrawn_upstream,
                superseded_by_corrected_order.

        Returns:
            success with order_ref, status `cancelled`, trade_date, cut_off_at, the reason code,
            cancelled_at and version. No register units move. Error codes: order_not_found,
            order_not_cancellable, cut_off_passed, invalid_reason_code.
        """
        order = self.config.fund_orders.get(order_ref) if isinstance(order_ref, str) else None
        if order is None:
            return self._err("order_not_found", "no order exists with that reference", "order_ref")
        if cancellation_reason_code not in ORDER_CANCELLATION_REASON_CODES:
            return self._err("invalid_reason_code", "cancellation_reason_code is not in the closed catalog", "cancellation_reason_code")
        if order.status != "received":
            return self._err(
                "order_not_cancellable",
                "only a received unpriced order can be cancelled; a draft is discarded and a priced order is cancelled at transaction level",
                "order_ref",
            )
        if order.cut_off_at is None or not (self._now() < _parse_instant(order.cut_off_at)):
            return self._err(
                "cut_off_passed",
                "the order is firm after its cut-off; price it, then cancel the transaction",
                "order_ref",
            )
        now_str = self._now_str()
        order.status = "cancelled"
        order.cancellation_reason_code = cancellation_reason_code
        order.cancelled_at = now_str
        order.version += 1
        order.updated_at = now_str
        self._event("order", order.order_ref, "order_cancelled", order.version, note=cancellation_reason_code)
        return {
            "success": True,
            "order_ref": order.order_ref,
            "status": order.status,
            "trade_date": order.trade_date,
            "cut_off_at": order.cut_off_at,
            "cancellation_reason_code": order.cancellation_reason_code,
            "cancelled_at": order.cancelled_at,
            "version": order.version,
        }

    # -- transaction lifecycle ---------------------------------------------

    def _pricing(self, kind: str, basis: str, units_req, amount_req, nav_value: Decimal, fee: Decimal):
        """Return (units, gross, fee, net) at the given NAV per unit."""
        if basis == "amount":
            units = _floor(Decimal(repr(float(amount_req))) / nav_value, UNIT_DP)
            gross = _q(Decimal(repr(float(amount_req))), CASH_DP)
        else:
            units = _q(Decimal(repr(float(units_req))), UNIT_DP)
            gross = _q(units * nav_value, CASH_DP)
        net = _q(gross - fee, CASH_DP)
        return units, gross, fee, net

    def _live_nav_for_trade(self, fund_symbol: str, trade_date: str) -> Optional[NavPublication]:
        nav = self._current_nav_for_date(trade_date)
        if nav is None or nav.fund_symbol != fund_symbol:
            return None
        return nav

    @tool
    def price_fund_transaction(self, order_ref: str) -> dict:
        """Price a received order at the live NAV for its trade date and issue the handoff reference.

        Args:
            order_ref: The `received` order to price, from receive_fund_order or list_fund_orders.
                Its trade date must have a current live NAV (published or restated).

        Returns:
            success with the confirmed transaction version (fund_transaction_ref, order_ref, kind,
            fund, account_ref, approval_ref, trade_date, nav_ref, nav_date, nav_per_unit, units,
            gross/fee/net USD, cash_direction, T+1 settlement_date, status, priced_at) and the
            resulting `account` register figures. Error codes: order_not_found, order_not_received,
            no_live_nav_for_trade_date, nav_withdrawn, fund_closed, insufficient_available_units.
        """
        order = self.config.fund_orders.get(order_ref) if isinstance(order_ref, str) else None
        if order is None:
            return self._err("order_not_found", "no order exists with that reference", "order_ref")
        if order.status != "received":
            return self._err("order_not_received", "only a received order can be priced", "order_ref")
        fund = self._fund(order.fund_symbol)
        if fund is None:
            return self._err("fund_not_found", "the order's fund no longer resolves", "order_ref")
        if fund.status != "active":
            return self._err("fund_closed", f"{fund.fund_symbol} is not active; no transaction can be priced", "fund_symbol")
        account = self._account(order.account_ref, order.fund_symbol)
        if account is None:
            return self._err("account_not_found", "the club's fund account is not registered", "order_ref")
        nav = self._live_nav_for_trade(order.fund_symbol, order.trade_date or "")
        if nav is None:
            current = self._current_nav_for_date(order.trade_date or "")
            if current is not None and current.status == "withdrawn":
                return self._err(
                    "nav_withdrawn",
                    f"the NAV for trade date {order.trade_date} is withdrawn; republish that date first",
                    "order_ref",
                )
            return self._err(
                "no_live_nav_for_trade_date",
                f"no live NAV exists for trade date {order.trade_date}; the order stays received",
                "order_ref",
            )
        if nav.status not in ("published", "restated"):
            return self._err("nav_withdrawn", "the NAV for the trade date is not reliable", "order_ref")
        basis = "amount" if order.requested_amount_usd is not None else "units"
        fee = Decimal("0.00")
        nav_value = Decimal(repr(nav.nav_per_unit))
        units, gross, fee, net = self._pricing(order.kind, basis, order.requested_units, order.requested_amount_usd, nav_value, fee)
        if units <= 0:
            return self._err("invalid_quantity", "the requested amount buys no units at this NAV", "order_ref")
        if order.kind == "redemption":
            available = Decimal(repr(account.available_units))
            if units > available:
                return self._err(
                    "insufficient_available_units",
                    f"redemption of {units} units exceeds the available {available} units; only settled units are redeemable",
                    "order_ref",
                )
        now_str = self._now_str()
        txn_ref = self._allocate_transaction_ref(_parse_date(order.trade_date))
        settlement_day = _next_business_day(_parse_date(order.trade_date))
        txn = FundTransaction(
            fund_transaction_ref=txn_ref,
            version=1,
            order_ref=order.order_ref,
            kind=order.kind,
            fund_symbol=order.fund_symbol,
            quote_currency=order.quote_currency,
            account_ref=order.account_ref,
            approval_ref=order.approval_ref,
            trade_date=order.trade_date,
            nav_ref=nav.nav_ref,
            nav_date=nav.valuation_date,
            nav_per_unit=nav.nav_per_unit,
            units=_f(units),
            gross_cash_usd=_f(gross),
            fee_usd=_f(fee),
            net_cash_usd=_f(net),
            cash_direction="debit_club_cash" if order.kind == "subscription" else "credit_club_cash",
            settlement_cycle_code=fund.settlement_cycle_code,
            settlement_date=settlement_day.isoformat(),
            status="confirmed",
            basis=basis,
            priced_at=now_str,
            priced_by=self.config.operator,
            handed_off_at=now_str,
        )
        self.config.fund_transactions[self._txn_key(txn_ref, 1)] = txn
        order.status = "priced"
        order.nav_ref = nav.nav_ref
        order.fund_transaction_ref = txn_ref
        order.version += 1
        order.updated_at = now_str
        if order.kind == "subscription":
            account.pending_subscription_units = _f(_q(Decimal(repr(account.pending_subscription_units)) + units, UNIT_DP))
        else:
            account.pending_redemption_units = _f(_q(Decimal(repr(account.pending_redemption_units)) + units, UNIT_DP))
        self._recompute_available(account)
        account.last_transaction_ref = txn_ref
        account.updated_at = now_str
        self._event("transaction", txn_ref, "transaction_priced", 1, note=f"order {order.order_ref}")
        self._event("account", account.account_ref, "units_settled", 1, note=f"pending {order.kind} units {units}")
        return {
            "success": True,
            **self._txn_payload(txn),
            "account": self._account_payload(account),
        }

    @tool
    def reprice_fund_transaction(self, fund_transaction_ref: str, repricing_reason: str) -> dict:
        """Issue a corrected version of a transaction under the same reference after a NAV change.

        Args:
            fund_transaction_ref: Reference whose live version must be replaced; that version must
                be `confirmed` or `pricing_invalid` and its nav_date must now have a different
                current live NAV.
            repricing_reason: Required explanation stored on the new version.

        Returns:
            success with the new confirmed version (version, supersedes_version, nav_ref, nav_date,
            nav_per_unit, units, gross/fee/net USD, settlement_date, status, repricing_reason) and
            the adjusted `account` register figures. Error codes: transaction_not_found,
            transaction_not_repricable, no_applicable_nav_change, insufficient_available_units,
            missing_reason.
        """
        if not isinstance(repricing_reason, str) or not repricing_reason.strip():
            return self._err("missing_reason", "repricing_reason is required", "repricing_reason")
        if not isinstance(fund_transaction_ref, str) or fund_transaction_ref not in {
            t.fund_transaction_ref for t in self.config.fund_transactions.values()
        }:
            return self._err("transaction_not_found", "no fund transaction exists with that reference", "fund_transaction_ref")
        live = self._live_transaction(fund_transaction_ref)
        if live is None or live.status not in ("confirmed", "pricing_invalid"):
            return self._err(
                "transaction_not_repricable",
                "only a confirmed or pricing_invalid live transaction can be repriced",
                "fund_transaction_ref",
            )
        nav = self._live_nav_for_trade(live.fund_symbol, live.nav_date)
        if nav is None or nav.status not in ("published", "restated") or nav.nav_ref == live.nav_ref:
            return self._err(
                "no_applicable_nav_change",
                "no current NAV version differs from the one used; nothing to reprice",
                "fund_transaction_ref",
            )
        account = self._account(live.account_ref, live.fund_symbol)
        if account is None:
            return self._err("account_not_found", "the club's fund account is not registered", "fund_transaction_ref")
        order = self.config.fund_orders.get(live.order_ref)
        basis = live.basis
        nav_value = Decimal(repr(nav.nav_per_unit))
        units_req = order.requested_units if order is not None else None
        amount_req = order.requested_amount_usd if order is not None else None
        if basis == "amount" and amount_req is None:
            basis = "units"
            units_req = live.units
        fee = Decimal("0.00")
        units, gross, fee, net = self._pricing(live.kind, basis, units_req, amount_req, nav_value, fee)
        if live.kind == "redemption":
            available = Decimal(repr(account.available_units)) + Decimal(repr(live.units))
            if units > available:
                return self._err(
                    "insufficient_available_units",
                    f"repriced redemption of {units} units exceeds the {available} units available to this transaction",
                    "fund_transaction_ref",
                )
        now_str = self._now_str()
        version = live.version + 1
        replacement = FundTransaction(
            **{**live.model_dump(),
               "version": version,
               "nav_ref": nav.nav_ref,
               "nav_date": nav.valuation_date,
               "nav_per_unit": nav.nav_per_unit,
               "units": _f(units),
               "gross_cash_usd": _f(gross),
               "fee_usd": _f(fee),
               "net_cash_usd": _f(net),
               "status": "confirmed",
               "basis": basis,
               "supersedes_version": live.version,
               "repricing_reason": repricing_reason.strip(),
               "pricing_basis_nav_ref": nav.nav_ref,
               "cancellation_reason_code": None,
               "priced_at": now_str,
               "priced_by": self.config.operator,
               "handed_off_at": now_str,
               "settled_at": None,
               "settlement_ref": None}
        )
        self.config.fund_transactions[self._txn_key(fund_transaction_ref, version)] = replacement
        live.status = "superseded"
        delta = units - Decimal(repr(live.units))
        if live.kind == "subscription":
            account.pending_subscription_units = _f(
                _q(Decimal(repr(account.pending_subscription_units)) + delta, UNIT_DP)
            )
        else:
            account.pending_redemption_units = _f(
                _q(Decimal(repr(account.pending_redemption_units)) + delta, UNIT_DP)
            )
        self._recompute_available(account)
        account.last_transaction_ref = fund_transaction_ref
        account.updated_at = now_str
        if order is not None:
            order.nav_ref = nav.nav_ref
            order.updated_at = now_str
        self._event("transaction", fund_transaction_ref, "transaction_repriced", version, note=repricing_reason.strip())
        return {
            "success": True,
            **self._txn_payload(replacement),
            "account": self._account_payload(account),
        }

    @tool
    def cancel_fund_transaction(
        self,
        fund_transaction_ref: str,
        cancellation_reason_code: Literal[
            "club_request",
            "duplicate_order",
            "wrong_units",
            "wrong_amount",
            "wrong_kind",
            "wrong_fund",
            "approval_withdrawn_upstream",
            "nav_withdrawn",
            "superseded_by_corrected_order",
        ],
    ) -> dict:
        """Cancel a confirmed or pricing-invalid transaction that must not settle.

        Args:
            fund_transaction_ref: Transaction reference to cancel; its live version must be
                `confirmed` or `pricing_invalid`.
            cancellation_reason_code: One of club_request, duplicate_order, wrong_units,
                wrong_amount, wrong_kind, wrong_fund, approval_withdrawn_upstream, nav_withdrawn,
                superseded_by_corrected_order.

        Returns:
            success with fund_transaction_ref, version, status `cancelled`, the reason code,
            cancelled_at, order_ref, order_status, `released_units` and the resulting `account`.
            The reference stays readable so SettlementDesk sees it must not be settled. Error
            codes: transaction_not_found, transaction_already_cancelled, transaction_settled,
            invalid_reason_code.
        """
        if not isinstance(fund_transaction_ref, str) or fund_transaction_ref not in {
            t.fund_transaction_ref for t in self.config.fund_transactions.values()
        }:
            return self._err("transaction_not_found", "no fund transaction exists with that reference", "fund_transaction_ref")
        if cancellation_reason_code not in TRANSACTION_CANCELLATION_REASON_CODES:
            return self._err("invalid_reason_code", "cancellation_reason_code is not in the closed catalog", "cancellation_reason_code")
        live = self._live_transaction(fund_transaction_ref)
        if live is None:
            return self._err("transaction_not_found", "no live version exists for that reference", "fund_transaction_ref")
        if live.status == "cancelled":
            return self._err("transaction_already_cancelled", "the live version is already cancelled", "fund_transaction_ref")
        if live.status == "settled":
            return self._err(
                "transaction_settled",
                "a settled transaction cannot be cancelled; correct it downstream in SettlementDesk",
                "fund_transaction_ref",
            )
        if live.status not in ("confirmed", "pricing_invalid"):
            return self._err("transaction_not_cancellable", "only a confirmed or pricing_invalid live transaction can be cancelled", "fund_transaction_ref")
        account = self._account(live.account_ref, live.fund_symbol)
        now_str = self._now_str()
        released = Decimal(repr(live.units))
        live.status = "cancelled"
        live.cancellation_reason_code = cancellation_reason_code
        if account is not None:
            if live.kind == "subscription":
                account.pending_subscription_units = _f(
                    max(_q(Decimal(repr(account.pending_subscription_units)) - released, UNIT_DP), Decimal("0"))
                )
            else:
                account.pending_redemption_units = _f(
                    max(_q(Decimal(repr(account.pending_redemption_units)) - released, UNIT_DP), Decimal("0"))
                )
            self._recompute_available(account)
            account.last_transaction_ref = fund_transaction_ref
            account.updated_at = now_str
        order = self.config.fund_orders.get(live.order_ref)
        if order is not None:
            order.status = "cancelled"
            order.cancellation_reason_code = cancellation_reason_code
            order.cancelled_at = now_str
            order.version += 1
            order.updated_at = now_str
        self._event("transaction", fund_transaction_ref, "transaction_cancelled", live.version, note=cancellation_reason_code)
        if order is not None:
            self._event("order", order.order_ref, "order_cancelled", order.version, note=cancellation_reason_code)
        return {
            "success": True,
            "fund_transaction_ref": fund_transaction_ref,
            "version": live.version,
            "status": live.status,
            "cancellation_reason_code": live.cancellation_reason_code,
            "cancelled_at": now_str,
            "order_ref": live.order_ref,
            "order_status": order.status if order is not None else None,
            "released_units": _f(released),
            "account": self._account_payload(account) if account is not None else None,
        }

    @tool
    def record_unit_settlement(self, fund_transaction_ref: str, settlement_ref: str) -> dict:
        """Record the register effect of a fund transaction's settlement, moving units to settled.

        Args:
            fund_transaction_ref: The live `confirmed` transaction being settled, from
                price_fund_transaction or list_fund_transactions.
            settlement_ref: SettlementDesk's settlement reference for this transaction, supplied by
                the club; stored on the transaction and not reusable for another one.

        Returns:
            success with fund_transaction_ref, version, status `settled`, settlement_ref,
            settlement_date, settled_at, units, kind and the resulting `account` register figures.
            Error codes: transaction_not_found, transaction_not_settleable,
            transaction_already_settled, missing_settlement_ref, duplicate_settlement_ref.
        """
        if not isinstance(settlement_ref, str) or not settlement_ref.strip():
            return self._err("missing_settlement_ref", "settlement_ref is required", "settlement_ref")
        if not isinstance(fund_transaction_ref, str) or fund_transaction_ref not in {
            t.fund_transaction_ref for t in self.config.fund_transactions.values()
        }:
            return self._err("transaction_not_found", "no fund transaction exists with that reference", "fund_transaction_ref")
        live = self._live_transaction(fund_transaction_ref)
        if live is None:
            return self._err("transaction_not_found", "no live version exists for that reference", "fund_transaction_ref")
        if live.status == "settled":
            return self._err("transaction_already_settled", "the live version is already settled", "fund_transaction_ref")
        if live.status != "confirmed":
            return self._err(
                "transaction_not_settleable",
                "only a confirmed live transaction can be settled",
                "fund_transaction_ref",
            )
        for other in self.config.fund_transactions.values():
            if other.settlement_ref == settlement_ref.strip() and other.fund_transaction_ref != fund_transaction_ref:
                return self._err(
                    "duplicate_settlement_ref",
                    "settlement_ref is already recorded against another transaction",
                    "settlement_ref",
                )
        account = self._account(live.account_ref, live.fund_symbol)
        if account is None:
            return self._err("account_not_found", "the club's fund account is not registered", "fund_transaction_ref")
        now_str = self._now_str()
        units = Decimal(repr(live.units))
        if live.kind == "subscription":
            account.pending_subscription_units = _f(
                max(_q(Decimal(repr(account.pending_subscription_units)) - units, UNIT_DP), Decimal("0"))
            )
            account.settled_units = _f(_q(Decimal(repr(account.settled_units)) + units, UNIT_DP))
        else:
            account.pending_redemption_units = _f(
                max(_q(Decimal(repr(account.pending_redemption_units)) - units, UNIT_DP), Decimal("0"))
            )
            account.settled_units = _f(
                max(_q(Decimal(repr(account.settled_units)) - units, UNIT_DP), Decimal("0"))
            )
        self._recompute_available(account)
        account.last_transaction_ref = fund_transaction_ref
        account.updated_at = now_str
        live.status = "settled"
        live.settled_at = now_str
        live.settlement_ref = settlement_ref.strip()
        self._event("transaction", fund_transaction_ref, "units_settled", live.version, note=settlement_ref.strip())
        return {
            "success": True,
            "fund_transaction_ref": fund_transaction_ref,
            "version": live.version,
            "status": live.status,
            "settlement_ref": live.settlement_ref,
            "settlement_date": live.settlement_date,
            "settled_at": live.settled_at,
            "units": live.units,
            "kind": live.kind,
            "account": self._account_payload(account),
        }

    # -- readbacks ----------------------------------------------------------

    @tool
    def get_fund_order(self, order_ref: str) -> dict:
        """Read one fund order with its event trail and the transactions issued from it.

        Args:
            order_ref: Order identifier from create_fund_order, receive_fund_order or
                list_fund_orders.

        Returns:
            success with `order` (full request, derived trade date and cut-off, status, nav_ref,
            fund_transaction_ref, cancellation fields, version), `events` for the order and its
            transactions, `transactions` with the live version and superseded ones newest first,
            `can_cancel_order` and `can_price`. Error code order_not_found.
        """
        order = self.config.fund_orders.get(order_ref) if isinstance(order_ref, str) else None
        if order is None:
            return self._err("order_not_found", "no order exists with that reference", "order_ref")
        txn_refs = sorted({t.fund_transaction_ref for t in self.config.fund_transactions.values() if t.order_ref == order_ref})
        events = [
            {
                "event_ref": e.event_ref,
                "subject_type": e.subject_type,
                "subject_ref": e.subject_ref,
                "event_code": e.event_code,
                "at": e.at,
                "actor": e.actor,
                "note": e.note,
                "version_after": e.version_after,
            }
            for e in self.config.events
            if e.subject_ref == order_ref or e.subject_ref in txn_refs
        ]
        live_versions = []
        superseded = []
        for ref in txn_refs:
            for version in self._versions(ref):
                if version.status == "superseded":
                    superseded.append((version.trade_date, ref, version.version, self._txn_payload(version)))
                else:
                    live_versions.append(self._txn_payload(version))
        live_versions.sort(key=lambda t: t["fund_transaction_ref"])
        superseded.sort(key=lambda row: (row[0], row[1], row[2]), reverse=True)
        can_cancel = (
            order.status == "received"
            and order.cut_off_at is not None
            and self._now() < _parse_instant(order.cut_off_at)
        )
        can_price = order.status == "received" and self._live_nav_for_trade(order.fund_symbol, order.trade_date or "") is not None
        return {
            "success": True,
            "order": self._order_payload(order),
            "events": events,
            "transactions": {
                "live": live_versions[0] if live_versions else None,
                "superseded": [row[3] for row in superseded],
            },
            "can_cancel_order": can_cancel,
            "can_price": can_price,
        }

    @tool
    def get_fund_transaction(self, fund_transaction_ref: str) -> dict:
        """Read one fund transaction: the handoff object SettlementDesk and PortfolioBook key on.

        Args:
            fund_transaction_ref: Transaction reference from price_fund_transaction,
                list_fund_transactions or a get_fund_order readback.

        Returns:
            success with `live` (highest version: reference, order_ref, kind, fund, account_ref,
            approval_ref, trade date, nav_ref/nav_date/nav_per_unit, units, gross/fee/net USD,
            cash_direction, settlement cycle and date, status, version, cancellation and settlement
            fields), `superseded_versions` newest first and `is_settleable`. Error code
            transaction_not_found.
        """
        versions = self._versions(fund_transaction_ref) if isinstance(fund_transaction_ref, str) else []
        if not versions:
            return self._err("transaction_not_found", "no fund transaction exists with that reference", "fund_transaction_ref")
        live = versions[-1]
        retired = [self._txn_payload(t) for t in reversed(versions[:-1])]
        return {
            "success": True,
            "live": self._txn_payload(live),
            "superseded_versions": retired,
            "is_settleable": live.status == "confirmed",
        }

    @tool
    def list_fund_orders(
        self,
        status: Optional[Literal["draft", "received", "priced", "cancelled"]] = None,
        kind: Optional[Literal["subscription", "redemption"]] = None,
        approval_ref: Optional[str] = None,
        fund_symbol: Optional[str] = None,
        from_trade_date: Optional[str] = None,
        to_trade_date: Optional[str] = None,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """Search the club's fund orders, newest first.

        Args:
            status: `draft`, `received`, `priced` or `cancelled`.
            kind: `subscription` or `redemption`.
            approval_ref: Exact PortfolioBook approved instruction reference carried on the order.
            fund_symbol: Fund code, `TICBX`.
            from_trade_date: Earliest derived trade date to include, `YYYY-MM-DD`.
            to_trade_date: Latest derived trade date to include, `YYYY-MM-DD`.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page, default 25, maximum 100.

        Returns:
            success with `items` (order_ref, kind, fund, approval_ref, requested units/amount,
            trade_date, cut_off_at, status, fund_transaction_ref, version), `page`, `page_size` and
            `total`. Error code invalid_parameter for a bad page, an unknown status or kind, or
            a bad date window.
        """
        if status is not None and status not in ORDER_STATUSES:
            return self._err(
                "invalid_parameter",
                "status must be one of " + ", ".join(ORDER_STATUSES),
                "status",
            )
        if kind is not None and kind not in ORDER_KINDS:
            return self._err("invalid_parameter", "kind must be subscription or redemption", "kind")
        page_no = 1 if page is None else page
        size = 25 if page_size is None else page_size
        if not isinstance(page_no, int) or isinstance(page_no, bool) or page_no < 1:
            return self._err("invalid_parameter", "page must be an integer of at least 1", "page")
        if not isinstance(size, int) or isinstance(size, bool) or size < 1:
            return self._err("invalid_parameter", "page_size must be an integer of at least 1", "page_size")
        if size > 100:
            return self._err("invalid_parameter", "page_size must not exceed 100", "page_size")
        try:
            start = _parse_date(from_trade_date) if from_trade_date is not None else None
        except (ValueError, TypeError):
            return self._err("invalid_parameter", "from_trade_date must be a calendar date in YYYY-MM-DD form", "from_trade_date")
        try:
            end = _parse_date(to_trade_date) if to_trade_date is not None else None
        except (ValueError, TypeError):
            return self._err("invalid_parameter", "to_trade_date must be a calendar date in YYYY-MM-DD form", "to_trade_date")
        if start is not None and end is not None and start > end:
            return self._err("invalid_parameter", "from_trade_date must not be later than to_trade_date", "from_trade_date")
        rows = list(self.config.fund_orders.values())
        rows.sort(key=lambda o: (o.created_at, o.order_ref), reverse=True)
        items: List[dict] = []
        for order in rows:
            if status is not None and order.status != status:
                continue
            if kind is not None and order.kind != kind:
                continue
            if approval_ref is not None and order.approval_ref != approval_ref:
                continue
            if fund_symbol is not None and order.fund_symbol != fund_symbol:
                continue
            if start is not None or end is not None:
                if order.trade_date is None:
                    continue
                trade_day = _parse_date(order.trade_date)
                if start is not None and trade_day < start:
                    continue
                if end is not None and trade_day > end:
                    continue
            items.append({
                "order_ref": order.order_ref,
                "kind": order.kind,
                "fund_symbol": order.fund_symbol,
                "approval_ref": order.approval_ref,
                "requested_units": order.requested_units,
                "requested_amount_usd": order.requested_amount_usd,
                "trade_date": order.trade_date,
                "cut_off_at": order.cut_off_at,
                "status": order.status,
                "fund_transaction_ref": order.fund_transaction_ref,
                "version": order.version,
            })
        total = len(items)
        offset = (page_no - 1) * size
        return {
            "success": True,
            "items": items[offset:offset + size],
            "page": page_no,
            "page_size": size,
            "total": total,
        }

    @tool
    def list_fund_transactions(
        self,
        status: Optional[Literal["confirmed", "cancelled", "pricing_invalid", "settled"]] = None,
        kind: Optional[Literal["subscription", "redemption"]] = None,
        fund_symbol: Optional[str] = None,
        nav_ref: Optional[str] = None,
        from_trade_date: Optional[str] = None,
        to_trade_date: Optional[str] = None,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """Search live fund transaction versions, newest trade date first.

        Args:
            status: `confirmed`, `cancelled`, `pricing_invalid` or `settled` (a superseded version
                is never a live row).
            kind: `subscription` or `redemption`.
            fund_symbol: Fund code, `TICBX`.
            nav_ref: NAV version reference; matches transactions priced on it in any version.
            from_trade_date: Earliest trade date to include, `YYYY-MM-DD`.
            to_trade_date: Latest trade date to include, `YYYY-MM-DD`.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page, default 25, maximum 100.

        Returns:
            success with `items` (fund_transaction_ref, version, order_ref, kind, fund,
            approval_ref, trade_date, nav_ref, nav_per_unit, units, gross/fee/net USD,
            cash_direction, settlement_date, status, settled flag), `page`, `page_size`, `total`.
            Error code invalid_parameter for a bad page, an unknown status or kind, or a bad
            date window.
        """
        if status is not None and status not in ("confirmed", "cancelled", "pricing_invalid", "settled"):
            return self._err(
                "invalid_parameter",
                "status must be one of confirmed, cancelled, pricing_invalid, settled",
                "status",
            )
        if kind is not None and kind not in ORDER_KINDS:
            return self._err("invalid_parameter", "kind must be subscription or redemption", "kind")
        page_no = 1 if page is None else page
        size = 25 if page_size is None else page_size
        if not isinstance(page_no, int) or isinstance(page_no, bool) or page_no < 1:
            return self._err("invalid_parameter", "page must be an integer of at least 1", "page")
        if not isinstance(size, int) or isinstance(size, bool) or size < 1:
            return self._err("invalid_parameter", "page_size must be an integer of at least 1", "page_size")
        if size > 100:
            return self._err("invalid_parameter", "page_size must not exceed 100", "page_size")
        try:
            start = _parse_date(from_trade_date) if from_trade_date is not None else None
        except (ValueError, TypeError):
            return self._err("invalid_parameter", "from_trade_date must be a calendar date in YYYY-MM-DD form", "from_trade_date")
        try:
            end = _parse_date(to_trade_date) if to_trade_date is not None else None
        except (ValueError, TypeError):
            return self._err("invalid_parameter", "to_trade_date must be a calendar date in YYYY-MM-DD form", "to_trade_date")
        if start is not None and end is not None and start > end:
            return self._err("invalid_parameter", "from_trade_date must not be later than to_trade_date", "from_trade_date")
        all_refs = sorted({t.fund_transaction_ref for t in self.config.fund_transactions.values()})
        items: List[dict] = []
        for ref in all_refs:
            versions = self._versions(ref)
            if not versions:
                continue
            live = versions[-1]
            if status is not None and live.status != status:
                continue
            if kind is not None and live.kind != kind:
                continue
            if fund_symbol is not None and live.fund_symbol != fund_symbol:
                continue
            if nav_ref is not None and not any(v.nav_ref == nav_ref for v in versions):
                continue
            trade_day = _parse_date(live.trade_date)
            if start is not None and trade_day < start:
                continue
            if end is not None and trade_day > end:
                continue
            items.append({
                "fund_transaction_ref": live.fund_transaction_ref,
                "version": live.version,
                "order_ref": live.order_ref,
                "kind": live.kind,
                "fund_symbol": live.fund_symbol,
                "approval_ref": live.approval_ref,
                "trade_date": live.trade_date,
                "nav_ref": live.nav_ref,
                "nav_per_unit": live.nav_per_unit,
                "units": live.units,
                "gross_cash_usd": live.gross_cash_usd,
                "fee_usd": live.fee_usd,
                "net_cash_usd": live.net_cash_usd,
                "cash_direction": live.cash_direction,
                "settlement_date": live.settlement_date,
                "status": live.status,
                "settled": live.status == "settled",
            })
        items.sort(key=lambda row: (row["trade_date"], row["fund_transaction_ref"]), reverse=True)
        total = len(items)
        offset = (page_no - 1) * size
        return {
            "success": True,
            "items": items[offset:offset + size],
            "page": page_no,
            "page_size": size,
            "total": total,
        }

    @tool
    def get_fund_account(self, account_ref: str, fund_symbol: str) -> dict:
        """Read the club's shareholder register for the fund.

        Args:
            account_ref: The club's fund shareholder account, `TIC-FUND-001`; also carried on every
                order and transaction.
            fund_symbol: Fund code, `TICBX`.

        Returns:
            success with account_ref, holder_name, fund, quote currency, settled_units,
            pending_subscription_units, pending_redemption_units, available_units,
            last_transaction_ref, updated_at and `open_transactions` (each live confirmed or
            pricing_invalid transaction with kind, units, status and settlement_date). Error code
            account_not_found.
        """
        account = self._account(account_ref, fund_symbol) if isinstance(account_ref, str) else None
        if account is None:
            return self._err("account_not_found", "no fund account exists for that account_ref and fund_symbol", "account_ref")
        open_rows: List[dict] = []
        for ref in sorted({t.fund_transaction_ref for t in self.config.fund_transactions.values()}):
            live = self._live_transaction(ref)
            if live is None or live.status not in ("confirmed", "pricing_invalid"):
                continue
            if live.account_ref != account.account_ref:
                continue
            open_rows.append({
                "fund_transaction_ref": live.fund_transaction_ref,
                "kind": live.kind,
                "units": live.units,
                "status": live.status,
                "settlement_date": live.settlement_date,
            })
        return {
            "success": True,
            "account_ref": account.account_ref,
            "holder_name": account.holder_name,
            "fund_symbol": account.fund_symbol,
            "quote_currency": account.quote_currency,
            "settled_units": account.settled_units,
            "pending_subscription_units": account.pending_subscription_units,
            "pending_redemption_units": account.pending_redemption_units,
            "available_units": account.available_units,
            "last_transaction_ref": account.last_transaction_ref,
            "updated_at": account.updated_at,
            "open_transactions": open_rows,
        }


TOOL_CLASS = FundDesk

