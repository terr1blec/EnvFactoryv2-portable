"""CornBelt Laboratory's sample desk on the Piatt County corn corridor.

One signed-in laboratory manager imports Argenta Elevator's versioned sample orders,
accessions the named sample, records aflatoxin, vomitoxin and protein evidence with a
validated method and instrument, and exports one versioned FINAL, CORRECTED or VOID
lab result per ordered analyte.  The lab never grades, weighs, releases or settles.
"""

import math
import re
from datetime import datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

ANALYTE_CODES = ("AFLATOXIN_PPB", "VOMITOXIN_PPM", "PROTEIN_PCT")
METHOD_CODES = ("HPLC", "ELISA", "NIR")
CONDITION_CODES = (
    "ACCEPTABLE",
    "INSUFFICIENT_SAMPLE",
    "BROKEN_CONTAINER",
    "TEMPERATURE_EXCURSION",
    "IDENTITY_MISMATCH",
    "OTHER",
)

_ACCESSION_ID_RE = re.compile(r"^LACC-2026-(\d{4})$")
_MEASUREMENT_ID_RE = re.compile(r"^MSR-2026-(\d{5})$")
_RESULT_ID_RE = re.compile(r"^LAB-2026-(\d{4})$")


# --------------------------------------------------------------------------------------
# errors and small pure helpers
# --------------------------------------------------------------------------------------
class ToolError(Exception):
    """A refused request that must leave the stored state untouched."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def to_response(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"error": error}


def _require_str(value, field: str) -> str:
    if not isinstance(value, str) or not value:
        raise ToolError("INVALID_ARGUMENT", f"{field} must be a non-empty string.", field)
    return value


def _choice(value, field: str, allowed) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise ToolError("INVALID_ARGUMENT", f"{field} is not a supported value.", field)
    return value


def _positive_version(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ToolError("INVALID_ARGUMENT", f"{field} must be an integer of 1 or greater.", field)
    return value


def _number(value, field: str, upper: Optional[float] = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ToolError("INVALID_ARGUMENT", f"{field} must be a JSON number.", field)
    number = float(value)
    if not math.isfinite(number):
        raise ToolError("INVALID_ARGUMENT", f"{field} must be a finite number.", field)
    if number < 0:
        raise ToolError("INVALID_ARGUMENT", f"{field} must be zero or greater.", field)
    if upper is not None and number > upper:
        raise ToolError("INVALID_ARGUMENT", f"{field} must not be greater than {upper:g}.", field)
    return number


def _parse_instant(value, field: str) -> datetime:
    if not isinstance(value, str) or not value:
        raise ToolError(
            "INVALID_ARGUMENT",
            f"{field} must be a timezone-aware ISO 8601 instant string.",
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ToolError(
            "INVALID_ARGUMENT",
            f"{field} is not a valid ISO 8601 instant.",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ToolError(
            "INVALID_ARGUMENT",
            f"{field} must carry a timezone offset, for example 2026-10-06T16:10:00Z.",
            field,
        )
    return parsed


def _z(instant: datetime) -> str:
    return instant.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _next_serial(taken: List[str], pattern, prefix: str, width: int) -> str:
    taken_set = set(taken)
    highest = 0
    for ident in taken_set:
        match = pattern.match(ident)
        if match:
            highest = max(highest, int(match.group(1)))
    number = highest + 1
    while True:
        candidate = prefix + str(number).zfill(width)
        if candidate not in taken_set:
            return candidate
        number += 1


def _order_key(sample_order_id: str, version: int) -> str:
    return f"{sample_order_id}@{version}"


def _result_key(result_id: str, version: int) -> str:
    return f"{result_id}@{version}"


# --------------------------------------------------------------------------------------
# database schema
# --------------------------------------------------------------------------------------
class ReferenceAnalyte(BaseModel):
    """One shipped catalogue row fixing an analyte's unit, validated methods and instruments."""

    analyte_code: Literal["AFLATOXIN_PPB", "VOMITOXIN_PPM", "PROTEIN_PCT"] = Field(
        description="Analyte code from the closed wire vocabulary."
    )
    name: str = Field(description="Human readable analyte name.")
    unit: Literal["ppb", "ppm", "%"] = Field(
        description="The one unit this analyte must always carry."
    )
    validated_methods: List[Literal["HPLC", "ELISA", "NIR"]] = Field(
        description="Methods the lab has validated for this analyte."
    )
    instrument_ids: List[str] = Field(
        description="Instrument tags the lab may record for this analyte."
    )
    note: str = Field(description="Reference context only; the lab makes no acceptance decision.")


class SampleOrder(BaseModel):
    """One received version of the elevator's analysis order, stored verbatim."""

    sample_order_id: str = Field(description="Elevator-minted order id, echoed verbatim.")
    sample_order_version: int = Field(ge=1, description="Producer version number, 1 or higher.")
    lot_id: str = Field(description="Elevator-minted lot id, echoed verbatim.")
    sample_id: str = Field(description="Elevator-minted sample id, echoed verbatim.")
    commodity: Literal["YELLOW_CORN"] = Field(description="Commodity code, always YELLOW_CORN.")
    analyses: List[Literal["AFLATOXIN_PPB", "VOMITOXIN_PPM", "PROTEIN_PCT"]] = Field(
        min_length=1, description="Ordered analytes, duplicate free."
    )
    sampled_at: str = Field(description="Elevator sampling instant, timezone-aware ISO 8601.")
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(description="Producer status of this version.")
    predecessor_sample_order_version: Optional[int] = Field(
        default=None,
        description="Producer's prior version; null only on version 1.",
    )
    received_at: str = Field(description="Local import instant.")
    is_current: bool = Field(
        default=True, description="True for the highest received version of this order id."
    )
    chain_gap: bool = Field(
        default=False,
        description="True when the named predecessor version was never imported.",
    )


class SampleAccession(BaseModel):
    """The lab's record that the physical sample was received and accepted or rejected."""

    accession_id: str = Field(description="Lab-minted accession id, LACC-2026-####.")
    sample_order_id: str = Field(description="Order this accession belongs to.")
    sample_order_version: int = Field(ge=1, description="Order version current at accession.")
    lot_id: str = Field(description="Lot id copied verbatim from that order version.")
    sample_id: str = Field(description="Sample id copied verbatim from that order version.")
    commodity: Literal["YELLOW_CORN"] = Field(description="Commodity copied from the order.")
    received_at: str = Field(description="Local sample receipt instant.")
    condition: Literal[
        "ACCEPTABLE",
        "INSUFFICIENT_SAMPLE",
        "BROKEN_CONTAINER",
        "TEMPERATURE_EXCURSION",
        "IDENTITY_MISMATCH",
        "OTHER",
    ] = Field(description="Physical condition code observed at receipt.")
    status: Literal["ACCESSIONED", "REJECTED", "VOID"] = Field(
        description="Only an ACCESSIONED sample can be measured."
    )
    rejection_reason: Optional[str] = Field(
        default=None, description="Condition code that caused rejection, otherwise null."
    )
    void_reason: Optional[str] = Field(
        default=None, description="Manager reason recorded when the accession was voided."
    )


class Measurement(BaseModel):
    """Raw analytical evidence for one analyte on one accession."""

    measurement_id: str = Field(description="Lab-minted measurement id, MSR-2026-#####.")
    accession_id: str = Field(description="Accession the sample belongs to.")
    analyte: Literal["AFLATOXIN_PPB", "VOMITOXIN_PPM", "PROTEIN_PCT"] = Field(
        description="Analyte code measured."
    )
    method: Literal["HPLC", "ELISA", "NIR"] = Field(description="Method used for the measurement.")
    value: float = Field(description="Measured value, stored as supplied with no rounding.")
    unit: Literal["ppb", "ppm", "%"] = Field(description="Unit fixed by the analyte.")
    instrument_id: str = Field(description="Instrument tag used for the run.")
    measured_at: str = Field(description="Local measurement instant.")
    status: Literal["RECORDED", "VOID"] = Field(description="Only a RECORDED run can feed a draft.")
    void_reason: Optional[str] = Field(
        default=None,
        description="SUPERSEDED, ACCESSION_VOID or the manager's reason, otherwise null.",
    )
    superseded_by_measurement_id: Optional[str] = Field(
        default=None, description="The re-run measurement that replaced this one, or null."
    )


class LabResult(BaseModel):
    """One version of the exported lab result, or an unsent draft of one."""

    result_id: str = Field(description="Lab-minted result id, LAB-2026-####; one chain per analyte.")
    result_version: int = Field(ge=1, description="Version within the result chain.")
    sample_order_id: str = Field(description="Wire value copied from the measurement's order.")
    sample_order_version: int = Field(
        ge=1, description="Local record of the order version relied on; not a wire field."
    )
    sample_id: str = Field(description="Wire value copied from the order.")
    lot_id: str = Field(description="Wire value copied from the order.")
    analyte: Literal["AFLATOXIN_PPB", "VOMITOXIN_PPM", "PROTEIN_PCT"] = Field(
        description="Analyte code, immutable across versions."
    )
    value: float = Field(description="Reported numeric value, no rounding or unit conversion.")
    unit: Literal["ppb", "ppm", "%"] = Field(description="Unit matching the analyte.")
    method: Literal["HPLC", "ELISA", "NIR"] = Field(description="Method reported for the value.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(
        description="Wire status of this version; VOID is terminal for the result id."
    )
    predecessor_result_version: Optional[int] = Field(
        default=None, description="Null on version 1; the exported version this one supersedes."
    )
    reported_at: Optional[str] = Field(
        default=None, description="Export instant in UTC Z form; null while a draft."
    )
    export_state: Literal["DRAFT", "EXPORTED"] = Field(
        description="Only EXPORTED versions exist on the wire."
    )
    is_current: bool = Field(description="True for the highest version of the chain.")
    accession_id: str = Field(description="Accession whose sample was analysed.")
    measurement_id: str = Field(description="Measurement the first version copied its value from.")
    correction_reason: Optional[str] = Field(
        default=None, description="Manager reason on a CORRECTED or VOID version, otherwise null."
    )


def _default_reference_analytes() -> Dict[str, ReferenceAnalyte]:
    rows = [
        ReferenceAnalyte(
            analyte_code="AFLATOXIN_PPB",
            name="Total aflatoxins",
            unit="ppb",
            validated_methods=["HPLC", "ELISA"],
            instrument_ids=["HPLC-01", "ELISA-01"],
            note=(
                "FDA action level for total aflatoxins in corn for human food is 20 ppb; "
                "the lab reports the analyte and makes no acceptance decision."
            ),
        ),
        ReferenceAnalyte(
            analyte_code="VOMITOXIN_PPM",
            name="Deoxynivalenol (DON)",
            unit="ppm",
            validated_methods=["HPLC", "ELISA"],
            instrument_ids=["HPLC-01", "ELISA-01"],
            note="No corn DON limit is shared in the corridor; the lab reports the measured value only.",
        ),
        ReferenceAnalyte(
            analyte_code="PROTEIN_PCT",
            name="Crude protein (N x 6.25)",
            unit="%",
            validated_methods=["NIR"],
            instrument_ids=["NIR-01"],
            note=(
                "NIR is a secondary method calibrated against a primary combustion method; "
                "the wire carries no moisture or dry-matter basis field."
            ),
        ),
    ]
    return {row.analyte_code: row for row in rows}


class CornBeltLabModel(BaseModel):
    """Complete CornBelt Laboratory state."""

    current_time: str = Field(
        default="2026-10-05T13:00:00+00:00",
        description="Laboratory clock, timezone-aware ISO 8601; runtime owned.",
    )
    reference_analytes: Dict[str, ReferenceAnalyte] = Field(
        default_factory=_default_reference_analytes,
        description="Analyte catalogue shipped with the lab, keyed by analyte code.",
    )
    sample_orders: Dict[str, SampleOrder] = Field(
        default_factory=dict,
        description="Every received sample order version, keyed by '<id>@<version>'.",
    )
    accessions: Dict[str, SampleAccession] = Field(
        default_factory=dict, description="Sample accessions keyed by accession id."
    )
    measurements: Dict[str, Measurement] = Field(
        default_factory=dict, description="Measurements keyed by measurement id."
    )
    lab_results: Dict[str, LabResult] = Field(
        default_factory=dict,
        description="Every result version, drafted or exported, keyed by '<result id>@<version>'.",
    )


AUTHORING_POLICY = {
    "seed": ["/reference_analytes"],
    "advance": [],
    "protected": ["/sample_orders", "/accessions", "/measurements", "/lab_results"],
    "collections": {
        "/accessions": {"key": "accession_id"},
        "/measurements": {"key": "measurement_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject an authoring change that would break the lab's links, evidence or history."""
    orders = after.get("sample_orders") or {}
    accessions = after.get("accessions") or {}
    measurements = after.get("measurements") or {}
    results = after.get("lab_results") or {}
    refs = after.get("reference_analytes") or {}

    order_ids = {row.get("sample_order_id") for row in orders.values()}

    for key in sorted(accessions):
        acc = accessions[key]
        label = f"accession {acc.get('accession_id')}"
        if acc.get("sample_order_id") not in order_ids:
            raise ValueError(
                f"{label}: sample_order_id {acc.get('sample_order_id')} has no received sample order "
                "version; import that order before the accession exists."
            )
        own = [
            row
            for row in orders.values()
            if row.get("sample_order_id") == acc.get("sample_order_id")
            and row.get("sample_order_version") == acc.get("sample_order_version")
        ]
        if not own:
            raise ValueError(
                f"{label}: sample_order_version {acc.get('sample_order_version')} of "
                f"{acc.get('sample_order_id')} has not been imported; the accession copies the "
                "identity of the version it was accessioned under."
            )
        if (acc.get("sample_id"), acc.get("lot_id")) != (
            own[0].get("sample_id"),
            own[0].get("lot_id"),
        ):
            raise ValueError(
                f"{label}: sample_id/lot_id must be {own[0].get('sample_id')}/"
                f"{own[0].get('lot_id')} copied from sample order version "
                f"{acc.get('sample_order_version')}; a later order version carrying a different "
                "identity keeps its own accession."
            )

    for key in sorted(measurements):
        row = measurements[key]
        label = f"measurement {row.get('measurement_id')}"
        if row.get("accession_id") not in accessions:
            raise ValueError(
                f"{label}: accession_id {row.get('accession_id')} does not exist."
            )
        reference = refs.get(row.get("analyte"))
        if reference is None:
            raise ValueError(
                f"{label}: analyte {row.get('analyte')} has no reference catalogue row."
            )
        if row.get("unit") != reference.get("unit"):
            raise ValueError(
                f"{label}: unit must be {reference.get('unit')} for {row.get('analyte')}, "
                f"not {row.get('unit')}."
            )
        if row.get("method") not in (reference.get("validated_methods") or []):
            raise ValueError(
                f"{label}: method must be one of {reference.get('validated_methods')} for "
                f"{row.get('analyte')}, not {row.get('method')}."
            )

    for key in sorted(results):
        row = results[key]
        label = f"lab result {row.get('result_id')} version {row.get('result_version')}"
        if row.get("accession_id") not in accessions:
            raise ValueError(
                f"{label}: accession_id {row.get('accession_id')} does not exist."
            )
        if row.get("sample_order_id") not in order_ids:
            raise ValueError(
                f"{label}: sample_order_id {row.get('sample_order_id')} has no received sample "
                "order version."
            )
        if row.get("measurement_id") not in measurements:
            raise ValueError(
                f"{label}: measurement_id {row.get('measurement_id')} does not exist."
            )
        reference = refs.get(row.get("analyte"))
        if reference is None or row.get("unit") != reference.get("unit"):
            raise ValueError(
                f"{label}: unit must match the reference catalogue unit for analyte "
                f"{row.get('analyte')}."
            )
        if row.get("status") in ("CORRECTED", "VOID"):
            predecessor = row.get("predecessor_result_version")
            if predecessor is None:
                raise ValueError(
                    f"{label}: a {row.get('status')} version must name its "
                    "predecessor_result_version."
                )
            if _result_key(row.get("result_id"), predecessor) not in results:
                raise ValueError(
                    f"{label}: predecessor_result_version {predecessor} is not stored; export the "
                    "prior version before a correction or void version exists."
                )

    if mode == "seed":
        for key, row in (before.get("lab_results") or {}).items():
            if row.get("export_state") == "EXPORTED" and results.get(key) != row:
                raise ValueError(
                    f"lab result {row.get('result_id')} version {row.get('result_version')} is "
                    "exported committed history and cannot be rewritten."
                )


# --------------------------------------------------------------------------------------
# environment
# --------------------------------------------------------------------------------------
class CornBeltLab:
    """CornBelt Laboratory's sample desk: sample orders in, versioned analyte results out."""

    def __init__(self, config: dict):
        self.config = CornBeltLabModel(**config)

    # ---------------------------------------------------------------- internal helpers
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _commit(self, candidate: CornBeltLabModel) -> None:
        try:
            validated = CornBeltLabModel.model_validate(candidate.model_dump())
        except ValidationError as exc:
            raise ToolError(
                "INVALID_STATE",
                "The requested change would leave the laboratory records inconsistent.",
                None,
            ) from exc
        self.config = validated

    @staticmethod
    def _order_rows(table: Dict[str, SampleOrder], sample_order_id: str) -> List[SampleOrder]:
        rows = [row for row in table.values() if row.sample_order_id == sample_order_id]
        rows.sort(key=lambda row: row.sample_order_version)
        return rows

    def _current_order(
        self, table: Dict[str, SampleOrder], sample_order_id: str
    ) -> Optional[SampleOrder]:
        rows = self._order_rows(table, sample_order_id)
        if not rows:
            return None
        return rows[-1]

    def _refresh_order_flags(self, table: Dict[str, SampleOrder], sample_order_id: str) -> None:
        rows = self._order_rows(table, sample_order_id)
        if not rows:
            return
        top = rows[-1].sample_order_version
        present = {row.sample_order_version for row in rows}
        for row in rows:
            row.is_current = row.sample_order_version == top
            row.chain_gap = (
                row.sample_order_version > 1
                and row.predecessor_sample_order_version not in present
            )

    @staticmethod
    def _result_rows(table: Dict[str, LabResult], result_id: str) -> List[LabResult]:
        rows = [row for row in table.values() if row.result_id == result_id]
        rows.sort(key=lambda row: row.result_version)
        return rows

    def _refresh_result_flags(self, table: Dict[str, LabResult], result_id: str) -> None:
        rows = self._result_rows(table, result_id)
        if not rows:
            return
        top = rows[-1].result_version
        for row in rows:
            row.is_current = row.result_version == top

    @staticmethod
    def _chain_currents(
        table: Dict[str, LabResult],
        sample_order_id: Optional[str] = None,
        analyte: Optional[str] = None,
    ) -> List[LabResult]:
        chains: Dict[str, LabResult] = {}
        for row in table.values():
            if sample_order_id is not None and row.sample_order_id != sample_order_id:
                continue
            if analyte is not None and row.analyte != analyte:
                continue
            previous = chains.get(row.result_id)
            if previous is None or row.result_version > previous.result_version:
                chains[row.result_id] = row
        return [chains[key] for key in sorted(chains)]

    @classmethod
    def _exported_head(cls, table: Dict[str, LabResult], result_id: str) -> Optional[LabResult]:
        """Highest EXPORTED version of a chain, ignoring any pending unexported draft."""
        exported = [
            row for row in cls._result_rows(table, result_id) if row.export_state == "EXPORTED"
        ]
        if not exported:
            return None
        return exported[-1]

    def _open_exported_chains_for_measurement(
        self, table: Dict[str, LabResult], measurement_id: str
    ) -> List[LabResult]:
        """Result chains fed by this measurement that still publish a non-VOID version.

        The judgement uses each chain's highest EXPORTED version, so a pending unexported
        CORRECTED or VOID draft never unlocks a write on the evidence it was prepared against;
        only an exported VOID version (or no exported version at all) lets a re-run, a
        measurement void or an accession void proceed.
        """
        blocked: List[LabResult] = []
        chain_ids = sorted(
            {row.result_id for row in table.values() if row.measurement_id == measurement_id}
        )
        for result_id in chain_ids:
            published = self._exported_head(table, result_id)
            if published is not None and published.status != "VOID":
                blocked.append(published)
        return blocked

    def _remove_drafts_for_measurement(
        self, candidate: CornBeltLabModel, measurement_id: str
    ) -> List[str]:
        keys = sorted(
            key
            for key, row in candidate.lab_results.items()
            if row.measurement_id == measurement_id and row.export_state == "DRAFT"
        )
        removed: List[str] = []
        chains: List[str] = []
        for key in keys:
            row = candidate.lab_results[key]
            removed.append(row.result_id)
            if row.result_id not in chains:
                chains.append(row.result_id)
            del candidate.lab_results[key]
        for result_id in chains:
            self._refresh_result_flags(candidate.lab_results, result_id)
        return sorted(removed)

    # ------------------------------------------------------------------------ views
    @staticmethod
    def _order_row(row: SampleOrder) -> dict:
        return {
            "sample_order_id": row.sample_order_id,
            "sample_order_version": row.sample_order_version,
            "lot_id": row.lot_id,
            "sample_id": row.sample_id,
            "commodity": row.commodity,
            "analyses": list(row.analyses),
            "sampled_at": row.sampled_at,
            "status": row.status,
            "predecessor_sample_order_version": row.predecessor_sample_order_version,
            "received_at": row.received_at,
            "is_current": row.is_current,
            "chain_gap": row.chain_gap,
        }

    @staticmethod
    def _accession_row(row: SampleAccession) -> dict:
        return {
            "accession_id": row.accession_id,
            "sample_order_id": row.sample_order_id,
            "sample_order_version": row.sample_order_version,
            "lot_id": row.lot_id,
            "sample_id": row.sample_id,
            "commodity": row.commodity,
            "received_at": row.received_at,
            "condition": row.condition,
            "status": row.status,
            "rejection_reason": row.rejection_reason,
            "void_reason": row.void_reason,
        }

    @staticmethod
    def _measurement_row(row: Measurement) -> dict:
        return {
            "measurement_id": row.measurement_id,
            "accession_id": row.accession_id,
            "analyte": row.analyte,
            "method": row.method,
            "value": row.value,
            "unit": row.unit,
            "instrument_id": row.instrument_id,
            "measured_at": row.measured_at,
            "status": row.status,
            "void_reason": row.void_reason,
            "superseded_by_measurement_id": row.superseded_by_measurement_id,
        }

    @staticmethod
    def _local_result_row(row: LabResult) -> dict:
        return {
            "result_id": row.result_id,
            "result_version": row.result_version,
            "sample_order_id": row.sample_order_id,
            "sample_order_version": row.sample_order_version,
            "sample_id": row.sample_id,
            "lot_id": row.lot_id,
            "analyte": row.analyte,
            "value": row.value,
            "unit": row.unit,
            "method": row.method,
            "status": row.status,
            "predecessor_result_version": row.predecessor_result_version,
            "reported_at": row.reported_at,
            "export_state": row.export_state,
            "is_current": row.is_current,
            "accession_id": row.accession_id,
            "measurement_id": row.measurement_id,
            "correction_reason": row.correction_reason,
        }

    @staticmethod
    def _wire_result(row: LabResult) -> dict:
        return {
            "result_id": row.result_id,
            "result_version": row.result_version,
            "sample_order_id": row.sample_order_id,
            "sample_id": row.sample_id,
            "lot_id": row.lot_id,
            "analyte": row.analyte,
            "value": row.value,
            "unit": row.unit,
            "method": row.method,
            "status": row.status,
            "predecessor_result_version": row.predecessor_result_version,
            "reported_at": row.reported_at,
        }

    # ------------------------------------------------------------------ sample orders
    @tool
    def import_sample_order(
        self,
        sample_order_id: str,
        sample_order_version: int,
        lot_id: str,
        sample_id: str,
        commodity: Literal["YELLOW_CORN"],
        analyses: List[Literal["AFLATOXIN_PPB", "VOMITOXIN_PPM", "PROTEIN_PCT"]],
        sampled_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        status: Literal["SUBMITTED", "WITHDRAWN"],
        predecessor_sample_order_version: Optional[int],
    ) -> dict:
        """Import one versioned sample order exported by Argenta Elevator.

        Stores the payload verbatim as the lab's authority for sample identity and ordered
        analytes; the highest received version of an id becomes current regardless of arrival
        order. Import never creates an accession, measurement or result.

        Args:
            sample_order_id: Elevator-minted order id, echoed verbatim (e.g. LSO-2026-0341).
            sample_order_version: Producer version number, 1 or higher.
            lot_id: Elevator-minted lot id, echoed verbatim (e.g. LOT-2026-0451).
            sample_id: Elevator-minted sample id, echoed verbatim (e.g. SMP-2026-00714).
            commodity: Must be 'YELLOW_CORN'.
            analyses: Non-empty, duplicate-free analytes from AFLATOXIN_PPB, VOMITOXIN_PPM,
                PROTEIN_PCT.
            sampled_at: Timezone-aware ISO 8601 instant the elevator sampled the lot; must not be
                after the lab's current time. Stored as an instant.
            status: SUBMITTED or WITHDRAWN.
            predecessor_sample_order_version: Null on version 1; on later versions the producer's
                earlier version number, which must be lower than this version. May be null.

        Returns:
            The stored version with received_at, is_current (highest received version) and
            chain_gap (named predecessor never imported); otherwise an error object carrying
            code, message and field.
        """
        try:
            return self._import_sample_order(
                sample_order_id,
                sample_order_version,
                lot_id,
                sample_id,
                commodity,
                analyses,
                sampled_at,
                status,
                predecessor_sample_order_version,
            )
        except ToolError as exc:
            return exc.to_response()

    def _import_sample_order(
        self,
        sample_order_id,
        sample_order_version,
        lot_id,
        sample_id,
        commodity,
        analyses,
        sampled_at,
        status,
        predecessor_sample_order_version,
    ) -> dict:
        order_id = _require_str(sample_order_id, "sample_order_id")
        version = _positive_version(sample_order_version, "sample_order_version")
        lot = _require_str(lot_id, "lot_id")
        sample = _require_str(sample_id, "sample_id")
        _choice(commodity, "commodity", ("YELLOW_CORN",))
        _choice(status, "status", ("SUBMITTED", "WITHDRAWN"))
        if not isinstance(analyses, list) or not analyses:
            raise ToolError(
                "INVALID_ARGUMENT", "analyses must be a non-empty array of analyte codes.", "analyses"
            )
        cleaned: List[str] = []
        for item in analyses:
            code = _choice(item, "analyses", ANALYTE_CODES)
            if code in cleaned:
                raise ToolError(
                    "INVALID_ARGUMENT", f"analyses repeats {code}; each analyte may appear once.", "analyses"
                )
            cleaned.append(code)
        sampled = _parse_instant(sampled_at, "sampled_at")
        now = self._now()
        if sampled > now:
            raise ToolError(
                "INVALID_ARGUMENT",
                f"sampled_at {_z(sampled)} is later than the lab's current time {_z(now)}.",
                "sampled_at",
            )
        if version == 1:
            if predecessor_sample_order_version is not None:
                raise ToolError(
                    "INVALID_ARGUMENT",
                    "predecessor_sample_order_version must be null on version 1.",
                    "predecessor_sample_order_version",
                )
            predecessor = None
        else:
            if predecessor_sample_order_version is None:
                raise ToolError(
                    "INVALID_ARGUMENT",
                    f"predecessor_sample_order_version is required on version {version}.",
                    "predecessor_sample_order_version",
                )
            predecessor = _positive_version(
                predecessor_sample_order_version, "predecessor_sample_order_version"
            )
            if predecessor >= version:
                raise ToolError(
                    "INVALID_ARGUMENT",
                    f"predecessor_sample_order_version {predecessor} must be lower than version {version}.",
                    "predecessor_sample_order_version",
                )

        candidate = self.config.model_copy(deep=True)
        key = _order_key(order_id, version)
        existing = candidate.sample_orders.get(key)
        if existing is not None:
            identical = (
                existing.sample_order_id == order_id
                and existing.sample_order_version == version
                and existing.lot_id == lot
                and existing.sample_id == sample
                and existing.commodity == commodity
                and list(existing.analyses) == cleaned
                and _parse_instant(existing.sampled_at, "sampled_at") == sampled
                and existing.status == status
                and existing.predecessor_sample_order_version == predecessor
            )
            if identical:
                raise ToolError(
                    "DUPLICATE_IMPORT",
                    f"Sample order {order_id} version {version} is already stored with identical values.",
                    "sample_order_version",
                )
            raise ToolError(
                "VERSION_CONFLICT",
                f"Sample order {order_id} version {version} is already stored with different values; "
                "a sent version is never edited, so the producer must issue a new version.",
                "sample_order_version",
            )

        row = SampleOrder(
            sample_order_id=order_id,
            sample_order_version=version,
            lot_id=lot,
            sample_id=sample,
            commodity="YELLOW_CORN",
            analyses=cleaned,
            sampled_at=_z(sampled),
            status=status,
            predecessor_sample_order_version=predecessor,
            received_at=_z(now),
            is_current=False,
            chain_gap=False,
        )
        candidate.sample_orders[key] = row
        self._refresh_order_flags(candidate.sample_orders, order_id)
        inserted = candidate.sample_orders[key]
        response = self._order_row(inserted)
        self._commit(candidate)
        return response

    @tool
    def list_sample_orders(
        self,
        sample_order_id: Optional[str] = None,
        status: Optional[Literal["SUBMITTED", "WITHDRAWN"]] = None,
        current_only: bool = True,
    ) -> dict:
        """List the sample order versions the lab has imported, highest version first.

        Read-only. Every row returns the stored wire values plus received_at, is_current,
        chain_gap and unfulfilled_analyses (ordered analytes with no current non-VOID result).

        Args:
            sample_order_id: Restrict to one order id.
            status: Restrict to SUBMITTED or WITHDRAWN.
            current_only: Keep only the highest received version per order id; default true.

        Returns:
            A sample_orders array ordered by sample_order_id then version descending; empty when
            nothing matches. Order ids and versions feed record_sample_accession.
        """
        try:
            if sample_order_id is not None:
                _require_str(sample_order_id, "sample_order_id")
            if status is not None:
                _choice(status, "status", ("SUBMITTED", "WITHDRAWN"))
        except ToolError as exc:
            return exc.to_response()

        rows = [row for row in self.config.sample_orders.values()]
        if sample_order_id is not None:
            rows = [row for row in rows if row.sample_order_id == sample_order_id]
        if status is not None:
            rows = [row for row in rows if row.status == status]
        if current_only:
            rows = [row for row in rows if row.is_current]
        rows.sort(key=lambda row: (row.sample_order_id, -row.sample_order_version))
        out = []
        for row in rows:
            view = self._order_row(row)
            view["unfulfilled_analyses"] = self._unfulfilled_analytes(
                row.sample_order_id, row.analyses
            )
            out.append(view)
        return {"sample_orders": out}

    def _unfulfilled_analytes(self, sample_order_id: str, analyses: List[str]) -> List[str]:
        fulfilled = set()
        for row in self._chain_currents(self.config.lab_results, sample_order_id):
            if row.status != "VOID":
                fulfilled.add(row.analyte)
        return [code for code in analyses if code not in fulfilled]

    # -------------------------------------------------------------------- accessions
    @tool
    def record_sample_accession(
        self,
        sample_order_id: str,
        condition: Literal[
            "ACCEPTABLE",
            "INSUFFICIENT_SAMPLE",
            "BROKEN_CONTAINER",
            "TEMPERATURE_EXCURSION",
            "IDENTITY_MISMATCH",
            "OTHER",
        ],
        sample_order_version: Optional[int] = None,
        received_at: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
    ) -> dict:
        """Record receipt of the physical sample against the order's current version.

        The order must exist, its current version must be SUBMITTED, and no non-VOID accession
        may already cover that order id. lot_id, sample_id and commodity are copied from the
        order and are never caller supplied.

        Voiding is refused while any result chain of the accession still has an exported non-VOID
        version, including when a CORRECTED or VOID draft is pending on that chain: export or
        discard the draft, then retire the published evidence first.

        Args:
            sample_order_id: Order id from list_sample_orders.
            condition: ACCEPTABLE, INSUFFICIENT_SAMPLE, BROKEN_CONTAINER,
                TEMPERATURE_EXCURSION, IDENTITY_MISMATCH or OTHER. Only ACCEPTABLE is
                accessioned; any other code records a REJECTED accession with that reason.
            sample_order_version: Explicit order version; defaults to the current received
                version, which it must equal when supplied.
            received_at: Timezone-aware ISO 8601 instant the lab received the sample; defaults to
                the lab's current time. Must be at or after the order's sampled_at and not after
                current time. Returned in UTC Z spelling.

        Returns:
            The accession row with accession_id, status, rejection_reason and void_reason, or an
            error object carrying code, message and field.
        """
        try:
            return self._record_sample_accession(
                sample_order_id, condition, sample_order_version, received_at
            )
        except ToolError as exc:
            return exc.to_response()

    def _record_sample_accession(
        self, sample_order_id, condition, sample_order_version, received_at
    ) -> dict:
        order_id = _require_str(sample_order_id, "sample_order_id")
        _choice(condition, "condition", CONDITION_CODES)
        now = self._now()
        candidate = self.config.model_copy(deep=True)

        current = self._current_order(candidate.sample_orders, order_id)
        if current is None:
            raise ToolError(
                "UNKNOWN_SAMPLE_ORDER",
                f"Sample order {order_id} has not been imported.",
                "sample_order_id",
            )
        if sample_order_version is not None:
            version = _positive_version(sample_order_version, "sample_order_version")
            if version != current.sample_order_version:
                raise ToolError(
                    "PRECONDITION_FAILED",
                    f"Sample order {order_id} version {version} is not the current received version "
                    f"({current.sample_order_version}).",
                    "sample_order_version",
                )
        if current.status != "SUBMITTED":
            raise ToolError(
                "PRECONDITION_FAILED",
                f"Sample order {order_id} version {current.sample_order_version} is {current.status}; "
                "a withdrawn current version cannot be accessioned.",
                "sample_order_id",
            )
        for acc in candidate.accessions.values():
            if acc.sample_order_id == order_id and acc.status != "VOID":
                raise ToolError(
                    "ACCESSION_EXISTS",
                    f"Accession {acc.accession_id} already covers sample order {order_id}; void it "
                    "before accessioning this order again.",
                    "sample_order_id",
                )
        if received_at is None:
            stamp = now
        else:
            stamp = _parse_instant(received_at, "received_at")
        sampled = _parse_instant(current.sampled_at, "sampled_at")
        if stamp < sampled:
            raise ToolError(
                "INVALID_ARGUMENT",
                f"received_at {_z(stamp)} is before the order's sampled_at {_z(sampled)}.",
                "received_at",
            )
        if stamp > now:
            raise ToolError(
                "INVALID_ARGUMENT",
                f"received_at {_z(stamp)} is later than the lab's current time {_z(now)}.",
                "received_at",
            )

        accession_id = _next_serial(
            [acc.accession_id for acc in candidate.accessions.values()],
            _ACCESSION_ID_RE,
            "LACC-2026-",
            4,
        )
        accession_status = "ACCESSIONED" if condition == "ACCEPTABLE" else "REJECTED"
        row = SampleAccession(
            accession_id=accession_id,
            sample_order_id=current.sample_order_id,
            sample_order_version=current.sample_order_version,
            lot_id=current.lot_id,
            sample_id=current.sample_id,
            commodity="YELLOW_CORN",
            received_at=_z(stamp),
            condition=condition,
            status=accession_status,
            rejection_reason=None if accession_status == "ACCESSIONED" else condition,
            void_reason=None,
        )
        candidate.accessions[accession_id] = row
        response = self._accession_row(row)
        self._commit(candidate)
        return response

    @tool
    def void_sample_accession(self, accession_id: str, reason: str) -> dict:
        """Retire a mistaken or superseded accession so its order can be accessioned again.

        On success the accession becomes VOID, every linked RECORDED measurement becomes VOID with
        reason ACCESSION_VOID, and every linked unsent draft result is removed. It is refused only
        while one of its result chains still has an exported non-VOID highest version; once each
        chain is voided the accession can be retired and its order accessioned under the current
        version. Exported result versions, including exported VOID versions, stay readable and are
        never re-pointed.

        Args:
            accession_id: Accession from list_accessions.
            reason: Why the accession is retired; stored as void_reason.

        Returns:
            The accession id, VOID status, void_reason and the voided_measurement_ids and
            discarded_draft_result_ids produced by the call; otherwise an error object.
        """
        try:
            return self._void_sample_accession(accession_id, reason)
        except ToolError as exc:
            return exc.to_response()

    def _void_sample_accession(self, accession_id, reason) -> dict:
        acc_id = _require_str(accession_id, "accession_id")
        message = _require_str(reason, "reason")
        candidate = self.config.model_copy(deep=True)
        accession = candidate.accessions.get(acc_id)
        if accession is None:
            raise ToolError(
                "UNKNOWN_ACCESSION", f"Accession {acc_id} is not known to the lab.", "accession_id"
            )
        if accession.status == "VOID":
            raise ToolError(
                "STATE_CONFLICT", f"Accession {acc_id} is already VOID.", "accession_id"
            )
        chain_ids = sorted(
            {
                row.result_id
                for row in candidate.lab_results.values()
                if row.accession_id == acc_id
            }
        )
        for chain_id in chain_ids:
            published = self._exported_head(candidate.lab_results, chain_id)
            if published is not None and published.status != "VOID":
                raise ToolError(
                    "RESULT_EXPORTED",
                    f"Result {chain_id} version {published.result_version} is an exported "
                    "non-VOID version; void it through prepare_lab_result_void and "
                    "export_lab_result before voiding the accession.",
                    "accession_id",
                )

        voided: List[str] = []
        for key in sorted(candidate.measurements):
            row = candidate.measurements[key]
            if row.accession_id == acc_id and row.status == "RECORDED":
                row.status = "VOID"
                row.void_reason = "ACCESSION_VOID"
                voided.append(row.measurement_id)

        discarded: List[str] = []
        chains: List[str] = []
        draft_keys = sorted(
            key
            for key, row in candidate.lab_results.items()
            if row.accession_id == acc_id and row.export_state == "DRAFT"
        )
        for key in draft_keys:
            row = candidate.lab_results[key]
            discarded.append(row.result_id)
            if row.result_id not in chains:
                chains.append(row.result_id)
            del candidate.lab_results[key]
        for result_id in chains:
            self._refresh_result_flags(candidate.lab_results, result_id)

        accession.status = "VOID"
        accession.void_reason = message
        response = {
            "accession_id": acc_id,
            "status": "VOID",
            "void_reason": message,
            "voided_measurement_ids": sorted(voided),
            "discarded_draft_result_ids": sorted(discarded),
        }
        self._commit(candidate)
        return response

    @tool
    def list_accessions(
        self,
        accession_id: Optional[str] = None,
        sample_order_id: Optional[str] = None,
        sample_id: Optional[str] = None,
        status: Optional[Literal["ACCESSIONED", "REJECTED", "VOID"]] = None,
    ) -> dict:
        """List the lab's sample receipts, most recent first, with their linked records.

        Read-only. Each row carries accession_id, sample_order_id, sample_order_version, lot_id,
        sample_id, commodity, received_at, condition, status, rejection_reason, void_reason and
        the linked_measurement_ids and linked_result_ids for navigation.

        Args:
            accession_id: Restrict to one accession.
            sample_order_id: Restrict to one order id.
            sample_id: Restrict to one elevator sample id.
            status: Restrict to ACCESSIONED, REJECTED or VOID.

        Returns:
            An accessions array ordered by received_at then accession_id, most recent first;
            empty when nothing matches.
        """
        try:
            for value, field in (
                (accession_id, "accession_id"),
                (sample_order_id, "sample_order_id"),
                (sample_id, "sample_id"),
            ):
                if value is not None:
                    _require_str(value, field)
            if status is not None:
                _choice(status, "status", ("ACCESSIONED", "REJECTED", "VOID"))
        except ToolError as exc:
            return exc.to_response()

        rows = list(self.config.accessions.values())
        if accession_id is not None:
            rows = [row for row in rows if row.accession_id == accession_id]
        if sample_order_id is not None:
            rows = [row for row in rows if row.sample_order_id == sample_order_id]
        if sample_id is not None:
            rows = [row for row in rows if row.sample_id == sample_id]
        if status is not None:
            rows = [row for row in rows if row.status == status]
        rows.sort(key=lambda row: (row.received_at, row.accession_id), reverse=True)

        out = []
        for row in rows:
            view = self._accession_row(row)
            view["linked_measurement_ids"] = sorted(
                m.measurement_id
                for m in self.config.measurements.values()
                if m.accession_id == row.accession_id
            )
            view["linked_result_ids"] = sorted(
                {
                    r.result_id
                    for r in self.config.lab_results.values()
                    if r.accession_id == row.accession_id
                }
            )
            out.append(view)
        return {"accessions": out}

    # ------------------------------------------------------------------ measurements
    @tool
    def record_measurement(
        self,
        accession_id: str,
        analyte: Literal["AFLATOXIN_PPB", "VOMITOXIN_PPM", "PROTEIN_PCT"],
        method: Literal["HPLC", "ELISA", "NIR"],
        value: float,
        unit: Literal["ppb", "ppm", "%"],
        instrument_id: str,
        measured_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Record one analyte measurement on an accessioned sample.

        The accession must be ACCESSIONED, its order's current version must be SUBMITTED with the
        same sample_id and lot_id, and the analyte must be ordered on that version. A prior
        RECORDED measurement for the same accession and analyte is voided as SUPERSEDED with its
        unsent draft removed. The re-run is refused while that prior measurement still feeds a
        result chain whose highest exported version is not VOID, whether or not a correction or
        void draft is pending; once a VOID version is exported the sample may be measured again.

        Args:
            accession_id: Accession from list_accessions; must be ACCESSIONED.
            analyte: AFLATOXIN_PPB, VOMITOXIN_PPM or PROTEIN_PCT, ordered on the current version.
            method: HPLC, ELISA or NIR, validated for the analyte in list_reference_data.
            value: Measured value as a JSON number, stored unrounded; non-negative, and at or
                below 100 for PROTEIN_PCT.
            unit: ppb for AFLATOXIN_PPB, ppm for VOMITOXIN_PPM, % for PROTEIN_PCT.
            instrument_id: Instrument tag listed for the analyte in list_reference_data.
            measured_at: Timezone-aware ISO 8601 instant, at or after the accession's received_at
                and not after current time. Returned in UTC Z spelling.

        Returns:
            The measurement row with measurement_id, status RECORDED, void_reason and
            superseded_by_measurement_id; measurement_id feeds draft_lab_result. Otherwise an
            error object carrying code, message and field.
        """
        try:
            return self._record_measurement(
                accession_id, analyte, method, value, unit, instrument_id, measured_at
            )
        except ToolError as exc:
            return exc.to_response()

    def _record_measurement(
        self, accession_id, analyte, method, value, unit, instrument_id, measured_at
    ) -> dict:
        acc_id = _require_str(accession_id, "accession_id")
        code = _choice(analyte, "analyte", ANALYTE_CODES)
        chosen_method = _choice(method, "method", METHOD_CODES)
        instrument = _require_str(instrument_id, "instrument_id")
        now = self._now()

        reference = self.config.reference_analytes.get(code)
        if reference is None:
            raise ToolError(
                "UNKNOWN_ANALYTE",
                f"Analyte {code} has no reference catalogue row.",
                "analyte",
            )
        if not isinstance(unit, str) or unit != reference.unit:
            raise ToolError(
                "INVALID_ARGUMENT",
                f"Analyte {code} must carry unit {reference.unit}.",
                "unit",
            )
        if chosen_method not in reference.validated_methods:
            raise ToolError(
                "INVALID_ARGUMENT",
                f"Method {chosen_method} is not validated for analyte {code}.",
                "method",
            )
        if instrument not in reference.instrument_ids:
            raise ToolError(
                "INVALID_ARGUMENT",
                f"Instrument {instrument} is not listed for analyte {code}.",
                "instrument_id",
            )
        number = _number(value, "value", upper=100.0 if code == "PROTEIN_PCT" else None)

        candidate = self.config.model_copy(deep=True)
        accession = candidate.accessions.get(acc_id)
        if accession is None:
            raise ToolError(
                "UNKNOWN_ACCESSION", f"Accession {acc_id} is not known to the lab.", "accession_id"
            )
        if accession.status != "ACCESSIONED":
            raise ToolError(
                "PRECONDITION_FAILED",
                f"Accession {acc_id} is {accession.status}; only an ACCESSIONED sample can be "
                "measured.",
                "accession_id",
            )
        current = self._current_order(candidate.sample_orders, accession.sample_order_id)
        if current is None:
            raise ToolError(
                "UNKNOWN_SAMPLE_ORDER",
                f"Sample order {accession.sample_order_id} has no received version.",
                "accession_id",
            )
        if current.status != "SUBMITTED":
            raise ToolError(
                "PRECONDITION_FAILED",
                f"Sample order {current.sample_order_id} version {current.sample_order_version} is "
                f"{current.status}; no new measurement may be recorded.",
                "accession_id",
            )
        if current.sample_id != accession.sample_id or current.lot_id != accession.lot_id:
            raise ToolError(
                "IDENTITY_CHANGED",
                f"Sample order {current.sample_order_id} version {current.sample_order_version} now "
                f"names sample {current.sample_id} / lot {current.lot_id}; void accession {acc_id} "
                "before accessioning the new identity.",
                "accession_id",
            )
        if code not in current.analyses:
            raise ToolError(
                "PRECONDITION_FAILED",
                f"Analyte {code} is not ordered on sample order {current.sample_order_id} version "
                f"{current.sample_order_version}.",
                "analyte",
            )
        stamp = _parse_instant(measured_at, "measured_at")
        received = _parse_instant(accession.received_at, "received_at")
        if stamp < received:
            raise ToolError(
                "INVALID_ARGUMENT",
                f"measured_at {_z(stamp)} is before the accession's received_at {_z(received)}.",
                "measured_at",
            )
        if stamp > now:
            raise ToolError(
                "INVALID_ARGUMENT",
                f"measured_at {_z(stamp)} is later than the lab's current time {_z(now)}.",
                "measured_at",
            )

        priors = [
            row
            for row in candidate.measurements.values()
            if row.accession_id == acc_id and row.analyte == code and row.status == "RECORDED"
        ]
        priors.sort(key=lambda row: (row.measured_at, row.measurement_id))
        measurement_id = _next_serial(
            [row.measurement_id for row in candidate.measurements.values()],
            _MEASUREMENT_ID_RE,
            "MSR-2026-",
            5,
        )
        for prior in priors:
            live = self._open_exported_chains_for_measurement(
                candidate.lab_results, prior.measurement_id
            )
            if live:
                raise ToolError(
                    "RESULT_EXPORTED",
                    f"Measurement {prior.measurement_id} still feeds the exported non-VOID current "
                    f"version of result {live[0].result_id} version {live[0].result_version}; use "
                    "prepare_lab_result_correction, or void that result first.",
                    "accession_id",
                )

        for prior in priors:
            prior.status = "VOID"
            prior.void_reason = "SUPERSEDED"
            prior.superseded_by_measurement_id = measurement_id
            self._remove_drafts_for_measurement(candidate, prior.measurement_id)

        row = Measurement(
            measurement_id=measurement_id,
            accession_id=acc_id,
            analyte=code,
            method=chosen_method,
            value=number,
            unit=reference.unit,
            instrument_id=instrument,
            measured_at=_z(stamp),
            status="RECORDED",
            void_reason=None,
            superseded_by_measurement_id=None,
        )
        candidate.measurements[measurement_id] = row
        response = self._measurement_row(row)
        self._commit(candidate)
        return response

    @tool
    def void_measurement(self, measurement_id: str, reason: str) -> dict:
        """Retire a single mistaken measurement before it is reported.

        The measurement becomes VOID with the supplied reason and any unsent draft derived from
        it is removed; the accession stays open for a re-run. Refused while a result chain fed by
        the measurement still has an exported non-VOID version, even when a correction or void
        draft is pending on that chain.

        Args:
            measurement_id: Measurement from list_measurements.
            reason: Why the measurement is retired; stored as void_reason.

        Returns:
            The measurement id, VOID status, void_reason and discarded_draft_result_ids, or an
            error object carrying code, message and field.
        """
        try:
            return self._void_measurement(measurement_id, reason)
        except ToolError as exc:
            return exc.to_response()

    def _void_measurement(self, measurement_id, reason) -> dict:
        mid = _require_str(measurement_id, "measurement_id")
        message = _require_str(reason, "reason")
        candidate = self.config.model_copy(deep=True)
        row = candidate.measurements.get(mid)
        if row is None:
            raise ToolError(
                "UNKNOWN_MEASUREMENT",
                f"Measurement {mid} is not known to the lab.",
                "measurement_id",
            )
        if row.status == "VOID":
            raise ToolError(
                "STATE_CONFLICT", f"Measurement {mid} is already VOID.", "measurement_id"
            )
        live = self._open_exported_chains_for_measurement(candidate.lab_results, mid)
        if live:
            raise ToolError(
                "RESULT_EXPORTED",
                f"Result {live[0].result_id} version {live[0].result_version} was exported from "
                f"measurement {mid} and is still live; use prepare_lab_result_correction or "
                "prepare_lab_result_void instead.",
                "measurement_id",
            )
        row.status = "VOID"
        row.void_reason = message
        discarded = self._remove_drafts_for_measurement(candidate, mid)
        response = {
            "measurement_id": mid,
            "status": "VOID",
            "void_reason": message,
            "discarded_draft_result_ids": discarded,
        }
        self._commit(candidate)
        return response

    @tool
    def list_measurements(
        self,
        measurement_id: Optional[str] = None,
        accession_id: Optional[str] = None,
        analyte: Optional[Literal["AFLATOXIN_PPB", "VOMITOXIN_PPM", "PROTEIN_PCT"]] = None,
        status: Optional[Literal["RECORDED", "VOID"]] = None,
    ) -> dict:
        """List the lab's raw measurement evidence, most recent first.

        Read-only. Each row carries measurement_id, accession_id, analyte, method, value, unit,
        instrument_id, measured_at, status, void_reason and superseded_by_measurement_id; only a
        RECORDED measurement with no superseded_by link feeds draft_lab_result.

        Args:
            measurement_id: Restrict to one measurement.
            accession_id: Restrict to one accession.
            analyte: Restrict to AFLATOXIN_PPB, VOMITOXIN_PPM or PROTEIN_PCT.
            status: Restrict to RECORDED or VOID.

        Returns:
            A measurements array ordered by measured_at then measurement_id, most recent first;
            empty when nothing matches.
        """
        try:
            for value, field in (
                (measurement_id, "measurement_id"),
                (accession_id, "accession_id"),
            ):
                if value is not None:
                    _require_str(value, field)
            if analyte is not None:
                _choice(analyte, "analyte", ANALYTE_CODES)
            if status is not None:
                _choice(status, "status", ("RECORDED", "VOID"))
        except ToolError as exc:
            return exc.to_response()

        rows = list(self.config.measurements.values())
        if measurement_id is not None:
            rows = [row for row in rows if row.measurement_id == measurement_id]
        if accession_id is not None:
            rows = [row for row in rows if row.accession_id == accession_id]
        if analyte is not None:
            rows = [row for row in rows if row.analyte == analyte]
        if status is not None:
            rows = [row for row in rows if row.status == status]
        rows.sort(key=lambda row: (row.measured_at, row.measurement_id), reverse=True)
        return {"measurements": [self._measurement_row(row) for row in rows]}

    # ------------------------------------------------------------------ result chain
    @tool
    def draft_lab_result(self, measurement_id: str) -> dict:
        """Create the unsent first version of a lab result from a current valid measurement.

        Preconditions: the measurement is RECORDED, its accession is ACCESSIONED, the order's
        current version is SUBMITTED with the same sample_id and lot_id, the analyte is ordered
        there, and no other result chain for that order and analyte has a current non-VOID
        version. The draft copies order and measurement values and is invisible until exported.

        Args:
            measurement_id: Recorded measurement from list_measurements for this accession and
                analyte.

        Returns:
            The draft row with lab-minted result_id, result_version 1, status FINAL, reported_at
            null, export_state DRAFT and is_current true; result_id feeds export_lab_result.
            Otherwise an error object carrying code, message and field.
        """
        try:
            return self._draft_lab_result(measurement_id)
        except ToolError as exc:
            return exc.to_response()

    def _draft_lab_result(self, measurement_id) -> dict:
        mid = _require_str(measurement_id, "measurement_id")
        candidate = self.config.model_copy(deep=True)
        measurement = candidate.measurements.get(mid)
        if measurement is None:
            raise ToolError(
                "UNKNOWN_MEASUREMENT",
                f"Measurement {mid} is not known to the lab.",
                "measurement_id",
            )
        if measurement.status != "RECORDED":
            raise ToolError(
                "PRECONDITION_FAILED",
                f"Measurement {mid} is {measurement.status}; only a current RECORDED measurement "
                "can be drafted.",
                "measurement_id",
            )
        accession = candidate.accessions.get(measurement.accession_id)
        if accession is None:
            raise ToolError(
                "UNKNOWN_ACCESSION",
                f"Accession {measurement.accession_id} is not known to the lab.",
                "measurement_id",
            )
        if accession.status != "ACCESSIONED":
            raise ToolError(
                "PRECONDITION_FAILED",
                f"Accession {accession.accession_id} is {accession.status}; only an ACCESSIONED "
                "sample can be reported.",
                "measurement_id",
            )
        current = self._current_order(candidate.sample_orders, accession.sample_order_id)
        if current is None:
            raise ToolError(
                "UNKNOWN_SAMPLE_ORDER",
                f"Sample order {accession.sample_order_id} has no received version.",
                "measurement_id",
            )
        if current.status != "SUBMITTED":
            raise ToolError(
                "PRECONDITION_FAILED",
                f"Sample order {current.sample_order_id} version {current.sample_order_version} is "
                f"{current.status}; a first FINAL result cannot be drafted.",
                "measurement_id",
            )
        if current.sample_id != accession.sample_id or current.lot_id != accession.lot_id:
            raise ToolError(
                "IDENTITY_CHANGED",
                f"Sample order {current.sample_order_id} version {current.sample_order_version} now "
                f"names sample {current.sample_id} / lot {current.lot_id}; void accession "
                f"{accession.accession_id} before reporting the new identity.",
                "measurement_id",
            )
        if measurement.analyte not in current.analyses:
            raise ToolError(
                "PRECONDITION_FAILED",
                f"Analyte {measurement.analyte} is not ordered on sample order "
                f"{current.sample_order_id} version {current.sample_order_version}.",
                "measurement_id",
            )
        for chain in self._chain_currents(
            candidate.lab_results, current.sample_order_id, measurement.analyte
        ):
            if chain.status != "VOID":
                raise ToolError(
                    "PRECONDITION_FAILED",
                    f"A current non-VOID result {chain.result_id} already exists for sample order "
                    f"{current.sample_order_id} analyte {measurement.analyte}.",
                    "measurement_id",
                )

        result_id = _next_serial(
            [row.result_id for row in candidate.lab_results.values()],
            _RESULT_ID_RE,
            "LAB-2026-",
            4,
        )
        row = LabResult(
            result_id=result_id,
            result_version=1,
            sample_order_id=current.sample_order_id,
            sample_order_version=current.sample_order_version,
            sample_id=current.sample_id,
            lot_id=current.lot_id,
            analyte=measurement.analyte,
            value=measurement.value,
            unit=measurement.unit,
            method=measurement.method,
            status="FINAL",
            predecessor_result_version=None,
            reported_at=None,
            export_state="DRAFT",
            is_current=True,
            accession_id=accession.accession_id,
            measurement_id=mid,
            correction_reason=None,
        )
        candidate.lab_results[_result_key(result_id, 1)] = row
        self._refresh_result_flags(candidate.lab_results, result_id)
        response = self._local_result_row(row)
        self._commit(candidate)
        return response

    @tool
    def discard_result_draft(self, result_id: str) -> dict:
        """Throw away an unsent draft that will never be exported.

        The draft row is removed and nothing travels on the wire; a prior exported version, if
        any, becomes the current version of the chain again. Exported versions can only be retired
        through prepare_lab_result_void and export_lab_result.

        Args:
            result_id: Draft result id from draft_lab_result or a prepare tool.

        Returns:
            The discarded result_id with discarded true, or an error object carrying code,
            message and field.
        """
        try:
            return self._discard_result_draft(result_id)
        except ToolError as exc:
            return exc.to_response()

    def _discard_result_draft(self, result_id) -> dict:
        rid = _require_str(result_id, "result_id")
        candidate = self.config.model_copy(deep=True)
        rows = self._result_rows(candidate.lab_results, rid)
        if not rows:
            raise ToolError(
                "UNKNOWN_RESULT", f"Result {rid} is not known to the lab.", "result_id"
            )
        drafts = [row for row in rows if row.export_state == "DRAFT"]
        if not drafts:
            raise ToolError(
                "STATE_CONFLICT",
                f"Result {rid} version {rows[-1].result_version} is already exported and cannot be "
                "discarded; use prepare_lab_result_void to retire it.",
                "result_id",
            )
        draft = drafts[0]
        del candidate.lab_results[_result_key(rid, draft.result_version)]
        self._refresh_result_flags(candidate.lab_results, rid)
        self._commit(candidate)
        return {"result_id": rid, "discarded": True}

    @tool
    def export_lab_result(self, result_id: str) -> dict:
        """Release a prepared draft as the versioned lab_result the elevator receives.

        A FINAL draft requires the order's current version to be SUBMITTED with the same
        sample_id and lot_id, the accession ACCESSIONED and its source measurement RECORDED. A
        CORRECTED or VOID draft requires the version it supersedes to be exported and not VOID.
        reported_at is set to the lab's current time and the prior version stops being current.

        Args:
            result_id: Draft result id from draft_lab_result, prepare_lab_result_correction or
                prepare_lab_result_void.

        Returns:
            Exactly the wire record result_id, result_version, sample_order_id, sample_id, lot_id,
            analyte, value, unit, method, status, predecessor_result_version, reported_at; or an
            error object carrying code, message and field.
        """
        try:
            return self._export_lab_result(result_id)
        except ToolError as exc:
            return exc.to_response()

    def _export_lab_result(self, result_id) -> dict:
        rid = _require_str(result_id, "result_id")
        now = self._now()
        candidate = self.config.model_copy(deep=True)
        rows = self._result_rows(candidate.lab_results, rid)
        if not rows:
            raise ToolError(
                "UNKNOWN_RESULT", f"Result {rid} is not known to the lab.", "result_id"
            )
        drafts = [row for row in rows if row.export_state == "DRAFT"]
        if not drafts:
            raise ToolError(
                "STATE_CONFLICT",
                f"Result {rid} version {rows[-1].result_version} is already exported; read it back "
                "with list_lab_results.",
                "result_id",
            )
        draft = drafts[0]
        if draft.status == "FINAL":
            current = self._current_order(candidate.sample_orders, draft.sample_order_id)
            if current is None:
                raise ToolError(
                    "UNKNOWN_SAMPLE_ORDER",
                    f"Sample order {draft.sample_order_id} has no received version.",
                    "result_id",
                )
            if current.status != "SUBMITTED":
                raise ToolError(
                    "PRECONDITION_FAILED",
                    f"Sample order {draft.sample_order_id} version "
                    f"{current.sample_order_version} is {current.status}; a first FINAL result "
                    "cannot be exported.",
                    "result_id",
                )
            if current.sample_id != draft.sample_id or current.lot_id != draft.lot_id:
                raise ToolError(
                    "IDENTITY_CHANGED",
                    f"Sample order {draft.sample_order_id} version "
                    f"{current.sample_order_version} now names sample {current.sample_id} / lot "
                    f"{current.lot_id}; this result may only be voided, not re-pointed.",
                    "result_id",
                )
            accession = candidate.accessions.get(draft.accession_id)
            if accession is None or accession.status != "ACCESSIONED":
                raise ToolError(
                    "PRECONDITION_FAILED",
                    f"Accession {draft.accession_id} is not ACCESSIONED; the result cannot be "
                    "exported.",
                    "result_id",
                )
            measurement = candidate.measurements.get(draft.measurement_id)
            if measurement is None or measurement.status != "RECORDED":
                raise ToolError(
                    "PRECONDITION_FAILED",
                    f"Measurement {draft.measurement_id} is not a current RECORDED measurement; "
                    "the result cannot be exported.",
                    "result_id",
                )
        else:
            exported_rows = [row for row in rows if row.export_state == "EXPORTED"]
            if not exported_rows:
                raise ToolError(
                    "PRECONDITION_FAILED",
                    f"Result {rid} has no exported version to supersede.",
                    "result_id",
                )
            top = max(exported_rows, key=lambda row: row.result_version)
            if draft.predecessor_result_version != top.result_version or top.status == "VOID":
                raise ToolError(
                    "STATE_CONFLICT",
                    f"Result {rid} must name the current exported non-VOID version "
                    f"({top.result_version}) as its predecessor.",
                    "result_id",
                )

        draft.reported_at = _z(now)
        draft.export_state = "EXPORTED"
        self._refresh_result_flags(candidate.lab_results, rid)
        response = self._wire_result(draft)
        self._commit(candidate)
        return response

    @tool
    def prepare_lab_result_correction(
        self,
        result_id: str,
        reason: str,
        value: Optional[float] = None,
        method: Optional[Literal["HPLC", "ELISA", "NIR"]] = None,
    ) -> dict:
        """Prepare a new version that repairs a reported value or method on a result chain.

        The chain's current version must be exported and not VOID, with no draft pending. At least
        one of value or method must be supplied and differ from the current version. result_id,
        sample_order_id, sample_id, lot_id, analyte and unit are never changed; a wrong sample,
        lot, order or analyte requires a VOID and a newly drafted result_id.

        Args:
            result_id: The result chain from list_lab_results.
            reason: Why the reported result is corrected; stored as correction_reason.
            value: Corrected value as a JSON number; omit when only the method changes.
            method: Corrected method, validated for the analyte; omit when only the value changes.

        Returns:
            The unsent CORRECTED draft with the incremented result_version, predecessor_result_version
            naming the current exported version, reported_at null and correction_reason; pass its
            result_id to export_lab_result. Otherwise an error object.
        """
        try:
            return self._prepare_correction(result_id, reason, value, method)
        except ToolError as exc:
            return exc.to_response()

    def _prepare_correction(self, result_id, reason, value, method) -> dict:
        rid = _require_str(result_id, "result_id")
        message = _require_str(reason, "reason")
        candidate = self.config.model_copy(deep=True)
        rows = self._result_rows(candidate.lab_results, rid)
        if not rows:
            raise ToolError(
                "UNKNOWN_RESULT", f"Result {rid} is not known to the lab.", "result_id"
            )
        if any(row.export_state == "DRAFT" for row in rows):
            raise ToolError(
                "STATE_CONFLICT",
                f"Result {rid} already has a pending draft version; export or discard it first.",
                "result_id",
            )
        current = rows[-1]
        if current.export_state != "EXPORTED":
            raise ToolError(
                "STATE_CONFLICT",
                f"Result {rid} version {current.result_version} was never exported; edit the draft "
                "instead.",
                "result_id",
            )
        if current.status == "VOID":
            raise ToolError(
                "STATE_CONFLICT",
                f"Result {rid} version {current.result_version} is VOID and terminal; draft a new "
                "result from a current measurement for the same order and analyte.",
                "result_id",
            )
        if value is None and method is None:
            raise ToolError(
                "INVALID_ARGUMENT",
                "Supply a corrected value, a corrected method, or both.",
                "value",
            )

        reference = self.config.reference_analytes.get(current.analyte)
        new_value = current.value
        if value is not None:
            new_value = _number(
                value, "value", upper=100.0 if current.analyte == "PROTEIN_PCT" else None
            )
        new_method = current.method
        if method is not None:
            chosen = _choice(method, "method", METHOD_CODES)
            if reference is None or chosen not in reference.validated_methods:
                raise ToolError(
                    "INVALID_ARGUMENT",
                    f"Method {chosen} is not validated for analyte {current.analyte}.",
                    "method",
                )
            new_method = chosen
        if new_value == current.value and new_method == current.method:
            raise ToolError(
                "INVALID_ARGUMENT",
                "The corrected value and method match the current exported version.",
                "value",
            )

        version = current.result_version + 1
        row = LabResult(
            result_id=rid,
            result_version=version,
            sample_order_id=current.sample_order_id,
            sample_order_version=current.sample_order_version,
            sample_id=current.sample_id,
            lot_id=current.lot_id,
            analyte=current.analyte,
            value=new_value,
            unit=current.unit,
            method=new_method,
            status="CORRECTED",
            predecessor_result_version=current.result_version,
            reported_at=None,
            export_state="DRAFT",
            is_current=False,
            accession_id=current.accession_id,
            measurement_id=current.measurement_id,
            correction_reason=message,
        )
        candidate.lab_results[_result_key(rid, version)] = row
        self._refresh_result_flags(candidate.lab_results, rid)
        response = self._local_result_row(row)
        self._commit(candidate)
        return response

    @tool
    def prepare_lab_result_void(self, result_id: str, reason: str) -> dict:
        """Prepare the terminal version that retires a reported result.

        The chain's current version must be exported and not VOID, with no draft pending. The new
        draft repeats the last reported value and method because the wire requires them; the VOID
        status alone retires the chain. Nothing may be issued after that VOID version is exported.

        Args:
            result_id: The result chain from list_lab_results.
            reason: Why the result is retired; stored as correction_reason.

        Returns:
            The unsent VOID draft with the incremented result_version, predecessor_result_version
            naming the current exported version, reported_at null and correction_reason; pass its
            result_id to export_lab_result. Otherwise an error object.
        """
        try:
            return self._prepare_void(result_id, reason)
        except ToolError as exc:
            return exc.to_response()

    def _prepare_void(self, result_id, reason) -> dict:
        rid = _require_str(result_id, "result_id")
        message = _require_str(reason, "reason")
        candidate = self.config.model_copy(deep=True)
        rows = self._result_rows(candidate.lab_results, rid)
        if not rows:
            raise ToolError(
                "UNKNOWN_RESULT", f"Result {rid} is not known to the lab.", "result_id"
            )
        if any(row.export_state == "DRAFT" for row in rows):
            raise ToolError(
                "STATE_CONFLICT",
                f"Result {rid} already has a pending draft version; export or discard it first.",
                "result_id",
            )
        current = rows[-1]
        if current.export_state != "EXPORTED":
            raise ToolError(
                "STATE_CONFLICT",
                f"Result {rid} version {current.result_version} was never exported; discard the "
                "draft instead.",
                "result_id",
            )
        if current.status == "VOID":
            raise ToolError(
                "STATE_CONFLICT",
                f"Result {rid} version {current.result_version} is already VOID and terminal.",
                "result_id",
            )

        version = current.result_version + 1
        row = LabResult(
            result_id=rid,
            result_version=version,
            sample_order_id=current.sample_order_id,
            sample_order_version=current.sample_order_version,
            sample_id=current.sample_id,
            lot_id=current.lot_id,
            analyte=current.analyte,
            value=current.value,
            unit=current.unit,
            method=current.method,
            status="VOID",
            predecessor_result_version=current.result_version,
            reported_at=None,
            export_state="DRAFT",
            is_current=False,
            accession_id=current.accession_id,
            measurement_id=current.measurement_id,
            correction_reason=message,
        )
        candidate.lab_results[_result_key(rid, version)] = row
        self._refresh_result_flags(candidate.lab_results, rid)
        response = self._local_result_row(row)
        self._commit(candidate)
        return response

    @tool
    def list_lab_results(
        self,
        result_id: Optional[str] = None,
        sample_order_id: Optional[str] = None,
        sample_id: Optional[str] = None,
        analyte: Optional[Literal["AFLATOXIN_PPB", "VOMITOXIN_PPM", "PROTEIN_PCT"]] = None,
        status: Optional[Literal["FINAL", "CORRECTED", "VOID"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List every stored result version, exported or drafted, highest version first.

        Read-only. Rows carry the wire keys plus sample_order_version, export_state, is_current,
        accession_id, measurement_id and correction_reason; draft rows show reported_at null and
        exported versions stay readable after a correction or void.

        Args:
            result_id: Restrict to one result chain.
            sample_order_id: Restrict to results for one order.
            sample_id: Restrict to results for one elevator sample.
            analyte: Restrict to AFLATOXIN_PPB, VOMITOXIN_PPM or PROTEIN_PCT.
            status: Restrict to FINAL, CORRECTED or VOID.
            current_only: Keep only the highest version per result_id; default false.

        Returns:
            A lab_results array grouped by result_id with version descending inside each chain;
            empty when nothing matches.
        """
        try:
            for value, field in (
                (result_id, "result_id"),
                (sample_order_id, "sample_order_id"),
                (sample_id, "sample_id"),
            ):
                if value is not None:
                    _require_str(value, field)
            if analyte is not None:
                _choice(analyte, "analyte", ANALYTE_CODES)
            if status is not None:
                _choice(status, "status", ("FINAL", "CORRECTED", "VOID"))
        except ToolError as exc:
            return exc.to_response()

        rows = list(self.config.lab_results.values())
        if result_id is not None:
            rows = [row for row in rows if row.result_id == result_id]
        if sample_order_id is not None:
            rows = [row for row in rows if row.sample_order_id == sample_order_id]
        if sample_id is not None:
            rows = [row for row in rows if row.sample_id == sample_id]
        if analyte is not None:
            rows = [row for row in rows if row.analyte == analyte]
        if status is not None:
            rows = [row for row in rows if row.status == status]
        if current_only:
            rows = [row for row in rows if row.is_current]
        rows.sort(key=lambda row: (row.result_id, -row.result_version))
        return {"lab_results": [self._local_result_row(row) for row in rows]}

    @tool
    def list_reference_data(self) -> dict:
        """Return the lab's shipped analyte, instrument and sample-condition catalogue.

        Read-only with no arguments. The catalogue fixes each analyte's unit, validated methods
        and permitted instrument tags, plus the closed sample condition codes; it does not fix
        reporting precision or any acceptance threshold, because threshold decisions belong to the
        elevator and the mill.

        Returns:
            An analytes array of analyte_code, name, unit, validated_methods, instrument_ids and
            note in catalogue order, plus the condition_codes list accepted by
            record_sample_accession.
        """
        codes = list(ANALYTE_CODES)
        for code in sorted(self.config.reference_analytes):
            if code not in codes:
                codes.append(code)
        analytes = []
        for code in codes:
            row = self.config.reference_analytes.get(code)
            if row is None:
                continue
            analytes.append(
                {
                    "analyte_code": row.analyte_code,
                    "name": row.name,
                    "unit": row.unit,
                    "validated_methods": list(row.validated_methods),
                    "instrument_ids": list(row.instrument_ids),
                    "note": row.note,
                }
            )
        return {"analytes": analytes, "condition_codes": list(CONDITION_CODES)}


DATABASE_SCHEMA = [
    ReferenceAnalyte,
    SampleOrder,
    SampleAccession,
    Measurement,
    LabResult,
    CornBeltLabModel,
]

TOOL_CLASS = CornBeltLab
