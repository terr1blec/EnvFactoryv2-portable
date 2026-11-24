"""WachapreagueShellfishLab - state shellfish pathology laboratory console.

Tissue-pathology member of the 2026 Eastern Shore oyster ecosystem: imports the
district's versioned TISSUE sample orders, accessions oyster tissue, records QC,
tissue-homogenate fecal coliform MPN and Vibrio parahaemolyticus presence, and
exports versioned eleven-key lab results with CORRECTED, VOID and replacement
history. It sets no growing-area classification, no harvest decision and takes no
shellfish-lot custody.
"""

import math
import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool


PROGRAM_ID = "ESVA-OYSTER-2026"
ID_YEAR = "2026"
DEFAULT_CURRENT_TIME = "2026-04-15T13:00:00+00:00"
ANALYST_IDS = ("A-001", "A-002", "A-003")
METHOD_IDS = ("FC-MPN-5T", "VP-CULT-9", "VP-PCR-TLH", "VP-PCR-TDH", "VP-PCR-TRH")
CONTROL_TYPES = ("POSITIVE", "NEGATIVE", "STERILITY", "MATRIX")
ORDER_STATUSES = ("REQUESTED", "COLLECTED", "CANCELLED")
DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"


# --------------------------------------------------------------------------------------
# Time zone and formatting helpers
# --------------------------------------------------------------------------------------

try:  # pragma: no cover - zoneinfo is standard on modern Python
    from zoneinfo import ZoneInfo

    _TZ = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _TZ = None


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _eastern_local(dt: datetime) -> datetime:
    """America/New_York local datetime; deterministic fallback for US DST rules."""
    utc = dt.astimezone(timezone.utc)
    if _TZ is not None:
        return utc.astimezone(_TZ)
    year = utc.year
    dst_start = datetime.combine(_nth_sunday(year, 3, 2), time(7, 0), tzinfo=timezone.utc)
    dst_end = datetime.combine(_nth_sunday(year, 11, 1), time(6, 0), tzinfo=timezone.utc)
    offset_hours = -4 if dst_start <= utc < dst_end else -5
    return utc.astimezone(timezone(timedelta(hours=offset_hours)))


def _parse_iso_utc(value: str) -> Optional[datetime]:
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
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


_DATE_RE = re.compile(DATE_PATTERN)


def _parse_date(value: str) -> Optional[date]:
    """Strict YYYY-MM-DD calendar date; non-canonical forms such as 2026-04-1 are rejected."""
    if not isinstance(value, str) or _DATE_RE.match(value) is None:
        return None
    try:
        return date(int(value[0:4]), int(value[5:7]), int(value[8:10]))
    except ValueError:
        return None


def _fmt_utc(dt: datetime) -> str:
    utc = dt.astimezone(timezone.utc)
    if utc.microsecond:
        return utc.strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"
    return utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def _local_date_str(dt: datetime) -> str:
    return _eastern_local(dt).date().isoformat()


# --------------------------------------------------------------------------------------
# Small argument / response helpers
# --------------------------------------------------------------------------------------

def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


def _is_nonempty_str(value) -> bool:
    return isinstance(value, str) and value != ""


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    payload: Dict[str, object] = {"code": code, "message": message}
    if field is not None:
        payload["field"] = field
    return {"error": payload}


def _errors_refusal(errors: List[dict]) -> dict:
    return {
        "error": {
            "code": "VALIDATION_ERROR",
            "message": "the draft cannot be exported until every reported condition is resolved",
            "errors": errors,
        }
    }


def _model_refusal(exc: Exception, label: str) -> dict:
    """Turn a schema/constraint failure into a structured refusal instead of an exception."""
    message = str(exc)
    field: Optional[str] = None
    try:
        first = exc.errors()[0]
        message = str(first.get("msg", message))
        loc = first.get("loc") or ()
        if loc:
            field = str(loc[-1])
    except Exception:
        pass
    return _err("VALIDATION_ERROR", f"{label} is not schema-valid: {message}", field)


def _page_check(limit, offset) -> Optional[dict]:
    if not _is_int(limit) or limit < 1:
        return _err("VALIDATION_ERROR", "limit must be a positive integer", "limit")
    if not _is_int(offset) or offset < 0:
        return _err("VALIDATION_ERROR", "offset must be a non-negative integer", "offset")
    return None


def _seq_of(record_id: str) -> int:
    digits = "".join(ch for ch in str(record_id) if ch.isdigit())
    return int(digits) if digits else 0


# --------------------------------------------------------------------------------------
# Reference records
# --------------------------------------------------------------------------------------

class Laboratory(BaseModel):
    laboratory_id: str = Field(description="Local laboratory identifier (not a verified NSSP lab number).")
    name: str = Field(description="Laboratory name.")
    location: str = Field(description="Laboratory location.")
    timezone: str = Field(description="IANA time zone used for local calendar dates.")
    program_id: str = Field(description="Shellfish program identifier.")


class LabMethod(BaseModel):
    method_id: str = Field(description="Method code.")
    name: str = Field(description="Method name.")
    analyte: Literal["FECAL_COLIFORM", "VIBRIO_PARAHAEMOLYTICUS"] = Field(
        description="Analyte the method measures."
    )
    matrix: Literal["TISSUE_HOMOGENATE"] = Field(description="Sample matrix for this laboratory.")
    unit: Literal["MPN_PER_100ML", "PRESENCE_ABSENCE"] = Field(description="Reported unit.")
    basis: str = Field(description="Method basis / reference.")
    reportable_in_wire: bool = Field(description="Whether the method supplies a wire value.")


class Analyst(BaseModel):
    analyst_id: str = Field(description="Analyst identifier.")
    name: str = Field(description="Analyst name.")
    role: str = Field(description="Laboratory role.")
    qualified_methods: List[str] = Field(default_factory=list, description="Methods the analyst is qualified for.")
    competency_status: Literal["QUALIFIED", "PROVISIONAL", "EXPIRED"] = Field(
        description="Current competency status."
    )
    qualification_expires_on: str = Field(pattern=DATE_PATTERN, description="Qualification expiry date, YYYY-MM-DD.")


class ProgramSeason(BaseModel):
    program_id: str = Field(description="Program identifier.")
    name: str = Field(description="Program name.")
    start_date: str = Field(pattern=DATE_PATTERN, description="Season activity window start, YYYY-MM-DD.")
    end_date: str = Field(pattern=DATE_PATTERN, description="Season activity window end, YYYY-MM-DD.")
    timezone: str = Field(description="IANA time zone for the season window.")


def _default_laboratory() -> Laboratory:
    return Laboratory(
        laboratory_id="LAB-WACH-001",
        name="Wachapreague Shellfish Pathology Laboratory",
        location="Wachapreague, VA",
        timezone="America/New_York",
        program_id=PROGRAM_ID,
    )


def _default_program_season() -> ProgramSeason:
    return ProgramSeason(
        program_id=PROGRAM_ID,
        name="2026 Eastern Shore oyster aquaculture season",
        start_date="2026-03-01",
        end_date="2026-11-30",
        timezone="America/New_York",
    )


def _default_methods() -> Dict[str, LabMethod]:
    rows = [
        LabMethod(
            method_id="FC-MPN-5T",
            name="Fecal coliform multiple-tube MPN",
            analyte="FECAL_COLIFORM",
            matrix="TISSUE_HOMOGENATE",
            unit="MPN_PER_100ML",
            basis="FDA BAM Chapter 4 / SM 9221E",
            reportable_in_wire=True,
        ),
        LabMethod(
            method_id="VP-CULT-9",
            name="Vibrio parahaemolyticus culture and isolation",
            analyte="VIBRIO_PARAHAEMOLYTICUS",
            matrix="TISSUE_HOMOGENATE",
            unit="PRESENCE_ABSENCE",
            basis="FDA BAM Chapter 9",
            reportable_in_wire=True,
        ),
        LabMethod(
            method_id="VP-PCR-TLH",
            name="Vibrio parahaemolyticus species confirmation (tlh)",
            analyte="VIBRIO_PARAHAEMOLYTICUS",
            matrix="TISSUE_HOMOGENATE",
            unit="PRESENCE_ABSENCE",
            basis="FDA BAM Chapter 9 confirmatory PCR",
            reportable_in_wire=True,
        ),
        LabMethod(
            method_id="VP-PCR-TDH",
            name="Vibrio parahaemolyticus tdh virulence marker",
            analyte="VIBRIO_PARAHAEMOLYTICUS",
            matrix="TISSUE_HOMOGENATE",
            unit="PRESENCE_ABSENCE",
            basis="Local virulence-marker typing",
            reportable_in_wire=False,
        ),
        LabMethod(
            method_id="VP-PCR-TRH",
            name="Vibrio parahaemolyticus trh virulence marker",
            analyte="VIBRIO_PARAHAEMOLYTICUS",
            matrix="TISSUE_HOMOGENATE",
            unit="PRESENCE_ABSENCE",
            basis="Local virulence-marker typing",
            reportable_in_wire=False,
        ),
    ]
    return {row.method_id: row for row in rows}


def _default_analysts() -> Dict[str, Analyst]:
    rows = [
        Analyst(
            analyst_id="A-001",
            name="Lead Microbiologist",
            role="LEAD_MICROBIOLOGIST",
            qualified_methods=["FC-MPN-5T", "VP-CULT-9", "VP-PCR-TLH", "VP-PCR-TDH", "VP-PCR-TRH"],
            competency_status="QUALIFIED",
            qualification_expires_on="2026-12-31",
        ),
        Analyst(
            analyst_id="A-002",
            name="Microbiologist",
            role="MICROBIOLOGIST",
            qualified_methods=["FC-MPN-5T", "VP-CULT-9", "VP-PCR-TLH"],
            competency_status="QUALIFIED",
            qualification_expires_on="2026-12-31",
        ),
        Analyst(
            analyst_id="A-003",
            name="Laboratory Technician",
            role="TECHNICIAN",
            qualified_methods=["FC-MPN-5T", "VP-CULT-9"],
            competency_status="PROVISIONAL",
            qualification_expires_on="2026-09-30",
        ),
    ]
    return {row.analyst_id: row for row in rows}


def _default_reason_codes() -> List[str]:
    return [
        "SAMPLE_IDENTITY_ERROR",
        "SAMPLE_DATE_ERROR",
        "GROWING_AREA_ERROR",
        "ACCESSION_ERROR",
        "QC_FAILURE",
        "ORDER_CANCELLED",
        "OTHER",
    ]


# --------------------------------------------------------------------------------------
# Operational records
# --------------------------------------------------------------------------------------

class ReceivedSampleOrder(BaseModel):
    sample_order_id: str = Field(description="Authority business key, preserved verbatim.")
    version: int = Field(ge=1, description="Positive version number; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Null only for version 1; otherwise the immediately preceding version."
    )
    growing_area_id: str = Field(description="Authority growing-area identifier, preserved verbatim.")
    sample_date: str = Field(pattern=DATE_PATTERN, description="America/New_York sample date, YYYY-MM-DD.")
    sample_type: Literal["WATER", "TISSUE"] = Field(
        description="WATER or TISSUE; this laboratory accepts only TISSUE."
    )
    status: Literal["REQUESTED", "COLLECTED", "CANCELLED"] = Field(
        description="Wire status; uppercase and never null."
    )
    received_at: str = Field(description="Local audit timestamp of the import (ISO 8601 UTC); never part of the wire.")


class SampleAccession(BaseModel):
    accession_id: str = Field(description="Local accession identifier.")
    sample_order_id: str = Field(description="Received order business key the accession is tied to.")
    sample_order_version: int = Field(ge=1, description="Exact received order version accessioned.")
    received_at: str = Field(description="ISO 8601 UTC timestamp of specimen receipt.")
    received_local_date: str = Field(pattern=DATE_PATTERN, description="America/New_York local receipt date.")
    condition: Literal["ACCEPTABLE", "UNSATISFACTORY"] = Field(description="Recorded specimen condition.")
    received_temperature_c: float = Field(description="Received specimen temperature in degrees Celsius.")
    container_intact: bool = Field(description="Whether the specimen container arrived intact.")
    seal_intact: bool = Field(description="Whether the specimen seal arrived intact.")
    analyst_id: str = Field(description="Known analyst who received the specimen.")
    disposition: Literal["ACCEPTED", "REJECTED"] = Field(description="Derived disposition of the specimen.")
    status: Literal["ACCESSIONED", "VOID"] = Field(description="ACCESSIONED until voided by void_sample_accession.")


class QcBatch(BaseModel):
    qc_batch_id: str = Field(description="Local QC batch identifier.")
    accession_id: str = Field(description="Accession whose specimen was controlled.")
    method_id: Literal["FC-MPN-5T", "VP-CULT-9", "VP-PCR-TLH", "VP-PCR-TDH", "VP-PCR-TRH"] = Field(
        description="Method controlled."
    )
    control_type: Literal["POSITIVE", "NEGATIVE", "STERILITY", "MATRIX"] = Field(description="Control type.")
    passed: bool = Field(description="Observed pass or fail of the control.")
    performed_at: str = Field(description="ISO 8601 UTC timestamp the control was performed.")
    analyst_id: str = Field(description="Known analyst who performed the control.")
    status: Literal["RECORDED", "VOID"] = Field(description="RECORDED until voided by void_bench_evidence.")


class ColiformMeasurement(BaseModel):
    measurement_id: str = Field(description="Local measurement identifier.")
    accession_id: str = Field(description="Accession whose tissue homogenate was measured.")
    method_id: Literal["FC-MPN-5T"] = Field(description="Reportable coliform method.")
    dilution_series: str = Field(description="Dilution series used.")
    mpn_value: int = Field(ge=0, description="Tissue-homogenate fecal coliform MPN per 100 mL.")
    confirmed_at: str = Field(description="ISO 8601 UTC timestamp the measurement was confirmed.")
    analyst_id: str = Field(description="Known analyst who confirmed the measurement.")
    status: Literal["RECORDED", "VOID"] = Field(description="RECORDED until voided by void_bench_evidence.")


class VibrioObservation(BaseModel):
    observation_id: str = Field(description="Local observation identifier.")
    accession_id: str = Field(description="Accession whose tissue was examined.")
    method_id: Literal["VP-CULT-9", "VP-PCR-TLH", "VP-PCR-TDH", "VP-PCR-TRH"] = Field(description="Method used.")
    target: Literal["VP_SPECIES", "TDH", "TRH"] = Field(
        description="VP_SPECIES, TDH or TRH; only VP_SPECIES determines the wire boolean."
    )
    result: Literal["PRESENT", "ABSENT", "NOT_TESTED", "INVALID"] = Field(description="Observed result.")
    confirmed_at: str = Field(description="ISO 8601 UTC timestamp the observation was confirmed.")
    analyst_id: str = Field(description="Known analyst who confirmed the observation.")
    status: Literal["RECORDED", "VOID"] = Field(description="RECORDED until voided by void_bench_evidence.")


class LabResultDraft(BaseModel):
    draft_id: str = Field(description="Local draft identifier.")
    operation: Literal["ISSUE", "FINALIZE", "CORRECT", "VOID", "REPLACE"] = Field(description="Staged operation.")
    state: Literal["DRAFT", "DISCARDED", "EXPORTED"] = Field(description="Local draft state.")
    accession_id: Optional[str] = Field(
        default=None, description="Accession supplying evidence and QC; null for VOID."
    )
    base_lab_result_id: Optional[str] = Field(
        default=None, description="Result being finalized, corrected, voided or replaced; null for ISSUE."
    )
    base_version: Optional[int] = Field(
        default=None, description="Current version of the base result when composed; null for ISSUE."
    )
    target_status: Optional[Literal["PRELIMINARY", "FINAL"]] = Field(
        default=None, description="Wire status for ISSUE and REPLACE; null for FINALIZE, CORRECT and VOID."
    )
    sample_order_id: str = Field(description="Sample-order business key captured for the prospective version.")
    growing_area_id: str = Field(description="Growing-area identifier captured for the prospective version.")
    sample_date: str = Field(pattern=DATE_PATTERN, description="America/New_York sample date captured for the version.")
    fecal_coliform_mpn: int = Field(ge=0, description="Prospective integer MPN per 100 mL.")
    vibrio_parahaemolyticus_present: bool = Field(description="Prospective Vibrio parahaemolyticus boolean.")
    result_date: str = Field(pattern=DATE_PATTERN, description="America/New_York issue date for the prospective version.")
    source_coliform_measurement_id: Optional[str] = Field(
        default=None, description="Measurement referenced by ISSUE, CORRECT or REPLACE; null otherwise."
    )
    source_vibrio_observation_id: Optional[str] = Field(
        default=None, description="VP_SPECIES observation referenced by ISSUE, CORRECT or REPLACE; null otherwise."
    )


class LabResultVersion(BaseModel):
    lab_result_id: str = Field(description="Laboratory business key, fixed for the life of the result.")
    sample_order_id: str = Field(description="Order business key, fixed for the life of the result.")
    version: int = Field(ge=1, description="Positive version number; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Null only for version 1; otherwise the immediately preceding version."
    )
    replaces_lab_result_id: Optional[str] = Field(
        default=None, description="Null for an original result; the voided old lab_result_id for a replacement."
    )
    growing_area_id: str = Field(description="Growing-area identifier, fixed for the life of the result.")
    sample_date: str = Field(pattern=DATE_PATTERN, description="America/New_York sample date, fixed for the life of the result.")
    fecal_coliform_mpn: int = Field(ge=0, description="Tissue-homogenate fecal coliform MPN per 100 mL.")
    vibrio_parahaemolyticus_present: bool = Field(description="Vibrio parahaemolyticus presence boolean.")
    result_date: str = Field(pattern=DATE_PATTERN, description="America/New_York issue date of this version.")
    status: Literal["PRELIMINARY", "FINAL", "CORRECTED", "VOID"] = Field(description="Wire status of this version.")


# --------------------------------------------------------------------------------------
# Main state model
# --------------------------------------------------------------------------------------

class WachapreagueShellfishLabState(BaseModel):
    current_time: str = Field(
        default=DEFAULT_CURRENT_TIME, description="Runtime clock, ISO 8601 UTC; tools never advance it."
    )
    laboratory: Laboratory = Field(default_factory=_default_laboratory, description="Laboratory reference record.")
    program_season: ProgramSeason = Field(default_factory=_default_program_season, description="Program season reference.")
    methods: Dict[str, LabMethod] = Field(default_factory=_default_methods, description="Laboratory methods keyed by method_id.")
    analysts: Dict[str, Analyst] = Field(default_factory=_default_analysts, description="Analysts keyed by analyst_id.")
    reason_codes: List[str] = Field(default_factory=_default_reason_codes, description="Local audit reason codes (never on the wire).")
    received_sample_orders: Dict[str, ReceivedSampleOrder] = Field(
        default_factory=dict, description="Received order versions keyed by 'sample_order_id#version'."
    )
    accessions: Dict[str, SampleAccession] = Field(default_factory=dict, description="Local accessions keyed by accession_id.")
    qc_batches: Dict[str, QcBatch] = Field(default_factory=dict, description="QC batches keyed by qc_batch_id.")
    coliform_measurements: Dict[str, ColiformMeasurement] = Field(
        default_factory=dict, description="Coliform measurements keyed by measurement_id."
    )
    vibrio_observations: Dict[str, VibrioObservation] = Field(
        default_factory=dict, description="Vibrio observations keyed by observation_id."
    )
    result_drafts: Dict[str, LabResultDraft] = Field(default_factory=dict, description="Result drafts keyed by draft_id.")
    lab_results: Dict[str, LabResultVersion] = Field(
        default_factory=dict, description="Exported result versions keyed by 'lab_result_id#version'."
    )
    accession_seq: int = Field(default=0, ge=0, description="Last issued accession number.")
    qc_seq: int = Field(default=0, ge=0, description="Last issued QC batch number.")
    measurement_seq: int = Field(default=0, ge=0, description="Last issued coliform measurement number.")
    vibrio_seq: int = Field(default=0, ge=0, description="Last issued Vibrio observation number.")
    draft_seq: int = Field(default=0, ge=0, description="Last issued draft number.")
    lab_result_seq: int = Field(default=0, ge=0, description="Last issued lab result number.")


DATABASE_SCHEMA = [
    Laboratory,
    LabMethod,
    Analyst,
    ProgramSeason,
    ReceivedSampleOrder,
    SampleAccession,
    QcBatch,
    ColiformMeasurement,
    VibrioObservation,
    LabResultDraft,
    LabResultVersion,
    WachapreagueShellfishLabState,
]


# --------------------------------------------------------------------------------------
# Authoring policy and invariants
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/laboratory",
        "/program_season",
        "/methods",
        "/analysts",
        "/reason_codes",
        "/received_sample_orders",
        "/accessions",
        "/qc_batches",
        "/coliform_measurements",
        "/vibrio_observations",
        "/result_drafts",
        "/lab_results",
    ],
    "advance": [],
    "protected": [
        "/laboratory/laboratory_id",
        "/received_sample_orders/*/sample_order_id",
        "/received_sample_orders/*/version",
        "/received_sample_orders/*/predecessor_version",
        "/received_sample_orders/*/growing_area_id",
        "/received_sample_orders/*/sample_date",
        "/received_sample_orders/*/sample_type",
        "/lab_results/*/lab_result_id",
        "/lab_results/*/version",
        "/lab_results/*/predecessor_version",
        "/lab_results/*/sample_order_id",
        "/lab_results/*/growing_area_id",
        "/lab_results/*/sample_date",
        "/lab_results/*/replaces_lab_result_id",
    ],
    "collections": {
        "/accessions": {
            "key": "accession_id",
            "counter": "/accession_seq",
            "counter_prefix": "ACC-2026-",
            "counter_offset": 0,
        },
        "/qc_batches": {
            "key": "qc_batch_id",
            "counter": "/qc_seq",
            "counter_prefix": "QC-2026-",
            "counter_offset": 0,
        },
        "/coliform_measurements": {
            "key": "measurement_id",
            "counter": "/measurement_seq",
            "counter_prefix": "MEAS-2026-",
            "counter_offset": 0,
        },
        "/vibrio_observations": {
            "key": "observation_id",
            "counter": "/vibrio_seq",
            "counter_prefix": "VIB-2026-",
            "counter_offset": 0,
        },
        "/result_drafts": {
            "key": "draft_id",
            "counter": "/draft_seq",
            "counter_prefix": "DRAFT-2026-",
            "counter_offset": 0,
        },
    },
}


def _identity_of_result(rec: dict) -> Tuple[str, str, str, Optional[str]]:
    return (
        rec.get("sample_order_id"),
        rec.get("growing_area_id"),
        rec.get("sample_date"),
        rec.get("replaces_lab_result_id"),
    )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authored state: version chains, links and fixed identity."""
    orders = after.get("received_sample_orders") or {}
    accessions = after.get("accessions") or {}
    results = after.get("lab_results") or {}
    drafts = after.get("result_drafts") or {}

    # Append-only versioned collections.
    for name in ("received_sample_orders", "lab_results"):
        earlier = before.get(name) or {}
        later = after.get(name) or {}
        for key, rec in earlier.items():
            if later.get(key) != rec:
                raise ValueError(
                    f"{name} {key}: committed version records are read-only; "
                    f"expected {rec!r}, would become {later.get(key)!r}"
                )

    # Accession identity fields are frozen once recorded (status may move to VOID).
    frozen_accession_fields = (
        "sample_order_id",
        "sample_order_version",
        "received_at",
        "received_local_date",
        "condition",
        "received_temperature_c",
        "container_intact",
        "seal_intact",
        "analyst_id",
        "disposition",
    )
    for aid, rec in (before.get("accessions") or {}).items():
        current = (after.get("accessions") or {}).get(aid)
        if current is None:
            raise ValueError(f"accessions {aid}: accession records can only be retired, not removed")
        for field in frozen_accession_fields:
            if current.get(field) != rec.get(field):
                raise ValueError(
                    f"accession {aid}: {field} is frozen once recorded; expected {rec.get(field)!r}, "
                    f"would become {current.get(field)!r} (only status may move to VOID)"
                )

    # Received order version chain.
    for key, rec in orders.items():
        soid = rec.get("sample_order_id")
        ver = rec.get("version")
        pred = rec.get("predecessor_version")
        expected_key = f"{soid}#{ver}"
        if key != expected_key:
            raise ValueError(
                f"received sample order {key}: row key must be '{expected_key}' "
                f"(sample_order_id#version) for sample_order_id {soid!r} version {ver!r}"
            )
        if ver == 1:
            if pred is not None:
                raise ValueError(
                    f"received sample order {soid} version 1: predecessor_version must be null, got {pred!r}"
                )
        else:
            if pred != ver - 1:
                raise ValueError(
                    f"received sample order {soid} version {ver}: predecessor_version must be {ver - 1}, got {pred!r}"
                )
            if f"{soid}#{ver - 1}" not in orders:
                raise ValueError(
                    f"received sample order {soid} version {ver}: predecessor version {ver - 1} does not exist"
                )
        if rec.get("sample_type") != "TISSUE":
            raise ValueError(
                f"received sample order {soid} version {ver}: sample_type must be 'TISSUE', got {rec.get('sample_type')!r}"
            )

    # Accession links and derived disposition.
    for aid, rec in accessions.items():
        soid = rec.get("sample_order_id")
        ver = rec.get("sample_order_version")
        order_key = f"{soid}#{ver}"
        if order_key not in orders:
            raise ValueError(
                f"accession {aid}: sample_order_version refers to {order_key}, which does not exist; "
                f"acceptable values are an existing sample_order_id plus received version"
            )
        accepted = (
            rec.get("condition") == "ACCEPTABLE"
            and rec.get("container_intact") is True
            and rec.get("seal_intact") is True
        )
        expected_disposition = "ACCEPTED" if accepted else "REJECTED"
        if rec.get("disposition") != expected_disposition:
            raise ValueError(
                f"accession {aid}: disposition must be {expected_disposition} for condition "
                f"{rec.get('condition')!r}, container_intact={rec.get('container_intact')!r}, "
                f"seal_intact={rec.get('seal_intact')!r}; got {rec.get('disposition')!r}"
            )
        if rec.get("received_local_date") < orders[order_key].get("sample_date"):
            raise ValueError(
                f"accession {aid}: received_local_date {rec.get('received_local_date')!r} precedes the order "
                f"sample_date {orders[order_key].get('sample_date')!r}; receipt must be on or after the sample date"
            )

    # Bench evidence links.
    for name, label in (
        ("qc_batches", "qc_batch_id"),
        ("coliform_measurements", "measurement_id"),
        ("vibrio_observations", "observation_id"),
    ):
        for rid, rec in (after.get(name) or {}).items():
            if rec.get("accession_id") not in accessions:
                raise ValueError(
                    f"{name} {rid}: accession_id {rec.get('accession_id')!r} does not exist; "
                    f"record bench evidence against an existing {label} accession"
                )

    # Draft links.
    for did, rec in drafts.items():
        acc_id = rec.get("accession_id")
        if acc_id is not None and acc_id not in accessions:
            raise ValueError(f"result draft {did}: accession_id {acc_id!r} does not exist")
        base_id = rec.get("base_lab_result_id")
        if base_id is not None and base_id not in {r.get("lab_result_id") for r in results.values()}:
            raise ValueError(f"result draft {did}: base_lab_result_id {base_id!r} does not exist")

    # Result version chain, fixed identity and terminal VOID.
    by_result: Dict[str, List[dict]] = {}
    for key, rec in results.items():
        rid = rec.get("lab_result_id")
        ver = rec.get("version")
        pred = rec.get("predecessor_version")
        expected_key = f"{rid}#{ver}"
        if key != expected_key:
            raise ValueError(
                f"lab result {key}: row key must be '{expected_key}' (lab_result_id#version) "
                f"for lab_result_id {rid!r} version {ver!r}"
            )
        if ver == 1:
            if pred is not None:
                raise ValueError(f"lab result {rid} version 1: predecessor_version must be null, got {pred!r}")
        else:
            if pred != ver - 1:
                raise ValueError(
                    f"lab result {rid} version {ver}: predecessor_version must be {ver - 1}, got {pred!r}"
                )
            if f"{rid}#{ver - 1}" not in results:
                raise ValueError(f"lab result {rid} version {ver}: predecessor version {ver - 1} does not exist")
        by_result.setdefault(rid, []).append(rec)

    cited: Dict[str, List[str]] = {}
    for rid, versions in by_result.items():
        versions = sorted(versions, key=lambda r: r.get("version"))
        first = versions[0]
        for rec in versions:
            if _identity_of_result(rec) != _identity_of_result(first):
                raise ValueError(
                    f"lab_result_id {rid} version {rec.get('version')}: sample_order_id/growing_area_id/"
                    f"sample_date/replaces_lab_result_id are fixed for the life of the result; "
                    f"expected {_identity_of_result(first)!r}, got {_identity_of_result(rec)!r}"
                )
        for rec in versions[:-1]:
            if rec.get("status") == "VOID":
                raise ValueError(
                    f"lab_result_id {rid}: VOID is terminal, but version {rec.get('version')} is VOID while "
                    f"version {versions[-1].get('version')} also exists; acceptable shape is VOID as the "
                    f"highest version only"
                )
        replaces = first.get("replaces_lab_result_id")
        if replaces is not None:
            cited.setdefault(replaces, []).append(rid)

    for old_id, new_ids in cited.items():
        unique_new = sorted(set(new_ids))
        if len(unique_new) > 1:
            raise ValueError(
                f"voided lab_result_id {old_id} is cited by multiple replacement results "
                f"{unique_new}; at most one replacement may cite it"
            )
        if old_id not in by_result:
            raise ValueError(
                f"lab result {unique_new[0]}: replaces_lab_result_id {old_id} does not exist"
            )
        old_versions = sorted(by_result[old_id], key=lambda r: r.get("version"))
        if old_versions[-1].get("status") != "VOID":
            raise ValueError(
                f"lab result {unique_new[0]}: replaces_lab_result_id {old_id} must name a result whose "
                f"current version is VOID, got {old_versions[-1].get('status')!r}"
            )


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------

class WachapreagueShellfishLab:
    """State shellfish pathology laboratory console at Wachapreague, Virginia."""

    def __init__(self, config: dict):
        self.config = WachapreagueShellfishLabState(**config)

    # ---------------------------------------------------------------- time helpers
    def _now(self) -> datetime:
        parsed = _parse_iso_utc(self.config.current_time)
        if parsed is None:
            return datetime(2026, 4, 15, 13, 0, tzinfo=timezone.utc)
        return parsed

    def _today(self) -> str:
        return _local_date_str(self._now())

    # ---------------------------------------------------------------- lookups
    def _order_versions(self, sample_order_id: str) -> List[ReceivedSampleOrder]:
        rows = [
            o for o in self.config.received_sample_orders.values() if o.sample_order_id == sample_order_id
        ]
        return sorted(rows, key=lambda o: o.version)

    def _current_order(self, sample_order_id: str) -> Optional[ReceivedSampleOrder]:
        rows = self._order_versions(sample_order_id)
        return rows[-1] if rows else None

    def _order_version(self, sample_order_id: str, version: int) -> Optional[ReceivedSampleOrder]:
        for o in self.config.received_sample_orders.values():
            if o.sample_order_id == sample_order_id and o.version == version:
                return o
        return None

    def _current_result(self, lab_result_id: str) -> Optional[LabResultVersion]:
        rows = [r for r in self.config.lab_results.values() if r.lab_result_id == lab_result_id]
        if not rows:
            return None
        return sorted(rows, key=lambda r: r.version)[-1]

    def _current_measurement(self, accession_id: str) -> Optional[ColiformMeasurement]:
        rows = [
            m
            for m in self.config.coliform_measurements.values()
            if m.accession_id == accession_id and m.status == "RECORDED"
        ]
        if not rows:
            return None
        return max(rows, key=lambda m: (m.confirmed_at, _seq_of(m.measurement_id)))

    def _current_vp_observation(self, accession_id: str) -> Optional[VibrioObservation]:
        rows = [
            v
            for v in self.config.vibrio_observations.values()
            if v.accession_id == accession_id and v.target == "VP_SPECIES" and v.status == "RECORDED"
        ]
        if not rows:
            return None
        return max(rows, key=lambda v: (v.confirmed_at, _seq_of(v.observation_id)))

    def _current_qc_batches(self, accession_id: str) -> List[QcBatch]:
        latest: Dict[Tuple[str, str], QcBatch] = {}
        for b in self.config.qc_batches.values():
            if b.accession_id != accession_id or b.status != "RECORDED":
                continue
            key = (b.method_id, b.control_type)
            current = latest.get(key)
            if current is None or (b.performed_at, _seq_of(b.qc_batch_id)) > (
                current.performed_at,
                _seq_of(current.qc_batch_id),
            ):
                latest[key] = b
        return [latest[k] for k in sorted(latest.keys())]

    def _is_cited_by_replacement(self, lab_result_id: str) -> bool:
        return any(
            r.replaces_lab_result_id == lab_result_id for r in self.config.lab_results.values()
        )

    def _next_id(self, attr: str, prefix: str, taken: set) -> Tuple[str, int]:
        """Peek the next free identifier without mutating the counter; commit once the record is valid."""
        number = getattr(self.config, attr)
        while True:
            number += 1
            candidate = f"{prefix}{number:04d}"
            if candidate not in taken:
                return candidate, number

    # ---------------------------------------------------------------- composition helpers
    def _accession_identity(self, accession_id: str) -> Tuple[Optional[dict], Optional[dict]]:
        acc = self.config.accessions.get(accession_id)
        if acc is None:
            return None, _err(
                "ACCESSION_NOT_FOUND",
                f"accession_id {accession_id} does not exist",
                "accession_id",
            )
        if acc.status != "ACCESSIONED":
            return None, _err(
                "ACCESSION_NOT_ACTIVE",
                f"accession {accession_id} is {acc.status} and cannot support a new result",
                "accession_id",
            )
        if acc.disposition != "ACCEPTED":
            return None, _err(
                "ACCESSION_REJECTED",
                f"accession {accession_id} has disposition REJECTED; a rejected specimen cannot support a result",
                "accession_id",
            )
        order_version = self._order_version(acc.sample_order_id, acc.sample_order_version)
        if order_version is None:
            return None, _err(
                "ORDER_VERSION_NOT_FOUND",
                f"accessioned order version {acc.sample_order_id} version {acc.sample_order_version} is missing",
                "accession_id",
            )
        current = self._current_order(acc.sample_order_id)
        if current is None:
            return None, _err(
                "ORDER_NOT_FOUND",
                f"sample_order_id {acc.sample_order_id} has no received version",
                "accession_id",
            )
        if current.status == "CANCELLED":
            return None, _err(
                "ORDER_CANCELLED",
                f"the current version {current.version} of {current.sample_order_id} is CANCELLED; "
                f"no new result may be issued for that sample identity",
                "accession_id",
            )
        if (
            current.growing_area_id != order_version.growing_area_id
            or current.sample_date != order_version.sample_date
        ):
            return None, _err(
                "ORDER_IDENTITY_CHANGED",
                f"the current order version {current.version} of {current.sample_order_id} carries growing_area_id "
                f"{current.growing_area_id} and sample_date {current.sample_date}, which no longer match accessioned "
                f"version {order_version.version} ({order_version.growing_area_id}, {order_version.sample_date}); "
                f"void the old result and accession the corrected order",
                "sample_order_id",
            )
        return {
            "sample_order_id": order_version.sample_order_id,
            "growing_area_id": order_version.growing_area_id,
            "sample_date": order_version.sample_date,
        }, None

    def _compose_evidence(self, accession_id: str) -> Tuple[Optional[dict], Optional[dict]]:
        identity, error = self._accession_identity(accession_id)
        if error is not None:
            return None, error
        measurement = self._current_measurement(accession_id)
        if measurement is None:
            return None, _err(
                "COLIFORM_MISSING",
                f"accession {accession_id} has no current non-void coliform measurement; record one with "
                f"record_coliform_measurement",
                "fecal_coliform_mpn",
            )
        observation = self._current_vp_observation(accession_id)
        if observation is None or observation.result not in ("PRESENT", "ABSENT"):
            current_result = observation.result if observation is not None else "none"
            return None, _err(
                "VIBRIO_MISSING",
                f"accession {accession_id} has no current VP_SPECIES observation of PRESENT or ABSENT "
                f"(current: {current_result}); record one with record_vibrio_observation",
                "vibrio_parahaemolyticus_present",
            )
        data = dict(identity)
        data["fecal_coliform_mpn"] = measurement.mpn_value
        data["vibrio_parahaemolyticus_present"] = observation.result == "PRESENT"
        data["source_coliform_measurement_id"] = measurement.measurement_id
        data["source_vibrio_observation_id"] = observation.observation_id
        return data, None

    def _validate_date_bounds(self, result_date: str, sample_date: str, operation: str) -> Optional[dict]:
        parsed = _parse_date(result_date)
        if parsed is None:
            return _err(
                "VALIDATION_ERROR",
                "result_date must be a calendar date in YYYY-MM-DD form",
                "result_date",
            )
        sample_parsed = _parse_date(sample_date)
        if sample_parsed is None:
            return _err(
                "VALIDATION_ERROR",
                f"sample_date must be a calendar date in YYYY-MM-DD form, got {sample_date!r}",
                "sample_date",
            )
        today_text = self._today()
        today = _parse_date(today_text)
        if today is None:
            return _err(
                "VALIDATION_ERROR",
                "the laboratory clock does not resolve to a calendar date",
                "result_date",
            )
        if parsed < sample_parsed:
            return _err(
                "RESULT_DATE_BEFORE_SAMPLE_DATE",
                f"result_date {result_date} precedes sample_date {sample_date}",
                "result_date",
            )
        if parsed > today:
            return _err(
                "RESULT_DATE_IN_FUTURE",
                f"result_date {result_date} is later than the current America/New_York date {today_text}",
                "result_date",
            )
        if operation == "VOID" and parsed != today:
            return _err(
                "VOID_RESULT_DATE_NOT_CURRENT",
                f"a VOID version is issued with the current America/New_York date {today_text}",
                "result_date",
            )
        return None

    def _validate_draft(self, draft: LabResultDraft) -> List[dict]:
        errors: List[dict] = []
        if draft.state != "DRAFT":
            return [
                {
                    "code": "DRAFT_NOT_EDITABLE",
                    "message": f"draft {draft.draft_id} is {draft.state}; only a DRAFT can be exported",
                    "field": "state",
                }
            ]

        today_text = self._today()
        today = _parse_date(today_text)
        parsed_result_date = _parse_date(draft.result_date)
        parsed_sample_date = _parse_date(draft.sample_date)
        if parsed_result_date is None:
            errors.append(
                {
                    "code": "INVALID_RESULT_DATE",
                    "message": "result_date must be a calendar date in YYYY-MM-DD form",
                    "field": "result_date",
                }
            )
        elif parsed_sample_date is None:
            errors.append(
                {
                    "code": "INVALID_SAMPLE_DATE",
                    "message": f"sample_date {draft.sample_date!r} is not a calendar date in YYYY-MM-DD form",
                    "field": "sample_date",
                }
            )
        elif today is None:
            errors.append(
                {
                    "code": "INVALID_LABORATORY_DATE",
                    "message": "the laboratory clock does not resolve to a calendar date",
                    "field": "result_date",
                }
            )
        else:
            if parsed_result_date < parsed_sample_date:
                errors.append(
                    {
                        "code": "RESULT_DATE_BEFORE_SAMPLE_DATE",
                        "message": f"result_date {draft.result_date} precedes sample_date {draft.sample_date}",
                        "field": "result_date",
                    }
                )
            if parsed_result_date > today:
                errors.append(
                    {
                        "code": "RESULT_DATE_IN_FUTURE",
                        "message": f"result_date {draft.result_date} is later than the current America/New_York date {today_text}",
                        "field": "result_date",
                    }
                )
            if draft.operation == "VOID" and parsed_result_date != today:
                errors.append(
                    {
                        "code": "VOID_RESULT_DATE_NOT_CURRENT",
                        "message": f"a VOID version is issued with the current America/New_York date {today_text}",
                        "field": "result_date",
                    }
                )

        base: Optional[LabResultVersion] = None
        if draft.base_lab_result_id is not None:
            base = self._current_result(draft.base_lab_result_id)
            if base is None:
                errors.append(
                    {
                        "code": "BASE_RESULT_NOT_FOUND",
                        "message": f"lab_result_id {draft.base_lab_result_id} does not exist",
                        "field": "base_lab_result_id",
                    }
                )

        if draft.operation == "ISSUE" and draft.base_lab_result_id is not None:
            errors.append(
                {
                    "code": "BASE_RESULT_NOT_ALLOWED",
                    "message": "an ISSUE draft must not name a base_lab_result_id",
                    "field": "base_lab_result_id",
                }
            )
        if draft.operation != "ISSUE" and draft.base_lab_result_id is None:
            errors.append(
                {
                    "code": "BASE_RESULT_REQUIRED",
                    "message": f"{draft.operation} requires a base_lab_result_id",
                    "field": "base_lab_result_id",
                }
            )
        if draft.operation in ("ISSUE", "REPLACE"):
            if draft.target_status not in ("PRELIMINARY", "FINAL"):
                errors.append(
                    {
                        "code": "TARGET_STATUS_REQUIRED",
                        "message": f"{draft.operation} requires target_status PRELIMINARY or FINAL",
                        "field": "target_status",
                    }
                )
        elif draft.target_status is not None:
            errors.append(
                {
                    "code": "TARGET_STATUS_NOT_ALLOWED",
                    "message": f"{draft.operation} derives its status and must not set target_status",
                    "field": "target_status",
                }
            )

        if base is not None:
            if draft.operation == "FINALIZE":
                if base.status != "PRELIMINARY":
                    errors.append(
                        {
                            "code": "BASE_STATUS_INVALID",
                            "message": f"FINALIZE requires the current version of {base.lab_result_id} to be "
                            f"PRELIMINARY, but it is {base.status}",
                            "field": "base_lab_result_id",
                        }
                    )
            elif draft.operation == "CORRECT":
                if base.status == "VOID":
                    errors.append(
                        {
                            "code": "BASE_RESULT_VOID",
                            "message": f"{base.lab_result_id} version {base.version} is VOID; VOID is terminal for that "
                            f"lab_result_id, so a correction is impossible",
                            "field": "base_lab_result_id",
                        }
                    )
            elif draft.operation == "VOID":
                if base.status == "VOID":
                    errors.append(
                        {
                            "code": "BASE_RESULT_VOID",
                            "message": f"{base.lab_result_id} version {base.version} is already VOID; VOID is terminal",
                            "field": "base_lab_result_id",
                        }
                    )
            elif draft.operation == "REPLACE":
                if base.status != "VOID":
                    errors.append(
                        {
                            "code": "BASE_NOT_VOID",
                            "message": f"REPLACE requires the current version of {base.lab_result_id} to be VOID, "
                            f"but it is {base.status}; void it first",
                            "field": "base_lab_result_id",
                        }
                    )
                elif self._is_cited_by_replacement(base.lab_result_id):
                    errors.append(
                        {
                            "code": "REPLACE_ALREADY_CITED",
                            "message": f"voided lab_result_id {base.lab_result_id} is already cited by a replacement "
                            f"result; at most one replacement may cite it",
                            "field": "base_lab_result_id",
                        }
                    )

            if draft.operation in ("FINALIZE", "CORRECT", "VOID") and draft.base_version != base.version:
                errors.append(
                    {
                        "code": "STALE_BASE_VERSION",
                        "message": f"draft was composed against version {draft.base_version} but {base.lab_result_id} "
                        f"is now at version {base.version}; refresh the draft with update_result_draft",
                        "field": "base_version",
                    }
                )

            if draft.operation == "CORRECT" and base.status != "VOID":
                if (draft.sample_order_id, draft.growing_area_id, draft.sample_date) != (
                    base.sample_order_id,
                    base.growing_area_id,
                    base.sample_date,
                ):
                    errors.append(
                        {
                            "code": "SAMPLE_IDENTITY_MISMATCH",
                            "message": f"a correction must keep sample_order_id {base.sample_order_id}, growing_area_id "
                            f"{base.growing_area_id} and sample_date {base.sample_date}; use REPLACE for a wrong "
                            f"sample identity",
                            "field": "sample_order_id",
                        }
                    )
                elif (
                    draft.fecal_coliform_mpn,
                    draft.vibrio_parahaemolyticus_present,
                    draft.result_date,
                ) == (
                    base.fecal_coliform_mpn,
                    base.vibrio_parahaemolyticus_present,
                    base.result_date,
                ):
                    errors.append(
                        {
                            "code": "CORRECTION_REQUIRES_CHANGE",
                            "message": f"the draft repeats version {base.version} of {base.lab_result_id} unchanged; "
                            f"a CORRECTED version must change the MPN, the Vibrio result or the result_date, "
                            f"otherwise discard the draft",
                            "field": "fecal_coliform_mpn",
                        }
                    )

        accession: Optional[SampleAccession] = None
        if draft.operation != "VOID":
            accession = self.config.accessions.get(draft.accession_id or "")
            if accession is None:
                errors.append(
                    {
                        "code": "ACCESSION_NOT_FOUND",
                        "message": f"accession_id {draft.accession_id} does not exist",
                        "field": "accession_id",
                    }
                )
            else:
                if accession.status != "ACCESSIONED" or accession.disposition != "ACCEPTED":
                    errors.append(
                        {
                            "code": "ACCESSION_NOT_ACTIVE",
                            "message": f"accession {accession.accession_id} is {accession.status} with disposition "
                            f"{accession.disposition}; only an ACCESSIONED and ACCEPTED specimen can support an export",
                            "field": "accession_id",
                        }
                    )
                order_version = self._order_version(accession.sample_order_id, accession.sample_order_version)
                current_order = self._current_order(accession.sample_order_id)
                if order_version is None or current_order is None:
                    errors.append(
                        {
                            "code": "ORDER_NOT_FOUND",
                            "message": f"the received order version {accession.sample_order_id} "
                            f"version {accession.sample_order_version} is missing",
                            "field": "sample_order_id",
                        }
                    )
                else:
                    if current_order.status == "CANCELLED":
                        errors.append(
                            {
                                "code": "ORDER_CANCELLED",
                                "message": f"the current version {current_order.version} of {current_order.sample_order_id} "
                                f"is CANCELLED; no non-VOID result may be exported for that sample identity",
                                "field": "sample_order_id",
                            }
                        )
                    if (
                        current_order.growing_area_id != order_version.growing_area_id
                        or current_order.sample_date != order_version.sample_date
                    ):
                        errors.append(
                            {
                                "code": "ORDER_IDENTITY_CHANGED",
                                "message": f"the current order version {current_order.version} carries growing_area_id "
                                f"{current_order.growing_area_id} and sample_date {current_order.sample_date}, no longer "
                                f"matching accessioned version {order_version.version}; void this result and use REPLACE "
                                f"with a new accession",
                                "field": "sample_order_id",
                            }
                        )
                    if (
                        draft.sample_order_id != order_version.sample_order_id
                        or draft.growing_area_id != order_version.growing_area_id
                        or draft.sample_date != order_version.sample_date
                    ):
                        errors.append(
                            {
                                "code": "SAMPLE_IDENTITY_MISMATCH",
                                "message": f"the draft identity ({draft.sample_order_id}, {draft.growing_area_id}, "
                                f"{draft.sample_date}) differs from accessioned version {order_version.version} "
                                f"({order_version.sample_order_id}, {order_version.growing_area_id}, "
                                f"{order_version.sample_date}); refresh the draft with update_result_draft",
                                "field": "sample_order_id",
                            }
                        )

            if draft.operation in ("ISSUE", "CORRECT", "REPLACE") and accession is not None:
                measurement = self._current_measurement(accession.accession_id)
                if measurement is None:
                    errors.append(
                        {
                            "code": "COLIFORM_MISSING",
                            "message": f"accession {accession.accession_id} has no current non-void coliform measurement",
                            "field": "fecal_coliform_mpn",
                        }
                    )
                elif (
                    draft.source_coliform_measurement_id != measurement.measurement_id
                    or draft.fecal_coliform_mpn != measurement.mpn_value
                ):
                    errors.append(
                        {
                            "code": "STALE_SOURCE_EVIDENCE",
                            "message": f"the draft references coliform measurement {draft.source_coliform_measurement_id} "
                            f"but the current measurement of accession {accession.accession_id} is "
                            f"{measurement.measurement_id} with mpn_value {measurement.mpn_value}; refresh the draft "
                            f"with update_result_draft",
                            "field": "source_coliform_measurement_id",
                        }
                    )
                observation = self._current_vp_observation(accession.accession_id)
                if observation is None or observation.result not in ("PRESENT", "ABSENT"):
                    errors.append(
                        {
                            "code": "VIBRIO_MISSING",
                            "message": f"accession {accession.accession_id} has no current VP_SPECIES observation of "
                            f"PRESENT or ABSENT",
                            "field": "vibrio_parahaemolyticus_present",
                        }
                    )
                elif (
                    draft.source_vibrio_observation_id != observation.observation_id
                    or draft.vibrio_parahaemolyticus_present != (observation.result == "PRESENT")
                ):
                    errors.append(
                        {
                            "code": "STALE_SOURCE_EVIDENCE",
                            "message": f"the draft references VP_SPECIES observation "
                            f"{draft.source_vibrio_observation_id} but the current observation of accession "
                            f"{accession.accession_id} is {observation.observation_id} with result "
                            f"{observation.result}; refresh the draft with update_result_draft",
                            "field": "source_vibrio_observation_id",
                        }
                    )

        resulting_status: Optional[str] = None
        if draft.operation in ("ISSUE", "REPLACE"):
            resulting_status = draft.target_status
        elif draft.operation == "FINALIZE":
            resulting_status = "FINAL"
        elif draft.operation == "CORRECT":
            resulting_status = "CORRECTED"

        if resulting_status in ("FINAL", "CORRECTED") and accession is not None:
            batches = self._current_qc_batches(accession.accession_id)
            if not batches:
                errors.append(
                    {
                        "code": "QC_NOT_RECORDED",
                        "message": f"a {resulting_status} result requires a current passed QC batch for accession "
                        f"{accession.accession_id}",
                        "field": "passed",
                    }
                )
            elif any(not batch.passed for batch in batches):
                failed = sorted(
                    batch.qc_batch_id for batch in batches if not batch.passed
                )
                errors.append(
                    {
                        "code": "QC_NOT_PASSED",
                        "message": f"a {resulting_status} result requires a current passed QC batch for accession "
                        f"{accession.accession_id}; current failed batches: {failed}",
                        "field": "passed",
                    }
                )

        return errors

    # ---------------------------------------------------------------- order import
    @tool
    def import_sample_order(
        self,
        sample_order_id: str,
        version: int,
        predecessor_version: Optional[int],
        growing_area_id: str,
        sample_date: str,
        sample_type: str,
        status: str,
    ) -> dict:
        """Import one versioned TISSUE sample order from EasternShoreShellfishAuthority.

        Accepts exactly the seven declared wire keys. Only TISSUE orders are accepted; a WATER order
        belongs to ShorelineWaterLab. A new sample_order_id must arrive at version 1 with
        predecessor_version null; a later version must equal the current version plus 1 and must name the
        current version as predecessor_version. A CANCELLED order can only continue as CANCELLED. An exact
        duplicate import is refused with DUPLICATE_IMPORT and writes nothing.

        Args:
            sample_order_id: Authority business key, preserved verbatim.
            version: Positive version number; 1 for a new ID, otherwise current version plus 1.
            predecessor_version: Null only for version 1; otherwise the prior current version.
            growing_area_id: Authority growing-area identifier, preserved verbatim.
            sample_date: America/New_York sample date in YYYY-MM-DD form.
            sample_type: WATER or TISSUE; only TISSUE is accepted here.
            status: REQUESTED, COLLECTED or CANCELLED.

        Returns:
            The stored seven-key wire object (sample_order_id, version, predecessor_version,
            growing_area_id, sample_date, sample_type, status), or an error object when refused.
        """
        if not _is_nonempty_str(sample_order_id):
            return _err("VALIDATION_ERROR", "sample_order_id must be a non-empty string", "sample_order_id")
        if not _is_int(version) or version < 1:
            return _err("VALIDATION_ERROR", "version must be a positive integer", "version")
        if predecessor_version is not None and (not _is_int(predecessor_version) or predecessor_version < 1):
            return _err(
                "VALIDATION_ERROR",
                "predecessor_version must be null or a positive integer",
                "predecessor_version",
            )
        if not _is_nonempty_str(growing_area_id):
            return _err("VALIDATION_ERROR", "growing_area_id must be a non-empty string", "growing_area_id")
        if _parse_date(sample_date) is None:
            return _err("VALIDATION_ERROR", "sample_date must be a calendar date in YYYY-MM-DD form", "sample_date")
        if sample_type not in ("WATER", "TISSUE"):
            return _err("VALIDATION_ERROR", "sample_type must be WATER or TISSUE", "sample_type")
        if sample_type != "TISSUE":
            return _err(
                "VALIDATION_ERROR",
                "sample_type must be TISSUE for this laboratory; a WATER order routes to ShorelineWaterLab",
                "sample_type",
            )
        if status not in ORDER_STATUSES:
            return _err(
                "VALIDATION_ERROR",
                "status must be REQUESTED, COLLECTED or CANCELLED",
                "status",
            )

        payload = {
            "sample_order_id": sample_order_id,
            "version": version,
            "predecessor_version": predecessor_version,
            "growing_area_id": growing_area_id,
            "sample_date": sample_date,
            "sample_type": sample_type,
            "status": status,
        }

        existing = self._order_versions(sample_order_id)
        if not existing:
            if version != 1 or predecessor_version is not None:
                return _err(
                    "VERSION_CONFLICT",
                    f"sample_order_id {sample_order_id} has no received version; the first import must be version 1 "
                    f"with predecessor_version null, got version {version} and predecessor_version "
                    f"{predecessor_version}",
                    "version",
                )
        else:
            current = existing[-1]
            if version == current.version:
                if _wire_order(current) == payload:
                    return _err(
                        "DUPLICATE_IMPORT",
                        f"sample_order_id {sample_order_id} version {version} has already been imported with this payload",
                        "version",
                    )
                return _err(
                    "VERSION_CONFLICT",
                    f"sample_order_id {sample_order_id} version {version} is already stored with a different payload; "
                    f"stored {_wire_order(current)}, received {payload}",
                    "version",
                )
            if version < current.version:
                return _err(
                    "VERSION_CONFLICT",
                    f"version {version} is stale; the current version of {sample_order_id} is {current.version}",
                    "version",
                )
            if version > current.version + 1:
                return _err(
                    "VERSION_CONFLICT",
                    f"version {version} skips versions; the next acceptable version of {sample_order_id} is "
                    f"{current.version + 1}",
                    "version",
                )
            if predecessor_version != current.version:
                return _err(
                    "PREDECESSOR_MISMATCH",
                    f"predecessor_version must equal the current version {current.version}, got "
                    f"{predecessor_version}",
                    "predecessor_version",
                )
            if current.status == "CANCELLED" and status != "CANCELLED":
                return _err(
                    "ORDER_CANCELLED",
                    f"sample_order_id {sample_order_id} version {current.version} is CANCELLED and cannot be "
                    f"reactivated; a later version must also be CANCELLED, got {status}",
                    "status",
                )

        try:
            record = ReceivedSampleOrder(
                sample_order_id=sample_order_id,
                version=version,
                predecessor_version=predecessor_version,
                growing_area_id=growing_area_id,
                sample_date=sample_date,
                sample_type=sample_type,
                status=status,
                received_at=self.config.current_time,
            )
        except ValidationError as exc:
            return _model_refusal(exc, f"sample order {sample_order_id} version {version}")
        self.config.received_sample_orders[f"{sample_order_id}#{version}"] = record
        return _wire_order(record)

    @tool
    def list_sample_orders(
        self,
        sample_order_id: Optional[str] = None,
        growing_area_id: Optional[str] = None,
        status: Optional[str] = None,
        sample_date_from: Optional[str] = None,
        sample_date_to: Optional[str] = None,
        include_history: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List received sample-order versions with every imported wire value.

        Args:
            sample_order_id: Exact authority business key filter.
            growing_area_id: Exact growing-area identifier filter.
            status: REQUESTED, COLLECTED or CANCELLED filter.
            sample_date_from: Inclusive lower bound on sample_date, YYYY-MM-DD.
            sample_date_to: Inclusive upper bound on sample_date, YYYY-MM-DD.
            include_history: True returns every version; False returns only the highest version per order.
            limit: Maximum rows to return, default 50.
            offset: Number of rows to skip, default 0.

        Returns:
            Object with orders (each row is the seven wire keys plus current), total, limit and offset.
        """
        page_error = _page_check(limit, offset)
        if page_error is not None:
            return page_error
        if sample_date_from is not None and _parse_date(sample_date_from) is None:
            return _err("VALIDATION_ERROR", "sample_date_from must be YYYY-MM-DD", "sample_date_from")
        if sample_date_to is not None and _parse_date(sample_date_to) is None:
            return _err("VALIDATION_ERROR", "sample_date_to must be YYYY-MM-DD", "sample_date_to")

        current_versions: Dict[str, int] = {}
        for order in self.config.received_sample_orders.values():
            known = current_versions.get(order.sample_order_id)
            if known is None or order.version > known:
                current_versions[order.sample_order_id] = order.version

        rows = sorted(
            self.config.received_sample_orders.values(),
            key=lambda o: (o.sample_order_id, o.version),
        )
        selected: List[dict] = []
        for order in rows:
            if sample_order_id is not None and order.sample_order_id != sample_order_id:
                continue
            if growing_area_id is not None and order.growing_area_id != growing_area_id:
                continue
            if status is not None and order.status != status:
                continue
            if sample_date_from is not None and order.sample_date < sample_date_from:
                continue
            if sample_date_to is not None and order.sample_date > sample_date_to:
                continue
            is_current = order.version == current_versions.get(order.sample_order_id)
            if not include_history and not is_current:
                continue
            row = _wire_order(order)
            row["current"] = is_current
            selected.append(row)

        total = len(selected)
        page = selected[offset: offset + limit]
        return {"orders": page, "total": total, "limit": limit, "offset": offset}

    # ---------------------------------------------------------------- accessions
    @tool
    def record_sample_accession(
        self,
        sample_order_id: str,
        sample_order_version: int,
        condition: str,
        received_temperature_c: float,
        container_intact: bool,
        seal_intact: bool,
        analyst_id: str,
        received_at: Optional[str] = None,
    ) -> dict:
        """Accession a physically delivered TISSUE specimen against the current received order version.

        The named order version must be the current version, sample_type TISSUE, and status REQUESTED or
        COLLECTED. received_at defaults to the current time, cannot be later than it, and its
        America/New_York local date must be on or after the order sample_date. Only one ACCESSIONED record
        may exist per order version. disposition is ACCEPTED only when condition is ACCEPTABLE and both
        container_intact and seal_intact are true.

        Args:
            sample_order_id: Received order business key.
            sample_order_version: Exact received version; must be current.
            condition: ACCEPTABLE or UNSATISFACTORY.
            received_temperature_c: Specimen temperature in degrees Celsius.
            container_intact: Whether the container arrived intact.
            seal_intact: Whether the seal arrived intact.
            analyst_id: A-001, A-002 or A-003.
            received_at: Optional ISO 8601 UTC receipt timestamp; defaults to current_time.

        Returns:
            The stored accession record (accession_id through status), or an error object when refused.
        """
        if not _is_nonempty_str(sample_order_id):
            return _err("VALIDATION_ERROR", "sample_order_id must be a non-empty string", "sample_order_id")
        if not _is_int(sample_order_version) or sample_order_version < 1:
            return _err(
                "VALIDATION_ERROR",
                "sample_order_version must be a positive integer",
                "sample_order_version",
            )
        if condition not in ("ACCEPTABLE", "UNSATISFACTORY"):
            return _err("VALIDATION_ERROR", "condition must be ACCEPTABLE or UNSATISFACTORY", "condition")
        if not _is_number(received_temperature_c):
            return _err(
                "VALIDATION_ERROR",
                "received_temperature_c must be a finite number of degrees Celsius",
                "received_temperature_c",
            )
        if not isinstance(container_intact, bool):
            return _err("VALIDATION_ERROR", "container_intact must be a boolean", "container_intact")
        if not isinstance(seal_intact, bool):
            return _err("VALIDATION_ERROR", "seal_intact must be a boolean", "seal_intact")
        if analyst_id not in self.config.analysts:
            return _err(
                "VALIDATION_ERROR",
                f"analyst_id must be one of {sorted(self.config.analysts.keys())}",
                "analyst_id",
            )

        order = self._order_version(sample_order_id, sample_order_version)
        if order is None:
            return _err(
                "ORDER_NOT_FOUND",
                f"no received version {sample_order_version} exists for sample_order_id {sample_order_id}",
                "sample_order_id",
            )
        current = self._current_order(sample_order_id)
        if current is None or current.version != sample_order_version:
            return _err(
                "STALE_ORDER_VERSION",
                f"sample_order_version {sample_order_version} is not current; the current version of "
                f"{sample_order_id} is {current.version if current is not None else 'missing'}",
                "sample_order_version",
            )
        if order.sample_type != "TISSUE":
            return _err(
                "VALIDATION_ERROR",
                f"sample order {sample_order_id} is {order.sample_type}; only TISSUE specimens can be accessioned here",
                "sample_order_id",
            )
        if order.status == "CANCELLED":
            return _err(
                "ORDER_CANCELLED",
                f"sample order {sample_order_id} version {sample_order_version} is CANCELLED and cannot be accessioned",
                "sample_order_id",
            )

        for existing in self.config.accessions.values():
            if (
                existing.sample_order_id == sample_order_id
                and existing.sample_order_version == sample_order_version
                and existing.status == "ACCESSIONED"
            ):
                return _err(
                    "DUPLICATE_ACCESSION",
                    f"accession {existing.accession_id} is already ACCESSIONED for {sample_order_id} version "
                    f"{sample_order_version}; void it first to record a new accession",
                    "sample_order_id",
                )

        now = self._now()
        if received_at is None:
            received_dt = now
            received_text = self.config.current_time
        else:
            received_dt = _parse_iso_utc(received_at)
            if received_dt is None:
                return _err(
                    "VALIDATION_ERROR",
                    "received_at must be an ISO 8601 UTC timestamp such as 2026-04-27T14:05:00Z",
                    "received_at",
                )
            received_text = _fmt_utc(received_dt)
        if received_dt > now:
            return _err(
                "RECEIVED_AT_IN_FUTURE",
                f"received_at {received_text} is later than the current time {self.config.current_time}",
                "received_at",
            )
        local_date = _local_date_str(received_dt)
        if local_date < order.sample_date:
            return _err(
                "ACCESSION_BEFORE_SAMPLE_DATE",
                f"specimen receipt on {local_date} (America/New_York) precedes the order sample_date "
                f"{order.sample_date}",
                "received_at",
            )

        accepted = (
            condition == "ACCEPTABLE" and container_intact is True and seal_intact is True
        )
        taken = {a.accession_id for a in self.config.accessions.values()}
        accession_id, accession_number = self._next_id("accession_seq", f"ACC-{ID_YEAR}-", taken)
        try:
            accession = SampleAccession(
                accession_id=accession_id,
                sample_order_id=sample_order_id,
                sample_order_version=sample_order_version,
                received_at=received_text,
                received_local_date=local_date,
                condition=condition,
                received_temperature_c=float(received_temperature_c),
                container_intact=container_intact,
                seal_intact=seal_intact,
                analyst_id=analyst_id,
                disposition="ACCEPTED" if accepted else "REJECTED",
                status="ACCESSIONED",
            )
        except ValidationError as exc:
            return _model_refusal(
                exc, f"accession for {sample_order_id} version {sample_order_version}"
            )
        self.config.accession_seq = accession_number
        self.config.accessions[accession.accession_id] = accession
        return accession.model_dump()

    @tool
    def void_sample_accession(self, accession_id: str) -> dict:
        """Retire a mistaken or unsuitable accession without writing any result.

        The accession moves to VOID; its bench evidence and any already exported result are left untouched.
        A new accession for the same order version may then be recorded.

        Args:
            accession_id: Local accession identifier to retire.

        Returns:
            The accession record with status VOID, or an error object when refused.
        """
        if not _is_nonempty_str(accession_id):
            return _err("VALIDATION_ERROR", "accession_id must be a non-empty string", "accession_id")
        accession = self.config.accessions.get(accession_id)
        if accession is None:
            return _err("ACCESSION_NOT_FOUND", f"accession_id {accession_id} does not exist", "accession_id")
        if accession.status == "VOID":
            return _err(
                "ACCESSION_ALREADY_VOID",
                f"accession {accession_id} is already VOID",
                "accession_id",
            )
        accession.status = "VOID"
        return accession.model_dump()

    @tool
    def list_accessions(
        self,
        sample_order_id: Optional[str] = None,
        status: Optional[str] = None,
        disposition: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List local accessions with their receipt details and current disposition.

        Args:
            sample_order_id: Exact sample-order business key filter.
            status: ACCESSIONED or VOID filter.
            disposition: ACCEPTED or REJECTED filter.
            limit: Maximum rows to return, default 50.
            offset: Number of rows to skip, default 0.

        Returns:
            Object with accessions (all accession fields), total, limit and offset.
        """
        page_error = _page_check(limit, offset)
        if page_error is not None:
            return page_error
        rows = sorted(self.config.accessions.values(), key=lambda a: _seq_of(a.accession_id))
        selected = []
        for accession in rows:
            if sample_order_id is not None and accession.sample_order_id != sample_order_id:
                continue
            if status is not None and accession.status != status:
                continue
            if disposition is not None and accession.disposition != disposition:
                continue
            selected.append(accession.model_dump())
        total = len(selected)
        return {
            "accessions": selected[offset: offset + limit],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    # ---------------------------------------------------------------- bench evidence
    @tool
    def record_qc_batch(
        self,
        accession_id: str,
        method_id: str,
        control_type: str,
        passed: bool,
        analyst_id: str,
        performed_at: Optional[str] = None,
    ) -> dict:
        """Record a method control batch for an accepted accession.

        The latest non-void batch for the same accession, method and control type is current. A FINAL or
        CORRECTED export needs at least one current batch and no current batch with passed false.

        Args:
            accession_id: ACCESSIONED accession with disposition ACCEPTED.
            method_id: FC-MPN-5T, VP-CULT-9, VP-PCR-TLH, VP-PCR-TDH or VP-PCR-TRH.
            control_type: POSITIVE, NEGATIVE, STERILITY or MATRIX.
            passed: Observed pass or fail.
            analyst_id: A-001, A-002 or A-003.
            performed_at: Optional ISO 8601 UTC timestamp; defaults to current_time.

        Returns:
            The stored QC batch record, or an error object when refused.
        """
        if not _is_nonempty_str(accession_id):
            return _err("VALIDATION_ERROR", "accession_id must be a non-empty string", "accession_id")
        if method_id not in METHOD_IDS:
            return _err("VALIDATION_ERROR", f"method_id must be one of {list(METHOD_IDS)}", "method_id")
        if control_type not in CONTROL_TYPES:
            return _err(
                "VALIDATION_ERROR",
                f"control_type must be one of {list(CONTROL_TYPES)}",
                "control_type",
            )
        if not isinstance(passed, bool):
            return _err("VALIDATION_ERROR", "passed must be a boolean", "passed")
        if analyst_id not in self.config.analysts:
            return _err(
                "VALIDATION_ERROR",
                f"analyst_id must be one of {sorted(self.config.analysts.keys())}",
                "analyst_id",
            )
        accession = self.config.accessions.get(accession_id)
        if accession is None:
            return _err("ACCESSION_NOT_FOUND", f"accession_id {accession_id} does not exist", "accession_id")
        if accession.status != "ACCESSIONED":
            return _err(
                "ACCESSION_NOT_ACTIVE",
                f"accession {accession_id} is {accession.status}",
                "accession_id",
            )
        if accession.disposition != "ACCEPTED":
            return _err(
                "ACCESSION_REJECTED",
                f"accession {accession_id} has disposition REJECTED; a rejected specimen cannot be controlled",
                "accession_id",
            )
        now = self._now()
        if performed_at is None:
            performed_text = self.config.current_time
            performed_dt = now
        else:
            performed_dt = _parse_iso_utc(performed_at)
            if performed_dt is None:
                return _err(
                    "VALIDATION_ERROR",
                    "performed_at must be an ISO 8601 UTC timestamp such as 2026-04-27T15:00:00Z",
                    "performed_at",
                )
            performed_text = _fmt_utc(performed_dt)
        if performed_dt > now:
            return _err(
                "PERFORMED_AT_IN_FUTURE",
                f"performed_at {performed_text} is later than the current time {self.config.current_time}",
                "performed_at",
            )
        received_dt = _parse_iso_utc(accession.received_at)
        if received_dt is not None and performed_dt < received_dt:
            return _err(
                "PERFORMED_BEFORE_RECEIPT",
                f"performed_at {performed_text} precedes accession receipt {accession.received_at}",
                "performed_at",
            )

        taken = {b.qc_batch_id for b in self.config.qc_batches.values()}
        qc_batch_id, qc_number = self._next_id("qc_seq", f"QC-{ID_YEAR}-", taken)
        try:
            batch = QcBatch(
                qc_batch_id=qc_batch_id,
                accession_id=accession_id,
                method_id=method_id,
                control_type=control_type,
                passed=passed,
                performed_at=performed_text,
                analyst_id=analyst_id,
                status="RECORDED",
            )
        except ValidationError as exc:
            return _model_refusal(exc, f"QC batch for accession {accession_id}")
        self.config.qc_seq = qc_number
        self.config.qc_batches[batch.qc_batch_id] = batch
        return batch.model_dump()

    @tool
    def record_coliform_measurement(
        self,
        accession_id: str,
        method_id: str,
        dilution_series: str,
        mpn_value: int,
        analyst_id: str,
        confirmed_at: Optional[str] = None,
    ) -> dict:
        """Record the resolved tissue-homogenate fecal coliform MPN for an accepted accession.

        The latest non-void measurement for the accession is current and supplies the integer wire field
        fecal_coliform_mpn. No rounding is applied.

        Args:
            accession_id: ACCESSIONED accession with disposition ACCEPTED.
            method_id: Must be FC-MPN-5T.
            dilution_series: Non-empty dilution-series description, for example 10^-1,10^-2,10^-3.
            mpn_value: Integer MPN per 100 mL, zero or greater.
            analyst_id: A-001, A-002 or A-003.
            confirmed_at: Optional ISO 8601 UTC timestamp; defaults to current_time.

        Returns:
            The stored coliform measurement record, or an error object when refused.
        """
        if not _is_nonempty_str(accession_id):
            return _err("VALIDATION_ERROR", "accession_id must be a non-empty string", "accession_id")
        if method_id != "FC-MPN-5T":
            return _err(
                "VALIDATION_ERROR",
                "method_id must be FC-MPN-5T for a reportable coliform measurement",
                "method_id",
            )
        if not _is_nonempty_str(dilution_series):
            return _err(
                "VALIDATION_ERROR",
                "dilution_series must be a non-empty string",
                "dilution_series",
            )
        if not _is_int(mpn_value) or mpn_value < 0:
            return _err(
                "VALIDATION_ERROR",
                "mpn_value must be an integer MPN per 100 mL, zero or greater",
                "mpn_value",
            )
        if analyst_id not in self.config.analysts:
            return _err(
                "VALIDATION_ERROR",
                f"analyst_id must be one of {sorted(self.config.analysts.keys())}",
                "analyst_id",
            )
        accession = self.config.accessions.get(accession_id)
        if accession is None:
            return _err("ACCESSION_NOT_FOUND", f"accession_id {accession_id} does not exist", "accession_id")
        if accession.status != "ACCESSIONED":
            return _err(
                "ACCESSION_NOT_ACTIVE",
                f"accession {accession_id} is {accession.status}",
                "accession_id",
            )
        if accession.disposition != "ACCEPTED":
            return _err(
                "ACCESSION_REJECTED",
                f"accession {accession_id} has disposition REJECTED; a rejected specimen cannot be measured",
                "accession_id",
            )
        now = self._now()
        if confirmed_at is None:
            confirmed_text = self.config.current_time
            confirmed_dt = now
        else:
            confirmed_dt = _parse_iso_utc(confirmed_at)
            if confirmed_dt is None:
                return _err(
                    "VALIDATION_ERROR",
                    "confirmed_at must be an ISO 8601 UTC timestamp",
                    "confirmed_at",
                )
            confirmed_text = _fmt_utc(confirmed_dt)
        if confirmed_dt > now:
            return _err(
                "CONFIRMED_AT_IN_FUTURE",
                f"confirmed_at {confirmed_text} is later than the current time {self.config.current_time}",
                "confirmed_at",
            )
        received_dt = _parse_iso_utc(accession.received_at)
        if received_dt is not None and confirmed_dt < received_dt:
            return _err(
                "CONFIRMED_BEFORE_RECEIPT",
                f"confirmed_at {confirmed_text} precedes accession receipt {accession.received_at}",
                "confirmed_at",
            )

        taken = {m.measurement_id for m in self.config.coliform_measurements.values()}
        measurement_id, measurement_number = self._next_id("measurement_seq", f"MEAS-{ID_YEAR}-", taken)
        try:
            measurement = ColiformMeasurement(
                measurement_id=measurement_id,
                accession_id=accession_id,
                method_id="FC-MPN-5T",
                dilution_series=dilution_series,
                mpn_value=mpn_value,
                confirmed_at=confirmed_text,
                analyst_id=analyst_id,
                status="RECORDED",
            )
        except ValidationError as exc:
            return _model_refusal(exc, f"coliform measurement for accession {accession_id}")
        self.config.measurement_seq = measurement_number
        self.config.coliform_measurements[measurement.measurement_id] = measurement
        return measurement.model_dump()

    @tool
    def record_vibrio_observation(
        self,
        accession_id: str,
        method_id: str,
        target: str,
        result: str,
        analyst_id: str,
        confirmed_at: Optional[str] = None,
    ) -> dict:
        """Record a Vibrio parahaemolyticus species or virulence-marker observation.

        The current VP_SPECIES observation of PRESENT or ABSENT supplies the wire boolean; TDH and TRH
        observations are local detail. A missing, NOT_TESTED or INVALID current VP_SPECIES observation
        blocks every result export.

        Args:
            accession_id: ACCESSIONED accession with disposition ACCEPTED.
            method_id: VP-CULT-9, VP-PCR-TLH, VP-PCR-TDH or VP-PCR-TRH.
            target: VP_SPECIES, TDH or TRH.
            result: PRESENT, ABSENT, NOT_TESTED or INVALID.
            analyst_id: A-001, A-002 or A-003.
            confirmed_at: Optional ISO 8601 UTC timestamp; defaults to current_time.

        Returns:
            The stored Vibrio observation record, or an error object when refused.
        """
        if not _is_nonempty_str(accession_id):
            return _err("VALIDATION_ERROR", "accession_id must be a non-empty string", "accession_id")
        if method_id not in ("VP-CULT-9", "VP-PCR-TLH", "VP-PCR-TDH", "VP-PCR-TRH"):
            return _err(
                "VALIDATION_ERROR",
                "method_id must be VP-CULT-9, VP-PCR-TLH, VP-PCR-TDH or VP-PCR-TRH",
                "method_id",
            )
        if target not in ("VP_SPECIES", "TDH", "TRH"):
            return _err("VALIDATION_ERROR", "target must be VP_SPECIES, TDH or TRH", "target")
        if result not in ("PRESENT", "ABSENT", "NOT_TESTED", "INVALID"):
            return _err(
                "VALIDATION_ERROR",
                "result must be PRESENT, ABSENT, NOT_TESTED or INVALID",
                "result",
            )
        if analyst_id not in self.config.analysts:
            return _err(
                "VALIDATION_ERROR",
                f"analyst_id must be one of {sorted(self.config.analysts.keys())}",
                "analyst_id",
            )
        accession = self.config.accessions.get(accession_id)
        if accession is None:
            return _err("ACCESSION_NOT_FOUND", f"accession_id {accession_id} does not exist", "accession_id")
        if accession.status != "ACCESSIONED":
            return _err(
                "ACCESSION_NOT_ACTIVE",
                f"accession {accession_id} is {accession.status}",
                "accession_id",
            )
        if accession.disposition != "ACCEPTED":
            return _err(
                "ACCESSION_REJECTED",
                f"accession {accession_id} has disposition REJECTED; a rejected specimen cannot be examined",
                "accession_id",
            )
        now = self._now()
        if confirmed_at is None:
            confirmed_text = self.config.current_time
            confirmed_dt = now
        else:
            confirmed_dt = _parse_iso_utc(confirmed_at)
            if confirmed_dt is None:
                return _err(
                    "VALIDATION_ERROR",
                    "confirmed_at must be an ISO 8601 UTC timestamp",
                    "confirmed_at",
                )
            confirmed_text = _fmt_utc(confirmed_dt)
        if confirmed_dt > now:
            return _err(
                "CONFIRMED_AT_IN_FUTURE",
                f"confirmed_at {confirmed_text} is later than the current time {self.config.current_time}",
                "confirmed_at",
            )
        received_dt = _parse_iso_utc(accession.received_at)
        if received_dt is not None and confirmed_dt < received_dt:
            return _err(
                "CONFIRMED_BEFORE_RECEIPT",
                f"confirmed_at {confirmed_text} precedes accession receipt {accession.received_at}",
                "confirmed_at",
            )

        taken = {v.observation_id for v in self.config.vibrio_observations.values()}
        observation_id, observation_number = self._next_id("vibrio_seq", f"VIB-{ID_YEAR}-", taken)
        try:
            observation = VibrioObservation(
                observation_id=observation_id,
                accession_id=accession_id,
                method_id=method_id,
                target=target,
                result=result,
                confirmed_at=confirmed_text,
                analyst_id=analyst_id,
                status="RECORDED",
            )
        except ValidationError as exc:
            return _model_refusal(exc, f"Vibrio observation for accession {accession_id}")
        self.config.vibrio_seq = observation_number
        self.config.vibrio_observations[observation.observation_id] = observation
        return observation.model_dump()

    @tool
    def void_bench_evidence(self, record_type: str, record_id: str) -> dict:
        """Retire a QC batch, coliform measurement or Vibrio observation while keeping its history.

        Accessions, drafts and exported results are not altered; evidence that depended on the voided record
        becomes invalid until replacement evidence is recorded with the original bench-evidence tool.

        Args:
            record_type: QC_BATCH, COLIFORM_MEASUREMENT or VIBRIO_OBSERVATION.
            record_id: Identifier of the existing RECORDED record to retire.

        Returns:
            The complete voided record with status VOID, or an error object when refused.
        """
        if record_type not in ("QC_BATCH", "COLIFORM_MEASUREMENT", "VIBRIO_OBSERVATION"):
            return _err(
                "VALIDATION_ERROR",
                "record_type must be QC_BATCH, COLIFORM_MEASUREMENT or VIBRIO_OBSERVATION",
                "record_type",
            )
        if not _is_nonempty_str(record_id):
            return _err("VALIDATION_ERROR", "record_id must be a non-empty string", "record_id")

        if record_type == "QC_BATCH":
            record = self.config.qc_batches.get(record_id)
        elif record_type == "COLIFORM_MEASUREMENT":
            record = self.config.coliform_measurements.get(record_id)
        else:
            record = self.config.vibrio_observations.get(record_id)

        if record is None:
            return _err(
                "EVIDENCE_NOT_FOUND",
                f"no {record_type} record exists with identifier {record_id}",
                "record_id",
            )
        if record.status == "VOID":
            return _err(
                "EVIDENCE_ALREADY_VOID",
                f"{record_type} {record_id} is already VOID",
                "record_id",
            )
        record.status = "VOID"
        payload = {"record_type": record_type}
        payload.update(record.model_dump())
        return payload

    @tool
    def list_bench_evidence(self, accession_id: str, include_voided: bool = False) -> dict:
        """List QC, coliform and Vibrio evidence recorded for one accession.

        Args:
            accession_id: Accession whose bench evidence should be returned.
            include_voided: True includes VOID records; False returns only non-void records.

        Returns:
            Object with accession_id plus qc_batches, coliform_measurements and vibrio_observations arrays of
            complete records; an unknown accession is refused.
        """
        if not _is_nonempty_str(accession_id):
            return _err("VALIDATION_ERROR", "accession_id must be a non-empty string", "accession_id")
        if accession_id not in self.config.accessions:
            return _err("ACCESSION_NOT_FOUND", f"accession_id {accession_id} does not exist", "accession_id")
        if not isinstance(include_voided, bool):
            return _err("VALIDATION_ERROR", "include_voided must be a boolean", "include_voided")

        def keep(record) -> bool:
            return include_voided or record.status != "VOID"

        qc_rows = sorted(
            (
                b
                for b in self.config.qc_batches.values()
                if b.accession_id == accession_id and keep(b)
            ),
            key=lambda b: (b.performed_at, _seq_of(b.qc_batch_id)),
        )
        measurement_rows = sorted(
            (
                m
                for m in self.config.coliform_measurements.values()
                if m.accession_id == accession_id and keep(m)
            ),
            key=lambda m: (m.confirmed_at, _seq_of(m.measurement_id)),
        )
        observation_rows = sorted(
            (
                v
                for v in self.config.vibrio_observations.values()
                if v.accession_id == accession_id and keep(v)
            ),
            key=lambda v: (v.confirmed_at, _seq_of(v.observation_id)),
        )
        return {
            "accession_id": accession_id,
            "qc_batches": [b.model_dump() for b in qc_rows],
            "coliform_measurements": [m.model_dump() for m in measurement_rows],
            "vibrio_observations": [v.model_dump() for v in observation_rows],
        }

    # ---------------------------------------------------------------- drafts
    @tool
    def create_result_draft(
        self,
        operation: str,
        accession_id: Optional[str] = None,
        base_lab_result_id: Optional[str] = None,
        target_status: Optional[str] = None,
        result_date: Optional[str] = None,
    ) -> dict:
        """Compose an unsent result version from accepted tissue evidence.

        ISSUE stages a new result from the accession's current coliform measurement and current VP_SPECIES
        observation. FINALIZE stages the final version of a PRELIMINARY base result. CORRECT stages a
        measurement, boolean or result-date correction that keeps the base sample identity. VOID stages
        retirement of a non-VOID base result. REPLACE stages a new lab_result_id that will cite an already
        VOID base result and may use a corrected sample identity. A draft is local and consumes no wire
        version; QC is checked at validate_result_draft and export.

        Args:
            operation: ISSUE, FINALIZE, CORRECT, VOID or REPLACE.
            accession_id: Active accepted accession; required for ISSUE, FINALIZE, CORRECT and REPLACE.
            base_lab_result_id: Result being finalized, corrected, voided or replaced; omitted for ISSUE.
            target_status: PRELIMINARY or FINAL for ISSUE and REPLACE; omitted otherwise.
            result_date: Optional America/New_York issue date YYYY-MM-DD; defaults to the current local date.

        Returns:
            The draft record (draft_id through source_vibrio_observation_id), or an error object when refused.
        """
        if operation not in ("ISSUE", "FINALIZE", "CORRECT", "VOID", "REPLACE"):
            return _err(
                "VALIDATION_ERROR",
                "operation must be ISSUE, FINALIZE, CORRECT, VOID or REPLACE",
                "operation",
            )
        if accession_id is not None and not _is_nonempty_str(accession_id):
            return _err("VALIDATION_ERROR", "accession_id must be a non-empty string when supplied", "accession_id")
        if base_lab_result_id is not None and not _is_nonempty_str(base_lab_result_id):
            return _err(
                "VALIDATION_ERROR",
                "base_lab_result_id must be a non-empty string when supplied",
                "base_lab_result_id",
            )
        today = self._today()

        draft_fields: Dict[str, object] = {
            "operation": operation,
            "state": "DRAFT",
            "accession_id": None,
            "base_lab_result_id": None,
            "base_version": None,
            "target_status": None,
            "source_coliform_measurement_id": None,
            "source_vibrio_observation_id": None,
        }

        if operation == "ISSUE":
            if accession_id is None:
                return _err("VALIDATION_ERROR", "accession_id is required for ISSUE", "accession_id")
            if base_lab_result_id is not None:
                return _err(
                    "VALIDATION_ERROR",
                    "base_lab_result_id must be omitted for ISSUE",
                    "base_lab_result_id",
                )
            if target_status not in ("PRELIMINARY", "FINAL"):
                return _err(
                    "VALIDATION_ERROR",
                    "target_status must be PRELIMINARY or FINAL for ISSUE",
                    "target_status",
                )
            data, error = self._compose_evidence(accession_id)
            if error is not None:
                return error
            draft_fields.update(data)
            draft_fields["target_status"] = target_status
            draft_fields["accession_id"] = accession_id

        elif operation == "FINALIZE":
            if accession_id is None:
                return _err("VALIDATION_ERROR", "accession_id is required for FINALIZE", "accession_id")
            if base_lab_result_id is None:
                return _err(
                    "VALIDATION_ERROR",
                    "base_lab_result_id is required for FINALIZE",
                    "base_lab_result_id",
                )
            if target_status is not None:
                return _err(
                    "VALIDATION_ERROR",
                    "target_status must be omitted for FINALIZE",
                    "target_status",
                )
            base = self._current_result(base_lab_result_id)
            if base is None:
                return _err(
                    "BASE_RESULT_NOT_FOUND",
                    f"lab_result_id {base_lab_result_id} does not exist",
                    "base_lab_result_id",
                )
            if base.status != "PRELIMINARY":
                return _err(
                    "BASE_STATUS_INVALID",
                    f"FINALIZE requires the current version of {base_lab_result_id} to be PRELIMINARY, but it is "
                    f"{base.status} at version {base.version}",
                    "base_lab_result_id",
                )
            identity, error = self._accession_identity(accession_id)
            if error is not None:
                return error
            if (identity["sample_order_id"], identity["growing_area_id"], identity["sample_date"]) != (
                base.sample_order_id,
                base.growing_area_id,
                base.sample_date,
            ):
                return _err(
                    "SAMPLE_IDENTITY_MISMATCH",
                    f"accession {accession_id} carries {identity['sample_order_id']}, {identity['growing_area_id']}, "
                    f"{identity['sample_date']} but base result {base_lab_result_id} is fixed to "
                    f"{base.sample_order_id}, {base.growing_area_id}, {base.sample_date}",
                    "accession_id",
                )
            draft_fields.update(
                {
                    "sample_order_id": base.sample_order_id,
                    "growing_area_id": base.growing_area_id,
                    "sample_date": base.sample_date,
                    "fecal_coliform_mpn": base.fecal_coliform_mpn,
                    "vibrio_parahaemolyticus_present": base.vibrio_parahaemolyticus_present,
                    "accession_id": accession_id,
                    "base_lab_result_id": base_lab_result_id,
                    "base_version": base.version,
                }
            )

        elif operation == "CORRECT":
            if accession_id is None:
                return _err("VALIDATION_ERROR", "accession_id is required for CORRECT", "accession_id")
            if base_lab_result_id is None:
                return _err(
                    "VALIDATION_ERROR",
                    "base_lab_result_id is required for CORRECT",
                    "base_lab_result_id",
                )
            if target_status is not None:
                return _err(
                    "VALIDATION_ERROR",
                    "target_status must be omitted for CORRECT",
                    "target_status",
                )
            base = self._current_result(base_lab_result_id)
            if base is None:
                return _err(
                    "BASE_RESULT_NOT_FOUND",
                    f"lab_result_id {base_lab_result_id} does not exist",
                    "base_lab_result_id",
                )
            if base.status == "VOID":
                return _err(
                    "BASE_RESULT_VOID",
                    f"{base_lab_result_id} version {base.version} is VOID; VOID is terminal for that lab_result_id, "
                    f"so a correction is impossible",
                    "base_lab_result_id",
                )
            data, error = self._compose_evidence(accession_id)
            if error is not None:
                return error
            if (data["sample_order_id"], data["growing_area_id"], data["sample_date"]) != (
                base.sample_order_id,
                base.growing_area_id,
                base.sample_date,
            ):
                return _err(
                    "SAMPLE_IDENTITY_MISMATCH",
                    f"a correction must keep sample_order_id {base.sample_order_id}, growing_area_id "
                    f"{base.growing_area_id} and sample_date {base.sample_date}; the accession now carries "
                    f"{data['sample_order_id']}, {data['growing_area_id']}, {data['sample_date']}. Use REPLACE for "
                    f"a wrong sample identity",
                    "sample_order_id",
                )
            draft_fields.update(data)
            draft_fields["accession_id"] = accession_id
            draft_fields["base_lab_result_id"] = base_lab_result_id
            draft_fields["base_version"] = base.version

        elif operation == "VOID":
            if base_lab_result_id is None:
                return _err(
                    "VALIDATION_ERROR",
                    "base_lab_result_id is required for VOID",
                    "base_lab_result_id",
                )
            if accession_id is not None:
                return _err(
                    "VALIDATION_ERROR",
                    "accession_id must be omitted for VOID",
                    "accession_id",
                )
            if target_status is not None:
                return _err(
                    "VALIDATION_ERROR",
                    "target_status must be omitted for VOID",
                    "target_status",
                )
            base = self._current_result(base_lab_result_id)
            if base is None:
                return _err(
                    "BASE_RESULT_NOT_FOUND",
                    f"lab_result_id {base_lab_result_id} does not exist",
                    "base_lab_result_id",
                )
            if base.status == "VOID":
                return _err(
                    "BASE_RESULT_VOID",
                    f"{base_lab_result_id} version {base.version} is already VOID; VOID is terminal",
                    "base_lab_result_id",
                )
            draft_fields.update(
                {
                    "sample_order_id": base.sample_order_id,
                    "growing_area_id": base.growing_area_id,
                    "sample_date": base.sample_date,
                    "fecal_coliform_mpn": base.fecal_coliform_mpn,
                    "vibrio_parahaemolyticus_present": base.vibrio_parahaemolyticus_present,
                    "base_lab_result_id": base_lab_result_id,
                    "base_version": base.version,
                }
            )

        else:  # REPLACE
            if accession_id is None:
                return _err("VALIDATION_ERROR", "accession_id is required for REPLACE", "accession_id")
            if base_lab_result_id is None:
                return _err(
                    "VALIDATION_ERROR",
                    "base_lab_result_id is required for REPLACE",
                    "base_lab_result_id",
                )
            if target_status not in ("PRELIMINARY", "FINAL"):
                return _err(
                    "VALIDATION_ERROR",
                    "target_status must be PRELIMINARY or FINAL for REPLACE",
                    "target_status",
                )
            base = self._current_result(base_lab_result_id)
            if base is None:
                return _err(
                    "BASE_RESULT_NOT_FOUND",
                    f"lab_result_id {base_lab_result_id} does not exist",
                    "base_lab_result_id",
                )
            if base.status != "VOID":
                return _err(
                    "BASE_NOT_VOID",
                    f"REPLACE requires the current version of {base_lab_result_id} to be VOID, but it is "
                    f"{base.status}; void it first",
                    "base_lab_result_id",
                )
            if self._is_cited_by_replacement(base_lab_result_id):
                return _err(
                    "REPLACE_ALREADY_CITED",
                    f"voided lab_result_id {base_lab_result_id} is already cited by a replacement result; at most "
                    f"one replacement may cite it",
                    "base_lab_result_id",
                )
            data, error = self._compose_evidence(accession_id)
            if error is not None:
                return error
            draft_fields.update(data)
            draft_fields["target_status"] = target_status
            draft_fields["accession_id"] = accession_id
            draft_fields["base_lab_result_id"] = base_lab_result_id
            draft_fields["base_version"] = base.version

        if result_date is not None and _parse_date(result_date) is None:
            return _err(
                "VALIDATION_ERROR",
                "result_date must be a calendar date in YYYY-MM-DD form",
                "result_date",
            )
        resolved_date = result_date if result_date is not None else today
        if operation == "VOID":
            resolved_date = today
        date_error = self._validate_date_bounds(
            resolved_date, str(draft_fields["sample_date"]), operation
        )
        if date_error is not None:
            return date_error
        draft_fields["result_date"] = resolved_date

        taken = set(self.config.result_drafts.keys())
        draft_id, draft_number = self._next_id("draft_seq", f"DRAFT-{ID_YEAR}-", taken)
        try:
            draft = LabResultDraft(draft_id=draft_id, **draft_fields)
        except ValidationError as exc:
            return _model_refusal(exc, f"result draft for {operation}")
        self.config.draft_seq = draft_number
        self.config.result_drafts[draft_id] = draft
        return draft.model_dump()

    @tool
    def update_result_draft(self, draft_id: str, result_date: Optional[str] = None) -> dict:
        """Refresh an unsent draft from current bench evidence and optionally change its result date.

        Operation, accession, base result and target status cannot be changed. Evidence is re-resolved for
        ISSUE, CORRECT and REPLACE, and base values are re-copied for FINALIZE and VOID. A VOID draft always
        carries the current America/New_York date. No wire version is consumed.

        Args:
            draft_id: Existing DRAFT identifier to refresh.
            result_date: Optional replacement America/New_York issue date YYYY-MM-DD; must be a real
                calendar date when supplied, and a VOID draft always carries the current local date.

        Returns:
            The refreshed draft record, or an error object when refused.
        """
        if not _is_nonempty_str(draft_id):
            return _err("VALIDATION_ERROR", "draft_id must be a non-empty string", "draft_id")
        draft = self.config.result_drafts.get(draft_id)
        if draft is None:
            return _err("DRAFT_NOT_FOUND", f"draft_id {draft_id} does not exist", "draft_id")
        if draft.state != "DRAFT":
            return _err(
                "DRAFT_NOT_EDITABLE",
                f"draft {draft_id} is {draft.state}; only a DRAFT can be refreshed",
                "draft_id",
            )
        today = self._today()

        # Build the complete candidate draft without touching stored state, so any refusal
        # below leaves every stored draft field, source ID and result_date unchanged.
        candidate = draft.model_copy(deep=True)

        if draft.operation in ("ISSUE", "CORRECT", "REPLACE"):
            data, error = self._compose_evidence(draft.accession_id or "")
            if error is not None:
                return error
            if draft.operation == "CORRECT":
                base = self._current_result(draft.base_lab_result_id or "")
                if base is None:
                    return _err(
                        "BASE_RESULT_NOT_FOUND",
                        f"lab_result_id {draft.base_lab_result_id} does not exist",
                        "base_lab_result_id",
                    )
                if base.status == "VOID":
                    return _err(
                        "BASE_RESULT_VOID",
                        f"{base.lab_result_id} version {base.version} is VOID; VOID is terminal",
                        "base_lab_result_id",
                    )
                if (data["sample_order_id"], data["growing_area_id"], data["sample_date"]) != (
                    base.sample_order_id,
                    base.growing_area_id,
                    base.sample_date,
                ):
                    return _err(
                        "SAMPLE_IDENTITY_MISMATCH",
                        f"a correction must keep sample_order_id {base.sample_order_id}, growing_area_id "
                        f"{base.growing_area_id} and sample_date {base.sample_date}; the accession now carries "
                        f"{data['sample_order_id']}, {data['growing_area_id']}, {data['sample_date']}. Use REPLACE "
                        f"for a wrong sample identity",
                        "sample_order_id",
                    )
                candidate.base_version = base.version
            candidate.sample_order_id = data["sample_order_id"]
            candidate.growing_area_id = data["growing_area_id"]
            candidate.sample_date = data["sample_date"]
            candidate.fecal_coliform_mpn = data["fecal_coliform_mpn"]
            candidate.vibrio_parahaemolyticus_present = data["vibrio_parahaemolyticus_present"]
            candidate.source_coliform_measurement_id = data["source_coliform_measurement_id"]
            candidate.source_vibrio_observation_id = data["source_vibrio_observation_id"]
        elif draft.operation == "FINALIZE":
            base = self._current_result(draft.base_lab_result_id or "")
            if base is None:
                return _err(
                    "BASE_RESULT_NOT_FOUND",
                    f"lab_result_id {draft.base_lab_result_id} does not exist",
                    "base_lab_result_id",
                )
            if base.status != "PRELIMINARY":
                return _err(
                    "BASE_STATUS_INVALID",
                    f"FINALIZE requires the current version of {base.lab_result_id} to be PRELIMINARY, but it is "
                    f"{base.status} at version {base.version}",
                    "base_lab_result_id",
                )
            candidate.base_version = base.version
            candidate.sample_order_id = base.sample_order_id
            candidate.growing_area_id = base.growing_area_id
            candidate.sample_date = base.sample_date
            candidate.fecal_coliform_mpn = base.fecal_coliform_mpn
            candidate.vibrio_parahaemolyticus_present = base.vibrio_parahaemolyticus_present
        else:  # VOID
            base = self._current_result(draft.base_lab_result_id or "")
            if base is None:
                return _err(
                    "BASE_RESULT_NOT_FOUND",
                    f"lab_result_id {draft.base_lab_result_id} does not exist",
                    "base_lab_result_id",
                )
            if base.status == "VOID":
                return _err(
                    "BASE_RESULT_VOID",
                    f"{base.lab_result_id} version {base.version} is already VOID; VOID is terminal",
                    "base_lab_result_id",
                )
            candidate.base_version = base.version
            candidate.sample_order_id = base.sample_order_id
            candidate.growing_area_id = base.growing_area_id
            candidate.sample_date = base.sample_date
            candidate.fecal_coliform_mpn = base.fecal_coliform_mpn
            candidate.vibrio_parahaemolyticus_present = base.vibrio_parahaemolyticus_present

        if draft.operation == "VOID":
            if result_date is not None and _parse_date(result_date) is None:
                return _err(
                    "VALIDATION_ERROR",
                    "result_date must be a calendar date in YYYY-MM-DD form",
                    "result_date",
                )
            candidate.result_date = today
        else:
            resolved_date = result_date if result_date is not None else candidate.result_date
            date_error = self._validate_date_bounds(
                resolved_date, candidate.sample_date, draft.operation
            )
            if date_error is not None:
                return date_error
            candidate.result_date = resolved_date

        try:
            refreshed = LabResultDraft(**candidate.model_dump())
        except ValidationError as exc:
            return _model_refusal(exc, f"result draft {draft_id}")
        self.config.result_drafts[draft_id] = refreshed
        return refreshed.model_dump()

    @tool
    def discard_result_draft(self, draft_id: str) -> dict:
        """Discard an unsent draft so a wrong composition reaches nobody.

        No wire version is consumed and no exported result changes.

        Args:
            draft_id: Existing DRAFT identifier to discard.

        Returns:
            The discarded draft record with state DISCARDED, or an error object when refused.
        """
        if not _is_nonempty_str(draft_id):
            return _err("VALIDATION_ERROR", "draft_id must be a non-empty string", "draft_id")
        draft = self.config.result_drafts.get(draft_id)
        if draft is None:
            return _err("DRAFT_NOT_FOUND", f"draft_id {draft_id} does not exist", "draft_id")
        if draft.state != "DRAFT":
            return _err(
                "DRAFT_NOT_EDITABLE",
                f"draft {draft_id} is {draft.state}; only a DRAFT can be discarded",
                "draft_id",
            )
        draft.state = "DISCARDED"
        return draft.model_dump()

    @tool
    def validate_result_draft(self, draft_id: str) -> dict:
        """Preview whether a draft can legally export, without writing any state.

        Reports every blocking condition: draft state, order currentness, sample identity, active accepted
        accession, stale or missing evidence, base version and operation rules, QC for FINAL or CORRECTED,
        result-date bounds, the correction change requirement and replacement citation uniqueness.

        Args:
            draft_id: Draft identifier to validate.

        Returns:
            Object with draft_id, valid, and errors (code, message, field); an unknown draft is refused.
        """
        if not _is_nonempty_str(draft_id):
            return _err("VALIDATION_ERROR", "draft_id must be a non-empty string", "draft_id")
        draft = self.config.result_drafts.get(draft_id)
        if draft is None:
            return _err("DRAFT_NOT_FOUND", f"draft_id {draft_id} does not exist", "draft_id")
        errors = self._validate_draft(draft)
        return {"draft_id": draft_id, "valid": not errors, "errors": errors}

    @tool
    def export_lab_result(self, draft_id: str) -> dict:
        """Emit the draft as the next immutable eleven-key lab-result wire version.

        ISSUE and REPLACE allocate a new lab_result_id at version 1 with predecessor_version null; FINALIZE,
        CORRECT and VOID append version plus 1 with predecessor_version naming the prior version and keep the
        sample identity fixed. REPLACE sets replaces_lab_result_id to the voided base result. The draft becomes
        EXPORTED. Any validation failure refuses without writing.

        Args:
            draft_id: Existing DRAFT identifier to export.

        Returns:
            Exactly the eleven wire keys (lab_result_id through status), or an error object when refused.
        """
        if not _is_nonempty_str(draft_id):
            return _err("VALIDATION_ERROR", "draft_id must be a non-empty string", "draft_id")
        draft = self.config.result_drafts.get(draft_id)
        if draft is None:
            return _err("DRAFT_NOT_FOUND", f"draft_id {draft_id} does not exist", "draft_id")
        errors = self._validate_draft(draft)
        if errors:
            return _errors_refusal(errors)

        allocated_number: Optional[int] = None
        if draft.operation in ("ISSUE", "REPLACE"):
            taken = {r.lab_result_id for r in self.config.lab_results.values()}
            lab_result_id, allocated_number = self._next_id("lab_result_seq", f"LAB-{ID_YEAR}-", taken)
            version = 1
            predecessor_version: Optional[int] = None
            replaces_lab_result_id = draft.base_lab_result_id if draft.operation == "REPLACE" else None
            status = draft.target_status
        else:
            base = self._current_result(draft.base_lab_result_id or "")
            if base is None:
                return _err(
                    "BASE_RESULT_NOT_FOUND",
                    f"lab_result_id {draft.base_lab_result_id} does not exist",
                    "base_lab_result_id",
                )
            lab_result_id = base.lab_result_id
            version = base.version + 1
            predecessor_version = base.version
            replaces_lab_result_id = base.replaces_lab_result_id
            status = {"FINALIZE": "FINAL", "CORRECT": "CORRECTED", "VOID": "VOID"}[draft.operation]

        # Build and validate the complete record before allocating or committing anything, so a
        # refused export never burns a lab_result_id or leaves a permanent gap in the sequence.
        key = f"{lab_result_id}#{version}"
        if key in self.config.lab_results:
            return _err(
                "ID_COLLISION",
                f"lab result {key} already exists; a committed version is never overwritten",
                "lab_result_id",
            )
        try:
            record = LabResultVersion(
                lab_result_id=lab_result_id,
                sample_order_id=draft.sample_order_id,
                version=version,
                predecessor_version=predecessor_version,
                replaces_lab_result_id=replaces_lab_result_id,
                growing_area_id=draft.growing_area_id,
                sample_date=draft.sample_date,
                fecal_coliform_mpn=draft.fecal_coliform_mpn,
                vibrio_parahaemolyticus_present=draft.vibrio_parahaemolyticus_present,
                result_date=draft.result_date,
                status=status,
            )
        except ValidationError as exc:
            return _model_refusal(exc, f"lab result for draft {draft_id}")

        if allocated_number is not None:
            self.config.lab_result_seq = allocated_number
        self.config.lab_results[key] = record
        draft.state = "EXPORTED"
        return _wire_result(record)

    # ---------------------------------------------------------------- reads
    @tool
    def list_lab_results(
        self,
        lab_result_id: Optional[str] = None,
        sample_order_id: Optional[str] = None,
        growing_area_id: Optional[str] = None,
        sample_date_from: Optional[str] = None,
        sample_date_to: Optional[str] = None,
        status: Optional[str] = None,
        replaces_lab_result_id: Optional[str] = None,
        include_history: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List exported lab-result versions with every wire value and replacement links.

        Args:
            lab_result_id: Exact laboratory result business key filter.
            sample_order_id: Exact sample-order business key filter.
            growing_area_id: Exact growing-area identifier filter.
            sample_date_from: Inclusive lower bound on sample_date, YYYY-MM-DD.
            sample_date_to: Inclusive upper bound on sample_date, YYYY-MM-DD.
            status: PRELIMINARY, FINAL, CORRECTED or VOID filter.
            replaces_lab_result_id: Filter to replacements citing this voided lab_result_id.
            include_history: True returns every version; False returns only the highest version per result.
            limit: Maximum rows to return, default 50.
            offset: Number of rows to skip, default 0.

        Returns:
            Object with results (each row is the eleven wire keys plus current), total, limit and offset.
        """
        page_error = _page_check(limit, offset)
        if page_error is not None:
            return page_error
        if sample_date_from is not None and _parse_date(sample_date_from) is None:
            return _err("VALIDATION_ERROR", "sample_date_from must be YYYY-MM-DD", "sample_date_from")
        if sample_date_to is not None and _parse_date(sample_date_to) is None:
            return _err("VALIDATION_ERROR", "sample_date_to must be YYYY-MM-DD", "sample_date_to")

        current_versions: Dict[str, int] = {}
        for record in self.config.lab_results.values():
            known = current_versions.get(record.lab_result_id)
            if known is None or record.version > known:
                current_versions[record.lab_result_id] = record.version

        rows = sorted(
            self.config.lab_results.values(), key=lambda r: (r.lab_result_id, r.version)
        )
        selected: List[dict] = []
        for record in rows:
            if lab_result_id is not None and record.lab_result_id != lab_result_id:
                continue
            if sample_order_id is not None and record.sample_order_id != sample_order_id:
                continue
            if growing_area_id is not None and record.growing_area_id != growing_area_id:
                continue
            if sample_date_from is not None and record.sample_date < sample_date_from:
                continue
            if sample_date_to is not None and record.sample_date > sample_date_to:
                continue
            if status is not None and record.status != status:
                continue
            if (
                replaces_lab_result_id is not None
                and record.replaces_lab_result_id != replaces_lab_result_id
            ):
                continue
            is_current = record.version == current_versions.get(record.lab_result_id)
            if not include_history and not is_current:
                continue
            row = _wire_result(record)
            row["current"] = is_current
            selected.append(row)

        total = len(selected)
        return {"results": selected[offset: offset + limit], "total": total, "limit": limit, "offset": offset}

    @tool
    def list_result_drafts(
        self,
        draft_id: Optional[str] = None,
        state: Optional[str] = None,
        operation: Optional[str] = None,
        accession_id: Optional[str] = None,
        base_lab_result_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List unsent or already resolved result drafts so the operator can resume or verify them.

        Args:
            draft_id: Exact local draft identifier filter.
            state: DRAFT, DISCARDED or EXPORTED filter.
            operation: ISSUE, FINALIZE, CORRECT, VOID or REPLACE filter.
            accession_id: Exact accession identifier filter.
            base_lab_result_id: Exact base lab_result_id filter.
            limit: Maximum rows to return, default 50.
            offset: Number of rows to skip, default 0.

        Returns:
            Object with drafts (all draft fields), total, limit and offset.
        """
        page_error = _page_check(limit, offset)
        if page_error is not None:
            return page_error
        rows = sorted(self.config.result_drafts.values(), key=lambda d: _seq_of(d.draft_id))
        selected: List[dict] = []
        for draft in rows:
            if draft_id is not None and draft.draft_id != draft_id:
                continue
            if state is not None and draft.state != state:
                continue
            if operation is not None and draft.operation != operation:
                continue
            if accession_id is not None and draft.accession_id != accession_id:
                continue
            if base_lab_result_id is not None and draft.base_lab_result_id != base_lab_result_id:
                continue
            selected.append(draft.model_dump())
        total = len(selected)
        return {"drafts": selected[offset: offset + limit], "total": total, "limit": limit, "offset": offset}


def _wire_order(order: ReceivedSampleOrder) -> dict:
    return {
        "sample_order_id": order.sample_order_id,
        "version": order.version,
        "predecessor_version": order.predecessor_version,
        "growing_area_id": order.growing_area_id,
        "sample_date": order.sample_date,
        "sample_type": order.sample_type,
        "status": order.status,
    }


def _wire_result(record: LabResultVersion) -> dict:
    return {
        "lab_result_id": record.lab_result_id,
        "sample_order_id": record.sample_order_id,
        "version": record.version,
        "predecessor_version": record.predecessor_version,
        "replaces_lab_result_id": record.replaces_lab_result_id,
        "growing_area_id": record.growing_area_id,
        "sample_date": record.sample_date,
        "fecal_coliform_mpn": record.fecal_coliform_mpn,
        "vibrio_parahaemolyticus_present": record.vibrio_parahaemolyticus_present,
        "result_date": record.result_date,
        "status": record.status,
    }


TOOL_CLASS = WachapreagueShellfishLab
