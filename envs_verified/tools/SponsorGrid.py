"""SponsorGrid — Twin Forks Summit 2026 sponsor fulfillment workbook.

A two-dimensional timetable workbook: arbitrary A1 rectangle reads and raw writes,
verbatim persistence, and an append-only write log with prior values.  Nothing in
SponsorGrid validates sponsor identity, contract eligibility, revisions or peer
references: an accepted write proves persistence only.
"""

from __future__ import annotations

import math
import re
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

CellValue = Union[bool, int, float, str]
GridMatrix = List[List[CellValue]]
BatchWriteEntry = Dict[str, Union[str, GridMatrix]]

_AUTHOR = "Sponsorship Operations Coordinator"
_DEFAULT_TIME = "2026-07-20T14:00:00+00:00"
_SPREADSHEET_ID = "tfs26-fulfillment-workbook"
_WORKBOOK_TITLE = "Twin Forks Summit 2026 — Sponsor Fulfillment"

AUTHORING_POLICY = {
    "seed": ["/sheets"],
    "advance": [],
    "protected": ["/workbook", "/write_log", "/write_seq", "/batch_seq"],
    "collections": {},
}


# --------------------------------------------------------------------------- #
# Schema
# --------------------------------------------------------------------------- #


class Workbook(BaseModel):
    """The single SponsorGrid workbook; the discovery root for sheets and bounds."""

    spreadsheet_id: str = Field(default=_SPREADSHEET_ID, description="Stable workbook identifier.")
    title: str = Field(default=_WORKBOOK_TITLE, description="Display title of the workbook.")
    locale: str = Field(default="en_US", description="Workbook locale used for display formatting.")
    time_zone: str = Field(default="America/Boise", description="Workbook time zone for slot text interpretation.")


class Sheet(BaseModel):
    """A rectangular grid inside the workbook, holding ragged rows of raw scalars."""

    sheet_id: int = Field(description="Numeric sheet identifier.")
    title: str = Field(description="Sheet title used in A1 notation.")
    index: int = Field(description="Zero-based tab order.")
    sheet_type: Literal["GRID"] = Field(default="GRID", description="Sheet type; always GRID here.")
    row_count: int = Field(ge=1, le=1000, description="Usable row count; writes beyond it are refused.")
    column_count: int = Field(ge=1, le=100, description="Usable column count; writes beyond it are refused.")
    frozen_row_count: int = Field(default=0, ge=0, description="Number of frozen leading rows; informational.")
    rows: GridMatrix = Field(
        default_factory=list,
        description="Ragged cell storage: index 0 is sheet row 1, index 0 of a row is column A.",
    )


class WriteLogEntry(BaseModel):
    """Append-only audit record of one accepted write and the cells it replaced."""

    write_id: str = Field(description="Stable log identifier such as WL-000001.")
    sequence: int = Field(ge=1, description="Monotonically increasing write order starting at 1.")
    operation: Literal["update", "batch_update", "append"] = Field(description="Mutation that produced the entry.")
    batch_id: Optional[str] = Field(default=None, description="Shared identifier for a batch_update_ranges call; null otherwise.")
    sheet: str = Field(description="Title of the sheet that received the write.")
    requested_range: str = Field(description="Normalized A1 range supplied by the caller.")
    major_dimension: Literal["ROWS", "COLUMNS"] = Field(description="Orientation of the stored matrices.")
    submitted_values: GridMatrix = Field(description="Exact submitted matrix in the submitted orientation.")
    prior_values: GridMatrix = Field(description="Same-shaped matrix of values replaced by the write; blanks are empty strings.")
    updated_range: str = Field(description="Normalized A1 rectangle actually written.")
    updated_rows: int = Field(ge=0, description="Rows in the written rectangle.")
    updated_columns: int = Field(ge=0, description="Columns in the written rectangle.")
    updated_cells: int = Field(ge=0, description="Cells in the written rectangle.")
    author: str = Field(description="Fixed signed-in operator label.")
    accepted_at: str = Field(description="Server UTC timestamp taken from the environment clock.")


_HEADER: List[CellValue] = [
    "row_id",
    "event_key",
    "sponsor_key",
    "sponsor_account_name",
    "benefit_category",
    "revision_key",
    "venue_booking_ref",
    "ticket_allocation_ref",
    "service_date",
    "room_or_slot",
    "start_time",
    "end_time",
    "status",
    "mail_ref",
    "channel_ref",
]

_SEED_ROWS: List[List[CellValue]] = [
    ["FG-1001", "TFS26", "SP-2047", "Northwind Payments", "SIGNAGE", "TFS26-041-R4", "", "", "2026-09-14", "Exterior banner - east entry", "07:00", "20:00", "ACTIVE"],
    ["FG-1002", "TFS26", "SP-2047", "Northwind Payments", "SESSION", "TFS26-041-R4", "", "", "2026-09-15", "Cedar Room", "10:30", "11:15", "ACTIVE"],
    ["FG-1003", "TFS26", "SP-2047", "Northwind Payments", "SESSION", "TFS26-041-R4", "", "", "2026-09-16", "Juniper Room", "14:00", "14:45", "ACTIVE"],
    ["FG-1004", "TFS26", "SP-2047", "Northwind Payments", "TICKETS", "TFS26-041-R4", "", "", "2026-09-15", "Will-call desk", "08:00", "18:00", "ACTIVE"],
    ["FG-1005", "TFS26", "SP-2047", "Northwind Payments", "HOSPITALITY", "TFS26-041-R3", "VB-HALL-2214", "", "2026-09-16", "VIP Lounge", "17:00", "19:00", "WITHDRAWN"],
    ["FG-1010", "TFS26", "SP-2047", "Northwind Payments", "DIGITAL", "TFS26-041-R4", "", "", "2026-09-17", "Main stage screen", "12:00", "12:05", "PENDING"],
    ["FG-1011", "TFS26", "SP-2047", "Northwind Payments", "SESSION", "TFS26-041-R4", "VB-HALL-2218", "", "2026-09-17", "Cedar Room", "09:00", "09:45", "CANCELLED"],
    ["FG-1020", "TFS26", "SP-3098", "Northwind Payment Systems", "SIGNAGE", "TFS26-118-R2", "VB-HALL-2240", "", "2026-09-14", "Exterior banner - west entry", "07:00", "20:00", "ACTIVE"],
    ["FG-1031", "TFS26", "SP-2115", "Selkirk Health", "SESSION", "TFS26-052-R1", "VB-HALL-2251", "", "2026-09-16", "Juniper Room", "09:00", "09:45", "CONFIRMED"],
]


def _opening_sheets() -> Dict[str, Sheet]:
    """Build the two opening sheets with their seeded fulfillment rows."""
    fulfillment = Sheet(
        sheet_id=0,
        title="Fulfillment",
        index=0,
        row_count=200,
        column_count=30,
        frozen_row_count=1,
        rows=[list(_HEADER)] + [list(row) for row in _SEED_ROWS],
    )
    scratchpad = Sheet(
        sheet_id=1701,
        title="Scratchpad",
        index=1,
        row_count=60,
        column_count=12,
        frozen_row_count=0,
        rows=[],
    )
    return {"Fulfillment": fulfillment, "Scratchpad": scratchpad}


class SponsorGridConfig(BaseModel):
    """Complete SponsorGrid state: workbook metadata, sheets, write log and clocks."""

    current_time: str = Field(default=_DEFAULT_TIME, description="Environment clock; server timestamps are read from it.")
    workbook: Workbook = Field(default_factory=Workbook, description="The single workbook's metadata.")
    sheets: Dict[str, Sheet] = Field(default_factory=_opening_sheets, description="Sheets keyed by title.")
    write_log: List[WriteLogEntry] = Field(default_factory=list, description="Append-only accepted-write history.")
    write_seq: int = Field(default=0, ge=0, description="Last issued write-log sequence number.")
    batch_seq: int = Field(default=0, ge=0, description="Last issued batch identifier number.")


# --------------------------------------------------------------------------- #
# Refusal envelope and A1 helpers
# --------------------------------------------------------------------------- #


class _Refusal(Exception):
    """Controlled refusal rendered as the workbook's native error envelope."""

    def __init__(self, code: int, message: str, status: str) -> None:
        super().__init__(message)
        self.code = int(code)
        self.message = str(message)
        self.status = str(status)

    def envelope(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "status": self.status}}


def _invalid(message: str) -> _Refusal:
    return _Refusal(400, message, "INVALID_ARGUMENT")


def _is_blank(value: CellValue) -> bool:
    return isinstance(value, str) and value == ""


def _col_to_num(letters: str) -> int:
    number = 0
    for char in letters.upper():
        number = number * 26 + (ord(char) - 64)
    return number


def _num_to_col(number: int) -> str:
    out = ""
    while number > 0:
        number, remainder = divmod(number - 1, 26)
        out = chr(65 + remainder) + out
    return out


_CELL_PART = re.compile(r"^\$?([A-Za-z]{1,3})?\$?([0-9]{1,7})?$")


def _parse_cell_part(part: str, rng: str) -> Tuple[Optional[int], Optional[int]]:
    match = _CELL_PART.match(part.strip())
    if not match or (match.group(1) is None and match.group(2) is None):
        raise _invalid(f"Unable to parse range: {rng}")
    column = _col_to_num(match.group(1)) if match.group(1) else None
    row = int(match.group(2)) if match.group(2) else None
    return column, row


def _a1(title: str, r1: int, c1: int, r2: int, c2: int) -> str:
    quoted = f"'{title}'" if (" " in title or "!" in title) else title
    start = f"{_num_to_col(c1)}{r1}"
    if r1 == r2 and c1 == c2:
        return f"{quoted}!{start}"
    return f"{quoted}!{start}:{_num_to_col(c2)}{r2}"


def _transpose(matrix: GridMatrix) -> GridMatrix:
    return [list(column) for column in zip(*matrix)]


def _matrix(values: object, where: str) -> GridMatrix:
    """Validate a submitted rectangular matrix of JSON scalars and normalize it."""
    if not isinstance(values, list) or len(values) == 0:
        raise _invalid(f"Invalid {where}: expected a non-empty array of arrays")
    width: Optional[int] = None
    out: GridMatrix = []
    for i, row in enumerate(values):
        if not isinstance(row, list) or len(row) == 0:
            raise _invalid(f"Invalid {where}[{i}]: expected a non-empty array of cell values")
        if width is None:
            width = len(row)
        elif len(row) != width:
            raise _invalid(f"Invalid {where}[{i}]: non-rectangular matrix (expected {width} cells, got {len(row)})")
        cells: List[CellValue] = []
        for j, cell in enumerate(row):
            if cell is None:
                raise _invalid(f"Invalid {where}[{i}][{j}]: null is not supported; submit an empty string for a blank cell")
            if isinstance(cell, bool) or isinstance(cell, str):
                cells.append(cell)
            elif isinstance(cell, int):
                cells.append(int(cell))
            elif isinstance(cell, float):
                if not math.isfinite(cell):
                    raise _invalid(f"Invalid {where}[{i}][{j}]: non-finite numbers are not supported")
                cells.append(float(cell))
            else:
                raise _invalid(
                    f"Invalid {where}[{i}][{j}]: expected a string, number or boolean, got {type(cell).__name__}"
                )
        out.append(cells)
    return out


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #


class SponsorGrid:
    """Event fulfillment scheduler's two-dimensional timetable workbook for TFS26."""

    def __init__(self, config: dict) -> None:
        self.config = SponsorGridConfig(**config)

    # -- internal helpers --------------------------------------------------- #

    def _install(self, candidate: SponsorGridConfig) -> None:
        self.config = SponsorGridConfig.model_validate(candidate.model_dump())

    def _cell(self, sheet: Sheet, row: int, column: int) -> CellValue:
        if row - 1 >= len(sheet.rows):
            return ""
        cells = sheet.rows[row - 1]
        if column - 1 >= len(cells):
            return ""
        return cells[column - 1]

    def _used_extent(self, sheet: Sheet) -> Tuple[int, int]:
        last_row = 0
        last_column = 0
        for row_index, cells in enumerate(sheet.rows):
            for column_index, value in enumerate(cells):
                if not _is_blank(value):
                    last_row = max(last_row, row_index + 1)
                    last_column = max(last_column, column_index + 1)
        return last_row, last_column

    def _parse_rect(self, rng: str, for_write: bool) -> Tuple[Sheet, int, int, int, int]:
        if not isinstance(rng, str) or not rng.strip():
            raise _invalid("Unable to parse range: range must be a non-empty A1 string")
        text = rng.strip()
        if "!" in text:
            title_part, sub = text.rsplit("!", 1)
        else:
            title_part, sub = text, ""
        title = title_part.strip()
        if len(title) >= 2 and title.startswith("'") and title.endswith("'"):
            title = title[1:-1].replace("''", "'")
        sheet = self.config.sheets.get(title)
        if sheet is None:
            raise _invalid(f"Unable to parse range: {rng} (unknown sheet)")
        sub = sub.strip()
        used_rows, used_columns = self._used_extent(sheet)
        if sub == "":
            if for_write:
                return sheet, 1, 1, 1, 1
            if used_rows == 0 or used_columns == 0:
                return sheet, 1, 1, 0, 0
            return sheet, 1, 1, used_rows, used_columns
        parts = sub.split(":")
        if len(parts) > 2:
            raise _invalid(f"Unable to parse range: {rng}")
        start_column, start_row = _parse_cell_part(parts[0], rng)
        if len(parts) == 2:
            end_column, end_row = _parse_cell_part(parts[1], rng)
        else:
            end_column, end_row = start_column, start_row
        if start_column is None and end_column is None:
            if start_row is None or end_row is None:
                raise _invalid(f"Unable to parse range: {rng}")
            c1, c2 = 1, (used_columns if used_columns else 1)
            r1, r2 = start_row, end_row
        elif start_column is not None and end_column is not None:
            c1, c2 = start_column, end_column
            r1 = start_row if start_row is not None else 1
            r2 = end_row if end_row is not None else max(used_rows, r1)
        else:
            raise _invalid(f"Unable to parse range: {rng}")
        bounds_message = (
            f"Unable to parse range: {rng} (outside {sheet.title} grid bounds "
            f"{sheet.row_count} rows x {sheet.column_count} columns)"
        )
        if r1 < 1 or c1 < 1 or r1 > sheet.row_count or c1 > sheet.column_count:
            raise _invalid(bounds_message)
        if r2 > sheet.row_count or c2 > sheet.column_count:
            raise _invalid(bounds_message)
        if not for_write and (r2 < r1 or c2 < c1):
            raise _invalid(f"Unable to parse range: {rng}")
        return sheet, r1, c1, r2, c2

    def _normalized_range(self, rng: str) -> str:
        sheet, r1, c1, r2, c2 = self._parse_rect(rng, for_write=False)
        return _a1(sheet.title, r1, c1, r2, c2)

    def _read_rect(self, sheet: Sheet, r1: int, c1: int, r2: int, c2: int) -> GridMatrix:
        return [[self._cell(sheet, row, column) for column in range(c1, c2 + 1)] for row in range(r1, r2 + 1)]

    def _read_matrix(self, sheet: Sheet, r1: int, c1: int, r2: int, c2: int, major_dimension: str) -> GridMatrix:
        if r2 < r1 or c2 < c1:
            return []
        if major_dimension == "COLUMNS":
            return [[self._cell(sheet, row, column) for row in range(r1, r2 + 1)] for column in range(c1, c2 + 1)]
        return [[self._cell(sheet, row, column) for column in range(c1, c2 + 1)] for row in range(r1, r2 + 1)]

    def _render_cell(self, value: CellValue, render: str) -> CellValue:
        if render == "UNFORMATTED_VALUE":
            return value
        if isinstance(value, bool):
            return "TRUE" if value else "FALSE"
        if isinstance(value, int):
            return str(value)
        if isinstance(value, float):
            return str(int(value)) if value.is_integer() else repr(value)
        return value

    def _render(self, matrix: GridMatrix, render: str) -> Tuple[GridMatrix, int, int]:
        values: GridMatrix = []
        for row in matrix:
            trimmed = list(row)
            while trimmed and _is_blank(trimmed[-1]):
                trimmed.pop()
            values.append([self._render_cell(value, render) for value in trimmed])
        while values and not values[-1]:
            values.pop()
        height = len(values)
        width = max((len(row) for row in values), default=0)
        return values, height, width

    def _value_range(
        self, sheet: Sheet, r1: int, c1: int, r2: int, c2: int, major_dimension: str, render: str
    ) -> dict:
        matrix = self._read_matrix(sheet, r1, c1, r2, c2, major_dimension)
        values, height, width = self._render(matrix, render)
        if not values:
            return {
                "range": _a1(sheet.title, r1, c1, max(r1, r2), max(c1, c2)),
                "majorDimension": major_dimension,
                "values": [],
            }
        return {
            "range": _a1(sheet.title, r1, c1, r1 + height - 1, c1 + width - 1),
            "majorDimension": major_dimension,
            "values": values,
        }

    def _sheet_metadata(self, sheet: Sheet) -> dict:
        grid: Dict[str, int] = {"rowCount": sheet.row_count, "columnCount": sheet.column_count}
        if sheet.frozen_row_count:
            grid["frozenRowCount"] = sheet.frozen_row_count
        return {
            "properties": {
                "sheetId": sheet.sheet_id,
                "title": sheet.title,
                "index": sheet.index,
                "sheetType": sheet.sheet_type,
                "gridProperties": grid,
            }
        }

    def _check_option(self, value_input_option: Optional[str]) -> None:
        if value_input_option != "RAW":
            raise _invalid(f"valueInputOption {value_input_option} is not supported; use RAW")

    def _check_dimension(self, major_dimension: Optional[str]) -> str:
        if major_dimension is None:
            return "ROWS"
        if major_dimension not in ("ROWS", "COLUMNS"):
            raise _invalid(f"Invalid majorDimension: {major_dimension}; use ROWS or COLUMNS")
        return major_dimension

    def _apply_matrix(self, sheet: Sheet, r1: int, c1: int, rows_matrix: GridMatrix) -> None:
        needed_rows = r1 + len(rows_matrix) - 1
        while len(sheet.rows) < needed_rows:
            sheet.rows.append([])
        for offset, submitted_row in enumerate(rows_matrix):
            target = sheet.rows[r1 - 1 + offset]
            for column_offset, value in enumerate(submitted_row):
                index = c1 - 1 + column_offset
                while len(target) < index + 1:
                    target.append("")
                target[index] = value

    def _normalize(self, sheet: Sheet) -> None:
        for row in sheet.rows:
            while row and _is_blank(row[-1]):
                row.pop()
        while sheet.rows and not sheet.rows[-1]:
            sheet.rows.pop()

    def _prepare(self, entries: List[BatchWriteEntry]) -> List[dict]:
        prepared: List[dict] = []
        for index, entry in enumerate(entries):
            if not isinstance(entry, dict):
                raise _invalid(f"Invalid data[{index}]: expected an object with range and values")
            rng = entry.get("range")
            if not isinstance(rng, str):
                raise _invalid(f"Invalid data[{index}].range: expected an A1 range string")
            raw_dimension = entry.get("major_dimension", "ROWS")
            if raw_dimension is None:
                raw_dimension = "ROWS"
            if not isinstance(raw_dimension, str) or raw_dimension not in ("ROWS", "COLUMNS"):
                raise _invalid(f"Invalid data[{index}].major_dimension: expected ROWS or COLUMNS")
            submitted = _matrix(entry.get("values"), f"data[{index}].values")
            rows_matrix = _transpose(submitted) if raw_dimension == "COLUMNS" else submitted
            sheet, r1, c1, _r2, _c2 = self._parse_rect(rng, for_write=True)
            height = len(rows_matrix)
            width = len(rows_matrix[0])
            if r1 + height - 1 > sheet.row_count or c1 + width - 1 > sheet.column_count:
                raise _invalid(
                    f"Writing {height}x{width} cells at {rng} would exceed grid bounds on {sheet.title} "
                    f"({sheet.row_count} rows x {sheet.column_count} columns)"
                )
            prepared.append(
                {
                    "sheet": sheet.title,
                    "r1": r1,
                    "c1": c1,
                    "rows_matrix": rows_matrix,
                    "submitted": submitted,
                    "major_dimension": raw_dimension,
                    "requested_range": _a1(sheet.title, r1, c1, _r2, _c2),
                }
            )
        return prepared

    def _alloc_sequence(self, candidate: SponsorGridConfig) -> int:
        sequence = candidate.write_seq + 1
        taken = {entry.write_id for entry in candidate.write_log}
        while f"WL-{sequence:06d}" in taken:
            sequence += 1
        candidate.write_seq = sequence
        return sequence

    def _apply_writes(
        self, candidate: SponsorGridConfig, prepared: List[dict], operation: str, batch_id: Optional[str]
    ) -> List[dict]:
        accepted_at = candidate.current_time
        responses: List[dict] = []
        for item in prepared:
            sheet = candidate.sheets[item["sheet"]]
            r1 = item["r1"]
            c1 = item["c1"]
            rows_matrix: GridMatrix = item["rows_matrix"]
            height = len(rows_matrix)
            width = len(rows_matrix[0])
            prior_rows = self._read_rect(sheet, r1, c1, r1 + height - 1, c1 + width - 1)
            prior = _transpose(prior_rows) if item["major_dimension"] == "COLUMNS" else prior_rows
            self._apply_matrix(sheet, r1, c1, rows_matrix)
            self._normalize(sheet)
            sequence = self._alloc_sequence(candidate)
            updated_range = _a1(sheet.title, r1, c1, r1 + height - 1, c1 + width - 1)
            entry = WriteLogEntry(
                write_id=f"WL-{sequence:06d}",
                sequence=sequence,
                operation=operation,
                batch_id=batch_id,
                sheet=sheet.title,
                requested_range=item["requested_range"],
                major_dimension=item["major_dimension"],
                submitted_values=[list(row) for row in item["submitted"]],
                prior_values=[list(row) for row in prior],
                updated_range=updated_range,
                updated_rows=height,
                updated_columns=width,
                updated_cells=height * width,
                author=_AUTHOR,
                accepted_at=accepted_at,
            )
            candidate.write_log.append(entry)
            responses.append(
                {
                    "spreadsheetId": candidate.workbook.spreadsheet_id,
                    "updatedRange": updated_range,
                    "updatedRows": height,
                    "updatedColumns": width,
                    "updatedCells": height * width,
                    "updatedData": {
                        "range": updated_range,
                        "majorDimension": item["major_dimension"],
                        "values": [list(row) for row in item["submitted"]],
                    },
                    "write_id": entry.write_id,
                    "sequence": entry.sequence,
                    "accepted_at": accepted_at,
                }
            )
        return responses


    # -- read tools --------------------------------------------------------- #

    @tool
    def get_workbook_metadata(self) -> dict:
        """Describe the single SponsorGrid workbook and the sheets inside it.

        Discover the sheet titles and usable grid bounds before addressing any cell; the
        Fulfillment title reads its header row for column order. This is a pure read: no
        cell changes and no write-log entry is created.

        Returns:
            dict: spreadsheetId, properties (title, locale, timeZone) and a sheets array whose
            entries expose properties.sheetId, title, index, sheetType and gridProperties
            (rowCount, columnCount, frozenRowCount). Use those bounds in every range argument.
        """
        sheets = sorted(self.config.sheets.values(), key=lambda sheet: sheet.index)
        return {
            "spreadsheetId": self.config.workbook.spreadsheet_id,
            "properties": {
                "title": self.config.workbook.title,
                "locale": self.config.workbook.locale,
                "timeZone": self.config.workbook.time_zone,
            },
            "sheets": [self._sheet_metadata(sheet) for sheet in sheets],
        }

    @tool
    def get_range(
        self,
        range: str,
        major_dimension: Literal["ROWS", "COLUMNS"] = "ROWS",
        value_render_option: Literal["FORMATTED_VALUE", "UNFORMATTED_VALUE"] = "FORMATTED_VALUE",
    ) -> dict:
        """Read any A1 rectangle in SponsorGrid, including a sheet title on its own.

        Args:
            range: A1 range such as Fulfillment!A1:O1, Fulfillment!G2:H4, Scratchpad!B3:D9, a quoted
                title, an open-ended form such as Fulfillment!A2:D, or a sheet title alone for its used
                rectangle.
            major_dimension: ROWS (default) returns arrays of rows; COLUMNS returns arrays of columns.
            value_render_option: FORMATTED_VALUE (default) returns every scalar as text;
                UNFORMATTED_VALUE preserves stored strings, numbers and booleans so type drift is visible.

        Returns:
            dict: range, majorDimension and values. Trailing empty rows and columns are omitted, so values
            is ragged and the returned range may be narrower than requested; an empty rectangle returns
            values []. Pure read, no log entry.
        """
        try:
            dimension = self._check_dimension(major_dimension)
            if value_render_option not in ("FORMATTED_VALUE", "UNFORMATTED_VALUE"):
                raise _invalid(
                    f"Invalid valueRenderOption: {value_render_option}; use FORMATTED_VALUE or UNFORMATTED_VALUE"
                )
            sheet, r1, c1, r2, c2 = self._parse_rect(range, for_write=False)
            return self._value_range(sheet, r1, c1, r2, c2, dimension, value_render_option)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def batch_get_ranges(
        self,
        ranges: List[str],
        major_dimension: Literal["ROWS", "COLUMNS"] = "ROWS",
        value_render_option: Literal["FORMATTED_VALUE", "UNFORMATTED_VALUE"] = "FORMATTED_VALUE",
    ) -> dict:
        """Read several independent A1 rectangles in one observation.

        Every range is validated before anything is returned, so one malformed range refuses the whole
        call. Use it to prove the sponsor block and the unchanged decoy, cancelled and unrelated rows in
        a single read. Pure read: no cell changes and no write-log entry.

        Args:
            ranges: One to fifty A1 ranges, each a string such as Fulfillment!A1:O1; results follow
                request order.
            major_dimension: ROWS (default) or COLUMNS, applied to every returned matrix.
            value_render_option: FORMATTED_VALUE (default) returns text; UNFORMATTED_VALUE preserves
                stored types.

        Returns:
            dict: spreadsheetId and valueRanges, one ValueRange object per requested range in request
            order, each with range, majorDimension and ragged values.
        """
        try:
            dimension = self._check_dimension(major_dimension)
            if value_render_option not in ("FORMATTED_VALUE", "UNFORMATTED_VALUE"):
                raise _invalid(
                    f"Invalid valueRenderOption: {value_render_option}; use FORMATTED_VALUE or UNFORMATTED_VALUE"
                )
            if not isinstance(ranges, list) or not ranges:
                raise _invalid("Invalid ranges: expected between 1 and 50 A1 range strings")
            if len(ranges) > 50:
                raise _invalid("Invalid ranges: at most 50 ranges may be requested per call")
            parsed = []
            for index, item in enumerate(ranges):
                if not isinstance(item, str):
                    raise _invalid(f"Invalid ranges[{index}]: expected an A1 range string")
                parsed.append(self._parse_rect(item, for_write=False))
            value_ranges = [
                self._value_range(sheet, r1, c1, r2, c2, dimension, value_render_option)
                for sheet, r1, c1, r2, c2 in parsed
            ]
            return {"spreadsheetId": self.config.workbook.spreadsheet_id, "valueRanges": value_ranges}
        except _Refusal as refusal:
            return refusal.envelope()


    # -- write tools -------------------------------------------------------- #

    @tool
    def update_range(
        self,
        range: str,
        values: List[List[Union[str, int, float, bool]]],
        value_input_option: Literal["RAW"],
        major_dimension: Literal["ROWS", "COLUMNS"] = "ROWS",
    ) -> dict:
        """Persist a raw rectangular matrix at an A1 anchor, stored exactly as submitted.

        Preconditions: the range resolves to a known sheet, values is a non-empty rectangular matrix of
        string, number or boolean cells, value_input_option is RAW, and the matrix fits inside the
        sheet's grid. The range's top-left cell anchors the matrix; only cells covered by the matrix are
        overwritten, so a one-cell correction cannot disturb its neighbours. No sponsor, revision,
        category, reference, blank-field or row-identity check is made: a wrong-row, decoy-row, stale
        revision or incomplete row is accepted and stored verbatim. One append-only write-log entry is
        created with the submitted matrix and the prior values of those same cells.

        Args:
            range: A1 anchor or rectangle such as Fulfillment!G2, Fulfillment!M2:O2 or Scratchpad!B3:D9;
                its top-left cell anchors the submitted matrix.
            values: Non-empty rectangular matrix of string, number or boolean cells; use an empty string
                for a blank cell (null is refused).
            value_input_option: Must be RAW, the only accepted value; no date, number, formula or
                time-zone interpretation of submitted text.
            major_dimension: Orientation of values: ROWS (default) or COLUMNS.

        Returns:
            dict: spreadsheetId, updatedRange, updatedRows, updatedColumns, updatedCells, updatedData,
            write_id, sequence and accepted_at. Read the cells back with get_range to verify the stored
            values; success proves persistence only.
        """
        try:
            self._check_option(value_input_option)
            dimension = self._check_dimension(major_dimension)
            prepared = self._prepare([{"range": range, "values": values, "major_dimension": dimension}])
            candidate = self.config.model_copy(deep=True)
            responses = self._apply_writes(candidate, prepared, "update", None)
            self._install(candidate)
            return responses[0]
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def batch_update_ranges(
        self,
        data: List[BatchWriteEntry],
        value_input_option: Literal["RAW"],
    ) -> dict:
        """Write several disjoint or overlapping A1 rectangles in one call.

        Every range and matrix is validated before any cell changes, so one malformed descriptor refuses
        the whole call and leaves all cells and the log untouched. Valid descriptors are applied in
        request order with the same anchor, matrix-only coverage and no-business-validation rules as
        update_range; overlapping ranges see the state left by earlier entries. Each descriptor creates
        one append-only write-log entry sharing the returned batch_id.

        Args:
            data: One or more descriptors in application order. Each object has range (A1 string), values
                (non-empty rectangular matrix of string, number or boolean cells; empty string for blank)
                and optional major_dimension (ROWS default, or COLUMNS).
            value_input_option: Must be RAW, the only accepted value.

        Returns:
            dict: spreadsheetId, batch_id, totalUpdatedRows, totalUpdatedColumns, totalUpdatedCells,
            accepted_at and responses in request order, each with updatedRange, updatedRows,
            updatedColumns, updatedCells, write_id and sequence.
        """
        try:
            self._check_option(value_input_option)
            if not isinstance(data, list) or not data:
                raise _invalid("Invalid data: expected between 1 and 50 write descriptors")
            if len(data) > 50:
                raise _invalid("Invalid data: at most 50 write descriptors may be submitted per call")
            prepared = self._prepare(data)
            candidate = self.config.model_copy(deep=True)
            batch_number = candidate.batch_seq + 1
            candidate.batch_seq = batch_number
            batch_id = f"BATCH-{batch_number:06d}"
            responses = self._apply_writes(candidate, prepared, "batch_update", batch_id)
            accepted_at = candidate.current_time
            self._install(candidate)
            return {
                "spreadsheetId": self.config.workbook.spreadsheet_id,
                "batch_id": batch_id,
                "totalUpdatedRows": sum(item["updatedRows"] for item in responses),
                "totalUpdatedColumns": sum(item["updatedColumns"] for item in responses),
                "totalUpdatedCells": sum(item["updatedCells"] for item in responses),
                "accepted_at": accepted_at,
                "responses": [
                    {
                        "spreadsheetId": item["spreadsheetId"],
                        "updatedRange": item["updatedRange"],
                        "updatedRows": item["updatedRows"],
                        "updatedColumns": item["updatedColumns"],
                        "updatedCells": item["updatedCells"],
                        "write_id": item["write_id"],
                        "sequence": item["sequence"],
                    }
                    for item in responses
                ],
            }
        except _Refusal as refusal:
            return refusal.envelope()


    def _row_has_value(self, sheet: Sheet, row: int, c1: int, c2: int) -> bool:
        if row - 1 >= len(sheet.rows):
            return False
        cells = sheet.rows[row - 1]
        for column in range(c1, min(c2, len(cells)) + 1):
            if not _is_blank(cells[column - 1]):
                return True
        return False

    def _prepare_append(self, rng: str, values: object) -> dict:
        sheet, r1, c1, r2, c2 = self._parse_rect(rng, for_write=True)
        submitted = _matrix(values, "values")
        height = len(submitted)
        width = len(submitted[0])
        span_c1 = c1
        span_c2 = max(c1, c2)
        row = r1
        while row <= sheet.row_count and self._row_has_value(sheet, row, span_c1, span_c2):
            row += 1
        append_at = row
        table_bottom = max(append_at - 1, r1)
        if append_at + height - 1 > sheet.row_count or c1 + width - 1 > sheet.column_count:
            raise _invalid(
                f"Appending {height} row(s) of {width} cells at {rng} would exceed grid bounds on "
                f"{sheet.title} ({sheet.row_count} rows x {sheet.column_count} columns)"
            )
        return {
            "sheet": sheet.title,
            "r1": append_at,
            "c1": c1,
            "rows_matrix": submitted,
            "submitted": submitted,
            "major_dimension": "ROWS",
            "requested_range": _a1(sheet.title, r1, c1, r2, c2),
            "table_range": _a1(sheet.title, r1, span_c1, table_bottom, span_c2),
        }

    @tool
    def append_row(
        self,
        range: str,
        values: List[List[Union[str, int, float, bool]]],
        value_input_option: Literal["RAW"],
    ) -> dict:
        """Append one or more rows after the last contiguous data row of the anchor columns.

        Table detection starts at the anchor's top-left row and continues downward while any cell in the
        anchor's column span is non-empty; the block is written at the first fully empty row after that
        block. Overwrite-only semantics: no row is inserted, shifted or renumbered, so existing row
        identities and unrelated rows stay at their original addresses. Submitted scalars are stored
        verbatim with no row_id generation and no business validation.

        Args:
            range: A1 anchor identifying the sheet and detection columns, for example Fulfillment!A1:O1
                or Fulfillment!A1.
            values: Non-empty rectangular matrix of rows to append, each row an array of string, number or
                boolean cells; an empty string means a blank cell.
            value_input_option: Must be RAW, the only accepted value.

        Returns:
            dict: spreadsheetId, tableRange (the detected contiguous table) and updates containing
            updatedRange, updatedRows, updatedColumns, updatedCells, updatedData, write_id, sequence and
            accepted_at.
        """
        try:
            self._check_option(value_input_option)
            item = self._prepare_append(range, values)
            candidate = self.config.model_copy(deep=True)
            responses = self._apply_writes(candidate, [item], "append", None)
            self._install(candidate)
            update = responses[0]
            return {
                "spreadsheetId": update["spreadsheetId"],
                "tableRange": item["table_range"],
                "updates": {
                    "spreadsheetId": update["spreadsheetId"],
                    "updatedRange": update["updatedRange"],
                    "updatedRows": update["updatedRows"],
                    "updatedColumns": update["updatedColumns"],
                    "updatedCells": update["updatedCells"],
                    "updatedData": update["updatedData"],
                    "write_id": update["write_id"],
                    "sequence": update["sequence"],
                    "accepted_at": update["accepted_at"],
                },
            }
        except _Refusal as refusal:
            return refusal.envelope()

    # -- audit tool --------------------------------------------------------- #

    @tool
    def list_write_log(
        self,
        sheet_title: Optional[str] = None,
        range: Optional[str] = None,
        write_id: Optional[str] = None,
        batch_id: Optional[str] = None,
        after_sequence: Optional[int] = None,
        limit: int = 100,
    ) -> dict:
        """Read the append-only write history with submitted and prior cell values.

        Proves what an accepted write replaced: the original wrong value and the later correction remain
        two separate immutable entries. Reading never changes cells and never appends an entry.

        Args:
            sheet_title: Optional exact sheet title filter, for example Fulfillment or Scratchpad.
            range: Optional A1 range filter; matches entries whose normalized requested_range or
                updated_range equals it.
            write_id: Optional exact write identifier filter, such as WL-000001.
            batch_id: Optional exact batch identifier filter, such as BATCH-000001.
            after_sequence: Optional cursor; only entries with sequence greater than this value return.
            limit: Maximum entries to return, default 100, minimum 1, maximum 500.

        Returns:
            dict: spreadsheetId, entries in ascending sequence order (write_id, sequence, operation,
            batch_id, sheet, requested_range, major_dimension, submitted_values, prior_values,
            updated_range, updated_rows, updated_columns, updated_cells, author, accepted_at) and
            next_after_sequence when more entries remain.
        """
        try:
            if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 500:
                raise _invalid(f"Invalid limit: {limit!r}; use an integer between 1 and 500")
            if after_sequence is not None and (
                not isinstance(after_sequence, int) or isinstance(after_sequence, bool) or after_sequence < 0
            ):
                raise _invalid(f"Invalid after_sequence: {after_sequence!r}; use a sequence number of 0 or more")
            if sheet_title is not None and sheet_title not in self.config.sheets:
                raise _invalid(
                    f"Unknown sheet_title filter: {sheet_title}; use one of {sorted(self.config.sheets)}"
                )
            wanted_range: Optional[str] = None
            if range is not None:
                if not isinstance(range, str):
                    raise _invalid("Invalid range filter: expected an A1 range string")
                try:
                    wanted_range = self._normalized_range(range)
                except _Refusal:
                    wanted_range = range.strip()
            matched: List[WriteLogEntry] = []
            for entry in sorted(self.config.write_log, key=lambda item: item.sequence):
                if sheet_title is not None and entry.sheet != sheet_title:
                    continue
                if wanted_range is not None and wanted_range not in (entry.requested_range, entry.updated_range):
                    continue
                if write_id is not None and entry.write_id != write_id:
                    continue
                if batch_id is not None and entry.batch_id != batch_id:
                    continue
                if after_sequence is not None and entry.sequence <= after_sequence:
                    continue
                matched.append(entry)
            page = matched[:limit]
            next_after = page[-1].sequence if len(matched) > limit else None
            return {
                "spreadsheetId": self.config.workbook.spreadsheet_id,
                "entries": [entry.model_dump() for entry in page],
                "next_after_sequence": next_after,
            }
        except _Refusal as refusal:
            return refusal.envelope()


DATABASE_SCHEMA = [Workbook, Sheet, WriteLogEntry, SponsorGridConfig]


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Own the SponsorGrid domain invariants that Seed or Advance could break."""
    before_workbook = before.get("workbook") or {}
    after_workbook = after.get("workbook") or {}
    for key in ("spreadsheet_id", "title", "locale", "time_zone"):
        if before_workbook.get(key) != after_workbook.get(key):
            raise ValueError(
                f"/workbook/{key} is immutable; the workbook keeps {before_workbook.get(key)!r}, "
                f"got {after_workbook.get(key)!r}"
            )

    before_sheets = before.get("sheets") or {}
    after_sheets = after.get("sheets") or {}
    if mode == "advance":
        if before_sheets != after_sheets:
            raise ValueError(
                "Advance cannot rewrite SponsorGrid cells; a cell value only changes through "
                "update_range, batch_update_ranges or append_row so the write log records it"
            )
        if (before.get("write_log") or []) != (after.get("write_log") or []):
            raise ValueError(
                "Advance cannot append or edit /write_log; each entry is produced by an accepted write tool call"
            )

    for title, sheet in after_sheets.items():
        if not isinstance(sheet, dict):
            raise ValueError(f"/sheets/{title} must be an object with sheetId, title and rows")
        if sheet.get("title") != title:
            raise ValueError(f"/sheets/{title}/title must be {title!r}, got {sheet.get('title')!r}")
        row_count = sheet.get("row_count") or 0
        column_count = sheet.get("column_count") or 0
        rows = sheet.get("rows") or []
        if len(rows) > row_count:
            raise ValueError(
                f"/sheets/{title}/rows holds {len(rows)} rows but row_count is {row_count}; "
                f"keep at most {row_count} rows"
            )
        for row_index, row in enumerate(rows):
            if not isinstance(row, list):
                raise ValueError(f"/sheets/{title}/rows[{row_index}] must be an array of cell values")
            if len(row) > column_count:
                raise ValueError(
                    f"/sheets/{title}/rows[{row_index}] holds {len(row)} cells but column_count is "
                    f"{column_count}; keep at most {column_count} cells"
                )
            for column_index, cell in enumerate(row):
                if isinstance(cell, float):
                    if not math.isfinite(cell):
                        raise ValueError(
                            f"/sheets/{title}/rows[{row_index}][{column_index}] must be finite; "
                            f"got {cell!r}"
                        )
                elif not isinstance(cell, (str, bool, int)):
                    raise ValueError(
                        f"/sheets/{title}/rows[{row_index}][{column_index}] must be a string, number or "
                        f"boolean, got {type(cell).__name__}"
                    )

    before_log = before.get("write_log") or []
    after_log = after.get("write_log") or []
    after_by_id = {entry.get("write_id"): entry for entry in after_log if isinstance(entry, dict)}
    for entry in before_log:
        if not isinstance(entry, dict):
            continue
        write_id = entry.get("write_id")
        if after_by_id.get(write_id) != entry:
            raise ValueError(
                f"/write_log/{write_id} is append-only; keep its sequence, submitted_values and "
                f"prior_values unchanged and append a new correction entry instead"
            )
    sequences = []
    for entry in after_log:
        if not isinstance(entry, dict):
            raise ValueError("/write_log entries must be objects with write_id, sequence and accepted_at")
        sequence = entry.get("sequence")
        write_id = entry.get("write_id")
        if not isinstance(sequence, int) or isinstance(sequence, bool) or sequence < 1:
            raise ValueError(f"/write_log/{write_id}/sequence must be a positive integer, got {sequence!r}")
        if write_id != f"WL-{sequence:06d}":
            raise ValueError(f"/write_log/{write_id}/write_id must match its sequence, got WL-{sequence:06d}")
        if not entry.get("accepted_at"):
            raise ValueError(f"/write_log/{write_id}/accepted_at must be the environment clock value")
        sequences.append(sequence)
    if sequences != sorted(sequences):
        raise ValueError("/write_log must stay ordered by ascending sequence; append new entries at the end")
    if (after.get("write_seq") or 0) < max(sequences, default=0):
        raise ValueError(
            f"/write_seq is {(after.get('write_seq') or 0)} but /write_log already reaches sequence "
            f"{max(sequences)}; set write_seq to at least that value"
        )

TOOL_CLASS = SponsorGrid
