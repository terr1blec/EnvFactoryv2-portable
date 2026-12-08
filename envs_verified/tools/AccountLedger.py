"""AccountLedger: the household treasurer's checking-account ledger for checking ending 2210.

Mirrors PayQueue payment references, records cleared debits and credits, matches lines to
payment references with a visible variance, and owns match status plus statement-period
reconciliation. Holds no card statements, disputes or pending payments.
"""

import math
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo is present on supported runtimes
    from zoneinfo import ZoneInfo

    LOCAL_TZ = ZoneInfo("America/Chicago")
except Exception:  # pragma: no cover
    LOCAL_TZ = timezone(timedelta(hours=-5))

ACCOUNT_ID = "acct_2210"
MATCHABLE_LAST4 = "2210"
VARIANCE_TOLERANCE_CENTS = 0
MAX_ABS_CENTS = 10 ** 11

Direction = Literal["debit", "credit"]
LineType = Literal[
    "ach_debit",
    "ach_credit",
    "check",
    "card_payment",
    "bank_fee",
    "interest",
    "atm_withdrawal",
    "transfer",
    "other",
]
MatchStatus = Literal["unmatched", "matched", "matched_with_variance"]
TxnStatus = Literal["cleared", "reversed", "void"]
Standing = Literal["released", "withdrawn"]
RecStatus = Literal["open", "completed", "reopened"]
ExplanationCode = Literal[
    "bank_fee_not_recorded",
    "interest_not_recorded",
    "outstanding_item",
    "bank_error",
    "local_keying_error",
    "other",
]
ReversalReasonCode = Literal[
    "ach_return_insufficient_funds",
    "ach_return_account_closed",
    "ach_return_unauthorized",
    "bank_reversal",
    "other",
]
EventType = Literal[
    "transaction_recorded",
    "matched",
    "unmatched",
    "details_corrected",
    "reversed",
    "voided",
    "payment_reference_recorded",
    "payment_reference_corrected",
    "payment_reference_withdrawn",
    "reconciliation_opened",
    "reconciliation_corrected",
    "reconciliation_completed",
    "reconciliation_reopened",
]
SubjectType = Literal["ledger_transaction", "payment_reference", "reconciliation"]

CATALOGS: Dict[str, List[str]] = {
    "directions": ["debit", "credit"],
    "line_types": [
        "ach_debit",
        "ach_credit",
        "check",
        "card_payment",
        "bank_fee",
        "interest",
        "atm_withdrawal",
        "transfer",
        "other",
    ],
    "match_statuses": ["unmatched", "matched", "matched_with_variance"],
    "transaction_statuses": ["cleared", "reversed", "void"],
    "payment_reference_standings": ["released", "withdrawn"],
    "reconciliation_statuses": ["open", "completed", "reopened"],
    "explanation_codes": [
        "bank_fee_not_recorded",
        "interest_not_recorded",
        "outstanding_item",
        "bank_error",
        "local_keying_error",
        "other",
    ],
    "reversal_reason_codes": [
        "ach_return_insufficient_funds",
        "ach_return_account_closed",
        "ach_return_unauthorized",
        "bank_reversal",
        "other",
    ],
}


class LedgerError(Exception):
    """A controlled refusal carrying the public error envelope fields."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


class CheckingAccount(BaseModel):
    """The ledger's account of record; balances are derived, never stored."""

    account_id: str = Field(default=ACCOUNT_ID, description="Local identifier of the single checking account of record.")
    account_last4: str = Field(default=MATCHABLE_LAST4, description="Last four digits of the account number.")
    account_type: Literal["checking"] = Field(default="checking", description="Only a checking account appears here.")
    currency: Literal["USD"] = Field(default="USD", description="Every amount on this ledger is USD.")
    timezone: str = Field(default="America/Chicago", description="Zone every local date is interpreted in.")
    status: Literal["open", "closed"] = Field(default="open", description="open at start; no tool closes it.")


class LedgerTransaction(BaseModel):
    """One cleared bank line plus its match, variance and reconciliation state."""

    transaction_id: str = Field(description="Local identifier such as txn_0001.")
    account_id: str = Field(default=ACCOUNT_ID, description="The checking account this line belongs to.")
    bank_reference: str = Field(description="Bank line identifier (OFX FITID), unique per account.")
    posted_date: str = Field(description="Bank posting date, ISO local date YYYY-MM-DD.")
    value_date: Optional[str] = Field(default=None, description="Bank value date, ISO local date.")
    direction: Direction = Field(description="debit or credit; the amount is stored positive.")
    amount_cents: int = Field(ge=1, description="Positive USD amount in cents.")
    description: str = Field(description="Bank narrative or counterparty name.")
    memo: Optional[str] = Field(default=None, description="Optional bank memo.")
    check_number: Optional[str] = Field(default=None, description="Optional check number.")
    line_type: LineType = Field(default="other", description="Local classification of the bank line type.")
    status: TxnStatus = Field(default="cleared", description="cleared, reversed or void.")
    payment_reference: Optional[str] = Field(default=None, description="Matched PayQueue payment reference.")
    peer_amount_cents: Optional[int] = Field(default=None, description="PayQueue amount captured at match time.")
    peer_settlement_date: Optional[str] = Field(default=None, description="PayQueue settlement date captured at match time.")
    variance_amount_cents: Optional[int] = Field(default=None, description="amount minus peer amount, signed.")
    match_status: MatchStatus = Field(default="unmatched", description="unmatched, matched or matched_with_variance.")
    reconciliation_id: Optional[str] = Field(default=None, description="Completed reconciliation that included this line.")
    reversal_of_transaction_id: Optional[str] = Field(default=None, description="Original line this reversal offsets.")
    reversal_reason_code: Optional[ReversalReasonCode] = Field(default=None, description="Catalog reason code on a reversal line.")
    recorded_at: str = Field(description="UTC instant the line was recorded.")


class PaymentReference(BaseModel):
    """The local mirror of a PayQueue released payment."""

    payment_reference: str = Field(description="Opaque PayQueue payment reference.")
    funding_account_last4: str = Field(description="Last four digits of the PayQueue funding account.")
    amount_cents: int = Field(ge=1, description="Peer-stated USD amount in cents.")
    settlement_date: str = Field(description="Peer-stated settlement date, ISO local date.")
    payee_name: str = Field(description="Peer-stated payee name.")
    instruction_reference: Optional[str] = Field(default=None, description="PayQueue instruction reference that produced it.")
    standing: Standing = Field(default="released", description="released (matchable) or withdrawn (terminal).")
    released_at: str = Field(description="UTC instant PayQueue released the payment.")
    matched_transaction_id: Optional[str] = Field(default=None, description="Ledger line this reference is matched to.")
    recorded_at: str = Field(description="UTC instant the mirror was first recorded.")
    last_correction_reason: Optional[str] = Field(default=None, description="Reason of the most recent correction.")


class Reconciliation(BaseModel):
    """One statement-period proof that cleared lines agree with the bank statement."""

    reconciliation_id: str = Field(description="Local identifier such as rec_0001.")
    account_id: str = Field(default=ACCOUNT_ID, description="The checking account being reconciled.")
    statement_period_start: str = Field(description="First ISO local date covered by the statement.")
    statement_period_end: str = Field(description="Last ISO local date covered by the statement.")
    statement_date: Optional[str] = Field(default=None, description="Optional statement date printed on the statement.")
    statement_beginning_balance_cents: int = Field(description="Operator-supplied beginning balance in cents.")
    statement_ending_balance_cents: int = Field(description="Operator-supplied ending balance in cents.")
    status: RecStatus = Field(default="open", description="open, completed or reopened.")
    note: Optional[str] = Field(default=None, description="Optional operator note.")
    last_correction_reason: Optional[str] = Field(default=None, description="Reason of the most recent correction.")
    completed_at: Optional[str] = Field(default=None, description="UTC instant of the most recent completion.")
    reopened_at: Optional[str] = Field(default=None, description="UTC instant of the most recent reopen.")
    reopen_reason: Optional[str] = Field(default=None, description="Reason of the most recent reopen.")


class ReconciliationExplanation(BaseModel):
    """One documented reconciling item for a statement-period difference."""

    explanation_id: str = Field(description="Local identifier such as exp_0001.")
    reconciliation_id: str = Field(description="The reconciliation this explanation belongs to.")
    code: ExplanationCode = Field(description="Closed catalog code of the reconciling item.")
    amount_cents: int = Field(default=0, description="Signed USD contribution to the difference, in cents.")
    payment_reference: Optional[str] = Field(default=None, description="Released reference covered by an outstanding_item.")
    note: str = Field(description="Required operator explanation.")
    active: bool = Field(default=True, description="True while counted in explained_total.")
    void_reason: Optional[str] = Field(default=None, description="Reason the explanation was deactivated.")
    recorded_at: str = Field(description="UTC instant the explanation was recorded.")


class LedgerEvent(BaseModel):
    """Append-only audit trail entry."""

    event_id: str = Field(description="Local identifier such as evt_0001.")
    subject_type: SubjectType = Field(description="ledger_transaction, payment_reference or reconciliation.")
    subject_id: str = Field(description="Identifier of the subject the event belongs to.")
    event_type: EventType = Field(description="What happened.")
    occurred_at: str = Field(description="UTC instant of the event, taken from the environment clock.")
    detail: Dict[str, Union[str, int, float, bool, None]] = Field(default_factory=dict, description="Prior and new values.")


class MainModel(BaseModel):
    """Complete AccountLedger state."""

    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Environment clock, ISO 8601 instant.")
    account: CheckingAccount = Field(default_factory=CheckingAccount, description="The single checking account of record.")
    transactions: Dict[str, LedgerTransaction] = Field(default_factory=dict, description="Cleared bank lines keyed by transaction_id.")
    payment_references: Dict[str, PaymentReference] = Field(default_factory=dict, description="Mirrored PayQueue releases keyed by payment_reference.")
    reconciliations: Dict[str, Reconciliation] = Field(default_factory=dict, description="Statement reconciliations keyed by reconciliation_id.")
    explanations: Dict[str, ReconciliationExplanation] = Field(default_factory=dict, description="Reconciling items keyed by explanation_id.")
    events: Dict[str, LedgerEvent] = Field(default_factory=dict, description="Append-only audit trail keyed by event_id.")
    transaction_seq: int = Field(default=0, ge=0, description="Last issued transaction id number.")
    reconciliation_seq: int = Field(default=0, ge=0, description="Last issued reconciliation id number.")
    explanation_seq: int = Field(default=0, ge=0, description="Last issued explanation id number.")
    event_seq: int = Field(default=0, ge=0, description="Last issued event id number.")


DATABASE_SCHEMA = [
    CheckingAccount,
    LedgerTransaction,
    PaymentReference,
    Reconciliation,
    ReconciliationExplanation,
    LedgerEvent,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/account",
        "/transactions",
        "/payment_references",
        "/reconciliations",
        "/explanations",
    ],
    "advance": ["/transactions"],
    "protected": [
        "/current_time",
        "/events",
        "/transaction_seq",
        "/reconciliation_seq",
        "/explanation_seq",
        "/event_seq",
    ],
    "collections": {
        "/transactions": {"key": "transaction_id"},
        "/payment_references": {"key": "payment_reference"},
        "/reconciliations": {"key": "reconciliation_id"},
        "/explanations": {"key": "explanation_id"},
    },
}


# ---------------------------------------------------------------------------
# module-level helpers
# ---------------------------------------------------------------------------


def _catalogs() -> Dict[str, List[str]]:
    return {name: list(values) for name, values in CATALOGS.items()}


def _cents_to_money(cents: Optional[int]) -> Optional[float]:
    if cents is None:
        return None
    return float(Decimal(cents) / Decimal(100))


def _parse_money_cents(value, field: str, *, positive: bool = False) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise LedgerError("invalid_amount", f"{field} must be a number in USD with at most 2 decimals.", field)
    if isinstance(value, float) and not math.isfinite(value):
        raise LedgerError("invalid_amount", f"{field} must be a finite number in USD.", field)
    try:
        dec = Decimal(str(value))
        cents = int((dec * Decimal(100)).to_integral_value(rounding=ROUND_HALF_UP))
        if dec != (Decimal(cents) / Decimal(100)):
            raise InvalidOperation
    except (InvalidOperation, ValueError):
        raise LedgerError("invalid_amount", f"{field} must be a USD amount with at most 2 decimal places.", field)
    if abs(cents) > MAX_ABS_CENTS:
        raise LedgerError("invalid_amount", f"{field} is outside the supported USD range.", field)
    if positive and cents <= 0:
        raise LedgerError("invalid_amount", f"{field} must be greater than 0.00 USD.", field)
    return cents


def _parse_instant(value, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise LedgerError("invalid_timestamp", f"{field} must be an ISO 8601 timestamp.", field)
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise LedgerError(
            "invalid_timestamp",
            f"{field} must be an ISO 8601 timestamp such as 2026-07-20T14:00:00Z.",
            field,
        )
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _instant_z(value: str, field: str = "timestamp") -> str:
    return _parse_instant(value, field).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_local_date(value, field: str) -> date:
    if not isinstance(value, str):
        raise LedgerError("invalid_date", f"{field} must be an ISO local date YYYY-MM-DD.", field)
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise LedgerError("invalid_date", f"{field} must be an ISO local date YYYY-MM-DD, got {value!r}.", field)
    if parsed.isoformat() != value:
        raise LedgerError(
            "invalid_date",
            f"{field} must be a zero-padded ISO local date YYYY-MM-DD, got {value!r}.",
            field,
        )
    return parsed


def _require_text(value, field: str, code: str = "invalid_request") -> str:
    if not isinstance(value, str):
        raise LedgerError(code, f"{field} must be a string.", field)
    if not value.strip():
        raise LedgerError(code, f"{field} must not be blank.", field)
    return value


def _alloc_id(cfg: MainModel, prefix: str, attr: str, taken) -> str:
    seq = int(getattr(cfg, attr)) + 1
    while f"{prefix}{seq:04d}" in taken:
        seq += 1
    setattr(cfg, attr, seq)
    return f"{prefix}{seq:04d}"


def _add_event(
    cfg: MainModel,
    now_iso: str,
    subject_type: str,
    subject_id: str,
    event_type: str,
    detail: Dict[str, Union[str, int, float, bool, None]],
) -> None:
    eid = _alloc_id(cfg, "evt_", "event_seq", cfg.events.keys())
    cfg.events[eid] = LedgerEvent(
        event_id=eid,
        subject_type=subject_type,
        subject_id=subject_id,
        event_type=event_type,
        occurred_at=now_iso,
        detail=detail,
    )


def _cleared_balance_cents(cfg: MainModel) -> int:
    total = 0
    for txn in cfg.transactions.values():
        if txn.status != "cleared":
            continue
        total += txn.amount_cents if txn.direction == "credit" else -txn.amount_cents
    return total


def _unmatched_line_count(cfg: MainModel) -> int:
    return sum(
        1
        for txn in cfg.transactions.values()
        if txn.status == "cleared" and txn.match_status == "unmatched"
    )


def _period_lines(cfg: MainModel, rec: Reconciliation) -> List[LedgerTransaction]:
    rows = [
        txn
        for txn in cfg.transactions.values()
        if txn.status == "cleared"
        and rec.statement_period_start <= txn.posted_date <= rec.statement_period_end
    ]
    return sorted(rows, key=lambda txn: (txn.posted_date, txn.transaction_id))


def _outstanding_refs(cfg: MainModel, rec: Reconciliation) -> List[PaymentReference]:
    out: List[PaymentReference] = []
    for ref in cfg.payment_references.values():
        if ref.standing != "released":
            continue
        if not (rec.statement_period_start <= ref.settlement_date <= rec.statement_period_end):
            continue
        if ref.matched_transaction_id:
            matched = cfg.transactions.get(ref.matched_transaction_id)
            if matched is not None and matched.status == "cleared":
                continue
        out.append(ref)
    return sorted(out, key=lambda ref: (ref.settlement_date, ref.payment_reference))


def _active_explanations(cfg: MainModel, reconciliation_id: str) -> List[ReconciliationExplanation]:
    rows = [
        exp
        for exp in cfg.explanations.values()
        if exp.reconciliation_id == reconciliation_id and exp.active
    ]
    return sorted(rows, key=lambda exp: exp.explanation_id)


def _rec_figures(cfg: MainModel, rec: Reconciliation) -> Dict[str, int]:
    lines = _period_lines(cfg, rec)
    debits = sum(txn.amount_cents for txn in lines if txn.direction == "debit")
    credits = sum(txn.amount_cents for txn in lines if txn.direction == "credit")
    computed = rec.statement_beginning_balance_cents + credits - debits
    difference = rec.statement_ending_balance_cents - computed
    explained = sum(exp.amount_cents for exp in _active_explanations(cfg, rec.reconciliation_id))
    return {
        "debits": debits,
        "credits": credits,
        "computed": computed,
        "difference": difference,
        "explained": explained,
        "included": len(lines),
        "outstanding": len(_outstanding_refs(cfg, rec)),
    }


def _txn_out(txn: LedgerTransaction) -> dict:
    return {
        "transaction_id": txn.transaction_id,
        "account_id": txn.account_id,
        "bank_reference": txn.bank_reference,
        "posted_date": txn.posted_date,
        "value_date": txn.value_date,
        "direction": txn.direction,
        "amount": _cents_to_money(txn.amount_cents),
        "description": txn.description,
        "memo": txn.memo,
        "check_number": txn.check_number,
        "line_type": txn.line_type,
        "status": txn.status,
        "payment_reference": txn.payment_reference,
        "peer_amount": _cents_to_money(txn.peer_amount_cents),
        "peer_settlement_date": txn.peer_settlement_date,
        "variance_amount": _cents_to_money(txn.variance_amount_cents),
        "match_status": txn.match_status,
        "reconciliation_id": txn.reconciliation_id,
        "reversal_of_transaction_id": txn.reversal_of_transaction_id,
        "reversal_reason_code": txn.reversal_reason_code,
        "recorded_at": txn.recorded_at,
    }


def _ref_out(ref: PaymentReference) -> dict:
    return {
        "payment_reference": ref.payment_reference,
        "funding_account_last4": ref.funding_account_last4,
        "amount": _cents_to_money(ref.amount_cents),
        "settlement_date": ref.settlement_date,
        "payee_name": ref.payee_name,
        "instruction_reference": ref.instruction_reference,
        "standing": ref.standing,
        "released_at": ref.released_at,
        "matched_transaction_id": ref.matched_transaction_id,
        "recorded_at": ref.recorded_at,
        "last_correction_reason": ref.last_correction_reason,
    }


def _rec_out(cfg: MainModel, rec: Reconciliation) -> dict:
    fig = _rec_figures(cfg, rec)
    return {
        "reconciliation_id": rec.reconciliation_id,
        "account_id": rec.account_id,
        "statement_period_start": rec.statement_period_start,
        "statement_period_end": rec.statement_period_end,
        "statement_date": rec.statement_date,
        "statement_beginning_balance": _cents_to_money(rec.statement_beginning_balance_cents),
        "statement_ending_balance": _cents_to_money(rec.statement_ending_balance_cents),
        "status": rec.status,
        "note": rec.note,
        "last_correction_reason": rec.last_correction_reason,
        "cleared_debits_total": _cents_to_money(fig["debits"]),
        "cleared_credits_total": _cents_to_money(fig["credits"]),
        "computed_ending_balance": _cents_to_money(fig["computed"]),
        "difference": _cents_to_money(fig["difference"]),
        "explained_total": _cents_to_money(fig["explained"]),
        "included_transaction_count": fig["included"],
        "unmatched_payment_reference_count": fig["outstanding"],
        "difference_explained": fig["explained"] == fig["difference"],
        "completed_at": rec.completed_at,
        "reopened_at": rec.reopened_at,
        "reopen_reason": rec.reopen_reason,
    }


def _expl_out(exp: ReconciliationExplanation) -> dict:
    return {
        "explanation_id": exp.explanation_id,
        "reconciliation_id": exp.reconciliation_id,
        "code": exp.code,
        "amount": _cents_to_money(exp.amount_cents),
        "payment_reference": exp.payment_reference,
        "note": exp.note,
        "active": exp.active,
        "void_reason": exp.void_reason,
        "recorded_at": exp.recorded_at,
    }


def _require_txn(cfg: MainModel, transaction_id) -> LedgerTransaction:
    tid = _require_text(transaction_id, "transaction_id", code="transaction_not_found")
    txn = cfg.transactions.get(tid)
    if txn is None:
        raise LedgerError(
            "transaction_not_found",
            f"No ledger transaction has transaction_id {tid!r}.",
            "transaction_id",
        )
    return txn


def _require_ref(cfg: MainModel, payment_reference) -> PaymentReference:
    pid = _require_text(payment_reference, "payment_reference", code="payment_reference_not_found")
    ref = cfg.payment_references.get(pid)
    if ref is None:
        raise LedgerError(
            "payment_reference_not_found",
            f"No mirrored payment reference {pid!r}; record it with record_payment_reference first.",
            "payment_reference",
        )
    return ref


def _require_rec(cfg: MainModel, reconciliation_id) -> Reconciliation:
    rid = _require_text(reconciliation_id, "reconciliation_id", code="reconciliation_not_found")
    rec = cfg.reconciliations.get(rid)
    if rec is None:
        raise LedgerError(
            "reconciliation_not_found",
            f"No reconciliation has reconciliation_id {rid!r}.",
            "reconciliation_id",
        )
    return rec


def _completed_rec_covering(cfg: MainModel, posted_date: str) -> Optional[Reconciliation]:
    for rec in cfg.reconciliations.values():
        if rec.status != "completed":
            continue
        if rec.statement_period_start <= posted_date <= rec.statement_period_end:
            return rec
    return None


def _check_iso_date(value) -> bool:
    if not isinstance(value, str):
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring; raises ValueError with the offending record."""
    account = after.get("account") or {}
    account_id = account.get("account_id")
    if account.get("account_last4") != MATCHABLE_LAST4:
        raise ValueError(f"account: account_last4 must be {MATCHABLE_LAST4!r}, got {account.get('account_last4')!r}.")
    txns = after.get("transactions") or {}
    refs = after.get("payment_references") or {}
    recs = after.get("reconciliations") or {}
    exps = after.get("explanations") or {}

    for tid, txn in txns.items():
        if txn.get("account_id") != account_id:
            raise ValueError(
                f"transaction {tid}: account_id must be {account_id!r}, got {txn.get('account_id')!r}."
            )
        if not _check_iso_date(txn.get("posted_date")):
            raise ValueError(
                f"transaction {tid}: posted_date must be a zero-padded ISO local date YYYY-MM-DD, got {txn.get('posted_date')!r}."
            )
        if txn.get("value_date") is not None and not _check_iso_date(txn.get("value_date")):
            raise ValueError(
                f"transaction {tid}: value_date must be a zero-padded ISO local date YYYY-MM-DD, got {txn.get('value_date')!r}."
            )
        if not isinstance(txn.get("amount_cents"), int) or int(txn.get("amount_cents") or 0) <= 0:
            raise ValueError(f"transaction {tid}: amount_cents must be a positive integer number of cents.")
        pref = txn.get("payment_reference")
        if pref is not None:
            mirror = refs.get(pref)
            if mirror is None:
                raise ValueError(
                    f"transaction {tid}: payment_reference {pref!r} has no mirrored payment reference; record the mirror first."
                )
            if mirror.get("matched_transaction_id") != tid:
                raise ValueError(
                    f"transaction {tid}: mirrored payment reference {pref!r} must carry matched_transaction_id {tid!r}, got {mirror.get('matched_transaction_id')!r}."
                )
        rid = txn.get("reconciliation_id")
        if rid is not None:
            rec = recs.get(rid)
            if rec is None:
                raise ValueError(f"transaction {tid}: reconciliation_id {rid!r} does not exist.")
            if rec.get("status") != "completed":
                raise ValueError(
                    f"transaction {tid}: reconciliation {rid!r} has status {rec.get('status')!r}; only a completed reconciliation may stamp a line."
                )
            if not (rec.get("statement_period_start") <= txn.get("posted_date") <= rec.get("statement_period_end")):
                raise ValueError(
                    f"transaction {tid}: posted_date {txn.get('posted_date')} is outside reconciliation {rid!r} period "
                    f"{rec.get('statement_period_start')}..{rec.get('statement_period_end')}."
                )

    for pid, ref in refs.items():
        if ref.get("payment_reference") != pid:
            raise ValueError(f"payment reference row {pid!r}: payment_reference field must equal its key {pid!r}.")
        if not _check_iso_date(ref.get("settlement_date")):
            raise ValueError(
                f"payment reference {pid}: settlement_date must be a zero-padded ISO local date YYYY-MM-DD, got {ref.get('settlement_date')!r}."
            )
        if not isinstance(ref.get("amount_cents"), int) or int(ref.get("amount_cents") or 0) <= 0:
            raise ValueError(f"payment reference {pid}: amount_cents must be a positive integer number of cents.")
        matched = ref.get("matched_transaction_id")
        if matched is not None:
            if ref.get("standing") == "withdrawn":
                raise ValueError(
                    f"payment reference {pid}: standing withdrawn cannot stay matched to {matched!r}; unmatch the line first."
                )
            txn = txns.get(matched)
            if txn is None:
                raise ValueError(f"payment reference {pid}: matched_transaction_id {matched!r} does not exist.")
            if txn.get("payment_reference") != pid:
                raise ValueError(
                    f"payment reference {pid}: transaction {matched!r} must carry payment_reference {pid!r}, got {txn.get('payment_reference')!r}."
                )

    for rid, rec in recs.items():
        if rec.get("account_id") != account_id:
            raise ValueError(f"reconciliation {rid}: account_id must be {account_id!r}, got {rec.get('account_id')!r}.")
        if not _check_iso_date(rec.get("statement_period_start")) or not _check_iso_date(rec.get("statement_period_end")):
            raise ValueError(f"reconciliation {rid}: statement period dates must be zero-padded ISO local dates YYYY-MM-DD.")
        if rec.get("statement_period_end") < rec.get("statement_period_start"):
            raise ValueError(
                f"reconciliation {rid}: statement_period_end {rec.get('statement_period_end')} is before statement_period_start {rec.get('statement_period_start')}."
            )
        if not isinstance(rec.get("statement_beginning_balance_cents"), int) or not isinstance(rec.get("statement_ending_balance_cents"), int):
            raise ValueError(f"reconciliation {rid}: statement balances must be integer numbers of cents.")

    for eid, exp in exps.items():
        if exp.get("reconciliation_id") not in recs:
            raise ValueError(
                f"explanation {eid}: reconciliation_id {exp.get('reconciliation_id')!r} does not exist."
            )
        if not isinstance(exp.get("amount_cents"), int):
            raise ValueError(f"explanation {eid}: amount_cents must be an integer number of cents.")


class AccountLedger:
    """The household treasurer's checking-account ledger for checking ending 2210."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------
    # internal helpers
    # ------------------------------------------------------------------

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _now_iso(self) -> str:
        return _instant_z(self.config.current_time, "current_time")

    def _today(self) -> date:
        return self._now().astimezone(LOCAL_TZ).date()

    def _draft(self) -> MainModel:
        return self.config.model_copy(deep=True)

    def _check_not_future(self, parsed: date, field: str, code: str = "date_in_future") -> None:
        if parsed > self._today():
            raise LedgerError(
                code,
                f"{field} {parsed.isoformat()} is later than the current local date {self._today().isoformat()}.",
                field,
            )

    def _check_not_after_now(self, value, field: str) -> str:
        parsed = _parse_instant(value, field)
        if parsed > self._now():
            raise LedgerError(
                "timestamp_in_future",
                f"{field} must not be later than the current instant {self._now_iso()}.",
                field,
            )
        return _instant_z(value, field)

    # ------------------------------------------------------------------
    # discovery and readback
    # ------------------------------------------------------------------

    @tool
    def get_ledger_summary(self) -> dict:
        """Returns the single checking account of record with derived balances, the reconciliation history, and the closed catalogs.

        The first call the treasurer makes: it names the only account (acct_2210), shows the
        derived cleared balance and unmatched line count, the latest completed reconciliation,
        and every catalog value the write tools validate against.

        Returns:
            dict with account (account_id, account_last4, cleared_balance, unmatched_line_count,
            last_completed_reconciliation_id, last_statement_ending_balance), variance_tolerance,
            catalogs, and reconciliations newest-first (id, status, period, balances, difference).
        """
        try:
            cfg = self.config
            completed = [r for r in cfg.reconciliations.values() if r.status == "completed"]
            latest = None
            if completed:
                latest = sorted(
                    completed,
                    key=lambda r: (r.statement_period_end, r.reconciliation_id),
                )[-1]
            account = {
                "account_id": cfg.account.account_id,
                "account_last4": cfg.account.account_last4,
                "account_type": cfg.account.account_type,
                "currency": cfg.account.currency,
                "timezone": cfg.account.timezone,
                "status": cfg.account.status,
                "cleared_balance": _cents_to_money(_cleared_balance_cents(cfg)),
                "unmatched_line_count": _unmatched_line_count(cfg),
                "last_completed_reconciliation_id": latest.reconciliation_id if latest else None,
                "last_statement_ending_balance": (
                    _cents_to_money(latest.statement_ending_balance_cents) if latest else None
                ),
            }
            history = []
            for rec in sorted(
                cfg.reconciliations.values(),
                key=lambda r: (r.statement_period_end, r.reconciliation_id),
                reverse=True,
            ):
                fig = _rec_figures(cfg, rec)
                history.append(
                    {
                        "reconciliation_id": rec.reconciliation_id,
                        "status": rec.status,
                        "statement_period_start": rec.statement_period_start,
                        "statement_period_end": rec.statement_period_end,
                        "statement_beginning_balance": _cents_to_money(rec.statement_beginning_balance_cents),
                        "statement_ending_balance": _cents_to_money(rec.statement_ending_balance_cents),
                        "difference": _cents_to_money(fig["difference"]),
                        "completed_at": rec.completed_at,
                    }
                )
            return {
                "account": account,
                "variance_tolerance": _cents_to_money(VARIANCE_TOLERANCE_CENTS),
                "catalogs": _catalogs(),
                "reconciliations": history,
            }
        except LedgerError as exc:
            return exc.envelope()

    @tool
    def list_transactions(
        self,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
        direction: Optional[Literal["debit", "credit"]] = None,
        match_status: Optional[Literal["unmatched", "matched", "matched_with_variance"]] = None,
        status: Optional[Literal["cleared", "reversed", "void"]] = None,
        reconciliation_id: Optional[str] = None,
        payment_reference: Optional[str] = None,
        min_amount: Optional[float] = None,
        max_amount: Optional[float] = None,
        page: int = 1,
        page_size: int = 25,
    ) -> dict:
        """Searches cleared checking lines by posted-date window, direction, match status, status, reconciliation or payment reference.

        Args:
            from_date: Earliest posted_date to include, ISO local date YYYY-MM-DD.
            to_date: Latest posted_date to include, ISO local date YYYY-MM-DD, inclusive.
            direction: "debit" or "credit".
            match_status: "unmatched", "matched" or "matched_with_variance".
            status: "cleared", "reversed" or "void".
            reconciliation_id: Only lines stamped by this completed reconciliation.
            payment_reference: Only the line matched to this PayQueue payment reference.
            min_amount: Minimum positive amount in USD.
            max_amount: Maximum positive amount in USD.
            page: 1-based page number; default 1.
            page_size: Rows per page, 1-100; default 25.

        Returns:
            dict with transactions ordered by posted_date then transaction_id (each row carries
            amount, match_status, peer_amount, peer_settlement_date, variance_amount,
            reconciliation_id), plus page, page_size, total and total_pages.
        """
        try:
            if isinstance(page, bool) or not isinstance(page, int) or page < 1:
                raise LedgerError("invalid_filter", "page must be an integer of at least 1.", "page")
            if isinstance(page_size, bool) or not isinstance(page_size, int) or not 1 <= page_size <= 100:
                raise LedgerError("invalid_filter", "page_size must be between 1 and 100.", "page_size")
            lo = hi = None
            if from_date is not None:
                lo = _parse_local_date(from_date, "from_date").isoformat()
            if to_date is not None:
                hi = _parse_local_date(to_date, "to_date").isoformat()
            if lo and hi and lo > hi:
                raise LedgerError("invalid_filter", "from_date must not be after to_date.", "from_date")
            if direction is not None and direction not in CATALOGS["directions"]:
                raise LedgerError("invalid_filter", "direction must be debit or credit.", "direction")
            if match_status is not None and match_status not in CATALOGS["match_statuses"]:
                raise LedgerError(
                    "invalid_filter",
                    "match_status must be unmatched, matched or matched_with_variance.",
                    "match_status",
                )
            if status is not None and status not in CATALOGS["transaction_statuses"]:
                raise LedgerError("invalid_filter", "status must be cleared, reversed or void.", "status")
            min_cents = max_cents = None
            if min_amount is not None:
                min_cents = _parse_money_cents(min_amount, "min_amount")
            if max_amount is not None:
                max_cents = _parse_money_cents(max_amount, "max_amount")
            if min_cents is not None and max_cents is not None and min_cents > max_cents:
                raise LedgerError("invalid_filter", "min_amount must not exceed max_amount.", "min_amount")

            rows = []
            for txn in self.config.transactions.values():
                if lo is not None and txn.posted_date < lo:
                    continue
                if hi is not None and txn.posted_date > hi:
                    continue
                if direction is not None and txn.direction != direction:
                    continue
                if match_status is not None and txn.match_status != match_status:
                    continue
                if status is not None and txn.status != status:
                    continue
                if reconciliation_id is not None and txn.reconciliation_id != reconciliation_id:
                    continue
                if payment_reference is not None and txn.payment_reference != payment_reference:
                    continue
                if min_cents is not None and txn.amount_cents < min_cents:
                    continue
                if max_cents is not None and txn.amount_cents > max_cents:
                    continue
                rows.append(txn)
            rows.sort(key=lambda t: (t.posted_date, t.transaction_id))
            total = len(rows)
            total_pages = max(1, (total + page_size - 1) // page_size)
            start = (page - 1) * page_size
            return {
                "transactions": [_txn_out(t) for t in rows[start:start + page_size]],
                "page": page,
                "page_size": page_size,
                "total": total,
                "total_pages": total_pages,
            }
        except LedgerError as exc:
            return exc.envelope()

    @tool
    def get_transaction(self, transaction_id: str) -> dict:
        """Reads one ledger line with its match, variance and reconciliation facts plus its append-only event history.

        Args:
            transaction_id: Local identifier from record_transaction, record_reversal or list_transactions.

        Returns:
            dict with transaction (amount, direction, status, match_status, payment_reference,
            peer_amount, peer_settlement_date, variance_amount, reconciliation_id, reversal fields)
            and events ascending by occurred_at with event_id, event_type, occurred_at and detail.
        """
        try:
            txn = _require_txn(self.config, transaction_id)
            events = [
                {
                    "event_id": ev.event_id,
                    "event_type": ev.event_type,
                    "occurred_at": ev.occurred_at,
                    "detail": dict(ev.detail),
                }
                for ev in self.config.events.values()
                if ev.subject_type == "ledger_transaction" and ev.subject_id == txn.transaction_id
            ]
            events.sort(key=lambda e: (e["occurred_at"], e["event_id"]))
            return {"transaction": _txn_out(txn), "events": events}
        except LedgerError as exc:
            return exc.envelope()

    @tool
    def record_transaction(
        self,
        bank_reference: str,
        posted_date: str,
        direction: Literal["debit", "credit"],
        amount: float,
        description: str,
        line_type: Literal[
            "ach_debit",
            "ach_credit",
            "check",
            "card_payment",
            "bank_fee",
            "interest",
            "atm_withdrawal",
            "transfer",
            "other",
        ],
        account_id: str = ACCOUNT_ID,
        value_date: Optional[str] = None,
        memo: Optional[str] = None,
        check_number: Optional[str] = None,
    ) -> dict:
        """Records one cleared line transcribed from the checking 2210 statement so it can be matched and reconciled.

        The line is inserted as cleared and unmatched. bank_reference must be unique per account;
        a repeat is refused naming the existing transaction_id and nothing is inserted.

        Args:
            bank_reference: The bank's unique line identifier (OFX FITID / camt.053 AcctSvcrRef).
            posted_date: Bank posting date, ISO local date YYYY-MM-DD, not after today.
            direction: "debit" or "credit"; the amount itself stays positive.
            amount: Positive USD amount with at most 2 decimals.
            description: Bank narrative or counterparty name (OFX NAME).
            line_type: ach_debit, ach_credit, check, card_payment, bank_fee, interest,
                atm_withdrawal, transfer or other.
            account_id: Ledger account id; only acct_2210 is accepted.
            value_date: Optional bank value date, ISO local date YYYY-MM-DD, not after today.
            memo: Optional bank memo text.
            check_number: Optional check number for check lines.

        Returns:
            dict with transaction: the recorded line (transaction_id, amount, direction, status,
            match_status unmatched, reconciliation_id null). Use transaction_id to match or correct it.
        """
        try:
            bank_ref = _require_text(bank_reference, "bank_reference")
            if account_id != ACCOUNT_ID:
                raise LedgerError(
                    "unknown_account",
                    f"account_id {account_id!r} is not on this ledger; the only account is {ACCOUNT_ID!r}.",
                    "account_id",
                )
            if direction not in CATALOGS["directions"]:
                raise LedgerError("invalid_direction", "direction must be debit or credit.", "direction")
            if line_type not in CATALOGS["line_types"]:
                raise LedgerError("invalid_line_type", f"line_type {line_type!r} is not a catalog line type.", "line_type")
            desc = _require_text(description, "description")
            cents = _parse_money_cents(amount, "amount", positive=True)
            posted = _parse_local_date(posted_date, "posted_date")
            self._check_not_future(posted, "posted_date")
            value = None
            if value_date is not None:
                value = _parse_local_date(value_date, "value_date")
                self._check_not_future(value, "value_date")
            for existing in self.config.transactions.values():
                if existing.bank_reference == bank_ref:
                    raise LedgerError(
                        "duplicate_bank_reference",
                        f"bank_reference {bank_ref!r} already exists on {existing.account_id} as "
                        f"transaction_id {existing.transaction_id}; no line was inserted.",
                        "bank_reference",
                    )
            covering = _completed_rec_covering(self.config, posted.isoformat())
            if covering is not None:
                raise LedgerError(
                    "date_in_completed_reconciliation",
                    f"posted_date {posted.isoformat()} falls inside completed reconciliation "
                    f"{covering.reconciliation_id} ({covering.statement_period_start} to "
                    f"{covering.statement_period_end}); reopen that reconciliation before recording the line.",
                    "posted_date",
                )
            draft = self._draft()
            now_iso = self._now_iso()
            tid = _alloc_id(draft, "txn_", "transaction_seq", draft.transactions.keys())
            draft.transactions[tid] = LedgerTransaction(
                transaction_id=tid,
                account_id=ACCOUNT_ID,
                bank_reference=bank_ref,
                posted_date=posted.isoformat(),
                value_date=value.isoformat() if value else None,
                direction=direction,
                amount_cents=cents,
                description=desc,
                memo=memo if memo is None else str(memo),
                check_number=check_number if check_number is None else str(check_number),
                line_type=line_type,
                status="cleared",
                match_status="unmatched",
                recorded_at=now_iso,
            )
            _add_event(
                draft,
                now_iso,
                "ledger_transaction",
                tid,
                "transaction_recorded",
                {"bank_reference": bank_ref, "amount": _cents_to_money(cents), "direction": direction},
            )
            MainModel(**draft.model_dump())
            self.config = draft
            return {"transaction": _txn_out(self.config.transactions[tid])}
        except LedgerError as exc:
            return exc.envelope()

    # ------------------------------------------------------------------
    # mirrored PayQueue payment references
    # ------------------------------------------------------------------

    @tool
    def record_payment_reference(
        self,
        payment_reference: str,
        amount: float,
        settlement_date: str,
        funding_account_last4: str,
        payee_name: str,
        instruction_reference: Optional[str] = None,
        released_at: Optional[str] = None,
    ) -> dict:
        """Mirrors the payment reference PayQueue returned on release so a cleared checking debit can be matched to it.

        The peer settlement_date is stored exactly as released, including a release that settles
        after the ledger's current local date (a same-day release may settle T+1); only bank-supplied
        dates such as a cleared line's posted_date are refused when they are in the future.
        Re-recording the same payment_reference with identical amount, settlement_date,
        funding_account_last4, payee_name and instruction_reference is an exact repeat: it writes
        nothing and returns the existing mirror. Any differing fact is refused. A mirror whose
        standing is withdrawn is terminal and cannot be re-released.

        Args:
            payment_reference: Opaque PayQueue payment reference, e.g. pq_pay_8841.
            amount: Peer-stated USD payment amount, positive, at most 2 decimals.
            settlement_date: Peer-stated settlement date, ISO local date YYYY-MM-DD; stored as released
                even when it is later than the current local date.
            funding_account_last4: Last four digits of the funding account PayQueue used; 2210 is the
                only matchable value, other values are stored but never matchable.
            payee_name: Peer-stated payee name, e.g. NORTHLINE ELECTRIC.
            instruction_reference: Optional PayQueue instruction reference that produced the payment.
            released_at: Optional UTC release instant ISO 8601; defaults to the ledger clock and may
                not be later than it.

        Returns:
            dict with the mirror: payment_reference, amount, settlement_date, payee_name, standing,
            released_at, matched_transaction_id, recorded_at and last_correction_reason.
        """
        try:
            pid = _require_text(payment_reference, "payment_reference")
            cents = _parse_money_cents(amount, "amount", positive=True)
            # The settlement date is peer-owned (PayQueue's release notice): a same-day release may
            # settle T+1, so it is mirrored as given rather than held to the bank-date not-future guard.
            settled = _parse_local_date(settlement_date, "settlement_date").isoformat()
            last4 = _require_text(funding_account_last4, "funding_account_last4")
            payee = _require_text(payee_name, "payee_name")
            instr = None
            if instruction_reference is not None:
                instr = _require_text(instruction_reference, "instruction_reference")
            if released_at is None:
                released_iso = self._now_iso()
            else:
                released_iso = self._check_not_after_now(released_at, "released_at")

            existing = self.config.payment_references.get(pid)
            if existing is not None:
                same = (
                    existing.amount_cents == cents
                    and existing.settlement_date == settled
                    and existing.funding_account_last4 == last4
                    and existing.payee_name == payee
                    and existing.instruction_reference == instr
                )
                if existing.standing == "withdrawn":
                    raise LedgerError(
                        "payment_reference_withdrawn",
                        f"{pid} is mirrored with standing withdrawn; a withdrawn reference is terminal and cannot be re-released.",
                        "payment_reference",
                    )
                if same:
                    return _ref_out(existing)
                raise LedgerError(
                    "conflicting_payment_reference",
                    f"{pid} is already mirrored with amount {_cents_to_money(existing.amount_cents):.2f} and "
                    f"settlement_date {existing.settlement_date}; the supplied facts differ. Use "
                    f"correct_payment_reference while the reference is unmatched.",
                    "amount",
                )

            draft = self._draft()
            now_iso = self._now_iso()
            draft.payment_references[pid] = PaymentReference(
                payment_reference=pid,
                funding_account_last4=last4,
                amount_cents=cents,
                settlement_date=settled,
                payee_name=payee,
                instruction_reference=instr,
                standing="released",
                released_at=released_iso,
                recorded_at=now_iso,
            )
            _add_event(
                draft,
                now_iso,
                "payment_reference",
                pid,
                "payment_reference_recorded",
                {"amount": _cents_to_money(cents), "settlement_date": settled, "funding_account_last4": last4},
            )
            MainModel(**draft.model_dump())
            self.config = draft
            return _ref_out(self.config.payment_references[pid])
        except LedgerError as exc:
            return exc.envelope()

    @tool
    def list_payment_references(
        self,
        standing: Optional[Literal["released", "withdrawn"]] = None,
        matched: Optional[bool] = None,
        from_settlement_date: Optional[str] = None,
        to_settlement_date: Optional[str] = None,
        funding_account_last4: Optional[str] = None,
        payment_reference: Optional[str] = None,
        page: int = 1,
        page_size: int = 25,
    ) -> dict:
        """Searches mirrored PayQueue releases to find which ones still await a bank line and which are already matched.

        Args:
            standing: "released" or "withdrawn".
            matched: true only references already matched to a ledger line; false only those still awaiting one.
            from_settlement_date: Earliest settlement_date to include, ISO local date YYYY-MM-DD.
            to_settlement_date: Latest settlement_date to include, ISO local date YYYY-MM-DD, inclusive.
            funding_account_last4: Filter by the funding account last four digits.
            payment_reference: Return only this payment reference's mirror.
            page: 1-based page number; default 1.
            page_size: Rows per page, 1-100; default 25.

        Returns:
            dict with payment_references ordered by settlement_date then payment_reference (each row
            carries amount, payee_name, standing, matched_transaction_id), plus page, page_size,
            total and total_pages.
        """
        try:
            if isinstance(page, bool) or not isinstance(page, int) or page < 1:
                raise LedgerError("invalid_filter", "page must be an integer of at least 1.", "page")
            if isinstance(page_size, bool) or not isinstance(page_size, int) or not 1 <= page_size <= 100:
                raise LedgerError("invalid_filter", "page_size must be between 1 and 100.", "page_size")
            if standing is not None and standing not in CATALOGS["payment_reference_standings"]:
                raise LedgerError("invalid_filter", "standing must be released or withdrawn.", "standing")
            if matched is not None and not isinstance(matched, bool):
                raise LedgerError("invalid_filter", "matched must be true or false.", "matched")
            lo = hi = None
            if from_settlement_date is not None:
                lo = _parse_local_date(from_settlement_date, "from_settlement_date").isoformat()
            if to_settlement_date is not None:
                hi = _parse_local_date(to_settlement_date, "to_settlement_date").isoformat()
            if lo and hi and lo > hi:
                raise LedgerError(
                    "invalid_filter",
                    "from_settlement_date must not be after to_settlement_date.",
                    "from_settlement_date",
                )
            rows = []
            for ref in self.config.payment_references.values():
                if standing is not None and ref.standing != standing:
                    continue
                if matched is True and not ref.matched_transaction_id:
                    continue
                if matched is False and ref.matched_transaction_id:
                    continue
                if lo is not None and ref.settlement_date < lo:
                    continue
                if hi is not None and ref.settlement_date > hi:
                    continue
                if funding_account_last4 is not None and ref.funding_account_last4 != funding_account_last4:
                    continue
                if payment_reference is not None and ref.payment_reference != payment_reference:
                    continue
                rows.append(ref)
            rows.sort(key=lambda r: (r.settlement_date, r.payment_reference))
            total = len(rows)
            total_pages = max(1, (total + page_size - 1) // page_size)
            start = (page - 1) * page_size
            return {
                "payment_references": [_ref_out(r) for r in rows[start:start + page_size]],
                "page": page,
                "page_size": page_size,
                "total": total,
                "total_pages": total_pages,
            }
        except LedgerError as exc:
            return exc.envelope()

    @tool
    def get_payment_reference(self, payment_reference: str) -> dict:
        """Reads one mirrored PayQueue payment reference with its append-only event history.

        Use it to audit a mirror's transitions, including the reason recorded when the reference
        was withdrawn or when its facts were corrected.

        Args:
            payment_reference: Opaque PayQueue reference mirrored by record_payment_reference, from
                list_payment_references.

        Returns:
            dict with payment_reference (amount, settlement_date, standing,
            matched_transaction_id, last_correction_reason) and events ascending by occurred_at,
            each with event_id, event_type, occurred_at and detail holding the reason and the
            prior/new values.
        """
        try:
            ref = _require_ref(self.config, payment_reference)
            events = [
                {
                    "event_id": ev.event_id,
                    "event_type": ev.event_type,
                    "occurred_at": ev.occurred_at,
                    "detail": dict(ev.detail),
                }
                for ev in self.config.events.values()
                if ev.subject_type == "payment_reference" and ev.subject_id == ref.payment_reference
            ]
            events.sort(key=lambda e: (e["occurred_at"], e["event_id"]))
            return {"payment_reference": _ref_out(ref), "events": events}
        except LedgerError as exc:
            return exc.envelope()

    @tool
    def correct_payment_reference(
        self,
        payment_reference: str,
        reason: str,
        amount: Optional[float] = None,
        settlement_date: Optional[str] = None,
        payee_name: Optional[str] = None,
        instruction_reference: Optional[str] = None,
        funding_account_last4: Optional[str] = None,
    ) -> dict:
        """Repairs a mis-transcribed mirrored PayQueue fact while the reference is still unmatched.

        Only supplied fields change; omitted fields keep their stored values. A matched mirror
        refuses correction until it is unmatched. The peer settlement_date is stored as released even
        when it is later than the ledger's current local date; only bank-supplied dates such as a
        cleared line's posted_date are refused when they are in the future.

        Args:
            payment_reference: The mirrored reference to correct, from list_payment_references.
            reason: Why the mirrored facts are being corrected; stored and shown in readback.
            amount: Corrected peer-stated USD amount, positive, at most 2 decimals.
            settlement_date: Corrected peer settlement date, ISO local date YYYY-MM-DD; the peer value is
                stored as given even when it is later than the current local date.
            payee_name: Corrected payee name.
            instruction_reference: Corrected PayQueue instruction reference.
            funding_account_last4: Corrected funding account last four digits.

        Returns:
            dict of the updated mirror (payment_reference, amount, settlement_date, standing,
            matched_transaction_id, last_correction_reason) for readback.
        """
        try:
            ref = _require_ref(self.config, payment_reference)
            why = _require_text(reason, "reason", code="reason_required")
            if ref.matched_transaction_id:
                raise LedgerError(
                    "payment_reference_matched",
                    f"{ref.payment_reference} is matched to {ref.matched_transaction_id}; unmatch it before correcting its facts.",
                    "payment_reference",
                )
            if ref.standing == "withdrawn":
                raise LedgerError(
                    "payment_reference_withdrawn",
                    f"{ref.payment_reference} has standing withdrawn; a withdrawn mirror can no longer be corrected.",
                    "payment_reference",
                )
            changes: Dict[str, Union[str, int, float, bool, None]] = {}
            new_cents = None
            if amount is not None:
                new_cents = _parse_money_cents(amount, "amount", positive=True)
                changes["amount"] = _cents_to_money(new_cents)
            new_settled = None
            if settlement_date is not None:
                # Peer-owned release fact: the settlement date may legitimately settle after the
                # ledger's current local date (a same-day release settles T+1), so a mirrored value
                # is corrected to it rather than refused by the bank-date not-future guard.
                new_settled = _parse_local_date(settlement_date, "settlement_date").isoformat()
                changes["settlement_date"] = new_settled
            new_payee = None
            if payee_name is not None:
                new_payee = _require_text(payee_name, "payee_name")
                changes["payee_name"] = new_payee
            new_instr = None
            if instruction_reference is not None:
                new_instr = _require_text(instruction_reference, "instruction_reference")
                changes["instruction_reference"] = new_instr
            new_last4 = None
            if funding_account_last4 is not None:
                new_last4 = _require_text(funding_account_last4, "funding_account_last4")
                changes["funding_account_last4"] = new_last4
            if not changes:
                raise LedgerError(
                    "no_change_requested",
                    "Supply at least one of amount, settlement_date, payee_name, instruction_reference or funding_account_last4.",
                    "amount",
                )
            draft = self._draft()
            target = draft.payment_references[ref.payment_reference]
            before = {
                "amount": _cents_to_money(target.amount_cents),
                "settlement_date": target.settlement_date,
                "payee_name": target.payee_name,
                "instruction_reference": target.instruction_reference,
                "funding_account_last4": target.funding_account_last4,
            }
            if new_cents is not None:
                target.amount_cents = new_cents
            if new_settled is not None:
                target.settlement_date = new_settled
            if new_payee is not None:
                target.payee_name = new_payee
            if new_instr is not None:
                target.instruction_reference = new_instr
            if new_last4 is not None:
                target.funding_account_last4 = new_last4
            target.last_correction_reason = why
            detail: Dict[str, Union[str, int, float, bool, None]] = {"reason": why}
            for key, new_value in changes.items():
                detail[f"from_{key}"] = before[key]
                detail[f"to_{key}"] = new_value
            _add_event(
                draft,
                self._now_iso(),
                "payment_reference",
                target.payment_reference,
                "payment_reference_corrected",
                detail,
            )
            MainModel(**draft.model_dump())
            self.config = draft
            return _ref_out(self.config.payment_references[ref.payment_reference])
        except LedgerError as exc:
            return exc.envelope()

    @tool
    def withdraw_payment_reference(self, payment_reference: str, reason: str) -> dict:
        """Marks a mirrored payment as withdrawn by PayQueue so no later debit can be matched to it.

        Terminal transition released to withdrawn. A matched reference must be unmatched first,
        because a withdrawn payment cannot stay matched to a cleared debit.

        Args:
            payment_reference: The mirrored reference PayQueue voided, from list_payment_references.
            reason: Why the payment was withdrawn, e.g. the instruction was cancelled upstream.

        Returns:
            dict of the updated mirror with standing "withdrawn", its amount, settlement_date and
            matched_transaction_id null; the row stays readable in list_payment_references and the
            stored reason is readable in get_payment_reference events.
        """
        try:
            ref = _require_ref(self.config, payment_reference)
            why = _require_text(reason, "reason", code="reason_required")
            if ref.matched_transaction_id:
                raise LedgerError(
                    "payment_reference_matched",
                    f"{ref.payment_reference} is matched to {ref.matched_transaction_id}; unmatch it before withdrawing the reference.",
                    "payment_reference",
                )
            if ref.standing == "withdrawn":
                raise LedgerError(
                    "payment_reference_withdrawn",
                    f"{ref.payment_reference} already has standing withdrawn.",
                    "payment_reference",
                )
            draft = self._draft()
            target = draft.payment_references[ref.payment_reference]
            target.standing = "withdrawn"
            _add_event(
                draft,
                self._now_iso(),
                "payment_reference",
                target.payment_reference,
                "payment_reference_withdrawn",
                {"reason": why, "from_standing": "released", "to_standing": "withdrawn"},
            )
            MainModel(**draft.model_dump())
            self.config = draft
            return _ref_out(self.config.payment_references[ref.payment_reference])
        except LedgerError as exc:
            return exc.envelope()

    # ------------------------------------------------------------------
    # matching, correction, reversal and void
    # ------------------------------------------------------------------

    def _locked_rec(self, txn: LedgerTransaction) -> Optional[Reconciliation]:
        if not txn.reconciliation_id:
            return None
        rec = self.config.reconciliations.get(txn.reconciliation_id)
        if rec is not None and rec.status == "completed":
            return rec
        return None

    def _refuse_if_locked(self, txn: LedgerTransaction, action: str) -> None:
        rec = self._locked_rec(txn)
        if rec is not None:
            raise LedgerError(
                "transaction_in_completed_reconciliation",
                f"{txn.transaction_id} is inside completed reconciliation {rec.reconciliation_id}; "
                f"reopen that reconciliation before you {action} the line.",
                "transaction_id",
            )

    @tool
    def match_payment_reference(
        self,
        transaction_id: str,
        payment_reference: str,
        peer_amount: Optional[float] = None,
        peer_settlement_date: Optional[str] = None,
    ) -> dict:
        """Matches one cleared checking debit to the PayQueue payment reference it settled and computes the variance.

        The line must be cleared, a debit and not already matched. The mirrored reference must be
        released, funded from 2210 and not matched elsewhere. A non-zero variance is stored as
        matched_with_variance and surfaced, never refused; a posted_date differing from the peer
        settlement date is recorded, not refused.

        Args:
            transaction_id: The cleared debit to match, from list_transactions.
            payment_reference: The PayQueue payment reference that settled it, from
                list_payment_references.
            peer_amount: Peer-stated USD amount, positive with 2 decimals; accepted only when no
                mirror exists yet, and then peer_settlement_date is also required.
            peer_settlement_date: Peer-stated settlement date, ISO local date; accepted only when
                creating the mirror inline, where the peer value is stored as given even if it is
                later than the current local date.

        Returns:
            dict with transaction: the matched line showing payment_reference, peer_amount,
            peer_settlement_date, signed variance_amount and match_status matched or
            matched_with_variance.
        """
        try:
            txn = _require_txn(self.config, transaction_id)
            pid = _require_text(payment_reference, "payment_reference")
            if txn.status != "cleared":
                raise LedgerError(
                    "transaction_not_cleared",
                    f"{txn.transaction_id} has status {txn.status}; only cleared debits can be matched to a payment reference.",
                    "transaction_id",
                )
            if txn.direction != "debit":
                raise LedgerError(
                    "transaction_not_debit",
                    f"{txn.transaction_id} is a credit; a payment reference settles an outgoing debit.",
                    "transaction_id",
                )
            if txn.payment_reference:
                raise LedgerError(
                    "transaction_already_matched",
                    f"{txn.transaction_id} is already matched to {txn.payment_reference}; unmatch it before matching another reference.",
                    "transaction_id",
                )

            ref = self.config.payment_references.get(pid)
            inline_ref = None
            if ref is None:
                if peer_amount is None or peer_settlement_date is None:
                    raise LedgerError(
                        "payment_reference_not_recorded",
                        f"{pid} has no mirrored payment reference; record it with record_payment_reference, "
                        "or supply peer_amount and peer_settlement_date together.",
                        "payment_reference",
                    )
                cents = _parse_money_cents(peer_amount, "peer_amount", positive=True)
                # Peer-owned release facts: the settlement date may legitimately settle after the
                # ledger's current local date, so it is recorded rather than refused.
                settled = _parse_local_date(peer_settlement_date, "peer_settlement_date")
                inline_ref = PaymentReference(
                    payment_reference=pid,
                    funding_account_last4=MATCHABLE_LAST4,
                    amount_cents=cents,
                    settlement_date=settled.isoformat(),
                    payee_name=txn.description,
                    standing="released",
                    released_at=self._now_iso(),
                    recorded_at=self._now_iso(),
                )
                peer_cents = cents
                peer_settled = settled.isoformat()
            else:
                if peer_amount is not None and _parse_money_cents(peer_amount, "peer_amount", positive=True) != ref.amount_cents:
                    raise LedgerError(
                        "peer_facts_conflict",
                        f"{pid} is mirrored with amount {_cents_to_money(ref.amount_cents):.2f}; the supplied peer_amount "
                        "differs. The mirrored facts are authoritative.",
                        "peer_amount",
                    )
                if peer_settlement_date is not None:
                    supplied = _parse_local_date(peer_settlement_date, "peer_settlement_date").isoformat()
                    if supplied != ref.settlement_date:
                        raise LedgerError(
                            "peer_facts_conflict",
                            f"{pid} is mirrored with settlement_date {ref.settlement_date}; the supplied "
                            "peer_settlement_date differs. The mirrored facts are authoritative.",
                            "peer_settlement_date",
                        )
                if ref.standing == "withdrawn":
                    raise LedgerError(
                        "payment_reference_withdrawn",
                        f"{pid} has standing withdrawn; a withdrawn payment can never be matched to a cleared debit.",
                        "payment_reference",
                    )
                if ref.funding_account_last4 != MATCHABLE_LAST4:
                    raise LedgerError(
                        "payment_reference_not_matchable",
                        f"{pid} was funded from account ending {ref.funding_account_last4}; only ending "
                        f"{MATCHABLE_LAST4} is matchable on this ledger.",
                        "payment_reference",
                    )
                if ref.matched_transaction_id:
                    raise LedgerError(
                        "payment_reference_already_matched",
                        f"{pid} is already matched to {ref.matched_transaction_id}; unmatch that line first.",
                        "payment_reference",
                    )
                peer_cents = ref.amount_cents
                peer_settled = ref.settlement_date

            variance = txn.amount_cents - peer_cents
            status = "matched" if abs(variance) <= VARIANCE_TOLERANCE_CENTS else "matched_with_variance"
            draft = self._draft()
            now_iso = self._now_iso()
            if inline_ref is not None:
                draft.payment_references[pid] = inline_ref
                _add_event(
                    draft,
                    now_iso,
                    "payment_reference",
                    pid,
                    "payment_reference_recorded",
                    {"amount": _cents_to_money(peer_cents), "settlement_date": peer_settled, "funding_account_last4": MATCHABLE_LAST4},
                )
            target = draft.transactions[txn.transaction_id]
            target.payment_reference = pid
            target.peer_amount_cents = peer_cents
            target.peer_settlement_date = peer_settled
            target.variance_amount_cents = variance
            target.match_status = status
            draft.payment_references[pid].matched_transaction_id = txn.transaction_id
            _add_event(
                draft,
                now_iso,
                "ledger_transaction",
                txn.transaction_id,
                "matched",
                {
                    "payment_reference": pid,
                    "variance_amount": _cents_to_money(variance),
                    "peer_amount": _cents_to_money(peer_cents),
                    "peer_settlement_date": peer_settled,
                    "match_status": status,
                },
            )
            MainModel(**draft.model_dump())
            self.config = draft
            return {"transaction": _txn_out(self.config.transactions[txn.transaction_id])}
        except LedgerError as exc:
            return exc.envelope()

    @tool
    def unmatch_payment_reference(self, transaction_id: str, reason: str) -> dict:
        """Undoes a right-amount/wrong-reference match, freeing the line and the PayQueue reference.

        Refused while the line sits inside a completed reconciliation: reopen it first. The prior
        match stays in the line's event history.

        Args:
            transaction_id: The matched line to unmatch, from list_transactions.
            reason: Why the match is being undone, e.g. wrong payment reference; shown in the
                line's event history.

        Returns:
            dict with transaction: the line showing payment_reference, peer_amount,
            peer_settlement_date and variance_amount null and match_status unmatched.
        """
        try:
            txn = _require_txn(self.config, transaction_id)
            why = _require_text(reason, "reason", code="reason_required")
            if not txn.payment_reference:
                raise LedgerError(
                    "transaction_not_matched",
                    f"{txn.transaction_id} is already unmatched; there is no match to undo.",
                    "transaction_id",
                )
            self._refuse_if_locked(txn, "unmatch")
            prior = txn.payment_reference
            prior_variance = _cents_to_money(txn.variance_amount_cents)
            draft = self._draft()
            now_iso = self._now_iso()
            target = draft.transactions[txn.transaction_id]
            target.payment_reference = None
            target.peer_amount_cents = None
            target.peer_settlement_date = None
            target.variance_amount_cents = None
            target.match_status = "unmatched"
            mirror = draft.payment_references.get(prior)
            if mirror is not None and mirror.matched_transaction_id == txn.transaction_id:
                mirror.matched_transaction_id = None
            _add_event(
                draft,
                now_iso,
                "ledger_transaction",
                txn.transaction_id,
                "unmatched",
                {"payment_reference": prior, "prior_variance_amount": prior_variance, "reason": why},
            )
            MainModel(**draft.model_dump())
            self.config = draft
            return {"transaction": _txn_out(self.config.transactions[txn.transaction_id])}
        except LedgerError as exc:
            return exc.envelope()

    @tool
    def correct_transaction_details(
        self,
        transaction_id: str,
        reason: str,
        description: Optional[str] = None,
        memo: Optional[str] = None,
        check_number: Optional[str] = None,
        value_date: Optional[str] = None,
        line_type: Optional[
            Literal[
                "ach_debit",
                "ach_credit",
                "check",
                "card_payment",
                "bank_fee",
                "interest",
                "atm_withdrawal",
                "transfer",
                "other",
            ]
        ] = None,
    ) -> dict:
        """Append-only repair of descriptive facts mis-transcribed from the statement.

        Only description, memo, check_number, value_date and line_type may change; amount,
        direction, posted_date and bank_reference are bank evidence and must be voided and
        re-recorded instead. Refused for a void or reversed line, and while the line is inside a
        completed reconciliation (reopen it first).

        Args:
            transaction_id: The line to correct, from list_transactions.
            reason: Why the descriptive facts are being corrected; shown in the event history.
            description: Corrected bank narrative or counterparty name.
            memo: Corrected memo text.
            check_number: Corrected check number.
            value_date: Corrected value date, ISO local date YYYY-MM-DD, not after today.
            line_type: Corrected line type: ach_debit, ach_credit, check, card_payment, bank_fee,
                interest, atm_withdrawal, transfer or other.

        Returns:
            dict with transaction: the corrected line, its amount, direction, posted_date and
            bank_reference unchanged and its match facts preserved.
        """
        try:
            txn = _require_txn(self.config, transaction_id)
            why = _require_text(reason, "reason", code="reason_required")
            if txn.status != "cleared":
                raise LedgerError(
                    "transaction_not_cleared",
                    f"{txn.transaction_id} has status {txn.status}; the original evidence stays as recorded.",
                    "transaction_id",
                )
            self._refuse_if_locked(txn, "correct")
            changes: Dict[str, Union[str, int, float, bool, None]] = {}
            if description is not None:
                changes["description"] = _require_text(description, "description")
            if memo is not None:
                changes["memo"] = str(memo)
            if check_number is not None:
                changes["check_number"] = str(check_number)
            if value_date is not None:
                parsed = _parse_local_date(value_date, "value_date")
                self._check_not_future(parsed, "value_date")
                changes["value_date"] = parsed.isoformat()
            if line_type is not None:
                if line_type not in CATALOGS["line_types"]:
                    raise LedgerError(
                        "invalid_line_type",
                        f"line_type {line_type!r} is not a catalog line type.",
                        "line_type",
                    )
                changes["line_type"] = line_type
            if not changes:
                raise LedgerError(
                    "no_change_requested",
                    "Supply at least one of description, memo, check_number, value_date or line_type.",
                    "description",
                )
            effective = {}
            for key, new_value in changes.items():
                if getattr(txn, key) != new_value:
                    effective[key] = new_value
            if not effective:
                raise LedgerError(
                    "no_change_requested",
                    "Every supplied value equals the stored value; there is nothing to correct.",
                    sorted(changes)[0],
                )
            draft = self._draft()
            now_iso = self._now_iso()
            target = draft.transactions[txn.transaction_id]
            detail: Dict[str, Union[str, int, float, bool, None]] = {"reason": why}
            for key, new_value in effective.items():
                detail[f"from_{key}"] = getattr(target, key)
                detail[f"to_{key}"] = new_value
                setattr(target, key, new_value)
            _add_event(draft, now_iso, "ledger_transaction", txn.transaction_id, "details_corrected", detail)
            MainModel(**draft.model_dump())
            self.config = draft
            return {"transaction": _txn_out(self.config.transactions[txn.transaction_id])}
        except LedgerError as exc:
            return exc.envelope()

    @tool
    def record_reversal(
        self,
        transaction_id: str,
        posted_date: str,
        reason_code: Literal[
            "ach_return_insufficient_funds",
            "ach_return_account_closed",
            "ach_return_unauthorized",
            "bank_reversal",
            "other",
        ],
        bank_reference: str,
        memo: Optional[str] = None,
    ) -> dict:
        """Records that the bank took a posted payment back by inserting the offsetting line and marking the original reversed.

        The offsetting line carries the opposite direction and the same amount, stays cleared and
        unmatched, and points at the original. The original keeps its amount, description, posting
        date and any match facts readable but stops counting in the cleared balance.

        Args:
            transaction_id: The original cleared line the bank reversed, from list_transactions.
            posted_date: Posting date of the reversal line, ISO local date YYYY-MM-DD; not before
                the original posted_date and not after today.
            reason_code: ach_return_insufficient_funds (R01), ach_return_account_closed (R02),
                ach_return_unauthorized (R10), bank_reversal or other.
            bank_reference: The bank's unique identifier for the reversal line; unique per account.
            memo: Optional memo for the reversal line.

        Returns:
            dict with original (status reversed, original facts intact) and reversal (the new
            offsetting line with its transaction_id, direction, amount and reversal reason code).
        """
        try:
            txn = _require_txn(self.config, transaction_id)
            if reason_code not in CATALOGS["reversal_reason_codes"]:
                raise LedgerError(
                    "invalid_reason_code",
                    f"reason_code {reason_code!r} is not a reversal reason code.",
                    "reason_code",
                )
            bank_ref = _require_text(bank_reference, "bank_reference", code="bank_reference_required")
            if txn.status == "reversed":
                prior = next(
                    (
                        t.reversal_of_transaction_id
                        for t in self.config.transactions.values()
                        if t.reversal_of_transaction_id == txn.transaction_id
                    ),
                    None,
                )
                raise LedgerError(
                    "transaction_already_reversed",
                    f"{txn.transaction_id} is already reversed" + (f" by {prior}." if prior else "."),
                    "transaction_id",
                )
            if txn.status != "cleared":
                raise LedgerError(
                    "transaction_not_cleared",
                    f"{txn.transaction_id} has status {txn.status}; a void or reversed line cannot be reversed again.",
                    "transaction_id",
                )
            self._refuse_if_locked(txn, "reverse")
            posted = _parse_local_date(posted_date, "posted_date")
            self._check_not_future(posted, "posted_date")
            if posted.isoformat() < txn.posted_date:
                raise LedgerError(
                    "reversal_before_original",
                    f"reversal posted_date {posted.isoformat()} is before the original posted_date {txn.posted_date}.",
                    "posted_date",
                )
            for existing in self.config.transactions.values():
                if existing.bank_reference == bank_ref:
                    raise LedgerError(
                        "duplicate_bank_reference",
                        f"bank_reference {bank_ref!r} already exists on {existing.account_id} as "
                        f"transaction_id {existing.transaction_id}; no line was inserted.",
                        "bank_reference",
                    )
            covering = _completed_rec_covering(self.config, posted.isoformat())
            if covering is not None:
                raise LedgerError(
                    "date_in_completed_reconciliation",
                    f"posted_date {posted.isoformat()} falls inside completed reconciliation "
                    f"{covering.reconciliation_id}; reopen that reconciliation before recording the reversal.",
                    "posted_date",
                )
            draft = self._draft()
            now_iso = self._now_iso()
            rid = _alloc_id(draft, "txn_", "transaction_seq", draft.transactions.keys())
            original = draft.transactions[txn.transaction_id]
            draft.transactions[rid] = LedgerTransaction(
                transaction_id=rid,
                account_id=ACCOUNT_ID,
                bank_reference=bank_ref,
                posted_date=posted.isoformat(),
                value_date=None,
                direction="credit" if original.direction == "debit" else "debit",
                amount_cents=original.amount_cents,
                description=original.description,
                memo=memo if memo is None else str(memo),
                check_number=None,
                line_type=original.line_type,
                status="cleared",
                match_status="unmatched",
                reversal_of_transaction_id=original.transaction_id,
                reversal_reason_code=reason_code,
                recorded_at=now_iso,
            )
            original.status = "reversed"
            _add_event(
                draft,
                now_iso,
                "ledger_transaction",
                original.transaction_id,
                "reversed",
                {
                    "reversal_transaction_id": rid,
                    "reason_code": reason_code,
                    "amount": _cents_to_money(original.amount_cents),
                    "bank_reference": bank_ref,
                },
            )
            _add_event(
                draft,
                now_iso,
                "ledger_transaction",
                rid,
                "transaction_recorded",
                {
                    "bank_reference": bank_ref,
                    "amount": _cents_to_money(original.amount_cents),
                    "reversal_of_transaction_id": original.transaction_id,
                },
            )
            MainModel(**draft.model_dump())
            self.config = draft
            return {
                "original": _txn_out(self.config.transactions[txn.transaction_id]),
                "reversal": _txn_out(self.config.transactions[rid]),
            }
        except LedgerError as exc:
            return exc.envelope()

    @tool
    def void_transaction(self, transaction_id: str, reason: str) -> dict:
        """Retires a line the treasurer mis-keyed or that never existed at the bank, keeping it readable.

        A matched line must be unmatched first, and a line inside a completed reconciliation must
        have that reconciliation reopened first. A void creates no offsetting line; the line simply
        stops counting in the cleared balance.

        Args:
            transaction_id: The line to retire, from list_transactions.
            reason: Why the line never existed at the bank, e.g. mis-keyed amount; shown in the
                event history.

        Returns:
            dict with transaction: the retired line showing status void with all its original
            fields still readable.
        """
        try:
            txn = _require_txn(self.config, transaction_id)
            why = _require_text(reason, "reason", code="reason_required")
            if txn.payment_reference:
                raise LedgerError(
                    "transaction_matched",
                    f"{txn.transaction_id} is matched to {txn.payment_reference}; unmatch it before voiding the line.",
                    "transaction_id",
                )
            if txn.status != "cleared":
                raise LedgerError(
                    "transaction_not_cleared",
                    f"{txn.transaction_id} has status {txn.status}; only a cleared line can be voided.",
                    "transaction_id",
                )
            self._refuse_if_locked(txn, "void")
            draft = self._draft()
            now_iso = self._now_iso()
            target = draft.transactions[txn.transaction_id]
            target.status = "void"
            _add_event(
                draft,
                now_iso,
                "ledger_transaction",
                txn.transaction_id,
                "voided",
                {"reason": why, "from_status": "cleared", "to_status": "void"},
            )
            MainModel(**draft.model_dump())
            self.config = draft
            return {"transaction": _txn_out(self.config.transactions[txn.transaction_id])}
        except LedgerError as exc:
            return exc.envelope()

    # ------------------------------------------------------------------
    # statement-period reconciliation
    # ------------------------------------------------------------------

    def _period_conflict(self, start: str, end: str, skip_id: Optional[str] = None) -> Optional[Reconciliation]:
        for rec in self.config.reconciliations.values():
            if rec.reconciliation_id == skip_id:
                continue
            if rec.status != "completed":
                continue
            if start <= rec.statement_period_end and rec.statement_period_start <= end:
                return rec
        return None

    def _validate_period(self, start: date, end: date) -> None:
        if end < start:
            raise LedgerError(
                "invalid_period",
                f"statement_period_end {end.isoformat()} is before statement_period_start {start.isoformat()}.",
                "statement_period_end",
            )
        self._check_not_future(end, "statement_period_end")

    @tool
    def open_reconciliation(
        self,
        statement_period_start: str,
        statement_period_end: str,
        statement_beginning_balance: float,
        statement_ending_balance: float,
        statement_date: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Opens a statement-period reconciliation for checking 2210 with the balances read off the bank statement.

        Refused while another reconciliation on the account is open or reopened, and when the period
        overlaps a completed reconciliation. Figures are derived immediately from the cleared lines
        already posted inside the period.

        Args:
            statement_period_start: First date covered by the statement, ISO local date YYYY-MM-DD.
            statement_period_end: Last date covered by the statement, ISO local date YYYY-MM-DD; not
                before the start and not after today.
            statement_beginning_balance: Beginning balance printed on the statement, USD with at
                most 2 decimals.
            statement_ending_balance: Ending balance printed on the statement, USD with at most 2
                decimals.
            statement_date: Optional statement date printed on the statement, ISO local date.
            note: Optional note describing the statement being reconciled.

        Returns:
            dict with reconciliation: reconciliation_id, status open, statement balances, and the
            derived cleared_debits_total, cleared_credits_total, computed_ending_balance,
            difference and included_transaction_count.
        """
        try:
            start = _parse_local_date(statement_period_start, "statement_period_start")
            end = _parse_local_date(statement_period_end, "statement_period_end")
            self._validate_period(start, end)
            begin_cents = _parse_money_cents(statement_beginning_balance, "statement_beginning_balance")
            end_cents = _parse_money_cents(statement_ending_balance, "statement_ending_balance")
            stmt_date = None
            if statement_date is not None:
                stmt_date = _parse_local_date(statement_date, "statement_date").isoformat()
            for rec in self.config.reconciliations.values():
                if rec.status in ("open", "reopened"):
                    raise LedgerError(
                        "reconciliation_already_open",
                        f"{rec.reconciliation_id} is still {rec.status} on {ACCOUNT_ID}; complete it before opening another.",
                        "statement_period_start",
                    )
            conflict = self._period_conflict(start.isoformat(), end.isoformat())
            if conflict is not None:
                raise LedgerError(
                    "reconciliation_period_overlap",
                    f"{start.isoformat()} to {end.isoformat()} overlaps completed reconciliation "
                    f"{conflict.reconciliation_id} ({conflict.statement_period_start} to "
                    f"{conflict.statement_period_end}).",
                    "statement_period_start",
                )
            draft = self._draft()
            now_iso = self._now_iso()
            rid = _alloc_id(draft, "rec_", "reconciliation_seq", draft.reconciliations.keys())
            draft.reconciliations[rid] = Reconciliation(
                reconciliation_id=rid,
                account_id=ACCOUNT_ID,
                statement_period_start=start.isoformat(),
                statement_period_end=end.isoformat(),
                statement_date=stmt_date,
                statement_beginning_balance_cents=begin_cents,
                statement_ending_balance_cents=end_cents,
                status="open",
                note=note if note is None else str(note),
            )
            _add_event(
                draft,
                now_iso,
                "reconciliation",
                rid,
                "reconciliation_opened",
                {
                    "statement_period_start": start.isoformat(),
                    "statement_period_end": end.isoformat(),
                    "statement_beginning_balance": _cents_to_money(begin_cents),
                    "statement_ending_balance": _cents_to_money(end_cents),
                },
            )
            MainModel(**draft.model_dump())
            self.config = draft
            return {"reconciliation": _rec_out(self.config, self.config.reconciliations[rid])}
        except LedgerError as exc:
            return exc.envelope()

    @tool
    def get_reconciliation(self, reconciliation_id: str) -> dict:
        """Returns one reconciliation with recomputed totals, its explanations, included lines and outstanding references.

        Figures are recomputed from current state on every call, so they never go stale after a late
        line is recorded or a match changes.

        Args:
            reconciliation_id: Reconciliation identifier from open_reconciliation or get_ledger_summary.

        Returns:
            dict with reconciliation (difference, explained_total, difference_explained, status,
            completed_at), explanations (active and inactive with void_reason), included_lines,
            outstanding_payment_references for released references in the period with no cleared
            line, and history: the reconciliation's append-only events ascending by occurred_at
            (event_id, event_type, occurred_at, detail).
        """
        try:
            cfg = self.config
            rec = _require_rec(cfg, reconciliation_id)
            explanations = sorted(
                (e for e in cfg.explanations.values() if e.reconciliation_id == rec.reconciliation_id),
                key=lambda e: e.explanation_id,
            )
            lines = [
                {
                    "transaction_id": txn.transaction_id,
                    "posted_date": txn.posted_date,
                    "direction": txn.direction,
                    "amount": _cents_to_money(txn.amount_cents),
                    "line_type": txn.line_type,
                    "match_status": txn.match_status,
                    "payment_reference": txn.payment_reference,
                }
                for txn in _period_lines(cfg, rec)
            ]
            outstanding = [
                {
                    "payment_reference": ref.payment_reference,
                    "amount": _cents_to_money(ref.amount_cents),
                    "settlement_date": ref.settlement_date,
                    "payee_name": ref.payee_name,
                }
                for ref in _outstanding_refs(cfg, rec)
            ]
            history = [
                {
                    "event_id": ev.event_id,
                    "event_type": ev.event_type,
                    "occurred_at": ev.occurred_at,
                    "detail": dict(ev.detail),
                }
                for ev in cfg.events.values()
                if ev.subject_type == "reconciliation" and ev.subject_id == rec.reconciliation_id
            ]
            history.sort(key=lambda e: (e["occurred_at"], e["event_id"]))
            return {
                "reconciliation": _rec_out(cfg, rec),
                "explanations": [_expl_out(e) for e in explanations],
                "included_lines": lines,
                "outstanding_payment_references": outstanding,
                "history": history,
            }
        except LedgerError as exc:
            return exc.envelope()

    @tool
    def correct_reconciliation(
        self,
        reconciliation_id: str,
        reason: str,
        statement_period_start: Optional[str] = None,
        statement_period_end: Optional[str] = None,
        statement_date: Optional[str] = None,
        statement_beginning_balance: Optional[float] = None,
        statement_ending_balance: Optional[float] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Repairs the operator-supplied statement facts of a reconciliation still in progress.

        Allowed only while the reconciliation is open or reopened; a completed one must be reopened
        first. Only supplied fields change, and the resulting period must stay valid and must not
        overlap a completed reconciliation.

        Args:
            reconciliation_id: The reconciliation to correct, from get_ledger_summary.
            reason: Why the statement facts are being corrected; stored and shown in readback.
            statement_period_start: Corrected period start, ISO local date YYYY-MM-DD.
            statement_period_end: Corrected period end, ISO local date YYYY-MM-DD; not before the
                start and not after today.
            statement_date: Corrected statement date, ISO local date.
            statement_beginning_balance: Corrected beginning balance, USD with at most 2 decimals.
            statement_ending_balance: Corrected ending balance, USD with at most 2 decimals.
            note: Corrected note describing the statement.

        Returns:
            dict with reconciliation: the corrected record and its recomputed difference,
            explained_total, difference_explained and included_transaction_count.
        """
        try:
            rec = _require_rec(self.config, reconciliation_id)
            why = _require_text(reason, "reason", code="reason_required")
            if rec.status == "completed":
                raise LedgerError(
                    "reconciliation_completed",
                    f"{rec.reconciliation_id} is completed; reopen it before changing its statement facts.",
                    "reconciliation_id",
                )
            new_start = rec.statement_period_start
            new_end = rec.statement_period_end
            if statement_period_start is not None:
                new_start = _parse_local_date(statement_period_start, "statement_period_start").isoformat()
            if statement_period_end is not None:
                new_end = _parse_local_date(statement_period_end, "statement_period_end").isoformat()
            self._validate_period(date.fromisoformat(new_start), date.fromisoformat(new_end))
            conflict = self._period_conflict(new_start, new_end, skip_id=rec.reconciliation_id)
            if conflict is not None:
                raise LedgerError(
                    "reconciliation_period_overlap",
                    f"{new_start} to {new_end} overlaps completed reconciliation {conflict.reconciliation_id} "
                    f"({conflict.statement_period_start} to {conflict.statement_period_end}).",
                    "statement_period_start",
                )
            changes: Dict[str, Union[str, int, float, bool, None]] = {}
            if statement_period_start is not None and new_start != rec.statement_period_start:
                changes["statement_period_start"] = new_start
            if statement_period_end is not None and new_end != rec.statement_period_end:
                changes["statement_period_end"] = new_end
            if statement_date is not None:
                parsed_stmt = _parse_local_date(statement_date, "statement_date").isoformat()
                if parsed_stmt != rec.statement_date:
                    changes["statement_date"] = parsed_stmt
            if statement_beginning_balance is not None:
                cents = _parse_money_cents(statement_beginning_balance, "statement_beginning_balance")
                if cents != rec.statement_beginning_balance_cents:
                    changes["statement_beginning_balance"] = _cents_to_money(cents)
            if statement_ending_balance is not None:
                cents = _parse_money_cents(statement_ending_balance, "statement_ending_balance")
                if cents != rec.statement_ending_balance_cents:
                    changes["statement_ending_balance"] = _cents_to_money(cents)
            if note is not None and str(note) != rec.note:
                changes["note"] = str(note)
            if not changes:
                raise LedgerError(
                    "no_change_requested",
                    "Supply at least one statement fact that differs from the stored value.",
                    "statement_period_start",
                )
            draft = self._draft()
            now_iso = self._now_iso()
            target = draft.reconciliations[rec.reconciliation_id]
            detail: Dict[str, Union[str, int, float, bool, None]] = {"reason": why}
            for key, new_value in changes.items():
                detail[f"from_{key}"] = (
                    _cents_to_money(getattr(target, key + "_cents"))
                    if key in ("statement_beginning_balance", "statement_ending_balance")
                    else getattr(target, key)
                )
                detail[f"to_{key}"] = new_value
                if key == "statement_period_start":
                    target.statement_period_start = str(new_value)
                elif key == "statement_period_end":
                    target.statement_period_end = str(new_value)
                elif key == "statement_date":
                    target.statement_date = str(new_value)
                elif key == "note":
                    target.note = str(new_value)
                elif key == "statement_beginning_balance":
                    target.statement_beginning_balance_cents = _parse_money_cents(new_value, "statement_beginning_balance")
                elif key == "statement_ending_balance":
                    target.statement_ending_balance_cents = _parse_money_cents(new_value, "statement_ending_balance")
            target.last_correction_reason = why
            _add_event(
                draft,
                now_iso,
                "reconciliation",
                target.reconciliation_id,
                "reconciliation_corrected",
                detail,
            )
            MainModel(**draft.model_dump())
            self.config = draft
            return {"reconciliation": _rec_out(self.config, self.config.reconciliations[rec.reconciliation_id])}
        except LedgerError as exc:
            return exc.envelope()

    @tool
    def record_reconciliation_explanation(
        self,
        reconciliation_id: str,
        code: Literal[
            "bank_fee_not_recorded",
            "interest_not_recorded",
            "outstanding_item",
            "bank_error",
            "local_keying_error",
            "other",
        ],
        note: str,
        amount: Optional[float] = None,
        payment_reference: Optional[str] = None,
    ) -> dict:
        """Documents a residual difference in an in-progress reconciliation so it is explained rather than hidden.

        Allowed only while the reconciliation is open or reopened. An outstanding_item explanation
        must name a released payment reference inside the period that has no cleared line; it then
        stops blocking completion. No ledger line and no statement balance changes.

        Args:
            reconciliation_id: The in-progress reconciliation, from get_ledger_summary.
            code: bank_fee_not_recorded, interest_not_recorded, outstanding_item, bank_error,
                local_keying_error or other.
            note: Required explanation of the item, e.g. which fee is missing from the ledger.
            amount: Signed USD amount of the reconciling item, at most 2 decimals; defaults to 0.00
                and is not used to block completion for an outstanding_item.
            payment_reference: Required for code outstanding_item: the released reference inside the
                period with no cleared line, from get_reconciliation outstanding_payment_references.

        Returns:
            dict with explanation (explanation_id, code, amount, payment_reference, note, active) plus
            the reconciliation's difference, explained_total and difference_explained.
        """
        try:
            cfg = self.config
            rec = _require_rec(cfg, reconciliation_id)
            if rec.status not in ("open", "reopened"):
                raise LedgerError(
                    "reconciliation_not_open",
                    f"{rec.reconciliation_id} is {rec.status}; reopen it before adding explanations.",
                    "reconciliation_id",
                )
            if code not in CATALOGS["explanation_codes"]:
                raise LedgerError(
                    "invalid_explanation_code",
                    f"code {code!r} is not a reconciliation explanation code.",
                    "code",
                )
            why = _require_text(note, "note", code="note_required")
            amount_cents = 0
            if amount is not None:
                amount_cents = _parse_money_cents(amount, "amount")
            covered_ref = None
            if payment_reference is not None:
                covered_ref = _require_ref(cfg, payment_reference)
                if code != "outstanding_item":
                    raise LedgerError(
                        "payment_reference_not_applicable",
                        "payment_reference may be supplied only for code outstanding_item.",
                        "payment_reference",
                    )
            if code == "outstanding_item":
                if covered_ref is None:
                    raise LedgerError(
                        "payment_reference_required",
                        "An outstanding_item explanation must name the released payment_reference it covers.",
                        "payment_reference",
                    )
                if covered_ref.standing != "released":
                    raise LedgerError(
                        "payment_reference_withdrawn",
                        f"{covered_ref.payment_reference} has standing withdrawn; it is no longer an outstanding payment.",
                        "payment_reference",
                    )
                if not (rec.statement_period_start <= covered_ref.settlement_date <= rec.statement_period_end):
                    raise LedgerError(
                        "payment_reference_outside_period",
                        f"{covered_ref.payment_reference} settles on {covered_ref.settlement_date}, outside "
                        f"{rec.statement_period_start} to {rec.statement_period_end}.",
                        "payment_reference",
                    )
                if covered_ref.matched_transaction_id:
                    matched = cfg.transactions.get(covered_ref.matched_transaction_id)
                    if matched is not None and matched.status == "cleared":
                        raise LedgerError(
                            "payment_reference_already_matched",
                            f"{covered_ref.payment_reference} already has cleared line {matched.transaction_id}; "
                            "it is not an outstanding item.",
                            "payment_reference",
                        )
            draft = self._draft()
            now_iso = self._now_iso()
            eid = _alloc_id(draft, "exp_", "explanation_seq", draft.explanations.keys())
            draft.explanations[eid] = ReconciliationExplanation(
                explanation_id=eid,
                reconciliation_id=rec.reconciliation_id,
                code=code,
                amount_cents=amount_cents,
                payment_reference=covered_ref.payment_reference if covered_ref is not None else None,
                note=why,
                active=True,
                recorded_at=now_iso,
            )
            _add_event(
                draft,
                now_iso,
                "reconciliation",
                rec.reconciliation_id,
                "reconciliation_corrected",
                {
                    "explanation_id": eid,
                    "code": code,
                    "amount": _cents_to_money(amount_cents),
                    "payment_reference": covered_ref.payment_reference if covered_ref is not None else None,
                    "note": why,
                },
            )
            MainModel(**draft.model_dump())
            self.config = draft
            fig = _rec_figures(self.config, self.config.reconciliations[rec.reconciliation_id])
            return {
                "explanation": _expl_out(self.config.explanations[eid]),
                "difference": _cents_to_money(fig["difference"]),
                "explained_total": _cents_to_money(fig["explained"]),
                "difference_explained": fig["explained"] == fig["difference"],
            }
        except LedgerError as exc:
            return exc.envelope()

    @tool
    def void_reconciliation_explanation(self, reconciliation_id: str, explanation_id: str, reason: str) -> dict:
        """Deactivates a reconciling item that was wrong or has been made unnecessary by a late cleared line.

        Allowed while the reconciliation is open or reopened. The row stays readable with its code,
        amount, note and void reason but stops counting in explained_total.

        Args:
            reconciliation_id: The in-progress reconciliation holding the explanation.
            explanation_id: The explanation to deactivate, from record_reconciliation_explanation or
                get_reconciliation.
            reason: Why the explanation no longer applies; stored on the explanation.

        Returns:
            dict with explanation (active false, void_reason set) plus the reconciliation's
            difference, explained_total and difference_explained.
        """
        try:
            rec = _require_rec(self.config, reconciliation_id)
            if rec.status not in ("open", "reopened"):
                raise LedgerError(
                    "reconciliation_not_open",
                    f"{rec.reconciliation_id} is {rec.status}; reopen it before voiding an explanation.",
                    "reconciliation_id",
                )
            eid = _require_text(explanation_id, "explanation_id", code="explanation_not_found")
            exp = self.config.explanations.get(eid)
            if exp is None or exp.reconciliation_id != rec.reconciliation_id:
                raise LedgerError(
                    "explanation_not_found",
                    f"No explanation {eid!r} belongs to reconciliation {rec.reconciliation_id}.",
                    "explanation_id",
                )
            why = _require_text(reason, "reason", code="reason_required")
            if not exp.active:
                raise LedgerError(
                    "explanation_not_active",
                    f"{eid} is already inactive.",
                    "explanation_id",
                )
            draft = self._draft()
            target = draft.explanations[eid]
            target.active = False
            target.void_reason = why
            _add_event(
                draft,
                self._now_iso(),
                "reconciliation",
                rec.reconciliation_id,
                "reconciliation_corrected",
                {
                    "explanation_id": eid,
                    "action": "voided",
                    "reason": why,
                    "amount": _cents_to_money(target.amount_cents),
                },
            )
            MainModel(**draft.model_dump())
            self.config = draft
            fig = _rec_figures(self.config, self.config.reconciliations[rec.reconciliation_id])
            return {
                "explanation": _expl_out(self.config.explanations[eid]),
                "difference": _cents_to_money(fig["difference"]),
                "explained_total": _cents_to_money(fig["explained"]),
                "difference_explained": fig["explained"] == fig["difference"],
            }
        except LedgerError as exc:
            return exc.envelope()

    @tool
    def complete_reconciliation(self, reconciliation_id: str) -> dict:
        """Proves the period agrees with the bank, then locks the lines it includes.

        Succeeds only when active explanations equal the difference to the cent and every released
        payment reference settling inside the period has either a matched cleared line or an active
        outstanding_item explanation naming it. Included lines then refuse unmatch, correction, void
        and reversal until reopen_reconciliation is called.

        Args:
            reconciliation_id: The open or reopened reconciliation to complete.

        Returns:
            dict with reconciliation: status completed, completed_at, recomputed difference,
            explained_total and included_transaction_count for the locked period.
        """
        try:
            rec = _require_rec(self.config, reconciliation_id)
            if rec.status not in ("open", "reopened"):
                raise LedgerError(
                    "reconciliation_not_completed_state",
                    f"{rec.reconciliation_id} is {rec.status}; only an open or reopened reconciliation can be completed.",
                    "reconciliation_id",
                )
            fig = _rec_figures(self.config, rec)
            if fig["explained"] != fig["difference"]:
                raise LedgerError(
                    "reconciliation_difference_unexplained",
                    f"difference is {_cents_to_money(fig['difference']):.2f} but active explanations total "
                    f"{_cents_to_money(fig['explained']):.2f}; record or void explanations until they match.",
                    "reconciliation_id",
                )
            named = {
                e.payment_reference
                for e in _active_explanations(self.config, rec.reconciliation_id)
                if e.code == "outstanding_item" and e.payment_reference
            }
            for ref in _outstanding_refs(self.config, rec):
                if ref.payment_reference in named:
                    continue
                raise LedgerError(
                    "outstanding_payment_reference_unmatched",
                    f"{ref.payment_reference} settles inside {rec.statement_period_start} to "
                    f"{rec.statement_period_end} but no cleared line is matched to it; match the line or "
                    f"record an outstanding_item explanation naming it.",
                    "reconciliation_id",
                )
            draft = self._draft()
            now_iso = self._now_iso()
            target = draft.reconciliations[rec.reconciliation_id]
            stamped: List[str] = []
            for txn in draft.transactions.values():
                if txn.status != "cleared":
                    continue
                if not (target.statement_period_start <= txn.posted_date <= target.statement_period_end):
                    continue
                txn.reconciliation_id = target.reconciliation_id
                stamped.append(txn.transaction_id)
            stamped.sort()
            target.status = "completed"
            target.completed_at = now_iso
            _add_event(
                draft,
                now_iso,
                "reconciliation",
                target.reconciliation_id,
                "reconciliation_completed",
                {
                    "included_transaction_count": len(stamped),
                    "difference": _cents_to_money(fig["difference"]),
                    "explained_total": _cents_to_money(fig["explained"]),
                    "included_transaction_ids": ",".join(stamped),
                },
            )
            MainModel(**draft.model_dump())
            self.config = draft
            return {"reconciliation": _rec_out(self.config, self.config.reconciliations[rec.reconciliation_id])}
        except LedgerError as exc:
            return exc.envelope()

    @tool
    def reopen_reconciliation(self, reconciliation_id: str, reason: str) -> dict:
        """Unlocks a completed period so a late, mis-keyed or returned line can be recorded or corrected.

        Clears the reconciliation_id from every line it included so those lines can be unmatched,
        corrected, reversed or voided again; a fresh complete is then required. Statement balances
        and explanations stay readable and stay counted.

        Args:
            reconciliation_id: The completed reconciliation to reopen.
            reason: Why the completed period must be reopened, e.g. a late ACH debit arrived.

        Returns:
            dict with reconciliation: status reopened, reopened_at, reopen_reason and the recomputed
            totals and difference that the fresh complete must satisfy.
        """
        try:
            rec = _require_rec(self.config, reconciliation_id)
            why = _require_text(reason, "reason", code="reopen_reason_required")
            if rec.status != "completed":
                raise LedgerError(
                    "reconciliation_not_completed",
                    f"{rec.reconciliation_id} has status {rec.status}; only a completed reconciliation can be reopened.",
                    "reconciliation_id",
                )
            draft = self._draft()
            now_iso = self._now_iso()
            target = draft.reconciliations[rec.reconciliation_id]
            released: List[str] = []
            for txn in draft.transactions.values():
                if txn.reconciliation_id == target.reconciliation_id:
                    txn.reconciliation_id = None
                    released.append(txn.transaction_id)
            released.sort()
            target.status = "reopened"
            target.reopened_at = now_iso
            target.reopen_reason = why
            _add_event(
                draft,
                now_iso,
                "reconciliation",
                target.reconciliation_id,
                "reconciliation_reopened",
                {
                    "reason": why,
                    "released_transaction_ids": ",".join(released),
                    "released_transaction_count": len(released),
                },
            )
            MainModel(**draft.model_dump())
            self.config = draft
            return {"reconciliation": _rec_out(self.config, self.config.reconciliations[rec.reconciliation_id])}
        except LedgerError as exc:
            return exc.envelope()


TOOL_CLASS = AccountLedger
