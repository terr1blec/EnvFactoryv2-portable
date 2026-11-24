"""ShorelineWaterLab - shellfish water-quality laboratory management environment.

Laboratory manager console for the 2026 Eastern Shore oyster aquaculture season in
Northampton County, Virginia: the lab imports authority sample orders, accessions
physically received water samples, records fecal-coliform MPN and Vibrio
parahaemolyticus evidence with QC, and exports versioned lab results with
correction, replacement and void history.
"""

import math
from datetime import date, datetime, time as dt_time, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # zoneinfo/tzdata availability varies by host
    from zoneinfo import ZoneInfo

    _EASTERN = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover - deterministic fallback for US Eastern rules
    _EASTERN = None

PROGRAM_ID = "ESVA-OYSTER-2026"
TIME_ZONE = "America/New_York"
SEASON_START = date(2026, 3, 1)
SEASON_END = date(2026, 11, 30)
INITIAL_TIME = "2026-04-15T13:00:00+00:00"

REJECTION_REASON_CODES: Tuple[str, ...] = (
    "HOLDING_TIME_EXCEEDED",
    "TEMPERATURE_EXCURSION",
    "INSUFFICIENT_VOLUME",
    "CONTAINER_DAMAGED",
    "CUSTODY_DOCUMENT_MISSING",
    "SAMPLE_ID_MISMATCH",
)

MPN_METHOD_CODES: Tuple[str, ...] = ("SM_9221E_MPN_5TUBE_3DIL", "SM_9221E_MPN_A1_BROTH")

_MIN_ACCEPT_VOLUME_ML = 55.5
_MIN_ACCEPT_TEMP_C = 1.0
_MAX_ACCEPT_TEMP_C = 4.0


# ---------------------------------------------------------------------------
# Time helpers
# ---------------------------------------------------------------------------
def _nth_sunday(year: int, month: int, n: int) -> date:
    """Return the n-th Sunday of a month (Sunday == weekday 6)."""
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _to_eastern(dt: datetime) -> datetime:
    """Convert an aware UTC datetime to the America/New_York local datetime."""
    dt = dt.astimezone(timezone.utc)
    if _EASTERN is not None:
        return dt.astimezone(_EASTERN)
    year = dt.year
    dst_start = datetime.combine(_nth_sunday(year, 3, 2), dt_time(7, 0), tzinfo=timezone.utc)
    dst_end = datetime.combine(_nth_sunday(year, 11, 1), dt_time(6, 0), tzinfo=timezone.utc)
    offset_hours = -4 if dst_start <= dt < dst_end else -5
    return dt.astimezone(timezone(timedelta(hours=offset_hours)))


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _require_finite_number(value, field: str) -> float:
    """Refuse non-numeric, NaN and infinite values before any conversion or write."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refused("INVALID_ARGUMENT", f"{field} must be a finite number, got {value!r}", field)
    if not math.isfinite(value):
        raise _Refused("INVALID_ARGUMENT", f"{field} must be a finite number, got {value!r}", field)
    return float(value)


class _Refused(Exception):
    """Internal refusal carrying the native error envelope fields."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def as_dict(self) -> dict:
        payload = {"code": self.code, "message": self.message}
        if self.field:
            payload["field"] = self.field
        return {"error": payload}


def _parse_timestamp(value, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refused("INVALID_ARGUMENT", f"{field} must be an ISO 8601 timestamp string with a UTC offset", field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refused("INVALID_ARGUMENT", f"{field} {value!r} is not a valid ISO 8601 timestamp", field)
    if parsed.tzinfo is None:
        raise _Refused("INVALID_ARGUMENT", f"{field} {value!r} must carry a UTC offset", field)
    return parsed.astimezone(timezone.utc)


def _parse_calendar_date(value, field: str) -> date:
    if not isinstance(value, str):
        raise _Refused("INVALID_ARGUMENT", f"{field} must be a calendar date string formatted YYYY-MM-DD", field)
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").date()
    except ValueError:
        raise _Refused("INVALID_ARGUMENT", f"{field} {value!r} is not a valid calendar date formatted YYYY-MM-DD", field)


# ---------------------------------------------------------------------------
# Discrete 5-tube / 3-dilution MPN table
# ---------------------------------------------------------------------------
# Inoculum series 10 / 1.0 / 0.1 mL, five tubes per dilution. These are the published
# Standard Methods 9221 MPN/100 mL entries for the positive-tube combinations that can
# arise in a decimal dilution series; any other combination is refused rather than
# interpolated. The all-negative series is the detection limit 2 MPN/100 mL.
_TUBES_PER_DILUTION = 5

MPN_TABLE_ROWS: Tuple[Tuple[int, int, int, int], ...] = (
    (0, 0, 0, 2),
    (0, 0, 1, 2),
    (0, 0, 2, 4),
    (0, 0, 3, 6),
    (0, 1, 0, 2),
    (0, 1, 1, 4),
    (0, 1, 2, 6),
    (0, 1, 3, 8),
    (0, 2, 0, 4),
    (0, 2, 1, 6),
    (0, 2, 2, 8),
    (0, 2, 3, 10),
    (0, 3, 0, 6),
    (0, 3, 1, 8),
    (0, 3, 2, 10),
    (0, 3, 3, 12),
    (1, 0, 0, 2),
    (1, 0, 1, 4),
    (1, 0, 2, 6),
    (1, 0, 3, 8),
    (1, 1, 0, 4),
    (1, 1, 1, 6),
    (1, 1, 2, 8),
    (1, 1, 3, 10),
    (1, 2, 0, 6),
    (1, 2, 1, 8),
    (1, 2, 2, 10),
    (1, 2, 3, 12),
    (1, 3, 0, 8),
    (1, 3, 1, 10),
    (1, 3, 2, 12),
    (1, 3, 3, 15),
    (1, 4, 0, 11),
    (1, 4, 1, 14),
    (1, 4, 2, 17),
    (1, 4, 3, 20),
    (1, 4, 4, 23),
    (1, 5, 0, 17),
    (1, 5, 1, 20),
    (1, 5, 2, 23),
    (1, 5, 3, 26),
    (1, 5, 4, 30),
    (1, 5, 5, 33),
    (2, 0, 0, 4),
    (2, 0, 1, 6),
    (2, 0, 2, 8),
    (2, 0, 3, 11),
    (2, 1, 0, 6),
    (2, 1, 1, 8),
    (2, 1, 2, 10),
    (2, 1, 3, 12),
    (2, 2, 0, 8),
    (2, 2, 1, 10),
    (2, 2, 2, 12),
    (2, 2, 3, 15),
    (2, 3, 0, 10),
    (2, 3, 1, 12),
    (2, 3, 2, 15),
    (2, 3, 3, 17),
    (2, 4, 0, 14),
    (2, 4, 1, 17),
    (2, 4, 2, 20),
    (2, 4, 3, 23),
    (2, 4, 4, 26),
    (2, 5, 0, 17),
    (2, 5, 1, 20),
    (2, 5, 2, 23),
    (2, 5, 3, 26),
    (2, 5, 4, 30),
    (2, 5, 5, 33),
    (3, 0, 0, 6),
    (3, 0, 1, 8),
    (3, 0, 2, 11),
    (3, 0, 3, 14),
    (3, 1, 0, 8),
    (3, 1, 1, 11),
    (3, 1, 2, 14),
    (3, 1, 3, 17),
    (3, 2, 0, 11),
    (3, 2, 1, 14),
    (3, 2, 2, 17),
    (3, 2, 3, 20),
    (3, 3, 0, 14),
    (3, 3, 1, 17),
    (3, 3, 2, 20),
    (3, 3, 3, 23),
    (3, 4, 0, 17),
    (3, 4, 1, 20),
    (3, 4, 2, 23),
    (3, 4, 3, 26),
    (3, 4, 4, 30),
    (3, 5, 0, 20),
    (3, 5, 1, 23),
    (3, 5, 2, 26),
    (3, 5, 3, 30),
    (3, 5, 4, 33),
    (3, 5, 5, 37),
    (4, 0, 0, 8),
    (4, 0, 1, 11),
    (4, 0, 2, 14),
    (4, 0, 3, 17),
    (4, 1, 0, 11),
    (4, 1, 1, 14),
    (4, 1, 2, 17),
    (4, 1, 3, 20),
    (4, 2, 0, 14),
    (4, 2, 1, 17),
    (4, 2, 2, 20),
    (4, 2, 3, 23),
    (4, 3, 0, 17),
    (4, 3, 1, 20),
    (4, 3, 2, 23),
    (4, 3, 3, 26),
    (4, 4, 0, 22),
    (4, 4, 1, 26),
    (4, 4, 2, 30),
    (4, 4, 3, 33),
    (4, 4, 4, 37),
    (4, 5, 0, 28),
    (4, 5, 1, 31),
    (4, 5, 2, 35),
    (4, 5, 3, 40),
    (4, 5, 4, 44),
    (4, 5, 5, 48),
    (5, 0, 0, 11),
    (5, 0, 1, 14),
    (5, 0, 2, 17),
    (5, 0, 3, 20),
    (5, 1, 0, 14),
    (5, 1, 1, 17),
    (5, 1, 2, 20),
    (5, 1, 3, 23),
    (5, 2, 0, 17),
    (5, 2, 1, 21),
    (5, 2, 2, 24),
    (5, 2, 3, 28),
    (5, 3, 0, 21),
    (5, 3, 1, 24),
    (5, 3, 2, 28),
    (5, 3, 3, 31),
    (5, 4, 0, 26),
    (5, 4, 1, 30),
    (5, 4, 2, 34),
    (5, 4, 3, 38),
    (5, 4, 4, 41),
    (5, 5, 0, 35),
    (5, 5, 1, 40),
    (5, 5, 2, 44),
    (5, 5, 3, 48),
    (5, 5, 4, 53),
    (5, 5, 5, 240),
)

MPN_TABLE: Dict[str, int] = {
    f"{positives_10_ml}-{positives_1_ml}-{positives_0_1_ml}": mpn_per_100_ml
    for positives_10_ml, positives_1_ml, positives_0_1_ml, mpn_per_100_ml in MPN_TABLE_ROWS
}


def _mpn_lookup(positives_10_ml: int, positives_1_ml: int, positives_0_1_ml: int) -> Optional[int]:
    return MPN_TABLE.get(f"{positives_10_ml}-{positives_1_ml}-{positives_0_1_ml}")


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------
class LaboratoryInfo(BaseModel):
    laboratory_id: str = Field(default="SHORELINE-LOCAL-LAB", description="Laboratory identity used on local records.")
    name: str = Field(default="ShorelineWaterLab", description="Laboratory display name.")
    program_id: str = Field(default=PROGRAM_ID, description="Shared programme identifier ESVA-OYSTER-2026.")
    evaluation_status: Literal["ACTIVE", "SUSPENDED"] = Field(
        default="ACTIVE", description="Evaluation currency of the laboratory; SUSPENDED blocks final reporting."
    )
    evaluation_through: str = Field(
        default="2026-12-31", description="America/New_York calendar date through which the evaluation is current."
    )


class LabMethod(BaseModel):
    method_code: Literal[
        "SM_9221E_MPN_5TUBE_3DIL", "SM_9221E_MPN_A1_BROTH", "MTEC_MF_CFU", "VP_PRESENCE"
    ] = Field(description="Method identifier used by bench and reporting tools.")
    name: str = Field(description="Human-readable method name.")
    analyte: Literal["FECAL_COLIFORM", "VIBRIO_PARAHAMOLYTICUS"] = Field(description="Analyte the method measures.")
    matrix: Literal["WATER", "TISSUE"] = Field(description="Sample matrix the method applies to.")
    unit: Literal["MPN_PER_100_ML", "CFU_PER_100_ML", "BOOLEAN"] = Field(description="Reporting unit of the method.")
    reportable_in_wire: bool = Field(
        description="Whether the method's result can be carried by the lab-result wire field."
    )
    incubation: str = Field(description="Incubation summary for the method.")


class Analyst(BaseModel):
    analyst_id: str = Field(description="Local analyst identifier used by bench and reporting tools.")
    name: str = Field(description="Analyst display name.")
    qualified_method_codes: List[str] = Field(description="Method codes the analyst is competent to perform.")
    competency_status: Literal["QUALIFIED", "SUSPENDED"] = Field(description="Current competency status.")
    qualified_through: str = Field(description="America/New_York calendar date through which the analyst may sign.")


class WaterQualityCriteria(BaseModel):
    fecal_coliform_gm_max_mpn_per_100_ml: int = Field(
        default=14, description="Virginia geometric-mean fecal coliform criterion; context only."
    )
    p90_max_mpn_5tube: int = Field(default=43, description="Estimated 90th percentile limit, 5-tube MPN; context only.")
    p90_max_mpn_3tube: int = Field(default=49, description="Estimated 90th percentile limit, 3-tube MPN; context only.")
    p90_max_cfu_mtec: int = Field(default=31, description="Estimated 90th percentile limit, mTEC CFU; context only.")


class ReceivedSampleOrder(BaseModel):
    sample_order_id: str = Field(description="Authority sample-order business ID preserved verbatim from the wire.")
    version: int = Field(ge=1, description="Positive order version; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Null only for version 1; otherwise the immediately preceding version."
    )
    growing_area_id: str = Field(description="Authority growing-area ID echoed into drafts and results.")
    sample_date: str = Field(description="America/New_York calendar date on which the authority ordered the sample.")
    sample_type: Literal["WATER", "TISSUE"] = Field(description="Sample matrix requested by the authority.")
    status: Literal["REQUESTED", "COLLECTED", "CANCELLED"] = Field(description="Authority sample-order status.")
    received_at: str = Field(description="Local UTC timestamp at which the wire was imported.")
    import_ordinal: int = Field(ge=1, description="Monotonic local import sequence for audit.")


class SampleAccession(BaseModel):
    accession_id: str = Field(description="Local accession business key generated by the laboratory.")
    version: int = Field(ge=1, description="Positive accession version; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Null for version 1; otherwise the immediately preceding accession version."
    )
    sample_order_id: str = Field(description="Received authority business ID this accession belongs to.")
    sample_order_version: int = Field(ge=1, description="Exact received order version acted on at accession time.")
    growing_area_id: str = Field(description="Growing-area ID copied from the received order version.")
    sample_date: str = Field(description="Sample date copied from the received order version.")
    sample_type: Literal["WATER", "TISSUE"] = Field(description="Sample matrix as received.")
    received_at: str = Field(description="Physical sample receipt timestamp in UTC.")
    transport_temperature_c: float = Field(description="Transport temperature in degrees Celsius.")
    container_intact: bool = Field(description="Whether the sample container arrived intact.")
    seal_intact: bool = Field(description="Whether the container seal arrived intact.")
    custody_document_present: bool = Field(description="Whether chain-of-custody documentation accompanied the sample.")
    sample_volume_ml: float = Field(ge=0.0, description="Received sample volume in millilitres.")
    analyst_id: str = Field(description="Analyst who received and suitability-screened the sample.")
    disposition: Literal["ACCEPTED", "REJECTED", "VOID"] = Field(description="Accession disposition.")
    reason_code: Optional[
        Literal[
            "HOLDING_TIME_EXCEEDED",
            "TEMPERATURE_EXCURSION",
            "INSUFFICIENT_VOLUME",
            "CONTAINER_DAMAGED",
            "CUSTODY_DOCUMENT_MISSING",
            "SAMPLE_ID_MISMATCH",
        ]
    ] = Field(default=None, description="Local rejection reason code; null unless the accession is REJECTED.")
    receipt_lag_days: int = Field(description="Calendar-day difference between received_at and sample_date locally.")
    transport_qualifier: Literal["SAME_DAY", "NEXT_DAY_ROUTINE_24H", "LATE"] = Field(
        description="Derived transport-time qualifier."
    )


class ColiformMeasurement(BaseModel):
    measurement_id: str = Field(description="Local coliform measurement business key.")
    version: int = Field(ge=1, description="Positive measurement version; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Null for version 1; otherwise the immediately preceding measurement version."
    )
    accession_id: str = Field(description="Accepted water accession tested.")
    method_code: Literal["SM_9221E_MPN_5TUBE_3DIL", "SM_9221E_MPN_A1_BROTH"] = Field(
        description="Reportable multiple-tube fermentation method used."
    )
    positives_10_ml: int = Field(ge=0, le=5, description="Positive tubes at the 10 mL dilution, 0 to 5.")
    positives_1_ml: int = Field(ge=0, le=5, description="Positive tubes at the 1.0 mL dilution, 0 to 5.")
    positives_0_1_ml: int = Field(ge=0, le=5, description="Positive tubes at the 0.1 mL dilution, 0 to 5.")
    mpn_per_100_ml: int = Field(ge=2, description="Discrete 5-tube MPN table value per 100 mL.")
    stage: Literal["PRESUMPTIVE", "CONFIRMED"] = Field(description="Presumptive or confirmed examination stage.")
    incubation_start: str = Field(description="UTC start of incubation.")
    incubation_end: str = Field(description="UTC end of incubation.")
    analyst_id: str = Field(description="Analyst who performed the measurement.")
    qc_batch_id: Optional[str] = Field(
        default=None, description="QC batch supporting a CONFIRMED measurement; null only for PRESUMPTIVE."
    )
    status: Literal["ACTIVE", "VOID"] = Field(description="Measurement status; VOID is terminal.")


class VibrioObservation(BaseModel):
    observation_id: str = Field(description="Local Vibrio observation business key.")
    version: int = Field(ge=1, description="Positive observation version; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Null for version 1; otherwise the immediately preceding observation version."
    )
    accession_id: str = Field(description="Accepted water accession tested.")
    present: bool = Field(description="Whether Vibrio parahaemolyticus was detected.")
    method_code: Literal["VP_PRESENCE"] = Field(default="VP_PRESENCE", description="Presence/absence method code.")
    stage: Literal["PRESUMPTIVE", "CONFIRMED"] = Field(description="Presumptive or confirmed determination stage.")
    analyst_id: str = Field(description="Analyst who performed the presence determination.")
    observed_at: str = Field(description="UTC completion timestamp of the determination.")
    status: Literal["ACTIVE", "VOID"] = Field(description="Observation status; VOID is terminal.")


class QualityControlBatch(BaseModel):
    qc_batch_id: str = Field(description="Local QC batch business key.")
    version: int = Field(ge=1, description="Positive QC version; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Null for version 1; otherwise the immediately preceding QC version."
    )
    medium_lot: str = Field(description="Medium lot identifier used for the batch.")
    positive_control_pass: bool = Field(description="Whether the positive control passed.")
    negative_control_pass: bool = Field(description="Whether the negative control passed.")
    sterility_control_pass: bool = Field(description="Whether the uninoculated sterility tube passed.")
    duplicate_analysis_performed: bool = Field(description="Whether the required duplicate analysis was performed.")
    analyst_id: str = Field(description="Analyst responsible for the QC batch.")
    incubation_start: str = Field(description="UTC start of QC incubation.")
    incubation_end: str = Field(description="UTC end of QC incubation.")
    result: Literal["PASS", "FAIL", "VOID"] = Field(description="Derived QC outcome; VOID after retirement.")
    created_at: str = Field(description="UTC creation timestamp.")


class LabResultDraft(BaseModel):
    draft_id: str = Field(description="Local draft business key.")
    sample_order_id: str = Field(description="Received order business ID to be echoed in the result.")
    sample_order_version: int = Field(ge=1, description="Current order version at last create/update validation.")
    accession_id: str = Field(description="Accepted water accession supporting the draft.")
    accession_version: int = Field(ge=1, description="Exact accession version used by the draft.")
    measurement_id: str = Field(description="Coliform measurement used by the draft.")
    measurement_version: int = Field(ge=1, description="Exact coliform measurement version used by the draft.")
    vibrio_observation_id: str = Field(description="Vibrio observation used by the draft.")
    vibrio_observation_version: int = Field(ge=1, description="Exact Vibrio observation version used by the draft.")
    qc_batch_id: Optional[str] = Field(default=None, description="QC batch used by the draft, if any.")
    qc_batch_version: Optional[int] = Field(default=None, description="Exact QC batch version used, if any.")
    proposed_fecal_coliform_mpn: int = Field(ge=2, description="Integer MPN per 100 mL derived from the measurement.")
    proposed_vibrio_parahaemolyticus_present: bool = Field(
        description="Boolean derived from the selected Vibrio observation; never caller-supplied."
    )
    result_date: str = Field(description="Proposed America/New_York calendar result date.")
    proposed_status: Literal["PRELIMINARY", "FINAL"] = Field(description="Proposed result status.")
    state: Literal["DRAFT", "STALE", "DISCARDED", "EXPORTED"] = Field(description="Local draft state.")
    created_at: str = Field(description="UTC creation timestamp.")
    updated_at: str = Field(description="UTC last update timestamp.")


class LabResultVersion(BaseModel):
    lab_result_id: str = Field(description="Lab result business key; preserved across versions.")
    sample_order_id: str = Field(description="Received order business ID echoed on the wire.")
    version: int = Field(ge=1, description="Positive result version; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Null only for result version 1; otherwise the immediately preceding version."
    )
    replaces_lab_result_id: Optional[str] = Field(
        default=None, description="Prior VOID lab_result_id replaced for wrong sample identity or sample_date."
    )
    growing_area_id: str = Field(description="Growing-area ID echoed from the received order version.")
    sample_date: str = Field(description="Sample date echoed from the received order version.")
    fecal_coliform_mpn: int = Field(ge=2, description="Integer MPN per 100 mL carried on the wire.")
    vibrio_parahaemolyticus_present: bool = Field(description="Boolean presence carried on the wire.")
    result_date: str = Field(description="America/New_York calendar result date.")
    status: Literal["PRELIMINARY", "FINAL", "CORRECTED", "VOID"] = Field(description="Result version status.")
    exported_at: str = Field(description="UTC export timestamp.")
    draft_id: Optional[str] = Field(default=None, description="Draft consumed by this export; null for VOID.")
    sample_order_version: int = Field(ge=1, description="Order version used for local evidence tracking.")
    accession_id: str = Field(description="Source accession business key.")
    accession_version: int = Field(ge=1, description="Exact accession version used.")
    measurement_id: str = Field(description="Source coliform measurement business key.")
    measurement_version: int = Field(ge=1, description="Exact measurement version used.")
    vibrio_observation_id: str = Field(description="Source Vibrio observation business key.")
    vibrio_observation_version: int = Field(ge=1, description="Exact Vibrio observation version used.")
    qc_batch_id: Optional[str] = Field(default=None, description="Source QC batch, null for a PRELIMINARY result.")
    qc_batch_version: Optional[int] = Field(default=None, description="Exact QC batch version used, if any.")


def _default_methods() -> Dict[str, LabMethod]:
    rows = [
        LabMethod(
            method_code="SM_9221E_MPN_5TUBE_3DIL",
            name="Multiple-tube fermentation fecal coliform MPN (5 tubes x 10/1.0/0.1 mL), EC medium",
            analyte="FECAL_COLIFORM",
            matrix="WATER",
            unit="MPN_PER_100_ML",
            reportable_in_wire=True,
            incubation="EC medium at 44.5 +/- 0.2 C for 24 h; gas production is a positive reaction",
        ),
        LabMethod(
            method_code="SM_9221E_MPN_A1_BROTH",
            name="Multiple-tube fermentation fecal coliform MPN (5 tubes x 10/1.0/0.1 mL), A-1 broth",
            analyte="FECAL_COLIFORM",
            matrix="WATER",
            unit="MPN_PER_100_ML",
            reportable_in_wire=True,
            incubation="A-1 broth at 35 +/- 0.5 C for 3 h then 44.5 +/- 0.2 C for 21 h",
        ),
        LabMethod(
            method_code="MTEC_MF_CFU",
            name="Membrane filtration on mTEC (CFU/100 mL)",
            analyte="FECAL_COLIFORM",
            matrix="WATER",
            unit="CFU_PER_100_ML",
            reportable_in_wire=False,
            incubation="mTEC at 44.5 C for 24 h",
        ),
        LabMethod(
            method_code="VP_PRESENCE",
            name="Vibrio parahaemolyticus presence/absence determination",
            analyte="VIBRIO_PARAHAMOLYTICUS",
            matrix="WATER",
            unit="BOOLEAN",
            reportable_in_wire=True,
            incubation="Selective enrichment followed by confirmatory isolation; boolean outcome",
        ),
    ]
    return {row.method_code: row for row in rows}


def _default_analysts() -> Dict[str, Analyst]:
    rows = [
        Analyst(
            analyst_id="AN-001",
            name="M. Colwell",
            qualified_method_codes=["SM_9221E_MPN_5TUBE_3DIL", "SM_9221E_MPN_A1_BROTH", "VP_PRESENCE"],
            competency_status="QUALIFIED",
            qualified_through="2026-11-30",
        ),
        Analyst(
            analyst_id="AN-002",
            name="R. Tilghman",
            qualified_method_codes=["SM_9221E_MPN_5TUBE_3DIL", "MTEC_MF_CFU"],
            competency_status="QUALIFIED",
            qualified_through="2026-09-30",
        ),
        Analyst(
            analyst_id="AN-003",
            name="J. Savage",
            qualified_method_codes=["VP_PRESENCE"],
            competency_status="QUALIFIED",
            qualified_through="2026-06-30",
        ),
        Analyst(
            analyst_id="AN-004",
            name="K. Ward",
            qualified_method_codes=["SM_9221E_MPN_5TUBE_3DIL"],
            competency_status="SUSPENDED",
            qualified_through="2026-11-30",
        ),
    ]
    return {row.analyst_id: row for row in rows}


def _default_received_sample_orders() -> Dict[str, ReceivedSampleOrder]:
    opening = ReceivedSampleOrder(
        sample_order_id="SAMPLE-2026-0031",
        version=1,
        predecessor_version=None,
        growing_area_id="GA-ES-0142",
        sample_date="2026-04-14",
        sample_type="WATER",
        status="REQUESTED",
        received_at=INITIAL_TIME,
        import_ordinal=1,
    )
    return {"SAMPLE-2026-0031#v1": opening}


class MainModel(BaseModel):
    program_id: str = Field(default=PROGRAM_ID, description="Shared programme identifier.")
    current_time: str = Field(default=INITIAL_TIME, description="Runtime clock; ISO 8601 UTC instant.")
    time_zone: str = Field(default=TIME_ZONE, description="Zone in which calendar dates and local dock times apply.")
    season_start: str = Field(default=SEASON_START.isoformat(), description="First calendar day of the 2026 season.")
    season_end: str = Field(default=SEASON_END.isoformat(), description="Last calendar day of the 2026 season.")
    laboratory: LaboratoryInfo = Field(default_factory=LaboratoryInfo, description="Laboratory credential record.")
    methods: Dict[str, LabMethod] = Field(default_factory=_default_methods, description="Static method catalog.")
    analysts: Dict[str, Analyst] = Field(default_factory=_default_analysts, description="Static analyst roster.")
    water_quality_criteria: WaterQualityCriteria = Field(
        default_factory=WaterQualityCriteria, description="Referenced water-quality criteria; context only."
    )
    received_sample_orders: Dict[str, ReceivedSampleOrder] = Field(
        default_factory=_default_received_sample_orders,
        description="Imported authority sample-order versions keyed by business ID and version.",
    )
    accessions: Dict[str, SampleAccession] = Field(
        default_factory=dict, description="Lab sample accessions keyed by accession ID and version."
    )
    coliform_measurements: Dict[str, ColiformMeasurement] = Field(
        default_factory=dict, description="Coliform measurements keyed by measurement ID and version."
    )
    vibrio_observations: Dict[str, VibrioObservation] = Field(
        default_factory=dict, description="Vibrio observations keyed by observation ID and version."
    )
    qc_batches: Dict[str, QualityControlBatch] = Field(
        default_factory=dict, description="QC batches keyed by QC batch ID and version."
    )
    result_drafts: Dict[str, LabResultDraft] = Field(
        default_factory=dict, description="Unsent result drafts keyed by draft ID."
    )
    lab_results: Dict[str, LabResultVersion] = Field(
        default_factory=dict, description="Exported lab-result versions keyed by result ID and version."
    )
    accession_seq: int = Field(default=0, ge=0, description="Last issued accession sequence number.")
    measurement_seq: int = Field(default=0, ge=0, description="Last issued coliform measurement sequence number.")
    vibrio_seq: int = Field(default=0, ge=0, description="Last issued Vibrio observation sequence number.")
    qc_seq: int = Field(default=0, ge=0, description="Last issued QC batch sequence number.")
    draft_seq: int = Field(default=0, ge=0, description="Last issued draft sequence number.")
    lab_result_seq: int = Field(default=0, ge=0, description="Last issued lab result sequence number.")
    import_seq: int = Field(default=1, ge=0, description="Last used local import ordinal.")


DATABASE_SCHEMA = [
    LaboratoryInfo,
    LabMethod,
    Analyst,
    WaterQualityCriteria,
    ReceivedSampleOrder,
    SampleAccession,
    ColiformMeasurement,
    VibrioObservation,
    QualityControlBatch,
    LabResultDraft,
    LabResultVersion,
    MainModel,
]


# ---------------------------------------------------------------------------
# Authoring policy
# ---------------------------------------------------------------------------
AUTHORING_POLICY = {
    "seed": [
        "/received_sample_orders",
        "/methods",
        "/analysts",
        "/laboratory",
        "/water_quality_criteria",
    ],
    "advance": [],
    "protected": [
        "/program_id",
        "/time_zone",
        "/season_start",
        "/season_end",
        "/current_time",
        "/received_sample_orders/*/sample_order_id",
        "/received_sample_orders/*/version",
        "/received_sample_orders/*/predecessor_version",
    ],
    "collections": {
        "/methods": {"key": "method_code"},
        "/analysts": {"key": "analyst_id"},
    },
}


def _versioned_rows(container: dict) -> list:
    return [row for row in (container or {}).values() if isinstance(row, dict)]


def _check_version_chain(container: dict, collection: str, id_field: str) -> None:
    rows = _versioned_rows(container)
    by_id: Dict[str, Dict[int, dict]] = {}
    for row in rows:
        business_id = row.get(id_field)
        version = row.get("version")
        if not isinstance(business_id, str) or not _is_int(version) or version < 1:
            raise ValueError(
                f"{collection}: every row needs a string {id_field} and a positive integer version, "
                f"found {id_field}={business_id!r} version={version!r}"
            )
        by_id.setdefault(business_id, {})[version] = row
    for business_id, versions in by_id.items():
        for version, row in versions.items():
            predecessor = row.get("predecessor_version")
            if version == 1:
                if predecessor is not None:
                    raise ValueError(
                        f"{collection} {business_id} version 1 must have predecessor_version null, got {predecessor!r}"
                    )
                continue
            if predecessor != version - 1:
                raise ValueError(
                    f"{collection} {business_id} version {version} must have predecessor_version "
                    f"{version - 1}, got {predecessor!r}"
                )
            if version - 1 not in versions:
                raise ValueError(
                    f"{collection} {business_id} version {version} names predecessor_version {version - 1}, "
                    f"but that version is missing; author the earlier version first"
                )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate lab-state invariants for a Seed or Advance authoring edit."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"unknown authoring mode {mode!r}; expected 'seed' or 'advance'")

    for collection in ("received_sample_orders", "lab_results"):
        committed = before.get(collection) or {}
        current = after.get(collection) or {}
        for row_key, row in committed.items():
            if current.get(row_key) != row:
                business_id = row.get("sample_order_id") or row.get("lab_result_id")
                raise ValueError(
                    f"{collection}/{row_key} ({business_id} version {row.get('version')}) is committed "
                    f"history and cannot be modified; author a new version instead"
                )

    _check_version_chain(after.get("received_sample_orders"), "received_sample_orders", "sample_order_id")
    _check_version_chain(after.get("accessions"), "accessions", "accession_id")
    _check_version_chain(after.get("coliform_measurements"), "coliform_measurements", "measurement_id")
    _check_version_chain(after.get("vibrio_observations"), "vibrio_observations", "observation_id")
    _check_version_chain(after.get("qc_batches"), "qc_batches", "qc_batch_id")
    _check_version_chain(after.get("lab_results"), "lab_results", "lab_result_id")

    accession_ids = {row.get("accession_id") for row in _versioned_rows(after.get("accessions"))}
    measurement_rows = _versioned_rows(after.get("coliform_measurements"))
    observation_rows = _versioned_rows(after.get("vibrio_observations"))
    qc_ids = {row.get("qc_batch_id") for row in _versioned_rows(after.get("qc_batches"))}
    order_ids = {row.get("sample_order_id") for row in _versioned_rows(after.get("received_sample_orders"))}

    for row in measurement_rows:
        if row.get("accession_id") not in accession_ids:
            raise ValueError(
                f"coliform_measurements {row.get('measurement_id')} version {row.get('version')} references "
                f"accession_id {row.get('accession_id')!r}, which does not exist"
            )
        if row.get("qc_batch_id") is not None and row.get("qc_batch_id") not in qc_ids:
            raise ValueError(
                f"coliform_measurements {row.get('measurement_id')} version {row.get('version')} references "
                f"qc_batch_id {row.get('qc_batch_id')!r}, which does not exist"
            )
    for row in observation_rows:
        if row.get("accession_id") not in accession_ids:
            raise ValueError(
                f"vibrio_observations {row.get('observation_id')} version {row.get('version')} references "
                f"accession_id {row.get('accession_id')!r}, which does not exist"
            )

    measurement_by_key = {
        (row.get("measurement_id"), row.get("version")): row for row in measurement_rows
    }
    observation_by_key = {
        (row.get("observation_id"), row.get("version")): row for row in observation_rows
    }

    for draft in _versioned_rows(after.get("result_drafts")) or []:
        draft_id = draft.get("draft_id")
        if draft.get("accession_id") not in accession_ids:
            raise ValueError(f"result_drafts {draft_id} references accession_id {draft.get('accession_id')!r} not in state")
        if draft.get("sample_order_id") not in order_ids:
            raise ValueError(f"result_drafts {draft_id} references sample_order_id {draft.get('sample_order_id')!r} not in state")
        if draft.get("qc_batch_id") is not None and draft.get("qc_batch_id") not in qc_ids:
            raise ValueError(f"result_drafts {draft_id} references qc_batch_id {draft.get('qc_batch_id')!r} not in state")
        measurement = measurement_by_key.get((draft.get("measurement_id"), draft.get("measurement_version")))
        if measurement is not None and measurement.get("mpn_per_100_ml") != draft.get("proposed_fecal_coliform_mpn"):
            raise ValueError(
                f"result_drafts {draft_id} proposes fecal_coliform_mpn {draft.get('proposed_fecal_coliform_mpn')!r} "
                f"but measurement {draft.get('measurement_id')} version {draft.get('measurement_version')} "
                f"records {measurement.get('mpn_per_100_ml')!r}"
            )
        observation = observation_by_key.get(
            (draft.get("vibrio_observation_id"), draft.get("vibrio_observation_version"))
        )
        if observation is not None and observation.get("present") != draft.get(
            "proposed_vibrio_parahaemolyticus_present"
        ):
            raise ValueError(
                f"result_drafts {draft_id} proposes vibrio_parahaemolyticus_present "
                f"{draft.get('proposed_vibrio_parahaemolyticus_present')!r} but observation "
                f"{draft.get('vibrio_observation_id')} version {draft.get('vibrio_observation_version')} "
                f"records {observation.get('present')!r}"
            )

    for result in _versioned_rows(after.get("lab_results")):
        label = f"lab_results {result.get('lab_result_id')} version {result.get('version')}"
        if result.get("sample_order_id") not in order_ids:
            raise ValueError(f"{label} references sample_order_id {result.get('sample_order_id')!r} not in state")
        if result.get("accession_id") not in accession_ids:
            raise ValueError(f"{label} references accession_id {result.get('accession_id')!r} not in state")
        measurement = measurement_by_key.get((result.get("measurement_id"), result.get("measurement_version")))
        if measurement is None:
            raise ValueError(
                f"{label} references measurement {result.get('measurement_id')} version "
                f"{result.get('measurement_version')}, which does not exist"
            )
        if measurement.get("mpn_per_100_ml") != result.get("fecal_coliform_mpn"):
            raise ValueError(
                f"{label} carries fecal_coliform_mpn {result.get('fecal_coliform_mpn')!r} but measurement "
                f"{result.get('measurement_id')} version {result.get('measurement_version')} records "
                f"{measurement.get('mpn_per_100_ml')!r}"
            )
        observation = observation_by_key.get(
            (result.get("vibrio_observation_id"), result.get("vibrio_observation_version"))
        )
        if observation is None:
            raise ValueError(
                f"{label} references observation {result.get('vibrio_observation_id')} version "
                f"{result.get('vibrio_observation_version')}, which does not exist"
            )
        if observation.get("present") != result.get("vibrio_parahaemolyticus_present"):
            raise ValueError(
                f"{label} carries vibrio_parahaemolyticus_present "
                f"{result.get('vibrio_parahaemolyticus_present')!r} but observation "
                f"{result.get('vibrio_observation_id')} version {result.get('vibrio_observation_version')} "
                f"records {observation.get('present')!r}"
            )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------
class ShorelineWaterLab:
    """Shellfish water-quality laboratory console for ShorelineWaterLab."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------- internal helpers ----------------
    @property
    def _now(self) -> datetime:
        return _parse_timestamp(self.config.current_time, "current_time")

    def _local_date(self, moment: datetime) -> date:
        return _to_eastern(moment).date()

    def _now_local_date(self) -> date:
        return self._local_date(self._now)

    def _latest(self, rows: dict, id_field: str, business_id: str):
        best = None
        for row in rows.values():
            if getattr(row, id_field) == business_id:
                if best is None or row.version > best.version:
                    best = row
        return best

    def _allocate_id(self, prefix: str, seq_field: str, id_field: str, rows: dict) -> Tuple[str, int]:
        year = self._now_local_date().year
        seq = getattr(self.config, seq_field)
        taken = {getattr(row, id_field) for row in rows.values()}
        while True:
            seq += 1
            candidate = f"{prefix}-{year}-{seq:04d}"
            if candidate not in taken:
                return candidate, seq

    def _stale_drafts(self, sample_order_id=None, accession_id=None, qc_batch_id=None) -> List[LabResultDraft]:
        updates: List[LabResultDraft] = []
        for draft in self.config.result_drafts.values():
            if draft.state not in ("DRAFT", "STALE"):
                continue
            hit = False
            if sample_order_id is not None and draft.sample_order_id == sample_order_id:
                hit = True
            if accession_id is not None and draft.accession_id == accession_id:
                hit = True
            if qc_batch_id is not None and draft.qc_batch_id == qc_batch_id:
                hit = True
            if hit:
                updates.append(LabResultDraft(**{**draft.model_dump(), "state": "STALE"}))
        return updates

    def _apply_drafts(self, drafts: List[LabResultDraft]) -> None:
        for draft in drafts:
            self.config.result_drafts[draft.draft_id] = draft

    def _require_analyst(self, analyst_id, method_codes: Tuple[str, ...], through_date: date, field: str = "analyst_id"):
        if not isinstance(analyst_id, str) or not analyst_id.strip():
            raise _Refused("INVALID_ARGUMENT", f"{field} must be a non-empty analyst ID from get_lab_reference", field)
        analyst = self.config.analysts.get(analyst_id)
        if analyst is None:
            raise _Refused("ANALYST_NOT_FOUND", f"{field} {analyst_id!r} is not on the laboratory roster", field)
        if analyst.competency_status != "QUALIFIED":
            raise _Refused(
                "ANALYST_NOT_QUALIFIED",
                f"analyst {analyst_id} competency_status is {analyst.competency_status}; a QUALIFIED analyst is required",
                field,
            )
        if not any(code in analyst.qualified_method_codes for code in method_codes):
            raise _Refused(
                "ANALYST_NOT_QUALIFIED",
                f"analyst {analyst_id} is not qualified for {', '.join(method_codes)}; "
                f"qualified_method_codes are {', '.join(analyst.qualified_method_codes) or 'none'}",
                field,
            )
        qualified_through = _parse_calendar_date(analyst.qualified_through, "qualified_through")
        if qualified_through < through_date:
            raise _Refused(
                "ANALYST_COMPETENCY_EXPIRED",
                f"analyst {analyst_id} is qualified only through {analyst.qualified_through}, "
                f"which is earlier than {through_date.isoformat()}",
                field,
            )
        return analyst

    def _require_current_pass_qc(self, qc_batch_id, field: str = "qc_batch_id") -> QualityControlBatch:
        if not isinstance(qc_batch_id, str) or not qc_batch_id.strip():
            raise _Refused("INVALID_ARGUMENT", f"{field} must be a QC batch ID from list_qc_batches", field)
        batch = self._latest(self.config.qc_batches, "qc_batch_id", qc_batch_id)
        if batch is None:
            raise _Refused("QC_BATCH_NOT_FOUND", f"{field} {qc_batch_id!r} is not a known QC batch", field)
        if batch.result == "VOID":
            raise _Refused("QC_BATCH_VOID", f"{field} {qc_batch_id!r} version {batch.version} is VOID", field)
        if batch.result != "PASS":
            raise _Refused(
                "QC_BATCH_NOT_PASS",
                f"{field} {qc_batch_id!r} version {batch.version} derived result is {batch.result}; a PASS batch is required",
                field,
            )
        return batch

    def _validate_accession_fields(
        self,
        sample_date: date,
        received_at_raw,
        transport_temperature_c,
        container_intact,
        seal_intact,
        custody_document_present,
        sample_volume_ml,
        disposition,
        reason_code,
    ) -> dict:
        if disposition not in ("ACCEPTED", "REJECTED"):
            raise _Refused(
                "INVALID_ARGUMENT", f"disposition {disposition!r} must be ACCEPTED or REJECTED", "disposition"
            )
        if not _is_number(transport_temperature_c):
            raise _Refused(
                "INVALID_ARGUMENT",
                "transport_temperature_c must be a finite number of degrees Celsius",
                "transport_temperature_c",
            )
        for name, value in (
            ("container_intact", container_intact),
            ("seal_intact", seal_intact),
            ("custody_document_present", custody_document_present),
        ):
            if not isinstance(value, bool):
                raise _Refused("INVALID_ARGUMENT", f"{name} must be a boolean", name)
        if not _is_number(sample_volume_ml) or sample_volume_ml < 0:
            raise _Refused(
                "INVALID_ARGUMENT",
                "sample_volume_ml must be a finite number of millilitres greater than or equal to 0",
                "sample_volume_ml",
            )
        if reason_code is not None and reason_code not in REJECTION_REASON_CODES:
            raise _Refused(
                "INVALID_ARGUMENT",
                f"reason_code {reason_code!r} must be one of {', '.join(REJECTION_REASON_CODES)} or null",
                "reason_code",
            )
        received = _parse_timestamp(received_at_raw, "received_at")
        if received > self._now:
            raise _Refused(
                "RECEIVED_AT_IN_FUTURE",
                f"received_at {received_at_raw!r} is later than the laboratory clock {self.config.current_time}",
                "received_at",
            )
        received_local_date = self._local_date(received)
        if received_local_date < sample_date:
            raise _Refused(
                "RECEIVED_BEFORE_SAMPLE_DATE",
                f"received_at {received_at_raw!r} is before the order sample_date {sample_date.isoformat()}",
                "received_at",
            )
        lag = (received_local_date - sample_date).days
        qualifier = "SAME_DAY" if lag <= 0 else ("NEXT_DAY_ROUTINE_24H" if lag == 1 else "LATE")

        if disposition == "ACCEPTED":
            if reason_code is not None:
                raise _Refused(
                    "INVALID_ARGUMENT",
                    f"reason_code must be null for an ACCEPTED accession, got {reason_code!r}",
                    "reason_code",
                )
            if not (SEASON_START <= sample_date <= SEASON_END):
                raise _Refused(
                    "SAMPLE_DATE_OUTSIDE_SEASON",
                    f"sample_date {sample_date.isoformat()} is outside the 2026 season window "
                    f"{SEASON_START.isoformat()} to {SEASON_END.isoformat()}",
                    "sample_date",
                )
            if lag > 1:
                raise _Refused(
                    "HOLDING_TIME_EXCEEDED",
                    f"receipt lag is {lag} days for sample_date {sample_date.isoformat()}; the 24 h routine "
                    f"allowance is exceeded, so record a REJECTED accession with reason_code HOLDING_TIME_EXCEEDED",
                    "received_at",
                )
            if not (_MIN_ACCEPT_TEMP_C <= transport_temperature_c <= _MAX_ACCEPT_TEMP_C):
                raise _Refused(
                    "TEMPERATURE_EXCURSION",
                    f"transport_temperature_c {transport_temperature_c} is outside the acceptance range "
                    f"{_MIN_ACCEPT_TEMP_C} to {_MAX_ACCEPT_TEMP_C} C; record a REJECTED accession with "
                    f"reason_code TEMPERATURE_EXCURSION",
                    "transport_temperature_c",
                )
            if not container_intact:
                raise _Refused(
                    "CONTAINER_DAMAGED",
                    "container_intact is false; record a REJECTED accession with reason_code CONTAINER_DAMAGED",
                    "container_intact",
                )
            if not seal_intact:
                raise _Refused(
                    "SEAL_BROKEN",
                    "seal_intact is false; record a REJECTED accession with reason_code CONTAINER_DAMAGED",
                    "seal_intact",
                )
            if not custody_document_present:
                raise _Refused(
                    "CUSTODY_DOCUMENT_MISSING",
                    "custody_document_present is false; record a REJECTED accession with reason_code "
                    "CUSTODY_DOCUMENT_MISSING",
                    "custody_document_present",
                )
            if sample_volume_ml < _MIN_ACCEPT_VOLUME_ML:
                raise _Refused(
                    "INSUFFICIENT_VOLUME",
                    f"sample_volume_ml {sample_volume_ml} is below the {_MIN_ACCEPT_VOLUME_ML} mL acceptance "
                    f"minimum; record a REJECTED accession with reason_code INSUFFICIENT_VOLUME",
                    "sample_volume_ml",
                )
        else:
            if reason_code is None:
                raise _Refused(
                    "REASON_CODE_REQUIRED",
                    f"a REJECTED accession requires reason_code from {', '.join(REJECTION_REASON_CODES)}",
                    "reason_code",
                )
            if lag > 1 and reason_code != "HOLDING_TIME_EXCEEDED":
                raise _Refused(
                    "HOLDING_TIME_EXCEEDED",
                    f"receipt lag is {lag} days, so the only admissible rejection reason_code is "
                    f"HOLDING_TIME_EXCEEDED, got {reason_code!r}",
                    "reason_code",
                )
            supported = {
                "HOLDING_TIME_EXCEEDED": lag > 1,
                "TEMPERATURE_EXCURSION": not (
                    _MIN_ACCEPT_TEMP_C <= transport_temperature_c <= _MAX_ACCEPT_TEMP_C
                ),
                "INSUFFICIENT_VOLUME": sample_volume_ml < _MIN_ACCEPT_VOLUME_ML,
                "CONTAINER_DAMAGED": (not container_intact) or (not seal_intact),
                "CUSTODY_DOCUMENT_MISSING": not custody_document_present,
                "SAMPLE_ID_MISMATCH": True,
            }
            if not supported[reason_code]:
                raise _Refused(
                    "REASON_CODE_CONTRADICTED",
                    f"reason_code {reason_code} is contradicted by the recorded suitability observations "
                    f"(receipt lag {lag} day(s), transport_temperature_c {transport_temperature_c}, "
                    f"sample_volume_ml {sample_volume_ml}, container_intact {container_intact}, "
                    f"seal_intact {seal_intact}, custody_document_present {custody_document_present}); "
                    f"record the reason_code the evidence supports",
                    "reason_code",
                )
        return {
            "received_at": received.isoformat(),
            "receipt_lag_days": lag,
            "transport_qualifier": qualifier,
        }

    def _validate_mpn(self, method_code, positives_10_ml, positives_1_ml, positives_0_1_ml) -> int:
        if method_code not in MPN_METHOD_CODES:
            raise _Refused(
                "METHOD_NOT_REPORTABLE",
                f"method_code {method_code!r} cannot report an integer fecal_coliform_mpn; use "
                f"{' or '.join(MPN_METHOD_CODES)} (MTEC_MF_CFU counts are refused)",
                "method_code",
            )
        for name, value in (
            ("positives_10_ml", positives_10_ml),
            ("positives_1_ml", positives_1_ml),
            ("positives_0_1_ml", positives_0_1_ml),
        ):
            if not _is_int(value) or value < 0 or value > _TUBES_PER_DILUTION:
                raise _Refused(
                    "INVALID_TUBE_COUNT",
                    f"{name} must be an integer from 0 to {_TUBES_PER_DILUTION}, got {value!r}",
                    name,
                )
        mpn = _mpn_lookup(positives_10_ml, positives_1_ml, positives_0_1_ml)
        if mpn is None:
            raise _Refused(
                "MPN_NOT_REPORTABLE",
                f"the tube pattern {positives_10_ml}-{positives_1_ml}-{positives_0_1_ml} (10/1.0/0.1 mL) is "
                f"not a published 5-tube table entry; report one of the combinations listed by "
                f"get_lab_reference (positive tubes cannot increase as the inoculum volume decreases)",
                "positives_10_ml",
            )
        return mpn

    def _measurement_now(self, incubation_start_raw, incubation_end_raw, accession: SampleAccession) -> Tuple[str, str]:
        start = _parse_timestamp(incubation_start_raw, "incubation_start")
        end = _parse_timestamp(incubation_end_raw, "incubation_end")
        received = _parse_timestamp(accession.received_at, "received_at")
        if start < received:
            raise _Refused(
                "INVALID_ARGUMENT",
                f"incubation_start {incubation_start_raw!r} is earlier than the accession received_at "
                f"{accession.received_at}; the examination cannot start before the sample arrives",
                "incubation_start",
            )
        if end <= start:
            raise _Refused(
                "INVALID_ARGUMENT",
                f"incubation_end {incubation_end_raw!r} must be later than incubation_start {incubation_start_raw!r}",
                "incubation_end",
            )
        if end > self._now:
            raise _Refused(
                "INVALID_ARGUMENT",
                f"incubation_end {incubation_end_raw!r} is later than the laboratory clock {self.config.current_time}",
                "incubation_end",
            )
        return start.isoformat(), end.isoformat()

    def _compose_draft(
        self,
        accession_id,
        measurement_id,
        vibrio_observation_id,
        result_date_raw,
        proposed_status,
        qc_batch_id,
    ) -> dict:
        if not isinstance(accession_id, str) or not accession_id.strip():
            raise _Refused("INVALID_ARGUMENT", "accession_id must be a non-empty accession ID", "accession_id")
        accession = self._latest(self.config.accessions, "accession_id", accession_id)
        if accession is None:
            raise _Refused("ACCESSION_NOT_FOUND", f"accession_id {accession_id!r} is not a known accession", "accession_id")
        if accession.disposition != "ACCEPTED":
            raise _Refused(
                "ACCESSION_NOT_ACCEPTED",
                f"accession_id {accession_id!r} version {accession.version} disposition is "
                f"{accession.disposition}, not ACCEPTED",
                "accession_id",
            )
        if accession.sample_type != "WATER":
            raise _Refused(
                "SAMPLE_TYPE_NOT_SUPPORTED",
                f"accession_id {accession_id!r} sample_type is {accession.sample_type}; only WATER samples "
                f"can back a lab result",
                "accession_id",
            )
        order = self._latest(self.config.received_sample_orders, "sample_order_id", accession.sample_order_id)
        if order is None:
            raise _Refused(
                "ORDER_NOT_FOUND",
                f"sample_order_id {accession.sample_order_id!r} has no received order version",
                "sample_order_id",
            )
        if order.status == "CANCELLED":
            raise _Refused(
                "ORDER_CANCELLED",
                f"sample_order_id {order.sample_order_id} version {order.version} is CANCELLED; the authority "
                f"withdrew this request, so no new result can be reported",
                "sample_order_id",
            )
        measurement = self._latest(self.config.coliform_measurements, "measurement_id", measurement_id)
        if measurement is None:
            raise _Refused(
                "MEASUREMENT_NOT_FOUND", f"measurement_id {measurement_id!r} is not a known coliform measurement", "measurement_id"
            )
        if measurement.status != "ACTIVE":
            raise _Refused(
                "MEASUREMENT_NOT_ACTIVE",
                f"measurement_id {measurement_id!r} version {measurement.version} status is {measurement.status}",
                "measurement_id",
            )
        if measurement.accession_id != accession.accession_id:
            raise _Refused(
                "MEASUREMENT_ACCESSION_MISMATCH",
                f"measurement_id {measurement_id} belongs to accession {measurement.accession_id}, "
                f"not {accession.accession_id}",
                "measurement_id",
            )
        observation = self._latest(self.config.vibrio_observations, "observation_id", vibrio_observation_id)
        if observation is None:
            raise _Refused(
                "VIBRIO_OBSERVATION_NOT_FOUND",
                f"vibrio_observation_id {vibrio_observation_id!r} is not a known Vibrio observation",
                "vibrio_observation_id",
            )
        if observation.status != "ACTIVE":
            raise _Refused(
                "VIBRIO_OBSERVATION_NOT_ACTIVE",
                f"vibrio_observation_id {vibrio_observation_id!r} version {observation.version} status is "
                f"{observation.status}",
                "vibrio_observation_id",
            )
        if observation.accession_id != accession.accession_id:
            raise _Refused(
                "VIBRIO_ACCESSION_MISMATCH",
                f"vibrio_observation_id {vibrio_observation_id} belongs to accession "
                f"{observation.accession_id}, not {accession.accession_id}",
                "vibrio_observation_id",
            )
        if proposed_status not in ("PRELIMINARY", "FINAL"):
            raise _Refused(
                "INVALID_ARGUMENT", f"proposed_status {proposed_status!r} must be PRELIMINARY or FINAL", "proposed_status"
            )
        qc_batch = None
        if qc_batch_id is not None:
            qc_batch = self._require_current_pass_qc(qc_batch_id)
        if proposed_status == "PRELIMINARY":
            if measurement.stage != "PRESUMPTIVE":
                raise _Refused(
                    "STAGE_MISMATCH",
                    f"a PRELIMINARY result requires a PRESUMPTIVE coliform measurement; measurement_id "
                    f"{measurement.measurement_id} version {measurement.version} stage is {measurement.stage}",
                    "measurement_id",
                )
        else:
            if measurement.stage != "CONFIRMED":
                raise _Refused(
                    "STAGE_MISMATCH",
                    f"a FINAL result requires a CONFIRMED coliform measurement; measurement_id "
                    f"{measurement.measurement_id} version {measurement.version} stage is {measurement.stage}",
                    "measurement_id",
                )
            if observation.stage != "CONFIRMED":
                raise _Refused(
                    "STAGE_MISMATCH",
                    f"a FINAL result requires a CONFIRMED Vibrio observation; vibrio_observation_id "
                    f"{observation.observation_id} version {observation.version} stage is {observation.stage}",
                    "vibrio_observation_id",
                )
            if qc_batch is None:
                raise _Refused(
                    "QC_REQUIRED",
                    "proposed_status FINAL requires qc_batch_id naming a current PASS QC batch",
                    "qc_batch_id",
                )
        result_date = _parse_calendar_date(result_date_raw, "result_date")
        sample_date = _parse_calendar_date(order.sample_date, "sample_date")
        if not (SEASON_START <= result_date <= SEASON_END):
            raise _Refused(
                "RESULT_DATE_OUTSIDE_SEASON",
                f"result_date {result_date.isoformat()} is outside the 2026 season window "
                f"{SEASON_START.isoformat()} to {SEASON_END.isoformat()}",
                "result_date",
            )
        if result_date < sample_date:
            raise _Refused(
                "RESULT_DATE_BEFORE_SAMPLE_DATE",
                f"result_date {result_date.isoformat()} is earlier than sample_date {sample_date.isoformat()}",
                "result_date",
            )
        completion_dates = {
            "accession received_at": self._local_date(_parse_timestamp(accession.received_at, "received_at")),
            "measurement incubation_end": self._local_date(_parse_timestamp(measurement.incubation_end, "incubation_end")),
            "Vibrio observed_at": self._local_date(_parse_timestamp(observation.observed_at, "observed_at")),
        }
        if qc_batch is not None:
            completion_dates["QC incubation_end"] = self._local_date(
                _parse_timestamp(qc_batch.incubation_end, "incubation_end")
            )
        for label, completed_on in completion_dates.items():
            if result_date < completed_on:
                raise _Refused(
                    "RESULT_DATE_BEFORE_ANALYSIS",
                    f"result_date {result_date.isoformat()} is earlier than the {label} local date "
                    f"{completed_on.isoformat()}",
                    "result_date",
                )
        if result_date > self._now_local_date():
            raise _Refused(
                "RESULT_DATE_IN_FUTURE",
                f"result_date {result_date.isoformat()} is later than the current laboratory local date "
                f"{self._now_local_date().isoformat()}",
                "result_date",
            )
        self._require_analyst(measurement.analyst_id, (measurement.method_code,), result_date, "measurement analyst")
        self._require_analyst(observation.analyst_id, ("VP_PRESENCE",), result_date, "Vibrio analyst")
        if qc_batch is not None:
            self._require_analyst(qc_batch.analyst_id, MPN_METHOD_CODES, result_date, "QC analyst")
        return {
            "sample_order_id": order.sample_order_id,
            "sample_order_version": order.version,
            "accession_id": accession.accession_id,
            "accession_version": accession.version,
            "measurement_id": measurement.measurement_id,
            "measurement_version": measurement.version,
            "vibrio_observation_id": observation.observation_id,
            "vibrio_observation_version": observation.version,
            "qc_batch_id": qc_batch.qc_batch_id if qc_batch is not None else None,
            "qc_batch_version": qc_batch.version if qc_batch is not None else None,
            "proposed_fecal_coliform_mpn": measurement.mpn_per_100_ml,
            "proposed_vibrio_parahaemolyticus_present": observation.present,
            "result_date": result_date.isoformat(),
            "proposed_status": proposed_status,
        }

    def _revalidate_draft(self, draft: LabResultDraft) -> dict:
        order = self._latest(self.config.received_sample_orders, "sample_order_id", draft.sample_order_id)
        if order is not None and order.version != draft.sample_order_version:
            raise _Refused(
                "DRAFT_STALE",
                f"draft {draft.draft_id} was composed against sample_order_id {draft.sample_order_id} version "
                f"{draft.sample_order_version} but version {order.version} is now current; refresh the draft",
                "draft_id",
            )
        accession = self._latest(self.config.accessions, "accession_id", draft.accession_id)
        if accession is None or accession.version != draft.accession_version:
            raise _Refused(
                "DRAFT_STALE",
                f"draft {draft.draft_id} used accession {draft.accession_id} version {draft.accession_version}, "
                f"which is no longer current; refresh the draft",
                "draft_id",
            )
        measurement = self._latest(self.config.coliform_measurements, "measurement_id", draft.measurement_id)
        if measurement is None or measurement.version != draft.measurement_version:
            raise _Refused(
                "DRAFT_STALE",
                f"draft {draft.draft_id} used measurement {draft.measurement_id} version "
                f"{draft.measurement_version}, which is no longer current; refresh the draft",
                "draft_id",
            )
        observation = self._latest(self.config.vibrio_observations, "observation_id", draft.vibrio_observation_id)
        if observation is None or observation.version != draft.vibrio_observation_version:
            raise _Refused(
                "DRAFT_STALE",
                f"draft {draft.draft_id} used Vibrio observation {draft.vibrio_observation_id} version "
                f"{draft.vibrio_observation_version}, which is no longer current; refresh the draft",
                "draft_id",
            )
        if draft.qc_batch_id is not None:
            batch = self._latest(self.config.qc_batches, "qc_batch_id", draft.qc_batch_id)
            if batch is None or batch.version != draft.qc_batch_version:
                raise _Refused(
                    "DRAFT_STALE",
                    f"draft {draft.draft_id} used QC batch {draft.qc_batch_id} version "
                    f"{draft.qc_batch_version}, which is no longer current; refresh the draft",
                    "draft_id",
                )
        composed = self._compose_draft(
            draft.accession_id,
            draft.measurement_id,
            draft.vibrio_observation_id,
            draft.result_date,
            draft.proposed_status,
            draft.qc_batch_id,
        )
        for field_name in (
            "sample_order_id",
            "sample_order_version",
            "proposed_fecal_coliform_mpn",
            "proposed_vibrio_parahaemolyticus_present",
            "qc_batch_id",
            "qc_batch_version",
        ):
            if composed[field_name] != getattr(draft, field_name):
                raise _Refused(
                    "DRAFT_STALE",
                    f"draft {draft.draft_id} field {field_name} no longer matches current evidence "
                    f"({getattr(draft, field_name)!r} stored, {composed[field_name]!r} now); refresh the draft",
                    "draft_id",
                )
        return composed

    def _wire(self, row: LabResultVersion) -> dict:
        return {
            "lab_result_id": row.lab_result_id,
            "sample_order_id": row.sample_order_id,
            "version": row.version,
            "predecessor_version": row.predecessor_version,
            "replaces_lab_result_id": row.replaces_lab_result_id,
            "growing_area_id": row.growing_area_id,
            "sample_date": row.sample_date,
            "fecal_coliform_mpn": row.fecal_coliform_mpn,
            "vibrio_parahaemolyticus_present": row.vibrio_parahaemolyticus_present,
            "result_date": row.result_date,
            "status": row.status,
        }

    def _replacement_of(self, lab_result_id: str) -> Optional[str]:
        for row in self.config.lab_results.values():
            if row.replaces_lab_result_id == lab_result_id:
                current = self._latest(self.config.lab_results, "lab_result_id", row.lab_result_id)
                if current is not None and current.version == row.version:
                    return row.lab_result_id
        return None

    # ---------------- intake ----------------
    @tool
    def import_sample_order(
        self,
        sample_order_id: str,
        version: int,
        predecessor_version: Optional[int],
        growing_area_id: str,
        sample_date: str,
        sample_type: Literal["WATER", "TISSUE"],
        status: Literal["REQUESTED", "COLLECTED", "CANCELLED"],
    ) -> dict:
        """Import one authority sample-order version through the fixed sample-order handoff.

        Args:
            sample_order_id: Authority sample-order business ID preserved verbatim.
            version: Positive order version; a later version must be the current version plus 1.
            predecessor_version: Null only for version 1; otherwise the immediately preceding version.
            growing_area_id: Authority growing-area ID, normally GA-ES-0142.
            sample_date: Sampling calendar date in America/New_York formatted YYYY-MM-DD.
            sample_type: WATER or TISSUE.
            status: REQUESTED, COLLECTED or CANCELLED.

        Returns:
            The stored order version with every wire field plus current and received_at, or an error
            envelope (DUPLICATE_IMPORT, VERSION_CONFLICT, VERSION_SEQUENCE_INVALID) that writes nothing.
        """
        try:
            if not isinstance(sample_order_id, str) or not sample_order_id.strip():
                raise _Refused("INVALID_ARGUMENT", "sample_order_id must be a non-empty string", "sample_order_id")
            if not _is_int(version) or version < 1:
                raise _Refused("INVALID_ARGUMENT", "version must be a positive integer", "version")
            if predecessor_version is not None and (not _is_int(predecessor_version) or predecessor_version < 1):
                raise _Refused(
                    "INVALID_ARGUMENT",
                    "predecessor_version must be null or a positive integer",
                    "predecessor_version",
                )
            if not isinstance(growing_area_id, str) or not growing_area_id.strip():
                raise _Refused("INVALID_ARGUMENT", "growing_area_id must be a non-empty string", "growing_area_id")
            parsed_sample_date = _parse_calendar_date(sample_date, "sample_date")
            if sample_type not in ("WATER", "TISSUE"):
                raise _Refused("INVALID_ARGUMENT", f"sample_type {sample_type!r} must be WATER or TISSUE", "sample_type")
            if status not in ("REQUESTED", "COLLECTED", "CANCELLED"):
                raise _Refused(
                    "INVALID_ARGUMENT",
                    f"status {status!r} must be REQUESTED, COLLECTED or CANCELLED",
                    "status",
                )

            existing = [
                row for row in self.config.received_sample_orders.values()
                if row.sample_order_id == sample_order_id
            ]
            wire = {
                "sample_order_id": sample_order_id,
                "version": version,
                "predecessor_version": predecessor_version,
                "growing_area_id": growing_area_id,
                "sample_date": parsed_sample_date.isoformat(),
                "sample_type": sample_type,
                "status": status,
            }
            if not existing:
                if version != 1:
                    raise _Refused(
                        "VERSION_SEQUENCE_INVALID",
                        f"sample_order_id {sample_order_id} has no received version, so the first imported "
                        f"version must be 1, got {version}",
                        "version",
                    )
                if predecessor_version is not None:
                    raise _Refused(
                        "VERSION_SEQUENCE_INVALID",
                        f"sample_order_id {sample_order_id} version 1 must have predecessor_version null, "
                        f"got {predecessor_version}",
                        "predecessor_version",
                    )
            else:
                latest = max(existing, key=lambda row: row.version)
                same_version = next((row for row in existing if row.version == version), None)
                if same_version is not None:
                    stored = {
                        "sample_order_id": same_version.sample_order_id,
                        "version": same_version.version,
                        "predecessor_version": same_version.predecessor_version,
                        "growing_area_id": same_version.growing_area_id,
                        "sample_date": same_version.sample_date,
                        "sample_type": same_version.sample_type,
                        "status": same_version.status,
                    }
                    if stored == wire:
                        raise _Refused(
                            "DUPLICATE_IMPORT",
                            f"sample_order_id {sample_order_id} version {version} already imported",
                            "sample_order_id",
                        )
                    raise _Refused(
                        "VERSION_CONFLICT",
                        f"sample_order_id {sample_order_id} version {version} is already stored with different "
                        f"wire values; corrections must arrive as version {latest.version + 1}",
                        "version",
                    )
                if version != latest.version + 1:
                    raise _Refused(
                        "VERSION_SEQUENCE_INVALID",
                        f"sample_order_id {sample_order_id} current version is {latest.version}; the next "
                        f"accepted version is {latest.version + 1}, got {version}",
                        "version",
                    )
                if predecessor_version != latest.version:
                    raise _Refused(
                        "PREDECESSOR_MISMATCH",
                        f"sample_order_id {sample_order_id} version {version} must name predecessor_version "
                        f"{latest.version}, got {predecessor_version}",
                        "predecessor_version",
                    )

            row = ReceivedSampleOrder(
                **wire,
                received_at=self.config.current_time,
                import_ordinal=self.config.import_seq + 1,
            )
            stale = self._stale_drafts(sample_order_id=sample_order_id)

            self.config.received_sample_orders[f"{sample_order_id}#v{version}"] = row
            self.config.import_seq = row.import_ordinal
            self._apply_drafts(stale)
            return {
                **wire,
                "current": True,
                "received_at": row.received_at,
            }
        except _Refused as refusal:
            return refusal.as_dict()

    @tool
    def list_sample_orders(
        self,
        sample_order_id: Optional[str] = None,
        growing_area_id: Optional[str] = None,
        status: Optional[str] = None,
        include_history: bool = False,
    ) -> dict:
        """List received authority sample orders with every wire field and currentness.

        Args:
            sample_order_id: Optional exact authority business ID filter.
            growing_area_id: Optional growing-area ID filter.
            status: Optional REQUESTED, COLLECTED or CANCELLED filter.
            include_history: When True return every received version; when False only current versions.

        Returns:
            An items list sorted by sample_order_id then version, each with the seven wire fields plus
            current, received_at, import_ordinal and linked_accession_ids, and a total count.
        """
        rows = list(self.config.received_sample_orders.values())
        current_versions: Dict[str, int] = {}
        for row in rows:
            current_versions[row.sample_order_id] = max(
                current_versions.get(row.sample_order_id, 0), row.version
            )
        selected = []
        for row in rows:
            if sample_order_id is not None and row.sample_order_id != sample_order_id:
                continue
            if growing_area_id is not None and row.growing_area_id != growing_area_id:
                continue
            if status is not None and row.status != status:
                continue
            is_current = row.version == current_versions[row.sample_order_id]
            if not include_history and not is_current:
                continue
            linked = sorted(
                {
                    accession.accession_id
                    for accession in self.config.accessions.values()
                    if accession.sample_order_id == row.sample_order_id
                    and accession.sample_order_version == row.version
                }
            )
            selected.append(
                {
                    "sample_order_id": row.sample_order_id,
                    "version": row.version,
                    "predecessor_version": row.predecessor_version,
                    "growing_area_id": row.growing_area_id,
                    "sample_date": row.sample_date,
                    "sample_type": row.sample_type,
                    "status": row.status,
                    "current": is_current,
                    "received_at": row.received_at,
                    "import_ordinal": row.import_ordinal,
                    "linked_accession_ids": linked,
                }
            )
        selected.sort(key=lambda item: (item["sample_order_id"], item["version"]))
        return {"items": selected, "total": len(selected)}

    # ---------------- bench: accessions ----------------
    @tool
    def record_sample_accession(
        self,
        sample_order_id: str,
        sample_order_version: int,
        disposition: Literal["ACCEPTED", "REJECTED"],
        received_at: str,
        transport_temperature_c: float,
        container_intact: bool,
        seal_intact: bool,
        custody_document_present: bool,
        sample_volume_ml: float,
        analyst_id: str,
        reason_code: Optional[str] = None,
    ) -> dict:
        """Record the laboratory's custody and suitability screening of one physically received water sample.

        Args:
            sample_order_id: Received authority business ID from list_sample_orders.
            sample_order_version: Exact current order version to act on.
            disposition: ACCEPTED or REJECTED.
            received_at: UTC ISO 8601 timestamp at which the sample reached the laboratory.
            transport_temperature_c: Transport temperature in degrees Celsius; acceptance requires 1.0 to 4.0.
            container_intact: Whether the container arrived intact.
            seal_intact: Whether the seal arrived intact.
            custody_document_present: Whether chain-of-custody documentation was present.
            sample_volume_ml: Received volume in millilitres; acceptance requires at least 55.5.
            analyst_id: Analyst from get_lab_reference who screened the sample.
            reason_code: Required for REJECTED (HOLDING_TIME_EXCEEDED, TEMPERATURE_EXCURSION,
                INSUFFICIENT_VOLUME, CONTAINER_DAMAGED, CUSTODY_DOCUMENT_MISSING, SAMPLE_ID_MISMATCH);
                omit or null for ACCEPTED.

        Returns:
            The full accession with version, receipt_lag_days, transport_qualifier and current, or an error
            envelope naming the suitability rule that refused the accession.
        """
        try:
            if not isinstance(sample_order_id, str) or not sample_order_id.strip():
                raise _Refused("INVALID_ARGUMENT", "sample_order_id must be a non-empty string", "sample_order_id")
            if not _is_int(sample_order_version) or sample_order_version < 1:
                raise _Refused(
                    "INVALID_ARGUMENT", "sample_order_version must be a positive integer", "sample_order_version"
                )
            order = self._latest(self.config.received_sample_orders, "sample_order_id", sample_order_id)
            if order is None:
                raise _Refused(
                    "ORDER_NOT_FOUND",
                    f"sample_order_id {sample_order_id!r} has not been imported; use import_sample_order or "
                    f"list_sample_orders first",
                    "sample_order_id",
                )
            if order.version != sample_order_version:
                raise _Refused(
                    "ORDER_VERSION_NOT_CURRENT",
                    f"sample_order_id {order.sample_order_id} version {order.version} is current; "
                    f"version {sample_order_version} cannot be accessioned",
                    "sample_order_version",
                )
            if order.status == "CANCELLED":
                raise _Refused(
                    "ORDER_CANCELLED",
                    f"sample_order_id {order.sample_order_id} version {order.version} is CANCELLED; the "
                    f"authority withdrew this request",
                    "sample_order_id",
                )
            if order.sample_type != "WATER":
                raise _Refused(
                    "SAMPLE_TYPE_NOT_SUPPORTED",
                    f"sample_order_id {order.sample_order_id} sample_type is {order.sample_type}; this "
                    f"water-quality console accessions WATER samples only",
                    "sample_order_id",
                )
            sample_date = _parse_calendar_date(order.sample_date, "sample_date")
            derived = self._validate_accession_fields(
                sample_date,
                received_at,
                transport_temperature_c,
                container_intact,
                seal_intact,
                custody_document_present,
                sample_volume_ml,
                disposition,
                reason_code,
            )
            self._require_analyst(
                analyst_id,
                ("SM_9221E_MPN_5TUBE_3DIL", "SM_9221E_MPN_A1_BROTH", "VP_PRESENCE"),
                self._local_date(_parse_timestamp(received_at, "received_at")),
            )
            for accession in self.config.accessions.values():
                if (
                    accession.sample_order_id == order.sample_order_id
                    and accession.sample_order_version == order.version
                ):
                    current = self._latest(self.config.accessions, "accession_id", accession.accession_id)
                    if current is not None and current.disposition != "VOID":
                        raise _Refused(
                            "ACCESSION_EXISTS",
                            f"sample_order_id {order.sample_order_id} version {order.version} already has "
                            f"accession {current.accession_id} version {current.version} with disposition "
                            f"{current.disposition}; amend or void it instead",
                            "sample_order_id",
                        )
            accession_id, seq = self._allocate_id(
                "ACC", "accession_seq", "accession_id", self.config.accessions
            )
            row = SampleAccession(
                accession_id=accession_id,
                version=1,
                predecessor_version=None,
                sample_order_id=order.sample_order_id,
                sample_order_version=order.version,
                growing_area_id=order.growing_area_id,
                sample_date=order.sample_date,
                sample_type=order.sample_type,
                received_at=derived["received_at"],
                transport_temperature_c=float(transport_temperature_c),
                container_intact=container_intact,
                seal_intact=seal_intact,
                custody_document_present=custody_document_present,
                sample_volume_ml=float(sample_volume_ml),
                analyst_id=analyst_id,
                disposition=disposition,
                reason_code=reason_code,
                receipt_lag_days=derived["receipt_lag_days"],
                transport_qualifier=derived["transport_qualifier"],
            )
            stale = self._stale_drafts(sample_order_id=order.sample_order_id)

            self.config.accessions[f"{accession_id}#v1"] = row
            self.config.accession_seq = seq
            self._apply_drafts(stale)
            return {**row.model_dump(), "current": True}
        except _Refused as refusal:
            return refusal.as_dict()

    @tool
    def amend_sample_accession(
        self,
        accession_id: str,
        action: Literal["CORRECT", "VOID"],
        disposition: Optional[Literal["ACCEPTED", "REJECTED"]] = None,
        received_at: Optional[str] = None,
        transport_temperature_c: Optional[float] = None,
        container_intact: Optional[bool] = None,
        seal_intact: Optional[bool] = None,
        custody_document_present: Optional[bool] = None,
        sample_volume_ml: Optional[float] = None,
        analyst_id: Optional[str] = None,
        reason_code: Optional[str] = None,
    ) -> dict:
        """Correct or void a sample accession, preserving the prior version read-only.

        Args:
            accession_id: Accession business ID from list_sample_accessions.
            action: CORRECT replaces the editable receipt fields in a new version; VOID retires the accession.
            disposition: For CORRECT only: ACCEPTED or REJECTED.
            received_at: For CORRECT only: corrected UTC receipt timestamp.
            transport_temperature_c: For CORRECT only: corrected transport temperature in degrees Celsius.
            container_intact: For CORRECT only: corrected container condition.
            seal_intact: For CORRECT only: corrected seal condition.
            custody_document_present: For CORRECT only: corrected chain-of-custody presence.
            sample_volume_ml: For CORRECT only: corrected sample volume in millilitres.
            analyst_id: For CORRECT only: analyst making the correction.
            reason_code: For CORRECT with disposition REJECTED: required rejection reason code.

        Returns:
            The new accession version with predecessor_version and current=true, or an error envelope;
            corrections that fail suitability re-validation leave state unchanged.
        """
        try:
            if not isinstance(accession_id, str) or not accession_id.strip():
                raise _Refused("INVALID_ARGUMENT", "accession_id must be a non-empty string", "accession_id")
            if action not in ("CORRECT", "VOID"):
                raise _Refused("INVALID_ARGUMENT", f"action {action!r} must be CORRECT or VOID", "action")
            if disposition is not None and disposition not in ("ACCEPTED", "REJECTED"):
                raise _Refused(
                    "INVALID_ARGUMENT",
                    f"disposition {disposition!r} must be ACCEPTED or REJECTED when supplied",
                    "disposition",
                )
            if reason_code is not None and reason_code not in REJECTION_REASON_CODES:
                raise _Refused(
                    "INVALID_ARGUMENT",
                    f"reason_code {reason_code!r} must be one of {', '.join(REJECTION_REASON_CODES)} or null",
                    "reason_code",
                )
            if transport_temperature_c is not None:
                _require_finite_number(transport_temperature_c, "transport_temperature_c")
            if sample_volume_ml is not None:
                _require_finite_number(sample_volume_ml, "sample_volume_ml")
            for flag_name, flag_value in (
                ("container_intact", container_intact),
                ("seal_intact", seal_intact),
                ("custody_document_present", custody_document_present),
            ):
                if flag_value is not None and not isinstance(flag_value, bool):
                    raise _Refused(
                        "INVALID_ARGUMENT", f"{flag_name} must be a boolean when supplied", flag_name
                    )
            if analyst_id is not None and not isinstance(analyst_id, str):
                raise _Refused("INVALID_ARGUMENT", "analyst_id must be a string when supplied", "analyst_id")
            if received_at is not None:
                _parse_timestamp(received_at, "received_at")
            current = self._latest(self.config.accessions, "accession_id", accession_id)
            if current is None:
                raise _Refused(
                    "ACCESSION_NOT_FOUND", f"accession_id {accession_id!r} is not a known accession", "accession_id"
                )
            if current.disposition == "VOID":
                raise _Refused(
                    "ACCESSION_VOID",
                    f"accession_id {accession_id} version {current.version} is VOID, which is terminal",
                    "accession_id",
                )
            if action == "VOID":
                row = SampleAccession(
                    **{
                        **current.model_dump(),
                        "version": current.version + 1,
                        "predecessor_version": current.version,
                        "disposition": "VOID",
                    }
                )
            else:
                missing = [
                    name
                    for name, value in (
                        ("disposition", disposition),
                        ("received_at", received_at),
                        ("transport_temperature_c", transport_temperature_c),
                        ("container_intact", container_intact),
                        ("seal_intact", seal_intact),
                        ("custody_document_present", custody_document_present),
                        ("sample_volume_ml", sample_volume_ml),
                        ("analyst_id", analyst_id),
                    )
                    if value is None
                ]
                if missing:
                    raise _Refused(
                        "INVALID_ARGUMENT",
                        f"action CORRECT requires {', '.join(missing)}",
                        missing[0],
                    )
                sample_date = _parse_calendar_date(current.sample_date, "sample_date")
                derived = self._validate_accession_fields(
                    sample_date,
                    received_at,
                    transport_temperature_c,
                    container_intact,
                    seal_intact,
                    custody_document_present,
                    sample_volume_ml,
                    disposition,
                    reason_code,
                )
                self._require_analyst(
                    analyst_id,
                    ("SM_9221E_MPN_5TUBE_3DIL", "SM_9221E_MPN_A1_BROTH", "VP_PRESENCE"),
                    self._local_date(_parse_timestamp(received_at, "received_at")),
                )
                received_moment = _parse_timestamp(derived["received_at"], "received_at")
                for measurement in self.config.coliform_measurements.values():
                    if measurement.accession_id != current.accession_id:
                        continue
                    if received_moment > _parse_timestamp(measurement.incubation_start, "incubation_start"):
                        raise _Refused(
                            "RECEIPT_AFTER_EVIDENCE",
                            f"received_at {received_at!r} is later than incubation_start "
                            f"{measurement.incubation_start} of linked coliform measurement "
                            f"{measurement.measurement_id} version {measurement.version}; the corrected "
                            f"receipt cannot follow the bench work it supports",
                            "received_at",
                        )
                for observation in self.config.vibrio_observations.values():
                    if observation.accession_id != current.accession_id:
                        continue
                    if received_moment > _parse_timestamp(observation.observed_at, "observed_at"):
                        raise _Refused(
                            "RECEIPT_AFTER_EVIDENCE",
                            f"received_at {received_at!r} is later than observed_at "
                            f"{observation.observed_at} of linked Vibrio observation "
                            f"{observation.observation_id} version {observation.version}; the corrected "
                            f"receipt cannot follow the bench work it supports",
                            "received_at",
                        )
                row = SampleAccession(
                    **{
                        **current.model_dump(),
                        "version": current.version + 1,
                        "predecessor_version": current.version,
                        "received_at": derived["received_at"],
                        "transport_temperature_c": float(transport_temperature_c),
                        "container_intact": container_intact,
                        "seal_intact": seal_intact,
                        "custody_document_present": custody_document_present,
                        "sample_volume_ml": float(sample_volume_ml),
                        "analyst_id": analyst_id,
                        "disposition": disposition,
                        "reason_code": reason_code,
                        "receipt_lag_days": derived["receipt_lag_days"],
                        "transport_qualifier": derived["transport_qualifier"],
                    }
                )
            stale = self._stale_drafts(sample_order_id=row.sample_order_id, accession_id=row.accession_id)

            self.config.accessions[f"{row.accession_id}#v{row.version}"] = row
            self._apply_drafts(stale)
            return {**row.model_dump(), "current": True}
        except _Refused as refusal:
            return refusal.as_dict()

    # ---------------- bench: coliform measurements ----------------
    @tool
    def record_coliform_measurement(
        self,
        accession_id: str,
        method_code: Literal["SM_9221E_MPN_5TUBE_3DIL", "SM_9221E_MPN_A1_BROTH"],
        positives_10_ml: int,
        positives_1_ml: int,
        positives_0_1_ml: int,
        stage: Literal["PRESUMPTIVE", "CONFIRMED"],
        incubation_start: str,
        incubation_end: str,
        analyst_id: str,
        qc_batch_id: Optional[str] = None,
    ) -> dict:
        """Record the 5-tube/3-dilution fecal-coliform examination and resolve its integer MPN per 100 mL.

        Args:
            accession_id: Current ACCEPTED WATER accession from list_sample_accessions.
            method_code: SM_9221E_MPN_5TUBE_3DIL or SM_9221E_MPN_A1_BROTH; mTEC CFU methods are refused.
            positives_10_ml: Positive tubes at the 10 mL dilution, integer 0 to 5.
            positives_1_ml: Positive tubes at the 1.0 mL dilution, integer 0 to 5.
            positives_0_1_ml: Positive tubes at the 0.1 mL dilution, integer 0 to 5.
            stage: PRESUMPTIVE (24 h reading) or CONFIRMED (completed confirmation).
            incubation_start: UTC ISO 8601 incubation start; not earlier than the accession receipt.
            incubation_end: UTC ISO 8601 incubation end; not later than the laboratory clock.
            analyst_id: Analyst qualified for the method, from get_lab_reference.
            qc_batch_id: Required for CONFIRMED (current PASS batch); optional for PRESUMPTIVE.

        Returns:
            The full measurement with the derived mpn_per_100_ml and current=true, or an error envelope
            (MEASUREMENT_EXISTS, MPN_NOT_REPORTABLE, METHOD_NOT_REPORTABLE, QC_BATCH_NOT_PASS).
        """
        try:
            accession = self._latest(self.config.accessions, "accession_id", accession_id)
            if accession is None:
                raise _Refused(
                    "ACCESSION_NOT_FOUND", f"accession_id {accession_id!r} is not a known accession", "accession_id"
                )
            if accession.disposition != "ACCEPTED":
                raise _Refused(
                    "ACCESSION_NOT_ACCEPTED",
                    f"accession_id {accession_id!r} version {accession.version} disposition is "
                    f"{accession.disposition}; only an ACCEPTED accession can be examined",
                    "accession_id",
                )
            if accession.sample_type != "WATER":
                raise _Refused(
                    "SAMPLE_TYPE_NOT_SUPPORTED",
                    f"accession_id {accession_id!r} sample_type is {accession.sample_type}; only WATER is examined",
                    "accession_id",
                )
            for measurement in self.config.coliform_measurements.values():
                if measurement.accession_id != accession.accession_id:
                    continue
                current = self._latest(
                    self.config.coliform_measurements, "measurement_id", measurement.measurement_id
                )
                if current is not None and current.status == "ACTIVE":
                    raise _Refused(
                        "MEASUREMENT_EXISTS",
                        f"accession_id {accession.accession_id} already has ACTIVE coliform measurement "
                        f"{current.measurement_id} version {current.version}; use amend_coliform_measurement",
                        "accession_id",
                    )
            if stage not in ("PRESUMPTIVE", "CONFIRMED"):
                raise _Refused(
                    "INVALID_ARGUMENT", f"stage {stage!r} must be PRESUMPTIVE or CONFIRMED", "stage"
                )
            mpn = self._validate_mpn(method_code, positives_10_ml, positives_1_ml, positives_0_1_ml)
            start_iso, end_iso = self._measurement_now(incubation_start, incubation_end, accession)
            qc_batch = None
            if stage == "CONFIRMED":
                if qc_batch_id is None:
                    raise _Refused(
                        "QC_REQUIRED",
                        "a CONFIRMED measurement requires qc_batch_id naming a current PASS QC batch",
                        "qc_batch_id",
                    )
                qc_batch = self._require_current_pass_qc(qc_batch_id)
            elif qc_batch_id is not None:
                qc_batch = self._require_current_pass_qc(qc_batch_id)
            self._require_analyst(
                analyst_id,
                (method_code,),
                self._local_date(_parse_timestamp(end_iso, "incubation_end")),
            )
            measurement_id, seq = self._allocate_id(
                "COL", "measurement_seq", "measurement_id", self.config.coliform_measurements
            )
            row = ColiformMeasurement(
                measurement_id=measurement_id,
                version=1,
                predecessor_version=None,
                accession_id=accession.accession_id,
                method_code=method_code,
                positives_10_ml=positives_10_ml,
                positives_1_ml=positives_1_ml,
                positives_0_1_ml=positives_0_1_ml,
                mpn_per_100_ml=mpn,
                stage=stage,
                incubation_start=start_iso,
                incubation_end=end_iso,
                analyst_id=analyst_id,
                qc_batch_id=qc_batch.qc_batch_id if qc_batch is not None else None,
                status="ACTIVE",
            )
            stale = self._stale_drafts(
                sample_order_id=accession.sample_order_id, accession_id=accession.accession_id
            )

            self.config.coliform_measurements[f"{measurement_id}#v1"] = row
            self.config.measurement_seq = seq
            self._apply_drafts(stale)
            return {**row.model_dump(), "current": True}
        except _Refused as refusal:
            return refusal.as_dict()

    @tool
    def amend_coliform_measurement(
        self,
        measurement_id: str,
        action: Literal["CORRECT", "VOID"],
        method_code: Optional[Literal["SM_9221E_MPN_5TUBE_3DIL", "SM_9221E_MPN_A1_BROTH"]] = None,
        positives_10_ml: Optional[int] = None,
        positives_1_ml: Optional[int] = None,
        positives_0_1_ml: Optional[int] = None,
        stage: Optional[Literal["PRESUMPTIVE", "CONFIRMED"]] = None,
        incubation_start: Optional[str] = None,
        incubation_end: Optional[str] = None,
        analyst_id: Optional[str] = None,
        qc_batch_id: Optional[str] = None,
    ) -> dict:
        """Correct or void a coliform measurement, preserving every prior version read-only.

        Args:
            measurement_id: Measurement business ID from list_sample_accessions.
            action: CORRECT replaces the bench values in a new version; VOID retires the measurement.
            method_code: For CORRECT only: SM_9221E_MPN_5TUBE_3DIL or SM_9221E_MPN_A1_BROTH.
            positives_10_ml: For CORRECT only: positive tubes at 10 mL, integer 0 to 5.
            positives_1_ml: For CORRECT only: positive tubes at 1.0 mL, integer 0 to 5.
            positives_0_1_ml: For CORRECT only: positive tubes at 0.1 mL, integer 0 to 5.
            stage: For CORRECT only: PRESUMPTIVE or CONFIRMED.
            incubation_start: For CORRECT only: corrected UTC incubation start.
            incubation_end: For CORRECT only: corrected UTC incubation end.
            analyst_id: For CORRECT only: qualified analyst making the correction.
            qc_batch_id: For CORRECT with CONFIRMED stage: current PASS QC batch.

        Returns:
            The new measurement version with the re-derived mpn_per_100_ml and current=true, or an error
            envelope; a refused correction leaves state unchanged and unsent drafts untouched.
        """
        try:
            current = self._latest(self.config.coliform_measurements, "measurement_id", measurement_id)
            if current is None:
                raise _Refused(
                    "MEASUREMENT_NOT_FOUND",
                    f"measurement_id {measurement_id!r} is not a known coliform measurement",
                    "measurement_id",
                )
            if current.status == "VOID":
                raise _Refused(
                    "MEASUREMENT_VOID",
                    f"measurement_id {measurement_id} version {current.version} is VOID, which is terminal",
                    "measurement_id",
                )
            if action not in ("CORRECT", "VOID"):
                raise _Refused("INVALID_ARGUMENT", f"action {action!r} must be CORRECT or VOID", "action")
            if method_code is not None and method_code not in MPN_METHOD_CODES:
                raise _Refused(
                    "METHOD_NOT_REPORTABLE",
                    f"method_code {method_code!r} cannot report an integer fecal_coliform_mpn; use "
                    f"{' or '.join(MPN_METHOD_CODES)} (MTEC_MF_CFU counts are refused)",
                    "method_code",
                )
            if stage is not None and stage not in ("PRESUMPTIVE", "CONFIRMED"):
                raise _Refused(
                    "INVALID_ARGUMENT", f"stage {stage!r} must be PRESUMPTIVE or CONFIRMED when supplied", "stage"
                )
            for count_name, count_value in (
                ("positives_10_ml", positives_10_ml),
                ("positives_1_ml", positives_1_ml),
                ("positives_0_1_ml", positives_0_1_ml),
            ):
                if count_value is not None and (
                    not _is_int(count_value) or count_value < 0 or count_value > _TUBES_PER_DILUTION
                ):
                    raise _Refused(
                        "INVALID_TUBE_COUNT",
                        f"{count_name} must be an integer from 0 to {_TUBES_PER_DILUTION}, got {count_value!r}",
                        count_name,
                    )
            if analyst_id is not None and not isinstance(analyst_id, str):
                raise _Refused("INVALID_ARGUMENT", "analyst_id must be a string when supplied", "analyst_id")
            for stamp_name, stamp_value in (
                ("incubation_start", incubation_start),
                ("incubation_end", incubation_end),
            ):
                if stamp_value is not None:
                    _parse_timestamp(stamp_value, stamp_name)
            accession = self._latest(self.config.accessions, "accession_id", current.accession_id)
            if action == "VOID":
                row = ColiformMeasurement(
                    **{
                        **current.model_dump(),
                        "version": current.version + 1,
                        "predecessor_version": current.version,
                        "status": "VOID",
                    }
                )
            else:
                missing = [
                    name
                    for name, value in (
                        ("method_code", method_code),
                        ("positives_10_ml", positives_10_ml),
                        ("positives_1_ml", positives_1_ml),
                        ("positives_0_1_ml", positives_0_1_ml),
                        ("stage", stage),
                        ("incubation_start", incubation_start),
                        ("incubation_end", incubation_end),
                        ("analyst_id", analyst_id),
                    )
                    if value is None
                ]
                if missing:
                    raise _Refused(
                        "INVALID_ARGUMENT", f"action CORRECT requires {', '.join(missing)}", missing[0]
                    )
                if stage not in ("PRESUMPTIVE", "CONFIRMED"):
                    raise _Refused(
                        "INVALID_ARGUMENT", f"stage {stage!r} must be PRESUMPTIVE or CONFIRMED", "stage"
                    )
                mpn = self._validate_mpn(method_code, positives_10_ml, positives_1_ml, positives_0_1_ml)
                if accession is None:
                    raise _Refused(
                        "ACCESSION_NOT_FOUND",
                        f"accession_id {current.accession_id!r} linked to measurement_id {measurement_id} "
                        f"is not a known accession",
                        "measurement_id",
                    )
                start_iso, end_iso = self._measurement_now(incubation_start, incubation_end, accession)
                qc_batch = None
                if stage == "CONFIRMED":
                    if qc_batch_id is None:
                        raise _Refused(
                            "QC_REQUIRED",
                            "a CONFIRMED measurement requires qc_batch_id naming a current PASS QC batch",
                            "qc_batch_id",
                        )
                    qc_batch = self._require_current_pass_qc(qc_batch_id)
                elif qc_batch_id is not None:
                    qc_batch = self._require_current_pass_qc(qc_batch_id)
                self._require_analyst(
                    analyst_id, (method_code,), self._local_date(_parse_timestamp(end_iso, "incubation_end"))
                )
                row = ColiformMeasurement(
                    **{
                        **current.model_dump(),
                        "version": current.version + 1,
                        "predecessor_version": current.version,
                        "method_code": method_code,
                        "positives_10_ml": positives_10_ml,
                        "positives_1_ml": positives_1_ml,
                        "positives_0_1_ml": positives_0_1_ml,
                        "mpn_per_100_ml": mpn,
                        "stage": stage,
                        "incubation_start": start_iso,
                        "incubation_end": end_iso,
                        "analyst_id": analyst_id,
                        "qc_batch_id": qc_batch.qc_batch_id if qc_batch is not None else None,
                        "status": "ACTIVE",
                    }
                )
            sample_order_id = accession.sample_order_id if accession is not None else None
            stale = self._stale_drafts(
                sample_order_id=sample_order_id, accession_id=row.accession_id
            )

            self.config.coliform_measurements[f"{row.measurement_id}#v{row.version}"] = row
            self._apply_drafts(stale)
            return {**row.model_dump(), "current": True}
        except _Refused as refusal:
            return refusal.as_dict()

    # ---------------- bench: Vibrio observations ----------------
    @tool
    def record_vibrio_observation(
        self,
        accession_id: str,
        present: bool,
        stage: Literal["PRESUMPTIVE", "CONFIRMED"],
        analyst_id: str,
        observed_at: str,
    ) -> dict:
        """Record the Vibrio parahaemolyticus presence/absence determination for an accepted water accession.

        Args:
            accession_id: Current ACCEPTED WATER accession from list_sample_accessions.
            present: True when V. parahaemolyticus was detected; the wire carries only this boolean.
            stage: PRESUMPTIVE or CONFIRMED; a FINAL result requires CONFIRMED.
            analyst_id: Analyst qualified for VP_PRESENCE, from get_lab_reference.
            observed_at: UTC ISO 8601 completion timestamp; not earlier than receipt and not later than now.

        Returns:
            The full observation with method_code VP_PRESENCE and current=true, or an error envelope
            (VIBRIO_OBSERVATION_EXISTS, ACCESSION_NOT_ACCEPTED, ANALYST_NOT_QUALIFIED).
        """
        try:
            accession = self._latest(self.config.accessions, "accession_id", accession_id)
            if accession is None:
                raise _Refused(
                    "ACCESSION_NOT_FOUND", f"accession_id {accession_id!r} is not a known accession", "accession_id"
                )
            if accession.disposition != "ACCEPTED":
                raise _Refused(
                    "ACCESSION_NOT_ACCEPTED",
                    f"accession_id {accession_id!r} version {accession.version} disposition is "
                    f"{accession.disposition}; only an ACCEPTED accession can be examined",
                    "accession_id",
                )
            if accession.sample_type != "WATER":
                raise _Refused(
                    "SAMPLE_TYPE_NOT_SUPPORTED",
                    f"accession_id {accession_id!r} sample_type is {accession.sample_type}; only WATER is examined",
                    "accession_id",
                )
            if not isinstance(present, bool):
                raise _Refused("INVALID_ARGUMENT", "present must be a boolean", "present")
            if stage not in ("PRESUMPTIVE", "CONFIRMED"):
                raise _Refused("INVALID_ARGUMENT", f"stage {stage!r} must be PRESUMPTIVE or CONFIRMED", "stage")
            observed = _parse_timestamp(observed_at, "observed_at")
            received = _parse_timestamp(accession.received_at, "received_at")
            if observed < received:
                raise _Refused(
                    "INVALID_ARGUMENT",
                    f"observed_at {observed_at!r} is earlier than the accession received_at {accession.received_at}",
                    "observed_at",
                )
            if observed > self._now:
                raise _Refused(
                    "INVALID_ARGUMENT",
                    f"observed_at {observed_at!r} is later than the laboratory clock {self.config.current_time}",
                    "observed_at",
                )
            self._require_analyst(analyst_id, ("VP_PRESENCE",), self._local_date(observed))
            for observation in self.config.vibrio_observations.values():
                if observation.accession_id != accession.accession_id:
                    continue
                current = self._latest(
                    self.config.vibrio_observations, "observation_id", observation.observation_id
                )
                if current is not None and current.status == "ACTIVE":
                    raise _Refused(
                        "VIBRIO_OBSERVATION_EXISTS",
                        f"accession_id {accession.accession_id} already has ACTIVE Vibrio observation "
                        f"{current.observation_id} version {current.version}; use amend_vibrio_observation",
                        "accession_id",
                    )
            observation_id, seq = self._allocate_id(
                "VP", "vibrio_seq", "observation_id", self.config.vibrio_observations
            )
            row = VibrioObservation(
                observation_id=observation_id,
                version=1,
                predecessor_version=None,
                accession_id=accession.accession_id,
                present=present,
                method_code="VP_PRESENCE",
                stage=stage,
                analyst_id=analyst_id,
                observed_at=observed.isoformat(),
                status="ACTIVE",
            )
            stale = self._stale_drafts(
                sample_order_id=accession.sample_order_id, accession_id=accession.accession_id
            )

            self.config.vibrio_observations[f"{observation_id}#v1"] = row
            self.config.vibrio_seq = seq
            self._apply_drafts(stale)
            return {**row.model_dump(), "current": True}
        except _Refused as refusal:
            return refusal.as_dict()

    @tool
    def amend_vibrio_observation(
        self,
        observation_id: str,
        action: Literal["CORRECT", "VOID"],
        present: Optional[bool] = None,
        stage: Optional[Literal["PRESUMPTIVE", "CONFIRMED"]] = None,
        analyst_id: Optional[str] = None,
        observed_at: Optional[str] = None,
    ) -> dict:
        """Correct or void a Vibrio presence observation, preserving prior versions read-only.

        Args:
            observation_id: Observation business ID from list_sample_accessions.
            action: CORRECT replaces the determination in a new version; VOID retires the observation.
            present: For CORRECT only: corrected presence boolean.
            stage: For CORRECT only: PRESUMPTIVE or CONFIRMED.
            analyst_id: For CORRECT only: qualified analyst making the correction.
            observed_at: For CORRECT only: corrected UTC completion timestamp.

        Returns:
            The new observation version with predecessor_version and current=true, or an error envelope;
            a refused correction leaves state and unsent drafts unchanged.
        """
        try:
            current = self._latest(self.config.vibrio_observations, "observation_id", observation_id)
            if current is None:
                raise _Refused(
                    "VIBRIO_OBSERVATION_NOT_FOUND",
                    f"observation_id {observation_id!r} is not a known Vibrio observation",
                    "observation_id",
                )
            if current.status == "VOID":
                raise _Refused(
                    "VIBRIO_OBSERVATION_VOID",
                    f"observation_id {observation_id} version {current.version} is VOID, which is terminal",
                    "observation_id",
                )
            if action not in ("CORRECT", "VOID"):
                raise _Refused("INVALID_ARGUMENT", f"action {action!r} must be CORRECT or VOID", "action")
            if stage is not None and stage not in ("PRESUMPTIVE", "CONFIRMED"):
                raise _Refused(
                    "INVALID_ARGUMENT", f"stage {stage!r} must be PRESUMPTIVE or CONFIRMED when supplied", "stage"
                )
            if present is not None and not isinstance(present, bool):
                raise _Refused("INVALID_ARGUMENT", "present must be a boolean when supplied", "present")
            if analyst_id is not None and not isinstance(analyst_id, str):
                raise _Refused("INVALID_ARGUMENT", "analyst_id must be a string when supplied", "analyst_id")
            if observed_at is not None:
                _parse_timestamp(observed_at, "observed_at")
            if action == "VOID":
                row = VibrioObservation(
                    **{
                        **current.model_dump(),
                        "version": current.version + 1,
                        "predecessor_version": current.version,
                        "status": "VOID",
                    }
                )
            else:
                missing = [
                    name
                    for name, value in (
                        ("present", present),
                        ("stage", stage),
                        ("analyst_id", analyst_id),
                        ("observed_at", observed_at),
                    )
                    if value is None
                ]
                if missing:
                    raise _Refused(
                        "INVALID_ARGUMENT", f"action CORRECT requires {', '.join(missing)}", missing[0]
                    )
                if not isinstance(present, bool):
                    raise _Refused("INVALID_ARGUMENT", "present must be a boolean", "present")
                if stage not in ("PRESUMPTIVE", "CONFIRMED"):
                    raise _Refused(
                        "INVALID_ARGUMENT", f"stage {stage!r} must be PRESUMPTIVE or CONFIRMED", "stage"
                    )
                observed = _parse_timestamp(observed_at, "observed_at")
                if observed > self._now:
                    raise _Refused(
                        "INVALID_ARGUMENT",
                        f"observed_at {observed_at!r} is later than the laboratory clock {self.config.current_time}",
                        "observed_at",
                    )
                accession = self._latest(self.config.accessions, "accession_id", current.accession_id)
                if accession is None:
                    raise _Refused(
                        "ACCESSION_NOT_FOUND",
                        f"accession_id {current.accession_id!r} linked to observation_id {observation_id} "
                        f"is not a known accession",
                        "observation_id",
                    )
                if observed < _parse_timestamp(accession.received_at, "received_at"):
                    raise _Refused(
                        "OBSERVED_BEFORE_RECEIPT",
                        f"observed_at {observed_at!r} is earlier than the linked accession received_at "
                        f"{accession.received_at}; a corrected completion time cannot precede receipt",
                        "observed_at",
                    )
                self._require_analyst(analyst_id, ("VP_PRESENCE",), self._local_date(observed))
                row = VibrioObservation(
                    **{
                        **current.model_dump(),
                        "version": current.version + 1,
                        "predecessor_version": current.version,
                        "present": present,
                        "stage": stage,
                        "analyst_id": analyst_id,
                        "observed_at": observed.isoformat(),
                        "status": "ACTIVE",
                    }
                )
            accession = self._latest(self.config.accessions, "accession_id", row.accession_id)
            sample_order_id = accession.sample_order_id if accession is not None else None
            stale = self._stale_drafts(sample_order_id=sample_order_id, accession_id=row.accession_id)

            self.config.vibrio_observations[f"{row.observation_id}#v{row.version}"] = row
            self._apply_drafts(stale)
            return {**row.model_dump(), "current": True}
        except _Refused as refusal:
            return refusal.as_dict()

    # ---------------- bench: QC batches ----------------
    def _validate_qc_fields(
        self,
        medium_lot,
        positive_control_pass,
        negative_control_pass,
        sterility_control_pass,
        duplicate_analysis_performed,
        analyst_id,
        incubation_start,
        incubation_end,
    ) -> dict:
        if not isinstance(medium_lot, str) or not medium_lot.strip():
            raise _Refused("INVALID_ARGUMENT", "medium_lot must be a non-empty string", "medium_lot")
        for name, value in (
            ("positive_control_pass", positive_control_pass),
            ("negative_control_pass", negative_control_pass),
            ("sterility_control_pass", sterility_control_pass),
            ("duplicate_analysis_performed", duplicate_analysis_performed),
        ):
            if not isinstance(value, bool):
                raise _Refused("INVALID_ARGUMENT", f"{name} must be a boolean", name)
        start = _parse_timestamp(incubation_start, "incubation_start")
        end = _parse_timestamp(incubation_end, "incubation_end")
        if end <= start:
            raise _Refused(
                "INVALID_ARGUMENT",
                f"incubation_end {incubation_end!r} must be later than incubation_start {incubation_start!r}",
                "incubation_end",
            )
        if end > self._now:
            raise _Refused(
                "INVALID_ARGUMENT",
                f"incubation_end {incubation_end!r} is later than the laboratory clock {self.config.current_time}",
                "incubation_end",
            )
        self._require_analyst(analyst_id, MPN_METHOD_CODES, self._local_date(end))
        passed = (
            positive_control_pass
            and negative_control_pass
            and sterility_control_pass
            and duplicate_analysis_performed
        )
        return {
            "incubation_start": start.isoformat(),
            "incubation_end": end.isoformat(),
            "result": "PASS" if passed else "FAIL",
        }

    @tool
    def record_qc_batch(
        self,
        medium_lot: str,
        positive_control_pass: bool,
        negative_control_pass: bool,
        sterility_control_pass: bool,
        duplicate_analysis_performed: bool,
        analyst_id: str,
        incubation_start: str,
        incubation_end: str,
    ) -> dict:
        """Create the QC batch that gates confirmed coliform measurement and final reporting.

        Args:
            medium_lot: Medium lot identifier used for the batch.
            positive_control_pass: Whether the positive control passed.
            negative_control_pass: Whether the negative control passed.
            sterility_control_pass: Whether the uninoculated sterility tube passed.
            duplicate_analysis_performed: Whether the required duplicate analysis was performed.
            analyst_id: Analyst qualified for an MPN coliform method, from get_lab_reference.
            incubation_start: UTC ISO 8601 QC incubation start.
            incubation_end: UTC ISO 8601 QC incubation end; not later than the laboratory clock.

        Returns:
            The full QC batch with the derived result (PASS only when all three controls pass and the
            duplicate was performed) and current=true, or an error envelope.
        """
        try:
            derived = self._validate_qc_fields(
                medium_lot,
                positive_control_pass,
                negative_control_pass,
                sterility_control_pass,
                duplicate_analysis_performed,
                analyst_id,
                incubation_start,
                incubation_end,
            )
            qc_batch_id, seq = self._allocate_id("QC", "qc_seq", "qc_batch_id", self.config.qc_batches)
            row = QualityControlBatch(
                qc_batch_id=qc_batch_id,
                version=1,
                predecessor_version=None,
                medium_lot=medium_lot,
                positive_control_pass=positive_control_pass,
                negative_control_pass=negative_control_pass,
                sterility_control_pass=sterility_control_pass,
                duplicate_analysis_performed=duplicate_analysis_performed,
                analyst_id=analyst_id,
                incubation_start=derived["incubation_start"],
                incubation_end=derived["incubation_end"],
                result=derived["result"],
                created_at=self.config.current_time,
            )
            self.config.qc_batches[f"{qc_batch_id}#v1"] = row
            self.config.qc_seq = seq
            return {**row.model_dump(), "current": True}
        except _Refused as refusal:
            return refusal.as_dict()

    @tool
    def amend_qc_batch(
        self,
        qc_batch_id: str,
        action: Literal["CORRECT", "VOID"],
        medium_lot: Optional[str] = None,
        positive_control_pass: Optional[bool] = None,
        negative_control_pass: Optional[bool] = None,
        sterility_control_pass: Optional[bool] = None,
        duplicate_analysis_performed: Optional[bool] = None,
        analyst_id: Optional[str] = None,
        incubation_start: Optional[str] = None,
        incubation_end: Optional[str] = None,
    ) -> dict:
        """Correct or void a QC batch, re-deriving PASS/FAIL and visibly invalidating drafts that used it.

        Args:
            qc_batch_id: QC batch business ID from list_qc_batches.
            action: CORRECT replaces the QC fields in a new version; VOID retires the batch.
            medium_lot: For CORRECT only: corrected medium lot.
            positive_control_pass: For CORRECT only: corrected positive-control outcome.
            negative_control_pass: For CORRECT only: corrected negative-control outcome.
            sterility_control_pass: For CORRECT only: corrected sterility-tube outcome.
            duplicate_analysis_performed: For CORRECT only: corrected duplicate-analysis flag.
            analyst_id: For CORRECT only: qualified analyst making the correction.
            incubation_start: For CORRECT only: corrected UTC QC incubation start.
            incubation_end: For CORRECT only: corrected UTC QC incubation end.

        Returns:
            The new QC version with the re-derived result and current=true, or an error envelope; unsent
            drafts that referenced the batch become STALE.
        """
        try:
            current = self._latest(self.config.qc_batches, "qc_batch_id", qc_batch_id)
            if current is None:
                raise _Refused(
                    "QC_BATCH_NOT_FOUND", f"qc_batch_id {qc_batch_id!r} is not a known QC batch", "qc_batch_id"
                )
            if current.result == "VOID":
                raise _Refused(
                    "QC_BATCH_VOID",
                    f"qc_batch_id {qc_batch_id} version {current.version} is VOID, which is terminal",
                    "qc_batch_id",
                )
            if action not in ("CORRECT", "VOID"):
                raise _Refused("INVALID_ARGUMENT", f"action {action!r} must be CORRECT or VOID", "action")
            if action == "VOID":
                row = QualityControlBatch(
                    **{
                        **current.model_dump(),
                        "version": current.version + 1,
                        "predecessor_version": current.version,
                        "result": "VOID",
                    }
                )
            else:
                missing = [
                    name
                    for name, value in (
                        ("medium_lot", medium_lot),
                        ("positive_control_pass", positive_control_pass),
                        ("negative_control_pass", negative_control_pass),
                        ("sterility_control_pass", sterility_control_pass),
                        ("duplicate_analysis_performed", duplicate_analysis_performed),
                        ("analyst_id", analyst_id),
                        ("incubation_start", incubation_start),
                        ("incubation_end", incubation_end),
                    )
                    if value is None
                ]
                if missing:
                    raise _Refused(
                        "INVALID_ARGUMENT", f"action CORRECT requires {', '.join(missing)}", missing[0]
                    )
                derived = self._validate_qc_fields(
                    medium_lot,
                    positive_control_pass,
                    negative_control_pass,
                    sterility_control_pass,
                    duplicate_analysis_performed,
                    analyst_id,
                    incubation_start,
                    incubation_end,
                )
                row = QualityControlBatch(
                    **{
                        **current.model_dump(),
                        "version": current.version + 1,
                        "predecessor_version": current.version,
                        "medium_lot": medium_lot,
                        "positive_control_pass": positive_control_pass,
                        "negative_control_pass": negative_control_pass,
                        "sterility_control_pass": sterility_control_pass,
                        "duplicate_analysis_performed": duplicate_analysis_performed,
                        "analyst_id": analyst_id,
                        "incubation_start": derived["incubation_start"],
                        "incubation_end": derived["incubation_end"],
                        "result": derived["result"],
                    }
                )
            stale = self._stale_drafts(qc_batch_id=row.qc_batch_id)

            self.config.qc_batches[f"{row.qc_batch_id}#v{row.version}"] = row
            self._apply_drafts(stale)
            return {**row.model_dump(), "current": True}
        except _Refused as refusal:
            return refusal.as_dict()

    @tool
    def list_qc_batches(
        self,
        qc_batch_id: Optional[str] = None,
        result: Optional[str] = None,
        analyst_id: Optional[str] = None,
        include_history: bool = False,
    ) -> dict:
        """List QC batches, including failed and voided records, newest version per business ID by default.

        Args:
            qc_batch_id: Optional exact QC batch business ID filter.
            result: Optional PASS, FAIL or VOID filter.
            analyst_id: Optional analyst ID filter.
            include_history: When True return every QC version; when False only current versions.

        Returns:
            An items list sorted by qc_batch_id then version, each with every QC field plus current and
            linked_measurement_ids, and a total count.
        """
        rows = list(self.config.qc_batches.values())
        current_versions: Dict[str, int] = {}
        for row in rows:
            current_versions[row.qc_batch_id] = max(current_versions.get(row.qc_batch_id, 0), row.version)
        current_measurement_ids: Dict[str, List[str]] = {}
        for measurement in self.config.coliform_measurements.values():
            current = self._latest(
                self.config.coliform_measurements, "measurement_id", measurement.measurement_id
            )
            if current is None or current.version != measurement.version:
                continue
            if current.qc_batch_id:
                current_measurement_ids.setdefault(current.qc_batch_id, []).append(current.measurement_id)
        selected = []
        for row in rows:
            if qc_batch_id is not None and row.qc_batch_id != qc_batch_id:
                continue
            if result is not None and row.result != result:
                continue
            if analyst_id is not None and row.analyst_id != analyst_id:
                continue
            is_current = row.version == current_versions[row.qc_batch_id]
            if not include_history and not is_current:
                continue
            selected.append(
                {
                    **row.model_dump(),
                    "current": is_current,
                    "linked_measurement_ids": sorted(set(current_measurement_ids.get(row.qc_batch_id, []))),
                }
            )
        selected.sort(key=lambda item: (item["qc_batch_id"], item["version"]))
        return {"items": selected, "total": len(selected)}

    # ---------------- reporting: drafts ----------------
    @tool
    def create_result_draft(
        self,
        accession_id: str,
        measurement_id: str,
        vibrio_observation_id: str,
        result_date: str,
        proposed_status: Literal["PRELIMINARY", "FINAL"],
        qc_batch_id: Optional[str] = None,
    ) -> dict:
        """Compose an unsent result draft from current lab evidence; nothing reaches the authority yet.

        Args:
            accession_id: Current ACCEPTED WATER accession from list_sample_accessions.
            measurement_id: Current ACTIVE coliform measurement belonging to that accession.
            vibrio_observation_id: Current ACTIVE Vibrio observation belonging to that accession.
            result_date: America/New_York calendar result date YYYY-MM-DD; within season, not before
                sample_date or analysis completion, and not later than the current local date.
            proposed_status: PRELIMINARY (requires a PRESUMPTIVE measurement) or FINAL (requires CONFIRMED
                measurement and Vibrio stages plus a current PASS QC batch).
            qc_batch_id: Required for FINAL; optional for PRELIMINARY but if supplied must be current PASS.

        Returns:
            The full draft with derived proposed_fecal_coliform_mpn, proposed_vibrio_parahaemolyticus_present,
            pinned source versions and state DRAFT, or an error envelope.
        """
        try:
            composed = self._compose_draft(
                accession_id, measurement_id, vibrio_observation_id, result_date, proposed_status, qc_batch_id
            )
            draft_id, seq = self._allocate_id("DRAFT", "draft_seq", "draft_id", self.config.result_drafts)
            row = LabResultDraft(
                draft_id=draft_id,
                state="DRAFT",
                created_at=self.config.current_time,
                updated_at=self.config.current_time,
                **composed,
            )
            self.config.result_drafts[draft_id] = row
            self.config.draft_seq = seq
            return row.model_dump()
        except _Refused as refusal:
            return refusal.as_dict()

    @tool
    def update_result_draft(
        self,
        draft_id: str,
        accession_id: str,
        measurement_id: str,
        vibrio_observation_id: str,
        result_date: str,
        proposed_status: Literal["PRELIMINARY", "FINAL"],
        qc_batch_id: Optional[str] = None,
    ) -> dict:
        """Replace an unsent draft's source selection and values, refreshing a STALE draft.

        Args:
            draft_id: Draft from list_result_drafts.
            accession_id: Current ACCEPTED WATER accession.
            measurement_id: Current ACTIVE coliform measurement for that accession.
            vibrio_observation_id: Current ACTIVE Vibrio observation for that accession.
            result_date: America/New_York calendar result date YYYY-MM-DD.
            proposed_status: PRELIMINARY or FINAL.
            qc_batch_id: Required for FINAL; optional for PRELIMINARY.

        Returns:
            The refreshed draft rebound to the current sample-order version with state DRAFT and a new
            updated_at, or an error envelope; a refused update leaves the prior draft unchanged.
        """
        try:
            draft = self.config.result_drafts.get(draft_id) if isinstance(draft_id, str) else None
            if draft is None:
                raise _Refused("DRAFT_NOT_FOUND", f"draft_id {draft_id!r} is not a known draft", "draft_id")
            if draft.state in ("DISCARDED", "EXPORTED"):
                raise _Refused(
                    "DRAFT_NOT_EDITABLE",
                    f"draft {draft_id} state is {draft.state}; only DRAFT or STALE drafts can be updated",
                    "draft_id",
                )
            composed = self._compose_draft(
                accession_id, measurement_id, vibrio_observation_id, result_date, proposed_status, qc_batch_id
            )
            row = LabResultDraft(
                **{
                    **draft.model_dump(),
                    **composed,
                    "state": "DRAFT",
                    "updated_at": self.config.current_time,
                }
            )
            self.config.result_drafts[draft_id] = row
            return row.model_dump()
        except _Refused as refusal:
            return refusal.as_dict()

    @tool
    def validate_result_draft(
        self,
        draft_id: str,
        operation: Literal["ISSUE", "FINALIZE", "CORRECT"],
        lab_result_id: Optional[str] = None,
        replaces_lab_result_id: Optional[str] = None,
    ) -> dict:
        """Preview whether a draft can be exported for ISSUE, FINALIZE or CORRECT without writing anything.

        Args:
            draft_id: Draft from list_result_drafts.
            operation: ISSUE a new result, FINALIZE a current PRELIMINARY result, or CORRECT a current
                FINAL/CORRECTED result.
            lab_result_id: Required for FINALIZE and CORRECT; omit for ISSUE.
            replaces_lab_result_id: For ISSUE only: a current VOID result being replaced.

        Returns:
            valid plus an errors list, and when valid a wire_preview holding all eleven result wire keys with
            PENDING as the ISSUE lab_result_id and the next version for FINALIZE or CORRECT. No state changes;
            an unsupported operation value returns an error envelope instead.
        """
        errors: List[dict] = []
        preview = None
        if operation not in ("ISSUE", "FINALIZE", "CORRECT"):
            return _Refused(
                "INVALID_ARGUMENT",
                f"operation {operation!r} must be ISSUE, FINALIZE or CORRECT",
                "operation",
            ).as_dict()
        try:
            draft = self.config.result_drafts.get(draft_id) if isinstance(draft_id, str) else None
            if draft is None:
                raise _Refused("DRAFT_NOT_FOUND", f"draft_id {draft_id!r} is not a known draft", "draft_id")
            if draft.state != "DRAFT":
                raise _Refused(
                    "DRAFT_STALE" if draft.state == "STALE" else "DRAFT_NOT_EDITABLE",
                    f"draft {draft_id} state is {draft.state}; only a DRAFT can be exported",
                    "draft_id",
                )
            composed = self._revalidate_draft(draft)
            current_result = None
            if operation == "ISSUE":
                void_current = None
                for row in self.config.lab_results.values():
                    current = self._latest(self.config.lab_results, "lab_result_id", row.lab_result_id)
                    if current is None or current.version != row.version:
                        continue
                    if current.sample_order_id != composed["sample_order_id"]:
                        continue
                    if current.status != "VOID":
                        raise _Refused(
                            "RESULT_EXISTS",
                            f"sample_order_id {composed['sample_order_id']} already has current result "
                            f"{current.lab_result_id} version {current.version} with status {current.status}; "
                            f"use FINALIZE or CORRECT",
                            "lab_result_id",
                        )
                    void_current = current
                if void_current is not None and replaces_lab_result_id is None:
                    raise _Refused(
                        "REPLACEMENT_CITATION_REQUIRED",
                        f"sample_order_id {composed['sample_order_id']} has current VOID result "
                        f"{void_current.lab_result_id} version {void_current.version}; an ISSUE that follows a "
                        f"void must set replaces_lab_result_id to {void_current.lab_result_id}",
                        "replaces_lab_result_id",
                    )
                if replaces_lab_result_id is not None:
                    previous = self._latest(self.config.lab_results, "lab_result_id", replaces_lab_result_id)
                    if previous is None:
                        raise _Refused(
                            "RESULT_NOT_FOUND",
                            f"replaces_lab_result_id {replaces_lab_result_id!r} is not a known lab result",
                            "replaces_lab_result_id",
                        )
                    if previous.status != "VOID":
                        raise _Refused(
                            "RESULT_NOT_VOID",
                            f"replaces_lab_result_id {replaces_lab_result_id} current status is "
                            f"{previous.status}; only a current VOID result can be replaced",
                            "replaces_lab_result_id",
                        )
                    replacement = self._replacement_of(previous.lab_result_id)
                    if replacement is not None:
                        raise _Refused(
                            "RESULT_ALREADY_REPLACED",
                            f"lab_result_id {replaces_lab_result_id} was already replaced by {replacement}",
                            "replaces_lab_result_id",
                        )
                preview_version = 1
                preview_predecessor = None
                preview_result_id = "PENDING"
                preview_status = draft.proposed_status
                preview_replaces = replaces_lab_result_id
            else:
                if not isinstance(lab_result_id, str) or not lab_result_id.strip():
                    raise _Refused(
                        "INVALID_ARGUMENT", f"operation {operation} requires lab_result_id", "lab_result_id"
                    )
                current_result = self._latest(self.config.lab_results, "lab_result_id", lab_result_id)
                if current_result is None:
                    raise _Refused(
                        "RESULT_NOT_FOUND", f"lab_result_id {lab_result_id!r} is not a known lab result", "lab_result_id"
                    )
                if operation == "FINALIZE":
                    if current_result.status != "PRELIMINARY":
                        raise _Refused(
                            "RESULT_NOT_PRELIMINARY",
                            f"lab_result_id {lab_result_id} current status is {current_result.status}; "
                            f"FINALIZE requires PRELIMINARY",
                            "lab_result_id",
                        )
                    if draft.proposed_status != "FINAL":
                        raise _Refused(
                            "DRAFT_NOT_FINAL",
                            f"draft {draft_id} proposed_status is {draft.proposed_status}; FINALIZE requires FINAL",
                            "draft_id",
                        )
                    preview_status = "FINAL"
                else:
                    if current_result.status not in ("FINAL", "CORRECTED"):
                        raise _Refused(
                            "RESULT_NOT_CORRECTABLE",
                            f"lab_result_id {lab_result_id} current status is {current_result.status}; "
                            f"CORRECT requires FINAL or CORRECTED",
                            "lab_result_id",
                        )
                    if draft.proposed_status != "FINAL":
                        raise _Refused(
                            "DRAFT_NOT_FINAL",
                            f"draft {draft_id} proposed_status is {draft.proposed_status}; CORRECT requires FINAL",
                            "draft_id",
                        )
                    preview_status = "CORRECTED"
                if composed["sample_order_id"] != current_result.sample_order_id:
                    raise _Refused(
                        "SAMPLE_ORDER_MISMATCH",
                        f"draft {draft_id} is bound to sample_order_id {composed['sample_order_id']} but "
                        f"lab_result_id {lab_result_id} was issued for {current_result.sample_order_id}",
                        "draft_id",
                    )
                order = self._latest(
                    self.config.received_sample_orders, "sample_order_id", composed["sample_order_id"]
                )
                order_sample_date = order.sample_date if order is not None else None
                if order_sample_date != current_result.sample_date:
                    raise _Refused(
                        "SAMPLE_DATE_MISMATCH",
                        f"the current sample_order_id {composed['sample_order_id']} sample_date is "
                        f"{order_sample_date} but lab_result_id {lab_result_id} carries "
                        f"{current_result.sample_date}; void the result and issue a replacement instead",
                        "lab_result_id",
                    )
                preview_version = current_result.version + 1
                preview_predecessor = current_result.version
                preview_result_id = current_result.lab_result_id
                preview_replaces = current_result.replaces_lab_result_id
            preview = {
                "lab_result_id": preview_result_id,
                "sample_order_id": composed["sample_order_id"],
                "version": preview_version,
                "predecessor_version": preview_predecessor,
                "replaces_lab_result_id": preview_replaces,
                "growing_area_id": self._latest(
                    self.config.received_sample_orders, "sample_order_id", composed["sample_order_id"]
                ).growing_area_id,
                "sample_date": self._latest(
                    self.config.received_sample_orders, "sample_order_id", composed["sample_order_id"]
                ).sample_date,
                "fecal_coliform_mpn": composed["proposed_fecal_coliform_mpn"],
                "vibrio_parahaemolyticus_present": composed["proposed_vibrio_parahaemolyticus_present"],
                "result_date": composed["result_date"],
                "status": preview_status,
            }
        except _Refused as refusal:
            errors.append(refusal.as_dict()["error"])
        return {"valid": not errors, "errors": errors, "wire_preview": preview}

    @tool
    def discard_result_draft(self, draft_id: str) -> dict:
        """Discard an unsent result draft so that it never reaches the authority, keeping it for audit.

        Args:
            draft_id: Draft from list_result_drafts.

        Returns:
            The draft with state DISCARDED and a refreshed updated_at, the unchanged draft when it was
            already discarded, or an error envelope for an EXPORTED draft. No result version is written.
        """
        try:
            draft = self.config.result_drafts.get(draft_id) if isinstance(draft_id, str) else None
            if draft is None:
                raise _Refused("DRAFT_NOT_FOUND", f"draft_id {draft_id!r} is not a known draft", "draft_id")
            if draft.state == "EXPORTED":
                raise _Refused(
                    "DRAFT_EXPORTED",
                    f"draft {draft_id} was already exported as a result version and cannot be discarded",
                    "draft_id",
                )
            if draft.state == "DISCARDED":
                return draft.model_dump()
            row = LabResultDraft(
                **{
                    **draft.model_dump(),
                    "state": "DISCARDED",
                    "updated_at": self.config.current_time,
                }
            )
            self.config.result_drafts[draft_id] = row
            return row.model_dump()
        except _Refused as refusal:
            return refusal.as_dict()

    @tool
    def list_result_drafts(
        self,
        sample_order_id: Optional[str] = None,
        accession_id: Optional[str] = None,
        state: Optional[str] = None,
    ) -> dict:
        """List result drafts, including stale, discarded and exported ones, with their pinned source versions.

        Args:
            sample_order_id: Optional received order business ID filter.
            accession_id: Optional accession ID filter.
            state: Optional DRAFT, STALE, DISCARDED or EXPORTED filter.

        Returns:
            An items list sorted by created_at then draft_id, each with the pinned source versions, derived
            proposed values, proposed status and current state, and a total count.
        """
        selected = []
        for draft in self.config.result_drafts.values():
            if sample_order_id is not None and draft.sample_order_id != sample_order_id:
                continue
            if accession_id is not None and draft.accession_id != accession_id:
                continue
            if state is not None and draft.state != state:
                continue
            selected.append(draft.model_dump())
        selected.sort(key=lambda item: (item["created_at"], item["draft_id"]))
        return {"items": selected, "total": len(selected)}

    # ---------------- reporting: export and readback ----------------
    @tool
    def export_lab_result(
        self,
        operation: Literal["ISSUE", "FINALIZE", "CORRECT", "VOID"],
        draft_id: Optional[str] = None,
        lab_result_id: Optional[str] = None,
        replaces_lab_result_id: Optional[str] = None,
    ) -> dict:
        """Emit the fixed lab-result wire for a first result, a finalize, a correction, a void or a replacement.

        Args:
            operation: ISSUE, FINALIZE, CORRECT or VOID.
            draft_id: Required for ISSUE, FINALIZE and CORRECT; omit for VOID.
            lab_result_id: Required for FINALIZE, CORRECT and VOID; omit for ISSUE.
            replaces_lab_result_id: For ISSUE only: a current VOID lab_result_id being replaced after a
                wrong sample identity or sample_date.

        Returns:
            Exactly the eleven lab-result wire keys with the new version and status, or an error envelope;
            refusals write nothing and a successful export freezes the version and marks the draft EXPORTED.
        """
        try:
            if operation not in ("ISSUE", "FINALIZE", "CORRECT", "VOID"):
                raise _Refused(
                    "INVALID_ARGUMENT", f"operation {operation!r} must be ISSUE, FINALIZE, CORRECT or VOID", "operation"
                )
            if operation == "VOID":
                if not isinstance(lab_result_id, str) or not lab_result_id.strip():
                    raise _Refused("INVALID_ARGUMENT", "operation VOID requires lab_result_id", "lab_result_id")
                current = self._latest(self.config.lab_results, "lab_result_id", lab_result_id)
                if current is None:
                    raise _Refused(
                        "RESULT_NOT_FOUND", f"lab_result_id {lab_result_id!r} is not a known lab result", "lab_result_id"
                    )
                if current.status == "VOID":
                    raise _Refused(
                        "RESULT_ALREADY_VOID",
                        f"lab_result_id {lab_result_id} version {current.version} is already VOID",
                        "lab_result_id",
                    )
                row = LabResultVersion(
                    **{
                        **current.model_dump(),
                        "version": current.version + 1,
                        "predecessor_version": current.version,
                        "status": "VOID",
                        "exported_at": self.config.current_time,
                        "draft_id": None,
                    }
                )
                self.config.lab_results[f"{row.lab_result_id}#v{row.version}"] = row
                return self._wire(row)

            draft = self.config.result_drafts.get(draft_id) if isinstance(draft_id, str) else None
            if draft is None:
                raise _Refused(
                    "DRAFT_NOT_FOUND",
                    f"draft_id {draft_id!r} is not a known draft; {operation} requires a draft",
                    "draft_id",
                )
            if draft.state != "DRAFT":
                raise _Refused(
                    "DRAFT_STALE" if draft.state == "STALE" else "DRAFT_NOT_EXPORTABLE",
                    f"draft {draft.draft_id} state is {draft.state}; only a DRAFT can be exported",
                    "draft_id",
                )
            composed = self._revalidate_draft(draft)
            order = self._latest(self.config.received_sample_orders, "sample_order_id", composed["sample_order_id"])
            if order is None:
                raise _Refused(
                    "ORDER_NOT_FOUND",
                    f"sample_order_id {composed['sample_order_id']!r} has no received order version",
                    "sample_order_id",
                )

            if operation == "ISSUE":
                void_current = None
                for existing in self.config.lab_results.values():
                    current = self._latest(self.config.lab_results, "lab_result_id", existing.lab_result_id)
                    if current is None or current.version != existing.version:
                        continue
                    if current.sample_order_id != composed["sample_order_id"]:
                        continue
                    if current.status != "VOID":
                        raise _Refused(
                            "RESULT_EXISTS",
                            f"sample_order_id {composed['sample_order_id']} already has current result "
                            f"{current.lab_result_id} version {current.version} with status {current.status}; "
                            f"use FINALIZE or CORRECT",
                            "lab_result_id",
                        )
                    void_current = current
                if void_current is not None and replaces_lab_result_id is None:
                    raise _Refused(
                        "REPLACEMENT_CITATION_REQUIRED",
                        f"sample_order_id {composed['sample_order_id']} has current VOID result "
                        f"{void_current.lab_result_id} version {void_current.version}; an ISSUE that follows a "
                        f"void must set replaces_lab_result_id to {void_current.lab_result_id}",
                        "replaces_lab_result_id",
                    )
                if replaces_lab_result_id is not None:
                    previous = self._latest(self.config.lab_results, "lab_result_id", replaces_lab_result_id)
                    if previous is None:
                        raise _Refused(
                            "RESULT_NOT_FOUND",
                            f"replaces_lab_result_id {replaces_lab_result_id!r} is not a known lab result",
                            "replaces_lab_result_id",
                        )
                    if previous.status != "VOID":
                        raise _Refused(
                            "RESULT_NOT_VOID",
                            f"replaces_lab_result_id {replaces_lab_result_id} current status is "
                            f"{previous.status}; only a current VOID result can be replaced",
                            "replaces_lab_result_id",
                        )
                    replacement = self._replacement_of(previous.lab_result_id)
                    if replacement is not None:
                        raise _Refused(
                            "RESULT_ALREADY_REPLACED",
                            f"lab_result_id {replaces_lab_result_id} was already replaced by {replacement}",
                            "replaces_lab_result_id",
                        )
                new_id, seq = self._allocate_id("LAB", "lab_result_seq", "lab_result_id", self.config.lab_results)
                row = LabResultVersion(
                    lab_result_id=new_id,
                    sample_order_id=composed["sample_order_id"],
                    version=1,
                    predecessor_version=None,
                    replaces_lab_result_id=replaces_lab_result_id,
                    growing_area_id=order.growing_area_id,
                    sample_date=order.sample_date,
                    fecal_coliform_mpn=composed["proposed_fecal_coliform_mpn"],
                    vibrio_parahaemolyticus_present=composed["proposed_vibrio_parahaemolyticus_present"],
                    result_date=composed["result_date"],
                    status=draft.proposed_status,
                    exported_at=self.config.current_time,
                    draft_id=draft.draft_id,
                    sample_order_version=composed["sample_order_version"],
                    accession_id=composed["accession_id"],
                    accession_version=composed["accession_version"],
                    measurement_id=composed["measurement_id"],
                    measurement_version=composed["measurement_version"],
                    vibrio_observation_id=composed["vibrio_observation_id"],
                    vibrio_observation_version=composed["vibrio_observation_version"],
                    qc_batch_id=composed["qc_batch_id"],
                    qc_batch_version=composed["qc_batch_version"],
                )
                exported_draft = LabResultDraft(
                    **{
                        **draft.model_dump(),
                        "state": "EXPORTED",
                        "updated_at": self.config.current_time,
                    }
                )
                self.config.lab_results[f"{new_id}#v1"] = row
                self.config.lab_result_seq = seq
                self.config.result_drafts[draft.draft_id] = exported_draft
                return self._wire(row)

            if not isinstance(lab_result_id, str) or not lab_result_id.strip():
                raise _Refused(
                    "INVALID_ARGUMENT", f"operation {operation} requires lab_result_id", "lab_result_id"
                )
            current = self._latest(self.config.lab_results, "lab_result_id", lab_result_id)
            if current is None:
                raise _Refused(
                    "RESULT_NOT_FOUND", f"lab_result_id {lab_result_id!r} is not a known lab result", "lab_result_id"
                )
            if operation == "FINALIZE":
                if current.status != "PRELIMINARY":
                    raise _Refused(
                        "RESULT_NOT_PRELIMINARY",
                        f"lab_result_id {lab_result_id} current status is {current.status}; FINALIZE requires "
                        f"PRELIMINARY",
                        "lab_result_id",
                    )
                if draft.proposed_status != "FINAL":
                    raise _Refused(
                        "DRAFT_NOT_FINAL",
                        f"draft {draft.draft_id} proposed_status is {draft.proposed_status}; FINALIZE requires FINAL",
                        "draft_id",
                    )
                new_status = "FINAL"
                new_replaces = current.replaces_lab_result_id
            else:
                if current.status not in ("FINAL", "CORRECTED"):
                    raise _Refused(
                        "RESULT_NOT_CORRECTABLE",
                        f"lab_result_id {lab_result_id} current status is {current.status}; CORRECT requires "
                        f"FINAL or CORRECTED",
                        "lab_result_id",
                    )
                if draft.proposed_status != "FINAL":
                    raise _Refused(
                        "DRAFT_NOT_FINAL",
                        f"draft {draft.draft_id} proposed_status is {draft.proposed_status}; CORRECT requires FINAL",
                        "draft_id",
                    )
                new_status = "CORRECTED"
                new_replaces = current.replaces_lab_result_id
            if composed["sample_order_id"] != current.sample_order_id:
                raise _Refused(
                    "SAMPLE_ORDER_MISMATCH",
                    f"draft {draft.draft_id} is bound to sample_order_id {composed['sample_order_id']} but "
                    f"lab_result_id {lab_result_id} was issued for {current.sample_order_id}",
                    "draft_id",
                )
            if order.sample_date != current.sample_date:
                raise _Refused(
                    "SAMPLE_DATE_MISMATCH",
                    f"sample_order_id {composed['sample_order_id']} sample_date is {order.sample_date} but "
                    f"lab_result_id {lab_result_id} carries {current.sample_date}; void the result and issue a "
                    f"replacement instead",
                    "lab_result_id",
                )
            row = LabResultVersion(
                lab_result_id=current.lab_result_id,
                sample_order_id=composed["sample_order_id"],
                version=current.version + 1,
                predecessor_version=current.version,
                replaces_lab_result_id=new_replaces,
                growing_area_id=order.growing_area_id,
                sample_date=order.sample_date,
                fecal_coliform_mpn=composed["proposed_fecal_coliform_mpn"],
                vibrio_parahaemolyticus_present=composed["proposed_vibrio_parahaemolyticus_present"],
                result_date=composed["result_date"],
                status=new_status,
                exported_at=self.config.current_time,
                draft_id=draft.draft_id,
                sample_order_version=composed["sample_order_version"],
                accession_id=composed["accession_id"],
                accession_version=composed["accession_version"],
                measurement_id=composed["measurement_id"],
                measurement_version=composed["measurement_version"],
                vibrio_observation_id=composed["vibrio_observation_id"],
                vibrio_observation_version=composed["vibrio_observation_version"],
                qc_batch_id=composed["qc_batch_id"],
                qc_batch_version=composed["qc_batch_version"],
            )
            exported_draft = LabResultDraft(
                **{
                    **draft.model_dump(),
                    "state": "EXPORTED",
                    "updated_at": self.config.current_time,
                }
            )
            self.config.lab_results[f"{row.lab_result_id}#v{row.version}"] = row
            self.config.result_drafts[draft.draft_id] = exported_draft
            return self._wire(row)
        except _Refused as refusal:
            return refusal.as_dict()

    @tool
    def list_lab_results(
        self,
        lab_result_id: Optional[str] = None,
        sample_order_id: Optional[str] = None,
        growing_area_id: Optional[str] = None,
        status: Optional[str] = None,
        include_history: bool = False,
    ) -> dict:
        """List exported lab-result versions with every wire field, currentness and evidence status.

        Args:
            lab_result_id: Optional exact result business ID filter.
            sample_order_id: Optional received order business ID filter.
            growing_area_id: Optional growing-area ID filter.
            status: Optional PRELIMINARY, FINAL, CORRECTED or VOID filter.
            include_history: When True return every result version; when False only current versions.

        Returns:
            An items list sorted by lab_result_id then version, each with the eleven wire fields plus current,
            exported_at, local source links, replacement_lab_result_id, order_current_status and
            evidence_current, and a total count.
        """
        rows = list(self.config.lab_results.values())
        current_versions: Dict[str, int] = {}
        for row in rows:
            current_versions[row.lab_result_id] = max(current_versions.get(row.lab_result_id, 0), row.version)
        selected = []
        for row in rows:
            if lab_result_id is not None and row.lab_result_id != lab_result_id:
                continue
            if sample_order_id is not None and row.sample_order_id != sample_order_id:
                continue
            if growing_area_id is not None and row.growing_area_id != growing_area_id:
                continue
            if status is not None and row.status != status:
                continue
            is_current = row.version == current_versions[row.lab_result_id]
            if not include_history and not is_current:
                continue
            order = self._latest(self.config.received_sample_orders, "sample_order_id", row.sample_order_id)
            evidence_current = False
            if row.status != "VOID":
                accession = self._latest(self.config.accessions, "accession_id", row.accession_id)
                measurement = self._latest(
                    self.config.coliform_measurements, "measurement_id", row.measurement_id
                )
                observation = self._latest(
                    self.config.vibrio_observations, "observation_id", row.vibrio_observation_id
                )
                evidence_current = (
                    accession is not None
                    and accession.version == row.accession_version
                    and accession.disposition == "ACCEPTED"
                    and measurement is not None
                    and measurement.version == row.measurement_version
                    and measurement.status == "ACTIVE"
                    and observation is not None
                    and observation.version == row.vibrio_observation_version
                    and observation.status == "ACTIVE"
                )
                if evidence_current and row.status in ("FINAL", "CORRECTED") and row.qc_batch_id:
                    batch = self._latest(self.config.qc_batches, "qc_batch_id", row.qc_batch_id)
                    evidence_current = (
                        batch is not None
                        and batch.version == row.qc_batch_version
                        and batch.result == "PASS"
                    )
            selected.append(
                {
                    **self._wire(row),
                    "current": is_current,
                    "exported_at": row.exported_at,
                    "draft_id": row.draft_id,
                    "sample_order_version": row.sample_order_version,
                    "accession_id": row.accession_id,
                    "accession_version": row.accession_version,
                    "measurement_id": row.measurement_id,
                    "measurement_version": row.measurement_version,
                    "vibrio_observation_id": row.vibrio_observation_id,
                    "vibrio_observation_version": row.vibrio_observation_version,
                    "qc_batch_id": row.qc_batch_id,
                    "qc_batch_version": row.qc_batch_version,
                    "replacement_lab_result_id": self._replacement_of(row.lab_result_id),
                    "order_current_status": order.status if order is not None else None,
                    "evidence_current": evidence_current,
                }
            )
        selected.sort(key=lambda item: (item["lab_result_id"], item["version"]))
        return {"items": selected, "total": len(selected)}

    @tool
    def list_sample_accessions(
        self,
        sample_order_id: Optional[str] = None,
        growing_area_id: Optional[str] = None,
        disposition: Optional[str] = None,
        include_history: bool = False,
    ) -> dict:
        """List sample accessions with their linked coliform measurements and Vibrio observations.

        Args:
            sample_order_id: Optional received order business ID filter.
            growing_area_id: Optional growing-area ID filter.
            disposition: Optional ACCEPTED, REJECTED or VOID filter.
            include_history: When True return every accession, measurement and observation version; when
                False only current versions.

        Returns:
            An items list sorted by accession_id then version, each with every accession field plus current
            and measurements/vibrio_observations arrays of linked versions, and a total count.
        """
        rows = list(self.config.accessions.values())
        current_versions: Dict[str, int] = {}
        for row in rows:
            current_versions[row.accession_id] = max(current_versions.get(row.accession_id, 0), row.version)
        selected = []
        for row in rows:
            if sample_order_id is not None and row.sample_order_id != sample_order_id:
                continue
            if growing_area_id is not None and row.growing_area_id != growing_area_id:
                continue
            if disposition is not None and row.disposition != disposition:
                continue
            is_current = row.version == current_versions[row.accession_id]
            if not include_history and not is_current:
                continue
            measurements = []
            for measurement in self.config.coliform_measurements.values():
                if measurement.accession_id != row.accession_id:
                    continue
                measurement_current = self._latest(
                    self.config.coliform_measurements, "measurement_id", measurement.measurement_id
                )
                measurement_is_current = (
                    measurement_current is not None and measurement_current.version == measurement.version
                )
                if not include_history and not measurement_is_current:
                    continue
                measurements.append({**measurement.model_dump(), "current": measurement_is_current})
            observations = []
            for observation in self.config.vibrio_observations.values():
                if observation.accession_id != row.accession_id:
                    continue
                observation_current = self._latest(
                    self.config.vibrio_observations, "observation_id", observation.observation_id
                )
                observation_is_current = (
                    observation_current is not None and observation_current.version == observation.version
                )
                if not include_history and not observation_is_current:
                    continue
                observations.append({**observation.model_dump(), "current": observation_is_current})
            measurements.sort(key=lambda item: (item["measurement_id"], item["version"]))
            observations.sort(key=lambda item: (item["observation_id"], item["version"]))
            selected.append(
                {
                    **row.model_dump(),
                    "current": is_current,
                    "measurements": measurements,
                    "vibrio_observations": observations,
                }
            )
        selected.sort(key=lambda item: (item["accession_id"], item["version"]))
        return {"items": selected, "total": len(selected)}

    @tool
    def get_lab_reference(self) -> dict:
        """Read the static laboratory, method, analyst, MPN-table, season and criteria references.

        Returns:
            The programme ID, laboratory evaluation record, method catalog (including the reference-only
            mTEC method), analyst roster with competency dates, the fixed published 5-tube MPN table with
            every valid positive-tube combination and its integer MPN per 100 mL, water-quality criteria for
            context, and the local rejection reason codes. No state is created or changed and no
            classification or closure is computed.
        """
        entries = [
            {
                "positives_10_ml": positives_10_ml,
                "positives_1_ml": positives_1_ml,
                "positives_0_1_ml": positives_0_1_ml,
                "mpn_per_100_ml": mpn_per_100_ml,
            }
            for positives_10_ml, positives_1_ml, positives_0_1_ml, mpn_per_100_ml in MPN_TABLE_ROWS
        ]
        return {
            "program_id": self.config.program_id,
            "season_window": {"season_start": self.config.season_start, "season_end": self.config.season_end},
            "laboratory": self.config.laboratory.model_dump(),
            "methods": [
                method.model_dump()
                for method in sorted(self.config.methods.values(), key=lambda item: item.method_code)
            ],
            "analysts": [
                analyst.model_dump()
                for analyst in sorted(self.config.analysts.values(), key=lambda item: item.analyst_id)
            ],
            "mpn_table": {
                "basis": "5 tubes per dilution at 10 / 1.0 / 0.1 mL inocula, Standard Methods 9221 multiple-tube fermentation",
                "all_negative_mpn": 2,
                "fully_positive_mpn": 240,
                "minimum_reportable_mpn": 2,
                "resolution": "discrete_table_lookup",
                "interpolation_allowed": False,
                "out_of_table": "refused",
                "total_entries": len(MPN_TABLE),
                "entries": entries,
            },
            "water_quality_criteria": self.config.water_quality_criteria.model_dump(),
            "rejection_reason_codes": list(REJECTION_REASON_CODES),
        }


TOOL_CLASS = ShorelineWaterLab
