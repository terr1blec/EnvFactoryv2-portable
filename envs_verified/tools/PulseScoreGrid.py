"""PulseScoreGrid — the July 2026 CSAT & QA Review workbook for Kestrel Outfitters.

A general two-dimensional spreadsheet: arbitrary rectangular range reads, verbatim
rectangular writes (HTTP-style 200 on every syntactically valid write), locked
header / summary-label / prior-week / definitions regions, and a per-write audit of
submitted and prior values.  The grid never computes, filters, rounds or repairs a
cell.
"""

from __future__ import annotations

import json
import math
import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


Scalar = Union[str, int, float, bool]


# --------------------------------------------------------------------------- #
# A1 notation helpers
# --------------------------------------------------------------------------- #

_A1_CELL = re.compile(r"^([A-Za-z]+)([1-9][0-9]*)$")


def _col_letters(idx: int) -> str:
    """1 -> 'A', 10 -> 'J', 27 -> 'AA'."""
    out = ""
    value = int(idx)
    while value > 0:
        value, rem = divmod(value - 1, 26)
        out = chr(65 + rem) + out
    return out


def _col_index(letters: str) -> int:
    idx = 0
    for ch in letters.upper():
        idx = idx * 26 + (ord(ch) - 64)
    return idx


def _parse_a1(a1: str) -> Tuple[int, int, int, int]:
    """Parse a closed, sheet-relative A1 rectangle into (r1, c1, r2, c2) inclusive."""
    if not isinstance(a1, str):
        raise ValueError("range must be a string")
    text = a1.strip()
    if not text or "!" in text:
        raise ValueError("range must be a sheet-relative rectangle")
    text = text.replace("$", "")
    parts = text.split(":")
    if len(parts) > 2:
        raise ValueError("too many segments")

    def one(part: str) -> Tuple[int, int]:
        match = _A1_CELL.match(part)
        if not match:
            raise ValueError("not a cell reference")
        return int(match.group(2)), _col_index(match.group(1))

    if len(parts) == 1:
        row, col = one(parts[0])
        return row, col, row, col
    r1, c1 = one(parts[0])
    r2, c2 = one(parts[1])
    if r1 > r2 or c1 > c2 or c1 < 1 or c2 < 1:
        raise ValueError("inverted rectangle")
    return r1, c1, r2, c2


def _cell_key(sheet_title: str, row: int, col: int) -> str:
    return f"'{sheet_title}'!{_col_letters(col)}{row}"


def _a1(sheet_title: str, r1: int, c1: int, r2: int, c2: int) -> str:
    return f"'{sheet_title}'!{_col_letters(c1)}{r1}:{_col_letters(c2)}{r2}"


def _error(code: int, status: str, message: str) -> dict:
    return {"error": {"code": code, "status": status, "message": message}}


def _invalid(message: str) -> dict:
    return _error(400, "INVALID_ARGUMENT", message)


def _denied(message: str) -> dict:
    return _error(403, "PERMISSION_DENIED", message)


# --------------------------------------------------------------------------- #
# Clock rendering (no wall clock, no tz database dependency)
# --------------------------------------------------------------------------- #

def _parse_instant(text: str) -> datetime:
    raw = str(text).strip()
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    moment = datetime.fromisoformat(raw)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def _nth_sunday(year: int, month: int, n: int) -> int:
    first = datetime(year, month, 1, tzinfo=timezone.utc)
    offset = (6 - first.weekday()) % 7
    return 1 + offset + 7 * (n - 1)


def _denver_offset_hours(moment: datetime) -> int:
    utc = moment.astimezone(timezone.utc)
    year = utc.year
    dst_start = datetime(year, 3, _nth_sunday(year, 3, 2), 9, 0, tzinfo=timezone.utc)
    dst_end = datetime(year, 11, _nth_sunday(year, 11, 1), 8, 0, tzinfo=timezone.utc)
    return -6 if dst_start <= utc < dst_end else -7


def _format_utc(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _format_denver(moment: datetime) -> str:
    utc = moment.astimezone(timezone.utc)
    offset = _denver_offset_hours(utc)
    local = utc + timedelta(hours=offset)
    sign = "-" if offset < 0 else "+"
    return local.strftime("%Y-%m-%dT%H:%M:%S") + f"{sign}{abs(offset):02d}:00"


# --------------------------------------------------------------------------- #
# Pydantic v2 state models
# --------------------------------------------------------------------------- #

class Sheet(BaseModel):
    """A named two-dimensional grid with fixed bounds."""

    sheet_id: int = Field(description="Local sheet id, e.g. 1001.")
    title: str = Field(description="Sheet title used as the sheet_title argument.")
    index: int = Field(ge=0, description="0-based position in the workbook.")
    row_count: int = Field(ge=1, description="Grid row bound in A1 terms.")
    column_count: int = Field(ge=1, description="Grid column bound in A1 terms.")
    frozen_row_count: int = Field(default=0, ge=0, description="Frozen header rows (informational).")
    frozen_column_count: int = Field(default=0, ge=0, description="Frozen columns (informational).")


class Cell(BaseModel):
    """One stored, non-blank cell."""

    address: str = Field(description="Canonical cell address, e.g. \"'Week 28'!A5\".")
    sheet_title: str = Field(description="Sheet holding the cell.")
    row: int = Field(ge=1, description="1-based grid row.")
    column: int = Field(ge=1, description="1-based grid column.")
    raw_json: str = Field(description="Canonical JSON text of the stored scalar, exactly as written.")


class ProtectedRange(BaseModel):
    """A locked rectangle: writes touching it are refused, reads always succeed."""

    protected_range_id: int = Field(ge=1, description="Stable local id.")
    sheet_title: str = Field(description="Sheet the lock applies to.")
    description: str = Field(description="Why the region is locked.")
    range: str = Field(description="Inclusive A1 rectangle, e.g. \"'Week 28'!A1:J4\".")
    warning_only: bool = Field(default=False, description="Always false: a hard restriction.")


class WriteRecord(BaseModel):
    """Audit entry appended by one accepted write_range call."""

    revision: int = Field(ge=1, description="Workbook revision produced by this write.")
    sheet_title: str = Field(description="Sheet the write landed on.")
    a1_range: str = Field(description="Applied inclusive rectangle.")
    updated_rows: int = Field(ge=1, description="Applied row count.")
    updated_columns: int = Field(ge=1, description="Applied column count.")
    updated_cells: int = Field(ge=1, description="Applied cell count.")
    submitted_values: List[List[Scalar]] = Field(description="Values exactly as submitted.")
    prior_values: List[List[Scalar]] = Field(description="Values in the same cells before the write.")
    written_at: str = Field(description="UTC timestamp taken from the environment clock.")
    written_at_denver: str = Field(description="Same instant rendered in America/Denver.")


# --------------------------------------------------------------------------- #
# Opening fixtures
# --------------------------------------------------------------------------- #

W28_HEADER: List[Scalar] = [
    "Case ref",
    "Queue",
    "Agent",
    "Closed at (UTC)",
    "Status (export snapshot)",
    "QA score (0-100)",
    "CSAT (1-5, blank = no response)",
]

W28_ROWS: List[List[Scalar]] = [
    ["KO-51842", "RTL-SUPPORT", "Marisol Vega", "2026-07-09T16:42:00Z", "closed", 88, 5],
    ["KO-51830", "RTL-SUPPORT", "Marisol Vega", "2026-07-06T15:05:00Z", "closed", 74, 4],
    ["KO-51855", "RTL-SUPPORT", "Theo Okafor", "2026-07-10T21:18:00Z", "closed", 0, 3],
    ["KO-51861", "RTL-SUPPORT", "Marisol Vega", "2026-07-12T22:47:00Z", "closed", 92, ""],
    ["KO-51868", "RTL-SUPPORT", "Theo Okafor", "2026-07-13T15:40:00Z", "closed", 81, 2],
    ["KO-51889", "RTL-SUPPORT", "Marisol Vega", "", "pending", "", ""],
    ["KO-51893", "RTL-SUPPORT", "Theo Okafor", "", "cancelled", "", ""],
    ["KO-51897", "RET-SUPPORT", "Priya Raman", "2026-07-09T20:15:00Z", "closed", 79, 4],
    ["KO-51836", "RTL-SUPPORT", "Marisol Vega", "2026-07-02T20:10:00Z", "closed", 63, ""],
    ["KO-51902", "PRO-SUPPORT", "Theo Okafor", "2026-07-09T18:20:00Z", "closed", 68, 3],
    ["KO-51874", "RTL-SUPPORT", "Theo Okafor", "2026-07-08T19:03:00Z", "reopened", 77, 1],
]

W27_ROWS: List[List[Scalar]] = [
    ["KO-51831", "RTL-SUPPORT", "Marisol Vega", "2026-07-01T17:22:00Z", "closed", 65, 5],
    ["KO-51832", "RTL-SUPPORT", "Diego Ramos", "2026-07-02T15:10:00Z", "closed", 72, 4],
    ["KO-51833", "RTL-SUPPORT", "Priya Nair", "2026-07-01T21:05:00Z", "closed", 88, 4],
    ["KO-51834", "RTL-SUPPORT", "Tomas Beck", "2026-07-03T16:48:00Z", "closed", 61, 5],
    ["KO-51835", "RTL-SUPPORT", "Marisol Vega", "2026-07-04T19:33:00Z", "closed", 74, 3],
    ["KO-51836", "RTL-SUPPORT", "Diego Ramos", "2026-07-05T18:02:00Z", "closed", 63, ""],
]


def _sheet_defs() -> Dict[str, Sheet]:
    return {
        "Week 28": Sheet(
            sheet_id=1001,
            title="Week 28",
            index=0,
            row_count=200,
            column_count=10,
            frozen_row_count=3,
            frozen_column_count=0,
        ),
        "Week 27": Sheet(
            sheet_id=1002,
            title="Week 27",
            index=1,
            row_count=60,
            column_count=10,
            frozen_row_count=3,
            frozen_column_count=0,
        ),
        "Definitions": Sheet(
            sheet_id=1003,
            title="Definitions",
            index=2,
            row_count=40,
            column_count=6,
            frozen_row_count=0,
            frozen_column_count=0,
        ),
    }


def _seed_cells() -> Dict[str, Cell]:
    cells: Dict[str, Cell] = {}

    def put(sheet_title: str, row: int, values: List[Scalar]) -> None:
        for offset, value in enumerate(values, start=1):
            if isinstance(value, str) and value == "":
                continue
            key = _cell_key(sheet_title, row, offset)
            cells[key] = Cell(
                address=key,
                sheet_title=sheet_title,
                row=row,
                column=offset,
                raw_json=json.dumps(value),
            )

    # ---- Week 28: title rows, column header, score block, summary labels -----
    put("Week 28", 1, ["July 2026 CSAT & QA Review"])
    put("Week 28", 2, ["Kestrel Outfitters - Retail Support (RTL-SUPPORT) - America/Denver - USD"])
    put(
        "Week 28",
        3,
        [
            "Reporting window: 2026-07-06 through 2026-07-12 America/Denver (Week 28). "
            "Eligibility: closed at read time, closure inside the window, no reopen event after closure."
        ],
    )
    put("Week 28", 4, list(W28_HEADER))
    for offset, row_values in enumerate(W28_ROWS):
        put("Week 28", 5 + offset, list(row_values))
    for offset, label in enumerate(
        [
            "Eligible closed cases",
            "Cases with survey answer",
            "Cases with QA score",
            "CSAT average (1-5)",
            "QA average (0-100)",
        ]
    ):
        # Labels live in column B (locked); the value cells C22:C26 stay blank.
        label_key = _cell_key("Week 28", 22 + offset, 2)
        cells[label_key] = Cell(
            address=label_key,
            sheet_title="Week 28",
            row=22 + offset,
            column=2,
            raw_json=json.dumps(label),
        )

    # ---- Week 27: completed, fully locked prior week -------------------------
    put("Week 27", 1, ["July 2026 CSAT & QA Review - Week 27 (2026-06-29 through 2026-07-05)"])
    put("Week 27", 2, ["Kestrel Outfitters - Retail Support (RTL-SUPPORT) - completed block"])
    put("Week 27", 3, ["Locked after publication; retained unchanged as a prior-week reference."])
    put("Week 27", 4, list(W28_HEADER))
    for offset, row_values in enumerate(W27_ROWS):
        put("Week 27", 5 + offset, list(row_values))
    w27_summary = [
        ("Eligible closed cases", 6),
        ("Cases with survey answer", 5),
        ("Cases with QA score", 6),
        ("CSAT average (1-5)", 4.2),
        ("QA average (0-100)", 70.5),
    ]
    for offset, (label, value) in enumerate(w27_summary):
        row = 18 + offset
        label_key = _cell_key("Week 27", row, 2)
        cells[label_key] = Cell(
            address=label_key, sheet_title="Week 27", row=row, column=2, raw_json=json.dumps(label)
        )
        value_key = _cell_key("Week 27", row, 3)
        cells[value_key] = Cell(
            address=value_key, sheet_title="Week 27", row=row, column=3, raw_json=json.dumps(value)
        )

    # ---- Definitions: shared scales, rounding rule, eligibility rule ---------
    definitions = [
        ("Definitions", "July 2026 CSAT & QA Review - shared definitions"),
        ("QA score", "0-100 integer; 0 is a real score; blank means not scored"),
        ("CSAT", "1-5 survey answer; blank means no survey response (never 0)"),
        ("Rounding", "one decimal, half-up"),
        (
            "Eligibility",
            "closed at read time, closure 2026-07-06 through 2026-07-12 America/Denver, "
            "no reopen event after closure",
        ),
        ("Queue", "RTL-SUPPORT"),
        ("Window", "Week 28 (Mon 2026-07-06 through Sun 2026-07-12)"),
    ]
    for offset, (left, right) in enumerate(definitions):
        put("Definitions", 1 + offset, [left, right])

    return cells


def _protected_ranges() -> List[ProtectedRange]:
    return [
        ProtectedRange(
            protected_range_id=1,
            sheet_title="Week 28",
            description="title rows and column header",
            range="'Week 28'!A1:J4",
            warning_only=False,
        ),
        ProtectedRange(
            protected_range_id=2,
            sheet_title="Week 28",
            description="summary labels",
            range="'Week 28'!A22:B26",
            warning_only=False,
        ),
        ProtectedRange(
            protected_range_id=3,
            sheet_title="Week 27",
            description="locked prior week",
            range="'Week 27'!A1:J60",
            warning_only=False,
        ),
        ProtectedRange(
            protected_range_id=4,
            sheet_title="Definitions",
            description="locked definitions",
            range="'Definitions'!A1:F40",
            warning_only=False,
        ),
    ]


# --------------------------------------------------------------------------- #
# Main state model
# --------------------------------------------------------------------------- #

class MainModel(BaseModel):
    """Complete PulseScoreGrid state."""

    spreadsheet_id: str = Field(default="SS-JUL2026-CSATQA", description="Local workbook identifier.")
    title: str = Field(default="July 2026 CSAT & QA Review", description="Workbook title.")
    locale: str = Field(default="en_US", description="Spreadsheet locale.")
    time_zone: str = Field(default="America/Denver", description="Spreadsheet time zone.")
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Environment clock (ISO-8601).")
    revision: int = Field(default=0, ge=0, description="Workbook revision; +1 per accepted write.")
    sheets: Dict[str, Sheet] = Field(default_factory=_sheet_defs, description="Sheets keyed by title.")
    cells: Dict[str, Cell] = Field(default_factory=_seed_cells, description="Stored cells keyed by address.")
    protected_ranges: List[ProtectedRange] = Field(
        default_factory=_protected_ranges, description="Locked rectangles."
    )
    writes: List[WriteRecord] = Field(default_factory=list, description="Write audit, oldest first.")


DATABASE_SCHEMA = [Sheet, Cell, ProtectedRange, WriteRecord, MainModel]


AUTHORING_POLICY = {
    "seed": ["/sheets", "/cells", "/protected_ranges"],
    "advance": [],
    "protected": ["/spreadsheet_id", "/revision", "/writes", "/current_time"],
    "collections": {
        "/sheets": {"key": "title"},
        "/cells": {"key": "address"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authors (paths and clock are host-owned)."""
    sheets = after.get("sheets") or {}
    if not sheets:
        raise ValueError("sheets: at least one sheet is required; accepted titles are 'Week 28', 'Week 27', 'Definitions'")

    for key, sheet in sheets.items():
        if sheet.get("title") != key:
            raise ValueError(
                f"sheets['{key}'].title: must equal the collection key '{key}', "
                f"got {sheet.get('title')!r}"
            )

    for key, cell in (after.get("cells") or {}).items():
        title = cell.get("sheet_title")
        sheet = sheets.get(title)
        if sheet is None:
            raise ValueError(
                f"cells['{key}'].sheet_title: unknown sheet {title!r}; "
                f"accepted titles are {sorted(sheets)}"
            )
        if cell.get("address") != key:
            raise ValueError(
                f"cells['{key}'].address: must equal the collection key '{key}', "
                f"got {cell.get('address')!r}"
            )
        row = cell.get("row")
        column = cell.get("column")
        if not isinstance(row, int) or not isinstance(column, int):
            raise ValueError(f"cells['{key}']: row and column must be integers")
        if row < 1 or row > int(sheet.get("row_count") or 0):
            raise ValueError(
                f"cells['{key}'].row: {row} is outside sheet {title!r}; "
                f"accepted rows are 1-{sheet.get('row_count')}"
            )
        if column < 1 or column > int(sheet.get("column_count") or 0):
            raise ValueError(
                f"cells['{key}'].column: {column} is outside sheet {title!r}; "
                f"accepted columns are 1-{sheet.get('column_count')}"
            )
        if key != _cell_key(title, row, column):
            raise ValueError(
                f"cells['{key}']: address does not match sheet/row/column; "
                f"expected {_cell_key(title, row, column)!r}"
            )
        raw = cell.get("raw_json")
        if not isinstance(raw, str):
            raise ValueError(f"cells['{key}'].raw_json: must be the JSON text of the stored value")
        try:
            parsed = json.loads(raw)
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"cells['{key}'].raw_json: not valid JSON text ({exc})") from exc
        if isinstance(parsed, (dict, list)) or parsed is None:
            raise ValueError(
                f"cells['{key}'].raw_json: only strings, numbers and booleans are storable; "
                f"got {raw}"
            )

    for item in after.get("protected_ranges") or []:
        title = item.get("sheet_title")
        if title not in sheets:
            raise ValueError(
                f"protected_ranges[{item.get('protected_range_id')}].sheet_title: unknown sheet {title!r}; "
                f"accepted titles are {sorted(sheets)}"
            )
        try:
            rect = _parse_a1(str(item.get("range") or "").split("!", 1)[-1])
        except ValueError as exc:
            raise ValueError(
                f"protected_ranges[{item.get('protected_range_id')}].range: "
                f"must be a closed A1 rectangle like \"'{title}'!A1:J4\" ({exc})"
            ) from exc
        sheet = sheets[title]
        if rect[2] > int(sheet.get("row_count") or 0) or rect[3] > int(sheet.get("column_count") or 0):
            raise ValueError(
                f"protected_ranges[{item.get('protected_range_id')}].range: exceeds grid limits; "
                f"accepted rows 1-{sheet.get('row_count')}, columns 1-{sheet.get('column_count')}"
            )

    if (before.get("writes") or []) != (after.get("writes") or []):
        raise ValueError(
            "writes: the write audit is produced only by write_range and cannot be authored; "
            "leave /writes untouched"
        )


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #

class PulseScoreGrid:
    """The July 2026 CSAT & QA Review workbook."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers --------------------------------------------------- #

    def _sheet(self, sheet_title: object) -> Tuple[Optional[Sheet], Optional[dict]]:
        if not isinstance(sheet_title, str) or not sheet_title.strip():
            return None, _invalid(
                "sheet_title: a sheet title string is required, e.g. 'Week 28' (see get_workbook)."
            )
        sheet = self.config.sheets.get(sheet_title)
        if sheet is None:
            return None, _invalid(f"Sheet not found: {sheet_title!r}")
        return sheet, None

    def _resolve(
        self, sheet_title: object, a1_range: object
    ) -> Tuple[Optional[Sheet], Optional[Tuple[int, int, int, int]], Optional[dict]]:
        sheet, failure = self._sheet(sheet_title)
        if failure is not None:
            return None, None, failure
        if not isinstance(a1_range, str) or not a1_range.strip():
            return None, None, _invalid(
                "a1_range: a closed A1 rectangle relative to the sheet is required, e.g. 'A5:G15'."
            )
        try:
            rect = _parse_a1(a1_range)
        except ValueError:
            return None, None, _invalid(f"Unable to parse range: '{sheet_title}'!{a1_range}")
        r1, c1, r2, c2 = rect
        if r2 > sheet.row_count or c2 > sheet.column_count:
            return (
                None,
                None,
                _invalid(
                    f"Range ({_a1(sheet_title, r1, c1, r2, c2)}) exceeds grid limits. "
                    f"Max rows: {sheet.row_count}, Max columns: {sheet.column_count}"
                ),
            )
        return sheet, rect, None

    def _locked_hit(
        self, sheet_title: str, rect: Tuple[int, int, int, int]
    ) -> Optional[ProtectedRange]:
        r1, c1, r2, c2 = rect
        for protected in self.config.protected_ranges:
            if protected.sheet_title != sheet_title:
                continue
            try:
                p1, q1, p2, q2 = _parse_a1(protected.range.split("!", 1)[1])
            except (ValueError, IndexError):
                continue
            if r1 <= p2 and p1 <= r2 and c1 <= q2 and q1 <= c2:
                return protected
        return None

    def _value_at(self, sheet_title: str, row: int, col: int) -> Scalar:
        cell = self.config.cells.get(_cell_key(sheet_title, row, col))
        if cell is None:
            return ""
        return json.loads(cell.raw_json)

    def _value_range(
        self, sheet_title: str, rect: Tuple[int, int, int, int], major_dimension: str
    ) -> dict:
        r1, c1, r2, c2 = rect
        matrix: List[List[Scalar]] = [
            [self._value_at(sheet_title, row, col) for col in range(c1, c2 + 1)]
            for row in range(r1, r2 + 1)
        ]
        while matrix and all(entry == "" for entry in matrix[-1]):
            matrix.pop()
        if matrix:
            width = len(matrix[0])
            while width > 0 and all(entry[width - 1] == "" for entry in matrix):
                width -= 1
            matrix = [entry[:width] for entry in matrix] if width else []
        if major_dimension == "COLUMNS" and matrix:
            matrix = [list(column) for column in zip(*matrix)]
        body = {"range": _a1(sheet_title, r1, c1, r2, c2), "majorDimension": major_dimension}
        if matrix:
            body["values"] = matrix
        return body

    def _used_range(self, sheet_title: str) -> str:
        rows: List[int] = []
        cols: List[int] = []
        for cell in self.config.cells.values():
            if cell.sheet_title == sheet_title:
                rows.append(cell.row)
                cols.append(cell.column)
        if not rows:
            return ""
        return _a1(sheet_title, min(rows), min(cols), max(rows), max(cols))

    def _dimension(self, value: object) -> Tuple[Optional[str], Optional[dict]]:
        if value is None:
            return "ROWS", None
        if not isinstance(value, str):
            return None, _invalid("major_dimension: 'ROWS' or 'COLUMNS' is required.")
        normalized = value.strip().upper()
        if normalized not in ("ROWS", "COLUMNS"):
            return None, _invalid(
                f"major_dimension: {value!r} is not supported; accepted values are 'ROWS' and 'COLUMNS'."
            )
        return normalized, None

    # -- tools -------------------------------------------------------------- #

    @tool
    def get_workbook(self) -> dict:
        """Describe the single July 2026 CSAT & QA Review workbook.

        Read-only structure dump taken before reading or writing a range: sheet titles and
        0-based indices, grid bounds, frozen rows, each sheet's current used extent and the A1
        rectangle of every locked region, plus the current revision. Serve one workbook, so no
        id argument is needed; never refuses.

        Args:
            None.

        Returns:
            Dict with spreadsheetId, properties (title, locale, timeZone), revision and sheets;
            each sheet carries properties, usedRange (e.g. "'Week 28'!A1:G26") and
            protectedRanges whose range strings are the read-only rectangles to avoid writing.
        """
        sheets = []
        for sheet in sorted(self.config.sheets.values(), key=lambda item: item.index):
            locks = [
                {
                    "protectedRangeId": protected.protected_range_id,
                    "description": protected.description,
                    "range": protected.range,
                    "warningOnly": protected.warning_only,
                }
                for protected in self.config.protected_ranges
                if protected.sheet_title == sheet.title
            ]
            sheets.append(
                {
                    "properties": {
                        "sheetId": sheet.sheet_id,
                        "title": sheet.title,
                        "index": sheet.index,
                        "gridProperties": {
                            "rowCount": sheet.row_count,
                            "columnCount": sheet.column_count,
                            "frozenRowCount": sheet.frozen_row_count,
                            "frozenColumnCount": sheet.frozen_column_count,
                        },
                    },
                    "usedRange": self._used_range(sheet.title),
                    "protectedRanges": locks,
                }
            )
        return {
            "spreadsheetId": self.config.spreadsheet_id,
            "properties": {
                "title": self.config.title,
                "locale": self.config.locale,
                "timeZone": self.config.time_zone,
            },
            "revision": self.config.revision,
            "sheets": sheets,
        }

    @tool
    def read_range(
        self,
        sheet_title: str,
        a1_range: str,
        major_dimension: Optional[str] = None,
    ) -> dict:
        """Read one rectangular range of stored cell values without changing anything.

        Use it to join case refs to the Week 28 QA/survey cells, to read the five summary cells
        back after writing, and to read locked reference regions (Definitions, the completed
        Week 27 block) — reads of locked cells always succeed. Values come back exactly as
        stored, with no coercion, rounding or formula evaluation; a stored 0 stays 0 and a
        blank survey cell stays "".

        Args:
            sheet_title: Exact sheet title from get_workbook: 'Week 28', 'Week 27' or 'Definitions'.
            a1_range: Closed inclusive rectangle relative to the sheet, e.g. 'A5:G15', 'C22:C26',
                '$A$5:$G$15' or a single cell 'C22'. Open-ended forms (A:G, 5:9) and a sheet
                prefix are refused.
            major_dimension: 'ROWS' (default) returns one array per sheet row; 'COLUMNS' returns
                one array per source column.

        Returns:
            Dict with the resolved range, majorDimension and row-major values; trailing blank
            rows and columns are trimmed, interior and leading blanks are "", and values is
            omitted when the whole rectangle is blank.
        """
        sheet, rect, failure = self._resolve(sheet_title, a1_range)
        if failure is not None:
            return failure
        dimension, failure = self._dimension(major_dimension)
        if failure is not None:
            return failure
        return self._value_range(sheet_title, rect, dimension)

    @tool
    def batch_read_ranges(
        self,
        ranges: List[Dict[str, str]],
        major_dimension: Optional[str] = None,
    ) -> dict:
        """Read several rectangles in one verification pass, in request order.

        Reads, for example, the case-ref/agent/QA/CSAT region together with the summary block,
        or Week 28 together with the locked Week 27 reference, so changed cells, untouched rows
        and protected cells can be compared in one pass. Uses the same canonical rules as
        read_range and never changes the revision or the write audit.

        Args:
            ranges: Ordered list of objects, each with 'sheet_title' (exact title from
                get_workbook) and 'a1_range' (closed rectangle such as 'F5:G15'); at least one
                entry is required.
            major_dimension: 'ROWS' (default) or 'COLUMNS', applied to every entry.

        Returns:
            Dict with spreadsheetId, the current revision and valueRanges holding one range,
            majorDimension and optional values object per requested entry. Any bad entry refuses
            the whole call with 400 and no valueRanges.
        """
        dimension, failure = self._dimension(major_dimension)
        if failure is not None:
            return failure
        if not isinstance(ranges, list) or not ranges:
            return _invalid(
                "ranges: a non-empty ordered list of {sheet_title, a1_range} objects is required."
            )
        resolved: List[Tuple[str, Tuple[int, int, int, int]]] = []
        for index, entry in enumerate(ranges):
            if not isinstance(entry, dict):
                return _invalid(f"ranges[{index}]: each entry must be an object with sheet_title and a1_range.")
            title = entry.get("sheet_title")
            a1_range = entry.get("a1_range")
            if not isinstance(title, str) or not title.strip():
                return _invalid(
                    f"ranges[{index}].sheet_title: an exact sheet title from get_workbook is "
                    "required, e.g. 'Week 28'."
                )
            if not isinstance(a1_range, str) or not a1_range.strip():
                return _invalid(
                    f"ranges[{index}].a1_range: a closed A1 rectangle relative to the sheet is "
                    "required, e.g. 'F5:G15'."
                )
            _sheet, rect, failure = self._resolve(title, a1_range)
            if failure is not None:
                return failure
            resolved.append((title, rect))
        return {
            "spreadsheetId": self.config.spreadsheet_id,
            "revision": self.config.revision,
            "valueRanges": [self._value_range(title, rect, dimension) for title, rect in resolved],
        }

    @tool
    def write_range(
        self,
        sheet_title: str,
        a1_range: str,
        values: List[List[Union[str, int, float, bool]]],
        value_input_option: str,
    ) -> dict:
        """Persist submitted scalars verbatim into a rectangular range and echo what was applied.

        Normally one call fills the five summary value cells C22:C26 on 'Week 28'; it may also
        correct a raw QA or survey cell. Every syntactically valid write to an unlocked
        rectangle returns HTTP-style 200 and is stored exactly as submitted (JSON string vs
        number vs boolean preserved, "" stores a blank), even if it lands on the wrong row or
        carries wrong numbers: nothing about the values' meaning is inspected and nothing is
        autocorrected. Each accepted write raises the revision by one and appends one audit
        record; a refused write changes nothing.

        Args:
            sheet_title: Exact target sheet title from get_workbook; 'Week 28' for the summary
                block and the score rows.
            a1_range: Closed inclusive target rectangle relative to the sheet, e.g. 'C22:C26',
                'A5:G5' or a single cell 'F7'; must lie inside the grid.
            values: 2-D array with one inner array per row of scalars (string, number or
                boolean; "" writes a blank; null is refused). Rows must be equal length and must
                not exceed the rectangle; a smaller payload writes only its top-left
                sub-rectangle and leaves the rest as it was.
            value_input_option: Only 'RAW' is accepted (store as entered, no parsing);
                'USER_ENTERED' is refused with 400 because coercion would break verbatim storage.

        Returns:
            Dict with spreadsheetId, updatedRange, updatedRows, updatedColumns, updatedCells,
            updatedData {range, majorDimension, values} echoing the applied values, and the new
            revision; a locked rectangle returns 403 PERMISSION_DENIED with no change.
        """
        sheet, rect, failure = self._resolve(sheet_title, a1_range)
        if failure is not None:
            return failure
        r1, c1, r2, c2 = rect

        if not isinstance(value_input_option, str) or value_input_option.strip().upper() != "RAW":
            return _invalid(
                "value_input_option: only 'RAW' is supported; values are stored exactly as "
                "submitted and never parsed or coerced."
            )

        if not isinstance(values, list) or not values:
            return _invalid(
                "values: a non-empty 2-D array of scalars is required, e.g. [[\"5\"], [\"4\"]]; "
                "\"\" writes a blank cell."
            )
        width: Optional[int] = None
        for row_index, row in enumerate(values):
            if not isinstance(row, list) or not row:
                return _invalid(
                    f"values[{row_index}]: each row must be a non-empty array of scalars."
                )
            if width is None:
                width = len(row)
            elif len(row) != width:
                return _invalid(
                    f"values[{row_index}]: all rows must have the same number of entries "
                    f"({width}); got {len(row)}."
                )
            for col_index, item in enumerate(row):
                if item is None:
                    return _invalid(
                        f"values[{row_index}][{col_index}]: null cannot be stored; use \"\" "
                        "for a blank cell."
                    )
                if isinstance(item, bool) or isinstance(item, str):
                    continue
                if isinstance(item, int):
                    continue
                if isinstance(item, float):
                    if not math.isfinite(item):
                        return _invalid(
                            f"values[{row_index}][{col_index}]: non-finite numbers cannot be stored."
                        )
                    continue
                return _invalid(
                    f"values[{row_index}][{col_index}]: only strings, numbers and booleans are "
                    "storable scalars."
                )
        height = len(values)
        assert width is not None

        requested = _a1(sheet_title, r1, c1, r2, c2)
        if height > r2 - r1 + 1:
            return _invalid(
                f"Requested writing within range [{requested}], but tried writing to row "
                f"[{r1 + height - 1}]."
            )
        if width > c2 - c1 + 1:
            return _invalid(
                f"Requested writing within range [{requested}], but tried writing to column "
                f"[{_col_letters(c1 + width - 1)}]."
            )

        locked = self._locked_hit(sheet_title, rect)
        if locked is not None:
            return _denied(
                f"Attempted to modify a protected cell or object at {locked.range}. Please "
                "contact the spreadsheet owner to remove protection if you need to edit."
            )

        new_cells = dict(self.config.cells)
        prior: List[List[Scalar]] = []
        for row_offset in range(height):
            prior_row: List[Scalar] = []
            for col_offset in range(width):
                row = r1 + row_offset
                col = c1 + col_offset
                key = _cell_key(sheet_title, row, col)
                existing = new_cells.get(key)
                prior_row.append("" if existing is None else json.loads(existing.raw_json))
                item = values[row_offset][col_offset]
                if isinstance(item, str) and item == "":
                    new_cells.pop(key, None)
                else:
                    new_cells[key] = Cell(
                        address=key,
                        sheet_title=sheet_title,
                        row=row,
                        column=col,
                        raw_json=json.dumps(item),
                    )
            prior.append(prior_row)

        applied_a1 = _a1(sheet_title, r1, c1, r1 + height - 1, c1 + width - 1)
        submitted: List[List[Scalar]] = [list(row) for row in values]
        now = _parse_instant(self.config.current_time)
        record = WriteRecord(
            revision=self.config.revision + 1,
            sheet_title=sheet_title,
            a1_range=applied_a1,
            updated_rows=height,
            updated_columns=width,
            updated_cells=height * width,
            submitted_values=submitted,
            prior_values=prior,
            written_at=_format_utc(now),
            written_at_denver=_format_denver(now),
        )

        candidate = self.config.model_copy(deep=True)
        candidate.cells = new_cells
        candidate.revision = record.revision
        candidate.writes = list(self.config.writes) + [record]
        self.config = MainModel(**candidate.model_dump())

        return {
            "spreadsheetId": self.config.spreadsheet_id,
            "updatedRange": applied_a1,
            "updatedRows": height,
            "updatedColumns": width,
            "updatedCells": height * width,
            "updatedData": {
                "range": applied_a1,
                "majorDimension": "ROWS",
                "values": submitted,
            },
            "revision": self.config.revision,
        }

    @tool
    def list_writes(
        self,
        sheet_title: Optional[str] = None,
        a1_range: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> dict:
        """List the write audit newest first, with submitted and prior values per write.

        Identifies an accidental write to the wrong unlocked row, recovers the exact prior
        values that rectangle held, and names the authoritative revision of a cell after a
        corrective write: the highest revision wins and superseded writes are never removed.
        Read-only; refused writes leave no record.

        Args:
            sheet_title: Optional filter, an exact title such as 'Week 28'; omit for all sheets.
            a1_range: Optional filter, a closed rectangle relative to sheet_title; only writes
                whose rectangle intersects it are returned. Requires sheet_title.
            limit: Maximum records returned, 1-100, newest first; default 20.

        Returns:
            Dict with spreadsheetId, the current revision and writes holding revision,
            sheet_title, a1_range, updated counts, submitted_values, prior_values ("" where a
            cell was blank), written_at (UTC) and written_at_denver.
        """
        if limit is None:
            effective_limit = 20
        elif isinstance(limit, bool) or not isinstance(limit, int):
            return _invalid("limit: an integer between 1 and 100 is required.")
        else:
            effective_limit = limit
        if effective_limit < 1 or effective_limit > 100:
            return _invalid(
                f"limit: {effective_limit} is outside the accepted range 1-100."
            )

        filter_rect: Optional[Tuple[int, int, int, int]] = None
        if a1_range is not None and (not isinstance(a1_range, str) or not a1_range.strip()):
            return _invalid("a1_range: a closed A1 rectangle string is required when supplied.")
        if a1_range is not None and sheet_title is None:
            return _invalid(
                "a1_range: a sheet_title is required when filtering by a1_range "
                "(e.g. sheet_title='Week 28', a1_range='C22:C26')."
            )
        if sheet_title is not None:
            _sheet, failure = self._sheet(sheet_title)
            if failure is not None:
                return failure
            if a1_range is not None:
                _sheet, filter_rect, failure = self._resolve(sheet_title, a1_range)
                if failure is not None:
                    return failure

        records = list(reversed(self.config.writes))
        selected: List[WriteRecord] = []
        for record in records:
            if sheet_title is not None and record.sheet_title != sheet_title:
                continue
            if filter_rect is not None:
                try:
                    w1, wc1, w2, wc2 = _parse_a1(record.a1_range.split("!", 1)[1])
                except (ValueError, IndexError):
                    # Never hide an audit record behind an unparsable stored rectangle:
                    # surface it so the edit it describes can still be identified and recovered.
                    write_rect: Optional[Tuple[int, int, int, int]] = None
                else:
                    write_rect = (w1, wc1, w2, wc2)
                if write_rect is not None:
                    f1, fc1, f2, fc2 = filter_rect
                    if not (
                        write_rect[0] <= f2
                        and f1 <= write_rect[2]
                        and write_rect[1] <= fc2
                        and fc1 <= write_rect[3]
                    ):
                        continue
            selected.append(record)
            if len(selected) >= effective_limit:
                break

        return {
            "spreadsheetId": self.config.spreadsheet_id,
            "revision": self.config.revision,
            "writes": [record.model_dump() for record in selected],
        }


TOOL_CLASS = PulseScoreGrid
