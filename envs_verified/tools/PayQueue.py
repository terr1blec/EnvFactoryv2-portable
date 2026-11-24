"""PayQueue - the Maplewood household treasurer's scheduled-payment queue."""

from __future__ import annotations

import calendar
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

CURRENCY = "USD"
CADENCES = ["MONTHLY", "ONE_TIME"]
INSTRUCTION_STATUSES = ["ACTIVE", "CANCELLED", "COMPLETED"]
PENDING_STATUSES = ["SCHEDULED", "RELEASED", "VOIDED"]
PAYMENT_STATUS = "RELEASED"
CANCEL_REASON_CODES = ["ENTERED_IN_ERROR", "PAID_ELSEWHERE", "BILLER_CHANGED", "HOUSEHOLD_REQUEST"]
VOID_REASON_CODES = ["PAID_ELSEWHERE", "BILL_DISPUTED", "BUDGET_HOLD", "ENTERED_IN_ERROR"]
RESCHEDULE_REASON_CODES = ["BILL_DUE_DATE_CHANGED", "FUNDING_TIMING", "HOUSEHOLD_REQUEST"]
CORRECTION_REASON_CODES = ["REVISED_BILL", "MISKEYED_AMOUNT", "BUDGET_ADJUSTMENT"]
SETTLEMENT_CONVENTION = (
    "effective_date = scheduled_date if a US business day else the next business day; "
    "settlement_date = the next US business day after effective_date; weekends and US federal "
    "holidays are not business days"
)
AMOUNT_PATTERN = r"^\d{1,9}\.\d{2}$"

Cadence = Literal["MONTHLY", "ONE_TIME"]
InstructionStatus = Literal["ACTIVE", "CANCELLED", "COMPLETED"]
PendingStatus = Literal["SCHEDULED", "RELEASED", "VOIDED"]
CancelReason = Literal["ENTERED_IN_ERROR", "PAID_ELSEWHERE", "BILLER_CHANGED", "HOUSEHOLD_REQUEST"]
VoidReason = Literal[
    "PAID_ELSEWHERE", "BILL_DISPUTED", "BUDGET_HOLD", "ENTERED_IN_ERROR", "BILLER_CHANGED", "HOUSEHOLD_REQUEST"
]
PendingVoidReason = Literal["PAID_ELSEWHERE", "BILL_DISPUTED", "BUDGET_HOLD", "ENTERED_IN_ERROR"]
RescheduleReason = Literal["BILL_DUE_DATE_CHANGED", "FUNDING_TIMING", "HOUSEHOLD_REQUEST"]
CorrectionReason = Literal["REVISED_BILL", "MISKEYED_AMOUNT", "BUDGET_ADJUSTMENT"]
EventType = Literal[
    "INSTRUCTION_CREATED",
    "PENDING_PAYMENT_SCHEDULED",
    "PENDING_PAYMENT_RESCHEDULED",
    "NEXT_AMOUNT_CORRECTED",
    "PENDING_PAYMENT_VOIDED",
    "PENDING_PAYMENT_RELEASED",
    "PAYMENT_RECORDED",
    "NEXT_CYCLE_SCHEDULED",
    "INSTRUCTION_CANCELLED",
]
EventValue = Optional[Union[str, int, bool]]


class _ToolError(Exception):
    """Internal refusal carrying the public error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None, **extra: object) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.extra = extra

    def payload(self) -> dict:
        error: Dict[str, object] = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        error.update(self.extra)
        return {"error": error}


def _require_text(value: object, field: str, non_blank: bool = False) -> str:
    if not isinstance(value, str):
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be a string", field)
    if non_blank and not value.strip():
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be a non-blank string", field)
    return value


def _optional_text(value: object, field: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be a string when supplied", field)
    return value


def _require_int(value: object, field: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be an integer", field)
    return value


def _require_bool(value: object, field: str) -> bool:
    if not isinstance(value, bool):
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be a boolean", field)
    return value


def _parse_date(value: object, field: str) -> date:
    if not isinstance(value, str):
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be a YYYY-MM-DD date string", field)
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be a valid YYYY-MM-DD calendar date", field) from None
    if parsed.isoformat() != value:
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be a zero-padded YYYY-MM-DD calendar date", field)
    return parsed


def _parse_amount(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise _ToolError("INVALID_ARGUMENT", f'{field} must be a USD decimal string such as "142.80"', field)
    if not re.fullmatch(r"\d{1,9}\.\d{2}", value):
        raise _ToolError(
            "INVALID_ARGUMENT",
            f'{field} must be a USD decimal string with exactly two fractional digits such as "142.80"',
            field,
        )
    if Decimal(value) <= 0:
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be greater than zero", field)
    return value


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    last_day = date(year, month, calendar.monthrange(year, month)[1])
    return last_day - timedelta(days=(last_day.weekday() - weekday) % 7)


def _is_dst_day(day: date) -> bool:
    start = _nth_weekday(day.year, 3, 6, 2)
    end = _nth_weekday(day.year, 11, 6, 1)
    return start <= day < end


def _chicago_local(instant: datetime) -> datetime:
    offset = timedelta(hours=-5) if _is_dst_day(instant.date()) else timedelta(hours=-6)
    return (instant + offset).replace(tzinfo=timezone(offset))


def _observed(day: date) -> date:
    if day.weekday() == 5:
        return day - timedelta(days=1)
    if day.weekday() == 6:
        return day + timedelta(days=1)
    return day


def _us_holidays(year: int) -> List[date]:
    fixed = [
        date(year, 1, 1),
        date(year, 6, 19),
        date(year, 7, 4),
        date(year, 11, 11),
        date(year, 12, 25),
    ]
    movable = [
        _nth_weekday(year, 1, 0, 3),
        _nth_weekday(year, 2, 0, 3),
        _last_weekday(year, 5, 0),
        _nth_weekday(year, 9, 0, 1),
        _nth_weekday(year, 10, 0, 2),
        _nth_weekday(year, 11, 3, 4),
    ]
    return [_observed(day) for day in fixed + movable]


def _is_business_day(day: date) -> bool:
    if day.weekday() >= 5:
        return False
    return day not in _us_holidays(day.year)


def _business_day_on_or_after(day: date) -> date:
    candidate = day
    for _ in range(15):
        if _is_business_day(candidate):
            return candidate
        candidate += timedelta(days=1)
    return candidate


def _next_business_day(day: date) -> date:
    return _business_day_on_or_after(day + timedelta(days=1))


def _anchor_date(year: int, month: int, anchor_day: int) -> date:
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(anchor_day, last_day))


def _event_order(event_reference: str) -> "tuple[int, int, str]":
    suffix = event_reference.rsplit("_", 1)[-1]
    if suffix.isdigit():
        return (0, int(suffix), event_reference)
    return (1, 0, event_reference)


def _shift_months(day: date, months: int, anchor_day: int) -> date:
    index = day.year * 12 + (day.month - 1) + months
    year, month_index = divmod(index, 12)
    return _anchor_date(year, month_index + 1, anchor_day)


class FundingAccount(BaseModel):
    """Read-only seeded catalog row of a funding account PayQueue may debit."""

    funding_account_reference: str
    label: str
    last4: str
    account_type: Literal["CHECKING", "SAVINGS", "CREDIT_CARD"]
    currency: Literal["USD"] = "USD"
    status: Literal["ACTIVE", "INACTIVE"]


class PayeeReferenceMirror(BaseModel):
    """Local mirror of the PayeeBook payee facts an instruction needs."""

    payee_reference: str
    biller_display_name: str
    biller_account_number: str
    default_funding_account_reference: str
    source_status: Literal["ACTIVE", "ARCHIVED"]
    recorded_at: str
    updated_at: str


class BillReferenceMirror(BaseModel):
    """Local mirror of the BillDesk bill facts used to set or correct an amount."""

    bill_reference: str
    payee_reference: str
    amount_due: str = Field(pattern=AMOUNT_PATTERN)
    due_date: str
    bill_date: str
    is_current_version: bool
    source_status: Literal["CURRENT", "SUPERSEDED", "VOIDED"]
    recorded_at: str
    updated_at: str


class PaymentInstruction(BaseModel):
    """The scheduled commitment tying one payee and funding account to a plan."""

    instruction_reference: str
    payee_reference: str
    funding_account_reference: str
    cadence: Cadence
    first_scheduled_date: str
    next_scheduled_date: Optional[str] = None
    next_amount: str = Field(pattern=AMOUNT_PATTERN)
    currency: Literal["USD"] = "USD"
    cited_bill_reference: Optional[str] = None
    status: InstructionStatus = "ACTIVE"
    revision: int = 1
    pending_payment_reference: Optional[str] = None
    released_payment_count: int = 0
    created_at: str
    updated_at: str
    cancelled_at: Optional[str] = None
    cancel_reason_code: Optional[CancelReason] = None
    cancel_note: Optional[str] = None


class PendingPayment(BaseModel):
    """The not-yet-released occurrence of an instruction."""

    pending_payment_reference: str
    instruction_reference: str
    sequence_number: int
    amount: str = Field(pattern=AMOUNT_PATTERN)
    currency: Literal["USD"] = "USD"
    scheduled_date: str
    status: PendingStatus = "SCHEDULED"
    cited_bill_reference: Optional[str] = None
    created_at: str
    updated_at: str
    released_at: Optional[str] = None
    payment_reference: Optional[str] = None
    voided_at: Optional[str] = None
    void_reason_code: Optional[VoidReason] = None
    void_note: Optional[str] = None


class Payment(BaseModel):
    """The released payment PayQueue hands to AccountLedger."""

    payment_reference: str
    pending_payment_reference: str
    instruction_reference: str
    payee_reference: str
    funding_account_reference: str
    amount: str = Field(pattern=AMOUNT_PATTERN)
    currency: Literal["USD"] = "USD"
    effective_date: str
    released_at: str
    released_local_at: str
    settlement_date: str
    status: Literal["RELEASED"] = "RELEASED"


class InstructionEvent(BaseModel):
    """Append-only audit row for one instruction transition."""

    event_reference: str
    instruction_reference: str
    pending_payment_reference: Optional[str] = None
    payment_reference: Optional[str] = None
    event_type: EventType
    changed_fields: List[str] = Field(default_factory=list)
    prior_values: Dict[str, EventValue] = Field(default_factory=dict)
    new_values: Dict[str, EventValue] = Field(default_factory=dict)
    reason_code: Optional[str] = None
    note: Optional[str] = None
    occurred_at: str


def _default_funding_accounts() -> Dict[str, FundingAccount]:
    row = FundingAccount(
        funding_account_reference="funding_checking_2210",
        label="checking ••••2210",
        last4="2210",
        account_type="CHECKING",
        currency="USD",
        status="ACTIVE",
    )
    return {row.funding_account_reference: row}


class MainModel(BaseModel):
    """Complete PayQueue state."""

    current_time: str = "2026-07-20T14:00:00+00:00"
    funding_accounts: Dict[str, FundingAccount] = Field(default_factory=_default_funding_accounts)
    payees: Dict[str, PayeeReferenceMirror] = Field(default_factory=dict)
    bills: Dict[str, BillReferenceMirror] = Field(default_factory=dict)
    instructions: Dict[str, PaymentInstruction] = Field(default_factory=dict)
    pending_payments: Dict[str, PendingPayment] = Field(default_factory=dict)
    payments: Dict[str, Payment] = Field(default_factory=dict)
    events: Dict[str, InstructionEvent] = Field(default_factory=dict)
    instruction_seq: int = 0
    pending_seq: int = 0
    payment_seq: int = 0
    event_seq: int = 0


DATABASE_SCHEMA = [
    FundingAccount,
    PayeeReferenceMirror,
    BillReferenceMirror,
    PaymentInstruction,
    PendingPayment,
    Payment,
    InstructionEvent,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/payees",
        "/bills",
        "/instructions",
        "/pending_payments",
        "/payments",
        "/events",
    ],
    "advance": [
        "/payees",
        "/bills",
    ],
    "protected": [
        "/current_time",
        "/funding_accounts",
        "/instruction_seq",
        "/pending_seq",
        "/payment_seq",
        "/event_seq",
    ],
    "collections": {
        "/payees": {"key": "payee_reference"},
        "/bills": {"key": "bill_reference"},
        "/instructions": {
            "key": "instruction_reference",
            "counter": "/instruction_seq",
            "counter_prefix": "instr_",
            "counter_offset": 0,
        },
        "/pending_payments": {
            "key": "pending_payment_reference",
            "counter": "/pending_seq",
            "counter_prefix": "pend_",
            "counter_offset": 0,
        },
        "/payments": {
            "key": "payment_reference",
            "counter": "/payment_seq",
            "counter_prefix": "pay_",
            "counter_offset": 0,
        },
        "/events": {
            "key": "event_reference",
            "counter": "/event_seq",
            "counter_prefix": "evt_",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits of the PayQueue state."""

    def table(state: object, key: str) -> dict:
        if isinstance(state, dict):
            value = state.get(key)
            if isinstance(value, dict):
                return value
        return {}

    def g(row: object, key: str) -> object:
        if isinstance(row, dict):
            return row.get(key)
        return getattr(row, key, None)

    accounts = table(after, "funding_accounts")
    payees = table(after, "payees")
    bills = table(after, "bills")
    instructions = table(after, "instructions")
    pendings = table(after, "pending_payments")
    payments = table(after, "payments")
    events = table(after, "events")

    for ref, row in table(before, "events").items():
        if ref not in events:
            raise ValueError(f"event {ref}: the instruction event trail is append-only; an existing event cannot be deleted")
        if events[ref] != row:
            raise ValueError(f"event {ref}: the instruction event trail is append-only; an existing event cannot be modified")

    for ref, row in table(before, "payments").items():
        if ref in payments and payments[ref] != row:
            raise ValueError(f"payment {ref}: a RELEASED payment is immutable and cannot be rewritten")

    for ref, row in table(before, "pending_payments").items():
        status = g(row, "status")
        if status in ("RELEASED", "VOIDED") and ref in pendings and pendings[ref] != row:
            raise ValueError(f"pending payment {ref}: a {status} pending payment is terminal and cannot be rewritten")

    for ref, payee in payees.items():
        account_ref = g(payee, "default_funding_account_reference")
        if account_ref not in accounts:
            raise ValueError(
                f"payee {ref}: default_funding_account_reference {account_ref!r} is not in the seeded funding-account "
                f"catalog; use one of {sorted(accounts)}"
            )
        if g(payee, "source_status") not in ("ACTIVE", "ARCHIVED"):
            raise ValueError(f"payee {ref}: source_status must be ACTIVE or ARCHIVED, got {g(payee, 'source_status')!r}")

    for ref, bill in bills.items():
        if g(bill, "payee_reference") not in payees:
            raise ValueError(
                f"bill {ref}: payee_reference {g(bill, 'payee_reference')!r} is not mirrored; record the payee first"
            )
        status = g(bill, "source_status")
        current = g(bill, "is_current_version")
        if status == "CURRENT" and current is not True:
            raise ValueError(f"bill {ref}: source_status CURRENT requires is_current_version true")
        if status in ("SUPERSEDED", "VOIDED") and current is not False:
            raise ValueError(f"bill {ref}: source_status {status} requires is_current_version false")
        if status not in ("CURRENT", "SUPERSEDED", "VOIDED"):
            raise ValueError(f"bill {ref}: source_status must be CURRENT, SUPERSEDED or VOIDED")

    scheduled_by_instruction: Dict[str, List[str]] = {}
    for ref, pending in pendings.items():
        instruction_ref = g(pending, "instruction_reference")
        if instruction_ref not in instructions:
            raise ValueError(
                f"pending payment {ref}: instruction_reference {instruction_ref!r} does not exist; "
                f"use one of {sorted(instructions)}"
            )
        if g(pending, "status") == "SCHEDULED":
            scheduled_by_instruction.setdefault(str(instruction_ref), []).append(ref)
        if g(pending, "status") == "RELEASED" and g(pending, "payment_reference") not in payments:
            raise ValueError(f"pending payment {ref}: a RELEASED pending payment requires an existing payment_reference")

    for instruction_ref, refs in scheduled_by_instruction.items():
        if len(refs) > 1:
            raise ValueError(
                f"instruction {instruction_ref}: at most one SCHEDULED pending payment is allowed, found {sorted(refs)}"
            )

    for ref, instruction in instructions.items():
        if g(instruction, "payee_reference") not in payees:
            raise ValueError(f"instruction {ref}: payee_reference {g(instruction, 'payee_reference')!r} is not mirrored")
        if g(instruction, "funding_account_reference") not in accounts:
            raise ValueError(
                f"instruction {ref}: funding_account_reference {g(instruction, 'funding_account_reference')!r} is not in "
                f"the funding-account catalog {sorted(accounts)}"
            )
        if g(instruction, "cadence") not in ("MONTHLY", "ONE_TIME"):
            raise ValueError(f"instruction {ref}: cadence must be MONTHLY or ONE_TIME")
        cited = g(instruction, "cited_bill_reference")
        if cited is not None and cited not in bills:
            raise ValueError(f"instruction {ref}: cited_bill_reference {cited!r} is not a mirrored bill")
        pointer = g(instruction, "pending_payment_reference")
        if pointer is not None:
            row = pendings.get(str(pointer))
            if row is None:
                raise ValueError(f"instruction {ref}: pending_payment_reference {pointer!r} does not exist")
            if g(row, "instruction_reference") != ref:
                raise ValueError(f"instruction {ref}: pending_payment_reference {pointer!r} belongs to another instruction")
            if g(row, "status") != "SCHEDULED":
                raise ValueError(
                    f"instruction {ref}: pending_payment_reference {pointer!r} is {g(row, 'status')}, not SCHEDULED"
                )

    for ref, payment in payments.items():
        pending_ref = g(payment, "pending_payment_reference")
        row = pendings.get(str(pending_ref))
        if row is None:
            raise ValueError(f"payment {ref}: pending_payment_reference {pending_ref!r} does not exist")
        if g(row, "status") != "RELEASED":
            raise ValueError(f"payment {ref}: the referenced pending payment must be RELEASED")
        if g(row, "payment_reference") != ref:
            raise ValueError(f"payment {ref}: pending payment {pending_ref!r} must point back to this payment")
        if g(payment, "instruction_reference") not in instructions:
            raise ValueError(f"payment {ref}: instruction_reference {g(payment, 'instruction_reference')!r} does not exist")

    for ref, event in events.items():
        if g(event, "instruction_reference") not in instructions:
            raise ValueError(
                f"event {ref}: instruction_reference {g(event, 'instruction_reference')!r} does not exist"
            )


class PayQueue:
    """Scheduled-payment queue for the Maplewood household treasurer."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers

    def _utc_now(self) -> datetime:
        raw = self.config.current_time
        try:
            parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            parsed = datetime(2026, 7, 20, 14, 0, 0, tzinfo=timezone.utc)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    def _now_iso(self) -> str:
        return self._utc_now().strftime("%Y-%m-%dT%H:%M:%SZ")

    def _local_now(self) -> datetime:
        return _chicago_local(self._utc_now())

    def _local_today(self) -> date:
        return self._local_now().date()

    def _alloc(self, collection_name: str, counter_name: str, prefix: str) -> str:
        collection = getattr(self.config, collection_name)
        sequence = int(getattr(self.config, counter_name))
        while True:
            sequence += 1
            candidate = f"{prefix}{sequence}"
            if candidate not in collection:
                break
        setattr(self.config, counter_name, sequence)
        return candidate

    def _new_event(
        self,
        instruction_reference: str,
        event_type: str,
        changed_fields: List[str],
        prior_values: Dict[str, EventValue],
        new_values: Dict[str, EventValue],
        reason_code: Optional[str] = None,
        note: Optional[str] = None,
        pending_payment_reference: Optional[str] = None,
        payment_reference: Optional[str] = None,
    ) -> InstructionEvent:
        return InstructionEvent(
            event_reference=self._alloc("events", "event_seq", "evt_"),
            instruction_reference=instruction_reference,
            pending_payment_reference=pending_payment_reference,
            payment_reference=payment_reference,
            event_type=event_type,
            changed_fields=list(changed_fields),
            prior_values=dict(prior_values),
            new_values=dict(new_values),
            reason_code=reason_code,
            note=note,
            occurred_at=self._now_iso(),
        )

    def _pending_or_error(self, pending_payment_reference: str) -> PendingPayment:
        pending = self.config.pending_payments.get(pending_payment_reference)
        if pending is None:
            raise _ToolError(
                "NOT_FOUND", "pending_payment_reference does not exist", "pending_payment_reference"
            )
        return pending

    def _instruction_or_error(self, instruction_reference: str) -> PaymentInstruction:
        instruction = self.config.instructions.get(instruction_reference)
        if instruction is None:
            raise _ToolError("NOT_FOUND", "instruction_reference does not exist", "instruction_reference")
        return instruction

    def _owner_instruction(self, pending: PendingPayment) -> PaymentInstruction:
        instruction = self.config.instructions.get(pending.instruction_reference)
        if instruction is None:
            raise _ToolError(
                "NOT_FOUND",
                "the pending payment's instruction does not exist",
                "pending_payment_reference",
            )
        return instruction

    def _is_overdue(self, pending: PendingPayment) -> bool:
        if pending.status != "SCHEDULED":
            return False
        try:
            scheduled = date.fromisoformat(pending.scheduled_date)
        except ValueError:
            return False
        return scheduled < self._local_today()

    def _pending_payload(self, pending: PendingPayment) -> dict:
        data = pending.model_dump()
        data["is_overdue"] = self._is_overdue(pending)
        return data

    def _instruction_payload(self, instruction: PaymentInstruction) -> dict:
        return instruction.model_dump()

    def _instruction_with_pending(self, instruction: PaymentInstruction) -> dict:
        data = instruction.model_dump()
        pointer = instruction.pending_payment_reference
        pending = self.config.pending_payments.get(pointer) if pointer else None
        data["pending_payment"] = self._pending_payload(pending) if pending is not None else None
        return data

    def _instruction_summary(self, instruction: PaymentInstruction) -> dict:
        return {
            "instruction_reference": instruction.instruction_reference,
            "status": instruction.status,
            "revision": instruction.revision,
            "next_scheduled_date": instruction.next_scheduled_date,
            "next_amount": instruction.next_amount,
            "cited_bill_reference": instruction.cited_bill_reference,
            "pending_payment_reference": instruction.pending_payment_reference,
            "released_payment_count": instruction.released_payment_count,
        }

    def _release_payload(self, payment: Payment) -> dict:
        instruction = self.config.instructions.get(payment.instruction_reference)
        next_pending: Optional[dict] = None
        if instruction is not None and instruction.pending_payment_reference:
            candidate = self.config.pending_payments.get(instruction.pending_payment_reference)
            if candidate is not None and candidate.status == "SCHEDULED":
                next_pending = self._pending_payload(candidate)
        return {
            "payment": payment.model_dump(),
            "instruction": self._instruction_summary(instruction) if instruction is not None else None,
            "next_pending_payment": next_pending,
        }

    def _page_bounds(self, limit: object, offset: object, maximum: int) -> "tuple[int, int]":
        checked_limit = _require_int(limit, "limit")
        checked_offset = _require_int(offset, "offset")
        return max(1, min(checked_limit, maximum)), max(0, checked_offset)

    def _active_monthly_exists(self, payee_reference: str, funding_account_reference: str) -> bool:
        for other in self.config.instructions.values():
            if (
                other.status == "ACTIVE"
                and other.cadence == "MONTHLY"
                and other.payee_reference == payee_reference
                and other.funding_account_reference == funding_account_reference
            ):
                return True
        return False

    # -------------------------------------------------------------------- tools

    @tool
    def get_reference_data(self) -> dict:
        """Return the closed PayQueue catalogs and the seeded funding-account catalog.

        Returns:
            dict: currency, cadences, instruction and pending-payment statuses, the payment status,
            the four reason-code catalogs, the settlement convention, the current America/Chicago
            local date used for DATE_IN_PAST checks, and the read-only funding accounts.
        """
        accounts = [self.config.funding_accounts[key].model_dump() for key in sorted(self.config.funding_accounts)]
        return {
            "currency": CURRENCY,
            "cadences": list(CADENCES),
            "instruction_statuses": list(INSTRUCTION_STATUSES),
            "pending_payment_statuses": list(PENDING_STATUSES),
            "payment_status": PAYMENT_STATUS,
            "reason_codes": {
                "instruction_cancel": list(CANCEL_REASON_CODES),
                "pending_void": list(VOID_REASON_CODES),
                "reschedule": list(RESCHEDULE_REASON_CODES),
                "amount_correction": list(CORRECTION_REASON_CODES),
            },
            "settlement_convention": SETTLEMENT_CONVENTION,
            "current_local_date": self._local_today().isoformat(),
            "funding_accounts": accounts,
        }

    @tool
    def record_payee_reference(
        self,
        payee_reference: str,
        biller_display_name: str,
        biller_account_number: str,
        default_funding_account_reference: str,
        source_status: Literal["ACTIVE", "ARCHIVED"] = "ACTIVE",
    ) -> dict:
        """Mirror the PayeeBook payee facts an instruction needs, creating or updating the mirror row.

        Args:
            payee_reference: PayeeBook-issued payee reference such as payee_9f21c4; the mirror key.
            biller_display_name: Biller name as shown in PayeeBook, e.g. Northline Electric.
            biller_account_number: The household's account number with the biller, copied verbatim.
            default_funding_account_reference: PayeeBook default funding account, e.g. funding_checking_2210.
            source_status: PayeeBook archive state, ACTIVE (default) or ARCHIVED.

        Returns:
            dict: the mirrored payee row with payee_reference, source_status and timestamps, or an error
            envelope when the reference is blank or the funding account is unknown/inactive.
        """
        try:
            payee_reference = _require_text(payee_reference, "payee_reference", non_blank=True)
            biller_display_name = _require_text(biller_display_name, "biller_display_name", non_blank=True)
            biller_account_number = _require_text(biller_account_number, "biller_account_number")
            default_funding_account_reference = _require_text(
                default_funding_account_reference, "default_funding_account_reference", non_blank=True
            )
            if source_status not in ("ACTIVE", "ARCHIVED"):
                raise _ToolError("INVALID_ARGUMENT", "source_status must be ACTIVE or ARCHIVED", "source_status")
            account = self.config.funding_accounts.get(default_funding_account_reference)
            if account is None or account.status != "ACTIVE":
                raise _ToolError(
                    "FUNDING_ACCOUNT_INACTIVE",
                    "default_funding_account_reference does not exist or is not ACTIVE",
                    "default_funding_account_reference",
                )
            now = self._now_iso()
            existing = self.config.payees.get(payee_reference)
            row = PayeeReferenceMirror(
                payee_reference=payee_reference,
                biller_display_name=biller_display_name,
                biller_account_number=biller_account_number,
                default_funding_account_reference=default_funding_account_reference,
                source_status=source_status,
                recorded_at=existing.recorded_at if existing is not None else now,
                updated_at=now,
            )
            payload = row.model_dump()
            self.config.payees[payee_reference] = row
            return payload
        except _ToolError as exc:
            return exc.payload()

    @tool
    def record_bill_reference(
        self,
        bill_reference: str,
        payee_reference: str,
        amount_due: str,
        due_date: str,
        bill_date: str,
        is_current_version: bool,
        source_status: Literal["CURRENT", "SUPERSEDED", "VOIDED"],
    ) -> dict:
        """Mirror a BillDesk bill so an instruction or a correction can cite its amount due.

        Args:
            bill_reference: BillDesk-issued bill reference, e.g. bill_5512ab; the mirror key.
            payee_reference: Payee the bill belongs to; must already be mirrored in PayQueue.
            amount_due: USD amount due as a decimal string with exactly two fractional digits, e.g. "142.80".
            due_date: Bill due date as YYYY-MM-DD in America/Chicago, e.g. 2026-07-28.
            bill_date: Bill issue date as YYYY-MM-DD in America/Chicago, e.g. 2026-07-15.
            is_current_version: True only for the current version of the bill.
            source_status: BillDesk status CURRENT, SUPERSEDED or VOIDED; CURRENT requires true.

        Returns:
            dict: the mirrored bill row, or an error envelope when the payee is not mirrored, the amount or
            a date is malformed, or the version flag contradicts source_status.
        """
        try:
            bill_reference = _require_text(bill_reference, "bill_reference", non_blank=True)
            payee_reference = _require_text(payee_reference, "payee_reference", non_blank=True)
            amount_due = _parse_amount(amount_due, "amount_due")
            due = _parse_date(due_date, "due_date")
            issued = _parse_date(bill_date, "bill_date")
            current = _require_bool(is_current_version, "is_current_version")
            if source_status not in ("CURRENT", "SUPERSEDED", "VOIDED"):
                raise _ToolError(
                    "INVALID_ARGUMENT",
                    "source_status must be CURRENT, SUPERSEDED or VOIDED",
                    "source_status",
                )
            if payee_reference not in self.config.payees:
                raise _ToolError(
                    "NOT_FOUND",
                    "payee_reference is not mirrored in PayQueue; record the payee first",
                    "payee_reference",
                )
            if due < issued:
                raise _ToolError("INVALID_ARGUMENT", "due_date cannot precede bill_date", "due_date")
            if source_status == "CURRENT" and not current:
                raise _ToolError(
                    "INVALID_STATE",
                    "source_status CURRENT requires is_current_version true",
                    "is_current_version",
                )
            if source_status != "CURRENT" and current:
                raise _ToolError(
                    "INVALID_STATE",
                    f"source_status {source_status} requires is_current_version false",
                    "is_current_version",
                )
            now = self._now_iso()
            existing = self.config.bills.get(bill_reference)
            row = BillReferenceMirror(
                bill_reference=bill_reference,
                payee_reference=payee_reference,
                amount_due=amount_due,
                due_date=due.isoformat(),
                bill_date=issued.isoformat(),
                is_current_version=current,
                source_status=source_status,
                recorded_at=existing.recorded_at if existing is not None else now,
                updated_at=now,
            )
            payload = row.model_dump()
            self.config.bills[bill_reference] = row
            return payload
        except _ToolError as exc:
            return exc.payload()

    @tool
    def list_payee_references(
        self,
        query: Optional[str] = None,
        source_status: Optional[Literal["ACTIVE", "ARCHIVED"]] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List mirrored payees with their payable status and default funding account.

        Args:
            query: Case-insensitive substring match on payee_reference, biller_display_name or
                biller_account_number; omit to match all.
            source_status: ACTIVE or ARCHIVED filter; omit for both.
            limit: Page size, default 20, maximum 100.
            offset: Number of rows to skip, default 0.

        Returns:
            dict: items ordered by recorded_at then payee_reference, plus total_count, limit and offset.
        """
        try:
            if query is not None:
                query = _require_text(query, "query")
            if source_status is not None and source_status not in ("ACTIVE", "ARCHIVED"):
                raise _ToolError("INVALID_ARGUMENT", "source_status must be ACTIVE or ARCHIVED", "source_status")
            checked_limit, checked_offset = self._page_bounds(limit, offset, 100)
            needle = (query or "").strip().lower()
            rows: List[PayeeReferenceMirror] = []
            for key in sorted(self.config.payees):
                row = self.config.payees[key]
                if source_status is not None and row.source_status != source_status:
                    continue
                if needle and needle not in (
                    row.payee_reference + " " + row.biller_display_name + " " + row.biller_account_number
                ).lower():
                    continue
                rows.append(row)
            rows.sort(key=lambda item: (item.recorded_at, item.payee_reference))
            page = rows[checked_offset:checked_offset + checked_limit]
            return {
                "items": [row.model_dump() for row in page],
                "total_count": len(rows),
                "limit": checked_limit,
                "offset": checked_offset,
            }
        except _ToolError as exc:
            return exc.payload()

    @tool
    def list_bill_references(
        self,
        payee_reference: Optional[str] = None,
        source_status: Optional[Literal["CURRENT", "SUPERSEDED", "VOIDED"]] = None,
        query: Optional[str] = None,
        due_date_from: Optional[str] = None,
        due_date_to: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List mirrored bills, including a revised version of a bill, before citing one.

        Args:
            payee_reference: Restrict to bills of this mirrored payee.
            source_status: CURRENT, SUPERSEDED or VOIDED; omit for all.
            query: Case-insensitive substring match on bill_reference.
            due_date_from: Inclusive lower bound on due_date as YYYY-MM-DD.
            due_date_to: Inclusive upper bound on due_date as YYYY-MM-DD.
            limit: Page size, default 20, maximum 100.
            offset: Number of rows to skip, default 0.

        Returns:
            dict: items ordered by bill_date then recorded_at, plus total_count, limit and offset.
        """
        try:
            if payee_reference is not None:
                payee_reference = _require_text(payee_reference, "payee_reference")
            if source_status is not None and source_status not in ("CURRENT", "SUPERSEDED", "VOIDED"):
                raise _ToolError(
                    "INVALID_ARGUMENT", "source_status must be CURRENT, SUPERSEDED or VOIDED", "source_status"
                )
            if query is not None:
                query = _require_text(query, "query")
            lower = _parse_date(due_date_from, "due_date_from").isoformat() if due_date_from is not None else None
            upper = _parse_date(due_date_to, "due_date_to").isoformat() if due_date_to is not None else None
            checked_limit, checked_offset = self._page_bounds(limit, offset, 100)
            needle = (query or "").strip().lower()
            rows: List[BillReferenceMirror] = []
            for key in sorted(self.config.bills):
                row = self.config.bills[key]
                if payee_reference is not None and row.payee_reference != payee_reference:
                    continue
                if source_status is not None and row.source_status != source_status:
                    continue
                if needle and needle not in row.bill_reference.lower():
                    continue
                if lower is not None and row.due_date < lower:
                    continue
                if upper is not None and row.due_date > upper:
                    continue
                rows.append(row)
            rows.sort(key=lambda item: (item.bill_date, item.recorded_at, item.bill_reference))
            page = rows[checked_offset:checked_offset + checked_limit]
            return {
                "items": [row.model_dump() for row in page],
                "total_count": len(rows),
                "limit": checked_limit,
                "offset": checked_offset,
            }
        except _ToolError as exc:
            return exc.payload()

    @tool
    def create_payment_instruction(
        self,
        payee_reference: str,
        funding_account_reference: str,
        cadence: Cadence,
        first_scheduled_date: str,
        first_amount: Optional[str] = None,
        cited_bill_reference: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Create a monthly or one-time instruction together with its first pending payment.

        Args:
            payee_reference: Mirrored PayeeBook payee reference, e.g. payee_9f21c4.
            funding_account_reference: ACTIVE funding account from get_reference_data, e.g. funding_checking_2210.
            cadence: MONTHLY for a recurring plan or ONE_TIME for a single occurrence.
            first_scheduled_date: First occurrence date as YYYY-MM-DD in America/Chicago; its day-of-month is the
                monthly anchor and it may not precede the current local date.
            first_amount: USD amount for the first occurrence, two fractional digits. Required when
                cited_bill_reference is omitted; when a bill is cited it must equal the bill's amount_due.
            cited_bill_reference: Mirrored CURRENT BillDesk bill whose amount_due sets the first amount.
            note: Note stored on the creation event for readback.

        Returns:
            dict: the ACTIVE revision-1 instruction with pending_payment_reference plus its embedded
            pending_payment, or an error envelope naming the refused field.
        """
        try:
            payee_reference = _require_text(payee_reference, "payee_reference", non_blank=True)
            funding_account_reference = _require_text(
                funding_account_reference, "funding_account_reference", non_blank=True
            )
            if cadence not in ("MONTHLY", "ONE_TIME"):
                raise _ToolError("INVALID_ARGUMENT", "cadence must be MONTHLY or ONE_TIME", "cadence")
            first_date = _parse_date(first_scheduled_date, "first_scheduled_date")
            cited_bill_reference = _optional_text(cited_bill_reference, "cited_bill_reference")
            note = _optional_text(note, "note")
            payee = self.config.payees.get(payee_reference)
            if payee is None:
                raise _ToolError(
                    "NOT_FOUND", "payee_reference is not mirrored in PayQueue; record the payee first", "payee_reference"
                )
            if payee.source_status != "ACTIVE":
                raise _ToolError(
                    "PAYEE_NOT_PAYABLE",
                    "the mirrored payee is ARCHIVED in PayeeBook; re-record it as ACTIVE first",
                    "payee_reference",
                )
            account = self.config.funding_accounts.get(funding_account_reference)
            if account is None or account.status != "ACTIVE":
                raise _ToolError(
                    "FUNDING_ACCOUNT_INACTIVE",
                    "funding_account_reference does not exist or is not ACTIVE",
                    "funding_account_reference",
                )
            if first_date < self._local_today():
                raise _ToolError(
                    "DATE_IN_PAST",
                    "first_scheduled_date cannot precede the current America/Chicago local date",
                    "first_scheduled_date",
                )
            amount: Optional[str] = None
            if cited_bill_reference is not None:
                bill = self.config.bills.get(cited_bill_reference)
                if bill is None:
                    raise _ToolError(
                        "NOT_FOUND",
                        "cited_bill_reference is not mirrored in PayQueue; record the bill first",
                        "cited_bill_reference",
                    )
                if bill.source_status != "CURRENT" or not bill.is_current_version:
                    raise _ToolError(
                        "BILL_NOT_CURRENT",
                        "the cited bill is not CURRENT with is_current_version true",
                        "cited_bill_reference",
                    )
                if bill.payee_reference != payee_reference:
                    raise _ToolError(
                        "AMOUNT_MISMATCH",
                        "the cited bill belongs to a different payee",
                        "cited_bill_reference",
                    )
                if first_amount is not None:
                    supplied = _parse_amount(first_amount, "first_amount")
                    if supplied != bill.amount_due:
                        raise _ToolError(
                            "AMOUNT_MISMATCH",
                            "first_amount does not equal the cited bill's amount_due",
                            "first_amount",
                        )
                    amount = supplied
                else:
                    amount = bill.amount_due
            else:
                if first_amount is None:
                    raise _ToolError(
                        "INVALID_ARGUMENT",
                        "first_amount is required when cited_bill_reference is omitted",
                        "first_amount",
                    )
                amount = _parse_amount(first_amount, "first_amount")
            if cadence == "MONTHLY" and self._active_monthly_exists(payee_reference, funding_account_reference):
                raise _ToolError(
                    "DUPLICATE_ACTIVE_INSTRUCTION",
                    "an ACTIVE MONTHLY instruction already exists for this payee and funding account",
                    "payee_reference",
                )
            now = self._now_iso()
            instruction_reference = self._alloc("instructions", "instruction_seq", "instr_")
            pending_reference = self._alloc("pending_payments", "pending_seq", "pend_")
            instruction = PaymentInstruction(
                instruction_reference=instruction_reference,
                payee_reference=payee_reference,
                funding_account_reference=funding_account_reference,
                cadence=cadence,
                first_scheduled_date=first_date.isoformat(),
                next_scheduled_date=first_date.isoformat(),
                next_amount=amount,
                currency=CURRENCY,
                cited_bill_reference=cited_bill_reference,
                status="ACTIVE",
                revision=1,
                pending_payment_reference=pending_reference,
                released_payment_count=0,
                created_at=now,
                updated_at=now,
            )
            pending = PendingPayment(
                pending_payment_reference=pending_reference,
                instruction_reference=instruction_reference,
                sequence_number=1,
                amount=amount,
                currency=CURRENCY,
                scheduled_date=first_date.isoformat(),
                status="SCHEDULED",
                cited_bill_reference=cited_bill_reference,
                created_at=now,
                updated_at=now,
            )
            created_event = self._new_event(
                instruction_reference,
                "INSTRUCTION_CREATED",
                [
                    "payee_reference",
                    "funding_account_reference",
                    "cadence",
                    "first_scheduled_date",
                    "next_scheduled_date",
                    "next_amount",
                    "cited_bill_reference",
                    "status",
                    "revision",
                ],
                {},
                {
                    "payee_reference": payee_reference,
                    "funding_account_reference": funding_account_reference,
                    "cadence": cadence,
                    "first_scheduled_date": first_date.isoformat(),
                    "next_scheduled_date": first_date.isoformat(),
                    "next_amount": amount,
                    "cited_bill_reference": cited_bill_reference,
                    "status": "ACTIVE",
                    "revision": 1,
                },
                note=note,
                pending_payment_reference=pending_reference,
            )
            scheduled_event = self._new_event(
                instruction_reference,
                "PENDING_PAYMENT_SCHEDULED",
                ["pending_payment_reference", "amount", "scheduled_date", "status"],
                {},
                {
                    "pending_payment_reference": pending_reference,
                    "amount": amount,
                    "scheduled_date": first_date.isoformat(),
                    "status": "SCHEDULED",
                },
                note=note,
                pending_payment_reference=pending_reference,
            )
            self.config.instructions[instruction_reference] = instruction
            self.config.pending_payments[pending_reference] = pending
            self.config.events[created_event.event_reference] = created_event
            self.config.events[scheduled_event.event_reference] = scheduled_event
            payload = self._instruction_payload(instruction)
            payload["pending_payment"] = self._pending_payload(pending)
            return payload
        except _ToolError as exc:
            return exc.payload()

    @tool
    def get_payment_instruction(self, instruction_reference: str) -> dict:
        """Read one instruction's schedule, next amount, cited bill, status and pending-payment pointer.

        Args:
            instruction_reference: Instruction reference returned by create_payment_instruction, e.g. instr_1.

        Returns:
            dict: the instruction with revision, next_scheduled_date, next_amount, cited_bill_reference and
            its embedded pending_payment carrying is_overdue, or a NOT_FOUND error envelope.
        """
        try:
            instruction_reference = _require_text(instruction_reference, "instruction_reference", non_blank=True)
            return self._instruction_with_pending(self._instruction_or_error(instruction_reference))
        except _ToolError as exc:
            return exc.payload()

    @tool
    def list_payment_instructions(
        self,
        payee_reference: Optional[str] = None,
        funding_account_reference: Optional[str] = None,
        status: Optional[InstructionStatus] = None,
        cadence: Optional[Cadence] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List instructions by payee, funding account, status or cadence, including terminal rows.

        Args:
            payee_reference: Restrict to this mirrored payee.
            funding_account_reference: Restrict to this funding account.
            status: ACTIVE, CANCELLED or COMPLETED; omit for all.
            cadence: MONTHLY or ONE_TIME; omit for both.
            limit: Page size, default 20, maximum 100.
            offset: Number of rows to skip, default 0.

        Returns:
            dict: items ordered by created_at then instruction_reference with schedule and cancel fields,
            plus total_count, limit and offset.
        """
        try:
            for name, value in (
                ("payee_reference", payee_reference),
                ("funding_account_reference", funding_account_reference),
            ):
                if value is not None:
                    _require_text(value, name)
            if status is not None and status not in INSTRUCTION_STATUSES:
                raise _ToolError("INVALID_ARGUMENT", "status must be ACTIVE, CANCELLED or COMPLETED", "status")
            if cadence is not None and cadence not in CADENCES:
                raise _ToolError("INVALID_ARGUMENT", "cadence must be MONTHLY or ONE_TIME", "cadence")
            checked_limit, checked_offset = self._page_bounds(limit, offset, 100)
            rows: List[PaymentInstruction] = []
            for key in sorted(self.config.instructions):
                row = self.config.instructions[key]
                if payee_reference is not None and row.payee_reference != payee_reference:
                    continue
                if funding_account_reference is not None and row.funding_account_reference != funding_account_reference:
                    continue
                if status is not None and row.status != status:
                    continue
                if cadence is not None and row.cadence != cadence:
                    continue
                rows.append(row)
            rows.sort(key=lambda item: (item.created_at, item.instruction_reference))
            page = rows[checked_offset:checked_offset + checked_limit]
            return {
                "items": [row.model_dump() for row in page],
                "total_count": len(rows),
                "limit": checked_limit,
                "offset": checked_offset,
            }
        except _ToolError as exc:
            return exc.payload()

    @tool
    def get_pending_payment(self, pending_payment_reference: str) -> dict:
        """Check one pending payment before it settles by its pending-payment reference.

        Args:
            pending_payment_reference: Reference returned by create_payment_instruction, e.g. pend_1.

        Returns:
            dict: the pending payment with amount, scheduled_date, status, cited bill, timestamps, any
            released payment_reference or void reason, and is_overdue; or a NOT_FOUND error envelope.
        """
        try:
            pending_payment_reference = _require_text(
                pending_payment_reference, "pending_payment_reference", non_blank=True
            )
            return self._pending_payload(self._pending_or_error(pending_payment_reference))
        except _ToolError as exc:
            return exc.payload()

    @tool
    def list_pending_payments(
        self,
        instruction_reference: Optional[str] = None,
        status: Optional[PendingStatus] = None,
        scheduled_date_from: Optional[str] = None,
        scheduled_date_to: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List pending payments by instruction, status or scheduled-date window.

        Args:
            instruction_reference: Restrict to occurrences of this instruction.
            status: SCHEDULED, RELEASED or VOIDED; omit for all.
            scheduled_date_from: Inclusive lower bound on scheduled_date as YYYY-MM-DD.
            scheduled_date_to: Inclusive upper bound on scheduled_date as YYYY-MM-DD.
            limit: Page size, default 20, maximum 100.
            offset: Number of rows to skip, default 0.

        Returns:
            dict: items ordered by scheduled_date then sequence_number, each with is_overdue, plus
            total_count, limit and offset.
        """
        try:
            if instruction_reference is not None:
                instruction_reference = _require_text(instruction_reference, "instruction_reference")
            if status is not None and status not in PENDING_STATUSES:
                raise _ToolError("INVALID_ARGUMENT", "status must be SCHEDULED, RELEASED or VOIDED", "status")
            lower = _parse_date(scheduled_date_from, "scheduled_date_from").isoformat() if scheduled_date_from is not None else None
            upper = _parse_date(scheduled_date_to, "scheduled_date_to").isoformat() if scheduled_date_to is not None else None
            checked_limit, checked_offset = self._page_bounds(limit, offset, 100)
            rows: List[PendingPayment] = []
            for key in sorted(self.config.pending_payments):
                row = self.config.pending_payments[key]
                if instruction_reference is not None and row.instruction_reference != instruction_reference:
                    continue
                if status is not None and row.status != status:
                    continue
                if lower is not None and row.scheduled_date < lower:
                    continue
                if upper is not None and row.scheduled_date > upper:
                    continue
                rows.append(row)
            rows.sort(key=lambda item: (item.scheduled_date, item.sequence_number, item.pending_payment_reference))
            page = rows[checked_offset:checked_offset + checked_limit]
            return {
                "items": [self._pending_payload(row) for row in page],
                "total_count": len(rows),
                "limit": checked_limit,
                "offset": checked_offset,
            }
        except _ToolError as exc:
            return exc.payload()

    def _mutable_pending(self, pending_payment_reference: object) -> "tuple[PendingPayment, PaymentInstruction]":
        reference = _require_text(pending_payment_reference, "pending_payment_reference", non_blank=True)
        pending = self._pending_or_error(reference)
        instruction = self._owner_instruction(pending)
        if pending.status == "RELEASED":
            raise _ToolError(
                "RELEASED_PAYMENT_IMMUTABLE",
                "the pending payment was already released; change the next pending payment or cancel the instruction",
                "pending_payment_reference",
                payment_reference=pending.payment_reference,
            )
        if pending.status == "VOIDED":
            raise _ToolError(
                "INVALID_STATE",
                "the pending payment is VOIDED and cannot be changed",
                "pending_payment_reference",
            )
        if instruction.status != "ACTIVE":
            raise _ToolError(
                "INSTRUCTION_TERMINAL",
                f"the instruction is {instruction.status} and cannot be changed",
                "pending_payment_reference",
            )
        return pending, instruction

    def _check_revision(self, instruction: PaymentInstruction, expected_revision: object) -> int:
        checked = _require_int(expected_revision, "expected_revision")
        if checked != instruction.revision:
            raise _ToolError(
                "REVISION_CONFLICT",
                "expected_revision is stale; re-read the instruction and retry",
                "expected_revision",
                current_revision=instruction.revision,
            )
        return checked

    @tool
    def reschedule_pending_payment(
        self,
        pending_payment_reference: str,
        new_scheduled_date: str,
        expected_revision: int,
        reason_code: RescheduleReason,
        note: Optional[str] = None,
    ) -> dict:
        """Move an unreleased occurrence to a new effective date without changing the monthly anchor.

        Args:
            pending_payment_reference: The SCHEDULED pending payment to move, e.g. pend_1.
            new_scheduled_date: New effective date as YYYY-MM-DD in America/Chicago; not before the current
                local date.
            expected_revision: The instruction revision the treasurer last read; a stale value is refused.
            reason_code: BILL_DUE_DATE_CHANGED, FUNDING_TIMING or HOUSEHOLD_REQUEST.
            note: Note stored on the reschedule event and returned.

        Returns:
            dict: the updated pending payment with scheduled_date and is_overdue plus an instruction summary
            carrying the new revision and next_scheduled_date, or an error envelope.
        """
        try:
            pending, instruction = self._mutable_pending(pending_payment_reference)
            if reason_code not in RESCHEDULE_REASON_CODES:
                raise _ToolError(
                    "INVALID_ARGUMENT",
                    "reason_code must be BILL_DUE_DATE_CHANGED, FUNDING_TIMING or HOUSEHOLD_REQUEST",
                    "reason_code",
                )
            new_date = _parse_date(new_scheduled_date, "new_scheduled_date")
            note = _optional_text(note, "note")
            self._check_revision(instruction, expected_revision)
            if new_date < self._local_today():
                raise _ToolError(
                    "DATE_IN_PAST",
                    "new_scheduled_date cannot precede the current America/Chicago local date",
                    "new_scheduled_date",
                )
            now = self._now_iso()
            prior = {"scheduled_date": pending.scheduled_date, "next_scheduled_date": instruction.next_scheduled_date}
            pending.scheduled_date = new_date.isoformat()
            pending.updated_at = now
            instruction.next_scheduled_date = new_date.isoformat()
            instruction.revision += 1
            instruction.updated_at = now
            event = self._new_event(
                instruction.instruction_reference,
                "PENDING_PAYMENT_RESCHEDULED",
                ["scheduled_date", "next_scheduled_date", "revision"],
                prior,
                {
                    "scheduled_date": new_date.isoformat(),
                    "next_scheduled_date": new_date.isoformat(),
                    "revision": instruction.revision,
                },
                reason_code=reason_code,
                note=note,
                pending_payment_reference=pending.pending_payment_reference,
            )
            self.config.events[event.event_reference] = event
            payload = self._pending_payload(pending)
            payload["instruction"] = self._instruction_summary(instruction)
            return payload
        except _ToolError as exc:
            return exc.payload()

    @tool
    def correct_next_amount(
        self,
        pending_payment_reference: str,
        new_amount: str,
        expected_revision: int,
        reason_code: CorrectionReason,
        revised_bill_reference: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Set the amount of the next unreleased occurrence, optionally citing a revised BillDesk bill.

        Args:
            pending_payment_reference: The SCHEDULED pending payment whose amount changes, e.g. pend_2.
            new_amount: New USD amount as a decimal string with exactly two fractional digits, e.g. "151.20".
            expected_revision: The instruction revision the treasurer last read; a stale value is refused.
            reason_code: REVISED_BILL, MISKEYED_AMOUNT or BUDGET_ADJUSTMENT.
            revised_bill_reference: Mirrored CURRENT bill whose amount_due must equal new_amount and whose payee
                must match the instruction's payee; it then supports the new amount.
            note: Note stored on the correction event and returned.

        Returns:
            dict: the updated pending payment with its new amount and an instruction summary with next_amount,
            cited_bill_reference and the new revision; released payments are never modified.
        """
        try:
            pending, instruction = self._mutable_pending(pending_payment_reference)
            if reason_code not in CORRECTION_REASON_CODES:
                raise _ToolError(
                    "INVALID_ARGUMENT",
                    "reason_code must be REVISED_BILL, MISKEYED_AMOUNT or BUDGET_ADJUSTMENT",
                    "reason_code",
                )
            amount = _parse_amount(new_amount, "new_amount")
            revised_bill_reference = _optional_text(revised_bill_reference, "revised_bill_reference")
            note = _optional_text(note, "note")
            self._check_revision(instruction, expected_revision)
            if revised_bill_reference is not None:
                bill = self.config.bills.get(revised_bill_reference)
                if bill is None:
                    raise _ToolError(
                        "NOT_FOUND",
                        "revised_bill_reference is not mirrored in PayQueue; record the bill first",
                        "revised_bill_reference",
                    )
                if bill.source_status != "CURRENT" or not bill.is_current_version:
                    raise _ToolError(
                        "BILL_NOT_CURRENT",
                        "the cited bill is not CURRENT with is_current_version true",
                        "revised_bill_reference",
                    )
                if bill.payee_reference != instruction.payee_reference:
                    raise _ToolError(
                        "AMOUNT_MISMATCH",
                        "the revised bill belongs to a different payee than the instruction",
                        "revised_bill_reference",
                    )
                if bill.amount_due != amount:
                    raise _ToolError(
                        "AMOUNT_MISMATCH",
                        "new_amount does not equal the cited bill's amount_due",
                        "revised_bill_reference",
                    )
            now = self._now_iso()
            prior = {
                "amount": pending.amount,
                "next_amount": instruction.next_amount,
                "cited_bill_reference": instruction.cited_bill_reference,
            }
            pending.amount = amount
            pending.cited_bill_reference = revised_bill_reference
            pending.updated_at = now
            instruction.next_amount = amount
            instruction.cited_bill_reference = revised_bill_reference
            instruction.revision += 1
            instruction.updated_at = now
            event = self._new_event(
                instruction.instruction_reference,
                "NEXT_AMOUNT_CORRECTED",
                ["amount", "next_amount", "cited_bill_reference", "revision"],
                prior,
                {
                    "amount": amount,
                    "next_amount": amount,
                    "cited_bill_reference": revised_bill_reference,
                    "revision": instruction.revision,
                },
                reason_code=reason_code,
                note=note,
                pending_payment_reference=pending.pending_payment_reference,
            )
            self.config.events[event.event_reference] = event
            payload = self._pending_payload(pending)
            payload["instruction"] = self._instruction_summary(instruction)
            return payload
        except _ToolError as exc:
            return exc.payload()

    @tool
    def void_pending_payment(
        self,
        pending_payment_reference: str,
        reason_code: PendingVoidReason,
        expected_revision: int,
        note: Optional[str] = None,
    ) -> dict:
        """Void one unreleased occurrence, leaving a MONTHLY instruction ACTIVE with no pending occurrence.

        Args:
            pending_payment_reference: The SCHEDULED pending payment to void, e.g. pend_2.
            reason_code: PAID_ELSEWHERE, BILL_DISPUTED, BUDGET_HOLD or ENTERED_IN_ERROR.
            expected_revision: The instruction revision the treasurer last read; a stale value is refused.
            note: Note stored on the void event and returned as void_note.

        Returns:
            dict: the VOIDED pending payment with void_reason_code and void_note plus an instruction summary
            whose next_scheduled_date and pending_payment_reference are null; schedule the next occurrence
            with schedule_next_pending_payment.
        """
        try:
            pending, instruction = self._mutable_pending(pending_payment_reference)
            if reason_code not in VOID_REASON_CODES:
                raise _ToolError(
                    "INVALID_ARGUMENT",
                    "reason_code must be PAID_ELSEWHERE, BILL_DISPUTED, BUDGET_HOLD or ENTERED_IN_ERROR",
                    "reason_code",
                )
            note = _optional_text(note, "note")
            self._check_revision(instruction, expected_revision)
            now = self._now_iso()
            prior = {
                "status": pending.status,
                "next_scheduled_date": instruction.next_scheduled_date,
                "pending_payment_reference": instruction.pending_payment_reference,
            }
            pending.status = "VOIDED"
            pending.voided_at = now
            pending.void_reason_code = reason_code
            pending.void_note = note
            pending.updated_at = now
            instruction.pending_payment_reference = None
            instruction.next_scheduled_date = None
            instruction.revision += 1
            instruction.updated_at = now
            event = self._new_event(
                instruction.instruction_reference,
                "PENDING_PAYMENT_VOIDED",
                ["status", "voided_at", "void_reason_code", "void_note", "next_scheduled_date", "revision"],
                prior,
                {
                    "status": "VOIDED",
                    "voided_at": now,
                    "void_reason_code": reason_code,
                    "void_note": note,
                    "next_scheduled_date": None,
                    "revision": instruction.revision,
                },
                reason_code=reason_code,
                note=note,
                pending_payment_reference=pending.pending_payment_reference,
            )
            self.config.events[event.event_reference] = event
            payload = self._pending_payload(pending)
            payload["instruction"] = self._instruction_summary(instruction)
            return payload
        except _ToolError as exc:
            return exc.payload()

    def _settlement_dates(self, scheduled: date, local_release: date) -> "tuple[date, date]":
        basis = scheduled if local_release <= scheduled else local_release
        effective = _business_day_on_or_after(basis)
        return effective, _next_business_day(effective)

    @tool
    def release_pending_payment(self, pending_payment_reference: str) -> dict:
        """Release a scheduled occurrence, issuing the payment reference and settlement date for reconciliation.

        Args:
            pending_payment_reference: The SCHEDULED pending payment to release, e.g. pend_1. Repeating the
                call on an already released occurrence returns the same payment reference without a second
                payment.

        Returns:
            dict: the RELEASED payment with effective_date and settlement_date, the instruction summary, and
            next_pending_payment for a MONTHLY plan; a VOIDED or terminal case returns an error envelope.
        """
        try:
            reference = _require_text(pending_payment_reference, "pending_payment_reference", non_blank=True)
            pending = self._pending_or_error(reference)
            if pending.status == "RELEASED":
                existing = self.config.payments.get(pending.payment_reference or "")
                if existing is None:
                    raise _ToolError(
                        "INVALID_STATE",
                        "the pending payment is RELEASED but its payment record is missing",
                        "pending_payment_reference",
                    )
                return self._release_payload(existing)
            if pending.status == "VOIDED":
                raise _ToolError(
                    "INVALID_STATE",
                    "the pending payment is VOIDED and cannot be released",
                    "pending_payment_reference",
                )
            instruction = self._owner_instruction(pending)
            if instruction.status != "ACTIVE":
                raise _ToolError(
                    "INSTRUCTION_TERMINAL",
                    f"the instruction is {instruction.status} and cannot release a payment",
                    "pending_payment_reference",
                )
            payee = self.config.payees.get(instruction.payee_reference)
            if payee is None or payee.source_status != "ACTIVE":
                raise _ToolError(
                    "PAYEE_NOT_PAYABLE",
                    "the mirrored payee is ARCHIVED in PayeeBook; re-record it as ACTIVE before releasing",
                    "pending_payment_reference",
                )
            account = self.config.funding_accounts.get(instruction.funding_account_reference)
            if account is None or account.status != "ACTIVE":
                raise _ToolError(
                    "FUNDING_ACCOUNT_INACTIVE",
                    "the funding account is not ACTIVE",
                    "pending_payment_reference",
                )
            scheduled = date.fromisoformat(pending.scheduled_date)
            local_now = self._local_now()
            effective, settlement = self._settlement_dates(scheduled, local_now.date())
            now = self._now_iso()
            payment_reference = self._alloc("payments", "payment_seq", "pay_")
            payment = Payment(
                payment_reference=payment_reference,
                pending_payment_reference=pending.pending_payment_reference,
                instruction_reference=instruction.instruction_reference,
                payee_reference=instruction.payee_reference,
                funding_account_reference=instruction.funding_account_reference,
                amount=pending.amount,
                currency=CURRENCY,
                effective_date=effective.isoformat(),
                released_at=now,
                released_local_at=local_now.isoformat(timespec="seconds"),
                settlement_date=settlement.isoformat(),
                status="RELEASED",
            )
            prior_pending = {"status": pending.status, "payment_reference": pending.payment_reference}
            pending.status = "RELEASED"
            pending.released_at = now
            pending.payment_reference = payment_reference
            pending.updated_at = now
            instruction.released_payment_count += 1
            instruction.revision += 1
            instruction.updated_at = now
            released_event = self._new_event(
                instruction.instruction_reference,
                "PENDING_PAYMENT_RELEASED",
                ["status", "released_at", "payment_reference", "released_payment_count", "revision"],
                prior_pending,
                {
                    "status": "RELEASED",
                    "released_at": now,
                    "payment_reference": payment_reference,
                    "released_payment_count": instruction.released_payment_count,
                    "revision": instruction.revision,
                },
                pending_payment_reference=pending.pending_payment_reference,
                payment_reference=payment_reference,
            )
            self.config.payments[payment_reference] = payment
            self.config.events[released_event.event_reference] = released_event
            recorded_event = self._new_event(
                instruction.instruction_reference,
                "PAYMENT_RECORDED",
                ["payment_reference", "amount", "effective_date", "settlement_date", "status"],
                {},
                {
                    "payment_reference": payment_reference,
                    "amount": payment.amount,
                    "effective_date": payment.effective_date,
                    "settlement_date": payment.settlement_date,
                    "status": payment.status,
                },
                pending_payment_reference=pending.pending_payment_reference,
                payment_reference=payment_reference,
            )
            self.config.events[recorded_event.event_reference] = recorded_event
            if instruction.cadence == "MONTHLY":
                anchor_day = date.fromisoformat(instruction.first_scheduled_date).day
                next_date = _shift_months(scheduled, 1, anchor_day)
                next_reference = self._alloc("pending_payments", "pending_seq", "pend_")
                next_pending = PendingPayment(
                    pending_payment_reference=next_reference,
                    instruction_reference=instruction.instruction_reference,
                    sequence_number=pending.sequence_number + 1,
                    amount=instruction.next_amount,
                    currency=CURRENCY,
                    scheduled_date=next_date.isoformat(),
                    status="SCHEDULED",
                    cited_bill_reference=None,
                    created_at=now,
                    updated_at=now,
                )
                prior_instruction = {
                    "pending_payment_reference": None,
                    "next_scheduled_date": instruction.next_scheduled_date,
                    "cited_bill_reference": instruction.cited_bill_reference,
                }
                instruction.pending_payment_reference = next_reference
                instruction.next_scheduled_date = next_date.isoformat()
                instruction.cited_bill_reference = None
                instruction.updated_at = now
                self.config.pending_payments[next_reference] = next_pending
                cycle_event = self._new_event(
                    instruction.instruction_reference,
                    "NEXT_CYCLE_SCHEDULED",
                    ["pending_payment_reference", "next_scheduled_date", "cited_bill_reference", "amount"],
                    prior_instruction,
                    {
                        "pending_payment_reference": next_reference,
                        "next_scheduled_date": next_date.isoformat(),
                        "cited_bill_reference": None,
                        "amount": next_pending.amount,
                    },
                    pending_payment_reference=next_reference,
                )
                self.config.events[cycle_event.event_reference] = cycle_event
            else:
                prior_instruction = {
                    "status": instruction.status,
                    "pending_payment_reference": instruction.pending_payment_reference,
                    "next_scheduled_date": instruction.next_scheduled_date,
                }
                instruction.status = "COMPLETED"
                instruction.pending_payment_reference = None
                instruction.next_scheduled_date = None
                completed_event = self._new_event(
                    instruction.instruction_reference,
                    "NEXT_CYCLE_SCHEDULED",
                    ["status", "pending_payment_reference", "next_scheduled_date"],
                    prior_instruction,
                    {
                        "status": "COMPLETED",
                        "pending_payment_reference": None,
                        "next_scheduled_date": None,
                    },
                    pending_payment_reference=pending.pending_payment_reference,
                    payment_reference=payment_reference,
                )
                self.config.events[completed_event.event_reference] = completed_event
            return self._release_payload(payment)
        except _ToolError as exc:
            return exc.payload()

    @tool
    def cancel_payment_instruction(
        self,
        instruction_reference: str,
        reason_code: CancelReason,
        expected_revision: int,
        note: Optional[str] = None,
    ) -> dict:
        """Cancel an instruction permanently and void its unreleased occurrence; released payments stand.

        Args:
            instruction_reference: Instruction to cancel, e.g. instr_1.
            reason_code: ENTERED_IN_ERROR, PAID_ELSEWHERE, BILLER_CHANGED or HOUSEHOLD_REQUEST.
            expected_revision: The instruction revision the treasurer last read; a stale value is refused.
                Ignored for an already CANCELLED instruction, which returns unchanged.
            note: Note stored on the cancellation and returned as cancel_note.

        Returns:
            dict: the CANCELLED instruction with cancel_reason_code, revision and any voided_pending_payment;
            a COMPLETED instruction is refused with INSTRUCTION_TERMINAL.
        """
        try:
            reference = _require_text(instruction_reference, "instruction_reference", non_blank=True)
            if reason_code not in CANCEL_REASON_CODES:
                raise _ToolError(
                    "INVALID_ARGUMENT",
                    "reason_code must be ENTERED_IN_ERROR, PAID_ELSEWHERE, BILLER_CHANGED or HOUSEHOLD_REQUEST",
                    "reason_code",
                )
            note = _optional_text(note, "note")
            instruction = self._instruction_or_error(reference)
            if instruction.status == "CANCELLED":
                payload = self._instruction_payload(instruction)
                payload["voided_pending_payment"] = self._last_voided_pending(reference)
                return payload
            if instruction.status == "COMPLETED":
                raise _ToolError(
                    "INSTRUCTION_TERMINAL",
                    "a COMPLETED instruction cannot be cancelled",
                    "instruction_reference",
                )
            self._check_revision(instruction, expected_revision)
            now = self._now_iso()
            voided: Optional[PendingPayment] = None
            pending_reference = instruction.pending_payment_reference
            if pending_reference:
                candidate = self.config.pending_payments.get(pending_reference)
                if candidate is not None and candidate.status == "SCHEDULED":
                    voided = candidate
            prior = {
                "status": instruction.status,
                "pending_payment_reference": instruction.pending_payment_reference,
                "next_scheduled_date": instruction.next_scheduled_date,
            }
            if voided is not None:
                voided.status = "VOIDED"
                voided.voided_at = now
                voided.void_reason_code = reason_code
                voided.void_note = note
                voided.updated_at = now
                void_event = self._new_event(
                    reference,
                    "PENDING_PAYMENT_VOIDED",
                    ["status", "voided_at", "void_reason_code", "void_note"],
                    {"status": "SCHEDULED"},
                    {
                        "status": "VOIDED",
                        "voided_at": now,
                        "void_reason_code": reason_code,
                        "void_note": note,
                    },
                    reason_code=reason_code,
                    note=note,
                    pending_payment_reference=voided.pending_payment_reference,
                )
                self.config.events[void_event.event_reference] = void_event
            instruction.status = "CANCELLED"
            instruction.cancelled_at = now
            instruction.cancel_reason_code = reason_code
            instruction.cancel_note = note
            instruction.pending_payment_reference = None
            instruction.next_scheduled_date = None
            instruction.revision += 1
            instruction.updated_at = now
            cancel_event = self._new_event(
                reference,
                "INSTRUCTION_CANCELLED",
                ["status", "cancelled_at", "cancel_reason_code", "cancel_note", "revision"],
                prior,
                {
                    "status": "CANCELLED",
                    "cancelled_at": now,
                    "cancel_reason_code": reason_code,
                    "cancel_note": note,
                    "revision": instruction.revision,
                },
                reason_code=reason_code,
                note=note,
                pending_payment_reference=voided.pending_payment_reference if voided is not None else None,
            )
            self.config.events[cancel_event.event_reference] = cancel_event
            payload = self._instruction_payload(instruction)
            payload["voided_pending_payment"] = voided.model_dump() if voided is not None else None
            return payload
        except _ToolError as exc:
            return exc.payload()

    def _last_voided_pending(self, instruction_reference: str) -> Optional[dict]:
        rows = [
            row
            for row in self.config.pending_payments.values()
            if row.instruction_reference == instruction_reference and row.status == "VOIDED"
        ]
        if not rows:
            return None
        rows.sort(key=lambda item: (item.voided_at or "", item.sequence_number))
        return rows[-1].model_dump()

    @tool
    def schedule_next_pending_payment(
        self,
        instruction_reference: str,
        expected_revision: int,
        scheduled_date: Optional[str] = None,
        cited_bill_reference: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Schedule the following occurrence of an ACTIVE instruction that has no pending payment.

        Args:
            instruction_reference: ACTIVE instruction with no SCHEDULED pending payment, e.g. instr_1.
            expected_revision: The instruction revision the treasurer last read; a stale value is refused.
            scheduled_date: Optional effective date as YYYY-MM-DD in America/Chicago; defaults to the monthly
                anchor in the month after the most recent occurrence, or the voided date for a ONE_TIME plan.
            cited_bill_reference: Optional mirrored CURRENT bill whose amount_due becomes this occurrence's amount
                and the instruction's next_amount.
            note: Note stored on the scheduling event.

        Returns:
            dict: the new SCHEDULED pending payment with its sequence_number and is_overdue plus an instruction
            summary; an instruction that already has a pending occurrence is refused with INVALID_STATE.
        """
        try:
            reference = _require_text(instruction_reference, "instruction_reference", non_blank=True)
            instruction = self._instruction_or_error(reference)
            if instruction.status != "ACTIVE":
                raise _ToolError(
                    "INSTRUCTION_TERMINAL",
                    f"the instruction is {instruction.status} and cannot schedule another occurrence",
                    "instruction_reference",
                )
            if instruction.pending_payment_reference is not None:
                raise _ToolError(
                    "INVALID_STATE",
                    "the instruction already has a SCHEDULED pending payment",
                    "instruction_reference",
                )
            cited_bill_reference = _optional_text(cited_bill_reference, "cited_bill_reference")
            note = _optional_text(note, "note")
            self._check_revision(instruction, expected_revision)
            siblings = [
                row
                for row in self.config.pending_payments.values()
                if row.instruction_reference == reference
            ]
            siblings.sort(key=lambda item: (item.scheduled_date, item.sequence_number))
            anchor_day = date.fromisoformat(instruction.first_scheduled_date).day
            if scheduled_date is not None:
                target = _parse_date(scheduled_date, "scheduled_date")
            elif instruction.cadence == "MONTHLY":
                base = date.fromisoformat(siblings[-1].scheduled_date) if siblings else date.fromisoformat(
                    instruction.first_scheduled_date
                )
                target = _shift_months(base, 1, anchor_day)
            elif siblings:
                target = date.fromisoformat(siblings[-1].scheduled_date)
            else:
                target = date.fromisoformat(instruction.first_scheduled_date)
            if target < self._local_today():
                raise _ToolError(
                    "DATE_IN_PAST",
                    "the scheduled date cannot precede the current America/Chicago local date",
                    "scheduled_date",
                )
            amount = instruction.next_amount
            if cited_bill_reference is not None:
                bill = self.config.bills.get(cited_bill_reference)
                if bill is None:
                    raise _ToolError(
                        "NOT_FOUND",
                        "cited_bill_reference is not mirrored in PayQueue; record the bill first",
                        "cited_bill_reference",
                    )
                if bill.source_status != "CURRENT" or not bill.is_current_version:
                    raise _ToolError(
                        "BILL_NOT_CURRENT",
                        "the cited bill is not CURRENT with is_current_version true",
                        "cited_bill_reference",
                    )
                if bill.payee_reference != instruction.payee_reference:
                    raise _ToolError(
                        "AMOUNT_MISMATCH",
                        "the cited bill belongs to a different payee than the instruction",
                        "cited_bill_reference",
                    )
                amount = bill.amount_due
            sequence = max([row.sequence_number for row in siblings], default=0) + 1
            now = self._now_iso()
            pending_reference = self._alloc("pending_payments", "pending_seq", "pend_")
            pending = PendingPayment(
                pending_payment_reference=pending_reference,
                instruction_reference=reference,
                sequence_number=sequence,
                amount=amount,
                currency=CURRENCY,
                scheduled_date=target.isoformat(),
                status="SCHEDULED",
                cited_bill_reference=cited_bill_reference,
                created_at=now,
                updated_at=now,
            )
            prior = {
                "pending_payment_reference": None,
                "next_scheduled_date": instruction.next_scheduled_date,
                "next_amount": instruction.next_amount,
                "cited_bill_reference": instruction.cited_bill_reference,
            }
            instruction.pending_payment_reference = pending_reference
            instruction.next_scheduled_date = target.isoformat()
            instruction.next_amount = amount
            instruction.cited_bill_reference = cited_bill_reference
            instruction.revision += 1
            instruction.updated_at = now
            self.config.pending_payments[pending_reference] = pending
            event = self._new_event(
                reference,
                "PENDING_PAYMENT_SCHEDULED",
                ["pending_payment_reference", "next_scheduled_date", "next_amount", "cited_bill_reference", "revision"],
                prior,
                {
                    "pending_payment_reference": pending_reference,
                    "next_scheduled_date": target.isoformat(),
                    "next_amount": amount,
                    "cited_bill_reference": cited_bill_reference,
                    "revision": instruction.revision,
                },
                note=note,
                pending_payment_reference=pending_reference,
            )
            self.config.events[event.event_reference] = event
            payload = self._pending_payload(pending)
            payload["instruction"] = self._instruction_summary(instruction)
            return payload
        except _ToolError as exc:
            return exc.payload()

    @tool
    def get_payment(self, payment_reference: str) -> dict:
        """Read one released payment by its reference for reconciliation against a cleared debit.

        Args:
            payment_reference: Reference returned by release_pending_payment, e.g. pay_1.

        Returns:
            dict: the payment with amount, currency, effective_date, released_at, released_local_at,
            settlement_date and status RELEASED, or a NOT_FOUND error envelope.
        """
        try:
            payment_reference = _require_text(payment_reference, "payment_reference", non_blank=True)
            payment = self.config.payments.get(payment_reference)
            if payment is None:
                raise _ToolError("NOT_FOUND", "payment_reference does not exist", "payment_reference")
            return payment.model_dump()
        except _ToolError as exc:
            return exc.payload()

    @tool
    def list_payments(
        self,
        instruction_reference: Optional[str] = None,
        payee_reference: Optional[str] = None,
        settlement_date_from: Optional[str] = None,
        settlement_date_to: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List released payments by instruction, payee or settlement-date window.

        Args:
            instruction_reference: Restrict to payments released from this instruction.
            payee_reference: Restrict to this payee.
            settlement_date_from: Inclusive lower bound on settlement_date as YYYY-MM-DD.
            settlement_date_to: Inclusive upper bound on settlement_date as YYYY-MM-DD.
            limit: Page size, default 20, maximum 100.
            offset: Number of rows to skip, default 0.

        Returns:
            dict: items ordered by released_at then pending_payment_reference with amount, effective_date and
            settlement_date, plus total_count, limit and offset.
        """
        try:
            for name, value in (
                ("instruction_reference", instruction_reference),
                ("payee_reference", payee_reference),
            ):
                if value is not None:
                    _require_text(value, name)
            lower = _parse_date(settlement_date_from, "settlement_date_from").isoformat() if settlement_date_from is not None else None
            upper = _parse_date(settlement_date_to, "settlement_date_to").isoformat() if settlement_date_to is not None else None
            checked_limit, checked_offset = self._page_bounds(limit, offset, 100)
            rows: List[Payment] = []
            for key in sorted(self.config.payments):
                row = self.config.payments[key]
                if instruction_reference is not None and row.instruction_reference != instruction_reference:
                    continue
                if payee_reference is not None and row.payee_reference != payee_reference:
                    continue
                if lower is not None and row.settlement_date < lower:
                    continue
                if upper is not None and row.settlement_date > upper:
                    continue
                rows.append(row)
            rows.sort(key=lambda item: (item.released_at, item.pending_payment_reference, item.payment_reference))
            page = rows[checked_offset:checked_offset + checked_limit]
            return {
                "items": [row.model_dump() for row in page],
                "total_count": len(rows),
                "limit": checked_limit,
                "offset": checked_offset,
            }
        except _ToolError as exc:
            return exc.payload()

    @tool
    def list_instruction_events(
        self,
        instruction_reference: str,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read the append-only event trail of one instruction with prior and new values.

        Args:
            instruction_reference: Instruction whose trail is read, e.g. instr_1.
            limit: Page size, default 50, maximum 200.
            offset: Number of events to skip, default 0.

        Returns:
            dict: items in occurrence order with event_type, pending_payment_reference, payment_reference,
            changed_fields, prior_values, new_values, reason_code, note and occurred_at, plus total_count.
        """
        try:
            reference = _require_text(instruction_reference, "instruction_reference", non_blank=True)
            self._instruction_or_error(reference)
            checked_limit, checked_offset = self._page_bounds(limit, offset, 200)
            rows = [row for row in self.config.events.values() if row.instruction_reference == reference]
            rows.sort(key=lambda item: (item.occurred_at, _event_order(item.event_reference)))
            page = rows[checked_offset:checked_offset + checked_limit]
            return {
                "items": [row.model_dump() for row in page],
                "total_count": len(rows),
                "limit": checked_limit,
                "offset": checked_offset,
            }
        except _ToolError as exc:
            return exc.payload()


TOOL_CLASS = PayQueue
