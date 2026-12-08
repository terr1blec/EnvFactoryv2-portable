"""CapitalBook: the Tidewater Investment Club treasurer's capital-account desk.

Mirrors settled PortfolioBook statements, marks held instruments from MarketFeed
closes or FundDesk NAVs, computes dated USD club unit value from the club's unit
register, and issues numbered member statements that supersede earlier ones.
"""

import re
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

FUND_SYMBOL = "TICBX"
USD = "USD"
QTY_Q = Decimal("0.000001")
MONEY_Q = Decimal("0.01")
UNIT_Q = Decimal("0.0001")
TOLERANCE_PER_STATEMENT = Decimal("0.01")
TREASURER = "club_treasurer"

JsonLeaf = Union[str, int, float, bool, None]
JsonRow = Dict[str, Union[JsonLeaf, List[JsonLeaf]]]
JsonOut = Dict[
    str,
    Union[
        JsonLeaf,
        List[JsonLeaf],
        JsonRow,
        List[JsonRow],
        Dict[str, Union[JsonLeaf, List[JsonLeaf], List[JsonRow]]],
    ],
]

MARK_REASONS = (
    "mark_miskeyed",
    "wrong_bar_date",
    "source_corrected",
    "wrong_instrument",
    "wrong_quote_currency",
    "mark_retracted_series",
    "nav_withdrawn",
    "nav_restated",
)
RETRACT_REASONS = (
    "mark_retracted_series",
    "nav_withdrawn",
    "wrong_instrument",
    "wrong_quote_currency",
)


class DeskError(Exception):
    """A controlled refusal carrying the desk's error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None, **extra) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.extra = extra

    def envelope(self) -> JsonOut:
        body: Dict[str, Union[JsonLeaf, List[JsonLeaf], List[JsonRow]]] = {
            "code": self.code,
            "message": self.message,
        }
        if self.field is not None:
            body["field"] = self.field
        for key, value in self.extra.items():
            body[key] = value
        return {"error": body}


def _dec(value) -> Decimal:
    return Decimal(str(value))


def _q(value: Decimal, quantum: Decimal = MONEY_Q) -> Decimal:
    return value.quantize(quantum, rounding=ROUND_HALF_UP)


def _require_number(
    value,
    field: str,
    minimum: Optional[Decimal] = None,
    exclusive_minimum: bool = False,
) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise DeskError(
            "invalid_argument",
            f"{field} must be a JSON number, got {type(value).__name__}.",
            field,
        )
    number = Decimal(str(value))
    if not number.is_finite():
        raise DeskError("invalid_argument", f"{field} must be a finite number.", field)
    if minimum is not None:
        if exclusive_minimum and number <= minimum:
            raise DeskError("invalid_argument", f"{field} must be greater than {minimum}.", field)
        if not exclusive_minimum and number < minimum:
            raise DeskError(
                "invalid_argument", f"{field} must be at least {minimum}.", field
            )
    return number


def _require_text(value, field: str) -> str:
    if not isinstance(value, str):
        raise DeskError(
            "invalid_argument", f"{field} must be a string, got {type(value).__name__}.", field
        )
    if not value.strip():
        raise DeskError("invalid_argument", f"{field} must not be blank.", field)
    return value


def _optional_text(value, field: str) -> Optional[str]:
    if value is None:
        return None
    return _require_text(value, field)


def _require_choice(value, field: str, allowed: Tuple[str, ...]) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise DeskError(
            "invalid_argument",
            f"{field} must be one of: {', '.join(allowed)}.",
            field,
        )
    return value


def _require_date(value, field: str) -> date:
    if not isinstance(value, str):
        raise DeskError(
            "invalid_date",
            f"{field} must be a calendar date string in YYYY-MM-DD form.",
            field,
        )
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise DeskError(
            "invalid_date",
            f"{field} must be a calendar date in YYYY-MM-DD form, got {value!r}.",
            field,
        )
    if parsed.isoformat() != value:
        raise DeskError(
            "invalid_date",
            f"{field} must be a calendar date in YYYY-MM-DD form, got {value!r}.",
            field,
        )
    return parsed


def _require_int(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise DeskError(
            "invalid_argument", f"{field} must be an integer, got {type(value).__name__}.", field
        )
    return value


def _statement_order(statement_no: Optional[str]) -> Tuple[int, int]:
    match = re.fullmatch(r"MS-(\d{4})-(\d+)", statement_no or "")
    if not match:
        return (0, 0)
    return (int(match.group(1)), int(match.group(2)))


def _mirror_order(mirror_ref: str) -> Tuple[int, int]:
    match = re.fullmatch(r"MIR-(\d{4})-(\d+)", mirror_ref or "")
    if not match:
        return (0, 0)
    return (int(match.group(1)), int(match.group(2)))


class MirroredPosition(BaseModel):
    """One dated position exactly as PortfolioBook's statement carries it."""

    symbol: str = Field(description="Held instrument or fund symbol, as mirrored.")
    quote_currency: str = Field(description="ISO quote currency of the position.")
    asset_class: str = Field(description="Asset class copied from PortfolioBook.")
    settled_quantity: float = Field(
        ge=0, description="Settled quantity mirrored from PortfolioBook; non-negative."
    )


class MirroredPortfolioStatement(BaseModel):
    """Local supersedable copy of one PortfolioBook dated statement."""

    mirror_ref: str = Field(description="Simulator-local identifier MIR-YYYY-NNNN.")
    portfolio_statement_ref: str = Field(
        description="Peer PortfolioBook statement reference cited by member statements."
    )
    statement_date: str = Field(description="Valuation date in ISO YYYY-MM-DD.")
    closing_cash_usd: float = Field(
        ge=0, description="USD cash copied from PortfolioBook; never recalculated here."
    )
    positions: List[MirroredPosition] = Field(
        default_factory=list, description="Dated positions copied exactly from PortfolioBook."
    )
    instruction_ref: Optional[str] = Field(
        default=None, description="Peer instruction reference, when the statement carries it."
    )
    approval_ref: Optional[str] = Field(
        default=None, description="Peer approval reference, when carried."
    )
    order_ref: Optional[str] = Field(
        default=None, description="Peer market order reference; null for a fund case."
    )
    execution_ref: Optional[str] = Field(
        default=None, description="Peer execution reference; null for a fund case."
    )
    fund_transaction_ref: Optional[str] = Field(
        default=None, description="Peer FundDesk transaction reference; null for a market case."
    )
    nav_ref: Optional[str] = Field(
        default=None, description="Peer FundDesk NAV reference; null for a market case."
    )
    settlement_ref: str = Field(description="Peer settlement reference; required for every mirror.")
    status: Literal["live", "superseded"] = Field(
        default="live", description="live or superseded."
    )
    status_reason: Optional[Literal["mirror_superseded"]] = Field(
        default=None, description="Reason code when superseded; null while live."
    )
    supersedes_mirror_ref: Optional[str] = Field(
        default=None, description="Previous mirror replaced by this one; null for the first mirror."
    )
    superseded_by_mirror_ref: Optional[str] = Field(
        default=None, description="Replacement mirror reference; null while live."
    )
    recorded_at: str = Field(description="current_time timestamp when the mirror was recorded.")
    superseded_at: Optional[str] = Field(
        default=None, description="current_time timestamp when superseded; null while live."
    )


class ValuationMark(BaseModel):
    """One dated price observation relied on for one held instrument in one mirror."""

    mark_ref: str = Field(description="Simulator-local identifier MRK-YYYY-NNNN.")
    statement_mirror_ref: str = Field(description="Mirrored statement this mark supports.")
    symbol: str = Field(description="Held instrument or fund symbol, as mirrored.")
    quote_currency: str = Field(description="ISO currency of the mirrored position.")
    asset_class: str = Field(description="Asset class copied from the mirror position.")
    mark_kind: Literal["MARKET_CLOSE", "FUND_NAV"] = Field(
        description="MARKET_CLOSE for market instruments, FUND_NAV for TICBX fund units."
    )
    source_ref: str = Field(
        description="MarketFeed series_ref for MARKET_CLOSE or FundDesk nav_ref for FUND_NAV."
    )
    price_date: str = Field(description="Bar date or NAV date in ISO YYYY-MM-DD.")
    price: float = Field(gt=0, description="Close price in the quote currency or NAV per unit.")
    price_currency: str = Field(description="Currency of the price; USD in this build.")
    price_in_usd: float = Field(gt=0, description="USD value used in valuation.")
    conversion_rate: Optional[float] = Field(
        default=None, description="Documented FX rate applied; always null in this build."
    )
    conversion_note: Optional[str] = Field(
        default=None, description="Documented FX conversion note; always null in this build."
    )
    status: Literal["live", "corrected", "retracted"] = Field(
        default="live", description="live, corrected or retracted."
    )
    status_reason: Optional[
        Literal[
            "mark_miskeyed",
            "wrong_bar_date",
            "source_corrected",
            "wrong_instrument",
            "wrong_quote_currency",
            "mark_retracted_series",
            "nav_withdrawn",
            "nav_restated",
        ]
    ] = Field(default=None, description="Correction or retraction reason code; null while live.")
    replaces_mark_ref: Optional[str] = Field(
        default=None, description="Old mark replaced by this live mark; null for an original mark."
    )
    corrected_by_mark_ref: Optional[str] = Field(
        default=None, description="Replacement mark reference when corrected; null otherwise."
    )
    recorded_at: str = Field(description="current_time timestamp when the mark was recorded.")
    status_changed_at: Optional[str] = Field(
        default=None, description="current_time timestamp of correction or retraction."
    )


class CapitalValuation(BaseModel):
    """Dated valuation build for one live mirror; the only source for member statements."""

    valuation_ref: str = Field(description="Simulator-local identifier VAL-YYYY-NNNN.")
    statement_mirror_ref: str = Field(description="Live mirror used for cash, positions and refs.")
    valuation_date: str = Field(description="Equal to the mirror statement_date.")
    mark_refs: List[str] = Field(
        default_factory=list, description="Mark references used, one live mark per position."
    )
    closing_cash_usd: float = Field(description="Cash copied from the live mirror.")
    total_market_value_usd: float = Field(
        description="Sum of rounded position market values in USD."
    )
    gross_asset_value_usd: float = Field(
        description="closing_cash_usd plus total_market_value_usd."
    )
    club_units_outstanding: float = Field(
        description="Unit-register total used as the denominator; 6 dp."
    )
    unit_value_usd: float = Field(description="Displayed gross asset value divided by units; 4 dp USD, not the intermediate allocation precision.")
    rounding_residual_usd: float = Field(
        description="Gross assets minus the sum of rounded member values; disclosed."
    )
    pricing_remark: Optional[str] = Field(
        default=None, description="Prior-close pricing remark, when a market mark predates the date."
    )
    status: Literal["built", "issued", "superseded", "discarded"] = Field(
        default="built", description="built, issued, superseded or discarded."
    )
    status_reason: Optional[
        Literal[
            "mirror_superseded",
            "mark_corrected",
            "mark_retracted_series",
            "nav_restated",
            "nav_withdrawn",
            "discarded_before_issue",
        ]
    ] = Field(default=None, description="Reason code for supersession or discard; null otherwise.")
    superseded_by_valuation_ref: Optional[str] = Field(
        default=None, description="Later valuation reference when replaced; null otherwise."
    )
    built_at: str = Field(description="current_time timestamp when built.")
    issued_at: Optional[str] = Field(
        default=None, description="current_time timestamp when statements were issued."
    )
    superseded_at: Optional[str] = Field(
        default=None, description="current_time timestamp when superseded; null otherwise."
    )
    discarded_at: Optional[str] = Field(
        default=None, description="current_time timestamp when discarded; null otherwise."
    )


class ClubUnitRegister(BaseModel):
    """Read-only club-level capital unit total carried from the 2026-06-30 close."""

    as_of_date: str = Field(default="2026-06-30", description="2026-06-30.")
    total_units_outstanding: float = Field(
        default=5000.0, description="Sum of member units; 6 dp."
    )
    currency: str = Field(default="USD", description="USD.")


class MemberUnitBalance(BaseModel):
    """Read-only per-member units and standing at the 2026-06-30 close."""

    member_ref: str = Field(description="Stable club member reference.")
    member_name: str = Field(description="Member display name.")
    units_held: float = Field(ge=0, description="Units held at the 2026-06-30 close; 6 dp.")
    units_as_of_date: str = Field(default="2026-06-30", description="2026-06-30.")
    standing: Literal["current", "former"] = Field(
        default="current", description="current or former."
    )


class MemberStatement(BaseModel):
    """Numbered immutable per-member output of a valuation."""

    statement_no: str = Field(description="MS-YYYY-NNNN; globally sequential and never reused.")
    member_ref: str = Field(description="Member entitled to this statement.")
    member_name: str = Field(description="Member display name copied from the register.")
    valuation_ref: str = Field(description="CapitalValuation used to issue the statement.")
    statement_date: str = Field(description="Equal to the valuation date.")
    portfolio_statement_ref: str = Field(
        description="Mirrored PortfolioBook statement reference."
    )
    settlement_ref: str = Field(description="Settlement reference copied from the mirror.")
    units_held: float = Field(description="Member units at the valuation date; 6 dp.")
    unit_value_usd: float = Field(description="Displayed club unit value; 4 dp USD. Amounts use the valuation gross and unit total at full precision.")
    member_value_usd: float = Field(description="Gross assets times member units divided by total units, rounded only at the final amount; 2 dp USD.")
    mark_refs: List[str] = Field(
        default_factory=list, description="Mark references cited by the statement."
    )
    pricing_remark: Optional[str] = Field(
        default=None, description="Valuation pricing remark copied from the valuation."
    )
    supersedes_statement_no: Optional[str] = Field(
        default=None, description="Earlier statement number replaced by this one; null when none."
    )
    superseded_by_statement_no: Optional[str] = Field(
        default=None, description="Later statement number that replaced this one; null while current."
    )
    status: Literal["issued", "superseded", "withdrawn"] = Field(
        default="issued", description="issued, superseded or withdrawn."
    )
    status_reason: Optional[
        Literal[
            "statement_corrected",
            "mirror_superseded",
            "mark_corrected",
            "mark_retracted_series",
            "nav_restated",
            "nav_withdrawn",
            "wrong_member_units",
            "wrong_valuation_date",
        ]
    ] = Field(default=None, description="Reason code for supersession or withdrawal.")
    issued_at: str = Field(description="current_time timestamp when issued.")
    issued_by: str = Field(default="club_treasurer", description="Fixed value club_treasurer.")
    superseded_at: Optional[str] = Field(
        default=None, description="current_time timestamp when superseded; null otherwise."
    )
    withdrawn_at: Optional[str] = Field(
        default=None, description="current_time timestamp when withdrawn; null otherwise."
    )


_MEMBER_SEED: List[Tuple[str, str, float]] = [
    ("MBR-001", "Alice Whitfield", 1000.0),
    ("MBR-002", "Brian Cole", 850.0),
    ("MBR-003", "Carla Reyes", 750.0),
    ("MBR-004", "Devin Marsh", 600.0),
    ("MBR-005", "Elena Foss", 700.0),
    ("MBR-006", "Frank Tripp", 550.0),
    ("MBR-007", "Grace Lindqvist", 550.0),
]

_JUNE_CLOSE = "2026-06-30"
_JUNE_UNIT_VALUE = 10.0
_JUNE_BUILT_AT = "2026-06-30T20:05:00+00:00"
_JUNE_ISSUED_AT = "2026-06-30T20:10:00+00:00"


def _default_members() -> Dict[str, MemberUnitBalance]:
    return {
        ref: MemberUnitBalance(
            member_ref=ref,
            member_name=name,
            units_held=units,
            units_as_of_date=_JUNE_CLOSE,
            standing="current",
        )
        for ref, name, units in _MEMBER_SEED
    }


def _default_register() -> ClubUnitRegister:
    return ClubUnitRegister(
        as_of_date=_JUNE_CLOSE,
        total_units_outstanding=float(sum(units for _, _, units in _MEMBER_SEED)),
        currency=USD,
    )


def _default_valuations() -> Dict[str, CapitalValuation]:
    return {
        "VAL-2026-0001": CapitalValuation(
            valuation_ref="VAL-2026-0001",
            statement_mirror_ref="MIR-2026-0000",
            valuation_date=_JUNE_CLOSE,
            mark_refs=["MRK-2026-0000"],
            closing_cash_usd=12000.0,
            total_market_value_usd=38000.0,
            gross_asset_value_usd=50000.0,
            club_units_outstanding=5000.0,
            unit_value_usd=_JUNE_UNIT_VALUE,
            rounding_residual_usd=0.0,
            pricing_remark=None,
            status="issued",
            status_reason=None,
            built_at=_JUNE_BUILT_AT,
            issued_at=_JUNE_ISSUED_AT,
        )
    }


def _default_statements() -> Dict[str, MemberStatement]:
    out: Dict[str, MemberStatement] = {}
    for index, (ref, name, units) in enumerate(_MEMBER_SEED, start=1):
        number = f"MS-2026-{index:04d}"
        out[number] = MemberStatement(
            statement_no=number,
            member_ref=ref,
            member_name=name,
            valuation_ref="VAL-2026-0001",
            statement_date=_JUNE_CLOSE,
            portfolio_statement_ref="PB-STMT-2026-06-30-001",
            settlement_ref="SET-2026-0009",
            units_held=units,
            unit_value_usd=_JUNE_UNIT_VALUE,
            member_value_usd=float(_q(_dec(units) * _dec(_JUNE_UNIT_VALUE), MONEY_Q)),
            mark_refs=["MRK-2026-0000"],
            pricing_remark=None,
            supersedes_statement_no=None,
            superseded_by_statement_no=None,
            status="issued",
            status_reason=None,
            issued_at=_JUNE_ISSUED_AT,
            issued_by=TREASURER,
        )
    return out


class MainModel(BaseModel):
    """Complete CapitalBook state."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Desk clock; the runtime advances it and tools read it.",
    )
    mirrors: Dict[str, MirroredPortfolioStatement] = Field(
        default_factory=dict, description="Mirrored PortfolioBook statements by mirror_ref."
    )
    marks: Dict[str, ValuationMark] = Field(
        default_factory=dict, description="Valuation marks by mark_ref."
    )
    valuations: Dict[str, CapitalValuation] = Field(
        default_factory=dict, description="Capital valuations by valuation_ref."
    )
    statements: Dict[str, MemberStatement] = Field(
        default_factory=_default_statements, description="Member statements by statement_no."
    )
    register: ClubUnitRegister = Field(
        default_factory=_default_register, description="Club capital unit register."
    )
    members: Dict[str, MemberUnitBalance] = Field(
        default_factory=_default_members, description="Member unit balances by member_ref."
    )
    mirror_seq: int = Field(default=0, description="Last issued mirror sequence number.")
    mark_seq: int = Field(default=0, description="Last issued mark sequence number.")
    valuation_seq: int = Field(default=1, description="Last issued valuation sequence number.")
    statement_seq: int = Field(default=7, description="Last issued statement sequence number.")


AUTHORING_POLICY = {
    "seed": ["/statements", "/members", "/register", "/valuations"],
    "advance": [],
    "protected": [
        "/current_time",
        "/mirrors",
        "/marks",
        "/mirror_seq",
        "/mark_seq",
        "/valuation_seq",
        "/statement_seq",
    ],
    "collections": {
        "/statements": {"key": "statement_no"},
        "/members": {"key": "member_ref"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants a Seed or Advance edit must not break."""
    members = after.get("members") or {}
    register = after.get("register") or {}

    total_units = Decimal("0")
    for ref, row in members.items():
        if row.get("member_ref") != ref:
            raise ValueError(
                f"members[{ref!r}].member_ref must equal the collection key {ref!r}, "
                f"got {row.get('member_ref')!r}"
            )
        units = _dec(row.get("units_held", 0))
        if units < 0:
            raise ValueError(
                f"members[{ref!r}].units_held must be non-negative, got {units}; "
                "set 0.000000 for a member with no units"
            )
        total_units += units

    register_total = _dec(register.get("total_units_outstanding", 0))
    if _q(total_units, QTY_Q) != _q(register_total, QTY_Q):
        raise ValueError(
            f"register.total_units_outstanding is {register_total} but /members/*/units_held "
            f"sum to {_q(total_units, QTY_Q)}; set /register/total_units_outstanding to "
            f"{_q(total_units, QTY_Q)} or correct the member rows"
        )

    for ref, row in (after.get("mirrors") or {}).items():
        positions = row.get("positions") or []
        symbols: List[str] = []
        for index, position in enumerate(positions):
            symbol = position.get("symbol")
            if not isinstance(symbol, str) or not symbol.strip():
                raise ValueError(
                    f"mirrors[{ref!r}].positions[{index}].symbol must be a non-blank string"
                )
            if symbol in symbols:
                raise ValueError(
                    f"mirrors[{ref!r}].positions repeats symbol {symbol!r}; "
                    "each symbol may appear once per mirror"
                )
            symbols.append(symbol)
            if _dec(position.get("settled_quantity", 0)) < 0:
                raise ValueError(
                    f"mirrors[{ref!r}].positions[{index}].settled_quantity must be non-negative"
                )
        if row.get("fund_transaction_ref") and (
            row.get("order_ref") or row.get("execution_ref")
        ):
            raise ValueError(
                f"mirrors[{ref!r}] carries both a fund transaction and market order/execution "
                "references; a mirror is either a fund case or a market case"
            )
        if row.get("execution_ref") and row.get("nav_ref"):
            raise ValueError(
                f"mirrors[{ref!r}] carries execution_ref together with nav_ref; "
                "drop nav_ref for a market case or drop execution_ref for a fund case"
            )

    before_statements = before.get("statements") or {}
    after_statements = after.get("statements") or {}
    for number, row in before_statements.items():
        if number in after_statements and after_statements[number] != row:
            raise ValueError(
                f"statements[{number!r}] is issued history and cannot be edited; "
                "issue a superseding statement instead"
            )
    for number, row in after_statements.items():
        member_ref = row.get("member_ref")
        if member_ref not in members:
            raise ValueError(
                f"statements[{number!r}].member_ref {member_ref!r} is not in /members; "
                "add the member row or cite an existing member"
            )


DATABASE_SCHEMA = [
    MirroredPosition,
    MirroredPortfolioStatement,
    ValuationMark,
    CapitalValuation,
    ClubUnitRegister,
    MemberUnitBalance,
    MemberStatement,
    MainModel,
]


class CapitalBook:
    """CapitalBook: the Tidewater Investment Club treasurer's capital-account desk."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers

    def _now(self) -> str:
        return self.config.current_time

    def _now_dt(self) -> datetime:
        raw = self.config.current_time
        text = raw[:-1] + "+00:00" if isinstance(raw, str) and raw.endswith("Z") else raw
        try:
            return datetime.fromisoformat(text)
        except (TypeError, ValueError):
            raise DeskError(
                "invalid_current_time",
                "current_time is not an ISO-8601 timestamp.",
                "current_time",
            )

    def _today(self) -> date:
        return self._now_dt().date()

    def _alloc_id(self, kind: str, counter_attr: str, existing: List[str]) -> str:
        year = self._now_dt().year
        head = f"{kind}-{year}-"
        taken = set()
        for key in existing:
            if isinstance(key, str) and key.startswith(head) and key[len(head):].isdigit():
                taken.add(int(key[len(head):]))
        current = getattr(self.config, counter_attr)
        number = max([current] + list(taken) + [0]) + 1
        while number in taken:
            number += 1
        setattr(self.config, counter_attr, number)
        return f"{head}{number:04d}"

    def _register_snapshot(self) -> Tuple[ClubUnitRegister, List[MemberUnitBalance], Decimal]:
        register = self.config.register
        members = [self.config.members[key] for key in sorted(self.config.members)]
        total = sum((_dec(member.units_held) for member in members), Decimal("0"))
        return register, members, total

    def _parse_positions(self, raw, field: str = "positions") -> List[MirroredPosition]:
        if not isinstance(raw, list):
            raise DeskError(
                "invalid_argument",
                f"{field} must be a list of position objects.",
                field,
            )
        parsed: List[MirroredPosition] = []
        seen: List[str] = []
        for index, item in enumerate(raw):
            label = f"{field}[{index}]"
            if not isinstance(item, dict):
                raise DeskError(
                    "invalid_argument",
                    f"{label} must be an object with symbol, quote_currency, asset_class "
                    "and settled_quantity.",
                    label,
                )
            symbol = _require_text(item.get("symbol"), f"{label}.symbol")
            quote_currency = _require_text(item.get("quote_currency"), f"{label}.quote_currency")
            asset_class = _require_text(item.get("asset_class"), f"{label}.asset_class")
            if "settled_quantity" not in item:
                raise DeskError(
                    "invalid_argument",
                    f"{label}.settled_quantity is required.",
                    f"{label}.settled_quantity",
                )
            quantity = _require_number(
                item.get("settled_quantity"), f"{label}.settled_quantity", Decimal("0")
            )
            if symbol in seen:
                raise DeskError(
                    "duplicate_symbol",
                    f"{field} contains symbol {symbol!r} more than once; each symbol may "
                    "appear once per statement.",
                    f"{label}.symbol",
                )
            seen.append(symbol)
            parsed.append(
                MirroredPosition(
                    symbol=symbol,
                    quote_currency=quote_currency,
                    asset_class=asset_class,
                    settled_quantity=float(quantity),
                )
            )
        return parsed

    def _prepare_mirror(
        self,
        portfolio_statement_ref,
        statement_date,
        closing_cash_usd,
        positions,
        settlement_ref,
        instruction_ref,
        approval_ref,
        order_ref,
        execution_ref,
        fund_transaction_ref,
        nav_ref,
        exclude_mirror_ref: Optional[str] = None,
    ) -> dict:
        peer_ref = _require_text(portfolio_statement_ref, "portfolio_statement_ref")
        date_value = _require_date(statement_date, "statement_date")
        if date_value > self._today():
            raise DeskError(
                "future_statement_date",
                f"statement_date {date_value.isoformat()} is after today "
                f"({self._today().isoformat()}); a mirror cannot post-date the desk clock.",
                "statement_date",
            )
        cash = _require_number(closing_cash_usd, "closing_cash_usd", Decimal("0"))
        parsed_positions = self._parse_positions(positions)
        settlement = _require_text(settlement_ref, "settlement_ref")
        instruction = _optional_text(instruction_ref, "instruction_ref")
        approval = _optional_text(approval_ref, "approval_ref")
        order = _optional_text(order_ref, "order_ref")
        execution = _optional_text(execution_ref, "execution_ref")
        fund_transaction = _optional_text(fund_transaction_ref, "fund_transaction_ref")
        nav = _optional_text(nav_ref, "nav_ref")

        if execution is not None and (fund_transaction is not None or nav is not None):
            raise DeskError(
                "invalid_linkage",
                "execution_ref cannot be combined with fund_transaction_ref or nav_ref; "
                "a mirror is either a market case or a fund case.",
                "execution_ref",
            )
        if fund_transaction is not None:
            if nav is None:
                raise DeskError(
                    "invalid_linkage",
                    "nav_ref is required when fund_transaction_ref is supplied.",
                    "nav_ref",
                )
            if order is not None or execution is not None:
                raise DeskError(
                    "invalid_linkage",
                    "A fund case must not carry order_ref or execution_ref.",
                    "order_ref",
                )
        elif nav is not None:
            raise DeskError(
                "invalid_linkage",
                "nav_ref requires fund_transaction_ref; a market case carries no fund NAV.",
                "nav_ref",
            )

        for mirror in self.config.mirrors.values():
            if mirror.status != "live" or mirror.mirror_ref == exclude_mirror_ref:
                continue
            if mirror.statement_date == date_value.isoformat():
                raise DeskError(
                    "live_mirror_exists",
                    f"A live mirror already exists for statement date "
                    f"{date_value.isoformat()}; use supersede_portfolio_statement_mirror.",
                    "statement_date",
                )
            if mirror.portfolio_statement_ref == peer_ref:
                raise DeskError(
                    "live_mirror_exists",
                    f"A live mirror already exists for portfolio statement {peer_ref}; "
                    "use supersede_portfolio_statement_mirror.",
                    "portfolio_statement_ref",
                )

        return {
            "portfolio_statement_ref": peer_ref,
            "statement_date": date_value.isoformat(),
            "closing_cash_usd": float(cash),
            "positions": parsed_positions,
            "instruction_ref": instruction,
            "approval_ref": approval,
            "order_ref": order,
            "execution_ref": execution,
            "fund_transaction_ref": fund_transaction,
            "nav_ref": nav,
            "settlement_ref": settlement,
        }

    def _invalidate_valuation(
        self,
        valuation: CapitalValuation,
        reason: str,
        now: str,
        invalidated: List[str],
        superseded_statements: List[str],
    ) -> None:
        if valuation.status not in ("built", "issued"):
            return
        valuation.status = "superseded"
        valuation.status_reason = reason
        valuation.superseded_at = now
        invalidated.append(valuation.valuation_ref)
        ordered = sorted(
            self.config.statements.values(), key=lambda item: _statement_order(item.statement_no)
        )
        for statement in ordered:
            if statement.valuation_ref != valuation.valuation_ref:
                continue
            if statement.status != "issued":
                continue
            statement.status = "superseded"
            statement.status_reason = reason
            statement.superseded_at = now
            superseded_statements.append(statement.statement_no)

    def _invalidate_on_mirror(self, mirror_ref: str, reason: str, now: str) -> Tuple[List[str], List[str]]:
        invalidated: List[str] = []
        superseded: List[str] = []
        for key in sorted(self.config.valuations):
            valuation = self.config.valuations[key]
            if valuation.statement_mirror_ref == mirror_ref:
                self._invalidate_valuation(valuation, reason, now, invalidated, superseded)
        return invalidated, superseded

    def _invalidate_on_mark(self, mark_ref: str, reason: str, now: str) -> Tuple[List[str], List[str]]:
        invalidated: List[str] = []
        superseded: List[str] = []
        for key in sorted(self.config.valuations):
            valuation = self.config.valuations[key]
            if mark_ref in valuation.mark_refs:
                self._invalidate_valuation(valuation, reason, now, invalidated, superseded)
        return invalidated, superseded

    def _member_amounts(self, gross: Decimal, units: Decimal, members: List[MemberUnitBalance]):
        """Round final USD amounts, never the intermediate per-unit allocation basis."""
        return [(member, _q(gross * _dec(member.units_held) / units, MONEY_Q))
                for member in members]

    def _valuation_math(self, mirror_ref: str) -> dict:
        mirror = self.config.mirrors.get(mirror_ref)
        if mirror is None:
            raise DeskError(
                "mirror_not_found",
                f"No mirrored portfolio statement {mirror_ref} exists.",
                "mirror_ref",
            )
        today = self._today()
        blockers: List[JsonRow] = []

        valuation_date: Optional[date] = None
        try:
            valuation_date = _require_date(mirror.statement_date, "statement_date")
        except DeskError:
            valuation_date = None

        if mirror.status != "live":
            blockers.append(
                {
                    "code": "mirror_not_live",
                    "field": "mirror_ref",
                    "message": f"Mirror {mirror_ref} is {mirror.status}; a valuation needs a live mirror.",
                }
            )
        if valuation_date is None:
            blockers.append(
                {
                    "code": "invalid_statement_date",
                    "field": "statement_date",
                    "message": f"Mirror {mirror_ref} has no usable statement_date.",
                }
            )
        elif valuation_date > today:
            blockers.append(
                {
                    "code": "future_statement_date",
                    "field": "statement_date",
                    "message": f"Statement date {mirror.statement_date} is after today ({today.isoformat()}).",
                }
            )

        positions_out: List[JsonRow] = []
        mark_refs: List[str] = []
        market_dates: List[str] = []
        total_market_value = Decimal("0")

        for position in mirror.positions:
            entry: JsonRow = {
                "symbol": position.symbol,
                "quote_currency": position.quote_currency,
                "asset_class": position.asset_class,
                "settled_quantity": position.settled_quantity,
                "mark_ref": None,
                "price_date": None,
                "price_in_usd": None,
                "market_value_usd": None,
            }
            if position.quote_currency != USD:
                blockers.append(
                    {
                        "code": "position_not_usd",
                        "field": f"positions.{position.symbol}.quote_currency",
                        "message": (
                            f"{position.symbol} is quoted in {position.quote_currency}; no documented "
                            "FX conversion exists, so it cannot be marked in USD."
                        ),
                    }
                )
            live_marks = sorted(
                [
                    mark
                    for mark in self.config.marks.values()
                    if mark.statement_mirror_ref == mirror_ref
                    and mark.symbol == position.symbol
                    and mark.status == "live"
                ],
                key=lambda mark: mark.mark_ref,
            )
            if not live_marks:
                blockers.append(
                    {
                        "code": "missing_mark",
                        "field": f"marks.{position.symbol}",
                        "message": (
                            f"No live mark for {position.symbol} on mirror {mirror_ref}; "
                            "record a valuation mark first."
                        ),
                    }
                )
                positions_out.append(entry)
                continue
            if len(live_marks) > 1:
                blockers.append(
                    {
                        "code": "duplicate_mark",
                        "field": f"marks.{position.symbol}",
                        "message": (
                            f"{len(live_marks)} live marks exist for {position.symbol} on mirror "
                            f"{mirror_ref}; exactly one live mark is allowed."
                        ),
                    }
                )
            mark = live_marks[0]
            expected_kind = "FUND_NAV" if position.symbol == FUND_SYMBOL else "MARKET_CLOSE"
            if mark.mark_kind != expected_kind:
                blockers.append(
                    {
                        "code": "mark_kind_mismatch",
                        "field": f"marks.{position.symbol}.mark_kind",
                        "message": (
                            f"{position.symbol} requires a {expected_kind} mark, "
                            f"but {mark.mark_ref} is {mark.mark_kind}."
                        ),
                    }
                )
            if mark.price_currency != USD:
                blockers.append(
                    {
                        "code": "mark_not_usd",
                        "field": f"marks.{position.symbol}.price_currency",
                        "message": (
                            f"{mark.mark_ref} is quoted in {mark.price_currency}; only USD marks "
                            "can enter a USD valuation."
                        ),
                    }
                )
            if valuation_date is not None:
                try:
                    price_date = _require_date(mark.price_date, "price_date")
                except DeskError:
                    price_date = None
                    blockers.append(
                        {
                            "code": "invalid_price_date",
                            "field": f"marks.{position.symbol}.price_date",
                            "message": f"{mark.mark_ref} has no usable price_date.",
                        }
                    )
                if price_date is not None:
                    if price_date > valuation_date:
                        blockers.append(
                            {
                                "code": "mark_after_valuation_date",
                                "field": f"marks.{position.symbol}.price_date",
                                "message": (
                                    f"{mark.mark_ref} is dated {mark.price_date}, after the "
                                    f"valuation date {mirror.statement_date}."
                                ),
                            }
                        )
                    if mark.mark_kind == "FUND_NAV" and price_date != valuation_date:
                        blockers.append(
                            {
                                "code": "fund_nav_date_mismatch",
                                "field": f"marks.{position.symbol}.price_date",
                                "message": (
                                    f"Fund mark {mark.mark_ref} is dated {mark.price_date}; a "
                                    f"FUND_NAV mark must be dated exactly {mirror.statement_date}."
                                ),
                            }
                        )
                    if mark.mark_kind == "MARKET_CLOSE" and price_date < valuation_date:
                        market_dates.append(mark.price_date)
            market_value = _q(_dec(position.settled_quantity) * _dec(mark.price_in_usd), MONEY_Q)
            total_market_value += market_value
            entry["mark_ref"] = mark.mark_ref
            entry["price_date"] = mark.price_date
            entry["price_in_usd"] = mark.price_in_usd
            entry["market_value_usd"] = float(market_value)
            mark_refs.append(mark.mark_ref)
            positions_out.append(entry)

        register, members, member_total = self._register_snapshot()
        units = _dec(register.total_units_outstanding)
        if units <= 0:
            blockers.append(
                {
                    "code": "register_total_invalid",
                    "field": "register.total_units_outstanding",
                    "message": "The unit register has no units outstanding; unit value cannot be computed.",
                }
            )
        if _q(units, QTY_Q) != _q(member_total, QTY_Q):
            blockers.append(
                {
                    "code": "register_total_mismatch",
                    "field": "register.total_units_outstanding",
                    "message": (
                        f"The register total {units} does not equal the member units sum "
                        f"{_q(member_total, QTY_Q)}; fix the register before valuing."
                    ),
                }
            )

        total_market_value = _q(total_market_value, MONEY_Q)
        cash = _dec(mirror.closing_cash_usd)
        gross = _q(cash + total_market_value, MONEY_Q)
        statement_members = [member for member in members if _dec(member.units_held) > 0]
        tolerance = _q(TOLERANCE_PER_STATEMENT * len(statement_members), MONEY_Q)

        unit_value: Optional[float] = None
        residual: Optional[float] = None
        if not blockers:
            unit_value_decimal = _q(gross / units, UNIT_Q)
            member_sum = sum(
                (amount for _, amount in self._member_amounts(gross, units, statement_members)),
                Decimal("0"),
            )
            unit_value = float(unit_value_decimal)
            residual = float(_q(gross - member_sum, MONEY_Q))

        pricing_remark: Optional[str] = None
        if market_dates:
            pricing_remark = "; ".join(
                f"using prices from market close for {price_date}"
                for price_date in sorted(set(market_dates))
            )

        return {
            "statement_mirror_ref": mirror.mirror_ref,
            "valuation_date": mirror.statement_date,
            "positions": positions_out,
            "mark_refs": mark_refs,
            "closing_cash_usd": float(cash),
            "total_market_value_usd": float(total_market_value),
            "gross_asset_value_usd": float(gross),
            "club_units_outstanding": float(units),
            "unit_value_usd": unit_value,
            "rounding_residual_usd": residual,
            "rounding_tolerance_usd": float(tolerance),
            "pricing_remark": pricing_remark,
            "blockers": blockers,
        }

    def _chain_tip(self, member_ref: str) -> Optional[MemberStatement]:
        candidates = [
            statement
            for statement in self.config.statements.values()
            if statement.member_ref == member_ref
            and statement.superseded_by_statement_no is None
            and statement.status in ("issued", "superseded")
        ]
        if not candidates:
            return None
        candidates.sort(key=lambda item: _statement_order(item.statement_no))
        return candidates[-1]

    # -------------------------------------------------------------------- tools

    @tool
    def mirror_portfolio_statement(
        self,
        portfolio_statement_ref: str,
        statement_date: str,
        closing_cash_usd: float,
        positions: List[Dict[str, Union[str, int, float]]],
        settlement_ref: str,
        instruction_ref: Optional[str] = None,
        approval_ref: Optional[str] = None,
        order_ref: Optional[str] = None,
        execution_ref: Optional[str] = None,
        fund_transaction_ref: Optional[str] = None,
        nav_ref: Optional[str] = None,
    ) -> JsonOut:
        """Record the treasurer's local copy of a settled PortfolioBook dated statement.

        Copies cash, positions and case references exactly; nothing is recalculated here.
        Only one live mirror may exist per statement date and per peer statement reference.

        Args:
            portfolio_statement_ref: Peer PortfolioBook statement reference the member
                statements will cite; non-blank.
            statement_date: Statement/valuation date in YYYY-MM-DD; not after today.
            closing_cash_usd: Mirrored USD cash; non-negative.
            positions: List of {symbol, quote_currency, asset_class, settled_quantity};
                symbols unique, settled_quantity non-negative. May be empty.
            settlement_ref: Peer settlement reference; required for every mirror.
            instruction_ref: Peer instruction reference, when the statement carries it.
            approval_ref: Peer approval reference, when carried.
            order_ref: Peer market order reference; absent for a fund case.
            execution_ref: Peer execution reference; absent for a fund case.
            fund_transaction_ref: Peer FundDesk transaction reference; absent for a market case.
            nav_ref: Peer FundDesk NAV reference; required with fund_transaction_ref.

        Returns:
            The full live mirror with mirror_ref, status, recorded_at and linkage refs, or an
            error envelope (live_mirror_exists, invalid_linkage, invalid_date, invalid_argument).
        """
        try:
            fields = self._prepare_mirror(
                portfolio_statement_ref,
                statement_date,
                closing_cash_usd,
                positions,
                settlement_ref,
                instruction_ref,
                approval_ref,
                order_ref,
                execution_ref,
                fund_transaction_ref,
                nav_ref,
            )
            mirror_ref = self._alloc_id("MIR", "mirror_seq", list(self.config.mirrors))
            record = MirroredPortfolioStatement(
                mirror_ref=mirror_ref,
                recorded_at=self._now(),
                status="live",
                **fields,
            )
            self.config.mirrors[mirror_ref] = record
            return record.model_dump()
        except DeskError as exc:
            return exc.envelope()

    @tool
    def list_mirrored_statements(
        self,
        mirror_ref: Optional[str] = None,
        portfolio_statement_ref: Optional[str] = None,
        statement_date: Optional[str] = None,
        status: Optional[Literal["live", "superseded"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> JsonOut:
        """List mirrored PortfolioBook statements, including superseded history.

        Filters combine with AND; an unknown filter value yields an empty page.

        Args:
            mirror_ref: Exact mirror reference filter.
            portfolio_statement_ref: Exact peer statement reference filter.
            statement_date: Exact statement date filter in YYYY-MM-DD.
            status: live or superseded.
            limit: Page size, 1-200. Defaults to 50.
            offset: Zero-based row offset. Defaults to 0.

        Returns:
            items (full mirror records, statement_date then mirror_ref descending), plus total,
            limit and offset. Pure read.
        """
        try:
            page_limit = _require_int(limit, "limit")
            if page_limit < 1 or page_limit > 200:
                raise DeskError("invalid_argument", "limit must be between 1 and 200.", "limit")
            page_offset = _require_int(offset, "offset")
            if page_offset < 0:
                raise DeskError("invalid_argument", "offset must be zero or greater.", "offset")
            wanted_ref = _optional_text(mirror_ref, "mirror_ref")
            wanted_peer = _optional_text(portfolio_statement_ref, "portfolio_statement_ref")
            wanted_date = (
                _require_date(statement_date, "statement_date").isoformat()
                if statement_date is not None
                else None
            )
            wanted_status = (
                _require_choice(status, "status", ("live", "superseded"))
                if status is not None
                else None
            )
        except DeskError as exc:
            return exc.envelope()

        rows = []
        for mirror in self.config.mirrors.values():
            if wanted_ref is not None and mirror.mirror_ref != wanted_ref:
                continue
            if wanted_peer is not None and mirror.portfolio_statement_ref != wanted_peer:
                continue
            if wanted_date is not None and mirror.statement_date != wanted_date:
                continue
            if wanted_status is not None and mirror.status != wanted_status:
                continue
            rows.append(mirror)
        rows.sort(key=lambda item: (item.statement_date, _mirror_order(item.mirror_ref)), reverse=True)
        page = rows[page_offset: page_offset + page_limit]
        return {
            "items": [row.model_dump() for row in page],
            "total": len(rows),
            "limit": page_limit,
            "offset": page_offset,
        }

    @tool
    def supersede_portfolio_statement_mirror(
        self,
        mirror_ref: str,
        portfolio_statement_ref: str,
        statement_date: str,
        closing_cash_usd: float,
        positions: List[Dict[str, Union[str, int, float]]],
        settlement_ref: str,
        instruction_ref: Optional[str] = None,
        approval_ref: Optional[str] = None,
        order_ref: Optional[str] = None,
        execution_ref: Optional[str] = None,
        fund_transaction_ref: Optional[str] = None,
        nav_ref: Optional[str] = None,
    ) -> JsonOut:
        """Replace the live mirror of a corrected statement, keeping the old mirror readable.

        The old mirror becomes superseded, and every valuation and statement built on it
        becomes superseded with reason mirror_superseded. Quantities and cash are never
        edited in place.

        Args:
            mirror_ref: Live mirror to replace.
            portfolio_statement_ref: Corrected peer PortfolioBook statement reference.
            statement_date: Corrected valuation date in YYYY-MM-DD; not after today.
            closing_cash_usd: Corrected USD cash; non-negative.
            positions: Corrected list of {symbol, quote_currency, asset_class,
                settled_quantity}; symbols unique, quantities non-negative.
            settlement_ref: Peer settlement reference; required.
            instruction_ref: Peer instruction reference, when carried.
            approval_ref: Peer approval reference, when carried.
            order_ref: Peer market order reference; absent for a fund case.
            execution_ref: Peer execution reference; absent for a fund case.
            fund_transaction_ref: Peer FundDesk transaction reference; absent for a market case.
            nav_ref: Peer FundDesk NAV reference; required with fund_transaction_ref.

        Returns:
            mirror (the new live mirror), superseded_mirror_ref, invalidated_valuation_refs and
            superseded_statement_nos; downstream work must be rebuilt from live marks.
        """
        try:
            current_ref = _require_text(mirror_ref, "mirror_ref")
            old = self.config.mirrors.get(current_ref)
            if old is None:
                raise DeskError(
                    "mirror_not_found",
                    f"No mirrored portfolio statement {current_ref} exists.",
                    "mirror_ref",
                )
            if old.status != "live":
                raise DeskError(
                    "mirror_not_live",
                    f"Mirror {current_ref} is {old.status} and cannot be superseded.",
                    "mirror_ref",
                )
            fields = self._prepare_mirror(
                portfolio_statement_ref,
                statement_date,
                closing_cash_usd,
                positions,
                settlement_ref,
                instruction_ref,
                approval_ref,
                order_ref,
                execution_ref,
                fund_transaction_ref,
                nav_ref,
                exclude_mirror_ref=current_ref,
            )
        except DeskError as exc:
            return exc.envelope()

        now = self._now()
        new_ref = self._alloc_id("MIR", "mirror_seq", list(self.config.mirrors))
        replacement = MirroredPortfolioStatement(
            mirror_ref=new_ref,
            recorded_at=now,
            status="live",
            supersedes_mirror_ref=current_ref,
            **fields,
        )
        old.status = "superseded"
        old.status_reason = "mirror_superseded"
        old.superseded_by_mirror_ref = new_ref
        old.superseded_at = now
        self.config.mirrors[new_ref] = replacement
        invalidated, superseded_statements = self._invalidate_on_mirror(
            current_ref, "mirror_superseded", now
        )
        return {
            "mirror": replacement.model_dump(),
            "superseded_mirror_ref": current_ref,
            "invalidated_valuation_refs": invalidated,
            "superseded_statement_nos": superseded_statements,
        }

    @tool
    def record_valuation_mark(
        self,
        mirror_ref: str,
        symbol: str,
        mark_kind: Literal["MARKET_CLOSE", "FUND_NAV"],
        source_ref: str,
        price_date: str,
        price: float,
        quote_currency: str,
    ) -> JsonOut:
        """Record one live dated mark for a held position in a live mirrored statement.

        MARKET_CLOSE marks cite a MarketFeed series and bar date on or before the statement
        date; TICBX requires a FUND_NAV mark dated exactly the statement date. Only USD
        quote currency can be marked because no documented FX conversion exists.

        Args:
            mirror_ref: Live mirrored statement holding the position.
            symbol: Position symbol; TICBX requires FUND_NAV, all others MARKET_CLOSE.
            mark_kind: MARKET_CLOSE or FUND_NAV.
            source_ref: MarketFeed series_ref for MARKET_CLOSE, FundDesk nav_ref for FUND_NAV.
            price_date: Bar date or NAV date in YYYY-MM-DD.
            price: Close price or NAV per fund unit; positive.
            quote_currency: ISO quote currency; must match the position and be USD.

        Returns:
            The full live mark with mark_ref, price_date, price_in_usd and status, or an error
            envelope (live_mark_exists, mark_kind_mismatch, unsupported_quote_currency, ...).
        """
        try:
            current_ref = _require_text(mirror_ref, "mirror_ref")
            mirror = self.config.mirrors.get(current_ref)
            if mirror is None:
                raise DeskError(
                    "mirror_not_found",
                    f"No mirrored portfolio statement {current_ref} exists.",
                    "mirror_ref",
                )
            if mirror.status != "live":
                raise DeskError(
                    "mirror_not_live",
                    f"Mirror {current_ref} is {mirror.status}; marks can only support a live mirror.",
                    "mirror_ref",
                )
            wanted_symbol = _require_text(symbol, "symbol")
            kind = _require_choice(mark_kind, "mark_kind", ("MARKET_CLOSE", "FUND_NAV"))
            position = next(
                (item for item in mirror.positions if item.symbol == wanted_symbol), None
            )
            if position is None:
                raise DeskError(
                    "position_not_found",
                    f"Symbol {wanted_symbol} is not a position on mirror {current_ref}.",
                    "symbol",
                )
            expected_kind = "FUND_NAV" if wanted_symbol == FUND_SYMBOL else "MARKET_CLOSE"
            if kind != expected_kind:
                raise DeskError(
                    "mark_kind_mismatch",
                    f"{wanted_symbol} requires a {expected_kind} mark.",
                    "mark_kind",
                )
            currency = _require_text(quote_currency, "quote_currency")
            if currency != position.quote_currency:
                raise DeskError(
                    "wrong_quote_currency",
                    f"quote_currency {currency} does not match the mirrored position currency "
                    f"{position.quote_currency} for {wanted_symbol}.",
                    "quote_currency",
                )
            if currency != USD:
                raise DeskError(
                    "unsupported_quote_currency",
                    f"{wanted_symbol} is quoted in {currency}; no documented FX conversion exists, "
                    "so only USD-quoted positions can be marked.",
                    "quote_currency",
                )
            price_day = _require_date(price_date, "price_date")
            try:
                statement_day = _require_date(mirror.statement_date, "statement_date")
            except DeskError:
                statement_day = None
            if statement_day is not None:
                if kind == "FUND_NAV" and price_day != statement_day:
                    raise DeskError(
                        "fund_nav_date_mismatch",
                        f"A FUND_NAV mark must be dated exactly {statement_day.isoformat()}.",
                        "price_date",
                    )
                if price_day > statement_day:
                    raise DeskError(
                        "mark_after_valuation_date",
                        f"price_date {price_day.isoformat()} is after the statement date "
                        f"{statement_day.isoformat()}.",
                        "price_date",
                    )
            source = _require_text(source_ref, "source_ref")
            amount = _require_number(price, "price", Decimal("0"), exclusive_minimum=True)
            for mark in self.config.marks.values():
                if (
                    mark.statement_mirror_ref == current_ref
                    and mark.symbol == wanted_symbol
                    and mark.status == "live"
                ):
                    raise DeskError(
                        "live_mark_exists",
                        f"A live mark {mark.mark_ref} already exists for {wanted_symbol} on mirror "
                        f"{current_ref}; use correct_mark to replace it.",
                        "symbol",
                    )
        except DeskError as exc:
            return exc.envelope()

        mark_ref = self._alloc_id("MRK", "mark_seq", list(self.config.marks))
        record = ValuationMark(
            mark_ref=mark_ref,
            statement_mirror_ref=current_ref,
            symbol=wanted_symbol,
            quote_currency=currency,
            asset_class=position.asset_class,
            mark_kind=kind,
            source_ref=source,
            price_date=price_day.isoformat(),
            price=float(amount),
            price_currency=currency,
            price_in_usd=float(amount),
            conversion_rate=None,
            conversion_note=None,
            status="live",
            recorded_at=self._now(),
        )
        self.config.marks[mark_ref] = record
        return record.model_dump()

    @tool
    def correct_mark(
        self,
        mark_ref: str,
        source_ref: str,
        price_date: str,
        price: float,
        quote_currency: str,
        reason_code: Literal[
            "mark_miskeyed", "wrong_bar_date", "source_corrected", "nav_restated"
        ],
    ) -> JsonOut:
        """Replace a live mark with a corrected live mark, keeping the old mark readable.

        Every valuation and statement citing the old mark becomes superseded until a new
        valuation is built from the live marks.

        Args:
            mark_ref: Live mark to correct.
            source_ref: Replacement MarketFeed series_ref or FundDesk nav_ref.
            price_date: Replacement bar date or exact NAV date in YYYY-MM-DD.
            price: Replacement price or NAV per unit; positive.
            quote_currency: Replacement ISO currency; must match the position and be USD.
            reason_code: MARKET_CLOSE: mark_miskeyed, wrong_bar_date or source_corrected.
                FUND_NAV: nav_restated or mark_miskeyed.

        Returns:
            mark (the new live mark), corrected_mark_ref, invalidated_valuation_refs and
            superseded_statement_nos, or an error envelope.
        """
        try:
            current_ref = _require_text(mark_ref, "mark_ref")
            mark = self.config.marks.get(current_ref)
            if mark is None:
                raise DeskError(
                    "mark_not_found", f"No valuation mark {current_ref} exists.", "mark_ref"
                )
            if mark.status != "live":
                raise DeskError(
                    "mark_not_live",
                    f"Mark {current_ref} is {mark.status} and cannot be corrected.",
                    "mark_ref",
                )
            allowed = {
                "MARKET_CLOSE": ("mark_miskeyed", "wrong_bar_date", "source_corrected"),
                "FUND_NAV": ("nav_restated", "mark_miskeyed"),
            }[mark.mark_kind]
            reason = _require_choice(reason_code, "reason_code", allowed)
            currency = _require_text(quote_currency, "quote_currency")
            if currency != mark.quote_currency or currency != USD:
                raise DeskError(
                    "wrong_quote_currency",
                    f"quote_currency {currency} does not match mark {current_ref} "
                    f"({mark.quote_currency}); only USD is supported.",
                    "quote_currency",
                )
            price_day = _require_date(price_date, "price_date")
            mirror = self.config.mirrors.get(mark.statement_mirror_ref)
            if mirror is not None:
                try:
                    statement_day = _require_date(mirror.statement_date, "statement_date")
                except DeskError:
                    statement_day = None
                if statement_day is not None:
                    if mark.mark_kind == "FUND_NAV" and price_day != statement_day:
                        raise DeskError(
                            "fund_nav_date_mismatch",
                            f"A FUND_NAV mark must be dated exactly {statement_day.isoformat()}.",
                            "price_date",
                        )
                    if price_day > statement_day:
                        raise DeskError(
                            "mark_after_valuation_date",
                            f"price_date {price_day.isoformat()} is after the statement date "
                            f"{statement_day.isoformat()}.",
                            "price_date",
                        )
            source = _require_text(source_ref, "source_ref")
            amount = _require_number(price, "price", Decimal("0"), exclusive_minimum=True)
        except DeskError as exc:
            return exc.envelope()

        now = self._now()
        new_ref = self._alloc_id("MRK", "mark_seq", list(self.config.marks))
        replacement = ValuationMark(
            mark_ref=new_ref,
            statement_mirror_ref=mark.statement_mirror_ref,
            symbol=mark.symbol,
            quote_currency=mark.quote_currency,
            asset_class=mark.asset_class,
            mark_kind=mark.mark_kind,
            source_ref=source,
            price_date=price_day.isoformat(),
            price=float(amount),
            price_currency=mark.quote_currency,
            price_in_usd=float(amount),
            conversion_rate=None,
            conversion_note=None,
            status="live",
            replaces_mark_ref=mark.mark_ref,
            recorded_at=now,
        )
        mark.status = "corrected"
        mark.status_reason = reason
        mark.corrected_by_mark_ref = new_ref
        mark.status_changed_at = now
        self.config.marks[new_ref] = replacement
        valuation_reason = "nav_restated" if mark.mark_kind == "FUND_NAV" else "mark_corrected"
        invalidated, superseded_statements = self._invalidate_on_mark(
            mark.mark_ref, valuation_reason, now
        )
        return {
            "mark": replacement.model_dump(),
            "corrected_mark_ref": mark.mark_ref,
            "invalidated_valuation_refs": invalidated,
            "superseded_statement_nos": superseded_statements,
        }

    @tool
    def retract_mark(
        self,
        mark_ref: str,
        reason_code: Literal[
            "mark_retracted_series",
            "nav_withdrawn",
            "wrong_instrument",
            "wrong_quote_currency",
        ],
    ) -> JsonOut:
        """Retract a live mark that no longer supports a valuation, leaving no live replacement.

        Every valuation and statement citing the retracted mark becomes superseded; the mark
        and the statements stay readable.

        Args:
            mark_ref: Live mark to retract.
            reason_code: mark_retracted_series, nav_withdrawn, wrong_instrument or
                wrong_quote_currency. nav_withdrawn is FUND_NAV only; mark_retracted_series
                is MARKET_CLOSE only.

        Returns:
            mark (the retracted record), invalidated_valuation_refs and
            superseded_statement_nos, or an error envelope.
        """
        try:
            current_ref = _require_text(mark_ref, "mark_ref")
            mark = self.config.marks.get(current_ref)
            if mark is None:
                raise DeskError(
                    "mark_not_found", f"No valuation mark {current_ref} exists.", "mark_ref"
                )
            if mark.status != "live":
                raise DeskError(
                    "mark_not_live",
                    f"Mark {current_ref} is {mark.status} and cannot be retracted.",
                    "mark_ref",
                )
            reason = _require_choice(reason_code, "reason_code", RETRACT_REASONS)
            if reason == "nav_withdrawn" and mark.mark_kind != "FUND_NAV":
                raise DeskError(
                    "invalid_reason_code",
                    "nav_withdrawn applies only to a FUND_NAV mark.",
                    "reason_code",
                )
            if reason == "mark_retracted_series" and mark.mark_kind != "MARKET_CLOSE":
                raise DeskError(
                    "invalid_reason_code",
                    "mark_retracted_series applies only to a MARKET_CLOSE mark.",
                    "reason_code",
                )
        except DeskError as exc:
            return exc.envelope()

        now = self._now()
        mark.status = "retracted"
        mark.status_reason = reason
        mark.status_changed_at = now
        valuation_reason = {
            "mark_retracted_series": "mark_retracted_series",
            "nav_withdrawn": "nav_withdrawn",
            "wrong_instrument": "mark_corrected",
            "wrong_quote_currency": "mark_corrected",
        }[reason]
        invalidated, superseded_statements = self._invalidate_on_mark(
            mark.mark_ref, valuation_reason, now
        )
        return {
            "mark": mark.model_dump(),
            "invalidated_valuation_refs": invalidated,
            "superseded_statement_nos": superseded_statements,
        }

    @tool
    def list_valuation_marks(
        self,
        mark_ref: Optional[str] = None,
        mirror_ref: Optional[str] = None,
        symbol: Optional[str] = None,
        status: Optional[Literal["live", "corrected", "retracted"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> JsonOut:
        """List valuation marks, including corrected and retracted history.

        Filters combine with AND; an unknown filter value yields an empty page.

        Args:
            mark_ref: Exact mark reference filter.
            mirror_ref: Mirror reference filter.
            symbol: Instrument or fund symbol filter.
            status: live, corrected or retracted.
            limit: Page size, 1-200. Defaults to 50.
            offset: Zero-based row offset. Defaults to 0.

        Returns:
            items (full mark records, recorded_at then mark_ref descending), plus total, limit
            and offset. Pure read.
        """
        try:
            page_limit = _require_int(limit, "limit")
            if page_limit < 1 or page_limit > 200:
                raise DeskError("invalid_argument", "limit must be between 1 and 200.", "limit")
            page_offset = _require_int(offset, "offset")
            if page_offset < 0:
                raise DeskError("invalid_argument", "offset must be zero or greater.", "offset")
            wanted_ref = _optional_text(mark_ref, "mark_ref")
            wanted_mirror = _optional_text(mirror_ref, "mirror_ref")
            wanted_symbol = _optional_text(symbol, "symbol")
            wanted_status = (
                _require_choice(status, "status", ("live", "corrected", "retracted"))
                if status is not None
                else None
            )
        except DeskError as exc:
            return exc.envelope()

        rows = []
        for mark in self.config.marks.values():
            if wanted_ref is not None and mark.mark_ref != wanted_ref:
                continue
            if wanted_mirror is not None and mark.statement_mirror_ref != wanted_mirror:
                continue
            if wanted_symbol is not None and mark.symbol != wanted_symbol:
                continue
            if wanted_status is not None and mark.status != wanted_status:
                continue
            rows.append(mark)
        rows.sort(key=lambda item: (item.recorded_at, item.mark_ref), reverse=True)
        page = rows[page_offset: page_offset + page_limit]
        return {
            "items": [row.model_dump() for row in page],
            "total": len(rows),
            "limit": page_limit,
            "offset": page_offset,
        }

    @tool
    def preview_valuation(self, mirror_ref: str) -> JsonOut:
        """Compute a dated valuation from a live mirror and one live mark per position.

        Nothing is stored. Blockers list every obstacle; the 4-dp unit value, the residual and
        the prior-close remark are exposed for review before commitment.

        Args:
            mirror_ref: Mirrored statement to value.

        Returns:
            Positions with their mark_ref and market value, totals, club_units_outstanding,
            unit_value_usd (null when blocked), rounding_residual_usd, rounding_tolerance_usd,
            pricing_remark and blockers (each {code, field, message}).
        """
        try:
            current_ref = _require_text(mirror_ref, "mirror_ref")
            return self._valuation_math(current_ref)
        except DeskError as exc:
            return exc.envelope()

    @tool
    def build_valuation(self, mirror_ref: str) -> JsonOut:
        """Commit a dated valuation from a live mirror, one live mark per position and the register.

        Refuses with valuation_blocked when any preview blocker remains, and refuses while the
        mirror already has a built or issued valuation (discard it or let a correction
        supersede it). Nothing is stored on refusal.

        Args:
            mirror_ref: Live mirrored statement to value.

        Returns:
            The full valuation with valuation_ref, unit_value_usd, rounding_residual_usd,
            pricing_remark, mark_refs and status built, or an error envelope.
        """
        try:
            current_ref = _require_text(mirror_ref, "mirror_ref")
            data = self._valuation_math(current_ref)
            if data["blockers"]:
                raise DeskError(
                    "valuation_blocked",
                    "The valuation cannot be built: "
                    + "; ".join(
                        f"{blocker['code']} ({blocker['field']})" for blocker in data["blockers"]
                    ),
                    "mirror_ref",
                    blockers=data["blockers"],
                )
            for valuation in self.config.valuations.values():
                if (
                    valuation.statement_mirror_ref == current_ref
                    and valuation.status in ("built", "issued")
                ):
                    raise DeskError(
                        "valuation_exists",
                        f"Mirror {current_ref} already has valuation {valuation.valuation_ref} "
                        f"({valuation.status}); discard it or let a correction supersede it.",
                        "mirror_ref",
                    )
        except DeskError as exc:
            return exc.envelope()

        valuation_ref = self._alloc_id(
            "VAL", "valuation_seq", list(self.config.valuations)
        )
        record = CapitalValuation(
            valuation_ref=valuation_ref,
            statement_mirror_ref=data["statement_mirror_ref"],
            valuation_date=data["valuation_date"],
            mark_refs=list(data["mark_refs"]),
            closing_cash_usd=data["closing_cash_usd"],
            total_market_value_usd=data["total_market_value_usd"],
            gross_asset_value_usd=data["gross_asset_value_usd"],
            club_units_outstanding=data["club_units_outstanding"],
            unit_value_usd=data["unit_value_usd"],
            rounding_residual_usd=data["rounding_residual_usd"],
            pricing_remark=data["pricing_remark"],
            status="built",
            built_at=self._now(),
        )
        self.config.valuations[valuation_ref] = record
        return record.model_dump()

    @tool
    def discard_capital_valuation(self, valuation_ref: str) -> JsonOut:
        """Discard a built but never-issued valuation so a wrong total cannot be issued.

        Only a valuation with status built can be discarded; issued, superseded and discarded
        valuations are refused.

        Args:
            valuation_ref: Built valuation to discard.

        Returns:
            The valuation with status discarded, status_reason discarded_before_issue and
            discarded_at, or an error envelope.
        """
        try:
            current_ref = _require_text(valuation_ref, "valuation_ref")
            valuation = self.config.valuations.get(current_ref)
            if valuation is None:
                raise DeskError(
                    "valuation_not_found",
                    f"No capital valuation {current_ref} exists.",
                    "valuation_ref",
                )
            if valuation.status != "built":
                raise DeskError(
                    "valuation_not_built",
                    f"Valuation {current_ref} is {valuation.status}; only a built valuation can be "
                    "discarded.",
                    "valuation_ref",
                )
        except DeskError as exc:
            return exc.envelope()
        valuation.status = "discarded"
        valuation.status_reason = "discarded_before_issue"
        valuation.discarded_at = self._now()
        return valuation.model_dump()

    @tool
    def list_capital_valuations(
        self,
        valuation_ref: Optional[str] = None,
        mirror_ref: Optional[str] = None,
        valuation_date: Optional[str] = None,
        status: Optional[Literal["built", "issued", "superseded", "discarded"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> JsonOut:
        """List capital valuations, including superseded and discarded builds.

        Filters combine with AND; an unknown filter value yields an empty page.

        Args:
            valuation_ref: Exact valuation reference filter.
            mirror_ref: Mirror reference filter.
            valuation_date: Exact valuation date filter in YYYY-MM-DD.
            status: built, issued, superseded or discarded.
            limit: Page size, 1-200. Defaults to 50.
            offset: Zero-based row offset. Defaults to 0.

        Returns:
            items (full valuation records, valuation_date then valuation_ref descending), plus
            total, limit and offset. Pure read.
        """
        try:
            page_limit = _require_int(limit, "limit")
            if page_limit < 1 or page_limit > 200:
                raise DeskError("invalid_argument", "limit must be between 1 and 200.", "limit")
            page_offset = _require_int(offset, "offset")
            if page_offset < 0:
                raise DeskError("invalid_argument", "offset must be zero or greater.", "offset")
            wanted_ref = _optional_text(valuation_ref, "valuation_ref")
            wanted_mirror = _optional_text(mirror_ref, "mirror_ref")
            wanted_date = (
                _require_date(valuation_date, "valuation_date").isoformat()
                if valuation_date is not None
                else None
            )
            wanted_status = (
                _require_choice(
                    status, "status", ("built", "issued", "superseded", "discarded")
                )
                if status is not None
                else None
            )
        except DeskError as exc:
            return exc.envelope()

        rows = []
        for valuation in self.config.valuations.values():
            if wanted_ref is not None and valuation.valuation_ref != wanted_ref:
                continue
            if wanted_mirror is not None and valuation.statement_mirror_ref != wanted_mirror:
                continue
            if wanted_date is not None and valuation.valuation_date != wanted_date:
                continue
            if wanted_status is not None and valuation.status != wanted_status:
                continue
            rows.append(valuation)
        rows.sort(
            key=lambda item: (item.valuation_date, item.valuation_ref), reverse=True
        )
        page = rows[page_offset: page_offset + page_limit]
        return {
            "items": [row.model_dump() for row in page],
            "total": len(rows),
            "limit": page_limit,
            "offset": page_offset,
        }

    @tool
    def issue_member_statements(self, valuation_ref: str) -> JsonOut:
        """Issue one numbered statement per register member with units from a built valuation.

        Requires a built valuation whose mirror and cited marks are live, a valuation date not
        after today, and a register whose units still reconcile to the valuation. Amounts use
        gross assets times member units divided by total units, rounded only to final USD cents;
        the displayed 4-dp unit value is not an intermediate allocation basis. A built valuation
        with an incompatible stored residual or display value must be discarded and rebuilt. Each member's
        current chain tip gains the new statement number as its successor; a tip that was still
        issued also becomes superseded (reason statement_corrected), while one already invalidated
        keeps its status, reason and timestamp.

        Args:
            valuation_ref: Built valuation from which to issue all member statements.

        Returns:
            valuation_ref and statements (full issued statements, each citing the portfolio
            statement, settlement, marks, units and USD value), or an error envelope.
        """
        try:
            current_ref = _require_text(valuation_ref, "valuation_ref")
            valuation = self.config.valuations.get(current_ref)
            if valuation is None:
                raise DeskError(
                    "valuation_not_found",
                    f"No capital valuation {current_ref} exists.",
                    "valuation_ref",
                )
            if valuation.status != "built":
                raise DeskError(
                    "valuation_not_built",
                    f"Valuation {current_ref} is {valuation.status}; only a built valuation can "
                    "issue statements.",
                    "valuation_ref",
                )
            mirror = self.config.mirrors.get(valuation.statement_mirror_ref)
            if mirror is None:
                raise DeskError(
                    "mirror_not_found",
                    f"Mirror {valuation.statement_mirror_ref} behind valuation {current_ref} is "
                    "missing.",
                    "valuation_ref",
                )
            if mirror.status != "live":
                raise DeskError(
                    "mirror_not_live",
                    f"Mirror {mirror.mirror_ref} is {mirror.status}; statements need a live mirror.",
                    "valuation_ref",
                )
            if _require_date(valuation.valuation_date, "valuation_date") > self._today():
                raise DeskError(
                    "future_valuation_date",
                    f"Valuation date {valuation.valuation_date} is after today "
                    f"({self._today().isoformat()}); a statement cannot be future-dated.",
                    "valuation_ref",
                )
            for cited in valuation.mark_refs:
                mark = self.config.marks.get(cited)
                if mark is None or mark.status != "live":
                    raise DeskError(
                        "mark_not_live",
                        f"Cited mark {cited} is no longer live; build a new valuation from live "
                        "marks.",
                        "valuation_ref",
                    )
            register, members, member_total = self._register_snapshot()
            units = _dec(valuation.club_units_outstanding)
            if (
                _q(_dec(register.total_units_outstanding), QTY_Q) != _q(units, QTY_Q)
                or _q(member_total, QTY_Q) != _q(units, QTY_Q)
            ):
                raise DeskError(
                    "register_changed",
                    f"The unit register no longer reconciles to the valuation's {units} units "
                    "outstanding; rebuild the valuation.",
                    "valuation_ref",
                )
            unit_value = _dec(valuation.unit_value_usd)
            holders = [member for member in members if _dec(member.units_held) > 0]
            if not holders:
                raise DeskError(
                    "no_statement_members",
                    "The unit register has no member with positive units to state.",
                    "valuation_ref",
                )
            gross = _dec(valuation.gross_asset_value_usd)
            member_rows = self._member_amounts(gross, units, holders)
            total_member_value = sum((value for _, value in member_rows), Decimal("0"))
            tolerance = _q(TOLERANCE_PER_STATEMENT * len(member_rows), MONEY_Q)
            if abs(gross - total_member_value) > tolerance:
                raise DeskError(
                    "reconciliation_failed",
                    f"Member values total {_q(total_member_value, MONEY_Q)} against gross club "
                    f"assets {_q(gross, MONEY_Q)}, beyond the {tolerance} rounding tolerance.",
                    "valuation_ref",
                )
            residual = _q(gross - total_member_value, MONEY_Q)
            if (unit_value != _q(gross / units, UNIT_Q)
                    or _q(_dec(valuation.rounding_residual_usd), MONEY_Q) != residual):
                raise DeskError(
                    "valuation_math_changed",
                    "The built valuation uses a different allocation basis; discard it and "
                    "build a new valuation before issuing statements.",
                    "valuation_ref",
                )
        except DeskError as exc:
            return exc.envelope()

        now = self._now()
        plan: List[Tuple[str, MemberStatement, Optional[MemberStatement]]] = []
        # Each new statement closes the forward link from its member's chain tip, whether that
        # tip is still issued (it becomes superseded) or was already invalidated (it keeps its
        # existing status, reason and superseded_at but gains the successor pointer).
        for member, value in member_rows:
            number = self._alloc_id("MS", "statement_seq", list(self.config.statements))
            tip = self._chain_tip(member.member_ref)
            record = MemberStatement(
                statement_no=number,
                member_ref=member.member_ref,
                member_name=member.member_name,
                valuation_ref=valuation.valuation_ref,
                statement_date=valuation.valuation_date,
                portfolio_statement_ref=mirror.portfolio_statement_ref,
                settlement_ref=mirror.settlement_ref,
                units_held=member.units_held,
                unit_value_usd=float(unit_value),
                member_value_usd=float(value),
                mark_refs=list(valuation.mark_refs),
                pricing_remark=valuation.pricing_remark,
                supersedes_statement_no=tip.statement_no if tip is not None else None,
                superseded_by_statement_no=None,
                status="issued",
                status_reason=None,
                issued_at=now,
                issued_by=TREASURER,
            )
            plan.append((number, record, tip))

        issued: List[MemberStatement] = []
        for number, record, tip in plan:
            if tip is not None and tip.superseded_by_statement_no is None:
                tip.superseded_by_statement_no = number
                if tip.status == "issued":
                    tip.status = "superseded"
                    tip.status_reason = "statement_corrected"
                    tip.superseded_at = now
            self.config.statements[number] = record
            issued.append(record)
        valuation.status = "issued"
        valuation.issued_at = now
        return {
            "valuation_ref": valuation.valuation_ref,
            "statements": [record.model_dump() for record in issued],
        }

    @tool
    def get_member_statement(self, statement_no: str) -> JsonOut:
        """Read one numbered member statement, including superseded or withdrawn history.

        The response exposes only that member's units and USD value with the chain fields.

        Args:
            statement_no: Statement number such as MS-2026-0008.

        Returns:
            The full statement with member_ref, units_held, unit_value_usd, member_value_usd,
            mark_refs, portfolio_statement_ref, settlement_ref, status chain and timestamps.
        """
        try:
            number = _require_text(statement_no, "statement_no")
            statement = self.config.statements.get(number)
            if statement is None:
                raise DeskError(
                    "statement_not_found",
                    f"No member statement {number} exists.",
                    "statement_no",
                )
        except DeskError as exc:
            return exc.envelope()
        return statement.model_dump()

    @tool
    def list_member_statements(
        self,
        member_ref: Optional[str] = None,
        statement_date: Optional[str] = None,
        valuation_ref: Optional[str] = None,
        status: Optional[Literal["issued", "superseded", "withdrawn"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> JsonOut:
        """List member statements by member, date, valuation or status.

        Filters combine with AND; an unknown filter value yields an empty page. Use it to
        recover a statement number and to show a superseded chain.

        Args:
            member_ref: Member reference filter.
            statement_date: Exact statement date filter in YYYY-MM-DD.
            valuation_ref: Valuation reference filter.
            status: issued, superseded or withdrawn.
            limit: Page size, 1-200. Defaults to 50.
            offset: Zero-based row offset. Defaults to 0.

        Returns:
            items (full statements, statement_no descending), plus total, limit and offset.
            Pure read.
        """
        try:
            page_limit = _require_int(limit, "limit")
            if page_limit < 1 or page_limit > 200:
                raise DeskError("invalid_argument", "limit must be between 1 and 200.", "limit")
            page_offset = _require_int(offset, "offset")
            if page_offset < 0:
                raise DeskError("invalid_argument", "offset must be zero or greater.", "offset")
            wanted_member = _optional_text(member_ref, "member_ref")
            wanted_date = (
                _require_date(statement_date, "statement_date").isoformat()
                if statement_date is not None
                else None
            )
            wanted_valuation = _optional_text(valuation_ref, "valuation_ref")
            wanted_status = (
                _require_choice(status, "status", ("issued", "superseded", "withdrawn"))
                if status is not None
                else None
            )
        except DeskError as exc:
            return exc.envelope()

        rows = []
        for statement in self.config.statements.values():
            if wanted_member is not None and statement.member_ref != wanted_member:
                continue
            if wanted_date is not None and statement.statement_date != wanted_date:
                continue
            if wanted_valuation is not None and statement.valuation_ref != wanted_valuation:
                continue
            if wanted_status is not None and statement.status != wanted_status:
                continue
            rows.append(statement)
        rows.sort(key=lambda item: _statement_order(item.statement_no), reverse=True)
        page = rows[page_offset: page_offset + page_limit]
        return {
            "items": [row.model_dump() for row in page],
            "total": len(rows),
            "limit": page_limit,
            "offset": page_offset,
        }

    @tool
    def withdraw_member_statement(
        self,
        statement_no: str,
        reason_code: Literal["wrong_member_units", "wrong_valuation_date"],
    ) -> JsonOut:
        """Withdraw an issued statement that must not stand, keeping it readable.

        Withdrawal is terminal; it does not renumber, revive an earlier statement, or change the
        valuation or other members' statements.

        Args:
            statement_no: Issued statement to withdraw.
            reason_code: wrong_member_units or wrong_valuation_date.

        Returns:
            The withdrawn statement with status withdrawn, status_reason and withdrawn_at, or an
            error envelope (statement_not_found, statement_not_issued, invalid_argument).
        """
        try:
            number = _require_text(statement_no, "statement_no")
            statement = self.config.statements.get(number)
            if statement is None:
                raise DeskError(
                    "statement_not_found",
                    f"No member statement {number} exists.",
                    "statement_no",
                )
            if statement.status != "issued":
                raise DeskError(
                    "statement_not_issued",
                    f"Statement {number} is {statement.status} and cannot be withdrawn.",
                    "statement_no",
                )
            reason = _require_choice(
                reason_code, "reason_code", ("wrong_member_units", "wrong_valuation_date")
            )
        except DeskError as exc:
            return exc.envelope()
        statement.status = "withdrawn"
        statement.status_reason = reason
        statement.withdrawn_at = self._now()
        return statement.model_dump()

    @tool
    def get_unit_register(self) -> JsonOut:
        """Read the club's 2026-06-30 capital units and every member's units and standing.

        These are the read-only inputs to unit value and to statement allocation; nothing here
        changes through CapitalBook.

        Returns:
            as_of_date, total_units_outstanding, currency and members (member_ref, member_name,
            units_held, units_as_of_date, standing) in member_ref order. Pure read.
        """
        register, members, _ = self._register_snapshot()
        return {
            "as_of_date": register.as_of_date,
            "total_units_outstanding": register.total_units_outstanding,
            "currency": register.currency,
            "members": [member.model_dump() for member in members],
        }

    @tool
    def get_reference_data(self) -> JsonOut:
        """Read CapitalBook's fixed club constants and closed catalogs.

        Returns:
            Club name, valuation currency, timezone, quarter ends, fund symbol, mark kinds,
            status catalogs, precision, rounding tolerance and reason codes. Pure read.
        """
        return {
            "club_name": "Tidewater Investment Club",
            "valuation_currency": USD,
            "timezone": "America/New_York",
            "initial_unit_value_usd": 10.0,
            "quarter_ends": ["2026-06-30", "2026-09-30"],
            "fund_symbol": FUND_SYMBOL,
            "mark_kinds": ["MARKET_CLOSE", "FUND_NAV"],
            "mirror_statuses": ["live", "superseded"],
            "mark_statuses": ["live", "corrected", "retracted"],
            "valuation_statuses": ["built", "issued", "superseded", "discarded"],
            "statement_statuses": ["issued", "superseded", "withdrawn"],
            "unit_precision": 6,
            "unit_value_precision": 4,
            "member_value_precision": 2,
            "rounding_tolerance_per_statement_usd": 0.01,
            "reason_codes": [
                "mirror_superseded",
                "mark_corrected",
                "mark_retracted_series",
                "nav_restated",
                "nav_withdrawn",
                "statement_corrected",
                "wrong_member_units",
                "wrong_valuation_date",
                "discarded_before_issue",
            ],
            "mark_reason_codes": list(MARK_REASONS),
        }


TOOL_CLASS = CapitalBook
