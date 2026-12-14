"""VendorPortal — supplier-facing submission channel for a Riverton, Oregon AP office.

The AP intake clerk records supplier bills, credit notes and delivery notices under
the supplier's own bill number and calendar-month accounting period, corrects,
supersedes, withdraws or marks duplicate arrivals, and attaches scans. This member
never approves, applies a credit or pays.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:
    PACIFIC = ZoneInfo("America/Los_Angeles")
except Exception:  # tzdata may be unavailable in a minimal runtime
    PACIFIC = timezone(timedelta(hours=-7), "PDT")
UTC = timezone.utc
ACTOR = "AP intake clerk"

DOCUMENT_TYPES = ["bill", "credit_note", "delivery_notice"]
SOURCE_CHANNELS = ["portal_upload", "email_attachment", "supplier_api", "paper_scan"]
SUBMISSION_STATUSES = ["draft", "recorded", "superseded", "withdrawn", "duplicate"]
UNITS_OF_MEASURE = ["EA", "CS", "PK", "KG", "LB"]
CONDITION_CODES = ["good", "short", "damaged", "not_delivered"]
CREDIT_REASON_CODES = [
    "short_shipment",
    "damaged_in_transit",
    "pricing_error",
    "return",
    "duplicate_charge",
]
CORRECTION_REASON_CODES = [
    "miskeyed_bill_number",
    "wrong_period",
    "transposed_quantity",
    "wrong_unit_price",
    "wrong_unit",
    "wrong_bill_line",
    "supplier_reissued",
    "supplier_retracted",
    "duplicate_arrival",
]
FILE_CATEGORIES = ["invoice", "credit_note", "delivery_note", "statement", "other"]
CREDIT_STATUS_STATEMENTS = ["unapplied", "applied", "not_stated"]
BILL_NUMBER_CHARS = set(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-_/"
)
CENT = Decimal("0.01")
OPENING_INSTANT = "2026-07-20T14:00:00Z"


# --------------------------------------------------------------------------- #
# Schema
# --------------------------------------------------------------------------- #
class Supplier(BaseModel):
    supplier_reference: str
    supplier_account_number: str
    display_name: str
    company_name: str
    primary_email: str
    currency: Literal["USD"] = "USD"
    term_name: Literal["Net 30"] = "Net 30"
    term_days: int = 30
    active: bool = True


class BillSubmissionLine(BaseModel):
    line_number: int = Field(ge=1)
    supplier_line_reference: Optional[str] = None
    sku: Optional[str] = None
    description: str
    quantity: float = Field(gt=0)
    ordered_quantity: Optional[float] = None
    unit_of_measure: Literal["EA", "CS", "PK", "KG", "LB"]
    unit_price: float = Field(ge=0)
    amount: float = Field(ge=0)
    note: Optional[str] = None


class CreditNoteLine(BaseModel):
    line_number: int = Field(ge=1)
    description: str
    quantity: float = Field(gt=0)
    unit_of_measure: Literal["EA", "CS", "PK", "KG", "LB"]
    unit_price: float = Field(ge=0)
    amount: float = Field(ge=0)
    credit_reason_code: Literal[
        "short_shipment",
        "damaged_in_transit",
        "pricing_error",
        "return",
        "duplicate_charge",
    ]
    related_bill_line_number: Optional[int] = None
    note: Optional[str] = None


class DeliveryNoticeLine(BaseModel):
    line_number: int = Field(ge=1)
    bill_line_number: Optional[int] = None
    description: str
    sku: Optional[str] = None
    ordered_quantity: Optional[float] = None
    delivered_quantity: float = Field(ge=0)
    unit_of_measure: Literal["EA", "CS", "PK", "KG", "LB"]
    condition_code: Literal["good", "short", "damaged", "not_delivered"]
    excess_flagged: bool = False
    note: Optional[str] = None


class Submission(BaseModel):
    submission_reference: str
    document_type: Literal["bill", "credit_note", "delivery_notice"]
    supplier_reference: str
    vendor_bill_number: Optional[str] = None
    applies_to_vendor_bill_number: Optional[str] = None
    period: Optional[str] = None
    supplier_document_number: Optional[str] = None
    document_date: Optional[str] = None
    due_date: Optional[str] = None
    received_at: str
    source_channel: Optional[
        Literal["portal_upload", "email_attachment", "supplier_api", "paper_scan"]
    ] = None
    currency: Literal["USD"] = "USD"
    status: Literal["draft", "recorded", "superseded", "withdrawn", "duplicate"] = (
        "draft"
    )
    revision: int = Field(default=1, ge=1)
    supersedes_submission_reference: Optional[str] = None
    superseded_by_submission_reference: Optional[str] = None
    duplicate_of_submission_reference: Optional[str] = None
    stated_total: Optional[float] = None
    stated_credit_status: Literal["unapplied", "applied", "not_stated"] = "not_stated"
    referenced_credit_numbers: List[str] = Field(default_factory=list)
    referenced_delivery_notice_numbers: List[str] = Field(default_factory=list)
    bill_lines: List[BillSubmissionLine] = Field(default_factory=list)
    credit_lines: List[CreditNoteLine] = Field(default_factory=list)
    delivery_lines: List[DeliveryNoticeLine] = Field(default_factory=list)
    note: Optional[str] = None
    recorded_by: str = ACTOR
    created_at: str
    updated_at: str


class SubmissionFile(BaseModel):
    file_reference: str
    submission_reference: str
    file_version: int = Field(ge=1)
    file_name: str
    content_type: str
    size_bytes: int = Field(gt=0)
    checksum_sha256: str
    category: Literal["invoice", "credit_note", "delivery_note", "statement", "other"]
    status: Literal["stored"] = "stored"
    note: Optional[str] = None
    uploaded_at: str


class SubmissionEvent(BaseModel):
    event_id: str
    submission_reference: str
    vendor_bill_number: Optional[str] = None
    period: Optional[str] = None
    event_type: Literal[
        "draft_saved",
        "draft_discarded",
        "recorded",
        "file_attached",
        "header_corrected",
        "line_corrected",
        "delivery_notice_corrected",
        "superseded",
        "withdrawn",
        "duplicate_marked",
    ]
    field_name: Optional[str] = None
    previous_value: Optional[str] = None
    new_value: Optional[str] = None
    reason_code: Optional[str] = None
    note: Optional[str] = None
    actor: str = ACTOR
    occurred_at: str
    occurred_at_local: str


class MainModel(BaseModel):
    current_time: str = OPENING_INSTANT
    submission_seq: int = 3
    file_seq: int = 3
    event_seq: int = 4
    suppliers: Dict[str, Supplier] = Field(default_factory=lambda: _seed_suppliers())
    submissions: Dict[str, Submission] = Field(
        default_factory=lambda: _seed_submissions()
    )
    files: Dict[str, SubmissionFile] = Field(default_factory=lambda: _seed_files())
    events: Dict[str, SubmissionEvent] = Field(default_factory=lambda: _seed_events())


DATABASE_SCHEMA = [
    Supplier,
    BillSubmissionLine,
    CreditNoteLine,
    DeliveryNoticeLine,
    Submission,
    SubmissionFile,
    SubmissionEvent,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/suppliers",
        "/submissions",
        "/files",
        "/events",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/submission_seq",
        "/file_seq",
        "/event_seq",
        "/submissions/*/submission_reference",
        "/files/*/file_reference",
        "/events/*/event_id",
    ],
    "collections": {
        "/suppliers": {"key": "supplier_reference"},
        "/submissions": {"key": "submission_reference", "counter": "/submission_seq"},
        "/files": {"key": "file_reference", "counter": "/file_seq"},
        "/events": {"key": "event_id", "counter": "/event_seq"},
    },
}


# --------------------------------------------------------------------------- #
# Small pure helpers
# --------------------------------------------------------------------------- #
def _parse_instant(value: str) -> Optional[datetime]:
    """Parse an ISO-8601 instant into an aware UTC datetime, or None."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _format_utc(moment: datetime) -> str:
    text = moment.astimezone(UTC).isoformat(timespec="seconds")
    return text.replace("+00:00", "Z")


def _parse_iso_date(value: str) -> Optional[date]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        return None
    if parsed.isoformat() != text:
        return None
    return parsed


def _parse_period(value: str) -> Optional[str]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if len(text) != 7 or text[4] != "-":
        return None
    if not (text[:4].isdigit() and text[5:].isdigit()):
        return None
    month = int(text[5:])
    if month < 1 or month > 12:
        return None
    return text


def _period_of(document_date: str) -> Optional[str]:
    parsed = _parse_iso_date(document_date)
    if parsed is None:
        return None
    return "%04d-%02d" % (parsed.year, parsed.month)


def _pacific_date(moment: datetime) -> date:
    return moment.astimezone(PACIFIC).date()


def _local_rendering(utc_instant: str) -> Optional[str]:
    moment = _parse_instant(utc_instant)
    if moment is None:
        return None
    return moment.astimezone(PACIFIC).isoformat(timespec="seconds")


def _money(value: float) -> float:
    return float(Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP))


def _line_amount(quantity: float, unit_price: float) -> float:
    product = Decimal(str(quantity)) * Decimal(str(unit_price))
    return float(product.quantize(CENT, rounding=ROUND_HALF_UP))


def _valid_bill_number(value: str) -> bool:
    if not isinstance(value, str):
        return False
    if len(value) < 2 or len(value) > 30:
        return False
    return all(ch in BILL_NUMBER_CHARS for ch in value)


def _refuse(code: str, message: str, field_name: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field_name is not None:
        error["field"] = field_name
    return {"error": error}


def _decimal_or_none(value: float) -> Optional[Decimal]:
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not parsed.is_finite():
        return None
    return parsed


def _num_or_none(value):
    """Return a finite float from an int/float argument, else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return float(value)
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return None
        return value
    return None


def _is_number(value) -> bool:
    return _num_or_none(value) is not None


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _within_places(value: float, places: int) -> bool:
    try:
        exponent = Decimal(str(value)).as_tuple().exponent
    except (InvalidOperation, ValueError):
        return False
    if not isinstance(exponent, int):
        return True
    return exponent >= -places


def _dedupe(values: List[str]) -> List[str]:
    seen: List[str] = []
    for value in values:
        if value not in seen:
            seen.append(value)
    return seen


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #
class VendorPortal:
    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- time -------------------------------------------------------------- #
    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        return parsed if parsed is not None else _parse_instant(OPENING_INSTANT)

    def _now_utc(self) -> str:
        return _format_utc(self._now())

    def _now_local(self) -> str:
        return self._now().astimezone(PACIFIC).isoformat(timespec="seconds")

    # -- ids --------------------------------------------------------------- #
    def _next_submission_ref(self) -> str:
        while True:
            self.config.submission_seq += 1
            candidate = "SUB-%06d" % (100 + self.config.submission_seq)
            if candidate not in self.config.submissions:
                return candidate

    def _next_file_ref(self) -> str:
        while True:
            self.config.file_seq += 1
            candidate = "FILE-%06d" % (300 + self.config.file_seq)
            if candidate not in self.config.files:
                return candidate

    def _next_event_ref(self) -> str:
        while True:
            self.config.event_seq += 1
            candidate = "EVT-%07d" % (900 + self.config.event_seq)
            if candidate not in self.config.events:
                return candidate

    # -- events ------------------------------------------------------------ #
    def _append_event(
        self,
        submission_reference: str,
        event_type: str,
        vendor_bill_number: Optional[str] = None,
        period: Optional[str] = None,
        field_name: Optional[str] = None,
        previous_value: Optional[str] = None,
        new_value: Optional[str] = None,
        reason_code: Optional[str] = None,
        note: Optional[str] = None,
    ) -> SubmissionEvent:
        instant = self._now_utc()
        event = SubmissionEvent(
            event_id=self._next_event_ref(),
            submission_reference=submission_reference,
            vendor_bill_number=vendor_bill_number,
            period=period,
            event_type=event_type,
            field_name=field_name,
            previous_value=previous_value,
            new_value=new_value,
            reason_code=reason_code,
            note=note,
            occurred_at=instant,
            occurred_at_local=_local_rendering(instant) or instant,
        )
        self.config.events[event.event_id] = event
        return event

    # -- supplier helpers -------------------------------------------------- #
    def _supplier(self, reference) -> Optional[Supplier]:
        if not isinstance(reference, str):
            return None
        return self.config.suppliers.get(reference)

    def _supplier_public(self, reference: str) -> dict:
        supplier = self.config.suppliers.get(reference)
        if supplier is None:
            return {
                "supplier_reference": reference,
                "display_name": None,
                "supplier_account_number": None,
                "term_name": None,
                "currency": "USD",
            }
        return {
            "supplier_reference": supplier.supplier_reference,
            "display_name": supplier.display_name,
            "supplier_account_number": supplier.supplier_account_number,
            "company_name": supplier.company_name,
            "term_name": supplier.term_name,
            "currency": supplier.currency,
        }

    # -- line helpers ------------------------------------------------------ #
    def _lines_of(self, submission: Submission) -> list:
        if submission.document_type == "bill":
            return submission.bill_lines
        if submission.document_type == "credit_note":
            return submission.credit_lines
        return submission.delivery_lines

    def _line_total(self, submission: Submission) -> float:
        total = Decimal("0")
        for line in self._lines_of(submission):
            total += Decimal(str(line.amount))
        return float(total.quantize(CENT, rounding=ROUND_HALF_UP))

    def _total_mismatch(self, submission: Submission) -> bool:
        if submission.stated_total is None:
            return False
        stated = Decimal(str(submission.stated_total)).quantize(
            CENT, rounding=ROUND_HALF_UP
        )
        return stated != Decimal(str(self._line_total(submission)))

    def _bill_number_key(self, submission: Submission) -> Optional[str]:
        if submission.document_type == "delivery_notice":
            return submission.vendor_bill_number
        return submission.vendor_bill_number

    def _find_recorded_bill(
        self, supplier_reference: str, vendor_bill_number: str, period: str
    ) -> Optional[Submission]:
        for submission in self.config.submissions.values():
            if (
                submission.document_type == "bill"
                and submission.status == "recorded"
                and submission.supplier_reference == supplier_reference
                and submission.vendor_bill_number == vendor_bill_number
                and submission.period == period
            ):
                return submission
        return None

    def _unlinked_bill(self, submission: Submission) -> bool:
        if submission.document_type != "credit_note":
            return False
        target = submission.applies_to_vendor_bill_number
        if not target:
            return True
        for candidate in self.config.submissions.values():
            if (
                candidate.document_type == "bill"
                and candidate.status == "recorded"
                and candidate.supplier_reference == submission.supplier_reference
                and candidate.period == submission.period
                and candidate.vendor_bill_number == target
            ):
                return False
        return True

    def _business_key(self, submission: Submission) -> Optional[str]:
        if submission.document_type == "delivery_notice":
            return submission.supplier_document_number
        return submission.vendor_bill_number

    def _duplicate_candidate(self, submission: Submission) -> bool:
        """True when an earlier recorded arrival holds the same business key."""
        if submission.status != "recorded":
            return False
        key = self._business_key(submission)
        if not key:
            return False
        for other in self.config.submissions.values():
            if other.submission_reference == submission.submission_reference:
                continue
            if other.status != "recorded":
                continue
            if other.supplier_reference != submission.supplier_reference:
                continue
            if other.document_type != submission.document_type:
                continue
            if self._business_key(other) != key:
                continue
            if other.period != submission.period:
                continue
            if other.created_at < submission.created_at:
                return True
            if other.created_at == submission.created_at and (
                other.submission_reference < submission.submission_reference
            ):
                return True
        return False

    def _upstream_fact(self, supplier_reference: str, key: str, period: str):
        best = None
        for submission in self.config.submissions.values():
            if submission.status != "recorded":
                continue
            if submission.supplier_reference != supplier_reference:
                continue
            if submission.period != period:
                continue
            if self._business_key(submission) != key:
                continue
            if best is None or submission.created_at < best.created_at:
                best = submission
        return best

    # -- serializers ------------------------------------------------------- #
    def _excess_flagged(self, line) -> bool:
        if line.ordered_quantity is None:
            return False
        return line.delivered_quantity > line.ordered_quantity

    def _line_public(self, submission: Submission, line) -> dict:
        if submission.document_type == "bill":
            return {
                "line_number": line.line_number,
                "supplier_line_reference": line.supplier_line_reference,
                "sku": line.sku,
                "description": line.description,
                "quantity": line.quantity,
                "ordered_quantity": line.ordered_quantity,
                "unit_of_measure": line.unit_of_measure,
                "unit_price": line.unit_price,
                "amount": line.amount,
                "note": line.note,
            }
        if submission.document_type == "credit_note":
            return {
                "line_number": line.line_number,
                "description": line.description,
                "quantity": line.quantity,
                "unit_of_measure": line.unit_of_measure,
                "unit_price": line.unit_price,
                "amount": line.amount,
                "credit_reason_code": line.credit_reason_code,
                "related_bill_line_number": line.related_bill_line_number,
                "note": line.note,
            }
        return {
            "line_number": line.line_number,
            "bill_line_number": line.bill_line_number,
            "description": line.description,
            "sku": line.sku,
            "ordered_quantity": line.ordered_quantity,
            "delivered_quantity": line.delivered_quantity,
            "unit_of_measure": line.unit_of_measure,
            "condition_code": line.condition_code,
            "excess_flagged": self._excess_flagged(line),
            "note": line.note,
        }

    def _lines_public(self, submission: Submission) -> List[dict]:
        rows = sorted(self._lines_of(submission), key=lambda row: row.line_number)
        return [self._line_public(submission, row) for row in rows]

    def _file_public(self, row: SubmissionFile) -> dict:
        return {
            "file_reference": row.file_reference,
            "submission_reference": row.submission_reference,
            "file_version": row.file_version,
            "file_name": row.file_name,
            "content_type": row.content_type,
            "size_bytes": row.size_bytes,
            "checksum_sha256": row.checksum_sha256,
            "category": row.category,
            "status": row.status,
            "note": row.note,
            "uploaded_at": row.uploaded_at,
        }

    def _files_of(self, submission_reference: str) -> List[SubmissionFile]:
        rows = [
            row
            for row in self.config.files.values()
            if row.submission_reference == submission_reference
        ]
        rows.sort(key=lambda row: (row.file_version, row.file_reference))
        return rows

    def _event_public(self, row: SubmissionEvent) -> dict:
        return {
            "event_id": row.event_id,
            "submission_reference": row.submission_reference,
            "vendor_bill_number": row.vendor_bill_number,
            "period": row.period,
            "event_type": row.event_type,
            "field_name": row.field_name,
            "previous_value": row.previous_value,
            "new_value": row.new_value,
            "reason_code": row.reason_code,
            "note": row.note,
            "actor": row.actor,
            "occurred_at": row.occurred_at,
            "occurred_at_local": row.occurred_at_local,
        }

    def _submission_public(self, submission: Submission) -> dict:
        data = {
            "submission_reference": submission.submission_reference,
            "document_type": submission.document_type,
            "status": submission.status,
            "revision": submission.revision,
            "duplicate_candidate": self._duplicate_candidate(submission),
            "supplier": self._supplier_public(submission.supplier_reference),
            "vendor_bill_number": submission.vendor_bill_number,
            "applies_to_vendor_bill_number": (
                submission.applies_to_vendor_bill_number
            ),
            "period": submission.period,
            "supplier_document_number": submission.supplier_document_number,
            "document_date": submission.document_date,
            "due_date": submission.due_date,
            "received_at": submission.received_at,
            "received_at_local": _local_rendering(submission.received_at),
            "source_channel": submission.source_channel,
            "currency": submission.currency,
            "stated_total": submission.stated_total,
            "supersedes_submission_reference": (
                submission.supersedes_submission_reference
            ),
            "superseded_by_submission_reference": (
                submission.superseded_by_submission_reference
            ),
            "duplicate_of_submission_reference": (
                submission.duplicate_of_submission_reference
            ),
            "note": submission.note,
            "recorded_by": submission.recorded_by,
            "created_at": submission.created_at,
            "updated_at": submission.updated_at,
            "files": [
                self._file_public(row)
                for row in self._files_of(submission.submission_reference)
            ],
            "lines": self._lines_public(submission),
            "line_count": len(self._lines_of(submission)),
        }
        if submission.document_type in ("bill", "credit_note"):
            data["line_total"] = self._line_total(submission)
            data["total_mismatch"] = self._total_mismatch(submission)
        if submission.document_type == "bill":
            data["referenced_credit_numbers"] = list(
                submission.referenced_credit_numbers
            )
            data["referenced_delivery_notice_numbers"] = list(
                submission.referenced_delivery_notice_numbers
            )
        if submission.document_type == "credit_note":
            data["stated_credit_status"] = submission.stated_credit_status
            data["unlinked_bill"] = self._unlinked_bill(submission)
        return data

    def _submission_summary(self, submission: Submission) -> dict:
        supplier = self.config.suppliers.get(submission.supplier_reference)
        return {
            "submission_reference": submission.submission_reference,
            "document_type": submission.document_type,
            "status": submission.status,
            "supplier_reference": submission.supplier_reference,
            "supplier_display_name": (
                supplier.display_name if supplier is not None else None
            ),
            "vendor_bill_number": submission.vendor_bill_number,
            "applies_to_vendor_bill_number": (
                submission.applies_to_vendor_bill_number
            ),
            "supplier_document_number": submission.supplier_document_number,
            "period": submission.period,
            "document_date": submission.document_date,
            "received_at": submission.received_at,
            "received_at_local": _local_rendering(submission.received_at),
            "stated_total": submission.stated_total,
            "line_total": (
                self._line_total(submission)
                if submission.document_type in ("bill", "credit_note")
                else None
            ),
            "total_mismatch": (
                self._total_mismatch(submission)
                if submission.document_type in ("bill", "credit_note")
                else False
            ),
            "revision": submission.revision,
            "duplicate_candidate": self._duplicate_candidate(submission),
        }

    # -- line building ----------------------------------------------------- #
    def _build_lines(
        self,
        doc_type: str,
        raw_lines,
        supplier_reference: str,
        vendor_bill_number: Optional[str],
        period: str,
    ):
        if not isinstance(raw_lines, list):
            return None, _refuse(
                "INVALID_LINES", "lines must be an array of line objects.", "lines"
            )
        if not raw_lines:
            return [], None
        numbers = []
        for index, item in enumerate(raw_lines):
            if not isinstance(item, dict):
                return None, _refuse(
                    "INVALID_LINES",
                    "lines[%d] must be an object." % index,
                    "lines[%d]" % index,
                )
            number = item.get("line_number")
            if not _is_int(number):
                return None, _refuse(
                    "INVALID_LINE_NUMBER",
                    "lines[%d].line_number must be an integer." % index,
                    "lines[%d].line_number" % index,
                )
            numbers.append(number)
        ordered = sorted(numbers)
        if ordered != list(range(1, len(numbers) + 1)):
            return None, _refuse(
                "DUPLICATE_LINES",
                "lines must be numbered contiguously from 1; got %s." % numbers,
                "lines",
            )
        by_number = {item.get("line_number"): item for item in raw_lines}
        built: List = []
        for number in ordered:
            item = by_number[number]
            label = "lines[%d]" % number
            if "amount" in item:
                return None, _refuse(
                    "AMOUNT_NOT_SUPPLIED",
                    "%s.amount is derived from quantity x unit_price and must not be supplied."
                    % label,
                    label + ".amount",
                )
            description = item.get("description")
            if not isinstance(description, str) or not description.strip():
                return None, _refuse(
                    "INVALID_DESCRIPTION",
                    "%s.description is required." % label,
                    label + ".description",
                )
            unit = item.get("unit_of_measure")
            if unit not in UNITS_OF_MEASURE:
                return None, _refuse(
                    "INVALID_UNIT",
                    "%s.unit_of_measure must be one of EA, CS, PK, KG, LB." % label,
                    label + ".unit_of_measure",
                )
            note_value = item.get("note")
            if note_value is not None and not isinstance(note_value, str):
                return None, _refuse(
                    "INVALID_NOTE",
                    "%s.note must be text." % label,
                    label + ".note",
                )
            if doc_type == "delivery_notice":
                delivered = _num_or_none(item.get("delivered_quantity"))
                if delivered is None or delivered < 0:
                    return None, _refuse(
                        "INVALID_DELIVERED_QUANTITY",
                        "%s.delivered_quantity must be a number at least 0." % label,
                        label + ".delivered_quantity",
                    )
                ordered_quantity = item.get("ordered_quantity")
                if ordered_quantity is not None:
                    ordered_quantity = _num_or_none(ordered_quantity)
                    if ordered_quantity is None or ordered_quantity < 0:
                        return None, _refuse(
                            "INVALID_ORDERED_QUANTITY",
                            "%s.ordered_quantity must be a number at least 0."
                            % label,
                            label + ".ordered_quantity",
                        )
                condition = item.get("condition_code")
                if condition not in CONDITION_CODES:
                    return None, _refuse(
                        "INVALID_CONDITION_CODE",
                        "%s.condition_code must be one of good, short, damaged, not_delivered."
                        % label,
                        label + ".condition_code",
                    )
                sku = item.get("sku")
                if sku is not None and not isinstance(sku, str):
                    return None, _refuse(
                        "INVALID_SKU", "%s.sku must be text." % label, label + ".sku"
                    )
                bill_line_number = item.get("bill_line_number")
                if bill_line_number is not None:
                    if not _is_int(bill_line_number):
                        return None, _refuse(
                            "INVALID_BILL_LINE",
                            "%s.bill_line_number must be an integer." % label,
                            label + ".bill_line_number",
                        )
                    if not vendor_bill_number:
                        return None, _refuse(
                            "UNKNOWN_BILL_LINE",
                            "%s.bill_line_number needs the notice to name the "
                            "vendor_bill_number it maps to." % label,
                            label + ".bill_line_number",
                        )
                    bill = self._find_recorded_bill(
                        supplier_reference, vendor_bill_number, period
                    )
                    known = (
                        [row.line_number for row in bill.bill_lines]
                        if bill is not None
                        else []
                    )
                    if bill_line_number not in known:
                        return None, _refuse(
                            "UNKNOWN_BILL_LINE",
                            "bill_line_number %d does not exist on recorded bill "
                            "%s for period %s."
                            % (bill_line_number, vendor_bill_number, period),
                            label + ".bill_line_number",
                        )
                excess = (
                    ordered_quantity is not None and delivered > ordered_quantity
                )
                if excess and not (note_value and note_value.strip()):
                    return None, _refuse(
                        "EXCESS_REQUIRES_NOTE",
                        "%s.delivered_quantity %s exceeds ordered_quantity %s; supply "
                        "a note explaining the excess."
                        % (label, delivered, ordered_quantity),
                        label + ".note",
                    )
                built.append(
                    DeliveryNoticeLine(
                        line_number=number,
                        bill_line_number=bill_line_number,
                        description=description,
                        sku=sku,
                        ordered_quantity=ordered_quantity,
                        delivered_quantity=delivered,
                        unit_of_measure=unit,
                        condition_code=condition,
                        excess_flagged=excess,
                        note=note_value,
                    )
                )
                continue
            quantity = _num_or_none(item.get("quantity"))
            if quantity is None or quantity <= 0:
                return None, _refuse(
                    "INVALID_QUANTITY",
                    "%s.quantity must be a number greater than 0." % label,
                    label + ".quantity",
                )
            unit_price = _num_or_none(item.get("unit_price"))
            if unit_price is None or unit_price < 0:
                return None, _refuse(
                    "INVALID_UNIT_PRICE",
                    "%s.unit_price must be a number at least 0." % label,
                    label + ".unit_price",
                )
            if not _within_places(unit_price, 4):
                return None, _refuse(
                    "INVALID_UNIT_PRICE",
                    "%s.unit_price may carry at most 4 decimals." % label,
                    label + ".unit_price",
                )
            amount = _line_amount(quantity, unit_price)
            if doc_type == "credit_note":
                reason = item.get("credit_reason_code")
                if reason not in CREDIT_REASON_CODES:
                    return None, _refuse(
                        "INVALID_REASON_CODE",
                        "%s.credit_reason_code must be one of short_shipment, "
                        "damaged_in_transit, pricing_error, return, "
                        "duplicate_charge." % label,
                        label + ".credit_reason_code",
                    )
                related = item.get("related_bill_line_number")
                if related is not None and not _is_int(related):
                    return None, _refuse(
                        "INVALID_BILL_LINE",
                        "%s.related_bill_line_number must be an integer." % label,
                        label + ".related_bill_line_number",
                    )
                built.append(
                    CreditNoteLine(
                        line_number=number,
                        description=description,
                        quantity=quantity,
                        unit_of_measure=unit,
                        unit_price=unit_price,
                        amount=amount,
                        credit_reason_code=reason,
                        related_bill_line_number=related,
                        note=note_value,
                    )
                )
                continue
            ordered_quantity = item.get("ordered_quantity")
            if ordered_quantity is not None:
                ordered_quantity = _num_or_none(ordered_quantity)
                if ordered_quantity is None or ordered_quantity < 0:
                    return None, _refuse(
                        "INVALID_ORDERED_QUANTITY",
                        "%s.ordered_quantity must be a number at least 0." % label,
                        label + ".ordered_quantity",
                    )
            sku = item.get("sku")
            if sku is not None and not isinstance(sku, str):
                return None, _refuse(
                    "INVALID_SKU", "%s.sku must be text." % label, label + ".sku"
                )
            line_reference = item.get("supplier_line_reference")
            if line_reference is not None and not isinstance(line_reference, str):
                return None, _refuse(
                    "INVALID_LINE_REFERENCE",
                    "%s.supplier_line_reference must be text." % label,
                    label + ".supplier_line_reference",
                )
            built.append(
                BillSubmissionLine(
                    line_number=number,
                    supplier_line_reference=line_reference,
                    sku=sku,
                    description=description,
                    quantity=quantity,
                    ordered_quantity=ordered_quantity,
                    unit_of_measure=unit,
                    unit_price=unit_price,
                    amount=amount,
                    note=note_value,
                )
            )
        return built, None

    # -- header validation ------------------------------------------------- #
    def _header_values(
        self,
        doc_type: str,
        draft: Optional[Submission] = None,
        supplier_reference=None,
        vendor_bill_number=None,
        applies_to_vendor_bill_number=None,
        supplier_document_number=None,
        document_date=None,
        due_date=None,
        received_at=None,
        source_channel=None,
        currency=None,
        stated_total=None,
        note=None,
        stated_credit_status=None,
        strict: bool = True,
    ):
        """Merge draft values with supplied header values, then validate them."""

        def pick(supplied, attribute, default=None):
            if supplied is not None:
                return supplied
            if draft is not None:
                value = getattr(draft, attribute, None)
                if value is not None:
                    return value
            return default

        supplier_reference = pick(supplier_reference, "supplier_reference")
        if not isinstance(supplier_reference, str) or not supplier_reference.strip():
            return None, _refuse(
                "SUPPLIER_REQUIRED",
                "supplier_reference is required; use search_suppliers to find one.",
                "supplier_reference",
            )
        supplier = self._supplier(supplier_reference)
        if supplier is None:
            return None, _refuse(
                "SUPPLIER_NOT_FOUND",
                "Supplier %r is not in the supplier master; use search_suppliers to "
                "find an existing supplier_reference." % (supplier_reference,),
                "supplier_reference",
            )
        if not supplier.active:
            return None, _refuse(
                "SUPPLIER_INACTIVE",
                "Supplier %s is inactive and cannot receive new submissions."
                % supplier_reference,
                "supplier_reference",
            )

        vendor_bill_number = pick(vendor_bill_number, "vendor_bill_number")
        if doc_type in ("bill", "credit_note"):
            if not vendor_bill_number:
                return None, _refuse(
                    "BILL_NUMBER_REQUIRED",
                    "vendor_bill_number is required for a %s." % doc_type,
                    "vendor_bill_number",
                )
        if vendor_bill_number is not None:
            if not _valid_bill_number(vendor_bill_number):
                return None, _refuse(
                    "MALFORMED_BILL_NUMBER",
                    "vendor_bill_number %r must be 2-30 characters from letters, "
                    "digits, dot, dash, underscore or slash." % (vendor_bill_number,),
                    "vendor_bill_number",
                )

        applies_to = pick(
            applies_to_vendor_bill_number, "applies_to_vendor_bill_number"
        )
        if doc_type != "credit_note":
            if applies_to is not None:
                return None, _refuse(
                    "INVALID_FIELD_FOR_TYPE",
                    "applies_to_vendor_bill_number applies to credit notes only.",
                    "applies_to_vendor_bill_number",
                )
        else:
            if strict and not applies_to:
                return None, _refuse(
                    "APPLIES_TO_REQUIRED",
                    "applies_to_vendor_bill_number is required on a credit note; it "
                    "names the supplier bill the credit credits.",
                    "applies_to_vendor_bill_number",
                )
            if applies_to is not None and not _valid_bill_number(applies_to):
                return None, _refuse(
                    "MALFORMED_BILL_NUMBER",
                    "applies_to_vendor_bill_number %r must be 2-30 characters from "
                    "letters, digits, dot, dash, underscore or slash." % (applies_to,),
                    "applies_to_vendor_bill_number",
                )

        supplier_document_number = pick(
            supplier_document_number, "supplier_document_number"
        )
        if supplier_document_number is not None and not isinstance(
            supplier_document_number, str
        ):
            return None, _refuse(
                "INVALID_DOCUMENT_NUMBER",
                "supplier_document_number must be text.",
                "supplier_document_number",
            )
        if strict and doc_type == "delivery_notice" and not (
            supplier_document_number and supplier_document_number.strip()
        ):
            return None, _refuse(
                "DOCUMENT_NUMBER_REQUIRED",
                "supplier_document_number is required on a delivery notice; it is "
                "the notice's own number, e.g. DN-3312.",
                "supplier_document_number",
            )
        if not supplier_document_number and vendor_bill_number:
            supplier_document_number = vendor_bill_number

        now = self._now()
        received_raw = pick(received_at, "received_at")
        if received_raw is None:
            if strict:
                instant = now
            else:
                instant = now
        else:
            if not isinstance(received_raw, str):
                return None, _refuse(
                    "INVALID_RECEIVED_AT",
                    "received_at must be an ISO-8601 instant such as "
                    "2026-07-13T23:22:41Z.",
                    "received_at",
                )
            instant = _parse_instant(received_raw)
            if instant is None:
                return None, _refuse(
                    "INVALID_RECEIVED_AT",
                    "received_at %r is not a valid ISO-8601 instant." % (received_raw,),
                    "received_at",
                )
        if instant > now:
            return None, _refuse(
                "RECEIVED_AT_IN_FUTURE",
                "received_at %s is later than the current instant %s."
                % (_format_utc(instant), _format_utc(now)),
                "received_at",
            )

        document_date = pick(document_date, "document_date")
        if document_date is not None:
            if not isinstance(document_date, str) or _parse_iso_date(document_date) is None:
                return None, _refuse(
                    "INVALID_DOCUMENT_DATE",
                    "document_date %r must be a calendar date written YYYY-MM-DD."
                    % (document_date,),
                    "document_date",
                )
            if _parse_iso_date(document_date) > _pacific_date(instant):
                return None, _refuse(
                    "DOCUMENT_DATE_AFTER_RECEIPT",
                    "document_date %s is later than the Pacific date %s of "
                    "received_at."
                    % (document_date, _pacific_date(instant).isoformat()),
                    "document_date",
                )
        elif strict:
            return None, _refuse(
                "DOCUMENT_DATE_REQUIRED",
                "document_date is required as a YYYY-MM-DD calendar date.",
                "document_date",
            )

        due_date = pick(due_date, "due_date")
        if doc_type != "bill":
            if due_date is not None:
                return None, _refuse(
                    "INVALID_FIELD_FOR_TYPE",
                    "due_date applies to bills only.",
                    "due_date",
                )
        else:
            if due_date is None and document_date is not None:
                due_date = (
                    _parse_iso_date(document_date)
                    + timedelta(days=supplier.term_days)
                ).isoformat()
            if due_date is not None:
                if not isinstance(due_date, str) or _parse_iso_date(due_date) is None:
                    return None, _refuse(
                        "INVALID_DUE_DATE",
                        "due_date %r must be a calendar date written YYYY-MM-DD."
                        % (due_date,),
                        "due_date",
                    )
                if document_date is not None and _parse_iso_date(
                    due_date
                ) < _parse_iso_date(document_date):
                    return None, _refuse(
                        "DUE_DATE_BEFORE_DOCUMENT_DATE",
                        "due_date %s precedes document_date %s."
                        % (due_date, document_date),
                        "due_date",
                    )

        currency = pick(currency, "currency", "USD")
        if currency != "USD":
            return None, _refuse(
                "UNSUPPORTED_CURRENCY",
                "Only USD submissions can be recorded; got %r." % (currency,),
                "currency",
            )

        channel = pick(source_channel, "source_channel")
        if channel is None:
            if strict:
                return None, _refuse(
                    "SOURCE_CHANNEL_REQUIRED",
                    "source_channel is required.",
                    "source_channel",
                )
        elif channel not in SOURCE_CHANNELS:
            return None, _refuse(
                "INVALID_SOURCE_CHANNEL",
                "source_channel must be one of portal_upload, email_attachment, "
                "supplier_api, paper_scan.",
                "source_channel",
            )

        stated_total = pick(stated_total, "stated_total")
        if stated_total is not None:
            number = _num_or_none(stated_total)
            if number is None or number < 0:
                return None, _refuse(
                    "INVALID_STATED_TOTAL",
                    "stated_total must be a number at least 0.",
                    "stated_total",
                )
            if not _within_places(number, 2):
                return None, _refuse(
                    "INVALID_STATED_TOTAL",
                    "stated_total may carry at most 2 decimals.",
                    "stated_total",
                )
            stated_total = _money(number)

        note = pick(note, "note")
        if note is not None and not isinstance(note, str):
            return None, _refuse("INVALID_NOTE", "note must be text.", "note")

        credit_status = pick(stated_credit_status, "stated_credit_status", "not_stated")
        if doc_type != "credit_note":
            credit_status = "not_stated"
        elif credit_status not in CREDIT_STATUS_STATEMENTS:
            return None, _refuse(
                "INVALID_CREDIT_STATUS",
                "stated_credit_status must be unapplied, applied or not_stated.",
                "stated_credit_status",
            )

        return (
            {
                "supplier_reference": supplier_reference,
                "vendor_bill_number": vendor_bill_number,
                "applies_to_vendor_bill_number": applies_to,
                "supplier_document_number": supplier_document_number,
                "document_date": document_date,
                "due_date": due_date,
                "received_at": _format_utc(instant),
                "source_channel": channel,
                "currency": "USD",
                "stated_total": stated_total,
                "note": note,
                "stated_credit_status": credit_status,
                "period": _period_of(document_date) if document_date else None,
            },
            None,
        )

    def _resolve_draft(self, submission_reference, doc_type: Optional[str] = None):
        if submission_reference is None:
            return None, None
        if not isinstance(submission_reference, str):
            return None, _refuse(
                "INVALID_SUBMISSION_REFERENCE",
                "submission_reference must be text.",
                "submission_reference",
            )
        draft = self.config.submissions.get(submission_reference)
        if draft is None:
            return None, _refuse(
                "SUBMISSION_NOT_FOUND",
                "No submission %s exists." % submission_reference,
                "submission_reference",
            )
        if draft.status != "draft":
            return None, _refuse(
                "NOT_A_DRAFT",
                "Submission %s is %s, not a draft; correct, supersede, withdraw or "
                "mark it duplicate instead." % (submission_reference, draft.status),
                "submission_reference",
            )
        if doc_type is not None and draft.document_type != doc_type:
            return None, _refuse(
                "DOCUMENT_TYPE_MISMATCH",
                "Draft %s is a %s and cannot be promoted by this tool."
                % (submission_reference, draft.document_type),
                "submission_reference",
            )
        return draft, None

    def _draft_public(self, submission: Submission) -> dict:
        data = {
            "submission_reference": submission.submission_reference,
            "document_type": submission.document_type,
            "status": submission.status,
            "revision": submission.revision,
            "supplier_reference": submission.supplier_reference,
            "vendor_bill_number": submission.vendor_bill_number,
            "applies_to_vendor_bill_number": (
                submission.applies_to_vendor_bill_number
            ),
            "period": submission.period,
            "supplier_document_number": submission.supplier_document_number,
            "document_date": submission.document_date,
            "due_date": submission.due_date,
            "received_at": submission.received_at,
            "received_at_local": _local_rendering(submission.received_at),
            "source_channel": submission.source_channel,
            "currency": submission.currency,
            "stated_total": submission.stated_total,
            "line_total": (
                self._line_total(submission)
                if submission.document_type in ("bill", "credit_note")
                else None
            ),
            "total_mismatch": (
                self._total_mismatch(submission)
                if submission.document_type in ("bill", "credit_note")
                else False
            ),
            "line_count": len(self._lines_of(submission)),
            "note": submission.note,
        }
        if submission.document_type == "credit_note":
            data["stated_credit_status"] = submission.stated_credit_status
            data["unlinked_bill"] = self._unlinked_bill(submission)
        return data

    # ===================================================================== #
    # Public tools: reference data and supplier discovery
    # ===================================================================== #
    @tool
    def get_reference_data(self) -> dict:
        """Return the closed vocabularies this channel validates against and the
        current instant, so document dates, received instants, units and reason
        codes are formed from catalog values instead of free text.

        Returns:
            document_types, source_channels, submission_statuses,
            units_of_measure, condition_codes, credit_reason_codes,
            correction_reason_codes, file_categories, credit_status_statements,
            terms, currencies and now.utc/now.local/now.time_zone.
        """
        now = self._now()
        return {
            "document_types": list(DOCUMENT_TYPES),
            "source_channels": list(SOURCE_CHANNELS),
            "submission_statuses": list(SUBMISSION_STATUSES),
            "units_of_measure": list(UNITS_OF_MEASURE),
            "condition_codes": list(CONDITION_CODES),
            "credit_reason_codes": list(CREDIT_REASON_CODES),
            "correction_reason_codes": list(CORRECTION_REASON_CODES),
            "file_categories": list(FILE_CATEGORIES),
            "credit_status_statements": list(CREDIT_STATUS_STATEMENTS),
            "terms": [{"term_name": "Net 30", "term_days": 30}],
            "currencies": ["USD"],
            "now": {
                "utc": _format_utc(now),
                "local": now.astimezone(PACIFIC).isoformat(timespec="seconds"),
                "time_zone": "America/Los_Angeles",
            },
        }

    @tool
    def search_suppliers(
        self,
        query: Optional[str] = None,
        active: Optional[bool] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Find a supplier master record by trading name, legal name or the
        supplier's account number with the office; the returned
        supplier_reference is the value every submission tool requires.

        Args:
            query: case-insensitive text matched against display_name,
                company_name and supplier_account_number. Omit to browse all.
            active: true for active suppliers only, false for inactive only;
                omit to return both.
            page: 1-based page number, defaults to 1.
            page_size: rows per page, 1-100, defaults to 20.

        Returns:
            items (supplier_reference, supplier_account_number, display_name,
            company_name, primary_email, currency, term_name, term_days, active)
            with page, page_size and total; an empty match is a successful page.
        """
        if query is not None and not isinstance(query, str):
            return _refuse("INVALID_QUERY", "query must be text.", "query")
        if active is not None and not isinstance(active, bool):
            return _refuse(
                "INVALID_ACTIVE_FILTER", "active must be true or false.", "active"
            )
        if not _is_int(page) or page < 1:
            return _refuse("INVALID_PAGE", "page must be an integer of 1 or more.", "page")
        if not _is_int(page_size) or page_size < 1 or page_size > 100:
            return _refuse(
                "INVALID_PAGE_SIZE",
                "page_size must be an integer between 1 and 100.",
                "page_size",
            )
        needle = query.strip().lower() if isinstance(query, str) else ""
        rows = []
        for reference in sorted(self.config.suppliers):
            supplier = self.config.suppliers[reference]
            if active is not None and supplier.active is not active:
                continue
            if needle:
                haystacks = [
                    supplier.display_name.lower(),
                    supplier.company_name.lower(),
                    supplier.supplier_account_number.lower(),
                ]
                if not any(needle in value for value in haystacks):
                    continue
            rows.append(
                {
                    "supplier_reference": supplier.supplier_reference,
                    "supplier_account_number": supplier.supplier_account_number,
                    "display_name": supplier.display_name,
                    "company_name": supplier.company_name,
                    "primary_email": supplier.primary_email,
                    "currency": supplier.currency,
                    "term_name": supplier.term_name,
                    "term_days": supplier.term_days,
                    "active": supplier.active,
                }
            )
        start = (page - 1) * page_size
        return {
            "items": rows[start : start + page_size],
            "page": page,
            "page_size": page_size,
            "total": len(rows),
        }

    # ===================================================================== #
    # Public tools: draft staging
    # ===================================================================== #
    def _install_submission(self, submission: Submission) -> None:
        reference = submission.submission_reference
        previous = self.config.submissions.get(reference)
        self.config.submissions[reference] = submission
        try:
            MainModel(**self.config.model_dump())
        except Exception:
            if previous is None:
                self.config.submissions.pop(reference, None)
            else:
                self.config.submissions[reference] = previous
            raise

    def _new_draft_reference(self) -> str:
        return self._next_submission_ref()

    @tool
    def save_submission_draft(
        self,
        submission_reference: Optional[str] = None,
        supplier_reference: Optional[str] = None,
        document_type: Optional[str] = None,
        vendor_bill_number: Optional[str] = None,
        applies_to_vendor_bill_number: Optional[str] = None,
        supplier_document_number: Optional[str] = None,
        document_date: Optional[str] = None,
        due_date: Optional[str] = None,
        received_at: Optional[str] = None,
        source_channel: Optional[str] = None,
        currency: Optional[str] = None,
        stated_total: Optional[float] = None,
        lines: Optional[List[dict]] = None,
        referenced_credit_numbers: Optional[List[str]] = None,
        referenced_delivery_notice_numbers: Optional[List[str]] = None,
        stated_credit_status: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Stage a supplier document the clerk has not finished keying. A draft is
        never the upstream fact: the ledger accountant cannot see it and no
        business key is consumed.

        Args:
            submission_reference: existing draft to update; omit to create one.
                Omitted fields keep their draft value and a supplied lines array
                replaces the draft's lines.
            supplier_reference: active supplier master id from search_suppliers;
                required on create.
            document_type: bill, credit_note or delivery_notice; required on
                create and fixed afterwards.
            vendor_bill_number: the supplier's bill number (bill), the credit's
                own number such as CN-118 (credit_note), or the linked bill number
                (optional on a delivery notice).
            applies_to_vendor_bill_number: credit notes only, the bill credited.
            supplier_document_number: the supplier's printed document number.
            document_date: YYYY-MM-DD; the period is derived from its calendar
                month and it may not follow the Pacific date of received_at.
            due_date: bills only, YYYY-MM-DD, defaults to document_date + 30 days.
            received_at: ISO-8601 UTC instant, defaults to the current instant and
                may not be later than it.
            source_channel: portal_upload, email_attachment, supplier_api or
                paper_scan.
            currency: must be USD when supplied.
            stated_total: total the supplier printed, USD, up to 2 decimals.
            lines: line objects replacing any existing draft lines; each has
                line_number contiguous from 1, description, quantity, unit_price,
                unit_of_measure, plus the per-type keys (bill: sku,
                ordered_quantity, supplier_line_reference; credit: 
                credit_reason_code, related_bill_line_number; delivery notice:
                delivered_quantity, condition_code, bill_line_number, sku,
                ordered_quantity). amount is derived and must not be supplied.
            referenced_credit_numbers: bills only, credit numbers the bill cites.
            referenced_delivery_notice_numbers: bills only, notice numbers cited.
            stated_credit_status: credit notes only, unapplied, applied or
                not_stated.
            note: intake note kept with the draft.

        Returns:
            draft with submission_reference, status draft, period, line_total,
            total_mismatch and line_count; pass that reference to the matching
            record tool or to discard_submission_draft.
        """
        if lines is not None and not isinstance(lines, list):
            return _refuse("INVALID_LINES", "lines must be an array.", "lines")
        for label, value in (
            ("referenced_credit_numbers", referenced_credit_numbers),
            ("referenced_delivery_notice_numbers", referenced_delivery_notice_numbers),
        ):
            if value is not None:
                if not isinstance(value, list) or not all(
                    isinstance(item, str) for item in value
                ):
                    return _refuse(
                        "INVALID_REFERENCE_LIST",
                        "%s must be an array of text values." % label,
                        label,
                    )
        if submission_reference is not None:
            draft, error = self._resolve_draft(submission_reference)
            if error is not None:
                return error
            doc_type = draft.document_type
            if document_type is not None and document_type != doc_type:
                return _refuse(
                    "DOCUMENT_TYPE_FIXED",
                    "Draft %s is already a %s; document_type cannot change."
                    % (draft.submission_reference, doc_type),
                    "document_type",
                )
            values, error = self._header_values(
                doc_type=doc_type,
                draft=draft,
                supplier_reference=supplier_reference,
                vendor_bill_number=vendor_bill_number,
                applies_to_vendor_bill_number=applies_to_vendor_bill_number,
                supplier_document_number=supplier_document_number,
                document_date=document_date,
                due_date=due_date,
                received_at=received_at,
                source_channel=source_channel,
                currency=currency,
                stated_total=stated_total,
                note=note,
                stated_credit_status=stated_credit_status,
                strict=False,
            )
            if error is not None:
                return error
            built = None
            if lines is not None:
                built, error = self._build_lines(
                    doc_type,
                    lines,
                    values["supplier_reference"],
                    values["vendor_bill_number"],
                    values["period"],
                )
                if error is not None:
                    return error
            work = draft.model_copy(deep=True)
        else:
            if document_type not in DOCUMENT_TYPES:
                return _refuse(
                    "DOCUMENT_TYPE_REQUIRED",
                    "document_type must be one of bill, credit_note, "
                    "delivery_notice.",
                    "document_type",
                )
            doc_type = document_type
            values, error = self._header_values(
                doc_type=doc_type,
                supplier_reference=supplier_reference,
                vendor_bill_number=vendor_bill_number,
                applies_to_vendor_bill_number=applies_to_vendor_bill_number,
                supplier_document_number=supplier_document_number,
                document_date=document_date,
                due_date=due_date,
                received_at=received_at,
                source_channel=source_channel,
                currency=currency,
                stated_total=stated_total,
                note=note,
                stated_credit_status=stated_credit_status,
                strict=False,
            )
            if error is not None:
                return error
            built = []
            if lines is not None:
                built, error = self._build_lines(
                    doc_type,
                    lines,
                    values["supplier_reference"],
                    values["vendor_bill_number"],
                    values["period"],
                )
                if error is not None:
                    return error
            instant = self._now_utc()
            work = Submission(
                submission_reference="SUB-PENDING",
                document_type=doc_type,
                supplier_reference=values["supplier_reference"],
                received_at=instant,
                created_at=instant,
                updated_at=instant,
            )
        for key in (
            "supplier_reference",
            "vendor_bill_number",
            "applies_to_vendor_bill_number",
            "supplier_document_number",
            "document_date",
            "due_date",
            "received_at",
            "source_channel",
            "currency",
            "stated_total",
            "note",
            "stated_credit_status",
            "period",
        ):
            setattr(work, key, values[key])
        if built is not None:
            if doc_type == "bill":
                work.bill_lines = list(built)
            elif doc_type == "credit_note":
                work.credit_lines = list(built)
            else:
                work.delivery_lines = list(built)
        if referenced_credit_numbers is not None:
            work.referenced_credit_numbers = _dedupe(list(referenced_credit_numbers))
        if referenced_delivery_notice_numbers is not None:
            work.referenced_delivery_notice_numbers = _dedupe(
                list(referenced_delivery_notice_numbers)
            )
        work.status = "draft"
        work.updated_at = self._now_utc()
        try:
            Submission(**work.model_dump())
        except Exception as exc:
            return _refuse("INVALID_DRAFT", "Draft rejected: %s" % exc)
        if submission_reference is None:
            work.submission_reference = self._new_draft_reference()
        self._install_submission(work)
        self._append_event(
            work.submission_reference,
            "draft_saved",
            vendor_bill_number=work.vendor_bill_number,
            period=work.period,
            new_value="draft",
            note=note,
        )
        return {"draft": self._draft_public(work)}

    @tool
    def discard_submission_draft(
        self, submission_reference: str, note: Optional[str] = None
    ) -> dict:
        """Abandon a staged draft (blank scan, wrong supplier, entered twice)
        without recording anything or consuming the supplier's bill number.

        Args:
            submission_reference: the draft to discard, from save_submission_draft
                or list_submissions with status draft.
            note: why the draft is abandoned; kept on the draft_discarded event.

        Returns:
            discarded with submission_reference, document_type, status discarded,
            vendor_bill_number and the event_id of the retained trail entry; the
            bill number stays free for a later recording.
        """
        if not isinstance(submission_reference, str):
            return _refuse(
                "INVALID_SUBMISSION_REFERENCE",
                "submission_reference must be text.",
                "submission_reference",
            )
        draft = self.config.submissions.get(submission_reference)
        if draft is None:
            return _refuse(
                "SUBMISSION_NOT_FOUND",
                "No submission %s exists." % submission_reference,
                "submission_reference",
            )
        if draft.status != "draft":
            return _refuse(
                "NOT_A_DRAFT",
                "Submission %s is %s and cannot be discarded; withdraw, supersede or "
                "mark it duplicate instead." % (submission_reference, draft.status),
                "submission_reference",
            )
        event = self._append_event(
            draft.submission_reference,
            "draft_discarded",
            vendor_bill_number=draft.vendor_bill_number,
            period=draft.period,
            field_name="status",
            previous_value="draft",
            new_value="discarded",
            note=note,
        )
        for file_reference in [
            row.file_reference
            for row in self.config.files.values()
            if row.submission_reference == draft.submission_reference
        ]:
            self.config.files.pop(file_reference, None)
        self.config.submissions.pop(draft.submission_reference, None)
        return {
            "discarded": {
                "submission_reference": draft.submission_reference,
                "document_type": draft.document_type,
                "status": "discarded",
                "vendor_bill_number": draft.vendor_bill_number,
                "event_id": event.event_id,
            }
        }

    # ===================================================================== #
    # Public tools: recording
    # ===================================================================== #
    def _record(
        self,
        doc_type: str,
        submission_reference,
        supplier_reference,
        vendor_bill_number,
        applies_to_vendor_bill_number,
        supplier_document_number,
        document_date,
        due_date,
        received_at,
        source_channel,
        currency,
        stated_total,
        lines,
        referenced_credit_numbers,
        referenced_delivery_notice_numbers,
        stated_credit_status,
        note,
    ):
        """Validate and install a recorded submission; returns (submission, error)."""
        if lines is not None and not isinstance(lines, list):
            return None, _refuse("INVALID_LINES", "lines must be an array.", "lines")
        for label, value in (
            ("referenced_credit_numbers", referenced_credit_numbers),
            ("referenced_delivery_notice_numbers", referenced_delivery_notice_numbers),
        ):
            if value is not None:
                if not isinstance(value, list) or not all(
                    isinstance(item, str) for item in value
                ):
                    return None, _refuse(
                        "INVALID_REFERENCE_LIST",
                        "%s must be an array of text values." % label,
                        label,
                    )
        draft = None
        if submission_reference is not None:
            draft, error = self._resolve_draft(submission_reference, doc_type)
            if error is not None:
                return None, error
        values, error = self._header_values(
            doc_type=doc_type,
            draft=draft,
            supplier_reference=supplier_reference,
            vendor_bill_number=vendor_bill_number,
            applies_to_vendor_bill_number=applies_to_vendor_bill_number,
            supplier_document_number=supplier_document_number,
            document_date=document_date,
            due_date=due_date,
            received_at=received_at,
            source_channel=source_channel,
            currency=currency,
            stated_total=stated_total,
            note=note,
            stated_credit_status=stated_credit_status,
            strict=True,
        )
        if error is not None:
            return None, error
        if lines is not None:
            built, error = self._build_lines(
                doc_type,
                lines,
                values["supplier_reference"],
                values["vendor_bill_number"],
                values["period"],
            )
            if error is not None:
                return None, error
        elif draft is not None:
            built = [row.model_copy(deep=True) for row in self._lines_of(draft)]
        else:
            return None, _refuse(
                "LINES_REQUIRED",
                "lines is required: supply at least one line object.",
                "lines",
            )
        if not built:
            return None, _refuse(
                "LINES_REQUIRED",
                "lines must contain at least one line.",
                "lines",
            )
        instant = self._now_utc()
        if draft is not None:
            work = draft.model_copy(deep=True)
        else:
            work = Submission(
                submission_reference="SUB-PENDING",
                document_type=doc_type,
                supplier_reference=values["supplier_reference"],
                received_at=values["received_at"],
                created_at=instant,
                updated_at=instant,
            )
        for key in (
            "supplier_reference",
            "vendor_bill_number",
            "applies_to_vendor_bill_number",
            "supplier_document_number",
            "document_date",
            "due_date",
            "received_at",
            "source_channel",
            "currency",
            "stated_total",
            "note",
            "stated_credit_status",
            "period",
        ):
            setattr(work, key, values[key])
        if doc_type == "bill":
            work.bill_lines = list(built)
        elif doc_type == "credit_note":
            work.credit_lines = list(built)
        else:
            work.delivery_lines = list(built)
        if referenced_credit_numbers is not None:
            work.referenced_credit_numbers = _dedupe(list(referenced_credit_numbers))
        if referenced_delivery_notice_numbers is not None:
            work.referenced_delivery_notice_numbers = _dedupe(
                list(referenced_delivery_notice_numbers)
            )
        work.status = "recorded"
        work.updated_at = instant
        try:
            Submission(**work.model_dump())
        except Exception as exc:
            return None, _refuse(
                "INVALID_SUBMISSION", "Submission rejected: %s" % exc
            )
        if draft is None:
            work.submission_reference = self._next_submission_ref()
        self._install_submission(work)
        self._append_event(
            work.submission_reference,
            "recorded",
            vendor_bill_number=work.vendor_bill_number,
            period=work.period,
            new_value="recorded",
            note=note,
        )
        return work, None

    @tool
    def record_bill_submission(
        self,
        supplier_reference: str,
        vendor_bill_number: str,
        document_date: str,
        source_channel: str,
        lines: List[dict],
        submission_reference: Optional[str] = None,
        supplier_document_number: Optional[str] = None,
        due_date: Optional[str] = None,
        received_at: Optional[str] = None,
        currency: Optional[str] = None,
        stated_total: Optional[float] = None,
        referenced_credit_numbers: Optional[List[str]] = None,
        referenced_delivery_notice_numbers: Optional[List[str]] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Record the supplier's bill as the office received it, producing the
        recorded submission the ledger accountant matches by vendor bill number
        plus period.

        Args:
            supplier_reference: active supplier master id from search_suppliers.
            vendor_bill_number: the supplier's bill number, e.g. NW-4471; the
                office-wide business key, 2-30 characters from letters, digits,
                dot, dash, underscore or slash.
            document_date: YYYY-MM-DD invoice date printed by the supplier; the
                accounting period is its calendar month and it may not follow the
                Pacific date of received_at.
            source_channel: portal_upload, email_attachment, supplier_api or
                paper_scan.
            lines: bill line objects, line_number contiguous from 1, each with
                description, quantity greater than 0, unit_price at least 0 and at
                most 4 decimals, unit_of_measure (EA/CS/PK/KG/LB), plus optional
                sku, ordered_quantity, supplier_line_reference and note. amount is
                derived and must not be supplied.
            submission_reference: draft from save_submission_draft to promote; its
                values are used unless overridden and its reference is kept.
            supplier_document_number: the printed invoice number, defaults to
                vendor_bill_number.
            due_date: YYYY-MM-DD, defaults to document_date + 30 days (Net 30) and
                may not precede document_date.
            received_at: ISO-8601 UTC instant, defaults to the current instant and
                may not be later than it.
            currency: must be USD when supplied.
            stated_total: total printed on the bill in USD, up to 2 decimals; omit
                when the bill prints none.
            referenced_credit_numbers: credit numbers the bill cites, e.g.
                ["CN-118"].
            referenced_delivery_notice_numbers: delivery-notice numbers cited.
            note: intake note, e.g. which delivery notice came with the bill.

        Returns:
            submission with submission_reference, status recorded, period,
            line_total, total_mismatch, duplicate_candidate and all lines; a second
            arrival for the same key is accepted and flagged duplicate_candidate.
        """
        work, error = self._record(
            "bill",
            submission_reference,
            supplier_reference,
            vendor_bill_number,
            None,
            supplier_document_number,
            document_date,
            due_date,
            received_at,
            source_channel,
            currency,
            stated_total,
            lines,
            referenced_credit_numbers,
            referenced_delivery_notice_numbers,
            None,
            note,
        )
        if error is not None:
            return error
        return {"submission": self._submission_public(work)}

    @tool
    def record_credit_submission(
        self,
        supplier_reference: str,
        vendor_bill_number: str,
        applies_to_vendor_bill_number: str,
        document_date: str,
        source_channel: str,
        lines: List[dict],
        submission_reference: Optional[str] = None,
        supplier_document_number: Optional[str] = None,
        received_at: Optional[str] = None,
        currency: Optional[str] = None,
        stated_total: Optional[float] = None,
        stated_credit_status: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Record a credit note the supplier issued, keyed by the credit's own
        number and the bill it credits, so the ledger accountant can find it by
        bill number and period; this member never applies the credit.

        Args:
            supplier_reference: active supplier master id from search_suppliers.
            vendor_bill_number: the credit note's own number, e.g. CN-118.
            applies_to_vendor_bill_number: the supplier bill the credit credits,
                e.g. NW-4471; the credit is still accepted when no recorded bill
                exists yet and then reads unlinked_bill true.
            document_date: YYYY-MM-DD credit date; the period is its calendar
                month and it may not follow the Pacific date of received_at.
            source_channel: portal_upload, email_attachment, supplier_api or
                paper_scan.
            lines: credit line objects, line_number contiguous from 1, each with
                description, quantity greater than 0, unit_of_measure
                (EA/CS/PK/KG/LB), unit_price at least 0 and at most 4 decimals,
                credit_reason_code (short_shipment, damaged_in_transit,
                pricing_error, return, duplicate_charge) and optional
                related_bill_line_number and note. amount is derived.
            submission_reference: draft from save_submission_draft to promote.
            supplier_document_number: the printed credit number, defaults to
                vendor_bill_number.
            received_at: ISO-8601 UTC instant, defaults to the current instant.
            currency: must be USD when supplied.
            stated_total: credit total printed on the note in USD.
            stated_credit_status: the supplier's own statement, unapplied, applied
                or not_stated (default); recorded as their word only.
            note: intake note kept with the credit submission.

        Returns:
            submission with submission_reference, status recorded, period,
            line_total, total_mismatch, unlinked_bill, stated_credit_status and all
            lines; duplicate arrivals are flagged duplicate_candidate.
        """
        work, error = self._record(
            "credit_note",
            submission_reference,
            supplier_reference,
            vendor_bill_number,
            applies_to_vendor_bill_number,
            supplier_document_number,
            document_date,
            None,
            received_at,
            source_channel,
            currency,
            stated_total,
            lines,
            None,
            None,
            stated_credit_status,
            note,
        )
        if error is not None:
            return error
        return {"submission": self._submission_public(work)}

    @tool
    def record_delivery_notice(
        self,
        supplier_reference: str,
        supplier_document_number: str,
        document_date: str,
        source_channel: str,
        lines: List[dict],
        vendor_bill_number: Optional[str] = None,
        submission_reference: Optional[str] = None,
        received_at: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Record the supplier's delivery note or packing slip with ordered and
        delivered quantity per line, giving the bookkeeper the per-line received
        evidence copied into the reconciliation workbook.

        Args:
            supplier_reference: active supplier master id from search_suppliers.
            supplier_document_number: the notice's own number as printed, e.g.
                DN-3312; it is the notice's business key.
            document_date: YYYY-MM-DD date printed on the delivery note; the period
                is its calendar month.
            source_channel: portal_upload, email_attachment, supplier_api or
                paper_scan.
            lines: delivery line objects, line_number contiguous from 1, each with
                description, delivered_quantity at least 0, unit_of_measure
                (EA/CS/PK/KG/LB), condition_code (good, short, damaged,
                not_delivered) and optional bill_line_number, sku,
                ordered_quantity and note; note is required when delivered exceeds
                ordered.
            vendor_bill_number: optional supplier bill number the notice relates
                to; omit when the invoice has not arrived yet.
            submission_reference: draft from save_submission_draft to promote.
            received_at: ISO-8601 UTC instant, defaults to the current instant.
            note: intake note for the whole notice.

        Returns:
            submission with submission_reference, status recorded, period,
            duplicate_candidate and all lines including delivered_quantity and
            excess_flagged; an unmapped bill_line_number is refused.
        """
        work, error = self._record(
            "delivery_notice",
            submission_reference,
            supplier_reference,
            vendor_bill_number,
            None,
            supplier_document_number,
            document_date,
            None,
            received_at,
            source_channel,
            None,
            None,
            lines,
            None,
            None,
            None,
            note,
        )
        if error is not None:
            return error
        return {"submission": self._submission_public(work)}

    # ===================================================================== #
    # Public tools: attachments
    # ===================================================================== #
    @tool
    def attach_submission_file(
        self,
        submission_reference: str,
        file_name: str,
        content_type: str,
        size_bytes: int,
        checksum_sha256: str,
        category: str,
        note: Optional[str] = None,
    ) -> dict:
        """Add a scanned or uploaded copy of the supplier's document to a draft or
        recorded submission, giving each scan its own file version so an earlier
        copy stays readable.

        Args:
            submission_reference: draft or recorded submission the file belongs
                to; withdrawn, superseded and duplicate submissions accept none.
            file_name: original file name, e.g.
                DN-3312-northwind-2026-07-08.pdf.
            content_type: MIME type, e.g. application/pdf or image/tiff.
            size_bytes: file size in bytes, greater than 0.
            checksum_sha256: exactly 64 hex characters identifying the content.
            category: invoice, credit_note, delivery_note, statement or other.
            note: clerk note about the scan.

        Returns:
            file with file_reference, submission_reference, file_version,
            file_name, content_type, size_bytes, checksum_sha256, category,
            status, note and uploaded_at; earlier versions remain on the record.
        """
        if not isinstance(submission_reference, str):
            return _refuse(
                "INVALID_SUBMISSION_REFERENCE",
                "submission_reference must be text.",
                "submission_reference",
            )
        submission = self.config.submissions.get(submission_reference)
        if submission is None:
            return _refuse(
                "SUBMISSION_NOT_FOUND",
                "No submission %s exists." % submission_reference,
                "submission_reference",
            )
        if submission.status not in ("draft", "recorded"):
            return _refuse(
                "SUBMISSION_CLOSED",
                "Submission %s is %s; no further files can be attached."
                % (submission_reference, submission.status),
                "submission_reference",
            )
        if not isinstance(file_name, str) or not file_name.strip():
            return _refuse(
                "INVALID_FILE_NAME", "file_name is required.", "file_name"
            )
        if not isinstance(content_type, str) or not content_type.strip():
            return _refuse(
                "INVALID_CONTENT_TYPE",
                "content_type must be a MIME type such as application/pdf.",
                "content_type",
            )
        if not _is_int(size_bytes) or size_bytes <= 0:
            return _refuse(
                "INVALID_SIZE",
                "size_bytes must be an integer greater than 0.",
                "size_bytes",
            )
        if not isinstance(checksum_sha256, str) or len(checksum_sha256) != 64 or any(
            character not in "0123456789abcdefABCDEF" for character in checksum_sha256
        ):
            return _refuse(
                "INVALID_CHECKSUM",
                "checksum_sha256 must be exactly 64 hex characters.",
                "checksum_sha256",
            )
        if category not in FILE_CATEGORIES:
            return _refuse(
                "INVALID_FILE_CATEGORY",
                "category must be one of invoice, credit_note, delivery_note, "
                "statement, other.",
                "category",
            )
        if note is not None and not isinstance(note, str):
            return _refuse("INVALID_NOTE", "note must be text.", "note")
        existing = self._files_of(submission_reference)
        version = (existing[-1].file_version + 1) if existing else 1
        record = SubmissionFile(
            file_reference=self._next_file_ref(),
            submission_reference=submission_reference,
            file_version=version,
            file_name=file_name,
            content_type=content_type,
            size_bytes=size_bytes,
            checksum_sha256=checksum_sha256,
            category=category,
            note=note,
            uploaded_at=self._now_utc(),
        )
        self.config.files[record.file_reference] = record
        self._append_event(
            submission_reference,
            "file_attached",
            vendor_bill_number=submission.vendor_bill_number,
            period=submission.period,
            new_value=record.file_reference,
            note=note,
        )
        return {"file": self._file_public(record)}

    # ===================================================================== #
    # Public tools: corrections
    # ===================================================================== #
    def _recorded_for_correction(self, submission_reference):
        if not isinstance(submission_reference, str):
            return None, _refuse(
                "INVALID_SUBMISSION_REFERENCE",
                "submission_reference must be text.",
                "submission_reference",
            )
        submission = self.config.submissions.get(submission_reference)
        if submission is None:
            return None, _refuse(
                "SUBMISSION_NOT_FOUND",
                "No submission %s exists." % submission_reference,
                "submission_reference",
            )
        if submission.status != "recorded":
            return None, _refuse(
                "NOT_RECORDED",
                "Submission %s is %s; record a new submission instead of correcting "
                "it." % (submission_reference, submission.status),
                "submission_reference",
            )
        return submission, None

    def _check_reason(self, reason_code):
        if reason_code not in CORRECTION_REASON_CODES:
            return _refuse(
                "INVALID_REASON_CODE",
                "reason_code must be one of miskeyed_bill_number, wrong_period, "
                "transposed_quantity, wrong_unit_price, wrong_unit, wrong_bill_line, "
                "supplier_reissued, supplier_retracted, duplicate_arrival.",
                "reason_code",
            )
        return None

    def _text(self, value):
        if value is None:
            return None
        if isinstance(value, bool):
            return "true" if value else "false"
        return str(value)

    @tool
    def correct_submission_header(
        self,
        submission_reference: str,
        reason_code: str,
        vendor_bill_number: Optional[str] = None,
        applies_to_vendor_bill_number: Optional[str] = None,
        supplier_document_number: Optional[str] = None,
        document_date: Optional[str] = None,
        due_date: Optional[str] = None,
        stated_total: Optional[float] = None,
        received_at: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Fix a mis-keyed header on a recorded submission in place — wrong bill
        number, wrong document date, wrong printed total or received instant —
        keeping the reason and the before/after values in the event trail.

        Args:
            submission_reference: the recorded submission to correct.
            reason_code: miskeyed_bill_number, wrong_period, transposed_quantity,
                wrong_unit_price, wrong_unit, wrong_bill_line, supplier_reissued,
                supplier_retracted or duplicate_arrival.
            vendor_bill_number: new bill or credit number, 2-30 characters from
                letters, digits, dot, dash, underscore or slash.
            applies_to_vendor_bill_number: credit notes only, the corrected bill
                the credit credits.
            supplier_document_number: corrected printed document number.
            document_date: corrected YYYY-MM-DD date; the period is re-derived from
                its calendar month and it may not follow received_at's Pacific date.
            due_date: bills only, corrected YYYY-MM-DD due date not before
                document_date.
            stated_total: corrected printed total in USD, up to 2 decimals.
            received_at: corrected ISO-8601 UTC instant, not later than the current
                instant.
            note: corrected intake note.

        Returns:
            submission with its reference, status recorded, new revision, period,
            line_total and total_mismatch, plus events listing each changed field
            with previous_value, new_value and reason_code.
        """
        submission, error = self._recorded_for_correction(submission_reference)
        if error is not None:
            return error
        error = self._check_reason(reason_code)
        if error is not None:
            return error
        supplied = {
            "vendor_bill_number": vendor_bill_number,
            "applies_to_vendor_bill_number": applies_to_vendor_bill_number,
            "supplier_document_number": supplier_document_number,
            "document_date": document_date,
            "due_date": due_date,
            "stated_total": stated_total,
            "received_at": received_at,
            "note": note,
        }
        if all(value is None for value in supplied.values()):
            return _refuse(
                "NO_FIELDS_SUPPLIED",
                "Supply at least one header field to correct.",
                "submission_reference",
            )
        values, error = self._header_values(
            doc_type=submission.document_type,
            draft=submission,
            supplier_reference=None,
            vendor_bill_number=vendor_bill_number,
            applies_to_vendor_bill_number=applies_to_vendor_bill_number,
            supplier_document_number=supplier_document_number,
            document_date=document_date,
            due_date=due_date,
            received_at=received_at,
            source_channel=None,
            currency=None,
            stated_total=stated_total,
            note=note,
            stated_credit_status=None,
            strict=True,
        )
        if error is not None:
            return error
        work = submission.model_copy(deep=True)
        changes = []
        for key in (
            "vendor_bill_number",
            "applies_to_vendor_bill_number",
            "supplier_document_number",
            "document_date",
            "due_date",
            "received_at",
            "stated_total",
            "note",
        ):
            before_value = getattr(work, key)
            after_value = values[key]
            if before_value != after_value:
                changes.append((key, before_value, after_value))
                setattr(work, key, after_value)
        if not changes:
            return _refuse(
                "NO_CHANGE",
                "The supplied values match the recorded submission; nothing to "
                "correct.",
                "submission_reference",
            )
        work.period = values["period"]
        work.revision = work.revision + 1
        work.updated_at = self._now_utc()
        try:
            Submission(**work.model_dump())
        except Exception as exc:
            return _refuse("INVALID_SUBMISSION", "Correction rejected: %s" % exc)
        self._install_submission(work)
        events = []
        for key, before_value, after_value in changes:
            event = self._append_event(
                work.submission_reference,
                "header_corrected",
                vendor_bill_number=work.vendor_bill_number,
                period=work.period,
                field_name=key,
                previous_value=self._text(before_value),
                new_value=self._text(after_value),
                reason_code=reason_code,
                note=note if note is not None else None,
            )
            events.append(self._event_public(event))
        return {
            "submission": self._submission_public(work),
            "events": events,
        }

    @tool
    def correct_submission_line(
        self,
        submission_reference: str,
        line_number: int,
        reason_code: str,
        sku: Optional[str] = None,
        description: Optional[str] = None,
        quantity: Optional[float] = None,
        ordered_quantity: Optional[float] = None,
        unit_of_measure: Optional[str] = None,
        unit_price: Optional[float] = None,
        credit_reason_code: Optional[str] = None,
        related_bill_line_number: Optional[int] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Fix one keyed line on a recorded bill or credit note — a transposed
        quantity, wrong unit price, wrong unit or description — recomputing the
        line amount, the submission total and the total mismatch.

        Args:
            submission_reference: the recorded bill or credit submission.
            line_number: the existing line position to correct, as returned by
                get_submission.
            reason_code: miskeyed_bill_number, wrong_period, transposed_quantity,
                wrong_unit_price, wrong_unit, wrong_bill_line, supplier_reissued,
                supplier_retracted or duplicate_arrival.
            sku: corrected supplier item code.
            description: corrected line description.
            quantity: corrected quantity, greater than 0.
            ordered_quantity: corrected ordered quantity as the supplier states it.
            unit_of_measure: corrected unit, EA, CS, PK, KG or LB.
            unit_price: corrected USD unit price, at least 0, up to 4 decimals.
            credit_reason_code: credit lines only, short_shipment,
                damaged_in_transit, pricing_error, return or duplicate_charge.
            related_bill_line_number: credit lines only, the bill line credited.
            note: corrected line note.

        Returns:
            submission_reference, revision, line_total, stated_total,
            total_mismatch, the corrected line and the line_corrected events with
            previous_value and new_value per changed field.
        """
        submission, error = self._recorded_for_correction(submission_reference)
        if error is not None:
            return error
        error = self._check_reason(reason_code)
        if error is not None:
            return error
        if submission.document_type == "delivery_notice":
            return _refuse(
                "NOT_A_LINE_SUBMISSION",
                "Submission %s is a delivery notice; use correct_delivery_notice."
                % submission.submission_reference,
                "submission_reference",
            )
        if not _is_int(line_number):
            return _refuse(
                "INVALID_LINE_NUMBER",
                "line_number must be an integer.",
                "line_number",
            )
        lines = self._lines_of(submission)
        target = None
        for line in lines:
            if line.line_number == line_number:
                target = line
                break
        if target is None:
            return _refuse(
                "LINE_NOT_FOUND",
                "Submission %s has no line %d; existing lines are %s."
                % (
                    submission.submission_reference,
                    line_number,
                    [line.line_number for line in lines],
                ),
                "line_number",
            )
        supplied = {
            "sku": sku,
            "description": description,
            "quantity": quantity,
            "ordered_quantity": ordered_quantity,
            "unit_of_measure": unit_of_measure,
            "unit_price": unit_price,
            "credit_reason_code": credit_reason_code,
            "related_bill_line_number": related_bill_line_number,
            "note": note,
        }
        if all(value is None for value in supplied.values()):
            return _refuse(
                "NO_FIELDS_SUPPLIED",
                "Supply at least one line field to correct.",
                "line_number",
            )
        work = submission.model_copy(deep=True)
        work_lines = self._lines_of(work)
        line = None
        for candidate in work_lines:
            if candidate.line_number == line_number:
                line = candidate
                break
        changes = []

        def apply(field, value):
            before_value = getattr(line, field)
            if before_value != value:
                changes.append((field, before_value, value))
                setattr(line, field, value)

        if description is not None:
            if not isinstance(description, str) or not description.strip():
                return _refuse(
                    "INVALID_DESCRIPTION",
                    "description may not be blank.",
                    "description",
                )
            apply("description", description)
        if quantity is not None:
            number = _num_or_none(quantity)
            if number is None or number <= 0:
                return _refuse(
                    "INVALID_QUANTITY",
                    "quantity must be a number greater than 0.",
                    "quantity",
                )
            apply("quantity", number)
        if unit_price is not None:
            number = _num_or_none(unit_price)
            if number is None or number < 0:
                return _refuse(
                    "INVALID_UNIT_PRICE",
                    "unit_price must be a number at least 0.",
                    "unit_price",
                )
            if not _within_places(number, 4):
                return _refuse(
                    "INVALID_UNIT_PRICE",
                    "unit_price may carry at most 4 decimals.",
                    "unit_price",
                )
            apply("unit_price", number)
        if unit_of_measure is not None:
            if unit_of_measure not in UNITS_OF_MEASURE:
                return _refuse(
                    "INVALID_UNIT",
                    "unit_of_measure must be one of EA, CS, PK, KG, LB.",
                    "unit_of_measure",
                )
            apply("unit_of_measure", unit_of_measure)
        if sku is not None:
            if not isinstance(sku, str):
                return _refuse("INVALID_SKU", "sku must be text.", "sku")
            apply("sku", sku)
        if note is not None:
            if not isinstance(note, str):
                return _refuse("INVALID_NOTE", "note must be text.", "note")
            apply("note", note)
        if submission.document_type == "bill":
            if ordered_quantity is not None:
                number = _num_or_none(ordered_quantity)
                if number is None or number < 0:
                    return _refuse(
                        "INVALID_ORDERED_QUANTITY",
                        "ordered_quantity must be a number at least 0.",
                        "ordered_quantity",
                    )
                apply("ordered_quantity", number)
            if credit_reason_code is not None:
                return _refuse(
                    "INVALID_FIELD_FOR_TYPE",
                    "credit_reason_code applies to credit lines only.",
                    "credit_reason_code",
                )
            if related_bill_line_number is not None:
                return _refuse(
                    "INVALID_FIELD_FOR_TYPE",
                    "related_bill_line_number applies to credit lines only.",
                    "related_bill_line_number",
                )
        else:
            if credit_reason_code is not None:
                if credit_reason_code not in CREDIT_REASON_CODES:
                    return _refuse(
                        "INVALID_REASON_CODE",
                        "credit_reason_code must be one of short_shipment, "
                        "damaged_in_transit, pricing_error, return, "
                        "duplicate_charge.",
                        "credit_reason_code",
                    )
                apply("credit_reason_code", credit_reason_code)
            if related_bill_line_number is not None:
                if not _is_int(related_bill_line_number):
                    return _refuse(
                        "INVALID_BILL_LINE",
                        "related_bill_line_number must be an integer.",
                        "related_bill_line_number",
                    )
                apply("related_bill_line_number", related_bill_line_number)
        if not changes:
            return _refuse(
                "NO_CHANGE",
                "The supplied values match line %d; nothing to correct." % line_number,
                "line_number",
            )
        line.amount = _line_amount(line.quantity, line.unit_price)
        work.revision = work.revision + 1
        work.updated_at = self._now_utc()
        try:
            Submission(**work.model_dump())
        except Exception as exc:
            return _refuse("INVALID_SUBMISSION", "Correction rejected: %s" % exc)
        self._install_submission(work)
        events = []
        for field, before_value, after_value in changes:
            event = self._append_event(
                work.submission_reference,
                "line_corrected",
                vendor_bill_number=work.vendor_bill_number,
                period=work.period,
                field_name="lines[%d].%s" % (line_number, field),
                previous_value=self._text(before_value),
                new_value=self._text(after_value),
                reason_code=reason_code,
                note=note,
            )
            events.append(self._event_public(event))
        return {
            "submission_reference": work.submission_reference,
            "revision": work.revision,
            "line_total": self._line_total(work),
            "stated_total": work.stated_total,
            "total_mismatch": self._total_mismatch(work),
            "line": self._line_public(work, line),
            "events": events,
        }

    @tool
    def correct_delivery_notice(
        self,
        submission_reference: str,
        reason_code: str,
        line_number: Optional[int] = None,
        delivered_quantity: Optional[float] = None,
        ordered_quantity: Optional[float] = None,
        condition_code: Optional[str] = None,
        bill_line_number: Optional[int] = None,
        vendor_bill_number: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Fix a recorded delivery notice — a mis-keyed delivered quantity,
        condition code, bill-line mapping or the bill it is linked to — so the
        received evidence copied into the workbook stays accurate.

        Args:
            submission_reference: the recorded delivery notice to correct.
            reason_code: miskeyed_bill_number, wrong_period, transposed_quantity,
                wrong_unit_price, wrong_unit, wrong_bill_line, supplier_reissued,
                supplier_retracted or duplicate_arrival.
            line_number: the delivery-notice line to correct; omit when only the
                bill linkage changes.
            delivered_quantity: corrected delivered quantity, at least 0.
            ordered_quantity: corrected ordered quantity as the notice states it.
            condition_code: corrected condition, good, short, damaged or
                not_delivered.
            bill_line_number: corrected mapping, which must exist on the linked
                recorded bill.
            vendor_bill_number: corrected bill linkage for the whole notice.
            note: corrected line note, required when delivered quantity exceeds
                the ordered quantity.

        Returns:
            submission_reference, document_type, revision, vendor_bill_number, the
            corrected line when one was named, and delivery_notice_corrected events
            with previous_value and new_value per changed field.
        """
        submission, error = self._recorded_for_correction(submission_reference)
        if error is not None:
            return error
        if submission.document_type != "delivery_notice":
            return _refuse(
                "NOT_A_DELIVERY_NOTICE",
                "Submission %s is a %s; use correct_submission_header or "
                "correct_submission_line."
                % (submission.submission_reference, submission.document_type),
                "submission_reference",
            )
        error = self._check_reason(reason_code)
        if error is not None:
            return error
        supplied = {
            "delivered_quantity": delivered_quantity,
            "ordered_quantity": ordered_quantity,
            "condition_code": condition_code,
            "bill_line_number": bill_line_number,
            "vendor_bill_number": vendor_bill_number,
            "note": note,
        }
        if all(value is None for value in supplied.values()):
            return _refuse(
                "NO_FIELDS_SUPPLIED",
                "Supply a line_number to correct a line, or a vendor_bill_number to "
                "correct the bill linkage.",
                "submission_reference",
            )
        if line_number is None and any(
            value is not None
            for value in (
                delivered_quantity,
                ordered_quantity,
                condition_code,
                bill_line_number,
            )
        ):
            return _refuse(
                "LINE_NUMBER_REQUIRED",
                "line_number is required when correcting a delivery-notice line.",
                "line_number",
            )
        work = submission.model_copy(deep=True)
        changes = []
        line = None
        if line_number is not None:
            if not _is_int(line_number):
                return _refuse(
                    "INVALID_LINE_NUMBER",
                    "line_number must be an integer.",
                    "line_number",
                )
            for candidate in work.delivery_lines:
                if candidate.line_number == line_number:
                    line = candidate
                    break
            if line is None:
                return _refuse(
                    "LINE_NOT_FOUND",
                    "Submission %s has no line %d; existing lines are %s."
                    % (
                        submission.submission_reference,
                        line_number,
                        [row.line_number for row in work.delivery_lines],
                    ),
                    "line_number",
                )

            def apply(field, value):
                before_value = getattr(line, field)
                if before_value != value:
                    changes.append((field, before_value, value))
                    setattr(line, field, value)

            if delivered_quantity is not None:
                number = _num_or_none(delivered_quantity)
                if number is None or number < 0:
                    return _refuse(
                        "INVALID_DELIVERED_QUANTITY",
                        "delivered_quantity must be a number at least 0.",
                        "delivered_quantity",
                    )
                apply("delivered_quantity", number)
            if ordered_quantity is not None:
                number = _num_or_none(ordered_quantity)
                if number is None or number < 0:
                    return _refuse(
                        "INVALID_ORDERED_QUANTITY",
                        "ordered_quantity must be a number at least 0.",
                        "ordered_quantity",
                    )
                apply("ordered_quantity", number)
            if condition_code is not None:
                if condition_code not in CONDITION_CODES:
                    return _refuse(
                        "INVALID_CONDITION_CODE",
                        "condition_code must be one of good, short, damaged, "
                        "not_delivered.",
                        "condition_code",
                    )
                apply("condition_code", condition_code)
            if bill_line_number is not None:
                if not _is_int(bill_line_number):
                    return _refuse(
                        "INVALID_BILL_LINE",
                        "bill_line_number must be an integer.",
                        "bill_line_number",
                    )
                apply("bill_line_number", bill_line_number)
            if note is not None:
                if not isinstance(note, str):
                    return _refuse("INVALID_NOTE", "note must be text.", "note")
                apply("note", note)
        if vendor_bill_number is not None:
            if not _valid_bill_number(vendor_bill_number):
                return _refuse(
                    "MALFORMED_BILL_NUMBER",
                    "vendor_bill_number %r must be 2-30 characters from letters, "
                    "digits, dot, dash, underscore or slash." % (vendor_bill_number,),
                    "vendor_bill_number",
                )
            if work.vendor_bill_number != vendor_bill_number:
                changes.append(
                    ("vendor_bill_number", work.vendor_bill_number, vendor_bill_number)
                )
                work.vendor_bill_number = vendor_bill_number
        if not changes:
            return _refuse(
                "NO_CHANGE",
                "The supplied values match the recorded notice; nothing to correct.",
                "submission_reference",
            )
        bill = None
        if work.vendor_bill_number:
            bill = self._find_recorded_bill(
                work.supplier_reference, work.vendor_bill_number, work.period
            )
        for row in work.delivery_lines:
            if row.bill_line_number is None:
                continue
            known = [line_row.line_number for line_row in bill.bill_lines] if bill else []
            if row.bill_line_number not in known:
                return _refuse(
                    "UNKNOWN_BILL_LINE",
                    "bill_line_number %d does not exist on recorded bill %s for "
                    "period %s."
                    % (row.bill_line_number, work.vendor_bill_number, work.period),
                    "bill_line_number",
                )
            if (
                row.ordered_quantity is not None
                and row.delivered_quantity > row.ordered_quantity
                and not (row.note and row.note.strip())
            ):
                return _refuse(
                    "EXCESS_REQUIRES_NOTE",
                    "delivered_quantity %s exceeds ordered_quantity %s on line %d; "
                    "supply a note explaining the excess."
                    % (row.delivered_quantity, row.ordered_quantity, row.line_number),
                    "note",
                )
        work.revision = work.revision + 1
        work.updated_at = self._now_utc()
        try:
            Submission(**work.model_dump())
        except Exception as exc:
            return _refuse("INVALID_SUBMISSION", "Correction rejected: %s" % exc)
        self._install_submission(work)
        events = []
        for field, before_value, after_value in changes:
            label = field if field == "vendor_bill_number" else "lines[%d].%s" % (
                line_number,
                field,
            )
            event = self._append_event(
                work.submission_reference,
                "delivery_notice_corrected",
                vendor_bill_number=work.vendor_bill_number,
                period=work.period,
                field_name=label,
                previous_value=self._text(before_value),
                new_value=self._text(after_value),
                reason_code=reason_code,
                note=note,
            )
            events.append(self._event_public(event))
        result = {
            "submission_reference": work.submission_reference,
            "document_type": work.document_type,
            "revision": work.revision,
            "vendor_bill_number": work.vendor_bill_number,
            "events": events,
        }
        if line is not None:
            result["line"] = self._line_public(work, line)
        return result

    # ===================================================================== #
    # Public tools: lifecycle
    # ===================================================================== #
    @tool
    def supersede_submission(
        self,
        submission_reference: str,
        reason_code: str,
        note: str,
        supplier_document_number: Optional[str] = None,
        vendor_bill_number: Optional[str] = None,
        document_date: Optional[str] = None,
        due_date: Optional[str] = None,
        received_at: Optional[str] = None,
        source_channel: Optional[str] = None,
        stated_total: Optional[float] = None,
        lines: Optional[List[dict]] = None,
        referenced_credit_numbers: Optional[List[str]] = None,
        referenced_delivery_notice_numbers: Optional[List[str]] = None,
    ) -> dict:
        """Replace a recorded submission when the supplier reissues the same
        document with different content, creating the next revision while the
        version already matched downstream stays readable.

        Args:
            submission_reference: the recorded submission being replaced.
            reason_code: must be supplier_reissued; retract with
                withdraw_submission and fix mis-keyed values with the correct_*
                tools.
            note: why the document was reissued and what changed.
            supplier_document_number: the reissued document's printed number when
                it changed.
            vendor_bill_number: the bill or credit number on the reissued
                document, when it changed.
            document_date: the reissued YYYY-MM-DD date; the new revision's period
                is derived from it.
            due_date: bills only, the reissued YYYY-MM-DD due date.
            received_at: ISO-8601 UTC instant the reissued copy arrived, defaults
                to the current instant.
            source_channel: how the reissued copy arrived.
            stated_total: total printed on the reissued document in USD.
            lines: replacement line objects in the same per-document-type shape as
                the recording tools; omit to keep the prior revision's lines.
            referenced_credit_numbers: bills only, replacement cited credit
                numbers.
            referenced_delivery_notice_numbers: bills only, replacement cited
                notice numbers.

        Returns:
            superseded (reference, status, revision, superseded_by_submission_
            reference) and replacement (reference, status recorded, revision,
            period, line_total, total_mismatch); attach the reissued scan to the
            new reference.
        """
        prior, error = self._recorded_for_correction(submission_reference)
        if error is not None:
            return error
        if reason_code != "supplier_reissued":
            return _refuse(
                "INVALID_REASON_CODE",
                "reason_code must be supplier_reissued; correct mis-keyed fields "
                "with correct_submission_header or correct_submission_line.",
                "reason_code",
            )
        if not isinstance(note, str) or not note.strip():
            return _refuse(
                "NOTE_REQUIRED",
                "note is required: say why the document was reissued.",
                "note",
            )
        values, error = self._header_values(
            doc_type=prior.document_type,
            draft=prior,
            supplier_reference=None,
            vendor_bill_number=vendor_bill_number,
            applies_to_vendor_bill_number=None,
            supplier_document_number=supplier_document_number,
            document_date=document_date,
            due_date=due_date,
            received_at=received_at,
            source_channel=source_channel,
            currency=None,
            stated_total=stated_total,
            note=note,
            stated_credit_status=None,
            strict=True,
        )
        if error is not None:
            return error
        if lines is not None:
            built, error = self._build_lines(
                prior.document_type,
                lines,
                values["supplier_reference"],
                values["vendor_bill_number"],
                values["period"],
            )
            if error is not None:
                return error
            if not built:
                return _refuse(
                    "LINES_REQUIRED",
                    "lines must contain at least one line.",
                    "lines",
                )
        else:
            built = [row.model_copy(deep=True) for row in self._lines_of(prior)]
            if not built:
                return _refuse(
                    "LINES_REQUIRED",
                    "the prior revision has no lines; supply lines for the "
                    "replacement.",
                    "lines",
                )
        instant = self._now_utc()
        replacement = Submission(
            submission_reference="SUB-PENDING",
            document_type=prior.document_type,
            supplier_reference=values["supplier_reference"],
            received_at=values["received_at"],
            source_channel=values["source_channel"],
            status="recorded",
            revision=prior.revision + 1,
            supersedes_submission_reference=prior.submission_reference,
            created_at=instant,
            updated_at=instant,
        )
        for key in (
            "vendor_bill_number",
            "applies_to_vendor_bill_number",
            "supplier_document_number",
            "document_date",
            "due_date",
            "received_at",
            "source_channel",
            "currency",
            "stated_total",
            "note",
            "stated_credit_status",
            "period",
        ):
            setattr(replacement, key, values[key])
        if prior.document_type == "bill":
            replacement.bill_lines = list(built)
        elif prior.document_type == "credit_note":
            replacement.credit_lines = list(built)
        else:
            replacement.delivery_lines = list(built)
        replacement.referenced_credit_numbers = (
            _dedupe(list(referenced_credit_numbers))
            if referenced_credit_numbers is not None
            else list(prior.referenced_credit_numbers)
        )
        replacement.referenced_delivery_notice_numbers = (
            _dedupe(list(referenced_delivery_notice_numbers))
            if referenced_delivery_notice_numbers is not None
            else list(prior.referenced_delivery_notice_numbers)
        )
        try:
            Submission(**replacement.model_dump())
        except Exception as exc:
            return _refuse("INVALID_SUBMISSION", "Replacement rejected: %s" % exc)
        replacement.submission_reference = self._next_submission_ref()
        retired = prior.model_copy(deep=True)
        retired.status = "superseded"
        retired.superseded_by_submission_reference = replacement.submission_reference
        retired.updated_at = instant
        self._install_submission(replacement)
        self._install_submission(retired)
        self._append_event(
            retired.submission_reference,
            "superseded",
            vendor_bill_number=retired.vendor_bill_number,
            period=retired.period,
            field_name="status",
            previous_value="recorded",
            new_value="superseded",
            reason_code=reason_code,
            note=note,
        )
        self._append_event(
            replacement.submission_reference,
            "recorded",
            vendor_bill_number=replacement.vendor_bill_number,
            period=replacement.period,
            new_value="recorded",
            note=note,
        )
        return {
            "superseded": {
                "submission_reference": retired.submission_reference,
                "status": retired.status,
                "revision": retired.revision,
                "superseded_by_submission_reference": (
                    retired.superseded_by_submission_reference
                ),
            },
            "replacement": {
                "submission_reference": replacement.submission_reference,
                "document_type": replacement.document_type,
                "status": replacement.status,
                "revision": replacement.revision,
                "vendor_bill_number": replacement.vendor_bill_number,
                "period": replacement.period,
                "supersedes_submission_reference": (
                    replacement.supersedes_submission_reference
                ),
                "stated_total": replacement.stated_total,
                "line_total": self._line_total(replacement),
                "total_mismatch": self._total_mismatch(replacement),
                "line_count": len(self._lines_of(replacement)),
            },
        }

    @tool
    def withdraw_submission(
        self,
        submission_reference: str,
        reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Retract a recorded submission the supplier issued in error or sent to
        the wrong office, so it stops being the upstream fact while its reference,
        files, lines and history stay readable.

        Args:
            submission_reference: the recorded submission to retract.
            reason_code: supplier_retracted when the supplier withdrew the
                document, miskeyed_bill_number when it belongs to a different
                supplier bill.
            note: what the supplier said when retracting the document.

        Returns:
            submission with its reference, document_type, status withdrawn,
            revision, vendor_bill_number, period and line_total, plus the event
            recording the previous status, the reason and the note.
        """
        submission, error = self._recorded_for_correction(submission_reference)
        if error is not None:
            return error
        if reason_code not in ("supplier_retracted", "miskeyed_bill_number"):
            return _refuse(
                "INVALID_REASON_CODE",
                "reason_code must be supplier_retracted or miskeyed_bill_number.",
                "reason_code",
            )
        work = submission.model_copy(deep=True)
        work.status = "withdrawn"
        work.updated_at = self._now_utc()
        self._install_submission(work)
        event = self._append_event(
            work.submission_reference,
            "withdrawn",
            vendor_bill_number=work.vendor_bill_number,
            period=work.period,
            field_name="status",
            previous_value="recorded",
            new_value="withdrawn",
            reason_code=reason_code,
            note=note,
        )
        return {
            "submission": {
                "submission_reference": work.submission_reference,
                "document_type": work.document_type,
                "status": work.status,
                "revision": work.revision,
                "vendor_bill_number": work.vendor_bill_number,
                "period": work.period,
                "line_total": (
                    self._line_total(work)
                    if work.document_type in ("bill", "credit_note")
                    else None
                ),
            },
            "event": self._event_public(event),
        }

    @tool
    def mark_duplicate_submission(
        self,
        submission_reference: str,
        duplicate_of_submission_reference: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Mark a second arrival of the same supplier document — the portal
        upload plus the emailed copy — as a duplicate of the primary submission,
        leaving the primary untouched and the duplicate inspectable.

        Args:
            submission_reference: the later recorded arrival to mark duplicate.
            duplicate_of_submission_reference: the primary it duplicates; omit to
                use the earliest created recorded submission for the same supplier
                and business key.
            note: where the duplicate came from, e.g. "same PDF arrived by email
                after the portal upload".

        Returns:
            submission with status duplicate and duplicate_of_submission_
            reference, primary with its untouched status, and the duplicate_marked
            event; only the primary remains the upstream fact.
        """
        target, error = self._recorded_for_correction(submission_reference)
        if error is not None:
            return error
        key = self._business_key(target)
        if not key:
            return _refuse(
                "MISSING_BUSINESS_KEY",
                "Submission %s has no business key to compare duplicates on."
                % target.submission_reference,
                "submission_reference",
            )
        primary = None
        if duplicate_of_submission_reference is not None:
            if not isinstance(duplicate_of_submission_reference, str):
                return _refuse(
                    "INVALID_SUBMISSION_REFERENCE",
                    "duplicate_of_submission_reference must be text.",
                    "duplicate_of_submission_reference",
                )
            primary = self.config.submissions.get(
                duplicate_of_submission_reference
            )
            if primary is None:
                return _refuse(
                    "SUBMISSION_NOT_FOUND",
                    "No submission %s exists."
                    % duplicate_of_submission_reference,
                    "duplicate_of_submission_reference",
                )
            if primary.status != "recorded":
                return _refuse(
                    "NOT_RECORDED",
                    "Submission %s is %s and cannot be the primary upstream fact."
                    % (primary.submission_reference, primary.status),
                    "duplicate_of_submission_reference",
                )
            if (
                primary.supplier_reference != target.supplier_reference
                or self._business_key(primary) != key
                or primary.period != target.period
            ):
                return _refuse(
                    "KEY_MISMATCH",
                    "%s is for %s %s period %s and does not duplicate %s (%s)."
                    % (
                        target.submission_reference,
                        target.document_type,
                        key,
                        target.period,
                        primary.submission_reference,
                        self._business_key(primary),
                    ),
                    "duplicate_of_submission_reference",
                )
        else:
            primary = self._upstream_fact(
                target.supplier_reference, key, target.period
            )
            if primary is None:
                return _refuse(
                    "PRIMARY_NOT_FOUND",
                    "No earlier recorded arrival shares the business key %s in "
                    "period %s." % (key, target.period),
                    "duplicate_of_submission_reference",
                )
        if primary.submission_reference == target.submission_reference:
            return _refuse(
                "TARGET_IS_PRIMARY",
                "Submission %s is itself the primary upstream fact for %s."
                % (target.submission_reference, key),
                "duplicate_of_submission_reference",
            )
        work = target.model_copy(deep=True)
        work.status = "duplicate"
        work.duplicate_of_submission_reference = primary.submission_reference
        work.updated_at = self._now_utc()
        self._install_submission(work)
        event = self._append_event(
            work.submission_reference,
            "duplicate_marked",
            vendor_bill_number=work.vendor_bill_number,
            period=work.period,
            field_name="status",
            previous_value="recorded",
            new_value="duplicate",
            reason_code="duplicate_arrival",
            note=note,
        )
        return {
            "submission": {
                "submission_reference": work.submission_reference,
                "document_type": work.document_type,
                "status": work.status,
                "duplicate_of_submission_reference": (
                    work.duplicate_of_submission_reference
                ),
                "vendor_bill_number": work.vendor_bill_number,
                "period": work.period,
            },
            "primary": {
                "submission_reference": primary.submission_reference,
                "status": primary.status,
            },
            "event": self._event_public(event),
        }

    # ===================================================================== #
    # Public tools: readback
    # ===================================================================== #
    @tool
    def get_submission(
        self,
        submission_reference: Optional[str] = None,
        vendor_bill_number: Optional[str] = None,
        period: Optional[str] = None,
    ) -> dict:
        """Read one submission back in full by its reference or by vendor bill
        number plus period, so the clerk and the downstream ledger key can see the
        header, every line, cited credits and delivery notices, files and the
        revision chain.

        Args:
            submission_reference: member-local id such as SUB-000101, returned by
                every recording tool and list_submissions.
            vendor_bill_number: the office-wide business key, e.g. NW-4471 or
                CN-118; used with period when no reference is given and also
                matches a delivery notice's own document number.
            period: accounting period YYYY-MM scoping a business-key lookup.

        Returns:
            upstream_fact naming the recorded arrival that is the fact, submissions
            newest first with lines, files, totals, duplicate_candidate and chain
            fields, plus related_credits and related_delivery_notices when the case
            is a bill.
        """
        if submission_reference is None and vendor_bill_number is None:
            return _refuse(
                "LOOKUP_REQUIRED",
                "Supply submission_reference, or vendor_bill_number with period.",
                "submission_reference",
            )
        if period is not None and _parse_period(period) is None:
            return _refuse(
                "INVALID_PERIOD",
                "period %r must be a calendar month written YYYY-MM." % (period,),
                "period",
            )
        matches: List[Submission] = []
        if submission_reference is not None:
            if not isinstance(submission_reference, str):
                return _refuse(
                    "INVALID_SUBMISSION_REFERENCE",
                    "submission_reference must be text.",
                    "submission_reference",
                )
            submission = self.config.submissions.get(submission_reference)
            if submission is None:
                return _refuse(
                    "SUBMISSION_NOT_FOUND",
                    "No submission %s exists." % submission_reference,
                    "submission_reference",
                )
            if vendor_bill_number is not None:
                if self._business_key(submission) != vendor_bill_number:
                    return _refuse(
                        "LOOKUP_MISMATCH",
                        "Submission %s is not for business key %s."
                        % (submission_reference, vendor_bill_number),
                        "vendor_bill_number",
                    )
            if period is not None and submission.period != period:
                return _refuse(
                    "LOOKUP_MISMATCH",
                    "Submission %s is in period %s, not %s."
                    % (submission_reference, submission.period, period),
                    "period",
                )
            matches = [submission]
        else:
            if not isinstance(vendor_bill_number, str):
                return _refuse(
                    "INVALID_BILL_NUMBER",
                    "vendor_bill_number must be text.",
                    "vendor_bill_number",
                )
            for submission in self.config.submissions.values():
                if self._business_key(submission) != vendor_bill_number:
                    continue
                if period is not None and submission.period != period:
                    continue
                matches.append(submission)
            if not matches:
                return _refuse(
                    "SUBMISSION_NOT_FOUND",
                    "No submission exists for vendor_bill_number %s in period %s."
                    % (vendor_bill_number, period),
                    "vendor_bill_number",
                )
        matches.sort(
            key=lambda row: (row.received_at, row.submission_reference), reverse=True
        )
        upstream = None
        for candidate in matches:
            if candidate.status != "recorded":
                continue
            if upstream is None or candidate.created_at < upstream.created_at:
                upstream = candidate
        payload = {
            "upstream_fact": (
                upstream.submission_reference if upstream is not None else None
            ),
            "submissions": [self._submission_public(row) for row in matches],
        }
        bill = None
        for row in matches:
            if row.document_type == "bill":
                bill = row
                break
        if bill is not None:
            credits = []
            notices = []
            for row in self.config.submissions.values():
                if row.supplier_reference != bill.supplier_reference:
                    continue
                if row.period != bill.period:
                    continue
                if (
                    row.document_type == "credit_note"
                    and row.applies_to_vendor_bill_number == bill.vendor_bill_number
                ):
                    credits.append(
                        {
                            "submission_reference": row.submission_reference,
                            "vendor_bill_number": row.vendor_bill_number,
                            "applies_to_vendor_bill_number": (
                                row.applies_to_vendor_bill_number
                            ),
                            "status": row.status,
                            "document_date": row.document_date,
                            "stated_total": row.stated_total,
                            "line_total": self._line_total(row),
                            "total_mismatch": self._total_mismatch(row),
                            "stated_credit_status": row.stated_credit_status,
                            "unlinked_bill": self._unlinked_bill(row),
                        }
                    )
                if (
                    row.document_type == "delivery_notice"
                    and row.vendor_bill_number == bill.vendor_bill_number
                ):
                    notices.append(
                        {
                            "submission_reference": row.submission_reference,
                            "supplier_document_number": (
                                row.supplier_document_number
                            ),
                            "status": row.status,
                            "document_date": row.document_date,
                            "lines": self._lines_public(row),
                        }
                    )
            credits.sort(key=lambda row: row["submission_reference"])
            notices.sort(key=lambda row: row["submission_reference"])
            payload["related_credits"] = credits
            payload["related_delivery_notices"] = notices
        return payload

    @tool
    def list_submissions(
        self,
        supplier_reference: Optional[str] = None,
        vendor_bill_number: Optional[str] = None,
        period: Optional[str] = None,
        document_type: Optional[str] = None,
        status: Optional[str] = None,
        received_from: Optional[str] = None,
        received_to: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Search the intake queue by supplier, bill number, period, document type,
        status and received-date window, newest received first, including drafts
        and closed statuses.

        Args:
            supplier_reference: restrict to one supplier master id.
            vendor_bill_number: exact bill or credit number, e.g. NW-4471; also
                matches a delivery notice's own document number.
            period: accounting period YYYY-MM, e.g. 2026-07.
            document_type: bill, credit_note or delivery_notice.
            status: draft, recorded, superseded, withdrawn or duplicate.
            received_from: inclusive lower bound on received_at, ISO-8601 UTC.
            received_to: inclusive upper bound on received_at, ISO-8601 UTC.
            page: 1-based page number, defaults to 1.
            page_size: rows per page, 1-100, defaults to 20.

        Returns:
            items of summary rows (reference, document_type, status, supplier,
            vendor_bill_number, period, document_date, received_at, totals,
            revision, duplicate_candidate) with page, page_size and total; an empty
            match is a successful page with total 0.
        """
        for label, value in (
            ("document_type", document_type),
            ("status", status),
            ("period", period),
            ("supplier_reference", supplier_reference),
            ("vendor_bill_number", vendor_bill_number),
            ("received_from", received_from),
            ("received_to", received_to),
        ):
            if value is not None and not isinstance(value, str):
                return _refuse(
                    "INVALID_FILTER", "%s must be text." % label, label
                )
        if document_type is not None and document_type not in DOCUMENT_TYPES:
            return _refuse(
                "INVALID_DOCUMENT_TYPE",
                "document_type must be one of bill, credit_note, delivery_notice.",
                "document_type",
            )
        if status is not None and status not in SUBMISSION_STATUSES:
            return _refuse(
                "INVALID_STATUS",
                "status must be one of draft, recorded, superseded, withdrawn, "
                "duplicate.",
                "status",
            )
        if period is not None and _parse_period(period) is None:
            return _refuse(
                "INVALID_PERIOD",
                "period %r must be a calendar month written YYYY-MM." % (period,),
                "period",
            )
        lower = None
        if received_from is not None:
            lower = _parse_instant(received_from)
            if lower is None:
                return _refuse(
                    "INVALID_INSTANT",
                    "received_from must be an ISO-8601 UTC instant.",
                    "received_from",
                )
        upper = None
        if received_to is not None:
            upper = _parse_instant(received_to)
            if upper is None:
                return _refuse(
                    "INVALID_INSTANT",
                    "received_to must be an ISO-8601 UTC instant.",
                    "received_to",
                )
        if not _is_int(page) or page < 1:
            return _refuse(
                "INVALID_PAGE", "page must be an integer of 1 or more.", "page"
            )
        if not _is_int(page_size) or page_size < 1 or page_size > 100:
            return _refuse(
                "INVALID_PAGE_SIZE",
                "page_size must be an integer between 1 and 100.",
                "page_size",
            )
        rows = []
        for submission in self.config.submissions.values():
            if (
                supplier_reference is not None
                and submission.supplier_reference != supplier_reference
            ):
                continue
            if vendor_bill_number is not None:
                if vendor_bill_number not in (
                    submission.vendor_bill_number,
                    submission.supplier_document_number,
                ):
                    continue
            if period is not None and submission.period != period:
                continue
            if document_type is not None and submission.document_type != document_type:
                continue
            if status is not None and submission.status != status:
                continue
            moment = _parse_instant(submission.received_at)
            if lower is not None and (moment is None or moment < lower):
                continue
            if upper is not None and (moment is None or moment > upper):
                continue
            rows.append(submission)
        rows.sort(
            key=lambda row: (row.received_at, row.submission_reference), reverse=True
        )
        start = (page - 1) * page_size
        return {
            "items": [
                self._submission_summary(row) for row in rows[start : start + page_size]
            ],
            "page": page,
            "page_size": page_size,
            "total": len(rows),
        }

    @tool
    def list_submission_events(
        self,
        submission_reference: Optional[str] = None,
        vendor_bill_number: Optional[str] = None,
        period: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Read the append-only trail for one submission or for a whole vendor
        bill number, oldest event first, including events of superseded, withdrawn
        and duplicate submissions.

        Args:
            submission_reference: read the trail of this submission only.
            vendor_bill_number: read the trail of every arrival for this business
                key, e.g. NW-4471 or CN-118; also matches a delivery notice's own
                document number.
            period: optional YYYY-MM to narrow a business-key trail.
            page: 1-based page number, defaults to 1.
            page_size: rows per page, 1-100, defaults to 20.

        Returns:
            items of events (event_id, submission_reference, vendor_bill_number,
            period, event_type, field_name, previous_value, new_value,
            reason_code, note, actor, occurred_at, occurred_at_local) with page,
            page_size and total; an empty trail is a successful page.
        """
        if submission_reference is None and vendor_bill_number is None:
            return _refuse(
                "LOOKUP_REQUIRED",
                "Supply submission_reference or vendor_bill_number.",
                "submission_reference",
            )
        for label, value in (
            ("submission_reference", submission_reference),
            ("vendor_bill_number", vendor_bill_number),
            ("period", period),
        ):
            if value is not None and not isinstance(value, str):
                return _refuse(
                    "INVALID_FILTER", "%s must be text." % label, label
                )
        if period is not None and _parse_period(period) is None:
            return _refuse(
                "INVALID_PERIOD",
                "period %r must be a calendar month written YYYY-MM." % (period,),
                "period",
            )
        if not _is_int(page) or page < 1:
            return _refuse(
                "INVALID_PAGE", "page must be an integer of 1 or more.", "page"
            )
        if not _is_int(page_size) or page_size < 1 or page_size > 100:
            return _refuse(
                "INVALID_PAGE_SIZE",
                "page_size must be an integer between 1 and 100.",
                "page_size",
            )
        wanted = None
        if submission_reference is not None:
            if self.config.submissions.get(submission_reference) is None and not any(
                row.submission_reference == submission_reference
                for row in self.config.events.values()
            ):
                return _refuse(
                    "SUBMISSION_NOT_FOUND",
                    "No submission or event trail exists for %s."
                    % submission_reference,
                    "submission_reference",
                )
            wanted = {submission_reference}
        else:
            wanted = set()
            for submission in self.config.submissions.values():
                if vendor_bill_number not in (
                    submission.vendor_bill_number,
                    submission.supplier_document_number,
                ):
                    continue
                if period is not None and submission.period != period:
                    continue
                wanted.add(submission.submission_reference)
            if not wanted:
                return {
                    "items": [],
                    "page": page,
                    "page_size": page_size,
                    "total": 0,
                }
        rows = []
        for event in self.config.events.values():
            if event.submission_reference not in wanted:
                continue
            if (
                submission_reference is None
                and period is not None
                and event.period != period
            ):
                continue
            rows.append(event)
        rows.sort(key=lambda row: (row.occurred_at, row.event_id))
        start = (page - 1) * page_size
        return {
            "items": [
                self._event_public(row) for row in rows[start : start + page_size]
            ],
            "page": page,
            "page_size": page_size,
            "total": len(rows),
        }


TOOL_CLASS = VendorPortal


# --------------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------------- #
def _seed_suppliers() -> Dict[str, Supplier]:
    rows = [
        Supplier(
            supplier_reference="SUP-0001",
            supplier_account_number="NW-10042",
            display_name="Northwind Supplies",
            company_name="Northwind Supplies LLC",
            primary_email="ap@northwindsupplies.example",
            active=True,
        ),
        Supplier(
            supplier_reference="SUP-0002",
            supplier_account_number="HC-20731",
            display_name="Harbor Cleaning Co.",
            company_name="Harbor Cleaning Company Inc.",
            primary_email="billing@harborcleaning.example",
            active=True,
        ),
        Supplier(
            supplier_reference="SUP-0003",
            supplier_account_number="VS-33108",
            display_name="Valley Safety Equipment",
            company_name="Valley Safety Equipment Corp.",
            primary_email="ar@valleysafety.example",
            active=True,
        ),
        Supplier(
            supplier_reference="SUP-0004",
            supplier_account_number="OL-45012",
            display_name="Old Line Paper",
            company_name="Old Line Paper Products LLC",
            primary_email="accounts@oldlinepaper.example",
            active=False,
        ),
    ]
    return {row.supplier_reference: row for row in rows}


BILL_LINES = [
    (1, "Paper towels, roll (case of 12)", "TOWEL-ROLL-12", 10, "CS", 12.00),
    (2, "Hand sanitizer, 1L (pack of 6)", "SAN-1L-6", 5, "PK", 20.00),
    (3, "Trash liners, 33 gal (case of 100)", "LINER-33-100", 8, "CS", 25.00),
    (4, "Glass cleaner, 32 oz (case of 12)", "GLASS-32-12", 4, "CS", 30.00),
    (5, "Floor pads, 20 in (pack of 5)", "PAD-20-5", 3, "PK", 40.00),
    (6, "Latex-free gloves, small (case of 100)", "NITRILE-GLV-S", 10, "CS", 9.60),
    (7, "Nitrile gloves, medium (case of 100)", "NITRILE-GLV-M", 10, "CS", 9.60),
    (8, "Nitrile gloves, large (case of 100)", "NITRILE-GLV-L", 10, "CS", 9.60),
    (9, "Safety goggles, clear", "GOGGLE-CLR", 20, "EA", 6.00),
    (10, "Nitrile gloves, xlarge (case of 100)", "NITRILE-GLV-XL", 10, "CS", 9.60),
    (11, "Spill absorbent pads (case of 50)", "ABSORB-50", 5, "CS", 40.00),
    (12, "Disinfectant concentrate, 1 gal", "DISINF-1G", 20, "EA", 23.80),
]


def _seed_submissions() -> Dict[str, Submission]:
    """Opening recorded bill NW-4471, delivery notice DN-3312 and credit CN-118."""
    bill_lines: List[BillSubmissionLine] = []
    for number, description, sku, quantity, unit, price in BILL_LINES:
        bill_lines.append(
            BillSubmissionLine(
                line_number=number,
                supplier_line_reference="L%02d" % number,
                sku=sku,
                description=description,
                quantity=float(quantity),
                ordered_quantity=float(quantity),
                unit_of_measure=unit,
                unit_price=float(price),
                amount=_line_amount(float(quantity), float(price)),
                note=None,
            )
        )
    bill = Submission(
        submission_reference="SUB-000101",
        document_type="bill",
        supplier_reference="SUP-0001",
        vendor_bill_number="NW-4471",
        applies_to_vendor_bill_number=None,
        period="2026-07",
        supplier_document_number="NW-4471",
        document_date="2026-07-06",
        due_date="2026-08-05",
        received_at="2026-07-13T23:22:41Z",
        source_channel="portal_upload",
        currency="USD",
        status="recorded",
        revision=1,
        stated_total=1840.00,
        stated_credit_status="not_stated",
        referenced_credit_numbers=["CN-118"],
        referenced_delivery_notice_numbers=["DN-3312"],
        bill_lines=bill_lines,
        note=(
            "Supplier submission received 2026-07-13; delivery notice DN-3312 attached"
        ),
        created_at="2026-07-13T23:22:41Z",
        updated_at="2026-07-13T23:22:41Z",
    )

    delivery = Submission(
        submission_reference="SUB-000103",
        document_type="delivery_notice",
        supplier_reference="SUP-0001",
        vendor_bill_number="NW-4471",
        period="2026-07",
        supplier_document_number="DN-3312",
        document_date="2026-07-08",
        received_at="2026-07-13T23:25:02Z",
        source_channel="paper_scan",
        status="recorded",
        revision=1,
        delivery_lines=[
            DeliveryNoticeLine(
                line_number=7,
                bill_line_number=7,
                description="Nitrile gloves, medium (case of 100)",
                sku="NITRILE-GLV-M",
                ordered_quantity=10.0,
                delivered_quantity=8.0,
                unit_of_measure="CS",
                condition_code="short",
                excess_flagged=False,
                note=None,
            )
        ],
        note="Delivery note DN-3312 scanned with the bill",
        created_at="2026-07-13T23:25:02Z",
        updated_at="2026-07-13T23:25:02Z",
    )

    credit = Submission(
        submission_reference="SUB-000102",
        document_type="credit_note",
        supplier_reference="SUP-0001",
        vendor_bill_number="CN-118",
        applies_to_vendor_bill_number="NW-4471",
        period="2026-07",
        supplier_document_number="CN-118",
        document_date="2026-07-14",
        received_at="2026-07-14T16:03:12Z",
        source_channel="email_attachment",
        status="recorded",
        revision=1,
        stated_total=19.20,
        stated_credit_status="unapplied",
        credit_lines=[
            CreditNoteLine(
                line_number=1,
                description="Short shipment on NW-4471 line 7 (2 of 10 units)",
                quantity=2.0,
                unit_of_measure="CS",
                unit_price=9.60,
                amount=19.20,
                credit_reason_code="short_shipment",
                related_bill_line_number=7,
                note=None,
            )
        ],
        note="Issued by supplier 2026-07-14; supplier states unapplied",
        created_at="2026-07-14T16:03:12Z",
        updated_at="2026-07-14T16:03:12Z",
    )

    return {
        bill.submission_reference: bill,
        credit.submission_reference: credit,
        delivery.submission_reference: delivery,
    }


def _seed_files() -> Dict[str, SubmissionFile]:
    files = [
        SubmissionFile(
            file_reference="FILE-000301",
            submission_reference="SUB-000101",
            file_version=1,
            file_name="NW-4471-northwind-2026-07-06.pdf",
            content_type="application/pdf",
            size_bytes=204800,
            checksum_sha256=(
                "3a7bd3e2360a3d29eea436fcfb7e44c735d117c42d1c1835420b6b9942dd4f1b"
            ),
            category="invoice",
            note="Bill NW-4471 as uploaded to the portal",
            uploaded_at="2026-07-13T23:22:41Z",
        ),
        SubmissionFile(
            file_reference="FILE-000302",
            submission_reference="SUB-000103",
            file_version=1,
            file_name="DN-3312-northwind-2026-07-08.pdf",
            content_type="application/pdf",
            size_bytes=184320,
            checksum_sha256=(
                "9f2c4c1b7d5a6e3f8091a2b3c4d5e6f708192a3b4c5d6e7f80912a3b4c5d6e7f"
            ),
            category="delivery_note",
            note="Delivery notice for NW-4471",
            uploaded_at="2026-07-13T23:25:02Z",
        ),
        SubmissionFile(
            file_reference="FILE-000303",
            submission_reference="SUB-000102",
            file_version=1,
            file_name="CN-118-northwind-2026-07-14.pdf",
            content_type="application/pdf",
            size_bytes=96256,
            checksum_sha256=(
                "5c1f8d0e2a4b6c8d0e2f4a6b8c0d2e4f6a8b0c2d4e6f8a0b2c4d6e8f0a2b4c6d"
            ),
            category="credit_note",
            note="Credit note CN-118 as emailed by the supplier",
            uploaded_at="2026-07-14T16:03:12Z",
        ),
    ]
    return {row.file_reference: row for row in files}


def _seed_events() -> Dict[str, SubmissionEvent]:
    rows = [
        SubmissionEvent(
            event_id="EVT-0000901",
            submission_reference="SUB-000101",
            vendor_bill_number="NW-4471",
            period="2026-07",
            event_type="recorded",
            new_value="recorded",
            note="Bill received by portal upload",
            occurred_at="2026-07-13T23:22:41Z",
            occurred_at_local="2026-07-13T16:22:41-07:00",
        ),
        SubmissionEvent(
            event_id="EVT-0000902",
            submission_reference="SUB-000101",
            vendor_bill_number="NW-4471",
            period="2026-07",
            event_type="file_attached",
            new_value="FILE-000301",
            occurred_at="2026-07-13T23:22:41Z",
            occurred_at_local="2026-07-13T16:22:41-07:00",
        ),
        SubmissionEvent(
            event_id="EVT-0000903",
            submission_reference="SUB-000102",
            vendor_bill_number="CN-118",
            period="2026-07",
            event_type="recorded",
            new_value="recorded",
            note="Credit note received by email",
            occurred_at="2026-07-14T16:03:12Z",
            occurred_at_local="2026-07-14T09:03:12-07:00",
        ),
        SubmissionEvent(
            event_id="EVT-0000904",
            submission_reference="SUB-000103",
            vendor_bill_number="NW-4471",
            period="2026-07",
            event_type="recorded",
            new_value="recorded",
            note="Delivery notice scanned",
            occurred_at="2026-07-13T23:25:02Z",
            occurred_at_local="2026-07-13T16:25:02-07:00",
        ),
    ]
    return {row.event_id: row for row in rows}


def _opening_state() -> dict:
    return {
        "current_time": OPENING_INSTANT,
        "submission_seq": 3,
        "file_seq": 3,
        "event_seq": 4,
    }


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring (links and derived copies)."""
    suppliers = after.get("suppliers") or {}
    submissions = after.get("submissions") or {}
    files = after.get("files") or {}
    events = after.get("events") or {}

    for reference, submission in submissions.items():
        supplier_reference = submission.get("supplier_reference")
        if supplier_reference not in suppliers:
            raise ValueError(
                "submission %s has supplier_reference %r which is not a known "
                "supplier; use one of %s"
                % (reference, supplier_reference, sorted(suppliers))
            )
        if submission.get("submission_reference") != reference:
            raise ValueError(
                "submission keyed %s stores submission_reference %r; the key must "
                "equal the field"
                % (reference, submission.get("submission_reference"))
            )
        for pointer in (
            "supersedes_submission_reference",
            "superseded_by_submission_reference",
            "duplicate_of_submission_reference",
        ):
            target = submission.get(pointer)
            if target is not None and target not in submissions:
                raise ValueError(
                    "submission %s field %s names %r which is not a known "
                    "submission" % (reference, pointer, target)
                )
        document_date = submission.get("document_date")
        period = submission.get("period")
        if document_date and period:
            expected = document_date[:7]
            if period != expected:
                raise ValueError(
                    "submission %s period %r must equal the calendar month of "
                    "document_date %r (%r)"
                    % (reference, period, document_date, expected)
                )
        stated = submission.get("stated_total")
        lines = (
            submission.get("bill_lines")
            or submission.get("credit_lines")
            or []
        )
        if lines and submission.get("document_type") in ("bill", "credit_note"):
            total = Decimal("0")
            for line in lines:
                total += Decimal(str(line.get("amount", 0)))
            if stated is not None and Decimal(str(stated)).quantize(CENT) != total:
                # total_mismatch is a permitted, visible disagreement; no error.
                pass

    for reference, row in files.items():
        submission_reference = row.get("submission_reference")
        if submission_reference not in submissions:
            raise ValueError(
                "file %s names submission_reference %r which is not a known "
                "submission" % (reference, submission_reference)
            )
        if row.get("file_reference") != reference:
            raise ValueError(
                "file keyed %s stores file_reference %r; the key must equal the "
                "field" % (reference, row.get("file_reference"))
            )

    for reference, row in events.items():
        submission_reference = row.get("submission_reference")
        if not isinstance(submission_reference, str) or not submission_reference:
            raise ValueError(
                "event %s must name the submission_reference it belongs to"
                % reference
            )

    if mode in ("seed", "advance"):
        for reference, submission in (before.get("submissions") or {}).items():
            prior = submission.get("status")
            if prior in ("superseded", "withdrawn", "duplicate"):
                now = (submissions.get(reference) or {}).get("status")
                if now not in (None, prior):
                    raise ValueError(
                        "submission %s is closed as %r and its status may not be "
                        "changed to %r" % (reference, prior, now)
                    )
    return None
