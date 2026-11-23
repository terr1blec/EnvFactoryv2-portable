"""AppalachianArchaeometryLab - archaeometry laboratory console for the
CumberlandCultureReview 2026 Section 106 cultural-resources review.

The lab receives versioned SampleOrder wires from Cumberland CRM, accessions the
physical samples, records bench evidence, and exports versioned FINAL, CORRECTED
or VOID LabReport wires bound to the exact sample-order version. It holds samples,
not artifacts, and issues no eligibility, tribal or project clearance.
"""

import math
import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo is available on modern CPython
    from zoneinfo import ZoneInfo

    _EASTERN = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover - the 2026 season lies entirely in EDT
    _EASTERN = timezone(timedelta(hours=-4))


# --------------------------------------------------------------------------- #
# Closed vocabularies and constants
# --------------------------------------------------------------------------- #

MATERIAL_TYPES = ("CHARCOAL", "SEDIMENT", "CERAMIC", "LITHIC")
ANALYSIS_TYPES = ("RADIOCARBON", "RESIDUE", "XRF", "PETROGRAPHY")
ORDER_STATUSES = ("ISSUED", "WITHDRAWN")
ACCESSION_STATUSES = ("ACTIVE", "STALE", "VOID")
ANALYSIS_STATUSES = ("COMPLETE", "VOID")
REPORT_STATUSES = ("FINAL", "CORRECTED", "VOID")
REFERENCE_KINDS = ("PROJECT", "SITE", "FACILITY", "MATERIAL_TYPE", "ANALYSIS_TYPE")
REPORT_ACTIONS = ("NEW", "CORRECT", "VOID")

MaterialType = Literal["CHARCOAL", "SEDIMENT", "CERAMIC", "LITHIC"]
AnalysisType = Literal["RADIOCARBON", "RESIDUE", "XRF", "PETROGRAPHY"]
OrderStatus = Literal["ISSUED", "WITHDRAWN"]
AccessionStatus = Literal["ACTIVE", "STALE", "VOID"]
AnalysisStatus = Literal["COMPLETE", "VOID"]
ReportStatus = Literal["FINAL", "CORRECTED", "VOID"]
ReferenceKind = Literal["PROJECT", "SITE", "FACILITY", "MATERIAL_TYPE", "ANALYSIS_TYPE"]

DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
DateString = Annotated[str, Field(json_schema_extra={"format": "date"})]

SEASON_START = date(2026, 4, 15)
SEASON_END = date(2026, 10, 31)

ACCESSION_PREFIX = "AAL-ACC-2026-"
ANALYSIS_PREFIX = "AAL-AN-2026-"
REPORT_PREFIX = "AAL-LR-2026-"


# --------------------------------------------------------------------------- #
# Refusals
# --------------------------------------------------------------------------- #

class Refusal(Exception):
    """A controlled refusal that leaves the complete state unchanged."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def as_response(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"error": error}


# --------------------------------------------------------------------------- #
# Runtime argument validation helpers
# --------------------------------------------------------------------------- #

def _need_str(value, field: str) -> str:
    if not isinstance(value, str):
        raise Refusal("validation_error", f"{field} must be a string; got {type(value).__name__}", field)
    if value == "":
        raise Refusal("validation_error", f"{field} must be a non-empty string", field)
    return value


def _need_text(value, field: str) -> str:
    if not isinstance(value, str):
        raise Refusal("validation_error", f"{field} must be a string; got {type(value).__name__}", field)
    if not value.strip():
        raise Refusal("validation_error", f"{field} must be a non-empty string", field)
    return value


def _need_enum(value, allowed, field: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise Refusal("validation_error", f"{field} must be one of {', '.join(allowed)}; got {value!r}", field)
    return value


def _need_int(value, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise Refusal("validation_error", f"{field} must be an integer; got {type(value).__name__}", field)
    if minimum is not None and value < minimum:
        raise Refusal("validation_error", f"{field} must be greater than or equal to {minimum}; got {value}", field)
    if maximum is not None and value > maximum:
        raise Refusal("validation_error", f"{field} must be less than or equal to {maximum}; got {value}", field)
    return value


def _need_number(value, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Refusal("validation_error", f"{field} must be a number; got {type(value).__name__}", field)
    number = float(value)
    if not math.isfinite(number):
        raise Refusal("validation_error", f"{field} must be a finite number; got {value!r}", field)
    if isinstance(value, int) and abs(value) > 2 ** 53:
        raise Refusal("validation_error", f"{field} is too large to be represented exactly; got {value}", field)
    return number


def _need_date(value, field: str) -> date:
    text = _need_str(value, field)
    if not re.match(DATE_PATTERN, text):
        raise Refusal("validation_error", f"{field} must be a calendar date in YYYY-MM-DD form; got {text!r}", field)
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise Refusal("validation_error", f"{field} must be a valid calendar date; got {text!r}", field)


def _need_analysis_list(value) -> List[str]:
    if not isinstance(value, list):
        raise Refusal(
            "validation_error",
            "analyses_requested must be an array of analysis type values",
            "analyses_requested",
        )
    if not value:
        raise Refusal("validation_error", "analyses_requested must not be empty", "analyses_requested")
    requested: List[str] = []
    for item in value:
        requested.append(_need_enum(item, ANALYSIS_TYPES, "analyses_requested"))
    return requested


def _need_page(limit, offset) -> Tuple[int, int]:
    if limit is None:
        limit = 50
    if offset is None:
        offset = 0
    page_limit = _need_int(limit, "limit", minimum=1, maximum=200)
    page_offset = _need_int(offset, "offset", minimum=0)
    return page_limit, page_offset


def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def _next_identifier(existing, prefix: str) -> str:
    taken = set(existing)
    highest = 0
    for ident in taken:
        if isinstance(ident, str) and ident.startswith(prefix):
            suffix = ident[len(prefix):]
            if suffix.isdigit():
                highest = max(highest, int(suffix))
    candidate = f"{prefix}{highest + 1:04d}"
    while candidate in taken:
        highest += 1
        candidate = f"{prefix}{highest + 1:04d}"
    return candidate


# --------------------------------------------------------------------------- #
# Database schema
# --------------------------------------------------------------------------- #

class ReceivedSampleOrder(BaseModel):
    """One verbatim SampleOrder version received from Cumberland CRM."""

    row_key: str = Field(
        description="Local storage key for this order version: '<sample_order_id>@v<version>'.",
    )
    sample_order_id: str = Field(description="Sample-order business identifier from Cumberland CRM.")
    project_id: str = Field(description="Opaque project identifier preserved verbatim from the wire.")
    site_id: str = Field(description="Opaque site identifier preserved verbatim from the wire.")
    material_type: MaterialType = Field(
        description="Sample material: CHARCOAL, SEDIMENT, CERAMIC or LITHIC.",
    )
    collected_at: str = Field(
        pattern=DATE_PATTERN,
        description="America/New_York collection calendar date (YYYY-MM-DD), inside the 2026 field season.",
    )
    analyses_requested: List[AnalysisType] = Field(
        min_length=1,
        description="Analyses requested by CRM, in the order received (duplicates preserved).",
    )
    version: int = Field(
        ge=1,
        description="Wire version; the current version is the highest for its sample_order_id.",
    )
    status: OrderStatus = Field(description="Wire status: ISSUED or WITHDRAWN.")


class SampleAccession(BaseModel):
    """Local custody record for one physical sample bound to a sample-order version."""

    accession_id: str = Field(description="Local accession identifier generated by create_accession.")
    sample_order_id: str = Field(description="Source sample-order business identifier.")
    sample_order_version: int = Field(ge=1, description="Exact sample-order version accessioned.")
    project_id: str = Field(description="Project identifier snapshotted from the bound order version.")
    site_id: str = Field(description="Site identifier snapshotted from the bound order version.")
    material_type: MaterialType = Field(description="Material snapshotted from the bound order version.")
    collected_at: str = Field(
        pattern=DATE_PATTERN,
        description="Collection calendar date snapshotted from the bound order version.",
    )
    received_date: str = Field(
        pattern=DATE_PATTERN,
        description="America/New_York calendar date the sample arrived at the lab.",
    )
    condition: str = Field(description="Condition of the sample on receipt.")
    weight_grams: float = Field(gt=0, description="Sample weight in grams; greater than zero.")
    storage: str = Field(description="Pretreatment or storage location and method.")
    analyst: str = Field(description="Receiving analyst.")
    status: AccessionStatus = Field(description="Accession status: ACTIVE, STALE or VOID.")


class AnalysisRecord(BaseModel):
    """Local bench evidence for one analysis or analyte of an accessioned sample."""

    analysis_id: str = Field(description="Local analysis identifier generated by record_analysis.")
    accession_id: str = Field(description="Accession whose sample supplied the evidence.")
    analysis_type: AnalysisType = Field(
        description="Analysis type: RADIOCARBON, RESIDUE, XRF or PETROGRAPHY.",
    )
    method: str = Field(description="Pretreatment or analytical method.")
    instrument: Optional[str] = Field(
        default=None,
        description="Instrument used, or null when not applicable.",
    )
    analyst: str = Field(description="Analyst who ran the measurement.")
    run_date: str = Field(pattern=DATE_PATTERN, description="America/New_York calendar date of the run.")
    measured_value: Optional[float] = Field(
        default=None,
        description="Numeric result, or null for qualitative or not-reported analyses.",
    )
    measured_unit: Optional[str] = Field(
        default=None,
        description="Exact unit string; null exactly when measured_value is null.",
    )
    delta_13c: Optional[float] = Field(
        default=None,
        description="Measured delta 13C in per mil VPDB for numeric radiocarbon; otherwise null.",
    )
    uncertainty_years: Optional[float] = Field(
        default=None,
        description="One-sigma uncertainty in years for numeric radiocarbon; otherwise null.",
    )
    calibration_curve: Optional[str] = Field(
        default=None,
        description="Calibration curve name for numeric radiocarbon, such as IntCal20; otherwise null.",
    )
    evidence_detail: str = Field(
        description="Element or line for XRF, point count or mode for petrography, method for residue, pretreatment detail for radiocarbon.",
    )
    status: AnalysisStatus = Field(description="Analysis status: COMPLETE or VOID.")


class LabReportVersion(BaseModel):
    """One exported LabReport version bound to an exact sample-order version."""

    row_key: str = Field(
        description="Local storage key for this report version: '<lab_report_id>@v<version>'.",
    )
    lab_report_id: str = Field(description="Lab-assigned business identifier.")
    sample_order_id: str = Field(description="Source sample-order business identifier.")
    sample_order_version: int = Field(ge=1, description="Exact sample-order version bound to the report.")
    project_id: str = Field(description="Project identifier copied from the bound sample-order version.")
    site_id: str = Field(description="Site identifier copied from the bound sample-order version.")
    material_type: MaterialType = Field(description="Material copied from the bound sample-order version.")
    analysis_type: AnalysisType = Field(
        description="Analysis type reported: RADIOCARBON, RESIDUE, XRF or PETROGRAPHY.",
    )
    result_value: Optional[float] = Field(
        default=None,
        description="Numeric result or null; null exactly when result_unit is null.",
    )
    result_unit: Optional[str] = Field(
        default=None,
        description="Exact unit string or null; BP means conventional radiocarbon years before AD 1950.",
    )
    result_interpretation: str = Field(
        description="Human-readable summary including calibrated range, element, mineral mode or detection method.",
    )
    version: int = Field(
        ge=1,
        description="Wire version; the current version is the highest for its lab_report_id.",
    )
    status: ReportStatus = Field(description="Wire status: FINAL, CORRECTED or VOID.")
    source_analysis_id: str = Field(
        description="Internal linkage to the supporting AnalysisRecord; never emitted in the wire.",
    )


class ReferenceRow(BaseModel):
    """Stable local lookup row; never created or modified by workflows."""

    reference_id: str = Field(description="Stable lookup key, such as PROJECT-TNP-138KV-2026-03.")
    display_name: str = Field(description="Human-readable display name for the row.")
    kind: ReferenceKind = Field(description="PROJECT, SITE, FACILITY, MATERIAL_TYPE or ANALYSIS_TYPE.")
    wire_value: str = Field(description="Wire value or business key associated with the row.")


def default_reference_rows() -> Dict[str, ReferenceRow]:
    """Build the shipped reference rows for this member's lookups."""
    rows = [
        ReferenceRow(
            reference_id="PROJECT-TNP-138KV-2026-03",
            display_name="Cumberland Plateau 138-kV Transmission Project",
            kind="PROJECT",
            wire_value="TNP-138KV-2026-03",
        ),
        ReferenceRow(
            reference_id="SITE-SC-142",
            display_name="Rock Shelter 142",
            kind="SITE",
            wire_value="SITE-SC-142",
        ),
        ReferenceRow(
            reference_id="FAC-AAL-05",
            display_name="Appalachian Archaeometry Lab",
            kind="FACILITY",
            wire_value="FAC-AAL-05",
        ),
        ReferenceRow(reference_id="CHARCOAL", display_name="charcoal", kind="MATERIAL_TYPE", wire_value="CHARCOAL"),
        ReferenceRow(reference_id="SEDIMENT", display_name="sediment", kind="MATERIAL_TYPE", wire_value="SEDIMENT"),
        ReferenceRow(reference_id="CERAMIC", display_name="ceramic", kind="MATERIAL_TYPE", wire_value="CERAMIC"),
        ReferenceRow(reference_id="LITHIC", display_name="lithic", kind="MATERIAL_TYPE", wire_value="LITHIC"),
        ReferenceRow(
            reference_id="RADIOCARBON",
            display_name="radiocarbon",
            kind="ANALYSIS_TYPE",
            wire_value="RADIOCARBON",
        ),
        ReferenceRow(reference_id="RESIDUE", display_name="residue", kind="ANALYSIS_TYPE", wire_value="RESIDUE"),
        ReferenceRow(reference_id="XRF", display_name="XRF", kind="ANALYSIS_TYPE", wire_value="XRF"),
        ReferenceRow(
            reference_id="PETROGRAPHY",
            display_name="petrography",
            kind="ANALYSIS_TYPE",
            wire_value="PETROGRAPHY",
        ),
    ]
    return {row.reference_id: row for row in rows}


class MainModel(BaseModel):
    """Complete lab state: reference rows, received orders, custody, evidence and reports."""

    current_time: str = Field(
        default="2026-04-06T13:00:00+00:00",
        description="Current timezone-aware ISO 8601 instant owned by the runtime.",
    )
    sample_orders: Dict[str, ReceivedSampleOrder] = Field(
        default_factory=dict,
        description="Received SampleOrder versions keyed by row_key.",
    )
    accessions: Dict[str, SampleAccession] = Field(
        default_factory=dict,
        description="Sample custody records keyed by accession_id.",
    )
    analyses: Dict[str, AnalysisRecord] = Field(
        default_factory=dict,
        description="Bench evidence records keyed by analysis_id.",
    )
    lab_reports: Dict[str, LabReportVersion] = Field(
        default_factory=dict,
        description="Exported LabReport versions keyed by row_key.",
    )
    reference_rows: Dict[str, ReferenceRow] = Field(
        default_factory=default_reference_rows,
        description="Stable project, site, facility, material and analysis lookup rows.",
    )


DATABASE_SCHEMA = [ReceivedSampleOrder, SampleAccession, AnalysisRecord, LabReportVersion, ReferenceRow, MainModel]


# --------------------------------------------------------------------------- #
# Wire serializers
# --------------------------------------------------------------------------- #

def _order_wire(row: ReceivedSampleOrder) -> dict:
    return {
        "sample_order_id": row.sample_order_id,
        "project_id": row.project_id,
        "site_id": row.site_id,
        "material_type": row.material_type,
        "collected_at": row.collected_at,
        "analyses_requested": list(row.analyses_requested),
        "version": row.version,
        "status": row.status,
    }


def _accession_wire(row: SampleAccession) -> dict:
    return {
        "accession_id": row.accession_id,
        "sample_order_id": row.sample_order_id,
        "sample_order_version": row.sample_order_version,
        "project_id": row.project_id,
        "site_id": row.site_id,
        "material_type": row.material_type,
        "collected_at": row.collected_at,
        "received_date": row.received_date,
        "condition": row.condition,
        "weight_grams": row.weight_grams,
        "storage": row.storage,
        "analyst": row.analyst,
        "status": row.status,
    }


def _analysis_wire(row: AnalysisRecord) -> dict:
    return {
        "analysis_id": row.analysis_id,
        "accession_id": row.accession_id,
        "analysis_type": row.analysis_type,
        "method": row.method,
        "instrument": row.instrument,
        "analyst": row.analyst,
        "run_date": row.run_date,
        "measured_value": row.measured_value,
        "measured_unit": row.measured_unit,
        "delta_13c": row.delta_13c,
        "uncertainty_years": row.uncertainty_years,
        "calibration_curve": row.calibration_curve,
        "evidence_detail": row.evidence_detail,
        "status": row.status,
    }


def _report_wire(row: LabReportVersion) -> dict:
    return {
        "lab_report_id": row.lab_report_id,
        "sample_order_id": row.sample_order_id,
        "sample_order_version": row.sample_order_version,
        "project_id": row.project_id,
        "site_id": row.site_id,
        "material_type": row.material_type,
        "analysis_type": row.analysis_type,
        "result_value": row.result_value,
        "result_unit": row.result_unit,
        "result_interpretation": row.result_interpretation,
        "version": row.version,
        "status": row.status,
    }


def _reference_wire(row: ReferenceRow) -> dict:
    return {
        "reference_id": row.reference_id,
        "display_name": row.display_name,
        "kind": row.kind,
        "wire_value": row.wire_value,
    }


def _result_fields(value, unit, interpretation, analysis_type: str) -> Tuple[Optional[float], Optional[str], str]:
    """Validate a wire result triple for the given analysis type."""
    if value is None:
        if unit is not None:
            raise Refusal(
                "validation_error",
                "result_unit must be null when result_value is null",
                "result_unit",
            )
        result_value: Optional[float] = None
        result_unit: Optional[str] = None
    else:
        result_value = _need_number(value, "result_value")
        if unit is None:
            raise Refusal("validation_error", "result_unit is required when result_value is provided", "result_unit")
        result_unit = _need_text(unit, "result_unit")
        if analysis_type == "RADIOCARBON" and result_unit != "BP":
            raise Refusal(
                "validation_error",
                f"a numeric RADIOCARBON report requires result_unit BP; got {result_unit!r}",
                "result_unit",
            )
        if analysis_type == "XRF" and result_unit not in ("ppm", "wt%"):
            raise Refusal(
                "validation_error",
                f"a numeric XRF report requires result_unit ppm or wt%; got {result_unit!r}",
                "result_unit",
            )
        if analysis_type == "PETROGRAPHY" and result_unit != "%":
            raise Refusal(
                "validation_error",
                f"a numeric PETROGRAPHY report requires result_unit %; got {result_unit!r}",
                "result_unit",
            )
        if analysis_type == "RESIDUE" and not result_unit.strip():
            raise Refusal("validation_error", "a numeric RESIDUE report requires a non-empty result_unit", "result_unit")
    text = _need_text(interpretation, "result_interpretation")
    return result_value, result_unit, text


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #

class AppalachianArchaeometryLab:
    """Laboratory director console for Appalachian Archaeometry Lab (FAC-AAL-05)."""

    def __init__(self, config: dict):
        self.config = MainModel(**(config or {}))
        if not self.config.reference_rows:
            self.config.reference_rows = default_reference_rows()

    # ------------------------------------------------------------------ #
    # internal helpers
    # ------------------------------------------------------------------ #
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _today(self) -> date:
        return self._now().astimezone(_EASTERN).date()

    def _ordered_orders(self) -> List[ReceivedSampleOrder]:
        return [self.config.sample_orders[key] for key in sorted(self.config.sample_orders)]

    def _order_versions(self, sample_order_id: str) -> List[ReceivedSampleOrder]:
        rows = [row for row in self.config.sample_orders.values() if row.sample_order_id == sample_order_id]
        return sorted(rows, key=lambda row: row.version)

    def _find_order(self, sample_order_id: str, version: int) -> Optional[ReceivedSampleOrder]:
        for row in self.config.sample_orders.values():
            if row.sample_order_id == sample_order_id and row.version == version:
                return row
        return None

    def _current_order(self, sample_order_id: str) -> Optional[ReceivedSampleOrder]:
        rows = self._order_versions(sample_order_id)
        return rows[-1] if rows else None

    def _current_order_versions(self) -> Dict[str, int]:
        current: Dict[str, int] = {}
        for row in self.config.sample_orders.values():
            if row.sample_order_id not in current or row.version > current[row.sample_order_id]:
                current[row.sample_order_id] = row.version
        return current

    def _report_ids(self) -> List[str]:
        return sorted({row.lab_report_id for row in self.config.lab_reports.values()})

    def _report_versions(self, lab_report_id: str) -> List[LabReportVersion]:
        rows = [row for row in self.config.lab_reports.values() if row.lab_report_id == lab_report_id]
        return sorted(rows, key=lambda row: row.version)

    def _current_report(self, lab_report_id: str) -> Optional[LabReportVersion]:
        rows = self._report_versions(lab_report_id)
        return rows[-1] if rows else None

    def _current_report_versions(self) -> Dict[str, int]:
        current: Dict[str, int] = {}
        for row in self.config.lab_reports.values():
            if row.lab_report_id not in current or row.version > current[row.lab_report_id]:
                current[row.lab_report_id] = row.version
        return current

    # ------------------------------------------------------------------ #
    # handoff: receive SampleOrder from Cumberland CRM
    # ------------------------------------------------------------------ #
    @tool
    def import_sample_order(
        self,
        sample_order_id: str,
        project_id: str,
        site_id: str,
        material_type: MaterialType,
        collected_at: DateString,
        analyses_requested: List[AnalysisType],
        version: int,
        status: OrderStatus,
    ) -> dict:
        """Import one complete SampleOrder wire from Cumberland CRM and keep it verbatim.

        Validates the closed enums, a non-empty analyses_requested list, an integer
        version >= 1, and a collected_at calendar date inside the 2026 field season
        (2026-04-15 through 2026-10-31) that is not after the current
        America/New_York date. An exact duplicate of a held sample_order_id and
        version is refused as duplicate_import, and the same version with different
        values is refused as version_conflict; neither writes. A new version becomes
        current when it is the highest for its sample_order_id, and an ISSUED version
        that changes project_id, site_id, material_type or collected_at marks ACTIVE
        accessions of that order STALE. No accession, analysis or report is created.

        Args:
            sample_order_id: Sample-order business identifier from Cumberland CRM.
            project_id: Opaque project identifier from the wire, stored verbatim.
            site_id: Opaque site identifier from the wire, stored verbatim.
            material_type: CHARCOAL, SEDIMENT, CERAMIC or LITHIC.
            collected_at: Collection calendar date (YYYY-MM-DD, America/New_York)
                within 2026-04-15..2026-10-31 and not after the current local date.
            analyses_requested: Non-empty list drawn from RADIOCARBON, RESIDUE, XRF
                and PETROGRAPHY; order and duplicates are preserved.
            version: Wire version, integer >= 1.
            status: ISSUED or WITHDRAWN.

        Returns:
            The exact stored SampleOrder wire (sample_order_id, project_id, site_id,
            material_type, collected_at, analyses_requested, version, status), or an
            error envelope with error.code duplicate_import, version_conflict or
            validation_error and no state change.
        """
        try:
            so_id = _need_str(sample_order_id, "sample_order_id")
            project = _need_str(project_id, "project_id")
            site = _need_str(site_id, "site_id")
            material = _need_enum(material_type, MATERIAL_TYPES, "material_type")
            collected = _need_date(collected_at, "collected_at")
            requested = _need_analysis_list(analyses_requested)
            order_version = _need_int(version, "version", minimum=1)
            order_status = _need_enum(status, ORDER_STATUSES, "status")

            if not (SEASON_START <= collected <= SEASON_END):
                raise Refusal(
                    "validation_error",
                    "collected_at must fall within the 2026 field survey season 2026-04-15 through 2026-10-31",
                    "collected_at",
                )
            today = self._today()
            if collected > today:
                raise Refusal(
                    "validation_error",
                    f"collected_at must not be after the current America/New_York date {today.isoformat()}; "
                    f"got {collected.isoformat()}",
                    "collected_at",
                )

            wire = {
                "sample_order_id": so_id,
                "project_id": project,
                "site_id": site,
                "material_type": material,
                "collected_at": collected.isoformat(),
                "analyses_requested": list(requested),
                "version": order_version,
                "status": order_status,
            }

            existing = self._find_order(so_id, order_version)
            if existing is not None:
                if _order_wire(existing) == wire:
                    raise Refusal(
                        "duplicate_import",
                        f"sample order {so_id} version {order_version} is already held with identical values",
                        "sample_order_id",
                    )
                raise Refusal(
                    "version_conflict",
                    f"sample order {so_id} version {order_version} is already held with different values "
                    f"(project_id={existing.project_id!r}, site_id={existing.site_id!r}, "
                    f"material_type={existing.material_type!r}, collected_at={existing.collected_at!r}, "
                    f"analyses_requested={list(existing.analyses_requested)!r}, status={existing.status!r}); "
                    f"a corrected order needs a higher version",
                    "version",
                )

            record = ReceivedSampleOrder(row_key=f"{so_id}@v{order_version}", **wire)

            going_stale = []
            for accession in self.config.accessions.values():
                if accession.status != "ACTIVE" or accession.sample_order_id != so_id:
                    continue
                if order_version <= accession.sample_order_version:
                    continue
                if order_status != "ISSUED":
                    continue
                snapshot = (
                    accession.project_id,
                    accession.site_id,
                    accession.material_type,
                    accession.collected_at,
                )
                if snapshot != (record.project_id, record.site_id, record.material_type, record.collected_at):
                    going_stale.append(accession)

            for accession in going_stale:
                accession.status = "STALE"
            self.config.sample_orders[record.row_key] = record
            return _order_wire(record)
        except Refusal as refusal:
            return refusal.as_response()

    @tool
    def list_sample_orders(
        self,
        sample_order_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[OrderStatus] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List imported SampleOrder versions with their complete wire values.

        Every version stays readable; currentness is the highest version for a
        sample_order_id.

        Args:
            sample_order_id: Optional exact sample-order business identifier filter.
            version: Optional exact version filter.
            status: Optional filter, ISSUED or WITHDRAWN.
            current_only: When true, keep only the highest version of each sample_order_id;
                combined with version it returns that version only if it is current.
            limit: Page size from 1 through 200; defaults to 50.
            offset: Number of rows to skip, >= 0; defaults to 0.

        Returns:
            Object with items (wire SampleOrder objects ordered by sample_order_id then
            version ascending), total (matching row count), limit and offset.
        """
        try:
            if sample_order_id is not None:
                sample_order_id = _need_str(sample_order_id, "sample_order_id")
            if version is not None:
                version = _need_int(version, "version", minimum=1)
            if status is not None:
                status = _need_enum(status, ORDER_STATUSES, "status")
            if current_only is None:
                current_only = False
            if not isinstance(current_only, bool):
                raise Refusal("validation_error", "current_only must be a boolean", "current_only")
            page_limit, page_offset = _need_page(limit, offset)

            current = self._current_order_versions()
            selected = []
            for row in self._ordered_orders():
                if current_only and current.get(row.sample_order_id) != row.version:
                    continue
                if sample_order_id is not None and row.sample_order_id != sample_order_id:
                    continue
                if version is not None and row.version != version:
                    continue
                if status is not None and row.status != status:
                    continue
                selected.append(row)
            selected.sort(key=lambda row: (row.sample_order_id, row.version))
            page = selected[page_offset:page_offset + page_limit]
            return {
                "items": [_order_wire(row) for row in page],
                "total": len(selected),
                "limit": page_limit,
                "offset": page_offset,
            }
        except Refusal as refusal:
            return refusal.as_response()

    # ------------------------------------------------------------------ #
    # local custody
    # ------------------------------------------------------------------ #
    @tool
    def create_accession(
        self,
        sample_order_id: str,
        sample_order_version: int,
        received_date: DateString,
        condition: str,
        weight_grams: float,
        storage: str,
        analyst: str,
    ) -> dict:
        """Accession a received sample against the current ISSUED sample-order version.

        The exact version must exist, be the highest version for its sample_order_id
        and be ISSUED, and no other ACTIVE accession may exist for that
        sample_order_id. received_date must be a calendar date on or after the order's
        collected_at and not after the current America/New_York date. weight_grams
        must be greater than zero. Project, site, material and collection date are
        snapshotted from the order version.

        Args:
            sample_order_id: Imported sample-order business identifier.
            sample_order_version: Exact order version being accessioned; must be current and ISSUED.
            received_date: America/New_York calendar date (YYYY-MM-DD) the sample arrived.
            condition: Condition of the sample on receipt.
            weight_grams: Sample weight in grams, greater than zero.
            storage: Pretreatment or storage location and method.
            analyst: Receiving analyst.

        Returns:
            The full accession record with accession_id, copied snapshot fields and
            status ACTIVE, or an error envelope with no state change.
        """
        try:
            so_id = _need_str(sample_order_id, "sample_order_id")
            order_version = _need_int(sample_order_version, "sample_order_version", minimum=1)
            received = _need_date(received_date, "received_date")
            condition_text = _need_text(condition, "condition")
            weight = _need_number(weight_grams, "weight_grams")
            if weight <= 0:
                raise Refusal(
                    "validation_error",
                    f"weight_grams must be greater than zero; got {weight}",
                    "weight_grams",
                )
            storage_text = _need_text(storage, "storage")
            analyst_text = _need_text(analyst, "analyst")

            order = self._find_order(so_id, order_version)
            if order is None:
                raise Refusal(
                    "not_found",
                    f"sample order {so_id} version {order_version} has not been imported",
                    "sample_order_version",
                )
            current = self._current_order(so_id)
            current_version = current.version if current is not None else None
            if current is None or current.version != order_version:
                raise Refusal(
                    "precondition_failed",
                    f"sample order version is not the current version for {so_id}; "
                    f"current version is {current_version}; only the current ISSUED version can be accessioned",
                    "sample_order_version",
                )
            if order.status != "ISSUED":
                raise Refusal(
                    "precondition_failed",
                    f"sample order {so_id} version {order_version} has status {order.status}; "
                    f"only an ISSUED version can be accessioned",
                    "sample_order_version",
                )
            collected = date.fromisoformat(order.collected_at)
            if received < collected:
                raise Refusal(
                    "validation_error",
                    f"received_date must be on or after collected_at {order.collected_at}; "
                    f"got {received.isoformat()}",
                    "received_date",
                )
            today = self._today()
            if received > today:
                raise Refusal(
                    "validation_error",
                    f"received_date must not be after the current America/New_York date {today.isoformat()}; "
                    f"got {received.isoformat()}",
                    "received_date",
                )
            for accession in self.config.accessions.values():
                if accession.sample_order_id == so_id and accession.status == "ACTIVE":
                    raise Refusal(
                        "precondition_failed",
                        f"accession {accession.accession_id} is already ACTIVE for sample order {so_id}; "
                        f"void it or let a corrected order version mark it STALE before accessiong the sample again",
                        "sample_order_id",
                    )

            accession_id = _next_identifier(
                [row.accession_id for row in self.config.accessions.values()],
                ACCESSION_PREFIX,
            )
            record = SampleAccession(
                accession_id=accession_id,
                sample_order_id=so_id,
                sample_order_version=order_version,
                project_id=order.project_id,
                site_id=order.site_id,
                material_type=order.material_type,
                collected_at=order.collected_at,
                received_date=received.isoformat(),
                condition=condition_text,
                weight_grams=weight,
                storage=storage_text,
                analyst=analyst_text,
                status="ACTIVE",
            )
            self.config.accessions[record.accession_id] = record
            return _accession_wire(record)
        except Refusal as refusal:
            return refusal.as_response()

    @tool
    def void_accession(self, accession_id: str) -> dict:
        """Retire an erroneous or superseded accession without touching source order data.

        The accession must exist and not already be VOID; it is refused while any
        non-VOID current LabReport depends on an analysis recorded from it, because
        those reports must be voided first. Historical analyses stay readable but can
        no longer support new reports.

        Args:
            accession_id: Accession identifier returned by create_accession or list_accessions.

        Returns:
            The full accession record with status VOID, or an error envelope with no
            state change.
        """
        try:
            acc_id = _need_str(accession_id, "accession_id")
            accession = self.config.accessions.get(acc_id)
            if accession is None:
                raise Refusal("not_found", f"accession {acc_id} does not exist", "accession_id")
            if accession.status == "VOID":
                raise Refusal("precondition_failed", f"accession {acc_id} is already VOID", "accession_id")

            analysis_ids = {
                row.analysis_id for row in self.config.analyses.values() if row.accession_id == acc_id
            }
            for report_id in self._report_ids():
                current = self._current_report(report_id)
                if current is None or current.status == "VOID":
                    continue
                if current.source_analysis_id in analysis_ids:
                    raise Refusal(
                        "precondition_failed",
                        f"a non-VOID lab report depends on an analysis from this accession: report "
                        f"{report_id} version {current.version} ({current.status}) cites analysis "
                        f"{current.source_analysis_id}; void that report first",
                        "accession_id",
                    )
            accession.status = "VOID"
            return _accession_wire(accession)
        except Refusal as refusal:
            return refusal.as_response()

    @tool
    def list_accessions(
        self,
        accession_id: Optional[str] = None,
        sample_order_id: Optional[str] = None,
        sample_order_version: Optional[int] = None,
        status: Optional[AccessionStatus] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List sample-custody records, including STALE and VOID history.

        Args:
            accession_id: Optional exact accession identifier filter.
            sample_order_id: Optional exact sample-order identifier filter.
            sample_order_version: Optional exact sample-order version filter.
            status: Optional filter, ACTIVE, STALE or VOID.
            limit: Page size from 1 through 200; defaults to 50.
            offset: Number of rows to skip, >= 0; defaults to 0.

        Returns:
            Object with items (full accession records ordered by accession_id ascending),
            total, limit and offset.
        """
        try:
            if accession_id is not None:
                accession_id = _need_str(accession_id, "accession_id")
            if sample_order_id is not None:
                sample_order_id = _need_str(sample_order_id, "sample_order_id")
            if sample_order_version is not None:
                sample_order_version = _need_int(sample_order_version, "sample_order_version", minimum=1)
            if status is not None:
                status = _need_enum(status, ACCESSION_STATUSES, "status")
            page_limit, page_offset = _need_page(limit, offset)

            selected = []
            for key in sorted(self.config.accessions):
                row = self.config.accessions[key]
                if accession_id is not None and row.accession_id != accession_id:
                    continue
                if sample_order_id is not None and row.sample_order_id != sample_order_id:
                    continue
                if sample_order_version is not None and row.sample_order_version != sample_order_version:
                    continue
                if status is not None and row.status != status:
                    continue
                selected.append(row)
            selected.sort(key=lambda row: row.accession_id)
            page = selected[page_offset:page_offset + page_limit]
            return {
                "items": [_accession_wire(row) for row in page],
                "total": len(selected),
                "limit": page_limit,
                "offset": page_offset,
            }
        except Refusal as refusal:
            return refusal.as_response()

    # ------------------------------------------------------------------ #
    # bench evidence
    # ------------------------------------------------------------------ #
    @tool
    def record_analysis(
        self,
        accession_id: str,
        analysis_type: AnalysisType,
        method: str,
        analyst: str,
        run_date: DateString,
        evidence_detail: str,
        instrument: Optional[str] = None,
        measured_value: Optional[float] = None,
        measured_unit: Optional[str] = None,
        delta_13c: Optional[float] = None,
        uncertainty_years: Optional[float] = None,
        calibration_curve: Optional[str] = None,
    ) -> dict:
        """Record bench evidence for one requested analysis or analyte of an ACTIVE accession.

        The analysis type must be requested by the current ISSUED sample-order version,
        and that version's project_id, site_id, material_type and collected_at must
        match the accession snapshot. run_date must be on or after the accession
        received_date and not after the current America/New_York date.
        measured_value and measured_unit are null together or both present; numeric
        radiocarbon requires unit BP plus delta_13c, a positive uncertainty_years and a
        calibration_curve, numeric XRF requires ppm or wt%, numeric petrography
        requires %, and numeric residue needs any non-empty unit. Qualitative results
        use null/null.

        Args:
            accession_id: Active accession identifier from create_accession or list_accessions.
            analysis_type: RADIOCARBON, RESIDUE, XRF or PETROGRAPHY.
            method: Pretreatment or analytical method.
            analyst: Analyst who ran the measurement.
            run_date: America/New_York calendar date (YYYY-MM-DD) of the run.
            evidence_detail: Element or line for XRF, point count or mode for
                petrography, detection method for residue, pretreatment detail for radiocarbon.
            instrument: Instrument used, or null when not applicable; defaults to null.
            measured_value: Numeric result, or null for qualitative results; defaults to null.
            measured_unit: Exact unit string, null exactly when measured_value is null.
            delta_13c: Measured delta 13C in per mil VPDB for numeric radiocarbon.
            uncertainty_years: One-sigma uncertainty in years for numeric radiocarbon.
            calibration_curve: Calibration curve name for numeric radiocarbon.

        Returns:
            The full analysis record with analysis_id and status COMPLETE, or an error
            envelope with no state change.
        """
        try:
            acc_id = _need_str(accession_id, "accession_id")
            atype = _need_enum(analysis_type, ANALYSIS_TYPES, "analysis_type")
            method_text = _need_text(method, "method")
            analyst_text = _need_text(analyst, "analyst")
            run = _need_date(run_date, "run_date")
            detail_text = _need_text(evidence_detail, "evidence_detail")
            instrument_text = None if instrument is None else _need_text(instrument, "instrument")
            value = None if measured_value is None else _need_number(measured_value, "measured_value")
            unit = None if measured_unit is None else _need_text(measured_unit, "measured_unit")
            delta = None if delta_13c is None else _need_number(delta_13c, "delta_13c")
            uncertainty = (
                None if uncertainty_years is None else _need_number(uncertainty_years, "uncertainty_years")
            )
            curve = None if calibration_curve is None else _need_text(calibration_curve, "calibration_curve")

            accession = self.config.accessions.get(acc_id)
            if accession is None:
                raise Refusal("not_found", f"accession {acc_id} does not exist", "accession_id")
            if accession.status != "ACTIVE":
                raise Refusal(
                    "precondition_failed",
                    f"accession {acc_id} has status {accession.status}; bench evidence can only be "
                    f"recorded against an ACTIVE accession",
                    "accession_id",
                )
            current = self._current_order(accession.sample_order_id)
            if current is None:
                raise Refusal(
                    "precondition_failed",
                    f"sample order {accession.sample_order_id} for accession {acc_id} is not held",
                    "accession_id",
                )
            snapshot = (
                accession.project_id,
                accession.site_id,
                accession.material_type,
                accession.collected_at,
            )
            latest = (current.project_id, current.site_id, current.material_type, current.collected_at)
            if current.status != "ISSUED" or snapshot != latest:
                raise Refusal(
                    "precondition_failed",
                    f"accession {acc_id} snapshot (project_id={accession.project_id!r}, site_id={accession.site_id!r}, "
                    f"material_type={accession.material_type!r}, collected_at={accession.collected_at!r}) does not match "
                    f"the current sample order version {current.version} ({current.status}, project_id={current.project_id!r}, "
                    f"site_id={current.site_id!r}, material_type={current.material_type!r}, collected_at={current.collected_at!r}); "
                    f"re-accession the sample against the current version",
                    "accession_id",
                )
            if atype not in current.analyses_requested:
                raise Refusal(
                    "precondition_failed",
                    f"analysis_type is not requested by the current sample-order version "
                    f"{accession.sample_order_id} v{current.version} "
                    f"(requested: {', '.join(current.analyses_requested)})",
                    "analysis_type",
                )
            received = date.fromisoformat(accession.received_date)
            if run < received:
                raise Refusal(
                    "validation_error",
                    f"run_date must be on or after received_date {accession.received_date}; got {run.isoformat()}",
                    "run_date",
                )
            today = self._today()
            if run > today:
                raise Refusal(
                    "validation_error",
                    f"run_date must not be after the current America/New_York date {today.isoformat()}; "
                    f"got {run.isoformat()}",
                    "run_date",
                )
            if (value is None) != (unit is None):
                raise Refusal(
                    "validation_error",
                    "measured_value and measured_unit must be null together or both present",
                    "measured_unit" if value is not None else "measured_value",
                )
            if value is not None:
                if atype == "RADIOCARBON" and unit != "BP":
                    raise Refusal(
                        "validation_error",
                        f"a numeric RADIOCARBON analysis requires measured_unit BP; got {unit!r}",
                        "measured_unit",
                    )
                if atype == "XRF" and unit not in ("ppm", "wt%"):
                    raise Refusal(
                        "validation_error",
                        f"a numeric XRF analysis requires measured_unit ppm or wt%; got {unit!r}",
                        "measured_unit",
                    )
                if atype == "PETROGRAPHY" and unit != "%":
                    raise Refusal(
                        "validation_error",
                        f"a numeric PETROGRAPHY analysis requires measured_unit %; got {unit!r}",
                        "measured_unit",
                    )
                if atype == "RADIOCARBON":
                    missing = [
                        name
                        for name, present in (
                            ("delta_13c", delta is not None),
                            ("uncertainty_years", uncertainty is not None),
                            ("calibration_curve", curve is not None),
                        )
                        if not present
                    ]
                    if missing:
                        raise Refusal(
                            "validation_error",
                            f"a numeric RADIOCARBON analysis requires {', '.join(missing)}",
                            missing[0],
                        )
                    if uncertainty is not None and uncertainty <= 0:
                        raise Refusal(
                            "validation_error",
                            f"uncertainty_years must be greater than zero; got {uncertainty}",
                            "uncertainty_years",
                        )

            analysis_id = _next_identifier(
                [row.analysis_id for row in self.config.analyses.values()],
                ANALYSIS_PREFIX,
            )
            record = AnalysisRecord(
                analysis_id=analysis_id,
                accession_id=acc_id,
                analysis_type=atype,
                method=method_text,
                instrument=instrument_text,
                analyst=analyst_text,
                run_date=run.isoformat(),
                measured_value=value,
                measured_unit=unit,
                delta_13c=delta,
                uncertainty_years=uncertainty,
                calibration_curve=curve,
                evidence_detail=detail_text,
                status="COMPLETE",
            )
            self.config.analyses[record.analysis_id] = record
            return _analysis_wire(record)
        except Refusal as refusal:
            return refusal.as_response()

    @tool
    def void_analysis(self, analysis_id: str) -> dict:
        """Retire erroneous bench evidence without altering the accession or any report.

        The analysis must exist and not already be VOID; it is refused while a non-VOID
        current LabReport cites it as its source analysis, because those reports must be
        voided first. The accession itself is left unchanged.

        Args:
            analysis_id: Analysis identifier returned by record_analysis or list_analyses.

        Returns:
            The full analysis record with status VOID, or an error envelope with no
            state change.
        """
        try:
            an_id = _need_str(analysis_id, "analysis_id")
            analysis = self.config.analyses.get(an_id)
            if analysis is None:
                raise Refusal("not_found", f"analysis {an_id} does not exist", "analysis_id")
            if analysis.status == "VOID":
                raise Refusal("precondition_failed", f"analysis {an_id} is already VOID", "analysis_id")
            for report_id in self._report_ids():
                current = self._current_report(report_id)
                if current is None or current.status == "VOID":
                    continue
                if current.source_analysis_id == an_id:
                    raise Refusal(
                        "precondition_failed",
                        f"a non-VOID lab report depends on this analysis: report {report_id} version "
                        f"{current.version} ({current.status}); void that report first",
                        "analysis_id",
                    )
            analysis.status = "VOID"
            return _analysis_wire(analysis)
        except Refusal as refusal:
            return refusal.as_response()

    @tool
    def list_analyses(
        self,
        analysis_id: Optional[str] = None,
        accession_id: Optional[str] = None,
        analysis_type: Optional[AnalysisType] = None,
        status: Optional[AnalysisStatus] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List bench evidence records for accession verification and report preparation.

        Args:
            analysis_id: Optional exact analysis identifier filter.
            accession_id: Optional exact accession identifier filter.
            analysis_type: Optional filter: RADIOCARBON, RESIDUE, XRF or PETROGRAPHY.
            status: Optional filter: COMPLETE or VOID.
            limit: Page size from 1 through 200; defaults to 50.
            offset: Number of rows to skip, >= 0; defaults to 0.

        Returns:
            Object with items (full analysis records ordered by analysis_id ascending),
            total, limit and offset.
        """
        try:
            if analysis_id is not None:
                analysis_id = _need_str(analysis_id, "analysis_id")
            if accession_id is not None:
                accession_id = _need_str(accession_id, "accession_id")
            if analysis_type is not None:
                analysis_type = _need_enum(analysis_type, ANALYSIS_TYPES, "analysis_type")
            if status is not None:
                status = _need_enum(status, ANALYSIS_STATUSES, "status")
            page_limit, page_offset = _need_page(limit, offset)

            selected = []
            for key in sorted(self.config.analyses):
                row = self.config.analyses[key]
                if analysis_id is not None and row.analysis_id != analysis_id:
                    continue
                if accession_id is not None and row.accession_id != accession_id:
                    continue
                if analysis_type is not None and row.analysis_type != analysis_type:
                    continue
                if status is not None and row.status != status:
                    continue
                selected.append(row)
            selected.sort(key=lambda row: row.analysis_id)
            page = selected[page_offset:page_offset + page_limit]
            return {
                "items": [_analysis_wire(row) for row in page],
                "total": len(selected),
                "limit": page_limit,
                "offset": page_offset,
            }
        except Refusal as refusal:
            return refusal.as_response()

    # ------------------------------------------------------------------ #
    # handoff: emit LabReport to Cumberland CRM
    # ------------------------------------------------------------------ #
    @tool
    def export_lab_report(
        self,
        report_action: Literal["NEW", "CORRECT", "VOID"],
        lab_report_id: Optional[str] = None,
        sample_order_id: Optional[str] = None,
        sample_order_version: Optional[int] = None,
        analysis_id: Optional[str] = None,
        result_value: Optional[float] = None,
        result_unit: Optional[str] = None,
        result_interpretation: Optional[str] = None,
    ) -> dict:
        """Emit the complete LabReport wire for a new FINAL, a CORRECTED or a terminal VOID version.

        NEW assigns a new lab_report_id and requires the current ISSUED sample-order
        version, a COMPLETE analysis whose ACTIVE accession snapshot matches that
        version, an analysis_type in its analyses_requested, and a well-formed result;
        it is version 1 FINAL and is refused when a non-VOID report already covers the
        analysis. CORRECT keeps lab_report_id, sample_order_id, sample_order_version,
        project_id, site_id, material_type and analysis_type, adds the next version as
        CORRECTED, changes only the result fields and is refused when the current
        version is VOID or the source analysis or its accession is VOID. VOID adds the
        next version as VOID repeating the current result, and is terminal. Result
        fields are forbidden for VOID.

        Args:
            report_action: NEW, CORRECT or VOID.
            lab_report_id: Existing identifier; required for CORRECT and VOID, forbidden for NEW.
            sample_order_id: Order identifier; required for NEW, forbidden for CORRECT and VOID.
            sample_order_version: Current order version; required for NEW, forbidden for CORRECT and VOID.
            analysis_id: Supporting COMPLETE analysis; required for NEW, forbidden for CORRECT and VOID.
            result_value: Numeric result or null; required for NEW and CORRECT, forbidden for VOID.
            result_unit: Exact unit string or null (BP for numeric radiocarbon); null exactly when result_value is null.
            result_interpretation: Human-readable summary of the result; required for NEW and CORRECT.

        Returns:
            The exact stored LabReport wire (lab_report_id, sample_order_id,
            sample_order_version, project_id, site_id, material_type, analysis_type,
            result_value, result_unit, result_interpretation, version, status), or an
            error envelope with no state change.
        """
        try:
            action = _need_enum(report_action, REPORT_ACTIONS, "report_action")
            if action == "NEW":
                if lab_report_id is not None:
                    raise Refusal(
                        "validation_error",
                        "lab_report_id is forbidden for report_action NEW; the lab assigns a new identifier",
                        "lab_report_id",
                    )
                if sample_order_id is None or sample_order_version is None or analysis_id is None:
                    raise Refusal(
                        "validation_error",
                        "report_action NEW requires sample_order_id, sample_order_version and analysis_id",
                        "sample_order_id" if sample_order_id is None else (
                            "sample_order_version" if sample_order_version is None else "analysis_id"
                        ),
                    )
                return self._export_new(
                    sample_order_id,
                    sample_order_version,
                    analysis_id,
                    result_value,
                    result_unit,
                    result_interpretation,
                )
            if lab_report_id is None:
                raise Refusal(
                    "validation_error",
                    f"report_action {action} requires lab_report_id",
                    "lab_report_id",
                )
            if sample_order_id is not None or sample_order_version is not None or analysis_id is not None:
                raise Refusal(
                    "validation_error",
                    f"sample_order_id, sample_order_version and analysis_id are forbidden for report_action {action}; "
                    f"the binding of the existing report is preserved",
                    "sample_order_id",
                )
            if action == "CORRECT":
                return self._export_correct(
                    lab_report_id,
                    result_value,
                    result_unit,
                    result_interpretation,
                )
            if result_value is not None or result_unit is not None or result_interpretation is not None:
                raise Refusal(
                    "validation_error",
                    "result_value, result_unit and result_interpretation are forbidden for report_action VOID; "
                    "the VOID version repeats the current result",
                    "result_value",
                )
            return self._export_void(lab_report_id)
        except Refusal as refusal:
            return refusal.as_response()

    def _export_new(
        self,
        sample_order_id,
        sample_order_version,
        analysis_id,
        result_value,
        result_unit,
        result_interpretation,
    ) -> dict:
        so_id = _need_str(sample_order_id, "sample_order_id")
        order_version = _need_int(sample_order_version, "sample_order_version", minimum=1)
        an_id = _need_str(analysis_id, "analysis_id")

        order = self._find_order(so_id, order_version)
        if order is None:
            raise Refusal(
                "not_found",
                f"sample order {so_id} version {order_version} has not been imported",
                "sample_order_version",
            )
        current = self._current_order(so_id)
        current_version = current.version if current is not None else None
        if current is None or current.version != order_version:
            raise Refusal(
                "precondition_failed",
                f"a new lab report requires the current ISSUED sample-order version for {so_id}; "
                f"current version is {current_version}",
                "sample_order_version",
            )
        if current.status != "ISSUED":
            raise Refusal(
                "precondition_failed",
                f"sample order {so_id} version {order_version} has status {current.status}; "
                f"a new lab report requires an ISSUED version",
                "sample_order_version",
            )

        analysis = self.config.analyses.get(an_id)
        if analysis is None:
            raise Refusal("not_found", f"analysis {an_id} does not exist", "analysis_id")
        if analysis.status != "COMPLETE":
            raise Refusal(
                "precondition_failed",
                f"analysis {an_id} has status {analysis.status}; only COMPLETE bench evidence can be reported",
                "analysis_id",
            )
        accession = self.config.accessions.get(analysis.accession_id)
        if accession is None:
            raise Refusal(
                "not_found",
                f"accession {analysis.accession_id} supporting analysis {an_id} does not exist",
                "analysis_id",
            )
        if accession.status != "ACTIVE":
            raise Refusal(
                "precondition_failed",
                f"accession {accession.accession_id} has status {accession.status}; "
                f"a new lab report requires an ACTIVE accession",
                "analysis_id",
            )
        if accession.sample_order_id != so_id:
            raise Refusal(
                "precondition_failed",
                f"accession {accession.accession_id} supports sample order {accession.sample_order_id}, "
                f"not {so_id}; re-accession the sample against this order",
                "sample_order_id",
            )
        snapshot = (
            accession.project_id,
            accession.site_id,
            accession.material_type,
            accession.collected_at,
        )
        latest = (current.project_id, current.site_id, current.material_type, current.collected_at)
        if snapshot != latest:
            raise Refusal(
                "precondition_failed",
                f"accession {accession.accession_id} snapshot (project_id={accession.project_id!r}, "
                f"site_id={accession.site_id!r}, material_type={accession.material_type!r}, "
                f"collected_at={accession.collected_at!r}) does not match sample order {so_id} version "
                f"{order_version} (project_id={current.project_id!r}, site_id={current.site_id!r}, "
                f"material_type={current.material_type!r}, collected_at={current.collected_at!r})",
                "analysis_id",
            )
        if analysis.analysis_type not in current.analyses_requested:
            raise Refusal(
                "precondition_failed",
                f"analysis_type {analysis.analysis_type} is not requested by sample order {so_id} version "
                f"{order_version} (requested: {', '.join(current.analyses_requested)})",
                "analysis_id",
            )

        value, unit, interpretation = _result_fields(
            result_value,
            result_unit,
            result_interpretation,
            analysis.analysis_type,
        )

        for report_id in self._report_ids():
            held = self._current_report(report_id)
            if held is None or held.status == "VOID":
                continue
            if held.source_analysis_id == an_id:
                raise Refusal(
                    "precondition_failed",
                    f"a non-VOID lab report already covers analysis {an_id}: report {report_id} version "
                    f"{held.version} ({held.status}); correct or void it instead of issuing a new report",
                    "analysis_id",
                )

        new_id = _next_identifier(
            [row.lab_report_id for row in self.config.lab_reports.values()],
            REPORT_PREFIX,
        )
        record = LabReportVersion(
            row_key=f"{new_id}@v1",
            lab_report_id=new_id,
            sample_order_id=so_id,
            sample_order_version=order_version,
            project_id=current.project_id,
            site_id=current.site_id,
            material_type=current.material_type,
            analysis_type=analysis.analysis_type,
            result_value=value,
            result_unit=unit,
            result_interpretation=interpretation,
            version=1,
            status="FINAL",
            source_analysis_id=an_id,
        )
        self.config.lab_reports[record.row_key] = record
        return _report_wire(record)

    def _export_correct(
        self,
        lab_report_id,
        result_value,
        result_unit,
        result_interpretation,
    ) -> dict:
        report_id = _need_str(lab_report_id, "lab_report_id")
        current = self._current_report(report_id)
        if current is None:
            raise Refusal("not_found", f"lab report {report_id} has not been exported", "lab_report_id")
        if current.status == "VOID":
            raise Refusal(
                "precondition_failed",
                f"lab report {report_id} version {current.version} is VOID and terminal; "
                f"no later version is accepted",
                "lab_report_id",
            )
        analysis = self.config.analyses.get(current.source_analysis_id)
        if analysis is None:
            raise Refusal(
                "not_found",
                f"source analysis {current.source_analysis_id} of lab report {report_id} does not exist",
                "lab_report_id",
            )
        if analysis.status == "VOID":
            raise Refusal(
                "precondition_failed",
                f"source analysis {analysis.analysis_id} of lab report {report_id} is VOID; "
                f"void the report and bind a new analysis instead of correcting it",
                "lab_report_id",
            )
        accession = self.config.accessions.get(analysis.accession_id)
        if accession is not None and accession.status == "VOID":
            raise Refusal(
                "precondition_failed",
                f"accession {accession.accession_id} supporting lab report {report_id} is VOID; "
                f"void the report instead of correcting it",
                "lab_report_id",
            )

        value, unit, interpretation = _result_fields(
            result_value,
            result_unit,
            result_interpretation,
            current.analysis_type,
        )
        next_version = max(row.version for row in self._report_versions(report_id)) + 1
        record = LabReportVersion(
            row_key=f"{report_id}@v{next_version}",
            lab_report_id=report_id,
            sample_order_id=current.sample_order_id,
            sample_order_version=current.sample_order_version,
            project_id=current.project_id,
            site_id=current.site_id,
            material_type=current.material_type,
            analysis_type=current.analysis_type,
            result_value=value,
            result_unit=unit,
            result_interpretation=interpretation,
            version=next_version,
            status="CORRECTED",
            source_analysis_id=current.source_analysis_id,
        )
        self.config.lab_reports[record.row_key] = record
        return _report_wire(record)

    def _export_void(self, lab_report_id) -> dict:
        report_id = _need_str(lab_report_id, "lab_report_id")
        current = self._current_report(report_id)
        if current is None:
            raise Refusal("not_found", f"lab report {report_id} has not been exported", "lab_report_id")
        if current.status == "VOID":
            raise Refusal(
                "precondition_failed",
                f"lab report {report_id} version {current.version} is already VOID and terminal",
                "lab_report_id",
            )
        next_version = max(row.version for row in self._report_versions(report_id)) + 1
        record = LabReportVersion(
            row_key=f"{report_id}@v{next_version}",
            lab_report_id=report_id,
            sample_order_id=current.sample_order_id,
            sample_order_version=current.sample_order_version,
            project_id=current.project_id,
            site_id=current.site_id,
            material_type=current.material_type,
            analysis_type=current.analysis_type,
            result_value=current.result_value,
            result_unit=current.result_unit,
            result_interpretation=current.result_interpretation,
            version=next_version,
            status="VOID",
            source_analysis_id=current.source_analysis_id,
        )
        self.config.lab_reports[record.row_key] = record
        return _report_wire(record)

    @tool
    def list_lab_reports(
        self,
        lab_report_id: Optional[str] = None,
        sample_order_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[ReportStatus] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List exported LabReport versions, including corrected and voided history.

        Every version stays readable; currentness is the highest version for a
        lab_report_id.

        Args:
            lab_report_id: Optional exact lab-report identifier filter.
            sample_order_id: Optional exact sample-order identifier filter.
            version: Optional exact lab-report version filter.
            status: Optional filter: FINAL, CORRECTED or VOID.
            current_only: When true, keep only the highest version of each lab_report_id;
                combined with version it returns that version only if it is current.
            limit: Page size from 1 through 200; defaults to 50.
            offset: Number of rows to skip, >= 0; defaults to 0.

        Returns:
            Object with items (wire LabReport objects with all twelve wire keys, ordered
            by lab_report_id then version ascending), total, limit and offset.
        """
        try:
            if lab_report_id is not None:
                lab_report_id = _need_str(lab_report_id, "lab_report_id")
            if sample_order_id is not None:
                sample_order_id = _need_str(sample_order_id, "sample_order_id")
            if version is not None:
                version = _need_int(version, "version", minimum=1)
            if status is not None:
                status = _need_enum(status, REPORT_STATUSES, "status")
            if current_only is None:
                current_only = False
            if not isinstance(current_only, bool):
                raise Refusal("validation_error", "current_only must be a boolean", "current_only")
            page_limit, page_offset = _need_page(limit, offset)

            current = self._current_report_versions()
            selected = []
            for key in sorted(self.config.lab_reports):
                row = self.config.lab_reports[key]
                if current_only and current.get(row.lab_report_id) != row.version:
                    continue
                if lab_report_id is not None and row.lab_report_id != lab_report_id:
                    continue
                if sample_order_id is not None and row.sample_order_id != sample_order_id:
                    continue
                if version is not None and row.version != version:
                    continue
                if status is not None and row.status != status:
                    continue
                selected.append(row)
            selected.sort(key=lambda row: (row.lab_report_id, row.version))
            page = selected[page_offset:page_offset + page_limit]
            return {
                "items": [_report_wire(row) for row in page],
                "total": len(selected),
                "limit": page_limit,
                "offset": page_offset,
            }
        except Refusal as refusal:
            return refusal.as_response()

    @tool
    def list_reference_rows(
        self,
        kind: Optional[ReferenceKind] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List stable project, site, facility, material and analysis lookup rows.

        These rows ship with the lab and are never created or modified by imports, so
        a new wire project_id or site_id is preserved without being added here.

        Args:
            kind: Optional filter: PROJECT, SITE, FACILITY, MATERIAL_TYPE or ANALYSIS_TYPE.
            limit: Page size from 1 through 200; defaults to 50.
            offset: Number of rows to skip, >= 0; defaults to 0.

        Returns:
            Object with items (reference_id, display_name, kind, wire_value, ordered by
            reference_id ascending), total, limit and offset.
        """
        try:
            if kind is not None:
                kind = _need_enum(kind, REFERENCE_KINDS, "kind")
            page_limit, page_offset = _need_page(limit, offset)

            selected = []
            for key in sorted(self.config.reference_rows):
                row = self.config.reference_rows[key]
                if kind is not None and row.kind != kind:
                    continue
                selected.append(row)
            selected.sort(key=lambda row: row.reference_id)
            page = selected[page_offset:page_offset + page_limit]
            return {
                "items": [_reference_wire(row) for row in page],
                "total": len(selected),
                "limit": page_limit,
                "offset": page_offset,
            }
        except Refusal as refusal:
            return refusal.as_response()


# --------------------------------------------------------------------------- #
# Runtime clock hook
# --------------------------------------------------------------------------- #

def advance(state: dict, new_time: str) -> dict:
    """Stamp the runtime-owned clock with a new timezone-aware instant.

    The lab has no time-driven domain transition: order currentness changes only on
    import and reports change only on export. This hook therefore records the new
    instant and touches nothing else.

    Args:
        state: Raw main-model state dictionary supplied by the runtime.
        new_time: New timezone-aware ISO 8601 instant.

    Returns:
        The same state dictionary with current_time set to new_time.
    """
    _parse_instant(_need_str(new_time, "current_time"))
    state["current_time"] = new_time
    return state


# --------------------------------------------------------------------------- #
# Authoring policy and validation
# --------------------------------------------------------------------------- #

AUTHORING_POLICY = {
    "seed": [
        "/sample_orders",
        "/accessions",
        "/analyses",
        "/lab_reports",
    ],
    "advance": [
        "/sample_orders",
    ],
    "protected": [
        "/sample_orders/*/row_key",
        "/sample_orders/*/sample_order_id",
        "/sample_orders/*/project_id",
        "/sample_orders/*/site_id",
        "/sample_orders/*/material_type",
        "/sample_orders/*/collected_at",
        "/sample_orders/*/analyses_requested",
        "/sample_orders/*/version",
        "/sample_orders/*/status",
        "/lab_reports/*/row_key",
        "/lab_reports/*/lab_report_id",
        "/lab_reports/*/sample_order_id",
        "/lab_reports/*/sample_order_version",
        "/lab_reports/*/project_id",
        "/lab_reports/*/site_id",
        "/lab_reports/*/material_type",
        "/lab_reports/*/analysis_type",
        "/lab_reports/*/version",
        "/lab_reports/*/status",
        "/lab_reports/*/source_analysis_id",
    ],
    "collections": {
        "/sample_orders": {"key": "row_key"},
        "/accessions": {"key": "accession_id"},
        "/analyses": {"key": "analysis_id"},
        "/lab_reports": {"key": "row_key"},
        "/reference_rows": {"key": "reference_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the lab's domain links and derived copies on an authored state.

    Raises ValueError naming the offending record, field and accepted values when a
    link or copy is broken. Does not mutate its inputs.
    """
    orders = after.get("sample_orders") or {}
    accessions = after.get("accessions") or {}
    analyses = after.get("analyses") or {}
    reports = after.get("lab_reports") or {}

    order_index: Dict[Tuple[str, int], dict] = {}
    for key in sorted(orders, key=str):
        row = orders[key]
        if not isinstance(row, dict):
            raise ValueError(f"sample_orders[{key}] must be an object with the SampleOrder fields")
        if row.get("row_key") != key:
            raise ValueError(
                f"sample_orders[{key}].row_key must equal its collection key {key!r}; accepted value {key!r}"
            )
        identity = (row.get("sample_order_id"), row.get("version"))
        if identity in order_index:
            raise ValueError(
                f"sample_orders[{key}] repeats sample_order_id {identity[0]!r} version {identity[1]!r} "
                f"already stored under {order_index[identity].get('row_key')!r}; each sample-order version is stored once"
            )
        order_index[identity] = row

    order_labels = (
        ", ".join(f"{so_id}@v{version}" for so_id, version in sorted(order_index, key=lambda i: (str(i[0]), i[1])))
        or "none imported"
    )

    for key in sorted(accessions, key=str):
        row = accessions[key]
        if not isinstance(row, dict):
            raise ValueError(f"accessions[{key}] must be an object with the SampleAccession fields")
        if row.get("accession_id") != key:
            raise ValueError(
                f"accessions[{key}].accession_id must equal its collection key {key!r}; accepted value {key!r}"
            )
        identity = (row.get("sample_order_id"), row.get("sample_order_version"))
        if identity not in order_index:
            raise ValueError(
                f"accessions[{key}].sample_order_version refers to sample order {identity[0]!r} version "
                f"{identity[1]!r} that is not held; accepted bound versions: {order_labels}"
            )

    accession_labels = ", ".join(sorted(accessions, key=str)) or "none"

    for key in sorted(analyses, key=str):
        row = analyses[key]
        if not isinstance(row, dict):
            raise ValueError(f"analyses[{key}] must be an object with the AnalysisRecord fields")
        if row.get("analysis_id") != key:
            raise ValueError(
                f"analyses[{key}].analysis_id must equal its collection key {key!r}; accepted value {key!r}"
            )
        accession_id = row.get("accession_id")
        if accession_id not in accessions:
            raise ValueError(
                f"analyses[{key}].accession_id {accession_id!r} is not a stored accession; "
                f"accepted values: {accession_labels}"
            )

    report_index: Dict[Tuple[str, int], dict] = {}
    for key in sorted(reports, key=str):
        row = reports[key]
        if not isinstance(row, dict):
            raise ValueError(f"lab_reports[{key}] must be an object with the LabReport fields")
        if row.get("row_key") != key:
            raise ValueError(
                f"lab_reports[{key}].row_key must equal its collection key {key!r}; accepted value {key!r}"
            )
        identity = (row.get("lab_report_id"), row.get("version"))
        if identity in report_index:
            raise ValueError(
                f"lab_reports[{key}] repeats lab_report_id {identity[0]!r} version {identity[1]!r} already stored "
                f"under {report_index[identity].get('row_key')!r}; each lab-report version is stored once"
            )
        report_index[identity] = row

        order = order_index.get((row.get("sample_order_id"), row.get("sample_order_version")))
        if order is None:
            raise ValueError(
                f"lab_reports[{key}].sample_order_version binds sample order {row.get('sample_order_id')!r} version "
                f"{row.get('sample_order_version')!r} that is not held; accepted bound versions: {order_labels}"
            )
        for field in ("project_id", "site_id", "material_type"):
            if row.get(field) != order.get(field):
                raise ValueError(
                    f"lab_reports[{key}].{field} must copy sample order {order.get('sample_order_id')!r} version "
                    f"{order.get('version')!r} value {order.get(field)!r}; got {row.get(field)!r}"
                )
        analysis = analyses.get(row.get("source_analysis_id"))
        if analysis is None:
            raise ValueError(
                f"lab_reports[{key}].source_analysis_id {row.get('source_analysis_id')!r} is not a stored analysis; "
                f"accepted values: {', '.join(sorted(analyses, key=str)) or 'none'}"
            )
        if analysis.get("analysis_type") != row.get("analysis_type"):
            raise ValueError(
                f"lab_reports[{key}].analysis_type must copy analysis {analysis.get('analysis_id')!r} value "
                f"{analysis.get('analysis_type')!r}; got {row.get('analysis_type')!r}"
            )

    versions_by_report: Dict[str, List[int]] = {}
    for row in reports.values():
        if not isinstance(row, dict):
            continue
        version = row.get("version")
        if isinstance(version, int):
            versions_by_report.setdefault(str(row.get("lab_report_id")), []).append(version)
    for report_id in sorted(versions_by_report):
        versions = sorted(versions_by_report[report_id])
        void_versions = [
            row.get("version")
            for row in reports.values()
            if isinstance(row, dict)
            and str(row.get("lab_report_id")) == report_id
            and row.get("status") == "VOID"
            and isinstance(row.get("version"), int)
        ]
        if void_versions and versions[-1] > min(void_versions):
            raise ValueError(
                f"lab_reports for {report_id!r} hold version {versions[-1]} after VOID version "
                f"{min(void_versions)}; a VOID version is terminal for its lab_report_id"
            )


TOOL_CLASS = AppalachianArchaeometryLab
