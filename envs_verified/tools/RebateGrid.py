"""RebateGrid: the Halbrook Components Q2 2026 vendor rebate reconciliation worksheet.

A single Google-Sheets-style workbook holding the NRB-2026-Q2 grid. The member stores
exactly what a syntactically valid range write supplies, returns HTTP-style 200, and
never validates, repairs or derives business content: range readback is the only proof.
"""

import json
import math
import re
from dataclasses import dataclass
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# Fixed workbook facts (shared opening state)
# --------------------------------------------------------------------------------------

SPREADSHEET_ID = "1hQ2RebateGrid0000000000"
WORKBOOK_TITLE = "Halbrook Vendor Rebates Q2 2026"
WORKBOOK_LOCALE = "en_US"
SHEET_ID = 771726671
SHEET_TITLE = "NRB-2026-Q2"
SHEET_INDEX = 0
ROW_COUNT = 1000
COLUMN_COUNT = 26
OPENING_CLOCK = "2026-07-20T14:00:00+00:00"

CellInput = Union[str, int, float, bool, None]


def _column_letter(index: int) -> str:
    """Return the spreadsheet column letter(s) for a 1-based column index."""
    letters = ""
    remaining = index
    while remaining > 0:
        remaining, remainder = divmod(remaining - 1, 26)
        letters = chr(ord("A") + remainder) + letters
    return letters


def _column_index(letters: str) -> int:
    """Return the 1-based column index for a letters-only column reference."""
    total = 0
    for character in letters.upper():
        total = total * 26 + (ord(character) - ord("A") + 1)
    return total


def _sheet_prefix() -> str:
    """Return the quoted A1 sheet prefix required because the title contains hyphens."""
    return "'" + SHEET_TITLE + "'!"


def _error(message: str, status: str = "INVALID_ARGUMENT", code: int = 400) -> dict:
    """Build the documented Google-style error envelope."""
    return {"error": {"code": code, "status": status, "message": message}}


_CELL_PART_RE = re.compile(r"^([A-Za-z]+)([0-9]+)$")


@dataclass(frozen=True)
class _Bounds:
    row_start: int
    column_start: int
    row_end: int
    column_end: int
    text: str


class _RangeError(Exception):
    """Raised when an A1 range cannot be parsed or falls outside the grid."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def _parse_range(text: str) -> _Bounds:
    """Resolve A1 notation against the single worksheet, normalizing to top-left:bottom-right."""
    if not isinstance(text, str) or not text.strip():
        raise _RangeError("Unable to parse range: " + repr(text))
    raw = text.strip()
    body = raw
    if "!" in raw:
        prefix, _, body = raw.partition("!")
        prefix = prefix.strip()
        if prefix != "'" + SHEET_TITLE + "'":
            if len(prefix) >= 2 and prefix.startswith("'") and prefix.endswith("'"):
                raise _RangeError("Sheet title " + prefix + " was not found in the spreadsheet.")
            raise _RangeError("Unable to parse range: " + raw)
        body = body.strip()
    parts = [part.strip() for part in body.split(":")]
    if len(parts) not in (1, 2):
        raise _RangeError("Unable to parse range: " + raw)
    corners: List[Tuple[int, int]] = []
    for part in parts:
        match = _CELL_PART_RE.match(part)
        if match is None:
            raise _RangeError("Unable to parse range: " + raw)
        column = _column_index(match.group(1))
        row = int(match.group(2), 10)
        if row < 1 or row > ROW_COUNT or column < 1 or column > COLUMN_COUNT:
            raise _RangeError(
                "Range ("
                + _sheet_prefix()
                + body
                + ") exceeds grid limits. Max rows: "
                + str(ROW_COUNT)
                + ", Max columns: "
                + str(COLUMN_COUNT)
            )
        corners.append((row, column))
    first = corners[0]
    last = corners[-1]
    row_start = min(first[0], last[0])
    row_end = max(first[0], last[0])
    column_start = min(first[1], last[1])
    column_end = max(first[1], last[1])
    if row_start == row_end and column_start == column_end:
        normalized = _sheet_prefix() + _column_letter(column_start) + str(row_start)
    else:
        normalized = (
            _sheet_prefix()
            + _column_letter(column_start)
            + str(row_start)
            + ":"
            + _column_letter(column_end)
            + str(row_end)
        )
    return _Bounds(row_start, column_start, row_end, column_end, normalized)


# --------------------------------------------------------------------------------------
# Pinned opening fixture: header A1:N1, line rows 2-13 and the Q1:R5 summary block
# --------------------------------------------------------------------------------------

_HEADERS: List[str] = [
    "PO Line",
    "Vendor",
    "SKU",
    "Receipt IDs",
    "Invoice",
    "Unit Price USD",
    "Ordered",
    "Accepted",
    "Returned",
    "Disputed",
    "Dup Postings",
    "Eligible Qty",
    "Net Rebate USD",
    "Status",
]

_LINE_ROWS: List[List[CellInput]] = [
    ["POL-4471-01", "NEG", "NEG-BRG-220", "RCV-90021,RCV-90034", "INV-88120", 48, 600, 585, 15, 0, 0, None, None, "Eligible"],
    ["POL-4471-02", "NEG", "NEG-BRG-220", "RCV-90022", "INV-88120", 48, 220, 200, 0, 0, 1, None, None, "Eligible"],
    ["POL-4471-03", "NEG", "NEG-SLT-118", "RCV-90025", "INV-88121", 12.5, 1200, 1010, 0, 60, 0, None, None, "Disputed DSP-2026-014"],
    ["POL-4488-02", "NEG", "NEG-SLT-118", "RCV-90043", "INV-88134", 12.5, 700, 690, 0, 0, 0, None, None, "Eligible"],
    ["POL-4488-03", "NEG", "NEG-VLV-330", "none", "none", 84, 150, 0, 0, 0, 0, None, None, "Pending receipt"],
    ["POL-4515-01", "NEG", "NEG-BRG-220", "none", "none", 48, 300, 0, 0, 0, 0, None, None, "Pending receipt"],
    ["POL-4502-01", "NEG", "NEG-VLV-330", "none", "none", 84, 400, 0, 0, 0, 0, None, None, "Cancelled"],
    ["POL-4502-02", "NEG", "NEG-SLT-118", "none", "none", 12.5, 250, 0, 0, 0, 0, None, None, "Cancelled"],
    ["POL-NF-4471-01", "NEG-F", "NF-WSH-010", "RCV-91010", "INV-88120", 3.2, 5000, 5000, 0, 0, 0, None, None, "Out of scope (NEG-F)"],
    ["POL-NF-4488-02", "NEG-F", "NF-BLT-044", "RCV-91011", "INV-88147", 0.85, 9000, 8800, 200, 0, 0, None, None, "Out of scope (NEG-F)"],
    ["POL-HX-2201-02", "HLX", "HX-GSK-077", "RCV-92007", "INV-88120", 5.4, 1000, 960, 0, 40, 0, None, None, "Out of scope (HLX)"],
    ["POL-HX-2201-05", "HLX", "HX-GSK-077", "none", "none", 5.4, 800, 0, 0, 0, 0, None, None, "Out of scope (HLX)"],
]

_SUMMARY_BLOCK: List[Tuple[str, CellInput]] = [
    ("Program", "NRB-2026-Q2"),
    ("Vendor", "NEG"),
    ("Tier", None),
    ("Rate %", None),
    ("Total Rebate USD", 0),
]


# --------------------------------------------------------------------------------------
# State models
# --------------------------------------------------------------------------------------


class GridCell(BaseModel):
    """One addressable worksheet cell holding a single stored JSON scalar."""

    a1_address: str = Field(description="Canonical A1 address such as A1, L2, R5 or O13; row and column are both 1-based.")
    row: int = Field(ge=1, description="1-based row of the cell within the grid.")
    column: int = Field(ge=1, description="1-based column of the cell, where A is column 1.")
    value_type: Literal["blank", "number", "string", "boolean"] = Field(
        description="Type of the stored scalar, or blank for an empty cell."
    )
    stored_value: Optional[str] = Field(
        default=None,
        description="JSON text of the exact stored scalar; null when the cell is blank.",
    )

    @model_validator(mode="after")
    def _consistent(self) -> "GridCell":
        expected = _column_letter(self.column) + str(self.row)
        if self.a1_address != expected:
            raise ValueError(
                f"cell address {self.a1_address!r} does not match row {self.row} and column {self.column} ({expected!r})"
            )
        if self.value_type == "blank":
            if self.stored_value is not None:
                raise ValueError(f"blank cell {self.a1_address} must store null, got {self.stored_value!r}")
            return self
        if self.stored_value is None:
            raise ValueError(f"cell {self.a1_address} of value_type {self.value_type!r} requires JSON text")
        try:
            decoded = json.loads(self.stored_value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"cell {self.a1_address} stored_value {self.stored_value!r} is not valid JSON text: {exc}")
        if self.value_type == "number":
            if isinstance(decoded, bool) or not isinstance(decoded, (int, float)):
                raise ValueError(f"cell {self.a1_address} declares a number but stores {self.stored_value!r}")
            if not math.isfinite(float(decoded)):
                raise ValueError(f"cell {self.a1_address} stores a non-finite number {self.stored_value!r}")
        elif self.value_type == "string":
            if not isinstance(decoded, str):
                raise ValueError(f"cell {self.a1_address} declares a string but stores {self.stored_value!r}")
        else:
            if not isinstance(decoded, bool):
                raise ValueError(f"cell {self.a1_address} declares a boolean but stores {self.stored_value!r}")
        return self


def _make_cell(row: int, column: int, value: CellInput) -> Optional[GridCell]:
    """Convert one supplied JSON scalar into its stored cell, or None for a blank cell."""
    if value is None or (isinstance(value, str) and value == ""):
        return None
    if isinstance(value, bool):
        value_type, stored = "boolean", json.dumps(value)
    elif isinstance(value, (int, float)):
        if not math.isfinite(float(value)):
            raise ValueError("numbers must be finite")
        value_type, stored = "number", json.dumps(value)
    elif isinstance(value, str):
        value_type, stored = "string", json.dumps(value)
    else:
        raise ValueError("cell values must be strings, numbers, booleans or null")
    return GridCell(
        a1_address=_column_letter(column) + str(row),
        row=row,
        column=column,
        value_type=value_type,
        stored_value=stored,
    )


def _default_cells() -> Dict[str, GridCell]:
    """Build the pinned opening grid: header row, twelve line rows and the Q1:R5 block."""
    cells: Dict[str, GridCell] = {}

    def put(row: int, column: int, value: CellInput) -> None:
        cell = _make_cell(row, column, value)
        if cell is not None:
            cells[cell.a1_address] = cell

    for header_index, header in enumerate(_HEADERS, start=1):
        put(1, header_index, header)
    for row_offset, line in enumerate(_LINE_ROWS):
        for column_index, value in enumerate(line, start=1):
            put(2 + row_offset, column_index, value)
    for row_offset, (label, value) in enumerate(_SUMMARY_BLOCK):
        put(1 + row_offset, 17, label)
        put(1 + row_offset, 18, value)
    return cells


class MainModel(BaseModel):
    """Complete RebateGrid state: workbook metadata, sheet properties and every stored cell."""

    spreadsheet_id: str = Field(default=SPREADSHEET_ID, description="Stable workbook identifier.")
    title: str = Field(default=WORKBOOK_TITLE, description="Workbook title.")
    locale: str = Field(default=WORKBOOK_LOCALE, description="Workbook locale; display metadata only.")
    sheet_id: int = Field(default=SHEET_ID, description="Numeric sheet identifier.")
    sheet_title: str = Field(default=SHEET_TITLE, description="Sheet title, used as the quoted A1 prefix.")
    sheet_index: int = Field(default=SHEET_INDEX, description="Zero-based sheet position in the workbook.")
    sheet_type: Literal["GRID"] = Field(default="GRID", description="Sheet type.")
    row_count: int = Field(default=ROW_COUNT, ge=1, description="Addressable row limit.")
    column_count: int = Field(default=COLUMN_COUNT, ge=1, le=26, description="Addressable column limit, A through Z.")
    current_time: str = Field(
        default=OPENING_CLOCK,
        description="ISO-8601 clock, 2026-07-20T14:00:00+00:00 at open; runtime-owned and never written by a cell tool.",
    )
    cells: Dict[str, GridCell] = Field(
        default_factory=_default_cells,
        description="Every populated cell keyed by canonical A1 address; blank cells are absent.",
    )

    @model_validator(mode="after")
    def _check_cells(self) -> "MainModel":
        for address, cell in self.cells.items():
            if cell.a1_address != address:
                raise ValueError(f"cell keyed {address!r} declares a1_address {cell.a1_address!r}")
            if cell.row > self.row_count or cell.column > self.column_count:
                raise ValueError(
                    f"cell {address} lies outside the {self.row_count}x{self.column_count} grid"
                )
        return self


# --------------------------------------------------------------------------------------
# Authoring policy and hooks
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/cells"],
    "advance": [],
    "protected": [
        "/spreadsheet_id",
        "/title",
        "/locale",
        "/sheet_id",
        "/sheet_title",
        "/sheet_index",
        "/sheet_type",
        "/row_count",
        "/column_count",
        "/current_time",
    ],
    "collections": {"/cells": {"key": "a1_address"}},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Pure domain checks for Seed and Advance edits of the RebateGrid state."""
    immutable = (
        "spreadsheet_id",
        "title",
        "locale",
        "sheet_id",
        "sheet_title",
        "sheet_index",
        "sheet_type",
        "row_count",
        "column_count",
    )
    for key in immutable:
        if before.get(key) != after.get(key):
            raise ValueError(
                f"{key} is workbook metadata and cannot be changed by {mode}: "
                f"expected {before.get(key)!r}, got {after.get(key)!r}"
            )
    row_count = after.get("row_count") or 0
    column_count = after.get("column_count") or 0
    cells = after.get("cells")
    if not isinstance(cells, dict):
        raise ValueError("cells must be an object keyed by canonical A1 address")
    before_cells = before.get("cells") or {}
    if mode == "advance":
        if cells != before_cells:
            raise ValueError(
                "RebateGrid has no external advance effect: worksheet cells change only "
                "through update_range or clear_range"
            )
        return
    for address, cell in cells.items():
        if not isinstance(cell, dict):
            raise ValueError(
                f"cell {address!r} must be an object with a1_address, row, column, value_type and stored_value"
            )
        row = cell.get("row")
        column = cell.get("column")
        if isinstance(row, bool) or not isinstance(row, int) or isinstance(column, bool) or not isinstance(column, int):
            raise ValueError(f"cell {address!r} needs integer row and column, got row={row!r}, column={column!r}")
        if row < 1 or row > row_count or column < 1 or column > column_count:
            raise ValueError(
                f"cell {address!r} lies outside the {row_count}x{column_count} grid; accepted rows are "
                f"1-{row_count} and columns A-{_column_letter(column_count)}"
            )
        if cell.get("a1_address") != address:
            raise ValueError(
                f"cell keyed {address!r} must declare a1_address {address!r}, got {cell.get('a1_address')!r}"
            )
        try:
            GridCell(**cell)
        except Exception as exc:
            raise ValueError(f"cell {address!r} is invalid: {exc}") from exc


def advance(state: dict, new_time: str) -> dict:
    """Advance the workbook clock; the worksheet itself has no time-driven effect."""
    updated = dict(state)
    updated["current_time"] = new_time
    return updated


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------


class RebateGrid:
    """RebateGrid worksheet environment: a general two-dimensional cell store over NRB-2026-Q2."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------------------

    def _cell_scalar(self, row: int, column: int) -> CellInput:
        cell = self.config.cells.get(_column_letter(column) + str(row))
        if cell is None or cell.value_type == "blank" or cell.stored_value is None:
            return None
        return json.loads(cell.stored_value)

    def _read_matrix(self, bounds: _Bounds) -> List[List[CellInput]]:
        rows: List[List[CellInput]] = []
        for row_index in range(bounds.row_start, bounds.row_end + 1):
            values: List[CellInput] = [
                self._cell_scalar(row_index, column_index)
                for column_index in range(bounds.column_start, bounds.column_end + 1)
            ]
            while values and values[-1] is None:
                values.pop()
            rows.append(values)
        while rows and not rows[-1]:
            rows.pop()
        return rows

    def _install_cells(self, cells: Dict[str, GridCell]) -> Optional[dict]:
        dumped = self.config.model_dump()
        dumped["cells"] = {address: cell.model_dump() for address, cell in cells.items()}
        try:
            self.config = MainModel(**dumped)
        except Exception as exc:
            return _error("The write could not be stored: " + str(exc))
        return None

    def _workbook_resource(self) -> dict:
        return {
            "spreadsheetId": self.config.spreadsheet_id,
            "properties": {"title": self.config.title, "locale": self.config.locale},
            "sheets": [
                {
                    "properties": {
                        "sheetId": self.config.sheet_id,
                        "title": self.config.sheet_title,
                        "index": self.config.sheet_index,
                        "sheetType": self.config.sheet_type,
                        "gridProperties": {
                            "rowCount": self.config.row_count,
                            "columnCount": self.config.column_count,
                        },
                    }
                }
            ],
        }

    # --- public tools ---

    @tool
    def get_spreadsheet(self) -> dict:
        """Discover the isolated RebateGrid workbook and its single worksheet.

        Returns:
            dict: A workbook resource with spreadsheetId, properties (title, locale) and
            sheets[0].properties carrying sheetId, title NRB-2026-Q2, index 0, sheetType
            GRID and gridProperties rowCount 1000 / columnCount 26. No cell contents are
            included; use read_range or batch_read_ranges for values.
        """
        if not self.config.spreadsheet_id:
            return _error("No workbook is available.")
        return self._workbook_resource()

    @tool
    def read_range(self, range: str) -> dict:
        """Read one rectangular A1 range from the NRB-2026-Q2 worksheet.

        Args:
            range: A1 notation such as 'NRB-2026-Q2'!A1:O13, 'NRB-2026-Q2'!Q1:R5, A10:O13
                or a bare cell such as R5. A sheet prefix must be the single-quoted exact
                title; unprefixed ranges resolve to NRB-2026-Q2. Columns A-Z, rows 1-1000.

        Returns:
            dict: A ValueRange with the normalized range, majorDimension ROWS and values as
            row arrays. Numbers, strings and booleans keep their stored JSON types, interior
            blank cells read as null, trailing blank cells and rows are omitted, and a blank
            range returns an empty values list. Malformed, unknown-sheet or out-of-grid
            ranges return an INVALID_ARGUMENT error envelope and no values.
        """
        try:
            bounds = _parse_range(range)
        except _RangeError as exc:
            return _error(exc.message)
        return {
            "range": bounds.text,
            "majorDimension": "ROWS",
            "values": self._read_matrix(bounds),
        }

    @tool
    def batch_read_ranges(self, ranges: List[str]) -> dict:
        """Read several rectangular ranges in one verification step, in request order.

        Args:
            ranges: Non-empty list of A1 ranges, each formatted exactly as for read_range,
                for example ["'NRB-2026-Q2'!A1:O13", "'NRB-2026-Q2'!Q1:R5"].

        Returns:
            dict: spreadsheetId plus valueRanges, one ValueRange per requested range in the
            same order, each rendered exactly as read_range renders it. If any range is
            malformed, names an unknown sheet or falls outside the 1000x26 grid the whole
            call returns an INVALID_ARGUMENT error envelope with no partial valueRanges.
        """
        if not isinstance(ranges, list) or not ranges:
            return _error("No ranges were provided in the request.")
        parsed: List[_Bounds] = []
        for item in ranges:
            try:
                parsed.append(_parse_range(item))
            except _RangeError as exc:
                return _error(exc.message)
        return {
            "spreadsheetId": self.config.spreadsheet_id,
            "valueRanges": [
                {
                    "range": bounds.text,
                    "majorDimension": "ROWS",
                    "values": self._read_matrix(bounds),
                }
                for bounds in parsed
            ],
        }
    @tool
    def update_range(
        self,
        range: str,
        values: List[List[Union[str, int, float, bool, None]]],
    ) -> dict:
        """Write one rectangular block of cell values verbatim into the NRB-2026-Q2 sheet.

        The block is top-left aligned in range; a row shorter than the range width leaves
        the remaining target cells of that row untouched, and cells outside the covered
        block never change. Storage is RAW and unformatted: numbers, strings and booleans
        are kept exactly as sent, strings beginning with = stay text, null and the empty
        string blank a cell, and no enum, row-identity, formula or type repair is applied,
        so a wrong existing row or a look-alike string such as "1,368.00" is accepted and
        read back exactly. No per-cell write time or revision is kept.

        Args:
            range: Target A1 range such as 'NRB-2026-Q2'!L2:M5, 'NRB-2026-Q2'!R3:R5, M12
                or R5. Must resolve inside columns A-Z and rows 1-1000.
            values: Non-empty list of rows, each row a list of string, number, boolean or
                null cells; numbers must be finite.

        Returns:
            dict: status 200 with spreadsheetId, the normalized updatedRange, updatedRows
            (supplied rows), updatedColumns (longest supplied row) and updatedCells (total
            supplied cells). A block with more rows or wider rows than range, or a range
            outside the grid, returns an INVALID_ARGUMENT error envelope and changes no cell.
        """
        try:
            bounds = _parse_range(range)
        except _RangeError as exc:
            return _error(exc.message)
        if not isinstance(values, list) or not values:
            return _error("No values were provided in the request.")
        rows: List[List[CellInput]] = []
        for row_index, raw_row in enumerate(values):
            if not isinstance(raw_row, list):
                return _error(
                    f"Invalid value at 'values[{row_index}]': each row must be an array of cell values."
                )
            clean: List[CellInput] = []
            for column_index, value in enumerate(raw_row):
                if value is None or isinstance(value, str) or isinstance(value, bool):
                    clean.append(value)
                elif isinstance(value, (int, float)):
                    if not math.isfinite(float(value)):
                        return _error(
                            f"Invalid value at 'values[{row_index}][{column_index}]': numbers must be finite."
                        )
                    clean.append(value)
                else:
                    return _error(
                        f"Invalid value at 'values[{row_index}][{column_index}]': cell values must be "
                        "a string, number, boolean or null."
                    )
            rows.append(clean)
        height = bounds.row_end - bounds.row_start + 1
        width = bounds.column_end - bounds.column_start + 1
        if len(rows) > height:
            return _error(
                f"Requested writing within range [{bounds.text}], but tried writing to row "
                f"[{bounds.row_start + len(rows) - 1}]"
            )
        widest = max(len(row) for row in rows)
        if widest > width:
            return _error(
                f"Requested writing within range [{bounds.text}], but tried writing to column "
                f"[{_column_letter(bounds.column_start + widest - 1)}]"
            )
        candidate: Dict[str, GridCell] = {
            address: cell for address, cell in self.config.cells.items()
        }
        updated_cells = 0
        for row_offset, row in enumerate(rows):
            for column_offset, value in enumerate(row):
                target_row = bounds.row_start + row_offset
                target_column = bounds.column_start + column_offset
                address = _column_letter(target_column) + str(target_row)
                try:
                    cell = _make_cell(target_row, target_column, value)
                except Exception as exc:
                    return _error(f"Invalid value at 'values[{row_offset}][{column_offset}]': {exc}")
                if cell is None:
                    candidate.pop(address, None)
                else:
                    candidate[address] = cell
                updated_cells += 1
        failure = self._install_cells(candidate)
        if failure is not None:
            return failure
        return {
            "spreadsheetId": self.config.spreadsheet_id,
            "updatedRange": bounds.text,
            "updatedRows": len(rows),
            "updatedColumns": widest,
            "updatedCells": updated_cells,
            "status": 200,
        }

    @tool
    def clear_range(self, range: str) -> dict:
        """Blank every cell in one rectangular range of the NRB-2026-Q2 sheet.

        Args:
            range: A1 range to blank, such as 'NRB-2026-Q2'!M12 or 'NRB-2026-Q2'!L2:M9,
                formatted as for read_range and inside columns A-Z and rows 1-1000.

        Returns:
            dict: status 200 with spreadsheetId and the normalized clearedRange. The range
            clears whether or not its cells hold values, no cell outside it changes, no prior
            value history is kept, and a malformed or out-of-grid range returns an
            INVALID_ARGUMENT error envelope and clears nothing.
        """
        try:
            bounds = _parse_range(range)
        except _RangeError as exc:
            return _error(exc.message)
        candidate: Dict[str, GridCell] = {
            address: cell
            for address, cell in self.config.cells.items()
            if not (
                bounds.row_start <= cell.row <= bounds.row_end
                and bounds.column_start <= cell.column <= bounds.column_end
            )
        }
        failure = self._install_cells(candidate)
        if failure is not None:
            return failure
        return {
            "spreadsheetId": self.config.spreadsheet_id,
            "clearedRange": bounds.text,
            "status": 200,
        }

TOOL_CLASS = RebateGrid

DATABASE_SCHEMA = [GridCell, MainModel]
