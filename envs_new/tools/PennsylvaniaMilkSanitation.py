"""Pennsylvania Milk Sanitation dairy-sanitation officer console.

Imports versioned Conestoga Creamery intake reports, records farm compliance
reviews, and exports versioned CLEARED / WARNING / SUSPENDED / REINSTATED
determinations to Pequea Milk Cooperative.  The console holds only shared
reference rows and its own review/determination records.
"""

import math
import re
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

COOP_ID = "COOP-PEQ-01"
CREAMERY_ID = "PLANT-CON-01"
REGULATOR_ID = "REG-PA-01"

DETERMINATIONS = ("CLEARED", "WARNING", "SUSPENDED", "REINSTATED")
REASON_CODES = (
    "ROUTINE_REVIEW",
    "ANTIBIOTIC_RESIDUE",
    "TEMPERATURE_EXCURSION",
    "SEAL_TAMPER",
    "OTHER",
)
ACCEPTANCE_STATUSES = ("ACCEPTED", "HELD", "REJECTED")
HOLD_REASONS = ("ANTIBIOTIC_RESIDUE", "TEMPERATURE_EXCURSION", "SEAL_TAMPER", "OTHER")
REPORT_STATUSES = ("FINAL", "CORRECTED", "VOID")
DETERMINATION_STATUSES = ("FINAL", "CORRECTED", "WITHDRAWN")
REVIEW_OUTCOMES = ("NO_ACTION", "DETERMINATION")
DRAFT_STATUSES = ("DRAFT", "EXPORTED", "DISCARDED")
DRAFT_KINDS = ("NEW", "CORRECTION", "WITHDRAWAL")
GATE_STATES = ("NO_DETERMINATION", "CLEARED", "WARNING", "SUSPENDED", "LAPSED")
REF_TYPES = (
    "cooperative",
    "hauler",
    "plant/creamery",
    "laboratory",
    "regulator",
    "farm",
    "bulk_tank",
    "tanker",
    "driver",
)

INTAKE_WIRE_FIELDS = (
    "intake_report_id",
    "version",
    "creamery_id",
    "delivery_receipt_id",
    "delivery_receipt_version",
    "farm_id",
    "lab_result_id",
    "lab_result_version",
    "received_at",
    "received_pounds",
    "accepted_pounds",
    "temperature_f",
    "acceptance_status",
    "hold_reason",
    "report_status",
)

DETERMINATION_WIRE_FIELDS = (
    "determination_id",
    "version",
    "coop_id",
    "farm_id",
    "creamery_id",
    "related_intake_report_id",
    "related_intake_report_version",
    "regulator_id",
    "determination",
    "effective_at",
    "expires_at",
    "reason_code",
    "determination_status",
)

_OMIT_EXPIRES = "__omit__"

_RE_REVIEW = re.compile(r"RV-2026-(\d+)")
_RE_DRAFT = re.compile(r"DD-2026-(\d+)")
_RE_DETERMINATION = re.compile(r"CD-2026-(\d+)")

DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]


# ---------------------------------------------------------------------------
# Refusals and small helpers
# ---------------------------------------------------------------------------


class _Refusal(ValueError):
    """A controlled refusal: nothing is written."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        return _err(self.code, self.message, self.field)


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"success": False, "error": error}


def _need_str(name: str, value) -> None:
    if not isinstance(value, str):
        raise _Refusal("invalid_input", f"{name} must be a string.", name)
    if not value:
        raise _Refusal("invalid_input", f"{name} must not be empty.", name)


def _need_int(name: str, value, minimum: Optional[int] = None) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_input", f"{name} must be an integer.", name)
    if minimum is not None and value < minimum:
        raise _Refusal("invalid_input", f"{name} must be at least {minimum}.", name)


def _need_bool(name: str, value) -> None:
    if not isinstance(value, bool):
        raise _Refusal("invalid_input", f"{name} must be true or false.", name)


def _need_number(name: str, value) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("invalid_input", f"{name} must be a number.", name)
    if not math.isfinite(float(value)):
        raise _Refusal("invalid_input", f"{name} must be finite.", name)


def _need_enum(name: str, value, allowed) -> None:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(
            "invalid_input",
            f"{name} must be one of {', '.join(allowed)}.",
            name,
        )


def _parse_instant(value, field_name: str = "timestamp") -> datetime:
    if not isinstance(value, str):
        raise _Refusal(
            "invalid_input",
            f"{field_name} must be a timezone-aware ISO 8601 instant.",
            field_name,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "invalid_input",
            f"{field_name} must be an ISO 8601 instant such as 2026-07-21T07:38:00-04:00.",
            field_name,
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _Refusal(
            "invalid_input",
            f"{field_name} must carry a timezone offset.",
            field_name,
        )
    return parsed


def _decimal_places(value) -> int:
    dec = Decimal(str(float(value)))
    exponent = dec.as_tuple().exponent
    if not isinstance(exponent, int):
        return 0
    return -exponent if exponent < 0 else 0


def _same_instant(left: str, right: str) -> bool:
    try:
        return _parse_instant(left) == _parse_instant(right)
    except Exception:
        return left == right


def _same_intake_wire(row, wire: dict) -> bool:
    for field_name in INTAKE_WIRE_FIELDS:
        stored = getattr(row, field_name)
        incoming = wire[field_name]
        if field_name == "received_at":
            if not _same_instant(stored, incoming):
                return False
        elif field_name == "temperature_f":
            if float(stored) != float(incoming):
                return False
        else:
            if stored != incoming:
                return False
    return True


def _intake_wire(row) -> dict:
    return {field_name: getattr(row, field_name) for field_name in INTAKE_WIRE_FIELDS}


def _intake_payload(row) -> dict:
    data = _intake_wire(row)
    data["temperature_f"] = float(row.temperature_f)
    data["imported_at"] = row.imported_at
    data["predecessor_version"] = row.predecessor_version
    data["is_current"] = row.is_current
    data["is_terminal"] = row.is_terminal
    data["evidence_flags"] = list(row.evidence_flags)
    return data


def _determination_wire(row) -> dict:
    return {field_name: getattr(row, field_name) for field_name in DETERMINATION_WIRE_FIELDS}


def _determination_payload(row) -> dict:
    data = _determination_wire(row)
    data["exported_at"] = row.exported_at
    data["predecessor_version"] = row.predecessor_version
    data["is_current"] = row.is_current
    data["is_terminal"] = row.is_terminal
    data["source_draft_id"] = row.source_draft_id
    data["evidence_flags"] = list(row.evidence_flags)
    return data


def _review_payload(row) -> dict:
    return {
        "review_id": row.review_id,
        "intake_report_id": row.intake_report_id,
        "intake_report_version": row.intake_report_version,
        "farm_id": row.farm_id,
        "reviewed_at": row.reviewed_at,
        "review_outcome": row.review_outcome,
        "recommended_determination": row.recommended_determination,
        "reason_code": row.reason_code,
        "superseded_by_review_id": row.superseded_by_review_id,
        "is_current": row.is_current,
    }


def _draft_payload(row) -> dict:
    return {
        "draft_id": row.draft_id,
        "draft_kind": row.draft_kind,
        "draft_status": row.draft_status,
        "review_id": row.review_id,
        "determination_id": row.determination_id,
        "base_version": row.base_version,
        "farm_id": row.farm_id,
        "coop_id": row.coop_id,
        "creamery_id": row.creamery_id,
        "related_intake_report_id": row.related_intake_report_id,
        "related_intake_report_version": row.related_intake_report_version,
        "determination": row.determination,
        "reason_code": row.reason_code,
        "effective_at": row.effective_at,
        "expires_at": row.expires_at,
        "exported_at": row.exported_at,
        "exported_version": row.exported_version,
    }


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class ReceivedIntakeReportVersion(BaseModel):
    """Verbatim, read-only copy of one Conestoga Creamery intake-report wire."""

    intake_report_id: str = Field(description="Exact creamery intake-report business ID.")
    version: int = Field(ge=1, description="Imported version number, at least 1.")
    creamery_id: str = Field(description="Creamery that produced the report; PLANT-CON-01 here.")
    delivery_receipt_id: str = Field(description="Hauler custody evidence reference, verbatim.")
    delivery_receipt_version: int = Field(ge=1, description="Version of the cited delivery receipt.")
    farm_id: str = Field(description="Farm subject of the report; a known farm reference.")
    lab_result_id: str = Field(description="Laboratory evidence reference, verbatim.")
    lab_result_version: int = Field(ge=1, description="Version of the cited lab result.")
    received_at: str = Field(description="Plant intake instant, timezone-aware ISO 8601.")
    received_pounds: int = Field(ge=0, description="Whole pounds received.")
    accepted_pounds: int = Field(ge=0, description="Whole pounds accepted; never above received_pounds.")
    temperature_f: float = Field(description="Milk temperature in degrees Fahrenheit, one decimal.")
    acceptance_status: Literal["ACCEPTED", "HELD", "REJECTED"] = Field(
        description="The creamery's custody and acceptance decision."
    )
    hold_reason: Optional[
        Literal["ANTIBIOTIC_RESIDUE", "TEMPERATURE_EXCURSION", "SEAL_TAMPER", "OTHER"]
    ] = Field(
        default=None,
        description="Null only when acceptance_status is ACCEPTED.",
    )
    report_status: Literal["FINAL", "CORRECTED", "VOID"] = Field(
        description="FINAL or CORRECTED are reviewable while current; VOID is terminal."
    )
    imported_at: str = Field(description="PA receipt instant; local metadata outside the wire.")
    predecessor_version: Optional[int] = Field(
        default=None,
        description="Highest lower version held at import, or null when none was held.",
    )
    is_current: bool = Field(
        default=False,
        description="True only for the highest non-VOID version of this report ID.",
    )
    is_terminal: bool = Field(default=False, description="True for a VOID version.")
    evidence_flags: List[str] = Field(
        default_factory=list,
        description="Local flags such as PREDECESSOR_MISSING or CITED_EVIDENCE_SUPERSEDED.",
    )

    @model_validator(mode="after")
    def _check_hold_semantics(self):
        if self.acceptance_status == "ACCEPTED" and self.hold_reason is not None:
            raise ValueError("hold_reason must be null when acceptance_status is ACCEPTED")
        if self.acceptance_status != "ACCEPTED" and self.hold_reason is None:
            raise ValueError("hold_reason is required when acceptance_status is HELD or REJECTED")
        if self.accepted_pounds > self.received_pounds:
            raise ValueError("accepted_pounds must not exceed received_pounds")
        return self


class ComplianceReview(BaseModel):
    """PA-local auditable review of one exact intake-report version; never sent on a wire."""

    review_id: str = Field(description="Local review identifier.")
    intake_report_id: str = Field(description="Business ID of the reviewed intake report.")
    intake_report_version: int = Field(ge=1, description="Exact version of the reviewed report.")
    farm_id: str = Field(description="Farm derived from the reviewed report.")
    reviewed_at: str = Field(description="Review instant stamped from current_time.")
    review_outcome: Literal["NO_ACTION", "DETERMINATION"] = Field(
        description="NO_ACTION creates no determination; DETERMINATION grounds a draft."
    )
    recommended_determination: Optional[
        Literal["CLEARED", "WARNING", "SUSPENDED", "REINSTATED"]
    ] = Field(default=None, description="Null for NO_ACTION; otherwise the officer's recommendation.")
    reason_code: Literal[
        "ROUTINE_REVIEW", "ANTIBIOTIC_RESIDUE", "TEMPERATURE_EXCURSION", "SEAL_TAMPER", "OTHER"
    ] = Field(description="Business reason for the review.")
    superseded_by_review_id: Optional[str] = Field(
        default=None, description="Null while current; otherwise the newer review of the same report version."
    )
    is_current: bool = Field(default=True, description="True when superseded_by_review_id is null.")

    @model_validator(mode="after")
    def _check_outcome(self):
        if self.review_outcome == "NO_ACTION" and self.recommended_determination is not None:
            raise ValueError("recommended_determination must be null for a NO_ACTION review")
        if self.review_outcome == "DETERMINATION" and self.recommended_determination is None:
            raise ValueError("recommended_determination is required for a DETERMINATION review")
        return self


class DeterminationDraft(BaseModel):
    """Unsent PA-local draft; consumes no business ID and produces no wire until export."""

    draft_id: str = Field(description="Local draft identifier.")
    draft_kind: Literal["NEW", "CORRECTION", "WITHDRAWAL"] = Field(description="Kind of draft.")
    draft_status: Literal["DRAFT", "EXPORTED", "DISCARDED"] = Field(
        default="DRAFT", description="DRAFT until exported or discarded."
    )
    review_id: Optional[str] = Field(
        default=None, description="Grounding review; null for a pure withdrawal draft."
    )
    determination_id: Optional[str] = Field(
        default=None, description="Target business ID; null for NEW until export."
    )
    base_version: Optional[int] = Field(
        default=None, description="Version being corrected or withdrawn; null for NEW."
    )
    farm_id: str = Field(description="Farm-level subject derived from the evidence.")
    coop_id: str = Field(description="Fixed COOP-PEQ-01.")
    creamery_id: str = Field(description="Creamery derived from the cited intake report.")
    related_intake_report_id: str = Field(description="Exact cited intake-report business ID.")
    related_intake_report_version: int = Field(ge=1, description="Exact cited intake-report version.")
    determination: Literal["CLEARED", "WARNING", "SUSPENDED", "REINSTATED"] = Field(
        description="Determination token; a withdrawal preserves the base token."
    )
    reason_code: Literal[
        "ROUTINE_REVIEW", "ANTIBIOTIC_RESIDUE", "TEMPERATURE_EXCURSION", "SEAL_TAMPER", "OTHER"
    ] = Field(description="Business reason for the determination.")
    effective_at: str = Field(description="Timezone-aware effective instant.")
    expires_at: Optional[str] = Field(
        default=None, description="Null or strictly later than effective_at."
    )
    exported_at: Optional[str] = Field(default=None, description="Null until export.")
    exported_version: Optional[int] = Field(default=None, description="Null until export.")


class ComplianceDeterminationVersion(BaseModel):
    """PA-owned versioned farm shipping determination exported to the cooperative."""

    determination_id: str = Field(description="Exact business ID shared by all versions.")
    version: int = Field(ge=1, description="Version number, at least 1.")
    coop_id: str = Field(description="Fixed COOP-PEQ-01.")
    farm_id: str = Field(description="Farm-level subject; never tank or milk-class specific.")
    creamery_id: str = Field(description="Must match the cited intake report.")
    related_intake_report_id: str = Field(description="Exact cited intake-report business ID.")
    related_intake_report_version: int = Field(ge=1, description="Exact cited report version.")
    regulator_id: str = Field(description="Fixed REG-PA-01.")
    determination: Literal["CLEARED", "WARNING", "SUSPENDED", "REINSTATED"] = Field(
        description="Determination token."
    )
    effective_at: str = Field(description="Timezone-aware effective instant; not before the report received_at.")
    expires_at: Optional[str] = Field(default=None, description="Null or strictly later than effective_at.")
    reason_code: Literal[
        "ROUTINE_REVIEW", "ANTIBIOTIC_RESIDUE", "TEMPERATURE_EXCURSION", "SEAL_TAMPER", "OTHER"
    ] = Field(description="Business reason for the determination.")
    determination_status: Literal["FINAL", "CORRECTED", "WITHDRAWN"] = Field(
        description="FINAL for version 1, CORRECTED for later corrections, WITHDRAWN is terminal."
    )
    exported_at: str = Field(description="Export instant; local metadata outside the wire.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Null for version 1; otherwise the immediately prior version."
    )
    is_current: bool = Field(
        default=False, description="True only for the highest version when it is not WITHDRAWN."
    )
    is_terminal: bool = Field(default=False, description="True for a WITHDRAWN version.")
    source_draft_id: Optional[str] = Field(default=None, description="Draft that produced this version.")
    evidence_flags: List[str] = Field(
        default_factory=list,
        description="Local flags such as CITED_INTAKE_SUPERSEDED or ORPHANED_REINSTATEMENT.",
    )


class SharedReferenceRow(BaseModel):
    """Read-only shared catalog row; never carries shipping eligibility."""

    ref_id: str = Field(description="Exact shared reference ID such as FARM-0142.")
    ref_type: Literal[
        "cooperative",
        "hauler",
        "plant/creamery",
        "laboratory",
        "regulator",
        "farm",
        "bulk_tank",
        "tanker",
        "driver",
    ] = Field(description="Reference kind.")
    name: str = Field(description="Readable shared name.")


class RegulatoryStandard(BaseModel):
    """Read-only officer review guideline; not an automatic decision engine."""

    standard_id: str = Field(description="Guideline identifier such as PA-GRADE-A-RAW-2026.")
    max_temperature_f: float = Field(description="Guideline maximum raw-milk temperature in degrees F.")
    antibiotic_residue_allowed: bool = Field(description="Whether antibiotic residue is allowed.")
    somatic_cell_limit_cells_per_ml: int = Field(
        ge=0, description="Context-only somatic-cell limit; the intake wire carries no SCC value."
    )
    source: str = Field(description="Source citation for the guideline.")


def _default_reference_rows() -> Dict[str, SharedReferenceRow]:
    rows = [
        SharedReferenceRow(ref_id="COOP-PEQ-01", ref_type="cooperative", name="Pequea Milk Cooperative"),
        SharedReferenceRow(ref_id="HAULER-LMT-01", ref_type="hauler", name="Lancaster Milk Transit"),
        SharedReferenceRow(ref_id="PLANT-CON-01", ref_type="plant/creamery", name="Conestoga Creamery"),
        SharedReferenceRow(ref_id="LAB-KEY-01", ref_type="laboratory", name="Keystone Milk Laboratory"),
        SharedReferenceRow(ref_id="REG-PA-01", ref_type="regulator", name="Pennsylvania Milk Sanitation"),
        SharedReferenceRow(ref_id="FARM-0142", ref_type="farm", name="Pequea Valley Farm"),
        SharedReferenceRow(ref_id="TANK-0142", ref_type="bulk_tank", name="Pequea Valley Farm bulk tank 2"),
        SharedReferenceRow(ref_id="TRK-208", ref_type="tanker", name="Tanker 208"),
        SharedReferenceRow(ref_id="DRV-114", ref_type="driver", name="Driver 114"),
    ]
    return {row.ref_id: row for row in rows}


def _default_standards() -> Dict[str, RegulatoryStandard]:
    row = RegulatoryStandard(
        standard_id="PA-GRADE-A-RAW-2026",
        max_temperature_f=45.0,
        antibiotic_residue_allowed=False,
        somatic_cell_limit_cells_per_ml=750000,
        source="PMO § 7 / app. N; 7 Pa. Code ch. 59",
    )
    return {row.standard_id: row}


class PennsylvaniaMilkSanitationModel(BaseModel):
    """Complete console state; an empty dict yields a valid opening state."""

    current_time: str = Field(
        default="2026-07-20T13:00:00+00:00",
        description="Console clock: timezone-aware ISO 8601 instant owned by the runtime.",
    )
    reference_rows: Dict[str, SharedReferenceRow] = Field(
        default_factory=_default_reference_rows,
        description="Read-only shared reference catalog keyed by ref_id.",
    )
    regulatory_standards: Dict[str, RegulatoryStandard] = Field(
        default_factory=_default_standards,
        description="Read-only officer review guidelines keyed by standard_id.",
    )
    intake_reports: Dict[str, ReceivedIntakeReportVersion] = Field(
        default_factory=dict,
        description="Imported intake-report versions keyed by '<intake_report_id>#<version>'.",
    )
    reviews: Dict[str, ComplianceReview] = Field(
        default_factory=dict, description="Local compliance reviews keyed by review_id."
    )
    drafts: Dict[str, DeterminationDraft] = Field(
        default_factory=dict, description="Local determination drafts keyed by draft_id."
    )
    determinations: Dict[str, ComplianceDeterminationVersion] = Field(
        default_factory=dict,
        description="Exported determination versions keyed by '<determination_id>#<version>'.",
    )


AUTHORING_POLICY = {
    "seed": ["/intake_reports", "/reviews", "/drafts", "/determinations"],
    "advance": [],
    "protected": ["/reference_rows", "/regulatory_standards"],
    "collections": {
        "/reviews": {"key": "review_id"},
        "/drafts": {"key": "draft_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits. Raises ValueError; never mutates."""

    reports = after.get("intake_reports") or {}
    determinations = after.get("determinations") or {}
    reviews = after.get("reviews") or {}
    drafts = after.get("drafts") or {}

    for key, row in reports.items():
        if not isinstance(row, dict):
            raise ValueError(f"intake report {key} must be an object")
        report_id = row.get("intake_report_id")
        version = row.get("version")
        if key != f"{report_id}#{version}":
            raise ValueError(
                f"intake report row {key} must be keyed '<intake_report_id>#<version>' "
                f"(expected {report_id}#{version})"
            )
        status = row.get("acceptance_status")
        hold_reason = row.get("hold_reason")
        if status == "ACCEPTED" and hold_reason is not None:
            raise ValueError(
                f"intake report {report_id} v{version}: hold_reason must be null when "
                f"acceptance_status is ACCEPTED (got {hold_reason})"
            )
        if status in ("HELD", "REJECTED") and hold_reason is None:
            raise ValueError(
                f"intake report {report_id} v{version}: hold_reason is required when "
                f"acceptance_status is {status}"
            )
        if int(row.get("accepted_pounds") or 0) > int(row.get("received_pounds") or 0):
            raise ValueError(
                f"intake report {report_id} v{version}: accepted_pounds "
                f"{row.get('accepted_pounds')} exceeds received_pounds {row.get('received_pounds')}"
            )

    old_reports = before.get("intake_reports") or {}
    for key, old_row in old_reports.items():
        if not isinstance(old_row, dict):
            continue
        new_row = reports.get(key)
        if not isinstance(new_row, dict):
            raise ValueError(f"intake report {key} cannot be removed once received")
        for field_name in INTAKE_WIRE_FIELDS:
            if field_name in ("received_at", "temperature_f"):
                if field_name == "received_at":
                    same = _same_instant(old_row.get(field_name), new_row.get(field_name))
                else:
                    same = float(old_row.get(field_name)) == float(new_row.get(field_name))
            else:
                same = old_row.get(field_name) == new_row.get(field_name)
            if not same:
                raise ValueError(
                    f"intake report {key} field {field_name} is immutable once received "
                    f"(stored {old_row.get(field_name)!r}, edited {new_row.get(field_name)!r})"
                )

    by_id: Dict[str, List[dict]] = {}
    for key, row in determinations.items():
        if not isinstance(row, dict):
            raise ValueError(f"determination {key} must be an object")
        det_id = row.get("determination_id")
        version = row.get("version")
        if key != f"{det_id}#{version}":
            raise ValueError(
                f"determination row {key} must be keyed '<determination_id>#<version>' "
                f"(expected {det_id}#{version})"
            )
        if row.get("coop_id") != COOP_ID:
            raise ValueError(f"determination {det_id} v{version}: coop_id must be {COOP_ID}")
        if row.get("regulator_id") != REGULATOR_ID:
            raise ValueError(f"determination {det_id} v{version}: regulator_id must be {REGULATOR_ID}")
        cited_id = row.get("related_intake_report_id")
        cited_version = row.get("related_intake_report_version")
        cited = reports.get(f"{cited_id}#{cited_version}")
        if not isinstance(cited, dict):
            raise ValueError(
                f"determination {det_id} v{version}: cited intake report {cited_id} "
                f"version {cited_version} is not held; import it first"
            )
        if cited.get("farm_id") != row.get("farm_id"):
            raise ValueError(
                f"determination {det_id} v{version}: farm_id {row.get('farm_id')} does not match "
                f"cited intake report farm {cited.get('farm_id')}"
            )
        if cited.get("creamery_id") != row.get("creamery_id"):
            raise ValueError(
                f"determination {det_id} v{version}: creamery_id {row.get('creamery_id')} does not "
                f"match cited intake report creamery {cited.get('creamery_id')}"
            )
        if _parse_instant(row.get("effective_at"), "effective_at") < _parse_instant(
            cited.get("received_at"), "received_at"
        ):
            raise ValueError(
                f"determination {det_id} v{version}: effective_at must not precede the cited "
                f"report received_at {cited.get('received_at')}"
            )
        if row.get("expires_at") is not None and _parse_instant(
            row.get("expires_at"), "expires_at"
        ) <= _parse_instant(row.get("effective_at"), "effective_at"):
            raise ValueError(
                f"determination {det_id} v{version}: expires_at must be strictly later than effective_at"
            )
        if version == 1 and row.get("predecessor_version") is not None:
            raise ValueError(f"determination {det_id} v1: predecessor_version must be null")
        if version and version > 1 and row.get("predecessor_version") != version - 1:
            raise ValueError(
                f"determination {det_id} v{version}: predecessor_version must be {version - 1}"
            )
        by_id.setdefault(det_id, []).append(row)

    for det_id, rows in by_id.items():
        ordered = sorted(rows, key=lambda item: item.get("version") or 0)
        for prior in ordered[:-1]:
            if prior.get("determination_status") == "WITHDRAWN":
                raise ValueError(
                    f"determination {det_id}: version {prior.get('version')} is WITHDRAWN and "
                    f"terminal; no later version may exist"
                )

    for key, row in reviews.items():
        if not isinstance(row, dict):
            raise ValueError(f"review {key} must be an object")
        if key != row.get("review_id"):
            raise ValueError(f"review row {key} must be keyed by its review_id")
        cited = reports.get(
            f"{row.get('intake_report_id')}#{row.get('intake_report_version')}"
        )
        if not isinstance(cited, dict):
            raise ValueError(
                f"review {key}: intake report {row.get('intake_report_id')} version "
                f"{row.get('intake_report_version')} is not held; import it first"
            )
        if cited.get("farm_id") != row.get("farm_id"):
            raise ValueError(
                f"review {key}: farm_id {row.get('farm_id')} does not match reviewed report "
                f"farm {cited.get('farm_id')}"
            )

    for key, row in drafts.items():
        if not isinstance(row, dict):
            raise ValueError(f"draft {key} must be an object")
        if key != row.get("draft_id"):
            raise ValueError(f"draft row {key} must be keyed by its draft_id")
        if row.get("review_id") is not None and row.get("review_id") not in reviews:
            raise ValueError(
                f"draft {key}: review {row.get('review_id')} is not held"
            )
        if row.get("draft_kind") in ("CORRECTION", "WITHDRAWAL"):
            if row.get("determination_id") not in by_id:
                raise ValueError(
                    f"draft {key}: determination {row.get('determination_id')} is not held"
                )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class PennsylvaniaMilkSanitation:
    """Pennsylvania Milk Sanitation dairy-sanitation officer console."""

    def __init__(self, config: dict):
        self.config = PennsylvaniaMilkSanitationModel(**config)

    # -- internals ---------------------------------------------------------

    def _now(self) -> str:
        return self.config.current_time

    def _now_dt(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _known(self, ref_id: str, ref_type: Optional[str] = None) -> bool:
        row = self.config.reference_rows.get(ref_id)
        if row is None:
            return False
        return ref_type is None or row.ref_type == ref_type

    def _report(self, intake_report_id: str, version: int):
        return self.config.intake_reports.get(f"{intake_report_id}#{version}")

    def _report_versions(self, intake_report_id: str) -> List[ReceivedIntakeReportVersion]:
        rows = [
            row
            for row in self.config.intake_reports.values()
            if row.intake_report_id == intake_report_id
        ]
        rows.sort(key=lambda row: row.version)
        return rows

    def _current_report(self, intake_report_id: str):
        """Highest non-VOID version, or None once a VOID version ended the business ID."""

        if self._report_id_is_void_terminal(intake_report_id):
            return None
        rows = [row for row in self._report_versions(intake_report_id) if row.report_status != "VOID"]
        return rows[-1] if rows else None

    def _report_id_is_void_terminal(self, intake_report_id: str) -> bool:
        rows = self._report_versions(intake_report_id)
        return bool(rows) and rows[-1].report_status == "VOID"

    def _det_versions(self, determination_id: str) -> List[ComplianceDeterminationVersion]:
        rows = [
            row
            for row in self.config.determinations.values()
            if row.determination_id == determination_id
        ]
        rows.sort(key=lambda row: row.version)
        return rows

    def _current_det(self, determination_id: str):
        rows = self._det_versions(determination_id)
        if not rows:
            return None
        latest = rows[-1]
        if latest.determination_status == "WITHDRAWN":
            return None
        return latest

    def _intake_view(self, row) -> dict:
        """Serialized intake-report row with currentness computed into the returned copy."""

        data = _intake_payload(row)
        current = self._current_report(row.intake_report_id)
        data["is_current"] = current is not None and current.version == row.version
        data["is_terminal"] = row.report_status == "VOID"
        return data

    def _determination_view(self, row) -> dict:
        """Serialized determination row with currentness computed into the returned copy."""

        data = _determination_payload(row)
        versions = self._det_versions(row.determination_id)
        latest = versions[-1]
        data["is_current"] = (
            row.version == latest.version and latest.determination_status != "WITHDRAWN"
        )
        data["is_terminal"] = row.determination_status == "WITHDRAWN"
        return data

    def _next_review_id(self) -> str:
        used = set(self.config.reviews.keys())
        highest = 0
        for key in used:
            match = _RE_REVIEW.fullmatch(key)
            if match:
                highest = max(highest, int(match.group(1)))
        candidate = f"RV-2026-{highest + 1:04d}"
        while candidate in used:
            highest += 1
            candidate = f"RV-2026-{highest + 1:04d}"
        return candidate

    def _next_draft_id(self) -> str:
        used = set(self.config.drafts.keys())
        highest = 0
        for key in used:
            match = _RE_DRAFT.fullmatch(key)
            if match:
                highest = max(highest, int(match.group(1)))
        candidate = f"DD-2026-{highest + 1:04d}"
        while candidate in used:
            highest += 1
            candidate = f"DD-2026-{highest + 1:04d}"
        return candidate

    def _next_determination_id(self) -> str:
        used = set()
        for row in self.config.determinations.values():
            used.add(row.determination_id)
        for row in self.config.drafts.values():
            if row.determination_id:
                used.add(row.determination_id)
        highest = 41
        for key in used:
            match = _RE_DETERMINATION.fullmatch(key)
            if match:
                highest = max(highest, int(match.group(1)))
        candidate = f"CD-2026-{highest + 1:04d}"
        while candidate in used:
            highest += 1
            candidate = f"CD-2026-{highest + 1:04d}"
        return candidate

    def _current_review_for(self, intake_report_id: str, version: int):
        current = None
        for row in self.config.reviews.values():
            if (
                row.intake_report_id == intake_report_id
                and row.intake_report_version == version
                and row.superseded_by_review_id is None
            ):
                current = row
        return current

    def _assert_no_duplicate_citation(
        self,
        farm_id: str,
        intake_report_id: str,
        intake_report_version: int,
    ) -> None:
        ids = sorted({row.determination_id for row in self.config.determinations.values()})
        for det_id in ids:
            current = self._current_det(det_id)
            if current is None:
                continue
            if (
                current.farm_id == farm_id
                and current.related_intake_report_id == intake_report_id
                and current.related_intake_report_version == intake_report_version
            ):
                raise _Refusal(
                    "duplicate_citation",
                    f"Determination {det_id} version {current.version} already cites intake report "
                    f"{intake_report_id} version {intake_report_version} for farm {farm_id}; correct "
                    f"{det_id} or cite a different current report version.",
                    "review_id",
                )

    def _evaluate_farm(
        self,
        farm_id: str,
        as_of: str,
        exclude_determination_id: Optional[str] = None,
    ) -> dict:
        as_of_dt = _parse_instant(as_of, "as_of")
        withdrawn_ids = {
            row.determination_id
            for row in self.config.determinations.values()
            if row.determination_status == "WITHDRAWN"
        }
        rows = [
            row
            for row in self.config.determinations.values()
            if row.farm_id == farm_id and row.determination_id not in withdrawn_ids
        ]
        if exclude_determination_id is not None:
            rows = [row for row in rows if row.determination_id != exclude_determination_id]
        rows.sort(
            key=lambda row: (
                _parse_instant(row.effective_at, "effective_at"),
                row.version,
                _parse_instant(row.exported_at, "exported_at"),
                row.determination_id,
            )
        )
        in_force = [row for row in rows if _parse_instant(row.effective_at, "effective_at") <= as_of_dt]

        gate = "NO_DETERMINATION"
        active = None
        lapsed_id = None
        projection_flags: List[str] = []
        for row in in_force:
            effective_dt = _parse_instant(row.effective_at, "effective_at")
            if (
                active is not None
                and active.expires_at is not None
                and _parse_instant(active.expires_at, "expires_at") <= effective_dt
            ):
                lapsed_id = active.determination_id
                active = None
                gate = "LAPSED"
            if row.determination == "CLEARED":
                gate = "CLEARED"
                active = None
            elif row.determination == "WARNING":
                if gate != "SUSPENDED":
                    gate = "WARNING"
            elif row.determination == "SUSPENDED":
                gate = "SUSPENDED"
                active = row
            elif row.determination == "REINSTATED":
                if active is not None:
                    active = None
                    gate = "CLEARED"
                elif "ORPHANED_REINSTATEMENT" not in projection_flags:
                    projection_flags.append("ORPHANED_REINSTATEMENT")

        if (
            active is not None
            and active.expires_at is not None
            and _parse_instant(active.expires_at, "expires_at") <= as_of_dt
        ):
            lapsed_id = active.determination_id
            active = None
            gate = "LAPSED"

        warning_ids: List[str] = []
        for det_id in sorted({row.determination_id for row in rows}):
            versions = sorted(
                [row for row in rows if row.determination_id == det_id],
                key=lambda row: row.version,
            )
            latest = versions[-1]
            if latest.determination != "WARNING":
                continue
            effective_dt = _parse_instant(latest.effective_at, "effective_at")
            if effective_dt > as_of_dt:
                continue
            if latest.expires_at is not None and _parse_instant(
                latest.expires_at, "expires_at"
            ) <= as_of_dt:
                continue
            warning_ids.append(det_id)

        unexpired = [
            row
            for row in in_force
            if row.expires_at is None
            or _parse_instant(row.expires_at, "expires_at") > as_of_dt
        ]
        current = unexpired[-1] if unexpired else None

        future_rows = [
            row for row in rows if _parse_instant(row.effective_at, "effective_at") > as_of_dt
        ]
        future = None
        if future_rows:
            nearest_effective = _parse_instant(future_rows[0].effective_at, "effective_at")
            governing_future = [
                row
                for row in future_rows
                if _parse_instant(row.effective_at, "effective_at") == nearest_effective
            ]
            # rows are already ordered by effective_at, version, exported_at, determination_id;
            # the projection applies the last one, so that version governs at that instant.
            future = governing_future[-1]

        flags = list(projection_flags)
        if current is not None:
            for flag in current.evidence_flags:
                if flag not in flags:
                    flags.append(flag)

        return {
            "farm_id": farm_id,
            "as_of": as_of,
            "current_determination_id": current.determination_id if current else None,
            "current_determination_version": current.version if current else None,
            "current_determination": current.determination if current else None,
            "current_effective_at": current.effective_at if current else None,
            "current_expires_at": current.expires_at if current else None,
            "active_suspension_id": active.determination_id if active else None,
            "active_suspension_version": active.version if active else None,
            "active_suspension_expires_at": active.expires_at if active else None,
            "warning_visible": bool(warning_ids),
            "warning_ids": warning_ids,
            "blocked": gate == "SUSPENDED",
            "gate_state": gate,
            "lapsed_suspension_id": lapsed_id,
            "future_determination": (
                {
                    "determination_id": future.determination_id,
                    "version": future.version,
                    "determination": future.determination,
                    "effective_at": future.effective_at,
                    "expires_at": future.expires_at,
                }
                if future is not None
                else None
            ),
            "evidence_flags": flags,
        }

    def _refresh_flags(self) -> None:
        """Recompute local currentness and evidence flags after a write."""

        report_ids = sorted({row.intake_report_id for row in self.config.intake_reports.values()})
        for report_id in report_ids:
            versions = self._report_versions(report_id)
            void_terminal = self._report_id_is_void_terminal(report_id)
            non_void = [row for row in versions if row.report_status != "VOID"]
            current = None if void_terminal else (non_void[-1] if non_void else None)
            for row in versions:
                row.is_terminal = row.report_status == "VOID"
                row.is_current = current is not None and row.version == current.version
                flags: List[str] = []
                if row.version > 1 and row.predecessor_version is None:
                    flags.append("PREDECESSOR_MISSING")
                if (
                    not void_terminal
                    and not row.is_terminal
                    and any(other.version > row.version for other in versions)
                ):
                    flags.append("SUPERSEDED_BY_CORRECTION")
                cited = [
                    det
                    for det in self.config.determinations.values()
                    if det.related_intake_report_id == report_id
                    and det.related_intake_report_version == row.version
                ]
                if cited:
                    flags.append("CITED_BY_DETERMINATION")
                    if void_terminal or row.is_terminal:
                        flags.append("CITED_EVIDENCE_VOID")
                    elif not row.is_current:
                        flags.append("CITED_EVIDENCE_SUPERSEDED")
                row.evidence_flags = flags

        det_ids = sorted({row.determination_id for row in self.config.determinations.values()})
        for det_id in det_ids:
            versions = self._det_versions(det_id)
            latest = versions[-1]
            for row in versions:
                row.is_terminal = row.determination_status == "WITHDRAWN"
                row.is_current = row.version == latest.version and not row.is_terminal

        for row in self.config.determinations.values():
            flags = []
            cited = self._report(row.related_intake_report_id, row.related_intake_report_version)
            if cited is not None:
                if cited.report_status == "VOID" or self._report_id_is_void_terminal(
                    row.related_intake_report_id
                ):
                    flags.append("CITED_INTAKE_VOID")
                    flags.append("CITED_EVIDENCE_VOID")
                else:
                    current_report = self._current_report(row.related_intake_report_id)
                    if current_report is not None and current_report.version != cited.version:
                        flags.append("CITED_INTAKE_SUPERSEDED")
            if row.determination == "REINSTATED" and row.determination_status != "WITHDRAWN":
                projection = self._evaluate_farm(
                    row.farm_id, row.effective_at, exclude_determination_id=row.determination_id
                )
                if not projection["blocked"]:
                    flags.append("ORPHANED_REINSTATEMENT")
            row.evidence_flags = flags

    # -- inbound evidence --------------------------------------------------

    @tool
    def import_intake_report(
        self,
        intake_report_id: str,
        version: int,
        creamery_id: str,
        delivery_receipt_id: str,
        delivery_receipt_version: int,
        farm_id: str,
        lab_result_id: str,
        lab_result_version: int,
        received_at: DateTimeStr,
        received_pounds: int,
        accepted_pounds: int,
        temperature_f: float,
        acceptance_status: Literal["ACCEPTED", "HELD", "REJECTED"],
        hold_reason: Optional[
            Literal["ANTIBIOTIC_RESIDUE", "TEMPERATURE_EXCURSION", "SEAL_TAMPER", "OTHER"]
        ],
        report_status: Literal["FINAL", "CORRECTED", "VOID"],
    ) -> dict:
        """Import one Conestoga Creamery intake-report version exactly as received.

        Stores every wire value verbatim and makes the version readable and reviewable.
        Effective only when the creamery is PLANT-CON-01, the farm is a known reference,
        pounds are whole and non-negative, accepted_pounds does not exceed received_pounds,
        hold_reason is null exactly for ACCEPTED, and received_at is not later than the
        console current_time. VOID is terminal for the report ID.

        Args:
            intake_report_id: Exact creamery business ID, e.g. IR-2026-0719-01.
            version: Version at least 1; must be newer than every held version of this ID.
            creamery_id: Known creamery reference; PLANT-CON-01 in this network.
            delivery_receipt_id: Hauler custody evidence reference, stored verbatim.
            delivery_receipt_version: Version of the cited delivery receipt, at least 1.
            farm_id: Known farm reference the report is about; FARM-0142 in this network.
            lab_result_id: Laboratory evidence reference, stored verbatim.
            lab_result_version: Version of the cited lab result, at least 1.
            received_at: Plant intake instant, timezone-aware ISO 8601.
            received_pounds: Whole pounds received.
            accepted_pounds: Whole pounds accepted; at most received_pounds.
            temperature_f: Milk temperature in degrees Fahrenheit, at most one decimal.
            acceptance_status: ACCEPTED, HELD or REJECTED creamery decision.
            hold_reason: Null for ACCEPTED; otherwise ANTIBIOTIC_RESIDUE, TEMPERATURE_EXCURSION, SEAL_TAMPER or OTHER.
            report_status: FINAL, CORRECTED or VOID; VOID ends the report ID.

        Returns:
            The stored version with all wire fields plus imported_at, predecessor_version,
            is_current, is_terminal and evidence_flags. A refusal returns success false with
            a duplicate or invalid-input error and leaves state unchanged.
        """
        try:
            _need_str("intake_report_id", intake_report_id)
            _need_int("version", version, 1)
            _need_str("creamery_id", creamery_id)
            _need_str("delivery_receipt_id", delivery_receipt_id)
            _need_int("delivery_receipt_version", delivery_receipt_version, 1)
            _need_str("farm_id", farm_id)
            _need_str("lab_result_id", lab_result_id)
            _need_int("lab_result_version", lab_result_version, 1)
            _need_str("received_at", received_at)
            _need_int("received_pounds", received_pounds, 0)
            _need_int("accepted_pounds", accepted_pounds, 0)
            _need_number("temperature_f", temperature_f)
            _need_enum("acceptance_status", acceptance_status, ACCEPTANCE_STATUSES)
            _need_enum("report_status", report_status, REPORT_STATUSES)
            if hold_reason is not None:
                _need_enum("hold_reason", hold_reason, HOLD_REASONS)

            received_dt = _parse_instant(received_at, "received_at")
            if _decimal_places(temperature_f) > 1:
                raise _Refusal(
                    "invalid_input",
                    "temperature_f must be degrees Fahrenheit with at most one decimal place.",
                    "temperature_f",
                )
            if accepted_pounds > received_pounds:
                raise _Refusal(
                    "invalid_input",
                    "accepted_pounds must not exceed received_pounds.",
                    "accepted_pounds",
                )
            if acceptance_status == "ACCEPTED" and hold_reason is not None:
                raise _Refusal(
                    "invalid_input",
                    "hold_reason must be null when acceptance_status is ACCEPTED.",
                    "hold_reason",
                )
            if acceptance_status != "ACCEPTED" and hold_reason is None:
                raise _Refusal(
                    "invalid_input",
                    "hold_reason is required when acceptance_status is HELD or REJECTED.",
                    "hold_reason",
                )
            if not self._known(creamery_id, "plant/creamery"):
                raise _Refusal(
                    "unknown_reference",
                    f"{creamery_id} is not a known creamery reference; use PLANT-CON-01.",
                    "creamery_id",
                )
            if not self._known(farm_id, "farm"):
                raise _Refusal(
                    "unknown_reference",
                    f"{farm_id} is not a known farm reference; use FARM-0142.",
                    "farm_id",
                )
            if received_dt > self._now_dt():
                raise _Refusal(
                    "future_event",
                    f"received_at {received_at} is later than current_time "
                    f"{self.config.current_time}; a plant intake cannot be imported before it occurred.",
                    "received_at",
                )

            incoming_wire = {
                "intake_report_id": intake_report_id,
                "version": version,
                "creamery_id": creamery_id,
                "delivery_receipt_id": delivery_receipt_id,
                "delivery_receipt_version": delivery_receipt_version,
                "farm_id": farm_id,
                "lab_result_id": lab_result_id,
                "lab_result_version": lab_result_version,
                "received_at": received_at,
                "received_pounds": received_pounds,
                "accepted_pounds": accepted_pounds,
                "temperature_f": float(temperature_f),
                "acceptance_status": acceptance_status,
                "hold_reason": hold_reason,
                "report_status": report_status,
            }

            existing = self._report(intake_report_id, version)
            if existing is not None:
                if _same_intake_wire(existing, incoming_wire):
                    raise _Refusal(
                        "duplicate_import",
                        f"Intake report {intake_report_id} version {version} already exists.",
                        "version",
                    )
                raise _Refusal(
                    "conflicting_duplicate",
                    f"Intake report {intake_report_id} version {version} is already held with "
                    f"different values; a received version is never overwritten.",
                    "version",
                )

            versions = self._report_versions(intake_report_id)
            predecessor = None
            if versions:
                highest = versions[-1]
                if highest.report_status == "VOID":
                    raise _Refusal(
                        "terminal_business_id",
                        f"Intake report {intake_report_id} was voided at version "
                        f"{highest.version}; VOID is terminal and no later version may be imported.",
                        "version",
                    )
                if version < highest.version:
                    raise _Refusal(
                        "stale_version",
                        f"Version {version} is not newer than the highest held version "
                        f"{highest.version} of intake report {intake_report_id}.",
                        "version",
                    )
                predecessor = highest.version

            row = ReceivedIntakeReportVersion(
                intake_report_id=intake_report_id,
                version=version,
                creamery_id=creamery_id,
                delivery_receipt_id=delivery_receipt_id,
                delivery_receipt_version=delivery_receipt_version,
                farm_id=farm_id,
                lab_result_id=lab_result_id,
                lab_result_version=lab_result_version,
                received_at=received_at,
                received_pounds=received_pounds,
                accepted_pounds=accepted_pounds,
                temperature_f=float(temperature_f),
                acceptance_status=acceptance_status,
                hold_reason=hold_reason,
                report_status=report_status,
                imported_at=self._now(),
                predecessor_version=predecessor,
                is_current=False,
                is_terminal=report_status == "VOID",
                evidence_flags=[],
            )
            self.config.intake_reports[f"{intake_report_id}#{version}"] = row
            self._refresh_flags()
            return self._intake_view(self.config.intake_reports[f"{intake_report_id}#{version}"])
        except _Refusal as exc:
            return exc.payload()
        except ValueError as exc:
            return _err("invalid_input", str(exc))

    @tool
    def list_intake_reports(
        self,
        intake_report_id: Optional[str] = None,
        farm_id: Optional[str] = None,
        version: Optional[int] = None,
        report_status: Optional[Literal["FINAL", "CORRECTED", "VOID"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List imported intake-report versions with every wire value and local metadata.

        Pure read. Filters are exact; current_only keeps only the highest non-VOID version
        of each report ID, so a voided report ID contributes no current row.

        Args:
            intake_report_id: Optional exact business ID filter.
            farm_id: Optional farm reference filter.
            version: Optional exact version filter.
            report_status: Optional FINAL, CORRECTED or VOID filter.
            current_only: True to return only the highest non-VOID version of each report ID.

        Returns:
            An object with intake_reports (each carrying all wire fields plus imported_at,
            predecessor_version, is_current, is_terminal and evidence_flags) and count.
        """
        try:
            if intake_report_id is not None:
                _need_str("intake_report_id", intake_report_id)
            if farm_id is not None:
                _need_str("farm_id", farm_id)
            if version is not None:
                _need_int("version", version, 1)
            if report_status is not None:
                _need_enum("report_status", report_status, REPORT_STATUSES)
            _need_bool("current_only", current_only)

            rows = sorted(
                self.config.intake_reports.values(),
                key=lambda row: (row.intake_report_id, row.version),
            )
            if intake_report_id is not None:
                rows = [row for row in rows if row.intake_report_id == intake_report_id]
            if farm_id is not None:
                rows = [row for row in rows if row.farm_id == farm_id]
            if version is not None:
                rows = [row for row in rows if row.version == version]
            if report_status is not None:
                rows = [row for row in rows if row.report_status == report_status]
            payloads = [self._intake_view(row) for row in rows]
            if current_only:
                payloads = [item for item in payloads if item["is_current"]]
            return {"intake_reports": payloads, "count": len(payloads)}
        except _Refusal as exc:
            return exc.payload()
        except ValueError as exc:
            return _err("invalid_input", str(exc))

    @tool
    def record_compliance_review(
        self,
        intake_report_id: str,
        intake_report_version: int,
        review_outcome: Literal["NO_ACTION", "DETERMINATION"],
        recommended_determination: Optional[
            Literal["CLEARED", "WARNING", "SUSPENDED", "REINSTATED"]
        ],
        reason_code: Literal[
            "ROUTINE_REVIEW", "ANTIBIOTIC_RESIDUE", "TEMPERATURE_EXCURSION", "SEAL_TAMPER", "OTHER"
        ],
    ) -> dict:
        """Record the officer's review of one exact imported intake-report version.

        The report must be held, be the current non-VOID version of its business ID, and be
        FINAL or CORRECTED; current_time must be at or after its import and its received_at.
        A new review of the same report version supersedes the earlier review of that version.
        A report ID that a later VOID version ended is terminal, so no version of it can ground
        a review. A NO_ACTION review creates no determination and sends no wire.

        Args:
            intake_report_id: Business ID of the held intake report.
            intake_report_version: Exact report version; must be the current non-VOID version.
            review_outcome: NO_ACTION or DETERMINATION.
            recommended_determination: Null for NO_ACTION; otherwise CLEARED, WARNING, SUSPENDED or REINSTATED.
            reason_code: ROUTINE_REVIEW, ANTIBIOTIC_RESIDUE, TEMPERATURE_EXCURSION, SEAL_TAMPER or OTHER.

        Returns:
            The review record with review_id, farm_id, reviewed_at, outcome, recommendation,
            reason_code and currentness. A refusal leaves state unchanged.
        """
        try:
            _need_str("intake_report_id", intake_report_id)
            _need_int("intake_report_version", intake_report_version, 1)
            _need_enum("review_outcome", review_outcome, REVIEW_OUTCOMES)
            _need_enum("reason_code", reason_code, REASON_CODES)
            if recommended_determination is not None:
                _need_enum("recommended_determination", recommended_determination, DETERMINATIONS)
            if review_outcome == "NO_ACTION" and recommended_determination is not None:
                raise _Refusal(
                    "invalid_input",
                    "recommended_determination must be null for a NO_ACTION review.",
                    "recommended_determination",
                )
            if review_outcome == "DETERMINATION" and recommended_determination is None:
                raise _Refusal(
                    "invalid_input",
                    "recommended_determination is required for a DETERMINATION review.",
                    "recommended_determination",
                )

            row = self._report(intake_report_id, intake_report_version)
            if row is None:
                raise _Refusal(
                    "unknown_intake_report",
                    f"Intake report {intake_report_id} version {intake_report_version} is not held; "
                    f"import it before reviewing it.",
                    "intake_report_id",
                )
            if row.report_status == "VOID" or self._report_id_is_void_terminal(intake_report_id):
                raise _Refusal(
                    "terminal_business_id",
                    f"Intake report {intake_report_id} was ended by VOID version "
                    f"{self._report_versions(intake_report_id)[-1].version}; version "
                    f"{intake_report_version} can never ground a review.",
                    "intake_report_version",
                )
            current_report = self._current_report(intake_report_id)
            if current_report is None or current_report.version != row.version:
                raise _Refusal(
                    "stale_evidence",
                    f"Intake report {intake_report_id} version {intake_report_version} is superseded; "
                    f"review the current version "
                    f"{current_report.version if current_report else 'none'} instead.",
                    "intake_report_version",
                )
            now_dt = self._now_dt()
            if now_dt < _parse_instant(row.imported_at, "imported_at"):
                raise _Refusal(
                    "premature_review",
                    f"current_time {self.config.current_time} precedes the report import instant "
                    f"{row.imported_at}.",
                    "intake_report_id",
                )
            if now_dt < _parse_instant(row.received_at, "received_at"):
                raise _Refusal(
                    "premature_review",
                    f"current_time {self.config.current_time} precedes the plant intake instant "
                    f"{row.received_at}.",
                    "intake_report_id",
                )

            review_id = self._next_review_id()
            prior = self._current_review_for(intake_report_id, intake_report_version)
            if prior is not None:
                prior.superseded_by_review_id = review_id
                prior.is_current = False

            review = ComplianceReview(
                review_id=review_id,
                intake_report_id=intake_report_id,
                intake_report_version=intake_report_version,
                farm_id=row.farm_id,
                reviewed_at=self._now(),
                review_outcome=review_outcome,
                recommended_determination=recommended_determination,
                reason_code=reason_code,
                superseded_by_review_id=None,
                is_current=True,
            )
            self.config.reviews[review_id] = review
            return _review_payload(review)
        except _Refusal as exc:
            return exc.payload()
        except ValueError as exc:
            return _err("invalid_input", str(exc))

    # -- drafts ------------------------------------------------------------

    @tool
    def save_determination_draft(
        self,
        review_id: str,
        determination: Literal["CLEARED", "WARNING", "SUSPENDED", "REINSTATED"],
        reason_code: Literal[
            "ROUTINE_REVIEW", "ANTIBIOTIC_RESIDUE", "TEMPERATURE_EXCURSION", "SEAL_TAMPER", "OTHER"
        ],
        effective_at: DateTimeStr,
        expires_at: Optional[DateTimeStr],
    ) -> dict:
        """Create an unsent NEW determination draft from a current compliance review.

        Farm, cooperative, creamery and the exact intake-report ID and version are derived
        from the review and cannot be overwritten. The review must be current, of outcome
        DETERMINATION, and must bind the current non-VOID FINAL or CORRECTED report version.
        effective_at may be retroactive but not before that report's received_at. REINSTATED
        requires an active unexpired suspension at effective_at. No determination may already
        cite the same farm and exact report version.

        Args:
            review_id: Current review ID from record_compliance_review or list_compliance_reviews.
            determination: CLEARED, WARNING, SUSPENDED or REINSTATED.
            reason_code: ROUTINE_REVIEW, ANTIBIOTIC_RESIDUE, TEMPERATURE_EXCURSION, SEAL_TAMPER or OTHER.
            effective_at: Timezone-aware effective instant, not before the cited report received_at.
            expires_at: Timezone-aware expiry strictly later than effective_at, or explicit null for no expiry.

        Returns:
            The DRAFT record with its derived identity, effective_at, expires_at and draft_id, or
            a refusal with the offending field and no state change.
        """
        try:
            _need_str("review_id", review_id)
            _need_enum("determination", determination, DETERMINATIONS)
            _need_enum("reason_code", reason_code, REASON_CODES)
            effective_dt = _parse_instant(effective_at, "effective_at")
            expires_dt = None if expires_at is None else _parse_instant(expires_at, "expires_at")

            review = self.config.reviews.get(review_id)
            if review is None:
                raise _Refusal(
                    "unknown_review",
                    f"Review {review_id} is not held; record a compliance review first.",
                    "review_id",
                )
            if review.superseded_by_review_id is not None:
                raise _Refusal(
                    "stale_review",
                    f"Review {review_id} was superseded by {review.superseded_by_review_id}; use the "
                    f"current review of that report version.",
                    "review_id",
                )
            if review.review_outcome != "DETERMINATION":
                raise _Refusal(
                    "no_action_review",
                    f"Review {review_id} is a NO_ACTION review and cannot ground a determination.",
                    "review_id",
                )
            report = self._report(review.intake_report_id, review.intake_report_version)
            if report is None:
                raise _Refusal(
                    "unknown_intake_report",
                    f"Intake report {review.intake_report_id} version "
                    f"{review.intake_report_version} is not held.",
                    "review_id",
                )
            current_report = self._current_report(report.intake_report_id)
            if report.report_status == "VOID" or current_report is None or current_report.version != report.version:
                raise _Refusal(
                    "stale_evidence",
                    f"Review {review_id} binds intake report {report.intake_report_id} version "
                    f"{report.version}, which is no longer the current non-VOID version; review the "
                    f"current evidence first.",
                    "review_id",
                )
            if effective_dt < _parse_instant(report.received_at, "received_at"):
                raise _Refusal(
                    "invalid_effective_at",
                    f"effective_at must not precede the cited report received_at {report.received_at}.",
                    "effective_at",
                )
            if expires_dt is not None and expires_dt <= effective_dt:
                raise _Refusal(
                    "invalid_expires_at",
                    "expires_at must be strictly later than effective_at.",
                    "expires_at",
                )
            if determination == "REINSTATED":
                projection = self._evaluate_farm(report.farm_id, effective_at)
                if not projection["blocked"]:
                    raise _Refusal(
                        "no_active_suspension",
                        f"REINSTATED requires an active unexpired SUSPENDED determination for farm "
                        f"{report.farm_id} at {effective_at}; use CLEARED instead.",
                        "determination",
                    )
            self._assert_no_duplicate_citation(
                report.farm_id, report.intake_report_id, report.version
            )

            draft_id = self._next_draft_id()
            draft = DeterminationDraft(
                draft_id=draft_id,
                draft_kind="NEW",
                draft_status="DRAFT",
                review_id=review_id,
                determination_id=None,
                base_version=None,
                farm_id=report.farm_id,
                coop_id=COOP_ID,
                creamery_id=report.creamery_id,
                related_intake_report_id=report.intake_report_id,
                related_intake_report_version=report.version,
                determination=determination,
                reason_code=reason_code,
                effective_at=effective_at,
                expires_at=expires_at,
                exported_at=None,
                exported_version=None,
            )
            self.config.drafts[draft_id] = draft
            return _draft_payload(draft)
        except _Refusal as exc:
            return exc.payload()
        except ValueError as exc:
            return _err("invalid_input", str(exc))

    @tool
    def update_determination_draft(
        self,
        draft_id: str,
        review_id: Optional[str] = None,
        determination: Optional[
            Literal["CLEARED", "WARNING", "SUSPENDED", "REINSTATED"]
        ] = None,
        reason_code: Optional[
            Literal["ROUTINE_REVIEW", "ANTIBIOTIC_RESIDUE", "TEMPERATURE_EXCURSION", "SEAL_TAMPER", "OTHER"]
        ] = None,
        effective_at: Optional[DateTimeStr] = None,
        expires_at: Optional[DateTimeStr] = _OMIT_EXPIRES,
    ) -> dict:
        """Edit an unsent determination draft, preserving its fixed identity.

        Works only on a DRAFT that is not a WITHDRAWAL. Farm, cooperative, creamery and cited
        report ID never change; supplying review_id rebinds the draft to a current review of
        the same report ID and may advance to that report's current version. A CORRECTION draft
        must keep the base determination's effective_at and is refused once its base version is
        no longer current.

        Args:
            draft_id: Draft to edit; must be DRAFT and not WITHDRAWAL.
            review_id: Optional current review of the same report ID.
            determination: Optional new CLEARED, WARNING, SUSPENDED or REINSTATED token.
            reason_code: Optional new business reason code.
            effective_at: Optional new effective instant; a correction must keep the base instant.
            expires_at: New expiry instant; omit the argument to keep the stored expiry, pass an explicit null to clear it.

        Returns:
            The updated draft with its final identity, tokens, effective_at and expires_at, or a
            refusal naming the offending field with no state change.
        """
        try:
            _need_str("draft_id", draft_id)
            if review_id is not None:
                _need_str("review_id", review_id)
            if determination is not None:
                _need_enum("determination", determination, DETERMINATIONS)
            if reason_code is not None:
                _need_enum("reason_code", reason_code, REASON_CODES)
            if effective_at is not None:
                _parse_instant(effective_at, "effective_at")

            draft = self.config.drafts.get(draft_id)
            if draft is None:
                raise _Refusal("unknown_draft", f"Draft {draft_id} is not held.", "draft_id")
            if draft.draft_status != "DRAFT":
                raise _Refusal(
                    "draft_not_editable",
                    f"Draft {draft_id} is {draft.draft_status} and can no longer be edited.",
                    "draft_id",
                )
            if draft.draft_kind == "WITHDRAWAL":
                raise _Refusal(
                    "draft_not_editable",
                    f"Draft {draft_id} is a WITHDRAWAL draft and cannot be edited; discard it instead.",
                    "draft_id",
                )

            new_review = None
            cited_version = draft.related_intake_report_version
            if review_id is not None:
                new_review = self.config.reviews.get(review_id)
                if new_review is None:
                    raise _Refusal(
                        "unknown_review", f"Review {review_id} is not held.", "review_id"
                    )
                if new_review.superseded_by_review_id is not None:
                    raise _Refusal(
                        "stale_review",
                        f"Review {review_id} was superseded by "
                        f"{new_review.superseded_by_review_id}.",
                        "review_id",
                    )
                if new_review.intake_report_id != draft.related_intake_report_id:
                    raise _Refusal(
                        "identity_mismatch",
                        f"Review {review_id} binds intake report {new_review.intake_report_id}; this "
                        f"draft is fixed to {draft.related_intake_report_id}. Discard and recreate the "
                        f"draft for a different report.",
                        "review_id",
                    )
                if new_review.review_outcome != "DETERMINATION":
                    raise _Refusal(
                        "no_action_review",
                        f"Review {review_id} is a NO_ACTION review and cannot ground a determination.",
                        "review_id",
                    )
                cited_version = new_review.intake_report_version

            report = self._report(draft.related_intake_report_id, cited_version)
            if report is None:
                raise _Refusal(
                    "unknown_intake_report",
                    f"Intake report {draft.related_intake_report_id} version {cited_version} is not held.",
                    "review_id",
                )
            if self._report_id_is_void_terminal(draft.related_intake_report_id):
                raise _Refusal(
                    "terminal_business_id",
                    f"Intake report {draft.related_intake_report_id} was ended by a VOID version; "
                    f"discard this draft and prepare a determination withdrawal if needed.",
                    "draft_id",
                )
            current_report = self._current_report(draft.related_intake_report_id)
            if (
                report.report_status == "VOID"
                or current_report is None
                or current_report.version != cited_version
            ):
                raise _Refusal(
                    "stale_evidence",
                    f"Intake report {draft.related_intake_report_id} version {cited_version} is not the "
                    f"current non-VOID version; supply a current review of the current version.",
                    "review_id",
                )

            final_effective = effective_at if effective_at is not None else draft.effective_at
            effective_dt = _parse_instant(final_effective, "effective_at")

            if draft.draft_kind == "CORRECTION":
                base = self._current_det(draft.determination_id)
                if base is None or base.version != draft.base_version:
                    raise _Refusal(
                        "stale_base",
                        f"Determination {draft.determination_id} version {draft.base_version} is no "
                        f"longer the current non-withdrawn version; discard this draft.",
                        "draft_id",
                    )
                if effective_dt != _parse_instant(base.effective_at, "effective_at"):
                    raise _Refusal(
                        "invalid_effective_at",
                        f"A correction must preserve the base effective_at {base.effective_at}.",
                        "effective_at",
                    )

            if effective_dt < _parse_instant(report.received_at, "received_at"):
                raise _Refusal(
                    "invalid_effective_at",
                    f"effective_at must not precede the cited report received_at {report.received_at}.",
                    "effective_at",
                )

            if expires_at == _OMIT_EXPIRES:
                final_expires = draft.expires_at
            elif expires_at is None:
                final_expires = None
            else:
                _parse_instant(expires_at, "expires_at")
                final_expires = expires_at
            if final_expires is not None and _parse_instant(
                final_expires, "expires_at"
            ) <= effective_dt:
                raise _Refusal(
                    "invalid_expires_at",
                    "expires_at must be strictly later than effective_at.",
                    "expires_at",
                )

            final_determination = determination if determination is not None else draft.determination
            final_reason = reason_code if reason_code is not None else draft.reason_code

            if final_determination == "REINSTATED":
                exclude = draft.determination_id if draft.draft_kind == "CORRECTION" else None
                projection = self._evaluate_farm(
                    draft.farm_id, final_effective, exclude_determination_id=exclude
                )
                if not projection["blocked"]:
                    raise _Refusal(
                        "no_active_suspension",
                        f"REINSTATED requires an active unexpired SUSPENDED determination for farm "
                        f"{draft.farm_id} at {final_effective}; use CLEARED instead.",
                        "determination",
                    )
            if draft.draft_kind == "NEW":
                self._assert_no_duplicate_citation(
                    draft.farm_id, draft.related_intake_report_id, cited_version
                )

            draft.review_id = new_review.review_id if new_review is not None else draft.review_id
            draft.related_intake_report_version = cited_version
            draft.determination = final_determination
            draft.reason_code = final_reason
            draft.effective_at = final_effective
            draft.expires_at = final_expires
            return _draft_payload(draft)
        except _Refusal as exc:
            return exc.payload()
        except ValueError as exc:
            return _err("invalid_input", str(exc))

    @tool
    def discard_determination_draft(self, draft_id: str) -> dict:
        """Discard an unsent draft without emitting a wire or consuming a determination ID.

        Works only on a DRAFT; exported or already discarded drafts are refused and unchanged.
        Any base determination is left untouched.

        Args:
            draft_id: Draft to discard; must still be DRAFT.

        Returns:
            The draft with draft_status DISCARDED and its untouched draft fields, or a refusal
            with no state change.
        """
        try:
            _need_str("draft_id", draft_id)
            draft = self.config.drafts.get(draft_id)
            if draft is None:
                raise _Refusal("unknown_draft", f"Draft {draft_id} is not held.", "draft_id")
            if draft.draft_status != "DRAFT":
                raise _Refusal(
                    "draft_not_editable",
                    f"Draft {draft_id} is already {draft.draft_status}.",
                    "draft_id",
                )
            draft.draft_status = "DISCARDED"
            return _draft_payload(draft)
        except _Refusal as exc:
            return exc.payload()
        except ValueError as exc:
            return _err("invalid_input", str(exc))

    @tool
    def prepare_determination_correction(
        self,
        determination_id: str,
        base_version: int,
        determination: Literal["CLEARED", "WARNING", "SUSPENDED", "REINSTATED"],
        reason_code: Literal[
            "ROUTINE_REVIEW", "ANTIBIOTIC_RESIDUE", "TEMPERATURE_EXCURSION", "SEAL_TAMPER", "OTHER"
        ],
        expires_at: Optional[DateTimeStr],
        review_id: Optional[str] = None,
    ) -> dict:
        """Prepare an unsent CORRECTED-version draft for an existing determination.

        The base must be the current highest non-WITHDRAWN version of that business ID. Farm,
        cooperative, creamery, cited report ID and effective_at are preserved; determination,
        reason_code, expiry and — with a current review of the same report ID — the cited report
        version may change. A report ID that is voided can only be withdrawn, not corrected.
        A wrong effective_at or identity needs withdrawal plus a new determination ID.

        Args:
            determination_id: Existing business ID to correct.
            base_version: Current highest non-WITHDRAWN version being corrected.
            determination: Corrected CLEARED, WARNING, SUSPENDED or REINSTATED token.
            reason_code: Corrected business reason code.
            expires_at: Corrected expiry strictly later than the preserved effective_at, or explicit null for no expiry.
            review_id: Optional current review of the same report ID when advancing the cited evidence version.

        Returns:
            The CORRECTION draft with preserved identity and effective_at, or a refusal naming the
            offending field with no state change.
        """
        try:
            _need_str("determination_id", determination_id)
            _need_int("base_version", base_version, 1)
            _need_enum("determination", determination, DETERMINATIONS)
            _need_enum("reason_code", reason_code, REASON_CODES)
            expires_dt = None if expires_at is None else _parse_instant(expires_at, "expires_at")
            if review_id is not None:
                _need_str("review_id", review_id)

            base = self._current_det(determination_id)
            if base is None:
                if not self._det_versions(determination_id):
                    raise _Refusal(
                        "unknown_determination",
                        f"Determination {determination_id} is not held.",
                        "determination_id",
                    )
                raise _Refusal(
                    "terminal_business_id",
                    f"Determination {determination_id} is WITHDRAWN and terminal; issue a new "
                    f"determination ID instead of correcting it.",
                    "determination_id",
                )
            if base.version != base_version:
                raise _Refusal(
                    "stale_base",
                    f"Version {base_version} is not the current version of determination "
                    f"{determination_id}; the current version is {base.version}.",
                    "base_version",
                )
            if self._report_id_is_void_terminal(base.related_intake_report_id):
                raise _Refusal(
                    "cited_report_void",
                    f"Cited intake report {base.related_intake_report_id} is VOID and terminal; "
                    f"withdraw determination {determination_id} and issue a new one.",
                    "determination_id",
                )

            cited_version = base.related_intake_report_version
            new_review = None
            if review_id is not None:
                new_review = self.config.reviews.get(review_id)
                if new_review is None:
                    raise _Refusal("unknown_review", f"Review {review_id} is not held.", "review_id")
                if new_review.superseded_by_review_id is not None:
                    raise _Refusal(
                        "stale_review",
                        f"Review {review_id} was superseded by {new_review.superseded_by_review_id}.",
                        "review_id",
                    )
                if new_review.intake_report_id != base.related_intake_report_id:
                    raise _Refusal(
                        "identity_mismatch",
                        f"Review {review_id} binds intake report {new_review.intake_report_id}; a "
                        f"correction must stay on {base.related_intake_report_id}.",
                        "review_id",
                    )
                if new_review.review_outcome != "DETERMINATION":
                    raise _Refusal(
                        "no_action_review",
                        f"Review {review_id} is a NO_ACTION review and cannot ground a determination.",
                        "review_id",
                    )
                target = self._report(base.related_intake_report_id, new_review.intake_report_version)
                if target is None or target.report_status == "VOID":
                    raise _Refusal(
                        "stale_evidence",
                        f"Review {review_id} binds intake report "
                        f"{base.related_intake_report_id} version "
                        f"{new_review.intake_report_version}, which is not reviewable evidence.",
                        "review_id",
                    )
                current_report = self._current_report(base.related_intake_report_id)
                if current_report is None or current_report.version != target.version:
                    raise _Refusal(
                        "stale_evidence",
                        f"Review {review_id} must bind the current version of intake report "
                        f"{base.related_intake_report_id}.",
                        "review_id",
                    )
                cited_version = target.version
            else:
                current_report = self._current_report(base.related_intake_report_id)
                if (
                    current_report is None
                    or current_report.version != base.related_intake_report_version
                ):
                    raise _Refusal(
                        "stale_evidence",
                        f"Determination {determination_id} cites intake report "
                        f"{base.related_intake_report_id} version "
                        f"{base.related_intake_report_version}, which is superseded; supply a current "
                        f"review of the current version.",
                        "review_id",
                    )

            cited = self._report(base.related_intake_report_id, cited_version)
            if cited is None:
                raise _Refusal(
                    "unknown_intake_report",
                    f"Intake report {base.related_intake_report_id} version {cited_version} is not held.",
                    "review_id",
                )
            effective_dt = _parse_instant(base.effective_at, "effective_at")
            if effective_dt < _parse_instant(cited.received_at, "received_at"):
                raise _Refusal(
                    "invalid_effective_at",
                    f"The preserved effective_at {base.effective_at} precedes the cited report "
                    f"received_at {cited.received_at}; withdraw and issue a new determination ID.",
                    "review_id",
                )
            if expires_dt is not None and expires_dt <= effective_dt:
                raise _Refusal(
                    "invalid_expires_at",
                    "expires_at must be strictly later than the preserved effective_at.",
                    "expires_at",
                )
            if determination == "REINSTATED":
                projection = self._evaluate_farm(
                    base.farm_id, base.effective_at, exclude_determination_id=determination_id
                )
                if not projection["blocked"]:
                    raise _Refusal(
                        "no_active_suspension",
                        f"REINSTATED requires an active unexpired SUSPENDED determination for farm "
                        f"{base.farm_id} at {base.effective_at}; use CLEARED instead.",
                        "determination",
                    )

            draft_id = self._next_draft_id()
            draft = DeterminationDraft(
                draft_id=draft_id,
                draft_kind="CORRECTION",
                draft_status="DRAFT",
                review_id=new_review.review_id if new_review is not None else None,
                determination_id=determination_id,
                base_version=base_version,
                farm_id=base.farm_id,
                coop_id=base.coop_id,
                creamery_id=base.creamery_id,
                related_intake_report_id=base.related_intake_report_id,
                related_intake_report_version=cited_version,
                determination=determination,
                reason_code=reason_code,
                effective_at=base.effective_at,
                expires_at=expires_at,
                exported_at=None,
                exported_version=None,
            )
            self.config.drafts[draft_id] = draft
            return _draft_payload(draft)
        except _Refusal as exc:
            return exc.payload()
        except ValueError as exc:
            return _err("invalid_input", str(exc))

    @tool
    def prepare_determination_withdrawal(
        self,
        determination_id: str,
        base_version: int,
    ) -> dict:
        """Prepare an unsent WITHDRAWN-version draft that will terminate a determination ID.

        The base must be the current highest non-WITHDRAWN version of that business ID. The
        draft preserves the base farm, cooperative, creamery, report ID and version,
        determination token, effective_at, reason_code and expires_at. It cannot be edited;
        discard it instead. No wire is emitted until export_compliance_determination.

        Args:
            determination_id: Existing business ID to withdraw.
            base_version: Current highest non-WITHDRAWN version being withdrawn.

        Returns:
            The WITHDRAWAL draft with the preserved business fields, or a refusal naming the
            offending field with no state change.
        """
        try:
            _need_str("determination_id", determination_id)
            _need_int("base_version", base_version, 1)

            base = self._current_det(determination_id)
            if base is None:
                if not self._det_versions(determination_id):
                    raise _Refusal(
                        "unknown_determination",
                        f"Determination {determination_id} is not held.",
                        "determination_id",
                    )
                raise _Refusal(
                    "terminal_business_id",
                    f"Determination {determination_id} is already WITHDRAWN and terminal.",
                    "determination_id",
                )
            if base.version != base_version:
                raise _Refusal(
                    "stale_base",
                    f"Version {base_version} is not the current version of determination "
                    f"{determination_id}; the current version is {base.version}.",
                    "base_version",
                )

            draft_id = self._next_draft_id()
            draft = DeterminationDraft(
                draft_id=draft_id,
                draft_kind="WITHDRAWAL",
                draft_status="DRAFT",
                review_id=None,
                determination_id=determination_id,
                base_version=base_version,
                farm_id=base.farm_id,
                coop_id=base.coop_id,
                creamery_id=base.creamery_id,
                related_intake_report_id=base.related_intake_report_id,
                related_intake_report_version=base.related_intake_report_version,
                determination=base.determination,
                reason_code=base.reason_code,
                effective_at=base.effective_at,
                expires_at=base.expires_at,
                exported_at=None,
                exported_version=None,
            )
            self.config.drafts[draft_id] = draft
            return _draft_payload(draft)
        except _Refusal as exc:
            return exc.payload()
        except ValueError as exc:
            return _err("invalid_input", str(exc))

    @tool
    def export_compliance_determination(self, draft_id: str) -> dict:
        """Export one determination version to Pequea Milk Cooperative through the declared handoff.

        Consumes a ready draft. A NEW draft emits version 1 with status FINAL and a freshly
        allocated CD-2026-nnnn business ID; a CORRECTION emits the next version with status
        CORRECTED and the preserved effective_at; a WITHDRAWAL emits the next version with
        status WITHDRAWN and ends the business ID. Every export rechecks that the cited intake
        report version is the current non-VOID FINAL or CORRECTED evidence and that the cited
        evidence was supported by a current review when one is attached. Re-exporting the same
        draft returns the previously emitted wire without creating another version.

        Args:
            draft_id: Ready draft from save_determination_draft, prepare_determination_correction or prepare_determination_withdrawal.

        Returns:
            Exactly the wire object: determination_id, version, coop_id, farm_id, creamery_id,
            related_intake_report_id and version, regulator_id, determination, effective_at,
            expires_at, reason_code and determination_status. A refusal leaves state unchanged.
        """
        try:
            _need_str("draft_id", draft_id)
            draft = self.config.drafts.get(draft_id)
            if draft is None:
                raise _Refusal("unknown_draft", f"Draft {draft_id} is not held.", "draft_id")
            if draft.draft_status == "DISCARDED":
                raise _Refusal(
                    "draft_not_exportable",
                    f"Draft {draft_id} was discarded and cannot be exported.",
                    "draft_id",
                )
            if draft.draft_status == "EXPORTED":
                for row in self.config.determinations.values():
                    if row.source_draft_id == draft_id:
                        return _determination_wire(row)
                raise _Refusal(
                    "draft_not_exportable",
                    f"Draft {draft_id} is marked exported but no determination version is stored for it.",
                    "draft_id",
                )

            report = self._report(
                draft.related_intake_report_id, draft.related_intake_report_version
            )
            if report is None and draft.draft_kind != "WITHDRAWAL":
                raise _Refusal(
                    "unknown_intake_report",
                    f"Intake report {draft.related_intake_report_id} version "
                    f"{draft.related_intake_report_version} is not held.",
                    "draft_id",
                )
            if draft.draft_kind != "WITHDRAWAL" and self._report_id_is_void_terminal(
                draft.related_intake_report_id
            ):
                raise _Refusal(
                    "terminal_business_id",
                    f"Cited intake report {draft.related_intake_report_id} was ended by a VOID version; "
                    f"prepare a determination withdrawal instead of exporting this draft.",
                    "draft_id",
                )
            current_report = self._current_report(draft.related_intake_report_id)
            if draft.draft_kind != "WITHDRAWAL" and (
                report.report_status == "VOID"
                or current_report is None
                or current_report.version != draft.related_intake_report_version
            ):
                raise _Refusal(
                    "stale_evidence",
                    f"Draft {draft_id} cites intake report {draft.related_intake_report_id} version "
                    f"{draft.related_intake_report_version}, which is not the current non-VOID evidence; "
                    f"update the draft with a current review or discard it.",
                    "draft_id",
                )
            if draft.review_id is not None:
                review = self.config.reviews.get(draft.review_id)
                if review is None:
                    raise _Refusal(
                        "unknown_review", f"Review {draft.review_id} is not held.", "draft_id"
                    )
                if review.superseded_by_review_id is not None:
                    raise _Refusal(
                        "stale_review",
                        f"Review {draft.review_id} was superseded by "
                        f"{review.superseded_by_review_id}; update the draft with the current review.",
                        "draft_id",
                    )
                if (
                    review.intake_report_id != draft.related_intake_report_id
                    or review.intake_report_version != draft.related_intake_report_version
                ):
                    raise _Refusal(
                        "stale_review",
                        f"Review {draft.review_id} no longer binds intake report "
                        f"{draft.related_intake_report_id} version "
                        f"{draft.related_intake_report_version}.",
                        "draft_id",
                    )

            effective_dt = _parse_instant(draft.effective_at, "effective_at")
            if (
                draft.draft_kind != "WITHDRAWAL"
                and report is not None
                and effective_dt < _parse_instant(report.received_at, "received_at")
            ):
                raise _Refusal(
                    "invalid_effective_at",
                    f"effective_at must not precede the cited report received_at {report.received_at}.",
                    "draft_id",
                )
            if draft.expires_at is not None and _parse_instant(
                draft.expires_at, "expires_at"
            ) <= effective_dt:
                raise _Refusal(
                    "invalid_expires_at",
                    "expires_at must be strictly later than effective_at.",
                    "draft_id",
                )

            if draft.draft_kind == "NEW":
                determination_id = self._next_determination_id()
                version = 1
                status = "FINAL"
                predecessor = None
                if draft.determination == "REINSTATED":
                    projection = self._evaluate_farm(draft.farm_id, draft.effective_at)
                    if not projection["blocked"]:
                        raise _Refusal(
                            "no_active_suspension",
                            f"REINSTATED requires an active unexpired SUSPENDED determination for farm "
                            f"{draft.farm_id} at {draft.effective_at}; use CLEARED instead.",
                            "draft_id",
                        )
                self._assert_no_duplicate_citation(
                    draft.farm_id,
                    draft.related_intake_report_id,
                    draft.related_intake_report_version,
                )
            else:
                base = self._current_det(draft.determination_id)
                if base is None:
                    raise _Refusal(
                        "terminal_business_id",
                        f"Determination {draft.determination_id} is WITHDRAWN and terminal; no later "
                        f"version may be created.",
                        "draft_id",
                    )
                if base.version != draft.base_version:
                    raise _Refusal(
                        "stale_base",
                        f"Determination {draft.determination_id} version {draft.base_version} is no "
                        f"longer current; the current version is {base.version}. Discard this draft.",
                        "draft_id",
                    )
                determination_id = base.determination_id
                version = base.version + 1
                predecessor = base.version
                status = "CORRECTED" if draft.draft_kind == "CORRECTION" else "WITHDRAWN"
                if draft.draft_kind == "CORRECTION":
                    if effective_dt != _parse_instant(base.effective_at, "effective_at"):
                        raise _Refusal(
                            "invalid_effective_at",
                            f"A correction must preserve the base effective_at {base.effective_at}; a "
                            f"wrong effective time needs withdrawal plus a new determination ID.",
                            "draft_id",
                        )
                    if draft.determination == "REINSTATED":
                        projection = self._evaluate_farm(
                            draft.farm_id,
                            draft.effective_at,
                            exclude_determination_id=determination_id,
                        )
                        if not projection["blocked"]:
                            raise _Refusal(
                                "no_active_suspension",
                                f"REINSTATED requires an active unexpired SUSPENDED determination for "
                                f"farm {draft.farm_id} at {draft.effective_at}; use CLEARED instead.",
                                "draft_id",
                            )

            row = ComplianceDeterminationVersion(
                determination_id=determination_id,
                version=version,
                coop_id=COOP_ID,
                farm_id=draft.farm_id,
                creamery_id=draft.creamery_id,
                related_intake_report_id=draft.related_intake_report_id,
                related_intake_report_version=draft.related_intake_report_version,
                regulator_id=REGULATOR_ID,
                determination=draft.determination,
                effective_at=draft.effective_at,
                expires_at=draft.expires_at,
                reason_code=draft.reason_code,
                determination_status=status,
                exported_at=self._now(),
                predecessor_version=predecessor,
                is_current=False,
                is_terminal=status == "WITHDRAWN",
                source_draft_id=draft_id,
                evidence_flags=[],
            )
            key = f"{determination_id}#{version}"
            self.config.determinations[key] = row
            draft.draft_status = "EXPORTED"
            draft.exported_at = row.exported_at
            draft.exported_version = version
            draft.determination_id = determination_id
            self._refresh_flags()
            return _determination_wire(self.config.determinations[key])
        except _Refusal as exc:
            return exc.payload()
        except ValueError as exc:
            return _err("invalid_input", str(exc))

    # -- readback ----------------------------------------------------------

    @tool
    def list_compliance_reviews(
        self,
        review_id: Optional[str] = None,
        intake_report_id: Optional[str] = None,
        intake_report_version: Optional[int] = None,
        farm_id: Optional[str] = None,
        current_only: bool = False,
        review_outcome: Optional[Literal["NO_ACTION", "DETERMINATION"]] = None,
    ) -> dict:
        """List compliance reviews and identify the current review of a report version.

        Pure read. Filters are exact; current_only keeps only reviews that no newer review of
        the same report version has superseded.

        Args:
            review_id: Optional exact review ID filter.
            intake_report_id: Optional intake-report business ID filter.
            intake_report_version: Optional exact report version filter.
            farm_id: Optional farm reference filter.
            current_only: True to return only reviews not superseded by a newer review.
            review_outcome: Optional NO_ACTION or DETERMINATION filter.

        Returns:
            An object with reviews (review_id, report identity, farm, reviewed_at, outcome,
            recommendation, reason_code, superseded_by_review_id, is_current) and count.
        """
        try:
            if review_id is not None:
                _need_str("review_id", review_id)
            if intake_report_id is not None:
                _need_str("intake_report_id", intake_report_id)
            if intake_report_version is not None:
                _need_int("intake_report_version", intake_report_version, 1)
            if farm_id is not None:
                _need_str("farm_id", farm_id)
            _need_bool("current_only", current_only)
            if review_outcome is not None:
                _need_enum("review_outcome", review_outcome, REVIEW_OUTCOMES)

            rows = sorted(self.config.reviews.values(), key=lambda row: row.review_id)
            if review_id is not None:
                rows = [row for row in rows if row.review_id == review_id]
            if intake_report_id is not None:
                rows = [row for row in rows if row.intake_report_id == intake_report_id]
            if intake_report_version is not None:
                rows = [row for row in rows if row.intake_report_version == intake_report_version]
            if farm_id is not None:
                rows = [row for row in rows if row.farm_id == farm_id]
            if current_only:
                rows = [row for row in rows if row.superseded_by_review_id is None]
            if review_outcome is not None:
                rows = [row for row in rows if row.review_outcome == review_outcome]
            return {"reviews": [_review_payload(row) for row in rows], "count": len(rows)}
        except _Refusal as exc:
            return exc.payload()
        except ValueError as exc:
            return _err("invalid_input", str(exc))

    @tool
    def list_determination_drafts(
        self,
        draft_id: Optional[str] = None,
        draft_status: Optional[Literal["DRAFT", "EXPORTED", "DISCARDED"]] = None,
        farm_id: Optional[str] = None,
        determination_id: Optional[str] = None,
        review_id: Optional[str] = None,
    ) -> dict:
        """List determination drafts and discover draft IDs for update, discard or export.

        Pure read. Filters are exact; every draft state (DRAFT, EXPORTED, DISCARDED) is
        readable.

        Args:
            draft_id: Optional exact draft ID filter.
            draft_status: Optional DRAFT, EXPORTED or DISCARDED filter.
            farm_id: Optional farm reference filter.
            determination_id: Optional target or allocated determination ID filter.
            review_id: Optional grounding review ID filter.

        Returns:
            An object with drafts (kind, status, grounding review, target identity, tokens,
            effective_at, expires_at, exported_at, exported_version) and count.
        """
        try:
            if draft_id is not None:
                _need_str("draft_id", draft_id)
            if draft_status is not None:
                _need_enum("draft_status", draft_status, DRAFT_STATUSES)
            if farm_id is not None:
                _need_str("farm_id", farm_id)
            if determination_id is not None:
                _need_str("determination_id", determination_id)
            if review_id is not None:
                _need_str("review_id", review_id)

            rows = sorted(self.config.drafts.values(), key=lambda row: row.draft_id)
            if draft_id is not None:
                rows = [row for row in rows if row.draft_id == draft_id]
            if draft_status is not None:
                rows = [row for row in rows if row.draft_status == draft_status]
            if farm_id is not None:
                rows = [row for row in rows if row.farm_id == farm_id]
            if determination_id is not None:
                rows = [row for row in rows if row.determination_id == determination_id]
            if review_id is not None:
                rows = [row for row in rows if row.review_id == review_id]
            return {"drafts": [_draft_payload(row) for row in rows], "count": len(rows)}
        except _Refusal as exc:
            return exc.payload()
        except ValueError as exc:
            return _err("invalid_input", str(exc))

    @tool
    def list_compliance_determinations(
        self,
        determination_id: Optional[str] = None,
        farm_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[Literal["FINAL", "CORRECTED", "WITHDRAWN"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List exported determination versions with every wire value and audit metadata.

        Pure read. All versions are returned by default, including superseded and WITHDRAWN
        history; current_only keeps only the highest version of each business ID when that
        version is not WITHDRAWN.

        Args:
            determination_id: Optional exact determination business ID filter.
            farm_id: Optional farm reference filter.
            version: Optional exact version filter.
            status: Optional FINAL, CORRECTED or WITHDRAWN filter.
            current_only: True to return only the highest non-WITHDRAWN version of each business ID.

        Returns:
            An object with determinations (all wire fields plus exported_at, predecessor_version,
            is_current, is_terminal, source_draft_id and evidence_flags) and count.
        """
        try:
            if determination_id is not None:
                _need_str("determination_id", determination_id)
            if farm_id is not None:
                _need_str("farm_id", farm_id)
            if version is not None:
                _need_int("version", version, 1)
            if status is not None:
                _need_enum("status", status, DETERMINATION_STATUSES)
            _need_bool("current_only", current_only)

            rows = sorted(
                self.config.determinations.values(),
                key=lambda row: (row.determination_id, row.version),
            )
            if determination_id is not None:
                rows = [row for row in rows if row.determination_id == determination_id]
            if farm_id is not None:
                rows = [row for row in rows if row.farm_id == farm_id]
            if version is not None:
                rows = [row for row in rows if row.version == version]
            if status is not None:
                rows = [row for row in rows if row.determination_status == status]
            payloads = [self._determination_view(row) for row in rows]
            if current_only:
                payloads = [item for item in payloads if item["is_current"]]
            return {"determinations": payloads, "count": len(payloads)}
        except _Refusal as exc:
            return exc.payload()
        except ValueError as exc:
            return _err("invalid_input", str(exc))

    @tool
    def get_farm_shipping_status(
        self,
        farm_id: str,
        as_of: Optional[DateTimeStr] = None,
    ) -> dict:
        """Project a farm's shipping gate from non-WITHDRAWN determinations at an instant.

        Pure read; never persists expiry. Versions are applied chronologically by effective_at,
        then version, then exported_at, then determination_id. CLEARED releases any suspension,
        SUSPENDED blocks, WARNING stays visible without releasing a suspension, and REINSTATED
        releases only an active suspension. A suspension whose expires_at has passed has lapsed
        and does not block. blocked is true only for an active unexpired SUSPENDED.

        Args:
            farm_id: Known farm reference to evaluate; FARM-0142 in this network.
            as_of: Optional timezone-aware evaluation instant; defaults to the console current_time.

        Returns:
            The projection at as_of: current determination identity and token, active suspension,
            visible warning IDs, lapsed suspension, nearest future determination, gate_state,
            blocked and evidence_flags.
        """
        try:
            _need_str("farm_id", farm_id)
            if not self._known(farm_id, "farm"):
                raise _Refusal(
                    "unknown_reference",
                    f"{farm_id} is not a known farm reference; use FARM-0142.",
                    "farm_id",
                )
            as_of_value = self._now() if as_of is None else as_of
            _parse_instant(as_of_value, "as_of")
            return self._evaluate_farm(farm_id, as_of_value)
        except _Refusal as exc:
            return exc.payload()
        except ValueError as exc:
            return _err("invalid_input", str(exc))

    @tool
    def list_reference_data(
        self,
        ref_type: Optional[str] = None,
        standard_id: Optional[str] = None,
    ) -> dict:
        """Read shared reference rows, the review guideline and the console vocabularies.

        Pure read. Reference rows never carry an eligible or cleared flag: shipping status
        comes only from exported determinations. Unknown filter values return empty arrays.

        Args:
            ref_type: Optional reference type filter such as cooperative, plant/creamery, farm or tanker.
            standard_id: Optional exact regulatory guideline ID filter such as PA-GRADE-A-RAW-2026.

        Returns:
            An object with reference_rows (ref_id, ref_type, name), regulatory_standards and the
            closed enums maps for acceptance_status, hold_reason, report_status, determination,
            reason_code, determination_status and gate_state.
        """
        try:
            if ref_type is not None:
                _need_str("ref_type", ref_type)
            if standard_id is not None:
                _need_str("standard_id", standard_id)

            rows = sorted(self.config.reference_rows.values(), key=lambda row: row.ref_id)
            if ref_type is not None:
                rows = [row for row in rows if row.ref_type == ref_type]
            standards = sorted(
                self.config.regulatory_standards.values(), key=lambda row: row.standard_id
            )
            if standard_id is not None:
                standards = [row for row in standards if row.standard_id == standard_id]
            return {
                "reference_rows": [
                    {"ref_id": row.ref_id, "ref_type": row.ref_type, "name": row.name}
                    for row in rows
                ],
                "regulatory_standards": [
                    {
                        "standard_id": row.standard_id,
                        "max_temperature_f": float(row.max_temperature_f),
                        "antibiotic_residue_allowed": row.antibiotic_residue_allowed,
                        "somatic_cell_limit_cells_per_ml": row.somatic_cell_limit_cells_per_ml,
                        "source": row.source,
                    }
                    for row in standards
                ],
                "enums": {
                    "acceptance_status": list(ACCEPTANCE_STATUSES),
                    "hold_reason": [None] + list(HOLD_REASONS),
                    "report_status": list(REPORT_STATUSES),
                    "determination": list(DETERMINATIONS),
                    "reason_code": list(REASON_CODES),
                    "determination_status": list(DETERMINATION_STATUSES),
                    "gate_state": list(GATE_STATES),
                },
            }
        except _Refusal as exc:
            return exc.payload()
        except ValueError as exc:
            return _err("invalid_input", str(exc))


DATABASE_SCHEMA = [
    ReceivedIntakeReportVersion,
    ComplianceReview,
    DeterminationDraft,
    ComplianceDeterminationVersion,
    SharedReferenceRow,
    RegulatoryStandard,
    PennsylvaniaMilkSanitationModel,
]

TOOL_CLASS = PennsylvaniaMilkSanitation
