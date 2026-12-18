"""AfterGrid — Pine & Parcel's July 2026 Post-Sale Compensation Review workbook.

One workbook modelled on Google Sheets API v4 range semantics: arbitrary A1 rectangular
reads and writes, verbatim persistence of accepted writes, cell-level inspection and an
append-only write log. The workbook validates nothing about business correctness.
"""

import math
import re
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool

SPREADSHEET_ID = "1PnP-CompRev-Jul2026"
WORKBOOK_TITLE = "July 2026 Post-Sale Compensation Review"
ACTOR = "compensation.analyst@pinneparcel.example"
OPENING_TIME = "2026-07-20T14:00:00+00:00"

CLAIM_STATUS_CODES = ["PENDING", "ELIGIBLE", "CANCELLED", "DUPLICATE", "PAID"]
RESOLUTION_CODES = ["REFUND", "REPLACEMENT", "STORE_CREDIT", "DENY"]
REASON_CODES = ["DAMAGED", "LATE_DELIVERY", "MISSING_ITEM", "WRONG_ITEM", "GOODWILL"]

MONEY_PATTERN = "#,##0.00"
GENERAL_PATTERN = "General"

Scalar = Union[str, int, float, bool]


class _RangeError(ValueError):
    """Raised when an A1 range cannot be parsed or does not fit the tab grid."""


def _err(code: int, message: str, status: str) -> dict:
    return {"error": {"code": code, "message": message, "status": status}}


# --------------------------------------------------------------------------- models


class EnteredValue(BaseModel):
    """Exactly one stored scalar of a cell: text, number or boolean."""

    string_value: Optional[str] = Field(default=None, description="Stored text, kept exactly as entered.")
    number_value: Optional[Union[int, float]] = Field(default=None, description="Stored numeric scalar.")
    bool_value: Optional[bool] = Field(default=None, description="Stored boolean scalar.")

    @model_validator(mode="after")
    def _one_scalar(self) -> "EnteredValue":
        present = [v for v in (self.string_value, self.number_value, self.bool_value) if v is not None]
        if len(present) != 1:
            raise ValueError("a cell value holds exactly one of string_value, number_value or bool_value")
        return self


class NumberFormat(BaseModel):
    """Display format of a cell: NUMBER with a General or #,##0.00 pattern."""

    type: Literal["NUMBER"] = Field(default="NUMBER", description="Format family; always NUMBER here.")
    pattern: str = Field(default=GENERAL_PATTERN, description="'General' or '#,##0.00'.")


class DataValidation(BaseModel):
    """Advisory, non-strict one-of-list chip shown on a code column."""

    type: Literal["ONE_OF_LIST"] = Field(default="ONE_OF_LIST", description="Only ONE_OF_LIST is used.")
    values: List[str] = Field(default_factory=list, description="Advisory code list; a write outside it is still stored.")
    strict: bool = Field(default=False, description="Always false: the chip never rejects a write.")


class GridCell(BaseModel):
    """Internal stored content of one addressed, non-blank cell."""

    a1: str = Field(description="Sheet-qualified address such as Review!N8.")
    user_entered_value: EnteredValue = Field(description="What was stored, verbatim.")
    effective_value: EnteredValue = Field(description="Value used by unformatted reads; formulas are never evaluated.")
    formatted_value: str = Field(description="Display text used by formatted reads and value lookup.")
    number_format: NumberFormat = Field(default_factory=NumberFormat, description="Column display format.")
    data_validation: Optional[DataValidation] = Field(default=None, description="Advisory chip on J, M and O of Review.")


class WriteLogEntry(BaseModel):
    """One append-only record of an accepted write."""

    seq: int = Field(ge=1, description="Monotonic 1-based sequence number.")
    recorded_at: str = Field(description="ISO-8601 UTC timestamp of the write, never before opening.")
    actor: str = Field(default=ACTOR, description="Signed-in operator of the workbook.")
    spreadsheet_id: str = Field(default=SPREADSHEET_ID, description="Workbook the write landed in.")
    sheet_title: str = Field(description="Tab that was written.")
    request_range: str = Field(description="Range as submitted, normalized with the sheet prefix.")
    updated_range: str = Field(description="Actual extent covered by the payload.")
    updated_rows: int = Field(ge=1, description="Row count of the written extent.")
    updated_columns: int = Field(ge=1, description="Column count of the written extent.")
    updated_cells: int = Field(ge=1, description="updated_rows x updated_columns.")
    input_option: Literal["RAW", "USER_ENTERED"] = Field(description="Input option submitted with the write.")
    written_values: List[List[Scalar]] = Field(description="Matrix exactly as persisted after the input option was applied.")
    previous_values: List[List[Scalar]] = Field(description="Matrix of the cells before the write, for restoration.")


class Sheet(BaseModel):
    """One tab of the workbook; its title and grid bounds qualify every A1 range."""

    sheet_id: int = Field(description="Numeric tab id (0 for Review).")
    title: str = Field(description="Unique tab title used as sheet_title: Review or Codes.")
    index: int = Field(ge=0, description="Zero-based tab order.")
    row_count: int = Field(ge=1, description="Grid height; ranges beyond it are refused.")
    column_count: int = Field(ge=1, description="Grid width; ranges beyond it are refused.")
    frozen_row_count: int = Field(default=0, ge=0, description="Pinned rows above the scroll area.")
    frozen_column_count: int = Field(default=0, ge=0, description="Pinned columns at the left.")


class Spreadsheet(BaseModel):
    """Properties of the single workbook."""

    spreadsheet_id: str = Field(default=SPREADSHEET_ID, description="Stable workbook id.")
    title: str = Field(default=WORKBOOK_TITLE, description="Display name of the workbook.")
    locale: str = Field(default="en_US", description="Locale of displayed values.")
    time_zone: str = Field(default="America/New_York", description="Reporting time zone of the workbook.")


# --------------------------------------------------------------------- A1 mechanics


def _index_to_col(index: int) -> str:
    letters = ""
    value = index
    while value > 0:
        value, rem = divmod(value - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def _col_to_index(letters: str) -> int:
    value = 0
    for ch in letters.upper():
        value = value * 26 + (ord(ch) - 64)
    return value


def _rect_a1(rect: Tuple[int, int, int, int]) -> str:
    r1, c1, r2, c2 = rect
    start = f"{_index_to_col(c1)}{r1}"
    if r1 == r2 and c1 == c2:
        return start
    return f"{start}:{_index_to_col(c2)}{r2}"


def _range_label(sheet: Sheet, rect: Tuple[int, int, int, int]) -> str:
    title = sheet.title
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", title):
        title = "'" + title.replace("'", "''") + "'"
    return f"{title}!{_rect_a1(rect)}"


def _split_prefix(spec: str) -> Tuple[str, str]:
    text = spec.strip()
    if not text:
        raise _RangeError(f"Unable to parse range: {spec}")
    if "!" in text:
        prefix, body = text.split("!", 1)
        prefix = prefix.strip()
        if len(prefix) >= 2 and prefix[0] == "'" and prefix[-1] == "'":
            prefix = prefix[1:-1].replace("''", "'")
        return prefix, body.strip()
    return "", text


def _parse_side(part: str, spec: str) -> Tuple[Optional[int], Optional[int]]:
    cleaned = part.replace("$", "").strip()
    match = re.fullmatch(r"([A-Za-z]{1,3})?([0-9]{1,7})?", cleaned)
    if match is None or (match.group(1) is None and match.group(2) is None):
        raise _RangeError(f"Unable to parse range: {spec}")
    col = _col_to_index(match.group(1)) if match.group(1) else None
    row = int(match.group(2)) if match.group(2) else None
    return col, row


def _parse_rect(sheet: Sheet, spec: str) -> Tuple[int, int, int, int]:
    """Parse an A1 spec into a 1-based inclusive (row1, col1, row2, col2) rectangle."""
    prefix, body = _split_prefix(spec)
    if prefix and prefix.lower() != sheet.title.lower():
        raise _RangeError(f"Unable to parse range: {spec}")
    if not body:
        raise _RangeError(f"Unable to parse range: {spec}")
    parts = body.split(":")
    if len(parts) > 2:
        raise _RangeError(f"Unable to parse range: {spec}")
    c1, r1 = _parse_side(parts[0], spec)
    if len(parts) == 2:
        c2, r2 = _parse_side(parts[1], spec)
    else:
        if c1 is None or r1 is None:
            raise _RangeError(f"Unable to parse range: {spec}")
        c2, r2 = c1, r1
    if c1 is not None and c2 is not None and r1 is not None and r2 is not None:
        pass
    elif c1 is not None and c2 is not None and r1 is None and r2 is None:
        r1, r2 = 1, sheet.row_count
    elif r1 is not None and r2 is not None and c1 is None and c2 is None:
        c1, c2 = 1, sheet.column_count
    else:
        raise _RangeError(f"Unable to parse range: {spec}")
    if c2 < c1 or r2 < r1:
        raise _RangeError(f"Unable to parse range: {spec}")
    if r1 < 1 or c1 < 1 or r2 > sheet.row_count or c2 > sheet.column_count:
        raise _RangeError(
            f"Range {_range_label(sheet, (r1, c1, r2, c2))} exceeds grid bounds "
            f"({sheet.row_count} rows x {sheet.column_count} columns)"
        )
    return (r1, c1, r2, c2)


# ------------------------------------------------------------------------- formatting


def _format_scalar(scalar: Scalar, pattern: str) -> str:
    if isinstance(scalar, bool):
        return "TRUE" if scalar else "FALSE"
    if isinstance(scalar, (int, float)):
        if pattern == MONEY_PATTERN:
            return f"{float(scalar):,.2f}"
        if isinstance(scalar, float):
            if scalar.is_integer():
                return str(int(scalar))
            return repr(scalar)
        return str(scalar)
    return str(scalar)


def _number_format_for(sheet_title: str, col: int) -> NumberFormat:
    if sheet_title == "Review" and col in (12, 14):
        return NumberFormat(type="NUMBER", pattern=MONEY_PATTERN)
    return NumberFormat(type="NUMBER", pattern=GENERAL_PATTERN)


def _validation_for(sheet_title: str, col: int) -> Optional[DataValidation]:
    if sheet_title != "Review":
        return None
    if col == 10:
        return DataValidation(values=list(REASON_CODES))
    if col == 13:
        return DataValidation(values=list(RESOLUTION_CODES))
    if col == 15:
        return DataValidation(values=list(CLAIM_STATUS_CODES))
    return None


def _build_cell(sheet_title: str, row: int, col: int, scalar: Scalar) -> GridCell:
    if isinstance(scalar, bool):
        entered = EnteredValue(bool_value=scalar)
    elif isinstance(scalar, (int, float)):
        entered = EnteredValue(number_value=scalar)
    else:
        entered = EnteredValue(string_value=str(scalar))
    fmt = _number_format_for(sheet_title, col)
    return GridCell(
        a1=f"{sheet_title}!{_index_to_col(col)}{row}",
        user_entered_value=entered,
        effective_value=entered.model_copy(deep=True),
        formatted_value=_format_scalar(scalar, fmt.pattern),
        number_format=fmt,
        data_validation=_validation_for(sheet_title, col),
    )


def _stored_scalar(cell: GridCell) -> Scalar:
    entered = cell.effective_value
    if entered.string_value is not None:
        return entered.string_value
    if entered.number_value is not None:
        return entered.number_value
    return bool(entered.bool_value)


def _entered_json(entered: EnteredValue) -> dict:
    if entered.string_value is not None:
        return {"stringValue": entered.string_value}
    if entered.number_value is not None:
        return {"numberValue": entered.number_value}
    return {"boolValue": bool(entered.bool_value)}


def _clean_payload(values) -> Tuple[List[List[Union[str, int, float, bool, None]]], Optional[str]]:
    """Validate the JSON shape of a write payload; return (payload, problem)."""
    if not isinstance(values, list) or not values:
        return [], "values must be a non-empty rectangular 2-D array of scalars"
    rows: List[List[Union[str, int, float, bool, None]]] = []
    width: Optional[int] = None
    for row_index, row in enumerate(values):
        if not isinstance(row, list) or not row:
            return [], f"values[{row_index}] must be a non-empty array of scalars"
        if width is None:
            width = len(row)
        elif len(row) != width:
            return [], (
                f"values[{row_index}] holds {len(row)} cells but values[0] holds {width}; "
                "values must be rectangular"
            )
        cleaned: List[Union[str, int, float, bool, None]] = []
        for col_index, cell in enumerate(row):
            if cell is None or isinstance(cell, (str, bool)):
                cleaned.append(cell)
            elif isinstance(cell, int):
                cleaned.append(cell)
            elif isinstance(cell, float):
                if not math.isfinite(cell):
                    return [], f"values[{row_index}][{col_index}] must be a finite number"
                cleaned.append(cell)
            else:
                return [], (
                    f"values[{row_index}][{col_index}] must be a string, number, boolean or null"
                )
        rows.append(cleaned)
    return rows, None


def _normalize_input(raw: Union[str, int, float, bool, None], input_option: str) -> Optional[Scalar]:
    """Apply the input option to one submitted cell; None means the cell is cleared."""
    if raw is None:
        return None
    if isinstance(raw, str):
        if raw == "":
            return None
        if input_option == "USER_ENTERED":
            text = raw.strip()
            if re.fullmatch(r"-?(\d+(\.\d+)?|\.\d+)", text):
                return float(text) if "." in text else int(text)
            if text.upper() == "TRUE":
                return True
            if text.upper() == "FALSE":
                return False
        return raw
    return raw


def _overlaps(left: Tuple[int, int, int, int], right: Tuple[int, int, int, int]) -> bool:
    lr1, lc1, lr2, lc2 = left
    rr1, rc1, rr2, rc2 = right
    return lr1 <= rr2 and rr1 <= lr2 and lc1 <= rc2 and rc1 <= lc2


# --------------------------------------------------------------------------- fixtures

_REVIEW_HEADER = [
    "claim_id",
    "claim_date",
    "order_reference",
    "line_number",
    "sku",
    "item_description",
    "customer_name",
    "customer_email",
    "units_in_claim",
    "reason_code",
    "existing_credit_id",
    "existing_credit_usd",
    "resolution_code",
    "amount_usd",
    "claim_status",
    "analyst_note",
]

_REVIEW_ROWS: List[Tuple[Union[str, int, float, None], ...]] = [
    (
        "CMP-2026-0625-008", "2026-06-25", "PP-104012", 1, "CUSH-OTM-GRY-2",
        "Outdoor Cushion, Grey, 2-pack", "Omar Haddad", "omar.haddad@example.com", 1,
        "DAMAGED", "CR-2026-0581", 58.0, "REFUND", 58.0, "PAID",
        "Prior credit CR-2026-0581 applied; USD 58.00 paid in the 2026-06-30 payout run.",
    ),
    (
        "CMP-2026-0701-004", "2026-07-01", "PP-104315", 1, "LMP-BRS-BLK",
        "Brass Table Lamp, Black", "Lena Ortiz", "lena.ortiz@example.com", 1,
        "WRONG_ITEM", None, 0.0, "DENY", 0.0, "CANCELLED",
        "Customer withdrew the claim on 2026-07-03; no payment due.",
    ),
    (
        "CMP-2026-0709-019", "2026-07-09", "PP-104301", 2, "PLANTER-CRM-12",
        "Ceramic Planter, Cream, 12 in", "Daniel Okafor", "daniel.okafor@example.com", 1,
        "MISSING_ITEM", None, 0.0, None, None, "PENDING",
        "Waiting on warehouse receipt confirmation.",
    ),
    (
        "CMP-2026-0711-027", "2026-07-11", "PP-104455", 1, "RUG-WOOL-5X8",
        "Wool Area Rug, 5x8", "Priya Raman", "priya.raman@example.com", 1,
        "LATE_DELIVERY", None, 0.0, None, None, "PENDING",
        "Carrier scan review still open.",
    ),
    (
        "CMP-2026-0713-030", "2026-07-13", "PP-104708", 1, "HOSE-50FT",
        "Garden Hose, 50 ft", "Marcus Webb", "marcus.webb@example.com", 1,
        "DAMAGED", None, 0.0, "REFUND", 34.5, "ELIGIBLE",
        "Decision recorded 2026-07-14; scheduled for the 2026-07-20 payout run.",
    ),
    (
        "CMP-2026-0714-036", "2026-07-14", "PP-103915", 1, "MUG-STN-4PK",
        "Stoneware Mug Set, 4-pack", "Maya Chen", "maya.chen.home@example.com", 1,
        "GOODWILL", None, 0.0, None, None, "PENDING",
        "Same-name customer on a different order; no prior credit and not part of PP-104882.",
    ),
    (
        "CMP-2026-0715-042", "2026-07-15", "PP-104882", 2, "DUV-LIN-SG-Q",
        "Linen Duvet Cover, Sage, Queen", "Maya Chen", "maya.chen@example.com", 2,
        "DAMAGED", "CR-2026-0650", 129.0, None, None, "PENDING",
        "Complaints C-2026-0715-118 and C-2026-0718-204 cover line 2; the 2026-07-18 "
        "follow-up is a duplicate on the same line. Unit 2 returned DAMAGED on WR-2026-1184 "
        "under RA-2026-0771 (received 2026-07-17). Unit 1 already credited CR-2026-0650 "
        "USD 129.00 and is excluded.",
    ),
    (
        "CMP-2026-0716-051", "2026-07-16", "PP-104907", 1, "SOAP-DISP-3",
        "Soap Dispenser, 3-pack", "Tomas Vega", "tomas.vega@example.com", 1,
        "WRONG_ITEM", None, 0.0, None, None, "PENDING",
        "Replacement requested; waiting on stock check.",
    ),
    (
        "CMP-2026-0717-063", "2026-07-17", "PP-104950", 3, "GRILL-CVR-BLK",
        "Grill Cover, Black", "Aisha Bello", "aisha.bello@example.com", 1,
        "GOODWILL", None, 0.0, None, None, "PENDING",
        "Unrelated to PP-104882; queued for the August review.",
    ),
]

_CODES_HEADER = ["code_set", "code", "description"]

_CODES_ROWS: List[Tuple[str, str, str]] = [
    ("claim_status", "PENDING", "Claim is open and no decision has been recorded."),
    ("claim_status", "ELIGIBLE", "Claim is approved for the payout run."),
    ("claim_status", "CANCELLED", "Claim was withdrawn and needs no payment."),
    ("claim_status", "DUPLICATE", "Claim repeats a unit that already has a credit."),
    ("claim_status", "PAID", "Claim amount has already been paid out."),
    ("resolution", "REFUND", "Return the money to the original payment method."),
    ("resolution", "REPLACEMENT", "Ship a replacement unit instead of money."),
    ("resolution", "STORE_CREDIT", "Merchant credit instead of cash."),
    ("resolution", "DENY", "No compensation is granted."),
    ("compensation_reason", "DAMAGED", "Item arrived damaged."),
    ("compensation_reason", "LATE_DELIVERY", "Delivery arrived after the promised date."),
    ("compensation_reason", "MISSING_ITEM", "Item was missing from the shipment."),
    ("compensation_reason", "WRONG_ITEM", "A different item was shipped."),
    ("compensation_reason", "GOODWILL", "Courtesy compensation with no defect."),
]


def _default_sheets() -> Dict[str, Sheet]:
    review = Sheet(sheet_id=0, title="Review", index=0, row_count=200, column_count=16,
                   frozen_row_count=1, frozen_column_count=1)
    codes = Sheet(sheet_id=2026071500, title="Codes", index=1, row_count=40, column_count=3,
                  frozen_row_count=1, frozen_column_count=0)
    return {"Review": review, "Codes": codes}


def _default_cells() -> Dict[str, GridCell]:
    sheets = {sheet.title: sheet for sheet in _default_sheets().values()}
    cells: Dict[str, GridCell] = {}
    review = sheets["Review"]
    for offset, name in enumerate(_REVIEW_HEADER, start=1):
        cell = _build_cell(review.title, 1, offset, name)
        cells[cell.a1] = cell
    for row_offset, row in enumerate(_REVIEW_ROWS, start=2):
        for col_offset, value in enumerate(row, start=1):
            if value is None:
                continue
            cell = _build_cell(review.title, row_offset, col_offset, value)
            cells[cell.a1] = cell
    codes = sheets["Codes"]
    for offset, name in enumerate(_CODES_HEADER, start=1):
        cell = _build_cell(codes.title, 1, offset, name)
        cells[cell.a1] = cell
    for row_offset, row in enumerate(_CODES_ROWS, start=2):
        for col_offset, value in enumerate(row, start=1):
            cell = _build_cell(codes.title, row_offset, col_offset, value)
            cells[cell.a1] = cell
    return cells


class AfterGridState(BaseModel):
    """Complete state of the workbook: properties, tabs, stored cells and write log."""

    current_time: str = Field(default=OPENING_TIME, description="Environment clock; reads and writes never advance it.")
    spreadsheet: Spreadsheet = Field(default_factory=Spreadsheet, description="Workbook properties.")
    sheets: Dict[str, Sheet] = Field(default_factory=_default_sheets, description="Tabs keyed by title.")
    cells: Dict[str, GridCell] = Field(default_factory=_default_cells, description="Non-blank cells keyed by sheet-qualified A1.")
    write_log: Dict[str, WriteLogEntry] = Field(default_factory=dict, description="Append-only write history keyed by seq.")
    log_seq: int = Field(default=0, ge=0, description="Runtime-owned counter of the last write-log sequence number.")


# ---------------------------------------------------------------- authoring policy

AUTHORING_POLICY = {
    "seed": [
        "/spreadsheet/title",
        "/spreadsheet/locale",
        "/spreadsheet/time_zone",
        "/sheets",
        "/cells",
    ],
    "advance": [],
    "protected": [
        "/spreadsheet/spreadsheet_id",
        "/write_log",
        "/log_seq",
    ],
    "collections": {
        "/sheets": {"key": "title"},
        "/cells": {"key": "a1"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the domain invariants Seed/Advance cannot break: identity, grid addresses, claim ids, log."""
    before_spreadsheet = before.get("spreadsheet") or {}
    after_spreadsheet = after.get("spreadsheet") or {}
    if (
        before_spreadsheet.get("spreadsheet_id") is not None
        and after_spreadsheet.get("spreadsheet_id") != before_spreadsheet.get("spreadsheet_id")
    ):
        raise ValueError(
            "spreadsheet.spreadsheet_id is immutable; accepted value: "
            f"{before_spreadsheet.get('spreadsheet_id')!r}"
        )
    if "write_log" in before and (after.get("write_log") or {}) != (before.get("write_log") or {}):
        raise ValueError(
            "write_log is append-only and only update_range may append to it; Seed/Advance may not add, "
            "rewrite or remove entries"
        )
    if "log_seq" in before and after.get("log_seq") != before.get("log_seq"):
        raise ValueError(
            "log_seq is a runtime-owned counter; accepted value: "
            f"{before.get('log_seq')!r}"
        )
    sheets = after.get("sheets") or {}
    titles = list(sheets.keys())
    if "Review" not in titles or "Codes" not in titles:
        raise ValueError(f"sheets must keep the fixed tabs Review and Codes; found {sorted(titles)}")
    for title in titles:
        if (sheets[title] or {}).get("title") != title:
            raise ValueError(
                f"sheets[{title!r}].title must equal its key; accepted value: {title!r}"
            )
    cells = after.get("cells") or {}
    for key in sorted(cells.keys()):
        cell = cells[key] or {}
        if cell.get("a1") != key:
            raise ValueError(
                f"cells[{key!r}].a1 must equal its key; accepted value: {key!r}"
            )
        head, _, address = key.partition("!")
        if head not in titles:
            raise ValueError(
                f"cells[{key!r}].a1 names unknown tab {head!r}; accepted tabs: {sorted(titles)}"
            )
        try:
            rect = _parse_rect(Sheet(**sheets[head]), address)
        except _RangeError as exc:
            raise ValueError(f"cells[{key!r}].a1 is not a usable single-cell address: {exc}") from None
        if rect[0] != rect[2] or rect[1] != rect[3]:
            raise ValueError(
                f"cells[{key!r}].a1 must address exactly one cell, e.g. {head}!A1"
            )
        entered = cell.get("user_entered_value") or {}
        pattern = ((cell.get("number_format") or {}).get("pattern")) or GENERAL_PATTERN
        scalar = entered.get("string_value")
        if scalar is None and entered.get("number_value") is None:
            scalar = entered.get("bool_value")
        if scalar is not None and cell.get("formatted_value") != _format_scalar(scalar, pattern):
            raise ValueError(
                f"cells[{key!r}].formatted_value must display the stored value "
                f"{_format_scalar(scalar, pattern)!r}"
            )
    seen_claim_ids: List[str] = []
    for key in sorted(cells.keys()):
        head, _, address = key.partition("!")
        match = re.fullmatch(r"A([0-9]+)", address)
        if head != "Review" or match is None or int(match.group(1)) < 2:
            continue
        entered = (cells[key] or {}).get("user_entered_value") or {}
        claim_id = entered.get("string_value")
        if claim_id is None:
            continue
        if claim_id in seen_claim_ids:
            raise ValueError(
                f"cells[{key!r}] repeats claim_id {claim_id!r}; claim ids must stay workbook-unique"
            )
        seen_claim_ids.append(claim_id)


# ------------------------------------------------------------------------ environment


class AfterGrid:
    """Pine & Parcel's July 2026 Post-Sale Compensation Review workbook."""

    def __init__(self, config: dict):
        self.config = AfterGridState(**config)

    # ---------------------------------------------------------------- helpers
    def _sheet(self, sheet_title: str) -> Optional[Sheet]:
        return self.config.sheets.get(sheet_title)

    def _cell(self, sheet_title: str, row: int, col: int) -> Optional[GridCell]:
        return self.config.cells.get(f"{sheet_title}!{_index_to_col(col)}{row}")

    def _render(self, cell: Optional[GridCell], render_option: str) -> Scalar:
        if cell is None:
            return ""
        if render_option == "UNFORMATTED_VALUE":
            return _stored_scalar(cell)
        return cell.formatted_value

    def _cell_data(self, cell: Optional[GridCell]) -> dict:
        if cell is None:
            return {}
        payload: dict = {
            "userEnteredValue": _entered_json(cell.user_entered_value),
            "effectiveValue": _entered_json(cell.effective_value),
            "formattedValue": cell.formatted_value,
            "userEnteredFormat": {
                "numberFormat": {"type": cell.number_format.type, "pattern": cell.number_format.pattern}
            },
        }
        if cell.data_validation is not None:
            payload["dataValidation"] = {
                "type": cell.data_validation.type,
                "values": list(cell.data_validation.values),
                "strict": cell.data_validation.strict,
            }
        return payload

    def _stamp(self) -> str:
        now = _utc(self.config.current_time)
        stamps = [_utc(entry.recorded_at) for entry in self.config.write_log.values()]
        if stamps:
            latest = max(stamps)
            if now < latest:
                now = latest
        return _zulu(now)

    def _range_or_error(
        self, sheet_title: str, a1_range: str
    ) -> Tuple[Optional[Sheet], Optional[Tuple[int, int, int, int]], Optional[dict]]:
        if not isinstance(sheet_title, str) or not isinstance(a1_range, str):
            return None, None, _err(
                400, "sheet_title and a1_range must be strings", "INVALID_ARGUMENT"
            )
        sheet = self._sheet(sheet_title)
        if sheet is None:
            return None, None, _err(
                400, f"Unable to parse range: {sheet_title}!{a1_range}", "INVALID_ARGUMENT"
            )
        try:
            rect = _parse_rect(sheet, a1_range)
        except _RangeError as exc:
            return None, None, _err(400, str(exc), "INVALID_ARGUMENT")
        return sheet, rect, None

    def _require_sheet(self, sheet_title: str) -> Tuple[Optional[Sheet], Optional[dict]]:
        if not isinstance(sheet_title, str):
            return None, _err(400, "sheet_title must be a string", "INVALID_ARGUMENT")
        sheet = self._sheet(sheet_title)
        if sheet is None:
            return None, _err(400, f"Unknown sheet title: {sheet_title}", "INVALID_ARGUMENT")
        return sheet, None

    # ------------------------------------------------------------------ tools
    @tool
    def get_spreadsheet_metadata(self) -> dict:
        """Return the workbook id, its properties and every tab's title, sheetId and grid bounds.

        Preconditions: the workbook is already open and singular, so no arguments are needed.
        This is a pure read that never returns cell content and never fails.

        Returns:
            dict with spreadsheetId, properties (title, locale, timeZone) and sheets[] each holding
            sheetId, title, index and gridProperties (rowCount, columnCount, frozenRowCount,
            frozenColumnCount). Use a tab title and its bounds here to compose ranges for
            read_range, read_grid_data, update_range or find_cells.
        """
        spreadsheet = self.config.spreadsheet
        sheets = sorted(self.config.sheets.values(), key=lambda sheet: sheet.index)
        return {
            "spreadsheetId": spreadsheet.spreadsheet_id,
            "properties": {
                "title": spreadsheet.title,
                "locale": spreadsheet.locale,
                "timeZone": spreadsheet.time_zone,
            },
            "sheets": [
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
                    }
                }
                for sheet in sheets
            ],
        }


    @tool
    def read_range(
        self,
        sheet_title: str,
        a1_range: str,
        value_render_option: Literal["FORMATTED_VALUE", "UNFORMATTED_VALUE", "FORMULA"] = "FORMATTED_VALUE",
        major_dimension: Literal["ROWS", "COLUMNS"] = "ROWS",
    ) -> dict:
        """Read a rectangular A1 range of stored cells and echo the normalized range.

        Preconditions: sheet_title must be an existing tab title reported by
        get_spreadsheet_metadata (Review is A-P over 200 rows, Codes is A-C over 40 rows) and
        a1_range must parse as A1, A1:C3, a single cell, a full column such as M:M, a row block
        such as 1:5, or the same spec with a matching 'Review'! prefix. Pure read: no cell,
        write-log entry or clock value changes. Trailing all-blank rows and columns are trimmed
        and interior blanks read as "".

        Args:
            sheet_title: Tab to read, either Review or Codes.
            a1_range: A1 range inside that tab, e.g. M8:O8, N8, A1:P10, M:M, 1:5.
            value_render_option: FORMATTED_VALUE (default; display text, so a 129 in a #,##0.00
                column reads "129.00"), UNFORMATTED_VALUE (stored scalars: number, boolean or
                text) or FORMULA (same as FORMATTED_VALUE because no formula is evaluated).
            major_dimension: ROWS (default) or COLUMNS to transpose the returned matrix.

        Returns:
            dict with range, majorDimension and values (values omitted when every cell in the
            range is blank). Use it as the independent readback of a claim row, the same-name
            decoy row, the cancelled row or the Codes vocabulary. Malformed or unknown-sheet
            ranges return a 400 INVALID_ARGUMENT error envelope and change nothing.
        """
        if value_render_option not in ("FORMATTED_VALUE", "UNFORMATTED_VALUE", "FORMULA"):
            return _err(400, f"Invalid valueRenderOption: {value_render_option}", "INVALID_ARGUMENT")
        if major_dimension not in ("ROWS", "COLUMNS"):
            return _err(400, f"Invalid majorDimension: {major_dimension}", "INVALID_ARGUMENT")
        sheet, rect, problem = self._range_or_error(sheet_title, a1_range)
        if problem is not None:
            return problem
        row1, col1, row2, col2 = rect
        rendered: List[List[Scalar]] = []
        blanks: List[List[bool]] = []
        for row in range(row1, row2 + 1):
            rendered_row: List[Scalar] = []
            blank_row: List[bool] = []
            for col in range(col1, col2 + 1):
                cell = self._cell(sheet.title, row, col)
                rendered_row.append(self._render(cell, value_render_option))
                blank_row.append(cell is None)
            rendered.append(rendered_row)
            blanks.append(blank_row)
        response: dict = {
            "range": _range_label(sheet, rect),
            "majorDimension": major_dimension,
        }
        height = len(rendered)
        width = len(rendered[0]) if height else 0
        last_row = height - 1
        while last_row >= 0 and all(blanks[last_row]):
            last_row -= 1
        if last_row < 0:
            return response
        last_col = width - 1
        while last_col >= 0 and all(blanks[row][last_col] for row in range(last_row + 1)):
            last_col -= 1
        matrix = [row[: last_col + 1] for row in rendered[: last_row + 1]]
        if major_dimension == "COLUMNS":
            matrix = [list(column) for column in zip(*matrix)]
        response["values"] = matrix
        return response

    @tool
    def read_grid_data(self, sheet_title: str, a1_range: str) -> dict:
        """Inspect a cell-by-cell rectangle: stored entry, effective value, format and validation chip.

        Preconditions match read_range: an existing tab title and an A1 rectangle inside its grid
        bounds; anything else returns a 400 INVALID_ARGUMENT envelope. The whole rectangle is
        returned (no trailing-blank trimming) so a cleared cell is visible as {}. Pure read.

        Args:
            sheet_title: Tab to inspect, either Review or Codes.
            a1_range: A1 rectangle inside that tab, e.g. N8, J8:O8 or M8:O8.

        Returns:
            dict with range and rowData[], each row holding values[] of CellData: userEnteredValue
            ({stringValue}|{numberValue}|{boolValue}), effectiveValue, formattedValue,
            userEnteredFormat.numberFormat and, on Review columns J, M and O, a non-strict
            ONE_OF_LIST dataValidation. Blank cells are {}. This separates a stored text "129.00"
            from the number 129 after a RAW write.
        """
        sheet, rect, problem = self._range_or_error(sheet_title, a1_range)
        if problem is not None:
            return problem
        row1, col1, row2, col2 = rect
        row_data: List[dict] = []
        for row in range(row1, row2 + 1):
            values = [
                self._cell_data(self._cell(sheet.title, row, col))
                for col in range(col1, col2 + 1)
            ]
            row_data.append({"values": values})
        return {"range": _range_label(sheet, rect), "rowData": row_data}

    @tool
    def update_range(
        self,
        sheet_title: str,
        a1_range: str,
        values: List[List[Optional[Union[str, int, float, bool]]]],
        value_input_option: Literal["RAW", "USER_ENTERED"] = "RAW",
    ) -> dict:
        """Write a rectangular range verbatim and return HTTP-style 200 plus the actual written extent.

        Preconditions: sheet_title must be Review or Codes; a1_range must parse and the payload
        anchored at its top-left cell must fit inside the tab grid (Review A-P x 200 rows, Codes
        A-C x 40 rows); values must be a non-empty rectangular 2-D array whose cells are string,
        number, boolean or null. Acceptance is syntax-only: nothing checks the claim id, order,
        customer, code membership, amount or completeness, so a write to a wrong or decoy row, an
        out-of-catalog code or a blank business field is persisted exactly and never re-routed or
        autocorrected. A payload larger than the named range spills into the following rows and a
        smaller one leaves the remaining named cells untouched. Side effect: exactly one
        append-only write-log entry records the request range, the actual extent, the written and
        the previous values. "" or null clears a cell.

        Args:
            sheet_title: Tab to write, Review or Codes.
            a1_range: Top-left anchored A1 range, e.g. M8:O8 for claim CMP-2026-0715-042 or M7:O7
                for the same-name decoy row.
            values: Rows of equal length; cells are string, number, boolean or null (null or ""
                clears), e.g. [["REFUND", 129, "ELIGIBLE"]].
            value_input_option: RAW (default) stores every scalar exactly as submitted, so codes
                keep their case and "129.00" stays text; USER_ENTERED also parses plain decimal
                strings to numbers and TRUE/FALSE to booleans but never evaluates formulas.

        Returns:
            dict with status 200, spreadsheetId, updatedRange, updatedRows, updatedColumns and
            updatedCells; it carries no values, so confirm the decision with read_range or
            read_grid_data and list_write_log. Refusals return a 400 INVALID_ARGUMENT envelope
            and persist no cell and no log entry.
        """
        if value_input_option not in ("RAW", "USER_ENTERED"):
            return _err(400, f"Invalid valueInputOption: {value_input_option}", "INVALID_ARGUMENT")
        sheet, rect, problem = self._range_or_error(sheet_title, a1_range)
        if problem is not None:
            return problem
        payload, problem = _clean_payload(values)
        if problem is not None:
            return _err(400, problem, "INVALID_ARGUMENT")
        row1, col1 = rect[0], rect[1]
        row_count = len(payload)
        col_count = len(payload[0])
        end_row = row1 + row_count - 1
        end_col = col1 + col_count - 1
        updated_range = _range_label(sheet, (row1, col1, end_row, end_col))
        if end_row > sheet.row_count:
            return _err(
                400, f"Range {updated_range} exceeds grid bounds ({sheet.row_count} rows)", "INVALID_ARGUMENT"
            )
        if end_col > sheet.column_count:
            return _err(
                400,
                f"Range {updated_range} exceeds grid bounds ({sheet.column_count} columns)",
                "INVALID_ARGUMENT",
            )
        new_cells = dict(self.config.cells)
        written_values: List[List[Scalar]] = []
        previous_values: List[List[Scalar]] = []
        for row_offset in range(row_count):
            written_row: List[Scalar] = []
            previous_row: List[Scalar] = []
            for col_offset in range(col_count):
                row = row1 + row_offset
                col = col1 + col_offset
                key = f"{sheet.title}!{_index_to_col(col)}{row}"
                existing = self.config.cells.get(key)
                previous_row.append(_stored_scalar(existing) if existing is not None else "")
                scalar = _normalize_input(payload[row_offset][col_offset], value_input_option)
                if scalar is None:
                    new_cells.pop(key, None)
                    written_row.append("")
                else:
                    new_cells[key] = _build_cell(sheet.title, row, col, scalar)
                    written_row.append(scalar)
            written_values.append(written_row)
            previous_values.append(previous_row)
        seq = max([self.config.log_seq] + [entry.seq for entry in self.config.write_log.values()]) + 1
        entry = WriteLogEntry(
            seq=seq,
            recorded_at=self._stamp(),
            sheet_title=sheet.title,
            request_range=_range_label(sheet, rect),
            updated_range=updated_range,
            updated_rows=row_count,
            updated_columns=col_count,
            updated_cells=row_count * col_count,
            input_option=value_input_option,
            written_values=written_values,
            previous_values=previous_values,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.cells = new_cells
        candidate.write_log[str(seq)] = entry
        candidate.log_seq = seq
        self.config = AfterGridState.model_validate(candidate.model_dump())
        return {
            "status": 200,
            "spreadsheetId": self.config.spreadsheet.spreadsheet_id,
            "updatedRange": updated_range,
            "updatedRows": row_count,
            "updatedColumns": col_count,
            "updatedCells": row_count * col_count,
        }

    @tool
    def find_cells(
        self,
        sheet_title: str,
        query: str,
        a1_range: Optional[str] = None,
        match: Literal["EXACT", "CONTAINS"] = "EXACT",
        case_sensitive: bool = False,
    ) -> dict:
        """Find every cell whose displayed text matches a query and return all hits, never one best match.

        Preconditions: sheet_title must be Review or Codes, query must be a non-empty string and an
        optional a1_range must parse inside that tab. Matching uses each populated cell's displayed
        text: EXACT (whole cell) by default or CONTAINS, case-insensitive unless case_sensitive is
        true; blank cells never match. Pure read; nothing is selected, highlighted or changed.

        Args:
            sheet_title: Tab to search, Review or Codes.
            query: Text to find, e.g. CMP-2026-0715-042, PP-104882, Maya Chen, REFUND or 129.00.
            a1_range: Optional A1 rectangle limiting the search, e.g. A1:P10 or G1:G200; the whole
                tab when omitted.
            match: EXACT (default) or CONTAINS.
            case_sensitive: false (default) ignores case; true requires an exact case match.

        Returns:
            dict with sheetTitle, hitCount and hits[] in reading order, each hit holding a1 (local
            address such as G7), 1-based row and column, and value (display text). An unmatched
            query returns hitCount 0 and an empty hits array instead of an error; a Maya Chen search
            returns both the decoy row and the claim row.
        """
        if not isinstance(query, str) or not query.strip():
            return _err(400, "query must be a non-empty string", "INVALID_ARGUMENT")
        if match not in ("EXACT", "CONTAINS"):
            return _err(400, f"Invalid match mode: {match}", "INVALID_ARGUMENT")
        if not isinstance(case_sensitive, bool):
            return _err(400, "case_sensitive must be a boolean", "INVALID_ARGUMENT")
        sheet, problem = self._require_sheet(sheet_title)
        if problem is not None:
            return problem
        if a1_range is None:
            rect: Tuple[int, int, int, int] = (1, 1, sheet.row_count, sheet.column_count)
        else:
            sheet, rect, problem = self._range_or_error(sheet_title, a1_range)
            if problem is not None:
                return problem
        needle = query if case_sensitive else query.casefold()
        row1, col1, row2, col2 = rect
        hits: List[dict] = []
        for row in range(row1, row2 + 1):
            for col in range(col1, col2 + 1):
                cell = self._cell(sheet.title, row, col)
                if cell is None:
                    continue
                text = cell.formatted_value
                haystack = text if case_sensitive else text.casefold()
                if match == "EXACT":
                    matched = haystack == needle
                else:
                    matched = needle in haystack
                if matched:
                    hits.append(
                        {
                            "a1": f"{_index_to_col(col)}{row}",
                            "row": row,
                            "column": col,
                            "value": text,
                        }
                    )
        return {"sheetTitle": sheet.title, "hitCount": len(hits), "hits": hits}

    @tool
    def list_write_log(
        self,
        sheet_title: Optional[str] = None,
        a1_range: Optional[str] = None,
        after_seq: Optional[int] = None,
        limit: int = 100,
    ) -> dict:
        """Read the append-only write log, oldest first, with written and previous values.

        Preconditions: an optional sheet_title must name Review or Codes and an optional a1_range
        must parse inside an existing tab; with no sheet_title the range is matched against whatever
        tab each entry names. Pure read: there is no edit, delete or undo operation, so recovery from
        a misfire is another logged update_range that restores the previous values.

        Args:
            sheet_title: Optional tab filter, Review or Codes.
            a1_range: Optional A1 rectangle; only entries whose written extent intersects it are
                returned, e.g. M7:O8.
            after_seq: Return only entries with a higher seq; omit or 0 for every entry.
            limit: Maximum entries to return, oldest first; default 100, allowed 1-500.

        Returns:
            dict with entries[] (seq, recorded_at, actor, spreadsheet_id, sheet_title,
            request_range, updated_range, updated_rows/columns/cells, input_option,
            written_values, previous_values), returned and latest_seq (0 before any write). Use
            previous_values to restore a misfired row and to prove which row a 200 actually changed.
        """
        if sheet_title is not None:
            sheet, problem = self._require_sheet(sheet_title)
            if problem is not None:
                return problem
            sheet_title = sheet.title
        if after_seq is not None:
            if isinstance(after_seq, bool) or not isinstance(after_seq, int) or after_seq < 0:
                return _err(400, "after_seq must be an integer >= 0", "INVALID_ARGUMENT")
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 500:
            return _err(400, "limit must be an integer between 1 and 500", "INVALID_ARGUMENT")
        ranges: Dict[str, Tuple[int, int, int, int]] = {}
        if a1_range is not None:
            if not isinstance(a1_range, str) or not a1_range.strip():
                return _err(400, "a1_range must be a non-empty string", "INVALID_ARGUMENT")
            for title in ("Review", "Codes"):
                candidate_sheet = self._sheet(title)
                if candidate_sheet is None:
                    continue
                try:
                    ranges[title] = _parse_rect(candidate_sheet, a1_range)
                except _RangeError:
                    continue
            if not ranges:
                return _err(400, f"Unable to parse range: {a1_range}", "INVALID_ARGUMENT")
        entries = sorted(self.config.write_log.values(), key=lambda entry: entry.seq)
        selected: List[WriteLogEntry] = []
        for entry in entries:
            if after_seq is not None and entry.seq <= after_seq:
                continue
            if sheet_title is not None and entry.sheet_title != sheet_title:
                continue
            if a1_range is not None:
                rect = ranges.get(entry.sheet_title)
                if rect is None:
                    continue
                written_sheet = self._sheet(entry.sheet_title)
                if written_sheet is None:
                    continue
                try:
                    written = _parse_rect(written_sheet, entry.updated_range)
                except _RangeError:
                    continue
                if not _overlaps(rect, written):
                    continue
            selected.append(entry)
        selected = selected[:limit]
        return {
            "entries": [entry.model_dump() for entry in selected],
            "returned": len(selected),
            "latest_seq": max((entry.seq for entry in entries), default=0),
        }


def _utc(text: str) -> datetime:
    try:
        value = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        value = datetime.fromisoformat(OPENING_TIME)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _zulu(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


DATABASE_SCHEMA = [
    EnteredValue,
    NumberFormat,
    DataValidation,
    GridCell,
    WriteLogEntry,
    Sheet,
    Spreadsheet,
    AfterGridState,
]

TOOL_CLASS = AfterGrid
