"""AlumniGrid: Calderbrook University's FY27 Opening Batch Reconciliation workbook.

The annual giving reconciliation coordinator works sheet ``OB-2026-07`` of the single
workbook ``cbk-fy27-recon`` through rectangular A1 range reads and raw positional writes.
The grid stores whatever is written, never re-derives a decision or a total, and appends
one audit record per accepted write block holding the submitted and prior matrices.
"""

from __future__ import annotations

import base64
import json
import math
import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo ships with supported runtimes
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None


WORKBOOK_ID = "cbk-fy27-recon"
WORKBOOK_TITLE = "FY27 Opening Batch Reconciliation"
BATCH_SHEET = "OB-2026-07"
NOTES_SHEET = "Constituent Notes"
ASSIGNMENTS_SHEET = "Gift Officer Assignments"
MAX_BLOCKS = 20
MAX_RANGES = 20
SERIAL_EPOCH = date(1899, 12, 30)

Scalar = Union[str, int, float, bool]
CellValue = Union[str, int, float, bool]
Matrix = List[List[Scalar]]
NumberFormat = Literal["TEXT", "NUMBER", "DATE", "CURRENCY"]


# ---------------------------------------------------------------------------
# Errors and small pure helpers
# ---------------------------------------------------------------------------
class GridError(Exception):
    """A refusal carrying the HTTP-style error envelope of the workbook API."""

    def __init__(self, code: int, message: str, status: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.field = field

    def envelope(self) -> Dict[str, Dict[str, Union[str, int]]]:
        body: Dict[str, Union[str, int]] = {
            "code": self.code,
            "message": self.message,
            "status": self.status,
        }
        if self.field is not None:
            body["field"] = self.field
        return {"error": body}


_A1_CELL = re.compile(r"^\$?([A-Za-z]{1,3})\$?([0-9]{1,7})$")


def _column_number(letters: str) -> int:
    number = 0
    for character in letters.upper():
        number = number * 26 + (ord(character) - 64)
    return number


def _column_letters(number: int) -> str:
    letters = ""
    while number > 0:
        number, remainder = divmod(number - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def _cell_text(row: int, column: int) -> str:
    return f"{_column_letters(column)}{row}"


def _rect_text(title: str, top: int, left: int, bottom: int, right: int) -> str:
    quoted = "'" + title.replace("'", "''") + "'"
    if top == bottom and left == right:
        return f"{quoted}!{_cell_text(top, left)}"
    return f"{quoted}!{_cell_text(top, left)}:{_cell_text(bottom, right)}"


def _is_blank(value: Union[str, int, float, bool]) -> bool:
    return value == ""


def _serial_to_date_text(serial: float) -> str:
    return (SERIAL_EPOCH + timedelta(days=int(serial))).isoformat()


def _encode_token(offset: int) -> str:
    raw = json.dumps({"offset": offset}, separators=(",", ":"))
    return base64.b64encode(raw.encode("utf-8")).decode("ascii")


def _decode_token(token: str) -> int:
    failure = GridError(400, f"Invalid page_token: {token}", "INVALID_ARGUMENT", "page_token")
    if not isinstance(token, str) or not token:
        raise failure
    try:
        payload = json.loads(base64.b64decode(token.encode("ascii"), validate=True).decode("utf-8"))
    except Exception:
        raise failure
    if not isinstance(payload, dict) or "offset" not in payload:
        raise failure
    offset = payload["offset"]
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise failure
    return offset


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------
class Sheet(BaseModel):
    """One rectangular grid inside the reconciliation workbook."""

    sheet_id: int = Field(description="Immutable numeric sheet id.")
    title: str = Field(description="Sheet title used when addressing A1 ranges.")
    index: int = Field(ge=0, description="Zero-based position of the sheet in the workbook.")
    sheet_type: Literal["GRID"] = Field(default="GRID", description="Sheet kind; the workbook holds grid sheets only.")
    row_count: int = Field(ge=1, description="Number of addressable rows in the grid.")
    column_count: int = Field(ge=1, description="Number of addressable columns in the grid.")
    cell_formats: Dict[str, Dict[str, NumberFormat]] = Field(
        default_factory=dict,
        description="Row-number key -> column-number key -> stored number format.",
    )
    cells: Dict[str, Dict[str, CellValue]] = Field(
        default_factory=dict,
        description="Row-number key -> column-number key -> stored scalar value.",
    )


class WriteRecord(BaseModel):
    """One accepted write block: what was submitted and what stood there before."""

    sequence: int = Field(ge=1, description="Ascending sequence number of the accepted write.")
    spreadsheet_id: str = Field(default=WORKBOOK_ID, description="Workbook that received the write.")
    sheet_title: str = Field(description="Sheet the rectangle was written to.")
    updated_range: str = Field(description="Effective rectangle in quoted A1 notation.")
    top_row: int = Field(ge=1, description="First row of the effective rectangle.")
    left_column: int = Field(ge=1, description="First column of the effective rectangle.")
    bottom_row: int = Field(ge=1, description="Last row of the effective rectangle.")
    right_column: int = Field(ge=1, description="Last column of the effective rectangle.")
    submitted_values: List[List[CellValue]] = Field(description="Submitted matrix, verbatim and possibly ragged.")
    prior_values: List[List[Optional[CellValue]]] = Field(
        description="Values of the same rectangle before the write, padded with null for blanks.",
    )
    updated_rows: int = Field(ge=1, description="Rows in the effective rectangle.")
    updated_columns: int = Field(ge=1, description="Columns in the effective rectangle.")
    updated_cells: int = Field(ge=1, description="Cells in the effective rectangle.")
    recorded_at: str = Field(description="Environment clock stamp with the workbook time zone offset.")


# ---------------------------------------------------------------------------
# Opening fixtures (mirror of batch OB-2026-07, row for row, by gift ID)
# ---------------------------------------------------------------------------
_BATCH_HEADERS: List[CellValue] = [
    "Gift ID",
    "Donor ID",
    "Donor",
    "Class Year",
    "Posted",
    "Amount USD",
    "Designation",
    "Status",
    "Donor Flags",
    "Email",
    "Reconciled Gift ID",
    "Reconciled Amount USD",
    "Decision",
    "Contactability",
]

_BATCH_ROWS: List[List[CellValue]] = [
    ["GF-2026-0701-0101", "D-61044", "Desmond R. Whitaker '11", "2011", 46204, 1000.0, "ANNUAL", "POSTED", "DO_NOT_CONTACT", "desmond.whitaker@calderbrook.example.edu"],
    ["GF-2026-0702-0108", "D-31172", "Jordan Pike", "2014", 46205, 250.0, "ANNUAL", "POSTED", "", "jordan.pike@calderbrook.example.edu"],
    ["GF-2026-0704-0110", "D-48573", "Nadia S. Brooks '03", "2003", 46207, 440.0, "LIBRARY", "POSTED", "", "nadia.brooks@calderbrook.example.edu"],
    ["GF-2026-0706-0315", "D-46318", "Jordan Pike", "2016", 46209, 300.0, "ANNUAL", "CANCELLED", "", "jalex.pike@calderbrook.example.edu"],
    ["GF-2026-0707-0117", "D-73820", "Lorraine F. Beckett '89", "1989", 46210, 300.0, "LIBRARY", "POSTED", "ANONYMOUS, DO_NOT_CONTACT", "lorraine.beckett@calderbrook.example.edu"],
    ["GF-2026-0708-0116", "D-82130", "Tobias J. Reyes '17", "2017", 46211, 125.0, "ATHLETICS", "CANCELLED", "", "tobias.reyes@calderbrook.example.edu"],
    ["GF-2026-0709-0114", "D-20851", "Rosalind T. Achebe '98", "1998", 46212, 500.0, "SCHOLARSHIP", "POSTED", "", "rosalind.achebe@calderbrook.example.edu"],
    ["GF-2026-0710-0066", "D-17422", "Marcus E. Vance '09", "2009", 46213, 1000.0, "SCHOLARSHIP", "POSTED", "", "marcus.vance@calderbrook.example.edu"],
    ["GF-2026-0710-0066", "D-17422", "Marcus E. Vance '09", "2009", 46213, 1000.0, "SCHOLARSHIP", "POSTED", "", "marcus.vance@calderbrook.example.edu"],
    ["GF-2026-0712-0119", "D-63390", "Angela M. Cho '20", "2020", 46215, 150.0, "LIBRARY", "PENDING", "", "angela.cho@calderbrook.example.edu"],
    ["GF-2026-0713-0121", "D-31172", "Jordan Pike", "2014", 46216, 860.0, "ATHLETICS", "POSTED", "", "jordan.pike@calderbrook.example.edu"],
    ["GF-2026-0714-0125", "D-55230", "Priya N. Raghunathan '05", "2005", 46217, 2500.0, "SCHOLARSHIP", "POSTED", "ANONYMOUS", "priya.raghunathan@calderbrook.example.edu"],
    ["GF-2026-0715-0127", "D-90211", "Camille O. Marchetti '19", "2019", 46218, 60.0, "ANNUAL", "POSTED", "", "camille.marchetti@calderbrook.example.edu"],
]

_NOTES_HEADERS: List[CellValue] = ["Donor ID", "Constituent", "Note", "Last Updated"]
_NOTES_ROWS: List[List[CellValue]] = [
    ["D-20851", "Achebe, Rosalind T.", "Prefers a mailed receipt; scholarship stewardship call each spring.", "2026-05-14"],
    ["D-31172", "Pike, Jordan A.", "Two separate annual-fund gifts this year; keep the records distinct.", "2026-07-11"],
    ["D-33190", "Hargrove, Simon P.", "All outreach routed through university counsel; do not contact.", "2026-04-28"],
    ["D-25404", "Ferreira, Luis A.", "Alumni board member; athletics liaison for the Western chapter.", "2026-06-19"],
    ["D-46318", "Pike, J. Alex", "Annual-fund gift reversed after a card dispute; no acknowledgement.", "2026-07-07"],
    ["D-28455", "Barros, Elena M.", "Gives anonymously; the name must not appear in donor listings.", "2026-03-30"],
]

_ASSIGNMENT_HEADERS: List[CellValue] = ["Donor ID", "Gift Officer", "Portfolio", "Assigned"]
_ASSIGNMENT_ROWS: List[List[CellValue]] = [
    ["D-19042", "R. Whitcomb", "Leadership Annual Giving", "2026-01-12"],
    ["D-14508", "M. Sadler", "Principal Gifts", "2025-09-30"],
    ["D-28455", "M. Sadler", "Principal Gifts", "2025-09-30"],
    ["D-17463", "T. Brennan", "Planned Giving", "2026-02-03"],
]


def _tabulate(header: List[CellValue], rows: List[List[CellValue]]) -> Dict[str, Dict[str, CellValue]]:
    cells: Dict[str, Dict[str, CellValue]] = {
        "1": {str(index): value for index, value in enumerate(header, start=1)}
    }
    for offset, row in enumerate(rows):
        cells[str(2 + offset)] = {str(index): value for index, value in enumerate(row, start=1)}
    return cells


def _batch_sheet() -> Sheet:
    cells: Dict[str, Dict[str, CellValue]] = {}
    formats: Dict[str, Dict[str, NumberFormat]] = {}
    header = {str(index): value for index, value in enumerate(_BATCH_HEADERS, start=1)}
    header["16"] = "Eligible gifts"
    header["17"] = 0
    cells["1"] = header
    formats["1"] = {"17": "NUMBER"}
    for offset, row in enumerate(_BATCH_ROWS):
        row_number = 2 + offset
        cells[str(row_number)] = {str(index): value for index, value in enumerate(row, start=1)}
        formats[str(row_number)] = {"5": "DATE", "6": "CURRENCY", "12": "CURRENCY"}
    cells["2"]["16"] = "Eligible USD total"
    cells["2"]["17"] = 0
    formats["2"]["17"] = "CURRENCY"
    return Sheet(
        sheet_id=0,
        title=BATCH_SHEET,
        index=0,
        row_count=200,
        column_count=26,
        cell_formats=formats,
        cells=cells,
    )


def _default_sheets() -> Dict[str, Sheet]:
    return {
        BATCH_SHEET: _batch_sheet(),
        NOTES_SHEET: Sheet(
            sheet_id=1,
            title=NOTES_SHEET,
            index=1,
            row_count=300,
            column_count=12,
            cells=_tabulate(_NOTES_HEADERS, _NOTES_ROWS),
        ),
        ASSIGNMENTS_SHEET: Sheet(
            sheet_id=2,
            title=ASSIGNMENTS_SHEET,
            index=2,
            row_count=100,
            column_count=10,
            cells=_tabulate(_ASSIGNMENT_HEADERS, _ASSIGNMENT_ROWS),
        ),
    }


class AlumniGridState(BaseModel):
    """Complete state of the one reconciliation workbook and its write log."""

    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Environment clock, ISO-8601.")
    workbook_id: str = Field(default=WORKBOOK_ID, description="Stable id of the single workbook.")
    title: str = Field(default=WORKBOOK_TITLE, description="Workbook title.")
    locale: str = Field(default="en_US", description="Workbook locale.")
    time_zone: str = Field(default="America/New_York", description="Workbook time zone.")
    sheets: Dict[str, Sheet] = Field(default_factory=_default_sheets, description="Sheet title -> sheet.")
    write_records: Dict[str, WriteRecord] = Field(default_factory=dict, description="Sequence key -> write record.")
    write_seq: int = Field(default=0, ge=0, description="Last write sequence number issued.")


DATABASE_SCHEMA = [Sheet, WriteRecord, AlumniGridState]


AUTHORING_POLICY = {
    "seed": ["/sheets/*/cells", "/sheets/*/cell_formats"],
    "advance": [],
    "protected": [
        "/workbook_id",
        "/title",
        "/locale",
        "/time_zone",
        "/current_time",
        "/write_records",
        "/write_seq",
        "/sheets/*/sheet_id",
        "/sheets/*/title",
        "/sheets/*/index",
        "/sheets/*/sheet_type",
        "/sheets/*/row_count",
        "/sheets/*/column_count",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance: fixed workbook identity, fixed sheet grids, in-bounds cells."""
    normalized = str(mode or "").lower()
    if after.get("workbook_id") != WORKBOOK_ID:
        raise ValueError(
            f"workbook_id must stay {WORKBOOK_ID!r}; got {after.get('workbook_id')!r}."
        )
    if after.get("time_zone") != "America/New_York":
        raise ValueError(
            f"time_zone must stay 'America/New_York'; got {after.get('time_zone')!r}."
        )
    before_sheets = before.get("sheets") or {}
    after_sheets = after.get("sheets") or {}
    if sorted(before_sheets) != sorted(after_sheets):
        raise ValueError(
            f"Sheets are fixed: expected titles {sorted(before_sheets)}; got {sorted(after_sheets)}."
        )
    for title in sorted(before_sheets):
        old = before_sheets[title] or {}
        new = after_sheets[title] or {}
        for field_name in ("sheet_id", "index", "row_count", "column_count", "sheet_type"):
            if old.get(field_name) != new.get(field_name):
                raise ValueError(
                    f"Sheet '{title}' field {field_name!r} is immutable: it must stay "
                    f"{old.get(field_name)!r}, not {new.get(field_name)!r}."
                )
        row_count = new.get("row_count") or 0
        column_count = new.get("column_count") or 0
        for row_key, row in (new.get("cells") or {}).items():
            if not str(row_key).isdigit() or not (1 <= int(row_key) <= row_count):
                raise ValueError(
                    f"Sheet '{title}' cell row {row_key!r} is outside the grid; "
                    f"store cells only in rows 1-{row_count}."
                )
            for column_key, value in (row or {}).items():
                if not str(column_key).isdigit() or not (1 <= int(column_key) <= column_count):
                    raise ValueError(
                        f"Sheet '{title}' column {column_key!r} is outside the grid; "
                        f"store cells only in columns 1-{column_count}."
                    )
                if value is None:
                    raise ValueError(
                        f"Sheet '{title}' cell (row {row_key}, column {column_key}) is null; "
                        "store a string, number or boolean (an empty string is a stored blank)."
                    )
    if (before.get("write_records") or {}) != (after.get("write_records") or {}):
        raise ValueError("write_records are tool-owned history; Seed and Advance must leave them unchanged.")
    if before.get("write_seq") != after.get("write_seq"):
        raise ValueError(
            f"write_seq is tool-owned; it must stay {before.get('write_seq')!r}, "
            f"not {after.get('write_seq')!r}."
        )
    if normalized not in ("seed", "advance"):
        return


class AlumniGrid:
    """Calderbrook University's FY27 Opening Batch Reconciliation workbook."""

    def __init__(self, config: dict):
        self.config = AlumniGridState(**config)

    # -- sheet lookup ----------------------------------------------------
    def _ordered_sheets(self) -> List[Sheet]:
        return sorted(self.config.sheets.values(), key=lambda sheet: sheet.index)

    def _ordered_titles(self) -> List[str]:
        return [sheet.title for sheet in self._ordered_sheets()]

    def _first_sheet(self) -> Sheet:
        return self._ordered_sheets()[0]

    def _check_workbook(self, spreadsheet_id: Optional[str]) -> None:
        if spreadsheet_id is None:
            return
        if not isinstance(spreadsheet_id, str) or spreadsheet_id != WORKBOOK_ID:
            raise GridError(404, "Requested entity was not found.", "NOT_FOUND", "spreadsheet_id")

    # -- A1 parsing ------------------------------------------------------
    def _parse_range(self, text: Optional[str], field_label: str) -> Tuple[Sheet, int, int, int, int, str]:
        if not isinstance(text, str) or not text.strip():
            raise GridError(400, f"Unable to parse range: {text}", "INVALID_ARGUMENT", field_label)
        raw = text.strip()
        sheet: Optional[Sheet]
        if "!" in raw:
            title_part, a1_part = raw.rsplit("!", 1)
            title = title_part.strip()
            if len(title) >= 2 and title.startswith("'") and title.endswith("'"):
                title = title[1:-1].replace("''", "'")
            sheet = self.config.sheets.get(title)
            if sheet is None:
                raise GridError(400, f"Unable to parse range: {text}", "INVALID_ARGUMENT", field_label)
        else:
            a1_part = raw
            sheet = self._first_sheet()
        corners = a1_part.strip().split(":")
        if len(corners) > 2 or not corners[0].strip():
            raise GridError(400, f"Unable to parse range: {text}", "INVALID_ARGUMENT", field_label)
        first = _A1_CELL.match(corners[0].strip())
        if first is None:
            raise GridError(400, f"Unable to parse range: {text}", "INVALID_ARGUMENT", field_label)
        row_one = int(first.group(2))
        column_one = _column_number(first.group(1))
        if len(corners) == 2:
            second = _A1_CELL.match(corners[1].strip())
            if second is None:
                raise GridError(400, f"Unable to parse range: {text}", "INVALID_ARGUMENT", field_label)
            row_two = int(second.group(2))
            column_two = _column_number(second.group(1))
        else:
            row_two = row_one
            column_two = column_one
        if min(row_one, row_two) < 1 or min(column_one, column_two) < 1:
            raise GridError(400, f"Unable to parse range: {text}", "INVALID_ARGUMENT", field_label)
        top, bottom = min(row_one, row_two), max(row_one, row_two)
        left, right = min(column_one, column_two), max(column_one, column_two)
        return (sheet, top, left, bottom, right, _rect_text(sheet.title, top, left, bottom, right))

    def _check_bounds(
        self,
        sheet: Sheet,
        top: int,
        left: int,
        bottom: int,
        right: int,
        field_label: str,
    ) -> None:
        if bottom > sheet.row_count or right > sheet.column_count:
            raise GridError(
                400,
                f"Range {_rect_text(sheet.title, top, left, bottom, right)} exceeds grid limits. "
                f"Max rows: {sheet.row_count}, Max columns: {sheet.column_count}",
                "INVALID_ARGUMENT",
                field_label,
            )

    # -- rendering -------------------------------------------------------
    def _render_value(self, value: Optional[CellValue], cell_format: str, option: str) -> Scalar:
        if value is None:
            return ""
        if option == "UNFORMATTED_VALUE":
            return value
        if isinstance(value, bool):
            return "TRUE" if value else "FALSE"
        if isinstance(value, (int, float)):
            if cell_format == "DATE":
                return _serial_to_date_text(value)
            if cell_format == "CURRENCY":
                return f"${value:,.2f}"
            return str(value)
        return value

    def _rect_values(
        self,
        sheet: Sheet,
        top: int,
        left: int,
        bottom: int,
        right: int,
        option: str,
        trim: bool,
    ) -> List[List[Scalar]]:
        rows: List[List[Scalar]] = []
        for row_number in range(top, bottom + 1):
            row_cells = sheet.cells.get(str(row_number)) or {}
            row_formats = sheet.cell_formats.get(str(row_number)) or {}
            rendered: List[Scalar] = []
            for column_number in range(left, right + 1):
                rendered.append(
                    self._render_value(
                        row_cells.get(str(column_number)),
                        row_formats.get(str(column_number), "TEXT"),
                        option,
                    )
                )
            rows.append(rendered)
        if not trim:
            return rows
        height = len(rows)
        width = len(rows[0]) if rows else 0
        while height > 0 and all(_is_blank(value) for value in rows[height - 1]):
            height -= 1
        while width > 0 and all(rows[index][width - 1] == "" for index in range(height)):
            width -= 1
        if height == 0 or width == 0:
            return []
        return [rows[index][:width] for index in range(height)]

    # -- write preparation ----------------------------------------------
    def _clean_matrix(self, values: Optional[Matrix], field_label: str) -> Matrix:
        if not isinstance(values, list) or not values:
            raise GridError(
                400,
                "The submitted values must be a non-empty array of rows.",
                "INVALID_ARGUMENT",
                field_label,
            )
        cleaned: Matrix = []
        for row_index, row in enumerate(values):
            if not isinstance(row, list) or not row:
                raise GridError(
                    400,
                    f"The submitted values row {row_index} must be a non-empty array of cell values.",
                    "INVALID_ARGUMENT",
                    field_label,
                )
            cleaned_row: List[Scalar] = []
            for column_index, cell in enumerate(row):
                if cell is None:
                    raise GridError(
                        400,
                        f"The submitted value at values[{row_index}][{column_index}] is null; "
                        "null cells are not stored, write an empty string to blank a cell.",
                        "INVALID_ARGUMENT",
                        field_label,
                    )
                if isinstance(cell, bool):
                    cleaned_row.append(cell)
                elif isinstance(cell, (int, float)):
                    if not math.isfinite(float(cell)):
                        raise GridError(
                            400,
                            f"The submitted value at values[{row_index}][{column_index}] is not a finite number.",
                            "INVALID_ARGUMENT",
                            field_label,
                        )
                    cleaned_row.append(cell)
                elif isinstance(cell, str):
                    cleaned_row.append(cell)
                else:
                    raise GridError(
                        400,
                        f"The submitted value at values[{row_index}][{column_index}] is not a scalar; "
                        "only strings, numbers and booleans are stored.",
                        "INVALID_ARGUMENT",
                        field_label,
                    )
            cleaned.append(cleaned_row)
        return cleaned

    def _prepare_blocks(self, data, field_label: str) -> List[Tuple[str, int, int, Matrix]]:
        if not isinstance(data, list) or not data:
            raise GridError(
                400,
                "At least one range block with 'range' and 'values' is required.",
                "INVALID_ARGUMENT",
                field_label,
            )
        if len(data) > MAX_BLOCKS:
            raise GridError(
                400,
                f"Too many range blocks: {len(data)}; at most {MAX_BLOCKS} blocks may be written per call.",
                "INVALID_ARGUMENT",
                field_label,
            )
        prepared: List[Tuple[str, int, int, Matrix]] = []
        for index, block in enumerate(data):
            if not isinstance(block, dict):
                raise GridError(
                    400,
                    f"Block {index} must be an object with 'range' and 'values'.",
                    "INVALID_ARGUMENT",
                    field_label,
                )
            sheet, top, left, bottom, right, _canonical = self._parse_range(block.get("range"), field_label)
            matrix = self._clean_matrix(block.get("values"), field_label)
            self._check_bounds(sheet, top, left, bottom, right, field_label)
            height = len(matrix)
            width = max(len(row) for row in matrix)
            if top + height - 1 > sheet.row_count or left + width - 1 > sheet.column_count:
                raise GridError(
                    400,
                    f"Range {_rect_text(sheet.title, top, left, top + height - 1, left + width - 1)} "
                    f"exceeds grid limits. Max rows: {sheet.row_count}, Max columns: {sheet.column_count}",
                    "INVALID_ARGUMENT",
                    field_label,
                )
            prepared.append((sheet.title, top, left, matrix))
        return prepared

    # -- clock -----------------------------------------------------------
    def _local_stamp(self, current_time: str) -> str:
        try:
            moment = datetime.fromisoformat(str(current_time))
        except ValueError:
            moment = datetime(2026, 7, 20, 14, 0, 0, tzinfo=timezone.utc)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        zone = None
        if ZoneInfo is not None:
            try:
                zone = ZoneInfo(self.config.time_zone)
            except Exception:
                zone = None
        if zone is None:
            hours = -4 if self.config.time_zone == "America/New_York" else 0
            zone = timezone(timedelta(hours=hours))
        return moment.astimezone(zone).isoformat()

    # -- write execution -------------------------------------------------
    def _write_block(self, state, sheet_title: str, top: int, left: int, matrix: Matrix):
        height = len(matrix)
        width = max(len(row) for row in matrix)
        cells = state["sheets"][sheet_title]["cells"]
        prior: List[List[Optional[Scalar]]] = []
        for row_index in range(height):
            row_cells = cells.get(str(top + row_index)) or {}
            prior.append([row_cells.get(str(left + column)) for column in range(width)])
        for row_index, row in enumerate(matrix):
            row_key = str(top + row_index)
            target = cells.get(row_key)
            if target is None:
                target = {}
                cells[row_key] = target
            for column_index, value in enumerate(row):
                target[str(left + column_index)] = value
        sequence = int(state.get("write_seq") or 0) + 1
        state["write_seq"] = sequence
        record = {
            "sequence": sequence,
            "spreadsheet_id": state["workbook_id"],
            "sheet_title": sheet_title,
            "updated_range": _rect_text(sheet_title, top, left, top + height - 1, left + width - 1),
            "top_row": top,
            "left_column": left,
            "bottom_row": top + height - 1,
            "right_column": left + width - 1,
            "submitted_values": [list(row) for row in matrix],
            "prior_values": prior,
            "updated_rows": height,
            "updated_columns": width,
            "updated_cells": height * width,
            "recorded_at": self._local_stamp(state.get("current_time") or self.config.current_time),
        }
        state["write_records"][str(sequence)] = record
        return record

    def _run_blocks(self, data, field_label: str):
        prepared = self._prepare_blocks(data, field_label)
        state = self.config.model_dump()
        records = []
        for sheet_title, top, left, matrix in prepared:
            records.append(self._write_block(state, sheet_title, top, left, matrix))
        self.config = AlumniGridState(**state)
        return records

    def _update_responses(self, records) -> List[Dict[str, Union[str, int, Dict[str, Union[str, List[List[Scalar]]]]]]]:
        responses: List[Dict[str, Union[str, int, Dict[str, Union[str, List[List[Scalar]]]]]]] = []
        for record in records:
            sheet = self.config.sheets[record["sheet_title"]]
            stored = self._rect_values(
                sheet,
                record["top_row"],
                record["left_column"],
                record["bottom_row"],
                record["right_column"],
                "UNFORMATTED_VALUE",
                trim=False,
            )
            responses.append(
                {
                    "spreadsheetId": self.config.workbook_id,
                    "updatedRange": record["updated_range"],
                    "updatedRows": record["updated_rows"],
                    "updatedColumns": record["updated_columns"],
                    "updatedCells": record["updated_cells"],
                    "updatedData": {
                        "range": record["updated_range"],
                        "majorDimension": "ROWS",
                        "values": stored,
                    },
                }
            )
        return responses

    def _record_dict(self, record: WriteRecord):
        return {
            "sequence": record.sequence,
            "spreadsheetId": record.spreadsheet_id,
            "sheetTitle": record.sheet_title,
            "updatedRange": record.updated_range,
            "submittedValues": [list(row) for row in record.submitted_values],
            "priorValues": [list(row) for row in record.prior_values],
            "updatedRows": record.updated_rows,
            "updatedColumns": record.updated_columns,
            "updatedCells": record.updated_cells,
            "recordedAt": record.recorded_at,
        }

    # -- public tools ----------------------------------------------------
    @tool
    def get_workbook(self, spreadsheet_id: Optional[str] = None):
        """Retrieve workbook properties and every sheet's id, title, index and grid limits.

        Args:
            spreadsheet_id: Workbook id; the environment serves exactly one workbook,
                `cbk-fy27-recon`, which is also the default. Any other id refuses with 404 and
                changes nothing. This is a pure read: no write record is appended.

        Returns:
            {spreadsheetId, properties{title, locale, timeZone}, sheets[].properties{sheetId, title,
            index, sheetType, gridProperties{rowCount, columnCount}}}; those grid limits bound
            read_ranges and the write tools, and the titles are the sheets to prove untouched.
        """
        try:
            self._check_workbook(spreadsheet_id)
        except GridError as exc:
            return exc.envelope()
        sheets = []
        for sheet in self._ordered_sheets():
            sheets.append(
                {
                    "properties": {
                        "sheetId": sheet.sheet_id,
                        "title": sheet.title,
                        "index": sheet.index,
                        "sheetType": sheet.sheet_type,
                        "gridProperties": {
                            "rowCount": sheet.row_count,
                            "columnCount": sheet.column_count,
                        },
                    }
                }
            )
        return {
            "spreadsheetId": self.config.workbook_id,
            "properties": {
                "title": self.config.title,
                "locale": self.config.locale,
                "timeZone": self.config.time_zone,
            },
            "sheets": sheets,
        }

    @tool
    def read_ranges(
        self,
        ranges: List[str],
        spreadsheet_id: Optional[str] = None,
        value_render_option: Literal["UNFORMATTED_VALUE", "FORMATTED_VALUE"] = "UNFORMATTED_VALUE",
    ):
        """Read one or more rectangular A1 ranges and echo the range actually read.

        Nothing is written and no write record is appended.

        Args:
            ranges: 1-20 A1 ranges such as `'OB-2026-07'!A2:N19` or `'OB-2026-07'!K2:N19`; a
                range without a sheet title reads the first sheet (`OB-2026-07`). Each range is a
                single cell or a rectangle wholly inside the sheet's grid limits.
            spreadsheet_id: Workbook id; defaults to `cbk-fy27-recon`.
            value_render_option: UNFORMATTED_VALUE (default) returns numbers as numbers and
                date-formatted cells as 1899-12-30 serials (2026-07-09 reads as 46212) so amounts
                compare with AlumniGifts; FORMATTED_VALUE returns display strings such as
                `2026-07-09` and `$500.00`.

        Returns:
            {spreadsheetId, valueRanges[{range, majorDimension, values?}]} in request order. Trailing
            blank rows and columns are omitted so a matrix may be short, interior blanks read as "",
            and an all-blank rectangle carries no values. Refusals are HTTP-400 error bodies.
        """
        try:
            self._check_workbook(spreadsheet_id)
            option = value_render_option
            if option not in ("UNFORMATTED_VALUE", "FORMATTED_VALUE"):
                raise GridError(
                    400,
                    f"Invalid value_render_option: {option}; use UNFORMATTED_VALUE or FORMATTED_VALUE.",
                    "INVALID_ARGUMENT",
                    "value_render_option",
                )
            if not isinstance(ranges, list) or not ranges:
                raise GridError(
                    400,
                    "At least one A1 range is required.",
                    "INVALID_ARGUMENT",
                    "ranges",
                )
            if len(ranges) > MAX_RANGES:
                raise GridError(
                    400,
                    f"Too many ranges: {len(ranges)}; at most {MAX_RANGES} ranges may be read per call.",
                    "INVALID_ARGUMENT",
                    "ranges",
                )
            blocks = []
            for text in ranges:
                sheet, top, left, bottom, right, canonical = self._parse_range(text, "ranges")
                self._check_bounds(sheet, top, left, bottom, right, "ranges")
                block: Dict[str, Union[str, List[List[Scalar]]]] = {
                    "range": canonical,
                    "majorDimension": "ROWS",
                }
                values = self._rect_values(sheet, top, left, bottom, right, option, True)
                if values:
                    block["values"] = values
                blocks.append(block)
        except GridError as exc:
            return exc.envelope()
        return {"spreadsheetId": self.config.workbook_id, "valueRanges": blocks}

    @tool
    def write_range(
        self,
        range: str,
        values: Matrix,
        spreadsheet_id: Optional[str] = None,
    ):
        """Write one rectangular matrix of values into a sheet exactly as submitted (RAW).

        The write is positional and checked only for syntax: a decision sent to the wrong existing
        row, to a mirrored contact cell, to `Constituent Notes` or to another sheet is stored
        verbatim with HTTP-style 200 and an appended write record, never corrected. Rows are written
        left-aligned from the range's top-left cell, so a short row leaves the rest of its span
        unchanged and an empty string is a stored value, not a deletion. Only an unparseable or
        unknown-sheet range, a rectangle past the grid limits, an empty body, an empty row or a
        null/non-scalar cell refuses, leaving cells and log unchanged.

        Args:
            range: A1 target such as `'OB-2026-07'!K2:N2` or `'OB-2026-07'!Q1:Q2`; a range without a
                sheet title writes the first sheet (`OB-2026-07`).
            values: Matrix of rows of strings, numbers or booleans, stored verbatim; a leading `=`
                is kept as text and numbers are not retyped.
            spreadsheet_id: Workbook id; defaults to `cbk-fy27-recon`.

        Returns:
            {spreadsheetId, updatedRange, updatedRows, updatedColumns, updatedCells, updatedData{range,
            majorDimension, values}} for the effective rectangle, plus a new write record readable
            with list_write_records.
        """
        try:
            self._check_workbook(spreadsheet_id)
            records = self._run_blocks([{"range": range, "values": values}], "range")
            responses = self._update_responses(records)
        except GridError as exc:
            return exc.envelope()
        return responses[0]

    @tool
    def write_ranges(
        self,
        data: List[Dict[str, Union[str, Matrix]]],
        spreadsheet_id: Optional[str] = None,
    ):
        """Apply up to 20 rectangular raw writes, validating every block before any is applied.

        Each block behaves exactly like write_range: positional, verbatim, with no identity,
        protection or business check, so re-deciding a row or writing the batch total cells in one
        call is possible. If any block is unparseable, out of bounds, empty, or carries a null or
        non-scalar cell, nothing is written and no write record is appended. On success one record
        per block is appended in request order with consecutive sequence numbers.

        Args:
            data: 1-20 blocks, each {"range": A1 string, "values": matrix of rows of strings,
                numbers or booleans}. Blocks are applied in the given order and may target different
                sheets, including sheets that are unrelated to the batch.
            spreadsheet_id: Workbook id; defaults to `cbk-fy27-recon`.

        Returns:
            {spreadsheetId, totalUpdatedRows, totalUpdatedColumns, totalUpdatedCells,
            totalUpdatedSheets, responses[{updatedRange, updatedRows, updatedColumns, updatedCells,
            updatedData}]} with responses in request order.
        """
        try:
            self._check_workbook(spreadsheet_id)
            records = self._run_blocks(data, "data")
            responses = self._update_responses(records)
            rows_touched = set()
            columns_touched = set()
            sheets_touched = set()
            total_cells = 0
            for record in records:
                sheets_touched.add(record["sheet_title"])
                total_cells += record["updated_cells"]
                for row_number in range(record["top_row"], record["bottom_row"] + 1):
                    rows_touched.add((record["sheet_title"], row_number))
                for column_number in range(record["left_column"], record["right_column"] + 1):
                    columns_touched.add((record["sheet_title"], column_number))
        except GridError as exc:
            return exc.envelope()
        return {
            "spreadsheetId": self.config.workbook_id,
            "totalUpdatedRows": len(rows_touched),
            "totalUpdatedColumns": len(columns_touched),
            "totalUpdatedCells": total_cells,
            "totalUpdatedSheets": len(sheets_touched),
            "responses": responses,
        }

    @tool
    def list_write_records(
        self,
        spreadsheet_id: Optional[str] = None,
        sheet_title: Optional[str] = None,
        range: Optional[str] = None,
        page_size: int = 50,
        page_token: Optional[str] = None,
    ):
        """Read the append-only write log with each record's submitted and prior values.

        Use it to prove what was submitted and what stood in the same rectangle before, including
        the earlier record of a row that a later write overwrote. An empty log or a filter that
        matches nothing returns an empty writeRecords array; nothing is ever mutated.

        Args:
            spreadsheet_id: Workbook id; defaults to `cbk-fy27-recon`.
            sheet_title: Exact sheet title to filter on, e.g. `OB-2026-07` or `Constituent Notes`.
            range: A1 rectangle such as `'OB-2026-07'!K9:N9`; only records whose updated rectangle
                overlaps it are returned, and its sheet title also filters. An unparseable range, an
                unknown sheet title or a range outside the grid refuses with HTTP 400.
            page_size: Records per page, 1-200; defaults to 50.
            page_token: Opaque token from a previous nextPageToken.

        Returns:
            {spreadsheetId, writeRecords[{sequence, sheetTitle, updatedRange, submittedValues,
            priorValues, updatedRows, updatedColumns, updatedCells, recordedAt}], nextPageToken?} in
            ascending sequence order, priorValues padded with null for blanks.
        """
        try:
            self._check_workbook(spreadsheet_id)
            size = page_size
            if isinstance(size, bool) or not isinstance(size, int) or size < 1 or size > 200:
                raise GridError(
                    400,
                    f"Invalid page_size: {size!r}; it must be an integer between 1 and 200.",
                    "INVALID_ARGUMENT",
                    "page_size",
                )
            sheet_filter: Optional[str] = None
            if sheet_title is not None:
                if not isinstance(sheet_title, str) or sheet_title not in self.config.sheets:
                    raise GridError(
                        400,
                        f"Unknown sheet title: {sheet_title}; known titles: "
                        f"{', '.join(self._ordered_titles())}.",
                        "INVALID_ARGUMENT",
                        "sheet_title",
                    )
                sheet_filter = sheet_title
            rect_filter: Optional[Tuple[int, int, int, int]] = None
            range_sheet: Optional[str] = None
            if range is not None:
                sheet, top, left, bottom, right, _canonical = self._parse_range(range, "range")
                self._check_bounds(sheet, top, left, bottom, right, "range")
                range_sheet = sheet.title
                rect_filter = (top, left, bottom, right)
            offset = 0
            if page_token is not None:
                offset = _decode_token(page_token)
            ordered = sorted(
                self.config.write_records.values(), key=lambda record: record.sequence
            )
            selected: List[WriteRecord] = []
            if sheet_filter is not None and range_sheet is not None and sheet_filter != range_sheet:
                selected = []
            else:
                for record in ordered:
                    if sheet_filter is not None and record.sheet_title != sheet_filter:
                        continue
                    if range_sheet is not None and record.sheet_title != range_sheet:
                        continue
                    if rect_filter is not None:
                        top, left, bottom, right = rect_filter
                        if (
                            record.bottom_row < top
                            or record.top_row > bottom
                            or record.right_column < left
                            or record.left_column > right
                        ):
                            continue
                    selected.append(record)
        except GridError as exc:
            return exc.envelope()
        page = selected[offset : offset + size]
        payload = {
            "spreadsheetId": self.config.workbook_id,
            "writeRecords": [self._record_dict(record) for record in page],
        }
        if offset + size < len(selected):
            payload["nextPageToken"] = _encode_token(offset + size)
        return payload


TOOL_CLASS = AlumniGrid

