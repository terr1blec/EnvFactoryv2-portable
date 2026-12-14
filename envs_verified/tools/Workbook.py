"""Workbook member: the Riverton accounts office July 2026 reconciliation workbook."""

from __future__ import annotations

import builtins
import json
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# constants
# ---------------------------------------------------------------------------

SPREADSHEET_ID = "wb-riverton-close-2026"
TZ = "America/Los_Angeles"
LOCAL_OFFSET = timedelta(hours=-7)

EXCEPTION_CODES = [
    "QTY_SHORT",
    "QTY_EXCESS",
    "NO_RECEIPT",
    "CREDIT_UNAPPLIED",
    "CREDIT_ISSUED_AFTER_APPROVAL",
    "FREIGHT_UNMATCHED",
    "LEDGER_DIFF",
    "DUPLICATE_BILL",
]
RETURN_REASON_CODES = [
    "LEDGER_MISMATCH",
    "UNDOCUMENTED_EXCEPTION",
    "MISSING_RECEIPT",
    "WRONG_VERSION",
    "OTHER",
]
CORRECTION_REASON_CODES = ["MISKEYED_VALUE", "WRONG_SOURCE_VALUE", "WRONG_EXCEPTION_ROW"]

PERIODS = {
    "2026-07": {"sheet_title": "Jul-2026", "sheet_id": 174301, "index": 1,
                "fiscal_month_end": "2026-07-31", "is_open": True},
    "2026-06": {"sheet_title": "Jun-2026", "sheet_id": 174250, "index": 0,
                "fiscal_month_end": "2026-06-30", "is_open": False},
}

# A1 layout, per period tab
LINE_HEADER_ROW = 9
LINE_FIRST_ROW = 10
SUMMARY_RANGE = "A22:K27"
EXCEPTION_HEADER_ROW = 29
EXCEPTION_FIRST_ROW = 30
EXCEPTION_LAST_ROW = 35
RECEIPT_HEADER_ROW = 43
RECEIPT_FIRST_ROW = 44
RECEIPT_LAST_ROW = 200
ROW_COUNT = 200
COLUMN_COUNT = 16
FROZEN_ROW_COUNT = 3


# ---------------------------------------------------------------------------
# models
# ---------------------------------------------------------------------------

class NamedRange(BaseModel):
    named_range_id: str
    name: str
    sheet_title: str
    range: str


class Sheet(BaseModel):
    sheet_id: int
    title: str
    index: int
    row_count: int = ROW_COUNT
    column_count: int = COLUMN_COUNT
    frozen_row_count: int = FROZEN_ROW_COUNT
    summary_range: str
    receipt_log_range: str
    is_open: bool


class BillLine(BaseModel):
    bill_line_number: int
    description: str
    ordered_quantity: Optional[int] = None
    billed_quantity: int
    unit_price_usd: float
    billed_amount_usd: float
    received_quantity: Optional[float] = None
    receipt_reference: str = ""
    line_note: str = ""
    cell_range: str


class ExceptionRow(BaseModel):
    exception_ref: str
    slot: int
    bill_line: int
    code: str
    note: str = ""
    variance_amount_usd: Optional[float] = None
    state: Literal["OPEN", "EXPLAINED"] = "OPEN"
    explained_at: str = ""
    row_range: str


class ClearedException(BaseModel):
    exception_ref: str
    bill_line: int
    code: str
    note: str = ""
    variance_amount_usd: Optional[float] = None
    state: Literal["OPEN", "EXPLAINED"] = "OPEN"
    cleared_at: str


class ReceiptLogEntry(BaseModel):
    receipt_reference: str
    vendor_bill_number: str
    period: str
    bill_line: int
    received_quantity: float
    received_date: str
    row_range: str


class StandingEntry(BaseModel):
    standing: str
    occurred_at: str
    approval_id: str = ""
    evidence_ref: str = ""


class ReconciliationVersion(BaseModel):
    reconciliation_version: str
    version_sequence: int
    vendor_bill_number: str
    period: str
    status: Literal["SUBMITTED", "APPROVED", "RETURNED", "REOPENED", "SUPERSEDED", "STALE"] = "SUBMITTED"
    approval_standing: str = "AWAITING_APPROVAL"
    submitted_at: str
    submitted_at_local: str
    submitted_by: str = "bookkeeper"
    sheet_title: str
    block_range: str
    currency: str = "USD"
    billed_total_usd: float
    matched_total_usd: float
    credit_reference: str = ""
    credit_applied_usd: float = 0.0
    reconciled_total_usd: float
    ledger_post_credit_balance_usd: float
    difference_usd: float
    open_exception_count: int = 0
    exceptions: List[ExceptionRow] = Field(default_factory=list)
    formula_errors: List["FormulaError"] = Field(default_factory=list)
    cell_snapshot: "CellSnapshot"
    return_reason_code: str = ""
    return_note: str = ""
    approval_id: str = ""
    superseded_by: str = ""
    standing_history: List[StandingEntry] = Field(default_factory=list)


class FormulaError(BaseModel):
    cell: str
    type: str
    message: str


class SummarySnapshot(BaseModel):
    billed_total_usd: float
    matched_total_usd: float
    credit_reference: str = ""
    credit_applied_usd: float = 0.0
    reconciled_total_usd: float
    ledger_post_credit_balance_usd: float
    difference_usd: float
    open_exception_rows: int
    status: str


class CellSnapshot(BaseModel):
    line_range: str
    summary_range: str
    exception_range: str
    lines: List[List[str]] = Field(default_factory=list)
    exceptions: List[List[str]] = Field(default_factory=list)
    summary: SummarySnapshot


class ReconciliationBlock(BaseModel):
    vendor_bill_number: str
    period: str
    vendor_name: str
    bill_date: str
    due_date: str
    currency: str = "USD"
    sheet_title: str
    block_range: str
    line_range: str
    exception_range: str
    summary_cells: Dict[str, str]
    lines: List[BillLine] = Field(default_factory=list)
    credit_reference: str = ""
    credit_applied_usd: Optional[float] = None
    ledger_post_credit_balance_usd: Optional[float] = None
    approval_standing: str = "NOT_SUBMITTED"
    current_version: str = ""
    exception_counter: int = 0
    version_counter: int = 0
    exception_rows: List[ExceptionRow] = Field(default_factory=list)
    cleared_exceptions: List[ClearedException] = Field(default_factory=list)
    reopened_at: str = ""
    reopened_seq: int = 0
    stale_version_labels: List[str] = Field(default_factory=list)


class WorkbookEvent(BaseModel):
    event_id: str
    event_type: str
    vendor_bill_number: str = ""
    period: str = ""
    reconciliation_version: str = ""
    occurred_at: str
    occurred_at_local: str
    actor: str = "bookkeeper"
    range: str = ""
    before: str = ""
    after: str = ""
    reason_code: str = ""
    note: str = ""


class MainModel(BaseModel):
    spreadsheet_id: str = SPREADSHEET_ID
    title: str = "Riverton AP Close 2026"
    locale: str = "en_US"
    time_zone: str = TZ
    open_period: str = "2026-07"
    current_time: str = "2026-07-20T14:00:00+00:00"
    sheets: Dict[str, Sheet] = Field(default_factory=dict)
    named_ranges: List[NamedRange] = Field(default_factory=list)
    blocks: Dict[str, ReconciliationBlock] = Field(default_factory=dict)
    receipt_log: Dict[str, ReceiptLogEntry] = Field(default_factory=dict)
    receipt_log_order: List[str] = Field(default_factory=list)
    versions: Dict[str, ReconciliationVersion] = Field(default_factory=dict)
    events: Dict[str, WorkbookEvent] = Field(default_factory=dict)
    event_order: List[str] = Field(default_factory=list)
    event_seq: int = 0


ReconciliationVersion.model_rebuild()
MainModel.model_rebuild()

DATABASE_SCHEMA = [NamedRange, Sheet, BillLine, ExceptionRow, ClearedException,
                   ReceiptLogEntry, StandingEntry, FormulaError, SummarySnapshot,
                   CellSnapshot, ReconciliationVersion, ReconciliationBlock,
                   WorkbookEvent, MainModel]

AUTHORING_POLICY = {
    "seed": ["/sheets", "/named_ranges", "/blocks", "/receipt_log", "/receipt_log_order",
             "/versions"],
    "advance": [],
    "protected": ["/spreadsheet_id", "/title", "/locale", "/time_zone", "/open_period"],
    "collections": {
        "/receipt_log": {"key": "receipt_reference"},
        "/versions": {"key": "reconciliation_version"},
    },
}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _money(value: float) -> float:
    return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _dec(value: float) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _parse_instant(text: str) -> Optional[datetime]:
    if not isinstance(text, str) or not text.strip():
        return None
    raw = text.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _utc_text(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _local_text(dt: datetime) -> str:
    return dt.astimezone(timezone(LOCAL_OFFSET)).strftime("%Y-%m-%dT%H:%M:%S-07:00")


def _quote(sheet_title: str) -> str:
    return "'" + sheet_title + "'"


def _a1(sheet_title: str, cells: str) -> str:
    return _quote(sheet_title) + "!" + cells


def _col_letter(index: int) -> str:
    return "ABCDEFGHIJKLMNOPQRSTUVWXYZ"[index]


def _error(code: int, status: str, message: str, field: Optional[str] = None) -> dict:
    err = {"code": code, "status": status, "message": message}
    if field:
        err["field"] = field
    return {"error": err}


def _as_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float):
        if value == int(value):
            return str(int(value))
        return repr(value)
    return str(value)


def _num_text(value: Optional[float]) -> str:
    if value is None:
        return ""
    return _as_text(_money(value))


def _formula_flag(line: BillLine) -> str:
    if line.ordered_quantity is None:
        return ""
    if line.received_quantity is None:
        return "NO_RECEIPT"
    if line.received_quantity < line.ordered_quantity:
        return "QTY_SHORT"
    if line.received_quantity > line.ordered_quantity:
        return "QTY_EXCESS"
    return ""


def _formula_matched(line: BillLine) -> float:
    if line.received_quantity is None:
        return _money(line.billed_amount_usd)
    return _money(float(_dec(line.received_quantity) * _dec(line.unit_price_usd)))


def _block_key(vendor_bill_number: str, period: str) -> str:
    return vendor_bill_number + "|" + period


class _Refusal(Exception):
    """A controlled refusal carrying the workbook's native error envelope."""

    def __init__(self, code: int, status: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.status = status
        self.message = message
        self.field = field

    def payload(self) -> dict:
        return _error(self.code, self.status, self.message, self.field)


def _require_number(value, field: str, minimum: Optional[float] = None,
                    maximum: Optional[float] = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal(400, "INVALID_ARGUMENT", f"{field} must be a JSON number", field)
    try:
        number = float(value)
    except (OverflowError, ValueError):
        raise _Refusal(400, "INVALID_ARGUMENT", f"{field} must be a finite number", field)
    if number != number or number in (float("inf"), float("-inf")):
        raise _Refusal(400, "INVALID_ARGUMENT", f"{field} must be a finite number", field)
    if minimum is not None and number < minimum:
        raise _Refusal(400, "INVALID_ARGUMENT", f"{field} must be >= {minimum}", field)
    if maximum is not None and number > maximum:
        raise _Refusal(400, "INVALID_ARGUMENT", f"{field} must be <= {maximum}", field)
    return number


def _coerce_number(value, field: str, minimum: Optional[float] = None,
                   maximum: Optional[float] = None) -> float:
    """Accept a JSON number or numeric cell text (USER_ENTERED) as a finite number."""
    if isinstance(value, bool):
        raise _Refusal(400, "INVALID_ARGUMENT", f"{field} must be a number", field)
    if isinstance(value, (int, float)):
        return _require_number(value, field, minimum, maximum)
    if isinstance(value, str):
        try:
            parsed = Decimal(value.strip())
        except (InvalidOperation, AttributeError):
            raise _Refusal(400, "INVALID_ARGUMENT", f"{field} must be a number", field)
        if not parsed.is_finite():
            raise _Refusal(400, "INVALID_ARGUMENT", f"{field} must be a finite number", field)
        try:
            number = float(parsed)
        except (OverflowError, ValueError):
            raise _Refusal(400, "INVALID_ARGUMENT", f"{field} must be a finite number", field)
        if number != number or number in (float("inf"), float("-inf")):
            raise _Refusal(400, "INVALID_ARGUMENT", f"{field} must be a finite number", field)
        if minimum is not None and number < minimum:
            raise _Refusal(400, "INVALID_ARGUMENT", f"{field} must be >= {minimum}", field)
        if maximum is not None and number > maximum:
            raise _Refusal(400, "INVALID_ARGUMENT", f"{field} must be <= {maximum}", field)
        return number
    raise _Refusal(400, "INVALID_ARGUMENT", f"{field} must be a number", field)


class Workbook:
    """The Riverton accounts office reconciliation workbook."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)
        if not self.config.sheets:
            self._install_opening_state()

    # ------------------------------------------------------------------
    # opening fixtures
    # ------------------------------------------------------------------

    def _install_opening_state(self) -> None:
        cfg = self.config
        for period, meta in PERIODS.items():
            title = meta["sheet_title"]
            cfg.sheets[title] = Sheet(
                sheet_id=meta["sheet_id"], title=title, index=meta["index"],
                summary_range=_a1(title, "A3:P4"),
                receipt_log_range=_a1(title, "A43:F200"),
                is_open=meta["is_open"],
            )
        cfg.named_ranges = [
            NamedRange(named_range_id="nr-1", name="July_Close", sheet_title="Jul-2026",
                       range=_a1("Jul-2026", "A1:P200")),
            NamedRange(named_range_id="nr-2", name="June_Close", sheet_title="Jun-2026",
                       range=_a1("Jun-2026", "A1:P200")),
        ]

        july_specs = [
            ("Copy paper, case", 10, 10, 42.0),
            ("Cardstock, ream", 20, 20, 13.0),
            ("Toner cartridge, black", 6, 6, 90.0),
            ("Toner cartridge, color", 4, 4, 120.0),
            ("Shipping labels, roll", 12, 12, 15.0),
            ("Packing tape, case", 6, 6, 35.0),
            ("Nitrile gloves, box", 10, 10, 42.0),
            ("Safety glasses, pair", 20, 20, 15.0),
            ("Pallet wrap, roll", 8, 8, 30.0),
            ("Work gloves, pair", 10, 10, 33.0),
            ("Binder clips, box", 22, 22, 10.0),
            ("Shipping cartons, bundle", 20, 20, 61.0),
        ]
        july_refs = {1: "RCP-2026-07-0021", 2: "RCP-2026-07-0022", 3: "RCP-2026-07-0023",
                     4: "RCP-2026-07-0024", 5: "RCP-2026-07-0025", 6: "RCP-2026-07-0026",
                     8: "RCP-2026-07-0027", 9: "RCP-2026-07-0028", 10: "RCP-2026-07-0029",
                     11: "RCP-2026-07-0030", 12: "RCP-2026-07-0031"}
        july_received = {}
        for number, ref in july_refs.items():
            ordered = july_specs[number - 1][1]
            july_received[number] = (float(ordered), ref, "")
        july_exceptions = [
            {"bill_line": 7, "code": "QTY_SHORT", "variance": 84.0},
            {"bill_line": 7, "code": "CREDIT_UNAPPLIED", "variance": 84.0},
        ]
        july = self._build_block("NW-4471", "2026-07", "Northwind Supplies", "2026-07-06",
                                 "2026-08-05", july_specs, july_received, "", None, None,
                                 july_exceptions)
        cfg.blocks[_block_key("NW-4471", "2026-07")] = july

        june_specs = [
            ("Archive boxes", 10, 10, 4.5),
            ("Toner, colour", 2, 2, 129.0),
            ("Freight", None, 1, 18.0),
        ]
        june_received = {1: (10.0, "RCP-2026-06-0011", ""), 2: (2.0, "RCP-2026-06-0012", "")}
        june = self._build_block("NW-4402", "2026-06", "Cascade Office Supply", "2026-06-18",
                                 "2026-07-18", june_specs, june_received, "", None, None, [])
        june.ledger_post_credit_balance_usd = _money(
            sum(_dec(line.billed_amount_usd) for line in june.lines))
        cfg.blocks[_block_key("NW-4402", "2026-06")] = june

        receipts = [
            ("RCP-2026-06-0011", "NW-4402", "2026-06", 1, 10.0, "2026-06-24"),
            ("RCP-2026-06-0012", "NW-4402", "2026-06", 2, 2.0, "2026-06-24"),
            ("RCP-2026-07-0021", "NW-4471", "2026-07", 1, 10.0, "2026-07-14"),
            ("RCP-2026-07-0022", "NW-4471", "2026-07", 2, 20.0, "2026-07-14"),
            ("RCP-2026-07-0023", "NW-4471", "2026-07", 3, 6.0, "2026-07-14"),
            ("RCP-2026-07-0024", "NW-4471", "2026-07", 4, 4.0, "2026-07-15"),
            ("RCP-2026-07-0025", "NW-4471", "2026-07", 5, 12.0, "2026-07-15"),
            ("RCP-2026-07-0026", "NW-4471", "2026-07", 6, 6.0, "2026-07-15"),
            ("RCP-2026-07-0027", "NW-4471", "2026-07", 8, 20.0, "2026-07-16"),
            ("RCP-2026-07-0028", "NW-4471", "2026-07", 9, 8.0, "2026-07-16"),
            ("RCP-2026-07-0029", "NW-4471", "2026-07", 10, 10.0, "2026-07-17"),
            ("RCP-2026-07-0030", "NW-4471", "2026-07", 11, 22.0, "2026-07-17"),
            ("RCP-2026-07-0031", "NW-4471", "2026-07", 12, 20.0, "2026-07-17"),
        ]
        row = RECEIPT_FIRST_ROW
        for ref, bill, period, line, qty, date in receipts:
            title = PERIODS[period]["sheet_title"]
            cfg.receipt_log[ref] = ReceiptLogEntry(
                receipt_reference=ref, vendor_bill_number=bill, period=period,
                bill_line=line, received_quantity=qty, received_date=date,
                row_range=_a1(title, f"A{row}:F{row}"))
            cfg.receipt_log_order.append(ref)
            row += 1

    def _build_block(self, bill: str, period: str, vendor: str, bill_date: str, due_date: str,
                     specs: list, received: dict, credit_reference: str,
                     credit_applied: Optional[float], ledger_balance: Optional[float],
                     exception_specs: list) -> ReconciliationBlock:
        title = PERIODS[period]["sheet_title"]
        lines: List[BillLine] = []
        for number, (desc, ordered, billed_qty, unit_price) in enumerate(specs, start=1):
            row = LINE_FIRST_ROW + number - 1
            qty, ref, note = received.get(number, (None, "", ""))
            amount = _money(float(Decimal(str(unit_price)) * Decimal(billed_qty)))
            lines.append(BillLine(
                bill_line_number=number, description=desc, ordered_quantity=ordered,
                billed_quantity=billed_qty, unit_price_usd=unit_price,
                billed_amount_usd=amount, received_quantity=qty,
                receipt_reference=ref, line_note=note,
                cell_range=_a1(title, f"A{row}:K{row}")))
        block = ReconciliationBlock(
            vendor_bill_number=bill, period=period, vendor_name=vendor, bill_date=bill_date,
            due_date=due_date, sheet_title=title, block_range=_a1(title, "A8:K35"),
            line_range=_a1(title, "A9:K21"), exception_range=_a1(title, "A30:E35"),
            summary_cells={
                "billed_total_usd": "F22", "matched_total_usd": "I22",
                "credit_reference": "B23", "credit_applied_usd": "E23",
                "reconciled_total_usd": "B24", "ledger_post_credit_balance_usd": "B25",
                "difference_usd": "E25", "open_exception_rows": "B26",
                "status": "E26", "approval_standing": "B27", "current_version": "E27",
            },
            lines=lines, credit_reference=credit_reference,
            credit_applied_usd=credit_applied, ledger_post_credit_balance_usd=ledger_balance,
            exception_counter=len(exception_specs))
        for slot, spec in enumerate(exception_specs, start=1):
            row = EXCEPTION_FIRST_ROW + slot - 1
            block.exception_rows.append(ExceptionRow(
                exception_ref=f"{bill}-EX-{slot}", slot=slot, bill_line=spec["bill_line"],
                code=spec["code"], note=spec.get("note", ""),
                variance_amount_usd=spec.get("variance"),
                state="OPEN" if not spec.get("note") else "EXPLAINED",
                row_range=_a1(title, f"A{row}:E{row}")))
        return block

    # ------------------------------------------------------------------
    # derived-cell helpers (single source for every read and write)
    # ------------------------------------------------------------------

    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            parsed = datetime(2026, 7, 20, 14, 0, 0, tzinfo=timezone.utc)
        return parsed

    def _stamps(self) -> tuple:
        now = self._now()
        return _utc_text(now), _local_text(now)

    def _block(self, bill: str, period: str) -> Optional[ReconciliationBlock]:
        return self.config.blocks.get(_block_key(bill, period))

    def _require_block(self, bill: str, period: str) -> ReconciliationBlock:
        if not isinstance(period, str) or period not in PERIODS:
            raise _Refusal(400, "INVALID_ARGUMENT", f"Unknown period: {period}", "period")
        block = self._block(bill, period)
        if block is None:
            raise _Refusal(404, "NOT_FOUND",
                           f"No reconciliation block for vendor bill {bill} in period {period}",
                           "vendor_bill_number")
        return block

    def _require_open(self, block: ReconciliationBlock) -> None:
        if not PERIODS[block.period]["is_open"]:
            raise _Refusal(409, "FAILED_PRECONDITION",
                           f"Period {block.period} is closed; tab {block.sheet_title} is read-only",
                           "period")

    def _require_editable(self, block: ReconciliationBlock) -> None:
        self._require_open(block)
        if block.approval_standing == "AWAITING_APPROVAL":
            raise _Refusal(409, "FAILED_PRECONDITION",
                           f"Block {block.vendor_bill_number} / {block.period} is awaiting approval; "
                           "record the supervisor's return before editing cells",
                           "vendor_bill_number")

    def _period_for_title(self, title: str) -> str:
        for period, meta in PERIODS.items():
            if meta["sheet_title"] == title:
                return period
        raise _Refusal(404, "NOT_FOUND", f"No sheet titled {title}", "range")

    def _block_for_period(self, period: str) -> Optional[ReconciliationBlock]:
        for block in self.config.blocks.values():
            if block.period == period:
                return block
        return None

    def _block_status(self, block: ReconciliationBlock) -> str:
        ledger = block.ledger_post_credit_balance_usd
        if ledger is None:
            return "MISMATCH"
        if _dec(self._reconciled_total(block)) != _dec(ledger):
            return "MISMATCH"
        if self._open_exception_count(block) > 0:
            return "EXCEPTIONS_OPEN"
        return "READY"

    def _billed_total(self, block: ReconciliationBlock) -> float:
        return _money(sum(_dec(line.billed_amount_usd) for line in block.lines))

    def _matched_total(self, block: ReconciliationBlock) -> float:
        return _money(sum(_dec(_formula_matched(line)) for line in block.lines))

    def _credit_applied(self, block: ReconciliationBlock) -> float:
        return _money(block.credit_applied_usd or 0.0)

    def _reconciled_total(self, block: ReconciliationBlock) -> float:
        return _money(self._billed_total(block) - self._credit_applied(block))

    def _difference(self, block: ReconciliationBlock) -> Optional[float]:
        if block.ledger_post_credit_balance_usd is None:
            return None
        return _money(self._reconciled_total(block) - _money(block.ledger_post_credit_balance_usd))

    def _open_exception_count(self, block: ReconciliationBlock) -> int:
        return sum(1 for row in block.exception_rows if not row.note.strip())

    def _summary(self, block: ReconciliationBlock) -> dict:
        return {
            "billed_total_usd": self._billed_total(block),
            "matched_total_usd": self._matched_total(block),
            "credit_reference": block.credit_reference,
            "credit_applied_usd": self._credit_applied(block),
            "reconciled_total_usd": self._reconciled_total(block),
            "ledger_post_credit_balance_usd": block.ledger_post_credit_balance_usd,
            "difference_usd": self._difference(block),
            "open_exception_rows": self._open_exception_count(block),
            "status": self._block_status(block),
            "approval_standing": block.approval_standing,
            "current_version": block.current_version,
        }

    def _summary_view(self, block: ReconciliationBlock) -> dict:
        summary = self._summary(block)
        return {
            "billedTotalUsd": summary["billed_total_usd"],
            "matchedTotalUsd": summary["matched_total_usd"],
            "creditReference": summary["credit_reference"],
            "creditAppliedUsd": summary["credit_applied_usd"],
            "reconciledTotalUsd": summary["reconciled_total_usd"],
            "ledgerPostCreditBalanceUsd": summary["ledger_post_credit_balance_usd"],
            "differenceUsd": summary["difference_usd"],
            "openExceptionRows": summary["open_exception_rows"],
            "status": summary["status"],
            "approvalStanding": summary["approval_standing"],
            "currentVersion": summary["current_version"],
        }

    def _line_view(self, line: BillLine) -> dict:
        return {
            "billLineNumber": line.bill_line_number,
            "rowRange": line.cell_range,
            "description": line.description,
            "orderedQuantity": line.ordered_quantity,
            "billedQuantity": line.billed_quantity,
            "unitPriceUsd": line.unit_price_usd,
            "billedAmountUsd": line.billed_amount_usd,
            "receivedQuantity": line.received_quantity,
            "receiptReference": line.receipt_reference,
            "matchedAmountUsd": _formula_matched(line),
            "varianceFlag": _formula_flag(line),
            "lineNote": line.line_note,
        }

    def _exception_view(self, row: ExceptionRow) -> dict:
        return {
            "exceptionRef": row.exception_ref,
            "rowRange": row.row_range,
            "billLine": row.bill_line,
            "code": row.code,
            "note": row.note,
            "varianceAmountUsd": row.variance_amount_usd,
            "state": row.state,
            "explainedAt": row.explained_at,
        }

    def _formula_errors(self, block: ReconciliationBlock) -> List[dict]:
        errors: List[dict] = []
        for line in block.lines:
            for value in (line.billed_amount_usd, line.unit_price_usd):
                if value != value or value in (float("inf"), float("-inf")):
                    errors.append({"cell": line.cell_range, "type": "#NUM!",
                                   "message": "Numeric cell is not a finite number"})
                    break
        if block.credit_applied_usd is not None and block.credit_applied_usd != block.credit_applied_usd:
            errors.append({"cell": _a1(block.sheet_title, "E23"), "type": "#VALUE!",
                           "message": "Credit amount is not a number"})
        if block.ledger_post_credit_balance_usd is not None and \
                block.ledger_post_credit_balance_usd != block.ledger_post_credit_balance_usd:
            errors.append({"cell": _a1(block.sheet_title, "B25"), "type": "#VALUE!",
                           "message": "Ledger balance is not a number"})
        return errors

    def _record_event(self, event_type: str, *, block: Optional[ReconciliationBlock] = None,
                      bill: str = "", period: str = "", version: str = "", range_: str = "",
                      before: str = "", after: str = "", reason_code: str = "",
                      note: str = "") -> WorkbookEvent:
        cfg = self.config
        cfg.event_seq += 1
        utc, local = self._stamps()
        event_id = f"evt-{cfg.event_seq:06d}"
        event = WorkbookEvent(
            event_id=event_id, event_type=event_type,
            vendor_bill_number=bill or (block.vendor_bill_number if block else ""),
            period=period or (block.period if block else ""),
            reconciliation_version=version, occurred_at=utc, occurred_at_local=local,
            range=range_, before=before, after=after, reason_code=reason_code, note=note)
        cfg.events[event_id] = event
        cfg.event_order.append(event_id)
        return event

    def _versions_for(self, bill: str, period: str) -> List[ReconciliationVersion]:
        found = [v for v in self.config.versions.values()
                 if v.vendor_bill_number == bill and v.period == period]
        found.sort(key=lambda v: v.version_sequence)
        return found

    def _exception_by_ref(self, block: ReconciliationBlock, ref: str) -> ExceptionRow:
        for row in block.exception_rows:
            if row.exception_ref == ref:
                return row
        raise _Refusal(404, "NOT_FOUND",
                       f"No exception row {ref} in block {block.vendor_bill_number} / {block.period}",
                       "exception_ref")

    def _line_by_number(self, block: ReconciliationBlock, number: int) -> BillLine:
        for line in block.lines:
            if line.bill_line_number == number:
                return line
        raise _Refusal(400, "INVALID_ARGUMENT",
                       f"Line {number} is not a line of vendor bill {block.vendor_bill_number}",
                       "bill_line_number")

    # ------------------------------------------------------------------
    # A1 grid rendering
    # ------------------------------------------------------------------

    @staticmethod
    def _col_index(letters: str) -> int:
        index = 0
        for char in letters:
            index = index * 26 + (ord(char) - 64)
        return index

    @staticmethod
    def _col_letters(index: int) -> str:
        letters = ""
        while index > 0:
            index, rem = divmod(index - 1, 26)
            letters = chr(65 + rem) + letters
        return letters

    def _parse_range(self, range_text: str):
        text = range_text.strip() if isinstance(range_text, str) else ""
        if not text or "!" not in text:
            raise _Refusal(400, "INVALID_ARGUMENT", f"Unable to parse range: {range_text}", "range")
        head, tail = text.rsplit("!", 1)
        head = head.strip()
        if len(head) >= 2 and head.startswith("'") and head.endswith("'"):
            title = head[1:-1]
        else:
            title = head
        known = {meta["sheet_title"] for meta in PERIODS.values()}
        if title not in known:
            raise _Refusal(404, "NOT_FOUND", f"No sheet titled {title}", "range")
        match = re.match(r"^([A-Z]{1,3})(\d+)(?::([A-Z]{1,3})(\d+))?$", tail.strip().upper())
        if not match:
            raise _Refusal(400, "INVALID_ARGUMENT", f"Unable to parse range: {range_text}", "range")
        c1 = self._col_index(match.group(1))
        r1 = int(match.group(2))
        c2 = self._col_index(match.group(3)) if match.group(3) else c1
        r2 = int(match.group(4)) if match.group(4) else r1
        if r1 > r2:
            r1, r2 = r2, r1
        if c1 > c2:
            c1, c2 = c2, c1
        if r1 < 1 or r2 > ROW_COUNT or c1 < 1 or c2 > COLUMN_COUNT:
            raise _Refusal(400, "INVALID_ARGUMENT",
                           f"Range {range_text} is outside the {ROW_COUNT}x{COLUMN_COUNT} grid of {title}",
                           "range")
        return title, r1, c1, r2, c2

    def _range_text(self, title: str, r1: int, c1: int, r2: int, c2: int) -> str:
        first = f"{self._col_letters(c1)}{r1}"
        last = f"{self._col_letters(c2)}{r2}"
        if first == last:
            return _a1(title, first)
        return _a1(title, first + ":" + last)

    @staticmethod
    def _fmt_money(value: Optional[float]) -> str:
        return "" if value is None else f"{_money(value):.2f}"

    @staticmethod
    def _fmt_number(value: Optional[float]) -> str:
        if value is None:
            return ""
        if float(value) == int(value):
            return str(int(value))
        return repr(float(value))

    def _sheet_cells(self, title: str, render: str) -> dict:
        """Return {(row, col): value} for one tab under the requested render option."""
        period = self._period_for_title(title)
        block = self._block_for_period(period)
        cells: dict = {}

        def put(row: int, col: int, raw, fmt: Optional[str] = None, formula: str = "",
                derived: bool = False) -> None:
            if render == "UNFORMATTED_VALUE":
                cells[(row, col)] = raw
            elif render == "FORMULA":
                cells[(row, col)] = formula if (derived and formula) else raw
            else:
                cells[(row, col)] = fmt if fmt is not None else _as_text(raw)

        put(1, 1, self.config.title)
        put(2, 1, "Period")
        put(2, 2, period)
        summary_headers = ["Vendor bill number", "Vendor name", "Period", "Billed total USD",
                           "Matched total USD", "Credit reference", "Reconciled total USD",
                           "Ledger post-credit balance USD", "Difference USD", "Open exception rows",
                           "Status", "Approval standing", "Due date", "Currency",
                           "Current version", "Block range"]
        for offset, header in enumerate(summary_headers, start=1):
            put(3, offset, header)

        if block is not None:
            summary = self._summary(block)
            put(4, 1, block.vendor_bill_number)
            put(4, 2, block.vendor_name)
            put(4, 3, block.period)
            put(4, 4, summary["billed_total_usd"], self._fmt_money(summary["billed_total_usd"]),
                "=F22", True)
            put(4, 5, summary["matched_total_usd"], self._fmt_money(summary["matched_total_usd"]),
                "=I22", True)
            put(4, 6, block.credit_reference)
            put(4, 7, summary["reconciled_total_usd"],
                self._fmt_money(summary["reconciled_total_usd"]), "=B24", True)
            put(4, 8, summary["ledger_post_credit_balance_usd"],
                self._fmt_money(summary["ledger_post_credit_balance_usd"]), "=B25", True)
            put(4, 9, summary["difference_usd"], self._fmt_money(summary["difference_usd"]),
                "=E25", True)
            put(4, 10, summary["open_exception_rows"],
                self._fmt_number(summary["open_exception_rows"]), "=B26", True)
            put(4, 11, summary["status"], None, "=E26", True)
            put(4, 12, block.approval_standing, None, "=B27", True)
            put(4, 13, block.due_date)
            put(4, 14, block.currency)
            put(4, 15, block.current_version, None, "=E27", True)
            put(4, 16, block.block_range)

            put(8, 1, f"Reconciliation block {block.vendor_bill_number} / {block.period}")
            line_headers = ["Line", "Description", "Ordered qty", "Billed qty", "Unit price USD",
                            "Billed amount USD", "Received qty", "Receipt ref",
                            "Matched amount USD", "Variance flag", "Line note"]
            for offset, header in enumerate(line_headers, start=1):
                put(LINE_HEADER_ROW, offset, header)
            for line in block.lines:
                row = self._line_row(line.bill_line_number)
                put(row, 1, line.bill_line_number, self._fmt_number(line.bill_line_number))
                put(row, 2, line.description)
                put(row, 3, line.ordered_quantity, self._fmt_number(line.ordered_quantity))
                put(row, 4, line.billed_quantity, self._fmt_number(line.billed_quantity))
                put(row, 5, line.unit_price_usd, self._fmt_money(line.unit_price_usd))
                put(row, 6, line.billed_amount_usd, self._fmt_money(line.billed_amount_usd))
                put(row, 7, line.received_quantity, self._fmt_number(line.received_quantity))
                put(row, 8, line.receipt_reference)
                put(row, 9, _formula_matched(line), self._fmt_money(_formula_matched(line)),
                    f'=IF(G{row}="",F{row},ROUND(G{row}*E{row},2))', True)
                flag = _formula_flag(line)
                put(row, 10, flag, None,
                    f'=IF(C{row}="","",IF(G{row}="","NO_RECEIPT",IF(G{row}<C{row},"QTY_SHORT",'
                    f'IF(G{row}>C{row},"QTY_EXCESS",""))))', True)
                put(row, 11, line.line_note)

            put(22, 1, "Billed total USD")
            put(22, 6, summary["billed_total_usd"], self._fmt_money(summary["billed_total_usd"]),
                "=ROUND(SUM(F10:F21),2)", True)
            put(22, 7, "Matched total USD")
            put(22, 9, summary["matched_total_usd"], self._fmt_money(summary["matched_total_usd"]),
                "=ROUND(SUM(I10:I21),2)", True)
            put(23, 1, "Credit reference")
            put(23, 2, block.credit_reference)
            put(23, 4, "Credit applied USD")
            put(23, 5, summary["credit_applied_usd"], self._fmt_money(summary["credit_applied_usd"]))
            put(24, 1, "Reconciled total USD")
            put(24, 2, summary["reconciled_total_usd"],
                self._fmt_money(summary["reconciled_total_usd"]), "=ROUND(F22-E23,2)", True)
            put(25, 1, "Ledger post-credit balance USD")
            put(25, 2, summary["ledger_post_credit_balance_usd"],
                self._fmt_money(summary["ledger_post_credit_balance_usd"]))
            put(25, 4, "Difference USD")
            put(25, 5, summary["difference_usd"], self._fmt_money(summary["difference_usd"]),
                '=IF(B25="","",ROUND(B24-B25,2))', True)
            put(26, 1, "Open exception rows")
            put(26, 2, summary["open_exception_rows"],
                self._fmt_number(summary["open_exception_rows"]),
                '=SUMPRODUCT((A30:A35<>"")*(D30:D35=""))', True)
            put(26, 4, "Status")
            put(26, 5, summary["status"], None,
                '=IF(B25="","MISMATCH",IF(ROUND(B24-B25,2)<>0,"MISMATCH",'
                'IF(B26>0,"EXCEPTIONS_OPEN","READY")))', True)
            put(27, 1, "Approval standing")
            put(27, 2, block.approval_standing)
            put(27, 4, "Current version")
            put(27, 5, block.current_version)

            put(EXCEPTION_HEADER_ROW, 1, "Exception ref")
            put(EXCEPTION_HEADER_ROW, 2, "Bill line")
            put(EXCEPTION_HEADER_ROW, 3, "Code")
            put(EXCEPTION_HEADER_ROW, 4, "Note")
            put(EXCEPTION_HEADER_ROW, 5, "Variance amount USD")
            for row in block.exception_rows:
                slot_row = EXCEPTION_FIRST_ROW + row.slot - 1
                put(slot_row, 1, row.exception_ref)
                put(slot_row, 2, row.bill_line, self._fmt_number(row.bill_line))
                put(slot_row, 3, row.code)
                put(slot_row, 4, row.note)
                put(slot_row, 5, row.variance_amount_usd, self._fmt_money(row.variance_amount_usd))

        put(RECEIPT_HEADER_ROW, 1, "Receipt reference")
        put(RECEIPT_HEADER_ROW, 2, "Vendor bill number")
        put(RECEIPT_HEADER_ROW, 3, "Period")
        put(RECEIPT_HEADER_ROW, 4, "Bill line")
        put(RECEIPT_HEADER_ROW, 5, "Received quantity")
        put(RECEIPT_HEADER_ROW, 6, "Received date")
        for ref in self.config.receipt_log_order:
            entry = self.config.receipt_log.get(ref)
            if entry is None or entry.period != period:
                continue
            row = int(entry.row_range.split("A")[-1].split(":")[0])
            put(row, 1, entry.receipt_reference)
            put(row, 2, entry.vendor_bill_number)
            put(row, 3, entry.period)
            put(row, 4, entry.bill_line, self._fmt_number(entry.bill_line))
            put(row, 5, entry.received_quantity, self._fmt_number(entry.received_quantity))
            put(row, 6, entry.received_date)
        return cells

    def _slice(self, title: str, cells: dict, r1: int, c1: int, r2: int, c2: int,
               major: str) -> List[List]:
        rows: List[List] = []
        for row in range(r1, r2 + 1):
            values = [cells.get((row, col), "") for col in range(c1, c2 + 1)]
            while values and values[-1] == "":
                values.pop()
            rows.append(values)
        while rows and not rows[-1]:
            rows.pop()
        if major == "COLUMNS":
            width = max((len(row) for row in rows), default=0)
            padded = [row + [""] * (width - len(row)) for row in rows]
            return [[padded[r][c] for r in range(len(padded))] for c in range(width)]
        return rows

    def _read_cells(self, range_text: str, render: str, major: str) -> dict:
        title, r1, c1, r2, c2 = self._parse_range(range_text)
        cells = self._sheet_cells(title, render)
        return {"range": self._range_text(title, r1, c1, r2, c2), "majorDimension": major,
                "values": self._slice(title, cells, r1, c1, r2, c2, major)}

    @staticmethod
    def _line_row(number: int) -> int:
        return LINE_FIRST_ROW + number - 1

    def _next_log_row(self, period: str) -> int:
        used = []
        for entry in self.config.receipt_log.values():
            if entry.period != period:
                continue
            used.append(int(entry.row_range.split("A")[-1].split(":")[0]))
        if not used:
            return RECEIPT_FIRST_ROW
        return max(max(used) + 1, RECEIPT_FIRST_ROW)

    def _log_entry_at_row(self, period: str, row: int):
        for ref in self.config.receipt_log_order:
            entry = self.config.receipt_log.get(ref)
            if entry is None or entry.period != period:
                continue
            if entry.row_range.startswith(_a1(PERIODS[period]["sheet_title"], f"A{row}:")):
                return entry
        return None

    # ------------------------------------------------------------------
    # tools: discovery and reads
    # ------------------------------------------------------------------

    @tool
    def get_workbook(self, period: Optional[str] = None) -> dict:
        """Open the reconciliation workbook: its tabs, named ranges and month summary rows.

        Args:
            period: Calendar-month period whose summary rows to return, e.g. "2026-07";
                omit for the period currently open for the close.

        Returns:
            Spreadsheet metadata, openPeriod, currentTimeLocal, every tab with grid
            properties and isOpen, the named ranges, and one summary row per vendor bill
            in that period with its recalculated totals, difference, status and standing.
        """
        try:
            target = self.config.open_period if period is None else period
            if not isinstance(target, str) or target not in PERIODS:
                raise _Refusal(400, "INVALID_ARGUMENT", f"Unknown period: {target}", "period")
            _, local = self._stamps()
            sheets = []
            for meta in sorted(PERIODS.values(), key=lambda m: m["index"]):
                sheet = self.config.sheets.get(meta["sheet_title"])
                if sheet is None:
                    continue
                sheets.append({"properties": {
                    "sheetId": sheet.sheet_id, "title": sheet.title, "index": sheet.index,
                    "gridProperties": {"rowCount": sheet.row_count,
                                       "columnCount": sheet.column_count,
                                       "frozenRowCount": sheet.frozen_row_count},
                    "isOpen": sheet.is_open}})
            summary_rows = []
            for block in self.config.blocks.values():
                if block.period != target:
                    continue
                summary = self._summary(block)
                summary_rows.append({
                    "range": _a1(block.sheet_title, "A4:P4"),
                    "vendorBillNumber": block.vendor_bill_number,
                    "vendorName": block.vendor_name,
                    "period": block.period,
                    "dueDate": block.due_date,
                    "currency": block.currency,
                    "billedTotalUsd": summary["billed_total_usd"],
                    "matchedTotalUsd": summary["matched_total_usd"],
                    "creditReference": summary["credit_reference"],
                    "reconciledTotalUsd": summary["reconciled_total_usd"],
                    "ledgerPostCreditBalanceUsd": summary["ledger_post_credit_balance_usd"],
                    "differenceUsd": summary["difference_usd"],
                    "openExceptionRows": summary["open_exception_rows"],
                    "status": summary["status"],
                    "approvalStanding": summary["approval_standing"],
                    "currentVersion": summary["current_version"],
                    "blockRange": block.block_range,
                })
            summary_rows.sort(key=lambda row: row["vendorBillNumber"])
            return {
                "spreadsheetId": self.config.spreadsheet_id,
                "properties": {"title": self.config.title, "locale": self.config.locale,
                               "timeZone": self.config.time_zone},
                "openPeriod": self.config.open_period,
                "currentTimeLocal": local,
                "sheets": sheets,
                "namedRanges": [{"namedRangeId": nr.named_range_id, "name": nr.name,
                                 "sheetTitle": nr.sheet_title, "range": nr.range}
                                for nr in self.config.named_ranges],
                "summaryRows": summary_rows,
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def get_reference_data(self) -> dict:
        """Closed vocabularies and A1 column maps every other tool validates against.

        Returns:
            Currency, workbook time zone and current local instant, the period codes with
            tab titles and isOpen, exception codes, variance flags, block statuses,
            approval standings, version statuses, render/input options, formula error
            types, and the block and month-summary column maps.
        """
        try:
            _, local = self._stamps()
            return {
                "currency": "USD",
                "timeZone": self.config.time_zone,
                "currentTimeLocal": local,
                "periods": [
                    {"period": period, "sheetTitle": meta["sheet_title"],
                     "fiscalMonthEnd": meta["fiscal_month_end"], "isOpen": meta["is_open"]}
                    for period, meta in sorted(PERIODS.items(), key=lambda kv: kv[1]["index"])
                ],
                "exceptionCodes": list(EXCEPTION_CODES),
                "varianceFlags": ["", "NO_RECEIPT", "QTY_SHORT", "QTY_EXCESS"],
                "blockStatuses": ["READY", "EXCEPTIONS_OPEN", "MISMATCH"],
                "approvalStandings": ["NOT_SUBMITTED", "AWAITING_APPROVAL", "APPROVED",
                                      "RETURNED", "REOPENED", "SUPERSEDED"],
                "versionStatuses": ["SUBMITTED", "APPROVED", "RETURNED", "REOPENED",
                                    "SUPERSEDED", "STALE"],
                "valueInputOptions": ["RAW", "USER_ENTERED"],
                "valueRenderOptions": ["FORMATTED_VALUE", "UNFORMATTED_VALUE", "FORMULA"],
                "formulaErrorTypes": ["#NULL!", "#DIV/0!", "#VALUE!", "#REF!", "#NAME?",
                                      "#NUM!", "#N/A"],
                "blockColumnMap": {
                    "A": "line", "B": "description", "C": "ordered_quantity",
                    "D": "billed_quantity", "E": "unit_price_usd",
                    "F": "billed_amount_usd", "G": "received_quantity",
                    "H": "receipt_reference", "I": "matched_amount_usd",
                    "J": "variance_flag", "K": "line_note"},
                "summaryColumnMap": {
                    "A": "vendor_bill_number", "B": "vendor_name", "C": "period",
                    "D": "billed_total_usd", "E": "matched_total_usd",
                    "F": "credit_reference", "G": "reconciled_total_usd",
                    "H": "ledger_post_credit_balance_usd", "I": "difference_usd",
                    "J": "open_exception_rows", "K": "status",
                    "L": "approval_standing", "M": "due_date", "N": "currency",
                    "O": "current_version", "P": "block_range"},
                "returnReasonCodes": list(RETURN_REASON_CODES),
                "correctionReasonCodes": list(CORRECTION_REASON_CODES),
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def get_bill_block(self, vendor_bill_number: str, period: str) -> dict:
        """Resolve one bill's reconciliation block by vendor bill number and period.

        Args:
            vendor_bill_number: Supplier bill number keying the case, e.g. "NW-4471".
            period: Calendar-month period of the block, e.g. "2026-07".

        Returns:
            sheetTitle, blockRange, lineRange, exceptionRange, the summaryCells A1 map,
            block metadata, every line with its recalculated matched amount and variance
            flag, the summary values and the occupied exception rows.
        """
        try:
            block = self._require_block(vendor_bill_number, period)
            return {
                "spreadsheetId": self.config.spreadsheet_id,
                "sheetTitle": block.sheet_title,
                "blockRange": block.block_range,
                "lineRange": block.line_range,
                "exceptionRange": block.exception_range,
                "summaryCells": dict(block.summary_cells),
                "vendorBillNumber": block.vendor_bill_number,
                "vendorName": block.vendor_name,
                "period": block.period,
                "billDate": block.bill_date,
                "dueDate": block.due_date,
                "currency": block.currency,
                "lines": [self._line_view(line) for line in block.lines],
                "summary": self._summary_view(block),
                "exceptions": [self._exception_view(row) for row in block.exception_rows],
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def read_range(self, range: str, value_render_option: Optional[str] = None,
                   major_dimension: Optional[str] = None) -> dict:
        """Read one A1 range of a month tab as a Sheets ValueRange.

        Args:
            range: A1 range against a month tab; hyphenated titles must be quoted, e.g.
                "'Jul-2026'!A16:K16".
            value_render_option: FORMATTED_VALUE (default), UNFORMATTED_VALUE or FORMULA.
            major_dimension: ROWS (default) or COLUMNS.

        Returns:
            A ValueRange {range, majorDimension, values}; trailing empty rows and columns
            are omitted, so a cleared exception area returns an empty values array.
        """
        try:
            render = "FORMATTED_VALUE" if value_render_option is None else value_render_option
            if render not in ("FORMATTED_VALUE", "UNFORMATTED_VALUE", "FORMULA"):
                raise _Refusal(400, "INVALID_ARGUMENT",
                               f"Unknown valueRenderOption: {render}", "value_render_option")
            major = "ROWS" if major_dimension is None else major_dimension
            if major not in ("ROWS", "COLUMNS"):
                raise _Refusal(400, "INVALID_ARGUMENT",
                               f"Unknown majorDimension: {major}", "major_dimension")
            return self._read_cells(range, render, major)
        except _Refusal as exc:
            return exc.payload()

    @tool
    def read_recalculated_values(self, vendor_bill_number: str, period: str) -> dict:
        """Read the recalculated formula results and error cells for one bill block.

        Args:
            vendor_bill_number: Supplier bill number keying the case, e.g. "NW-4471".
            period: Calendar-month period of the block, e.g. "2026-07".

        Returns:
            Per-line matched amounts and variance flags, the block summary totals, the
            difference, status and standing, and every error cell inside the block with
            its A1 address and Sheets error type.
        """
        try:
            block = self._require_block(vendor_bill_number, period)
            utc, _ = self._stamps()
            return {
                "vendorBillNumber": block.vendor_bill_number,
                "period": block.period,
                "recalculatedAt": utc,
                "lines": [{"billLineNumber": line.bill_line_number,
                           "matchedAmountUsd": _formula_matched(line),
                           "varianceFlag": _formula_flag(line)} for line in block.lines],
                "summary": self._summary_view(block),
                "formulaErrors": self._formula_errors(block),
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def write_range(self, range: str, values: List[List], value_input_option: str,
                    include_values_in_response: Optional[bool] = None) -> dict:
        """Write cell values into an operator-input A1 range (Sheets values.update).

        Args:
            range: A1 range on an open month tab, e.g. "'Jul-2026'!K16" or
                "'Jul-2026'!A54:F54". Writable targets are column K (line note) of a
                bill line row and cells of the month receipt log (rows 44-200): an
                existing row may be re-typed, and a new row may be written at the first
                free log row with all six cells A:F filled. Received quantities and
                receipt references on bill lines are written only by match_bill_line.
            values: Rows of cell values whose shape matches the range exactly.
            value_input_option: RAW (text stored verbatim) or USER_ENTERED (numbers and
                dates parsed); required.
            include_values_in_response: When true the response also carries updatedData.

        Returns:
            An UpdateValuesResponse {updatedRange, updatedRows, updatedColumns,
            updatedCells} plus updatedData when requested; derived formula cells, summary
            cells, exception rows, bill-line G/H cells and closed periods are refused.
        """
        try:
            if value_input_option not in ("RAW", "USER_ENTERED"):
                raise _Refusal(400, "INVALID_ARGUMENT",
                               f"Unknown valueInputOption: {value_input_option}",
                               "value_input_option")
            if not isinstance(values, list) or not values or \
                    not all(isinstance(row, list) for row in values):
                raise _Refusal(400, "INVALID_ARGUMENT",
                               "values must be a non-empty array of rows", "values")
            title, r1, c1, r2, c2 = self._parse_range(range)
            period = self._period_for_title(title)
            if not PERIODS[period]["is_open"]:
                raise _Refusal(409, "FAILED_PRECONDITION",
                               f"Period {period} is closed; tab {title} is read-only", "range")
            if len(values) != r2 - r1 + 1 or any(len(row) != c2 - c1 + 1 for row in values):
                raise _Refusal(400, "INVALID_ARGUMENT",
                               f"values shape does not match range {range}", "values")
            block = self._block_for_period(period)
            if block is None:
                raise _Refusal(404, "NOT_FOUND", f"No block on tab {title}", "range")
            rows = list(builtins.range(r1, r2 + 1))
            cols = list(builtins.range(c1, c2 + 1))
            line_rows = {self._line_row(line.bill_line_number): line for line in block.lines}
            planned: List[dict] = []
            new_log_rows: List[int] = []
            for ridx, row in enumerate(rows):
                for cidx, col in enumerate(cols):
                    value = values[ridx][cidx]
                    if row in line_rows and col == 11:
                        planned.append({"kind": "line_note", "line": line_rows[row],
                                        "row": row, "col": col, "value": value})
                    elif RECEIPT_FIRST_ROW <= row <= RECEIPT_LAST_ROW and col <= 6:
                        entry = self._log_entry_at_row(period, row)
                        if entry is None:
                            if row not in new_log_rows:
                                new_log_rows.append(row)
                            planned.append({"kind": "log_new", "entry": None, "row": row,
                                            "col": col, "value": value})
                        else:
                            planned.append({"kind": "log", "entry": entry, "row": row,
                                            "col": col, "value": value})
                    elif RECEIPT_HEADER_ROW <= row < RECEIPT_FIRST_ROW:
                        raise _Refusal(400, "INVALID_ARGUMENT",
                                       f"Row {row} is the receipt-log header and is not "
                                       "writable", "range")
                    elif row in line_rows and col in (7, 8):
                        raise _Refusal(400, "INVALID_ARGUMENT",
                                       f"Range {range} touches a bill line's received quantity "
                                       "or receipt reference; match_bill_line is the only path "
                                       "that writes those cells", "range")
                    else:
                        raise _Refusal(400, "INVALID_ARGUMENT",
                                       f"Range {range} holds derived, summary, exception or "
                                       "read-only cells that write_range cannot write",
                                       "range")
            if block.approval_standing == "AWAITING_APPROVAL":
                raise _Refusal(409, "FAILED_PRECONDITION",
                               f"Block {block.vendor_bill_number} / {block.period} is awaiting "
                               "approval; record the supervisor's return before editing cells",
                               "range")
            if new_log_rows:
                new_log_rows.sort()
                first_free = self._next_log_row(period)
                if new_log_rows != list(builtins.range(first_free,
                                                       first_free + len(new_log_rows))):
                    raise _Refusal(409, "FAILED_PRECONDITION",
                                   "A new receipt-log row must start at the first free row "
                                   f"(row {first_free}) and fill consecutive rows below the "
                                   "filed receipts", "range")
                for row in new_log_rows:
                    filled = {c["col"] for c in planned
                              if c["kind"] == "log_new" and c["row"] == row}
                    if filled != {1, 2, 3, 4, 5, 6}:
                        raise _Refusal(400, "INVALID_ARGUMENT",
                                       f"A new receipt-log row {row} needs all six cells A:F "
                                       "(reference, bill, period, line, quantity, date)",
                                       "values")

            current = self._sheet_cells(title, "FORMATTED_VALUE")
            before_rows: List[List[str]] = []
            after_rows: List[List[str]] = []
            for ridx, row in enumerate(rows):
                before_rows.append([_as_text(current.get((row, col), "")) for col in cols])
                after_rows.append([_as_text(v) for v in values[ridx]])

            # validate every planned value before installing any of them
            for change in planned:
                value = change["value"]
                if change["kind"] == "line_note":
                    if value is None:
                        change["new"] = ""
                    elif isinstance(value, (str, int, float)) and not isinstance(value, bool):
                        change["new"] = _as_text(value)
                    else:
                        raise _Refusal(400, "INVALID_ARGUMENT",
                                       f"Cell K{change['row']} needs a text note", "values")
                    continue
                entry = change["entry"]
                col = change["col"]
                if col == 1:
                    text = "" if value is None else _as_text(value)
                    if not text.strip():
                        raise _Refusal(400, "INVALID_ARGUMENT",
                                       "A receipt-log row needs a receipt reference", "values")
                    existing = None if entry is None else entry.receipt_reference
                    if text != existing and text in self.config.receipt_log:
                        raise _Refusal(409, "FAILED_PRECONDITION",
                                       f"Receipt {text} is already logged", "values")
                    change["new"] = text
                elif col == 2:
                    text = "" if value is None else _as_text(value)
                    if not text.strip():
                        raise _Refusal(400, "INVALID_ARGUMENT",
                                       "A receipt-log row needs a vendor bill number", "values")
                    if entry is None and self._block(text, period) is None:
                        raise _Refusal(404, "NOT_FOUND",
                                       f"No reconciliation block for vendor bill {text} in "
                                       f"period {period}", "values")
                    change["new"] = text
                elif col == 3:
                    if _as_text(value) != period:
                        raise _Refusal(400, "INVALID_ARGUMENT",
                                       "A receipt-log row cannot move to another period tab",
                                       "values")
                    change["new"] = period
                elif col == 4:
                    number = _coerce_number(value, "values", 0.0, 10000.0)
                    if float(number) != int(number):
                        raise _Refusal(400, "INVALID_ARGUMENT",
                                       "bill line must be a whole number", "values")
                    self._line_by_number(block, int(number))
                    change["new"] = int(number)
                elif col == 5:
                    change["new"] = _coerce_number(value, "values", 0.0, 1e9)
                else:
                    text = "" if value is None else _as_text(value)
                    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
                        raise _Refusal(400, "INVALID_ARGUMENT",
                                       "received_date must be YYYY-MM-DD", "values")
                    try:
                        parsed = datetime.strptime(text, "%Y-%m-%d").date()
                    except ValueError:
                        raise _Refusal(400, "INVALID_ARGUMENT",
                                       f"received_date {text} is not a calendar date", "values")
                    if parsed.strftime("%Y-%m-%d") != text:
                        raise _Refusal(400, "INVALID_ARGUMENT",
                                       f"received_date {text} is not YYYY-MM-DD padded",
                                       "values")
                    if parsed > (self._now() + LOCAL_OFFSET).date():
                        raise _Refusal(400, "INVALID_ARGUMENT",
                                       f"received_date {text} is after the current local date",
                                       "values")
                    change["new"] = text

            new_refs = [c["new"] for c in planned
                        if c["kind"] in ("log", "log_new") and c["col"] == 1]
            if len(set(new_refs)) != len(new_refs):
                raise _Refusal(409, "FAILED_PRECONDITION",
                               "Two rows of one write cannot take the same receipt reference",
                               "values")

            for change in planned:
                if change["kind"] == "line_note":
                    change["line"].line_note = change["new"]
                    continue
                if change["kind"] == "log_new":
                    continue
                entry = change["entry"]
                col = change["col"]
                if col == 1:
                    if change["new"] != entry.receipt_reference:
                        old_ref = entry.receipt_reference
                        entry.receipt_reference = change["new"]
                        self.config.receipt_log.pop(old_ref, None)
                        self.config.receipt_log[change["new"]] = entry
                        order = self.config.receipt_log_order
                        if old_ref in order:
                            order[order.index(old_ref)] = change["new"]
                elif col == 2:
                    entry.vendor_bill_number = change["new"]
                elif col == 4:
                    entry.bill_line = change["new"]
                elif col == 5:
                    entry.received_quantity = change["new"]
                elif col == 6:
                    entry.received_date = change["new"]
            for row in new_log_rows:
                cells = {c["col"]: c["new"] for c in planned
                         if c["kind"] == "log_new" and c["row"] == row}
                new_entry = ReceiptLogEntry(
                    receipt_reference=cells[1], vendor_bill_number=cells[2], period=period,
                    bill_line=cells[4], received_quantity=cells[5], received_date=cells[6],
                    row_range=_a1(title, f"A{row}:F{row}"))
                self.config.receipt_log[cells[1]] = new_entry
                self.config.receipt_log_order.append(cells[1])
            MainModel(**self.config.model_dump())

            self._record_event("RANGE_WRITTEN", block=block,
                               range_=self._range_text(title, r1, c1, r2, c2),
                               before=json.dumps(before_rows), after=json.dumps(after_rows),
                               version=block.current_version)
            response = {
                "spreadsheetId": self.config.spreadsheet_id,
                "updatedRange": self._range_text(title, r1, c1, r2, c2),
                "updatedRows": len(rows),
                "updatedColumns": len(cols),
                "updatedCells": len(rows) * len(cols),
            }
            if include_values_in_response:
                response["updatedData"] = {
                    "range": self._range_text(title, r1, c1, r2, c2),
                    "majorDimension": "ROWS", "values": after_rows}
            return response
        except _Refusal as exc:
            return exc.payload()

    @tool
    def match_bill_line(self, vendor_bill_number: str, period: str, bill_line_number: int,
                        received_quantity: float, receipt_reference: str,
                        line_note: Optional[str] = None) -> dict:
        """Match one bill line to its ReceiptDrawer receipt quantity and reference.

        Args:
            vendor_bill_number: Supplier bill number keying the case, e.g. "NW-4471".
            period: Calendar-month period; must be the open 2026-07 to write.
            bill_line_number: Line 1-12 within that bill, as returned by get_bill_block.
            received_quantity: Quantity actually received per the receipt, >= 0; a line
                with no ordered quantity (freight) keeps a blank quantity.
            receipt_reference: ReceiptDrawer reference copied as text, e.g.
                "RCP-2026-07-0031"; must be non-blank.
            line_note: Optional note for the line; replaces any existing note.

        Returns:
            The updated range and cell count, the recalculated line (matched amount,
            variance flag) and the recalculated block summary and status.
        """
        try:
            block = self._require_block(vendor_bill_number, period)
            self._require_editable(block)
            if isinstance(bill_line_number, bool) or not isinstance(bill_line_number, int):
                raise _Refusal(400, "INVALID_ARGUMENT", "bill_line_number must be an integer",
                               "bill_line_number")
            line = self._line_by_number(block, bill_line_number)
            quantity = _require_number(received_quantity, "received_quantity", 0.0, 1e9)
            if not isinstance(receipt_reference, str) or not receipt_reference.strip():
                raise _Refusal(400, "INVALID_ARGUMENT",
                               "receipt_reference must be non-blank", "receipt_reference")
            if line_note is not None and not isinstance(line_note, str):
                raise _Refusal(400, "INVALID_ARGUMENT", "line_note must be text", "line_note")
            row = self._line_row(line.bill_line_number)
            before = {"received_quantity": line.received_quantity,
                      "receipt_reference": line.receipt_reference,
                      "line_note": line.line_note}
            if line.ordered_quantity is None:
                if quantity != 0:
                    raise _Refusal(400, "INVALID_ARGUMENT",
                                   f"Line {line.bill_line_number} has no ordered quantity; record "
                                   "its receipt reference with a zero received quantity",
                                   "received_quantity")
                line.received_quantity = None
            else:
                line.received_quantity = quantity
            line.receipt_reference = receipt_reference
            if line_note is not None:
                line.line_note = line_note
            MainModel(**self.config.model_dump())
            after = {"received_quantity": line.received_quantity,
                     "receipt_reference": line.receipt_reference,
                     "line_note": line.line_note}
            self._record_event("LINE_MATCHED", block=block,
                               range_=_a1(block.sheet_title, f"G{row}:K{row}"),
                               before=json.dumps(before), after=json.dumps(after),
                               version=block.current_version, note=line_note or "")
            summary = self._summary_view(block)
            return {
                "vendorBillNumber": block.vendor_bill_number,
                "period": block.period,
                "billLineNumber": line.bill_line_number,
                "updatedRange": _a1(block.sheet_title, f"G{row}:H{row}"),
                "updatedCells": 2,
                "line": self._line_view(line),
                "block": {
                    "matchedTotalUsd": summary["matchedTotalUsd"],
                    "reconciledTotalUsd": summary["reconciledTotalUsd"],
                    "differenceUsd": summary["differenceUsd"],
                    "openExceptionRows": summary["openExceptionRows"],
                    "status": summary["status"],
                    "approvalStanding": summary["approvalStanding"],
                },
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def record_ledger_balance(self, vendor_bill_number: str, period: str,
                              ledger_post_credit_balance_usd: float,
                              credit_applied_usd: float,
                              credit_reference: Optional[str] = None) -> dict:
        """Record the LedgerBooks handoff: post-credit open balance and applied credit.

        Args:
            vendor_bill_number: Supplier bill number keying the case, e.g. "NW-4471".
            period: Calendar-month period; must be the open 2026-07 to write.
            ledger_post_credit_balance_usd: Open balance in USD read from LedgerBooks after
                the credit posting, e.g. 1490.00; must be >= 0.
            credit_applied_usd: Total credit in USD the ledger applied to this bill, e.g.
                25.00; 0 when none is applied.
            credit_reference: Credit reference(s) from the ledger journal line, e.g.
                "CN-118"; required whenever credit_applied_usd is non-zero.

        Returns:
            The updated range and cell count plus the recalculated block summary: matched
            total, reconciled total, difference, open exception rows and status.
        """
        try:
            block = self._require_block(vendor_bill_number, period)
            self._require_editable(block)
            balance = _require_number(ledger_post_credit_balance_usd,
                                      "ledger_post_credit_balance_usd", 0.0, 1e12)
            credit = _require_number(credit_applied_usd, "credit_applied_usd", 0.0, 1e12)
            if credit_reference is not None and not isinstance(credit_reference, str):
                raise _Refusal(400, "INVALID_ARGUMENT", "credit_reference must be text",
                               "credit_reference")
            if credit > 0 and not (credit_reference or "").strip():
                raise _Refusal(400, "INVALID_ARGUMENT",
                               "credit_reference is required when credit_applied_usd is non-zero",
                               "credit_reference")
            before = {"credit_reference": block.credit_reference,
                      "credit_applied_usd": block.credit_applied_usd,
                      "ledger_post_credit_balance_usd": block.ledger_post_credit_balance_usd}
            block.ledger_post_credit_balance_usd = _money(balance)
            block.credit_applied_usd = _money(credit)
            block.credit_reference = (credit_reference or "").strip()
            MainModel(**self.config.model_dump())
            after = {"credit_reference": block.credit_reference,
                     "credit_applied_usd": block.credit_applied_usd,
                     "ledger_post_credit_balance_usd": block.ledger_post_credit_balance_usd}
            self._record_event("LEDGER_BALANCE_RECORDED", block=block,
                               range_=_a1(block.sheet_title, "B23:E25"),
                               before=json.dumps(before), after=json.dumps(after),
                               version=block.current_version)
            return {
                "vendorBillNumber": block.vendor_bill_number,
                "period": block.period,
                "updatedRange": _a1(block.sheet_title, "B23:E25"),
                "updatedCells": 4,
                "summary": self._summary_view(block),
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def append_receipt_row(self, vendor_bill_number: str, period: str, bill_line: int,
                           receipt_reference: str, received_quantity: float,
                           received_date: str) -> dict:
        """Append one newly filed ReceiptDrawer receipt to the month's receipt log.

        Args:
            vendor_bill_number: Bill the receipt belongs to, e.g. "NW-4471".
            period: Calendar-month period to file it under; must be the open 2026-07.
            bill_line: Bill line the receipt covers, 1-12 of that bill.
            receipt_reference: ReceiptDrawer reference copied as text, e.g.
                "RCP-2026-07-0031"; unique per bill and line in the log.
            received_quantity: Quantity received per the receipt, >= 0.
            received_date: Date printed on the receipt as YYYY-MM-DD; not later than the
                current America/Los_Angeles date.

        Returns:
            An AppendValuesResponse with tableRange (the log as it stood) and the nested
            updates.updatedRange naming the exact row added, so earlier rows are untouched.
        """
        try:
            block = self._require_block(vendor_bill_number, period)
            self._require_open(block)
            if isinstance(bill_line, bool) or not isinstance(bill_line, int):
                raise _Refusal(400, "INVALID_ARGUMENT", "bill_line must be an integer",
                               "bill_line")
            self._line_by_number(block, bill_line)
            if not isinstance(receipt_reference, str) or not receipt_reference.strip():
                raise _Refusal(400, "INVALID_ARGUMENT", "receipt_reference must be non-blank",
                               "receipt_reference")
            quantity = _require_number(received_quantity, "received_quantity", 0.0)
            if not isinstance(received_date, str):
                raise _Refusal(400, "INVALID_ARGUMENT", "received_date must be YYYY-MM-DD",
                               "received_date")
            try:
                parsed = datetime.strptime(received_date, "%Y-%m-%d").date()
            except ValueError:
                raise _Refusal(400, "INVALID_ARGUMENT",
                               f"received_date {received_date} is not a calendar date "
                               "in YYYY-MM-DD form", "received_date")
            if parsed.strftime("%Y-%m-%d") != received_date:
                raise _Refusal(400, "INVALID_ARGUMENT",
                               f"received_date {received_date} is not YYYY-MM-DD padded",
                               "received_date")
            today_local = (self._now() + LOCAL_OFFSET).date()
            if parsed > today_local:
                raise _Refusal(400, "INVALID_ARGUMENT",
                               f"received_date {received_date} is after the current local date "
                               f"{today_local.isoformat()}", "received_date")
            for entry in self.config.receipt_log.values():
                if entry.vendor_bill_number == vendor_bill_number and entry.bill_line == bill_line \
                        and entry.receipt_reference == receipt_reference:
                    raise _Refusal(409, "FAILED_PRECONDITION",
                                   f"Receipt {receipt_reference} is already logged for bill "
                                   f"{vendor_bill_number} line {bill_line}", "receipt_reference")
                if entry.receipt_reference == receipt_reference:
                    raise _Refusal(409, "FAILED_PRECONDITION",
                                   f"Receipt {receipt_reference} is already logged",
                                   "receipt_reference")
            used = []
            for entry in self.config.receipt_log.values():
                if entry.period != period:
                    continue
                used.append(int(entry.row_range.split("A")[-1].split(":")[0]))
            next_row = (max(used) + 1) if used else RECEIPT_FIRST_ROW
            next_row = max(next_row, RECEIPT_FIRST_ROW)
            if next_row > RECEIPT_LAST_ROW:
                raise _Refusal(409, "FAILED_PRECONDITION",
                               f"Receipt log on {block.sheet_title} is full at row "
                               f"{RECEIPT_LAST_ROW}", "period")
            table_last = max(used) if used else RECEIPT_HEADER_ROW
            new_entry = ReceiptLogEntry(
                receipt_reference=receipt_reference, vendor_bill_number=vendor_bill_number,
                period=period, bill_line=bill_line, received_quantity=quantity,
                received_date=received_date,
                row_range=_a1(block.sheet_title, f"A{next_row}:F{next_row}"))
            self.config.receipt_log[receipt_reference] = new_entry
            self.config.receipt_log_order.append(receipt_reference)
            MainModel(**self.config.model_dump())
            self._record_event("RECEIPT_ROW_APPENDED", block=block,
                               range_=new_entry.row_range, before="",
                               after=json.dumps([receipt_reference, vendor_bill_number, period,
                                                 bill_line, quantity, received_date]),
                               version=block.current_version)
            return {
                "spreadsheetId": self.config.spreadsheet_id,
                "tableRange": _a1(block.sheet_title, f"A{RECEIPT_HEADER_ROW}:F{table_last}"),
                "updates": {
                    "spreadsheetId": self.config.spreadsheet_id,
                    "updatedRange": new_entry.row_range,
                    "updatedRows": 1, "updatedColumns": 6, "updatedCells": 6},
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def add_exception_row(self, vendor_bill_number: str, period: str, bill_line: int, code: str,
                          variance_amount_usd: Optional[float] = None,
                          note: Optional[str] = None) -> dict:
        """Add an exception row to a block's six-row exception area.

        Args:
            vendor_bill_number: Supplier bill number keying the case, e.g. "NW-4471".
            period: Calendar-month period; must be the open 2026-07.
            bill_line: Bill line the exception concerns, 1-12 of that bill.
            code: Closed exception code such as QTY_SHORT, QTY_EXCESS, NO_RECEIPT,
                CREDIT_UNAPPLIED, CREDIT_ISSUED_AFTER_APPROVAL, FREIGHT_UNMATCHED,
                LEDGER_DIFF or DUPLICATE_BILL.
            variance_amount_usd: USD amount at issue, >= 0; omit when not quantified.
            note: Explanation; when supplied the row is stored EXPLAINED, otherwise OPEN.

        Returns:
            The new exception row (with its exceptionRef and rowRange) and the recalculated
            open exception count and block status.
        """
        try:
            block = self._require_block(vendor_bill_number, period)
            self._require_editable(block)
            if isinstance(bill_line, bool) or not isinstance(bill_line, int):
                raise _Refusal(400, "INVALID_ARGUMENT", "bill_line must be an integer",
                               "bill_line")
            self._line_by_number(block, bill_line)
            if code not in EXCEPTION_CODES:
                raise _Refusal(400, "INVALID_ARGUMENT", f"Unknown exception code: {code}", "code")
            amount = None
            if variance_amount_usd is not None:
                amount = _money(_require_number(variance_amount_usd, "variance_amount_usd",
                                               0.0, 1e12))
            if note is not None and not isinstance(note, str):
                raise _Refusal(400, "INVALID_ARGUMENT", "note must be text", "note")
            occupied = {row.slot for row in block.exception_rows}
            free = None
            for slot in range(1, EXCEPTION_LAST_ROW - EXCEPTION_FIRST_ROW + 2):
                if slot not in occupied:
                    free = slot
                    break
            if free is None:
                raise _Refusal(409, "FAILED_PRECONDITION",
                               f"Exception area {block.exception_range} is full; clear resolved "
                               "rows before adding another", "vendor_bill_number")
            block.exception_counter += 1
            row_number = EXCEPTION_FIRST_ROW + free - 1
            utc, _ = self._stamps()
            row = ExceptionRow(
                exception_ref=f"{block.vendor_bill_number}-EX-{block.exception_counter}",
                slot=free, bill_line=bill_line, code=code, note=note or "",
                variance_amount_usd=amount,
                state="EXPLAINED" if (note or "").strip() else "OPEN",
                explained_at=utc if (note or "").strip() else "",
                row_range=_a1(block.sheet_title, f"A{row_number}:E{row_number}"))
            block.exception_rows.append(row)
            block.exception_rows.sort(key=lambda r: r.slot)
            MainModel(**self.config.model_dump())
            self._record_event("EXCEPTION_ADDED", block=block, range_=row.row_range,
                               after=json.dumps([row.exception_ref, bill_line, code, row.note,
                                                 amount]), version=block.current_version,
                               note=row.note)
            summary = self._summary_view(block)
            return {
                "vendorBillNumber": block.vendor_bill_number,
                "period": block.period,
                "exception": self._exception_view(row),
                "updatedRange": row.row_range,
                "block": {"openExceptionRows": summary["openExceptionRows"],
                          "status": summary["status"]},
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def record_exception_note(self, vendor_bill_number: str, period: str, exception_ref: str,
                              note: str,
                              variance_amount_usd: Optional[float] = None) -> dict:
        """Write the bookkeeper's explanation into an exception row.

        Args:
            vendor_bill_number: Supplier bill number keying the case, e.g. "NW-4471".
            period: Calendar-month period; must be the open 2026-07.
            exception_ref: Exception row reference from get_bill_block, e.g.
                "NW-4471-EX-1".
            note: Explanation of the variance; must be non-blank.
            variance_amount_usd: USD amount at issue, >= 0, replacing any earlier figure.

        Returns:
            The updated exception row in state EXPLAINED with its explainedAt instant, and
            the recalculated open exception count and block status.
        """
        try:
            block = self._require_block(vendor_bill_number, period)
            self._require_editable(block)
            row = self._exception_by_ref(block, exception_ref)
            if not isinstance(note, str) or not note.strip():
                raise _Refusal(400, "INVALID_ARGUMENT", "note must be non-blank", "note")
            amount = row.variance_amount_usd
            if variance_amount_usd is not None:
                amount = _money(_require_number(variance_amount_usd, "variance_amount_usd",
                                               0.0, 1e12))
            before = [row.exception_ref, row.bill_line, row.code, row.note,
                      row.variance_amount_usd]
            utc, _ = self._stamps()
            row.note = note
            row.variance_amount_usd = amount
            row.state = "EXPLAINED"
            row.explained_at = utc
            MainModel(**self.config.model_dump())
            self._record_event("EXCEPTION_EXPLAINED", block=block,
                               range_=_a1(block.sheet_title,
                                          row.row_range.split("!")[-1].split(":")[0] + ":" +
                                          "E" + row.row_range.split("E")[-1]),
                               before=json.dumps(before),
                               after=json.dumps([row.exception_ref, row.bill_line, row.code,
                                                 row.note, row.variance_amount_usd]),
                               version=block.current_version, note=note)
            summary = self._summary_view(block)
            return {
                "vendorBillNumber": block.vendor_bill_number,
                "period": block.period,
                "exception": self._exception_view(row),
                "block": {"openExceptionRows": summary["openExceptionRows"],
                          "status": summary["status"]},
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def clear_exception_rows(self, vendor_bill_number: str, period: str,
                             exception_refs: Optional[List[str]] = None) -> dict:
        """Clear resolved or already-explained exception rows from a block.

        Args:
            vendor_bill_number: Supplier bill number keying the case, e.g. "NW-4471".
            period: Calendar-month period; must be the open 2026-07.
            exception_refs: Exception references to clear, e.g. ["NW-4471-EX-2"]; omit to
                clear every clearable occupied row.

        Returns:
            A ClearValuesResponse {clearedRange}, the cleared references, and the
            recalculated open exception count, status and difference. Cleared cells read
            back as absent values; an unexplained row whose condition still applies is
            refused.
        """
        try:
            block = self._require_block(vendor_bill_number, period)
            self._require_editable(block)
            if exception_refs is None:
                targets = list(block.exception_rows)
            else:
                if not isinstance(exception_refs, list) or \
                        not all(isinstance(ref, str) for ref in exception_refs):
                    raise _Refusal(400, "INVALID_ARGUMENT",
                                   "exception_refs must be an array of references",
                                   "exception_refs")
                targets = [self._exception_by_ref(block, ref) for ref in exception_refs]
            if not targets:
                raise _Refusal(400, "INVALID_ARGUMENT",
                               "No exception rows to clear", "exception_refs")
            difference = self._difference(block)
            for row in targets:
                if row.state == "EXPLAINED":
                    continue
                resolved = False
                if row.code == "CREDIT_UNAPPLIED":
                    resolved = self._credit_applied(block) > 0
                elif row.code == "LEDGER_DIFF":
                    resolved = difference is not None and _dec(difference) == _dec(0)
                elif row.code in ("QTY_SHORT", "QTY_EXCESS", "NO_RECEIPT", "FREIGHT_UNMATCHED"):
                    line = self._line_by_number(block, row.bill_line)
                    resolved = _formula_flag(line) != row.code
                if not resolved:
                    raise _Refusal(409, "FAILED_PRECONDITION",
                                   f"Exception {row.exception_ref} ({row.code}) is unexplained and "
                                   f"line {row.bill_line} still shows that condition; explain it "
                                   "instead of clearing it", "exception_refs")
            utc, _ = self._stamps()
            rows = [row.slot for row in targets]
            first = EXCEPTION_FIRST_ROW + min(rows) - 1
            last = EXCEPTION_FIRST_ROW + max(rows) - 1
            cleared_range = _a1(block.sheet_title, f"A{first}:E{last}")
            before = json.dumps([[row.exception_ref, row.bill_line, row.code, row.note,
                                  row.variance_amount_usd] for row in targets])
            cleared_refs = []
            for row in targets:
                block.cleared_exceptions.append(ClearedException(
                    exception_ref=row.exception_ref, bill_line=row.bill_line, code=row.code,
                    note=row.note, variance_amount_usd=row.variance_amount_usd,
                    state=row.state, cleared_at=utc))
                cleared_refs.append(row.exception_ref)
            block.exception_rows = [r for r in block.exception_rows if r not in targets]
            MainModel(**self.config.model_dump())
            self._record_event("EXCEPTIONS_CLEARED", block=block, range_=cleared_range,
                               before=before, after=json.dumps([]),
                               version=block.current_version,
                               note=", ".join(cleared_refs))
            summary = self._summary_view(block)
            return {
                "spreadsheetId": self.config.spreadsheet_id,
                "clearedRange": cleared_range,
                "clearedExceptionRefs": cleared_refs,
                "block": {"openExceptionRows": summary["openExceptionRows"],
                          "status": summary["status"],
                          "differenceUsd": summary["differenceUsd"]},
            }
        except _Refusal as exc:
            return exc.payload()

    def _readiness(self, block: ReconciliationBlock) -> List[dict]:
        checks: List[dict] = []
        sheet = block.sheet_title
        ledger = block.ledger_post_credit_balance_usd
        credit = self._credit_applied(block)
        difference = self._difference(block)
        checks.append({
            "check": "ledger_balance_recorded", "passed": ledger is not None,
            "detail": (f"Ledger post-credit balance is {self._fmt_money(ledger)} USD"
                       if ledger is not None else "No ledger post-credit balance recorded"),
            "blockingCells": [] if ledger is not None else [_a1(sheet, "B25")]})
        credit_ok = credit <= 0 or bool(block.credit_reference.strip())
        checks.append({
            "check": "credit_reference_present", "passed": credit_ok,
            "detail": (f"Credit reference is {block.credit_reference}" if credit_ok
                       else "A credit amount is recorded with no credit reference"),
            "blockingCells": [] if credit_ok else [_a1(sheet, "B23")]})
        diff_ok = difference is not None and _dec(difference) == _dec(0)
        checks.append({
            "check": "difference_zero", "passed": diff_ok,
            "detail": ("Difference is 0.00 USD" if diff_ok
                       else "Difference is " + ("blank" if difference is None
                                                else self._fmt_money(difference) + " USD")),
            "blockingCells": [] if diff_ok else [_a1(sheet, "E25")]})
        errors = self._formula_errors(block)
        checks.append({
            "check": "no_formula_errors", "passed": not errors,
            "detail": ("No error cells in the block" if not errors else
                       "; ".join(f"{e['cell']} {e['type']}" for e in errors)),
            "blockingCells": [e["cell"] for e in errors]})
        blocking: List[str] = []
        for line in block.lines:
            if line.ordered_quantity is None:
                continue
            row = self._line_row(line.bill_line_number)
            if line.received_quantity is None:
                blocking.append(_a1(sheet, f"G{row}"))
            if not line.receipt_reference.strip():
                blocking.append(_a1(sheet, f"H{row}"))
        checks.append({
            "check": "lines_matched", "passed": not blocking,
            "detail": ("Every ordered line carries a received quantity and receipt reference"
                       if not blocking else f"{len(blocking)} line cells still unmatched"),
            "blockingCells": blocking})
        open_rows = [row for row in block.exception_rows if not row.note.strip()]
        checks.append({
            "check": "exceptions_explained", "passed": not open_rows,
            "detail": f"{len(open_rows)} unexplained exception rows",
            "blockingCells": [row.row_range for row in open_rows]})
        pending = [v for v in self._versions_for(block.vendor_bill_number, block.period)
                   if v.status == "SUBMITTED"]
        checks.append({
            "check": "no_pending_version", "passed": not pending,
            "detail": ("No version awaiting sign-off" if not pending else
                       "Version " + ", ".join(v.reconciliation_version for v in pending)
                       + " is awaiting sign-off"),
            "blockingCells": [_a1(sheet, "E27")] if pending else []})
        allowed = block.approval_standing in ("NOT_SUBMITTED", "RETURNED", "REOPENED",
                                              "SUPERSEDED", "STALE")
        checks.append({
            "check": "standing_allows_submission", "passed": allowed,
            "detail": f"Approval standing is {block.approval_standing}",
            "blockingCells": [] if allowed else [_a1(sheet, "B27")]})
        if block.approval_standing in ("REOPENED", "SUPERSEDED"):
            evidence = [self.config.events[eid] for eid in self.config.event_order
                        if eid in self.config.events
                        and self.config.events[eid].event_type in (
                            "LINE_MATCHED", "LEDGER_BALANCE_RECORDED", "EXCEPTION_ADDED",
                            "CELL_CORRECTED")
                        and self.config.events[eid].vendor_bill_number == block.vendor_bill_number
                        and self.config.events[eid].period == block.period
                        and int(eid.split("-")[-1]) > block.reopened_seq]
            checks.append({
                "check": "reopen_documented", "passed": bool(evidence),
                "detail": ("Matching work recorded after the reopen" if evidence else
                           "No matching, ledger, exception or correction work recorded after "
                           "the reopen"),
                "blockingCells": [] if evidence else [_a1(sheet, "B27")]})
        return checks

    @tool
    def check_reconciliation_readiness(self, vendor_bill_number: str, period: str) -> dict:
        """Evaluate every pre-submission condition for one bill and period.

        Args:
            vendor_bill_number: Supplier bill number keying the case, e.g. "NW-4471".
            period: Calendar-month period of the block, e.g. "2026-07".

        Returns:
            ready (true only when every check passes) and a checks array of {check,
            passed, detail, blockingCells} naming the exact cells that block submission,
            plus the current summary values. Nothing is stored.
        """
        try:
            block = self._require_block(vendor_bill_number, period)
            checks = self._readiness(block)
            return {
                "vendorBillNumber": block.vendor_bill_number,
                "period": block.period,
                "ready": all(check["passed"] for check in checks),
                "checks": checks,
                "summary": self._summary_view(block),
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def correct_block_value(self, vendor_bill_number: str, period: str, target: str,
                            new_value: str, reason_code: str,
                            bill_line_number: Optional[int] = None,
                            exception_ref: Optional[str] = None,
                            note: Optional[str] = None) -> dict:
        """Repair a mis-keyed operator-input cell, keeping before/after in the audit trail.

        Args:
            vendor_bill_number: Supplier bill number keying the case, e.g. "NW-4471".
            period: Calendar-month period; must be the open 2026-07.
            target: LINE_RECEIVED_QUANTITY, LINE_RECEIPT_REFERENCE, LINE_NOTE,
                LEDGER_POST_CREDIT_BALANCE, CREDIT_REFERENCE, CREDIT_APPLIED_AMOUNT,
                EXCEPTION_BILL_LINE, EXCEPTION_CODE, EXCEPTION_NOTE or
                EXCEPTION_VARIANCE_AMOUNT.
            new_value: Corrected value as text; numeric targets parse it as a finite
                number (received quantity and credit amounts >= 0).
            reason_code: MISKEYED_VALUE, WRONG_SOURCE_VALUE or WRONG_EXCEPTION_ROW.
            bill_line_number: Line number, required for LINE_* targets.
            exception_ref: Exception reference, required for EXCEPTION_* targets.
            note: Optional explanation stored on the event.

        Returns:
            The target, updatedRange, before and after values, reasonCode, eventId, the
            labels of versions marked STALE, the recalculated line when applicable and the
            block summary. Awaiting-approval and approved blocks are refused.
        """
        try:
            block = self._require_block(vendor_bill_number, period)
            self._require_open(block)
            if block.approval_standing == "AWAITING_APPROVAL":
                raise _Refusal(409, "FAILED_PRECONDITION",
                               f"Block {block.vendor_bill_number} / {block.period} is awaiting "
                               "approval; record the supervisor's return before correcting cells",
                               "vendor_bill_number")
            if block.approval_standing == "APPROVED":
                raise _Refusal(409, "FAILED_PRECONDITION",
                               f"Block {block.vendor_bill_number} / {block.period} is approved; "
                               "the supervisor must reopen it before cells are corrected",
                               "vendor_bill_number")
            if reason_code not in CORRECTION_REASON_CODES:
                raise _Refusal(400, "INVALID_ARGUMENT", f"Unknown reason_code: {reason_code}",
                               "reason_code")
            if not isinstance(new_value, str):
                raise _Refusal(400, "INVALID_ARGUMENT", "new_value must be text", "new_value")
            line_targets = ("LINE_RECEIVED_QUANTITY", "LINE_RECEIPT_REFERENCE", "LINE_NOTE")
            exception_targets = ("EXCEPTION_BILL_LINE", "EXCEPTION_CODE", "EXCEPTION_NOTE",
                                 "EXCEPTION_VARIANCE_AMOUNT")
            ledger_targets = ("LEDGER_POST_CREDIT_BALANCE", "CREDIT_REFERENCE",
                              "CREDIT_APPLIED_AMOUNT")
            if target not in line_targets + exception_targets + ledger_targets:
                raise _Refusal(400, "INVALID_ARGUMENT", f"Unknown correction target: {target}",
                               "target")

            def parse_amount(text: str, field: str) -> float:
                try:
                    parsed = Decimal(text.strip())
                except (InvalidOperation, AttributeError):
                    raise _Refusal(400, "INVALID_ARGUMENT", f"{field} must be a number", field)
                if not parsed.is_finite() or parsed < 0:
                    raise _Refusal(400, "INVALID_ARGUMENT",
                                   f"{field} must be a non-negative finite number", field)
                try:
                    number = float(parsed)
                except (OverflowError, ValueError):
                    raise _Refusal(400, "INVALID_ARGUMENT",
                                   f"{field} must be a finite number", field)
                if number != number or number in (float("inf"), float("-inf")) or number > 1e12:
                    raise _Refusal(400, "INVALID_ARGUMENT",
                                   f"{field} must be a finite number no greater than 1e12",
                                   field)
                return _money(number)

            cell = ""
            before = ""
            after = new_value
            line_view = None
            if target in line_targets:
                if isinstance(bill_line_number, bool) or not isinstance(bill_line_number, int):
                    raise _Refusal(400, "INVALID_ARGUMENT",
                                   "bill_line_number is required for LINE_* targets",
                                   "bill_line_number")
                line = self._line_by_number(block, bill_line_number)
                row = self._line_row(line.bill_line_number)
                if target == "LINE_RECEIVED_QUANTITY":
                    cell = _a1(block.sheet_title, f"G{row}")
                    before = self._fmt_number(line.received_quantity)
                    value = parse_amount(new_value, "new_value")
                    if line.ordered_quantity is None:
                        raise _Refusal(400, "INVALID_ARGUMENT",
                                       f"Line {line.bill_line_number} has no ordered quantity",
                                       "bill_line_number")
                    after = self._fmt_number(value)
                    line.received_quantity = value
                elif target == "LINE_RECEIPT_REFERENCE":
                    cell = _a1(block.sheet_title, f"H{row}")
                    before = line.receipt_reference
                    line.receipt_reference = new_value
                else:
                    cell = _a1(block.sheet_title, f"K{row}")
                    before = line.line_note
                    line.line_note = new_value
                line_view = self._line_view(line)
            elif target in ledger_targets:
                if target == "LEDGER_POST_CREDIT_BALANCE":
                    cell = _a1(block.sheet_title, "B25")
                    before = self._fmt_money(block.ledger_post_credit_balance_usd)
                    value = parse_amount(new_value, "new_value")
                    after = self._fmt_money(value)
                    block.ledger_post_credit_balance_usd = value
                elif target == "CREDIT_APPLIED_AMOUNT":
                    cell = _a1(block.sheet_title, "E23")
                    before = self._fmt_money(block.credit_applied_usd)
                    value = parse_amount(new_value, "new_value")
                    if value > 0 and not block.credit_reference.strip():
                        raise _Refusal(409, "FAILED_PRECONDITION",
                                       "credit_reference is required when a credit amount is "
                                       "recorded; correct CREDIT_REFERENCE first", "new_value")
                    after = self._fmt_money(value)
                    block.credit_applied_usd = value
                else:
                    cell = _a1(block.sheet_title, "B23")
                    before = block.credit_reference
                    block.credit_reference = new_value
            else:
                if not isinstance(exception_ref, str) or not exception_ref.strip():
                    raise _Refusal(400, "INVALID_ARGUMENT",
                                   "exception_ref is required for EXCEPTION_* targets",
                                   "exception_ref")
                row = self._exception_by_ref(block, exception_ref)
                cell = row.row_range
                if target == "EXCEPTION_BILL_LINE":
                    try:
                        number = int(Decimal(new_value.strip()))
                    except (InvalidOperation, ValueError, AttributeError, OverflowError):
                        raise _Refusal(400, "INVALID_ARGUMENT",
                                       "new_value must be a whole line number", "new_value")
                    self._line_by_number(block, number)
                    before = str(row.bill_line)
                    row.bill_line = number
                elif target == "EXCEPTION_CODE":
                    if new_value not in EXCEPTION_CODES:
                        raise _Refusal(400, "INVALID_ARGUMENT",
                                       f"Unknown exception code: {new_value}", "new_value")
                    before = row.code
                    row.code = new_value
                elif target == "EXCEPTION_NOTE":
                    before = row.note
                    row.note = new_value
                    row.state = "EXPLAINED" if new_value.strip() else "OPEN"
                    utc, _ = self._stamps()
                    row.explained_at = utc if new_value.strip() else ""
                else:
                    before = self._fmt_money(row.variance_amount_usd)
                    value = parse_amount(new_value, "new_value")
                    after = self._fmt_money(value)
                    row.variance_amount_usd = value
            MainModel(**self.config.model_dump())
            stale: List[str] = []
            for version in self._versions_for(block.vendor_bill_number, block.period):
                if version.status in ("RETURNED", "REOPENED", "SUBMITTED"):
                    version.status = "STALE"
                    stale.append(version.reconciliation_version)
                    if version.reconciliation_version not in block.stale_version_labels:
                        block.stale_version_labels.append(version.reconciliation_version)
            event = self._record_event("CELL_CORRECTED", block=block, range_=cell,
                                       before=before, after=after, reason_code=reason_code,
                                       version=block.current_version, note=note or "")
            result = {
                "vendorBillNumber": block.vendor_bill_number,
                "period": block.period,
                "target": target,
                "updatedRange": cell,
                "before": before,
                "after": after,
                "reasonCode": reason_code,
                "eventId": event.event_id,
                "staleVersions": stale,
                "block": self._summary_view(block),
            }
            if line_view is not None:
                result["line"] = line_view
            return result
        except _Refusal as exc:
            return exc.payload()

    def _snapshot(self, block: ReconciliationBlock) -> CellSnapshot:
        summary = self._summary(block)
        lines = []
        for line in block.lines:
            lines.append([
                str(line.bill_line_number), line.description,
                self._fmt_number(line.ordered_quantity), self._fmt_number(line.billed_quantity),
                self._fmt_money(line.unit_price_usd), self._fmt_money(line.billed_amount_usd),
                self._fmt_number(line.received_quantity), line.receipt_reference,
                self._fmt_money(_formula_matched(line)), _formula_flag(line), line.line_note])
        exceptions = [[row.exception_ref, str(row.bill_line), row.code, row.note,
                       self._fmt_money(row.variance_amount_usd)]
                      for row in block.exception_rows]
        return CellSnapshot(
            line_range=block.line_range, summary_range=_a1(block.sheet_title, SUMMARY_RANGE),
            exception_range=block.exception_range, lines=lines, exceptions=exceptions,
            summary=SummarySnapshot(
                billed_total_usd=summary["billed_total_usd"],
                matched_total_usd=summary["matched_total_usd"],
                credit_reference=summary["credit_reference"],
                credit_applied_usd=summary["credit_applied_usd"],
                reconciled_total_usd=summary["reconciled_total_usd"],
                ledger_post_credit_balance_usd=summary["ledger_post_credit_balance_usd"] or 0.0,
                difference_usd=summary["difference_usd"] or 0.0,
                open_exception_rows=summary["open_exception_rows"],
                status=summary["status"]))

    @tool
    def submit_reconciliation(self, vendor_bill_number: str, period: str) -> dict:
        """Freeze the recalculated block as a named reconciliation version for sign-off.

        Args:
            vendor_bill_number: Supplier bill number keying the case, e.g. "NW-4471".
            period: Calendar-month period being closed; must be the open 2026-07.

        Returns:
            The minted reconciliationVersion label and sequence, the frozen USD totals,
            credit reference, exceptions and the AWAITING_APPROVAL standing the supervisor
            works from. Refused with the failing readiness checks and their cells when any
            check fails; no version is minted and the sheet is unchanged.
        """
        try:
            block = self._require_block(vendor_bill_number, period)
            self._require_open(block)
            checks = self._readiness(block)
            failing = [c for c in checks if not c["passed"]]
            if failing:
                detail = "; ".join(
                    f"{c['check']} (" + (", ".join(c["blockingCells"]) or c["detail"]) + ")"
                    for c in failing)
                raise _Refusal(409, "FAILED_PRECONDITION",
                               f"Readiness checks failed: {detail}; no version minted",
                               "vendor_bill_number")
            versions = self._versions_for(block.vendor_bill_number, block.period)
            sequence = (max((v.version_sequence for v in versions), default=0)) + 1
            label = f"{block.vendor_bill_number}-{block.period}-v{sequence}"
            if label in self.config.versions:
                raise _Refusal(409, "FAILED_PRECONDITION",
                               f"Version label {label} is already used",
                               "vendor_bill_number")
            utc, local = self._stamps()
            summary = self._summary(block)
            snapshot = self._snapshot(block)
            version = ReconciliationVersion(
                reconciliation_version=label, version_sequence=sequence,
                vendor_bill_number=block.vendor_bill_number, period=block.period,
                status="SUBMITTED", approval_standing="AWAITING_APPROVAL",
                submitted_at=utc, submitted_at_local=local, submitted_by="bookkeeper",
                sheet_title=block.sheet_title, block_range=block.block_range,
                currency=block.currency, billed_total_usd=summary["billed_total_usd"],
                matched_total_usd=summary["matched_total_usd"],
                credit_reference=summary["credit_reference"],
                credit_applied_usd=summary["credit_applied_usd"],
                reconciled_total_usd=summary["reconciled_total_usd"],
                ledger_post_credit_balance_usd=summary["ledger_post_credit_balance_usd"] or 0.0,
                difference_usd=summary["difference_usd"] or 0.0,
                open_exception_count=summary["open_exception_rows"],
                exceptions=[ExceptionRow(**row.model_dump()) for row in block.exception_rows],
                formula_errors=[FormulaError(**e) for e in self._formula_errors(block)],
                cell_snapshot=snapshot,
                standing_history=[StandingEntry(standing="AWAITING_APPROVAL", occurred_at=utc)])
            self.config.versions[label] = version
            block.version_counter = sequence
            block.current_version = label
            block.approval_standing = "AWAITING_APPROVAL"
            for previous in versions:
                if previous.status in ("RETURNED", "REOPENED", "SUPERSEDED", "STALE"):
                    previous.superseded_by = label
            MainModel(**self.config.model_dump())
            self._record_event("VERSION_SUBMITTED", block=block, version=label,
                               range_=block.block_range, after=label)
            return {
                "reconciliationVersion": version.reconciliation_version,
                "versionSequence": version.version_sequence,
                "vendorBillNumber": block.vendor_bill_number,
                "period": block.period,
                "status": version.status,
                "approvalStanding": version.approval_standing,
                "submittedAt": version.submitted_at,
                "submittedAtLocal": version.submitted_at_local,
                "submittedBy": version.submitted_by,
                "sheetTitle": version.sheet_title,
                "blockRange": version.block_range,
                "currency": version.currency,
                "billedTotalUsd": version.billed_total_usd,
                "matchedTotalUsd": version.matched_total_usd,
                "creditReference": version.credit_reference,
                "creditAppliedUsd": version.credit_applied_usd,
                "reconciledTotalUsd": version.reconciled_total_usd,
                "ledgerPostCreditBalanceUsd": version.ledger_post_credit_balance_usd,
                "differenceUsd": version.difference_usd,
                "openExceptionCount": version.open_exception_count,
                "exceptions": [self._exception_view(row) for row in version.exceptions],
                "formulaErrors": [e.model_dump() for e in version.formula_errors],
            }
        except _Refusal as exc:
            return exc.payload()

    def _require_version(self, bill: str, period: str, label: str) -> ReconciliationVersion:
        if not isinstance(label, str) or not label.strip():
            raise _Refusal(400, "INVALID_ARGUMENT", "reconciliation_version is required",
                           "reconciliation_version")
        version = self.config.versions.get(label)
        if version is None or version.vendor_bill_number != bill or version.period != period:
            raise _Refusal(404, "NOT_FOUND",
                           f"No version {label} for vendor bill {bill} period {period}",
                           "reconciliation_version")
        return version

    def _version_view(self, version: ReconciliationVersion) -> dict:
        return {
            "reconciliationVersion": version.reconciliation_version,
            "versionSequence": version.version_sequence,
            "vendorBillNumber": version.vendor_bill_number,
            "period": version.period,
            "status": version.status,
            "approvalStanding": version.approval_standing,
            "submittedAt": version.submitted_at,
            "submittedAtLocal": version.submitted_at_local,
            "submittedBy": version.submitted_by,
            "sheetTitle": version.sheet_title,
            "blockRange": version.block_range,
            "currency": version.currency,
            "billedTotalUsd": version.billed_total_usd,
            "matchedTotalUsd": version.matched_total_usd,
            "creditReference": version.credit_reference,
            "creditAppliedUsd": version.credit_applied_usd,
            "reconciledTotalUsd": version.reconciled_total_usd,
            "ledgerPostCreditBalanceUsd": version.ledger_post_credit_balance_usd,
            "differenceUsd": version.difference_usd,
            "openExceptionCount": version.open_exception_count,
            "exceptions": [self._exception_view(row) for row in version.exceptions],
            "formulaErrors": [e.model_dump() for e in version.formula_errors],
            "cellSnapshot": {
                "lineRange": version.cell_snapshot.line_range,
                "summaryRange": version.cell_snapshot.summary_range,
                "exceptionRange": version.cell_snapshot.exception_range,
                "lines": version.cell_snapshot.lines,
                "exceptions": version.cell_snapshot.exceptions,
                "summary": {
                    "billedTotalUsd": version.cell_snapshot.summary.billed_total_usd,
                    "matchedTotalUsd": version.cell_snapshot.summary.matched_total_usd,
                    "creditReference": version.cell_snapshot.summary.credit_reference,
                    "creditAppliedUsd": version.cell_snapshot.summary.credit_applied_usd,
                    "reconciledTotalUsd": version.cell_snapshot.summary.reconciled_total_usd,
                    "ledgerPostCreditBalanceUsd":
                        version.cell_snapshot.summary.ledger_post_credit_balance_usd,
                    "differenceUsd": version.cell_snapshot.summary.difference_usd,
                    "openExceptionRows": version.cell_snapshot.summary.open_exception_rows,
                    "status": version.cell_snapshot.summary.status},
            },
            "returnReasonCode": version.return_reason_code,
            "returnNote": version.return_note,
            "approvalId": version.approval_id,
            "supersededBy": version.superseded_by,
            "standingHistory": [{"standing": s.standing, "occurredAt": s.occurred_at,
                                  "approvalId": s.approval_id, "evidenceRef": s.evidence_ref}
                                 for s in version.standing_history],
        }

    @tool
    def get_reconciliation_version(self, vendor_bill_number: str, period: str,
                                   reconciliation_version: str) -> dict:
        """Read one submitted reconciliation version and its standing history.

        Args:
            vendor_bill_number: Supplier bill number keying the case, e.g. "NW-4471".
            period: Calendar-month period, e.g. "2026-07".
            reconciliation_version: Version label, e.g. "NW-4471-2026-07-v1".

        Returns:
            The frozen USD totals, credit reference, exceptions and cellSnapshot as
            submitted, plus the return reason, approval id, supersededBy and the ordered
            standingHistory. Reads never change a status.
        """
        try:
            version = self._require_version(vendor_bill_number, period, reconciliation_version)
            return self._version_view(version)
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_reconciliation_versions(self, vendor_bill_number: str, period: str,
                                     status: Optional[str] = None,
                                     submitted_from: Optional[str] = None,
                                     submitted_to: Optional[str] = None) -> dict:
        """List the submitted versions for one bill and period, newest first.

        Args:
            vendor_bill_number: Supplier bill number keying the case, e.g. "NW-4471".
            period: Calendar-month period, e.g. "2026-07".
            status: Optional filter: SUBMITTED, APPROVED, RETURNED, REOPENED, SUPERSEDED or
                STALE.
            submitted_from: Optional inclusive lower bound on submitted_at, ISO-8601 UTC.
            submitted_to: Optional inclusive upper bound on submitted_at, ISO-8601 UTC.

        Returns:
            A versions array newest sequence first with label, status, standing, submission
            instants, reconciled total, difference, approval id, supersededBy and an
            isCurrent flag on the latest version. An empty array is not an error.
        """
        try:
            if not isinstance(period, str) or period not in PERIODS:
                raise _Refusal(400, "INVALID_ARGUMENT", f"Unknown period: {period}", "period")
            if status is not None and status not in ("SUBMITTED", "APPROVED", "RETURNED",
                                                     "REOPENED", "SUPERSEDED", "STALE"):
                raise _Refusal(400, "INVALID_ARGUMENT", f"Unknown status: {status}", "status")
            lower = None
            if submitted_from is not None:
                lower = _parse_instant(submitted_from)
                if lower is None:
                    raise _Refusal(400, "INVALID_ARGUMENT",
                                   "submitted_from must be an ISO-8601 instant",
                                   "submitted_from")
            upper = None
            if submitted_to is not None:
                upper = _parse_instant(submitted_to)
                if upper is None:
                    raise _Refusal(400, "INVALID_ARGUMENT",
                                   "submitted_to must be an ISO-8601 instant", "submitted_to")
            versions = self._versions_for(vendor_bill_number, period)
            latest = versions[-1].reconciliation_version if versions else ""
            rows = []
            for version in reversed(versions):
                if status is not None and version.status != status:
                    continue
                instant = _parse_instant(version.submitted_at)
                if lower is not None and instant is not None and instant < lower:
                    continue
                if upper is not None and instant is not None and instant > upper:
                    continue
                rows.append({
                    "reconciliationVersion": version.reconciliation_version,
                    "versionSequence": version.version_sequence,
                    "status": version.status,
                    "approvalStanding": version.approval_standing,
                    "submittedAt": version.submitted_at,
                    "submittedAtLocal": version.submitted_at_local,
                    "reconciledTotalUsd": version.reconciled_total_usd,
                    "differenceUsd": version.difference_usd,
                    "openExceptionCount": version.open_exception_count,
                    "approvalId": version.approval_id,
                    "supersededBy": version.superseded_by,
                    "isCurrent": version.reconciliation_version == latest,
                })
            return {"vendorBillNumber": vendor_bill_number, "period": period,
                    "versions": rows}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def record_return(self, vendor_bill_number: str, period: str, reconciliation_version: str,
                      reason_code: str, note: str) -> dict:
        """Mirror the supervisor's return of one submitted reconciliation version.

        Args:
            vendor_bill_number: Supplier bill number keying the case, e.g. "NW-4471".
            period: Calendar-month period, e.g. "2026-07".
            reconciliation_version: Version label being returned, e.g.
                "NW-4471-2026-07-v1"; it must still be SUBMITTED.
            reason_code: LEDGER_MISMATCH, UNDOCUMENTED_EXCEPTION, MISSING_RECEIPT,
                WRONG_VERSION or OTHER.
            note: Supervisor's note explaining the return; must be non-blank.

        Returns:
            The version now RETURNED with its return reason and note, and the block standing
            RETURNED with its current version. The frozen snapshot is left untouched.
        """
        try:
            version = self._require_version(vendor_bill_number, period, reconciliation_version)
            block = self._require_block(vendor_bill_number, period)
            self._require_open(block)
            if version.status != "SUBMITTED":
                raise _Refusal(409, "FAILED_PRECONDITION",
                               f"Version {version.reconciliation_version} is {version.status}, "
                               "not awaiting approval", "reconciliation_version")
            if reason_code not in RETURN_REASON_CODES:
                raise _Refusal(400, "INVALID_ARGUMENT", f"Unknown reason_code: {reason_code}",
                               "reason_code")
            if not isinstance(note, str) or not note.strip():
                raise _Refusal(400, "INVALID_ARGUMENT", "note must be non-blank", "note")
            utc, _ = self._stamps()
            version.status = "RETURNED"
            version.approval_standing = "RETURNED"
            version.return_reason_code = reason_code
            version.return_note = note
            version.standing_history.append(StandingEntry(
                standing="RETURNED", occurred_at=utc, evidence_ref=reason_code))
            block.approval_standing = "RETURNED"
            MainModel(**self.config.model_dump())
            self._record_event("VERSION_RETURNED", block=block,
                               version=version.reconciliation_version,
                               range_=block.block_range, after=reason_code, note=note)
            summary = self._summary_view(block)
            return {
                "reconciliationVersion": version.reconciliation_version,
                "vendorBillNumber": block.vendor_bill_number,
                "period": block.period,
                "status": version.status,
                "approvalStanding": version.approval_standing,
                "returnReasonCode": version.return_reason_code,
                "returnNote": version.return_note,
                "block": {"approvalStanding": summary["approvalStanding"],
                          "status": summary["status"],
                          "currentVersion": summary["currentVersion"]},
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def record_approval_standing(self, vendor_bill_number: str, period: str,
                                 reconciliation_version: str, standing: str,
                                 approval_id: str, evidence_reference: str) -> dict:
        """Mirror the supervisor's later standing for an approved reconciliation version.

        Args:
            vendor_bill_number: Supplier bill number keying the case, e.g. "NW-4471".
            period: Calendar-month period, e.g. "2026-07".
            reconciliation_version: Version label the standing covers, e.g.
                "NW-4471-2026-07-v1".
            standing: APPROVED (from awaiting approval), or REOPENED or SUPERSEDED (from an
                approved version).
            approval_id: Opaque approval identifier from the sign-off, e.g. "APR-9001".
            evidence_reference: Reference to the evidence behind the change, e.g.
                "CREDIT-CN-124".

        Returns:
            The version with its new status and standing, the recorded instant, and the
            block standing put back to matching. Reopening never edits quantities, totals,
            exceptions or the frozen snapshot.
        """
        try:
            version = self._require_version(vendor_bill_number, period, reconciliation_version)
            block = self._require_block(vendor_bill_number, period)
            self._require_open(block)
            if standing not in ("APPROVED", "REOPENED", "SUPERSEDED"):
                raise _Refusal(400, "INVALID_ARGUMENT", f"Unknown standing: {standing}",
                               "standing")
            if not isinstance(approval_id, str) or not approval_id.strip():
                raise _Refusal(400, "INVALID_ARGUMENT", "approval_id must be non-blank",
                               "approval_id")
            if not isinstance(evidence_reference, str) or not evidence_reference.strip():
                raise _Refusal(400, "INVALID_ARGUMENT", "evidence_reference must be non-blank",
                               "evidence_reference")
            legal = ((standing == "APPROVED" and version.status == "SUBMITTED") or
                     (standing in ("REOPENED", "SUPERSEDED") and version.status == "APPROVED"))
            if not legal:
                raise _Refusal(409, "FAILED_PRECONDITION",
                               f"Cannot record {standing} for version "
                               f"{version.reconciliation_version} in status {version.status}",
                               "standing")
            utc, _ = self._stamps()
            version.status = standing
            version.approval_standing = standing
            version.approval_id = approval_id
            version.standing_history.append(StandingEntry(
                standing=standing, occurred_at=utc, approval_id=approval_id,
                evidence_ref=evidence_reference))
            block.approval_standing = standing
            if standing in ("REOPENED", "SUPERSEDED"):
                block.reopened_at = utc
                block.reopened_seq = self.config.event_seq
            MainModel(**self.config.model_dump())
            self._record_event("STANDING_RECORDED", block=block,
                               version=version.reconciliation_version,
                               range_=block.block_range, after=standing,
                               note=evidence_reference)
            summary = self._summary_view(block)
            return {
                "reconciliationVersion": version.reconciliation_version,
                "vendorBillNumber": block.vendor_bill_number,
                "period": block.period,
                "status": version.status,
                "approvalStanding": version.approval_standing,
                "approvalId": version.approval_id,
                "evidenceReference": evidence_reference,
                "standingRecordedAt": utc,
                "block": {"approvalStanding": summary["approvalStanding"],
                          "status": summary["status"],
                          "differenceUsd": summary["differenceUsd"],
                          "openExceptionRows": summary["openExceptionRows"],
                          "currentVersion": summary["currentVersion"]},
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_workbook_events(self, vendor_bill_number: Optional[str] = None,
                             period: Optional[str] = None,
                             event_type: Optional[str] = None,
                             reconciliation_version: Optional[str] = None,
                             page_size: Optional[int] = None,
                             page_token: Optional[str] = None) -> dict:
        """Read the workbook's append-only audit trail, newest event first.

        Args:
            vendor_bill_number: Optional bill filter, e.g. "NW-4471".
            period: Optional period filter, e.g. "2026-07".
            event_type: Optional type filter such as LINE_MATCHED, CELL_CORRECTED,
                EXCEPTIONS_CLEARED or VERSION_SUBMITTED.
            reconciliation_version: Optional version filter, e.g. "NW-4471-2026-07-v1".
            page_size: Rows per page, 1-200; defaults to 50.
            page_token: Opaque token from a previous response's nextPageToken.

        Returns:
            An events array with each event's type, bill, period, version, instants, range,
            before, after, reasonCode and note, plus nextPageToken for the following page.
        """
        try:
            size = 50 if page_size is None else page_size
            if isinstance(size, bool) or not isinstance(size, int) or size < 1 or size > 200:
                raise _Refusal(400, "INVALID_ARGUMENT", "page_size must be 1-200", "page_size")
            offset = 0
            if page_token is not None:
                if not isinstance(page_token, str):
                    raise _Refusal(400, "INVALID_ARGUMENT", "page_token must be text",
                                   "page_token")
                try:
                    offset = int(page_token)
                except ValueError:
                    raise _Refusal(400, "INVALID_ARGUMENT", "page_token is not valid",
                                   "page_token")
                if offset < 0:
                    raise _Refusal(400, "INVALID_ARGUMENT", "page_token is not valid",
                                   "page_token")
            matching = []
            for event_id in reversed(self.config.event_order):
                event = self.config.events.get(event_id)
                if event is None:
                    continue
                if vendor_bill_number is not None and event.vendor_bill_number != vendor_bill_number:
                    continue
                if period is not None and event.period != period:
                    continue
                if event_type is not None and event.event_type != event_type:
                    continue
                if reconciliation_version is not None and \
                        event.reconciliation_version != reconciliation_version:
                    continue
                matching.append(event)
            page = matching[offset:offset + size]
            next_token = ""
            if offset + size < len(matching):
                next_token = str(offset + size)
            return {
                "events": [{
                    "eventId": e.event_id, "eventType": e.event_type,
                    "vendorBillNumber": e.vendor_bill_number, "period": e.period,
                    "reconciliationVersion": e.reconciliation_version,
                    "occurredAt": e.occurred_at, "occurredAtLocal": e.occurred_at_local,
                    "actor": e.actor, "range": e.range, "before": e.before,
                    "after": e.after, "reasonCode": e.reason_code, "note": e.note}
                    for e in page],
                "nextPageToken": next_token,
            }
        except _Refusal as exc:
            return exc.payload()


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the WorldAuthor cannot check for Seed and Advance edits."""
    blocks = after.get("blocks") or {}
    versions = after.get("versions") or {}
    receipts = after.get("receipt_log") or {}
    for key, block in blocks.items():
        bill = block.get("vendor_bill_number")
        period = block.get("period")
        if key != f"{bill}|{period}":
            raise ValueError(f"block {key}: key must be '<vendor_bill_number>|<period>', got "
                             f"{bill} / {period}")
        if period not in PERIODS:
            raise ValueError(f"block {key}: period {period} is not one of {sorted(PERIODS)}")
        numbers = set()
        for line in block.get("lines") or []:
            number = line.get("bill_line_number")
            if number in numbers:
                raise ValueError(f"block {key}: duplicate bill_line_number {number}")
            numbers.add(number)
            ordered = line.get("ordered_quantity")
            received = line.get("received_quantity")
            if ordered is None and received is not None:
                raise ValueError(f"block {key} line {number}: a line with no ordered quantity "
                                 "must leave received_quantity null")
            if received is not None and received < 0:
                raise ValueError(f"block {key} line {number}: received_quantity must be >= 0")
        for row in block.get("exception_rows") or []:
            if row.get("bill_line") not in numbers:
                raise ValueError(f"block {key} exception {row.get('exception_ref')}: bill_line "
                                 f"{row.get('bill_line')} is not a line of this block; accepted "
                                 f"lines are {sorted(numbers)}")
            if row.get("code") not in EXCEPTION_CODES:
                raise ValueError(f"block {key} exception {row.get('exception_ref')}: code "
                                 f"{row.get('code')} is not one of {EXCEPTION_CODES}")
        balance = block.get("ledger_post_credit_balance_usd")
        if balance is not None and balance < 0:
            raise ValueError(f"block {key}: ledger_post_credit_balance_usd must be >= 0")
    for label, version in versions.items():
        if label != version.get("reconciliation_version"):
            raise ValueError(f"version {label}: key must equal reconciliation_version")
        block_key = f"{version.get('vendor_bill_number')}|{version.get('period')}"
        if block_key not in blocks:
            raise ValueError(f"version {label}: no block {block_key}; create the block first")
        if version.get("status") not in ("SUBMITTED", "APPROVED", "RETURNED", "REOPENED",
                                         "SUPERSEDED", "STALE"):
            raise ValueError(f"version {label}: status {version.get('status')} is not a legal "
                             "version status")
        previous = (before.get("versions") or {}).get(label)
        if previous is not None and previous.get("cell_snapshot") != version.get("cell_snapshot"):
            raise ValueError(f"version {label}: a frozen cell_snapshot cannot be rewritten; its "
                             "snapshot and label are single-use")
    for ref, entry in receipts.items():
        if ref != entry.get("receipt_reference"):
            raise ValueError(f"receipt_log {ref}: key must equal receipt_reference")
        if entry.get("period") not in PERIODS:
            raise ValueError(f"receipt_log {ref}: period {entry.get('period')} is not one of "
                             f"{sorted(PERIODS)}")
        if (entry.get("received_quantity") or 0) < 0:
            raise ValueError(f"receipt_log {ref}: received_quantity must be >= 0")


TOOL_CLASS = Workbook
