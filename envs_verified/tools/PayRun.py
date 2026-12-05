"""PayRun - settlement queue of the Riverton, Oregon accounts office."""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo ships with supported runtimes
    from zoneinfo import ZoneInfo

    _PACIFIC_TZ = ZoneInfo("America/Los_Angeles")
except Exception:  # pragma: no cover
    _PACIFIC_TZ = timezone(timedelta(hours=-7), "America/Los_Angeles")

SETTLEMENT_STATUSES = ["awaiting_schedule", "scheduled", "held", "released", "cancelled"]
UNRELEASED_STATUSES = ("awaiting_schedule", "scheduled", "held")
APPROVAL_STANDINGS = ["standing", "reopened", "superseded", "withdrawn"]
HOLD_REASON_CODES = [
    "approval_superseded",
    "reconciliation_reopened",
    "bank_details_missing",
    "vendor_payment_hold",
    "amount_discrepancy",
    "duplicate_suspected",
]
LOCAL_HOLD_REASON_CODES = [
    "bank_details_missing",
    "vendor_payment_hold",
    "amount_discrepancy",
    "duplicate_suspected",
]
CANCEL_REASON_CODES = [
    "scheduled_in_error",
    "wrong_vendor_bill_number",
    "wrong_period",
    "approval_withdrawn",
    "duplicate_settlement",
]
RUN_WEEKDAYS = ["Monday", "Thursday"]
RUN_WEEKDAY_INDEXES = (0, 3)
CUT_OFF_LOCAL = "15:00"
CUT_OFF_MINUTES = 15 * 60
BANK_ACCOUNTS = [
    {"reference": "1010", "name": "Operating Checking", "last4": "4417"},
    {"reference": "1020", "name": "AP Disbursement", "last4": "8890"},
]
OFFICE = {
    "name": "Riverton Accounts Office",
    "time_zone": "America/Los_Angeles",
    "utc_offset": "-07:00",
    "currency": "USD",
    "fiscal_month_end": "2026-07-31",
}
PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


# ---------------------------------------------------------------------------
# error envelopes
# ---------------------------------------------------------------------------
def _fault(code: str, message: str, detail: str, element: str = "") -> dict:
    return {
        "Fault": {
            "Error": [{"Message": message, "Detail": detail, "code": code, "element": element}],
            "type": "ValidationFault",
        },
        "status": "400",
        "success": False,
    }


def _validation_error(detail: str, element: str = "") -> dict:
    return _fault("6000", "Business Validation Error", detail, element)


def _not_found(detail: str, element: str = "") -> dict:
    return _fault("610", "Object Not Found", detail, element)


def _duplicate(detail: str, element: str = "") -> dict:
    return _fault("6240", "Duplicate Name Exists Error", detail, element)


def _stale(detail: str, element: str = "sync_token") -> dict:
    return _fault("5010", "Stale Object Error", detail, element)


# ---------------------------------------------------------------------------
# scalar helpers
# ---------------------------------------------------------------------------
def _now_utc(state) -> datetime:
    try:
        parsed = datetime.fromisoformat(state.current_time)
    except (TypeError, ValueError):
        parsed = datetime(2026, 7, 20, 14, 0, 0, tzinfo=timezone.utc)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _utc_text(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


def _local_text(moment: datetime) -> str:
    return moment.astimezone(_PACIFIC_TZ).isoformat(timespec="seconds")


def _parse_calendar_date(value) -> Optional[date]:
    if not isinstance(value, str) or len(value) != 10:
        return None
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _parse_instant(value) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _is_run_day(day: date) -> bool:
    return day.weekday() in RUN_WEEKDAY_INDEXES


def _upcoming_run_dates(today: date, count: int = 4) -> List[str]:
    found: List[str] = []
    cursor = today
    while len(found) < count:
        if _is_run_day(cursor):
            found.append(cursor.isoformat())
        cursor = cursor + timedelta(days=1)
    return found


def _period_ok(value) -> bool:
    return isinstance(value, str) and bool(PERIOD_RE.match(value))


def _text_ok(value) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _is_number(value) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(float(value))
    except (OverflowError, ValueError):
        return False


def _parse_amount(value) -> Optional[float]:
    if not _is_number(value):
        return None
    try:
        dec = Decimal(str(value))
        quantized = dec.quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None
    if not quantized.is_finite() or quantized != dec:
        return None
    return float(quantized)


def _sum_amounts(values) -> float:
    total = Decimal("0")
    for value in values:
        total += Decimal(str(value))
    return float(total.quantize(Decimal("0.01")))


def _bump(item: "SettlementItem", local_now_text: str) -> None:
    try:
        token = int(item.sync_token)
    except (TypeError, ValueError):
        token = 0
    item.sync_token = str(token + 1)
    item.updated_at = local_now_text


def item_amount(env, item: "SettlementItem") -> float:
    approval = env.config.approved_payables.get(item.approval_id)
    return approval.approved_amount if approval is not None else 0.0


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------
class ApprovedPayable(BaseModel):
    approval_id: str
    vendor_bill_number: str
    period: str
    reconciliation_version: str
    approved_amount: float = Field(gt=0)
    currency: Literal["USD"] = "USD"
    due_date: str
    vendor_name: str
    applied_credit_reference: Optional[str] = None
    credit_journal_reference: Optional[str] = None
    source_read_at: str
    standing: Literal["standing", "reopened", "superseded", "withdrawn"] = "standing"
    standing_evidence_reference: Optional[str] = None
    standing_note: Optional[str] = None
    standing_recorded_at: Optional[str] = None


class SettlementItem(BaseModel):
    settlement_reference: str
    vendor_bill_number: str
    period: str
    approval_id: str
    superseded_approval_id: Optional[str] = None
    status: Literal["awaiting_schedule", "scheduled", "held", "released", "cancelled"]
    scheduled_run_date: Optional[str] = None
    hold_reason_code: Optional[
        Literal[
            "approval_superseded",
            "reconciliation_reopened",
            "bank_details_missing",
            "vendor_payment_hold",
            "amount_discrepancy",
            "duplicate_suspected",
        ]
    ] = None
    hold_note: Optional[str] = None
    held_at: Optional[str] = None
    held_from_status: Optional[Literal["awaiting_schedule", "scheduled"]] = None
    cancelled_at: Optional[str] = None
    cancel_reason_code: Optional[
        Literal[
            "scheduled_in_error",
            "wrong_vendor_bill_number",
            "wrong_period",
            "approval_withdrawn",
            "duplicate_settlement",
        ]
    ] = None
    payment_reference: Optional[str] = None
    sync_token: str = "0"
    created_at: str
    updated_at: str


class SettledPayment(BaseModel):
    payment_id: str
    payment_reference: str
    txn_date: str
    pay_type: Literal["Check", "CreditCard"] = "Check"
    bank_account_reference: str
    bank_account_name: str
    bank_account_last4: str
    total_amount: float = Field(ge=0)
    currency: Literal["USD"] = "USD"
    payee_reference: str
    vendor_name: str
    line_amount: float = Field(ge=0)
    linked_txn_id: str
    linked_txn_type: Literal["Bill"] = "Bill"
    approval_id: str
    reconciliation_version: str
    vendor_bill_number: str
    period: str
    remittance_note: str
    check_print_status: Literal["NotSet", "NeedToPrint", "PrintComplete"] = "NeedToPrint"
    sync_token: str = "0"
    created_at: str
    last_updated_at: str
    settlement_reference: str


class PaymentRun(BaseModel):
    run_date: str
    status: Literal["open", "closed"] = "open"
    cut_off_local: str = CUT_OFF_LOCAL
    released_at: Optional[str] = None


class PayeeBankDetail(BaseModel):
    payee_reference: str
    vendor_name: str
    supplier_account_number: Optional[str] = None
    payment_method: Literal["ACH", "Check", "Wire"]
    bank_name: str
    account_last4: str
    routing_last4: Optional[str] = None
    remittance_email: Optional[str] = None
    status: Literal["active", "on_hold"] = "active"
    verified_at: str


class PaymentEvent(BaseModel):
    event_id: str
    event_type: Literal[
        "approval_recorded",
        "standing_recorded",
        "scheduled",
        "rescheduled",
        "corrected",
        "held",
        "hold_released",
        "released",
        "run_released",
        "cancelled",
    ]
    settlement_reference: Optional[str] = None
    payment_reference: Optional[str] = None
    vendor_bill_number: Optional[str] = None
    period: Optional[str] = None
    occurred_at: str
    occurred_at_local: str
    actor: str = "payment_clerk"
    reason_code: Optional[str] = None
    changed_fields: Dict[str, Dict[str, Optional[Union[str, float, int]]]] = Field(default_factory=dict)
    note: Optional[str] = None


# ---------------------------------------------------------------------------
# opening fixtures (shared opening facts: 2026-07-20T14:00:00+00:00)
# ---------------------------------------------------------------------------
def _opening_payees() -> Dict[str, PayeeBankDetail]:
    return {
        "56": PayeeBankDetail(
            payee_reference="56",
            vendor_name="Northwind Supplies",
            supplier_account_number="NW-ACC-20415",
            payment_method="ACH",
            bank_name="First Cascadia Bank",
            account_last4="7781",
            routing_last4="0921",
            remittance_email="ap@northwindsupplies.example",
            status="active",
            verified_at="2026-07-20T07:00:00-07:00",
        ),
        "61": PayeeBankDetail(
            payee_reference="61",
            vendor_name="Cascade Paper Co.",
            supplier_account_number="CP-ACC-11204",
            payment_method="ACH",
            bank_name="Columbia Credit Union",
            account_last4="3312",
            routing_last4="5510",
            remittance_email="ap@cascadepaper.example",
            status="active",
            verified_at="2026-06-15T09:12:00-07:00",
        ),
        "62": PayeeBankDetail(
            payee_reference="62",
            vendor_name="Harbor Freight Lines",
            supplier_account_number="HFL-ACC-77231",
            payment_method="Check",
            bank_name="Willamette Bank",
            account_last4="9044",
            routing_last4="2277",
            remittance_email="billing@harborfreightlines.example",
            status="active",
            verified_at="2026-07-10T10:40:00-07:00",
        ),
    }


def _opening_approvals() -> Dict[str, ApprovedPayable]:
    return {
        "APR-0001": ApprovedPayable(
            approval_id="APR-0001",
            vendor_bill_number="CP-3310",
            period="2026-06",
            reconciliation_version="v2",
            approved_amount=640.00,
            currency="USD",
            due_date="2026-07-15",
            vendor_name="Cascade Paper Co.",
            source_read_at="2026-06-17T15:01:00-07:00",
        ),
        "APR-0002": ApprovedPayable(
            approval_id="APR-0002",
            vendor_bill_number="HF-2088",
            period="2026-07",
            reconciliation_version="v1",
            approved_amount=1285.40,
            currency="USD",
            due_date="2026-08-14",
            vendor_name="Harbor Freight Lines",
            source_read_at="2026-07-15T16:20:00-07:00",
        ),
    }


def _opening_items() -> Dict[str, SettlementItem]:
    return {
        "STL-0001": SettlementItem(
            settlement_reference="STL-0001",
            vendor_bill_number="CP-3310",
            period="2026-06",
            approval_id="APR-0001",
            status="released",
            scheduled_run_date="2026-06-18",
            payment_reference="1040",
            sync_token="3",
            created_at="2026-06-17T15:04:00-07:00",
            updated_at="2026-06-18T07:22:10-07:00",
        ),
        "STL-0002": SettlementItem(
            settlement_reference="STL-0002",
            vendor_bill_number="HF-2088",
            period="2026-07",
            approval_id="APR-0002",
            status="released",
            scheduled_run_date="2026-07-16",
            payment_reference="1041",
            sync_token="3",
            created_at="2026-07-15T16:24:00-07:00",
            updated_at="2026-07-16T07:22:10-07:00",
        ),
    }


def _opening_payments() -> Dict[str, SettledPayment]:
    return {
        "145": SettledPayment(
            payment_id="145",
            payment_reference="1040",
            txn_date="2026-06-18",
            bank_account_reference="1010",
            bank_account_name="Operating Checking",
            bank_account_last4="4417",
            total_amount=640.00,
            payee_reference="61",
            vendor_name="Cascade Paper Co.",
            line_amount=640.00,
            linked_txn_id="CP-3310",
            approval_id="APR-0001",
            reconciliation_version="v2",
            vendor_bill_number="CP-3310",
            period="2026-06",
            remittance_note=(
                "Remittance: bill CP-3310 period 2026-06 reconciliation v2 approval APR-0001."
            ),
            created_at="2026-06-18T07:22:10-07:00",
            last_updated_at="2026-06-18T07:22:10-07:00",
            settlement_reference="STL-0001",
        ),
        "146": SettledPayment(
            payment_id="146",
            payment_reference="1041",
            txn_date="2026-07-16",
            bank_account_reference="1010",
            bank_account_name="Operating Checking",
            bank_account_last4="4417",
            total_amount=1285.40,
            payee_reference="62",
            vendor_name="Harbor Freight Lines",
            line_amount=1285.40,
            linked_txn_id="HF-2088",
            approval_id="APR-0002",
            reconciliation_version="v1",
            vendor_bill_number="HF-2088",
            period="2026-07",
            remittance_note=(
                "Remittance: bill HF-2088 period 2026-07 reconciliation v1 approval APR-0002."
            ),
            created_at="2026-07-16T07:22:10-07:00",
            last_updated_at="2026-07-16T07:22:10-07:00",
            settlement_reference="STL-0002",
        ),
    }


def _opening_runs() -> Dict[str, PaymentRun]:
    return {
        "2026-06-18": PaymentRun(
            run_date="2026-06-18", status="closed", released_at="2026-06-18T07:22:10-07:00"
        ),
        "2026-07-16": PaymentRun(
            run_date="2026-07-16", status="closed", released_at="2026-07-16T07:22:10-07:00"
        ),
    }


def _opening_events() -> Dict[str, PaymentEvent]:
    return {
        "EVT-000001": PaymentEvent(
            event_id="EVT-000001",
            event_type="approval_recorded",
            settlement_reference="STL-0001",
            vendor_bill_number="CP-3310",
            period="2026-06",
            occurred_at="2026-06-17T22:04:00+00:00",
            occurred_at_local="2026-06-17T15:04:00-07:00",
            changed_fields={"status": {"before": None, "after": "awaiting_schedule"}},
            note="Approval APR-0001 recorded from ApprovalDesk",
        ),
        "EVT-000002": PaymentEvent(
            event_id="EVT-000002",
            event_type="released",
            settlement_reference="STL-0001",
            payment_reference="1040",
            vendor_bill_number="CP-3310",
            period="2026-06",
            occurred_at="2026-06-18T14:22:10+00:00",
            occurred_at_local="2026-06-18T07:22:10-07:00",
            changed_fields={"status": {"before": "scheduled", "after": "released"}},
            note="Payment 1040 issued on run 2026-06-18",
        ),
        "EVT-000003": PaymentEvent(
            event_id="EVT-000003",
            event_type="approval_recorded",
            settlement_reference="STL-0002",
            vendor_bill_number="HF-2088",
            period="2026-07",
            occurred_at="2026-07-15T23:24:00+00:00",
            occurred_at_local="2026-07-15T16:24:00-07:00",
            changed_fields={"status": {"before": None, "after": "awaiting_schedule"}},
            note="Approval APR-0002 recorded from ApprovalDesk",
        ),
        "EVT-000004": PaymentEvent(
            event_id="EVT-000004",
            event_type="released",
            settlement_reference="STL-0002",
            payment_reference="1041",
            vendor_bill_number="HF-2088",
            period="2026-07",
            occurred_at="2026-07-16T14:22:10+00:00",
            occurred_at_local="2026-07-16T07:22:10-07:00",
            changed_fields={"status": {"before": "scheduled", "after": "released"}},
            note="Payment 1041 issued on run 2026-07-16",
        ),
    }


class PayRunState(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    approved_payables: Dict[str, ApprovedPayable] = Field(default_factory=_opening_approvals)
    settlement_items: Dict[str, SettlementItem] = Field(default_factory=_opening_items)
    settled_payments: Dict[str, SettledPayment] = Field(default_factory=_opening_payments)
    payment_runs: Dict[str, PaymentRun] = Field(default_factory=_opening_runs)
    payee_bank_details: Dict[str, PayeeBankDetail] = Field(default_factory=_opening_payees)
    payment_events: Dict[str, PaymentEvent] = Field(default_factory=_opening_events)
    settlement_seq: int = 2
    payment_id_seq: int = 146
    payment_reference_seq: int = 1041
    event_seq: int = 4
    payee_seq: int = 62


AUTHORING_POLICY = {
    "seed": [
        "/payee_bank_details",
        "/approved_payables",
        "/settlement_items",
        "/settled_payments",
        "/payment_runs",
        "/payment_events",
    ],
    "advance": [],
    "protected": [
        "/settled_payments/*/payment_id",
        "/settled_payments/*/payment_reference",
        "/settled_payments/*/approval_id",
        "/settled_payments/*/settlement_reference",
        "/settlement_items/*/settlement_reference",
        "/approved_payables/*/approval_id",
        "/payment_events/*/event_id",
        "/payment_runs/*/run_date",
    ],
    "collections": {
        "/settlement_items": {
            "key": "settlement_reference",
            "counter": "/settlement_seq",
            "counter_prefix": "STL-",
        },
        "/settled_payments": {"key": "payment_id", "counter": "/payment_id_seq"},
        "/payment_events": {"key": "event_id", "counter": "/event_seq", "counter_prefix": "EVT-"},
        "/payee_bank_details": {"key": "payee_reference", "counter": "/payee_seq"},
        "/approved_payables": {"key": "approval_id"},
        "/payment_runs": {"key": "run_date"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits of the PayRun state."""
    payees = after.get("payee_bank_details") or {}
    approvals = after.get("approved_payables") or {}
    items = after.get("settlement_items") or {}
    payments = after.get("settled_payments") or {}

    for payment_id, previous in (before.get("settled_payments") or {}).items():
        current = payments.get(payment_id)
        if current is not None and current != previous:
            raise ValueError(
                f"settled_payments/{payment_id}: an issued payment is immutable; "
                f"payment {previous.get('payment_reference')} cannot be rewritten"
            )

    for reference, item in items.items():
        approval = approvals.get(item.get("approval_id"))
        if approval is None:
            raise ValueError(
                f"settlement_items/{reference}/approval_id: approval "
                f"{item.get('approval_id')} is not recorded; record it under approved_payables first"
            )
        if (
            approval.get("vendor_bill_number") != item.get("vendor_bill_number")
            or approval.get("period") != item.get("period")
        ):
            raise ValueError(
                f"settlement_items/{reference}: key {item.get('vendor_bill_number')}/"
                f"{item.get('period')} must equal approval {approval.get('approval_id')} key "
                f"{approval.get('vendor_bill_number')}/{approval.get('period')}"
            )
        if item.get("status") == "released":
            reference_value = item.get("payment_reference")
            if not any(
                payment.get("payment_reference") == reference_value for payment in payments.values()
            ):
                raise ValueError(
                    f"settlement_items/{reference}/payment_reference: released item must cite an "
                    f"issued payment DocNumber in settled_payments, got {reference_value!r}"
                )

    for payment_id, payment in payments.items():
        item = items.get(payment.get("settlement_reference"))
        if item is None:
            raise ValueError(
                f"settled_payments/{payment_id}/settlement_reference: queue item "
                f"{payment.get('settlement_reference')} does not exist"
            )
        if item.get("payment_reference") != payment.get("payment_reference"):
            raise ValueError(
                f"settled_payments/{payment_id}: DocNumber {payment.get('payment_reference')} must "
                f"match settlement_items/{item.get('settlement_reference')}/payment_reference"
            )
        if Decimal(str(payment.get("total_amount"))) != Decimal(str(payment.get("line_amount"))):
            raise ValueError(
                f"settled_payments/{payment_id}/line_amount: must equal total_amount "
                f"{payment.get('total_amount')}, got {payment.get('line_amount')}"
            )

    seen: Dict[tuple, str] = {}
    for reference, item in items.items():
        if item.get("status") in UNRELEASED_STATUSES:
            key = (item.get("vendor_bill_number"), item.get("period"))
            if key in seen:
                raise ValueError(
                    f"settlement_items/{reference}: key {key[0]}/{key[1]} already has unreleased "
                    f"item {seen[key]}; one unreleased item per vendor bill number and period"
                )
            seen[key] = reference


class PayRun:
    """Settlement queue for the Riverton, Oregon accounts office."""

    def __init__(self, config: dict):
        self.config = PayRunState(**config)

    # -- private helpers ---------------------------------------------------
    def _utc_now(self) -> datetime:
        return _now_utc(self.config)

    def _local_now(self) -> datetime:
        return self._utc_now().astimezone(_PACIFIC_TZ)

    def _local_today(self) -> date:
        return self._local_now().date()

    def _local_now_text(self) -> str:
        return _local_text(self._utc_now())

    def _past_due(self, item: SettlementItem) -> bool:
        approval = self.config.approved_payables.get(item.approval_id)
        if approval is None or not item.scheduled_run_date:
            return False
        return item.scheduled_run_date > approval.due_date

    def _approval_view(self, approval: ApprovedPayable) -> dict:
        return {
            "approval_id": approval.approval_id,
            "vendor_bill_number": approval.vendor_bill_number,
            "period": approval.period,
            "reconciliation_version": approval.reconciliation_version,
            "approved_amount": approval.approved_amount,
            "currency": approval.currency,
            "due_date": approval.due_date,
            "vendor_name": approval.vendor_name,
            "applied_credit_reference": approval.applied_credit_reference,
            "credit_journal_reference": approval.credit_journal_reference,
            "source_read_at": approval.source_read_at,
            "standing": approval.standing,
            "standing_evidence_reference": approval.standing_evidence_reference,
            "standing_note": approval.standing_note,
            "standing_recorded_at": approval.standing_recorded_at,
        }

    def _item_summary(self, item: SettlementItem) -> dict:
        approval = self.config.approved_payables.get(item.approval_id)
        return {
            "settlement_reference": item.settlement_reference,
            "vendor_bill_number": item.vendor_bill_number,
            "period": item.period,
            "status": item.status,
            "approval_id": item.approval_id,
            "reconciliation_version": approval.reconciliation_version if approval else None,
            "approved_amount": approval.approved_amount if approval else None,
            "currency": approval.currency if approval else None,
            "due_date": approval.due_date if approval else None,
            "vendor_name": approval.vendor_name if approval else None,
            "scheduled_run_date": item.scheduled_run_date,
            "past_due": self._past_due(item),
            "hold_reason_code": item.hold_reason_code,
            "payment_reference": item.payment_reference,
            "sync_token": item.sync_token,
        }

    def _item_detail(self, item: SettlementItem) -> dict:
        approval = self.config.approved_payables.get(item.approval_id)
        payment = self._payment_by_reference(item.payment_reference)
        return {
            "settlement_reference": item.settlement_reference,
            "vendor_bill_number": item.vendor_bill_number,
            "period": item.period,
            "status": item.status,
            "scheduled_run_date": item.scheduled_run_date,
            "past_due": self._past_due(item),
            "sync_token": item.sync_token,
            "created_at": item.created_at,
            "updated_at": item.updated_at,
            "hold": {
                "reason_code": item.hold_reason_code,
                "note": item.hold_note,
                "held_at": item.held_at,
            },
            "cancellation": {
                "cancelled_at": item.cancelled_at,
                "reason_code": item.cancel_reason_code,
            },
            "superseded_approval_id": item.superseded_approval_id,
            "payment_reference": item.payment_reference,
            "approval": self._approval_view(approval) if approval else None,
            "payment": self._payment_view(payment) if payment else None,
        }

    def _payment_view(self, payment: SettledPayment) -> dict:
        payee = self.config.payee_bank_details.get(payment.payee_reference)
        return {
            "Id": payment.payment_id,
            "SyncToken": payment.sync_token,
            "DocNumber": payment.payment_reference,
            "TxnDate": payment.txn_date,
            "PayType": payment.pay_type,
            "CheckPayment": {
                "BankAccountRef": {
                    "value": payment.bank_account_reference,
                    "name": payment.bank_account_name,
                },
                "PrintStatus": payment.check_print_status,
            },
            "VendorRef": {"value": payment.payee_reference, "name": payment.vendor_name},
            "APAccountRef": {"value": "33", "name": "Accounts Payable (A/P)"},
            "TotalAmt": payment.total_amount,
            "CurrencyRef": {"value": "USD", "name": "United States Dollar"},
            "PrivateNote": payment.remittance_note,
            "Line": [
                {
                    "Amount": payment.line_amount,
                    "LinkedTxn": [{"TxnId": payment.linked_txn_id, "TxnType": "Bill"}],
                }
            ],
            "MetaData": {
                "CreateTime": payment.created_at,
                "LastUpdatedTime": payment.last_updated_at,
            },
            "PayRunRef": {
                "approval_id": payment.approval_id,
                "reconciliation_version": payment.reconciliation_version,
                "vendor_bill_number": payment.vendor_bill_number,
                "period": payment.period,
                "settlement_reference": payment.settlement_reference,
                "remittance_email": payee.remittance_email if payee else None,
            },
            "domain": "QBO",
            "sparse": False,
        }

    def _payee_view(self, payee: PayeeBankDetail) -> dict:
        return {
            "payee_reference": payee.payee_reference,
            "vendor_name": payee.vendor_name,
            "supplier_account_number": payee.supplier_account_number,
            "payment_method": payee.payment_method,
            "bank_name": payee.bank_name,
            "account_last4": payee.account_last4,
            "routing_last4": payee.routing_last4,
            "remittance_email": payee.remittance_email,
            "status": payee.status,
            "verified_at": payee.verified_at,
        }

    def _payment_by_reference(self, reference: Optional[str]) -> Optional[SettledPayment]:
        if not reference:
            return None
        for payment in self.config.settled_payments.values():
            if payment.payment_reference == reference:
                return payment
        return None

    def _find_payee(self, vendor_name: str) -> Optional[PayeeBankDetail]:
        target = vendor_name.strip().lower()
        for reference in sorted(self.config.payee_bank_details):
            payee = self.config.payee_bank_details[reference]
            if payee.vendor_name.strip().lower() == target:
                return payee
        return None

    def _bank_account(self, reference) -> Optional[dict]:
        for account in BANK_ACCOUNTS:
            if account["reference"] == reference:
                return account
        return None

    def _unreleased_items_for_key(self, bill_number: str, period: str) -> List[SettlementItem]:
        found = [
            item
            for item in self.config.settlement_items.values()
            if item.vendor_bill_number == bill_number
            and item.period == period
            and item.status in UNRELEASED_STATUSES
        ]
        return sorted(found, key=lambda item: item.settlement_reference)

    def _next_settlement_reference(self) -> str:
        sequence = self.config.settlement_seq
        while True:
            sequence += 1
            candidate = f"STL-{sequence:04d}"
            if candidate not in self.config.settlement_items:
                break
        self.config.settlement_seq = sequence
        return candidate

    def _next_payment_id(self) -> str:
        sequence = self.config.payment_id_seq
        while True:
            sequence += 1
            candidate = str(sequence)
            if candidate not in self.config.settled_payments:
                break
        self.config.payment_id_seq = sequence
        return candidate

    def _next_payment_reference(self) -> str:
        sequence = self.config.payment_reference_seq
        while True:
            sequence += 1
            candidate = str(sequence)
            if self._payment_by_reference(candidate) is None:
                break
        self.config.payment_reference_seq = sequence
        return candidate

    def _next_payee_reference(self) -> str:
        sequence = self.config.payee_seq
        while True:
            sequence += 1
            candidate = str(sequence)
            if candidate not in self.config.payee_bank_details:
                break
        self.config.payee_seq = sequence
        return candidate

    def _peek_next_payment_reference(self) -> str:
        highest = self.config.payment_reference_seq
        for payment in self.config.settled_payments.values():
            if payment.payment_reference.isdigit():
                highest = max(highest, int(payment.payment_reference))
        candidate = highest + 1
        while self._payment_by_reference(str(candidate)) is not None:
            candidate += 1
        return str(candidate)

    def _append_event(
        self,
        event_type: str,
        settlement_reference: Optional[str] = None,
        payment_reference: Optional[str] = None,
        vendor_bill_number: Optional[str] = None,
        period: Optional[str] = None,
        reason_code: Optional[str] = None,
        changed_fields: Optional[Dict[str, Dict[str, Optional[Union[str, float, int]]]]] = None,
        note: Optional[str] = None,
    ) -> PaymentEvent:
        moment = self._utc_now()
        sequence = self.config.event_seq
        while True:
            sequence += 1
            event_id = f"EVT-{sequence:06d}"
            if event_id not in self.config.payment_events:
                break
        self.config.event_seq = sequence
        event = PaymentEvent(
            event_id=event_id,
            event_type=event_type,
            settlement_reference=settlement_reference,
            payment_reference=payment_reference,
            vendor_bill_number=vendor_bill_number,
            period=period,
            occurred_at=_utc_text(moment),
            occurred_at_local=_local_text(moment),
            reason_code=reason_code,
            changed_fields=changed_fields or {},
            note=note,
        )
        self.config.payment_events[event_id] = event
        return event

    def _remittance_note(self, approval: ApprovedPayable) -> str:
        note = (
            f"Remittance: bill {approval.vendor_bill_number} period {approval.period} "
            f"reconciliation {approval.reconciliation_version} approval {approval.approval_id}"
        )
        if approval.applied_credit_reference and approval.credit_journal_reference:
            note += (
                f"; credit {approval.applied_credit_reference} applied "
                f"(journal {approval.credit_journal_reference})."
            )
        elif approval.applied_credit_reference:
            note += f"; credit {approval.applied_credit_reference} applied."
        else:
            note += "."
        return note

    def _approval_record_view(self, item: SettlementItem, approval: ApprovedPayable) -> dict:
        return {
            "settlement_reference": item.settlement_reference,
            "vendor_bill_number": item.vendor_bill_number,
            "period": item.period,
            "status": item.status,
            "scheduled_run_date": item.scheduled_run_date,
            "sync_token": item.sync_token,
            "superseded_approval_id": item.superseded_approval_id,
            "payment_reference": item.payment_reference,
            "created_at": item.created_at,
            "approval": {
                "approval_id": approval.approval_id,
                "reconciliation_version": approval.reconciliation_version,
                "approved_amount": approval.approved_amount,
                "currency": approval.currency,
                "due_date": approval.due_date,
                "vendor_name": approval.vendor_name,
                "applied_credit_reference": approval.applied_credit_reference,
                "credit_journal_reference": approval.credit_journal_reference,
                "source_read_at": approval.source_read_at,
                "standing": approval.standing,
            },
        }

    def _issue_payment(
        self, item: SettlementItem, approval: ApprovedPayable, payee: PayeeBankDetail, account: dict
    ) -> SettledPayment:
        issued_at = self._local_now_text()
        payment = SettledPayment(
            payment_id=self._next_payment_id(),
            payment_reference=self._next_payment_reference(),
            txn_date=item.scheduled_run_date or "",
            bank_account_reference=account["reference"],
            bank_account_name=account["name"],
            bank_account_last4=account["last4"],
            total_amount=approval.approved_amount,
            payee_reference=payee.payee_reference,
            vendor_name=approval.vendor_name,
            line_amount=approval.approved_amount,
            linked_txn_id=item.vendor_bill_number,
            approval_id=approval.approval_id,
            reconciliation_version=approval.reconciliation_version,
            vendor_bill_number=item.vendor_bill_number,
            period=item.period,
            remittance_note=self._remittance_note(approval),
            created_at=issued_at,
            last_updated_at=issued_at,
            settlement_reference=item.settlement_reference,
        )
        self.config.settled_payments[payment.payment_id] = payment
        return payment

    def _release_precheck(self, item: SettlementItem, account: dict):
        """Returns (fault, hold_reason_code); (None, None) means releasable."""
        approval = self.config.approved_payables.get(item.approval_id)
        if item.status != "scheduled":
            return (
                _validation_error(
                    f"Settlement {item.settlement_reference} is {item.status}; only a scheduled item "
                    "can be released.",
                    "settlement_reference",
                ),
                None,
            )
        if approval is None:
            return (
                _validation_error(
                    f"Approval {item.approval_id} is not recorded locally.", "approval_id"
                ),
                "approval_superseded",
            )
        if approval.standing != "standing":
            evidence = approval.standing_evidence_reference or "no evidence reference"
            return (
                _validation_error(
                    f"Approval {approval.approval_id} is {approval.standing} ({evidence}); a new "
                    f"standing approval must be recorded before {item.vendor_bill_number} period "
                    f"{item.period} can settle.",
                    "settlement_reference",
                ),
                "approval_superseded",
            )
        if approval.currency != "USD":
            return (
                _validation_error(
                    f"Approval {approval.approval_id} currency is {approval.currency}; only USD settles here.",
                    "approval_id",
                ),
                "amount_discrepancy",
            )
        if _parse_amount(approval.approved_amount) is None or approval.approved_amount <= 0:
            return (
                _validation_error(
                    f"Approval {approval.approval_id} approved_amount {approval.approved_amount!r} is "
                    "not a positive USD amount with at most 2 decimals.",
                    "approved_amount",
                ),
                "amount_discrepancy",
            )
        for payment in self.config.settled_payments.values():
            if payment.approval_id == approval.approval_id:
                return (
                    _duplicate(
                        f"Approval {approval.approval_id} was already released as payment "
                        f"{payment.payment_reference}; a second release for the same approval is refused.",
                        "approval_id",
                    ),
                    "duplicate_suspected",
                )
        run_date = _parse_calendar_date(item.scheduled_run_date)
        if run_date is None:
            return (
                _validation_error(
                    f"Settlement {item.settlement_reference} has no valid scheduled run date.",
                    "scheduled_run_date",
                ),
                "amount_discrepancy",
            )
        today = self._local_today()
        local = self._local_now()
        if run_date < today:
            return (
                _validation_error(
                    f"Run {run_date.isoformat()} is earlier than today ({today.isoformat()}) and "
                    "cannot be released.",
                    "scheduled_run_date",
                ),
                "amount_discrepancy",
            )
        if run_date == today and (local.hour * 60 + local.minute) >= CUT_OFF_MINUTES:
            return (
                _validation_error(
                    f"Run {run_date.isoformat()} is past the {CUT_OFF_LOCAL} PDT cut-off and cannot "
                    "be released.",
                    "scheduled_run_date",
                ),
                "amount_discrepancy",
            )
        payee = self._find_payee(approval.vendor_name)
        if payee is None:
            return (
                _validation_error(
                    f"No bank details are on file for payee {approval.vendor_name!r}; save an active "
                    "payee record before release.",
                    "vendor_name",
                ),
                "bank_details_missing",
            )
        if payee.status != "active":
            return (
                _validation_error(
                    f"Bank details for payee {approval.vendor_name!r} are {payee.status}; release is "
                    "refused until an active record is saved.",
                    "vendor_name",
                ),
                "bank_details_missing",
            )
        return None, None

    def _schedule_precheck(self, item: SettlementItem, run_date_text: str):
        """Returns (fault, parsed_run_date) for placing an item on a run date."""
        approval = self.config.approved_payables.get(item.approval_id)
        if approval is None:
            return _validation_error(
                f"Approval {item.approval_id} is not recorded locally.", "approval_id"
            ), None
        if approval.standing != "standing":
            evidence = approval.standing_evidence_reference or "no evidence reference"
            return _validation_error(
                f"Approval {approval.approval_id} is {approval.standing} ({evidence}); only a standing "
                "approval can be scheduled.",
                "approval_id",
            ), None
        run_date = _parse_calendar_date(run_date_text)
        if run_date is None:
            return _validation_error(
                f"run_date {run_date_text!r} must be a calendar date YYYY-MM-DD.", "run_date"
            ), None
        if not _is_run_day(run_date):
            return _validation_error(
                f"run_date {run_date.isoformat()} is a {run_date.strftime('%A')}; payment runs occur "
                "only on Monday and Thursday.",
                "run_date",
            ), None
        if run_date < self._local_today():
            return _validation_error(
                f"run_date {run_date.isoformat()} is earlier than today "
                f"({self._local_today().isoformat()}).",
                "run_date",
            ), None
        run = self.config.payment_runs.get(run_date.isoformat())
        if run is not None and run.status == "closed":
            return _validation_error(
                f"Run {run_date.isoformat()} is already closed; schedule the item on an open run date.",
                "run_date",
            ), None
        payee = self._find_payee(approval.vendor_name)
        if payee is None:
            return _validation_error(
                f"No bank details are on file for payee {approval.vendor_name!r}; save an active payee "
                "record before scheduling.",
                "vendor_name",
            ), None
        if payee.status != "active":
            return _validation_error(
                f"Bank details for payee {approval.vendor_name!r} are {payee.status}; scheduling is "
                "refused until an active record is saved.",
                "vendor_name",
            ), None
        return None, run_date

    def _ensure_run(self, run_date_text: str) -> PaymentRun:
        run = self.config.payment_runs.get(run_date_text)
        if run is None:
            run = PaymentRun(run_date=run_date_text, status="open", cut_off_local=CUT_OFF_LOCAL)
            self.config.payment_runs[run_date_text] = run
        return run

    # -- read tools --------------------------------------------------------
    @tool
    def get_reference_data(self) -> dict:
        """Returns the closed vocabularies the payment clerk forms inputs from.

        Includes the office profile, the current instant in UTC and America/Los_Angeles
        with its local date, weekday and time, whether today is a run day, whether the
        15:00 cut-off has passed, the next four Monday/Thursday run dates on or after
        today, the next payment DocNumber, the bank accounts on file and every closed
        code list used by the write tools.

        Returns:
            A catalog object with `office`, `now`, `is_run_day`, `cut_off_passed_today`,
            `cut_off_local`, `run_weekdays`, `upcoming_run_dates`,
            `next_payment_reference` and the status/reason/pay-type/bank vocabularies.
        """
        now_utc = self._utc_now()
        local = now_utc.astimezone(_PACIFIC_TZ)
        today = local.date()
        minutes = local.hour * 60 + local.minute
        return {
            "office": dict(OFFICE),
            "now": {
                "utc": _utc_text(now_utc),
                "local": _local_text(now_utc),
                "local_date": today.isoformat(),
                "local_weekday": local.strftime("%A"),
                "local_time": local.strftime("%H:%M"),
            },
            "is_run_day": _is_run_day(today),
            "cut_off_passed_today": minutes >= CUT_OFF_MINUTES,
            "cut_off_local": CUT_OFF_LOCAL,
            "run_weekdays": list(RUN_WEEKDAYS),
            "upcoming_run_dates": _upcoming_run_dates(today),
            "next_payment_reference": str(self._peek_next_payment_reference()),
            "settlement_statuses": list(SETTLEMENT_STATUSES),
            "approval_standings": list(APPROVAL_STANDINGS),
            "hold_reason_codes": list(HOLD_REASON_CODES),
            "cancel_reason_codes": list(CANCEL_REASON_CODES),
            "pay_types": ["Check", "CreditCard"],
            "check_print_statuses": ["NotSet", "NeedToPrint", "PrintComplete"],
            "payment_methods": ["ACH", "Check", "Wire"],
            "run_statuses": ["open", "closed"],
            "payee_statuses": ["active", "on_hold"],
            "bank_accounts": [dict(account) for account in BANK_ACCOUNTS],
            "periods_on_file": sorted(
                {item.period for item in self.config.settlement_items.values()}
            ),
        }

    @tool
    def list_settlement_items(
        self,
        vendor_bill_number: Optional[str] = None,
        period: Optional[str] = None,
        status: Optional[
            Literal["awaiting_schedule", "scheduled", "held", "released", "cancelled"]
        ] = None,
        vendor_name: Optional[str] = None,
        approval_id: Optional[str] = None,
        scheduled_run_date: Optional[str] = None,
        due_date_from: Optional[str] = None,
        due_date_to: Optional[str] = None,
        startposition: int = 1,
        maxresults: int = 25,
    ) -> dict:
        """Lists queue items, newest first, filtered by any of the optional arguments.

        Args:
            vendor_bill_number: Exact vendor bill number such as `NW-4471`.
            period: Calendar-month period `YYYY-MM` such as `2026-07`.
            status: One of `awaiting_schedule`, `scheduled`, `held`, `released`, `cancelled`.
            vendor_name: Case-insensitive match on the carried approval's vendor name.
            approval_id: ApprovalDesk approval ID the item carries.
            scheduled_run_date: Pacific run date `YYYY-MM-DD`.
            due_date_from: Inclusive lower bound on the carried due date, `YYYY-MM-DD`.
            due_date_to: Inclusive upper bound on the carried due date, `YYYY-MM-DD`.
            startposition: 1-based index of the first row; defaults to 1.
            maxresults: Maximum rows to return, 1 to 100; defaults to 25.

        Returns:
            `settlement_items` compact rows with status, schedule, computed `past_due`,
            hold code and payment reference, plus `startPosition`, `maxResults` and the
            true `totalCount`.
        """
        if status is not None and status not in SETTLEMENT_STATUSES:
            return _validation_error(
                "status must be one of " + ", ".join(SETTLEMENT_STATUSES) + ".", "status"
            )
        if period is not None and not _period_ok(period):
            return _validation_error("period must be a calendar month YYYY-MM, e.g. 2026-07.", "period")
        if not isinstance(startposition, int) or isinstance(startposition, bool) or startposition < 1:
            return _validation_error("startposition must be an integer of 1 or more.", "startposition")
        if not isinstance(maxresults, int) or isinstance(maxresults, bool) or not 1 <= maxresults <= 100:
            return _validation_error("maxresults must be an integer from 1 to 100.", "maxresults")
        low = high = None
        if due_date_from is not None:
            low = _parse_calendar_date(due_date_from)
            if low is None:
                return _validation_error("due_date_from must be a date YYYY-MM-DD.", "due_date_from")
        if due_date_to is not None:
            high = _parse_calendar_date(due_date_to)
            if high is None:
                return _validation_error("due_date_to must be a date YYYY-MM-DD.", "due_date_to")

        rows = []
        for item in self.config.settlement_items.values():
            approval = self.config.approved_payables.get(item.approval_id)
            if vendor_bill_number is not None and item.vendor_bill_number != vendor_bill_number:
                continue
            if period is not None and item.period != period:
                continue
            if status is not None and item.status != status:
                continue
            if approval_id is not None and item.approval_id != approval_id:
                continue
            if scheduled_run_date is not None and item.scheduled_run_date != scheduled_run_date:
                continue
            if vendor_name is not None:
                carried = approval.vendor_name if approval else ""
                if vendor_name.strip().lower() not in carried.strip().lower():
                    continue
            if low is not None or high is not None:
                if approval is None:
                    continue
                due = _parse_calendar_date(approval.due_date)
                if due is None:
                    continue
                if low is not None and due < low:
                    continue
                if high is not None and due > high:
                    continue
            rows.append(item)

        rows.sort(key=lambda item: (item.created_at, item.settlement_reference), reverse=True)
        total = len(rows)
        window = rows[startposition - 1: startposition - 1 + maxresults]
        return {
            "settlement_items": [self._item_summary(item) for item in window],
            "startPosition": startposition,
            "maxResults": maxresults,
            "totalCount": total,
        }

    @tool
    def get_settlement_item(
        self,
        settlement_reference: Optional[str] = None,
        vendor_bill_number: Optional[str] = None,
        period: Optional[str] = None,
        payment_reference: Optional[str] = None,
    ) -> dict:
        """Reads one queue item by settlement reference, bill key or payment reference.

        Supply exactly one locator form: `settlement_reference`, or
        `vendor_bill_number` together with `period`, or `payment_reference`.

        Args:
            settlement_reference: Local queue handle such as `STL-0007`.
            vendor_bill_number: Vendor bill number such as `NW-4471`; needs `period`.
            period: Calendar-month period `YYYY-MM`; needs `vendor_bill_number`.
            payment_reference: Issued payment DocNumber such as `1042`.

        Returns:
            The full item with the carried approval, hold and cancellation blocks,
            `past_due`, `sync_token` and, once released, the BillPayment-shaped
            `payment` including `PrivateNote` remittance wording.
        """
        forms = [settlement_reference is not None, vendor_bill_number is not None or period is not None,
                 payment_reference is not None]
        if sum(1 for form in forms if form) != 1:
            return _validation_error(
                "Supply exactly one locator: settlement_reference, or vendor_bill_number with "
                "period, or payment_reference.",
                "settlement_reference",
            )
        if vendor_bill_number is not None or period is not None:
            if not _text_ok(vendor_bill_number) or not _text_ok(period):
                return _validation_error(
                    "vendor_bill_number and period must both be supplied together.", "period"
                )
            if not _period_ok(period):
                return _validation_error("period must be a calendar month YYYY-MM.", "period")
            matches = [
                item
                for item in self.config.settlement_items.values()
                if item.vendor_bill_number == vendor_bill_number and item.period == period
            ]
            if not matches:
                return _not_found(
                    f"No settlement item matches {vendor_bill_number} period {period}.",
                    "vendor_bill_number",
                )
            unreleased = [item for item in matches if item.status in UNRELEASED_STATUSES]
            if len(unreleased) == 1:
                return self._item_detail(unreleased[0])
            if len(unreleased) > 1:
                return _validation_error(
                    f"Key {vendor_bill_number} period {period} matches several unreleased items: "
                    + ", ".join(item.settlement_reference for item in unreleased)
                    + ".",
                    "vendor_bill_number",
                )
            if len(matches) == 1:
                return self._item_detail(matches[0])
            return _validation_error(
                f"Key {vendor_bill_number} period {period} matches several retained items: "
                + ", ".join(sorted(item.settlement_reference for item in matches))
                + "; read one by settlement_reference.",
                "vendor_bill_number",
            )

        if payment_reference is not None:
            payment = self._payment_by_reference(payment_reference)
            if payment is None:
                return _not_found(
                    f"No settlement item matches payment_reference {payment_reference}.",
                    "payment_reference",
                )
            item = self.config.settlement_items.get(payment.settlement_reference)
            if item is None:
                return _not_found(
                    f"Payment {payment_reference} cites missing queue item "
                    f"{payment.settlement_reference}.",
                    "payment_reference",
                )
            return self._item_detail(item)

        item = self.config.settlement_items.get(settlement_reference)
        if item is None:
            return _not_found(
                f"No settlement item matches settlement_reference {settlement_reference}.",
                "settlement_reference",
            )
        return self._item_detail(item)

    def _run_row(self, run: PaymentRun) -> dict:
        scheduled = [
            item
            for item in self.config.settlement_items.values()
            if item.status == "scheduled" and item.scheduled_run_date == run.run_date
        ]
        held = [
            item
            for item in self.config.settlement_items.values()
            if item.status == "held" and item.scheduled_run_date == run.run_date
        ]
        released = [
            payment
            for payment in self.config.settled_payments.values()
            if payment.txn_date == run.run_date
        ]
        return {
            "run_date": run.run_date,
            "status": run.status,
            "cut_off_local": run.cut_off_local,
            "released_at": run.released_at,
            "scheduled_count": len(scheduled),
            "scheduled_total_amount": _sum_amounts(item_amount(self, item) for item in scheduled),
            "held_count": len(held),
            "released_count": len(released),
            "released_total_amount": _sum_amounts(payment.total_amount for payment in released),
        }

    @tool
    def list_payment_runs(
        self,
        status: Optional[Literal["open", "closed"]] = None,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
        startposition: int = 1,
        maxresults: int = 25,
    ) -> dict:
        """Lists payment run dates ascending with their status and derived queue totals.

        Args:
            status: `open` or `closed`; omit to list both.
            from_date: Inclusive lower bound on run_date, `YYYY-MM-DD`.
            to_date: Inclusive upper bound on run_date, `YYYY-MM-DD`.
            startposition: 1-based index of the first row; defaults to 1.
            maxresults: Maximum rows to return, 1 to 100; defaults to 25.

        Returns:
            `payment_runs` rows with status, cut-off, `released_at`, scheduled/held/released
            counts and USD totals, plus `startPosition`, `maxResults` and `totalCount`.
        """
        if status is not None and status not in ("open", "closed"):
            return _validation_error("status must be open or closed.", "status")
        low = high = None
        if from_date is not None:
            low = _parse_calendar_date(from_date)
            if low is None:
                return _validation_error("from_date must be a date YYYY-MM-DD.", "from_date")
        if to_date is not None:
            high = _parse_calendar_date(to_date)
            if high is None:
                return _validation_error("to_date must be a date YYYY-MM-DD.", "to_date")
        if not isinstance(startposition, int) or isinstance(startposition, bool) or startposition < 1:
            return _validation_error("startposition must be an integer of 1 or more.", "startposition")
        if not isinstance(maxresults, int) or isinstance(maxresults, bool) or not 1 <= maxresults <= 100:
            return _validation_error("maxresults must be an integer from 1 to 100.", "maxresults")

        runs = sorted(self.config.payment_runs.values(), key=lambda run: run.run_date)
        rows = []
        for run in runs:
            if status is not None and run.status != status:
                continue
            day = _parse_calendar_date(run.run_date)
            if low is not None and (day is None or day < low):
                continue
            if high is not None and (day is None or day > high):
                continue
            rows.append(self._run_row(run))
        total = len(rows)
        window = rows[startposition - 1: startposition - 1 + maxresults]
        return {
            "payment_runs": window,
            "startPosition": startposition,
            "maxResults": maxresults,
            "totalCount": total,
        }

    @tool
    def get_payment_run(self, run_date: str) -> dict:
        """Reads one payment run date with its header, derived totals and queued items.

        Args:
            run_date: Pacific run date `YYYY-MM-DD`, e.g. `2026-07-20`.

        Returns:
            `run` with status, cut-off, `released_at` and derived counts and USD totals,
            plus `settlement_items` rows for every item scheduled on or paid by that run.
        """
        day = _parse_calendar_date(run_date)
        if day is None:
            return _validation_error(
                f"run_date {run_date!r} must be a calendar date YYYY-MM-DD.", "run_date"
            )
        run = self.config.payment_runs.get(day.isoformat())
        if run is None:
            return _not_found(f"No payment run exists for {day.isoformat()}.", "run_date")
        rows = []
        for item in sorted(
            self.config.settlement_items.values(), key=lambda row: row.settlement_reference
        ):
            payment = self._payment_by_reference(item.payment_reference)
            on_run = item.scheduled_run_date == run.run_date or (
                payment is not None and payment.txn_date == run.run_date
            )
            if not on_run:
                continue
            rows.append(
                {
                    "settlement_reference": item.settlement_reference,
                    "vendor_bill_number": item.vendor_bill_number,
                    "period": item.period,
                    "status": item.status,
                    "approval_id": item.approval_id,
                    "approved_amount": item_amount(self, item),
                    "currency": "USD",
                    "hold_reason_code": item.hold_reason_code,
                    "payment_reference": item.payment_reference,
                    "past_due": self._past_due(item),
                }
            )
        return {"run": self._run_row(run), "settlement_items": rows}

    # -- approval writes ---------------------------------------------------
    @tool
    def record_approval(
        self,
        approval_id: str,
        vendor_bill_number: str,
        period: str,
        reconciliation_version: str,
        approved_amount: float,
        currency: str,
        due_date: str,
        vendor_name: str,
        source_read_at: str,
        applied_credit_reference: Optional[str] = None,
        credit_journal_reference: Optional[str] = None,
        replaces_approval_id: Optional[str] = None,
    ) -> dict:
        """Records a standing ApprovalDesk approval, opening the item to schedule.

        Creates an `awaiting_schedule` queue item, or — when `replaces_approval_id` names
        the approval the key's unreleased item already carries — supersedes that approval
        and resets the item to `awaiting_schedule` with its schedule and hold cleared.

        Args:
            approval_id: ApprovalDesk approval ID, e.g. `APR-0007`; unique among recorded approvals.
            vendor_bill_number: Vendor bill number from the approval, e.g. `NW-4471`.
            period: Accounting period `YYYY-MM`, e.g. `2026-07`.
            reconciliation_version: The single reconciliation version the approval covers, e.g. `v3`.
            approved_amount: Amount payable in USD with at most 2 decimals, greater than zero.
            currency: Must be `USD`.
            due_date: Pacific due date `YYYY-MM-DD` (Net 30).
            vendor_name: Approved payee name, matched to bank details on file at schedule/release.
            source_read_at: ISO 8601 instant with offset when the approval was read; not in the future.
            applied_credit_reference: Credit note the approval cites, e.g. `CN-118`.
            credit_journal_reference: Ledger journal reference for the applied credit, e.g. `JE-2211`.
            replaces_approval_id: The approval the existing unreleased item currently carries.

        Returns:
            The item with `settlement_reference`, `status`, `sync_token` and nested `approval`.
            A refused request returns a `Fault` envelope and changes nothing.
        """
        for name, value in (
            ("approval_id", approval_id),
            ("vendor_bill_number", vendor_bill_number),
            ("reconciliation_version", reconciliation_version),
            ("vendor_name", vendor_name),
        ):
            if not _text_ok(value):
                return _validation_error(f"{name} must be a non-empty string.", name)
        if not _period_ok(period):
            return _validation_error("period must be a calendar month YYYY-MM, e.g. 2026-07.", "period")
        amount = _parse_amount(approved_amount)
        if amount is None or amount <= 0:
            return _validation_error(
                "approved_amount must be a positive number in USD with at most 2 decimals.",
                "approved_amount",
            )
        if currency != "USD":
            return _validation_error("currency must be USD in this office.", "currency")
        due = _parse_calendar_date(due_date)
        if due is None:
            return _validation_error("due_date must be a calendar date YYYY-MM-DD.", "due_date")
        read_at = _parse_instant(source_read_at)
        if read_at is None:
            return _validation_error(
                "source_read_at must be an ISO 8601 timestamp with an offset, e.g. "
                "2026-07-20T07:04:11-07:00.",
                "source_read_at",
            )
        if read_at.astimezone(timezone.utc) > self._utc_now():
            return _validation_error(
                f"source_read_at {source_read_at} is later than the current instant "
                f"{_utc_text(self._utc_now())}.",
                "source_read_at",
            )
        for name, value in (
            ("applied_credit_reference", applied_credit_reference),
            ("credit_journal_reference", credit_journal_reference),
            ("replaces_approval_id", replaces_approval_id),
        ):
            if value is not None and not isinstance(value, str):
                return _validation_error(f"{name} must be a string when supplied.", name)
        if approval_id in self.config.approved_payables:
            return _duplicate(f"Approval {approval_id} is already recorded.", "approval_id")

        existing = self._unreleased_items_for_key(vendor_bill_number, period)
        target = existing[0] if existing else None
        if target is not None and replaces_approval_id is None:
            return _duplicate(
                f"Vendor bill {vendor_bill_number} period {period} already has unreleased settlement "
                f"{target.settlement_reference} carrying approval {target.approval_id}; supply "
                f"replaces_approval_id {target.approval_id} to supersede it.",
                "vendor_bill_number",
            )
        if target is not None and replaces_approval_id != target.approval_id:
            return _validation_error(
                f"Settlement {target.settlement_reference} carries approval {target.approval_id}, "
                f"not {replaces_approval_id}; replaces_approval_id must name the carried approval.",
                "replaces_approval_id",
            )

        now_text = self._local_now_text()
        approval = ApprovedPayable(
            approval_id=approval_id,
            vendor_bill_number=vendor_bill_number,
            period=period,
            reconciliation_version=reconciliation_version,
            approved_amount=amount,
            currency="USD",
            due_date=due.isoformat(),
            vendor_name=vendor_name,
            applied_credit_reference=applied_credit_reference,
            credit_journal_reference=credit_journal_reference,
            source_read_at=source_read_at,
            standing="standing",
        )

        if target is not None:
            previous = self.config.approved_payables.get(target.approval_id)
            if previous is not None:
                previous.standing = "superseded"
                previous.standing_evidence_reference = approval_id
                previous.standing_note = f"Replaced by approval {approval_id} recorded in PayRun"
                previous.standing_recorded_at = now_text
            target.superseded_approval_id = target.approval_id
            target.approval_id = approval_id
            target.status = "awaiting_schedule"
            target.scheduled_run_date = None
            target.hold_reason_code = None
            target.hold_note = None
            target.held_at = None
            target.held_from_status = None
            _bump(target, now_text)
            self.config.approved_payables[approval_id] = approval
            self._append_event(
                "approval_recorded",
                settlement_reference=target.settlement_reference,
                vendor_bill_number=target.vendor_bill_number,
                period=target.period,
                changed_fields={
                    "approval_id": {"before": target.superseded_approval_id, "after": approval_id},
                    "status": {"before": "held", "after": "awaiting_schedule"},
                },
                note=(
                    f"Replacement approval {approval_id} for {reconciliation_version} superseded "
                    f"{target.superseded_approval_id}; reschedule required"
                ),
            )
            return self._approval_record_view(target, approval)

        reference = self._next_settlement_reference()
        item = SettlementItem(
            settlement_reference=reference,
            vendor_bill_number=vendor_bill_number,
            period=period,
            approval_id=approval_id,
            status="awaiting_schedule",
            sync_token="0",
            created_at=now_text,
            updated_at=now_text,
        )
        self.config.approved_payables[approval_id] = approval
        self.config.settlement_items[reference] = item
        self._append_event(
            "approval_recorded",
            settlement_reference=reference,
            vendor_bill_number=vendor_bill_number,
            period=period,
            changed_fields={"status": {"before": None, "after": "awaiting_schedule"}},
            note=f"Approval {approval_id} recorded from ApprovalDesk",
        )
        return self._approval_record_view(item, approval)

    @tool
    def record_approval_standing(
        self,
        approval_id: str,
        standing: Literal["reopened", "superseded", "withdrawn"],
        evidence_reference: str,
        note: Optional[str] = None,
    ) -> dict:
        """Records a changed ApprovalDesk standing and holds the items it carried.

        Recording `reopened`, `superseded` or `withdrawn` immediately moves every
        unreleased item carrying the approval to `held`, clearing its run date; released
        and cancelled items are untouched and stay readable. Repeating the same standing
        for the same approval is idempotent and reports `changed_count` 0.

        Args:
            approval_id: The approval whose standing changed, e.g. `APR-0007`.
            standing: New standing: `reopened`, `superseded` or `withdrawn`.
            evidence_reference: Reference to the ApprovalDesk notice, e.g. `AD-RN-0042`.
            note: Why the standing changed, e.g. `Credit CN-124 posted; reconciliation reopened`.

        Returns:
            `approval` with its new standing and evidence, `changed_count` and
            `affected_items` rows carrying each held item's hold code and sync token.
        """
        if standing not in ("reopened", "superseded", "withdrawn"):
            return _validation_error(
                "standing must be reopened, superseded or withdrawn; a new standing approval is "
                "recorded with record_approval.",
                "standing",
            )
        if not _text_ok(evidence_reference):
            return _validation_error(
                "evidence_reference must be a non-empty string.", "evidence_reference"
            )
        if note is not None and not isinstance(note, str):
            return _validation_error("note must be a string when supplied.", "note")
        approval = self.config.approved_payables.get(approval_id)
        if approval is None:
            return _not_found(
                f"No recorded approval matches approval_id {approval_id}.", "approval_id"
            )

        affected = [
            item
            for item in sorted(
                self.config.settlement_items.values(), key=lambda row: row.settlement_reference
            )
            if item.approval_id == approval_id and item.status in UNRELEASED_STATUSES
        ]
        if approval.standing == standing:
            return {
                "approval": self._approval_view(approval),
                "changed_count": 0,
                "affected_items": [
                    {
                        "settlement_reference": item.settlement_reference,
                        "vendor_bill_number": item.vendor_bill_number,
                        "period": item.period,
                        "status": item.status,
                        "hold_reason_code": item.hold_reason_code,
                        "scheduled_run_date": item.scheduled_run_date,
                        "sync_token": item.sync_token,
                    }
                    for item in affected
                ],
            }

        now_text = self._local_now_text()
        approval.standing = standing
        approval.standing_evidence_reference = evidence_reference
        approval.standing_note = note
        approval.standing_recorded_at = now_text
        reason = "reconciliation_reopened" if standing == "reopened" else "approval_superseded"
        hold_note = note or f"Approval {standing} per {evidence_reference}"
        changed = 0
        for item in affected:
            before_status = item.status
            before_run = item.scheduled_run_date
            if item.status != "held":
                item.held_from_status = (
                    before_status if before_status in ("awaiting_schedule", "scheduled") else "awaiting_schedule"
                )
            item.status = "held"
            item.hold_reason_code = reason
            item.hold_note = hold_note
            item.held_at = now_text
            item.scheduled_run_date = None
            _bump(item, now_text)
            changed += 1
            self._append_event(
                "standing_recorded",
                settlement_reference=item.settlement_reference,
                vendor_bill_number=item.vendor_bill_number,
                period=item.period,
                reason_code=reason,
                changed_fields={
                    "status": {"before": before_status, "after": "held"},
                    "scheduled_run_date": {"before": before_run, "after": None},
                },
                note=f"{hold_note} ({evidence_reference})",
            )
        self._append_event(
            "standing_recorded",
            vendor_bill_number=approval.vendor_bill_number,
            period=approval.period,
            reason_code=reason,
            changed_fields={"standing": {"before": "standing", "after": standing}},
            note=f"Approval {approval_id} standing {standing} recorded ({evidence_reference})",
        )
        return {
            "approval": self._approval_view(approval),
            "changed_count": changed,
            "affected_items": [
                {
                    "settlement_reference": item.settlement_reference,
                    "vendor_bill_number": item.vendor_bill_number,
                    "period": item.period,
                    "status": item.status,
                    "hold_reason_code": item.hold_reason_code,
                    "scheduled_run_date": item.scheduled_run_date,
                    "sync_token": item.sync_token,
                }
                for item in affected
            ],
        }

    # -- schedule writes ---------------------------------------------------
    @tool
    def schedule_settlement(self, settlement_reference: str, run_date: str) -> dict:
        """Places an awaiting-schedule item on a Monday or Thursday payment run.

        Requires the carried approval to be `standing` and an active vendor bank record
        on file; the full approved amount is queued. A closed run date is refused.

        Args:
            settlement_reference: Queue handle of the item, e.g. `STL-0003`.
            run_date: Pacific run date `YYYY-MM-DD`, a Monday or Thursday on or after today.

        Returns:
            The item with `status` `scheduled`, `scheduled_run_date`, computed `past_due`,
            `approved_amount`, new `sync_token` and the `run` block.
        """
        item = self.config.settlement_items.get(settlement_reference)
        if item is None:
            return _not_found(
                f"No settlement item matches settlement_reference {settlement_reference}.",
                "settlement_reference",
            )
        if item.status != "awaiting_schedule":
            return _validation_error(
                f"Settlement {settlement_reference} is {item.status}; only an awaiting_schedule item "
                "can be scheduled.",
                "settlement_reference",
            )
        fault, day = self._schedule_precheck(item, run_date)
        if fault is not None:
            return fault
        approval = self.config.approved_payables[item.approval_id]
        now_text = self._local_now_text()
        item.status = "scheduled"
        item.scheduled_run_date = day.isoformat()
        item.hold_reason_code = None
        item.hold_note = None
        item.held_at = None
        item.held_from_status = None
        _bump(item, now_text)
        run = self._ensure_run(day.isoformat())
        self._append_event(
            "scheduled",
            settlement_reference=item.settlement_reference,
            vendor_bill_number=item.vendor_bill_number,
            period=item.period,
            changed_fields={
                "status": {"before": "awaiting_schedule", "after": "scheduled"},
                "scheduled_run_date": {"before": None, "after": day.isoformat()},
            },
            note=(
                f"Scheduled {approval.approved_amount:.2f} USD from approval {approval.approval_id} "
                f"on run {day.isoformat()}"
            ),
        )
        return {
            "settlement_reference": item.settlement_reference,
            "vendor_bill_number": item.vendor_bill_number,
            "period": item.period,
            "status": item.status,
            "scheduled_run_date": item.scheduled_run_date,
            "past_due": self._past_due(item),
            "approved_amount": approval.approved_amount,
            "currency": approval.currency,
            "sync_token": item.sync_token,
            "run": {
                "run_date": run.run_date,
                "status": run.status,
                "cut_off_local": run.cut_off_local,
            },
        }

    @tool
    def reschedule_settlement(self, settlement_reference: str, run_date: str) -> dict:
        """Moves a scheduled, unreleased item to a different valid run date.

        Args:
            settlement_reference: Queue handle of the scheduled item, e.g. `STL-0003`.
            run_date: New Pacific run date `YYYY-MM-DD`, a Monday or Thursday on or after
                today and different from the current schedule.

        Returns:
            The item with `previous_run_date`, the new `scheduled_run_date`, recomputed
            `past_due`, new `sync_token` and the target `run` block.
        """
        item = self.config.settlement_items.get(settlement_reference)
        if item is None:
            return _not_found(
                f"No settlement item matches settlement_reference {settlement_reference}.",
                "settlement_reference",
            )
        if item.status != "scheduled":
            return _validation_error(
                f"Settlement {settlement_reference} is {item.status}; only a scheduled item can be "
                "rescheduled.",
                "settlement_reference",
            )
        previous = item.scheduled_run_date
        fault, day = self._schedule_precheck(item, run_date)
        if fault is not None:
            return fault
        if day.isoformat() == previous:
            return _validation_error(
                f"Settlement {settlement_reference} is already scheduled on {previous}.", "run_date"
            )
        now_text = self._local_now_text()
        item.scheduled_run_date = day.isoformat()
        _bump(item, now_text)
        run = self._ensure_run(day.isoformat())
        self._append_event(
            "rescheduled",
            settlement_reference=item.settlement_reference,
            vendor_bill_number=item.vendor_bill_number,
            period=item.period,
            changed_fields={"scheduled_run_date": {"before": previous, "after": day.isoformat()}},
            note=f"Rescheduled from {previous} to {day.isoformat()}",
        )
        approval = self.config.approved_payables.get(item.approval_id)
        return {
            "settlement_reference": item.settlement_reference,
            "vendor_bill_number": item.vendor_bill_number,
            "period": item.period,
            "status": item.status,
            "previous_run_date": previous,
            "scheduled_run_date": item.scheduled_run_date,
            "past_due": self._past_due(item),
            "sync_token": item.sync_token,
            "run": {
                "run_date": run.run_date,
                "status": run.status,
                "cut_off_local": run.cut_off_local,
            },
        }

    @tool
    def correct_settlement(
        self,
        settlement_reference: str,
        sync_token: str,
        vendor_bill_number: Optional[str] = None,
        period: Optional[str] = None,
        approved_amount: Optional[float] = None,
        due_date: Optional[str] = None,
        vendor_name: Optional[str] = None,
        applied_credit_reference: Optional[str] = None,
        credit_journal_reference: Optional[str] = None,
    ) -> dict:
        """Repairs mis-keyed or mis-transcribed approval fields on an unreleased item.

        Guarded by the item's current `sync_token`; a stale token is refused with code
        5010 and changes nothing. The approval ID, reconciliation version, currency and
        source read time are not correctable — record a new approval for those.

        Args:
            settlement_reference: Queue handle of the unreleased item, e.g. `STL-0003`.
            sync_token: The item's current token from a read, e.g. `2`.
            vendor_bill_number: Corrected vendor bill number; supply together with `period`.
            period: Corrected calendar-month period `YYYY-MM`; supply with `vendor_bill_number`.
            approved_amount: Corrected USD amount, 2 decimals, greater than zero.
            due_date: Corrected Pacific due date `YYYY-MM-DD`.
            vendor_name: Corrected payee name, re-matched to bank details at release.
            applied_credit_reference: Corrected credit note reference on the remittance.
            credit_journal_reference: Corrected ledger journal reference for the credit.

        Returns:
            The item with its new `sync_token`, `status`, recomputed `past_due`, the carried
            `approval` and `changed_fields` before/after values.
        """
        item = self.config.settlement_items.get(settlement_reference)
        if item is None:
            return _not_found(
                f"No settlement item matches settlement_reference {settlement_reference}.",
                "settlement_reference",
            )
        if item.status in ("released", "cancelled"):
            return _validation_error(
                f"Settlement {settlement_reference} is {item.status}; corrections are refused after "
                "release or cancellation — the ledger accountant voids a released payment.",
                "settlement_reference",
            )
        if not isinstance(sync_token, str):
            return _validation_error(
                "sync_token must be the item's current token as a string, e.g. \"2\".", "sync_token"
            )
        if sync_token != item.sync_token:
            return _stale(
                f"Stale Object Error : Settlement {settlement_reference} was changed by another "
                f"operation; re-read the item and retry with its current sync_token."
            )
        supplied = [
            vendor_bill_number is not None,
            period is not None,
            approved_amount is not None,
            due_date is not None,
            vendor_name is not None,
            applied_credit_reference is not None,
            credit_journal_reference is not None,
        ]
        if not any(supplied):
            return _validation_error(
                "Supply at least one field to correct.", "settlement_reference"
            )
        if (vendor_bill_number is None) != (period is None):
            return _validation_error(
                "vendor_bill_number and period must be corrected together.", "period"
            )
        approval = self.config.approved_payables.get(item.approval_id)
        if approval is None:
            return _validation_error(
                f"Approval {item.approval_id} is not recorded locally.", "approval_id"
            )

        new_bill = vendor_bill_number if vendor_bill_number is not None else item.vendor_bill_number
        new_period = period if period is not None else item.period
        if vendor_bill_number is not None:
            if not _text_ok(vendor_bill_number):
                return _validation_error(
                    "vendor_bill_number must be a non-empty string.", "vendor_bill_number"
                )
            if not _period_ok(period):
                return _validation_error(
                    "period must be a calendar month YYYY-MM, e.g. 2026-07.", "period"
                )
            for other in self.config.settlement_items.values():
                if other.settlement_reference == item.settlement_reference:
                    continue
                if other.status not in UNRELEASED_STATUSES:
                    continue
                if other.vendor_bill_number == new_bill and other.period == new_period:
                    return _duplicate(
                        f"Vendor bill {new_bill} period {new_period} already has unreleased settlement "
                        f"{other.settlement_reference}.",
                        "vendor_bill_number",
                    )
        new_amount = approval.approved_amount
        if approved_amount is not None:
            parsed_amount = _parse_amount(approved_amount)
            if parsed_amount is None or parsed_amount <= 0:
                return _validation_error(
                    "approved_amount must be a positive number in USD with at most 2 decimals.",
                    "approved_amount",
                )
            new_amount = parsed_amount
        new_due = approval.due_date
        if due_date is not None:
            parsed_due = _parse_calendar_date(due_date)
            if parsed_due is None:
                return _validation_error("due_date must be a calendar date YYYY-MM-DD.", "due_date")
            new_due = parsed_due.isoformat()
        if vendor_name is not None and not _text_ok(vendor_name):
            return _validation_error("vendor_name must be a non-empty string.", "vendor_name")
        for name, value in (
            ("applied_credit_reference", applied_credit_reference),
            ("credit_journal_reference", credit_journal_reference),
        ):
            if value is not None and not isinstance(value, str):
                return _validation_error(f"{name} must be a string when supplied.", name)

        changes: Dict[str, Dict[str, Optional[Union[str, float, int]]]] = {}
        if vendor_bill_number is not None and new_bill != item.vendor_bill_number:
            changes["vendor_bill_number"] = {"before": item.vendor_bill_number, "after": new_bill}
        if period is not None and new_period != item.period:
            changes["period"] = {"before": item.period, "after": new_period}
        if approved_amount is not None and new_amount != approval.approved_amount:
            changes["approved_amount"] = {"before": approval.approved_amount, "after": new_amount}
        if due_date is not None and new_due != approval.due_date:
            changes["due_date"] = {"before": approval.due_date, "after": new_due}
        if vendor_name is not None and vendor_name != approval.vendor_name:
            changes["vendor_name"] = {"before": approval.vendor_name, "after": vendor_name}
        if (
            applied_credit_reference is not None
            and applied_credit_reference != approval.applied_credit_reference
        ):
            changes["applied_credit_reference"] = {
                "before": approval.applied_credit_reference,
                "after": applied_credit_reference,
            }
        if (
            credit_journal_reference is not None
            and credit_journal_reference != approval.credit_journal_reference
        ):
            changes["credit_journal_reference"] = {
                "before": approval.credit_journal_reference,
                "after": credit_journal_reference,
            }
        if not changes:
            return _validation_error(
                "The supplied values match the item already; nothing to correct.",
                "settlement_reference",
            )

        item.vendor_bill_number = new_bill
        item.period = new_period
        approval.vendor_bill_number = new_bill
        approval.period = new_period
        approval.approved_amount = new_amount
        approval.due_date = new_due
        if vendor_name is not None:
            approval.vendor_name = vendor_name
        if applied_credit_reference is not None:
            approval.applied_credit_reference = applied_credit_reference
        if credit_journal_reference is not None:
            approval.credit_journal_reference = credit_journal_reference
        _bump(item, self._local_now_text())
        self._append_event(
            "corrected",
            settlement_reference=item.settlement_reference,
            vendor_bill_number=item.vendor_bill_number,
            period=item.period,
            changed_fields=changes,
            note="Corrected before release: " + ", ".join(sorted(changes)),
        )
        return {
            "settlement_reference": item.settlement_reference,
            "vendor_bill_number": item.vendor_bill_number,
            "period": item.period,
            "status": item.status,
            "scheduled_run_date": item.scheduled_run_date,
            "past_due": self._past_due(item),
            "sync_token": item.sync_token,
            "approval": {
                "approval_id": approval.approval_id,
                "reconciliation_version": approval.reconciliation_version,
                "approved_amount": approval.approved_amount,
                "currency": approval.currency,
                "due_date": approval.due_date,
                "vendor_name": approval.vendor_name,
                "applied_credit_reference": approval.applied_credit_reference,
                "credit_journal_reference": approval.credit_journal_reference,
                "standing": approval.standing,
            },
            "changed_fields": changes,
        }

    @tool
    def list_payee_bank_details(
        self,
        vendor_name: Optional[str] = None,
        status: Optional[Literal["active", "on_hold"]] = None,
        startposition: int = 1,
        maxresults: int = 25,
    ) -> dict:
        """Lists the vendor remit-to records on file, ordered by vendor name.

        Args:
            vendor_name: Case-insensitive substring of the payee name, e.g. `northwind`.
            status: `active` or `on_hold`; omit to list both.
            startposition: 1-based index of the first row; defaults to 1.
            maxresults: Maximum rows to return, 1 to 100; defaults to 25.

        Returns:
            `payee_bank_details` rows with the payment method, masked account digits,
            remittance email, status and `verified_at`, plus the paging counters.
        """
        if status is not None and status not in ("active", "on_hold"):
            return _validation_error("status must be active or on_hold.", "status")
        if not isinstance(startposition, int) or isinstance(startposition, bool) or startposition < 1:
            return _validation_error("startposition must be an integer of 1 or more.", "startposition")
        if not isinstance(maxresults, int) or isinstance(maxresults, bool) or not 1 <= maxresults <= 100:
            return _validation_error("maxresults must be an integer from 1 to 100.", "maxresults")
        payees = sorted(
            self.config.payee_bank_details.values(),
            key=lambda payee: (payee.vendor_name.lower(), payee.payee_reference),
        )
        rows = []
        for payee in payees:
            if status is not None and payee.status != status:
                continue
            if vendor_name is not None and vendor_name.strip().lower() not in payee.vendor_name.lower():
                continue
            rows.append(self._payee_view(payee))
        total = len(rows)
        window = rows[startposition - 1: startposition - 1 + maxresults]
        return {
            "payee_bank_details": window,
            "startPosition": startposition,
            "maxResults": maxresults,
            "totalCount": total,
        }

    @tool
    def list_payment_events(
        self,
        vendor_bill_number: Optional[str] = None,
        period: Optional[str] = None,
        settlement_reference: Optional[str] = None,
        payment_reference: Optional[str] = None,
        startposition: int = 1,
        maxresults: int = 25,
    ) -> dict:
        """Reads the append-only audit trail, ordered by occurrence time ascending.

        At least one of the four filters is required; filters combine with AND.

        Args:
            vendor_bill_number: Vendor bill number whose trail to read, e.g. `NW-4471`.
            period: Calendar-month period `YYYY-MM` to narrow the trail.
            settlement_reference: Queue handle whose trail to read, e.g. `STL-0007`.
            payment_reference: Issued payment DocNumber whose trail to read, e.g. `1042`.
            startposition: 1-based index of the first row; defaults to 1.
            maxresults: Maximum rows to return, 1 to 100; defaults to 25.

        Returns:
            `payment_events` rows with event type, UTC and Pacific timestamps, reason code,
            before/after `changed_fields` and note, plus the paging counters.
        """
        if (
            vendor_bill_number is None
            and period is None
            and settlement_reference is None
            and payment_reference is None
        ):
            return _validation_error(
                "Supply at least one of vendor_bill_number, period, settlement_reference or "
                "payment_reference.",
                "vendor_bill_number",
            )
        if period is not None and not _period_ok(period):
            return _validation_error("period must be a calendar month YYYY-MM.", "period")
        if not isinstance(startposition, int) or isinstance(startposition, bool) or startposition < 1:
            return _validation_error("startposition must be an integer of 1 or more.", "startposition")
        if not isinstance(maxresults, int) or isinstance(maxresults, bool) or not 1 <= maxresults <= 100:
            return _validation_error("maxresults must be an integer from 1 to 100.", "maxresults")
        rows = []
        for event in self.config.payment_events.values():
            if vendor_bill_number is not None and event.vendor_bill_number != vendor_bill_number:
                continue
            if period is not None and event.period != period:
                continue
            if settlement_reference is not None and event.settlement_reference != settlement_reference:
                continue
            if payment_reference is not None and event.payment_reference != payment_reference:
                continue
            rows.append(event)
        rows.sort(key=lambda event: (event.occurred_at, event.event_id))
        total = len(rows)
        window = rows[startposition - 1: startposition - 1 + maxresults]
        return {
            "payment_events": [
                {
                    "event_id": event.event_id,
                    "event_type": event.event_type,
                    "settlement_reference": event.settlement_reference,
                    "payment_reference": event.payment_reference,
                    "vendor_bill_number": event.vendor_bill_number,
                    "period": event.period,
                    "occurred_at": event.occurred_at,
                    "occurred_at_local": event.occurred_at_local,
                    "actor": event.actor,
                    "reason_code": event.reason_code,
                    "changed_fields": event.changed_fields,
                    "note": event.note,
                }
                for event in window
            ],
            "startPosition": startposition,
            "maxResults": maxresults,
            "totalCount": total,
        }

    # -- hold / cancel writes ----------------------------------------------
    @tool
    def hold_settlement(
        self,
        settlement_reference: str,
        reason_code: Literal[
            "bank_details_missing",
            "vendor_payment_hold",
            "amount_discrepancy",
            "duplicate_suspected",
        ],
        note: Optional[str] = None,
    ) -> dict:
        """Places a local operator hold on an unreleased settlement item.

        The approval-derived codes `approval_superseded` and `reconciliation_reopened`
        are recorded only by record_approval_standing and are refused here.

        Args:
            settlement_reference: Queue handle of the item, e.g. `STL-0003`.
            reason_code: One of `bank_details_missing`, `vendor_payment_hold`,
                `amount_discrepancy`, `duplicate_suspected`.
            note: What evidence is being resolved.

        Returns:
            The item with `status` `held`, `hold_reason_code`, `hold_note`, `held_at`,
            cleared `scheduled_run_date` and the new `sync_token`.
        """
        if reason_code not in LOCAL_HOLD_REASON_CODES:
            if reason_code in ("approval_superseded", "reconciliation_reopened"):
                return _validation_error(
                    f"reason_code {reason_code} is recorded through record_approval_standing, not "
                    "hold_settlement.",
                    "reason_code",
                )
            return _validation_error(
                "reason_code must be one of " + ", ".join(LOCAL_HOLD_REASON_CODES) + ".",
                "reason_code",
            )
        if note is not None and not isinstance(note, str):
            return _validation_error("note must be a string when supplied.", "note")
        item = self.config.settlement_items.get(settlement_reference)
        if item is None:
            return _not_found(
                f"No settlement item matches settlement_reference {settlement_reference}.",
                "settlement_reference",
            )
        if item.status not in ("awaiting_schedule", "scheduled"):
            return _validation_error(
                f"Settlement {settlement_reference} is {item.status}; only an awaiting_schedule or "
                "scheduled item can be held.",
                "settlement_reference",
            )
        now_text = self._local_now_text()
        before_status = item.status
        before_run = item.scheduled_run_date
        item.held_from_status = before_status
        item.status = "held"
        item.hold_reason_code = reason_code
        item.hold_note = note
        item.held_at = now_text
        item.scheduled_run_date = None
        _bump(item, now_text)
        self._append_event(
            "held",
            settlement_reference=item.settlement_reference,
            vendor_bill_number=item.vendor_bill_number,
            period=item.period,
            reason_code=reason_code,
            changed_fields={
                "status": {"before": before_status, "after": "held"},
                "scheduled_run_date": {"before": before_run, "after": None},
            },
            note=note,
        )
        return {
            "settlement_reference": item.settlement_reference,
            "vendor_bill_number": item.vendor_bill_number,
            "period": item.period,
            "status": item.status,
            "hold_reason_code": item.hold_reason_code,
            "hold_note": item.hold_note,
            "held_at": item.held_at,
            "scheduled_run_date": item.scheduled_run_date,
            "sync_token": item.sync_token,
        }

    @tool
    def release_settlement_hold(self, settlement_reference: str, note: Optional[str] = None) -> dict:
        """Clears a local operator hold, returning the item to awaiting-schedule.

        A hold recorded by record_approval_standing is refused here: its clearance is a new
        standing approval recorded through record_approval. The carried approval must be
        `standing` before the hold can be cleared.

        Args:
            settlement_reference: Queue handle of the held item, e.g. `STL-0003`.
            note: How the hold was resolved.

        Returns:
            The item with `status` `awaiting_schedule`, the cleared
            `released_hold_reason_code`, `scheduled_run_date` null, the new `sync_token`
            and the carried approval's `approval_id` and standing.
        """
        if note is not None and not isinstance(note, str):
            return _validation_error("note must be a string when supplied.", "note")
        item = self.config.settlement_items.get(settlement_reference)
        if item is None:
            return _not_found(
                f"No settlement item matches settlement_reference {settlement_reference}.",
                "settlement_reference",
            )
        if item.status != "held":
            return _validation_error(
                f"Settlement {settlement_reference} is {item.status}; only a held item can have its "
                "hold released.",
                "settlement_reference",
            )
        if item.hold_reason_code not in LOCAL_HOLD_REASON_CODES:
            return _validation_error(
                f"Hold reason {item.hold_reason_code} is cleared by recording a standing approval for "
                f"{item.vendor_bill_number} period {item.period}, not by releasing the hold.",
                "settlement_reference",
            )
        approval = self.config.approved_payables.get(item.approval_id)
        if approval is None or approval.standing != "standing":
            standing = approval.standing if approval is not None else "not recorded"
            return _validation_error(
                f"Approval {item.approval_id} standing is {standing}; the hold cannot be cleared until "
                "a standing approval is recorded.",
                "approval_id",
            )
        now_text = self._local_now_text()
        cleared = item.hold_reason_code
        previous_note = item.hold_note
        item.hold_reason_code = None
        item.hold_note = None
        item.held_at = None
        item.held_from_status = None
        item.status = "awaiting_schedule"
        item.scheduled_run_date = None
        _bump(item, now_text)
        self._append_event(
            "hold_released",
            settlement_reference=item.settlement_reference,
            vendor_bill_number=item.vendor_bill_number,
            period=item.period,
            reason_code=cleared,
            changed_fields={"status": {"before": "held", "after": "awaiting_schedule"}},
            note=note or previous_note or f"Hold {cleared} released",
        )
        return {
            "settlement_reference": item.settlement_reference,
            "vendor_bill_number": item.vendor_bill_number,
            "period": item.period,
            "status": item.status,
            "released_hold_reason_code": cleared,
            "scheduled_run_date": item.scheduled_run_date,
            "sync_token": item.sync_token,
            "approval": {"approval_id": approval.approval_id, "standing": approval.standing},
        }

    @tool
    def cancel_settlement(
        self,
        settlement_reference: str,
        reason_code: Literal[
            "scheduled_in_error",
            "wrong_vendor_bill_number",
            "wrong_period",
            "approval_withdrawn",
            "duplicate_settlement",
        ],
        note: Optional[str] = None,
    ) -> dict:
        """Cancels an unreleased item, freeing its key for a later approval.

        A released payment cannot be cancelled here — the ledger accountant voids its own
        allocation in LedgerBooks.

        Args:
            settlement_reference: Queue handle of the unreleased item, e.g. `STL-0003`.
            reason_code: One of `scheduled_in_error`, `wrong_vendor_bill_number`,
                `wrong_period`, `approval_withdrawn`, `duplicate_settlement`.
            note: Free-text explanation stored on the event trail.

        Returns:
            The item with `status` `cancelled`, `cancelled_at`, `cancel_reason_code`,
            `scheduled_run_date` null, `payment_reference` null and the new `sync_token`.
        """
        if reason_code not in CANCEL_REASON_CODES:
            return _validation_error(
                "reason_code must be one of " + ", ".join(CANCEL_REASON_CODES) + ".",
                "reason_code",
            )
        if note is not None and not isinstance(note, str):
            return _validation_error("note must be a string when supplied.", "note")
        item = self.config.settlement_items.get(settlement_reference)
        if item is None:
            return _not_found(
                f"No settlement item matches settlement_reference {settlement_reference}.",
                "settlement_reference",
            )
        if item.status == "released":
            return _validation_error(
                f"Settlement {settlement_reference} is released (payment {item.payment_reference}); a "
                "released payment is reversed by the ledger accountant, not cancelled here.",
                "settlement_reference",
            )
        if item.status == "cancelled":
            return _validation_error(
                f"Settlement {settlement_reference} is already cancelled "
                f"({item.cancel_reason_code}).",
                "settlement_reference",
            )
        now_text = self._local_now_text()
        before_status = item.status
        before_run = item.scheduled_run_date
        item.status = "cancelled"
        item.cancelled_at = now_text
        item.cancel_reason_code = reason_code
        item.scheduled_run_date = None
        item.hold_reason_code = None
        item.hold_note = None
        item.held_at = None
        item.held_from_status = None
        _bump(item, now_text)
        self._append_event(
            "cancelled",
            settlement_reference=item.settlement_reference,
            vendor_bill_number=item.vendor_bill_number,
            period=item.period,
            reason_code=reason_code,
            changed_fields={
                "status": {"before": before_status, "after": "cancelled"},
                "scheduled_run_date": {"before": before_run, "after": None},
            },
            note=note,
        )
        return {
            "settlement_reference": item.settlement_reference,
            "vendor_bill_number": item.vendor_bill_number,
            "period": item.period,
            "status": item.status,
            "cancelled_at": item.cancelled_at,
            "cancel_reason_code": item.cancel_reason_code,
            "scheduled_run_date": item.scheduled_run_date,
            "payment_reference": item.payment_reference,
            "sync_token": item.sync_token,
        }

    # -- payee and release writes ------------------------------------------
    @tool
    def save_payee_bank_detail(
        self,
        vendor_name: str,
        payment_method: Optional[Literal["ACH", "Check", "Wire"]] = None,
        bank_name: Optional[str] = None,
        account_last4: Optional[str] = None,
        routing_last4: Optional[str] = None,
        remittance_email: Optional[str] = None,
        supplier_account_number: Optional[str] = None,
        status: Literal["active", "on_hold"] = "active",
    ) -> dict:
        """Creates or amends the vendor remit-to record used by schedule and release.

        Keyed by `vendor_name`, trimmed and case-insensitive. A new record needs
        `payment_method`, `bank_name` and `account_last4`; an existing record amends only
        the supplied fields and keeps its payee reference. Saving `on_hold` blocks
        scheduling and release for that payee.

        Args:
            vendor_name: Payee name as it appears on the approval, e.g. `Northwind Supplies`.
            payment_method: `ACH`, `Check` or `Wire`; required when creating.
            bank_name: Bank holding the payee account; required when creating.
            account_last4: Exactly four digits of the payee account; required when creating.
            routing_last4: Exactly four digits of the payee routing number.
            remittance_email: Address the remittance note is sent to.
            supplier_account_number: Supplier account number the vendor quoted.
            status: `active` or `on_hold`; defaults to `active` on creation.

        Returns:
            The saved record with `payee_reference`, the masked bank fields, `status` and
            refreshed `verified_at`.
        """
        if not _text_ok(vendor_name):
            return _validation_error("vendor_name must be a non-empty string.", "vendor_name")
        existing = self._find_payee(vendor_name)
        if payment_method is not None and payment_method not in ("ACH", "Check", "Wire"):
            return _validation_error(
                "payment_method must be ACH, Check or Wire.", "payment_method"
            )
        if status not in ("active", "on_hold"):
            return _validation_error("status must be active or on_hold.", "status")
        for name, value in (
            ("account_last4", account_last4),
            ("routing_last4", routing_last4),
        ):
            if value is not None and not (isinstance(value, str) and len(value) == 4 and value.isdigit()):
                return _validation_error(f"{name} must be exactly four digits.", name)
        for name, value in (
            ("bank_name", bank_name),
            ("remittance_email", remittance_email),
            ("supplier_account_number", supplier_account_number),
        ):
            if value is not None and not isinstance(value, str):
                return _validation_error(f"{name} must be a string when supplied.", name)

        now_text = self._local_now_text()
        if existing is None:
            if payment_method is None:
                return _validation_error(
                    "payment_method is required when creating a new payee record.", "payment_method"
                )
            if not _text_ok(bank_name):
                return _validation_error(
                    "bank_name is required when creating a new payee record.", "bank_name"
                )
            if account_last4 is None:
                return _validation_error(
                    "account_last4 is required when creating a new payee record.", "account_last4"
                )
            reference = self._next_payee_reference()
            payee = PayeeBankDetail(
                payee_reference=reference,
                vendor_name=vendor_name,
                supplier_account_number=supplier_account_number,
                payment_method=payment_method,
                bank_name=bank_name,
                account_last4=account_last4,
                routing_last4=routing_last4,
                remittance_email=remittance_email,
                status=status,
                verified_at=now_text,
            )
            self.config.payee_bank_details[reference] = payee
            return self._payee_view(payee)

        if payment_method is not None:
            existing.payment_method = payment_method
        if bank_name is not None:
            if not _text_ok(bank_name):
                return _validation_error("bank_name must be a non-empty string.", "bank_name")
            existing.bank_name = bank_name
        if account_last4 is not None:
            existing.account_last4 = account_last4
        if routing_last4 is not None:
            existing.routing_last4 = routing_last4
        if remittance_email is not None:
            existing.remittance_email = remittance_email
        if supplier_account_number is not None:
            existing.supplier_account_number = supplier_account_number
        existing.status = status
        existing.verified_at = now_text
        return self._payee_view(existing)

    @tool
    def release_settlement(self, settlement_reference: str, bank_account_reference: str) -> dict:
        """Issues the settlement for one scheduled item, producing its payment and remittance.

        Re-verifies the recorded approval standing, the approved amount and currency, the
        run date against today and the 15:00 PDT cut-off, and the payee bank details on
        file. A second release for the same approval is refused with code 6240.

        Args:
            settlement_reference: Queue handle of the scheduled item, e.g. `STL-0003`.
            bank_account_reference: Office disbursement account `1010` (Operating Checking
                ••4417) or `1020` (AP Disbursement ••8890).

        Returns:
            The released item with `payment_reference`, `sync_token` and the BillPayment-shaped
            `payment` carrying `DocNumber`, `TxnDate`, `TotalAmt`, the linked bill line and the
            `PrivateNote` remittance wording.
        """
        account = self._bank_account(bank_account_reference)
        if account is None:
            return _validation_error(
                "bank_account_reference must be 1010 or 1020 from get_reference_data.",
                "bank_account_reference",
            )
        item = self.config.settlement_items.get(settlement_reference)
        if item is None:
            return _not_found(
                f"No settlement item matches settlement_reference {settlement_reference}.",
                "settlement_reference",
            )
        fault, _reason = self._release_precheck(item, account)
        if fault is not None:
            return fault
        approval = self.config.approved_payables[item.approval_id]
        payee = self._find_payee(approval.vendor_name)
        payment = self._issue_payment(item, approval, payee, account)
        now_text = self._local_now_text()
        item.status = "released"
        item.payment_reference = payment.payment_reference
        item.hold_reason_code = None
        item.hold_note = None
        item.held_at = None
        item.held_from_status = None
        _bump(item, now_text)
        self._append_event(
            "released",
            settlement_reference=item.settlement_reference,
            payment_reference=payment.payment_reference,
            vendor_bill_number=item.vendor_bill_number,
            period=item.period,
            changed_fields={"status": {"before": "scheduled", "after": "released"}},
            note=(
                f"Payment {payment.payment_reference} issued on run {payment.txn_date} from account "
                f"{account['reference']}; {payment.remittance_note}"
            ),
        )
        return {
            "settlement_reference": item.settlement_reference,
            "status": item.status,
            "payment_reference": payment.payment_reference,
            "sync_token": item.sync_token,
            "payment": self._payment_view(payment),
        }

    @tool
    def release_payment_run(self, run_date: str, bank_account_reference: str) -> dict:
        """Releases every eligible item scheduled on one run date as a single batch.

        Each item is attempted independently; a failed item is moved to `held` with its
        reason (`bank_details_missing`, `approval_superseded`, `duplicate_suspected` or
        `amount_discrepancy`) and reported with its fault rather than skipped. The run is
        closed afterwards even when some items fail.

        Args:
            run_date: Pacific run date `YYYY-MM-DD` to release, e.g. `2026-07-23`.
            bank_account_reference: Office disbursement account `1010` or `1020`, used for
                every payment in the run.

        Returns:
            `run` with status, `released_at` and released/held counts and USD totals, plus
            `BatchItemResponse` entries carrying each `bId`, status, `BillPayment` summary or
            `Fault` with the applied hold code.
        """
        account = self._bank_account(bank_account_reference)
        if account is None:
            return _validation_error(
                "bank_account_reference must be 1010 or 1020 from get_reference_data.",
                "bank_account_reference",
            )
        day = _parse_calendar_date(run_date)
        if day is None:
            return _validation_error(
                f"run_date {run_date!r} must be a calendar date YYYY-MM-DD.", "run_date"
            )
        run = self.config.payment_runs.get(day.isoformat())
        if run is None:
            return _not_found(f"No payment run exists for {day.isoformat()}.", "run_date")
        if run.status == "closed":
            return _validation_error(
                f"Run {day.isoformat()} is already closed.", "run_date"
            )
        if not _is_run_day(day):
            return _validation_error(
                f"run_date {day.isoformat()} is a {day.strftime('%A')}; payment runs occur only on "
                "Monday and Thursday.",
                "run_date",
            )
        today = self._local_today()
        local = self._local_now()
        if day < today:
            return _validation_error(
                f"Run {day.isoformat()} is earlier than today ({today.isoformat()}) and cannot be "
                "released.",
                "run_date",
            )
        if day == today and (local.hour * 60 + local.minute) >= CUT_OFF_MINUTES:
            return _validation_error(
                f"Run {day.isoformat()} is past the {CUT_OFF_LOCAL} PDT cut-off and cannot be released.",
                "run_date",
            )

        scheduled = sorted(
            (
                item
                for item in self.config.settlement_items.values()
                if item.status == "scheduled" and item.scheduled_run_date == day.isoformat()
            ),
            key=lambda item: item.settlement_reference,
        )
        results = []
        released_count = 0
        held_count = 0
        released_total = Decimal("0")
        now_text = self._local_now_text()
        for item in scheduled:
            fault, reason = self._release_precheck(item, account)
            if fault is None:
                approval = self.config.approved_payables[item.approval_id]
                payee = self._find_payee(approval.vendor_name)
                payment = self._issue_payment(item, approval, payee, account)
                item.status = "released"
                item.payment_reference = payment.payment_reference
                item.hold_reason_code = None
                item.hold_note = None
                item.held_at = None
                item.held_from_status = None
                _bump(item, now_text)
                released_count += 1
                released_total += Decimal(str(payment.total_amount))
                self._append_event(
                    "released",
                    settlement_reference=item.settlement_reference,
                    payment_reference=payment.payment_reference,
                    vendor_bill_number=item.vendor_bill_number,
                    period=item.period,
                    changed_fields={"status": {"before": "scheduled", "after": "released"}},
                    note=(
                        f"Payment {payment.payment_reference} issued by run {day.isoformat()} from "
                        f"account {account['reference']}; {payment.remittance_note}"
                    ),
                )
                results.append(
                    {
                        "bId": item.settlement_reference,
                        "settlement_reference": item.settlement_reference,
                        "vendor_bill_number": item.vendor_bill_number,
                        "period": item.period,
                        "status": "released",
                        "BillPayment": {
                            "Id": payment.payment_id,
                            "DocNumber": payment.payment_reference,
                            "SyncToken": payment.sync_token,
                            "TxnDate": payment.txn_date,
                            "TotalAmt": payment.total_amount,
                            "CurrencyRef": {"value": payment.currency},
                        },
                    }
                )
                continue

            hold_code = reason or "amount_discrepancy"
            item.status = "held"
            item.hold_reason_code = hold_code
            item.hold_note = fault["Fault"]["Error"][0]["Detail"]
            item.held_at = now_text
            item.held_from_status = "scheduled"
            _bump(item, now_text)
            held_count += 1
            self._append_event(
                "held",
                settlement_reference=item.settlement_reference,
                vendor_bill_number=item.vendor_bill_number,
                period=item.period,
                reason_code=hold_code,
                changed_fields={"status": {"before": "scheduled", "after": "held"}},
                note=f"Run {day.isoformat()} release failed: {item.hold_note}",
            )
            results.append(
                {
                    "bId": item.settlement_reference,
                    "settlement_reference": item.settlement_reference,
                    "vendor_bill_number": item.vendor_bill_number,
                    "period": item.period,
                    "status": "held",
                    "hold_reason_code": hold_code,
                    "Fault": fault["Fault"],
                }
            )

        run.status = "closed"
        run.released_at = now_text
        self._append_event(
            "run_released",
            changed_fields={},
            note=(
                f"Run {day.isoformat()} released from account {account['reference']}: "
                f"{released_count} paid, {held_count} held"
            ),
        )
        return {
            "run": {
                "run_date": run.run_date,
                "status": run.status,
                "released_at": run.released_at,
                "released_count": released_count,
                "held_count": held_count,
                "released_total_amount": float(released_total.quantize(Decimal("0.01"))),
            },
            "BatchItemResponse": results,
        }


DATABASE_SCHEMA = [
    ApprovedPayable,
    SettlementItem,
    SettledPayment,
    PaymentRun,
    PayeeBankDetail,
    PaymentEvent,
    PayRunState,
]

TOOL_CLASS = PayRun
