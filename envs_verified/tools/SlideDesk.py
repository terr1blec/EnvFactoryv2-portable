"""SlideDesk - briefing-deck owner for Tilden Survey study case CVT-2026-07."""

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - tz database may be unavailable
    from zoneinfo import ZoneInfo

    _PACIFIC = ZoneInfo("America/Los_Angeles")
except Exception:  # pragma: no cover
    _PACIFIC = None

CASE_REFERENCE = "CVT-2026-07"
REQUIRED_SHEET_NAMES = ["Zone Summary", "Q3 Frequency", "Q5 Ratings"]
PREDEFINED_LAYOUTS = [
    "TITLE",
    "SECTION_HEADER",
    "TITLE_AND_BODY",
    "TITLE_ONLY",
    "BLANK",
    "ONE_COLUMN_TEXT",
    "MAIN_POINT",
    "BIG_NUMBER",
    "SECTION_TITLE_AND_DESCRIPTION",
    "CAPTION_ONLY",
]
PLACEHOLDER_TYPES = [
    "CENTERED_TITLE",
    "TITLE",
    "SUBTITLE",
    "BODY",
    "OBJECT",
    "TABLE",
    "SLIDE_NUMBER",
    "DATE",
    "FOOTER",
    "PICTURE",
]
BINDING_ELEMENT_KINDS = ["HEADLINE_FIGURE", "TABLE"]
BODY_BLOCK_KINDS = ["TEXT", "BULLET"]
WITHDRAWAL_REASON_CODES = ["WRONG_WORKBOOK_VERSION", "CONTENT_ERROR"]
FINDING_CODES = [
    "SLIDE_COUNT_MISMATCH",
    "CONTENT_KEY_MISMATCH",
    "TITLE_MISSING",
    "REQUIRED_ELEMENT_MISSING",
    "MISSING_BINDING",
    "BINDING_RANGE_NOT_FOUND",
    "BOUND_WORKBOOK_SUPERSEDED",
    "HEADLINE_VALUE_MISMATCH",
    "TABLE_VALUE_MISMATCH",
    "ZONE_ROW_MISSING",
    "FIGURE_WITHOUT_BASE",
    "CURRENCY_PRESENT",
    "CITATION_NOT_CURRENT",
]
REQUIRED_ELEMENTS = ["HEADLINE_FIGURE", "TABLE", "TEXT"]
ZONE_CODES = ["Z1", "Z2", "Z3"]
QUESTION_CODES = ["Q1", "Q2", "Q3", "Q4", "Q5", "Q6", "Q7", "Q8"]
CURRENCY_MARKERS = ("$", "\u20ac", "\u00a3", "\u00a5", "USD", "EUR", "GBP")


# --------------------------------------------------------------------------- state models


class RequiredSlide(BaseModel):
    position: int = Field(description="1-based slide position.")
    content_key: str = Field(description="Content key the brief assigns to this position.")
    title_hint: str = Field(default="", description="Title hint stated by the brief.")
    required_elements: List[Literal["HEADLINE_FIGURE", "TABLE", "TEXT"]] = Field(
        default_factory=list, description="Elements the position must carry."
    )


class DeckSpec(BaseModel):
    spec_reference: str = Field(description="Case and brief version key, e.g. CVT-2026-07-v2.")
    case_reference: str = Field(description="Study case identifier.")
    brief_version: int = Field(description="Brief version number this mirror reproduces.")
    issued_on: str = Field(description="Issue date of that brief version, YYYY-MM-DD.")
    slide_count: int = Field(description="Number of slides the client's handover requires.")
    required_slides: List[RequiredSlide] = Field(default_factory=list)
    headline_named_range_name: str = Field(description="Workbook range holding slide 4's headline cell.")
    table_named_range_name: str = Field(description="Workbook range holding slide 4's zone table.")
    editable_required: bool = Field(default=True)
    recorded_at: str = Field(description="Instant the mirror was stored, UTC.")


class NamedRange(BaseModel):
    name: str = Field(description="Named range name declared by the workbook version.")
    sheet_name: str = Field(description="Sheet the range lives on.")
    a1_range: str = Field(description="A1 range, e.g. 'Zone Summary'!A1:D4.")
    major_dimension: Literal["ROWS"] = Field(default="ROWS")
    values: List[List[str]] = Field(default_factory=list, description="Rectangular rendered cell strings.")


class WorkbookVersion(BaseModel):
    workbook_version_reference: str = Field(description="Identifier supplied by SheetDesk.")
    version_number: int = Field(description="Sequential workbook version number.")
    case_reference: str = Field(description="Study case identifier.")
    sheet_names_in_order: List[str] = Field(default_factory=list)
    named_ranges: List[NamedRange] = Field(default_factory=list)
    file_checksum: str = Field(description="Checksum reported by SheetDesk.")
    status: Literal["CURRENT", "SUPERSEDED"] = Field(default="CURRENT")
    superseded_by: Optional[str] = Field(default=None)
    recorded_at: str = Field(description="Instant the version was mirrored, UTC.")


class ResultSetCitation(BaseModel):
    citation_reference: str = Field(description="Generated citation identifier.")
    case_reference: str = Field(description="Study case identifier.")
    tabulation_reference: str = Field(description="TabDesk tabulation identifier.")
    version_number: int = Field(description="Result-set version number.")
    question_code: Optional[str] = Field(default=None, description="Q1-Q8, or null for a zone-level grouping.")
    group_label: str = Field(description="Exact group label, e.g. Z2.")
    figure_display: str = Field(description="Figure exactly as rendered by the result set.")
    base_count: int = Field(description="Usable responses that answered the question for this group.")
    checksum_value: str = Field(description="Checksum of the cited result-set version.")
    status: Literal["CURRENT", "SUPERSEDED"] = Field(default="CURRENT")
    superseded_by: Optional[str] = Field(default=None)
    recorded_at: str = Field(description="Instant the citation was recorded, UTC.")


class BodyBlock(BaseModel):
    kind: Literal["TEXT", "BULLET"] = Field(description="TEXT or BULLET.")
    text: str = Field(description="Block text.")


class SlideTable(BaseModel):
    object_id: str = Field(description="Table object id unique within the deck.")
    rows: int = Field(ge=2, description="Row count including the header row.")
    columns: int = Field(ge=2, description="Column count.")
    cells: List[List[str]] = Field(default_factory=list, description="Rows of rendered cell strings.")


class SlideBinding(BaseModel):
    element: Literal["HEADLINE_FIGURE", "TABLE"] = Field(description="Bound element kind.")
    workbook_version_reference: str = Field(description="Workbook version bound.")
    named_range_name: str = Field(description="Named range bound.")
    named_range_a1: str = Field(description="A1 range of the named range.")
    citation_references: List[str] = Field(default_factory=list)
    values: List[List[str]] = Field(default_factory=list, description="Value snapshot read at bind time.")


class Slide(BaseModel):
    position: int = Field(ge=1, description="1-based slide position.")
    slide_object_id: str = Field(description="Object id unique within the deck.")
    content_key: str = Field(description="Content key the spec assigns to this position.")
    layout: str = Field(description="Predefined layout code.")
    title_text: str = Field(default="")
    headline_text: Optional[str] = Field(default=None)
    body_blocks: List[BodyBlock] = Field(default_factory=list)
    table: Optional[SlideTable] = Field(default=None)
    bindings: List[SlideBinding] = Field(default_factory=list)
    editable: bool = Field(default=True)


class DeckDraft(BaseModel):
    draft_reference: str = Field(description="Working draft identifier.")
    case_reference: str = Field(description="Study case identifier.")
    brief_version: int = Field(description="Brief version whose spec governs the draft.")
    target_version_number: int = Field(description="Version number the draft will be saved as.")
    bound_workbook_version_reference: str = Field(description="The one workbook version this draft binds.")
    revision_id: str = Field(default="1", description="Revision string advanced by every edit.")
    slides: List[Slide] = Field(default_factory=list)
    status: Literal["OPEN", "DISCARDED", "SAVED"] = Field(default="OPEN")
    created_at: str = Field(description="Instant the draft was opened, UTC.")
    last_edited_at: str = Field(description="Instant of the most recent edit, UTC.")


class BindingFinding(BaseModel):
    code: str = Field(description="Coded finding.")
    severity: Literal["BLOCKING", "WARNING"] = Field(default="BLOCKING")
    position: Optional[int] = Field(default=None)
    detail: str = Field(description="Human-readable explanation.")


class BindingCheck(BaseModel):
    passed: bool = Field(default=False)
    blocking_count: int = Field(default=0)
    warning_count: int = Field(default=0)
    findings: List[BindingFinding] = Field(default_factory=list)


class DeckVersion(BaseModel):
    deck_version_reference: str = Field(description="Saved deck version identifier.")
    version_number: int = Field(description="Sequential deck version number.")
    case_reference: str = Field(description="Study case identifier.")
    brief_version: int = Field(description="Brief version the version satisfies.")
    slide_count: int = Field(description="Number of slides in the saved version.")
    slides: List[Slide] = Field(default_factory=list)
    bound_workbook_version_reference: str = Field(description="Workbook version the figures were bound to.")
    bound_workbook_file_checksum: str = Field(description="Checksum of that workbook version.")
    result_set_citations: List[ResultSetCitation] = Field(default_factory=list)
    declares_currency_amounts: bool = Field(default=False)
    binding_check: BindingCheck = Field(default_factory=BindingCheck)
    changed_positions: List[int] = Field(default_factory=list)
    supersedes_deck_version_reference: Optional[str] = Field(default=None)
    superseded_by_deck_version_reference: Optional[str] = Field(default=None)
    status: Literal["CURRENT", "SUPERSEDED", "WITHDRAWN"] = Field(default="CURRENT")
    withdrawal_reason_code: Optional[str] = Field(default=None)
    cited_by_deliverables: List[str] = Field(default_factory=list)
    saved_at: str = Field(description="Instant the version was frozen, UTC.")
    saved_at_local: str = Field(description="Same instant in America/Los_Angeles.")


class SlideDeskState(BaseModel):
    current_time: str = Field(default="2026-07-20T16:00:00+00:00")
    deck_specs: Dict[str, DeckSpec] = Field(default_factory=dict)
    workbook_versions: Dict[str, WorkbookVersion] = Field(default_factory=dict)
    result_set_citations: Dict[str, ResultSetCitation] = Field(default_factory=dict)
    deck_drafts: Dict[str, DeckDraft] = Field(default_factory=dict)
    deck_versions: Dict[str, DeckVersion] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    RequiredSlide,
    DeckSpec,
    NamedRange,
    WorkbookVersion,
    ResultSetCitation,
    BodyBlock,
    SlideTable,
    SlideBinding,
    Slide,
    DeckDraft,
    BindingFinding,
    BindingCheck,
    DeckVersion,
    SlideDeskState,
]

AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": [
        "/deck_drafts",
        "/deck_versions",
        "/current_time",
    ],
    "collections": {
        "/deck_specs": {"key": "spec_reference"},
        "/workbook_versions": {"key": "workbook_version_reference"},
        "/result_set_citations": {"key": "citation_reference"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check SlideDesk domain invariants an authored state must keep."""
    try:
        state = SlideDeskState(**after)
    except Exception as exc:  # noqa: BLE001
        raise ValueError("state does not satisfy the SlideDesk schema: %s" % exc)

    for key, spec in state.deck_specs.items():
        if key != spec.spec_reference:
            raise ValueError("deck spec %s: spec_reference must equal its key %s." % (key, key))
        positions = sorted(s.position for s in spec.required_slides)
        if positions != list(range(1, spec.slide_count + 1)):
            raise ValueError(
                "deck spec %s: required_slides positions must be contiguous 1..%d, got %s."
                % (key, spec.slide_count, positions)
            )
        content_keys = [s.content_key for s in spec.required_slides]
        if len(set(content_keys)) != len(content_keys):
            raise ValueError("deck spec %s: content_key values must be unique, got %s." % (key, content_keys))
        if spec.headline_named_range_name == spec.table_named_range_name:
            raise ValueError("deck spec %s: headline and table named ranges must differ." % key)

    current_workbooks = [wb for wb in state.workbook_versions.values() if wb.status == "CURRENT"]
    cases = [wb.case_reference for wb in current_workbooks]
    if len(set(cases)) != len(cases):
        raise ValueError("only one CURRENT workbook version per case is allowed, got %s." % cases)
    for wb in state.workbook_versions.values():
        if wb.status == "SUPERSEDED":
            successor = state.workbook_versions.get(wb.superseded_by or "")
            if successor is None or successor.version_number <= wb.version_number:
                raise ValueError(
                    "workbook version %s is SUPERSEDED but superseded_by %r is not a newer recorded version."
                    % (wb.workbook_version_reference, wb.superseded_by)
                )

    seen_keys = []
    for cit in state.result_set_citations.values():
        if cit.status == "CURRENT":
            seen_keys.append((cit.case_reference, cit.tabulation_reference, cit.question_code, cit.group_label))
        elif cit.superseded_by is None:
            raise ValueError(
                "citation %s is SUPERSEDED but superseded_by is null." % cit.citation_reference
            )
    if len(set(seen_keys)) != len(seen_keys):
        raise ValueError("only one CURRENT citation per tabulation, question code and group label is allowed.")

    open_drafts = [d for d in state.deck_drafts.values() if d.status == "OPEN"]
    draft_cases = [d.case_reference for d in open_drafts]
    if len(set(draft_cases)) != len(draft_cases):
        raise ValueError("only one OPEN draft per case is allowed, got %s." % draft_cases)
    for draft in state.deck_drafts.values():
        if draft.bound_workbook_version_reference not in state.workbook_versions:
            raise ValueError(
                "draft %s binds unknown workbook version %s."
                % (draft.draft_reference, draft.bound_workbook_version_reference)
            )

    numbers = []
    current_versions = []
    for version in state.deck_versions.values():
        numbers.append((version.case_reference, version.version_number))
        if version.status == "CURRENT":
            current_versions.append(version.case_reference)
        if version.status == "WITHDRAWN" and not version.withdrawal_reason_code:
            raise ValueError(
                "deck version %s is WITHDRAWN but carries no withdrawal_reason_code."
                % version.deck_version_reference
            )
        if version.status != "WITHDRAWN" and version.withdrawal_reason_code:
            raise ValueError(
                "deck version %s is %s and must not carry a withdrawal_reason_code."
                % (version.deck_version_reference, version.status)
            )
        if version.bound_workbook_version_reference not in state.workbook_versions:
            raise ValueError(
                "deck version %s binds unknown workbook version %s."
                % (version.deck_version_reference, version.bound_workbook_version_reference)
            )
        for other in (version.supersedes_deck_version_reference, version.superseded_by_deck_version_reference):
            if other is not None and other not in state.deck_versions:
                raise ValueError(
                    "deck version %s references unknown deck version %s."
                    % (version.deck_version_reference, other)
                )
    if len(set(numbers)) != len(numbers):
        raise ValueError("deck version numbers must be unique per case, got %s." % numbers)
    if len(set(current_versions)) != len(current_versions):
        raise ValueError("only one CURRENT deck version per case is allowed, got %s." % current_versions)


# --------------------------------------------------------------------------- helpers


class _Refusal(Exception):
    def __init__(self, code: int, status: str, message: str, field: str):
        super().__init__(message)
        self.payload = {
            "error": {"code": code, "status": status, "message": message, "field": field}
        }


def _fail(message: str, field: str, code: int = 400, status: str = "INVALID_ARGUMENT") -> None:
    raise _Refusal(code, status, message, field)


def _parse_instant(value: str) -> datetime:
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _pacific():
    if _PACIFIC is not None:
        return _PACIFIC
    return timezone(timedelta(hours=-7), "PDT")


def _utc_stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _local_stamp(moment: datetime) -> str:
    return moment.astimezone(_pacific()).isoformat()


def _has_currency(text: str) -> bool:
    upper = str(text).upper()
    return any(marker in upper for marker in CURRENCY_MARKERS)


def _as_str(value, field: str, allow_empty: bool = False) -> str:
    if isinstance(value, bool) or not isinstance(value, str):
        _fail("%s must be a string." % field, field)
    if not allow_empty and not value.strip():
        _fail("%s must not be empty." % field, field)
    return value


def _as_int(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        _fail("%s must be an integer." % field, field)
    return value


def _as_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        _fail("%s must be a boolean." % field, field)
    return value


def _as_list(value, field: str) -> list:
    if not isinstance(value, list):
        _fail("%s must be an array." % field, field)
    return value


def _as_dict(value, field: str) -> dict:
    if not isinstance(value, dict):
        _fail("%s must be an object." % field, field)
    return value


def _check_case(case_reference) -> str:
    case = _as_str(case_reference, "case_reference")
    if case != CASE_REFERENCE:
        _fail("case_reference must be %s." % CASE_REFERENCE, "case_reference")
    return case


def _rectangular(rows: List[List[str]], field: str) -> None:
    if not rows:
        _fail("%s must hold at least one row." % field, field)
    width = len(rows[0])
    if width < 1:
        _fail("%s rows must hold at least one cell." % field, field)
    for index, row in enumerate(rows):
        if not isinstance(row, list):
            _fail("%s[%d] must be an array of strings." % (field, index), field)
        if len(row) != width:
            _fail("%s is not rectangular: row %d has %d cells, row 0 has %d." % (field, index, len(row), width), field)
        for cell in row:
            if not isinstance(cell, str):
                _fail("%s[%d] must hold rendered cell strings." % (field, index), field)


def _table_payload(table: Optional[SlideTable]):
    if table is None:
        return None
    return {
        "object_id": table.object_id,
        "rows": table.rows,
        "columns": table.columns,
        "cells": [list(row) for row in table.cells],
    }


def _binding_payload(binding: SlideBinding) -> dict:
    return {
        "element": binding.element,
        "workbook_version_reference": binding.workbook_version_reference,
        "named_range_name": binding.named_range_name,
        "named_range_a1": binding.named_range_a1,
        "citation_references": list(binding.citation_references),
        "values": [list(row) for row in binding.values],
    }


def _slide_payload(slide: Slide) -> dict:
    return {
        "position": slide.position,
        "slide_object_id": slide.slide_object_id,
        "content_key": slide.content_key,
        "layout": slide.layout,
        "title_text": slide.title_text,
        "headline_text": slide.headline_text,
        "body_blocks": [{"kind": b.kind, "text": b.text} for b in slide.body_blocks],
        "table": _table_payload(slide.table),
        "bindings": [_binding_payload(b) for b in slide.bindings],
        "editable": slide.editable,
    }


def _elements_present(slide: Slide) -> List[str]:
    elements = []
    if (slide.headline_text or "").strip():
        elements.append("HEADLINE_FIGURE")
    if slide.table is not None:
        elements.append("TABLE")
    if slide.title_text.strip() or slide.body_blocks:
        elements.append("TEXT")
    return elements


def _range_position(spec: DeckSpec) -> Optional[int]:
    """Return the position that owns the spec's headline and table named ranges."""
    both = [
        r.position
        for r in spec.required_slides
        if "HEADLINE_FIGURE" in r.required_elements and "TABLE" in r.required_elements
    ]
    if both:
        return min(both)
    heads = [r.position for r in spec.required_slides if "HEADLINE_FIGURE" in r.required_elements]
    if heads:
        return min(heads)
    tables = [r.position for r in spec.required_slides if "TABLE" in r.required_elements]
    if tables:
        return min(tables)
    return None


_MEAN_COLUMN = re.compile(r"mean\s*(q[1-8])\s*rating", re.IGNORECASE)
_BASE_COLUMN = re.compile(r"base\b[^(]*\(\s*answered\s*(q[1-8])\s*\)", re.IGNORECASE)
_BASE_COUNT_COLUMN = re.compile(r"^\s*base\s+count\s*$", re.IGNORECASE)


def _zone_table_columns(
    values: List[List[str]],
) -> Tuple[Optional[int], Optional[str], Optional[int], Optional[str]]:
    """Locate the mean-rating and base-count columns of a bound zone table by its header row."""
    mean_column: Optional[int] = None
    mean_question: Optional[str] = None
    base_column: Optional[int] = None
    base_question: Optional[str] = None
    generic_base_column: Optional[int] = None
    header = values[0] if values else []
    for index, cell in enumerate(header):
        text = str(cell)
        if mean_column is None:
            match = _MEAN_COLUMN.search(text)
            if match is not None:
                mean_column = index
                mean_question = match.group(1).upper()
        if base_column is None:
            match = _BASE_COLUMN.search(text)
            if match is not None:
                base_column = index
                base_question = match.group(1).upper()
        if generic_base_column is None and _BASE_COUNT_COLUMN.match(text):
            generic_base_column = index
    if base_column is None and generic_base_column is not None:
        base_column = generic_base_column
        base_question = mean_question
    return mean_column, mean_question, base_column, base_question


def _citation_problem(
    citation: ResultSetCitation, element: str, values: List[List[str]]
) -> Optional[str]:
    """Explain why a citation does not source the bound value, or return None when it does.

    A zone-table citation must belong to the question the range reports (its "Mean Qn rating" column),
    render that row's mean cell exactly and carry that row's "Base (answered Qn)" count.
    """
    if not values or not values[0]:
        return "The bound range carries no value for citation %s to source." % citation.citation_reference
    if element == "HEADLINE_FIGURE":
        target = values[0][0]
        if citation.figure_display != target:
            return (
                "Citation %s renders %s but the bound headline cell shows %s, so its base count does not belong to this figure."
                % (citation.citation_reference, citation.figure_display, target)
            )
        return None
    mean_column, mean_question, base_column, base_question = _zone_table_columns(values)
    if mean_column is None:
        return (
            "The bound zone table has no 'Mean Qn rating' column, so citation %s cannot be matched to the question it reports."
            % citation.citation_reference
        )
    if base_column is None:
        return (
            "The bound zone table has no 'Base (answered Qn)' column, so citation %s cannot carry the base count of the responses that answered its question."
            % citation.citation_reference
        )
    if mean_question != base_question:
        return (
            "The bound zone table reports %s in its mean column but %s in its base column."
            % (mean_question, base_question)
        )
    if citation.group_label not in ZONE_CODES:
        return (
            "Citation %s is grouped by %s; a bound zone table can only cite the Z1, Z2 or Z3 rows."
            % (citation.citation_reference, citation.group_label)
        )
    rows = {row[0]: row for row in values[1:] if row}
    row = rows.get(citation.group_label)
    if row is None:
        return (
            "Citation %s is grouped by %s but the bound zone table has no %s row."
            % (citation.citation_reference, citation.group_label, citation.group_label)
        )
    if max(mean_column, base_column) >= len(row):
        return (
            "The %s row of the bound zone table is too short to hold the %s figure and its base count."
            % (citation.group_label, mean_question)
        )
    if (citation.question_code or "") != mean_question:
        return (
            "Citation %s is recorded for question %s but the bound zone table reports %s in its mean column."
            % (citation.citation_reference, citation.question_code or "no question", mean_question)
        )
    mean_cell = row[mean_column]
    if citation.figure_display != mean_cell:
        return (
            "Citation %s renders %s but the %s row of the bound zone table shows %s in column %s."
            % (citation.citation_reference, citation.figure_display, citation.group_label, mean_cell, values[0][mean_column])
        )
    base_cell = row[base_column].strip()
    if base_cell != str(citation.base_count):
        return (
            "Citation %s carries base count %d but the %s row of the bound zone table shows base %s in column %s."
            % (citation.citation_reference, citation.base_count, citation.group_label, base_cell, values[0][base_column])
        )
    return None


def _version_slide_payload(slide: Slide) -> dict:
    payload = _slide_payload(slide)
    payload["title"] = slide.title_text
    payload["elements_present"] = _elements_present(slide)
    return payload


def _spec_payload(spec: DeckSpec) -> dict:
    return {
        "case_reference": spec.case_reference,
        "brief_version": spec.brief_version,
        "issued_on": spec.issued_on,
        "slide_count": spec.slide_count,
        "required_slides": [
            {
                "position": s.position,
                "content_key": s.content_key,
                "title_hint": s.title_hint,
                "required_elements": list(s.required_elements),
            }
            for s in spec.required_slides
        ],
        "headline_named_range_name": spec.headline_named_range_name,
        "table_named_range_name": spec.table_named_range_name,
        "editable_required": spec.editable_required,
        "recorded_at": spec.recorded_at,
    }


def _named_range_payload(named_range: NamedRange) -> dict:
    return {
        "name": named_range.name,
        "sheet_name": named_range.sheet_name,
        "a1_range": named_range.a1_range,
        "majorDimension": named_range.major_dimension,
        "values": [list(row) for row in named_range.values],
    }


def _workbook_payload(workbook: WorkbookVersion) -> dict:
    return {
        "workbook_version_reference": workbook.workbook_version_reference,
        "version_number": workbook.version_number,
        "case_reference": workbook.case_reference,
        "sheet_names_in_order": list(workbook.sheet_names_in_order),
        "named_ranges": [_named_range_payload(nr) for nr in workbook.named_ranges],
        "file_checksum": workbook.file_checksum,
        "declares_currency_amounts": False,
        "status": workbook.status,
        "superseded_by": workbook.superseded_by,
        "recorded_at": workbook.recorded_at,
    }


def _citation_payload(citation: ResultSetCitation) -> dict:
    return {
        "citation_reference": citation.citation_reference,
        "case_reference": citation.case_reference,
        "tabulation_reference": citation.tabulation_reference,
        "version_number": citation.version_number,
        "question_code": citation.question_code,
        "group_label": citation.group_label,
        "figure_display": citation.figure_display,
        "base_count": citation.base_count,
        "checksum_value": citation.checksum_value,
        "status": citation.status,
        "superseded_by": citation.superseded_by,
        "recorded_at": citation.recorded_at,
    }


def _draft_payload(draft: DeckDraft) -> dict:
    return {
        "draft_reference": draft.draft_reference,
        "case_reference": draft.case_reference,
        "brief_version": draft.brief_version,
        "target_version_number": draft.target_version_number,
        "bound_workbook_version_reference": draft.bound_workbook_version_reference,
        "revision_id": draft.revision_id,
        "status": draft.status,
        "slides": [_slide_payload(s) for s in sorted(draft.slides, key=lambda s: s.position)],
        "created_at": draft.created_at,
        "last_edited_at": draft.last_edited_at,
    }


def _version_payload(version: DeckVersion) -> dict:
    return {
        "deck_version_reference": version.deck_version_reference,
        "version_number": version.version_number,
        "case_reference": version.case_reference,
        "brief_version": version.brief_version,
        "slide_count": version.slide_count,
        "slides": [_version_slide_payload(s) for s in sorted(version.slides, key=lambda s: s.position)],
        "bound_workbook_version_reference": version.bound_workbook_version_reference,
        "bound_workbook_file_checksum": version.bound_workbook_file_checksum,
        "result_set_citations": [_citation_payload(c) for c in version.result_set_citations],
        "declares_currency_amounts": version.declares_currency_amounts,
        "binding_check": {
            "passed": version.binding_check.passed,
            "blocking_count": version.binding_check.blocking_count,
            "warning_count": version.binding_check.warning_count,
            "findings": [
                {
                    "code": f.code,
                    "severity": f.severity,
                    "position": f.position,
                    "detail": f.detail,
                }
                for f in version.binding_check.findings
            ],
        },
        "changed_positions": list(version.changed_positions),
        "supersedes_deck_version_reference": version.supersedes_deck_version_reference,
        "superseded_by_deck_version_reference": version.superseded_by_deck_version_reference,
        "status": version.status,
        "withdrawal_reason_code": version.withdrawal_reason_code,
        "cited_by_deliverables": list(version.cited_by_deliverables),
        "saved_at": version.saved_at,
        "saved_at_local": version.saved_at_local,
    }


def _version_summary(version: DeckVersion) -> dict:
    return {
        "deck_version_reference": version.deck_version_reference,
        "version_number": version.version_number,
        "status": version.status,
        "slide_count": version.slide_count,
        "bound_workbook_version_reference": version.bound_workbook_version_reference,
        "supersedes_deck_version_reference": version.supersedes_deck_version_reference,
        "superseded_by_deck_version_reference": version.superseded_by_deck_version_reference,
        "withdrawal_reason_code": version.withdrawal_reason_code,
        "editable_positions": [s.position for s in sorted(version.slides, key=lambda s: s.position) if s.editable],
        "cited_by_deliverables": list(version.cited_by_deliverables),
        "saved_at": version.saved_at,
        "saved_at_local": version.saved_at_local,
    }


# --------------------------------------------------------------------------- environment


class SlideDesk:
    """Briefing-deck owner for study case CVT-2026-07."""

    def __init__(self, config: dict):
        self.config = SlideDeskState(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _now_iso(self) -> str:
        return _utc_stamp(self._now())

    def _spec(self, case_reference: str, brief_version: int) -> Optional[DeckSpec]:
        return self.config.deck_specs.get("%s-v%d" % (case_reference, brief_version))

    def _latest_spec(self, case_reference: str) -> Optional[DeckSpec]:
        specs = [s for s in self.config.deck_specs.values() if s.case_reference == case_reference]
        if not specs:
            return None
        return max(specs, key=lambda s: s.brief_version)

    def _versions_for_case(self, case_reference: str) -> List[DeckVersion]:
        versions = [v for v in self.config.deck_versions.values() if v.case_reference == case_reference]
        return sorted(versions, key=lambda v: v.version_number)

    def _open_draft(self, case_reference: str, draft_reference) -> DeckDraft:
        reference = _as_str(draft_reference, "draft_reference")
        draft = self.config.deck_drafts.get(reference)
        if draft is None or draft.case_reference != case_reference:
            _fail(
                "No open draft %s for case %s." % (reference, case_reference),
                "draft_reference",
                404,
                "NOT_FOUND",
            )
        if draft.status != "OPEN":
            _fail(
                "Draft %s is %s and cannot be edited." % (reference, draft.status),
                "draft_reference",
                409,
                "FAILED_PRECONDITION",
            )
        return draft.model_copy(deep=True)

    def _bump(self, draft: DeckDraft) -> None:
        draft.revision_id = str(int(draft.revision_id) + 1)
        draft.last_edited_at = self._now_iso()

    def _slide_at(self, draft: DeckDraft, position: int) -> Slide:
        spec = self._spec(draft.case_reference, draft.brief_version)
        limit = spec.slide_count if spec is not None else 6
        if position < 1 or position > limit:
            _fail(
                "position must be between 1 and %d for brief version %d." % (limit, draft.brief_version),
                "position",
            )
        for slide in draft.slides:
            if slide.position == position:
                return slide
        _fail("Draft %s has no slide at position %d." % (draft.draft_reference, position), "position", 404, "NOT_FOUND")

    # -- reference data -----------------------------------------------------

    @tool
    def get_reference_data(self):
        """Return the closed catalogs SlideDesk accepts.

        Returns:
            Layout codes, placeholder types, the two bindable element kinds, body block kinds, withdrawal reason
            codes, verification finding codes, the valid slide position range, the required workbook sheet names
            in order and the EMU geometry constants.
        """
        return {
            "predefined_layouts": list(PREDEFINED_LAYOUTS),
            "placeholder_types": list(PLACEHOLDER_TYPES),
            "binding_element_kinds": list(BINDING_ELEMENT_KINDS),
            "body_block_kinds": list(BODY_BLOCK_KINDS),
            "withdrawal_reason_codes": list(WITHDRAWAL_REASON_CODES),
            "finding_codes": list(FINDING_CODES),
            "position_range": {"min": 1, "max": 20},
            "required_workbook_sheet_names": list(REQUIRED_SHEET_NAMES),
            "page_size_emu": {"width": 12192000, "height": 6858000},
            "emu_per_inch": 914400,
            "emu_per_point": 12700,
        }


    # -- deck spec mirror ---------------------------------------------------

    @tool
    def record_deck_spec(
        self,
        case_reference: str,
        brief_version: int,
        issued_on: str,
        slide_count: int,
        required_slides: List[Dict[str, Union[int, str, List[str]]]],
        headline_named_range_name: str,
        table_named_range_name: str,
    ):
        """Mirror the engagement manager's issued brief version into the deck requirement.

        Args:
            case_reference: Study case identifier; must be CVT-2026-07.
            brief_version: Brief version number being mirrored; 2 for the brief issued 2026-07-02.
            issued_on: Issue date of that brief version, format YYYY-MM-DD, not later than today in
                America/Los_Angeles.
            slide_count: Number of slides the client's editable handover requires; 6 for this study.
            required_slides: Ordered objects {position: 1..slide_count, content_key: uppercase token,
                title_hint: string, required_elements: array of HEADLINE_FIGURE|TABLE|TEXT}; position 4
                carries HEADLINE_FIGURE and TABLE.
            headline_named_range_name: Workbook named range holding the single headline cell slide 4 binds.
            table_named_range_name: Workbook named range holding the zone table slide 4 binds; must differ.

        Returns:
            The stored spec: case, brief version, issue date, slide count, ordered per-position requirements,
            the two named-range names, editable_required and recorded_at. Refuses invalid or locked specs.
        """
        try:
            return self._record_deck_spec(
                case_reference,
                brief_version,
                issued_on,
                slide_count,
                required_slides,
                headline_named_range_name,
                table_named_range_name,
            )
        except _Refusal as refusal:
            return refusal.payload

    def _record_deck_spec(
        self,
        case_reference,
        brief_version,
        issued_on,
        slide_count,
        required_slides,
        headline_named_range_name,
        table_named_range_name,
    ) -> dict:
        case = _check_case(case_reference)
        version = _as_int(brief_version, "brief_version")
        if version < 1:
            _fail("brief_version must be at least 1.", "brief_version")
        issued = _as_str(issued_on, "issued_on")
        try:
            parsed = date.fromisoformat(issued)
        except ValueError:
            _fail("issued_on must be a calendar date in YYYY-MM-DD format.", "issued_on")
        if parsed.isoformat() != issued:
            _fail("issued_on must be a calendar date in YYYY-MM-DD format.", "issued_on")
        today_local = self._now().astimezone(_pacific()).date()
        if parsed > today_local:
            _fail(
                "issued_on %s is later than the current local date %s." % (issued, today_local.isoformat()),
                "issued_on",
            )
        count = _as_int(slide_count, "slide_count")
        if count < 1 or count > 20:
            _fail("slide_count must be between 1 and 20.", "slide_count")
        rows = _as_list(required_slides, "required_slides")
        if len(rows) != count:
            _fail(
                "required_slides must hold exactly slide_count=%d entries, got %d." % (count, len(rows)),
                "required_slides",
            )
        parsed_slides: List[RequiredSlide] = []
        positions = []
        keys = []
        for index, raw in enumerate(rows):
            entry = _as_dict(raw, "required_slides[%d]" % index)
            for required_key in ("position", "content_key", "title_hint", "required_elements"):
                if required_key not in entry:
                    _fail(
                        "required_slides[%d] is missing %s." % (index, required_key),
                        "required_slides",
                    )
            position = _as_int(entry["position"], "required_slides[%d].position" % index)
            if position < 1 or position > count:
                _fail(
                    "required_slides[%d].position %d is outside 1..%d." % (index, position, count),
                    "required_slides",
                )
            content_key = _as_str(entry["content_key"], "required_slides[%d].content_key" % index)
            if content_key != content_key.upper() or " " in content_key:
                _fail(
                    "required_slides[%d].content_key must be an uppercase token without spaces." % index,
                    "required_slides",
                )
            title_hint = _as_str(
                entry["title_hint"], "required_slides[%d].title_hint" % index, allow_empty=True
            )
            elements_raw = _as_list(entry["required_elements"], "required_slides[%d].required_elements" % index)
            elements = []
            for element in elements_raw:
                if not isinstance(element, str) or element not in REQUIRED_ELEMENTS:
                    _fail(
                        "required_slides[%d].required_elements must be drawn from HEADLINE_FIGURE, TABLE, TEXT."
                        % index,
                        "required_slides",
                    )
                if element not in elements:
                    elements.append(element)
            positions.append(position)
            keys.append(content_key)
            parsed_slides.append(
                RequiredSlide(
                    position=position,
                    content_key=content_key,
                    title_hint=title_hint,
                    required_elements=elements,
                )
            )
        if sorted(positions) != list(range(1, count + 1)):
            missing = [p for p in range(1, count + 1) if p not in positions]
            _fail(
                "required_slides positions must be contiguous 1..%d; position %s is missing or duplicated."
                % (count, missing[0] if missing else positions[-1]),
                "required_slides",
            )
        if len(set(keys)) != len(keys):
            _fail("required_slides content_key values must be unique.", "required_slides")
        headline_name = _as_str(headline_named_range_name, "headline_named_range_name")
        table_name = _as_str(table_named_range_name, "table_named_range_name")
        if headline_name == table_name:
            _fail(
                "headline_named_range_name and table_named_range_name must differ.",
                "table_named_range_name",
            )
        spec_reference = "%s-v%d" % (case, version)
        existing = self.config.deck_specs.get(spec_reference)
        if existing is not None:
            open_draft = [
                d for d in self.config.deck_drafts.values() if d.case_reference == case and d.status == "OPEN"
            ]
            citing = [
                v
                for v in self.config.deck_versions.values()
                if v.case_reference == case and v.brief_version == version
            ]
            if open_draft or citing:
                _fail(
                    "Deck spec %s cannot be replaced while %s."
                    % (
                        spec_reference,
                        "a draft is OPEN" if open_draft else "deck version %s cites that brief" % citing[0].deck_version_reference,
                    ),
                    "brief_version",
                    409,
                    "FAILED_PRECONDITION",
                )
        spec = DeckSpec(
            spec_reference=spec_reference,
            case_reference=case,
            brief_version=version,
            issued_on=issued,
            slide_count=count,
            required_slides=sorted(parsed_slides, key=lambda s: s.position),
            headline_named_range_name=headline_name,
            table_named_range_name=table_name,
            editable_required=True,
            recorded_at=self._now_iso(),
        )
        self.config.deck_specs[spec_reference] = spec
        return _spec_payload(spec)

    @tool
    def get_deck_spec(self, case_reference: str, brief_version: int):
        """Read the mirrored deck requirement for one brief version.

        Args:
            case_reference: Study case identifier; must be CVT-2026-07.
            brief_version: Brief version whose mirrored deck requirement is read; 2 for the current brief.

        Returns:
            The stored spec with ordered per-position requirements and the two named-range names, or a
            NOT_FOUND error when no spec is mirrored for that case and brief version.
        """
        try:
            case = _check_case(case_reference)
            version = _as_int(brief_version, "brief_version")
            spec = self._spec(case, version)
            if spec is None:
                _fail(
                    "No deck spec is mirrored for case %s brief version %d." % (case, version),
                    "brief_version",
                    404,
                    "NOT_FOUND",
                )
            return _spec_payload(spec)
        except _Refusal as refusal:
            return refusal.payload

    # -- workbook version mirror -------------------------------------------

    @tool
    def record_workbook_version(
        self,
        workbook_version_reference: str,
        version_number: int,
        case_reference: str,
        sheet_names_in_order: List[str],
        named_ranges: List[Dict[str, Union[str, List[List[str]]]]],
        file_checksum: str,
        declares_currency_amounts: bool,
    ):
        """Mirror one workbook version handed over by SheetDesk with its named ranges and cell values.

        Args:
            workbook_version_reference: Identifier supplied by SheetDesk, e.g. wb-cvt-2026-07-v1.
            version_number: Sequential workbook version number; must exceed every version already recorded.
            case_reference: Study case identifier; must be CVT-2026-07.
            sheet_names_in_order: Sheet names in workbook order; must equal ["Zone Summary",
                "Q3 Frequency", "Q5 Ratings"].
            named_ranges: Objects {name, sheet_name, a1_range such as "'Zone Summary'!A1:D4", values: rows of
                rendered cell strings}; must contain the mirrored spec's headline (single cell) and table ranges.
            file_checksum: Checksum reported by SheetDesk, carried into every deck version that binds it.
            declares_currency_amounts: Must be false; this study reports counts, percentages and 1-5 means.

        Returns:
            The stored workbook version with named-range values, status CURRENT, superseded_by null and
            recorded_at; the previously CURRENT version becomes SUPERSEDED.
        """
        try:
            return self._record_workbook_version(
                workbook_version_reference,
                version_number,
                case_reference,
                sheet_names_in_order,
                named_ranges,
                file_checksum,
                declares_currency_amounts,
            )
        except _Refusal as refusal:
            return refusal.payload

    def _record_workbook_version(
        self,
        workbook_version_reference,
        version_number,
        case_reference,
        sheet_names_in_order,
        named_ranges,
        file_checksum,
        declares_currency_amounts,
    ) -> dict:
        reference = _as_str(workbook_version_reference, "workbook_version_reference")
        number = _as_int(version_number, "version_number")
        case = _check_case(case_reference)
        if number < 1:
            _fail("version_number must be at least 1.", "version_number")
        spec = self._latest_spec(case)
        if spec is None:
            _fail(
                "No deck spec is mirrored for case %s; record the deck spec before mirroring a workbook version."
                % case,
                "case_reference",
                409,
                "FAILED_PRECONDITION",
            )
        sheets = _as_list(sheet_names_in_order, "sheet_names_in_order")
        for sheet in sheets:
            if not isinstance(sheet, str):
                _fail("sheet_names_in_order must hold strings.", "sheet_names_in_order")
        if list(sheets) != REQUIRED_SHEET_NAMES:
            _fail(
                'sheet_names_in_order must be ["Zone Summary", "Q3 Frequency", "Q5 Ratings"] in that order.',
                "sheet_names_in_order",
            )
        if _as_bool(declares_currency_amounts, "declares_currency_amounts"):
            _fail(
                "This study reports counts, percentages and 1-5 rating means only; declares_currency_amounts must be false.",
                "declares_currency_amounts",
            )
        checksum = _as_str(file_checksum, "file_checksum")
        if reference in self.config.workbook_versions:
            _fail(
                "Workbook version %s is already mirrored." % reference,
                "workbook_version_reference",
                409,
                "ALREADY_EXISTS",
            )
        recorded = [
            wb for wb in self.config.workbook_versions.values() if wb.case_reference == case
        ]
        for existing in recorded:
            if existing.version_number >= number:
                _fail(
                    "version_number %d must exceed every recorded workbook version for case %s; version %d exists."
                    % (number, case, existing.version_number),
                    "version_number",
                )
        raw_ranges = _as_list(named_ranges, "named_ranges")
        parsed_ranges: List[NamedRange] = []
        seen_names = []
        for index, raw in enumerate(raw_ranges):
            entry = _as_dict(raw, "named_ranges[%d]" % index)
            for required_key in ("name", "sheet_name", "a1_range", "values"):
                if required_key not in entry:
                    _fail("named_ranges[%d] is missing %s." % (index, required_key), "named_ranges")
            name = _as_str(entry["name"], "named_ranges[%d].name" % index)
            sheet_name = _as_str(entry["sheet_name"], "named_ranges[%d].sheet_name" % index)
            if sheet_name not in REQUIRED_SHEET_NAMES:
                _fail(
                    "named_ranges[%d].sheet_name must be one of %s." % (index, REQUIRED_SHEET_NAMES),
                    "named_ranges",
                )
            a1_range = _as_str(entry["a1_range"], "named_ranges[%d].a1_range" % index)
            values_raw = _as_list(entry["values"], "named_ranges[%d].values" % index)
            rows: List[List[str]] = []
            for row_index, row in enumerate(values_raw):
                cells = _as_list(row, "named_ranges[%d].values[%d]" % (index, row_index))
                for cell in cells:
                    if not isinstance(cell, str):
                        _fail(
                            "named_ranges[%d].values must hold rendered cell strings." % index,
                            "named_ranges",
                        )
                    if _has_currency(cell):
                        _fail(
                            "named_ranges[%d].values contains a currency marker in cell %r; this study has no currency amounts."
                            % (index, cell),
                            "named_ranges",
                        )
                rows.append(list(cells))
            _rectangular(rows, "named_ranges[%d].values" % index)
            if name in seen_names:
                _fail("named_ranges names must be unique; %s repeats." % name, "named_ranges")
            seen_names.append(name)
            parsed_ranges.append(
                NamedRange(
                    name=name,
                    sheet_name=sheet_name,
                    a1_range=a1_range,
                    major_dimension="ROWS",
                    values=rows,
                )
            )
        for needed in (spec.headline_named_range_name, spec.table_named_range_name):
            if needed not in seen_names:
                _fail(
                    "named_ranges must include the spec's range %s." % needed,
                    "named_ranges",
                )
        headline = next(r for r in parsed_ranges if r.name == spec.headline_named_range_name)
        if len(headline.values) != 1 or len(headline.values[0]) != 1:
            _fail(
                "Named range %s must be a single cell; got %d row(s) of %d cell(s)."
                % (headline.name, len(headline.values), len(headline.values[0])),
                "named_ranges",
            )
        workbook = WorkbookVersion(
            workbook_version_reference=reference,
            version_number=number,
            case_reference=case,
            sheet_names_in_order=list(sheets),
            named_ranges=parsed_ranges,
            file_checksum=checksum,
            status="CURRENT",
            superseded_by=None,
            recorded_at=self._now_iso(),
        )
        for existing in recorded:
            if existing.status == "CURRENT":
                existing.status = "SUPERSEDED"
                existing.superseded_by = reference
        self.config.workbook_versions[reference] = workbook
        return _workbook_payload(workbook)

    @tool
    def list_workbook_versions(
        self,
        case_reference: str,
        status: Optional[Literal["CURRENT", "SUPERSEDED"]] = None,
    ):
        """List the workbook versions mirrored for a study case.

        Args:
            case_reference: Study case identifier; must be CVT-2026-07.
            status: Optional filter, CURRENT or SUPERSEDED; omit to list every mirrored version.

        Returns:
            The case reference and versions in descending version order, each with status, superseded_by,
            sheet order, checksum and every named range with its cell values. An unknown case returns an
            empty versions array.
        """
        try:
            case = _check_case(case_reference)
            if status is not None and status not in ("CURRENT", "SUPERSEDED"):
                _fail("status must be CURRENT or SUPERSEDED.", "status")
        except _Refusal as refusal:
            return refusal.payload
        rows = [
            wb
            for wb in self.config.workbook_versions.values()
            if wb.case_reference == case and (status is None or wb.status == status)
        ]
        rows.sort(key=lambda wb: (-wb.version_number, wb.workbook_version_reference))
        return {"case_reference": case, "versions": [_workbook_payload(wb) for wb in rows]}

    # -- result-set citations ----------------------------------------------

    @tool
    def record_result_set_citation(
        self,
        case_reference: str,
        tabulation_reference: str,
        version_number: int,
        question_code: Optional[str],
        group_label: str,
        figure_display: str,
        base_count: int,
        checksum_value: str,
    ):
        """Record one TabDesk result-set figure the deck will show, with its base count and checksum.

        Args:
            case_reference: Study case identifier; must be CVT-2026-07.
            tabulation_reference: Identifier of the TabDesk tabulation the figure came from, e.g.
                tab-cvt-2026-07-q5-zone.
            version_number: Result-set version number; must exceed the version of any CURRENT citation with
                the same tabulation, question code and group label.
            question_code: Form question the figure belongs to, Q1-Q8, or null for a grouping not tied to one
                question.
            group_label: Exact group label the figure is reported for; zone groupings use Z1, Z2 or Z3.
            figure_display: The figure exactly as the result set renders it, e.g. 3.4 or 27.4%; never currency.
            base_count: Usable responses that answered the question for this group; at least 1.
            checksum_value: Checksum of the cited result-set version.

        Returns:
            The new CURRENT citation with its generated citation_reference and recorded_at; an older citation
            for the same tabulation, question and group is marked SUPERSEDED with superseded_by set.
        """
        try:
            return self._record_result_set_citation(
                case_reference,
                tabulation_reference,
                version_number,
                question_code,
                group_label,
                figure_display,
                base_count,
                checksum_value,
            )
        except _Refusal as refusal:
            return refusal.payload

    def _record_result_set_citation(
        self,
        case_reference,
        tabulation_reference,
        version_number,
        question_code,
        group_label,
        figure_display,
        base_count,
        checksum_value,
    ) -> dict:
        case = _check_case(case_reference)
        tabulation = _as_str(tabulation_reference, "tabulation_reference")
        number = _as_int(version_number, "version_number")
        if number < 1:
            _fail("version_number must be at least 1.", "version_number")
        if question_code is not None:
            code = _as_str(question_code, "question_code")
            if code not in QUESTION_CODES:
                _fail("question_code must be Q1-Q8 or null.", "question_code")
        else:
            code = None
        label = _as_str(group_label, "group_label")
        figure = _as_str(figure_display, "figure_display")
        if _has_currency(figure):
            _fail("figure_display must not be a currency amount.", "figure_display")
        base = _as_int(base_count, "base_count")
        if base < 1:
            _fail("base_count must be at least 1.", "base_count")
        checksum = _as_str(checksum_value, "checksum_value")
        current = [
            c
            for c in self.config.result_set_citations.values()
            if c.case_reference == case
            and c.tabulation_reference == tabulation
            and c.question_code == code
            and c.group_label == label
            and c.status == "CURRENT"
        ]
        for older in current:
            if number <= older.version_number:
                _fail(
                    "version_number %d is not newer than the CURRENT citation version %d for tabulation %s, "
                    "question %s, group %s."
                    % (number, older.version_number, tabulation, code, label),
                    "version_number",
                )
        serial = len(self.config.result_set_citations) + 1
        reference = "cit-%s-%04d" % (case.lower(), serial)
        while reference in self.config.result_set_citations:
            serial += 1
            reference = "cit-%s-%04d" % (case.lower(), serial)
        citation = ResultSetCitation(
            citation_reference=reference,
            case_reference=case,
            tabulation_reference=tabulation,
            version_number=number,
            question_code=code,
            group_label=label,
            figure_display=figure,
            base_count=base,
            checksum_value=checksum,
            status="CURRENT",
            superseded_by=None,
            recorded_at=self._now_iso(),
        )
        for older in current:
            older.status = "SUPERSEDED"
            older.superseded_by = reference
        self.config.result_set_citations[reference] = citation
        return _citation_payload(citation)

    @tool
    def list_result_set_citations(
        self,
        case_reference: str,
        status: Optional[Literal["CURRENT", "SUPERSEDED"]] = None,
        question_code: Optional[str] = None,
        group_label: Optional[str] = None,
    ):
        """List recorded result-set citations with their status, base counts and checksums.

        Args:
            case_reference: Study case identifier; must be CVT-2026-07.
            status: Optional filter, CURRENT or SUPERSEDED.
            question_code: Optional filter on the form question code, Q1-Q8.
            group_label: Optional filter on the exact group label, for example Z2.

        Returns:
            The case reference and matching citations in recorded order, each with rendered figure,
            base_count, checksum and supersession links; filters matching nothing return an empty array.
        """
        try:
            case = _check_case(case_reference)
            if status is not None and status not in ("CURRENT", "SUPERSEDED"):
                _fail("status must be CURRENT or SUPERSEDED.", "status")
            code = None
            if question_code is not None:
                code = _as_str(question_code, "question_code")
                if code not in QUESTION_CODES:
                    _fail("question_code must be Q1-Q8.", "question_code")
            label = None
            if group_label is not None:
                label = _as_str(group_label, "group_label")
        except _Refusal as refusal:
            return refusal.payload
        rows = [
            c
            for c in self.config.result_set_citations.values()
            if c.case_reference == case
            and (status is None or c.status == status)
            and (code is None or c.question_code == code)
            and (label is None or c.group_label == label)
        ]
        rows.sort(key=lambda c: c.citation_reference)
        return {"case_reference": case, "citations": [_citation_payload(c) for c in rows]}

    # -- drafts -------------------------------------------------------------

    def _workbook(self, reference: str, case: str) -> WorkbookVersion:
        workbook = self.config.workbook_versions.get(reference)
        if workbook is None or workbook.case_reference != case:
            _fail(
                "No mirrored workbook version %s for case %s." % (reference, case),
                "workbook_version_reference",
                404,
                "NOT_FOUND",
            )
        return workbook

    @staticmethod
    def _find_range(workbook: WorkbookVersion, name: str) -> Optional[NamedRange]:
        for named_range in workbook.named_ranges:
            if named_range.name == name:
                return named_range
        return None

    @tool
    def create_deck_draft(
        self,
        case_reference: str,
        brief_version: int,
        workbook_version_reference: str,
        based_on_deck_version_reference: Optional[str] = None,
    ):
        """Open the single working draft for the next deck version number.

        Args:
            case_reference: Study case identifier; must be CVT-2026-07.
            brief_version: Brief version whose mirrored deck spec governs the draft; 2 for the current brief.
            workbook_version_reference: The one workbook version this draft binds; must be mirrored and
                currently CURRENT, for example wb-cvt-2026-07-v1.
            based_on_deck_version_reference: Optional saved deck version of this case to seed titles, headline,
                body blocks and tables from; its bindings are re-read from the newly given workbook version.
                Omit to start an empty deck.

        Returns:
            The OPEN draft with draft_reference, target_version_number, bound workbook version, revision_id and
            one pre-created slide per spec position; it refuses while another draft is OPEN or the spec is
            missing.
        """
        try:
            return self._create_deck_draft(
                case_reference, brief_version, workbook_version_reference, based_on_deck_version_reference
            )
        except _Refusal as refusal:
            return refusal.payload

    def _create_deck_draft(
        self, case_reference, brief_version, workbook_version_reference, based_on_deck_version_reference
    ) -> dict:
        case = _check_case(case_reference)
        version = _as_int(brief_version, "brief_version")
        spec = self._spec(case, version)
        if spec is None:
            _fail(
                "No deck spec is mirrored for case %s brief version %d." % (case, version),
                "brief_version",
                404,
                "NOT_FOUND",
            )
        workbook_reference = _as_str(workbook_version_reference, "workbook_version_reference")
        workbook = self._workbook(workbook_reference, case)
        if workbook.status != "CURRENT":
            _fail(
                "Workbook version %s is %s; a draft may only bind the CURRENT workbook version."
                % (workbook_reference, workbook.status),
                "workbook_version_reference",
                409,
                "FAILED_PRECONDITION",
            )
        for existing in self.config.deck_drafts.values():
            if existing.case_reference == case and existing.status == "OPEN":
                _fail(
                    "Draft %s is already OPEN for case %s." % (existing.draft_reference, case),
                    "case_reference",
                    409,
                    "FAILED_PRECONDITION",
                )
        base_version: Optional[DeckVersion] = None
        if based_on_deck_version_reference is not None:
            base_reference = _as_str(based_on_deck_version_reference, "based_on_deck_version_reference")
            base_version = self.config.deck_versions.get(base_reference)
            if base_version is None or base_version.case_reference != case:
                _fail(
                    "No saved deck version %s for case %s." % (base_reference, case),
                    "based_on_deck_version_reference",
                    404,
                    "NOT_FOUND",
                )
            if base_version.brief_version != version:
                _fail(
                    "Deck version %s satisfies brief version %d, not %d."
                    % (base_reference, base_version.brief_version, version),
                    "based_on_deck_version_reference",
                )
        versions = self._versions_for_case(case)
        target = (max(v.version_number for v in versions) + 1) if versions else 1
        slides: List[Slide] = []
        for requirement in sorted(spec.required_slides, key=lambda s: s.position):
            layout = "TITLE"
            if "HEADLINE_FIGURE" in requirement.required_elements and "TABLE" in requirement.required_elements:
                layout = "TITLE_ONLY"
            elif "TABLE" in requirement.required_elements or requirement.required_elements:
                layout = "TITLE_AND_BODY"
            slide = Slide(
                position=requirement.position,
                slide_object_id="slide_%02d" % requirement.position,
                content_key=requirement.content_key,
                layout=layout,
                title_text="",
                headline_text=None,
                body_blocks=[],
                table=None,
                bindings=[],
                editable=True,
            )
            if base_version is not None:
                source = next(
                    (s for s in base_version.slides if s.position == requirement.position), None
                )
                if source is not None:
                    slide.title_text = source.title_text
                    slide.body_blocks = [b.model_copy(deep=True) for b in source.body_blocks]
                    slide.table = source.table.model_copy(deep=True) if source.table is not None else None
                    slide.headline_text = None
                    rebound: List[SlideBinding] = []
                    for binding in source.bindings:
                        named_range = self._find_range(workbook, binding.named_range_name)
                        if named_range is None:
                            continue
                        rebound.append(
                            SlideBinding(
                                element=binding.element,
                                workbook_version_reference=workbook_reference,
                                named_range_name=named_range.name,
                                named_range_a1=named_range.a1_range,
                                citation_references=list(binding.citation_references),
                                values=[list(r) for r in named_range.values],
                            )
                        )
                        if binding.element == "HEADLINE_FIGURE":
                            slide.headline_text = named_range.values[0][0]
                        elif binding.element == "TABLE":
                            slide.table = SlideTable(
                                object_id="tbl_%02d" % requirement.position,
                                rows=len(named_range.values),
                                columns=len(named_range.values[0]),
                                cells=[list(r) for r in named_range.values],
                            )
                    slide.bindings = rebound
            slides.append(slide)
        serial = len(self.config.deck_drafts) + 1
        reference = "deck-%s-draft-%d" % (case.lower(), serial)
        while reference in self.config.deck_drafts:
            serial += 1
            reference = "deck-%s-draft-%d" % (case.lower(), serial)
        stamp = self._now_iso()
        draft = DeckDraft(
            draft_reference=reference,
            case_reference=case,
            brief_version=version,
            target_version_number=target,
            bound_workbook_version_reference=workbook_reference,
            revision_id="1",
            slides=slides,
            status="OPEN",
            created_at=stamp,
            last_edited_at=stamp,
        )
        self.config.deck_drafts[reference] = draft
        return _draft_payload(draft)

    @tool
    def get_deck_draft(self, case_reference: str, draft_reference: str):
        """Read one draft in full, including every slide, table cell, binding and revision.

        Args:
            case_reference: Study case identifier; must be CVT-2026-07.
            draft_reference: Draft identifier returned by create_deck_draft.

        Returns:
            The draft with status, target_version_number, bound workbook version, revision_id and all slides
            with tables and bindings; readable after discard or save, or a NOT_FOUND error for an unknown draft.
        """
        try:
            case = _check_case(case_reference)
            reference = _as_str(draft_reference, "draft_reference")
            draft = self.config.deck_drafts.get(reference)
            if draft is None or draft.case_reference != case:
                _fail(
                    "No draft %s for case %s." % (reference, case),
                    "draft_reference",
                    404,
                    "NOT_FOUND",
                )
            return _draft_payload(draft)
        except _Refusal as refusal:
            return refusal.payload
    # -- in-place slide edits ----------------------------------------------

    @tool
    def set_slide_title(
        self, case_reference: str, draft_reference: str, position: int, title_text: str
    ):
        """Write or replace the native editable title of one positioned slide.

        Args:
            case_reference: Study case identifier; must be CVT-2026-07.
            draft_reference: Open draft identifier returned by create_deck_draft.
            position: 1-based slide position within the spec's range; 4 is the zone results slide.
            title_text: New title text; must be non-empty after trimming.

        Returns:
            draft_reference, the new revision_id, last_edited_at and the affected slide's position, object id,
            content key, title_text and editable flag. Currency markers are stored but block saving.
        """
        try:
            case = _check_case(case_reference)
            draft = self._open_draft(case, draft_reference)
            spot = _as_int(position, "position")
            text = _as_str(title_text, "title_text")
            slide = self._slide_at(draft, spot)
            slide.title_text = text
            self._bump(draft)
            self.config.deck_drafts[draft.draft_reference] = draft
            return {
                "draft_reference": draft.draft_reference,
                "revision_id": draft.revision_id,
                "last_edited_at": draft.last_edited_at,
                "slide": {
                    "position": slide.position,
                    "slide_object_id": slide.slide_object_id,
                    "content_key": slide.content_key,
                    "title_text": slide.title_text,
                    "editable": slide.editable,
                },
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def set_slide_body(
        self,
        case_reference: str,
        draft_reference: str,
        position: int,
        body_blocks: List[Dict[str, str]],
    ):
        """Replace the ordered native text and bullet blocks of one positioned slide.

        Args:
            case_reference: Study case identifier; must be CVT-2026-07.
            draft_reference: Open draft identifier returned by create_deck_draft.
            position: 1-based slide position within the spec's range.
            body_blocks: Ordered objects {kind: TEXT|BULLET, text: non-empty string}; replaces the existing
                body wholesale, and an empty array clears it.

        Returns:
            draft_reference, the new revision_id, last_edited_at and the affected slide's position, object id,
            content key, body_blocks and editable flag. Clearing a required body blocks saving.
        """
        try:
            case = _check_case(case_reference)
            draft = self._open_draft(case, draft_reference)
            spot = _as_int(position, "position")
            raw_blocks = _as_list(body_blocks, "body_blocks")
            blocks: List[BodyBlock] = []
            for index, raw in enumerate(raw_blocks):
                entry = _as_dict(raw, "body_blocks[%d]" % index)
                if "kind" not in entry or "text" not in entry:
                    _fail("body_blocks[%d] needs kind and text." % index, "body_blocks")
                kind = entry["kind"]
                if not isinstance(kind, str) or kind not in BODY_BLOCK_KINDS:
                    _fail("body_blocks[%d].kind must be TEXT or BULLET." % index, "body_blocks")
                text = _as_str(entry["text"], "body_blocks[%d].text" % index)
                blocks.append(BodyBlock(kind=kind, text=text))
            slide = self._slide_at(draft, spot)
            slide.body_blocks = blocks
            self._bump(draft)
            self.config.deck_drafts[draft.draft_reference] = draft
            return {
                "draft_reference": draft.draft_reference,
                "revision_id": draft.revision_id,
                "last_edited_at": draft.last_edited_at,
                "slide": {
                    "position": slide.position,
                    "slide_object_id": slide.slide_object_id,
                    "content_key": slide.content_key,
                    "body_blocks": [{"kind": b.kind, "text": b.text} for b in slide.body_blocks],
                    "editable": slide.editable,
                },
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def set_slide_table(
        self,
        case_reference: str,
        draft_reference: str,
        position: int,
        rows: int,
        columns: int,
        cells: List[List[str]],
    ):
        """Create or rewrite the native editable table on one positioned slide.

        Args:
            case_reference: Study case identifier; must be CVT-2026-07.
            draft_reference: Open draft identifier returned by create_deck_draft.
            position: 1-based slide position within the spec's range.
            rows: Table row count including the header row; at least 2.
            columns: Table column count; at least 2.
            cells: Array of `rows` arrays of `columns` strings; row 0 is the header row; indices are 0-based.

        Returns:
            draft_reference, the new revision_id, last_edited_at and the affected slide's table object id,
            dimensions and cells. Any TABLE binding on that position is cleared until it is re-bound.
        """
        try:
            case = _check_case(case_reference)
            draft = self._open_draft(case, draft_reference)
            spot = _as_int(position, "position")
            row_count = _as_int(rows, "rows")
            column_count = _as_int(columns, "columns")
            if row_count < 2:
                _fail("rows must be at least 2, including the header row.", "rows")
            if column_count < 2:
                _fail("columns must be at least 2.", "columns")
            raw_cells = _as_list(cells, "cells")
            if len(raw_cells) != row_count:
                _fail(
                    "cells must have exactly rows=%d rows, got %d." % (row_count, len(raw_cells)), "cells"
                )
            grid: List[List[str]] = []
            for row_index, raw_row in enumerate(raw_cells):
                row_cells = _as_list(raw_row, "cells[%d]" % row_index)
                if len(row_cells) != column_count:
                    _fail(
                        "cells must have exactly rows=%d rows and columns=%d columns; row %d has %d cells."
                        % (row_count, column_count, row_index, len(row_cells)),
                        "cells",
                    )
                for cell in row_cells:
                    if not isinstance(cell, str):
                        _fail("cells[%d] must hold strings." % row_index, "cells")
                grid.append(list(row_cells))
            slide = self._slide_at(draft, spot)
            slide.table = SlideTable(
                object_id="tbl_%02d" % spot,
                rows=row_count,
                columns=column_count,
                cells=grid,
            )
            slide.bindings = [b for b in slide.bindings if b.element != "TABLE"]
            self._bump(draft)
            self.config.deck_drafts[draft.draft_reference] = draft
            return {
                "draft_reference": draft.draft_reference,
                "revision_id": draft.revision_id,
                "last_edited_at": draft.last_edited_at,
                "slide": {
                    "position": slide.position,
                    "slide_object_id": slide.slide_object_id,
                    "content_key": slide.content_key,
                    "table": _table_payload(slide.table),
                    "bindings": [_binding_payload(b) for b in slide.bindings],
                    "editable": slide.editable,
                },
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def update_table_cell(
        self,
        case_reference: str,
        draft_reference: str,
        position: int,
        row_index: int,
        column_index: int,
        text: str,
    ):
        """Edit one cell of a slide's native table in place.

        Args:
            case_reference: Study case identifier; must be CVT-2026-07.
            draft_reference: Open draft identifier returned by create_deck_draft.
            position: 1-based slide position whose table is edited.
            row_index: 0-based row index inside the table; 0 is the header row.
            column_index: 0-based column index inside the table.
            text: New cell text; may be empty to blank the cell.

        Returns:
            draft_reference, the new revision_id, last_edited_at and the updated table with its cells and
            remaining bindings. Editing a bound table clears its TABLE binding until it is re-bound.
        """
        try:
            case = _check_case(case_reference)
            draft = self._open_draft(case, draft_reference)
            spot = _as_int(position, "position")
            row_index = _as_int(row_index, "row_index")
            column_index = _as_int(column_index, "column_index")
            cell_text = _as_str(text, "text", allow_empty=True)
            slide = self._slide_at(draft, spot)
            if slide.table is None:
                _fail(
                    "Slide %d carries no table; use set_slide_table first." % spot,
                    "position",
                    409,
                    "FAILED_PRECONDITION",
                )
            table = slide.table
            if row_index < 0 or row_index >= table.rows:
                _fail(
                    "row_index %d is outside the table on slide %d, which has %d rows."
                    % (row_index, spot, table.rows),
                    "row_index",
                )
            if column_index < 0 or column_index >= table.columns:
                _fail(
                    "column_index %d is outside the table on slide %d, which has %d columns."
                    % (column_index, spot, table.columns),
                    "column_index",
                )
            table.cells[row_index][column_index] = cell_text
            slide.bindings = [b for b in slide.bindings if b.element != "TABLE"]
            self._bump(draft)
            self.config.deck_drafts[draft.draft_reference] = draft
            return {
                "draft_reference": draft.draft_reference,
                "revision_id": draft.revision_id,
                "last_edited_at": draft.last_edited_at,
                "slide": {
                    "position": slide.position,
                    "slide_object_id": slide.slide_object_id,
                    "table": _table_payload(slide.table),
                    "bindings": [_binding_payload(b) for b in slide.bindings],
                    "editable": slide.editable,
                },
            }
        except _Refusal as refusal:
            return refusal.payload
    # -- bindings -----------------------------------------------------------

    @tool
    def bind_slide_element(
        self,
        case_reference: str,
        draft_reference: str,
        position: int,
        element: Literal["HEADLINE_FIGURE", "TABLE"],
        workbook_version_reference: str,
        named_range_name: str,
        citation_references: List[str],
    ):
        """Bind a slide's headline figure or zone table to a named range of the draft's workbook version.

        Args:
            case_reference: Study case identifier; must be CVT-2026-07.
            draft_reference: Open draft identifier returned by create_deck_draft.
            position: 1-based slide position carrying the element; 4 for this study's zone results.
            element: HEADLINE_FIGURE or TABLE.
            workbook_version_reference: Mirrored workbook version holding the range; must equal the draft's
                bound workbook version and be CURRENT.
            named_range_name: Named range as declared by that workbook version; the spec's headline range for
                HEADLINE_FIGURE and its table range for TABLE.
            citation_references: CURRENT citation references, from record_result_set_citation or
                list_result_set_citations, sourcing the bound figure; at least one is required and each must
                source the bound range: a HEADLINE_FIGURE citation's figure_display must equal the bound cell,
                and a TABLE citation must be grouped by a Z1, Z2 or Z3 row of the range, carry the question code
                the range reports in its "Mean Qn rating" column, render that row's mean cell and carry that
                row's "Base (answered Qn)" count as its base_count.

        Returns:
            draft_reference, the new revision_id, last_edited_at and the affected slide with the copied
            headline or table values and all bindings. Values are copied, never recomputed.
        """
        try:
            case = _check_case(case_reference)
            draft = self._open_draft(case, draft_reference)
            spot = _as_int(position, "position")
            if element not in BINDING_ELEMENT_KINDS:
                _fail("element must be HEADLINE_FIGURE or TABLE.", "element")
            workbook_reference = _as_str(workbook_version_reference, "workbook_version_reference")
            if workbook_reference != draft.bound_workbook_version_reference:
                _fail(
                    "workbook_version_reference %s is not the draft's bound workbook version %s."
                    % (workbook_reference, draft.bound_workbook_version_reference),
                    "workbook_version_reference",
                )
            workbook = self._workbook(workbook_reference, case)
            if workbook.status != "CURRENT":
                _fail(
                    "Workbook version %s is %s; only a CURRENT workbook version can be bound."
                    % (workbook_reference, workbook.status),
                    "workbook_version_reference",
                    409,
                    "FAILED_PRECONDITION",
                )
            spec = self._spec(case, draft.brief_version)
            range_name = _as_str(named_range_name, "named_range_name")
            expected = (
                spec.headline_named_range_name if element == "HEADLINE_FIGURE" else spec.table_named_range_name
            )
            if range_name != expected:
                _fail(
                    "The spec requires named range %s for element %s on brief version %d."
                    % (expected, element, draft.brief_version),
                    "named_range_name",
                )
            named_range = self._find_range(workbook, range_name)
            if named_range is None:
                _fail(
                    "Named range %s does not exist in workbook version %s." % (range_name, workbook_reference),
                    "named_range_name",
                    409,
                    "FAILED_PRECONDITION",
                )
            raw_citations = _as_list(citation_references, "citation_references")
            if not raw_citations:
                _fail("citation_references must name at least one CURRENT citation.", "citation_references")
            citations: List[str] = []
            for index, raw in enumerate(raw_citations):
                reference = _as_str(raw, "citation_references[%d]" % index)
                citation = self.config.result_set_citations.get(reference)
                if citation is None or citation.case_reference != case:
                    _fail(
                        "No citation %s for case %s." % (reference, case),
                        "citation_references",
                        404,
                        "NOT_FOUND",
                    )
                if citation.status != "CURRENT":
                    _fail(
                        "Citation %s is %s and cannot be newly cited." % (reference, citation.status),
                        "citation_references",
                        409,
                        "FAILED_PRECONDITION",
                    )
                if reference not in citations:
                    citations.append(reference)
            values = [list(row) for row in named_range.values]
            if element == "HEADLINE_FIGURE":
                if len(values) != 1 or len(values[0]) != 1:
                    _fail(
                        "Named range %s must be a single cell for a HEADLINE_FIGURE binding." % range_name,
                        "named_range_name",
                    )
            else:
                zone_rows = {row[0] for row in values[1:] if row}
                for zone in ZONE_CODES:
                    if zone not in zone_rows:
                        _fail(
                            "Named range %s must carry one row each for Z1, Z2 and Z3; %s is missing."
                            % (range_name, zone),
                            "named_range_name",
                        )
            for reference in citations:
                problem = _citation_problem(self.config.result_set_citations[reference], element, values)
                if problem is not None:
                    _fail(problem, "citation_references")
            slide = self._slide_at(draft, spot)
            if element == "HEADLINE_FIGURE":
                slide.headline_text = values[0][0]
            else:
                slide.table = SlideTable(
                    object_id="tbl_%02d" % spot,
                    rows=len(values),
                    columns=len(values[0]),
                    cells=values,
                )
            binding = SlideBinding(
                element=element,
                workbook_version_reference=workbook_reference,
                named_range_name=named_range.name,
                named_range_a1=named_range.a1_range,
                citation_references=citations,
                values=values,
            )
            slide.bindings = [b for b in slide.bindings if b.element != element] + [binding]
            slide.bindings.sort(key=lambda b: 0 if b.element == "HEADLINE_FIGURE" else 1)
            self._bump(draft)
            self.config.deck_drafts[draft.draft_reference] = draft
            return {
                "draft_reference": draft.draft_reference,
                "revision_id": draft.revision_id,
                "last_edited_at": draft.last_edited_at,
                "slide": {
                    "position": slide.position,
                    "slide_object_id": slide.slide_object_id,
                    "content_key": slide.content_key,
                    "headline_text": slide.headline_text,
                    "table": _table_payload(slide.table),
                    "bindings": [_binding_payload(b) for b in slide.bindings],
                    "editable": slide.editable,
                },
            }
        except _Refusal as refusal:
            return refusal.payload

    # -- verification -------------------------------------------------------

    def _evaluate(self, draft: DeckDraft) -> dict:
        findings: List[dict] = []

        def add(code: str, position: Optional[int], detail: str) -> None:
            findings.append(
                {"code": code, "severity": "BLOCKING", "position": position, "detail": detail}
            )

        spec = self._spec(draft.case_reference, draft.brief_version)
        workbook = self.config.workbook_versions.get(draft.bound_workbook_version_reference)
        positions = sorted(s.position for s in draft.slides)
        editable_positions = [s.position for s in sorted(draft.slides, key=lambda s: s.position) if s.editable]
        if spec is None:
            add("CONTENT_KEY_MISMATCH", None, "No deck spec is mirrored for brief version %d." % draft.brief_version)
            return {
                "passed": False,
                "blocking_count": 1,
                "warning_count": 0,
                "findings": findings,
                "editable_positions": editable_positions,
            }
        if positions != list(range(1, spec.slide_count + 1)):
            add(
                "SLIDE_COUNT_MISMATCH",
                None,
                "The deck has positions %s but brief version %d requires %d slides at 1..%d."
                % (positions, spec.brief_version, spec.slide_count, spec.slide_count),
            )
        if workbook is None:
            add(
                "BOUND_WORKBOOK_SUPERSEDED",
                None,
                "The draft's bound workbook version %s is not mirrored." % draft.bound_workbook_version_reference,
            )
        elif workbook.status != "CURRENT":
            add(
                "BOUND_WORKBOOK_SUPERSEDED",
                None,
                "The draft binds workbook version %s, which is %s."
                % (workbook.workbook_version_reference, workbook.status),
            )
        requirements = {r.position: r for r in spec.required_slides}
        range_position = _range_position(spec)
        for slide in sorted(draft.slides, key=lambda s: s.position):
            requirement = requirements.get(slide.position)
            if requirement is not None and requirement.content_key != slide.content_key:
                add(
                    "CONTENT_KEY_MISMATCH",
                    slide.position,
                    "Position %d carries content key %s but the spec requires %s."
                    % (slide.position, slide.content_key, requirement.content_key),
                )
            if not slide.title_text.strip():
                add("TITLE_MISSING", slide.position, "Position %d has no title text." % slide.position)
            present = _elements_present(slide)
            for element in (requirement.required_elements if requirement else []):
                if element not in present:
                    add(
                        "REQUIRED_ELEMENT_MISSING",
                        slide.position,
                        "Position %d must carry %s." % (slide.position, element),
                    )
            bound_elements = {b.element: b for b in slide.bindings}
            for element in (requirement.required_elements if requirement else []):
                if element not in BINDING_ELEMENT_KINDS:
                    continue
                if element == "TABLE" and slide.position != range_position and element not in bound_elements:
                    # Away from the zone-results position a native editable table satisfies TABLE.
                    continue
                expected_name = (
                    spec.headline_named_range_name if element == "HEADLINE_FIGURE" else spec.table_named_range_name
                )
                binding = bound_elements.get(element)
                if binding is None:
                    add(
                        "MISSING_BINDING",
                        slide.position,
                        "%s element on position %d is not bound to named range %s."
                        % (element, slide.position, expected_name),
                    )
                    continue
                if binding.named_range_name != expected_name:
                    add(
                        "MISSING_BINDING",
                        slide.position,
                        "%s on position %d binds %s but the spec requires %s."
                        % (element, slide.position, binding.named_range_name, expected_name),
                    )
                if binding.workbook_version_reference != draft.bound_workbook_version_reference:
                    add(
                        "MISSING_BINDING",
                        slide.position,
                        "%s on position %d binds workbook version %s, not the draft's %s."
                        % (
                            element,
                            slide.position,
                            binding.workbook_version_reference,
                            draft.bound_workbook_version_reference,
                        ),
                    )
                named_range = self._find_range(workbook, binding.named_range_name) if workbook else None
                if workbook is not None and named_range is None:
                    add(
                        "BINDING_RANGE_NOT_FOUND",
                        slide.position,
                        "Named range %s does not exist in workbook version %s."
                        % (binding.named_range_name, workbook.workbook_version_reference),
                    )
                elif named_range is not None:
                    if [list(r) for r in binding.values] != [list(r) for r in named_range.values]:
                        add(
                            "HEADLINE_VALUE_MISMATCH" if element == "HEADLINE_FIGURE" else "TABLE_VALUE_MISMATCH",
                            slide.position,
                            "The %s binding on position %d no longer equals named range %s of workbook version %s."
                            % (element, slide.position, named_range.name, workbook.workbook_version_reference),
                        )
                if not binding.citation_references:
                    add(
                        "FIGURE_WITHOUT_BASE",
                        slide.position,
                        "The %s binding on position %d names no result-set citation, so no base count travels with it."
                        % (element, slide.position),
                    )
                for reference in binding.citation_references:
                    citation = self.config.result_set_citations.get(reference)
                    if citation is None:
                        add(
                            "CITATION_NOT_CURRENT",
                            slide.position,
                            "Citation %s on position %d is not recorded." % (reference, slide.position),
                        )
                    elif citation.status != "CURRENT":
                        add(
                            "CITATION_NOT_CURRENT",
                            slide.position,
                            "Citation %s on position %d is %s."
                            % (reference, slide.position, citation.status),
                        )
                    elif citation.base_count < 1:
                        add(
                            "FIGURE_WITHOUT_BASE",
                            slide.position,
                            "Citation %s on position %d carries no base count." % (reference, slide.position),
                        )
                    else:
                        problem = _citation_problem(
                            citation,
                            element,
                            named_range.values if named_range is not None else binding.values,
                        )
                        if problem is not None:
                            add("FIGURE_WITHOUT_BASE", slide.position, problem)
            if slide.table is not None and bound_elements.get("TABLE") is not None:
                zone_rows = {row[0] for row in slide.table.cells[1:] if row}
                for zone in ZONE_CODES:
                    if zone not in zone_rows:
                        add(
                            "ZONE_ROW_MISSING",
                            slide.position,
                            "The bound zone table on position %d has no %s row." % (slide.position, zone),
                        )
            texts = [slide.title_text, slide.headline_text or ""]
            texts.extend(b.text for b in slide.body_blocks)
            if slide.table is not None:
                for row in slide.table.cells:
                    texts.extend(row)
            for text in texts:
                if _has_currency(text):
                    add(
                        "CURRENCY_PRESENT",
                        slide.position,
                        "Position %d contains a currency marker in %r." % (slide.position, text),
                    )
        blocking = len(findings)
        return {
            "passed": blocking == 0,
            "blocking_count": blocking,
            "warning_count": 0,
            "findings": findings,
            "editable_positions": editable_positions,
        }

    @tool
    def verify_deck(self, case_reference: str, draft_reference: str):
        """Dry-run the handover checks on the open draft without changing any state.

        Each binding's citations must still be CURRENT and must source the bound range: a headline citation's
        figure_display must equal the bound cell, and a zone-table citation must be grouped by one of the Z1, Z2
        or Z3 rows, carry the question code of the range's "Mean Qn rating" column, equal that row's mean cell
        and carry that row's "Base (answered Qn)" count. TABLE is satisfied by a native editable table on
        positions other than the one owning the spec's named ranges.

        Args:
            case_reference: Study case identifier; must be CVT-2026-07.
            draft_reference: Open draft identifier returned by create_deck_draft.

        Returns:
            draft_reference, passed, blocking_count, warning_count, coded findings (each with code, severity,
            position and detail), editable_positions and the workbook version checked against.
        """
        try:
            case = _check_case(case_reference)
            draft = self._open_draft(case, draft_reference)
            result = self._evaluate(draft)
            result["draft_reference"] = draft.draft_reference
            result["checked_against_workbook_version_reference"] = draft.bound_workbook_version_reference
            return result
        except _Refusal as refusal:
            return refusal.payload
    # -- saving and versions ------------------------------------------------

    @tool
    def save_deck_version(
        self, case_reference: str, draft_reference: str, revision_id: str
    ):
        """Freeze the verified open draft into the next numbered immutable deck version.

        Args:
            case_reference: Study case identifier; must be CVT-2026-07.
            draft_reference: Open draft identifier returned by create_deck_draft.
            revision_id: The draft revision the caller built against, as returned by the last edit or
                get_deck_draft; a mismatch refuses the save.

        Returns:
            The saved version: deck_version_reference, version_number, slide_count, per-position declarations,
            bound workbook version and checksum, result-set citations, binding_check, changed_positions and
            supersession links. Blocking findings or a superseded workbook refuse the save.
        """
        try:
            case = _check_case(case_reference)
            draft = self._open_draft(case, draft_reference)
            presented = _as_str(revision_id, "revision_id")
            if presented != draft.revision_id:
                _fail(
                    "revision_id %s does not match the draft's current revision %s; re-read the draft and retry."
                    % (presented, draft.revision_id),
                    "revision_id",
                    409,
                    "FAILED_PRECONDITION",
                )
            workbook = self._workbook(draft.bound_workbook_version_reference, case)
            if workbook.status != "CURRENT":
                _fail(
                    "Workbook version %s is %s; re-read the CURRENT workbook version and re-bind before saving."
                    % (workbook.workbook_version_reference, workbook.status),
                    "draft_reference",
                    409,
                    "FAILED_PRECONDITION",
                )
            evaluation = self._evaluate(draft)
            if not evaluation["passed"]:
                _fail(
                    "The draft has %d blocking finding(s); fix them before saving. First: %s"
                    % (evaluation["blocking_count"], evaluation["findings"][0]["detail"]),
                    "draft_reference",
                    409,
                    "FAILED_PRECONDITION",
                )
            versions = self._versions_for_case(case)
            previous = None
            for version in versions:
                if version.status == "CURRENT":
                    previous = version
            target = (max(v.version_number for v in versions) + 1) if versions else 1
            if target != draft.target_version_number:
                _fail(
                    "Draft %s targets version %d but the next free version number is %d."
                    % (draft.draft_reference, draft.target_version_number, target),
                    "draft_reference",
                    409,
                    "FAILED_PRECONDITION",
                )
            previous_slides = {}
            if previous is not None:
                previous_slides = {s.position: s for s in previous.slides}
            changed: List[int] = []
            for slide in sorted(draft.slides, key=lambda s: s.position):
                if previous is None:
                    changed.append(slide.position)
                    continue
                old = previous_slides.get(slide.position)
                comparable = (
                    slide.content_key,
                    slide.title_text,
                    slide.headline_text,
                    [(b.kind, b.text) for b in slide.body_blocks],
                    None if slide.table is None else [list(r) for r in slide.table.cells],
                    [(b.element, b.named_range_name, [list(r) for r in b.values]) for b in slide.bindings],
                )
                baseline = None
                if old is not None:
                    baseline = (
                        old.content_key,
                        old.title_text,
                        old.headline_text,
                        [(b.kind, b.text) for b in old.body_blocks],
                        None if old.table is None else [list(r) for r in old.table.cells],
                        [(b.element, b.named_range_name, [list(r) for r in b.values]) for b in old.bindings],
                    )
                if comparable != baseline:
                    changed.append(slide.position)
            citation_refs: List[str] = []
            for slide in draft.slides:
                for binding in slide.bindings:
                    for reference in binding.citation_references:
                        if reference not in citation_refs:
                            citation_refs.append(reference)
            citation_refs.sort()
            citations = [self.config.result_set_citations[r] for r in citation_refs]
            reference = "deck-%s-v%d" % (case.lower(), target)
            stamp = self._now()
            version = DeckVersion(
                deck_version_reference=reference,
                version_number=target,
                case_reference=case,
                brief_version=draft.brief_version,
                slide_count=len(draft.slides),
                slides=[s.model_copy(deep=True) for s in sorted(draft.slides, key=lambda s: s.position)],
                bound_workbook_version_reference=workbook.workbook_version_reference,
                bound_workbook_file_checksum=workbook.file_checksum,
                result_set_citations=[c.model_copy(deep=True) for c in citations],
                declares_currency_amounts=False,
                binding_check=BindingCheck(
                    passed=True,
                    blocking_count=0,
                    warning_count=evaluation["warning_count"],
                    findings=[],
                ),
                changed_positions=changed,
                supersedes_deck_version_reference=previous.deck_version_reference if previous else None,
                superseded_by_deck_version_reference=None,
                status="CURRENT",
                withdrawal_reason_code=None,
                cited_by_deliverables=[],
                saved_at=_utc_stamp(stamp),
                saved_at_local=_local_stamp(stamp),
            )
            if previous is not None:
                previous.status = "SUPERSEDED"
                previous.superseded_by_deck_version_reference = reference
            draft.status = "SAVED"
            self.config.deck_drafts[draft.draft_reference] = draft
            self.config.deck_versions[reference] = version
            return _version_payload(version)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_deck_versions(
        self,
        case_reference: str,
        status: Optional[Literal["CURRENT", "SUPERSEDED", "WITHDRAWN"]] = None,
        workbook_version_reference: Optional[str] = None,
    ):
        """List saved deck versions for a study case with status and supersession links.

        Args:
            case_reference: Study case identifier; must be CVT-2026-07.
            status: Optional filter, CURRENT, SUPERSEDED or WITHDRAWN.
            workbook_version_reference: Optional filter returning only versions bound to that workbook version.

        Returns:
            The case reference and versions in ascending version order, each with slide_count, bound workbook
            version, status, supersession links, withdrawal reason, editable positions, deliverable citations
            and saved instants; filters matching nothing return an empty versions array.
        """
        try:
            case = _check_case(case_reference)
            if status is not None and status not in ("CURRENT", "SUPERSEDED", "WITHDRAWN"):
                _fail("status must be CURRENT, SUPERSEDED or WITHDRAWN.", "status")
            workbook_filter = None
            if workbook_version_reference is not None:
                workbook_filter = _as_str(workbook_version_reference, "workbook_version_reference")
        except _Refusal as refusal:
            return refusal.payload
        rows = [
            v
            for v in self._versions_for_case(case)
            if (status is None or v.status == status)
            and (workbook_filter is None or v.bound_workbook_version_reference == workbook_filter)
        ]
        return {"case_reference": case, "versions": [_version_summary(v) for v in rows]}

    @tool
    def get_deck_version(self, case_reference: str, deck_version_reference: str):
        """Read one exact saved deck version, including a superseded or withdrawn one.

        Args:
            case_reference: Study case identifier; must be CVT-2026-07.
            deck_version_reference: Saved deck version identifier, e.g. deck-cvt-2026-07-v1.

        Returns:
            The full version record: per-position slides with titles, headline, tables, elements and bindings
            with named range, A1 range and value snapshot, bound workbook version and checksum, result-set
            citations, binding check, changed_positions, status and supersession links.
        """
        try:
            case = _check_case(case_reference)
            reference = _as_str(deck_version_reference, "deck_version_reference")
            version = self.config.deck_versions.get(reference)
            if version is None or version.case_reference != case:
                _fail(
                    "No deck version %s for case %s." % (reference, case),
                    "deck_version_reference",
                    404,
                    "NOT_FOUND",
                )
            return _version_payload(version)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def withdraw_deck_version(
        self,
        case_reference: str,
        deck_version_reference: str,
        reason_code: Literal["WRONG_WORKBOOK_VERSION", "CONTENT_ERROR"],
    ):
        """Withdraw a saved deck version that is still CURRENT and not cited by any deliverable.

        Args:
            case_reference: Study case identifier; must be CVT-2026-07.
            deck_version_reference: Saved deck version to withdraw, e.g. deck-cvt-2026-07-v1.
            reason_code: WRONG_WORKBOOK_VERSION or CONTENT_ERROR.

        Returns:
            The version reference, number, WITHDRAWN status, withdrawal reason code, supersession links,
            deliverable citations and saved instants. The version stays readable and its number stays consumed.
        """
        try:
            case = _check_case(case_reference)
            reference = _as_str(deck_version_reference, "deck_version_reference")
            if reason_code not in WITHDRAWAL_REASON_CODES:
                _fail(
                    "reason_code must be WRONG_WORKBOOK_VERSION or CONTENT_ERROR.", "reason_code"
                )
            version = self.config.deck_versions.get(reference)
            if version is None or version.case_reference != case:
                _fail(
                    "No deck version %s for case %s." % (reference, case),
                    "deck_version_reference",
                    404,
                    "NOT_FOUND",
                )
            if version.cited_by_deliverables:
                _fail(
                    "%s is cited by deliverable %s and cannot be withdrawn; save a superseding version instead."
                    % (reference, version.cited_by_deliverables[0]),
                    "deck_version_reference",
                    409,
                    "FAILED_PRECONDITION",
                )
            if version.status != "CURRENT":
                _fail(
                    "%s is %s and can no longer be withdrawn." % (reference, version.status),
                    "deck_version_reference",
                    409,
                    "FAILED_PRECONDITION",
                )
            version.status = "WITHDRAWN"
            version.withdrawal_reason_code = reason_code
            return {
                "deck_version_reference": version.deck_version_reference,
                "version_number": version.version_number,
                "status": version.status,
                "withdrawal_reason_code": version.withdrawal_reason_code,
                "supersedes_deck_version_reference": version.supersedes_deck_version_reference,
                "superseded_by_deck_version_reference": version.superseded_by_deck_version_reference,
                "cited_by_deliverables": list(version.cited_by_deliverables),
                "saved_at": version.saved_at,
                "saved_at_local": version.saved_at_local,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def discard_deck_draft(self, case_reference: str, draft_reference: str):
        """Abandon the open draft without minting a version.

        Args:
            case_reference: Study case identifier; must be CVT-2026-07.
            draft_reference: Open draft identifier to discard, e.g. deck-cvt-2026-07-draft-1.

        Returns:
            draft_reference, case_reference, status DISCARDED, target_version_number,
            version_number_consumed false and last_edited_at; the draft stays readable through get_deck_draft.
        """
        try:
            case = _check_case(case_reference)
            draft = self._open_draft(case, draft_reference)
            draft.status = "DISCARDED"
            draft.last_edited_at = self._now_iso()
            self.config.deck_drafts[draft.draft_reference] = draft
            return {
                "draft_reference": draft.draft_reference,
                "case_reference": draft.case_reference,
                "status": draft.status,
                "target_version_number": draft.target_version_number,
                "version_number_consumed": False,
                "last_edited_at": draft.last_edited_at,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def record_deliverable_citation(
        self, case_reference: str, deck_version_reference: str, deliverable_reference: str
    ):
        """Record that an assembled deliverable names a saved deck version.

        Args:
            case_reference: Study case identifier; must be CVT-2026-07.
            deck_version_reference: Saved deck version named by the deliverable, e.g. deck-cvt-2026-07-v1.
            deliverable_reference: Deliverable version reference assigned by the engagement manager, e.g.
                dlv-cvt-2026-07-v1.

        Returns:
            deck_version_reference, version_number, status, the updated cited_by_deliverables list and
            withdrawable, which becomes false. A withdrawn version refuses citation.
        """
        try:
            case = _check_case(case_reference)
            reference = _as_str(deck_version_reference, "deck_version_reference")
            deliverable = _as_str(deliverable_reference, "deliverable_reference")
            version = self.config.deck_versions.get(reference)
            if version is None or version.case_reference != case:
                _fail(
                    "No deck version %s for case %s." % (reference, case),
                    "deck_version_reference",
                    404,
                    "NOT_FOUND",
                )
            if version.status == "WITHDRAWN":
                _fail(
                    "%s is WITHDRAWN and cannot be cited by a deliverable." % reference,
                    "deck_version_reference",
                    409,
                    "FAILED_PRECONDITION",
                )
            if deliverable not in version.cited_by_deliverables:
                version.cited_by_deliverables.append(deliverable)
            return {
                "deck_version_reference": version.deck_version_reference,
                "version_number": version.version_number,
                "status": version.status,
                "cited_by_deliverables": list(version.cited_by_deliverables),
                "withdrawable": False,
            }
        except _Refusal as refusal:
            return refusal.payload


TOOL_CLASS = SlideDesk
