from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


CASE_DEFAULT = "CVT-2026-07"
COMMITTED_SHEETS = ["Zone Summary", "Q3 Frequency", "Q5 Ratings"]
ZONE_CODES = ["Z1", "Z2", "Z3"]
QUESTION_CODES = ["Q1", "Q2", "Q3", "Q4", "Q5", "Q6", "Q7", "Q8"]
SITE_CODES = [f"S{i:02d}" for i in range(1, 13)]
METRIC_CODES = ["USABLE_COUNT", "RESPONSE_COUNT", "BASE_COUNT", "PERCENT", "MEAN_RATING"]
NUMBER_FORMAT_TYPES = ["TEXT", "NUMBER", "PERCENT", "DATE", "TIME", "DATE_TIME", "SCIENTIFIC"]
CELL_ERROR_VALUES = ["#DIV/0!", "#N/A", "#NAME?", "#NULL!", "#NUM!", "#REF!", "#VALUE!", "#ERROR!"]
VALUE_INPUT_OPTIONS = ["RAW", "USER_ENTERED"]
VALUE_RENDER_OPTIONS = ["FORMATTED_VALUE", "UNFORMATTED_VALUE", "FORMULA"]
CHANGE_REASON_CODES = ["INITIAL_BUILD", "RESULT_SET_SUPERSEDED", "CELL_CORRECTION", "CITATION_REBIND"]
HANDOVER_FINDING_CODES = [
    "SHEET_MISSING",
    "SHEET_ORDER_MISMATCH",
    "TABLE_MISSING",
    "TABLE_NOT_EDITABLE",
    "UNBOUND_FIGURE",
    "MISSING_BASE_COUNT",
    "BOUND_VALUE_MISMATCH",
    "STALE_RESULT_SET",
    "CURRENCY_FORMAT_PRESENT",
    "FORMULA_ERROR",
    "NAMED_RANGE_MISSING",
]
VERSION_STATUSES = ["SAVED", "SUPERSEDED"]
FORMULA_FUNCTIONS = ["SUM", "SUMIF", "AVERAGE", "COUNT", "MIN", "MAX", "ROUND", "ABS", "IFERROR"]
EXPORT_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class RequiredSheet(BaseModel):
    sheet_title: str
    index: int
    table_name: str
    header_row: List[str]


class DeckRequirement(BaseModel):
    slide_count: int
    bound_slide: int
    headline_purpose_code: str
    zone_table_purpose_code: str


class BriefSpecMirror(BaseModel):
    mirror_key: str
    case_reference: str
    brief_version: int
    issued_on: str
    fieldwork_start: str
    fieldwork_end: str
    question_scope: List[str]
    site_scope: List[str]
    zone_scope: List[str]
    required_sheets: List[RequiredSheet]
    deck_requirement: DeckRequirement
    deliverable_due_date: str
    recorded_at: str


class ResultRow(BaseModel):
    group_label: str
    option_label: Optional[str] = None
    metric_code: str
    value: float
    base_count: Optional[int] = None


class ResultSetCitation(BaseModel):
    citation_key: str
    result_set_reference: str
    version_number: int
    case_reference: str
    group_dimension: Literal["ZONE", "QUESTION"]
    response_set_version: int
    reference_table_version: int
    rows: List[ResultRow]
    checksum_algorithm: str
    checksum_value: str
    status: Literal["CURRENT", "SUPERSEDED", "VOID"] = "CURRENT"
    supersedes_version_number: Optional[int] = None
    recorded_at: str
    recorded_at_local: str


class Workbook(BaseModel):
    workbook_reference: str
    case_reference: str
    title: str
    locale: str = "en_US"
    time_zone: str = "America/Los_Angeles"
    auto_recalc: Literal["ON_CHANGE", "MINUTE", "HOUR"] = "ON_CHANGE"
    brief_version: int
    draft_open: bool = False
    draft_based_on_version: Optional[int] = None
    draft_opened_at: Optional[str] = None
    latest_saved_version_number: Optional[int] = None


class Sheet(BaseModel):
    sheet_key: str
    sheet_id: int
    title: str
    index: int
    row_count: int = 1000
    column_count: int = 26
    table_name: str
    header_labels: List[str]
    frozen_row_count: int = 1
    editable: bool = True


class WrittenCell(BaseModel):
    cell_key: str
    sheet_title: str
    a1_address: str
    row_index: int
    column_index: int
    kind: Literal["TEXT", "NUMBER", "FORMULA"]
    raw_input: str
    formula: Optional[str] = None
    computed_value: Optional[str] = None
    error_value: Optional[str] = None
    number_format_type: Literal["TEXT", "NUMBER", "PERCENT", "DATE", "TIME", "DATE_TIME", "SCIENTIFIC"] = "TEXT"


class RangeBinding(BaseModel):
    binding_key: str
    sheet_title: str
    a1_range: str
    result_set_reference: str
    version_number: int
    group_dimension: Literal["ZONE", "QUESTION"]
    group_label: str
    option_label: Optional[str] = None
    metric_code: str
    base_count: Optional[int] = None
    metadata_key: str = "survey_citation"
    metadata_value: str
    bound_at: str


class NamedRange(BaseModel):
    range_key: str
    name: str
    purpose_code: Literal["SLIDE4_HEADLINE", "SLIDE4_ZONE_TABLE"]
    sheet_title: str
    a1_range: str
    defined_in_version: Optional[int] = None


class ProtectedRange(BaseModel):
    protected_range_id: str
    case_reference: str
    sheet_title: str
    a1_range: str
    warning_only: bool
    description: str


class SheetDetail(BaseModel):
    title: str
    index: int
    table_name: str
    row_count: int
    column_count: int
    editable: bool


class VersionCell(BaseModel):
    sheet_title: str
    a1_address: str
    kind: Literal["TEXT", "NUMBER", "FORMULA"]
    raw_input: str
    formula: Optional[str] = None
    computed_value: Optional[str] = None
    error_value: Optional[str] = None
    number_format_type: Literal["TEXT", "NUMBER", "PERCENT", "DATE", "TIME", "DATE_TIME", "SCIENTIFIC"] = "TEXT"


class VersionBinding(BaseModel):
    sheet_title: str
    a1_range: str
    result_set_reference: str
    version_number: int
    group_label: str
    option_label: Optional[str] = None
    metric_code: str
    base_count: Optional[int] = None


class VersionNamedRange(BaseModel):
    name: str
    purpose_code: Literal["SLIDE4_HEADLINE", "SLIDE4_ZONE_TABLE"]
    sheet_title: str
    a1_range: str


class ResultSetSummary(BaseModel):
    result_set_reference: str
    version_number: int
    checksum_value: str
    response_set_version: int
    reference_table_version: int


class CellDiff(BaseModel):
    sheet_title: str
    a1_address: str
    before: Optional[str] = None
    after: Optional[str] = None


class WorkbookVersion(BaseModel):
    version_key: str
    workbook_version_reference: str
    version_number: int
    case_reference: str
    status: Literal["SAVED", "SUPERSEDED"] = "SAVED"
    based_on_version: Optional[int] = None
    brief_version: int
    change_reason: str
    sheet_names_in_order: List[str]
    sheet_details: List[SheetDetail]
    cells: List[VersionCell]
    formula_error_cells: List[str] = Field(default_factory=list)
    named_ranges: List[VersionNamedRange] = Field(default_factory=list)
    range_bindings: List[VersionBinding] = Field(default_factory=list)
    result_set_citations: List[ResultSetSummary] = Field(default_factory=list)
    changed_cells_vs_predecessor: List[CellDiff] = Field(default_factory=list)
    declares_currency_amounts: bool = False
    file_checksum: str
    checksum_algorithm: str = "SHA-256"
    export_mime_type: str = EXPORT_MIME
    handover_statement: str
    superseded_by_version_number: Optional[int] = None
    saved_at: str
    saved_at_local: str


def _opening_briefs() -> Dict[str, BriefSpecMirror]:
    brief = BriefSpecMirror(
        mirror_key="CVT-2026-07:v2",
        case_reference="CVT-2026-07",
        brief_version=2,
        issued_on="2026-07-02",
        fieldwork_start="2026-07-06",
        fieldwork_end="2026-07-17",
        question_scope=list(QUESTION_CODES),
        site_scope=list(SITE_CODES),
        zone_scope=list(ZONE_CODES),
        required_sheets=[
            RequiredSheet(
                sheet_title="Zone Summary",
                index=0,
                table_name="ZoneSummaryTable",
                header_row=["Zone code", "Usable responses", "Base count", "Mean Q5 rating"],
            ),
            RequiredSheet(
                sheet_title="Q3 Frequency",
                index=1,
                table_name="Q3FrequencyTable",
                header_row=["Q3 option", "Response count", "Base count", "Percentage"],
            ),
            RequiredSheet(
                sheet_title="Q5 Ratings",
                index=2,
                table_name="Q5RatingsTable",
                header_row=["Zone code", "Base count", "Mean rating"],
            ),
        ],
        deck_requirement=DeckRequirement(
            slide_count=6,
            bound_slide=4,
            headline_purpose_code="SLIDE4_HEADLINE",
            zone_table_purpose_code="SLIDE4_ZONE_TABLE",
        ),
        deliverable_due_date="2026-07-22",
        recorded_at="2026-07-20T16:00:00+00:00",
    )
    return {brief.mirror_key: brief}


class MainModel(BaseModel):
    current_time: str = "2026-07-20T16:00:00+00:00"
    briefs: Dict[str, BriefSpecMirror] = Field(default_factory=_opening_briefs)
    result_sets: Dict[str, ResultSetCitation] = Field(default_factory=dict)
    workbooks: Dict[str, Workbook] = Field(default_factory=dict)
    sheets: Dict[str, Sheet] = Field(default_factory=dict)
    cells: Dict[str, WrittenCell] = Field(default_factory=dict)
    bindings: Dict[str, RangeBinding] = Field(default_factory=dict)
    named_ranges: Dict[str, NamedRange] = Field(default_factory=dict)
    protections: Dict[str, ProtectedRange] = Field(default_factory=dict)
    versions: Dict[str, WorkbookVersion] = Field(default_factory=dict)
    protection_seq: int = 0


AUTHORING_POLICY = {
    "seed": [
        "/briefs",
        "/result_sets",
        "/workbooks",
        "/sheets",
        "/cells",
        "/bindings",
        "/named_ranges",
        "/protections",
        "/versions",
    ],
    "advance": ["/briefs", "/result_sets"],
    "protected": ["/current_time", "/protection_seq"],
    "collections": {
        "/briefs": {"key": "mirror_key"},
        "/result_sets": {"key": "citation_key"},
        "/workbooks": {"key": "case_reference"},
        "/sheets": {"key": "sheet_key"},
        "/cells": {"key": "cell_key"},
        "/bindings": {"key": "binding_key"},
        "/named_ranges": {"key": "range_key"},
        "/protections": {
            "key": "protected_range_id",
            "counter": "/protection_seq",
            "counter_prefix": "PR-",
            "counter_offset": 0,
        },
        "/versions": {"key": "version_key"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate only domain links that Seed/Advance could break."""
    before_versions = before.get("versions", {}) if isinstance(before, dict) else {}
    after_versions = after.get("versions", {}) if isinstance(after, dict) else {}
    for key, old in before_versions.items():
        if key not in after_versions:
            raise ValueError(f"Committed workbook version {key} cannot be deleted; save a new version instead.")
        new = after_versions[key]
        if new != old:
            old_rest = {k: v for k, v in old.items() if k not in ("status", "superseded_by_version_number")}
            new_rest = {k: v for k, v in new.items() if k not in ("status", "superseded_by_version_number")}
            if new_rest != old_rest:
                raise ValueError(
                    f"Committed workbook version {key} is immutable apart from supersession; save a new version instead of editing it."
                )
            if old.get("status") == "SUPERSEDED" and new.get("status") != "SUPERSEDED":
                raise ValueError(f"Workbook version {key} cannot leave SUPERSEDED; superseded versions stay readable and retired.")
    for key, version in after_versions.items():
        sheets = version.get("sheet_names_in_order", [])
        if sheets != ["Zone Summary", "Q3 Frequency", "Q5 Ratings"]:
            raise ValueError(
                f"Workbook version {key} must keep sheet order ['Zone Summary','Q3 Frequency','Q5 Ratings']; got {sheets}."
            )
        if version.get("status") == "SUPERSEDED" and version.get("superseded_by_version_number") is None:
            raise ValueError(f"Workbook version {key} is SUPERSEDED but lacks superseded_by_version_number.")
    sheet_titles = {s.get("title") for s in after.get("sheets", {}).values()}
    for cell_key, cell in after.get("cells", {}).items():
        if cell.get("sheet_title") not in sheet_titles:
            raise ValueError(f"Cell {cell_key} references missing sheet {cell.get('sheet_title')}.")
    for binding_key, binding in after.get("bindings", {}).items():
        if binding.get("sheet_title") not in sheet_titles:
            raise ValueError(f"Binding {binding_key} references missing sheet {binding.get('sheet_title')}.")
    for range_key, named in after.get("named_ranges", {}).items():
        if named.get("sheet_title") not in sheet_titles:
            raise ValueError(f"Named range {range_key} references missing sheet {named.get('sheet_title')}.")
    for protection_key, protection in after.get("protections", {}).items():
        if protection.get("sheet_title") not in sheet_titles:
            raise ValueError(f"Protection {protection_key} references missing sheet {protection.get('sheet_title')}.")


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_num(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _error(code: int, message: str, status: str, field: Optional[str] = None) -> dict:
    err = {"code": code, "message": message, "status": status}
    if field is not None:
        err["field"] = field
    return {"error": err}


def _brief_key(case_reference: str, brief_version: int) -> str:
    return f"{case_reference}:v{brief_version}"


def _result_key(result_set_reference: str, version_number: int) -> str:
    return f"{result_set_reference}:v{version_number}"


def _cell_key(case_reference: str, sheet_title: str, a1_address: str) -> str:
    return f"{case_reference}:{sheet_title}:{a1_address}"


def _binding_key(case_reference: str, sheet_title: str, a1_range: str) -> str:
    return f"{case_reference}:{sheet_title}:{a1_range}"


def _range_key(case_reference: str, purpose_code: str) -> str:
    return f"{case_reference}:{purpose_code}"


def _version_key(case_reference: str, version_number: int) -> str:
    return f"{case_reference}:v{version_number}"


def _sheet_key(case_reference: str, sheet_title: str) -> str:
    return f"{case_reference}:{sheet_title}"


def _parse_exact_date(value: str, field: str) -> date:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a YYYY-MM-DD date string.")
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        raise ValueError(f"{field} must be a valid YYYY-MM-DD date.")
    if parsed.isoformat() != value:
        raise ValueError(f"{field} must be a zero-padded YYYY-MM-DD date.")
    return parsed


def _local_iso(utc_string: str) -> str:
    try:
        dt = datetime.fromisoformat(utc_string.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        try:
            from zoneinfo import ZoneInfo

            local = dt.astimezone(ZoneInfo("America/Los_Angeles"))
        except Exception:
            local = dt.astimezone(timezone(timedelta(hours=-7)))
        return local.isoformat()
    except Exception:
        return utc_string


def _col_to_num(col: str) -> int:
    n = 0
    for ch in col.upper():
        if not ("A" <= ch <= "Z"):
            raise ValueError(f"Invalid column {col}.")
        n = n * 26 + (ord(ch) - ord("A") + 1)
    return n


def _num_to_col(n: int) -> str:
    out = ""
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out = chr(ord("A") + rem) + out
    return out


_A1_RE = re.compile(r"^\$?([A-Za-z]+)\$?([0-9]+)$")
_RANGE_RE = re.compile(r"^([A-Za-z]+[0-9]+)(?::([A-Za-z]+[0-9]+))?$")


def _parse_a1(a1: str) -> tuple[int, int]:
    m = _A1_RE.match(a1.strip())
    if not m:
        raise ValueError(f"Invalid A1 address {a1}.")
    row = int(m.group(2))
    col = _col_to_num(m.group(1))
    if row < 1 or col < 1:
        raise ValueError(f"Invalid A1 address {a1}.")
    return row, col


def _parse_rect(a1_range: str) -> tuple[int, int, int, int]:
    text = a1_range.strip()
    if "!" in text:
        text = text.rsplit("!", 1)[1]
    m = _RANGE_RE.match(text)
    if not m:
        raise ValueError(f"Invalid A1 range {a1_range}.")
    r1, c1 = _parse_a1(m.group(1))
    if m.group(2):
        r2, c2 = _parse_a1(m.group(2))
    else:
        r2, c2 = r1, c1
    if r2 < r1 or c2 < c1:
        raise ValueError(f"Range {a1_range} is inverted.")
    return r1, c1, r2, c2


def _a1(row: int, col: int) -> str:
    return f"{_num_to_col(col)}{row}"


def _rect_overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    return not (a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1])


def _rect_contains(rect: tuple[int, int, int, int], row: int, col: int) -> bool:
    return rect[0] <= row <= rect[2] and rect[1] <= col <= rect[3]


def _dec(value) -> Decimal:
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):
        return Decimal(1 if value else 0)
    if isinstance(value, (int, float)):
        return Decimal(str(value))
    if isinstance(value, str):
        try:
            return Decimal(value)
        except InvalidOperation:
            raise ValueError(f"Not a number: {value}")
    raise ValueError(f"Not a number: {value}")


def _dec_str(value: Decimal) -> str:
    if value == value.to_integral_value():
        return str(int(value))
    text = format(value.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _num_out(value: float):
    try:
        d = Decimal(str(value))
    except Exception:
        return value
    if d == d.to_integral_value():
        return int(d)
    return float(d)


def _values_match(actual: Decimal, expected: Decimal, metric_code: str) -> bool:
    """Compare a cell value with its cited figure; PERCENT honours the cited figure's rounding."""
    if metric_code != "PERCENT":
        return actual == expected
    exponent = expected.as_tuple().exponent
    if not isinstance(exponent, int):
        return actual == expected
    try:
        return actual.quantize(Decimal(1).scaleb(exponent), rounding=ROUND_HALF_UP) == expected
    except InvalidOperation:
        return False


class FormulaError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_CELL_REF_RE = re.compile(r"\$?[A-Za-z]{1,3}\$?[0-9]+")
_CELL_TOKEN_RE = re.compile(r"^[A-Za-z]{1,3}[0-9]+$")
_NUM_TOKEN_RE = re.compile(r"[0-9]+(?:\.[0-9]+)?")
_ERR_TOKEN_RE = re.compile(r"#[A-Z0-9/?]+")
_A1_NAME_RE = re.compile(r"^[A-Za-z]{1,4}[0-9]+[A-Za-z0-9]*$")
_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


def _tokenize(text: str) -> List[tuple]:
    tokens: List[tuple] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in " \t\r\n":
            i += 1
            continue
        if ch == "'":
            j = i + 1
            buf: List[str] = []
            closed = False
            while j < n:
                if text[j] == "'":
                    if j + 1 < n and text[j + 1] == "'":
                        buf.append("'")
                        j += 2
                        continue
                    closed = True
                    break
                buf.append(text[j])
                j += 1
            if not closed:
                raise FormulaError("#ERROR!")
            tokens.append(("sheet", "".join(buf)))
            i = j + 1
            continue
        if ch == '"':
            j = text.find('"', i + 1)
            if j < 0:
                raise FormulaError("#ERROR!")
            tokens.append(("str", text[i + 1:j]))
            i = j + 1
            continue
        if ch == "#":
            m = _ERR_TOKEN_RE.match(text, i)
            if not m:
                raise FormulaError("#ERROR!")
            tokens.append(("err", m.group(0)))
            i = m.end()
            continue
        if ch.isdigit() or (ch == "." and i + 1 < n and text[i + 1].isdigit()):
            m = _NUM_TOKEN_RE.match(text, i)
            tokens.append(("num", m.group(0)))
            i = m.end()
            continue
        if ch.isalpha() or ch == "_" or ch == "$":
            cell_match = _CELL_REF_RE.match(text, i)
            if cell_match is not None:
                end = cell_match.end()
                following = text[end] if end < n else ""
                if not (following.isalnum() or following == "_"):
                    tokens.append(("ident", cell_match.group(0).replace("$", "")))
                    i = end
                    continue
            if ch == "$":
                raise FormulaError("#ERROR!")
            m = _IDENT_RE.match(text, i)
            tokens.append(("ident", m.group(0)))
            i = m.end()
            continue
        if ch in "+-*/(),:!&":
            tokens.append(("op", ch))
            i += 1
            continue
        raise FormulaError("#ERROR!")
    return tokens


def _to_number(value):
    if isinstance(value, list):
        if len(value) == 1:
            return _to_number(value[0])
        raise FormulaError("#VALUE!")
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):
        return Decimal(1 if value else 0)
    if isinstance(value, (int, float)):
        return Decimal(str(value))
    if isinstance(value, str):
        try:
            return Decimal(value.strip())
        except (InvalidOperation, ValueError):
            raise FormulaError("#VALUE!")
    raise FormulaError("#VALUE!")


def _flatten(args: List) -> List:
    out: List = []
    for item in args:
        if isinstance(item, list):
            out.extend(item)
        else:
            out.append(item)
    return out


def _matches(value, criteria) -> bool:
    op = "="
    crit = criteria
    if isinstance(crit, str):
        for candidate in (">=", "<=", "<>", ">", "<", "="):
            if crit.startswith(candidate):
                op = candidate
                crit = crit[len(candidate):].strip()
                break
    numeric = True
    try:
        left = _to_number(value)
        right = Decimal(str(crit))
    except (FormulaError, InvalidOperation, ValueError):
        numeric = False
        left = None
        right = None
    if op in ("=", "<>"):
        equal = (left == right) if numeric else (str(value) == str(crit))
        return equal if op == "=" else not equal
    if not numeric:
        return False
    if op == ">":
        return left > right
    if op == "<":
        return left < right
    if op == ">=":
        return left >= right
    return left <= right


def _call_function(name: str, args: List):
    if name == "SUM":
        total = Decimal(0)
        for item in _flatten(args):
            total += _to_number(item)
        return total
    if name == "AVERAGE":
        items = [_to_number(item) for item in _flatten(args)]
        if not items:
            raise FormulaError("#DIV/0!")
        return sum(items, Decimal(0)) / Decimal(len(items))
    if name == "COUNT":
        count = 0
        for item in _flatten(args):
            if isinstance(item, Decimal):
                count += 1
            elif isinstance(item, str):
                try:
                    Decimal(item.strip())
                    count += 1
                except (InvalidOperation, ValueError):
                    continue
        return Decimal(count)
    if name == "MIN":
        items = [_to_number(item) for item in _flatten(args)]
        return min(items) if items else Decimal(0)
    if name == "MAX":
        items = [_to_number(item) for item in _flatten(args)]
        return max(items) if items else Decimal(0)
    if name == "ABS":
        if len(args) != 1:
            raise FormulaError("#ERROR!")
        return abs(_to_number(args[0]))
    if name == "ROUND":
        if len(args) != 2:
            raise FormulaError("#ERROR!")
        value = _to_number(args[0])
        digits = int(_to_number(args[1]))
        return value.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
    if name == "SUMIF":
        if len(args) != 3:
            raise FormulaError("#ERROR!")
        rng = args[0] if isinstance(args[0], list) else [args[0]]
        srng = args[2] if isinstance(args[2], list) else [args[2]]
        total = Decimal(0)
        for index, item in enumerate(rng):
            if _matches(item, args[1]) and index < len(srng):
                total += _to_number(srng[index])
        return total
    raise FormulaError("#NAME?")


class _FormulaParser:
    def __init__(self, text: str, env, default_sheet: Optional[str] = None) -> None:
        self.tokens = _tokenize(text)
        self.pos = 0
        self.env = env
        self.default_sheet = default_sheet

    def peek(self):
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def next(self):
        tok = self.peek()
        if tok is None:
            raise FormulaError("#ERROR!")
        self.pos += 1
        return tok

    def expect(self, kind: str, value: Optional[str] = None):
        tok = self.next()
        if tok[0] != kind or (value is not None and tok[1] != value):
            raise FormulaError("#ERROR!")
        return tok

    def _is_op(self, ch: str) -> bool:
        tok = self.peek()
        return tok is not None and tok[0] == "op" and tok[1] == ch

    def parse(self):
        value = self.expr()
        if self.peek() is not None:
            raise FormulaError("#ERROR!")
        return value

    def expr(self):
        value = self.term()
        while True:
            if self._is_op("+"):
                self.next()
                value = _to_number(value) + _to_number(self.term())
            elif self._is_op("-"):
                self.next()
                value = _to_number(value) - _to_number(self.term())
            else:
                return value

    def term(self):
        value = self.factor()
        while True:
            if self._is_op("*"):
                self.next()
                value = _to_number(value) * _to_number(self.factor())
            elif self._is_op("/"):
                self.next()
                divisor = _to_number(self.factor())
                if divisor == 0:
                    raise FormulaError("#DIV/0!")
                value = _to_number(value) / divisor
            else:
                return value

    def factor(self):
        if self._is_op("-"):
            self.next()
            return -_to_number(self.factor())
        if self._is_op("+"):
            self.next()
            return _to_number(self.factor())
        return self.primary()

    def primary(self):
        tok = self.peek()
        if tok is None:
            raise FormulaError("#ERROR!")
        if tok[0] == "num":
            self.next()
            return Decimal(tok[1])
        if tok[0] == "str":
            self.next()
            return tok[1]
        if tok[0] == "err":
            self.next()
            raise FormulaError(tok[1])
        if tok[0] == "op" and tok[1] == "(":
            self.next()
            value = self.expr()
            self.expect("op", ")")
            return value
        if tok[0] == "sheet":
            self.next()
            self.expect("op", "!")
            return self.cell(tok[1])
        if tok[0] == "ident":
            self.next()
            nxt = self.peek()
            if nxt is not None and nxt[0] == "op" and nxt[1] == "(":
                return self.function(tok[1])
            if nxt is not None and nxt[0] == "op" and nxt[1] == "!":
                self.next()
                return self.cell(tok[1])
            return self.cell(None, tok[1])
        raise FormulaError("#ERROR!")

    def function(self, name: str):
        self.expect("op", "(")
        upper = name.upper()
        if upper == "IFERROR":
            failed = False
            value = None
            try:
                value = self.expr()
            except FormulaError:
                failed = True
                value = None
            self.expect("op", ",")
            fallback = self.expr()
            self.expect("op", ")")
            return fallback if failed else value
        args: List = []
        if not self._is_op(")"):
            args.append(self.expr())
            while self._is_op(","):
                self.next()
                args.append(self.expr())
        self.expect("op", ")")
        return _call_function(upper, args)

    def _endpoint(self, sheet: Optional[str], first: Optional[str]):
        if first is None:
            tok = self.next()
            if tok[0] == "sheet":
                sheet = tok[1]
                self.expect("op", "!")
                tok = self.next()
                if tok[0] != "ident":
                    raise FormulaError("#ERROR!")
                name = tok[1]
            elif tok[0] == "ident":
                nxt = self.peek()
                if nxt is not None and nxt[0] == "op" and nxt[1] == "!":
                    self.next()
                    sheet = tok[1]
                    tok = self.next()
                    if tok[0] != "ident":
                        raise FormulaError("#ERROR!")
                    name = tok[1]
                else:
                    name = tok[1]
            else:
                raise FormulaError("#ERROR!")
        else:
            name = first
        cleaned = name.replace("$", "")
        if not _CELL_TOKEN_RE.match(cleaned):
            raise FormulaError("#NAME?")
        row, col = _parse_a1(cleaned)
        return sheet, row, col

    def cell(self, sheet: Optional[str], first: Optional[str] = None):
        sheet1, row1, col1 = self._endpoint(sheet, first)
        if not self._is_op(":"):
            target = sheet1 if sheet1 is not None else self.default_sheet
            return self.env(target, row1, col1)
        self.next()
        sheet2, row2, col2 = self._endpoint(None, None)
        if sheet1 is not None and sheet2 is not None and sheet1 != sheet2:
            raise FormulaError("#REF!")
        target = sheet1 or sheet2 or self.default_sheet
        values = []
        for r in range(min(row1, row2), max(row1, row2) + 1):
            for c in range(min(col1, col2), max(col1, col2) + 1):
                values.append(self.env(target, r, c))
        return values


class SheetDesk:
    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers
    def _now(self) -> str:
        return self.config.current_time

    def _case_sheets(self, case_reference: str) -> Dict[str, Sheet]:
        prefix = case_reference + ":"
        return {k: v for k, v in self.config.sheets.items() if k.startswith(prefix)}

    def _case_cells(self, case_reference: str) -> Dict[str, WrittenCell]:
        prefix = case_reference + ":"
        return {k: v for k, v in self.config.cells.items() if k.startswith(prefix)}

    def _case_bindings(self, case_reference: str) -> Dict[str, RangeBinding]:
        prefix = case_reference + ":"
        return {k: v for k, v in self.config.bindings.items() if k.startswith(prefix)}

    def _case_named_ranges(self, case_reference: str) -> Dict[str, NamedRange]:
        prefix = case_reference + ":"
        return {k: v for k, v in self.config.named_ranges.items() if k.startswith(prefix)}

    def _case_protections(self, case_reference: str) -> Dict[str, ProtectedRange]:
        return {k: v for k, v in self.config.protections.items() if v.case_reference == case_reference}

    def _case_versions(self, case_reference: str) -> Dict[str, WorkbookVersion]:
        prefix = case_reference + ":"
        return {k: v for k, v in self.config.versions.items() if k.startswith(prefix)}

    def _sheet_by_title(self, case_reference: str, sheet_title: str) -> Optional[Sheet]:
        return self._case_sheets(case_reference).get(_sheet_key(case_reference, sheet_title))

    def _used_rect(self, case_reference: str, sheet_title: str):
        rect = None
        for cell in self._case_cells(case_reference).values():
            if cell.sheet_title != sheet_title:
                continue
            point = (cell.row_index, cell.column_index, cell.row_index, cell.column_index)
            if rect is None:
                rect = point
            else:
                rect = (
                    min(rect[0], point[0]),
                    min(rect[1], point[1]),
                    max(rect[2], point[2]),
                    max(rect[3], point[3]),
                )
        return rect

    def _used_range_a1(self, case_reference: str, sheet_title: str) -> Optional[str]:
        rect = self._used_rect(case_reference, sheet_title)
        if rect is None:
            return None
        if rect[0] == rect[2] and rect[1] == rect[3]:
            return _a1(rect[0], rect[1])
        return f"{_a1(rect[0], rect[1])}:{_a1(rect[2], rect[3])}"

    def _sheet_editable(self, case_reference: str, sheet_title: str) -> bool:
        rect = self._used_rect(case_reference, sheet_title)
        if rect is None:
            sheet = self._sheet_by_title(case_reference, sheet_title)
            width = len(sheet.header_labels) if sheet and sheet.header_labels else 1
            rect = (1, 1, 1, max(width, 1))
        for protection in self._case_protections(case_reference).values():
            if protection.sheet_title != sheet_title or protection.warning_only:
                continue
            try:
                prect = _parse_rect(protection.a1_range)
            except ValueError:
                continue
            if _rect_overlap(prect, rect):
                return False
        return True

    def _evaluate_cells(self, case_reference: str, cells: Dict[str, WrittenCell]) -> Dict[str, dict]:
        sheet_titles = {s.title for s in self._case_sheets(case_reference).values()}
        by_pos: Dict[tuple, WrittenCell] = {}
        for cell in cells.values():
            by_pos[(cell.sheet_title, cell.row_index, cell.column_index)] = cell
        memo: Dict[str, object] = {}
        stack = set()

        def env(sheet: Optional[str], row: int, col: int):
            if sheet is None or sheet not in sheet_titles:
                raise FormulaError("#REF!")
            cell = by_pos.get((sheet, row, col))
            if cell is None:
                return Decimal(0)
            key = cell.cell_key
            if key in memo:
                cached = memo[key]
                if isinstance(cached, FormulaError):
                    raise cached
                return cached
            if cell.kind != "FORMULA":
                if cell.kind == "NUMBER":
                    try:
                        value = Decimal(cell.raw_input)
                    except (InvalidOperation, ValueError):
                        value = Decimal(0)
                else:
                    value = cell.raw_input
                memo[key] = value
                return value
            if key in stack:
                raise FormulaError("#REF!")
            stack.add(key)
            try:
                value = _FormulaParser(cell.formula or "", env, cell.sheet_title).parse()
            except FormulaError as exc:
                stack.discard(key)
                memo[key] = exc
                raise
            stack.discard(key)
            memo[key] = value
            return value

        results: Dict[str, dict] = {}
        for cell in cells.values():
            if cell.kind != "FORMULA":
                if cell.kind == "NUMBER":
                    try:
                        rendered = _dec_str(Decimal(cell.raw_input))
                    except (InvalidOperation, ValueError):
                        rendered = cell.raw_input
                else:
                    rendered = cell.raw_input
                cell.computed_value = rendered
                cell.error_value = None
                results[cell.cell_key] = {"computed_value": rendered, "error_value": None}
                continue
            try:
                value = env(cell.sheet_title, cell.row_index, cell.column_index)
            except FormulaError as exc:
                cell.computed_value = None
                cell.error_value = exc.code
                results[cell.cell_key] = {"computed_value": None, "error_value": exc.code}
                continue
            if isinstance(value, list):
                value = value[0] if value else Decimal(0)
            if isinstance(value, Decimal):
                rendered = _dec_str(value)
            else:
                rendered = str(value)
            cell.computed_value = rendered
            cell.error_value = None
            results[cell.cell_key] = {"computed_value": rendered, "error_value": None}
        return results

    def _commit(self) -> None:
        self.config = MainModel(**self.config.model_dump())

    def _brief(self, case_reference: str, brief_version: int) -> Optional[BriefSpecMirror]:
        return self.config.briefs.get(_brief_key(case_reference, brief_version))

    def _newest_brief(self, case_reference: str) -> Optional[BriefSpecMirror]:
        candidates = [b for b in self.config.briefs.values() if b.case_reference == case_reference]
        if not candidates:
            return None
        return max(candidates, key=lambda b: b.brief_version)

    def _result_set(self, reference: str, version_number: int) -> Optional[ResultSetCitation]:
        return self.config.result_sets.get(_result_key(reference, version_number))

    def _version(self, case_reference: str, version_number: int) -> Optional[WorkbookVersion]:
        return self.config.versions.get(_version_key(case_reference, version_number))

    def _latest_version(self, case_reference: str) -> Optional[WorkbookVersion]:
        versions = self._case_versions(case_reference)
        if not versions:
            return None
        return max(versions.values(), key=lambda v: v.version_number)

    def _binding_status(self, binding: RangeBinding) -> str:
        result = self._result_set(binding.result_set_reference, binding.version_number)
        return result.status if result else "MISSING"

    def _sheet_public(self, case_reference: str, sheet: Sheet) -> dict:
        return {
            "sheet_id": sheet.sheet_id,
            "title": sheet.title,
            "index": sheet.index,
            "row_count": sheet.row_count,
            "column_count": sheet.column_count,
            "frozen_row_count": sheet.frozen_row_count,
            "table_name": sheet.table_name,
            "header_labels": list(sheet.header_labels),
            "used_range": self._used_range_a1(case_reference, sheet.title),
            "editable": self._sheet_editable(case_reference, sheet.title),
        }

    def _binding_public(self, binding: RangeBinding) -> dict:
        return {
            "sheet_title": binding.sheet_title,
            "a1_range": binding.a1_range,
            "result_set_reference": binding.result_set_reference,
            "version_number": binding.version_number,
            "group_label": binding.group_label,
            "option_label": binding.option_label,
            "metric_code": binding.metric_code,
            "base_count": binding.base_count,
            "metadata_value": binding.metadata_value,
            "bound_at": binding.bound_at,
            "result_set_status": self._binding_status(binding),
        }

    def _version_public(self, version: WorkbookVersion) -> dict:
        return {
            "workbook_version_reference": version.workbook_version_reference,
            "version_number": version.version_number,
            "case_reference": version.case_reference,
            "status": version.status,
            "based_on_version": version.based_on_version,
            "brief_version": version.brief_version,
            "change_reason": version.change_reason,
            "sheet_names_in_order": list(version.sheet_names_in_order),
            "sheet_details": [d.model_dump() for d in version.sheet_details],
            "cells": [c.model_dump() for c in version.cells],
            "formula_error_cells": list(version.formula_error_cells),
            "named_ranges": [n.model_dump() for n in version.named_ranges],
            "range_bindings": [b.model_dump() for b in version.range_bindings],
            "result_set_citations": [c.model_dump() for c in version.result_set_citations],
            "changed_cells_vs_predecessor": [d.model_dump() for d in version.changed_cells_vs_predecessor],
            "declares_currency_amounts": version.declares_currency_amounts,
            "file_checksum": version.file_checksum,
            "checksum_algorithm": version.checksum_algorithm,
            "export_mime_type": version.export_mime_type,
            "handover_statement": version.handover_statement,
            "superseded_by_version_number": version.superseded_by_version_number,
            "saved_at": version.saved_at,
            "saved_at_local": version.saved_at_local,
        }

    def _handover_findings(self, case_reference: str, brief: BriefSpecMirror) -> List[dict]:
        findings: List[dict] = []

        def add(code: str, sheet_title, a1_range, detail: str) -> None:
            findings.append(
                {"code": code, "sheet_title": sheet_title, "a1_range": a1_range, "detail": detail}
            )

        sheets = sorted(self._case_sheets(case_reference).values(), key=lambda s: s.index)
        titles = [s.title for s in sheets]
        if titles != list(COMMITTED_SHEETS):
            add(
                "SHEET_ORDER_MISMATCH",
                None,
                None,
                f"sheets are {titles}; the client's committed handover order is {list(COMMITTED_SHEETS)}",
            )
        required = sorted(brief.required_sheets, key=lambda r: r.index)
        req_titles = [r.sheet_title for r in required]
        for r in required:
            if r.sheet_title not in titles:
                add("SHEET_MISSING", r.sheet_title, None, f"sheet {r.sheet_title} at index {r.index} is absent")
        if titles != req_titles:
            add(
                "SHEET_ORDER_MISMATCH",
                None,
                None,
                f"sheets are {titles}; the brief requires {req_titles}",
            )
        for r in required:
            sheet = self._sheet_by_title(case_reference, r.sheet_title)
            if sheet is None:
                continue
            if sheet.index != r.index:
                add(
                    "SHEET_ORDER_MISMATCH",
                    sheet.title,
                    None,
                    f"sheet sits at index {sheet.index}; the brief requires index {r.index}",
                )
            cells = self._case_cells(case_reference)
            actual = []
            for col in range(1, len(r.header_row) + 1):
                cell = cells.get(_cell_key(case_reference, r.sheet_title, _a1(1, col)))
                actual.append(cell.raw_input if cell is not None else "")
            if actual != list(r.header_row):
                add(
                    "TABLE_MISSING",
                    r.sheet_title,
                    f"{r.sheet_title}!A1",
                    f"table {r.table_name} header row is {actual}; expected {list(r.header_row)}",
                )
            data_cells = [
                c for c in cells.values() if c.sheet_title == r.sheet_title and c.row_index > 1
            ]
            has_citation = any(
                b.sheet_title == r.sheet_title for b in self._case_bindings(case_reference).values()
            )
            if not data_cells or not has_citation:
                add(
                    "TABLE_MISSING",
                    r.sheet_title,
                    f"{r.sheet_title}!A2",
                    f"table {r.table_name} carries no data rows or no result-set citation below its header row",
                )
            if not self._sheet_editable(case_reference, r.sheet_title):
                add(
                    "TABLE_NOT_EDITABLE",
                    r.sheet_title,
                    self._used_range_a1(case_reference, r.sheet_title),
                    f"table {r.table_name} is covered by a non-warning protection",
                )

        cells = self._case_cells(case_reference)
        bindings = list(self._case_bindings(case_reference).values())
        binding_rects = []
        for binding in bindings:
            try:
                binding_rects.append((binding, _parse_rect(binding.a1_range)))
            except ValueError:
                continue
        for cell in sorted(cells.values(), key=lambda c: (c.sheet_title, c.row_index, c.column_index)):
            if cell.row_index == 1:
                continue
            if cell.number_format_type == "CURRENCY":
                add(
                    "CURRENCY_FORMAT_PRESENT",
                    cell.sheet_title,
                    f"{cell.sheet_title}!{cell.a1_address}",
                    "the study holds counts, percentages and 1-5 rating means only",
                )
            if cell.error_value:
                add(
                    "FORMULA_ERROR",
                    cell.sheet_title,
                    f"{cell.sheet_title}!{cell.a1_address}",
                    f"cell holds {cell.error_value}",
                )
            if cell.kind == "TEXT":
                continue
            covered = False
            for binding, rect in binding_rects:
                if binding.sheet_title != cell.sheet_title:
                    continue
                if _rect_contains(rect, cell.row_index, cell.column_index):
                    covered = True
                    break
            if not covered:
                add(
                    "UNBOUND_FIGURE",
                    cell.sheet_title,
                    f"{cell.sheet_title}!{cell.a1_address}",
                    "figure cell carries no result-set citation",
                )

        for binding in bindings:
            label = f"{binding.sheet_title}!{binding.a1_range}"
            if binding.metric_code in ("PERCENT", "MEAN_RATING"):
                if binding.base_count is None or binding.base_count <= 0:
                    add(
                        "MISSING_BASE_COUNT",
                        binding.sheet_title,
                        label,
                        f"{binding.metric_code} citation has no positive base count",
                    )
            status = self._binding_status(binding)
            if status != "CURRENT":
                add(
                    "STALE_RESULT_SET",
                    binding.sheet_title,
                    label,
                    f"cites {binding.result_set_reference} version {binding.version_number}, which is {status}",
                )
                continue
            result = self._result_set(binding.result_set_reference, binding.version_number)
            row = None
            if result is not None:
                for candidate in result.rows:
                    if (
                        candidate.group_label == binding.group_label
                        and candidate.metric_code == binding.metric_code
                        and (candidate.option_label or "") == (binding.option_label or "")
                    ):
                        row = candidate
                        break
            if row is None:
                continue
            try:
                rect = _parse_rect(binding.a1_range)
            except ValueError:
                continue
            try:
                expected = Decimal(str(row.value))
            except (InvalidOperation, ValueError):
                expected = None
            for r in range(rect[0], rect[2] + 1):
                for c in range(rect[1], rect[3] + 1):
                    cell = cells.get(_cell_key(case_reference, binding.sheet_title, _a1(r, c)))
                    if cell is None or cell.kind == "TEXT" or cell.computed_value is None:
                        continue
                    if cell.row_index == 1:
                        continue
                    label = f"{binding.sheet_title}!{cell.a1_address}"
                    try:
                        actual = Decimal(cell.computed_value)
                    except (InvalidOperation, ValueError):
                        if rect == (rect[0], rect[1], rect[0], rect[1]) or binding.metric_code == "PERCENT":
                            add(
                                "BOUND_VALUE_MISMATCH",
                                binding.sheet_title,
                                label,
                                f"cell {cell.computed_value} is not numeric but the binding cites {binding.metric_code} {row.value} for {binding.group_label}",
                            )
                        continue
                    if expected is None:
                        continue
                    if not _values_match(actual, expected, binding.metric_code):
                        add(
                            "BOUND_VALUE_MISMATCH",
                            binding.sheet_title,
                            label,
                            f"cell {cell.computed_value} differs from the cited {binding.metric_code} {row.value} for {binding.group_label}"
                            + (f" option {binding.option_label}" if binding.option_label else "")
                            + "; cite each figure cell to the result row it came from",
                        )

        named = {n.purpose_code: n for n in self._case_named_ranges(case_reference).values()}
        for purpose in (
            brief.deck_requirement.headline_purpose_code,
            brief.deck_requirement.zone_table_purpose_code,
        ):
            if purpose not in named:
                add("NAMED_RANGE_MISSING", None, None, f"no {purpose} named range in the draft")
        findings.sort(
            key=lambda f: (f["code"], f["sheet_title"] or "", f["a1_range"] or "", f["detail"])
        )
        return findings

    def _brief_public(self, brief: BriefSpecMirror) -> dict:
        return {
            "case_reference": brief.case_reference,
            "brief_version": brief.brief_version,
            "issued_on": brief.issued_on,
            "fieldwork_start": brief.fieldwork_start,
            "fieldwork_end": brief.fieldwork_end,
            "question_scope": list(brief.question_scope),
            "site_scope": list(brief.site_scope),
            "zone_scope": list(brief.zone_scope),
            "required_sheets": [r.model_dump() for r in brief.required_sheets],
            "deck_requirement": brief.deck_requirement.model_dump(),
            "deliverable_due_date": brief.deliverable_due_date,
            "recorded_at": brief.recorded_at,
        }

    def _result_set_public(self, result: ResultSetCitation) -> dict:
        return {
            "result_set_reference": result.result_set_reference,
            "version_number": result.version_number,
            "case_reference": result.case_reference,
            "group_dimension": result.group_dimension,
            "response_set_version": result.response_set_version,
            "reference_table_version": result.reference_table_version,
            "rows": [r.model_dump() for r in result.rows],
            "checksum_algorithm": result.checksum_algorithm,
            "checksum_value": result.checksum_value,
            "status": result.status,
            "supersedes_version_number": result.supersedes_version_number,
            "recorded_at": result.recorded_at,
            "recorded_at_local": result.recorded_at_local,
        }

    def _require_draft(self, case_reference: str):
        workbook = self.config.workbooks.get(case_reference)
        if workbook is None:
            return None, _error(
                404,
                f"No workbook exists for case {case_reference}.",
                "NOT_FOUND",
                "case_reference",
            )
        if not workbook.draft_open:
            return None, _error(
                409,
                f"No draft is open for workbook {workbook.workbook_reference}.",
                "FAILED_PRECONDITION",
                "case_reference",
            )
        return workbook, None

    # ------------------------------------------------------------------ tools
    @tool
    def get_reference_data(self, category: Optional[str] = None) -> dict:
        """Return the closed catalogues accepted by this desk.

        Args:
            category: One of metric_codes, number_format_types, cell_error_values,
                value_input_options, value_render_options, change_reason_codes,
                handover_finding_codes, version_statuses or formula_functions. Omit for all.

        Returns:
            The requested catalogue, or a dictionary of every catalogue keyed by category name.
        """
        catalogues: Dict[str, list] = {
            "metric_codes": list(METRIC_CODES),
            "number_format_types": list(NUMBER_FORMAT_TYPES),
            "cell_error_values": list(CELL_ERROR_VALUES),
            "value_input_options": list(VALUE_INPUT_OPTIONS),
            "value_render_options": list(VALUE_RENDER_OPTIONS),
            "change_reason_codes": list(CHANGE_REASON_CODES),
            "handover_finding_codes": list(HANDOVER_FINDING_CODES),
            "version_statuses": list(VERSION_STATUSES),
            "formula_functions": list(FORMULA_FUNCTIONS),
        }
        if category is None:
            return catalogues
        if not isinstance(category, str) or category not in catalogues:
            return _error(
                400,
                f"Unknown category {category!r}; use one of {sorted(catalogues)}.",
                "INVALID_ARGUMENT",
                "category",
            )
        return {category: catalogues[category]}

    @tool
    def get_brief_spec(
        self, case_reference: str = CASE_DEFAULT, brief_version: Optional[int] = None
    ) -> dict:
        """Read the mirrored brief version this desk builds the workbook against.

        Args:
            case_reference: Study case, default CVT-2026-07.
            brief_version: Mirrored brief version to read; omit for the newest mirrored version.

        Returns:
            The brief record with required_sheets (sheet_title, index, table_name, header_row)
            and deck_requirement; refusals carry an error envelope.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _error(400, "case_reference must be a non-blank string.", "INVALID_ARGUMENT", "case_reference")
        if brief_version is None:
            brief = self._newest_brief(case_reference)
            if brief is None:
                return _error(
                    404,
                    f"No brief version is mirrored for case {case_reference}.",
                    "NOT_FOUND",
                    "case_reference",
                )
            return self._brief_public(brief)
        if not _is_int(brief_version):
            return _error(400, "brief_version must be an integer.", "INVALID_ARGUMENT", "brief_version")
        brief = self._brief(case_reference, brief_version)
        if brief is None:
            return _error(
                404,
                f"Brief version {brief_version} is not mirrored for case {case_reference}.",
                "NOT_FOUND",
                "brief_version",
            )
        return self._brief_public(brief)

    @tool
    def mirror_brief_spec(
        self,
        case_reference: str,
        brief_version: int,
        issued_on: str,
        fieldwork_start: str,
        fieldwork_end: str,
        question_scope: List[str],
        site_scope: List[str],
        zone_scope: List[str],
        required_sheets: List[Dict[str, Union[str, int, List[str]]]],
        deck_requirement: Dict[str, Union[str, int]],
        deliverable_due_date: str,
    ) -> dict:
        """Record an already-issued StudyDesk brief version so drafts can be built against it.

        Args:
            case_reference: Study case the brief covers, e.g. CVT-2026-07.
            brief_version: Numbered brief version; must exceed the newest mirrored version.
            issued_on: Issue date, YYYY-MM-DD.
            fieldwork_start: First fieldwork day, YYYY-MM-DD.
            fieldwork_end: Last fieldwork day, YYYY-MM-DD; not before fieldwork_start.
            question_scope: Question codes Q1-Q8 in scope.
            site_scope: Site codes S01-S12 in scope.
            zone_scope: Zone codes drawn from Z1, Z2, Z3.
            required_sheets: Three {sheet_title, index, table_name, header_row} objects.
            deck_requirement: {slide_count, bound_slide, headline_purpose_code, zone_table_purpose_code}.
            deliverable_due_date: Client due date, YYYY-MM-DD.

        Returns:
            The recorded brief mirror; a brief version is never re-recorded or edited, so a
            changed spec must arrive as a higher brief_version.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _error(400, "case_reference must be a non-blank string.", "INVALID_ARGUMENT", "case_reference")
        if not _is_int(brief_version) or brief_version < 1:
            return _error(400, "brief_version must be an integer of at least 1.", "INVALID_ARGUMENT", "brief_version")
        key = _brief_key(case_reference, brief_version)
        if key in self.config.briefs:
            return _error(
                409,
                f"Brief version {brief_version} is already mirrored for case {case_reference}; a changed spec must be issued as a higher version.",
                "ALREADY_EXISTS",
                "brief_version",
            )
        newest = self._newest_brief(case_reference)
        if newest is not None and brief_version <= newest.brief_version:
            return _error(
                409,
                f"Brief version {brief_version} is not greater than mirrored version {newest.brief_version} for case {case_reference}.",
                "ALREADY_EXISTS",
                "brief_version",
            )
        try:
            issued = _parse_exact_date(issued_on, "issued_on")
            start = _parse_exact_date(fieldwork_start, "fieldwork_start")
            end = _parse_exact_date(fieldwork_end, "fieldwork_end")
            _parse_exact_date(deliverable_due_date, "deliverable_due_date")
        except ValueError as exc:
            return _error(400, str(exc), "INVALID_ARGUMENT", "issued_on")
        if end < start:
            return _error(
                400,
                f"fieldwork_end {fieldwork_end} precedes fieldwork_start {fieldwork_start}.",
                "INVALID_ARGUMENT",
                "fieldwork_end",
            )
        if issued > start:
            return _error(
                400,
                f"issued_on {issued_on} is after the fieldwork start {fieldwork_start}.",
                "INVALID_ARGUMENT",
                "issued_on",
            )
        for name, values, allowed in (
            ("question_scope", question_scope, QUESTION_CODES),
            ("site_scope", site_scope, SITE_CODES),
            ("zone_scope", zone_scope, ZONE_CODES),
        ):
            if not isinstance(values, list) or not values:
                return _error(400, f"{name} must be a non-empty list.", "INVALID_ARGUMENT", name)
            cleaned: List[str] = []
            for item in values:
                if not isinstance(item, str) or item not in allowed:
                    return _error(
                        400,
                        f"{name} value {item!r} is not one of {allowed}.",
                        "INVALID_ARGUMENT",
                        name,
                    )
                if item in cleaned:
                    return _error(400, f"{name} repeats {item}. ", "INVALID_ARGUMENT", name)
                cleaned.append(item)
        if not isinstance(required_sheets, list) or len(required_sheets) != 3:
            return _error(
                400,
                "required_sheets must hold exactly three sheet specifications.",
                "INVALID_ARGUMENT",
                "required_sheets",
            )
        specs: List[RequiredSheet] = []
        titles: List[str] = []
        for entry in required_sheets:
            if not isinstance(entry, dict):
                return _error(400, "Each required_sheets entry must be an object.", "INVALID_ARGUMENT", "required_sheets")
            title = entry.get("sheet_title")
            index = entry.get("index")
            table_name = entry.get("table_name")
            header_row = entry.get("header_row")
            if not isinstance(title, str) or not title.strip():
                return _error(400, "sheet_title must be a non-blank string.", "INVALID_ARGUMENT", "required_sheets")
            if len(title) > 100:
                return _error(400, f"sheet_title {title} exceeds 100 characters.", "INVALID_ARGUMENT", "required_sheets")
            if title in titles:
                return _error(400, f"sheet_title {title} is duplicated.", "INVALID_ARGUMENT", "required_sheets")
            if not _is_int(index) or index < 0:
                return _error(400, f"index for {title} must be a non-negative integer.", "INVALID_ARGUMENT", "required_sheets")
            if not isinstance(table_name, str) or not table_name.strip():
                return _error(400, f"table_name for {title} must be a non-blank string.", "INVALID_ARGUMENT", "required_sheets")
            if not isinstance(header_row, list) or not header_row:
                return _error(400, f"header_row for {title} must be a non-empty list.", "INVALID_ARGUMENT", "required_sheets")
            labels: List[str] = []
            for label in header_row:
                if not isinstance(label, str) or not label.strip():
                    return _error(400, f"header_row labels for {title} must be non-blank strings.", "INVALID_ARGUMENT", "required_sheets")
                labels.append(label)
            titles.append(title)
            specs.append(RequiredSheet(sheet_title=title, index=index, table_name=table_name, header_row=labels))
        if [s.index for s in specs] != [0, 1, 2]:
            return _error(
                400,
                f"required_sheets indexes must ascend 0, 1, 2 in order; got {[s.index for s in specs]}.",
                "INVALID_ARGUMENT",
                "required_sheets",
            )
        if titles != list(COMMITTED_SHEETS):
            return _error(
                400,
                f"required_sheets must list the client's committed sheets in order {list(COMMITTED_SHEETS)}; got {titles}.",
                "INVALID_ARGUMENT",
                "required_sheets",
            )
        if not isinstance(deck_requirement, dict):
            return _error(400, "deck_requirement must be an object.", "INVALID_ARGUMENT", "deck_requirement")
        slide_count = deck_requirement.get("slide_count")
        bound_slide = deck_requirement.get("bound_slide")
        headline = deck_requirement.get("headline_purpose_code")
        zone_table = deck_requirement.get("zone_table_purpose_code")
        if not _is_int(slide_count) or slide_count < 1:
            return _error(400, "deck_requirement.slide_count must be a positive integer.", "INVALID_ARGUMENT", "deck_requirement")
        if not _is_int(bound_slide) or bound_slide < 1 or bound_slide > slide_count:
            return _error(400, "deck_requirement.bound_slide must be a slide number within slide_count.", "INVALID_ARGUMENT", "deck_requirement")
        if headline != "SLIDE4_HEADLINE" or zone_table != "SLIDE4_ZONE_TABLE":
            return _error(
                400,
                "deck_requirement must name purpose codes SLIDE4_HEADLINE and SLIDE4_ZONE_TABLE.",
                "INVALID_ARGUMENT",
                "deck_requirement",
            )
        brief = BriefSpecMirror(
            mirror_key=key,
            case_reference=case_reference,
            brief_version=brief_version,
            issued_on=issued_on,
            fieldwork_start=fieldwork_start,
            fieldwork_end=fieldwork_end,
            question_scope=list(question_scope),
            site_scope=list(site_scope),
            zone_scope=list(zone_scope),
            required_sheets=specs,
            deck_requirement=DeckRequirement(
                slide_count=slide_count,
                bound_slide=bound_slide,
                headline_purpose_code=headline,
                zone_table_purpose_code=zone_table,
            ),
            deliverable_due_date=deliverable_due_date,
            recorded_at=self._now(),
        )
        self.config.briefs[key] = brief
        self._commit()
        return self._brief_public(self.config.briefs[key])

    @tool
    def mirror_result_set(
        self,
        result_set_reference: str,
        version_number: int,
        case_reference: str,
        group_dimension: Literal["ZONE", "QUESTION"],
        response_set_version: int,
        reference_table_version: int,
        rows: List[Dict[str, Union[str, int, float, None]]],
        checksum_algorithm: str,
        checksum_value: str,
    ) -> dict:
        """Mirror an issued TabDesk result-set version as the only lawful source of workbook figures.

        Args:
            result_set_reference: Result-set family identifier, e.g. RS-CVT-2026-07-ZONE.
            version_number: Version of that family; must exceed the newest mirrored version.
            case_reference: Study case the figures belong to, e.g. CVT-2026-07.
            group_dimension: ZONE (labels Z1-Z3) or QUESTION (labels Q1-Q8).
            response_set_version: FieldDesk response-set version the figures came from.
            reference_table_version: SiteIndex reference-table version used for the site join.
            rows: Rows {group_label, option_label, metric_code, value, base_count}; option_label
                only for Q3 answer-option rows.
            checksum_algorithm: SHA-256.
            checksum_value: Producer checksum, carried through unchanged.

        Returns:
            The mirrored citation with status CURRENT; the family's previous version becomes
            SUPERSEDED and drafts citing it turn stale until re-bound.
        """
        if not isinstance(result_set_reference, str) or not result_set_reference.strip():
            return _error(400, "result_set_reference must be a non-blank string.", "INVALID_ARGUMENT", "result_set_reference")
        if not _is_int(version_number) or version_number < 1:
            return _error(400, "version_number must be an integer of at least 1.", "INVALID_ARGUMENT", "version_number")
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _error(400, "case_reference must be a non-blank string.", "INVALID_ARGUMENT", "case_reference")
        if group_dimension not in ("ZONE", "QUESTION"):
            return _error(400, "group_dimension must be ZONE or QUESTION.", "INVALID_ARGUMENT", "group_dimension")
        if not _is_int(response_set_version) or response_set_version < 1:
            return _error(400, "response_set_version must be a positive integer.", "INVALID_ARGUMENT", "response_set_version")
        if not _is_int(reference_table_version) or reference_table_version < 1:
            return _error(400, "reference_table_version must be a positive integer.", "INVALID_ARGUMENT", "reference_table_version")
        if checksum_algorithm != "SHA-256":
            return _error(400, "checksum_algorithm must be SHA-256.", "INVALID_ARGUMENT", "checksum_algorithm")
        if not isinstance(checksum_value, str) or not checksum_value.strip():
            return _error(400, "checksum_value must be a non-blank string.", "INVALID_ARGUMENT", "checksum_value")
        key = _result_key(result_set_reference, version_number)
        if key in self.config.result_sets:
            return _error(
                409,
                f"Result set {result_set_reference} version {version_number} is already mirrored; a revised result set must carry a higher version_number.",
                "ALREADY_EXISTS",
                "version_number",
            )
        family = [r for r in self.config.result_sets.values() if r.result_set_reference == result_set_reference]
        if family:
            newest = max(family, key=lambda r: r.version_number)
            if version_number <= newest.version_number:
                return _error(
                    409,
                    f"Result set {result_set_reference} version {version_number} is not greater than mirrored version {newest.version_number}.",
                    "ALREADY_EXISTS",
                    "version_number",
                )
            if newest.case_reference != case_reference:
                return _error(
                    409,
                    f"Result set {result_set_reference} belongs to case {newest.case_reference}, not {case_reference}.",
                    "FAILED_PRECONDITION",
                    "case_reference",
                )
        if not isinstance(rows, list) or not rows:
            return _error(400, "rows must be a non-empty list.", "INVALID_ARGUMENT", "rows")
        allowed_labels = ZONE_CODES if group_dimension == "ZONE" else QUESTION_CODES
        parsed_rows: List[ResultRow] = []
        for entry in rows:
            if not isinstance(entry, dict):
                return _error(400, "Each row must be an object.", "INVALID_ARGUMENT", "rows")
            label = entry.get("group_label")
            option = entry.get("option_label")
            metric = entry.get("metric_code")
            value = entry.get("value")
            base = entry.get("base_count")
            if not isinstance(label, str) or label not in allowed_labels:
                return _error(
                    400,
                    f"group_label {label!r} is not one of {allowed_labels} for a {group_dimension} result set.",
                    "INVALID_ARGUMENT",
                    "rows",
                )
            if option is not None and (not isinstance(option, str) or not option.strip()):
                return _error(400, "option_label must be a non-blank string or null.", "INVALID_ARGUMENT", "rows")
            if not isinstance(metric, str) or metric not in METRIC_CODES:
                return _error(400, f"metric_code {metric!r} is not one of {METRIC_CODES}.", "INVALID_ARGUMENT", "rows")
            if not _is_num(value) or not math.isfinite(float(value)):
                return _error(400, f"value for {label}/{metric} must be a finite number.", "INVALID_ARGUMENT", "rows")
            if base is not None and (not _is_int(base) or base < 0):
                return _error(400, f"base_count for {label}/{metric} must be a non-negative integer or null.", "INVALID_ARGUMENT", "rows")
            if metric in ("PERCENT", "MEAN_RATING") and (base is None or base <= 0):
                return _error(
                    400,
                    f"{metric} row for {label} needs a positive base_count: the base travels with the figure.",
                    "INVALID_ARGUMENT",
                    "rows",
                )
            parsed_rows.append(
                ResultRow(
                    group_label=label,
                    option_label=option,
                    metric_code=metric,
                    value=float(value),
                    base_count=base,
                )
            )
        previous_version = None
        if family:
            previous = max(family, key=lambda r: r.version_number)
            previous_version = previous.version_number
            if previous.status == "CURRENT":
                previous.status = "SUPERSEDED"
        citation = ResultSetCitation(
            citation_key=key,
            result_set_reference=result_set_reference,
            version_number=version_number,
            case_reference=case_reference,
            group_dimension=group_dimension,
            response_set_version=response_set_version,
            reference_table_version=reference_table_version,
            rows=parsed_rows,
            checksum_algorithm=checksum_algorithm,
            checksum_value=checksum_value,
            status="CURRENT",
            supersedes_version_number=previous_version,
            recorded_at=self._now(),
            recorded_at_local=_local_iso(self._now()),
        )
        self.config.result_sets[key] = citation
        self._commit()
        return self._result_set_public(self.config.result_sets[key])

    @tool
    def list_result_sets(
        self,
        case_reference: Optional[str] = None,
        status: Optional[str] = None,
        group_dimension: Optional[str] = None,
    ) -> dict:
        """List mirrored result-set versions so a figure can be re-bound to the current version.

        Args:
            case_reference: Restrict to one study case; omit for all cases held.
            status: CURRENT, SUPERSEDED or VOID; omit for all statuses.
            group_dimension: ZONE or QUESTION; omit for both.

        Returns:
            {result_sets, count} with newest version first inside each family, each entry carrying
            reference, version, status, group dimension, cited versions, row count and checksum.
        """
        if status is not None and status not in ("CURRENT", "SUPERSEDED", "VOID"):
            return _error(400, "status must be CURRENT, SUPERSEDED or VOID.", "INVALID_ARGUMENT", "status")
        if group_dimension is not None and group_dimension not in ("ZONE", "QUESTION"):
            return _error(400, "group_dimension must be ZONE or QUESTION.", "INVALID_ARGUMENT", "group_dimension")
        entries = []
        for result in self.config.result_sets.values():
            if case_reference is not None and result.case_reference != case_reference:
                continue
            if status is not None and result.status != status:
                continue
            if group_dimension is not None and result.group_dimension != group_dimension:
                continue
            entries.append(result)
        entries.sort(key=lambda r: (r.result_set_reference, -r.version_number))
        return {
            "result_sets": [
                {
                    "result_set_reference": r.result_set_reference,
                    "version_number": r.version_number,
                    "status": r.status,
                    "group_dimension": r.group_dimension,
                    "response_set_version": r.response_set_version,
                    "reference_table_version": r.reference_table_version,
                    "row_count": len(r.rows),
                    "checksum_value": r.checksum_value,
                }
                for r in entries
            ],
            "count": len(entries),
        }

    @tool
    def get_result_set(self, result_set_reference: str, version_number: Optional[int] = None) -> dict:
        """Read one mirrored result-set version in full, including every row and base count.

        Args:
            result_set_reference: Result-set family identifier, e.g. RS-CVT-2026-07-ZONE.
            version_number: Version to read; omit for the newest mirrored version of the family.

        Returns:
            The complete citation with rows, checksum, status and cited versions, whatever the
            status, so superseded evidence stays inspectable.
        """
        if not isinstance(result_set_reference, str) or not result_set_reference.strip():
            return _error(400, "result_set_reference must be a non-blank string.", "INVALID_ARGUMENT", "result_set_reference")
        if version_number is None:
            family = [r for r in self.config.result_sets.values() if r.result_set_reference == result_set_reference]
            if not family:
                return _error(
                    404,
                    f"Result set {result_set_reference} is not mirrored.",
                    "NOT_FOUND",
                    "result_set_reference",
                )
            result = max(family, key=lambda r: r.version_number)
            return self._result_set_public(result)
        if not _is_int(version_number):
            return _error(400, "version_number must be an integer.", "INVALID_ARGUMENT", "version_number")
        result = self._result_set(result_set_reference, version_number)
        if result is None:
            return _error(
                404,
                f"Result set {result_set_reference} version {version_number} is not mirrored.",
                "NOT_FOUND",
                "version_number",
            )
        return self._result_set_public(result)

    @tool
    def start_workbook_draft(
        self,
        case_reference: str,
        brief_version: int,
        based_on_version: Optional[int] = None,
    ) -> dict:
        """Open the writable draft: either the first draft with the brief's three sheets, or a clone of a saved version.

        Args:
            case_reference: Study case to open a draft for, e.g. CVT-2026-07.
            brief_version: Mirrored brief version the draft is built against.
            based_on_version: Saved workbook version to clone cells, bindings and named ranges from;
                omit for the first draft.

        Returns:
            The workbook root with sheets in committed index order; only one draft may be open, so
            save or discard the current one first.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _error(400, "case_reference must be a non-blank string.", "INVALID_ARGUMENT", "case_reference")
        if not _is_int(brief_version):
            return _error(400, "brief_version must be an integer.", "INVALID_ARGUMENT", "brief_version")
        brief = self._brief(case_reference, brief_version)
        if brief is None:
            return _error(
                404,
                f"Brief version {brief_version} is not mirrored for case {case_reference}; mirror it first.",
                "NOT_FOUND",
                "brief_version",
            )
        workbook = self.config.workbooks.get(case_reference)
        if workbook is not None and workbook.draft_open:
            return _error(
                409,
                f"A draft is already open for workbook {workbook.workbook_reference}; save or discard it before starting another.",
                "FAILED_PRECONDITION",
                "case_reference",
            )
        predecessor = None
        if based_on_version is not None:
            if not _is_int(based_on_version):
                return _error(400, "based_on_version must be an integer.", "INVALID_ARGUMENT", "based_on_version")
            predecessor = self._version(case_reference, based_on_version)
            if predecessor is None:
                return _error(
                    404,
                    f"Workbook version {based_on_version} does not exist for case {case_reference}.",
                    "NOT_FOUND",
                    "based_on_version",
                )
            predecessor_brief = self._brief(case_reference, predecessor.brief_version)
            if predecessor_brief is not None and predecessor_brief.brief_version != brief_version:
                return _error(
                    400,
                    f"Version {based_on_version} was built against brief version {predecessor.brief_version}; a clone must cite the same brief version.",
                    "INVALID_ARGUMENT",
                    "brief_version",
                )
        if workbook is None:
            workbook = Workbook(
                workbook_reference=f"WB-{case_reference}",
                case_reference=case_reference,
                title=f"{case_reference} Workbook",
                brief_version=brief_version,
            )
        workbook.brief_version = brief_version
        workbook.draft_open = True
        workbook.draft_based_on_version = based_on_version
        workbook.draft_opened_at = self._now()
        self.config.workbooks[case_reference] = workbook

        for key in list(self._case_cells(case_reference)):
            del self.config.cells[key]
        for key in list(self._case_bindings(case_reference)):
            del self.config.bindings[key]
        for key in list(self._case_named_ranges(case_reference)):
            del self.config.named_ranges[key]
        for key in list(self._case_protections(case_reference)):
            del self.config.protections[key]
        for key in list(self._case_sheets(case_reference)):
            del self.config.sheets[key]

        for spec in sorted(brief.required_sheets, key=lambda r: r.index):
            sheet = Sheet(
                sheet_key=_sheet_key(case_reference, spec.sheet_title),
                sheet_id=spec.index,
                title=spec.sheet_title,
                index=spec.index,
                table_name=spec.table_name,
                header_labels=list(spec.header_row),
            )
            self.config.sheets[sheet.sheet_key] = sheet
            for col, label in enumerate(spec.header_row, start=1):
                address = _a1(1, col)
                cell = WrittenCell(
                    cell_key=_cell_key(case_reference, spec.sheet_title, address),
                    sheet_title=spec.sheet_title,
                    a1_address=address,
                    row_index=1,
                    column_index=col,
                    kind="TEXT",
                    raw_input=label,
                    number_format_type="TEXT",
                )
                self.config.cells[cell.cell_key] = cell

        if predecessor is not None:
            for frozen in predecessor.cells:
                if frozen.sheet_title not in [s.sheet_title for s in brief.required_sheets]:
                    continue
                row, col = _parse_a1(frozen.a1_address)
                cell = WrittenCell(
                    cell_key=_cell_key(case_reference, frozen.sheet_title, frozen.a1_address),
                    sheet_title=frozen.sheet_title,
                    a1_address=frozen.a1_address,
                    row_index=row,
                    column_index=col,
                    kind=frozen.kind,
                    raw_input=frozen.raw_input,
                    formula=frozen.formula,
                    computed_value=frozen.computed_value,
                    error_value=frozen.error_value,
                    number_format_type=frozen.number_format_type,
                )
                self.config.cells[cell.cell_key] = cell
            for frozen in predecessor.range_bindings:
                binding = RangeBinding(
                    binding_key=_binding_key(case_reference, frozen.sheet_title, frozen.a1_range),
                    sheet_title=frozen.sheet_title,
                    a1_range=frozen.a1_range,
                    result_set_reference=frozen.result_set_reference,
                    version_number=frozen.version_number,
                    group_dimension="ZONE",
                    group_label=frozen.group_label,
                    option_label=frozen.option_label,
                    metric_code=frozen.metric_code,
                    base_count=frozen.base_count,
                    metadata_value="",
                    bound_at=self._now(),
                )
                cited = self._result_set(frozen.result_set_reference, frozen.version_number)
                if cited is not None:
                    binding.group_dimension = cited.group_dimension
                binding.metadata_value = (
                    f"{binding.result_set_reference}@v{binding.version_number}|{binding.group_label}"
                    f"|{binding.metric_code}|base={binding.base_count if binding.base_count is not None else 'none'}"
                )
                self.config.bindings[binding.binding_key] = binding
            for frozen in predecessor.named_ranges:
                named = NamedRange(
                    range_key=_range_key(case_reference, frozen.purpose_code),
                    name=frozen.name,
                    purpose_code=frozen.purpose_code,
                    sheet_title=frozen.sheet_title,
                    a1_range=frozen.a1_range,
                )
                self.config.named_ranges[named.range_key] = named

        self._evaluate_cells(case_reference, self._case_cells(case_reference))
        self._commit()
        return self._workbook_public(case_reference)

    def _workbook_public(self, case_reference: str) -> dict:
        workbook = self.config.workbooks[case_reference]
        sheets = sorted(self._case_sheets(case_reference).values(), key=lambda s: s.index)
        named_ranges = sorted(
            self._case_named_ranges(case_reference).values(), key=lambda n: n.purpose_code
        )
        protections = sorted(
            self._case_protections(case_reference).values(), key=lambda p: p.protected_range_id
        )
        bindings = sorted(
            self._case_bindings(case_reference).values(),
            key=lambda b: (b.sheet_title, b.a1_range),
        )
        return {
            "workbook_reference": workbook.workbook_reference,
            "case_reference": workbook.case_reference,
            "title": workbook.title,
            "locale": workbook.locale,
            "time_zone": workbook.time_zone,
            "auto_recalc": workbook.auto_recalc,
            "brief_version": workbook.brief_version,
            "draft_open": workbook.draft_open,
            "draft_based_on_version": workbook.draft_based_on_version,
            "draft_opened_at": workbook.draft_opened_at,
            "latest_saved_version_number": workbook.latest_saved_version_number,
            "sheets": [self._sheet_public(case_reference, s) for s in sheets],
            "named_ranges": [n.model_dump() for n in named_ranges],
            "protected_ranges": [p.model_dump() for p in protections],
            "bindings": [self._binding_public(b) for b in bindings],
        }

    @tool
    def get_workbook(self, case_reference: str = CASE_DEFAULT) -> dict:
        """Read the workbook root and its open draft with sheets, used ranges, protections, named ranges and citations.

        Args:
            case_reference: Study case whose workbook to read, e.g. CVT-2026-07.

        Returns:
            The workbook root, draft flags and, for the draft, sheets in index order, named ranges,
            protections and every binding with its cited result-set status so stale citations show.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _error(400, "case_reference must be a non-blank string.", "INVALID_ARGUMENT", "case_reference")
        workbook = self.config.workbooks.get(case_reference)
        if workbook is None:
            return _error(
                404,
                f"No workbook or draft exists for case {case_reference}.",
                "NOT_FOUND",
                "case_reference",
            )
        if workbook.draft_open:
            return self._workbook_public(case_reference)
        latest = self._latest_version(case_reference)
        payload = {
            "workbook_reference": workbook.workbook_reference,
            "case_reference": workbook.case_reference,
            "title": workbook.title,
            "locale": workbook.locale,
            "time_zone": workbook.time_zone,
            "auto_recalc": workbook.auto_recalc,
            "brief_version": workbook.brief_version,
            "draft_open": False,
            "draft_based_on_version": None,
            "draft_opened_at": None,
            "latest_saved_version_number": workbook.latest_saved_version_number,
            "sheets": [],
            "named_ranges": [],
            "protected_ranges": [],
            "bindings": [],
        }
        if latest is not None:
            payload["sheets"] = [
                {
                    "title": d.title,
                    "index": d.index,
                    "table_name": d.table_name,
                    "row_count": d.row_count,
                    "column_count": d.column_count,
                    "editable": d.editable,
                }
                for d in latest.sheet_details
            ]
            payload["named_ranges"] = [n.model_dump() for n in latest.named_ranges]
            payload["bindings"] = [b.model_dump() for b in latest.range_bindings]
        return payload

    @tool
    def discard_workbook_draft(self, case_reference: str, reason_code: str) -> dict:
        """Discard the open draft without minting a version number.

        Args:
            case_reference: Study case whose open draft to discard, e.g. CVT-2026-07.
            reason_code: Why the draft is abandoned: RESULT_SET_SUPERSEDED, CELL_CORRECTION,
                CITATION_REBIND or INITIAL_BUILD.

        Returns:
            The cleared draft flags with version_minted null and the unchanged latest saved
            version number; saved versions stay readable.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _error(400, "case_reference must be a non-blank string.", "INVALID_ARGUMENT", "case_reference")
        if reason_code not in CHANGE_REASON_CODES:
            return _error(
                400,
                f"reason_code {reason_code!r} is not one of {CHANGE_REASON_CODES}.",
                "INVALID_ARGUMENT",
                "reason_code",
            )
        workbook, refusal = self._require_draft(case_reference)
        if refusal is not None:
            return refusal
        for key in list(self._case_cells(case_reference)):
            del self.config.cells[key]
        for key in list(self._case_bindings(case_reference)):
            del self.config.bindings[key]
        for key in list(self._case_named_ranges(case_reference)):
            del self.config.named_ranges[key]
        for key in list(self._case_protections(case_reference)):
            del self.config.protections[key]
        for key in list(self._case_sheets(case_reference)):
            del self.config.sheets[key]
        workbook.draft_open = False
        workbook.draft_based_on_version = None
        workbook.draft_opened_at = None
        self._commit()
        return {
            "workbook_reference": workbook.workbook_reference,
            "case_reference": case_reference,
            "draft_open": False,
            "discarded_at": self._now(),
            "discarded_at_local": _local_iso(self._now()),
            "reason_code": reason_code,
            "version_minted": None,
            "latest_saved_version_number": workbook.latest_saved_version_number,
        }

    @tool
    def write_range(
        self,
        case_reference: str,
        sheet_title: str,
        a1_range: str,
        values: List[List[Union[str, int, float, None]]],
        value_input_option: Literal["RAW", "USER_ENTERED"] = "USER_ENTERED",
        number_format_type: Optional[str] = None,
    ) -> dict:
        """Write values and real formulas into an A1 rectangle of a committed sheet of the open draft.

        Args:
            case_reference: Study case whose open draft is written, e.g. CVT-2026-07.
            sheet_title: Target tab: Zone Summary, Q3 Frequency or Q5 Ratings.
            a1_range: Target rectangle such as A2:D4; the sheet prefix may be included.
            values: ROWS-major rows of inputs matching the rectangle; with USER_ENTERED a string
                starting with = is stored as a live formula.
            value_input_option: USER_ENTERED (default) parses a leading = as a formula; RAW stores
                every input literally as text.
            number_format_type: TEXT, NUMBER, PERCENT, DATE, TIME, DATE_TIME or SCIENTIFIC;
                defaults to NUMBER for numbers and formulas and TEXT otherwise.

        Returns:
            The updated range and per-cell kind, formula, computed value and error value; writing
            over a bound cell removes that citation so the figure must be re-cited.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _error(400, "case_reference must be a non-blank string.", "INVALID_ARGUMENT", "case_reference")
        if value_input_option not in VALUE_INPUT_OPTIONS:
            return _error(
                400,
                f"value_input_option {value_input_option!r} is not one of {VALUE_INPUT_OPTIONS}.",
                "INVALID_ARGUMENT",
                "value_input_option",
            )
        if number_format_type is not None:
            if number_format_type == "CURRENCY":
                return _error(
                    400,
                    "Number format CURRENCY is not permitted: the study holds counts, percentages and 1-5 rating means only.",
                    "INVALID_ARGUMENT",
                    "number_format_type",
                )
            if number_format_type not in NUMBER_FORMAT_TYPES:
                return _error(
                    400,
                    f"number_format_type {number_format_type!r} is not one of {NUMBER_FORMAT_TYPES}.",
                    "INVALID_ARGUMENT",
                    "number_format_type",
                )
        workbook, refusal = self._require_draft(case_reference)
        if refusal is not None:
            return refusal
        sheet = self._sheet_by_title(case_reference, sheet_title)
        if sheet is None:
            return _error(
                404,
                f"Sheet {sheet_title!r} does not exist in the open draft; the draft holds {[s.title for s in self._case_sheets(case_reference).values()]}.",
                "NOT_FOUND",
                "sheet_title",
            )
        try:
            r1, c1, r2, c2 = _parse_rect(a1_range)
        except ValueError as exc:
            return _error(400, str(exc), "INVALID_ARGUMENT", "a1_range")
        if r2 > sheet.row_count or c2 > sheet.column_count:
            return _error(
                400,
                f"Range {a1_range} lies outside the grid of sheet {sheet_title} ({sheet.row_count} rows by {sheet.column_count} columns).",
                "INVALID_ARGUMENT",
                "a1_range",
            )
        if not isinstance(values, list) or not values:
            return _error(400, "values must be a non-empty list of rows.", "INVALID_ARGUMENT", "values")
        expected_rows = r2 - r1 + 1
        expected_cols = c2 - c1 + 1
        if len(values) != expected_rows:
            return _error(
                400,
                f"values has {len(values)} rows but range {a1_range} needs {expected_rows}.",
                "INVALID_ARGUMENT",
                "values",
            )
        staged: List[WrittenCell] = []
        for row_offset, row in enumerate(values):
            if not isinstance(row, list):
                return _error(400, "Each values row must be a list of cells.", "INVALID_ARGUMENT", "values")
            if len(row) != expected_cols:
                return _error(
                    400,
                    f"Row {row_offset + 1} of values has {len(row)} cells but range {a1_range} needs {expected_cols}.",
                    "INVALID_ARGUMENT",
                    "values",
                )
            for col_offset, raw in enumerate(row):
                if isinstance(raw, bool):
                    return _error(
                        400,
                        "Cell values must be strings or numbers, not booleans.",
                        "INVALID_ARGUMENT",
                        "values",
                    )
                if isinstance(raw, float) and not math.isfinite(raw):
                    return _error(400, "Cell numbers must be finite.", "INVALID_ARGUMENT", "values")
                if isinstance(raw, (dict, list)):
                    return _error(400, "Cell values must be strings or numbers.", "INVALID_ARGUMENT", "values")
                row_index = r1 + row_offset
                column_index = c1 + col_offset
                address = _a1(row_index, column_index)
                if raw is None:
                    kind = "TEXT"
                    raw_text = ""
                    formula = None
                elif value_input_option == "USER_ENTERED" and isinstance(raw, str) and raw.startswith("="):
                    kind = "FORMULA"
                    raw_text = raw
                    formula = raw[1:]
                elif isinstance(raw, (int, float)):
                    kind = "NUMBER"
                    raw_text = _dec_str(Decimal(str(raw)))
                    formula = None
                else:
                    kind = "TEXT"
                    raw_text = str(raw)
                    formula = None
                fmt = number_format_type
                if fmt is None:
                    fmt = "NUMBER" if kind in ("NUMBER", "FORMULA") else "TEXT"
                cell = WrittenCell(
                    cell_key=_cell_key(case_reference, sheet_title, address),
                    sheet_title=sheet_title,
                    a1_address=address,
                    row_index=row_index,
                    column_index=column_index,
                    kind=kind,
                    raw_input=raw_text,
                    formula=formula,
                    number_format_type=fmt,
                )
                staged.append(cell)

        replaced_bindings = []
        new_rect = (r1, c1, r2, c2)
        for binding_key, binding in list(self._case_bindings(case_reference).items()):
            if binding.sheet_title != sheet_title:
                continue
            try:
                brect = _parse_rect(binding.a1_range)
            except ValueError:
                continue
            if _rect_overlap(brect, new_rect):
                replaced_bindings.append(binding.a1_range)
                del self.config.bindings[binding_key]

        for cell in staged:
            self.config.cells[cell.cell_key] = cell
        computed = self._evaluate_cells(case_reference, self._case_cells(case_reference))
        self._commit()
        cells_payload = []
        for cell in staged:
            live = self.config.cells[cell.cell_key]
            cells_payload.append(
                {
                    "a1_address": live.a1_address,
                    "kind": live.kind,
                    "raw_input": live.raw_input,
                    "formula": live.formula,
                    "computed_value": live.computed_value,
                    "error_value": live.error_value,
                    "number_format_type": live.number_format_type,
                }
            )
        return {
            "sheet_title": sheet_title,
            "updated_range": f"{sheet_title}!{_a1(r1, c1)}" + (f":{_a1(r2, c2)}" if new_rect != (r1, c1, r1, c1) else ""),
            "updated_rows": expected_rows,
            "updated_columns": expected_cols,
            "updated_cells": len(staged),
            "value_input_option": value_input_option,
            "cells": cells_payload,
            "removed_bindings": sorted(replaced_bindings),
        }

    @tool
    def get_range(
        self,
        case_reference: str,
        sheet_title: str,
        a1_range: Optional[str] = None,
        value_render_option: Literal["FORMATTED_VALUE", "UNFORMATTED_VALUE", "FORMULA"] = "FORMATTED_VALUE",
    ) -> dict:
        """Read what is stored in a rectangle of the open draft: raw input, formula, computed value and citation.

        Args:
            case_reference: Study case whose draft to read, e.g. CVT-2026-07.
            sheet_title: Tab to read: Zone Summary, Q3 Frequency or Q5 Ratings.
            a1_range: Rectangle such as A1:D4; omit for the sheet's whole used range.
            value_render_option: FORMATTED_VALUE (default), UNFORMATTED_VALUE or FORMULA.

        Returns:
            The range, ragged rows of values and per-cell kind, formula, computed value, error,
            number format and bound citation; a pure read that writes nothing.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _error(400, "case_reference must be a non-blank string.", "INVALID_ARGUMENT", "case_reference")
        if value_render_option not in VALUE_RENDER_OPTIONS:
            return _error(
                400,
                f"value_render_option {value_render_option!r} is not one of {VALUE_RENDER_OPTIONS}.",
                "INVALID_ARGUMENT",
                "value_render_option",
            )
        workbook, refusal = self._require_draft(case_reference)
        if refusal is not None:
            return refusal
        sheet = self._sheet_by_title(case_reference, sheet_title)
        if sheet is None:
            return _error(
                404,
                f"Sheet {sheet_title!r} does not exist in the open draft.",
                "NOT_FOUND",
                "sheet_title",
            )
        if a1_range is None:
            used = self._used_rect(case_reference, sheet_title)
            if used is None:
                r1 = c1 = r2 = c2 = 1
            else:
                r1, c1, r2, c2 = used
        else:
            if not isinstance(a1_range, str) or not a1_range.strip():
                return _error(400, "a1_range must be a non-blank string.", "INVALID_ARGUMENT", "a1_range")
            try:
                r1, c1, r2, c2 = _parse_rect(a1_range)
            except ValueError as exc:
                return _error(400, str(exc), "INVALID_ARGUMENT", "a1_range")
            if r2 > sheet.row_count or c2 > sheet.column_count:
                return _error(
                    400,
                    f"Range {a1_range} lies outside the grid of sheet {sheet_title}.",
                    "INVALID_ARGUMENT",
                    "a1_range",
                )
        cells = self._case_cells(case_reference)
        bindings = list(self._case_bindings(case_reference).values())
        rows: List[List[Union[str, int, float, None]]] = []
        cell_payload: List[dict] = []
        for r in range(r1, r2 + 1):
            row_values: List[Union[str, int, float, None]] = []
            for c in range(c1, c2 + 1):
                address = _a1(r, c)
                cell = cells.get(_cell_key(case_reference, sheet_title, address))
                if cell is None:
                    row_values.append(None)
                    continue
                citation = None
                for binding in bindings:
                    if binding.sheet_title != sheet_title:
                        continue
                    try:
                        brect = _parse_rect(binding.a1_range)
                    except ValueError:
                        continue
                    if _rect_contains(brect, r, c):
                        citation = {
                            "result_set_reference": binding.result_set_reference,
                            "version_number": binding.version_number,
                            "group_label": binding.group_label,
                            "option_label": binding.option_label,
                            "metric_code": binding.metric_code,
                            "base_count": binding.base_count,
                            "result_set_status": self._binding_status(binding),
                        }
                        break
                if value_render_option == "FORMULA" and cell.kind == "FORMULA":
                    rendered: Union[str, int, float, None] = "=" + (cell.formula or "")
                elif value_render_option == "UNFORMATTED_VALUE":
                    rendered = None
                    if cell.computed_value is not None:
                        try:
                            number = Decimal(cell.computed_value)
                            rendered = _num_out(number) if number != number.to_integral_value() else int(number)
                        except (InvalidOperation, ValueError):
                            rendered = cell.computed_value
                else:
                    rendered = cell.computed_value if cell.computed_value is not None else cell.raw_input
                row_values.append(rendered)
                cell_payload.append(
                    {
                        "a1_address": address,
                        "kind": cell.kind,
                        "raw_input": cell.raw_input,
                        "formula": cell.formula,
                        "computed_value": cell.computed_value,
                        "error_value": cell.error_value,
                        "number_format_type": cell.number_format_type,
                        "citation": citation,
                    }
                )
            while row_values and row_values[-1] is None:
                row_values.pop()
            rows.append(row_values)
        return {
            "range": f"{sheet_title}!{_a1(r1, c1)}" + (f":{_a1(r2, c2)}" if (r1, c1) != (r2, c2) else ""),
            "major_dimension": "ROWS",
            "value_render_option": value_render_option,
            "values": rows,
            "cells": cell_payload,
        }

    @tool
    def recalculate(self, case_reference: str = CASE_DEFAULT) -> dict:
        """Evaluate every formula in the open draft and report computed values plus each error cell.

        Args:
            case_reference: Study case whose open draft to recalculate, e.g. CVT-2026-07.

        Returns:
            The formula cell count with each formula's computed value and error value, plus the
            error cells; unsupported functions surface as #NAME? rather than a refusal.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _error(400, "case_reference must be a non-blank string.", "INVALID_ARGUMENT", "case_reference")
        workbook, refusal = self._require_draft(case_reference)
        if refusal is not None:
            return refusal
        self._evaluate_cells(case_reference, self._case_cells(case_reference))
        self._commit()
        cells = sorted(
            self._case_cells(case_reference).values(),
            key=lambda c: (c.sheet_title, c.row_index, c.column_index),
        )
        formula_cells = []
        error_cells = []
        for cell in cells:
            if cell.kind != "FORMULA":
                if cell.error_value:
                    error_cells.append(
                        {
                            "sheet_title": cell.sheet_title,
                            "a1_address": cell.a1_address,
                            "formula": cell.formula,
                            "error_value": cell.error_value,
                        }
                    )
                continue
            formula_cells.append(
                {
                    "sheet_title": cell.sheet_title,
                    "a1_address": cell.a1_address,
                    "formula": cell.formula,
                    "computed_value": cell.computed_value,
                    "error_value": cell.error_value,
                }
            )
            if cell.error_value:
                error_cells.append(
                    {
                        "sheet_title": cell.sheet_title,
                        "a1_address": cell.a1_address,
                        "formula": cell.formula,
                        "error_value": cell.error_value,
                    }
                )
        return {
            "workbook_reference": workbook.workbook_reference,
            "recalculated_at": self._now(),
            "formula_cell_count": len(formula_cells),
            "formula_cells": formula_cells,
            "error_cell_count": len(error_cells),
            "error_cells": error_cells,
        }

    @tool
    def bind_range(
        self,
        case_reference: str,
        sheet_title: str,
        a1_range: str,
        result_set_reference: str,
        version_number: int,
        group_label: str,
        metric_code: str,
        option_label: Optional[str] = None,
    ) -> dict:
        """Cite the evidence behind a written rectangle with a current result-set version, group label and base count.

        Args:
            case_reference: Study case whose open draft is bound, e.g. CVT-2026-07.
            sheet_title: Tab holding the cited rectangle: Zone Summary, Q3 Frequency or Q5 Ratings.
            a1_range: Cited rectangle such as D2:D4; the sheet prefix may be included.
            result_set_reference: Result-set family to cite, from list_result_sets.
            version_number: Version to cite; it must be CURRENT.
            group_label: Zone code Z1-Z3 for a ZONE set, question code Q1-Q8 for a QUESTION set.
            metric_code: USABLE_COUNT, RESPONSE_COUNT, BASE_COUNT, PERCENT or MEAN_RATING on the cited row.
            option_label: Q3 answer option label when the cited row is option-level; omit otherwise.

        Returns:
            The stored binding with the base count copied from the result row and any bindings it
            replaced, so each cell carries at most one citation. A rectangle wider than one cell is
            accepted only when every covered figure cell already matches the cited row's value; a
            PERCENT cell matches when it rounds to the cited percentage.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _error(400, "case_reference must be a non-blank string.", "INVALID_ARGUMENT", "case_reference")
        if metric_code not in METRIC_CODES:
            return _error(400, f"metric_code {metric_code!r} is not one of {METRIC_CODES}.", "INVALID_ARGUMENT", "metric_code")
        if not _is_int(version_number):
            return _error(400, "version_number must be an integer.", "INVALID_ARGUMENT", "version_number")
        workbook, refusal = self._require_draft(case_reference)
        if refusal is not None:
            return refusal
        sheet = self._sheet_by_title(case_reference, sheet_title)
        if sheet is None:
            return _error(404, f"Sheet {sheet_title!r} does not exist in the open draft.", "NOT_FOUND", "sheet_title")
        try:
            rect = _parse_rect(a1_range)
        except ValueError as exc:
            return _error(400, str(exc), "INVALID_ARGUMENT", "a1_range")
        if rect[2] > sheet.row_count or rect[3] > sheet.column_count:
            return _error(
                400,
                f"Range {a1_range} lies outside the grid of sheet {sheet_title}.",
                "INVALID_ARGUMENT",
                "a1_range",
            )
        result = self._result_set(result_set_reference, version_number)
        if result is None:
            return _error(
                404,
                f"Result set {result_set_reference} version {version_number} is not mirrored.",
                "NOT_FOUND",
                "result_set_reference",
            )
        if result.status != "CURRENT":
            return _error(
                409,
                f"Result set {result_set_reference} version {version_number} is {result.status} and cannot be cited by a new binding; cite the current version.",
                "FAILED_PRECONDITION",
                "version_number",
            )
        allowed_labels = ZONE_CODES if result.group_dimension == "ZONE" else QUESTION_CODES
        if group_label not in allowed_labels:
            return _error(
                400,
                f"group_label {group_label!r} is not one of {allowed_labels} for a {result.group_dimension} result set.",
                "INVALID_ARGUMENT",
                "group_label",
            )
        matched = None
        for row in result.rows:
            if row.group_label != group_label or row.metric_code != metric_code:
                continue
            if (row.option_label or "") != (option_label or ""):
                continue
            matched = row
            break
        if matched is None:
            available = sorted({f"{r.group_label}/{r.metric_code}" for r in result.rows if r.group_label == group_label})
            return _error(
                404,
                f"Result set {result_set_reference} version {version_number} has no {metric_code} row for group {group_label}"
                + (f" option {option_label!r}" if option_label else "")
                + f"; available rows for that group are {available}.",
                "NOT_FOUND",
                "metric_code",
            )
        if metric_code in ("PERCENT", "MEAN_RATING") and (matched.base_count is None or matched.base_count <= 0):
            return _error(
                409,
                f"The {metric_code} row for {group_label} carries no positive base count, so the figure cannot travel with its base.",
                "FAILED_PRECONDITION",
                "metric_code",
            )
        if rect != (rect[0], rect[1], rect[0], rect[1]):
            try:
                expected_value = Decimal(str(matched.value))
            except (InvalidOperation, ValueError):
                expected_value = None
            for r in range(rect[0], rect[2] + 1):
                for c in range(rect[1], rect[3] + 1):
                    cell = self._case_cells(case_reference).get(
                        _cell_key(case_reference, sheet_title, _a1(r, c))
                    )
                    if cell is None or cell.kind == "TEXT" or cell.computed_value is None:
                        continue
                    try:
                        actual_value = Decimal(cell.computed_value)
                    except (InvalidOperation, ValueError):
                        actual_value = None
                    if (
                        expected_value is None
                        or actual_value is None
                        or not _values_match(actual_value, expected_value, metric_code)
                    ):
                        return _error(
                            400,
                            f"Cell {sheet_title}!{cell.a1_address} holds {cell.computed_value}, which differs from the cited {metric_code} {matched.value} for {group_label}; a rectangle may only cite one result row when every covered cell matches it, so bind each figure cell to the row it came from.",
                            "INVALID_ARGUMENT",
                            "a1_range",
                        )
        new_binding = RangeBinding(
            binding_key=_binding_key(case_reference, sheet_title, a1_range),
            sheet_title=sheet_title,
            a1_range=a1_range,
            result_set_reference=result_set_reference,
            version_number=version_number,
            group_dimension=result.group_dimension,
            group_label=group_label,
            option_label=matched.option_label,
            metric_code=metric_code,
            base_count=matched.base_count,
            metadata_key="survey_citation",
            metadata_value=(
                f"{result_set_reference}@v{version_number}|{group_label}"
                + (f"|{matched.option_label}" if matched.option_label else "")
                + f"|{metric_code}|base={matched.base_count if matched.base_count is not None else 'none'}"
            ),
            bound_at=self._now(),
        )
        replaced = []
        for binding_key, binding in list(self._case_bindings(case_reference).items()):
            if binding.sheet_title != sheet_title:
                continue
            try:
                brect = _parse_rect(binding.a1_range)
            except ValueError:
                continue
            if _rect_overlap(brect, rect):
                replaced.append(
                    {
                        "a1_range": binding.a1_range,
                        "result_set_reference": binding.result_set_reference,
                        "version_number": binding.version_number,
                        "group_label": binding.group_label,
                        "metric_code": binding.metric_code,
                        "base_count": binding.base_count,
                    }
                )
                del self.config.bindings[binding_key]
        self.config.bindings[new_binding.binding_key] = new_binding
        self._commit()
        stored = self.config.bindings[new_binding.binding_key]
        payload = self._binding_public(stored)
        payload["replaced_bindings"] = sorted(replaced, key=lambda b: b["a1_range"])
        return payload

    @tool
    def create_named_range(
        self,
        case_reference: str,
        name: str,
        purpose_code: Literal["SLIDE4_HEADLINE", "SLIDE4_ZONE_TABLE"],
        sheet_title: str,
        a1_range: str,
    ) -> dict:
        """Define or re-point the named range SlideDesk binds slide 4's headline figure and zone table to.

        Args:
            case_reference: Study case whose open draft is edited, e.g. CVT-2026-07.
            name: Range name such as Slide4_Headline_Mean; unique and not shaped like an A1 address.
            purpose_code: SLIDE4_HEADLINE for the headline figure cell, SLIDE4_ZONE_TABLE for the table.
            sheet_title: Tab the range sits on: Zone Summary, Q3 Frequency or Q5 Ratings.
            a1_range: The rectangle to name, e.g. D2:D4 or A1:D4.

        Returns:
            The stored range with defined_in_version null while only the draft holds it, and the
            previous rectangle when an existing range of the same purpose was re-pointed.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _error(400, "case_reference must be a non-blank string.", "INVALID_ARGUMENT", "case_reference")
        if purpose_code not in ("SLIDE4_HEADLINE", "SLIDE4_ZONE_TABLE"):
            return _error(
                400,
                "purpose_code must be SLIDE4_HEADLINE or SLIDE4_ZONE_TABLE.",
                "INVALID_ARGUMENT",
                "purpose_code",
            )
        if not isinstance(name, str) or not _NAME_RE.match(name) or _A1_NAME_RE.match(name):
            return _error(
                400,
                f"Range name {name!r} must start with a letter or underscore, hold only letters, digits and underscores, and must not look like an A1 cell address; choose a name such as Slide4_Headline_Mean.",
                "INVALID_ARGUMENT",
                "name",
            )
        workbook, refusal = self._require_draft(case_reference)
        if refusal is not None:
            return refusal
        sheet = self._sheet_by_title(case_reference, sheet_title)
        if sheet is None:
            return _error(404, f"Sheet {sheet_title!r} does not exist in the open draft.", "NOT_FOUND", "sheet_title")
        try:
            rect = _parse_rect(a1_range)
        except ValueError as exc:
            return _error(400, str(exc), "INVALID_ARGUMENT", "a1_range")
        if rect[2] > sheet.row_count or rect[3] > sheet.column_count:
            return _error(
                400,
                f"Range {a1_range} lies outside the grid of sheet {sheet_title}.",
                "INVALID_ARGUMENT",
                "a1_range",
            )
        existing = self._case_named_ranges(case_reference)
        for named in existing.values():
            if named.name == name and named.purpose_code != purpose_code:
                return _error(
                    409,
                    f"Range name {name} is already used by purpose {named.purpose_code}; choose another name.",
                    "ALREADY_EXISTS",
                    "name",
                )
        key = _range_key(case_reference, purpose_code)
        previous = self.config.named_ranges.get(key)
        replaced_range = f"{previous.sheet_title}!{previous.a1_range}" if previous is not None else None
        named = NamedRange(
            range_key=key,
            name=name,
            purpose_code=purpose_code,
            sheet_title=sheet_title,
            a1_range=a1_range,
            defined_in_version=None,
        )
        self.config.named_ranges[key] = named
        self._commit()
        stored = self.config.named_ranges[key]
        return {
            "name": stored.name,
            "purpose_code": stored.purpose_code,
            "sheet_title": stored.sheet_title,
            "a1_range": f"{stored.sheet_title}!{stored.a1_range}",
            "defined_in_version": stored.defined_in_version,
            "replaced_range": replaced_range,
        }

    @tool
    def protect_range(
        self,
        case_reference: str,
        sheet_title: str,
        a1_range: str,
        warning_only: bool,
        description: str,
    ) -> dict:
        """Protect a rectangle of the draft; a non-warning protection is what makes a required table non-editable.

        Args:
            case_reference: Study case whose open draft is edited, e.g. CVT-2026-07.
            sheet_title: Tab holding the rectangle: Zone Summary, Q3 Frequency or Q5 Ratings.
            a1_range: Rectangle to protect, e.g. B2:B4.
            warning_only: true keeps the range client-editable with a warning; false locks it and
                fails TABLE_NOT_EDITABLE for any required table it overlaps.
            description: Why the rectangle is protected, shown in get_workbook.

        Returns:
            The stored protection with its allocated protected_range_id and the sheet's recomputed
            editable flag; release_protection is the only clearance.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _error(400, "case_reference must be a non-blank string.", "INVALID_ARGUMENT", "case_reference")
        if not isinstance(warning_only, bool):
            return _error(400, "warning_only must be true or false.", "INVALID_ARGUMENT", "warning_only")
        if not isinstance(description, str) or not description.strip():
            return _error(400, "description must be a non-blank string.", "INVALID_ARGUMENT", "description")
        workbook, refusal = self._require_draft(case_reference)
        if refusal is not None:
            return refusal
        sheet = self._sheet_by_title(case_reference, sheet_title)
        if sheet is None:
            return _error(404, f"Sheet {sheet_title!r} does not exist in the open draft.", "NOT_FOUND", "sheet_title")
        try:
            rect = _parse_rect(a1_range)
        except ValueError as exc:
            return _error(400, str(exc), "INVALID_ARGUMENT", "a1_range")
        if rect[2] > sheet.row_count or rect[3] > sheet.column_count:
            return _error(
                400,
                f"Range {a1_range} lies outside the grid of sheet {sheet_title}.",
                "INVALID_ARGUMENT",
                "a1_range",
            )
        replaced_id = None
        for protection_key, protection in list(self._case_protections(case_reference).items()):
            if protection.sheet_title != sheet_title:
                continue
            try:
                prect = _parse_rect(protection.a1_range)
            except ValueError:
                continue
            if _rect_overlap(prect, rect):
                replaced_id = protection.protected_range_id
                del self.config.protections[protection_key]
        next_seq = self.config.protection_seq + 1
        taken = set(self.config.protections.keys())
        while f"PR-{next_seq}" in taken:
            next_seq += 1
        self.config.protection_seq = next_seq
        protection = ProtectedRange(
            protected_range_id=f"PR-{next_seq}",
            case_reference=case_reference,
            sheet_title=sheet_title,
            a1_range=a1_range,
            warning_only=warning_only,
            description=description,
        )
        self.config.protections[protection.protected_range_id] = protection
        self._commit()
        return {
            "protected_range_id": protection.protected_range_id,
            "sheet_title": sheet_title,
            "a1_range": f"{sheet_title}!{a1_range}",
            "warning_only": warning_only,
            "description": description,
            "sheet_editable": self._sheet_editable(case_reference, sheet_title),
            "replaced_protected_range_id": replaced_id,
        }

    @tool
    def release_protection(self, case_reference: str, protected_range_id: str) -> dict:
        """Remove a protection so a required table becomes client-editable again.

        Args:
            case_reference: Study case whose open draft is edited, e.g. CVT-2026-07.
            protected_range_id: Identifier from get_workbook or protect_range, e.g. PR-2.

        Returns:
            The released protection and the sheet's recomputed editable flag; unknown ids are
            refused with NOT_FOUND.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _error(400, "case_reference must be a non-blank string.", "INVALID_ARGUMENT", "case_reference")
        workbook, refusal = self._require_draft(case_reference)
        if refusal is not None:
            return refusal
        protection = self.config.protections.get(protected_range_id)
        if protection is None or protection.case_reference != case_reference:
            return _error(
                404,
                f"Protected range {protected_range_id} does not exist in the open draft.",
                "NOT_FOUND",
                "protected_range_id",
            )
        sheet_title = protection.sheet_title
        a1_range = protection.a1_range
        del self.config.protections[protected_range_id]
        self._commit()
        return {
            "protected_range_id": protected_range_id,
            "sheet_title": sheet_title,
            "a1_range": f"{sheet_title}!{a1_range}",
            "released_at": self._now(),
            "sheet_editable": self._sheet_editable(case_reference, sheet_title),
        }

    @tool
    def check_handover(self, case_reference: str = CASE_DEFAULT, brief_version: Optional[int] = None) -> dict:
        """Dry-run the editable-handover spec against the open draft and report every coded finding.

        Args:
            case_reference: Study case whose open draft to check, e.g. CVT-2026-07.
            brief_version: Mirrored brief version to check against; omit for the brief the draft
                was started with.

        Returns:
            {passed, finding_count, findings} where each finding carries code, sheet_title,
            a1_range and detail; nothing is written.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _error(400, "case_reference must be a non-blank string.", "INVALID_ARGUMENT", "case_reference")
        workbook, refusal = self._require_draft(case_reference)
        if refusal is not None:
            return refusal
        if brief_version is None:
            brief = self._brief(case_reference, workbook.brief_version)
        else:
            if not _is_int(brief_version):
                return _error(400, "brief_version must be an integer.", "INVALID_ARGUMENT", "brief_version")
            brief = self._brief(case_reference, brief_version)
        if brief is None:
            return _error(
                404,
                f"Brief version {brief_version} is not mirrored for case {case_reference}.",
                "NOT_FOUND",
                "brief_version",
            )
        findings = self._handover_findings(case_reference, brief)
        return {
            "case_reference": case_reference,
            "brief_version": brief.brief_version,
            "checked_at": self._now(),
            "passed": not findings,
            "finding_count": len(findings),
            "findings": findings,
        }

    @tool
    def save_workbook_version(self, case_reference: str, change_reason: str) -> dict:
        """Freeze the recalculated, verified draft as the next numbered immutable workbook version.

        Args:
            case_reference: Study case whose open draft is saved, e.g. CVT-2026-07.
            change_reason: INITIAL_BUILD for version 1, otherwise RESULT_SET_SUPERSEDED,
                CELL_CORRECTION or CITATION_REBIND.

        Returns:
            The new version with sheet order, sheet_details, named ranges, citations, the cell diff
            against its predecessor, SHA-256 checksum and the handover statement; any handover
            finding refuses the save and mints no number.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _error(400, "case_reference must be a non-blank string.", "INVALID_ARGUMENT", "case_reference")
        if change_reason not in CHANGE_REASON_CODES:
            return _error(
                400,
                f"change_reason {change_reason!r} is not one of {CHANGE_REASON_CODES}.",
                "INVALID_ARGUMENT",
                "change_reason",
            )
        workbook, refusal = self._require_draft(case_reference)
        if refusal is not None:
            return refusal
        brief = self._brief(case_reference, workbook.brief_version)
        if brief is None:
            return _error(
                404,
                f"Brief version {workbook.brief_version} is not mirrored for case {case_reference}.",
                "NOT_FOUND",
                "brief_version",
            )
        next_number = (workbook.latest_saved_version_number or 0) + 1
        while self._version(case_reference, next_number) is not None:
            next_number += 1
        if next_number == 1 and change_reason != "INITIAL_BUILD":
            return _error(
                400,
                "change_reason must be INITIAL_BUILD for the first saved version.",
                "INVALID_ARGUMENT",
                "change_reason",
            )
        if next_number > 1 and change_reason == "INITIAL_BUILD":
            return _error(
                400,
                f"Version {next_number} is not the first version, so change_reason must state the revision: RESULT_SET_SUPERSEDED, CELL_CORRECTION or CITATION_REBIND.",
                "INVALID_ARGUMENT",
                "change_reason",
            )
        self._evaluate_cells(case_reference, self._case_cells(case_reference))
        findings = self._handover_findings(case_reference, brief)
        if findings:
            codes = []
            for finding in findings:
                if finding["code"] not in codes:
                    codes.append(finding["code"])
            return _error(
                409,
                f"Draft fails the editable-handover spec: {', '.join(codes)}. No version was minted; run check_handover for detail.",
                "FAILED_PRECONDITION",
                "case_reference",
            )
        sheets = sorted(self._case_sheets(case_reference).values(), key=lambda s: s.index)
        sheet_details = [
            SheetDetail(
                title=s.title,
                index=s.index,
                table_name=s.table_name,
                row_count=s.row_count,
                column_count=s.column_count,
                editable=self._sheet_editable(case_reference, s.title),
            )
            for s in sheets
        ]
        cells = sorted(
            self._case_cells(case_reference).values(),
            key=lambda c: (c.sheet_title, c.row_index, c.column_index),
        )
        frozen_cells = [
            VersionCell(
                sheet_title=c.sheet_title,
                a1_address=c.a1_address,
                kind=c.kind,
                raw_input=c.raw_input,
                formula=c.formula,
                computed_value=c.computed_value,
                error_value=c.error_value,
                number_format_type=c.number_format_type,
            )
            for c in cells
        ]
        formula_errors = [
            f"{c.sheet_title}!{c.a1_address}" for c in cells if c.error_value
        ]
        named_ranges = sorted(self._case_named_ranges(case_reference).values(), key=lambda n: n.purpose_code)
        frozen_named = [
            VersionNamedRange(
                name=n.name,
                purpose_code=n.purpose_code,
                sheet_title=n.sheet_title,
                a1_range=n.a1_range,
            )
            for n in named_ranges
        ]
        bindings = sorted(
            self._case_bindings(case_reference).values(), key=lambda b: (b.sheet_title, b.a1_range)
        )
        frozen_bindings = [
            VersionBinding(
                sheet_title=b.sheet_title,
                a1_range=b.a1_range,
                result_set_reference=b.result_set_reference,
                version_number=b.version_number,
                group_label=b.group_label,
                option_label=b.option_label,
                metric_code=b.metric_code,
                base_count=b.base_count,
            )
            for b in bindings
        ]
        citation_map: Dict[str, ResultSetSummary] = {}
        for binding in bindings:
            result = self._result_set(binding.result_set_reference, binding.version_number)
            if result is None:
                continue
            citation_map[_result_key(result.result_set_reference, result.version_number)] = ResultSetSummary(
                result_set_reference=result.result_set_reference,
                version_number=result.version_number,
                checksum_value=result.checksum_value,
                response_set_version=result.response_set_version,
                reference_table_version=result.reference_table_version,
            )
        citations = [citation_map[k] for k in sorted(citation_map)]
        based_on = workbook.draft_based_on_version
        saved_now = sorted(
            (v for v in self._case_versions(case_reference).values() if v.status == "SAVED"),
            key=lambda v: v.version_number,
        )
        highest_saved = saved_now[-1] if saved_now else None
        diff_base = based_on
        if diff_base is None and highest_saved is not None:
            diff_base = highest_saved.version_number
        diff: List[CellDiff] = []
        if diff_base is not None:
            predecessor = self._version(case_reference, diff_base)
            if predecessor is not None:
                old: Dict[tuple, str] = {}
                for frozen in predecessor.cells:
                    value = frozen.computed_value if frozen.computed_value is not None else frozen.raw_input
                    old[(frozen.sheet_title, frozen.a1_address)] = value
                new: Dict[tuple, str] = {}
                for frozen in frozen_cells:
                    value = frozen.computed_value if frozen.computed_value is not None else frozen.raw_input
                    new[(frozen.sheet_title, frozen.a1_address)] = value
                for key in sorted(set(old) | set(new)):
                    if old.get(key) != new.get(key):
                        diff.append(
                            CellDiff(
                                sheet_title=key[0],
                                a1_address=key[1],
                                before=old.get(key),
                                after=new.get(key),
                            )
                        )
        handover_statement = (
            ", ".join(
                f"{d.title} ({d.table_name})" for d in sheet_details[:-1]
            )
            + f" and {sheet_details[-1].title} ({sheet_details[-1].table_name})"
            + " are present in the requested order with editable tables."
        )
        canonical = {
            "case_reference": case_reference,
            "brief_version": brief.brief_version,
            "version_number": next_number,
            "sheet_names_in_order": [d.title for d in sheet_details],
            "sheet_details": [d.model_dump() for d in sheet_details],
            "cells": [c.model_dump() for c in frozen_cells],
            "named_ranges": [n.model_dump() for n in frozen_named],
            "range_bindings": [b.model_dump() for b in frozen_bindings],
            "result_set_citations": [c.model_dump() for c in citations],
            "declares_currency_amounts": False,
        }
        checksum = hashlib.sha256(
            json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        saved_at = self._now()
        version = WorkbookVersion(
            version_key=_version_key(case_reference, next_number),
            workbook_version_reference=f"WB-{case_reference}-v{next_number}",
            version_number=next_number,
            case_reference=case_reference,
            status="SAVED",
            based_on_version=based_on,
            brief_version=brief.brief_version,
            change_reason=change_reason,
            sheet_names_in_order=[d.title for d in sheet_details],
            sheet_details=sheet_details,
            cells=frozen_cells,
            formula_error_cells=formula_errors,
            named_ranges=frozen_named,
            range_bindings=frozen_bindings,
            result_set_citations=citations,
            changed_cells_vs_predecessor=diff,
            declares_currency_amounts=False,
            file_checksum=checksum,
            checksum_algorithm="SHA-256",
            export_mime_type=EXPORT_MIME,
            handover_statement=handover_statement,
            superseded_by_version_number=None,
            saved_at=saved_at,
            saved_at_local=_local_iso(saved_at),
        )
        superseded_numbers = set()
        if based_on is not None:
            superseded_numbers.add(based_on)
        if highest_saved is not None:
            superseded_numbers.add(highest_saved.version_number)
        for superseded_number in sorted(superseded_numbers):
            predecessor = self._version(case_reference, superseded_number)
            if predecessor is not None and predecessor.status == "SAVED":
                predecessor.status = "SUPERSEDED"
                predecessor.superseded_by_version_number = next_number
        self.config.versions[version.version_key] = version
        workbook.latest_saved_version_number = next_number
        workbook.draft_open = False
        workbook.draft_based_on_version = None
        workbook.draft_opened_at = None
        for key in list(self._case_cells(case_reference)):
            del self.config.cells[key]
        for key in list(self._case_bindings(case_reference)):
            del self.config.bindings[key]
        for key in list(self._case_named_ranges(case_reference)):
            del self.config.named_ranges[key]
        for key in list(self._case_protections(case_reference)):
            del self.config.protections[key]
        for key in list(self._case_sheets(case_reference)):
            del self.config.sheets[key]
        self._commit()
        return self._version_public(self.config.versions[version.version_key])

    @tool
    def get_workbook_version(self, case_reference: str, version_number: int) -> dict:
        """Read one saved workbook version in full, including superseded versions that stay readable.

        Args:
            case_reference: Study case the version belongs to, e.g. CVT-2026-07.
            version_number: Saved version number to read, e.g. 1.

        Returns:
            The frozen snapshot with sheet order, cells and formulas, computed values, named ranges,
            bindings, cited result sets, checksum, handover statement and supersession state.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _error(400, "case_reference must be a non-blank string.", "INVALID_ARGUMENT", "case_reference")
        if not _is_int(version_number):
            return _error(400, "version_number must be an integer.", "INVALID_ARGUMENT", "version_number")
        version = self._version(case_reference, version_number)
        if version is None:
            return _error(
                404,
                f"Workbook version {version_number} does not exist for case {case_reference}.",
                "NOT_FOUND",
                "version_number",
            )
        return self._version_public(version)

    @tool
    def list_workbook_versions(self, case_reference: str = CASE_DEFAULT) -> dict:
        """List saved workbook versions so a deliverable can name the exact version it cites.

        Args:
            case_reference: Study case whose versions to list, e.g. CVT-2026-07.

        Returns:
            {versions, count} newest first, each entry with version number, reference, status,
            based_on_version, change reason, sheet order, checksum and handover statement.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _error(400, "case_reference must be a non-blank string.", "INVALID_ARGUMENT", "case_reference")
        versions = sorted(
            self._case_versions(case_reference).values(), key=lambda v: -v.version_number
        )
        return {
            "versions": [
                {
                    "workbook_version_reference": v.workbook_version_reference,
                    "version_number": v.version_number,
                    "status": v.status,
                    "based_on_version": v.based_on_version,
                    "brief_version": v.brief_version,
                    "change_reason": v.change_reason,
                    "sheet_names_in_order": list(v.sheet_names_in_order),
                    "file_checksum": v.file_checksum,
                    "handover_statement": v.handover_statement,
                    "superseded_by_version_number": v.superseded_by_version_number,
                    "saved_at": v.saved_at,
                }
                for v in versions
            ],
            "count": len(versions),
        }


DATABASE_SCHEMA = [
    RequiredSheet,
    DeckRequirement,
    BriefSpecMirror,
    ResultRow,
    ResultSetCitation,
    Workbook,
    Sheet,
    WrittenCell,
    RangeBinding,
    NamedRange,
    ProtectedRange,
    SheetDetail,
    VersionCell,
    VersionBinding,
    VersionNamedRange,
    ResultSetSummary,
    CellDiff,
    WorkbookVersion,
    MainModel,
]

TOOL_CLASS = SheetDesk
