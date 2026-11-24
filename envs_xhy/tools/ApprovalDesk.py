"""ApprovalDesk — accounts-supervisor sign-off desk for the July 2026 close.

The desk records the bookkeeper's named reconciliation versions, dispositions their
delivery / credit / ledger exceptions, approves an amount payable per version in USD,
and reopens or closes a case when new evidence arrives.  Payment clerks read the
standing approval by id.
"""

import math
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------- #
# Closed vocabularies
# --------------------------------------------------------------------------- #

CASE_STATUSES = ["open", "returned", "approved", "reopened", "closed"]
APPROVAL_STATUSES = ["active", "superseded"]
RETURN_REASON_CODES = [
    "missing_receipt",
    "unexplained_exception",
    "total_mismatch",
    "wrong_version",
    "wrong_vendor_bill_number",
    "currency_not_usd",
    "other",
]
REOPEN_REASON_CODES = [
    "new_credit_note",
    "partial_delivery_notice",
    "receipt_correction",
    "ledger_correction",
    "approval_error",
    "bill_voided_in_ledger",
]
CLOSE_REASON_CODES = [
    "bill_voided_in_ledger",
    "duplicate_submission",
    "no_liability",
    "superseded_by_new_bill",
]
EXCEPTION_CODES = [
    "short_delivery",
    "price_variance",
    "credit_unapplied",
    "quantity_mismatch",
    "missing_receipt",
    "ledger_mismatch",
    "duplicate_charge",
]
SUBMITTABLE_EXCEPTION_CODES = [code for code in EXCEPTION_CODES if code != "ledger_mismatch"]
DISPOSITIONS = ["unexplained", "explained", "accepted_variance"]
WITHHOLD_REASON_CODES = ["disputed_line_withheld", "credit_pending", "receipt_pending"]

_PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_RECEIPT_RE = re.compile(r"[A-Z]{2,}-[A-Za-z0-9\-]+")

try:  # Pacific wall-clock rendering; PDT (UTC-7) across the July 2026 close.
    _LA_TZ = ZoneInfo("America/Los_Angeles")
except Exception:  # pragma: no cover - hosts without tzdata
    _LA_TZ = timezone(timedelta(hours=-7), "PDT")


# --------------------------------------------------------------------------- #
# Small pure helpers
# --------------------------------------------------------------------------- #

def _cents(value) -> int:
    """Money to integer cents, HALF_UP at the cent."""
    quantized = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return int((quantized * 100).to_integral_value())


def _money(cents: int) -> float:
    return float(Decimal(cents).scaleb(-2))


def _as_number(value) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number):
        return None
    return number


def _parse_instant(value) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def _parse_date(value) -> Optional[date]:
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _instant_key(value) -> datetime:
    moment = _parse_instant(value)
    if moment is None:
        return datetime(1970, 1, 1, tzinfo=timezone.utc)
    return moment


def _err(code: str, message: str, field: Optional[str] = None):
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"error": error}


def _local(iso: str) -> str:
    moment = _parse_instant(iso)
    if moment is None:
        return iso
    return moment.astimezone(_LA_TZ).isoformat()


def _local_date(iso: str) -> Optional[date]:
    moment = _parse_instant(iso)
    if moment is None:
        return None
    return moment.astimezone(_LA_TZ).date()


def _case_key(vendor_bill_number: str, period: str) -> str:
    return f"{vendor_bill_number}|{period}"


def _submission_key(vendor_bill_number: str, period: str, version: str) -> str:
    return f"{vendor_bill_number}|{period}|{version}"


def _event_order_key(event) -> tuple:
    suffix = event.event_id.rsplit("-", 1)[-1]
    numeric = int(suffix) if suffix.isdigit() else 0
    return (numeric, event.event_id)


def _paginate(items: List, page: int, page_size: int):
    total = len(items)
    total_pages = (total + page_size - 1) // page_size
    start = (page - 1) * page_size
    return items[start:start + page_size], {
        "page": page,
        "page_size": page_size,
        "total_items": total,
        "total_pages": total_pages,
    }


# --------------------------------------------------------------------------- #
# Records
# --------------------------------------------------------------------------- #

class FieldChange(BaseModel):
    before: Optional[str] = None
    after: Optional[str] = None


class ExceptionSummaryItem(BaseModel):
    exception_code: str
    disposition: str


class ReconciliationSubmission(BaseModel):
    vendor_bill_number: str = Field(description="Shared business key, e.g. NW-4471.")
    period: str = Field(pattern=r"^\d{4}-\d{2}$", description="Accounting period YYYY-MM.")
    reconciliation_version: str = Field(description="Bookkeeper's version label, unique per bill and period.")
    version_sequence: int = Field(ge=1, description="Desk-allocated ordinal within the case.")
    review_status: Literal["pending_review", "returned", "approved", "superseded", "closed"] = "pending_review"
    submitted_at: str
    submitted_at_local: str
    submitted_by: str
    vendor_name: str
    currency: Literal["USD"] = "USD"
    original_bill_total: float = Field(ge=0)
    reconciled_total: float = Field(ge=0)
    ledger_post_credit_balance: float = Field(ge=0)
    applied_credit_reference: Optional[str] = None
    credit_journal_reference: Optional[str] = None
    due_date: str
    returned_at: Optional[str] = None
    return_reason_code: Optional[str] = None
    return_note: Optional[str] = None
    exception_ids: List[str] = Field(default_factory=list)


class ExceptionRow(BaseModel):
    exception_id: str
    vendor_bill_number: str
    period: str = Field(pattern=r"^\d{4}-\d{2}$")
    reconciliation_version: str
    row_number: str
    bill_line_number: Optional[int] = None
    exception_code: Literal[
        "short_delivery",
        "price_variance",
        "credit_unapplied",
        "quantity_mismatch",
        "missing_receipt",
        "ledger_mismatch",
        "duplicate_charge",
    ]
    description: str
    ordered_quantity: Optional[float] = None
    received_quantity: Optional[float] = None
    variance_amount: float = 0.0
    receipt_reference: Optional[str] = None
    bookkeeper_explanation: str = ""
    disposition: Literal["unexplained", "explained", "accepted_variance"] = "unexplained"
    dispositioned_by: Optional[str] = None
    dispositioned_at: Optional[str] = None
    supervisor_note: Optional[str] = None


class ApprovalCase(BaseModel):
    vendor_bill_number: str
    period: str = Field(pattern=r"^\d{4}-\d{2}$")
    vendor_name: str
    status: Literal["open", "returned", "approved", "reopened", "closed"] = "open"
    current_version: str
    current_version_sequence: int = Field(ge=1)
    active_approval_id: Optional[str] = None
    latest_approval_id: Optional[str] = None
    first_submitted_at: str
    last_reopened_at: Optional[str] = None
    status_changed_at: str
    closed_reason_code: Optional[
        Literal["bill_voided_in_ledger", "duplicate_submission", "no_liability", "superseded_by_new_bill"]
    ] = None
    close_note: Optional[str] = None


class ApprovalDecision(BaseModel):
    approval_id: str
    vendor_bill_number: str
    period: str
    reconciliation_version: str
    approved_amount: float
    original_bill_total: float
    amount_withheld: float = 0.0
    withhold_reason_code: Optional[
        Literal["disputed_line_withheld", "credit_pending", "receipt_pending"]
    ] = None
    currency: Literal["USD"] = "USD"
    due_date: str
    status: Literal["active", "superseded"] = "active"
    approved_at: str
    approved_at_local: str
    approved_by: str
    exception_summary: List[ExceptionSummaryItem] = Field(default_factory=list)
    superseded_at: Optional[str] = None
    superseded_by: Optional[str] = None
    supersede_reason_code: Optional[str] = None
    note: Optional[str] = None


class ReviewEvent(BaseModel):
    event_id: str
    vendor_bill_number: str
    period: str
    reconciliation_version: Optional[str] = None
    approval_id: Optional[str] = None
    event_type: Literal[
        "submitted",
        "key_corrected",
        "exception_dispositioned",
        "returned",
        "approved",
        "reopened",
        "approval_superseded",
        "closed",
    ]
    occurred_at: str
    occurred_at_local: str
    actor: str
    reason_code: Optional[str] = None
    changed_fields: Dict[str, FieldChange] = Field(default_factory=dict)
    evidence_reference: Optional[str] = None
    note: Optional[str] = None


# --------------------------------------------------------------------------- #
# Opening world (defaults of the main model)
# --------------------------------------------------------------------------- #

def _opening_cases() -> Dict[str, ApprovalCase]:
    return {
        "NW-4318|2026-06": ApprovalCase(
            vendor_bill_number="NW-4318",
            period="2026-06",
            vendor_name="Riverton Freight Lines",
            status="closed",
            current_version="R1",
            current_version_sequence=1,
            first_submitted_at="2026-06-25T17:05:00+00:00",
            status_changed_at="2026-06-30T19:00:00+00:00",
            closed_reason_code="duplicate_submission",
            close_note="Same bill already reconciled under NW-4301 / 2026-06",
        ),
        "NW-4355|2026-06": ApprovalCase(
            vendor_bill_number="NW-4355",
            period="2026-06",
            vendor_name="Willamette Office Supply",
            status="approved",
            current_version="R1",
            current_version_sequence=1,
            active_approval_id="APR-26-0006",
            latest_approval_id="APR-26-0006",
            first_submitted_at="2026-07-08T16:40:00+00:00",
            status_changed_at="2026-07-09T15:15:00+00:00",
        ),
        "NW-4402|2026-07": ApprovalCase(
            vendor_bill_number="NW-4402",
            period="2026-07",
            vendor_name="Cascade Paper & Packaging",
            status="open",
            current_version="R1",
            current_version_sequence=1,
            first_submitted_at="2026-07-15T18:20:00+00:00",
            status_changed_at="2026-07-15T18:20:00+00:00",
        ),
        "NW-4471|2026-07": ApprovalCase(
            vendor_bill_number="NW-4471",
            period="2026-07",
            vendor_name="Northwind Supplies",
            status="returned",
            current_version="R1",
            current_version_sequence=1,
            first_submitted_at="2026-07-16T21:10:00+00:00",
            status_changed_at="2026-07-17T16:05:00+00:00",
        ),
    }


def _opening_submissions() -> Dict[str, ReconciliationSubmission]:
    return {
        "NW-4318|2026-06|R1": ReconciliationSubmission(
            vendor_bill_number="NW-4318",
            period="2026-06",
            reconciliation_version="R1",
            version_sequence=1,
            review_status="closed",
            submitted_at="2026-06-25T17:05:00+00:00",
            submitted_at_local="2026-06-25T10:05:00-07:00",
            submitted_by="BK-RIV-01",
            vendor_name="Riverton Freight Lines",
            original_bill_total=860.00,
            reconciled_total=860.00,
            ledger_post_credit_balance=860.00,
            due_date="2026-07-25",
        ),
        "NW-4355|2026-06|R1": ReconciliationSubmission(
            vendor_bill_number="NW-4355",
            period="2026-06",
            reconciliation_version="R1",
            version_sequence=1,
            review_status="approved",
            submitted_at="2026-07-08T16:40:00+00:00",
            submitted_at_local="2026-07-08T09:40:00-07:00",
            submitted_by="BK-RIV-01",
            vendor_name="Willamette Office Supply",
            original_bill_total=2340.00,
            reconciled_total=2340.00,
            ledger_post_credit_balance=2340.00,
            due_date="2026-08-07",
        ),
        "NW-4402|2026-07|R1": ReconciliationSubmission(
            vendor_bill_number="NW-4402",
            period="2026-07",
            reconciliation_version="R1",
            version_sequence=1,
            review_status="pending_review",
            submitted_at="2026-07-15T18:20:00+00:00",
            submitted_at_local="2026-07-15T11:20:00-07:00",
            submitted_by="BK-RIV-01",
            vendor_name="Cascade Paper & Packaging",
            original_bill_total=1240.00,
            reconciled_total=1180.00,
            ledger_post_credit_balance=1180.00,
            applied_credit_reference="CN-104",
            credit_journal_reference="JE-2026-07-0121",
            due_date="2026-08-14",
            exception_ids=["EXC-0001", "EXC-0003"],
        ),
        "NW-4471|2026-07|R1": ReconciliationSubmission(
            vendor_bill_number="NW-4471",
            period="2026-07",
            reconciliation_version="R1",
            version_sequence=1,
            review_status="returned",
            submitted_at="2026-07-16T21:10:00+00:00",
            submitted_at_local="2026-07-16T14:10:00-07:00",
            submitted_by="BK-RIV-01",
            vendor_name="Northwind Supplies",
            original_bill_total=4520.00,
            reconciled_total=4180.00,
            ledger_post_credit_balance=4180.00,
            applied_credit_reference="CN-118",
            due_date="2026-08-15",
            returned_at="2026-07-17T16:05:00+00:00",
            return_reason_code="missing_receipt",
            return_note="Receipt scan for the 8-unit delivery not filed; attach before resubmitting",
            exception_ids=["EXC-0002"],
        ),
    }


def _opening_exceptions() -> Dict[str, ExceptionRow]:
    return {
        "EXC-0001": ExceptionRow(
            exception_id="EXC-0001",
            vendor_bill_number="NW-4402",
            period="2026-07",
            reconciliation_version="R1",
            row_number="B3",
            bill_line_number=3,
            exception_code="price_variance",
            description="Line 3 invoiced at 31.00 against a purchase-order price of 29.50",
            ordered_quantity=40,
            received_quantity=40,
            variance_amount=-60.00,
            bookkeeper_explanation="Supplier applied a new list price without a change order",
        ),
        "EXC-0002": ExceptionRow(
            exception_id="EXC-0002",
            vendor_bill_number="NW-4471",
            period="2026-07",
            reconciliation_version="R1",
            row_number="B7",
            bill_line_number=7,
            exception_code="short_delivery",
            description="Line 7 delivered at 8 of 10 units",
            ordered_quantity=10,
            received_quantity=8,
            variance_amount=-340.00,
            receipt_reference="RC-2026-07-0311",
            bookkeeper_explanation="Supplier delivery notice DN-7741 confirms 8 units",
        ),
        "EXC-0003": ExceptionRow(
            exception_id="EXC-0003",
            vendor_bill_number="NW-4402",
            period="2026-07",
            reconciliation_version="R1",
            row_number="B9",
            bill_line_number=9,
            exception_code="missing_receipt",
            description="No receipt scan filed for line 9",
            variance_amount=0.00,
            bookkeeper_explanation="Document clerk has not indexed the scan yet",
        ),
    }


def _opening_approvals() -> Dict[str, ApprovalDecision]:
    return {
        "APR-26-0006": ApprovalDecision(
            approval_id="APR-26-0006",
            vendor_bill_number="NW-4355",
            period="2026-06",
            reconciliation_version="R1",
            approved_amount=2340.00,
            original_bill_total=2340.00,
            amount_withheld=0.00,
            currency="USD",
            due_date="2026-08-07",
            status="active",
            approved_at="2026-07-09T15:15:00+00:00",
            approved_at_local="2026-07-09T08:15:00-07:00",
            approved_by="SUP-RIV-01",
            exception_summary=[],
            note="Full reconciled amount agreed; receipt file complete",
        )
    }


def _opening_events() -> Dict[str, ReviewEvent]:
    def event(event_id, bill, period, version, approval_id, event_type, occurred_at, actor,
              reason_code=None, evidence_reference=None, note=None):
        return ReviewEvent(
            event_id=event_id,
            vendor_bill_number=bill,
            period=period,
            reconciliation_version=version,
            approval_id=approval_id,
            event_type=event_type,
            occurred_at=occurred_at,
            occurred_at_local=_local(occurred_at),
            actor=actor,
            reason_code=reason_code,
            evidence_reference=evidence_reference,
            note=note,
        )

    return {
        "EVT-0001": event("EVT-0001", "NW-4318", "2026-06", "R1", None, "submitted",
                          "2026-06-25T17:05:00+00:00", "BK-RIV-01",
                          note="Filed for review"),
        "EVT-0002": event("EVT-0002", "NW-4318", "2026-06", None, None, "closed",
                          "2026-06-30T19:00:00+00:00", "SUP-RIV-01",
                          reason_code="duplicate_submission",
                          note="Same bill already reconciled under NW-4301 / 2026-06"),
        "EVT-0003": event("EVT-0003", "NW-4355", "2026-06", "R1", None, "submitted",
                          "2026-07-08T16:40:00+00:00", "BK-RIV-01"),
        "EVT-0004": event("EVT-0004", "NW-4355", "2026-06", "R1", "APR-26-0006", "approved",
                          "2026-07-09T15:15:00+00:00", "SUP-RIV-01",
                          note="Amount payable 2340.00"),
        "EVT-0005": event("EVT-0005", "NW-4402", "2026-07", "R1", None, "submitted",
                          "2026-07-15T18:20:00+00:00", "BK-RIV-01"),
        "EVT-0006": event("EVT-0006", "NW-4471", "2026-07", "R1", None, "submitted",
                          "2026-07-16T21:10:00+00:00", "BK-RIV-01",
                          note="July close, Northwind Supplies"),
        "EVT-0007": event("EVT-0007", "NW-4471", "2026-07", "R1", None, "returned",
                          "2026-07-17T16:05:00+00:00", "SUP-RIV-01",
                          reason_code="missing_receipt",
                          note="Receipt scan for the 8-unit delivery not filed"),
    }


class ApprovalDeskState(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    timezone: str = "America/Los_Angeles"
    approver_id: str = "SUP-RIV-01"
    approver_name: str = "Accounts Supervisor"
    approval_limit: float = 100000.00
    period: str = "2026-07"
    submitters: Dict[str, str] = Field(default_factory=lambda: {"BK-RIV-01": "Bookkeeper"})
    cases: Dict[str, ApprovalCase] = Field(default_factory=_opening_cases)
    submissions: Dict[str, ReconciliationSubmission] = Field(default_factory=_opening_submissions)
    exceptions: Dict[str, ExceptionRow] = Field(default_factory=_opening_exceptions)
    approvals: Dict[str, ApprovalDecision] = Field(default_factory=_opening_approvals)
    events: Dict[str, ReviewEvent] = Field(default_factory=_opening_events)
    approval_seq: int = 6
    exception_seq: int = 3
    event_seq: int = 7


DATABASE_SCHEMA = [
    FieldChange,
    ExceptionSummaryItem,
    ReconciliationSubmission,
    ExceptionRow,
    ApprovalCase,
    ApprovalDecision,
    ReviewEvent,
    ApprovalDeskState,
]


AUTHORING_POLICY = {
    "seed": ["/cases", "/submissions", "/exceptions", "/approvals", "/events"],
    "advance": [],
    "protected": ["/current_time", "/approver_id", "/approval_limit", "/timezone", "/period"],
    "collections": {
        "/approvals": {
            "key": "approval_id",
            "counter": "/approval_seq",
            "counter_prefix": "APR-26-",
            "counter_offset": 0,
        },
        "/exceptions": {
            "key": "exception_id",
            "counter": "/exception_seq",
            "counter_prefix": "EXC-",
            "counter_offset": 0,
        },
        "/events": {
            "key": "event_id",
            "counter": "/event_seq",
            "counter_prefix": "EVT-",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants Seed/Advance cannot be trusted with on their own."""
    cases = after.get("cases") or {}
    submissions = after.get("submissions") or {}
    exceptions = after.get("exceptions") or {}
    approvals = after.get("approvals") or {}
    events_before = before.get("events") or {}
    events_after = after.get("events") or {}

    for event_id, event in events_before.items():
        if events_after.get(event_id) != event:
            raise ValueError(
                f"Review event {event_id} is append-only: it may not be edited or removed"
            )

    def case_key(row):
        return f"{row.get('vendor_bill_number')}|{row.get('period')}"

    for sub_id, sub in submissions.items():
        key = case_key(sub)
        case = cases.get(key)
        if case is None:
            raise ValueError(f"Submission {sub_id} refers to case {key} which does not exist")
        if sub.get("vendor_bill_number") != case.get("vendor_bill_number") or sub.get("period") != case.get("period"):
            raise ValueError(f"Submission {sub_id} key does not match its case {key}")
        for exception_id in sub.get("exception_ids") or []:
            row = exceptions.get(exception_id)
            if row is None:
                raise ValueError(f"Submission {sub_id} lists exception {exception_id} which does not exist")
            if (row.get("vendor_bill_number"), row.get("period"), row.get("reconciliation_version")) != (
                sub.get("vendor_bill_number"),
                sub.get("period"),
                sub.get("reconciliation_version"),
            ):
                raise ValueError(
                    f"Exception {exception_id} must belong to {sub.get('vendor_bill_number')} / "
                    f"{sub.get('period')} version {sub.get('reconciliation_version')}"
                )

    for exception_id, row in exceptions.items():
        owner = None
        for sub in submissions.values():
            if exception_id in (sub.get("exception_ids") or []):
                owner = sub
                break
        if owner is None:
            raise ValueError(f"Exception {exception_id} is not attached to any reconciliation version")

    for key, case in cases.items():
        versions = [
            sub for sub in submissions.values()
            if sub.get("vendor_bill_number") == case.get("vendor_bill_number")
            and sub.get("period") == case.get("period")
        ]
        if not versions:
            raise ValueError(f"Case {key} has no recorded reconciliation version")
        newest = max(versions, key=lambda sub: sub.get("version_sequence") or 0)
        if newest.get("reconciliation_version") != case.get("current_version") or \
                newest.get("version_sequence") != case.get("current_version_sequence"):
            raise ValueError(
                f"Case {key}.current_version must be {newest.get('reconciliation_version')!r} "
                f"with sequence {newest.get('version_sequence')}, not "
                f"{case.get('current_version')!r} with sequence {case.get('current_version_sequence')}"
            )
        if case.get("status") == "closed" and not case.get("closed_reason_code"):
            raise ValueError(f"Case {key} is closed but has no closed_reason_code")
        if case.get("status") != "closed" and case.get("closed_reason_code"):
            raise ValueError(f"Case {key} is {case.get('status')} but carries closed_reason_code")
        active_id = case.get("active_approval_id")
        if active_id:
            approval = approvals.get(active_id)
            if approval is None:
                raise ValueError(f"Case {key}.active_approval_id {active_id} does not exist")
            if approval.get("status") != "active":
                raise ValueError(f"Approval {active_id} is not active but is the active approval of {key}")
            if case.get("status") != "approved":
                raise ValueError(f"Case {key} is {case.get('status')} but still holds active approval {active_id}")
            if approval.get("reconciliation_version") != case.get("current_version"):
                raise ValueError(
                    f"Approval {active_id} covers version {approval.get('reconciliation_version')!r} "
                    f"but case {key} is at version {case.get('current_version')!r}"
                )

    for approval_id, approval in approvals.items():
        key = case_key(approval)
        case = cases.get(key)
        if case is None:
            raise ValueError(f"Approval {approval_id} refers to case {key} which does not exist")
        covered = None
        for sub in submissions.values():
            if (sub.get("vendor_bill_number"), sub.get("period"), sub.get("reconciliation_version")) == (
                approval.get("vendor_bill_number"),
                approval.get("period"),
                approval.get("reconciliation_version"),
            ):
                covered = sub
                break
        if covered is None:
            raise ValueError(
                f"Approval {approval_id} covers version {approval.get('reconciliation_version')!r} "
                f"of {key} which is not recorded"
            )
        if approval.get("currency") != "USD":
            raise ValueError(f"Approval {approval_id}.currency must be USD")
        payable = _cents(approval.get("approved_amount") or 0)
        withheld = _cents(approval.get("amount_withheld") or 0)
        total = _cents(covered.get("reconciled_total") or 0)
        if payable + withheld != total:
            raise ValueError(
                f"Approval {approval_id}: approved_amount {_money(payable)} plus amount_withheld "
                f"{_money(withheld)} must equal the covered reconciled_total {_money(total)}"
            )
        if payable <= 0:
            raise ValueError(f"Approval {approval_id}.approved_amount must be greater than 0.00")
        if approval.get("status") == "active" and case.get("active_approval_id") != approval_id:
            raise ValueError(
                f"Approval {approval_id} is active but is not case {key}.active_approval_id"
            )

    for key, old_case in (before.get("cases") or {}).items():
        new_case = cases.get(key)
        if new_case is None:
            raise ValueError(f"Case {key} cannot be removed by {mode}")
        if old_case.get("status") == "closed" and new_case.get("status") != "closed":
            raise ValueError(f"Case {key} is closed and cannot be reopened by {mode}")

    for approval_id, old_approval in (before.get("approvals") or {}).items():
        new_approval = approvals.get(approval_id)
        if new_approval is None:
            raise ValueError(f"Approval {approval_id} cannot be removed by {mode}")
        if _cents(old_approval.get("approved_amount") or 0) != _cents(new_approval.get("approved_amount") or 0) or \
                _cents(old_approval.get("amount_withheld") or 0) != _cents(new_approval.get("amount_withheld") or 0):
            raise ValueError(f"Approval {approval_id} amounts are immutable; reopen and re-approve instead")

    for sub_id, old_sub in (before.get("submissions") or {}).items():
        new_sub = submissions.get(sub_id)
        if new_sub is None:
            raise ValueError(f"Reconciliation version {sub_id} cannot be removed by {mode}")
        if _cents(old_sub.get("reconciled_total") or 0) != _cents(new_sub.get("reconciled_total") or 0) or \
                old_sub.get("submitted_at") != new_sub.get("submitted_at") or \
                old_sub.get("version_sequence") != new_sub.get("version_sequence"):
            raise ValueError(
                f"Reconciliation version {sub_id} content is immutable; record a higher version instead"
            )


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #

class _Refusal(Exception):
    def __init__(self, payload):
        super().__init__(payload["error"]["message"])
        self.payload = payload


def _refuse(code: str, message: str, field: Optional[str] = None):
    raise _Refusal(_err(code, message, field))


class ApprovalDesk:
    """Sign-off desk for reconciliation versions of supplier bills."""

    def __init__(self, config: dict):
        self.config = ApprovalDeskState(**config)

    # ------------------------------------------------------------------ #
    # helpers
    # ------------------------------------------------------------------ #

    def _now(self) -> str:
        return self.config.current_time

    def _run(self, mutate):
        snapshot = self.config.model_copy(deep=True)
        try:
            result = mutate()
            self.config = ApprovalDeskState(**self.config.model_dump())
            return result
        except _Refusal as exc:
            self.config = snapshot
            return exc.payload
        except Exception as exc:  # malformed nested input, impossible state
            self.config = snapshot
            return _err("invalid_state", f"Change rejected: {exc}")

    def _next_id(self, attr: str, prefix: str, taken: Dict[str, Union[ApprovalDecision, ExceptionRow, ReviewEvent]]) -> str:
        seq = int(getattr(self.config, attr))
        while True:
            seq += 1
            candidate = f"{prefix}{seq:04d}"
            if candidate not in taken:
                break
        setattr(self.config, attr, seq)
        return candidate

    def _case(self, vendor_bill_number: str, period: str) -> Optional[ApprovalCase]:
        return self.config.cases.get(_case_key(vendor_bill_number, period))

    def _versions(self, vendor_bill_number: str, period: str) -> List[ReconciliationSubmission]:
        rows = [
            sub for sub in self.config.submissions.values()
            if sub.vendor_bill_number == vendor_bill_number and sub.period == period
        ]
        rows.sort(key=lambda sub: sub.version_sequence)
        return rows

    def _current_version(self, case: ApprovalCase) -> ReconciliationSubmission:
        return self.config.submissions[
            _submission_key(case.vendor_bill_number, case.period, case.current_version)
        ]

    def _version_rows(self, sub: ReconciliationSubmission) -> List[ExceptionRow]:
        rows = [self.config.exceptions[eid] for eid in sub.exception_ids if eid in self.config.exceptions]
        return rows

    def _unexplained(self, sub: ReconciliationSubmission) -> List[ExceptionRow]:
        return [row for row in self._version_rows(sub) if row.disposition == "unexplained"]

    def _covering_approval(self, vendor_bill_number: str, period: str, version: str) -> Optional[ApprovalDecision]:
        matches = [
            approval for approval in self.config.approvals.values()
            if approval.vendor_bill_number == vendor_bill_number
            and approval.period == period
            and approval.reconciliation_version == version
        ]
        if not matches:
            return None
        matches.sort(key=lambda approval: _instant_key(approval.approved_at))
        return matches[-1]

    def _approval_stands(self, approval: ApprovalDecision) -> bool:
        if approval.status != "active":
            return False
        case = self._case(approval.vendor_bill_number, approval.period)
        if case is None or case.status != "approved":
            return False
        if case.active_approval_id != approval.approval_id:
            return False
        return case.current_version == approval.reconciliation_version

    def _case_public(self, case: ApprovalCase) -> dict:
        return {
            "vendor_bill_number": case.vendor_bill_number,
            "period": case.period,
            "vendor_name": case.vendor_name,
            "status": case.status,
            "current_version": case.current_version,
            "current_version_sequence": case.current_version_sequence,
            "active_approval_id": case.active_approval_id,
            "latest_approval_id": case.latest_approval_id,
            "first_submitted_at": case.first_submitted_at,
            "last_reopened_at": case.last_reopened_at,
            "status_changed_at": case.status_changed_at,
            "closed_reason_code": case.closed_reason_code,
            "close_note": case.close_note,
        }

    def _version_public(self, sub: ReconciliationSubmission) -> dict:
        return {
            "vendor_bill_number": sub.vendor_bill_number,
            "period": sub.period,
            "reconciliation_version": sub.reconciliation_version,
            "version_sequence": sub.version_sequence,
            "review_status": sub.review_status,
            "submitted_at": sub.submitted_at,
            "submitted_at_local": sub.submitted_at_local,
            "submitted_by": sub.submitted_by,
            "vendor_name": sub.vendor_name,
            "currency": sub.currency,
            "original_bill_total": _money(_cents(sub.original_bill_total)),
            "reconciled_total": _money(_cents(sub.reconciled_total)),
            "ledger_post_credit_balance": _money(_cents(sub.ledger_post_credit_balance)),
            "applied_credit_reference": sub.applied_credit_reference,
            "credit_journal_reference": sub.credit_journal_reference,
            "due_date": sub.due_date,
            "returned_at": sub.returned_at,
            "return_reason_code": sub.return_reason_code,
            "return_note": sub.return_note,
            "exception_ids": list(sub.exception_ids),
        }

    def _version_row(self, sub: ReconciliationSubmission, case: ApprovalCase) -> dict:
        approval = self._covering_approval(sub.vendor_bill_number, sub.period, sub.reconciliation_version)
        return {
            "reconciliation_version": sub.reconciliation_version,
            "version_sequence": sub.version_sequence,
            "review_status": sub.review_status,
            "submitted_at": sub.submitted_at,
            "submitted_at_local": sub.submitted_at_local,
            "submitted_by": sub.submitted_by,
            "vendor_name": sub.vendor_name,
            "original_bill_total": _money(_cents(sub.original_bill_total)),
            "reconciled_total": _money(_cents(sub.reconciled_total)),
            "ledger_post_credit_balance": _money(_cents(sub.ledger_post_credit_balance)),
            "currency": sub.currency,
            "return_reason_code": sub.return_reason_code,
            "approval_id": approval.approval_id if approval else None,
            "case_status": case.status,
        }

    def _exception_public(self, row: ExceptionRow) -> dict:
        return {
            "exception_id": row.exception_id,
            "vendor_bill_number": row.vendor_bill_number,
            "period": row.period,
            "reconciliation_version": row.reconciliation_version,
            "row_number": row.row_number,
            "bill_line_number": row.bill_line_number,
            "exception_code": row.exception_code,
            "description": row.description,
            "ordered_quantity": row.ordered_quantity,
            "received_quantity": row.received_quantity,
            "variance_amount": _money(_cents(row.variance_amount)),
            "receipt_reference": row.receipt_reference,
            "bookkeeper_explanation": row.bookkeeper_explanation,
            "disposition": row.disposition,
            "dispositioned_by": row.dispositioned_by,
            "dispositioned_at": row.dispositioned_at,
            "supervisor_note": row.supervisor_note,
        }

    def _approval_public(self, approval: ApprovalDecision) -> dict:
        return {
            "approval_id": approval.approval_id,
            "vendor_bill_number": approval.vendor_bill_number,
            "period": approval.period,
            "reconciliation_version": approval.reconciliation_version,
            "approved_amount": _money(_cents(approval.approved_amount)),
            "original_bill_total": _money(_cents(approval.original_bill_total)),
            "amount_withheld": _money(_cents(approval.amount_withheld)),
            "withhold_reason_code": approval.withhold_reason_code,
            "currency": approval.currency,
            "due_date": approval.due_date,
            "status": approval.status,
            "approved_at": approval.approved_at,
            "approved_at_local": approval.approved_at_local,
            "approved_by": approval.approved_by,
            "exception_summary": [
                {"exception_code": item.exception_code, "disposition": item.disposition}
                for item in approval.exception_summary
            ],
            "superseded_at": approval.superseded_at,
            "superseded_by": approval.superseded_by,
            "supersede_reason_code": approval.supersede_reason_code,
            "note": approval.note,
        }

    def _approval_brief(self, approval: ApprovalDecision) -> dict:
        return {
            "approval_id": approval.approval_id,
            "reconciliation_version": approval.reconciliation_version,
            "approved_amount": _money(_cents(approval.approved_amount)),
            "original_bill_total": _money(_cents(approval.original_bill_total)),
            "amount_withheld": _money(_cents(approval.amount_withheld)),
            "withhold_reason_code": approval.withhold_reason_code,
            "currency": approval.currency,
            "due_date": approval.due_date,
            "status": approval.status,
            "approved_at": approval.approved_at,
            "approved_by": approval.approved_by,
            "superseded_at": approval.superseded_at,
            "superseded_by": approval.superseded_by,
            "supersede_reason_code": approval.supersede_reason_code,
            "approval_stands": self._approval_stands(approval),
        }

    def _event_public(self, event: ReviewEvent) -> dict:
        return {
            "event_id": event.event_id,
            "vendor_bill_number": event.vendor_bill_number,
            "period": event.period,
            "reconciliation_version": event.reconciliation_version,
            "approval_id": event.approval_id,
            "event_type": event.event_type,
            "occurred_at": event.occurred_at,
            "occurred_at_local": event.occurred_at_local,
            "actor": event.actor,
            "reason_code": event.reason_code,
            "changed_fields": {
                name: {"before": change.before, "after": change.after}
                for name, change in event.changed_fields.items()
            },
            "evidence_reference": event.evidence_reference,
            "note": event.note,
        }

    def _log(self, vendor_bill_number: str, period: str, event_type: str, actor: str,
             version: Optional[str] = None, approval_id: Optional[str] = None,
             reason_code: Optional[str] = None,
             changed_fields: Optional[Dict[str, Dict[str, Optional[str]]]] = None,
             evidence_reference: Optional[str] = None,
             note: Optional[str] = None) -> ReviewEvent:
        event_id = self._next_id("event_seq", "EVT-", self.config.events)
        event = ReviewEvent(
            event_id=event_id,
            vendor_bill_number=vendor_bill_number,
            period=period,
            reconciliation_version=version,
            approval_id=approval_id,
            event_type=event_type,
            occurred_at=self._now(),
            occurred_at_local=_local(self._now()),
            actor=actor,
            reason_code=reason_code,
            changed_fields={
                name: FieldChange(before=values.get("before"), after=values.get("after"))
                for name, values in (changed_fields or {}).items()
            },
            evidence_reference=evidence_reference,
            note=note,
        )
        self.config.events[event_id] = event
        return event

    def _validate_period(self, period: str, field: str = "period") -> None:
        if not isinstance(period, str) or not _PERIOD_RE.match(period):
            _refuse("invalid_period", f"{field} must be a calendar month in YYYY-MM form", field)

    def _validate_page(self, page, page_size) -> None:
        if not isinstance(page, int) or isinstance(page, bool) or page < 1:
            _refuse("invalid_filter", "page must be an integer of at least 1", "page")
        if not isinstance(page_size, int) or isinstance(page_size, bool) or not 1 <= page_size <= 100:
            _refuse("invalid_filter", "page_size must be an integer between 1 and 100", "page_size")

    # ------------------------------------------------------------------ #
    # catalogs
    # ------------------------------------------------------------------ #

    @tool
    def get_desk_catalogs(self, at: Optional[str] = None) -> dict:
        """Read the desk's closed vocabularies, approver identity and Pacific clock.

        Args:
            at: Optional ISO-8601 instant to render, e.g. 2026-07-20T14:00:00+00:00.
                Omit to render the desk clock. The instant is only rendered; nothing changes.

        Returns:
            A dict with clock (now_utc, now_local, timezone), operator (approver_id, name,
            approval_limit), currency, period_format, case_statuses, approval_statuses, the
            return, reopen, close, exception and withhold code sets, and submitters.
        """
        if at is None:
            instant = self._now()
        else:
            moment = _parse_instant(at)
            if moment is None:
                return _err("invalid_timestamp", "at must be an ISO-8601 instant", "at")
            instant = at
        moment = _parse_instant(instant)
        return {
            "clock": {
                "now_utc": moment.astimezone(timezone.utc).isoformat(),
                "now_local": moment.astimezone(_LA_TZ).isoformat(),
                "timezone": self.config.timezone,
            },
            "operator": {
                "approver_id": self.config.approver_id,
                "name": self.config.approver_name,
                "approval_limit": float(self.config.approval_limit),
            },
            "currency": ["USD"],
            "period_format": "YYYY-MM",
            "open_period": self.config.period,
            "case_statuses": list(CASE_STATUSES),
            "approval_statuses": list(APPROVAL_STATUSES),
            "return_reason_codes": list(RETURN_REASON_CODES),
            "reopen_reason_codes": list(REOPEN_REASON_CODES),
            "close_reason_codes": list(CLOSE_REASON_CODES),
            "exception_codes": list(EXCEPTION_CODES),
            "exception_dispositions": list(DISPOSITIONS),
            "withhold_reason_codes": list(WITHHOLD_REASON_CODES),
            "submitters": [
                {"submitter_id": handle, "name": name}
                for handle, name in sorted(self.config.submitters.items())
            ],
        }

    # ------------------------------------------------------------------ #
    # discovery
    # ------------------------------------------------------------------ #

    @tool
    def list_reconciliations(
        self,
        vendor_bill_number: Optional[str] = None,
        period: Optional[str] = None,
        case_status: Optional[str] = None,
        vendor_name: Optional[str] = None,
        submitted_from: Optional[str] = None,
        submitted_to: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List recorded reconciliation versions with their case status.

        Args:
            vendor_bill_number: Exact supplier bill number, e.g. NW-4471; omit for all bills.
            period: Calendar month YYYY-MM, e.g. 2026-07; omit for all periods.
            case_status: open, returned, approved, reopened or closed; omit for all.
            vendor_name: Case-insensitive substring of the supplier name.
            submitted_from: Inclusive lower bound on the Pacific calendar date of submission,
                YYYY-MM-DD.
            submitted_to: Inclusive upper bound on that date, YYYY-MM-DD.
            page: 1-based page number, default 1.
            page_size: Rows per page, 1-100, default 20.

        Returns:
            A dict with items (newest version first within a case, cases by first submission
            descending) and pagination (page, page_size, total_items, total_pages). Each item
            carries the bill number, period, version, review and case status, totals and submitter.
        """
        if case_status is not None and case_status not in CASE_STATUSES:
            return _err(
                "invalid_filter",
                "case_status must be one of open, returned, approved, reopened, closed",
                "case_status",
            )
        if period is not None:
            try:
                self._validate_period(period)
            except _Refusal as exc:
                return exc.payload
        bounds = {}
        for field, value in (("submitted_from", submitted_from), ("submitted_to", submitted_to)):
            if value is None:
                continue
            parsed = _parse_date(value)
            if parsed is None:
                return _err("invalid_filter", f"{field} must be a calendar date YYYY-MM-DD", field)
            bounds[field] = parsed
        if "submitted_from" in bounds and "submitted_to" in bounds \
                and bounds["submitted_from"] > bounds["submitted_to"]:
            return _err("invalid_filter", "submitted_from must not be after submitted_to", "submitted_from")
        try:
            self._validate_page(page, page_size)
        except _Refusal as exc:
            return exc.payload

        cases = sorted(
            self.config.cases.values(),
            key=lambda case: (_instant_key(case.first_submitted_at), case.vendor_bill_number),
            reverse=True,
        )
        rows: List[dict] = []
        for case in cases:
            if vendor_bill_number is not None and case.vendor_bill_number != vendor_bill_number:
                continue
            if period is not None and case.period != period:
                continue
            if case_status is not None and case.status != case_status:
                continue
            if vendor_name is not None and vendor_name.strip().lower() not in case.vendor_name.lower():
                continue
            versions = self._versions(case.vendor_bill_number, case.period)
            for sub in reversed(versions):
                day = _local_date(sub.submitted_at)
                if "submitted_from" in bounds and (day is None or day < bounds["submitted_from"]):
                    continue
                if "submitted_to" in bounds and (day is None or day > bounds["submitted_to"]):
                    continue
                rows.append({
                    "vendor_bill_number": sub.vendor_bill_number,
                    "period": sub.period,
                    "vendor_name": sub.vendor_name,
                    "reconciliation_version": sub.reconciliation_version,
                    "version_sequence": sub.version_sequence,
                    "review_status": sub.review_status,
                    "case_status": case.status,
                    "submitted_at": sub.submitted_at,
                    "submitted_at_local": sub.submitted_at_local,
                    "submitted_by": sub.submitted_by,
                    "reconciled_total": _money(_cents(sub.reconciled_total)),
                    "currency": sub.currency,
                })
        items, pagination = _paginate(rows, page, page_size)
        return {"items": items, "pagination": pagination}

    @tool
    def get_case(self, vendor_bill_number: str, period: str) -> dict:
        """Read one vendor-bill case: status, version chain, current exceptions and approvals.

        Args:
            vendor_bill_number: Supplier bill number of the case, e.g. NW-4471.
            period: Calendar month YYYY-MM of the case, e.g. 2026-07.

        Returns:
            A dict with case (status, current version, active and latest approval id), versions in
            sequence order with review status and totals, current_version_exceptions with
            dispositions, and active_approval plus latest_approval summaries (null when none).
        """
        if not isinstance(period, str) or not _PERIOD_RE.match(period):
            return _err("invalid_period", "period must be a calendar month in YYYY-MM form", "period")
        case = self._case(vendor_bill_number, period)
        if case is None:
            return _err(
                "case_not_found",
                f"No reconciliation case for {vendor_bill_number} / {period}",
                "vendor_bill_number",
            )
        versions = self._versions(vendor_bill_number, period)
        current = self._current_version(case)
        active = self.config.approvals.get(case.active_approval_id) if case.active_approval_id else None
        latest = self.config.approvals.get(case.latest_approval_id) if case.latest_approval_id else None
        return {
            "case": self._case_public(case),
            "versions": [self._version_row(sub, case) for sub in versions],
            "current_version_exceptions": [
                {
                    "exception_id": row.exception_id,
                    "row_number": row.row_number,
                    "bill_line_number": row.bill_line_number,
                    "exception_code": row.exception_code,
                    "ordered_quantity": row.ordered_quantity,
                    "received_quantity": row.received_quantity,
                    "variance_amount": _money(_cents(row.variance_amount)),
                    "receipt_reference": row.receipt_reference,
                    "disposition": row.disposition,
                    "supervisor_note": row.supervisor_note,
                }
                for row in self._version_rows(current)
            ],
            "active_approval": self._approval_brief(active) if active else None,
            "latest_approval": self._approval_brief(latest) if latest else None,
        }

    @tool
    def get_reconciliation_version(
        self,
        vendor_bill_number: str,
        period: str,
        reconciliation_version: str,
    ) -> dict:
        """Read one recorded reconciliation version with its exceptions and derived flags.

        Args:
            vendor_bill_number: Supplier bill number, e.g. NW-4471.
            period: Calendar month YYYY-MM, e.g. 2026-07.
            reconciliation_version: Version label to read, e.g. R2.

        Returns:
            A dict with version (totals, credit and journal references, due date, return fields),
            exception_rows in workbook row order with dispositions, exception_counts by
            disposition, the covering approval or null, and derived flags current,
            covered_by_active_approval and superseded_by_version.
        """
        if not isinstance(period, str) or not _PERIOD_RE.match(period):
            return _err("invalid_period", "period must be a calendar month in YYYY-MM form", "period")
        case = self._case(vendor_bill_number, period)
        sub = self.config.submissions.get(
            _submission_key(vendor_bill_number, period, reconciliation_version)
        )
        if case is None or sub is None:
            return _err(
                "version_not_found",
                f"No version {reconciliation_version} for {vendor_bill_number} / {period}",
                "reconciliation_version",
            )
        rows = self._version_rows(sub)
        counts = {"unexplained": 0, "explained": 0, "accepted_variance": 0}
        for row in rows:
            counts[row.disposition] += 1
        approval = self._covering_approval(vendor_bill_number, period, reconciliation_version)
        later = [
            other.reconciliation_version
            for other in self._versions(vendor_bill_number, period)
            if other.version_sequence > sub.version_sequence
        ]
        is_current = case.current_version == reconciliation_version
        stands = bool(approval) and self._approval_stands(approval)
        return {
            "version": self._version_public(sub),
            "exception_rows": [self._exception_public(row) for row in rows],
            "exception_counts": counts,
            "approval": self._approval_brief(approval) if approval else None,
            "derived": {
                "current": is_current,
                "covered_by_active_approval": stands,
                "superseded_by_version": later[-1] if later else None,
            },
            "case_status": case.status,
        }

    @tool
    def list_exceptions(
        self,
        exception_code: Optional[str] = None,
        period: Optional[str] = None,
        disposition: Optional[str] = None,
        vendor_bill_number: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List exception rows across cases, filterable by code, period and disposition.

        Args:
            exception_code: short_delivery, price_variance, credit_unapplied, quantity_mismatch,
                missing_receipt, ledger_mismatch or duplicate_charge.
            period: Calendar month YYYY-MM; omit for all periods.
            disposition: unexplained, explained or accepted_variance; omit for all.
            vendor_bill_number: Restrict to one supplier bill number.
            page: 1-based page number, default 1.
            page_size: Rows per page, 1-100, default 20.

        Returns:
            A dict with items (ordered by period, bill number, then workbook row) carrying the row,
            its version and case status so the caller knows whether it can still be dispositioned,
            and pagination (page, page_size, total_items, total_pages).
        """
        if exception_code is not None and exception_code not in EXCEPTION_CODES:
            return _err(
                "invalid_filter",
                "exception_code must be one of " + ", ".join(EXCEPTION_CODES),
                "exception_code",
            )
        if disposition is not None and disposition not in DISPOSITIONS:
            return _err(
                "invalid_filter",
                "disposition must be one of unexplained, explained, accepted_variance",
                "disposition",
            )
        if period is not None:
            try:
                self._validate_period(period)
            except _Refusal as exc:
                return exc.payload
        try:
            self._validate_page(page, page_size)
        except _Refusal as exc:
            return exc.payload
        rows = []
        for row in self.config.exceptions.values():
            if exception_code is not None and row.exception_code != exception_code:
                continue
            if period is not None and row.period != period:
                continue
            if disposition is not None and row.disposition != disposition:
                continue
            if vendor_bill_number is not None and row.vendor_bill_number != vendor_bill_number:
                continue
            rows.append(row)
        rows.sort(key=lambda row: (row.period, row.vendor_bill_number, row.row_number, row.exception_id))
        items = []
        for row in rows:
            case = self._case(row.vendor_bill_number, row.period)
            sub = self.config.submissions.get(
                _submission_key(row.vendor_bill_number, row.period, row.reconciliation_version)
            )
            payload = self._exception_public(row)
            payload["version_review_status"] = sub.review_status if sub else None
            payload["case_status"] = case.status if case else None
            payload["is_current_version"] = bool(
                case is not None and case.current_version == row.reconciliation_version
            )
            items.append(payload)
        page_items, pagination = _paginate(items, page, page_size)
        return {"items": page_items, "pagination": pagination}

    @tool
    def disposition_exception(
        self,
        exception_id: str,
        disposition: str,
        supervisor_note: Optional[str] = None,
    ) -> dict:
        """Record the supervisor's judgement on one exception row of the current version.

        The row must belong to the case's current version and the case must be open, returned or
        reopened; an approved or closed case must be reopened first. A ledger_mismatch row cannot
        be explained while the reconciled total still differs from the ledger balance, and a
        short delivery cannot be explained below the ordered quantity unless the note cites a
        receipt reference.

        Args:
            exception_id: Row identifier from get_case, get_reconciliation_version or
                list_exceptions, e.g. EXC-0004.
            disposition: unexplained to revert, explained when accounted for, or
                accepted_variance when the difference is knowingly accepted.
            supervisor_note: Reason, ideally citing the receipt, credit or journal evidence;
                required for explained and accepted_variance.

        Returns:
            A dict with exception (the updated row), case_status, version_ready_for_approval and
            unexplained_remaining, the count of rows on the version still blocking approval.
        """
        if not isinstance(exception_id, str) or not exception_id.strip():
            return _err("missing_field", "exception_id is required", "exception_id")
        if disposition not in DISPOSITIONS:
            return _err(
                "invalid_disposition",
                "disposition must be one of unexplained, explained, accepted_variance",
                "disposition",
            )
        row = self.config.exceptions.get(exception_id)
        if row is None:
            return _err("exception_not_found", f"No exception {exception_id}", "exception_id")
        case = self._case(row.vendor_bill_number, row.period)
        if case is None:
            return _err("case_not_found", f"No case for {row.vendor_bill_number} / {row.period}", "exception_id")
        if case.status == "closed":
            return _err(
                "case_closed",
                f"Case {row.vendor_bill_number} / {row.period} is closed; its dispositions are history",
                "exception_id",
            )
        if case.status == "approved":
            return _err(
                "reopen_required",
                f"Case {row.vendor_bill_number} / {row.period} is approved; reopen it before changing "
                "exception dispositions",
                "exception_id",
            )
        if case.current_version != row.reconciliation_version:
            return _err(
                "version_not_current",
                f"Exception {exception_id} belongs to version {row.reconciliation_version}, but the case "
                f"is at version {case.current_version}",
                "exception_id",
            )
        note = supervisor_note.strip() if isinstance(supervisor_note, str) else None
        if disposition != "unexplained" and not note:
            return _err(
                "missing_field",
                "supervisor_note is required for explained and accepted_variance",
                "supervisor_note",
            )
        if disposition == "explained":
            sub = self.config.submissions.get(
                _submission_key(row.vendor_bill_number, row.period, row.reconciliation_version)
            )
            if row.exception_code == "ledger_mismatch" and sub is not None \
                    and _cents(sub.reconciled_total) != _cents(sub.ledger_post_credit_balance):
                return _err(
                    "invalid_exception_state",
                    f"Exception {exception_id} cannot be explained while the reconciled total "
                    f"{_money(_cents(sub.reconciled_total)):.2f} differs from the ledger post-credit balance "
                    f"{_money(_cents(sub.ledger_post_credit_balance)):.2f}",
                    "disposition",
                )
            if row.exception_code == "short_delivery" and row.ordered_quantity is not None \
                    and row.received_quantity is not None \
                    and row.received_quantity < row.ordered_quantity \
                    and not _RECEIPT_RE.search(note or ""):
                return _err(
                    "invalid_exception_state",
                    f"Exception {exception_id} received {row.received_quantity} of "
                    f"{row.ordered_quantity}; cite the receipt reference in supervisor_note to explain it, "
                    "or record it as accepted_variance",
                    "supervisor_note",
                )

        def mutate():
            before = row.disposition
            row.disposition = disposition
            row.dispositioned_by = self.config.approver_id
            row.dispositioned_at = self._now()
            row.supervisor_note = note
            self._log(
                row.vendor_bill_number,
                row.period,
                "exception_dispositioned",
                self.config.approver_id,
                version=row.reconciliation_version,
                changed_fields={"disposition": {"before": before, "after": disposition}},
                evidence_reference=row.receipt_reference,
                note=note,
            )
            sub = self.config.submissions[
                _submission_key(row.vendor_bill_number, row.period, row.reconciliation_version)
            ]
            remaining = len(self._unexplained(sub))
            return {
                "exception": self._exception_public(row),
                "case_status": case.status,
                "version_ready_for_approval": remaining == 0,
                "unexplained_remaining": remaining,
            }

        return self._run(mutate)

    @tool
    def record_reconciliation_submission(
        self,
        vendor_bill_number: str,
        period: str,
        reconciliation_version: str,
        submitted_by: str,
        submitted_at: str,
        vendor_name: str,
        currency: str,
        original_bill_total: float,
        reconciled_total: float,
        ledger_post_credit_balance: float,
        due_date: str,
        applied_credit_reference: Optional[str] = None,
        credit_journal_reference: Optional[str] = None,
        note: Optional[str] = None,
        exception_rows: Optional[List[Dict]] = None,
    ) -> dict:
        """Record the bookkeeper's named reconciliation version for review.

        The first version opens a case; a later version becomes the current version, returns a
        returned case to open and supersedes a version still pending review. Each supplied
        exception row is stored unexplained, and a desk-generated ledger_mismatch row is added
        when the reconciled total differs from the ledger post-credit balance. A case that is
        approved must be reopened first; a closed case accepts nothing. No approval is created.

        Args:
            vendor_bill_number: Supplier bill number, e.g. NW-4471; the shared business key.
            period: Calendar month YYYY-MM of the close, e.g. 2026-07.
            reconciliation_version: Version label named in Workbook, e.g. R2; unique within the
                bill and period.
            submitted_by: Bookkeeper handle that prepared the version, e.g. BK-RIV-01.
            submitted_at: ISO-8601 instant of submission, not after the desk clock and not before
                the case's first submission or its last return/reopen.
            vendor_name: Supplier name stated on the submission, e.g. Northwind Supplies.
            currency: ISO 4217 code; must be USD.
            original_bill_total: Supplier bill total before credit and short delivery, e.g. 4520.00.
            reconciled_total: Workbook recalculated total, e.g. 4180.00; the approval ceiling.
            ledger_post_credit_balance: Open balance copied from the ledger posting, e.g. 4180.00.
            due_date: Payment due date YYYY-MM-DD on the Net 30 basis, e.g. 2026-08-15.
            applied_credit_reference: Credit note the version applies, e.g. CN-118; omit for none.
            credit_journal_reference: Ledger journal line proving the credit is posted; omit while
                the credit is unapplied.
            note: Bookkeeper's covering note, recorded in the audit trail; optional.
            exception_rows: Reported exceptions; omit or pass [] for none. Each item accepts
                row_number (A1 or line identifier), bill_line_number, exception_code (short_delivery,
                price_variance, credit_unapplied, quantity_mismatch, missing_receipt,
                duplicate_charge), description, ordered_quantity, received_quantity,
                variance_amount, receipt_reference and bookkeeper_explanation.

        Returns:
            A dict with case (status and current version), version (the recorded version with its
            allocated sequence), exceptions (rows created, with ids) and superseded_version, the
            label displaced as current or null.
        """
        for field, value in (
            ("vendor_bill_number", vendor_bill_number),
            ("reconciliation_version", reconciliation_version),
            ("submitted_by", submitted_by),
            ("vendor_name", vendor_name),
        ):
            if not isinstance(value, str) or not value.strip():
                return _err("missing_field", f"{field} is required", field)
        if not isinstance(period, str) or not _PERIOD_RE.match(period):
            return _err("invalid_period", "period must be a calendar month in YYYY-MM form", "period")
        if not isinstance(currency, str) or currency != "USD":
            return _err("non_usd_currency", "currency must be USD; other currencies cannot be approved", "currency")
        amounts = {}
        for field, value in (
            ("original_bill_total", original_bill_total),
            ("reconciled_total", reconciled_total),
            ("ledger_post_credit_balance", ledger_post_credit_balance),
        ):
            number = _as_number(value)
            if number is None:
                return _err("missing_field", f"{field} must be a finite number", field)
            if number < 0:
                return _err("invalid_amount", f"{field} must not be negative", field)
            amounts[field] = _cents(number)
        parsed_due = _parse_date(due_date) if isinstance(due_date, str) else None
        if parsed_due is None:
            return _err("invalid_date", "due_date must be a calendar date YYYY-MM-DD", "due_date")
        moment = _parse_instant(submitted_at)
        if moment is None:
            return _err("invalid_timestamp", "submitted_at must be an ISO-8601 instant", "submitted_at")
        if moment > _instant_key(self._now()):
            return _err(
                "invalid_timestamp",
                f"submitted_at {submitted_at} is after the desk clock {self._now()}",
                "submitted_at",
            )
        for field, value in (("applied_credit_reference", applied_credit_reference),
                             ("credit_journal_reference", credit_journal_reference)):
            if value is not None and not isinstance(value, str):
                return _err("missing_field", f"{field} must be text when supplied", field)
        if note is not None and not isinstance(note, str):
            return _err("missing_field", "note must be text when supplied", "note")

        case = self._case(vendor_bill_number, period)
        if case is not None:
            if case.status == "closed":
                return _err(
                    "case_closed",
                    f"Case {vendor_bill_number} / {period} is closed and accepts no new version",
                    "vendor_bill_number",
                )
            if case.status == "approved":
                return _err(
                    "reopen_required",
                    f"Case {vendor_bill_number} / {period} is approved; only the supervisor can reopen it "
                    "before a new version is submitted",
                    "vendor_bill_number",
                )
        existing = self.config.submissions.get(
            _submission_key(vendor_bill_number, period, reconciliation_version)
        )
        if existing is not None:
            return _err(
                "version_already_recorded",
                f"Version {reconciliation_version} is already recorded for {vendor_bill_number} / {period}; "
                "submit a higher version",
                "reconciliation_version",
            )
        if case is not None:
            if moment < _instant_key(case.first_submitted_at):
                return _err(
                    "invalid_timestamp",
                    f"submitted_at {submitted_at} precedes the case's first submission "
                    f"{case.first_submitted_at}",
                    "submitted_at",
                )
            floor = case.last_reopened_at
            current = self._current_version(case)
            if current.returned_at and (floor is None or _instant_key(current.returned_at) > _instant_key(floor)):
                floor = current.returned_at
            if floor is not None and moment < _instant_key(floor):
                return _err(
                    "invalid_timestamp",
                    f"submitted_at {submitted_at} precedes the case's last return or reopen at {floor}",
                    "submitted_at",
                )

        if exception_rows is not None and not isinstance(exception_rows, list):
            return _err("invalid_exception_row", "exception_rows must be a list", "exception_rows")
        prepared: List[dict] = []
        for index, item in enumerate(exception_rows or []):
            field = f"exception_rows[{index}]"
            if not isinstance(item, dict):
                return _err("invalid_exception_row", f"{field} must be an object", field)
            code = item.get("exception_code")
            if code not in SUBMITTABLE_EXCEPTION_CODES:
                return _err(
                    "invalid_exception_code",
                    f"{field}.exception_code must be one of " + ", ".join(SUBMITTABLE_EXCEPTION_CODES),
                    field,
                )
            row_number = item.get("row_number")
            if not isinstance(row_number, str) or not row_number.strip():
                return _err("invalid_exception_row", f"{field}.row_number is required", field)
            description = item.get("description")
            if not isinstance(description, str) or not description.strip():
                return _err("invalid_exception_row", f"{field}.description is required", field)
            line = item.get("bill_line_number")
            if line is not None and (isinstance(line, bool) or not isinstance(line, int) or line < 1):
                return _err("invalid_exception_row", f"{field}.bill_line_number must be a positive integer", field)
            quantities = {}
            for key in ("ordered_quantity", "received_quantity"):
                value = item.get(key)
                if value is None:
                    quantities[key] = None
                    continue
                number = _as_number(value)
                if number is None or number < 0:
                    return _err("invalid_exception_row", f"{field}.{key} must be a non-negative number", field)
                quantities[key] = number
            variance = item.get("variance_amount")
            variance_cents = 0
            if variance is not None:
                number = _as_number(variance)
                if number is None:
                    return _err("invalid_exception_row", f"{field}.variance_amount must be a finite number", field)
                variance_cents = _cents(number)
            receipt = item.get("receipt_reference")
            if receipt is not None and not isinstance(receipt, str):
                return _err("invalid_exception_row", f"{field}.receipt_reference must be text", field)
            explanation = item.get("bookkeeper_explanation")
            if explanation is not None and not isinstance(explanation, str):
                return _err("invalid_exception_row", f"{field}.bookkeeper_explanation must be text", field)
            prepared.append({
                "row_number": row_number,
                "bill_line_number": line,
                "exception_code": code,
                "description": description,
                "ordered_quantity": quantities["ordered_quantity"],
                "received_quantity": quantities["received_quantity"],
                "variance_cents": variance_cents,
                "receipt_reference": receipt,
                "bookkeeper_explanation": explanation or "",
            })

        def mutate():
            target = self._case(vendor_bill_number, period)
            superseded_version = None
            if target is None:
                target = ApprovalCase(
                    vendor_bill_number=vendor_bill_number,
                    period=period,
                    vendor_name=vendor_name,
                    status="open",
                    current_version=reconciliation_version,
                    current_version_sequence=1,
                    first_submitted_at=moment.astimezone(timezone.utc).isoformat(),
                    status_changed_at=self._now(),
                )
                self.config.cases[_case_key(vendor_bill_number, period)] = target
                sequence = 1
            else:
                previous = self._current_version(target)
                if previous.review_status == "pending_review":
                    previous.review_status = "superseded"
                superseded_version = previous.reconciliation_version
                sequence = max([sub.version_sequence for sub in self._versions(vendor_bill_number, period)] + [target.current_version_sequence]) + 1
                target.current_version = reconciliation_version
                target.current_version_sequence = sequence
                target.vendor_name = vendor_name
                target.status_changed_at = self._now()
                if target.status == "returned":
                    target.status = "open"

            sub = ReconciliationSubmission(
                vendor_bill_number=vendor_bill_number,
                period=period,
                reconciliation_version=reconciliation_version,
                version_sequence=sequence,
                review_status="pending_review",
                submitted_at=moment.astimezone(timezone.utc).isoformat(),
                submitted_at_local=moment.astimezone(_LA_TZ).isoformat(),
                submitted_by=submitted_by,
                vendor_name=vendor_name,
                currency="USD",
                original_bill_total=_money(amounts["original_bill_total"]),
                reconciled_total=_money(amounts["reconciled_total"]),
                ledger_post_credit_balance=_money(amounts["ledger_post_credit_balance"]),
                applied_credit_reference=applied_credit_reference,
                credit_journal_reference=credit_journal_reference,
                due_date=due_date,
            )
            created: List[ExceptionRow] = []
            for item in prepared:
                exception_id = self._next_id("exception_seq", "EXC-", self.config.exceptions)
                row = ExceptionRow(
                    exception_id=exception_id,
                    vendor_bill_number=vendor_bill_number,
                    period=period,
                    reconciliation_version=reconciliation_version,
                    row_number=item["row_number"],
                    bill_line_number=item["bill_line_number"],
                    exception_code=item["exception_code"],
                    description=item["description"],
                    ordered_quantity=item["ordered_quantity"],
                    received_quantity=item["received_quantity"],
                    variance_amount=_money(item["variance_cents"]),
                    receipt_reference=item["receipt_reference"],
                    bookkeeper_explanation=item["bookkeeper_explanation"],
                )
                self.config.exceptions[exception_id] = row
                sub.exception_ids.append(exception_id)
                created.append(row)
            if amounts["reconciled_total"] != amounts["ledger_post_credit_balance"]:
                exception_id = self._next_id("exception_seq", "EXC-", self.config.exceptions)
                difference = amounts["ledger_post_credit_balance"] - amounts["reconciled_total"]
                row = ExceptionRow(
                    exception_id=exception_id,
                    vendor_bill_number=vendor_bill_number,
                    period=period,
                    reconciliation_version=reconciliation_version,
                    row_number="DERIVED",
                    bill_line_number=None,
                    exception_code="ledger_mismatch",
                    description=(
                        f"Workbook total {_money(amounts['reconciled_total']):.2f} differs from the ledger "
                        f"post-credit balance {_money(amounts['ledger_post_credit_balance']):.2f}"
                    ),
                    variance_amount=_money(difference),
                    bookkeeper_explanation="",
                )
                self.config.exceptions[exception_id] = row
                sub.exception_ids.append(exception_id)
                created.append(row)
            self.config.submissions[
                _submission_key(vendor_bill_number, period, reconciliation_version)
            ] = sub
            self._log(
                vendor_bill_number,
                period,
                "submitted",
                submitted_by,
                version=reconciliation_version,
                changed_fields={
                    "current_version": {"before": superseded_version, "after": reconciliation_version}
                } if superseded_version else {},
                note=note,
            )
            return {
                "case": self._case_public(target),
                "version": self._version_public(sub),
                "exceptions": [
                    {
                        "exception_id": row.exception_id,
                        "row_number": row.row_number,
                        "bill_line_number": row.bill_line_number,
                        "exception_code": row.exception_code,
                        "description": row.description,
                        "ordered_quantity": row.ordered_quantity,
                        "received_quantity": row.received_quantity,
                        "variance_amount": _money(_cents(row.variance_amount)),
                        "receipt_reference": row.receipt_reference,
                        "disposition": row.disposition,
                    }
                    for row in created
                ],
                "superseded_version": superseded_version,
            }

        return self._run(mutate)

    @tool
    def correct_case_key(
        self,
        vendor_bill_number: str,
        period: str,
        corrected_vendor_bill_number: str,
        corrected_period: str,
        note: str,
    ) -> dict:
        """Re-key a misfiled case to the right vendor bill number and period.

        Allowed only while the case has never had an approval and is open or returned; after any
        approval the mistaken key can only be ended by reopening and closing the case. The whole
        case moves with its versions, exception rows and audit events, and one key_corrected event
        records the before and after values.

        Args:
            vendor_bill_number: Current (mistaken) supplier bill number on the case.
            period: Current period of the case, YYYY-MM.
            corrected_vendor_bill_number: Bill number the case actually belongs to, e.g. NW-4471.
            corrected_period: Period the case actually belongs to, YYYY-MM.
            note: Why the key was wrong; recorded in the audit trail.

        Returns:
            A dict with case (under the corrected key), previous_key, versions_moved and the
            key_corrected event with its changed_fields before/after values.
        """
        if not isinstance(corrected_vendor_bill_number, str) or not corrected_vendor_bill_number.strip():
            return _err(
                "missing_field", "corrected_vendor_bill_number is required", "corrected_vendor_bill_number"
            )
        if not isinstance(corrected_period, str) or not _PERIOD_RE.match(corrected_period):
            return _err("invalid_period", "corrected_period must be YYYY-MM", "corrected_period")
        if not isinstance(note, str) or not note.strip():
            return _err("missing_field", "note is required for a key correction", "note")
        case = self._case(vendor_bill_number, period)
        if case is None:
            return _err(
                "case_not_found",
                f"No reconciliation case for {vendor_bill_number} / {period}",
                "vendor_bill_number",
            )
        if case.latest_approval_id:
            return _err(
                "approval_exists",
                f"Case {vendor_bill_number} / {period} already has approval {case.latest_approval_id}; "
                "reopen and close it instead of re-keying",
                "vendor_bill_number",
            )
        if case.status not in ("open", "returned"):
            return _err(
                "case_closed" if case.status == "closed" else "invalid_case_state",
                f"Case {vendor_bill_number} / {period} is {case.status}; only an open or returned case "
                "without an approval can be re-keyed",
                "vendor_bill_number",
            )
        if _case_key(corrected_vendor_bill_number, corrected_period) == _case_key(vendor_bill_number, period):
            return _err(
                "target_case_exists",
                f"Case {corrected_vendor_bill_number} / {corrected_period} is already the case's own key",
                "corrected_vendor_bill_number",
            )
        if self._case(corrected_vendor_bill_number, corrected_period) is not None:
            return _err(
                "target_case_exists",
                f"Case {corrected_vendor_bill_number} / {corrected_period} already exists; two cases are "
                "never merged",
                "corrected_vendor_bill_number",
            )

        def mutate():
            old_key = _case_key(vendor_bill_number, period)
            new_key = _case_key(corrected_vendor_bill_number, corrected_period)
            del self.config.cases[old_key]
            case.vendor_bill_number = corrected_vendor_bill_number
            case.period = corrected_period
            self.config.cases[new_key] = case
            moved = 0
            for sub_key, sub in list(self.config.submissions.items()):
                if sub.vendor_bill_number == vendor_bill_number and sub.period == period:
                    del self.config.submissions[sub_key]
                    sub.vendor_bill_number = corrected_vendor_bill_number
                    sub.period = corrected_period
                    self.config.submissions[
                        _submission_key(corrected_vendor_bill_number, corrected_period, sub.reconciliation_version)
                    ] = sub
                    moved += 1
            for row in self.config.exceptions.values():
                if row.vendor_bill_number == vendor_bill_number and row.period == period:
                    row.vendor_bill_number = corrected_vendor_bill_number
                    row.period = corrected_period
            for event in self.config.events.values():
                if event.vendor_bill_number == vendor_bill_number and event.period == period:
                    event.vendor_bill_number = corrected_vendor_bill_number
                    event.period = corrected_period
            case.status_changed_at = self._now()
            event = self._log(
                corrected_vendor_bill_number,
                corrected_period,
                "key_corrected",
                self.config.approver_id,
                version=case.current_version,
                changed_fields={
                    "vendor_bill_number": {"before": vendor_bill_number, "after": corrected_vendor_bill_number},
                    "period": {"before": period, "after": corrected_period},
                },
                note=note.strip(),
            )
            return {
                "case": self._case_public(case),
                "previous_key": {"vendor_bill_number": vendor_bill_number, "period": period},
                "versions_moved": moved,
                "event": self._event_public(event),
            }

        return self._run(mutate)

    @tool
    def return_reconciliation(
        self,
        vendor_bill_number: str,
        period: str,
        reconciliation_version: str,
        return_reason_code: str,
        note: str,
    ) -> dict:
        """Send the current version back to the bookkeeper with a coded reason.

        The case must be open or reopened and the named version must be current. The version is
        marked returned with the reason and note, the case becomes returned, and no approval is
        created; the bookkeeper must submit a higher version.

        Args:
            vendor_bill_number: Supplier bill number of the case, e.g. NW-4471.
            period: Period YYYY-MM of the case, e.g. 2026-07.
            reconciliation_version: Current version label being returned, e.g. R2.
            return_reason_code: missing_receipt, unexplained_exception, total_mismatch,
                wrong_version, wrong_vendor_bill_number, currency_not_usd or other.
            note: What the bookkeeper must correct; recorded on the version and the audit trail.

        Returns:
            A dict with case (now returned), version (review_status, reason code and return
            instant) and approval_created, always null for a return.
        """
        if return_reason_code not in RETURN_REASON_CODES:
            return _err(
                "invalid_reason_code",
                "return_reason_code must be one of " + ", ".join(RETURN_REASON_CODES),
                "return_reason_code",
            )
        if not isinstance(note, str) or not note.strip():
            return _err("missing_field", "note is required when returning a reconciliation", "note")
        case = self._case(vendor_bill_number, period)
        if case is None:
            return _err(
                "case_not_found",
                f"No reconciliation case for {vendor_bill_number} / {period}",
                "vendor_bill_number",
            )
        if case.status not in ("open", "reopened"):
            if case.status == "approved":
                message = (
                    f"Case {vendor_bill_number} / {period} is approved and cannot be returned; reopen it first"
                )
            elif case.status == "closed":
                message = f"Case {vendor_bill_number} / {period} is closed"
            else:
                message = f"Case {vendor_bill_number} / {period} is already {case.status}"
            return _err(
                "case_closed" if case.status == "closed" else "case_not_open",
                message,
                "vendor_bill_number",
            )
        if reconciliation_version != case.current_version:
            return _err(
                "version_not_current",
                f"Version {reconciliation_version} is not the current version {case.current_version} of "
                f"{vendor_bill_number} / {period}",
                "reconciliation_version",
            )
        sub = self._current_version(case)

        def mutate():
            sub.review_status = "returned"
            sub.returned_at = self._now()
            sub.return_reason_code = return_reason_code
            sub.return_note = note.strip()
            case.status = "returned"
            case.status_changed_at = self._now()
            self._log(
                vendor_bill_number,
                period,
                "returned",
                self.config.approver_id,
                version=reconciliation_version,
                reason_code=return_reason_code,
                changed_fields={"review_status": {"before": "pending_review", "after": "returned"}},
                note=note.strip(),
            )
            return {
                "case": self._case_public(case),
                "version": {
                    "reconciliation_version": sub.reconciliation_version,
                    "review_status": sub.review_status,
                    "return_reason_code": sub.return_reason_code,
                    "return_note": sub.return_note,
                    "returned_at": sub.returned_at,
                },
                "approval_created": None,
            }

        return self._run(mutate)

    @tool
    def approve_reconciliation(
        self,
        vendor_bill_number: str,
        period: str,
        reconciliation_version: str,
        approved_amount: float,
        approved_at: str,
        amount_withheld: Optional[float] = None,
        withhold_reason_code: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Approve the amount payable for exactly one current reconciliation version.

        Preconditions are checked against stored evidence: the case is open or reopened, the
        version is current, no exception row on it is unexplained, the currency is USD, the
        approver is not the submitter, the amount is above zero, at most the reconciled total and
        within the approver's USD limit, and approved_amount plus amount_withheld equals the
        reconciled total. On a reopened case the retired approval is linked to the new one.

        Args:
            vendor_bill_number: Supplier bill number of the case, e.g. NW-4471.
            period: Period YYYY-MM of the case, e.g. 2026-07.
            reconciliation_version: The current version label being approved, e.g. R2.
            approved_amount: Amount payable in USD after credit and short delivery, e.g. 4180.00;
                must be greater than 0, at most the reconciled total and within the limit.
            approved_at: ISO-8601 instant of the approval, not before the version's submission and
                not after the desk clock.
            amount_withheld: USD withheld from the reconciled total for a disputed line or pending
                credit/receipt; when supplied, approved_amount plus amount_withheld must equal the
                reconciled total.
            withhold_reason_code: disputed_line_withheld, credit_pending or receipt_pending;
                required exactly when amount_withheld is greater than 0.
            note: Supervisor's approval note; optional.

        Returns:
            A dict with approval (approval_id, approved_amount, due_date, status active and
            exception_summary), case (status approved with active and latest approval id),
            version_review_status and superseded_approval, the retired approval id or null.
        """
        payable = _as_number(approved_amount)
        if payable is None:
            return _err("invalid_amount", "approved_amount must be a finite number", "approved_amount")
        payable_cents = _cents(payable)
        if payable_cents <= 0:
            return _err("invalid_amount", "approved_amount must be greater than 0.00", "approved_amount")
        withheld_cents = 0
        if amount_withheld is not None:
            withheld = _as_number(amount_withheld)
            if withheld is None:
                return _err("invalid_amount", "amount_withheld must be a finite number", "amount_withheld")
            withheld_cents = _cents(withheld)
            if withheld_cents < 0:
                return _err("invalid_amount", "amount_withheld must not be negative", "amount_withheld")
        if withhold_reason_code is not None and withhold_reason_code not in WITHHOLD_REASON_CODES:
            return _err(
                "invalid_reason_code",
                "withhold_reason_code must be one of " + ", ".join(WITHHOLD_REASON_CODES),
                "withhold_reason_code",
            )
        if withheld_cents > 0 and withhold_reason_code is None:
            return _err(
                "missing_field",
                "withhold_reason_code is required when amount_withheld is greater than 0",
                "withhold_reason_code",
            )
        if withheld_cents == 0 and withhold_reason_code is not None:
            return _err(
                "invalid_reason_code",
                "withhold_reason_code must be omitted when nothing is withheld",
                "withhold_reason_code",
            )
        moment = _parse_instant(approved_at)
        if moment is None:
            return _err("invalid_timestamp", "approved_at must be an ISO-8601 instant", "approved_at")
        if moment > _instant_key(self._now()):
            return _err(
                "invalid_timestamp",
                f"approved_at {approved_at} is after the desk clock {self._now()}",
                "approved_at",
            )
        if note is not None and not isinstance(note, str):
            return _err("missing_field", "note must be text when supplied", "note")
        case = self._case(vendor_bill_number, period)
        if case is None:
            return _err(
                "case_not_found",
                f"No reconciliation case for {vendor_bill_number} / {period}",
                "vendor_bill_number",
            )
        if case.status == "closed":
            return _err("case_closed", f"Case {vendor_bill_number} / {period} is closed", "vendor_bill_number")
        if case.status == "approved":
            return _err(
                "already_approved",
                f"Case {vendor_bill_number} / {period} is already approved by "
                f"{case.active_approval_id}; reopen it before a new approval",
                "vendor_bill_number",
            )
        if case.status != "open" and case.status != "reopened":
            return _err(
                "case_not_open",
                f"Case {vendor_bill_number} / {period} is {case.status}; only an open or reopened case can "
                "be approved",
                "vendor_bill_number",
            )
        if reconciliation_version != case.current_version:
            return _err(
                "version_not_current",
                f"Version {reconciliation_version} is not the current version {case.current_version} of "
                f"{vendor_bill_number} / {period}",
                "reconciliation_version",
            )
        sub = self._current_version(case)
        if case.status == "reopened" and case.last_reopened_at \
                and _instant_key(sub.submitted_at) < _instant_key(case.last_reopened_at):
            return _err(
                "version_not_current",
                f"Version {reconciliation_version} was recorded at {sub.submitted_at}, before the reopen at "
                f"{case.last_reopened_at}; the bookkeeper must submit a new version",
                "reconciliation_version",
            )
        blocking = self._unexplained(sub)
        if blocking:
            return _err(
                "unexplained_exceptions",
                f"{len(blocking)} exception row(s) on version {reconciliation_version} are still "
                f"unexplained: " + ", ".join(row.exception_id for row in blocking),
                "reconciliation_version",
            )
        if sub.currency != "USD":
            return _err(
                "non_usd_currency",
                f"Version {reconciliation_version} is in {sub.currency}; only USD can be approved",
                "reconciliation_version",
            )
        if sub.submitted_by == self.config.approver_id:
            return _err(
                "self_approval_not_allowed",
                f"Version {reconciliation_version} was prepared by {sub.submitted_by}; the preparer cannot "
                "sign it off",
                "approved_by",
            )
        total_cents = _cents(sub.reconciled_total)
        if payable_cents > total_cents:
            return _err(
                "amount_exceeds_reconciled_total",
                f"approved_amount {_money(payable_cents):.2f} exceeds the reconciled total "
                f"{_money(total_cents):.2f}",
                "approved_amount",
            )
        if payable_cents + withheld_cents != total_cents:
            return _err(
                "amount_withheld_mismatch",
                f"approved_amount {_money(payable_cents):.2f} plus amount_withheld "
                f"{_money(withheld_cents):.2f} must equal the reconciled total {_money(total_cents):.2f}",
                "amount_withheld",
            )
        limit_cents = _cents(self.config.approval_limit)
        if payable_cents > limit_cents:
            return _err(
                "above_approval_limit",
                f"approved_amount {_money(payable_cents):.2f} exceeds the approval limit "
                f"{_money(limit_cents):.2f} of {self.config.approver_id}",
                "approved_amount",
            )
        if moment < _instant_key(sub.submitted_at):
            return _err(
                "invalid_timestamp",
                f"approved_at {approved_at} precedes the version's submission {sub.submitted_at}",
                "approved_at",
            )

        def mutate():
            approval_id = self._next_id("approval_seq", "APR-26-", self.config.approvals)
            predecessor_id = case.latest_approval_id
            approval = ApprovalDecision(
                approval_id=approval_id,
                vendor_bill_number=vendor_bill_number,
                period=period,
                reconciliation_version=reconciliation_version,
                approved_amount=_money(payable_cents),
                original_bill_total=_money(_cents(sub.original_bill_total)),
                amount_withheld=_money(withheld_cents),
                withhold_reason_code=withhold_reason_code,
                currency="USD",
                due_date=sub.due_date,
                status="active",
                approved_at=moment.astimezone(timezone.utc).isoformat(),
                approved_at_local=moment.astimezone(_LA_TZ).isoformat(),
                approved_by=self.config.approver_id,
                exception_summary=[
                    ExceptionSummaryItem(exception_code=row.exception_code, disposition=row.disposition)
                    for row in self._version_rows(sub)
                ],
                note=note,
            )
            self.config.approvals[approval_id] = approval
            previous_status = case.status
            sub.review_status = "approved"
            case.status = "approved"
            case.active_approval_id = approval_id
            case.latest_approval_id = approval_id
            case.status_changed_at = self._now()
            retired = None
            if predecessor_id:
                predecessor = self.config.approvals.get(predecessor_id)
                if predecessor is not None:
                    if predecessor.status == "active":
                        predecessor.status = "superseded"
                        predecessor.superseded_at = self._now()
                        predecessor.supersede_reason_code = "superseded_by_reapproval"
                    predecessor.superseded_by = approval_id
                    retired = predecessor_id
            self._log(
                vendor_bill_number,
                period,
                "approved",
                self.config.approver_id,
                version=reconciliation_version,
                approval_id=approval_id,
                reason_code=withhold_reason_code,
                changed_fields={"status": {"before": previous_status, "after": "approved"}},
                note=note,
            )
            if retired:
                self._log(
                    vendor_bill_number,
                    period,
                    "approval_superseded",
                    self.config.approver_id,
                    version=reconciliation_version,
                    approval_id=retired,
                    changed_fields={"superseded_by": {"before": None, "after": approval_id}},
                    note=f"Replaced by {approval_id}",
                )
            return {
                "approval": self._approval_public(approval),
                "case": self._case_public(case),
                "version_review_status": sub.review_status,
                "superseded_approval": retired,
            }

        return self._run(mutate)

    @tool
    def reopen_reconciliation(
        self,
        vendor_bill_number: str,
        period: str,
        reopen_reason_code: str,
        evidence_reference: str,
        note: str,
    ) -> dict:
        """Retire a standing approval so settlement is held until the next version is approved.

        Only an approved case with an active approval can be reopened. The standing approval is
        marked superseded with the reopen reason and keeps the case's latest_approval_id; the case
        becomes reopened with no active approval, and only a version recorded at or after this
        instant can be approved next.

        Args:
            vendor_bill_number: Supplier bill number of the approved case, e.g. NW-4471.
            period: Period YYYY-MM of the case, e.g. 2026-07.
            reopen_reason_code: new_credit_note, partial_delivery_notice, receipt_correction,
                ledger_correction, approval_error or bill_voided_in_ledger.
            evidence_reference: The document that invalidates the approval, e.g. credit CN-124 or
                receipt RC-2026-07-0402; recorded in the audit trail.
            note: What changed and why the approval no longer holds.

        Returns:
            A dict with case (status reopened, active approval cleared, latest kept),
            superseded_approval (with superseded_at, reason and approval_stands false),
            reapproval_required true and the two events appended.
        """
        if reopen_reason_code not in REOPEN_REASON_CODES:
            return _err(
                "invalid_reason_code",
                "reopen_reason_code must be one of " + ", ".join(REOPEN_REASON_CODES),
                "reopen_reason_code",
            )
        if not isinstance(evidence_reference, str) or not evidence_reference.strip():
            return _err(
                "missing_field",
                "evidence_reference is required to reopen: cite the credit, delivery notice, receipt "
                "or ledger correction",
                "evidence_reference",
            )
        if not isinstance(note, str) or not note.strip():
            return _err("missing_field", "note is required when reopening a reconciliation", "note")
        case = self._case(vendor_bill_number, period)
        if case is None:
            return _err(
                "case_not_found",
                f"No reconciliation case for {vendor_bill_number} / {period}",
                "vendor_bill_number",
            )
        if case.status != "approved" or not case.active_approval_id:
            return _err(
                "not_approved",
                f"Case {vendor_bill_number} / {period} is {case.status}, not approved, so there is no "
                "approval to reopen",
                "vendor_bill_number",
            )
        approval = self.config.approvals.get(case.active_approval_id)
        if approval is None:
            return _err(
                "approval_not_found",
                f"Active approval {case.active_approval_id} is missing",
                "vendor_bill_number",
            )

        def mutate():
            approval.status = "superseded"
            approval.superseded_at = self._now()
            approval.supersede_reason_code = reopen_reason_code
            approval.superseded_by = None
            case.status = "reopened"
            case.active_approval_id = None
            case.last_reopened_at = self._now()
            case.status_changed_at = self._now()
            reopened_event = self._log(
                vendor_bill_number,
                period,
                "reopened",
                self.config.approver_id,
                version=case.current_version,
                approval_id=approval.approval_id,
                reason_code=reopen_reason_code,
                changed_fields={"status": {"before": "approved", "after": "reopened"}},
                evidence_reference=evidence_reference.strip(),
                note=note.strip(),
            )
            superseded_event = self._log(
                vendor_bill_number,
                period,
                "approval_superseded",
                self.config.approver_id,
                version=approval.reconciliation_version,
                approval_id=approval.approval_id,
                reason_code=reopen_reason_code,
                changed_fields={"status": {"before": "active", "after": "superseded"}},
                evidence_reference=evidence_reference.strip(),
                note=note.strip(),
            )
            return {
                "case": self._case_public(case),
                "superseded_approval": self._approval_brief(approval),
                "reapproval_required": True,
                "events": [self._event_public(reopened_event), self._event_public(superseded_event)],
            }

        return self._run(mutate)

    @tool
    def close_reconciliation(
        self,
        vendor_bill_number: str,
        period: str,
        close_reason_code: str,
        note: str,
    ) -> dict:
        """Close a case for good, superseding any active approval so nothing can be released.

        Closing is terminal: the case, its versions, exceptions and approvals stay readable but
        accept no submission, disposition, return, approval or reopen, and the same bill number and
        period cannot be revived.

        Args:
            vendor_bill_number: Supplier bill number of the case to close, e.g. NW-4318.
            period: Period YYYY-MM of the case, e.g. 2026-06.
            close_reason_code: bill_voided_in_ledger, duplicate_submission, no_liability or
                superseded_by_new_bill.
            note: Why the case is closed for good; recorded on the case and the audit trail.

        Returns:
            A dict with case (status closed and its reason code), superseded_approval (id or null),
            versions with their final review statuses and the closed event.
        """
        if close_reason_code not in CLOSE_REASON_CODES:
            return _err(
                "invalid_reason_code",
                "close_reason_code must be one of " + ", ".join(CLOSE_REASON_CODES),
                "close_reason_code",
            )
        if not isinstance(note, str) or not note.strip():
            return _err("missing_field", "note is required when closing a case", "note")
        case = self._case(vendor_bill_number, period)
        if case is None:
            return _err(
                "case_not_found",
                f"No reconciliation case for {vendor_bill_number} / {period}",
                "vendor_bill_number",
            )
        if case.status == "closed":
            return _err(
                "already_closed",
                f"Case {vendor_bill_number} / {period} is already closed",
                "vendor_bill_number",
            )

        def mutate():
            previous_status = case.status
            retired = None
            if case.active_approval_id:
                approval = self.config.approvals.get(case.active_approval_id)
                if approval is not None:
                    approval.status = "superseded"
                    approval.superseded_at = self._now()
                    approval.supersede_reason_code = close_reason_code
                    approval.superseded_by = None
                    retired = approval.approval_id
            current = self._current_version(case)
            if current.review_status == "pending_review":
                current.review_status = "closed"
            case.status = "closed"
            case.active_approval_id = None
            case.closed_reason_code = close_reason_code
            case.close_note = note.strip()
            case.status_changed_at = self._now()
            event = self._log(
                vendor_bill_number,
                period,
                "closed",
                self.config.approver_id,
                version=case.current_version,
                approval_id=retired,
                reason_code=close_reason_code,
                changed_fields={"status": {"before": previous_status, "after": "closed"}},
                note=note.strip(),
            )
            if retired:
                self._log(
                    vendor_bill_number,
                    period,
                    "approval_superseded",
                    self.config.approver_id,
                    version=current.reconciliation_version,
                    approval_id=retired,
                    reason_code=close_reason_code,
                    changed_fields={"status": {"before": "active", "after": "superseded"}},
                    note=note.strip(),
                )
            return {
                "case": self._case_public(case),
                "superseded_approval": retired,
                "versions": [
                    {
                        "reconciliation_version": sub.reconciliation_version,
                        "review_status": sub.review_status,
                    }
                    for sub in self._versions(vendor_bill_number, period)
                ],
                "event": self._event_public(event),
            }

        return self._run(mutate)

    @tool
    def get_approval(self, approval_id: str) -> dict:
        """Read one approval by id with its supersession chain and standing.

        Args:
            approval_id: Identifier from approve_reconciliation or list_approvals, e.g. APR-26-0007.

        Returns:
            A dict with approval (amounts, currency, due date, status, supersession fields),
            approval_stands (true only while active, its case approved and its version current),
            case_status, covered_version_current and case_approvals newest first.
        """
        if not isinstance(approval_id, str) or not approval_id.strip():
            return _err("missing_field", "approval_id is required", "approval_id")
        approval = self.config.approvals.get(approval_id)
        if approval is None:
            return _err("approval_not_found", f"No approval {approval_id}", "approval_id")
        case = self._case(approval.vendor_bill_number, approval.period)
        siblings = [
            other for other in self.config.approvals.values()
            if other.vendor_bill_number == approval.vendor_bill_number and other.period == approval.period
        ]
        siblings.sort(key=lambda other: _instant_key(other.approved_at), reverse=True)
        return {
            "approval": self._approval_public(approval),
            "approval_stands": self._approval_stands(approval),
            "case_status": case.status if case else None,
            "covered_version_current": bool(
                case is not None and case.current_version == approval.reconciliation_version
            ),
            "case_approvals": [self._approval_brief(other) for other in siblings],
        }

    @tool
    def list_approvals(
        self,
        vendor_bill_number: Optional[str] = None,
        period: Optional[str] = None,
        status: Optional[str] = None,
        approved_from: Optional[str] = None,
        approved_to: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List issued approvals newest first, with the derived standing flag on each row.

        Args:
            vendor_bill_number: Restrict to one supplier bill number, e.g. NW-4471.
            period: Restrict to one period YYYY-MM.
            status: active or superseded; omit for both.
            approved_from: Inclusive lower bound on the Pacific calendar date of approval, YYYY-MM-DD.
            approved_to: Inclusive upper bound on that date, YYYY-MM-DD.
            page: 1-based page number, default 1.
            page_size: Rows per page, 1-100, default 20.

        Returns:
            A dict with items (approval_id, covered version, amounts, due date, status,
            approval_stands, superseded_by) and pagination (page, page_size, total_items,
            total_pages).
        """
        if status is not None and status not in APPROVAL_STATUSES:
            return _err("invalid_filter", "status must be active or superseded", "status")
        if period is not None:
            try:
                self._validate_period(period)
            except _Refusal as exc:
                return exc.payload
        bounds = {}
        for field, value in (("approved_from", approved_from), ("approved_to", approved_to)):
            if value is None:
                continue
            parsed = _parse_date(value)
            if parsed is None:
                return _err("invalid_filter", f"{field} must be a calendar date YYYY-MM-DD", field)
            bounds[field] = parsed
        if "approved_from" in bounds and "approved_to" in bounds \
                and bounds["approved_from"] > bounds["approved_to"]:
            return _err("invalid_filter", "approved_from must not be after approved_to", "approved_from")
        try:
            self._validate_page(page, page_size)
        except _Refusal as exc:
            return exc.payload
        rows = []
        for approval in self.config.approvals.values():
            if vendor_bill_number is not None and approval.vendor_bill_number != vendor_bill_number:
                continue
            if period is not None and approval.period != period:
                continue
            if status is not None and approval.status != status:
                continue
            day = _local_date(approval.approved_at)
            if "approved_from" in bounds and (day is None or day < bounds["approved_from"]):
                continue
            if "approved_to" in bounds and (day is None or day > bounds["approved_to"]):
                continue
            rows.append(approval)
        rows.sort(key=lambda approval: (_instant_key(approval.approved_at), approval.approval_id), reverse=True)
        items = [self._approval_brief(approval) for approval in rows]
        page_items, pagination = _paginate(items, page, page_size)
        return {"items": page_items, "pagination": pagination}

    @tool
    def list_review_events(
        self,
        vendor_bill_number: Optional[str] = None,
        period: Optional[str] = None,
        approval_id: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Read the append-only audit trail for one case or one approval, oldest first.

        Exactly one selector is required: a vendor bill number together with its period, or an
        approval id. Both or neither is refused.

        Args:
            vendor_bill_number: Supplier bill number to scope the history, e.g. NW-4471; requires
                period.
            period: Period YYYY-MM used with vendor_bill_number.
            approval_id: Approval identifier to scope the history to one sign-off, e.g. APR-26-0007.
            page: 1-based page number, default 1.
            page_size: Rows per page, 1-100, default 20.

        Returns:
            A dict with scope (bill, period, approval id and the case status for a case scope) and
            items of events with actor, reason code, evidence reference and changed fields, plus
            pagination (page, page_size, total_items, total_pages).
        """
        case_scoped = vendor_bill_number is not None or period is not None
        if approval_id is not None and case_scoped:
            return _err(
                "invalid_scope",
                "Supply either vendor_bill_number with period, or approval_id, not both",
                "approval_id",
            )
        if approval_id is None and not (vendor_bill_number is not None and period is not None):
            return _err(
                "invalid_scope",
                "Supply either vendor_bill_number with period, or approval_id",
                "approval_id",
            )
        try:
            self._validate_page(page, page_size)
        except _Refusal as exc:
            return exc.payload
        if approval_id is not None:
            approval = self.config.approvals.get(approval_id)
            if approval is None:
                return _err("approval_not_found", f"No approval {approval_id}", "approval_id")
            case = self._case(approval.vendor_bill_number, approval.period)
            scope = {
                "vendor_bill_number": approval.vendor_bill_number,
                "period": approval.period,
                "approval_id": approval_id,
                "case_status": case.status if case else None,
            }
            rows = [
                event for event in self.config.events.values()
                if event.approval_id == approval_id
            ]
        else:
            if not isinstance(period, str) or not _PERIOD_RE.match(period):
                return _err("invalid_period", "period must be a calendar month in YYYY-MM form", "period")
            case = self._case(vendor_bill_number, period)
            if case is None:
                return _err(
                    "case_not_found",
                    f"No reconciliation case for {vendor_bill_number} / {period}",
                    "vendor_bill_number",
                )
            scope = {
                "vendor_bill_number": vendor_bill_number,
                "period": period,
                "approval_id": None,
                "case_status": case.status,
            }
            rows = [
                event for event in self.config.events.values()
                if event.vendor_bill_number == vendor_bill_number and event.period == period
            ]
        rows.sort(key=lambda event: _event_order_key(event))
        items = [self._event_public(event) for event in rows]
        page_items, pagination = _paginate(items, page, page_size)
        return {"scope": scope, "items": page_items, "pagination": pagination}


TOOL_CLASS = ApprovalDesk
