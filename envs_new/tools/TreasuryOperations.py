import copy
import math
import re
from datetime import date, datetime, time as dt_time, timedelta
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool


INITIAL_TIME = "2026-10-01T13:00:00+00:00"
ACCOUNT_ID = "BANK-OPER-01"
CURRENCY_CODE = "USD"
CENT = Decimal("0.01")
ZERO = Decimal("0.00")
NY = ZoneInfo("America/New_York")

ReturnCode = Literal[
    "R01", "R02", "R03", "R04", "R05", "R08", "R09", "R16", "R20", "R23", "R24"
]
ReversalReason = Literal[
    "DUPLICATE", "INCORRECT_AMOUNT", "INCORRECT_ACCOUNT", "WRONG_EFFECTIVE_DATE"
]
PayeeType = Literal["EMPLOYEE", "VENDOR"]
PayeeId = Literal["EMP-0142", "EMP-0207", "V-0031", "V-0044"]
ClientId = Literal["C-0142", "C-0187"]

RETURN_CODE_ROWS = {
    "R01": ("Insufficient Funds", "2 banking days"),
    "R02": ("Account Closed", "2 banking days"),
    "R03": ("No Account / Unable to Locate", "2 banking days"),
    "R04": ("Invalid Account Number Structure", "2 banking days"),
    "R05": ("Unauthorized Consumer Debit", "60 calendar days"),
    "R08": ("Payment Stopped", "2 banking days"),
    "R09": ("Uncollected Funds", "2 banking days"),
    "R16": ("Account Frozen", "2 banking days"),
    "R20": ("Non-Transaction Account", "2 banking days"),
    "R23": ("Receiver Refused Credit", "same banking day"),
    "R24": ("Duplicate Entry", "2 banking days"),
}
REVERSAL_REASONS = [
    "DUPLICATE",
    "INCORRECT_AMOUNT",
    "INCORRECT_ACCOUNT",
    "WRONG_EFFECTIVE_DATE",
]
RAILS = ["ACH", "CHECK"]
RECEIPT_METHODS = ["ACH", "WIRE", "CHECK"]


class ToolRefusal(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"error": error, "success": False}


def _refuse(code: str, message: str, field: Optional[str] = None) -> None:
    raise ToolRefusal(code, message, field)


def _str(value, field: str, *, nonempty: bool = True) -> str:
    if not isinstance(value, str):
        _refuse("INVALID_TYPE", f"{field} must be a string", field)
    if nonempty and value == "":
        _refuse("INVALID_VALUE", f"{field} must not be empty", field)
    return value


def _int(value, field: str, *, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        _refuse("INVALID_TYPE", f"{field} must be an integer", field)
    if minimum is not None and value < minimum:
        _refuse("INVALID_VALUE", f"{field} must be at least {minimum}", field)
    return value


def _choice(value, choices, field: str) -> str:
    text = _str(value, field)
    if text not in choices:
        _refuse(
            "INVALID_VALUE",
            f"{field} must be one of: {', '.join(str(c) for c in choices)}",
            field,
        )
    return text


def _money(
    value,
    field: str,
    *,
    negative_ok: bool = True,
    zero_ok: bool = True,
) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _refuse("INVALID_AMOUNT", f"{field} must be a numeric USD amount", field)
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError):
        _refuse("INVALID_AMOUNT", f"{field} must be a valid USD amount", field)
    if not dec.is_finite():
        _refuse("INVALID_AMOUNT", f"{field} must be finite", field)
    try:
        rounded = dec.quantize(CENT)
    except InvalidOperation:
        _refuse("INVALID_AMOUNT", f"{field} is outside the supported money range", field)
    if rounded != dec:
        _refuse("INVALID_AMOUNT", f"{field} must be expressed to the cent", field)
    if not negative_ok and rounded < ZERO:
        _refuse("INVALID_AMOUNT", f"{field} must not be negative", field)
    if not zero_ok and rounded == ZERO:
        _refuse("INVALID_AMOUNT", f"{field} must be greater than zero", field)
    if not math.isfinite(float(rounded)):
        _refuse("INVALID_AMOUNT", f"{field} is outside the supported money range", field)
    return ZERO if rounded == ZERO else rounded


def _state_money(value) -> Decimal:
    dec = Decimal(str(value))
    rounded = dec.quantize(CENT)
    return ZERO if rounded == ZERO else rounded


def _norm(value: Decimal) -> Decimal:
    rounded = value.quantize(CENT)
    return ZERO if rounded == ZERO else rounded


def _f(value) -> float:
    dec = value if isinstance(value, Decimal) else _state_money(value)
    return float(_norm(dec))


def _parse_date(value, field: str) -> date:
    text = _str(value, field)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text) is None:
        _refuse("INVALID_DATE", f"{field} must be a YYYY-MM-DD calendar date", field)
    try:
        return date.fromisoformat(text)
    except ValueError:
        _refuse("INVALID_DATE", f"{field} is not a valid calendar date", field)


def _parse_period(value, field: str) -> str:
    text = _str(value, field)
    if re.fullmatch(r"\d{4}-\d{2}", text) is None:
        _refuse("INVALID_PERIOD", f"{field} must be a YYYY-MM period", field)
    month = int(text[5:7])
    if month < 1 or month > 12:
        _refuse("INVALID_PERIOD", f"{field} is not a valid month", field)
    return text


def _parse_instant(value, field: str) -> datetime:
    text = _str(value, field)
    raw = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        _refuse(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 instant with a timezone",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        _refuse(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 instant with a timezone",
            field,
        )
    return parsed


def _instant_text(value: datetime) -> str:
    return value.isoformat()


def _tz(config) -> ZoneInfo:
    try:
        return ZoneInfo(config.time_zone)
    except Exception:
        return NY


def _now(config) -> datetime:
    return _parse_instant(config.current_time, "current_time")


def _now_ny(config) -> datetime:
    return _now(config).astimezone(_tz(config))


def _today_ny(config) -> date:
    return _now_ny(config).date()


def _ny_date(config, value: datetime) -> date:
    return value.astimezone(_tz(config)).date()


def _start_of_date_ny(config, value: date) -> datetime:
    return datetime.combine(value, dt_time.min, tzinfo=_tz(config))


def _is_banking_day(value: date) -> bool:
    return value.weekday() < 5


def _add_banking_days(start: date, count: int) -> date:
    current = start
    added = 0
    while added < count:
        current = current + timedelta(days=1)
        if _is_banking_day(current):
            added += 1
    return current


def _banking_days_between(start: date, end: date) -> int:
    if end <= start:
        return 0
    count = 0
    current = start
    while current < end:
        current = current + timedelta(days=1)
        if _is_banking_day(current):
            count += 1
    return count


def _collect_strings(value, out) -> None:
    if isinstance(value, str):
        out.add(value)
    elif isinstance(value, dict):
        for item in value.values():
            _collect_strings(item, out)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _collect_strings(item, out)


def _used_strings(config) -> set:
    out = set()
    _collect_strings(config.model_dump(), out)
    return out


def _next_id(used, prefix: str, value_date: date, width: int, date_fmt: str = "%Y-%m%d") -> str:
    base = f"{prefix}{value_date.strftime(date_fmt)}-"
    n = 1
    while True:
        candidate = f"{base}{n:0{width}d}"
        if candidate not in used:
            used.add(candidate)
            return candidate
        n += 1


def _batch_versions(config, batch_id: str):
    return sorted(
        [b for b in config.payment_batches.values() if b.batch_id == batch_id],
        key=lambda b: b.version,
    )


def _current_batch(config, batch_id: str):
    versions = _batch_versions(config, batch_id)
    return versions[-1] if versions else None


def _disbursements_for_batch(config, batch_id: str):
    return sorted(
        [d for d in config.disbursements.values() if d.batch_id == batch_id],
        key=lambda d: d.disbursement_id,
    )


def _current_statements(config):
    best = {}
    for statement in config.statements.values():
        if statement.account_id != ACCOUNT_ID:
            continue
        existing = best.get(statement.statement_id)
        if existing is None or statement.version > existing.version:
            best[statement.statement_id] = statement
    return best


def _find_statement_version(config, statement_id: str, version: int):
    for statement in config.statements.values():
        if statement.statement_id == statement_id and statement.version == version:
            return statement
    return None


def _find_current_line(config, statement_line_id: str):
    matches = []
    for statement in _current_statements(config).values():
        for line in statement.lines:
            if line.statement_line_id == statement_line_id:
                matches.append((statement, line))
    if not matches:
        _refuse(
            "STATEMENT_LINE_NOT_FOUND",
            f"Statement line {statement_line_id} is not in a current bank statement",
            "statement_line_id",
        )
    if len(matches) > 1:
        _refuse(
            "AMBIGUOUS_STATEMENT_LINE",
            f"Statement line {statement_line_id} appears in more than one current statement",
            "statement_line_id",
        )
    return matches[0]


def _reservation(config, statement_line_id: str, exclude_receipt_id: Optional[str] = None):
    for receipt in config.cash_receipts.values():
        if receipt.statement_line_id != statement_line_id:
            continue
        if exclude_receipt_id is not None and receipt.receipt_id == exclude_receipt_id:
            continue
        return receipt
    return None


def _find_receipt(config, receipt_id: str):
    return config.cash_receipts.get(receipt_id)


def _find_reversal(config, original_receipt_id: str, exclude_receipt_id: Optional[str] = None):
    for receipt in config.cash_receipts.values():
        if receipt.original_receipt_id != original_receipt_id:
            continue
        if exclude_receipt_id is not None and receipt.receipt_id == exclude_receipt_id:
            continue
        return receipt
    return None


def _statement_for_period(config, period: str):
    candidates = [
        statement
        for statement in _current_statements(config).values()
        if statement.period == period
    ]
    if not candidates:
        _refuse(
            "STATEMENT_NOT_FOUND",
            f"No bank statement exists for period {period}",
            "period",
        )
    candidates.sort(key=lambda s: (s.statement_date, s.version, s.statement_id))
    return candidates[-1]


def _statement_key(statement) -> str:
    return f"{statement.statement_id}#{statement.version}"


def _batch_key(batch) -> str:
    return f"{batch.batch_id}#{batch.version}"


def _confirmation_key(confirmation) -> str:
    return f"{confirmation.confirmation_id}#{confirmation.version}"


def _reconciliation_key(reconciliation) -> str:
    return f"{reconciliation.reconciliation_id}#{reconciliation.version}"


def _batch_wire(batch) -> dict:
    return {
        "batch_id": batch.batch_id,
        "version": batch.version,
        "payment_date": batch.payment_date,
        "currency": batch.currency,
        "total_amount": _f(batch.total_amount),
        "payment_count": batch.payment_count,
        "funding_account": batch.funding_account,
        "status": batch.status,
        "lines": [
            {
                "payment_id": line.payment_id,
                "payee_type": line.payee_type,
                "payee_id": line.payee_id,
                "amount": _f(line.amount),
                "reference_id": line.reference_id,
            }
            for line in batch.lines
        ],
    }


def _confirmation_wire(confirmation) -> dict:
    return {
        "confirmation_id": confirmation.confirmation_id,
        "version": confirmation.version,
        "batch_id": confirmation.batch_id,
        "payment_date": confirmation.payment_date,
        "currency": confirmation.currency,
        "total_paid": _f(confirmation.total_paid),
        "payment_count": confirmation.payment_count,
        "bank_reference": confirmation.bank_reference,
        "status": confirmation.status,
    }


def _receipt_wire(receipt) -> dict:
    return {
        "receipt_id": receipt.receipt_id,
        "version": receipt.version,
        "client_id": receipt.client_id,
        "invoice_id": receipt.invoice_id,
        "invoice_version": receipt.invoice_version,
        "receipt_date": receipt.receipt_date,
        "amount": _f(receipt.amount),
        "currency": receipt.currency,
        "method": receipt.method,
        "bank_reference": receipt.bank_reference,
        "status": receipt.status,
    }


def _receipt_public(receipt) -> dict:
    data = _receipt_wire(receipt)
    data.update(
        {
            "statement_line_id": receipt.statement_line_id,
            "exported_at": receipt.exported_at,
            "original_receipt_id": receipt.original_receipt_id,
            "movement_id": receipt.movement_id,
        }
    )
    return data


def _reconciliation_wire(reconciliation) -> dict:
    return {
        "reconciliation_id": reconciliation.reconciliation_id,
        "version": reconciliation.version,
        "period": reconciliation.period,
        "account_id": reconciliation.account_id,
        "statement_date": reconciliation.statement_date,
        "opening_balance": _f(reconciliation.opening_balance),
        "closing_balance": _f(reconciliation.closing_balance),
        "cleared_total": _f(reconciliation.cleared_total),
        "outstanding_total": _f(reconciliation.outstanding_total),
        "currency": reconciliation.currency,
        "status": reconciliation.status,
    }


def _statement_line_public(line) -> dict:
    return {
        "statement_line_id": line.statement_line_id,
        "posted_date": line.posted_date,
        "direction": line.direction,
        "amount": _f(line.amount),
        "signed_amount": _f(line.signed_amount),
        "bank_reference": line.bank_reference,
        "description": line.description,
        "remittance_text": line.remittance_text,
        "status": line.status,
        "matched_movement_id": line.matched_movement_id,
    }


def _statement_public(statement, lines=None) -> dict:
    selected = statement.lines if lines is None else lines
    return {
        "statement_id": statement.statement_id,
        "version": statement.version,
        "account_id": statement.account_id,
        "statement_date": statement.statement_date,
        "period": statement.period,
        "opening_balance": _f(statement.opening_balance),
        "closing_balance": _f(statement.closing_balance),
        "currency": statement.currency,
        "lines": [_statement_line_public(line) for line in selected],
    }


def _disbursement_public(disbursement) -> dict:
    return {
        "disbursement_id": disbursement.disbursement_id,
        "batch_id": disbursement.batch_id,
        "batch_version": disbursement.batch_version,
        "payment_id": disbursement.payment_id,
        "payee_type": disbursement.payee_type,
        "payee_id": disbursement.payee_id,
        "amount": _f(disbursement.amount),
        "rail": disbursement.rail,
        "payment_date": disbursement.payment_date,
        "effective_date": disbursement.effective_date,
        "bank_reference": disbursement.bank_reference,
        "state": disbursement.state,
        "settled_at": disbursement.settled_at,
        "return_code": disbursement.return_code,
        "return_received_at": disbursement.return_received_at,
        "reversal_id": disbursement.reversal_id,
        "reversal_reason": disbursement.reversal_reason,
        "receiver_notified_at": disbursement.receiver_notified_at,
        "movement_id": disbursement.movement_id,
        "return_movement_id": disbursement.return_movement_id,
        "reversal_movement_id": disbursement.reversal_movement_id,
    }


def _compute_reconciliation(config, period: str) -> dict:
    statement = _statement_for_period(config, period)
    line_ids = {line.statement_line_id for line in statement.lines}

    cleared_total = ZERO
    matched_count = 0
    for movement in config.movements.values():
        if movement.match_state == "CLEARED" and movement.statement_line_id in line_ids:
            cleared_total += _state_money(movement.signed_amount)
            matched_count += 1
    cleared_total = _norm(cleared_total)

    outstanding_total = ZERO
    outstanding_count = 0
    statement_date = _parse_date(statement.statement_date, "statement_date")
    for movement in config.movements.values():
        if movement.match_state != "OUTSTANDING":
            continue
        value_date = _parse_date(movement.value_date, "value_date")
        if value_date <= statement_date:
            outstanding_total += abs(_state_money(movement.signed_amount))
            outstanding_count += 1
    outstanding_total = _norm(outstanding_total)

    opening = _state_money(statement.opening_balance)
    closing = _state_money(statement.closing_balance)
    variance = _norm(closing - opening - cleared_total)
    unexplained = [line for line in statement.lines if line.status == "UNMATCHED"]
    status = "BALANCED" if variance == ZERO and not unexplained else "EXCEPTION"
    reconciliation_id = f"REC-{period}-BANK-OPER-01"
    existing_versions = [
        rec.version
        for rec in config.bank_reconciliations.values()
        if rec.reconciliation_id == reconciliation_id
    ]
    next_version = max(existing_versions) + 1 if existing_versions else 1
    source_key = _statement_key(statement)

    base_wire = {
        "reconciliation_id": reconciliation_id,
        "period": period,
        "account_id": ACCOUNT_ID,
        "statement_date": statement.statement_date,
        "opening_balance": _f(opening),
        "closing_balance": _f(closing),
        "cleared_total": _f(cleared_total),
        "outstanding_total": _f(outstanding_total),
        "currency": CURRENCY_CODE,
        "status": status,
    }
    return {
        "statement": statement,
        "source_key": source_key,
        "base_wire": base_wire,
        "variance": variance,
        "cleared_total": cleared_total,
        "outstanding_total": outstanding_total,
        "matched_count": matched_count,
        "outstanding_count": outstanding_count,
        "unexplained": unexplained,
        "next_version": next_version,
    }


class OperatingAccount(BaseModel):
    account_id: Literal["BANK-OPER-01"] = Field(
        default="BANK-OPER-01", description="Exact operating account ID."
    )
    display_name: str = Field(
        default="MapleAdvisory operating account",
        description="Human-readable account name.",
    )
    currency: Literal["USD"] = Field(default="USD", description="USD.")
    routing_number_masked: str = Field(
        default="*****6789", description="Masked bank routing number."
    )
    account_number_last4: str = Field(
        default="4412", description="Last four digits of the bank account number."
    )


class ClientRef(BaseModel):
    client_id: ClientId = Field(default="C-0142", description="Client ID.")
    legal_name: str = Field(default="Cape Fear Utilities", description="Client legal name.")


class PayeeRef(BaseModel):
    payee_id: PayeeId = Field(default="EMP-0142", description="Payee ID.")
    payee_type: PayeeType = Field(default="EMPLOYEE", description="EMPLOYEE or VENDOR.")
    display_name: str = Field(default="Jordan Ellis", description="Payee name.")
    ach_instruction_status: Literal["VERIFIED", "MISSING"] = Field(
        default="VERIFIED", description="VERIFIED uses ACH; MISSING requires CHECK."
    )


class ReturnCodeRef(BaseModel):
    code: ReturnCode = Field(default="R01", description="NACHA return code.")
    reason: str = Field(default="Insufficient Funds", description="Return-code reason.")
    timeframe: str = Field(default="2 banking days", description="Permitted response window.")


class PaymentBatchLine(BaseModel):
    payment_id: str = Field(default="", description="AP line payment ID.")
    payee_type: PayeeType = Field(default="EMPLOYEE", description="EMPLOYEE or VENDOR.")
    payee_id: str = Field(default="", description="Payee ID exactly as received.")
    amount: float = Field(
        default=0.0, ge=0.0, allow_inf_nan=False, description="USD line amount."
    )
    reference_id: str = Field(default="", description="Opaque source reference ID.")


class ReceivedPaymentBatch(BaseModel):
    record_key: str = Field(default="", description="Local version-key.")
    batch_id: str = Field(default="", description="AP payment batch ID.")
    version: int = Field(default=1, ge=1, description="Positive batch version.")
    payment_date: str = Field(default="2026-10-09", description="YYYY-MM-DD payment date.")
    currency: Literal["USD"] = Field(default="USD", description="USD.")
    total_amount: float = Field(
        default=0.0, ge=0.0, allow_inf_nan=False, description="USD batch total."
    )
    payment_count: int = Field(default=0, ge=0, description="Integer line count.")
    funding_account: Literal["BANK-OPER-01"] = Field(
        default="BANK-OPER-01", description="Must be BANK-OPER-01."
    )
    status: Literal["READY", "CANCELLED"] = Field(
        default="READY", description="READY or CANCELLED."
    )
    lines: List[PaymentBatchLine] = Field(
        default_factory=list, description="Payment lines in received order."
    )
    received_at: str = Field(default=INITIAL_TIME, description="Import instant.")


class Disbursement(BaseModel):
    disbursement_id: str = Field(default="", description="Treasury-local execution ID.")
    batch_id: str = Field(default="", description="Source batch ID.")
    batch_version: int = Field(default=1, ge=1, description="Executed batch version.")
    payment_id: str = Field(default="", description="Source payment line ID.")
    payee_type: PayeeType = Field(default="EMPLOYEE", description="EMPLOYEE or VENDOR.")
    payee_id: PayeeId = Field(default="EMP-0142", description="Validated payee ID.")
    amount: float = Field(
        default=0.0, ge=0.0, allow_inf_nan=False, description="USD disbursement amount."
    )
    rail: Literal["ACH", "CHECK"] = Field(default="ACH", description="Disbursement rail.")
    payment_date: str = Field(default="2026-10-09", description="Batch payment date.")
    effective_date: str = Field(default="2026-10-09", description="Bank effective date.")
    bank_reference: str = Field(default="", description="ACH trace or check number.")
    state: Literal["EXECUTED_NOT_SETTLED", "SETTLED", "RETURNED", "REVERSED"] = Field(
        default="EXECUTED_NOT_SETTLED", description="Execution/correction state."
    )
    settled_at: Optional[str] = Field(
        default=None, description="Settlement instant; null before settlement."
    )
    return_code: Optional[ReturnCode] = Field(
        default=None, description="Bank return code when returned."
    )
    return_received_at: Optional[str] = Field(
        default=None, description="Bank return instant when returned."
    )
    reversal_id: Optional[str] = Field(
        default=None, description="Originator reversal ID when reversed."
    )
    reversal_reason: Optional[ReversalReason] = Field(
        default=None, description="Originator reversal reason when reversed."
    )
    receiver_notified_at: Optional[str] = Field(
        default=None, description="Receiver notice instant for an originator reversal."
    )
    movement_id: str = Field(default="", description="Original local movement ID.")
    return_movement_id: Optional[str] = Field(
        default=None, description="Local DISBURSEMENT_RETURN movement ID when returned."
    )
    reversal_movement_id: Optional[str] = Field(
        default=None, description="Local DISBURSEMENT_REVERSAL movement ID when reversed."
    )


class PaymentConfirmation(BaseModel):
    record_key: str = Field(default="", description="Local version-key.")
    confirmation_id: str = Field(default="", description="PC-YYYY-MMDD-NN ID.")
    version: int = Field(default=1, ge=1, description="Confirmation version.")
    batch_id: str = Field(default="", description="Executed batch ID.")
    payment_date: str = Field(default="2026-10-09", description="Batch payment date.")
    currency: Literal["USD"] = Field(default="USD", description="USD.")
    total_paid: float = Field(
        default=0.0, ge=0.0, allow_inf_nan=False, description="USD actually debited."
    )
    payment_count: int = Field(default=0, ge=0, description="Batch line count.")
    bank_reference: str = Field(default="", description="ACH or mixed-rail bank reference.")
    status: Literal["SETTLED", "RETURNED"] = Field(
        default="SETTLED", description="SETTLED or RETURNED."
    )
    produced_at: str = Field(default=INITIAL_TIME, description="Production instant.")


class BankStatementLine(BaseModel):
    statement_line_id: str = Field(default="", description="Statement line ID.")
    posted_date: str = Field(default="2026-09-30", description="YYYY-MM-DD posting date.")
    direction: Literal["DEPOSIT", "WITHDRAWAL"] = Field(
        default="DEPOSIT", description="DEPOSIT or WITHDRAWAL."
    )
    amount: float = Field(
        default=0.0, gt=0.0, allow_inf_nan=False, description="Positive USD magnitude."
    )
    signed_amount: float = Field(
        default=0.0, allow_inf_nan=False, description="Signed reconciling USD amount."
    )
    bank_reference: str = Field(default="", description="Bank-side reference.")
    description: str = Field(default="", description="Statement description.")
    remittance_text: Optional[str] = Field(
        default=None, description="Remittance memo text when supplied."
    )
    status: Literal["UNMATCHED", "MATCHED", "CLASSIFIED"] = Field(
        default="UNMATCHED", description="Local reconciliation status."
    )
    matched_movement_id: Optional[str] = Field(
        default=None, description="Linked local movement ID when matched or classified."
    )


class BankStatement(BaseModel):
    record_key: str = Field(default="", description="Local version-key.")
    statement_id: str = Field(default="", description="Statement business ID.")
    version: int = Field(default=1, ge=1, description="Positive statement version.")
    account_id: Literal["BANK-OPER-01"] = Field(
        default="BANK-OPER-01", description="Must be BANK-OPER-01."
    )
    statement_date: str = Field(default="2026-09-30", description="YYYY-MM-DD statement date.")
    period: str = Field(default="2026-09", description="YYYY-MM accounting period.")
    opening_balance: float = Field(
        default=0.0, allow_inf_nan=False, description="USD opening balance."
    )
    closing_balance: float = Field(
        default=0.0, allow_inf_nan=False, description="USD closing balance."
    )
    currency: Literal["USD"] = Field(default="USD", description="USD.")
    imported_at: str = Field(default=INITIAL_TIME, description="Import instant.")
    lines: List[BankStatementLine] = Field(
        default_factory=list, description="Statement lines."
    )


class CashReceipt(BaseModel):
    receipt_id: str = Field(default="", description="CR-YYYY-MMDD-NN receipt ID.")
    version: Optional[int] = Field(
        default=None, ge=1, description="Null for a draft; 1 after export."
    )
    client_id: ClientId = Field(default="C-0142", description="Validated client ID.")
    invoice_id: Optional[str] = Field(
        default=None, description="Invoice ID from remittance or operator reading."
    )
    invoice_version: Optional[int] = Field(
        default=None, ge=1, description="Invoice version paired with invoice_id."
    )
    receipt_date: str = Field(default="2026-09-30", description="YYYY-MM-DD receipt date.")
    amount: float = Field(
        default=0.0, allow_inf_nan=False, description="USD amount; negative on reversal."
    )
    currency: Literal["USD"] = Field(default="USD", description="USD.")
    method: Literal["ACH", "WIRE", "CHECK"] = Field(default="ACH", description="Receipt method.")
    bank_reference: str = Field(default="", description="Deposit reference or original receipt ID.")
    status: Literal["CLEARED", "REVERSED"] = Field(
        default="CLEARED", description="CLEARED or REVERSED."
    )
    statement_line_id: str = Field(default="", description="Source statement line ID.")
    exported_at: Optional[str] = Field(
        default=None, description="Export instant; null for an unsent draft."
    )
    original_receipt_id: Optional[str] = Field(
        default=None, description="Original CLEARED receipt ID for a reversal."
    )
    movement_id: Optional[str] = Field(
        default=None, description="Local movement created at export."
    )

    @model_validator(mode="after")
    def _invoice_pair_together(self):
        if (self.invoice_id is None) != (self.invoice_version is None):
            raise ValueError(
                "invoice_id and invoice_version must both be present or both be null"
            )
        return self


class LocalCashMovement(BaseModel):
    movement_id: str = Field(default="", description="Treasury-local movement ID.")
    kind: Literal[
        "DISBURSEMENT",
        "DISBURSEMENT_RETURN",
        "DISBURSEMENT_REVERSAL",
        "RECEIPT",
        "RECEIPT_REVERSAL",
        "BANK_CHARGE",
        "INTEREST",
        "OTHER",
    ] = Field(default="OTHER", description="Movement kind.")
    signed_amount: float = Field(
        default=0.0, allow_inf_nan=False, description="Signed USD amount; credits positive."
    )
    value_date: str = Field(default="2026-09-30", description="YYYY-MM-DD economic date.")
    source_ref: str = Field(default="", description="Disbursement, receipt or statement-line ID.")
    statement_line_id: Optional[str] = Field(
        default=None, description="Matched statement line ID while cleared."
    )
    match_state: Literal["OUTSTANDING", "CLEARED"] = Field(
        default="OUTSTANDING", description="OUTSTANDING or CLEARED."
    )


class BankReconciliation(BaseModel):
    record_key: str = Field(default="", description="Local version-key.")
    reconciliation_id: str = Field(default="", description="REC-YYYY-MM-BANK-OPER-01 ID.")
    version: int = Field(default=1, ge=1, description="Reconciliation version.")
    period: str = Field(default="2026-09", description="YYYY-MM period.")
    account_id: Literal["BANK-OPER-01"] = Field(
        default="BANK-OPER-01", description="BANK-OPER-01."
    )
    statement_date: str = Field(default="2026-09-30", description="Statement date used.")
    opening_balance: float = Field(
        default=0.0, allow_inf_nan=False, description="USD opening balance."
    )
    closing_balance: float = Field(
        default=0.0, allow_inf_nan=False, description="USD closing balance."
    )
    cleared_total: float = Field(
        default=0.0, allow_inf_nan=False, description="Net USD cleared movement total."
    )
    outstanding_total: float = Field(
        default=0.0, allow_inf_nan=False, description="Memo USD outstanding total."
    )
    currency: Literal["USD"] = Field(default="USD", description="USD.")
    status: Literal["BALANCED", "EXCEPTION"] = Field(
        default="EXCEPTION", description="BALANCED or EXCEPTION."
    )
    variance: float = Field(
        default=0.0, allow_inf_nan=False, description="Closing minus opening minus cleared."
    )
    unexplained_count: int = Field(default=0, ge=0, description="Unmatched current lines.")
    matched_count: int = Field(default=0, ge=0, description="Cleared matched movements.")
    computed_at: str = Field(default=INITIAL_TIME, description="Computation instant.")
    source_statement_key: str = Field(default="", description="Exact statement version-key used.")


def _operating_account() -> OperatingAccount:
    return OperatingAccount(
        account_id="BANK-OPER-01",
        display_name="MapleAdvisory operating account",
        currency="USD",
        routing_number_masked="*****6789",
        account_number_last4="4412",
    )


def _clients() -> Dict[str, ClientRef]:
    return {
        "C-0142": ClientRef(client_id="C-0142", legal_name="Cape Fear Utilities"),
        "C-0187": ClientRef(client_id="C-0187", legal_name="Piedmont Health Alliance"),
    }


def _payees() -> Dict[str, PayeeRef]:
    rows = [
        ("EMP-0142", "EMPLOYEE", "Jordan Ellis", "VERIFIED"),
        ("EMP-0207", "EMPLOYEE", "Priya Raman", "VERIFIED"),
        ("V-0031", "VENDOR", "Piedmont Research Partners", "VERIFIED"),
        ("V-0044", "VENDOR", "Carolina Cloud Services", "MISSING"),
    ]
    return {
        payee_id: PayeeRef(
            payee_id=payee_id,
            payee_type=payee_type,
            display_name=name,
            ach_instruction_status=status,
        )
        for payee_id, payee_type, name, status in rows
    }


def _return_codes() -> Dict[str, ReturnCodeRef]:
    return {
        code: ReturnCodeRef(code=code, reason=reason, timeframe=timeframe)
        for code, (reason, timeframe) in RETURN_CODE_ROWS.items()
    }


def _opening_statements() -> Dict[str, BankStatement]:
    lines = [
        BankStatementLine(
            statement_line_id="SBL-2026-09-001",
            posted_date="2026-09-08",
            direction="DEPOSIT",
            amount=32750.0,
            signed_amount=32750.0,
            bank_reference="ACH-20260908-7781",
            description="CLIENT DEPOSIT",
            remittance_text="Cape Fear Utilities",
            status="UNMATCHED",
            matched_movement_id=None,
        ),
        BankStatementLine(
            statement_line_id="SBL-2026-09-002",
            posted_date="2026-09-22",
            direction="DEPOSIT",
            amount=24050.0,
            signed_amount=24050.0,
            bank_reference="WIRE-20260922-0187",
            description="CLIENT DEPOSIT",
            remittance_text="Piedmont Health Alliance",
            status="UNMATCHED",
            matched_movement_id=None,
        ),
        BankStatementLine(
            statement_line_id="SBL-2026-09-003",
            posted_date="2026-09-29",
            direction="WITHDRAWAL",
            amount=129.65,
            signed_amount=-129.65,
            bank_reference="FEE-20260929-001",
            description="BANK SERVICE CHARGE",
            remittance_text=None,
            status="UNMATCHED",
            matched_movement_id=None,
        ),
        BankStatementLine(
            statement_line_id="SBL-2026-09-004",
            posted_date="2026-09-30",
            direction="WITHDRAWAL",
            amount=250.0,
            signed_amount=-250.0,
            bank_reference="FEE-20260930-001",
            description="WIRE TRANSFER FEE",
            remittance_text=None,
            status="UNMATCHED",
            matched_movement_id=None,
        ),
    ]
    statement = BankStatement(
        record_key="STMT-2026-09-BANK-OPER-01#1",
        statement_id="STMT-2026-09-BANK-OPER-01",
        version=1,
        account_id="BANK-OPER-01",
        statement_date="2026-09-30",
        period="2026-09",
        opening_balance=412500.0,
        closing_balance=468920.35,
        currency="USD",
        imported_at=INITIAL_TIME,
        lines=lines,
    )
    return {statement.record_key: statement}


class MainModel(BaseModel):
    current_time: str = Field(default=INITIAL_TIME, description="Current timezone-aware instant.")
    time_zone: str = Field(default="America/New_York", description="IANA operating time zone.")
    operating_account: OperatingAccount = Field(
        default_factory=_operating_account, description="Sole treasury bank account."
    )
    clients: Dict[str, ClientRef] = Field(
        default_factory=_clients, description="Client reference rows."
    )
    payees: Dict[str, PayeeRef] = Field(
        default_factory=_payees, description="Payee and ACH-instruction reference rows."
    )
    return_codes: Dict[str, ReturnCodeRef] = Field(
        default_factory=_return_codes, description="NACHA return-code catalog."
    )
    reversal_reasons: List[ReversalReason] = Field(
        default_factory=lambda: list(REVERSAL_REASONS),
        description="Closed originator-reversal reasons.",
    )
    rails: List[Literal["ACH", "CHECK"]] = Field(
        default_factory=lambda: list(RAILS), description="Disbursement rails."
    )
    receipt_methods: List[Literal["ACH", "WIRE", "CHECK"]] = Field(
        default_factory=lambda: list(RECEIPT_METHODS), description="Cash-receipt methods."
    )
    payment_batches: Dict[str, ReceivedPaymentBatch] = Field(
        default_factory=dict, description="Received AP payment-batch versions."
    )
    disbursements: Dict[str, Disbursement] = Field(
        default_factory=dict, description="Local disbursement executions."
    )
    payment_confirmations: Dict[str, PaymentConfirmation] = Field(
        default_factory=dict, description="Produced payment-confirmation versions."
    )
    statements: Dict[str, BankStatement] = Field(
        default_factory=_opening_statements, description="Imported bank-statement versions."
    )
    cash_receipts: Dict[str, CashReceipt] = Field(
        default_factory=dict, description="Draft, exported and reversal cash receipts."
    )
    movements: Dict[str, LocalCashMovement] = Field(
        default_factory=dict, description="Internal account-movement ledger."
    )
    bank_reconciliations: Dict[str, BankReconciliation] = Field(
        default_factory=dict, description="Produced bank-reconciliation versions."
    )


AUTHORING_POLICY = {
    "seed": [
        "/operating_account",
        "/clients",
        "/payees",
        "/return_codes",
        "/reversal_reasons",
        "/rails",
        "/receipt_methods",
        "/statements",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/time_zone",
        "/operating_account/account_id",
        "/clients/*/client_id",
        "/payees/*/payee_id",
        "/payment_batches/*/batch_id",
        "/payment_batches/*/version",
        "/statements/*/statement_id",
        "/statements/*/version",
        "/payment_confirmations/*/confirmation_id",
        "/payment_confirmations/*/version",
        "/bank_reconciliations/*/reconciliation_id",
        "/bank_reconciliations/*/version",
        "/cash_receipts/*/receipt_id",
        "/disbursements/*/disbursement_id",
        "/movements/*/movement_id",
    ],
    "collections": {
        "/clients": {"key": "client_id"},
        "/payees": {"key": "payee_id"},
        "/return_codes": {"key": "code"},
        "/payment_batches": {"key": "record_key"},
        "/statements": {"key": "record_key"},
        "/payment_confirmations": {"key": "record_key"},
        "/cash_receipts": {"key": "receipt_id"},
        "/disbursements": {"key": "disbursement_id"},
        "/movements": {"key": "movement_id"},
        "/bank_reconciliations": {"key": "record_key"},
    },
}


def _raw_money(value, label: str) -> Decimal:
    try:
        dec = Decimal(str(value)).quantize(CENT)
    except (InvalidOperation, ValueError):
        raise ValueError(f"{label} is not a valid USD amount")
    return ZERO if dec == ZERO else dec


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate treasury links and derived totals without mutating either state."""
    statements = after.get("statements") or {}
    if not isinstance(statements, dict):
        raise ValueError("statements must be an object keyed by record key")
    all_statement_line_ids = set()
    for key, statement in statements.items():
        statement_id = statement.get("statement_id")
        version = statement.get("version")
        lines = statement.get("lines") or []
        total = _raw_money(statement.get("opening_balance"), f"statement {key} opening_balance")
        seen_in_statement = set()
        for line in lines:
            line_id = line.get("statement_line_id")
            if line_id in seen_in_statement:
                raise ValueError(
                    f"statement {statement_id} version {version} duplicates statement line {line_id}"
                )
            seen_in_statement.add(line_id)
            all_statement_line_ids.add(line_id)
            total += _raw_money(line.get("signed_amount"), f"statement line {line_id} signed_amount")
        closing = _raw_money(statement.get("closing_balance"), f"statement {key} closing_balance")
        if _norm(total) != closing:
            raise ValueError(
                f"statement {statement_id} version {version} field closing_balance is {closing}; "
                f"expected {_norm(total)} from opening_balance plus signed lines"
            )

    receipts = after.get("cash_receipts") or {}
    if not isinstance(receipts, dict):
        raise ValueError("cash_receipts must be an object keyed by receipt_id")
    line_owner = {}
    for receipt_id, receipt in receipts.items():
        invoice_id = receipt.get("invoice_id")
        invoice_version = receipt.get("invoice_version")
        if (invoice_id is None) != (invoice_version is None):
            raise ValueError(
                f"cash receipt {receipt_id} fields invoice_id and invoice_version must both be set or both be null"
            )
        if invoice_version is not None and (
            isinstance(invoice_version, bool)
            or not isinstance(invoice_version, int)
            or invoice_version < 1
        ):
            raise ValueError(
                f"cash receipt {receipt_id} field invoice_version must be a positive integer when invoice_id is set"
            )
        statement_line_id = receipt.get("statement_line_id")
        if statement_line_id in line_owner:
            raise ValueError(
                f"cash receipt {receipt_id} field statement_line_id duplicates receipt {line_owner[statement_line_id]}"
            )
        line_owner[statement_line_id] = receipt_id
        version = receipt.get("version")
        exported_at = receipt.get("exported_at")
        movement_id = receipt.get("movement_id")
        if version is None:
            if exported_at is not None or movement_id is not None:
                raise ValueError(
                    f"cash receipt {receipt_id} is unsent but has exported_at or movement_id"
                )
        else:
            if version != 1:
                raise ValueError(f"cash receipt {receipt_id} field version must be 1 after export")
            if exported_at is None or movement_id is None:
                raise ValueError(
                    f"cash receipt {receipt_id} must have exported_at and movement_id after export"
                )
        amount = _raw_money(receipt.get("amount"), f"cash receipt {receipt_id} amount")
        if receipt.get("status") == "CLEARED" and amount <= ZERO:
            raise ValueError(f"cash receipt {receipt_id} CLEARED amount must be positive")
        if receipt.get("status") == "REVERSED":
            if amount >= ZERO:
                raise ValueError(f"cash receipt {receipt_id} REVERSED amount must be negative")
            original_id = receipt.get("original_receipt_id")
            if original_id not in receipts:
                raise ValueError(
                    f"cash receipt {receipt_id} field original_receipt_id {original_id} does not exist"
                )

    movements = after.get("movements") or {}
    if not isinstance(movements, dict):
        raise ValueError("movements must be an object keyed by movement_id")
    for movement_id, movement in movements.items():
        match_state = movement.get("match_state")
        statement_line_id = movement.get("statement_line_id")
        if match_state == "CLEARED":
            if statement_line_id is None:
                raise ValueError(f"movement {movement_id} is CLEARED but has no statement_line_id")
            if statement_line_id not in all_statement_line_ids:
                raise ValueError(
                    f"movement {movement_id} field statement_line_id {statement_line_id} does not exist"
                )
        elif match_state == "OUTSTANDING":
            if statement_line_id is not None:
                raise ValueError(
                    f"movement {movement_id} is OUTSTANDING but has statement_line_id {statement_line_id}"
                )

    disbursements = after.get("disbursements") or {}
    if not isinstance(disbursements, dict):
        raise ValueError("disbursements must be an object keyed by disbursement_id")
    for disbursement_id, disbursement in disbursements.items():
        movement_id = disbursement.get("movement_id")
        if movement_id not in movements:
            raise ValueError(
                f"disbursement {disbursement_id} field movement_id {movement_id} does not exist"
            )
        for movement_field in ("return_movement_id", "reversal_movement_id"):
            linked_id = disbursement.get(movement_field)
            if linked_id is not None and linked_id not in movements:
                raise ValueError(
                    f"disbursement {disbursement_id} field {movement_field} {linked_id} does not exist"
                )

    confirmations = after.get("payment_confirmations") or {}
    if not isinstance(confirmations, dict):
        raise ValueError("payment_confirmations must be an object keyed by record key")
    batch_ids = {
        batch.get("batch_id")
        for batch in (after.get("payment_batches") or {}).values()
    }
    for key, confirmation in confirmations.items():
        if confirmation.get("batch_id") not in batch_ids:
            raise ValueError(
                f"payment confirmation {key} field batch_id {confirmation.get('batch_id')} does not exist"
            )

    for key, reconciliation in (after.get("bank_reconciliations") or {}).items():
        if reconciliation.get("status") == "BALANCED":
            opening = _raw_money(
                reconciliation.get("opening_balance"), f"reconciliation {key} opening_balance"
            )
            closing = _raw_money(
                reconciliation.get("closing_balance"), f"reconciliation {key} closing_balance"
            )
            cleared = _raw_money(
                reconciliation.get("cleared_total"), f"reconciliation {key} cleared_total"
            )
            if opening + cleared != closing:
                raise ValueError(
                    f"reconciliation {key} is BALANCED but opening_balance plus cleared_total does not equal closing_balance"
                )

    before_receipts = before.get("cash_receipts") or {}
    for receipt_id, old in before_receipts.items():
        if old.get("version") is None:
            continue
        new = receipts.get(receipt_id)
        if new is None:
            raise ValueError(f"exported cash receipt {receipt_id} cannot be removed")
        for field in (
            "receipt_id",
            "version",
            "client_id",
            "invoice_id",
            "invoice_version",
            "receipt_date",
            "amount",
            "currency",
            "method",
            "bank_reference",
            "status",
            "statement_line_id",
            "exported_at",
            "original_receipt_id",
            "movement_id",
        ):
            if new.get(field) != old.get(field):
                raise ValueError(
                    f"exported cash receipt {receipt_id} field {field} cannot change from {old.get(field)} to {new.get(field)}"
                )


def advance(state: dict, new_time: str) -> dict:
    """Advance the runtime-owned clock without applying any payment effect early."""
    config = MainModel(**state)
    try:
        target = _parse_instant(new_time, "new_time")
    except ToolRefusal as exc:
        raise ValueError(exc.message)
    current = _parse_instant(config.current_time, "current_time")
    if target < current:
        raise ValueError("new_time cannot be earlier than current_time")
    config.current_time = _instant_text(target)
    return config.model_dump()


class TreasuryOperations:
    def __init__(self, config: dict):
        self.config = MainModel(**config)

    def _install(self, candidate: MainModel) -> None:
        try:
            validated = MainModel.model_validate(candidate.model_dump())
        except Exception:
            _refuse(
                "INVALID_STATE",
                "The resulting treasury state is invalid; no change was saved",
            )
        self.config = validated

    @tool
    def import_payment_batch(
        self,
        batch_id: str,
        version: int,
        payment_date: str,
        currency: Literal["USD"],
        total_amount: float,
        payment_count: int,
        funding_account: Literal["BANK-OPER-01"],
        status: Literal["READY", "CANCELLED"],
        lines: List[dict],
    ) -> dict:
        """Receive one AccountsPayable payment-batch wire version into treasury custody.

        Validation enforces USD, BANK-OPER-01 funding, READY/CANCELLED status, unique
        line IDs, and cent-exact line totals. READY batches need at least one line;
        CANCELLED batches may be empty. A future payment_date is accepted, but storage
        alone never moves money.

        Args:
            batch_id: Exact AP payment-batch business ID.
            version: Positive version starting at 1 for a new batch.
            payment_date: YYYY-MM-DD payment date in America/New_York.
            currency: Must be USD.
            total_amount: USD decimal dollars; sum of line amounts for READY batches.
            payment_count: Integer number of payment lines.
            funding_account: Must be BANK-OPER-01.
            status: READY or CANCELLED.
            lines: Objects with payment_id, payee_type EMPLOYEE|VENDOR, payee_id,
                amount (non-negative USD), and reference_id.

        Returns:
            The stored wire fields unchanged. A duplicate version returns an error
            envelope with no write.
        """
        try:
            batch_id = _str(batch_id, "batch_id")
            version = _int(version, "version", minimum=1)
            pdate = _parse_date(payment_date, "payment_date")
            currency = _choice(currency, [CURRENCY_CODE], "currency")
            funding_account = _choice(funding_account, [ACCOUNT_ID], "funding_account")
            status = _choice(status, ["READY", "CANCELLED"], "status")
            total = _money(total_amount, "total_amount", negative_ok=False)
            payment_count = _int(payment_count, "payment_count", minimum=0)
            if not isinstance(lines, list):
                _refuse("INVALID_TYPE", "lines must be an array", "lines")

            parsed_lines = []
            seen_payment_ids = set()
            line_sum = ZERO
            for index, raw_line in enumerate(lines):
                prefix = f"lines[{index}]"
                if not isinstance(raw_line, dict):
                    _refuse("INVALID_TYPE", f"{prefix} must be an object", prefix)
                payment_id = _str(raw_line.get("payment_id"), f"{prefix}.payment_id")
                if payment_id in seen_payment_ids:
                    _refuse(
                        "DUPLICATE_PAYMENT_ID",
                        f"{prefix}.payment_id {payment_id} is duplicated in this batch",
                        f"{prefix}.payment_id",
                    )
                seen_payment_ids.add(payment_id)
                payee_type = _choice(
                    raw_line.get("payee_type"), ["EMPLOYEE", "VENDOR"], f"{prefix}.payee_type"
                )
                payee_id = _str(raw_line.get("payee_id"), f"{prefix}.payee_id")
                amount = _money(
                    raw_line.get("amount"),
                    f"{prefix}.amount",
                    negative_ok=False,
                )
                reference_id = _str(raw_line.get("reference_id"), f"{prefix}.reference_id")
                line_sum += amount
                parsed_lines.append(
                    PaymentBatchLine(
                        payment_id=payment_id,
                        payee_type=payee_type,
                        payee_id=payee_id,
                        amount=_f(amount),
                        reference_id=reference_id,
                    )
                )

            if status == "READY":
                if not parsed_lines:
                    _refuse(
                        "EMPTY_READY_BATCH",
                        "A READY payment batch must contain at least one line",
                        "lines",
                    )
            else:
                if not parsed_lines and (payment_count != 0 or total != ZERO):
                    _refuse(
                        "INCONSISTENT_BATCH",
                        "An empty CANCELLED batch must have payment_count 0 and total_amount 0.00",
                        "lines",
                    )

            if payment_count != len(parsed_lines):
                _refuse(
                    "INCONSISTENT_BATCH",
                    f"payment_count {payment_count} does not equal the number of lines {len(parsed_lines)}",
                    "payment_count",
                )
            if _norm(line_sum) != _norm(total):
                _refuse(
                    "INCONSISTENT_BATCH",
                    f"total_amount {_f(total)} does not equal the sum of line amounts {_f(line_sum)}",
                    "total_amount",
                )

            candidate = copy.deepcopy(self.config)
            existing = _batch_versions(candidate, batch_id)
            if any(b.version == version for b in existing):
                _refuse(
                    "DUPLICATE_IMPORT",
                    f"Payment batch {batch_id} version {version} already exists",
                    "version",
                )
            if existing:
                highest = existing[-1]
                if highest.status == "CANCELLED":
                    _refuse(
                        "BATCH_CANCELLED",
                        f"Payment batch {batch_id} version {highest.version} is CANCELLED and terminal",
                        "batch_id",
                    )
                if _disbursements_for_batch(candidate, batch_id):
                    _refuse(
                        "BATCH_ALREADY_EXECUTED",
                        f"Payment batch {batch_id} has already been executed; later versions are not accepted",
                        "batch_id",
                    )
                if version <= highest.version:
                    _refuse(
                        "STALE_VERSION",
                        f"Version {version} must exceed the highest received version {highest.version}",
                        "version",
                    )
            elif version != 1:
                _refuse(
                    "VERSION_OUT_OF_SEQUENCE",
                    f"The first version of payment batch {batch_id} must be 1",
                    "version",
                )

            stored = ReceivedPaymentBatch(
                record_key=f"{batch_id}#{version}",
                batch_id=batch_id,
                version=version,
                payment_date=pdate.isoformat(),
                currency=CURRENCY_CODE,
                total_amount=_f(total),
                payment_count=payment_count,
                funding_account=ACCOUNT_ID,
                status=status,
                lines=parsed_lines,
                received_at=candidate.current_time,
            )
            candidate.payment_batches[stored.record_key] = stored
            self._install(candidate)
            return _batch_wire(stored)
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception:
            return ToolRefusal(
                "INVALID_REQUEST", "The payment batch could not be imported"
            ).envelope()

    @tool
    def execute_payment_batch(self, batch_id: str) -> dict:
        """Execute the current received READY payment batch against BANK-OPER-01.

        The batch must be current, READY, internally consistent, not yet executed,
        and have reached its payment_date in America/New_York. Verified payees use
        ACH and become SETTLED; missing instructions use CHECK and remain
        EXECUTED_NOT_SETTLED. One local OUTSTANDING debit movement is created per line.

        Args:
            batch_id: Received payment-batch ID whose current version is executed.

        Returns:
            The batch ID, version, execution instant and one item per created
            disbursement with IDs, rail, state, bank reference and movement ID.
        """
        try:
            batch_id = _str(batch_id, "batch_id")
            candidate = copy.deepcopy(self.config)
            batch = _current_batch(candidate, batch_id)
            if batch is None:
                _refuse(
                    "BATCH_NOT_FOUND",
                    f"No received payment batch exists for {batch_id}",
                    "batch_id",
                )
            if batch.status == "CANCELLED":
                _refuse(
                    "BATCH_CANCELLED",
                    f"Payment batch {batch_id} version {batch.version} is CANCELLED",
                    "batch_id",
                )
            if _disbursements_for_batch(candidate, batch_id):
                _refuse(
                    "ALREADY_EXECUTED",
                    f"Payment batch {batch_id} has already been executed",
                    "batch_id",
                )
            if batch.funding_account != ACCOUNT_ID:
                _refuse(
                    "INVALID_FUNDING_ACCOUNT",
                    f"Payment batch {batch_id} funding_account must be {ACCOUNT_ID}",
                    "funding_account",
                )
            if batch.currency != CURRENCY_CODE:
                _refuse(
                    "INVALID_CURRENCY",
                    f"Payment batch {batch_id} currency must be USD",
                    "currency",
                )
            if batch.payment_count != len(batch.lines):
                _refuse(
                    "INCONSISTENT_BATCH",
                    "payment_count does not equal the number of received lines",
                    "payment_count",
                )
            line_sum = sum((_state_money(line.amount) for line in batch.lines), ZERO)
            if _norm(line_sum) != _norm(_state_money(batch.total_amount)):
                _refuse(
                    "INCONSISTENT_BATCH",
                    "total_amount does not equal the sum of received line amounts",
                    "total_amount",
                )
            payment_date = _parse_date(batch.payment_date, "payment_date")
            if payment_date > _today_ny(candidate):
                _refuse(
                    "PAYMENT_DATE_NOT_REACHED",
                    f"Payment date {batch.payment_date} has not been reached in America/New_York",
                    "payment_date",
                )

            used = _used_strings(candidate)
            created = []
            executed_at = candidate.current_time
            for line in batch.lines:
                payee = candidate.payees.get(line.payee_id)
                if payee is None or payee.payee_type != line.payee_type:
                    _refuse(
                        "PAYEE_NOT_RESOLVED",
                        f"Payee {line.payee_id} is not a {line.payee_type} reference row",
                        "lines",
                    )
                rail = "ACH" if payee.ach_instruction_status == "VERIFIED" else "CHECK"
                disbursement_id = _next_id(used, "DSB-", payment_date, 3)
                movement_id = _next_id(used, "MVT-", payment_date, 3)
                if rail == "ACH":
                    bank_reference = _next_id(used, "ACH-", payment_date, 4, "%Y%m%d")
                    state = "SETTLED"
                    settled_at = executed_at
                else:
                    bank_reference = _next_id(used, "CHK-", payment_date, 4, "%Y%m%d")
                    state = "EXECUTED_NOT_SETTLED"
                    settled_at = None
                disbursement = Disbursement(
                    disbursement_id=disbursement_id,
                    batch_id=batch.batch_id,
                    batch_version=batch.version,
                    payment_id=line.payment_id,
                    payee_type=line.payee_type,
                    payee_id=line.payee_id,
                    amount=_f(line.amount),
                    rail=rail,
                    payment_date=batch.payment_date,
                    effective_date=batch.payment_date,
                    bank_reference=bank_reference,
                    state=state,
                    settled_at=settled_at,
                    return_code=None,
                    return_received_at=None,
                    reversal_id=None,
                    reversal_reason=None,
                    receiver_notified_at=None,
                    movement_id=movement_id,
                )
                movement = LocalCashMovement(
                    movement_id=movement_id,
                    kind="DISBURSEMENT",
                    signed_amount=_f(-_state_money(line.amount)),
                    value_date=batch.payment_date,
                    source_ref=disbursement_id,
                    statement_line_id=None,
                    match_state="OUTSTANDING",
                )
                candidate.disbursements[disbursement_id] = disbursement
                candidate.movements[movement_id] = movement
                created.append(
                    {
                        "disbursement_id": disbursement_id,
                        "payment_id": line.payment_id,
                        "payee_type": line.payee_type,
                        "payee_id": line.payee_id,
                        "amount": _f(line.amount),
                        "rail": rail,
                        "state": state,
                        "bank_reference": bank_reference,
                        "movement_id": movement_id,
                    }
                )
            self._install(candidate)
            return {
                "batch_id": batch.batch_id,
                "batch_version": batch.version,
                "executed_at": executed_at,
                "disbursements": created,
            }
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception:
            return ToolRefusal(
                "INVALID_REQUEST", "The payment batch could not be executed"
            ).envelope()

    @tool
    def record_bank_return(
        self,
        disbursement_id: str,
        return_code: ReturnCode,
        return_received_at: Annotated[
            str, Field(json_schema_extra={"format": "date-time"})
        ],
    ) -> dict:
        """Record bank-issued return evidence for one executed ACH disbursement.

        The disbursement must be SETTLED, not returned or reversed, and the return
        instant must be no later than current_time and within the NACHA code's
        permitted window after effective_date, using Monday-Friday banking days.

        Args:
            disbursement_id: ACH disbursement ID from execution or list_disbursements.
            return_code: R01, R02, R03, R04, R05, R08, R09, R16, R20, R23 or R24.
            return_received_at: Timezone-aware ISO 8601 instant the return was received.

        Returns:
            The returned disbursement ID, source batch, RETURNED state, return code
            and instant, amount, and the new return movement ID.
        """
        try:
            disbursement_id = _str(disbursement_id, "disbursement_id")
            return_code = _choice(return_code, list(RETURN_CODE_ROWS.keys()), "return_code")
            received_dt = _parse_instant(return_received_at, "return_received_at")
            candidate = copy.deepcopy(self.config)
            disbursement = candidate.disbursements.get(disbursement_id)
            if disbursement is None:
                _refuse(
                    "DISBURSEMENT_NOT_FOUND",
                    f"Disbursement {disbursement_id} does not exist",
                    "disbursement_id",
                )
            if disbursement.rail != "ACH":
                _refuse(
                    "INVALID_RAIL",
                    f"Disbursement {disbursement_id} is not an ACH disbursement",
                    "disbursement_id",
                )
            if disbursement.return_code is not None:
                _refuse(
                    "ALREADY_RETURNED",
                    f"Disbursement {disbursement_id} already has return code {disbursement.return_code}",
                    "disbursement_id",
                )
            if disbursement.reversal_id is not None:
                _refuse(
                    "ALREADY_REVERSED",
                    f"Disbursement {disbursement_id} has already been reversed",
                    "disbursement_id",
                )
            if disbursement.state != "SETTLED":
                _refuse(
                    "INVALID_DISBURSEMENT_STATE",
                    f"Disbursement {disbursement_id} must be SETTLED before a bank return",
                    "disbursement_id",
                )
            now = _now(candidate)
            if received_dt > now:
                _refuse(
                    "FUTURE_TIMESTAMP",
                    "return_received_at must not be after current_time",
                    "return_received_at",
                )
            effective = _parse_date(disbursement.effective_date, "effective_date")
            received_date = _ny_date(candidate, received_dt)
            if received_date < effective:
                _refuse(
                    "RETURN_BEFORE_EFFECTIVE_DATE",
                    "return_received_at must not be before the disbursement effective date",
                    "return_received_at",
                )
            if return_code == "R23":
                if received_date != effective:
                    _refuse(
                        "RETURN_WINDOW_EXPIRED",
                        f"Return code {return_code} is permitted only on the same banking day",
                        "return_received_at",
                    )
            elif return_code == "R05":
                if (received_date - effective).days > 60:
                    _refuse(
                        "RETURN_WINDOW_EXPIRED",
                        f"Return code {return_code} is outside its 60 calendar-day window",
                        "return_received_at",
                    )
            else:
                if _banking_days_between(effective, received_date) > 2:
                    _refuse(
                        "RETURN_WINDOW_EXPIRED",
                        f"Return code {return_code} is outside its permitted banking-day window",
                        "return_received_at",
                    )

            used = _used_strings(candidate)
            movement_id = _next_id(used, "MVT-", received_date, 3)
            disbursement.state = "RETURNED"
            disbursement.return_code = return_code
            disbursement.return_received_at = _instant_text(received_dt)
            disbursement.return_movement_id = movement_id
            candidate.movements[movement_id] = LocalCashMovement(
                movement_id=movement_id,
                kind="DISBURSEMENT_RETURN",
                signed_amount=_f(_state_money(disbursement.amount)),
                value_date=received_date.isoformat(),
                source_ref=disbursement.disbursement_id,
                statement_line_id=None,
                match_state="OUTSTANDING",
            )
            self._install(candidate)
            return {
                "disbursement_id": disbursement.disbursement_id,
                "batch_id": disbursement.batch_id,
                "state": disbursement.state,
                "return_code": disbursement.return_code,
                "return_received_at": disbursement.return_received_at,
                "amount": _f(disbursement.amount),
                "movement_id": movement_id,
            }
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception:
            return ToolRefusal(
                "INVALID_REQUEST", "The bank return could not be recorded"
            ).envelope()

    @tool
    def record_disbursement_reversal(
        self,
        disbursement_id: str,
        reason: ReversalReason,
        receiver_notified_at: Annotated[
            str, Field(json_schema_extra={"format": "date-time"})
        ],
    ) -> dict:
        """Record an originator NACHA reversal for an erroneous ACH disbursement.

        A reversal is allowed only for an ACH disbursement that is SETTLED with no
        return or prior reversal, for DUPLICATE, INCORRECT_AMOUNT, INCORRECT_ACCOUNT
        or WRONG_EFFECTIVE_DATE, with receiver notice no later than current_time and
        current date no later than the fifth banking day after effective_date.

        Args:
            disbursement_id: ACH disbursement ID.
            reason: DUPLICATE, INCORRECT_AMOUNT, INCORRECT_ACCOUNT or WRONG_EFFECTIVE_DATE.
            receiver_notified_at: Timezone-aware ISO 8601 receiver-notice instant.

        Returns:
            The reversed disbursement ID, REVERSED state, reversal ID and reason,
            receiver-notice instant, and the new reversal movement ID.
        """
        try:
            disbursement_id = _str(disbursement_id, "disbursement_id")
            reason = _choice(reason, REVERSAL_REASONS, "reason")
            notified_dt = _parse_instant(receiver_notified_at, "receiver_notified_at")
            candidate = copy.deepcopy(self.config)
            disbursement = candidate.disbursements.get(disbursement_id)
            if disbursement is None:
                _refuse(
                    "DISBURSEMENT_NOT_FOUND",
                    f"Disbursement {disbursement_id} does not exist",
                    "disbursement_id",
                )
            if disbursement.rail != "ACH":
                _refuse(
                    "INVALID_RAIL",
                    f"Disbursement {disbursement_id} is not an ACH disbursement",
                    "disbursement_id",
                )
            if disbursement.return_code is not None:
                _refuse(
                    "ALREADY_RETURNED",
                    f"Disbursement {disbursement_id} has a bank return and cannot be reversed",
                    "disbursement_id",
                )
            if disbursement.reversal_id is not None:
                _refuse(
                    "ALREADY_REVERSED",
                    f"Disbursement {disbursement_id} already has reversal {disbursement.reversal_id}",
                    "disbursement_id",
                )
            if disbursement.state != "SETTLED":
                _refuse(
                    "INVALID_DISBURSEMENT_STATE",
                    f"Disbursement {disbursement_id} must be SETTLED before a reversal",
                    "disbursement_id",
                )
            now = _now(candidate)
            if notified_dt > now:
                _refuse(
                    "FUTURE_TIMESTAMP",
                    "receiver_notified_at must not be after current_time",
                    "receiver_notified_at",
                )
            effective = _parse_date(disbursement.effective_date, "effective_date")
            if _ny_date(candidate, notified_dt) < effective:
                _refuse(
                    "NOTICE_BEFORE_EFFECTIVE_DATE",
                    "receiver_notified_at must not be before the disbursement effective date",
                    "receiver_notified_at",
                )
            if notified_dt < _start_of_date_ny(candidate, effective):
                _refuse(
                    "NOTICE_BEFORE_EFFECTIVE_DATE",
                    "receiver_notified_at must not be before the disbursement effective date",
                    "receiver_notified_at",
                )
            today = _today_ny(candidate)
            last_day = _add_banking_days(effective, 5)
            if today > last_day:
                _refuse(
                    "REVERSAL_WINDOW_EXPIRED",
                    "The fifth banking day after the effective date has passed",
                    "disbursement_id",
                )

            now_date = _ny_date(candidate, now)
            used = _used_strings(candidate)
            reversal_id = _next_id(used, "REV-", now_date, 2)
            movement_id = _next_id(used, "MVT-", now_date, 3)
            disbursement.state = "REVERSED"
            disbursement.reversal_id = reversal_id
            disbursement.reversal_reason = reason
            disbursement.receiver_notified_at = _instant_text(notified_dt)
            disbursement.reversal_movement_id = movement_id
            candidate.movements[movement_id] = LocalCashMovement(
                movement_id=movement_id,
                kind="DISBURSEMENT_REVERSAL",
                signed_amount=_f(_state_money(disbursement.amount)),
                value_date=now_date.isoformat(),
                source_ref=disbursement.disbursement_id,
                statement_line_id=None,
                match_state="OUTSTANDING",
            )
            self._install(candidate)
            return {
                "disbursement_id": disbursement.disbursement_id,
                "state": disbursement.state,
                "reversal_id": disbursement.reversal_id,
                "reversal_reason": disbursement.reversal_reason,
                "receiver_notified_at": disbursement.receiver_notified_at,
                "movement_id": movement_id,
            }
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception:
            return ToolRefusal(
                "INVALID_REQUEST", "The disbursement reversal could not be recorded"
            ).envelope()

    @tool
    def export_payment_confirmation(self, batch_id: str) -> dict:
        """Publish the current payment-confirmation wire for an executed batch.

        Every line must be SETTLED, RETURNED or REVERSED; a CHECK still awaiting
        presentment blocks export. total_paid is the sum of line amounts not returned.
        status is RETURNED only when every line is RETURNED, otherwise SETTLED.
        Re-exporting unchanged status and total is a no-op acknowledgment.

        Args:
            batch_id: Executed payment-batch ID.

        Returns:
            The fixed confirmation wire: confirmation_id, version, batch_id,
            payment_date, currency, total_paid, payment_count, bank_reference and status.
        """
        try:
            batch_id = _str(batch_id, "batch_id")
            candidate = copy.deepcopy(self.config)
            batch = _current_batch(candidate, batch_id)
            if batch is None:
                _refuse(
                    "BATCH_NOT_FOUND",
                    f"No received payment batch exists for {batch_id}",
                    "batch_id",
                )
            disbursements = _disbursements_for_batch(candidate, batch_id)
            if not disbursements:
                _refuse(
                    "BATCH_NOT_EXECUTED",
                    f"Payment batch {batch_id} has not been executed",
                    "batch_id",
                )
            if any(d.state == "EXECUTED_NOT_SETTLED" for d in disbursements):
                _refuse(
                    "UNSETTLED_LINES",
                    "Payment batch has checks pending presentment",
                    "batch_id",
                )
            total_paid = _norm(
                sum(
                    (
                        _state_money(d.amount)
                        for d in disbursements
                        if d.state != "RETURNED"
                    ),
                    ZERO,
                )
            )
            all_returned = all(d.state == "RETURNED" for d in disbursements)
            status = "RETURNED" if all_returned else "SETTLED"

            existing = sorted(
                [
                    c
                    for c in candidate.payment_confirmations.values()
                    if c.batch_id == batch_id
                ],
                key=lambda c: c.version,
            )
            current = existing[-1] if existing else None
            if (
                current is not None
                and current.status == status
                and _norm(_state_money(current.total_paid)) == total_paid
            ):
                return _confirmation_wire(current)

            if current is None:
                used = _used_strings(candidate)
                pdate = _parse_date(batch.payment_date, "payment_date")
                confirmation_id = _next_id(used, "PC-", pdate, 2)
                all_ach = all(d.rail == "ACH" for d in disbursements)
                prefix = "ACH-" if all_ach else "MIX-"
                bank_reference = _next_id(used, prefix, pdate, 4, "%Y%m%d")
                version = 1
            else:
                confirmation_id = current.confirmation_id
                bank_reference = current.bank_reference
                version = current.version + 1

            confirmation = PaymentConfirmation(
                record_key=f"{confirmation_id}#{version}",
                confirmation_id=confirmation_id,
                version=version,
                batch_id=batch_id,
                payment_date=batch.payment_date,
                currency=CURRENCY_CODE,
                total_paid=_f(total_paid),
                payment_count=batch.payment_count,
                bank_reference=bank_reference,
                status=status,
                produced_at=candidate.current_time,
            )
            candidate.payment_confirmations[confirmation.record_key] = confirmation
            self._install(candidate)
            return _confirmation_wire(confirmation)
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception:
            return ToolRefusal(
                "INVALID_REQUEST", "The payment confirmation could not be exported"
            ).envelope()

    @tool
    def import_bank_statement(
        self,
        statement_id: str,
        version: int,
        account_id: Literal["BANK-OPER-01"],
        statement_date: str,
        period: str,
        opening_balance: float,
        closing_balance: float,
        currency: Literal["USD"],
        lines: List[dict],
    ) -> dict:
        """Import one bank-statement version for BANK-OPER-01 as local evidence.

        statement_date must not be after today in America/New_York; period must match
        it; line IDs must be unique, posted inside the period and no later than the
        statement date, positive, and cent-exactly reconcile opening to closing.
        Lines referenced by an exported receipt or local movement keep their identity
        and prior MATCHED/CLASSIFIED status; new lines start UNMATCHED.

        Args:
            statement_id: Bank statement business ID.
            version: Positive version starting at 1 for a new statement.
            account_id: Must be BANK-OPER-01.
            statement_date: YYYY-MM-DD statement date, not after today.
            period: YYYY-MM period matching statement_date.
            opening_balance: USD opening balance.
            closing_balance: USD closing balance.
            currency: Must be USD.
            lines: Objects with statement_line_id, posted_date, direction
                DEPOSIT|WITHDRAWAL, positive amount, bank_reference, description and
                optional remittance_text.

        Returns:
            The complete stored statement, including every line's signed_amount,
            status and matched_movement_id.
        """
        try:
            statement_id = _str(statement_id, "statement_id")
            version = _int(version, "version", minimum=1)
            account_id = _choice(account_id, [ACCOUNT_ID], "account_id")
            stmt_date = _parse_date(statement_date, "statement_date")
            period = _parse_period(period, "period")
            if period != stmt_date.strftime("%Y-%m"):
                _refuse(
                    "INVALID_PERIOD",
                    "period must equal the YYYY-MM portion of statement_date",
                    "period",
                )
            opening = _money(opening_balance, "opening_balance")
            closing = _money(closing_balance, "closing_balance")
            currency = _choice(currency, [CURRENCY_CODE], "currency")
            if not isinstance(lines, list):
                _refuse("INVALID_TYPE", "lines must be an array", "lines")
            candidate = copy.deepcopy(self.config)
            if stmt_date > _today_ny(candidate):
                _refuse(
                    "FUTURE_STATEMENT",
                    "statement_date must not be after today in America/New_York",
                    "statement_date",
                )

            parsed_lines = []
            seen_ids = set()
            signed_sum = ZERO
            for index, raw_line in enumerate(lines):
                prefix = f"lines[{index}]"
                if not isinstance(raw_line, dict):
                    _refuse("INVALID_TYPE", f"{prefix} must be an object", prefix)
                line_id = _str(raw_line.get("statement_line_id"), f"{prefix}.statement_line_id")
                if line_id in seen_ids:
                    _refuse(
                        "DUPLICATE_LINE_ID",
                        f"{prefix}.statement_line_id {line_id} is duplicated",
                        f"{prefix}.statement_line_id",
                    )
                seen_ids.add(line_id)
                posted = _parse_date(raw_line.get("posted_date"), f"{prefix}.posted_date")
                if posted.strftime("%Y-%m") != period:
                    _refuse(
                        "INVALID_POSTED_DATE",
                        f"{prefix}.posted_date must fall within period {period}",
                        f"{prefix}.posted_date",
                    )
                if posted > stmt_date:
                    _refuse(
                        "INVALID_POSTED_DATE",
                        f"{prefix}.posted_date must not be after statement_date",
                        f"{prefix}.posted_date",
                    )
                direction = _choice(
                    raw_line.get("direction"),
                    ["DEPOSIT", "WITHDRAWAL"],
                    f"{prefix}.direction",
                )
                amount = _money(
                    raw_line.get("amount"),
                    f"{prefix}.amount",
                    negative_ok=False,
                    zero_ok=False,
                )
                bank_reference = _str(
                    raw_line.get("bank_reference"), f"{prefix}.bank_reference"
                )
                description = _str(
                    raw_line.get("description"),
                    f"{prefix}.description",
                    nonempty=False,
                )
                remittance_raw = raw_line.get("remittance_text")
                if remittance_raw is not None and not isinstance(remittance_raw, str):
                    _refuse(
                        "INVALID_TYPE",
                        f"{prefix}.remittance_text must be a string or null",
                        f"{prefix}.remittance_text",
                    )
                signed = amount if direction == "DEPOSIT" else -amount
                signed_sum += signed
                parsed_lines.append(
                    {
                        "line_id": line_id,
                        "posted": posted,
                        "direction": direction,
                        "amount": amount,
                        "bank_reference": bank_reference,
                        "description": description,
                        "remittance_text": remittance_raw,
                        "signed": signed,
                    }
                )
            if _norm(opening + signed_sum) != _norm(closing):
                _refuse(
                    "STATEMENT_DOES_NOT_BALANCE",
                    f"opening_balance plus signed line amounts must equal closing_balance; "
                    f"opening plus lines is {_f(opening + signed_sum)} and closing is {_f(closing)}",
                    "closing_balance",
                )

            existing = sorted(
                [
                    s
                    for s in candidate.statements.values()
                    if s.statement_id == statement_id
                ],
                key=lambda s: s.version,
            )
            if any(s.version == version for s in existing):
                _refuse(
                    "DUPLICATE_IMPORT",
                    f"Statement {statement_id} version {version} already exists",
                    "version",
                )
            if existing:
                if version <= existing[-1].version:
                    _refuse(
                        "STALE_VERSION",
                        f"Version {version} must exceed the highest current version {existing[-1].version}",
                        "version",
                    )
            elif version != 1:
                _refuse(
                    "VERSION_OUT_OF_SEQUENCE",
                    f"The first version of statement {statement_id} must be 1",
                    "version",
                )

            prior_by_id = {}
            for prior in sorted(candidate.statements.values(), key=lambda s: s.version):
                for prior_line in prior.lines:
                    prior_by_id[prior_line.statement_line_id] = prior_line
            other_statement_ids = {
                s.statement_id for s in candidate.statements.values() if s.statement_id != statement_id
            }
            for line_id in seen_ids:
                for other in candidate.statements.values():
                    if other.statement_id in other_statement_ids and any(
                        line.statement_line_id == line_id for line in other.lines
                    ):
                        _refuse(
                            "DUPLICATE_LINE_ID",
                            f"statement_line_id {line_id} already belongs to another statement",
                            "lines",
                        )

            referenced_ids = {
                receipt.statement_line_id
                for receipt in candidate.cash_receipts.values()
                if receipt.version is not None
            } | {
                movement.statement_line_id
                for movement in candidate.movements.values()
                if movement.statement_line_id is not None
            }

            lines_out = []
            for parsed in parsed_lines:
                line_id = parsed["line_id"]
                prior_line = prior_by_id.get(line_id)
                if line_id in referenced_ids:
                    if prior_line is None:
                        _refuse(
                            "REFERENCED_LINE_MISSING",
                            f"Statement line {line_id} is referenced locally and must remain identifiable",
                            "lines",
                        )
                    if (
                        prior_line.posted_date != parsed["posted"].isoformat()
                        or prior_line.direction != parsed["direction"]
                        or _norm(_state_money(prior_line.amount)) != _norm(parsed["amount"])
                        or prior_line.bank_reference != parsed["bank_reference"]
                    ):
                        _refuse(
                            "REFERENCED_LINE_CHANGED",
                            f"Statement line {line_id} is referenced locally and its posted_date, direction, amount and bank_reference must not change",
                            "lines",
                        )
                if prior_line is not None and prior_line.status in ("MATCHED", "CLASSIFIED"):
                    status = prior_line.status
                    matched_movement_id = prior_line.matched_movement_id
                else:
                    status = "UNMATCHED"
                    matched_movement_id = None
                lines_out.append(
                    BankStatementLine(
                        statement_line_id=line_id,
                        posted_date=parsed["posted"].isoformat(),
                        direction=parsed["direction"],
                        amount=_f(parsed["amount"]),
                        signed_amount=_f(parsed["signed"]),
                        bank_reference=parsed["bank_reference"],
                        description=parsed["description"],
                        remittance_text=parsed["remittance_text"],
                        status=status,
                        matched_movement_id=matched_movement_id,
                    )
                )

            statement = BankStatement(
                record_key=f"{statement_id}#{version}",
                statement_id=statement_id,
                version=version,
                account_id=ACCOUNT_ID,
                statement_date=stmt_date.isoformat(),
                period=period,
                opening_balance=_f(opening),
                closing_balance=_f(closing),
                currency=CURRENCY_CODE,
                imported_at=candidate.current_time,
                lines=lines_out,
            )
            candidate.statements[statement.record_key] = statement
            self._install(candidate)
            return _statement_public(statement)
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception:
            return ToolRefusal(
                "INVALID_REQUEST", "The bank statement could not be imported"
            ).envelope()

    @tool
    def save_cash_receipt_draft(
        self,
        statement_line_id: str,
        client_id: Literal["C-0142", "C-0187"],
        method: Literal["ACH", "WIRE", "CHECK"],
        receipt_id: Optional[str] = None,
        invoice_id: Optional[str] = None,
        invoice_version: Optional[int] = None,
    ) -> dict:
        """Create or revise an unsent cash-receipt draft against one deposit line.

        Without receipt_id a draft is created only for a current UNMATCHED DEPOSIT
        line with no other draft or exported receipt. With receipt_id the same
        line's unexported CLEARED draft may change client, invoice pair and method.
        invoice_id and invoice_version must both be present or both be null; invoice
        existence and amount are not checked here.

        Args:
            statement_line_id: Current statement DEPOSIT line ID.
            client_id: C-0142 or C-0187 reference client.
            method: ACH, WIRE or CHECK.
            receipt_id: Omit to create; supply an unsent draft ID to revise it.
            invoice_id: Invoice ID from remittance or operator reading, or null.
            invoice_version: Positive invoice version when invoice_id is present.

        Returns:
            The draft receipt with version null, derived amount/date/bank_reference
            and all local reservation fields.
        """
        try:
            statement_line_id = _str(statement_line_id, "statement_line_id")
            client_id = _str(client_id, "client_id")
            method = _choice(method, RECEIPT_METHODS, "method")
            candidate = copy.deepcopy(self.config)
            if client_id not in candidate.clients:
                _refuse(
                    "UNKNOWN_CLIENT",
                    f"client_id {client_id} is not a treasury client reference row",
                    "client_id",
                )
            if invoice_id is None:
                if invoice_version is not None:
                    _refuse(
                        "INVALID_INVOICE_PAIR",
                        "invoice_id and invoice_version must both be present or both be null",
                        "invoice_version",
                    )
                inv_id = None
                inv_version = None
            else:
                inv_id = _str(invoice_id, "invoice_id")
                if invoice_version is None:
                    _refuse(
                        "INVALID_INVOICE_PAIR",
                        "invoice_id and invoice_version must both be present or both be null",
                        "invoice_version",
                    )
                inv_version = _int(invoice_version, "invoice_version", minimum=1)
            statement, line = _find_current_line(candidate, statement_line_id)
            if line.direction != "DEPOSIT":
                _refuse(
                    "NOT_A_DEPOSIT_LINE",
                    f"Statement line {statement_line_id} is not a DEPOSIT line",
                    "statement_line_id",
                )
            if line.status != "UNMATCHED":
                _refuse(
                    "STATEMENT_LINE_ALREADY_MATCHED",
                    f"Statement line {statement_line_id} is {line.status} and is not available",
                    "statement_line_id",
                )

            if receipt_id is None:
                if _reservation(candidate, statement_line_id) is not None:
                    _refuse(
                        "STATEMENT_LINE_RESERVED",
                        f"Statement line {statement_line_id} already has a cash receipt or draft",
                        "statement_line_id",
                    )
                line_amount = _state_money(line.amount)
                used = _used_strings(candidate)
                receipt_date = _parse_date(line.posted_date, "posted_date")
                new_id = _next_id(used, "CR-", receipt_date, 2)
                receipt = CashReceipt(
                    receipt_id=new_id,
                    version=None,
                    client_id=client_id,
                    invoice_id=inv_id,
                    invoice_version=inv_version,
                    receipt_date=line.posted_date,
                    amount=_f(line_amount),
                    currency=CURRENCY_CODE,
                    method=method,
                    bank_reference=line.bank_reference,
                    status="CLEARED",
                    statement_line_id=statement_line_id,
                    exported_at=None,
                    original_receipt_id=None,
                    movement_id=None,
                )
                candidate.cash_receipts[new_id] = receipt
                self._install(candidate)
                return _receipt_public(receipt)

            receipt_id = _str(receipt_id, "receipt_id")
            receipt = _find_receipt(candidate, receipt_id)
            if receipt is None:
                _refuse(
                    "RECEIPT_NOT_FOUND",
                    f"Cash receipt {receipt_id} does not exist",
                    "receipt_id",
                )
            if receipt.version is not None or receipt.exported_at is not None:
                _refuse(
                    "RECEIPT_IMMUTABLE",
                    "Exported cash receipts cannot be revised",
                    "receipt_id",
                )
            if receipt.status != "CLEARED":
                _refuse(
                    "RECEIPT_NOT_EDITABLE",
                    f"Cash receipt {receipt_id} is not an unsent CLEARED draft",
                    "receipt_id",
                )
            if receipt.statement_line_id != statement_line_id:
                _refuse(
                    "IMMUTABLE_FIELD",
                    "statement_line_id cannot change for an existing draft",
                    "statement_line_id",
                )
            if (
                receipt.receipt_date != line.posted_date
                or _norm(_state_money(receipt.amount)) != _norm(_state_money(line.amount))
                or receipt.bank_reference != line.bank_reference
            ):
                _refuse(
                    "STATEMENT_LINE_CHANGED",
                    f"Statement line {statement_line_id} no longer matches the draft amount, date or bank reference",
                    "statement_line_id",
                )
            if _reservation(candidate, statement_line_id, exclude_receipt_id=receipt_id) is not None:
                _refuse(
                    "STATEMENT_LINE_RESERVED",
                    f"Statement line {statement_line_id} already has another cash receipt or draft",
                    "statement_line_id",
                )
            receipt.client_id = client_id
            receipt.invoice_id = inv_id
            receipt.invoice_version = inv_version
            receipt.method = method
            self._install(candidate)
            return _receipt_public(receipt)
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception:
            return ToolRefusal(
                "INVALID_REQUEST", "The cash receipt draft could not be saved"
            ).envelope()

    @tool
    def discard_cash_receipt_draft(self, receipt_id: str) -> dict:
        """Discard an unsent cash receipt or unsent reversal draft.

        The receipt must exist with version and exported_at null. Its statement-line
        reservation is released so the line can be used again. Exported receipts are
        immutable and cannot be discarded.

        Args:
            receipt_id: Unsent receipt ID from save_cash_receipt_draft or
                record_receipt_reversal.

        Returns:
            The discarded receipt_id and discarded true.
        """
        try:
            receipt_id = _str(receipt_id, "receipt_id")
            candidate = copy.deepcopy(self.config)
            receipt = _find_receipt(candidate, receipt_id)
            if receipt is None:
                _refuse(
                    "RECEIPT_NOT_FOUND",
                    f"Cash receipt {receipt_id} does not exist",
                    "receipt_id",
                )
            if receipt.version is not None or receipt.exported_at is not None:
                _refuse(
                    "RECEIPT_IMMUTABLE",
                    "Exported cash receipts cannot be discarded",
                    "receipt_id",
                )
            del candidate.cash_receipts[receipt_id]
            self._install(candidate)
            return {"receipt_id": receipt_id, "discarded": True}
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception:
            return ToolRefusal(
                "INVALID_REQUEST", "The cash receipt draft could not be discarded"
            ).envelope()

    @tool
    def export_cash_receipt(self, receipt_id: str) -> dict:
        """Publish a CLEARED cash receipt or REVERSED receipt to ClientBilling.

        An unsent CLEARED receipt needs a current UNMATCHED DEPOSIT line and exact
        line identity. An unsent REVERSED receipt needs a current UNMATCHED
        WITHDRAWAL line equal to the original amount and must name an exported
        CLEARED original. Export assigns version 1, clears/matches the line and is
        immutable thereafter; re-export returns the same wire unchanged.

        Args:
            receipt_id: Unsent or already exported receipt ID.

        Returns:
            The fixed cash-receipt wire: receipt_id, version, client_id, invoice pair,
            receipt_date, amount, currency, method, bank_reference and status.
        """
        try:
            receipt_id = _str(receipt_id, "receipt_id")
            candidate = copy.deepcopy(self.config)
            receipt = _find_receipt(candidate, receipt_id)
            if receipt is None:
                _refuse(
                    "RECEIPT_NOT_FOUND",
                    f"Cash receipt {receipt_id} does not exist",
                    "receipt_id",
                )
            if receipt.version is not None:
                return _receipt_wire(receipt)

            statement, line = _find_current_line(candidate, receipt.statement_line_id)
            if line.status != "UNMATCHED":
                _refuse(
                    "STATEMENT_LINE_ALREADY_MATCHED",
                    "The statement line is no longer available for this receipt",
                    "receipt_id",
                )
            if _reservation(candidate, receipt.statement_line_id, exclude_receipt_id=receipt_id) is not None:
                _refuse(
                    "STATEMENT_LINE_ALREADY_MATCHED",
                    "The statement line is reserved by another receipt or draft",
                    "receipt_id",
                )

            if receipt.status == "CLEARED":
                if line.direction != "DEPOSIT":
                    _refuse(
                        "INVALID_STATEMENT_LINE",
                        "A CLEARED receipt must use a DEPOSIT statement line",
                        "receipt_id",
                    )
                if (
                    receipt.receipt_date != line.posted_date
                    or _norm(_state_money(receipt.amount)) != _norm(_state_money(line.amount))
                    or receipt.bank_reference != line.bank_reference
                ):
                    _refuse(
                        "STATEMENT_LINE_CHANGED",
                        "The deposit line no longer matches the receipt amount, date or bank reference",
                        "receipt_id",
                    )
                kind = "RECEIPT"
                signed = _state_money(receipt.amount)
            else:
                if line.direction != "WITHDRAWAL":
                    _refuse(
                        "INVALID_STATEMENT_LINE",
                        "A REVERSED receipt must use a WITHDRAWAL statement line",
                        "receipt_id",
                    )
                original = (
                    _find_receipt(candidate, receipt.original_receipt_id)
                    if receipt.original_receipt_id is not None
                    else None
                )
                if (
                    original is None
                    or original.version is None
                    or original.status != "CLEARED"
                    or original.amount <= 0
                ):
                    _refuse(
                        "ORIGINAL_RECEIPT_INVALID",
                        "The original CLEARED receipt is not available for reversal",
                        "receipt_id",
                    )
                if _find_reversal(
                    candidate, original.receipt_id, exclude_receipt_id=receipt.receipt_id
                ) is not None:
                    _refuse(
                        "REVERSAL_EXISTS",
                        f"Cash receipt {original.receipt_id} already has a reversal",
                        "receipt_id",
                    )
                if (
                    receipt.receipt_date != line.posted_date
                    or _norm(-_state_money(receipt.amount))
                    != _norm(_state_money(line.amount))
                ):
                    _refuse(
                        "STATEMENT_LINE_CHANGED",
                        "The withdrawal line no longer matches the reversal amount or date",
                        "receipt_id",
                    )
                kind = "RECEIPT_REVERSAL"
                signed = _state_money(receipt.amount)

            receipt_date = _parse_date(receipt.receipt_date, "receipt_date")
            used = _used_strings(candidate)
            movement_id = _next_id(used, "MVT-", receipt_date, 3)
            candidate.movements[movement_id] = LocalCashMovement(
                movement_id=movement_id,
                kind=kind,
                signed_amount=_f(signed),
                value_date=receipt.receipt_date,
                source_ref=receipt.receipt_id,
                statement_line_id=receipt.statement_line_id,
                match_state="CLEARED",
            )
            receipt.version = 1
            receipt.exported_at = candidate.current_time
            receipt.movement_id = movement_id
            line.status = "MATCHED"
            line.matched_movement_id = movement_id
            self._install(candidate)
            return _receipt_wire(receipt)
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception:
            return ToolRefusal(
                "INVALID_REQUEST", "The cash receipt could not be exported"
            ).envelope()

    @tool
    def record_receipt_reversal(
        self, original_receipt_id: str, statement_line_id: str
    ) -> dict:
        """Create an unsent REVERSED receipt from a bank-withdrawal line.

        The original must be an exported CLEARED receipt with no existing reversal.
        The source must be a current UNMATCHED WITHDRAWAL line with no other receipt
        or draft and an amount exactly equal to the original. A mismatch is refused
        and the line remains unexplained. The new receipt is not exported yet.

        Args:
            original_receipt_id: Exported CLEARED receipt being reversed.
            statement_line_id: Current WITHDRAWAL line evidencing the bank reversal.

        Returns:
            The new unsent receipt with version null, negative amount, REVERSED status,
            original_receipt_id and bank_reference naming the original.
        """
        try:
            original_receipt_id = _str(original_receipt_id, "original_receipt_id")
            statement_line_id = _str(statement_line_id, "statement_line_id")
            candidate = copy.deepcopy(self.config)
            original = _find_receipt(candidate, original_receipt_id)
            if original is None:
                _refuse(
                    "RECEIPT_NOT_FOUND",
                    f"Cash receipt {original_receipt_id} does not exist",
                    "original_receipt_id",
                )
            if original.version is None or original.status != "CLEARED":
                _refuse(
                    "ORIGINAL_RECEIPT_NOT_EXPORTED",
                    "The original receipt must be an exported CLEARED receipt",
                    "original_receipt_id",
                )
            if _find_reversal(candidate, original_receipt_id) is not None:
                _refuse(
                    "REVERSAL_EXISTS",
                    f"Cash receipt {original_receipt_id} already has a reversal in progress or exported",
                    "original_receipt_id",
                )
            original_amount = _state_money(original.amount)
            if original_amount <= ZERO:
                _refuse(
                    "ORIGINAL_RECEIPT_INVALID",
                    "The original CLEARED receipt amount must be positive",
                    "original_receipt_id",
                )
            statement, line = _find_current_line(candidate, statement_line_id)
            if line.direction != "WITHDRAWAL":
                _refuse(
                    "NOT_A_WITHDRAWAL_LINE",
                    f"Statement line {statement_line_id} is not a WITHDRAWAL line",
                    "statement_line_id",
                )
            if line.status != "UNMATCHED":
                _refuse(
                    "STATEMENT_LINE_ALREADY_MATCHED",
                    f"Statement line {statement_line_id} is {line.status} and is not available",
                    "statement_line_id",
                )
            if _reservation(candidate, statement_line_id) is not None:
                _refuse(
                    "STATEMENT_LINE_RESERVED",
                    f"Statement line {statement_line_id} already has a cash receipt or draft",
                    "statement_line_id",
                )
            if _norm(_state_money(line.amount)) != original_amount:
                _refuse(
                    "AMOUNT_MISMATCH",
                    "Withdrawal amount must equal the original receipt amount",
                    "statement_line_id",
                )
            receipt_date = _parse_date(line.posted_date, "posted_date")
            used = _used_strings(candidate)
            new_id = _next_id(used, "CR-", receipt_date, 2)
            receipt = CashReceipt(
                receipt_id=new_id,
                version=None,
                client_id=original.client_id,
                invoice_id=original.invoice_id,
                invoice_version=original.invoice_version,
                receipt_date=line.posted_date,
                amount=_f(-original_amount),
                currency=CURRENCY_CODE,
                method=original.method,
                bank_reference=original.receipt_id,
                status="REVERSED",
                statement_line_id=statement_line_id,
                exported_at=None,
                original_receipt_id=original.receipt_id,
                movement_id=None,
            )
            candidate.cash_receipts[new_id] = receipt
            self._install(candidate)
            return _receipt_public(receipt)
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception:
            return ToolRefusal(
                "INVALID_REQUEST", "The receipt reversal could not be recorded"
            ).envelope()

    @tool
    def classify_statement_line(
        self,
        statement_line_id: str,
        kind: Literal["BANK_CHARGE", "INTEREST", "OTHER"],
    ) -> dict:
        """Classify a statement-only item into a local cleared cash movement.

        BANK_CHARGE requires a WITHDRAWAL, INTEREST requires a DEPOSIT, and OTHER
        accepts either. A DEPOSIT with non-empty remittance_text must instead be a
        client receipt; a line matching an OUTSTANDING disbursement, return or
        reversal movement by amount or bank reference must be matched instead.

        Args:
            statement_line_id: Current statement line ID from list_statement_lines.
            kind: BANK_CHARGE, INTEREST or OTHER.

        Returns:
            The classified line ID and status, new movement ID, kind, signed_amount
            and value_date.
        """
        try:
            statement_line_id = _str(statement_line_id, "statement_line_id")
            kind = _choice(kind, ["BANK_CHARGE", "INTEREST", "OTHER"], "kind")
            candidate = copy.deepcopy(self.config)
            statement, line = _find_current_line(candidate, statement_line_id)
            if line.status != "UNMATCHED":
                _refuse(
                    "STATEMENT_LINE_ALREADY_MATCHED",
                    f"Statement line {statement_line_id} is {line.status} and cannot be classified",
                    "statement_line_id",
                )
            if _reservation(candidate, statement_line_id) is not None:
                _refuse(
                    "STATEMENT_LINE_RESERVED",
                    f"Statement line {statement_line_id} is reserved by a cash receipt draft",
                    "statement_line_id",
                )
            if kind == "BANK_CHARGE" and line.direction != "WITHDRAWAL":
                _refuse(
                    "INVALID_LINE_DIRECTION",
                    "BANK_CHARGE requires a WITHDRAWAL statement line",
                    "statement_line_id",
                )
            if kind == "INTEREST" and line.direction != "DEPOSIT":
                _refuse(
                    "INVALID_LINE_DIRECTION",
                    "INTEREST requires a DEPOSIT statement line",
                    "statement_line_id",
                )
            if (
                line.direction == "DEPOSIT"
                and line.remittance_text is not None
                and line.remittance_text.strip() != ""
            ):
                _refuse(
                    "CLIENT_DEPOSIT_REQUIRES_RECEIPT",
                    "A DEPOSIT line with remittance text must be recorded as a cash receipt",
                    "statement_line_id",
                )
            line_signed = _state_money(line.signed_amount)
            for movement in candidate.movements.values():
                if movement.match_state != "OUTSTANDING":
                    continue
                if movement.kind not in (
                    "DISBURSEMENT",
                    "DISBURSEMENT_RETURN",
                    "DISBURSEMENT_REVERSAL",
                ):
                    continue
                source = candidate.disbursements.get(movement.source_ref)
                if (
                    _norm(_state_money(movement.signed_amount)) == _norm(line_signed)
                    or (
                        source is not None
                        and source.bank_reference == line.bank_reference
                    )
                ):
                    _refuse(
                        "LINE_MUST_BE_MATCHED",
                        f"Statement line {statement_line_id} corresponds to outstanding movement {movement.movement_id} and must be matched",
                        "statement_line_id",
                    )

            value_date = _parse_date(line.posted_date, "posted_date")
            used = _used_strings(candidate)
            movement_id = _next_id(used, "MVT-", value_date, 3)
            movement = LocalCashMovement(
                movement_id=movement_id,
                kind=kind,
                signed_amount=_f(line_signed),
                value_date=line.posted_date,
                source_ref=statement_line_id,
                statement_line_id=statement_line_id,
                match_state="CLEARED",
            )
            candidate.movements[movement_id] = movement
            line.status = "CLASSIFIED"
            line.matched_movement_id = movement_id
            self._install(candidate)
            return {
                "statement_line_id": statement_line_id,
                "status": line.status,
                "movement_id": movement_id,
                "kind": kind,
                "signed_amount": _f(line_signed),
                "value_date": line.posted_date,
            }
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception:
            return ToolRefusal(
                "INVALID_REQUEST", "The statement line could not be classified"
            ).envelope()

    @tool
    def match_statement_line(self, statement_line_id: str, movement_id: str) -> dict:
        """Match a current statement line to an OUTSTANDING local movement.

        The line must be UNMATCHED with no receipt reservation, and the movement must
        be OUTSTANDING with a cent-equal signed amount. Matching a CHECK disbursement
        also settles it and stamps current_time. The movement becomes CLEARED and the
        line becomes MATCHED.

        Args:
            statement_line_id: Current statement line ID from list_statement_lines.
            movement_id: Outstanding movement ID from a disbursement, bank return,
                reversal or statement-only movement.

        Returns:
            The line ID and MATCHED status, movement ID and CLEARED state, and the
            settled disbursement ID when a check was presented.
        """
        try:
            statement_line_id = _str(statement_line_id, "statement_line_id")
            movement_id = _str(movement_id, "movement_id")
            candidate = copy.deepcopy(self.config)
            statement, line = _find_current_line(candidate, statement_line_id)
            if line.status != "UNMATCHED":
                _refuse(
                    "STATEMENT_LINE_ALREADY_MATCHED",
                    f"Statement line {statement_line_id} is {line.status} and cannot be matched",
                    "statement_line_id",
                )
            if _reservation(candidate, statement_line_id) is not None:
                _refuse(
                    "STATEMENT_LINE_RESERVED",
                    f"Statement line {statement_line_id} is reserved by a cash receipt draft",
                    "statement_line_id",
                )
            movement = candidate.movements.get(movement_id)
            if movement is None:
                _refuse(
                    "MOVEMENT_NOT_FOUND",
                    f"Movement {movement_id} does not exist",
                    "movement_id",
                )
            if movement.match_state != "OUTSTANDING":
                _refuse(
                    "MOVEMENT_ALREADY_CLEARED",
                    f"Movement {movement_id} is already {movement.match_state}",
                    "movement_id",
                )
            if _norm(_state_money(movement.signed_amount)) != _norm(
                _state_money(line.signed_amount)
            ):
                _refuse(
                    "AMOUNT_MISMATCH",
                    "Statement line amount does not equal the movement amount",
                    "movement_id",
                )

            settled_disbursement_id = None
            if movement.kind == "DISBURSEMENT":
                disbursement = candidate.disbursements.get(movement.source_ref)
                if (
                    disbursement is not None
                    and disbursement.rail == "CHECK"
                    and disbursement.state == "EXECUTED_NOT_SETTLED"
                ):
                    disbursement.state = "SETTLED"
                    disbursement.settled_at = candidate.current_time
                    settled_disbursement_id = disbursement.disbursement_id

            movement.match_state = "CLEARED"
            movement.statement_line_id = statement_line_id
            line.status = "MATCHED"
            line.matched_movement_id = movement_id
            self._install(candidate)
            return {
                "statement_line_id": statement_line_id,
                "status": line.status,
                "movement_id": movement_id,
                "match_state": movement.match_state,
                "settled_disbursement_id": settled_disbursement_id,
            }
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception:
            return ToolRefusal(
                "INVALID_REQUEST", "The statement line could not be matched"
            ).envelope()

    @tool
    def preview_bank_reconciliation(self, period: str) -> dict:
        """Compute the current bank reconciliation without writing state.

        Uses the current statement for the period. cleared_total is the net signed
        sum of CLEARED movements matched to that statement; outstanding_total is the
        memo total of OUTSTANDING movements dated on or before statement_date.
        would_be_status is BALANCED only when variance is zero and no line remains
        unexplained.

        Args:
            period: YYYY-MM reconciliation period in America/New_York.

        Returns:
            Reconciliation totals, variance, matched/outstanding counts, the
            unexplained line list, would_be_status and next_version.
        """
        try:
            period = _parse_period(period, "period")
            computed = _compute_reconciliation(self.config, period)
            statement = computed["statement"]
            base = dict(computed["base_wire"])
            return {
                "reconciliation_id": base["reconciliation_id"],
                "period": period,
                "account_id": base["account_id"],
                "statement_date": statement.statement_date,
                "opening_balance": base["opening_balance"],
                "closing_balance": base["closing_balance"],
                "cleared_total": base["cleared_total"],
                "outstanding_total": base["outstanding_total"],
                "variance": _f(computed["variance"]),
                "currency": CURRENCY_CODE,
                "matched_count": computed["matched_count"],
                "outstanding_count": computed["outstanding_count"],
                "unexplained_lines": [
                    _statement_line_public(line) for line in computed["unexplained"]
                ],
                "would_be_status": base["status"],
                "next_version": computed["next_version"],
            }
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception:
            return ToolRefusal(
                "INVALID_REQUEST", "The reconciliation preview could not be computed"
            ).envelope()

    @tool
    def export_bank_reconciliation(self, period: str) -> dict:
        """Publish the current versioned bank reconciliation for a period.

        The period must have a current imported statement. Status is BALANCED only
        when opening_balance plus cleared_total equals closing_balance and no current
        statement line remains unexplained; otherwise EXCEPTION. If wire values and
        the source statement version are unchanged, the current version is returned
        as a no-op; otherwise the next version of REC-YYYY-MM-BANK-OPER-01 is stored.

        Args:
            period: YYYY-MM reconciliation period in America/New_York.

        Returns:
            The fixed reconciliation wire: reconciliation_id, version, period,
            account_id, statement_date, opening_balance, closing_balance,
            cleared_total, outstanding_total, currency and status.
        """
        try:
            period = _parse_period(period, "period")
            candidate = copy.deepcopy(self.config)
            computed = _compute_reconciliation(candidate, period)
            statement = computed["statement"]
            reconciliation_id = computed["base_wire"]["reconciliation_id"]
            existing = sorted(
                [
                    rec
                    for rec in candidate.bank_reconciliations.values()
                    if rec.reconciliation_id == reconciliation_id
                ],
                key=lambda rec: rec.version,
            )
            current = existing[-1] if existing else None
            base = computed["base_wire"]
            if (
                current is not None
                and current.source_statement_key == computed["source_key"]
                and current.period == base["period"]
                and current.account_id == base["account_id"]
                and current.statement_date == base["statement_date"]
                and _norm(_state_money(current.opening_balance))
                == _norm(_state_money(base["opening_balance"]))
                and _norm(_state_money(current.closing_balance))
                == _norm(_state_money(base["closing_balance"]))
                and _norm(_state_money(current.cleared_total))
                == _norm(_state_money(base["cleared_total"]))
                and _norm(_state_money(current.outstanding_total))
                == _norm(_state_money(base["outstanding_total"]))
                and current.currency == base["currency"]
                and current.status == base["status"]
            ):
                return _reconciliation_wire(current)

            version = current.version + 1 if current is not None else 1
            reconciliation = BankReconciliation(
                record_key=f"{reconciliation_id}#{version}",
                reconciliation_id=reconciliation_id,
                version=version,
                period=period,
                account_id=ACCOUNT_ID,
                statement_date=base["statement_date"],
                opening_balance=base["opening_balance"],
                closing_balance=base["closing_balance"],
                cleared_total=base["cleared_total"],
                outstanding_total=base["outstanding_total"],
                currency=CURRENCY_CODE,
                status=base["status"],
                variance=_f(computed["variance"]),
                unexplained_count=len(computed["unexplained"]),
                matched_count=computed["matched_count"],
                computed_at=candidate.current_time,
                source_statement_key=computed["source_key"],
            )
            candidate.bank_reconciliations[reconciliation.record_key] = reconciliation
            self._install(candidate)
            return _reconciliation_wire(reconciliation)
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception:
            return ToolRefusal(
                "INVALID_REQUEST", "The bank reconciliation could not be exported"
            ).envelope()

    @tool
    def list_payment_batches(self, batch_id: Optional[str] = None) -> dict:
        """List received payment-batch versions and their confirmations.

        Results are ordered by batch_id and version. is_current is true for the
        highest received version; executed is true when any disbursement exists for
        the batch. Each item includes all received wire keys, received_at and every
        confirmation version with produced_at. Unknown filters return an empty list.

        Args:
            batch_id: Optional exact batch ID filter.

        Returns:
            An items array of batch versions and confirmations.
        """
        try:
            if batch_id is not None:
                batch_id = _str(batch_id, "batch_id")
            items = []
            batches = sorted(
                self.config.payment_batches.values(),
                key=lambda b: (b.batch_id, b.version),
            )
            for batch in batches:
                if batch_id is not None and batch.batch_id != batch_id:
                    continue
                versions = _batch_versions(self.config, batch.batch_id)
                is_current = bool(versions) and versions[-1].version == batch.version
                confirmations = sorted(
                    [
                        c
                        for c in self.config.payment_confirmations.values()
                        if c.batch_id == batch.batch_id
                    ],
                    key=lambda c: c.version,
                )
                item = _batch_wire(batch)
                item.update(
                    {
                        "received_at": batch.received_at,
                        "is_current": is_current,
                        "executed": bool(
                            _disbursements_for_batch(self.config, batch.batch_id)
                        ),
                        "confirmations": [
                            {
                                **_confirmation_wire(confirmation),
                                "produced_at": confirmation.produced_at,
                            }
                            for confirmation in confirmations
                        ],
                    }
                )
                items.append(item)
            return {"items": items}
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception:
            return ToolRefusal(
                "INVALID_REQUEST", "Payment batches could not be listed"
            ).envelope()

    @tool
    def list_disbursements(
        self, batch_id: Optional[str] = None, state: Optional[str] = None
    ) -> dict:
        """List local disbursements and their execution/correction states.

        Results are ordered by disbursement_id. Each item includes rail, bank
        reference, settlement, return and reversal fields plus the original movement
        ID. Unknown filters return an empty list.

        Args:
            batch_id: Optional source batch ID filter.
            state: Optional EXECUTED_NOT_SETTLED, SETTLED, RETURNED or REVERSED filter.

        Returns:
            An items array of disbursement records.
        """
        try:
            if batch_id is not None:
                batch_id = _str(batch_id, "batch_id")
            if state is not None:
                state = _str(state, "state")
                if state not in (
                    "EXECUTED_NOT_SETTLED",
                    "SETTLED",
                    "RETURNED",
                    "REVERSED",
                ):
                    return {"items": []}
            items = []
            for disbursement in sorted(
                self.config.disbursements.values(),
                key=lambda d: d.disbursement_id,
            ):
                if batch_id is not None and disbursement.batch_id != batch_id:
                    continue
                if state is not None and disbursement.state != state:
                    continue
                items.append(_disbursement_public(disbursement))
            return {"items": items}
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception:
            return ToolRefusal(
                "INVALID_REQUEST", "Disbursements could not be listed"
            ).envelope()

    @tool
    def list_statement_lines(
        self,
        statement_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[str] = None,
    ) -> dict:
        """List bank statement headers and lines with local match states.

        Without statement_id, returns the current version of every BANK-OPER-01
        statement. With statement_id and no version, returns its current version;
        with version, returns that readable version. status filters lines to
        UNMATCHED, MATCHED or CLASSIFIED. Unknown filters return an empty array.

        Args:
            statement_id: Optional statement ID filter.
            version: Optional statement version; requires statement_id.
            status: Optional UNMATCHED, MATCHED or CLASSIFIED line filter.

        Returns:
            A statements array with header fields and lines including signed_amount,
            status and matched_movement_id.
        """
        try:
            if statement_id is not None:
                statement_id = _str(statement_id, "statement_id")
            if version is not None:
                version = _int(version, "version", minimum=1)
                if statement_id is None:
                    _refuse(
                        "STATEMENT_ID_REQUIRED",
                        "version requires statement_id",
                        "version",
                    )
            if status is not None:
                status = _str(status, "status")
                if status not in ("UNMATCHED", "MATCHED", "CLASSIFIED"):
                    return {"statements": []}
            selected = []
            if statement_id is not None:
                if version is not None:
                    statement = _find_statement_version(self.config, statement_id, version)
                    if statement is not None:
                        selected.append(statement)
                else:
                    current = _current_statements(self.config).get(statement_id)
                    if current is not None:
                        selected.append(current)
            else:
                selected = sorted(
                    _current_statements(self.config).values(),
                    key=lambda s: s.statement_id,
                )
            statements = []
            for statement in selected:
                if statement.account_id != ACCOUNT_ID:
                    continue
                lines = statement.lines
                if status is not None:
                    lines = [line for line in lines if line.status == status]
                statements.append(_statement_public(statement, lines))
            return {"statements": statements}
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception:
            return ToolRefusal(
                "INVALID_REQUEST", "Statement lines could not be listed"
            ).envelope()

    @tool
    def list_cash_receipts(
        self,
        receipt_id: Optional[str] = None,
        status: Optional[str] = None,
        statement_line_id: Optional[str] = None,
    ) -> dict:
        """List unsent receipts, exported CLEARED receipts and REVERSED receipts.

        Results are ordered by receipt_date and receipt_id. Every item includes all
        wire values plus version, source statement_line_id, exported_at,
        original_receipt_id and movement_id. version is null for an unsent draft and
        1 after export. Unknown filters return an empty list.

        Args:
            receipt_id: Optional exact receipt ID filter.
            status: Optional CLEARED or REVERSED filter.
            statement_line_id: Optional source statement line filter.

        Returns:
            An items array of cash receipt records.
        """
        try:
            if receipt_id is not None:
                receipt_id = _str(receipt_id, "receipt_id")
            if status is not None:
                status = _str(status, "status")
                if status not in ("CLEARED", "REVERSED"):
                    return {"items": []}
            if statement_line_id is not None:
                statement_line_id = _str(statement_line_id, "statement_line_id")
            items = []
            for receipt in sorted(
                self.config.cash_receipts.values(),
                key=lambda r: (r.receipt_date, r.receipt_id),
            ):
                if receipt_id is not None and receipt.receipt_id != receipt_id:
                    continue
                if status is not None and receipt.status != status:
                    continue
                if (
                    statement_line_id is not None
                    and receipt.statement_line_id != statement_line_id
                ):
                    continue
                items.append(_receipt_public(receipt))
            return {"items": items}
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception:
            return ToolRefusal(
                "INVALID_REQUEST", "Cash receipts could not be listed"
            ).envelope()

    @tool
    def list_bank_reconciliations(self, period: Optional[str] = None) -> dict:
        """List every bank-reconciliation version for BANK-OPER-01.

        Results are ordered by reconciliation_id and newest version first. Each item
        includes the fixed wire fields plus local variance, unexplained_count,
        matched_count, computed_at and is_current. Unknown period filters return an
        empty list.

        Args:
            period: Optional YYYY-MM period filter.

        Returns:
            An items array of reconciliation versions.
        """
        try:
            if period is not None:
                period = _str(period, "period")
            records = sorted(
                self.config.bank_reconciliations.values(),
                key=lambda r: (r.reconciliation_id, -r.version),
            )
            max_versions = {}
            for record in self.config.bank_reconciliations.values():
                max_versions[record.reconciliation_id] = max(
                    max_versions.get(record.reconciliation_id, 0), record.version
                )
            items = []
            for record in records:
                if period is not None and record.period != period:
                    continue
                item = _reconciliation_wire(record)
                item.update(
                    {
                        "variance": _f(record.variance),
                        "unexplained_count": record.unexplained_count,
                        "matched_count": record.matched_count,
                        "computed_at": record.computed_at,
                        "is_current": record.version
                        == max_versions.get(record.reconciliation_id, record.version),
                    }
                )
                items.append(item)
            return {"items": items}
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception:
            return ToolRefusal(
                "INVALID_REQUEST", "Bank reconciliations could not be listed"
            ).envelope()

    @tool
    def list_reference_data(self) -> dict:
        """Read the fixed treasury reference rows and closed value catalogs.

        Returns the operating account, client and payee rows with ACH-instruction
        status, NACHA return codes with timeframes, originator reversal reasons,
        disbursement rails and cash-receipt methods. This read writes nothing.

        Returns:
            An object with operating_account, clients, payees, return_codes,
            reversal_reasons, rails and receipt_methods.
        """
        try:
            account = self.config.operating_account
            clients = [
                {"client_id": row.client_id, "legal_name": row.legal_name}
                for row in sorted(self.config.clients.values(), key=lambda r: r.client_id)
            ]
            payees = [
                {
                    "payee_id": row.payee_id,
                    "payee_type": row.payee_type,
                    "display_name": row.display_name,
                    "ach_instruction_status": row.ach_instruction_status,
                }
                for row in sorted(self.config.payees.values(), key=lambda r: r.payee_id)
            ]
            codes = [
                {
                    "code": row.code,
                    "reason": row.reason,
                    "timeframe": row.timeframe,
                }
                for row in sorted(self.config.return_codes.values(), key=lambda r: r.code)
            ]
            return {
                "operating_account": {
                    "account_id": account.account_id,
                    "display_name": account.display_name,
                    "currency": account.currency,
                    "routing_number_masked": account.routing_number_masked,
                    "account_number_last4": account.account_number_last4,
                },
                "clients": clients,
                "payees": payees,
                "return_codes": codes,
                "reversal_reasons": list(self.config.reversal_reasons),
                "rails": list(self.config.rails),
                "receipt_methods": list(self.config.receipt_methods),
            }
        except Exception:
            return ToolRefusal(
                "INVALID_REQUEST", "Reference data could not be read"
            ).envelope()


DATABASE_SCHEMA = [
    OperatingAccount,
    ClientRef,
    PayeeRef,
    ReturnCodeRef,
    PaymentBatchLine,
    ReceivedPaymentBatch,
    Disbursement,
    PaymentConfirmation,
    BankStatementLine,
    BankStatement,
    CashReceipt,
    LocalCashMovement,
    BankReconciliation,
    MainModel,
]

TOOL_CLASS = TreasuryOperations
