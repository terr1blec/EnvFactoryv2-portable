"""LeaseGrid — the rent-statement workbook for Alder Court Apartments.

Rent accountant's member: a deliberately dumb two-dimensional spreadsheet with arbitrary
A1 rectangular reads, raw positional writes persisted verbatim with HTTP-style 200, an
append-only write log, protected prior rows and pending / cancelled / same-name decoy rows.
"""

import math
import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Constants and shared vocabularies
# ---------------------------------------------------------------------------

HEADER: List[str] = [
    "statement_id",
    "lease_reference",
    "tenant_name",
    "unit_code",
    "period_start",
    "period_end",
    "rent_charge",
    "settled_amount",
    "concession_code",
    "concession_credit",
    "applied_offset_code",
    "applied_offset_amount",
    "net_arrears",
    "status_note",
    "row_disposition",
]

Disposition = Literal[
    "PROTECTED-PRIOR",
    "ELIGIBLE-OPEN",
    "CANCELLED",
    "PENDING",
    "SAME-NAME-DECOY",
    "SETTLED-OTHER",
]
OffsetCode = Literal["OFF-APPROVED", "OFF-DISPUTED", "OFF-DENIED"]
ConcessionCode = Literal["RF-TURNOVER"]

ALL_DISPOSITIONS: List[str] = [
    "PROTECTED-PRIOR",
    "ELIGIBLE-OPEN",
    "CANCELLED",
    "PENDING",
    "SAME-NAME-DECOY",
    "SETTLED-OTHER",
]
ALL_OFFSET_CODES: List[str] = ["OFF-APPROVED", "OFF-DISPUTED", "OFF-DENIED"]
ALL_CONCESSION_CODES: List[str] = ["RF-TURNOVER"]

OPENING_TIME = "2026-07-20T14:00:00+00:00"
STATEMENTS = "Statements"
HISTORY = "ProtectedHistory"
SHEET_NAMES: List[str] = [STATEMENTS, HISTORY]

_COLUMNS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_CELL_RE = re.compile(r"^([A-Za-z]+)([0-9]+)$")
_BLANK = object()
_MAX_GRID_INT = 10 ** 15

# ---------------------------------------------------------------------------
# Deterministic grid / clock helpers (no wall clock, no hash(), no RNG)
# ---------------------------------------------------------------------------


def _col_letter(index: int) -> str:
    """1-based column index to spreadsheet letters (1 -> A, 26 -> Z, 27 -> AA)."""
    letters = ""
    while index > 0:
        index, remainder = divmod(index - 1, 26)
        letters = _COLUMNS[remainder] + letters
    return letters


def _col_index(letters: str) -> int:
    """Spreadsheet column letters to a 1-based index (A -> 1, Z -> 26, AA -> 27)."""
    value = 0
    for char in letters.upper():
        value = value * 26 + (ord(char) - 64)
    return value


def _parse_instant(value: str) -> datetime:
    text = (value or "").strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _nth_sunday(year: int, month: int, nth: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (nth - 1))


def _render_local(value: str) -> str:
    """Render a UTC instant in America/New_York (EDT/EST) with an explicit offset."""
    utc = _parse_instant(value)
    dst_start = datetime.combine(
        _nth_sunday(utc.year, 3, 2), datetime.min.time(), tzinfo=timezone.utc
    ) + timedelta(hours=7)
    dst_end = datetime.combine(
        _nth_sunday(utc.year, 11, 1), datetime.min.time(), tzinfo=timezone.utc
    ) + timedelta(hours=6)
    offset = timedelta(hours=-4) if dst_start <= utc < dst_end else timedelta(hours=-5)
    return utc.astimezone(timezone(offset)).isoformat()


def _is_iso_date(text: str) -> bool:
    if not isinstance(text, str) or len(text) != 10:
        return False
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        return False
    return parsed.isoformat() == text


class _RequestError(Exception):
    """Internal refusal carrying the workbook's HTTP-style error envelope."""

    def __init__(self, code: int, status: str, message: str, field: str) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        return {
            "error": {
                "code": self.code,
                "status": self.status,
                "message": self.message,
                "field": self.field,
            }
        }


def _parse_cell_key(key: str) -> Tuple[int, int]:
    if not isinstance(key, str):
        raise ValueError("cells: every cell key must be an A1 reference string such as 'K4'")
    match = _CELL_RE.match(key.strip())
    if not match:
        raise ValueError(f"cells: '{key}' is not an A1 cell reference such as 'K4'")
    return int(match.group(2)), _col_index(match.group(1))


# ---------------------------------------------------------------------------
# Seeded opening state (aligned with the shared 2026-07-20T14:00:00Z instant)
# ---------------------------------------------------------------------------

CellValue = Optional[Union[str, int, float, bool]]


def _header_cells() -> Dict[str, CellValue]:
    return {f"{_col_letter(index + 1)}1": label for index, label in enumerate(HEADER)}


def _row_cells(row: int, values: List[CellValue]) -> Dict[str, CellValue]:
    cells: Dict[str, CellValue] = {}
    for index, value in enumerate(values):
        if value is None:
            continue
        cells[f"{_col_letter(index + 1)}{row}"] = value
    return cells


_STATEMENT_ROWS: List[List[CellValue]] = [
    # row 2 – protected prior period, May 2026 settled
    [
        "STMT-2026-05-3B", "AC-3B-2025", "Vega, Marisol", "3B",
        "2026-05-01", "2026-05-31", 2170.0, 2170.0, "", 0.0, "", 0.0, 0.0,
        "PROTECTED-PRIOR; May 2026 rent settled 2026-05-06 under payment ref PMT-2026-05-3B-0388",
        "PROTECTED-PRIOR",
    ],
    # row 3 – protected prior period, June 2026 bill marked settled
    [
        "STMT-2026-06-3B", "AC-3B-2025", "Vega, Marisol", "3B",
        "2026-06-01", "2026-06-30", 2170.0, 2170.0, "", 0.0, "", 0.0, 0.0,
        "PROTECTED-PRIOR; June 2026 bill settled 2026-06-08 under payment ref PMT-2026-06-3B-0412",
        "PROTECTED-PRIOR",
    ],
    # row 4 – the eligible open case row; K:N (offset, amount, net, note) start blank
    [
        "STMT-2026-07-3B", "AC-3B-2025", "Vega, Marisol", "3B",
        "2026-07-01", "2026-07-31", 2170.0, 0.0, "RF-TURNOVER", 700.0,
        None, None, None, None, "ELIGIBLE-OPEN",
    ],
    # row 5 – cancelled supersession carrying a stale figure
    [
        "STMT-2026-07-3B-VOID", "AC-3B-2025", "Vega, Marisol", "3B",
        "2026-07-01", "2026-07-31", 2170.0, 0.0, "", 0.0, "", 0.0, 2170.0,
        "CANCELLED; superseded 2026-07-06 by STMT-2026-07-3B; the stale 2170.00 figure must not be quoted",
        "CANCELLED",
    ],
    # row 6 – same-name decoy: a different Marisol Vega on a different lease
    [
        "STMT-2026-07-5D", "AC-5D-2024", "Vega, Marisol", "5D",
        "2026-07-01", "2026-07-31", 1850.0, 0.0, "", 0.0, "", 0.0, 1850.0,
        "SAME-NAME-DECOY; different tenant on lease AC-5D-2024; July 2026 statement already correct",
        "SAME-NAME-DECOY",
    ],
    # row 7 – pending: lease AC-2C-2026 begins 2026-08-01, July not yet charged
    [
        "STMT-2026-07-2C", "AC-2C-2026", "Okafor, Daniel", "2C",
        "2026-07-01", "2026-07-31", None, 0.0, "", 0.0, "", 0.0, None,
        "PENDING; lease AC-2C-2026 begins 2026-08-01 so July 2026 is not yet charged",
        "PENDING",
    ],
    # row 8 – a different lease already settled
    [
        "STMT-2026-06-1A", "AC-1A-2026", "Nakamura, Kenji", "1A",
        "2026-06-01", "2026-06-30", 1950.0, 1950.0, "", 0.0, "", 0.0, 0.0,
        "SETTLED-OTHER; June 2026 settled 2026-06-05 under payment ref PMT-2026-06-1A-0207",
        "SETTLED-OTHER",
    ],
]

_HISTORY_ROWS: List[List[CellValue]] = [
    [
        "STMT-2026-01-3B", "AC-3B-2025", "Vega, Marisol", "3B",
        "2026-01-01", "2026-01-31", 2170.0, 2170.0, "", 0.0, "", 0.0, 0.0,
        "PROTECTED-PRIOR; January 2026 rent settled 2026-01-06",
        "PROTECTED-PRIOR",
    ],
    [
        "STMT-2026-03-3B", "AC-3B-2025", "Vega, Marisol", "3B",
        "2026-03-01", "2026-03-31", 2170.0, 2170.0, "", 0.0, "", 0.0, 0.0,
        "PROTECTED-PRIOR; March 2026 rent settled 2026-03-05",
        "PROTECTED-PRIOR",
    ],
    [
        "STMT-2026-04-5D", "AC-5D-2024", "Vega, Marisol", "5D",
        "2026-04-01", "2026-04-30", 1850.0, 1850.0, "", 0.0, "", 0.0, 0.0,
        "PROTECTED-PRIOR; April 2026 rent settled 2026-04-03 on lease AC-5D-2024",
        "PROTECTED-PRIOR",
    ],
]


def _seed_workbook() -> "RentStatementWorkbook":
    return RentStatementWorkbook()


def _seed_sheets() -> Dict[str, "WorkbookSheet"]:
    return {
        STATEMENTS: WorkbookSheet(
            name=STATEMENTS,
            purpose=(
                "Statement rows for the 2026-06-01 to 2026-07-31 window, including the "
                "eligible open case row and the protected, cancelled, pending and "
                "same-name decoy rows"
            ),
            row_count=1000,
            column_count=26,
            protected_regions=[ProtectedRegion(a1_range="Statements!A2:O3", label="PROTECTED-PRIOR")],
        ),
        HISTORY: WorkbookSheet(
            name=HISTORY,
            purpose="Settled prior-period rows (January–April 2026) kept intact",
            row_count=1000,
            column_count=26,
            protected_regions=[ProtectedRegion(a1_range="ProtectedHistory!A2:O4", label="PROTECTED-PRIOR")],
        ),
    }


def _seed_cells() -> Dict[str, Dict[str, CellValue]]:
    statements = _header_cells()
    for index, row in enumerate(_STATEMENT_ROWS):
        statements.update(_row_cells(2 + index, row))
    history = _header_cells()
    for index, row in enumerate(_HISTORY_ROWS):
        history.update(_row_cells(2 + index, row))
    return {STATEMENTS: statements, HISTORY: history}


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class ProtectedRegion(BaseModel):
    """A static audit label marking a rectangle as protected prior-period records."""

    a1_range: str = Field(description="Sheet-prefixed A1 rectangle, e.g. 'Statements!A2:O3'.")
    label: str = Field(description="Audit label such as PROTECTED-PRIOR; never enforced against a write.")


class WorkbookSheet(BaseModel):
    """A named sheet with finite bounds and static protected-region labels."""

    name: str = Field(description="Sheet name used as the 'sheet' argument.")
    purpose: str = Field(description="Why the sheet exists.")
    row_count: int = Field(default=1000, ge=1, description="Grid height of the sheet.")
    column_count: int = Field(default=26, ge=1, description="Grid width of the sheet.")
    protected_regions: List[ProtectedRegion] = Field(
        default_factory=list, description="Static audit labels for protected prior records."
    )


class RentStatementWorkbook(BaseModel):
    """The single July 2026 rent-statement spreadsheet: fixed bounds and vocabularies."""

    spreadsheet_id: str = Field(
        default="1AlderCt-RentStmt-2026-07",
        description="Opaque workbook identifier echoed on every write response and log entry.",
    )
    title: str = Field(
        default="Alder Court Apartments — Rent Statement Workbook, July 2026",
        description="Display title of the workbook.",
    )
    currency: str = Field(default="USD", description="Currency of every money cell.")
    time_zone: str = Field(default="America/New_York", description="IANA zone used for log timestamps.")
    statement_window_start: str = Field(
        default="2026-06-01", description="First day of the billing window under review."
    )
    statement_window_end: str = Field(
        default="2026-07-31", description="Last day of the billing window under review."
    )
    grid_max_rows: int = Field(default=1000, ge=1, description="Finite grid height per sheet.")
    grid_max_columns: int = Field(default=26, ge=1, description="Finite grid width per sheet.")
    header_row: List[str] = Field(
        default_factory=lambda: list(HEADER), description="The 15 column labels A–O in order."
    )
    offset_codes: List[OffsetCode] = Field(
        default_factory=lambda: list(ALL_OFFSET_CODES),
        description="Closed offset-decision vocabulary shared with LeaseRepairs.",
    )
    concession_codes: List[ConcessionCode] = Field(
        default_factory=lambda: list(ALL_CONCESSION_CODES),
        description="Closed concession-code vocabulary.",
    )
    dispositions: List[Disposition] = Field(
        default_factory=lambda: list(ALL_DISPOSITIONS),
        description="Closed set of row dispositions used as audit labels.",
    )
    sheet_names: List[str] = Field(
        default_factory=lambda: list(SHEET_NAMES), description="Sheets in the workbook, in order."
    )


class StatementRow(BaseModel):
    """One rent-statement line as the column contract defines it (audit/authoring shape)."""

    statement_id: str = Field(description="Column A; statement identifier such as STMT-2026-07-3B.")
    lease_reference: str = Field(description="Column B; the operative lease key, e.g. AC-3B-2025.")
    tenant_name: str = Field(description="Column C; display-only tenant name, duplicates allowed.")
    unit_code: str = Field(description="Column D; unit such as 3B.")
    period_start: str = Field(description="Column E; ISO start date of the billed period.")
    period_end: str = Field(description="Column F; ISO end date of the billed period.")
    rent_charge: Optional[float] = Field(default=None, description="Column G; contractual monthly rent in USD.")
    settled_amount: Optional[float] = Field(default=None, description="Column H; amount already paid toward the charge.")
    concession_code: Optional[str] = Field(default=None, description="Column I; RF-TURNOVER when a concession applies.")
    concession_credit: Optional[float] = Field(default=None, description="Column J; prorated concession credit in USD.")
    applied_offset_code: Optional[str] = Field(
        default=None, description="Column K; the dated LeaseRepairs decision transcribed by the accountant."
    )
    applied_offset_amount: Optional[float] = Field(
        default=None, description="Column L; USD actually applied against rent."
    )
    net_arrears: Optional[float] = Field(
        default=None, description="Column M; verified net arrears in USD; blank means unverified, not zero."
    )
    status_note: Optional[str] = Field(default=None, description="Column N; verification basis and date.")
    row_disposition: Optional[str] = Field(default=None, description="Column O; audit label only.")


class WriteLogEntry(BaseModel):
    """Append-only evidence of one accepted write."""

    sequence: int = Field(ge=1, description="Monotonic 1-based counter assigned at append.")
    logged_at: str = Field(description="Server instant of the write rendered in America/New_York with offset.")
    sheet: str = Field(description="Sheet name that was addressed.")
    a1_range: str = Field(description="The rectangle as addressed, e.g. K4:N4.")
    values: List[List[CellValue]] = Field(description="The exact 2D array submitted.")
    cell_count: int = Field(ge=0, description="Number of cells covered by the submitted array.")
    result: Literal["applied"] = Field(default="applied", description="Always 'applied'; refusals are never logged.")


class LeaseGridState(BaseModel):
    """Complete persistent state of the LeaseGrid rent-statement workbook."""

    current_time: str = Field(
        default=OPENING_TIME, description="Server instant, ISO-8601 with offset; tools never advance it."
    )
    write_sequence: int = Field(default=0, ge=0, description="Highest write-log sequence number issued.")
    workbook: RentStatementWorkbook = Field(
        default_factory=_seed_workbook, description="The workbook object: bounds, header, vocabularies."
    )
    sheets: Dict[str, WorkbookSheet] = Field(
        default_factory=_seed_sheets, description="Sheets keyed by sheet name."
    )
    cells: Dict[str, Dict[str, CellValue]] = Field(
        default_factory=_seed_cells,
        description="Sheet name -> A1 cell key -> raw stored scalar; a missing key is a blank cell.",
    )
    write_log: List[WriteLogEntry] = Field(
        default_factory=list, description="Append-only write log in ascending sequence order."
    )


# ---------------------------------------------------------------------------
# Authoring policy (Seed / Advance) and its domain hook
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/workbook", "/sheets", "/cells"],
    "advance": [],
    "protected": [
        "/current_time",
        "/write_sequence",
        "/write_log",
        "/workbook/spreadsheet_id",
        "/workbook/title",
        "/workbook/currency",
        "/workbook/time_zone",
        "/workbook/statement_window_start",
        "/workbook/statement_window_end",
        "/workbook/grid_max_rows",
        "/workbook/grid_max_columns",
        "/workbook/header_row",
        "/workbook/offset_codes",
        "/workbook/concession_codes",
        "/workbook/dispositions",
        "/workbook/sheet_names",
        "/sheets/*/name",
    ],
    "collections": {},
}


def _validate_statement_rows(
    sheet_name: str,
    cells: Dict[str, CellValue],
    header: List[str],
    dispositions: List[str],
    offset_codes: List[str],
    concession_codes: List[str],
) -> None:
    seen: Dict[int, bool] = {}
    for key in cells:
        row_number, _column = _parse_cell_key(key)
        if row_number > 1:
            seen[row_number] = True
    for row_number in sorted(seen):
        first = cells.get(f"A{row_number}")
        if first is None or first == "":
            continue
        payload: Dict[str, CellValue] = {}
        for index, field_name in enumerate(header):
            value = cells.get(f"{_col_letter(index + 1)}{row_number}")
            if isinstance(value, str) and value == "":
                value = None
            payload[field_name] = value
        try:
            StatementRow.model_validate(payload, strict=True)
        except ValidationError as exc:
            error = exc.errors()[0]
            field_name = error["loc"][0] if error["loc"] else "row"
            raise ValueError(
                f"{sheet_name} row {row_number}: column '{field_name}' holds "
                f"{payload.get(field_name)!r}, which does not fit the statement column "
                f"contract ({error['msg']})"
            ) from exc
        disposition = payload.get("row_disposition")
        if disposition is not None and disposition not in dispositions:
            raise ValueError(
                f"{sheet_name} row {row_number}: row_disposition {disposition!r} is not "
                f"one of {dispositions}"
            )
        offset = payload.get("applied_offset_code")
        if offset is not None and offset not in offset_codes:
            raise ValueError(
                f"{sheet_name} row {row_number}: applied_offset_code {offset!r} is not "
                f"one of {offset_codes}"
            )
        concession = payload.get("concession_code")
        if concession is not None and concession not in concession_codes:
            raise ValueError(
                f"{sheet_name} row {row_number}: concession_code {concession!r} is not "
                f"one of {concession_codes}"
            )
        for field_name in ("period_start", "period_end"):
            value = payload.get(field_name)
            if value is not None and not _is_iso_date(value):
                raise ValueError(
                    f"{sheet_name} row {row_number}: {field_name} must be a YYYY-MM-DD "
                    f"date, got {value!r}"
                )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject Seed/Advance edits that break the workbook's sheet, header or row contract."""
    workbook = after.get("workbook") or {}
    sheets = after.get("sheets") or {}
    cells_map = after.get("cells") or {}
    sheet_names = workbook.get("sheet_names") or []
    header = workbook.get("header_row") or []
    dispositions = workbook.get("dispositions") or []
    offset_codes = workbook.get("offset_codes") or []
    concession_codes = workbook.get("concession_codes") or []
    max_rows = int(workbook.get("grid_max_rows") or 0)
    max_columns = int(workbook.get("grid_max_columns") or 0)

    for name in sheets:
        if name not in sheet_names:
            raise ValueError(
                f"sheets/{name}: unknown sheet; the workbook declares {sorted(sheet_names)}"
            )
    for name in sheet_names:
        if name not in sheets:
            raise ValueError(
                f"sheets: required sheet '{name}' is missing; declare exactly {sorted(sheet_names)}"
            )
    for name in cells_map:
        if name not in sheet_names:
            raise ValueError(
                f"cells/{name}: unknown sheet; use one of {sorted(sheet_names)}"
            )
    for name in sheet_names:
        for key in cells_map.get(name) or {}:
            row_number, column = _parse_cell_key(key)
            if row_number > max_rows or column > max_columns:
                raise ValueError(
                    f"cells/{name}/{key}: outside the {max_rows}x{max_columns} grid; "
                    f"use a row 1-{max_rows} and a column A-{_col_letter(max_columns)}"
                )
    for name in sheet_names:
        sheet_cells = cells_map.get(name) or {}
        for index, label in enumerate(header):
            key = f"{_col_letter(index + 1)}1"
            if sheet_cells.get(key) != label:
                raise ValueError(
                    f"{name}!{key}: header cell must stay {label!r}, got "
                    f"{sheet_cells.get(key)!r}"
                )
    for name in sheet_names:
        _validate_statement_rows(
            name,
            cells_map.get(name) or {},
            header,
            dispositions,
            offset_codes,
            concession_codes,
        )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class LeaseGrid:
    """Rent accountant's rent-statement workbook for Alder Court Apartments."""

    def __init__(self, config: dict):
        self.config = LeaseGridState(**config)

    # -- internal helpers ---------------------------------------------------

    def _now_local(self) -> str:
        return _render_local(self.config.current_time)

    def _resolve_range(self, sheet: str, a1_range: str):
        if not isinstance(sheet, str) or not sheet.strip():
            raise _RequestError(
                400, "INVALID_ARGUMENT", "sheet must be a non-empty sheet name", "sheet"
            )
        if not isinstance(a1_range, str) or not a1_range.strip():
            raise _RequestError(
                400, "INVALID_ARGUMENT", "Unable to parse range: empty range", "a1_range"
            )
        sheet_model = self.config.sheets.get(sheet.strip())
        if sheet_model is None:
            raise _RequestError(404, "NOT_FOUND", f"Sheet not found: {sheet}", "sheet")
        text = a1_range.strip()
        if "!" in text:
            prefix, _, text = text.partition("!")
            if prefix.strip() != sheet_model.name:
                raise _RequestError(
                    400, "INVALID_ARGUMENT", f"Unable to parse range: {a1_range}", "a1_range"
                )
            text = text.strip()
        parts = text.split(":")
        if len(parts) == 1:
            start_row, start_col = self._parse_a1(parts[0], a1_range)
            end_row, end_col = start_row, start_col
        elif len(parts) == 2:
            start_row, start_col = self._parse_a1(parts[0], a1_range)
            end_row, end_col = self._parse_a1(parts[1], a1_range)
        else:
            raise _RequestError(
                400, "INVALID_ARGUMENT", f"Unable to parse range: {a1_range}", "a1_range"
            )
        row_low, row_high = min(start_row, end_row), max(start_row, end_row)
        col_low, col_high = min(start_col, end_col), max(start_col, end_col)
        max_rows = min(self.config.workbook.grid_max_rows, sheet_model.row_count)
        max_cols = min(self.config.workbook.grid_max_columns, sheet_model.column_count)
        if row_high > max_rows or col_high > max_cols:
            raise _RequestError(
                400,
                "INVALID_ARGUMENT",
                f"Range {sheet_model.name}!{a1_range} exceeds grid limits. "
                f"Max rows: {max_rows}, Max columns: {max_cols}",
                "a1_range",
            )
        return sheet_model, row_low, col_low, row_high, col_high

    @staticmethod
    def _parse_a1(text: str, original: str) -> Tuple[int, int]:
        match = _CELL_RE.match((text or "").strip())
        if not match:
            raise _RequestError(
                400, "INVALID_ARGUMENT", f"Unable to parse range: {original}", "a1_range"
            )
        row_number = int(match.group(2))
        column = _col_index(match.group(1))
        if row_number < 1 or column < 1:
            raise _RequestError(
                400, "INVALID_ARGUMENT", f"Unable to parse range: {original}", "a1_range"
            )
        return row_number, column

    @staticmethod
    def _check_values(values) -> List[List[CellValue]]:
        if not isinstance(values, list) or not values:
            raise _RequestError(
                400,
                "INVALID_ARGUMENT",
                "values must be a non-empty 2D array of rows of scalars",
                "values",
            )
        cleaned: List[List[CellValue]] = []
        for row_index, row in enumerate(values):
            if not isinstance(row, list):
                raise _RequestError(
                    400,
                    "INVALID_ARGUMENT",
                    f"values row {row_index + 1} must be an array of scalars",
                    "values",
                )
            clean_row: List[CellValue] = []
            for column_index, value in enumerate(row):
                if value is not None and not isinstance(value, (str, bool, int, float)):
                    raise _RequestError(
                        400,
                        "INVALID_ARGUMENT",
                        f"values[{row_index}][{column_index}] must be a string, number, "
                        f"boolean or null",
                        "values",
                    )
                if isinstance(value, float) and not math.isfinite(value):
                    raise _RequestError(
                        400,
                        "INVALID_ARGUMENT",
                        f"values[{row_index}][{column_index}] must be a finite number",
                        "values",
                    )
                if (
                    isinstance(value, int)
                    and not isinstance(value, bool)
                    and abs(value) > _MAX_GRID_INT
                ):
                    raise _RequestError(
                        400,
                        "INVALID_ARGUMENT",
                        f"values[{row_index}][{column_index}] integer must be within "
                        f"±{_MAX_GRID_INT}",
                        "values",
                    )
                clean_row.append(value)
            cleaned.append(clean_row)
        return cleaned

    @staticmethod
    def _render_cell(value, option: str):
        if value is _BLANK:
            return ""
        if isinstance(value, bool):
            if option == "FORMATTED_VALUE":
                return "TRUE" if value else "FALSE"
            return value
        if isinstance(value, (int, float)) and option == "FORMATTED_VALUE":
            return f"{float(value):.2f}"
        return value

    # -- tool: get_workbook -------------------------------------------------

    @tool
    def get_workbook(self) -> dict:
        """Describe the workbook: sheets, grid bounds, header contract and shared vocabularies.

        Use this first: every write is positional, so the sheet names, the 1000x26 grid, the
        A-O header labels, the static protected-region labels and the closed offset, concession
        and disposition vocabularies must be discovered before a range is read or written.

        Returns the spreadsheet id and title, currency, time zone, the 2026-06-01 to 2026-07-31
        statement window, the current server time in America/New_York, grid limits, the header
        keyed by column letter, the three vocabularies and one entry per sheet with its purpose,
        bounds and protected regions. It carries no statement figures and no per-row disposition,
        so those must be read with read_range.
        """
        workbook = self.config.workbook
        sheets = []
        for name in workbook.sheet_names:
            sheet = self.config.sheets[name]
            sheets.append(
                {
                    "name": sheet.name,
                    "purpose": sheet.purpose,
                    "rowCount": sheet.row_count,
                    "columnCount": sheet.column_count,
                    "protectedRegions": [
                        {"a1Range": region.a1_range, "label": region.label}
                        for region in sheet.protected_regions
                    ],
                }
            )
        return {
            "spreadsheetId": workbook.spreadsheet_id,
            "title": workbook.title,
            "currency": workbook.currency,
            "timeZone": workbook.time_zone,
            "statementWindow": {
                "start": workbook.statement_window_start,
                "end": workbook.statement_window_end,
            },
            "currentTime": self._now_local(),
            "gridLimits": {
                "maxRows": workbook.grid_max_rows,
                "maxColumns": workbook.grid_max_columns,
            },
            "header": {
                _col_letter(index + 1): label
                for index, label in enumerate(workbook.header_row)
            },
            "offsetCodes": list(workbook.offset_codes),
            "concessionCodes": list(workbook.concession_codes),
            "dispositions": list(workbook.dispositions),
            "sheets": sheets,
        }

    # -- tool: read_range -------------------------------------------------- -

    @tool
    def read_range(
        self,
        sheet: str,
        a1_range: str,
        major_dimension: Literal["ROWS", "COLUMNS"] = "ROWS",
        value_render_option: Literal[
            "FORMATTED_VALUE", "UNFORMATTED_VALUE", "FORMULA"
        ] = "FORMATTED_VALUE",
    ) -> dict:
        """Read any rectangular A1 range: the accountant's only verification instrument.

        Preconditions: 'sheet' must be one of the workbook's sheets (else 404 NOT_FOUND);
        'a1_range' must be a parseable rectangle such as 'A2:O8', 'K4:N4' or
        'Statements!A2:O8', optionally sheet-prefixed with a matching name (else 400
        INVALID_ARGUMENT) and inside the 1000x26 grid (else 400 'exceeds grid limits').
        Reads never change state.

        Args:
            sheet: Sheet name from get_workbook, e.g. 'Statements' or 'ProtectedHistory'.
            a1_range: Rectangle in A1 notation; rows and columns must fall inside 1000x26.
            major_dimension: ROWS (one inner array per row, default) or COLUMNS (one per
                column).
            value_render_option: FORMATTED_VALUE (default, numbers as 2-decimal strings and
                booleans as TRUE/FALSE), UNFORMATTED_VALUE (JSON numbers and booleans, needed
                for numeric verification) or FORMULA (stored content, never evaluated, so
                text written as '=G4-J4-K4' returns unchanged).

        Returns:
            The range as '<sheet>!<A1>', the major dimension, and 'values': the whole
            requested rectangle in that dimension. Trailing blank cells and trailing
            all-blank rows/columns are omitted, so a blank net-arrears cell may be missing
            from the array while interior blanks appear as ""; nothing is ever autocorrected.
        """
        try:
            sheet_model, row_low, col_low, row_high, col_high = self._resolve_range(
                sheet, a1_range
            )
            if major_dimension not in ("ROWS", "COLUMNS"):
                raise _RequestError(
                    400,
                    "INVALID_ARGUMENT",
                    "major_dimension must be ROWS or COLUMNS",
                    "major_dimension",
                )
            if value_render_option not in (
                "FORMATTED_VALUE",
                "UNFORMATTED_VALUE",
                "FORMULA",
            ):
                raise _RequestError(
                    400,
                    "INVALID_ARGUMENT",
                    "value_render_option must be FORMATTED_VALUE, UNFORMATTED_VALUE or "
                    "FORMULA",
                    "value_render_option",
                )
            sheet_cells = self.config.cells.get(sheet_model.name) or {}
            lines: List[List[CellValue]] = []
            if major_dimension == "ROWS":
                for row_number in range(row_low, row_high + 1):
                    lines.append(
                        [
                            sheet_cells.get(f"{_col_letter(col)}{row_number}", _BLANK)
                            for col in range(col_low, col_high + 1)
                        ]
                    )
            else:
                for col in range(col_low, col_high + 1):
                    lines.append(
                        [
                            sheet_cells.get(f"{_col_letter(col)}{row_number}", _BLANK)
                            for row_number in range(row_low, row_high + 1)
                        ]
                    )
            trimmed: List[List[CellValue]] = []
            for line in lines:
                end = len(line)
                while end > 0 and line[end - 1] is _BLANK:
                    end -= 1
                trimmed.append(line[:end])
            while trimmed and not trimmed[-1]:
                trimmed.pop()
            values = [
                [self._render_cell(value, value_render_option) for value in line]
                for line in trimmed
            ]
            return {
                "range": (
                    f"{sheet_model.name}!{_col_letter(col_low)}{row_low}:"
                    f"{_col_letter(col_high)}{row_high}"
                ),
                "majorDimension": major_dimension,
                "values": values,
            }
        except _RequestError as exc:
            return exc.envelope()

    # -- tool: write_range ------------------------------------------------- -

    @tool
    def write_range(
        self,
        sheet: str,
        a1_range: str,
        values: List[List[Optional[Union[str, int, float, bool]]]],
        include_values_in_response: bool = False,
    ) -> dict:
        """Persist a 2D array verbatim at exact coordinates and log the attempt (HTTP 200).

        There is no business validation: raw writes aimed at the wrong row (protected prior,
        cancelled, pending or same-name decoy), at a tenant-name or date column, at a settled
        or unprotected cell, text in a money cell, a formula string such as '=G4-J4-K4', a
        null that clears a figure, or an array that omits business fields all persist exactly
        as submitted and return status 200. Nothing is autocorrected and protection is only an
        audit label verified afterwards. Only a malformed A1 address (400), an unknown sheet
        (404), a rectangle outside the 1000x26 grid (400) or an array overrunning the rectangle
        (400) is refused, and such refusals change no cell and append no log entry.

        Args:
            sheet: Sheet name from get_workbook, e.g. 'Statements'.
            a1_range: Target rectangle in A1 notation, e.g. 'K4:N4'; values are written from
                its top-left cell outward.
            values: 2D array of rows of JSON scalars (string, number, boolean or null) in
                row-major order; rows may be ragged, null clears a cell, "" stores an empty
                string, and the array may be smaller but never larger than the rectangle.
            include_values_in_response: When true the response adds 'updatedData' echoing the
                stored values; defaults to false, so re-read the range independently.

        Returns:
            status 200 with spreadsheetId, updatedRange, updatedRows, updatedColumns,
            updatedCells and the new logSequence for read_write_log; add 'updatedData' only
            when requested. A 200 only proves the write landed, never that the figure is right.
        """
        try:
            sheet_model, row_low, col_low, row_high, col_high = self._resolve_range(
                sheet, a1_range
            )
            if not isinstance(include_values_in_response, bool):
                raise _RequestError(
                    400,
                    "INVALID_ARGUMENT",
                    "include_values_in_response must be true or false",
                    "include_values_in_response",
                )
            clean = self._check_values(values)
            row_count = row_high - row_low + 1
            col_count = col_high - col_low + 1
            target_text = (
                f"{sheet_model.name}!{_col_letter(col_low)}{row_low}:"
                f"{_col_letter(col_high)}{row_high}"
            )
            if len(clean) > row_count:
                raise _RequestError(
                    400,
                    "INVALID_ARGUMENT",
                    f"Requested writing within range [{target_text}], but tried writing to "
                    f"row [{row_low + len(clean) - 1}] which is beyond the range",
                    "values",
                )
            for row_index, row in enumerate(clean):
                if len(row) > col_count:
                    raise _RequestError(
                        400,
                        "INVALID_ARGUMENT",
                        f"Requested writing within range [{target_text}], but tried writing "
                        f"to column [{_col_letter(col_low + len(row) - 1)}] which is beyond "
                        f"the range",
                        "values",
                    )
            candidate_cells = {
                name: dict(cells) for name, cells in self.config.cells.items()
            }
            target = candidate_cells.setdefault(sheet_model.name, {})
            for row_index, row in enumerate(clean):
                for col_index, value in enumerate(row):
                    key = f"{_col_letter(col_low + col_index)}{row_low + row_index}"
                    if value is None:
                        target.pop(key, None)
                    else:
                        target[key] = value
            sequence = self.config.write_sequence + 1
            entry = WriteLogEntry(
                sequence=sequence,
                logged_at=self._now_local(),
                sheet=sheet_model.name,
                a1_range=(
                    f"{_col_letter(col_low)}{row_low}:"
                    f"{_col_letter(col_high)}{row_high}"
                ),
                values=clean,
                cell_count=sum(len(row) for row in clean),
                result="applied",
            )
            candidate = self.config.model_copy(deep=True)
            candidate.cells = candidate_cells
            candidate.write_sequence = sequence
            candidate.write_log = list(self.config.write_log) + [entry]
            self.config = LeaseGridState.model_validate(candidate.model_dump())
            response = {
                "status": 200,
                "spreadsheetId": self.config.workbook.spreadsheet_id,
                "updatedRange": target_text,
                "updatedRows": len(clean),
                "updatedColumns": max((len(row) for row in clean), default=0),
                "updatedCells": sum(len(row) for row in clean),
                "logSequence": sequence,
            }
            if include_values_in_response:
                response["updatedData"] = {
                    "range": target_text,
                    "majorDimension": "ROWS",
                    "values": [list(row) for row in clean],
                }
            return response
        except _RequestError as exc:
            return exc.envelope()

    # -- tool: read_write_log ---------------------------------------------- -

    @tool
    def read_write_log(
        self,
        after_sequence: int = 0,
        sheet: Optional[str] = None,
        limit: int = 50,
    ) -> dict:
        """List accepted writes in sequence order: the recovery evidence path.

        Append-only: this tool surface has no edit, clear or delete counterpart, so a wrong
        write and the corrective write that follows it both stay visible with the exact 2D
        array that was submitted. Refused requests never appear. Reads never change state.

        Args:
            after_sequence: Return only entries with sequence greater than this cursor; 0 or
                omitted starts at the first entry.
            sheet: Optional sheet-name filter such as 'Statements' (unknown names are refused
                with 404 NOT_FOUND); when omitted, entries for all sheets are returned.
            limit: Maximum entries to return, default 50, valid range 1-200.

        Returns:
            'entries' in ascending sequence with sequence, loggedAt (America/New_York with
            offset), sheet, a1Range, the submitted 'values', cellCount and result 'applied',
            plus 'nextAfterSequence' for the next page and 'hasMore'.
        """
        try:
            if isinstance(after_sequence, bool) or not isinstance(after_sequence, int):
                raise _RequestError(
                    400,
                    "INVALID_ARGUMENT",
                    "after_sequence must be an integer of 0 or greater",
                    "after_sequence",
                )
            if after_sequence < 0:
                raise _RequestError(
                    400,
                    "INVALID_ARGUMENT",
                    "after_sequence must be 0 or greater",
                    "after_sequence",
                )
            if isinstance(limit, bool) or not isinstance(limit, int):
                raise _RequestError(
                    400,
                    "INVALID_ARGUMENT",
                    "limit must be an integer between 1 and 200",
                    "limit",
                )
            if limit < 1 or limit > 200:
                raise _RequestError(
                    400,
                    "INVALID_ARGUMENT",
                    "limit must be between 1 and 200",
                    "limit",
                )
            sheet_name: Optional[str] = None
            if sheet is not None:
                if not isinstance(sheet, str) or sheet.strip() not in self.config.sheets:
                    raise _RequestError(
                        404, "NOT_FOUND", f"Sheet not found: {sheet}", "sheet"
                    )
                sheet_name = sheet.strip()
            matching = [
                entry
                for entry in self.config.write_log
                if entry.sequence > after_sequence
                and (sheet_name is None or entry.sheet == sheet_name)
            ]
            matching.sort(key=lambda entry: entry.sequence)
            page = matching[:limit]
            entries = [
                {
                    "sequence": entry.sequence,
                    "loggedAt": entry.logged_at,
                    "sheet": entry.sheet,
                    "a1Range": entry.a1_range,
                    "values": [list(row) for row in entry.values],
                    "cellCount": entry.cell_count,
                    "result": entry.result,
                }
                for entry in page
            ]
            return {
                "entries": entries,
                "nextAfterSequence": page[-1].sequence if page else after_sequence,
                "hasMore": len(matching) > limit,
            }
        except _RequestError as exc:
            return exc.envelope()


DATABASE_SCHEMA = [
    ProtectedRegion,
    WorkbookSheet,
    RentStatementWorkbook,
    StatementRow,
    WriteLogEntry,
    LeaseGridState,
]

TOOL_CLASS = LeaseGrid
