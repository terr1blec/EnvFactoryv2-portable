"""CardBook: household card-account and statement desk (Maplewood household)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import re
from typing import Annotated, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

CT = timezone(timedelta(hours=-5))  # America/Chicago, CDT at the opening instant
OPENING_INSTANT = "2026-07-20T14:00:00+00:00"
MIN_DUE_DAYS = 21
BILLING_ERROR_WINDOW_DAYS = 60
CYCLE_CLOSE_DAY = 18

EntryType = Literal[
    "PURCHASE", "REFUND", "FEE", "INTEREST_CHARGE", "PAYMENT_CREDIT", "ADJUSTMENT"
]
Direction = Literal["DEBIT", "CREDIT"]
BillingState = Literal["UNBILLED", "BILLED"]
StatementStatus = Literal["CLOSED", "REOPENED"]
VoidReason = Literal[
    "MISKEYED_AMOUNT", "NEVER_PRESENTED", "DUPLICATE_ENTRY", "WRONG_CARD"
]
CorrectionReason = Literal[
    "MERCHANT_MISKEYED",
    "DATE_MISKEYED",
    "AMOUNT_MISKEYED",
    "STATEMENT_FIGURE_MISKEYED",
    "POSTING_DATE_MISKEYED",
]
ReopenReason = Literal["LATE_PRESENTMENT", "MISSING_LINE"]
WithdrawReason = Literal["WRONG_TRANSACTION", "RECORDED_IN_ERROR"]
MarkState = Literal["RECORDED", "WITHDRAWN"]

ENTRY_TYPES = [
    "PURCHASE",
    "REFUND",
    "FEE",
    "INTEREST_CHARGE",
    "PAYMENT_CREDIT",
    "ADJUSTMENT",
]
VOID_REASONS = ["MISKEYED_AMOUNT", "NEVER_PRESENTED", "DUPLICATE_ENTRY", "WRONG_CARD"]
CORRECTION_REASONS = [
    "MERCHANT_MISKEYED",
    "DATE_MISKEYED",
    "AMOUNT_MISKEYED",
    "STATEMENT_FIGURE_MISKEYED",
    "POSTING_DATE_MISKEYED",
]
REOPEN_REASONS = ["LATE_PRESENTMENT", "MISSING_LINE"]
WITHDRAW_REASONS = ["WRONG_TRANSACTION", "RECORDED_IN_ERROR"]

DEBIT_TYPES = ("PURCHASE", "FEE", "INTEREST_CHARGE")
CREDIT_TYPES = ("REFUND", "PAYMENT_CREDIT")


# --------------------------------------------------------------------------- #
# Errors
# --------------------------------------------------------------------------- #
def err(code: str, message: str, field: Optional[str] = None) -> dict:
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


# --------------------------------------------------------------------------- #
# Models
# --------------------------------------------------------------------------- #
class HouseholdCard(BaseModel):
    card_reference: str
    last4: str
    product_label: str
    currency: str = "USD"
    timezone: str = "America/Chicago"
    credit_limit: float
    cycle_close_day: int = 18
    status: Literal["ACTIVE", "CLOSED"] = "ACTIVE"


class RevisionEntry(BaseModel):
    revision: int
    reason_code: str
    changed_at: str
    note: Optional[str] = None
    changed_fields: List[Dict[str, str]] = Field(default_factory=list)


class CardTransaction(BaseModel):
    transaction_reference: str
    card_reference: str
    last4: str
    entry_type: EntryType
    direction: Direction
    merchant_name: Optional[str] = None
    merchant_category_code: Optional[str] = None
    amount: float
    transaction_date: str
    posting_date: str
    memo: Optional[str] = None
    related_transaction_reference: Optional[str] = None
    billing_state: BillingState = "UNBILLED"
    statement_reference: Optional[str] = None
    dispute_reference: Optional[str] = None
    revision: int = 1
    voided: bool = False
    voided_at: Optional[str] = None
    void_reason_code: Optional[VoidReason] = None
    void_note: Optional[str] = None
    recorded_at: str
    revisions: List[RevisionEntry] = Field(default_factory=list)


class DisputeMark(BaseModel):
    dispute_reference: str
    transaction_reference: str
    card_reference: str
    state: MarkState = "RECORDED"
    recorded_at: str
    recorded_note: Optional[str] = None
    withdrawn_at: Optional[str] = None
    withdraw_reason_code: Optional[WithdrawReason] = None
    withdraw_note: Optional[str] = None


class StatementRevision(BaseModel):
    revision: int
    reason_code: str
    changed_at: str
    note: Optional[str] = None
    changed_fields: List[Dict[str, str]] = Field(default_factory=list)


class CardStatement(BaseModel):
    statement_reference: str
    card_reference: str
    last4: str
    period_start: str
    period_end: str
    statement_date: str
    status: StatementStatus = "CLOSED"
    revision: int = 1
    previous_balance: float = 0.0
    purchases_total: float = 0.0
    fees_and_interest_total: float = 0.0
    payments_and_credits_total: float = 0.0
    computed_new_balance: float = 0.0
    stated_new_balance: float = 0.0
    variance: float = 0.0
    minimum_payment: float = 0.0
    payment_due_date: str
    line_count: int = 0
    disputed_line_count: int = 0
    closed_at: Optional[str] = None
    reopened_at: Optional[str] = None
    reopen_reason_code: Optional[ReopenReason] = None
    correction_note: Optional[str] = None
    revisions: List[StatementRevision] = Field(default_factory=list)


class MainModel(BaseModel):
    current_time: str = OPENING_INSTANT
    transaction_seq: int = 100400
    cards: Dict[str, HouseholdCard] = Field(default_factory=lambda: _fixture_cards())
    transactions: Dict[str, CardTransaction] = Field(
        default_factory=lambda: _fixture_transactions()
    )
    statements: Dict[str, CardStatement] = Field(
        default_factory=lambda: _fixture_statements()
    )
    dispute_marks: Dict[str, DisputeMark] = Field(default_factory=dict)


# --------------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------------- #
def _card(ref: str, last4: str, label: str, limit: float) -> HouseholdCard:
    return HouseholdCard(
        card_reference=ref,
        last4=last4,
        product_label=label,
        credit_limit=limit,
    )


def _fixture_cards() -> Dict[str, HouseholdCard]:
    return {
        "card_4412": _card("card_4412", "4412", "Household Visa", 5000.0),
        "card_9087": _card("card_9087", "9087", "Household Mastercard", 3500.0),
    }


def _txn(
    ref: str,
    card: str,
    last4: str,
    entry_type: str,
    direction: str,
    merchant: Optional[str],
    amount: float,
    tdate: str,
    pdate: str,
    statement: Optional[str],
    mcc: Optional[str] = None,
    memo: Optional[str] = None,
    recorded_at: str = "2026-07-18T09:02:00-05:00",
    related: Optional[str] = None,
) -> CardTransaction:
    return CardTransaction(
        transaction_reference=ref,
        card_reference=card,
        last4=last4,
        entry_type=entry_type,  # type: ignore[arg-type]
        direction=direction,  # type: ignore[arg-type]
        merchant_name=merchant,
        merchant_category_code=mcc,
        amount=amount,
        transaction_date=tdate,
        posting_date=pdate,
        memo=memo,
        related_transaction_reference=related,
        billing_state="BILLED" if statement else "UNBILLED",
        statement_reference=statement,
        recorded_at=recorded_at,
    )


def _fixture_transactions() -> Dict[str, CardTransaction]:
    rows = [
        # ---- card 4412: May 2026 statement period 2026-04-19 .. 2026-05-18
        _txn("ctxn_100101", "card_4412", "4412", "PURCHASE", "DEBIT",
             "Maplewood Pharmacy", 58.20, "2026-04-24", "2026-04-25",
             "stmt_4412_2026-05", mcc="5912"),
        _txn("ctxn_100102", "card_4412", "4412", "PAYMENT_CREDIT", "CREDIT",
             None, 300.00, "2026-05-10", "2026-05-10",
             "stmt_4412_2026-05"),
        # ---- card 4412: June 2026 statement period 2026-05-19 .. 2026-06-18
        _txn("ctxn_100111", "card_4412", "4412", "PURCHASE", "DEBIT",
             "Como Grocery", 96.44, "2026-05-22", "2026-05-23",
             "stmt_4412_2026-06", mcc="5411"),
        _txn("ctxn_100112", "card_4412", "4412", "PURCHASE", "DEBIT",
             "Larpenteur Auto", 121.30, "2026-06-02", "2026-06-03",
             "stmt_4412_2026-06", mcc="7538"),
        _txn("ctxn_100113", "card_4412", "4412", "PAYMENT_CREDIT", "CREDIT",
             None, 200.00, "2026-06-12", "2026-06-12",
             "stmt_4412_2026-06"),
        # ---- card 4412: July 2026 statement period 2026-06-19 .. 2026-07-18
        _txn("ctxn_100241", "card_4412", "4412", "PURCHASE", "DEBIT",
             "Harborview Hardware", 89.99, "2026-07-17", "2026-07-17",
             "stmt_4412_2026-07", mcc="5251", memo="store #14",
             recorded_at="2026-07-17T16:05:00-05:00"),
        _txn("ctxn_100242", "card_4412", "4412", "PURCHASE", "DEBIT",
             "Como Grocery", 61.43, "2026-07-06", "2026-07-07",
             "stmt_4412_2026-07", mcc="5411"),
        _txn("ctxn_100243", "card_4412", "4412", "PURCHASE", "DEBIT",
             "Northline Fuel", 36.00, "2026-07-11", "2026-07-12",
             "stmt_4412_2026-07", mcc="5541"),
        _txn("ctxn_100244", "card_4412", "4412", "PAYMENT_CREDIT", "CREDIT",
             None, 250.00, "2026-07-15", "2026-07-15",
             "stmt_4412_2026-07"),
        # ---- card 4412: unbilled current cycle 2026-07-19 .. 2026-08-18
        _txn("ctxn_100251", "card_4412", "4412", "PURCHASE", "DEBIT",
             "Linden Market", 34.10, "2026-07-19", "2026-07-19", None,
             mcc="5411", memo="weekly groceries",
             recorded_at="2026-07-19T11:20:00-05:00"),
        _txn("ctxn_100252", "card_4412", "4412", "PURCHASE", "DEBIT",
             "Maplewood Coffee", 6.75, "2026-07-20", "2026-07-20", None,
             mcc="5814", recorded_at="2026-07-20T08:40:00-05:00"),
        # ---- card 9087: May 2026
        _txn("ctxn_100301", "card_9087", "9087", "PURCHASE", "DEBIT",
             "White Bear Books", 44.10, "2026-05-05", "2026-05-06",
             "stmt_9087_2026-05", mcc="5942"),
        # ---- card 9087: June 2026
        _txn("ctxn_100311", "card_9087", "9087", "PURCHASE", "DEBIT",
             "Lakeview Dental", 130.00, "2026-06-09", "2026-06-10",
             "stmt_9087_2026-06", mcc="8021"),
        _txn("ctxn_100312", "card_9087", "9087", "PAYMENT_CREDIT", "CREDIT",
             None, 130.00, "2026-06-15", "2026-06-15",
             "stmt_9087_2026-06"),
        # ---- card 9087: July 2026
        _txn("ctxn_100321", "card_9087", "9087", "PURCHASE", "DEBIT",
             "Roseville Outfitters", 72.55, "2026-07-02", "2026-07-03",
             "stmt_9087_2026-07", mcc="5651"),
        _txn("ctxn_100322", "card_9087", "9087", "PAYMENT_CREDIT", "CREDIT",
             None, 72.55, "2026-07-16", "2026-07-16",
             "stmt_9087_2026-07"),
        # ---- card 9087: unbilled
        _txn("ctxn_100331", "card_9087", "9087", "PURCHASE", "DEBIT",
             "Falcon Heights Deli", 18.40, "2026-07-19", "2026-07-20", None,
             mcc="5812", recorded_at="2026-07-20T07:55:00-05:00"),
    ]
    return {r.transaction_reference: r for r in rows}


def _stmt(
    ref: str,
    card: str,
    last4: str,
    pstart: str,
    pend: str,
    prev: float,
    purchases: float,
    fees: float,
    credits: float,
    stated: float,
    minimum: float,
    due: str,
    closed_at: str,
) -> CardStatement:
    computed = round(prev + purchases + fees - credits, 2)
    return CardStatement(
        statement_reference=ref,
        card_reference=card,
        last4=last4,
        period_start=pstart,
        period_end=pend,
        statement_date=pend,
        status="CLOSED",
        previous_balance=prev,
        purchases_total=purchases,
        fees_and_interest_total=fees,
        payments_and_credits_total=credits,
        computed_new_balance=computed,
        stated_new_balance=stated,
        variance=round(stated - computed, 2),
        minimum_payment=minimum,
        payment_due_date=due,
        closed_at=closed_at,
    )


def _fixture_statements() -> Dict[str, CardStatement]:
    rows = [
        _stmt("stmt_4412_2026-05", "card_4412", "4412", "2026-04-19", "2026-05-18",
              636.41, 58.20, 0.0, 300.00, 394.61, 25.00, "2026-06-12",
              "2026-05-18T09:00:00-05:00"),
        _stmt("stmt_4412_2026-06", "card_4412", "4412", "2026-05-19", "2026-06-18",
              394.61, 217.74, 0.0, 200.00, 412.35, 25.00, "2026-07-12",
              "2026-06-18T09:00:00-05:00"),
        _stmt("stmt_4412_2026-07", "card_4412", "4412", "2026-06-19", "2026-07-18",
              412.35, 187.42, 0.0, 250.00, 349.77, 35.00, "2026-08-12",
              "2026-07-18T09:02:00-05:00"),
        _stmt("stmt_9087_2026-05", "card_9087", "9087", "2026-04-19", "2026-05-18",
              0.00, 44.10, 0.0, 0.00, 44.10, 25.00, "2026-06-12",
              "2026-05-18T09:00:00-05:00"),
        _stmt("stmt_9087_2026-06", "card_9087", "9087", "2026-05-19", "2026-06-18",
              44.10, 130.00, 0.0, 130.00, 44.10, 25.00, "2026-07-12",
              "2026-06-18T09:00:00-05:00"),
        _stmt("stmt_9087_2026-07", "card_9087", "9087", "2026-06-19", "2026-07-18",
              44.10, 72.55, 0.0, 72.55, 44.10, 25.00, "2026-08-12",
              "2026-07-18T09:02:00-05:00"),
    ]
    return {r.statement_reference: r for r in rows}


def _fixture_state() -> dict:
    return {
        "current_time": OPENING_INSTANT,
        "transaction_seq": 100400,
        "cards": _fixture_cards(),
        "transactions": _fixture_transactions(),
        "statements": _fixture_statements(),
        "dispute_marks": {},
    }


AUTHORING_POLICY = {
    "seed": [
        "/cards",
        "/transactions",
        "/statements",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/transaction_seq",
        "/transactions/*/transaction_reference",
        "/statements/*/statement_reference",
    ],
    "collections": {
        "/transactions": {
            "key": "transaction_reference",
            "counter": "/transaction_seq",
            "counter_prefix": "ctxn_",
            "counter_offset": 0,
        },
        "/statements": {"key": "statement_reference"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring."""
    txn_after = after.get("transactions", {}) or {}
    stmt_after = after.get("statements", {}) or {}
    cards_after = after.get("cards", {}) or {}

    for key, row in txn_after.items():
        if row.get("transaction_reference") != key:
            raise ValueError(
                f"transaction {key}: transaction_reference must equal its key"
            )
        card = cards_after.get(row.get("card_reference"))
        if card is None:
            raise ValueError(
                f"transaction {key}: card_reference {row.get('card_reference')!r} is not "
                f"a known card ({sorted(cards_after)})"
            )
        if row.get("last4") != card.get("last4"):
            raise ValueError(
                f"transaction {key}: last4 must be {card.get('last4')!r} to match "
                f"{card.get('card_reference')}"
            )
        sref = row.get("statement_reference")
        if sref is not None:
            stmt = stmt_after.get(sref)
            if stmt is None:
                raise ValueError(
                    f"transaction {key}: statement_reference {sref!r} does not exist; "
                    "use null for an unbilled line"
                )
            if stmt.get("card_reference") != row.get("card_reference"):
                raise ValueError(
                    f"transaction {key}: statement {sref} belongs to "
                    f"{stmt.get('card_reference')}, not {row.get('card_reference')}"
                )
            if row.get("billing_state") != "BILLED":
                raise ValueError(
                    f"transaction {key}: a line on statement {sref} must have "
                    "billing_state 'BILLED'"
                )
        elif row.get("billing_state") != "UNBILLED":
            raise ValueError(
                f"transaction {key}: billing_state 'BILLED' requires a "
                "statement_reference; use 'UNBILLED' otherwise"
            )
        rel = row.get("related_transaction_reference")
        if rel is not None:
            other = txn_after.get(rel)
            if other is None:
                raise ValueError(
                    f"transaction {key}: related_transaction_reference {rel!r} does "
                    "not exist"
                )
            if other.get("card_reference") != row.get("card_reference"):
                raise ValueError(
                    f"transaction {key}: related transaction {rel} is on "
                    f"{other.get('card_reference')}, not {row.get('card_reference')}"
                )

    for key, stmt in stmt_after.items():
        if stmt.get("statement_reference") != key:
            raise ValueError(
                f"statement {key}: statement_reference must equal its key"
            )
        card = cards_after.get(stmt.get("card_reference"))
        if card is None:
            raise ValueError(
                f"statement {key}: card_reference {stmt.get('card_reference')!r} is "
                "not a known card"
            )
        if stmt.get("last4") != card.get("last4"):
            raise ValueError(
                f"statement {key}: last4 must be {card.get('last4')!r}"
            )
        prev = Decimal(str(stmt.get("previous_balance", 0)))
        purchases = Decimal(str(stmt.get("purchases_total", 0)))
        fees = Decimal(str(stmt.get("fees_and_interest_total", 0)))
        credits = Decimal(str(stmt.get("payments_and_credits_total", 0)))
        stated = Decimal(str(stmt.get("stated_new_balance", 0)))
        expected = prev + purchases + fees - credits
        if Decimal(str(stmt.get("computed_new_balance", 0))) != expected:
            raise ValueError(
                f"statement {key}: computed_new_balance must equal previous_balance + "
                f"purchases + fees - credits = {expected}"
            )
        if Decimal(str(stmt.get("variance", 0))) != stated - expected:
            raise ValueError(
                f"statement {key}: variance must equal stated_new_balance - "
                f"computed_new_balance = {stated - expected}"
            )
        due = _parse_date(stmt.get("payment_due_date", ""), "payment_due_date")
        sdate = _parse_date(stmt.get("statement_date", ""), "statement_date")
        if (due - sdate).days < MIN_DUE_DAYS:
            raise ValueError(
                f"statement {key}: payment_due_date must be at least {MIN_DUE_DAYS} "
                f"days after statement_date {sdate.isoformat()}"
            )
        prior = [
            s
            for s in stmt_after.values()
            if s.get("card_reference") == stmt.get("card_reference")
            and s.get("period_end", "") < stmt.get("period_end", "")
        ]
        if prior:
            latest_prior = max(prior, key=lambda s: s.get("period_end", ""))
            if Decimal(str(stmt.get("previous_balance", 0))) != Decimal(
                str(latest_prior.get("stated_new_balance", 0))
            ):
                raise ValueError(
                    f"statement {key}: previous_balance must equal "
                    f"{latest_prior.get('statement_reference')}.stated_new_balance = "
                    f"{latest_prior.get('stated_new_balance')}"
                )


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _cents(value: float) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"))


def _money(value: Decimal) -> float:
    return float(value.quantize(Decimal("0.01")))


def _text(value) -> str:
    """Render one changed value for the append-only revision trail."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _changed_pairs(pairs) -> List[Dict[str, str]]:
    """Serialize (field, old, new) triples into the revision-trail wire shape."""
    return [
        {"field": name, "from": _text(old), "to": _text(new)}
        for name, old, new in pairs
    ]


def _parse_date(value: str, field: str) -> date:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a YYYY-MM-DD string.")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{field} must be a real calendar date as YYYY-MM-DD.")
    if parsed.isoformat() != value:
        raise ValueError(f"{field} must be written as YYYY-MM-DD (got {value!r}).")
    return parsed


def _amount(value: object, field: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a number of USD, to 2 decimals.")
    try:
        dec = Decimal(str(value))
    except InvalidOperation:
        raise ValueError(f"{field} must be a number of USD, to 2 decimals.")
    if not dec.is_finite():
        raise ValueError(f"{field} must be finite.")
    if dec != dec.quantize(Decimal("0.01")):
        raise ValueError(f"{field} may have at most 2 decimals.")
    return dec.quantize(Decimal("0.01"))


def _period_end_after(day: date) -> date:
    """The next 18th strictly after `day`."""
    year, month = day.year, day.month
    candidate = date(year, month, CYCLE_CLOSE_DAY)
    if candidate > day:
        return candidate
    month += 1
    if month > 12:
        month = 1
        year += 1
    return date(year, month, CYCLE_CLOSE_DAY)


def _period_end_of(day: date) -> date:
    """The cycle-close date that covers `day` (the 18th on/after it)."""
    candidate = date(day.year, day.month, CYCLE_CLOSE_DAY)
    if day <= candidate:
        return candidate
    return _period_end_after(day)


def _period_start_for(end: date) -> date:
    year, month = end.year, end.month - 1
    if month < 1:
        month = 12
        year -= 1
    return date(year, month, CYCLE_CLOSE_DAY) + timedelta(days=1)


def _card_order(card_reference: str) -> tuple:
    return (0 if card_reference == "card_4412" else 1, card_reference)


class Refusal(Exception):
    """A controlled business refusal carrying its native error code."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _fail(code: str, message: str, field: Optional[str] = None):
    raise Refusal(code, message, field)


def _refusal_body(exc) -> dict:
    """Turn a controlled refusal (or a raw ValueError) into the native envelope."""
    if isinstance(exc, Refusal):
        return err(exc.code, exc.message, exc.field)
    return err("VALIDATION_ERROR", str(exc))


class CardBook:
    """CardBook: household card accounts, statements and dispute marks."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- clock / primitives ------------------------------------------------
    def _now(self) -> datetime:
        return datetime.fromisoformat(self.config.current_time).astimezone(CT)

    def _now_iso(self) -> str:
        return self._now().replace(microsecond=0).isoformat()

    def _today(self) -> date:
        return self._now().date()

    def _statement(self, ref: str) -> Optional[CardStatement]:
        return self.config.statements.get(ref)

    def _card_statements(self, card_reference: str) -> List[CardStatement]:
        rows = [
            s
            for s in self.config.statements.values()
            if s.card_reference == card_reference
        ]
        rows.sort(key=lambda s: (s.period_end, s.statement_reference))
        return rows

    def _latest_statement(self, card_reference: str) -> Optional[CardStatement]:
        rows = self._card_statements(card_reference)
        return rows[-1] if rows else None

    def _statement_date(self, ref: Optional[str]) -> Optional[str]:
        if ref is None:
            return None
        stmt = self._statement(ref)
        return stmt.statement_date if stmt else None

    def _window_end(self, statement_date: Optional[str]) -> Optional[str]:
        if statement_date is None:
            return None
        start = _parse_date(statement_date, "statement_date")
        return (start + timedelta(days=BILLING_ERROR_WINDOW_DAYS)).isoformat()

    def _period_statement(self, card_reference: str, day: date) -> Optional[CardStatement]:
        for stmt in self._card_statements(card_reference):
            start = _parse_date(stmt.period_start, "period_start")
            end = _parse_date(stmt.period_end, "period_end")
            if start <= day <= end:
                return stmt
        return None

    def _current_cycle(self, card_reference: str) -> Dict[str, str]:
        latest = self._latest_statement(card_reference)
        if latest is None:
            start = date(2026, 6, 19)
        else:
            start = _parse_date(latest.period_end, "period_end") + timedelta(days=1)
        end = _period_end_after(start - timedelta(days=1))
        return {"period_start": start.isoformat(), "period_end": end.isoformat()}

    def _active_mark(
        self, transaction_reference: str, dispute_reference: Optional[str] = None
    ) -> Optional[DisputeMark]:
        for mark in self.config.dispute_marks.values():
            if mark.state != "RECORDED":
                continue
            if mark.transaction_reference != transaction_reference:
                continue
            if dispute_reference is not None and mark.dispute_reference != dispute_reference:
                continue
            return mark
        return None

    def _mark_for_reference(self, dispute_reference: str) -> Optional[DisputeMark]:
        for mark in self.config.dispute_marks.values():
            if mark.state == "RECORDED" and mark.dispute_reference == dispute_reference:
                return mark
        return None

    def _marks_for_transaction(self, transaction_reference: str) -> List[DisputeMark]:
        rows = [
            m
            for m in self.config.dispute_marks.values()
            if m.transaction_reference == transaction_reference
        ]
        rows.sort(key=lambda m: (m.recorded_at, m.dispute_reference))
        return rows

    @staticmethod
    def _signed(txn: CardTransaction) -> Decimal:
        amount = _cents(txn.amount)
        return amount if txn.direction == "DEBIT" else -amount

    # -- derived statement figures ----------------------------------------
    def _statement_lines(self, statement_reference: str, include_voided: bool = False) -> List[CardTransaction]:
        rows = [
            t
            for t in self.config.transactions.values()
            if t.statement_reference == statement_reference
            and (include_voided or not t.voided)
        ]
        rows.sort(
            key=lambda t: (
                t.transaction_date,
                t.posting_date,
                t.transaction_reference,
            )
        )
        return rows

    def _period_totals(self, statement_reference: str) -> Dict[str, Decimal]:
        purchases = Decimal("0.00")
        fees = Decimal("0.00")
        credits = Decimal("0.00")
        count = 0
        disputed = 0
        for txn in self._statement_lines(statement_reference):
            count += 1
            if txn.dispute_reference is not None:
                disputed += 1
            amount = _cents(txn.amount)
            if txn.entry_type in DEBIT_TYPES:
                if txn.entry_type == "PURCHASE":
                    purchases += amount
                else:
                    fees += amount
            elif txn.entry_type in CREDIT_TYPES:
                credits += amount
            else:  # ADJUSTMENT follows its direction
                if txn.direction == "DEBIT":
                    purchases += amount
                else:
                    credits += amount
        return {
            "purchases": purchases,
            "fees": fees,
            "credits": credits,
            "count": count,
            "disputed": disputed,
        }

    def _unbilled_rows(self, card_reference: str) -> List[CardTransaction]:
        rows = [
            t
            for t in self.config.transactions.values()
            if t.card_reference == card_reference
            and t.statement_reference is None
            and not t.voided
        ]
        rows.sort(
            key=lambda t: (t.transaction_date, t.posting_date, t.transaction_reference)
        )
        return rows

    # -- serializers -------------------------------------------------------
    @staticmethod
    def _txn_short(txn: CardTransaction) -> dict:
        return {
            "transaction_reference": txn.transaction_reference,
            "card_reference": txn.card_reference,
            "last4": txn.last4,
            "entry_type": txn.entry_type,
            "direction": txn.direction,
            "merchant_name": txn.merchant_name,
            "merchant_category_code": txn.merchant_category_code,
            "amount": txn.amount,
            "transaction_date": txn.transaction_date,
            "posting_date": txn.posting_date,
            "billing_state": txn.billing_state,
            "statement_reference": txn.statement_reference,
            "dispute_reference": txn.dispute_reference,
            "related_transaction_reference": txn.related_transaction_reference,
            "revision": txn.revision,
            "voided": txn.voided,
        }

    def _txn_full(self, txn: CardTransaction) -> dict:
        body = self._txn_short(txn)
        statement_date = self._statement_date(txn.statement_reference)
        body.update(
            {
                "memo": txn.memo,
                "statement_date": statement_date,
                "billing_error_window_end": self._window_end(statement_date),
                "voided_at": txn.voided_at,
                "void_reason_code": txn.void_reason_code,
                "void_note": txn.void_note,
                "recorded_at": txn.recorded_at,
                "revisions": [r.model_dump() for r in txn.revisions],
                "dispute_marks": [m.model_dump() for m in self._marks_for_transaction(txn.transaction_reference)],
            }
        )
        return body

    def _statement_body(self, stmt: CardStatement) -> dict:
        totals = self._period_totals(stmt.statement_reference)
        return {
            "statement_reference": stmt.statement_reference,
            "card_reference": stmt.card_reference,
            "last4": stmt.last4,
            "period_start": stmt.period_start,
            "period_end": stmt.period_end,
            "statement_date": stmt.statement_date,
            "status": stmt.status,
            "revision": stmt.revision,
            "previous_balance": stmt.previous_balance,
            "purchases_total": stmt.purchases_total,
            "fees_and_interest_total": stmt.fees_and_interest_total,
            "payments_and_credits_total": stmt.payments_and_credits_total,
            "computed_new_balance": stmt.computed_new_balance,
            "stated_new_balance": stmt.stated_new_balance,
            "variance": stmt.variance,
            "minimum_payment": stmt.minimum_payment,
            "payment_due_date": stmt.payment_due_date,
            "billing_error_window_end": self._window_end(stmt.statement_date),
            "line_count": totals["count"],
            "disputed_line_count": totals["disputed"],
            "closed_at": stmt.closed_at,
            "reopened_at": stmt.reopened_at,
            "reopen_reason_code": stmt.reopen_reason_code,
            "correction_note": stmt.correction_note,
        }

    def _statement_summary(self, stmt: CardStatement) -> dict:
        body = self._statement_body(stmt)
        body.pop("closed_at", None)
        body.pop("reopened_at", None)
        body.pop("reopen_reason_code", None)
        body.pop("correction_note", None)
        return body

    @staticmethod
    def _line_view(txn: CardTransaction) -> dict:
        return {
            "transaction_reference": txn.transaction_reference,
            "entry_type": txn.entry_type,
            "direction": txn.direction,
            "merchant_name": txn.merchant_name,
            "amount": txn.amount,
            "transaction_date": txn.transaction_date,
            "posting_date": txn.posting_date,
            "dispute_reference": txn.dispute_reference,
            "related_transaction_reference": txn.related_transaction_reference,
            "revision": txn.revision,
        }

    # -- shared validation ------------------------------------------------
    def _require_card(self, card_reference: str) -> HouseholdCard:
        if not isinstance(card_reference, str) or not card_reference:
            _fail(
                "VALIDATION_ERROR",
                "card_reference is required; use card_4412 or card_9087 from "
                "get_reference_data.",
                "card_reference",
            )
        card = self.config.cards.get(card_reference)
        if card is None:
            _fail(
                "VALIDATION_ERROR",
                f"Unknown card_reference {card_reference!r}; use one of "
                f"{sorted(self.config.cards)}.",
                "card_reference",
            )
        return card

    def _require_txn(self, transaction_reference: str) -> CardTransaction:
        if not isinstance(transaction_reference, str) or not transaction_reference:
            _fail(
                "VALIDATION_ERROR",
                "transaction_reference is required; use an identifier from "
                "list_card_transactions.",
                "transaction_reference",
            )
        txn = self.config.transactions.get(transaction_reference)
        if txn is None:
            _fail(
                "NOT_FOUND",
                f"No card transaction with reference {transaction_reference}.",
                "transaction_reference",
            )
        return txn

    # ================================================================== #
    # Discovery reads
    # ================================================================== #
    @tool
    def get_reference_data(self) -> dict:
        """List the two household cards and every closed-set value CardBook accepts.

        Returns:
            dict: cards (with each card's derived current_cycle), entry_types,
            billing_states, statement_statuses, void/correction/reopen/withdraw
            reason codes, and constants (currency, cycle_close_day, timezone,
            minimum_days_between_statement_and_due_date, billing_error_window_days).
        """
        cards = []
        for ref in sorted(self.config.cards, key=_card_order):
            card = self.config.cards[ref]
            body = card.model_dump()
            body["current_cycle"] = self._current_cycle(ref)
            cards.append(body)
        return {
            "cards": cards,
            "entry_types": list(ENTRY_TYPES),
            "billing_states": ["UNBILLED", "BILLED"],
            "statement_statuses": ["CLOSED", "REOPENED"],
            "void_reason_codes": list(VOID_REASONS),
            "correction_reason_codes": list(CORRECTION_REASONS),
            "reopen_reason_codes": list(REOPEN_REASONS),
            "dispute_withdraw_reason_codes": list(WITHDRAW_REASONS),
            "constants": {
                "currency": "USD",
                "cycle_close_day": CYCLE_CLOSE_DAY,
                "timezone": "America/Chicago",
                "minimum_days_between_statement_and_due_date": MIN_DUE_DAYS,
                "billing_error_window_days": BILLING_ERROR_WINDOW_DAYS,
            },
        }

    @tool
    def list_cards(self, card_reference: Optional[str] = None) -> dict:
        """Read each household card's unbilled totals, latest statement and dispute count.

        Args:
            card_reference: Optional card_4412 or card_9087 from get_reference_data;
                omit to read both cards.

        Returns:
            dict: cards, each with credit_limit, current_cycle (period_start,
            period_end, unbilled_item_count, unbilled_net_total,
            disputed_unbilled_count), latest_statement summary, outstanding_balance
            and available_credit.
        """
        refs = sorted(self.config.cards, key=_card_order)
        if card_reference is not None:
            refs = [r for r in refs if r == card_reference]
        out = []
        for ref in refs:
            card = self.config.cards[ref]
            unbilled = self._unbilled_rows(ref)
            net = sum((self._signed(t) for t in unbilled), Decimal("0.00"))
            cycle = self._current_cycle(ref)
            cycle["unbilled_item_count"] = len(unbilled)
            cycle["unbilled_net_total"] = _money(net)
            cycle["disputed_unbilled_count"] = sum(
                1 for t in unbilled if t.dispute_reference is not None
            )
            latest = self._latest_statement(ref)
            latest_body = None
            stated = Decimal("0.00")
            if latest is not None:
                totals = self._period_totals(latest.statement_reference)
                latest_body = {
                    "statement_reference": latest.statement_reference,
                    "period_start": latest.period_start,
                    "period_end": latest.period_end,
                    "statement_date": latest.statement_date,
                    "status": latest.status,
                    "stated_new_balance": latest.stated_new_balance,
                    "minimum_payment": latest.minimum_payment,
                    "payment_due_date": latest.payment_due_date,
                    "disputed_line_count": totals["disputed"],
                }
                stated = _cents(latest.stated_new_balance)
            outstanding = stated + net
            body = card.model_dump()
            body["current_cycle"] = cycle
            body["latest_statement"] = latest_body
            body["outstanding_balance"] = _money(outstanding)
            body["available_credit"] = _money(_cents(card.credit_limit) - outstanding)
            out.append(body)
        return {"cards": out}

    @tool
    def list_card_transactions(
        self,
        card_reference: Optional[str] = None,
        billing_state: Optional[str] = None,
        statement_reference: Optional[str] = None,
        transaction_date_from: Optional[str] = None,
        transaction_date_to: Optional[str] = None,
        merchant_contains: Optional[str] = None,
        min_amount: Optional[float] = None,
        max_amount: Optional[float] = None,
        has_active_dispute: Optional[bool] = None,
        include_voided: bool = False,
        page: int = 1,
        page_size: int = 25,
    ) -> dict:
        """Find card lines by card, billing state, statement, dates, merchant or amount.

        Args:
            card_reference: Optional card_4412 or card_9087; omit to search both.
            billing_state: Optional UNBILLED or BILLED.
            statement_reference: Optional statement identifier from list_statements.
            transaction_date_from: Optional inclusive earliest YYYY-MM-DD.
            transaction_date_to: Optional inclusive latest YYYY-MM-DD.
            merchant_contains: Optional case-insensitive merchant fragment.
            min_amount: Optional inclusive lower bound on amount in USD.
            max_amount: Optional inclusive upper bound on amount in USD.
            has_active_dispute: true for marked lines, false for unmarked; omit for both.
            include_voided: Include voided lines; defaults to false.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page, 1 to 100; defaults to 25.

        Returns:
            dict: items ordered by transaction_date, posting_date and reference
            descending, plus net_total of the matching non-voided lines, page,
            page_size, total and has_more.
        """
        try:
            if isinstance(page, bool) or not isinstance(page, int) or page < 1:
                raise ValueError("page must be an integer of at least 1.")
            if isinstance(page_size, bool) or not isinstance(page_size, int):
                raise ValueError("page_size must be between 1 and 100.")
            if page_size < 1 or page_size > 100:
                raise ValueError("page_size must be between 1 and 100.")
            if billing_state is not None and billing_state not in ("UNBILLED", "BILLED"):
                raise ValueError("billing_state must be UNBILLED or BILLED.")
            if not isinstance(include_voided, bool):
                raise ValueError("include_voided must be a boolean.")
            if has_active_dispute is not None and not isinstance(has_active_dispute, bool):
                raise ValueError("has_active_dispute must be a boolean.")
            dfrom = (
                _parse_date(transaction_date_from, "transaction_date_from")
                if transaction_date_from is not None
                else None
            )
            dto = (
                _parse_date(transaction_date_to, "transaction_date_to")
                if transaction_date_to is not None
                else None
            )
            if dfrom is not None and dto is not None and dfrom > dto:
                raise ValueError(
                    "transaction_date_from must not be after transaction_date_to."
                )
            low = _amount(min_amount, "min_amount") if min_amount is not None else None
            high = _amount(max_amount, "max_amount") if max_amount is not None else None
            if low is not None and high is not None and low > high:
                raise ValueError("min_amount must not exceed max_amount.")
            if card_reference is not None:
                self._require_card(card_reference)
        except (ValueError, Refusal) as exc:
            return _refusal_body(exc)

        needle = merchant_contains.lower() if merchant_contains is not None else None
        rows = []
        for txn in self.config.transactions.values():
            if card_reference is not None and txn.card_reference != card_reference:
                continue
            if txn.voided and not include_voided:
                continue
            if billing_state is not None and txn.billing_state != billing_state:
                continue
            if statement_reference is not None and txn.statement_reference != statement_reference:
                continue
            tdate = _parse_date(txn.transaction_date, "transaction_date")
            if dfrom is not None and tdate < dfrom:
                continue
            if dto is not None and tdate > dto:
                continue
            if needle is not None and needle not in (txn.merchant_name or "").lower():
                continue
            if low is not None and _cents(txn.amount) < low:
                continue
            if high is not None and _cents(txn.amount) > high:
                continue
            marked = txn.dispute_reference is not None
            if has_active_dispute is not None and marked != has_active_dispute:
                continue
            rows.append(txn)

        rows.sort(
            key=lambda t: (t.transaction_date, t.posting_date, t.transaction_reference),
            reverse=True,
        )
        net = sum((self._signed(t) for t in rows if not t.voided), Decimal("0.00"))
        start = (page - 1) * page_size
        window = rows[start : start + page_size]
        return {
            "items": [self._txn_short(t) for t in window],
            "net_total": _money(net),
            "page": page,
            "page_size": page_size,
            "total": len(rows),
            "has_more": start + page_size < len(rows),
        }

    @tool
    def get_card_transaction(self, transaction_reference: str) -> dict:
        """Read one card line in full, including its correction and dispute history.

        Args:
            transaction_reference: Card line identifier from list_card_transactions
                or a statement line.

        Returns:
            dict: the line with merchant, amount, transaction_date, posting_date,
            billing_state, statement_reference, statement_date,
            billing_error_window_end, active dispute_reference, revision, void state,
            revisions trail and dispute_marks history.
        """
        txn = self.config.transactions.get(transaction_reference)
        if txn is None:
            return err(
                "NOT_FOUND",
                f"No card transaction with reference {transaction_reference}.",
                "transaction_reference",
            )
        return self._txn_full(txn)

    # ================================================================== #
    # Line writes
    # ================================================================== #
    def _peek_transaction_reference(self) -> Tuple[str, int]:
        """Reserve the next free card-line identifier without writing the counter."""
        seq = self.config.transaction_seq
        while True:
            seq += 1
            ref = f"ctxn_{seq}"
            if ref not in self.config.transactions:
                return ref, seq

    def _check_direction(self, entry_type: str, direction: Optional[str]) -> str:
        if entry_type == "ADJUSTMENT":
            if direction not in ("DEBIT", "CREDIT"):
                _fail(
                    "VALIDATION_ERROR",
                    "direction DEBIT or CREDIT is required for entry_type ADJUSTMENT.",
                    "direction",
                )
            return direction  # type: ignore[return-value]
        if direction is not None:
            _fail(
                "VALIDATION_ERROR",
                f"direction is derived for entry_type {entry_type}; supply direction "
                "only with ADJUSTMENT.",
                "direction",
            )
        return "DEBIT" if entry_type in DEBIT_TYPES else "CREDIT"

    def _validate_merchant(
        self, entry_type: str, merchant_name: Optional[str]
    ) -> Optional[str]:
        needs = entry_type in ("PURCHASE", "REFUND", "FEE", "ADJUSTMENT")
        if merchant_name is None:
            if needs:
                _fail(
                    "VALIDATION_ERROR",
                    f"merchant_name is required for entry_type {entry_type}.",
                    "merchant_name",
                )
            return None
        if not isinstance(merchant_name, str):
            _fail("VALIDATION_ERROR", "merchant_name must be text.", "merchant_name")
        if len(merchant_name) < 1 or len(merchant_name) > 80:
            _fail(
                "VALIDATION_ERROR",
                "merchant_name must be 1 to 80 characters.",
                "merchant_name",
            )
        return merchant_name

    def _validate_mcc(self, mcc: Optional[str]) -> Optional[str]:
        if mcc is None:
            return None
        if not isinstance(mcc, str) or re.fullmatch(r"[0-9]{4}", mcc) is None:
            _fail(
                "VALIDATION_ERROR",
                "merchant_category_code must be a four-digit code such as 5251.",
                "merchant_category_code",
            )
        return mcc

    def _validate_memo(self, memo: Optional[str]) -> Optional[str]:
        if memo is None:
            return None
        if not isinstance(memo, str):
            _fail("VALIDATION_ERROR", "memo must be text.", "memo")
        if len(memo) > 200:
            _fail("VALIDATION_ERROR", "memo must be at most 200 characters.", "memo")
        return memo

    def _check_late_linking(
        self, card_reference: str, entry_type: str, day: date
    ) -> None:
        """A REFUND/ADJUSTMENT answering a purchase stays in that purchase's cycle."""
        if entry_type not in ("REFUND", "ADJUSTMENT"):
            return
        stmt = self._period_statement(card_reference, day)
        if stmt is not None and stmt.status == "CLOSED":
            return
        after = [
            s
            for s in self._card_statements(card_reference)
            if _parse_date(s.period_start, "period_start") > day
        ]
        if after:
            earliest = min(after, key=lambda s: s.period_start)
            _fail(
                "CLOSED_PERIOD",
                f"posting_date {day.isoformat()} falls after statement "
                f"{earliest.statement_reference} closed on {earliest.period_end}; "
                "record the credit with a posting_date inside that period after "
                "reopen_statement_period, or use a posting_date in the open cycle.",
                "posting_date",
            )

    @tool
    def record_card_transaction(
        self,
        card_reference: str,
        entry_type: str,
        amount: float,
        transaction_date: str,
        posting_date: str,
        merchant_name: Optional[str] = None,
        merchant_category_code: Optional[str] = None,
        memo: Optional[str] = None,
        direction: Optional[str] = None,
        related_transaction_reference: Optional[str] = None,
    ) -> dict:
        """Record one posted card line so it appears as an unbilled current-cycle item.

        Args:
            card_reference: card_4412 or card_9087 from get_reference_data.
            entry_type: PURCHASE, REFUND, FEE, INTEREST_CHARGE, PAYMENT_CREDIT or
                ADJUSTMENT.
            amount: Positive USD magnitude to 2 decimals; direction carries the sign.
            transaction_date: Local calendar date the transaction happened, YYYY-MM-DD;
                not after posting_date.
            posting_date: Local calendar date the line cleared, YYYY-MM-DD; not after
                today and not inside a CLOSED statement period.
            merchant_name: Merchant text 1 to 80 characters; required for PURCHASE,
                REFUND, FEE and ADJUSTMENT, optional for PAYMENT_CREDIT and
                INTEREST_CHARGE.
            merchant_category_code: Optional four-digit MCC such as 5251.
            memo: Optional free text up to 200 characters.
            direction: DEBIT or CREDIT; accepted only with entry_type ADJUSTMENT.
            related_transaction_reference: The purchase this REFUND or ADJUSTMENT
                answers; required for those entry types.

        Returns:
            dict: the created line (transaction_reference, card_reference, last4,
            entry_type, direction, merchant_name, amount, transaction_date,
            posting_date, billing_state, statement_reference, dispute_reference,
            revision, voided, recorded_at).
        """
        try:
            card = self._require_card(card_reference)
            if entry_type not in ENTRY_TYPES:
                _fail(
                    "VALIDATION_ERROR",
                    f"entry_type must be one of {ENTRY_TYPES}.",
                    "entry_type",
                )
            try:
                amt = _amount(amount, "amount")
            except ValueError as exc:
                _fail("VALIDATION_ERROR", str(exc), "amount")
            if amt <= 0:
                _fail("VALIDATION_ERROR", "amount must be greater than zero.", "amount")
            try:
                tdate = _parse_date(transaction_date, "transaction_date")
                pdate = _parse_date(posting_date, "posting_date")
            except ValueError as exc:
                _fail("VALIDATION_ERROR", str(exc))
            if tdate > pdate:
                _fail(
                    "VALIDATION_ERROR",
                    "transaction_date must not be after posting_date.",
                    "transaction_date",
                )
            if pdate > self._today():
                _fail(
                    "VALIDATION_ERROR",
                    f"posting_date {pdate.isoformat()} is after today "
                    f"{self._today().isoformat()}.",
                    "posting_date",
                )
            merchant = self._validate_merchant(entry_type, merchant_name)
            mcc = self._validate_mcc(merchant_category_code)
            memo_text = self._validate_memo(memo)
            dir_value = self._check_direction(entry_type, direction)
            related = None
            if entry_type in ("REFUND", "ADJUSTMENT"):
                if not isinstance(related_transaction_reference, str) or not related_transaction_reference:
                    _fail(
                        "VALIDATION_ERROR",
                        f"related_transaction_reference is required for entry_type "
                        f"{entry_type}.",
                        "related_transaction_reference",
                    )
                related_txn = self.config.transactions.get(related_transaction_reference)
                if related_txn is None:
                    _fail(
                        "VALIDATION_ERROR",
                        f"related_transaction_reference "
                        f"{related_transaction_reference} does not exist.",
                        "related_transaction_reference",
                    )
                if related_txn.voided:
                    _fail(
                        "VALIDATION_ERROR",
                        f"related transaction {related_transaction_reference} is voided.",
                        "related_transaction_reference",
                    )
                if related_txn.card_reference != card_reference:
                    _fail(
                        "VALIDATION_ERROR",
                        f"related transaction {related_transaction_reference} is on "
                        f"{related_txn.card_reference}, not {card_reference}.",
                        "related_transaction_reference",
                    )
                related = related_txn.transaction_reference
            elif related_transaction_reference is not None:
                _fail(
                    "VALIDATION_ERROR",
                    "related_transaction_reference is accepted only with entry_type "
                    "REFUND or ADJUSTMENT.",
                    "related_transaction_reference",
                )

            self._check_late_linking(card_reference, entry_type, pdate)

            stmt = self._period_statement(card_reference, pdate)
            if stmt is not None and stmt.status == "CLOSED":
                _fail(
                    "CLOSED_PERIOD",
                    f"posting_date {pdate.isoformat()} falls inside closed statement "
                    f"{stmt.statement_reference}. Reopen that statement with "
                    "reopen_statement_period to take a late-presented line.",
                    "posting_date",
                )
            statement_reference = None
            billing_state = "UNBILLED"
            if stmt is not None and stmt.status == "REOPENED":
                statement_reference = stmt.statement_reference
                billing_state = "BILLED"

            ref, seq = self._peek_transaction_reference()
            txn = CardTransaction(
                transaction_reference=ref,
                card_reference=card_reference,
                last4=card.last4,
                entry_type=entry_type,  # type: ignore[arg-type]
                direction=dir_value,  # type: ignore[arg-type]
                merchant_name=merchant,
                merchant_category_code=mcc,
                amount=_money(amt),
                transaction_date=tdate.isoformat(),
                posting_date=pdate.isoformat(),
                memo=memo_text,
                related_transaction_reference=related,
                billing_state=billing_state,  # type: ignore[arg-type]
                statement_reference=statement_reference,
                revision=1,
                voided=False,
                recorded_at=self._now_iso(),
            )
            self.config.transaction_seq = seq
            self.config.transactions[ref] = txn
            return self._txn_short(txn) | {"recorded_at": txn.recorded_at}
        except (Refusal, ValueError) as exc:
            return _refusal_body(exc)

    @tool
    def correct_card_transaction(
        self,
        transaction_reference: str,
        reason_code: str,
        merchant_name: Optional[str] = None,
        merchant_category_code: Optional[str] = None,
        memo: Optional[str] = None,
        transaction_date: Optional[str] = None,
        amount: Optional[float] = None,
        posting_date: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Fix a mis-keyed card line in place, keeping an append-only revision trail.

        Args:
            transaction_reference: The card line to correct, from
                list_card_transactions.
            reason_code: MERCHANT_MISKEYED, DATE_MISKEYED, AMOUNT_MISKEYED,
                STATEMENT_FIGURE_MISKEYED or POSTING_DATE_MISKEYED.
            merchant_name: Replacement merchant text 1 to 80 characters; omit to
                leave unchanged.
            merchant_category_code: Replacement four-digit MCC; omit to leave unchanged.
            memo: Replacement memo up to 200 characters; omit to leave unchanged.
            transaction_date: Replacement local transaction date YYYY-MM-DD; omit to
                leave unchanged.
            amount: Replacement positive USD amount to 2 decimals; only while UNBILLED
                or on a REOPENED statement.
            posting_date: Replacement local posting date YYYY-MM-DD; only while
                UNBILLED or on a REOPENED statement.
            note: Optional explanation stored in the revisions trail.

        Returns:
            dict: the corrected line with its new revision and revisions trail; on a
            billed line the statement_reference is unchanged.
        """
        try:
            txn = self._require_txn(transaction_reference)
            if txn.voided:
                _fail(
                    "TRANSACTION_VOIDED",
                    f"Transaction {transaction_reference} is voided and cannot be "
                    "corrected.",
                    "transaction_reference",
                )
            if reason_code not in CORRECTION_REASONS:
                _fail(
                    "VALIDATION_ERROR",
                    f"reason_code must be one of {CORRECTION_REASONS}.",
                    "reason_code",
                )
            note_text = self._validate_memo(note)
            stmt = self._statement(txn.statement_reference) if txn.statement_reference else None
            locked = stmt is not None and stmt.status == "CLOSED"

            updates: Dict[str, object] = {}
            if merchant_name is not None:
                updates["merchant_name"] = self._validate_merchant(
                    txn.entry_type, merchant_name
                )
            if merchant_category_code is not None:
                updates["merchant_category_code"] = self._validate_mcc(
                    merchant_category_code
                )
            if memo is not None:
                updates["memo"] = self._validate_memo(memo)
            if transaction_date is not None:
                try:
                    updates["transaction_date"] = _parse_date(
                        transaction_date, "transaction_date"
                    ).isoformat()
                except ValueError as exc:
                    _fail("VALIDATION_ERROR", str(exc), "transaction_date")
            if amount is not None:
                if locked:
                    _fail(
                        "CLOSED_STATEMENT_IMMUTABLE",
                        f"Amount and posting date cannot change on a line billed to "
                        f"closed statement {stmt.statement_reference}. Record a REFUND "
                        "or ADJUSTMENT line, or reopen_statement_period first.",
                        "amount",
                    )
                try:
                    new_amount = _amount(amount, "amount")
                except ValueError as exc:
                    _fail("VALIDATION_ERROR", str(exc), "amount")
                if new_amount <= 0:
                    _fail(
                        "VALIDATION_ERROR",
                        "amount must be greater than zero.",
                        "amount",
                    )
                updates["amount"] = _money(new_amount)
            if posting_date is not None:
                if locked:
                    _fail(
                        "CLOSED_STATEMENT_IMMUTABLE",
                        f"Amount and posting date cannot change on a line billed to "
                        f"closed statement {stmt.statement_reference}. Record a REFUND "
                        "or ADJUSTMENT line, or reopen_statement_period first.",
                        "posting_date",
                    )
                try:
                    new_posting = _parse_date(posting_date, "posting_date")
                except ValueError as exc:
                    _fail("VALIDATION_ERROR", str(exc), "posting_date")
                if new_posting > self._today():
                    _fail(
                        "VALIDATION_ERROR",
                        f"posting_date {new_posting.isoformat()} is after today "
                        f"{self._today().isoformat()}.",
                        "posting_date",
                    )
                target = self._period_statement(txn.card_reference, new_posting)
                if target is not None and target.status == "CLOSED":
                    _fail(
                        "CLOSED_PERIOD",
                        f"posting_date {new_posting.isoformat()} falls inside closed "
                        f"statement {target.statement_reference}; that statement is "
                        "immutable. Reopen it first if the line belongs there.",
                        "posting_date",
                    )
                if stmt is not None and stmt.status == "REOPENED":
                    start = _parse_date(stmt.period_start, "period_start")
                    end = _parse_date(stmt.period_end, "period_end")
                    if not (start <= new_posting <= end):
                        _fail(
                            "VALIDATION_ERROR",
                            f"posting_date must stay inside reopened statement "
                            f"{stmt.statement_reference} "
                            f"({stmt.period_start} to {stmt.period_end}).",
                            "posting_date",
                        )
                elif stmt is None:
                    target_open = self._period_statement(txn.card_reference, new_posting)
                    if target_open is not None and target_open.status == "REOPENED":
                        updates["billing_state"] = "BILLED"
                        updates["statement_reference"] = target_open.statement_reference
                updates["posting_date"] = new_posting.isoformat()

            pairs = []
            for field_name, new_value in updates.items():
                old_value = getattr(txn, field_name)
                if old_value != new_value:
                    pairs.append((field_name, old_value, new_value))
            if not pairs:
                _fail(
                    "NO_CHANGES",
                    "No field would change; supply at least one replacement value "
                    "different from the recorded one.",
                )

            result_tdate = updates.get("transaction_date", txn.transaction_date)
            result_pdate = updates.get("posting_date", txn.posting_date)
            if str(result_tdate) > str(result_pdate):
                _fail(
                    "VALIDATION_ERROR",
                    "transaction_date must not be after posting_date.",
                    "transaction_date",
                )

            new_revision = txn.revision + 1
            entry = RevisionEntry(
                revision=new_revision,
                reason_code=reason_code,
                changed_at=self._now_iso(),
                note=note_text,
                changed_fields=_changed_pairs(pairs),
            )
            candidate = txn.model_copy(deep=True)
            for field_name, _old, new_value in pairs:
                setattr(candidate, field_name, new_value)
            candidate.revision = new_revision
            candidate.revisions = list(candidate.revisions) + [entry]
            candidate = CardTransaction(**candidate.model_dump())
            self.config.transactions[candidate.transaction_reference] = candidate
            return self._txn_full(candidate)
        except (Refusal, ValueError) as exc:
            return _refusal_body(exc)

    @tool
    def void_card_transaction(
        self,
        transaction_reference: str,
        reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Retire a card line recorded in error while it is still unbilled.

        Args:
            transaction_reference: The card line to retire, from
                list_card_transactions.
            reason_code: MISKEYED_AMOUNT, NEVER_PRESENTED, DUPLICATE_ENTRY or
                WRONG_CARD.
            note: Optional explanation stored with the void.

        Returns:
            dict: the voided line with voided true, voided_at, void_reason_code and
            void_note; the reference and all facts stay readable and the line is
            excluded from every unbilled and statement total.
        """
        try:
            txn = self._require_txn(transaction_reference)
            if txn.voided:
                _fail(
                    "ALREADY_VOIDED",
                    f"Transaction {transaction_reference} is already voided.",
                    "transaction_reference",
                )
            note_text = self._validate_memo(note)
            if reason_code not in VOID_REASONS:
                _fail(
                    "VALIDATION_ERROR",
                    f"reason_code must be one of {VOID_REASONS}.",
                    "reason_code",
                )
            stmt = self._statement(txn.statement_reference) if txn.statement_reference else None
            if stmt is not None and stmt.status == "CLOSED":
                _fail(
                    "CLOSED_STATEMENT_IMMUTABLE",
                    f"A line billed to closed statement {stmt.statement_reference} "
                    "cannot be voided; record a REFUND or ADJUSTMENT line instead.",
                    "transaction_reference",
                )
            if txn.dispute_reference is not None:
                _fail(
                    "ACTIVE_DISPUTE_MARK",
                    f"Transaction {transaction_reference} carries active dispute "
                    f"{txn.dispute_reference}; withdraw_dispute_reference first.",
                    "transaction_reference",
                )
            dependents = [
                t.transaction_reference
                for t in self.config.transactions.values()
                if t.related_transaction_reference == transaction_reference
                and not t.voided
            ]
            if dependents:
                _fail(
                    "LINKED_CREDIT_EXISTS",
                    f"Transaction {transaction_reference} is cited by live credit(s) "
                    f"{sorted(dependents)}; void those first.",
                    "transaction_reference",
                )
            txn.voided = True
            txn.voided_at = self._now_iso()
            txn.void_reason_code = reason_code  # type: ignore[assignment]
            txn.void_note = note_text
            self.config.transactions[transaction_reference] = txn
            return self._txn_full(txn)
        except (Refusal, ValueError) as exc:
            return _refusal_body(exc)

    # ================================================================== #
    # Statement lifecycle
    # ================================================================== #
    def _statement_ref_for(self, last4: str, period_end: date) -> str:
        base = f"stmt_{last4}_{period_end.strftime('%Y-%m')}"
        ref = base
        bump = 1
        while ref in self.config.statements:
            bump += 1
            ref = f"{base}_{bump}"
        return ref

    def _previous_balance(self, card_reference: str, period_end: date) -> Decimal:
        prior = [
            s
            for s in self._card_statements(card_reference)
            if _parse_date(s.period_end, "period_end") < period_end
        ]
        if not prior:
            return Decimal("0.00")
        latest = max(prior, key=lambda s: s.period_end)
        return _cents(latest.stated_new_balance)

    def _period_rows(
        self, card_reference: str, start: date, end: date, statement_reference: Optional[str]
    ) -> List[CardTransaction]:
        rows = []
        for txn in self.config.transactions.values():
            if txn.card_reference != card_reference or txn.voided:
                continue
            posting = _parse_date(txn.posting_date, "posting_date")
            if not (start <= posting <= end):
                continue
            if txn.statement_reference is None or txn.statement_reference == statement_reference:
                rows.append(txn)
        return rows

    def _compute(
        self,
        stmt: CardStatement,
        stated: Decimal,
        minimum: Decimal,
        due: date,
        sdate: date,
        note: Optional[str],
    ):
        """Derive the period figures without touching state."""
        start = _parse_date(stmt.period_start, "period_start")
        end = _parse_date(stmt.period_end, "period_end")
        rows = self._period_rows(stmt.card_reference, start, end, stmt.statement_reference)
        purchases = Decimal("0.00")
        fees = Decimal("0.00")
        credits = Decimal("0.00")
        for txn in rows:
            amount = _cents(txn.amount)
            if txn.entry_type == "PURCHASE":
                purchases += amount
            elif txn.entry_type in ("FEE", "INTEREST_CHARGE"):
                fees += amount
            elif txn.entry_type in CREDIT_TYPES:
                credits += amount
            elif txn.direction == "DEBIT":
                purchases += amount
            else:
                credits += amount
        previous = _cents(stmt.previous_balance)
        computed = previous + purchases + fees - credits
        figures = {
            "purchases_total": _money(purchases),
            "fees_and_interest_total": _money(fees),
            "payments_and_credits_total": _money(credits),
            "computed_new_balance": _money(computed),
            "stated_new_balance": _money(stated),
            "variance": _money(stated - computed),
            "minimum_payment": _money(minimum),
            "payment_due_date": due.isoformat(),
            "statement_date": sdate.isoformat(),
            "correction_note": note,
            "line_count": len(rows),
            "disputed_line_count": sum(1 for t in rows if t.dispute_reference),
        }
        return figures, rows

    def _stage_figures(
        self, stmt: CardStatement, figures: dict, rows: List[CardTransaction]
    ) -> Tuple[CardStatement, List[CardTransaction]]:
        """Build a validated statement candidate plus its re-billed line copies."""
        candidate = stmt.model_copy(deep=True)
        for name, value in figures.items():
            setattr(candidate, name, value)
        txns = []
        for txn in rows:
            copy = txn.model_copy(deep=True)
            copy.billing_state = "BILLED"
            copy.statement_reference = candidate.statement_reference
            txns.append(copy)
        candidate = CardStatement(**candidate.model_dump())
        return candidate, txns

    def _commit(self, candidate: CardStatement, txns: List[CardTransaction]) -> None:
        """Install a fully validated statement and its re-billed lines."""
        for copy in txns:
            self.config.transactions[copy.transaction_reference] = copy
        self.config.statements[candidate.statement_reference] = candidate

    @tool
    def close_statement_period(
        self,
        card_reference: str,
        stated_new_balance: float,
        minimum_payment: float,
        payment_due_date: str,
        statement_date: Optional[str] = None,
        correction_note: Optional[str] = None,
    ) -> dict:
        """Close one card's 18th-of-month cycle into a statement and bill its lines.

        Args:
            card_reference: card_4412 or card_9087 from get_reference_data.
            stated_new_balance: New balance transcribed from the issuer statement in
                USD to 2 decimals.
            minimum_payment: Minimum payment transcribed in USD to 2 decimals.
            payment_due_date: Payment due date YYYY-MM-DD, at least 21 days after
                statement_date.
            statement_date: Statement production date YYYY-MM-DD, on or after
                period_end and not after today; omit to use period_end.
            correction_note: Required explanation when stated_new_balance differs
                from the computed balance; otherwise optional.

        Returns:
            dict: the closed statement with period dates, previous_balance, computed
            and stated totals, variance, minimum_payment, payment_due_date,
            billing_error_window_end, line_count and disputed_line_count.
        """
        try:
            self._require_card(card_reference)
            try:
                stated = _amount(stated_new_balance, "stated_new_balance")
                minimum = _amount(minimum_payment, "minimum_payment")
            except ValueError as exc:
                _fail("VALIDATION_ERROR", str(exc))
            if minimum < 0:
                _fail(
                    "VALIDATION_ERROR",
                    "minimum_payment must not be negative.",
                    "minimum_payment",
                )
            try:
                due = _parse_date(payment_due_date, "payment_due_date")
            except ValueError as exc:
                _fail("VALIDATION_ERROR", str(exc), "payment_due_date")
            note_text = self._validate_memo(correction_note)
            today = self._today()

            latest = self._latest_statement(card_reference)
            if latest is not None and latest.status == "REOPENED":
                stmt = latest
            else:
                if latest is None:
                    start = date(2026, 6, 19)
                else:
                    start = _parse_date(latest.period_end, "period_end") + timedelta(days=1)
                end = _period_end_after(start - timedelta(days=1))
                if end > today:
                    _fail(
                        "PERIOD_NOT_CLOSED_YET",
                        f"The current cycle for {card_reference} runs "
                        f"{start.isoformat()} to {end.isoformat()} and cannot be closed "
                        f"before {end.isoformat()} (today is {today.isoformat()}).",
                        "card_reference",
                    )
                existing = self._period_statement(card_reference, end)
                if existing is not None:
                    _fail(
                        "DUPLICATE_CLOSE",
                        f"Statement {existing.statement_reference} already covers the "
                        f"period ending {end.isoformat()} for {card_reference}.",
                        "card_reference",
                    )
                card = self.config.cards[card_reference]
                stmt = CardStatement(
                    statement_reference=self._statement_ref_for(card.last4, end),
                    card_reference=card_reference,
                    last4=card.last4,
                    period_start=start.isoformat(),
                    period_end=end.isoformat(),
                    statement_date=end.isoformat(),
                    status="CLOSED",
                    revision=1,
                    previous_balance=_money(self._previous_balance(card_reference, end)),
                    payment_due_date=due.isoformat(),
                )

            period_end = _parse_date(stmt.period_end, "period_end")
            if period_end > today:
                _fail(
                    "PERIOD_NOT_CLOSED_YET",
                    f"The period for {stmt.statement_reference} ends "
                    f"{stmt.period_end} and cannot be closed before then.",
                    "card_reference",
                )
            if statement_date is None:
                sdate = period_end
            else:
                try:
                    sdate = _parse_date(statement_date, "statement_date")
                except ValueError as exc:
                    _fail("VALIDATION_ERROR", str(exc), "statement_date")
                if sdate < period_end:
                    _fail(
                        "VALIDATION_ERROR",
                        f"statement_date must be on or after period_end "
                        f"{stmt.period_end}.",
                        "statement_date",
                    )
                if sdate > today:
                    _fail(
                        "VALIDATION_ERROR",
                        f"statement_date {sdate.isoformat()} is after today "
                        f"{today.isoformat()}.",
                        "statement_date",
                    )
            if (due - sdate).days < MIN_DUE_DAYS:
                _fail(
                    "DUE_DATE_TOO_SOON",
                    f"payment_due_date {due.isoformat()} is fewer than {MIN_DUE_DAYS} "
                    f"days after statement_date {sdate.isoformat()}.",
                    "payment_due_date",
                )

            figures, rows = self._compute(stmt, stated, minimum, due, sdate, note_text)
            if figures["variance"] != 0 and not note_text:
                _fail(
                    "VARIANCE_NOTE_REQUIRED",
                    f"stated_new_balance {_money(stated)} differs from the computed "
                    f"balance {figures['computed_new_balance']}; supply "
                    "correction_note to explain the variance.",
                    "correction_note",
                )
            before = {
                "purchases_total": stmt.purchases_total,
                "fees_and_interest_total": stmt.fees_and_interest_total,
                "payments_and_credits_total": stmt.payments_and_credits_total,
                "computed_new_balance": stmt.computed_new_balance,
                "variance": stmt.variance,
            }
            candidate, txns = self._stage_figures(stmt, figures, rows)
            candidate.status = "CLOSED"
            candidate.closed_at = self._now_iso()
            if candidate.revisions:
                pairs = [
                    (name, old, figures[name])
                    for name, old in before.items()
                    if old != figures[name]
                ]
                candidate.revision += 1
                candidate.revisions = list(candidate.revisions) + [
                    StatementRevision(
                        revision=candidate.revision,
                        reason_code="STATEMENT_FIGURE_MISKEYED",
                        changed_at=candidate.closed_at,
                        note=note_text,
                        changed_fields=_changed_pairs(pairs),
                    )
                ]
            candidate = CardStatement(**candidate.model_dump())
            self._commit(candidate, txns)
            return self._statement_body(candidate)
        except (Refusal, ValueError) as exc:
            return _refusal_body(exc)

    @tool
    def correct_statement_period(
        self,
        statement_reference: str,
        stated_new_balance: Optional[float] = None,
        minimum_payment: Optional[float] = None,
        payment_due_date: Optional[str] = None,
        statement_date: Optional[str] = None,
        correction_note: Optional[str] = None,
    ) -> dict:
        """Repair mis-keyed statement figures on a reopened statement.

        Args:
            statement_reference: Statement identifier from list_statements or
                get_statement.
            stated_new_balance: Corrected transcribed new balance in USD to 2
                decimals; omit to leave unchanged.
            minimum_payment: Corrected minimum payment in USD to 2 decimals; omit to
                leave unchanged.
            payment_due_date: Corrected due date YYYY-MM-DD, at least 21 days after
                the resulting statement_date.
            statement_date: Corrected statement date YYYY-MM-DD, on or after
                period_end and not after today.
            correction_note: Explanation stored on the statement; required when the
                resulting variance is non-zero.

        Returns:
            dict: the updated statement with recomputed variance, revision and
            correction_note; line-level facts are untouched.
        """
        try:
            stmt = self._statement(statement_reference)
            if stmt is None:
                _fail(
                    "NOT_FOUND",
                    f"No statement with reference {statement_reference}.",
                    "statement_reference",
                )
            if stmt.status != "REOPENED":
                _fail(
                    "STATEMENT_NOT_REOPENED",
                    f"Statement {statement_reference} is {stmt.status}; call "
                    "reopen_statement_period before correcting its figures.",
                    "statement_reference",
                )
            note_text = (
                self._validate_memo(correction_note)
                if correction_note is not None
                else stmt.correction_note
            )
            stated = _cents(stmt.stated_new_balance)
            if stated_new_balance is not None:
                try:
                    stated = _amount(stated_new_balance, "stated_new_balance")
                except ValueError as exc:
                    _fail("VALIDATION_ERROR", str(exc), "stated_new_balance")
            minimum = _cents(stmt.minimum_payment)
            if minimum_payment is not None:
                try:
                    minimum = _amount(minimum_payment, "minimum_payment")
                except ValueError as exc:
                    _fail("VALIDATION_ERROR", str(exc), "minimum_payment")
                if minimum < 0:
                    _fail(
                        "VALIDATION_ERROR",
                        "minimum_payment must not be negative.",
                        "minimum_payment",
                    )
            try:
                due = _parse_date(
                    payment_due_date
                    if payment_due_date is not None
                    else stmt.payment_due_date,
                    "payment_due_date",
                )
            except ValueError as exc:
                _fail("VALIDATION_ERROR", str(exc), "payment_due_date")
            try:
                sdate = _parse_date(
                    statement_date
                    if statement_date is not None
                    else stmt.statement_date,
                    "statement_date",
                )
            except ValueError as exc:
                _fail("VALIDATION_ERROR", str(exc), "statement_date")
            period_end = _parse_date(stmt.period_end, "period_end")
            if sdate < period_end:
                _fail(
                    "VALIDATION_ERROR",
                    f"statement_date must be on or after period_end {stmt.period_end}.",
                    "statement_date",
                )
            if sdate > self._today():
                _fail(
                    "VALIDATION_ERROR",
                    f"statement_date {sdate.isoformat()} is after today "
                    f"{self._today().isoformat()}.",
                    "statement_date",
                )
            if (due - sdate).days < MIN_DUE_DAYS:
                _fail(
                    "DUE_DATE_TOO_SOON",
                    f"payment_due_date {due.isoformat()} is fewer than {MIN_DUE_DAYS} "
                    f"days after statement_date {sdate.isoformat()}.",
                    "payment_due_date",
                )

            pairs = []
            for name, old, new in (
                ("stated_new_balance", stmt.stated_new_balance, _money(stated)),
                ("minimum_payment", stmt.minimum_payment, _money(minimum)),
                ("payment_due_date", stmt.payment_due_date, due.isoformat()),
                ("statement_date", stmt.statement_date, sdate.isoformat()),
                ("correction_note", stmt.correction_note, note_text),
            ):
                if old != new:
                    pairs.append((name, old, new))
            if not pairs:
                _fail(
                    "NO_CHANGES",
                    "No statement figure would change; supply at least one corrected "
                    "value different from the recorded one.",
                )

            figures, rows = self._compute(stmt, stated, minimum, due, sdate, note_text)
            if figures["variance"] != 0 and not note_text:
                _fail(
                    "VARIANCE_NOTE_REQUIRED",
                    f"stated_new_balance {_money(stated)} differs from the computed "
                    f"balance {figures['computed_new_balance']}; supply "
                    "correction_note to explain the variance.",
                    "correction_note",
                )
            new_revision = stmt.revision + 1
            entry = StatementRevision(
                revision=new_revision,
                reason_code="STATEMENT_FIGURE_MISKEYED",
                changed_at=self._now_iso(),
                note=note_text,
                changed_fields=_changed_pairs(pairs),
            )
            candidate, txns = self._stage_figures(stmt, figures, rows)
            candidate.revision = new_revision
            candidate.revisions = list(candidate.revisions) + [entry]
            candidate = CardStatement(**candidate.model_dump())
            self._commit(candidate, txns)
            return self._statement_body(candidate)
        except (Refusal, ValueError) as exc:
            return _refusal_body(exc)

    @tool
    def reopen_statement_period(
        self,
        card_reference: str,
        reason_code: str,
        statement_reference: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Unlock the card's most recent closed statement so it can be corrected and re-closed.

        Args:
            card_reference: card_4412 or card_9087 from get_reference_data.
            reason_code: LATE_PRESENTMENT or MISSING_LINE.
            statement_reference: Optional statement identifier; when supplied it must
                be the card's latest statement.
            note: Optional explanation stored with the reopen.

        Returns:
            dict: the reopened statement with status REOPENED, reopened_at,
            reopen_reason_code and next_step describing the re-close path.
        """
        try:
            self._require_card(card_reference)
            if reason_code not in REOPEN_REASONS:
                _fail(
                    "VALIDATION_ERROR",
                    f"reason_code must be one of {REOPEN_REASONS}.",
                    "reason_code",
                )
            note_text = self._validate_memo(note)
            latest = self._latest_statement(card_reference)
            if latest is None:
                _fail(
                    "NO_STATEMENT",
                    f"{card_reference} has no statement to reopen.",
                    "card_reference",
                )
            if statement_reference is not None:
                target = self._statement(statement_reference)
                if target is None:
                    _fail(
                        "NOT_FOUND",
                        f"No statement with reference {statement_reference}.",
                        "statement_reference",
                    )
                if target.statement_reference != latest.statement_reference:
                    _fail(
                        "LATER_STATEMENT_EXISTS",
                        f"Statement {statement_reference} cannot be reopened because "
                        f"{latest.statement_reference} already depends on its balance.",
                        "statement_reference",
                    )
            stmt = latest
            if stmt.status == "REOPENED":
                _fail(
                    "STATEMENT_ALREADY_REOPENED",
                    f"Statement {stmt.statement_reference} is already REOPENED; record "
                    "or correct the line, then call close_statement_period.",
                    "card_reference",
                )
            stmt.status = "REOPENED"
            stmt.reopened_at = self._now_iso()
            stmt.reopen_reason_code = reason_code  # type: ignore[assignment]
            stmt.revision += 1
            stmt.revisions.append(
                StatementRevision(
                    revision=stmt.revision,
                    reason_code=reason_code,
                    changed_at=self._now_iso(),
                    note=note_text,
                    changed_fields=[
                        {"field": "status", "from": "CLOSED", "to": "REOPENED"}
                    ],
                )
            )
            self.config.statements[stmt.statement_reference] = stmt
            body = self._statement_body(stmt)
            body["next_step"] = (
                "Record or correct the line, then call close_statement_period to "
                "re-close the period."
            )
            return body
        except (Refusal, ValueError) as exc:
            return _refusal_body(exc)

    @tool
    def get_statement(self, statement_reference: str) -> dict:
        """Read one statement in full, including its lines and dispute marks.

        Args:
            statement_reference: Statement identifier from list_statements or
                list_cards.

        Returns:
            dict: the Reg Z content items, computed-versus-stated variance, derived
            billing_error_window_end, line_count, disputed_line_count and the
            statement lines with dispute_reference and revision.
        """
        stmt = self._statement(statement_reference)
        if stmt is None:
            return err(
                "NOT_FOUND",
                f"No statement with reference {statement_reference}.",
                "statement_reference",
            )
        body = self._statement_body(stmt)
        body["lines_recomputed"] = stmt.status == "REOPENED"
        body["lines"] = [
            self._line_view(t)
            for t in self._statement_lines(statement_reference)
        ]
        return body

    @tool
    def list_statements(
        self,
        card_reference: Optional[str] = None,
        period_end_from: Optional[str] = None,
        period_end_to: Optional[str] = None,
        status: Optional[str] = None,
        page: int = 1,
        page_size: int = 25,
    ) -> dict:
        """Read past statements per card, filtered by period-end window or status.

        Args:
            card_reference: card_4412 or card_9087; omit for both cards.
            period_end_from: Inclusive earliest period_end as YYYY-MM-DD, e.g.
                2026-05-18.
            period_end_to: Inclusive latest period_end as YYYY-MM-DD, e.g. 2026-07-18.
            status: CLOSED or REOPENED; omit for both.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page, 1 to 100; defaults to 25.

        Returns:
            dict: items ordered by card (4412 then 9087) and period_end descending,
            each with balances, variance, minimum payment, due date, line counts;
            plus page, page_size, total and has_more.
        """
        try:
            if isinstance(page, bool) or not isinstance(page, int) or page < 1:
                raise ValueError("page must be an integer of at least 1.")
            if isinstance(page_size, bool) or not isinstance(page_size, int):
                raise ValueError("page_size must be between 1 and 100.")
            if page_size < 1 or page_size > 100:
                raise ValueError("page_size must be between 1 and 100.")
            if status is not None and status not in ("CLOSED", "REOPENED"):
                raise ValueError("status must be CLOSED or REOPENED.")
            dfrom = (
                _parse_date(period_end_from, "period_end_from")
                if period_end_from is not None
                else None
            )
            dto = (
                _parse_date(period_end_to, "period_end_to")
                if period_end_to is not None
                else None
            )
            if card_reference is not None:
                self._require_card(card_reference)
        except (ValueError, Refusal) as exc:
            return _refusal_body(exc)

        rows = list(self.config.statements.values())
        if card_reference is not None:
            rows = [s for s in rows if s.card_reference == card_reference]
        if status is not None:
            rows = [s for s in rows if s.status == status]
        if dfrom is not None:
            rows = [s for s in rows if _parse_date(s.period_end, "period_end") >= dfrom]
        if dto is not None:
            rows = [s for s in rows if _parse_date(s.period_end, "period_end") <= dto]
        rows.sort(key=lambda s: s.period_end, reverse=True)
        rows.sort(key=lambda s: _card_order(s.card_reference))

        start = (page - 1) * page_size
        window = rows[start : start + page_size]
        return {
            "items": [self._statement_summary(s) for s in window],
            "page": page,
            "page_size": page_size,
            "total": len(rows),
            "has_more": start + page_size < len(rows),
        }

    # ================================================================== #
    # Dispute marks
    # ================================================================== #
    def _dispute_target(self, transaction_reference: str) -> CardTransaction:
        txn = self.config.transactions.get(transaction_reference)
        if txn is None:
            _fail(
                "NOT_FOUND",
                f"No card transaction with reference {transaction_reference}.",
                "transaction_reference",
            )
        if txn.voided:
            _fail(
                "TRANSACTION_VOIDED",
                f"Transaction {transaction_reference} is voided; a dispute mark "
                "cannot be recorded on it.",
                "transaction_reference",
            )
        if txn.entry_type != "PURCHASE":
            _fail(
                "NOT_A_PURCHASE",
                f"Transaction {transaction_reference} is a {txn.entry_type}; only "
                "PURCHASE lines can carry a dispute reference.",
                "transaction_reference",
            )
        return txn

    def _dispute_payload(self, txn: CardTransaction, mark: DisputeMark) -> dict:
        statement_date = self._statement_date(txn.statement_reference)
        return {
            "transaction_reference": txn.transaction_reference,
            "card_reference": txn.card_reference,
            "last4": txn.last4,
            "entry_type": txn.entry_type,
            "merchant_name": txn.merchant_name,
            "amount": txn.amount,
            "transaction_date": txn.transaction_date,
            "posting_date": txn.posting_date,
            "billing_state": txn.billing_state,
            "statement_reference": txn.statement_reference,
            "statement_date": statement_date,
            "billing_error_window_end": self._window_end(statement_date),
            "dispute_reference": txn.dispute_reference,
            "dispute_mark": mark.model_dump(),
        }

    @tool
    def record_dispute_reference(
        self,
        transaction_reference: str,
        dispute_reference: str,
        note: Optional[str] = None,
    ) -> dict:
        """Record the opaque CardGuard dispute reference onto one card transaction.

        Args:
            transaction_reference: The card line found in CardBook and handed to
                CardGuard, from list_card_transactions or get_statement lines.
            dispute_reference: The opaque reference CardGuard returned, 1 to 64
                characters; stored verbatim.
            note: Optional note stored with the mark.

        Returns:
            dict: the line with its unchanged merchant, amount, transaction_date and
            statement facts, the recorded dispute_reference, the dispute_mark and the
            derived billing_error_window_end for display.
        """
        try:
            txn = self._dispute_target(transaction_reference)
            if not isinstance(dispute_reference, str) or not dispute_reference.strip():
                _fail(
                    "VALIDATION_ERROR",
                    "dispute_reference must be a non-empty CardGuard reference.",
                    "dispute_reference",
                )
            if len(dispute_reference) > 64:
                _fail(
                    "VALIDATION_ERROR",
                    "dispute_reference must be at most 64 characters.",
                    "dispute_reference",
                )
            note_text = self._validate_memo(note)
            if txn.dispute_reference is not None:
                _fail(
                    "DISPUTE_ALREADY_RECORDED",
                    f"Transaction {transaction_reference} already carries active "
                    f"dispute {txn.dispute_reference}; withdraw_dispute_reference "
                    "first.",
                    "transaction_reference",
                )
            other = self._mark_for_reference(dispute_reference)
            if other is not None:
                _fail(
                    "DISPUTE_REFERENCE_IN_USE",
                    f"Dispute {dispute_reference} is already recorded on transaction "
                    f"{other.transaction_reference}.",
                    "dispute_reference",
                )
            mark = DisputeMark(
                dispute_reference=dispute_reference,
                transaction_reference=transaction_reference,
                card_reference=txn.card_reference,
                state="RECORDED",
                recorded_at=self._now_iso(),
                recorded_note=note_text,
            )
            self.config.dispute_marks[
                f"{transaction_reference}|{dispute_reference}"
            ] = mark
            txn.dispute_reference = dispute_reference
            self.config.transactions[transaction_reference] = txn
            body = self._dispute_payload(txn, mark)
            body["statement_totals_unchanged"] = True
            return body
        except (Refusal, ValueError) as exc:
            return _refusal_body(exc)

    @tool
    def correct_dispute_reference(
        self,
        transaction_reference: str,
        dispute_reference: str,
        target_transaction_reference: str,
        note: Optional[str] = None,
    ) -> dict:
        """Move a dispute mark recorded against the wrong card line to the correct line.

        Args:
            transaction_reference: The line currently holding the mis-recorded mark.
            dispute_reference: The reference currently recorded on that line; it must
                match the line's active mark.
            target_transaction_reference: The correct card line the mark must move to.
            note: Optional note stored on the new mark and on the withdrawal.

        Returns:
            dict: dispute_reference with withdrawn_from (the old line, now
            WRONG_TRANSACTION) and recorded_on (the target line with its merchant,
            amount, dates, billing state, statement and billing_error_window_end).
        """
        try:
            source = self._require_txn(transaction_reference)
            if not isinstance(dispute_reference, str) or not dispute_reference:
                _fail(
                    "VALIDATION_ERROR",
                    "dispute_reference must be a non-empty CardGuard reference.",
                    "dispute_reference",
                )
            note_text = self._validate_memo(note)
            source_mark = self._active_mark(transaction_reference, dispute_reference)
            if source_mark is None:
                _fail(
                    "NO_ACTIVE_DISPUTE_MARK",
                    f"Transaction {transaction_reference} carries no active dispute "
                    f"{dispute_reference}.",
                    "dispute_reference",
                )
            target = self._dispute_target(target_transaction_reference)
            if target.transaction_reference == transaction_reference:
                _fail(
                    "VALIDATION_ERROR",
                    "target_transaction_reference must differ from the line currently "
                    "holding the mark.",
                    "target_transaction_reference",
                )
            if target.dispute_reference is not None:
                _fail(
                    "TARGET_ALREADY_DISPUTED",
                    f"Transaction {target_transaction_reference} already carries active "
                    f"dispute {target.dispute_reference}.",
                    "target_transaction_reference",
                )
            now = self._now_iso()
            mark = DisputeMark(
                dispute_reference=dispute_reference,
                transaction_reference=target.transaction_reference,
                card_reference=target.card_reference,
                state="RECORDED",
                recorded_at=now,
                recorded_note=note_text,
            )
            withdrawn = source_mark.model_copy(deep=True)
            withdrawn.state = "WITHDRAWN"
            withdrawn.withdrawn_at = now
            withdrawn.withdraw_reason_code = "WRONG_TRANSACTION"
            withdrawn.withdraw_note = note_text
            new_source = source.model_copy(deep=True)
            new_source.dispute_reference = None
            new_target = target.model_copy(deep=True)
            new_target.dispute_reference = dispute_reference

            self.config.dispute_marks[
                f"{transaction_reference}|{dispute_reference}"
            ] = withdrawn
            self.config.transactions[transaction_reference] = new_source
            self.config.dispute_marks[
                f"{target.transaction_reference}|{dispute_reference}"
            ] = mark
            self.config.transactions[target.transaction_reference] = new_target

            statement_date = self._statement_date(target.statement_reference)
            return {
                "dispute_reference": dispute_reference,
                "withdrawn_from": {
                    "transaction_reference": source.transaction_reference,
                    "card_reference": source.card_reference,
                    "state": "WITHDRAWN",
                    "withdrawn_at": now,
                    "withdraw_reason_code": "WRONG_TRANSACTION",
                    "dispute_reference": None,
                },
                "recorded_on": {
                    "transaction_reference": target.transaction_reference,
                    "card_reference": target.card_reference,
                    "last4": target.last4,
                    "merchant_name": target.merchant_name,
                    "amount": target.amount,
                    "transaction_date": target.transaction_date,
                    "billing_state": target.billing_state,
                    "statement_reference": target.statement_reference,
                    "billing_error_window_end": self._window_end(statement_date),
                    "state": "RECORDED",
                    "recorded_at": now,
                    "dispute_reference": dispute_reference,
                },
            }
        except (Refusal, ValueError) as exc:
            return _refusal_body(exc)

    @tool
    def withdraw_dispute_reference(
        self,
        transaction_reference: str,
        dispute_reference: str,
        reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Remove a dispute mark recorded in error; the CardGuard dispute itself is unchanged.

        Args:
            transaction_reference: The card line holding the mark to withdraw.
            dispute_reference: The active CardGuard reference to withdraw.
            reason_code: WRONG_TRANSACTION or RECORDED_IN_ERROR.
            note: Optional note stored with the withdrawal.

        Returns:
            dict: the line with dispute_reference null, the WITHDRAWN dispute_mark, and
            cardguard_dispute_unchanged true; merchant, amount, dates and statement
            totals stay as recorded.
        """
        try:
            txn = self._require_txn(transaction_reference)
            if reason_code not in WITHDRAW_REASONS:
                _fail(
                    "VALIDATION_ERROR",
                    f"reason_code must be one of {WITHDRAW_REASONS}.",
                    "reason_code",
                )
            note_text = self._validate_memo(note)
            mark = self._active_mark(transaction_reference, dispute_reference)
            if mark is None:
                _fail(
                    "NO_ACTIVE_DISPUTE_MARK",
                    f"Transaction {transaction_reference} carries no active dispute "
                    f"{dispute_reference}.",
                    "dispute_reference",
                )
            withdrawn = mark.model_copy(deep=True)
            withdrawn.state = "WITHDRAWN"
            withdrawn.withdrawn_at = self._now_iso()
            withdrawn.withdraw_reason_code = reason_code  # type: ignore[assignment]
            withdrawn.withdraw_note = note_text
            candidate = txn.model_copy(deep=True)
            candidate.dispute_reference = None
            self.config.dispute_marks[
                f"{transaction_reference}|{dispute_reference}"
            ] = withdrawn
            self.config.transactions[transaction_reference] = candidate
            body = self._dispute_payload(candidate, withdrawn)
            body["cardguard_dispute_unchanged"] = True
            return body
        except (Refusal, ValueError) as exc:
            return _refusal_body(exc)


DATABASE_SCHEMA = [
    HouseholdCard,
    RevisionEntry,
    CardTransaction,
    DisputeMark,
    StatementRevision,
    CardStatement,
    MainModel,
]

TOOL_CLASS = CardBook

