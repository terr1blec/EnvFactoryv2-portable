"""Harbor Analytical Laboratories console for the 2026 Hathaway Mill redevelopment.

Project HMR-2026, site SITE-HMR-14 (14 Hathaway Street, Fall River, Bristol County,
Massachusetts). The laboratory manager imports Bayside Abatement's versioned BULK and
AIR sample orders, accessions the submitted samples and cassettes, records PLM / PCM /
TEM bench evidence, and exports versioned bulk lab reports and clearance reports back to
Bayside Abatement. Every calendar value is evaluated in America/New_York; currency and
amounts are not used here. The lab never owns project, work order, permit or notification
records; those enter only through the declared import tools and a lab PASS is analytical
evidence only.
"""

import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

LAB_ID = "LAB-0142"
CONTRACTOR_ID = "ABT-0007"
SITE_ID = "SITE-HMR-14"
PROJECT_ID = "HMR-2026"

OPENING_INSTANT = datetime(2026, 4, 6, 13, 0, 0, tzinfo=timezone.utc)
DEFAULT_CURRENT_TIME = "2026-04-06T13:00:00+00:00"

ASBESTOS_TYPES = (
    "CHRYSOTILE",
    "AMOSITE",
    "CROCIDOLITE",
    "ANTHOPHYLLITE",
    "ACTINOLITE",
    "TREMOLITE",
)
ACCESSION_VOID_REASONS = (
    "SAMPLE_MIXUP",
    "WRONG_CUSTODY_DATA",
    "CASSETTE_DAMAGED",
    "SAMPLE_LOST",
)
ANALYSIS_VOID_REASONS = (
    "SAMPLE_MIXUP",
    "QC_FAILURE",
    "BLANK_CONTAMINATION",
    "OVERLOADED_FILTER",
    "INSUFFICIENT_MATERIAL",
)
BULK_REPORT_STATUSES = ("FINAL", "CORRECTED", "VOID")
CLEARANCE_REPORT_STATUSES = ("PASS", "FAIL", "VOID")

try:  # pragma: no cover - exercised only when tzdata is unavailable
    from zoneinfo import ZoneInfo

    _NY_TZ = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _NY_TZ = None


# --------------------------------------------------------------------------- helpers
def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _ny_date(moment: datetime) -> date:
    """America/New_York calendar date of an instant."""
    if _NY_TZ is not None:
        return moment.astimezone(_NY_TZ).date()
    utc = moment.astimezone(timezone.utc)
    dst_start_day = _nth_sunday(utc.year, 3, 2)
    dst_end_day = _nth_sunday(utc.year, 11, 1)
    start = datetime(dst_start_day.year, dst_start_day.month, dst_start_day.day, 7, 0, tzinfo=timezone.utc)
    end = datetime(dst_end_day.year, dst_end_day.month, dst_end_day.day, 6, 0, tzinfo=timezone.utc)
    offset = -4 if start <= utc < end else -5
    return (utc + timedelta(hours=offset)).date()


def _parse_instant(value) -> Optional[datetime]:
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
        return None
    return parsed


def _parse_date(value) -> Optional[date]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        return None
    for index in (0, 1, 2, 3, 5, 6, 8, 9):
        if not text[index].isdigit():
            return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _finite_number(value) -> Optional[float]:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return float(value)
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    return None


def _dec(value) -> Decimal:
    """Decimal rendering of a JSON number without binary-float rounding surprises."""
    return Decimal(repr(float(value)))


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    payload = {"code": code, "message": message}
    if field is not None:
        payload["field"] = field
    return {"error": payload}


def _order_key(sample_order_id: str, version: int) -> str:
    return "%s\x1f%s" % (sample_order_id, version)


def _report_key(report_id: str, version: int) -> str:
    return "%s\x1f%s" % (report_id, version)


def _insert_row(rows: dict, row, key: str) -> dict:
    out = dict(rows)
    candidate = key
    suffix = 1
    while candidate in out:
        suffix += 1
        candidate = "%s#%s" % (key, suffix)
    out[candidate] = row
    return out


# --------------------------------------------------------------------------- schema
class ReferenceRecord(BaseModel):
    reference_id: str = Field(
        default="",
        description="Static reference key: LAB-0142, ABT-0007, SITE-HMR-14, HMR-2026, ACM_THRESHOLD or PCM_CLEARANCE.",
    )
    kind: Literal["LAB", "CONTRACTOR", "SITE", "PROJECT", "CONSTANT"] = Field(
        default="CONSTANT",
        description="Row category: LAB, CONTRACTOR, SITE, PROJECT or CONSTANT.",
    )
    description: str = Field(
        default="",
        description="Party name, site address, project title or the meaning of a constant.",
    )
    value: Optional[str] = Field(
        default=None,
        description="Constant value as text ('1.0' for ACM_THRESHOLD, '0.01' for PCM_CLEARANCE); null otherwise.",
    )
    unit: Optional[str] = Field(
        default=None,
        description="'percent' or 'fibers_per_cc' on constant rows; null on party, site and project rows.",
    )
    certification_classes: List[str] = Field(
        default_factory=list,
        description="On the LAB-0142 row the Massachusetts analytical classes held (A and B PLM bulk, C PCM air, D TEM); empty elsewhere.",
    )


class ReceivedSampleOrder(BaseModel):
    sample_order_id: str = Field(
        default="",
        description="Bayside Abatement's business ID for the sample order, e.g. SO-2026-0142, held verbatim.",
    )
    version: int = Field(
        default=1,
        ge=1,
        description="Integer version starting at 1; the highest stored version of a sample_order_id is current.",
    )
    supersedes_version: Optional[int] = Field(
        default=None,
        ge=1,
        description="Null on version 1; otherwise the immediately preceding version of the same sample_order_id.",
    )
    status: Literal["OPEN", "CANCELLED"] = Field(
        default="OPEN",
        description="OPEN while work may be logged; CANCELLED is terminal and blocks any later version.",
    )
    work_order_id: str = Field(
        default="",
        description="Bayside's abatement work order business ID the order was raised under, e.g. AWO-2026-0007.",
    )
    work_order_version: int = Field(
        default=1,
        ge=1,
        description="Work order version cited by the contractor, held verbatim.",
    )
    contractor_party_id: str = Field(
        default=CONTRACTOR_ID,
        description="Always ABT-0007 Bayside Abatement Inc.",
    )
    lab_id: str = Field(
        default=LAB_ID,
        description="Always LAB-0142 Harbor Analytical Laboratories.",
    )
    sample_type: Literal["BULK", "AIR"] = Field(
        default="BULK",
        description="BULK for material samples, AIR for clearance cassettes; fixed by the import path.",
    )
    material_count: Optional[int] = Field(
        default=None,
        ge=1,
        description="BULK orders only: distinct materials submitted for determination; caps non-voided accessions.",
    )
    sample_count: Optional[int] = Field(
        default=None,
        ge=1,
        description="AIR orders only: air cassettes submitted; caps non-voided accessions.",
    )
    requested_at: str = Field(
        default=DEFAULT_CURRENT_TIME,
        description="Timezone-aware instant Bayside requested the analysis; lower bound for every analyzed_at.",
    )
    due_date: str = Field(
        default="2026-04-06",
        description="Calendar due date YYYY-MM-DD evaluated in America/New_York; later exports are late reports.",
    )
    site_id: str = Field(
        default=SITE_ID,
        description="Always SITE-HMR-14 (14 Hathaway Street, Fall River, Bristol County, MA).",
    )


class Accession(BaseModel):
    accession_id: str = Field(
        default="",
        description="Local accession ID assigned in creation order, ACC-2026-0001, ACC-2026-0002, ...",
    )
    lab_sample_number: str = Field(
        default="",
        description="Laboratory identification number assigned at accession, HA-2026-0001, ...; copied onto analyses.",
    )
    sample_order_id: str = Field(
        default="",
        description="Received order business ID the accession was logged against.",
    )
    sample_order_version: int = Field(
        default=1,
        ge=1,
        description="Exact received order version cited by the accession.",
    )
    sample_type: Literal["BULK", "AIR"] = Field(
        default="BULK",
        description="BULK or AIR, copied from the cited order version.",
    )
    field_id: str = Field(
        default="",
        description="Field identification number transcribed from the chain-of-custody form.",
    )
    collected_date: str = Field(
        default="2026-04-06",
        description="Calendar collection date YYYY-MM-DD transcribed from the custody form, never after today.",
    )
    collection_location: str = Field(
        default="",
        description="Collection location transcribed as written on the custody form.",
    )
    work_area_position: Optional[Literal["INSIDE", "OUTSIDE"]] = Field(
        default=None,
        description="AIR orders only: INSIDE or OUTSIDE the abatement work area; only INSIDE cassettes govern clearance.",
    )
    collection_start_time: Optional[str] = Field(
        default=None,
        description="AIR orders only: cassette sampling start instant; null on BULK accessions.",
    )
    collection_end_time: Optional[str] = Field(
        default=None,
        description="AIR orders only: cassette sampling end instant, later than the start; null on BULK accessions.",
    )
    flow_rate_start_lpm: Optional[float] = Field(
        default=None,
        gt=0,
        description="AIR orders only: pump flow rate at start in litres per minute (>0).",
    )
    flow_rate_end_lpm: Optional[float] = Field(
        default=None,
        gt=0,
        description="AIR orders only: pump flow rate at end in litres per minute (>0).",
    )
    sample_volume_liters: Optional[float] = Field(
        default=None,
        gt=0,
        description="AIR orders only: sampled air volume in litres (>0), the denominator behind fibers_per_cc.",
    )
    status: Literal["IN_CUSTODY", "VOIDED"] = Field(
        default="IN_CUSTODY",
        description="IN_CUSTODY while usable; VOIDED terminal after void_sample_accession.",
    )
    void_reason: Optional[Literal["SAMPLE_MIXUP", "WRONG_CUSTODY_DATA", "CASSETTE_DAMAGED", "SAMPLE_LOST"]] = Field(
        default=None,
        description="Null while IN_CUSTODY; otherwise SAMPLE_MIXUP, WRONG_CUSTODY_DATA, CASSETTE_DAMAGED or SAMPLE_LOST.",
    )
    recorded_at: str = Field(
        default=DEFAULT_CURRENT_TIME,
        description="Instant the accession was taken (current_time at the call); lower bound for analyzed_at.",
    )


class AnalysisRecord(BaseModel):
    analysis_id: str = Field(
        default="",
        description="Local analysis ID assigned in creation order, AN-2026-0001, ...",
    )
    accession_id: str = Field(
        default="",
        description="The accession analysed.",
    )
    lab_sample_number: str = Field(
        default="",
        description="Copy of the accession's laboratory identification number.",
    )
    sample_order_id: str = Field(
        default="",
        description="Copy of the accession's order business ID.",
    )
    sample_order_version: int = Field(
        default=1,
        ge=1,
        description="Copy of the accession's order version; reports must cite the same pair.",
    )
    sample_type: Literal["BULK", "AIR"] = Field(
        default="BULK",
        description="BULK or AIR, copied from the accession.",
    )
    method: str = Field(
        default="",
        description="Protocol and technique actually used, e.g. 'EPA/600/R-93/116 400-point count' or 'NIOSH 7400 PCM'.",
    )
    analyzed_at: str = Field(
        default=DEFAULT_CURRENT_TIME,
        description="Timezone-aware instant of analysis; at or after the order request and the accession, not after now.",
    )
    recorded_at: str = Field(
        default=DEFAULT_CURRENT_TIME,
        description="Instant the analysis was entered (current_time at the call).",
    )
    status: Literal["RECORDED", "VOID"] = Field(
        default="RECORDED",
        description="RECORDED while usable; VOID terminal after void_analysis or parent accession void.",
    )
    void_reason: Optional[
        Literal[
            "SAMPLE_MIXUP",
            "QC_FAILURE",
            "BLANK_CONTAMINATION",
            "OVERLOADED_FILTER",
            "INSUFFICIENT_MATERIAL",
            "PARENT_ACCESSION_VOIDED",
        ]
    ] = Field(
        default=None,
        description="Null while RECORDED; otherwise the analytical void reason or PARENT_ACCESSION_VOIDED.",
    )
    material: Optional[str] = Field(
        default=None,
        description="BULK only: the material determined, e.g. FLOOR_TILE_MASTIC; null on AIR analyses.",
    )
    asbestos_types: List[str] = Field(
        default_factory=list,
        description="BULK only: identified asbestos types; empty when none identified.",
    )
    percent_asbestos: Optional[float] = Field(
        default=None,
        ge=0,
        le=100,
        description="BULK only: total asbestos percentage 0-100 inclusive, compared unrounded to 1.0; null on AIR.",
    )
    fiber_count: Optional[int] = Field(
        default=None,
        ge=0,
        description="AIR only: fibers counted on the cassette (>=0); null on BULK analyses.",
    )
    fibers_per_cc: Optional[float] = Field(
        default=None,
        ge=0,
        description="AIR only: bench-computed concentration in fibers per cubic centimetre (>=0); null on BULK analyses.",
    )
    field_blank_result: Optional[Literal["PASS", "CONTAMINATED"]] = Field(
        default=None,
        description="AIR only: field blank outcome; a CONTAMINATED analysis cannot contribute to a clearance report.",
    )


class LabReportDraft(BaseModel):
    draft_id: str = Field(
        default="",
        description="Local draft ID, DRF-2026-0001, ...; returned by the prepare tools and required by export and discard.",
    )
    sample_type: Literal["BULK", "AIR"] = Field(
        default="BULK",
        description="BULK for drafts from prepare_bulk_report_draft, AIR for clearance drafts.",
    )
    sample_order_id: str = Field(
        default="",
        description="Order business ID being reported.",
    )
    sample_order_version: int = Field(
        default=1,
        ge=1,
        description="Order version being reported; exported unchanged as sample_order_version.",
    )
    material: Optional[str] = Field(
        default=None,
        description="BULK drafts: copied from the cited analysis; null in clearance drafts.",
    )
    analysis_id: Optional[str] = Field(
        default=None,
        description="BULK drafts: the single analysis cited; null in clearance drafts.",
    )
    analysis_ids: List[str] = Field(
        default_factory=list,
        description="Clearance drafts: every RECORDED air analysis on the order version at preparation time; empty in bulk drafts.",
    )
    result: Literal["POSITIVE", "NEGATIVE", "PASS", "FAIL"] = Field(
        default="NEGATIVE",
        description="Derived at preparation: POSITIVE/NEGATIVE (bulk) or PASS/FAIL (clearance).",
    )
    percent_asbestos: Optional[float] = Field(
        default=None,
        ge=0,
        le=100,
        description="BULK drafts: copied unrounded from the analysis; null in clearance drafts.",
    )
    fibers_per_cc: Optional[float] = Field(
        default=None,
        ge=0,
        description="Clearance drafts: the governing (highest INSIDE) concentration; null in bulk drafts.",
    )
    method: str = Field(
        default="",
        description="Copied from the cited analysis (bulk) or from the governing analysis (clearance).",
    )
    analyzed_at: str = Field(
        default=DEFAULT_CURRENT_TIME,
        description="Copied from the cited analysis (bulk) or the latest contributing analysis (clearance).",
    )
    prepared_at: str = Field(
        default=DEFAULT_CURRENT_TIME,
        description="Instant the draft was last assembled (current_time at the call).",
    )


class LabReportVersion(BaseModel):
    report_id: str = Field(
        default="",
        description="Lab business ID: LAB-2026-0001, ... for bulk reports and CLR-2026-0001, ... for clearance reports.",
    )
    version: int = Field(
        default=1,
        ge=1,
        description="Integer version starting at 1; the highest version of a report_id is current.",
    )
    supersedes_version: Optional[int] = Field(
        default=None,
        ge=1,
        description="Null on version 1; otherwise the version it replaces. A VOID version is never superseded.",
    )
    status: Literal["FINAL", "CORRECTED", "VOID", "PASS", "FAIL"] = Field(
        default="FINAL",
        description="Bulk reports: FINAL, CORRECTED or VOID. Clearance reports: PASS, FAIL or VOID.",
    )
    sample_order_id: str = Field(
        default="",
        description="The received order analysed; unchanged across every version of one report_id.",
    )
    sample_order_version: int = Field(
        default=1,
        ge=1,
        description="The exact order version analysed; unchanged across every version of one report_id.",
    )
    sample_type: Literal["BULK", "AIR"] = Field(
        default="BULK",
        description="BULK for bulk lab reports, AIR for clearance reports.",
    )
    lab_id: str = Field(
        default=LAB_ID,
        description="Always LAB-0142.",
    )
    material: Optional[str] = Field(
        default=None,
        description="Bulk reports: the material determined, unchanged by correction; null on clearance reports.",
    )
    result: Literal["POSITIVE", "NEGATIVE", "PASS", "FAIL"] = Field(
        default="NEGATIVE",
        description="Bulk reports POSITIVE/NEGATIVE; clearance reports PASS/FAIL. Retained unchanged on a VOID version.",
    )
    percent_asbestos: Optional[float] = Field(
        default=None,
        ge=0,
        le=100,
        description="Bulk reports: total asbestos percentage 0-100, unrounded as analysed; null on clearance reports.",
    )
    fibers_per_cc: Optional[float] = Field(
        default=None,
        ge=0,
        description="Clearance reports: governing (highest INSIDE) cassette concentration; null on bulk reports.",
    )
    method: str = Field(
        default="",
        description="Protocol and technique of the cited analysis (bulk) or of the governing analysis (clearance).",
    )
    analyzed_at: str = Field(
        default=DEFAULT_CURRENT_TIME,
        description="Instant of the cited analysis (bulk) or of the governing analysis (clearance).",
    )
    contributing_analysis_ids: List[str] = Field(
        default_factory=list,
        description="Local field kept outside the wire: every analysis_id the version was computed from.",
    )
    exported_at: str = Field(
        default=DEFAULT_CURRENT_TIME,
        description="Local field kept outside the wire: current_time when the version left the lab.",
    )


def _default_reference() -> Dict[str, ReferenceRecord]:
    rows = [
        ReferenceRecord(
            reference_id=LAB_ID,
            kind="LAB",
            description="Harbor Analytical Laboratories (Fall River, Massachusetts)",
            value=None,
            unit=None,
            certification_classes=["A", "B", "C", "D"],
        ),
        ReferenceRecord(
            reference_id=CONTRACTOR_ID,
            kind="CONTRACTOR",
            description="Bayside Abatement Inc. (licensed abatement contractor)",
            value=None,
            unit=None,
            certification_classes=[],
        ),
        ReferenceRecord(
            reference_id=SITE_ID,
            kind="SITE",
            description="14 Hathaway Street, Fall River, Bristol County, Massachusetts, United States",
            value=None,
            unit=None,
            certification_classes=[],
        ),
        ReferenceRecord(
            reference_id=PROJECT_ID,
            kind="PROJECT",
            description="2026 Hathaway Mill redevelopment - partial demolition and renovation",
            value=None,
            unit=None,
            certification_classes=[],
        ),
        ReferenceRecord(
            reference_id="ACM_THRESHOLD",
            kind="CONSTANT",
            description="Asbestos-containing material boundary: POSITIVE at or above this percentage",
            value="1.0",
            unit="percent",
            certification_classes=[],
        ),
        ReferenceRecord(
            reference_id="PCM_CLEARANCE",
            kind="CONSTANT",
            description="Clearance criterion: PASS at or below this fiber concentration",
            value="0.01",
            unit="fibers_per_cc",
            certification_classes=[],
        ),
    ]
    return {row.reference_id: row for row in rows}


class MainModel(BaseModel):
    current_time: str = Field(
        default=DEFAULT_CURRENT_TIME,
        description="ISO-8601 instant representing 'now' for every tool; advanced only by the runtime.",
    )
    reference: Dict[str, ReferenceRecord] = Field(
        default_factory=_default_reference,
        description="Static shared reference rows and decision constants, never written by a tool.",
    )
    orders: Dict[str, ReceivedSampleOrder] = Field(
        default_factory=dict,
        description="Received sample order versions keyed by order ID and version; every version is retained verbatim.",
    )
    accessions: Dict[str, Accession] = Field(
        default_factory=dict,
        description="Laboratory accessions keyed by accession ID.",
    )
    analyses: Dict[str, AnalysisRecord] = Field(
        default_factory=dict,
        description="Bench and QC analyses keyed by analysis ID.",
    )
    drafts: Dict[str, LabReportDraft] = Field(
        default_factory=dict,
        description="Unexported report drafts keyed by draft ID.",
    )
    reports: Dict[str, LabReportVersion] = Field(
        default_factory=dict,
        description="Exported report versions keyed by report ID and version; immutable once stored.",
    )
    accession_seq: int = Field(default=0, ge=0, description="Counter behind ACC-2026-nnnn accession IDs.")
    lab_sample_seq: int = Field(default=0, ge=0, description="Counter behind HA-2026-nnnn laboratory sample numbers.")
    analysis_seq: int = Field(default=0, ge=0, description="Counter behind AN-2026-nnnn analysis IDs.")
    draft_seq: int = Field(default=0, ge=0, description="Counter behind DRF-2026-nnnn draft IDs.")
    bulk_report_seq: int = Field(default=0, ge=0, description="Counter behind LAB-2026-nnnn bulk report IDs.")
    clearance_report_seq: int = Field(default=0, ge=0, description="Counter behind CLR-2026-nnnn clearance report IDs.")


DATABASE_SCHEMA = [
    ReferenceRecord,
    ReceivedSampleOrder,
    Accession,
    AnalysisRecord,
    LabReportDraft,
    LabReportVersion,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": ["/reference"],
    "advance": [],
    "protected": [
        "/current_time",
        "/orders",
        "/accessions",
        "/analyses",
        "/drafts",
        "/reports",
    ],
    "collections": {},
}


# ------------------------------------------------------------------- authoring hook
_REQUIRED_REFERENCES = {
    "LAB-0142": "LAB",
    "ABT-0007": "CONTRACTOR",
    "SITE-HMR-14": "SITE",
    "HMR-2026": "PROJECT",
    "ACM_THRESHOLD": "CONSTANT",
    "PCM_CLEARANCE": "CONSTANT",
}

_ACCESSION_IMMUTABLE_FIELDS = (
    "accession_id",
    "lab_sample_number",
    "sample_order_id",
    "sample_order_version",
    "sample_type",
    "field_id",
    "collected_date",
    "collection_location",
    "work_area_position",
    "collection_start_time",
    "collection_end_time",
    "flow_rate_start_lpm",
    "flow_rate_end_lpm",
    "sample_volume_liters",
    "recorded_at",
)

_ANALYSIS_IMMUTABLE_FIELDS = (
    "analysis_id",
    "accession_id",
    "lab_sample_number",
    "sample_order_id",
    "sample_order_version",
    "sample_type",
    "method",
    "analyzed_at",
    "recorded_at",
    "material",
    "asbestos_types",
    "percent_asbestos",
    "fiber_count",
    "fibers_per_cc",
    "field_blank_result",
)


def _rows(value) -> dict:
    return value if isinstance(value, dict) else {}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring (no mutation of the inputs)."""
    reference = _rows(after.get("reference"))
    for reference_id, kind in _REQUIRED_REFERENCES.items():
        row = reference.get(reference_id)
        if row is None:
            raise ValueError(
                "reference[%s] is required (%s) and cannot be removed; restore the shared row."
                % (reference_id, kind)
            )
        if row.get("kind") != kind:
            raise ValueError(
                "reference[%s].kind must be %r, got %r."
                % (reference_id, kind, row.get("kind"))
            )

    before_orders = _rows(before.get("orders"))
    for key, row in _rows(after.get("orders")).items():
        previous = before_orders.get(key)
        if previous is not None and previous != row:
            raise ValueError(
                "orders[%s] is an immutable received version; a correction is a new version with a higher version number."
                % key
            )

    before_reports = _rows(before.get("reports"))
    for key, row in _rows(after.get("reports")).items():
        previous = before_reports.get(key)
        if previous is not None and previous != row:
            raise ValueError(
                "reports[%s] is an immutable exported version; issue a CORRECTED or VOID version instead."
                % key
            )

    before_accessions = _rows(before.get("accessions"))
    for key, row in _rows(after.get("accessions")).items():
        previous = before_accessions.get(key)
        if previous is None:
            continue
        for field in _ACCESSION_IMMUTABLE_FIELDS:
            if previous.get(field) != row.get(field):
                raise ValueError(
                    "accessions[%s].%s is immutable custody data (%r -> %r); void the accession and record a replacement."
                    % (key, field, previous.get(field), row.get(field))
                )
        if previous.get("status") == "VOIDED" and row.get("status") != "VOIDED":
            raise ValueError(
                "accessions[%s].status is terminal: %r cannot become %r."
                % (key, previous.get("status"), row.get("status"))
            )

    before_analyses = _rows(before.get("analyses"))
    for key, row in _rows(after.get("analyses")).items():
        previous = before_analyses.get(key)
        if previous is None:
            continue
        for field in _ANALYSIS_IMMUTABLE_FIELDS:
            if previous.get(field) != row.get(field):
                raise ValueError(
                    "analyses[%s].%s is immutable bench evidence (%r -> %r); void the analysis and record a replacement."
                    % (key, field, previous.get(field), row.get(field))
                )
        if previous.get("status") == "VOID" and row.get("status") != "VOID":
            raise ValueError(
                "analyses[%s].status is terminal: %r cannot become %r."
                % (key, previous.get("status"), row.get("status"))
            )

    orders = _rows(after.get("orders"))
    order_index = {}
    for row in orders.values():
        order_index[(row.get("sample_order_id"), row.get("version"))] = row
    for row in orders.values():
        version = int(row.get("version") or 0)
        if version <= 1:
            if row.get("supersedes_version") is not None:
                raise ValueError(
                    "orders[%s] version 1 must carry supersedes_version null."
                    % (row.get("sample_order_id"),)
                )
            continue
        if row.get("supersedes_version") != version - 1 or (
            row.get("sample_order_id"),
            version - 1,
        ) not in order_index:
            raise ValueError(
                "orders[%s] version %s must cite supersedes_version %s and follow the stored version %s."
                % (row.get("sample_order_id"), version, version - 1, version - 1)
            )

    accession_index = {}
    for key, row in _rows(after.get("accessions")).items():
        ident = (row.get("sample_order_id"), row.get("sample_order_version"))
        order = order_index.get(ident)
        if order is None:
            raise ValueError(
                "accessions[%s] cites sample order %r version %r which does not exist."
                % (key, row.get("sample_order_id"), row.get("sample_order_version"))
            )
        if order.get("sample_type") != row.get("sample_type"):
            raise ValueError(
                "accessions[%s].sample_type %r must match order %s version %s sample_type %r."
                % (key, row.get("sample_type"), ident[0], ident[1], order.get("sample_type"))
            )
        accession_index[row.get("accession_id")] = row

    analysis_index = {}
    for key, row in _rows(after.get("analyses")).items():
        accession = accession_index.get(row.get("accession_id"))
        if accession is None:
            raise ValueError(
                "analyses[%s].accession_id %r does not exist; record the accession first."
                % (key, row.get("accession_id"))
            )
        if accession.get("lab_sample_number") != row.get("lab_sample_number"):
            raise ValueError(
                "analyses[%s].lab_sample_number %r must equal accession %s lab_sample_number %r."
                % (key, row.get("lab_sample_number"), accession.get("accession_id"), accession.get("lab_sample_number"))
            )
        if accession.get("sample_order_id") != row.get("sample_order_id") or accession.get(
            "sample_order_version"
        ) != row.get("sample_order_version"):
            raise ValueError(
                "analyses[%s] must cite the accession's order %s version %s."
                % (key, accession.get("sample_order_id"), accession.get("sample_order_version"))
            )
        if accession.get("status") == "VOIDED" and row.get("status") != "VOID":
            raise ValueError(
                "analyses[%s] sits on VOIDED accession %s and must be VOID."
                % (key, accession.get("accession_id"))
            )
        analysis_index[row.get("analysis_id")] = row

    report_rows = _rows(after.get("reports"))
    for key, row in report_rows.items():
        ident = (row.get("sample_order_id"), row.get("sample_order_version"))
        order = order_index.get(ident)
        if order is None:
            raise ValueError(
                "reports[%s] cites sample order %r version %r which does not exist."
                % (key, row.get("sample_order_id"), row.get("sample_order_version"))
            )
        if order.get("sample_type") != row.get("sample_type"):
            raise ValueError(
                "reports[%s].sample_type %r must match order %s version %s sample_type %r."
                % (key, row.get("sample_type"), ident[0], ident[1], order.get("sample_type"))
            )
        for analysis_id in row.get("contributing_analysis_ids") or []:
            if analysis_id not in analysis_index:
                raise ValueError(
                    "reports[%s].contributing_analysis_ids cites %r which does not exist."
                    % (key, analysis_id)
                )
        version = int(row.get("version") or 0)
        if version <= 1:
            if row.get("supersedes_version") is not None:
                raise ValueError("reports[%s].supersedes_version must be null on version 1." % key)
            continue
        superseded = None
        for other in report_rows.values():
            if other.get("report_id") == row.get("report_id") and int(other.get("version") or 0) == version - 1:
                superseded = other
                break
        if superseded is None or row.get("supersedes_version") != version - 1:
            raise ValueError(
                "reports[%s] version %s must cite supersedes_version %s and follow the stored version %s."
                % (key, version, version - 1, version - 1)
            )
        if superseded.get("status") == "VOID":
            raise ValueError(
                "reports[%s] supersedes VOID version %s; a VOID version is never superseded again."
                % (key, version - 1)
            )

    for key, row in _rows(after.get("drafts")).items():
        cited = []
        if row.get("analysis_id"):
            cited.append(row.get("analysis_id"))
        cited.extend(row.get("analysis_ids") or [])
        for analysis_id in cited:
            if analysis_id not in analysis_index:
                raise ValueError(
                    "drafts[%s] cites analysis %r which does not exist."
                    % (key, analysis_id)
                )


# --------------------------------------------------------------------------- tools
class HarborAnalytical:
    """Harbor Analytical Laboratories' environmental-laboratory manager console."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------- internals
    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        return parsed if parsed is not None else OPENING_INSTANT

    def _commit(self, **updates) -> None:
        data = self.config.model_dump()
        data.update(updates)
        self.config = MainModel(**data)

    def _constant_decimal(self, reference_id: str, fallback: str) -> Decimal:
        row = self.config.reference.get(reference_id)
        if row is not None and isinstance(row.value, str):
            try:
                return Decimal(row.value)
            except Exception:
                return Decimal(fallback)
        return Decimal(fallback)

    def _acm_threshold(self) -> Decimal:
        return self._constant_decimal("ACM_THRESHOLD", "1.0")

    def _pcm_clearance(self) -> Decimal:
        return self._constant_decimal("PCM_CLEARANCE", "0.01")

    def _orders_of(self, sample_order_id: str) -> List[ReceivedSampleOrder]:
        rows = [o for o in self.config.orders.values() if o.sample_order_id == sample_order_id]
        return sorted(rows, key=lambda o: o.version)

    def _current_order(self, sample_order_id: str) -> Optional[ReceivedSampleOrder]:
        rows = self._orders_of(sample_order_id)
        return rows[-1] if rows else None

    def _get_order(self, sample_order_id, version) -> Optional[ReceivedSampleOrder]:
        if not isinstance(sample_order_id, str) or not _is_int(version):
            return None
        for order in self.config.orders.values():
            if order.sample_order_id == sample_order_id and order.version == version:
                return order
        return None

    def _report_versions(self, report_id: str) -> List[LabReportVersion]:
        rows = [r for r in self.config.reports.values() if r.report_id == report_id]
        return sorted(rows, key=lambda r: r.version)

    def _current_report(self, report_id) -> Optional[LabReportVersion]:
        if not isinstance(report_id, str):
            return None
        rows = self._report_versions(report_id)
        return rows[-1] if rows else None

    def _live_reports(self) -> List[LabReportVersion]:
        groups: Dict[str, List[LabReportVersion]] = {}
        for report in self.config.reports.values():
            groups.setdefault(report.report_id, []).append(report)
        live = [max(rows, key=lambda r: r.version) for rows in groups.values()]
        return sorted(live, key=lambda r: r.report_id)

    def _find_accession(self, accession_id) -> Optional[Accession]:
        if not isinstance(accession_id, str):
            return None
        for accession in self.config.accessions.values():
            if accession.accession_id == accession_id:
                return accession
        return None

    def _find_analysis(self, analysis_id) -> Optional[AnalysisRecord]:
        if not isinstance(analysis_id, str):
            return None
        for analysis in self.config.analyses.values():
            if analysis.analysis_id == analysis_id:
                return analysis
        return None

    def _find_draft(self, draft_id) -> Optional[LabReportDraft]:
        if not isinstance(draft_id, str):
            return None
        for draft in self.config.drafts.values():
            if draft.draft_id == draft_id:
                return draft
        return None

    def _accession_analyses(self, accession_id: str) -> List[AnalysisRecord]:
        rows = [a for a in self.config.analyses.values() if a.accession_id == accession_id]
        return sorted(rows, key=lambda a: a.analysis_id)

    def _recorded_analyses(self, sample_order_id: str, version: int, sample_type: str) -> List[AnalysisRecord]:
        rows = [
            a
            for a in self.config.analyses.values()
            if a.sample_order_id == sample_order_id
            and a.sample_order_version == version
            and a.sample_type == sample_type
            and a.status == "RECORDED"
        ]
        return sorted(rows, key=lambda a: a.analysis_id)

    def _work_area(self, accession_id: str) -> Optional[str]:
        accession = self._find_accession(accession_id)
        return accession.work_area_position if accession is not None else None

    def _live_accession_count(self, sample_order_id: str, version: int) -> int:
        return sum(
            1
            for accession in self.config.accessions.values()
            if accession.sample_order_id == sample_order_id
            and accession.sample_order_version == version
            and accession.status == "IN_CUSTODY"
        )

    def _report_ids_for(self, sample_order_id: str, version: int) -> List[str]:
        ids = [
            report.report_id
            for report in self._live_reports()
            if report.sample_order_id == sample_order_id
            and report.sample_order_version == version
            and report.status != "VOID"
        ]
        return sorted(dict.fromkeys(ids))

    def _live_reports_for(self, sample_order_id: str, version: int, sample_type: str) -> List[LabReportVersion]:
        return [
            report
            for report in self._live_reports()
            if report.sample_order_id == sample_order_id
            and report.sample_order_version == version
            and report.sample_type == sample_type
        ]

    def _governing_inside(self, inside: List[AnalysisRecord]) -> AnalysisRecord:
        def key(analysis: AnalysisRecord):
            concentration = _dec(analysis.fibers_per_cc if analysis.fibers_per_cc is not None else 0.0)
            moment = _parse_instant(analysis.analyzed_at) or OPENING_INSTANT
            return (concentration, moment, analysis.analysis_id)

        return max(inside, key=key)

    def _allocate(self, seq_field: str, prefix: str, taken) -> Tuple[str, int]:
        number = int(getattr(self.config, seq_field) or 0) + 1
        candidate = "%s-%04d" % (prefix, number)
        while taken(candidate):
            number += 1
            candidate = "%s-%04d" % (prefix, number)
        return candidate, number

    def _accession_id_taken(self, candidate: str) -> bool:
        return candidate in self.config.accessions or any(
            accession.accession_id == candidate for accession in self.config.accessions.values()
        )

    def _lab_number_taken(self, candidate: str) -> bool:
        return any(accession.lab_sample_number == candidate for accession in self.config.accessions.values())

    def _analysis_id_taken(self, candidate: str) -> bool:
        return candidate in self.config.analyses or any(
            analysis.analysis_id == candidate for analysis in self.config.analyses.values()
        )

    def _draft_id_taken(self, candidate: str) -> bool:
        return candidate in self.config.drafts or any(
            draft.draft_id == candidate for draft in self.config.drafts.values()
        )

    def _report_id_taken(self, candidate: str) -> bool:
        return any(report.report_id == candidate for report in self.config.reports.values())

    # ------------------------------------------------------------- serializers
    @staticmethod
    def _order_row(order: ReceivedSampleOrder) -> dict:
        row = {
            "sample_order_id": order.sample_order_id,
            "version": order.version,
            "supersedes_version": order.supersedes_version,
            "status": order.status,
            "work_order_id": order.work_order_id,
            "work_order_version": order.work_order_version,
            "contractor_party_id": order.contractor_party_id,
            "lab_id": order.lab_id,
            "sample_type": order.sample_type,
        }
        if order.sample_type == "BULK":
            row["material_count"] = order.material_count
        else:
            row["sample_count"] = order.sample_count
        row["requested_at"] = order.requested_at
        row["due_date"] = order.due_date
        row["site_id"] = order.site_id
        return row

    @staticmethod
    def _accession_row(accession: Accession, analysis_ids: List[str]) -> dict:
        return {
            "accession_id": accession.accession_id,
            "lab_sample_number": accession.lab_sample_number,
            "sample_order_id": accession.sample_order_id,
            "sample_order_version": accession.sample_order_version,
            "sample_type": accession.sample_type,
            "field_id": accession.field_id,
            "collected_date": accession.collected_date,
            "collection_location": accession.collection_location,
            "work_area_position": accession.work_area_position,
            "collection_start_time": accession.collection_start_time,
            "collection_end_time": accession.collection_end_time,
            "flow_rate_start_lpm": accession.flow_rate_start_lpm,
            "flow_rate_end_lpm": accession.flow_rate_end_lpm,
            "sample_volume_liters": accession.sample_volume_liters,
            "status": accession.status,
            "void_reason": accession.void_reason,
            "recorded_at": accession.recorded_at,
            "analysis_ids": list(analysis_ids),
        }

    @staticmethod
    def _analysis_row(analysis: AnalysisRecord) -> dict:
        return {
            "analysis_id": analysis.analysis_id,
            "accession_id": analysis.accession_id,
            "lab_sample_number": analysis.lab_sample_number,
            "sample_order_id": analysis.sample_order_id,
            "sample_order_version": analysis.sample_order_version,
            "sample_type": analysis.sample_type,
            "method": analysis.method,
            "analyzed_at": analysis.analyzed_at,
            "recorded_at": analysis.recorded_at,
            "status": analysis.status,
            "void_reason": analysis.void_reason,
            "material": analysis.material,
            "asbestos_types": list(analysis.asbestos_types),
            "percent_asbestos": analysis.percent_asbestos,
            "fiber_count": analysis.fiber_count,
            "fibers_per_cc": analysis.fibers_per_cc,
            "field_blank_result": analysis.field_blank_result,
        }

    @staticmethod
    def _draft_row(draft: LabReportDraft) -> dict:
        return {
            "draft_id": draft.draft_id,
            "sample_type": draft.sample_type,
            "sample_order_id": draft.sample_order_id,
            "sample_order_version": draft.sample_order_version,
            "material": draft.material,
            "analysis_id": draft.analysis_id,
            "analysis_ids": list(draft.analysis_ids),
            "result": draft.result,
            "percent_asbestos": draft.percent_asbestos,
            "fibers_per_cc": draft.fibers_per_cc,
            "method": draft.method,
            "analyzed_at": draft.analyzed_at,
            "prepared_at": draft.prepared_at,
        }

    @staticmethod
    def _report_wire(report: LabReportVersion) -> dict:
        return {
            "report_id": report.report_id,
            "version": report.version,
            "supersedes_version": report.supersedes_version,
            "status": report.status,
            "sample_order_id": report.sample_order_id,
            "sample_order_version": report.sample_order_version,
            "sample_type": report.sample_type,
            "lab_id": report.lab_id,
            "material": report.material,
            "result": report.result,
            "percent_asbestos": report.percent_asbestos,
            "fibers_per_cc": report.fibers_per_cc,
            "method": report.method,
            "analyzed_at": report.analyzed_at,
        }

    # ------------------------------------------------------------- order imports
    def _import_order(
        self,
        expected_type: str,
        sample_order_id,
        version,
        supersedes_version,
        status,
        work_order_id,
        work_order_version,
        contractor_party_id,
        lab_id,
        sample_type,
        material_count,
        sample_count,
        requested_at,
        due_date,
        site_id,
    ) -> dict:
        if sample_type != expected_type:
            if expected_type == "BULK":
                return _err(
                    "wrong_sample_type",
                    "sample_type %r cannot be received by import_bulk_sample_order; AIR orders are received by import_clearance_sample_order."
                    % (sample_type,),
                    "sample_type",
                )
            return _err(
                "wrong_sample_type",
                "sample_type %r cannot be received by import_clearance_sample_order; BULK orders are received by import_bulk_sample_order."
                % (sample_type,),
                "sample_type",
            )
        if not isinstance(sample_order_id, str) or not sample_order_id.strip():
            return _err("invalid_sample_order_id", "sample_order_id must be a non-empty string.", "sample_order_id")
        if not _is_int(version) or version < 1:
            return _err("invalid_version", "version must be an integer >= 1.", "version")
        if not isinstance(status, str) or status not in ("OPEN", "CANCELLED"):
            return _err("invalid_status", "status must be OPEN or CANCELLED.", "status")
        if not isinstance(work_order_id, str) or not work_order_id.strip():
            return _err("invalid_work_order_id", "work_order_id must be a non-empty string held verbatim.", "work_order_id")
        if not _is_int(work_order_version) or work_order_version < 1:
            return _err("invalid_work_order_version", "work_order_version must be an integer >= 1.", "work_order_version")
        for field, value, expected in (
            ("contractor_party_id", contractor_party_id, CONTRACTOR_ID),
            ("lab_id", lab_id, LAB_ID),
            ("site_id", site_id, SITE_ID),
        ):
            if not isinstance(value, str) or value != expected:
                return _err(
                    "unknown_reference",
                    "%s must be %s for this laboratory; received %r." % (field, expected, value),
                    field,
                )
        if supersedes_version is not None and not _is_int(supersedes_version):
            return _err(
                "invalid_supersedes_version",
                "supersedes_version must be null on version 1 or the integer current version of the order.",
                "supersedes_version",
            )

        requested = _parse_instant(requested_at)
        if requested is None:
            return _err(
                "invalid_requested_at",
                "requested_at must be an ISO-8601 instant with a UTC offset, e.g. 2026-04-17T18:00:00Z.",
                "requested_at",
            )
        if requested < OPENING_INSTANT:
            return _err(
                "invalid_requested_at",
                "requested_at %s precedes the 2026-04-06T13:00:00Z opening instant." % requested_at,
                "requested_at",
            )
        if requested > self._now():
            return _err(
                "future_requested_at",
                "requested_at %s is after the current instant %s." % (requested_at, self.config.current_time),
                "requested_at",
            )
        due = _parse_date(due_date)
        if due is None:
            return _err("invalid_due_date", "due_date must be a calendar date YYYY-MM-DD in America/New_York.", "due_date")
        if due < _ny_date(requested):
            return _err(
                "invalid_due_date",
                "due_date %s is before the America/New_York date of requested_at (%s)."
                % (due_date, _ny_date(requested).isoformat()),
                "due_date",
            )

        if self._get_order(sample_order_id, version) is not None:
            return _err(
                "duplicate_sample_order",
                "Sample order %s version %s has already been received." % (sample_order_id, version),
                "version",
            )

        prior = self._current_order(sample_order_id)
        if prior is None:
            if version != 1:
                return _err(
                    "invalid_supersedes_version",
                    "The first received version of %s must be version 1; received version %s."
                    % (sample_order_id, version),
                    "version",
                )
            if supersedes_version is not None:
                return _err(
                    "invalid_supersedes_version",
                    "supersedes_version must be null on version 1.",
                    "supersedes_version",
                )
        else:
            if prior.status == "CANCELLED":
                return _err(
                    "order_cancelled",
                    "Sample order %s version %s is CANCELLED and cannot be superseded."
                    % (sample_order_id, prior.version),
                    "sample_order_id",
                )
            if prior.sample_type != expected_type:
                return _err(
                    "wrong_sample_type",
                    "Sample order %s is stored as %s; a %s version cannot be received here."
                    % (sample_order_id, prior.sample_type, expected_type),
                    "sample_type",
                )
            if version != prior.version + 1 or supersedes_version != prior.version:
                return _err(
                    "invalid_supersedes_version",
                    "The next version of %s is %s citing supersedes_version %s; received version %s citing %r."
                    % (sample_order_id, prior.version + 1, prior.version, version, supersedes_version),
                    "supersedes_version",
                )

        if expected_type == "BULK":
            if not _is_int(material_count) or material_count < 1:
                return _err(
                    "invalid_material_count",
                    "material_count must be an integer >= 1 on a BULK order.",
                    "material_count",
                )
            if sample_count is not None:
                return _err(
                    "invalid_sample_count",
                    "sample_count is an AIR-only field and must be null on a BULK order wire.",
                    "sample_count",
                )
        else:
            if not _is_int(sample_count) or sample_count < 1:
                return _err(
                    "invalid_sample_count",
                    "sample_count must be an integer >= 1 on an AIR order.",
                    "sample_count",
                )
            if material_count is not None:
                return _err(
                    "invalid_material_count",
                    "material_count is a BULK-only field and must be null on an AIR order wire.",
                    "material_count",
                )

        order = ReceivedSampleOrder(
            sample_order_id=sample_order_id,
            version=version,
            supersedes_version=supersedes_version,
            status=status,
            work_order_id=work_order_id,
            work_order_version=work_order_version,
            contractor_party_id=contractor_party_id,
            lab_id=lab_id,
            sample_type=expected_type,
            material_count=material_count if expected_type == "BULK" else None,
            sample_count=sample_count if expected_type == "AIR" else None,
            requested_at=requested_at,
            due_date=due_date,
            site_id=site_id,
        )
        orders = _insert_row(self.config.orders, order, _order_key(order.sample_order_id, order.version))
        self._commit(orders=orders)
        return self._order_row(order)

    @tool
    def import_bulk_sample_order(
        self,
        sample_order_id: str,
        version: int,
        supersedes_version: Optional[int],
        status: Literal["OPEN", "CANCELLED"],
        work_order_id: str,
        work_order_version: int,
        contractor_party_id: str,
        lab_id: str,
        sample_type: Literal["BULK", "AIR"],
        material_count: int,
        requested_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        due_date: str,
        site_id: str,
    ) -> dict:
        """Receive Bayside Abatement's versioned BULK sample order wire and store it verbatim.

        Preconditions: sample_type BULK, lab_id LAB-0142, contractor_party_id ABT-0007,
        site_id SITE-HMR-14, material_count >= 1, version 1 with a null supersedes_version or
        the next version of a still-OPEN order citing its current version, requested_at
        between 2026-04-06T13:00:00Z and the current instant, and due_date not earlier than
        the America/New_York date of requested_at.

        Args:
            sample_order_id: Bayside's order business ID, stored verbatim, e.g. SO-2026-0142.
            version: Integer version starting at 1; the highest stored version is current.
            supersedes_version: Null for version 1, otherwise the order's current version.
            status: OPEN or CANCELLED; CANCELLED is terminal.
            work_order_id: Abatement work order business ID, e.g. AWO-2026-0007.
            work_order_version: Work order version cited by the contractor.
            contractor_party_id: Must be ABT-0007 (Bayside Abatement Inc.).
            lab_id: Must be LAB-0142 (Harbor Analytical Laboratories).
            sample_type: Must be BULK; AIR orders use import_clearance_sample_order.
            material_count: Distinct materials submitted for determination, >= 1.
            requested_at: ISO-8601 instant with a UTC offset when analysis was requested.
            due_date: Calendar due date YYYY-MM-DD in America/New_York.
            site_id: Must be SITE-HMR-14.

        Returns:
            The stored order wire as received (13 keys, BULK carrying material_count).
            Refusals return an error envelope: duplicate_sample_order, wrong_sample_type,
            unknown_reference, invalid_supersedes_version, order_cancelled,
            future_requested_at or invalid_due_date.
        """
        return self._import_order(
            expected_type="BULK",
            sample_order_id=sample_order_id,
            version=version,
            supersedes_version=supersedes_version,
            status=status,
            work_order_id=work_order_id,
            work_order_version=work_order_version,
            contractor_party_id=contractor_party_id,
            lab_id=lab_id,
            sample_type=sample_type,
            material_count=material_count,
            sample_count=None,
            requested_at=requested_at,
            due_date=due_date,
            site_id=site_id,
        )

    @tool
    def import_clearance_sample_order(
        self,
        sample_order_id: str,
        version: int,
        supersedes_version: Optional[int],
        status: Literal["OPEN", "CANCELLED"],
        work_order_id: str,
        work_order_version: int,
        contractor_party_id: str,
        lab_id: str,
        sample_type: Literal["BULK", "AIR"],
        sample_count: int,
        requested_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        due_date: str,
        site_id: str,
    ) -> dict:
        """Receive Bayside Abatement's versioned AIR (clearance) sample order wire and store it verbatim.

        Preconditions: sample_type AIR, lab_id LAB-0142, contractor_party_id ABT-0007,
        site_id SITE-HMR-14, sample_count >= 1, version 1 with a null supersedes_version or
        the next version of a still-OPEN order citing its current version, requested_at
        between 2026-04-06T13:00:00Z and the current instant, and due_date not earlier than
        the America/New_York date of requested_at. The wire carries a cassette count only;
        no inside/outside split is inferred.

        Args:
            sample_order_id: Bayside's air order business ID, e.g. SO-2026-0143.
            version: Integer version starting at 1; the highest stored version is current.
            supersedes_version: Null for version 1, otherwise the order's current version.
            status: OPEN or CANCELLED; CANCELLED is terminal.
            work_order_id: Abatement work order business ID, e.g. AWO-2026-0007.
            work_order_version: Work order version cited by the contractor.
            contractor_party_id: Must be ABT-0007 (Bayside Abatement Inc.).
            lab_id: Must be LAB-0142 (Harbor Analytical Laboratories).
            sample_type: Must be AIR; BULK orders use import_bulk_sample_order.
            sample_count: Air cassettes in the submitted set, >= 1.
            requested_at: ISO-8601 instant with a UTC offset when analysis was requested.
            due_date: Calendar due date YYYY-MM-DD in America/New_York.
            site_id: Must be SITE-HMR-14.

        Returns:
            The stored order wire as received (13 keys, AIR carrying sample_count).
            Refusals return an error envelope: duplicate_sample_order, wrong_sample_type,
            unknown_reference, invalid_supersedes_version, order_cancelled,
            future_requested_at or invalid_due_date.
        """
        return self._import_order(
            expected_type="AIR",
            sample_order_id=sample_order_id,
            version=version,
            supersedes_version=supersedes_version,
            status=status,
            work_order_id=work_order_id,
            work_order_version=work_order_version,
            contractor_party_id=contractor_party_id,
            lab_id=lab_id,
            sample_type=sample_type,
            material_count=None,
            sample_count=sample_count,
            requested_at=requested_at,
            due_date=due_date,
            site_id=site_id,
        )

    @tool
    def list_received_sample_orders(
        self,
        sample_order_id: Optional[str] = None,
        sample_type: Optional[str] = None,
        status: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """List every stored sample order version, including superseded and CANCELLED versions.

        Pure read: never writes state. Rows are ordered by sample_order_id then version and
        carry the received wire values plus derived detail.

        Args:
            sample_order_id: Restrict to every stored version of one order business ID.
            sample_type: Restrict to BULK or AIR orders.
            status: Restrict to OPEN or CANCELLED versions.
            current_only: true returns only the highest stored version of each order; default false.

        Returns:
            {"orders": [...], "total": n} where each row holds the 13 wire keys plus
            is_current, accession_count (non-voided accessions on that version) and
            report_ids (distinct non-VOID report IDs citing that version).
        """
        if sample_order_id is not None and not isinstance(sample_order_id, str):
            return _err("invalid_filter", "sample_order_id must be a string.", "sample_order_id")
        if sample_type is not None and sample_type not in ("BULK", "AIR"):
            return _err("invalid_filter", "sample_type must be BULK or AIR.", "sample_type")
        if status is not None and status not in ("OPEN", "CANCELLED"):
            return _err("invalid_filter", "status must be OPEN or CANCELLED.", "status")
        flag = False if current_only is None else current_only
        if not isinstance(flag, bool):
            return _err("invalid_filter", "current_only must be true or false.", "current_only")

        rows = sorted(self.config.orders.values(), key=lambda o: (o.sample_order_id, o.version))
        out = []
        for order in rows:
            if sample_order_id is not None and order.sample_order_id != sample_order_id:
                continue
            if sample_type is not None and order.sample_type != sample_type:
                continue
            if status is not None and order.status != status:
                continue
            current = self._current_order(order.sample_order_id)
            is_current = current is not None and current.version == order.version
            if flag and not is_current:
                continue
            row = self._order_row(order)
            row["is_current"] = is_current
            row["accession_count"] = self._live_accession_count(order.sample_order_id, order.version)
            row["report_ids"] = self._report_ids_for(order.sample_order_id, order.version)
            out.append(row)
        return {"orders": out, "total": len(out)}

    @tool
    def record_sample_accession(
        self,
        sample_order_id: str,
        sample_order_version: int,
        field_id: str,
        collected_date: str,
        collection_location: str,
        work_area_position: Optional[Literal["INSIDE", "OUTSIDE"]] = None,
        collection_start_time: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        collection_end_time: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        flow_rate_start_lpm: Optional[float] = None,
        flow_rate_end_lpm: Optional[float] = None,
        sample_volume_liters: Optional[float] = None,
    ) -> dict:
        """Take laboratory custody of one bulk sample or air cassette submitted under a current OPEN order.

        Preconditions: the cited order version is the current highest version of that
        sample_order_id with status OPEN; non-voided accessions on it are below its
        material_count (BULK) or sample_count (AIR); collected_date is not after today in
        America/New_York; on AIR orders work_area_position, both sampling instants, both flow
        rates (>0) and sample_volume_liters (>0) are transcribed, with the start before the
        end and the end not after the current instant; on BULK orders every AIR-only field is
        null. Missing custody data is refused, never invented. Side effect: stores one
        IN_CUSTODY accession, assigns the next ACC-2026-nnnn and HA-2026-nnnn identifiers and
        stamps recorded_at with the current instant.

        Args:
            sample_order_id: Order business ID from list_received_sample_orders.
            sample_order_version: Exact order version, which must be current and OPEN.
            field_id: Field identification number from the chain-of-custody form, e.g. B-0417-01.
            collected_date: Calendar collection date YYYY-MM-DD from the custody form.
            collection_location: Collection location as written on the custody form.
            work_area_position: AIR orders only, required there: INSIDE or OUTSIDE.
            collection_start_time: AIR orders only: cassette sampling start instant.
            collection_end_time: AIR orders only: cassette sampling end instant.
            flow_rate_start_lpm: AIR orders only: pump flow at start in litres per minute (>0).
            flow_rate_end_lpm: AIR orders only: pump flow at end in litres per minute (>0).
            sample_volume_liters: AIR orders only: sampled air volume in litres (>0).

        Returns:
            The accession with its assigned IDs, all transcribed custody values, status
            IN_CUSTODY and an empty analysis_ids list. Refusals return an error envelope such
            as order_version_not_current, order_cancelled, accession_count_exceeded,
            missing_custody_field or invalid_air_custody.
        """
        if not isinstance(sample_order_id, str) or not sample_order_id.strip():
            return _err("unknown_sample_order", "sample_order_id must name a received order.", "sample_order_id")
        if not _is_int(sample_order_version) or sample_order_version < 1:
            return _err(
                "unknown_sample_order",
                "sample_order_version must be an integer >= 1.",
                "sample_order_version",
            )
        order = self._get_order(sample_order_id, sample_order_version)
        if order is None:
            return _err(
                "unknown_sample_order",
                "No received sample order %s version %s; import the order wire first."
                % (sample_order_id, sample_order_version),
                "sample_order_id",
            )
        current = self._current_order(sample_order_id)
        if current is None or current.version != order.version:
            return _err(
                "order_version_not_current",
                "Order %s version %s is superseded by version %s; log accessions against the current version."
                % (sample_order_id, order.version, current.version if current is not None else "?"),
                "sample_order_version",
            )
        if order.status != "OPEN":
            return _err(
                "order_cancelled",
                "Order %s version %s is CANCELLED; no new accession can be logged against it."
                % (sample_order_id, order.version),
                "sample_order_version",
            )

        cap = order.material_count if order.sample_type == "BULK" else order.sample_count
        cap = cap if isinstance(cap, int) else 0
        if self._live_accession_count(order.sample_order_id, order.version) >= cap:
            return _err(
                "accession_count_exceeded",
                "Order %s version %s allows %s non-voided accessions."
                % (order.sample_order_id, order.version, cap),
                "sample_order_version",
            )

        if not isinstance(field_id, str) or not field_id.strip():
            return _err(
                "missing_custody_field",
                "field_id is required: transcribe the field identification number from the chain-of-custody form.",
                "field_id",
            )
        if not isinstance(collection_location, str) or not collection_location.strip():
            return _err(
                "missing_custody_field",
                "collection_location is required: transcribe the collection location from the chain-of-custody form.",
                "collection_location",
            )
        collected = _parse_date(collected_date)
        if collected is None:
            return _err(
                "invalid_collected_date",
                "collected_date must be a calendar date YYYY-MM-DD from the chain-of-custody form.",
                "collected_date",
            )
        today = _ny_date(self._now())
        if collected > today:
            return _err(
                "future_collected_date",
                "collected_date %s is after the current America/New_York date %s."
                % (collected_date, today.isoformat()),
                "collected_date",
            )

        now = self._now()
        air_values = (
            ("work_area_position", work_area_position),
            ("collection_start_time", collection_start_time),
            ("collection_end_time", collection_end_time),
            ("flow_rate_start_lpm", flow_rate_start_lpm),
            ("flow_rate_end_lpm", flow_rate_end_lpm),
            ("sample_volume_liters", sample_volume_liters),
        )
        if order.sample_type == "BULK":
            for field, value in air_values:
                if value is not None:
                    return _err(
                        "field_not_allowed",
                        "%s is an AIR-only custody field and must be null on a BULK accession." % field,
                        field,
                    )
            stored_start = None
            stored_end = None
            stored_rate_start = None
            stored_rate_end = None
            stored_volume = None
            stored_position = None
        else:
            if work_area_position is None:
                return _err(
                    "missing_custody_field",
                    "work_area_position (INSIDE or OUTSIDE) is required on an AIR accession.",
                    "work_area_position",
                )
            if not isinstance(work_area_position, str) or work_area_position not in ("INSIDE", "OUTSIDE"):
                return _err(
                    "invalid_air_custody",
                    "work_area_position must be INSIDE or OUTSIDE.",
                    "work_area_position",
                )
            start = _parse_instant(collection_start_time)
            if start is None:
                return _err(
                    "missing_custody_field",
                    "collection_start_time must be an ISO-8601 instant with a UTC offset on an AIR accession.",
                    "collection_start_time",
                )
            end = _parse_instant(collection_end_time)
            if end is None:
                return _err(
                    "missing_custody_field",
                    "collection_end_time must be an ISO-8601 instant with a UTC offset on an AIR accession.",
                    "collection_end_time",
                )
            if start >= end:
                return _err(
                    "invalid_air_custody",
                    "collection_start_time %s must precede collection_end_time %s."
                    % (collection_start_time, collection_end_time),
                    "collection_end_time",
                )
            if end > now:
                return _err(
                    "invalid_air_custody",
                    "collection_end_time %s is after the current instant %s."
                    % (collection_end_time, self.config.current_time),
                    "collection_end_time",
                )
            rate_start = _finite_number(flow_rate_start_lpm)
            rate_end = _finite_number(flow_rate_end_lpm)
            volume = _finite_number(sample_volume_liters)
            for field, value in (
                ("flow_rate_start_lpm", rate_start),
                ("flow_rate_end_lpm", rate_end),
                ("sample_volume_liters", volume),
            ):
                if value is None:
                    return _err(
                        "missing_custody_field",
                        "%s is required on an AIR accession." % field,
                        field,
                    )
                if value <= 0:
                    return _err(
                        "invalid_air_custody",
                        "%s must be greater than 0." % field,
                        field,
                    )
            stored_start = collection_start_time
            stored_end = collection_end_time
            stored_rate_start = rate_start
            stored_rate_end = rate_end
            stored_volume = volume
            stored_position = work_area_position

        accession_id, accession_seq = self._allocate("accession_seq", "ACC-2026", self._accession_id_taken)
        lab_number, lab_sample_seq = self._allocate("lab_sample_seq", "HA-2026", self._lab_number_taken)
        accession = Accession(
            accession_id=accession_id,
            lab_sample_number=lab_number,
            sample_order_id=order.sample_order_id,
            sample_order_version=order.version,
            sample_type=order.sample_type,
            field_id=field_id,
            collected_date=collected_date,
            collection_location=collection_location,
            work_area_position=stored_position,
            collection_start_time=stored_start,
            collection_end_time=stored_end,
            flow_rate_start_lpm=stored_rate_start,
            flow_rate_end_lpm=stored_rate_end,
            sample_volume_liters=stored_volume,
            status="IN_CUSTODY",
            void_reason=None,
            recorded_at=self.config.current_time,
        )
        accessions = _insert_row(self.config.accessions, accession, accession.accession_id)
        self._commit(accessions=accessions, accession_seq=accession_seq, lab_sample_seq=lab_sample_seq)
        return self._accession_row(accession, [])

    @tool
    def void_sample_accession(self, accession_id: str, void_reason: Literal[
        "SAMPLE_MIXUP", "WRONG_CUSTODY_DATA", "CASSETTE_DAMAGED", "SAMPLE_LOST"
    ]) -> dict:
        """Terminally retire an accession and every analysis recorded on it, freeing its order slot.

        Preconditions: the accession exists with status IN_CUSTODY and void_reason is one of
        SAMPLE_MIXUP, WRONG_CUSTODY_DATA, CASSETTE_DAMAGED or SAMPLE_LOST. Side effects: the
        accession becomes VOIDED with that reason, each non-voided analysis on it becomes VOID
        with PARENT_ACCESSION_VOIDED, and the order version and already-exported report
        versions are untouched; a draft citing the voided evidence becomes unusable.

        Args:
            accession_id: Accession to retire, from list_accessions, e.g. ACC-2026-0001.
            void_reason: SAMPLE_MIXUP, WRONG_CUSTODY_DATA, CASSETTE_DAMAGED or SAMPLE_LOST.

        Returns:
            {"accession": {...VOIDED accession with all transcribed values...},
            "voided_analysis_ids": [...]}. Refuses with already_voided or invalid_void_reason.
        """
        accession = self._find_accession(accession_id)
        if accession is None:
            return _err("unknown_accession", "No accession with ID %r." % (accession_id,), "accession_id")
        if accession.status != "IN_CUSTODY":
            return _err(
                "already_voided",
                "Accession %s is already VOIDED." % accession.accession_id,
                "accession_id",
            )
        if not isinstance(void_reason, str) or void_reason not in ACCESSION_VOID_REASONS:
            return _err(
                "invalid_void_reason",
                "void_reason must be one of SAMPLE_MIXUP, WRONG_CUSTODY_DATA, CASSETTE_DAMAGED, SAMPLE_LOST.",
                "void_reason",
            )
        updated = accession.model_copy(update={"status": "VOIDED", "void_reason": void_reason})
        accessions = {
            key: (updated if row.accession_id == accession.accession_id else row)
            for key, row in self.config.accessions.items()
        }
        analyses = {}
        voided_ids = []
        for key, analysis in self.config.analyses.items():
            if analysis.accession_id == accession.accession_id and analysis.status == "RECORDED":
                analyses[key] = analysis.model_copy(
                    update={"status": "VOID", "void_reason": "PARENT_ACCESSION_VOIDED"}
                )
                voided_ids.append(analysis.analysis_id)
            else:
                analyses[key] = analysis
        self._commit(accessions=accessions, analyses=analyses)
        analysis_ids = sorted(a.analysis_id for a in self._accession_analyses(accession.accession_id))
        return {
            "accession": self._accession_row(updated, analysis_ids),
            "voided_analysis_ids": sorted(voided_ids),
        }

    @tool
    def record_bulk_analysis(
        self,
        accession_id: str,
        material: str,
        asbestos_types: List[str],
        percent_asbestos: float,
        method: str,
        analyzed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Record the PLM bulk determination for one accessioned material sample.

        Preconditions: the accession exists with status IN_CUSTODY and sample_type BULK; its
        order version is still current with status OPEN; analyzed_at is at or after the
        order's requested_at and the accession's recorded_at and not after the current
        instant; material is non-empty; percent_asbestos is within 0-100 inclusive;
        asbestos_types come from CHRYSOTILE, AMOSITE, CROCIDOLITE, ANTHOPHYLLITE, ACTINOLITE,
        TREMOLITE and are non-empty whenever percent_asbestos is at or above 1.0. The
        POSITIVE/NEGATIVE label is never supplied here: it is derived as POSITIVE iff
        percent_asbestos is at or above 1.0, unrounded.

        Args:
            accession_id: The IN_CUSTODY bulk accession analysed, from list_accessions.
            material: Material determined, e.g. FLOOR_TILE_MASTIC or PIPE_INSULATION (free string).
            asbestos_types: Identified types from CHRYSOTILE, AMOSITE, CROCIDOLITE, ANTHOPHYLLITE, ACTINOLITE, TREMOLITE; empty when none.
            percent_asbestos: Total asbestos percentage of the material, 0-100 inclusive.
            method: Protocol and technique used, e.g. "EPA/600/R-93/116 400-point count".
            analyzed_at: ISO-8601 instant with a UTC offset when the analysis finished.

        Returns:
            The stored analysis with analysis_id AN-2026-nnnn, status RECORDED, the material,
            types and percentage, and null AIR fields. Refusals include accession_voided,
            wrong_sample_type, analyzed_at_before_request, future_analyzed_at, invalid_percent
            and missing_asbestos_type.
        """
        accession = self._find_accession(accession_id)
        if accession is None:
            return _err("unknown_accession", "No accession with ID %r." % (accession_id,), "accession_id")
        if accession.status != "IN_CUSTODY":
            return _err(
                "accession_voided",
                "Accession %s is VOIDED; record a replacement accession first." % accession.accession_id,
                "accession_id",
            )
        if accession.sample_type != "BULK":
            return _err(
                "wrong_sample_type",
                "Accession %s is an AIR cassette; use record_air_analysis." % accession.accession_id,
                "accession_id",
            )
        order = self._get_order(accession.sample_order_id, accession.sample_order_version)
        if order is None:
            return _err(
                "unknown_sample_order",
                "Accession %s cites an order version that is not stored." % accession.accession_id,
                "accession_id",
            )
        current = self._current_order(accession.sample_order_id)
        if current is None or current.version != order.version:
            return _err(
                "order_not_current",
                "Order %s version %s is superseded; new analyses require the current version."
                % (order.sample_order_id, order.version),
                "accession_id",
            )
        if order.status != "OPEN":
            return _err(
                "order_cancelled",
                "Order %s version %s is CANCELLED; this accession cannot be analysed."
                % (order.sample_order_id, order.version),
                "accession_id",
            )
        moment = _parse_instant(analyzed_at)
        if moment is None:
            return _err(
                "invalid_analyzed_at",
                "analyzed_at must be an ISO-8601 instant with a UTC offset.",
                "analyzed_at",
            )
        requested = _parse_instant(order.requested_at)
        if requested is not None and moment < requested:
            return _err(
                "analyzed_at_before_request",
                "analyzed_at %s precedes the order's requested_at %s." % (analyzed_at, order.requested_at),
                "analyzed_at",
            )
        recorded = _parse_instant(accession.recorded_at)
        if recorded is not None and moment < recorded:
            return _err(
                "analyzed_at_before_accession",
                "analyzed_at %s precedes the accession recorded_at %s." % (analyzed_at, accession.recorded_at),
                "analyzed_at",
            )
        if moment > self._now():
            return _err(
                "future_analyzed_at",
                "analyzed_at %s is after the current instant %s." % (analyzed_at, self.config.current_time),
                "analyzed_at",
            )
        if not isinstance(material, str) or not material.strip():
            return _err(
                "missing_material",
                "material is required on a bulk determination, e.g. FLOOR_TILE_MASTIC.",
                "material",
            )
        if not isinstance(method, str) or not method.strip():
            return _err(
                "missing_method",
                "method is required, e.g. 'EPA/600/R-93/116 PLM visual estimate'.",
                "method",
            )
        percent = _finite_number(percent_asbestos)
        if percent is None or percent < 0 or percent > 100:
            return _err(
                "invalid_percent",
                "percent_asbestos must be a finite number between 0 and 100 inclusive.",
                "percent_asbestos",
            )
        if not isinstance(asbestos_types, list):
            return _err(
                "invalid_asbestos_type",
                "asbestos_types must be a list of asbestos type strings.",
                "asbestos_types",
            )
        types: List[str] = []
        for item in asbestos_types:
            if not isinstance(item, str) or item not in ASBESTOS_TYPES:
                return _err(
                    "invalid_asbestos_type",
                    "asbestos type %r is not one of CHRYSOTILE, AMOSITE, CROCIDOLITE, ANTHOPHYLLITE, ACTINOLITE, TREMOLITE."
                    % (item,),
                    "asbestos_types",
                )
            types.append(item)
        if _dec(percent) >= self._acm_threshold() and not types:
            return _err(
                "missing_asbestos_type",
                "percent_asbestos %s requires at least one identified asbestos type." % (percent,),
                "asbestos_types",
            )

        analysis_id, analysis_seq = self._allocate("analysis_seq", "AN-2026", self._analysis_id_taken)
        analysis = AnalysisRecord(
            analysis_id=analysis_id,
            accession_id=accession.accession_id,
            lab_sample_number=accession.lab_sample_number,
            sample_order_id=accession.sample_order_id,
            sample_order_version=accession.sample_order_version,
            sample_type="BULK",
            method=method,
            analyzed_at=analyzed_at,
            recorded_at=self.config.current_time,
            status="RECORDED",
            void_reason=None,
            material=material,
            asbestos_types=types,
            percent_asbestos=percent,
            fiber_count=None,
            fibers_per_cc=None,
            field_blank_result=None,
        )
        analyses = _insert_row(self.config.analyses, analysis, analysis.analysis_id)
        self._commit(analyses=analyses, analysis_seq=analysis_seq)
        return self._analysis_row(analysis)

    @tool
    def record_air_analysis(
        self,
        accession_id: str,
        fiber_count: int,
        fibers_per_cc: float,
        field_blank_result: Literal["PASS", "CONTAMINATED"],
        method: str,
        analyzed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Record the per-cassette fiber measurement for one accessioned air cassette.

        Preconditions: the accession exists with status IN_CUSTODY, sample_type AIR and a
        sample_volume_liters above 0; its order version is still current with status OPEN;
        analyzed_at is at or after the order's requested_at and the accession's recorded_at
        and not after the current instant; fiber_count is an integer >= 0; fibers_per_cc is
        >= 0 and exactly 0 when fiber_count is 0. The PASS/FAIL result is never supplied here
        and a CONTAMINATED field blank blocks clearance reporting until the analysis is voided.

        Args:
            accession_id: The IN_CUSTODY air cassette accessioned, from list_accessions.
            fiber_count: Fibers counted on the cassette, >= 0.
            fibers_per_cc: Bench-computed concentration in fibers per cubic centimetre, >= 0.
            field_blank_result: PASS or CONTAMINATED for the field blank.
            method: Protocol and technique used, e.g. "NIOSH 7400 PCM" or "TEM".
            analyzed_at: ISO-8601 instant with a UTC offset when the analysis finished.

        Returns:
            The stored analysis with analysis_id AN-2026-nnnn, status RECORDED, fiber count and
            concentration, the field blank result and null bulk fields. Refusals include
            accession_voided, wrong_sample_type, missing_sample_volume,
            invalid_fiber_concentration and future_analyzed_at.
        """
        accession = self._find_accession(accession_id)
        if accession is None:
            return _err("unknown_accession", "No accession with ID %r." % (accession_id,), "accession_id")
        if accession.status != "IN_CUSTODY":
            return _err(
                "accession_voided",
                "Accession %s is VOIDED; record a replacement cassette first." % accession.accession_id,
                "accession_id",
            )
        if accession.sample_type != "AIR":
            return _err(
                "wrong_sample_type",
                "Accession %s is a bulk sample; use record_bulk_analysis." % accession.accession_id,
                "accession_id",
            )
        volume = _finite_number(accession.sample_volume_liters)
        if volume is None or volume <= 0:
            return _err(
                "missing_sample_volume",
                "Accession %s carries no sampled air volume; the concentration cannot be reported."
                % accession.accession_id,
                "accession_id",
            )
        order = self._get_order(accession.sample_order_id, accession.sample_order_version)
        if order is None:
            return _err(
                "unknown_sample_order",
                "Accession %s cites an order version that is not stored." % accession.accession_id,
                "accession_id",
            )
        current = self._current_order(accession.sample_order_id)
        if current is None or current.version != order.version:
            return _err(
                "order_not_current",
                "Order %s version %s is superseded; new analyses require the current version."
                % (order.sample_order_id, order.version),
                "accession_id",
            )
        if order.status != "OPEN":
            return _err(
                "order_cancelled",
                "Order %s version %s is CANCELLED; this cassette cannot be analysed."
                % (order.sample_order_id, order.version),
                "accession_id",
            )
        moment = _parse_instant(analyzed_at)
        if moment is None:
            return _err(
                "invalid_analyzed_at",
                "analyzed_at must be an ISO-8601 instant with a UTC offset.",
                "analyzed_at",
            )
        requested = _parse_instant(order.requested_at)
        if requested is not None and moment < requested:
            return _err(
                "analyzed_at_before_request",
                "analyzed_at %s precedes the order's requested_at %s." % (analyzed_at, order.requested_at),
                "analyzed_at",
            )
        recorded = _parse_instant(accession.recorded_at)
        if recorded is not None and moment < recorded:
            return _err(
                "analyzed_at_before_accession",
                "analyzed_at %s precedes the accession recorded_at %s." % (analyzed_at, accession.recorded_at),
                "analyzed_at",
            )
        if moment > self._now():
            return _err(
                "future_analyzed_at",
                "analyzed_at %s is after the current instant %s." % (analyzed_at, self.config.current_time),
                "analyzed_at",
            )
        if not _is_int(fiber_count) or fiber_count < 0:
            return _err("invalid_fiber_count", "fiber_count must be an integer >= 0.", "fiber_count")
        concentration = _finite_number(fibers_per_cc)
        if concentration is None or concentration < 0:
            return _err(
                "invalid_fiber_concentration",
                "fibers_per_cc must be a finite number >= 0.",
                "fibers_per_cc",
            )
        if fiber_count == 0 and concentration != 0:
            return _err(
                "invalid_fiber_concentration",
                "fibers_per_cc must be 0 when fiber_count is 0.",
                "fibers_per_cc",
            )
        if not isinstance(field_blank_result, str) or field_blank_result not in ("PASS", "CONTAMINATED"):
            return _err(
                "invalid_field_blank",
                "field_blank_result must be PASS or CONTAMINATED.",
                "field_blank_result",
            )
        if not isinstance(method, str) or not method.strip():
            return _err("missing_method", "method is required, e.g. 'NIOSH 7400 PCM'.", "method")

        analysis_id, analysis_seq = self._allocate("analysis_seq", "AN-2026", self._analysis_id_taken)
        analysis = AnalysisRecord(
            analysis_id=analysis_id,
            accession_id=accession.accession_id,
            lab_sample_number=accession.lab_sample_number,
            sample_order_id=accession.sample_order_id,
            sample_order_version=accession.sample_order_version,
            sample_type="AIR",
            method=method,
            analyzed_at=analyzed_at,
            recorded_at=self.config.current_time,
            status="RECORDED",
            void_reason=None,
            material=None,
            asbestos_types=[],
            percent_asbestos=None,
            fiber_count=fiber_count,
            fibers_per_cc=concentration,
            field_blank_result=field_blank_result,
        )
        analyses = _insert_row(self.config.analyses, analysis, analysis.analysis_id)
        self._commit(analyses=analyses, analysis_seq=analysis_seq)
        return self._analysis_row(analysis)

    @tool
    def void_analysis(self, analysis_id: str, void_reason: Literal[
        "SAMPLE_MIXUP", "QC_FAILURE", "BLANK_CONTAMINATION", "OVERLOADED_FILTER", "INSUFFICIENT_MATERIAL"
    ]) -> dict:
        """Terminally retire a bench result that is invalid for analytical reasons.

        Preconditions: the analysis exists with status RECORDED and void_reason is one of
        SAMPLE_MIXUP, QC_FAILURE, BLANK_CONTAMINATION, OVERLOADED_FILTER or
        INSUFFICIENT_MATERIAL. Side effects: the analysis becomes VOID with that reason; the
        accession stays IN_CUSTODY, other analyses are untouched and exported report versions
        are never modified, so a bad value already sent is fixed only by a CORRECTED or VOID
        report version. A draft citing this analysis becomes unusable at export.

        Args:
            analysis_id: Analysis to retire, from list_accessions or get_analysis.
            void_reason: SAMPLE_MIXUP, QC_FAILURE, BLANK_CONTAMINATION, OVERLOADED_FILTER or INSUFFICIENT_MATERIAL.

        Returns:
            The analysis with status VOID and the given void_reason, all bench values unchanged.
            Refuses with already_voided or invalid_void_reason.
        """
        analysis = self._find_analysis(analysis_id)
        if analysis is None:
            return _err("unknown_analysis", "No analysis with ID %r." % (analysis_id,), "analysis_id")
        if analysis.status != "RECORDED":
            return _err(
                "already_voided",
                "Analysis %s is already VOID." % analysis.analysis_id,
                "analysis_id",
            )
        if not isinstance(void_reason, str) or void_reason not in ANALYSIS_VOID_REASONS:
            return _err(
                "invalid_void_reason",
                "void_reason must be one of SAMPLE_MIXUP, QC_FAILURE, BLANK_CONTAMINATION, OVERLOADED_FILTER, INSUFFICIENT_MATERIAL.",
                "void_reason",
            )
        updated = analysis.model_copy(update={"status": "VOID", "void_reason": void_reason})
        analyses = {
            key: (updated if row.analysis_id == analysis.analysis_id else row)
            for key, row in self.config.analyses.items()
        }
        self._commit(analyses=analyses)
        return self._analysis_row(updated)

    @tool
    def list_accessions(
        self,
        sample_order_id: Optional[str] = None,
        sample_order_version: Optional[int] = None,
        sample_type: Optional[str] = None,
        status: Optional[str] = None,
    ) -> dict:
        """List accessions with every transcribed chain-of-custody value and their analysis IDs.

        Pure read: never writes state. VOIDED accessions are never hidden. Rows are ordered by
        accession_id ascending.

        Args:
            sample_order_id: Restrict to one order business ID.
            sample_order_version: Restrict to one order version (use with sample_order_id).
            sample_type: Restrict to BULK or AIR accessions.
            status: Restrict to IN_CUSTODY or VOIDED.

        Returns:
            {"accessions": [...], "total": n}; each row carries the accession IDs, custody
            fields (position, sampling instants, flow rates, volume), status, void_reason,
            recorded_at and analysis_ids, voided analyses included.
        """
        if sample_order_id is not None and not isinstance(sample_order_id, str):
            return _err("invalid_filter", "sample_order_id must be a string.", "sample_order_id")
        if sample_order_version is not None and (not _is_int(sample_order_version) or sample_order_version < 1):
            return _err("invalid_filter", "sample_order_version must be an integer >= 1.", "sample_order_version")
        if sample_type is not None and sample_type not in ("BULK", "AIR"):
            return _err("invalid_filter", "sample_type must be BULK or AIR.", "sample_type")
        if status is not None and status not in ("IN_CUSTODY", "VOIDED"):
            return _err("invalid_filter", "status must be IN_CUSTODY or VOIDED.", "status")

        rows = sorted(self.config.accessions.values(), key=lambda a: a.accession_id)
        out = []
        for accession in rows:
            if sample_order_id is not None and accession.sample_order_id != sample_order_id:
                continue
            if sample_order_version is not None and accession.sample_order_version != sample_order_version:
                continue
            if sample_type is not None and accession.sample_type != sample_type:
                continue
            if status is not None and accession.status != status:
                continue
            analysis_ids = sorted(a.analysis_id for a in self._accession_analyses(accession.accession_id))
            out.append(self._accession_row(accession, analysis_ids))
        return {"accessions": out, "total": len(out)}

    @tool
    def get_analysis(self, analysis_id: str) -> dict:
        """Read one analysis record with every bench and QC value and the linked air volume.

        Pure read by analysis ID: never writes state. Voided analyses remain readable so the
        30-year retention surface keeps obsolete results.

        Args:
            analysis_id: Analysis ID from list_accessions, e.g. AN-2026-0001.

        Returns:
            The analysis with its accession and order identity, method, analyzed_at,
            recorded_at, status, void_reason, material, asbestos_types, percent_asbestos,
            fiber_count, fibers_per_cc, field_blank_result and the derived sample_volume_liters
            copied from the accession (null for BULK). Refuses unknown_analysis.
        """
        analysis = self._find_analysis(analysis_id)
        if analysis is None:
            return _err("unknown_analysis", "No analysis with ID %r." % (analysis_id,), "analysis_id")
        row = self._analysis_row(analysis)
        accession = self._find_accession(analysis.accession_id)
        row["sample_volume_liters"] = accession.sample_volume_liters if accession is not None else None
        return row

    @tool
    def prepare_bulk_report_draft(
        self,
        sample_order_id: str,
        sample_order_version: int,
        analysis_id: str,
    ) -> dict:
        """Assemble one bulk lab report draft from a single recorded PLM analysis.

        Preconditions: the order exists with the cited version current and OPEN; the analysis
        exists with status RECORDED, sample_type BULK and sits on that same order version; no
        non-VOID bulk report already covers that order version and material (void or correct
        that report first). Side effects: creates or replaces the single open draft for that
        order version and material, deriving result POSITIVE iff percent_asbestos is at or
        above 1.0 and forcing fibers_per_cc to null. No report version is consumed and no wire
        leaves the lab.

        Args:
            sample_order_id: Order business ID from list_received_sample_orders.
            sample_order_version: Exact order version being reported; must be current and OPEN.
            analysis_id: RECORDED bulk analysis from list_accessions supplying the reported values.

        Returns:
            The draft (draft_id DRF-2026-nnnn, material, analysis_id, derived result,
            percent_asbestos, method, analyzed_at, prepared_at) to pass to
            export_bulk_lab_report. Refusals include order_not_current, order_cancelled,
            analysis_voided, analysis_order_mismatch and duplicate_material_report.
        """
        if not isinstance(sample_order_id, str) or not sample_order_id.strip():
            return _err("order_not_current", "sample_order_id must name a received order.", "sample_order_id")
        if not _is_int(sample_order_version) or sample_order_version < 1:
            return _err("order_not_current", "sample_order_version must be an integer >= 1.", "sample_order_version")
        order = self._get_order(sample_order_id, sample_order_version)
        if order is None:
            return _err(
                "order_not_current",
                "No received sample order %s version %s." % (sample_order_id, sample_order_version),
                "sample_order_version",
            )
        current = self._current_order(sample_order_id)
        if current is None or current.version != order.version:
            return _err(
                "order_not_current",
                "Order %s version %s is superseded by version %s; a first report version requires the current version."
                % (sample_order_id, order.version, current.version if current is not None else "?"),
                "sample_order_version",
            )
        if order.status != "OPEN":
            return _err(
                "order_cancelled",
                "Order %s version %s is CANCELLED; no first report version can be prepared."
                % (sample_order_id, order.version),
                "sample_order_version",
            )
        analysis = self._find_analysis(analysis_id)
        if analysis is None:
            return _err("unknown_analysis", "No analysis with ID %r." % (analysis_id,), "analysis_id")
        if analysis.status != "RECORDED":
            return _err(
                "analysis_voided",
                "Analysis %s is VOID and cannot be reported." % analysis.analysis_id,
                "analysis_id",
            )
        if analysis.sample_type != "BULK":
            return _err(
                "wrong_sample_type",
                "Analysis %s is an AIR analysis; clearance results use prepare_clearance_report_draft."
                % analysis.analysis_id,
                "analysis_id",
            )
        if analysis.sample_order_id != order.sample_order_id or analysis.sample_order_version != order.version:
            return _err(
                "analysis_order_mismatch",
                "Analysis %s belongs to %s version %s, not %s version %s."
                % (
                    analysis.analysis_id,
                    analysis.sample_order_id,
                    analysis.sample_order_version,
                    order.sample_order_id,
                    order.version,
                ),
                "analysis_id",
            )
        for report in self._live_reports_for(order.sample_order_id, order.version, "BULK"):
            if report.status != "VOID" and report.material == analysis.material:
                return _err(
                    "duplicate_material_report",
                    "Bulk report %s already covers %s on order %s version %s; issue a CORRECTED or VOID version instead."
                    % (report.report_id, analysis.material, order.sample_order_id, order.version),
                    "analysis_id",
                )

        existing = None
        for draft in self.config.drafts.values():
            if (
                draft.sample_type == "BULK"
                and draft.sample_order_id == order.sample_order_id
                and draft.sample_order_version == order.version
                and draft.material == analysis.material
            ):
                existing = draft
                break

        draft_seq = self.config.draft_seq
        if existing is None:
            draft_id, draft_seq = self._allocate("draft_seq", "DRF-2026", self._draft_id_taken)
        else:
            draft_id = existing.draft_id

        percent = analysis.percent_asbestos if analysis.percent_asbestos is not None else 0.0
        result = "POSITIVE" if _dec(percent) >= self._acm_threshold() else "NEGATIVE"
        draft = LabReportDraft(
            draft_id=draft_id,
            sample_type="BULK",
            sample_order_id=order.sample_order_id,
            sample_order_version=order.version,
            material=analysis.material,
            analysis_id=analysis.analysis_id,
            analysis_ids=[],
            result=result,
            percent_asbestos=percent,
            fibers_per_cc=None,
            method=analysis.method,
            analyzed_at=analysis.analyzed_at,
            prepared_at=self.config.current_time,
        )
        drafts = dict(self.config.drafts)
        replaced = False
        for key, row in self.config.drafts.items():
            if row.draft_id == draft_id:
                drafts[key] = draft
                replaced = True
        if not replaced:
            drafts = _insert_row(drafts, draft, draft_id)
        self._commit(drafts=drafts, draft_seq=draft_seq)
        return self._draft_row(draft)

    @tool
    def prepare_clearance_report_draft(self, sample_order_id: str, sample_order_version: int) -> dict:
        """Assemble the set-level clearance report draft from the recorded air analyses of one order version.

        Preconditions: the order exists with the cited version current and OPEN; at least one
        RECORDED AIR analysis exists on it for an INSIDE cassette; no RECORDED analysis on it
        has a CONTAMINATED field blank (void it first); no non-VOID clearance report already
        covers that order version (correct or void it instead). Every RECORDED analysis on the
        version, INSIDE and OUTSIDE, contributes; the governing value is the highest INSIDE
        fibers_per_cc (ties broken by later analyzed_at, then higher analysis_id). Side
        effects: creates or replaces the single open draft for that order version, sets result
        PASS iff the governing value is at or below 0.01 fibers/cc, and nulls material and
        percent_asbestos.

        Args:
            sample_order_id: Air order business ID from list_received_sample_orders.
            sample_order_version: Exact air order version being reported; must be current and OPEN.

        Returns:
            The draft (draft_id DRF-2026-nnnn, contributing analysis_ids, derived result,
            fibers_per_cc, method and analyzed_at of the governing analysis) to pass to
            export_clearance_report. Refusals include order_not_current, no_inside_analysis,
            contaminated_field_blank and report_already_issued.
        """
        if not isinstance(sample_order_id, str) or not sample_order_id.strip():
            return _err("order_not_current", "sample_order_id must name a received order.", "sample_order_id")
        if not _is_int(sample_order_version) or sample_order_version < 1:
            return _err("order_not_current", "sample_order_version must be an integer >= 1.", "sample_order_version")
        order = self._get_order(sample_order_id, sample_order_version)
        if order is None:
            return _err(
                "order_not_current",
                "No received sample order %s version %s." % (sample_order_id, sample_order_version),
                "sample_order_version",
            )
        current = self._current_order(sample_order_id)
        if current is None or current.version != order.version:
            return _err(
                "order_not_current",
                "Order %s version %s is superseded by version %s; a first report version requires the current version."
                % (sample_order_id, order.version, current.version if current is not None else "?"),
                "sample_order_version",
            )
        if order.status != "OPEN":
            return _err(
                "order_cancelled",
                "Order %s version %s is CANCELLED; no first report version can be prepared."
                % (sample_order_id, order.version),
                "sample_order_version",
            )

        recorded = self._recorded_analyses(order.sample_order_id, order.version, "AIR")
        inside = [a for a in recorded if self._work_area(a.accession_id) == "INSIDE"]
        if not inside:
            return _err(
                "no_inside_analysis",
                "No RECORDED INSIDE air analysis exists on %s version %s; clearance needs at least one inside cassette result."
                % (order.sample_order_id, order.version),
                "sample_order_version",
            )
        contaminated = [a for a in recorded if a.field_blank_result == "CONTAMINATED"]
        if contaminated:
            return _err(
                "contaminated_field_blank",
                "Analysis %s has a CONTAMINATED field blank; void it before preparing a clearance report."
                % contaminated[0].analysis_id,
                "sample_order_version",
            )
        for report in self._live_reports_for(order.sample_order_id, order.version, "AIR"):
            if report.status != "VOID":
                return _err(
                    "report_already_issued",
                    "Clearance report %s already covers %s version %s; issue a CORRECTED or VOID version instead."
                    % (report.report_id, order.sample_order_id, order.version),
                    "sample_order_version",
                )

        governing = self._governing_inside(inside)
        concentration = governing.fibers_per_cc if governing.fibers_per_cc is not None else 0.0
        result = "PASS" if _dec(concentration) <= self._pcm_clearance() else "FAIL"

        existing = None
        for draft in self.config.drafts.values():
            if (
                draft.sample_type == "AIR"
                and draft.sample_order_id == order.sample_order_id
                and draft.sample_order_version == order.version
            ):
                existing = draft
                break
        draft_seq = self.config.draft_seq
        if existing is None:
            draft_id, draft_seq = self._allocate("draft_seq", "DRF-2026", self._draft_id_taken)
        else:
            draft_id = existing.draft_id

        draft = LabReportDraft(
            draft_id=draft_id,
            sample_type="AIR",
            sample_order_id=order.sample_order_id,
            sample_order_version=order.version,
            material=None,
            analysis_id=None,
            analysis_ids=[a.analysis_id for a in recorded],
            result=result,
            percent_asbestos=None,
            fibers_per_cc=concentration,
            method=governing.method,
            analyzed_at=governing.analyzed_at,
            prepared_at=self.config.current_time,
        )
        drafts = dict(self.config.drafts)
        replaced = False
        for key, row in self.config.drafts.items():
            if row.draft_id == draft_id:
                drafts[key] = draft
                replaced = True
        if not replaced:
            drafts = _insert_row(drafts, draft, draft_id)
        self._commit(drafts=drafts, draft_seq=draft_seq)
        return self._draft_row(draft)

    @tool
    def discard_report_draft(self, draft_id: str) -> dict:
        """Destroy an unsent report draft so a wrong draft never has to be exported.

        Preconditions: the draft exists and has not been consumed by an export. Side effects:
        the draft is deleted; no report ID is allocated, no version number is consumed and no
        wire leaves the laboratory.

        Args:
            draft_id: Draft ID returned by a prepare tool, e.g. DRF-2026-0001.

        Returns:
            {"draft_id": "DRF-...", "discarded": true}. Refuses draft_not_found for an unknown
            or already exported draft.
        """
        draft = self._find_draft(draft_id)
        if draft is None:
            return _err("draft_not_found", "No open draft with ID %r." % (draft_id,), "draft_id")
        drafts = {key: row for key, row in self.config.drafts.items() if row.draft_id != draft.draft_id}
        self._commit(drafts=drafts)
        return {"draft_id": draft.draft_id, "discarded": True}

    # ------------------------------------------------------------- bulk exports
    @tool
    def export_bulk_lab_report(
        self,
        version_kind: Literal["NEW", "CORRECTION", "VOID"] = "NEW",
        draft_id: Optional[str] = None,
        report_id: Optional[str] = None,
        analysis_id: Optional[str] = None,
    ) -> dict:
        """Issue the versioned bulk lab report wire to Bayside Abatement.

        NEW (default) needs a BULK draft prepared on a current OPEN order version; the values
        are recomputed from the cited analysis and any change refuses the export as
        stale_draft. CORRECTION needs report_id and analysis_id and issues the next version
        with status CORRECTED from that RECORDED analysis, keeping the same report_id, order
        identity and material; the order status is ignored because it restates work already
        performed. VOID needs report_id and issues the next version with status VOID repeating
        the superseded values; a VOID version is never superseded again.

        Args:
            version_kind: NEW (first version from a draft), CORRECTION (new version citing a replacement analysis) or VOID.
            draft_id: Required for NEW: draft from prepare_bulk_report_draft; omitted otherwise.
            report_id: Required for CORRECTION and VOID: existing bulk report business ID.
            analysis_id: Required for CORRECTION: the RECORDED bulk analysis on the same order version and material.

        Returns:
            Exactly the 14 wire keys: report_id (LAB-2026-nnnn), version, supersedes_version,
            status, sample_order_id, sample_order_version, sample_type, lab_id, material,
            result, percent_asbestos, fibers_per_cc, method and analyzed_at. Refusals include
            stale_draft, order_not_current, report_voided and analysis_mismatch.
        """
        kind = "NEW" if version_kind is None else version_kind
        if not isinstance(kind, str) or kind not in ("NEW", "CORRECTION", "VOID"):
            return _err("invalid_parameters", "version_kind must be NEW, CORRECTION or VOID.", "version_kind")
        if kind == "NEW":
            return self._export_bulk_new(draft_id, report_id, analysis_id)
        if kind == "CORRECTION":
            return self._export_bulk_correction(draft_id, report_id, analysis_id)
        return self._export_bulk_void(draft_id, report_id, analysis_id)

    def _export_bulk_new(self, draft_id, report_id, analysis_id) -> dict:
        if not isinstance(draft_id, str) or not draft_id.strip():
            return _err("invalid_parameters", "draft_id is required when version_kind is NEW.", "draft_id")
        if report_id is not None or analysis_id is not None:
            return _err(
                "invalid_parameters",
                "report_id and analysis_id must be omitted when version_kind is NEW.",
                "report_id",
            )
        draft = self._find_draft(draft_id)
        if draft is None:
            return _err("draft_not_found", "No open draft with ID %r." % (draft_id,), "draft_id")
        if draft.sample_type != "BULK":
            return _err(
                "invalid_parameters",
                "Draft %s is a clearance draft; use export_clearance_report." % draft.draft_id,
                "draft_id",
            )
        order = self._get_order(draft.sample_order_id, draft.sample_order_version)
        if order is None:
            return _err(
                "order_not_current",
                "Draft %s cites a sample order version that is not stored." % draft.draft_id,
                "draft_id",
            )
        current = self._current_order(draft.sample_order_id)
        if current is None or current.version != order.version:
            return _err(
                "order_not_current",
                "Order %s version %s is superseded by version %s; a first report version requires the current version."
                % (draft.sample_order_id, draft.sample_order_version, current.version if current is not None else "?"),
                "draft_id",
            )
        if order.status != "OPEN":
            return _err(
                "order_cancelled",
                "Order %s version %s is CANCELLED; no first report version can be issued."
                % (draft.sample_order_id, draft.sample_order_version),
                "draft_id",
            )
        analysis = self._find_analysis(draft.analysis_id)
        if (
            analysis is None
            or analysis.status != "RECORDED"
            or analysis.sample_type != "BULK"
            or analysis.sample_order_id != order.sample_order_id
            or analysis.sample_order_version != order.version
            or analysis.material != draft.material
        ):
            return _err(
                "stale_draft",
                "Draft %s cites evidence that changed; prepare it again before export." % draft.draft_id,
                "draft_id",
            )
        percent = analysis.percent_asbestos if analysis.percent_asbestos is not None else 0.0
        result = "POSITIVE" if _dec(percent) >= self._acm_threshold() else "NEGATIVE"
        if (
            percent != draft.percent_asbestos
            or result != draft.result
            or analysis.method != draft.method
            or analysis.analyzed_at != draft.analyzed_at
        ):
            return _err(
                "stale_draft",
                "Draft %s no longer matches analysis %s; prepare it again before export."
                % (draft.draft_id, analysis.analysis_id),
                "draft_id",
            )

        new_report_id, seq = self._allocate("bulk_report_seq", "LAB-2026", self._report_id_taken)
        report = LabReportVersion(
            report_id=new_report_id,
            version=1,
            supersedes_version=None,
            status="FINAL",
            sample_order_id=order.sample_order_id,
            sample_order_version=order.version,
            sample_type="BULK",
            lab_id=LAB_ID,
            material=analysis.material,
            result=result,
            percent_asbestos=percent,
            fibers_per_cc=None,
            method=analysis.method,
            analyzed_at=analysis.analyzed_at,
            contributing_analysis_ids=[analysis.analysis_id],
            exported_at=self.config.current_time,
        )
        reports = _insert_row(self.config.reports, report, _report_key(report.report_id, report.version))
        drafts = {key: row for key, row in self.config.drafts.items() if row.draft_id != draft.draft_id}
        self._commit(reports=reports, drafts=drafts, bulk_report_seq=seq)
        return self._report_wire(report)

    def _export_bulk_correction(self, draft_id, report_id, analysis_id) -> dict:
        if draft_id is not None:
            return _err(
                "invalid_parameters",
                "draft_id must be omitted when version_kind is CORRECTION.",
                "draft_id",
            )
        if not isinstance(report_id, str) or not report_id.strip():
            return _err(
                "invalid_parameters",
                "report_id is required when version_kind is CORRECTION or VOID.",
                "report_id",
            )
        if not isinstance(analysis_id, str) or not analysis_id.strip():
            return _err(
                "invalid_parameters",
                "analysis_id is required when version_kind is CORRECTION.",
                "analysis_id",
            )
        current = self._current_report(report_id)
        if current is None or current.sample_type != "BULK":
            return _err("report_not_found", "No bulk lab report with ID %r." % (report_id,), "report_id")
        if current.status == "VOID":
            return _err(
                "report_voided",
                "Report %s version %s is VOID and is never superseded again." % (report_id, current.version),
                "report_id",
            )
        analysis = self._find_analysis(analysis_id)
        if analysis is None:
            return _err("unknown_analysis", "No analysis with ID %r." % (analysis_id,), "analysis_id")
        if analysis.status != "RECORDED":
            return _err(
                "analysis_voided",
                "Analysis %s is VOID and cannot be reported." % analysis.analysis_id,
                "analysis_id",
            )
        if (
            analysis.sample_type != "BULK"
            or analysis.sample_order_id != current.sample_order_id
            or analysis.sample_order_version != current.sample_order_version
            or analysis.material != current.material
        ):
            return _err(
                "analysis_mismatch",
                "Analysis %s must be a RECORDED BULK analysis of %s on %s version %s."
                % (analysis_id, current.material, current.sample_order_id, current.sample_order_version),
                "analysis_id",
            )
        percent = analysis.percent_asbestos if analysis.percent_asbestos is not None else 0.0
        result = "POSITIVE" if _dec(percent) >= self._acm_threshold() else "NEGATIVE"
        report = LabReportVersion(
            report_id=current.report_id,
            version=current.version + 1,
            supersedes_version=current.version,
            status="CORRECTED",
            sample_order_id=current.sample_order_id,
            sample_order_version=current.sample_order_version,
            sample_type="BULK",
            lab_id=LAB_ID,
            material=current.material,
            result=result,
            percent_asbestos=percent,
            fibers_per_cc=None,
            method=analysis.method,
            analyzed_at=analysis.analyzed_at,
            contributing_analysis_ids=[analysis.analysis_id],
            exported_at=self.config.current_time,
        )
        reports = _insert_row(self.config.reports, report, _report_key(report.report_id, report.version))
        self._commit(reports=reports)
        return self._report_wire(report)

    def _export_bulk_void(self, draft_id, report_id, analysis_id) -> dict:
        if draft_id is not None or analysis_id is not None:
            return _err(
                "invalid_parameters",
                "draft_id and analysis_id must be omitted when version_kind is VOID.",
                "draft_id",
            )
        if not isinstance(report_id, str) or not report_id.strip():
            return _err(
                "invalid_parameters",
                "report_id is required when version_kind is CORRECTION or VOID.",
                "report_id",
            )
        current = self._current_report(report_id)
        if current is None or current.sample_type != "BULK":
            return _err("report_not_found", "No bulk lab report with ID %r." % (report_id,), "report_id")
        if current.status == "VOID":
            return _err(
                "report_voided",
                "Report %s version %s is VOID and is never superseded again." % (report_id, current.version),
                "report_id",
            )
        report = current.model_copy(
            update={
                "version": current.version + 1,
                "supersedes_version": current.version,
                "status": "VOID",
                "contributing_analysis_ids": list(current.contributing_analysis_ids),
                "exported_at": self.config.current_time,
            }
        )
        reports = _insert_row(self.config.reports, report, _report_key(report.report_id, report.version))
        self._commit(reports=reports)
        return self._report_wire(report)

    # -------------------------------------------------------- clearance exports
    def _clearance_state(self, sample_order_id: str, version: int):
        recorded = self._recorded_analyses(sample_order_id, version, "AIR")
        contaminated = [a for a in recorded if a.field_blank_result == "CONTAMINATED"]
        inside = [a for a in recorded if self._work_area(a.accession_id) == "INSIDE"]
        if not inside:
            return None, _err(
                "no_inside_analysis",
                "No RECORDED INSIDE air analysis exists on %s version %s; clearance needs at least one inside cassette result."
                % (sample_order_id, version),
                "report_id",
            )
        if contaminated:
            return None, _err(
                "contaminated_field_blank",
                "Analysis %s has a CONTAMINATED field blank; void it before issuing a clearance version."
                % contaminated[0].analysis_id,
                "report_id",
            )
        governing = self._governing_inside(inside)
        concentration = governing.fibers_per_cc if governing.fibers_per_cc is not None else 0.0
        result = "PASS" if _dec(concentration) <= self._pcm_clearance() else "FAIL"
        return {
            "recorded": recorded,
            "governing": governing,
            "fibers_per_cc": concentration,
            "result": result,
        }, None

    @tool
    def export_clearance_report(
        self,
        version_kind: Literal["NEW", "CORRECTION", "VOID"] = "NEW",
        draft_id: Optional[str] = None,
        report_id: Optional[str] = None,
    ) -> dict:
        """Issue the versioned clearance report wire to Bayside Abatement.

        NEW (default) needs an AIR draft prepared on a current OPEN order version; the
        governing INSIDE concentration is recomputed from the current RECORDED analyses and
        must equal the draft values or the export refuses as stale_draft. CORRECTION needs
        report_id and re-issues the next version with status PASS or FAIL again (the clearance
        vocabulary has no CORRECTED value, so a correction is expressed by version identity)
        from the current RECORDED analyses on the same order version; order status is ignored.
        VOID needs report_id and issues the next version with status VOID repeating the
        superseded result and values; a VOID version is never superseded again. PASS is issued
        iff the governing concentration is at or below 0.01 fibers/cc, compared unrounded.

        Args:
            version_kind: NEW (first version from a draft), CORRECTION (re-issued PASS/FAIL version) or VOID.
            draft_id: Required for NEW: draft from prepare_clearance_report_draft; omitted otherwise.
            report_id: Required for CORRECTION and VOID: existing clearance report business ID.

        Returns:
            Exactly the 14 wire keys: report_id (CLR-2026-nnnn), version, supersedes_version,
            status, sample_order_id, sample_order_version, sample_type, lab_id, null material,
            result, null percent_asbestos, fibers_per_cc, method and analyzed_at. Refusals
            include stale_draft, order_not_current, no_inside_analysis and contaminated_field_blank.
        """
        kind = "NEW" if version_kind is None else version_kind
        if not isinstance(kind, str) or kind not in ("NEW", "CORRECTION", "VOID"):
            return _err("invalid_parameters", "version_kind must be NEW, CORRECTION or VOID.", "version_kind")
        if kind == "NEW":
            return self._export_clearance_new(draft_id, report_id)
        if kind == "CORRECTION":
            return self._export_clearance_correction(draft_id, report_id)
        return self._export_clearance_void(draft_id, report_id)

    def _export_clearance_new(self, draft_id, report_id) -> dict:
        if not isinstance(draft_id, str) or not draft_id.strip():
            return _err("invalid_parameters", "draft_id is required when version_kind is NEW.", "draft_id")
        if report_id is not None:
            return _err(
                "invalid_parameters",
                "report_id must be omitted when version_kind is NEW.",
                "report_id",
            )
        draft = self._find_draft(draft_id)
        if draft is None:
            return _err("draft_not_found", "No open draft with ID %r." % (draft_id,), "draft_id")
        if draft.sample_type != "AIR":
            return _err(
                "invalid_parameters",
                "Draft %s is a bulk draft; use export_bulk_lab_report." % draft.draft_id,
                "draft_id",
            )
        order = self._get_order(draft.sample_order_id, draft.sample_order_version)
        if order is None:
            return _err(
                "order_not_current",
                "Draft %s cites a sample order version that is not stored." % draft.draft_id,
                "draft_id",
            )
        current = self._current_order(draft.sample_order_id)
        if current is None or current.version != order.version:
            return _err(
                "order_not_current",
                "Order %s version %s is superseded by version %s; a first report version requires the current version."
                % (draft.sample_order_id, draft.sample_order_version, current.version if current is not None else "?"),
                "draft_id",
            )
        if order.status != "OPEN":
            return _err(
                "order_cancelled",
                "Order %s version %s is CANCELLED; no first report version can be issued."
                % (draft.sample_order_id, draft.sample_order_version),
                "draft_id",
            )
        for cited_id in draft.analysis_ids:
            cited = self._find_analysis(cited_id)
            if cited is None or cited.status != "RECORDED":
                return _err(
                    "stale_draft",
                    "Draft %s cites analysis %s which is no longer RECORDED; prepare it again before export."
                    % (draft.draft_id, cited_id),
                    "draft_id",
                )
        state, failure = self._clearance_state(order.sample_order_id, order.version)
        if failure is not None:
            failure["error"]["field"] = "draft_id"
            return failure
        if (
            state["fibers_per_cc"] != draft.fibers_per_cc
            or state["result"] != draft.result
            or state["governing"].method != draft.method
            or state["governing"].analyzed_at != draft.analyzed_at
        ):
            return _err(
                "stale_draft",
                "Draft %s no longer matches the recorded clearance evidence; prepare it again before export."
                % draft.draft_id,
                "draft_id",
            )

        new_report_id, seq = self._allocate("clearance_report_seq", "CLR-2026", self._report_id_taken)
        report = LabReportVersion(
            report_id=new_report_id,
            version=1,
            supersedes_version=None,
            status=state["result"],
            sample_order_id=order.sample_order_id,
            sample_order_version=order.version,
            sample_type="AIR",
            lab_id=LAB_ID,
            material=None,
            result=state["result"],
            percent_asbestos=None,
            fibers_per_cc=state["fibers_per_cc"],
            method=state["governing"].method,
            analyzed_at=state["governing"].analyzed_at,
            contributing_analysis_ids=[a.analysis_id for a in state["recorded"]],
            exported_at=self.config.current_time,
        )
        reports = _insert_row(self.config.reports, report, _report_key(report.report_id, report.version))
        drafts = {key: row for key, row in self.config.drafts.items() if row.draft_id != draft.draft_id}
        self._commit(reports=reports, drafts=drafts, clearance_report_seq=seq)
        return self._report_wire(report)

    def _export_clearance_correction(self, draft_id, report_id) -> dict:
        if draft_id is not None:
            return _err(
                "invalid_parameters",
                "draft_id must be omitted when version_kind is CORRECTION.",
                "draft_id",
            )
        if not isinstance(report_id, str) or not report_id.strip():
            return _err(
                "invalid_parameters",
                "report_id is required when version_kind is CORRECTION or VOID.",
                "report_id",
            )
        current = self._current_report(report_id)
        if current is None or current.sample_type != "AIR":
            return _err("report_not_found", "No clearance report with ID %r." % (report_id,), "report_id")
        if current.status == "VOID":
            return _err(
                "report_voided",
                "Report %s version %s is VOID and is never superseded again." % (report_id, current.version),
                "report_id",
            )
        state, failure = self._clearance_state(current.sample_order_id, current.sample_order_version)
        if failure is not None:
            return failure
        report = LabReportVersion(
            report_id=current.report_id,
            version=current.version + 1,
            supersedes_version=current.version,
            status=state["result"],
            sample_order_id=current.sample_order_id,
            sample_order_version=current.sample_order_version,
            sample_type="AIR",
            lab_id=LAB_ID,
            material=None,
            result=state["result"],
            percent_asbestos=None,
            fibers_per_cc=state["fibers_per_cc"],
            method=state["governing"].method,
            analyzed_at=state["governing"].analyzed_at,
            contributing_analysis_ids=[a.analysis_id for a in state["recorded"]],
            exported_at=self.config.current_time,
        )
        reports = _insert_row(self.config.reports, report, _report_key(report.report_id, report.version))
        self._commit(reports=reports)
        return self._report_wire(report)

    def _export_clearance_void(self, draft_id, report_id) -> dict:
        if draft_id is not None:
            return _err(
                "invalid_parameters",
                "draft_id must be omitted when version_kind is VOID.",
                "draft_id",
            )
        if not isinstance(report_id, str) or not report_id.strip():
            return _err(
                "invalid_parameters",
                "report_id is required when version_kind is CORRECTION or VOID.",
                "report_id",
            )
        current = self._current_report(report_id)
        if current is None or current.sample_type != "AIR":
            return _err("report_not_found", "No clearance report with ID %r." % (report_id,), "report_id")
        if current.status == "VOID":
            return _err(
                "report_voided",
                "Report %s version %s is VOID and is never superseded again." % (report_id, current.version),
                "report_id",
            )
        report = current.model_copy(
            update={
                "version": current.version + 1,
                "supersedes_version": current.version,
                "status": "VOID",
                "contributing_analysis_ids": list(current.contributing_analysis_ids),
                "exported_at": self.config.current_time,
            }
        )
        reports = _insert_row(self.config.reports, report, _report_key(report.report_id, report.version))
        self._commit(reports=reports)
        return self._report_wire(report)

    @tool
    def list_lab_reports(
        self,
        report_id: Optional[str] = None,
        sample_order_id: Optional[str] = None,
        sample_type: Optional[str] = None,
        status: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """List every exported report version, including superseded and VOID versions.

        Pure read: never writes state and never re-dates an exported value. Rows are ordered by
        report_id then version; late_report records that the America/New_York date of
        exported_at fell after the cited order version's due_date.

        Args:
            report_id: Restrict to every version of one report business ID.
            sample_order_id: Restrict to reports citing one order business ID.
            sample_type: Restrict to BULK or AIR reports.
            status: One of FINAL, CORRECTED, VOID, PASS, FAIL.
            current_only: true returns only the highest version of each report; default false.

        Returns:
            {"reports": [...], "total": n}; each row holds the 14 wire keys plus
            contributing_analysis_ids, exported_at, is_current and late_report.
        """
        if report_id is not None and not isinstance(report_id, str):
            return _err("invalid_filter", "report_id must be a string.", "report_id")
        if sample_order_id is not None and not isinstance(sample_order_id, str):
            return _err("invalid_filter", "sample_order_id must be a string.", "sample_order_id")
        if sample_type is not None and sample_type not in ("BULK", "AIR"):
            return _err("invalid_filter", "sample_type must be BULK or AIR.", "sample_type")
        if status is not None and status not in BULK_REPORT_STATUSES + CLEARANCE_REPORT_STATUSES:
            return _err(
                "invalid_filter",
                "status must be one of FINAL, CORRECTED, VOID, PASS, FAIL.",
                "status",
            )
        flag = False if current_only is None else current_only
        if not isinstance(flag, bool):
            return _err("invalid_filter", "current_only must be true or false.", "current_only")

        rows = sorted(self.config.reports.values(), key=lambda r: (r.report_id, r.version))
        out = []
        for report in rows:
            if report_id is not None and report.report_id != report_id:
                continue
            if sample_order_id is not None and report.sample_order_id != sample_order_id:
                continue
            if sample_type is not None and report.sample_type != sample_type:
                continue
            if status is not None and report.status != status:
                continue
            current = self._current_report(report.report_id)
            is_current = current is not None and current.version == report.version
            if flag and not is_current:
                continue
            row = self._report_wire(report)
            row["contributing_analysis_ids"] = list(report.contributing_analysis_ids)
            row["exported_at"] = report.exported_at
            row["is_current"] = is_current
            row["late_report"] = self._is_late(report)
            out.append(row)
        return {"reports": out, "total": len(out)}

    def _is_late(self, report: LabReportVersion) -> bool:
        order = self._get_order(report.sample_order_id, report.sample_order_version)
        if order is None:
            return False
        due = _parse_date(order.due_date)
        exported = _parse_instant(report.exported_at)
        if due is None or exported is None:
            return False
        return _ny_date(exported) > due


TOOL_CLASS = HarborAnalytical
