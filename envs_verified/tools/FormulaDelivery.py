"""FormulaDelivery: Harborline Mutual release-review console for the Q2R26 reserve close."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, ConfigDict, Field

from src.utils.decorator import tool


TARGET_RANGE = "Summary!F15:F20"
APPROVAL_ID = "CHG-8841"
PROCESSING_WINDOW_START = "2026-07-20T14:00:00+00:00"
PROCESSING_WINDOW_END = "2026-07-21T21:00:00+00:00"
EVIDENCE_TYPES = ("VERIFICATION", "COVERAGE", "AUDIT")
AUDIT_REQUIRED_RECEIPTS = ("FB-ER-1043", "FB-ER-1044")

ConditionCode = Literal[
    "VERIFICATION_PRESENT",
    "VERIFICATION_CLEAN",
    "VERIFICATION_TARGET_SHORT",
    "COVERAGE_COMPLETE",
    "AUDIT_CLEAR",
    "DIGEST_AGREEMENT",
    "DECISION_WINDOW_OPEN",
]
WarningCode = Literal[
    "VERIFICATION_ERROR_CELLS",
    "VERIFICATION_TARGET_SHORT",
    "COVERAGE_SHORT",
    "COVERAGE_EMPTY",
    "COVERAGE_EXCEPTIONS",
    "AUDIT_GAP",
    "APPROVAL_MISMATCH",
]

_SHEET_RANGE_RE = re.compile(
    r"^(?:'([^']+)'|([A-Za-z_][A-Za-z0-9_.\- ]*))!\$?([A-Za-z]{1,3})\$?([0-9]+)"
    r"(?::\$?([A-Za-z]{1,3})\$?([0-9]+))?$"
)


class _Refusal(Exception):
    """Internal control-flow exception carrying the public refusal envelope."""

    def __init__(self, code: str, message: str, field: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


def _a1(sheet: str, cell: str) -> str:
    return f"{sheet}!{cell}"


def _col_index(col: str) -> int:
    value = 0
    for ch in col.upper():
        value = value * 26 + (ord(ch) - 64)
    return value


def _col_name(index: int) -> str:
    name = ""
    while index > 0:
        index, rem = divmod(index - 1, 26)
        name = chr(65 + rem) + name
    return name


def _parse_range(text: object) -> Optional[Tuple[str, str, int, str, int]]:
    if not isinstance(text, str):
        return None
    match = _SHEET_RANGE_RE.match(text)
    if not match:
        return None
    sheet = match.group(1) or match.group(2)
    if not sheet or not sheet.strip():
        return None
    col1 = match.group(3).upper()
    row1 = int(match.group(4))
    if match.group(5):
        col2 = match.group(5).upper()
        row2 = int(match.group(6))
    else:
        col2, row2 = col1, row1
    return sheet, col1, row1, col2, row2


def _expand_range(text: object) -> List[Tuple[str, str]]:
    parsed = _parse_range(text)
    if parsed is None:
        return []
    sheet, col1, row1, col2, row2 = parsed
    start_col, end_col = _col_index(col1), _col_index(col2)
    start_row, end_row = min(row1, row2), max(row1, row2)
    if start_col > end_col:
        start_col, end_col = end_col, start_col
    cells: List[Tuple[str, str]] = []
    for row in range(start_row, end_row + 1):
        for col in range(start_col, end_col + 1):
            cells.append((sheet, f"{_col_name(col)}{row}"))
    return cells


def _parse_instant(text: object) -> Optional[datetime]:
    if not isinstance(text, str) or not text.strip():
        return None
    raw = text.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _require_instant(text: object, field: str) -> datetime:
    parsed = _parse_instant(text)
    if parsed is None:
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be an ISO-8601 date-time string such as 2026-07-20T15:05:00Z.",
            field,
        )
    return parsed


TARGET_CELLS: List[Tuple[str, str]] = _expand_range(TARGET_RANGE)


class TargetCell(BaseModel):
    """A1 coordinate object shared by coverage, audit and verification payloads."""

    sheet: str = Field(description="Worksheet name, e.g. Summary.")
    cell: str = Field(description="A1 cell reference within the sheet, e.g. F15.")


class CellValue(BaseModel):
    """One producer-declared cell reading carried inside a verification receipt."""

    sheet: str
    cell: str
    value_type: Literal["NUMBER", "TEXT", "ERROR"]
    value: Optional[Union[int, float, str]] = None
    error_code: Literal["#REF!", "CYCLE", "STALE_CACHE", "OK"] = "OK"


class VerificationPayload(BaseModel):
    """FormulaBook FB-VR payload exactly as received."""

    model_config = ConfigDict(extra="forbid")

    target_range: str
    verified_cells: List[CellValue]
    unaffected_cells: List[CellValue] = Field(default_factory=list)
    verification_mode: Literal["FRESH"]
    truncated: bool = False
    checked_at: str


class CoveragePayload(BaseModel):
    """FormulaSlice FS-CV payload exactly as received."""

    model_config = ConfigDict(extra="forbid")

    filter_ids: List[str] = Field(default_factory=list)
    target_cells: List[TargetCell]
    covered_count: int
    target_count: int
    exception_count: int
    coverage_state: Literal["COMPLETE", "SHORT", "EMPTY"]
    missing_cells: List[TargetCell] = Field(default_factory=list)
    truncated: bool = False


class AuditPayload(BaseModel):
    """FormulaHistory FH-AR payload exactly as received."""

    model_config = ConfigDict(extra="forbid")

    audit_state: Literal["CLEAR", "GAP"]
    checked_receipts: List[str]
    approval_id: str
    undeclared_cells: List[TargetCell] = Field(default_factory=list)
    issued_at: str


class ImportedReceipt(BaseModel):
    """Delivery's immutable local copy of one producer receipt."""

    storage_key: str = Field(description="Key of this copy in the receipt store; receipt id or receipt id#n.")
    receipt_id: str
    receipt_type: Literal["VERIFICATION", "COVERAGE", "AUDIT"]
    workbook_id: str
    revision: str
    revision_digest: str
    verification_payload: Optional[VerificationPayload] = None
    coverage_payload: Optional[CoveragePayload] = None
    audit_payload: Optional[AuditPayload] = None
    imported_at: str
    state: Literal["ACTIVE", "SUPERSEDED"] = "ACTIVE"
    supersedes_receipt_id: Optional[str] = None
    reason_code: Optional[Literal["MIS_ENTERED", "UPSTREAM_CORRECTION"]] = None
    warnings: List[WarningCode] = Field(default_factory=list)


class GateCondition(BaseModel):
    """One re-derivable release condition at evaluation time."""

    condition_code: ConditionCode
    satisfied: bool
    evidenced_by: Optional[str] = None
    detail: str


class Blocker(BaseModel):
    """One failing condition recorded on a BLOCKED decision."""

    condition_code: ConditionCode
    receipt_id: Optional[str] = None
    approval_id: Optional[str] = None
    detail: str


class DecisionRecord(BaseModel):
    """The single terminal release outcome written for a case."""

    workbook_id: str
    revision: str
    revision_digest: str
    decision: Literal["RELEASED", "BLOCKED"]
    release_id: Optional[str] = None
    blockers: List[Blocker] = Field(default_factory=list)
    conditions: List[GateCondition] = Field(default_factory=list)
    evidence_fingerprint: str
    decided_at: str


class ReleaseCase(BaseModel):
    """Decision container for one workbook revision, binding the evidence digest."""

    case_key: str = Field(description="workbook_id|revision.")
    workbook_id: str
    revision: str
    revision_digest: str
    target_range: str
    target_cells: List[TargetCell]
    approval_id: str
    release_state: Literal["DRAFT", "BLOCKED", "RELEASED"] = "DRAFT"
    opened_at: str
    release_id: Optional[str] = None
    decided_at: Optional[str] = None
    decision: Optional[DecisionRecord] = None


class MainModel(BaseModel):
    """Complete FormulaDelivery state."""

    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Environment clock, ISO-8601.")
    release_cases: Dict[str, ReleaseCase] = Field(default_factory=dict)
    receipts: Dict[str, ImportedReceipt] = Field(default_factory=dict)


AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": ["/release_cases", "/receipts"],
    "collections": {
        "/release_cases": {"key": "case_key"},
        "/receipts": {"key": "storage_key"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Pure domain-invariant check for Seed/Advance writes."""
    cases = after.get("release_cases") or {}
    receipts = after.get("receipts") or {}
    for key, case in cases.items():
        if key != case.get("case_key"):
            raise ValueError(
                f"release_cases[{key}].case_key is {case.get('case_key')}; a case must be stored under its case_key."
            )
        state = case.get("release_state")
        decision = case.get("decision")
        if state == "DRAFT":
            if decision is not None or case.get("release_id") is not None or case.get("decided_at") is not None:
                raise ValueError(
                    f"release_cases[{key}] is DRAFT so decision, release_id and decided_at must all be null."
                )
        else:
            if not isinstance(decision, dict) or decision.get("decision") != state:
                raise ValueError(
                    f"release_cases[{key}].decision must be a record whose decision equals release_state {state}."
                )
            if not case.get("decided_at"):
                raise ValueError(f"release_cases[{key}].decided_at is required once release_state is {state}.")
            if state == "RELEASED" and not case.get("release_id"):
                raise ValueError(f"release_cases[{key}].release_id is required when release_state is RELEASED.")
            if state == "BLOCKED" and not decision.get("blockers"):
                raise ValueError(f"release_cases[{key}].decision.blockers must name at least one failing condition.")
    for key, receipt in receipts.items():
        if key != receipt.get("storage_key"):
            raise ValueError(
                f"receipts[{key}].storage_key is {receipt.get('storage_key')}; a copy is stored under its storage_key."
            )
        case = cases.get(f"{receipt.get('workbook_id')}|{receipt.get('revision')}")
        if case is None:
            raise ValueError(
                f"receipts[{key}].workbook_id/revision "
                f"{receipt.get('workbook_id')}/{receipt.get('revision')} has no release case; "
                "import the receipt through the public import tools instead."
            )
        if receipt.get("revision_digest") != case.get("revision_digest"):
            raise ValueError(
                f"receipts[{key}].revision_digest must equal the case digest {case.get('revision_digest')}, "
                f"got {receipt.get('revision_digest')}."
            )


class FormulaDelivery:
    """Harborline Mutual release chair: imports revision-bound evidence and decides the release."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------
    # internal helpers
    # ------------------------------------------------------------------
    def _now(self) -> str:
        return self.config.current_time

    def _case_key(self, workbook_id: str, revision: str) -> str:
        return f"{workbook_id}|{revision}"

    def _get_case(self, workbook_id: str, revision: str) -> Optional[ReleaseCase]:
        return self.config.release_cases.get(self._case_key(workbook_id, revision))

    def _require_case(self, workbook_id: str, revision: str, digest: str) -> ReleaseCase:
        case = self._get_case(workbook_id, revision)
        if case is None:
            raise _Refusal(
                "CASE_NOT_FOUND",
                f"No release case exists for workbook {workbook_id} revision {revision}; import its evidence receipts first.",
                "revision",
            )
        if case.revision_digest != digest:
            raise _Refusal(
                "STALE_CASE",
                f"Release case {workbook_id} {revision} is bound to digest {case.revision_digest}; "
                f"{digest} is stale evidence and is refused.",
                "revision_digest",
            )
        return case

    def _copies(
        self,
        workbook_id: str,
        revision: str,
        receipt_id: Optional[str] = None,
    ) -> List[ImportedReceipt]:
        copies = [
            r
            for r in self.config.receipts.values()
            if r.workbook_id == workbook_id and r.revision == revision
            and (receipt_id is None or r.receipt_id == receipt_id)
        ]
        copies.sort(key=lambda r: (r.imported_at, r.receipt_id, r.storage_key))
        return copies

    def _active_copies(self, case: ReleaseCase, receipt_type: str) -> List[ImportedReceipt]:
        copies = [
            r
            for r in self.config.receipts.values()
            if r.receipt_type == receipt_type
            and r.state == "ACTIVE"
            and r.workbook_id == case.workbook_id
            and r.revision == case.revision
        ]
        copies.sort(key=lambda r: (r.imported_at, r.receipt_id, r.storage_key))
        return copies

    def _single(
        self, copies: List[ImportedReceipt], receipt_type: str
    ) -> Tuple[Optional[ImportedReceipt], str]:
        if not copies:
            return None, f"no ACTIVE {receipt_type} copy is stored"
        if len(copies) > 1:
            ids = ", ".join(copy.storage_key for copy in copies)
            return (
                None,
                f"{len(copies)} ACTIVE {receipt_type} copies are stored ({ids}); retire one by re-importing "
                "an unchanged copy with supersedes_receipt_id naming the copy to drop and a reason_code",
            )
        return copies[0], ""

    def _fingerprint(self, case: ReleaseCase) -> str:
        pairs = sorted(
            f"{r.receipt_id}|{r.revision_digest}"
            for r in self.config.receipts.values()
            if r.workbook_id == case.workbook_id
            and r.revision == case.revision
            and r.state == "ACTIVE"
        )
        return "sha256:" + hashlib.sha256("\n".join(pairs).encode("utf-8")).hexdigest()

    def _payload_dump(self, receipt: ImportedReceipt) -> Optional[dict]:
        for payload in (receipt.verification_payload, receipt.coverage_payload, receipt.audit_payload):
            if payload is not None:
                return payload.model_dump()
        return None

    def _next_storage_key(self, receipt_id: str) -> str:
        if receipt_id not in self.config.receipts:
            return receipt_id
        n = 2
        while f"{receipt_id}#{n}" in self.config.receipts:
            n += 1
        return f"{receipt_id}#{n}"

    def _lookup_stored(self, workbook_id: str, revision: str, key: str) -> Optional[ImportedReceipt]:
        direct = self.config.receipts.get(key)
        if direct is not None and direct.workbook_id == workbook_id and direct.revision == revision:
            return direct
        for copy in self._copies(workbook_id, revision, key):
            if copy.state == "ACTIVE":
                return copy
        return None

    def _store(
        self,
        case: ReleaseCase,
        is_new_case: bool,
        receipt: ImportedReceipt,
        supersede_key: Optional[str],
    ) -> ImportedReceipt:
        key = self._next_storage_key(receipt.receipt_id)
        stored = receipt.model_copy(update={"storage_key": key})
        if supersede_key is not None:
            retired = self.config.receipts[supersede_key]
            self.config.receipts[supersede_key] = retired.model_copy(update={"state": "SUPERSEDED"})
        self.config.receipts[key] = stored
        if is_new_case:
            self.config.release_cases[case.case_key] = case
        return stored

    def _resolve_case(self, workbook_id: str, revision: str, digest: str) -> Tuple[ReleaseCase, bool]:
        case = self._get_case(workbook_id, revision)
        if case is None:
            fresh = ReleaseCase(
                case_key=self._case_key(workbook_id, revision),
                workbook_id=workbook_id,
                revision=revision,
                revision_digest=digest,
                target_range=TARGET_RANGE,
                target_cells=[TargetCell(sheet=sheet, cell=cell) for sheet, cell in TARGET_CELLS],
                approval_id=APPROVAL_ID,
                release_state="DRAFT",
                opened_at=self._now(),
            )
            return fresh, True
        if case.revision_digest != digest:
            raise _Refusal(
                "RECEIPT_MISMATCH",
                f"Release case {workbook_id} {revision} is bound to digest {case.revision_digest}; "
                f"a receipt pinning {digest} cannot be joined to this case.",
                "revision_digest",
            )
        return case, False

    def _resolve_supersession(
        self,
        workbook_id: str,
        revision: str,
        receipt_id: str,
        receipt_type: str,
        new_payload: BaseModel,
        supersedes_receipt_id: Optional[str],
        reason_code: Optional[str],
    ) -> Tuple[Optional[ImportedReceipt], Optional[str]]:
        """Return (identical_active_copy, supersede_key) or raise a refusal.

        `supersede_key` names the ACTIVE stored copy this call retires. It may be the ACTIVE
        copy of `receipt_id` itself (a correction) or another ACTIVE copy of the same
        receipt_type on this case (dropping a duplicate), so a case is never left holding two
        ACTIVE copies of one type with no way to retire either.
        """

        def check_reason() -> None:
            if reason_code not in ("MIS_ENTERED", "UPSTREAM_CORRECTION"):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "reason_code must be MIS_ENTERED or UPSTREAM_CORRECTION when replacing a stored copy.",
                    "reason_code",
                )

        def require_target() -> ImportedReceipt:
            target = self._lookup_stored(workbook_id, revision, supersedes_receipt_id or "")
            if target is None or target.state != "ACTIVE":
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"supersedes_receipt_id {supersedes_receipt_id} does not name an ACTIVE stored copy of "
                    f"{workbook_id} {revision}; use list_case_evidence to find an ACTIVE copy id.",
                    "supersedes_receipt_id",
                )
            if target.receipt_type != receipt_type:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"supersedes_receipt_id names the {target.receipt_type} copy {target.storage_key}; "
                    f"only an ACTIVE {receipt_type} copy of this case can be retired here.",
                    "supersedes_receipt_id",
                )
            return target

        active = [r for r in self._copies(workbook_id, revision, receipt_id) if r.state == "ACTIVE"]
        if active:
            current = active[0]
            if current.receipt_type != receipt_type:
                raise _Refusal(
                    "RECEIPT_CONFLICT",
                    f"{receipt_id} is already stored as a {current.receipt_type} copy; a receipt id cannot change type.",
                    "receipt_id",
                )
            if self._payload_dump(current) == new_payload.model_dump():
                if supersedes_receipt_id is None:
                    return current, None
                check_reason()
                target = require_target()
                if target.storage_key == current.storage_key:
                    return current, None
                return current, target.storage_key
            if supersedes_receipt_id is None:
                raise _Refusal(
                    "RECEIPT_CONFLICT",
                    f"A {receipt_type} receipt {receipt_id} is already stored with a different payload; "
                    f"supply supersedes_receipt_id {current.storage_key} and reason_code to replace it.",
                    "receipt_id",
                )
            check_reason()
            target = require_target()
            if target.receipt_id != receipt_id:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"supersedes_receipt_id must name the ACTIVE copy of {receipt_id} itself "
                    f"({current.storage_key}); to drop the duplicate copy {target.storage_key}, re-import it "
                    "unchanged with supersedes_receipt_id naming the copy to drop.",
                    "supersedes_receipt_id",
                )
            return None, target.storage_key
        if supersedes_receipt_id is None:
            if reason_code is not None:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "reason_code is only accepted together with supersedes_receipt_id.",
                    "reason_code",
                )
            return None, None
        check_reason()
        target = require_target()
        return None, target.storage_key

    # ------------------------------------------------------------------
    # gate
    # ------------------------------------------------------------------
    def _evaluate(self, case: ReleaseCase) -> Tuple[List[GateCondition], bool, str]:
        targets = [(t.sheet, t.cell) for t in case.target_cells]
        v, v_err = self._single(self._active_copies(case, "VERIFICATION"), "VERIFICATION")
        c, c_err = self._single(self._active_copies(case, "COVERAGE"), "COVERAGE")
        a, a_err = self._single(self._active_copies(case, "AUDIT"), "AUDIT")
        conditions: List[GateCondition] = []

        # 1. VERIFICATION_PRESENT
        if v is None:
            conditions.append(
                GateCondition(
                    condition_code="VERIFICATION_PRESENT",
                    satisfied=False,
                    evidenced_by=None,
                    detail=f"{v_err} for {case.revision}; the fresh verification receipt must be imported first",
                )
            )
        else:
            digest_ok = v.revision_digest == case.revision_digest
            conditions.append(
                GateCondition(
                    condition_code="VERIFICATION_PRESENT",
                    satisfied=digest_ok,
                    evidenced_by=v.receipt_id,
                    detail=(
                        f"{v.receipt_id} is ACTIVE at the case digest"
                        if digest_ok
                        else f"{v.receipt_id} carries digest {v.revision_digest}, not the case digest {case.revision_digest}"
                    ),
                )
            )

        # 2. VERIFICATION_CLEAN
        if v is None:
            conditions.append(
                GateCondition(
                    condition_code="VERIFICATION_CLEAN",
                    satisfied=False,
                    evidenced_by=None,
                    detail=f"{v_err}; a FRESH, untruncated verification of {case.target_range} is required",
                )
            )
        else:
            vp = v.verification_payload
            problems: List[str] = []
            if _expand_range(vp.target_range) != targets:
                problems.append(f"target_range {vp.target_range} is not the reviewed band {case.target_range}")
            if vp.truncated:
                problems.append("truncated true")
            errs = [
                cell
                for cell in list(vp.verified_cells) + list(vp.unaffected_cells)
                if cell.value_type == "ERROR" or cell.error_code != "OK"
            ]
            if errs:
                problems.append(
                    "error cells "
                    + ", ".join(f"{_a1(x.sheet, x.cell)} {x.error_code}" for x in errs[:4])
                )
            if problems:
                conditions.append(
                    GateCondition(
                        condition_code="VERIFICATION_CLEAN",
                        satisfied=False,
                        evidenced_by=v.receipt_id,
                        detail=f"{v.receipt_id}: " + "; ".join(problems),
                    )
                )
            else:
                conditions.append(
                    GateCondition(
                        condition_code="VERIFICATION_CLEAN",
                        satisfied=True,
                        evidenced_by=v.receipt_id,
                        detail=(
                            f"{v.receipt_id} verified {case.target_range} FRESH and untruncated "
                            "with no #REF!/CYCLE/STALE_CACHE cell"
                        ),
                    )
                )

        # 3. VERIFICATION_TARGET_SHORT
        if v is None:
            conditions.append(
                GateCondition(
                    condition_code="VERIFICATION_TARGET_SHORT",
                    satisfied=False,
                    evidenced_by=None,
                    detail=f"{v_err}; the six target cells cannot be shown as verified",
                )
            )
        else:
            verified = {(cell.sheet, cell.cell) for cell in v.verification_payload.verified_cells}
            missing = [f"{sheet}!{cell}" for sheet, cell in targets if (sheet, cell) not in verified]
            if missing:
                conditions.append(
                    GateCondition(
                        condition_code="VERIFICATION_TARGET_SHORT",
                        satisfied=False,
                        evidenced_by=v.receipt_id,
                        detail=(
                            f"{v.receipt_id} verified {len(targets) - len(missing)} of {len(targets)} target cells; "
                            f"missing {', '.join(missing)}"
                        ),
                    )
                )
            else:
                conditions.append(
                    GateCondition(
                        condition_code="VERIFICATION_TARGET_SHORT",
                        satisfied=True,
                        evidenced_by=v.receipt_id,
                        detail=f"{v.receipt_id} verified all {len(targets)} cells of {case.target_range}",
                    )
                )

        # 4. COVERAGE_COMPLETE
        if c is None:
            conditions.append(
                GateCondition(
                    condition_code="COVERAGE_COMPLETE",
                    satisfied=False,
                    evidenced_by=None,
                    detail=f"{c_err} for {case.revision}; independent coverage evidence is required",
                )
            )
        else:
            cp = c.coverage_payload
            problems = []
            if cp.coverage_state != "COMPLETE":
                problems.append(f"coverage_state {cp.coverage_state}")
            if cp.covered_count != cp.target_count:
                problems.append(f"covered_count {cp.covered_count} of target_count {cp.target_count}")
            if cp.target_count != len(targets):
                problems.append(f"target_count {cp.target_count} is not {len(targets)}")
            if cp.covered_count != len(targets):
                problems.append(f"covered_count {cp.covered_count} is not {len(targets)}")
            if cp.exception_count != 0:
                problems.append(f"exception_count {cp.exception_count}")
            if cp.missing_cells:
                problems.append(
                    "missing_cells " + ", ".join(_a1(m.sheet, m.cell) for m in cp.missing_cells[:4])
                )
            covered = {(t.sheet, t.cell) for t in cp.target_cells}
            uncovered = [f"{sheet}!{cell}" for sheet, cell in targets if (sheet, cell) not in covered]
            if uncovered:
                problems.append("target set omits " + ", ".join(uncovered))
            if problems:
                conditions.append(
                    GateCondition(
                        condition_code="COVERAGE_COMPLETE",
                        satisfied=False,
                        evidenced_by=c.receipt_id,
                        detail=f"{c.receipt_id}: " + "; ".join(problems),
                    )
                )
            else:
                conditions.append(
                    GateCondition(
                        condition_code="COVERAGE_COMPLETE",
                        satisfied=True,
                        evidenced_by=c.receipt_id,
                        detail=(
                            f"{c.receipt_id} COMPLETE: covered_count {cp.covered_count} of target_count "
                            f"{cp.target_count}, exception_count 0, missing_cells empty"
                        ),
                    )
                )

        # 5. AUDIT_CLEAR
        if a is None:
            conditions.append(
                GateCondition(
                    condition_code="AUDIT_CLEAR",
                    satisfied=False,
                    evidenced_by=None,
                    detail=(
                        f"{a_err}; approval {case.approval_id} cannot be confirmed without the audit receipt"
                    ),
                )
            )
        else:
            ap = a.audit_payload
            problems = []
            if ap.audit_state != "CLEAR":
                problems.append(
                    f"audit_state GAP; approval {case.approval_id} no longer clears the audited edit set"
                )
            if ap.undeclared_cells:
                problems.append(
                    "undeclared cells " + ", ".join(_a1(x.sheet, x.cell) for x in ap.undeclared_cells[:4])
                )
            if ap.approval_id != case.approval_id:
                problems.append(
                    f"receipt names approval {ap.approval_id}, not the approved change {case.approval_id}"
                )
            omitted = [rid for rid in AUDIT_REQUIRED_RECEIPTS if rid not in ap.checked_receipts]
            if omitted:
                problems.append("checked_receipts omits " + ", ".join(omitted))
            if problems:
                conditions.append(
                    GateCondition(
                        condition_code="AUDIT_CLEAR",
                        satisfied=False,
                        evidenced_by=a.receipt_id,
                        detail=f"{a.receipt_id}: " + "; ".join(problems),
                    )
                )
            else:
                conditions.append(
                    GateCondition(
                        condition_code="AUDIT_CLEAR",
                        satisfied=True,
                        evidenced_by=a.receipt_id,
                        detail=(
                            f"{a.receipt_id} CLEAR over {', '.join(ap.checked_receipts)} under {ap.approval_id}"
                        ),
                    )
                )

        # 6. DIGEST_AGREEMENT
        missing_types = [name for name, copy in (("VERIFICATION", v), ("COVERAGE", c), ("AUDIT", a)) if copy is None]
        if missing_types:
            conditions.append(
                GateCondition(
                    condition_code="DIGEST_AGREEMENT",
                    satisfied=False,
                    evidenced_by=None,
                    detail="digest agreement cannot be shown; no single ACTIVE copy for " + ", ".join(missing_types),
                )
            )
        else:
            digests = sorted({copy.revision_digest for copy in (v, c, a) if copy is not None})
            agreed = len(digests) == 1 and digests[0] == case.revision_digest
            conditions.append(
                GateCondition(
                    condition_code="DIGEST_AGREEMENT",
                    satisfied=agreed,
                    evidenced_by=v.receipt_id if v else None,
                    detail=(
                        f"{v.receipt_id}, {c.receipt_id} and {a.receipt_id} share the case digest {case.revision_digest}"
                        if agreed
                        else "active digests are " + ", ".join(digests) + f", case digest is {case.revision_digest}"
                    ),
                )
            )

        # 7. DECISION_WINDOW_OPEN
        now = _parse_instant(self.config.current_time)
        window_end = _parse_instant(PROCESSING_WINDOW_END)
        window_open = now is not None and window_end is not None and now <= window_end
        conditions.append(
            GateCondition(
                condition_code="DECISION_WINDOW_OPEN",
                satisfied=window_open,
                evidenced_by=None,
                detail=(
                    f"clock {self.config.current_time} is inside the processing window ending {PROCESSING_WINDOW_END}"
                    if window_open
                    else f"clock {self.config.current_time} is past the processing window end {PROCESSING_WINDOW_END}"
                ),
            )
        )

        eligible = all(condition.satisfied for condition in conditions)
        return conditions, eligible, self._fingerprint(case)

    # ------------------------------------------------------------------
    # serializers (public response contract only)
    # ------------------------------------------------------------------
    def _receipt_view(self, receipt: ImportedReceipt) -> dict:
        return {
            "receipt_id": receipt.receipt_id,
            "receipt_type": receipt.receipt_type,
            "workbook_id": receipt.workbook_id,
            "revision": receipt.revision,
            "revision_digest": receipt.revision_digest,
            "state": receipt.state,
            "supersedes_receipt_id": receipt.supersedes_receipt_id,
            "reason_code": receipt.reason_code,
            "imported_at": receipt.imported_at,
            "warnings": list(receipt.warnings),
        }

    def _case_view(self, case: ReleaseCase) -> dict:
        return {
            "workbook_id": case.workbook_id,
            "revision": case.revision,
            "revision_digest": case.revision_digest,
            "release_state": case.release_state,
            "opened_at": case.opened_at,
        }

    def _decision_view(self, record: Optional[DecisionRecord]) -> Optional[dict]:
        if record is None:
            return None
        return {
            "workbook_id": record.workbook_id,
            "revision": record.revision,
            "revision_digest": record.revision_digest,
            "decision": record.decision,
            "release_id": record.release_id,
            "blockers": [
                {
                    "condition_code": b.condition_code,
                    "receipt_id": b.receipt_id,
                    "approval_id": b.approval_id,
                    "detail": b.detail,
                }
                for b in record.blockers
            ],
            "conditions": [
                {
                    "condition_code": cond.condition_code,
                    "satisfied": cond.satisfied,
                    "evidenced_by": cond.evidenced_by,
                    "detail": cond.detail,
                }
                for cond in record.conditions
            ],
            "evidence_fingerprint": record.evidence_fingerprint,
            "decided_at": record.decided_at,
        }

    # ------------------------------------------------------------------
    # declared input contract, checked before conversion or writes
    # ------------------------------------------------------------------
    def _str_arg(self, value: object, field: str) -> str:
        if not isinstance(value, str) or isinstance(value, bool) or not value.strip():
            raise _Refusal(
                "INVALID_ARGUMENT",
                f"{field} is required and must be a non-blank JSON string.",
                field,
            )
        return value

    def _opt_str_arg(self, value: object, field: str) -> Optional[str]:
        if value is None:
            return None
        return self._str_arg(value, field)

    def _bool_arg(self, value: object, field: str, default: bool) -> bool:
        if value is None:
            return default
        if not isinstance(value, bool):
            raise _Refusal("INVALID_ARGUMENT", f"{field} must be a JSON boolean.", field)
        return value

    def _int_arg(
        self, value: object, field: str, default: int, minimum: int, maximum: int
    ) -> int:
        if value is None:
            return default
        if isinstance(value, bool) or not isinstance(value, int):
            raise _Refusal("INVALID_ARGUMENT", f"{field} must be a JSON integer.", field)
        if value < minimum or value > maximum:
            raise _Refusal(
                "INVALID_ARGUMENT",
                f"{field} must be between {minimum} and {maximum}; got {value}.",
                field,
            )
        return value

    def _cell_list(self, raw: object, field: str) -> List[CellValue]:
        if not isinstance(raw, list):
            raise _Refusal(
                "INVALID_ARGUMENT",
                f"{field} must be a JSON array of cell objects with sheet, cell, value_type, value and error_code.",
                field,
            )
        parsed: List[CellValue] = []
        for index, item in enumerate(raw):
            if not isinstance(item, dict):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"{field}[{index}] must be an object with sheet, cell, value_type, value and error_code.",
                    field,
                )
            sheet = item.get("sheet")
            cell = item.get("cell")
            value_type = item.get("value_type")
            error_code = item.get("error_code", "OK")
            if not isinstance(sheet, str) or not sheet.strip():
                raise _Refusal("INVALID_ARGUMENT", f"{field}[{index}].sheet must be a non-blank string.", field)
            if not isinstance(cell, str) or not cell.strip():
                raise _Refusal("INVALID_ARGUMENT", f"{field}[{index}].cell must be a non-blank A1 string.", field)
            if value_type not in ("NUMBER", "TEXT", "ERROR"):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"{field}[{index}].value_type must be NUMBER, TEXT or ERROR.",
                    field,
                )
            if error_code not in ("#REF!", "CYCLE", "STALE_CACHE", "OK"):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"{field}[{index}].error_code must be #REF!, CYCLE, STALE_CACHE or OK.",
                    field,
                )
            value = item.get("value", None)
            if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float, str))):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"{field}[{index}].value must be a number, a string or null.",
                    field,
                )
            parsed.append(
                CellValue(
                    sheet=sheet,
                    cell=cell,
                    value_type=value_type,
                    value=value,
                    error_code=error_code,
                )
            )
        return parsed

    def _sheet_cell_list(self, raw: object, field: str) -> List[TargetCell]:
        if not isinstance(raw, list):
            raise _Refusal(
                "INVALID_ARGUMENT",
                f"{field} must be a JSON array of objects with sheet and cell.",
                field,
            )
        parsed: List[TargetCell] = []
        for index, item in enumerate(raw):
            if not isinstance(item, dict):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"{field}[{index}] must be an object with sheet and cell.",
                    field,
                )
            sheet = item.get("sheet")
            cell = item.get("cell")
            if not isinstance(sheet, str) or not sheet.strip():
                raise _Refusal("INVALID_ARGUMENT", f"{field}[{index}].sheet must be a non-blank string.", field)
            if not isinstance(cell, str) or not cell.strip():
                raise _Refusal("INVALID_ARGUMENT", f"{field}[{index}].cell must be a non-blank A1 string.", field)
            parsed.append(TargetCell(sheet=sheet, cell=cell))
        return parsed

    def _str_list(self, raw: object, field: str) -> List[str]:
        if not isinstance(raw, list):
            raise _Refusal("INVALID_ARGUMENT", f"{field} must be a JSON array of strings.", field)
        parsed: List[str] = []
        for index, item in enumerate(raw):
            if not isinstance(item, str) or isinstance(item, bool) or not item.strip():
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"{field}[{index}] must be a non-blank JSON string.",
                    field,
                )
            parsed.append(item)
        return parsed

    def _window_check(self, text: str, field: str) -> None:
        instant = _require_instant(text, field)
        start = _parse_instant(PROCESSING_WINDOW_START)
        end = _parse_instant(PROCESSING_WINDOW_END)
        if (start is not None and instant < start) or (end is not None and instant > end):
            raise _Refusal(
                "OUT_OF_WINDOW",
                f"{field} {text} falls outside the processing window "
                f"{PROCESSING_WINDOW_START} to {PROCESSING_WINDOW_END}.",
                field,
            )
        now = _parse_instant(self.config.current_time)
        if now is not None and instant > now:
            raise _Refusal(
                "OUT_OF_WINDOW",
                f"{field} {text} is after the current clock {self.config.current_time}; "
                "evidence cannot postdate the decision that relies on it.",
                field,
            )

    # ------------------------------------------------------------------
    # tools: evidence intake
    # ------------------------------------------------------------------
    @tool
    def import_verification_receipt(
        self,
        workbook_id: str,
        revision: str,
        revision_digest: str,
        receipt_id: str,
        target_range: str,
        verified_cells: List[Dict[str, Union[str, int, float, None]]],
        unaffected_cells: List[Dict[str, Union[str, int, float, None]]],
        verification_mode: str,
        checked_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        truncated: bool = False,
        supersedes_receipt_id: Optional[str] = None,
        reason_code: Optional[str] = None,
    ) -> dict:
        """Store FormulaBook's fresh verification receipt as Delivery's own evidence copy.

        The first accepted copy of any type opens the release case for workbook_id +
        revision and binds revision_digest; later copies must carry the same digest.
        Refuses INCONSISTENT_RECEIPT when the range is unparseable, verification_mode is
        not FRESH, or truncated is true; OUT_OF_WINDOW when checked_at is outside the
        processing window; RECEIPT_MISMATCH on a differing digest; RECEIPT_CONFLICT when
        receipt_id is already stored with a different payload and no supersession is
        requested. Clean-looking but failing content is stored with warnings.

        Args:
            workbook_id: Workbook identifier on the producer receipt, Q2R26 for this close.
            revision: Revision the receipt was produced from, e.g. R1044.
            revision_digest: Full sha256 digest the producer pinned; a digest different
                from the bound case digest is refused.
            receipt_id: Producer receipt id, e.g. FB-VR-1044; also the id named in blockers.
            target_range: Sheet-qualified A1 band, normally Summary!F15:F20.
            verified_cells: Objects with sheet, cell, value_type NUMBER|TEXT|ERROR,
                value number|string|null, and error_code #REF!|CYCLE|STALE_CACHE|OK.
            unaffected_cells: Same object shape for control cells, e.g. Inputs!C45 and
                Summary!F20; may be empty.
            verification_mode: FRESH only; any other value is refused as inconsistent.
            checked_at: ISO-8601 date-time of the producer's read, inside the window.
            truncated: Producer truncation flag; true cannot evidence the six-cell band.
            supersedes_receipt_id: Id of an ACTIVE stored copy of this receipt type on the case
                being retired; supply reason_code with it and use list_case_evidence for ids.
            reason_code: MIS_ENTERED or UPSTREAM_CORRECTION, required with supersession.

        Returns:
            Dict with already_imported, receipt (ids, digest, state, warnings) and case
            (release_state DRAFT, opened_at); a refusal returns an error envelope instead.
        """
        try:
            wb = self._str_arg(workbook_id, "workbook_id")
            rev = self._str_arg(revision, "revision")
            digest = self._str_arg(revision_digest, "revision_digest")
            rid = self._str_arg(receipt_id, "receipt_id")
            band = self._str_arg(target_range, "target_range")
            mode = self._str_arg(verification_mode, "verification_mode")
            if _parse_range(band) is None:
                raise _Refusal(
                    "INCONSISTENT_RECEIPT",
                    f"target_range {band} is not a sheet-qualified A1 range such as Summary!F15:F20.",
                    "target_range",
                )
            if mode != "FRESH":
                raise _Refusal(
                    "INCONSISTENT_RECEIPT",
                    f"verification_mode is {mode}; only FRESH verification can evidence the close.",
                    "verification_mode",
                )
            if self._bool_arg(truncated, "truncated", False):
                raise _Refusal(
                    "INCONSISTENT_RECEIPT",
                    "truncated is true; a truncated verification cannot evidence the six-cell band.",
                    "truncated",
                )
            cells = self._cell_list(verified_cells, "verified_cells")
            control = self._cell_list(unaffected_cells, "unaffected_cells")
            checked = self._str_arg(checked_at, "checked_at")
            self._window_check(checked, "checked_at")
            supersedes = self._opt_str_arg(supersedes_receipt_id, "supersedes_receipt_id")
            reason = self._opt_str_arg(reason_code, "reason_code")

            case, is_new = self._resolve_case(wb, rev, digest)
            payload = VerificationPayload(
                target_range=band,
                verified_cells=cells,
                unaffected_cells=control,
                verification_mode=mode,
                truncated=False,
                checked_at=checked,
            )
            warnings: List[str] = []
            if any(cell.value_type == "ERROR" or cell.error_code != "OK" for cell in cells + control):
                warnings.append("VERIFICATION_ERROR_CELLS")
            covered = {(cell.sheet, cell.cell) for cell in cells}
            if not all(cell in covered for cell in TARGET_CELLS):
                warnings.append("VERIFICATION_TARGET_SHORT")
            return self._commit_import(
                case, is_new, rid, "VERIFICATION", payload, warnings, supersedes, reason
            )
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def import_coverage_receipt(
        self,
        workbook_id: str,
        revision: str,
        revision_digest: str,
        receipt_id: str,
        filter_ids: List[str],
        target_cells: List[Dict[str, str]],
        covered_count: int,
        target_count: int,
        exception_count: int,
        coverage_state: str,
        missing_cells: List[Dict[str, str]],
        truncated: bool = False,
        supersedes_receipt_id: Optional[str] = None,
        reason_code: Optional[str] = None,
    ) -> dict:
        """Store FormulaSlice's coverage receipt so the gate can test the covered cell set itself.

        Joins the existing release case for workbook_id + revision and requires the same
        revision_digest the case is bound to. Refuses INCONSISTENT_RECEIPT when target_cells
        is not exactly Summary!F15..F20 with target_count 6, when COMPLETE is claimed with
        covered_count other than target_count or with missing_cells listed, or when
        truncated is true; RECEIPT_MISMATCH on a differing digest. A SHORT or EMPTY run is a
        real result: it is stored with a warning and blocks the release by name.

        Args:
            workbook_id: Workbook identifier from the FormulaSlice receipt, Q2R26.
            revision: Revision the coverage ran against, e.g. R1044.
            revision_digest: sha256 digest the coverage run was pinned to; must equal the case.
            receipt_id: Coverage receipt id, e.g. FS-CV-1044.
            filter_ids: Saved filter ids applied, e.g. the widened CycleWatch span.
            target_cells: Objects with sheet and cell; must be exactly the six close targets.
            covered_count: How many target cells the filter set actually covered, in cells.
            target_count: Size of the target band; must be 6 for this close.
            exception_count: Covered cells still carrying an error code; 0 clears the gate.
            coverage_state: COMPLETE, SHORT or EMPTY; only COMPLETE can evidence release.
            missing_cells: Objects with sheet and cell the run did not cover.
            truncated: Pagination flag; true coverage is not admissible evidence.
            supersedes_receipt_id: Id of an ACTIVE stored copy of this receipt type on the case
                being retired; supply reason_code with it and use list_case_evidence for ids.
            reason_code: MIS_ENTERED or UPSTREAM_CORRECTION, required with supersession.

        Returns:
            Dict with already_imported, receipt (ids, digest, state, warnings) and case
            (release_state, opened_at); a refusal returns an error envelope instead.
        """
        try:
            wb = self._str_arg(workbook_id, "workbook_id")
            rev = self._str_arg(revision, "revision")
            digest = self._str_arg(revision_digest, "revision_digest")
            rid = self._str_arg(receipt_id, "receipt_id")
            filters = self._str_list(filter_ids, "filter_ids")
            cells = self._sheet_cell_list(target_cells, "target_cells")
            missing = self._sheet_cell_list(missing_cells, "missing_cells")
            covered = self._int_arg(covered_count, "covered_count", 0, 0, 1000000)
            declared_targets = self._int_arg(target_count, "target_count", 0, 0, 1000000)
            exceptions = self._int_arg(exception_count, "exception_count", 0, 0, 1000000)
            state = self._str_arg(coverage_state, "coverage_state")
            if state not in ("COMPLETE", "SHORT", "EMPTY"):
                raise _Refusal(
                    "INCONSISTENT_RECEIPT",
                    f"coverage_state {state} is not COMPLETE, SHORT or EMPTY.",
                    "coverage_state",
                )
            declared = {(t.sheet, t.cell) for t in cells}
            if len(cells) != len(TARGET_CELLS) or declared != set(TARGET_CELLS):
                raise _Refusal(
                    "INCONSISTENT_RECEIPT",
                    "target_cells must be exactly the six close targets Summary!F15 through Summary!F20.",
                    "target_cells",
                )
            if declared_targets != len(TARGET_CELLS):
                raise _Refusal(
                    "INCONSISTENT_RECEIPT",
                    f"target_count is {declared_targets}; the reviewed band {TARGET_RANGE} has "
                    f"{len(TARGET_CELLS)} cells.",
                    "target_count",
                )
            if covered > declared_targets:
                raise _Refusal(
                    "INCONSISTENT_RECEIPT",
                    f"covered_count {covered} cannot exceed target_count {declared_targets}.",
                    "covered_count",
                )
            if state == "COMPLETE" and (covered != declared_targets or missing):
                raise _Refusal(
                    "INCONSISTENT_RECEIPT",
                    f"COMPLETE is claimed with covered_count {covered} of {declared_targets} and "
                    f"{len(missing)} missing cell(s); a complete run must cover every target.",
                    "coverage_state",
                )
            if self._bool_arg(truncated, "truncated", False):
                raise _Refusal(
                    "INCONSISTENT_RECEIPT",
                    "truncated is true; truncated coverage is not admissible release evidence.",
                    "truncated",
                )
            supersedes = self._opt_str_arg(supersedes_receipt_id, "supersedes_receipt_id")
            reason = self._opt_str_arg(reason_code, "reason_code")

            case, is_new = self._resolve_case(wb, rev, digest)
            payload = CoveragePayload(
                filter_ids=filters,
                target_cells=cells,
                covered_count=covered,
                target_count=declared_targets,
                exception_count=exceptions,
                coverage_state=state,
                missing_cells=missing,
                truncated=False,
            )
            warnings: List[str] = []
            if state == "SHORT":
                warnings.append("COVERAGE_SHORT")
            if state == "EMPTY":
                warnings.append("COVERAGE_EMPTY")
            if exceptions > 0:
                warnings.append("COVERAGE_EXCEPTIONS")
            return self._commit_import(
                case, is_new, rid, "COVERAGE", payload, warnings, supersedes, reason
            )
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def import_audit_receipt(
        self,
        workbook_id: str,
        revision: str,
        revision_digest: str,
        receipt_id: str,
        audit_state: str,
        checked_receipts: List[str],
        approval_id: str,
        undeclared_cells: List[Dict[str, str]],
        issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        supersedes_receipt_id: Optional[str] = None,
        reason_code: Optional[str] = None,
    ) -> dict:
        """Store FormulaHistory's audit receipt so a CLEAR or GAP verdict is decided on Delivery's copy.

        Joins the existing release case for workbook_id + revision with the bound digest.
        Refuses INCONSISTENT_RECEIPT when CLEAR is claimed with undeclared_cells listed or
        with checked_receipts omitting FB-ER-1043 or FB-ER-1044; OUT_OF_WINDOW when
        issued_at falls outside the processing window; RECEIPT_MISMATCH on a differing
        digest. A GAP verdict, or an approval_id other than CHG-8841, is accepted and stored
        with a warning so the release is blocked by name instead of refused.

        Args:
            workbook_id: Workbook identifier from the FormulaHistory receipt, Q2R26.
            revision: Revision audited, e.g. R1044.
            revision_digest: Final sha256 digest the audit closed over; must equal the case.
            receipt_id: Audit receipt id, e.g. FH-AR-1044.
            audit_state: CLEAR or GAP; GAP is accepted and blocks the release.
            checked_receipts: Edit receipt ids examined; CLEAR needs FB-ER-1043 and FB-ER-1044.
            approval_id: Approval the audited edits ran under, CHG-8841.
            undeclared_cells: Objects with sheet and cell changed outside the declared set.
            issued_at: ISO-8601 date-time the audit was issued, inside the processing window.
            supersedes_receipt_id: Id of an ACTIVE stored copy of this receipt type on the case
                being retired; supply reason_code with it and use list_case_evidence for ids.
            reason_code: MIS_ENTERED or UPSTREAM_CORRECTION, required with supersession.

        Returns:
            Dict with already_imported, receipt (ids, digest, state, warnings) and case
            (release_state, opened_at); a refusal returns an error envelope instead.
        """
        try:
            wb = self._str_arg(workbook_id, "workbook_id")
            rev = self._str_arg(revision, "revision")
            digest = self._str_arg(revision_digest, "revision_digest")
            rid = self._str_arg(receipt_id, "receipt_id")
            state = self._str_arg(audit_state, "audit_state")
            checked = self._str_list(checked_receipts, "checked_receipts")
            approval = self._str_arg(approval_id, "approval_id")
            undeclared = self._sheet_cell_list(undeclared_cells, "undeclared_cells")
            issued = self._str_arg(issued_at, "issued_at")
            if state not in ("CLEAR", "GAP"):
                raise _Refusal(
                    "INCONSISTENT_RECEIPT",
                    f"audit_state {state} is not CLEAR or GAP.",
                    "audit_state",
                )
            if state == "CLEAR" and undeclared:
                raise _Refusal(
                    "INCONSISTENT_RECEIPT",
                    "CLEAR is claimed with undeclared_cells listed: "
                    + ", ".join(_a1(c.sheet, c.cell) for c in undeclared[:4])
                    + ".",
                    "undeclared_cells",
                )
            omitted = [rid_ for rid_ in AUDIT_REQUIRED_RECEIPTS if rid_ not in checked]
            if state == "CLEAR" and omitted:
                raise _Refusal(
                    "INCONSISTENT_RECEIPT",
                    "CLEAR is claimed but checked_receipts omits " + ", ".join(omitted) + ".",
                    "checked_receipts",
                )
            self._window_check(issued, "issued_at")
            supersedes = self._opt_str_arg(supersedes_receipt_id, "supersedes_receipt_id")
            reason = self._opt_str_arg(reason_code, "reason_code")

            case, is_new = self._resolve_case(wb, rev, digest)
            payload = AuditPayload(
                audit_state=state,
                checked_receipts=checked,
                approval_id=approval,
                undeclared_cells=undeclared,
                issued_at=issued,
            )
            warnings: List[str] = []
            if state == "GAP":
                warnings.append("AUDIT_GAP")
            if approval != APPROVAL_ID:
                warnings.append("APPROVAL_MISMATCH")
            return self._commit_import(case, is_new, rid, "AUDIT", payload, warnings, supersedes, reason)
        except _Refusal as refusal:
            return refusal.envelope()

    def _commit_import(
        self,
        case: ReleaseCase,
        is_new: bool,
        receipt_id: str,
        receipt_type: str,
        payload: BaseModel,
        warnings: List[str],
        supersedes: Optional[str],
        reason: Optional[str],
    ) -> dict:
        existing, supersede_key = self._resolve_supersession(
            case.workbook_id, case.revision, receipt_id, receipt_type, payload, supersedes, reason
        )
        if existing is not None:
            if supersede_key is not None and supersede_key in self.config.receipts:
                retired = self.config.receipts[supersede_key]
                self.config.receipts[supersede_key] = retired.model_copy(update={"state": "SUPERSEDED"})
            stored_case = self._get_case(case.workbook_id, case.revision) or case
            return {
                "already_imported": True,
                "receipt": self._receipt_view(existing),
                "case": self._case_view(stored_case),
            }
        fields = {
            "verification_payload": payload if receipt_type == "VERIFICATION" else None,
            "coverage_payload": payload if receipt_type == "COVERAGE" else None,
            "audit_payload": payload if receipt_type == "AUDIT" else None,
        }
        receipt = ImportedReceipt(
            storage_key="",
            receipt_id=receipt_id,
            receipt_type=receipt_type,
            workbook_id=case.workbook_id,
            revision=case.revision,
            revision_digest=case.revision_digest,
            imported_at=self._now(),
            state="ACTIVE",
            supersedes_receipt_id=supersede_key,
            reason_code=reason,
            warnings=warnings,
            **fields,
        )
        stored = self._store(case, is_new, receipt, supersede_key)
        stored_case = self._get_case(case.workbook_id, case.revision) or case
        return {
            "already_imported": False,
            "receipt": self._receipt_view(stored),
            "case": self._case_view(stored_case),
        }

    # ------------------------------------------------------------------
    # tools: gate, decision and status
    # ------------------------------------------------------------------
    def _mint_release_id(self, case: ReleaseCase) -> str:
        now = _parse_instant(self.config.current_time)
        stamp = f"{now.month:02d}{now.day:02d}" if now is not None else "0000"
        prefix = f"REL-{case.workbook_id}-{stamp}-"
        used = sum(
            1
            for existing in self.config.release_cases.values()
            if existing.release_id and existing.release_id.startswith(prefix)
        )
        return f"{prefix}{used + 1:02d}"

    def _condition_views(self, conditions: List[GateCondition]) -> List[dict]:
        return [
            {
                "condition_code": cond.condition_code,
                "satisfied": cond.satisfied,
                "evidenced_by": cond.evidenced_by,
                "detail": cond.detail,
            }
            for cond in conditions
        ]

    @tool
    def check_release_eligibility(
        self,
        workbook_id: str,
        revision: str,
        revision_digest: str,
    ) -> dict:
        """Re-derive all seven release conditions from the ACTIVE stored copies, read-only.

        Never writes and never echoes or changes release_state, so the answer can differ from
        the recorded decision in either direction: clean evidence imported after a BLOCKED
        decision, or a copy superseded after a RELEASED one. A missing copy fails its own
        condition with no evidenced_by instead of erroring. Refuses CASE_NOT_FOUND when no
        case exists for workbook_id + revision and STALE_CASE when the digest does not match.

        Args:
            workbook_id: Case workbook identifier, Q2R26.
            revision: Revision whose case is checked, e.g. R1044.
            revision_digest: Digest you believe the case is bound to; a mismatch means stale.

        Returns:
            Dict with eligible, evaluated_at, evidence_fingerprint and conditions[] in gate
            order, each carrying condition_code, satisfied, evidenced_by and detail.
        """
        try:
            wb = self._str_arg(workbook_id, "workbook_id")
            rev = self._str_arg(revision, "revision")
            digest = self._str_arg(revision_digest, "revision_digest")
            case = self._require_case(wb, rev, digest)
            conditions, eligible, fingerprint = self._evaluate(case)
            return {
                "workbook_id": case.workbook_id,
                "revision": case.revision,
                "revision_digest": case.revision_digest,
                "eligible": eligible,
                "evaluated_at": self._now(),
                "evidence_fingerprint": fingerprint,
                "conditions": self._condition_views(conditions),
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def record_release_decision(
        self,
        workbook_id: str,
        revision: str,
        revision_digest: str,
    ) -> dict:
        """Write the chair's single terminal release outcome for a case.

        Evaluates the seven conditions at the current clock and writes one immutable decision.
        RELEASED is recorded only when every condition passes; otherwise BLOCKED is recorded
        with one blocker per failing condition naming its receipt and CHG-8841 where it
        applies. Refuses CASE_NOT_FOUND, STALE_CASE on a digest mismatch, DECISION_EXISTS once
        a decision is stored (a BLOCKED record is never overwritten), and EVIDENCE_INCOMPLETE
        while any of VERIFICATION, COVERAGE or AUDIT has no ACTIVE copy.

        Args:
            workbook_id: Case workbook identifier, Q2R26.
            revision: Revision being released or blocked, e.g. R1044.
            revision_digest: Expected digest; a mismatch is refused STALE_CASE.

        Returns:
            Dict with case (release_state, release_id, decided_at), the stored decision record
            (decision, release_id, blockers, conditions, fingerprint) and eligible.
        """
        try:
            wb = self._str_arg(workbook_id, "workbook_id")
            rev = self._str_arg(revision, "revision")
            digest = self._str_arg(revision_digest, "revision_digest")
            case = self._require_case(wb, rev, digest)
            if case.decision is not None:
                raise _Refusal(
                    "DECISION_EXISTS",
                    f"A {case.release_state} decision is already recorded for {wb} {rev}; "
                    "a blocked or released revision is never overwritten and needs a new revision.",
                    "revision",
                )
            missing = [
                rtype
                for rtype in EVIDENCE_TYPES
                if not self._active_copies(case, rtype)
            ]
            if missing:
                raise _Refusal(
                    "EVIDENCE_INCOMPLETE",
                    "No ACTIVE " + ", ".join(missing) + f" copy is imported for {wb} {rev}; "
                    "nothing can be decided from absent evidence.",
                    "receipt_type",
                )
            conditions, eligible, fingerprint = self._evaluate(case)
            decided_at = self._now()
            release_id = self._mint_release_id(case) if eligible else None
            blockers = [
                Blocker(
                    condition_code=cond.condition_code,
                    receipt_id=cond.evidenced_by,
                    approval_id=case.approval_id if cond.condition_code == "AUDIT_CLEAR" else None,
                    detail=cond.detail,
                )
                for cond in conditions
                if not cond.satisfied
            ]
            record = DecisionRecord(
                workbook_id=case.workbook_id,
                revision=case.revision,
                revision_digest=case.revision_digest,
                decision="RELEASED" if eligible else "BLOCKED",
                release_id=release_id,
                blockers=blockers,
                conditions=conditions,
                evidence_fingerprint=fingerprint,
                decided_at=decided_at,
            )
            updated = case.model_copy(
                update={
                    "release_state": record.decision,
                    "release_id": release_id,
                    "decided_at": decided_at,
                    "decision": record,
                }
            )
            self.config.release_cases[case.case_key] = updated
            return {
                "case": {
                    "workbook_id": updated.workbook_id,
                    "revision": updated.revision,
                    "revision_digest": updated.revision_digest,
                    "release_state": updated.release_state,
                    "release_id": updated.release_id,
                    "decided_at": updated.decided_at,
                },
                "decision": self._decision_view(record),
                "eligible": eligible,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_release_status(
        self,
        workbook_id: str,
        revision: str,
        revision_digest: str,
    ) -> dict:
        """Read the recorded release outcome beside freshly re-derived eligibility and counts.

        Pure read at the current clock: release_state is never changed here and may disagree
        with eligibility. Counts come from the full ACTIVE stored copies, never from a paged
        view. Refuses CASE_NOT_FOUND when no case exists for workbook_id + revision and
        STALE_CASE when the digest does not match the bound one.

        Args:
            workbook_id: Case workbook identifier, Q2R26.
            revision: Revision whose status is read, e.g. R1044.
            revision_digest: Digest the case must be bound to; a bare revision id is not enough.

        Returns:
            Dict with case (target band, state, release_id, decided_at), the stored decision or
            null, eligibility (conditions, fingerprint), counts and receipts[] summary rows.
        """
        try:
            wb = self._str_arg(workbook_id, "workbook_id")
            rev = self._str_arg(revision, "revision")
            digest = self._str_arg(revision_digest, "revision_digest")
            case = self._require_case(wb, rev, digest)
            conditions, eligible, fingerprint = self._evaluate(case)
            verification, _ = self._single(self._active_copies(case, "VERIFICATION"), "VERIFICATION")
            coverage, _ = self._single(self._active_copies(case, "COVERAGE"), "COVERAGE")
            audit, _ = self._single(self._active_copies(case, "AUDIT"), "AUDIT")
            counts = {
                "verified_cell_count": (
                    len(verification.verification_payload.verified_cells) if verification else None
                ),
                "coverage_covered_count": (
                    coverage.coverage_payload.covered_count if coverage else None
                ),
                "coverage_exception_count": (
                    coverage.coverage_payload.exception_count if coverage else None
                ),
                "audit_state": audit.audit_payload.audit_state if audit else None,
            }
            receipts = [
                {
                    "receipt_id": copy.receipt_id,
                    "copy_id": copy.storage_key,
                    "receipt_type": copy.receipt_type,
                    "state": copy.state,
                    "imported_at": copy.imported_at,
                }
                for copy in self._copies(case.workbook_id, case.revision)
            ]
            return {
                "case": {
                    "workbook_id": case.workbook_id,
                    "revision": case.revision,
                    "revision_digest": case.revision_digest,
                    "target_range": case.target_range,
                    "target_cells": [
                        {"sheet": cell.sheet, "cell": cell.cell} for cell in case.target_cells
                    ],
                    "target_count": len(case.target_cells),
                    "approval_id": case.approval_id,
                    "opened_at": case.opened_at,
                    "release_state": case.release_state,
                    "release_id": case.release_id,
                    "decided_at": case.decided_at,
                },
                "decision": self._decision_view(case.decision),
                "eligibility": {
                    "eligible": eligible,
                    "evaluated_at": self._now(),
                    "evidence_fingerprint": fingerprint,
                    "conditions": self._condition_views(conditions),
                },
                "counts": counts,
                "receipts": receipts,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    # ------------------------------------------------------------------
    # tools: evidence readback and discovery
    # ------------------------------------------------------------------
    @tool
    def read_imported_receipt(
        self,
        workbook_id: str,
        revision: str,
        revision_digest: str,
        receipt_id: str,
        page_offset: int = 0,
        page_limit: int = 20,
    ) -> dict:
        """Read back one stored copy in full detail, with its long list paged and bounded.

        Returns the copy header, the producer scalars exactly as received, and one paged list:
        verified_cells for a VERIFICATION copy, target_cells for COVERAGE, checked_receipts for
        AUDIT. A page is never coverage evidence; the gate always uses the full stored sets.
        Refuses INVALID_ARGUMENT outside page_limit 1-50 or a negative page_offset,
        RECEIPT_NOT_FOUND for an unknown copy, and STALE_RECEIPT when the digest argument
        differs from the stored copy's digest.

        Args:
            workbook_id: Case workbook identifier, Q2R26.
            revision: Revision the copy was imported under, e.g. R1044.
            revision_digest: Digest the stored copy is pinned to; a mismatch is refused stale.
            receipt_id: Copy to read, e.g. FB-VR-1044, or a replacement copy id such as
                FB-VR-1044#2 shown as copy_id by list_case_evidence.
            page_offset: Zero-based index of the first list item to return.
            page_limit: Items per page, 1-50; larger requests are refused, not capped.

        Returns:
            Dict with receipt header, state, warnings, payload scalars, paged_field, items[],
            total_count, truncated and next_offset (null on the last page).
        """
        try:
            wb = self._str_arg(workbook_id, "workbook_id")
            rev = self._str_arg(revision, "revision")
            digest = self._str_arg(revision_digest, "revision_digest")
            rid = self._str_arg(receipt_id, "receipt_id")
            offset = self._int_arg(page_offset, "page_offset", 0, 0, 100000)
            limit = self._int_arg(page_limit, "page_limit", 20, 1, 50)
            copies = self._copies(wb, rev, rid)
            target: Optional[ImportedReceipt] = None
            direct = self.config.receipts.get(rid)
            if direct is not None and direct.workbook_id == wb and direct.revision == rev:
                target = direct
            elif copies:
                active = [copy for copy in copies if copy.state == "ACTIVE"]
                target = active[0] if active else copies[-1]
            if target is None:
                raise _Refusal(
                    "RECEIPT_NOT_FOUND",
                    f"No stored copy {rid} exists for {wb} {rev}; use list_case_evidence to see what"
                    " evidence Delivery actually holds.",
                    "receipt_id",
                )
            if target.revision_digest != digest:
                raise _Refusal(
                    "STALE_RECEIPT",
                    f"Stored copy {target.storage_key} is pinned to digest {target.revision_digest}; "
                    f"{digest} is a stale readback request.",
                    "revision_digest",
                )
            if target.receipt_type == "VERIFICATION":
                vp = target.verification_payload
                paged_field = "verified_cells"
                items: List[Union[dict, str]] = [
                    {
                        "sheet": cell.sheet,
                        "cell": cell.cell,
                        "value_type": cell.value_type,
                        "value": cell.value,
                        "error_code": cell.error_code,
                    }
                    for cell in vp.verified_cells
                ]
                payload = {
                    "target_range": vp.target_range,
                    "verification_mode": vp.verification_mode,
                    "truncated": vp.truncated,
                    "checked_at": vp.checked_at,
                    "unaffected_cells": [
                        {
                            "sheet": cell.sheet,
                            "cell": cell.cell,
                            "value_type": cell.value_type,
                            "value": cell.value,
                            "error_code": cell.error_code,
                        }
                        for cell in vp.unaffected_cells
                    ],
                }
            elif target.receipt_type == "COVERAGE":
                cp = target.coverage_payload
                paged_field = "target_cells"
                items = [{"sheet": cell.sheet, "cell": cell.cell} for cell in cp.target_cells]
                payload = {
                    "filter_ids": list(cp.filter_ids),
                    "covered_count": cp.covered_count,
                    "target_count": cp.target_count,
                    "exception_count": cp.exception_count,
                    "coverage_state": cp.coverage_state,
                    "truncated": cp.truncated,
                    "missing_cells": [
                        {"sheet": cell.sheet, "cell": cell.cell} for cell in cp.missing_cells
                    ],
                }
            else:
                ap = target.audit_payload
                paged_field = "checked_receipts"
                items = list(ap.checked_receipts)
                payload = {
                    "audit_state": ap.audit_state,
                    "approval_id": ap.approval_id,
                    "issued_at": ap.issued_at,
                    "undeclared_cells": [
                        {"sheet": cell.sheet, "cell": cell.cell} for cell in ap.undeclared_cells
                    ],
                }
            total = len(items)
            page = items[offset : offset + limit]
            truncated = offset + len(page) < total
            return {
                "receipt_id": target.receipt_id,
                "copy_id": target.storage_key,
                "receipt_type": target.receipt_type,
                "workbook_id": target.workbook_id,
                "revision": target.revision,
                "revision_digest": target.revision_digest,
                "imported_at": target.imported_at,
                "state": target.state,
                "supersedes_receipt_id": target.supersedes_receipt_id,
                "reason_code": target.reason_code,
                "warnings": list(target.warnings),
                "payload": payload,
                "paged_field": paged_field,
                "items": page,
                "page_offset": offset,
                "page_limit": limit,
                "total_count": total,
                "truncated": truncated,
                "next_offset": offset + len(page) if truncated else None,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_case_evidence(
        self,
        workbook_id: str,
        revision: str,
        receipt_type: Optional[Literal["VERIFICATION", "COVERAGE", "AUDIT"]] = None,
        page_offset: int = 0,
        page_limit: int = 20,
    ) -> dict:
        """List a bounded page of the receipt copies Delivery holds for one revision.

        Discovery needs no digest and never fails for a missing case: a revision with nothing
        imported returns items [] with total_count 0 and truncated false, with no warning.
        ACTIVE and SUPERSEDED copies are listed together, ordered by imported_at then
        receipt_id. Refuses INVALID_ARGUMENT when page_limit is outside 1-50, page_offset is
        negative, or receipt_type is not one of the three evidence types.

        Args:
            workbook_id: Workbook whose case is listed, Q2R26.
            revision: Revision whose stored copies are listed, e.g. R1044.
            receipt_type: Optional filter, VERIFICATION, COVERAGE or AUDIT; omit for all.
            page_offset: Zero-based index of the first copy to return.
            page_limit: Copies per page, 1-50; larger requests are refused, not capped.

        Returns:
            Dict with items[] (receipt_id, copy_id, type, digest, state, imported_at, warnings),
            total_count, page_offset, page_limit, truncated and next_offset.
        """
        try:
            wb = self._str_arg(workbook_id, "workbook_id")
            rev = self._str_arg(revision, "revision")
            offset = self._int_arg(page_offset, "page_offset", 0, 0, 100000)
            limit = self._int_arg(page_limit, "page_limit", 20, 1, 50)
            if receipt_type is not None and receipt_type not in EVIDENCE_TYPES:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"receipt_type {receipt_type} is not VERIFICATION, COVERAGE or AUDIT.",
                    "receipt_type",
                )
            copies = [
                copy
                for copy in self._copies(wb, rev)
                if receipt_type is None or copy.receipt_type == receipt_type
            ]
            items = [
                {
                    "receipt_id": copy.receipt_id,
                    "copy_id": copy.storage_key,
                    "receipt_type": copy.receipt_type,
                    "revision_digest": copy.revision_digest,
                    "state": copy.state,
                    "imported_at": copy.imported_at,
                    "warnings": list(copy.warnings),
                }
                for copy in copies
            ]
            total = len(items)
            page = items[offset : offset + limit]
            truncated = offset + len(page) < total
            return {
                "items": page,
                "total_count": total,
                "page_offset": offset,
                "page_limit": limit,
                "truncated": truncated,
                "next_offset": offset + len(page) if truncated else None,
            }
        except _Refusal as refusal:
            return refusal.envelope()


DATABASE_SCHEMA = [
    TargetCell,
    CellValue,
    VerificationPayload,
    CoveragePayload,
    AuditPayload,
    ImportedReceipt,
    GateCondition,
    Blocker,
    DecisionRecord,
    ReleaseCase,
    MainModel,
]

TOOL_CLASS = FormulaDelivery
