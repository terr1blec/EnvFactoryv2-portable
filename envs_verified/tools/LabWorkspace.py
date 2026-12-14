from __future__ import annotations

import difflib
import fnmatch
import json
import re
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool


ROOT = "/diagnostics/2026-07-20/PAT-2026-0418"
CANONICAL_FEED = ROOT + "/feeds/specimens.jsonl"
QUALITY_NOTES = ROOT + "/quality/specimen_quality_notes.md"
RAW_DIR = ROOT + "/raw"
FEEDS_DIR = ROOT + "/feeds"
QUALITY_DIR = ROOT + "/quality"
RECONCILED_DIR = ROOT + "/reconciled"

MAX_CONTENT_BYTES = 524288
MAX_READ_LINES = 200
MAX_COMMAND_LINES = 500
REQUIRED_LOINC = ("2160-0", "2823-3")
QUALITY_CODES = ("HEM", "ICT", "LIP", "CLA")
SEVERITIES = ("mild", "moderate", "severe")
EXCLUSION_REASONS = (
    "HEMOLYSIS_INTERFERENCE",
    "CLOTTED_SPECIMEN",
    "INSUFFICIENT_VOLUME",
    "WRONG_CONTAINER",
    "DUPLICATE_DRAW",
)
REASON_QUALITY_CODE = {"HEMOLYSIS_INTERFERENCE": "HEM", "CLOTTED_SPECIMEN": "CLA"}


class Refusal(Exception):
    """A controlled refusal carrying the workspace error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        self.code = code
        self.message = message
        self.field = field
        super().__init__(message)

    def payload(self) -> Dict[str, Any]:
        error: Dict[str, Any] = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"error": error, "success": False}


def _as_bool(value: Any, field: str) -> bool:
    if not isinstance(value, bool):
        raise Refusal("invalid_argument", f"{field} must be a boolean", field)
    return value


def _as_int(value: Any, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise Refusal("invalid_argument", f"{field} must be an integer", field)
    if minimum is not None and value < minimum:
        raise Refusal("invalid_argument", f"{field} must be >= {minimum}", field)
    return value


def _split_lines(content: str) -> List[str]:
    if content == "":
        return []
    lines = content.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def _instant(text: str, field: str) -> datetime:
    if not isinstance(text, str):
        raise Refusal("invalid_timestamp", f"{field} must be an ISO-8601 instant string", field)
    raw = text.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        raise Refusal("invalid_timestamp", f"{field} value {text!r} is not an ISO-8601 instant", field)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _bre_to_python(pattern: str) -> str:
    """Translate the basic-regular-expression subset used by grep into Python syntax.

    In a basic regular expression the escaped forms \\| \\( \\) \\{ \\} are the operators and
    the bare forms are literals, which is the opposite of Python's syntax.
    """

    out: List[str] = []
    index = 0
    length = len(pattern)
    while index < length:
        char = pattern[index]
        if char == "\\" and index + 1 < length:
            following = pattern[index + 1]
            if following in "|(){}":
                out.append(following)
            else:
                out.append("\\" + following)
            index += 2
            continue
        if char in "|(){}":
            out.append("\\" + char)
            index += 1
            continue
        out.append(char)
        index += 1
    return "".join(out)


def _has_shell_metacharacter(argument: str) -> bool:
    if "`" in argument or "$(" in argument:
        return True
    for position, char in enumerate(argument):
        if char in "|<>;&":
            escaped = position > 0 and argument[position - 1] == "\\"
            if not escaped:
                return True
    return False


def _leading_decimal(text: str) -> Decimal:
    match = re.match(r"\s*[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?", text)
    if not match:
        return Decimal(0)
    return Decimal(match.group(0).strip())


def _collect_field(value: Any, parts: List[str]) -> List[Any]:
    if not parts:
        return [value]
    if isinstance(value, dict):
        head = parts[0]
        if head not in value:
            return []
        return _collect_field(value[head], parts[1:])
    if isinstance(value, list):
        collected: List[Any] = []
        for item in value:
            collected.extend(_collect_field(item, parts))
        return collected
    return []


def _jsonl_scalar_key(value: Any) -> str:
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"))
    except (TypeError, ValueError):
        return str(value)


def _csv_document(
    specimen_id: str,
    collected_at: str,
    received_at: str,
    resulted_at: str,
    quality_code: str,
    rows: List[Tuple[str, str, str, str, str, str, str]],
) -> str:
    header = (
        "specimen_id,patient_id,panel,collected_at,received_at,resulted_at,"
        "analyte,loinc_code,value,unit,reference_low,reference_high,interpretation,quality_code"
    )
    lines = [header]
    for analyte, loinc_code, value, unit, low, high, interpretation in rows:
        lines.append(
            ",".join(
                [
                    specimen_id,
                    "PAT-2026-0418",
                    "CHEMISTRY",
                    collected_at,
                    received_at,
                    resulted_at,
                    analyte,
                    loinc_code,
                    value,
                    unit,
                    low,
                    high,
                    interpretation,
                    quality_code,
                ]
            )
        )
    return "\n".join(lines) + "\n"


_RAW_A_CONTENT = _csv_document(
    "SPEC-2026-0720-A",
    "2026-07-20T14:38:00Z",
    "2026-07-20T14:55:00Z",
    "2026-07-20T15:42:00Z",
    "HEM",
    [
        ("Creatinine", "2160-0", "2.10", "mg/dL", "0.50", "1.10", "H"),
        ("Potassium", "2823-3", "5.1", "meq/L", "3.5", "5.0", "H"),
        ("Sodium", "2951-2", "138", "meq/L", "135", "145", "N"),
        ("Urea nitrogen", "3094-0", "28", "mg/dL", "7", "20", "H"),
        ("Carbon dioxide total", "2028-9", "22", "meq/L", "22", "29", "N"),
        ("Calcium", "17861-6", "9.2", "mg/dL", "8.6", "10.2", "N"),
    ],
)

_RAW_B_CONTENT = _csv_document(
    "SPEC-2026-0720-B",
    "2026-07-20T15:06:00Z",
    "2026-07-20T15:14:00Z",
    "2026-07-20T15:55:00Z",
    "",
    [
        ("Creatinine", "2160-0", "1.95", "mg/dL", "0.50", "1.10", "H"),
        ("Potassium", "2823-3", "4.7", "meq/L", "3.5", "5.0", "N"),
        ("Sodium", "2951-2", "139", "meq/L", "135", "145", "N"),
        ("Urea nitrogen", "3094-0", "26", "mg/dL", "7", "20", "H"),
        ("Carbon dioxide total", "2028-9", "23", "meq/L", "22", "29", "N"),
        ("Calcium", "17861-6", "9.4", "mg/dL", "8.6", "10.2", "N"),
    ],
)

_FEED_LINE_A = (
    '{"specimen_id":"SPEC-2026-0720-A","patient_id":"PAT-2026-0418","panel":"CHEMISTRY",'
    '"collected_at":"2026-07-20T14:38:00Z","received_at":"2026-07-20T14:55:00Z",'
    '"resulted_at":"2026-07-20T15:42:00Z","specimen_type":"serum","result_status":"final",'
    '"quality_findings":[{"code":"HEM","severity":"mild","comment":"index hemolysis"}],'
    '"results":['
    '{"loinc_code":"2160-0","analyte":"Creatinine","value":2.10,"unit":"mg/dL",'
    '"reference_range":{"low":0.50,"high":1.10},"interpretation":"H","value_qualifier":null},'
    '{"loinc_code":"2823-3","analyte":"Potassium","value":5.1,"unit":"meq/L",'
    '"reference_range":{"low":3.5,"high":5.0},"interpretation":"H","value_qualifier":null},'
    '{"loinc_code":"2951-2","analyte":"Sodium","value":138,"unit":"meq/L",'
    '"reference_range":{"low":135,"high":145},"interpretation":"N","value_qualifier":null},'
    '{"loinc_code":"3094-0","analyte":"Urea nitrogen","value":28,"unit":"mg/dL",'
    '"reference_range":{"low":7,"high":20},"interpretation":"H","value_qualifier":null},'
    '{"loinc_code":"2028-9","analyte":"Carbon dioxide, total","value":22,"unit":"meq/L",'
    '"reference_range":{"low":22,"high":29},"interpretation":"N","value_qualifier":null},'
    '{"loinc_code":"17861-6","analyte":"Calcium","value":9.2,"unit":"mg/dL",'
    '"reference_range":{"low":8.6,"high":10.2},"interpretation":"N","value_qualifier":null}'
    "]}"
)

_FEED_LINE_B = (
    '{"specimen_id":"SPEC-2026-0720-B","patient_id":"PAT-2026-0418","panel":"CHEMISTRY",'
    '"collected_at":"2026-07-20T15:06:00Z","received_at":"2026-07-20T15:14:00Z",'
    '"resulted_at":"2026-07-20T15:55:00Z","specimen_type":"serum","result_status":"final",'
    '"quality_findings":[],'
    '"results":['
    '{"loinc_code":"2160-0","analyte":"Creatinine","value":1.95,"unit":"mg/dL",'
    '"reference_range":{"low":0.50,"high":1.10},"interpretation":"H","value_qualifier":null},'
    '{"loinc_code":"2823-3","analyte":"Potassium","value":4.7,"unit":"meq/L",'
    '"reference_range":{"low":3.5,"high":5.0},"interpretation":"N","value_qualifier":null},'
    '{"loinc_code":"2951-2","analyte":"Sodium","value":139,"unit":"meq/L",'
    '"reference_range":{"low":135,"high":145},"interpretation":"N","value_qualifier":null},'
    '{"loinc_code":"3094-0","analyte":"Urea nitrogen","value":26,"unit":"mg/dL",'
    '"reference_range":{"low":7,"high":20},"interpretation":"H","value_qualifier":null},'
    '{"loinc_code":"2028-9","analyte":"Carbon dioxide, total","value":23,"unit":"meq/L",'
    '"reference_range":{"low":22,"high":29},"interpretation":"N","value_qualifier":null},'
    '{"loinc_code":"17861-6","analyte":"Calcium","value":9.4,"unit":"mg/dL",'
    '"reference_range":{"low":8.6,"high":10.2},"interpretation":"N","value_qualifier":null}'
    "]}"
)

_FEED_CONTENT = _FEED_LINE_A + "\n" + _FEED_LINE_B + "\n"

_QUALITY_NOTES_CONTENT = (
    "# Specimen quality notes — PAT-2026-0418 — 2026-07-20\n"
    "\n"
    "- specimen_id=SPEC-2026-0720-A | quality_code=HEM | severity=mild | "
    "comment=potassium and creatinine not reportable from this draw | "
    "recorded_at=2026-07-20T15:58:00Z\n"
    "- specimen_id=SPEC-2026-0720-B | quality_code=none | severity=none | "
    "comment=non-hemolysed repeat draw; suitable for reporting | "
    "recorded_at=2026-07-20T15:58:00Z\n"
    "- delta_check=PAT-2026-0418 | comment=serum creatinine 2.10 mg/dL (SPEC-2026-0720-A) and "
    "1.95 mg/dL (SPEC-2026-0720-B) against the prior baseline 1.32 mg/dL on 2026-04-10; the "
    "baseline is history only and never the current clearance input | "
    "recorded_at=2026-07-20T15:58:00Z\n"
)


class FileRevision(BaseModel):
    version: int = Field(ge=1, description="Revision number, starting at 1.")
    content: str = Field(default="", description="Full UTF-8 text of this revision.")
    modified_at: str = Field(default="", description="UTC instant this revision was written.")


class WorkspaceFile(BaseModel):
    path: str = Field(description="Absolute POSIX path under the workspace root.")
    kind: Literal["dir", "file"] = Field(description="Directory or regular file node.")
    content: str = Field(default="", description="UTF-8 text with newline line endings; empty for directories.")
    size_bytes: int = Field(default=0, ge=0, description="UTF-8 byte length of content.")
    modified_at: str = Field(description="UTC instant of the latest successful change.")
    version: int = Field(default=1, ge=1, description="Latest retained revision number.")
    mutable: bool = Field(default=False, description="True only for corrective notes and reconciled outputs.")
    immutability_class: Literal[
        "analyzer_evidence", "feed_evidence", "corrective_note", "reconciled_output", "directory"
    ] = Field(description="Evidence class controlling which tools may alter the node.")
    revisions: List[FileRevision] = Field(default_factory=list, description="Retained revisions, oldest first.")


class ReferenceRange(BaseModel):
    low: float = Field(description="Reference range lower bound in the result unit.")
    high: float = Field(description="Reference range upper bound in the result unit.")


class AnalyteResult(BaseModel):
    loinc_code: str = Field(description="LOINC analyte code, e.g. 2160-0 creatinine.")
    analyte: str = Field(description="Analyte display name.")
    value: float = Field(description="Numeric result value exactly as the analyzer reported it.")
    unit: str = Field(description="UCUM unit string, echoed unchanged.")
    reference_range: ReferenceRange = Field(description="Reference range in the same unit as value.")
    interpretation: Literal["N", "H", "L", "HH", "LL"] = Field(description="HL7 v3 interpretation flag.")
    value_qualifier: Optional[str] = Field(default=None, description="Null for numeric values; interference stays on the specimen.")


class SpecimenQualityFinding(BaseModel):
    code: Literal["HEM", "ICT", "LIP", "CLA"] = Field(description="HL7 v2 Table 0497 specimen quality code.")
    severity: Literal["mild", "moderate", "severe"] = Field(description="Severity of the quality finding.")
    comment: str = Field(default="", description="Analyzer commentary for the finding.")


class SpecimenRecord(BaseModel):
    specimen_id: str = Field(description="Specimen identifier from the structured feed.")
    patient_id: str = Field(description="Patient the specimen belongs to.")
    panel: str = Field(description="Panel name, e.g. CHEMISTRY.")
    collected_at: str = Field(description="UTC collection instant.")
    received_at: str = Field(description="UTC laboratory receipt instant.")
    resulted_at: str = Field(description="UTC result release instant.")
    specimen_type: str = Field(description="Specimen type, e.g. serum.")
    result_status: Literal[
        "registered",
        "preliminary",
        "final",
        "amended",
        "corrected",
        "cancelled",
        "entered-in-error",
        "unknown",
    ] = Field(description="FHIR R4 Observation.status value.")
    quality_findings: List[SpecimenQualityFinding] = Field(
        default_factory=list, description="Quality findings recorded by the analyzer."
    )
    results: List[AnalyteResult] = Field(default_factory=list, description="Ordered analyte result rows.")
    analyte_count: int = Field(default=0, ge=0, description="Derived count of result rows.")
    source_file: str = Field(default="", description="Feed file the record was read from.")


class SpecimenQualityNote(BaseModel):
    specimen_id: str = Field(description="Specimen the note line describes.")
    quality_code: Optional[Literal["HEM", "ICT", "LIP", "CLA"]] = Field(
        default=None, description="Quality code recorded on the note line, null for a clean specimen."
    )
    severity: Optional[Literal["mild", "moderate", "severe"]] = Field(
        default=None, description="Severity recorded on the note line."
    )
    comment: str = Field(default="", description="Human-readable quality commentary.")
    recorded_at: str = Field(default="", description="UTC instant the note line was recorded.")
    source_path: str = Field(default="", description="Quality note file the line was read from.")


class ExcludedSpecimen(BaseModel):
    specimen_id: str = Field(description="Specimen excluded from the reconciled panel.")
    reason_code: Literal[
        "HEMOLYSIS_INTERFERENCE",
        "CLOTTED_SPECIMEN",
        "INSUFFICIENT_VOLUME",
        "WRONG_CONTAINER",
        "DUPLICATE_DRAW",
    ] = Field(description="Closed exclusion reason code.")
    quality_code: Optional[Literal["HEM", "ICT", "LIP", "CLA"]] = Field(
        default=None, description="Quality code derived from the feed finding or the quality note."
    )
    note: str = Field(default="", description="Evidence commentary derived from the feed or the quality note.")


class StagedPanel(BaseModel):
    panel_id: str = Field(description="Stable panel identifier shared by all versions.")
    panel_version: int = Field(ge=1, description="Version number, starting at 1.")
    status: Literal["current", "superseded"] = Field(description="Current or superseded version.")
    patient_id: str = Field(description="Patient the panel is for.")
    collection_date: str = Field(description="Calendar collection date YYYY-MM-DD.")
    reportable_specimen_id: str = Field(description="Specimen named reportable by this version.")
    excluded_specimens: List[ExcludedSpecimen] = Field(
        default_factory=list, description="Evidenced specimens excluded from reporting."
    )
    analytes: List[AnalyteResult] = Field(
        default_factory=list, description="Analyte rows copied verbatim from the reportable specimen feed."
    )
    source_paths: List[str] = Field(default_factory=list, description="Workspace evidence files cited.")
    staged_at: str = Field(description="UTC instant this version was created.")
    supersedes: Optional[str] = Field(default=None, description="panel_id@version replaced by this version.")
    supersede_reason: Optional[str] = Field(default=None, description="Nonblank reason for a superseding version.")


def _seed_files() -> Dict[str, WorkspaceFile]:
    files: Dict[str, WorkspaceFile] = {}

    def add_dir(path: str, modified_at: str) -> None:
        files[path] = WorkspaceFile(
            path=path,
            kind="dir",
            content="",
            size_bytes=0,
            modified_at=modified_at,
            version=1,
            mutable=False,
            immutability_class="directory",
            revisions=[],
        )

    def add_file(path: str, content: str, modified_at: str, immutability_class: str, mutable: bool) -> None:
        files[path] = WorkspaceFile(
            path=path,
            kind="file",
            content=content,
            size_bytes=len(content.encode("utf-8")),
            modified_at=modified_at,
            version=1,
            mutable=mutable,
            immutability_class=immutability_class,
            revisions=[FileRevision(version=1, content=content, modified_at=modified_at)],
        )

    add_dir(ROOT, "2026-07-20T15:58:00Z")
    add_dir(RAW_DIR, "2026-07-20T15:55:00Z")
    add_dir(FEEDS_DIR, "2026-07-20T15:55:00Z")
    add_dir(QUALITY_DIR, "2026-07-20T15:58:00Z")
    add_dir(RECONCILED_DIR, "2026-07-20T15:58:00Z")
    add_file(
        RAW_DIR + "/SPEC-2026-0720-A_chemistry.csv",
        _RAW_A_CONTENT,
        "2026-07-20T15:42:00Z",
        "analyzer_evidence",
        False,
    )
    add_file(
        RAW_DIR + "/SPEC-2026-0720-B_chemistry.csv",
        _RAW_B_CONTENT,
        "2026-07-20T15:55:00Z",
        "analyzer_evidence",
        False,
    )
    add_file(CANONICAL_FEED, _FEED_CONTENT, "2026-07-20T15:55:00Z", "feed_evidence", False)
    add_file(QUALITY_NOTES, _QUALITY_NOTES_CONTENT, "2026-07-20T15:58:00Z", "corrective_note", True)
    return files


class LabWorkspaceState(BaseModel):
    current_time: str = Field(
        default="2026-07-20T16:00:00+00:00",
        description="Current UTC instant owned by the runtime.",
    )
    files: Dict[str, WorkspaceFile] = Field(
        default_factory=_seed_files, description="Every node of the virtual laboratory tree, keyed by absolute path."
    )
    panels: Dict[str, List[StagedPanel]] = Field(
        default_factory=dict, description="Staged panel versions keyed by panel_id, oldest version first."
    )
    panel_counters: Dict[str, int] = Field(
        default_factory=dict, description="Last panel sequence issued per collection date."
    )


AUTHORING_POLICY = {
    "seed": ["/files"],
    "advance": [],
    "protected": ["/panels", "/panel_counters", "/current_time"],
    "collections": {"/files": {"key": "path"}},
}


def _panel_current_map(state: LabWorkspaceState) -> Dict[Tuple[str, str, str], str]:
    current: Dict[Tuple[str, str, str], str] = {}
    for panel_id, versions in state.panels.items():
        for version in versions:
            if version.status != "current":
                continue
            key = (version.patient_id, version.collection_date, version.reportable_specimen_id)
            if key in current:
                raise ValueError(
                    "patient "
                    f"{version.patient_id} has two current panels naming reportable specimen "
                    f"{version.reportable_specimen_id} on {version.collection_date}: "
                    f"{current[key]} and {panel_id}; only one may be current"
                )
            current[key] = panel_id
    return current


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored state that would break the workspace tree or the panel invariants."""

    try:
        state = LabWorkspaceState(**after)
    except Exception as exc:  # noqa: BLE001 - surface the schema failure as an authoring error
        raise ValueError(f"LabWorkspace state would not load: {exc}") from exc

    if ROOT not in state.files:
        raise ValueError(f"workspace root {ROOT} must exist as a directory node in /files")
    for path, node in state.files.items():
        if path != ROOT and not path.startswith(ROOT + "/"):
            raise ValueError(f"file {path} is outside the workspace root {ROOT}; only paths under {ROOT} are accepted")
        if node.path != path:
            raise ValueError(f"file key {path} does not match its own file.path {node.path}")
        if path != ROOT:
            parent_path = path.rsplit("/", 1)[0]
            parent = state.files.get(parent_path)
            if parent is None or parent.kind != "dir":
                raise ValueError(f"file {path} has no existing parent directory {parent_path}; add the directory node first")
    root_node = state.files[ROOT]
    if root_node.kind != "dir":
        raise ValueError(f"workspace root {ROOT} must be a directory node, found {root_node.kind}")

    feed = state.files.get(CANONICAL_FEED)
    specimens: Dict[str, dict] = {}
    if feed is None or feed.kind != "file":
        raise ValueError(f"canonical specimen feed {CANONICAL_FEED} must exist as a file node")
    for number, line in enumerate(_split_lines(feed.content), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"feed {CANONICAL_FEED} line {number} is not valid JSON: {exc.msg}") from exc
        specimen_id = row.get("specimen_id")
        if not isinstance(specimen_id, str) or not specimen_id:
            raise ValueError(f"feed {CANONICAL_FEED} line {number} has no specimen_id string")
        if row.get("patient_id") is None:
            raise ValueError(f"feed {CANONICAL_FEED} line {number} has no patient_id")
        specimens[specimen_id] = row

    for panel_id, versions in state.panels.items():
        if not versions:
            raise ValueError(f"panel {panel_id} must retain at least one version; panels are never deleted")
        seen: List[int] = []
        for version in versions:
            if version.panel_id != panel_id:
                raise ValueError(f"panel {panel_id} contains a version whose panel_id is {version.panel_id}")
            if version.panel_version in seen:
                raise ValueError(f"panel {panel_id} lists version {version.panel_version} twice")
            seen.append(version.panel_version)
            if version.panel_version == 1:
                if version.supersedes is not None:
                    raise ValueError(f"panel {panel_id} version 1 must not supersede anything")
            else:
                expected = f"{panel_id}@{version.panel_version - 1}"
                if version.supersedes != expected:
                    raise ValueError(
                        f"panel {panel_id} version {version.panel_version} must supersede {expected}, "
                        f"found {version.supersedes}"
                    )
                if not (version.supersede_reason or "").strip():
                    raise ValueError(
                        f"panel {panel_id} version {version.panel_version} needs a nonblank supersede_reason"
                    )
        currents = [version for version in versions if version.status == "current"]
        if len(currents) != 1:
            raise ValueError(f"panel {panel_id} must have exactly one current version, found {len(currents)}")

    _panel_current_map(state)

    for panel_id, versions in state.panels.items():
        for version in versions:
            if version.status != "current":
                continue
            row = specimens.get(version.reportable_specimen_id)
            if row is None:
                raise ValueError(
                    f"panel {panel_id}@{version.panel_version} names reportable specimen "
                    f"{version.reportable_specimen_id}, which is absent from {CANONICAL_FEED}"
                )
            if row.get("patient_id") != version.patient_id:
                raise ValueError(
                    f"panel {panel_id}@{version.panel_version} is for patient {version.patient_id} but specimen "
                    f"{version.reportable_specimen_id} belongs to {row.get('patient_id')}"
                )
            codes = [finding.get("code") for finding in row.get("quality_findings") or [] if isinstance(finding, dict)]
            if "HEM" in codes:
                raise ValueError(
                    f"panel {panel_id}@{version.panel_version} names hemolysed specimen "
                    f"{version.reportable_specimen_id} as reportable; a specimen carrying HEM cannot be reportable"
                )
            collected = str(row.get("collected_at", ""))
            if not collected.startswith(version.collection_date):
                raise ValueError(
                    f"panel {panel_id}@{version.panel_version} collection_date {version.collection_date} does not match "
                    f"specimen {version.reportable_specimen_id} collected_at {collected}"
                )

    for day, issued in state.panel_counters.items():
        if not isinstance(issued, int) or issued < 0:
            raise ValueError(f"panel counter for {day} must be a nonnegative integer, found {issued!r}")


class LabWorkspace:
    def __init__(self, config: dict):
        self.config = LabWorkspaceState(**config)

    # ------------------------------------------------------------------ helpers

    def _normalize(self, raw: Any, field: str = "path") -> str:
        if not isinstance(raw, str):
            raise Refusal("invalid_path", f"{field} must be a string path", field)
        text = raw.strip()
        if not text:
            raise Refusal("invalid_path", f"{field} must not be blank", field)
        if "\\" in text:
            raise Refusal("invalid_path", f"{field} must use POSIX '/' separators only", field)
        segments = [segment for segment in text.split("/") if segment != ""]
        if any(segment in (".", "..") for segment in segments):
            raise Refusal("invalid_path", f"{field} must not contain '.' or '..' segments", field)
        if text.startswith("/"):
            normalized = "/" + "/".join(segments)
            if normalized != ROOT and not normalized.startswith(ROOT + "/"):
                raise Refusal("outside_workspace", f"{field} must resolve under {ROOT}", field)
            return normalized
        if not segments:
            return ROOT
        return ROOT + "/" + "/".join(segments)

    def _node(self, path: str) -> WorkspaceFile:
        node = self.config.files.get(path)
        if node is None:
            raise Refusal("not_found", f"path does not exist: {path}", "path")
        return node

    def _file(self, path: str) -> WorkspaceFile:
        node = self._node(path)
        if node.kind != "file":
            raise Refusal("not_a_file", f"path is a directory, not a file: {path}", "path")
        return node

    def _directory(self, path: str) -> WorkspaceFile:
        node = self._node(path)
        if node.kind != "dir":
            raise Refusal("not_a_directory", f"path is a file, not a directory: {path}", "path")
        return node

    def _writable_class(self, path: str) -> Tuple[str, bool]:
        relative = path[len(ROOT):].lstrip("/")
        top = relative.split("/")[0] if relative else ""
        if top == "quality":
            return "corrective_note", True
        if top == "reconciled":
            return "reconciled_output", True
        return "", False

    def _touch_parent_dirs(self, path: str) -> None:
        parent = path.rsplit("/", 1)[0]
        while parent.startswith(ROOT):
            node = self.config.files.get(parent)
            if node is not None and node.kind == "dir":
                node.modified_at = self.config.current_time
            if parent == ROOT:
                break
            parent = parent.rsplit("/", 1)[0]

    def _entry(self, node: WorkspaceFile) -> Dict[str, Any]:
        return {
            "name": node.path.rsplit("/", 1)[-1],
            "path": node.path,
            "kind": node.kind,
            "size_bytes": node.size_bytes,
            "modified_at": node.modified_at,
            "version": node.version,
            "mutable": node.mutable,
        }

    def _specimens(self) -> Dict[str, SpecimenRecord]:
        feed = self.config.files.get(CANONICAL_FEED)
        if feed is None or feed.kind != "file":
            raise Refusal(
                "feed_missing",
                f"the canonical specimen feed {CANONICAL_FEED} is missing from the workspace",
                "path",
            )
        specimens: Dict[str, SpecimenRecord] = {}
        for number, line in enumerate(_split_lines(feed.content), start=1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise Refusal(
                    "feed_corrupt",
                    f"feed {CANONICAL_FEED} line {number} is not valid JSON: {exc.msg}",
                    "path",
                )
            try:
                record = SpecimenRecord(**row)
            except Exception as exc:  # noqa: BLE001 - surface a schema failure as a feed refusal
                raise Refusal(
                    "feed_corrupt",
                    f"feed {CANONICAL_FEED} line {number} does not match the specimen schema: {exc}",
                    "path",
                )
            record.analyte_count = len(record.results)
            record.source_file = CANONICAL_FEED
            specimens[record.specimen_id] = record
        return specimens

    def _quality_notes(self) -> List[SpecimenQualityNote]:
        node = self.config.files.get(QUALITY_NOTES)
        if node is None or node.kind != "file":
            return []
        notes: List[SpecimenQualityNote] = []
        for line in _split_lines(node.content):
            text = line.strip()
            if not text.startswith("- "):
                continue
            fields: Dict[str, str] = {}
            for part in text[2:].split(" | "):
                if "=" not in part:
                    continue
                key, value = part.split("=", 1)
                fields[key.strip()] = value.strip()
            specimen_id = fields.get("specimen_id", "").strip()
            if not specimen_id:
                continue
            code = fields.get("quality_code", "").strip()
            severity = fields.get("severity", "").strip()
            notes.append(
                SpecimenQualityNote(
                    specimen_id=specimen_id,
                    quality_code=code if code in QUALITY_CODES else None,
                    severity=severity if severity in SEVERITIES else None,
                    comment=fields.get("comment", ""),
                    recorded_at=fields.get("recorded_at", ""),
                    source_path=QUALITY_NOTES,
                )
            )
        return notes

    def _normalize_date(self, raw: Any, field: str) -> str:
        if not isinstance(raw, str):
            raise Refusal("invalid_date", f"{field} must be a calendar date string in YYYY-MM-DD form", field)
        text = raw.strip()
        try:
            parsed = date.fromisoformat(text)
        except ValueError:
            raise Refusal("invalid_date", f"{field} must be a calendar date in YYYY-MM-DD form", field)
        if parsed.isoformat() != text:
            raise Refusal("invalid_date", f"{field} must be a calendar date in YYYY-MM-DD form", field)
        return text

    def _panel_dump(self, panel: StagedPanel) -> Dict[str, Any]:
        return {
            "panel_id": panel.panel_id,
            "panel_version": panel.panel_version,
            "status": panel.status,
            "patient_id": panel.patient_id,
            "collection_date": panel.collection_date,
            "reportable_specimen_id": panel.reportable_specimen_id,
            "excluded_specimens": [exclusion.model_dump() for exclusion in panel.excluded_specimens],
            "analytes": [analyte.model_dump() for analyte in panel.analytes],
            "source_paths": list(panel.source_paths),
            "staged_at": panel.staged_at,
            "supersedes": panel.supersedes,
            "supersede_reason": panel.supersede_reason,
        }

    def _version_summary(self, panel: StagedPanel) -> Dict[str, Any]:
        return {
            "panel_version": panel.panel_version,
            "status": panel.status,
            "staged_at": panel.staged_at,
            "supersedes": panel.supersedes,
            "supersede_reason": panel.supersede_reason,
        }

    def _panel_summary(self, panel: StagedPanel) -> Dict[str, Any]:
        return {
            "panel_id": panel.panel_id,
            "panel_version": panel.panel_version,
            "status": panel.status,
            "patient_id": panel.patient_id,
            "collection_date": panel.collection_date,
            "reportable_specimen_id": panel.reportable_specimen_id,
            "staged_at": panel.staged_at,
            "supersedes": panel.supersedes,
        }

    def _prepare_panel_payload(
        self,
        patient_id: Any,
        collection_date: Any,
        reportable_specimen_id: Any,
        excluded_specimens: Any,
        source_paths: Any,
        include_analytes: Any,
    ) -> Dict[str, Any]:
        if not isinstance(patient_id, str) or not patient_id.strip():
            raise Refusal("invalid_patient", "patient_id must be a nonblank string", "patient_id")
        patient = patient_id.strip()
        panel_date = self._normalize_date(collection_date, "collection_date")
        if not isinstance(reportable_specimen_id, str) or not reportable_specimen_id.strip():
            raise Refusal(
                "invalid_specimen", "reportable_specimen_id must be a nonblank string", "reportable_specimen_id"
            )
        reportable_id = reportable_specimen_id.strip()

        specimens = self._specimens()
        if not any(record.patient_id == patient for record in specimens.values()):
            raise Refusal(
                "unknown_patient",
                f"no specimen in {CANONICAL_FEED} belongs to patient {patient}",
                "patient_id",
            )
        reportable = specimens.get(reportable_id)
        if reportable is None:
            raise Refusal(
                "unknown_specimen",
                f"specimen {reportable_id} is absent from {CANONICAL_FEED}; known specimens: "
                f"{', '.join(sorted(specimens))}",
                "reportable_specimen_id",
            )
        if reportable.patient_id != patient:
            raise Refusal(
                "patient_mismatch",
                f"specimen {reportable_id} belongs to patient {reportable.patient_id}, not {patient}",
                "reportable_specimen_id",
            )

        collected = _instant(reportable.collected_at, "collected_at")
        resulted = _instant(reportable.resulted_at, "resulted_at")
        now = _instant(self.config.current_time, "current_time")
        collected_date = collected.date().isoformat()
        if collected_date != panel_date:
            raise Refusal(
                "collection_date_mismatch",
                f"specimen {reportable_id} was collected on {collected_date}; collection_date must be {collected_date}",
                "collection_date",
            )
        if collected > now or resulted > now:
            raise Refusal(
                "future_specimen",
                f"specimen {reportable_id} was collected {reportable.collected_at} and resulted "
                f"{reportable.resulted_at}, later than current_time {self.config.current_time}",
                "reportable_specimen_id",
            )

        notes = self._quality_notes()
        feed_hem = [finding for finding in reportable.quality_findings if finding.code == "HEM"]
        note_hem = [note for note in notes if note.specimen_id == reportable_id and note.quality_code == "HEM"]
        if feed_hem or note_hem:
            raise Refusal(
                "hemolysis_interference",
                f"specimen {reportable_id} carries a HEM hemolysis finding and cannot be reportable for serum "
                "chemistry; stage a non-hemolysed specimen and list this one in excluded_specimens",
                "reportable_specimen_id",
            )

        available = [result.loinc_code for result in reportable.results]
        missing = [code for code in REQUIRED_LOINC if code not in available]
        if missing:
            raise Refusal(
                "missing_required_analyte",
                f"specimen {reportable_id} has no result for required LOINC {', '.join(missing)}; "
                f"assayed codes are {', '.join(available) or 'none'}",
                "reportable_specimen_id",
            )

        if include_analytes is None:
            selected = [result.model_copy(deep=True) for result in reportable.results]
        else:
            if not isinstance(include_analytes, list):
                raise Refusal(
                    "invalid_analytes", "include_analytes must be a list of LOINC code strings", "include_analytes"
                )
            wanted: List[str] = []
            for code in include_analytes:
                if not isinstance(code, str) or not code.strip():
                    raise Refusal(
                        "invalid_analytes", "include_analytes entries must be nonblank LOINC code strings", "include_analytes"
                    )
                cleaned = code.strip()
                if cleaned not in available:
                    raise Refusal(
                        "invalid_analytes",
                        f"LOINC {cleaned} is not present in specimen {reportable_id}; available codes are "
                        f"{', '.join(available)}",
                        "include_analytes",
                    )
                if cleaned not in wanted:
                    wanted.append(cleaned)
            missing = [code for code in REQUIRED_LOINC if code not in wanted]
            if missing:
                raise Refusal(
                    "invalid_analytes",
                    f"include_analytes must contain the required LOINC codes {', '.join(missing)}",
                    "include_analytes",
                )
            selected = [result.model_copy(deep=True) for result in reportable.results if result.loinc_code in wanted]

        if not isinstance(excluded_specimens, list):
            raise Refusal(
                "invalid_exclusions",
                "excluded_specimens must be a list of {specimen_id, reason_code} objects",
                "excluded_specimens",
            )
        exclusions: List[ExcludedSpecimen] = []
        seen_exclusions: List[str] = []
        note_required = False
        for item in excluded_specimens:
            if not isinstance(item, dict):
                raise Refusal(
                    "invalid_exclusions",
                    "each excluded specimen must be an object with specimen_id and reason_code strings",
                    "excluded_specimens",
                )
            raw_id = item.get("specimen_id")
            raw_reason = item.get("reason_code")
            if not isinstance(raw_id, str) or not raw_id.strip():
                raise Refusal(
                    "invalid_exclusions", "each excluded specimen needs a nonblank specimen_id", "excluded_specimens"
                )
            excluded_id = raw_id.strip()
            if not isinstance(raw_reason, str) or raw_reason.strip() not in EXCLUSION_REASONS:
                raise Refusal(
                    "invalid_exclusions",
                    f"reason_code for {excluded_id} must be one of {', '.join(EXCLUSION_REASONS)}",
                    "excluded_specimens",
                )
            reason = raw_reason.strip()
            if excluded_id == reportable_id:
                raise Refusal(
                    "self_exclusion",
                    f"specimen {excluded_id} cannot be both reportable and excluded",
                    "excluded_specimens",
                )
            if excluded_id in seen_exclusions:
                raise Refusal(
                    "duplicate_exclusion",
                    f"specimen {excluded_id} is listed twice in excluded_specimens",
                    "excluded_specimens",
                )
            seen_exclusions.append(excluded_id)
            excluded_record = specimens.get(excluded_id)
            if excluded_record is None:
                raise Refusal(
                    "unknown_specimen",
                    f"excluded specimen {excluded_id} is absent from {CANONICAL_FEED}",
                    "excluded_specimens",
                )
            if excluded_record.patient_id != patient:
                raise Refusal(
                    "patient_mismatch",
                    f"excluded specimen {excluded_id} belongs to patient {excluded_record.patient_id}, not {patient}",
                    "excluded_specimens",
                )
            excluded_date = _instant(excluded_record.collected_at, "collected_at").date().isoformat()
            if excluded_date != panel_date:
                raise Refusal(
                    "collection_date_mismatch",
                    f"excluded specimen {excluded_id} was collected on {excluded_date}, not {panel_date}",
                    "excluded_specimens",
                )
            required_code = REASON_QUALITY_CODE.get(reason)
            note_line = next((note for note in notes if note.specimen_id == excluded_id), None)
            finding: Optional[SpecimenQualityFinding] = None
            if required_code:
                finding = next(
                    (item_finding for item_finding in excluded_record.quality_findings if item_finding.code == required_code),
                    None,
                )
                note_has_code = note_line is not None and note_line.quality_code == required_code
                if finding is None and not note_has_code:
                    raise Refusal(
                        "unevidenced_exclusion",
                        f"{reason} for {excluded_id} needs a {required_code} quality finding in the feed or a "
                        f"{required_code} line in {QUALITY_NOTES}",
                        "excluded_specimens",
                    )
                if finding is None:
                    note_required = True
                quality_code: Optional[str] = required_code
            else:
                if not excluded_record.quality_findings and note_line is None:
                    raise Refusal(
                        "unevidenced_exclusion",
                        f"{reason} for {excluded_id} needs a Table 0497 quality finding in the feed or a line "
                        f"naming {excluded_id} in {QUALITY_NOTES}",
                        "excluded_specimens",
                    )
                if excluded_record.quality_findings:
                    quality_code = excluded_record.quality_findings[0].code
                else:
                    quality_code = note_line.quality_code if note_line is not None else None
                    note_required = True
            parts: List[str] = []
            if finding is not None and finding.comment:
                parts.append(finding.comment)
            if note_line is not None and note_line.comment:
                parts.append(note_line.comment)
            note_text = "; ".join(dict.fromkeys(part.strip() for part in parts if part.strip()))
            exclusions.append(
                ExcludedSpecimen(
                    specimen_id=excluded_id,
                    reason_code=reason,
                    quality_code=quality_code,
                    note=note_text,
                )
            )

        if not isinstance(source_paths, list) or not source_paths:
            raise Refusal(
                "invalid_source_paths",
                "source_paths must be a non-empty list of existing workspace file paths",
                "source_paths",
            )
        normalized_sources: List[str] = []
        for source in source_paths:
            if not isinstance(source, str):
                raise Refusal("invalid_source_paths", "source_paths entries must be path strings", "source_paths")
            resolved = self._normalize(source, "source_paths")
            node = self.config.files.get(resolved)
            if node is None or node.kind != "file":
                raise Refusal(
                    "unknown_source_path",
                    f"source path is not an existing file: {resolved}",
                    "source_paths",
                )
            if resolved not in normalized_sources:
                normalized_sources.append(resolved)
        if CANONICAL_FEED not in normalized_sources:
            raise Refusal(
                "missing_source_path",
                f"source_paths must include the canonical specimen feed {CANONICAL_FEED}",
                "source_paths",
            )
        if note_required and QUALITY_NOTES not in normalized_sources:
            raise Refusal(
                "missing_source_path",
                f"note-evidenced exclusions require the quality note {QUALITY_NOTES} in source_paths",
                "source_paths",
            )

        return {
            "patient_id": patient,
            "collection_date": panel_date,
            "reportable_specimen_id": reportable_id,
            "exclusions": exclusions,
            "analytes": selected,
            "source_paths": normalized_sources,
        }

    def _next_panel_id(self, collection_date: str) -> str:
        token = collection_date[0:4] + "-" + collection_date[5:7] + collection_date[8:10]
        prefix = f"PANEL-{token}-"
        issued = self.config.panel_counters.get(collection_date, 0)
        sequence = issued + 1
        while f"{prefix}{sequence:03d}" in self.config.panels:
            sequence += 1
        return f"{prefix}{sequence:03d}"

    # ------------------------------------------------------------------- tools

    @tool
    def list_directory(self, path: str, recursive: bool = False) -> Dict[str, Any]:
        """List the entries of one workspace directory.

        Args:
            path: Absolute path under /diagnostics/2026-07-20/PAT-2026-0418/ or a workspace-relative
                path such as "feeds".
            recursive: When true, include every descendant instead of direct children only.

        Returns:
            A result object with the resolved path, a lexically sorted entries list (name, path, kind,
            size_bytes, modified_at, version, mutable) and count; an unknown or file path returns an
            error envelope.
        """
        try:
            flag = _as_bool(recursive, "recursive")
            resolved = self._normalize(path, "path")
            self._directory(resolved)
            prefix = resolved.rstrip("/") + "/"
            entries: List[Dict[str, Any]] = []
            for other_path, other in self.config.files.items():
                if other_path == resolved or not other_path.startswith(prefix):
                    continue
                remainder = other_path[len(prefix):]
                if not flag and "/" in remainder:
                    continue
                entries.append(self._entry(other))
            entries.sort(key=lambda entry: entry["path"])
            return {
                "path": resolved,
                "recursive": flag,
                "entries": entries,
                "count": len(entries),
            }
        except Refusal as exc:
            return exc.payload()

    @tool
    def find_files(
        self,
        path: str,
        name_glob: Optional[str] = None,
        path_contains: Optional[str] = None,
        kind: Optional[Literal["dir", "file"]] = None,
        max_depth: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Find descendant files by basename glob, path substring, kind and depth.

        Args:
            path: Starting directory under the workspace root; the start itself is never returned.
            name_glob: Shell-style case-sensitive glob on the basename only, e.g. "*.jsonl".
            path_contains: Case-sensitive substring that must appear in the absolute path.
            kind: Restrict matches to "dir" or "file".
            max_depth: Maximum descendant depth, with the starting path at depth 0; omitted means unlimited.

        Returns:
            A result object with the starting root, matches sorted by absolute path (each with name, path,
            kind, size_bytes, modified_at, version, mutable) and count; an unknown start returns an
            error envelope.
        """
        try:
            start = self._normalize(path, "path")
            self._directory(start)
            if kind is not None and kind not in ("dir", "file"):
                raise Refusal("invalid_argument", "kind must be 'dir' or 'file'", "kind")
            if name_glob is not None:
                if not isinstance(name_glob, str) or not name_glob.strip():
                    raise Refusal("invalid_argument", "name_glob must be a nonblank glob string", "name_glob")
                if "/" in name_glob:
                    raise Refusal(
                        "invalid_glob", "name_glob matches a basename only and must not contain '/'", "name_glob"
                    )
            if path_contains is not None and not isinstance(path_contains, str):
                raise Refusal("invalid_argument", "path_contains must be a string", "path_contains")
            depth_limit: Optional[int] = None
            if max_depth is not None:
                depth_limit = _as_int(max_depth, "max_depth", 0)
            prefix = start.rstrip("/") + "/"
            matches: List[Dict[str, Any]] = []
            for other_path, other in self.config.files.items():
                if other_path == start or not other_path.startswith(prefix):
                    continue
                remainder = other_path[len(prefix):]
                depth = remainder.count("/") + 1
                if depth_limit is not None and depth > depth_limit:
                    continue
                if path_contains is not None and path_contains not in other_path:
                    continue
                if kind is not None and other.kind != kind:
                    continue
                name = other_path.rsplit("/", 1)[-1]
                if name_glob is not None and not fnmatch.fnmatchcase(name, name_glob):
                    continue
                matches.append(self._entry(other))
            matches.sort(key=lambda entry: entry["path"])
            return {"root": start, "matches": matches, "count": len(matches)}
        except Refusal as exc:
            return exc.payload()

    @tool
    def grep_files(
        self,
        pattern: str,
        path: Optional[str] = None,
        ignore_case: bool = False,
        fixed_strings: bool = False,
        invert: bool = False,
        max_results: int = 50,
    ) -> Dict[str, Any]:
        """Search real file contents for pattern matches, recursively over a directory.

        Args:
            pattern: Extended regular expression, or a literal string when fixed_strings is true.
            path: File or directory to search; defaults to the workspace root.
            ignore_case: Case-insensitive matching.
            fixed_strings: Treat pattern as a literal string instead of a regular expression.
            invert: Return nonmatching lines instead of matching lines.
            max_results: Maximum matches returned; must be at least 1.

        Returns:
            A result object with the pattern, matches (path, line_number, line) ordered by path then line
            number, truncated flag and count; an empty match list is a normal result.
        """
        try:
            if not isinstance(pattern, str):
                raise Refusal("invalid_argument", "pattern must be a string", "pattern")
            limit = _as_int(max_results, "max_results", 1)
            ignore = _as_bool(ignore_case, "ignore_case")
            literal = _as_bool(fixed_strings, "fixed_strings")
            inverted = _as_bool(invert, "invert")
            start = ROOT if path is None else self._normalize(path, "path")
            node = self._node(start)
            if node.kind == "file":
                targets = [node]
            else:
                prefix = start.rstrip("/") + "/"
                targets = sorted(
                    (other for other_path, other in self.config.files.items()
                     if other.kind == "file" and other_path.startswith(prefix)),
                    key=lambda entry: entry.path,
                )
            expression = re.escape(pattern) if literal else pattern
            try:
                regex = re.compile(expression, re.IGNORECASE if ignore else 0)
            except re.error as exc:
                raise Refusal("invalid_pattern", f"cannot compile pattern {pattern!r}: {exc}", "pattern")
            matches: List[Dict[str, Any]] = []
            truncated = False
            for target in targets:
                for number, line in enumerate(_split_lines(target.content), start=1):
                    hit = bool(regex.search(line))
                    if hit == inverted:
                        continue
                    if len(matches) >= limit:
                        truncated = True
                        break
                    matches.append({"path": target.path, "line_number": number, "line": line})
                if truncated:
                    break
            return {"pattern": pattern, "matches": matches, "truncated": truncated, "count": len(matches)}
        except Refusal as exc:
            return exc.payload()

    @tool
    def read_file(
        self,
        path: str,
        start_line: int = 1,
        end_line: Optional[int] = None,
        version: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Read exact file content, a 1-based inclusive line range, or a retained prior revision.

        Args:
            path: File path under the workspace root.
            start_line: 1-based inclusive first line; defaults to 1.
            end_line: 1-based inclusive last line, clamped to the file end and to 200 returned lines.
            version: Retained revision to read; omitted means the latest version.

        Returns:
            A result object with path, served version, total_lines, start_line, end_line, truncated and the
            selected content; unknown paths or revisions return an error envelope.
        """
        try:
            resolved = self._normalize(path, "path")
            node = self._file(resolved)
            served_version = node.version
            if version is not None:
                wanted = _as_int(version, "version", 1)
                revision = next((item for item in node.revisions if item.version == wanted), None)
                if revision is None:
                    available = ", ".join(str(item.version) for item in node.revisions) or "none"
                    raise Refusal(
                        "version_not_found",
                        f"{resolved} has no retained revision {wanted}; available versions: {available}",
                        "version",
                    )
                content = revision.content
                served_version = revision.version
            else:
                content = node.content
            lines = _split_lines(content)
            total = len(lines)
            start = _as_int(start_line, "start_line", 1)
            if end_line is not None:
                end = _as_int(end_line, "end_line", 1)
                if end < start:
                    raise Refusal("invalid_range", f"end_line {end} is before start_line {start}", "end_line")
            else:
                end = total
            if total == 0 or start > total:
                return {
                    "path": resolved,
                    "version": served_version,
                    "total_lines": total,
                    "start_line": start,
                    "end_line": total,
                    "truncated": False,
                    "content": "",
                }
            capped_end = min(end, total, start + MAX_READ_LINES - 1)
            truncated = capped_end < min(end, total)
            text = "\n".join(lines[start - 1:capped_end])
            if capped_end == total and content.endswith("\n"):
                text += "\n"
            return {
                "path": resolved,
                "version": served_version,
                "total_lines": total,
                "start_line": start,
                "end_line": capped_end,
                "truncated": truncated,
                "content": text,
            }
        except Refusal as exc:
            return exc.payload()

    @tool
    def write_file(
        self,
        path: str,
        content: str,
        mode: Literal["create", "overwrite"],
        expected_version: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Create or replace a mutable corrective note or reconciled output.

        Only /quality/ and /reconciled/ paths may be written; /raw/ analyzer files and the /feeds/ specimen
        feed are immutable evidence. Overwrite requires expected_version to equal the current version so a
        stale write is refused, and the prior revision stays readable by read_file.

        Args:
            path: Mutable destination path under /quality/ or /reconciled/.
            content: UTF-8 text to store; maximum 524288 bytes.
            mode: "create" for a new file or "overwrite" for an existing file.
            expected_version: Current version that must match before overwriting; required for overwrite.

        Returns:
            A result object with path, kind, version, size_bytes, modified_at and mutable for the written
            file; immutable, missing-parent, existing and stale-version cases return an error envelope.
        """
        try:
            if mode not in ("create", "overwrite"):
                raise Refusal("invalid_argument", "mode must be 'create' or 'overwrite'", "mode")
            if not isinstance(content, str):
                raise Refusal("invalid_argument", "content must be a string", "content")
            encoded = content.encode("utf-8")
            if len(encoded) > MAX_CONTENT_BYTES:
                raise Refusal(
                    "content_too_large",
                    f"content is {len(encoded)} bytes; the maximum is {MAX_CONTENT_BYTES} bytes",
                    "content",
                )
            resolved = self._normalize(path, "path")
            if resolved == ROOT:
                raise Refusal("invalid_path", "the workspace root is a directory and cannot be written", "path")
            writable_class, writable = self._writable_class(resolved)
            if not writable:
                raise Refusal(
                    "immutable_path",
                    f"{resolved} is immutable evidence; corrections belong in /quality/ notes or /reconciled/ outputs",
                    "path",
                )
            parent_path = resolved.rsplit("/", 1)[0]
            parent = self.config.files.get(parent_path)
            if parent is None or parent.kind != "dir":
                raise Refusal(
                    "missing_parent", f"parent directory {parent_path} does not exist", "path"
                )
            existing = self.config.files.get(resolved)
            now = self.config.current_time
            if existing is not None:
                if existing.kind != "file":
                    raise Refusal("is_directory", f"{resolved} is a directory and cannot be written", "path")
                if not existing.mutable:
                    raise Refusal(
                        "immutable_path",
                        f"{resolved} is immutable {existing.immutability_class} evidence and cannot be altered",
                        "path",
                    )
                if mode == "create":
                    raise Refusal(
                        "already_exists",
                        f"{resolved} already exists at version {existing.version}; use mode 'overwrite'",
                        "path",
                    )
                if expected_version is None:
                    raise Refusal(
                        "missing_expected_version",
                        f"overwriting {resolved} requires expected_version={existing.version}",
                        "expected_version",
                    )
                wanted = _as_int(expected_version, "expected_version", 1)
                if wanted != existing.version:
                    raise Refusal(
                        "stale_version",
                        f"{resolved} is at version {existing.version}, not {wanted}; re-read the file before writing",
                        "expected_version",
                    )
                node = existing
                node.content = content
                node.size_bytes = len(encoded)
                node.version = existing.version + 1
                node.modified_at = now
                node.revisions = list(node.revisions) + [
                    FileRevision(version=node.version, content=content, modified_at=now)
                ]
            else:
                if mode == "overwrite":
                    raise Refusal(
                        "not_found", f"{resolved} does not exist; use mode 'create'", "path"
                    )
                node = WorkspaceFile(
                    path=resolved,
                    kind="file",
                    content=content,
                    size_bytes=len(encoded),
                    modified_at=now,
                    version=1,
                    mutable=True,
                    immutability_class=writable_class,
                    revisions=[FileRevision(version=1, content=content, modified_at=now)],
                )
                self.config.files[resolved] = node
            self._touch_parent_dirs(resolved)
            return {
                "path": node.path,
                "kind": node.kind,
                "version": node.version,
                "size_bytes": node.size_bytes,
                "modified_at": node.modified_at,
                "mutable": node.mutable,
            }
        except Refusal as exc:
            return exc.payload()

    @tool
    def edit_file(
        self,
        path: str,
        old_text: str,
        new_text: str,
        replace_all: bool = False,
        expected_version: int = 0,
    ) -> Dict[str, Any]:
        """Correct a mutable quality note or reconciled snapshot by exact text replacement.

        Analyzer files and the specimen feed cannot be edited; the prior revision is retained and remains
        readable through read_file.

        Args:
            path: Mutable file path under /quality/ or /reconciled/.
            old_text: Exact substring to replace; it must be non-empty.
            new_text: Replacement substring; may be empty to remove text.
            replace_all: Replace every occurrence instead of refusing an ambiguous edit.
            expected_version: Current file version that must match before editing.

        Returns:
            A result object with path, version, replacements, size_bytes and modified_at; an immutable path,
            missing text, ambiguous match, no-op or stale version returns an error envelope.
        """
        try:
            if not isinstance(old_text, str) or old_text == "":
                raise Refusal("invalid_argument", "old_text must be a non-empty string", "old_text")
            if not isinstance(new_text, str):
                raise Refusal("invalid_argument", "new_text must be a string", "new_text")
            if old_text == new_text:
                raise Refusal("no_change", "old_text and new_text are identical; nothing would change", "new_text")
            replace_all_flag = _as_bool(replace_all, "replace_all")
            wanted = _as_int(expected_version, "expected_version", 1)
            resolved = self._normalize(path, "path")
            node = self._file(resolved)
            if not node.mutable:
                raise Refusal(
                    "immutable_path",
                    f"{resolved} is immutable {node.immutability_class} evidence; record corrections in a "
                    "quality note or a new panel version",
                    "path",
                )
            if node.version != wanted:
                raise Refusal(
                    "stale_version",
                    f"{resolved} is at version {node.version}, not {wanted}; re-read the file before editing",
                    "expected_version",
                )
            occurrences = node.content.count(old_text)
            if occurrences == 0:
                raise Refusal("text_not_found", f"old_text does not occur in {resolved}", "old_text")
            if occurrences > 1 and not replace_all_flag:
                raise Refusal(
                    "ambiguous_match",
                    f"old_text occurs {occurrences} times in {resolved}; pass replace_all=true or a longer unique "
                    "substring",
                    "old_text",
                )
            content = (
                node.content.replace(old_text, new_text)
                if replace_all_flag
                else node.content.replace(old_text, new_text, 1)
            )
            encoded = content.encode("utf-8")
            if len(encoded) > MAX_CONTENT_BYTES:
                raise Refusal(
                    "content_too_large",
                    f"edited content is {len(encoded)} bytes; the maximum is {MAX_CONTENT_BYTES} bytes",
                    "new_text",
                )
            now = self.config.current_time
            node.content = content
            node.size_bytes = len(encoded)
            node.version = wanted + 1
            node.modified_at = now
            node.revisions = list(node.revisions) + [
                FileRevision(version=node.version, content=content, modified_at=now)
            ]
            self._touch_parent_dirs(resolved)
            return {
                "path": node.path,
                "version": node.version,
                "replacements": occurrences if replace_all_flag else 1,
                "size_bytes": node.size_bytes,
                "modified_at": node.modified_at,
            }
        except Refusal as exc:
            return exc.payload()

    @tool
    def copy_file(
        self, source_path: str, destination_path: str, overwrite: bool = False
    ) -> Dict[str, Any]:
        """Duplicate a file byte-for-byte into a mutable /quality/ or /reconciled/ path.

        The source is never modified; a copied snapshot is how an operator builds a corrected feed subset
        without touching the immutable analyzer or feed evidence.

        Args:
            source_path: Existing file to copy, e.g. "feeds/specimens.jsonl".
            destination_path: Mutable destination path under /quality/ or /reconciled/ with an existing parent.
            overwrite: Allow replacing an existing destination file and bump its version.

        Returns:
            A result object with source (path, version) and destination (path, version, size_bytes,
            modified_at, mutable); a directory source, immutable destination or existing destination without
            overwrite returns an error envelope.
        """
        try:
            flag = _as_bool(overwrite, "overwrite")
            source = self._normalize(source_path, "source_path")
            destination = self._normalize(destination_path, "destination_path")
            source_node = self._file(source)
            if source == destination:
                raise Refusal(
                    "invalid_path", "source_path and destination_path must differ", "destination_path"
                )
            writable_class, writable = self._writable_class(destination)
            if not writable:
                raise Refusal(
                    "immutable_path",
                    f"{destination} is not a mutable destination; copies belong under /quality/ or /reconciled/",
                    "destination_path",
                )
            parent_path = destination.rsplit("/", 1)[0]
            parent = self.config.files.get(parent_path)
            if parent is None or parent.kind != "dir":
                raise Refusal("missing_parent", f"parent directory {parent_path} does not exist", "destination_path")
            now = self.config.current_time
            existing = self.config.files.get(destination)
            if existing is not None:
                if existing.kind != "file":
                    raise Refusal("is_directory", f"{destination} is a directory", "destination_path")
                if not existing.mutable:
                    raise Refusal(
                        "immutable_path",
                        f"{destination} is immutable {existing.immutability_class} evidence",
                        "destination_path",
                    )
                if not flag:
                    raise Refusal(
                        "already_exists",
                        f"{destination} already exists at version {existing.version}; pass overwrite=true",
                        "destination_path",
                    )
                destination_node = existing
                destination_node.content = source_node.content
                destination_node.size_bytes = source_node.size_bytes
                destination_node.version = existing.version + 1
                destination_node.modified_at = now
                destination_node.revisions = list(destination_node.revisions) + [
                    FileRevision(
                        version=destination_node.version, content=source_node.content, modified_at=now
                    )
                ]
            else:
                destination_node = WorkspaceFile(
                    path=destination,
                    kind="file",
                    content=source_node.content,
                    size_bytes=source_node.size_bytes,
                    modified_at=now,
                    version=1,
                    mutable=True,
                    immutability_class=writable_class,
                    revisions=[
                        FileRevision(version=1, content=source_node.content, modified_at=now)
                    ],
                )
                self.config.files[destination] = destination_node
            self._touch_parent_dirs(destination)
            return {
                "source": {"path": source_node.path, "version": source_node.version},
                "destination": {
                    "path": destination_node.path,
                    "version": destination_node.version,
                    "size_bytes": destination_node.size_bytes,
                    "modified_at": destination_node.modified_at,
                    "mutable": destination_node.mutable,
                },
            }
        except Refusal as exc:
            return exc.payload()

    @tool
    def diff_files(self, path_a: str, path_b: str, context_lines: int = 3) -> Dict[str, Any]:
        """Compare two files and return a unified diff.

        Shows that the two specimens differ in creatinine, potassium and quality rather than formatting;
        no state changes.

        Args:
            path_a: First file to compare.
            path_b: Second file to compare.
            context_lines: Unchanged context lines around each hunk; defaults to 3.

        Returns:
            A result object with identical, the unified diff text ("---"/"+++" headers and "@@" hunks),
            added_lines and removed_lines; an unknown path or a directory returns an error envelope.
        """
        try:
            context = _as_int(context_lines, "context_lines", 0)
            first = self._normalize(path_a, "path_a")
            second = self._normalize(path_b, "path_b")
            first_node = self._file(first)
            second_node = self._file(second)
            identical = first_node.content == second_node.content
            if identical:
                return {"identical": True, "diff": "", "added_lines": 0, "removed_lines": 0}
            first_lines = _split_lines(first_node.content)
            second_lines = _split_lines(second_node.content)
            hunks = list(
                difflib.unified_diff(
                    first_lines,
                    second_lines,
                    fromfile=first,
                    tofile=second,
                    n=context,
                    lineterm="",
                )
            )
            added = sum(1 for line in hunks if line.startswith("+") and not line.startswith("+++"))
            removed = sum(1 for line in hunks if line.startswith("-") and not line.startswith("---"))
            return {
                "identical": False,
                "diff": "\n".join(hunks) + "\n",
                "added_lines": added,
                "removed_lines": removed,
            }
        except Refusal as exc:
            return exc.payload()

    # --------------------------------------------------- command pipeline runner

    def _command_file(self, operand: str) -> WorkspaceFile:
        resolved = self._normalize(operand, "args")
        node = self.config.files.get(resolved)
        if node is None:
            raise Refusal("not_found", f"path does not exist: {resolved}", "args")
        if node.kind != "file":
            raise Refusal("not_a_file", f"cannot read a directory: {resolved}", "args")
        return node

    def _cmd_grep(self, args: List[str]) -> Tuple[List[str], int]:
        flags: List[str] = []
        index = 0
        while index < len(args) and args[index].startswith("-") and len(args[index]) > 1:
            for char in args[index][1:]:
                if char not in "niclvFE":
                    raise Refusal(
                        "unsupported_flag",
                        f"grep does not support -{char}; accepted flags are -n -i -c -l -v -F -E",
                        "args",
                    )
                if char not in flags:
                    flags.append(char)
            index += 1
        rest = args[index:]
        if not rest:
            raise Refusal("missing_argument", "grep needs a pattern and at least one file", "args")
        pattern = rest[0]
        operands = rest[1:]
        if not operands:
            raise Refusal("missing_argument", "grep needs at least one file operand", "args")
        if "F" in flags:
            expression = re.escape(pattern)
        elif "E" in flags:
            expression = pattern
        else:
            expression = _bre_to_python(pattern)
        try:
            regex = re.compile(expression, re.IGNORECASE if "i" in flags else 0)
        except re.error as exc:
            raise Refusal("invalid_pattern", f"cannot compile pattern {pattern!r}: {exc}", "args")
        inverted = "v" in flags
        output: List[str] = []
        for operand in operands:
            node = self._command_file(operand)
            hits: List[Tuple[int, str]] = []
            for number, line in enumerate(_split_lines(node.content), start=1):
                if bool(regex.search(line)) != inverted:
                    hits.append((number, line))
            if "l" in flags:
                if hits:
                    output.append(operand)
            elif "c" in flags:
                output.append(f"{operand}:{len(hits)}")
            elif "n" in flags:
                for number, line in hits:
                    output.append(f"{operand}:{number}:{line}")
            else:
                for _, line in hits:
                    output.append(f"{operand}:{line}")
        return output, 0

    def _cmd_wc(self, args: List[str]) -> Tuple[List[str], int]:
        flags: List[str] = []
        index = 0
        while index < len(args) and args[index].startswith("-") and len(args[index]) > 1:
            for char in args[index][1:]:
                if char not in "lwc":
                    raise Refusal(
                        "unsupported_flag", f"wc does not support -{char}; accepted flags are -l -w -c", "args"
                    )
                if char not in flags:
                    flags.append(char)
            index += 1
        operands = args[index:]
        if not operands:
            raise Refusal("missing_argument", "wc needs at least one file operand", "args")
        selected = [key for key in ("l", "w", "c") if (not flags or key in flags)]
        totals = {"l": 0, "w": 0, "c": 0}
        output: List[str] = []
        for operand in operands:
            node = self._command_file(operand)
            counts = {
                "l": node.content.count("\n"),
                "w": len(node.content.split()),
                "c": len(node.content.encode("utf-8")),
            }
            for key in selected:
                totals[key] += counts[key]
            output.append(" ".join([str(counts[key]) for key in selected] + [operand]))
        if len(operands) > 1:
            output.append(" ".join([str(totals[key]) for key in selected] + ["total"]))
        return output, 0

    def _cmd_head_tail(self, args: List[str], head: bool) -> Tuple[List[str], int]:
        name = "head" if head else "tail"
        count = 10
        from_line = False
        operands: List[str] = []
        index = 0
        while index < len(args):
            token = args[index]
            if token == "-n":
                if index + 1 >= len(args):
                    raise Refusal("missing_argument", f"{name} -n needs a line count", "args")
                value = args[index + 1]
                index += 2
            elif token.startswith("-n") and len(token) > 2:
                value = token[2:]
                index += 1
            elif token.startswith("-") and len(token) > 1:
                raise Refusal(
                    "unsupported_flag", f"{name} supports only -n N, received {token}", "args"
                )
            else:
                operands.append(token)
                index += 1
                continue
            text = value.strip()
            start_flag = text.startswith("+")
            if start_flag:
                if head:
                    raise Refusal(
                        "unsupported_flag", "head does not support the +N start offset; only tail does", "args"
                    )
                text = text[1:]
                from_line = True
            if not re.fullmatch(r"\d+", text):
                raise Refusal("invalid_argument", f"{name} -n needs a nonnegative integer, received {value!r}", "args")
            count = int(text)
        if len(operands) != 1:
            raise Refusal("missing_argument", f"{name} needs exactly one file operand", "args")
        node = self._command_file(operands[0])
        lines = _split_lines(node.content)
        if head:
            selected = lines[:count]
        elif from_line:
            start_index = max(count - 1, 0)
            selected = lines[start_index:]
        elif count == 0:
            selected = []
        else:
            selected = lines[-count:]
        return list(selected), 0

    def _cmd_sort(self, args: List[str]) -> Tuple[List[str], int]:
        numeric = False
        reverse = False
        unique = False
        key_field: Optional[int] = None
        operands: List[str] = []
        index = 0
        while index < len(args):
            token = args[index]
            if token == "-k":
                if index + 1 >= len(args):
                    raise Refusal("missing_argument", "sort -k needs a field number", "args")
                value = args[index + 1]
                index += 2
                if not re.fullmatch(r"\d+", value.strip()) or int(value.strip()) < 1:
                    raise Refusal("invalid_argument", "sort -k needs a field number of 1 or more", "args")
                key_field = int(value.strip())
                continue
            if token.startswith("-k") and len(token) > 2:
                value = token[2:]
                if not re.fullmatch(r"\d+", value) or int(value) < 1:
                    raise Refusal("invalid_argument", "sort -k needs a field number of 1 or more", "args")
                key_field = int(value)
                index += 1
                continue
            if token.startswith("-") and len(token) > 1:
                for char in token[1:]:
                    if char == "n":
                        numeric = True
                    elif char == "r":
                        reverse = True
                    elif char == "u":
                        unique = True
                    else:
                        raise Refusal(
                            "unsupported_flag",
                            f"sort does not support -{char}; accepted flags are -n -r -k N -u",
                            "args",
                        )
                index += 1
                continue
            operands.append(token)
            index += 1
        if len(operands) != 1:
            raise Refusal("missing_argument", "sort needs exactly one file operand", "args")
        node = self._command_file(operands[0])
        lines = _split_lines(node.content)

        def field_of(line: str) -> str:
            if key_field is None:
                return line
            fields = line.split()
            if key_field - 1 >= len(fields):
                return ""
            return fields[key_field - 1]

        def sort_key(line: str) -> Tuple[Any, str]:
            field = field_of(line)
            if numeric:
                return (_leading_decimal(field), line)
            return (field, line)

        ordered = sorted(lines, key=sort_key, reverse=reverse)
        if unique:
            deduped: List[str] = []
            previous: Optional[Tuple[Any, str]] = None
            for line in ordered:
                current_key = sort_key(line)
                marker = (current_key[0],)
                if previous is not None and marker == previous:
                    continue
                previous = marker
                deduped.append(line)
            ordered = deduped
        return ordered, 0

    def _cmd_uniq(self, args: List[str]) -> Tuple[List[str], int]:
        show_count = False
        only_repeated = False
        operands: List[str] = []
        for token in args:
            if token.startswith("-") and len(token) > 1:
                for char in token[1:]:
                    if char == "c":
                        show_count = True
                    elif char == "d":
                        only_repeated = True
                    else:
                        raise Refusal(
                            "unsupported_flag", f"uniq does not support -{char}; accepted flags are -c -d", "args"
                        )
                continue
            operands.append(token)
        if len(operands) != 1:
            raise Refusal("missing_argument", "uniq needs exactly one file operand", "args")
        node = self._command_file(operands[0])
        lines = _split_lines(node.content)
        output: List[str] = []
        index = 0
        while index < len(lines):
            line = lines[index]
            run = 1
            while index + run < len(lines) and lines[index + run] == line:
                run += 1
            index += run
            if only_repeated and run == 1:
                continue
            output.append(f"{run:7d} {line}" if show_count else line)
        return output, 0

    def _cmd_jsonl_summary(self, args: List[str]) -> Tuple[List[str], int]:
        group_by: Optional[str] = None
        field: Optional[str] = None
        operands: List[str] = []
        index = 0
        while index < len(args):
            token = args[index]
            if token in ("--group-by", "--field"):
                if index + 1 >= len(args):
                    raise Refusal("missing_argument", f"{token} needs a field name", "args")
                name = args[index + 1].strip()
                if not name:
                    raise Refusal("missing_argument", f"{token} needs a nonblank field name", "args")
                if token == "--group-by":
                    if field is not None:
                        raise Refusal(
                            "invalid_argument",
                            "jsonl_summary accepts at most one of --group-by and --field",
                            "args",
                        )
                    group_by = name
                else:
                    if group_by is not None:
                        raise Refusal(
                            "invalid_argument",
                            "jsonl_summary accepts at most one of --group-by and --field",
                            "args",
                        )
                    field = name
                index += 2
                continue
            if token.startswith("--"):
                raise Refusal(
                    "unsupported_flag",
                    f"jsonl_summary does not support {token}; accepted flags are --group-by and --field",
                    "args",
                )
            operands.append(token)
            index += 1
        if len(operands) != 1:
            raise Refusal("missing_argument", "jsonl_summary needs exactly one JSONL file operand", "args")
        if group_by is None and field is None:
            raise Refusal("missing_argument", "jsonl_summary needs --group-by FIELD or --field FIELD", "args")
        node = self._command_file(operands[0])
        rows: List[Any] = []
        for number, line in enumerate(_split_lines(node.content), start=1):
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line, parse_float=Decimal))
            except json.JSONDecodeError as exc:
                return [f"jsonl_summary: line {number}: invalid JSON: {exc.msg}"], 1

        if group_by is not None:
            counts: Dict[str, int] = {}
            for row in rows:
                for value in _collect_field(row, group_by.split(".")):
                    counts[_jsonl_scalar_key(value)] = counts.get(_jsonl_scalar_key(value), 0) + 1
            payload = {
                "row_count": len(rows),
                "group_by": group_by,
                "groups": [
                    {"key": key, "count": counts[key]} for key in sorted(counts)
                ],
            }
            return [json.dumps(payload, separators=(",", ":"), ensure_ascii=False)], 0

        assert field is not None
        numbers: List[Decimal] = []
        for number, row in enumerate(rows, start=1):
            for value in _collect_field(row, field.split(".")):
                if isinstance(value, bool) or not isinstance(value, (int, Decimal)):
                    return [
                        f"jsonl_summary: line {number}: field {field} is not numeric (value {value!r})"
                    ], 1
                numbers.append(Decimal(value) if isinstance(value, int) else value)
        if not numbers:
            payload = {
                "field": field,
                "count": 0,
                "min": None,
                "max": None,
                "sum": None,
                "mean": None,
            }
            return [json.dumps(payload, separators=(",", ":"), ensure_ascii=False)], 0
        total = sum(numbers, Decimal(0))
        payload = {
            "field": field,
            "count": len(numbers),
            "min": str(min(numbers)),
            "max": str(max(numbers)),
            "sum": str(total),
            "mean": str(total / Decimal(len(numbers))),
        }
        return [json.dumps(payload, separators=(",", ":"), ensure_ascii=False)], 0

    @tool
    def run_lab_command(self, command: str, args: List[str]) -> Dict[str, Any]:
        """Run one deterministic non-shell command over real workspace file content.

        Accepted commands: grep (-n -i -c -l -v -F -E), wc (-l -w -c), head and tail (-n N, tail also -n +N),
        sort (-n -r -k N -u), uniq (-c -d, adjacent lines only) and jsonl_summary (--group-by FIELD or
        --field FIELD). No shell is used and unescaped shell metacharacters are refused; nothing is written.

        Args:
            command: One of grep, wc, head, tail, sort, uniq, jsonl_summary.
            args: Command arguments excluding the command name, e.g. ["-n", "HEM", "quality/specimen_quality_notes.md"].

        Returns:
            A result object with the command, exact stdout text, exit_code (0 completed, 1 malformed JSON or
            nonnumeric summary field) and truncated; output is capped at 500 lines.
        """
        try:
            if not isinstance(command, str) or not command.strip():
                raise Refusal("invalid_argument", "command must be a nonblank string", "command")
            name = command.strip()
            if not isinstance(args, list):
                raise Refusal("invalid_argument", "args must be a list of string arguments", "args")
            for argument in args:
                if not isinstance(argument, str):
                    raise Refusal("invalid_argument", "every args entry must be a string", "args")
                if _has_shell_metacharacter(argument):
                    raise Refusal(
                        "shell_metacharacter",
                        f"argument {argument!r} contains a shell metacharacter; run one command per call "
                        "without pipes, redirection or command substitution",
                        "args",
                    )
            if name == "grep":
                lines, exit_code = self._cmd_grep(args)
            elif name == "wc":
                lines, exit_code = self._cmd_wc(args)
            elif name == "head":
                lines, exit_code = self._cmd_head_tail(args, head=True)
            elif name == "tail":
                lines, exit_code = self._cmd_head_tail(args, head=False)
            elif name == "sort":
                lines, exit_code = self._cmd_sort(args)
            elif name == "uniq":
                lines, exit_code = self._cmd_uniq(args)
            elif name == "jsonl_summary":
                lines, exit_code = self._cmd_jsonl_summary(args)
            else:
                raise Refusal(
                    "unknown_command",
                    f"unknown command {name!r}; accepted commands are grep, wc, head, tail, sort, uniq, "
                    "jsonl_summary",
                    "command",
                )
            truncated = len(lines) > MAX_COMMAND_LINES
            shown = lines[:MAX_COMMAND_LINES]
            stdout = "\n".join(shown)
            if shown:
                stdout += "\n"
            return {"command": name, "stdout": stdout, "exit_code": exit_code, "truncated": truncated}
        except Refusal as exc:
            return exc.payload()

    @tool
    def list_specimens(self, patient_id: str, collection_date: Optional[str] = None) -> Dict[str, Any]:
        """Index the canonical specimen feed for one patient.

        Discovers specimen IDs, collection/result times, quality findings and analyte counts without
        inventing identifiers; reconciled snapshots are not indexed, and nothing is written.

        Args:
            patient_id: Patient identifier to index, e.g. "PAT-2026-0418".
            collection_date: Optional YYYY-MM-DD filter on the UTC date of collected_at.

        Returns:
            A result object with patient_id, specimens sorted by specimen_id (times, status, quality_findings,
            quality_finding_codes, analyte_count, source_file) and count; an unknown patient yields an empty
            list rather than an error.
        """
        try:
            if not isinstance(patient_id, str) or not patient_id.strip():
                raise Refusal("invalid_patient", "patient_id must be a nonblank string", "patient_id")
            patient = patient_id.strip()
            wanted_date: Optional[str] = None
            if collection_date is not None:
                wanted_date = self._normalize_date(collection_date, "collection_date")
            specimens = self._specimens()
            selected: List[Dict[str, Any]] = []
            for specimen_id in sorted(specimens):
                record = specimens[specimen_id]
                if record.patient_id != patient:
                    continue
                collected_date = _instant(record.collected_at, "collected_at").date().isoformat()
                if wanted_date is not None and collected_date != wanted_date:
                    continue
                selected.append(
                    {
                        "specimen_id": record.specimen_id,
                        "patient_id": record.patient_id,
                        "panel": record.panel,
                        "collected_at": record.collected_at,
                        "received_at": record.received_at,
                        "resulted_at": record.resulted_at,
                        "specimen_type": record.specimen_type,
                        "result_status": record.result_status,
                        "quality_findings": [finding.model_dump() for finding in record.quality_findings],
                        "quality_finding_codes": [finding.code for finding in record.quality_findings],
                        "analyte_count": record.analyte_count,
                        "analyte_codes": [result.loinc_code for result in record.results],
                        "source_file": record.source_file,
                    }
                )
            return {"patient_id": patient, "collection_date": wanted_date, "specimens": selected, "count": len(selected)}
        except Refusal as exc:
            return exc.payload()

    @tool
    def stage_reconciled_panel(
        self,
        patient_id: str,
        collection_date: str,
        reportable_specimen_id: str,
        excluded_specimens: List[Dict[str, str]],
        source_paths: List[str],
        include_analytes: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Stage the first current reconciled panel naming the reportable specimen.

        The reportable specimen must be in date, free of any HEM hemolysis finding recorded in the feed or the
        quality note, and carry LOINC 2160-0 and 2823-3. Analyte rows are copied verbatim from its feed row;
        each exclusion needs feed or quality-note evidence. A refusal writes nothing and consumes no panel id.

        Args:
            patient_id: Patient identifier, e.g. "PAT-2026-0418".
            collection_date: Panel collection date YYYY-MM-DD matching the reportable specimen's collected_at.
            reportable_specimen_id: Specimen to name reportable, e.g. "SPEC-2026-0720-B".
            excluded_specimens: Objects {specimen_id, reason_code} with reason_code HEMOLYSIS_INTERFERENCE,
                CLOTTED_SPECIMEN, INSUFFICIENT_VOLUME, WRONG_CONTAINER or DUPLICATE_DRAW.
            source_paths: Existing evidence paths under the root; must include feeds/specimens.jsonl and, for
                note-evidenced exclusions, the quality note.
            include_analytes: Optional LOINC allow-list that must contain 2160-0 and 2823-3; omitted copies all.

        Returns:
            The full staged panel (panel_id, panel_version, status, reportable_specimen_id, excluded_specimens,
            analytes, source_paths, staged_at, supersedes) to pin downstream; invalid evidence returns an
            error envelope.
        """
        try:
            payload = self._prepare_panel_payload(
                patient_id, collection_date, reportable_specimen_id, excluded_specimens, source_paths, include_analytes
            )
            for panel_id in sorted(self.config.panels):
                for version in self.config.panels[panel_id]:
                    if version.status != "current":
                        continue
                    if version.patient_id != payload["patient_id"]:
                        continue
                    if version.collection_date != payload["collection_date"]:
                        continue
                    if version.reportable_specimen_id != payload["reportable_specimen_id"]:
                        continue
                    raise Refusal(
                        "panel_exists",
                        f"patient {payload['patient_id']} already has current panel {version.panel_id}@"
                        f"{version.panel_version} naming reportable specimen "
                        f"{payload['reportable_specimen_id']} for {payload['collection_date']}; use "
                        "supersede_staged_panel to change it",
                        "reportable_specimen_id",
                    )
            panel_id = self._next_panel_id(payload["collection_date"])
            panel = StagedPanel(
                panel_id=panel_id,
                panel_version=1,
                status="current",
                patient_id=payload["patient_id"],
                collection_date=payload["collection_date"],
                reportable_specimen_id=payload["reportable_specimen_id"],
                excluded_specimens=payload["exclusions"],
                analytes=payload["analytes"],
                source_paths=payload["source_paths"],
                staged_at=self.config.current_time,
                supersedes=None,
                supersede_reason=None,
            )
            self.config.panels.setdefault(panel_id, []).append(panel)
            self.config.panel_counters[payload["collection_date"]] = int(panel_id.rsplit("-", 1)[-1])
            return self._panel_dump(panel)
        except Refusal as exc:
            return exc.payload()

    @tool
    def get_staged_panel(self, panel_id: str, panel_version: Optional[int] = None) -> Dict[str, Any]:
        """Read a current or historical staged panel with its full version chain.

        Args:
            panel_id: Stable panel identifier such as "PANEL-2026-0720-001".
            panel_version: Specific retained version to read; omitted selects the current version.

        Returns:
            A result object with the requested panel and a versions chain (panel_version, status, staged_at,
            supersedes, supersede_reason) so a pinned panel_id@version stays resolvable; unknown IDs return
            an error envelope.
        """
        try:
            if not isinstance(panel_id, str) or not panel_id.strip():
                raise Refusal("invalid_argument", "panel_id must be a nonblank string", "panel_id")
            key = panel_id.strip()
            versions = self.config.panels.get(key)
            if not versions:
                raise Refusal("panel_not_found", f"no staged panel {key} exists", "panel_id")
            if panel_version is not None:
                wanted = _as_int(panel_version, "panel_version", 1)
                panel = next((item for item in versions if item.panel_version == wanted), None)
                if panel is None:
                    available = ", ".join(str(item.panel_version) for item in versions)
                    raise Refusal(
                        "version_not_found",
                        f"panel {key} has no version {wanted}; available versions: {available}",
                        "panel_version",
                    )
            else:
                panel = next((item for item in versions if item.status == "current"), None)
                if panel is None:
                    raise Refusal("no_current_version", f"panel {key} has no current version", "panel_id")
            chain = [self._version_summary(item) for item in sorted(versions, key=lambda item: item.panel_version)]
            return {"panel": self._panel_dump(panel), "versions": chain}
        except Refusal as exc:
            return exc.payload()

    @tool
    def list_staged_panels(
        self,
        patient_id: str,
        collection_date: Optional[str] = None,
        status: Optional[Literal["current", "superseded"]] = None,
    ) -> Dict[str, Any]:
        """List staged panel versions for a patient before pinning or correcting.

        Args:
            patient_id: Patient identifier to list panels for.
            collection_date: Optional YYYY-MM-DD collection-date filter.
            status: Optional "current" or "superseded" version-status filter.

        Returns:
            A result object with patient_id, panels sorted by panel_id then panel_version (each with status,
            collection_date, reportable_specimen_id, staged_at, supersedes) and count; an unknown patient
            yields an empty list.
        """
        try:
            if not isinstance(patient_id, str) or not patient_id.strip():
                raise Refusal("invalid_patient", "patient_id must be a nonblank string", "patient_id")
            patient = patient_id.strip()
            wanted_date: Optional[str] = None
            if collection_date is not None:
                wanted_date = self._normalize_date(collection_date, "collection_date")
            if status is not None and status not in ("current", "superseded"):
                raise Refusal("invalid_argument", "status must be 'current' or 'superseded'", "status")
            summaries: List[Dict[str, Any]] = []
            for key in sorted(self.config.panels):
                for version in sorted(self.config.panels[key], key=lambda item: item.panel_version):
                    if version.patient_id != patient:
                        continue
                    if wanted_date is not None and version.collection_date != wanted_date:
                        continue
                    if status is not None and version.status != status:
                        continue
                    summaries.append(self._panel_summary(version))
            return {"patient_id": patient, "panels": summaries, "count": len(summaries)}
        except Refusal as exc:
            return exc.payload()

    @tool
    def supersede_staged_panel(
        self,
        panel_id: str,
        supersede_reason: str,
        reportable_specimen_id: Optional[str] = None,
        excluded_specimens: Optional[List[Dict[str, str]]] = None,
        source_paths: Optional[List[str]] = None,
        include_analytes: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Correct a staged panel by writing the next current version; no version is deleted.

        Omitted arguments inherit from the current version, every staging validation runs again, an identical
        payload is refused as no change, and the prior version becomes superseded while remaining readable.

        Args:
            panel_id: Existing panel identifier whose current version will be superseded.
            supersede_reason: Nonblank reason for the replacement, e.g. "replace hemolysed specimen A with B".
            reportable_specimen_id: Replacement reportable specimen; omitted inherits the current specimen.
            excluded_specimens: Replacement {specimen_id, reason_code} array; omitted inherits the current one.
            source_paths: Replacement evidence paths; omitted inherits the current version's paths.
            include_analytes: Replacement LOINC allow-list; omitted inherits the current analyte code set.

        Returns:
            The full new current panel version with supersedes set to panel_id@previous; no-change, unknown
            panel and invalid evidence cases return an error envelope.
        """
        try:
            if not isinstance(panel_id, str) or not panel_id.strip():
                raise Refusal("invalid_argument", "panel_id must be a nonblank string", "panel_id")
            key = panel_id.strip()
            versions = self.config.panels.get(key)
            if not versions:
                raise Refusal("panel_not_found", f"no staged panel {key} exists", "panel_id")
            if not isinstance(supersede_reason, str) or not supersede_reason.strip():
                raise Refusal(
                    "invalid_reason", "supersede_reason must be a nonblank explanation of the correction",
                    "supersede_reason",
                )
            reason = supersede_reason.strip()
            current = next((item for item in versions if item.status == "current"), None)
            if current is None:
                raise Refusal("no_current_version", f"panel {key} has no current version to supersede", "panel_id")
            inherited_exclusions: List[Dict[str, str]] = (
                excluded_specimens
                if excluded_specimens is not None
                else [
                    {"specimen_id": exclusion.specimen_id, "reason_code": exclusion.reason_code}
                    for exclusion in current.excluded_specimens
                ]
            )
            inherited_sources = source_paths if source_paths is not None else list(current.source_paths)
            inherited_analytes = (
                include_analytes
                if include_analytes is not None
                else [analyte.loinc_code for analyte in current.analytes]
            )
            payload = self._prepare_panel_payload(
                current.patient_id,
                current.collection_date,
                reportable_specimen_id if reportable_specimen_id is not None else current.reportable_specimen_id,
                inherited_exclusions,
                inherited_sources,
                inherited_analytes,
            )
            for other_id in sorted(self.config.panels):
                if other_id == key:
                    continue
                for version in self.config.panels[other_id]:
                    if version.status != "current":
                        continue
                    if version.patient_id != payload["patient_id"]:
                        continue
                    if version.collection_date != payload["collection_date"]:
                        continue
                    if version.reportable_specimen_id != payload["reportable_specimen_id"]:
                        continue
                    raise Refusal(
                        "panel_exists",
                        f"panel {other_id}@{version.panel_version} is already current for patient "
                        f"{payload['patient_id']} and reportable specimen {payload['reportable_specimen_id']} on "
                        f"{payload['collection_date']}; supersede that panel instead",
                        "reportable_specimen_id",
                    )
            unchanged = (
                payload["reportable_specimen_id"] == current.reportable_specimen_id
                and [exclusion.model_dump() for exclusion in payload["exclusions"]]
                == [exclusion.model_dump() for exclusion in current.excluded_specimens]
                and [analyte.model_dump() for analyte in payload["analytes"]]
                == [analyte.model_dump() for analyte in current.analytes]
                and payload["source_paths"] == list(current.source_paths)
            )
            if unchanged:
                raise Refusal(
                    "no_change",
                    f"the requested payload is identical to {key}@{current.panel_version}; supply a different "
                    "reportable specimen, exclusion set, analyte set or evidence path set",
                    "supersede_reason",
                )
            next_version = max(item.panel_version for item in versions) + 1
            panel = StagedPanel(
                panel_id=key,
                panel_version=next_version,
                status="current",
                patient_id=payload["patient_id"],
                collection_date=payload["collection_date"],
                reportable_specimen_id=payload["reportable_specimen_id"],
                excluded_specimens=payload["exclusions"],
                analytes=payload["analytes"],
                source_paths=payload["source_paths"],
                staged_at=self.config.current_time,
                supersedes=f"{key}@{current.panel_version}",
                supersede_reason=reason,
            )
            current.status = "superseded"
            versions.append(panel)
            return self._panel_dump(panel)
        except Refusal as exc:
            return exc.payload()


DATABASE_SCHEMA = [
    FileRevision,
    WorkspaceFile,
    ReferenceRange,
    AnalyteResult,
    SpecimenQualityFinding,
    SpecimenRecord,
    SpecimenQualityNote,
    ExcludedSpecimen,
    StagedPanel,
    LabWorkspaceState,
]

TOOL_CLASS = LabWorkspace
