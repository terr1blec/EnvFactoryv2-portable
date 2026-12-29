"""CampaignGrid member: Fieldnote Media's Wren & Loom June 2026 attribution workbook.

A single two-dimensional workbook ('W&L Paid Media Returns 2026') with a Jun-2026
attribution block, an open Channel Summary block, a sealed May-2026 prior-period sheet,
protected header rectangles and an append-only write log. All state lives in
``CampaignGridState`` and is reached through the public tools only.
"""

from __future__ import annotations

import math
import re
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Shared constants
# ---------------------------------------------------------------------------

CellValue = Union[str, int, float, bool]

SPREADSHEET_ID = "WL-PM-RETURNS-2026"
WORKBOOK_TITLE = "W&L Paid Media Returns 2026"
WORKBOOK_LOCALE = "en_US"
WORKBOOK_TIME_ZONE = "America/New_York"
OPENING_TIME = "2026-07-20T14:00:00+00:00"

JUN = "Jun-2026"
MAY = "May-2026"

ROW_COUNT = 200
COLUMN_COUNT = 12
FROZEN_ROW_COUNT = 1

ATTRIBUTION_HEADER: List[CellValue] = [
    "ad_group_key",
    "ad_group_name",
    "channel_code",
    "client_code",
    "campaign_code",
    "attributed_revenue",
    "attribution_status",
]

SUMMARY_HEADER: List[CellValue] = [
    "channel_code",
    "eligible_group_count",
    "total_spend",
    "total_revenue",
    "return_ratio",
    "cap",
    "cap_variance",
    "return_status",
]

SUMMARY_CHANNELS: List[str] = ["META", "GOOG", "TIKT"]
SUMMARY_FIRST_ROW = 15

_A1_CELL_RE = re.compile(r"^([A-Z]+)([1-9][0-9]*)$")


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class GridError(Exception):
    """A refused workbook request carrying an HTTP-style code and field name."""

    def __init__(self, code: int, message: str, field: str):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _error_response(exc: GridError) -> dict:
    return {"error": {"code": exc.code, "message": exc.message, "field": exc.field}}


# ---------------------------------------------------------------------------
# A1 helpers
# ---------------------------------------------------------------------------


def _index_to_col(index: int) -> str:
    letters = ""
    while index > 0:
        index, remainder = divmod(index - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def _col_to_index(letters: str) -> int:
    index = 0
    for char in letters:
        index = index * 26 + (ord(char) - 64)
    return index


def _coords_to_a1(row: int, col: int) -> str:
    return f"{_index_to_col(col)}{row}"


def _a1_to_coords(a1: str) -> Optional[Tuple[int, int]]:
    if not isinstance(a1, str):
        return None
    match = _A1_CELL_RE.match(a1.strip().upper())
    if match is None:
        return None
    return int(match.group(2)), _col_to_index(match.group(1))


def _echo_range(sheet_title: str, r1: int, c1: int, r2: int, c2: int) -> str:
    start = _coords_to_a1(r1, c1)
    end = _coords_to_a1(r2, c2)
    body = start if start == end else f"{start}:{end}"
    return f"'{sheet_title}'!{body}"


def _pad_row(row: List[CellValue], width: int) -> List[CellValue]:
    padded: List[CellValue] = list(row)
    while len(padded) < width:
        padded.append("")
    return padded


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class Workbook(BaseModel):
    spreadsheet_id: str = Field(description="Local stable workbook reference.")
    title: str = Field(description="Workbook title.")
    locale: str = Field(description="Spreadsheet locale; no locale coercion is applied.")
    time_zone: str = Field(description="Spreadsheet time zone used for worksheet times.")


class GridProperties(BaseModel):
    row_count: int = Field(description="Legal row bound of the sheet grid.")
    column_count: int = Field(description="Legal column bound of the sheet grid.")
    frozen_row_count: int = Field(default=0, description="Rows frozen at the top of the grid.")


class ProtectedRange(BaseModel):
    protected_range_id: int = Field(description="Protected range identity.")
    sheet_id: int = Field(description="Numeric identity of the sheet owning the range.")
    start_row_index: int = Field(description="0-based inclusive first row.")
    end_row_index: int = Field(description="0-based exclusive end row.")
    start_column_index: int = Field(description="0-based inclusive first column.")
    end_column_index: int = Field(description="0-based exclusive end column.")
    warning_only: bool = Field(default=False, description="Always false: edits are refused.")
    description: str = Field(description="Human label of the protected rectangle.")


class Sheet(BaseModel):
    sheet_id: int = Field(description="Numeric sheet identity.")
    title: str = Field(description="Sheet title, the only name that resolves in an A1 range.")
    index: int = Field(description="Position in the workbook.")
    sheet_type: Literal["GRID"] = Field(default="GRID", description="Always GRID.")
    grid_properties: GridProperties = Field(description="Grid bounds of the sheet.")
    protected_ranges: List[ProtectedRange] = Field(
        default_factory=list, description="Rectangles that refuse writes and clears."
    )
    sealed: bool = Field(default=False, description="Sealed sheets read normally and refuse all writes.")


class Cell(BaseModel):
    sheet_title: Literal["Jun-2026", "May-2026"] = Field(description="Sheet the cell belongs to.")
    a1: str = Field(description="A1 address of the single cell.")
    value: CellValue = Field(description="Stored JSON scalar, exactly as persisted.")


class WriteLogEntry(BaseModel):
    seq: int = Field(description="Monotonic sequence of the accepted mutation.")
    occurred_at: str = Field(description="Simulated time the mutation was accepted.")
    sheet_title: Literal["Jun-2026", "May-2026"] = Field(description="Sheet the mutation targeted.")
    a1_range: str = Field(description="Rectangle addressed by the mutation.")
    operation: Literal["WRITE", "CLEAR"] = Field(description="WRITE or CLEAR.")
    values: List[List[CellValue]] = Field(description="Values persisted after the operation.")
    previous_values: List[List[CellValue]] = Field(description="Values the rectangle held before.")
    updated_rows: int = Field(description="Rows covered by the mutation.")
    updated_columns: int = Field(description="Columns covered by the mutation.")
    updated_cells: int = Field(description="Cells overwritten or blanked.")


# ---------------------------------------------------------------------------
# Opening fixtures
# ---------------------------------------------------------------------------

_JUN_ATTRIBUTION_ROWS: List[List[CellValue]] = [
    ["AG-2606-101", "Summer Refresh | Prospecting", "META", "WL-01", "CMP-SR26", 18240.55, "FINAL"],
    ["AG-2606-102", "Summer Refresh | Retargeting", "META", "WL-01", "CMP-SR26", 9118.40, "FINAL"],
    ["AG-2606-103", "Summer Refresh | Brand Search", "GOOG", "WL-01", "CMP-SR26", 26415.00, "FINAL"],
    ["AG-2606-104", "Summer Refresh | Nonbrand Search", "GOOG", "WL-01", "CMP-SR26", 21790.25, "FINAL"],
    ["AG-2606-105", "Summer Refresh | Short Video A", "TIKT", "WL-01", "CMP-SR26", 7450.00, "FINAL"],
    ["AG-2606-106", "Summer Refresh | Short Video B", "TIKT", "WL-01", "CMP-SR26", 6320.75, "FINAL"],
    ["AG-2606-107", "Summer Refresh | Shopping Test", "GOOG", "WL-01", "CMP-SR26", 4102.30, "PENDING"],
    ["AG-2606-108", "Summer Refresh | Prospecting", "META", "WL-01", "CMP-SR26", 880.10, "CANCELLED"],
    ["AG-2606-109", "Summer Refresh | Brand Search", "GOOG", "HV-02", "CMP-HV26", 15330.00, "FINAL"],
    ["AG-2606-110", "Summer Refresh | Creator Collab", "TIKT", "WL-01", "CMP-SR26", "", "PENDING"],
]

_MAY_ATTRIBUTION_ROWS: List[List[CellValue]] = [
    ["AG-2605-101", "Summer Refresh | Prospecting", "META", "WL-01", "CMP-SR26", 16100.00, "FINAL"],
    ["AG-2605-102", "Summer Refresh | Retargeting", "META", "WL-01", "CMP-SR26", 8420.50, "FINAL"],
    ["AG-2605-103", "Summer Refresh | Brand Search", "GOOG", "WL-01", "CMP-SR26", 23980.00, "FINAL"],
    ["AG-2605-104", "Summer Refresh | Nonbrand Search", "GOOG", "WL-01", "CMP-SR26", 19540.75, "FINAL"],
    ["AG-2605-105", "Summer Refresh | Short Video A", "TIKT", "WL-01", "CMP-SR26", 6100.00, "FINAL"],
    ["AG-2605-106", "Summer Refresh | Shopping Test", "GOOG", "WL-01", "CMP-SR26", 3200.00, "PENDING"],
    ["AG-2605-107", "Summer Refresh | Prospecting", "META", "HV-02", "CMP-HV26", 14200.00, "FINAL"],
]

_MAY_SUMMARY_ROWS: List[List[CellValue]] = [
    ["META", 2, 21400.00, 24520.50, 1.15, 25000.00, 3600.00, "FINAL"],
    ["GOOG", 2, 48000.00, 43520.75, 0.91, 45000.00, -3000.00, "FINAL_OVER_CAP"],
    ["TIKT", 1, 7500.00, 6100.00, 0.81, 9000.00, 1500.00, "FINAL"],
]


def _default_workbook() -> Workbook:
    return Workbook(
        spreadsheet_id=SPREADSHEET_ID,
        title=WORKBOOK_TITLE,
        locale=WORKBOOK_LOCALE,
        time_zone=WORKBOOK_TIME_ZONE,
    )


def _sheet_protections(sheet_id: int, base_id: int) -> List[ProtectedRange]:
    return [
        ProtectedRange(
            protected_range_id=base_id,
            sheet_id=sheet_id,
            start_row_index=0,
            end_row_index=1,
            start_column_index=0,
            end_column_index=7,
            warning_only=False,
            description="Attribution header",
        ),
        ProtectedRange(
            protected_range_id=base_id + 1,
            sheet_id=sheet_id,
            start_row_index=13,
            end_row_index=14,
            start_column_index=0,
            end_column_index=8,
            warning_only=False,
            description="Channel Summary header",
        ),
    ]


def _default_sheets() -> Dict[str, Sheet]:
    jun = Sheet(
        sheet_id=0,
        title=JUN,
        index=0,
        sheet_type="GRID",
        grid_properties=GridProperties(
            row_count=ROW_COUNT, column_count=COLUMN_COUNT, frozen_row_count=FROZEN_ROW_COUNT
        ),
        protected_ranges=_sheet_protections(0, 101),
        sealed=False,
    )
    may = Sheet(
        sheet_id=1,
        title=MAY,
        index=1,
        sheet_type="GRID",
        grid_properties=GridProperties(
            row_count=ROW_COUNT, column_count=COLUMN_COUNT, frozen_row_count=FROZEN_ROW_COUNT
        ),
        protected_ranges=_sheet_protections(1, 201),
        sealed=True,
    )
    return {JUN: jun, MAY: may}


def _default_cells() -> Dict[str, Cell]:
    cells: Dict[str, Cell] = {}

    def put(sheet_title: str, a1: str, value: CellValue) -> None:
        if isinstance(value, str) and value == "":
            return
        cells[f"{sheet_title}!{a1}"] = Cell(sheet_title=sheet_title, a1=a1, value=value)

    def put_row(sheet_title: str, row: int, values: List[CellValue]) -> None:
        for offset, value in enumerate(values):
            put(sheet_title, _coords_to_a1(row, offset + 1), value)

    put_row(JUN, 1, ATTRIBUTION_HEADER)
    for offset, row_values in enumerate(_JUN_ATTRIBUTION_ROWS):
        put_row(JUN, 2 + offset, row_values)
    put_row(JUN, 14, SUMMARY_HEADER)
    for offset, channel in enumerate(SUMMARY_CHANNELS):
        put(JUN, _coords_to_a1(SUMMARY_FIRST_ROW + offset, 1), channel)

    put_row(MAY, 1, ATTRIBUTION_HEADER)
    for offset, row_values in enumerate(_MAY_ATTRIBUTION_ROWS):
        put_row(MAY, 2 + offset, row_values)
    put_row(MAY, 14, SUMMARY_HEADER)
    for offset, row_values in enumerate(_MAY_SUMMARY_ROWS):
        put_row(MAY, SUMMARY_FIRST_ROW + offset, row_values)

    return cells


class CampaignGridState(BaseModel):
    workbook: Workbook = Field(default_factory=_default_workbook, description="The single workbook.")
    sheets: Dict[str, Sheet] = Field(default_factory=_default_sheets, description="Sheets by title.")
    cells: Dict[str, Cell] = Field(
        default_factory=_default_cells, description="Stored non-empty cells keyed by '<sheet>!<A1>'."
    )
    write_log: List[WriteLogEntry] = Field(
        default_factory=list, description="Append-only log of accepted writes and clears."
    )
    current_time: str = Field(default=OPENING_TIME, description="Simulated clock of the workbook.")


# ---------------------------------------------------------------------------
# Authoring policy hook
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/workbook", "/sheets", "/cells"],
    "advance": [],
    "protected": ["/current_time", "/write_log"],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authors: cell addressing, bounds, log append-only."""

    sheets = after.get("sheets") or {}
    cells = after.get("cells") or {}

    for key in sorted(cells):
        cell = cells[key]
        if not isinstance(cell, dict):
            raise ValueError(f"Cell {key!r} must be an object with sheet_title, a1 and value.")
        sheet_title = cell.get("sheet_title")
        a1 = cell.get("a1")
        value = cell.get("value")
        if sheet_title not in (JUN, MAY):
            raise ValueError(
                f"Cell {key!r} has sheet_title {sheet_title!r}; accepted values are {JUN!r} and {MAY!r}."
            )
        sheet = sheets.get(sheet_title)
        if not isinstance(sheet, dict):
            raise ValueError(f"Cell {key!r} names sheet {sheet_title!r}, which is not declared in sheets.")
        if not isinstance(a1, str) or key != f"{sheet_title}!{a1}":
            raise ValueError(
                f"Cell key {key!r} must equal '{sheet_title}!<a1>' built from the cell's own a1 field {a1!r}."
            )
        coords = _a1_to_coords(a1)
        if coords is None:
            raise ValueError(f"Cell {key!r} has a1 {a1!r}; expected a column letter and row number such as B15.")
        grid = sheet.get("grid_properties") or {}
        row_bound = int(grid.get("row_count") or 0)
        column_bound = int(grid.get("column_count") or 0)
        if coords[0] > row_bound or coords[1] > column_bound:
            raise ValueError(
                f"Cell {key!r} at {a1!r} is outside the {row_bound}x{column_bound} grid of sheet {sheet_title!r}."
            )
        if isinstance(value, bool):
            continue
        if isinstance(value, (int, float)):
            if isinstance(value, float) and not math.isfinite(value):
                raise ValueError(f"Cell {key!r} value must be finite; got {value!r}.")
            continue
        if isinstance(value, str):
            continue
        raise ValueError(f"Cell {key!r} value must be a string, finite number or boolean; got {value!r}.")

    before_log = before.get("write_log") or []
    after_log = after.get("write_log") or []
    if len(after_log) < len(before_log) or after_log[: len(before_log)] != before_log:
        raise ValueError(
            "write_log is append-only: existing entries must be preserved unchanged and entries may only be added."
        )

    before_sheets = before.get("sheets") or {}
    for title in sorted(before_sheets):
        if sheets.get(title) != before_sheets[title]:
            raise ValueError(
                f"Sheet {title!r} definition (grid bounds, protected ranges, sealed flag) is immutable; restore it unchanged."
            )

    if mode == "advance":
        before_cells = before.get("cells") or {}
        for key in sorted(before_cells):
            if key.startswith(f"{MAY}!"):
                if cells.get(key) != before_cells[key]:
                    previous = before_cells[key].get("value")
                    raise ValueError(
                        f"Sheet {MAY!r} is sealed prior-period output; cell {key!r} must stay {previous!r}."
                    )


def _serialize_entry(entry: WriteLogEntry) -> dict:
    return {
        "seq": entry.seq,
        "occurred_at": entry.occurred_at,
        "sheet_title": entry.sheet_title,
        "a1_range": entry.a1_range,
        "operation": entry.operation,
        "values": [list(row) for row in entry.values],
        "previous_values": [list(row) for row in entry.previous_values],
        "updated_rows": entry.updated_rows,
        "updated_columns": entry.updated_columns,
        "updated_cells": entry.updated_cells,
    }


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class CampaignGrid:
    """The Wren & Loom June 2026 attribution workbook."""

    def __init__(self, config: dict):
        self.config = CampaignGridState(**config)

    # -- private helpers ---------------------------------------------------

    def _parse_range(self, raw: object, default_sheet: object) -> Tuple[Sheet, int, int, int, int]:
        if not isinstance(raw, str):
            raise GridError(400, "Unable to parse range: expected an A1 range string.", "range")
        text = raw.strip()
        if not text:
            raise GridError(400, f"Unable to parse range: {raw}", "range")

        sheet_title: Optional[str] = None
        body = text
        if text.startswith("'"):
            chars: List[str] = []
            pos = 1
            closed = False
            while pos < len(text):
                char = text[pos]
                if char == "'":
                    if pos + 1 < len(text) and text[pos + 1] == "'":
                        chars.append("'")
                        pos += 2
                        continue
                    pos += 1
                    closed = True
                    break
                chars.append(char)
                pos += 1
            if not closed or pos >= len(text) or text[pos] != "!":
                raise GridError(400, f"Unable to parse range: {raw}", "range")
            sheet_title = "".join(chars)
            body = text[pos + 1:].strip()
        elif "!" in text:
            head, _, tail = text.partition("!")
            sheet_title = head.strip()
            body = tail.strip()

        if sheet_title is not None:
            sheet = self.config.sheets.get(sheet_title)
            if sheet is None:
                raise GridError(
                    400,
                    f"Unable to parse range: unknown sheet title {sheet_title!r} in {raw!r}. "
                    f"Known titles are {JUN!r} and {MAY!r}.",
                    "range",
                )
        else:
            if not isinstance(default_sheet, str) or default_sheet not in self.config.sheets:
                raise GridError(
                    400,
                    f"Unknown sheet title {default_sheet!r}; accepted values are {JUN!r} and {MAY!r}.",
                    "sheet_title",
                )
            sheet = self.config.sheets[default_sheet]

        parts = body.split(":")
        if len(parts) == 1:
            first = last = parts[0].strip()
        elif len(parts) == 2:
            first = parts[0].strip()
            last = parts[1].strip()
        else:
            raise GridError(400, f"Unable to parse range: {raw}", "range")

        start = _a1_to_coords(first)
        end = _a1_to_coords(last)
        if start is None or end is None:
            raise GridError(400, f"Unable to parse range: {raw}", "range")
        r1, c1 = start
        r2, c2 = end
        if r2 < r1 or c2 < c1:
            raise GridError(
                400,
                f"Unable to parse range: reversed corners in {raw!r}; give the top-left cell first.",
                "range",
            )
        grid = sheet.grid_properties
        if r2 > grid.row_count or c2 > grid.column_count:
            raise GridError(
                400,
                f"Range {raw!r} is outside the {grid.row_count}x{grid.column_count} grid of sheet {sheet.title!r}.",
                "range",
            )
        return sheet, r1, c1, r2, c2

    def _read_rect(self, state: CampaignGridState, sheet_title: str, r1: int, c1: int, r2: int, c2: int) -> List[List[CellValue]]:
        values: List[List[CellValue]] = []
        for row in range(r1, r2 + 1):
            line: List[CellValue] = []
            for col in range(c1, c2 + 1):
                cell = state.cells.get(f"{sheet_title}!{_coords_to_a1(row, col)}")
                line.append("" if cell is None else cell.value)
            values.append(line)
        return values

    def _store_cell(self, state: CampaignGridState, sheet_title: str, row: int, col: int, value: CellValue) -> None:
        a1 = _coords_to_a1(row, col)
        key = f"{sheet_title}!{a1}"
        if isinstance(value, str) and value == "":
            state.cells.pop(key, None)
            return
        state.cells[key] = Cell(sheet_title=sheet_title, a1=a1, value=value)

    def _require_writable(self, sheet: Sheet, r1: int, c1: int, r2: int, c2: int) -> None:
        if sheet.sealed:
            raise GridError(
                403,
                f"Sheet {sheet.title!r} is sealed prior-period output: reads are allowed, writes and clears are not.",
                "range",
            )
        for protected in sheet.protected_ranges:
            rows_overlap = r1 <= protected.end_row_index and (protected.start_row_index + 1) <= r2
            cols_overlap = c1 <= protected.end_column_index and (protected.start_column_index + 1) <= c2
            if rows_overlap and cols_overlap:
                raise GridError(
                    403,
                    "You are trying to edit a protected cell or object. Please contact the spreadsheet owner "
                    "to remove protection if you need to edit.",
                    "range",
                )

    def _validate_values(self, values: object, max_rows: int, max_columns: int) -> Tuple[int, int]:
        if not isinstance(values, list):
            raise GridError(
                400,
                "'values' must be a 2-D array of JSON scalars (string, number or boolean).",
                "values",
            )
        if not values:
            raise GridError(400, "'values' must contain at least one row.", "values")
        if len(values) > max_rows:
            raise GridError(
                400,
                f"'values' has {len(values)} rows but the addressed range has only {max_rows}.",
                "values",
            )
        width = 0
        for row in values:
            if not isinstance(row, list):
                raise GridError(400, "Each row of 'values' must be an array of cell values.", "values")
            width = max(width, len(row))
            for value in row:
                if value is None:
                    raise GridError(
                        400,
                        "Cell values must be a string, number or boolean; null is not accepted. "
                        'Use "" for a deliberately blank cell.',
                        "values",
                    )
                if isinstance(value, bool) or isinstance(value, str):
                    continue
                if isinstance(value, int):
                    continue
                if isinstance(value, float):
                    if not math.isfinite(value):
                        raise GridError(400, "Cell numbers must be finite.", "values")
                    continue
                raise GridError(
                    400,
                    "Cell values must be a string, number or boolean; nested arrays and objects are not accepted.",
                    "values",
                )
        if width > max_columns:
            raise GridError(
                400,
                f"'values' is {width} columns wide but the addressed range has only {max_columns}.",
                "values",
            )
        if width == 0:
            raise GridError(400, "'values' must contain at least one cell value.", "values")
        return len(values), width

    def _next_seq(self, state: CampaignGridState) -> int:
        highest = 0
        for entry in state.write_log:
            if entry.seq > highest:
                highest = entry.seq
        return highest + 1

    # --- public tools -----------------------------------------------------

    @tool
    def get_workbook(self) -> dict:
        """Describe the workbook, its sheets, legal A1 bounds, protected ranges and sealed flags.

        Args:
            None.

        Returns:
            The workbook's spreadsheetId and properties (title, locale, timeZone) plus each sheet's
            properties, 0-based half-open protectedRanges and sealed flag. Use the reported
            rowCount/columnCount as the legal A1 bounds and avoid the protected or sealed rectangles.
        """
        workbook = self.config.workbook
        sheets: List[dict] = []
        for sheet in sorted(self.config.sheets.values(), key=lambda item: item.index):
            protected: List[dict] = []
            for item in sheet.protected_ranges:
                protected.append(
                    {
                        "protectedRangeId": item.protected_range_id,
                        "range": {
                            "sheetId": item.sheet_id,
                            "startRowIndex": item.start_row_index,
                            "endRowIndex": item.end_row_index,
                            "startColumnIndex": item.start_column_index,
                            "endColumnIndex": item.end_column_index,
                        },
                        "warningOnly": item.warning_only,
                        "description": item.description,
                    }
                )
            grid = sheet.grid_properties
            sheets.append(
                {
                    "properties": {
                        "sheetId": sheet.sheet_id,
                        "title": sheet.title,
                        "index": sheet.index,
                        "sheetType": sheet.sheet_type,
                        "gridProperties": {
                            "rowCount": grid.row_count,
                            "columnCount": grid.column_count,
                            "frozenRowCount": grid.frozen_row_count,
                        },
                    },
                    "protectedRanges": protected,
                    "sealed": sheet.sealed,
                }
            )
        return {
            "spreadsheetId": workbook.spreadsheet_id,
            "properties": {
                "title": workbook.title,
                "locale": workbook.locale,
                "timeZone": workbook.time_zone,
            },
            "sheets": sheets,
        }

    @tool
    def read_range(self, range: str, sheet_title: str = JUN) -> dict:
        """Read an in-bounds rectangular A1 range from Jun-2026 or the sealed May-2026 sheet.

        Args:
            range: A1 range such as 'Jun-2026'!A1:G11, 'May-2026'!A15:H17 or a bare B15:H15; a single
                cell may be given alone. Reversed corners, an unknown sheet title and out-of-bounds
                rectangles are refused.
            sheet_title: Sheet used when range carries no title prefix; 'Jun-2026' (default) or
                'May-2026'. Ignored when range already names a sheet.

        Returns:
            A ValueRange with the echoed range, majorDimension ROWS and one value per cell of the
            rectangle: stored scalars exactly as persisted and "" for a blank cell, so 0 stays the
            number 0 and an unwritten cell stays "". No filtering, joining or computation is applied.
        """
        try:
            sheet, r1, c1, r2, c2 = self._parse_range(range, sheet_title)
        except GridError as exc:
            return _error_response(exc)
        values = self._read_rect(self.config, sheet.title, r1, c1, r2, c2)
        return {
            "spreadsheetId": self.config.workbook.spreadsheet_id,
            "range": _echo_range(sheet.title, r1, c1, r2, c2),
            "majorDimension": "ROWS",
            "values": values,
        }

    @tool
    def read_write_log(
        self,
        sheet_title: Optional[str] = None,
        limit: int = 50,
        order: Literal["NEWEST_FIRST", "OLDEST_FIRST"] = "NEWEST_FIRST",
    ) -> dict:
        """List the append-only write log proving which cells each accepted write or clear persisted.

        Args:
            sheet_title: Return only entries for this sheet, 'Jun-2026' or 'May-2026'; omit for all
                sheets.
            limit: Maximum entries returned, an integer from 1 to 200 (default 50).
            order: NEWEST_FIRST (default) or OLDEST_FIRST, sequenced by seq.

        Returns:
            The selected entries with seq, occurred_at, sheet_title, a1_range, operation, values,
            previous_values and updated_rows/columns/cells, plus order and returned. Entries are never
            edited or removed, so a mispost, its clear and its rewrite stay three readable entries.
        """
        if isinstance(limit, bool) or not isinstance(limit, int):
            return _error_response(
                GridError(400, "Invalid value for limit: must be an integer between 1 and 200.", "limit")
            )
        if limit < 1 or limit > 200:
            return _error_response(
                GridError(400, "Invalid value for limit: must be between 1 and 200.", "limit")
            )
        if order not in ("NEWEST_FIRST", "OLDEST_FIRST"):
            return _error_response(
                GridError(400, "Invalid value for order: use NEWEST_FIRST or OLDEST_FIRST.", "order")
            )
        if sheet_title is not None:
            if not isinstance(sheet_title, str) or sheet_title not in self.config.sheets:
                return _error_response(
                    GridError(
                        400,
                        f"Unknown sheet title {sheet_title!r}; accepted values are {JUN!r} and {MAY!r}.",
                        "sheet_title",
                    )
                )
        entries = [
            entry
            for entry in self.config.write_log
            if sheet_title is None or entry.sheet_title == sheet_title
        ]
        entries.sort(key=lambda entry: entry.seq, reverse=(order == "NEWEST_FIRST"))
        selected = entries[:limit]
        return {
            "entries": [_serialize_entry(entry) for entry in selected],
            "order": order,
            "returned": len(selected),
        }

    @tool
    def write_range(
        self,
        range: str,
        values: List[List[Union[str, int, float, bool]]],
        sheet_title: str = JUN,
    ) -> dict:
        """Write a rectangular A1 range on Jun-2026 verbatim, accepting any syntactically valid payload.

        Args:
            range: A1 rectangle to write such as B15:H15 or 'Jun-2026'!B16:H16; both corners must sit
                inside the sheet grid and outside protected rectangles.
            values: 2-D array of JSON scalars (string, number or boolean; "" for a deliberately blank
                cell); outer array is rows, inner arrays columns. Rows may be ragged (padded with "")
                and may cover fewer rows than the range, but must not be taller or wider than it;
                null, nested arrays and non-finite numbers are refused.
            sheet_title: Sheet used when range carries no title prefix; only 'Jun-2026' is writable
                because 'May-2026' is sealed. Ignored when range already names a sheet.

        Returns:
            The persisted updatedRange, updatedRows, updatedColumns, updatedCells, the appended
            write-log seq and status 200. Values land in the addressed cells unchanged - including a
            wrong channel row or a string in a numeric column - so verify placement with read_range
            and read_write_log.
        """
        try:
            sheet, r1, c1, r2, c2 = self._parse_range(range, sheet_title)
            rows, columns = self._validate_values(values, r2 - r1 + 1, c2 - c1 + 1)
            last_row = r1 + rows - 1
            last_col = c1 + columns - 1
            self._require_writable(sheet, r1, c1, last_row, last_col)
            candidate = CampaignGridState(**self.config.model_dump())
            previous = self._read_rect(candidate, sheet.title, r1, c1, last_row, last_col)
            persisted: List[List[CellValue]] = []
            for row_offset, source_row in enumerate(values):
                stored_row: List[CellValue] = []
                for col_offset, cell_value in enumerate(_pad_row(source_row, columns)):
                    stored_row.append(cell_value)
                    self._store_cell(candidate, sheet.title, r1 + row_offset, c1 + col_offset, cell_value)
                persisted.append(stored_row)
            entry = WriteLogEntry(
                seq=self._next_seq(candidate),
                occurred_at=candidate.current_time,
                sheet_title=sheet.title,
                a1_range=_echo_range(sheet.title, r1, c1, last_row, last_col),
                operation="WRITE",
                values=persisted,
                previous_values=previous,
                updated_rows=rows,
                updated_columns=columns,
                updated_cells=rows * columns,
            )
            candidate.write_log.append(entry)
            candidate = CampaignGridState(**candidate.model_dump())
            self.config = candidate
        except GridError as exc:
            return _error_response(exc)
        return {
            "spreadsheetId": self.config.workbook.spreadsheet_id,
            "updatedRange": entry.a1_range,
            "updatedRows": entry.updated_rows,
            "updatedColumns": entry.updated_columns,
            "updatedCells": entry.updated_cells,
            "seq": entry.seq,
            "status": 200,
        }

    @tool
    def clear_range(self, range: str, sheet_title: str = JUN) -> dict:
        """Blank a rectangular A1 range on Jun-2026, the only correction path for a misplaced write.

        Args:
            range: A1 rectangle to clear such as B16:H16 or 'Jun-2026'!B16:H16; both corners must sit
                inside the sheet grid and outside protected rectangles.
            sheet_title: Sheet used when range carries no title prefix; only 'Jun-2026' is writable
                because 'May-2026' is sealed. Ignored when range already names a sheet.

        Returns:
            The clearedRange, the appended write-log seq and status 200. Every cell in the rectangle
            becomes "", the CLEAR entry keeps the figures it replaced, and a refused clear persisting
            nothing adds no entry. Clearing an already-blank rectangle is accepted and logged.
        """
        try:
            sheet, r1, c1, r2, c2 = self._parse_range(range, sheet_title)
            self._require_writable(sheet, r1, c1, r2, c2)
            candidate = CampaignGridState(**self.config.model_dump())
            previous = self._read_rect(candidate, sheet.title, r1, c1, r2, c2)
            cleared: List[List[CellValue]] = []
            for row_offset, stored_row in enumerate(previous):
                blank_row: List[CellValue] = []
                for col_offset, _discarded in enumerate(stored_row):
                    blank_row.append("")
                    self._store_cell(candidate, sheet.title, r1 + row_offset, c1 + col_offset, "")
                cleared.append(blank_row)
            entry = WriteLogEntry(
                seq=self._next_seq(candidate),
                occurred_at=candidate.current_time,
                sheet_title=sheet.title,
                a1_range=_echo_range(sheet.title, r1, c1, r2, c2),
                operation="CLEAR",
                values=cleared,
                previous_values=previous,
                updated_rows=r2 - r1 + 1,
                updated_columns=c2 - c1 + 1,
                updated_cells=(r2 - r1 + 1) * (c2 - c1 + 1),
            )
            candidate.write_log.append(entry)
            candidate = CampaignGridState(**candidate.model_dump())
            self.config = candidate
        except GridError as exc:
            return _error_response(exc)
        return {
            "spreadsheetId": self.config.workbook.spreadsheet_id,
            "clearedRange": entry.a1_range,
            "seq": entry.seq,
            "status": 200,
        }


DATABASE_SCHEMA = [
    Workbook,
    GridProperties,
    ProtectedRange,
    Sheet,
    Cell,
    WriteLogEntry,
    CampaignGridState,
]

TOOL_CLASS = CampaignGrid
