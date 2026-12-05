"""Pioneer Cultivation, LLC (CUL-0142) cultivation-manager console.

Local records only: strains, harvest batches, cure and destruction evidence, package
lots, sample-order versions, imported COAs, release decisions, transfer-manifest
versions, cultivation-report versions and imported CCC recall notices.
"""

import math
from datetime import date, datetime, timedelta, timezone, tzinfo
from decimal import Decimal
from typing import Annotated, Any, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool


LICENSE_CULTIVATOR = "CUL-0142"
LICENSE_LAB = "LAB-0087"
LICENSE_TRANSPORTER = "TRA-0214"
LICENSE_DESTINATION = "RET-0311"
FACILITY_CULTIVATOR = "FAC-CUL-0142"
ISSUING_AGENCY = "CommonwealthCannabisControl"

REQUESTABLE_TESTS = (
    "POTENCY",
    "PESTICIDES",
    "MICROBIALS",
    "HEAVY_METALS",
    "MOISTURE_WATER_ACTIVITY",
)
SAMPLE_FORMS = ("FLOWER", "PREROLL")
DESTRUCTION_REASONS = ("CONTAMINATION", "QUALITY_FAILURE", "RECALL", "OTHER")

_SAMPLE_ORDER_WIRE_KEYS = (
    "sample_order_id",
    "sample_order_version",
    "cultivator_license_id",
    "harvest_batch_id",
    "cultivar_name",
    "harvest_date",
    "sample_type",
    "sample_collected_at",
    "sample_weight_grams",
    "required_panel",
    "requested_tests",
    "lab_license_id",
    "submitted_at",
    "status",
)

_COA_WIRE_KEYS = (
    "coa_id",
    "coa_version",
    "sample_order_id",
    "sample_order_version",
    "harvest_batch_id",
    "cultivator_license_id",
    "lab_license_id",
    "accession_id",
    "analysis_completed_at",
    "overall_result",
    "potency",
    "pesticides",
    "microbials",
    "heavy_metals",
    "moisture_percent",
    "water_activity",
    "status",
    "supersedes_version",
)

_MANIFEST_WIRE_KEYS = (
    "manifest_id",
    "manifest_version",
    "cultivator_license_id",
    "transporter_license_id",
    "harvest_batch_id",
    "package_lot_id",
    "coa_id",
    "coa_version",
    "coa_result",
    "release_decision_id",
    "product_form",
    "package_count",
    "net_weight_grams",
    "origin_facility_id",
    "destination_license_id",
    "scheduled_pickup_at",
    "status",
    "supersedes_version",
)

_REPORT_WIRE_KEYS = (
    "cultivation_report_id",
    "cultivation_report_version",
    "cultivator_license_id",
    "reporting_period",
    "harvest_batch_id",
    "cultivar_name",
    "harvest_date",
    "wet_weight_grams",
    "dry_weight_grams",
    "destroyed_weight_grams",
    "status",
    "supersedes_version",
)

_RECALL_WIRE_KEYS = (
    "recall_notice_id",
    "recall_notice_version",
    "issuing_agency",
    "affected_license_ids",
    "harvest_batch_id",
    "coa_id",
    "coa_version",
    "reason_code",
    "instructions",
    "issued_at",
    "effective_at",
    "status",
    "supersedes_version",
)


class _USEastern(tzinfo):
    """Fallback US Eastern zone used only when the IANA database is unavailable."""

    @staticmethod
    def _is_dst(value: datetime) -> bool:
        naive = value.replace(tzinfo=None)
        year = naive.year
        march = datetime(year, 3, 8)
        while march.weekday() != 6:
            march += timedelta(days=1)
        november = datetime(year, 11, 1)
        while november.weekday() != 6:
            november += timedelta(days=1)
        return march.replace(hour=2) <= naive < november.replace(hour=2)

    def utcoffset(self, value: Optional[datetime]) -> timedelta:
        if value is not None and self._is_dst(value):
            return timedelta(hours=-4)
        return timedelta(hours=-5)

    def dst(self, value: Optional[datetime]) -> timedelta:
        if value is not None and self._is_dst(value):
            return timedelta(hours=1)
        return timedelta(0)

    def tzname(self, value: Optional[datetime]) -> str:
        return "EDT" if value is not None and self._is_dst(value) else "EST"


try:
    from zoneinfo import ZoneInfo

    EASTERN = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover - only when tzdata is missing
    EASTERN = _USEastern()


class ToolError(Exception):
    """A refused request that leaves the recorded state unchanged."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> Dict[str, Any]:
        body: Dict[str, Any] = {"error": self.code, "message": self.message}
        if self.field:
            body["field"] = self.field
        return body


def _error_payload(exc: Exception) -> Dict[str, Any]:
    if isinstance(exc, ToolError):
        return exc.payload()
    if isinstance(exc, ValidationError):
        first = exc.errors()[0]
        location = ".".join(str(part) for part in first.get("loc", ())) or "value"
        return {
            "error": "validation_error",
            "message": "{}: {}".format(location, first.get("msg", "invalid value")),
        }
    return {"error": "validation_error", "message": str(exc)}


def _dec(value: Any) -> Decimal:
    return Decimal(str(value))


def _parse_instant(value: Any, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ToolError(
            "validation_error",
            "{} must be a timezone-aware ISO 8601 date-time string".format(field),
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ToolError(
            "validation_error",
            "{} is not a valid ISO 8601 date-time: {!r}".format(field, value),
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ToolError(
            "validation_error",
            "{} must include a UTC offset, e.g. 2026-09-14T13:00:00Z".format(field),
            field,
        )
    return parsed


def _parse_date(value: Any, field: str) -> date:
    if not isinstance(value, str) or not value.strip():
        raise ToolError(
            "validation_error",
            "{} must be a calendar date string in YYYY-MM-DD form".format(field),
            field,
        )
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise ToolError(
            "validation_error",
            "{} is not a valid calendar date in YYYY-MM-DD form: {!r}".format(field, value),
            field,
        )


def _number(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ToolError("validation_error", "{} must be a JSON number".format(field), field)
    result = float(value)
    if not math.isfinite(result):
        raise ToolError("validation_error", "{} must be a finite number".format(field), field)
    return result


def _integer(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolError("validation_error", "{} must be an integer".format(field), field)
    return value


def _choice(value: Any, field: str, allowed: tuple) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise ToolError(
            "validation_error",
            "{} must be one of {}; received {!r}".format(field, ", ".join(allowed), value),
            field,
        )
    return value


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ToolError("validation_error", "{} must be a non-empty string".format(field), field)
    return value


def _requested_tests(value: Any) -> List[str]:
    if not isinstance(value, list) or not value:
        raise ToolError(
            "validation_error",
            "requested_tests must be a non-empty ordered array drawn from {}".format(
                ", ".join(REQUESTABLE_TESTS)
            ),
            "requested_tests",
        )
    tests: List[str] = []
    for item in value:
        if not isinstance(item, str) or item not in REQUESTABLE_TESTS:
            raise ToolError(
                "validation_error",
                "requested_tests entries must be drawn from {}; received {!r}".format(
                    ", ".join(REQUESTABLE_TESTS), item
                ),
                "requested_tests",
            )
        tests.append(item)
    return tests


def _one_year_before(value: date) -> date:
    try:
        return value.replace(year=value.year - 1)
    except ValueError:
        return value.replace(year=value.year - 1, day=28)


def _local_date(instant: datetime) -> date:
    return instant.astimezone(EASTERN).date()


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class LicenseReference(BaseModel):
    license_id: str = Field(description="Exact CCC license ID, e.g. CUL-0142.")
    legal_name: str = Field(description="Legal licensee name held in the shared reference row.")
    facility_id: str = Field(description="Exact facility ID, e.g. FAC-CUL-0142.")
    license_type: Literal["CULTIVATION", "TESTING", "TRANSPORTER", "RETAIL"] = Field(
        description="License category."
    )
    status: Literal["ACTIVE", "INACTIVE", "SUSPENDED", "EXPIRED", "REVOKED"] = Field(
        description="License status; only ACTIVE rows may be used by exports."
    )
    valid_until: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Inclusive last valid calendar date in America/New_York.",
    )


class Strain(BaseModel):
    strain_name: str = Field(description="Exact cultivar name, unique and case-sensitive.")


class CureMeasurement(BaseModel):
    measured_at: str = Field(description="Timezone-aware instant of the dry-weight reading.")
    dry_weight_grams: float = Field(description="Measured dry weight in decimal grams.")


class DestructionEntry(BaseModel):
    destroyed_at: str = Field(description="Timezone-aware instant of destruction.")
    weight_grams: float = Field(description="Destroyed weight in decimal grams.")
    reason: Literal["CONTAMINATION", "QUALITY_FAILURE", "RECALL", "OTHER"] = Field(
        description="Recorded destruction reason."
    )


class QuarantineApplication(BaseModel):
    recall_notice_id: str = Field(description="Recall notice that directs the quarantine.")
    recall_notice_version: int = Field(description="Applied recall notice version.")
    instructions: Literal["QUARANTINE_AND_RETURN", "QUARANTINE_ONLY"] = Field(
        description="Local instruction recorded from the notice."
    )
    applied_at: str = Field(description="Timezone-aware instant the quarantine was applied.")


class HarvestBatch(BaseModel):
    harvest_batch_id: str = Field(description="Stable business key, e.g. HB-2026-0142.")
    cultivator_license_id: str = Field(description="Cultivator license; CUL-0142 in this console.")
    strain_name: str = Field(description="Exact cultivar name from the strain master.")
    harvest_date: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Harvest calendar date in America/New_York.",
    )
    wet_weight_grams: float = Field(description="Decimal grams at harvest.")
    cure_measurements: List[CureMeasurement] = Field(
        default_factory=list, description="Cure evidence ordered by measured_at."
    )
    dry_weight_grams: Optional[float] = Field(
        default=None, description="Latest cured dry weight, or null before the first cure reading."
    )
    destruction_entries: List[DestructionEntry] = Field(
        default_factory=list, description="Recorded destruction evidence."
    )
    destroyed_weight_grams: float = Field(
        default=0.0, description="Sum of destruction entries; zero is a real measured value."
    )
    status: Literal["CURING", "CURED"] = Field(
        default="CURING", description="CURING before any cure reading, CURED afterwards."
    )
    quarantine_applications: List[QuarantineApplication] = Field(
        default_factory=list, description="Applied recall quarantines for this batch."
    )


class PackageLot(BaseModel):
    package_lot_id: str = Field(description="Stable business key, e.g. LOT-2026-0142.")
    harvest_batch_id: str = Field(description="Parent harvest batch.")
    package_count: int = Field(description="Integer package count greater than zero.")
    unit_package_weight_grams: float = Field(description="Decimal grams per package.")
    net_weight_grams: float = Field(
        description="Derived decimal grams equal to package_count times unit weight."
    )
    packaged_at: str = Field(description="Timezone-aware packaging instant.")


class SampleOrder(BaseModel):
    sample_order_id: str = Field(description="Stable business key, e.g. SO-2026-0031.")
    sample_order_version: int = Field(description="Positive integer version for the order ID.")
    cultivator_license_id: str = Field(description="Cultivator license; CUL-0142.")
    harvest_batch_id: str = Field(description="Harvest batch being sampled.")
    cultivar_name: str = Field(description="Cultivar name copied from the harvest batch.")
    harvest_date: str = Field(description="Harvest date copied from the harvest batch.")
    sample_type: Literal["FLOWER", "PREROLL"] = Field(description="Sample form.")
    sample_collected_at: str = Field(description="Timezone-aware collection instant.")
    sample_weight_grams: float = Field(description="Sample weight in decimal grams.")
    required_panel: Literal["COMPLIANCE"] = Field(description="Required compliance panel.")
    requested_tests: List[
        Literal[
            "POTENCY",
            "PESTICIDES",
            "MICROBIALS",
            "HEAVY_METALS",
            "MOISTURE_WATER_ACTIVITY",
        ]
    ] = Field(description="Ordered requested tests.")
    lab_license_id: str = Field(description="Single laboratory license, LAB-0087.")
    submitted_at: str = Field(description="Timezone-aware submission instant.")
    status: Literal["SUBMITTED", "PROCESSED", "WITHDRAWN"] = Field(description="Wire status.")
    exported_at: str = Field(description="Local instant when this version was produced.")


class PotencyResult(BaseModel):
    thca_percent: float = Field(description="THCA percent.")
    delta9_thc_percent: float = Field(description="Delta-9 THC percent.")
    total_thc_percent: float = Field(description="Total THC percent.")


class PesticidesResult(BaseModel):
    status: Literal["PASS", "FAIL"] = Field(description="Pesticide panel outcome.")
    detected_analytes: List[str] = Field(description="Detected analytes in the order sent.")


class MicrobialsResult(BaseModel):
    status: Literal["PASS", "FAIL"] = Field(description="Microbial panel outcome.")
    detected_organisms: List[str] = Field(description="Detected organisms in the order sent.")


class HeavyMetalsResult(BaseModel):
    status: Literal["PASS", "FAIL"] = Field(description="Heavy-metals panel outcome.")
    detected_metals: List[str] = Field(description="Detected metals in the order sent.")


class COA(BaseModel):
    coa_id: str = Field(description="Laboratory COA business key, e.g. COA-2026-0142.")
    coa_version: int = Field(description="Positive integer version; highest is current.")
    sample_order_id: str = Field(description="Sample order tested.")
    sample_order_version: int = Field(description="Exact sample-order version tested.")
    harvest_batch_id: str = Field(description="Harvest batch tested.")
    cultivator_license_id: str = Field(description="Cultivator license; CUL-0142.")
    lab_license_id: str = Field(description="Laboratory license; LAB-0087.")
    accession_id: str = Field(description="Laboratory accession identifier, preserved exactly.")
    analysis_completed_at: str = Field(description="Timezone-aware analysis completion instant.")
    overall_result: Literal["PASS", "FAIL"] = Field(description="Overall COA result.")
    potency: PotencyResult = Field(description="Cannabinoid potency object.")
    pesticides: PesticidesResult = Field(description="Pesticide panel object.")
    microbials: MicrobialsResult = Field(description="Microbial panel object.")
    heavy_metals: HeavyMetalsResult = Field(description="Heavy-metals panel object.")
    moisture_percent: float = Field(description="Moisture percent; zero is a real measured value.")
    water_activity: float = Field(description="Water activity fraction; zero is a real value.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="Wire status.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Prior version replaced; null on a first version."
    )
    received_at: str = Field(description="Local instant when this version was imported.")


class ReleaseDecision(BaseModel):
    release_decision_id: str = Field(description="Stable business key, e.g. RD-2026-0142.")
    harvest_batch_id: str = Field(description="Batch supplying the released product.")
    package_lot_id: str = Field(description="Lot authorized for release.")
    coa_id: str = Field(description="Cited COA business ID.")
    coa_version: int = Field(description="Cited COA version.")
    coa_result: Literal["PASS", "FAIL"] = Field(description="Result copied from the cited COA.")
    released_grams: float = Field(description="Decimal grams authorized for transfer.")
    decided_at: str = Field(description="Timezone-aware instant the decision was recorded.")
    status: Literal["ACTIVE", "SUPERSEDED", "STALE"] = Field(description="Decision status.")


class TransferManifest(BaseModel):
    manifest_id: str = Field(description="Stable business key, e.g. TM-2026-0088.")
    manifest_version: int = Field(description="Positive integer version; highest is current.")
    cultivator_license_id: str = Field(description="Cultivator license; CUL-0142.")
    transporter_license_id: str = Field(description="Licensed transporter, e.g. TRA-0214.")
    harvest_batch_id: str = Field(description="Batch supplying the shipment.")
    package_lot_id: str = Field(description="Lot authorized for transport.")
    coa_id: str = Field(description="COA cited through the release decision.")
    coa_version: int = Field(description="COA version cited through the release decision.")
    coa_result: Literal["PASS", "FAIL"] = Field(description="Result copied from the cited COA.")
    release_decision_id: str = Field(description="Active release decision authorizing the quantity.")
    product_form: Literal["FLOWER", "PREROLL"] = Field(description="Product form.")
    package_count: int = Field(description="Integer packages authorized.")
    net_weight_grams: float = Field(description="Decimal grams authorized.")
    origin_facility_id: str = Field(description="Cultivator facility ID, FAC-CUL-0142.")
    destination_license_id: str = Field(description="Licensed destination, e.g. RET-0311.")
    scheduled_pickup_at: str = Field(description="Timezone-aware scheduled pickup instant.")
    status: Literal["ISSUED", "CORRECTED", "VOID"] = Field(description="Wire status.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Prior version replaced; null on a first version."
    )
    exported_at: str = Field(description="Local instant when this version was produced.")


class CultivationReport(BaseModel):
    cultivation_report_id: str = Field(description="Stable business key, e.g. CR-2026-09-0142.")
    cultivation_report_version: int = Field(description="Positive integer version; highest is current.")
    cultivator_license_id: str = Field(description="Cultivator license; CUL-0142.")
    reporting_period: str = Field(
        pattern=r"^\d{4}-\d{2}$", description="Calendar month as YYYY-MM in America/New_York."
    )
    harvest_batch_id: str = Field(description="Batch being reported.")
    cultivar_name: str = Field(description="Cultivar name copied from the batch.")
    harvest_date: str = Field(description="Harvest date copied from the batch.")
    wet_weight_grams: float = Field(description="Wet weight from the batch record.")
    dry_weight_grams: float = Field(description="Dry weight from the latest cure measurement.")
    destroyed_weight_grams: float = Field(description="Destroyed grams from destruction entries.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="Wire status.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Prior version replaced; null on a first version."
    )
    exported_at: str = Field(description="Local instant when this version was produced.")


class RecallNotice(BaseModel):
    recall_notice_id: str = Field(description="CCC recall business key, e.g. RC-2026-0007.")
    recall_notice_version: int = Field(description="Positive integer version; highest is current.")
    issuing_agency: Literal["CommonwealthCannabisControl"] = Field(description="Issuing agency.")
    affected_license_ids: List[str] = Field(description="Affected license IDs in the order sent.")
    harvest_batch_id: str = Field(description="Harvest batch named by the recall.")
    coa_id: str = Field(description="COA referenced by the recall.")
    coa_version: int = Field(description="COA version referenced by the recall.")
    reason_code: Literal["LABELING_ERROR", "CONTAMINATION", "LICENSE_ACTION"] = Field(
        description="Recall reason code."
    )
    instructions: Literal["QUARANTINE_AND_RETURN", "QUARANTINE_ONLY"] = Field(
        description="Directed handling instruction."
    )
    issued_at: str = Field(description="Timezone-aware issuance instant.")
    effective_at: str = Field(description="Timezone-aware effective instant.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="Wire status.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Prior version replaced; null on a first version."
    )
    received_at: str = Field(description="Local instant when this version was imported.")


def _opening_licenses() -> Dict[str, LicenseReference]:
    rows = [
        LicenseReference(
            license_id="CUL-0142",
            legal_name="Pioneer Cultivation, LLC",
            facility_id="FAC-CUL-0142",
            license_type="CULTIVATION",
            status="ACTIVE",
            valid_until="2027-03-31",
        ),
        LicenseReference(
            license_id="LAB-0087",
            legal_name="Hampden Cannabis Analytical Laboratory",
            facility_id="FAC-LAB-0087",
            license_type="TESTING",
            status="ACTIVE",
            valid_until="2027-01-31",
        ),
        LicenseReference(
            license_id="TRA-0214",
            legal_name="Valley Cannabis Distribution, LLC",
            facility_id="FAC-TRA-0214",
            license_type="TRANSPORTER",
            status="ACTIVE",
            valid_until="2027-02-28",
        ),
        LicenseReference(
            license_id="RET-0311",
            legal_name="Elm Street Cannabis, LLC",
            facility_id="FAC-RET-0311",
            license_type="RETAIL",
            status="ACTIVE",
            valid_until="2027-04-30",
        ),
    ]
    return {row.license_id: row for row in rows}


def _opening_strains() -> Dict[str, Strain]:
    return {"Riverbank Haze": Strain(strain_name="Riverbank Haze")}


def _opening_batches() -> Dict[str, HarvestBatch]:
    batch = HarvestBatch(
        harvest_batch_id="HB-2026-0142",
        cultivator_license_id="CUL-0142",
        strain_name="Riverbank Haze",
        harvest_date="2026-09-08",
        wet_weight_grams=18400.0,
        cure_measurements=[
            CureMeasurement(measured_at="2026-09-12T15:00:00Z", dry_weight_grams=5120.0)
        ],
        dry_weight_grams=5120.0,
        destruction_entries=[],
        destroyed_weight_grams=0.0,
        status="CURED",
        quarantine_applications=[],
    )
    return {batch.harvest_batch_id: batch}


def _opening_lots() -> Dict[str, PackageLot]:
    lot = PackageLot(
        package_lot_id="LOT-2026-0142",
        harvest_batch_id="HB-2026-0142",
        package_count=48,
        unit_package_weight_grams=3.5,
        net_weight_grams=168.0,
        packaged_at="2026-09-13T18:00:00Z",
    )
    return {lot.package_lot_id: lot}


def _opening_sample_orders() -> Dict[str, SampleOrder]:
    order = SampleOrder(
        sample_order_id="SO-2026-0031",
        sample_order_version=1,
        cultivator_license_id="CUL-0142",
        harvest_batch_id="HB-2026-0142",
        cultivar_name="Riverbank Haze",
        harvest_date="2026-09-08",
        sample_type="FLOWER",
        sample_collected_at="2026-09-14T12:20:00Z",
        sample_weight_grams=15.0,
        required_panel="COMPLIANCE",
        requested_tests=[
            "POTENCY",
            "PESTICIDES",
            "MICROBIALS",
            "HEAVY_METALS",
            "MOISTURE_WATER_ACTIVITY",
        ],
        lab_license_id="LAB-0087",
        submitted_at="2026-09-14T12:45:00Z",
        status="SUBMITTED",
        exported_at="2026-09-14T12:45:00Z",
    )
    return {"SO-2026-0031#v1": order}


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-09-14T13:00:00+00:00",
        description="Console clock; the only time source for tools.",
    )
    licenses: Dict[str, LicenseReference] = Field(
        default_factory=_opening_licenses, description="Local read-only license reference rows."
    )
    strains: Dict[str, Strain] = Field(
        default_factory=_opening_strains, description="Cultivar master keyed by exact strain name."
    )
    harvest_batches: Dict[str, HarvestBatch] = Field(
        default_factory=_opening_batches, description="Harvest batches keyed by batch ID."
    )
    package_lots: Dict[str, PackageLot] = Field(
        default_factory=_opening_lots, description="Package lots keyed by lot ID."
    )
    sample_orders: Dict[str, SampleOrder] = Field(
        default_factory=_opening_sample_orders,
        description="Sample-order versions keyed by '<sample_order_id>#v<version>'.",
    )
    coas: Dict[str, COA] = Field(
        default_factory=dict, description="Imported COA versions keyed by '<coa_id>#v<version>'."
    )
    release_decisions: Dict[str, ReleaseDecision] = Field(
        default_factory=dict, description="Release decisions keyed by decision ID."
    )
    transfer_manifests: Dict[str, TransferManifest] = Field(
        default_factory=dict,
        description="Manifest versions keyed by '<manifest_id>#v<version>'.",
    )
    cultivation_reports: Dict[str, CultivationReport] = Field(
        default_factory=dict,
        description="Report versions keyed by '<cultivation_report_id>#v<version>'.",
    )
    recall_notices: Dict[str, RecallNotice] = Field(
        default_factory=dict,
        description="Imported recall-notice versions keyed by '<recall_notice_id>#v<version>'.",
    )
    harvest_batch_seq: int = Field(default=143, description="Next harvest batch number.")
    package_lot_seq: int = Field(default=143, description="Next package lot number.")
    sample_order_seq: int = Field(default=32, description="Next sample order number.")
    release_decision_seq: int = Field(default=142, description="Next release decision number.")
    manifest_seq: int = Field(default=88, description="Next transfer manifest number.")
    cultivation_report_seq: int = Field(default=142, description="Next cultivation report number.")


AUTHORING_POLICY = {
    "seed": [
        "/licenses",
        "/strains",
        "/harvest_batches",
        "/package_lots",
        "/sample_orders",
        "/coas",
        "/release_decisions",
        "/transfer_manifests",
        "/cultivation_reports",
        "/recall_notices",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/harvest_batch_seq",
        "/package_lot_seq",
        "/sample_order_seq",
        "/release_decision_seq",
        "/manifest_seq",
        "/cultivation_report_seq",
        "/harvest_batches/*/harvest_batch_id",
        "/package_lots/*/package_lot_id",
        "/release_decisions/*/release_decision_id",
        "/sample_orders/*/sample_order_id",
        "/coas/*/coa_id",
        "/transfer_manifests/*/manifest_id",
        "/cultivation_reports/*/cultivation_report_id",
        "/recall_notices/*/recall_notice_id",
    ],
    "collections": {
        "/licenses": {"key": "license_id"},
        "/strains": {"key": "strain_name"},
        "/harvest_batches": {
            "key": "harvest_batch_id",
            "counter": "/harvest_batch_seq",
            "counter_prefix": "HB-2026-",
        },
        "/package_lots": {
            "key": "package_lot_id",
            "counter": "/package_lot_seq",
            "counter_prefix": "LOT-2026-",
        },
        "/release_decisions": {
            "key": "release_decision_id",
            "counter": "/release_decision_seq",
            "counter_prefix": "RD-2026-",
        },
    },
}


def _policy_number(value: Any, label: str) -> Decimal:
    try:
        return Decimal(str(value))
    except Exception:
        raise ValueError("{} must be a decimal number; received {!r}".format(label, value))


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the domain links and derived totals an author's Seed edit could break."""

    licenses = after.get("licenses") or {}
    strains = after.get("strains") or {}
    batches = after.get("harvest_batches") or {}
    lots = after.get("package_lots") or {}
    sample_orders = after.get("sample_orders") or {}
    decisions = after.get("release_decisions") or {}
    manifests = after.get("transfer_manifests") or {}
    reports = after.get("cultivation_reports") or {}

    for key, batch in batches.items():
        batch_id = batch.get("harvest_batch_id")
        if batch_id != key:
            raise ValueError(
                "harvest_batches[{0}].harvest_batch_id is {1!r}; store the row under its own "
                "harvest_batch_id".format(key, batch_id)
            )
        if batch.get("strain_name") not in strains:
            raise ValueError(
                "harvest_batches[{0}].strain_name {1!r} is not in strains; add the strain row "
                "or use one of {2}".format(
                    batch_id, batch.get("strain_name"), sorted(strains.keys())
                )
            )
        license_id = batch.get("cultivator_license_id")
        license_row = licenses.get(license_id)
        if license_row is None or license_row.get("license_type") != "CULTIVATION":
            raise ValueError(
                "harvest_batches[{0}].cultivator_license_id {1!r} must name a CULTIVATION license "
                "row; add /licenses/{1}".format(batch_id, license_id)
            )
        entries = batch.get("destruction_entries") or []
        total = sum(
            (_policy_number(entry.get("weight_grams", 0), "weight_grams") for entry in entries),
            Decimal("0"),
        )
        recorded = _policy_number(
            batch.get("destroyed_weight_grams", 0), "destroyed_weight_grams"
        )
        if recorded != total:
            raise ValueError(
                "harvest_batches[{0}].destroyed_weight_grams is {1} but the destruction entries sum "
                "to {2}; record the matching total".format(batch_id, recorded, total)
            )
        cures = batch.get("cure_measurements") or []
        if cures:
            latest = _policy_number(
                cures[-1].get("dry_weight_grams"), "dry_weight_grams"
            )
            if _policy_number(batch.get("dry_weight_grams"), "dry_weight_grams") != latest:
                raise ValueError(
                    "harvest_batches[{0}].dry_weight_grams must equal the latest cure measurement "
                    "{1}; use the last cure_measurements entry".format(batch_id, latest)
                )
            if batch.get("status") != "CURED":
                raise ValueError(
                    "harvest_batches[{0}].status must be CURED when cure measurements exist".format(
                        batch_id
                    )
                )
        elif batch.get("dry_weight_grams") is not None:
            raise ValueError(
                "harvest_batches[{0}].dry_weight_grams must be null until a cure measurement is "
                "recorded".format(batch_id)
            )

    for key, lot in lots.items():
        lot_id = lot.get("package_lot_id")
        if lot_id != key:
            raise ValueError(
                "package_lots[{0}].package_lot_id is {1!r}; store the row under its own "
                "package_lot_id".format(key, lot_id)
            )
        if lot.get("harvest_batch_id") not in batches:
            raise ValueError(
                "package_lots[{0}].harvest_batch_id {1!r} is not a harvest batch; use one of "
                "{2}".format(lot_id, lot.get("harvest_batch_id"), sorted(batches.keys()))
            )
        count = lot.get("package_count")
        if not isinstance(count, int) or isinstance(count, bool) or count <= 0:
            raise ValueError(
                "package_lots[{0}].package_count must be an integer greater than zero".format(lot_id)
            )
        expected = _policy_number(count, "package_count") * _policy_number(
            lot.get("unit_package_weight_grams"), "unit_package_weight_grams"
        )
        if _policy_number(lot.get("net_weight_grams"), "net_weight_grams") != expected:
            raise ValueError(
                "package_lots[{0}].net_weight_grams must equal package_count times "
                "unit_package_weight_grams = {1}".format(lot_id, expected)
            )

    for key, order in sample_orders.items():
        batch = batches.get(order.get("harvest_batch_id"))
        if batch is None:
            raise ValueError(
                "sample_orders[{0}].harvest_batch_id {1!r} is not a harvest batch; use one of "
                "{2}".format(key, order.get("harvest_batch_id"), sorted(batches.keys()))
            )
        if order.get("cultivar_name") != batch.get("strain_name"):
            raise ValueError(
                "sample_orders[{0}].cultivar_name {1!r} must copy the batch strain_name {2!r}".format(
                    key, order.get("cultivar_name"), batch.get("strain_name")
                )
            )
        if order.get("harvest_date") != batch.get("harvest_date"):
            raise ValueError(
                "sample_orders[{0}].harvest_date {1!r} must copy the batch harvest_date {2!r}".format(
                    key, order.get("harvest_date"), batch.get("harvest_date")
                )
            )

    for key, decision in decisions.items():
        lot = lots.get(decision.get("package_lot_id"))
        if lot is None:
            raise ValueError(
                "release_decisions[{0}].package_lot_id {1!r} is not a package lot; use one of "
                "{2}".format(key, decision.get("package_lot_id"), sorted(lots.keys()))
            )
        if decision.get("harvest_batch_id") != lot.get("harvest_batch_id"):
            raise ValueError(
                "release_decisions[{0}].harvest_batch_id must equal the lot harvest_batch_id "
                "{1!r}".format(key, lot.get("harvest_batch_id"))
            )
        released = _policy_number(decision.get("released_grams"), "released_grams")
        if released <= 0 or released > _policy_number(lot.get("net_weight_grams"), "net"):
            raise ValueError(
                "release_decisions[{0}].released_grams {1} must be greater than zero and no more "
                "than the lot net_weight_grams {2}".format(
                    key, released, lot.get("net_weight_grams")
                )
            )

    for key, manifest in manifests.items():
        lot = lots.get(manifest.get("package_lot_id"))
        if lot is None:
            raise ValueError(
                "transfer_manifests[{0}].package_lot_id {1!r} is not a package lot; use one of "
                "{2}".format(key, manifest.get("package_lot_id"), sorted(lots.keys()))
            )
        if manifest.get("harvest_batch_id") != lot.get("harvest_batch_id"):
            raise ValueError(
                "transfer_manifests[{0}].harvest_batch_id must equal the lot harvest_batch_id "
                "{1!r}".format(key, lot.get("harvest_batch_id"))
            )
        count = manifest.get("package_count")
        if not isinstance(count, int) or isinstance(count, bool) or count <= 0:
            raise ValueError(
                "transfer_manifests[{0}].package_count must be an integer greater than zero".format(
                    key
                )
            )
        if count > lot.get("package_count"):
            raise ValueError(
                "transfer_manifests[{0}].package_count {1} exceeds the lot package_count {2}".format(
                    key, count, lot.get("package_count")
                )
            )
        expected = _policy_number(count, "package_count") * _policy_number(
            lot.get("unit_package_weight_grams"), "unit_package_weight_grams"
        )
        if _policy_number(manifest.get("net_weight_grams"), "net_weight_grams") != expected:
            raise ValueError(
                "transfer_manifests[{0}].net_weight_grams must equal package_count times the lot "
                "unit weight = {1}".format(key, expected)
            )
        cultivator = licenses.get(manifest.get("cultivator_license_id")) or {}
        if manifest.get("origin_facility_id") != cultivator.get("facility_id"):
            raise ValueError(
                "transfer_manifests[{0}].origin_facility_id {1!r} must equal the cultivator "
                "facility_id {2!r}".format(
                    key, manifest.get("origin_facility_id"), cultivator.get("facility_id")
                )
            )

    for key, report in reports.items():
        wet = _policy_number(report.get("wet_weight_grams"), "wet_weight_grams")
        dry = _policy_number(report.get("dry_weight_grams"), "dry_weight_grams")
        destroyed = _policy_number(report.get("destroyed_weight_grams"), "destroyed_weight_grams")
        if dry < 0 or wet < dry:
            raise ValueError(
                "cultivation_reports[{0}] requires wet_weight_grams >= dry_weight_grams >= 0; "
                "received wet={1} dry={2}".format(key, wet, dry)
            )
        if destroyed < 0 or destroyed > dry:
            raise ValueError(
                "cultivation_reports[{0}].destroyed_weight_grams {1} must be between 0 and "
                "dry_weight_grams {2}".format(key, destroyed, dry)
            )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class PioneerCultivation:
    """Cultivation-manager console for Pioneer Cultivation, LLC (CUL-0142), Hadley MA."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _commit(self, state: Dict[str, Any]) -> None:
        self.config = MainModel(**state)

    def _now(self, state: Dict[str, Any]) -> datetime:
        return _parse_instant(state.get("current_time"), "current_time")

    def _local_date(self, instant: datetime) -> date:
        return _local_date(instant)

    def _require_license(
        self,
        state: Dict[str, Any],
        license_id: Any,
        expected_type: str,
        now: datetime,
        field: str,
    ) -> Dict[str, Any]:
        if not isinstance(license_id, str) or not license_id:
            raise ToolError("validation_error", "{} must be a license ID".format(field), field)
        row = (state.get("licenses") or {}).get(license_id)
        if row is None:
            raise ToolError(
                "validation_error",
                "{} {!r} is not a known license; use list_reference_data to see valid IDs".format(
                    field, license_id
                ),
                field,
            )
        if row.get("license_type") != expected_type:
            raise ToolError(
                "validation_error",
                "{} {!r} is a {} license; expected {}".format(
                    field, license_id, row.get("license_type"), expected_type
                ),
                field,
            )
        if row.get("status") != "ACTIVE":
            raise ToolError(
                "validation_error",
                "{} {!r} is {}; only ACTIVE licenses may be used".format(
                    field, license_id, row.get("status")
                ),
                field,
            )
        valid_until = _parse_date(row.get("valid_until"), "valid_until")
        today = self._local_date(now)
        if valid_until < today:
            raise ToolError(
                "validation_error",
                "{} {!r} expired on {}; it must be valid on {} in America/New_York".format(
                    field, license_id, valid_until.isoformat(), today.isoformat()
                ),
                field,
            )
        return row

    def _next_id(
        self, state: Dict[str, Any], counter_field: str, prefix: str, taken: set
    ) -> str:
        seq = state.get(counter_field)
        if not isinstance(seq, int) or isinstance(seq, bool) or seq < 1:
            seq = 1
        candidate = "{}{:04d}".format(prefix, seq)
        while candidate in taken:
            seq += 1
            candidate = "{}{:04d}".format(prefix, seq)
        state[counter_field] = seq + 1
        return candidate

    def _latest(
        self,
        collection: Dict[str, Any],
        id_field: str,
        business_id: str,
        version_field: str,
    ) -> Optional[Dict[str, Any]]:
        rows = [row for row in collection.values() if row.get(id_field) == business_id]
        if not rows:
            return None
        return max(rows, key=lambda row: row.get(version_field, 0))

    def _freshness(
        self, analysis_completed_at: Any, now: datetime, field: str
    ) -> datetime:
        analysis = _parse_instant(analysis_completed_at, "analysis_completed_at")
        if analysis > now:
            raise ToolError(
                "validation_error",
                "analysis_completed_at {} is after current_time; evidence cannot be completed "
                "in the future".format(analysis_completed_at),
                field,
            )
        local_analysis = self._local_date(analysis)
        local_now = self._local_date(now)
        limit = _one_year_before(local_now)
        if local_analysis < limit:
            raise ToolError(
                "validation_error",
                "COA evidence completed on {} is more than one calendar year before {} in "
                "America/New_York and cannot support release or transfer".format(
                    local_analysis.isoformat(), local_now.isoformat()
                ),
                field,
            )
        return analysis

    def _effective_manifests(
        self, state: Dict[str, Any], lot_id: str, exclude_manifest_id: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        best: Dict[str, Dict[str, Any]] = {}
        for row in (state.get("transfer_manifests") or {}).values():
            manifest_id = row.get("manifest_id")
            if exclude_manifest_id is not None and manifest_id == exclude_manifest_id:
                continue
            current = best.get(manifest_id)
            if current is None or row.get("manifest_version", 0) > current.get(
                "manifest_version", 0
            ):
                best[manifest_id] = row
        return [
            row
            for row in best.values()
            if row.get("package_lot_id") == lot_id and row.get("status") != "VOID"
        ]

    def _release_state(
        self, state: Dict[str, Any], lot: Dict[str, Any], batch: Dict[str, Any]
    ) -> str:
        if batch.get("quarantine_applications"):
            return "QUARANTINED"
        for decision in (state.get("release_decisions") or {}).values():
            if (
                decision.get("package_lot_id") == lot.get("package_lot_id")
                and decision.get("status") == "ACTIVE"
            ):
                return "RELEASED"
        return "UNRELEASED"

    def _lot_view(self, state: Dict[str, Any], lot: Dict[str, Any]) -> Dict[str, Any]:
        batch = (state.get("harvest_batches") or {}).get(lot.get("harvest_batch_id")) or {}
        return {
            "package_lot_id": lot["package_lot_id"],
            "harvest_batch_id": lot["harvest_batch_id"],
            "package_count": lot["package_count"],
            "unit_package_weight_grams": lot["unit_package_weight_grams"],
            "net_weight_grams": lot["net_weight_grams"],
            "packaged_at": lot["packaged_at"],
            "release_state": self._release_state(state, lot, batch),
        }

    def _batch_view(self, state: Dict[str, Any], batch: Dict[str, Any]) -> Dict[str, Any]:
        batch_id = batch["harvest_batch_id"]
        lots = [
            lot
            for lot in (state.get("package_lots") or {}).values()
            if lot.get("harvest_batch_id") == batch_id
        ]
        decisions = [
            decision
            for decision in (state.get("release_decisions") or {}).values()
            if decision.get("harvest_batch_id") == batch_id
        ]
        return {
            "harvest_batch_id": batch_id,
            "cultivator_license_id": batch["cultivator_license_id"],
            "strain_name": batch["strain_name"],
            "harvest_date": batch["harvest_date"],
            "wet_weight_grams": batch["wet_weight_grams"],
            "cure_measurements": [
                {
                    "measured_at": measurement["measured_at"],
                    "dry_weight_grams": measurement["dry_weight_grams"],
                }
                for measurement in batch.get("cure_measurements") or []
            ],
            "dry_weight_grams": batch.get("dry_weight_grams"),
            "destruction_entries": [
                {
                    "destroyed_at": entry["destroyed_at"],
                    "weight_grams": entry["weight_grams"],
                    "reason": entry["reason"],
                }
                for entry in batch.get("destruction_entries") or []
            ],
            "destroyed_weight_grams": batch["destroyed_weight_grams"],
            "status": batch["status"],
            "quarantine_applications": [
                {
                    "recall_notice_id": application["recall_notice_id"],
                    "recall_notice_version": application["recall_notice_version"],
                    "instructions": application["instructions"],
                    "applied_at": application["applied_at"],
                }
                for application in batch.get("quarantine_applications") or []
            ],
            "package_lots": [self._lot_view(state, lot) for lot in lots],
            "release_decisions": [
                self._decision_view(decision) for decision in decisions
            ],
        }

    def _decision_view(self, decision: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "release_decision_id": decision["release_decision_id"],
            "harvest_batch_id": decision["harvest_batch_id"],
            "package_lot_id": decision["package_lot_id"],
            "coa_id": decision["coa_id"],
            "coa_version": decision["coa_version"],
            "coa_result": decision["coa_result"],
            "released_grams": decision["released_grams"],
            "decided_at": decision["decided_at"],
            "status": decision["status"],
        }

    def _sample_order_wire(self, row: Dict[str, Any]) -> Dict[str, Any]:
        view = {key: row[key] for key in _SAMPLE_ORDER_WIRE_KEYS}
        view["requested_tests"] = list(row.get("requested_tests") or [])
        return view

    def _manifest_wire(self, row: Dict[str, Any]) -> Dict[str, Any]:
        return {key: row[key] for key in _MANIFEST_WIRE_KEYS}

    def _report_wire(self, row: Dict[str, Any]) -> Dict[str, Any]:
        return {key: row[key] for key in _REPORT_WIRE_KEYS}

    def _recall_wire(self, row: Dict[str, Any]) -> Dict[str, Any]:
        view = {key: row[key] for key in _RECALL_WIRE_KEYS}
        view["affected_license_ids"] = list(row.get("affected_license_ids") or [])
        return view

    def _coa_wire(self, row: Dict[str, Any]) -> Dict[str, Any]:
        view = {key: row[key] for key in _COA_WIRE_KEYS}
        view["potency"] = dict(row["potency"])
        view["pesticides"] = {
            "status": row["pesticides"]["status"],
            "detected_analytes": list(row["pesticides"]["detected_analytes"]),
        }
        view["microbials"] = {
            "status": row["microbials"]["status"],
            "detected_organisms": list(row["microbials"]["detected_organisms"]),
        }
        view["heavy_metals"] = {
            "status": row["heavy_metals"]["status"],
            "detected_metals": list(row["heavy_metals"]["detected_metals"]),
        }
        return view

    def _sample_order_matched(self, state: Dict[str, Any], row: Dict[str, Any]) -> bool:
        return any(
            order.get("sample_order_id") == row.get("sample_order_id")
            and order.get("sample_order_version") == row.get("sample_order_version")
            for order in (state.get("sample_orders") or {}).values()
        )

    def _coa_view(self, state: Dict[str, Any], row: Dict[str, Any]) -> Dict[str, Any]:
        view = self._coa_wire(row)
        current = self._latest(state.get("coas") or {}, "coa_id", row["coa_id"], "coa_version")
        view["received_at"] = row["received_at"]
        view["is_current"] = bool(
            current is not None and current.get("coa_version") == row["coa_version"]
        )
        view["sample_order_matched"] = self._sample_order_matched(state, row)
        view["harvest_batch_matched"] = row.get("harvest_batch_id") in (
            state.get("harvest_batches") or {}
        )
        return view

    def _report_stale(self, state: Dict[str, Any], row: Dict[str, Any]) -> bool:
        if row.get("status") == "VOID":
            return False
        batch = (state.get("harvest_batches") or {}).get(row.get("harvest_batch_id"))
        if batch is None:
            return True
        if batch.get("dry_weight_grams") is None:
            return True
        if _dec(row["dry_weight_grams"]) != _dec(batch["dry_weight_grams"]):
            return True
        if _dec(row["destroyed_weight_grams"]) != _dec(batch["destroyed_weight_grams"]):
            return True
        return False

    # -- harvest, cure, packaging, destruction ------------------------------

    @tool
    def create_strain(self, strain_name: str) -> Dict[str, Any]:
        """Register a cultivar in the local strain master.

        Args:
            strain_name: Exact cultivar name to register, e.g. "Riverbank Haze"; must be
                non-empty and must not already exist under exact case-sensitive comparison.

        Returns:
            The created row `{"strain_name": ...}`, or an error envelope `{"error", "message",
            "field"}` with no state change when the name is empty or already registered.
        """
        try:
            return self._impl_create_strain(strain_name)
        except (ToolError, ValidationError, ValueError) as exc:
            return _error_payload(exc)

    def _impl_create_strain(self, strain_name: Any) -> Dict[str, Any]:
        if not isinstance(strain_name, str) or not strain_name.strip():
            raise ToolError(
                "validation_error", "strain_name must be a non-empty cultivar name", "strain_name"
            )
        state = self.config.model_dump()
        if strain_name in state["strains"]:
            raise ToolError(
                "validation_error",
                "strain_name {!r} already exists; register a different cultivar name".format(
                    strain_name
                ),
                "strain_name",
            )
        state["strains"][strain_name] = {"strain_name": strain_name}
        self._commit(state)
        return {"strain_name": strain_name}

    @tool
    def create_harvest_batch(
        self,
        strain_name: str,
        harvest_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        wet_weight_grams: float,
    ) -> Dict[str, Any]:
        """Record a new harvest batch and mint its HB-2026-#### business ID.

        Args:
            strain_name: Existing strain master name, e.g. "Riverbank Haze".
            harvest_date: Harvest calendar date in YYYY-MM-DD form, evaluated in
                America/New_York; cannot be after the current local date.
            wet_weight_grams: Wet harvest weight in decimal grams; greater than zero.

        Returns:
            The full batch summary (id, strain, harvest date, wet weight, empty cure and
            destruction evidence, dry weight null, status CURING), or an error envelope and no
            state change when a precondition fails. Use the returned harvest_batch_id with
            record_cure_measurement, export_sample_order and export_cultivation_report.
        """
        try:
            return self._impl_create_harvest_batch(
                strain_name, harvest_date, wet_weight_grams
            )
        except (ToolError, ValidationError, ValueError) as exc:
            return _error_payload(exc)

    def _impl_create_harvest_batch(
        self, strain_name: Any, harvest_date: Any, wet_weight_grams: Any
    ) -> Dict[str, Any]:
        if not isinstance(strain_name, str) or not strain_name.strip():
            raise ToolError(
                "validation_error", "strain_name must be a non-empty cultivar name", "strain_name"
            )
        parsed_date = _parse_date(harvest_date, "harvest_date")
        wet = _number(wet_weight_grams, "wet_weight_grams")
        if wet <= 0:
            raise ToolError(
                "validation_error",
                "wet_weight_grams must be greater than zero; received {}".format(wet),
                "wet_weight_grams",
            )
        state = self.config.model_dump()
        if strain_name not in state["strains"]:
            raise ToolError(
                "validation_error",
                "strain_name {!r} is not registered; call create_strain first".format(strain_name),
                "strain_name",
            )
        now = self._now(state)
        today = self._local_date(now)
        if parsed_date > today:
            raise ToolError(
                "validation_error",
                "harvest_date cannot be after {} in America/New_York".format(today.isoformat()),
                "harvest_date",
            )
        self._require_license(state, LICENSE_CULTIVATOR, "CULTIVATION", now, "cultivator_license_id")
        batch_id = self._next_id(
            state, "harvest_batch_seq", "HB-2026-", set(state["harvest_batches"].keys())
        )
        state["harvest_batches"][batch_id] = {
            "harvest_batch_id": batch_id,
            "cultivator_license_id": LICENSE_CULTIVATOR,
            "strain_name": strain_name,
            "harvest_date": parsed_date.isoformat(),
            "wet_weight_grams": wet,
            "cure_measurements": [],
            "dry_weight_grams": None,
            "destruction_entries": [],
            "destroyed_weight_grams": 0.0,
            "status": "CURING",
            "quarantine_applications": [],
        }
        self._commit(state)
        return self._batch_view(state, state["harvest_batches"][batch_id])

    @tool
    def record_cure_measurement(
        self,
        harvest_batch_id: str,
        measured_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        dry_weight_grams: float,
    ) -> Dict[str, Any]:
        """Append cured dry-weight evidence to a harvest batch.

        Args:
            harvest_batch_id: Batch receiving the measurement, e.g. "HB-2026-0142".
            measured_at: Timezone-aware instant of the reading; on or after the harvest date,
                on or after any earlier reading, and not after the console clock.
            dry_weight_grams: Measured dry weight in decimal grams; greater than zero and no
                more than the batch wet weight.

        Returns:
            The updated batch summary with the new cure_measurements entry, the latest
            dry_weight_grams and status CURED, or an error envelope with no state change.
        """
        try:
            return self._impl_record_cure_measurement(
                harvest_batch_id, measured_at, dry_weight_grams
            )
        except (ToolError, ValidationError, ValueError) as exc:
            return _error_payload(exc)

    def _impl_record_cure_measurement(
        self, harvest_batch_id: Any, measured_at: Any, dry_weight_grams: Any
    ) -> Dict[str, Any]:
        _text(harvest_batch_id, "harvest_batch_id")
        measured = _parse_instant(measured_at, "measured_at")
        dry = _number(dry_weight_grams, "dry_weight_grams")
        state = self.config.model_dump()
        batch = state["harvest_batches"].get(harvest_batch_id)
        if batch is None:
            raise ToolError(
                "validation_error",
                "harvest_batch_id {!r} does not exist; use a batch ID from list_harvest_batches".format(
                    harvest_batch_id
                ),
                "harvest_batch_id",
            )
        now = self._now(state)
        if measured > now:
            raise ToolError(
                "validation_error",
                "measured_at cannot be after current_time {}".format(state["current_time"]),
                "measured_at",
            )
        harvest = _parse_date(batch["harvest_date"], "harvest_date")
        if self._local_date(measured) < harvest:
            raise ToolError(
                "validation_error",
                "measured_at cannot be before the harvest date {} in America/New_York".format(
                    harvest.isoformat()
                ),
                "measured_at",
            )
        previous = batch.get("cure_measurements") or []
        if previous:
            last = _parse_instant(previous[-1]["measured_at"], "measured_at")
            if measured < last:
                raise ToolError(
                    "validation_error",
                    "measured_at must be on or after the prior cure measurement {}".format(
                        previous[-1]["measured_at"]
                    ),
                    "measured_at",
                )
        if dry <= 0:
            raise ToolError(
                "validation_error",
                "dry_weight_grams must be greater than zero; received {}".format(dry),
                "dry_weight_grams",
            )
        if _dec(dry) > _dec(batch["wet_weight_grams"]):
            raise ToolError(
                "validation_error",
                "dry_weight_grams {} cannot exceed the batch wet weight {}; a cure reading cannot "
                "gain mass".format(dry, batch["wet_weight_grams"]),
                "dry_weight_grams",
            )
        batch["cure_measurements"].append(
            {"measured_at": measured_at, "dry_weight_grams": dry}
        )
        batch["dry_weight_grams"] = dry
        batch["status"] = "CURED"
        self._commit(state)
        return self._batch_view(state, batch)

    @tool
    def create_package_lot(
        self,
        harvest_batch_id: str,
        package_count: int,
        unit_package_weight_grams: float,
        packaged_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> Dict[str, Any]:
        """Create a shippable package lot from a cured harvest batch.

        Args:
            harvest_batch_id: Cured batch supplying the lot, e.g. "HB-2026-0142".
            package_count: Integer number of packages; greater than zero.
            unit_package_weight_grams: Decimal grams per package; greater than zero.
            packaged_at: Timezone-aware packaging instant; on or after the latest cure
                measurement and not after the console clock.

        Returns:
            The new lot with its derived net_weight_grams and release_state UNRELEASED, or an
            error envelope with no state change when the batch is not cured or the lot would
            exceed the batch's available weight.
        """
        try:
            return self._impl_create_package_lot(
                harvest_batch_id, package_count, unit_package_weight_grams, packaged_at
            )
        except (ToolError, ValidationError, ValueError) as exc:
            return _error_payload(exc)

    def _impl_create_package_lot(
        self,
        harvest_batch_id: Any,
        package_count: Any,
        unit_package_weight_grams: Any,
        packaged_at: Any,
    ) -> Dict[str, Any]:
        _text(harvest_batch_id, "harvest_batch_id")
        count = _integer(package_count, "package_count")
        if count <= 0:
            raise ToolError(
                "validation_error",
                "package_count must be greater than zero; received {}".format(count),
                "package_count",
            )
        unit = _number(unit_package_weight_grams, "unit_package_weight_grams")
        if unit <= 0:
            raise ToolError(
                "validation_error",
                "unit_package_weight_grams must be greater than zero; received {}".format(unit),
                "unit_package_weight_grams",
            )
        packaged = _parse_instant(packaged_at, "packaged_at")
        state = self.config.model_dump()
        batch = state["harvest_batches"].get(harvest_batch_id)
        if batch is None:
            raise ToolError(
                "validation_error",
                "harvest_batch_id {!r} does not exist; use a batch ID from list_harvest_batches".format(
                    harvest_batch_id
                ),
                "harvest_batch_id",
            )
        if batch.get("status") != "CURED" or batch.get("dry_weight_grams") is None:
            raise ToolError(
                "validation_error",
                "harvest batch {} has no recorded cure measurement; record_cure_measurement "
                "first".format(harvest_batch_id),
                "harvest_batch_id",
            )
        now = self._now(state)
        if packaged > now:
            raise ToolError(
                "validation_error",
                "packaged_at cannot be after current_time {}".format(state["current_time"]),
                "packaged_at",
            )
        measurements = batch.get("cure_measurements") or []
        latest = _parse_instant(measurements[-1]["measured_at"], "measured_at")
        if packaged < latest:
            raise ToolError(
                "validation_error",
                "packaged_at must be on or after the latest cure measurement {}".format(
                    measurements[-1]["measured_at"]
                ),
                "packaged_at",
            )
        net = _dec(count) * _dec(unit)
        allocated = sum(
            (
                _dec(lot["net_weight_grams"])
                for lot in state["package_lots"].values()
                if lot.get("harvest_batch_id") == harvest_batch_id
            ),
            Decimal("0"),
        )
        available = (
            _dec(batch["dry_weight_grams"])
            - _dec(batch["destroyed_weight_grams"])
            - allocated
        )
        if net > available:
            raise ToolError(
                "validation_error",
                "lot net weight {} g exceeds the {} g still available on batch {}; reduce "
                "package_count or unit_package_weight_grams".format(
                    net, available, harvest_batch_id
                ),
                "unit_package_weight_grams",
            )
        lot_id = self._next_id(
            state, "package_lot_seq", "LOT-2026-", set(state["package_lots"].keys())
        )
        state["package_lots"][lot_id] = {
            "package_lot_id": lot_id,
            "harvest_batch_id": harvest_batch_id,
            "package_count": count,
            "unit_package_weight_grams": unit,
            "net_weight_grams": float(net),
            "packaged_at": packaged_at,
        }
        self._commit(state)
        return self._lot_view(state, state["package_lots"][lot_id])

    @tool
    def record_destruction(
        self,
        harvest_batch_id: str,
        destroyed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        weight_grams: float,
        reason: Literal["CONTAMINATION", "QUALITY_FAILURE", "RECALL", "OTHER"],
    ) -> Dict[str, Any]:
        """Append documented destruction evidence to a harvest batch.

        Args:
            harvest_batch_id: Batch receiving the evidence, e.g. "HB-2026-0142".
            destroyed_at: Timezone-aware destruction instant; on or after the latest cure
                measurement and not after the console clock.
            weight_grams: Destroyed weight in decimal grams; greater than zero.
            reason: One of CONTAMINATION, QUALITY_FAILURE, RECALL, OTHER.

        Returns:
            The updated batch summary with the new destruction entry and the recomputed
            destroyed_weight_grams total, or an error envelope with no state change.
        """
        try:
            return self._impl_record_destruction(
                harvest_batch_id, destroyed_at, weight_grams, reason
            )
        except (ToolError, ValidationError, ValueError) as exc:
            return _error_payload(exc)

    def _impl_record_destruction(
        self, harvest_batch_id: Any, destroyed_at: Any, weight_grams: Any, reason: Any
    ) -> Dict[str, Any]:
        _text(harvest_batch_id, "harvest_batch_id")
        destroyed = _parse_instant(destroyed_at, "destroyed_at")
        weight = _number(weight_grams, "weight_grams")
        reason_value = _choice(reason, "reason", DESTRUCTION_REASONS)
        if weight <= 0:
            raise ToolError(
                "validation_error",
                "weight_grams must be greater than zero; received {}".format(weight),
                "weight_grams",
            )
        state = self.config.model_dump()
        batch = state["harvest_batches"].get(harvest_batch_id)
        if batch is None:
            raise ToolError(
                "validation_error",
                "harvest_batch_id {!r} does not exist; use a batch ID from list_harvest_batches".format(
                    harvest_batch_id
                ),
                "harvest_batch_id",
            )
        if batch.get("dry_weight_grams") is None:
            raise ToolError(
                "validation_error",
                "harvest batch {} has no recorded cure measurement; record_cure_measurement "
                "first".format(harvest_batch_id),
                "harvest_batch_id",
            )
        now = self._now(state)
        if destroyed > now:
            raise ToolError(
                "validation_error",
                "destroyed_at cannot be after current_time {}".format(state["current_time"]),
                "destroyed_at",
            )
        measurements = batch.get("cure_measurements") or []
        latest = _parse_instant(measurements[-1]["measured_at"], "measured_at")
        if destroyed < latest:
            raise ToolError(
                "validation_error",
                "destroyed_at must be on or after the latest cure measurement {}".format(
                    measurements[-1]["measured_at"]
                ),
                "destroyed_at",
            )
        allocated = sum(
            (
                _dec(lot["net_weight_grams"])
                for lot in state["package_lots"].values()
                if lot.get("harvest_batch_id") == harvest_batch_id
            ),
            Decimal("0"),
        )
        available = (
            _dec(batch["dry_weight_grams"])
            - _dec(batch["destroyed_weight_grams"])
            - allocated
        )
        if _dec(weight) > available:
            raise ToolError(
                "validation_error",
                "weight_grams {} exceeds the {} g of unallocated batch weight on {}".format(
                    weight, available, harvest_batch_id
                ),
                "weight_grams",
            )
        entries = batch.setdefault("destruction_entries", [])
        entries.append(
            {"destroyed_at": destroyed_at, "weight_grams": weight, "reason": reason_value}
        )
        total = sum((_dec(entry["weight_grams"]) for entry in entries), Decimal("0"))
        batch["destroyed_weight_grams"] = float(total)
        self._commit(state)
        return self._batch_view(state, batch)

    # -- sample orders ------------------------------------------------------

    def _build_sample_order_fields(
        self,
        state: Dict[str, Any],
        batch: Dict[str, Any],
        sample_type: Any,
        sample_collected_at: Any,
        sample_weight_grams: Any,
        requested_tests: Any,
        lab_license_id: Any,
        now: datetime,
    ) -> Dict[str, Any]:
        form = _choice(sample_type, "sample_type", SAMPLE_FORMS)
        tests = _requested_tests(requested_tests)
        weight = _number(sample_weight_grams, "sample_weight_grams")
        if weight <= 0:
            raise ToolError(
                "validation_error",
                "sample_weight_grams must be greater than zero; received {}".format(weight),
                "sample_weight_grams",
            )
        collected = _parse_instant(sample_collected_at, "sample_collected_at")
        if collected > now:
            raise ToolError(
                "validation_error",
                "sample_collected_at cannot be after current_time {}".format(state["current_time"]),
                "sample_collected_at",
            )
        harvest = _parse_date(batch["harvest_date"], "harvest_date")
        if self._local_date(collected) < harvest:
            raise ToolError(
                "validation_error",
                "sample_collected_at cannot be before the harvest date {} in "
                "America/New_York".format(harvest.isoformat()),
                "sample_collected_at",
            )
        self._require_license(state, lab_license_id, "TESTING", now, "lab_license_id")
        self._require_license(
            state, LICENSE_CULTIVATOR, "CULTIVATION", now, "cultivator_license_id"
        )
        return {
            "cultivator_license_id": LICENSE_CULTIVATOR,
            "harvest_batch_id": batch["harvest_batch_id"],
            "cultivar_name": batch["strain_name"],
            "harvest_date": batch["harvest_date"],
            "sample_type": form,
            "sample_collected_at": sample_collected_at,
            "sample_weight_grams": weight,
            "required_panel": "COMPLIANCE",
            "requested_tests": tests,
            "lab_license_id": lab_license_id,
        }

    @tool
    def export_sample_order(
        self,
        action: Literal["CREATE", "CORRECT", "WITHDRAW"],
        sample_order_id: Optional[str] = None,
        harvest_batch_id: Optional[str] = None,
        sample_type: Optional[Literal["FLOWER", "PREROLL"]] = None,
        sample_collected_at: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        sample_weight_grams: Optional[float] = None,
        requested_tests: Optional[
            List[
                Literal[
                    "POTENCY",
                    "PESTICIDES",
                    "MICROBIALS",
                    "HEAVY_METALS",
                    "MOISTURE_WATER_ACTIVITY",
                ]
            ]
        ] = None,
        lab_license_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Export a versioned compliance sample order to Hampden Cannabis Analytical Laboratory.

        Args:
            action: CREATE mints a new SO-2026-#### order at version 1; CORRECT and WITHDRAW
                export the next version of an existing order.
            sample_order_id: Existing order ID; required for CORRECT and WITHDRAW.
            harvest_batch_id: Batch to sample; required for CREATE (the batch is preserved on
                corrections, so a conflicting value is refused).
            sample_type: FLOWER or PREROLL; required for CREATE and CORRECT.
            sample_collected_at: Timezone-aware collection instant, on or after the harvest date
                and not after the console clock; required for CREATE and CORRECT.
            sample_weight_grams: Decimal sample weight greater than zero; required for CREATE
                and CORRECT.
            requested_tests: Ordered non-empty array drawn from POTENCY, PESTICIDES,
                MICROBIALS, HEAVY_METALS, MOISTURE_WATER_ACTIVITY; required for CREATE and
                CORRECT.
            lab_license_id: Single ACTIVE testing license ID, e.g. "LAB-0087"; required for
                CREATE and CORRECT.

        Returns:
            Exactly the 14 agreed wire keys of the produced version. A correction is refused
            once an imported COA cites the order; withdraw instead and open a new order ID.
        """
        try:
            return self._impl_export_sample_order(
                action,
                sample_order_id,
                harvest_batch_id,
                sample_type,
                sample_collected_at,
                sample_weight_grams,
                requested_tests,
                lab_license_id,
            )
        except (ToolError, ValidationError, ValueError) as exc:
            return _error_payload(exc)

    def _impl_export_sample_order(
        self,
        action: Any,
        sample_order_id: Any,
        harvest_batch_id: Any,
        sample_type: Any,
        sample_collected_at: Any,
        sample_weight_grams: Any,
        requested_tests: Any,
        lab_license_id: Any,
    ) -> Dict[str, Any]:
        action_value = _choice(action, "action", ("CREATE", "CORRECT", "WITHDRAW"))
        # Validate every supplied value, including ones the selected action does not
        # consume, so an out-of-domain or non-finite argument is refused rather than ignored.
        if sample_order_id is not None:
            _text(sample_order_id, "sample_order_id")
        if harvest_batch_id is not None:
            _text(harvest_batch_id, "harvest_batch_id")
        if sample_type is not None:
            _choice(sample_type, "sample_type", SAMPLE_FORMS)
        if sample_collected_at is not None:
            _parse_instant(sample_collected_at, "sample_collected_at")
        if sample_weight_grams is not None:
            supplied_weight = _number(sample_weight_grams, "sample_weight_grams")
            if supplied_weight <= 0:
                raise ToolError(
                    "validation_error",
                    "sample_weight_grams must be greater than zero; received {}".format(
                        supplied_weight
                    ),
                    "sample_weight_grams",
                )
        if requested_tests is not None:
            _requested_tests(requested_tests)
        if lab_license_id is not None:
            _text(lab_license_id, "lab_license_id")
        state = self.config.model_dump()
        now = self._now(state)
        now_text = state["current_time"]

        if action_value == "CREATE":
            required = (
                ("harvest_batch_id", harvest_batch_id),
                ("sample_type", sample_type),
                ("sample_collected_at", sample_collected_at),
                ("sample_weight_grams", sample_weight_grams),
                ("requested_tests", requested_tests),
                ("lab_license_id", lab_license_id),
            )
            for name, value in required:
                if value is None:
                    raise ToolError(
                        "validation_error",
                        "{} is required when action is CREATE".format(name),
                        name,
                    )
            batch = state["harvest_batches"].get(harvest_batch_id)
            if batch is None:
                raise ToolError(
                    "validation_error",
                    "harvest_batch_id {!r} does not exist; use a batch ID from "
                    "list_harvest_batches".format(harvest_batch_id),
                    "harvest_batch_id",
                )
            fields = self._build_sample_order_fields(
                state,
                batch,
                sample_type,
                sample_collected_at,
                sample_weight_grams,
                requested_tests,
                lab_license_id,
                now,
            )
            taken = {
                order["sample_order_id"] for order in state["sample_orders"].values()
            }
            new_id = self._next_id(state, "sample_order_seq", "SO-2026-", taken)
            row = dict(fields)
            row.update(
                {
                    "sample_order_id": new_id,
                    "sample_order_version": 1,
                    "submitted_at": now_text,
                    "status": "SUBMITTED",
                    "exported_at": now_text,
                }
            )
            state["sample_orders"]["{}#v1".format(new_id)] = row
            self._commit(state)
            return self._sample_order_wire(state["sample_orders"]["{}#v1".format(new_id)])

        if sample_order_id is None or not isinstance(sample_order_id, str):
            raise ToolError(
                "validation_error",
                "sample_order_id is required when action is {}".format(action_value),
                "sample_order_id",
            )
        current = self._latest(
            state["sample_orders"], "sample_order_id", sample_order_id, "sample_order_version"
        )
        if current is None:
            raise ToolError(
                "validation_error",
                "sample_order_id {!r} does not exist; use an ID from list_sample_orders".format(
                    sample_order_id
                ),
                "sample_order_id",
            )
        if current.get("status") == "WITHDRAWN":
            raise ToolError(
                "validation_error",
                "sample order {} is already WITHDRAWN; a replacement sample needs a new "
                "sample_order_id at version 1".format(sample_order_id),
                "sample_order_id",
            )
        new_version = int(current["sample_order_version"]) + 1
        if action_value == "WITHDRAW":
            row = dict(current)
            row["sample_order_version"] = new_version
            row["status"] = "WITHDRAWN"
            row["submitted_at"] = now_text
            row["exported_at"] = now_text
            state["sample_orders"]["{}#v{}".format(sample_order_id, new_version)] = row
            self._commit(state)
            return self._sample_order_wire(
                state["sample_orders"]["{}#v{}".format(sample_order_id, new_version)]
            )

        any_coa = any(
            coa.get("sample_order_id") == sample_order_id
            for coa in (state.get("coas") or {}).values()
        )
        if any_coa:
            raise ToolError(
                "validation_error",
                "sample order {} already has an imported COA; the laboratory has accessioned the "
                "sample, so withdraw this order and open a new sample_order_id".format(
                    sample_order_id
                ),
                "sample_order_id",
            )
        if harvest_batch_id is not None and harvest_batch_id != current.get("harvest_batch_id"):
            raise ToolError(
                "validation_error",
                "harvest_batch_id is fixed at {} for corrections of {}".format(
                    current.get("harvest_batch_id"), sample_order_id
                ),
                "harvest_batch_id",
            )
        required = (
            ("sample_type", sample_type),
            ("sample_collected_at", sample_collected_at),
            ("sample_weight_grams", sample_weight_grams),
            ("requested_tests", requested_tests),
            ("lab_license_id", lab_license_id),
        )
        for name, value in required:
            if value is None:
                raise ToolError(
                    "validation_error",
                    "{} is required when action is CORRECT".format(name),
                    name,
                )
        batch = state["harvest_batches"].get(current.get("harvest_batch_id"))
        if batch is None:
            raise ToolError(
                "validation_error",
                "harvest batch {} referenced by sample order {} is not recorded".format(
                    current.get("harvest_batch_id"), sample_order_id
                ),
                "harvest_batch_id",
            )
        fields = self._build_sample_order_fields(
            state,
            batch,
            sample_type,
            sample_collected_at,
            sample_weight_grams,
            requested_tests,
            lab_license_id,
            now,
        )
        row = dict(current)
        row.update(fields)
        row["sample_order_version"] = new_version
        row["submitted_at"] = now_text
        row["status"] = "SUBMITTED"
        row["exported_at"] = now_text
        state["sample_orders"]["{}#v{}".format(sample_order_id, new_version)] = row
        self._commit(state)
        return self._sample_order_wire(
            state["sample_orders"]["{}#v{}".format(sample_order_id, new_version)]
        )

    # -- COA intake and release --------------------------------------------

    def _coa_potency(self, value: Any) -> Dict[str, float]:
        if not isinstance(value, dict):
            raise ToolError(
                "validation_error",
                "potency must be an object with thca_percent, delta9_thc_percent and "
                "total_thc_percent",
                "potency",
            )
        expected = ("delta9_thc_percent", "thca_percent", "total_thc_percent")
        if set(value.keys()) != set(expected):
            raise ToolError(
                "validation_error",
                "potency must contain exactly {}; received {}".format(
                    ", ".join(expected), ", ".join(sorted(str(key) for key in value.keys()))
                ),
                "potency",
            )
        return {name: _number(value[name], "potency.{}".format(name)) for name in expected}

    def _coa_panel(self, value: Any, field: str, array_key: str) -> Dict[str, Any]:
        if not isinstance(value, dict):
            raise ToolError(
                "validation_error",
                "{} must be an object with status and {}".format(field, array_key),
                field,
            )
        if set(value.keys()) != {"status", array_key}:
            raise ToolError(
                "validation_error",
                "{} must contain exactly status and {}; received {}".format(
                    field, array_key, ", ".join(sorted(str(key) for key in value.keys()))
                ),
                field,
            )
        status = _choice(value["status"], "{}.status".format(field), ("PASS", "FAIL"))
        detected = value[array_key]
        if not isinstance(detected, list) or any(
            not isinstance(item, str) for item in detected
        ):
            raise ToolError(
                "validation_error",
                "{}.{} must be an ordered array of strings".format(field, array_key),
                field,
            )
        return {"status": status, array_key: list(detected)}

    @tool
    def import_coa(
        self,
        coa_id: str,
        coa_version: int,
        sample_order_id: str,
        sample_order_version: int,
        harvest_batch_id: str,
        cultivator_license_id: str,
        lab_license_id: str,
        accession_id: str,
        analysis_completed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        overall_result: Literal["PASS", "FAIL"],
        potency: Dict[str, float],
        pesticides: Dict[str, Union[str, List[str]]],
        microbials: Dict[str, Union[str, List[str]]],
        heavy_metals: Dict[str, Union[str, List[str]]],
        moisture_percent: float,
        water_activity: float,
        status: Literal["FINAL", "CORRECTED", "VOID"],
        supersedes_version: Optional[int],
    ) -> Dict[str, Any]:
        """Import one versioned COA wire from Hampden Cannabis Analytical Laboratory.

        Args:
            coa_id: Laboratory COA business ID, e.g. "COA-2026-0142".
            coa_version: Version number; 1 for a first version, otherwise the current highest
                plus one.
            sample_order_id: Sample order tested; preserved even when not recorded locally.
            sample_order_version: Exact sample-order version tested.
            harvest_batch_id: Harvest batch tested; preserved even when not recorded locally.
            cultivator_license_id: Must be "CUL-0142".
            lab_license_id: Must be "LAB-0087".
            accession_id: Laboratory accession identifier, stored exactly.
            analysis_completed_at: Timezone-aware completion instant; not after the console
                clock.
            overall_result: PASS or FAIL.
            potency: Object with thca_percent, delta9_thc_percent and total_thc_percent.
            pesticides: Object with status and an ordered detected_analytes array.
            microbials: Object with status and an ordered detected_organisms array.
            heavy_metals: Object with status and an ordered detected_metals array.
            moisture_percent: Decimal percent; zero is a real measured value.
            water_activity: Decimal fraction; zero is a real measured value.
            status: FINAL on a first version, CORRECTED or VOID on later versions.
            supersedes_version: Null on a first version, otherwise the immediately prior
                version.

        Returns:
            The stored COA with every wire value, plus received_at, is_current,
            sample_order_matched and harvest_batch_matched. Importing never releases stock; it
            marks decisions citing earlier versions of the same COA STALE.
        """
        try:
            return self._impl_import_coa(
                coa_id,
                coa_version,
                sample_order_id,
                sample_order_version,
                harvest_batch_id,
                cultivator_license_id,
                lab_license_id,
                accession_id,
                analysis_completed_at,
                overall_result,
                potency,
                pesticides,
                microbials,
                heavy_metals,
                moisture_percent,
                water_activity,
                status,
                supersedes_version,
            )
        except (ToolError, ValidationError, ValueError) as exc:
            return _error_payload(exc)

    def _impl_import_coa(
        self,
        coa_id: Any,
        coa_version: Any,
        sample_order_id: Any,
        sample_order_version: Any,
        harvest_batch_id: Any,
        cultivator_license_id: Any,
        lab_license_id: Any,
        accession_id: Any,
        analysis_completed_at: Any,
        overall_result: Any,
        potency: Any,
        pesticides: Any,
        microbials: Any,
        heavy_metals: Any,
        moisture_percent: Any,
        water_activity: Any,
        status: Any,
        supersedes_version: Any,
    ) -> Dict[str, Any]:
        _text(coa_id, "coa_id")
        _text(sample_order_id, "sample_order_id")
        _text(harvest_batch_id, "harvest_batch_id")
        _text(accession_id, "accession_id")
        version = _integer(coa_version, "coa_version")
        if version < 1:
            raise ToolError("validation_error", "coa_version must be 1 or greater", "coa_version")
        order_version = _integer(sample_order_version, "sample_order_version")
        if order_version < 1:
            raise ToolError(
                "validation_error",
                "sample_order_version must be 1 or greater",
                "sample_order_version",
            )
        result = _choice(overall_result, "overall_result", ("PASS", "FAIL"))
        status_value = _choice(status, "status", ("FINAL", "CORRECTED", "VOID"))
        if cultivator_license_id != LICENSE_CULTIVATOR:
            raise ToolError(
                "validation_error",
                "cultivator_license_id must be {} for this console; received {!r}".format(
                    LICENSE_CULTIVATOR, cultivator_license_id
                ),
                "cultivator_license_id",
            )
        if lab_license_id != LICENSE_LAB:
            raise ToolError(
                "validation_error",
                "lab_license_id must be {} for this console; received {!r}".format(
                    LICENSE_LAB, lab_license_id
                ),
                "lab_license_id",
            )
        if supersedes_version is not None:
            supersedes_version = _integer(supersedes_version, "supersedes_version")
        potency_row = self._coa_potency(potency)
        pesticides_row = self._coa_panel(pesticides, "pesticides", "detected_analytes")
        microbials_row = self._coa_panel(microbials, "microbials", "detected_organisms")
        heavy_metals_row = self._coa_panel(heavy_metals, "heavy_metals", "detected_metals")
        moisture = _number(moisture_percent, "moisture_percent")
        water = _number(water_activity, "water_activity")
        state = self.config.model_dump()
        now = self._now(state)
        analysis = _parse_instant(analysis_completed_at, "analysis_completed_at")
        if analysis > now:
            raise ToolError(
                "validation_error",
                "analysis_completed_at cannot be after current_time {}".format(
                    state["current_time"]
                ),
                "analysis_completed_at",
            )
        existing = [
            row for row in state["coas"].values() if row.get("coa_id") == coa_id
        ]
        for row in existing:
            if row.get("coa_version") == version:
                raise ToolError(
                    "duplicate_import",
                    "COA {} version {} is already imported; no new version was stored".format(
                        coa_id, version
                    ),
                    "coa_version",
                )
        if not existing:
            if version != 1:
                raise ToolError(
                    "validation_error",
                    "the first version of COA {} must be coa_version 1; received {}".format(
                        coa_id, version
                    ),
                    "coa_version",
                )
            if supersedes_version is not None:
                raise ToolError(
                    "validation_error",
                    "supersedes_version must be null on the first version of COA {}".format(coa_id),
                    "supersedes_version",
                )
            if status_value != "FINAL":
                raise ToolError(
                    "validation_error",
                    "the first version of COA {} must have status FINAL; received {}".format(
                        coa_id, status_value
                    ),
                    "status",
                )
        else:
            highest = max(row["coa_version"] for row in existing)
            if version != highest + 1:
                raise ToolError(
                    "validation_error",
                    "coa_version for {} must be the current highest plus one ({}); received "
                    "{}".format(coa_id, highest + 1, version),
                    "coa_version",
                )
            if supersedes_version != highest:
                raise ToolError(
                    "validation_error",
                    "supersedes_version must name the immediately prior version {} of {}".format(
                        highest, coa_id
                    ),
                    "supersedes_version",
                )
            if status_value not in ("CORRECTED", "VOID"):
                raise ToolError(
                    "validation_error",
                    "later COA versions must have status CORRECTED or VOID; received {}".format(
                        status_value
                    ),
                    "status",
                )
            previous = max(existing, key=lambda row: row["coa_version"])
            for field in (
                "sample_order_id",
                "sample_order_version",
                "harvest_batch_id",
                "lab_license_id",
            ):
                if previous.get(field) != {
                    "sample_order_id": sample_order_id,
                    "sample_order_version": order_version,
                    "harvest_batch_id": harvest_batch_id,
                    "lab_license_id": lab_license_id,
                }[field]:
                    raise ToolError(
                        "validation_error",
                        "a COA correction must preserve {} = {!r}; a changed sample, batch or "
                        "laboratory identity requires a VOID plus a new coa_id".format(
                            field, previous.get(field)
                        ),
                        field,
                    )
        order = None
        for row in state["sample_orders"].values():
            if (
                row.get("sample_order_id") == sample_order_id
                and row.get("sample_order_version") == order_version
            ):
                order = row
                break
        if order is not None:
            collected = _parse_instant(order["sample_collected_at"], "sample_collected_at")
            if analysis < collected:
                raise ToolError(
                    "validation_error",
                    "analysis_completed_at cannot be before sample_collected_at {}".format(
                        order["sample_collected_at"]
                    ),
                    "analysis_completed_at",
                )
        batch = state["harvest_batches"].get(harvest_batch_id)
        if batch is not None:
            harvest = _parse_date(batch["harvest_date"], "harvest_date")
            if self._local_date(analysis) < harvest:
                raise ToolError(
                    "validation_error",
                    "analysis_completed_at cannot be before the harvest date {} in "
                    "America/New_York".format(harvest.isoformat()),
                    "analysis_completed_at",
                )
        row = {
            "coa_id": coa_id,
            "coa_version": version,
            "sample_order_id": sample_order_id,
            "sample_order_version": order_version,
            "harvest_batch_id": harvest_batch_id,
            "cultivator_license_id": LICENSE_CULTIVATOR,
            "lab_license_id": LICENSE_LAB,
            "accession_id": accession_id,
            "analysis_completed_at": analysis_completed_at,
            "overall_result": result,
            "potency": potency_row,
            "pesticides": pesticides_row,
            "microbials": microbials_row,
            "heavy_metals": heavy_metals_row,
            "moisture_percent": moisture,
            "water_activity": water,
            "status": status_value,
            "supersedes_version": supersedes_version,
            "received_at": state["current_time"],
        }
        state["coas"]["{}#v{}".format(coa_id, version)] = row
        for decision in state["release_decisions"].values():
            if (
                decision.get("coa_id") == coa_id
                and decision.get("status") == "ACTIVE"
                and decision.get("coa_version", 0) < version
            ):
                decision["status"] = "STALE"
        self._commit(state)
        return self._coa_view(state, state["coas"]["{}#v{}".format(coa_id, version)])

    @tool
    def record_release_decision(
        self,
        package_lot_id: str,
        coa_id: str,
        coa_version: int,
        released_grams: float,
    ) -> Dict[str, Any]:
        """Record cultivator authorization to release a package lot against a current PASS COA.

        Args:
            package_lot_id: Lot being authorized, e.g. "LOT-2026-0142".
            coa_id: Imported COA business ID to cite, e.g. "COA-2026-0142".
            coa_version: Exact COA version; it must be the current version for coa_id.
            released_grams: Decimal grams authorized for transfer; greater than zero, no more
                than the lot net weight, and at least the net weight already authorized by
                current non-VOID manifests for the lot.

        Returns:
            The new release decision with status ACTIVE and coa_result PASS. A FAIL, VOID or
            superseded COA, a quarantined batch, or a quantity that cannot cover existing
            manifests is refused with no state change.
        """
        try:
            return self._impl_record_release_decision(
                package_lot_id, coa_id, coa_version, released_grams
            )
        except (ToolError, ValidationError, ValueError) as exc:
            return _error_payload(exc)

    def _impl_record_release_decision(
        self, package_lot_id: Any, coa_id: Any, coa_version: Any, released_grams: Any
    ) -> Dict[str, Any]:
        _text(package_lot_id, "package_lot_id")
        _text(coa_id, "coa_id")
        version = _integer(coa_version, "coa_version")
        released = _number(released_grams, "released_grams")
        state = self.config.model_dump()
        lot = state["package_lots"].get(package_lot_id)
        if lot is None:
            raise ToolError(
                "validation_error",
                "package_lot_id {!r} does not exist; use a lot from list_harvest_batches".format(
                    package_lot_id
                ),
                "package_lot_id",
            )
        batch = state["harvest_batches"].get(lot["harvest_batch_id"])
        if batch is None:
            raise ToolError(
                "validation_error",
                "harvest batch {} for lot {} is not recorded".format(
                    lot["harvest_batch_id"], package_lot_id
                ),
                "package_lot_id",
            )
        if batch.get("quarantine_applications"):
            raise ToolError(
                "validation_error",
                "harvest batch {} is under an applied recall quarantine; no release decision may "
                "be recorded until the quarantine is lifted".format(lot["harvest_batch_id"]),
                "package_lot_id",
            )
        coa = state["coas"].get("{}#v{}".format(coa_id, version))
        if coa is None:
            raise ToolError(
                "validation_error",
                "COA {} version {} is not imported; use a version from list_coas".format(
                    coa_id, version
                ),
                "coa_id",
            )
        current = self._latest(state["coas"], "coa_id", coa_id, "coa_version")
        if current is None or current.get("coa_version") != version:
            raise ToolError(
                "validation_error",
                "COA {} version {} is superseded; the current version is {}".format(
                    coa_id, version, current.get("coa_version") if current else None
                ),
                "coa_version",
            )
        if coa.get("status") not in ("FINAL", "CORRECTED"):
            raise ToolError(
                "validation_error",
                "COA {} version {} has status {}; only FINAL or CORRECTED evidence may be "
                "cited".format(coa_id, version, coa.get("status")),
                "coa_version",
            )
        if coa.get("overall_result") != "PASS":
            raise ToolError(
                "validation_error",
                "COA {} version {} has overall_result {}; a FAIL result cannot support a release "
                "decision".format(coa_id, version, coa.get("overall_result")),
                "coa_id",
            )
        if coa.get("cultivator_license_id") != LICENSE_CULTIVATOR or coa.get(
            "lab_license_id"
        ) != LICENSE_LAB:
            raise ToolError(
                "validation_error",
                "COA {} version {} is not a {} / {} record".format(
                    coa_id, version, LICENSE_CULTIVATOR, LICENSE_LAB
                ),
                "coa_id",
            )
        if coa.get("harvest_batch_id") != lot["harvest_batch_id"]:
            raise ToolError(
                "validation_error",
                "COA {} version {} covers harvest batch {!r}, not {!r}".format(
                    coa_id, version, coa.get("harvest_batch_id"), lot["harvest_batch_id"]
                ),
                "coa_id",
            )
        now = self._now(state)
        self._freshness(coa.get("analysis_completed_at"), now, "coa_id")
        if released <= 0:
            raise ToolError(
                "validation_error",
                "released_grams must be greater than zero; received {}".format(released),
                "released_grams",
            )
        lot_net = _dec(lot["net_weight_grams"])
        if _dec(released) > lot_net:
            raise ToolError(
                "validation_error",
                "released_grams {} exceeds the lot net weight {} g".format(released, lot_net),
                "released_grams",
            )
        claimed = sum(
            (_dec(row["net_weight_grams"]) for row in self._effective_manifests(state, package_lot_id)),
            Decimal("0"),
        )
        if _dec(released) < claimed:
            raise ToolError(
                "validation_error",
                "released_grams {} must cover the {} g already authorized by current manifests "
                "for {}".format(released, claimed, package_lot_id),
                "released_grams",
            )
        decision_id = self._next_id(
            state, "release_decision_seq", "RD-2026-", set(state["release_decisions"].keys())
        )
        for other in state["release_decisions"].values():
            if (
                other.get("package_lot_id") == package_lot_id
                and other.get("status") == "ACTIVE"
            ):
                other["status"] = "SUPERSEDED"
        row = {
            "release_decision_id": decision_id,
            "harvest_batch_id": lot["harvest_batch_id"],
            "package_lot_id": package_lot_id,
            "coa_id": coa_id,
            "coa_version": version,
            "coa_result": "PASS",
            "released_grams": released,
            "decided_at": state["current_time"],
            "status": "ACTIVE",
        }
        state["release_decisions"][decision_id] = row
        self._commit(state)
        return self._decision_view(state["release_decisions"][decision_id])

    # -- transfer manifests -------------------------------------------------

    def _manifest_fields(
        self,
        state: Dict[str, Any],
        lot: Dict[str, Any],
        batch: Dict[str, Any],
        release_decision_id: Any,
        transporter_license_id: Any,
        destination_license_id: Any,
        product_form: Any,
        package_count: Any,
        net_weight_grams: Any,
        scheduled_pickup_at: Any,
        now: datetime,
        exclude_manifest_id: Optional[str],
    ) -> Dict[str, Any]:
        if not isinstance(release_decision_id, str) or not release_decision_id:
            raise ToolError(
                "validation_error",
                "release_decision_id must be a release decision ID",
                "release_decision_id",
            )
        decision = (state.get("release_decisions") or {}).get(release_decision_id)
        if decision is None:
            raise ToolError(
                "validation_error",
                "release_decision_id {!r} does not exist; record one with "
                "record_release_decision".format(release_decision_id),
                "release_decision_id",
            )
        if decision.get("status") != "ACTIVE":
            raise ToolError(
                "validation_error",
                "release decision {} is {}; only an ACTIVE decision can back a manifest".format(
                    release_decision_id, decision.get("status")
                ),
                "release_decision_id",
            )
        if decision.get("package_lot_id") != lot["package_lot_id"]:
            raise ToolError(
                "validation_error",
                "release decision {} authorizes lot {!r}, not {!r}".format(
                    release_decision_id,
                    decision.get("package_lot_id"),
                    lot["package_lot_id"],
                ),
                "release_decision_id",
            )
        if decision.get("harvest_batch_id") != lot["harvest_batch_id"]:
            raise ToolError(
                "validation_error",
                "release decision {} does not cover harvest batch {}".format(
                    release_decision_id, lot["harvest_batch_id"]
                ),
                "release_decision_id",
            )
        coa = self._latest(
            state.get("coas") or {}, "coa_id", decision.get("coa_id"), "coa_version"
        )
        if coa is None or coa.get("coa_version") != decision.get("coa_version"):
            raise ToolError(
                "validation_error",
                "release decision {} cites COA {} version {}, which is no longer current; record "
                "a new decision against the current version".format(
                    release_decision_id,
                    decision.get("coa_id"),
                    decision.get("coa_version"),
                ),
                "release_decision_id",
            )
        if coa.get("status") not in ("FINAL", "CORRECTED"):
            raise ToolError(
                "validation_error",
                "cited COA {} version {} has status {}".format(
                    coa.get("coa_id"), coa.get("coa_version"), coa.get("status")
                ),
                "release_decision_id",
            )
        if coa.get("overall_result") != "PASS":
            raise ToolError(
                "validation_error",
                "cited COA {} version {} has overall_result {}".format(
                    coa.get("coa_id"), coa.get("coa_version"), coa.get("overall_result")
                ),
                "release_decision_id",
            )
        if coa.get("harvest_batch_id") != lot["harvest_batch_id"]:
            raise ToolError(
                "validation_error",
                "cited COA {} version {} covers harvest batch {!r}, not {!r}".format(
                    coa.get("coa_id"),
                    coa.get("coa_version"),
                    coa.get("harvest_batch_id"),
                    lot["harvest_batch_id"],
                ),
                "release_decision_id",
            )
        self._freshness(coa.get("analysis_completed_at"), now, "release_decision_id")
        if batch.get("quarantine_applications"):
            raise ToolError(
                "validation_error",
                "harvest batch {} is under an applied recall quarantine; new or corrected "
                "manifests are blocked".format(lot["harvest_batch_id"]),
                "package_lot_id",
            )
        self._require_license(
            state, LICENSE_CULTIVATOR, "CULTIVATION", now, "cultivator_license_id"
        )
        transporter = self._require_license(
            state, transporter_license_id, "TRANSPORTER", now, "transporter_license_id"
        )
        self._require_license(
            state, destination_license_id, "RETAIL", now, "destination_license_id"
        )
        cultivator_license = state["licenses"][LICENSE_CULTIVATOR]
        form = _choice(product_form, "product_form", SAMPLE_FORMS)
        count = _integer(package_count, "package_count")
        if count <= 0:
            raise ToolError(
                "validation_error",
                "package_count must be greater than zero; received {}".format(count),
                "package_count",
            )
        net = _number(net_weight_grams, "net_weight_grams")
        expected = _dec(count) * _dec(lot["unit_package_weight_grams"])
        if _dec(net) != expected:
            raise ToolError(
                "validation_error",
                "net_weight_grams must equal package_count times the lot unit weight {} = {}; "
                "received {}".format(lot["unit_package_weight_grams"], expected, net),
                "net_weight_grams",
            )
        pickup = _parse_instant(scheduled_pickup_at, "scheduled_pickup_at")
        if pickup < now:
            raise ToolError(
                "validation_error",
                "scheduled_pickup_at cannot be before current_time {}".format(
                    state["current_time"]
                ),
                "scheduled_pickup_at",
            )
        claimed_net = Decimal("0")
        claimed_count = 0
        for row in self._effective_manifests(state, lot["package_lot_id"], exclude_manifest_id):
            claimed_net += _dec(row["net_weight_grams"])
            claimed_count += int(row["package_count"])
        if claimed_net + _dec(net) > _dec(decision["released_grams"]):
            raise ToolError(
                "validation_error",
                "the shipment would authorize {} g for lot {}, above the {} g released by "
                "decision {}; reduce the quantity or record a larger release".format(
                    claimed_net + _dec(net),
                    lot["package_lot_id"],
                    decision["released_grams"],
                    release_decision_id,
                ),
                "net_weight_grams",
            )
        if claimed_net + _dec(net) > _dec(lot["net_weight_grams"]):
            raise ToolError(
                "validation_error",
                "the shipment would authorize {} g for lot {}, above the lot net weight {} "
                "g".format(
                    claimed_net + _dec(net), lot["package_lot_id"], lot["net_weight_grams"]
                ),
                "net_weight_grams",
            )
        if claimed_count + count > int(lot["package_count"]):
            raise ToolError(
                "validation_error",
                "the shipment would authorize {} packages of lot {}, above the lot package_count "
                "{}".format(claimed_count + count, lot["package_lot_id"], lot["package_count"]),
                "package_count",
            )
        return {
            "cultivator_license_id": LICENSE_CULTIVATOR,
            "transporter_license_id": transporter["license_id"],
            "harvest_batch_id": lot["harvest_batch_id"],
            "package_lot_id": lot["package_lot_id"],
            "coa_id": decision["coa_id"],
            "coa_version": decision["coa_version"],
            "coa_result": decision["coa_result"],
            "release_decision_id": release_decision_id,
            "product_form": form,
            "package_count": count,
            "net_weight_grams": net,
            "origin_facility_id": cultivator_license["facility_id"],
            "destination_license_id": destination_license_id,
            "scheduled_pickup_at": scheduled_pickup_at,
        }

    @tool
    def export_transfer_manifest(
        self,
        action: Literal["CREATE", "CORRECT", "VOID"],
        manifest_id: Optional[str] = None,
        package_lot_id: Optional[str] = None,
        release_decision_id: Optional[str] = None,
        transporter_license_id: Optional[str] = None,
        destination_license_id: Optional[str] = None,
        product_form: Optional[Literal["FLOWER", "PREROLL"]] = None,
        package_count: Optional[int] = None,
        net_weight_grams: Optional[float] = None,
        scheduled_pickup_at: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
    ) -> Dict[str, Any]:
        """Export a versioned transfer-manifest wire to Valley Cannabis Distribution.

        Args:
            action: CREATE issues a new TM-2026-#### manifest at version 1; CORRECT and VOID
                export the next version of an existing manifest.
            manifest_id: Existing manifest ID; required for CORRECT and VOID.
            package_lot_id: Lot authorized for transport; required for CREATE and fixed from the
                prior version on corrections.
            release_decision_id: ACTIVE release decision authorizing the quantity; required for
                CREATE and CORRECT.
            transporter_license_id: ACTIVE transporter license ID, e.g. "TRA-0214"; required for
                CREATE and CORRECT.
            destination_license_id: ACTIVE retail license ID, e.g. "RET-0311"; required for
                CREATE and CORRECT.
            product_form: FLOWER or PREROLL; required for CREATE and CORRECT.
            package_count: Integer packages authorized, greater than zero; required for CREATE
                and CORRECT.
            net_weight_grams: Decimal grams that must equal package_count times the lot unit
                package weight; required for CREATE and CORRECT.
            scheduled_pickup_at: Timezone-aware pickup instant not before the console clock;
                required for CREATE and CORRECT.

        Returns:
            Exactly the agreed 18 wire keys of the produced version. This console records no
            pickup, delivery or custody event; a VOID returns its quantity to the lot balance.
        """
        try:
            return self._impl_export_transfer_manifest(
                action,
                manifest_id,
                package_lot_id,
                release_decision_id,
                transporter_license_id,
                destination_license_id,
                product_form,
                package_count,
                net_weight_grams,
                scheduled_pickup_at,
            )
        except (ToolError, ValidationError, ValueError) as exc:
            return _error_payload(exc)

    def _impl_export_transfer_manifest(
        self,
        action: Any,
        manifest_id: Any,
        package_lot_id: Any,
        release_decision_id: Any,
        transporter_license_id: Any,
        destination_license_id: Any,
        product_form: Any,
        package_count: Any,
        net_weight_grams: Any,
        scheduled_pickup_at: Any,
    ) -> Dict[str, Any]:
        action_value = _choice(action, "action", ("CREATE", "CORRECT", "VOID"))
        # Validate every supplied value, including ones the selected action does not
        # consume, so an out-of-domain or non-finite argument is refused rather than ignored.
        if manifest_id is not None:
            _text(manifest_id, "manifest_id")
        if package_lot_id is not None:
            _text(package_lot_id, "package_lot_id")
        if release_decision_id is not None:
            _text(release_decision_id, "release_decision_id")
        if transporter_license_id is not None:
            _text(transporter_license_id, "transporter_license_id")
        if destination_license_id is not None:
            _text(destination_license_id, "destination_license_id")
        if product_form is not None:
            _choice(product_form, "product_form", SAMPLE_FORMS)
        if package_count is not None:
            supplied_count = _integer(package_count, "package_count")
            if supplied_count <= 0:
                raise ToolError(
                    "validation_error",
                    "package_count must be greater than zero; received {}".format(
                        supplied_count
                    ),
                    "package_count",
                )
        if net_weight_grams is not None:
            supplied_net = _number(net_weight_grams, "net_weight_grams")
            if supplied_net <= 0:
                raise ToolError(
                    "validation_error",
                    "net_weight_grams must be greater than zero; received {}".format(
                        supplied_net
                    ),
                    "net_weight_grams",
                )
        if scheduled_pickup_at is not None:
            _parse_instant(scheduled_pickup_at, "scheduled_pickup_at")
        state = self.config.model_dump()
        now = self._now(state)
        now_text = state["current_time"]

        if action_value == "CREATE":
            required = (
                ("package_lot_id", package_lot_id),
                ("release_decision_id", release_decision_id),
                ("transporter_license_id", transporter_license_id),
                ("destination_license_id", destination_license_id),
                ("product_form", product_form),
                ("package_count", package_count),
                ("net_weight_grams", net_weight_grams),
                ("scheduled_pickup_at", scheduled_pickup_at),
            )
            for name, value in required:
                if value is None:
                    raise ToolError(
                        "validation_error",
                        "{} is required when action is CREATE".format(name),
                        name,
                    )
            lot = state["package_lots"].get(package_lot_id)
            if lot is None:
                raise ToolError(
                    "validation_error",
                    "package_lot_id {!r} does not exist; use a lot from "
                    "list_harvest_batches".format(package_lot_id),
                    "package_lot_id",
                )
            batch = state["harvest_batches"].get(lot["harvest_batch_id"])
            if batch is None:
                raise ToolError(
                    "validation_error",
                    "harvest batch {} for lot {} is not recorded".format(
                        lot["harvest_batch_id"], package_lot_id
                    ),
                    "package_lot_id",
                )
            fields = self._manifest_fields(
                state,
                lot,
                batch,
                release_decision_id,
                transporter_license_id,
                destination_license_id,
                product_form,
                package_count,
                net_weight_grams,
                scheduled_pickup_at,
                now,
                None,
            )
            taken = {
                row["manifest_id"] for row in state["transfer_manifests"].values()
            }
            new_id = self._next_id(state, "manifest_seq", "TM-2026-", taken)
            row = dict(fields)
            row.update(
                {
                    "manifest_id": new_id,
                    "manifest_version": 1,
                    "status": "ISSUED",
                    "supersedes_version": None,
                    "exported_at": now_text,
                }
            )
            state["transfer_manifests"]["{}#v1".format(new_id)] = row
            self._commit(state)
            return self._manifest_wire(state["transfer_manifests"]["{}#v1".format(new_id)])

        if manifest_id is None or not isinstance(manifest_id, str):
            raise ToolError(
                "validation_error",
                "manifest_id is required when action is {}".format(action_value),
                "manifest_id",
            )
        current = self._latest(
            state["transfer_manifests"], "manifest_id", manifest_id, "manifest_version"
        )
        if current is None:
            raise ToolError(
                "validation_error",
                "manifest_id {!r} does not exist; use an ID from list_transfer_manifests".format(
                    manifest_id
                ),
                "manifest_id",
            )
        if current.get("status") == "VOID":
            raise ToolError(
                "validation_error",
                "manifest {} is VOID; a VOID version is terminal, so a remaining product needs a "
                "new manifest_id".format(manifest_id),
                "manifest_id",
            )
        new_version = int(current["manifest_version"]) + 1
        if action_value == "VOID":
            row = dict(current)
            row["manifest_version"] = new_version
            row["status"] = "VOID"
            row["supersedes_version"] = current["manifest_version"]
            row["exported_at"] = now_text
            state["transfer_manifests"]["{}#v{}".format(manifest_id, new_version)] = row
            self._commit(state)
            return self._manifest_wire(
                state["transfer_manifests"]["{}#v{}".format(manifest_id, new_version)]
            )

        if package_lot_id is not None and package_lot_id != current.get("package_lot_id"):
            raise ToolError(
                "validation_error",
                "package_lot_id is fixed at {} for corrections of {}".format(
                    current.get("package_lot_id"), manifest_id
                ),
                "package_lot_id",
            )
        required = (
            ("release_decision_id", release_decision_id),
            ("transporter_license_id", transporter_license_id),
            ("destination_license_id", destination_license_id),
            ("product_form", product_form),
            ("package_count", package_count),
            ("net_weight_grams", net_weight_grams),
            ("scheduled_pickup_at", scheduled_pickup_at),
        )
        for name, value in required:
            if value is None:
                raise ToolError(
                    "validation_error",
                    "{} is required when action is CORRECT".format(name),
                    name,
                )
        lot = state["package_lots"].get(current["package_lot_id"])
        if lot is None:
            raise ToolError(
                "validation_error",
                "package lot {} for manifest {} is not recorded".format(
                    current.get("package_lot_id"), manifest_id
                ),
                "manifest_id",
            )
        batch = state["harvest_batches"].get(lot["harvest_batch_id"])
        if batch is None:
            raise ToolError(
                "validation_error",
                "harvest batch {} for lot {} is not recorded".format(
                    lot["harvest_batch_id"], lot["package_lot_id"]
                ),
                "manifest_id",
            )
        fields = self._manifest_fields(
            state,
            lot,
            batch,
            release_decision_id,
            transporter_license_id,
            destination_license_id,
            product_form,
            package_count,
            net_weight_grams,
            scheduled_pickup_at,
            now,
            manifest_id,
        )
        row = dict(current)
        row.update(fields)
        row["manifest_version"] = new_version
        row["status"] = "CORRECTED"
        row["supersedes_version"] = current["manifest_version"]
        row["exported_at"] = now_text
        state["transfer_manifests"]["{}#v{}".format(manifest_id, new_version)] = row
        self._commit(state)
        return self._manifest_wire(
            state["transfer_manifests"]["{}#v{}".format(manifest_id, new_version)]
        )

    # -- cultivation reports ------------------------------------------------

    def _report_fields(
        self,
        state: Dict[str, Any],
        batch: Dict[str, Any],
        reporting_period: Any,
        now: datetime,
    ) -> Dict[str, Any]:
        if not isinstance(reporting_period, str) or len(reporting_period) != 7:
            raise ToolError(
                "validation_error",
                "reporting_period must be a calendar month in YYYY-MM form",
                "reporting_period",
            )
        try:
            date.fromisoformat(reporting_period + "-01")
        except ValueError:
            raise ToolError(
                "validation_error",
                "reporting_period must be a calendar month in YYYY-MM form; received {!r}".format(
                    reporting_period
                ),
                "reporting_period",
            )
        harvest_date = _parse_date(batch["harvest_date"], "harvest_date")
        if reporting_period != harvest_date.isoformat()[:7]:
            raise ToolError(
                "validation_error",
                "reporting_period {} must equal the harvest-date month {} of batch {}".format(
                    reporting_period,
                    harvest_date.isoformat()[:7],
                    batch["harvest_batch_id"],
                ),
                "reporting_period",
            )
        self._require_license(
            state, LICENSE_CULTIVATOR, "CULTIVATION", now, "cultivator_license_id"
        )
        if batch.get("dry_weight_grams") is None:
            raise ToolError(
                "validation_error",
                "harvest batch {} has no recorded cure measurement, so nothing can be "
                "reported".format(batch["harvest_batch_id"]),
                "harvest_batch_id",
            )
        wet = _dec(batch["wet_weight_grams"])
        dry = _dec(batch["dry_weight_grams"])
        destroyed = _dec(batch["destroyed_weight_grams"])
        if dry < 0 or wet < dry:
            raise ToolError(
                "validation_error",
                "batch {} requires wet weight at least dry weight at least zero; recorded "
                "wet={} dry={}".format(batch["harvest_batch_id"], wet, dry),
                "harvest_batch_id",
            )
        if destroyed < 0 or destroyed > dry:
            raise ToolError(
                "validation_error",
                "batch {} destroyed weight {} must be between zero and the dry weight {}".format(
                    batch["harvest_batch_id"], destroyed, dry
                ),
                "harvest_batch_id",
            )
        return {
            "cultivator_license_id": LICENSE_CULTIVATOR,
            "reporting_period": reporting_period,
            "harvest_batch_id": batch["harvest_batch_id"],
            "cultivar_name": batch["strain_name"],
            "harvest_date": batch["harvest_date"],
            "wet_weight_grams": float(wet),
            "dry_weight_grams": float(dry),
            "destroyed_weight_grams": float(destroyed),
        }

    @tool
    def export_cultivation_report(
        self,
        action: Literal["CREATE", "CORRECT", "VOID"],
        cultivation_report_id: Optional[str] = None,
        reporting_period: Optional[str] = None,
        harvest_batch_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Export a versioned monthly cultivation report to the Commonwealth Cannabis Control.

        Args:
            action: CREATE files a new CR-YYYY-MM-#### report at version 1; CORRECT and VOID
                export the next version of an existing report.
            cultivation_report_id: Existing report ID; required for CORRECT and VOID.
            reporting_period: Calendar month as YYYY-MM in America/New_York, equal to the
                batch's harvest-date month; required for CREATE.
            harvest_batch_id: Batch being reported; required for CREATE and fixed from the prior
                version on corrections.

        Returns:
            Exactly the agreed 12 wire keys of the produced version, with wet, dry and destroyed
            grams derived from the batch's current cure and destruction evidence, or an error
            envelope with no state change.
        """
        try:
            return self._impl_export_cultivation_report(
                action, cultivation_report_id, reporting_period, harvest_batch_id
            )
        except (ToolError, ValidationError, ValueError) as exc:
            return _error_payload(exc)

    def _impl_export_cultivation_report(
        self,
        action: Any,
        cultivation_report_id: Any,
        reporting_period: Any,
        harvest_batch_id: Any,
    ) -> Dict[str, Any]:
        action_value = _choice(action, "action", ("CREATE", "CORRECT", "VOID"))
        # Validate supplied values even when the selected action does not consume them.
        if cultivation_report_id is not None:
            _text(cultivation_report_id, "cultivation_report_id")
        if reporting_period is not None:
            _text(reporting_period, "reporting_period")
        if harvest_batch_id is not None:
            _text(harvest_batch_id, "harvest_batch_id")
        state = self.config.model_dump()
        now = self._now(state)
        now_text = state["current_time"]

        if action_value == "CREATE":
            if reporting_period is None:
                raise ToolError(
                    "validation_error",
                    "reporting_period is required when action is CREATE",
                    "reporting_period",
                )
            if harvest_batch_id is None:
                raise ToolError(
                    "validation_error",
                    "harvest_batch_id is required when action is CREATE",
                    "harvest_batch_id",
                )
            _text(harvest_batch_id, "harvest_batch_id")
            batch = state["harvest_batches"].get(harvest_batch_id)
            if batch is None:
                raise ToolError(
                    "validation_error",
                    "harvest_batch_id {!r} does not exist; use a batch ID from "
                    "list_harvest_batches".format(harvest_batch_id),
                    "harvest_batch_id",
                )
            fields = self._report_fields(state, batch, reporting_period, now)
            for report_id in {
                row["cultivation_report_id"] for row in state["cultivation_reports"].values()
            }:
                current = self._latest(
                    state["cultivation_reports"],
                    "cultivation_report_id",
                    report_id,
                    "cultivation_report_version",
                )
                if (
                    current is not None
                    and current.get("status") != "VOID"
                    and current.get("harvest_batch_id") == harvest_batch_id
                    and current.get("reporting_period") == reporting_period
                ):
                    raise ToolError(
                        "validation_error",
                        "report {} already covers batch {} for {}; correct that report instead of "
                        "filing a new one".format(
                            report_id, harvest_batch_id, reporting_period
                        ),
                        "harvest_batch_id",
                    )
            taken = {
                row["cultivation_report_id"]
                for row in state["cultivation_reports"].values()
            }
            seq = state.get("cultivation_report_seq")
            if not isinstance(seq, int) or isinstance(seq, bool) or seq < 1:
                seq = 1
            new_id = "CR-{}-{:04d}".format(reporting_period, seq)
            while new_id in taken:
                seq += 1
                new_id = "CR-{}-{:04d}".format(reporting_period, seq)
            state["cultivation_report_seq"] = seq + 1
            row = dict(fields)
            row.update(
                {
                    "cultivation_report_id": new_id,
                    "cultivation_report_version": 1,
                    "status": "FINAL",
                    "supersedes_version": None,
                    "exported_at": now_text,
                }
            )
            state["cultivation_reports"]["{}#v1".format(new_id)] = row
            self._commit(state)
            return self._report_wire(state["cultivation_reports"]["{}#v1".format(new_id)])

        if cultivation_report_id is None or not isinstance(cultivation_report_id, str):
            raise ToolError(
                "validation_error",
                "cultivation_report_id is required when action is {}".format(action_value),
                "cultivation_report_id",
            )
        current = self._latest(
            state["cultivation_reports"],
            "cultivation_report_id",
            cultivation_report_id,
            "cultivation_report_version",
        )
        if current is None:
            raise ToolError(
                "validation_error",
                "cultivation_report_id {!r} does not exist; use an ID from "
                "list_cultivation_reports".format(cultivation_report_id),
                "cultivation_report_id",
            )
        if current.get("status") == "VOID":
            raise ToolError(
                "validation_error",
                "report {} is VOID; a VOID version is terminal".format(cultivation_report_id),
                "cultivation_report_id",
            )
        if harvest_batch_id is not None and harvest_batch_id != current.get("harvest_batch_id"):
            raise ToolError(
                "validation_error",
                "harvest_batch_id is fixed at {} for corrections of {}".format(
                    current.get("harvest_batch_id"), cultivation_report_id
                ),
                "harvest_batch_id",
            )
        if (
            reporting_period is not None
            and reporting_period != current.get("reporting_period")
        ):
            raise ToolError(
                "validation_error",
                "reporting_period is fixed at {} for {}".format(
                    current.get("reporting_period"), cultivation_report_id
                ),
                "reporting_period",
            )
        new_version = int(current["cultivation_report_version"]) + 1
        if action_value == "VOID":
            row = dict(current)
            row["cultivation_report_version"] = new_version
            row["status"] = "VOID"
            row["supersedes_version"] = current["cultivation_report_version"]
            row["exported_at"] = now_text
            state["cultivation_reports"][
                "{}#v{}".format(cultivation_report_id, new_version)
            ] = row
            self._commit(state)
            return self._report_wire(
                state["cultivation_reports"]["{}#v{}".format(cultivation_report_id, new_version)]
            )
        batch = state["harvest_batches"].get(current.get("harvest_batch_id"))
        if batch is None:
            raise ToolError(
                "validation_error",
                "harvest batch {} for report {} is not recorded".format(
                    current.get("harvest_batch_id"), cultivation_report_id
                ),
                "harvest_batch_id",
            )
        fields = self._report_fields(
            state, batch, current.get("reporting_period"), now
        )
        row = dict(current)
        row.update(fields)
        row["cultivation_report_version"] = new_version
        row["status"] = "CORRECTED"
        row["supersedes_version"] = current["cultivation_report_version"]
        row["exported_at"] = now_text
        state["cultivation_reports"][
            "{}#v{}".format(cultivation_report_id, new_version)
        ] = row
        self._commit(state)
        return self._report_wire(
            state["cultivation_reports"]["{}#v{}".format(cultivation_report_id, new_version)]
        )

    # -- recall intakes -----------------------------------------------------

    @tool
    def import_recall_notice(
        self,
        recall_notice_id: str,
        recall_notice_version: int,
        issuing_agency: Literal["CommonwealthCannabisControl"],
        affected_license_ids: List[str],
        harvest_batch_id: str,
        coa_id: str,
        coa_version: int,
        reason_code: Literal["LABELING_ERROR", "CONTAMINATION", "LICENSE_ACTION"],
        instructions: Literal["QUARANTINE_AND_RETURN", "QUARANTINE_ONLY"],
        issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        effective_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        status: Literal["FINAL", "CORRECTED", "VOID"],
        supersedes_version: Optional[int],
    ) -> Dict[str, Any]:
        """Import one versioned recall notice from the Commonwealth Cannabis Control.

        Args:
            recall_notice_id: CCC recall business ID, e.g. "RC-2026-0007".
            recall_notice_version: Version number; 1 for a first version, otherwise the current
                highest plus one.
            issuing_agency: Must be "CommonwealthCannabisControl".
            affected_license_ids: Ordered array of affected license IDs; order is preserved.
            harvest_batch_id: Harvest batch named by the recall; preserved even when not
                recorded locally.
            coa_id: COA business ID referenced by the recall.
            coa_version: Exact COA version referenced by the recall.
            reason_code: LABELING_ERROR, CONTAMINATION or LICENSE_ACTION.
            instructions: QUARANTINE_AND_RETURN or QUARANTINE_ONLY.
            issued_at: Timezone-aware issuance instant; not after the console clock.
            effective_at: Timezone-aware effective instant; on or after issued_at.
            status: FINAL on a first version, CORRECTED or VOID on later versions.
            supersedes_version: Null on a first version, otherwise the immediately prior
                version.

        Returns:
            The stored notice with every wire value, plus received_at, is_current, applied and
            harvest_batch_matched. Importing never moves, destroys or releases inventory; use
            apply_recall_notice to quarantine the named batch.
        """
        try:
            return self._impl_import_recall_notice(
                recall_notice_id,
                recall_notice_version,
                issuing_agency,
                affected_license_ids,
                harvest_batch_id,
                coa_id,
                coa_version,
                reason_code,
                instructions,
                issued_at,
                effective_at,
                status,
                supersedes_version,
            )
        except (ToolError, ValidationError, ValueError) as exc:
            return _error_payload(exc)

    def _impl_import_recall_notice(
        self,
        recall_notice_id: Any,
        recall_notice_version: Any,
        issuing_agency: Any,
        affected_license_ids: Any,
        harvest_batch_id: Any,
        coa_id: Any,
        coa_version: Any,
        reason_code: Any,
        instructions: Any,
        issued_at: Any,
        effective_at: Any,
        status: Any,
        supersedes_version: Any,
    ) -> Dict[str, Any]:
        _text(recall_notice_id, "recall_notice_id")
        _text(harvest_batch_id, "harvest_batch_id")
        _text(coa_id, "coa_id")
        version = _integer(recall_notice_version, "recall_notice_version")
        if version < 1:
            raise ToolError(
                "validation_error",
                "recall_notice_version must be 1 or greater",
                "recall_notice_version",
            )
        coa_version_value = _integer(coa_version, "coa_version")
        if coa_version_value < 1:
            raise ToolError("validation_error", "coa_version must be 1 or greater", "coa_version")
        agency = _choice(issuing_agency, "issuing_agency", (ISSUING_AGENCY,))
        reason = _choice(
            reason_code, "reason_code", ("LABELING_ERROR", "CONTAMINATION", "LICENSE_ACTION")
        )
        instruction = _choice(
            instructions, "instructions", ("QUARANTINE_AND_RETURN", "QUARANTINE_ONLY")
        )
        status_value = _choice(status, "status", ("FINAL", "CORRECTED", "VOID"))
        if not isinstance(affected_license_ids, list) or any(
            not isinstance(item, str) for item in affected_license_ids
        ):
            raise ToolError(
                "validation_error",
                "affected_license_ids must be an ordered array of license IDs",
                "affected_license_ids",
            )
        if supersedes_version is not None:
            supersedes_version = _integer(supersedes_version, "supersedes_version")
        issued = _parse_instant(issued_at, "issued_at")
        effective = _parse_instant(effective_at, "effective_at")
        state = self.config.model_dump()
        now = self._now(state)
        if issued > now:
            raise ToolError(
                "validation_error",
                "issued_at cannot be after current_time {}".format(state["current_time"]),
                "issued_at",
            )
        if effective < issued:
            raise ToolError(
                "validation_error",
                "effective_at must be on or after issued_at {}".format(issued_at),
                "effective_at",
            )
        existing = [
            row
            for row in state["recall_notices"].values()
            if row.get("recall_notice_id") == recall_notice_id
        ]
        for row in existing:
            if row.get("recall_notice_version") == version:
                raise ToolError(
                    "duplicate_import",
                    "recall notice {} version {} is already imported; no new version was "
                    "stored".format(recall_notice_id, version),
                    "recall_notice_version",
                )
        if not existing:
            if version != 1:
                raise ToolError(
                    "validation_error",
                    "the first version of recall notice {} must be recall_notice_version 1; "
                    "received {}".format(recall_notice_id, version),
                    "recall_notice_version",
                )
            if supersedes_version is not None:
                raise ToolError(
                    "validation_error",
                    "supersedes_version must be null on the first version of recall notice "
                    "{}".format(recall_notice_id),
                    "supersedes_version",
                )
            if status_value != "FINAL":
                raise ToolError(
                    "validation_error",
                    "the first version of recall notice {} must have status FINAL; received "
                    "{}".format(recall_notice_id, status_value),
                    "status",
                )
        else:
            highest = max(row["recall_notice_version"] for row in existing)
            if version != highest + 1:
                raise ToolError(
                    "validation_error",
                    "recall_notice_version for {} must be the current highest plus one ({}); "
                    "received {}".format(recall_notice_id, highest + 1, version),
                    "recall_notice_version",
                )
            if supersedes_version != highest:
                raise ToolError(
                    "validation_error",
                    "supersedes_version must name the immediately prior version {} of {}".format(
                        highest, recall_notice_id
                    ),
                    "supersedes_version",
                )
            if status_value not in ("CORRECTED", "VOID"):
                raise ToolError(
                    "validation_error",
                    "later recall versions must have status CORRECTED or VOID; received "
                    "{}".format(status_value),
                    "status",
                )
        row = {
            "recall_notice_id": recall_notice_id,
            "recall_notice_version": version,
            "issuing_agency": agency,
            "affected_license_ids": list(affected_license_ids),
            "harvest_batch_id": harvest_batch_id,
            "coa_id": coa_id,
            "coa_version": coa_version_value,
            "reason_code": reason,
            "instructions": instruction,
            "issued_at": issued_at,
            "effective_at": effective_at,
            "status": status_value,
            "supersedes_version": supersedes_version,
            "received_at": state["current_time"],
        }
        state["recall_notices"]["{}#v{}".format(recall_notice_id, version)] = row
        self._commit(state)
        stored = state["recall_notices"]["{}#v{}".format(recall_notice_id, version)]
        view = self._recall_wire(stored)
        view["received_at"] = stored["received_at"]
        current = self._latest(
            state["recall_notices"], "recall_notice_id", recall_notice_id, "recall_notice_version"
        )
        view["is_current"] = bool(
            current is not None and current.get("recall_notice_version") == version
        )
        view["applied"] = self._recall_applied(state, stored)
        view["harvest_batch_matched"] = harvest_batch_id in state["harvest_batches"]
        return view

    def _recall_applied(self, state: Dict[str, Any], row: Dict[str, Any]) -> bool:
        batch = (state.get("harvest_batches") or {}).get(row.get("harvest_batch_id"))
        if batch is None:
            return False
        return any(
            application.get("recall_notice_id") == row.get("recall_notice_id")
            and application.get("recall_notice_version") == row.get("recall_notice_version")
            for application in batch.get("quarantine_applications") or []
        )

    @tool
    def apply_recall_notice(
        self, recall_notice_id: str, recall_notice_version: int
    ) -> Dict[str, Any]:
        """Apply or lift the current version of an imported recall notice on its harvest batch.

        Args:
            recall_notice_id: Imported recall business ID, e.g. "RC-2026-0007".
            recall_notice_version: Version to apply; must be the current highest version and at
                or after the notice's effective_at.

        Returns:
            The applied notice state with the named batch's quarantine_applications. A FINAL or
            CORRECTED version quarantines the batch and blocks new or corrected manifests; a
            VOID version removes the quarantine. Inventory is never moved, destroyed or
            released.
        """
        try:
            return self._impl_apply_recall_notice(recall_notice_id, recall_notice_version)
        except (ToolError, ValidationError, ValueError) as exc:
            return _error_payload(exc)

    def _impl_apply_recall_notice(
        self, recall_notice_id: Any, recall_notice_version: Any
    ) -> Dict[str, Any]:
        _text(recall_notice_id, "recall_notice_id")
        version = _integer(recall_notice_version, "recall_notice_version")
        state = self.config.model_dump()
        notice = state["recall_notices"].get("{}#v{}".format(recall_notice_id, version))
        if notice is None:
            raise ToolError(
                "validation_error",
                "recall notice {} version {} is not imported; use a version from "
                "list_recall_notices".format(recall_notice_id, version),
                "recall_notice_version",
            )
        current = self._latest(
            state["recall_notices"], "recall_notice_id", recall_notice_id, "recall_notice_version"
        )
        if current is None or current.get("recall_notice_version") != version:
            raise ToolError(
                "validation_error",
                "only the current version of recall notice {} may be applied (current version "
                "{})".format(
                    recall_notice_id,
                    current.get("recall_notice_version") if current else None,
                ),
                "recall_notice_version",
            )
        now = self._now(state)
        effective = _parse_instant(notice.get("effective_at"), "effective_at")
        if effective > now:
            raise ToolError(
                "validation_error",
                "recall notice {} version {} is not effective until {}".format(
                    recall_notice_id, version, notice.get("effective_at")
                ),
                "recall_notice_version",
            )
        batch_id = notice.get("harvest_batch_id")
        applied = False
        if notice.get("status") in ("FINAL", "CORRECTED"):
            batch = state["harvest_batches"].get(batch_id)
            if batch is None:
                raise ToolError(
                    "validation_error",
                    "harvest_batch_id {!r} named by recall notice {} is not recorded; the "
                    "quarantine cannot be applied".format(batch_id, recall_notice_id),
                    "harvest_batch_id",
                )
            for other in state["harvest_batches"].values():
                other["quarantine_applications"] = [
                    application
                    for application in other.get("quarantine_applications") or []
                    if application.get("recall_notice_id") != recall_notice_id
                ]
            batch["quarantine_applications"].append(
                {
                    "recall_notice_id": recall_notice_id,
                    "recall_notice_version": version,
                    "instructions": notice.get("instructions"),
                    "applied_at": state["current_time"],
                }
            )
            applied = True
        else:
            for other in state["harvest_batches"].values():
                other["quarantine_applications"] = [
                    application
                    for application in other.get("quarantine_applications") or []
                    if application.get("recall_notice_id") != recall_notice_id
                ]
        self._commit(state)
        batch = state["harvest_batches"].get(batch_id) or {}
        return {
            "recall_notice_id": recall_notice_id,
            "recall_notice_version": version,
            "harvest_batch_id": batch_id,
            "status": notice.get("status"),
            "applied": applied,
            "quarantine_applications": [
                {
                    "recall_notice_id": application["recall_notice_id"],
                    "recall_notice_version": application["recall_notice_version"],
                    "instructions": application["instructions"],
                    "applied_at": application["applied_at"],
                }
                for application in batch.get("quarantine_applications") or []
            ],
        }

    # -- read tools ---------------------------------------------------------

    @tool
    def list_reference_data(self) -> Dict[str, Any]:
        """Read the local license/facility reference rows and the cultivar master.

        Args:
            None.

        Returns:
            `{"licenses": [...], "strains": [...]}` with every license row (license_id,
            legal_name, facility_id, license_type, status, valid_until) and every strain name;
            use these exact IDs when creating harvests, sample orders, manifests and reports.
        """
        try:
            state = self.config.model_dump()
            return {
                "licenses": [
                    {
                        "license_id": row["license_id"],
                        "legal_name": row["legal_name"],
                        "facility_id": row["facility_id"],
                        "license_type": row["license_type"],
                        "status": row["status"],
                        "valid_until": row["valid_until"],
                    }
                    for row in state["licenses"].values()
                ],
                "strains": [
                    {"strain_name": row["strain_name"]} for row in state["strains"].values()
                ],
            }
        except (ToolError, ValidationError, ValueError) as exc:
            return _error_payload(exc)

    @tool
    def list_harvest_batches(self, harvest_batch_id: Optional[str] = None) -> Dict[str, Any]:
        """Read harvest batches with cure, destruction, packaging, release and quarantine state.

        Args:
            harvest_batch_id: Optional exact batch ID filter, e.g. "HB-2026-0142"; omit to read
                every batch.

        Returns:
            `{"harvest_batches": [...]}`; each row carries the stored batch fields plus nested
            package_lots (with derived release_state QUARANTINED, RELEASED or UNRELEASED),
            release_decisions and quarantine_applications.
        """
        try:
            state = self.config.model_dump()
            batches = state["harvest_batches"]
            if harvest_batch_id is not None:
                if not isinstance(harvest_batch_id, str):
                    raise ToolError(
                        "validation_error", "harvest_batch_id must be a string", "harvest_batch_id"
                    )
                batches = {
                    key: value
                    for key, value in batches.items()
                    if key == harvest_batch_id
                }
            return {
                "harvest_batches": [
                    self._batch_view(state, batch) for batch in batches.values()
                ]
            }
        except (ToolError, ValidationError, ValueError) as exc:
            return _error_payload(exc)

    @tool
    def list_sample_orders(
        self,
        sample_order_id: Optional[str] = None,
        harvest_batch_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Read sample-order versions with export and COA-receipt status.

        Args:
            sample_order_id: Optional exact sample-order ID filter, e.g. "SO-2026-0031".
            harvest_batch_id: Optional exact harvest-batch ID filter.

        Returns:
            `{"sample_orders": [...]}` ordered by order ID then version; each row carries every
            wire key plus exported_at, is_current and coa_received (true once an imported COA
            cites that exact order version).
        """
        try:
            state = self.config.model_dump()
            for value, field in (
                (sample_order_id, "sample_order_id"),
                (harvest_batch_id, "harvest_batch_id"),
            ):
                if value is not None and not isinstance(value, str):
                    raise ToolError("validation_error", "{} must be a string".format(field), field)
            rows = [
                row
                for row in state["sample_orders"].values()
                if (sample_order_id is None or row.get("sample_order_id") == sample_order_id)
                and (
                    harvest_batch_id is None
                    or row.get("harvest_batch_id") == harvest_batch_id
                )
            ]
            rows.sort(key=lambda row: (row["sample_order_id"], row["sample_order_version"]))
            output = []
            for row in rows:
                view = self._sample_order_wire(row)
                view["exported_at"] = row["exported_at"]
                current = self._latest(
                    state["sample_orders"],
                    "sample_order_id",
                    row["sample_order_id"],
                    "sample_order_version",
                )
                view["is_current"] = bool(
                    current is not None
                    and current.get("sample_order_version") == row["sample_order_version"]
                )
                view["coa_received"] = any(
                    coa.get("sample_order_id") == row["sample_order_id"]
                    and coa.get("sample_order_version") == row["sample_order_version"]
                    for coa in state["coas"].values()
                )
                output.append(view)
            return {"sample_orders": output}
        except (ToolError, ValidationError, ValueError) as exc:
            return _error_payload(exc)

    @tool
    def list_coas(
        self,
        coa_id: Optional[str] = None,
        harvest_batch_id: Optional[str] = None,
        sample_order_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Read imported COA versions with currentness and local matching flags.

        Args:
            coa_id: Optional exact COA ID filter, e.g. "COA-2026-0142".
            harvest_batch_id: Optional exact harvest-batch ID filter.
            sample_order_id: Optional exact sample-order ID filter.

        Returns:
            `{"coas": [...]}` ordered by COA ID then version; each row carries every wire value
            (panel arrays in the order sent) plus received_at, is_current,
            sample_order_matched and harvest_batch_matched. Superseded and VOID versions stay
            readable.
        """
        try:
            state = self.config.model_dump()
            for value, field in (
                (coa_id, "coa_id"),
                (harvest_batch_id, "harvest_batch_id"),
                (sample_order_id, "sample_order_id"),
            ):
                if value is not None and not isinstance(value, str):
                    raise ToolError("validation_error", "{} must be a string".format(field), field)
            rows = [
                row
                for row in state["coas"].values()
                if (coa_id is None or row.get("coa_id") == coa_id)
                and (
                    harvest_batch_id is None
                    or row.get("harvest_batch_id") == harvest_batch_id
                )
                and (
                    sample_order_id is None
                    or row.get("sample_order_id") == sample_order_id
                )
            ]
            rows.sort(key=lambda row: (row["coa_id"], row["coa_version"]))
            return {
                "coas": [self._coa_view(state, row) for row in rows]
            }
        except (ToolError, ValidationError, ValueError) as exc:
            return _error_payload(exc)

    @tool
    def list_transfer_manifests(
        self,
        manifest_id: Optional[str] = None,
        harvest_batch_id: Optional[str] = None,
        package_lot_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Read transfer-manifest versions with currentness.

        Args:
            manifest_id: Optional exact manifest ID filter, e.g. "TM-2026-0088".
            harvest_batch_id: Optional exact harvest-batch ID filter.
            package_lot_id: Optional exact package-lot ID filter.

        Returns:
            `{"transfer_manifests": [...]}` ordered by manifest ID then version; each row carries
            every wire key plus exported_at and is_current. No pickup, delivery or custody state
            is recorded or inferred here.
        """
        try:
            state = self.config.model_dump()
            for value, field in (
                (manifest_id, "manifest_id"),
                (harvest_batch_id, "harvest_batch_id"),
                (package_lot_id, "package_lot_id"),
            ):
                if value is not None and not isinstance(value, str):
                    raise ToolError("validation_error", "{} must be a string".format(field), field)
            rows = [
                row
                for row in state["transfer_manifests"].values()
                if (manifest_id is None or row.get("manifest_id") == manifest_id)
                and (
                    harvest_batch_id is None
                    or row.get("harvest_batch_id") == harvest_batch_id
                )
                and (
                    package_lot_id is None or row.get("package_lot_id") == package_lot_id
                )
            ]
            rows.sort(key=lambda row: (row["manifest_id"], row["manifest_version"]))
            output = []
            for row in rows:
                view = self._manifest_wire(row)
                view["exported_at"] = row["exported_at"]
                current = self._latest(
                    state["transfer_manifests"],
                    "manifest_id",
                    row["manifest_id"],
                    "manifest_version",
                )
                view["is_current"] = bool(
                    current is not None
                    and current.get("manifest_version") == row["manifest_version"]
                )
                output.append(view)
            return {"transfer_manifests": output}
        except (ToolError, ValidationError, ValueError) as exc:
            return _error_payload(exc)

    @tool
    def list_cultivation_reports(
        self,
        cultivation_report_id: Optional[str] = None,
        harvest_batch_id: Optional[str] = None,
        reporting_period: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Read cultivation-report versions with staleness against current batch evidence.

        Args:
            cultivation_report_id: Optional exact report ID filter, e.g. "CR-2026-09-0142".
            harvest_batch_id: Optional exact harvest-batch ID filter.
            reporting_period: Optional exact YYYY-MM reporting-period filter in America/New_York.

        Returns:
            `{"cultivation_reports": [...]}` ordered by report ID then version; each row carries
            every wire key plus exported_at, is_current and is_stale (true for a FINAL or
            CORRECTED version whose dry or destroyed grams no longer match the batch).
        """
        try:
            state = self.config.model_dump()
            for value, field in (
                (cultivation_report_id, "cultivation_report_id"),
                (harvest_batch_id, "harvest_batch_id"),
                (reporting_period, "reporting_period"),
            ):
                if value is not None and not isinstance(value, str):
                    raise ToolError("validation_error", "{} must be a string".format(field), field)
            rows = [
                row
                for row in state["cultivation_reports"].values()
                if (
                    cultivation_report_id is None
                    or row.get("cultivation_report_id") == cultivation_report_id
                )
                and (
                    harvest_batch_id is None
                    or row.get("harvest_batch_id") == harvest_batch_id
                )
                and (
                    reporting_period is None
                    or row.get("reporting_period") == reporting_period
                )
            ]
            rows.sort(
                key=lambda row: (
                    row["cultivation_report_id"],
                    row["cultivation_report_version"],
                )
            )
            output = []
            for row in rows:
                view = self._report_wire(row)
                view["exported_at"] = row["exported_at"]
                current = self._latest(
                    state["cultivation_reports"],
                    "cultivation_report_id",
                    row["cultivation_report_id"],
                    "cultivation_report_version",
                )
                view["is_current"] = bool(
                    current is not None
                    and current.get("cultivation_report_version")
                    == row["cultivation_report_version"]
                )
                view["is_stale"] = self._report_stale(state, row)
                output.append(view)
            return {"cultivation_reports": output}
        except (ToolError, ValidationError, ValueError) as exc:
            return _error_payload(exc)

    @tool
    def list_recall_notices(
        self,
        recall_notice_id: Optional[str] = None,
        harvest_batch_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Read imported recall-notice versions with currentness and local application status.

        Args:
            recall_notice_id: Optional exact recall-notice ID filter, e.g. "RC-2026-0007".
            harvest_batch_id: Optional exact harvest-batch ID filter.

        Returns:
            `{"recall_notices": [...]}` ordered by notice ID then version; each row carries every
            wire key (affected_license_ids in the order sent) plus received_at, is_current,
            applied and harvest_batch_matched.
        """
        try:
            state = self.config.model_dump()
            for value, field in (
                (recall_notice_id, "recall_notice_id"),
                (harvest_batch_id, "harvest_batch_id"),
            ):
                if value is not None and not isinstance(value, str):
                    raise ToolError("validation_error", "{} must be a string".format(field), field)
            rows = [
                row
                for row in state["recall_notices"].values()
                if (
                    recall_notice_id is None
                    or row.get("recall_notice_id") == recall_notice_id
                )
                and (
                    harvest_batch_id is None
                    or row.get("harvest_batch_id") == harvest_batch_id
                )
            ]
            rows.sort(
                key=lambda row: (row["recall_notice_id"], row["recall_notice_version"])
            )
            output = []
            for row in rows:
                view = self._recall_wire(row)
                view["received_at"] = row["received_at"]
                current = self._latest(
                    state["recall_notices"],
                    "recall_notice_id",
                    row["recall_notice_id"],
                    "recall_notice_version",
                )
                view["is_current"] = bool(
                    current is not None
                    and current.get("recall_notice_version")
                    == row["recall_notice_version"]
                )
                view["applied"] = self._recall_applied(state, row)
                view["harvest_batch_matched"] = row.get("harvest_batch_id") in (
                    state.get("harvest_batches") or {}
                )
                output.append(view)
            return {"recall_notices": output}
        except (ToolError, ValidationError, ValueError) as exc:
            return _error_payload(exc)


DATABASE_SCHEMA = [
    LicenseReference,
    Strain,
    CureMeasurement,
    DestructionEntry,
    QuarantineApplication,
    HarvestBatch,
    PackageLot,
    SampleOrder,
    PotencyResult,
    PesticidesResult,
    MicrobialsResult,
    HeavyMetalsResult,
    COA,
    ReleaseDecision,
    TransferManifest,
    CultivationReport,
    RecallNotice,
    MainModel,
]

TOOL_CLASS = PioneerCultivation
