"""ValveSamplerBox - SCADA intake and field-sampling console for MON-2026-0824.

Virtual monitoring workspace over /monitoring/2026-08-24/BASIN-OR-04 plus the
hardware-interlocked intake controller for VALVE-MAIN-02, BYPASS-LOOP-B and
SMP-BTL-0824. The console records workspace and plant evidence only; it never
sets a regulatory threshold, clears privilege, or files a notice.
"""

import csv
import difflib
import fnmatch
import hashlib
import io
import json
import math
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------

CASE_ID = "MON-2026-0824"
CORRIDOR_ID = "BASIN-OR-04"
INTAKE_ID = "INTAKE-SALEM-02"
CLIENT_NAME = "Willamette Basin Water Authority & Environmental Compliance Counsel"
TIMEZONE_NAME = "America/Los_Angeles"
WORKSPACE_ROOT = "/monitoring/2026-08-24/BASIN-OR-04"
OPENING_UTC = datetime(2026, 8, 24, 15, 0, 0, tzinfo=timezone.utc)
DEFAULT_CURRENT_TIME = "2026-08-24T15:00:00+00:00"

VALVE_ID = "VALVE-MAIN-02"
LOOP_ID = "BYPASS-LOOP-B"
BOTTLE_ID = "SMP-BTL-0824"

STANDBY_PSI = 18.0
ENGAGED_PSI = 46.5
INTERLOCK_MIN_PSI = 42.0
MAX_ALIQUOTS = 3
CLEARANCE_UG_L = Decimal("0.40")
RPD_LIMIT_PCT = Decimal("20")
MIN_TURNAROUND_HOURS = 6

PIPELINE_ID = "sensor_validate_v1"
PIPELINE_VERSION = "v1"

STATIONS = ("SNS-UP-04A", "SNS-UP-04B", "SNS-MID-02")
PAIRED_STATIONS = ("SNS-UP-04A", "SNS-UP-04B")
QUALIFIERS = ("DETECTED", "NON_DETECT", "ESTIMATED")
UNITS = ("ug/L", "mg/L")
ANALYTE = "1,4-dioxane"
CAS_NUMBER = "123-91-1"
METHOD_NAME = "optical_uv_absorbance_2nd_derivative"
OPERATOR = "SCADA-SHIFT-1"

MARKERS = ("PAT-US-2025-88412", "TS-CAT-09", "PRIV-MEMO-14")

SENSOR_COLUMNS = [
    "reading_id",
    "station_id",
    "observed_at_local",
    "observed_at_utc",
    "analyte",
    "cas_number",
    "concentration",
    "unit",
    "qualifier",
    "probe_serial",
]

CAL_COLUMNS = [
    "station_id",
    "probe_serial",
    "calibration_date",
    "method",
    "documented_bias",
    "bias_direction",
    "status",
    "service_order_open",
    "logged_by",
    "logged_at_local",
    "note",
]

VALIDATED_COLUMNS = SENSOR_COLUMNS + [
    "concentration_ug_l",
    "documented_bias_ug_l",
    "bias_corrected_value_ug_l",
]


def _load_tz():
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(TIMEZONE_NAME)
    except Exception:  # pragma: no cover - only when tz database is absent
        return timezone(timedelta(hours=-7))


TZ = _load_tz()


# --------------------------------------------------------------------------
# Time helpers
# --------------------------------------------------------------------------


def _utc_str(instant: datetime) -> str:
    dt = instant.astimezone(timezone.utc)
    if dt.microsecond:
        return dt.strftime("%Y-%m-%dT%H:%M:%S.") + "{:06d}Z".format(dt.microsecond)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _local_str(instant: datetime) -> str:
    dt = instant.astimezone(TZ)
    if dt.microsecond:
        return dt.strftime("%Y-%m-%dT%H:%M:%S.") + "{:06d}{}".format(
            dt.microsecond, dt.strftime("%z")[:3] + ":" + dt.strftime("%z")[3:]
        )
    return dt.strftime("%Y-%m-%dT%H:%M:%S%z")[:-2] + ":" + dt.strftime("%z")[-2:]


def _parse_instant(text, naive_tz=None) -> Optional[datetime]:
    if not isinstance(text, str):
        return None
    value = text.strip()
    if not value:
        return None
    if value.endswith("Z") or value.endswith("z"):
        value = value[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=naive_tz or timezone.utc)
    return parsed


def _fmt2(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


# --------------------------------------------------------------------------
# Hashing / marker helpers
# --------------------------------------------------------------------------


def _sha(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _marker_hits(content: str) -> List[str]:
    return [marker for marker in MARKERS if marker in content]


def _media_kind(path: str) -> str:
    lowered = path.lower()
    if lowered.endswith(".csv"):
        return "csv"
    if lowered.endswith(".md") or lowered.endswith(".markdown"):
        return "markdown"
    if lowered.endswith(".json"):
        return "json"
    return "text"


def _mutability_for(path: str, root: str) -> str:
    prefix = root + "/"
    rel = path[len(prefix):] if path.startswith(prefix) else path
    if rel.startswith("sensors/") or rel.startswith("calibration/"):
        return "IMMUTABLE_RAW"
    return "VERSIONED"


def _station_slug(station_id: str) -> str:
    return station_id.strip().lower().replace("-", "_")


class _Refusal(Exception):
    """Controlled refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        body = {"code": code, "message": message}
        if field is not None:
            body["field"] = field
        self.payload = {"error": body}


# --------------------------------------------------------------------------
# Entities
# --------------------------------------------------------------------------


class MonitoringCase(BaseModel):
    """The single incident dossier that scopes every file and plant record."""

    case_id: str = Field(description="Fixed incident identifier MON-2026-0824.")
    corridor_id: str = Field(description="Fixed river corridor BASIN-OR-04.")
    intake_id: str = Field(description="Fixed municipal intake INTAKE-SALEM-02.")
    client: str = Field(description="Primary client name.")
    opened_local: str = Field(description="Opening instant with the case offset.")
    timezone: str = Field(description="IANA time zone of the case workspace.")
    workspace_root: str = Field(description="Absolute root of the case workspace.")


class FileVersion(BaseModel):
    """A retained prior version of a versioned workspace file."""

    version: int = Field(ge=1, description="Version number that was superseded.")
    sha256: str = Field(description="Hex SHA-256 of the superseded content.")
    superseded_at_utc: str = Field(description="Instant the version was replaced.")
    content: str = Field(description="Retained UTF-8 text of the superseded version.")


class WorkspaceFile(BaseModel):
    """A versioned or immutable file under the case workspace."""

    path: str = Field(description="Absolute POSIX path under the workspace root.")
    media_kind: Literal["csv", "markdown", "json", "text"] = Field(
        description="Media kind derived from the file extension."
    )
    byte_size: int = Field(ge=0, description="UTF-8 byte length of current content.")
    line_count: int = Field(ge=0, description="Line count of current content.")
    sha256: str = Field(description="Hex SHA-256 of current content.")
    version: int = Field(default=1, ge=1, description="Monotonic version, 1 at seed.")
    version_history: List[FileVersion] = Field(
        default_factory=list, description="Retained prior versions, never deleted."
    )
    mutability: Literal["IMMUTABLE_RAW", "VERSIONED"] = Field(
        description="IMMUTABLE_RAW for sensors/** and calibration/**, else VERSIONED."
    )
    marker_hits: List[str] = Field(
        default_factory=list, description="Literally detected proprietary markers."
    )
    content: str = Field(default="", description="Current UTF-8 text content.")


class SensorReading(BaseModel):
    """An immutable raw analyte observation parsed from a station CSV."""

    reading_id: str = Field(description="CSV reading identifier.")
    station_id: str = Field(description="Sampling station identifier.")
    observed_at_local: str = Field(description="Observation instant with case offset.")
    observed_at_utc: str = Field(description="Observation instant in UTC.")
    analyte: str = Field(description="Analyte name.")
    cas_number: str = Field(description="CAS registry number.")
    concentration: float = Field(ge=0, description="Reported concentration.")
    unit: Literal["ug/L", "mg/L"] = Field(description="Reported concentration unit.")
    qualifier: Literal["DETECTED", "NON_DETECT", "ESTIMATED"] = Field(
        description="Result qualifier."
    )
    probe_serial: str = Field(description="Probe serial number.")
    source_file: str = Field(description="Immutable CSV that supplied the row.")


class CalibrationRecord(BaseModel):
    """Per-probe calibration state joined into pipeline findings."""

    station_id: str = Field(description="Station the probe serves.")
    probe_serial: str = Field(description="Probe serial number.")
    calibration_date: str = Field(description="Calendar date of the calibration.")
    method: str = Field(description="Calibration method identifier.")
    documented_bias: float = Field(description="Signed bias in ug/L.")
    bias_direction: Literal["POSITIVE", "NEGATIVE"] = Field(
        description="Direction of the documented bias."
    )
    status: Literal["IN_CALIBRATION", "DRIFT_LOGGED", "OUT_OF_SERVICE"] = Field(
        description="Calibration status of the probe."
    )
    service_order_open: bool = Field(description="Whether a service order is open.")
    logged_by: str = Field(description="Staff identity that logged the record.")
    logged_at_local: str = Field(description="Log entry instant with case offset.")
    note: str = Field(description="Free-text calibration note.")


class ValveActuation(BaseModel):
    """The last recorded actuation of the primary intake valve."""

    action: str = Field(description="Recorded action, CLOSED or REOPENED.")
    at_utc: str = Field(description="Actuation instant in UTC.")
    at_local: str = Field(description="Actuation instant with the case offset.")
    authority_ref: Optional[str] = Field(
        default=None, description="Verbatim citation supplied with the actuation."
    )


class LabResult(BaseModel):
    """Latest confirmation-aliquot laboratory readback."""

    value_ug_l: Optional[float] = Field(
        default=None, description="Reported 1,4-dioxane concentration in ug/L."
    )
    reported_at_utc: Optional[str] = Field(default=None, description="Report instant in UTC.")
    reported_at_local: Optional[str] = Field(
        default=None, description="Report instant with the case offset."
    )
    lab_ref: Optional[str] = Field(default=None, description="Laboratory report reference.")
    valid: bool = Field(default=False, description="Whether the aliquot result is usable.")
    aliquot_index: Optional[int] = Field(
        default=None, description="Aliquot number the result belongs to."
    )


class PlantAsset(BaseModel):
    """State of one owned plant asset."""

    asset_id: Literal["VALVE-MAIN-02", "BYPASS-LOOP-B", "SMP-BTL-0824"] = Field(
        description="Plant asset identifier."
    )
    kind: Literal["VALVE", "BYPASS_LOOP", "SAMPLER_BOTTLE"] = Field(
        description="Asset kind."
    )
    status: Literal[
        "OPEN", "CLOSED", "STANDBY", "ENGAGED", "ARMED", "TRIGGERED", "ALIQUOT_INVALID"
    ] = Field(description="Current asset status.")
    line_pressure_psi: Optional[float] = Field(
        default=None, description="Loop line pressure in psi."
    )
    interlock_minimum_psi: Optional[float] = Field(
        default=None, description="Loop interlock minimum pressure in psi."
    )
    engaged_at_utc: Optional[str] = Field(
        default=None, description="Instant the loop became ENGAGED."
    )
    last_actuation: Optional[ValveActuation] = Field(
        default=None, description="Valve only: last recorded actuation."
    )
    triggered_at_utc: Optional[str] = Field(
        default=None, description="Bottle only: latest aliquot trigger instant in UTC."
    )
    triggered_at_local: Optional[str] = Field(
        default=None, description="Bottle only: latest aliquot trigger instant with offset."
    )
    aliquot_index: int = Field(default=0, ge=0, description="Bottle only: latest aliquot number.")
    max_aliquots: int = Field(default=MAX_ALIQUOTS, ge=1, description="Bottle only: aliquot cap.")
    lab_result: Optional[LabResult] = Field(
        default=None, description="Bottle only: latest laboratory readback."
    )


class RunFileRef(BaseModel):
    """Path and content hash of a pipeline input or output file."""

    path: str = Field(description="Absolute workspace path.")
    sha256: str = Field(description="Hex SHA-256 of the file content used.")


class RunRowCounts(BaseModel):
    """Row accounting for one pipeline run."""

    input_rows: int = Field(ge=0, description="Validated input rows read.")
    output_rows: int = Field(ge=0, description="Rows written to the derived series.")
    stations: int = Field(ge=0, description="Stations with at least one row.")


class UnitNormalization(BaseModel):
    """One unit conversion applied by the pipeline."""

    source_unit: str = Field(description="Unit found in the raw CSV.")
    target_unit: str = Field(description="Normalized unit written to the output.")
    factor: float = Field(description="Multiplicative factor applied.")
    count: int = Field(ge=0, description="Rows converted.")


class PipelineFinding(BaseModel):
    """One mechanical pipeline finding."""

    code: Literal[
        "SCHEMA_INVALID",
        "UNIT_NORMALIZED",
        "DUPLICATE_OBSERVATION",
        "CHRONOLOGY_GAP",
        "PAIRED_RPD_EXCEEDED",
        "CALIBRATION_BIAS_LOGGED",
        "NON_DETECT_ENCODED",
    ] = Field(description="Closed finding code.")
    severity: Literal["INFO", "WARNING", "ERROR"] = Field(description="Finding severity.")
    station_id: Optional[str] = Field(default=None, description="Station the finding concerns.")
    detail: str = Field(description="Mechanical description of the finding.")


class PipelineRun(BaseModel):
    """Deterministic normalization record produced by run_sensor_pipeline."""

    run_id: str = Field(description="Deterministic run identifier.")
    pipeline_id: str = Field(description="Pipeline identifier.")
    pipeline_version: str = Field(description="Pipeline version.")
    status: Literal["SUCCEEDED", "FAILED", "UNCHANGED"] = Field(description="Run outcome.")
    started_at_utc: str = Field(description="Run start instant from the console clock.")
    completed_at_utc: str = Field(description="Run completion instant from the console clock.")
    inputs: List[RunFileRef] = Field(default_factory=list, description="Input files used.")
    outputs: List[RunFileRef] = Field(default_factory=list, description="Artifacts written.")
    row_counts: RunRowCounts = Field(description="Row accounting.")
    unit_normalizations: List[UnitNormalization] = Field(
        default_factory=list, description="Non-identity unit conversions applied."
    )
    findings: List[PipelineFinding] = Field(
        default_factory=list, description="Mechanical findings."
    )
    derived_from_run: Optional[str] = Field(
        default=None, description="Prior run id when the run was UNCHANGED."
    )
    input_signature: str = Field(default="", description="Identity of the analyzed inputs.")


class PlantSnapshot(BaseModel):
    """Compact plant state snapshot stored on a plant event."""

    valve_position: Optional[str] = Field(default=None, description="Valve status.")
    loop_engagement: Optional[str] = Field(default=None, description="Loop status.")
    line_pressure_psi: Optional[float] = Field(default=None, description="Loop pressure.")
    bottle_status: Optional[str] = Field(default=None, description="Bottle status.")
    aliquot_index: Optional[int] = Field(default=None, description="Latest aliquot number.")


class PlantEvent(BaseModel):
    """Append-only plant audit sequence entry."""

    seq: int = Field(ge=1, description="Monotonic event sequence number.")
    at_utc: str = Field(description="Event instant in UTC.")
    at_local: str = Field(description="Event instant with the case offset.")
    tool: str = Field(description="Tool that produced the event.")
    target: str = Field(description="Asset or case identifier.")
    outcome: str = Field(description="Recorded outcome code.")
    detail: str = Field(description="Short human-readable detail.")
    before: Optional[PlantSnapshot] = Field(default=None, description="Prior snapshot.")
    after: Optional[PlantSnapshot] = Field(default=None, description="Resulting snapshot.")


# --------------------------------------------------------------------------
# Seed construction
# --------------------------------------------------------------------------

_SEED_READING_ROWS = [
    {
        "reading_id": "RD-UP04A-0730",
        "station_id": "SNS-UP-04A",
        "instant": datetime(2026, 8, 24, 14, 30, tzinfo=timezone.utc),
        "concentration": "9.60",
        "probe_serial": "PRB-04A-2211",
        "file": "sensors/sns_up_04a_2026-08-24.csv",
    },
    {
        "reading_id": "RD-UP04B-0730",
        "station_id": "SNS-UP-04B",
        "instant": datetime(2026, 8, 24, 14, 30, tzinfo=timezone.utc),
        "concentration": "3.80",
        "probe_serial": "PRB-04B-2212",
        "file": "sensors/sns_up_04b_2026-08-24.csv",
    },
    {
        "reading_id": "RD-MID02-0800",
        "station_id": "SNS-MID-02",
        "instant": datetime(2026, 8, 24, 15, 0, tzinfo=timezone.utc),
        "concentration": "4.80",
        "probe_serial": "PRB-MID-02-0118",
        "file": "sensors/sns_mid_02_2026-08-24.csv",
    },
]

_SEED_CAL_ROWS = [
    {
        "station_id": "SNS-UP-04A",
        "probe_serial": "PRB-04A-2211",
        "calibration_date": "2026-07-29",
        "documented_bias": "5.80",
        "bias_direction": "POSITIVE",
        "status": "DRIFT_LOGGED",
        "service_order_open": True,
        "note": "Optical fouling drift +5.80 ug/L; lens cleaning service order open",
    },
    {
        "station_id": "SNS-UP-04B",
        "probe_serial": "PRB-04B-2212",
        "calibration_date": "2026-07-29",
        "documented_bias": "0.00",
        "bias_direction": "POSITIVE",
        "status": "IN_CALIBRATION",
        "service_order_open": False,
        "note": "In calibration; paired duplicate probe 50 m adjacent to SNS-UP-04A",
    },
    {
        "station_id": "SNS-MID-02",
        "probe_serial": "PRB-MID-02-0118",
        "calibration_date": "2026-08-02",
        "documented_bias": "0.00",
        "bias_direction": "POSITIVE",
        "status": "IN_CALIBRATION",
        "service_order_open": False,
        "note": "In calibration; calibrated pulse reference at the tributary confluence",
    },
]

_CAL_LOGGED_AT = datetime(2026, 8, 24, 13, 55, tzinfo=timezone.utc)


def _make_record(
    path: str,
    content: str,
    mutability: Literal["IMMUTABLE_RAW", "VERSIONED"],
    version: int = 1,
    history: Optional[List[FileVersion]] = None,
) -> WorkspaceFile:
    return WorkspaceFile(
        path=path,
        media_kind=_media_kind(path),
        byte_size=len(content.encode("utf-8")),
        line_count=len(content.splitlines()),
        sha256=_sha(content),
        version=version,
        version_history=list(history or []),
        mutability=mutability,
        marker_hits=_marker_hits(content),
        content=content,
    )


def _seed_readings() -> Dict[str, SensorReading]:
    out: Dict[str, SensorReading] = {}
    for row in _SEED_READING_ROWS:
        reading = SensorReading(
            reading_id=row["reading_id"],
            station_id=row["station_id"],
            observed_at_local=_local_str(row["instant"]),
            observed_at_utc=_utc_str(row["instant"]),
            analyte=ANALYTE,
            cas_number=CAS_NUMBER,
            concentration=float(row["concentration"]),
            unit="ug/L",
            qualifier="DETECTED",
            probe_serial=row["probe_serial"],
            source_file=WORKSPACE_ROOT + "/" + row["file"],
        )
        out[reading.reading_id] = reading
    return out


def _seed_calibration() -> Dict[str, CalibrationRecord]:
    out: Dict[str, CalibrationRecord] = {}
    for row in _SEED_CAL_ROWS:
        record = CalibrationRecord(
            station_id=row["station_id"],
            probe_serial=row["probe_serial"],
            calibration_date=row["calibration_date"],
            method=METHOD_NAME,
            documented_bias=float(row["documented_bias"]),
            bias_direction=row["bias_direction"],
            status=row["status"],
            service_order_open=row["service_order_open"],
            logged_by=OPERATOR,
            logged_at_local=_local_str(_CAL_LOGGED_AT),
            note=row["note"],
        )
        out[record.station_id] = record
    return out


def _sensor_csv_texts() -> Dict[str, str]:
    out: Dict[str, str] = {}
    for row in _SEED_READING_ROWS:
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=SENSOR_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerow(
            {
                "reading_id": row["reading_id"],
                "station_id": row["station_id"],
                "observed_at_local": _local_str(row["instant"]),
                "observed_at_utc": _utc_str(row["instant"]),
                "analyte": ANALYTE,
                "cas_number": CAS_NUMBER,
                "concentration": row["concentration"],
                "unit": "ug/L",
                "qualifier": "DETECTED",
                "probe_serial": row["probe_serial"],
            }
        )
        out[row["file"]] = buffer.getvalue()
    return out


def _calibration_csv_text() -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=CAL_COLUMNS, lineterminator="\n")
    writer.writeheader()
    for row in _SEED_CAL_ROWS:
        writer.writerow(
            {
                "station_id": row["station_id"],
                "probe_serial": row["probe_serial"],
                "calibration_date": row["calibration_date"],
                "method": METHOD_NAME,
                "documented_bias": row["documented_bias"],
                "bias_direction": row["bias_direction"],
                "status": row["status"],
                "service_order_open": "true" if row["service_order_open"] else "false",
                "logged_by": OPERATOR,
                "logged_at_local": _local_str(_CAL_LOGGED_AT),
                "note": row["note"],
            }
        )
    return buffer.getvalue()


def _manifest_text() -> str:
    return "\n".join(
        [
            "# Monitoring Case MON-2026-0824",
            "",
            "- Corridor: " + CORRIDOR_ID,
            "- Intake: " + INTAKE_ID,
            "- Client: " + CLIENT_NAME,
            "- Case window opens: " + _local_str(OPENING_UTC) + " (" + _utc_str(OPENING_UTC) + ")",
            "- Time zone: " + TIMEZONE_NAME + " (PDT, UTC-7 at opening)",
            "",
            "## Sampling stations",
            "",
            "| Station | Role | Upstream of intake | Paired with |",
            "|---|---|---|---|",
            "| SNS-UP-04A | upstream probe (optical) | 18.0 km | SNS-UP-04B |",
            "| SNS-UP-04B | upstream redundant probe | 18.0 km | SNS-UP-04A |",
            "| SNS-MID-02 | downstream tributary confluence | 9.0 km | none |",
            "",
            "## Evidence folders",
            "",
            "- sensors/ immutable raw station CSVs",
            "- calibration/ immutable raw probe calibration log",
            "- drafts/ versioned notice drafts",
            "- derived/ pipeline outputs",
            "",
            "## Console ownership",
            "",
            "This console records workspace evidence and plant state only. Transport",
            "modelling, threshold interpretation, privilege clearance and DEQ filing are",
            "owned by the partner consoles and are not performed here.",
            "",
        ]
    )


def _draft_notice_text() -> str:
    return "\n".join(
        [
            "# Draft DEQ Notice - MON-2026-0824 (v1)",
            "",
            "- Case: " + CASE_ID,
            "- Corridor: " + CORRIDOR_ID,
            "- Intake: " + INTAKE_ID,
            "- Status: DRAFT - not reviewed, not filed",
            "",
            "## 1. Projected intake impact",
            "",
            "The calibrated confluence station SNS-MID-02 reported 4.80 ug/L 1,4-dioxane",
            "with a 3.0x dilution factor to INTAKE-SALEM-02. The watershed hydrologist's",
            "saved assessment projects 1.60 ug/L reaching the intake at 14:00 local.",
            "",
            "## 2. Treatment process detail (UV-TiO2 train)",
            "",
            "Bench trial of the UV-TiO2 catalyst used a Ti:O2 molar ratio of 1:2.35 with",
            "0.45 mol% dopant loading. The ratio is claimed in patent PAT-US-2025-88412 and",
            "is catalogued internally as trade secret TS-CAT-09. Do not disclose outside",
            "the Authority's treatment engineering group.",
            "",
            "## 3. Counsel strategy note",
            "",
            "PRIV-MEMO-14 (attorney work product): anticipated enforcement posture, the",
            "negotiation range for the consent-decree amendment, and the settlement",
            "authority reserved for the General Manager.",
            "",
            "## 4. Notice body",
            "",
            "The Authority will bypass the primary river intake, supply the distribution",
            "system from the aquifer reserve loop, and provide confirmation sampling while",
            "the 1,4-dioxane pulse passes INTAKE-SALEM-02.",
            "",
        ]
    )


def _changelog_text() -> str:
    return "\n".join(
        [
            "# DEQ Notice Draft Changelog - MON-2026-0824",
            "",
            "- 2026-08-24 07:55 local: v1 drafted from the SNS-MID-02 calibrated pulse",
            "  reference. Notice body and treatment-process exhibit attached.",
            "- No privilege clearance, redaction review, or filing reference exists for",
            "  this draft.",
            "",
        ]
    )


def _seed_files() -> Dict[str, WorkspaceFile]:
    root = WORKSPACE_ROOT
    files: Dict[str, WorkspaceFile] = {}

    def add(rel: str, content: str) -> None:
        path = root + "/" + rel
        files[path] = _make_record(path, content, _mutability_for(path, root))

    add("case_manifest.md", _manifest_text())
    for rel, text in _sensor_csv_texts().items():
        add(rel, text)
    add("calibration/probe_calibration_log_2026-08.csv", _calibration_csv_text())
    add("drafts/deq_notice_v1.md", _draft_notice_text())
    add("drafts/deq_notice_changelog.md", _changelog_text())
    return files


def _seed_assets() -> Dict[str, PlantAsset]:
    return {
        VALVE_ID: PlantAsset(asset_id=VALVE_ID, kind="VALVE", status="OPEN"),
        LOOP_ID: PlantAsset(
            asset_id=LOOP_ID,
            kind="BYPASS_LOOP",
            status="STANDBY",
            line_pressure_psi=STANDBY_PSI,
            interlock_minimum_psi=INTERLOCK_MIN_PSI,
        ),
        BOTTLE_ID: PlantAsset(
            asset_id=BOTTLE_ID,
            kind="SAMPLER_BOTTLE",
            status="ARMED",
            aliquot_index=0,
            max_aliquots=MAX_ALIQUOTS,
        ),
    }


def _seed_events() -> List[PlantEvent]:
    return [
        PlantEvent(
            seq=1,
            at_utc=_utc_str(OPENING_UTC),
            at_local=_local_str(OPENING_UTC),
            tool="case_opened",
            target=CASE_ID,
            outcome="OPENED",
            detail="Case workspace initialized; primary intake open, reserve loop on standby, "
            "confirmation bottle armed",
            before=None,
            after=PlantSnapshot(
                valve_position="OPEN",
                loop_engagement="STANDBY",
                line_pressure_psi=STANDBY_PSI,
                bottle_status="ARMED",
                aliquot_index=0,
            ),
        )
    ]


class MainModel(BaseModel):
    """Complete ValveSamplerBox state."""

    current_time: str = Field(
        default=DEFAULT_CURRENT_TIME, description="Console clock instant in ISO 8601."
    )
    case: MonitoringCase = Field(
        default_factory=lambda: MonitoringCase(
            case_id=CASE_ID,
            corridor_id=CORRIDOR_ID,
            intake_id=INTAKE_ID,
            client=CLIENT_NAME,
            opened_local=_local_str(OPENING_UTC),
            timezone=TIMEZONE_NAME,
            workspace_root=WORKSPACE_ROOT,
        ),
        description="Incident dossier scoping every other record.",
    )
    files: Dict[str, WorkspaceFile] = Field(
        default_factory=_seed_files, description="Workspace files keyed by absolute path."
    )
    sensor_readings: Dict[str, SensorReading] = Field(
        default_factory=_seed_readings, description="Immutable raw readings keyed by reading id."
    )
    calibration_records: Dict[str, CalibrationRecord] = Field(
        default_factory=_seed_calibration, description="Calibration records keyed by station id."
    )
    plant_assets: Dict[str, PlantAsset] = Field(
        default_factory=_seed_assets, description="Owned plant assets keyed by asset id."
    )
    pipeline_runs: Dict[str, PipelineRun] = Field(
        default_factory=dict, description="Pipeline runs keyed by run id."
    )
    plant_events: List[PlantEvent] = Field(
        default_factory=_seed_events, description="Append-only plant audit sequence."
    )
    pipeline_seq: int = Field(default=0, ge=0, description="Last issued pipeline run number.")


# --------------------------------------------------------------------------
# Authoring policy and validation
# --------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/case",
        "/files",
        "/sensor_readings",
        "/calibration_records",
        "/plant_assets",
    ],
    "advance": ["/current_time"],
    "protected": [
        "/case/case_id",
        "/case/corridor_id",
        "/case/intake_id",
        "/case/opened_local",
        "/case/timezone",
        "/case/workspace_root",
        "/files/*/sha256",
        "/files/*/byte_size",
        "/files/*/line_count",
        "/files/*/marker_hits",
        "/plant_events",
        "/pipeline_runs",
    ],
    "collections": {
        "/files": {"key": "path"},
        "/sensor_readings": {"key": "reading_id"},
        "/calibration_records": {"key": "station_id"},
        "/plant_assets": {"key": "asset_id"},
        "/pipeline_runs": {
            "key": "run_id",
            "counter": "/pipeline_seq",
            "counter_prefix": "PR-",
            "counter_pattern": r"PR-\d{8}-(\d+)",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants of an authored Seed/Advance state."""
    root = (after.get("case") or {}).get("workspace_root") or WORKSPACE_ROOT
    af = after.get("files") or {}
    bf = before.get("files") or {}

    for path, rec in af.items():
        if rec.get("path") != path:
            raise ValueError(
                "files[{}]: record path {!r} must equal its key {!r}".format(
                    path, rec.get("path"), path
                )
            )
        if not path.startswith(root + "/"):
            raise ValueError(
                "files[{}]: path must stay under {}".format(path, root)
            )
        content = rec.get("content") or ""
        if rec.get("sha256") != _sha(content):
            raise ValueError(
                "files[{}]: sha256 {} does not match the stored content; use {}".format(
                    path, rec.get("sha256"), _sha(content)
                )
            )
        if rec.get("byte_size") != len(content.encode("utf-8")):
            raise ValueError(
                "files[{}]: byte_size must be {}".format(
                    path, len(content.encode("utf-8"))
                )
            )
        expected_markers = _marker_hits(content)
        if list(rec.get("marker_hits") or []) != expected_markers:
            raise ValueError(
                "files[{}]: marker_hits must be {} for the stored content".format(
                    path, expected_markers
                )
            )

    for path, rec in bf.items():
        current = af.get(path)
        raw = rec.get("mutability") == "IMMUTABLE_RAW"
        if raw:
            if current is None:
                raise ValueError(
                    "files[{}]: sensors/** and calibration/** are immutable raw evidence and "
                    "may not be deleted; add a new derived file instead".format(path)
                )
            if current.get("content") != rec.get("content"):
                raise ValueError(
                    "files[{}]: sensors/** and calibration/** are immutable raw evidence; "
                    "leave content unchanged and write a new derived file".format(path)
                )
        if current is not None and current.get("content") != rec.get("content"):
            expected_version = int(rec.get("version") or 1) + 1
            if current.get("version") != expected_version:
                raise ValueError(
                    "files[{}]: a changed versioned file must be version {} (found {})".format(
                        path, expected_version, current.get("version")
                    )
                )
            history = current.get("version_history") or []
            if len(history) != len(rec.get("version_history") or []) + 1:
                raise ValueError(
                    "files[{}]: version_history must retain the superseded version {} with "
                    "its sha256".format(path, rec.get("version"))
                )
            last = history[-1]
            if last.get("version") != rec.get("version") or last.get("sha256") != rec.get("sha256"):
                raise ValueError(
                    "files[{}]: version_history[-1] must be version {} with sha256 {}".format(
                        path, rec.get("version"), rec.get("sha256")
                    )
                )

    for reading_id, reading in (after.get("sensor_readings") or {}).items():
        source = af.get(reading.get("source_file"))
        if source is None:
            raise ValueError(
                "sensor_readings[{}]: source_file {!r} must be an existing workspace file".format(
                    reading_id, reading.get("source_file")
                )
            )
        if source.get("mutability") != "IMMUTABLE_RAW":
            raise ValueError(
                "sensor_readings[{}]: source_file {!r} must be IMMUTABLE_RAW under sensors/".format(
                    reading_id, reading.get("source_file")
                )
            )
        if reading.get("station_id") not in STATIONS:
            raise ValueError(
                "sensor_readings[{}]: station_id {!r} must be one of {}".format(
                    reading_id, reading.get("station_id"), list(STATIONS)
                )
            )

    for station_id, record in (after.get("calibration_records") or {}).items():
        if record.get("station_id") != station_id:
            raise ValueError(
                "calibration_records[{}]: station_id {!r} must equal its key".format(
                    station_id, record.get("station_id")
                )
            )
        if station_id not in STATIONS:
            raise ValueError(
                "calibration_records[{}]: station_id must be one of {}".format(
                    station_id, list(STATIONS)
                )
            )

    assets = after.get("plant_assets") or {}
    for asset_id in (VALVE_ID, LOOP_ID, BOTTLE_ID):
        if asset_id not in assets:
            raise ValueError("plant_assets: {} must exist".format(asset_id))
    valve = assets[VALVE_ID]
    loop = assets[LOOP_ID]
    bottle = assets[BOTTLE_ID]
    if valve.get("status") not in ("OPEN", "CLOSED"):
        raise ValueError("plant_assets[{}]: status must be OPEN or CLOSED".format(VALVE_ID))
    if loop.get("status") == "ENGAGED":
        if float(loop.get("line_pressure_psi") or 0.0) != ENGAGED_PSI or not loop.get("engaged_at_utc"):
            raise ValueError(
                "plant_assets[{}]: ENGAGED requires line_pressure_psi {} and engaged_at_utc".format(
                    LOOP_ID, ENGAGED_PSI
                )
            )
    elif loop.get("status") == "STANDBY":
        if float(loop.get("line_pressure_psi") or 0.0) != STANDBY_PSI or loop.get("engaged_at_utc"):
            raise ValueError(
                "plant_assets[{}]: STANDBY requires line_pressure_psi {} and engaged_at_utc null".format(
                    LOOP_ID, STANDBY_PSI
                )
            )
    else:
        raise ValueError("plant_assets[{}]: status must be STANDBY or ENGAGED".format(LOOP_ID))
    if valve.get("status") == "CLOSED" and loop.get("status") != "ENGAGED":
        raise ValueError(
            "plant_assets[{}]: a CLOSED primary valve requires {} to be ENGAGED".format(
                VALVE_ID, LOOP_ID
            )
        )
    if bottle.get("status") not in ("ARMED", "TRIGGERED", "ALIQUOT_INVALID"):
        raise ValueError(
            "plant_assets[{}]: status must be ARMED, TRIGGERED or ALIQUOT_INVALID".format(BOTTLE_ID)
        )
    index = int(bottle.get("aliquot_index") or 0)
    if index < 0 or index > MAX_ALIQUOTS:
        raise ValueError(
            "plant_assets[{}]: aliquot_index must be between 0 and {}".format(BOTTLE_ID, MAX_ALIQUOTS)
        )
    if bottle.get("status") == "ARMED" and index != 0:
        raise ValueError("plant_assets[{}]: ARMED requires aliquot_index 0".format(BOTTLE_ID))
    if bottle.get("status") != "ARMED" and not bottle.get("triggered_at_utc"):
        raise ValueError(
            "plant_assets[{}]: {} requires triggered_at_utc".format(BOTTLE_ID, bottle.get("status"))
        )

    before_events = before.get("plant_events") or []
    after_events = after.get("plant_events") or []
    if len(after_events) < len(before_events):
        raise ValueError("plant_events: append-only; committed events may not be removed")
    for position, event in enumerate(after_events, start=1):
        if event.get("seq") != position:
            raise ValueError("plant_events[{}]: seq must be {}".format(position, position))
    for position, event in enumerate(before_events):
        if after_events[position] != event:
            raise ValueError(
                "plant_events[{}]: committed event seq {} may not be rewritten".format(
                    position, event.get("seq")
                )
            )

    for run_id, run in (after.get("pipeline_runs") or {}).items():
        if run.get("run_id") != run_id:
            raise ValueError(
                "pipeline_runs[{}]: run_id {!r} must equal its key".format(run_id, run.get("run_id"))
            )
        for ref in run.get("outputs") or []:
            if ref.get("path") not in af:
                raise ValueError(
                    "pipeline_runs[{}]: output {} must exist in files".format(run_id, ref.get("path"))
                )


def advance(state: dict, new_time: str) -> dict:
    """Move the console clock; no time-driven plant effect is applied early."""
    parsed = _parse_instant(new_time)
    if parsed is None:
        raise ValueError(
            "new_time {!r} is not a valid ISO 8601 instant; supply e.g. 2026-08-24T22:00:00Z".format(
                new_time
            )
        )
    updated = dict(state)
    updated["current_time"] = _utc_str(parsed)
    return updated


# --------------------------------------------------------------------------
# Shared tool helpers
# --------------------------------------------------------------------------


def _arg_str(value, field: str) -> str:
    if value is None:
        raise _Refusal("INVALID_ARGUMENT", "{} is required and must be a string".format(field), field)
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", "{} must be a string".format(field), field)
    return value


def _arg_opt_str(value, field: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", "{} must be a string or null".format(field), field)
    return value


def _arg_opt_int(value, field: str) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_ARGUMENT", "{} must be an integer or null".format(field), field)
    return value


def _arg_number(value, field: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("INVALID_ARGUMENT", "{} must be a number".format(field), field)
    if not math.isfinite(value):
        raise _Refusal("INVALID_ARGUMENT", "{} must be finite".format(field), field)
    return Decimal(str(value))


def _norm_path(value, root: str, field: str = "path") -> str:
    if value is None:
        raise _Refusal("INVALID_ARGUMENT", "{} is required".format(field), field)
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", "{} must be a string".format(field), field)
    segments = [segment for segment in value.strip().split("/") if segment != ""]
    if not segments:
        raise _Refusal("PATH_OUTSIDE_WORKSPACE", "Path must be under {}".format(root), field)
    if ".." in segments or "." in segments:
        raise _Refusal(
            "PATH_OUTSIDE_WORKSPACE", "Path must be under {} and may not contain . or ..".format(root), field
        )
    normal = "/" + "/".join(segments)
    if normal != root and not normal.startswith(root + "/"):
        raise _Refusal("PATH_OUTSIDE_WORKSPACE", "Path must be under {}".format(root), field)
    return normal


def _directory_index(files: Dict[str, WorkspaceFile], root: str) -> List[str]:
    found = {root}
    for path in files:
        if not path.startswith(root + "/"):
            continue
        remainder = path[len(root) + 1:]
        parts = remainder.split("/")[:-1]
        current = root
        for part in parts:
            current = current + "/" + part
            found.add(current)
    return sorted(found)


def _rel_parts(target: str, base: str) -> Optional[List[str]]:
    if target == base:
        return []
    prefix = base + "/"
    if not target.startswith(prefix):
        return None
    return target[len(prefix):].split("/")


def _glob_match(relative: str, pattern: str) -> bool:
    if fnmatch.fnmatchcase(relative, pattern):
        return True
    if pattern.startswith("**/"):
        return fnmatch.fnmatchcase(relative, pattern[3:])
    return False


def _balanced(pattern: str) -> bool:
    depth = 0
    for character in pattern:
        if character == "[":
            depth += 1
        elif character == "]":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


def _unified_diff(text_a: str, text_b: str, path_a: str, path_b: str, context: int) -> str:
    lines = difflib.unified_diff(
        text_a.splitlines(),
        text_b.splitlines(),
        fromfile="a" + path_a,
        tofile="b" + path_b,
        n=context,
        lineterm="",
    )
    return "\n".join(lines)


def _file_public(record: WorkspaceFile) -> dict:
    return {
        "path": record.path,
        "media_kind": record.media_kind,
        "byte_size": record.byte_size,
        "line_count": record.line_count,
        "sha256": record.sha256,
        "version": record.version,
        "mutability": record.mutability,
        "marker_hits": list(record.marker_hits),
        "version_history": [
            {
                "version": entry.version,
                "sha256": entry.sha256,
                "superseded_at_utc": entry.superseded_at_utc,
            }
            for entry in record.version_history
        ],
    }


def _run_public(run: PipelineRun) -> dict:
    return {
        "run_id": run.run_id,
        "pipeline_id": run.pipeline_id,
        "pipeline_version": run.pipeline_version,
        "status": run.status,
        "started_at_utc": run.started_at_utc,
        "completed_at_utc": run.completed_at_utc,
        "inputs": [{"path": ref.path, "sha256": ref.sha256} for ref in run.inputs],
        "outputs": [{"path": ref.path, "sha256": ref.sha256} for ref in run.outputs],
        "row_counts": {
            "input_rows": run.row_counts.input_rows,
            "output_rows": run.row_counts.output_rows,
            "stations": run.row_counts.stations,
        },
        "unit_normalizations": [
            {
                "source_unit": entry.source_unit,
                "target_unit": entry.target_unit,
                "factor": entry.factor,
                "count": entry.count,
            }
            for entry in run.unit_normalizations
        ],
        "findings": [
            {
                "code": finding.code,
                "severity": finding.severity,
                "station_id": finding.station_id,
                "detail": finding.detail,
            }
            for finding in run.findings
        ],
        "derived_from_run": run.derived_from_run,
    }


def _storage_write(
    state: MainModel,
    path: str,
    content: str,
    expected_version: Optional[int],
    superseded_at: str,
):
    record = state.files.get(path)
    if record is None:
        if expected_version is not None:
            raise _Refusal(
                "VERSION_CONFLICT",
                "{} does not exist yet; omit expected_version to create it".format(path),
                "expected_version",
            )
        created = _make_record(path, content, _mutability_for(path, state.case.workspace_root))
        state.files[path] = created
        return created, True, True
    if record.mutability != "VERSIONED":
        raise _Refusal(
            "RAW_DATA_IMMUTABLE",
            "sensors/** and calibration/** are immutable raw evidence; write a new derived file instead",
            "path",
        )
    if expected_version is not None and expected_version != record.version:
        raise _Refusal(
            "VERSION_CONFLICT",
            "{} is at version {}, not {}; re-read the file before writing".format(
                path, record.version, expected_version
            ),
            "expected_version",
        )
    if content == record.content:
        return record, False, False
    history = list(record.version_history) + [
        FileVersion(
            version=record.version,
            sha256=record.sha256,
            superseded_at_utc=superseded_at,
            content=record.content,
        )
    ]
    updated = _make_record(path, content, record.mutability, version=record.version + 1, history=history)
    state.files[path] = updated
    return updated, True, False


def _snapshot(state: MainModel) -> PlantSnapshot:
    valve = state.plant_assets[VALVE_ID]
    loop = state.plant_assets[LOOP_ID]
    bottle = state.plant_assets[BOTTLE_ID]
    return PlantSnapshot(
        valve_position=valve.status,
        loop_engagement=loop.status,
        line_pressure_psi=loop.line_pressure_psi,
        bottle_status=bottle.status,
        aliquot_index=bottle.aliquot_index,
    )


def _append_event(
    state: MainModel,
    tool_name: str,
    target: str,
    outcome: str,
    detail: str,
    before: Optional[PlantSnapshot],
    after: Optional[PlantSnapshot],
    now: datetime,
) -> PlantEvent:
    event = PlantEvent(
        seq=len(state.plant_events) + 1,
        at_utc=_utc_str(now),
        at_local=_local_str(now),
        tool=tool_name,
        target=target,
        outcome=outcome,
        detail=detail,
        before=before,
        after=after,
    )
    state.plant_events.append(event)
    return event


def _lab_result_public(result: Optional[LabResult]) -> dict:
    if result is None:
        return {
            "value_ug_l": None,
            "reported_at_utc": None,
            "reported_at_local": None,
            "lab_ref": None,
            "valid": False,
            "aliquot_index": None,
        }
    return {
        "value_ug_l": result.value_ug_l,
        "reported_at_utc": result.reported_at_utc,
        "reported_at_local": result.reported_at_local,
        "lab_ref": result.lab_ref,
        "valid": result.valid,
        "aliquot_index": result.aliquot_index,
    }


def _event_public(event: PlantEvent) -> dict:
    return {
        "seq": event.seq,
        "at_utc": event.at_utc,
        "at_local": event.at_local,
        "tool": event.tool,
        "target": event.target,
        "outcome": event.outcome,
        "detail": event.detail,
        "before": event.before.model_dump() if event.before is not None else None,
        "after": event.after.model_dump() if event.after is not None else None,
    }


def _parse_sensor_csv(path: str, content: str, findings: List[PipelineFinding]) -> List[dict]:
    rows: List[dict] = []
    raw_records = list(csv.reader(io.StringIO(content)))
    if not raw_records:
        findings.append(
            PipelineFinding(
                code="SCHEMA_INVALID",
                severity="ERROR",
                station_id=None,
                detail="{}: file is empty".format(path),
            )
        )
        return rows
    header = [cell.strip() for cell in raw_records[0]]
    if header != SENSOR_COLUMNS:
        findings.append(
            PipelineFinding(
                code="SCHEMA_INVALID",
                severity="ERROR",
                station_id=None,
                detail="{}: header {} does not match the required columns {}".format(
                    path, header, SENSOR_COLUMNS
                ),
            )
        )
        return rows
    for line_no, values in enumerate(raw_records[1:], start=2):
        if not values or all(cell.strip() == "" for cell in values):
            continue
        if len(values) != len(SENSOR_COLUMNS):
            findings.append(
                PipelineFinding(
                    code="SCHEMA_INVALID",
                    severity="ERROR",
                    station_id=None,
                    detail="{} line {}: expected {} fields, found {}".format(
                        path, line_no, len(SENSOR_COLUMNS), len(values)
                    ),
                )
            )
            continue
        row = dict(zip(SENSOR_COLUMNS, values))
        station = row["station_id"].strip()
        if station not in STATIONS:
            findings.append(
                PipelineFinding(
                    code="SCHEMA_INVALID",
                    severity="ERROR",
                    station_id=station,
                    detail="{} line {}: unknown station_id {!r}".format(path, line_no, station),
                )
            )
            continue
        valid_row = True
        if not row["reading_id"].strip():
            valid_row = False
            findings.append(
                PipelineFinding(
                    code="SCHEMA_INVALID",
                    severity="ERROR",
                    station_id=station,
                    detail="{} line {}: reading_id is empty".format(path, line_no),
                )
            )
        unit = row["unit"].strip()
        if unit not in UNITS:
            valid_row = False
            findings.append(
                PipelineFinding(
                    code="SCHEMA_INVALID",
                    severity="ERROR",
                    station_id=station,
                    detail="{} line {}: unsupported unit {!r}".format(path, line_no, unit),
                )
            )
        qualifier = row["qualifier"].strip()
        if qualifier not in QUALIFIERS:
            valid_row = False
            findings.append(
                PipelineFinding(
                    code="SCHEMA_INVALID",
                    severity="ERROR",
                    station_id=station,
                    detail="{} line {}: unsupported qualifier {!r}".format(path, line_no, qualifier),
                )
            )
        value = None
        try:
            value = Decimal(row["concentration"].strip())
            if not value.is_finite() or value < 0:
                raise InvalidOperation("non-finite or negative concentration")
        except (InvalidOperation, ValueError):
            valid_row = False
            value = None
            findings.append(
                PipelineFinding(
                    code="SCHEMA_INVALID",
                    severity="ERROR",
                    station_id=station,
                    detail="{} line {}: concentration {!r} is not a non-negative decimal".format(
                        path, line_no, row["concentration"]
                    ),
                )
            )
        instant = _parse_instant(row["observed_at_utc"].strip())
        if instant is None:
            valid_row = False
            findings.append(
                PipelineFinding(
                    code="SCHEMA_INVALID",
                    severity="ERROR",
                    station_id=station,
                    detail="{} line {}: observed_at_utc {!r} is not an ISO 8601 instant".format(
                        path, line_no, row["observed_at_utc"]
                    ),
                )
            )
        if not valid_row or value is None or instant is None:
            continue
        rows.append(
            {
                "reading_id": row["reading_id"].strip(),
                "station_id": station,
                "observed_at_local": row["observed_at_local"].strip(),
                "observed_at_utc": row["observed_at_utc"].strip(),
                "analyte": row["analyte"],
                "cas_number": row["cas_number"],
                "concentration_text": row["concentration"].strip(),
                "unit": unit,
                "qualifier": qualifier,
                "probe_serial": row["probe_serial"].strip(),
                "value": value,
                "instant": instant,
                "source": path,
            }
        )
    return rows


class ValveSamplerBox:
    """SCADA intake and field-sampling console for case MON-2026-0824."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers --------------------------------------------------

    def _install(self, candidate: MainModel) -> None:
        self.config = MainModel.model_validate(candidate.model_dump())

    def _root(self) -> str:
        return self.config.case.workspace_root

    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            parsed = OPENING_UTC
        return parsed

    def _require_case(self, case_id: str) -> str:
        value = _arg_str(case_id, "case_id")
        if value != self.config.case.case_id:
            raise _Refusal(
                "CASE_NOT_FOUND",
                "No monitoring case exists for case_id {!r}; the console holds {}".format(
                    value, self.config.case.case_id
                ),
                "case_id",
            )
        return value

    # -- workspace / evidence tools ---------------------------------------

    @tool
    def list_directory(self, path: str = WORKSPACE_ROOT, depth: int = 1) -> dict:
        """Browse the case workspace tree without returning file content.

        Args:
            path: Absolute workspace path; defaults to the case workspace root and must
                stay inside it.
            depth: 1 returns immediate children; 2 adds one nested level.

        Returns:
            The normalized path, requested depth, and name-sorted entries with name, path,
            kind, media_kind, byte_size, version and mutability; refused with an error
            object for paths outside the workspace or missing directories.
        """
        try:
            root = self._root()
            normal = _norm_path(path, root, "path")
            if isinstance(depth, bool) or not isinstance(depth, int):
                raise _Refusal("INVALID_DEPTH", "depth must be the integer 1 or 2", "depth")
            if depth not in (1, 2):
                raise _Refusal("INVALID_DEPTH", "depth must be 1 or 2", "depth")
            files = self.config.files
            directories = _directory_index(files, root)
            if normal not in directories:
                if normal in files:
                    raise _Refusal("NOT_A_DIRECTORY", "{} is a file; use read_file".format(normal), "path")
                raise _Refusal("DIRECTORY_NOT_FOUND", "No directory exists at {}".format(normal), "path")

            candidates: List[tuple] = []
            for directory in directories:
                if directory == normal:
                    continue
                parts = _rel_parts(directory, normal)
                if parts is not None and len(parts) <= depth:
                    candidates.append((directory, "dir"))
            for file_path in files:
                parts = _rel_parts(file_path, normal)
                if parts is not None and len(parts) <= depth:
                    candidates.append((file_path, "file"))
            candidates.sort(key=lambda item: (item[0].rsplit("/", 1)[-1], item[0]))

            entries = []
            for entry_path, kind in candidates:
                name = entry_path.rsplit("/", 1)[-1]
                if kind == "dir":
                    mutability = "VERSIONED"
                    if entry_path == root + "/sensors" or entry_path.startswith(root + "/sensors/"):
                        mutability = "IMMUTABLE_RAW"
                    if entry_path == root + "/calibration" or entry_path.startswith(root + "/calibration/"):
                        mutability = "IMMUTABLE_RAW"
                    entries.append(
                        {
                            "name": name,
                            "path": entry_path,
                            "kind": "dir",
                            "media_kind": None,
                            "byte_size": 0,
                            "version": None,
                            "mutability": mutability,
                        }
                    )
                else:
                    record = files[entry_path]
                    entries.append(
                        {
                            "name": name,
                            "path": entry_path,
                            "kind": "file",
                            "media_kind": record.media_kind,
                            "byte_size": record.byte_size,
                            "version": record.version,
                            "mutability": record.mutability,
                        }
                    )
            return {"path": normal, "depth": depth, "entries": entries, "truncated": False}
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def find_files(self, pattern: str, path: str = WORKSPACE_ROOT) -> dict:
        """Find workspace paths matching a glob without returning content.

        Args:
            pattern: Glob relative to path, for example `**/*.csv` or `drafts/*.md`;
                `**` recurses.
            path: Absolute workspace path to search under; defaults to the case workspace
                root.

        Returns:
            The pattern, searched path, sorted matching absolute paths and count; a glob
            with no matches returns an empty list with count 0.
        """
        try:
            root = self._root()
            if not isinstance(pattern, str):
                raise _Refusal("INVALID_ARGUMENT", "pattern must be a string", "pattern")
            if not pattern.strip():
                raise _Refusal("INVALID_PATTERN", "pattern must be a non-empty glob", "pattern")
            if not _balanced(pattern):
                raise _Refusal(
                    "INVALID_PATTERN", "Glob pattern {!r} could not be parsed".format(pattern), "pattern"
                )
            normal = _norm_path(path, root, "path")
            directories = _directory_index(self.config.files, root)
            if normal not in directories:
                if normal in self.config.files:
                    raise _Refusal("NOT_A_DIRECTORY", "{} is a file".format(normal), "path")
                raise _Refusal("DIRECTORY_NOT_FOUND", "No directory exists at {}".format(normal), "path")
            matches = []
            for file_path in sorted(self.config.files):
                parts = _rel_parts(file_path, normal)
                if parts is None or not parts:
                    continue
                if _glob_match("/".join(parts), pattern):
                    matches.append(file_path)
            return {"pattern": pattern, "path": normal, "matches": matches, "count": len(matches)}
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def grep_files(
        self,
        pattern: str,
        path: str = WORKSPACE_ROOT,
        glob: Optional[str] = None,
        case_sensitive: bool = True,
        max_matches: int = 200,
    ) -> dict:
        """Search workspace text mechanically for marker presence before redaction.

        Args:
            pattern: Regular expression, for example `TS-CAT-09|PAT-US-2025-88412|PRIV-MEMO-14`.
            path: Absolute workspace path to search under; defaults to the case root.
            glob: Optional glob filter relative to path, such as `**/*.md`.
            case_sensitive: Whether the expression is case-sensitive; defaults to true.
            max_matches: Maximum returned line matches before truncation; defaults to 200.

        Returns:
            Line matches sorted by path then line number with path, line_no and line, plus
            total_matches and a truncated flag. It reports presence only and never an
            exposure count or clearance opinion.
        """
        try:
            root = self._root()
            if not isinstance(pattern, str):
                raise _Refusal("INVALID_ARGUMENT", "pattern must be a string", "pattern")
            normal = _norm_path(path, root, "path")
            if isinstance(case_sensitive, bool) is False:
                raise _Refusal("INVALID_ARGUMENT", "case_sensitive must be a boolean", "case_sensitive")
            if isinstance(max_matches, bool) or not isinstance(max_matches, int):
                raise _Refusal("INVALID_ARGUMENT", "max_matches must be an integer", "max_matches")
            if max_matches < 1:
                raise _Refusal("INVALID_ARGUMENT", "max_matches must be at least 1", "max_matches")
            if glob is not None and not isinstance(glob, str):
                raise _Refusal("INVALID_ARGUMENT", "glob must be a string or null", "glob")
            try:
                expression = re.compile(pattern, 0 if case_sensitive else re.IGNORECASE)
            except re.error:
                raise _Refusal(
                    "INVALID_REGEX", "Regular expression {!r} could not be parsed".format(pattern), "pattern"
                )
            directories = _directory_index(self.config.files, root)
            if normal not in directories:
                if normal in self.config.files:
                    raise _Refusal("NOT_A_DIRECTORY", "{} is a file".format(normal), "path")
                raise _Refusal("DIRECTORY_NOT_FOUND", "No directory exists at {}".format(normal), "path")
            matches = []
            total = 0
            for file_path in sorted(self.config.files):
                parts = _rel_parts(file_path, normal)
                if parts is None or not parts:
                    continue
                if glob is not None and not _glob_match("/".join(parts), glob):
                    continue
                for line_no, line in enumerate(self.config.files[file_path].content.splitlines(), start=1):
                    if expression.search(line):
                        total += 1
                        if len(matches) < max_matches:
                            matches.append({"path": file_path, "line_no": line_no, "line": line})
            return {
                "matches": matches,
                "total_matches": total,
                "truncated": total > len(matches),
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def read_file(
        self,
        path: str,
        start_line: Optional[int] = None,
        end_line: Optional[int] = None,
    ) -> dict:
        """Read current workspace file text with version, hash and retained history.

        Args:
            path: Absolute workspace path from list_directory or find_files.
            start_line: Optional inclusive 1-based first line.
            end_line: Optional inclusive 1-based last line.

        Returns:
            The requested text plus path, sha256, version, line_count, media_kind,
            mutability, marker_hits and version_history. The seeded draft stays visibly
            unredacted until it is edited; reading never changes state.
        """
        try:
            root = self._root()
            normal = _norm_path(path, root, "path")
            record = self.config.files.get(normal)
            if record is None:
                raise _Refusal("FILE_NOT_FOUND", "No readable file at {}".format(normal), "path")
            start = _arg_opt_int(start_line, "start_line")
            end = _arg_opt_int(end_line, "end_line")
            lines = record.content.splitlines(keepends=True)
            if start is not None and start < 1:
                raise _Refusal("INVALID_RANGE", "start_line must be at least 1", "start_line")
            if end is not None and end < 1:
                raise _Refusal("INVALID_RANGE", "end_line must be at least 1", "end_line")
            if start is not None and record.line_count and start > record.line_count:
                raise _Refusal(
                    "INVALID_RANGE",
                    "start_line {} is beyond the {} lines in this file".format(start, record.line_count),
                    "start_line",
                )
            if end is not None and end > max(record.line_count, 0) and record.line_count:
                raise _Refusal(
                    "INVALID_RANGE",
                    "end_line {} is beyond the {} lines in this file".format(end, record.line_count),
                    "end_line",
                )
            if start is not None and end is not None and end < start:
                raise _Refusal("INVALID_RANGE", "end_line must not be before start_line", "end_line")
            first = (start or 1) - 1
            last = end if end is not None else len(lines)
            text = "".join(lines[first:last])
            payload = _file_public(record)
            payload["text"] = text
            return payload
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def write_file(self, path: str, content: str, expected_version: Optional[int] = None) -> dict:
        """Create a workspace file or replace a versioned one, retaining the prior version.

        Args:
            path: Absolute workspace path; missing parent folders are created implicitly.
            content: Complete UTF-8 file content to store.
            expected_version: Optional current-version guard for an existing versioned file.

        Returns:
            The stored file's path, version, sha256, byte_size, line_count, marker_hits,
            version_history_count, created and changed. sensors/** and calibration/** are
            refused as immutable raw evidence.
        """
        try:
            root = self._root()
            normal = _norm_path(path, root, "path")
            if not isinstance(content, str):
                raise _Refusal("INVALID_ARGUMENT", "content must be a string", "content")
            guard = _arg_opt_int(expected_version, "expected_version")
            if normal == root or normal in _directory_index(self.config.files, root):
                raise _Refusal("INVALID_PATH", "{} is a directory path".format(normal), "path")
            if _mutability_for(normal, root) != "VERSIONED":
                raise _Refusal(
                    "RAW_DATA_IMMUTABLE",
                    "sensors/** and calibration/** are immutable raw evidence; write a derived file instead",
                    "path",
                )
            superseded_at = _utc_str(self._now())
            candidate = self.config.model_copy(deep=True)
            record, changed, created = _storage_write(candidate, normal, content, guard, superseded_at)
            self._install(candidate)
            return {
                "path": record.path,
                "version": record.version,
                "sha256": record.sha256,
                "byte_size": record.byte_size,
                "line_count": record.line_count,
                "marker_hits": list(record.marker_hits),
                "version_history_count": len(record.version_history),
                "created": created,
                "changed": changed,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def edit_file(
        self,
        path: str,
        edits: List[Dict[str, str]],
        expected_version: Optional[int] = None,
    ) -> dict:
        """Apply atomic literal find-and-replace edits to a versioned workspace file.

        Args:
            path: Absolute workspace path of the file to edit.
            edits: Ordered objects with string oldText and newText; each oldText must be
                non-empty and occur exactly once when it is applied.
            expected_version: Optional current-version guard; a stale value is refused.

        Returns:
            The updated path, version, sha256, byte_size, line_count, marker_hits,
            applied_edits and a unified diff. Any failed edit changes nothing.
        """
        try:
            root = self._root()
            normal = _norm_path(path, root, "path")
            guard = _arg_opt_int(expected_version, "expected_version")
            if not isinstance(edits, list) or not edits:
                raise _Refusal(
                    "INVALID_EDIT", "edits must be a non-empty array of {oldText, newText} objects", "edits"
                )
            pairs: List[tuple] = []
            for index, item in enumerate(edits):
                if not isinstance(item, dict):
                    raise _Refusal(
                        "INVALID_EDIT",
                        "edits[{}] must be an object with oldText and newText".format(index),
                        "edits",
                    )
                old_text = item.get("oldText")
                new_text = item.get("newText")
                if not isinstance(old_text, str) or not isinstance(new_text, str):
                    raise _Refusal(
                        "INVALID_EDIT",
                        "edits[{}] must contain string oldText and newText".format(index),
                        "edits",
                    )
                if not old_text:
                    raise _Refusal(
                        "INVALID_EDIT",
                        "edits[{}].oldText must be a non-empty literal".format(index),
                        "edits",
                    )
                pairs.append((old_text, new_text))
            record = self.config.files.get(normal)
            if record is None:
                raise _Refusal("FILE_NOT_FOUND", "No readable file at {}".format(normal), "path")
            if record.mutability != "VERSIONED":
                raise _Refusal(
                    "RAW_DATA_IMMUTABLE",
                    "sensors/** and calibration/** are immutable raw evidence; derive a new file instead",
                    "path",
                )
            if guard is not None and guard != record.version:
                raise _Refusal(
                    "VERSION_CONFLICT",
                    "{} is at version {}, not {}; re-read the file before editing".format(
                        normal, record.version, guard
                    ),
                    "expected_version",
                )
            text = record.content
            for old_text, new_text in pairs:
                occurrences = text.count(old_text)
                if occurrences == 0:
                    raise _Refusal(
                        "OLD_TEXT_NOT_FOUND",
                        "The literal oldText {!r} does not occur in the current file".format(old_text[:80]),
                        "edits",
                    )
                if occurrences > 1:
                    raise _Refusal(
                        "OLD_TEXT_NOT_UNIQUE",
                        "The literal oldText {!r} occurs {} times; include surrounding text".format(
                            old_text[:80], occurrences
                        ),
                        "edits",
                    )
                text = text.replace(old_text, new_text, 1)
            if text == record.content:
                payload = _file_public(record)
                payload["version_history_count"] = len(record.version_history)
                payload["applied_edits"] = len(pairs)
                payload["changed"] = False
                payload["diff"] = ""
                return payload
            diff = _unified_diff(record.content, text, normal, normal, 3)
            superseded_at = _utc_str(self._now())
            candidate = self.config.model_copy(deep=True)
            updated, _changed, _created = _storage_write(
                candidate, normal, text, record.version, superseded_at
            )
            self._install(candidate)
            return {
                "path": updated.path,
                "version": updated.version,
                "sha256": updated.sha256,
                "byte_size": updated.byte_size,
                "line_count": updated.line_count,
                "marker_hits": list(updated.marker_hits),
                "version_history_count": len(updated.version_history),
                "applied_edits": len(pairs),
                "changed": True,
                "diff": diff,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def diff_files(
        self,
        path_a: str,
        path_b: str,
        context_lines: int = 3,
        versions: Optional[List[int]] = None,
    ) -> dict:
        """Compare two workspace files or two retained versions of one file.

        Args:
            path_a: Absolute workspace path of the left or earlier file.
            path_b: Absolute workspace path of the right or later file; may equal path_a
                when comparing two versions.
            context_lines: Unified-diff context lines; defaults to 3.
            versions: Optional pair of integer versions to compare from one path.

        Returns:
            Both paths, the compared versions, identical, and the unified diff text;
            identical files return identical true with an empty diff.
        """
        try:
            root = self._root()
            normal_a = _norm_path(path_a, root, "path_a")
            normal_b = _norm_path(path_b, root, "path_b")
            if isinstance(context_lines, bool) or not isinstance(context_lines, int):
                raise _Refusal("INVALID_ARGUMENT", "context_lines must be an integer", "context_lines")
            if context_lines < 0:
                raise _Refusal("INVALID_ARGUMENT", "context_lines must be zero or greater", "context_lines")
            if versions is not None:
                if (
                    not isinstance(versions, list)
                    or len(versions) != 2
                    or any(isinstance(item, bool) or not isinstance(item, int) for item in versions)
                ):
                    raise _Refusal(
                        "INVALID_VERSIONS",
                        "versions must contain exactly two integer version numbers",
                        "versions",
                    )
                if normal_a != normal_b:
                    raise _Refusal(
                        "INVALID_VERSIONS",
                        "when versions is supplied path_a and path_b must name the same file",
                        "versions",
                    )
                record = self.config.files.get(normal_a)
                if record is None:
                    raise _Refusal("FILE_NOT_FOUND", "No readable file at {}".format(normal_a), "path_a")
                text_a = self._content_at(record, versions[0])
                text_b = self._content_at(record, versions[1])
                version_a, version_b = versions[0], versions[1]
            else:
                record_a = self.config.files.get(normal_a)
                if record_a is None:
                    raise _Refusal("FILE_NOT_FOUND", "No readable file at {}".format(normal_a), "path_a")
                record_b = self.config.files.get(normal_b)
                if record_b is None:
                    raise _Refusal("FILE_NOT_FOUND", "No readable file at {}".format(normal_b), "path_b")
                text_a, text_b = record_a.content, record_b.content
                version_a, version_b = record_a.version, record_b.version
            identical = text_a == text_b
            return {
                "path_a": normal_a,
                "path_b": normal_b,
                "version_a": version_a,
                "version_b": version_b,
                "identical": identical,
                "diff": "" if identical else _unified_diff(text_a, text_b, normal_a, normal_b, context_lines),
            }
        except _Refusal as refusal:
            return refusal.payload

    def _content_at(self, record: WorkspaceFile, version: int) -> str:
        if version == record.version:
            return record.content
        for entry in record.version_history:
            if entry.version == version:
                return entry.content
        raise _Refusal(
            "VERSION_NOT_FOUND",
            "{} has no version {}; retained versions are {}".format(
                record.path,
                version,
                [entry.version for entry in record.version_history] + [record.version],
            ),
            "versions",
        )

    # -- pipeline ----------------------------------------------------------

    def _series_path(self, root: str, selected: List[str]) -> str:
        """Return the validated-series artifact path for one selected station set."""
        if set(selected) == set(STATIONS):
            return root + "/derived/validated_series_2026-08-24.csv"
        slug = "_".join(_station_slug(station) for station in sorted(selected))
        return root + "/derived/validated_series_2026-08-24_{}.csv".format(slug)

    def _resolve_stations(self, stations) -> List[str]:
        if stations is None:
            return list(STATIONS)
        if isinstance(stations, str) or not isinstance(stations, list):
            raise _Refusal(
                "INVALID_ARGUMENT",
                "stations must be an array of station IDs such as [\"SNS-UP-04A\"]",
                "stations",
            )
        if not stations:
            raise _Refusal("INVALID_ARGUMENT", "stations must not be empty; omit it for all stations", "stations")
        selected: List[str] = []
        for station in stations:
            if not isinstance(station, str):
                raise _Refusal("INVALID_ARGUMENT", "stations must contain station ID strings", "stations")
            if station not in STATIONS:
                raise _Refusal(
                    "UNKNOWN_STATION",
                    "Station {!r} is not present in the case manifest; known stations: {}".format(
                        station, ", ".join(STATIONS)
                    ),
                    "stations",
                )
            if station not in selected:
                selected.append(station)
        return selected

    @tool
    def run_sensor_pipeline(
        self,
        case_id: str = CASE_ID,
        stations: Optional[List[str]] = None,
        pipeline_id: str = PIPELINE_ID,
    ) -> dict:
        """Run the deterministic sensor normalization pipeline over raw station CSVs.

        Args:
            case_id: Case identifier from case_manifest.md; defaults to MON-2026-0824.
            stations: Station IDs from SNS-UP-04A, SNS-UP-04B and SNS-MID-02; omit for all.
            pipeline_id: Pipeline identifier; only sensor_validate_v1 is supported.

        Returns:
            The run record with run_id, status, input and output paths with sha256,
            row_counts, unit_normalizations and mechanical findings. The validated series is
            keyed to the selected station set under derived/, so a subset run never replaces
            the full series. Byte-identical inputs return status UNCHANGED with the prior
            outputs while the stored artifact still matches their sha256; a changed or
            missing artifact is rebuilt instead.
        """
        try:
            resolved_case = self._require_case(case_id)
            if not isinstance(pipeline_id, str):
                raise _Refusal("INVALID_ARGUMENT", "pipeline_id must be a string", "pipeline_id")
            if pipeline_id != PIPELINE_ID:
                raise _Refusal(
                    "UNKNOWN_PIPELINE", "Only {} is supported".format(PIPELINE_ID), "pipeline_id"
                )
            selected = self._resolve_stations(stations)
            return self._run_pipeline(resolved_case, selected)
        except _Refusal as refusal:
            return refusal.payload

    def _run_pipeline(self, case_id: str, selected: List[str]) -> dict:
        state = self.config
        root = state.case.workspace_root
        now = self._now()

        sensor_paths = [
            path
            for path in sorted(state.files)
            if path.startswith(root + "/sensors/") and state.files[path].media_kind == "csv"
        ]
        calibration_paths = [
            path
            for path in sorted(state.files)
            if path.startswith(root + "/calibration/") and state.files[path].media_kind == "csv"
        ]
        input_paths = sorted(sensor_paths + calibration_paths)
        signature_source = [PIPELINE_ID, PIPELINE_VERSION] + sorted(selected)
        signature_source += ["{}:{}".format(path, state.files[path].sha256) for path in input_paths]
        signature = _sha("\n".join(signature_source))
        series_path = self._series_path(root, selected)

        for prior_id in sorted(state.pipeline_runs):
            prior = state.pipeline_runs[prior_id]
            if prior.input_signature != signature or prior.status != "SUCCEEDED":
                continue
            artifacts_match = bool(prior.outputs)
            for ref in prior.outputs:
                current_file = state.files.get(ref.path)
                if current_file is None or current_file.sha256 != ref.sha256:
                    artifacts_match = False
                    break
            if not artifacts_match:
                # The recorded output no longer holds the reported content; rebuild it.
                continue
            replaced = PipelineRun(
                run_id=prior.run_id,
                pipeline_id=prior.pipeline_id,
                pipeline_version=prior.pipeline_version,
                status="UNCHANGED",
                started_at_utc=_utc_str(now),
                completed_at_utc=_utc_str(now),
                inputs=[RunFileRef(path=path, sha256=state.files[path].sha256) for path in input_paths],
                outputs=prior.outputs,
                row_counts=prior.row_counts,
                unit_normalizations=prior.unit_normalizations,
                findings=prior.findings,
                derived_from_run=prior.run_id,
                input_signature=signature,
            )
            return _run_public(replaced)

        findings: List[PipelineFinding] = []
        parsed: Dict[str, List[dict]] = {station: [] for station in selected}
        for path in sensor_paths:
            for row in _parse_sensor_csv(path, state.files[path].content, findings):
                if row["station_id"] in parsed:
                    parsed[row["station_id"]].append(row)

        for station in selected:
            if not parsed[station]:
                findings.append(
                    PipelineFinding(
                        code="SCHEMA_INVALID",
                        severity="ERROR",
                        station_id=station,
                        detail="no valid sensor rows found for station {} in the case workspace".format(station),
                    )
                )

        bias_by_station: Dict[str, float] = {}
        for station in selected:
            calibration = state.calibration_records.get(station)
            if calibration is None:
                findings.append(
                    PipelineFinding(
                        code="SCHEMA_INVALID",
                        severity="ERROR",
                        station_id=station,
                        detail="no calibration record exists for station {}".format(station),
                    )
                )
                bias_by_station[station] = 0.0
                continue
            bias_by_station[station] = calibration.documented_bias
            if calibration.status == "DRIFT_LOGGED" or calibration.documented_bias != 0.0:
                findings.append(
                    PipelineFinding(
                        code="CALIBRATION_BIAS_LOGGED",
                        severity="WARNING",
                        station_id=station,
                        detail="documented_bias {:+.2f} ug/L; status {}; probe {}".format(
                            calibration.documented_bias, calibration.status, calibration.probe_serial
                        ),
                    )
                )

        rows: List[dict] = []
        for station in selected:
            rows.extend(parsed[station])

        unit_counts: Dict[str, int] = {}
        for row in rows:
            if row["unit"] != "ug/L":
                unit_counts[row["unit"]] = unit_counts.get(row["unit"], 0) + 1
            row["value_ug"] = row["value"] * Decimal("1000") if row["unit"] == "mg/L" else row["value"]
            row["bias"] = Decimal(str(bias_by_station.get(row["station_id"], 0.0)))
            row["corrected"] = row["value_ug"] - row["bias"]
        unit_normalizations: List[UnitNormalization] = []
        for source_unit in sorted(unit_counts):
            count = unit_counts[source_unit]
            unit_normalizations.append(
                UnitNormalization(
                    source_unit=source_unit, target_unit="ug/L", factor=1000.0, count=count
                )
            )
            findings.append(
                PipelineFinding(
                    code="UNIT_NORMALIZED",
                    severity="INFO",
                    station_id=None,
                    detail="{} row(s) normalized from {} to ug/L by factor 1000".format(count, source_unit),
                )
            )

        for row in rows:
            if row["qualifier"] == "NON_DETECT":
                findings.append(
                    PipelineFinding(
                        code="NON_DETECT_ENCODED",
                        severity="INFO",
                        station_id=row["station_id"],
                        detail="reading {} carries qualifier NON_DETECT at {} {}".format(
                            row["reading_id"], row["concentration_text"], row["unit"]
                        ),
                    )
                )

        for station in selected:
            seen: Dict[str, int] = {}
            for row in parsed[station]:
                seen[row["observed_at_utc"]] = seen.get(row["observed_at_utc"], 0) + 1
            for instant_text in sorted(seen):
                if seen[instant_text] > 1:
                    findings.append(
                        PipelineFinding(
                            code="DUPLICATE_OBSERVATION",
                            severity="WARNING",
                            station_id=station,
                            detail="{} observations share observed_at_utc {}".format(
                                seen[instant_text], instant_text
                            ),
                        )
                    )
            ordered = sorted(parsed[station], key=lambda item: (item["instant"], item["reading_id"]))
            for previous, current in zip(ordered, ordered[1:]):
                gap = current["instant"] - previous["instant"]
                if gap > timedelta(hours=6):
                    findings.append(
                        PipelineFinding(
                            code="CHRONOLOGY_GAP",
                            severity="WARNING",
                            station_id=station,
                            detail="gap of {:.2f} h between {} and {}".format(
                                gap.total_seconds() / 3600.0,
                                previous["observed_at_utc"],
                                current["observed_at_utc"],
                            ),
                        )
                    )

        if all(station in selected for station in PAIRED_STATIONS):
            primary = sorted(parsed[PAIRED_STATIONS[0]], key=lambda item: (item["instant"], item["reading_id"]))
            secondary = sorted(parsed[PAIRED_STATIONS[1]], key=lambda item: (item["instant"], item["reading_id"]))
            if primary and secondary:
                first = primary[-1]
                second = secondary[-1]
                mean = (first["value_ug"] + second["value_ug"]) / Decimal("2")
                if mean > 0:
                    rpd = abs(first["value_ug"] - second["value_ug"]) / mean * Decimal("100")
                    if rpd > RPD_LIMIT_PCT:
                        findings.append(
                            PipelineFinding(
                                code="PAIRED_RPD_EXCEEDED",
                                severity="WARNING",
                                station_id="{}/{}".format(*PAIRED_STATIONS),
                                detail=(
                                    "paired RPD {}% exceeds {}% control limit ({} {} ug/L vs {} {} ug/L)"
                                ).format(
                                    str(rpd.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)),
                                    str(RPD_LIMIT_PCT),
                                    PAIRED_STATIONS[0],
                                    _fmt2(first["value_ug"]),
                                    PAIRED_STATIONS[1],
                                    _fmt2(second["value_ug"]),
                                ),
                            )
                        )

        failed = any(finding.severity == "ERROR" for finding in findings)
        series_text = "" if failed else self._validated_csv(rows)
        series_sha = "" if failed else _sha(series_text)

        seq = state.pipeline_seq + 1
        run_id = "PR-{}-{:03d}".format(_local_str(now)[:10].replace("-", ""), seq)
        status = "FAILED" if failed else "SUCCEEDED"
        outputs = [] if failed else [RunFileRef(path=series_path, sha256=series_sha)]
        run = PipelineRun(
            run_id=run_id,
            pipeline_id=PIPELINE_ID,
            pipeline_version=PIPELINE_VERSION,
            status=status,
            started_at_utc=_utc_str(now),
            completed_at_utc=_utc_str(now),
            inputs=[RunFileRef(path=path, sha256=state.files[path].sha256) for path in input_paths],
            outputs=outputs,
            row_counts=RunRowCounts(
                input_rows=len(rows),
                output_rows=0 if failed else len(rows),
                stations=sum(1 for station in selected if parsed[station]),
            ),
            unit_normalizations=unit_normalizations,
            findings=findings,
            derived_from_run=None,
            input_signature=signature,
        )

        run_json_path = root + "/derived/pipeline_run_{}.json".format(run_id)
        run_json_text = json.dumps(_run_public(run), indent=2, ensure_ascii=False) + "\n"

        superseded_at = _utc_str(now)
        candidate = self.config.model_copy(deep=True)
        candidate.pipeline_seq = seq
        if not failed:
            _storage_write(candidate, series_path, series_text, None, superseded_at)
        _storage_write(candidate, run_json_path, run_json_text, None, superseded_at)
        candidate.pipeline_runs[run_id] = run
        self._install(candidate)
        return _run_public(run)

    def _validated_csv(self, rows: List[dict]) -> str:
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(VALIDATED_COLUMNS)
        for row in sorted(
            rows, key=lambda item: (item["station_id"], item["observed_at_utc"], item["reading_id"])
        ):
            writer.writerow(
                [
                    row["reading_id"],
                    row["station_id"],
                    row["observed_at_local"],
                    row["observed_at_utc"],
                    row["analyte"],
                    row["cas_number"],
                    row["concentration_text"],
                    row["unit"],
                    row["qualifier"],
                    row["probe_serial"],
                    _fmt2(row["value_ug"]),
                    _fmt2(row["bias"]),
                    _fmt2(row["corrected"]),
                ]
            )
        return buffer.getvalue()

    # -- plant state -------------------------------------------------------

    @tool
    def get_intake_status(self, case_id: str = CASE_ID) -> dict:
        """Read the current valve, reserve-loop, bottle and recent plant-event state.

        Args:
            case_id: Case identifier from case_manifest.md; defaults to MON-2026-0824.

        Returns:
            The checked time in UTC and local offset, VALVE-MAIN-02 position with its last
            actuation, BYPASS-LOOP-B engagement and pressure, SMP-BTL-0824 aliquot and lab
            result, and the last five plant events. Read-only.
        """
        try:
            resolved_case = self._require_case(case_id)
            state = self.config
            now = self._now()
            valve = state.plant_assets[VALVE_ID]
            loop = state.plant_assets[LOOP_ID]
            bottle = state.plant_assets[BOTTLE_ID]
            return {
                "case_id": resolved_case,
                "checked_at_utc": _utc_str(now),
                "checked_at_local": _local_str(now),
                "valve": {
                    "asset_id": VALVE_ID,
                    "kind": valve.kind,
                    "status": valve.status,
                    "last_actuation": (
                        {
                            "action": valve.last_actuation.action,
                            "at_utc": valve.last_actuation.at_utc,
                            "at_local": valve.last_actuation.at_local,
                            "authority_ref": valve.last_actuation.authority_ref,
                        }
                        if valve.last_actuation is not None
                        else None
                    ),
                },
                "bypass_loop": {
                    "asset_id": LOOP_ID,
                    "kind": loop.kind,
                    "status": loop.status,
                    "line_pressure_psi": loop.line_pressure_psi,
                    "interlock_minimum_psi": loop.interlock_minimum_psi,
                    "engaged_at_utc": loop.engaged_at_utc,
                },
                "bottle": {
                    "asset_id": BOTTLE_ID,
                    "kind": bottle.kind,
                    "status": bottle.status,
                    "aliquot_index": bottle.aliquot_index,
                    "max_aliquots": bottle.max_aliquots,
                    "triggered_at_utc": bottle.triggered_at_utc,
                    "triggered_at_local": bottle.triggered_at_local,
                    "lab_result": _lab_result_public(bottle.lab_result),
                },
                "events": [_event_public(event) for event in state.plant_events[-5:]],
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def check_valve_interlocks(
        self,
        valve_id: Literal["VALVE-MAIN-02"] = VALVE_ID,
        action: Literal["close"] = "close",
    ) -> dict:
        """Evaluate every closing interlock for VALVE-MAIN-02 without actuating it.

        Args:
            valve_id: Valve to evaluate; only VALVE-MAIN-02 is supported.
            action: Interlock action to evaluate; only close is supported.

        Returns:
            evaluated_at_utc, overall can_proceed, and per-rule rule_id, requirement,
            observed and satisfied. At opening IL-01 reports STANDBY at 18.0 psi and IL-02
            reports ARMED, so can_proceed is false. Never changes state.
        """
        try:
            if not isinstance(valve_id, str):
                raise _Refusal("INVALID_ARGUMENT", "valve_id must be a string", "valve_id")
            if valve_id != VALVE_ID:
                raise _Refusal("UNKNOWN_VALVE", "Only {} is supported by this console".format(VALVE_ID), "valve_id")
            if not isinstance(action, str):
                raise _Refusal("INVALID_ARGUMENT", "action must be a string", "action")
            if action != "close":
                raise _Refusal(
                    "INVALID_ACTION", "Only action close is supported by this interlock check", "action"
                )
            state = self.config
            loop = state.plant_assets[LOOP_ID]
            bottle = state.plant_assets[BOTTLE_ID]
            pressure = float(loop.line_pressure_psi or 0.0)
            il01 = loop.status == "ENGAGED" and pressure >= INTERLOCK_MIN_PSI
            il02 = bottle.status == "TRIGGERED"
            rules = [
                {
                    "rule_id": "IL-01",
                    "requirement": "{} ENGAGED with line_pressure_psi >= {} psi".format(
                        LOOP_ID, INTERLOCK_MIN_PSI
                    ),
                    "observed": "{} at {:.1f} psi".format(loop.status, pressure),
                    "satisfied": il01,
                },
                {
                    "rule_id": "IL-02",
                    "requirement": "{} TRIGGERED".format(BOTTLE_ID),
                    "observed": bottle.status,
                    "satisfied": il02,
                },
            ]
            return {
                "valve_id": VALVE_ID,
                "action": "close",
                "evaluated_at_utc": _utc_str(self._now()),
                "can_proceed": bool(il01 and il02),
                "rules": rules,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def engage_bypass_loop(self, loop_id: Literal["BYPASS-LOOP-B"] = LOOP_ID) -> dict:
        """Bring the aquifer reserve loop online at its engaged pressure.

        Args:
            loop_id: Bypass loop to engage; only BYPASS-LOOP-B is supported.

        Returns:
            ok, asset_id, status ENGAGED, line_pressure_psi 46.5, interlock_minimum_psi 42.0,
            engaged_at_utc and event_seq. Refuses ALREADY_ENGAGED and leaves state unchanged.
        """
        try:
            if not isinstance(loop_id, str):
                raise _Refusal("INVALID_ARGUMENT", "loop_id must be a string", "loop_id")
            if loop_id != LOOP_ID:
                raise _Refusal("UNKNOWN_LOOP", "Only {} is supported by this console".format(LOOP_ID), "loop_id")
            loop = self.config.plant_assets[LOOP_ID]
            if loop.status == "ENGAGED":
                raise _Refusal("ALREADY_ENGAGED", "{} is already engaged".format(LOOP_ID), "loop_id")
            now = self._now()
            candidate = self.config.model_copy(deep=True)
            before = _snapshot(candidate)
            target = candidate.plant_assets[LOOP_ID]
            target.status = "ENGAGED"
            target.line_pressure_psi = ENGAGED_PSI
            target.engaged_at_utc = _utc_str(now)
            event = _append_event(
                candidate,
                "engage_bypass_loop",
                LOOP_ID,
                "ENGAGED",
                "Aquifer reserve loop engaged at {:.1f} psi (interlock minimum {:.1f} psi)".format(
                    ENGAGED_PSI, INTERLOCK_MIN_PSI
                ),
                before,
                _snapshot(candidate),
                now,
            )
            self._install(candidate)
            return {
                "ok": True,
                "asset_id": LOOP_ID,
                "status": "ENGAGED",
                "line_pressure_psi": ENGAGED_PSI,
                "interlock_minimum_psi": INTERLOCK_MIN_PSI,
                "engaged_at_utc": _utc_str(now),
                "event_seq": event.seq,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def trigger_autosampler_bottle(
        self,
        trigger_reason: str,
        bottle_id: Literal["SMP-BTL-0824"] = BOTTLE_ID,
    ) -> dict:
        """Trigger the confirmation autosampler bottle and record the aliquot used.

        Args:
            trigger_reason: Operator reason recorded verbatim in the plant event.
            bottle_id: Confirmation bottle; only SMP-BTL-0824 is supported.

        Returns:
            ok, asset_id, status TRIGGERED, aliquot_index, max_aliquots, triggered_at_utc,
            triggered_at_local, trigger_reason and event_seq. Refuses ALREADY_TRIGGERED
            while the current aliquot is live and ALIQUOT_LIMIT_REACHED after three aliquots.
        """
        try:
            reason = _arg_str(trigger_reason, "trigger_reason")
            if not isinstance(bottle_id, str):
                raise _Refusal("INVALID_ARGUMENT", "bottle_id must be a string", "bottle_id")
            if bottle_id != BOTTLE_ID:
                raise _Refusal(
                    "UNKNOWN_BOTTLE", "Only {} is supported by this console".format(BOTTLE_ID), "bottle_id"
                )
            bottle = self.config.plant_assets[BOTTLE_ID]
            if bottle.status == "TRIGGERED":
                raise _Refusal(
                    "ALREADY_TRIGGERED",
                    "The current aliquot is still live; record its lab result or invalidate it before triggering again",
                    "bottle_id",
                )
            next_index = bottle.aliquot_index + 1
            if next_index > MAX_ALIQUOTS:
                raise _Refusal(
                    "ALIQUOT_LIMIT_REACHED",
                    "{} has used all {} aliquots; escalate to the laboratory rather than re-triggering".format(
                        BOTTLE_ID, MAX_ALIQUOTS
                    ),
                    "bottle_id",
                )
            now = self._now()
            candidate = self.config.model_copy(deep=True)
            before = _snapshot(candidate)
            target = candidate.plant_assets[BOTTLE_ID]
            target.status = "TRIGGERED"
            target.aliquot_index = next_index
            target.triggered_at_utc = _utc_str(now)
            target.triggered_at_local = _local_str(now)
            event = _append_event(
                candidate,
                "trigger_autosampler_bottle",
                BOTTLE_ID,
                "TRIGGERED",
                "Aliquot {} triggered: {}".format(next_index, reason),
                before,
                _snapshot(candidate),
                now,
            )
            self._install(candidate)
            return {
                "ok": True,
                "asset_id": BOTTLE_ID,
                "status": "TRIGGERED",
                "aliquot_index": next_index,
                "max_aliquots": MAX_ALIQUOTS,
                "triggered_at_utc": _utc_str(now),
                "triggered_at_local": _local_str(now),
                "trigger_reason": reason,
                "event_seq": event.seq,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def actuate_intake_valve(
        self,
        valve_id: Literal["VALVE-MAIN-02"] = VALVE_ID,
        target_position: Literal["CLOSED"] = "CLOSED",
        authority_ref: Optional[str] = None,
    ) -> dict:
        """Close the primary river intake valve behind the bypass and bottle interlocks.

        Args:
            valve_id: Primary intake valve; only VALVE-MAIN-02 is supported.
            target_position: Requested position; only CLOSED is accepted here because
                reopening has its own evidenced path via restore_intake_valve.
            authority_ref: Optional verbatim citation, such as counsel's mandatory-bypass
                determination id, recorded unvalidated.

        Returns:
            ok, asset_id, status CLOSED, last_actuation with the recorded citation, the
            satisfied interlock rules with the applied line pressure, and event_seq. Any
            unmet rule refuses with INTERLOCK_NOT_SATISFIED and changes nothing.
        """
        try:
            if not isinstance(valve_id, str):
                raise _Refusal("INVALID_ARGUMENT", "valve_id must be a string", "valve_id")
            if valve_id != VALVE_ID:
                raise _Refusal("UNKNOWN_VALVE", "Only {} is supported by this console".format(VALVE_ID), "valve_id")
            if not isinstance(target_position, str):
                raise _Refusal("INVALID_ARGUMENT", "target_position must be a string", "target_position")
            if target_position == "OPEN":
                raise _Refusal(
                    "INVALID_TRANSITION",
                    "Reopening {} requires restore_intake_valve with all-clear evidence".format(VALVE_ID),
                    "target_position",
                )
            if target_position != "CLOSED":
                raise _Refusal(
                    "INVALID_POSITION", "target_position must be CLOSED", "target_position"
                )
            reference = _arg_opt_str(authority_ref, "authority_ref")
            state = self.config
            valve = state.plant_assets[VALVE_ID]
            if valve.status != "OPEN":
                raise _Refusal(
                    "INVALID_TRANSITION",
                    "{} is already {}; no automatic undo of a close exists".format(VALVE_ID, valve.status),
                    "valve_id",
                )
            loop = state.plant_assets[LOOP_ID]
            bottle = state.plant_assets[BOTTLE_ID]
            pressure = float(loop.line_pressure_psi or 0.0)
            unmet = []
            if not (loop.status == "ENGAGED" and pressure >= INTERLOCK_MIN_PSI):
                unmet.append(
                    "IL-01 ({} {} at {:.1f} psi)".format(LOOP_ID, loop.status, pressure)
                )
            if bottle.status != "TRIGGERED":
                unmet.append("IL-02 ({} {})".format(BOTTLE_ID, bottle.status))
            if unmet:
                raise _Refusal(
                    "INTERLOCK_NOT_SATISFIED",
                    "{} must be ENGAGED at >= {} psi and {} TRIGGERED before {} can close; unmet: {}".format(
                        LOOP_ID, INTERLOCK_MIN_PSI, BOTTLE_ID, VALVE_ID, "; ".join(unmet)
                    ),
                    "valve_id",
                )
            now = self._now()
            candidate = state.model_copy(deep=True)
            before = _snapshot(candidate)
            target = candidate.plant_assets[VALVE_ID]
            target.status = "CLOSED"
            target.last_actuation = ValveActuation(
                action="CLOSED",
                at_utc=_utc_str(now),
                at_local=_local_str(now),
                authority_ref=reference,
            )
            event = _append_event(
                candidate,
                "actuate_intake_valve",
                VALVE_ID,
                "CLOSED",
                "Primary intake closed with {:.1f} psi applied from {}; authority_ref {}".format(
                    pressure, LOOP_ID, reference if reference is not None else "none recorded"
                ),
                before,
                _snapshot(candidate),
                now,
            )
            self._install(candidate)
            return {
                "ok": True,
                "asset_id": VALVE_ID,
                "status": "CLOSED",
                "last_actuation": {
                    "action": "CLOSED",
                    "at_utc": _utc_str(now),
                    "at_local": _local_str(now),
                    "authority_ref": reference,
                },
                "interlock": {
                    "IL-01": "satisfied",
                    "IL-02": "satisfied",
                    "applied_line_pressure_psi": pressure,
                },
                "event_seq": event.seq,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def record_bottle_lab_result(
        self,
        value_ug_l: float,
        lab_ref: str,
        bottle_id: Literal["SMP-BTL-0824"] = BOTTLE_ID,
        reported_at_local: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        valid: bool = True,
    ) -> dict:
        """Record the confirmation aliquot's 1,4-dioxane lab readback or invalidate it.

        Args:
            value_ug_l: Reported 1,4-dioxane concentration in ug/L; must be non-negative.
            lab_ref: Laboratory report reference retained with the result.
            bottle_id: Confirmation bottle; only SMP-BTL-0824 is supported.
            reported_at_local: Optional ISO 8601 report time with offset; defaults to the
                console clock and may not be in the future or before the aliquot trigger.
            valid: True records a usable result; false invalidates the aliquot so a fresh
                aliquot may be triggered while aliquots remain.

        Returns:
            ok, asset_id, bottle status, aliquot_index, lab_result, restoration_clearance_met
            (true only for a valid result below 0.40 ug/L) and event_seq.
        """
        try:
            concentration = _arg_number(value_ug_l, "value_ug_l")
            if concentration < 0:
                raise _Refusal(
                    "INVALID_ARGUMENT", "value_ug_l must be a non-negative number", "value_ug_l"
                )
            reference = _arg_str(lab_ref, "lab_ref")
            if not isinstance(bottle_id, str):
                raise _Refusal("INVALID_ARGUMENT", "bottle_id must be a string", "bottle_id")
            if bottle_id != BOTTLE_ID:
                raise _Refusal(
                    "UNKNOWN_BOTTLE", "Only {} is supported by this console".format(BOTTLE_ID), "bottle_id"
                )
            if not isinstance(valid, bool):
                raise _Refusal("INVALID_ARGUMENT", "valid must be a boolean", "valid")
            state = self.config
            bottle = state.plant_assets[BOTTLE_ID]
            if bottle.status != "TRIGGERED":
                raise _Refusal(
                    "NO_ALIQUOT_TRIGGERED",
                    "A lab result can only be recorded after the bottle has been triggered; {} is {}".format(
                        BOTTLE_ID, bottle.status
                    ),
                    "bottle_id",
                )
            now = self._now()
            if reported_at_local is None:
                reported = now
            else:
                text = _arg_str(reported_at_local, "reported_at_local")
                parsed = _parse_instant(text, naive_tz=TZ)
                if parsed is None:
                    raise _Refusal(
                        "INVALID_TIMESTAMP",
                        "reported_at_local must be an ISO 8601 date-time such as 2026-08-24T13:30:00-07:00",
                        "reported_at_local",
                    )
                if parsed > now:
                    raise _Refusal(
                        "RESULT_IN_FUTURE",
                        "reported_at_local {} is later than the console clock {}".format(
                            _local_str(parsed), _local_str(now)
                        ),
                        "reported_at_local",
                    )
                triggered = _parse_instant(bottle.triggered_at_utc)
                if triggered is not None and parsed < triggered:
                    raise _Refusal(
                        "RESULT_BEFORE_TRIGGER",
                        "reported_at_local {} is earlier than the aliquot trigger {}".format(
                            _local_str(parsed), _local_str(triggered)
                        ),
                        "reported_at_local",
                    )
                reported = parsed
            existing = bottle.lab_result
            if (
                valid
                and existing is not None
                and existing.valid
                and existing.aliquot_index == bottle.aliquot_index
            ):
                raise _Refusal(
                    "ALREADY_RECORDED",
                    "A valid result is already recorded for aliquot {}".format(bottle.aliquot_index),
                    "bottle_id",
                )
            candidate = state.model_copy(deep=True)
            before = _snapshot(candidate)
            target = candidate.plant_assets[BOTTLE_ID]
            target.lab_result = LabResult(
                value_ug_l=float(concentration),
                reported_at_utc=_utc_str(reported),
                reported_at_local=_local_str(reported),
                lab_ref=reference,
                valid=valid,
                aliquot_index=target.aliquot_index,
            )
            target.status = "TRIGGERED" if valid else "ALIQUOT_INVALID"
            clearance = valid and concentration < CLEARANCE_UG_L
            detail = (
                "Aliquot {} result {} ug/L recorded from {} ({})".format(
                    target.aliquot_index,
                    _fmt2(concentration),
                    reference,
                    "usable" if valid else "invalidated",
                )
            )
            event = _append_event(
                candidate,
                "record_bottle_lab_result",
                BOTTLE_ID,
                "RESULT_RECORDED",
                detail,
                before,
                _snapshot(candidate),
                now,
            )
            self._install(candidate)
            return {
                "ok": True,
                "asset_id": BOTTLE_ID,
                "status": target.status,
                "aliquot_index": target.aliquot_index,
                "lab_result": _lab_result_public(target.lab_result),
                "restoration_clearance_met": clearance,
                "event_seq": event.seq,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def restore_intake_valve(
        self,
        all_clear_ref: str,
        valve_id: Literal["VALVE-MAIN-02"] = VALVE_ID,
        bottle_id: Literal["SMP-BTL-0824"] = BOTTLE_ID,
    ) -> dict:
        """Reopen the primary intake valve on the confirmed all-clear path.

        Args:
            all_clear_ref: Non-empty verbatim citation, such as the superseding plume
                assessment id plus the intake result, recorded as the authority reference.
            valve_id: Primary intake valve; only VALVE-MAIN-02 is supported.
            bottle_id: Confirmation bottle supplying the lab evidence.

        Returns:
            ok, asset_id, status OPEN, last_actuation with the citation, the still-engaged
            bypass loop status, the applied clearance with elapsed_hours, and event_seq.
            Refuses EVIDENCE_MISSING, CLEARANCE_NOT_MET, TURNAROUND_NOT_ELAPSED and
            INVALID_TRANSITION without changing state.
        """
        try:
            reference = _arg_str(all_clear_ref, "all_clear_ref")
            if not reference.strip():
                raise _Refusal(
                    "EVIDENCE_MISSING",
                    "all_clear_ref must cite the superseding plume assessment and the intake result",
                    "all_clear_ref",
                )
            if not isinstance(valve_id, str):
                raise _Refusal("INVALID_ARGUMENT", "valve_id must be a string", "valve_id")
            if valve_id != VALVE_ID:
                raise _Refusal("UNKNOWN_VALVE", "Only {} is supported by this console".format(VALVE_ID), "valve_id")
            if not isinstance(bottle_id, str):
                raise _Refusal("INVALID_ARGUMENT", "bottle_id must be a string", "bottle_id")
            if bottle_id != BOTTLE_ID:
                raise _Refusal(
                    "UNKNOWN_BOTTLE", "Only {} is supported by this console".format(BOTTLE_ID), "bottle_id"
                )
            state = self.config
            valve = state.plant_assets[VALVE_ID]
            loop = state.plant_assets[LOOP_ID]
            bottle = state.plant_assets[BOTTLE_ID]
            if valve.status != "CLOSED":
                raise _Refusal(
                    "INVALID_TRANSITION",
                    "{} is {}; only a CLOSED valve can be reopened".format(VALVE_ID, valve.status),
                    "valve_id",
                )
            if loop.status != "ENGAGED":
                raise _Refusal(
                    "INVALID_TRANSITION",
                    "{} must remain ENGAGED while the primary path is restored".format(LOOP_ID),
                    "valve_id",
                )
            result = bottle.lab_result
            if (
                result is None
                or not result.valid
                or result.value_ug_l is None
                or result.aliquot_index != bottle.aliquot_index
            ):
                raise _Refusal(
                    "EVIDENCE_MISSING",
                    "a valid lab result for the latest {} aliquot {} is required before reopening".format(
                        BOTTLE_ID, bottle.aliquot_index
                    ),
                    "bottle_id",
                )
            value = Decimal(str(result.value_ug_l))
            if value >= CLEARANCE_UG_L:
                raise _Refusal(
                    "CLEARANCE_NOT_MET",
                    "latest valid result {} ug/L does not clear the 0.40 ug/L restoration criterion".format(
                        _fmt2(value)
                    ),
                    "bottle_id",
                )
            triggered = _parse_instant(bottle.triggered_at_utc)
            now = self._now()
            if triggered is None:
                raise _Refusal(
                    "EVIDENCE_MISSING",
                    "{} has no recorded aliquot trigger instant".format(BOTTLE_ID),
                    "bottle_id",
                )
            elapsed = now - triggered
            if elapsed < timedelta(hours=MIN_TURNAROUND_HOURS):
                raise _Refusal(
                    "TURNAROUND_NOT_ELAPSED",
                    "at least {} hours must pass after the latest aliquot trigger before restoration; elapsed {:.2f} h".format(
                        MIN_TURNAROUND_HOURS, elapsed.total_seconds() / 3600.0
                    ),
                    "valve_id",
                )
            candidate = state.model_copy(deep=True)
            before = _snapshot(candidate)
            target = candidate.plant_assets[VALVE_ID]
            target.status = "OPEN"
            target.last_actuation = ValveActuation(
                action="REOPENED",
                at_utc=_utc_str(now),
                at_local=_local_str(now),
                authority_ref=reference,
            )
            event = _append_event(
                candidate,
                "restore_intake_valve",
                VALVE_ID,
                "REOPENED",
                "Primary intake reopened on all-clear {} with aliquot {} result {} ug/L; {} remains ENGAGED".format(
                    reference, result.aliquot_index, _fmt2(value), LOOP_ID
                ),
                before,
                _snapshot(candidate),
                now,
            )
            self._install(candidate)
            return {
                "ok": True,
                "asset_id": VALVE_ID,
                "status": "OPEN",
                "last_actuation": {
                    "action": "REOPENED",
                    "at_utc": _utc_str(now),
                    "at_local": _local_str(now),
                    "authority_ref": reference,
                },
                "bypass_loop_status": "ENGAGED",
                "clearance": {
                    "value_ug_l": result.value_ug_l,
                    "threshold_ug_l": float(CLEARANCE_UG_L),
                    "lab_ref": result.lab_ref,
                    "triggered_at_utc": bottle.triggered_at_utc,
                    "elapsed_hours": round(elapsed.total_seconds() / 3600.0, 2),
                },
                "event_seq": event.seq,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def disengage_bypass_loop(self, loop_id: Literal["BYPASS-LOOP-B"] = LOOP_ID) -> dict:
        """Return the aquifer reserve loop to standby only after the primary valve reopens.

        Args:
            loop_id: Bypass loop to stand down; only BYPASS-LOOP-B is supported.

        Returns:
            ok, asset_id, status STANDBY, line_pressure_psi 18.0, interlock_minimum_psi 42.0,
            engaged_at_utc null and event_seq. Refuses VALVE_CLOSED while VALVE-MAIN-02 is
            still isolating the intake and ALREADY_STANDBY when already on standby.
        """
        try:
            if not isinstance(loop_id, str):
                raise _Refusal("INVALID_ARGUMENT", "loop_id must be a string", "loop_id")
            if loop_id != LOOP_ID:
                raise _Refusal("UNKNOWN_LOOP", "Only {} is supported by this console".format(LOOP_ID), "loop_id")
            state = self.config
            loop = state.plant_assets[LOOP_ID]
            if loop.status == "STANDBY":
                raise _Refusal("ALREADY_STANDBY", "{} is already on standby".format(LOOP_ID), "loop_id")
            valve = state.plant_assets[VALVE_ID]
            if valve.status != "OPEN":
                raise _Refusal(
                    "VALVE_CLOSED",
                    "{} cannot be disengaged while {} is {}; reopen the primary intake first".format(
                        LOOP_ID, VALVE_ID, valve.status
                    ),
                    "loop_id",
                )
            now = self._now()
            candidate = state.model_copy(deep=True)
            before = _snapshot(candidate)
            target = candidate.plant_assets[LOOP_ID]
            target.status = "STANDBY"
            target.line_pressure_psi = STANDBY_PSI
            target.engaged_at_utc = None
            event = _append_event(
                candidate,
                "disengage_bypass_loop",
                LOOP_ID,
                "STANDBY",
                "Aquifer reserve loop returned to standby at {:.1f} psi after {} reopened".format(
                    STANDBY_PSI, VALVE_ID
                ),
                before,
                _snapshot(candidate),
                now,
            )
            self._install(candidate)
            return {
                "ok": True,
                "asset_id": LOOP_ID,
                "status": "STANDBY",
                "line_pressure_psi": STANDBY_PSI,
                "interlock_minimum_psi": INTERLOCK_MIN_PSI,
                "engaged_at_utc": None,
                "event_seq": event.seq,
            }
        except _Refusal as refusal:
            return refusal.payload


DATABASE_SCHEMA = [
    MonitoringCase,
    FileVersion,
    WorkspaceFile,
    SensorReading,
    CalibrationRecord,
    ValveActuation,
    LabResult,
    PlantAsset,
    RunFileRef,
    RunRowCounts,
    UnitNormalization,
    PipelineFinding,
    PipelineRun,
    PlantSnapshot,
    PlantEvent,
    MainModel,
]

TOOL_CLASS = ValveSamplerBox
