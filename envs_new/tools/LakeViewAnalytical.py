"""LakeViewAnalytical — Lake View Analytical laboratory manager console.

Frost Ridge Regional Airport 2026-27 aircraft-deicing season glycol-runoff
analytical evidence: airport sample-order receipt, TANK-02 aliquot accessioning,
GLYCOL_PERCENT / BOD5 / PH bench measurements, and versioned FINAL, CORRECTED or
VOID lab-result export to FrostRidgeAirport and CattaraugusWastewater.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from typing import Annotated, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

LAB_ID = "LAKEVIEW-LAB-07"
LOCAL_TZ = ZoneInfo("America/New_York")
ANALYTES: List[str] = ["GLYCOL_PERCENT", "BOD5", "PH"]
REQUESTED_ANALYTES: List[str] = ["GLYCOL_PERCENT", "BOD5", "PH"]
BOD5_HOLDING_TIME = timedelta(hours=48)
GLYCOL_HOLDING_TIME = timedelta(days=14)
BOD5_INCUBATION_TIME = timedelta(days=5)
DEFAULT_CURRENT_TIME = "2026-11-16T14:00:00+00:00"

DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
class _BadArg(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _refuse(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"error": error}


def _parse_instant(text) -> Optional[datetime]:
    if not isinstance(text, str):
        return None
    raw = text.strip()
    if not raw:
        return None
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _local_date(instant: datetime) -> date:
    return instant.astimezone(LOCAL_TZ).date()


def _as_str(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _BadArg("INVALID_ARGUMENT", f"{field} must be a non-empty string.", field)
    return value


def _as_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _BadArg("INVALID_ARGUMENT", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise _BadArg("INVALID_ARGUMENT", f"{field} must be an integer greater than or equal to {minimum}.", field)
    return value


def _as_choice(value, allowed, field: str) -> str:
    if value not in allowed:
        raise _BadArg(
            "INVALID_ARGUMENT",
            f"{field} {value!r} is not supported; accepted values are {', '.join(allowed)}.",
            field,
        )
    return value


def _as_number(value, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _BadArg("INVALID_ARGUMENT", f"{field} must be a number.", field)
    number = float(value)
    if not math.isfinite(number):
        raise _BadArg("INVALID_ARGUMENT", f"{field} must be a finite number.", field)
    return number


def _as_instant(value, field: str, code: str = "INVALID_TIMESTAMP") -> datetime:
    parsed = _parse_instant(value)
    if parsed is None:
        raise _BadArg(
            code,
            f"{field} must be a timezone-aware ISO 8601 instant such as 2026-11-16T09:05:00-05:00.",
            field,
        )
    return parsed


def _num_out(analyte: str, value: float):
    if analyte == "BOD5":
        return int(round(float(value)))
    return float(value)


def _result_signature(results) -> list:
    return [(row.analyte, row.unit, _num_out(row.analyte, row.value)) for row in results]


def _next_id(values, prefix: str) -> str:
    highest = 0
    taken = set(values)
    for value in taken:
        if value.startswith(prefix):
            suffix = value[len(prefix):]
            if suffix.isdigit():
                highest = max(highest, int(suffix))
    candidate = highest + 1
    while f"{prefix}{candidate:04d}" in taken:
        candidate += 1
    return f"{prefix}{candidate:04d}"


def _order_key(sample_order_id: str, version: int) -> str:
    return f"{sample_order_id}@v{version}"


def _result_key(result_id: str, version: int) -> str:
    return f"{result_id}@v{version}"


# ---------------------------------------------------------------------------
# models
# ---------------------------------------------------------------------------
class ReferenceAttributes(BaseModel):
    """Kind-specific validation data carried by a reference row."""

    in_scope: Optional[bool] = None
    unit: Optional[str] = None
    value_type: Optional[str] = None
    min: Optional[float] = None
    max: Optional[float] = None
    method_code: Optional[str] = None
    authorized_analytes: List[str] = Field(default_factory=list)
    starts_on: Optional[str] = None
    ends_on: Optional[str] = None
    timezone: Optional[str] = None


class LabReferenceRow(BaseModel):
    kind: Literal["airport", "site", "pad", "container", "lab", "analyte", "analyst", "season"]
    ref_id: str
    label: str
    attributes: ReferenceAttributes = Field(default_factory=ReferenceAttributes)


class ReceivedSampleOrderWire(BaseModel):
    sample_order_id: str
    sample_order_version: int = Field(ge=1)
    airport_id: str
    site_id: str
    pad_id: str
    container_id: str
    sample_type: Literal["GLYCOL_RUNOFF"]
    source_event_id: str
    source_event_version: int
    collected_at: str
    requested_analytes: List[str]
    status: Literal["SENT", "VOID"]
    supersedes_sample_order_version: Optional[int]


class AnalyteCheck(BaseModel):
    analyte: Literal["GLYCOL_PERCENT", "BOD5", "PH"]
    status: Literal["PASS", "FAIL", "PENDING"]
    reason: Optional[str] = None


class SampleAccession(BaseModel):
    accession_id: str
    sample_order_id: str
    sample_order_version: int
    airport_id: str
    site_id: str
    pad_id: str
    container_id: str
    collected_at: str
    receipt_at: str
    receipt_temp_c: float
    container_condition: Literal["SEALED_INTACT", "SEAL_BROKEN", "LEAKING"]
    observed_volume_ml: int
    analyte_checks: List[AnalyteCheck]
    disposition: Literal["ACCEPTED", "REJECTED"]
    rejection_reasons: List[str] = Field(default_factory=list)
    analyst_id: str
    status: Literal["ACTIVE", "VOID"] = "ACTIVE"


class QcBatch(BaseModel):
    qc_batch_id: str
    method_code: Literal["SM-5210-B"] = "SM-5210-B"
    gga_mg_l: float
    qc_status: Literal["PASSED", "FAILED"]
    analysis_at: str
    analyst_id: str


class BenchMeasurement(BaseModel):
    measurement_id: str
    accession_id: str
    analyte: Literal["GLYCOL_PERCENT", "BOD5", "PH"]
    value: float
    unit: str
    method_code: str
    analyst_id: str
    analysis_at: str
    dilution_factor: float = 1.0
    qc_batch_id: Optional[str] = None
    depletion_mg_l: Optional[float] = None
    residual_do_mg_l: Optional[float] = None
    status: Literal["VALID", "VOID"] = "VALID"
    void_reason: Optional[str] = None


class AnalyteResult(BaseModel):
    analyte: Literal["GLYCOL_PERCENT", "BOD5", "PH"]
    value: float
    unit: str


class LabResultDraft(BaseModel):
    draft_id: str
    result_id: str
    result_version: int = Field(ge=1)
    supersedes_result_version: Optional[int]
    intended_status: Literal["FINAL", "CORRECTED", "VOID"]
    sample_order_id: str
    sample_order_version: int
    accession_id: str
    airport_id: str
    container_id: str
    results: List[AnalyteResult]
    resulted_at: Optional[str] = None


class Delivery(BaseModel):
    recipient: Literal["FrostRidgeAirport", "CattaraugusWastewater"]
    delivered_at: str


class LabResult(BaseModel):
    result_id: str
    result_version: int = Field(ge=1)
    lab_id: str = LAB_ID
    sample_order_id: str
    sample_order_version: int
    airport_id: str
    container_id: str
    results: List[AnalyteResult]
    status: Literal["FINAL", "CORRECTED", "VOID"]
    resulted_at: str
    supersedes_result_version: Optional[int]
    accession_id: str
    deliveries: List[Delivery] = Field(default_factory=list)


def _default_reference_rows() -> Dict[str, LabReferenceRow]:
    rows = [
        LabReferenceRow(kind="airport", ref_id="FRR-2026", label="Frost Ridge Regional Airport"),
        LabReferenceRow(kind="site", ref_id="FRR-APRON-3", label="Apron 3 Deicing Pad"),
        LabReferenceRow(kind="pad", ref_id="PAD-A", label="Pad A"),
        LabReferenceRow(kind="pad", ref_id="PAD-B", label="Pad B"),
        LabReferenceRow(
            kind="container",
            ref_id="TANK-02",
            label="Glycol runoff tank",
            attributes=ReferenceAttributes(in_scope=True),
        ),
        LabReferenceRow(
            kind="container",
            ref_id="TANK-03",
            label="Stormwater holding tank",
            attributes=ReferenceAttributes(in_scope=False),
        ),
        LabReferenceRow(kind="lab", ref_id=LAB_ID, label="Lake View Analytical"),
        LabReferenceRow(
            kind="analyte",
            ref_id="GLYCOL_PERCENT",
            label="Glycol percent by volume",
            attributes=ReferenceAttributes(
                unit="percent", value_type="decimal", min=0.0, max=100.0, method_code="GC-FID-DAI"
            ),
        ),
        LabReferenceRow(
            kind="analyte",
            ref_id="BOD5",
            label="Biochemical oxygen demand, 5 day",
            attributes=ReferenceAttributes(
                unit="mg/L", value_type="integer", min=0.0, method_code="SM-5210-B"
            ),
        ),
        LabReferenceRow(
            kind="analyte",
            ref_id="PH",
            label="pH, electrometric",
            attributes=ReferenceAttributes(
                unit="pH", value_type="decimal", min=0.0, max=14.0, method_code="SM-4500-H-B"
            ),
        ),
        LabReferenceRow(
            kind="analyst",
            ref_id="ANA-LV-01",
            label="Analyst of record ANA-LV-01",
            attributes=ReferenceAttributes(authorized_analytes=list(ANALYTES)),
        ),
        LabReferenceRow(
            kind="analyst",
            ref_id="ANA-LV-02",
            label="Analyst of record ANA-LV-02",
            attributes=ReferenceAttributes(authorized_analytes=list(ANALYTES)),
        ),
        LabReferenceRow(
            kind="season",
            ref_id="SEASON-2026-27",
            label="2026-27 deicing season",
            attributes=ReferenceAttributes(
                starts_on="2026-11-01", ends_on="2027-03-31", timezone="America/New_York"
            ),
        ),
    ]
    return {row.ref_id: row for row in rows}


class LakeViewAnalyticalConfig(BaseModel):
    current_time: str = DEFAULT_CURRENT_TIME
    reference_rows: Dict[str, LabReferenceRow] = Field(default_factory=_default_reference_rows)
    sample_orders: Dict[str, ReceivedSampleOrderWire] = Field(default_factory=dict)
    accessions: Dict[str, SampleAccession] = Field(default_factory=dict)
    qc_batches: Dict[str, QcBatch] = Field(default_factory=dict)
    measurements: Dict[str, BenchMeasurement] = Field(default_factory=dict)
    result_drafts: Dict[str, LabResultDraft] = Field(default_factory=dict)
    lab_results: Dict[str, LabResult] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    ReferenceAttributes,
    LabReferenceRow,
    ReceivedSampleOrderWire,
    AnalyteCheck,
    SampleAccession,
    QcBatch,
    BenchMeasurement,
    AnalyteResult,
    LabResultDraft,
    Delivery,
    LabResult,
    LakeViewAnalyticalConfig,
]


AUTHORING_POLICY = {
    "seed": ["/sample_orders"],
    "advance": ["/sample_orders"],
    "protected": [
        "/current_time",
        "/reference_rows",
        "/sample_orders/*/sample_order_id",
        "/sample_orders/*/sample_order_version",
        "/sample_orders/*/airport_id",
        "/sample_orders/*/collected_at",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check lab-side domain invariants on an authored state. Read-only."""
    orders = after.get("sample_orders") or {}
    seen = {}
    for wire in orders.values():
        order_id = wire.get("sample_order_id")
        version = wire.get("sample_order_version")
        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            raise ValueError(
                f"sample order {order_id} has version {version!r}; accepted values are integers >= 1"
            )
        if wire.get("sample_type") != "GLYCOL_RUNOFF":
            raise ValueError(
                f"sample order {order_id} version {version} has sample_type "
                f"{wire.get('sample_type')!r}; the accepted value is 'GLYCOL_RUNOFF'"
            )
        if list(wire.get("requested_analytes") or []) != REQUESTED_ANALYTES:
            raise ValueError(
                f"sample order {order_id} version {version} has requested_analytes "
                f"{wire.get('requested_analytes')!r}; the accepted value is {REQUESTED_ANALYTES}"
            )
        if wire.get("status") not in ("SENT", "VOID"):
            raise ValueError(
                f"sample order {order_id} version {version} has status {wire.get('status')!r}; "
                "accepted values are 'SENT' or 'VOID'"
            )
        supersedes = wire.get("supersedes_sample_order_version")
        if version == 1 and supersedes is not None:
            raise ValueError(
                f"sample order {order_id} version 1 names predecessor {supersedes!r}; "
                "version 1 must name null"
            )
        if version > 1 and supersedes != version - 1:
            raise ValueError(
                f"sample order {order_id} version {version} names predecessor {supersedes!r}; "
                f"the accepted value is {version - 1}"
            )
        if (order_id, version) in seen:
            raise ValueError(
                f"sample order {order_id} version {version} appears more than once; "
                "one row per business identifier and version"
            )
        seen[(order_id, version)] = wire

    per_business: Dict[str, List[int]] = {}
    for (order_id, version), wire in seen.items():
        if wire.get("status") == "VOID":
            per_business.setdefault(order_id, []).append(version)
    for order_id, void_versions in per_business.items():
        first_void = min(void_versions)
        newer = [v for (oid, v) in seen if oid == order_id and v > first_void]
        if newer:
            raise ValueError(
                f"sample order {order_id} version {first_void} is VOID and terminal, but versions "
                f"{sorted(newer)} also exist; the VOID must be the newest version of {order_id}"
            )

    accessions = after.get("accessions") or {}
    for accession_id, accession in accessions.items():
        pair = (accession.get("sample_order_id"), accession.get("sample_order_version"))
        if pair not in seen:
            raise ValueError(
                f"accession {accession_id} references sample order {pair[0]} version {pair[1]} "
                "which is not present in /sample_orders"
            )
    for measurement_id, measurement in (after.get("measurements") or {}).items():
        if measurement.get("accession_id") not in accessions:
            raise ValueError(
                f"measurement {measurement_id} references accession {measurement.get('accession_id')} "
                "which is not present in /accessions"
            )
    for draft_id, draft in (after.get("result_drafts") or {}).items():
        if draft.get("accession_id") not in accessions:
            raise ValueError(
                f"draft {draft_id} references accession {draft.get('accession_id')} "
                "which is not present in /accessions"
            )
    result_keys = set()
    for result in (after.get("lab_results") or {}).values():
        if result.get("accession_id") not in accessions:
            raise ValueError(
                f"result {result.get('result_id')} version {result.get('result_version')} references "
                f"accession {result.get('accession_id')} which is not present in /accessions"
            )
        pair = (result.get("result_id"), result.get("result_version"))
        if pair in result_keys:
            raise ValueError(
                f"result {pair[0]} version {pair[1]} appears more than once; one row per result version"
            )
        result_keys.add(pair)


def advance(state: dict, new_time: str) -> dict:
    """Runtime clock hook: the lab has no local time-driven transitions."""
    parsed = _parse_instant(new_time)
    if parsed is None:
        return state
    updated = dict(state)
    updated["current_time"] = new_time.strip()
    return updated


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
class LakeViewAnalytical:
    """Laboratory manager console for Lake View Analytical (LAKEVIEW-LAB-07)."""

    def __init__(self, config: dict):
        self.config = LakeViewAnalyticalConfig(**config)

    # -- internal helpers ---------------------------------------------------
    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            parsed = _parse_instant(DEFAULT_CURRENT_TIME)
        return parsed

    def _now_text(self) -> str:
        return self.config.current_time

    def _install(self, candidate: "LakeViewAnalyticalConfig") -> Optional[dict]:
        try:
            validated = LakeViewAnalyticalConfig(**candidate.model_dump())
        except ValidationError as exc:
            first = exc.errors()[0] if exc.errors() else {}
            message = str(first.get("msg", "invalid state"))
            return _refuse("STATE_VALIDATION_FAILED", f"The resulting state failed validation: {message}"[:300])
        self.config = validated
        return None

    def _season_window(self):
        row = self.config.reference_rows.get("SEASON-2026-27")
        if row is not None and row.kind == "season" and row.attributes.starts_on and row.attributes.ends_on:
            return date.fromisoformat(row.attributes.starts_on), date.fromisoformat(row.attributes.ends_on)
        return date(2026, 11, 1), date(2027, 3, 31)

    def _ref_row(self, kind: str, ref_id: str) -> Optional[LabReferenceRow]:
        row = self.config.reference_rows.get(ref_id)
        if row is None or row.kind != kind:
            return None
        return row

    def _analyte_attributes(self, analyte: str) -> Optional[ReferenceAttributes]:
        row = self._ref_row("analyte", analyte)
        return row.attributes if row is not None else None

    def _analyst_authorized(self, analyst_id: str, analyte: Optional[str] = None) -> bool:
        row = self._ref_row("analyst", analyst_id)
        if row is None:
            return False
        if analyte is None:
            return True
        return analyte in row.attributes.authorized_analytes

    def _order_rows(self, sample_order_id: str) -> List[ReceivedSampleOrderWire]:
        rows = [w for w in self.config.sample_orders.values() if w.sample_order_id == sample_order_id]
        rows.sort(key=lambda w: w.sample_order_version)
        return rows

    def _order_row(self, sample_order_id: str, version: int) -> Optional[ReceivedSampleOrderWire]:
        return self.config.sample_orders.get(_order_key(sample_order_id, version))

    def _order_has_void(self, sample_order_id: str) -> bool:
        return any(w.status == "VOID" for w in self._order_rows(sample_order_id))

    def _order_problem(self, sample_order_id: str, version: int) -> Optional[str]:
        row = self._order_row(sample_order_id, version)
        if row is None:
            return "SAMPLE_ORDER_NOT_FOUND"
        if row.status != "SENT":
            return "SAMPLE_ORDER_VERSION_VOID"
        if self._order_has_void(sample_order_id):
            return "SAMPLE_ORDER_TERMINAL_VOID"
        return None

    def _accession_problem(self, accession_id: str) -> Optional[str]:
        accession = self.config.accessions.get(accession_id)
        if accession is None:
            return "ACCESSION_NOT_FOUND"
        if accession.status != "ACTIVE" or accession.disposition != "ACCEPTED":
            return "ACCESSION_NOT_USABLE"
        return None

    def _result_rows(self, result_id: str) -> List[LabResult]:
        rows = [r for r in self.config.lab_results.values() if r.result_id == result_id]
        rows.sort(key=lambda r: r.result_version)
        return rows

    def _result_current(self, result_id: str) -> Optional[LabResult]:
        rows = [r for r in self._result_rows(result_id) if r.status != "VOID"]
        if not rows:
            return None
        return max(rows, key=lambda r: r.result_version)

    def _result_has_void(self, result_id: str) -> bool:
        return any(r.status == "VOID" for r in self._result_rows(result_id))

    def _has_current_result_for_accession(self, accession_id: str) -> bool:
        for result in self.config.lab_results.values():
            if result.accession_id != accession_id or result.status == "VOID":
                continue
            if not self._result_has_void(result.result_id):
                return True
        return False

    def _accession_measurements(self, accession_id: str) -> List[BenchMeasurement]:
        rows = [m for m in self.config.measurements.values() if m.accession_id == accession_id]
        rows.sort(key=lambda m: m.measurement_id)
        return rows

    def _valid_measurement(self, accession_id: str, analyte: str) -> Optional[BenchMeasurement]:
        for measurement in self._accession_measurements(accession_id):
            if measurement.analyte == analyte and measurement.status == "VALID":
                return measurement
        return None

    def _build_results(self, accession_id: str) -> Optional[List[AnalyteResult]]:
        results: List[AnalyteResult] = []
        for analyte in ANALYTES:
            measurement = self._valid_measurement(accession_id, analyte)
            if measurement is None:
                return None
            results.append(
                AnalyteResult(analyte=analyte, value=measurement.value, unit=measurement.unit)
            )
        return results

    def _draft_gate(self, draft: LabResultDraft) -> List[str]:
        errors: List[str] = []
        result_id = draft.result_id
        rows = self._result_rows(result_id)
        current = self._result_current(result_id)
        terminal_void = self._result_has_void(result_id)

        if draft.intended_status == "FINAL":
            if draft.result_version != 1:
                errors.append("FINAL_VERSION_MUST_BE_1")
            if rows:
                errors.append("RESULT_ID_ALREADY_EXISTS")
        else:
            if terminal_void:
                errors.append("RESULT_TERMINAL_VOID")
            if current is None:
                errors.append("RESULT_PREDECESSOR_MISSING")
            else:
                if current.result_version != draft.supersedes_result_version:
                    errors.append("STALE_PREDECESSOR_VERSION")
                if draft.result_version != current.result_version + 1:
                    errors.append("VERSION_NOT_NEXT")

        if draft.intended_status in ("FINAL", "CORRECTED"):
            accession_problem = self._accession_problem(draft.accession_id)
            if accession_problem:
                errors.append(accession_problem)
            order_problem = self._order_problem(draft.sample_order_id, draft.sample_order_version)
            if order_problem:
                errors.append(order_problem)
            built = self._build_results(draft.accession_id)
            if built is None:
                errors.append("MEASUREMENTS_INCOMPLETE")
            elif _result_signature(built) != _result_signature(draft.results):
                errors.append("DRAFT_RESULTS_STALE")
            order = self._order_row(draft.sample_order_id, draft.sample_order_version)
            collected = _parse_instant(order.collected_at) if order is not None else None
            if collected is None:
                errors.append("COLLECTED_AT_INVALID")
            elif self._now() < collected + BOD5_INCUBATION_TIME:
                errors.append("BOD5_INCUBATION_INCOMPLETE")
        else:
            if draft.resulted_at is None:
                errors.append("RESULTED_AT_MISSING")

        return errors

    # -- serializers --------------------------------------------------------
    def _order_view(self, row: ReceivedSampleOrderWire) -> dict:
        return {
            "sample_order_id": row.sample_order_id,
            "sample_order_version": row.sample_order_version,
            "airport_id": row.airport_id,
            "site_id": row.site_id,
            "pad_id": row.pad_id,
            "container_id": row.container_id,
            "sample_type": row.sample_type,
            "source_event_id": row.source_event_id,
            "source_event_version": row.source_event_version,
            "collected_at": row.collected_at,
            "requested_analytes": list(row.requested_analytes),
            "status": row.status,
            "supersedes_sample_order_version": row.supersedes_sample_order_version,
        }

    def _measurement_view(self, measurement: BenchMeasurement) -> dict:
        return {
            "measurement_id": measurement.measurement_id,
            "accession_id": measurement.accession_id,
            "analyte": measurement.analyte,
            "value": _num_out(measurement.analyte, measurement.value),
            "unit": measurement.unit,
            "method_code": measurement.method_code,
            "analyst_id": measurement.analyst_id,
            "analysis_at": measurement.analysis_at,
            "dilution_factor": measurement.dilution_factor,
            "qc_batch_id": measurement.qc_batch_id,
            "depletion_mg_l": measurement.depletion_mg_l,
            "residual_do_mg_l": measurement.residual_do_mg_l,
            "status": measurement.status,
            "void_reason": measurement.void_reason,
        }

    def _accession_view(self, accession: SampleAccession) -> dict:
        return {
            "accession_id": accession.accession_id,
            "sample_order_id": accession.sample_order_id,
            "sample_order_version": accession.sample_order_version,
            "airport_id": accession.airport_id,
            "site_id": accession.site_id,
            "pad_id": accession.pad_id,
            "container_id": accession.container_id,
            "collected_at": accession.collected_at,
            "receipt_at": accession.receipt_at,
            "receipt_temp_c": accession.receipt_temp_c,
            "container_condition": accession.container_condition,
            "observed_volume_ml": accession.observed_volume_ml,
            "analyte_checks": [
                {"analyte": check.analyte, "status": check.status, "reason": check.reason}
                for check in accession.analyte_checks
            ],
            "disposition": accession.disposition,
            "rejection_reasons": list(accession.rejection_reasons),
            "analyst_id": accession.analyst_id,
            "status": accession.status,
            "measurements": [
                self._measurement_view(m) for m in self._accession_measurements(accession.accession_id)
            ],
        }

    def _qc_view(self, batch: QcBatch) -> dict:
        return {
            "qc_batch_id": batch.qc_batch_id,
            "method_code": batch.method_code,
            "gga_mg_l": batch.gga_mg_l,
            "qc_status": batch.qc_status,
            "analysis_at": batch.analysis_at,
            "analyst_id": batch.analyst_id,
        }

    def _draft_view(self, draft: LabResultDraft) -> dict:
        return {
            "draft_id": draft.draft_id,
            "result_id": draft.result_id,
            "result_version": draft.result_version,
            "supersedes_result_version": draft.supersedes_result_version,
            "intended_status": draft.intended_status,
            "sample_order_id": draft.sample_order_id,
            "sample_order_version": draft.sample_order_version,
            "accession_id": draft.accession_id,
            "airport_id": draft.airport_id,
            "container_id": draft.container_id,
            "results": [
                {
                    "analyte": row.analyte,
                    "value": _num_out(row.analyte, row.value),
                    "unit": row.unit,
                }
                for row in draft.results
            ],
            "resulted_at": draft.resulted_at,
        }

    def _wire_view(self, result: LabResult) -> dict:
        return {
            "result_id": result.result_id,
            "result_version": result.result_version,
            "lab_id": result.lab_id,
            "sample_order_id": result.sample_order_id,
            "sample_order_version": result.sample_order_version,
            "airport_id": result.airport_id,
            "container_id": result.container_id,
            "results": [
                {
                    "analyte": row.analyte,
                    "value": _num_out(row.analyte, row.value),
                    "unit": row.unit,
                }
                for row in result.results
            ],
            "status": result.status,
            "resulted_at": result.resulted_at,
            "supersedes_result_version": result.supersedes_result_version,
        }

    def _result_view(self, result: LabResult) -> dict:
        payload = self._wire_view(result)
        payload["accession_id"] = result.accession_id
        current = self._result_current(result.result_id)
        payload["is_current_non_void"] = bool(
            current is not None
            and current.result_version == result.result_version
            and result.status != "VOID"
        )
        payload["business_terminal_void"] = self._result_has_void(result.result_id)
        payload["deliveries"] = [
            {"recipient": delivery.recipient, "delivered_at": delivery.delivered_at}
            for delivery in result.deliveries
        ]
        return payload

    def _paginate(self, rows: List[dict], limit: int, offset: int) -> dict:
        total = len(rows)
        window = rows[offset:offset + limit]
        return {"items": window, "total": total, "limit": limit, "offset": offset}

    # -- tools --------------------------------------------------------------
    @tool
    def import_sample_order(
        self,
        sample_order_id: str,
        sample_order_version: int,
        airport_id: str,
        site_id: str,
        pad_id: str,
        container_id: str,
        sample_type: Literal["GLYCOL_RUNOFF"],
        source_event_id: str,
        source_event_version: int,
        collected_at: DateTimeStr,
        requested_analytes: List[str],
        status: Literal["SENT", "VOID"],
        supersedes_sample_order_version: Optional[int],
    ) -> dict:
        """Receive and preserve one airport sample-order wire version.

        The received order is stored verbatim and never updated. An exact duplicate of the same
        sample-order ID and version is refused, any version above a VOID version is refused, and a
        VOID version must be newer than every existing version of that sample-order ID.

        Args:
            sample_order_id: Exact sample-order business identifier from the airport wire.
            sample_order_version: Integer version of the order; 1 or greater.
            airport_id: Airport reference identifier (FRR-2026).
            site_id: Site reference identifier (FRR-APRON-3).
            pad_id: Pad reference identifier (PAD-A or PAD-B).
            container_id: Container reference identifier; TANK-02 is the only accessioned container, TANK-03 is stored but cannot be accessioned.
            sample_type: GLYCOL_RUNOFF only.
            source_event_id: Opaque deicing-event reference, stored verbatim and never validated.
            source_event_version: Opaque deicing-event version, stored verbatim.
            collected_at: Timezone-aware ISO 8601 collection instant; its America/New_York date must fall inside 2026-11-01 through 2027-03-31.
            requested_analytes: Exactly GLYCOL_PERCENT, BOD5, PH in that order.
            status: SENT, or VOID which is terminal for the business identifier.
            supersedes_sample_order_version: Null on version 1, otherwise the immediate predecessor version.

        Returns:
            The 13 stored wire fields unchanged, ready for record_sample_accession, or an error object with code, message and field and no state change.
        """
        try:
            sample_order_id = _as_str(sample_order_id, "sample_order_id")
            sample_order_version = _as_int(sample_order_version, "sample_order_version", minimum=1)
            airport_id = _as_str(airport_id, "airport_id")
            site_id = _as_str(site_id, "site_id")
            pad_id = _as_str(pad_id, "pad_id")
            container_id = _as_str(container_id, "container_id")
            if sample_type != "GLYCOL_RUNOFF":
                raise _BadArg("INVALID_SAMPLE_TYPE", "sample_type must be GLYCOL_RUNOFF.", "sample_type")
            source_event_id = _as_str(source_event_id, "source_event_id")
            source_event_version = _as_int(source_event_version, "source_event_version")
            collected = _as_instant(collected_at, "collected_at", code="INVALID_COLLECTED_AT")
            if not isinstance(requested_analytes, list) or list(requested_analytes) != REQUESTED_ANALYTES:
                raise _BadArg(
                    "INVALID_REQUESTED_ANALYTES",
                    "requested_analytes must be exactly [GLYCOL_PERCENT, BOD5, PH] in that order.",
                    "requested_analytes",
                )
            if status not in ("SENT", "VOID"):
                raise _BadArg("INVALID_STATUS", "status must be SENT or VOID.", "status")
            if supersedes_sample_order_version is not None:
                supersedes_sample_order_version = _as_int(
                    supersedes_sample_order_version, "supersedes_sample_order_version", minimum=1
                )
        except _BadArg as exc:
            return _refuse(exc.code, exc.message, exc.field)

        for field_name, kind, value in (
            ("airport_id", "airport", airport_id),
            ("site_id", "site", site_id),
            ("pad_id", "pad", pad_id),
            ("container_id", "container", container_id),
        ):
            if self._ref_row(kind, value) is None:
                return _refuse(
                    "UNKNOWN_REFERENCE",
                    f"{field_name} {value} is not a known {kind} reference identifier; "
                    "list_reference_data returns the accepted values.",
                    field_name,
                )

        season_start, season_end = self._season_window()
        local_day = _local_date(collected)
        if local_day < season_start or local_day > season_end:
            return _refuse(
                "COLLECTED_OUTSIDE_SEASON",
                f"collected_at falls on {local_day.isoformat()} in America/New_York; the program season is "
                f"{season_start.isoformat()} through {season_end.isoformat()}.",
                "collected_at",
            )

        if sample_order_version == 1 and supersedes_sample_order_version is not None:
            return _refuse(
                "INVALID_SUPERSEDES_VERSION",
                "supersedes_sample_order_version must be null on version 1.",
                "supersedes_sample_order_version",
            )
        if sample_order_version > 1 and supersedes_sample_order_version != sample_order_version - 1:
            return _refuse(
                "INVALID_SUPERSEDES_VERSION",
                f"supersedes_sample_order_version must be {sample_order_version - 1} on version "
                f"{sample_order_version}.",
                "supersedes_sample_order_version",
            )

        existing = self._order_rows(sample_order_id)
        if any(row.sample_order_version == sample_order_version for row in existing):
            return _refuse(
                "DUPLICATE_SAMPLE_ORDER",
                f"Sample order {sample_order_id} version {sample_order_version} already exists.",
                "sample_order_version",
            )
        if any(row.status == "VOID" for row in existing):
            return _refuse(
                "SAMPLE_ORDER_VOID_TERMINAL",
                f"Sample order {sample_order_id} already holds a VOID version, which is terminal; "
                "no further version is accepted for this sample_order_id.",
                "sample_order_version",
            )
        if status == "VOID" and existing:
            newest = max(row.sample_order_version for row in existing)
            if sample_order_version <= newest:
                return _refuse(
                    "VOID_VERSION_NOT_NEWEST",
                    f"A VOID version must be newer than every stored version; {sample_order_id} already "
                    f"holds version {newest}, so the VOID must be version {newest + 1} or later.",
                    "sample_order_version",
                )

        record = ReceivedSampleOrderWire(
            sample_order_id=sample_order_id,
            sample_order_version=sample_order_version,
            airport_id=airport_id,
            site_id=site_id,
            pad_id=pad_id,
            container_id=container_id,
            sample_type=sample_type,
            source_event_id=source_event_id,
            source_event_version=source_event_version,
            collected_at=collected_at,
            requested_analytes=list(requested_analytes),
            status=status,
            supersedes_sample_order_version=supersedes_sample_order_version,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.sample_orders[_order_key(sample_order_id, sample_order_version)] = record
        error = self._install(candidate)
        if error is not None:
            return error
        return self._order_view(
            self.config.sample_orders[_order_key(sample_order_id, sample_order_version)]
        )

    @tool
    def list_received_sample_orders(
        self,
        sample_order_id: Optional[str] = None,
        sample_order_version: Optional[int] = None,
        status: Optional[Literal["SENT", "VOID"]] = None,
        container_id: Optional[str] = None,
        collected_from: Optional[DateTimeStr] = None,
        collected_to: Optional[DateTimeStr] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List received sample-order versions with every wire field and currentness flags.

        Rows are ordered by sample_order_id then version ascending. is_current_non_void marks the
        highest non-VOID version of a business identifier; business_terminal_void marks a business
        identifier that holds a VOID version. Reads never change state.

        Args:
            sample_order_id: Optional exact sample-order business identifier filter.
            sample_order_version: Optional exact sample-order version filter.
            status: Optional wire status filter, SENT or VOID.
            container_id: Optional exact container identifier filter.
            collected_from: Optional inclusive lower bound on collected_at (timezone-aware ISO 8601).
            collected_to: Optional inclusive upper bound on collected_at (timezone-aware ISO 8601).
            limit: Maximum number of rows to return; defaults to 50.
            offset: Number of rows to skip; defaults to 0.

        Returns:
            items with the 13 wire fields plus is_current_non_void and business_terminal_void, and the total row count for the filters.
        """
        try:
            limit = _as_int(limit, "limit", minimum=0)
            offset = _as_int(offset, "offset", minimum=0)
            lower = _as_instant(collected_from, "collected_from") if collected_from is not None else None
            upper = _as_instant(collected_to, "collected_to") if collected_to is not None else None
            if status is not None:
                _as_choice(status, ("SENT", "VOID"), "status")
        except _BadArg as exc:
            return _refuse(exc.code, exc.message, exc.field)

        aggregates: Dict[str, List[ReceivedSampleOrderWire]] = {}
        for row in self.config.sample_orders.values():
            aggregates.setdefault(row.sample_order_id, []).append(row)

        current_version: Dict[str, int] = {}
        terminal_void: Dict[str, bool] = {}
        for order_id, rows in aggregates.items():
            non_void = [row.sample_order_version for row in rows if row.status != "VOID"]
            if non_void:
                current_version[order_id] = max(non_void)
            terminal_void[order_id] = any(row.status == "VOID" for row in rows)

        items = []
        for row in self.config.sample_orders.values():
            if sample_order_id is not None and row.sample_order_id != sample_order_id:
                continue
            if sample_order_version is not None and row.sample_order_version != sample_order_version:
                continue
            if status is not None and row.status != status:
                continue
            if container_id is not None and row.container_id != container_id:
                continue
            if lower is not None or upper is not None:
                parsed = _parse_instant(row.collected_at)
                if parsed is None:
                    continue
                if lower is not None and parsed < lower:
                    continue
                if upper is not None and parsed > upper:
                    continue
            payload = self._order_view(row)
            payload["is_current_non_void"] = current_version.get(row.sample_order_id) == row.sample_order_version
            payload["business_terminal_void"] = terminal_void.get(row.sample_order_id, False)
            items.append(payload)

        items.sort(key=lambda item: (item["sample_order_id"], item["sample_order_version"]))
        return self._paginate(items, limit, offset)

    @tool
    def record_sample_accession(
        self,
        sample_order_id: str,
        sample_order_version: int,
        receipt_at: DateTimeStr,
        receipt_temp_c: float,
        container_condition: Literal["SEALED_INTACT", "SEAL_BROKEN", "LEAKING"],
        observed_volume_ml: int,
        analyst_id: str,
    ) -> dict:
        """Record the lab's receipt of one aliquot against an exact received sample-order version.

        The disposition is computed, not chosen: 2.0-6.0 degrees Celsius and SEALED_INTACT are
        required, BOD5 must be within 48 hours and glycol within the 14-day simulator QA window of
        collection. A REJECTED accession is a stored outcome and cannot source measurements.

        Args:
            sample_order_id: Exact received sample-order business identifier.
            sample_order_version: Exact received sample-order version to accession.
            receipt_at: Timezone-aware ISO 8601 receipt instant; not after current_time and not before collected_at.
            receipt_temp_c: Representative-container temperature in degrees Celsius to one decimal; 2.0 through 6.0 is accepted.
            container_condition: SEALED_INTACT, SEAL_BROKEN or LEAKING; only SEALED_INTACT is accepted.
            observed_volume_ml: Observed aliquot volume in millilitres; must be positive.
            analyst_id: Analyst of record, an analyst ref_id returned by list_reference_data.

        Returns:
            The accession with accession_id, analyte_checks, disposition and rejection_reasons; an ACTIVE ACCEPTED accession can be measured.
        """
        try:
            sample_order_id = _as_str(sample_order_id, "sample_order_id")
            sample_order_version = _as_int(sample_order_version, "sample_order_version", minimum=1)
            receipt = _as_instant(receipt_at, "receipt_at", code="INVALID_RECEIPT_AT")
            temperature = _as_number(receipt_temp_c, "receipt_temp_c")
            if container_condition not in ("SEALED_INTACT", "SEAL_BROKEN", "LEAKING"):
                raise _BadArg(
                    "INVALID_CONTAINER_CONDITION",
                    "container_condition must be SEALED_INTACT, SEAL_BROKEN or LEAKING.",
                    "container_condition",
                )
            observed_volume_ml = _as_int(observed_volume_ml, "observed_volume_ml", minimum=1)
            analyst_id = _as_str(analyst_id, "analyst_id")
        except _BadArg as exc:
            return _refuse(exc.code, exc.message, exc.field)

        scaled = temperature * 10.0
        if abs(scaled - round(scaled)) > 1e-9:
            return _refuse(
                "INVALID_TEMPERATURE_PRECISION",
                f"receipt_temp_c {temperature} is not supplied to one decimal; accepted values look like 4.2.",
                "receipt_temp_c",
            )

        order = self._order_row(sample_order_id, sample_order_version)
        if order is None:
            return _refuse(
                "SAMPLE_ORDER_NOT_FOUND",
                f"Sample order {sample_order_id} version {sample_order_version} has not been received.",
                "sample_order_version",
            )
        if order.status != "SENT":
            return _refuse(
                "SAMPLE_ORDER_VERSION_VOID",
                f"Sample order {sample_order_id} version {sample_order_version} is VOID and cannot be accessioned.",
                "sample_order_version",
            )
        if self._order_has_void(sample_order_id):
            return _refuse(
                "SAMPLE_ORDER_TERMINAL_VOID",
                f"Sample order {sample_order_id} holds a terminal VOID version; no accession can be opened.",
                "sample_order_id",
            )

        container = self._ref_row("container", order.container_id)
        if container is None or not container.attributes.in_scope:
            return _refuse(
                "CONTAINER_OUT_OF_SCOPE",
                f"Container {order.container_id} is outside the lab's analytical scope; TANK-02 is the only accessioned container.",
                "container_id",
            )

        collected = _parse_instant(order.collected_at)
        if collected is None:
            return _refuse(
                "COLLECTED_AT_INVALID",
                f"Sample order {sample_order_id} version {sample_order_version} has an unreadable collected_at.",
                "sample_order_id",
            )
        if receipt < collected:
            return _refuse(
                "RECEIPT_BEFORE_COLLECTION",
                f"receipt_at {receipt_at} precedes the order's collected_at {order.collected_at}.",
                "receipt_at",
            )
        if receipt > self._now():
            return _refuse(
                "RECEIPT_IN_FUTURE",
                f"receipt_at {receipt_at} is after current_time {self._now_text()}.",
                "receipt_at",
            )

        if not self._analyst_authorized(analyst_id):
            return _refuse(
                "ANALYST_NOT_FOUND",
                f"Analyst {analyst_id} is not on the lab roster; list_reference_data with kind analyst returns the roster.",
                "analyst_id",
            )

        for accession in self.config.accessions.values():
            if (
                accession.sample_order_id == sample_order_id
                and accession.sample_order_version == sample_order_version
                and accession.status == "ACTIVE"
                and accession.disposition == "ACCEPTED"
            ):
                return _refuse(
                    "ACCESSION_EXISTS",
                    f"Sample order {sample_order_id} version {sample_order_version} already has active accepted "
                    f"accession {accession.accession_id}.",
                    "sample_order_version",
                )

        elapsed = receipt - collected
        bod5_ok = elapsed <= BOD5_HOLDING_TIME
        glycol_ok = elapsed <= GLYCOL_HOLDING_TIME
        checks = [
            AnalyteCheck(
                analyte="GLYCOL_PERCENT",
                status="PASS" if glycol_ok else "FAIL",
                reason=None if glycol_ok else "GLYCOL_HOLDING_TIME_14D_EXCEEDED",
            ),
            AnalyteCheck(
                analyte="BOD5",
                status="PASS" if bod5_ok else "FAIL",
                reason=None if bod5_ok else "BOD5_HOLDING_TIME_48H_EXCEEDED",
            ),
            AnalyteCheck(analyte="PH", status="PENDING", reason="SAME_DAY_MEASUREMENT_REQUIRED"),
        ]
        reasons: List[str] = []
        if not (2.0 <= temperature <= 6.0):
            reasons.append("RECEIPT_TEMPERATURE_OUT_OF_RANGE")
        if container_condition != "SEALED_INTACT":
            reasons.append("CONTAINER_SEAL_COMPROMISED")
        if not bod5_ok:
            reasons.append("BOD5_HOLDING_TIME_EXCEEDED")
        if not glycol_ok:
            reasons.append("GLYCOL_HOLDING_TIME_EXCEEDED")

        accession_id = _next_id(self.config.accessions.keys(), "ACC-2026-")
        accession = SampleAccession(
            accession_id=accession_id,
            sample_order_id=order.sample_order_id,
            sample_order_version=order.sample_order_version,
            airport_id=order.airport_id,
            site_id=order.site_id,
            pad_id=order.pad_id,
            container_id=order.container_id,
            collected_at=order.collected_at,
            receipt_at=receipt_at,
            receipt_temp_c=temperature,
            container_condition=container_condition,
            observed_volume_ml=observed_volume_ml,
            analyte_checks=checks,
            disposition="ACCEPTED" if not reasons else "REJECTED",
            rejection_reasons=reasons,
            analyst_id=analyst_id,
            status="ACTIVE",
        )
        candidate = self.config.model_copy(deep=True)
        candidate.accessions[accession_id] = accession
        error = self._install(candidate)
        if error is not None:
            return error
        return self._accession_view(self.config.accessions[accession_id])

    @tool
    def void_sample_accession(self, accession_id: str) -> dict:
        """Terminally void an ACTIVE accession whose container, order, aliquot or receipt data is wrong.

        Voiding sets the accession VOID, voids its VALID measurements with reason ACCESSION_VOIDED and
        discards dependent unsent FINAL and CORRECTED drafts; unsent VOID withdrawal drafts and every
        already exported lab result are left intact.

        Args:
            accession_id: Local accession identifier returned by record_sample_accession or list_accessions.

        Returns:
            accession_id with status VOID plus voided_measurement_ids and discarded_draft_ids; an accession already VOID is refused.
        """
        try:
            accession_id = _as_str(accession_id, "accession_id")
        except _BadArg as exc:
            return _refuse(exc.code, exc.message, exc.field)

        accession = self.config.accessions.get(accession_id)
        if accession is None:
            return _refuse(
                "ACCESSION_NOT_FOUND",
                f"Accession {accession_id} does not exist; list_accessions returns stored accessions.",
                "accession_id",
            )
        if accession.status == "VOID":
            return _refuse(
                "ACCESSION_ALREADY_VOID",
                f"Accession {accession_id} is already VOID; voiding is terminal.",
                "accession_id",
            )

        candidate = self.config.model_copy(deep=True)
        candidate.accessions[accession_id].status = "VOID"
        voided_measurements: List[str] = []
        for measurement in candidate.measurements.values():
            if measurement.accession_id == accession_id and measurement.status == "VALID":
                measurement.status = "VOID"
                measurement.void_reason = "ACCESSION_VOIDED"
                voided_measurements.append(measurement.measurement_id)
        discarded: List[str] = []
        for draft_id, draft in list(candidate.result_drafts.items()):
            if draft.accession_id == accession_id and draft.intended_status in ("FINAL", "CORRECTED"):
                discarded.append(draft_id)
                del candidate.result_drafts[draft_id]
        error = self._install(candidate)
        if error is not None:
            return error
        return {
            "accession_id": accession_id,
            "status": "VOID",
            "voided_measurement_ids": sorted(voided_measurements),
            "discarded_draft_ids": sorted(discarded),
        }

    @tool
    def list_accessions(
        self,
        accession_id: Optional[str] = None,
        sample_order_id: Optional[str] = None,
        sample_order_version: Optional[int] = None,
        status: Optional[Literal["ACTIVE", "VOID"]] = None,
        disposition: Optional[Literal["ACCEPTED", "REJECTED"]] = None,
        container_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List accessions with their nested measurements and receipt decisions.

        Rows are ordered by accession_id. Each item carries every accession field plus a measurements
        array holding every measurement recorded on that accession, VALID or VOID. Reads never change
        state.

        Args:
            accession_id: Optional exact local accession identifier filter.
            sample_order_id: Optional exact sample-order business identifier filter.
            sample_order_version: Optional exact sample-order version filter.
            status: Optional accession status filter, ACTIVE or VOID.
            disposition: Optional disposition filter, ACCEPTED or REJECTED.
            container_id: Optional exact container identifier filter.
            limit: Maximum number of rows to return; defaults to 50.
            offset: Number of rows to skip; defaults to 0.

        Returns:
            items with accession fields and measurements, plus total, limit and offset; an ACTIVE ACCEPTED accession can source measurements and drafts.
        """
        try:
            limit = _as_int(limit, "limit", minimum=0)
            offset = _as_int(offset, "offset", minimum=0)
            if sample_order_version is not None:
                sample_order_version = _as_int(sample_order_version, "sample_order_version", minimum=1)
            if status is not None:
                _as_choice(status, ("ACTIVE", "VOID"), "status")
            if disposition is not None:
                _as_choice(disposition, ("ACCEPTED", "REJECTED"), "disposition")
        except _BadArg as exc:
            return _refuse(exc.code, exc.message, exc.field)

        rows = list(self.config.accessions.values())
        rows.sort(key=lambda item: item.accession_id)
        items = []
        for accession in rows:
            if accession_id is not None and accession.accession_id != accession_id:
                continue
            if sample_order_id is not None and accession.sample_order_id != sample_order_id:
                continue
            if sample_order_version is not None and accession.sample_order_version != sample_order_version:
                continue
            if status is not None and accession.status != status:
                continue
            if disposition is not None and accession.disposition != disposition:
                continue
            if container_id is not None and accession.container_id != container_id:
                continue
            items.append(self._accession_view(accession))
        return self._paginate(items, limit, offset)

    @tool
    def create_qc_batch(self, gga_mg_l: float, analysis_at: DateTimeStr, analyst_id: str) -> dict:
        """Record a BOD5 glucose-glutamic-acid check-standard batch.

        The batch status is computed: 168 through 228 mg/L passes, anything else is retained as
        FAILED evidence and cannot support a BOD5 measurement.

        Args:
            gga_mg_l: Glucose-glutamic-acid check standard result in mg/L; 168 through 228 inclusive passes.
            analysis_at: Timezone-aware ISO 8601 instant of the GGA check; not after current_time.
            analyst_id: Analyst from list_reference_data authorized for BOD5.

        Returns:
            The stored batch with qc_batch_id and qc_status; a PASSED qc_batch_id is required by record_measurement for BOD5.
        """
        try:
            gga = _as_number(gga_mg_l, "gga_mg_l")
            analysis = _as_instant(analysis_at, "analysis_at", code="INVALID_ANALYSIS_AT")
            analyst_id = _as_str(analyst_id, "analyst_id")
        except _BadArg as exc:
            return _refuse(exc.code, exc.message, exc.field)

        if not self._analyst_authorized(analyst_id, "BOD5"):
            return _refuse(
                "ANALYST_NOT_AUTHORIZED",
                f"Analyst {analyst_id} is not authorized for BOD5; list_reference_data with kind analyst lists authorized analysts.",
                "analyst_id",
            )
        if analysis > self._now():
            return _refuse(
                "ANALYSIS_IN_FUTURE",
                f"analysis_at {analysis_at} is after current_time {self._now_text()}.",
                "analysis_at",
            )

        qc_batch_id = _next_id(self.config.qc_batches.keys(), "QC-2026-")
        batch = QcBatch(
            qc_batch_id=qc_batch_id,
            method_code="SM-5210-B",
            gga_mg_l=gga,
            qc_status="PASSED" if 168.0 <= gga <= 228.0 else "FAILED",
            analysis_at=analysis_at,
            analyst_id=analyst_id,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.qc_batches[qc_batch_id] = batch
        error = self._install(candidate)
        if error is not None:
            return error
        return self._qc_view(self.config.qc_batches[qc_batch_id])

    @tool
    def list_qc_batches(
        self,
        qc_batch_id: Optional[str] = None,
        qc_status: Optional[Literal["PASSED", "FAILED"]] = None,
        analysis_from: Optional[DateTimeStr] = None,
        analysis_to: Optional[DateTimeStr] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List BOD5 QC batches ordered by qc_batch_id.

        Use qc_status PASSED to find a batch that can back a BOD5 measurement; FAILED batches are
        retained evidence. Reads never change state.

        Args:
            qc_batch_id: Optional exact QC batch identifier filter.
            qc_status: Optional QC status filter, PASSED or FAILED.
            analysis_from: Optional inclusive lower bound on analysis_at (timezone-aware ISO 8601).
            analysis_to: Optional inclusive upper bound on analysis_at (timezone-aware ISO 8601).
            limit: Maximum number of rows to return; defaults to 50.
            offset: Number of rows to skip; defaults to 0.

        Returns:
            items with every QcBatch field plus total, limit and offset for the applied filters.
        """
        try:
            limit = _as_int(limit, "limit", minimum=0)
            offset = _as_int(offset, "offset", minimum=0)
            lower = _as_instant(analysis_from, "analysis_from") if analysis_from is not None else None
            upper = _as_instant(analysis_to, "analysis_to") if analysis_to is not None else None
            if qc_status is not None:
                _as_choice(qc_status, ("PASSED", "FAILED"), "qc_status")
        except _BadArg as exc:
            return _refuse(exc.code, exc.message, exc.field)

        rows = list(self.config.qc_batches.values())
        rows.sort(key=lambda item: item.qc_batch_id)
        items = []
        for batch in rows:
            if qc_batch_id is not None and batch.qc_batch_id != qc_batch_id:
                continue
            if qc_status is not None and batch.qc_status != qc_status:
                continue
            if lower is not None or upper is not None:
                parsed = _parse_instant(batch.analysis_at)
                if parsed is None:
                    continue
                if lower is not None and parsed < lower:
                    continue
                if upper is not None and parsed > upper:
                    continue
            items.append(self._qc_view(batch))
        return self._paginate(items, limit, offset)

    @tool
    def record_measurement(
        self,
        accession_id: str,
        analyte: Literal["GLYCOL_PERCENT", "BOD5", "PH"],
        value: float,
        analysis_at: DateTimeStr,
        analyst_id: str,
        dilution_factor: float = 1.0,
        qc_batch_id: Optional[str] = None,
        depletion_mg_l: Optional[float] = None,
        residual_do_mg_l: Optional[float] = None,
    ) -> dict:
        """Record one GLYCOL_PERCENT, BOD5 or PH measurement on an ACTIVE ACCEPTED accession.

        The unit and method code come from the analyte catalog. PH must be analyzed on the same
        America/New_York date as accessioning, BOD5 within 48 hours and glycol within the 14-day
        simulator QA window of collection. BOD5 also requires a PASSED GGA batch, depletion of at
        least 2.0 mg/L and residual DO of at least 1.0 mg/L; only one VALID measurement per analyte
        per accession is allowed.

        Args:
            accession_id: ACTIVE ACCEPTED accession identifier from record_sample_accession.
            analyte: GLYCOL_PERCENT, BOD5 or PH.
            value: BOD5 integer mg/L of at least 0; GLYCOL_PERCENT decimal percent 0-100; PH decimal pH units 0-14.
            analysis_at: Timezone-aware ISO 8601 instant; BOD5 uses analysis set-up time and PH must share the receipt's America/New_York date.
            analyst_id: Analyst from list_reference_data authorized for the analyte.
            dilution_factor: BOD5 dilution factor greater than 0; defaults to 1.0 and must be left at 1.0 for other analytes.
            qc_batch_id: BOD5 only; a PASSED QC batch from create_qc_batch. Omit or null for other analytes.
            depletion_mg_l: BOD5 only; sample dissolved-oxygen depletion in mg/L of at least 2.0. Omit or null for other analytes.
            residual_do_mg_l: BOD5 only; residual dissolved oxygen in mg/L of at least 1.0. Omit or null for other analytes.

        Returns:
            The VALID measurement with measurement_id, unit, method_code and status; three VALID measurements on one accession unlock create_result_draft.
        """
        try:
            accession_id = _as_str(accession_id, "accession_id")
            if analyte not in ANALYTES:
                raise _BadArg("INVALID_ANALYTE", "analyte must be GLYCOL_PERCENT, BOD5 or PH.", "analyte")
            numeric = _as_number(value, "value")
            analysis = _as_instant(analysis_at, "analysis_at", code="INVALID_ANALYSIS_AT")
            analyst_id = _as_str(analyst_id, "analyst_id")
            dilution = _as_number(dilution_factor, "dilution_factor")
            if qc_batch_id is not None:
                qc_batch_id = _as_str(qc_batch_id, "qc_batch_id")
            depletion = _as_number(depletion_mg_l, "depletion_mg_l") if depletion_mg_l is not None else None
            residual = _as_number(residual_do_mg_l, "residual_do_mg_l") if residual_do_mg_l is not None else None
        except _BadArg as exc:
            return _refuse(exc.code, exc.message, exc.field)

        accession = self.config.accessions.get(accession_id)
        if accession is None:
            return _refuse(
                "ACCESSION_NOT_FOUND",
                f"Accession {accession_id} does not exist; list_accessions returns stored accessions.",
                "accession_id",
            )
        if accession.status != "ACTIVE" or accession.disposition != "ACCEPTED":
            return _refuse(
                "ACCESSION_NOT_USABLE",
                f"Accession {accession_id} is {accession.status}/{accession.disposition}; only an ACTIVE ACCEPTED accession can be measured.",
                "accession_id",
            )

        if not self._analyst_authorized(analyst_id, analyte):
            return _refuse(
                "ANALYST_NOT_AUTHORIZED",
                f"Analyst {analyst_id} is not authorized for {analyte}; list_reference_data with kind analyst lists authorized analysts.",
                "analyst_id",
            )

        if analysis > self._now():
            return _refuse(
                "ANALYSIS_IN_FUTURE",
                f"analysis_at {analysis_at} is after current_time {self._now_text()}.",
                "analysis_at",
            )
        receipt = _parse_instant(accession.receipt_at)
        collected = _parse_instant(accession.collected_at)
        if receipt is None or collected is None:
            return _refuse(
                "ACCESSION_TIMES_INVALID",
                f"Accession {accession_id} has unreadable receipt or collection instants.",
                "accession_id",
            )
        if analysis < receipt:
            return _refuse(
                "ANALYSIS_BEFORE_RECEIPT",
                f"analysis_at {analysis_at} precedes the accession receipt_at {accession.receipt_at}.",
                "analysis_at",
            )

        if self._valid_measurement(accession_id, analyte) is not None:
            return _refuse(
                "MEASUREMENT_EXISTS",
                f"Accession {accession_id} already holds a VALID {analyte} measurement; void it before recording a replacement.",
                "analyte",
            )

        if analyte == "BOD5":
            if analysis - collected > BOD5_HOLDING_TIME:
                return _refuse(
                    "BOD5_HOLDING_TIME_EXCEEDED",
                    f"analysis_at {analysis_at} is more than 48 hours after collection {accession.collected_at}; the BOD5 aliquot is expired.",
                    "analysis_at",
                )
        elif analyte == "GLYCOL_PERCENT":
            if analysis - collected > GLYCOL_HOLDING_TIME:
                return _refuse(
                    "GLYCOL_HOLDING_TIME_EXCEEDED",
                    f"analysis_at {analysis_at} is more than the 14-day simulator QA window after collection {accession.collected_at}.",
                    "analysis_at",
                )
        else:
            if _local_date(analysis) != _local_date(receipt):
                return _refuse(
                    "PH_SAME_DAY_REQUIRED",
                    f"analysis_at {analysis_at} is not on the accession receipt date "
                    f"{_local_date(receipt).isoformat()} in America/New_York; pH must be measured the same day.",
                    "analysis_at",
                )

        attributes = self._analyte_attributes(analyte)
        if attributes is None or attributes.unit is None or attributes.method_code is None:
            return _refuse(
                "ANALYTE_CATALOG_MISSING",
                f"The analyte catalog has no unit and method for {analyte}.",
                "analyte",
            )
        if attributes.min is not None and numeric < attributes.min:
            return _refuse(
                "VALUE_OUT_OF_RANGE",
                f"{analyte} value {numeric} is below the catalog minimum {attributes.min}.",
                "value",
            )
        if attributes.max is not None and numeric > attributes.max:
            return _refuse(
                "VALUE_OUT_OF_RANGE",
                f"{analyte} value {numeric} is above the catalog maximum {attributes.max}.",
                "value",
            )
        if attributes.value_type == "integer" and abs(numeric - round(numeric)) > 1e-9:
            return _refuse(
                "VALUE_NOT_INTEGER",
                f"{analyte} is reported as an integer {attributes.unit}; {value} is not a whole number.",
                "value",
            )

        if analyte == "BOD5":
            if dilution <= 0.0:
                return _refuse(
                    "INVALID_DILUTION_FACTOR",
                    f"dilution_factor must be greater than 0; {dilution} is not.",
                    "dilution_factor",
                )
            if qc_batch_id is None:
                return _refuse(
                    "QC_BATCH_REQUIRED",
                    "A BOD5 measurement requires a PASSED SM-5210-B qc_batch_id from create_qc_batch or list_qc_batches.",
                    "qc_batch_id",
                )
            batch = self.config.qc_batches.get(qc_batch_id)
            if batch is None:
                return _refuse(
                    "QC_BATCH_NOT_FOUND",
                    f"QC batch {qc_batch_id} does not exist; list_qc_batches returns stored batches.",
                    "qc_batch_id",
                )
            if batch.qc_status != "PASSED" or batch.method_code != "SM-5210-B":
                return _refuse(
                    "QC_BATCH_FAILED",
                    f"QC batch {qc_batch_id} is {batch.qc_status}; only a PASSED SM-5210-B batch can back a BOD5 measurement.",
                    "qc_batch_id",
                )
            if depletion is None:
                return _refuse(
                    "DEPLETION_REQUIRED",
                    "A BOD5 measurement requires depletion_mg_l of at least 2.0.",
                    "depletion_mg_l",
                )
            if depletion < 2.0:
                return _refuse(
                    "DEPLETION_TOO_LOW",
                    f"depletion_mg_l {depletion} is below 2.0 mg/L; the BOD5 measurement is invalid.",
                    "depletion_mg_l",
                )
            if residual is None:
                return _refuse(
                    "RESIDUAL_DO_REQUIRED",
                    "A BOD5 measurement requires residual_do_mg_l of at least 1.0.",
                    "residual_do_mg_l",
                )
            if residual < 1.0:
                return _refuse(
                    "RESIDUAL_DO_TOO_LOW",
                    f"residual_do_mg_l {residual} is below 1.0 mg/L; the BOD5 measurement is invalid.",
                    "residual_do_mg_l",
                )
        else:
            if qc_batch_id is not None or depletion is not None or residual is not None:
                return _refuse(
                    "UNEXPECTED_BOD5_FIELDS",
                    f"qc_batch_id, depletion_mg_l and residual_do_mg_l are BOD5-only fields and must be omitted for {analyte}.",
                    "analyte",
                )
            if dilution != 1.0:
                return _refuse(
                    "UNEXPECTED_BOD5_FIELDS",
                    f"dilution_factor is a BOD5-only field and must stay at 1.0 for {analyte}.",
                    "dilution_factor",
                )

        measurement_id = _next_id(self.config.measurements.keys(), "M-2026-")
        measurement = BenchMeasurement(
            measurement_id=measurement_id,
            accession_id=accession_id,
            analyte=analyte,
            value=numeric,
            unit=attributes.unit,
            method_code=attributes.method_code,
            analyst_id=analyst_id,
            analysis_at=analysis_at,
            dilution_factor=dilution,
            qc_batch_id=qc_batch_id if analyte == "BOD5" else None,
            depletion_mg_l=depletion if analyte == "BOD5" else None,
            residual_do_mg_l=residual if analyte == "BOD5" else None,
            status="VALID",
            void_reason=None,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.measurements[measurement_id] = measurement
        error = self._install(candidate)
        if error is not None:
            return error
        return self._measurement_view(self.config.measurements[measurement_id])

    @tool
    def void_measurement(self, measurement_id: str) -> dict:
        """Void a VALID bench measurement whose value, time or method evidence is wrong.

        The measurement becomes VOID with reason MANUAL_VOID. The accession is unchanged and drafts
        are not deleted, so any draft using the measurement becomes stale until it is refreshed with
        update_result_draft or discarded.

        Args:
            measurement_id: Local measurement identifier returned by record_measurement or list_accessions.

        Returns:
            The voided measurement with status VOID and void_reason MANUAL_VOID; an already VOID measurement is refused.
        """
        try:
            measurement_id = _as_str(measurement_id, "measurement_id")
        except _BadArg as exc:
            return _refuse(exc.code, exc.message, exc.field)

        measurement = self.config.measurements.get(measurement_id)
        if measurement is None:
            return _refuse(
                "MEASUREMENT_NOT_FOUND",
                f"Measurement {measurement_id} does not exist; list_accessions returns measurements with their accession.",
                "measurement_id",
            )
        if measurement.status == "VOID":
            return _refuse(
                "MEASUREMENT_ALREADY_VOID",
                f"Measurement {measurement_id} is already VOID; voiding is terminal.",
                "measurement_id",
            )

        candidate = self.config.model_copy(deep=True)
        candidate.measurements[measurement_id].status = "VOID"
        candidate.measurements[measurement_id].void_reason = "MANUAL_VOID"
        error = self._install(candidate)
        if error is not None:
            return error
        return self._measurement_view(self.config.measurements[measurement_id])

    @tool
    def create_result_draft(self, accession_id: str) -> dict:
        """Assemble an unsent FINAL version 1 draft and allocate a new result_id.

        Requires an ACTIVE ACCEPTED accession whose sample-order version is still SENT with no VOID,
        exactly one VALID measurement for each of GLYCOL_PERCENT, BOD5 and PH, no unsent draft for the
        accession and no current non-VOID result sourced from it. resulted_at stays null until export.

        Args:
            accession_id: ACTIVE ACCEPTED accession identifier supplying the three valid measurements.

        Returns:
            The draft with draft_id, result_id, result_version 1, the three-element results array and resulted_at null; export_lab_result consumes it.
        """
        try:
            accession_id = _as_str(accession_id, "accession_id")
        except _BadArg as exc:
            return _refuse(exc.code, exc.message, exc.field)

        accession_problem = self._accession_problem(accession_id)
        if accession_problem == "ACCESSION_NOT_FOUND":
            return _refuse(
                "ACCESSION_NOT_FOUND",
                f"Accession {accession_id} does not exist; list_accessions returns stored accessions.",
                "accession_id",
            )
        if accession_problem == "ACCESSION_NOT_USABLE":
            accession = self.config.accessions[accession_id]
            return _refuse(
                "ACCESSION_NOT_USABLE",
                f"Accession {accession_id} is {accession.status}/{accession.disposition}; only an ACTIVE ACCEPTED accession can source a draft.",
                "accession_id",
            )

        accession = self.config.accessions[accession_id]
        order_problem = self._order_problem(accession.sample_order_id, accession.sample_order_version)
        if order_problem is not None:
            return _refuse(
                order_problem,
                f"Sample order {accession.sample_order_id} version {accession.sample_order_version} cannot source "
                f"a draft ({order_problem}).",
                "accession_id",
            )
        if any(draft.accession_id == accession_id for draft in self.config.result_drafts.values()):
            return _refuse(
                "DRAFT_EXISTS",
                f"Accession {accession_id} already has an unsent result draft; update, discard or export it first.",
                "accession_id",
            )
        if self._has_current_result_for_accession(accession_id):
            return _refuse(
                "RESULT_EXISTS",
                f"Accession {accession_id} already backs a current non-VOID lab result; use prepare_result_correction or prepare_result_void.",
                "accession_id",
            )
        built = self._build_results(accession_id)
        if built is None:
            missing = [analyte for analyte in ANALYTES if self._valid_measurement(accession_id, analyte) is None]
            return _refuse(
                "MEASUREMENTS_INCOMPLETE",
                f"Accession {accession_id} lacks a VALID measurement for {', '.join(missing)}; record_measurement supplies them.",
                "accession_id",
            )

        result_id = _next_id(
            [row.result_id for row in self.config.lab_results.values()]
            + [draft.result_id for draft in self.config.result_drafts.values()],
            "LR-2026-",
        )
        draft_id = _next_id(self.config.result_drafts.keys(), "DRF-2026-")
        draft = LabResultDraft(
            draft_id=draft_id,
            result_id=result_id,
            result_version=1,
            supersedes_result_version=None,
            intended_status="FINAL",
            sample_order_id=accession.sample_order_id,
            sample_order_version=accession.sample_order_version,
            accession_id=accession_id,
            airport_id=accession.airport_id,
            container_id=accession.container_id,
            results=built,
            resulted_at=None,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.result_drafts[draft_id] = draft
        error = self._install(candidate)
        if error is not None:
            return error
        return self._draft_view(self.config.result_drafts[draft_id])

    @tool
    def update_result_draft(self, draft_id: str) -> dict:
        """Refresh an unsent FINAL or CORRECTED draft from the current VALID measurements.

        Use after a measurement was voided and re-recorded. result_id, result_version,
        supersedes_result_version, intended_status, subject fields and resulted_at are unchanged. A
        VOID draft is refused because its results must repeat the predecessor verbatim.

        Args:
            draft_id: Local draft identifier from create_result_draft, prepare_result_correction or list_result_drafts.

        Returns:
            The refreshed draft with the current three-element results array, or an error with code and message and no state change.
        """
        try:
            draft_id = _as_str(draft_id, "draft_id")
        except _BadArg as exc:
            return _refuse(exc.code, exc.message, exc.field)

        draft = self.config.result_drafts.get(draft_id)
        if draft is None:
            return _refuse(
                "DRAFT_NOT_FOUND",
                f"Draft {draft_id} does not exist; list_result_drafts returns unsent drafts.",
                "draft_id",
            )
        if draft.intended_status == "VOID":
            return _refuse(
                "DRAFT_IMMUTABLE",
                f"Draft {draft_id} is a VOID withdrawal draft and must repeat its predecessor verbatim; discard it and prepare a new void instead.",
                "draft_id",
            )
        if draft.intended_status == "FINAL":
            if self._result_rows(draft.result_id):
                return _refuse(
                    "RESULT_ID_ALREADY_EXISTS",
                    f"Result {draft.result_id} already has exported versions; a FINAL draft cannot be refreshed.",
                    "draft_id",
                )
        else:
            current = self._result_current(draft.result_id)
            if self._result_has_void(draft.result_id):
                return _refuse(
                    "RESULT_TERMINAL_VOID",
                    f"Result {draft.result_id} holds a terminal VOID version; open a new result_id with create_result_draft.",
                    "draft_id",
                )
            if current is None or current.result_version != draft.supersedes_result_version:
                return _refuse(
                    "STALE_PREDECESSOR_VERSION",
                    f"Draft {draft_id} supersedes version {draft.supersedes_result_version}, which is no longer the "
                    f"current non-VOID version of {draft.result_id}.",
                    "draft_id",
                )

        accession_problem = self._accession_problem(draft.accession_id)
        if accession_problem is not None:
            return _refuse(
                accession_problem,
                f"Accession {draft.accession_id} backing draft {draft_id} is not ACTIVE ACCEPTED; discard the draft.",
                "draft_id",
            )
        order_problem = self._order_problem(draft.sample_order_id, draft.sample_order_version)
        if order_problem is not None:
            return _refuse(
                order_problem,
                f"Sample order {draft.sample_order_id} version {draft.sample_order_version} cannot source draft "
                f"{draft_id} ({order_problem}); discard the draft.",
                "draft_id",
            )
        built = self._build_results(draft.accession_id)
        if built is None:
            return _refuse(
                "MEASUREMENTS_INCOMPLETE",
                f"Accession {draft.accession_id} must hold exactly one VALID measurement for GLYCOL_PERCENT, BOD5 and PH.",
                "draft_id",
            )

        candidate = self.config.model_copy(deep=True)
        candidate.result_drafts[draft_id].results = built
        error = self._install(candidate)
        if error is not None:
            return error
        return self._draft_view(self.config.result_drafts[draft_id])

    @tool
    def discard_result_draft(self, draft_id: str) -> dict:
        """Discard an unsent draft with known-wrong or unusable data without emitting anything.

        Args:
            draft_id: Local draft identifier from list_result_drafts.

        Returns:
            draft_id with status DISCARDED; no lab result is created or changed.
        """
        try:
            draft_id = _as_str(draft_id, "draft_id")
        except _BadArg as exc:
            return _refuse(exc.code, exc.message, exc.field)

        if draft_id not in self.config.result_drafts:
            return _refuse(
                "DRAFT_NOT_FOUND",
                f"Draft {draft_id} does not exist; list_result_drafts returns unsent drafts.",
                "draft_id",
            )
        candidate = self.config.model_copy(deep=True)
        del candidate.result_drafts[draft_id]
        error = self._install(candidate)
        if error is not None:
            return error
        return {"draft_id": draft_id, "status": "DISCARDED"}

    @tool
    def list_result_drafts(
        self,
        draft_id: Optional[str] = None,
        result_id: Optional[str] = None,
        sample_order_id: Optional[str] = None,
        accession_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List unsent drafts with their intended wire status, subject, values and exportability.

        is_exportable and validation_errors apply the same gates as export_lab_result, including the
        five-day BOD5 incubation wait after collection. Reads never change state.

        Args:
            draft_id: Optional exact local draft identifier filter.
            result_id: Optional exact result business identifier filter.
            sample_order_id: Optional exact sample-order business identifier filter.
            accession_id: Optional exact accession identifier filter.
            limit: Maximum number of rows to return; defaults to 50.
            offset: Number of rows to skip; defaults to 0.

        Returns:
            items ordered by draft_id with every draft field plus is_exportable and validation_errors, and total, limit and offset.
        """
        try:
            limit = _as_int(limit, "limit", minimum=0)
            offset = _as_int(offset, "offset", minimum=0)
        except _BadArg as exc:
            return _refuse(exc.code, exc.message, exc.field)

        rows = list(self.config.result_drafts.values())
        rows.sort(key=lambda item: item.draft_id)
        items = []
        for draft in rows:
            if draft_id is not None and draft.draft_id != draft_id:
                continue
            if result_id is not None and draft.result_id != result_id:
                continue
            if sample_order_id is not None and draft.sample_order_id != sample_order_id:
                continue
            if accession_id is not None and draft.accession_id != accession_id:
                continue
            payload = self._draft_view(draft)
            errors = self._draft_gate(draft)
            payload["is_exportable"] = not errors
            payload["validation_errors"] = errors
            items.append(payload)
        return self._paginate(items, limit, offset)

    @tool
    def prepare_result_correction(self, result_id: str, expected_current_version: int) -> dict:
        """Open an unsent CORRECTED version against the current non-VOID result.

        Values may change only: result_id, subject fields, the three-element analyte array and the
        original resulted_at are preserved, and the replacement measurements must come from the same
        ACTIVE ACCEPTED accession. A wrong subject or container requires voiding the result_id and
        opening a new one with create_result_draft.

        Args:
            result_id: Existing result business identifier to correct.
            expected_current_version: The current non-VOID result version the correction must supersede.

        Returns:
            The CORRECTED draft with result_version predecessor plus 1, supersedes_result_version, the refreshed results array and the preserved resulted_at.
        """
        try:
            result_id = _as_str(result_id, "result_id")
            expected_current_version = _as_int(
                expected_current_version, "expected_current_version", minimum=1
            )
        except _BadArg as exc:
            return _refuse(exc.code, exc.message, exc.field)

        current = self._result_current(result_id)
        if current is None:
            if self._result_rows(result_id):
                return _refuse(
                    "RESULT_TERMINAL_VOID",
                    f"Result {result_id} holds only VOID versions, which are terminal; open a new result_id with create_result_draft.",
                    "result_id",
                )
            return _refuse(
                "RESULT_NOT_FOUND",
                f"Result {result_id} has not been exported; list_lab_results returns exported versions.",
                "result_id",
            )
        if self._result_has_void(result_id):
            return _refuse(
                "RESULT_TERMINAL_VOID",
                f"Result {result_id} holds a terminal VOID version; open a new result_id with create_result_draft.",
                "result_id",
            )
        if current.result_version != expected_current_version:
            return _refuse(
                "STALE_CURRENT_VERSION",
                f"Result {result_id} current non-VOID version is {current.result_version}, not "
                f"{expected_current_version}; retry with expected_current_version {current.result_version}.",
                "expected_current_version",
            )
        if any(draft.result_id == result_id for draft in self.config.result_drafts.values()):
            return _refuse(
                "DRAFT_ALREADY_EXISTS_FOR_RESULT",
                f"Result {result_id} already has an unsent draft; export, update or discard it first.",
                "result_id",
            )

        accession_problem = self._accession_problem(current.accession_id)
        if accession_problem is not None:
            return _refuse(
                accession_problem,
                f"Accession {current.accession_id} backing result {result_id} is not ACTIVE ACCEPTED; a value correction is impossible, use prepare_result_void.",
                "result_id",
            )
        order_problem = self._order_problem(current.sample_order_id, current.sample_order_version)
        if order_problem is not None:
            return _refuse(
                order_problem,
                f"Sample order {current.sample_order_id} version {current.sample_order_version} cannot source a correction ({order_problem}).",
                "result_id",
            )
        built = self._build_results(current.accession_id)
        if built is None:
            return _refuse(
                "MEASUREMENTS_INCOMPLETE",
                f"Accession {current.accession_id} must hold exactly one VALID measurement for GLYCOL_PERCENT, BOD5 and PH before a correction can be prepared.",
                "result_id",
            )

        draft_id = _next_id(self.config.result_drafts.keys(), "DRF-2026-")
        draft = LabResultDraft(
            draft_id=draft_id,
            result_id=result_id,
            result_version=current.result_version + 1,
            supersedes_result_version=current.result_version,
            intended_status="CORRECTED",
            sample_order_id=current.sample_order_id,
            sample_order_version=current.sample_order_version,
            accession_id=current.accession_id,
            airport_id=current.airport_id,
            container_id=current.container_id,
            results=built,
            resulted_at=current.resulted_at,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.result_drafts[draft_id] = draft
        error = self._install(candidate)
        if error is not None:
            return error
        return self._draft_view(self.config.result_drafts[draft_id])

    @tool
    def prepare_result_void(self, result_id: str, expected_current_version: int) -> dict:
        """Open an unsent terminal VOID version repeating what is withdrawn.

        The accession and sample order need not remain active, so withdrawal stays available after a
        later order or accession void. The predecessor's results array and original resulted_at are
        copied verbatim and the draft is immutable.

        Args:
            result_id: Existing result business identifier to void.
            expected_current_version: The current non-VOID result version the void must supersede.

        Returns:
            The VOID draft with result_version predecessor plus 1, supersedes_result_version, the copied results array and preserved resulted_at; export_lab_result retires it.
        """
        try:
            result_id = _as_str(result_id, "result_id")
            expected_current_version = _as_int(
                expected_current_version, "expected_current_version", minimum=1
            )
        except _BadArg as exc:
            return _refuse(exc.code, exc.message, exc.field)

        current = self._result_current(result_id)
        if current is None:
            if self._result_rows(result_id):
                return _refuse(
                    "RESULT_TERMINAL_VOID",
                    f"Result {result_id} holds only VOID versions, which are terminal; no further version is accepted.",
                    "result_id",
                )
            return _refuse(
                "RESULT_NOT_FOUND",
                f"Result {result_id} has not been exported; list_lab_results returns exported versions.",
                "result_id",
            )
        if self._result_has_void(result_id):
            return _refuse(
                "RESULT_TERMINAL_VOID",
                f"Result {result_id} already holds a terminal VOID version; no further version is accepted.",
                "result_id",
            )
        if current.result_version != expected_current_version:
            return _refuse(
                "STALE_CURRENT_VERSION",
                f"Result {result_id} current non-VOID version is {current.result_version}, not "
                f"{expected_current_version}; retry with expected_current_version {current.result_version}.",
                "expected_current_version",
            )
        if any(draft.result_id == result_id for draft in self.config.result_drafts.values()):
            return _refuse(
                "DRAFT_ALREADY_EXISTS_FOR_RESULT",
                f"Result {result_id} already has an unsent draft; export, update or discard it first.",
                "result_id",
            )

        draft_id = _next_id(self.config.result_drafts.keys(), "DRF-2026-")
        draft = LabResultDraft(
            draft_id=draft_id,
            result_id=result_id,
            result_version=current.result_version + 1,
            supersedes_result_version=current.result_version,
            intended_status="VOID",
            sample_order_id=current.sample_order_id,
            sample_order_version=current.sample_order_version,
            accession_id=current.accession_id,
            airport_id=current.airport_id,
            container_id=current.container_id,
            results=list(current.results),
            resulted_at=current.resulted_at,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.result_drafts[draft_id] = draft
        error = self._install(candidate)
        if error is not None:
            return error
        return self._draft_view(self.config.result_drafts[draft_id])

    @tool
    def export_lab_result(self, draft_id: str) -> dict:
        """Consume one unsent draft and emit one lab-result wire version to both recipients.

        FrostRidgeAirport and CattaraugusWastewater receive identical 11-key payloads and delivery is
        recorded for both at current_time. FINAL stamps resulted_at with current_time; CORRECTED and
        VOID preserve the predecessor's resulted_at. FINAL and CORRECTED also wait until five days
        after the order's collected_at for the BOD5 incubation. A failed gate refuses without writing
        or partially delivering and leaves the draft in place.

        Args:
            draft_id: Local draft identifier from list_result_drafts, create_result_draft, prepare_result_correction or prepare_result_void.

        Returns:
            The exported 11-key wire object: result_id, result_version, lab_id, sample_order_id and version, airport_id, container_id, three results, status, resulted_at and supersedes_result_version.
        """
        try:
            draft_id = _as_str(draft_id, "draft_id")
        except _BadArg as exc:
            return _refuse(exc.code, exc.message, exc.field)

        draft = self.config.result_drafts.get(draft_id)
        if draft is None:
            return _refuse(
                "DRAFT_NOT_FOUND",
                f"Draft {draft_id} does not exist; list_result_drafts returns unsent drafts.",
                "draft_id",
            )
        errors = self._draft_gate(draft)
        if errors:
            return _refuse(
                errors[0],
                f"Draft {draft_id} cannot be exported: {', '.join(errors)}. "
                "Refresh it with update_result_draft, discard it, or retry after current_time advances.",
                "draft_id",
            )

        resulted_at = self._now_text() if draft.intended_status == "FINAL" else draft.resulted_at
        if resulted_at is None:
            return _refuse(
                "RESULTED_AT_MISSING",
                f"Draft {draft_id} has no resulted_at to carry forward.",
                "draft_id",
            )
        delivered_at = self._now_text()
        result = LabResult(
            result_id=draft.result_id,
            result_version=draft.result_version,
            lab_id=LAB_ID,
            sample_order_id=draft.sample_order_id,
            sample_order_version=draft.sample_order_version,
            airport_id=draft.airport_id,
            container_id=draft.container_id,
            results=list(draft.results),
            status=draft.intended_status,
            resulted_at=resulted_at,
            supersedes_result_version=draft.supersedes_result_version,
            accession_id=draft.accession_id,
            deliveries=[
                Delivery(recipient="FrostRidgeAirport", delivered_at=delivered_at),
                Delivery(recipient="CattaraugusWastewater", delivered_at=delivered_at),
            ],
        )
        candidate = self.config.model_copy(deep=True)
        candidate.lab_results[_result_key(draft.result_id, draft.result_version)] = result
        del candidate.result_drafts[draft_id]
        error = self._install(candidate)
        if error is not None:
            return error
        return self._wire_view(
            self.config.lab_results[_result_key(draft.result_id, draft.result_version)]
        )

    @tool
    def list_lab_results(
        self,
        result_id: Optional[str] = None,
        result_version: Optional[int] = None,
        sample_order_id: Optional[str] = None,
        status: Optional[Literal["FINAL", "CORRECTED", "VOID"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List exported lab-result versions with currentness, terminal-void and delivery state.

        Rows are ordered by result_id then version ascending. Each item repeats the 11 wire fields and
        adds accession_id, is_current_non_void, business_terminal_void and the two deliveries. Reads
        never change state.

        Args:
            result_id: Optional exact result business identifier filter.
            result_version: Optional exact result version filter.
            sample_order_id: Optional exact sample-order business identifier filter.
            status: Optional wire status filter, FINAL, CORRECTED or VOID.
            current_only: When true, return only the highest non-VOID version per result_id; defaults to false.
            limit: Maximum number of rows to return; defaults to 50.
            offset: Number of rows to skip; defaults to 0.

        Returns:
            items with wire fields, accession_id, is_current_non_void, business_terminal_void and deliveries, plus total, limit and offset.
        """
        try:
            limit = _as_int(limit, "limit", minimum=0)
            offset = _as_int(offset, "offset", minimum=0)
            if result_version is not None:
                result_version = _as_int(result_version, "result_version", minimum=1)
            if status is not None:
                _as_choice(status, ("FINAL", "CORRECTED", "VOID"), "status")
            if not isinstance(current_only, bool):
                raise _BadArg("INVALID_ARGUMENT", "current_only must be true or false.", "current_only")
        except _BadArg as exc:
            return _refuse(exc.code, exc.message, exc.field)

        rows = list(self.config.lab_results.values())
        rows.sort(key=lambda item: (item.result_id, item.result_version))
        items = []
        for result in rows:
            if result_id is not None and result.result_id != result_id:
                continue
            if result_version is not None and result.result_version != result_version:
                continue
            if sample_order_id is not None and result.sample_order_id != sample_order_id:
                continue
            if status is not None and result.status != status:
                continue
            if current_only:
                current = self._result_current(result.result_id)
                if current is None or current.result_version != result.result_version:
                    continue
            items.append(self._result_view(result))
        return self._paginate(items, limit, offset)

    @tool
    def list_reference_data(
        self,
        kind: Optional[
            Literal["airport", "site", "pad", "container", "lab", "analyte", "analyst", "season"]
        ] = None,
        ref_id: Optional[str] = None,
    ) -> dict:
        """List the lab's fixed reference rows ordered by kind then ref_id.

        Use it to discover valid airport, site, pad, container, analyte, analyst and season values;
        container rows carry in_scope, analyte rows carry unit, value_type, min, max and method_code,
        analyst rows carry authorized_analytes. Reads never change state.

        Args:
            kind: Optional row-type filter: airport, site, pad, container, lab, analyte, analyst or season.
            ref_id: Optional exact reference identifier filter, such as TANK-02 or ANA-LV-01.

        Returns:
            items each with kind, ref_id, label and the kind-specific attributes dictionary.
        """
        try:
            if kind is not None:
                _as_choice(
                    kind,
                    ("airport", "site", "pad", "container", "lab", "analyte", "analyst", "season"),
                    "kind",
                )
            if ref_id is not None:
                ref_id = _as_str(ref_id, "ref_id")
        except _BadArg as exc:
            return _refuse(exc.code, exc.message, exc.field)

        rows = list(self.config.reference_rows.values())
        rows.sort(key=lambda item: (item.kind, item.ref_id))
        items = []
        for row in rows:
            if kind is not None and row.kind != kind:
                continue
            if ref_id is not None and row.ref_id != ref_id:
                continue
            attributes = {
                key: value
                for key, value in row.attributes.model_dump().items()
                if value is not None and value != []
            }
            items.append(
                {
                    "kind": row.kind,
                    "ref_id": row.ref_id,
                    "label": row.label,
                    "attributes": attributes,
                }
            )
        return {"items": items}


TOOL_CLASS = LakeViewAnalytical
