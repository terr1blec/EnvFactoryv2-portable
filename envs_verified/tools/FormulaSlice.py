"""FormulaSlice: Harborline Mutual coverage-review workbench for workbook Q2R26.

The coverage reviewer keeps versioned saved filters, imports FormulaCalc triage
copies and FormulaBook revision-bound cell fingerprint pages, runs filter
queries, and records immutable revision-bound coverage receipts that are read
back with an independent recomputation.  No workbook data is re-seeded here and
no cell, formula or value is ever edited.
"""

from __future__ import annotations

import hashlib
import re
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

WORKBOOK_ID = "Q2R26"
ACTOR_ID = "j.okafor"
OPENING_DIGEST = (
    "sha256:5b7a1c9e4d2f8076a3c6e1b9f0d4a7c2e8b5f3a1c6d9e2b7f4a8c0d1e5b9f2a7"
)
TARGET_RANGE = "Summary!F15:F20"
SEED_IMPORT_TIME = "2026-07-20T13:05:00+00:00"
SEED_FILTER_TIME = "2026-07-20T13:20:00+00:00"
OPENING_TIME = "2026-07-20T14:00:00+00:00"
MAX_TARGET_CELLS = 200
MAX_PAGE_LIMIT = 200
DEFAULT_PAGE_LIMIT = 50

ErrorCode = Literal["#REF!", "CYCLE", "STALE_CACHE", "OK"]
CachedType = Literal["NUMBER", "TEXT", "ERROR"]
CoverageState = Literal["COMPLETE", "SHORT", "EMPTY"]
TargetMode = Literal["TRIAGE_EXCEPTIONS", "RANGE"]

PayloadScalar = Union[str, int, float, bool, None]
PayloadDict = Dict[str, Union[PayloadScalar, List[Dict[str, PayloadScalar]]]]

_SHEETS = ("Inputs", "Rates", "Reserve", "Summary")
_ERROR_CODES = ("#REF!", "CYCLE", "STALE_CACHE", "OK")
_CACHED_TYPES = ("NUMBER", "TEXT", "ERROR")

_CELL_RE = re.compile(r"^([A-Z]{1,3})([1-9][0-9]{0,6})$")
_RANGE_RE = re.compile(
    r"^([A-Z][A-Za-z0-9_]*)!([A-Z]{1,3}[1-9][0-9]{0,6}):([A-Z]{1,3}[1-9][0-9]{0,6})$"
)
_DIGEST_RE = re.compile(r"^(?:sha256:)?[0-9a-fA-F]{64}$")


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------


def _col_index(letters: str) -> int:
    value = 0
    for char in letters:
        value = value * 26 + (ord(char) - 64)
    return value


def _col_letters(index: int) -> str:
    out = ""
    value = index
    while value > 0:
        value, remainder = divmod(value - 1, 26)
        out = chr(65 + remainder) + out
    return out


def _parse_cell(text: object) -> Optional[Tuple[int, int]]:
    if not isinstance(text, str):
        return None
    match = _CELL_RE.match(text)
    if match is None:
        return None
    return int(match.group(2)), _col_index(match.group(1))


def _cell_name(row: int, col: int) -> str:
    return f"{_col_letters(col)}{row}"


def _parse_range(text: object) -> Optional[Tuple[str, Tuple[int, int], Tuple[int, int]]]:
    if not isinstance(text, str):
        return None
    match = _RANGE_RE.match(text)
    if match is None:
        return None
    start = _parse_cell(match.group(2))
    end = _parse_cell(match.group(3))
    if start is None or end is None:
        return None
    if start[0] > end[0] or start[1] > end[1]:
        return None
    return match.group(1), start, end


def _rect_area(start: Tuple[int, int], end: Tuple[int, int]) -> int:
    return (end[0] - start[0] + 1) * (end[1] - start[1] + 1)


def _rect_cells(
    sheet: str, start: Tuple[int, int], end: Tuple[int, int]
) -> List["CellRef"]:
    cells: List["CellRef"] = []
    for row in range(start[0], end[0] + 1):
        for col in range(start[1], end[1] + 1):
            cells.append(CellRef(sheet=sheet, cell=_cell_name(row, col)))
    return cells


def _in_rect(
    point: Tuple[int, int], start: Tuple[int, int], end: Tuple[int, int]
) -> bool:
    return start[0] <= point[0] <= end[0] and start[1] <= point[1] <= end[1]


def _refusal(code: str, message: str, field: str) -> dict:
    return {"success": False, "error": {"code": code, "message": message, "field": field}}


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _valid_digest(value: object) -> bool:
    return isinstance(value, str) and _DIGEST_RE.match(value) is not None


def _valid_value_digest(value: object) -> bool:
    return isinstance(value, str) and len(value) > 0


def _evidence_key(workbook_id: str, revision: str) -> str:
    return f"{workbook_id}:{revision}"


def _digest_for(revision: str, sheet: str, cell: str, marker: str) -> str:
    body = hashlib.sha256(
        f"{WORKBOOK_ID}|{revision}|{sheet}|{cell}|{marker}".encode("utf-8")
    ).hexdigest()
    return f"vd-{body[:16]}"


def _cell_sort_key(ref: "CellRef") -> Tuple[str, int, int]:
    parsed = _parse_cell(ref.cell) or (0, 0)
    return (ref.sheet, parsed[0], parsed[1])


def _row_sort_key(row: "FingerprintRow") -> Tuple[int, int]:
    parsed = _parse_cell(row.cell) or (0, 0)
    return (parsed[0], parsed[1])


def _row_view(row: "FingerprintRow") -> dict:
    return {
        "sheet": row.sheet,
        "cell": row.cell,
        "formula_present": row.formula_present,
        "cached_type": row.cached_type,
        "error_code": row.error_code,
        "value_digest": row.value_digest,
    }


def _filter_view(flt: "SavedFilter") -> dict:
    return {
        "filter_id": flt.filter_id,
        "name": flt.name,
        "version": flt.version,
        "sheet": flt.sheet,
        "span_start": flt.span_start,
        "span_end": flt.span_end,
        "range": f"{flt.sheet}!{flt.span_start}:{flt.span_end}",
        "selected_error_codes": list(flt.selected_error_codes),
        "updated_at": flt.updated_at,
        "updated_by": flt.updated_by,
        "supersedes_version": flt.supersedes_version,
    }


def _review_view(review: "CoverageReview") -> dict:
    return {
        "receipt_id": review.receipt_id,
        "workbook_id": review.workbook_id,
        "revision": review.revision,
        "revision_digest": review.revision_digest,
        "filter_ids": list(review.filter_ids),
        "target_mode": review.target_mode,
        "target_range": review.target_range,
        "triage_receipt_id": review.triage_receipt_id,
        "target_cells": [{"sheet": c.sheet, "cell": c.cell} for c in review.target_cells],
        "target_count": review.target_count,
        "covered_count": review.covered_count,
        "exception_count": review.exception_count,
        "missing_cells": [
            {"sheet": c.sheet, "cell": c.cell} for c in review.missing_cells
        ],
        "coverage_state": review.coverage_state,
        "evidence_page_ids": list(review.evidence_page_ids),
        "truncated": review.truncated,
        "next_offset": review.next_offset,
        "created_at": review.created_at,
        "actor_id": review.actor_id,
    }


def _triage_view(triage: "TriageImport") -> dict:
    return {
        "triage_receipt_id": triage.triage_receipt_id,
        "workbook_id": triage.workbook_id,
        "revision": triage.revision,
        "revision_digest": triage.revision_digest,
        "request_id": triage.request_id,
        "target_range": triage.target_range,
        "exception_cells": [
            {
                "sheet": cell.sheet,
                "cell": cell.cell,
                "error_code": cell.error_code,
                "materiality": cell.materiality,
            }
            for cell in triage.exception_cells
        ],
        "exception_count": triage.exception_count,
        "repair_instructions": [
            {
                "sheet": rep.sheet,
                "cell": rep.cell,
                "new_formula": rep.new_formula,
                "reason_code": rep.reason_code,
            }
            for rep in triage.repair_instructions
        ],
        "truncated": triage.truncated,
        "next_offset": triage.next_offset,
        "imported_at": triage.imported_at,
    }


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------


class CellRef(BaseModel):
    sheet: str = Field(description="Sheet name: Inputs, Rates, Reserve or Summary.")
    cell: str = Field(description="Bare A1 address such as D812 or F17.")


class SavedFilter(BaseModel):
    filter_id: str = Field(description="Stable filter identity, never reused.")
    name: str = Field(description="Human label, e.g. CycleWatch.")
    sheet: str = Field(description="Single sheet the span lives on.")
    version: int = Field(ge=1, description="Current definition version.")
    span_start: str = Field(description="Bare A1 top-left cell of the inclusive span.")
    span_end: str = Field(description="Bare A1 bottom-right cell of the inclusive span.")
    selected_error_codes: List[ErrorCode] = Field(
        default_factory=list,
        description="Error codes a match must carry; empty list matches any code.",
    )
    updated_at: str = Field(description="Date-time of the current version.")
    updated_by: str = Field(description="Actor who wrote the current version.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Version replaced by the current one, null for v1."
    )


class FilterVersion(BaseModel):
    version_id: str = Field(description="filter_id@version citation key.")
    filter_id: str = Field(description="Owning saved filter identity.")
    version: int = Field(ge=1, description="Generation number.")
    sheet: str = Field(description="Sheet of the frozen span.")
    span_start: str = Field(description="Bare A1 top-left cell of the frozen span.")
    span_end: str = Field(description="Bare A1 bottom-right cell of the frozen span.")
    selected_error_codes: List[ErrorCode] = Field(
        default_factory=list, description="Frozen error-code filter."
    )
    created_at: str = Field(description="Date-time the version was written.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Previous version number, null for v1."
    )


class TriageExceptionCell(BaseModel):
    sheet: str = Field(description="Sheet of the declared exception cell.")
    cell: str = Field(description="Bare A1 address of the declared exception cell.")
    error_code: ErrorCode = Field(description="Declared error classification.")
    materiality: int = Field(ge=0, description="Materiality carried through in USD.")


class RepairInstruction(BaseModel):
    sheet: str = Field(description="Sheet of the repair target cell.")
    cell: str = Field(description="Bare A1 address of the repair target cell.")
    new_formula: str = Field(description="Formula declared by the triage; stored read-only.")
    reason_code: str = Field(description="Triage reason code, stored read-only.")


class TriageImport(BaseModel):
    triage_receipt_id: str = Field(description="Imported FormulaCalc receipt identity.")
    workbook_id: str = Field(description="Workbook the triage applies to.")
    revision: str = Field(description="Revision the triage was published against.")
    revision_digest: str = Field(description="Opaque digest bound by this import.")
    request_id: str = Field(description="Calculation request the triage answers.")
    target_range: str = Field(description="Triage target span, Summary!F15:F20.")
    exception_cells: List[TriageExceptionCell] = Field(
        description="Declared exception cells in supplied order."
    )
    exception_count: int = Field(ge=0, description="Length of exception_cells.")
    repair_instructions: List[RepairInstruction] = Field(
        default_factory=list, description="Declared repairs, stored read-only."
    )
    truncated: bool = Field(description="Producer truncation flag, stored as supplied.")
    next_offset: Optional[int] = Field(
        default=None, description="Producer next offset, null when complete."
    )
    imported_at: str = Field(description="Date-time the copy was accepted.")


class FingerprintRow(BaseModel):
    row_id: str = Field(description="page_id|Sheet!Cell identity of the fingerprint row.")
    page_id: str = Field(description="Owning fingerprint page.")
    sheet: str = Field(description="Sheet of the cell.")
    cell: str = Field(description="Bare A1 address of the cell.")
    formula_present: bool = Field(description="Whether the cell holds a formula.")
    cached_type: CachedType = Field(description="NUMBER, TEXT or ERROR.")
    error_code: ErrorCode = Field(description="Producer classification of the cell.")
    value_digest: str = Field(description="Producer-owned opaque digest of the cached value.")


class FingerprintPage(BaseModel):
    page_id: str = Field(description="FormulaSlice-local page identity.")
    workbook_id: str = Field(description="Workbook the page was read from.")
    revision: str = Field(description="Revision the page was read at.")
    revision_digest: str = Field(description="Opaque digest bound on import.")
    range: str = Field(description="Sheet-qualified inclusive A1 range the page covers.")
    page_offset: int = Field(ge=0, description="Offset the producer used inside range.")
    page_limit: int = Field(ge=1, le=MAX_PAGE_LIMIT, description="Producer page size.")
    row_count: int = Field(ge=0, description="Number of fingerprint rows in this page.")
    truncated: bool = Field(description="Whether the producer had more rows.")
    next_offset: Optional[int] = Field(
        default=None, description="Producer offset of the next page, or null."
    )
    imported_at: str = Field(description="Date-time the page was accepted.")
    observed_at: Optional[str] = Field(
        default=None, description="Producer observation time when supplied."
    )
    superseded_by: Optional[str] = Field(
        default=None, description="Replacement page id, null while the page is live."
    )


class RevisionEvidence(BaseModel):
    evidence_id: str = Field(description="workbook_id:revision index key.")
    workbook_id: str = Field(description="Workbook identity.")
    revision: str = Field(description="Revision learned from accepted imports.")
    revision_digest: str = Field(description="The single digest bound to that revision.")
    page_ids: List[str] = Field(
        default_factory=list, description="Imported fingerprint pages in arrival order."
    )
    triage_receipt_ids: List[str] = Field(
        default_factory=list, description="Imported triage copies in arrival order."
    )
    bound_at: str = Field(description="Date-time the digest was first bound.")


class CoverageReview(BaseModel):
    receipt_id: str = Field(description="Coverage receipt identity, e.g. FS-CV-1043.")
    workbook_id: str = Field(description="Workbook the coverage was computed at.")
    revision: str = Field(description="Revision the coverage was computed at.")
    revision_digest: str = Field(description="Digest the run was bound to.")
    filter_ids: List[str] = Field(description="filter_id@version citations frozen in.")
    target_mode: TargetMode = Field(description="TRIAGE_EXCEPTIONS or RANGE.")
    target_range: Optional[str] = Field(
        default=None, description="Range used for RANGE mode, null for triage mode."
    )
    triage_receipt_id: Optional[str] = Field(
        default=None, description="Triage copy used for TRIAGE_EXCEPTIONS mode."
    )
    target_cells: List[CellRef] = Field(description="Ordered target cell set.")
    target_count: int = Field(ge=0, description="Number of target cells.")
    covered_count: int = Field(ge=0, description="Target cells selected by the filters.")
    exception_count: int = Field(
        ge=0, description="Covered target cells whose evidence error_code is not OK."
    )
    missing_cells: List[CellRef] = Field(description="Target cells no filter selected.")
    coverage_state: CoverageState = Field(description="COMPLETE, SHORT or EMPTY.")
    evidence_page_ids: List[str] = Field(description="Live pages whose rows were used.")
    truncated: bool = Field(default=False, description="Always false; carried for contract.")
    next_offset: Optional[int] = Field(
        default=None, description="Always null; carried for contract."
    )
    created_at: str = Field(description="Date-time of issue.")
    actor_id: str = Field(description="Signed-in coverage reviewer.")


class FormulaSliceState(BaseModel):
    current_time: str = Field(
        default=OPENING_TIME, description="Opening clock 2026-07-20T14:00:00+00:00."
    )
    page_seq: int = Field(default=0, ge=0, description="Last issued fingerprint page number.")
    filters: Dict[str, SavedFilter] = Field(
        default_factory=lambda: _default_filters(), description="Saved filter catalog."
    )
    filter_versions: Dict[str, FilterVersion] = Field(
        default_factory=lambda: _default_filter_versions(),
        description="Immutable filter definition generations.",
    )
    triage_imports: Dict[str, TriageImport] = Field(
        default_factory=dict, description="Imported FormulaCalc triage copies."
    )
    fingerprint_pages: Dict[str, FingerprintPage] = Field(
        default_factory=lambda: _default_pages(), description="Imported fingerprint pages."
    )
    fingerprint_rows: Dict[str, FingerprintRow] = Field(
        default_factory=lambda: _default_rows(), description="Fingerprint rows by row_id."
    )
    revision_evidence: Dict[str, RevisionEvidence] = Field(
        default_factory=lambda: _default_evidence(),
        description="workbook_id:revision to bound digest index.",
    )
    coverage_reviews: Dict[str, CoverageReview] = Field(
        default_factory=dict, description="Issued coverage receipts by receipt_id."
    )


# ---------------------------------------------------------------------------
# opening fixtures
# ---------------------------------------------------------------------------


def _default_filters() -> Dict[str, "SavedFilter"]:
    seeds = (
        ("FLT-CYCLE-01", "CycleWatch", "Reserve", "D812", "D812", []),
        ("FLT-REF-01", "RefWatch", "Summary", "F15", "F20", ["#REF!"]),
        ("FLT-STALE-01", "StaleWatch", "Summary", "F15", "F20", ["STALE_CACHE"]),
        ("FLT-TARG-01", "TargetScan", "Summary", "F15", "F20", []),
    )
    filters: Dict[str, SavedFilter] = {}
    for filter_id, name, sheet, start, end, codes in seeds:
        filters[filter_id] = SavedFilter(
            filter_id=filter_id,
            name=name,
            sheet=sheet,
            version=1,
            span_start=start,
            span_end=end,
            selected_error_codes=list(codes),
            updated_at=SEED_FILTER_TIME,
            updated_by=ACTOR_ID,
            supersedes_version=None,
        )
    return filters


def _default_filter_versions() -> Dict[str, "FilterVersion"]:
    versions: Dict[str, FilterVersion] = {}
    for filter_id, flt in _default_filters().items():
        version_id = f"{filter_id}@{flt.version}"
        versions[version_id] = FilterVersion(
            version_id=version_id,
            filter_id=filter_id,
            version=flt.version,
            sheet=flt.sheet,
            span_start=flt.span_start,
            span_end=flt.span_end,
            selected_error_codes=list(flt.selected_error_codes),
            created_at=SEED_FILTER_TIME,
            supersedes_version=None,
        )
    return versions


def _default_pages() -> Dict[str, "FingerprintPage"]:
    return {
        "FP-R1042-01": FingerprintPage(
            page_id="FP-R1042-01",
            workbook_id=WORKBOOK_ID,
            revision="R1042",
            revision_digest=OPENING_DIGEST,
            range="Reserve!D806:E818",
            page_offset=0,
            page_limit=MAX_PAGE_LIMIT,
            row_count=26,
            truncated=False,
            next_offset=None,
            imported_at=SEED_IMPORT_TIME,
        ),
        "FP-R1042-02": FingerprintPage(
            page_id="FP-R1042-02",
            workbook_id=WORKBOOK_ID,
            revision="R1042",
            revision_digest=OPENING_DIGEST,
            range="Summary!F15:F20",
            page_offset=0,
            page_limit=MAX_PAGE_LIMIT,
            row_count=6,
            truncated=False,
            next_offset=None,
            imported_at=SEED_IMPORT_TIME,
        ),
    }


def _default_rows() -> Dict[str, "FingerprintRow"]:
    rows: Dict[str, FingerprintRow] = {}
    reserve_page = "FP-R1042-01"
    for row_number in range(806, 819):
        for column in ("D", "E"):
            cell = f"{column}{row_number}"
            row_id = f"{reserve_page}|Reserve!{cell}"
            if row_number == 812:
                rows[row_id] = FingerprintRow(
                    row_id=row_id,
                    page_id=reserve_page,
                    sheet="Reserve",
                    cell=cell,
                    formula_present=True,
                    cached_type="ERROR",
                    error_code="CYCLE",
                    value_digest=_digest_for("R1042", "Reserve", cell, "cycle"),
                )
            else:
                rows[row_id] = FingerprintRow(
                    row_id=row_id,
                    page_id=reserve_page,
                    sheet="Reserve",
                    cell=cell,
                    formula_present=True,
                    cached_type="NUMBER",
                    error_code="OK",
                    value_digest=_digest_for("R1042", "Reserve", cell, "number"),
                )
    summary_page = "FP-R1042-02"
    summary_cells = (
        ("F15", True, "NUMBER", "OK", "number"),
        ("F16", True, "NUMBER", "OK", "number"),
        ("F17", True, "ERROR", "#REF!", "ref"),
        ("F18", True, "NUMBER", "STALE_CACHE", "stale"),
        ("F19", False, "NUMBER", "OK", "number"),
        ("F20", False, "NUMBER", "OK", "number"),
    )
    for cell, has_formula, cached, code, marker in summary_cells:
        row_id = f"{summary_page}|Summary!{cell}"
        rows[row_id] = FingerprintRow(
            row_id=row_id,
            page_id=summary_page,
            sheet="Summary",
            cell=cell,
            formula_present=has_formula,
            cached_type=cached,
            error_code=code,
            value_digest=_digest_for("R1042", "Summary", cell, marker),
        )
    return rows


def _default_evidence() -> Dict[str, "RevisionEvidence"]:
    key = _evidence_key(WORKBOOK_ID, "R1042")
    evidence = RevisionEvidence(
        evidence_id=key,
        workbook_id=WORKBOOK_ID,
        revision="R1042",
        revision_digest=OPENING_DIGEST,
        page_ids=["FP-R1042-01", "FP-R1042-02"],
        triage_receipt_ids=[],
        bound_at=SEED_IMPORT_TIME,
    )
    return {key: evidence}


# ---------------------------------------------------------------------------
# authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/filters", "/filter_versions", "/revision_evidence"],
    "advance": ["/triage_imports", "/revision_evidence"],
    "protected": [
        "/current_time",
        "/coverage_reviews",
        "/fingerprint_pages",
        "/fingerprint_rows",
    ],
    "collections": {
        "/filters": {"key": "filter_id"},
        "/filter_versions": {"key": "version_id"},
        "/fingerprint_pages": {
            "key": "page_id",
            "counter": "/page_seq",
            "counter_prefix": "FP-P",
            "counter_offset": 0,
        },
        "/fingerprint_rows": {"key": "row_id"},
        "/triage_imports": {"key": "triage_receipt_id"},
        "/coverage_reviews": {"key": "receipt_id"},
    },
}


def _check_row_pairing(row: dict, label: str) -> None:
    cached = row.get("cached_type")
    code = row.get("error_code")
    if code not in _ERROR_CODES:
        raise ValueError(
            f"{label}: error_code {code!r} is not one of {list(_ERROR_CODES)}"
        )
    if cached not in _CACHED_TYPES:
        raise ValueError(
            f"{label}: cached_type {cached!r} is not one of {list(_CACHED_TYPES)}"
        )
    if code == "OK" and cached not in ("NUMBER", "TEXT"):
        raise ValueError(
            f"{label}: error_code OK requires cached_type NUMBER or TEXT, got {cached}"
        )
    if code in ("#REF!", "CYCLE") and cached != "ERROR":
        raise ValueError(
            f"{label}: error_code {code} requires cached_type ERROR, got {cached}"
        )
    if code == "STALE_CACHE" and cached not in ("NUMBER", "TEXT"):
        raise ValueError(
            f"{label}: error_code STALE_CACHE requires a cached NUMBER or TEXT value, "
            f"got {cached}"
        )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants of an authored FormulaSlice state."""
    filters = after.get("filters") or {}
    versions = after.get("filter_versions") or {}
    pages = after.get("fingerprint_pages") or {}
    rows = after.get("fingerprint_rows") or {}
    evidence = after.get("revision_evidence") or {}
    triages = after.get("triage_imports") or {}
    reviews = after.get("coverage_reviews") or {}

    for page_id, page in pages.items():
        if page.get("page_id") != page_id:
            raise ValueError(
                f"fingerprint page {page_id}: page_id field {page.get('page_id')!r} "
                f"must equal its collection key"
            )
        parsed = _parse_range(page.get("range"))
        if parsed is None:
            raise ValueError(
                f"fingerprint page {page_id}: range {page.get('range')!r} is not a "
                f"single-sheet inclusive A1 range such as Reserve!D806:E818"
            )
        if parsed[0] not in _SHEETS:
            raise ValueError(
                f"fingerprint page {page_id}: sheet {parsed[0]!r} is not one of "
                f"{list(_SHEETS)}"
            )

    counted: Dict[str, int] = {}
    seen: Dict[str, set] = {}
    for row_id, row in rows.items():
        page = pages.get(row.get("page_id"))
        if page is None:
            raise ValueError(
                f"fingerprint row {row_id}: page_id {row.get('page_id')!r} does not "
                f"exist; import the page first"
            )
        label = f"fingerprint row {row_id}"
        _check_row_pairing(row, label)
        parsed = _parse_range(page.get("range"))
        point = _parse_cell(row.get("cell"))
        if parsed is None or point is None:
            raise ValueError(f"{label}: cell {row.get('cell')!r} is not a bare A1 address")
        sheet, start, end = parsed
        if row.get("sheet") != sheet:
            raise ValueError(
                f"{label}: sheet {row.get('sheet')!r} must equal the page sheet {sheet!r}"
            )
        if not _in_rect(point, start, end):
            raise ValueError(
                f"{label}: cell {row.get('cell')!r} is outside page range "
                f"{page.get('range')!r} ({_cell_name(*start)}:{_cell_name(*end)})"
            )
        key = f"{row.get('page_id')}|{sheet}!{row.get('cell')}"
        if point in seen.setdefault(page["page_id"], set()):
            raise ValueError(
                f"{label}: duplicate cell {sheet}!{row.get('cell')} inside page "
                f"{page['page_id']}"
            )
        seen[page["page_id"]].add(point)
        if row_id != key:
            raise ValueError(f"{label}: row_id must be {key!r}")
        counted[row["page_id"]] = counted.get(row["page_id"], 0) + 1

    for page_id, page in pages.items():
        if counted.get(page_id, 0) != page.get("row_count"):
            raise ValueError(
                f"fingerprint page {page_id}: row_count {page.get('row_count')} does not "
                f"match the {counted.get(page_id, 0)} stored rows"
            )

    def _check_binding(workbook_id, revision, digest, label):
        entry = evidence.get(_evidence_key(workbook_id, revision))
        if entry is None:
            raise ValueError(
                f"{label}: revision {revision} of workbook {workbook_id} has no "
                f"revision_evidence entry binding its digest"
            )
        if entry.get("revision_digest") != digest:
            raise ValueError(
                f"{label}: revision {revision} is bound to "
                f"{entry.get('revision_digest')!r}, not {digest!r}"
            )

    for page_id, page in pages.items():
        _check_binding(
            page.get("workbook_id"), page.get("revision"), page.get("revision_digest"),
            f"fingerprint page {page_id}",
        )
    for receipt_id, triage in triages.items():
        _check_binding(
            triage.get("workbook_id"),
            triage.get("revision"),
            triage.get("revision_digest"),
            f"triage import {receipt_id}",
        )

    for filter_id, flt in filters.items():
        current = flt.get("version") or 0
        for number in range(1, current + 1):
            citation = f"{filter_id}@{number}"
            if citation not in versions:
                raise ValueError(
                    f"saved filter {filter_id}: version {number} is missing from "
                    f"filter_versions; every version 1..{current} must be retained"
                )
        latest = versions[f"{filter_id}@{current}"]
        for field in ("sheet", "span_start", "span_end", "selected_error_codes"):
            if latest.get(field) != flt.get(field):
                raise ValueError(
                    f"saved filter {filter_id}: {field} {flt.get(field)!r} does not match "
                    f"its current version {current} ({latest.get(field)!r})"
                )
        for number in range(2, current + 1):
            if versions[f"{filter_id}@{number}"].get("supersedes_version") != number - 1:
                raise ValueError(
                    f"saved filter {filter_id}: version {number} must supersede "
                    f"version {number - 1}"
                )

    for receipt_id, review in reviews.items():
        _check_binding(
            review.get("workbook_id"),
            review.get("revision"),
            review.get("revision_digest"),
            f"coverage receipt {receipt_id}",
        )
        for citation in review.get("filter_ids") or []:
            if citation not in versions:
                raise ValueError(
                    f"coverage receipt {receipt_id}: cited filter version {citation!r} "
                    f"does not exist; cite an existing filter_id@version"
                )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class FormulaSlice:
    """Harborline Mutual coverage-review workbench for workbook Q2R26."""

    def __init__(self, config: dict):
        self.config = FormulaSliceState(**(config or {}))

    # -- helpers ----------------------------------------------------------
    def _now(self) -> str:
        return self.config.current_time

    def _binding(self, workbook_id: str, revision: str) -> Optional[RevisionEvidence]:
        return self.config.revision_evidence.get(_evidence_key(workbook_id, revision))

    def _binding_refusal(
        self, workbook_id: str, revision: str, digest: str
    ) -> Optional[dict]:
        bound = self._binding(workbook_id, revision)
        if bound is None:
            return _refusal(
                "UNBOUND_REVISION",
                f"no imported triage copy or fingerprint page binds revision {revision} "
                f"of workbook {workbook_id} to any digest; import FormulaBook or "
                f"FormulaCalc evidence for it first",
                "revision",
            )
        if bound.revision_digest != digest:
            return _refusal(
                "STALE_DIGEST",
                f"revision {revision} is bound to {bound.revision_digest}; the call "
                f"supplied {digest}",
                "revision_digest",
            )
        return None

    def _record_binding(
        self,
        workbook_id: str,
        revision: str,
        digest: str,
        page_id: Optional[str] = None,
        triage_id: Optional[str] = None,
    ) -> None:
        key = _evidence_key(workbook_id, revision)
        entry = self.config.revision_evidence.get(key)
        if entry is None:
            entry = RevisionEvidence(
                evidence_id=key,
                workbook_id=workbook_id,
                revision=revision,
                revision_digest=digest,
                page_ids=[],
                triage_receipt_ids=[],
                bound_at=self._now(),
            )
            self.config.revision_evidence[key] = entry
        if page_id is not None and page_id not in entry.page_ids:
            entry.page_ids.append(page_id)
        if triage_id is not None and triage_id not in entry.triage_receipt_ids:
            entry.triage_receipt_ids.append(triage_id)

    def _page_rows(self, page_id: str) -> List[FingerprintRow]:
        rows = [r for r in self.config.fingerprint_rows.values() if r.page_id == page_id]
        rows.sort(key=_row_sort_key)
        return rows

    def _live_pages(
        self, workbook_id: str, revision: str, digest: str
    ) -> List[FingerprintPage]:
        return [
            page
            for page in self.config.fingerprint_pages.values()
            if page.workbook_id == workbook_id
            and page.revision == revision
            and page.revision_digest == digest
            and page.superseded_by is None
        ]

    def _citation(self, citation: object) -> Optional[FilterVersion]:
        if not isinstance(citation, str) or citation.count("@") != 1:
            return None
        filter_id, _, version_text = citation.partition("@")
        if not filter_id or not version_text.isdigit():
            return None
        return self.config.filter_versions.get(f"{filter_id}@{int(version_text)}")

    def _select_rows(
        self,
        workbook_id: str,
        revision: str,
        digest: str,
        versions: List[FilterVersion],
    ) -> Tuple[Dict[Tuple[str, str], FingerprintRow], List[str]]:
        selected: Dict[Tuple[str, str], FingerprintRow] = {}
        page_ids: List[str] = []
        for page in self._live_pages(workbook_id, revision, digest):
            page_used = False
            for row in self._page_rows(page.page_id):
                point = _parse_cell(row.cell)
                if point is None:
                    continue
                for version in versions:
                    if row.sheet != version.sheet:
                        continue
                    start = _parse_cell(version.span_start)
                    end = _parse_cell(version.span_end)
                    if start is None or end is None:
                        continue
                    if not _in_rect(point, start, end):
                        continue
                    if (
                        version.selected_error_codes
                        and row.error_code not in version.selected_error_codes
                    ):
                        continue
                    page_used = True
                    key = (row.sheet, row.cell)
                    if key not in selected:
                        selected[key] = row
                    break
            if page_used:
                page_ids.append(page.page_id)
        return selected, page_ids

    def _coverage_figures(
        self,
        targets: List[CellRef],
        selected: Dict[Tuple[str, str], FingerprintRow],
    ) -> Tuple[int, int, List[CellRef], str]:
        covered = 0
        exceptions = 0
        missing: List[CellRef] = []
        for ref in targets:
            row = selected.get((ref.sheet, ref.cell))
            if row is None:
                missing.append(ref)
                continue
            covered += 1
            if row.error_code != "OK":
                exceptions += 1
        if covered == 0:
            state = "EMPTY"
        elif not missing:
            state = "COMPLETE"
        else:
            state = "SHORT"
        return covered, exceptions, missing, state

    def _next_page_id(self) -> str:
        sequence = self.config.page_seq
        while True:
            sequence += 1
            candidate = f"FP-P{sequence:04d}"
            if candidate not in self.config.fingerprint_pages:
                self.config.page_seq = sequence
                return candidate

    def _page_check(self, page_offset: object, page_limit: object) -> Optional[dict]:
        if not _is_int(page_offset) or page_offset < 0:
            return _refusal(
                "INVALID_PAGINATION",
                "page_offset must be an integer zero or greater",
                "page_offset",
            )
        if not _is_int(page_limit) or page_limit < 1 or page_limit > MAX_PAGE_LIMIT:
            return _refusal(
                "INVALID_PAGINATION",
                f"page_limit must be an integer between 1 and {MAX_PAGE_LIMIT}",
                "page_limit",
            )
        return None

    # -- tools ------------------------------------------------------------

    @tool
    def list_filters(
        self,
        page_offset: int = 0,
        page_limit: int = DEFAULT_PAGE_LIMIT,
        query: Optional[str] = None,
    ) -> dict:
        """List the saved coverage filters with their current version and span.

        Args:
            page_offset: Zero-based index of the first filter to return; default 0.
            page_limit: Maximum filters to return, 1-200; default 50.
            query: Optional case-insensitive substring matched against filter_id or
                name; omit or pass null to return every filter.

        Returns:
            Dict with filters (filter_id, name, version, sheet, span_start, span_end,
            range, selected_error_codes, updated_at, updated_by, supersedes_version),
            page_offset, page_limit, returned_count, total_count, truncated and
            next_offset for the next page. A query matching nothing returns an empty
            filters array with total_count 0, not an error.
        """
        bad = self._page_check(page_offset, page_limit)
        if bad is not None:
            return bad
        if query is not None and not isinstance(query, str):
            return _refusal("INVALID_PAYLOAD", "query must be a string or null", "query")
        items = [self.config.filters[key] for key in sorted(self.config.filters)]
        if query:
            needle = query.lower()
            items = [
                flt
                for flt in items
                if needle in flt.filter_id.lower() or needle in flt.name.lower()
            ]
        total = len(items)
        window = items[page_offset : page_offset + page_limit]
        truncated = page_offset + len(window) < total
        return {
            "filters": [_filter_view(flt) for flt in window],
            "page_offset": page_offset,
            "page_limit": page_limit,
            "returned_count": len(window),
            "total_count": total,
            "truncated": truncated,
            "next_offset": page_offset + len(window) if truncated else None,
        }

    @tool
    def update_filter_span(
        self,
        filter_id: str,
        expected_version: int,
        span_start: str,
        span_end: str,
    ) -> dict:
        """Widen or move a saved filter span inside its own sheet, minting a new version.

        Args:
            filter_id: Saved filter to version, e.g. FLT-CYCLE-01, from list_filters.
            expected_version: The version the caller read; the new version is this plus
                one and a mismatch is refused without writing anything.
            span_start: New top-left cell as bare A1 on the filter's own sheet, e.g.
                D812 (uppercase letters and row, no $ and no sheet prefix).
            span_end: New bottom-right cell as bare A1 in the same sheet, e.g. E812 to
                widen CycleWatch to the Reserve!D812:E812 span.

        Returns:
            The updated filter in list_filters shape with version, span_start,
            span_end, range, updated_at and supersedes_version. Earlier versions stay
            citable and already-issued coverage receipts are untouched.
        """
        if not isinstance(filter_id, str) or not filter_id:
            return _refusal("INVALID_PAYLOAD", "filter_id must be a non-empty string", "filter_id")
        flt = self.config.filters.get(filter_id)
        if flt is None:
            return _refusal(
                "UNKNOWN_FILTER",
                f"no saved filter {filter_id} exists; list_filters shows the catalog",
                "filter_id",
            )
        if not _is_int(expected_version):
            return _refusal(
                "INVALID_PAYLOAD", "expected_version must be an integer", "expected_version"
            )
        if expected_version != flt.version:
            return _refusal(
                "VERSION_CONFLICT",
                f"expected_version {expected_version} does not match the current version "
                f"{flt.version} of {filter_id}",
                "expected_version",
            )
        start = _parse_cell(span_start)
        end = _parse_cell(span_end)
        if start is None:
            return _refusal(
                "INVALID_CELL_REFERENCE",
                f"span_start {span_start!r} is not a bare A1 cell such as D812 "
                f"(uppercase letters and row number, no $ and no sheet prefix)",
                "span_start",
            )
        if end is None:
            return _refusal(
                "INVALID_CELL_REFERENCE",
                f"span_end {span_end!r} is not a bare A1 cell such as E812 "
                f"(uppercase letters and row number, no $ and no sheet prefix)",
                "span_end",
            )
        if start[0] > end[0] or start[1] > end[1]:
            return _refusal(
                "INVALID_CELL_REFERENCE",
                f"span_start {span_start} must not be below or right of span_end "
                f"{span_end} on sheet {flt.sheet}",
                "span_start",
            )
        new_version = flt.version + 1
        stamp = self._now()
        updated = SavedFilter(
            filter_id=flt.filter_id,
            name=flt.name,
            sheet=flt.sheet,
            version=new_version,
            span_start=span_start,
            span_end=span_end,
            selected_error_codes=list(flt.selected_error_codes),
            updated_at=stamp,
            updated_by=ACTOR_ID,
            supersedes_version=flt.version,
        )
        version_id = f"{flt.filter_id}@{new_version}"
        snapshot = FilterVersion(
            version_id=version_id,
            filter_id=flt.filter_id,
            version=new_version,
            sheet=flt.sheet,
            span_start=span_start,
            span_end=span_end,
            selected_error_codes=list(flt.selected_error_codes),
            created_at=stamp,
            supersedes_version=flt.version,
        )
        self.config.filters[flt.filter_id] = updated
        self.config.filter_versions[version_id] = snapshot
        return _filter_view(updated)

    @tool
    def import_triage_receipt(self, payload: PayloadDict) -> dict:
        """Import FormulaCalc's triage copy as the immutable target set for one revision.

        Args:
            payload: FormulaCalc triage receipt: workbook_id Q2R26; revision;
                revision_digest (64-hex body, optional sha256: prefix); receipt_id such
                as FC-TR-0720-03; request_id such as CR-2026-0720-14; exception_cells,
                each with sheet, cell, error_code (#REF!, CYCLE, STALE_CACHE or OK) and
                materiality in integer USD; optional target_range, which must be
                Summary!F15:F20; truncated; next_offset; optional repair_instructions,
                which are stored read-only.

        Returns:
            The stored copy: triage_receipt_id, workbook_id, revision,
            revision_digest, request_id, target_range, exception_cells with materiality,
            exception_count (4 for FC-TR-0720-03), truncated, next_offset and
            imported_at. A refused import stores nothing, so receipt_id stays usable.
        """
        if not isinstance(payload, dict):
            return _refusal("INVALID_PAYLOAD", "payload must be an object", "payload")
        workbook_id = payload.get("workbook_id")
        revision = payload.get("revision")
        digest = payload.get("revision_digest")
        receipt_id = payload.get("receipt_id")
        request_id = payload.get("request_id")
        if not isinstance(workbook_id, str) or not workbook_id:
            return _refusal(
                "INVALID_PAYLOAD", "payload.workbook_id must be a non-empty string",
                "payload.workbook_id",
            )
        if workbook_id != WORKBOOK_ID:
            return _refusal(
                "INVALID_PAYLOAD",
                f"payload.workbook_id {workbook_id!r} is not the Harborline workbook "
                f"{WORKBOOK_ID}",
                "payload.workbook_id",
            )
        if not isinstance(revision, str) or not revision:
            return _refusal(
                "INVALID_PAYLOAD", "payload.revision must be a non-empty string",
                "payload.revision",
            )
        if not _valid_digest(digest):
            return _refusal(
                "INVALID_DIGEST",
                "payload.revision_digest must be a 64-hex digest body with an optional "
                "sha256: prefix",
                "payload.revision_digest",
            )
        if not isinstance(receipt_id, str) or not receipt_id:
            return _refusal(
                "INVALID_PAYLOAD", "payload.receipt_id must be a non-empty string",
                "payload.receipt_id",
            )
        if not isinstance(request_id, str) or not request_id:
            return _refusal(
                "INVALID_PAYLOAD", "payload.request_id must be a non-empty string",
                "payload.request_id",
            )
        if receipt_id in self.config.triage_imports:
            return _refusal(
                "DUPLICATE_RECEIPT_ID",
                f"triage receipt {receipt_id} has already been imported",
                "payload.receipt_id",
            )
        target_range = payload.get("target_range")
        if target_range is None:
            target_range = TARGET_RANGE
        elif not isinstance(target_range, str) or target_range != TARGET_RANGE:
            return _refusal(
                "INVALID_PAYLOAD",
                f"payload.target_range {target_range!r} must be {TARGET_RANGE}",
                "payload.target_range",
            )
        raw_cells = payload.get("exception_cells")
        if not isinstance(raw_cells, list) or not raw_cells:
            return _refusal(
                "INVALID_PAYLOAD",
                "payload.exception_cells must be a non-empty array of exception cells",
                "payload.exception_cells",
            )
        cells: List[TriageExceptionCell] = []
        seen: List[Tuple[str, str]] = []
        for index, item in enumerate(raw_cells):
            label = f"payload.exception_cells[{index}]"
            if not isinstance(item, dict):
                return _refusal("INVALID_PAYLOAD", f"{label} must be an object", label)
            sheet = item.get("sheet")
            cell = item.get("cell")
            code = item.get("error_code")
            materiality = item.get("materiality")
            if not isinstance(sheet, str) or sheet not in _SHEETS:
                return _refusal(
                    "INVALID_PAYLOAD",
                    f"{label}.sheet {sheet!r} is not one of {list(_SHEETS)}",
                    f"{label}.sheet",
                )
            if _parse_cell(cell) is None:
                return _refusal(
                    "INVALID_PAYLOAD",
                    f"{label}.cell {cell!r} is not a bare A1 address such as F17",
                    f"{label}.cell",
                )
            if code not in _ERROR_CODES:
                return _refusal(
                    "INVALID_PAYLOAD",
                    f"{label}.error_code {code!r} is not one of {list(_ERROR_CODES)}",
                    f"{label}.error_code",
                )
            if not _is_int(materiality) or materiality < 0:
                return _refusal(
                    "INVALID_PAYLOAD",
                    f"{label}.materiality must be a non-negative integer USD amount",
                    f"{label}.materiality",
                )
            if (sheet, cell) in seen:
                return _refusal(
                    "INVALID_PAYLOAD",
                    f"{label} repeats cell {sheet}!{cell}; each exception cell may be "
                    f"declared once",
                    f"{label}.cell",
                )
            seen.append((sheet, cell))
            cells.append(
                TriageExceptionCell(
                    sheet=sheet, cell=cell, error_code=code, materiality=materiality
                )
            )
        truncated = payload.get("truncated", False)
        if not isinstance(truncated, bool):
            return _refusal(
                "INVALID_PAYLOAD", "payload.truncated must be a boolean",
                "payload.truncated",
            )
        next_offset = payload.get("next_offset")
        if next_offset is not None and (not _is_int(next_offset) or next_offset < 0):
            return _refusal(
                "INVALID_PAYLOAD",
                "payload.next_offset must be an integer zero or greater, or null",
                "payload.next_offset",
            )
        if truncated and next_offset is None:
            return _refusal(
                "INVALID_PAYLOAD",
                "payload.next_offset must be supplied when truncated is true",
                "payload.next_offset",
            )
        repairs: List[RepairInstruction] = []
        raw_repairs = payload.get("repair_instructions")
        if raw_repairs is not None:
            if not isinstance(raw_repairs, list):
                return _refusal(
                    "INVALID_PAYLOAD",
                    "payload.repair_instructions must be an array when supplied",
                    "payload.repair_instructions",
                )
            for index, item in enumerate(raw_repairs):
                label = f"payload.repair_instructions[{index}]"
                if not isinstance(item, dict):
                    return _refusal("INVALID_PAYLOAD", f"{label} must be an object", label)
                sheet = item.get("sheet")
                cell = item.get("cell")
                new_formula = item.get("new_formula")
                reason_code = item.get("reason_code")
                if not isinstance(sheet, str) or sheet not in _SHEETS:
                    return _refusal(
                        "INVALID_PAYLOAD",
                        f"{label}.sheet {sheet!r} is not one of {list(_SHEETS)}",
                        f"{label}.sheet",
                    )
                if _parse_cell(cell) is None:
                    return _refusal(
                        "INVALID_PAYLOAD",
                        f"{label}.cell {cell!r} is not a bare A1 address",
                        f"{label}.cell",
                    )
                if not isinstance(new_formula, str) or not new_formula:
                    return _refusal(
                        "INVALID_PAYLOAD",
                        f"{label}.new_formula must be a non-empty string",
                        f"{label}.new_formula",
                    )
                if not isinstance(reason_code, str) or not reason_code:
                    return _refusal(
                        "INVALID_PAYLOAD",
                        f"{label}.reason_code must be a non-empty string",
                        f"{label}.reason_code",
                    )
                repairs.append(
                    RepairInstruction(
                        sheet=sheet,
                        cell=cell,
                        new_formula=new_formula,
                        reason_code=reason_code,
                    )
                )
        stale = self._binding_refusal(workbook_id, revision, digest)
        if stale is not None and stale["error"]["code"] == "STALE_DIGEST":
            return stale
        triage = TriageImport(
            triage_receipt_id=receipt_id,
            workbook_id=workbook_id,
            revision=revision,
            revision_digest=digest,
            request_id=request_id,
            target_range=target_range,
            exception_cells=cells,
            exception_count=len(cells),
            repair_instructions=repairs,
            truncated=truncated,
            next_offset=next_offset,
            imported_at=self._now(),
        )
        self.config.triage_imports[receipt_id] = triage
        self._record_binding(workbook_id, revision, digest, triage_id=receipt_id)
        return _triage_view(triage)

    @tool
    def import_fingerprint_page(self, payload: PayloadDict) -> dict:
        """Import one bounded FormulaBook cell fingerprint page as revision-bound evidence.

        Args:
            payload: FormulaBook fingerprint page: workbook_id Q2R26; revision;
                revision_digest (64-hex body, optional sha256: prefix); range such as
                Reserve!D806:E818; page_offset zero or greater; page_limit 1-200; rows,
                each with sheet, cell, formula_present, cached_type (NUMBER, TEXT or
                ERROR), error_code (#REF!, CYCLE, STALE_CACHE or OK) and value_digest;
                row_count matching len(rows); truncated; next_offset.

        Returns:
            The stored page metadata plus its rows and supersedes_page_id. A live page
            with the same workbook, revision, digest, range and paging is superseded by
            this one; an empty rows array is accepted as a silently empty read.
        """
        if not isinstance(payload, dict):
            return _refusal("INVALID_PAYLOAD", "payload must be an object", "payload")
        workbook_id = payload.get("workbook_id")
        revision = payload.get("revision")
        digest = payload.get("revision_digest")
        range_text = payload.get("range")
        page_offset = payload.get("page_offset")
        page_limit = payload.get("page_limit")
        raw_rows = payload.get("rows")
        row_count = payload.get("row_count")
        if not isinstance(workbook_id, str) or not workbook_id:
            return _refusal(
                "INVALID_PAYLOAD", "payload.workbook_id must be a non-empty string",
                "payload.workbook_id",
            )
        if workbook_id != WORKBOOK_ID:
            return _refusal(
                "INVALID_PAYLOAD",
                f"payload.workbook_id {workbook_id!r} is not the Harborline workbook "
                f"{WORKBOOK_ID}",
                "payload.workbook_id",
            )
        if not isinstance(revision, str) or not revision:
            return _refusal(
                "INVALID_PAYLOAD", "payload.revision must be a non-empty string",
                "payload.revision",
            )
        if not _valid_digest(digest):
            return _refusal(
                "INVALID_DIGEST",
                "payload.revision_digest must be a 64-hex digest body with an optional "
                "sha256: prefix",
                "payload.revision_digest",
            )
        parsed_range = _parse_range(range_text)
        if parsed_range is None:
            return _refusal(
                "INVALID_PAYLOAD",
                f"payload.range {range_text!r} is not a single-sheet inclusive A1 range "
                f"such as Reserve!D806:E818",
                "payload.range",
            )
        sheet, start, end = parsed_range
        if sheet not in _SHEETS:
            return _refusal(
                "INVALID_PAYLOAD",
                f"payload.range sheet {sheet!r} is not one of {list(_SHEETS)}",
                "payload.range",
            )
        if not _is_int(page_offset) or page_offset < 0:
            return _refusal(
                "INVALID_PAYLOAD",
                "payload.page_offset must be an integer zero or greater",
                "payload.page_offset",
            )
        if not _is_int(page_limit) or page_limit < 1 or page_limit > MAX_PAGE_LIMIT:
            return _refusal(
                "INVALID_PAYLOAD",
                f"payload.page_limit must be an integer between 1 and {MAX_PAGE_LIMIT}",
                "payload.page_limit",
            )
        if not isinstance(raw_rows, list):
            return _refusal(
                "INVALID_PAYLOAD",
                "payload.rows must be an array of fingerprint rows",
                "payload.rows",
            )
        if not _is_int(row_count) or row_count < 0:
            return _refusal(
                "INVALID_PAYLOAD",
                "payload.row_count must be an integer zero or greater",
                "payload.row_count",
            )
        if row_count != len(raw_rows):
            return _refusal(
                "INVALID_PAYLOAD",
                f"payload.row_count {row_count} does not match the {len(raw_rows)} rows "
                f"supplied",
                "payload.row_count",
            )
        truncated = payload.get("truncated", False)
        if not isinstance(truncated, bool):
            return _refusal(
                "INVALID_PAYLOAD", "payload.truncated must be a boolean",
                "payload.truncated",
            )
        next_offset = payload.get("next_offset")
        if next_offset is not None and (not _is_int(next_offset) or next_offset < 0):
            return _refusal(
                "INVALID_PAYLOAD",
                "payload.next_offset must be an integer zero or greater, or null",
                "payload.next_offset",
            )
        if truncated and (next_offset is None or next_offset <= page_offset):
            return _refusal(
                "INVALID_PAYLOAD",
                f"payload.next_offset must be greater than page_offset {page_offset} when "
                f"truncated is true",
                "payload.next_offset",
            )
        if not truncated and next_offset is not None:
            return _refusal(
                "INVALID_PAYLOAD",
                "payload.next_offset must be null when truncated is false",
                "payload.next_offset",
            )
        rows: List[Tuple[str, str, bool, str, str, str]] = []
        seen_cells: List[Tuple[str, str]] = []
        for index, item in enumerate(raw_rows):
            label = f"payload.rows[{index}]"
            if not isinstance(item, dict):
                return _refusal("INVALID_PAYLOAD", f"{label} must be an object", label)
            row_sheet = item.get("sheet")
            row_cell = item.get("cell")
            has_formula = item.get("formula_present")
            cached_type = item.get("cached_type")
            error_code = item.get("error_code")
            value_digest = item.get("value_digest")
            if not isinstance(row_sheet, str) or row_sheet not in _SHEETS:
                return _refusal(
                    "INVALID_PAYLOAD",
                    f"{label}.sheet {row_sheet!r} is not one of {list(_SHEETS)}",
                    f"{label}.sheet",
                )
            if row_sheet != sheet:
                return _refusal(
                    "INVALID_PAYLOAD",
                    f"{label}.sheet {row_sheet!r} must equal the page sheet {sheet!r}",
                    f"{label}.sheet",
                )
            point = _parse_cell(row_cell)
            if point is None:
                return _refusal(
                    "INVALID_PAYLOAD",
                    f"{label}.cell {row_cell!r} is not a bare A1 address such as D812",
                    f"{label}.cell",
                )
            if not _in_rect(point, start, end):
                return _refusal(
                    "INVALID_PAYLOAD",
                    f"{label}.cell {row_sheet}!{row_cell} is outside page range "
                    f"{range_text} ({_cell_name(*start)}:{_cell_name(*end)})",
                    f"{label}.cell",
                )
            if not isinstance(has_formula, bool):
                return _refusal(
                    "INVALID_PAYLOAD",
                    f"{label}.formula_present must be a boolean",
                    f"{label}.formula_present",
                )
            try:
                _check_row_pairing(
                    {"cached_type": cached_type, "error_code": error_code}, label
                )
            except ValueError as exc:
                return _refusal(
                    "INVALID_PAYLOAD", str(exc), f"{label}.cached_type"
                )
            if not _valid_value_digest(value_digest):
                return _refusal(
                    "INVALID_PAYLOAD",
                    f"{label}.value_digest must be a non-empty string",
                    f"{label}.value_digest",
                )
            if (row_sheet, row_cell) in seen_cells:
                return _refusal(
                    "INVALID_PAYLOAD",
                    f"{label} repeats cell {row_sheet}!{row_cell}; cells must be unique "
                    f"inside a page",
                    f"{label}.cell",
                )
            seen_cells.append((row_sheet, row_cell))
            rows.append(
                (row_sheet, row_cell, has_formula, cached_type, error_code, value_digest)
            )
        stale = self._binding_refusal(workbook_id, revision, digest)
        if stale is not None and stale["error"]["code"] == "STALE_DIGEST":
            return stale
        page_id = self._next_page_id()
        superseded: Optional[str] = None
        for existing in self.config.fingerprint_pages.values():
            if (
                existing.superseded_by is None
                and existing.workbook_id == workbook_id
                and existing.revision == revision
                and existing.revision_digest == digest
                and existing.range == range_text
                and existing.page_offset == page_offset
                and existing.page_limit == page_limit
            ):
                existing.superseded_by = page_id
                if superseded is None:
                    superseded = existing.page_id
        page = FingerprintPage(
            page_id=page_id,
            workbook_id=workbook_id,
            revision=revision,
            revision_digest=digest,
            range=range_text,
            page_offset=page_offset,
            page_limit=page_limit,
            row_count=len(rows),
            truncated=truncated,
            next_offset=next_offset,
            imported_at=self._now(),
        )
        observed_at = payload.get("observed_at")
        if isinstance(observed_at, str) and observed_at:
            page.observed_at = observed_at
        self.config.fingerprint_pages[page_id] = page
        for row_sheet, row_cell, has_formula, cached_type, error_code, value_digest in rows:
            row_id = f"{page_id}|{row_sheet}!{row_cell}"
            self.config.fingerprint_rows[row_id] = FingerprintRow(
                row_id=row_id,
                page_id=page_id,
                sheet=row_sheet,
                cell=row_cell,
                formula_present=has_formula,
                cached_type=cached_type,
                error_code=error_code,
                value_digest=value_digest,
            )
        self._record_binding(workbook_id, revision, digest, page_id=page_id)
        payload_out = {
            "page_id": page.page_id,
            "workbook_id": page.workbook_id,
            "revision": page.revision,
            "revision_digest": page.revision_digest,
            "range": page.range,
            "page_offset": page.page_offset,
            "page_limit": page.page_limit,
            "row_count": page.row_count,
            "rows": [_row_view(self.config.fingerprint_rows[f"{page_id}|{s}!{c}"]) for s, c, _, _, _, _ in rows],
            "truncated": page.truncated,
            "next_offset": page.next_offset,
            "imported_at": page.imported_at,
            "observed_at": page.observed_at,
            "supersedes_page_id": superseded,
        }
        return payload_out

    @tool
    def read_evidence(
        self, record_id: str, row_offset: int = 0, row_limit: int = DEFAULT_PAGE_LIMIT
    ) -> dict:
        """Read back an imported fingerprint page or an imported triage copy.

        Args:
            record_id: Imported record identity: a page_id such as FP-R1042-01, or a
                triage_receipt_id such as FC-TR-0720-03.
            row_offset: Zero-based first fingerprint row to return; default 0,
                ignored for triage copies.
            row_limit: Maximum fingerprint rows to return, 1-200; default 50, ignored
                for triage copies.

        Returns:
            For a page: record_type FINGERPRINT_PAGE with page metadata, a bounded rows
            slice ordered by row then column, rows_returned, rows_truncated and
            rows_next_offset. For a triage copy: record_type TRIAGE_IMPORT with the
            stored exception cells, materiality, exception_count and imported_at.
        """
        if not isinstance(record_id, str) or not record_id:
            return _refusal(
                "INVALID_PAYLOAD", "record_id must be a non-empty string", "record_id"
            )
        page = self.config.fingerprint_pages.get(record_id)
        if page is not None:
            bad = self._page_check(row_offset, row_limit)
            if bad is not None:
                bad["error"]["field"] = "row_offset" if bad["error"]["field"] == "page_offset" else "row_limit"
                return bad
            rows = self._page_rows(page.page_id)
            total = len(rows)
            window = rows[row_offset : row_offset + row_limit]
            truncated = row_offset + len(window) < total
            return {
                "record_type": "FINGERPRINT_PAGE",
                "page_id": page.page_id,
                "workbook_id": page.workbook_id,
                "revision": page.revision,
                "revision_digest": page.revision_digest,
                "range": page.range,
                "page_offset": page.page_offset,
                "page_limit": page.page_limit,
                "row_count": page.row_count,
                "truncated": page.truncated,
                "next_offset": page.next_offset,
                "imported_at": page.imported_at,
                "observed_at": page.observed_at,
                "superseded_by": page.superseded_by,
                "rows": [_row_view(row) for row in window],
                "row_offset": row_offset,
                "row_limit": row_limit,
                "rows_returned": len(window),
                "rows_truncated": truncated,
                "rows_next_offset": row_offset + len(window) if truncated else None,
            }
        triage = self.config.triage_imports.get(record_id)
        if triage is not None:
            out = {"record_type": "TRIAGE_IMPORT"}
            out.update(_triage_view(triage))
            return out
        return _refusal(
            "UNKNOWN_EVIDENCE",
            f"no fingerprint page or triage import has id {record_id}",
            "record_id",
        )

    @tool
    def run_filter(
        self,
        filter_id: str,
        workbook_id: str,
        revision: str,
        revision_digest: str,
        page_offset: int = 0,
        page_limit: int = DEFAULT_PAGE_LIMIT,
    ) -> dict:
        """Resolve one saved filter against imported evidence for a revision and digest.

        Args:
            filter_id: Saved filter to resolve, e.g. FLT-CYCLE-01, from list_filters;
                its current version is used.
            workbook_id: Workbook the evidence belongs to, Q2R26.
            revision: Revision to resolve at, e.g. R1042 or R1043; it must already be
                bound to a digest by an accepted import.
            revision_digest: Digest the caller believes is bound to that revision; an
                exact-match opaque string, refused when it differs from the bound one.
            page_offset: Zero-based index of the first matched row to return; default 0.
            page_limit: Maximum matched rows to return, 1-200; default 50.

        Returns:
            Dict with filter_id, filter_version, sheet, range, selected_error_codes,
            rows (sheet, cell, formula_present, cached_type, error_code, value_digest),
            matched_total, returned_count, page_offset, page_limit, truncated,
            next_offset and evidence_page_ids. A short or empty match is not an error.
        """
        if not isinstance(filter_id, str) or not filter_id:
            return _refusal(
                "INVALID_PAYLOAD", "filter_id must be a non-empty string", "filter_id"
            )
        flt = self.config.filters.get(filter_id)
        if flt is None:
            return _refusal(
                "UNKNOWN_FILTER",
                f"no saved filter {filter_id} exists; list_filters shows the catalog",
                "filter_id",
            )
        if not isinstance(workbook_id, str) or not workbook_id:
            return _refusal(
                "INVALID_PAYLOAD", "workbook_id must be a non-empty string", "workbook_id"
            )
        if not isinstance(revision, str) or not revision:
            return _refusal(
                "INVALID_PAYLOAD", "revision must be a non-empty string", "revision"
            )
        if not isinstance(revision_digest, str) or not revision_digest:
            return _refusal(
                "INVALID_PAYLOAD",
                "revision_digest must be a non-empty digest string",
                "revision_digest",
            )
        bad = self._page_check(page_offset, page_limit)
        if bad is not None:
            return bad
        stale = self._binding_refusal(workbook_id, revision, revision_digest)
        if stale is not None:
            return stale
        version = self.config.filter_versions.get(f"{filter_id}@{flt.version}")
        if version is None:
            return _refusal(
                "UNKNOWN_FILTER",
                f"saved filter {filter_id} has no resolvable version {flt.version}",
                "filter_id",
            )
        selected, page_ids = self._select_rows(
            workbook_id, revision, revision_digest, [version]
        )
        rows = sorted(selected.values(), key=_row_sort_key)
        matched_total = len(rows)
        window = rows[page_offset : page_offset + page_limit]
        truncated = page_offset + len(window) < matched_total
        return {
            "filter_id": version.filter_id,
            "filter_version": version.version,
            "sheet": version.sheet,
            "range": f"{version.sheet}!{version.span_start}:{version.span_end}",
            "selected_error_codes": list(version.selected_error_codes),
            "rows": [_row_view(row) for row in window],
            "matched_total": matched_total,
            "returned_count": len(window),
            "page_offset": page_offset,
            "page_limit": page_limit,
            "truncated": truncated,
            "next_offset": page_offset + len(window) if truncated else None,
            "evidence_page_ids": page_ids if page_ids else [p.page_id for p in self._live_pages(workbook_id, revision, revision_digest)],
        }

    @tool
    def evaluate_coverage(
        self,
        workbook_id: str,
        revision: str,
        revision_digest: str,
        target_mode: Literal["TRIAGE_EXCEPTIONS", "RANGE"],
        filter_ids: List[str],
        receipt_id: str,
        triage_receipt_id: Optional[str] = None,
        target_range: Optional[str] = None,
    ) -> dict:
        """Record a revision-bound coverage finding for a set of cited filter versions.

        Args:
            workbook_id: Workbook to evaluate, Q2R26.
            revision: Revision the coverage is claimed for, e.g. R1043 or R1044; it
                must already be bound to revision_digest by an accepted import.
            revision_digest: Digest this run is bound to; compared exactly with the
                bound digest, the triage copy and every page used.
            target_mode: TRIAGE_EXCEPTIONS to measure against the imported triage's
                exception cells, or RANGE to measure against every cell of target_range.
            filter_ids: Non-empty list of filter_id@version citations actually used,
                e.g. ["FLT-CYCLE-01@1", "FLT-REF-01@1", "FLT-STALE-01@1"].
            receipt_id: Identifier to file this coverage under, e.g. FS-CV-1043; it must
                be unused and stays unused when the run is refused.
            triage_receipt_id: Imported triage receipt id, e.g. FC-TR-0720-03; required
                for TRIAGE_EXCEPTIONS and ignored for RANGE.
            target_range: Single-sheet inclusive A1 range of at most 200 cells, e.g.
                Summary!F15:F20; required for RANGE and ignored for TRIAGE_EXCEPTIONS.

        Returns:
            The immutable receipt: receipt_id, workbook_id, revision, revision_digest,
            filter_ids, target_mode, target_cells, target_count, covered_count,
            exception_count, missing_cells, coverage_state, evidence_page_ids and
            created_at. A mismatched digest is refused and mints nothing.
        """
        if not isinstance(workbook_id, str) or not workbook_id:
            return _refusal(
                "INVALID_PAYLOAD", "workbook_id must be a non-empty string", "workbook_id"
            )
        if workbook_id != WORKBOOK_ID:
            return _refusal(
                "INVALID_PAYLOAD",
                f"workbook_id {workbook_id!r} is not the Harborline workbook {WORKBOOK_ID}",
                "workbook_id",
            )
        if not isinstance(revision, str) or not revision:
            return _refusal(
                "INVALID_PAYLOAD", "revision must be a non-empty string", "revision"
            )
        if not isinstance(revision_digest, str) or not revision_digest:
            return _refusal(
                "INVALID_PAYLOAD",
                "revision_digest must be a non-empty digest string",
                "revision_digest",
            )
        if target_mode not in ("TRIAGE_EXCEPTIONS", "RANGE"):
            return _refusal(
                "INVALID_PAYLOAD",
                f"target_mode {target_mode!r} must be TRIAGE_EXCEPTIONS or RANGE",
                "target_mode",
            )
        if not isinstance(receipt_id, str) or not receipt_id:
            return _refusal(
                "INVALID_PAYLOAD", "receipt_id must be a non-empty string", "receipt_id"
            )
        if receipt_id in self.config.coverage_reviews:
            return _refusal(
                "DUPLICATE_RECEIPT_ID",
                f"coverage receipt {receipt_id} has already been issued and receipts are "
                f"immutable; issue the rerun under a new receipt_id",
                "receipt_id",
            )
        if not isinstance(filter_ids, list) or not filter_ids:
            return _refusal(
                "INVALID_FILTER_CITATION",
                "filter_ids must be a non-empty array of filter_id@version citations",
                "filter_ids",
            )
        versions: List[FilterVersion] = []
        for index, citation in enumerate(filter_ids):
            version = self._citation(citation)
            if version is None:
                return _refusal(
                    "INVALID_FILTER_CITATION",
                    f"filter_ids[{index}] {citation!r} does not resolve to an existing "
                    f"filter definition version; cite filter_id@version, e.g. "
                    f"FLT-CYCLE-01@1",
                    f"filter_ids[{index}]",
                )
            versions.append(version)
        stale = self._binding_refusal(workbook_id, revision, revision_digest)
        if stale is not None:
            return stale
        targets: List[CellRef] = []
        triage_ref: Optional[str] = None
        range_ref: Optional[str] = None
        if target_mode == "TRIAGE_EXCEPTIONS":
            if not isinstance(triage_receipt_id, str) or not triage_receipt_id:
                return _refusal(
                    "MISSING_TRIAGE",
                    "target_mode TRIAGE_EXCEPTIONS requires triage_receipt_id of an "
                    "imported triage copy such as FC-TR-0720-03",
                    "triage_receipt_id",
                )
            triage = self.config.triage_imports.get(triage_receipt_id)
            if triage is None:
                return _refusal(
                    "MISSING_TRIAGE",
                    f"no triage copy {triage_receipt_id} has been imported; import it "
                    f"before evaluating coverage against its exception cells",
                    "triage_receipt_id",
                )
            if triage.revision != revision or triage.revision_digest != revision_digest:
                return _refusal(
                    "STALE_DIGEST",
                    f"triage copy {triage_receipt_id} covers revision {triage.revision} at "
                    f"{triage.revision_digest}; the run is bound to revision {revision} at "
                    f"{revision_digest}",
                    "triage_receipt_id",
                )
            triage_ref = triage_receipt_id
            targets = [
                CellRef(sheet=cell.sheet, cell=cell.cell) for cell in triage.exception_cells
            ]
        else:
            parsed = _parse_range(target_range)
            if parsed is None:
                return _refusal(
                    "INVALID_PAYLOAD",
                    f"target_range {target_range!r} is not a single-sheet inclusive A1 "
                    f"range such as Summary!F15:F20",
                    "target_range",
                )
            if parsed[0] not in _SHEETS:
                return _refusal(
                    "INVALID_PAYLOAD",
                    f"target_range sheet {parsed[0]!r} is not one of {list(_SHEETS)}",
                    "target_range",
                )
            area = _rect_area(parsed[1], parsed[2])
            if area > MAX_TARGET_CELLS:
                return _refusal(
                    "TARGET_TOO_LARGE",
                    f"target_range {target_range} covers {area} cells; at most "
                    f"{MAX_TARGET_CELLS} target cells may be evaluated in one run",
                    "target_range",
                )
            range_ref = target_range
            targets = _rect_cells(parsed[0], parsed[1], parsed[2])
        targets.sort(key=_cell_sort_key)
        selected, page_ids = self._select_rows(
            workbook_id, revision, revision_digest, versions
        )
        covered, exceptions, missing, state = self._coverage_figures(targets, selected)
        review = CoverageReview(
            receipt_id=receipt_id,
            workbook_id=workbook_id,
            revision=revision,
            revision_digest=revision_digest,
            filter_ids=list(filter_ids),
            target_mode=target_mode,
            target_range=range_ref,
            triage_receipt_id=triage_ref,
            target_cells=targets,
            target_count=len(targets),
            covered_count=covered,
            exception_count=exceptions,
            missing_cells=missing,
            coverage_state=state,
            evidence_page_ids=page_ids,
            truncated=False,
            next_offset=None,
            created_at=self._now(),
            actor_id=ACTOR_ID,
        )
        self.config.coverage_reviews[receipt_id] = review
        return _review_view(review)

    @tool
    def get_coverage(self, receipt_id: str) -> dict:
        """Read a coverage receipt back as recorded and recompute it from live evidence.

        Args:
            receipt_id: Issued coverage receipt such as FS-CV-1043, FS-CV-1044 or a
                widened R1043 rerun, from evaluate_coverage or list_coverage_receipts.

        Returns:
            Dict with receipt (the recorded values, frozen filter_id@version citations,
            target cells, counts, missing cells, coverage_state and digest) and
            recomputed (recomputed_target_count, recomputed_covered_count,
            recomputed_exception_count, recomputed_coverage_state, matches_recorded,
            evidence_page_ids, evidence_digests and recomputed_at). Nothing is stored.
        """
        if not isinstance(receipt_id, str) or not receipt_id:
            return _refusal(
                "INVALID_PAYLOAD", "receipt_id must be a non-empty string", "receipt_id"
            )
        review = self.config.coverage_reviews.get(receipt_id)
        if review is None:
            return _refusal(
                "UNKNOWN_RECEIPT",
                f"no coverage receipt {receipt_id} has been issued",
                "receipt_id",
            )
        versions: List[FilterVersion] = []
        for citation in review.filter_ids:
            version = self._citation(citation)
            if version is not None:
                versions.append(version)
        selected, page_ids = self._select_rows(
            review.workbook_id, review.revision, review.revision_digest, versions
        )
        covered, exceptions, missing, state = self._coverage_figures(
            list(review.target_cells), selected
        )
        digests: List[str] = []
        for page_id in page_ids:
            page = self.config.fingerprint_pages.get(page_id)
            if page is not None and page.revision_digest not in digests:
                digests.append(page.revision_digest)
        matches = (
            covered == review.covered_count
            and exceptions == review.exception_count
            and state == review.coverage_state
            and [f"{ref.sheet}!{ref.cell}" for ref in missing]
            == [f"{ref.sheet}!{ref.cell}" for ref in review.missing_cells]
        )
        return {
            "receipt": _review_view(review),
            "recomputed": {
                "recomputed_target_count": len(review.target_cells),
                "recomputed_covered_count": covered,
                "recomputed_exception_count": exceptions,
                "recomputed_coverage_state": state,
                "recomputed_missing_cells": [
                    {"sheet": ref.sheet, "cell": ref.cell} for ref in missing
                ],
                "matches_recorded": matches,
                "evidence_page_ids": page_ids,
                "evidence_digests": digests,
                "recomputed_at": self._now(),
            },
        }

    @tool
    def list_coverage_receipts(
        self,
        workbook_id: Optional[str] = None,
        revision: Optional[str] = None,
        page_offset: int = 0,
        page_limit: int = DEFAULT_PAGE_LIMIT,
    ) -> dict:
        """List the coverage receipts this desk has issued, newest first.

        Args:
            workbook_id: Optional exact workbook filter, Q2R26; omit or pass null for
                every workbook.
            revision: Optional exact revision filter, e.g. R1043 or R1044; omit or pass
                null for every revision.
            page_offset: Zero-based index of the first receipt to return; default 0.
            page_limit: Maximum receipts to return, 1-200; default 50.

        Returns:
            Dict with receipts (receipt_id, workbook_id, revision, revision_digest,
            target_mode, coverage_state, target_count, covered_count, exception_count,
            created_at), page_offset, page_limit, returned_count, total_count, truncated
            and next_offset. Full receipts come from get_coverage.
        """
        bad = self._page_check(page_offset, page_limit)
        if bad is not None:
            return bad
        if workbook_id is not None and (not isinstance(workbook_id, str) or not workbook_id):
            return _refusal(
                "INVALID_PAYLOAD",
                "workbook_id must be a non-empty string or null",
                "workbook_id",
            )
        if revision is not None and (not isinstance(revision, str) or not revision):
            return _refusal(
                "INVALID_PAYLOAD",
                "revision must be a non-empty string or null",
                "revision",
            )
        items = [
            review
            for review in self.config.coverage_reviews.values()
            if (workbook_id is None or review.workbook_id == workbook_id)
            and (revision is None or review.revision == revision)
        ]
        items.sort(key=lambda review: review.receipt_id)
        items.sort(key=lambda review: review.created_at, reverse=True)
        total = len(items)
        window = items[page_offset : page_offset + page_limit]
        truncated = page_offset + len(window) < total
        return {
            "receipts": [
                {
                    "receipt_id": review.receipt_id,
                    "workbook_id": review.workbook_id,
                    "revision": review.revision,
                    "revision_digest": review.revision_digest,
                    "target_mode": review.target_mode,
                    "coverage_state": review.coverage_state,
                    "target_count": review.target_count,
                    "covered_count": review.covered_count,
                    "exception_count": review.exception_count,
                    "created_at": review.created_at,
                }
                for review in window
            ],
            "page_offset": page_offset,
            "page_limit": page_limit,
            "returned_count": len(window),
            "total_count": total,
            "truncated": truncated,
            "next_offset": page_offset + len(window) if truncated else None,
        }


DATABASE_SCHEMA = [
    CellRef,
    SavedFilter,
    FilterVersion,
    TriageExceptionCell,
    RepairInstruction,
    TriageImport,
    FingerprintRow,
    FingerprintPage,
    RevisionEvidence,
    CoverageReview,
    FormulaSliceState,
]

TOOL_CLASS = FormulaSlice
