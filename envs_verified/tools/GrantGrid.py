"""GrantGrid - Northbridge Research Institute's Office of Sponsored Programs workbook.

Simulated spreadsheet-style rectangular range read/write over the single 'June 2026' tab of
workbook FY26 Sponsored Expense Reconciliation, with an append-only per-cell write log.
Grid stores submitted scalars exactly (RAW semantics) and performs no row matching, business
validation, formula recalculation, deduplication or autocorrection.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------------------------
# Constants and module-level helpers
# ---------------------------------------------------------------------------------------------

CellValue = Union[str, bool, int, float]

_MAX_ROWS = 200
_MAX_COLS = 10
_CELL_TOKEN_RE = re.compile(r"^\$?([A-Za-z]+)\$?([0-9]+)$")


class _RangeError(Exception):
    """Syntactic refusal: unparseable range, out-of-grid range, unknown tab or bad data block."""

    def __init__(self, code: int, status: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.message = message


def _refusal(code: int, status: str, message: str) -> dict:
    return {"error": {"code": code, "message": message, "status": status}}


def _column_letter(column: int) -> str:
    return chr(ord("A") + column - 1)


def _column_index(letters: str) -> int:
    index = 0
    for char in letters.upper():
        index = index * 26 + (ord(char) - ord("A") + 1)
    return index


def _address(row: int, column: int) -> str:
    return f"{_column_letter(column)}{row}"


def _canonical_range(sheet_title: str, r1: int, c1: int, r2: int, c2: int) -> str:
    start = _address(r1, c1)
    end = _address(r2, c2)
    body = start if start == end else f"{start}:{end}"
    return f"'{sheet_title}'!{body}"


def _parse_cell_token(worksheet: "Worksheet", token: str, echo: str) -> Tuple[int, int]:
    match = _CELL_TOKEN_RE.match(token.strip())
    if match is None:
        raise _RangeError(400, "INVALID_ARGUMENT", f"Unable to parse range: {echo}")
    column = _column_index(match.group(1))
    row = int(match.group(2))
    if row < 1 or row > worksheet.row_count or column < 1 or column > worksheet.column_count:
        raise _RangeError(
            400,
            "INVALID_ARGUMENT",
            f"Range {echo} exceeds grid limits. Max rows: {worksheet.row_count}, "
            f"max columns: {worksheet.column_count}",
        )
    return row, column


def _parse_range(
    worksheet: "Worksheet", sheet_title: str, a1_range: str
) -> Tuple[int, int, int, int, str]:
    """Compose and parse an A1 rectangle; returns (r1, c1, r2, c2, echoed_range)."""
    text = a1_range.strip() if isinstance(a1_range, str) else ""
    if "!" in text:
        prefix, _, rest = text.rpartition("!")
        label = prefix.strip()
        if len(label) >= 2 and label.startswith("'") and label.endswith("'"):
            label = label[1:-1]
        if label != sheet_title:
            raise _RangeError(400, "INVALID_ARGUMENT", f"Unable to parse range: {text}")
        echo = text
        text = rest.strip()
    else:
        echo = f"'{sheet_title}'!{text}"
    if not text:
        raise _RangeError(400, "INVALID_ARGUMENT", f"Unable to parse range: {echo}")
    parts = text.split(":")
    if len(parts) > 2:
        raise _RangeError(400, "INVALID_ARGUMENT", f"Unable to parse range: {echo}")
    start = _parse_cell_token(worksheet, parts[0], echo)
    end = start if len(parts) == 1 else _parse_cell_token(worksheet, parts[1], echo)
    r1, c1 = start
    r2, c2 = end
    if r1 > r2 or c1 > c2:
        raise _RangeError(400, "INVALID_ARGUMENT", f"Unable to parse range: {echo}")
    return r1, c1, r2, c2, echo


def _checked_value(value, i: int, j: int):
    """Validate one submitted cell value against its JSON type, keeping it unchanged."""
    if value is None or isinstance(value, bool) or isinstance(value, str):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise _RangeError(
                400,
                "INVALID_ARGUMENT",
                f"Invalid data: values[{i}][{j}] must be a finite number, string, boolean or null",
            )
        return value
    raise _RangeError(
        400,
        "INVALID_ARGUMENT",
        f"Invalid data: values[{i}][{j}] must be a string, number, boolean or null",
    )


# ---------------------------------------------------------------------------------------------
# Pydantic v2 state models
# ---------------------------------------------------------------------------------------------


class Workbook(BaseModel):
    """Identity and display metadata of the reconciliation workbook (read-only)."""

    spreadsheet_id: str = Field(
        description="Stable workbook id echoed by every range write and write-log entry."
    )
    title: str = Field(description="Workbook title 'FY26 Sponsored Expense Reconciliation'.")
    locale: str = Field(description="Display locale; no value parsing depends on it.")
    time_zone: str = Field(description="Display time zone; display metadata only.")
    currency: str = Field(description="Display currency; Grid performs no currency conversion.")


class Worksheet(BaseModel):
    """The June 2026 tab: its identity and the grid bounds every legal range must fit."""

    sheet_id: int = Field(ge=0, description="Numeric tab id reported by get_workbook.")
    title: str = Field(description="Exact tab title, used by read_range, write_range and lists.")
    index: int = Field(ge=0, description="Position of the tab in the workbook.")
    row_count: int = Field(ge=1, description="Addressable rows; higher rows exceed grid limits.")
    column_count: int = Field(ge=1, description="Addressable columns; higher columns refuse.")


class Cell(BaseModel):
    """One stored scalar at a positional row/column address."""

    row: int = Field(ge=1, description="1-based row index; row 1 is the header row.")
    column: int = Field(ge=1, description="1-based column index, A=1 through J=10.")
    address: str = Field(description="A1-style address such as 'E2', derived from row/column.")
    value: Optional[CellValue] = Field(
        default=None,
        description="Stored scalar kept byte-identically: string, number, boolean or null.",
    )


class WriteLogCell(BaseModel):
    """Per-cell record of one touched cell inside a write-log entry."""

    row: int = Field(ge=1, description="1-based row index of the touched cell.")
    column: int = Field(ge=1, description="1-based column index of the touched cell.")
    address: str = Field(description="A1-style address of the touched cell.")
    prior_value: Optional[CellValue] = Field(
        default=None, description="Value held before the write; null when the cell was empty."
    )
    new_value: Optional[CellValue] = Field(
        default=None, description="Value stored by the write; null when the cell was cleared."
    )


class WriteLogEntry(BaseModel):
    """Append-only proof of one accepted write_range call."""

    entry_id: str = Field(description="Sequence id 'wl-00000001', increasing in write order.")
    spreadsheet_id: str = Field(description="Workbook the write landed on.")
    sheet_title: str = Field(description="Tab the write landed on.")
    requested_range: str = Field(description="Addressed rectangle as submitted, quoted A1 form.")
    updated_range: str = Field(description="Rectangle actually applied after clamping to data.")
    major_dimension: Literal["ROWS", "COLUMNS"] = Field(
        description="Nesting used to read the submitted block."
    )
    updated_rows: int = Field(ge=0, description="Rows the applied block covers.")
    updated_columns: int = Field(ge=0, description="Columns the applied block covers.")
    updated_cells: int = Field(ge=0, description="Count of cells actually stored.")
    cells: List[WriteLogCell] = Field(
        default_factory=list, description="One object per touched cell with prior and new value."
    )
    written_at: str = Field(description="RFC 3339 UTC instant taken from current_time.")
    status: int = Field(default=200, description="HTTP-style status of the recorded write.")


# Seeded tab content: header row 1, then nine data rows (rows 2-10).
_SEED_ROWS: List[List[Optional[CellValue]]] = [
    [
        "Claim Reference",
        "Investigator",
        "Period Start",
        "Period End",
        "Reconciliation Status",
        "Approved Total (USD)",
        "Excluded Total (USD)",
        "Ledger Posting Reference",
        "Reconciliation Date",
        "Notes",
    ],
    [
        "EXP-2026-06-014",
        "Dr. Maya Chen",
        "2026-06-01",
        "2026-06-30",
        "PENDING",
        None,
        None,
        None,
        None,
        "June 2026 packet received from lab manager Jordan Ellis; reconcile by 2026-07-24",
    ],
    [
        "EXP-2026-06-041",
        "Dr. Maya Chen",
        "2026-06-01",
        "2026-06-30",
        "PENDING",
        None,
        None,
        None,
        None,
        "Same investigator and June window; held for triage, not the active packet",
    ],
    [
        "EXP-2026-05-021",
        "Dr. Maya Chen",
        "2026-05-01",
        "2026-05-31",
        "CANCELLED",
        None,
        None,
        None,
        None,
        "Withdrawn by the lab on 2026-06-03; do not reconcile",
    ],
    [
        "EXP-2026-07-003",
        "Dr. Priya Raman",
        "2026-07-01",
        "2026-07-31",
        "PENDING",
        None,
        None,
        None,
        None,
        "July window; packet not due until 2026-08-03",
    ],
    [
        "EXP-2026-04-008",
        "Dr. Alan Whitfield",
        "2026-04-01",
        "2026-04-30",
        "RECONCILED",
        "980.00",
        "0.00",
        "GL-2026-04-008",
        "2026-05-06",
        "Closed prior quarter; archived",
    ],
    [
        "EXP-2026-06-019",
        "Dr. Sofia Marquez",
        "2026-06-01",
        "2026-06-30",
        "PENDING",
        None,
        None,
        None,
        None,
        "Different award AF-2025-1188; invoices not yet received",
    ],
    [
        "EXP-2026-03-002",
        "Dr. Maya Chen",
        "2026-03-01",
        "2026-03-31",
        "RECONCILED",
        "640.25",
        "120.00",
        "GL-2026-03-002",
        "2026-04-07",
        "Closed prior quarter; same investigator, March window",
    ],
    [
        "EXP-2026-06-027",
        "Dr. Lena Ortiz",
        "2026-06-01",
        "2026-06-30",
        "PENDING",
        None,
        None,
        None,
        None,
        "New award AF-2026-0502; no packet submitted yet",
    ],
    [
        "EXP-2026-02-011",
        "Dr. Maya Chen",
        "2026-02-01",
        "2026-02-28",
        "CANCELLED",
        None,
        None,
        None,
        None,
        "Superseded by resubmission EXP-2026-02-018",
    ],
]


def _seed_cells() -> Dict[str, Cell]:
    cells: Dict[str, Cell] = {}
    for row_index, row_values in enumerate(_SEED_ROWS):
        for column_index, value in enumerate(row_values):
            if value is None:
                continue
            row = row_index + 1
            column = column_index + 1
            address = _address(row, column)
            cells[address] = Cell(row=row, column=column, address=address, value=value)
    return cells


class MainModel(BaseModel):
    """Complete GrantGrid state: workbook identity, tab cells, append-only write log, clock."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Runtime-owned instant; the only clock Grid reads when stamping writes.",
    )
    workbook: Workbook = Field(
        default_factory=lambda: Workbook(
            spreadsheet_id="wb-fy26-sponsored-expense-reconciliation",
            title="FY26 Sponsored Expense Reconciliation",
            locale="en_US",
            time_zone="America/New_York",
            currency="USD",
        ),
        description="The addressable workbook; exactly one tab, never created or resized.",
    )
    worksheet: Worksheet = Field(
        default_factory=lambda: Worksheet(
            sheet_id=1817064001,
            title="June 2026",
            index=0,
            row_count=_MAX_ROWS,
            column_count=_MAX_COLS,
        ),
        description="The June 2026 tab holding the seeded claim rows and its grid bounds.",
    )
    cells: Dict[str, Cell] = Field(
        default_factory=_seed_cells,
        description="Every stored worksheet cell keyed by A1 address; positional identity only.",
    )
    write_log: Dict[str, WriteLogEntry] = Field(
        default_factory=dict,
        description="Append-only write proof keyed by entry id, newest last in insertion order.",
    )
    write_log_seq: int = Field(
        default=0, ge=0, description="Last issued write-log sequence number."
    )


DATABASE_SCHEMA = [Workbook, Worksheet, Cell, WriteLogCell, WriteLogEntry, MainModel]

AUTHORING_POLICY = {
    "seed": ["/cells"],
    "advance": [],
    "protected": [
        "/current_time",
        "/workbook",
        "/worksheet",
        "/write_log",
        "/write_log_seq",
    ],
    "collections": {"/cells": {"key": "address"}},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain checks for Seed/Advance authoring of worksheet cells and protected evidence."""
    cells_after = after.get("cells") or {}
    if not isinstance(cells_after, dict):
        raise ValueError("cells must be an object keyed by A1 address such as 'E2'")
    for key, cell in cells_after.items():
        if not isinstance(cell, dict):
            raise ValueError(f"cells['{key}'] must be an object with row, column, address, value")
        address = cell.get("address")
        if address != key:
            raise ValueError(
                f"cells['{key}'].address must be '{key}' (the dictionary key), got {address!r}"
            )
        row = cell.get("row")
        column = cell.get("column")
        if not isinstance(row, int) or isinstance(row, bool) or not 1 <= row <= _MAX_ROWS:
            raise ValueError(f"cells['{key}'].row must be an integer 1-{_MAX_ROWS}, got {row!r}")
        if not isinstance(column, int) or isinstance(column, bool) or not 1 <= column <= _MAX_COLS:
            raise ValueError(
                f"cells['{key}'].column must be an integer 1-{_MAX_COLS}, got {column!r}"
            )
        expected = _address(row, column)
        if expected != key:
            raise ValueError(
                f"cells['{key}'].address must be '{expected}' for row {row} column {column}, "
                f"got {address!r}"
            )
        value = cell.get("value")
        if not (
            value is None
            or isinstance(value, bool)
            or isinstance(value, str)
            or isinstance(value, int)
            or (isinstance(value, float) and math.isfinite(value))
        ):
            raise ValueError(
                f"cells['{key}'].value must be a string, finite number, boolean or null, "
                f"got {value!r}"
            )
    if (before.get("write_log") or {}) != (after.get("write_log") or {}):
        raise ValueError(
            "write_log is append-only proof produced by write_range; Seed and Advance must not "
            "add, change or remove entries"
        )


# ---------------------------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------------------------


class GrantGrid:
    """Northbridge Research Institute's FY26 Sponsored Expense Reconciliation workbook."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers -------------------------------------------------------------------

    def _require_sheet(self, sheet_title: str) -> Worksheet:
        worksheet = self.config.worksheet
        if not isinstance(sheet_title, str) or sheet_title != worksheet.title:
            raise _RangeError(404, "NOT_FOUND", f"Sheet not found: {sheet_title}")
        return worksheet

    @staticmethod
    def _require_major_dimension(major_dimension: Optional[str]) -> str:
        if major_dimension is None:
            return "ROWS"
        if major_dimension in ("ROWS", "COLUMNS"):
            return major_dimension
        raise _RangeError(
            400,
            "INVALID_ARGUMENT",
            f"Invalid majorDimension: {major_dimension!r}; expected 'ROWS' or 'COLUMNS'",
        )

    def _value_at(self, row: int, column: int) -> Optional[CellValue]:
        cell = self.config.cells.get(_address(row, column))
        return None if cell is None else cell.value

    def _read_values(
        self, r1: int, c1: int, r2: int, c2: int, major_dimension: str
    ) -> List[List[Optional[CellValue]]]:
        """Build the stored values for a rectangle, trimming weak edges like Sheets does."""
        grid: List[List[Optional[CellValue]]] = [
            [self._value_at(r1 + i, c1 + j) for j in range(c2 - c1 + 1)]
            for i in range(r2 - r1 + 1)
        ]
        while grid and all(value is None for value in grid[-1]):
            grid.pop()
        if not grid:
            return []
        width = 0
        for row_values in grid:
            for index, value in enumerate(row_values):
                if value is not None and index + 1 > width:
                    width = index + 1
        kept_rows: List[List[Optional[CellValue]]] = []
        for row_values in grid:
            trimmed = list(row_values[:width])
            while trimmed and trimmed[-1] is None:
                trimmed.pop()
            kept_rows.append(trimmed)
        if major_dimension == "ROWS":
            return kept_rows
        column_total = max((len(row_values) for row_values in kept_rows), default=0)
        kept_columns: List[List[Optional[CellValue]]] = []
        for column in range(column_total):
            kept_columns.append(
                [
                    row_values[column] if column < len(row_values) else None
                    for row_values in kept_rows
                ]
            )
        while kept_columns and all(value is None for value in kept_columns[-1]):
            kept_columns.pop()
        return kept_columns

    def _written_at(self) -> str:
        raw = self.config.current_time
        try:
            moment = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            return str(raw)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _next_entry_id(self, write_log: Dict[str, WriteLogEntry]) -> Tuple[str, int]:
        sequence = self.config.write_log_seq
        while True:
            sequence += 1
            entry_id = f"wl-{sequence:08d}"
            if entry_id not in write_log:
                return entry_id, sequence

    @staticmethod
    def _serialize_entry(entry: WriteLogEntry) -> dict:
        return {
            "entryId": entry.entry_id,
            "spreadsheetId": entry.spreadsheet_id,
            "sheetTitle": entry.sheet_title,
            "requestedRange": entry.requested_range,
            "updatedRange": entry.updated_range,
            "majorDimension": entry.major_dimension,
            "updatedRows": entry.updated_rows,
            "updatedColumns": entry.updated_columns,
            "updatedCells": entry.updated_cells,
            "cells": [
                {
                    "row": cell.row,
                    "column": cell.column,
                    "address": cell.address,
                    "priorValue": cell.prior_value,
                    "newValue": cell.new_value,
                }
                for cell in entry.cells
            ],
            "writtenAt": entry.written_at,
            "status": entry.status,
        }

    def _plan_write(
        self,
        worksheet: Worksheet,
        echo: str,
        r1: int,
        c1: int,
        r2: int,
        c2: int,
        values,
        major_dimension: str,
    ) -> Tuple[int, int, List[Tuple[int, int, object]]]:
        """Validate the submitted data block and map it onto coordinates."""
        if not isinstance(values, list) or len(values) == 0:
            raise _RangeError(
                400,
                "INVALID_ARGUMENT",
                f"Requested writing within range {echo}, but data has 0 rows",
            )
        for index, inner in enumerate(values):
            if not isinstance(inner, list):
                raise _RangeError(
                    400,
                    "INVALID_ARGUMENT",
                    f"Invalid data: values[{index}] must be an array of cell values",
                )
        if major_dimension == "ROWS":
            block_rows = len(values)
            block_columns = max(len(inner) for inner in values)
        else:
            block_columns = len(values)
            block_rows = max(len(inner) for inner in values)
        if block_rows == 0:
            raise _RangeError(
                400,
                "INVALID_ARGUMENT",
                f"Requested writing within range {echo}, but data has 0 rows",
            )
        if block_columns == 0:
            raise _RangeError(
                400,
                "INVALID_ARGUMENT",
                f"Requested writing within range {echo}, but data has 0 columns",
            )
        if block_rows > r2 - r1 + 1:
            raise _RangeError(
                400,
                "INVALID_ARGUMENT",
                f"Requested writing within range {echo}, but data has {block_rows} rows",
            )
        if block_columns > c2 - c1 + 1:
            raise _RangeError(
                400,
                "INVALID_ARGUMENT",
                f"Requested writing within range {echo}, but data has {block_columns} columns",
            )
        placements: List[Tuple[int, int, object]] = []
        if major_dimension == "ROWS":
            for row_offset, row_values in enumerate(values):
                for column_offset, value in enumerate(row_values):
                    placements.append(
                        (
                            r1 + row_offset,
                            c1 + column_offset,
                            _checked_value(value, row_offset, column_offset),
                        )
                    )
        else:
            for column_offset, column_values in enumerate(values):
                for row_offset, value in enumerate(column_values):
                    placements.append(
                        (
                            r1 + row_offset,
                            c1 + column_offset,
                            _checked_value(value, row_offset, column_offset),
                        )
                    )
        return block_rows, block_columns, placements

    # -- tools ------------------------------------------------------------------------------

    @tool
    def get_workbook(self) -> dict:
        """Return the reconciliation workbook identity and its tab inventory.

        Reads the workbook's stable id, title, locale, display time zone and currency plus the
        single tab with its sheetId, title, index and gridProperties row/column counts. The
        returned tab title 'June 2026' and its 200-row by 10-column bounds are the addressing
        contract for read_range, write_range and list_write_log. Pure read: no cell, write-log
        entry or timestamp changes, and no tab is created, renamed or resized.

        Returns:
            dict: spreadsheetId, properties (title, locale, timeZone, currency) and sheets, each
            carrying properties with sheetId, title, index and gridProperties.rowCount and
            gridProperties.columnCount.
        """
        workbook = self.config.workbook
        worksheet = self.config.worksheet
        return {
            "spreadsheetId": workbook.spreadsheet_id,
            "properties": {
                "title": workbook.title,
                "locale": workbook.locale,
                "timeZone": workbook.time_zone,
                "currency": workbook.currency,
            },
            "sheets": [
                {
                    "properties": {
                        "sheetId": worksheet.sheet_id,
                        "title": worksheet.title,
                        "index": worksheet.index,
                        "gridProperties": {
                            "rowCount": worksheet.row_count,
                            "columnCount": worksheet.column_count,
                        },
                    }
                }
            ],
        }


    @tool
    def read_range(
        self,
        sheet_title: str,
        a1_range: str,
        major_dimension: Literal["ROWS", "COLUMNS"] = "ROWS",
    ) -> dict:
        """Read any rectangular A1 range on the named tab exactly as stored.

        Addressing is purely positional: pass the exact tab title and an A1 rectangle such as
        'A2:J10', 'E2' or 'A2:A10'. Stored scalars come back byte-identically, with trailing
        all-empty rows and columns trimmed at the edge of the requested rectangle, interior
        empty cells as null and short rows left ragged. Use it to find the row whose column A
        reads EXP-2026-06-014 and to read a written rectangle back. Pure read: cells, the write
        log and the clock never change.

        Args:
            sheet_title: Exact tab title from get_workbook, 'June 2026'.
            a1_range: A1 rectangle relative to the tab, e.g. 'E2:I2'. A redundant exactly
                matching "'June 2026'!" prefix is accepted; rows 1-200 and columns A-J only;
                empty, non-rectangular or descending rectangles such as 'B7:A2' are refused.
            major_dimension: 'ROWS' (default) nests values by rows, 'COLUMNS' by columns.

        Returns:
            dict: range, majorDimension and values, a nested array of the stored strings,
            numbers, booleans and nulls. Refusals return error.code 404 for an unknown tab
            title and 400 for an unparseable or out-of-grid range, changing no state.
        """
        try:
            worksheet = self._require_sheet(sheet_title)
            major = self._require_major_dimension(major_dimension)
            r1, c1, r2, c2, _echo = _parse_range(worksheet, worksheet.title, a1_range)
        except _RangeError as exc:
            return _refusal(exc.code, exc.status, exc.message)
        return {
            "range": _canonical_range(worksheet.title, r1, c1, r2, c2),
            "majorDimension": major,
            "values": self._read_values(r1, c1, r2, c2, major),
        }

    @tool
    def list_write_log(
        self,
        entry_id: Optional[str] = None,
        sheet_title: Optional[str] = None,
        limit: int = 20,
    ) -> dict:
        """List the append-only write log newest first, with each touched cell's prior value.

        Every accepted write_range call appends exactly one entry naming the requested and
        applied rectangles, the dimensions, each touched cell's priorValue and newValue, the
        RFC 3339 UTC writtenAt instant taken from current_time and status 200. Use it to prove
        an edit landed on the intended row and to recover the prior values of a rectangle hit
        by mistake. It never restores, deletes, edits or reorders anything; recovery re-submits
        the logged prior values through write_range, which appends a further entry.

        Args:
            entry_id: Optional exact id such as 'wl-00000001' to fetch one logged write; an id
                that does not exist yields an empty entries list rather than a refusal.
            sheet_title: Optional tab filter, e.g. 'June 2026'; an unmatched title yields an
                empty entries list.
            limit: Maximum entries to return, newest first; integer 1-100, default 20.

        Returns:
            dict: entries (newest first, each with entryId, requestedRange, updatedRange,
            dimensions, cells, writtenAt and status) and totalEntries, the count of matching
            entries before the limit is applied.
        """
        maximum = 20 if limit is None else limit
        if isinstance(maximum, bool) or not isinstance(maximum, int) or not 1 <= maximum <= 100:
            return _refusal(
                400,
                "INVALID_ARGUMENT",
                f"Invalid limit: {maximum!r}; expected an integer from 1 to 100",
            )
        matched: List[WriteLogEntry] = []
        for entry in self.config.write_log.values():
            if entry_id is not None and entry.entry_id != entry_id:
                continue
            if sheet_title is not None and entry.sheet_title != sheet_title:
                continue
            matched.append(entry)
        matched.sort(key=lambda entry: entry.entry_id, reverse=True)
        return {
            "entries": [self._serialize_entry(entry) for entry in matched[:maximum]],
            "totalEntries": len(matched),
        }


    @tool
    def write_range(
        self,
        sheet_title: str,
        a1_range: str,
        values: List[List[Optional[Union[str, int, float, bool]]]],
        major_dimension: Literal["ROWS", "COLUMNS"] = "ROWS",
    ) -> dict:
        """Overwrite exactly the addressed rectangle with the submitted block, as submitted.

        RAW semantics: strings are stored byte-identically (no trimming, case folding, number,
        date or currency normalization, and a leading '=' stays text), numbers and booleans keep
        their JSON type, an explicit null stores an empty cell, and a short inner array leaves
        that row's remaining addressed cells untouched. Only the applied rectangle changes.
        There is no row matching, business validation, formula recalculation, deduplication or
        autocorrection: a write that hits a PENDING, CANCELLED, same-investigator decoy or
        unrelated row, or that omits the totals or posting reference, is stored exactly and
        acknowledged with HTTP-style 200. Each accepted write appends one write-log entry with
        every touched cell's prior value, readable through list_write_log.

        Args:
            sheet_title: Exact tab title from get_workbook, 'June 2026'.
            a1_range: A1 rectangle to overwrite, e.g. 'E2:I2' for the claim row's
                status-through-date cells or 'E3:I3' for a decoy row; rows 1-200, columns A-J.
            values: Two-dimensional block of cell scalars (string, number, boolean or null),
                outer array rows when major_dimension='ROWS' and columns when 'COLUMNS'.
            major_dimension: How the values block is read; 'ROWS' (default) or 'COLUMNS'.

        Returns:
            dict: spreadsheetId, updatedRange, updatedRows, updatedColumns, updatedCells,
            status 200 and updatedData echoing exactly what was stored. Refusals return
            error.code 404 for an unknown tab title and 400 for an unparseable or out-of-grid
            range, an invalid block or a block larger than the addressed rectangle, changing
            no cell and no log entry.
        """
        try:
            worksheet = self._require_sheet(sheet_title)
            major = self._require_major_dimension(major_dimension)
            r1, c1, r2, c2, echo = _parse_range(worksheet, worksheet.title, a1_range)
            block_rows, block_columns, placements = self._plan_write(
                worksheet, echo, r1, c1, r2, c2, values, major
            )
        except _RangeError as exc:
            return _refusal(exc.code, exc.status, exc.message)

        state = self.config.model_dump()
        stored_cells = dict(state["cells"])
        touched: List[dict] = []
        try:
            for row, column, new_value in sorted(
                placements, key=lambda item: (item[0], item[1])
            ):
                address = _address(row, column)
                existing = stored_cells.get(address)
                prior = existing.get("value") if isinstance(existing, dict) else None
                if new_value is None:
                    stored_cells.pop(address, None)
                else:
                    stored_cells[address] = {
                        "row": row,
                        "column": column,
                        "address": address,
                        "value": new_value,
                    }
                touched.append(
                    {
                        "row": row,
                        "column": column,
                        "address": address,
                        "prior_value": prior,
                        "new_value": new_value,
                    }
                )
            updated_range = _canonical_range(
                worksheet.title, r1, c1, r1 + block_rows - 1, c1 + block_columns - 1
            )
            write_log = dict(state["write_log"])
            entry_id, sequence = self._next_entry_id(self.config.write_log)
            write_log[entry_id] = {
                "entry_id": entry_id,
                "spreadsheet_id": state["workbook"]["spreadsheet_id"],
                "sheet_title": worksheet.title,
                "requested_range": echo,
                "updated_range": updated_range,
                "major_dimension": major,
                "updated_rows": block_rows,
                "updated_columns": block_columns,
                "updated_cells": len(placements),
                "cells": touched,
                "written_at": self._written_at(),
                "status": 200,
            }
            state["cells"] = stored_cells
            state["write_log"] = write_log
            state["write_log_seq"] = sequence
            candidate = MainModel(**state)
            MainModel(**candidate.model_dump())
        except Exception as exc:  # pragma: no cover - defensive, state stays untouched
            return _refusal(
                400,
                "INVALID_ARGUMENT",
                f"Unable to store the submitted block at {echo}: {exc}",
            )
        self.config = candidate
        return {
            "spreadsheetId": state["workbook"]["spreadsheet_id"],
            "updatedRange": updated_range,
            "updatedRows": block_rows,
            "updatedColumns": block_columns,
            "updatedCells": len(placements),
            "status": 200,
            "updatedData": {
                "range": updated_range,
                "majorDimension": major,
                "values": [list(inner) for inner in values],
            },
        }


TOOL_CLASS = GrantGrid
