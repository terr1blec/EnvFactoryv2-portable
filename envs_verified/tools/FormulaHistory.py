"""FormulaHistory: Harborline Mutual model audit of FormulaBook edit receipts for Q2R26."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from typing import Annotated, Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


WORKBOOK_ID = "Q2R26"
ANCHOR_REVISION = "R1042"
ANCHOR_BASE_REVISION = "R1041"
ANCHOR_DIGEST = (
    "sha256:5b7a1c9e4d2f8076a3c6e1b9f0d4a7c2e8b5f3a1c6d9e2b7f4a8c0d1e5b9f2a7"
)
OPENING_TIME = "2026-07-20T14:00:00+00:00"
WINDOW_START = "2026-07-20T14:00:00+00:00"
WINDOW_END = "2026-07-21T21:00:00+00:00"
AUDIT_REVIEW_ID = "FH-AR-1044"
AUDIT_ACTOR_ID = "d.reyes"
CLOSE_REVISIONS = ("R1043", "R1044")
DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
A1_RE = re.compile(r"^[A-Z]{1,3}[1-9][0-9]{0,6}$")
REVISION_RE = re.compile(r"^R[0-9]{4}$")
DIGEST_SALT = "harborline/q2r26/revision-diff"
FINGERPRINT_SALT = "harborline/q2r26/audit-evidence"

AUTHORING_POLICY = {
    "seed": ["/approvals", "/roster"],
    "advance": [
        "/approvals/*/status",
        "/approvals/*/revoked_at",
        "/approvals/*/revoked_by",
    ],
    "protected": [
        "/current_time",
        "/workbook_id",
        "/audit_actor_id",
        "/receipts",
        "/diff_readbacks",
        "/check_runs",
        "/audit_reviews",
        "/revision_bindings",
    ],
    "collections": {},
}


class ChangedCell(BaseModel):
    """One declared cell change as carried on a FormulaBook receipt."""

    sheet: str = Field(description="Worksheet name, for example Inputs.")
    cell: str = Field(description="A1 coordinate inside the sheet, for example C44.")
    before: Optional[Union[int, float, str]] = Field(
        default=None, description="Prior value: a number, formula text, or null."
    )
    after: Optional[Union[int, float, str]] = Field(
        default=None, description="New value: a number, formula text, or null."
    )


class CellRef(BaseModel):
    """An A1 coordinate pair used by findings and undeclared-cell lists."""

    sheet: str
    cell: str


class EditReceiptImport(BaseModel):
    """History's immutable local copy of one FormulaBook edit receipt."""

    receipt_id: str
    workbook_id: str
    revision: str
    revision_digest: str
    base_revision: str
    base_digest: str
    edit_set_id: Literal["ES-2026-0720-A", "ES-2026-0720-B"]
    actor_id: str
    approval_id: str
    changed_cells: List[ChangedCell] = Field(default_factory=list)
    truncated: bool = False
    next_offset: Optional[int] = None
    issued_at: str
    imported_at: str
    voided: bool = False
    voided_at: Optional[str] = None
    void_reason: Optional[Literal["TRANSCRIPTION_ERROR", "WRONG_RECEIPT"]] = None


class DiffRow(BaseModel):
    """One producer revision-diff row, classified by the producer."""

    sheet: str
    cell: str
    change_class: Literal["DECLARED_EDIT", "RECALCULATED_DEPENDENT"]
    before_digest: str
    after_digest: str


class DiffReadback(BaseModel):
    """One stored bounded page of FormulaBook revision-diff evidence."""

    workbook_id: str
    revision: str
    revision_digest: str
    page_offset: int
    page_limit: int
    rows: List[DiffRow] = Field(default_factory=list)
    row_count: int = 0
    declared_row_count: int = 0
    dependent_row_count: int = 0
    page_row_count: int = 0
    truncated: bool = False
    next_offset: Optional[int] = None
    captured_at: str


class ApprovalRecord(BaseModel):
    """Local reference copy of a change approval and its current status."""

    approval_id: str
    workbook_id: str
    status: Literal["APPROVED", "REVOKED", "DRAFT"]
    declared_changes: List[ChangedCell] = Field(default_factory=list)
    decided_at: str
    revoked_at: Optional[str] = None
    revoked_by: Optional[str] = None


class ActorRosterEntry(BaseModel):
    """Staff roster entry backing the separation-of-duties check."""

    actor_id: str
    role: Literal[
        "MODEL_STEWARD",
        "CALC_ANALYST",
        "COVERAGE_REVIEWER",
        "AUDIT_REVIEWER",
        "RELEASE_CHAIR",
    ]
    edit_authorized: bool = False


class RevisionBinding(BaseModel):
    """History's mirror of one Q2R26 revision: its digest of record and base link."""

    revision: str
    base_revision: Optional[str] = None
    revision_digest: Optional[str] = None
    binding_source: Optional[Literal["OPENING_RECORD", "IMPORTED_RECEIPT"]] = None
    edit_set_id: Optional[Literal["ES-2026-0720-A", "ES-2026-0720-B"]] = None
    declared_cells: List[CellRef] = Field(default_factory=list)
    dependent_row_count: int = 0
    diff_row_count: int = 0


class ReadbackSummary(BaseModel):
    """Per-revision readback tally supporting a verdict."""

    rows_read: int = 0
    declared_row_count: int = 0
    dependent_row_count: int = 0
    complete: bool = False


class AuditFinding(BaseModel):
    """One check result inside an audit run or an issued review."""

    check: Literal[
        "RECEIPT_PRESENT",
        "CHAIN",
        "DIGEST_MATCH",
        "HEAD_BINDING",
        "APPROVAL",
        "ACTOR_AUTHORITY",
        "DECLARED_CELLS",
        "READBACK_COMPLETE",
    ]
    subject: str
    outcome: Literal["PASS", "FAIL"]
    reason_code: Optional[str] = None
    detail: str = ""


class CheckRun(BaseModel):
    """Persisted result of one audit check, with its evidence fingerprint."""

    workbook_id: str
    revision: str
    revision_digest: str
    audit_state: Literal["CLEAR", "GAP"]
    checked_receipts: List[str] = Field(default_factory=list)
    approval_id: str = ""
    undeclared_cells: List[CellRef] = Field(default_factory=list)
    findings: List[AuditFinding] = Field(default_factory=list)
    gap_reasons: List[str] = Field(default_factory=list)
    rows_read: int = 0
    pages_read: int = 0
    checked_at: str
    evidence_fingerprint: str = ""
    readback: Dict[str, ReadbackSummary] = Field(default_factory=dict)


class AuditReview(BaseModel):
    """The issued, frozen FH-AR-1044 audit receipt."""

    receipt_id: str
    workbook_id: str
    revision: str
    revision_digest: str
    audit_state: Literal["CLEAR", "GAP"]
    checked_receipts: List[str] = Field(default_factory=list)
    approval_id: str = ""
    undeclared_cells: List[CellRef] = Field(default_factory=list)
    issued_at: str
    findings: List[AuditFinding] = Field(default_factory=list)
    rows_read: int = 0
    pages_read: int = 0
    readback: Dict[str, ReadbackSummary] = Field(default_factory=dict)
    terminal: bool = True
    evidence_fingerprint: str = ""


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    payload: Dict[str, str] = {"code": code, "message": message}
    if field:
        payload["field"] = field
    return {"error": payload}


def _parse_instant(value: object) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _page_args(
    page_offset: Optional[int], page_limit: Optional[int], default_limit: int
) -> Tuple[Optional[int], Optional[int], Optional[dict]]:
    offset = 0 if page_offset is None else page_offset
    limit = default_limit if page_limit is None else page_limit
    if isinstance(offset, bool) or not isinstance(offset, int):
        return None, None, _err("INVALID_PAGE", "page_offset must be an integer", "page_offset")
    if offset < 0:
        return None, None, _err("INVALID_PAGE", "page_offset must be zero or greater", "page_offset")
    if isinstance(limit, bool) or not isinstance(limit, int):
        return None, None, _err("INVALID_PAGE", "page_limit must be an integer", "page_limit")
    if limit < 1 or limit > 200:
        return None, None, _err("INVALID_PAGE", "page_limit must be between 1 and 200", "page_limit")
    return offset, limit, None


def _validate_changed_cells(values: object) -> Tuple[Optional[List[ChangedCell]], Optional[dict]]:
    if not isinstance(values, list):
        return None, _err(
            "INVALID_ARGUMENT",
            "changed_cells must be a JSON array of {sheet, cell, before, after} objects",
            "changed_cells",
        )
    if not values:
        return None, _err(
            "INVALID_CHANGED_CELLS",
            "changed_cells must declare at least one changed cell",
            "changed_cells",
        )
    cells: List[ChangedCell] = []
    for index, raw in enumerate(values):
        if not isinstance(raw, dict):
            return None, _err(
                "INVALID_ARGUMENT", f"changed_cells[{index}] must be a JSON object", "changed_cells"
            )
        sheet = raw.get("sheet")
        cell = raw.get("cell")
        if not isinstance(sheet, str) or not sheet:
            return None, _err(
                "INVALID_CELL",
                f"changed_cells[{index}].sheet must be a non-empty sheet name such as Inputs",
                "changed_cells",
            )
        if not isinstance(cell, str) or not A1_RE.match(cell):
            return None, _err(
                "INVALID_CELL",
                f"changed_cells[{index}].cell {cell!r} is not an A1 coordinate such as C44 or D812",
                "changed_cells",
            )
        values_ok = True
        for label in ("before", "after"):
            value = raw.get(label)
            if value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float, str)):
                values_ok = False
        if not values_ok:
            return None, _err(
                "INVALID_CHANGE_VALUE",
                f"changed_cells[{index}].before/after must be each a number, a string or null",
                "changed_cells",
            )
        cells.append(
            ChangedCell(
                sheet=sheet,
                cell=cell,
                before=raw.get("before"),
                after=raw.get("after"),
            )
        )
    return cells, None


def _normalise_value(value: Optional[Union[int, float, str]]) -> object:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return float(value)
    return value


def _same_receipt(stored: EditReceiptImport, probe: EditReceiptImport) -> bool:
    if (
        stored.workbook_id != probe.workbook_id
        or stored.revision != probe.revision
        or stored.revision_digest != probe.revision_digest
        or stored.base_revision != probe.base_revision
        or stored.base_digest != probe.base_digest
        or stored.edit_set_id != probe.edit_set_id
        or stored.actor_id != probe.actor_id
        or stored.approval_id != probe.approval_id
        or stored.truncated != probe.truncated
        or stored.next_offset != probe.next_offset
    ):
        return False
    stored_instant = _parse_instant(stored.issued_at)
    probe_instant = _parse_instant(probe.issued_at)
    if stored_instant is None or probe_instant is None or stored_instant != probe_instant:
        return False
    stored_cells = [
        (c.sheet, c.cell, _normalise_value(c.before), _normalise_value(c.after))
        for c in stored.changed_cells
    ]
    probe_cells = [
        (c.sheet, c.cell, _normalise_value(c.before), _normalise_value(c.after))
        for c in probe.changed_cells
    ]
    return stored_cells == probe_cells


def _content_digest(*parts: str) -> str:
    raw = "|".join((DIGEST_SALT,) + parts)
    return "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _revision_number(revision: str) -> int:
    if REVISION_RE.match(revision):
        return int(revision[1:])
    return -1


def _dependent_coords(revision: str, count: int) -> List[Tuple[str, str]]:
    if revision == "R1043":
        coords: List[Tuple[str, str]] = [("Reserve", f"D{row}") for row in range(2, 1002)]
        coords += [("Reserve", f"E{row}") for row in range(2, 1002)]
        coords.append(("Summary", "F15"))
    elif revision == "R1044":
        coords = [("Reserve", "E812"), ("Summary", "F15"), ("Summary", "F16"), ("Summary", "F18")]
    else:
        coords = []
    if count <= len(coords):
        return coords[:count]
    return coords + [("Reserve", f"AB{index}") for index in range(count - len(coords))]


def _resolve_current_instant(config: "FormulaHistoryState") -> Optional[datetime]:
    return _parse_instant(config.current_time)


def _opening_approvals() -> Dict[str, ApprovalRecord]:
    return {
        "CHG-8841": ApprovalRecord(
            approval_id="CHG-8841",
            workbook_id=WORKBOOK_ID,
            status="APPROVED",
            declared_changes=[
                ChangedCell(sheet="Inputs", cell="C44", before=0.031, after=0.0325)
            ],
            decided_at="2026-07-17T19:00:00+00:00",
            revoked_at=None,
            revoked_by=None,
        ),
        "CHG-8838": ApprovalRecord(
            approval_id="CHG-8838",
            workbook_id=WORKBOOK_ID,
            status="REVOKED",
            declared_changes=[
                ChangedCell(sheet="Summary", cell="F20", before=475000, after=500000)
            ],
            decided_at="2026-06-18T18:00:00+00:00",
            revoked_at="2026-07-15T20:00:00+00:00",
            revoked_by="r.lindqvist",
        ),
    }


def _opening_roster() -> Dict[str, ActorRosterEntry]:
    return {
        "m.okafor": ActorRosterEntry(
            actor_id="m.okafor", role="MODEL_STEWARD", edit_authorized=True
        ),
        "c.nguyen": ActorRosterEntry(
            actor_id="c.nguyen", role="CALC_ANALYST", edit_authorized=False
        ),
        "s.patel": ActorRosterEntry(
            actor_id="s.patel", role="COVERAGE_REVIEWER", edit_authorized=False
        ),
        "d.reyes": ActorRosterEntry(
            actor_id="d.reyes", role="AUDIT_REVIEWER", edit_authorized=False
        ),
        "r.lindqvist": ActorRosterEntry(
            actor_id="r.lindqvist", role="RELEASE_CHAIR", edit_authorized=False
        ),
    }


def _opening_bindings() -> Dict[str, RevisionBinding]:
    return {
        "R1042": RevisionBinding(
            revision="R1042",
            base_revision=ANCHOR_BASE_REVISION,
            revision_digest=ANCHOR_DIGEST,
            binding_source="OPENING_RECORD",
            edit_set_id=None,
            declared_cells=[],
            dependent_row_count=0,
            diff_row_count=0,
        ),
        "R1043": RevisionBinding(
            revision="R1043",
            base_revision="R1042",
            revision_digest=None,
            binding_source=None,
            edit_set_id="ES-2026-0720-A",
            declared_cells=[CellRef(sheet="Inputs", cell="C44")],
            dependent_row_count=2001,
            diff_row_count=2002,
        ),
        "R1044": RevisionBinding(
            revision="R1044",
            base_revision="R1043",
            revision_digest=None,
            binding_source=None,
            edit_set_id="ES-2026-0720-B",
            declared_cells=[
                CellRef(sheet="Reserve", cell="D812"),
                CellRef(sheet="Summary", cell="F17"),
            ],
            dependent_row_count=4,
            diff_row_count=6,
        ),
    }


class FormulaHistoryState(BaseModel):
    """Complete state of the FormulaHistory audit record."""

    current_time: str = OPENING_TIME
    workbook_id: str = WORKBOOK_ID
    audit_actor_id: str = AUDIT_ACTOR_ID
    approvals: Dict[str, ApprovalRecord] = Field(default_factory=_opening_approvals)
    roster: Dict[str, ActorRosterEntry] = Field(default_factory=_opening_roster)
    revision_bindings: Dict[str, RevisionBinding] = Field(default_factory=_opening_bindings)
    receipts: Dict[str, EditReceiptImport] = Field(default_factory=dict)
    diff_readbacks: Dict[str, DiffReadback] = Field(default_factory=dict)
    check_runs: Dict[str, CheckRun] = Field(default_factory=dict)
    audit_reviews: Dict[str, AuditReview] = Field(default_factory=dict)


class FormulaHistory:
    """Harborline Mutual model-audit record for the Q2R26 reserve close."""

    def __init__(self, config: dict):
        self.config = FormulaHistoryState(**config)

    # ------------------------------------------------------------------ helpers

    def _diff_rows_for(self, revision: str) -> List[DiffRow]:
        binding = self.config.revision_bindings.get(revision)
        if binding is None:
            return []
        rows: List[DiffRow] = []
        for ref in sorted(binding.declared_cells, key=lambda item: (item.sheet, item.cell)):
            rows.append(
                DiffRow(
                    sheet=ref.sheet,
                    cell=ref.cell,
                    change_class="DECLARED_EDIT",
                    before_digest=_content_digest(revision, ref.sheet, ref.cell, "before"),
                    after_digest=_content_digest(revision, ref.sheet, ref.cell, "after"),
                )
            )
        for sheet, cell in _dependent_coords(revision, binding.dependent_row_count):
            rows.append(
                DiffRow(
                    sheet=sheet,
                    cell=cell,
                    change_class="RECALCULATED_DEPENDENT",
                    before_digest=_content_digest(revision, sheet, cell, "before"),
                    after_digest=_content_digest(revision, sheet, cell, "after"),
                )
            )
        return rows

    def _readback_key(self, revision: str, digest: str, offset: int, limit: int) -> str:
        return f"{revision}|{digest}|{offset}|{limit}"

    def _active_receipts(self) -> Dict[str, EditReceiptImport]:
        active: Dict[str, EditReceiptImport] = {}
        for receipt in self.config.receipts.values():
            if receipt.voided or receipt.workbook_id != self.config.workbook_id:
                continue
            active[receipt.revision] = receipt
        return active

    def _head_revision(self) -> Optional[str]:
        bound = [
            revision
            for revision, binding in self.config.revision_bindings.items()
            if binding.revision_digest is not None and revision in CLOSE_REVISIONS
        ]
        if not bound:
            return None
        return max(bound, key=_revision_number)

    def _evidence_fingerprint(self) -> str:
        active = sorted(self._active_receipts().values(), key=lambda item: item.receipt_id)
        receipt_payload = []
        for receipt in active:
            receipt_payload.append(
                {
                    "receipt_id": receipt.receipt_id,
                    "revision": receipt.revision,
                    "revision_digest": receipt.revision_digest,
                    "base_revision": receipt.base_revision,
                    "base_digest": receipt.base_digest,
                    "edit_set_id": receipt.edit_set_id,
                    "actor_id": receipt.actor_id,
                    "approval_id": receipt.approval_id,
                    "truncated": receipt.truncated,
                    "changed_cells": [
                        [cell.sheet, cell.cell, cell.before, cell.after]
                        for cell in receipt.changed_cells
                    ],
                }
            )
        approval_payload = [
            [
                approval_id,
                record.status,
                record.revoked_at,
                record.workbook_id,
                [[c.sheet, c.cell, c.before, c.after] for c in record.declared_changes],
            ]
            for approval_id, record in sorted(self.config.approvals.items())
        ]
        raw = json.dumps(
            {
                "salt": FINGERPRINT_SALT,
                "receipts": receipt_payload,
                "approvals": approval_payload,
            },
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _receipt_sort_key(self, receipt: EditReceiptImport) -> Tuple[float, str]:
        instant = _parse_instant(receipt.imported_at)
        return (instant.timestamp() if instant is not None else 0.0, receipt.receipt_id)

    # -------------------------------------------------------------------- tools

    @tool
    def import_edit_receipt(
        self,
        workbook_id: str,
        revision: str,
        revision_digest: str,
        base_revision: str,
        base_digest: str,
        receipt_id: str,
        edit_set_id: Literal["ES-2026-0720-A", "ES-2026-0720-B"],
        actor_id: str,
        approval_id: str,
        changed_cells: List[Dict[str, Union[int, float, str, None]]],
        truncated: bool,
        next_offset: Optional[int],
        issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Import one FormulaBook edit receipt into History's immutable evidence store.

        The receipt is copied verbatim (FB-ER-1043 for R1043, FB-ER-1044 for R1044) and its
        revision_digest becomes the digest of record for that revision; no chain, approval or
        authority verdict is made here, and an identical repeat import writes nothing.

        Args:
            workbook_id: Workbook the receipt applies to; only Q2R26 is accepted.
            revision: Revision the edit produced, R1043 or R1044.
            revision_digest: Producer digest of the new revision, 'sha256:' plus 64 lowercase hex.
            base_revision: Predecessor revision the edit was applied to, for example R1042.
            base_digest: Producer digest of the base revision, 'sha256:' plus 64 lowercase hex.
            receipt_id: Producer receipt id such as FB-ER-1043; also the de-duplication key.
            edit_set_id: Approved edit set, ES-2026-0720-A or ES-2026-0720-B.
            actor_id: Staff id of the editor who applied the edit, for example m.okafor.
            approval_id: Approval cited for the change, CHG-8841 in the normal path.
            changed_cells: Declared changes as objects {sheet, cell, before, after} with A1 cells
                and number, formula text or null values; at least one is required.
            truncated: Producer flag saying the receipt's own change list was cut short.
            next_offset: Producer's next page offset for the receipt payload, or null when complete.
            issued_at: RFC 3339 instant FormulaBook issued the receipt; not later than current_time.

        Returns:
            dict with receipt (the stored copy), duplicate (true when an identical receipt was
            already held) and producer_digest, the digest now bound to that revision.
        """
        text_fields = (
            ("workbook_id", workbook_id),
            ("revision", revision),
            ("revision_digest", revision_digest),
            ("base_revision", base_revision),
            ("base_digest", base_digest),
            ("receipt_id", receipt_id),
            ("edit_set_id", edit_set_id),
            ("actor_id", actor_id),
            ("approval_id", approval_id),
            ("issued_at", issued_at),
        )
        for name, value in text_fields:
            if not isinstance(value, str):
                return _err("INVALID_ARGUMENT", f"{name} must be a JSON string", name)
        if not isinstance(truncated, bool):
            return _err("INVALID_ARGUMENT", "truncated must be a JSON boolean", "truncated")
        if workbook_id != WORKBOOK_ID:
            return _err(
                "UNKNOWN_WORKBOOK",
                f"workbook {workbook_id!r} is outside this close; the only workbook is {WORKBOOK_ID}",
                "workbook_id",
            )
        if revision not in CLOSE_REVISIONS:
            return _err(
                "UNKNOWN_REVISION",
                f"revision {revision!r} is outside the R1043/R1044 close chain",
                "revision",
            )
        if not DIGEST_RE.match(revision_digest):
            return _err(
                "INVALID_DIGEST",
                "revision_digest must be 'sha256:' followed by 64 lowercase hex characters",
                "revision_digest",
            )
        if not DIGEST_RE.match(base_digest):
            return _err(
                "INVALID_DIGEST",
                "base_digest must be 'sha256:' followed by 64 lowercase hex characters",
                "base_digest",
            )
        if not REVISION_RE.match(base_revision):
            return _err(
                "INVALID_BASE_REVISION",
                "base_revision must look like R1042",
                "base_revision",
            )
        if receipt_id == "":
            return _err("INVALID_RECEIPT_ID", "receipt_id must not be empty", "receipt_id")
        if edit_set_id not in ("ES-2026-0720-A", "ES-2026-0720-B"):
            return _err(
                "UNKNOWN_EDIT_SET",
                "edit_set_id must be ES-2026-0720-A or ES-2026-0720-B",
                "edit_set_id",
            )
        if next_offset is not None:
            if isinstance(next_offset, bool) or not isinstance(next_offset, int):
                return _err(
                    "INVALID_ARGUMENT", "next_offset must be an integer or null", "next_offset"
                )
            if next_offset < 0:
                return _err("INVALID_PAGE", "next_offset must be zero or greater", "next_offset")
        issued_instant = _parse_instant(issued_at)
        if issued_instant is None:
            return _err(
                "INVALID_ARGUMENT",
                "issued_at must be an RFC 3339 date-time such as 2026-07-20T14:22:00Z",
                "issued_at",
            )
        now = _resolve_current_instant(self.config)
        if now is None:
            return _err(
                "CLOCK_UNAVAILABLE",
                "current_time in state is not a valid RFC 3339 instant",
                "issued_at",
            )
        if issued_instant > now:
            return _err(
                "FUTURE_ISSUED_AT",
                f"issued_at {issued_at} is later than the current model time {self.config.current_time}",
                "issued_at",
            )
        cells, cells_error = _validate_changed_cells(changed_cells)
        if cells_error is not None:
            return cells_error

        existing = self.config.receipts.get(receipt_id)
        binding = self.config.revision_bindings[revision]
        if existing is not None:
            if existing.voided:
                return _err(
                    "RECEIPT_VOIDED",
                    f"{receipt_id} was voided on {existing.voided_at}; import the corrected "
                    "FormulaBook receipt under its new receipt id",
                    "receipt_id",
                )
            probe = EditReceiptImport(
                receipt_id=receipt_id,
                workbook_id=workbook_id,
                revision=revision,
                revision_digest=revision_digest,
                base_revision=base_revision,
                base_digest=base_digest,
                edit_set_id=edit_set_id,
                actor_id=actor_id,
                approval_id=approval_id,
                changed_cells=cells,
                truncated=truncated,
                next_offset=next_offset,
                issued_at=issued_at,
                imported_at=existing.imported_at,
            )
            if _same_receipt(existing, probe):
                return {
                    "receipt": existing.model_dump(),
                    "duplicate": True,
                    "producer_digest": binding.revision_digest,
                }
            return _err(
                "RECEIPT_CONFLICT",
                f"{receipt_id} is already imported with different content; void the import "
                "before importing a corrected copy",
                "receipt_id",
            )
        for other in self.config.receipts.values():
            if not other.voided and other.revision == revision:
                return _err(
                    "RECEIPT_EXISTS_FOR_REVISION",
                    f"revision {revision} already holds the active receipt {other.receipt_id}; "
                    f"void that import before importing another receipt for {revision}",
                    "revision",
                )

        receipt = EditReceiptImport(
            receipt_id=receipt_id,
            workbook_id=workbook_id,
            revision=revision,
            revision_digest=revision_digest,
            base_revision=base_revision,
            base_digest=base_digest,
            edit_set_id=edit_set_id,
            actor_id=actor_id,
            approval_id=approval_id,
            changed_cells=cells,
            truncated=truncated,
            next_offset=next_offset,
            issued_at=issued_at,
            imported_at=self.config.current_time,
        )
        self.config.receipts[receipt_id] = receipt
        binding.revision_digest = revision_digest
        binding.binding_source = "IMPORTED_RECEIPT"
        binding.edit_set_id = edit_set_id
        return {
            "receipt": receipt.model_dump(),
            "duplicate": False,
            "producer_digest": binding.revision_digest,
        }

    @tool
    def list_receipt_inbox(
        self,
        page_offset: Optional[int] = None,
        page_limit: Optional[int] = None,
    ) -> dict:
        """List the edit receipts History actually holds, newest import last, in bounded pages.

        Read-only discovery for FB-ER-1043 and FB-ER-1044: the default page returns at most one
        receipt with truncated=true and no warning text, so an operator must page to see the full
        inbox. Voided receipts stay visible.

        Args:
            page_offset: Zero-based index of the first receipt to return; defaults to 0.
            page_limit: Maximum receipts to return, 1 to 200; defaults to 1, deliberately short.

        Returns:
            dict with rows (receipt objects ordered by imported_at then receipt_id), row_count for
            this page, total_count for the inbox, truncated, and next_offset to request next
            (null on the final page).
        """
        offset, limit, page_error = _page_args(page_offset, page_limit, 1)
        if page_error is not None:
            return page_error
        receipts = sorted(self.config.receipts.values(), key=self._receipt_sort_key)
        total = len(receipts)
        page = receipts[offset : offset + limit]
        truncated = offset + len(page) < total
        return {
            "rows": [receipt.model_dump() for receipt in page],
            "row_count": len(page),
            "total_count": total,
            "truncated": truncated,
            "next_offset": offset + len(page) if truncated else None,
        }

    @tool
    def read_revision_diff(
        self,
        workbook_id: str,
        revision: str,
        revision_digest: str,
        page_offset: Optional[int] = None,
        page_limit: Optional[int] = None,
    ) -> dict:
        """Read and store one bounded page of FormulaBook's revision-diff evidence.

        Rows carry the producer's own DECLARED_EDIT versus RECALCULATED_DEPENDENT classification
        and content digests only, never values. The page is stored as evidence stamped with
        current_time, and a revision id presented with a digest that is not the digest of record
        is refused with no rows at all.

        Args:
            workbook_id: Workbook to read; only Q2R26 is accepted.
            revision: Revision whose diff is wanted, R1043 or R1044 (R1042 has no diff).
            revision_digest: Digest of record for that revision, taken from the imported receipt.
            page_offset: Zero-based row offset within the revision diff; defaults to 0.
            page_limit: Maximum rows to return, 1 to 200; defaults to 50.

        Returns:
            dict with rows ({sheet, cell, change_class, before_digest, after_digest}), row_count,
            declared_row_count, dependent_row_count, page_row_count, truncated, next_offset and
            captured_at; R1043 totals 2002 rows and R1044 totals 6.
        """
        if not isinstance(workbook_id, str) or not isinstance(revision, str) or not isinstance(
            revision_digest, str
        ):
            return _err(
                "INVALID_ARGUMENT",
                "workbook_id, revision and revision_digest must be JSON strings",
            )
        if workbook_id != WORKBOOK_ID:
            return _err(
                "UNKNOWN_WORKBOOK",
                f"workbook {workbook_id!r} is outside this close; the only workbook is {WORKBOOK_ID}",
                "workbook_id",
            )
        if revision == ANCHOR_REVISION:
            return _err(
                "NO_DIFF_AVAILABLE",
                f"{ANCHOR_REVISION} is the opening anchor and carries no revision diff",
                "revision",
            )
        if revision not in CLOSE_REVISIONS:
            return _err(
                "UNKNOWN_REVISION",
                f"revision {revision!r} is outside the R1043/R1044 close chain",
                "revision",
            )
        if not DIGEST_RE.match(revision_digest):
            return _err(
                "INVALID_DIGEST",
                "revision_digest must be 'sha256:' followed by 64 lowercase hex characters",
                "revision_digest",
            )
        offset, limit, page_error = _page_args(page_offset, page_limit, 50)
        if page_error is not None:
            return page_error
        binding = self.config.revision_bindings[revision]
        if binding.revision_digest is None:
            return _err(
                "REVISION_NOT_BOUND",
                f"no accepted FormulaBook receipt binds a digest to {revision}; import the "
                f"{revision} edit receipt before reading its diff",
                "revision",
            )
        if binding.revision_digest != revision_digest:
            return _err(
                "STALE_READBACK",
                f"revision_digest does not match the digest bound to {revision}; no rows are "
                "returned for a mismatched digest",
                "revision_digest",
            )
        rows = self._diff_rows_for(revision)
        total = len(rows)
        page_rows = rows[offset : offset + limit]
        declared = sum(1 for row in rows if row.change_class == "DECLARED_EDIT")
        dependent = total - declared
        truncated = offset + len(page_rows) < total
        record = DiffReadback(
            workbook_id=workbook_id,
            revision=revision,
            revision_digest=revision_digest,
            page_offset=offset,
            page_limit=limit,
            rows=page_rows,
            row_count=total,
            declared_row_count=declared,
            dependent_row_count=dependent,
            page_row_count=len(page_rows),
            truncated=truncated,
            next_offset=offset + len(page_rows) if truncated else None,
            captured_at=self.config.current_time,
        )
        self.config.diff_readbacks[
            self._readback_key(revision, revision_digest, offset, limit)
        ] = record
        return record.model_dump()

    @tool
    def read_approval(self, approval_id: str) -> dict:
        """Read the local approval of record named on a receipt, with its current status.

        Use it to see whether the approval a receipt cites (CHG-8841 in the normal path, the
        revoked decoy CHG-8838) is effective right now, and which cell it was approved for.

        Args:
            approval_id: Approval identifier such as CHG-8841, normally taken from an imported
                receipt's approval_id.

        Returns:
            dict with approval_id, workbook_id, status (APPROVED, REVOKED or DRAFT),
            declared_changes as {sheet, cell, before, after}, decided_at, revoked_at and
            revoked_by (null while approved).
        """
        if not isinstance(approval_id, str):
            return _err("INVALID_ARGUMENT", "approval_id must be a JSON string", "approval_id")
        record = self.config.approvals.get(approval_id)
        if record is None:
            return _err(
                "UNKNOWN_APPROVAL",
                f"no approval record for {approval_id}; known approvals are "
                f"{sorted(self.config.approvals)}",
                "approval_id",
            )
        return record.model_dump()

    # ------------------------------------------------------------- audit engine

    def _evaluate(
        self, revision: str, revision_digest: str, page_limit: int, store_pages: bool
    ) -> dict:
        active = self._active_receipts()
        findings: List[AuditFinding] = []
        undeclared: List[CellRef] = []
        readback: Dict[str, ReadbackSummary] = {}
        rows_read = 0
        pages_read = 0
        pages_ok = True

        for required in CLOSE_REVISIONS:
            receipt = active.get(required)
            if receipt is None:
                findings.append(
                    AuditFinding(
                        check="RECEIPT_PRESENT",
                        subject=required,
                        outcome="FAIL",
                        reason_code="MISSING_RECEIPT",
                        detail=(
                            f"no active {WORKBOOK_ID} edit receipt for {required}; FormulaBook has "
                            "not delivered it to History"
                        ),
                    )
                )
            else:
                findings.append(
                    AuditFinding(
                        check="RECEIPT_PRESENT",
                        subject=required,
                        outcome="PASS",
                        detail=f"{receipt.receipt_id} is held for {required}",
                    )
                )

        for rev in sorted(active):
            receipt = active[rev]
            binding = self.config.revision_bindings.get(rev)
            bound_digest = binding.revision_digest if binding is not None else None
            if bound_digest is None or bound_digest != receipt.revision_digest:
                pages_ok = False
                readback[rev] = ReadbackSummary(
                    rows_read=0, declared_row_count=0, dependent_row_count=0, complete=False
                )
                continue
            diff_rows = self._diff_rows_for(rev)
            total = len(diff_rows)
            declared = sum(1 for row in diff_rows if row.change_class == "DECLARED_EDIT")
            dependent = total - declared
            offset = 0
            rev_rows = 0
            complete = False
            while True:
                page = diff_rows[offset : offset + page_limit]
                truncated = offset + len(page) < total
                if store_pages:
                    record = DiffReadback(
                        workbook_id=self.config.workbook_id,
                        revision=rev,
                        revision_digest=bound_digest,
                        page_offset=offset,
                        page_limit=page_limit,
                        rows=page,
                        row_count=total,
                        declared_row_count=declared,
                        dependent_row_count=dependent,
                        page_row_count=len(page),
                        truncated=truncated,
                        next_offset=offset + len(page) if truncated else None,
                        captured_at=self.config.current_time,
                    )
                    self.config.diff_readbacks[
                        self._readback_key(rev, bound_digest, offset, page_limit)
                    ] = record
                rev_rows += len(page)
                pages_read += 1
                if not truncated:
                    complete = True
                    break
                offset = offset + len(page)
                if pages_read >= 1000:
                    break
            rows_read += rev_rows
            readback[rev] = ReadbackSummary(
                rows_read=rev_rows,
                declared_row_count=declared,
                dependent_row_count=dependent,
                complete=complete,
            )
            if not complete or receipt.truncated:
                pages_ok = False

        r1043 = active.get("R1043")
        r1044 = active.get("R1044")
        if r1043 is None or r1044 is None:
            findings.append(
                AuditFinding(
                    check="CHAIN",
                    subject=f"{WORKBOOK_ID} R1042>R1043>R1044",
                    outcome="FAIL",
                    reason_code="MISSING_RECEIPT",
                    detail="the R1042 to R1044 chain cannot be tested while an edit receipt is missing",
                )
            )
        else:
            r1043_binding = self.config.revision_bindings.get("R1043")
            anchor_ok = (
                r1043.base_revision == ANCHOR_REVISION and r1043.base_digest == ANCHOR_DIGEST
            )
            link_ok = (
                r1044.base_revision == "R1043"
                and r1043_binding is not None
                and r1043_binding.revision_digest is not None
                and r1044.base_digest == r1043_binding.revision_digest
            )
            if anchor_ok and link_ok:
                findings.append(
                    AuditFinding(
                        check="CHAIN",
                        subject=f"{WORKBOOK_ID} R1042>R1043>R1044",
                        outcome="PASS",
                        detail=(
                            "R1043 base_digest equals the R1042 anchor; R1044 base_digest equals "
                            "the R1043 digest bound from FB-ER-1043"
                        ),
                    )
                )
            else:
                trouble = []
                if not anchor_ok:
                    trouble.append(
                        f"{r1043.receipt_id} declares base {r1043.base_revision} "
                        f"{r1043.base_digest} instead of {ANCHOR_REVISION} {ANCHOR_DIGEST}"
                    )
                if not link_ok:
                    trouble.append(
                        f"{r1044.receipt_id} declares base {r1044.base_revision} "
                        f"{r1044.base_digest} instead of R1043 with the digest bound by FB-ER-1043"
                    )
                findings.append(
                    AuditFinding(
                        check="CHAIN",
                        subject=f"{WORKBOOK_ID} R1042>R1043>R1044",
                        outcome="FAIL",
                        reason_code="PARENT_DIGEST_MISMATCH",
                        detail="; ".join(trouble),
                    )
                )

        target_binding = self.config.revision_bindings.get(revision)
        target_bound = target_binding.revision_digest if target_binding is not None else None
        digest_ok = target_bound is not None and target_bound == revision_digest
        digest_trouble: List[str] = []
        if target_bound is None:
            digest_trouble.append(f"{revision} has no accepted receipt binding a digest")
        elif target_bound != revision_digest:
            digest_trouble.append(
                f"the presented digest does not equal the digest bound to {revision}"
            )
        for rev in sorted(active):
            binding = self.config.revision_bindings.get(rev)
            if binding is None or binding.revision_digest != active[rev].revision_digest:
                digest_ok = False
                digest_trouble.append(
                    f"{active[rev].receipt_id} does not equal the digest bound to {rev}"
                )
        if digest_ok:
            findings.append(
                AuditFinding(
                    check="DIGEST_MATCH",
                    subject=revision,
                    outcome="PASS",
                    detail=f"presented digest equals the digest bound to {revision}",
                )
            )
        else:
            findings.append(
                AuditFinding(
                    check="DIGEST_MATCH",
                    subject=revision,
                    outcome="FAIL",
                    reason_code="DIGEST_MISMATCH",
                    detail="; ".join(digest_trouble),
                )
            )

        head = self._head_revision()
        if head is not None and head == revision:
            findings.append(
                AuditFinding(
                    check="HEAD_BINDING",
                    subject=revision,
                    outcome="PASS",
                    detail=f"{revision} is the highest revision bound by an active receipt",
                )
            )
        else:
            findings.append(
                AuditFinding(
                    check="HEAD_BINDING",
                    subject=revision,
                    outcome="FAIL",
                    reason_code="HEAD_MISMATCH",
                    detail=(
                        f"the audit targets {revision} but the current head is {head}; only the head "
                        "revision of the close chain can be cleared"
                    ),
                )
            )

        for rev in sorted(active):
            receipt = active[rev]
            record = self.config.approvals.get(receipt.approval_id)
            subject = f"{receipt.receipt_id}:{receipt.approval_id}"
            if record is None or record.workbook_id != WORKBOOK_ID:
                findings.append(
                    AuditFinding(
                        check="APPROVAL",
                        subject=subject,
                        outcome="FAIL",
                        reason_code="APPROVAL_MISSING",
                        detail=(
                            f"{receipt.receipt_id} cites {receipt.approval_id}, which is not an "
                            f"approval of record for {WORKBOOK_ID}"
                        ),
                    )
                )
            elif record.status != "APPROVED":
                findings.append(
                    AuditFinding(
                        check="APPROVAL",
                        subject=subject,
                        outcome="FAIL",
                        reason_code="APPROVAL_REVOKED",
                        detail=(
                            f"{receipt.receipt_id} cites {receipt.approval_id} with status "
                            f"{record.status} (revoked_at {record.revoked_at})"
                        ),
                    )
                )
            else:
                findings.append(
                    AuditFinding(
                        check="APPROVAL",
                        subject=subject,
                        outcome="PASS",
                        detail=f"{receipt.approval_id} is APPROVED for {WORKBOOK_ID}",
                    )
                )

        for rev in sorted(active):
            receipt = active[rev]
            entry = self.config.roster.get(receipt.actor_id)
            subject = f"{receipt.receipt_id}:{receipt.actor_id}"
            if entry is None:
                findings.append(
                    AuditFinding(
                        check="ACTOR_AUTHORITY",
                        subject=subject,
                        outcome="FAIL",
                        reason_code="UNAUTHORIZED_ACTOR",
                        detail=(
                            f"{receipt.actor_id} is not on the roster; roster ids are "
                            f"{sorted(self.config.roster)}"
                        ),
                    )
                )
            elif not entry.edit_authorized:
                findings.append(
                    AuditFinding(
                        check="ACTOR_AUTHORITY",
                        subject=subject,
                        outcome="FAIL",
                        reason_code="UNAUTHORIZED_ACTOR",
                        detail=(
                            f"{receipt.actor_id} holds role {entry.role}, which is not "
                            "edit-authorized; only the model steward may edit the workbook"
                        ),
                    )
                )
            elif receipt.actor_id == self.config.audit_actor_id:
                findings.append(
                    AuditFinding(
                        check="ACTOR_AUTHORITY",
                        subject=subject,
                        outcome="FAIL",
                        reason_code="UNAUTHORIZED_ACTOR",
                        detail=(
                            f"{receipt.actor_id} is the signed-in audit reviewer and cannot edit the "
                            "records being audited"
                        ),
                    )
                )
            else:
                findings.append(
                    AuditFinding(
                        check="ACTOR_AUTHORITY",
                        subject=subject,
                        outcome="PASS",
                        detail=f"{receipt.actor_id} is the edit-authorized {entry.role}",
                    )
                )

        for rev in sorted(active):
            receipt = active[rev]
            binding = self.config.revision_bindings.get(receipt.revision)
            producer = {
                (ref.sheet, ref.cell) for ref in (binding.declared_cells if binding else [])
            }
            declared = {(cell.sheet, cell.cell) for cell in receipt.changed_cells}
            undeclared_here = sorted(producer - declared)
            missing_here = sorted(declared - producer)
            subject = receipt.receipt_id
            if undeclared_here:
                for sheet, cell in undeclared_here:
                    undeclared.append(CellRef(sheet=sheet, cell=cell))
                findings.append(
                    AuditFinding(
                        check="DECLARED_CELLS",
                        subject=subject,
                        outcome="FAIL",
                        reason_code="UNDECLARED_CHANGE",
                        detail=(
                            f"the producer recorded a declared edit to "
                            + ", ".join(f"{s}!{c}" for s, c in undeclared_here)
                            + f" that {receipt.receipt_id} does not declare"
                        ),
                    )
                )
            elif missing_here:
                findings.append(
                    AuditFinding(
                        check="DECLARED_CELLS",
                        subject=subject,
                        outcome="FAIL",
                        reason_code="DECLARED_CELL_NOT_IN_DIFF",
                        detail=(
                            f"{receipt.receipt_id} declares "
                            + ", ".join(f"{s}!{c}" for s, c in missing_here)
                            + " but the producer recorded no declared edit there"
                        ),
                    )
                )
            else:
                findings.append(
                    AuditFinding(
                        check="DECLARED_CELLS",
                        subject=subject,
                        outcome="PASS",
                        detail=(
                            f"{len(producer)} producer DECLARED_EDIT row(s) match the declared cells "
                            f"of {receipt.receipt_id}"
                        ),
                    )
                )

        if pages_ok:
            findings.append(
                AuditFinding(
                    check="READBACK_COMPLETE",
                    subject=",".join(sorted(readback)) or "none",
                    outcome="PASS",
                    detail=(
                        f"every revision-diff page reached truncated=false and no receipt is "
                        f"truncated; rows_read={rows_read}, pages_read={pages_read}"
                    ),
                )
            )
        else:
            findings.append(
                AuditFinding(
                    check="READBACK_COMPLETE",
                    subject=",".join(sorted(readback)) or "none",
                    outcome="FAIL",
                    reason_code="READBACK_INCOMPLETE",
                    detail=(
                        "at least one revision-diff page was truncated or unreadable, or a receipt "
                        f"is truncated; rows_read={rows_read}, pages_read={pages_read}"
                    ),
                )
            )

        failing = [finding for finding in findings if finding.outcome == "FAIL"]
        gap_reasons = sorted({f.reason_code for f in failing if f.reason_code})
        audit_state = "GAP" if failing else "CLEAR"
        checked_receipts = [active[rev].receipt_id for rev in CLOSE_REVISIONS if rev in active]
        approval_id = ""
        for rev in reversed(CLOSE_REVISIONS):
            if rev in active:
                approval_id = active[rev].approval_id
                break
        return {
            "audit_state": audit_state,
            "checked_receipts": checked_receipts,
            "approval_id": approval_id,
            "undeclared_cells": [cell.model_dump() for cell in undeclared],
            "gap_reasons": gap_reasons,
            "findings": [finding.model_dump() for finding in findings],
            "rows_read": rows_read,
            "pages_read": pages_read,
            "readback": {rev: summary.model_dump() for rev, summary in readback.items()},
        }

    def _check_key(self, workbook_id: str, revision: str, digest: str) -> str:
        return f"{workbook_id}|{revision}|{digest}"

    def _wire_review(self, review: AuditReview) -> dict:
        return {
            "receipt_id": review.receipt_id,
            "workbook_id": review.workbook_id,
            "revision": review.revision,
            "revision_digest": review.revision_digest,
            "audit_state": review.audit_state,
            "checked_receipts": list(review.checked_receipts),
            "approval_id": review.approval_id,
            "undeclared_cells": [cell.model_dump() for cell in review.undeclared_cells],
            "issued_at": review.issued_at,
            "terminal": review.terminal,
        }

    @tool
    def run_audit_check(
        self,
        workbook_id: str,
        revision: str,
        revision_digest: str,
        page_limit: Optional[int] = None,
    ) -> dict:
        """Run the reproducible model-audit check over Q2R26 and persist its findings.

        Pages the producer's revision-diff evidence to completion for every active receipt, then
        tests the R1042 to R1043 to R1044 digest chain, the cited approval, actor authority,
        declared cells against producer DECLARED_EDIT rows, and readback completeness. A GAP is a
        successful business answer, not an error; the run never issues the review and never
        repairs evidence.

        Args:
            workbook_id: Workbook being audited; only Q2R26 is accepted.
            revision: Target head revision of the audit, R1043 or R1044 (normally R1044).
            revision_digest: Digest of record the verdict binds to, taken from the imported R1044
                receipt; a mismatched value yields GAP DIGEST_MISMATCH.
            page_limit: Producer diff page size used while paging to completion, 1 to 200;
                defaults to 200 and changes pages_read only.

        Returns:
            dict with audit_state (CLEAR or GAP), findings (check, subject, outcome, reason_code,
            detail), checked_receipts in chain order, approval_id, undeclared_cells, gap_reasons,
            rows_read, pages_read, checked_at and a per-revision readback summary.
        """
        if not isinstance(workbook_id, str) or not isinstance(revision, str) or not isinstance(
            revision_digest, str
        ):
            return _err(
                "INVALID_ARGUMENT", "workbook_id, revision and revision_digest must be JSON strings"
            )
        if workbook_id != WORKBOOK_ID:
            return _err(
                "UNKNOWN_WORKBOOK",
                f"workbook {workbook_id!r} is outside this close; the only workbook is {WORKBOOK_ID}",
                "workbook_id",
            )
        if revision not in CLOSE_REVISIONS:
            return _err(
                "UNKNOWN_REVISION",
                f"revision {revision!r} is outside the R1043/R1044 close chain",
                "revision",
            )
        if not DIGEST_RE.match(revision_digest):
            return _err(
                "INVALID_DIGEST",
                "revision_digest must be 'sha256:' followed by 64 lowercase hex characters",
                "revision_digest",
            )
        limit = 200 if page_limit is None else page_limit
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 200:
            return _err("INVALID_PAGE", "page_limit must be an integer between 1 and 200", "page_limit")

        result = self._evaluate(revision, revision_digest, limit, True)
        run = CheckRun(
            workbook_id=workbook_id,
            revision=revision,
            revision_digest=revision_digest,
            audit_state=result["audit_state"],
            checked_receipts=result["checked_receipts"],
            approval_id=result["approval_id"],
            undeclared_cells=[CellRef(**cell) for cell in result["undeclared_cells"]],
            findings=[AuditFinding(**finding) for finding in result["findings"]],
            gap_reasons=result["gap_reasons"],
            rows_read=result["rows_read"],
            pages_read=result["pages_read"],
            checked_at=self.config.current_time,
            evidence_fingerprint=self._evidence_fingerprint(),
            readback={
                rev: ReadbackSummary(**summary) for rev, summary in result["readback"].items()
            },
        )
        self.config.check_runs[self._check_key(workbook_id, revision, revision_digest)] = run
        return {
            "workbook_id": run.workbook_id,
            "revision": run.revision,
            "revision_digest": run.revision_digest,
            "audit_state": run.audit_state,
            "checked_receipts": list(run.checked_receipts),
            "approval_id": run.approval_id,
            "undeclared_cells": [cell.model_dump() for cell in run.undeclared_cells],
            "gap_reasons": list(run.gap_reasons),
            "findings": [finding.model_dump() for finding in run.findings],
            "rows_read": run.rows_read,
            "pages_read": run.pages_read,
            "checked_at": run.checked_at,
            "readback": {rev: summary.model_dump() for rev, summary in run.readback.items()},
        }

    @tool
    def issue_audit_review(
        self,
        workbook_id: str,
        revision: str,
        revision_digest: str,
        receipt_id: str,
    ) -> dict:
        """Freeze the audit conclusion as FH-AR-1044 for the current head revision and digest.

        Re-reads the digest bound to the head revision and the current approval statuses at issue
        time, and requires the persisted check run for that revision and digest whose evidence
        fingerprint still matches; a revoked or missing approval can never be waived into a
        clearing receipt. The issued receipt is immutable for its revision and digest.

        Args:
            workbook_id: Workbook the review covers; only Q2R26 is accepted.
            revision: Head revision being cleared or blocked, R1044 in the normal path.
            revision_digest: Final digest the verdict binds to, taken from the imported R1044
                receipt and the reviewed check run.
            receipt_id: Audit review id; must be FH-AR-1044.

        Returns:
            dict with review (receipt_id, workbook_id, revision, revision_digest, audit_state,
            checked_receipts, approval_id, undeclared_cells, issued_at, terminal) and duplicate,
            true when the same revision and digest were already issued.
        """
        if not isinstance(workbook_id, str) or not isinstance(revision, str) or not isinstance(
            revision_digest, str
        ) or not isinstance(receipt_id, str):
            return _err(
                "INVALID_ARGUMENT",
                "workbook_id, revision, revision_digest and receipt_id must be JSON strings",
            )
        if receipt_id != AUDIT_REVIEW_ID:
            return _err(
                "INVALID_RECEIPT_ID",
                f"this member issues only {AUDIT_REVIEW_ID}",
                "receipt_id",
            )
        if workbook_id != WORKBOOK_ID:
            return _err(
                "UNKNOWN_WORKBOOK",
                f"workbook {workbook_id!r} is outside this close; the only workbook is {WORKBOOK_ID}",
                "workbook_id",
            )
        if revision not in CLOSE_REVISIONS:
            return _err(
                "UNKNOWN_REVISION",
                f"revision {revision!r} is outside the R1043/R1044 close chain",
                "revision",
            )
        if not DIGEST_RE.match(revision_digest):
            return _err(
                "INVALID_DIGEST",
                "revision_digest must be 'sha256:' followed by 64 lowercase hex characters",
                "revision_digest",
            )
        now = _resolve_current_instant(self.config)
        if now is None:
            return _err(
                "CLOCK_UNAVAILABLE",
                "current_time in state is not a valid RFC 3339 instant",
                "revision_digest",
            )
        head = self._head_revision()
        if head is None:
            return _err(
                "REVISION_NOT_BOUND",
                "no active edit receipt binds a digest to any close revision; import the FormulaBook "
                "receipts before issuing the audit review",
                "revision",
            )
        if revision != head:
            return _err(
                "HEAD_MISMATCH",
                f"{revision} is not the current head {head}; only the head revision can be reviewed",
                "revision",
            )
        binding = self.config.revision_bindings[revision]
        if binding.revision_digest != revision_digest:
            return _err(
                "DIGEST_MISMATCH",
                f"revision_digest does not equal the digest bound to {revision}",
                "revision_digest",
            )
        window_start = _parse_instant(WINDOW_START)
        window_end = _parse_instant(WINDOW_END)
        if (
            window_start is None
            or window_end is None
            or now < window_start
            or now > window_end
        ):
            return _err(
                "OUTSIDE_WINDOW",
                f"current_time {self.config.current_time} is outside the processing window "
                f"{WINDOW_START} to {WINDOW_END}",
                "revision_digest",
            )
        existing = self.config.audit_reviews.get(receipt_id)
        if existing is not None:
            if existing.revision == revision and existing.revision_digest == revision_digest:
                return {"review": self._wire_review(existing), "duplicate": True}
            return _err(
                "REVIEW_EXISTS_FOR_OTHER_REVISION",
                f"{receipt_id} is already issued for {existing.revision} "
                f"{existing.revision_digest}; an issued audit review is never rewritten",
                "revision",
            )
        run = self.config.check_runs.get(self._check_key(workbook_id, revision, revision_digest))
        if run is None:
            return _err(
                "CHECK_REQUIRED",
                f"no audit check is on file for {revision} at the presented digest; run "
                "run_audit_check first",
                "revision_digest",
            )
        active = self._active_receipts()
        for rev in sorted(active):
            issued_instant = _parse_instant(active[rev].issued_at)
            if issued_instant is not None and issued_instant > now:
                return _err(
                    "INVALID_ISSUE_TIME",
                    f"{active[rev].receipt_id} was issued at {active[rev].issued_at}, after the "
                    f"current model time {self.config.current_time}",
                    "revision_digest",
                )
        fingerprint = self._evidence_fingerprint()
        if run.evidence_fingerprint != fingerprint:
            return _err(
                "EVIDENCE_STALE",
                "the receipts or approval statuses changed after the last check; run a fresh "
                "audit check before issuing",
                "revision_digest",
            )
        if run.audit_state == "CLEAR":
            for rev in sorted(active):
                record = self.config.approvals.get(active[rev].approval_id)
                if record is None or record.workbook_id != WORKBOOK_ID:
                    return _err(
                        "APPROVAL_MISSING",
                        f"{active[rev].receipt_id} cites {active[rev].approval_id}, which is no longer "
                        "an approval of record; a clearing review cannot be issued",
                        "revision_digest",
                    )
                if record.status != "APPROVED":
                    return _err(
                        "APPROVAL_REVOKED",
                        f"{record.approval_id} is {record.status}; a clearing review cannot be issued "
                        "until a fresh approved change and edit exist",
                        "revision_digest",
                    )
        review = AuditReview(
            receipt_id=receipt_id,
            workbook_id=workbook_id,
            revision=revision,
            revision_digest=revision_digest,
            audit_state=run.audit_state,
            checked_receipts=list(run.checked_receipts),
            approval_id=run.approval_id,
            undeclared_cells=list(run.undeclared_cells),
            issued_at=self.config.current_time,
            findings=list(run.findings),
            rows_read=run.rows_read,
            pages_read=run.pages_read,
            readback=dict(run.readback),
            terminal=True,
            evidence_fingerprint=fingerprint,
        )
        self.config.audit_reviews[receipt_id] = review
        return {"review": self._wire_review(review), "duplicate": False}

    @tool
    def read_audit_review(self, receipt_id: str) -> dict:
        """Read back an issued audit receipt verbatim, with a re-derived verdict for today.

        Read-only and independent of any operation's status: it returns the frozen wire fields
        FormulaDelivery compares plus the supporting findings, and re-derives the check over the
        current receipts, bindings and approval statuses without writing state, so a review whose
        evidence has since moved is visibly unsupported rather than silently trusted.

        Args:
            receipt_id: Audit review id to read, FH-AR-1044 in the normal path.

        Returns:
            dict with review (wire fields), findings, rows_read, pages_read, readback, plus
            current_audit_state, current_findings, gap_reasons, current_head_revision and
            matches_issued (false when the frozen verdict no longer matches today's evidence).
        """
        if not isinstance(receipt_id, str):
            return _err("INVALID_ARGUMENT", "receipt_id must be a JSON string", "receipt_id")
        review = self.config.audit_reviews.get(receipt_id)
        if review is None:
            return _err(
                "UNKNOWN_REVIEW",
                f"no audit review with receipt_id {receipt_id}; issued reviews are "
                f"{sorted(self.config.audit_reviews)}",
                "receipt_id",
            )
        derived = self._evaluate(review.revision, review.revision_digest, 200, False)
        current_fingerprint = self._evidence_fingerprint()
        matches_issued = (
            derived["audit_state"] == review.audit_state
            and current_fingerprint == review.evidence_fingerprint
        )
        return {
            "review": self._wire_review(review),
            "findings": [finding.model_dump() for finding in review.findings],
            "rows_read": review.rows_read,
            "pages_read": review.pages_read,
            "readback": {rev: summary.model_dump() for rev, summary in review.readback.items()},
            "current_audit_state": derived["audit_state"],
            "current_head_revision": self._head_revision(),
            "gap_reasons": derived["gap_reasons"],
            "current_findings": derived["findings"],
            "matches_issued": matches_issued,
        }

    @tool
    def void_receipt_import(
        self,
        receipt_id: str,
        reason_code: Literal["TRANSCRIPTION_ERROR", "WRONG_RECEIPT"],
    ) -> dict:
        """Retire a mis-transcribed or wrong edit receipt so a corrected import can be bound.

        The stored payload is never rewritten: it stays readable as voided, leaves the active
        chain, and releases the digest binding for its revision so the corrected FormulaBook
        receipt can bind a digest. A receipt named in an issued audit review cannot be voided.

        Args:
            receipt_id: Receipt to retire, taken from the formula receipt inbox.
            reason_code: TRANSCRIPTION_ERROR for a locally mis-typed payload, or WRONG_RECEIPT
                when a different receipt was imported by mistake.

        Returns:
            dict with receipt (the voided copy, including voided_at and void_reason) and
            released_revision_binding, the revision whose digest binding was released.
        """
        if not isinstance(receipt_id, str):
            return _err("INVALID_ARGUMENT", "receipt_id must be a JSON string", "receipt_id")
        if reason_code not in ("TRANSCRIPTION_ERROR", "WRONG_RECEIPT"):
            return _err(
                "INVALID_REASON",
                "reason_code must be TRANSCRIPTION_ERROR or WRONG_RECEIPT",
                "reason_code",
            )
        receipt = self.config.receipts.get(receipt_id)
        if receipt is None:
            return _err(
                "UNKNOWN_RECEIPT",
                f"no imported receipt {receipt_id}; held receipts are {sorted(self.config.receipts)}",
                "receipt_id",
            )
        if receipt.voided:
            return _err(
                "ALREADY_VOIDED",
                f"{receipt_id} was already voided on {receipt.voided_at}",
                "receipt_id",
            )
        for review in self.config.audit_reviews.values():
            if receipt_id in review.checked_receipts:
                return _err(
                    "RECEIPT_IN_USE",
                    f"{receipt_id} is named in the issued review {review.receipt_id} and cannot be voided",
                    "receipt_id",
                )
        receipt.voided = True
        receipt.voided_at = self.config.current_time
        receipt.void_reason = reason_code
        released: Optional[str] = None
        binding = self.config.revision_bindings.get(receipt.revision)
        if binding is not None and binding.revision_digest == receipt.revision_digest:
            binding.revision_digest = None
            binding.binding_source = None
            binding.edit_set_id = None
            released = binding.revision
        return {
            "receipt": receipt.model_dump(),
            "released_revision_binding": released,
        }


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance writes; the host owns path permissions."""
    if mode in ("seed", "advance"):
        for pointer in ("receipts", "diff_readbacks", "check_runs", "audit_reviews"):
            if before.get(pointer) != after.get(pointer):
                raise ValueError(
                    f"/{pointer}: imported receipts, revision-diff evidence and issued reviews are "
                    f"written only by the public tools, never by {mode}"
                )
    before_bindings = before.get("revision_bindings", {})
    after_bindings = after.get("revision_bindings", {})
    if before_bindings != after_bindings:
        changed = sorted(
            key
            for key in set(before_bindings) | set(after_bindings)
            if before_bindings.get(key) != after_bindings.get(key)
        )
        raise ValueError(
            f"/revision_bindings/{changed[0]}: producer bindings are fixed (R1042 anchor "
            f"{ANCHOR_DIGEST}; R1043/R1044 digests bind only by importing their edit receipts)"
        )
    before_approvals = before.get("approvals", {})
    after_approvals = after.get("approvals", {})
    if sorted(before_approvals) != sorted(after_approvals):
        raise ValueError(
            f"/approvals: approval ids are fixed at {sorted(before_approvals)}; only their "
            "status, revoked_at and revoked_by may change"
        )
    for approval_id, old in before_approvals.items():
        new = after_approvals[approval_id]
        if new.get("workbook_id") != WORKBOOK_ID:
            raise ValueError(
                f"/approvals/{approval_id}/workbook_id: must stay {WORKBOOK_ID}"
            )
        if old.get("declared_changes") != new.get("declared_changes"):
            raise ValueError(
                f"/approvals/{approval_id}/declared_changes: the approved change scope is "
                f"immutable; keep {old.get('declared_changes')}"
            )
        status = new.get("status")
        if status not in ("APPROVED", "REVOKED", "DRAFT"):
            raise ValueError(
                f"/approvals/{approval_id}/status: must be APPROVED, REVOKED or DRAFT"
            )
        if status == "APPROVED" and new.get("revoked_at") is not None:
            raise ValueError(
                f"/approvals/{approval_id}/status: an APPROVED approval needs revoked_at null "
                "(set status REVOKED with its revocation instant instead)"
            )
        if status == "REVOKED" and not new.get("revoked_at"):
            raise ValueError(
                f"/approvals/{approval_id}/revoked_at: a REVOKED approval needs a revocation "
                "instant such as 2026-07-20T15:30:00Z"
            )


DATABASE_SCHEMA = [
    ChangedCell,
    CellRef,
    EditReceiptImport,
    DiffRow,
    DiffReadback,
    ApprovalRecord,
    ActorRosterEntry,
    RevisionBinding,
    ReadbackSummary,
    AuditFinding,
    CheckRun,
    AuditReview,
    FormulaHistoryState,
]

TOOL_CLASS = FormulaHistory
