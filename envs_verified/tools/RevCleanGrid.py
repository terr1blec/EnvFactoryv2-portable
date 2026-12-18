"""RevCleanGrid — duplicate-review worksheet for Harborline Software revenue operations.

A Sheets-style values-only two-dimensional grid: arbitrary A1 rectangular reads and
writes, exact-cell persistence and an append-only write log. The worksheet validates
request structure only, never business meaning.
"""

import math
import re
from datetime import datetime, timezone
from typing import Dict, List, Literal, NamedTuple, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

Scalar = Union[str, int, float, bool]
MaybeScalar = Optional[Scalar]

SPREADSHEET_ID = "1RevCleanGridJuly2026"
SPREADSHEET_TITLE = "Duplicate Review — July 2026 Renewals"
SHEET_TITLE = "Review"
ROW_COUNT = 60
COLUMN_COUNT = 12
FROZEN_ROW_COUNT = 1
ACTOR = "Priya Raman"
OPENING_TIME = "2026-07-20T14:00:00+00:00"


# ---------------------------------------------------------------------------
# Pydantic v2 state models
# ---------------------------------------------------------------------------


class Spreadsheet(BaseModel):
    """The single seeded duplicate-review workbook addressed by every range tool."""

    spreadsheet_id: str = Field(
        description="Local workbook identifier; not a RevenueRevOps business reference."
    )
    title: str = Field(description="Workbook display title.")
    locale: str = Field(default="en_US", description="Fixed workbook locale.")
    time_zone: str = Field(
        default="America/Chicago",
        description="Declared workbook zone; no cell value is derived from the clock.",
    )


class Sheet(BaseModel):
    """A GRID tab inside a workbook: title plus addressable bounds."""

    title: str = Field(description="Legal A1 tab name used as the range prefix.")
    sheet_id: int = Field(default=0, ge=0, description="Internal tab identifier.")
    index: int = Field(default=0, ge=0, description="Tab position in the workbook.")
    sheet_type: Literal["GRID"] = Field(
        default="GRID", description="Values-only worksheet type."
    )
    row_count: int = Field(default=ROW_COUNT, ge=1, description="Last addressable row.")
    column_count: int = Field(
        default=COLUMN_COUNT, ge=1, description="Last addressable column."
    )
    frozen_row_count: int = Field(
        default=FROZEN_ROW_COUNT,
        ge=0,
        description="Header rows frozen for display only; still writable.",
    )
    spreadsheet_id: str = Field(
        default=SPREADSHEET_ID, description="Workbook that owns this tab."
    )


class Cell(BaseModel):
    """One persisted non-empty worksheet cell, addressed by tab, row and column."""

    sheet: str = Field(default=SHEET_TITLE, description="Tab title that holds the cell.")
    row: int = Field(ge=1, description="1-based worksheet row.")
    column: int = Field(ge=1, description="1-based worksheet column (A=1).")
    value: Scalar = Field(
        description="Stored scalar exactly as written: string, number or boolean."
    )


class WriteLogEntry(BaseModel):
    """Append-only evidence that one write or clear request was accepted."""

    write_id: str = Field(description="\"WR-0001\", \"WR-0002\", ... in append order.")
    sequence: int = Field(ge=1, description="1-based append order.")
    spreadsheet_id: str = Field(
        default=SPREADSHEET_ID, description="Workbook the request addressed."
    )
    range: str = Field(description="Canonical A1 range actually written or cleared.")
    major_dimension: Literal["ROWS", "COLUMNS"] = Field(
        default="ROWS", description="Orientation of the recorded values."
    )
    value_input_option: Literal["RAW", "USER_ENTERED"] = Field(
        default="RAW", description="Input mode supplied with the request."
    )
    values: Optional[List[List[Scalar]]] = Field(
        default=None,
        description="Exact 2-D values persisted in the supplied orientation; null for a clear.",
    )
    updated_cells: int = Field(
        default=0, ge=0, description="Area of the canonical range; transport metadata only."
    )
    cleared: bool = Field(
        default=False, description="True for a clear request, false for a write request."
    )
    actor: str = Field(default=ACTOR, description="Signed-in data steward.")
    written_at: str = Field(
        default="2026-07-20T14:00:00Z",
        description="ISO-8601 UTC instant copied from the environment clock on acceptance.",
    )


_HEADER: List[str] = [
    "Row ID",
    "Review Status",
    "Account ID",
    "Contact ID",
    "Legacy Account ID",
    "Match Email",
    "Match Basis",
    "Verified By",
    "Verification Note",
    "Verification Date",
]

_REVIEW_ROWS: List[List[str]] = [
    [
        "CR-01",
        "Eligible",
        "ACC-10482",
        "CON-7781",
        "ACC-09117",
        "dana.whitfield@cobaltridgelogistics.com",
        "exact email match; legacy duplicate account",
    ],
    [
        "CR-02",
        "Pending",
        "ACC-10482",
        "CON-7784",
        "ACC-09117",
        "elliot.park@cobaltridgelogistics.com",
        "same-account contact; consent outstanding",
    ],
    [
        "CR-03",
        "Cancelled",
        "ACC-10483",
        "CON-7790",
        "ACC-09882",
        "r.iyer@cobaltridgeconsulting.com",
        "duplicate cancelled by steward",
    ],
    [
        "CR-04",
        "Decoy",
        "ACC-10489",
        "CON-7782",
        "ACC-09118",
        "d.whitfield@cobaltridgegroup.com",
        "same person name; different company domain",
    ],
    [
        "CR-05",
        "Eligible",
        "ACC-10355",
        "CON-7610",
        "ACC-08820",
        "m.okafor@northbendfreight.com",
        "exact email match",
    ],
    [
        "CR-06",
        "Verified",
        "ACC-10510",
        "CON-7803",
        "ACC-09010",
        "t.nakamura@lakeshoreresupply.com",
        "verified earlier",
        "J. Alvarez",
        "CRM identity checked",
        "2026-07-14",
    ],
    [
        "CR-07",
        "Pending",
        "ACC-10288",
        "CON-7551",
        "ACC-09302",
        "b.silva@prairieworks.io",
        "domain match only",
    ],
    [
        "CR-08",
        "Cancelled",
        "ACC-10608",
        "CON-7820",
        "ACC-09140",
        "k.duarte@harborpointmed.com",
        "merged elsewhere",
    ],
]


def _cell_key(sheet_title: str, row: int, column: int) -> str:
    return f"{sheet_title}!R{row}C{column}"


def _default_spreadsheets() -> Dict[str, Spreadsheet]:
    return {
        SPREADSHEET_ID: Spreadsheet(
            spreadsheet_id=SPREADSHEET_ID,
            title=SPREADSHEET_TITLE,
            locale="en_US",
            time_zone="America/Chicago",
        )
    }


def _default_sheets() -> Dict[str, Sheet]:
    return {
        SHEET_TITLE: Sheet(
            title=SHEET_TITLE,
            sheet_id=0,
            index=0,
            sheet_type="GRID",
            row_count=ROW_COUNT,
            column_count=COLUMN_COUNT,
            frozen_row_count=FROZEN_ROW_COUNT,
            spreadsheet_id=SPREADSHEET_ID,
        )
    }


def _default_cells() -> Dict[str, Cell]:
    cells: Dict[str, Cell] = {}

    def put(row: int, column: int, value: Scalar) -> None:
        cells[_cell_key(SHEET_TITLE, row, column)] = Cell(
            sheet=SHEET_TITLE, row=row, column=column, value=value
        )

    for column, heading in enumerate(_HEADER, start=1):
        put(1, column, heading)
    for offset, row_values in enumerate(_REVIEW_ROWS):
        row_number = offset + 2
        for column, value in enumerate(row_values, start=1):
            put(row_number, column, value)
    return cells


class RevCleanGridState(BaseModel):
    """Complete RevCleanGrid state: one workbook, one tab, its cells and the write log."""

    current_time: str = Field(
        default=OPENING_TIME,
        description="Environment clock as ISO-8601; tools read it and never advance it.",
    )
    spreadsheets: Dict[str, Spreadsheet] = Field(
        default_factory=_default_spreadsheets,
        description="Seeded workbooks keyed by spreadsheet_id.",
    )
    sheets: Dict[str, Sheet] = Field(
        default_factory=_default_sheets, description="Seeded tabs keyed by tab title."
    )
    cells: Dict[str, Cell] = Field(
        default_factory=_default_cells,
        description="Sparse cell map keyed by \"<tab>!R<row>C<col>\"; absent means empty.",
    )
    write_log: Dict[str, WriteLogEntry] = Field(
        default_factory=dict,
        description="Append-only accepted write/clear entries keyed by write_id.",
    )
    write_seq: int = Field(
        default=0, ge=0, description="Last issued write-log sequence number."
    )


DATABASE_SCHEMA = [Spreadsheet, Sheet, Cell, WriteLogEntry, RevCleanGridState]


AUTHORING_POLICY = {
    "seed": ["/spreadsheets", "/sheets", "/cells"],
    "advance": [],
    "protected": [
        "/current_time",
        "/write_seq",
        "/write_log",
        "/spreadsheets/*/spreadsheet_id",
        "/sheets/*/title",
    ],
    "collections": {
        "/write_log": {
            "key": "write_id",
            "counter": "/write_seq",
            "counter_prefix": "WR-",
            "counter_base": 10,
            "counter_offset": 0,
        }
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits of the worksheet state."""

    sheets = after.get("sheets") or {}
    spreadsheets = after.get("spreadsheets") or {}
    write_log = after.get("write_log") or {}

    for key, sheet in sheets.items():
        owner = sheet.get("spreadsheet_id")
        if owner not in spreadsheets:
            raise ValueError(
                f"Sheet {key!r}: field 'spreadsheet_id' is {owner!r}, which is not a "
                f"known workbook; accepted workbooks: {sorted(spreadsheets)}"
            )
        if key != sheet.get("title"):
            raise ValueError(
                f"Sheet {key!r}: dictionary key must equal field 'title' "
                f"({sheet.get('title')!r}); tabs are stored under their title"
            )

    for key, cell in (after.get("cells") or {}).items():
        sheet_title = cell.get("sheet")
        sheet = sheets.get(sheet_title)
        if sheet is None:
            raise ValueError(
                f"Cell {key!r}: field 'sheet' is {sheet_title!r}, which is not a known "
                f"tab; accepted tabs: {sorted(sheets)}"
            )
        row = cell.get("row")
        column = cell.get("column")
        if not isinstance(row, int) or isinstance(row, bool) or not 1 <= row <= sheet.get("row_count", 0):
            raise ValueError(
                f"Cell {key!r}: field 'row' is {row!r}; accepted rows are 1.."
                f"{sheet.get('row_count')} on tab {sheet_title!r}"
            )
        if not isinstance(column, int) or isinstance(column, bool) or not 1 <= column <= sheet.get("column_count", 0):
            raise ValueError(
                f"Cell {key!r}: field 'column' is {column!r}; accepted columns are 1.."
                f"{sheet.get('column_count')} on tab {sheet_title!r}"
            )
        expected = _cell_key(sheet_title, row, column)
        if key != expected:
            raise ValueError(
                f"Cell {key!r}: dictionary key must be {expected!r} for "
                f"row {row} / column {column} on tab {sheet_title!r}"
            )

    for key, entry in write_log.items():
        owner = entry.get("spreadsheet_id")
        if owner not in spreadsheets:
            raise ValueError(
                f"Write log entry {key!r}: field 'spreadsheet_id' is {owner!r}, which is "
                f"not a known workbook; accepted workbooks: {sorted(spreadsheets)}"
            )

    if mode == "advance":
        if (before.get("cells") or {}) != (after.get("cells") or {}):
            raise ValueError(
                "Advance may not rewrite worksheet cells: cells change only through the "
                "public write_range and clear_range tools"
            )
        if (before.get("write_log") or {}) != (after.get("write_log") or {}):
            raise ValueError(
                "Advance may not touch /write_log: it is an append-only tool history"
            )


# ---------------------------------------------------------------------------
# A1 helpers
# ---------------------------------------------------------------------------

_CELL_RE = re.compile(r"^([A-Z]{1,3})([0-9]{1,7})$")
_COL_RE = re.compile(r"^([A-Z]{1,3})$")
_ROW_RE = re.compile(r"^[0-9]{1,7}$")
_SIMPLE_TITLE_RE = re.compile(r"^[A-Za-z0-9_]+$")


class _GridError(Exception):
    """Structural refusal carrying a Sheets-style error envelope."""

    def __init__(self, code: int, status: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.message = message

    def envelope(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "status": self.status}}


class _RangeRef(NamedTuple):
    sheet: str
    row_start: int
    column_start: int
    row_end: int
    column_end: int
    canonical: str

    @property
    def height(self) -> int:
        return self.row_end - self.row_start + 1

    @property
    def width(self) -> int:
        return self.column_end - self.column_start + 1

    @property
    def area(self) -> int:
        return self.height * self.width


def _span(start: int, end: int) -> List[int]:
    return list(range(start, end + 1))


def _col_to_index(letters: str) -> int:
    total = 0
    for character in letters:
        total = total * 26 + (ord(character) - 64)
    return total


def _index_to_col(index: int) -> str:
    letters = ""
    while index > 0:
        index, remainder = divmod(index - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters or "A"


def _quote_title(title: str) -> str:
    if _SIMPLE_TITLE_RE.match(title):
        return title
    return "'" + title.replace("'", "''") + "'"


def _a1(sheet_title: str, row_start: int, column_start: int, row_end: int, column_end: int) -> str:
    prefix = _quote_title(sheet_title)
    start = f"{_index_to_col(column_start)}{row_start}"
    end = f"{_index_to_col(column_end)}{row_end}"
    if start == end:
        return f"{prefix}!{start}"
    return f"{prefix}!{start}:{end}"


def _trim_matrix(matrix: List[List[MaybeScalar]]) -> List[List[Scalar]]:
    """Drop trailing all-blank rows and columns; interior blanks become empty strings."""

    if not matrix:
        return []
    row_total = len(matrix)
    column_total = len(matrix[0]) if row_total else 0
    last_row = -1
    for index, row in enumerate(matrix):
        if any(value is not None for value in row):
            last_row = index
    if last_row < 0:
        return []
    last_column = -1
    for column in _span(0, column_total - 1):
        if any(matrix[row][column] is not None for row in _span(0, last_row)):
            last_column = column
    if last_column < 0:
        return []
    trimmed: List[List[Scalar]] = []
    for row in _span(0, last_row):
        trimmed.append(
            [
                ("" if matrix[row][column] is None else matrix[row][column])
                for column in _span(0, last_column)
            ]
        )
    return trimmed


def _transpose(matrix: List[List[Scalar]]) -> List[List[Scalar]]:
    if not matrix or not matrix[0]:
        return []
    return [
        [matrix[row][column] for row in _span(0, len(matrix) - 1)]
        for column in _span(0, len(matrix[0]) - 1)
    ]


def _check_dimension(value: Optional[str]) -> str:
    if value is None:
        return "ROWS"
    if isinstance(value, str) and value in ("ROWS", "COLUMNS"):
        return value
    raise _GridError(
        400,
        "INVALID_ARGUMENT",
        f"Invalid majorDimension: {value!r}; accepted values are ROWS and COLUMNS.",
    )


def _check_input_option(value: Optional[str]) -> str:
    if value is None:
        return "RAW"
    if isinstance(value, str) and value in ("RAW", "USER_ENTERED"):
        return value
    raise _GridError(
        400,
        "INVALID_ARGUMENT",
        f"Invalid valueInputOption: {value!r}; accepted values are RAW and USER_ENTERED.",
    )


def _is_scalar(value: Union[str, int, float, bool, None]) -> bool:
    if isinstance(value, bool) or isinstance(value, str):
        return True
    if isinstance(value, int):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    return False


class RevCleanGrid:
    """Duplicate-review worksheet environment (Sheets-style values surface)."""

    def __init__(self, config: dict):
        self.config = RevCleanGridState(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> str:
        raw = self.config.current_time
        try:
            stamp = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            return str(raw)
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return stamp.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _sheets_for(self, spreadsheet_id: str) -> List[Sheet]:
        rows = [
            sheet
            for sheet in self.config.sheets.values()
            if sheet.spreadsheet_id == spreadsheet_id
        ]
        rows.sort(key=lambda sheet: (sheet.index, sheet.title))
        return rows

    def _require_spreadsheet(self, spreadsheet_id: Optional[str]) -> Spreadsheet:
        if isinstance(spreadsheet_id, str):
            spreadsheet = self.config.spreadsheets.get(spreadsheet_id)
            if spreadsheet is not None:
                return spreadsheet
        raise _GridError(
            404,
            "NOT_FOUND",
            f"Requested entity was not found: no spreadsheet with id {spreadsheet_id!r}.",
        )

    def _parse_range(self, spreadsheet_id: str, range_text: Optional[str]) -> _RangeRef:
        if not isinstance(range_text, str):
            raise _GridError(400, "INVALID_ARGUMENT", f"Unable to parse range: {range_text!r}")
        text = range_text.strip()
        if not text:
            raise _GridError(400, "INVALID_ARGUMENT", f"Unable to parse range: {range_text}")
        sheets = self._sheets_for(spreadsheet_id)
        if not sheets:
            raise _GridError(
                404,
                "NOT_FOUND",
                f"Requested entity was not found: spreadsheet {spreadsheet_id!r} has no sheets.",
            )
        sheet_part: Optional[str] = None
        cell_part = text
        if "!" in text:
            sheet_part, _, cell_part = text.rpartition("!")
        if sheet_part is None:
            sheet = sheets[0]
        else:
            title = sheet_part
            if len(title) >= 2 and title.startswith("'") and title.endswith("'"):
                title = title[1:-1].replace("''", "'")
            if not title:
                raise _GridError(400, "INVALID_ARGUMENT", f"Unable to parse range: {range_text}")
            matched = [candidate for candidate in sheets if candidate.title == title]
            if not matched:
                raise _GridError(
                    404,
                    "NOT_FOUND",
                    f"Requested entity was not found: no sheet titled {title!r} in "
                    f"spreadsheet {spreadsheet_id!r}; accepted titles: "
                    f"{sorted(candidate.title for candidate in sheets)}",
                )
            sheet = matched[0]

        tokens = cell_part.split(":")
        if len(tokens) == 1:
            single = _CELL_RE.match(tokens[0].upper())
            if not single:
                raise _GridError(400, "INVALID_ARGUMENT", f"Unable to parse range: {range_text}")
            row_start = int(single.group(2))
            column_start = _col_to_index(single.group(1))
            row_end, column_end = row_start, column_start
        elif len(tokens) == 2:
            first, second = tokens[0].upper(), tokens[1].upper()
            first_cell, second_cell = _CELL_RE.match(first), _CELL_RE.match(second)
            if first_cell and second_cell:
                row_start = int(first_cell.group(2))
                column_start = _col_to_index(first_cell.group(1))
                row_end = int(second_cell.group(2))
                column_end = _col_to_index(second_cell.group(1))
            elif _COL_RE.match(first) and _COL_RE.match(second):
                column_start = _col_to_index(first)
                column_end = _col_to_index(second)
                row_start, row_end = 1, sheet.row_count
            elif _ROW_RE.match(first) and _ROW_RE.match(second):
                row_start = int(first)
                row_end = int(second)
                column_start, column_end = 1, sheet.column_count
            else:
                raise _GridError(400, "INVALID_ARGUMENT", f"Unable to parse range: {range_text}")
        else:
            raise _GridError(400, "INVALID_ARGUMENT", f"Unable to parse range: {range_text}")

        if row_start > row_end:
            row_start, row_end = row_end, row_start
        if column_start > column_end:
            column_start, column_end = column_end, column_start

        canonical = _a1(sheet.title, row_start, column_start, row_end, column_end)
        if (
            row_start < 1
            or column_start < 1
            or row_end > sheet.row_count
            or column_end > sheet.column_count
        ):
            raise _GridError(
                400,
                "OUT_OF_RANGE",
                f"Range {canonical} exceeds grid bounds "
                f"({sheet.row_count} rows × {sheet.column_count} columns).",
            )
        return _RangeRef(
            sheet=sheet.title,
            row_start=row_start,
            column_start=column_start,
            row_end=row_end,
            column_end=column_end,
            canonical=canonical,
        )

    def _matrix(self, ref: _RangeRef) -> List[List[MaybeScalar]]:
        matrix: List[List[MaybeScalar]] = []
        for row in _span(ref.row_start, ref.row_end):
            values: List[MaybeScalar] = []
            for column in _span(ref.column_start, ref.column_end):
                cell = self.config.cells.get(_cell_key(ref.sheet, row, column))
                values.append(cell.value if cell is not None else None)
            matrix.append(values)
        return matrix

    def _normalize_values(
        self,
        values: List[List[Union[str, int, float, bool]]],
        ref: _RangeRef,
        dimension: str,
    ) -> List[List[Scalar]]:
        if not isinstance(values, list):
            raise _GridError(
                400,
                "INVALID_ARGUMENT",
                "Invalid values: expected a 2-D array of scalars (string, number or boolean).",
            )
        for index, row in enumerate(values):
            if not isinstance(row, list):
                raise _GridError(
                    400,
                    "INVALID_ARGUMENT",
                    f"Invalid values[{index}]: expected an array of scalars.",
                )
        lengths = [len(row) for row in values]
        if any(length != lengths[0] for length in lengths):
            raise _GridError(
                400,
                "INVALID_ARGUMENT",
                "Invalid values: all rows must have the same length, got lengths "
                f"{lengths}.",
            )
        for index, row in enumerate(values):
            for position, value in enumerate(row):
                if not _is_scalar(value):
                    raise _GridError(
                        400,
                        "INVALID_ARGUMENT",
                        "Invalid value at values"
                        f"[{index}][{position}]: expected a finite string, number or "
                        f"boolean; got {value!r}.",
                    )
        inner = lengths[0] if lengths else 0
        if dimension == "ROWS":
            got_rows, got_columns = len(values), inner
        else:
            got_rows, got_columns = inner, len(values)
        if got_rows != ref.height or got_columns != ref.width:
            raise _GridError(
                400,
                "INVALID_ARGUMENT",
                f"Requested writing within range [{ref.canonical}], but got "
                f"{got_rows} rows and {got_columns} columns of data.",
            )
        if dimension == "COLUMNS":
            return [
                [values[column][row] for column in _span(0, ref.width - 1)]
                for row in _span(0, ref.height - 1)
            ]
        return [list(row) for row in values]

    def _next_write_id(self) -> Tuple[str, int]:
        sequence = int(self.config.write_seq) + 1
        while f"WR-{sequence:04d}" in self.config.write_log:
            sequence += 1
        return f"WR-{sequence:04d}", sequence

    def _install(
        self,
        new_cells: Dict[str, Cell],
        new_log: Dict[str, WriteLogEntry],
        sequence: int,
    ) -> Optional[dict]:
        candidate = self.config.model_copy(
            update={"cells": new_cells, "write_log": new_log, "write_seq": sequence}
        )
        try:
            validated = RevCleanGridState(**candidate.model_dump())
        except Exception:
            return _GridError(
                400,
                "INVALID_ARGUMENT",
                "The supplied cells could not be stored in this worksheet.",
            ).envelope()
        self.config = validated
        return None

    # -- tools --------------------------------------------------------------

    @tool
    def list_sheets(self) -> dict:
        """List the duplicate-review workbook, its Review tab and the grid bounds.

        Returns the seeded spreadsheetId, workbook properties and the sheet collection
        with each tab's title, index and gridProperties (rowCount, columnCount,
        frozenRowCount). Every range tool needs the returned spreadsheetId and tab title
        to build a legal A1 range; nothing is created, renamed or resized.

        Returns:
            dict with spreadsheetId, properties{title, locale, timeZone} and sheets[].
        """
        payload: List[dict] = []
        for spreadsheet_id in sorted(self.config.spreadsheets):
            spreadsheet = self.config.spreadsheets[spreadsheet_id]
            sheets = self._sheets_for(spreadsheet_id)
            payload.append(
                {
                    "spreadsheetId": spreadsheet.spreadsheet_id,
                    "properties": {
                        "title": spreadsheet.title,
                        "locale": spreadsheet.locale,
                        "timeZone": spreadsheet.time_zone,
                    },
                    "sheets": [
                        {
                            "sheetId": sheet.sheet_id,
                            "title": sheet.title,
                            "index": sheet.index,
                            "sheetType": sheet.sheet_type,
                            "gridProperties": {
                                "rowCount": sheet.row_count,
                                "columnCount": sheet.column_count,
                                "frozenRowCount": sheet.frozen_row_count,
                            },
                        }
                        for sheet in sheets
                    ],
                }
            )
        if len(payload) == 1:
            return payload[0]
        return {"spreadsheets": payload}

    @tool
    def read_range(
        self,
        spreadsheet_id: str,
        range: str,
        major_dimension: Literal["ROWS", "COLUMNS"] = "ROWS",
    ) -> dict:
        """Read a rectangular A1 range and return the persisted cell values.

        Use it to locate CR-01 by its plain-text Account ID / Contact ID cells (the grid
        never resolves or matches business references), to inspect neighbouring Pending,
        Cancelled, decoy and Verified rows, and to verify what a write or clear changed.
        Single cells, blocks, whole columns (Review!H:J) and whole rows are accepted;
        open-ended references expand to the 60 × 12 grid. Trailing all-blank rows and
        columns are omitted, interior blank cells return "" and a wholly empty range
        omits values. Refusals carry an error envelope and change nothing.

        Args:
            spreadsheet_id: Workbook identifier returned by list_sheets.
            range: A1 range with the tab title, e.g. "Review!A1:J9", "Review!H2:J2" or "Review!H:J".
            major_dimension: "ROWS" (default) for one inner array per row, "COLUMNS" per column.

        Returns:
            dict with the canonical expanded range, the majorDimension echo and a 2-D
            values array of scalars; values is absent when the read range is empty.
        """
        try:
            spreadsheet = self._require_spreadsheet(spreadsheet_id)
            dimension = _check_dimension(major_dimension)
            ref = self._parse_range(spreadsheet.spreadsheet_id, range)
        except _GridError as exc:
            return exc.envelope()

        trimmed = _trim_matrix(self._matrix(ref))
        values = _transpose(trimmed) if dimension == "COLUMNS" else trimmed
        payload: dict = {"range": ref.canonical, "majorDimension": dimension}
        if values:
            payload["values"] = values
        return payload

    @tool
    def write_range(
        self,
        spreadsheet_id: str,
        range: str,
        values: List[List[Union[str, int, float, bool]]],
        value_input_option: Literal["RAW", "USER_ENTERED"] = "RAW",
        major_dimension: Literal["ROWS", "COLUMNS"] = "ROWS",
    ) -> dict:
        """Write an exact rectangular block of values into the worksheet.

        Every cell in the range is overwritten verbatim in the supplied orientation and
        the response reports transport counts only. The write is accepted into any
        in-bounds row — CR-01, the CR-02 Pending row, the CR-04 decoy, an already
        Verified row or a blank row below the block — including partial decision
        writes, blank strings and unrecognised status text; nothing is redirected,
        fuzzy-matched, completed or corrected. Only request shape is refused (bad A1
        range, wrong tab or workbook, out-of-bounds rectangle, ragged or mismatched
        values), and a refusal writes nothing and logs nothing. Acceptance appends one
        write-log entry, so read the rectangle back to judge correctness.

        Args:
            spreadsheet_id: Workbook identifier returned by list_sheets.
            range: A1 target rectangle with the tab title, e.g. "Review!H2:J2" for the CR-01 decision cells or "Review!H3:J3" for CR-02.
            values: 2-D array of strings, numbers or booleans stored verbatim; dimensions must match the range in major_dimension orientation.
            value_input_option: "RAW" (default) keeps text such as 2026-07-20 as typed; "USER_ENTERED" stores verbatim too.
            major_dimension: "ROWS" (default) reads one inner array per row, "COLUMNS" per column.

        Returns:
            dict with spreadsheetId, updatedRange and updatedRows / updatedColumns /
            updatedCells; the counts are identical for a correct and a wrong row.
        """
        try:
            spreadsheet = self._require_spreadsheet(spreadsheet_id)
            input_option = _check_input_option(value_input_option)
            dimension = _check_dimension(major_dimension)
            ref = self._parse_range(spreadsheet.spreadsheet_id, range)
            matrix = self._normalize_values(values, ref, dimension)
            supplied = [list(row) for row in values]
        except _GridError as exc:
            return exc.envelope()

        write_id, sequence = self._next_write_id()
        entry = WriteLogEntry(
            write_id=write_id,
            sequence=sequence,
            spreadsheet_id=spreadsheet.spreadsheet_id,
            range=ref.canonical,
            major_dimension=dimension,
            value_input_option=input_option,
            values=supplied,
            updated_cells=ref.area,
            cleared=False,
            actor=ACTOR,
            written_at=self._now(),
        )
        new_cells = dict(self.config.cells)
        for row_offset, sheet_row in enumerate(_span(ref.row_start, ref.row_end)):
            for column_offset, sheet_column in enumerate(
                _span(ref.column_start, ref.column_end)
            ):
                new_cells[_cell_key(ref.sheet, sheet_row, sheet_column)] = Cell(
                    sheet=ref.sheet,
                    row=sheet_row,
                    column=sheet_column,
                    value=matrix[row_offset][column_offset],
                )
        new_log = dict(self.config.write_log)
        new_log[write_id] = entry
        failure = self._install(new_cells, new_log, sequence)
        if failure is not None:
            return failure
        return {
            "spreadsheetId": spreadsheet.spreadsheet_id,
            "updatedRange": ref.canonical,
            "updatedRows": ref.height,
            "updatedColumns": ref.width,
            "updatedCells": ref.area,
        }

    @tool
    def clear_range(self, spreadsheet_id: str, range: str) -> dict:
        """Empty every cell of a rectangle so recovery can restore blank cells.

        Cleared cells become truly absent rather than empty strings, so a later compact
        read looks exactly like the opening shape. The grid does not restore previous
        content and does not check whether the target was blank at opening, so clearing
        a populated row such as CR-06 Verified destroys that row's evidence and is only
        visible through read_range. Each accepted clear appends one write-log entry with
        cleared=true and null values, so the original wrong write stays visible.

        Args:
            spreadsheet_id: Workbook identifier returned by list_sheets.
            range: A1 rectangle to empty with the tab title, e.g. "Review!H3:J3" to restore the wrongly edited CR-02 cells or "Review!H2:J2" to start the CR-01 write over.

        Returns:
            dict with spreadsheetId and clearedRange; refusals return an error envelope
            and clear nothing.
        """
        try:
            spreadsheet = self._require_spreadsheet(spreadsheet_id)
            ref = self._parse_range(spreadsheet.spreadsheet_id, range)
        except _GridError as exc:
            return exc.envelope()

        write_id, sequence = self._next_write_id()
        entry = WriteLogEntry(
            write_id=write_id,
            sequence=sequence,
            spreadsheet_id=spreadsheet.spreadsheet_id,
            range=ref.canonical,
            major_dimension="ROWS",
            value_input_option="RAW",
            values=None,
            updated_cells=ref.area,
            cleared=True,
            actor=ACTOR,
            written_at=self._now(),
        )
        new_cells = dict(self.config.cells)
        for sheet_row in _span(ref.row_start, ref.row_end):
            for sheet_column in _span(ref.column_start, ref.column_end):
                new_cells.pop(_cell_key(ref.sheet, sheet_row, sheet_column), None)
        new_log = dict(self.config.write_log)
        new_log[write_id] = entry
        failure = self._install(new_cells, new_log, sequence)
        if failure is not None:
            return failure
        return {
            "spreadsheetId": spreadsheet.spreadsheet_id,
            "clearedRange": ref.canonical,
        }

    @tool
    def read_write_log(self, spreadsheet_id: str) -> dict:
        """Read the ordered evidence of every accepted write and clear.

        Entries are returned by ascending sequence and are never modified, truncated or
        reordered, so a wrong-row write stays visible after the corrective clear and
        write. Use it to prove which rectangles were touched, by whom and when,
        independently of the 200 responses; it is transport history, not a business
        verdict.

        Args:
            spreadsheet_id: Workbook identifier returned by list_sheets; only entries for this workbook are returned.

        Returns:
            dict with spreadsheetId and entries[]; each entry carries writeId, sequence,
            range, majorDimension, valueInputOption, values (null when cleared),
            updatedCells, cleared, actor and writtenAt.
        """
        try:
            spreadsheet = self._require_spreadsheet(spreadsheet_id)
        except _GridError as exc:
            return exc.envelope()
        entries = [
            entry
            for entry in self.config.write_log.values()
            if entry.spreadsheet_id == spreadsheet.spreadsheet_id
        ]
        entries.sort(key=lambda entry: entry.sequence)
        return {
            "spreadsheetId": spreadsheet.spreadsheet_id,
            "entries": [
                {
                    "writeId": entry.write_id,
                    "sequence": entry.sequence,
                    "range": entry.range,
                    "majorDimension": entry.major_dimension,
                    "valueInputOption": entry.value_input_option,
                    "values": entry.values,
                    "updatedCells": entry.updated_cells,
                    "cleared": entry.cleared,
                    "actor": entry.actor,
                    "writtenAt": entry.written_at,
                }
                for entry in entries
            ],
        }


TOOL_CLASS = RevCleanGrid
