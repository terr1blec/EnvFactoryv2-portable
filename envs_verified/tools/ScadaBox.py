"""ScadaBox - telemetry and resource automation console for CAMPUS-ATX-01.

A single in-memory POSIX-like workspace under /telemetry/2026-07-20/CAMPUS-ATX-01/
holding seeded AMI/BESS/inverter/load evidence, a deterministic read-only text
pipeline runner over the real file contents, hash-bound telemetry readings and
permit/calculation-cited dispatch schedule staging for DR-2026-0720-PEAK.
"""

from __future__ import annotations

import csv as _csv
import hashlib
import json
import re
import shlex
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# Shared case constants
# --------------------------------------------------------------------------------------

ROOT = "/telemetry/2026-07-20/CAMPUS-ATX-01"
SCHEDULES_DIR = ROOT + "/schedules"
OPENING_TIME = "2026-07-20T14:00:00+00:00"
SEED_TIME = "2026-07-20T14:00:00Z"

EVENT_REF = "DR-2026-0720-PEAK"
CAMPUS_ID = "CAMPUS-ATX-01"
FEEDER_ID = "FDR-ATX-12KV-02"
TZ_NAME = "America/Chicago"
WINDOW_START_LOCAL = "2026-07-20T15:00:00-05:00"
WINDOW_END_LOCAL = "2026-07-20T19:00:00-05:00"
DURATION_HOURS = Decimal("4.0")
TARGET_MWH = Decimal("18.00")

BESS_ASSET = "BESS-ATX-01"
BESS_STATE_PATH = ROOT + "/bess/BESS-ATX-01_state_1min.jsonl"
BESS_MAX_MW = Decimal("2.000")
BESS_OPENING_MWH = Decimal("6.240")
BESS_RESERVE_MWH = Decimal("1.600")
BESS_EFFICIENCY = Decimal("0.95")
BESS_DELIVERABLE_MWH = (BESS_OPENING_MWH - BESS_RESERVE_MWH) * BESS_EFFICIENCY

MAX_CONTENT_BYTES = 1_048_576
TOLERANCE_MWH = Decimal("0.001")
EVENT_REF_RE = re.compile(r"DR-[0-9]{4}-?[0-9]{4}-[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*")
READING_ID_RE = re.compile(r"TR-[0-9]{4,}")

_CDT = timezone(timedelta(hours=-5), "CDT")
_UTC = timezone.utc
_EPOCH_LOCAL = datetime(2026, 7, 20, 0, 0, 0, tzinfo=_CDT)

FORMAT_CLASSES = ("csv", "json", "jsonl", "markdown", "text", "directory")
UNITS = ("kW", "MW", "kWh", "MWh", "percent", "celsius")

# suffix -> unit (longest suffixes first)
_UNIT_SUFFIXES = (
    ("_kwh", "kWh"),
    ("_mwh", "MWh"),
    ("_kw", "kW"),
    ("_mw", "MW"),
    ("_pct", "percent"),
    ("_c", "celsius"),
)

_FOLD = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


# --------------------------------------------------------------------------------------
# Errors
# --------------------------------------------------------------------------------------


class _ToolError(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"success": False, "error": error}


class _StageError(Exception):
    """Runtime failure inside a pipeline stage (POSIX exit status 2)."""


# --------------------------------------------------------------------------------------
# Small validation / formatting helpers
# --------------------------------------------------------------------------------------


def _require_text(value, field: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise _ToolError("invalid_argument", "%s must be a string." % field, field)
    if not allow_empty and value == "":
        raise _ToolError("invalid_argument", "%s must not be empty." % field, field)
    return value


def _require_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _ToolError("invalid_argument", "%s must be a boolean." % field, field)
    return value


def _require_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _ToolError("invalid_argument", "%s must be an integer." % field, field)
    if minimum is not None and value < minimum:
        raise _ToolError(
            "invalid_argument", "%s must be an integer >= %d (received %d)." % (field, minimum, value), field
        )
    return value


def _to_decimal(value, field: str, code: str = "invalid_argument") -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise _ToolError(code, "%s must be a number." % field, field)
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise _ToolError(code, "%s must be a decimal number." % field, field)
    if not number.is_finite():
        raise _ToolError(code, "%s must be a finite number." % field, field)
    return number


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _line_count(text: str) -> int:
    if not text:
        return 0
    return len(text.splitlines())


def _format_class(path: str) -> str:
    lower = path.lower()
    if lower.endswith(".csv"):
        return "csv"
    if lower.endswith(".jsonl"):
        return "jsonl"
    if lower.endswith(".json"):
        return "json"
    if lower.endswith(".md"):
        return "markdown"
    return "text"


def _parent(path: str) -> str:
    idx = path.rfind("/")
    if idx <= 0:
        return "/"
    return path[:idx]


def _basename(path: str) -> str:
    return path.rsplit("/", 1)[-1]


def _byte_key(text: str) -> bytes:
    return text.encode("utf-8")


def _normalize_path(raw, field: str = "path") -> str:
    if not isinstance(raw, str):
        raise _ToolError("invalid_argument", "%s must be a string." % field, field)
    if raw == "":
        raise _ToolError("invalid_argument", "%s must not be empty." % field, field)
    if not raw.startswith("/"):
        raise _ToolError(
            "path_escape", "%s must be an absolute POSIX path under %s." % (field, ROOT), field
        )
    if "\\" in raw:
        raise _ToolError("path_escape", "%s must use POSIX '/' separators only." % field, field)
    segments: List[str] = []
    for segment in raw.split("/"):
        if segment == "":
            continue
        if segment in (".", ".."):
            raise _ToolError(
                "path_escape", "%s must not contain '.' or '..' segments." % field, field
            )
        segments.append(segment)
    normalized = "/" + "/".join(segments)
    if normalized != ROOT and not normalized.startswith(ROOT + "/"):
        raise _ToolError(
            "path_escape", "%s must stay under the workspace root %s." % (field, ROOT), field
        )
    return normalized


def _parse_instant(raw, field: str = "timestamp", code: str = "invalid_timestamp") -> datetime:
    if not isinstance(raw, str) or raw == "":
        raise _ToolError(code, "%s must be an ISO 8601 timestamp string." % field, field)
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _ToolError(
            code, "%s %r is not an ISO 8601 timestamp with a UTC offset." % (field, raw), field
        )
    if parsed.tzinfo is None:
        raise _ToolError(
            code, "%s %r must include a UTC offset such as -05:00 or Z." % (field, raw), field
        )
    return parsed


def _unit_for_field(field: str) -> str:
    lowered = field.lower()
    for suffix, unit in _UNIT_SUFFIXES:
        if lowered.endswith(suffix) and len(lowered) > len(suffix):
            return unit
    raise _ToolError(
        "unit_not_supported",
        "field %r carries no supported unit suffix (%s)." % (field, ", ".join(u for _, u in _UNIT_SUFFIXES)),
        "field",
    )


def _validate_event_ref(value) -> str:
    text = _require_text(value, "event_ref")
    if not EVENT_REF_RE.fullmatch(text):
        raise _ToolError(
            "invalid_event_ref",
            "event_ref must be a demand-response reference of the form DR-<date>-<SLUG>, e.g. "
            "DR-2026-0720-PEAK.",
            "event_ref",
        )
    return text


def _round3(value) -> Decimal:
    if not isinstance(value, Decimal):
        value = Decimal(str(value))
    return value.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


def _block_energy_mwh(block) -> Decimal:
    """Recompute one schedule block's energy from dispatch_mw and its own local hours."""
    if not isinstance(block, dict):
        return Decimal("0")
    dispatch = block.get("dispatch_mw")
    start_raw = block.get("block_start_local")
    end_raw = block.get("block_end_local")
    if dispatch is not None and isinstance(start_raw, str) and isinstance(end_raw, str):
        try:
            start = _parse_instant(start_raw, "block_start_local")
            end = _parse_instant(end_raw, "block_end_local")
            seconds = int((end - start).total_seconds())
            return _round3(Decimal(str(dispatch)) * Decimal(seconds) / Decimal(3600))
        except (_ToolError, InvalidOperation, ValueError):
            pass
    raw = block.get("energy_mwh")
    if raw is None:
        return Decimal("0")
    try:
        return Decimal(str(raw))
    except (InvalidOperation, ValueError):
        raise ValueError("schedule block field energy_mwh is %r, not a decimal number." % (raw,))


def _decimal_text(value) -> Optional[str]:
    """Render a scalar JSON/CSV value as stored decimal text, or None if not numeric."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, str):
        text = value.strip()
        if text == "":
            return None
        try:
            Decimal(text)
        except (InvalidOperation, ValueError):
            return None
        return value
    return None


# --------------------------------------------------------------------------------------
# Seed content builders
# --------------------------------------------------------------------------------------

_AMI_ANCHORS = (
    (0, 11400.0),
    (120, 10600.0),
    (300, 11800.0),
    (420, 14200.0),
    (480, 16400.0),
    (540, 18200.0),
)


def _interp_load(minute: int) -> float:
    for (m0, v0), (m1, v1) in zip(_AMI_ANCHORS, _AMI_ANCHORS[1:]):
        if m0 <= minute <= m1:
            span = m1 - m0
            frac = (minute - m0) / span if span else 0.0
            return v0 + (v1 - v0) * frac
    return _AMI_ANCHORS[-1][1]


def _iso_local(moment: datetime) -> str:
    return moment.isoformat()


def _iso_utc(moment: datetime) -> str:
    return moment.astimezone(_UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _build_readme() -> str:
    return "\n".join(
        [
            "# CAMPUS-ATX-01 telemetry workspace",
            "",
            "Sunbelt CleanGrid & Compute Park, Austin, Texas (America/Chicago, CDT UTC-5).",
            "Campus CAMPUS-ATX-01, primary feeder FDR-ATX-12KV-02, grid zone ERCOT-SOUTH-AUSTIN.",
            "Demand-response event under preparation: DR-2026-0720-PEAK,",
            "2026-07-20 15:00-19:00 local (20:00Z-00:00Z), 4.0 hours, 18.00 MWh target.",
            "",
            "Layout:",
            "  ami/       15-minute AMI interval rows (00:00-09:00 local only)",
            "  bess/      1-minute BESS-ATX-01 state snapshots and inverter thermal rows (08:00-09:00 local)",
            "  loads/     curtailable load manifests for GPU-POOL-B and DEPOT-EV-01",
            "  inverters/ inverter alarm extract",
            "  schedules/ authored dispatch drafts (candidate_dispatch_v0.json is the blank template)",
            "  notes/     operator notes",
            "",
            "Raw evidence directories ami/, bess/, loads/ and inverters/ are read-only: seeded files",
            "cannot be overwritten or edited. Late-arriving evidence is added as a new file and read",
            "with new readings; the original is never mutated. Authored work belongs in schedules/",
            "and notes/.",
            "",
            "Writing a schedule file is a draft only. Only stage_dispatch_schedule creates a numbered",
            "staged version, and it cites a live SwitchyardGate permit, a saved PowerCalc calculation",
            "and current hash-bound telemetry readings.",
            "",
        ]
    )


def _build_manifest() -> str:
    document = {
        "campus_id": CAMPUS_ID,
        "site": "Sunbelt CleanGrid & Compute Park",
        "city": "Austin, Texas, USA",
        "timezone": TZ_NAME,
        "utc_offset_local": "-05:00",
        "grid_zone": "ERCOT-SOUTH-AUSTIN",
        "primary_feeder_id": FEEDER_ID,
        "event_ref": EVENT_REF,
        "event_window_local": "%s/%s" % (WINDOW_START_LOCAL, WINDOW_END_LOCAL),
        "telemetry_root": ROOT + "/",
        "interval_standards": {"ami_interval_minutes": 15, "bess_interval_minutes": 1},
        "generated_at_utc": SEED_TIME,
    }
    return json.dumps(document, indent=2) + "\n"


def _build_ami_csv() -> str:
    rows = ["interval_start_local,interval_start_utc,meter_id,interval_minutes,load_kw,energy_kwh,quality_flag"]
    for index in range(37):
        minute = 15 * index
        moment = _EPOCH_LOCAL + timedelta(minutes=minute)
        load = round(_interp_load(minute), 3)
        energy = round(load * 0.25, 3)
        flag = "E" if minute == 195 else "V"
        rows.append(
            "%s,%s,%s,%d,%.3f,%.3f,%s"
            % (_iso_local(moment), _iso_utc(moment), CAMPUS_ID, 15, load, energy, flag)
        )
    return "\n".join(rows) + "\n"


def _build_bess_jsonl() -> str:
    lines: List[str] = []
    start = datetime(2026, 7, 20, 8, 0, 0, tzinfo=_CDT)
    for index in range(61):
        moment = start + timedelta(minutes=index)
        soc = round(78.2 - 0.2 * index / 60.0, 1)
        energy = round(8.0 * soc / 100.0, 3)
        temperature = round(39.6 + 1.6 * index / 60.0, 1)
        ambient = round(31.5 + 0.2 * index / 60.0, 1)
        lines.append(
            '{"ts_utc":"%s","ts_local":"%s","site":"%s","asset_id":"%s",'
            '"state_of_charge_pct":%.1f,"energy_mwh":%.3f,"available_discharge_mw":2.000,'
            '"discharge_mw":0.000,"inverter_temp_c":%.1f,"ambient_temp_c":%.1f,'
            '"availability":"available"}'
            % (
                _iso_utc(moment),
                _iso_local(moment),
                CAMPUS_ID,
                BESS_ASSET,
                soc,
                energy,
                temperature,
                ambient,
            )
        )
    return "\n".join(lines) + "\n"


def _build_thermal_csv() -> str:
    rows = ["ts_local,ts_utc,asset_id,inverter_id,winding_temp_c,derate_threshold_c,derate_mw,status"]
    start = datetime(2026, 7, 20, 8, 0, 0, tzinfo=_CDT)
    for index in range(5):
        moment = start + timedelta(minutes=15 * index)
        winding = round(38.4 + 0.65 * index, 1)
        rows.append(
            "%s,%s,%s,INV-BESS-01,%.1f,55.0,0.000,%s"
            % (_iso_local(moment), _iso_utc(moment), BESS_ASSET, winding, "normal")
        )
    return "\n".join(rows) + "\n"


def _build_alarms_csv() -> str:
    rows = ["ts_local,ts_utc,asset_id,inverter_id,alarm_code,severity,message"]
    entries = (
        (15, "FAN_SPEED_NOMINAL", "INFO", "Cooling fan at nominal speed"),
        (45, "GRID_SYNC_OK", "INFO", "Inverter synchronised to feeder FDR-ATX-12KV-02"),
        (60, "COMMS_OK", "INFO", "Modbus telemetry link healthy"),
    )
    start = datetime(2026, 7, 20, 8, 0, 0, tzinfo=_CDT)
    for offset, code, severity, message in entries:
        moment = start + timedelta(minutes=offset)
        rows.append(
            "%s,%s,%s,INV-BESS-01,%s,%s,%s"
            % (_iso_local(moment), _iso_utc(moment), BESS_ASSET, code, severity, message)
        )
    return "\n".join(rows) + "\n"


def _build_gpu_manifest() -> str:
    document = {
        "resource_id": "GPU-POOL-B",
        "resource_class": "gpu_batch_pool",
        "feeder_id": FEEDER_ID,
        "nameplate_kw": 2200,
        "curtailable_kw": 1800,
        "min_notice_minutes": 15,
        "max_curtail_duration_minutes": 240,
        "sla_class": "batch",
        "active_job_count": 128,
        "checkpoint_interval_minutes": 10,
        "as_of_local": "2026-07-20T09:00:00-05:00",
    }
    return json.dumps(document, indent=2) + "\n"


def _build_ev_manifest() -> str:
    document = {
        "resource_id": "DEPOT-EV-01",
        "resource_class": "ev_charger_bank",
        "feeder_id": FEEDER_ID,
        "nameplate_kw": 1500,
        "curtailable_kw": 1100,
        "min_notice_minutes": 10,
        "max_curtail_duration_minutes": 240,
        "sla_class": "fleet",
        "charger_count": 24,
        "active_session_count": 19,
        "as_of_local": "2026-07-20T09:00:00-05:00",
    }
    return json.dumps(document, indent=2) + "\n"


def _build_candidate_template() -> str:
    document = {
        "event_ref": None,
        "campus_id": CAMPUS_ID,
        "feeder_id": FEEDER_ID,
        "timezone": TZ_NAME,
        "window_start_local": None,
        "window_end_local": None,
        "duration_hours": None,
        "target_mwh": None,
        "blocks": [],
        "permit_ref": None,
        "calculation_ref": None,
        "cited_reading_ids": [],
        "notes": "",
    }
    return json.dumps(document, indent=2) + "\n"


def _make_dir(path: str, read_only: bool) -> "WorkspaceNode":
    return WorkspaceNode(
        path=path,
        node_type="directory",
        content="",
        size_bytes=0,
        line_count=0,
        sha256=None,
        modified_at=SEED_TIME,
        format_class="directory",
        read_only=read_only,
    )


def _make_file(path: str, content: str, read_only: bool) -> "WorkspaceNode":
    return WorkspaceNode(
        path=path,
        node_type="file",
        content=content,
        size_bytes=len(content.encode("utf-8")),
        line_count=_line_count(content),
        sha256=_sha256(content),
        modified_at=SEED_TIME,
        format_class=_format_class(path),
        read_only=read_only,
    )


def _seed_nodes() -> Dict[str, "WorkspaceNode"]:
    nodes: Dict[str, WorkspaceNode] = {}

    def add_dir(path: str, read_only: bool) -> None:
        nodes[path] = _make_dir(path, read_only)

    def add_file(path: str, content: str, read_only: bool = True) -> None:
        nodes[path] = _make_file(path, content, read_only)

    add_dir(ROOT, False)
    add_dir(ROOT + "/ami", True)
    add_dir(ROOT + "/bess", True)
    add_dir(ROOT + "/loads", True)
    add_dir(ROOT + "/inverters", True)
    add_dir(ROOT + "/schedules", False)
    add_dir(ROOT + "/notes", False)

    add_file(ROOT + "/README.md", _build_readme())
    add_file(ROOT + "/manifest.json", _build_manifest())
    add_file(ROOT + "/ami/campus_ami_15min.csv", _build_ami_csv())
    add_file(ROOT + "/bess/BESS-ATX-01_state_1min.jsonl", _build_bess_jsonl())
    add_file(ROOT + "/bess/BESS-ATX-01_inverter_thermal.csv", _build_thermal_csv())
    add_file(ROOT + "/loads/GPU-POOL-B_manifest.json", _build_gpu_manifest())
    add_file(ROOT + "/loads/DEPOT-EV-01_manifest.json", _build_ev_manifest())
    add_file(ROOT + "/inverters/INV-BESS-01_alarms.csv", _build_alarms_csv())
    add_file(ROOT + "/schedules/candidate_dispatch_v0.json", _build_candidate_template())
    return nodes


# --------------------------------------------------------------------------------------
# Models
# --------------------------------------------------------------------------------------


class WorkspaceNode(BaseModel):
    path: str = Field(description="Absolute normalized POSIX path under the telemetry root.")
    node_type: Literal["file", "directory"] = Field(description="file or directory.")
    content: str = Field(default="", description="UTF-8 text content; empty for directories.")
    size_bytes: int = Field(default=0, ge=0, description="UTF-8 byte length of content.")
    line_count: int = Field(default=0, ge=0, description="Number of text lines in content.")
    sha256: Optional[str] = Field(default=None, description="Lowercase SHA-256 of content; null for directories.")
    modified_at: str = Field(description="UTC ISO 8601 modification instant.")
    format_class: Literal["csv", "json", "jsonl", "markdown", "text", "directory"] = Field(
        description="Detected format class."
    )
    read_only: bool = Field(default=False, description="Seeded evidence cannot be overwritten or edited.")


class ReadingSelector(BaseModel):
    kind: Literal["csv_row", "jsonl_line", "json_pointer"] = Field(description="Selector kind.")
    row: Optional[int] = Field(default=None, ge=1, description="1-based CSV data row.")
    line: Optional[int] = Field(default=None, ge=1, description="1-based JSONL line.")
    pointer: Optional[str] = Field(default=None, description="RFC 6901 JSON pointer.")


class TelemetryReading(BaseModel):
    reading_id: str = Field(description="ScadaBox reading identifier TR-0001 upward.")
    event_ref: str = Field(description="Demand-response event reference.")
    file_path: str = Field(description="Source workspace file path.")
    file_sha256_at_read: str = Field(description="Source file SHA-256 at capture.")
    selector: ReadingSelector = Field(description="Resolved source location.")
    field: str = Field(description="CSV column, JSONL key or JSON pointer final segment.")
    value: str = Field(description="Value as stored in the source, as decimal text.")
    unit: Literal["kW", "MW", "kWh", "MWh", "percent", "celsius"] = Field(description="Unit inferred from the field.")
    observed_at: str = Field(description="Timestamp taken from the source row.")
    recorded_at: str = Field(description="UTC current_time when captured.")
    retired: bool = Field(default=False, description="Set by retire_telemetry_reading.")
    note: Optional[str] = Field(default=None, description="Optional operator note.")
    retire_reason: Optional[str] = Field(default=None, description="Reason supplied when retired.")
    retired_at: Optional[str] = Field(default=None, description="UTC current_time when retired.")


class PermitLimit(BaseModel):
    resource_id: str = Field(description="Resource covered by the permit limit.")
    max_mw: float = Field(ge=0, description="Maximum dispatch MW for the resource.")
    max_mwh: float = Field(ge=0, description="Maximum cumulative MWh for the resource.")


class PermitCitation(BaseModel):
    permit_id: str = Field(description="SwitchyardGate permit identifier.")
    issued_to: str = Field(description="Field engineer or crew named on the permit.")
    feeder_id: str = Field(description="Feeder covered by the permit.")
    valid_from: str = Field(description="Inclusive permit start instant.")
    valid_to: str = Field(description="Inclusive permit end instant.")
    status: Literal["granted", "extended", "revoked", "expired"] = Field(description="Permit status as supplied.")
    limits: List[PermitLimit] = Field(default_factory=list, description="Per-resource limits.")
    permit_verification: Literal["asserted_by_caller"] = Field(
        default="asserted_by_caller", description="ScadaBox cannot verify SwitchyardGate clearance."
    )


class CalculationCitation(BaseModel):
    calculation_id: str = Field(description="Saved PowerCalc calculation identifier.")
    version: int = Field(ge=1, description="Saved PowerCalc calculation version.")
    bess_delivered_mwh: float = Field(ge=0, description="Analyst-declared BESS delivered energy.")


class StageCheck(BaseModel):
    name: str = Field(description="Named staging check.")
    passed: bool = Field(description="Whether the check passed.")


class StagedScheduleVersion(BaseModel):
    staging_id: str = Field(description="Collection key: <event_ref>#<version>.")
    event_ref: str = Field(description="Demand-response event reference.")
    version: int = Field(ge=1, description="Monotonic per-event staging version starting at 1.")
    file_path: str = Field(description="Workspace path of the staged schedule file.")
    file_sha256: str = Field(description="SHA-256 of the schedule file at staging time.")
    schedule_content: str = Field(description="Immutable JSON snapshot of the staged schedule.")
    staged_at: str = Field(description="UTC current_time when the version was created.")
    status: Literal["current", "superseded"] = Field(description="current for the latest version per event.")
    permit_id: str = Field(description="Identifier of the cited permit.")
    permit_citation: PermitCitation = Field(description="Permit citation copy stored with this version.")
    calculation_ref: CalculationCitation = Field(description="Calculation citation copy stored with this version.")
    cited_reading_ids: List[str] = Field(default_factory=list, description="Cited telemetry reading ids.")
    declared_total_mwh: float = Field(ge=0, description="Derived sum of block energies.")
    declared_bess_mwh: float = Field(ge=0, description="Derived sum of BESS-ATX-01 block energies.")
    checks: List[StageCheck] = Field(default_factory=list, description="Named staging checks that passed.")


class ScadaBoxState(BaseModel):
    current_time: str = Field(default=OPENING_TIME, description="Runtime clock, ISO 8601 UTC.")
    root_path: str = Field(default=ROOT, description="Workspace root path.")
    nodes: Dict[str, WorkspaceNode] = Field(default_factory=_seed_nodes, description="Workspace tree keyed by path.")
    readings: Dict[str, TelemetryReading] = Field(default_factory=dict, description="Telemetry readings keyed by id.")
    staged_schedules: Dict[str, StagedScheduleVersion] = Field(
        default_factory=dict, description="Staged schedule versions keyed by staging id."
    )
    reading_seq: int = Field(default=0, ge=0, description="Last issued TR- reading number.")


DATABASE_SCHEMA = [
    WorkspaceNode,
    ReadingSelector,
    TelemetryReading,
    PermitLimit,
    PermitCitation,
    CalculationCitation,
    StageCheck,
    StagedScheduleVersion,
    ScadaBoxState,
]


AUTHORING_POLICY = {
    "seed": ["/nodes", "/readings", "/staged_schedules"],
    "advance": [],
    "protected": [
        "/readings/*/reading_id",
        "/readings/*/file_sha256_at_read",
        "/readings/*/observed_at",
        "/readings/*/recorded_at",
        "/staged_schedules/*/staging_id",
        "/staged_schedules/*/staged_at",
        "/staged_schedules/*/schedule_content",
        "/staged_schedules/*/file_sha256",
        "/staged_schedules/*/version",
    ],
    "collections": {
        "/nodes": {"key": "path"},
        "/readings": {"key": "reading_id", "counter": "/reading_seq", "counter_prefix": "TR-", "counter_offset": 0},
        "/staged_schedules": {"key": "staging_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authored state (paths handled by the host)."""
    before_nodes = before.get("nodes") or {}
    after_nodes = after.get("nodes") or {}
    before_readings = before.get("readings") or {}
    after_readings = after.get("readings") or {}
    before_staged = before.get("staged_schedules") or {}
    after_staged = after.get("staged_schedules") or {}

    for path, node in after_nodes.items():
        if node.get("path") != path:
            raise ValueError(
                "node record %r field path is %r; the /nodes key and the path field must match exactly."
                % (path, node.get("path"))
            )
        content = node.get("content") or ""
        if node.get("node_type") == "file":
            expected_sha = hashlib.sha256(content.encode("utf-8")).hexdigest()
            if node.get("sha256") not in (None, expected_sha):
                raise ValueError(
                    "node %r field sha256 is %r but its content hashes to %r; set sha256 to %r or null."
                    % (path, node.get("sha256"), expected_sha, expected_sha)
                )
            previous = before_nodes.get(path)
            if previous is not None and previous.get("read_only") and previous.get("content") != content:
                raise ValueError(
                    "node %r field content cannot change: it is read-only seeded evidence (read_only=true). "
                    "Add a new file under the raw directory instead and record a new reading." % path
                )

    for reading_id, reading in after_readings.items():
        if reading.get("reading_id") != reading_id:
            raise ValueError(
                "reading record %r field reading_id is %r; the /readings key and reading_id must match."
                % (reading_id, reading.get("reading_id"))
            )
        if not READING_ID_RE.fullmatch(str(reading.get("reading_id") or "")):
            raise ValueError(
                "reading %r field reading_id must match TR-<4+ digits>, e.g. TR-0001." % reading_id
            )
        file_path = reading.get("file_path")
        node = after_nodes.get(file_path)
        if node is None or node.get("node_type") != "file":
            raise ValueError(
                "reading %r field file_path is %r which is not a workspace file in /nodes; record readings "
                "only against existing files." % (reading_id, file_path)
            )
        previous = before_readings.get(reading_id)
        if previous is not None:
            for key in (
                "event_ref",
                "file_path",
                "file_sha256_at_read",
                "selector",
                "field",
                "value",
                "unit",
                "observed_at",
                "recorded_at",
            ):
                if previous.get(key) != reading.get(key):
                    raise ValueError(
                        "reading %r field %s is immutable once captured; a changed source file makes the "
                        "reading stale, so record a new reading instead." % (reading_id, key)
                    )
            continue
        if node.get("sha256") is not None and reading.get("file_sha256_at_read") != node.get("sha256"):
            raise ValueError(
                "reading %r field file_sha256_at_read is %r but node %r sha256 is %r; bind the reading to the "
                "current file hash." % (reading_id, reading.get("file_sha256_at_read"), file_path, node.get("sha256"))
            )

    for staging_id, version in after_staged.items():
        if version.get("staging_id") != staging_id:
            raise ValueError(
                "staged schedule %r field staging_id is %r; the /staged_schedules key and staging_id must match."
                % (staging_id, version.get("staging_id"))
            )
        previous = before_staged.get(staging_id)
        if previous is not None:
            for key in (
                "event_ref",
                "version",
                "file_path",
                "file_sha256",
                "schedule_content",
                "permit_citation",
                "calculation_ref",
                "cited_reading_ids",
                "declared_total_mwh",
                "declared_bess_mwh",
            ):
                if previous.get(key) != version.get(key):
                    raise ValueError(
                        "staged schedule %r field %s is immutable once created; stage a new version instead."
                        % (staging_id, key)
                    )
        try:
            document = json.loads(version.get("schedule_content") or "{}")
            blocks = document.get("blocks") or []
            derived_total = sum((_block_energy_mwh(block) for block in blocks), start=Decimal("0"))
        except (TypeError, ValueError, InvalidOperation, AttributeError):
            raise ValueError(
                "staged schedule %r field schedule_content is not a parseable JSON schedule document."
                % staging_id
            )
        stored_total = Decimal(str(version.get("declared_total_mwh")))
        if abs(derived_total - stored_total) > TOLERANCE_MWH:
            raise ValueError(
                "staged schedule %r field declared_total_mwh is %s but its blocks sum to %s; the total is "
                "derived from the schedule rows." % (staging_id, stored_total, derived_total)
            )

    if int(after.get("reading_seq") or 0) < int(before.get("reading_seq") or 0):
        raise ValueError("field reading_seq must not decrease; reading ids are issued in creation order.")


# --------------------------------------------------------------------------------------
# Pipeline parsing helpers
# --------------------------------------------------------------------------------------

_META_SYNTAX = (
    ("`", "command substitution"),
    ("$(", "command substitution"),
    ("&&", "command chaining"),
    ("||", "command chaining"),
    (";", "command chaining"),
    (">", "output redirection"),
    ("<", "input redirection"),
)

_SUPPORTED_COMMANDS = ("grep", "wc", "head", "tail", "sort", "uniq", "jsonl_summary")


def _split_pipeline(command: str) -> List[str]:
    text = command.strip()
    if not text:
        raise _ToolError("invalid_command", "command must not be empty.", "command")
    for token, label in _META_SYNTAX:
        if token in text:
            raise _ToolError(
                "invalid_command",
                "Unsupported shell syntax %r (%s); only '|' pipelines of %s are supported."
                % (token, label, ", ".join(_SUPPORTED_COMMANDS)),
                "command",
            )
    stages = [part.strip() for part in text.split("|")]
    if any(part == "" for part in stages):
        raise _ToolError("invalid_command", "Every pipeline stage must name a supported command.", "command")
    return stages


def _tokens(stage_text: str) -> List[str]:
    try:
        return shlex.split(stage_text, posix=True)
    except ValueError as exc:
        raise _ToolError("invalid_command", "Command could not be tokenized: %s." % exc, "command")


def _parse_grep(args: List[str]) -> dict:
    opts = {"i": False, "v": False, "c": False, "n": False, "F": False, "E": False}
    raw: List[str] = []
    index = 0
    while index < len(args) and len(args[index]) > 1 and args[index].startswith("-"):
        token = args[index]
        if token.startswith("--"):
            raise _ToolError("invalid_command", "Unsupported grep option %r; use -i -v -c -n -F -E." % token, "command")
        for char in token[1:]:
            if char not in opts:
                raise _ToolError(
                    "invalid_command", "Unsupported grep option -%s; use -i -v -c -n -F -E." % char, "command"
                )
            opts[char] = True
        raw.append(token)
        index += 1
    rest = args[index:]
    if not rest:
        raise _ToolError("invalid_command", "grep requires a pattern operand.", "command")
    return {
        "command": "grep",
        "options": raw,
        "operands": rest,
        "opts": opts,
        "pattern": rest[0],
        "files": rest[1:],
    }


def _parse_wc(args: List[str]) -> dict:
    opts = {"l": False, "w": False, "c": False}
    raw: List[str] = []
    index = 0
    while index < len(args) and len(args[index]) > 1 and args[index].startswith("-"):
        token = args[index]
        if token.startswith("--"):
            raise _ToolError("invalid_command", "Unsupported wc option %r; use -l -w -c." % token, "command")
        for char in token[1:]:
            if char not in opts:
                raise _ToolError("invalid_command", "Unsupported wc option -%s; use -l -w -c." % char, "command")
            opts[char] = True
        raw.append(token)
        index += 1
    if not any(opts.values()):
        opts = {"l": True, "w": True, "c": True}
    return {"command": "wc", "options": raw, "operands": args[index:], "opts": opts, "files": args[index:]}


def _parse_head_tail(name: str, args: List[str]) -> dict:
    count = 10
    raw: List[str] = []
    index = 0
    while index < len(args) and len(args[index]) > 1 and args[index].startswith("-"):
        token = args[index]
        if token.startswith("--"):
            raise _ToolError("invalid_command", "Unsupported %s option %r; use -n N." % (name, token), "command")
        if token in ("-f", "-nf") or "f" in token[1:]:
            raise _ToolError(
                "invalid_command",
                "%s follow mode (-f) is not supported over a static workspace tree." % name,
                "command",
            )
        if token == "-n":
            index += 1
            if index >= len(args):
                raise _ToolError("invalid_command", "%s -n requires a line count." % name, "command")
            spec = args[index]
        elif token.startswith("-n"):
            spec = token[2:]
        else:
            raise _ToolError("invalid_command", "Unsupported %s option %r; use -n N." % (name, token), "command")
        if not spec.isdigit():
            raise _ToolError("invalid_command", "%s -n requires a non-negative integer count." % name, "command")
        count = int(spec)
        raw.append("-n%d" % count)
        index += 1
    return {
        "command": name,
        "options": raw,
        "operands": args[index:],
        "count": count,
        "files": args[index:],
    }


_KEY_SPEC_RE = re.compile(r"([0-9]+)(?:,([0-9]+))?")


def _parse_sort(args: List[str]) -> dict:
    opts = {"n": False, "r": False, "u": False, "f": False}
    raw: List[str] = []
    key_start: Optional[int] = None
    key_end: Optional[int] = None
    separator: Optional[str] = None
    index = 0
    while index < len(args) and len(args[index]) > 1 and args[index].startswith("-"):
        token = args[index]
        if token.startswith("--"):
            raise _ToolError("invalid_command", "Unsupported sort option %r; use -n -r -u -f -k -t." % token, "command")
        body = token[1:]
        cursor = 0
        while cursor < len(body):
            char = body[cursor]
            if char in "nruf":
                opts[char] = True
                cursor += 1
            elif char == "k":
                spec = body[cursor + 1:]
                if spec == "":
                    index += 1
                    if index >= len(args):
                        raise _ToolError("invalid_command", "sort -k requires a field spec such as -k5 or -k5,5.", "command")
                    spec = args[index]
                match = _KEY_SPEC_RE.fullmatch(spec)
                if not match:
                    raise _ToolError(
                        "invalid_command",
                        "sort -k supports plain field numbers only, e.g. -k5 or -k5,5 (received %r)." % spec,
                        "command",
                    )
                key_start = int(match.group(1))
                key_end = int(match.group(2)) if match.group(2) else key_start
                if key_start < 1 or key_end < key_start:
                    raise _ToolError("invalid_command", "sort -k field numbers are 1-based and ascending.", "command")
                cursor = len(body)
            elif char == "t":
                spec = body[cursor + 1:]
                if spec == "":
                    index += 1
                    if index >= len(args):
                        raise _ToolError("invalid_command", "sort -t requires a separator character.", "command")
                    spec = args[index]
                if len(spec) != 1:
                    raise _ToolError("invalid_command", "sort -t requires a single-character separator.", "command")
                separator = spec
                cursor = len(body)
            else:
                raise _ToolError(
                    "invalid_command", "Unsupported sort option -%s; use -n -r -u -f -k -t." % char, "command"
                )
        raw.append(token)
        index += 1
    return {
        "command": "sort",
        "options": raw,
        "operands": args[index:],
        "opts": opts,
        "key_start": key_start,
        "key_end": key_end,
        "separator": separator,
        "files": args[index:],
    }


def _parse_uniq(args: List[str]) -> dict:
    opts = {"c": False, "d": False, "u": False}
    raw: List[str] = []
    index = 0
    while index < len(args) and len(args[index]) > 1 and args[index].startswith("-"):
        token = args[index]
        if token.startswith("--"):
            raise _ToolError("invalid_command", "Unsupported uniq option %r; use -c -d -u." % token, "command")
        for char in token[1:]:
            if char not in opts:
                raise _ToolError("invalid_command", "Unsupported uniq option -%s; use -c -d -u." % char, "command")
            opts[char] = True
        raw.append(token)
        index += 1
    return {"command": "uniq", "options": raw, "operands": args[index:], "opts": opts, "files": args[index:]}


def _parse_jsonl_summary(args: List[str]) -> dict:
    fields: List[str] = []
    raw: List[str] = []
    index = 0
    while index < len(args):
        token = args[index]
        if token == "--field":
            index += 1
            if index >= len(args):
                raise _ToolError("invalid_command", "jsonl_summary --field requires a field name.", "command")
            fields.append(args[index])
            raw.append("--field")
            index += 1
        elif token.startswith("--field="):
            fields.append(token.split("=", 1)[1])
            raw.append("--field")
            index += 1
        elif token.startswith("-") and len(token) > 1:
            raise _ToolError(
                "invalid_command", "Unsupported jsonl_summary option %r; use --field NAME." % token, "command"
            )
        else:
            break
    if not fields:
        raise _ToolError("invalid_command", "jsonl_summary requires at least one --field NAME option.", "command")
    return {
        "command": "jsonl_summary",
        "options": raw,
        "operands": fields + args[index:],
        "fields": fields,
        "files": args[index:],
    }


def _parse_stage(stage_text: str) -> dict:
    tokens = _tokens(stage_text)
    if not tokens:
        raise _ToolError("invalid_command", "Every pipeline stage must name a supported command.", "command")
    name = tokens[0]
    args = tokens[1:]
    if name == "grep":
        return _parse_grep(args)
    if name == "wc":
        return _parse_wc(args)
    if name in ("head", "tail"):
        return _parse_head_tail(name, args)
    if name == "sort":
        return _parse_sort(args)
    if name == "uniq":
        return _parse_uniq(args)
    if name == "jsonl_summary":
        return _parse_jsonl_summary(args)
    raise _ToolError(
        "invalid_command",
        "Unsupported command %r; supported commands are %s." % (name, ", ".join(_SUPPORTED_COMMANDS)),
        "command",
    )


def _bre_to_python(pattern: str) -> str:
    out: List[str] = []
    index = 0
    length = len(pattern)
    while index < length:
        char = pattern[index]
        if char == "\\" and index + 1 < length:
            nxt = pattern[index + 1]
            if nxt in "(){}+?|":
                out.append(nxt)
            elif nxt == "n":
                out.append("\\n")
            elif nxt == "t":
                out.append("\\t")
            else:
                out.append(re.escape(nxt))
            index += 2
        elif char in "(){}+?|":
            out.append("\\" + char)
            index += 1
        elif char == "[":
            cursor = index + 1
            if cursor < length and pattern[cursor] == "^":
                cursor += 1
            if cursor < length and pattern[cursor] == "]":
                cursor += 1
            while cursor < length and pattern[cursor] != "]":
                if pattern[cursor] == "\\":
                    cursor += 1
                cursor += 1
            out.append(pattern[index:min(cursor + 1, length)])
            index = cursor + 1
        else:
            out.append(char)
            index += 1
    return "".join(out)


def _compile_grep(pattern: str, regex_mode: str, ignore_case: bool):
    flags = re.IGNORECASE if ignore_case else 0
    if regex_mode == "fixed":
        needle = pattern.translate(_FOLD) if ignore_case else pattern
        return lambda text: (text.translate(_FOLD) if ignore_case else text).find(needle) >= 0
    if regex_mode == "basic":
        source = _bre_to_python(pattern)
    else:
        source = pattern
    try:
        compiled = re.compile(source, flags)
    except re.error as exc:
        raise _ToolError(
            "invalid_pattern", "pattern %r is not a valid %s regular expression: %s." % (pattern, regex_mode, exc), "pattern"
        )
    return lambda text: compiled.search(text) is not None


def _leading_number(text: str) -> Decimal:
    match = re.match(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)", text.strip())
    if not match:
        return Decimal("0")
    try:
        return Decimal(match.group(0))
    except InvalidOperation:
        return Decimal("0")


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------


class ScadaBox:
    """Telemetry and resource automation console for CAMPUS-ATX-01."""

    def __init__(self, config: dict):
        self.config = ScadaBoxState(**config)

    # ------------------------------------------------------------------ helpers

    def _node(self, path: str, field: str = "path") -> WorkspaceNode:
        node = self.config.nodes.get(path)
        if node is None:
            raise _ToolError("not_found", "No workspace node exists at %s." % path, field)
        return node

    def _file_node(self, path: str, field: str = "path") -> WorkspaceNode:
        node = self._node(path, field)
        if node.node_type != "file":
            raise _ToolError("is_directory", "%s is a directory, not a file." % path, field)
        return node

    def _reading_status(self, reading: TelemetryReading) -> str:
        if reading.retired:
            return "retired"
        node = self.config.nodes.get(reading.file_path)
        if node is None or node.sha256 != reading.file_sha256_at_read:
            return "stale"
        return "current"

    def _reading_dict(self, reading: TelemetryReading) -> dict:
        return {
            "reading_id": reading.reading_id,
            "event_ref": reading.event_ref,
            "file_path": reading.file_path,
            "file_sha256_at_read": reading.file_sha256_at_read,
            "selector": reading.selector.model_dump(),
            "field": reading.field,
            "value": reading.value,
            "unit": reading.unit,
            "observed_at": reading.observed_at,
            "recorded_at": reading.recorded_at,
            "status": self._reading_status(reading),
            "note": reading.note,
            "retire_reason": reading.retire_reason,
            "retired_at": reading.retired_at,
        }

    def _next_reading_id(self) -> str:
        sequence = self.config.reading_seq
        while True:
            sequence += 1
            candidate = "TR-%04d" % sequence
            if candidate not in self.config.readings:
                self.config.reading_seq = sequence
                return candidate

    def _entry(self, node: WorkspaceNode) -> dict:
        return {
            "name": _basename(node.path),
            "path": node.path,
            "node_type": node.node_type,
            "size_bytes": node.size_bytes,
            "modified_at": node.modified_at,
            "format_class": node.format_class,
            "read_only": node.read_only,
        }

    def _manifest_for(self, resource_id: str):
        prefix = ROOT + "/loads/"
        for path in sorted(self.config.nodes, key=_byte_key):
            if not path.startswith(prefix):
                continue
            node = self.config.nodes[path]
            if node.node_type != "file" or node.format_class != "json":
                continue
            try:
                document = json.loads(node.content, parse_float=Decimal)
            except (json.JSONDecodeError, InvalidOperation):
                continue
            if isinstance(document, dict) and document.get("resource_id") == resource_id:
                return node, document
        return None, None

    def _evidence_rows(self, path: str) -> List[dict]:
        node = self.config.nodes.get(path)
        if node is None or node.node_type != "file":
            return []
        rows: List[dict] = []
        if node.format_class == "csv":
            try:
                reader = _csv.DictReader(node.content.splitlines())
                for row in reader:
                    rows.append(dict(row))
            except (_csv.Error, ValueError):
                return []
        elif node.format_class == "jsonl":
            for line in node.content.splitlines():
                if not line.strip():
                    continue
                try:
                    parsed = json.loads(line, parse_float=Decimal)
                except (json.JSONDecodeError, InvalidOperation):
                    continue
                if isinstance(parsed, dict):
                    rows.append(parsed)
        return rows

    def _bess_mw_cap(self, window_start: datetime, window_end: datetime) -> Decimal:
        cap = BESS_MAX_MW
        for path in sorted(self.config.nodes, key=_byte_key):
            node = self.config.nodes[path]
            if node.node_type != "file" or node.format_class not in ("csv", "jsonl"):
                continue
            if not (path.startswith(ROOT + "/bess/") or path.startswith(ROOT + "/inverters/")):
                continue
            for row in self._evidence_rows(path):
                asset = row.get("asset_id")
                if asset is not None and asset != BESS_ASSET:
                    continue
                raw_ts = None
                for key in ("ts_local", "interval_start_local", "ts_utc"):
                    if isinstance(row.get(key), str):
                        raw_ts = row[key]
                        break
                if raw_ts is None:
                    continue
                try:
                    moment = _parse_instant(raw_ts, "ts_local")
                except _ToolError:
                    continue
                if moment < window_start or moment > window_end:
                    continue
                available = row.get("available_discharge_mw")
                if available is not None and not isinstance(available, bool):
                    try:
                        cap = min(cap, Decimal(str(available)))
                    except (InvalidOperation, ValueError):
                        pass
                derate = row.get("derate_mw")
                if derate is not None and not isinstance(derate, bool):
                    try:
                        cap = min(cap, BESS_MAX_MW - Decimal(str(derate)))
                    except (InvalidOperation, ValueError):
                        pass
                if row.get("availability") == "offline":
                    cap = Decimal("0")
        return cap

    # ------------------------------------------------------------------ read tools

    @tool
    def list_directory(self, path: str, recursive: bool = False) -> dict:
        """List the entries of a workspace directory.

        Navigate the virtual telemetry workspace before reading, writing or staging. Paths are
        returned in normalized absolute POSIX form without a trailing slash; entries are sorted in
        LC_ALL=C byte order.

        Args:
            path: Absolute directory path under /telemetry/2026-07-20/CAMPUS-ATX-01; the opening
                root is /telemetry/2026-07-20/CAMPUS-ATX-01.
            recursive: When true list every descendant by full path; when false list immediate
                children only. Defaults to false.

        Returns:
            Dict with the normalized path, recursive flag, entry_count and entries of
            {name, path, node_type, size_bytes, modified_at, format_class, read_only}.
        """
        try:
            normalized = _normalize_path(path)
            node = self._node(normalized)
            if node.node_type != "directory":
                raise _ToolError("not_directory", "%s is a file, not a directory." % normalized, "path")
            deep = _require_bool(recursive, "recursive")
            if deep:
                prefix = normalized + "/"
                entries = [
                    self.config.nodes[candidate]
                    for candidate in self.config.nodes
                    if candidate.startswith(prefix)
                ]
                entries.sort(key=lambda item: _byte_key(item.path))
            else:
                entries = [
                    candidate
                    for candidate in self.config.nodes.values()
                    if _parent(candidate.path) == normalized
                ]
                entries.sort(key=lambda item: _byte_key(_basename(item.path)))
            payload = [self._entry(item) for item in entries]
            return {
                "path": normalized,
                "recursive": deep,
                "entry_count": len(payload),
                "entries": payload,
            }
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def get_file_metadata(self, path: str) -> dict:
        """Inspect a workspace file or directory and return its identity and format details.

        Use this discovery step to obtain the current SHA-256 precondition required by write_file and
        edit_file. Reading never changes state.

        Args:
            path: Absolute workspace path of the file or directory to inspect.

        Returns:
            Dict with path, node_type, size_bytes, line_count, sha256, modified_at, format_class and
            read_only plus columns/data_row_count for CSV, object_count for JSONL, or entry_count for
            a directory.
        """
        try:
            normalized = _normalize_path(path)
            node = self._node(normalized)
            payload = {
                "path": node.path,
                "node_type": node.node_type,
                "size_bytes": node.size_bytes,
                "line_count": node.line_count,
                "sha256": node.sha256,
                "modified_at": node.modified_at,
                "format_class": node.format_class,
                "read_only": node.read_only,
            }
            if node.node_type == "directory":
                payload["entry_count"] = len(
                    [item for item in self.config.nodes.values() if _parent(item.path) == node.path]
                )
            elif node.format_class == "csv":
                try:
                    rows = list(_csv.reader(node.content.splitlines()))
                except _csv.Error as exc:
                    raise _ToolError("schedule_invalid", "CSV content could not be parsed: %s." % exc, "path")
                payload["columns"] = rows[0] if rows else []
                payload["data_row_count"] = max(0, len([row for row in rows[1:] if any(cell != "" for cell in row)]))
            elif node.format_class == "jsonl":
                payload["object_count"] = len([line for line in node.content.splitlines() if line.strip()])
            return payload
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def find_files(
        self,
        pattern: str,
        path: str = ROOT,
        format_class: Optional[Literal["csv", "json", "jsonl", "markdown", "text", "directory"]] = None,
        max_results: int = 100,
    ) -> dict:
        """Locate workspace entries by POSIX path glob (path matching only, never content search).

        Patterns support '*', '?' and '**' (where '**/' also matches zero directories) and are matched
        against paths relative to `path`, case-sensitively in LC_ALL=C order.

        Args:
            pattern: Glob pattern such as **/*.jsonl or schedules/*.json.
            path: Absolute directory under the telemetry root to match from; defaults to the
                workspace root /telemetry/2026-07-20/CAMPUS-ATX-01.
            format_class: Optional filter: csv, json, jsonl, markdown, text or directory.
            max_results: Maximum number of matching paths to return; defaults to 100.

        Returns:
            Dict with pattern, path, format_class, total_matches, truncated and results entries of
            {path, node_type, size_bytes, modified_at, format_class, read_only}; zero matches is a
            successful empty result.
        """
        try:
            _require_text(pattern, "pattern")
            base = _normalize_path(path)
            base_node = self._node(base)
            limit = _require_int(max_results, "max_results", minimum=1)
            if format_class is not None and format_class not in FORMAT_CLASSES:
                raise _ToolError(
                    "invalid_argument",
                    "format_class must be one of %s." % ", ".join(FORMAT_CLASSES),
                    "format_class",
                )
            regex_source = self._glob_regex(pattern)
            try:
                compiled = re.compile(regex_source)
            except re.error as exc:
                raise _ToolError("invalid_pattern", "pattern %r is invalid: %s." % (pattern, exc), "pattern")
            candidates: List[WorkspaceNode] = []
            if base_node.node_type == "file":
                if compiled.fullmatch(_basename(base)):
                    candidates.append(base_node)
            else:
                prefix = base + "/"
                for candidate in self.config.nodes.values():
                    if not candidate.path.startswith(prefix):
                        continue
                    relative = candidate.path[len(prefix):]
                    if compiled.fullmatch(relative):
                        candidates.append(candidate)
            if format_class is not None:
                candidates = [item for item in candidates if item.format_class == format_class]
            candidates.sort(key=lambda item: _byte_key(item.path))
            total = len(candidates)
            shown = candidates[:limit]
            return {
                "pattern": pattern,
                "path": base,
                "format_class": format_class,
                "total_matches": total,
                "truncated": total > limit,
                "results": [self._entry(item) for item in shown],
            }
        except _ToolError as exc:
            return exc.envelope()

    @staticmethod
    def _glob_regex(pattern: str) -> str:
        out: List[str] = ["^"]
        index = 0
        length = len(pattern)
        while index < length:
            char = pattern[index]
            if char == "*":
                if pattern.startswith("**", index):
                    index += 2
                    if index < length and pattern[index] == "/":
                        out.append("(?:[^/]+/)*")
                        index += 1
                    else:
                        out.append(".*")
                    continue
                out.append("[^/]*")
                index += 1
            elif char == "?":
                out.append("[^/]")
                index += 1
            else:
                out.append(re.escape(char))
                index += 1
        out.append("$")
        return "".join(out)

    @tool
    def grep_files(
        self,
        pattern: str,
        path: str,
        regex_mode: Literal["basic", "extended", "fixed"] = "extended",
        ignore_case: bool = False,
        invert: bool = False,
        max_results: int = 50,
    ) -> dict:
        """Search the actual content of workspace files under a path, recursively.

        Matches are returned as path:line_number:text; per-file counts cover all matches while
        `matches` is capped at max_results. ASCII case folding only; an invalid pattern or missing
        path is an error, not an empty result.

        Args:
            pattern: Text or regular expression to select.
            path: Absolute file or directory path under the telemetry root to search recursively.
            regex_mode: basic (POSIX BRE), extended (POSIX ERE) or fixed (literal). Defaults to
                extended.
            ignore_case: Fold ASCII letter case while matching. Defaults to false.
            invert: Select non-matching lines instead of matching lines. Defaults to false.
            max_results: Maximum number of match objects returned. Defaults to 50.

        Returns:
            Dict with pattern, path, regex_mode, ignore_case, invert, total_matches, truncated,
            matches (path, line_number, text) and file_counts (path, matches).
        """
        try:
            _require_text(pattern, "pattern")
            base = _normalize_path(path)
            base_node = self._node(base)
            if regex_mode not in ("basic", "extended", "fixed"):
                raise _ToolError(
                    "invalid_argument", "regex_mode must be basic, extended or fixed.", "regex_mode"
                )
            fold = _require_bool(ignore_case, "ignore_case")
            flip = _require_bool(invert, "invert")
            limit = _require_int(max_results, "max_results", minimum=1)
            matcher = _compile_grep(pattern, regex_mode, fold)
            if base_node.node_type == "file":
                targets = [base_node]
            else:
                prefix = base + "/"
                targets = sorted(
                    [item for item in self.config.nodes.values() if item.path.startswith(prefix) and item.node_type == "file"],
                    key=lambda item: _byte_key(item.path),
                )
            matches: List[dict] = []
            counts: List[dict] = []
            total = 0
            for node in targets:
                selected = 0
                for number, line in enumerate(node.content.splitlines(), 1):
                    hit = matcher(line)
                    if hit == flip:
                        continue
                    selected += 1
                    total += 1
                    if len(matches) < limit:
                        matches.append({"path": node.path, "line_number": number, "text": line})
                if selected:
                    counts.append({"path": node.path, "matches": selected})
            return {
                "pattern": pattern,
                "path": base,
                "regex_mode": regex_mode,
                "ignore_case": fold,
                "invert": flip,
                "total_matches": total,
                "truncated": total > limit,
                "matches": matches,
                "file_counts": counts,
            }
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def read_file(self, path: str, offset_line: int = 1, limit_lines: int = 200) -> dict:
        """Read an exact line range of a workspace file.

        Args:
            path: Absolute workspace file path to read.
            offset_line: 1-based first line to return. Defaults to 1.
            limit_lines: Maximum number of lines to return. Defaults to 200.

        Returns:
            Dict with path, offset_line, limit_lines, returned_lines, total_lines, truncated, sha256
            and the exact content of the requested range; reading never alters the file.
        """
        try:
            normalized = _normalize_path(path)
            node = self._file_node(normalized)
            offset = _require_int(offset_line, "offset_line", minimum=1)
            limit = _require_int(limit_lines, "limit_lines", minimum=1)
            all_lines = node.content.splitlines(keepends=True)
            total = len(all_lines)
            if offset > total and total > 0:
                raise _ToolError(
                    "invalid_range",
                    "offset_line %d is beyond the file length of %d lines." % (offset, total),
                    "offset_line",
                )
            window = all_lines[offset - 1: offset - 1 + limit]
            return {
                "path": node.path,
                "offset_line": offset,
                "limit_lines": limit,
                "returned_lines": len(window),
                "total_lines": total,
                "truncated": offset - 1 + len(window) < total,
                "sha256": node.sha256,
                "content": "".join(window),
            }
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def diff_files(self, path_a: str, path_b: str, context_lines: int = 3) -> dict:
        """Produce a unified diff between two workspace files.

        Uses the GNU diffutils unified hunk format with --- and +++ headers and
        @@ -oldstart,oldcount +newstart,newcount @@ hunk headers, comparing lines in LC_ALL=C order.

        Args:
            path_a: Absolute path of the original file.
            path_b: Absolute path of the revised file.
            context_lines: Unchanged context lines around each hunk. Defaults to 3.

        Returns:
            Dict with path_a, path_b, identical, context_lines, lines_added, lines_removed and the
            unified diff text; reading changes nothing.
        """
        try:
            first = self._file_node(_normalize_path(path_a, "path_a"), "path_a")
            second = self._file_node(_normalize_path(path_b, "path_b"), "path_b")
            context = _require_int(context_lines, "context_lines", minimum=0)
            if first.content == second.content:
                return {
                    "path_a": first.path,
                    "path_b": second.path,
                    "identical": True,
                    "context_lines": context,
                    "lines_added": 0,
                    "lines_removed": 0,
                    "diff": "",
                }
            diff_lines = list(
                _diff_unified(
                    first.content.splitlines(),
                    second.content.splitlines(),
                    "a/" + _basename(first.path),
                    "b/" + _basename(second.path),
                    context,
                )
            )
            added = len([line for line in diff_lines if line.startswith("+") and not line.startswith("+++")])
            removed = len([line for line in diff_lines if line.startswith("-") and not line.startswith("---")])
            return {
                "path_a": first.path,
                "path_b": second.path,
                "identical": False,
                "context_lines": context,
                "lines_added": added,
                "lines_removed": removed,
                "diff": "\n".join(diff_lines) + "\n",
            }
        except _ToolError as exc:
            return exc.envelope()

    # ------------------------------------------------------------------ write tools

    @tool
    def write_file(
        self,
        path: str,
        content: str,
        overwrite: bool = False,
        expected_sha256: Optional[str] = None,
        create_dirs: bool = False,
    ) -> dict:
        """Create or replace a UTF-8 text file in the workspace (maximum 1,048,576 bytes).

        Existing read-only seeded evidence cannot be replaced, but new files may be created inside
        the raw directories ami/, bess/, loads/ and inverters/. A file written under schedules/ is a
        draft only: it has no authorization effect until stage_dispatch_schedule accepts it.

        Args:
            path: Absolute destination path under the telemetry root.
            content: UTF-8 text to store.
            overwrite: Allow replacing an existing non-read-only file. Defaults to false; a matching
                expected_sha256 also permits replacement.
            expected_sha256: Optional current SHA-256 precondition from get_file_metadata.
            create_dirs: Create missing parent directories when true. Defaults to false.

        Returns:
            Dict with path, node_type, format_class, size_bytes, line_count, sha256, modified_at,
            created and staged (always false).
        """
        try:
            normalized = _normalize_path(path)
            text = _require_text(content, "content", allow_empty=True)
            if "\x00" in text:
                raise _ToolError("non_text_content", "content must be UTF-8 text without NUL bytes.", "content")
            encoded = text.encode("utf-8")
            if len(encoded) > MAX_CONTENT_BYTES:
                raise _ToolError(
                    "content_too_large",
                    "content is %d bytes; the maximum is %d bytes." % (len(encoded), MAX_CONTENT_BYTES),
                    "content",
                )
            allow_overwrite = _require_bool(overwrite, "overwrite")
            make_dirs = _require_bool(create_dirs, "create_dirs")
            existing = self.config.nodes.get(normalized)
            created = existing is None
            if existing is not None:
                if existing.node_type == "directory":
                    raise _ToolError("is_directory", "%s is a directory." % normalized, "path")
                if existing.read_only:
                    raise _ToolError(
                        "read_only",
                        "%s is read-only seeded evidence; create a new file beside it instead." % normalized,
                        "path",
                    )
                if expected_sha256 is not None:
                    expected = _require_text(expected_sha256, "expected_sha256")
                    if existing.sha256 != expected:
                        raise _ToolError(
                            "stale_content",
                            "%s changed: current sha256 is %s but expected_sha256 was %s; re-read the file and retry."
                            % (normalized, existing.sha256, expected),
                            "expected_sha256",
                        )
                elif not allow_overwrite:
                    raise _ToolError(
                        "exists",
                        "%s already exists; pass overwrite=true or the matching expected_sha256." % normalized,
                        "path",
                    )
            parent = _parent(normalized)
            staged_nodes = dict(self.config.nodes)
            if parent not in staged_nodes:
                if not make_dirs:
                    raise _ToolError(
                        "parent_not_found",
                        "Parent directory %s does not exist; pass create_dirs=true to create it." % parent,
                        "path",
                    )
                missing: List[str] = []
                cursor = parent
                while cursor and cursor != "/" and cursor not in staged_nodes:
                    missing.append(cursor)
                    cursor = _parent(cursor)
                for directory in reversed(missing):
                    staged_nodes[directory] = _make_dir(directory, False)
                    staged_nodes[directory].modified_at = self.config.current_time
            new_node = _make_file(normalized, text, False)
            new_node.modified_at = self.config.current_time
            staged_nodes[normalized] = new_node
            self.config.nodes = staged_nodes
            return {
                "path": new_node.path,
                "node_type": new_node.node_type,
                "format_class": new_node.format_class,
                "size_bytes": new_node.size_bytes,
                "line_count": new_node.line_count,
                "sha256": new_node.sha256,
                "modified_at": new_node.modified_at,
                "created": created,
                "staged": False,
            }
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def edit_file(
        self,
        path: str,
        old_text: str,
        new_text: str,
        occurrence: str = "unique",
        expected_sha256: Optional[str] = None,
    ) -> dict:
        """Replace an exact excerpt in an existing authored workspace file.

        Raw seeded evidence is read-only; corrections arrive as new files. A stale expected_sha256,
        a missing excerpt or an ambiguous excerpt is refused and the file is left unchanged.

        Args:
            path: Absolute path of the authored file to edit.
            old_text: Exact non-empty text to find.
            new_text: Replacement text; may be empty.
            occurrence: "unique" for the sole match, or a 1-based occurrence number such as "1".
            expected_sha256: Optional current SHA-256 precondition from get_file_metadata.

        Returns:
            Dict with path, changed_line_numbers, replacements, size_bytes, line_count, sha256 and
            modified_at of the edited file.
        """
        try:
            normalized = _normalize_path(path)
            node = self._file_node(normalized)
            needle = _require_text(old_text, "old_text")
            replacement = _require_text(new_text, "new_text", allow_empty=True)
            if node.read_only:
                raise _ToolError(
                    "read_only", "%s is read-only seeded evidence; create a new file instead." % normalized, "path"
                )
            if expected_sha256 is not None:
                expected = _require_text(expected_sha256, "expected_sha256")
                if node.sha256 != expected:
                    raise _ToolError(
                        "stale_content",
                        "%s changed: current sha256 is %s but expected_sha256 was %s; re-read the file and retry."
                        % (normalized, node.sha256, expected),
                        "expected_sha256",
                    )
            occurrences = node.content.count(needle)
            if occurrences == 0:
                raise _ToolError(
                    "not_found_match", "old_text does not occur in %s." % normalized, "old_text"
                )
            if occurrence == "unique":
                if occurrences > 1:
                    raise _ToolError(
                        "ambiguous_match",
                        "old_text occurs %d times in %s; pass occurrence=1..%d." % (occurrences, normalized, occurrences),
                        "occurrence",
                    )
                index = 1
            elif isinstance(occurrence, bool):
                raise _ToolError("invalid_argument", "occurrence must be 'unique' or a 1-based number.", "occurrence")
            elif isinstance(occurrence, int):
                index = occurrence
            elif isinstance(occurrence, str) and occurrence.isdigit():
                index = int(occurrence)
            else:
                raise _ToolError(
                    "invalid_occurrence", "occurrence must be 'unique' or a 1-based number such as 1.", "occurrence"
                )
            if index < 1 or index > occurrences:
                raise _ToolError(
                    "occurrence_out_of_range",
                    "occurrence %d is outside the %d match(es) of old_text in %s." % (index, occurrences, normalized),
                    "occurrence",
                )
            position = -1
            cursor = 0
            for _ in range(index):
                position = node.content.find(needle, cursor)
                cursor = position + len(needle)
            changed_line = node.content.count("\n", 0, position) + 1
            updated = node.content[:position] + replacement + node.content[position + len(needle):]
            new_node = _make_file(normalized, updated, False)
            new_node.modified_at = self.config.current_time
            staged_nodes = dict(self.config.nodes)
            staged_nodes[normalized] = new_node
            self.config.nodes = staged_nodes
            return {
                "path": new_node.path,
                "changed_line_numbers": [changed_line],
                "replacements": 1,
                "size_bytes": new_node.size_bytes,
                "line_count": new_node.line_count,
                "sha256": new_node.sha256,
                "modified_at": new_node.modified_at,
            }
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def copy_file(self, source_path: str, destination_path: str, overwrite: bool = False) -> dict:
        """Copy a workspace file byte-for-byte into a new path.

        Use it to derive an event schedule from schedules/candidate_dispatch_v0.json; the destination
        SHA-256 equals the source SHA-256.

        Args:
            source_path: Absolute source file path under the telemetry root.
            destination_path: Absolute destination file path; its parent directory must already exist.
            overwrite: Allow replacing an existing non-read-only destination file. Defaults to false.

        Returns:
            Dict with source_path, destination_path, source_sha256, sha256, size_bytes, created and
            modified_at of the new file.
        """
        try:
            source = self._file_node(_normalize_path(source_path, "source_path"), "source_path")
            destination = _normalize_path(destination_path, "destination_path")
            if source.path == destination:
                raise _ToolError(
                    "same_path", "source_path and destination_path are the same path %s." % destination, "destination_path"
                )
            allow_overwrite = _require_bool(overwrite, "overwrite")
            existing = self.config.nodes.get(destination)
            created = existing is None
            if existing is not None:
                if existing.node_type == "directory":
                    raise _ToolError("is_directory", "%s is a directory." % destination, "destination_path")
                if existing.read_only:
                    raise _ToolError(
                        "read_only", "%s is read-only seeded evidence and cannot be replaced." % destination, "destination_path"
                    )
                if not allow_overwrite:
                    raise _ToolError(
                        "exists", "%s already exists; pass overwrite=true to replace it." % destination, "destination_path"
                    )
            parent = _parent(destination)
            if parent not in self.config.nodes:
                raise _ToolError(
                    "parent_not_found", "Parent directory %s does not exist." % parent, "destination_path"
                )
            new_node = _make_file(destination, source.content, False)
            new_node.modified_at = self.config.current_time
            staged_nodes = dict(self.config.nodes)
            staged_nodes[destination] = new_node
            self.config.nodes = staged_nodes
            return {
                "source_path": source.path,
                "destination_path": new_node.path,
                "source_sha256": source.sha256,
                "sha256": new_node.sha256,
                "size_bytes": new_node.size_bytes,
                "created": created,
                "modified_at": new_node.modified_at,
            }
        except _ToolError as exc:
            return exc.envelope()

    # ------------------------------------------------------------------ pipeline runner

    @tool
    def run_telemetry_command(self, command: str, max_output_lines: int = 200) -> dict:
        """Run one deterministic, read-only text pipeline over current workspace files.

        Stages are separated by '|' and only grep (-i -v -c -n -F -E), wc (-l -w -c), head (-n),
        tail (-n, no -f), sort (-n -r -u -f -k -t), uniq (-c -d -u) and jsonl_summary (--field NAME)
        are supported; file operands must be absolute paths under the telemetry root. Redirections,
        command substitution, globs, ';', '&&' and '||' are refused as invalid_command.

        Args:
            command: Pipeline text such as
                grep -c state_of_charge_pct /telemetry/2026-07-20/CAMPUS-ATX-01/bess/BESS-ATX-01_state_1min.jsonl
            max_output_lines: Maximum stdout lines returned before truncation. Defaults to 200.

        Returns:
            Dict with command, parsed stages, stdout, stderr, exit_status (0 selected, 1 grep no
            match, 2 runtime error), output_line_count, true_line_count, stdout_bytes and truncated.
        """
        try:
            text = _require_text(command, "command")
            limit = _require_int(max_output_lines, "max_output_lines", minimum=1)
            stages = [_parse_stage(part) for part in _split_pipeline(text)]
        except _ToolError as exc:
            return exc.envelope()
        stdin_lines: Optional[List[str]] = None
        exit_status = 0
        try:
            for position, stage in enumerate(stages):
                stdin_lines, exit_status = self._exec_stage(stage, stdin_lines, position)
        except _StageError as exc:
            return {
                "command": text,
                "stages": [self._stage_echo(stage) for stage in stages],
                "stdout": "",
                "stderr": str(exc) + "\n",
                "exit_status": 2,
                "output_line_count": 0,
                "true_line_count": 0,
                "stdout_bytes": 0,
                "truncated": False,
            }
        lines = stdin_lines or []
        true_count = len(lines)
        shown = lines[:limit]
        stdout = "\n".join(shown)
        if shown:
            stdout += "\n"
        full = "\n".join(lines)
        if lines:
            full += "\n"
        return {
            "command": text,
            "stages": [self._stage_echo(stage) for stage in stages],
            "stdout": stdout,
            "stderr": "",
            "exit_status": exit_status,
            "output_line_count": len(shown),
            "true_line_count": true_count,
            "stdout_bytes": len(full.encode("utf-8")),
            "truncated": true_count > limit,
        }

    @staticmethod
    def _stage_echo(stage: dict) -> dict:
        return {
            "command": stage.get("command"),
            "options": list(stage.get("options") or []),
            "operands": list(stage.get("operands") or []),
        }

    def _read_source_lines(self, path: str) -> List[str]:
        normalized = _normalize_path(path, "command")
        node = self.config.nodes.get(normalized)
        if node is None:
            raise _StageError("%s: no such file in the workspace" % normalized)
        if node.node_type != "file":
            raise _StageError("%s: is a directory" % normalized)
        return node.content.splitlines()

    def _exec_stage(self, stage: dict, stdin_lines: Optional[List[str]], position: int):
        files = list(stage.get("files") or [])
        if files:
            sources: List[tuple] = [(path, self._read_source_lines(path)) for path in files]
        else:
            if stdin_lines is None:
                raise _ToolError(
                    "invalid_command",
                    "Pipeline stage %d (%s) has no file operand; only the first stage needs one, later "
                    "stages read the previous stage output." % (position + 1, stage["command"]),
                    "command",
                )
            sources = [(None, list(stdin_lines))]
        name = stage["command"]
        if name == "grep":
            return self._exec_grep(stage, sources)
        if name == "wc":
            return self._exec_wc(stage, sources)
        if name in ("head", "tail"):
            return self._exec_head_tail(stage, sources)
        if name == "sort":
            return self._exec_sort(stage, sources)
        if name == "uniq":
            return self._exec_uniq(stage, sources)
        if name == "jsonl_summary":
            return self._exec_jsonl_summary(stage, sources)
        raise _ToolError("invalid_command", "Unsupported command %r." % name, "command")

    @staticmethod
    def _exec_grep(stage: dict, sources: List[tuple]):
        opts = stage["opts"]
        matcher = _compile_grep(stage["pattern"], "fixed" if opts["F"] else ("extended" if opts["E"] else "basic"), opts["i"])
        multi = len(sources) > 1
        out: List[str] = []
        counts: List[tuple] = []
        total = 0
        for path, lines in sources:
            selected = 0
            for number, line in enumerate(lines, 1):
                hit = matcher(line)
                if hit == opts["v"]:
                    continue
                selected += 1
                total += 1
                if opts["c"]:
                    continue
                prefix = ""
                if multi and path is not None:
                    prefix += path + ":"
                if opts["n"]:
                    prefix += "%d:" % number
                out.append(prefix + line)
            counts.append((path, selected))
        if opts["c"]:
            if multi:
                out = ["%s:%d" % (path, count) for path, count in counts]
            else:
                out = [str(counts[0][1])]
        return out, (0 if total > 0 else 1)

    def _exec_wc(self, stage: dict, sources: List[tuple]):
        opts = stage["opts"]
        out: List[str] = []
        for path, lines in sources:
            parts: List[str] = []
            if opts["l"]:
                parts.append(str(len(lines)))
            if opts["w"]:
                parts.append(str(sum(len(line.split()) for line in lines)))
            if opts["c"]:
                node = self.config.nodes.get(path) if path is not None else None
                if node is not None:
                    byte_total = node.size_bytes
                else:
                    byte_total = sum(len(line.encode("utf-8")) + 1 for line in lines)
                parts.append(str(byte_total))
            suffix = " " + path if path is not None else ""
            out.append(" ".join(parts) + suffix)
        return out, 0

    @staticmethod
    def _exec_head_tail(stage: dict, sources: List[tuple]):
        count = stage["count"]
        out: List[str] = []
        for path, lines in sources:
            chunk = lines[:count] if stage["command"] == "head" else (lines[-count:] if count else [])
            out.extend(chunk)
        return out, 0

    @staticmethod
    def _exec_sort(stage: dict, sources: List[tuple]):
        opts = stage["opts"]
        key_start = stage["key_start"]
        key_end = stage["key_end"]
        separator = stage["separator"]
        numeric = opts["n"]
        fold = opts["f"]

        def key_of(line: str):
            if key_start is None:
                raw = line
            else:
                if separator is None:
                    fields = line.split()
                    joiner = " "
                else:
                    fields = line.split(separator)
                    joiner = separator
                raw = joiner.join(fields[key_start - 1: key_end])
            if fold:
                raw = raw.translate(_FOLD)
            return _leading_number(raw) if numeric else raw.encode("utf-8")

        lines: List[str] = []
        for _path, chunk in sources:
            lines.extend(chunk)
        ordered = sorted(lines, key=key_of)
        if opts["u"]:
            seen = set()
            unique: List[str] = []
            for line in ordered:
                marker = key_of(line)
                if marker in seen:
                    continue
                seen.add(marker)
                unique.append(line)
            ordered = unique
        if opts["r"]:
            ordered = list(reversed(ordered))
        return ordered, 0

    @staticmethod
    def _exec_uniq(stage: dict, sources: List[tuple]):
        opts = stage["opts"]
        stream: List[str] = []
        for _path, chunk in sources:
            stream.extend(chunk)
        groups: List[List] = []
        for line in stream:
            if groups and groups[-1][0] == line:
                groups[-1][1] += 1
            else:
                groups.append([line, 1])
        out: List[str] = []
        only_dup = opts["d"]
        only_uniq = opts["u"]
        for line, count in groups:
            if only_dup and only_uniq:
                continue
            if only_dup and count < 2:
                continue
            if only_uniq and count > 1:
                continue
            out.append(("%7d %s" % (count, line)) if opts["c"] else line)
        return out, 0

    @staticmethod
    def _exec_jsonl_summary(stage: dict, sources: List[tuple]):
        fields = stage["fields"]
        records: List[dict] = []
        for path, chunk in sources:
            for index, line in enumerate(chunk, 1):
                if not line.strip():
                    continue
                try:
                    parsed = json.loads(line, parse_float=Decimal)
                except (json.JSONDecodeError, InvalidOperation):
                    raise _StageError(
                        "jsonl_summary: %s: line %d is not valid JSON" % (path or "-", index)
                    )
                if not isinstance(parsed, dict):
                    raise _StageError(
                        "jsonl_summary: %s: line %d is not a JSON object" % (path or "-", index)
                    )
                records.append(parsed)
        out: List[str] = []
        for field in fields:
            count = 0
            null_count = 0
            missing_count = 0
            total = Decimal("0")
            lowest: Optional[Decimal] = None
            highest: Optional[Decimal] = None
            for record in records:
                if field not in record:
                    missing_count += 1
                    continue
                value = record[field]
                if value is None:
                    null_count += 1
                    continue
                if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
                    missing_count += 1
                    continue
                number = Decimal(str(value))
                count += 1
                total += number
                lowest = number if lowest is None else min(lowest, number)
                highest = number if highest is None else max(highest, number)
            if count:
                mean = (total / count).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
                summary = {
                    "field": field,
                    "count": count,
                    "null_count": null_count,
                    "missing_count": missing_count,
                    "sum": str(total),
                    "min": str(lowest),
                    "max": str(highest),
                    "mean": str(mean),
                }
            else:
                summary = {
                    "field": field,
                    "count": 0,
                    "null_count": null_count,
                    "missing_count": missing_count,
                    "sum": None,
                    "min": None,
                    "max": None,
                    "mean": None,
                }
            out.append(json.dumps(summary, separators=(",", ":")))
        return out, 0

    # ------------------------------------------------------------------ evidence tools

    @tool
    def record_telemetry_reading(
        self,
        event_ref: str,
        file_path: str,
        selector: Dict[str, Union[str, int]],
        field: str,
        expected_observed_at: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Capture one hash-bound telemetry value from a specific CSV row, JSONL line or JSON pointer.

        The reading records the source file SHA-256, the row's own timestamp and the unit inferred from
        the field suffix (kW, MW, kWh, MWh, percent, celsius); values are never converted. Existing
        evidence files are not modified. The resulting reading_id is the handoff artifact for PowerCalc
        and for staging.

        Args:
            event_ref: Demand-response event reference from GridOpsHub, e.g. DR-2026-0720-PEAK.
            file_path: Absolute source file path under the telemetry root.
            selector: {kind: csv_row, row: 1-based data row} | {kind: jsonl_line, line: 1-based line} |
                {kind: json_pointer, pointer: RFC 6901 pointer}.
            field: CSV column, JSONL key or JSON pointer final segment holding a numeric value.
            expected_observed_at: Optional expected row timestamp; a disagreement is refused as
                time_mismatch.
            note: Optional operator note retained by list_telemetry_readings.

        Returns:
            Dict of the created reading: reading_id, event_ref, file_path, file_sha256_at_read,
            selector, field, value, unit, observed_at, recorded_at, status, note.
        """
        try:
            reference = _validate_event_ref(event_ref)
            normalized = _normalize_path(file_path, "file_path")
            node = self._file_node(normalized, "file_path")
            if not isinstance(selector, dict):
                raise _ToolError("invalid_selector", "selector must be an object.", "selector")
            kind = selector.get("kind")
            if kind not in ("csv_row", "jsonl_line", "json_pointer"):
                raise _ToolError(
                    "invalid_selector", "selector.kind must be csv_row, jsonl_line or json_pointer.", "selector"
                )
            field_name = _require_text(field, "field")
            unit = _unit_for_field(field_name)
            row_context: dict = {}
            value_text: Optional[str] = None
            resolved_selector: dict = {"kind": kind, "row": None, "line": None, "pointer": None}

            if kind == "csv_row":
                if node.format_class != "csv":
                    raise _ToolError(
                        "selector_mismatch",
                        "%s is %s, not csv; use a selector kind that matches the file format."
                        % (normalized, node.format_class),
                        "selector",
                    )
                row_number = selector.get("row")
                if isinstance(row_number, bool) or not isinstance(row_number, int) or row_number < 1:
                    raise _ToolError(
                        "invalid_selector", "selector.row must be a 1-based integer data row.", "selector"
                    )
                try:
                    reader = _csv.DictReader(node.content.splitlines())
                    rows = [dict(item) for item in reader]
                except _csv.Error as exc:
                    raise _ToolError("invalid_selector", "CSV content could not be parsed: %s." % exc, "selector")
                if row_number > len(rows):
                    raise _ToolError(
                        "invalid_selector",
                        "selector.row %d is beyond the %d data row(s) of %s." % (row_number, len(rows), normalized),
                        "selector",
                    )
                row_context = rows[row_number - 1]
                if field_name not in row_context:
                    raise _ToolError(
                        "unknown_field",
                        "field %r is not a column of %s; columns are %s."
                        % (field_name, normalized, ", ".join(reader.fieldnames or [])),
                        "field",
                    )
                value_text = _decimal_text(row_context[field_name])
                resolved_selector["row"] = row_number

            elif kind == "jsonl_line":
                if node.format_class != "jsonl":
                    raise _ToolError(
                        "selector_mismatch",
                        "%s is %s, not jsonl; use a selector kind that matches the file format."
                        % (normalized, node.format_class),
                        "selector",
                    )
                line_number = selector.get("line")
                if isinstance(line_number, bool) or not isinstance(line_number, int) or line_number < 1:
                    raise _ToolError(
                        "invalid_selector", "selector.line must be a 1-based integer line.", "selector"
                    )
                lines = node.content.splitlines()
                if line_number > len(lines):
                    raise _ToolError(
                        "invalid_selector",
                        "selector.line %d is beyond the %d line(s) of %s." % (line_number, len(lines), normalized),
                        "selector",
                    )
                try:
                    parsed = json.loads(lines[line_number - 1], parse_float=Decimal)
                except (json.JSONDecodeError, InvalidOperation):
                    raise _ToolError(
                        "invalid_selector", "line %d of %s is not valid JSON." % (line_number, normalized), "selector"
                    )
                if not isinstance(parsed, dict):
                    raise _ToolError(
                        "invalid_selector", "line %d of %s is not a JSON object." % (line_number, normalized), "selector"
                    )
                row_context = parsed
                if field_name not in row_context:
                    raise _ToolError(
                        "unknown_field",
                        "field %r is not a key on line %d of %s; keys are %s."
                        % (field_name, line_number, normalized, ", ".join(sorted(row_context))),
                        "field",
                    )
                value_text = _decimal_text(row_context[field_name])
                resolved_selector["line"] = line_number

            else:
                if node.format_class != "json":
                    raise _ToolError(
                        "selector_mismatch",
                        "%s is %s, not json; use a selector kind that matches the file format."
                        % (normalized, node.format_class),
                        "selector",
                    )
                pointer = selector.get("pointer")
                if not isinstance(pointer, str) or not pointer.startswith("/"):
                    raise _ToolError(
                        "invalid_selector", "selector.pointer must be an RFC 6901 pointer starting with '/'.", "selector"
                    )
                try:
                    document = json.loads(node.content, parse_float=Decimal)
                except (json.JSONDecodeError, InvalidOperation):
                    raise _ToolError("invalid_selector", "%s is not valid JSON." % normalized, "selector")
                final_segment = pointer.split("/")[-1].replace("~1", "/").replace("~0", "~")
                if final_segment != field_name:
                    raise _ToolError(
                        "selector_mismatch",
                        "selector.pointer %r ends in %r but field is %r; they must name the same value."
                        % (pointer, final_segment, field_name),
                        "selector",
                    )
                resolved = document
                for raw_token in pointer.split("/")[1:]:
                    token = raw_token.replace("~1", "/").replace("~0", "~")
                    if isinstance(resolved, dict):
                        if token not in resolved:
                            raise _ToolError(
                                "invalid_selector",
                                "selector.pointer %r does not resolve in %s." % (pointer, normalized),
                                "selector",
                            )
                        resolved = resolved[token]
                    elif isinstance(resolved, list):
                        if not token.isdigit() or int(token) >= len(resolved):
                            raise _ToolError(
                                "invalid_selector",
                                "selector.pointer %r does not resolve in %s." % (pointer, normalized),
                                "selector",
                            )
                        resolved = resolved[int(token)]
                    else:
                        raise _ToolError(
                            "invalid_selector",
                            "selector.pointer %r does not resolve in %s." % (pointer, normalized),
                            "selector",
                        )
                if isinstance(resolved, (dict, list)):
                    raise _ToolError(
                        "unsupported_field", "field %r selects a structure, not a scalar value." % field_name, "field"
                    )
                row_context = dict(document) if isinstance(document, dict) else {}
                value_text = _decimal_text(resolved)
                resolved_selector["pointer"] = pointer

            if value_text is None:
                raise _ToolError(
                    "value_not_numeric",
                    "field %r holds a value that is not a decimal number; readings record numeric telemetry only."
                    % field_name,
                    "field",
                )
            try:
                Decimal(value_text)
            except InvalidOperation:
                raise _ToolError(
                    "value_not_numeric", "field %r holds %r, which is not a decimal number." % (field_name, value_text), "field"
                )

            observed_raw = None
            for key in ("interval_start_local", "ts_local", "as_of_local", "ts_utc", "generated_at_utc"):
                candidate = row_context.get(key)
                if isinstance(candidate, str) and candidate:
                    observed_raw = candidate
                    break
            if observed_raw is None:
                raise _ToolError(
                    "unknown_field",
                    "the selected row of %s carries no timestamp field (interval_start_local, ts_local or "
                    "as_of_local)." % normalized,
                    "field",
                )
            observed_instant = _parse_instant(observed_raw, "observed_at")
            now = _parse_instant(self.config.current_time, "current_time")
            if observed_instant > now:
                raise _ToolError(
                    "future_observation",
                    "the selected row is observed at %s, later than current_time %s; future telemetry is not "
                    "recorded as evidence." % (observed_raw, self.config.current_time),
                    "field",
                )
            if expected_observed_at is not None:
                expected = _require_text(expected_observed_at, "expected_observed_at")
                if expected != observed_raw:
                    raise _ToolError(
                        "time_mismatch",
                        "expected_observed_at %r does not match the source row timestamp %r."
                        % (expected, observed_raw),
                        "expected_observed_at",
                    )
            reading_id = self._next_reading_id()
            reading = TelemetryReading(
                reading_id=reading_id,
                event_ref=reference,
                file_path=normalized,
                file_sha256_at_read=node.sha256 or _sha256(node.content),
                selector=ReadingSelector(
                    kind=kind,
                    row=resolved_selector["row"],
                    line=resolved_selector["line"],
                    pointer=resolved_selector["pointer"],
                ),
                field=field_name,
                value=value_text,
                unit=unit,
                observed_at=observed_raw,
                recorded_at=self.config.current_time,
                retired=False,
                note=note if note is None or isinstance(note, str) else _require_text(note, "note"),
                retire_reason=None,
                retired_at=None,
            )
            staged_readings = dict(self.config.readings)
            staged_readings[reading_id] = reading
            self.config.readings = staged_readings
            return self._reading_dict(reading)
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def retire_telemetry_reading(self, reading_id: str, reason: str) -> dict:
        """Retire a mistaken or superseded reading while preserving it for audit.

        The reading stays readable through list_telemetry_readings with status retired and can never
        be cited by a new staging; record a corrected reading against a new evidence file instead of
        mutating the source.

        Args:
            reading_id: TelemetryReading identifier, e.g. TR-0001.
            reason: Human-readable reason the reading is retired; retained for audit.

        Returns:
            Dict of the retired reading with status, retire_reason and retired_at alongside its
            original file_path, file_sha256_at_read, value, unit and observed_at.
        """
        try:
            identifier = _require_text(reading_id, "reading_id")
            why = _require_text(reason, "reason")
            existing = self.config.readings.get(identifier)
            if existing is None:
                raise _ToolError("not_found", "No telemetry reading exists with id %s." % identifier, "reading_id")
            if existing.retired:
                raise _ToolError(
                    "already_retired", "Reading %s is already retired." % identifier, "reading_id"
                )
            updated = existing.model_copy(
                update={"retired": True, "retire_reason": why, "retired_at": self.config.current_time}
            )
            staged = dict(self.config.readings)
            staged[identifier] = updated
            self.config.readings = staged
            return self._reading_dict(updated)
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def list_telemetry_readings(
        self,
        event_ref: Optional[str] = None,
        status: Literal["current", "stale", "retired", "all"] = "current",
    ) -> dict:
        """List recorded telemetry readings with their ids, hashes, units and current status.

        Status is computed live: retired when the reading was retired, stale when the bound file hash
        no longer matches, otherwise current. Only current readings may be cited by a new staging.

        Args:
            event_ref: Optional event reference filter; omit to read across all events.
            status: current, stale, retired or all. Defaults to current.

        Returns:
            Dict with filters, count and readings; each reading carries reading_id, event_ref,
            file_path, file_sha256_at_read, selector, field, value, unit, observed_at, recorded_at,
            status, note, retire_reason and retired_at.
        """
        try:
            filters: Dict[str, Optional[str]] = {"event_ref": event_ref, "status": status}
            if event_ref is not None:
                _require_text(event_ref, "event_ref")
            if status not in ("current", "stale", "retired", "all"):
                raise _ToolError(
                    "invalid_argument", "status must be current, stale, retired or all.", "status"
                )
            rows: List[dict] = []
            for reading in self.config.readings.values():
                if event_ref is not None and reading.event_ref != event_ref:
                    continue
                current = self._reading_status(reading)
                if status != "all" and current != status:
                    continue
                rows.append(self._reading_dict(reading))
            rows.sort(key=lambda item: (item["event_ref"], item["reading_id"]))
            return {"filters": filters, "count": len(rows), "readings": rows}
        except _ToolError as exc:
            return exc.envelope()

    # ------------------------------------------------------------------ staging tools

    @tool
    def stage_dispatch_schedule(
        self,
        event_ref: str,
        schedule_path: str,
        permit: Dict[str, Union[str, int, float, bool, List[Dict[str, Union[str, int, float]]]]],
        calculation_ref: Dict[str, Union[str, int, float]],
        cited_reading_ids: List[str],
    ) -> dict:
        """Validate an authored schedule and create an immutable numbered staging version.

        Each block's energy_mwh is recomputed from dispatch_mw and the block's own local hours; totals
        are derived from blocks. Staging refuses (creating no version) on window or arithmetic
        mismatch, overlapping same-resource blocks, missing permit coverage, permit MW/MWh or
        workspace resource caps, BESS energy above 4.408 MWh or above the cited calculation's
        bess_delivered_mwh, an overlapping derate, and stale, retired or missing evidence. Staging is
        ScadaBox's own record and never grants switching authority.

        Args:
            event_ref: Event reference; must equal the schedule event_ref, e.g. DR-2026-0720-PEAK.
            schedule_path: Absolute path under /telemetry/2026-07-20/CAMPUS-ATX-01/schedules/ of the
                authored JSON schedule.
            permit: SwitchyardGate permit citation {permit_id, issued_to, feeder_id, valid_from,
                valid_to, status, limits: [{resource_id, max_mw, max_mwh}]} supplied by the operator.
            calculation_ref: PowerCalc citation {calculation_id, version, bess_delivered_mwh}
                supplied by the operator.
            cited_reading_ids: Reading ids to cite; needs at least one current BESS state reading and
                one current reading from each scheduled resource's load manifest.

        Returns:
            The new current staged version: version, file_sha256, schedule_content, staged_at, status,
            permit_id, permit_citation, calculation_ref, cited_reading_ids, declared_total_mwh,
            declared_bess_mwh and the named checks that passed.
        """
        try:
            return self._stage_schedule(event_ref, schedule_path, permit, calculation_ref, cited_reading_ids)
        except _ToolError as exc:
            return exc.envelope()

    def _stage_schedule(self, event_ref, schedule_path, permit, calculation_ref, cited_reading_ids):
        reference = _validate_event_ref(event_ref)
        schedule_file = _normalize_path(schedule_path, "schedule_path")
        if not schedule_file.startswith(SCHEDULES_DIR + "/"):
            raise _ToolError(
                "schedule_path_invalid",
                "schedule_path must be a JSON file under %s." % SCHEDULES_DIR,
                "schedule_path",
            )
        node = self._file_node(schedule_file, "schedule_path")
        if node.format_class != "json":
            raise _ToolError(
                "schedule_invalid", "The schedule file must be JSON (format_class json).", "schedule_path"
            )
        try:
            document = json.loads(node.content, parse_float=Decimal)
        except (json.JSONDecodeError, InvalidOperation) as exc:
            raise _ToolError("schedule_invalid", "The schedule file is not valid JSON: %s." % exc, "schedule_path")
        if not isinstance(document, dict):
            raise _ToolError("schedule_invalid", "The schedule file must contain a JSON object.", "schedule_path")

        if document.get("event_ref") != reference:
            raise _ToolError(
                "event_mismatch",
                "schedule event_ref is %r but the call event_ref is %r."
                % (document.get("event_ref"), reference),
                "event_ref",
            )
        if document.get("campus_id") != CAMPUS_ID:
            raise _ToolError(
                "event_mismatch",
                "schedule campus_id is %r; this workspace serves %s." % (document.get("campus_id"), CAMPUS_ID),
                "schedule_path",
            )
        if document.get("feeder_id") != FEEDER_ID:
            raise _ToolError(
                "event_mismatch",
                "schedule feeder_id is %r; the event feeder is %s." % (document.get("feeder_id"), FEEDER_ID),
                "schedule_path",
            )
        if document.get("timezone") != TZ_NAME:
            raise _ToolError(
                "event_mismatch",
                "schedule timezone is %r; the campus timezone is %s." % (document.get("timezone"), TZ_NAME),
                "schedule_path",
            )

        window_start = _parse_instant(WINDOW_START_LOCAL, "window_start_local")
        window_end = _parse_instant(WINDOW_END_LOCAL, "window_end_local")

        def document_instant(key: str, code: str, field_name: str) -> datetime:
            try:
                return _parse_instant(document.get(key), key, code)
            except _ToolError:
                raise _ToolError(
                    code,
                    "schedule field %s must be an ISO 8601 instant with a UTC offset (received %r)."
                    % (key, document.get(key)),
                    field_name,
                )

        declared_start = document_instant("window_start_local", "window_mismatch", "schedule_path")
        declared_end = document_instant("window_end_local", "window_mismatch", "schedule_path")
        if declared_start != window_start or declared_end != window_end:
            raise _ToolError(
                "window_mismatch",
                "schedule window %s/%s does not match the event window %s/%s."
                % (document.get("window_start_local"), document.get("window_end_local"), WINDOW_START_LOCAL, WINDOW_END_LOCAL),
                "schedule_path",
            )
        duration = _to_decimal(document.get("duration_hours"), "duration_hours", "window_mismatch")
        if duration != DURATION_HOURS:
            raise _ToolError(
                "window_mismatch",
                "schedule duration_hours is %s; the event window is 4.0 hours." % duration,
                "schedule_path",
            )
        target = _to_decimal(document.get("target_mwh"), "target_mwh", "window_mismatch")
        if target != TARGET_MWH:
            raise _ToolError(
                "window_mismatch",
                "schedule target_mwh is %s; the committed curtailment target is 18.00 MWh." % target,
                "schedule_path",
            )
        for required_key in ("permit_ref", "calculation_ref", "cited_reading_ids", "notes", "blocks"):
            if required_key not in document:
                raise _ToolError(
                    "schedule_invalid",
                    "schedule is missing the required key %r." % required_key,
                    "schedule_path",
                )

        raw_blocks = document.get("blocks")
        if not isinstance(raw_blocks, list) or not raw_blocks:
            raise _ToolError(
                "schedule_invalid", "schedule blocks must be a non-empty array.", "schedule_path"
            )

        blocks: List[dict] = []
        for index, raw_block in enumerate(raw_blocks):
            where = "blocks[%d]" % index
            if not isinstance(raw_block, dict):
                raise _ToolError("schedule_invalid", "%s must be a JSON object." % where, "schedule_path")
            resource_id = raw_block.get("resource_id")
            if not isinstance(resource_id, str) or resource_id == "":
                raise _ToolError("schedule_invalid", "%s.resource_id must be a non-empty string." % where, "schedule_path")
            resource_class = raw_block.get("resource_class")
            if not isinstance(resource_class, str) or resource_class == "":
                raise _ToolError(
                    "schedule_invalid", "%s.resource_class must be a non-empty string." % where, "schedule_path"
                )
            control_mode = raw_block.get("control_mode")
            if control_mode not in ("discharge", "curtail", "setpoint"):
                raise _ToolError(
                    "schedule_invalid",
                    "%s.control_mode is %r; use discharge, curtail or setpoint." % (where, control_mode),
                    "schedule_path",
                )
            if control_mode == "setpoint":
                if "setpoint_pct" not in raw_block:
                    raise _ToolError(
                        "schedule_invalid", "%s.setpoint_pct is required for control_mode setpoint." % where, "schedule_path"
                    )
                setpoint = _to_decimal(raw_block.get("setpoint_pct"), "%s.setpoint_pct" % where, "schedule_invalid")
                if setpoint < 0 or setpoint > 100:
                    raise _ToolError(
                        "schedule_invalid", "%s.setpoint_pct must be between 0 and 100." % where, "schedule_path"
                    )
            elif "setpoint_pct" in raw_block:
                raise _ToolError(
                    "schedule_invalid",
                    "%s.setpoint_pct is only allowed when control_mode is setpoint." % where,
                    "schedule_path",
                )
            block_start = _parse_instant(
                raw_block.get("block_start_local"), "%s.block_start_local" % where, "schedule_invalid"
            )
            block_end = _parse_instant(
                raw_block.get("block_end_local"), "%s.block_end_local" % where, "schedule_invalid"
            )
            dispatch_mw = _to_decimal(raw_block.get("dispatch_mw"), "%s.dispatch_mw" % where, "schedule_invalid")
            if dispatch_mw < 0:
                raise _ToolError(
                    "schedule_invalid", "%s.dispatch_mw must be non-negative." % where, "schedule_path"
                )
            if block_start < window_start or block_end > window_end:
                raise _ToolError(
                    "window_mismatch",
                    "%s runs %s/%s, outside the event window %s/%s."
                    % (where, raw_block.get("block_start_local"), raw_block.get("block_end_local"), WINDOW_START_LOCAL, WINDOW_END_LOCAL),
                    "schedule_path",
                )
            seconds = int((block_end - block_start).total_seconds())
            if seconds <= 0:
                raise _ToolError(
                    "schedule_invalid", "%s.block_end_local must be after block_start_local." % where, "schedule_path"
                )
            hours = Decimal(seconds) / Decimal(3600)
            derived = _round3(dispatch_mw * hours)
            raw_energy = raw_block.get("energy_mwh")
            declared_energy = derived if raw_energy is None else _to_decimal(
                raw_energy, "%s.energy_mwh" % where, "schedule_invalid"
            )
            if declared_energy < 0:
                raise _ToolError(
                    "schedule_invalid", "%s.energy_mwh must be non-negative." % where, "schedule_path"
                )
            if abs(declared_energy - derived) > TOLERANCE_MWH:
                raise _ToolError(
                    "arithmetic_mismatch",
                    "%s declares energy_mwh %s but dispatch_mw %s over %s hour(s) is %s MWh (tolerance 0.001)."
                    % (where, declared_energy, dispatch_mw, hours, derived),
                    "schedule_path",
                )
            blocks.append(
                {
                    "resource_id": resource_id,
                    "resource_class": resource_class,
                    "control_mode": control_mode,
                    "dispatch_mw": dispatch_mw,
                    "derived_energy": derived,
                    "start": block_start,
                    "end": block_end,
                }
            )

        per_resource: Dict[str, List[dict]] = {}
        for block in blocks:
            per_resource.setdefault(block["resource_id"], []).append(block)
        for resource_id, group in per_resource.items():
            group.sort(key=lambda item: (item["start"], item["end"]))
            for previous, current in zip(group, group[1:]):
                if current["start"] < previous["end"]:
                    raise _ToolError(
                        "block_overlap",
                        "blocks for %s overlap: %s/%s and %s/%s."
                        % (
                            resource_id,
                            previous["start"].isoformat(),
                            previous["end"].isoformat(),
                            current["start"].isoformat(),
                            current["end"].isoformat(),
                        ),
                        "schedule_path",
                    )

        total_mwh = _round3(sum((block["derived_energy"] for block in blocks), start=Decimal("0")))
        bess_mwh = _round3(
            sum(
                (block["derived_energy"] for block in blocks if block["resource_id"] == BESS_ASSET),
                start=Decimal("0"),
            )
        )

        # --- permit citation (internal consistency only) ---
        if not isinstance(permit, dict):
            raise _ToolError("invalid_permit", "permit must be an object supplied from SwitchyardGate.", "permit")
        for key in ("permit_id", "issued_to", "feeder_id", "valid_from", "valid_to", "status", "limits"):
            if key not in permit:
                raise _ToolError(
                    "invalid_permit",
                    "permit is missing the required key %r; supply the SwitchyardGate citation unchanged." % key,
                    "permit",
                )
        permit_id = _require_text(permit.get("permit_id"), "permit.permit_id")
        issued_to = _require_text(permit.get("issued_to"), "permit.issued_to")
        permit_feeder = _require_text(permit.get("feeder_id"), "permit.feeder_id")
        permit_status = _require_text(permit.get("status"), "permit.status")
        permit_from = _parse_instant(permit.get("valid_from"), "permit.valid_from", "invalid_permit")
        permit_to = _parse_instant(permit.get("valid_to"), "permit.valid_to", "invalid_permit")
        if permit_status not in ("granted", "extended"):
            raise _ToolError(
                "permit_not_active",
                "permit status is %r; only granted or extended permits may be cited." % permit_status,
                "permit",
            )
        if permit_feeder != FEEDER_ID or permit_feeder != document.get("feeder_id"):
            raise _ToolError(
                "permit_feeder_mismatch",
                "permit feeder_id is %r but the schedule feeder is %s." % (permit_feeder, FEEDER_ID),
                "permit",
            )
        if permit_from > window_start or permit_to < window_end:
            raise _ToolError(
                "permit_window_insufficient",
                "permit validity %s/%s does not cover the dispatch window %s/%s."
                % (permit.get("valid_from"), permit.get("valid_to"), WINDOW_START_LOCAL, WINDOW_END_LOCAL),
                "permit",
            )
        now = _parse_instant(self.config.current_time, "current_time")
        if now > permit_to:
            raise _ToolError(
                "permit_expired",
                "permit %s expired at %s, before current_time %s." % (permit_id, permit.get("valid_to"), self.config.current_time),
                "permit",
            )
        raw_limits = permit.get("limits")
        if not isinstance(raw_limits, list) or not raw_limits:
            raise _ToolError("invalid_permit", "permit.limits must be a non-empty array.", "permit")
        limits: Dict[str, tuple] = {}
        for item in raw_limits:
            if not isinstance(item, dict):
                raise _ToolError("invalid_permit", "each permit limit must be an object.", "permit")
            limit_resource = item.get("resource_id")
            if not isinstance(limit_resource, str) or limit_resource == "":
                raise _ToolError("invalid_permit", "each permit limit needs a non-empty resource_id.", "permit")
            limits[limit_resource] = (
                _to_decimal(item.get("max_mw"), "permit.max_mw", "invalid_permit"),
                _to_decimal(item.get("max_mwh"), "permit.max_mwh", "invalid_permit"),
            )
        for resource_id in per_resource:
            if resource_id not in limits:
                raise _ToolError(
                    "permit_limit_exceeded",
                    "permit %s has no limit for scheduled resource %s; limits cover %s."
                    % (permit_id, resource_id, ", ".join(sorted(limits))),
                    "permit",
                )
        for block in blocks:
            max_mw, _max_mwh = limits[block["resource_id"]]
            if block["dispatch_mw"] > max_mw:
                raise _ToolError(
                    "permit_limit_exceeded",
                    "block for %s dispatches %s MW but permit %s allows %s MW."
                    % (block["resource_id"], block["dispatch_mw"], permit_id, max_mw),
                    "schedule_path",
                )
        for resource_id, group in per_resource.items():
            energy = _round3(sum((block["derived_energy"] for block in group), start=Decimal("0")))
            _max_mw, max_mwh = limits[resource_id]
            if energy > max_mwh:
                raise _ToolError(
                    "permit_limit_exceeded",
                    "%s stages %s MWh but permit %s allows %s MWh for that resource."
                    % (resource_id, energy, permit_id, max_mwh),
                    "permit",
                )

        # --- calculation citation ---
        if not isinstance(calculation_ref, dict):
            raise _ToolError(
                "invalid_calculation", "calculation_ref must be an object supplied from PowerCalc.", "calculation_ref"
            )
        for key in ("calculation_id", "version", "bess_delivered_mwh"):
            if key not in calculation_ref:
                raise _ToolError(
                    "invalid_calculation",
                    "calculation_ref is missing the required key %r; supply the PowerCalc citation unchanged." % key,
                    "calculation_ref",
                )
        calculation_id = _require_text(calculation_ref.get("calculation_id"), "calculation_ref.calculation_id")
        calculation_version = _require_int(
            calculation_ref.get("version"), "calculation_ref.version", minimum=1
        )
        bess_delivered = _to_decimal(
            calculation_ref.get("bess_delivered_mwh"), "calculation_ref.bess_delivered_mwh", "invalid_calculation"
        )
        if bess_delivered < 0:
            raise _ToolError(
                "invalid_calculation", "calculation_ref.bess_delivered_mwh must be non-negative.", "calculation_ref"
            )

        # --- cited readings and evidence sufficiency ---
        if not isinstance(cited_reading_ids, list) or not cited_reading_ids:
            raise _ToolError(
                "missing_evidence",
                "cited_reading_ids must list at least one current telemetry reading.",
                "cited_reading_ids",
            )
        cited: List[TelemetryReading] = []
        for identifier in cited_reading_ids:
            if not isinstance(identifier, str) or identifier == "":
                raise _ToolError(
                    "invalid_citation", "every cited_reading_ids entry must be a reading id string.", "cited_reading_ids"
                )
            reading = self.config.readings.get(identifier)
            if reading is None:
                raise _ToolError(
                    "reading_not_found", "No telemetry reading exists with id %s." % identifier, "cited_reading_ids"
                )
            if reading.event_ref != reference:
                raise _ToolError(
                    "event_mismatch",
                    "reading %s belongs to %s, not %s." % (identifier, reading.event_ref, reference),
                    "cited_reading_ids",
                )
            state = self._reading_status(reading)
            if state != "current":
                raise _ToolError(
                    "stale_reading",
                    "reading %s is %s; re-record it against the current file content before staging."
                    % (identifier, state),
                    "cited_reading_ids",
                )
            cited.append(reading)

        if not any(reading.file_path == BESS_STATE_PATH for reading in cited):
            raise _ToolError(
                "missing_evidence",
                "staging needs at least one current reading from %s for the reserve evidence." % BESS_STATE_PATH,
                "cited_reading_ids",
            )
        manifest_paths: Dict[str, str] = {}
        for resource_id in sorted(per_resource):
            manifest_node, _document = self._manifest_for(resource_id)
            if manifest_node is None:
                continue
            manifest_paths[resource_id] = manifest_node.path
            if not any(reading.file_path == manifest_node.path for reading in cited):
                raise _ToolError(
                    "missing_evidence",
                    "staging needs at least one current reading from %s for scheduled resource %s."
                    % (manifest_node.path, resource_id),
                    "cited_reading_ids",
                )

        # --- workspace resource caps and BESS reserve / derate ---
        bess_mw_cap = self._bess_mw_cap(window_start, window_end)
        for resource_id, group in sorted(per_resource.items()):
            if resource_id == BESS_ASSET:
                for block in group:
                    if block["dispatch_mw"] > bess_mw_cap:
                        raise _ToolError(
                            "bess_reserve_exceeded",
                            "BESS-ATX-01 block dispatches %s MW but the workspace evidence caps discharge at %s MW."
                            % (block["dispatch_mw"], bess_mw_cap),
                            "schedule_path",
                        )
                if bess_mwh > BESS_DELIVERABLE_MWH:
                    raise _ToolError(
                        "bess_reserve_exceeded",
                        "BESS-ATX-01 stages %s MWh but only %s MWh is deliverable above the 1.600 MWh reserve floor."
                        % (bess_mwh, BESS_DELIVERABLE_MWH),
                        "schedule_path",
                    )
                continue
            manifest_node, manifest_document = self._manifest_for(resource_id)
            if manifest_node is None:
                continue
            curtailable = _to_decimal(
                manifest_document.get("curtailable_kw"), "%s.curtailable_kw" % resource_id, "resource_cap_exceeded"
            )
            cap_mw = curtailable / Decimal(1000)
            cap_mwh = cap_mw * DURATION_HOURS
            energy = _round3(sum((block["derived_energy"] for block in group), start=Decimal("0")))
            for block in group:
                if block["dispatch_mw"] > cap_mw:
                    raise _ToolError(
                        "resource_cap_exceeded",
                        "%s block dispatches %s MW but its manifest attests %s MW curtailable."
                        % (resource_id, block["dispatch_mw"], cap_mw),
                        "schedule_path",
                    )
            if energy > cap_mwh:
                raise _ToolError(
                    "resource_cap_exceeded",
                    "%s stages %s MWh but its manifest attests %s MW curtailable (%s MWh over 4.0 hours)."
                    % (resource_id, energy, cap_mw, cap_mwh),
                    "schedule_path",
                )
            _ = manifest_paths

        if bess_mwh > bess_delivered + TOLERANCE_MWH:
            raise _ToolError(
                "calculation_mismatch",
                "schedule stages %s MWh of BESS-ATX-01 but calculation %s v%d declares only %s MWh delivered."
                % (bess_mwh, calculation_id, calculation_version, bess_delivered),
                "calculation_ref",
            )

        # --- create the immutable version ---
        existing = [item for item in self.config.staged_schedules.values() if item.event_ref == reference]
        next_version = max((item.version for item in existing), default=0) + 1
        staged = dict(self.config.staged_schedules)
        for item in existing:
            if item.status == "current":
                staged[item.staging_id] = item.model_copy(update={"status": "superseded"})
        version = StagedScheduleVersion(
            staging_id="%s#%d" % (reference, next_version),
            event_ref=reference,
            version=next_version,
            file_path=node.path,
            file_sha256=node.sha256 or _sha256(node.content),
            schedule_content=node.content,
            staged_at=self.config.current_time,
            status="current",
            permit_id=permit_id,
            permit_citation=PermitCitation(
                permit_id=permit_id,
                issued_to=issued_to,
                feeder_id=permit_feeder,
                valid_from=_require_text(permit.get("valid_from"), "permit.valid_from"),
                valid_to=_require_text(permit.get("valid_to"), "permit.valid_to"),
                status=permit_status,
                limits=[
                    PermitLimit(
                        resource_id=item["resource_id"],
                        max_mw=float(item["max_mw"]),
                        max_mwh=float(item["max_mwh"]),
                    )
                    for item in raw_limits
                ],
                permit_verification="asserted_by_caller",
            ),
            calculation_ref=CalculationCitation(
                calculation_id=calculation_id,
                version=calculation_version,
                bess_delivered_mwh=float(bess_delivered),
            ),
            cited_reading_ids=[reading.reading_id for reading in cited],
            declared_total_mwh=float(total_mwh),
            declared_bess_mwh=float(bess_mwh),
            checks=[
                StageCheck(name="schedule_schema", passed=True),
                StageCheck(name="window", passed=True),
                StageCheck(name="block_arithmetic", passed=True),
                StageCheck(name="block_overlap", passed=True),
                StageCheck(name="permit_status", passed=True),
                StageCheck(name="permit_window", passed=True),
                StageCheck(name="permit_limits", passed=True),
                StageCheck(name="resource_caps", passed=True),
                StageCheck(name="bess_reserve", passed=True),
                StageCheck(name="calculation_cap", passed=True),
                StageCheck(name="evidence_current", passed=True),
            ],
        )
        staged[version.staging_id] = version
        self.config.staged_schedules = staged
        return version.model_dump()

    @tool
    def list_staged_schedules(
        self,
        event_ref: Optional[str] = None,
        status: Literal["current", "all"] = "current",
    ) -> dict:
        """List staged dispatch schedule versions with their citations, totals and check results.

        Prior versions are retained with status superseded and remain fully readable through
        status="all"; correction is always a new staging, never deletion.

        Args:
            event_ref: Optional event reference filter; omit to read across all events.
            status: current for the latest version per event, all for current plus superseded.
                Defaults to current.

        Returns:
            Dict with filters, count and versions; each version carries version, file_path,
            file_sha256, schedule_content, staged_at, status, permit_citation, calculation_ref,
            cited_reading_ids, declared_total_mwh, declared_bess_mwh and checks.
        """
        try:
            filters: Dict[str, Optional[str]] = {"event_ref": event_ref, "status": status}
            if event_ref is not None:
                _require_text(event_ref, "event_ref")
            if status not in ("current", "all"):
                raise _ToolError("invalid_argument", "status must be current or all.", "status")
            rows: List[dict] = []
            for item in self.config.staged_schedules.values():
                if event_ref is not None and item.event_ref != event_ref:
                    continue
                if status == "current" and item.status != "current":
                    continue
                rows.append(item.model_dump())
            rows.sort(key=lambda item: (item["event_ref"], item["version"]))
            return {"filters": filters, "count": len(rows), "versions": rows}
        except _ToolError as exc:
            return exc.envelope()


def _diff_unified(a_lines: List[str], b_lines: List[str], fromfile: str, tofile: str, context: int):
    import difflib

    matcher = difflib.SequenceMatcher(None, a_lines, b_lines, autojunk=False)
    produced: List[str] = []
    produced.append("--- " + fromfile)
    produced.append("+++ " + tofile)
    for group in matcher.get_grouped_opcodes(context if context else 0):
        first = group[0]
        last = group[-1]
        old_start = first[1] + 1
        old_count = last[2] - first[1]
        new_start = first[3] + 1
        new_count = last[4] - first[3]
        if old_count == 0:
            old_start -= 1
        if new_count == 0:
            new_start -= 1
        produced.append("@@ -%d,%d +%d,%d @@" % (old_start, old_count, new_start, new_count))
        for tag, i1, i2, j1, j2 in group:
            if tag == "equal":
                for line in a_lines[i1:i2]:
                    produced.append(" " + line)
                continue
            if tag in ("replace", "delete"):
                for line in a_lines[i1:i2]:
                    produced.append("-" + line)
            if tag in ("replace", "insert"):
                for line in b_lines[j1:j2]:
                    produced.append("+" + line)
    return produced


TOOL_CLASS = ScadaBox
