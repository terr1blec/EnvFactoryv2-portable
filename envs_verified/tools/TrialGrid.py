"""TrialGrid: the clinical data coordinator's two-dimensional follow-up workbook for RIDGE-204 / LV-018.

All records are synthetic. TrialGrid persists raw positional cell values in workbook
RIDGE-204 Follow-up 2026, sheet 2026-07, journals every accepted write with the prior
cells, and never validates participant identity, eligibility, cancellation or business
completeness. Indicator counts are derived outside the grid.
"""

import math
import re
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, field_validator, model_validator

from src.utils.decorator import tool

CellScalar = Union[bool, int, float, str]

OPENING_INSTANT = "2026-07-20T14:00:00+00:00"
STUDY_CODE = "RIDGE-204"
SITE_CODE = "LV-018"
PERIOD_LABEL = "2026-M07"
REPORTING_WINDOW_START = "2026-07-01"
REPORTING_WINDOW_END = "2026-07-31"
WORKBOOK_TIME_ZONE = "America/Chicago"
WORKBOOK_LOCALE = "en_US"
WORKBOOK_ID = "wb-ridge204-followup-2026"
WORKBOOK_TITLE = "RIDGE-204 Follow-up 2026"
SHEET_TITLE = "2026-07"

AUTHORING_POLICY = {
    "seed": ["/workbooks", "/sheets", "/cells"],
    "advance": [],
    "protected": [
        "/write_records",
        "/workbooks/*/workbook_id",
        "/workbooks/*/title",
        "/workbooks/*/study_code",
        "/workbooks/*/site_code",
        "/workbooks/*/period_label",
        "/workbooks/*/reporting_window_start",
        "/workbooks/*/reporting_window_end",
        "/workbooks/*/time_zone",
        "/workbooks/*/locale",
        "/sheets/*/sheet_id",
        "/sheets/*/title",
        "/sheets/*/sheet_type",
        "/sheets/*/row_count",
        "/sheets/*/column_count",
        "/sheets/*/frozen_row_count",
    ],
    "collections": {
        "/write_records": {
            "key": "write_id",
            "counter": "/write_seq",
            "counter_prefix": "wr-",
            "counter_offset": 0,
        }
    },
}

_A1_CELL_RE = re.compile(r"^([A-Za-z]{1,3})([0-9]{1,7})$")
_DATE_RE = r"^\d{4}-\d{2}-\d{2}$"


class _RangeError(Exception):
    """Structural refusal raised while parsing or normalizing a grid request."""

    def __init__(self, message: str, field: str) -> None:
        super().__init__(message)
        self.message = message
        self.field = field


def _error(code: int, status: str, message: str, field: str) -> dict:
    return {"error": {"code": code, "status": status, "message": message, "field": field}}


def _column_index(letters: str) -> int:
    index = 0
    for char in letters.upper():
        index = index * 26 + (ord(char) - 64)
    return index


def _column_letters(index: int) -> str:
    letters = ""
    while index > 0:
        index, remainder = divmod(index - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def _a1(row: int, column: int) -> str:
    return f"{_column_letters(column)}{row}"


def _a1_range(sheet_title: str, top: int, left: int, bottom: int, right: int) -> str:
    if top == bottom and left == right:
        return f"{sheet_title}!{_a1(top, left)}"
    return f"{sheet_title}!{_a1(top, left)}:{_a1(bottom, right)}"


def _cell_key(sheet_title: str, row: int, column: int) -> str:
    return f"{sheet_title}!{_a1(row, column)}"


def _normalize_major_dimension(value) -> Optional[str]:
    if value is None:
        return "ROWS"
    if isinstance(value, str):
        text = value.strip().upper()
        if text in ("ROWS", "COLUMNS"):
            return text
    return None


def _parse_a1(raw, sheets: Dict[str, "Sheet"]):
    """Parse a bounded A1 rectangle that includes the sheet title; raise _RangeError otherwise."""
    if not isinstance(raw, str) or not raw:
        raise _RangeError(
            "range must be a non-empty A1 string including the sheet title, e.g. 2026-07!E2:E4",
            "range",
        )
    if "!" not in raw:
        raise _RangeError(
            f"Unable to parse range: {raw}. Include the sheet title, e.g. 2026-07!E2:E4",
            "range",
        )
    title_part, cell_part = raw.rsplit("!", 1)
    title = title_part
    if len(title) >= 2 and title.startswith("'") and title.endswith("'"):
        title = title[1:-1].replace("''", "'")
    sheet = sheets.get(title)
    if sheet is None:
        raise _RangeError(
            f"Unable to parse range: {raw}. Unknown sheet title {title!r}; available sheets: {', '.join(sorted(sheets))}",
            "range",
        )
    parts = cell_part.split(":")
    if len(parts) > 2 or any(part == "" for part in parts):
        raise _RangeError(
            f"Unable to parse range: {raw}. Only bounded rectangles are supported, e.g. 2026-07!E2:E4; open-ended forms such as A:A or A1:F are refused",
            "range",
        )
    corners = []
    for part in parts:
        match = _A1_CELL_RE.match(part)
        if match is None:
            raise _RangeError(
                f"Unable to parse range: {raw}. {part!r} is not a cell reference such as A1 or E2",
                "range",
            )
        corners.append((int(match.group(2)), _column_index(match.group(1))))
    if len(corners) == 1:
        corners.append(corners[0])
    top = min(corner[0] for corner in corners)
    bottom = max(corner[0] for corner in corners)
    left = min(corner[1] for corner in corners)
    right = max(corner[1] for corner in corners)
    if (
        top < 1
        or left < 1
        or bottom > sheet.row_count
        or right > sheet.column_count
    ):
        raise _RangeError(
            f"Unable to parse range: {raw}. The rectangle must lie inside the allocated {sheet.row_count}-row x {sheet.column_count}-column grid of sheet {title} with 1-based rows and columns",
            "range",
        )
    return sheet, title, top, left, bottom, right


def _check_scalar(item, row_number: int, column_number: int) -> CellScalar:
    if isinstance(item, bool) or isinstance(item, str):
        return item
    if isinstance(item, int):
        return item
    if isinstance(item, float):
        if not math.isfinite(item):
            raise _RangeError(
                f"values cell at submitted row {row_number} column {column_number} is a non-finite number; submit a finite JSON number",
                "values",
            )
        return item
    raise _RangeError(
        f"values cell at submitted row {row_number} column {column_number} is {type(item).__name__}; submit a string, number or boolean, or an empty string to clear the cell",
        "values",
    )


def _normalize_values(values, major_dimension: str):
    """Validate a submitted 2-D array and flatten it to (row offset, column offset, value) triples."""
    if not isinstance(values, list) or not values:
        raise _RangeError(
            "values must be a non-empty JSON array of arrays of cell values",
            "values",
        )
    triples = []
    if major_dimension == "ROWS":
        for row_offset, row in enumerate(values):
            if not isinstance(row, list):
                raise _RangeError(
                    f"values row {row_offset + 1} is {type(row).__name__}; each row must be a JSON array of cell values",
                    "values",
                )
            for column_offset, item in enumerate(row):
                triples.append((row_offset, column_offset, _check_scalar(item, row_offset + 1, column_offset + 1)))
        data_rows = len(values)
        data_columns = max((len(row) for row in values), default=0)
    else:
        for column_offset, column in enumerate(values):
            if not isinstance(column, list):
                raise _RangeError(
                    f"values column {column_offset + 1} is {type(column).__name__}; each column must be a JSON array of cell values",
                    "values",
                )
            for row_offset, item in enumerate(column):
                triples.append((row_offset, column_offset, _check_scalar(item, row_offset + 1, column_offset + 1)))
        data_rows = max((len(column) for column in values), default=0)
        data_columns = len(values)
    if data_rows == 0 or data_columns == 0:
        raise _RangeError("values must contain at least one cell", "values")
    return triples, data_rows, data_columns


def _rect_values(cells, sheet_title: str, top: int, left: int, bottom: int, right: int) -> List[List[CellScalar]]:
    grid = []
    for row in range(top, bottom + 1):
        line = []
        for column in range(left, right + 1):
            cell = cells.get(_cell_key(sheet_title, row, column))
            line.append("" if cell is None or cell.value_type == "empty" else cell.value)
        grid.append(line)
    return grid


def _project_values(cells, sheet_title: str, top: int, left: int, bottom: int, right: int, major_dimension: str) -> List[List[CellScalar]]:
    rows = _rect_values(cells, sheet_title, top, left, bottom, right)
    if major_dimension == "COLUMNS":
        sequences = [[rows[row][column] for row in range(len(rows))] for column in range(len(rows[0]))]
    else:
        sequences = rows
    trimmed = []
    for sequence in sequences:
        end = len(sequence)
        while end > 0 and sequence[end - 1] == "":
            end -= 1
        trimmed.append(list(sequence[:end]))
    while trimmed and not trimmed[-1]:
        trimmed.pop()
    return trimmed


def _server_time(current_time: str) -> str:
    text = current_time if isinstance(current_time, str) else ""
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text or "2026-07-20T14:00:00Z"
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    utc = parsed.astimezone(timezone.utc)
    if utc.microsecond:
        return utc.strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"
    return utc.strftime("%Y-%m-%dT%H:%M:%S") + "Z"


class Workbook(BaseModel):
    """Workbook identity and fixed study, site, period and reporting-window metadata."""

    workbook_id: str = Field(description="Local workbook identifier, e.g. wb-ridge204-followup-2026.")
    title: str = Field(description="Workbook title, RIDGE-204 Follow-up 2026.")
    study_code: str = Field(description="Fixed study reference RIDGE-204.")
    site_code: str = Field(description="Fixed site reference LV-018.")
    period_label: str = Field(description="Fixed reporting period label 2026-M07.")
    reporting_window_start: str = Field(pattern=_DATE_RE, description="Fixed reporting-window start date 2026-07-01.")
    reporting_window_end: str = Field(pattern=_DATE_RE, description="Fixed reporting-window end date 2026-07-31; a future attribute, not an expiry.")
    time_zone: str = Field(description="Workbook time zone America/Chicago.")
    locale: str = Field(description="Workbook locale en_US.")


class Sheet(BaseModel):
    """One GRID sheet: allocated dimensions, header row and seeded participant rows."""

    sheet_id: int = Field(ge=0, description="Sheet identifier 0.")
    title: str = Field(description="Sheet title 2026-07, used in every A1 range.")
    index: int = Field(ge=0, description="Zero-based sheet position, 0.")
    sheet_type: Literal["GRID"] = Field(description="Sheet type GRID.")
    row_count: int = Field(ge=1, description="Allocated grid row count 200; the write boundary.")
    column_count: int = Field(ge=1, description="Allocated grid column count 26 (A-Z); the write boundary.")
    frozen_row_count: int = Field(ge=0, description="Frozen header-row count 1.")


class CellValue(BaseModel):
    """One persisted grid cell at a 1-based row and column, stored with its JSON type."""

    row_index: int = Field(ge=1, description="1-based row in the sheet.")
    column_index: int = Field(ge=1, description="1-based column in the sheet.")
    value_type: Literal["string", "number", "boolean", "empty"] = Field(description="Stored JSON type of the cell.")
    value: Optional[CellScalar] = Field(default=None, description="Raw stored value; null when the cell is empty.")

    @model_validator(mode="after")
    def _check_value_matches_type(self) -> "CellValue":
        if self.value_type == "empty":
            if self.value is not None:
                raise ValueError("an empty cell must store a null value")
            return self
        if self.value is None:
            raise ValueError(f"a {self.value_type} cell requires a non-null value")
        if self.value_type == "boolean" and not isinstance(self.value, bool):
            raise ValueError("a boolean cell requires true or false")
        if self.value_type == "number" and (
            isinstance(self.value, bool) or not isinstance(self.value, (int, float))
        ):
            raise ValueError("a number cell requires a JSON number, not a boolean or string")
        if self.value_type == "string":
            if not isinstance(self.value, str):
                raise ValueError("a string cell requires a JSON string")
            if self.value == "":
                raise ValueError("an empty string clears the cell; store value_type empty with a null value")
        return self


class WriteRecord(BaseModel):
    """Immutable append-only journal entry for one accepted range write."""

    write_id: str = Field(description="Stable local write identifier, e.g. wr-000001.")
    sequence: int = Field(ge=1, description="Monotonic write sequence starting at 1.")
    workbook_id: str = Field(description="Workbook that received the write.")
    sheet_title: str = Field(description="Sheet title from the submitted range.")
    submitted_range: str = Field(description="A1 range exactly as submitted, including the sheet title.")
    submitted_major_dimension: Literal["ROWS", "COLUMNS"] = Field(description="ROWS or COLUMNS as submitted.")
    submitted_values: List[List[CellScalar]] = Field(description="Exact submitted 2-D array, including ragged rows and original JSON types.")
    submitted_rows: int = Field(ge=0, description="Row count of the submitted values after normalizing to row-major dimensions.")
    submitted_columns: int = Field(ge=0, description="Column count of the submitted values after normalizing to row-major dimensions.")
    anchor_row: int = Field(ge=1, description="1-based top row of the submitted target range.")
    anchor_column: int = Field(ge=1, description="1-based left column of the submitted target range.")
    target_rows: int = Field(ge=1, description="Row count of the submitted target range.")
    target_columns: int = Field(ge=1, description="Column count of the submitted target range.")
    prior_values: List[List[CellScalar]] = Field(description="Rectangular 2-D array covering the full target range before the write; blank cells are empty strings.")
    updated_range: str = Field(description="A1 range actually covered by the submitted values; smaller than the target for ragged writes.")
    updated_rows: int = Field(ge=0, description="Rows actually covered by the submitted values.")
    updated_columns: int = Field(ge=0, description="Columns actually covered by the submitted values.")
    updated_cells: int = Field(ge=0, description="Cells actually covered by the submitted values.")
    server_time: str = Field(description="ISO 8601 UTC time from the member current_time.")
    http_status: int = Field(ge=200, le=299, description="HTTP-style status of the accepted write, 200.")


def _default_workbooks() -> Dict[str, Workbook]:
    workbook = Workbook(
        workbook_id=WORKBOOK_ID,
        title=WORKBOOK_TITLE,
        study_code=STUDY_CODE,
        site_code=SITE_CODE,
        period_label=PERIOD_LABEL,
        reporting_window_start=REPORTING_WINDOW_START,
        reporting_window_end=REPORTING_WINDOW_END,
        time_zone=WORKBOOK_TIME_ZONE,
        locale=WORKBOOK_LOCALE,
    )
    return {workbook.workbook_id: workbook}


def _default_sheets() -> Dict[str, Sheet]:
    sheet = Sheet(
        sheet_id=0,
        title=SHEET_TITLE,
        index=0,
        sheet_type="GRID",
        row_count=200,
        column_count=26,
        frozen_row_count=1,
    )
    return {sheet.title: sheet}


_SEED_ROWS: List[List[CellScalar]] = [
    ["participant_key", "display_name", "visit_label", "visit_date", "fup_m3_completed", "comment"],
    ["R204-018-047", "Jordan Vale", "FUP-M3", "2026-07-08"],
    ["R204-018-052", "Amara Boateng", "FUP-M3", "2026-07-10"],
    ["R204-018-061", "Priya Raman", "FUP-M3", "2026-07-15"],
    ["R204-018-058", "Marcus Feld", "FUP-M3", "2026-07-13"],
    ["R204-018-049", "Lucia Moreau", "CANCELLED", "2026-07-06"],
    ["R204-018-112", "Jordan Vale", "FUP-M3", "2026-07-09"],
    ["R204-018-020", "Grace Kim", "FUP-M6", "2026-08-04", 1],
    ["R204-018-033", "Omar Haddad", "FUP-BL", "2026-07-02", 1],
]


def _make_cell(row: int, column: int, value) -> CellValue:
    if isinstance(value, bool):
        return CellValue(row_index=row, column_index=column, value_type="boolean", value=value)
    if isinstance(value, (int, float)):
        return CellValue(row_index=row, column_index=column, value_type="number", value=value)
    if value == "":
        return CellValue(row_index=row, column_index=column, value_type="empty", value=None)
    return CellValue(row_index=row, column_index=column, value_type="string", value=value)


def _default_cells() -> Dict[str, CellValue]:
    cells: Dict[str, CellValue] = {}
    for row_offset, row in enumerate(_SEED_ROWS):
        for column_offset, value in enumerate(row):
            row_index = row_offset + 1
            column_index = column_offset + 1
            cells[_cell_key(SHEET_TITLE, row_index, column_index)] = _make_cell(row_index, column_index, value)
    return cells


class TrialGridState(BaseModel):
    """Complete TrialGrid state: workbook, sheet, cells and the append-only write journal."""

    current_time: str = Field(default=OPENING_INSTANT, description="ISO 8601 instant stamped on new writes; opening instant 2026-07-20T14:00:00+00:00.")
    workbooks: Dict[str, Workbook] = Field(default_factory=_default_workbooks, description="Workbooks keyed by workbook_id.")
    sheets: Dict[str, Sheet] = Field(default_factory=_default_sheets, description="Grid sheets keyed by sheet title.")
    cells: Dict[str, CellValue] = Field(default_factory=_default_cells, description="Persisted cells keyed <sheet title>!<A1>.")
    write_records: Dict[str, WriteRecord] = Field(default_factory=dict, description="Append-only write journal keyed by write_id.")
    write_seq: int = Field(default=0, ge=0, description="Last issued write sequence number.")

    @field_validator("current_time")
    @classmethod
    def _check_current_time(cls, value: str) -> str:
        try:
            datetime.fromisoformat(value.replace("Z", "+00:00"))
        except (AttributeError, ValueError) as exc:
            raise ValueError(f"current_time must be an ISO 8601 timestamp, received {value!r}") from exc
        return value

    @model_validator(mode="after")
    def _check_cells(self) -> "TrialGridState":
        for cell_key, cell in self.cells.items():
            if not isinstance(cell_key, str) or "!" not in cell_key:
                raise ValueError(f"cell {cell_key!r} must be keyed <sheet title>!<A1>, e.g. 2026-07!E2")
            sheet_title = cell_key.rsplit("!", 1)[0]
            sheet = self.sheets.get(sheet_title)
            if sheet is None:
                raise ValueError(f"cell {cell_key!r} references unknown sheet {sheet_title!r}; available sheets: {sorted(self.sheets)}")
            if cell.row_index > sheet.row_count or cell.column_index > sheet.column_count:
                raise ValueError(
                    f"cell {cell_key!r} is outside the allocated {sheet.row_count}-row x {sheet.column_count}-column grid of sheet {sheet_title}"
                )
            expected_key = _cell_key(sheet_title, cell.row_index, cell.column_index)
            if expected_key != cell_key:
                raise ValueError(f"cell {cell_key!r} declares row_index {cell.row_index} and column_index {cell.column_index}; its key must be {expected_key!r}")
        return self


DATABASE_SCHEMA = [Workbook, Sheet, CellValue, WriteRecord, TrialGridState]


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject Seed/Advance edits that break fixed workbook metadata, grid bounds or the write journal."""
    before_workbooks = before.get("workbooks") or {}
    after_workbooks = after.get("workbooks") or {}
    before_sheets = before.get("sheets") or {}
    after_sheets = after.get("sheets") or {}

    for workbook_id, workbook_after in after_workbooks.items():
        if not isinstance(workbook_after, dict):
            raise ValueError(f"workbook {workbook_id!r} must be an object holding the fixed study, site and reporting-window metadata")
        workbook_before = before_workbooks.get(workbook_id)
        if not isinstance(workbook_before, dict):
            continue
        for field in (
            "workbook_id",
            "title",
            "study_code",
            "site_code",
            "period_label",
            "reporting_window_start",
            "reporting_window_end",
            "time_zone",
            "locale",
        ):
            if workbook_before.get(field) != workbook_after.get(field):
                raise ValueError(
                    f"workbook {workbook_id} field {field} is a fixed reference ({workbook_before.get(field)!r}); "
                    f"it cannot be changed to {workbook_after.get(field)!r}"
                )

    for sheet_title, sheet_after in after_sheets.items():
        if not isinstance(sheet_after, dict):
            raise ValueError(f"sheet {sheet_title!r} must be an object with sheet_id, title, index, sheet_type, row_count and column_count")
        if sheet_after.get("title") != sheet_title:
            raise ValueError(f"sheet {sheet_title!r} must be keyed by its own title, received title {sheet_after.get('title')!r}")
        sheet_before = before_sheets.get(sheet_title)
        if isinstance(sheet_before, dict):
            for field in ("sheet_id", "sheet_type", "row_count", "column_count"):
                if sheet_before.get(field) != sheet_after.get(field):
                    raise ValueError(
                        f"sheet {sheet_title} field {field} is fixed at {sheet_before.get(field)!r}; "
                        f"it cannot be changed to {sheet_after.get(field)!r}"
                    )

    for sheet_title in before_sheets:
        if sheet_title not in after_sheets:
            raise ValueError(f"sheet {sheet_title!r} cannot be removed; TrialGrid keeps its GRID sheets for the whole reporting window")

    cells_before = before.get("cells") or {}
    cells_after = after.get("cells") or {}
    if mode == "advance" and cells_before != cells_after:
        raise ValueError("Advance cannot write grid cells; measure cells change only through write_range")

    for cell_key, cell in cells_after.items():
        if not isinstance(cell_key, str) or "!" not in cell_key or not isinstance(cell, dict):
            raise ValueError(f"cell {cell_key!r} must be keyed <sheet title>!<A1> with a cell object; available sheets: {sorted(after_sheets)}")
        sheet_title = cell_key.rsplit("!", 1)[0]
        sheet = after_sheets.get(sheet_title)
        if not isinstance(sheet, dict):
            raise ValueError(f"cell {cell_key!r} references unknown sheet {sheet_title!r}; available sheets: {sorted(after_sheets)}")
        row_index = cell.get("row_index")
        column_index = cell.get("column_index")
        if (
            not isinstance(row_index, int)
            or isinstance(row_index, bool)
            or not isinstance(column_index, int)
            or isinstance(column_index, bool)
        ):
            raise ValueError(f"cell {cell_key!r} must declare integer row_index and column_index, e.g. row_index 2 and column_index 5")
        row_count = int(sheet.get("row_count") or 0)
        column_count = int(sheet.get("column_count") or 0)
        if row_index < 1 or column_index < 1 or row_index > row_count or column_index > column_count:
            raise ValueError(
                f"cell {cell_key!r} is outside the allocated {row_count}-row x {column_count}-column grid of sheet {sheet_title}; "
                f"accepted row_index 1-{row_count} and column_index 1-{column_count}"
            )
        expected_key = _cell_key(sheet_title, row_index, column_index)
        if expected_key != cell_key:
            raise ValueError(
                f"cell {cell_key!r} declares row_index {row_index} and column_index {column_index}; its key must be {expected_key!r}"
            )

    if (before.get("write_records") or {}) != (after.get("write_records") or {}):
        raise ValueError(
            "write_records is the append-only write journal; Seed and Advance cannot add, edit or remove journal entries "
            "because new entries come only from write_range"
        )


class TrialGrid:
    """TrialGrid environment: workbook discovery, rectangular range reads and raw positional writes."""

    def __init__(self, config: dict):
        self.config = TrialGridState(**config)

    def _lookup_workbook(self, workbook_id):
        if isinstance(workbook_id, str):
            workbook = self.config.workbooks.get(workbook_id)
            if workbook is not None:
                return workbook, None
        return None, _error(
            404,
            "NOT_FOUND",
            f"Unknown workbook_id {workbook_id!r}; call list_workbooks for the available identifiers",
            "workbook_id",
        )

    def _sheet_summaries(self) -> List[dict]:
        sheets = sorted(self.config.sheets.values(), key=lambda sheet: (sheet.index, sheet.sheet_id, sheet.title))
        return [
            {
                "properties": {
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
            }
            for sheet in sheets
        ]

    def _next_write_identity(self):
        sequence = self.config.write_seq
        while True:
            sequence += 1
            write_id = f"wr-{sequence:06d}"
            if write_id not in self.config.write_records:
                return sequence, write_id

    @tool
    def list_workbooks(self) -> dict:
        """List the TrialGrid workbooks with their fixed study, site, period and window metadata.

        Returns:
            An object with workbook_count and workbooks; each summary carries spreadsheetId, title, studyCode, siteCode, periodLabel, reportingWindowStart, reportingWindowEnd, timeZone and sheetTitles. Use spreadsheetId as workbook_id for every other tool.
        """
        summaries = []
        for workbook_id in sorted(self.config.workbooks):
            workbook = self.config.workbooks[workbook_id]
            sheet_titles = [
                sheet.title
                for sheet in sorted(
                    self.config.sheets.values(), key=lambda item: (item.index, item.sheet_id, item.title)
                )
            ]
            summaries.append(
                {
                    "spreadsheetId": workbook.workbook_id,
                    "title": workbook.title,
                    "studyCode": workbook.study_code,
                    "siteCode": workbook.site_code,
                    "periodLabel": workbook.period_label,
                    "reportingWindowStart": workbook.reporting_window_start,
                    "reportingWindowEnd": workbook.reporting_window_end,
                    "timeZone": workbook.time_zone,
                    "sheetTitles": sheet_titles,
                }
            )
        return {"workbooks": summaries, "workbook_count": len(summaries)}

    @tool
    def get_workbook(self, workbook_id: str) -> dict:
        """Open one workbook and return its sheet identity, allocated grid bounds and current header row.

        Args:
            workbook_id: Workbook identifier from list_workbooks, e.g. wb-ridge204-followup-2026.

        Returns:
            spreadsheetId, properties with the fixed study/site/period/window metadata and time zone, a sheets list with sheetId, title, index, sheetType and gridProperties (rowCount, columnCount, frozenRowCount), and headerRow with its echoed range and trimmed values; unknown ids return {"error": {...}} and nothing changes.
        """
        workbook, failure = self._lookup_workbook(workbook_id)
        if failure is not None:
            return failure
        frozen_sheet = min(
            self.config.sheets.values(), key=lambda sheet: (sheet.index, sheet.sheet_id, sheet.title)
        )
        last_header_column = 0
        for column in range(1, frozen_sheet.column_count + 1):
            cell = self.config.cells.get(_cell_key(frozen_sheet.title, 1, column))
            if cell is not None and cell.value_type != "empty":
                last_header_column = column
        if last_header_column == 0:
            header_row = {
                "range": _a1_range(frozen_sheet.title, 1, 1, 1, frozen_sheet.column_count),
                "majorDimension": "ROWS",
                "values": [],
            }
        else:
            header_row = {
                "range": _a1_range(frozen_sheet.title, 1, 1, 1, last_header_column),
                "majorDimension": "ROWS",
                "values": _project_values(
                    self.config.cells, frozen_sheet.title, 1, 1, 1, last_header_column, "ROWS"
                ),
            }
        return {
            "spreadsheetId": workbook.workbook_id,
            "properties": {
                "title": workbook.title,
                "locale": workbook.locale,
                "timeZone": workbook.time_zone,
                "studyCode": workbook.study_code,
                "siteCode": workbook.site_code,
                "periodLabel": workbook.period_label,
                "reportingWindowStart": workbook.reporting_window_start,
                "reportingWindowEnd": workbook.reporting_window_end,
            },
            "sheets": self._sheet_summaries(),
            "headerRow": header_row,
        }

    @tool
    def read_range(self, workbook_id: str, range: str, major_dimension: str = "ROWS") -> dict:
        """Read a bounded rectangular A1 range so changed, unchanged and header cells can be verified.

        Args:
            workbook_id: Workbook identifier from list_workbooks or get_workbook.
            range: Bounded A1 rectangle including the sheet title, e.g. 2026-07!A1:F9 or '2026-07'!E2:E4. Open-ended forms such as A:A or A1:F and ranges outside the allocated 200-row x 26-column grid are refused.
            major_dimension: Return orientation, ROWS (default) for one inner array per row or COLUMNS for one inner array per column.

        Returns:
            range (the canonical rectangle), majorDimension and values anchored at the top-left with interior blanks as empty strings and trailing empty rows and trailing empty cells omitted; an all-blank range returns values []. Nothing is persisted.
        """
        workbook, failure = self._lookup_workbook(workbook_id)
        if failure is not None:
            return failure
        dimension = _normalize_major_dimension(major_dimension)
        if dimension is None:
            return _error(
                400,
                "INVALID_ARGUMENT",
                f"major_dimension must be ROWS or COLUMNS, received {major_dimension!r}",
                "major_dimension",
            )
        try:
            _sheet, sheet_title, top, left, bottom, right = _parse_a1(range, self.config.sheets)
        except _RangeError as refusal:
            return _error(400, "INVALID_ARGUMENT", refusal.message, refusal.field)
        return {
            "range": _a1_range(sheet_title, top, left, bottom, right),
            "majorDimension": dimension,
            "values": _project_values(
                self.config.cells, sheet_title, top, left, bottom, right, dimension
            ),
        }

    @tool
    def write_range(
        self,
        workbook_id: str,
        range: str,
        values: List[List[Union[str, int, float, bool]]],
        major_dimension: str = "ROWS",
    ) -> dict:
        """Persist raw positional values into a bounded A1 rectangle and journal the write with its prior cells.

        Args:
            workbook_id: Workbook identifier from list_workbooks or get_workbook.
            range: Bounded A1 target rectangle including the sheet title, e.g. 2026-07!E2:E4 or '2026-07'!A1:F9. Open-ended forms and rectangles outside the allocated 200-row x 26-column grid are refused.
            values: Non-empty 2-D array of strings, numbers and booleans; an empty string clears a cell while null, objects and nested arrays are refused. Values are stored verbatim from the top-left anchor with no coercion, date parsing, formula evaluation, trimming, identity check or autocorrection, so a valid write to a wrong existing row, the header row, a cancelled row or a same-name decoy is accepted exactly as submitted. A ragged array updates only its covered cells.
            major_dimension: Orientation of values, ROWS (default) for one inner array per row or COLUMNS for one inner array per column.

        Returns:
            HTTP-style 200 with write_id, sequence, spreadsheetId, updatedRange, updatedRows, updatedColumns, updatedCells, server_time and http_status; structural refusals return {"error": {...}} and persist nothing. Confirm the cells with read_range.
        """
        workbook, failure = self._lookup_workbook(workbook_id)
        if failure is not None:
            return failure
        dimension = _normalize_major_dimension(major_dimension)
        if dimension is None:
            return _error(
                400,
                "INVALID_ARGUMENT",
                f"major_dimension must be ROWS or COLUMNS, received {major_dimension!r}",
                "major_dimension",
            )
        try:
            _sheet, sheet_title, top, left, bottom, right = _parse_a1(range, self.config.sheets)
        except _RangeError as refusal:
            return _error(400, "INVALID_ARGUMENT", refusal.message, refusal.field)
        try:
            triples, data_rows, data_columns = _normalize_values(values, dimension)
        except _RangeError as refusal:
            return _error(400, "INVALID_ARGUMENT", refusal.message, refusal.field)
        target_rows = bottom - top + 1
        target_columns = right - left + 1
        if data_rows > target_rows or data_columns > target_columns:
            return _error(
                400,
                "INVALID_ARGUMENT",
                f"Submitted values are {data_rows} row(s) x {data_columns} column(s) but the target {_a1_range(sheet_title, top, left, bottom, right)} is only {target_rows} x {target_columns}; submit a rectangle no larger than the target",
                "values",
            )

        prior_values = _rect_values(self.config.cells, sheet_title, top, left, bottom, right)
        updated_range = _a1_range(
            sheet_title, top, left, top + data_rows - 1, left + data_columns - 1
        )
        sequence, write_id = self._next_write_identity()
        updated_cells: Dict[str, CellValue] = dict(self.config.cells)
        for row_offset, column_offset, item in triples:
            row_index = top + row_offset
            column_index = left + column_offset
            updated_cells[_cell_key(sheet_title, row_index, column_index)] = _make_cell(
                row_index, column_index, item
            )
        record = WriteRecord(
            write_id=write_id,
            sequence=sequence,
            workbook_id=workbook.workbook_id,
            sheet_title=sheet_title,
            submitted_range=range,
            submitted_major_dimension=dimension,
            submitted_values=values,
            submitted_rows=data_rows,
            submitted_columns=data_columns,
            anchor_row=top,
            anchor_column=left,
            target_rows=target_rows,
            target_columns=target_columns,
            prior_values=prior_values,
            updated_range=updated_range,
            updated_rows=data_rows,
            updated_columns=data_columns,
            updated_cells=data_rows * data_columns,
            server_time=_server_time(self.config.current_time),
            http_status=200,
        )
        updated_records = dict(self.config.write_records)
        updated_records[write_id] = record
        candidate = self.config.model_copy(
            update={
                "cells": updated_cells,
                "write_records": updated_records,
                "write_seq": sequence,
            }
        )
        self.config = TrialGridState.model_validate(candidate.model_dump())
        return {
            "write_id": write_id,
            "sequence": sequence,
            "spreadsheetId": workbook.workbook_id,
            "updatedRange": updated_range,
            "updatedRows": data_rows,
            "updatedColumns": data_columns,
            "updatedCells": data_rows * data_columns,
            "server_time": record.server_time,
            "http_status": 200,
        }

    @tool
    def list_write_records(self, workbook_id: str, limit: int = 50, offset: int = 0) -> dict:
        """List the append-only write journal so a mis-targeted range write can be found and reviewed.

        Args:
            workbook_id: Workbook identifier from list_workbooks or get_workbook.
            limit: Maximum summaries to return, 1-200. Default 50.
            offset: Zero-based record offset for paging. Default 0.

        Returns:
            records ordered by sequence with write_id, sheet_title, submitted_range, submitted_rows, submitted_columns, updatedRange counters, server_time and http_status, plus total, limit, offset and next_offset (null on the last page). Submitted and prior values come from get_write_record.
        """
        workbook, failure = self._lookup_workbook(workbook_id)
        if failure is not None:
            return failure
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 200:
            return _error(
                400,
                "INVALID_ARGUMENT",
                f"limit must be an integer from 1 to 200, received {limit!r}",
                "limit",
            )
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return _error(
                400,
                "INVALID_ARGUMENT",
                f"offset must be an integer of 0 or more, received {offset!r}",
                "offset",
            )
        journal = sorted(
            (
                record
                for record in self.config.write_records.values()
                if record.workbook_id == workbook.workbook_id
            ),
            key=lambda record: (record.sequence, record.server_time, record.write_id),
        )
        page = journal[offset : offset + limit]
        records = [
            {
                "write_id": record.write_id,
                "sequence": record.sequence,
                "sheet_title": record.sheet_title,
                "submitted_range": record.submitted_range,
                "submitted_rows": record.submitted_rows,
                "submitted_columns": record.submitted_columns,
                "updatedRange": record.updated_range,
                "updatedRows": record.updated_rows,
                "updatedColumns": record.updated_columns,
                "updatedCells": record.updated_cells,
                "server_time": record.server_time,
                "http_status": record.http_status,
            }
            for record in page
        ]
        next_offset = offset + len(page) if offset + len(page) < len(journal) else None
        return {
            "records": records,
            "total": len(journal),
            "limit": limit,
            "offset": offset,
            "next_offset": next_offset,
        }

    @tool
    def get_write_record(self, workbook_id: str, write_id: str) -> dict:
        """Read one journaled write in full, including the exact submitted and prior cell values.

        Args:
            workbook_id: Workbook identifier from list_workbooks or get_workbook.
            write_id: Write identifier from list_write_records, e.g. wr-000001.

        Returns:
            write_id, sequence, spreadsheetId, sheet_title, submitted_range, submitted_major_dimension, submitted_values, submitted_rows, submitted_columns, anchor_row, anchor_column, target_rows, target_columns, prior_values over the full target rectangle (blank cells as empty strings), updatedRange and counters, server_time and http_status; unknown ids return {"error": {...}}.
        """
        workbook, failure = self._lookup_workbook(workbook_id)
        if failure is not None:
            return failure
        record = None
        if isinstance(write_id, str):
            candidate = self.config.write_records.get(write_id)
            if candidate is not None and candidate.workbook_id == workbook.workbook_id:
                record = candidate
        if record is None:
            return _error(
                404,
                "NOT_FOUND",
                f"Unknown write_id {write_id!r} for workbook {workbook.workbook_id}; call list_write_records for the available write identifiers",
                "write_id",
            )
        return {
            "write_id": record.write_id,
            "sequence": record.sequence,
            "spreadsheetId": record.workbook_id,
            "sheet_title": record.sheet_title,
            "submitted_range": record.submitted_range,
            "submitted_major_dimension": record.submitted_major_dimension,
            "submitted_values": record.submitted_values,
            "submitted_rows": record.submitted_rows,
            "submitted_columns": record.submitted_columns,
            "anchor_row": record.anchor_row,
            "anchor_column": record.anchor_column,
            "target_rows": record.target_rows,
            "target_columns": record.target_columns,
            "prior_values": record.prior_values,
            "updatedRange": record.updated_range,
            "updatedRows": record.updated_rows,
            "updatedColumns": record.updated_columns,
            "updatedCells": record.updated_cells,
            "server_time": record.server_time,
            "http_status": record.http_status,
        }


TOOL_CLASS = TrialGrid
