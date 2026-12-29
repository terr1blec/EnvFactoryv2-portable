"""FormulaCalc environment.

Harborline Mutual calculation desk for workbook Q2R26. The analyst imports a
digest-bound FormulaBook edit receipt, verifies it against carried bounded
readback evidence, classifies each #REF!/CYCLE/STALE_CACHE cell under
CR-2026-0720-14, and publishes the immutable triage receipt FC-TR-0720-03.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, ConfigDict, Field

from src.utils.decorator import tool

WORKBOOK_ID = "Q2R26"
OPENING_TIME = "2026-07-20T14:00:00+00:00"
R1042_DIGEST = (
    "sha256:5b7a1c9e4d2f8076a3c6e1b9f0d4a7c2e8b5f3a1c6d9e2b7f4a8c0d1e5b9f2a7"
)
WORKBOOK_DATA_ROWS = 1248
TRIAGE_PREFIX = "FC-TR-0720-"

REQUEST_STATUSES = ("OPEN", "TRIAGE_IN_PROGRESS", "TRIAGED", "REOPENED")
ERROR_CODES = ("#REF!", "CYCLE", "STALE_CACHE", "OK")
CACHED_TYPES = ("NUMBER", "TEXT", "ERROR")
DISPOSITIONS = ("FORMULA_REPLACEMENT", "DEPENDENCY_RESOLUTION")
REASON_CODES = (
    "DELETED_SHEET_REFERENCE",
    "CIRCULAR_REFERENCE",
    "CYCLE_PEER_DEPENDENT",
    "BLOCKED_BY_CYCLE",
)

Primitive = Union[str, int, float, bool, None]
RowIn = Dict[str, Primitive]
PageIn = Dict[str, Union[Primitive, List[RowIn]]]

RequestStatus = Literal["OPEN", "TRIAGE_IN_PROGRESS", "TRIAGED", "REOPENED"]
ErrorCode = Literal["#REF!", "CYCLE", "STALE_CACHE", "OK"]
CachedType = Literal["NUMBER", "TEXT", "ERROR"]
Disposition = Literal["FORMULA_REPLACEMENT", "DEPENDENCY_RESOLUTION"]
ReasonCode = Literal[
    "DELETED_SHEET_REFERENCE",
    "CIRCULAR_REFERENCE",
    "CYCLE_PEER_DEPENDENT",
    "BLOCKED_BY_CYCLE",
]
VerificationState = Literal[
    "UNVERIFIED", "VERIFIED", "STALE_RECEIPT", "INCOMPLETE_EVIDENCE"
]
WireScalar = Union[int, float, str]


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class CalculationRequest(BaseModel):
    """A calculation desk request (owns its target scope and triage status)."""

    request_id: str
    workbook_id: str = WORKBOOK_ID
    requested_revision: str
    requested_revision_digest: str
    target_range: str
    target_cell_count: int
    raised_by: str
    status: RequestStatus = "OPEN"
    opened_at: str
    imported_receipt_ids: List[str] = Field(default_factory=list)
    triage_receipt_id: Optional[str] = None


class ChangedCell(BaseModel):
    """One declared edit from an imported FormulaBook receipt."""

    model_config = ConfigDict(strict=True)

    sheet: str
    cell: str
    before: WireScalar
    after: WireScalar


class DeclaredErrorCell(BaseModel):
    """One declared error cell from an imported FormulaBook receipt."""

    sheet: str
    cell: str
    error_code: ErrorCode


class StaleAttempt(BaseModel):
    """A recorded bundle whose revision or digest did not match the receipt."""

    revision: str
    revision_digest: str
    range: str
    observed_at: str
    recorded_at: str


class RejectedPage(BaseModel):
    """A carried readback page that was not admissible as evidence.

    Defective pages and pages superseded by a corrected readback are kept here
    for audit only; they never contribute to coverage or to the verification
    state, so a later complete page at the receipt's own digest can still reach
    VERIFIED.
    """

    range: str
    revision: str
    revision_digest: str
    observed_at: str
    recorded_at: str
    reason: str


class EditReceipt(BaseModel):
    """Immutable local copy of a FormulaBook edit receipt plus desk bookkeeping."""

    receipt_id: str
    workbook_id: str
    revision: str
    revision_digest: str
    base_revision: str
    base_digest: str
    changed_cells: List[ChangedCell] = Field(default_factory=list)
    error_cells: List[DeclaredErrorCell] = Field(default_factory=list)
    truncated: bool = False
    next_offset: Optional[int] = None
    observed_at: str
    imported_at: str
    verification_state: VerificationState = "UNVERIFIED"
    verified_at: Optional[str] = None
    evidence_id: Optional[str] = None
    verification_seq: int = 0
    request_id: Optional[str] = None
    stale_attempts: List[StaleAttempt] = Field(default_factory=list)
    rejected_attempts: List[RejectedPage] = Field(default_factory=list)


class EvidenceRow(BaseModel):
    """One carried cell observation from a FormulaBook fingerprint page."""

    model_config = ConfigDict(strict=True)

    sheet: str
    cell: str
    formula_present: bool
    cached_type: CachedType
    error_code: ErrorCode
    value: Optional[WireScalar]


class ReadbackPage(BaseModel):
    """A bounded FormulaBook fingerprint page carried in as evidence."""

    evidence_id: str = ""
    receipt_id: str = ""
    workbook_id: str
    revision: str
    revision_digest: str
    range: str
    row_count: int
    truncated: bool
    next_offset: Optional[int] = None
    observed_at: str
    rows: List[EvidenceRow] = Field(default_factory=list)
    recorded_at: str = ""


class ExceptionAssessment(BaseModel):
    """The desk's triage decision for one declared error cell."""

    receipt_id: str
    revision: str
    revision_digest: str
    sheet: str
    cell: str
    error_code: ErrorCode
    disposition: Disposition
    reason_code: ReasonCode
    new_formula: Optional[str] = None
    assessed_at: str


class TriageExceptionCell(BaseModel):
    """A published exception cell carrying the observed materiality."""

    sheet: str
    cell: str
    error_code: ErrorCode
    materiality: int


class RepairInstruction(BaseModel):
    """A published repair instruction for one exception cell."""

    sheet: str
    cell: str
    new_formula: str
    reason_code: ReasonCode


class TriageReceipt(BaseModel):
    """Immutable published triage receipt (FC-TR-0720-NN)."""

    receipt_id: str
    sequence: int
    workbook_id: str
    base_revision: str
    base_digest: str
    revision: str
    revision_digest: str
    request_id: str
    target_range: str
    exception_cells: List[TriageExceptionCell] = Field(default_factory=list)
    repair_instructions: List[RepairInstruction] = Field(default_factory=list)
    truncated: bool = False
    next_offset: Optional[int] = None
    issued_at: str
    status: Literal["PUBLISHED", "WITHDRAWN"] = "PUBLISHED"
    withdrawn_at: Optional[str] = None
    withdrawal_reason: Optional[str] = None
    withdrawn_verification_seq: Optional[int] = None


def _opening_requests() -> Dict[str, CalculationRequest]:
    request = CalculationRequest(
        request_id="CR-2026-0720-14",
        requested_revision="R1042",
        requested_revision_digest=R1042_DIGEST,
        target_range="Summary!F15:F20",
        target_cell_count=6,
        raised_by="Q2 2026 reserve close schedule",
        status="OPEN",
        opened_at=OPENING_TIME,
    )
    return {request.request_id: request}


class MainModel(BaseModel):
    """Complete FormulaCalc state."""

    current_time: str = OPENING_TIME
    requests: Dict[str, CalculationRequest] = Field(default_factory=_opening_requests)
    receipts: Dict[str, EditReceipt] = Field(default_factory=dict)
    evidence_pages: Dict[str, ReadbackPage] = Field(default_factory=dict)
    assessments: Dict[str, ExceptionAssessment] = Field(default_factory=dict)
    triages: Dict[str, TriageReceipt] = Field(default_factory=dict)
    triage_seq: int = 2
    evidence_seq: int = 0


AUTHORING_POLICY = {
    "seed": [
        "/requests",
        "/receipts",
        "/evidence_pages",
        "/assessments",
        "/triages",
    ],
    "advance": ["/receipts", "/evidence_pages"],
    "protected": [
        "/current_time",
        "/requests/*/request_id",
        "/receipts/*/receipt_id",
        "/triages/*/receipt_id",
        "/triages/*/status",
        "/assessments/*/receipt_id",
    ],
    "collections": {
        "/requests": {"key": "request_id"},
        "/receipts": {"key": "receipt_id"},
        "/evidence_pages": {"key": "evidence_id"},
        "/triages": {
            "key": "receipt_id",
            "counter": "/triage_seq",
            "counter_prefix": TRIAGE_PREFIX,
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authored state (links only)."""

    requests = after.get("requests") or {}
    receipts = after.get("receipts") or {}
    assessments = after.get("assessments") or {}
    triages = after.get("triages") or {}

    for request_id, request in requests.items():
        for receipt_id in request.get("imported_receipt_ids") or []:
            if receipt_id not in receipts:
                raise ValueError(
                    f"request {request_id} field imported_receipt_ids references "
                    f"unknown receipt {receipt_id}"
                )
        triage_id = request.get("triage_receipt_id")
        if triage_id is not None and triage_id not in triages:
            raise ValueError(
                f"request {request_id} field triage_receipt_id references "
                f"unknown triage {triage_id}"
            )

    for receipt_id, receipt in receipts.items():
        request_id = receipt.get("request_id")
        if request_id is not None and request_id not in requests:
            raise ValueError(
                f"receipt {receipt_id} field request_id references unknown "
                f"request {request_id}"
            )

    for key, assessment in assessments.items():
        if assessment.get("receipt_id") not in receipts:
            raise ValueError(
                f"assessment {key} field receipt_id references unknown receipt "
                f"{assessment.get('receipt_id')}"
            )

    for triage_id, triage in triages.items():
        request_id = triage.get("request_id")
        if request_id not in requests:
            raise ValueError(
                f"triage {triage_id} field request_id references unknown "
                f"request {request_id}"
            )
        if triage.get("workbook_id") != requests[request_id].get("workbook_id"):
            raise ValueError(
                f"triage {triage_id} field workbook_id "
                f"{triage.get('workbook_id')} disagrees with request "
                f"{request_id} workbook_id {requests[request_id].get('workbook_id')}"
            )


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    payload = {"code": code, "message": message}
    if field is not None:
        payload["field"] = field
    return {"error": payload}


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _wire_scalar(value) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, str):
        return True
    if isinstance(value, int):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    return False


def _blank(value) -> bool:
    return not isinstance(value, str) or not value.strip()


_DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_REVISION_RE = re.compile(r"^R[0-9]{1,6}$")
_CELL_RE = re.compile(r"^[A-Z]{1,3}[1-9][0-9]{0,6}$")
_RANGE_RE = re.compile(
    r"^(?P<sheet>[A-Za-z_][A-Za-z0-9_]*)!"
    r"(?P<start>\$?[A-Z]{1,3}\$?[1-9][0-9]{0,6})"
    r"(?::(?P<end>\$?[A-Z]{1,3}\$?[1-9][0-9]{0,6}))?$"
)


def _digest_ok(value) -> bool:
    return isinstance(value, str) and _DIGEST_RE.match(value) is not None


def _revision_ok(value) -> bool:
    return isinstance(value, str) and _REVISION_RE.match(value) is not None


def _cell_ok(value) -> bool:
    return isinstance(value, str) and _CELL_RE.match(value) is not None


def _parse_instant(text: str) -> datetime:
    raw = text.strip()
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    parsed = datetime.fromisoformat(raw)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _split_cell(text: str) -> Tuple[str, int]:
    match = re.fullmatch(r"\$?([A-Z]{1,3})\$?([1-9][0-9]{0,6})", text)
    if match is None:
        raise ValueError(f"invalid cell {text}")
    return match.group(1), int(match.group(2))


def _col_to_num(letters: str) -> int:
    total = 0
    for char in letters:
        total = total * 26 + (ord(char) - ord("A") + 1)
    return total


def _num_to_col(number: int) -> str:
    letters = ""
    while number > 0:
        number, remainder = divmod(number - 1, 26)
        letters = chr(ord("A") + remainder) + letters
    return letters


def _parse_range(range_text):
    if not isinstance(range_text, str):
        return None
    match = _RANGE_RE.match(range_text)
    if match is None:
        return None
    return match.group("sheet"), match.group("start"), match.group("end")


def _expand_cells(range_text) -> List[Tuple[str, str]]:
    parsed = _parse_range(range_text)
    if parsed is None:
        return []
    sheet, start, end = parsed
    try:
        start_col, start_row = _split_cell(start)
        if end is None:
            return [(sheet, f"{start_col}{start_row}")]
        end_col, end_row = _split_cell(end)
    except ValueError:
        return []
    col_a, col_b = _col_to_num(start_col), _col_to_num(end_col)
    row_a, row_b = start_row, end_row
    if col_a > col_b:
        col_a, col_b = col_b, col_a
    if row_a > row_b:
        row_a, row_b = row_b, row_a
    if (col_b - col_a + 1) * (row_b - row_a + 1) > 5000:
        return []
    cells: List[Tuple[str, str]] = []
    for row in range(row_a, row_b + 1):
        for col in range(col_a, col_b + 1):
            cells.append((sheet, f"{_num_to_col(col)}{row}"))
    return cells


def _coord(sheet: str, cell: str) -> str:
    return f"{sheet}!{cell}"


def _assessment_key(receipt_id: str, sheet: str, cell: str) -> str:
    return f"{receipt_id}|{sheet}!{cell}"


def _value_key(value) -> str:
    return f"{type(value).__name__}:{value!r}"


def _page_gate_reason(page: ReadbackPage) -> Optional[str]:
    """Return why a carried page cannot count as evidence, or None when it can.

    A page that is paged by the producer, or that reports a data row count other
    than 1248, is a defective readback attempt: it is recorded for audit and
    never merged, so a corrected page for the same range stays acceptable.
    """

    if page.truncated:
        return "TRUNCATED_PAGE"
    if page.next_offset is not None:
        return f"PAGE_HAS_NEXT_OFFSET_{page.next_offset}"
    if page.row_count != WORKBOOK_DATA_ROWS:
        return f"ROW_COUNT_{page.row_count}_NOT_{WORKBOOK_DATA_ROWS}"
    return None


def _page_signature(page: ReadbackPage) -> tuple:
    rows = tuple(
        sorted(
            (
                row.sheet,
                row.cell,
                row.formula_present,
                row.cached_type,
                row.error_code,
                _value_key(row.value),
            )
            for row in page.rows
        )
    )
    return (
        page.workbook_id,
        page.revision,
        page.revision_digest,
        page.range,
        page.row_count,
        page.truncated,
        page.next_offset,
        page.observed_at,
        rows,
    )


# ---------------------------------------------------------------------------
# Validation-only formula parser (never evaluates a formula)
# ---------------------------------------------------------------------------

_TOKEN_RE = re.compile(
    r"\s+"
    r"|(?P<NUMBER>\d+(?:\.\d+)?)"
    r"|(?P<CELL>\$?[A-Z]{1,3}\$?[1-9][0-9]{0,6})"
    r"|(?P<SHEET>[A-Za-z_][A-Za-z0-9_]*)"
    r"|(?P<SYM>[!:,()+\-*/^])"
)


def _tokenize(text: str) -> List[Tuple[str, str]]:
    tokens: List[Tuple[str, str]] = []
    position = 0
    while position < len(text):
        match = _TOKEN_RE.match(text, position)
        if match is None:
            raise ValueError(f"unexpected {text[position]!r}")
        position = match.end()
        if match.lastgroup is None:
            continue
        tokens.append((match.lastgroup, match.group()))
    return tokens


class _FormulaParser:
    def __init__(self, tokens: List[Tuple[str, str]]) -> None:
        self.tokens = tokens
        self.index = 0

    def _peek(self, offset: int = 0):
        position = self.index + offset
        if position >= len(self.tokens):
            return None, None
        return self.tokens[position]

    def _expect(self, kind: str, text: Optional[str] = None) -> None:
        found_kind, found_text = self._peek()
        if found_kind != kind or (text is not None and found_text != text):
            shown = "end of formula" if found_kind is None else repr(found_text)
            wanted = text if text is not None else kind
            raise ValueError(f"expected {wanted} but found {shown}")
        self.index += 1

    def parse(self) -> None:
        self._expression()
        if self.index != len(self.tokens):
            _, found_text = self._peek()
            raise ValueError(f"unexpected {found_text!r}")

    def _expression(self) -> None:
        self._term()
        while True:
            kind, text = self._peek()
            if kind == "SYM" and text in ("+", "-"):
                self.index += 1
                self._term()
            else:
                return

    def _term(self) -> None:
        self._unary()
        while True:
            kind, text = self._peek()
            if kind == "SYM" and text in ("*", "/"):
                self.index += 1
                self._unary()
            else:
                return

    def _unary(self) -> None:
        kind, text = self._peek()
        if kind == "SYM" and text in ("+", "-"):
            self.index += 1
            self._unary()
            return
        self._power()

    def _power(self) -> None:
        self._primary()
        kind, text = self._peek()
        if kind == "SYM" and text == "^":
            self.index += 1
            self._unary()

    def _primary(self) -> None:
        kind, text = self._peek()
        if kind == "NUMBER":
            self.index += 1
            return
        if kind == "CELL":
            self.index += 1
            if self._peek() == ("SYM", ":"):
                self.index += 1
                self._expect("CELL")
            return
        if kind == "SHEET":
            name = text or ""
            self.index += 1
            next_kind, next_text = self._peek()
            if next_kind == "SYM" and next_text == "(":
                if name.upper() not in ("SUM", "ROUND"):
                    raise ValueError(f"unsupported function {name}")
                self.index += 1
                self._expression()
                while self._peek() == ("SYM", ","):
                    self.index += 1
                    self._expression()
                self._expect("SYM", ")")
                return
            self._expect("SYM", "!")
            self._expect("CELL")
            if self._peek() == ("SYM", ":"):
                self.index += 1
                self._expect("CELL")
            return
        if kind == "SYM" and text == "(":
            self.index += 1
            self._expression()
            self._expect("SYM", ")")
            return
        shown = "end of formula" if kind is None else repr(text)
        raise ValueError(f"unexpected {shown}")


def _validate_formula(text) -> Tuple[bool, str]:
    if not isinstance(text, str) or not text.strip():
        return False, "formula must be a non-blank string"
    body = text.strip()
    if not body.startswith("="):
        return False, "formula must begin with '='"
    try:
        tokens = _tokenize(body[1:])
        if not tokens:
            return False, "formula has no expression after '='"
        _FormulaParser(tokens).parse()
    except ValueError as exc:
        return False, f"formula could not be parsed: {exc}"
    return True, ""


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class FormulaCalc:
    """Calculation desk for the Q2R26 reserve workbook."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> str:
        return self.config.current_time

    def _desk_now(self) -> datetime:
        try:
            return _parse_instant(self.config.current_time)
        except ValueError:
            return _parse_instant(OPENING_TIME)

    def _request_id_for_workbook(self, workbook_id: str) -> Optional[str]:
        candidates = [
            request
            for request in self.config.requests.values()
            if request.workbook_id == workbook_id
        ]
        candidates.sort(
            key=lambda request: (
                request.status == "TRIAGED",
                request.opened_at,
                request.request_id,
            )
        )
        return candidates[0].request_id if candidates else None

    def _pages_for_receipt(self, receipt_id: str) -> List[ReadbackPage]:
        pages = [
            page
            for page in self.config.evidence_pages.values()
            if page.receipt_id == receipt_id
        ]
        pages.sort(key=lambda page: page.evidence_id)
        return pages

    def _next_evidence_id(self) -> str:
        sequence = self.config.evidence_seq
        while True:
            sequence += 1
            candidate = f"EV-{sequence:04d}"
            if candidate not in self.config.evidence_pages:
                break
        self.config.evidence_seq = sequence
        return candidate

    def _next_triage_id(self) -> Tuple[str, int]:
        sequence = self.config.triage_seq
        while True:
            sequence += 1
            candidate = f"{TRIAGE_PREFIX}{sequence:02d}"
            if candidate not in self.config.triages:
                break
        self.config.triage_seq = sequence
        return candidate, sequence

    def _required_coords(self, receipt: EditReceipt) -> List[Tuple[str, str]]:
        coords: List[Tuple[str, str]] = []
        request = self.config.requests.get(receipt.request_id or "")
        if request is not None:
            for sheet, cell in _expand_cells(request.target_range):
                if (sheet, cell) not in coords:
                    coords.append((sheet, cell))
        for declared in receipt.error_cells:
            if (declared.sheet, declared.cell) not in coords:
                coords.append((declared.sheet, declared.cell))
        return coords

    def _compute_checks(self, receipt: EditReceipt, pages: List[ReadbackPage]):
        required = self._required_coords(receipt)
        observed: Dict[Tuple[str, str], EvidenceRow] = {}
        for page in pages:
            for row in page.rows:
                observed[(row.sheet, row.cell)] = row

        missing = [
            _coord(sheet, cell) for sheet, cell in required if (sheet, cell) not in observed
        ]
        truncated_pages = [
            page.range
            for page in pages
            if page.truncated or page.next_offset is not None
        ]
        row_counts = [page.row_count for page in pages]
        row_count = row_counts[0] if row_counts else None
        bad_row_count = any(count != WORKBOOK_DATA_ROWS for count in row_counts)

        materiality = None
        materiality_row = observed.get(("Summary", "F20"))
        if materiality_row is not None and _is_int(materiality_row.value):
            materiality = materiality_row.value

        observed_errors = []
        seen = set()
        for declared in receipt.error_cells:
            key = (declared.sheet, declared.cell)
            seen.add(key)
            row = observed.get(key)
            if row is not None and row.error_code != "OK":
                observed_errors.append(
                    {
                        "sheet": declared.sheet,
                        "cell": declared.cell,
                        "error_code": row.error_code,
                        "declared": True,
                    }
                )
        extras = []
        for key in sorted(observed):
            if key in seen:
                continue
            row = observed[key]
            if row.error_code != "OK":
                extras.append(
                    {
                        "sheet": key[0],
                        "cell": key[1],
                        "error_code": row.error_code,
                        "declared": False,
                    }
                )
        observed_errors.extend(extras)
        capped = observed_errors[:50]

        complete = bool(
            pages
            and not truncated_pages
            and not bad_row_count
            and not missing
            and materiality is not None
        )
        return {
            "complete": complete,
            "pages_received": len(pages),
            "ranges": [page.range for page in pages],
            "row_count": row_count,
            "required_coordinates": len(required),
            "covered_coordinates": len(required) - len(missing),
            "missing_coordinates": missing,
            "truncated_pages": truncated_pages,
            "materiality_observed": materiality,
            "observed_error_cells": capped,
            "observed_error_cells_truncated": len(observed_errors) > 50,
        }

    def _request_row(self, request: CalculationRequest) -> dict:
        return {
            "request_id": request.request_id,
            "workbook_id": request.workbook_id,
            "requested_revision": request.requested_revision,
            "requested_revision_digest": request.requested_revision_digest,
            "target_range": request.target_range,
            "target_cell_count": request.target_cell_count,
            "raised_by": request.raised_by,
            "status": request.status,
            "opened_at": request.opened_at,
            "imported_receipt_ids": list(request.imported_receipt_ids),
            "triage_receipt_id": request.triage_receipt_id,
        }

    def _published_triage_for(self, receipt: EditReceipt) -> Optional[TriageReceipt]:
        matches = [
            triage
            for triage in self.config.triages.values()
            if triage.workbook_id == receipt.workbook_id
            and triage.revision == receipt.revision
            and triage.revision_digest == receipt.revision_digest
            and triage.status == "PUBLISHED"
        ]
        matches.sort(key=lambda triage: triage.sequence)
        return matches[-1] if matches else None

    def _assessments_for(self, receipt_id: str) -> List[ExceptionAssessment]:
        return [
            assessment
            for assessment in self.config.assessments.values()
            if assessment.receipt_id == receipt_id
        ]

    def _build_page(self, raw, index: int, desk_now: datetime):
        field_name = "pages"
        if not isinstance(raw, dict):
            return None, _error(
                "INVALID_ARGUMENT", f"pages[{index}] must be a page object", field_name
            )
        if raw.get("workbook_id") != WORKBOOK_ID:
            return None, _error(
                "INVALID_ARGUMENT",
                f"pages[{index}].workbook_id must be {WORKBOOK_ID}",
                field_name,
            )
        revision = raw.get("revision")
        if not _revision_ok(revision):
            return None, _error(
                "INVALID_ARGUMENT",
                f"pages[{index}].revision must be an R-numbered revision",
                field_name,
            )
        digest = raw.get("revision_digest")
        if not _digest_ok(digest):
            return None, _error(
                "INVALID_ARGUMENT",
                f"pages[{index}].revision_digest must be sha256:<64 lowercase hex>",
                field_name,
            )
        range_text = raw.get("range")
        if _parse_range(range_text) is None:
            return None, _error(
                "INVALID_ARGUMENT",
                f"pages[{index}].range must be sheet-qualified A1 such as Summary!F15:F20",
                field_name,
            )
        row_count = raw.get("row_count")
        if not _is_int(row_count) or row_count < 0:
            return None, _error(
                "INVALID_ARGUMENT",
                f"pages[{index}].row_count must be an integer >= 0",
                field_name,
            )
        truncated = raw.get("truncated")
        if not isinstance(truncated, bool):
            return None, _error(
                "INVALID_ARGUMENT",
                f"pages[{index}].truncated must be a boolean",
                field_name,
            )
        next_offset = raw.get("next_offset")
        if next_offset is not None and (not _is_int(next_offset) or next_offset < 0):
            return None, _error(
                "INVALID_ARGUMENT",
                f"pages[{index}].next_offset must be an integer >= 0 or null",
                field_name,
            )
        observed_at = raw.get("observed_at")
        if _blank(observed_at):
            return None, _error(
                "INVALID_ARGUMENT",
                f"pages[{index}].observed_at must be an ISO 8601 date-time string",
                field_name,
            )
        try:
            observed_instant = _parse_instant(observed_at)
        except ValueError:
            return None, _error(
                "INVALID_ARGUMENT",
                f"pages[{index}].observed_at must be an ISO 8601 date-time string",
                field_name,
            )
        if observed_instant > desk_now:
            return None, _error(
                "INVALID_ARGUMENT",
                f"pages[{index}].observed_at must not be later than the desk clock",
                field_name,
            )
        rows_raw = raw.get("rows")
        if not isinstance(rows_raw, list):
            return None, _error(
                "INVALID_ARGUMENT",
                f"pages[{index}].rows must be an array of cell observations",
                field_name,
            )
        rows: List[EvidenceRow] = []
        for row_index, row_raw in enumerate(rows_raw):
            label = f"pages[{index}].rows[{row_index}]"
            if not isinstance(row_raw, dict):
                return None, _error(
                    "INVALID_ARGUMENT", f"{label} must be an object", field_name
                )
            sheet = row_raw.get("sheet")
            cell = row_raw.get("cell")
            if _blank(sheet):
                return None, _error(
                    "INVALID_ARGUMENT",
                    f"{label}.sheet must be a non-blank sheet name",
                    field_name,
                )
            if not _cell_ok(cell):
                return None, _error(
                    "INVALID_ARGUMENT",
                    f"{label}.cell must be an A1 coordinate such as F17",
                    field_name,
                )
            formula_present = row_raw.get("formula_present")
            if not isinstance(formula_present, bool):
                return None, _error(
                    "INVALID_ARGUMENT",
                    f"{label}.formula_present must be a boolean",
                    field_name,
                )
            cached_type = row_raw.get("cached_type")
            if not isinstance(cached_type, str) or cached_type not in CACHED_TYPES:
                return None, _error(
                    "INVALID_ARGUMENT",
                    f"{label}.cached_type must be one of NUMBER, TEXT, ERROR",
                    field_name,
                )
            code = row_raw.get("error_code")
            if not isinstance(code, str) or code not in ERROR_CODES:
                return None, _error(
                    "INVALID_ARGUMENT",
                    f"{label}.error_code must be one of #REF!, CYCLE, STALE_CACHE, OK",
                    field_name,
                )
            if "value" not in row_raw:
                return None, _error(
                    "INVALID_ARGUMENT",
                    f"{label} must carry its stored value; a page without stored values "
                    "cannot evidence materiality at Summary!F20",
                    field_name,
                )
            value = row_raw.get("value")
            if value is not None and not _wire_scalar(value):
                return None, _error(
                    "INVALID_ARGUMENT",
                    f"{label}.value must be a number, a string or null",
                    field_name,
                )
            try:
                rows.append(
                    EvidenceRow(
                        sheet=sheet,
                        cell=cell,
                        formula_present=formula_present,
                        cached_type=cached_type,
                        error_code=code,
                        value=value,
                    )
                )
            except ValueError:
                return None, _error(
                    "INVALID_ARGUMENT",
                    f"{label} has a value that cannot be stored with its declared types",
                    field_name,
                )
        page = ReadbackPage(
            workbook_id=WORKBOOK_ID,
            revision=revision,
            revision_digest=digest,
            range=range_text,
            row_count=row_count,
            truncated=truncated,
            next_offset=next_offset,
            observed_at=observed_at,
            rows=rows,
        )
        return page, None

    @tool
    def attach_readback_evidence(
        self, receipt_id: str, pages: List[PageIn]
    ) -> dict:
        """Attach carried FormulaBook readback pages and decide the receipt's state.

        A bundle must include the workbook header row_count, the Summary!F15:F20
        band with the Summary!F20 materiality value, and the exception band. The
        receipt becomes STALE_RECEIPT when any page carries another revision or
        digest: that bundle is recorded as a stale attempt and no row is stored.
        A page that is truncated, carries a next_offset, or reports a row_count
        other than 1248 is a defective readback attempt: it is recorded for audit
        and never merged, so nothing it reports can block a corrected page for the
        same range. Admissible pages are merged; an identical page adds nothing, a
        differing page for a stored range is refused as EVIDENCE_CONFLICT once the
        receipt is VERIFIED, and otherwise supersedes the stored page (which is
        retained for audit). The receipt becomes INCOMPLETE_EVIDENCE when the
        admissible coverage, the Summary!F20 materiality observation or a declared
        coordinate is still short, and VERIFIED only when all of them hold. A
        stale or incomplete receipt is cleared by admissible evidence at its own
        revision and digest.

        Args:
            receipt_id: Imported receipt to verify, e.g. FB-ER-1043.
            pages: Bounded FormulaBook fingerprint pages; each item is an object
                {workbook_id, revision, revision_digest, range, row_count,
                truncated, next_offset, observed_at, rows} where each row is
                {sheet, cell, formula_present, cached_type, error_code, value}.
                cached_type is NUMBER|TEXT|ERROR, error_code is
                #REF!|CYCLE|STALE_CACHE|OK and value is a number, string or null
                and must be present on every row.

        Returns:
            receipt_id, revision, revision_digest, verification_state, verified_at,
            evidence_id and a checks block (pages_received, ranges, row_count,
            required/covered coordinates, missing_coordinates, truncated_pages,
            materiality_observed, observed_error_cells) plus request_status. When
            VERIFIED, classify_exception may run.
        """
        if _blank(receipt_id):
            return _error(
                "INVALID_ARGUMENT", "receipt_id must be a non-blank string", "receipt_id"
            )
        receipt = self.config.receipts.get(receipt_id)
        if receipt is None:
            return _error(
                "UNKNOWN_RECEIPT",
                f"receipt {receipt_id} has not been imported",
                "receipt_id",
            )
        if not isinstance(pages, list):
            return _error(
                "INVALID_ARGUMENT", "pages must be an array of readback pages", "pages"
            )
        desk_now = self._desk_now()
        built: List[ReadbackPage] = []
        seen_coords: List[Tuple[str, str]] = []
        seen_ranges: List[str] = []
        for index, raw in enumerate(pages):
            page, refusal = self._build_page(raw, index, desk_now)
            if refusal is not None:
                return refusal
            if page.range in seen_ranges:
                return _error(
                    "EVIDENCE_CONFLICT",
                    f"range {page.range} appears twice in the bundle; send one page per "
                    "range so coverage cannot be double counted",
                    "pages",
                )
            seen_ranges.append(page.range)
            for row in page.rows:
                key = (row.sheet, row.cell)
                if key in seen_coords:
                    return _error(
                        "INVALID_ARGUMENT",
                        f"coordinate {_coord(row.sheet, row.cell)} appears more than once "
                        "in this bundle",
                        "pages",
                    )
                seen_coords.append(key)
            built.append(page)

        mismatched = [
            page
            for page in built
            if page.revision != receipt.revision
            or page.revision_digest != receipt.revision_digest
        ]
        required_text = [
            _coord(sheet, cell) for sheet, cell in self._required_coords(receipt)
        ]
        if mismatched:
            now = self._now()
            for page in mismatched:
                receipt.stale_attempts.append(
                    StaleAttempt(
                        revision=page.revision,
                        revision_digest=page.revision_digest,
                        range=page.range,
                        observed_at=page.observed_at,
                        recorded_at=now,
                    )
                )
            receipt.verification_state = "STALE_RECEIPT"
            receipt.verified_at = None
            receipt.evidence_id = None
            request = self.config.requests.get(receipt.request_id or "")
            return {
                "receipt_id": receipt.receipt_id,
                "revision": receipt.revision,
                "revision_digest": receipt.revision_digest,
                "verification_state": receipt.verification_state,
                "verified_at": None,
                "evidence_id": None,
                "checks": {
                    "pages_received": len(built),
                    "pages_at_receipt_digest": 0,
                    "mismatched_pages": [
                        {
                            "range": page.range,
                            "revision": page.revision,
                            "revision_digest": page.revision_digest,
                            "observed_at": page.observed_at,
                        }
                        for page in mismatched
                    ],
                    "missing_coordinates": required_text,
                    "materiality_observed": None,
                },
                "request_status": request.status if request is not None else None,
            }

        existing_pages = self._pages_for_receipt(receipt_id)
        by_range = {page.range: page for page in existing_pages}
        declared = {
            (cell.sheet, cell.cell): cell.error_code for cell in receipt.error_cells
        }
        now = self._now()
        rejected_now: List[RejectedPage] = []
        plan: List[Tuple[str, Optional[ReadbackPage], ReadbackPage]] = []
        for page in built:
            reason = _page_gate_reason(page)
            if reason is not None:
                rejected_now.append(
                    RejectedPage(
                        range=page.range,
                        revision=page.revision,
                        revision_digest=page.revision_digest,
                        observed_at=page.observed_at,
                        recorded_at=now,
                        reason=reason,
                    )
                )
                continue
            prior = by_range.get(page.range)
            if prior is not None and _page_signature(prior) == _page_signature(page):
                continue
            for row in page.rows:
                declared_code = declared.get((row.sheet, row.cell))
                if declared_code is not None and row.error_code != declared_code:
                    return _error(
                        "EVIDENCE_CONFLICT",
                        f"page {page.range} reports {_coord(row.sheet, row.cell)} as "
                        f"{row.error_code} but receipt {receipt_id} declares "
                        f"{declared_code}",
                        "pages",
                    )
            if prior is not None:
                if receipt.verification_state == "VERIFIED":
                    return _error(
                        "EVIDENCE_CONFLICT",
                        f"page {page.range} is already recorded at this digest for a "
                        "VERIFIED receipt with different content; resend the readback "
                        "that was originally carried",
                        "pages",
                    )
                plan.append(("supersede", prior, page))
            else:
                plan.append(("add", None, page))

        known_rejections = {
            (
                item.range,
                item.revision,
                item.revision_digest,
                item.observed_at,
                item.reason,
            )
            for item in receipt.rejected_attempts
        }
        for item in rejected_now:
            key = (
                item.range,
                item.revision,
                item.revision_digest,
                item.observed_at,
                item.reason,
            )
            if key not in known_rejections:
                known_rejections.add(key)
                receipt.rejected_attempts.append(item)

        for _action, prior, page in plan:
            if prior is not None:
                receipt.rejected_attempts.append(
                    RejectedPage(
                        range=prior.range,
                        revision=prior.revision,
                        revision_digest=prior.revision_digest,
                        observed_at=prior.observed_at,
                        recorded_at=now,
                        reason="SUPERSEDED_BY_CORRECTED_READBACK",
                    )
                )
                self.config.evidence_pages.pop(prior.evidence_id, None)
            evidence_id = self._next_evidence_id()
            page.evidence_id = evidence_id
            page.receipt_id = receipt_id
            page.recorded_at = now
            self.config.evidence_pages[evidence_id] = page

        merged = self._pages_for_receipt(receipt_id)
        checks = self._compute_checks(receipt, merged)
        checks["rejected_page_count"] = len(receipt.rejected_attempts)
        checks["rejected_pages"] = [
            {
                "range": item.range,
                "revision": item.revision,
                "revision_digest": item.revision_digest,
                "observed_at": item.observed_at,
                "recorded_at": item.recorded_at,
                "reason": item.reason,
            }
            for item in receipt.rejected_attempts[-20:]
        ]
        if checks.pop("complete"):
            receipt.verification_state = "VERIFIED"
            receipt.verified_at = now
            receipt.evidence_id = merged[-1].evidence_id if merged else None
            receipt.verification_seq += 1
            request = self.config.requests.get(receipt.request_id or "")
            if request is not None and request.status in ("OPEN", "REOPENED"):
                request.status = "TRIAGE_IN_PROGRESS"
        else:
            receipt.verification_state = "INCOMPLETE_EVIDENCE"
            receipt.verified_at = None
            receipt.evidence_id = merged[-1].evidence_id if merged else None
        request = self.config.requests.get(receipt.request_id or "")

        return {
            "receipt_id": receipt.receipt_id,
            "revision": receipt.revision,
            "revision_digest": receipt.revision_digest,
            "verification_state": receipt.verification_state,
            "verified_at": receipt.verified_at,
            "evidence_id": receipt.evidence_id,
            "checks": checks,
            "request_status": request.status if request is not None else None,
        }

    @tool
    def get_edit_receipt(
        self,
        receipt_id: str,
        revision_digest: str,
        page_offset: int = 0,
        page_limit: int = 20,
        error_code: Optional[ErrorCode] = None,
    ) -> dict:
        """Re-read an imported receipt against its digest, with its declared cells.

        Read-only and reproducible: revision_digest must equal the stored digest
        exactly (a revision id alone is never accepted) or the call is refused as
        STALE_DIGEST. The cell page returns only the receipt's own declared cells
        in declared order, each with its declared error_code and its current draft
        assessment or null; a filter that matches nothing (for example error_code
        OK for FB-ER-1043) is a successful empty page. The evidence block reports
        the stored pages, observed row_count, the materiality integer observed at
        Summary!F20 and the observed non-OK cells.

        Args:
            receipt_id: Imported receipt to read, e.g. FB-ER-1043.
            revision_digest: The sha256:<64 hex> digest the caller believes belongs
                to this receipt; it must equal the stored digest.
            page_offset: 0-based index of the first declared cell; defaults to 0.
            page_limit: Maximum declared cells to return, 1..200; defaults to 20.
            error_code: Optional filter on the declared code: #REF!, CYCLE,
                STALE_CACHE or OK; omitted returns every declared cell.

        Returns:
            receipt (immutable wire content), verification_state, verified_at,
            evidence, cells, total_count, page_offset, page_limit, truncated,
            next_offset and assessment_progress (declared_count, assessed_count,
            unassessed_cells) so a partial assessment set stays visible.
        """
        if _blank(receipt_id):
            return _error(
                "INVALID_ARGUMENT", "receipt_id must be a non-blank string", "receipt_id"
            )
        if not _digest_ok(revision_digest):
            return _error(
                "INVALID_ARGUMENT",
                "revision_digest must be sha256: followed by 64 lowercase hex characters",
                "revision_digest",
            )
        if not _is_int(page_offset) or page_offset < 0:
            return _error(
                "INVALID_ARGUMENT",
                "page_offset must be an integer >= 0",
                "page_offset",
            )
        if not _is_int(page_limit) or page_limit < 1 or page_limit > 200:
            return _error(
                "INVALID_ARGUMENT", "page_limit must be between 1 and 200", "page_limit"
            )
        if error_code is not None and (
            not isinstance(error_code, str) or error_code not in ERROR_CODES
        ):
            return _error(
                "INVALID_ARGUMENT",
                "error_code must be one of #REF!, CYCLE, STALE_CACHE, OK",
                "error_code",
            )
        receipt = self.config.receipts.get(receipt_id)
        if receipt is None:
            return _error(
                "UNKNOWN_RECEIPT",
                f"receipt {receipt_id} has not been imported",
                "receipt_id",
            )
        if revision_digest != receipt.revision_digest:
            return _error(
                "STALE_DIGEST",
                f"receipt {receipt_id} is stored at digest {receipt.revision_digest}; "
                f"read revision {receipt.revision} with that digest",
                "revision_digest",
            )

        declared = list(receipt.error_cells)
        if error_code is not None:
            declared = [cell for cell in declared if cell.error_code == error_code]
        total_count = len(declared)
        page = declared[page_offset : page_offset + page_limit]
        next_index = page_offset + len(page)
        next_offset = next_index if next_index < total_count else None
        cells = []
        for cell in page:
            assessment = self.config.assessments.get(
                _assessment_key(receipt_id, cell.sheet, cell.cell)
            )
            cells.append(
                {
                    "sheet": cell.sheet,
                    "cell": cell.cell,
                    "error_code": cell.error_code,
                    "assessment": assessment.model_dump() if assessment else None,
                }
            )

        pages = self._pages_for_receipt(receipt_id)
        checks = self._compute_checks(receipt, pages)
        evidence = {
            "evidence_id": receipt.evidence_id,
            "page_count": len(pages),
            "pages": [
                {
                    "evidence_id": page_item.evidence_id,
                    "range": page_item.range,
                    "row_count": page_item.row_count,
                    "truncated": page_item.truncated,
                    "next_offset": page_item.next_offset,
                    "recorded_at": page_item.recorded_at,
                }
                for page_item in pages
            ],
            "row_count": checks["row_count"],
            "materiality_observed": checks["materiality_observed"],
            "observed_error_cells": checks["observed_error_cells"],
            "observed_error_cells_truncated": checks["observed_error_cells_truncated"],
            "missing_coordinates": checks["missing_coordinates"],
            "truncated_pages": checks["truncated_pages"],
            "rejected_page_count": len(receipt.rejected_attempts),
            "rejected_pages": [
                {
                    "range": item.range,
                    "revision": item.revision,
                    "revision_digest": item.revision_digest,
                    "observed_at": item.observed_at,
                    "recorded_at": item.recorded_at,
                    "reason": item.reason,
                }
                for item in receipt.rejected_attempts[-20:]
            ],
        }

        declared_exceptions = [
            cell for cell in receipt.error_cells if cell.error_code != "OK"
        ]
        assessed = [
            cell
            for cell in declared_exceptions
            if _assessment_key(receipt_id, cell.sheet, cell.cell)
            in self.config.assessments
        ]
        unassessed = [
            {"sheet": cell.sheet, "cell": cell.cell}
            for cell in declared_exceptions
            if _assessment_key(receipt_id, cell.sheet, cell.cell)
            not in self.config.assessments
        ]

        return {
            "receipt": {
                "receipt_id": receipt.receipt_id,
                "workbook_id": receipt.workbook_id,
                "revision": receipt.revision,
                "revision_digest": receipt.revision_digest,
                "base_revision": receipt.base_revision,
                "base_digest": receipt.base_digest,
                "changed_cells": [
                    cell.model_dump() for cell in receipt.changed_cells
                ],
                "truncated": receipt.truncated,
                "next_offset": receipt.next_offset,
                "observed_at": receipt.observed_at,
                "imported_at": receipt.imported_at,
            },
            "verification_state": receipt.verification_state,
            "verified_at": receipt.verified_at,
            "evidence": evidence,
            "cells": cells,
            "total_count": total_count,
            "page_offset": page_offset,
            "page_limit": page_limit,
            "truncated": next_offset is not None,
            "next_offset": next_offset,
            "assessment_progress": {
                "declared_count": len(declared_exceptions),
                "assessed_count": len(assessed),
                "unassessed_cells": unassessed,
            },
        }

    def _triage_payload(self, triage: TriageReceipt) -> dict:
        return {
            "receipt_id": triage.receipt_id,
            "workbook_id": triage.workbook_id,
            "base_revision": triage.base_revision,
            "base_digest": triage.base_digest,
            "revision": triage.revision,
            "revision_digest": triage.revision_digest,
            "request_id": triage.request_id,
            "target_range": triage.target_range,
            "exception_count": len(triage.exception_cells),
            "exception_cells": [cell.model_dump() for cell in triage.exception_cells],
            "repair_instructions": [
                instruction.model_dump() for instruction in triage.repair_instructions
            ],
            "truncated": triage.truncated,
            "next_offset": triage.next_offset,
            "issued_at": triage.issued_at,
            "status": triage.status,
            "withdrawn_at": triage.withdrawn_at,
            "withdrawal_reason": triage.withdrawal_reason,
        }

    @tool
    def classify_exception(
        self,
        receipt_id: str,
        sheet: str,
        cell: str,
        disposition: Disposition,
        reason_code: ReasonCode,
        new_formula: Optional[str] = None,
    ) -> dict:
        """Record the desk's triage decision for one declared error cell.

        The receipt must be VERIFIED, the coordinate must be one of its declared
        non-OK cells, and no triage for the same workbook, revision and digest may
        be published (withdraw it first). DELETED_SHEET_REFERENCE fits only #REF!
        and CIRCULAR_REFERENCE only CYCLE, both with FORMULA_REPLACEMENT, which
        requires a replacement formula that passes the desk's syntax parser (A1
        references with $ markers, sheet-qualified ranges, SUM/ROUND, numeric
        literals and + - * / ^ precedence); CYCLE_PEER_DEPENDENT fits only CYCLE
        and BLOCKED_BY_CYCLE only STALE_CACHE, both with DEPENDENCY_RESOLUTION and
        no formula. The formula is validated, stored trimmed and never evaluated.

        Args:
            receipt_id: Verified imported receipt whose declared cell is being
                classified, e.g. FB-ER-1043.
            sheet: Sheet of the declared cell, e.g. Summary or Reserve.
            cell: A1 coordinate as declared by the receipt, e.g. F17 or D812.
            disposition: FORMULA_REPLACEMENT or DEPENDENCY_RESOLUTION.
            reason_code: DELETED_SHEET_REFERENCE, CIRCULAR_REFERENCE,
                CYCLE_PEER_DEPENDENT or BLOCKED_BY_CYCLE, each legal only with its
                matching declared error_code and disposition.
            new_formula: Replacement formula text beginning with '=', e.g.
                =SUM(Rates!$C$101:$C$108); required for FORMULA_REPLACEMENT and
                omitted or null for DEPENDENCY_RESOLUTION.

        Returns:
            assessment (receipt, revision and digest, sheet, cell, error_code,
            disposition, reason_code, new_formula, assessed_at) plus progress
            (declared_count, assessed_count, unassessed_cells) over the declared
            set so a partial result is visible.
        """
        if _blank(receipt_id):
            return _error(
                "INVALID_ARGUMENT", "receipt_id must be a non-blank string", "receipt_id"
            )
        if _blank(sheet):
            return _error(
                "INVALID_ARGUMENT", "sheet must be a non-blank sheet name", "sheet"
            )
        if not _cell_ok(cell):
            return _error(
                "INVALID_ARGUMENT", "cell must be an A1 coordinate such as F17", "cell"
            )
        if not isinstance(disposition, str) or disposition not in DISPOSITIONS:
            return _error(
                "INVALID_ARGUMENT",
                "disposition must be FORMULA_REPLACEMENT or DEPENDENCY_RESOLUTION",
                "disposition",
            )
        if not isinstance(reason_code, str) or reason_code not in REASON_CODES:
            return _error(
                "INVALID_ARGUMENT",
                "reason_code must be DELETED_SHEET_REFERENCE, CIRCULAR_REFERENCE, "
                "CYCLE_PEER_DEPENDENT or BLOCKED_BY_CYCLE",
                "reason_code",
            )
        reason_rules = {
            "DELETED_SHEET_REFERENCE": ("#REF!", "FORMULA_REPLACEMENT"),
            "CIRCULAR_REFERENCE": ("CYCLE", "FORMULA_REPLACEMENT"),
            "CYCLE_PEER_DEPENDENT": ("CYCLE", "DEPENDENCY_RESOLUTION"),
            "BLOCKED_BY_CYCLE": ("STALE_CACHE", "DEPENDENCY_RESOLUTION"),
        }
        receipt = self.config.receipts.get(receipt_id)
        if receipt is None:
            return _error(
                "UNKNOWN_RECEIPT",
                f"receipt {receipt_id} has not been imported",
                "receipt_id",
            )
        if receipt.verification_state != "VERIFIED":
            return _error(
                "RECEIPT_NOT_VERIFIED",
                f"receipt {receipt_id} is {receipt.verification_state}; attach readback "
                f"evidence at {receipt.revision} digest {receipt.revision_digest} before "
                "classifying",
                "receipt_id",
            )
        declared = None
        for candidate in receipt.error_cells:
            if candidate.sheet == sheet and candidate.cell == cell:
                declared = candidate
                break
        if declared is None:
            listed = ", ".join(
                _coord(item.sheet, item.cell) for item in receipt.error_cells
            )
            return _error(
                "CELL_NOT_DECLARED",
                f"{_coord(sheet, cell)} is not a declared error cell of receipt "
                f"{receipt_id}; declared cells are {listed or 'none'}",
                "cell",
            )
        if declared.error_code == "OK":
            return _error(
                "CELL_NOT_EXCEPTION",
                f"receipt {receipt_id} declares {_coord(sheet, cell)} as OK; only "
                "declared #REF!, CYCLE and STALE_CACHE cells can be classified",
                "cell",
            )
        existing_triage = self._published_triage_for(receipt)
        if existing_triage is not None:
            return _error(
                "TRIAGE_ALREADY_PUBLISHED",
                f"triage {existing_triage.receipt_id} is published for "
                f"{receipt.revision} digest {receipt.revision_digest}; withdraw it before "
                "changing a classification",
                "receipt_id",
            )
        expected_code, expected_disposition = reason_rules[reason_code]
        if declared.error_code != expected_code:
            return _error(
                "REASON_MISMATCH",
                f"reason_code {reason_code} applies to {expected_code} cells, but receipt "
                f"{receipt_id} declares {_coord(sheet, cell)} as {declared.error_code}",
                "reason_code",
            )
        if disposition != expected_disposition:
            return _error(
                "REASON_MISMATCH",
                f"reason_code {reason_code} requires disposition {expected_disposition}",
                "disposition",
            )

        stored_formula: Optional[str] = None
        if disposition == "FORMULA_REPLACEMENT":
            if new_formula is None:
                return _error(
                    "FORMULA_REQUIRED",
                    "disposition FORMULA_REPLACEMENT requires a replacement new_formula",
                    "new_formula",
                )
            valid, message = _validate_formula(new_formula)
            if not valid:
                return _error("INVALID_FORMULA", message, "new_formula")
            stored_formula = new_formula.strip()
        elif new_formula is not None:
            if not isinstance(new_formula, str):
                return _error(
                    "INVALID_ARGUMENT", "new_formula must be a string or null", "new_formula"
                )
            if new_formula.strip():
                return _error(
                    "UNEXPECTED_FORMULA",
                    "disposition DEPENDENCY_RESOLUTION keeps the existing formula; "
                    "new_formula must be omitted or null",
                    "new_formula",
                )

        now = self._now()
        key = _assessment_key(receipt_id, sheet, cell)
        assessment = ExceptionAssessment(
            receipt_id=receipt_id,
            revision=receipt.revision,
            revision_digest=receipt.revision_digest,
            sheet=sheet,
            cell=cell,
            error_code=declared.error_code,
            disposition=disposition,
            reason_code=reason_code,
            new_formula=stored_formula,
            assessed_at=now,
        )
        self.config.assessments[key] = assessment

        declared_exceptions = [
            item for item in receipt.error_cells if item.error_code != "OK"
        ]
        unassessed = [
            {"sheet": item.sheet, "cell": item.cell}
            for item in declared_exceptions
            if _assessment_key(receipt_id, item.sheet, item.cell)
            not in self.config.assessments
        ]
        return {
            "assessment": assessment.model_dump(),
            "progress": {
                "declared_count": len(declared_exceptions),
                "assessed_count": len(declared_exceptions) - len(unassessed),
                "unassessed_cells": unassessed,
            },
        }

    @tool
    def publish_triage(
        self, request_id: str, receipt_id: str, target_range: str
    ) -> dict:
        """Publish the immutable triage receipt FC-TR-0720-NN for a verified receipt.

        Checks, without writing anything on failure: the request and receipt exist
        and share the workbook; target_range equals the request's scope; the
        receipt is VERIFIED and not truncated; no triage for the same workbook,
        revision and digest is currently published; any withdrawal is followed by
        a fresh VERIFIED pass; every declared non-OK cell has an assessment whose
        error_code matches and no assessment falls outside that set; and evidence
        observed an integer at Summary!F20. Materiality is copied from that
        observation, never assumed. The published content is immutable and never
        edits or recalculates the workbook.

        Args:
            request_id: The desk request the triage answers, e.g.
                CR-2026-0720-14, from list_calculation_requests.
            receipt_id: The VERIFIED imported receipt being triaged, e.g.
                FB-ER-1043.
            target_range: Must equal the request's target_range, Summary!F15:F20; a
                different value is refused rather than silently substituted.

        Returns:
            The published triage (receipt_id, workbook_id, base_revision and
            base_digest, revision and revision_digest, request_id, target_range,
            exception_count, exception_cells with materiality, repair_instructions,
            issued_at, status) plus request_status; read it back with read_triage.
        """
        if _blank(request_id):
            return _error(
                "INVALID_ARGUMENT", "request_id must be a non-blank string", "request_id"
            )
        if _blank(receipt_id):
            return _error(
                "INVALID_ARGUMENT", "receipt_id must be a non-blank string", "receipt_id"
            )
        if _blank(target_range):
            return _error(
                "INVALID_ARGUMENT", "target_range must be a non-blank range", "target_range"
            )
        request = self.config.requests.get(request_id)
        if request is None:
            return _error(
                "UNKNOWN_REQUEST",
                f"request {request_id} is not on this desk",
                "request_id",
            )
        receipt = self.config.receipts.get(receipt_id)
        if receipt is None:
            return _error(
                "UNKNOWN_RECEIPT",
                f"receipt {receipt_id} has not been imported",
                "receipt_id",
            )
        if receipt.workbook_id != request.workbook_id:
            return _error(
                "WORKBOOK_MISMATCH",
                f"receipt {receipt_id} is for workbook {receipt.workbook_id}, not "
                f"{request.workbook_id}",
                "receipt_id",
            )
        if target_range != request.target_range:
            return _error(
                "TARGET_RANGE_MISMATCH",
                f"target_range must equal the request scope {request.target_range}",
                "target_range",
            )
        if receipt.verification_state != "VERIFIED":
            return _error(
                "RECEIPT_NOT_VERIFIED",
                f"receipt {receipt_id} is {receipt.verification_state}; only a VERIFIED "
                "receipt can be published",
                "receipt_id",
            )
        if receipt.truncated or receipt.next_offset is not None:
            return _error(
                "RECEIPT_TRUNCATED",
                f"receipt {receipt_id} was paged by the producer, so its exception set "
                "could be short; a complete receipt is required",
                "receipt_id",
            )
        existing_triage = self._published_triage_for(receipt)
        if existing_triage is not None:
            return _error(
                "TRIAGE_ALREADY_PUBLISHED",
                f"triage {existing_triage.receipt_id} is already published for "
                f"{receipt.revision} digest {receipt.revision_digest}",
                "receipt_id",
            )

        withdrawn = [
            triage
            for triage in self.config.triages.values()
            if triage.request_id == request_id and triage.status == "WITHDRAWN"
        ]
        withdrawn.sort(key=lambda triage: triage.sequence)
        if withdrawn:
            latest = withdrawn[-1]
            if (
                latest.revision == receipt.revision
                and latest.revision_digest == receipt.revision_digest
                and receipt.verification_seq <= (latest.withdrawn_verification_seq or 0)
            ):
                return _error(
                    "REVERIFICATION_REQUIRED",
                    f"triage {latest.receipt_id} was withdrawn; republication needs a fresh "
                    f"VERIFIED pass of receipt {receipt_id} at {receipt.revision} digest "
                    f"{receipt.revision_digest} before a new FC-TR identifier is minted",
                    "receipt_id",
                )

        declared_exceptions = [
            item for item in receipt.error_cells if item.error_code != "OK"
        ]
        declared_keys = [(item.sheet, item.cell) for item in declared_exceptions]
        await_keys = [
            _assessment_key(receipt_id, sheet, cell) for sheet, cell in declared_keys
        ]
        unassessed = [
            _coord(sheet, cell)
            for (sheet, cell), key in zip(declared_keys, await_keys)
            if key not in self.config.assessments
        ]
        if unassessed:
            return _error(
                "ASSESSMENT_INCOMPLETE",
                f"receipt {receipt_id} declares {len(declared_keys)} error cells but "
                f"{len(unassessed)} are unassessed; missing " + ", ".join(unassessed),
                "receipt_id",
            )
        for (sheet, cell), key in zip(declared_keys, await_keys):
            assessment = self.config.assessments[key]
            expected = next(
                item.error_code
                for item in declared_exceptions
                if item.sheet == sheet and item.cell == cell
            )
            if assessment.error_code != expected:
                return _error(
                    "ASSESSMENT_MISMATCH",
                    f"assessment for {_coord(sheet, cell)} is {assessment.error_code} but "
                    f"receipt {receipt_id} declares {expected}",
                    "receipt_id",
                )
        stray = [
            assessment
            for assessment in self._assessments_for(receipt_id)
            if (assessment.sheet, assessment.cell) not in declared_keys
        ]
        if stray:
            return _error(
                "ASSESSMENT_MISMATCH",
                f"{len(stray)} assessment(s) for receipt {receipt_id} fall outside its "
                f"declared exception set (first {_coord(stray[0].sheet, stray[0].cell)})",
                "receipt_id",
            )

        pages = self._pages_for_receipt(receipt_id)
        checks = self._compute_checks(receipt, pages)
        materiality = checks["materiality_observed"]
        if materiality is None:
            return _error(
                "MATERIALITY_NOT_OBSERVED",
                f"no integer was observed at Summary!F20 in the evidence attached to "
                f"receipt {receipt_id}; attach a readback that carries the materiality "
                "cell before publishing",
                "receipt_id",
            )

        triage_id, sequence = self._next_triage_id()
        now = self._now()
        repair_instructions = []
        for sheet, cell in declared_keys:
            assessment = self.config.assessments[
                _assessment_key(receipt_id, sheet, cell)
            ]
            if assessment.disposition == "FORMULA_REPLACEMENT":
                repair_instructions.append(
                    RepairInstruction(
                        sheet=sheet,
                        cell=cell,
                        new_formula=assessment.new_formula or "",
                        reason_code=assessment.reason_code,
                    )
                )
        triage = TriageReceipt(
            receipt_id=triage_id,
            sequence=sequence,
            workbook_id=receipt.workbook_id,
            base_revision=receipt.revision,
            base_digest=receipt.revision_digest,
            revision=receipt.revision,
            revision_digest=receipt.revision_digest,
            request_id=request_id,
            target_range=request.target_range,
            exception_cells=[
                TriageExceptionCell(
                    sheet=sheet,
                    cell=cell,
                    error_code=next(
                        item.error_code
                        for item in declared_exceptions
                        if item.sheet == sheet and item.cell == cell
                    ),
                    materiality=materiality,
                )
                for sheet, cell in declared_keys
            ],
            repair_instructions=repair_instructions,
            truncated=False,
            next_offset=None,
            issued_at=now,
            status="PUBLISHED",
        )
        self.config.triages[triage_id] = triage
        request.status = "TRIAGED"
        request.triage_receipt_id = triage_id

        payload = self._triage_payload(triage)
        payload["request_status"] = request.status
        return payload

    @tool
    def read_triage(
        self,
        expected_revision_digest: str,
        receipt_id: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> dict:
        """Read a published triage receipt verbatim against its digest.

        Read-only and reproducible: repeated calls return identical content no
        matter what FormulaBook, FormulaSlice, FormulaHistory or FormulaDelivery
        did since publication. Supply exactly one of receipt_id or request_id (with
        request_id the most recent triage for that request is returned, withdrawn
        or not), and the digest the caller holds, which must equal the stored
        digest or the read is refused as STALE_DIGEST.

        Args:
            expected_revision_digest: The sha256:<64 hex> digest the caller holds
                for the triage's base revision; it must equal the stored digest.
            receipt_id: Published triage id, e.g. FC-TR-0720-03.
            request_id: Alternative lookup, e.g. CR-2026-0720-14.

        Returns:
            triage (receipt_id, workbook_id, base_revision and base_digest,
            revision and revision_digest, request_id, target_range,
            exception_count, exception_cells with materiality,
            repair_instructions, issued_at, status, withdrawn_at,
            withdrawal_reason) plus the current request block.
        """
        if not _digest_ok(expected_revision_digest):
            return _error(
                "INVALID_ARGUMENT",
                "expected_revision_digest must be sha256: followed by 64 lowercase hex "
                "characters",
                "expected_revision_digest",
            )
        if (receipt_id is None) == (request_id is None):
            return _error(
                "INVALID_ARGUMENT",
                "supply exactly one of receipt_id or request_id",
                "receipt_id" if receipt_id is None else "request_id",
            )
        triage: Optional[TriageReceipt] = None
        if receipt_id is not None:
            if _blank(receipt_id):
                return _error(
                    "INVALID_ARGUMENT",
                    "receipt_id must be a non-blank string",
                    "receipt_id",
                )
            triage = self.config.triages.get(receipt_id)
            if triage is None:
                return _error(
                    "NO_TRIAGE",
                    f"triage {receipt_id} has not been published",
                    "receipt_id",
                )
        else:
            if _blank(request_id):
                return _error(
                    "INVALID_ARGUMENT",
                    "request_id must be a non-blank string",
                    "request_id",
                )
            matches = [
                item
                for item in self.config.triages.values()
                if item.request_id == request_id
            ]
            matches.sort(key=lambda item: item.sequence)
            if not matches:
                return _error(
                    "NO_TRIAGE",
                    f"request {request_id} has no triage receipt",
                    "request_id",
                )
            triage = matches[-1]
        if expected_revision_digest != triage.revision_digest:
            return _error(
                "STALE_DIGEST",
                f"triage {triage.receipt_id} is stored at digest "
                f"{triage.revision_digest}, not the digest supplied",
                "expected_revision_digest",
            )
        request = self.config.requests.get(triage.request_id)
        return {
            "triage": self._triage_payload(triage),
            "request": {
                "request_id": triage.request_id,
                "status": request.status if request is not None else None,
                "target_range": request.target_range if request is not None else None,
                "requested_revision": (
                    request.requested_revision if request is not None else None
                ),
                "requested_revision_digest": (
                    request.requested_revision_digest if request is not None else None
                ),
            },
        }

    @tool
    def withdraw_triage(
        self, receipt_id: str, reason: str, acknowledged: bool
    ) -> dict:
        """Withdraw a published triage without rewriting its history.

        The published content (exception_cells, repair_instructions, digests,
        issued_at) is kept unchanged and stays readable through read_triage with
        status WITHDRAWN; the request returns to REOPENED and republication then
        needs a fresh VERIFIED pass and mints the next FC-TR-0720-NN identifier.
        Withdrawing touches nothing outside this member: it neither edits nor
        invalidates the peer workbook or any peer receipt.

        Args:
            receipt_id: The PUBLISHED triage to withdraw, e.g. FC-TR-0720-03.
            reason: Non-empty operator reason recorded with the withdrawal.
            acknowledged: Must be true; false is refused so withdrawal cannot
                happen by accident.

        Returns:
            receipt_id, workbook_id, revision, revision_digest, request_id,
            target_range, exception_count, status WITHDRAWN, issued_at,
            withdrawn_at, withdrawal_reason, request_status and reverify_required.
        """
        if not isinstance(acknowledged, bool) or not acknowledged:
            return _error(
                "ACKNOWLEDGEMENT_REQUIRED",
                "withdraw_triage requires acknowledged true",
                "acknowledged",
            )
        if _blank(receipt_id):
            return _error(
                "INVALID_ARGUMENT", "receipt_id must be a non-blank string", "receipt_id"
            )
        if _blank(reason):
            return _error(
                "INVALID_ARGUMENT",
                "reason must be a non-empty operator reason",
                "reason",
            )
        triage = self.config.triages.get(receipt_id)
        if triage is None:
            return _error(
                "UNKNOWN_TRIAGE",
                f"triage {receipt_id} has not been published",
                "receipt_id",
            )
        if triage.status != "PUBLISHED":
            return _error(
                "ALREADY_WITHDRAWN",
                f"triage {triage.receipt_id} was already withdrawn at "
                f"{triage.withdrawn_at}",
                "receipt_id",
            )
        sources = [
            candidate
            for candidate in self.config.receipts.values()
            if candidate.workbook_id == triage.workbook_id
            and candidate.revision == triage.revision
            and candidate.revision_digest == triage.revision_digest
        ]
        sources.sort(key=lambda item: (item.verification_seq, item.receipt_id))
        now = self._now()
        triage.status = "WITHDRAWN"
        triage.withdrawn_at = now
        triage.withdrawal_reason = reason.strip()
        triage.withdrawn_verification_seq = (
            sources[-1].verification_seq if sources else 0
        )
        request = self.config.requests.get(triage.request_id)
        if request is not None:
            request.status = "REOPENED"
            request.triage_receipt_id = triage.receipt_id
        return {
            "receipt_id": triage.receipt_id,
            "workbook_id": triage.workbook_id,
            "revision": triage.revision,
            "revision_digest": triage.revision_digest,
            "request_id": triage.request_id,
            "target_range": triage.target_range,
            "exception_count": len(triage.exception_cells),
            "status": triage.status,
            "issued_at": triage.issued_at,
            "withdrawn_at": triage.withdrawn_at,
            "withdrawal_reason": triage.withdrawal_reason,
            "request_status": request.status if request is not None else None,
            "reverify_required": True,
        }

    @tool
    def list_calculation_requests(
        self,
        page_offset: int = 0,
        page_limit: int = 20,
        status: Optional[RequestStatus] = None,
    ) -> dict:
        """List this desk's calculation requests with their live triage status.

        Read-only: never imports, verifies, classifies or publishes. Requests are
        ordered by opened_at then request_id, and an empty page is a successful
        result with requests [] and total_count 0, not an error.

        Args:
            page_offset: 0-based index of the first request row; defaults to 0.
            page_limit: Maximum rows to return, 1..50; defaults to 20.
            status: Optional filter, one of OPEN, TRIAGE_IN_PROGRESS, TRIAGED,
                REOPENED; omitted returns every status.

        Returns:
            requests (each with request_id, requested_revision and its digest,
            target_range, target_cell_count, status, imported_receipt_ids,
            triage_receipt_id) plus total_count, page_offset, page_limit,
            truncated and next_offset for the next page.
        """
        if not _is_int(page_offset) or page_offset < 0:
            return _error(
                "INVALID_ARGUMENT",
                "page_offset must be an integer >= 0",
                "page_offset",
            )
        if not _is_int(page_limit) or page_limit < 1 or page_limit > 50:
            return _error(
                "INVALID_ARGUMENT", "page_limit must be between 1 and 50", "page_limit"
            )
        if status is not None and (
            not isinstance(status, str) or status not in REQUEST_STATUSES
        ):
            return _error(
                "INVALID_ARGUMENT",
                "status must be one of OPEN, TRIAGE_IN_PROGRESS, TRIAGED, REOPENED",
                "status",
            )

        rows = sorted(
            self.config.requests.values(),
            key=lambda request: (request.opened_at, request.request_id),
        )
        if status is not None:
            rows = [request for request in rows if request.status == status]
        total_count = len(rows)
        page = rows[page_offset : page_offset + page_limit]
        next_index = page_offset + len(page)
        next_offset = next_index if next_index < total_count else None
        return {
            "requests": [self._request_row(request) for request in page],
            "total_count": total_count,
            "page_offset": page_offset,
            "page_limit": page_limit,
            "truncated": next_offset is not None,
            "next_offset": next_offset,
        }

    @tool
    def import_edit_receipt(
        self,
        receipt_id: str,
        workbook_id: str,
        revision: str,
        revision_digest: str,
        base_revision: str,
        base_digest: str,
        changed_cells: List[Dict[str, Primitive]],
        error_cells: List[Dict[str, Primitive]],
        truncated: bool,
        observed_at: str,
        next_offset: Optional[int] = None,
    ) -> dict:
        """Import a FormulaBook edit receipt as an immutable, digest-bound copy.

        The exception set that later classification and publication rely on comes
        from the producer, not from caller assertion. A truncated receipt can
        never verify or be triaged. Re-importing the same receipt_id at the same
        workbook, revision and digest is idempotent (duplicate true, no second
        copy, existing verification kept); the same receipt_id at a different
        digest is refused as RECEIPT_CONFLICT and leaves state untouched. This
        tool never verifies, classifies, edits or recalculates anything.

        Args:
            receipt_id: Producer receipt identifier, e.g. FB-ER-1043.
            workbook_id: Must be Q2R26; any other workbook is refused.
            revision: Revision the receipt describes, e.g. R1043.
            revision_digest: Receipt digest as sha256:<64 lowercase hex>, taken
                verbatim from FormulaBook and never assumed by the desk.
            base_revision: Revision the edit started from, e.g. R1042.
            base_digest: Digest of base_revision as sha256:<64 lowercase hex>.
            changed_cells: Declared edits, each {sheet, cell, before, after} with
                before/after a number or string.
            error_cells: Declared error cells, each {sheet, cell, error_code} with
                error_code one of #REF!, CYCLE, STALE_CACHE, OK.
            truncated: Whether FormulaBook paged the error cell list.
            observed_at: FormulaBook observation time as ISO 8601 date-time; later
                than the desk clock is refused.
            next_offset: Producer continuation offset when truncated; null means
                the list is complete.

        Returns:
            The stored receipt (receipt_id, revisions and digests, changed_cells,
            error_cells, observed_at, imported_at, verification_state
            UNVERIFIED, verified_at, evidence_id, duplicate). Feed receipt_id and
            revision_digest to attach_readback_evidence next.
        """
        for field_name, value in (
            ("receipt_id", receipt_id),
            ("workbook_id", workbook_id),
            ("revision", revision),
            ("revision_digest", revision_digest),
            ("base_revision", base_revision),
            ("base_digest", base_digest),
        ):
            if _blank(value):
                return _error(
                    "INVALID_ARGUMENT",
                    f"{field_name} must be a non-blank string",
                    field_name,
                )
        if workbook_id != WORKBOOK_ID:
            return _error(
                "INVALID_ARGUMENT",
                f"workbook_id must be {WORKBOOK_ID}",
                "workbook_id",
            )
        if not _revision_ok(revision):
            return _error(
                "INVALID_ARGUMENT",
                "revision must be an R-numbered revision such as R1043",
                "revision",
            )
        if not _revision_ok(base_revision):
            return _error(
                "INVALID_ARGUMENT",
                "base_revision must be an R-numbered revision such as R1042",
                "base_revision",
            )
        if not _digest_ok(revision_digest):
            return _error(
                "INVALID_ARGUMENT",
                "revision_digest must be sha256: followed by 64 lowercase hex characters",
                "revision_digest",
            )
        if not _digest_ok(base_digest):
            return _error(
                "INVALID_ARGUMENT",
                "base_digest must be sha256: followed by 64 lowercase hex characters",
                "base_digest",
            )
        if not isinstance(truncated, bool):
            return _error(
                "INVALID_ARGUMENT", "truncated must be a boolean", "truncated"
            )
        if next_offset is not None and (
            not _is_int(next_offset) or next_offset < 0
        ):
            return _error(
                "INVALID_ARGUMENT",
                "next_offset must be an integer >= 0 or null",
                "next_offset",
            )
        if _blank(observed_at):
            return _error(
                "INVALID_ARGUMENT",
                "observed_at must be an ISO 8601 date-time string",
                "observed_at",
            )
        try:
            observed_instant = _parse_instant(observed_at)
        except ValueError:
            return _error(
                "INVALID_ARGUMENT",
                "observed_at must be an ISO 8601 date-time string",
                "observed_at",
            )
        if observed_instant > self._desk_now():
            return _error(
                "INVALID_ARGUMENT",
                "observed_at must not be later than the desk clock",
                "observed_at",
            )

        if not isinstance(changed_cells, list):
            return _error(
                "INVALID_ARGUMENT", "changed_cells must be an array", "changed_cells"
            )
        parsed_changed: List[ChangedCell] = []
        seen_changed = []
        for index, item in enumerate(changed_cells):
            if not isinstance(item, dict):
                return _error(
                    "INVALID_ARGUMENT",
                    f"changed_cells[{index}] must be an object",
                    "changed_cells",
                )
            sheet = item.get("sheet")
            cell = item.get("cell")
            if _blank(sheet):
                return _error(
                    "INVALID_ARGUMENT",
                    f"changed_cells[{index}].sheet must be a non-blank sheet name",
                    "changed_cells",
                )
            if not _cell_ok(cell):
                return _error(
                    "INVALID_ARGUMENT",
                    f"changed_cells[{index}].cell must be an A1 coordinate such as C44",
                    "changed_cells",
                )
            for label in ("before", "after"):
                if label not in item or not _wire_scalar(item[label]):
                    return _error(
                        "INVALID_ARGUMENT",
                        f"changed_cells[{index}].{label} must be a number or a string",
                        "changed_cells",
                    )
            key = (sheet, cell)
            if key in seen_changed:
                return _error(
                    "INVALID_ARGUMENT",
                    f"changed_cells declares {_coord(sheet, cell)} more than once",
                    "changed_cells",
                )
            seen_changed.append(key)
            parsed_changed.append(
                ChangedCell(
                    sheet=sheet,
                    cell=cell,
                    before=item["before"],
                    after=item["after"],
                )
            )

        if not isinstance(error_cells, list):
            return _error(
                "INVALID_ARGUMENT", "error_cells must be an array", "error_cells"
            )
        parsed_errors: List[DeclaredErrorCell] = []
        seen_errors = []
        for index, item in enumerate(error_cells):
            if not isinstance(item, dict):
                return _error(
                    "INVALID_ARGUMENT",
                    f"error_cells[{index}] must be an object",
                    "error_cells",
                )
            sheet = item.get("sheet")
            cell = item.get("cell")
            code = item.get("error_code")
            if _blank(sheet):
                return _error(
                    "INVALID_ARGUMENT",
                    f"error_cells[{index}].sheet must be a non-blank sheet name",
                    "error_cells",
                )
            if not _cell_ok(cell):
                return _error(
                    "INVALID_ARGUMENT",
                    f"error_cells[{index}].cell must be an A1 coordinate such as F17",
                    "error_cells",
                )
            if not isinstance(code, str) or code not in ERROR_CODES:
                return _error(
                    "INVALID_ARGUMENT",
                    f"error_cells[{index}].error_code must be one of #REF!, CYCLE, "
                    "STALE_CACHE, OK",
                    "error_cells",
                )
            key = (sheet, cell)
            if key in seen_errors:
                return _error(
                    "INVALID_ARGUMENT",
                    f"error_cells declares {_coord(sheet, cell)} more than once",
                    "error_cells",
                )
            seen_errors.append(key)
            parsed_errors.append(
                DeclaredErrorCell(sheet=sheet, cell=cell, error_code=code)
            )

        existing = self.config.receipts.get(receipt_id)
        if existing is not None:
            if (
                existing.workbook_id == workbook_id
                and existing.revision == revision
                and existing.revision_digest == revision_digest
            ):
                return {
                    "receipt_id": existing.receipt_id,
                    "workbook_id": existing.workbook_id,
                    "revision": existing.revision,
                    "revision_digest": existing.revision_digest,
                    "base_revision": existing.base_revision,
                    "base_digest": existing.base_digest,
                    "changed_cells": [cell.model_dump() for cell in existing.changed_cells],
                    "error_cells": [cell.model_dump() for cell in existing.error_cells],
                    "truncated": existing.truncated,
                    "next_offset": existing.next_offset,
                    "observed_at": existing.observed_at,
                    "imported_at": existing.imported_at,
                    "verification_state": existing.verification_state,
                    "verified_at": existing.verified_at,
                    "evidence_id": existing.evidence_id,
                    "duplicate": True,
                }
            return _error(
                "RECEIPT_CONFLICT",
                f"receipt {receipt_id} is already imported at revision "
                f"{existing.revision} digest {existing.revision_digest} and cannot be "
                f"re-imported as {revision} digest {revision_digest}",
                "revision_digest",
            )

        now = self._now()
        receipt = EditReceipt(
            receipt_id=receipt_id,
            workbook_id=workbook_id,
            revision=revision,
            revision_digest=revision_digest,
            base_revision=base_revision,
            base_digest=base_digest,
            changed_cells=parsed_changed,
            error_cells=parsed_errors,
            truncated=truncated,
            next_offset=next_offset,
            observed_at=observed_at,
            imported_at=now,
            request_id=self._request_id_for_workbook(workbook_id),
        )
        self.config.receipts[receipt_id] = receipt
        request = self.config.requests.get(receipt.request_id or "")
        if request is not None and receipt_id not in request.imported_receipt_ids:
            request.imported_receipt_ids.append(receipt_id)

        return {
            "receipt_id": receipt.receipt_id,
            "workbook_id": receipt.workbook_id,
            "revision": receipt.revision,
            "revision_digest": receipt.revision_digest,
            "base_revision": receipt.base_revision,
            "base_digest": receipt.base_digest,
            "changed_cells": [cell.model_dump() for cell in receipt.changed_cells],
            "error_cells": [cell.model_dump() for cell in receipt.error_cells],
            "truncated": receipt.truncated,
            "next_offset": receipt.next_offset,
            "observed_at": receipt.observed_at,
            "imported_at": receipt.imported_at,
            "verification_state": receipt.verification_state,
            "verified_at": receipt.verified_at,
            "evidence_id": receipt.evidence_id,
            "duplicate": False,
        }


DATABASE_SCHEMA = [
    CalculationRequest,
    ChangedCell,
    DeclaredErrorCell,
    StaleAttempt,
    RejectedPage,
    EditReceipt,
    EvidenceRow,
    ReadbackPage,
    ExceptionAssessment,
    TriageExceptionCell,
    RepairInstruction,
    TriageReceipt,
    MainModel,
]

TOOL_CLASS = FormulaCalc
