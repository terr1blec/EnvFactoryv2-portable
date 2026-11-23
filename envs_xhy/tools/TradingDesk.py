"""TradingDesk - simulated order desk of the Tidewater Investment Club.

The trader registers PortfolioBook's approved instruction reference, places
simulated limit orders no larger than the approved quantity, records partial
fills as executions, corrects or voids them, and cancels any unfilled
remainder.  This desk never moves cash or positions.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Reference catalogs (closed vocabularies)
# ---------------------------------------------------------------------------

SIDES: List[str] = ["buy", "sell"]
ORDER_TYPES: List[str] = ["limit"]
VALIDITY_TYPES: List[str] = ["day", "gtc", "ioc", "fok"]
ORDER_STATUSES: List[str] = ["open", "partially_filled", "filled", "cancelled"]
CANCEL_REASON_CODES: List[str] = [
    "unfilled_remainder",
    "validity_expired",
    "approval_withdrawn",
    "operator_correction",
]
VOID_REASONS: List[str] = [
    "wrong_order",
    "wrong_instrument",
    "wrong_side",
    "duplicate_fill",
    "pricing_error",
]
APPROVAL_STANDINGS: List[str] = ["standing", "withdrawn", "superseded", "expired"]
NOTICE_STANDINGS: List[str] = ["withdrawn", "superseded", "expired"]
CURRENCIES: List[str] = ["USD", "EUR", "GBP", "JPY"]
ASSET_CLASSES: List[str] = ["equity", "currency_pair", "digital_asset"]
EXECUTION_STATUSES: List[str] = ["live", "superseded", "voided"]

Side = Literal["buy", "sell"]
ValidityType = Literal["day", "gtc", "ioc", "fok"]
AssetClass = Literal["equity", "currency_pair", "digital_asset"]
OrderStatus = Literal["open", "partially_filled", "filled", "cancelled"]
ExecutionStatus = Literal["live", "superseded", "voided"]
ApprovalStanding = Literal["standing", "withdrawn", "superseded", "expired"]
NoticeStanding = Literal["withdrawn", "superseded", "expired"]
CancelReasonCode = Literal[
    "unfilled_remainder", "validity_expired", "approval_withdrawn", "operator_correction"
]
VoidReason = Literal[
    "wrong_order", "wrong_instrument", "wrong_side", "duplicate_fill", "pricing_error"
]
Currency = Literal["USD", "EUR", "GBP", "JPY"]

NEW_YORK_OFFSET = timedelta(hours=-4)  # EDT throughout the simulated July-September 2026 window


def _parse_instant(text: str) -> Optional[datetime]:
    """Parse an ISO-8601 instant, returning None when it is not a valid instant."""
    if not isinstance(text, str) or not text.strip():
        return None
    raw = text.strip()
    candidate = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _instant_to_utc(parsed: datetime) -> str:
    return parsed.astimezone(timezone.utc).isoformat()


def _parse_calendar_date(text: str) -> Optional[date]:
    if not isinstance(text, str):
        return None
    raw = text.strip()
    if len(raw) != 10 or raw[4] != "-" or raw[7] != "-":
        return None
    try:
        parsed = date.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.isoformat() != raw:
        return None
    return parsed


def _local_date_of(instant_iso: str) -> str:
    parsed = _parse_instant(instant_iso)
    if parsed is None:
        return ""
    return (parsed + NEW_YORK_OFFSET).date().isoformat()


def _local_rendering(instant_iso: str) -> str:
    parsed = _parse_instant(instant_iso)
    if parsed is None:
        return ""
    return (parsed + NEW_YORK_OFFSET).replace(tzinfo=None).isoformat() + "-04:00"


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float, Decimal)) and not isinstance(value, bool)


def _to_decimal(value: object) -> Optional[Decimal]:
    """Convert a JSON number to an exact Decimal without a binary-float detour."""
    if not _is_number(value):
        return None
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not dec.is_finite():
        return None
    return dec


def _dec_str(value: Decimal) -> str:
    """Canonical text for a Decimal used as a dict key."""
    normalized = value.normalize()
    return format(normalized, "f")


def _num(value: Decimal) -> float:
    return float(value)


def _err(code: str, message: str, field: str) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class RegistrationVersionSnapshot(BaseModel):
    """Earlier registration handoff values retained after a correction."""

    registration_version: int
    symbol: str
    quote_currency: str
    asset_class: str
    side: str
    approved_quantity: float
    approved_limit_price: float
    limit_currency: str
    validity_type: str
    valid_until: str
    valid_until_local: str
    replaced_at: str


class ApprovalStandingNotice(BaseModel):
    """Trader's mirror of a PortfolioBook withdrawal, supersession or expiry."""

    notice_ref: str
    approval_ref: str
    standing: NoticeStanding
    effective_at: str
    note: Optional[str] = None
    recorded_at: str
    superseded_by: Optional[str] = None


class ApprovedInstructionRegistration(BaseModel):
    """Local copy of PortfolioBook's approved instruction: the sole trading authority."""

    approval_ref: str
    registration_version: int = 1
    approved_quantity: float
    approved_limit_price: float
    limit_currency: Currency
    validity_type: ValidityType
    valid_until: str
    valid_until_local: str
    symbol: str
    quote_currency: Currency
    asset_class: AssetClass
    side: Side
    registered_at: str
    approval_standing: ApprovalStanding = "standing"
    current_notice_ref: Optional[str] = None
    last_order_ref: Optional[str] = None
    prior_versions: List[RegistrationVersionSnapshot] = Field(default_factory=list)


class OrderVersionSnapshot(BaseModel):
    """Earlier order terms retained after correct_order."""

    version: int
    quantity: float
    limit_price: float
    limit_currency: str
    valid_until: str
    replaced_at: str


class SimulatedOrder(BaseModel):
    """One simulated limit order placed against one registered approval."""

    order_ref: str
    approval_ref: str
    symbol: str
    quote_currency: Currency
    side: Side
    order_type: Literal["limit"] = "limit"
    quantity: float
    limit_price: float
    limit_currency: Currency
    validity_type: ValidityType
    valid_until: str
    status: OrderStatus = "open"
    filled_qty: float = 0.0
    filled_avg_price: Optional[float] = None
    leaves_qty: float
    cancelled_qty: float = 0.0
    submitted_at: str
    updated_at: str
    cancelled_at: Optional[str] = None
    cancel_reason_code: Optional[CancelReasonCode] = None
    version: int = 1
    prior_versions: List[OrderVersionSnapshot] = Field(default_factory=list)


class ExecutionVersionSnapshot(BaseModel):
    """Earlier execution values retained after correct_execution."""

    version: int
    filled_quantity: float
    price: float
    fee_usd: float
    trade_date: str
    executed_at: str
    status: Literal["superseded"] = "superseded"
    superseded_at: str


class Execution(BaseModel):
    """One venue fill for one order; the unit SettlementDesk settles."""

    execution_ref: str
    order_ref: str
    approval_ref: str
    symbol: str
    quote_currency: Currency
    side: Side
    filled_quantity: float
    price: float
    fee_usd: float
    trade_date: str
    executed_at: str
    venue_trade_ref: str
    status: ExecutionStatus = "live"
    version: int = 1
    prior_versions: List[ExecutionVersionSnapshot] = Field(default_factory=list)
    void_reason: Optional[VoidReason] = None
    recorded_at: str
    voided_at: Optional[str] = None


class MainModel(BaseModel):
    """Complete TradingDesk state."""

    current_time: str = "2026-07-20T14:00:00+00:00"
    order_seq: int = 0
    execution_seq: int = 0
    notice_seq: int = 0
    registrations: Dict[str, ApprovedInstructionRegistration] = Field(default_factory=dict)
    orders: Dict[str, SimulatedOrder] = Field(default_factory=dict)
    executions: Dict[str, Execution] = Field(default_factory=dict)
    notices: Dict[str, ApprovalStandingNotice] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    RegistrationVersionSnapshot,
    ApprovalStandingNotice,
    ApprovedInstructionRegistration,
    OrderVersionSnapshot,
    SimulatedOrder,
    ExecutionVersionSnapshot,
    Execution,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/registrations",
        "/orders",
        "/executions",
        "/notices",
    ],
    "advance": [
        "/current_time",
    ],
    "protected": [
        "/order_seq",
        "/execution_seq",
        "/notice_seq",
    ],
    "collections": {
        "/registrations": {"key": "approval_ref"},
        "/orders": {"key": "order_ref", "counter": "/order_seq"},
        "/executions": {"key": "execution_ref", "counter": "/execution_seq"},
        "/notices": {"key": "notice_ref", "counter": "/notice_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits (host owns permissions/counters)."""
    regs = after.get("registrations") or {}
    orders = after.get("orders") or {}
    executions = after.get("executions") or {}
    notices = after.get("notices") or {}

    for order_ref, order in orders.items():
        approval_ref = order.get("approval_ref")
        if approval_ref not in regs:
            raise ValueError(
                f"order {order_ref} field approval_ref={approval_ref!r} is not a registered "
                f"approval; use one of {sorted(regs)}"
            )
        reg = regs[approval_ref]
        if order.get("status") not in ("open", "partially_filled"):
            # Historical (filled/cancelled) orders keep the identity they copied at placement.
            continue
        if order.get("symbol") != reg.get("symbol"):
            raise ValueError(
                f"order {order_ref} field symbol={order.get('symbol')!r} must match approval "
                f"{approval_ref} symbol {reg.get('symbol')!r}"
            )
        if order.get("side") != reg.get("side"):
            raise ValueError(
                f"order {order_ref} field side={order.get('side')!r} must match approval "
                f"{approval_ref} side {reg.get('side')!r}"
            )
        if order.get("quote_currency") != reg.get("quote_currency"):
            raise ValueError(
                f"order {order_ref} field quote_currency={order.get('quote_currency')!r} must "
                f"match approval {approval_ref} quote_currency {reg.get('quote_currency')!r}"
            )

    for execution_ref, execution in executions.items():
        order_ref = execution.get("order_ref")
        if order_ref not in orders:
            raise ValueError(
                f"execution {execution_ref} field order_ref={order_ref!r} is not a known order; "
                f"use one of {sorted(orders)}"
            )
        order = orders[order_ref]
        if execution.get("approval_ref") != order.get("approval_ref"):
            raise ValueError(
                f"execution {execution_ref} field approval_ref must equal order {order_ref} "
                f"approval_ref {order.get('approval_ref')!r}"
            )
        if execution.get("symbol") != order.get("symbol"):
            raise ValueError(
                f"execution {execution_ref} field symbol must equal order {order_ref} symbol "
                f"{order.get('symbol')!r}"
            )
        if execution.get("side") != order.get("side"):
            raise ValueError(
                f"execution {execution_ref} field side must equal order {order_ref} side "
                f"{order.get('side')!r}"
            )
        if execution.get("trade_date") != _local_date_of(execution.get("executed_at", "")):
            raise ValueError(
                f"execution {execution_ref} field trade_date={execution.get('trade_date')!r} must "
                f"equal the America/New_York date of executed_at "
                f"{_local_date_of(execution.get('executed_at', ''))!r}"
            )

    for notice_ref, notice in notices.items():
        approval_ref = notice.get("approval_ref")
        if approval_ref not in regs:
            raise ValueError(
                f"notice {notice_ref} field approval_ref={approval_ref!r} is not a registered "
                f"approval; use one of {sorted(regs)}"
            )
        superseded_by = notice.get("superseded_by")
        if superseded_by is not None and superseded_by not in notices:
            raise ValueError(
                f"notice {notice_ref} field superseded_by={superseded_by!r} is not a known notice"
            )

    # A registration's stored standing must be a catalog value; the effective standing is
    # recomputed from the notices at read time.
    for approval_ref, reg in regs.items():
        if reg.get("approval_standing") not in APPROVAL_STANDINGS:
            raise ValueError(
                f"registration {approval_ref} field approval_standing="
                f"{reg.get('approval_standing')!r} must be one of {APPROVAL_STANDINGS}"
            )

    # Quantity conservation: no approval may be over-committed.
    for approval_ref, reg in regs.items():
        approved = Decimal(str(reg.get("approved_quantity", 0)))
        live_filled = Decimal("0")
        open_leaves = Decimal("0")
        for execution in executions.values():
            if execution.get("approval_ref") == approval_ref and execution.get("status") == "live":
                live_filled += Decimal(str(execution.get("filled_quantity", 0)))
        for order in orders.values():
            if order.get("approval_ref") != approval_ref:
                continue
            if order.get("status") in ("open", "partially_filled"):
                open_leaves += Decimal(str(order.get("leaves_qty", 0)))
        if live_filled + open_leaves > approved:
            raise ValueError(
                f"approval {approval_ref} field approved_quantity={approved} would be exceeded by "
                f"live fills {live_filled} plus open order leaves {open_leaves}; raise "
                f"approved_quantity to at least {live_filled + open_leaves}"
            )
        for order in orders.values():
            if order.get("approval_ref") != approval_ref:
                continue
            filled = Decimal(str(order.get("filled_qty", 0)))
            cancelled = Decimal(str(order.get("cancelled_qty", 0)))
            quantity = Decimal(str(order.get("quantity", 0)))
            if filled + cancelled > quantity:
                raise ValueError(
                    f"order {order.get('order_ref')} field quantity={quantity} is less than "
                    f"filled_qty {filled} plus cancelled_qty {cancelled}"
                )

    # Derived order totals must agree with their live execution rows.
    for order_ref, order in orders.items():
        live_total = sum(
            (
                Decimal(str(e.get("filled_quantity", 0)))
                for e in executions.values()
                if e.get("order_ref") == order_ref and e.get("status") == "live"
            ),
            Decimal("0"),
        )
        recorded = Decimal(str(order.get("filled_qty", 0)))
        if live_total != recorded:
            raise ValueError(
                f"order {order_ref} field filled_qty={recorded} must equal the sum of its live "
                f"execution quantities, {live_total}"
            )
        leaves = (
            Decimal(str(order.get("quantity", 0)))
            - recorded
            - Decimal(str(order.get("cancelled_qty", 0)))
        )
        if leaves < 0:
            leaves = Decimal("0")
        if Decimal(str(order.get("leaves_qty", 0))) != leaves:
            raise ValueError(
                f"order {order_ref} field leaves_qty={order.get('leaves_qty')} must equal quantity "
                f"minus filled_qty minus cancelled_qty, {leaves}"
            )


class TradingDesk:
    """Simulated order desk: approval registrations, limit orders, executions, cancels."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------
    # clock
    # ------------------------------------------------------------------
    def _now(self) -> str:
        return self.config.current_time

    def _now_dt(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            raise ValueError("current_time is not a valid ISO 8601 instant")
        return parsed

    def _local_today(self) -> str:
        return _local_date_of(self._now())

    def _alloc_ref(self, seq_field: str, prefix: str, width: int, taken: List[str]) -> str:
        """Deterministic id allocation that skips ids already present in state."""
        stamp = self._local_today().replace("-", "")
        seq = int(getattr(self.config, seq_field))
        candidate = ""
        while True:
            seq += 1
            candidate = f"{prefix}-{stamp}-{seq:0{width}d}"
            if candidate not in taken:
                break
        setattr(self.config, seq_field, seq)
        return candidate

    # ------------------------------------------------------------------
    # standing / notices
    # ------------------------------------------------------------------
    def _current_notice(self, approval_ref: str) -> Optional[ApprovalStandingNotice]:
        current: Optional[ApprovalStandingNotice] = None
        current_eff: Optional[datetime] = None
        for notice in self.config.notices.values():
            if notice.approval_ref != approval_ref or notice.superseded_by is not None:
                continue
            eff = _parse_instant(notice.effective_at)
            if eff is None:
                continue
            if current is None or current_eff is None or eff >= current_eff:
                current, current_eff = notice, eff
        return current

    def _standing(self, reg: ApprovedInstructionRegistration) -> str:
        """Effective standing: the latest notice already in force at current_time."""
        now = self._now_dt()
        best: Optional[ApprovalStandingNotice] = None
        best_eff: Optional[datetime] = None
        for notice in self.config.notices.values():
            if notice.approval_ref != reg.approval_ref:
                continue
            eff = _parse_instant(notice.effective_at)
            if eff is None or eff > now:
                continue
            if best is None or best_eff is None or eff >= best_eff:
                best, best_eff = notice, eff
        if best is not None:
            return best.standing
        return "standing"

    # ------------------------------------------------------------------
    # derived quantities
    # ------------------------------------------------------------------
    def _live_executions(self, order_ref: str) -> List[Execution]:
        rows = [
            e
            for e in self.config.executions.values()
            if e.order_ref == order_ref and e.status == "live"
        ]
        rows.sort(key=lambda e: (e.executed_at, e.execution_ref))
        return rows

    def _orders_for_approval(self, approval_ref: str) -> List[SimulatedOrder]:
        rows = [o for o in self.config.orders.values() if o.approval_ref == approval_ref]
        rows.sort(key=lambda o: (o.submitted_at, o.order_ref))
        return rows

    def _ordered_quantity(self, approval_ref: str) -> Decimal:
        total = Decimal("0")
        for order in self.config.orders.values():
            if order.approval_ref == approval_ref and order.status in ("open", "partially_filled"):
                total += Decimal(str(order.leaves_qty))
        return total

    def _filled_quantity(self, approval_ref: str) -> Decimal:
        total = Decimal("0")
        for execution in self.config.executions.values():
            if execution.approval_ref == approval_ref and execution.status == "live":
                total += Decimal(str(execution.filled_quantity))
        return total

    def _placeable(self, reg: ApprovedInstructionRegistration) -> Decimal:
        return (
            Decimal(str(reg.approved_quantity))
            - self._ordered_quantity(reg.approval_ref)
            - self._filled_quantity(reg.approval_ref)
        )

    def _apply_order_accounting(self, order: SimulatedOrder) -> None:
        """Recompute filled/leaves/average/status from the order's live executions only."""
        live = self._live_executions(order.order_ref)
        filled = sum((Decimal(str(e.filled_quantity)) for e in live), Decimal("0"))
        notional = sum(
            (Decimal(str(e.price)) * Decimal(str(e.filled_quantity)) for e in live), Decimal("0")
        )
        quantity = Decimal(str(order.quantity))
        cancelled = Decimal(str(order.cancelled_qty))
        leaves = quantity - filled - cancelled
        if leaves < 0:
            leaves = Decimal("0")
        order.filled_qty = _num(filled)
        if filled > 0:
            avg = (notional / filled).quantize(Decimal("0.0000000001"), rounding=ROUND_HALF_UP)
            order.filled_avg_price = _num(avg)
        else:
            order.filled_avg_price = None
        order.leaves_qty = _num(leaves)
        if cancelled > 0:
            order.status = "cancelled"
        elif filled == quantity:
            order.status = "filled"
        elif filled > 0:
            order.status = "partially_filled"
        else:
            order.status = "open"

    def _derived_outcome(self, order: SimulatedOrder) -> str:
        if order.status == "filled":
            return "fully_filled"
        if order.status == "cancelled":
            if Decimal(str(order.filled_qty)) > 0:
                return "partially_filled_and_cancelled"
            return "cancelled_unfilled"
        return "working"

    # ------------------------------------------------------------------
    # serializers
    # ------------------------------------------------------------------
    def _notice_payload(self, notice: ApprovalStandingNotice) -> dict:
        return {
            "notice_ref": notice.notice_ref,
            "approval_ref": notice.approval_ref,
            "standing": notice.standing,
            "effective_at": notice.effective_at,
            "note": notice.note,
            "recorded_at": notice.recorded_at,
            "superseded_by": notice.superseded_by,
        }

    def _reg_payload(self, reg: ApprovedInstructionRegistration) -> dict:
        ordered = self._ordered_quantity(reg.approval_ref)
        filled = self._filled_quantity(reg.approval_ref)
        return {
            "approval_ref": reg.approval_ref,
            "registration_version": reg.registration_version,
            "approved_quantity": reg.approved_quantity,
            "approved_limit_price": reg.approved_limit_price,
            "limit_currency": reg.limit_currency,
            "validity_type": reg.validity_type,
            "valid_until": reg.valid_until,
            "valid_until_local": reg.valid_until_local,
            "symbol": reg.symbol,
            "quote_currency": reg.quote_currency,
            "asset_class": reg.asset_class,
            "side": reg.side,
            "registered_at": reg.registered_at,
            "approval_standing": self._standing(reg),
            "current_notice_ref": reg.current_notice_ref,
            "ordered_quantity": _num(ordered),
            "filled_quantity": _num(filled),
            "placeable_quantity": _num(Decimal(str(reg.approved_quantity)) - ordered - filled),
            "last_order_ref": reg.last_order_ref,
            "prior_versions": [v.model_dump() for v in reg.prior_versions],
        }

    def _order_summary(self, order: SimulatedOrder) -> dict:
        return {
            "order_ref": order.order_ref,
            "status": order.status,
            "quantity": order.quantity,
            "filled_qty": order.filled_qty,
            "filled_avg_price": order.filled_avg_price,
            "leaves_qty": order.leaves_qty,
            "cancelled_qty": order.cancelled_qty,
        }

    def _order_payload(self, order: SimulatedOrder) -> dict:
        reg = self.config.registrations.get(order.approval_ref)
        return {
            "order_ref": order.order_ref,
            "approval_ref": order.approval_ref,
            "symbol": order.symbol,
            "quote_currency": order.quote_currency,
            "side": order.side,
            "order_type": order.order_type,
            "quantity": order.quantity,
            "limit_price": order.limit_price,
            "limit_currency": order.limit_currency,
            "validity_type": order.validity_type,
            "valid_until": order.valid_until,
            "status": order.status,
            "filled_qty": order.filled_qty,
            "filled_avg_price": order.filled_avg_price,
            "leaves_qty": order.leaves_qty,
            "cancelled_qty": order.cancelled_qty,
            "submitted_at": order.submitted_at,
            "updated_at": order.updated_at,
            "cancelled_at": order.cancelled_at,
            "cancel_reason_code": order.cancel_reason_code,
            "version": order.version,
            "prior_versions": [v.model_dump() for v in order.prior_versions],
            "approved_quantity": reg.approved_quantity if reg is not None else None,
            "approval_standing": self._standing(reg) if reg is not None else None,
            "derived_outcome": self._derived_outcome(order),
        }

    def _execution_payload(self, execution: Execution) -> dict:
        return {
            "execution_ref": execution.execution_ref,
            "order_ref": execution.order_ref,
            "approval_ref": execution.approval_ref,
            "symbol": execution.symbol,
            "quote_currency": execution.quote_currency,
            "side": execution.side,
            "filled_quantity": execution.filled_quantity,
            "price": execution.price,
            "fee_usd": execution.fee_usd,
            "trade_date": execution.trade_date,
            "executed_at": execution.executed_at,
            "venue_trade_ref": execution.venue_trade_ref,
            "status": execution.status,
            "version": execution.version,
            "prior_versions": [v.model_dump() for v in execution.prior_versions],
            "void_reason": execution.void_reason,
            "recorded_at": execution.recorded_at,
            "voided_at": execution.voided_at,
        }

    def _execution_row(self, execution: Execution) -> dict:
        return {
            "execution_ref": execution.execution_ref,
            "order_ref": execution.order_ref,
            "approval_ref": execution.approval_ref,
            "symbol": execution.symbol,
            "side": execution.side,
            "filled_quantity": execution.filled_quantity,
            "price": execution.price,
            "fee_usd": execution.fee_usd,
            "trade_date": execution.trade_date,
            "status": execution.status,
            "version": execution.version,
        }

    # ------------------------------------------------------------------
    # shared validation helpers
    # ------------------------------------------------------------------
    def _check_handoff(
        self,
        approved_quantity,
        approved_limit_price,
        limit_currency,
        validity_type,
        valid_until,
        valid_until_local,
        symbol,
        quote_currency,
        asset_class,
        side,
    ):
        """Validate the approval handoff fields. Returns (error, normalized)."""
        if not isinstance(symbol, str):
            return _err("invalid_type", "symbol must be a string.", "symbol"), {}
        qty = _to_decimal(approved_quantity)
        if qty is None:
            return _err("invalid_type", "approved_quantity must be a number.", "approved_quantity"), {}
        if qty <= 0:
            return _err("invalid_quantity", "approved_quantity must be positive.", "approved_quantity"), {}
        price = _to_decimal(approved_limit_price)
        if price is None:
            return _err("invalid_type", "approved_limit_price must be a number.", "approved_limit_price"), {}
        if price <= 0:
            return _err(
                "invalid_price", "approved_limit_price must be positive.", "approved_limit_price"
            ), {}
        if not isinstance(limit_currency, str) or limit_currency not in CURRENCIES:
            return _err(
                "unknown_currency",
                "limit_currency is not in the supported ISO 4217 catalog.",
                "limit_currency",
            ), {}
        if not isinstance(quote_currency, str) or quote_currency not in CURRENCIES:
            return _err(
                "unknown_currency",
                "quote_currency is not in the supported ISO 4217 catalog.",
                "quote_currency",
            ), {}
        if limit_currency != quote_currency:
            return _err(
                "currency_mismatch",
                "limit_currency must equal the instrument quote currency; this desk performs no "
                "conversion.",
                "limit_currency",
            ), {}
        if not isinstance(validity_type, str) or validity_type not in VALIDITY_TYPES:
            return _err(
                "unknown_validity_type",
                "validity_type must be one of day, gtc, ioc, fok.",
                "validity_type",
            ), {}
        if not isinstance(asset_class, str) or asset_class not in ASSET_CLASSES:
            return _err(
                "unknown_asset_class",
                "asset_class must be equity, currency_pair or digital_asset.",
                "asset_class",
            ), {}
        if not isinstance(side, str) or side not in SIDES:
            return _err("unknown_side", "side must be buy or sell.", "side"), {}
        until = _parse_instant(valid_until) if isinstance(valid_until, str) else None
        if until is None:
            return _err(
                "invalid_instant",
                "valid_until must be an ISO 8601 instant with a UTC offset.",
                "valid_until",
            ), {}
        if until <= self._now_dt():
            return _err(
                "validity_already_expired",
                "valid_until must be after current_time.",
                "valid_until",
            ), {}
        local = _parse_instant(valid_until_local) if isinstance(valid_until_local, str) else None
        if local is None:
            return _err(
                "invalid_instant",
                "valid_until_local must be an ISO 8601 instant with a UTC offset.",
                "valid_until_local",
            ), {}
        if local != until:
            return _err(
                "instant_mismatch",
                "valid_until_local must denote the same instant as valid_until.",
                "valid_until_local",
            ), {}
        return None, {
            "approved_quantity": qty,
            "approved_limit_price": price,
            "limit_currency": limit_currency,
            "validity_type": validity_type,
            "valid_until": _instant_to_utc(until),
            "valid_until_local": valid_until_local,
            "symbol": symbol,
            "quote_currency": quote_currency,
            "asset_class": asset_class,
            "side": side,
            "valid_until_dt": until,
        }

    # ==================================================================
    # tools
    # ==================================================================

    @tool
    def get_trading_reference_data(self) -> dict:
        """Returns the closed catalogs every other tool validates against plus the desk clock.

        Returns:
            dict: the catalogs (sides, order_types, validity_types, order_statuses,
            cancel_reason_codes, void_reasons, approval_standings, currencies, asset_classes,
            execution_statuses) and a clock block with current_time (UTC) and its
            America/New_York rendering.
        """
        return {
            "sides": list(SIDES),
            "order_types": list(ORDER_TYPES),
            "validity_types": list(VALIDITY_TYPES),
            "order_statuses": list(ORDER_STATUSES),
            "cancel_reason_codes": list(CANCEL_REASON_CODES),
            "void_reasons": list(VOID_REASONS),
            "approval_standings": list(APPROVAL_STANDINGS),
            "currencies": list(CURRENCIES),
            "asset_classes": list(ASSET_CLASSES),
            "execution_statuses": list(EXECUTION_STATUSES),
            "clock": {
                "current_time": self._now(),
                "local_time": _local_rendering(self._now()),
                "time_zone": "America/New_York",
                "utc_offset": "-04:00",
            },
        }

    @tool
    def register_approved_instruction(
        self,
        approval_ref: str,
        approved_quantity: float,
        approved_limit_price: float,
        limit_currency: str,
        validity_type: str,
        valid_until: str,
        valid_until_local: str,
        symbol: str,
        quote_currency: str,
        asset_class: str,
        side: str,
    ) -> dict:
        """Registers PortfolioBook's approved instruction as the desk's trading authority.

        The approval reference, approved quantity, limit price and currency, validity and
        instrument identity must all come from the approved instruction the portfolio manager
        issued. Re-registering the same approval_ref with identical fixed values returns the
        existing registration and creates nothing.

        Args:
            approval_ref: PortfolioBook's approved instruction reference.
            approved_quantity: Maximum total quantity authorised, in the instrument base unit;
                positive.
            approved_limit_price: Approved limit price per base unit, in limit_currency; positive.
            limit_currency: ISO 4217 currency of the approved limit price; must equal
                quote_currency because this desk performs no conversion.
            validity_type: day, gtc, ioc or fok.
            valid_until: UTC ISO 8601 instant at which the approval expires; after current_time.
            valid_until_local: America/New_York ISO 8601 rendering of the same instant.
            symbol: Instrument symbol named by the approval, e.g. BTC/USD.
            quote_currency: ISO 4217 quote currency of the instrument.
            asset_class: equity, currency_pair or digital_asset.
            side: buy or sell.

        Returns:
            dict: the full registration including approval_standing, ordered_quantity,
            filled_quantity and placeable_quantity, or an error envelope.
        """
        if not isinstance(approval_ref, str):
            return _err("invalid_type", "approval_ref must be a string.", "approval_ref")
        error, info = self._check_handoff(
            approved_quantity,
            approved_limit_price,
            limit_currency,
            validity_type,
            valid_until,
            valid_until_local,
            symbol,
            quote_currency,
            asset_class,
            side,
        )
        if error is not None:
            return error

        existing = self.config.registrations.get(approval_ref)
        if existing is not None:
            same = (
                Decimal(str(existing.approved_quantity)) == info["approved_quantity"]
                and Decimal(str(existing.approved_limit_price)) == info["approved_limit_price"]
                and existing.limit_currency == info["limit_currency"]
                and existing.validity_type == info["validity_type"]
                and existing.symbol == info["symbol"]
                and existing.quote_currency == info["quote_currency"]
                and existing.asset_class == info["asset_class"]
                and existing.side == info["side"]
                and _parse_instant(existing.valid_until) == info["valid_until_dt"]
                and _parse_instant(existing.valid_until_local) == info["valid_until_dt"]
            )
            if same:
                return self._reg_payload(existing)
            return _err(
                "approval_already_registered",
                "This approval_ref is already registered with different fixed values; correct the "
                "registration with correct_approved_instruction instead of re-registering.",
                "approval_ref",
            )

        reg = ApprovedInstructionRegistration(
            approval_ref=approval_ref,
            registration_version=1,
            approved_quantity=_num(info["approved_quantity"]),
            approved_limit_price=_num(info["approved_limit_price"]),
            limit_currency=info["limit_currency"],
            validity_type=info["validity_type"],
            valid_until=info["valid_until"],
            valid_until_local=info["valid_until_local"],
            symbol=info["symbol"],
            quote_currency=info["quote_currency"],
            asset_class=info["asset_class"],
            side=info["side"],
            registered_at=self._now(),
            approval_standing="standing",
            current_notice_ref=None,
            last_order_ref=None,
            prior_versions=[],
        )
        self.config.registrations[approval_ref] = reg
        return self._reg_payload(reg)

    @tool
    def correct_approved_instruction(
        self,
        approval_ref: str,
        approved_quantity: float,
        approved_limit_price: float,
        limit_currency: str,
        validity_type: str,
        valid_until: str,
        valid_until_local: str,
        symbol: str,
        quote_currency: str,
        asset_class: str,
        side: str,
    ) -> dict:
        """Corrects a mis-keyed local registration before it is used, keeping the approval_ref.

        Allowed only while the approval is standing, unexpired, has no live order and no filled
        quantity. The replaced handoff values are retained in prior_versions.

        Args:
            approval_ref: The registration to correct.
            approved_quantity: Corrected approved quantity; positive.
            approved_limit_price: Corrected approved limit price in limit_currency; positive.
            limit_currency: Corrected ISO 4217 limit currency; must equal quote_currency.
            validity_type: Corrected validity style: day, gtc, ioc or fok.
            valid_until: Corrected UTC ISO 8601 expiry instant; after current_time.
            valid_until_local: America/New_York rendering of the corrected valid_until.
            symbol: Corrected instrument symbol.
            quote_currency: Corrected ISO 4217 quote currency.
            asset_class: Corrected instrument class.
            side: Corrected direction, buy or sell.

        Returns:
            dict: the corrected registration with registration_version and prior_versions, or an
            error envelope.
        """
        if not isinstance(approval_ref, str):
            return _err("invalid_type", "approval_ref must be a string.", "approval_ref")
        reg = self.config.registrations.get(approval_ref)
        if reg is None:
            return _err("not_found", "No registration exists for this approval_ref.", "approval_ref")
        if self._standing(reg) != "standing":
            return _err(
                "approval_not_standing",
                "The approval is no longer standing and its terms cannot be corrected.",
                "approval_ref",
            )
        until_existing = _parse_instant(reg.valid_until)
        if until_existing is not None and self._now_dt() >= until_existing:
            return _err(
                "validity_already_expired",
                "The approval's valid_until has passed; its terms cannot be corrected.",
                "approval_ref",
            )
        live_orders = [
            o for o in self._orders_for_approval(approval_ref) if o.status in ("open", "partially_filled")
        ]
        if live_orders:
            return _err(
                "approval_quantity_committed",
                "The approval has a live order; cancel the unfilled remainder before correcting the "
                "registration.",
                "approval_ref",
            )
        if self._filled_quantity(approval_ref) > 0:
            return _err(
                "approval_quantity_committed",
                "The approval already has filled quantity; a correction would change what those "
                "fills mean.",
                "approval_ref",
            )
        error, info = self._check_handoff(
            approved_quantity,
            approved_limit_price,
            limit_currency,
            validity_type,
            valid_until,
            valid_until_local,
            symbol,
            quote_currency,
            asset_class,
            side,
        )
        if error is not None:
            return error

        reg.prior_versions.append(
            RegistrationVersionSnapshot(
                registration_version=reg.registration_version,
                symbol=reg.symbol,
                quote_currency=reg.quote_currency,
                asset_class=reg.asset_class,
                side=reg.side,
                approved_quantity=reg.approved_quantity,
                approved_limit_price=reg.approved_limit_price,
                limit_currency=reg.limit_currency,
                validity_type=reg.validity_type,
                valid_until=reg.valid_until,
                valid_until_local=reg.valid_until_local,
                replaced_at=self._now(),
            )
        )
        reg.registration_version += 1
        reg.approved_quantity = _num(info["approved_quantity"])
        reg.approved_limit_price = _num(info["approved_limit_price"])
        reg.limit_currency = info["limit_currency"]
        reg.validity_type = info["validity_type"]
        reg.valid_until = info["valid_until"]
        reg.valid_until_local = info["valid_until_local"]
        reg.symbol = info["symbol"]
        reg.quote_currency = info["quote_currency"]
        reg.asset_class = info["asset_class"]
        reg.side = info["side"]
        return self._reg_payload(reg)

    @tool
    def record_approval_standing(
        self,
        approval_ref: str,
        standing: str,
        effective_at: str,
        note: Optional[str] = None,
    ) -> dict:
        """Mirrors PortfolioBook's withdrawal, supersession or expiry of a registered approval.

        Blocks every later placement at once and flags open orders, but changes no approval term,
        voids no fill and cancels no order; the trader must still cancel the open remainder.

        Args:
            approval_ref: The registered approval the notice applies to.
            standing: withdrawn, superseded or expired.
            effective_at: UTC ISO 8601 instant from which the standing applies; at or before
                current_time and not before the registration's registered_at.
            note: Optional free-text context copied from PortfolioBook's notice.

        Returns:
            dict: the notice with its notice_ref plus the registration's new standing and its
            open_order_refs, or an error envelope.
        """
        if not isinstance(approval_ref, str):
            return _err("invalid_type", "approval_ref must be a string.", "approval_ref")
        reg = self.config.registrations.get(approval_ref)
        if reg is None:
            return _err("not_found", "No registration exists for this approval_ref.", "approval_ref")
        if not isinstance(standing, str) or standing not in NOTICE_STANDINGS:
            return _err(
                "unknown_standing",
                "standing must be withdrawn, superseded or expired; standing is only the initial "
                "state and is never recorded as a notice.",
                "standing",
            )
        eff = _parse_instant(effective_at) if isinstance(effective_at, str) else None
        if eff is None:
            return _err(
                "invalid_instant",
                "effective_at must be an ISO 8601 instant with a UTC offset.",
                "effective_at",
            )
        if eff > self._now_dt():
            return _err(
                "effective_at_in_future",
                "effective_at must be at or before current_time.",
                "effective_at",
            )
        registered = _parse_instant(reg.registered_at)
        if registered is not None and eff < registered:
            return _err(
                "effective_at_too_early",
                "effective_at must not be before the registration's registered_at.",
                "effective_at",
            )
        previous = self._current_notice(approval_ref)
        if previous is not None:
            previous_eff = _parse_instant(previous.effective_at)
            if previous_eff is not None and eff < previous_eff:
                return _err(
                    "effective_at_too_early",
                    "effective_at must not be earlier than the currently effective notice.",
                    "effective_at",
                )
            if previous.standing == standing:
                return _err(
                    "standing_unchanged",
                    "The approval already carries this effective standing.",
                    "standing",
                )
        if note is not None and not isinstance(note, str):
            return _err("invalid_type", "note must be a string when supplied.", "note")

        notice_ref = self._alloc_ref(
            "notice_seq", "NOT", 3, sorted(self.config.notices.keys())
        )
        notice = ApprovalStandingNotice(
            notice_ref=notice_ref,
            approval_ref=approval_ref,
            standing=standing,
            effective_at=_instant_to_utc(eff),
            note=note,
            recorded_at=self._now(),
            superseded_by=None,
        )
        if previous is not None:
            previous.superseded_by = notice_ref
        self.config.notices[notice_ref] = notice
        reg.current_notice_ref = notice_ref
        reg.approval_standing = standing

        payload = self._notice_payload(notice)
        payload["registration"] = {
            "approval_ref": reg.approval_ref,
            "approval_standing": self._standing(reg),
            "current_notice_ref": reg.current_notice_ref,
            "open_order_refs": [
                o.order_ref
                for o in self._orders_for_approval(approval_ref)
                if o.status in ("open", "partially_filled")
            ],
        }
        return payload

    @tool
    def place_order(
        self,
        approval_ref: str,
        quantity: float,
        limit_price: float,
        limit_currency: str,
    ) -> dict:
        """Places one simulated limit order against a registered approval, committing the quantity.

        The order may not exceed the approval's placeable quantity, must be priced in the
        approval's quote currency, and a buy limit may not sit above (nor a sell limit below) the
        approved limit price. Symbol, side and validity are copied from the registration.

        Args:
            approval_ref: The registered approval authorising this order.
            quantity: Order quantity in the instrument base unit; positive and no greater than the
                current placeable_quantity.
            limit_price: Limit price per base unit in limit_currency.
            limit_currency: ISO 4217 currency of the limit price; must equal the approval's
                quote_currency.

        Returns:
            dict: the new order with order_ref, status, leaves_qty and
            placeable_quantity_remaining, or an error envelope.
        """
        if not isinstance(approval_ref, str):
            return _err("invalid_type", "approval_ref must be a string.", "approval_ref")
        reg = self.config.registrations.get(approval_ref)
        if reg is None:
            return _err("not_found", "No registration exists for this approval_ref.", "approval_ref")
        qty = _to_decimal(quantity)
        if qty is None:
            return _err("invalid_type", "quantity must be a number.", "quantity")
        if qty <= 0:
            return _err("invalid_quantity", "quantity must be positive.", "quantity")
        price = _to_decimal(limit_price)
        if price is None:
            return _err("invalid_type", "limit_price must be a number.", "limit_price")
        if price <= 0:
            return _err("invalid_price", "limit_price must be positive.", "limit_price")
        if not isinstance(limit_currency, str) or limit_currency not in CURRENCIES:
            return _err(
                "unknown_currency",
                "limit_currency is not in the supported ISO 4217 catalog.",
                "limit_currency",
            )
        if self._standing(reg) != "standing":
            return _err(
                "approval_not_standing",
                "The approval is not standing; no further order may be placed against it.",
                "approval_ref",
            )
        until = _parse_instant(reg.valid_until)
        if until is not None and self._now_dt() >= until:
            return _err(
                "approval_expired",
                "The approval's valid_until has passed; no order may be placed at or after it.",
                "approval_ref",
            )
        placeable = self._placeable(reg)
        if qty > placeable:
            return _err(
                "quantity_exceeds_approval",
                f"quantity exceeds the approval's placeable quantity of {_dec_str(placeable)}.",
                "quantity",
            )
        if limit_currency != reg.quote_currency:
            return _err(
                "currency_mismatch",
                "limit_currency must equal the approval's quote_currency; this desk performs no "
                "conversion.",
                "limit_currency",
            )
        approved_limit = Decimal(str(reg.approved_limit_price))
        if reg.side == "buy" and price > approved_limit:
            return _err(
                "price_outside_approval",
                f"A buy limit price may not exceed the approved limit price of "
                f"{_dec_str(approved_limit)} {reg.limit_currency}.",
                "limit_price",
            )
        if reg.side == "sell" and price < approved_limit:
            return _err(
                "price_outside_approval",
                f"A sell limit price may not be below the approved limit price of "
                f"{_dec_str(approved_limit)} {reg.limit_currency}.",
                "limit_price",
            )

        order_ref = self._alloc_ref(
            "order_seq", "ORD", 4, sorted(self.config.orders.keys())
        )
        order = SimulatedOrder(
            order_ref=order_ref,
            approval_ref=reg.approval_ref,
            symbol=reg.symbol,
            quote_currency=reg.quote_currency,
            side=reg.side,
            order_type="limit",
            quantity=_num(qty),
            limit_price=_num(price),
            limit_currency=reg.limit_currency,
            validity_type=reg.validity_type,
            valid_until=reg.valid_until,
            status="open",
            filled_qty=0.0,
            filled_avg_price=None,
            leaves_qty=_num(qty),
            cancelled_qty=0.0,
            submitted_at=self._now(),
            updated_at=self._now(),
            cancelled_at=None,
            cancel_reason_code=None,
            version=1,
            prior_versions=[],
        )
        self.config.orders[order_ref] = order
        reg.last_order_ref = order_ref

        payload = self._order_payload(order)
        payload["placeable_quantity_remaining"] = _num(self._placeable(reg))
        return payload

    @tool
    def correct_order(
        self,
        order_ref: str,
        quantity: float,
        limit_price: float,
        limit_currency: str,
        valid_until: str,
    ) -> dict:
        """Corrects an open, unfilled order's quantity, limit price and validity end in place.

        The order_ref is unchanged so execution and settlement links stay intact. Refused once any
        execution exists, since a correction would change what a fill means.

        Args:
            order_ref: The order to correct.
            quantity: Corrected quantity in the base unit; positive and within the approval's
                placeable quantity plus this order's own leaves.
            limit_price: Corrected limit price in limit_currency per base unit.
            limit_currency: ISO 4217 currency of the limit price; must equal the order's
                quote_currency.
            valid_until: Corrected UTC ISO 8601 validity end; after current_time and no later than
                the approval's valid_until.

        Returns:
            dict: the corrected order with its new version and prior_versions, or an error
            envelope.
        """
        if not isinstance(order_ref, str):
            return _err("invalid_type", "order_ref must be a string.", "order_ref")
        order = self.config.orders.get(order_ref)
        if order is None:
            return _err("not_found", "No order exists for this order_ref.", "order_ref")
        reg = self.config.registrations.get(order.approval_ref)
        if reg is None:
            return _err(
                "approval_not_found",
                "The order's approval registration is missing.",
                "order_ref",
            )
        if any(e.order_ref == order_ref for e in self.config.executions.values()):
            return _err(
                "order_already_filled",
                "The order has executions and cannot be corrected; void the executions or place a "
                "new order.",
                "order_ref",
            )
        if order.status != "open" or Decimal(str(order.filled_qty)) != 0:
            return _err(
                "order_not_correctable",
                "Only an open order with no fills can be corrected.",
                "order_ref",
            )
        if self._standing(reg) != "standing":
            return _err(
                "approval_not_standing",
                "The approval is not standing; the order terms cannot be corrected.",
                "order_ref",
            )
        reg_until = _parse_instant(reg.valid_until)
        if reg_until is not None and self._now_dt() >= reg_until:
            return _err(
                "approval_expired",
                "The approval's valid_until has passed; the order terms cannot be corrected.",
                "order_ref",
            )
        qty = _to_decimal(quantity)
        if qty is None:
            return _err("invalid_type", "quantity must be a number.", "quantity")
        if qty <= 0:
            return _err("invalid_quantity", "quantity must be positive.", "quantity")
        price = _to_decimal(limit_price)
        if price is None:
            return _err("invalid_type", "limit_price must be a number.", "limit_price")
        if price <= 0:
            return _err("invalid_price", "limit_price must be positive.", "limit_price")
        if not isinstance(limit_currency, str) or limit_currency not in CURRENCIES:
            return _err(
                "unknown_currency",
                "limit_currency is not in the supported ISO 4217 catalog.",
                "limit_currency",
            )
        if limit_currency != order.quote_currency:
            return _err(
                "currency_mismatch",
                "limit_currency must equal the order's quote_currency; this desk performs no "
                "conversion.",
                "limit_currency",
            )
        capacity = self._placeable(reg) + Decimal(str(order.leaves_qty))
        if qty > capacity:
            return _err(
                "quantity_exceeds_approval",
                f"quantity exceeds the approval's remaining capacity of {_dec_str(capacity)}.",
                "quantity",
            )
        approved_limit = Decimal(str(reg.approved_limit_price))
        if order.side == "buy" and price > approved_limit:
            return _err(
                "price_outside_approval",
                f"A buy limit price may not exceed the approved limit price of "
                f"{_dec_str(approved_limit)} {reg.limit_currency}.",
                "limit_price",
            )
        if order.side == "sell" and price < approved_limit:
            return _err(
                "price_outside_approval",
                f"A sell limit price may not be below the approved limit price of "
                f"{_dec_str(approved_limit)} {reg.limit_currency}.",
                "limit_price",
            )
        until = _parse_instant(valid_until) if isinstance(valid_until, str) else None
        if until is None:
            return _err(
                "invalid_instant",
                "valid_until must be an ISO 8601 instant with a UTC offset.",
                "valid_until",
            )
        if until <= self._now_dt():
            return _err(
                "validity_already_expired",
                "valid_until must be after current_time.",
                "valid_until",
            )
        if reg_until is not None and until > reg_until:
            return _err(
                "validity_beyond_approval",
                "valid_until may not be later than the approval's valid_until.",
                "valid_until",
            )

        order.prior_versions.append(
            OrderVersionSnapshot(
                version=order.version,
                quantity=order.quantity,
                limit_price=order.limit_price,
                limit_currency=order.limit_currency,
                valid_until=order.valid_until,
                replaced_at=self._now(),
            )
        )
        order.version += 1
        order.quantity = _num(qty)
        order.limit_price = _num(price)
        order.valid_until = _instant_to_utc(until)
        order.updated_at = self._now()
        self._apply_order_accounting(order)
        return self._order_payload(order)

    @tool
    def cancel_order(self, order_ref: str, reason_code: str) -> dict:
        """Cancels the unfilled remainder of an open or partially filled order.

        The filled quantity is preserved and no execution is created for the cancelled remainder;
        the cancelled quantity is released back to the approval so a replacement order is possible.

        Args:
            order_ref: The order whose unfilled remainder is cancelled.
            reason_code: unfilled_remainder, validity_expired, approval_withdrawn or
                operator_correction. validity_expired requires current_time at or after the
                order's valid_until; approval_withdrawn requires a non-standing approval.

        Returns:
            dict: the cancelled order with cancelled_qty, derived_outcome and the registration's
            remaining placeable quantity, or an error envelope.
        """
        if not isinstance(order_ref, str):
            return _err("invalid_type", "order_ref must be a string.", "order_ref")
        order = self.config.orders.get(order_ref)
        if order is None:
            return _err("not_found", "No order exists for this order_ref.", "order_ref")
        if not isinstance(reason_code, str) or reason_code not in CANCEL_REASON_CODES:
            return _err(
                "unknown_cancel_reason",
                "reason_code must be unfilled_remainder, validity_expired, approval_withdrawn or "
                "operator_correction.",
                "reason_code",
            )
        if order.status not in ("open", "partially_filled"):
            return _err(
                "order_not_cancelable",
                "Only open or partially filled orders can be cancelled.",
                "order_ref",
            )
        reg = self.config.registrations.get(order.approval_ref)
        if reason_code == "validity_expired":
            until = _parse_instant(order.valid_until)
            if until is None or self._now_dt() < until:
                return _err(
                    "validity_not_expired",
                    "validity_expired is accepted only once current_time has reached the order's "
                    "valid_until.",
                    "reason_code",
                )
        if reason_code == "approval_withdrawn":
            if reg is None or self._standing(reg) == "standing":
                return _err(
                    "approval_still_standing",
                    "approval_withdrawn requires a recorded withdrawal, supersession or expiry of "
                    "the approval.",
                    "reason_code",
                )

        leaves = Decimal(str(order.leaves_qty))
        order.cancelled_qty = _num(Decimal(str(order.cancelled_qty)) + leaves)
        order.cancelled_at = self._now()
        order.updated_at = self._now()
        order.cancel_reason_code = reason_code
        self._apply_order_accounting(order)

        payload = self._order_payload(order)
        payload["registration_placeable_quantity"] = (
            _num(self._placeable(reg)) if reg is not None else None
        )
        return payload

    # ------------------------------------------------------------------
    # execution validation shared by record_execution / correct_execution
    # ------------------------------------------------------------------
    def _check_fill(
        self,
        order: SimulatedOrder,
        filled_quantity,
        price,
        fee_usd,
        executed_at,
        other_live: Optional[Execution] = None,
    ):
        """Validate one fill against its order. Returns (error, normalized)."""
        qty = _to_decimal(filled_quantity)
        if qty is None:
            return _err("invalid_type", "filled_quantity must be a number.", "filled_quantity"), {}
        if qty <= 0:
            return _err(
                "invalid_quantity", "filled_quantity must be positive.", "filled_quantity"
            ), {}
        price_dec = _to_decimal(price)
        if price_dec is None:
            return _err("invalid_type", "price must be a number.", "price"), {}
        if price_dec <= 0:
            return _err("invalid_price", "price must be positive.", "price"), {}
        fee = _to_decimal(fee_usd)
        if fee is None:
            return _err("invalid_type", "fee_usd must be a number.", "fee_usd"), {}
        if fee < 0:
            return _err("invalid_fee", "fee_usd must be zero or positive.", "fee_usd"), {}
        instant = _parse_instant(executed_at) if isinstance(executed_at, str) else None
        if instant is None:
            return _err(
                "invalid_instant",
                "executed_at must be an ISO 8601 instant with a UTC offset.",
                "executed_at",
            ), {}
        submitted = _parse_instant(order.submitted_at)
        if submitted is not None and instant < submitted:
            return _err(
                "executed_before_order",
                "executed_at may not be before the order's submitted_at.",
                "executed_at",
            ), {}
        if instant > self._now_dt():
            return _err(
                "executed_in_future",
                "executed_at may not be after current_time.",
                "executed_at",
            ), {}
        until = _parse_instant(order.valid_until)
        if until is not None and instant >= until:
            return _err(
                "executed_after_validity",
                "executed_at must be strictly before the order's valid_until.",
                "executed_at",
            ), {}
        limit = Decimal(str(order.limit_price))
        if order.side == "buy" and price_dec > limit:
            return _err(
                "price_outside_limit",
                f"A buy fill may not exceed the order's limit price of {_dec_str(limit)}.",
                "price",
            ), {}
        if order.side == "sell" and price_dec < limit:
            return _err(
                "price_outside_limit",
                f"A sell fill may not be below the order's limit price of {_dec_str(limit)}.",
                "price",
            ), {}
        others = [
            e
            for e in self._live_executions(order.order_ref)
            if other_live is None or e.execution_ref != other_live.execution_ref
        ]
        other_qty = sum((Decimal(str(e.filled_quantity)) for e in others), Decimal("0"))
        capacity = Decimal(str(order.quantity)) - Decimal(str(order.cancelled_qty)) - other_qty
        if qty > capacity:
            return _err(
                "quantity_exceeds_leaves",
                f"filled_quantity exceeds the order's remaining capacity of {_dec_str(capacity)}.",
                "filled_quantity",
            ), {}
        return None, {
            "filled_quantity": qty,
            "price": price_dec,
            "fee_usd": fee,
            "executed_at": _instant_to_utc(instant),
            "trade_date": (instant + NEW_YORK_OFFSET).date().isoformat(),
        }

    @tool
    def record_execution(
        self,
        order_ref: str,
        filled_quantity: float,
        price: float,
        fee_usd: float,
        executed_at: str,
        venue_trade_ref: str,
    ) -> dict:
        """Records one simulated venue fill for an order; the unit SettlementDesk later settles.

        The fill may be partial. It must satisfy the order's own limit, fall within the order's life
        (at or after submission, at or before current_time, before valid_until) and fit the
        remaining leaves. The trade date is derived as the America/New_York date of executed_at.
        No cash or position is changed.

        Args:
            order_ref: The open or partially filled order this fill belongs to.
            filled_quantity: Filled quantity in the instrument base unit; positive, at most the
                order's leaves_qty.
            price: Execution price in the order's quote currency per base unit.
            fee_usd: Simulated venue fee in USD; zero or positive.
            executed_at: UTC ISO 8601 venue execution instant.
            venue_trade_ref: Venue fill identifier; unique across the desk.

        Returns:
            dict: the new execution with execution_ref, trade_date and status, plus the resulting
            order summary, or an error envelope.
        """
        if not isinstance(order_ref, str):
            return _err("invalid_type", "order_ref must be a string.", "order_ref")
        order = self.config.orders.get(order_ref)
        if order is None:
            return _err("not_found", "No order exists for this order_ref.", "order_ref")
        if not isinstance(venue_trade_ref, str):
            return _err("invalid_type", "venue_trade_ref must be a string.", "venue_trade_ref")
        if order.status not in ("open", "partially_filled"):
            return _err(
                "order_not_executable",
                "Only an open or partially filled order can receive a fill.",
                "order_ref",
            )
        error, info = self._check_fill(order, filled_quantity, price, fee_usd, executed_at)
        if error is not None:
            return error
        for existing in self.config.executions.values():
            if existing.venue_trade_ref == venue_trade_ref:
                return _err(
                    "duplicate_venue_trade_ref",
                    f"venue_trade_ref is already recorded on execution {existing.execution_ref}.",
                    "venue_trade_ref",
                )

        execution_ref = self._alloc_ref(
            "execution_seq", "EXE", 4, sorted(self.config.executions.keys())
        )
        execution = Execution(
            execution_ref=execution_ref,
            order_ref=order.order_ref,
            approval_ref=order.approval_ref,
            symbol=order.symbol,
            quote_currency=order.quote_currency,
            side=order.side,
            filled_quantity=_num(info["filled_quantity"]),
            price=_num(info["price"]),
            fee_usd=_num(info["fee_usd"]),
            trade_date=info["trade_date"],
            executed_at=info["executed_at"],
            venue_trade_ref=venue_trade_ref,
            status="live",
            version=1,
            prior_versions=[],
            void_reason=None,
            recorded_at=self._now(),
            voided_at=None,
        )
        self.config.executions[execution_ref] = execution
        order.updated_at = self._now()
        self._apply_order_accounting(order)
        return {
            "execution": self._execution_payload(execution),
            "order": self._order_summary(order),
        }

    @tool
    def correct_execution(
        self,
        execution_ref: str,
        filled_quantity: float,
        price: float,
        fee_usd: float,
        executed_at: str,
    ) -> dict:
        """Supersedes a live execution's values under the same execution_ref.

        The prior version is retained as a superseded snapshot and the order's filled quantity,
        average price and leaves are recomputed from live fills only, so SettlementDesk can re-read
        the corrected values against the same reference.

        Args:
            execution_ref: The live execution to correct; the reference stays stable.
            filled_quantity: Corrected filled quantity in the base unit; positive and within the
                order's remaining capacity.
            price: Corrected price in the order's quote currency per base unit; must satisfy the
                order's limit.
            fee_usd: Corrected fee in USD; zero or positive.
            executed_at: Corrected UTC execution instant; at or after the order's submitted_at and
                at or before current_time.

        Returns:
            dict: the corrected execution with its new version and prior_versions plus the
            resulting order summary, or an error envelope.
        """
        if not isinstance(execution_ref, str):
            return _err("invalid_type", "execution_ref must be a string.", "execution_ref")
        execution = self.config.executions.get(execution_ref)
        if execution is None:
            return _err(
                "not_found", "No execution exists for this execution_ref.", "execution_ref"
            )
        if execution.status != "live":
            return _err(
                "execution_not_live",
                f"Only a live execution can be corrected; this one is {execution.status}.",
                "execution_ref",
            )
        order = self.config.orders.get(execution.order_ref)
        if order is None:
            return _err("order_not_found", "The execution's order is missing.", "order_ref")
        error, info = self._check_fill(
            order, filled_quantity, price, fee_usd, executed_at, other_live=execution
        )
        if error is not None:
            return error

        execution.prior_versions.append(
            ExecutionVersionSnapshot(
                version=execution.version,
                filled_quantity=execution.filled_quantity,
                price=execution.price,
                fee_usd=execution.fee_usd,
                trade_date=execution.trade_date,
                executed_at=execution.executed_at,
                status="superseded",
                superseded_at=self._now(),
            )
        )
        execution.version += 1
        execution.filled_quantity = _num(info["filled_quantity"])
        execution.price = _num(info["price"])
        execution.fee_usd = _num(info["fee_usd"])
        execution.executed_at = info["executed_at"]
        execution.trade_date = info["trade_date"]
        order.updated_at = self._now()
        self._apply_order_accounting(order)
        return {
            "execution": self._execution_payload(execution),
            "order": self._order_summary(order),
        }

    @tool
    def void_execution(self, execution_ref: str, void_reason: str) -> dict:
        """Voids a live execution recorded against the wrong order, instrument, side or a duplicate.

        The values stay readable and the reference stays resolvable so a settlement built on it can
        be identified. The order's filled quantity, average price and leaves are recomputed from
        the remaining live fills. A voided execution is not settleable and any settlement already
        recorded against it can only be corrected in SettlementDesk; this desk cannot reverse cash.

        Args:
            execution_ref: The live execution to void.
            void_reason: wrong_order, wrong_instrument, wrong_side, duplicate_fill or
                pricing_error.

        Returns:
            dict: the voided execution, the resulting order summary and a settlement_notice, or an
            error envelope.
        """
        if not isinstance(execution_ref, str):
            return _err("invalid_type", "execution_ref must be a string.", "execution_ref")
        execution = self.config.executions.get(execution_ref)
        if execution is None:
            return _err(
                "not_found", "No execution exists for this execution_ref.", "execution_ref"
            )
        if not isinstance(void_reason, str) or void_reason not in VOID_REASONS:
            return _err(
                "unknown_void_reason",
                "void_reason must be wrong_order, wrong_instrument, wrong_side, duplicate_fill or "
                "pricing_error.",
                "void_reason",
            )
        if execution.status != "live":
            return _err(
                "execution_not_live",
                f"Only a live execution can be voided; this one is {execution.status}.",
                "execution_ref",
            )
        order = self.config.orders.get(execution.order_ref)
        execution.status = "voided"
        execution.void_reason = void_reason
        execution.voided_at = self._now()
        if order is not None:
            order.updated_at = self._now()
            self._apply_order_accounting(order)
        return {
            "execution": self._execution_payload(execution),
            "order": self._order_summary(order) if order is not None else None,
            "settlement_notice": (
                "A voided execution is not settleable; an existing settlement must be corrected in "
                "SettlementDesk."
            ),
        }

    # ------------------------------------------------------------------
    # pagination helper
    # ------------------------------------------------------------------
    def _paginate(self, rows: List[dict], limit, offset):
        lim = 20 if limit is None else limit
        off = 0 if offset is None else offset
        if not isinstance(lim, int) or isinstance(lim, bool) or lim < 1:
            return _err("invalid_limit", "limit must be an integer of at least 1.", "limit"), None
        if lim > 100:
            lim = 100
        if not isinstance(off, int) or isinstance(off, bool) or off < 0:
            return _err("invalid_offset", "offset must be an integer of 0 or more.", "offset"), None
        return None, {
            "items": rows[off : off + lim],
            "total": len(rows),
            "limit": lim,
            "offset": off,
        }

    @tool
    def get_approved_instruction(self, approval_ref: str) -> dict:
        """Reads one registered approval back with its standing, quantities, orders and fills.

        Args:
            approval_ref: The registration to read, from register_approved_instruction or
                list_approved_instructions.

        Returns:
            dict: the handoff values, approval_standing and current_notice_ref, ordered/filled/
            placeable quantities, prior_versions, standing_notices and the approval's orders and
            executions, or a not_found error envelope.
        """
        if not isinstance(approval_ref, str):
            return _err("invalid_type", "approval_ref must be a string.", "approval_ref")
        reg = self.config.registrations.get(approval_ref)
        if reg is None:
            return _err("not_found", "No registration exists for this approval_ref.", "approval_ref")
        payload = self._reg_payload(reg)
        payload["standing_notices"] = [
            self._notice_payload(n)
            for n in sorted(
                (n for n in self.config.notices.values() if n.approval_ref == approval_ref),
                key=lambda n: (n.effective_at, n.notice_ref),
            )
        ]
        orders = self._orders_for_approval(approval_ref)
        payload["orders"] = [self._order_summary(o) for o in orders]
        executions = [
            e for e in self.config.executions.values() if e.approval_ref == approval_ref
        ]
        executions.sort(key=lambda e: (e.recorded_at, e.execution_ref))
        payload["executions"] = [self._execution_row(e) for e in executions]
        return payload

    @tool
    def list_approved_instructions(
        self,
        symbol: Optional[str] = None,
        standing: Optional[str] = None,
        registered_from: Optional[str] = None,
        registered_to: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Lists registered approvals newest first, filtered by symbol, standing or registration date.

        Args:
            symbol: Exact instrument symbol filter, e.g. BTC/USD.
            standing: Effective standing filter: standing, withdrawn, superseded or expired.
            registered_from: Inclusive ISO date (YYYY-MM-DD, America/New_York) lower bound on
                registered_at.
            registered_to: Inclusive ISO date (YYYY-MM-DD, America/New_York) upper bound on
                registered_at.
            limit: Page size, default 20, maximum 100.
            offset: Number of rows to skip, default 0.

        Returns:
            dict: a page of compact registration rows with total, limit and offset; an empty result
            is a successful empty page.
        """
        lower = None
        upper = None
        if registered_from is not None:
            lower = _parse_calendar_date(registered_from)
            if lower is None:
                return _err(
                    "invalid_date",
                    "registered_from must be a calendar date in YYYY-MM-DD form.",
                    "registered_from",
                )
        if registered_to is not None:
            upper = _parse_calendar_date(registered_to)
            if upper is None:
                return _err(
                    "invalid_date",
                    "registered_to must be a calendar date in YYYY-MM-DD form.",
                    "registered_to",
                )
        if symbol is not None and not isinstance(symbol, str):
            return _err("invalid_type", "symbol must be a string.", "symbol")
        if standing is not None and (
            not isinstance(standing, str) or standing not in APPROVAL_STANDINGS
        ):
            return _err(
                "unknown_standing",
                "standing must be standing, withdrawn, superseded or expired.",
                "standing",
            )
        rows: List[dict] = []
        for reg in sorted(
            self.config.registrations.values(),
            key=lambda r: (r.registered_at, r.approval_ref),
            reverse=True,
        ):
            effective = self._standing(reg)
            if symbol is not None and reg.symbol != symbol:
                continue
            if standing is not None and effective != standing:
                continue
            local_day = _parse_calendar_date(_local_date_of(reg.registered_at))
            if lower is not None and (local_day is None or local_day < lower):
                continue
            if upper is not None and (local_day is None or local_day > upper):
                continue
            ordered = self._ordered_quantity(reg.approval_ref)
            filled = self._filled_quantity(reg.approval_ref)
            rows.append(
                {
                    "approval_ref": reg.approval_ref,
                    "symbol": reg.symbol,
                    "side": reg.side,
                    "approved_quantity": reg.approved_quantity,
                    "approved_limit_price": reg.approved_limit_price,
                    "limit_currency": reg.limit_currency,
                    "valid_until": reg.valid_until,
                    "approval_standing": effective,
                    "registered_at": reg.registered_at,
                    "filled_quantity": _num(filled),
                    "placeable_quantity": _num(
                        Decimal(str(reg.approved_quantity)) - ordered - filled
                    ),
                    "last_order_ref": reg.last_order_ref,
                }
            )
        error, page = self._paginate(rows, limit, offset)
        return error if error is not None else page

    @tool
    def get_order(self, order_ref: str) -> dict:
        """Reads one order back with its fill accounting, derived outcome and executions.

        Args:
            order_ref: The order to read, from place_order or list_orders.

        Returns:
            dict: the order terms and accounting (quantity, filled_qty, filled_avg_price,
            leaves_qty, cancelled_qty, status, cancel_reason_code, version, prior_versions), the
            approval's approved_quantity and approval_standing, derived_outcome and every execution
            for the order including superseded and voided ones.
        """
        if not isinstance(order_ref, str):
            return _err("invalid_type", "order_ref must be a string.", "order_ref")
        order = self.config.orders.get(order_ref)
        if order is None:
            return _err("not_found", "No order exists for this order_ref.", "order_ref")
        payload = self._order_payload(order)
        rows = [e for e in self.config.executions.values() if e.order_ref == order_ref]
        rows.sort(key=lambda e: (e.recorded_at, e.execution_ref))
        payload["executions"] = [self._execution_row(e) for e in rows]
        return payload

    @tool
    def list_orders(
        self,
        status: Optional[str] = None,
        approval_ref: Optional[str] = None,
        symbol: Optional[str] = None,
        submitted_from: Optional[str] = None,
        submitted_to: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Lists orders newest first, filtered by status, approval, symbol or submission date.

        Args:
            status: Order status filter: open, partially_filled, filled or cancelled.
            approval_ref: Restrict to orders placed against one registered approval.
            symbol: Exact instrument symbol filter, e.g. BTC/USD.
            submitted_from: Inclusive ISO date (YYYY-MM-DD, America/New_York) lower bound on
                submitted_at.
            submitted_to: Inclusive ISO date (YYYY-MM-DD, America/New_York) upper bound on
                submitted_at.
            limit: Page size, default 20, maximum 100.
            offset: Number of rows to skip, default 0.

        Returns:
            dict: a page of compact order rows with total, limit and offset; an empty result is a
            successful empty page.
        """
        lower = None
        upper = None
        if submitted_from is not None:
            lower = _parse_calendar_date(submitted_from)
            if lower is None:
                return _err(
                    "invalid_date",
                    "submitted_from must be a calendar date in YYYY-MM-DD form.",
                    "submitted_from",
                )
        if submitted_to is not None:
            upper = _parse_calendar_date(submitted_to)
            if upper is None:
                return _err(
                    "invalid_date",
                    "submitted_to must be a calendar date in YYYY-MM-DD form.",
                    "submitted_to",
                )
        if status is not None and (not isinstance(status, str) or status not in ORDER_STATUSES):
            return _err(
                "unknown_status",
                "status must be open, partially_filled, filled or cancelled.",
                "status",
            )
        if approval_ref is not None and not isinstance(approval_ref, str):
            return _err("invalid_type", "approval_ref must be a string.", "approval_ref")
        if symbol is not None and not isinstance(symbol, str):
            return _err("invalid_type", "symbol must be a string.", "symbol")
        rows: List[dict] = []
        for order in sorted(
            self.config.orders.values(),
            key=lambda o: (o.submitted_at, o.order_ref),
            reverse=True,
        ):
            if status is not None and order.status != status:
                continue
            if approval_ref is not None and order.approval_ref != approval_ref:
                continue
            if symbol is not None and order.symbol != symbol:
                continue
            local_day = _parse_calendar_date(_local_date_of(order.submitted_at))
            if lower is not None and (local_day is None or local_day < lower):
                continue
            if upper is not None and (local_day is None or local_day > upper):
                continue
            rows.append(
                {
                    "order_ref": order.order_ref,
                    "approval_ref": order.approval_ref,
                    "symbol": order.symbol,
                    "side": order.side,
                    "quantity": order.quantity,
                    "limit_price": order.limit_price,
                    "status": order.status,
                    "filled_qty": order.filled_qty,
                    "filled_avg_price": order.filled_avg_price,
                    "leaves_qty": order.leaves_qty,
                    "cancelled_qty": order.cancelled_qty,
                    "submitted_at": order.submitted_at,
                }
            )
        error, page = self._paginate(rows, limit, offset)
        return error if error is not None else page

    @tool
    def get_execution(self, execution_ref: str) -> dict:
        """Reads one execution by reference as the handoff record SettlementDesk settles.

        Superseded and voided executions remain resolvable with their status and prior versions so
        the clerk can see why an amount changed.

        Args:
            execution_ref: The execution reference, from record_execution or list_executions.

        Returns:
            dict: the current fill values (order_ref, approval_ref, symbol, quote_currency, side,
            filled_quantity, price, fee_usd, trade_date, executed_at, venue_trade_ref, status,
            version, void_reason) with prior_versions and the parent order summary.
        """
        if not isinstance(execution_ref, str):
            return _err("invalid_type", "execution_ref must be a string.", "execution_ref")
        execution = self.config.executions.get(execution_ref)
        if execution is None:
            return _err(
                "not_found", "No execution exists for this execution_ref.", "execution_ref"
            )
        payload = self._execution_payload(execution)
        order = self.config.orders.get(execution.order_ref)
        payload["order"] = self._order_summary(order) if order is not None else None
        return payload

    @tool
    def list_executions(
        self,
        order_ref: Optional[str] = None,
        symbol: Optional[str] = None,
        status: Optional[str] = None,
        trade_date_from: Optional[str] = None,
        trade_date_to: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Lists execution references newest first, filtered by order, symbol, status or trade date.

        Args:
            order_ref: Restrict to executions of one order.
            symbol: Exact instrument symbol filter.
            status: Execution status filter: live, superseded or voided.
            trade_date_from: Inclusive ISO date (YYYY-MM-DD) lower bound on trade_date.
            trade_date_to: Inclusive ISO date (YYYY-MM-DD) upper bound on trade_date.
            limit: Page size, default 20, maximum 100.
            offset: Number of rows to skip, default 0.

        Returns:
            dict: a page of compact execution rows with total, limit and offset; an empty result is
            a successful empty page.
        """
        lower = None
        upper = None
        if trade_date_from is not None:
            lower = _parse_calendar_date(trade_date_from)
            if lower is None:
                return _err(
                    "invalid_date",
                    "trade_date_from must be a calendar date in YYYY-MM-DD form.",
                    "trade_date_from",
                )
        if trade_date_to is not None:
            upper = _parse_calendar_date(trade_date_to)
            if upper is None:
                return _err(
                    "invalid_date",
                    "trade_date_to must be a calendar date in YYYY-MM-DD form.",
                    "trade_date_to",
                )
        if status is not None and (
            not isinstance(status, str) or status not in EXECUTION_STATUSES
        ):
            return _err(
                "unknown_status", "status must be live, superseded or voided.", "status"
            )
        if order_ref is not None and not isinstance(order_ref, str):
            return _err("invalid_type", "order_ref must be a string.", "order_ref")
        if symbol is not None and not isinstance(symbol, str):
            return _err("invalid_type", "symbol must be a string.", "symbol")
        rows: List[dict] = []
        for execution in sorted(
            self.config.executions.values(),
            key=lambda e: (e.recorded_at, e.execution_ref),
            reverse=True,
        ):
            if order_ref is not None and execution.order_ref != order_ref:
                continue
            if symbol is not None and execution.symbol != symbol:
                continue
            if status is not None and execution.status != status:
                continue
            day = _parse_calendar_date(execution.trade_date)
            if lower is not None and (day is None or day < lower):
                continue
            if upper is not None and (day is None or day > upper):
                continue
            rows.append(self._execution_row(execution))
        error, page = self._paginate(rows, limit, offset)
        return error if error is not None else page

    # --- end of tools ---


TOOL_CLASS = TradingDesk
