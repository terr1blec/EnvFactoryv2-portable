"""ClientBilling — MapleAdvisory billing analyst console for client engagements and AR."""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, ValidationError, model_validator

from src.utils.decorator import tool

try:  # pragma: no cover - depends on tzdata availability
    from zoneinfo import ZoneInfo

    _NY_TZ = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _NY_TZ = timezone(timedelta(hours=-5))

EMPLOYEE_IDS = ("EMP-0142", "EMP-0207")
ROLE_CODES = ("PARTNER", "MANAGER", "SENIOR_CONSULTANT", "CONSULTANT", "ANALYST")
EXPENSE_CATEGORIES = ("TRAVEL", "MEALS", "LODGING", "SUPPLIES", "OTHER")
CREDIT_REASONS = ("RATE_ERROR", "TIME_ERROR", "SCOPE_DISPUTE", "EXPENSE_CORRECTION", "GOODWILL")
CLOSE_PERIOD = "2026-09"
CLOSE_PERIOD_END = date(2026, 9, 30)
CLOSE_PERIOD_START = date(2026, 9, 1)
AR_AGING_ID = "AR-2026-09"

_CENT = Decimal("0.01")
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ISO_PERIOD = re.compile(r"^\d{4}-\d{2}$")

RoleCode = Literal["PARTNER", "MANAGER", "SENIOR_CONSULTANT", "CONSULTANT", "ANALYST"]
Category = Literal["TRAVEL", "MEALS", "LODGING", "SUPPLIES", "OTHER"]
CreditReason = Literal["RATE_ERROR", "TIME_ERROR", "SCOPE_DISPUTE", "EXPENSE_CORRECTION", "GOODWILL"]


# ---------------------------------------------------------------------------
# refusals and value helpers
# ---------------------------------------------------------------------------


class _Refusal(Exception):
    """A controlled refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: str):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        return {"error": True, "code": self.code, "message": self.message, "field": self.field}


def _dec(value: Union[int, float, str, Decimal]) -> Decimal:
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):
        raise InvalidOperation("boolean is not a decimal amount")
    return Decimal(str(value))


def _money(value: Union[int, float, str, Decimal]) -> Decimal:
    return _dec(value).quantize(_CENT, rounding=ROUND_HALF_UP)


def _cash(value: Union[int, float, str, Decimal]) -> float:
    return float(_money(value))


def _two_dp(value: Decimal) -> bool:
    if not value.is_finite():
        return False
    try:
        return value == value.quantize(_CENT, rounding=ROUND_HALF_UP) and value.as_tuple().exponent >= -2
    except (InvalidOperation, ValueError):
        return False


def _want_str(value, field: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a string; received {type(value).__name__}.", field)
    if not allow_empty and not value.strip():
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a non-empty string.", field)
    return value


def _opt_str(value, field: str) -> Optional[str]:
    if value is None:
        return None
    return _want_str(value, field)


def _want_int(value, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be an integer; received {type(value).__name__}.", field)
    if minimum is not None and value < minimum:
        raise _Refusal("VALIDATION_ERROR", f"{field} must be {minimum} or greater; received {value}.", field)
    if maximum is not None and value > maximum:
        raise _Refusal("VALIDATION_ERROR", f"{field} must be {maximum} or less; received {value}.", field)
    return value


def _want_number(value, field: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a number; received {type(value).__name__}.", field)
    if not math.isfinite(float(value)):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a finite number.", field)
    try:
        return _dec(value)
    except (InvalidOperation, ValueError):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a decimal number.", field)


def _want_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be true or false; received {type(value).__name__}.", field)
    return value


def _want_list(value, field: str) -> list:
    if not isinstance(value, list):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be an array; received {type(value).__name__}.", field)
    return value


def _parse_date(value, field: str) -> date:
    if not isinstance(value, str) or not _ISO_DATE.match(value):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a calendar date in YYYY-MM-DD format.", field)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _Refusal("VALIDATION_ERROR", f"{field} is not a real calendar date; supply a valid YYYY-MM-DD date.", field)


def _parse_instant(value, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be an ISO 8601 timestamp with a timezone offset.", field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal("VALIDATION_ERROR", f"{field} must be an ISO 8601 timestamp such as 2026-09-30T18:00:00Z.", field)
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise _Refusal("VALIDATION_ERROR", f"{field} must include a timezone offset (Z or ±HH:MM).", field)
    return moment


def _alloc(state: "MainModel", counter: str, prefix: str, width: int, taken) -> tuple:
    number = getattr(state, counter)
    while True:
        number += 1
        candidate = f"{prefix}{number:0{width}d}"
        if candidate not in taken:
            return candidate, number


def _charge_ref_parts(ref, code: str) -> tuple:
    if not isinstance(ref, dict):
        raise _Refusal(code, "Each charge_ref must be an object with charge_id and version.", "charge_refs")
    charge_id = ref.get("charge_id")
    version = ref.get("version")
    if not isinstance(charge_id, str) or not charge_id.strip():
        raise _Refusal(code, "Each charge_ref needs a non-empty string charge_id.", "charge_refs")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise _Refusal(code, "Each charge_ref needs an integer version of 1 or more.", "charge_refs")
    return charge_id, version


# ---------------------------------------------------------------------------
# database schema
# ---------------------------------------------------------------------------


class Client(BaseModel):
    client_id: str = Field(description="Exact case-sensitive client ID such as C-0142.")
    legal_name: str = Field(description="Legal billing name of the client.")
    payment_terms_days: int = Field(default=30, ge=0, description="Calendar days from invoice issue date to due date.")
    currency: str = Field(default="USD", description="Billing currency; always USD.")


class Engagement(BaseModel):
    engagement_id: str = Field(description="Exact engagement ID such as ENG-2026-0142.")
    client_id: str = Field(description="Owning client ID; must exist in clients.")
    name: str = Field(description="Engagement name.")
    fee_arrangement: Literal["TIME_AND_MATERIALS", "FIXED_FEE"] = Field(description="Fee arrangement of the engagement.")
    start_date: str = Field(description="First date time may be recorded, America/New_York.")
    end_date: str = Field(description="Last date time may be recorded, America/New_York.")
    status: Literal["OPEN", "CLOSED"] = Field(default="OPEN", description="Only OPEN engagements accept time and drafts.")

    @model_validator(mode="after")
    def _window(self) -> "Engagement":
        if self.end_date < self.start_date:
            raise ValueError("end_date must not precede start_date")
        return self


class RateCard(BaseModel):
    rate_id: str = Field(description="Local rate row ID such as RATE-0001.")
    engagement_id: str = Field(description="Engagement whose time uses this rate.")
    role_code: RoleCode = Field(description="Role priced by this row.")
    hourly_rate: float = Field(gt=0, description="USD per hour, two decimals, greater than zero.")
    effective_from: str = Field(description="Inclusive first effective date, America/New_York.")
    effective_to: Optional[str] = Field(default=None, description="Inclusive last effective date; null means open-ended.")


class TimeEntry(BaseModel):
    time_entry_id: str = Field(description="Generated ID such as TE-2026-0001.")
    engagement_id: str = Field(description="Engagement being billed.")
    client_id: str = Field(description="Client derived from the engagement.")
    employee_id: Literal["EMP-0142", "EMP-0207"] = Field(description="Employee who performed the work.")
    work_date: str = Field(description="Calendar date worked, America/New_York.")
    hours: float = Field(gt=0, le=24, description="Decimal hours, at most two decimals, at most 24.")
    role_code: RoleCode = Field(description="Role used for the rate lookup.")
    hourly_rate: float = Field(gt=0, description="USD per hour retained at creation from the effective rate row.")
    billable: bool = Field(description="Whether the time may be selected for an invoice.")
    approval_status: Literal["APPROVED", "VOID"] = Field(default="APPROVED", description="APPROVED or VOID.")
    approved_by: str = Field(description="Approver identity.")
    approved_at: str = Field(description="Timezone-aware approval instant.")
    billing_state: Literal["UNBILLED", "BILLED"] = Field(default="UNBILLED", description="UNBILLED or BILLED.")
    invoice_id: Optional[str] = Field(default=None, description="Issued invoice that consumed the entry; null while UNBILLED.")


class ChargeRef(BaseModel):
    charge_id: str = Field(description="Received billable expense charge ID.")
    version: int = Field(ge=1, description="Received charge version.")


class InvoiceDraft(BaseModel):
    draft_id: str = Field(description="Generated draft ID such as DRF-2026-0001.")
    client_id: str = Field(description="Client derived from the engagement.")
    engagement_id: str = Field(description="Engagement being billed.")
    issue_date: str = Field(description="Proposed issue date, America/New_York.")
    time_entry_ids: List[str] = Field(default_factory=list, description="Selected unbilled approved billable time entry IDs.")
    charge_refs: List[ChargeRef] = Field(default_factory=list, description="Selected current approved billable charge versions.")
    status: Literal["DRAFT"] = Field(default="DRAFT", description="Always DRAFT; a draft consumes no invoice number.")


class InvoiceLine(BaseModel):
    line_type: Literal["TIME", "EXPENSE", "OPENING_BALANCE"] = Field(description="Kind of invoice line.")
    description: Optional[str] = Field(default=None, description="Line description for opening-balance lines.")
    amount: float = Field(description="USD line amount, two decimals.")
    time_entry_id: Optional[str] = Field(default=None, description="Billed time entry for TIME lines.")
    hours: Optional[float] = Field(default=None, description="Billed hours for TIME lines.")
    hourly_rate: Optional[float] = Field(default=None, description="USD per hour for TIME lines.")
    role_code: Optional[str] = Field(default=None, description="Role code for TIME lines.")
    charge_id: Optional[str] = Field(default=None, description="Received charge ID for EXPENSE lines.")
    charge_version: Optional[int] = Field(default=None, description="Received charge version for EXPENSE lines.")
    expense_date: Optional[str] = Field(default=None, description="Expense date for EXPENSE lines.")
    category: Optional[str] = Field(default=None, description="Expense category for EXPENSE lines.")


class Invoice(BaseModel):
    invoice_id: str = Field(description="INV-YYYY-NNNN assigned once from the invoice sequence.")
    version: int = Field(default=1, description="Always 1; an issued invoice is never reversioned.")
    client_id: str = Field(description="Billed client.")
    engagement_id: str = Field(description="Billed engagement.")
    issue_date: str = Field(description="Invoice issue date, America/New_York.")
    due_date: str = Field(description="issue_date plus the client payment_terms_days.")
    currency: str = Field(default="USD", description="Always USD.")
    lines: List[InvoiceLine] = Field(default_factory=list, description="Invoice lines that sum to total.")
    total: float = Field(description="Exact sum of the rounded line amounts, USD two decimals.")
    status: Literal["ISSUED"] = Field(default="ISSUED", description="ISSUED; an issued invoice is terminal.")


class CreditMemo(BaseModel):
    credit_memo_id: str = Field(description="CM-YYYY-NNNN from the separate credit memo sequence.")
    invoice_id: str = Field(description="Issued invoice being corrected.")
    invoice_version: int = Field(ge=1, description="Version of the corrected invoice.")
    issue_date: str = Field(description="Credit memo issue date, America/New_York.")
    amount: float = Field(gt=0, description="Positive USD credit amount, two decimals.")
    reason: CreditReason = Field(description="Closed reason catalogue for the credit.")
    status: Literal["ISSUED", "VOID"] = Field(default="ISSUED", description="ISSUED or VOID.")


class BillableExpenseCharge(BaseModel):
    charge_id: str = Field(description="Producer billable charge ID.")
    version: int = Field(ge=1, description="Positive producer version.")
    report_id: str = Field(description="Source ExpenseReview report ID.")
    employee_id: str = Field(description="Employee who incurred the expense.")
    client_id: str = Field(description="Client to be billed.")
    engagement_id: str = Field(description="Engagement to be billed.")
    expense_date: str = Field(description="Expense date, America/New_York.")
    category: Category = Field(description="Expense category.")
    amount: float = Field(gt=0, description="USD amount, two decimals, greater than zero.")
    currency: str = Field(default="USD", description="Always USD.")
    billable: bool = Field(description="Producer scope requires true.")
    status: Literal["APPROVED", "VOID"] = Field(description="APPROVED or VOID.")


class CashApplication(BaseModel):
    application_id: str = Field(description="Local application ID such as APP-2026-0001.")
    receipt_id: str = Field(description="Received cash receipt that funds the application.")
    client_id: str = Field(description="Client of the receipt.")
    invoice_id: Optional[str] = Field(default=None, description="Invoice the cash applies to.")
    invoice_version: Optional[int] = Field(default=None, description="Version of that invoice.")
    applied_amount: float = Field(description="USD applied; positive for cash, negative for a bank reversal.")
    applied_at: str = Field(description="Timezone-aware instant the application was recorded.")
    state: Literal["APPLIED", "REVERSED"] = Field(default="APPLIED", description="APPLIED or REVERSED.")


class CashReceipt(BaseModel):
    receipt_id: str = Field(description="Producer receipt ID.")
    version: int = Field(default=1, description="Always 1.")
    client_id: str = Field(description="Client whose cash was received.")
    invoice_id: Optional[str] = Field(default=None, description="Named invoice, or null for unapplied cash.")
    invoice_version: Optional[int] = Field(default=None, description="Named invoice version, or null.")
    receipt_date: str = Field(description="Bank receipt date, America/New_York.")
    amount: float = Field(description="USD two decimals; positive for CLEARED, negative for REVERSED.")
    currency: str = Field(default="USD", description="Always USD.")
    method: Literal["ACH", "WIRE", "CHECK"] = Field(description="ACH, WIRE or CHECK.")
    bank_reference: str = Field(description="Bank reference; a REVERSED receipt names the original receipt.")
    status: Literal["CLEARED", "REVERSED"] = Field(description="CLEARED or REVERSED.")


class ARAgingSnapshot(BaseModel):
    aging_id: str = Field(description="AR-YYYY-MM.")
    version: int = Field(ge=1, description="Positive snapshot version.")
    period: str = Field(description="YYYY-MM period.")
    as_of_date: str = Field(description="Period end the snapshot was computed at.")
    currency: str = Field(default="USD", description="Always USD.")
    total_ar: float = Field(description="USD total of positive open balances.")
    current_amount: float = Field(description="USD not yet past due.")
    days_30: float = Field(description="USD 1-30 days past due.")
    days_60: float = Field(description="USD 31-60 days past due.")
    days_90_plus: float = Field(description="USD 61 or more days past due.")
    status: Literal["FINAL", "SUPERSEDED"] = Field(default="FINAL", description="FINAL or SUPERSEDED.")


def _seed_clients() -> Dict[str, Client]:
    return {
        "C-0142": Client(client_id="C-0142", legal_name="Cape Fear Utilities", payment_terms_days=30, currency="USD"),
        "C-0187": Client(client_id="C-0187", legal_name="Piedmont Health Alliance", payment_terms_days=30, currency="USD"),
    }


def _seed_engagements() -> Dict[str, Engagement]:
    return {
        "ENG-2026-0142": Engagement(
            engagement_id="ENG-2026-0142",
            client_id="C-0142",
            name="Cape Fear grid modernization",
            fee_arrangement="TIME_AND_MATERIALS",
            start_date="2026-01-01",
            end_date="2026-12-31",
            status="OPEN",
        ),
        "ENG-2026-0187": Engagement(
            engagement_id="ENG-2026-0187",
            client_id="C-0187",
            name="Piedmont Health operating model",
            fee_arrangement="TIME_AND_MATERIALS",
            start_date="2026-07-01",
            end_date="2026-12-31",
            status="OPEN",
        ),
    }


def _seed_rates() -> Dict[str, RateCard]:
    rows = [
        ("RATE-0001", "ENG-2026-0142", "PARTNER", 385.00, "2026-01-01"),
        ("RATE-0002", "ENG-2026-0142", "MANAGER", 265.00, "2026-01-01"),
        ("RATE-0003", "ENG-2026-0142", "CONSULTANT", 165.00, "2026-01-01"),
        ("RATE-0004", "ENG-2026-0187", "MANAGER", 285.00, "2026-07-01"),
        ("RATE-0005", "ENG-2026-0187", "SENIOR_CONSULTANT", 215.00, "2026-07-01"),
        ("RATE-0006", "ENG-2026-0187", "ANALYST", 125.00, "2026-07-01"),
    ]
    return {
        rate_id: RateCard(
            rate_id=rate_id,
            engagement_id=engagement_id,
            role_code=role_code,
            hourly_rate=hourly_rate,
            effective_from=effective_from,
            effective_to=None,
        )
        for rate_id, engagement_id, role_code, hourly_rate, effective_from in rows
    }


def _seed_invoices() -> Dict[str, Invoice]:
    invoice = Invoice(
        invoice_id="INV-2026-0141",
        version=1,
        client_id="C-0142",
        engagement_id="ENG-2026-0142",
        issue_date="2026-09-30",
        due_date="2026-10-30",
        currency="USD",
        lines=[InvoiceLine(line_type="OPENING_BALANCE", description="Opening receivable", amount=48750.00)],
        total=48750.00,
        status="ISSUED",
    )
    return {invoice.invoice_id: invoice}


class MainModel(BaseModel):
    current_time: str = Field(default="2026-10-01T13:00:00+00:00", description="Current instant stamped on new records.")
    clients: Dict[str, Client] = Field(default_factory=_seed_clients, description="Bill-to clients keyed by client_id.")
    client_seq: int = Field(default=187, ge=0, description="Last issued C-NNNN client number.")
    engagements: Dict[str, Engagement] = Field(default_factory=_seed_engagements, description="Engagements keyed by engagement_id.")
    engagement_seq: int = Field(default=187, ge=0, description="Last issued ENG-YYYY-NNNN engagement number.")
    rate_cards: Dict[str, RateCard] = Field(default_factory=_seed_rates, description="Effective-dated rate rows keyed by rate_id.")
    rate_seq: int = Field(default=6, ge=0, description="Last issued RATE-NNNN rate number.")
    time_entries: Dict[str, TimeEntry] = Field(default_factory=dict, description="Approved time entries keyed by time_entry_id.")
    time_entry_seq: int = Field(default=0, ge=0, description="Last issued TE-YYYY-NNNN time entry number.")
    invoice_drafts: Dict[str, InvoiceDraft] = Field(default_factory=dict, description="Editable invoice drafts keyed by draft_id.")
    draft_seq: int = Field(default=0, ge=0, description="Last issued DRF-YYYY-NNNN draft number.")
    invoices: Dict[str, Invoice] = Field(default_factory=_seed_invoices, description="Issued invoices keyed by invoice_id.")
    invoice_seq: int = Field(default=141, ge=0, description="Last issued INV-YYYY-NNNN invoice number.")
    credit_memos: Dict[str, CreditMemo] = Field(default_factory=dict, description="Credit memos keyed by credit_memo_id.")
    credit_memo_seq: int = Field(default=0, ge=0, description="Last issued CM-YYYY-NNNN credit memo number.")
    cash_applications: Dict[str, CashApplication] = Field(default_factory=dict, description="Local cash applications keyed by application_id.")
    application_seq: int = Field(default=0, ge=0, description="Last issued APP-YYYY-NNNN application number.")
    billable_charges: List[BillableExpenseCharge] = Field(default_factory=list, description="Every received billable expense version.")
    cash_receipts: Dict[str, CashReceipt] = Field(default_factory=dict, description="Received cash receipts keyed by receipt_id.")
    ar_aging_snapshots: List[ARAgingSnapshot] = Field(default_factory=list, description="Every AR aging snapshot version.")


AUTHORING_POLICY = {
    "seed": [
        "/clients",
        "/engagements",
        "/rate_cards",
        "/time_entries",
        "/invoice_drafts",
        "/invoices",
        "/credit_memos",
        "/cash_applications",
        "/billable_charges",
        "/cash_receipts",
        "/ar_aging_snapshots",
    ],
    "advance": ["/billable_charges", "/cash_receipts"],
    "protected": [
        "/clients/*/client_id",
        "/engagements/*/engagement_id",
        "/rate_cards/*/rate_id",
        "/time_entries/*/time_entry_id",
        "/time_entries/*/engagement_id",
        "/time_entries/*/client_id",
        "/time_entries/*/employee_id",
        "/time_entries/*/work_date",
        "/time_entries/*/hours",
        "/time_entries/*/hourly_rate",
        "/invoices/*/invoice_id",
        "/invoices/*/version",
        "/invoices/*/client_id",
        "/invoices/*/engagement_id",
        "/invoices/*/issue_date",
        "/invoices/*/due_date",
        "/invoices/*/lines",
        "/invoices/*/total",
        "/invoices/*/status",
        "/credit_memos/*/credit_memo_id",
        "/credit_memos/*/invoice_id",
        "/credit_memos/*/invoice_version",
        "/credit_memos/*/amount",
        "/credit_memos/*/reason",
        "/billable_charges/*/charge_id",
        "/billable_charges/*/version",
        "/cash_receipts/*/receipt_id",
        "/cash_receipts/*/version",
        "/cash_receipts/*/client_id",
        "/cash_receipts/*/receipt_date",
        "/cash_receipts/*/amount",
        "/cash_receipts/*/currency",
        "/cash_receipts/*/method",
        "/cash_receipts/*/bank_reference",
        "/cash_receipts/*/status",
        "/ar_aging_snapshots/*/aging_id",
        "/ar_aging_snapshots/*/version",
    ],
    "collections": {
        "/clients": {"key": "client_id", "counter": "/client_seq", "counter_prefix": "C-"},
        "/engagements": {"key": "engagement_id", "counter": "/engagement_seq", "counter_prefix": "ENG-2026-"},
        "/rate_cards": {"key": "rate_id", "counter": "/rate_seq", "counter_prefix": "RATE-"},
        "/time_entries": {"key": "time_entry_id", "counter": "/time_entry_seq", "counter_prefix": "TE-2026-"},
        "/invoice_drafts": {"key": "draft_id", "counter": "/draft_seq", "counter_prefix": "DRF-2026-"},
        "/invoices": {"key": "invoice_id", "counter": "/invoice_seq", "counter_prefix": "INV-2026-"},
        "/credit_memos": {"key": "credit_memo_id", "counter": "/credit_memo_seq", "counter_prefix": "CM-2026-"},
        "/cash_applications": {"key": "application_id", "counter": "/application_seq", "counter_prefix": "APP-2026-"},
        "/cash_receipts": {"key": "receipt_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring; never mutates its inputs."""
    clients = after.get("clients") or {}
    engagements = after.get("engagements") or {}
    rate_cards = after.get("rate_cards") or {}
    time_entries = after.get("time_entries") or {}
    drafts = after.get("invoice_drafts") or {}
    invoices = after.get("invoices") or {}
    credit_memos = after.get("credit_memos") or {}
    applications = after.get("cash_applications") or {}
    charges = after.get("billable_charges") or []
    receipts = after.get("cash_receipts") or {}
    snapshots = after.get("ar_aging_snapshots") or []

    def as_date(value, label: str) -> date:
        if not isinstance(value, str) or not _ISO_DATE.match(value):
            raise ValueError(f"{label} must be a YYYY-MM-DD date; got {value!r}")
        try:
            return date.fromisoformat(value)
        except ValueError:
            raise ValueError(f"{label} is not a real calendar date; got {value!r}")

    def as_money(value, label: str) -> Decimal:
        try:
            amount = _money(value)
        except (InvalidOperation, TypeError, ValueError):
            raise ValueError(f"{label} must be a two-decimal USD amount; got {value!r}")
        if not amount.is_finite():
            raise ValueError(f"{label} must be a finite USD amount; got {value!r}")
        return amount

    for key, engagement in engagements.items():
        if engagement.get("client_id") not in clients:
            raise ValueError(
                f"engagement {key} names unknown client_id {engagement.get('client_id')!r}; "
                "add that client before the engagement"
            )
        if as_date(engagement.get("end_date"), f"engagement {key} end_date") < as_date(
            engagement.get("start_date"), f"engagement {key} start_date"
        ):
            raise ValueError(f"engagement {key} end_date must not precede start_date")

    ordered_rates = sorted(rate_cards.values(), key=lambda row: str(row.get("rate_id")))
    for index, row in enumerate(ordered_rates):
        rate_id = row.get("rate_id")
        if row.get("engagement_id") not in engagements:
            raise ValueError(
                f"rate card {rate_id} names unknown engagement_id {row.get('engagement_id')!r}; "
                "add that engagement first"
            )
        start = as_date(row.get("effective_from"), f"rate card {rate_id} effective_from")
        raw_end = row.get("effective_to")
        end = as_date(raw_end, f"rate card {rate_id} effective_to") if raw_end else None
        if end is not None and end < start:
            raise ValueError(f"rate card {rate_id} effective_to must not precede effective_from")
        for other in ordered_rates[index + 1 :]:
            if other.get("engagement_id") != row.get("engagement_id") or other.get("role_code") != row.get("role_code"):
                continue
            other_start = as_date(other.get("effective_from"), f"rate card {other.get('rate_id')} effective_from")
            raw_other_end = other.get("effective_to")
            other_end = as_date(raw_other_end, f"rate card {other.get('rate_id')} effective_to") if raw_other_end else None
            if (end is None or other_start <= end) and (other_end is None or start <= other_end):
                raise ValueError(
                    f"rate cards {rate_id} and {other.get('rate_id')} overlap for engagement "
                    f"{row.get('engagement_id')} role {row.get('role_code')}; set effective windows that do not overlap"
                )

    for key, entry in time_entries.items():
        engagement = engagements.get(entry.get("engagement_id"))
        if engagement is None:
            raise ValueError(f"time entry {key} names unknown engagement_id {entry.get('engagement_id')!r}")
        if entry.get("client_id") != engagement.get("client_id"):
            raise ValueError(
                f"time entry {key} client_id must equal engagement {entry.get('engagement_id')} client_id "
                f"{engagement.get('client_id')!r}; got {entry.get('client_id')!r}"
            )
        hours = entry.get("hours")
        if isinstance(hours, bool) or not isinstance(hours, (int, float)) or not 0 < float(hours) <= 24:
            raise ValueError(f"time entry {key} hours must be greater than 0 and at most 24; got {hours!r}")
        if as_money(entry.get("hourly_rate"), f"time entry {key} hourly_rate") <= 0:
            raise ValueError(f"time entry {key} hourly_rate must be greater than 0")
        if entry.get("billing_state") == "BILLED" and entry.get("invoice_id") not in invoices:
            raise ValueError(
                f"time entry {key} is BILLED but invoice_id {entry.get('invoice_id')!r} is not a held invoice"
            )

    for key, draft in drafts.items():
        engagement = engagements.get(draft.get("engagement_id"))
        if engagement is None:
            raise ValueError(f"draft {key} names unknown engagement_id {draft.get('engagement_id')!r}")
        if draft.get("client_id") != engagement.get("client_id"):
            raise ValueError(
                f"draft {key} client_id must equal engagement client_id {engagement.get('client_id')!r}; "
                f"got {draft.get('client_id')!r}"
            )
        if not (draft.get("time_entry_ids") or draft.get("charge_refs")):
            raise ValueError(f"draft {key} selects no time entries and no charges; add at least one")
        for time_entry_id in draft.get("time_entry_ids") or []:
            entry = time_entries.get(time_entry_id)
            if entry is None:
                raise ValueError(f"draft {key} references unknown time_entry_id {time_entry_id!r}")
            if entry.get("engagement_id") != draft.get("engagement_id"):
                raise ValueError(
                    f"draft {key} time entry {time_entry_id} belongs to engagement "
                    f"{entry.get('engagement_id')!r}, not {draft.get('engagement_id')!r}"
                )
        for ref in draft.get("charge_refs") or []:
            charge_id = (ref or {}).get("charge_id")
            version = (ref or {}).get("version")
            if not isinstance(charge_id, str) or not charge_id.strip() or not isinstance(version, int):
                raise ValueError(
                    f"draft {key} charge_refs entries need a non-empty charge_id and an integer version; "
                    f"got {ref!r}"
                )

    for key, invoice in invoices.items():
        if invoice.get("invoice_id") != key:
            raise ValueError(f"invoice stored under {key} has invoice_id {invoice.get('invoice_id')!r}")
        if invoice.get("client_id") not in clients:
            raise ValueError(f"invoice {key} names unknown client_id {invoice.get('client_id')!r}")
        if invoice.get("engagement_id") not in engagements:
            raise ValueError(f"invoice {key} names unknown engagement_id {invoice.get('engagement_id')!r}")
        total = as_money(invoice.get("total"), f"invoice {key} total")
        line_sum = sum(
            (as_money(line.get("amount"), f"invoice {key} line amount") for line in invoice.get("lines") or []),
            Decimal("0"),
        )
        if total != line_sum:
            raise ValueError(
                f"invoice {key} total {total} must equal the sum of its line amounts {line_sum}; "
                "lines and total must agree"
            )
        if as_date(invoice.get("due_date"), f"invoice {key} due_date") < as_date(
            invoice.get("issue_date"), f"invoice {key} issue_date"
        ):
            raise ValueError(f"invoice {key} due_date must not precede issue_date")

    credited: Dict[str, Decimal] = {}
    for key, memo in credit_memos.items():
        if memo.get("credit_memo_id") != key:
            raise ValueError(f"credit memo stored under {key} has credit_memo_id {memo.get('credit_memo_id')!r}")
        invoice = invoices.get(memo.get("invoice_id"))
        if invoice is None:
            raise ValueError(
                f"credit memo {key} names unknown invoice_id {memo.get('invoice_id')!r}; "
                "credits must name a held issued invoice"
            )
        if int(memo.get("invoice_version") or 0) != int(invoice.get("version") or 0):
            raise ValueError(
                f"credit memo {key} invoice_version {memo.get('invoice_version')!r} must equal invoice "
                f"{memo.get('invoice_id')} version {invoice.get('version')!r}"
            )
        if memo.get("status") == "ISSUED":
            credited[invoice["invoice_id"]] = credited.get(invoice["invoice_id"], Decimal("0")) + as_money(
                memo.get("amount"), f"credit memo {key} amount"
            )
    for invoice_id, credited_total in credited.items():
        invoice_total = as_money(invoices[invoice_id].get("total"), f"invoice {invoice_id} total")
        if credited_total > invoice_total:
            raise ValueError(
                f"invoice {invoice_id} carries {credited_total} of ISSUED credit memos, more than its total "
                f"{invoice_total}; void a credit memo or lower the amount"
            )

    for key, application in applications.items():
        if application.get("application_id") != key:
            raise ValueError(f"cash application stored under {key} has application_id {application.get('application_id')!r}")
        receipt = receipts.get(application.get("receipt_id"))
        if receipt is None:
            raise ValueError(
                f"cash application {key} names unknown receipt_id {application.get('receipt_id')!r}"
            )
        applied = as_money(application.get("applied_amount"), f"cash application {key} applied_amount")
        if applied == 0:
            raise ValueError(f"cash application {key} applied_amount must not be zero")
        if application.get("state") == "APPLIED":
            if applied > 0 and receipt.get("status") != "CLEARED":
                raise ValueError(
                    f"cash application {key} is APPLIED with positive amount {applied}, so receipt "
                    f"{receipt.get('receipt_id')} must be CLEARED; got {receipt.get('status')!r}"
                )
            if applied < 0 and receipt.get("status") != "REVERSED":
                raise ValueError(
                    f"cash application {key} is APPLIED with negative amount {applied}, so receipt "
                    f"{receipt.get('receipt_id')} must be REVERSED; got {receipt.get('status')!r}"
                )
            if application.get("invoice_id") not in invoices:
                raise ValueError(
                    f"cash application {key} names unknown invoice_id {application.get('invoice_id')!r}"
                )

    seen_charges = set()
    for row in charges:
        pair = (row.get("charge_id"), row.get("version"))
        if pair in seen_charges:
            raise ValueError(
                f"billable charge {pair[0]!r} version {pair[1]!r} appears more than once; "
                "each received version is stored once"
            )
        seen_charges.add(pair)
        if as_money(row.get("amount"), f"billable charge {pair[0]} v{pair[1]} amount") <= 0:
            raise ValueError(f"billable charge {pair[0]!r} version {pair[1]!r} amount must be greater than zero")

    for key, receipt in receipts.items():
        if receipt.get("receipt_id") != key:
            raise ValueError(f"cash receipt stored under {key} has receipt_id {receipt.get('receipt_id')!r}")
        if int(receipt.get("version") or 0) != 1:
            raise ValueError(f"cash receipt {key} version must be 1; got {receipt.get('version')!r}")
        amount = as_money(receipt.get("amount"), f"cash receipt {key} amount")
        if receipt.get("status") == "CLEARED" and amount <= 0:
            raise ValueError(f"cash receipt {key} is CLEARED so amount must be positive; got {amount}")
        if receipt.get("status") == "REVERSED" and amount >= 0:
            raise ValueError(
                f"cash receipt {key} is REVERSED so amount must be negative and name the original in "
                f"bank_reference; got {amount}"
            )

    final_by_aging: Dict[str, int] = {}
    for snapshot in snapshots:
        label = f"AR aging snapshot {snapshot.get('aging_id')} v{snapshot.get('version')}"
        total = as_money(snapshot.get("total_ar"), f"{label} total_ar")
        bucket_sum = sum(
            (
                as_money(snapshot.get(field), f"{label} {field}")
                for field in ("current_amount", "days_30", "days_60", "days_90_plus")
            ),
            Decimal("0"),
        )
        if bucket_sum != total:
            raise ValueError(
                f"{label} buckets sum to {bucket_sum} but total_ar is {total}; the four buckets must equal total_ar"
            )
        if snapshot.get("status") == "FINAL":
            aging_id = snapshot.get("aging_id")
            if aging_id in final_by_aging:
                raise ValueError(
                    f"aging_id {aging_id} already has FINAL snapshot version {final_by_aging[aging_id]}; "
                    "mark the older version SUPERSEDED before adding another FINAL"
                )
            final_by_aging[aging_id] = snapshot.get("version")

    if mode == "advance":
        locked = (
            ("clients", "client"),
            ("engagements", "engagement"),
            ("rate_cards", "rate card"),
            ("time_entries", "time entry"),
            ("invoice_drafts", "invoice draft"),
            ("invoices", "invoice"),
            ("credit_memos", "credit memo"),
            ("ar_aging_snapshots", "AR aging snapshot"),
        )
        for path, label in locked:
            if (before.get(path) or {}) != (after.get(path) or {}):
                raise ValueError(
                    f"Advance mode cannot modify committed {label} records at {path}; "
                    "external effects may only append billable charges and cash receipts"
                )
        after_receipts = after.get("cash_receipts") or {}
        for key, row in (before.get("cash_receipts") or {}).items():
            if after_receipts.get(key) != row:
                raise ValueError(
                    f"Advance mode cannot modify received cash receipt {key}; "
                    "a correction arrives as a new receipt_id with status REVERSED"
                )
        after_charges = after.get("billable_charges") or []
        for row in before.get("billable_charges") or []:
            if row not in after_charges:
                raise ValueError(
                    f"Advance mode cannot modify received billable charge {row.get('charge_id')!r} "
                    f"version {row.get('version')!r}; a correction arrives as a new version"
                )
        after_applications = after.get("cash_applications") or {}
        for key, row in (before.get("cash_applications") or {}).items():
            if after_applications.get(key) != row:
                raise ValueError(f"Advance mode cannot modify existing cash application {key}")


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class ClientBilling:
    """Billing analyst console for MapleAdvisory client engagements and AR."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internals ---------------------------------------------------------

    def _commit(self, state: MainModel) -> MainModel:
        validated = MainModel(**state.model_dump())
        self.config = validated
        return validated

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _today(self) -> date:
        return self._now().astimezone(_NY_TZ).date()

    def _year(self) -> int:
        return self._now().astimezone(_NY_TZ).year

    def _credit_total(self, state: MainModel, invoice_id: str) -> Decimal:
        total = Decimal("0")
        for memo in state.credit_memos.values():
            if memo.invoice_id == invoice_id and memo.status == "ISSUED":
                total += _money(memo.amount)
        return _money(total)

    def _cash_applied(self, state: MainModel, invoice_id: str) -> Decimal:
        total = Decimal("0")
        for application in state.cash_applications.values():
            if application.invoice_id == invoice_id and application.state == "APPLIED":
                total += _money(application.applied_amount)
        return _money(total)

    def _open_balance(self, state: MainModel, invoice: Invoice) -> Decimal:
        return _money(_money(invoice.total) - self._credit_total(state, invoice.invoice_id) - self._cash_applied(state, invoice.invoice_id))

    def _open_balance_at(self, state: MainModel, invoice: Invoice, as_of: date) -> Decimal:
        credits = Decimal("0")
        for memo in state.credit_memos.values():
            if memo.invoice_id != invoice.invoice_id or memo.status != "ISSUED":
                continue
            if date.fromisoformat(memo.issue_date) <= as_of:
                credits += _money(memo.amount)
        cash = Decimal("0")
        for application in state.cash_applications.values():
            if application.invoice_id != invoice.invoice_id or application.state != "APPLIED":
                continue
            receipt = state.cash_receipts.get(application.receipt_id)
            if receipt is None:
                continue
            if date.fromisoformat(receipt.receipt_date) <= as_of:
                cash += _money(application.applied_amount)
        return _money(_money(invoice.total) - credits - cash)

    def _credit_balance(self, state: MainModel, client_id: str) -> Decimal:
        received = Decimal("0")
        for receipt in state.cash_receipts.values():
            if receipt.client_id == client_id:
                received += _money(receipt.amount)
        applied = Decimal("0")
        for application in state.cash_applications.values():
            if application.client_id == client_id and application.state == "APPLIED":
                applied += _money(application.applied_amount)
        return _money(received - applied)

    def _rate_for(self, state: MainModel, engagement_id: str, role_code: str, work_date: date) -> Optional[RateCard]:
        matches: List[RateCard] = []
        for rate in state.rate_cards.values():
            if rate.engagement_id != engagement_id or rate.role_code != role_code:
                continue
            start = date.fromisoformat(rate.effective_from)
            end = date.fromisoformat(rate.effective_to) if rate.effective_to else None
            if start <= work_date and (end is None or work_date <= end):
                matches.append(rate)
        if not matches:
            return None
        matches.sort(key=lambda row: (row.effective_from, row.rate_id))
        return matches[-1]

    def _charge_rows(self, state: MainModel, charge_id: str) -> List[BillableExpenseCharge]:
        return sorted(
            [row for row in state.billable_charges if row.charge_id == charge_id],
            key=lambda row: row.version,
        )

    def _current_charge(self, state: MainModel, charge_id: str) -> Optional[BillableExpenseCharge]:
        rows = self._charge_rows(state, charge_id)
        if not rows:
            return None
        latest = rows[-1]
        return latest if latest.status == "APPROVED" else None

    def _charge_billed(self, state: MainModel, charge_id: str) -> bool:
        for invoice in state.invoices.values():
            for line in invoice.lines:
                if line.line_type == "EXPENSE" and line.charge_id == charge_id:
                    return True
        return False

    def _resolve_selection(self, state, engagement, time_ids, ref_pairs, code):
        if not time_ids and not ref_pairs:
            raise _Refusal(
                code,
                "Select at least one unbilled approved billable time entry or one current approved billable charge.",
                "time_entry_ids",
            )
        entries: List[TimeEntry] = []
        seen_entries = set()
        for time_entry_id in time_ids:
            if time_entry_id in seen_entries:
                raise _Refusal(code, f"Time entry {time_entry_id} is selected more than once.", "time_entry_ids")
            seen_entries.add(time_entry_id)
            entry = state.time_entries.get(time_entry_id)
            if entry is None:
                raise _Refusal(code, f"No time entry exists with time_entry_id {time_entry_id}.", "time_entry_ids")
            if entry.engagement_id != engagement.engagement_id:
                raise _Refusal(
                    code,
                    f"Time entry {time_entry_id} belongs to engagement {entry.engagement_id}, "
                    f"not {engagement.engagement_id}.",
                    "time_entry_ids",
                )
            if entry.approval_status != "APPROVED":
                raise _Refusal(
                    code,
                    f"Time entry {time_entry_id} has approval_status {entry.approval_status}; only APPROVED entries bill.",
                    "time_entry_ids",
                )
            if not entry.billable:
                raise _Refusal(code, f"Time entry {time_entry_id} is not billable.", "time_entry_ids")
            if entry.billing_state != "UNBILLED":
                raise _Refusal(
                    code,
                    f"Time entry {time_entry_id} is already BILLED on {entry.invoice_id}; correct it with a credit memo.",
                    "time_entry_ids",
                )
            entries.append(entry)
        charges: List[BillableExpenseCharge] = []
        seen_charges = set()
        for charge_id, version in ref_pairs:
            if charge_id in seen_charges:
                raise _Refusal(code, f"Charge {charge_id} is selected more than once.", "charge_refs")
            seen_charges.add(charge_id)
            current = self._current_charge(state, charge_id)
            if current is None:
                raise _Refusal(
                    code,
                    f"Charge {charge_id} has no current APPROVED version; only the highest received APPROVED version bills.",
                    "charge_refs",
                )
            if current.version != version:
                raise _Refusal(
                    code,
                    f"Charge {charge_id} version {version} is not current; version {current.version} is current.",
                    "charge_refs",
                )
            if not current.billable:
                raise _Refusal(code, f"Charge {charge_id} version {version} is not billable.", "charge_refs")
            if current.client_id != engagement.client_id or current.engagement_id != engagement.engagement_id:
                raise _Refusal(
                    code,
                    f"Charge {charge_id} belongs to {current.client_id}/{current.engagement_id}, not "
                    f"{engagement.client_id}/{engagement.engagement_id}.",
                    "charge_refs",
                )
            if self._charge_billed(state, charge_id):
                raise _Refusal(
                    code,
                    f"Charge {charge_id} was already billed on an issued invoice; correct it with a credit memo.",
                    "charge_refs",
                )
            charges.append(current)
        return entries, charges

    # -- serializers -------------------------------------------------------

    def _client_view(self, state: MainModel, client: Client) -> dict:
        return {
            "client_id": client.client_id,
            "legal_name": client.legal_name,
            "payment_terms_days": client.payment_terms_days,
            "currency": client.currency,
            "credit_balance": float(self._credit_balance(state, client.client_id)),
        }

    def _engagement_view(self, engagement: Engagement) -> dict:
        return {
            "engagement_id": engagement.engagement_id,
            "client_id": engagement.client_id,
            "name": engagement.name,
            "fee_arrangement": engagement.fee_arrangement,
            "start_date": engagement.start_date,
            "end_date": engagement.end_date,
            "status": engagement.status,
        }

    def _rate_view(self, rate: RateCard) -> dict:
        return {
            "rate_id": rate.rate_id,
            "engagement_id": rate.engagement_id,
            "role_code": rate.role_code,
            "hourly_rate": _cash(rate.hourly_rate),
            "effective_from": rate.effective_from,
            "effective_to": rate.effective_to,
        }

    def _time_entry_view(self, entry: TimeEntry) -> dict:
        return {
            "time_entry_id": entry.time_entry_id,
            "engagement_id": entry.engagement_id,
            "client_id": entry.client_id,
            "employee_id": entry.employee_id,
            "work_date": entry.work_date,
            "hours": _cash(entry.hours),
            "role_code": entry.role_code,
            "hourly_rate": _cash(entry.hourly_rate),
            "billable": entry.billable,
            "approval_status": entry.approval_status,
            "approved_by": entry.approved_by,
            "approved_at": entry.approved_at,
            "billing_state": entry.billing_state,
            "invoice_id": entry.invoice_id,
        }

    def _draft_view(self, draft: InvoiceDraft) -> dict:
        return {
            "draft_id": draft.draft_id,
            "client_id": draft.client_id,
            "engagement_id": draft.engagement_id,
            "issue_date": draft.issue_date,
            "time_entry_ids": list(draft.time_entry_ids),
            "charge_refs": [{"charge_id": ref.charge_id, "version": ref.version} for ref in draft.charge_refs],
            "status": draft.status,
        }

    def _credit_memo_view(self, memo: CreditMemo) -> dict:
        return {
            "credit_memo_id": memo.credit_memo_id,
            "invoice_id": memo.invoice_id,
            "invoice_version": memo.invoice_version,
            "issue_date": memo.issue_date,
            "amount": _cash(memo.amount),
            "reason": memo.reason,
            "status": memo.status,
        }

    def _application_view(self, application: CashApplication) -> dict:
        return {
            "application_id": application.application_id,
            "receipt_id": application.receipt_id,
            "invoice_id": application.invoice_id,
            "invoice_version": application.invoice_version,
            "applied_amount": _cash(application.applied_amount),
            "applied_at": application.applied_at,
            "state": application.state,
        }

    def _invoice_view(self, state: MainModel, invoice: Invoice) -> dict:
        memos = sorted(
            [memo for memo in state.credit_memos.values() if memo.invoice_id == invoice.invoice_id],
            key=lambda memo: memo.credit_memo_id,
        )
        applications = sorted(
            [row for row in state.cash_applications.values() if row.invoice_id == invoice.invoice_id],
            key=lambda row: row.application_id,
        )
        return {
            "invoice_id": invoice.invoice_id,
            "version": invoice.version,
            "client_id": invoice.client_id,
            "engagement_id": invoice.engagement_id,
            "issue_date": invoice.issue_date,
            "due_date": invoice.due_date,
            "currency": invoice.currency,
            "lines": [line.model_dump(exclude_none=True) for line in invoice.lines],
            "total": _cash(invoice.total),
            "status": invoice.status,
            "credit_total": float(self._credit_total(state, invoice.invoice_id)),
            "cash_applied": float(self._cash_applied(state, invoice.invoice_id)),
            "open_balance": float(self._open_balance(state, invoice)),
            "credit_memos": [self._credit_memo_view(memo) for memo in memos],
            "cash_applications": [self._application_view(row) for row in applications],
        }

    def _charge_view(self, charge: BillableExpenseCharge, current: bool, include_current: bool = True) -> dict:
        view = {
            "charge_id": charge.charge_id,
            "version": charge.version,
            "report_id": charge.report_id,
            "employee_id": charge.employee_id,
            "client_id": charge.client_id,
            "engagement_id": charge.engagement_id,
            "expense_date": charge.expense_date,
            "category": charge.category,
            "amount": _cash(charge.amount),
            "currency": charge.currency,
            "billable": charge.billable,
            "status": charge.status,
        }
        if include_current:
            view["current"] = current
        return view

    def _receipt_view(self, state: MainModel, receipt: CashReceipt) -> dict:
        applications = sorted(
            [row for row in state.cash_applications.values() if row.receipt_id == receipt.receipt_id],
            key=lambda row: row.application_id,
        )
        return {
            "receipt_id": receipt.receipt_id,
            "version": receipt.version,
            "client_id": receipt.client_id,
            "invoice_id": receipt.invoice_id,
            "invoice_version": receipt.invoice_version,
            "receipt_date": receipt.receipt_date,
            "amount": _cash(receipt.amount),
            "currency": receipt.currency,
            "method": receipt.method,
            "bank_reference": receipt.bank_reference,
            "status": receipt.status,
            "applications": [
                {
                    "application_id": row.application_id,
                    "invoice_id": row.invoice_id,
                    "invoice_version": row.invoice_version,
                    "applied_amount": _cash(row.applied_amount),
                    "applied_at": row.applied_at,
                    "state": row.state,
                }
                for row in applications
            ],
        }

    def _snapshot_view(self, snapshot: ARAgingSnapshot) -> dict:
        return {
            "aging_id": snapshot.aging_id,
            "version": snapshot.version,
            "period": snapshot.period,
            "as_of_date": snapshot.as_of_date,
            "currency": snapshot.currency,
            "total_ar": _cash(snapshot.total_ar),
            "current_amount": _cash(snapshot.current_amount),
            "days_30": _cash(snapshot.days_30),
            "days_60": _cash(snapshot.days_60),
            "days_90_plus": _cash(snapshot.days_90_plus),
            "status": snapshot.status,
        }

    # -- reference maintenance --------------------------------------------

    @tool
    def save_client(
        self,
        legal_name: str,
        payment_terms_days: int,
        currency: str,
        client_id: Optional[str] = None,
    ) -> dict:
        """Create or update a bill-to client reference row.

        Args:
            legal_name: Legal billing name; must be non-empty.
            payment_terms_days: Calendar days added to an invoice issue date to compute its due date; 0 or more.
            currency: Billing currency; must be "USD".
            client_id: Existing client ID such as "C-0142" to update; omit to create the next C-NNNN client.

        Returns:
            dict: The stored client with client_id, legal_name, payment_terms_days, currency and derived credit_balance in USD.
        """
        try:
            name = _want_str(legal_name, "legal_name")
            terms = _want_int(payment_terms_days, "payment_terms_days", minimum=0)
            code = _want_str(currency, "currency")
            if code != "USD":
                raise _Refusal("VALIDATION_ERROR", "currency must be USD; MapleAdvisory bills in USD only.", "currency")
            state = self.config.model_copy(deep=True)
            if client_id is None:
                new_id, seq = _alloc(state, "client_seq", "C-", 4, set(state.clients.keys()))
                record = Client(client_id=new_id, legal_name=name, payment_terms_days=terms, currency=code)
                state.client_seq = seq
            else:
                target = _want_str(client_id, "client_id")
                if target not in state.clients:
                    raise _Refusal(
                        "UNKNOWN_CLIENT",
                        f"No client exists with client_id {target}; omit client_id to create a new client.",
                        "client_id",
                    )
                record = Client(client_id=target, legal_name=name, payment_terms_days=terms, currency=code)
            state.clients[record.client_id] = record
            state = self._commit(state)
            return self._client_view(state, state.clients[record.client_id])
        except _Refusal as exc:
            return exc.payload()
        except ValidationError as exc:
            return {"error": True, "code": "VALIDATION_ERROR", "message": str(exc), "field": "client_id"}

    @tool
    def save_engagement(
        self,
        client_id: str,
        name: str,
        fee_arrangement: Literal["TIME_AND_MATERIALS", "FIXED_FEE"],
        start_date: str,
        end_date: str,
        status: Literal["OPEN", "CLOSED"],
        engagement_id: Optional[str] = None,
    ) -> dict:
        """Create or update an engagement under an existing client.

        Args:
            client_id: Owning client ID such as "C-0142"; must already exist and cannot change on an existing engagement.
            name: Engagement name.
            fee_arrangement: "TIME_AND_MATERIALS" or "FIXED_FEE".
            start_date: First date time may be recorded, YYYY-MM-DD in America/New_York.
            end_date: Last date time may be recorded, YYYY-MM-DD; must not precede start_date.
            status: "OPEN" or "CLOSED"; only OPEN engagements accept time entries and invoice drafts.
            engagement_id: Existing engagement ID to update; omit to create the next ENG-YYYY-NNNN engagement.

        Returns:
            dict: The stored engagement with engagement_id, client_id, name, fee_arrangement, start_date, end_date and status.
        """
        try:
            cid = _want_str(client_id, "client_id")
            label = _want_str(name, "name")
            arrangement = _want_str(fee_arrangement, "fee_arrangement")
            if arrangement not in ("TIME_AND_MATERIALS", "FIXED_FEE"):
                raise _Refusal("VALIDATION_ERROR", 'fee_arrangement must be TIME_AND_MATERIALS or FIXED_FEE.', "fee_arrangement")
            start = _parse_date(start_date, "start_date")
            end = _parse_date(end_date, "end_date")
            if end < start:
                raise _Refusal("VALIDATION_ERROR", f"end_date {end.isoformat()} must not precede start_date {start.isoformat()}.", "end_date")
            flag = _want_str(status, "status")
            if flag not in ("OPEN", "CLOSED"):
                raise _Refusal("VALIDATION_ERROR", 'status must be OPEN or CLOSED.', "status")
            state = self.config.model_copy(deep=True)
            if cid not in state.clients:
                raise _Refusal("UNKNOWN_CLIENT", f"No client exists with client_id {cid}; save the client first.", "client_id")
            if engagement_id is None:
                new_id, seq = _alloc(state, "engagement_seq", f"ENG-{self._year()}-", 4, set(state.engagements.keys()))
                state.engagement_seq = seq
            else:
                new_id = _want_str(engagement_id, "engagement_id")
                existing = state.engagements.get(new_id)
                if existing is None:
                    raise _Refusal(
                        "UNKNOWN_ENGAGEMENT",
                        f"No engagement exists with engagement_id {new_id}; omit engagement_id to create one.",
                        "engagement_id",
                    )
                if existing.client_id != cid:
                    raise _Refusal(
                        "CLIENT_IMMUTABLE",
                        f"Engagement {new_id} belongs to client {existing.client_id}; the owning client cannot change to {cid}.",
                        "client_id",
                    )
            record = Engagement(
                engagement_id=new_id,
                client_id=cid,
                name=label,
                fee_arrangement=arrangement,
                start_date=start.isoformat(),
                end_date=end.isoformat(),
                status=flag,
            )
            state.engagements[new_id] = record
            state = self._commit(state)
            return self._engagement_view(state.engagements[new_id])
        except _Refusal as exc:
            return exc.payload()
        except ValidationError as exc:
            return {"error": True, "code": "VALIDATION_ERROR", "message": str(exc), "field": "engagement_id"}

    @tool
    def upsert_rate_card(
        self,
        engagement_id: str,
        role_code: Literal["PARTNER", "MANAGER", "SENIOR_CONSULTANT", "CONSULTANT", "ANALYST"],
        hourly_rate: float,
        effective_from: str,
        effective_to: Optional[str] = None,
        rate_id: Optional[str] = None,
    ) -> dict:
        """Set the effective-dated hourly rate for an engagement and role.

        Args:
            engagement_id: Engagement whose time uses this rate; must exist.
            role_code: "PARTNER", "MANAGER", "SENIOR_CONSULTANT", "CONSULTANT" or "ANALYST".
            hourly_rate: USD per hour with at most two decimals, greater than zero.
            effective_from: Inclusive first effective date, YYYY-MM-DD.
            effective_to: Inclusive last effective date, YYYY-MM-DD; null or omitted means open-ended.
            rate_id: Existing rate row ID such as "RATE-0002" to update; omit to create a new row.

        Returns:
            dict: The stored rate row with rate_id, engagement_id, role_code, hourly_rate, effective_from and effective_to.
        """
        try:
            eng_id = _want_str(engagement_id, "engagement_id")
            role = _want_str(role_code, "role_code")
            if role not in ROLE_CODES:
                raise _Refusal("VALIDATION_ERROR", f"role_code must be one of {', '.join(ROLE_CODES)}; got {role}.", "role_code")
            rate_value = _want_number(hourly_rate, "hourly_rate")
            if not _two_dp(rate_value) or rate_value <= 0:
                raise _Refusal("VALIDATION_ERROR", "hourly_rate must be greater than zero with at most two decimals.", "hourly_rate")
            start = _parse_date(effective_from, "effective_from")
            end = _parse_date(effective_to, "effective_to") if effective_to is not None else None
            if end is not None and end < start:
                raise _Refusal("VALIDATION_ERROR", f"effective_to {end.isoformat()} must not precede effective_from {start.isoformat()}.", "effective_to")
            state = self.config.model_copy(deep=True)
            if eng_id not in state.engagements:
                raise _Refusal("UNKNOWN_ENGAGEMENT", f"No engagement exists with engagement_id {eng_id}.", "engagement_id")
            if rate_id is None:
                new_id, seq = _alloc(state, "rate_seq", "RATE-", 4, set(state.rate_cards.keys()))
                state.rate_seq = seq
            else:
                new_id = _want_str(rate_id, "rate_id")
                if new_id not in state.rate_cards:
                    raise _Refusal("UNKNOWN_RATE", f"No rate card exists with rate_id {new_id}; omit rate_id to create one.", "rate_id")
            for other in state.rate_cards.values():
                if other.rate_id == new_id:
                    continue
                if other.engagement_id != eng_id or other.role_code != role:
                    continue
                other_start = date.fromisoformat(other.effective_from)
                other_end = date.fromisoformat(other.effective_to) if other.effective_to else None
                if (end is None or other_start <= end) and (other_end is None or start <= other_end):
                    raise _Refusal(
                        "RATE_OVERLAP",
                        f"Rate row {other.rate_id} already covers {other_start.isoformat()} through "
                        f"{other_end.isoformat() if other_end else 'open-ended'} for engagement {eng_id} role {role}; "
                        "choose a non-overlapping effective window.",
                        "effective_from",
                    )
            record = RateCard(
                rate_id=new_id,
                engagement_id=eng_id,
                role_code=role,
                hourly_rate=float(_money(rate_value)),
                effective_from=start.isoformat(),
                effective_to=end.isoformat() if end else None,
            )
            state.rate_cards[new_id] = record
            state = self._commit(state)
            return self._rate_view(state.rate_cards[new_id])
        except _Refusal as exc:
            return exc.payload()
        except ValidationError as exc:
            return {"error": True, "code": "VALIDATION_ERROR", "message": str(exc), "field": "rate_id"}

    # -- approved time -----------------------------------------------------

    @tool
    def create_time_entry(
        self,
        engagement_id: str,
        employee_id: str,
        work_date: str,
        hours: float,
        role_code: Literal["PARTNER", "MANAGER", "SENIOR_CONSULTANT", "CONSULTANT", "ANALYST"],
        billable: bool,
        approved_by: str,
        approved_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Record approved time priced at the rate effective on its work date.

        Args:
            engagement_id: Open engagement being billed; must exist.
            employee_id: "EMP-0142" (Jordan Ellis) or "EMP-0207" (Priya Raman).
            work_date: Date worked, YYYY-MM-DD in America/New_York; within the engagement window and not after today.
            hours: Decimal hours with at most two decimals, greater than 0 and at most 24.
            role_code: "PARTNER", "MANAGER", "SENIOR_CONSULTANT", "CONSULTANT" or "ANALYST"; used for the rate lookup.
            billable: Whether the time may be selected for an invoice.
            approved_by: Approver identity.
            approved_at: Timezone-aware approval instant; not after current_time and not before work_date.

        Returns:
            dict: The stored entry with time_entry_id, retained hourly_rate, approval_status APPROVED, billing_state UNBILLED and invoice_id null.
        """
        try:
            eng_id = _want_str(engagement_id, "engagement_id")
            state = self.config.model_copy(deep=True)
            engagement = state.engagements.get(eng_id)
            if engagement is None:
                raise _Refusal("UNKNOWN_ENGAGEMENT", f"No engagement exists with engagement_id {eng_id}.", "engagement_id")
            if engagement.status != "OPEN":
                raise _Refusal("ENGAGEMENT_CLOSED", f"Engagement {eng_id} is CLOSED; only OPEN engagements accept time.", "engagement_id")
            employee = _want_str(employee_id, "employee_id")
            if employee not in EMPLOYEE_IDS:
                raise _Refusal("UNKNOWN_EMPLOYEE", f"employee_id must be one of {', '.join(EMPLOYEE_IDS)}; got {employee}.", "employee_id")
            worked = _parse_date(work_date, "work_date")
            start = date.fromisoformat(engagement.start_date)
            end = date.fromisoformat(engagement.end_date)
            if worked < start or worked > end:
                raise _Refusal(
                    "WORK_DATE_OUTSIDE_ENGAGEMENT",
                    f"work_date {worked.isoformat()} is outside engagement {eng_id} ({engagement.start_date} through {engagement.end_date}).",
                    "work_date",
                )
            today = self._today()
            if worked > today:
                raise _Refusal("WORK_DATE_IN_FUTURE", f"work_date {worked.isoformat()} is after the current business date {today.isoformat()}.", "work_date")
            hours_value = _want_number(hours, "hours")
            if not _two_dp(hours_value) or hours_value <= 0 or hours_value > 24:
                raise _Refusal("VALIDATION_ERROR", "hours must be greater than 0, at most 24, with at most two decimals.", "hours")
            role = _want_str(role_code, "role_code")
            if role not in ROLE_CODES:
                raise _Refusal("VALIDATION_ERROR", f"role_code must be one of {', '.join(ROLE_CODES)}; got {role}.", "role_code")
            flag = _want_bool(billable, "billable")
            approver = _want_str(approved_by, "approved_by")
            approved = _parse_instant(approved_at, "approved_at")
            if approved > self._now():
                raise _Refusal("APPROVAL_IN_FUTURE", f"approved_at must not be after current_time {state.current_time}.", "approved_at")
            if approved.astimezone(_NY_TZ).date() < worked:
                raise _Refusal("APPROVAL_BEFORE_WORK", f"approved_at must not be before work_date {worked.isoformat()} in America/New_York.", "approved_at")
            rate = self._rate_for(state, eng_id, role, worked)
            if rate is None:
                raise _Refusal(
                    "NO_EFFECTIVE_RATE",
                    f"No rate is effective for engagement {eng_id} role {role} on {worked.isoformat()}; add one with upsert_rate_card.",
                    "role_code",
                )
            entry_id, seq = _alloc(state, "time_entry_seq", f"TE-{self._year()}-", 4, set(state.time_entries.keys()))
            record = TimeEntry(
                time_entry_id=entry_id,
                engagement_id=eng_id,
                client_id=engagement.client_id,
                employee_id=employee,
                work_date=worked.isoformat(),
                hours=float(hours_value),
                role_code=role,
                hourly_rate=float(_money(rate.hourly_rate)),
                billable=flag,
                approval_status="APPROVED",
                approved_by=approver,
                approved_at=approved_at,
                billing_state="UNBILLED",
                invoice_id=None,
            )
            state.time_entry_seq = seq
            state.time_entries[entry_id] = record
            state = self._commit(state)
            return self._time_entry_view(state.time_entries[entry_id])
        except _Refusal as exc:
            return exc.payload()
        except ValidationError as exc:
            return {"error": True, "code": "VALIDATION_ERROR", "message": str(exc), "field": "time_entry_id"}

    @tool
    def void_time_entry(self, time_entry_id: str) -> dict:
        """Retire an unbilled time entry so it can never be invoiced.

        Args:
            time_entry_id: Time entry to void, such as "TE-2026-0001"; must exist and still be UNBILLED.

        Returns:
            dict: The updated entry with approval_status VOID, retaining its rate, approver and UNBILLED billing_state.
        """
        try:
            target = _want_str(time_entry_id, "time_entry_id")
            state = self.config.model_copy(deep=True)
            entry = state.time_entries.get(target)
            if entry is None:
                raise _Refusal("UNKNOWN_TIME_ENTRY", f"No time entry exists with time_entry_id {target}.", "time_entry_id")
            if entry.billing_state == "BILLED":
                raise _Refusal(
                    "BILLED_IMMUTABLE",
                    f"Time entry {target} is BILLED on {entry.invoice_id}; correct it with a credit memo instead of voiding.",
                    "time_entry_id",
                )
            if entry.approval_status == "VOID":
                raise _Refusal("ALREADY_VOID", f"Time entry {target} is already VOID.", "time_entry_id")
            state.time_entries[target] = entry.model_copy(update={"approval_status": "VOID"})
            state = self._commit(state)
            return self._time_entry_view(state.time_entries[target])
        except _Refusal as exc:
            return exc.payload()
        except ValidationError as exc:
            return {"error": True, "code": "VALIDATION_ERROR", "message": str(exc), "field": "time_entry_id"}

    # -- billing assembly --------------------------------------------------

    @tool
    def save_invoice_draft(
        self,
        engagement_id: str,
        issue_date: str,
        time_entry_ids: List[str],
        charge_refs: List[Dict[str, Union[str, int]]],
        draft_id: Optional[str] = None,
    ) -> dict:
        """Create or update an editable invoice draft that consumes no invoice number.

        Args:
            engagement_id: Open engagement being billed; must exist.
            issue_date: Proposed issue date, YYYY-MM-DD in America/New_York; validated again when the draft is issued.
            time_entry_ids: Approved, billable, UNBILLED time entry IDs on this engagement; at least one selection overall.
            charge_refs: Objects {"charge_id": str, "version": int} naming the current APPROVED billable charge version, matching the engagement's client.
            draft_id: Existing draft ID to update; omit to create the next DRF-YYYY-NNNN draft.

        Returns:
            dict: The stored draft with draft_id, client_id, engagement_id, issue_date, time_entry_ids, charge_refs and status DRAFT.
        """
        try:
            eng_id = _want_str(engagement_id, "engagement_id")
            state = self.config.model_copy(deep=True)
            engagement = state.engagements.get(eng_id)
            if engagement is None:
                raise _Refusal("UNKNOWN_ENGAGEMENT", f"No engagement exists with engagement_id {eng_id}.", "engagement_id")
            if engagement.status != "OPEN":
                raise _Refusal("ENGAGEMENT_CLOSED", f"Engagement {eng_id} is CLOSED; only OPEN engagements accept drafts.", "engagement_id")
            issue = _parse_date(issue_date, "issue_date")
            raw_ids = _want_list(time_entry_ids, "time_entry_ids")
            ids = [_want_str(value, "time_entry_ids") for value in raw_ids]
            raw_refs = _want_list(charge_refs, "charge_refs")
            pairs = [_charge_ref_parts(ref, "INVALID_DRAFT_SELECTION") for ref in raw_refs]
            entries, charges = self._resolve_selection(state, engagement, ids, pairs, "INVALID_DRAFT_SELECTION")
            if draft_id is None:
                new_id, seq = _alloc(state, "draft_seq", f"DRF-{self._year()}-", 4, set(state.invoice_drafts.keys()))
                state.draft_seq = seq
            else:
                new_id = _want_str(draft_id, "draft_id")
                if new_id not in state.invoice_drafts:
                    raise _Refusal("UNKNOWN_DRAFT", f"No editable draft exists with draft_id {new_id}; omit draft_id to create one.", "draft_id")
            record = InvoiceDraft(
                draft_id=new_id,
                client_id=engagement.client_id,
                engagement_id=eng_id,
                issue_date=issue.isoformat(),
                time_entry_ids=[entry.time_entry_id for entry in entries],
                charge_refs=[ChargeRef(charge_id=charge.charge_id, version=charge.version) for charge in charges],
                status="DRAFT",
            )
            state.invoice_drafts[new_id] = record
            state = self._commit(state)
            return self._draft_view(state.invoice_drafts[new_id])
        except _Refusal as exc:
            return exc.payload()
        except ValidationError as exc:
            return {"error": True, "code": "VALIDATION_ERROR", "message": str(exc), "field": "time_entry_ids"}

    @tool
    def discard_invoice_draft(self, draft_id: str) -> dict:
        """Discard an editable draft without consuming an invoice number.

        Args:
            draft_id: Draft to discard, such as "DRF-2026-0001"; must currently exist.

        Returns:
            dict: draft_id and status DISCARDED. Selected time and charge records are untouched and remain unbilled.
        """
        try:
            target = _want_str(draft_id, "draft_id")
            state = self.config.model_copy(deep=True)
            if target not in state.invoice_drafts:
                raise _Refusal("UNKNOWN_DRAFT", f"No editable draft exists with draft_id {target}.", "draft_id")
            del state.invoice_drafts[target]
            self._commit(state)
            return {"draft_id": target, "status": "DISCARDED"}
        except _Refusal as exc:
            return exc.payload()
        except ValidationError as exc:
            return {"error": True, "code": "VALIDATION_ERROR", "message": str(exc), "field": "draft_id"}

    @tool
    def issue_invoice(self, draft_id: str) -> dict:
        """Issue a validated draft as an immutable invoice that carries an AR receivable.

        Args:
            draft_id: Draft to issue; the engagement must still be OPEN, time entries still APPROVED and UNBILLED,
                and charges still current APPROVED versions. The draft issue_date must fall in 2026-09-01..2026-09-30
                and not be after the current America/New_York date.

        Returns:
            dict: The issued invoice with invoice_id, version 1, lines, total, due_date, status ISSUED and derived
            credit_total, cash_applied and open_balance. Refusals leave the draft and sequence untouched.
        """
        try:
            target = _want_str(draft_id, "draft_id")
            state = self.config.model_copy(deep=True)
            draft = state.invoice_drafts.get(target)
            if draft is None:
                raise _Refusal("UNKNOWN_DRAFT", f"No editable draft exists with draft_id {target}.", "draft_id")
            engagement = state.engagements.get(draft.engagement_id)
            if engagement is None:
                raise _Refusal("UNKNOWN_ENGAGEMENT", f"Draft {target} names engagement {draft.engagement_id} that no longer exists.", "engagement_id")
            if engagement.status != "OPEN":
                raise _Refusal("ENGAGEMENT_CLOSED", f"Engagement {engagement.engagement_id} is CLOSED; only OPEN engagements can be invoiced.", "engagement_id")
            issue = _parse_date(draft.issue_date, "issue_date")
            if issue < CLOSE_PERIOD_START or issue > CLOSE_PERIOD_END:
                raise _Refusal(
                    "ISSUE_DATE_OUT_OF_PERIOD",
                    f"issue_date {draft.issue_date} is outside the open 2026-09 period (2026-09-01 through 2026-09-30).",
                    "issue_date",
                )
            today = self._today()
            if issue > today:
                raise _Refusal("ISSUE_DATE_IN_FUTURE", f"issue_date {draft.issue_date} is after the current business date {today.isoformat()}.", "issue_date")
            client = state.clients.get(draft.client_id)
            if client is None:
                raise _Refusal("UNKNOWN_CLIENT", f"Draft {target} names client {draft.client_id} that no longer exists.", "client_id")
            pairs = [(ref.charge_id, ref.version) for ref in draft.charge_refs]
            entries, charges = self._resolve_selection(state, engagement, list(draft.time_entry_ids), pairs, "STALE_DRAFT_SELECTION")
            invoice_id, seq = _alloc(state, "invoice_seq", f"INV-{self._year()}-", 4, set(state.invoices.keys()))
            lines: List[InvoiceLine] = []
            for entry in entries:
                amount = _money(_dec(entry.hours) * _dec(entry.hourly_rate))
                lines.append(
                    InvoiceLine(
                        line_type="TIME",
                        time_entry_id=entry.time_entry_id,
                        hours=_cash(entry.hours),
                        hourly_rate=_cash(entry.hourly_rate),
                        role_code=entry.role_code,
                        amount=float(amount),
                    )
                )
            for charge in charges:
                lines.append(
                    InvoiceLine(
                        line_type="EXPENSE",
                        charge_id=charge.charge_id,
                        charge_version=charge.version,
                        expense_date=charge.expense_date,
                        category=charge.category,
                        amount=float(_money(charge.amount)),
                    )
                )
            total = sum((_money(line.amount) for line in lines), Decimal("0"))
            due = issue + timedelta(days=client.payment_terms_days)
            invoice = Invoice(
                invoice_id=invoice_id,
                version=1,
                client_id=draft.client_id,
                engagement_id=draft.engagement_id,
                issue_date=issue.isoformat(),
                due_date=due.isoformat(),
                currency="USD",
                lines=lines,
                total=float(_money(total)),
                status="ISSUED",
            )
            state.invoice_seq = seq
            state.invoices[invoice_id] = invoice
            for entry in entries:
                state.time_entries[entry.time_entry_id] = entry.model_copy(
                    update={"billing_state": "BILLED", "invoice_id": invoice_id}
                )
            del state.invoice_drafts[target]
            state = self._commit(state)
            return self._invoice_view(state, state.invoices[invoice_id])
        except _Refusal as exc:
            return exc.payload()
        except ValidationError as exc:
            return {"error": True, "code": "VALIDATION_ERROR", "message": str(exc), "field": "draft_id"}

    # -- credit memos ------------------------------------------------------

    @tool
    def issue_credit_memo(
        self,
        invoice_id: str,
        invoice_version: int,
        issue_date: str,
        amount: float,
        reason: Literal["RATE_ERROR", "TIME_ERROR", "SCOPE_DISPUTE", "EXPENSE_CORRECTION", "GOODWILL"],
    ) -> dict:
        """Correct an issued invoice by a credit memo without changing the invoice identity.

        Args:
            invoice_id: Issued invoice to correct, such as "INV-2026-0141"; must be held locally.
            invoice_version: Version of that invoice; must equal the held issued version.
            issue_date: Credit memo issue date, YYYY-MM-DD; on or after the invoice issue date and not after today.
            amount: Positive USD credit with at most two decimals; cumulative ISSUED credits may not exceed the invoice total.
            reason: "RATE_ERROR", "TIME_ERROR", "SCOPE_DISPUTE", "EXPENSE_CORRECTION" or "GOODWILL".

        Returns:
            dict: The stored credit memo with credit_memo_id CM-YYYY-NNNN, invoice_id, invoice_version, issue_date, amount, reason and status ISSUED.
        """
        try:
            target = _want_str(invoice_id, "invoice_id")
            version = _want_int(invoice_version, "invoice_version", minimum=1)
            issued = _parse_date(issue_date, "issue_date")
            value = _want_number(amount, "amount")
            if not _two_dp(value) or value <= 0:
                raise _Refusal("VALIDATION_ERROR", "amount must be greater than zero with at most two decimals.", "amount")
            why = _want_str(reason, "reason")
            if why not in CREDIT_REASONS:
                raise _Refusal("VALIDATION_ERROR", f"reason must be one of {', '.join(CREDIT_REASONS)}; got {why}.", "reason")
            state = self.config.model_copy(deep=True)
            invoice = state.invoices.get(target)
            if invoice is None:
                raise _Refusal("UNKNOWN_INVOICE", f"No issued invoice exists with invoice_id {target}.", "invoice_id")
            if invoice.version != version:
                raise _Refusal(
                    "VERSION_MISMATCH",
                    f"Invoice {target} is held at version {invoice.version}; issue the credit memo against version {invoice.version}.",
                    "invoice_version",
                )
            if issued < date.fromisoformat(invoice.issue_date):
                raise _Refusal(
                    "CREDIT_BEFORE_ISSUE",
                    f"issue_date {issued.isoformat()} is before invoice {target} issue_date {invoice.issue_date}.",
                    "issue_date",
                )
            today = self._today()
            if issued > today:
                raise _Refusal("CREDIT_IN_FUTURE", f"issue_date {issued.isoformat()} is after the current business date {today.isoformat()}.", "issue_date")
            credited = self._credit_total(state, target)
            remainder = _money(_money(invoice.total) - credited)
            if _money(value) > remainder:
                raise _Refusal(
                    "CREDIT_EXCEEDS_INVOICE",
                    f"A credit of {_money(value)} exceeds the creditable remainder {remainder} of invoice {target}; "
                    "cumulative ISSUED credits may not exceed the invoice total.",
                    "amount",
                )
            memo_id, seq = _alloc(state, "credit_memo_seq", f"CM-{self._year()}-", 4, set(state.credit_memos.keys()))
            memo = CreditMemo(
                credit_memo_id=memo_id,
                invoice_id=target,
                invoice_version=version,
                issue_date=issued.isoformat(),
                amount=float(_money(value)),
                reason=why,
                status="ISSUED",
            )
            state.credit_memo_seq = seq
            state.credit_memos[memo_id] = memo
            state = self._commit(state)
            return self._credit_memo_view(state.credit_memos[memo_id])
        except _Refusal as exc:
            return exc.payload()
        except ValidationError as exc:
            return {"error": True, "code": "VALIDATION_ERROR", "message": str(exc), "field": "amount"}

    @tool
    def void_credit_memo(self, credit_memo_id: str) -> dict:
        """Void an erroneous credit memo while keeping it readable.

        Args:
            credit_memo_id: Credit memo to void, such as "CM-2026-0001"; must currently be ISSUED.

        Returns:
            dict: The credit memo with status VOID. The invoice identity is unchanged and its creditable remainder is restored.
        """
        try:
            target = _want_str(credit_memo_id, "credit_memo_id")
            state = self.config.model_copy(deep=True)
            memo = state.credit_memos.get(target)
            if memo is None:
                raise _Refusal("UNKNOWN_CREDIT_MEMO", f"No credit memo exists with credit_memo_id {target}.", "credit_memo_id")
            if memo.status == "VOID":
                raise _Refusal("ALREADY_VOID", f"Credit memo {target} is already VOID.", "credit_memo_id")
            state.credit_memos[target] = memo.model_copy(update={"status": "VOID"})
            state = self._commit(state)
            return self._credit_memo_view(state.credit_memos[target])
        except _Refusal as exc:
            return exc.payload()
        except ValidationError as exc:
            return {"error": True, "code": "VALIDATION_ERROR", "message": str(exc), "field": "credit_memo_id"}

    # -- received documents ------------------------------------------------

    @tool
    def import_billable_expense(
        self,
        charge_id: str,
        version: int,
        report_id: str,
        employee_id: str,
        client_id: str,
        engagement_id: str,
        expense_date: str,
        category: Literal["TRAVEL", "MEALS", "LODGING", "SUPPLIES", "OTHER"],
        amount: float,
        currency: str,
        billable: bool,
        status: Literal["APPROVED", "VOID"],
    ) -> dict:
        """Receive an ExpenseReview billable-expense wire version and store it verbatim.

        Args:
            charge_id: Producer charge ID such as "BEX-2026-0907-01".
            version: Positive producer version; a higher version supersedes lower ones unless a VOID is current.
            report_id: Source expense report ID.
            employee_id: Employee who incurred the expense.
            client_id: Client to be billed.
            engagement_id: Engagement to be billed.
            expense_date: Expense date, YYYY-MM-DD; must not be after the current America/New_York date.
            category: "TRAVEL", "MEALS", "LODGING", "SUPPLIES" or "OTHER".
            amount: USD amount greater than zero with at most two decimals.
            currency: Must be "USD".
            billable: Must be true; false lines are outside the producer scope.
            status: "APPROVED" or "VOID".

        Returns:
            dict: The stored wire record with all twelve payload keys. An exact duplicate is refused without a write.
        """
        try:
            cid = _want_str(charge_id, "charge_id")
            ver = _want_int(version, "version", minimum=1)
            report = _want_str(report_id, "report_id")
            employee = _want_str(employee_id, "employee_id")
            client = _want_str(client_id, "client_id")
            eng = _want_str(engagement_id, "engagement_id")
            spent = _parse_date(expense_date, "expense_date")
            today = self._today()
            if spent > today:
                raise _Refusal("EXPENSE_DATE_IN_FUTURE", f"expense_date {spent.isoformat()} is after the current business date {today.isoformat()}.", "expense_date")
            cat = _want_str(category, "category")
            if cat not in EXPENSE_CATEGORIES:
                raise _Refusal("VALIDATION_ERROR", f"category must be one of {', '.join(EXPENSE_CATEGORIES)}; got {cat}.", "category")
            value = _want_number(amount, "amount")
            if not _two_dp(value) or value <= 0:
                raise _Refusal("VALIDATION_ERROR", "amount must be greater than zero with at most two decimals.", "amount")
            code = _want_str(currency, "currency")
            if code != "USD":
                raise _Refusal("VALIDATION_ERROR", "currency must be USD.", "currency")
            flag = _want_bool(billable, "billable")
            if not flag:
                raise _Refusal("OUT_OF_SCOPE", "billable must be true; ExpenseReview exports only billable lines.", "billable")
            state_name = _want_str(status, "status")
            if state_name not in ("APPROVED", "VOID"):
                raise _Refusal("VALIDATION_ERROR", "status must be APPROVED or VOID.", "status")
            state = self.config.model_copy(deep=True)
            wire = {
                "charge_id": cid,
                "version": ver,
                "report_id": report,
                "employee_id": employee,
                "client_id": client,
                "engagement_id": eng,
                "expense_date": spent.isoformat(),
                "category": cat,
                "amount": float(_money(value)),
                "currency": code,
                "billable": True,
                "status": state_name,
            }
            existing = self._charge_rows(state, cid)
            for row in existing:
                if row.version != ver:
                    continue
                if self._charge_view(row, True, include_current=False) == wire:
                    raise _Refusal("DUPLICATE_IMPORT", f"Charge {cid} version {ver} has already been received.", "charge_id")
                raise _Refusal(
                    "VERSION_CONFLICT",
                    f"Charge {cid} version {ver} was already received with different values; a version is immutable once received.",
                    "charge_id",
                )
            if existing and existing[-1].status == "VOID" and ver > existing[-1].version:
                raise _Refusal(
                    "CHARGE_TERMINAL",
                    f"Charge {cid} version {existing[-1].version} is VOID, so the charge is terminal; issue a new charge_id instead.",
                    "charge_id",
                )
            state.billable_charges = [
                row for row in state.billable_charges if row.charge_id != cid
            ] + existing + [BillableExpenseCharge(**wire)]
            state = self._commit(state)
            return wire
        except _Refusal as exc:
            return exc.payload()
        except ValidationError as exc:
            return {"error": True, "code": "VALIDATION_ERROR", "message": str(exc), "field": "charge_id"}

    @tool
    def import_cash_receipt(
        self,
        receipt_id: str,
        version: int,
        client_id: str,
        invoice_id: Optional[str],
        invoice_version: Optional[int],
        receipt_date: str,
        amount: float,
        currency: str,
        method: Literal["ACH", "WIRE", "CHECK"],
        bank_reference: str,
        status: Literal["CLEARED", "REVERSED"],
    ) -> dict:
        """Receive a TreasuryOperations cash receipt or bank reversal verbatim.

        Args:
            receipt_id: Producer receipt ID such as "CR-2026-1005-01"; a reversal uses a new ID.
            version: Must be 1.
            client_id: Client whose cash was received.
            invoice_id: Named invoice, or null for unapplied cash; an invoice not held locally is still preserved.
            invoice_version: Named invoice version, or null; must be null exactly when invoice_id is null.
            receipt_date: Bank receipt date, YYYY-MM-DD; must not be after the current America/New_York date.
            amount: USD with at most two decimals; positive for CLEARED and negative for REVERSED.
            currency: Must be "USD".
            method: "ACH", "WIRE" or "CHECK".
            bank_reference: Bank reference; a REVERSED receipt must name the original receipt here.
            status: "CLEARED" or "REVERSED".

        Returns:
            dict: The stored wire record with all eleven payload keys. A REVERSED receipt whose original is held also
            records negative applications that reopen the invoice balances.
        """
        try:
            rid = _want_str(receipt_id, "receipt_id")
            ver = _want_int(version, "version", minimum=1)
            if ver != 1:
                raise _Refusal("VALIDATION_ERROR", "version must be 1; cash receipts are never reversioned.", "version")
            client = _want_str(client_id, "client_id")
            if invoice_id is None and invoice_version is None:
                named_invoice = None
                named_version = None
            elif invoice_id is None or invoice_version is None:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    "invoice_id and invoice_version must both be null for unapplied cash or both be non-null.",
                    "invoice_id",
                )
            else:
                named_invoice = _want_str(invoice_id, "invoice_id")
                named_version = _want_int(invoice_version, "invoice_version", minimum=1)
            received = _parse_date(receipt_date, "receipt_date")
            today = self._today()
            if received > today:
                raise _Refusal("RECEIPT_DATE_IN_FUTURE", f"receipt_date {received.isoformat()} is after the current business date {today.isoformat()}.", "receipt_date")
            value = _want_number(amount, "amount")
            if not _two_dp(value):
                raise _Refusal("VALIDATION_ERROR", "amount must have at most two decimals.", "amount")
            code = _want_str(currency, "currency")
            if code != "USD":
                raise _Refusal("VALIDATION_ERROR", "currency must be USD.", "currency")
            how = _want_str(method, "method")
            if how not in ("ACH", "WIRE", "CHECK"):
                raise _Refusal("VALIDATION_ERROR", 'method must be ACH, WIRE or CHECK.', "method")
            reference = _want_str(bank_reference, "bank_reference")
            state_name = _want_str(status, "status")
            if state_name not in ("CLEARED", "REVERSED"):
                raise _Refusal("VALIDATION_ERROR", "status must be CLEARED or REVERSED.", "status")
            if state_name == "CLEARED" and value <= 0:
                raise _Refusal("VALIDATION_ERROR", "a CLEARED receipt needs an amount greater than zero.", "amount")
            if state_name == "REVERSED" and value >= 0:
                raise _Refusal("VALIDATION_ERROR", "a REVERSED receipt needs a negative amount naming the original in bank_reference.", "amount")
            state = self.config.model_copy(deep=True)
            wire = {
                "receipt_id": rid,
                "version": ver,
                "client_id": client,
                "invoice_id": named_invoice,
                "invoice_version": named_version,
                "receipt_date": received.isoformat(),
                "amount": float(_money(value)),
                "currency": code,
                "method": how,
                "bank_reference": reference,
                "status": state_name,
            }
            prior = state.cash_receipts.get(rid)
            if prior is not None:
                stored = {
                    "receipt_id": prior.receipt_id,
                    "version": prior.version,
                    "client_id": prior.client_id,
                    "invoice_id": prior.invoice_id,
                    "invoice_version": prior.invoice_version,
                    "receipt_date": prior.receipt_date,
                    "amount": _cash(prior.amount),
                    "currency": prior.currency,
                    "method": prior.method,
                    "bank_reference": prior.bank_reference,
                    "status": prior.status,
                }
                if stored == wire:
                    raise _Refusal("DUPLICATE_IMPORT", f"Cash receipt {rid} version {ver} has already been received.", "receipt_id")
                raise _Refusal(
                    "VERSION_CONFLICT",
                    f"Cash receipt {rid} was already received with different values; a cleared receipt is immutable.",
                    "receipt_id",
                )
            record = CashReceipt(**wire)
            state.cash_receipts[rid] = record
            if state_name == "REVERSED":
                matches = [row for row in state.cash_receipts.values() if row.receipt_id != rid and row.receipt_id in reference]
                matches.sort(key=lambda row: len(row.receipt_id), reverse=True)
                original = matches[0] if matches else None
                if original is not None:
                    remaining = -_money(value)
                    positively_applied = sorted(
                        [
                            row
                            for row in state.cash_applications.values()
                            if row.receipt_id == original.receipt_id
                            and row.state == "APPLIED"
                            and _money(row.applied_amount) > 0
                        ],
                        key=lambda row: row.application_id,
                    )
                    for original_application in positively_applied:
                        if remaining <= 0:
                            break
                        take = min(_money(original_application.applied_amount), remaining)
                        if take <= 0:
                            continue
                        application_id, seq = _alloc(
                            state,
                            "application_seq",
                            f"APP-{self._year()}-",
                            4,
                            set(state.cash_applications.keys()),
                        )
                        state.application_seq = seq
                        state.cash_applications[application_id] = CashApplication(
                            application_id=application_id,
                            receipt_id=rid,
                            client_id=client,
                            invoice_id=original_application.invoice_id,
                            invoice_version=original_application.invoice_version,
                            applied_amount=float(-take),
                            applied_at=state.current_time,
                            state="APPLIED",
                        )
                        remaining -= take
            state = self._commit(state)
            return wire
        except _Refusal as exc:
            return exc.payload()
        except ValidationError as exc:
            return {"error": True, "code": "VALIDATION_ERROR", "message": str(exc), "field": "receipt_id"}

    # -- cash application --------------------------------------------------

    @tool
    def apply_cash_receipt(self, receipt_id: str, invoice_id: str, invoice_version: int) -> dict:
        """Apply a received CLEARED cash receipt to a matching issued invoice.

        Args:
            receipt_id: Received CLEARED cash receipt with a positive amount and no APPLIED application.
            invoice_id: Issued invoice of the same client; must be held locally.
            invoice_version: Version of that invoice; must equal the held issued version and the receipt's named version when present.

        Returns:
            dict: The new application with application_id, receipt_id, invoice_id, applied_amount, applied_at and state APPLIED,
            plus invoice_open_balance after applying. Any excess over the open balance stays as client credit.
        """
        try:
            rid = _want_str(receipt_id, "receipt_id")
            target = _want_str(invoice_id, "invoice_id")
            version = _want_int(invoice_version, "invoice_version", minimum=1)
            state = self.config.model_copy(deep=True)
            receipt = state.cash_receipts.get(rid)
            if receipt is None:
                raise _Refusal("UNKNOWN_RECEIPT", f"No cash receipt exists with receipt_id {rid}.", "receipt_id")
            if receipt.status != "CLEARED":
                raise _Refusal("RECEIPT_NOT_CLEARED", f"Cash receipt {rid} has status {receipt.status}; only CLEARED cash can be applied.", "receipt_id")
            if _money(receipt.amount) <= 0:
                raise _Refusal("RECEIPT_AMOUNT_INVALID", f"Cash receipt {rid} amount must be positive to apply.", "receipt_id")
            existing = [
                row
                for row in state.cash_applications.values()
                if row.receipt_id == rid and row.state == "APPLIED"
            ]
            if existing:
                raise _Refusal(
                    "ALREADY_APPLIED",
                    f"Cash receipt {rid} already has application {existing[0].application_id} in state APPLIED; "
                    "reverse that application before applying it again.",
                    "receipt_id",
                )
            invoice = state.invoices.get(target)
            if invoice is None:
                raise _Refusal("UNKNOWN_INVOICE", f"No issued invoice exists with invoice_id {target}.", "invoice_id")
            if invoice.version != version:
                raise _Refusal(
                    "VERSION_MISMATCH",
                    f"Invoice {target} is held at version {invoice.version}; apply cash against version {invoice.version}.",
                    "invoice_version",
                )
            if receipt.client_id != invoice.client_id:
                raise _Refusal(
                    "CLIENT_MISMATCH",
                    f"Receipt {rid} belongs to client {receipt.client_id} but invoice {target} belongs to {invoice.client_id}.",
                    "invoice_id",
                )
            if receipt.invoice_id is not None and receipt.invoice_id != target:
                raise _Refusal(
                    "INVOICE_MISMATCH",
                    f"Receipt {rid} names invoice {receipt.invoice_id}; apply it to that invoice or keep it unapplied.",
                    "invoice_id",
                )
            if receipt.invoice_version is not None and receipt.invoice_version != version:
                raise _Refusal(
                    "INVOICE_MISMATCH",
                    f"Receipt {rid} names invoice version {receipt.invoice_version}; invoice {target} is version {invoice.version}.",
                    "invoice_version",
                )
            open_balance = self._open_balance(state, invoice)
            if open_balance <= 0:
                raise _Refusal("NO_OPEN_BALANCE", f"Invoice {target} has open balance {open_balance}; there is nothing to apply.", "invoice_id")
            applied = min(_money(receipt.amount), open_balance)
            application_id, seq = _alloc(state, "application_seq", f"APP-{self._year()}-", 4, set(state.cash_applications.keys()))
            application = CashApplication(
                application_id=application_id,
                receipt_id=rid,
                client_id=invoice.client_id,
                invoice_id=target,
                invoice_version=version,
                applied_amount=float(_money(applied)),
                applied_at=state.current_time,
                state="APPLIED",
            )
            state.application_seq = seq
            state.cash_applications[application_id] = application
            state = self._commit(state)
            return {
                "application_id": application.application_id,
                "receipt_id": application.receipt_id,
                "invoice_id": application.invoice_id,
                "invoice_version": application.invoice_version,
                "applied_amount": _cash(application.applied_amount),
                "applied_at": application.applied_at,
                "state": application.state,
                "invoice_open_balance": float(self._open_balance(state, state.invoices[target])),
            }
        except _Refusal as exc:
            return exc.payload()
        except ValidationError as exc:
            return {"error": True, "code": "VALIDATION_ERROR", "message": str(exc), "field": "application_id"}

    @tool
    def reverse_cash_application(self, application_id: str) -> dict:
        """Reverse a local cash application so the invoice balance reopens.

        Args:
            application_id: Existing APPLIED positive application, such as "APP-2026-0001".

        Returns:
            dict: The application with state REVERSED plus invoice_open_balance after reversal. The receipt and invoice
            records themselves are unchanged and the receipt can be applied again.
        """
        try:
            target = _want_str(application_id, "application_id")
            state = self.config.model_copy(deep=True)
            application = state.cash_applications.get(target)
            if application is None:
                raise _Refusal("UNKNOWN_APPLICATION", f"No cash application exists with application_id {target}.", "application_id")
            if application.state == "REVERSED":
                raise _Refusal("ALREADY_REVERSED", f"Cash application {target} is already reversed.", "application_id")
            if _money(application.applied_amount) <= 0:
                raise _Refusal(
                    "NOT_REVERSIBLE",
                    f"Cash application {target} is a negative bank-reversal entry and cannot be reversed locally.",
                    "application_id",
                )
            if application.invoice_id is None or application.invoice_id not in state.invoices:
                raise _Refusal("UNKNOWN_INVOICE", f"Cash application {target} no longer names a held invoice.", "application_id")
            state.cash_applications[target] = application.model_copy(update={"state": "REVERSED"})
            state = self._commit(state)
            reversed_row = state.cash_applications[target]
            view = self._application_view(reversed_row)
            view["invoice_open_balance"] = float(self._open_balance(state, state.invoices[reversed_row.invoice_id]))
            return view
        except _Refusal as exc:
            return exc.payload()
        except ValidationError as exc:
            return {"error": True, "code": "VALIDATION_ERROR", "message": str(exc), "field": "application_id"}

    # -- AR aging ----------------------------------------------------------

    @tool
    def export_ar_aging(self, period: str, as_of_date: str) -> dict:
        """Export the next versioned AR aging snapshot for MonthEndClose.

        Args:
            period: Close period; must be "2026-09".
            as_of_date: Period end, YYYY-MM-DD; must be "2026-09-30".

        Returns:
            dict: The wire snapshot with aging_id AR-2026-09, its new version, period, as_of_date, currency, total_ar,
            the four buckets that sum to total_ar and status FINAL. The previous FINAL becomes SUPERSEDED.
        """
        try:
            per = _want_str(period, "period")
            if per != CLOSE_PERIOD:
                raise _Refusal("INVALID_PERIOD", "period must be 2026-09; only the open September 2026 close period can be exported.", "period")
            as_of = _parse_date(as_of_date, "as_of_date")
            if as_of != CLOSE_PERIOD_END:
                raise _Refusal("INVALID_AS_OF_DATE", "as_of_date must be 2026-09-30, the end of period 2026-09.", "as_of_date")
            state = self.config.model_copy(deep=True)
            current = Decimal("0")
            days_30 = Decimal("0")
            days_60 = Decimal("0")
            days_90_plus = Decimal("0")
            for invoice in sorted(state.invoices.values(), key=lambda row: row.invoice_id):
                if invoice.status != "ISSUED":
                    continue
                if date.fromisoformat(invoice.issue_date) > as_of:
                    continue
                balance = self._open_balance_at(state, invoice, as_of)
                if balance <= 0:
                    continue
                past_due = (as_of - date.fromisoformat(invoice.due_date)).days
                if past_due <= 0:
                    current += balance
                elif past_due <= 30:
                    days_30 += balance
                elif past_due <= 60:
                    days_60 += balance
                else:
                    days_90_plus += balance
            current = _money(current)
            days_30 = _money(days_30)
            days_60 = _money(days_60)
            days_90_plus = _money(days_90_plus)
            total = _money(current + days_30 + days_60 + days_90_plus)
            versions = [row.version for row in state.ar_aging_snapshots if row.aging_id == AR_AGING_ID]
            version = (max(versions) if versions else 0) + 1
            state.ar_aging_snapshots = [
                row.model_copy(update={"status": "SUPERSEDED"})
                if row.aging_id == AR_AGING_ID and row.status == "FINAL"
                else row
                for row in state.ar_aging_snapshots
            ]
            snapshot = ARAgingSnapshot(
                aging_id=AR_AGING_ID,
                version=version,
                period=CLOSE_PERIOD,
                as_of_date=CLOSE_PERIOD_END.isoformat(),
                currency="USD",
                total_ar=float(total),
                current_amount=float(current),
                days_30=float(days_30),
                days_60=float(days_60),
                days_90_plus=float(days_90_plus),
                status="FINAL",
            )
            state.ar_aging_snapshots = state.ar_aging_snapshots + [snapshot]
            state = self._commit(state)
            return self._snapshot_view(state.ar_aging_snapshots[-1])
        except _Refusal as exc:
            return exc.payload()
        except ValidationError as exc:
            return {"error": True, "code": "VALIDATION_ERROR", "message": str(exc), "field": "as_of_date"}

    # -- readbacks ---------------------------------------------------------

    @tool
    def list_billing_references(self) -> dict:
        """Read clients with derived credit balances, engagements and rate cards.

        Args:
            None.

        Returns:
            dict: Lists clients (with credit_balance in USD), engagements and rate_cards, each sorted by ID for discovery of IDs and effective rates.
        """
        state = self.config
        return {
            "clients": [self._client_view(state, state.clients[key]) for key in sorted(state.clients)],
            "engagements": [self._engagement_view(state.engagements[key]) for key in sorted(state.engagements)],
            "rate_cards": [self._rate_view(state.rate_cards[key]) for key in sorted(state.rate_cards)],
        }

    @tool
    def list_time_entries(
        self,
        time_entry_id: Optional[str] = None,
        engagement_id: Optional[str] = None,
        client_id: Optional[str] = None,
        employee_id: Optional[str] = None,
        approval_status: Optional[Literal["APPROVED", "VOID"]] = None,
        billing_state: Optional[Literal["UNBILLED", "BILLED"]] = None,
    ) -> dict:
        """Read approved time entries with their retained rate and billing state.

        Args:
            time_entry_id: Filter by time entry ID.
            engagement_id: Filter by engagement ID.
            client_id: Filter by client ID.
            employee_id: Filter by employee ID, "EMP-0142" or "EMP-0207".
            approval_status: Filter by "APPROVED" or "VOID".
            billing_state: Filter by "UNBILLED" or "BILLED".

        Returns:
            dict: time_entries sorted by ID, each with hours, hourly_rate, approval_status, billing_state and invoice_id (null while unbilled).
        """
        try:
            want_id = _opt_str(time_entry_id, "time_entry_id")
            want_engagement = _opt_str(engagement_id, "engagement_id")
            want_client = _opt_str(client_id, "client_id")
            want_employee = _opt_str(employee_id, "employee_id")
            want_approval = _opt_str(approval_status, "approval_status")
            if want_approval is not None and want_approval not in ("APPROVED", "VOID"):
                raise _Refusal("VALIDATION_ERROR", "approval_status must be APPROVED or VOID.", "approval_status")
            want_billing = _opt_str(billing_state, "billing_state")
            if want_billing is not None and want_billing not in ("UNBILLED", "BILLED"):
                raise _Refusal("VALIDATION_ERROR", "billing_state must be UNBILLED or BILLED.", "billing_state")
            rows = []
            for key in sorted(self.config.time_entries):
                entry = self.config.time_entries[key]
                if want_id and entry.time_entry_id != want_id:
                    continue
                if want_engagement and entry.engagement_id != want_engagement:
                    continue
                if want_client and entry.client_id != want_client:
                    continue
                if want_employee and entry.employee_id != want_employee:
                    continue
                if want_approval and entry.approval_status != want_approval:
                    continue
                if want_billing and entry.billing_state != want_billing:
                    continue
                rows.append(self._time_entry_view(entry))
            return {"time_entries": rows}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_invoices(
        self,
        invoice_id: Optional[str] = None,
        draft_id: Optional[str] = None,
        client_id: Optional[str] = None,
        engagement_id: Optional[str] = None,
        status: Optional[Literal["DRAFT", "ISSUED"]] = None,
        period: Optional[str] = None,
    ) -> dict:
        """Read issued invoices with derived balances, or read editable drafts.

        Args:
            invoice_id: Select one issued invoice; cannot be combined with draft_id.
            draft_id: Select one editable draft; cannot be combined with invoice_id.
            client_id: Filter by client ID.
            engagement_id: Filter by engagement ID.
            status: "DRAFT" or "ISSUED"; restricts which of the two lists is populated.
            period: Filter by issue-date month in YYYY-MM.

        Returns:
            dict: invoices with lines, credit_memos, cash_applications, total, credit_total, cash_applied and open_balance;
            drafts with draft_id, selections and status DRAFT. Both lists are sorted by ID.
        """
        try:
            if invoice_id is not None and draft_id is not None:
                raise _Refusal("CONFLICTING_SELECTORS", "Provide either invoice_id or draft_id, not both.", "draft_id")
            want_invoice = _opt_str(invoice_id, "invoice_id")
            want_draft = _opt_str(draft_id, "draft_id")
            want_client = _opt_str(client_id, "client_id")
            want_engagement = _opt_str(engagement_id, "engagement_id")
            want_status = _opt_str(status, "status")
            if want_status is not None and want_status not in ("DRAFT", "ISSUED"):
                raise _Refusal("VALIDATION_ERROR", "status must be DRAFT or ISSUED.", "status")
            want_period = _opt_str(period, "period")
            if want_period is not None and not _ISO_PERIOD.match(want_period):
                raise _Refusal("VALIDATION_ERROR", "period must be YYYY-MM.", "period")
            invoices = []
            if want_status != "DRAFT":
                for key in sorted(self.config.invoices):
                    invoice = self.config.invoices[key]
                    if want_invoice and invoice.invoice_id != want_invoice:
                        continue
                    if want_client and invoice.client_id != want_client:
                        continue
                    if want_engagement and invoice.engagement_id != want_engagement:
                        continue
                    if want_period and invoice.issue_date[:7] != want_period:
                        continue
                    invoices.append(self._invoice_view(self.config, invoice))
            drafts = []
            if want_status != "ISSUED":
                for key in sorted(self.config.invoice_drafts):
                    draft = self.config.invoice_drafts[key]
                    if want_draft and draft.draft_id != want_draft:
                        continue
                    if want_client and draft.client_id != want_client:
                        continue
                    if want_engagement and draft.engagement_id != want_engagement:
                        continue
                    if want_period and draft.issue_date[:7] != want_period:
                        continue
                    drafts.append(self._draft_view(draft))
            return {"invoices": invoices, "drafts": drafts}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_received_documents(
        self,
        document_type: Literal["ALL", "BILLABLE_EXPENSE", "CASH_RECEIPT"] = "ALL",
        client_id: Optional[str] = None,
    ) -> dict:
        """Read every received billable expense version and cash receipt with local applications.

        Args:
            document_type: "ALL", "BILLABLE_EXPENSE" or "CASH_RECEIPT"; defaults to "ALL".
            client_id: Optional client ID filter applied to both document types.

        Returns:
            dict: billable_expenses with all wire fields plus current, and cash_receipts with all wire fields plus applications;
            both sorted by ID then version.
        """
        try:
            kind = _want_str(document_type, "document_type")
            if kind not in ("ALL", "BILLABLE_EXPENSE", "CASH_RECEIPT"):
                raise _Refusal("VALIDATION_ERROR", "document_type must be ALL, BILLABLE_EXPENSE or CASH_RECEIPT.", "document_type")
            want_client = _opt_str(client_id, "client_id")
            state = self.config
            expenses = []
            if kind != "CASH_RECEIPT":
                highest: Dict[str, int] = {}
                for row in state.billable_charges:
                    highest[row.charge_id] = max(highest.get(row.charge_id, 0), row.version)
                for row in sorted(state.billable_charges, key=lambda item: (item.charge_id, item.version)):
                    if want_client and row.client_id != want_client:
                        continue
                    is_current = row.version == highest.get(row.charge_id) and row.status == "APPROVED"
                    expenses.append(self._charge_view(row, is_current))
            receipts = []
            if kind != "BILLABLE_EXPENSE":
                for key in sorted(state.cash_receipts):
                    receipt = state.cash_receipts[key]
                    if want_client and receipt.client_id != want_client:
                        continue
                    receipts.append(self._receipt_view(state, receipt))
            return {"billable_expenses": expenses, "cash_receipts": receipts}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_ar_aging(self, period: Optional[str] = None) -> dict:
        """Read every AR aging snapshot version and status.

        Args:
            period: Optional period filter in YYYY-MM; omitted returns all snapshots.

        Returns:
            dict: snapshots sorted by aging_id then version, each with the full wire key set including SUPERSEDED predecessors.
        """
        try:
            want_period = _opt_str(period, "period")
            if want_period is not None and not _ISO_PERIOD.match(want_period):
                raise _Refusal("VALIDATION_ERROR", "period must be YYYY-MM.", "period")
            rows = [
                self._snapshot_view(row)
                for row in sorted(self.config.ar_aging_snapshots, key=lambda item: (item.aging_id, item.version))
                if want_period is None or row.period == want_period
            ]
            return {"snapshots": rows}
        except _Refusal as exc:
            return exc.payload()


DATABASE_SCHEMA = [
    Client,
    Engagement,
    RateCard,
    TimeEntry,
    ChargeRef,
    InvoiceDraft,
    InvoiceLine,
    Invoice,
    CreditMemo,
    BillableExpenseCharge,
    CashApplication,
    CashReceipt,
    ARAgingSnapshot,
    MainModel,
]

TOOL_CLASS = ClientBilling
