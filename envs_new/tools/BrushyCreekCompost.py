"""Brushy Creek Compost Facility (FAC-BCC-01) operations-manager console.

Part of the City of Greenville 2026-27 commercial organics diversion cycle.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

FACILITY_ID = "FAC-BCC-01"
FACILITY_NAME = "Brushy Creek Compost Facility"
TIME_ZONE_NAME = "America/New_York"
PROGRAM_TZ = ZoneInfo(TIME_ZONE_NAME)
DEFAULT_SPEC_ID = "BRS-SPEC-2026-02"

# Simulator facility policy (local operating limits, not statutory values).
ACCEPT_CONTAMINATION_MAX_PCT = Decimal("2.0")
REJECT_CONTAMINATION_MIN_PCT = Decimal("8.0")
WEIGHT_TOLERANCE_PCT = Decimal("5.0")
ONE_DECIMAL = Decimal("0.1")

OUTCOMES = ("ACCEPTED", "DOWNGRADED", "REJECTED")
REASON_CODES = (
    "CONTAMINATION_OVER_LIMIT",
    "PROHIBITED_MATERIAL",
    "OVER_CAPACITY",
    "WEIGHT_OUT_OF_TOLERANCE",
)
REASON_ORDER = {code: index for index, code in enumerate(REASON_CODES)}

DELIVERY_WIRE_KEYS = (
    "delivery_id",
    "version",
    "supersedes_version",
    "collection_request_id",
    "service_confirmation_id",
    "participant_id",
    "site_id",
    "facility_id",
    "truck_id",
    "scale_ticket_no",
    "arrived_at",
    "net_weight_lb",
    "container_count",
    "hauler_contamination_pct",
)
DECISION_WIRE_KEYS = (
    "intake_decision_id",
    "version",
    "supersedes_version",
    "delivery_id",
    "delivery_version",
    "facility_id",
    "decided_at",
    "intake_weight_lb",
    "contamination_pct",
    "outcome",
    "reason_code",
    "batch_id",
)
QUALITY_WIRE_KEYS = (
    "batch_id",
    "version",
    "supersedes_version",
    "facility_id",
    "spec_id",
    "screened_on",
    "volume_cu_yd",
    "maturity_index",
    "inert_pct",
    "fecal_coliform_mpn_per_g",
    "salmonella_present",
    "report_result",
    "nonconformance_code",
)
PO_WIRE_KEYS = (
    "purchase_order_id",
    "version",
    "supersedes_version",
    "buyer_id",
    "facility_id",
    "batch_id",
    "quality_report_version",
    "volume_cu_yd",
    "price_per_cu_yd_usd",
    "pickup_window_start",
    "pickup_window_end",
    "order_status",
)
THROUGHPUT_WIRE_KEYS = (
    "throughput_report_id",
    "version",
    "supersedes_version",
    "facility_id",
    "period_start",
    "period_end",
    "intake_weight_lb",
    "rejected_weight_lb",
    "product_volume_cu_yd",
    "batch_count",
)


# ---------------------------------------------------------------------------
# small value helpers
# ---------------------------------------------------------------------------


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    body: Dict[str, object] = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


def _bad(field: str, message: str) -> dict:
    return _err("VALIDATION_ERROR", message, field)


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _parse_instant(value: object) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _parse_date(value: object) -> Optional[date]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        return None
    if parsed.isoformat() != text:
        return None
    return parsed


def _local_date(instant: datetime) -> date:
    return instant.astimezone(PROGRAM_TZ).date()


def _dec(value: object) -> Decimal:
    return Decimal(str(value))


def _round_volume(total: Decimal) -> float:
    return float(total.quantize(ONE_DECIMAL, rounding=ROUND_HALF_UP))


# ---------------------------------------------------------------------------
# database schema
# ---------------------------------------------------------------------------


class ReferenceDetails(BaseModel):
    """Type-specific reference attributes; unused keys stay null."""

    permit_id: Optional[str] = None
    feedstock_category: Optional[str] = None
    permitted_onsite_capacity_cu_yd: Optional[float] = None
    time_zone: Optional[str] = None
    pathogen_rule: Optional[str] = None
    fecal_coliform_max_mpn_per_g: Optional[int] = None
    salmonella_allowed: Optional[bool] = None
    inert_pct_max: Optional[float] = None
    maturity_index_min: Optional[float] = None
    period_start: Optional[str] = None
    period_end: Optional[str] = None
    participant_id: Optional[str] = None
    site_id: Optional[str] = None
    agreement_id: Optional[str] = None
    hauler_id: Optional[str] = None
    buyer_id: Optional[str] = None


class ReferenceData(BaseModel):
    """Read-only facility, product-spec, program-period and counterparty rows."""

    reference_type: Literal["FACILITY", "PRODUCT_SPEC", "PROGRAM_PERIOD", "COUNTERPARTY"]
    reference_id: str
    display_name: str
    details: ReferenceDetails = Field(default_factory=ReferenceDetails)


class ReceivedLoadDelivery(BaseModel):
    """One hauler-owned load-delivery version, stored verbatim."""

    row_key: str
    delivery_id: str
    version: int = Field(ge=1)
    supersedes_version: Optional[int]
    collection_request_id: str
    service_confirmation_id: str
    participant_id: str
    site_id: str
    facility_id: str
    truck_id: str
    scale_ticket_no: str
    arrived_at: str
    net_weight_lb: int = Field(ge=0)
    container_count: int = Field(ge=0)
    hauler_contamination_pct: float = Field(ge=0, le=100)
    received_at: str
    is_current: bool = True


class IntakeDecision(BaseModel):
    """One facility-owned intake-decision version exported to the hauler."""

    row_key: str
    intake_decision_id: str
    version: int = Field(ge=1)
    supersedes_version: Optional[int]
    delivery_id: str
    delivery_version: int = Field(ge=1)
    facility_id: str
    decided_at: str
    intake_weight_lb: int = Field(ge=0)
    contamination_pct: float = Field(ge=0, le=100)
    outcome: Literal["ACCEPTED", "DOWNGRADED", "REJECTED"]
    reason_code: Optional[
        Literal[
            "CONTAMINATION_OVER_LIMIT",
            "PROHIBITED_MATERIAL",
            "OVER_CAPACITY",
            "WEIGHT_OUT_OF_TOLERANCE",
        ]
    ]
    batch_id: Optional[str]
    prohibited_material_recovered: bool = False
    prohibited_material_separable: Optional[bool] = None
    capacity_exceeded: bool = False
    exported_at: str
    is_current: bool = True


class Batch(BaseModel):
    """Facility windrow or screened batch."""

    batch_id: str
    facility_id: str = FACILITY_ID
    opened_on: str
    eligibility_class: Literal["SPEC_PRODUCT", "OVERS_PROCESS_ONLY"]
    status: Literal["OPEN", "SCREENED"] = "OPEN"
    screened_on: Optional[str] = None
    volume_cu_yd: Optional[float] = None
    current_screening_id: Optional[str] = None


class BatchScreeningEvent(BaseModel):
    """Facility screening and laboratory evidence for one sampling episode."""

    screening_id: str
    batch_id: str
    screened_on: str
    volume_cu_yd: float = Field(ge=0)
    maturity_index: Optional[float] = Field(default=None, ge=0, le=1)
    inert_pct: Optional[float] = Field(default=None, ge=0, le=100)
    fecal_coliform_mpn_per_g: Optional[int] = Field(default=None, ge=0)
    salmonella_present: Optional[bool] = None
    supersedes_screening_id: Optional[str] = None
    recorded_at: str
    is_current: bool = True


class BatchQualityReport(BaseModel):
    """Unsent draft or exported BRS-SPEC-2026-02 quality-report version."""

    row_key: str
    batch_id: str
    version: Optional[int] = None
    supersedes_version: Optional[int] = None
    status: Literal["DRAFT", "EXPORTED"]
    facility_id: str = FACILITY_ID
    spec_id: str = DEFAULT_SPEC_ID
    screening_event_id: str
    screened_on: str
    volume_cu_yd: float = Field(ge=0)
    maturity_index: Optional[float] = Field(default=None, ge=0, le=1)
    inert_pct: Optional[float] = Field(default=None, ge=0, le=100)
    fecal_coliform_mpn_per_g: Optional[int] = Field(default=None, ge=0)
    salmonella_present: Optional[bool] = None
    report_result: Optional[Literal["COMPLIANT", "NONCOMPLIANT"]] = None
    nonconformance_code: Optional[Literal["PATHOGEN", "FOREIGN_MATTER", "MATURITY"]] = None
    exported_at: Optional[str] = None


class ReceivedPurchaseOrder(BaseModel):
    """One buyer-owned purchase-order version, stored verbatim."""

    row_key: str
    purchase_order_id: str
    version: int = Field(ge=1)
    supersedes_version: Optional[int]
    buyer_id: str
    facility_id: str
    batch_id: str
    quality_report_version: int = Field(ge=1)
    volume_cu_yd: float = Field(ge=0)
    price_per_cu_yd_usd: float = Field(ge=0)
    pickup_window_start: str
    pickup_window_end: str
    order_status: Literal["PLACED", "REDUCED", "CANCELLED"]
    received_at: str
    is_current: bool = True


class ThroughputReport(BaseModel):
    """One facility-owned monthly throughput-report version exported to the city."""

    row_key: str
    throughput_report_id: str
    version: int = Field(ge=1)
    supersedes_version: Optional[int]
    facility_id: str = FACILITY_ID
    period_start: str
    period_end: str
    intake_weight_lb: int = Field(ge=0)
    rejected_weight_lb: int = Field(ge=0)
    product_volume_cu_yd: float = Field(ge=0)
    batch_count: int = Field(ge=0)
    exported_at: str
    is_current: bool = True


def _default_reference_data() -> Dict[str, ReferenceData]:
    rows: List[ReferenceData] = [
        ReferenceData(
            reference_type="FACILITY",
            reference_id=FACILITY_ID,
            display_name=FACILITY_NAME,
            details=ReferenceDetails(
                permit_id="SC-COMP-2026-014",
                feedstock_category="SC_CATEGORY_TWO",
                permitted_onsite_capacity_cu_yd=2500.0,
                time_zone=TIME_ZONE_NAME,
            ),
        ),
        ReferenceData(
            reference_type="PRODUCT_SPEC",
            reference_id=DEFAULT_SPEC_ID,
            display_name="Broad River Soils compost product specification BRS-SPEC-2026-02",
            details=ReferenceDetails(
                pathogen_rule="FECAL_COLIFORM_LT_1000_OR_SALMONELLA_ABSENT",
                fecal_coliform_max_mpn_per_g=1000,
                salmonella_allowed=False,
                inert_pct_max=1.0,
                maturity_index_min=0.70,
            ),
        ),
        ReferenceData(
            reference_type="COUNTERPARTY",
            reference_id="BG-0142",
            display_name="Bellwood Grocers",
            details=ReferenceDetails(participant_id="BG-0142", agreement_id="FR-2026-0142"),
        ),
        ReferenceData(
            reference_type="COUNTERPARTY",
            reference_id="SITE-BG-0142",
            display_name="Bellwood Haywood Road",
            details=ReferenceDetails(
                participant_id="BG-0142", site_id="SITE-BG-0142", agreement_id="FR-2026-0142"
            ),
        ),
        ReferenceData(
            reference_type="COUNTERPARTY",
            reference_id="SITE-BG-0207",
            display_name="Bellwood Wade Hampton",
            details=ReferenceDetails(
                participant_id="BG-0142", site_id="SITE-BG-0207", agreement_id="FR-2026-0142"
            ),
        ),
        ReferenceData(
            reference_type="COUNTERPARTY",
            reference_id="FR-2026-0142",
            display_name="Bellwood Grocers commercial organics participant agreement",
            details=ReferenceDetails(participant_id="BG-0142", agreement_id="FR-2026-0142"),
        ),
        ReferenceData(
            reference_type="COUNTERPARTY",
            reference_id="RRH-2026",
            display_name="ReedyRiver Hauling",
            details=ReferenceDetails(hauler_id="RRH-2026"),
        ),
        ReferenceData(
            reference_type="COUNTERPARTY",
            reference_id="BRS-01",
            display_name="Broad River Soils",
            details=ReferenceDetails(buyer_id="BRS-01"),
        ),
    ]
    for year in (2026, 2027):
        for month in range(1, 13):
            if year == 2026 and month < 7:
                continue
            if year == 2027 and month > 6:
                continue
            start = date(year, month, 1)
            if month == 12:
                end = date(year, 12, 31)
            else:
                end = date(year, month + 1, 1) - timedelta(days=1)
            rows.append(
                ReferenceData(
                    reference_type="PROGRAM_PERIOD",
                    reference_id=f"PERIOD-{year}-{month:02d}",
                    display_name=f"Program month {year}-{month:02d}",
                    details=ReferenceDetails(
                        period_start=start.isoformat(),
                        period_end=end.isoformat(),
                        time_zone=TIME_ZONE_NAME,
                    ),
                )
            )
    return {row.reference_id: row for row in rows}


def _default_batches() -> Dict[str, Batch]:
    return {
        "B-2026-06": Batch(
            batch_id="B-2026-06",
            opened_on="2026-06-10",
            eligibility_class="SPEC_PRODUCT",
            status="SCREENED",
            screened_on="2026-07-15",
            volume_cu_yd=118.5,
            current_screening_id="BS-2026-06-01",
        )
    }


def _default_screenings() -> Dict[str, BatchScreeningEvent]:
    return {
        "BS-2026-06-01": BatchScreeningEvent(
            screening_id="BS-2026-06-01",
            batch_id="B-2026-06",
            screened_on="2026-07-15",
            volume_cu_yd=118.5,
            maturity_index=None,
            inert_pct=None,
            fecal_coliform_mpn_per_g=None,
            salmonella_present=None,
            supersedes_screening_id=None,
            recorded_at="2026-07-15T18:00:00Z",
            is_current=True,
        )
    }


def _default_quality_reports() -> Dict[str, BatchQualityReport]:
    return {
        "B-2026-06#draft": BatchQualityReport(
            row_key="B-2026-06#draft",
            batch_id="B-2026-06",
            version=None,
            supersedes_version=None,
            status="DRAFT",
            facility_id=FACILITY_ID,
            spec_id=DEFAULT_SPEC_ID,
            screening_event_id="BS-2026-06-01",
            screened_on="2026-07-15",
            volume_cu_yd=118.5,
            maturity_index=None,
            inert_pct=None,
            fecal_coliform_mpn_per_g=None,
            salmonella_present=None,
            report_result=None,
            nonconformance_code=None,
            exported_at=None,
        )
    }


class MainModel(BaseModel):
    """Complete Brushy Creek Compost console state."""

    current_time: str = "2026-07-20T14:00:00+00:00"
    reference_data: Dict[str, ReferenceData] = Field(default_factory=_default_reference_data)
    deliveries: Dict[str, ReceivedLoadDelivery] = Field(default_factory=dict)
    intake_decisions: Dict[str, IntakeDecision] = Field(default_factory=dict)
    batches: Dict[str, Batch] = Field(default_factory=_default_batches)
    screenings: Dict[str, BatchScreeningEvent] = Field(default_factory=_default_screenings)
    quality_reports: Dict[str, BatchQualityReport] = Field(default_factory=_default_quality_reports)
    purchase_orders: Dict[str, ReceivedPurchaseOrder] = Field(default_factory=dict)
    throughput_reports: Dict[str, ThroughputReport] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    ReferenceDetails,
    ReferenceData,
    ReceivedLoadDelivery,
    IntakeDecision,
    Batch,
    BatchScreeningEvent,
    BatchQualityReport,
    ReceivedPurchaseOrder,
    ThroughputReport,
    MainModel,
]


# ---------------------------------------------------------------------------
# authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/batches",
        "/screenings",
        "/quality_reports",
        "/deliveries",
        "/intake_decisions",
        "/purchase_orders",
        "/throughput_reports",
    ],
    "advance": [
        "/deliveries",
        "/purchase_orders",
    ],
    "protected": [
        "/current_time",
        "/reference_data",
        "/deliveries/*/delivery_id",
        "/deliveries/*/version",
        "/deliveries/*/supersedes_version",
        "/purchase_orders/*/purchase_order_id",
        "/purchase_orders/*/version",
        "/purchase_orders/*/supersedes_version",
    ],
    "collections": {
        "/reference_data": {"key": "reference_id"},
        "/batches": {"key": "batch_id"},
        "/screenings": {"key": "screening_id"},
        "/deliveries": {"key": "row_key"},
        "/intake_decisions": {"key": "row_key"},
        "/quality_reports": {"key": "row_key"},
        "/purchase_orders": {"key": "row_key"},
        "/throughput_reports": {"key": "row_key"},
    },
}


def _check_version_chain(
    rows: Dict[str, dict], id_field: str, key_field: str, label: str
) -> None:
    grouped: Dict[str, List[dict]] = {}
    for key, row in rows.items():
        if row.get(key_field) != key:
            raise ValueError(
                f"{label} row {key}: {key_field} must equal the row key, got {row.get(key_field)}"
            )
        grouped.setdefault(row.get(id_field), []).append(row)
    for business_id in sorted(grouped):
        entries = sorted(grouped[business_id], key=lambda r: r.get("version") or 0)
        versions = [row.get("version") for row in entries]
        expected = list(range(1, (versions[-1] or 0) + 1)) if versions else []
        if versions != expected:
            raise ValueError(
                f"{label} {business_id}: versions {versions} are not consecutive from 1; "
                f"accepted versions are 1..n"
            )
        highest = versions[-1]
        for row in entries:
            if row["version"] == 1:
                if row.get("supersedes_version") is not None:
                    raise ValueError(
                        f"{label} {business_id} version 1: supersedes_version must be null, "
                        f"got {row.get('supersedes_version')}"
                    )
            elif row.get("supersedes_version") != row["version"] - 1:
                raise ValueError(
                    f"{label} {business_id} version {row['version']}: supersedes_version must be "
                    f"{row['version'] - 1}, got {row.get('supersedes_version')}"
                )
            should_be_current = row["version"] == highest
            if bool(row.get("is_current")) != should_be_current:
                raise ValueError(
                    f"{label} {business_id} version {row['version']}: is_current must be "
                    f"{should_be_current}"
                )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of the Brushy Creek console."""

    reference = after.get("reference_data") or {}
    for key, row in reference.items():
        if row.get("reference_id") != key:
            raise ValueError(
                f"reference row {key}: reference_id must equal the row key, got "
                f"{row.get('reference_id')}"
            )

    deliveries = after.get("deliveries") or {}
    decisions = after.get("intake_decisions") or {}
    batches = after.get("batches") or {}
    screenings = after.get("screenings") or {}
    reports = after.get("quality_reports") or {}
    orders = after.get("purchase_orders") or {}
    throughput = after.get("throughput_reports") or {}

    _check_version_chain(deliveries, "delivery_id", "row_key", "load delivery")
    _check_version_chain(decisions, "intake_decision_id", "row_key", "intake decision")
    _check_version_chain(orders, "purchase_order_id", "row_key", "purchase order")
    _check_version_chain(throughput, "throughput_report_id", "row_key", "throughput report")

    for key, row in batches.items():
        if row.get("batch_id") != key:
            raise ValueError(f"batch row {key}: batch_id must equal the row key")
    for key, row in screenings.items():
        if row.get("screening_id") != key:
            raise ValueError(f"screening row {key}: screening_id must equal the row key")

    delivery_pairs = [
        (row.get("delivery_id"), row.get("version")) for row in deliveries.values()
    ]
    for key, row in decisions.items():
        pair = (row.get("delivery_id"), row.get("delivery_version"))
        if pair not in delivery_pairs:
            raise ValueError(
                f"intake decision {row.get('intake_decision_id')}: delivery_version "
                f"{row.get('delivery_version')} of delivery_id {row.get('delivery_id')} was never "
                f"received; cite a received (delivery_id, version) pair"
            )
        if row.get("outcome") == "REJECTED":
            if row.get("batch_id") is not None:
                raise ValueError(
                    f"intake decision {row.get('intake_decision_id')}: batch_id must be null when "
                    f"outcome is REJECTED"
                )
        elif row.get("batch_id") not in batches:
            raise ValueError(
                f"intake decision {row.get('intake_decision_id')}: batch_id "
                f"{row.get('batch_id')} does not exist; ACCEPTED and DOWNGRADED decisions must name "
                f"an existing batch"
            )

    for key, row in screenings.items():
        if row.get("batch_id") not in batches:
            raise ValueError(
                f"screening {row.get('screening_id')}: batch_id {row.get('batch_id')} does not "
                f"exist; create the batch first"
            )
    for key, row in batches.items():
        current_id = row.get("current_screening_id")
        if current_id is not None:
            event = screenings.get(current_id)
            if event is None or event.get("batch_id") != key:
                raise ValueError(
                    f"batch {key}: current_screening_id {current_id} is not a screening event of "
                    f"this batch"
                )
        if row.get("status") == "SCREENED" and row.get("volume_cu_yd") is None:
            raise ValueError(
                f"batch {key}: a SCREENED batch requires screened_on and volume_cu_yd"
            )

    exported_by_batch: Dict[str, List[dict]] = {}
    drafts_by_batch: Dict[str, List[dict]] = {}
    for key, row in reports.items():
        if row.get("batch_id") not in batches:
            raise ValueError(
                f"quality report {key}: batch_id {row.get('batch_id')} does not exist"
            )
        if row.get("status") == "DRAFT":
            if row.get("version") is not None:
                raise ValueError(f"quality report draft {key}: version must be null for a draft")
            drafts_by_batch.setdefault(row.get("batch_id"), []).append(row)
        else:
            if row.get("version") is None:
                raise ValueError(
                    f"quality report {key}: an EXPORTED report requires an integer version"
                )
            exported_by_batch.setdefault(row.get("batch_id"), []).append(row)
    for batch_id in sorted(drafts_by_batch):
        if len(drafts_by_batch[batch_id]) > 1:
            raise ValueError(
                f"quality report batch {batch_id}: at most one unsent DRAFT may exist per batch, "
                f"found {len(drafts_by_batch[batch_id])}"
            )
    for batch_id in sorted(exported_by_batch):
        rows = sorted(exported_by_batch[batch_id], key=lambda r: r["version"])
        versions = [row["version"] for row in rows]
        if versions != list(range(1, versions[-1] + 1)):
            raise ValueError(
                f"quality report batch {batch_id}: exported versions {versions} are not "
                f"consecutive from 1"
            )
        for row in rows:
            expected = None if row["version"] == 1 else row["version"] - 1
            if row.get("supersedes_version") != expected:
                raise ValueError(
                    f"quality report batch {batch_id} version {row['version']}: "
                    f"supersedes_version must be {expected}, got {row.get('supersedes_version')}"
                )

    for key, row in throughput.items():
        period_start = row.get("period_start") or ""
        expected_id = f"TH-{FACILITY_ID}-{period_start[:7]}"
        if row.get("throughput_report_id") != expected_id:
            raise ValueError(
                f"throughput report {key}: throughput_report_id must be {expected_id} for "
                f"period_start {period_start}"
            )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class BrushyCreekCompost:
    """Operations-manager console for Brushy Creek Compost Facility FAC-BCC-01."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            return datetime(2026, 7, 20, 14, 0, tzinfo=timezone.utc)
        return parsed

    def _state(self) -> dict:
        return self.config.model_dump()

    def _install(self, state: dict) -> Optional[dict]:
        try:
            self.config = MainModel(**state)
        except ValidationError:
            return _err(
                "VALIDATION_ERROR",
                "the resulting state failed validation; no write occurred",
            )
        return None

    @staticmethod
    def _page_error(page: object, page_size: object) -> Optional[dict]:
        if not _is_int(page) or page < 1:
            return _bad("page", "page must be an integer greater than or equal to 1")
        if not _is_int(page_size) or page_size < 1 or page_size > 100:
            return _bad("page_size", "page_size must be an integer between 1 and 100")
        return None

    @staticmethod
    def _page(items: List[dict], page: int, page_size: int) -> List[dict]:
        start = (page - 1) * page_size
        return items[start : start + page_size]

    def _spec_row(self, state: dict) -> Optional[dict]:
        for row in state["reference_data"].values():
            if row["reference_type"] == "PRODUCT_SPEC":
                return row
        return None

    def _current_delivery_version(self, state: dict, delivery_id: str) -> Optional[int]:
        versions = [
            row["version"]
            for row in state["deliveries"].values()
            if row["delivery_id"] == delivery_id
        ]
        return max(versions) if versions else None

    def _decision_effective(self, state: dict, row: dict) -> bool:
        if not row["is_current"]:
            return False
        return self._current_delivery_version(state, row["delivery_id"]) == row["delivery_version"]

    def _current_report(self, state: dict, batch_id: str) -> Optional[dict]:
        candidates = [
            row
            for row in state["quality_reports"].values()
            if row["batch_id"] == batch_id and row["status"] == "EXPORTED"
        ]
        if not candidates:
            return None
        return max(candidates, key=lambda r: r["version"])

    def _current_orders(self, state: dict) -> List[dict]:
        best: Dict[str, dict] = {}
        for row in state["purchase_orders"].values():
            existing = best.get(row["purchase_order_id"])
            if existing is None or row["version"] > existing["version"]:
                best[row["purchase_order_id"]] = row
        return [best[key] for key in sorted(best)]

    def _next_intake_decision_id(self, state: dict) -> str:
        year = _local_date(self._now()).year
        prefix = f"ID-{year}-"
        highest = 0
        taken: List[str] = []
        for row in state["intake_decisions"].values():
            taken.append(row["intake_decision_id"])
            existing_id = row["intake_decision_id"]
            if existing_id.startswith(prefix):
                tail = existing_id[len(prefix) :]
                if tail.isdigit():
                    highest = max(highest, int(tail))
        counter = highest + 1
        while f"{prefix}{counter:04d}" in taken:
            counter += 1
        return f"{prefix}{counter:04d}"

    def _next_screening_id(self, state: dict, batch_id: str) -> str:
        stem = batch_id[2:] if batch_id.startswith("B-") else batch_id
        prefix = f"BS-{stem}-"
        highest = 0
        taken: List[str] = []
        for row in state["screenings"].values():
            taken.append(row["screening_id"])
            if row["screening_id"].startswith(prefix):
                tail = row["screening_id"][len(prefix) :]
                if tail.isdigit():
                    highest = max(highest, int(tail))
        counter = highest + 1
        while f"{prefix}{counter:02d}" in taken:
            counter += 1
        return f"{prefix}{counter:02d}"

    def _batch_assignment_error(self, state: dict, batch_id: str, outcome: str) -> Optional[dict]:
        batch = state["batches"].get(batch_id)
        if batch is None:
            return _err(
                "BATCH_NOT_FOUND",
                "batch_id does not exist; open a windrow with create_batch first",
                "batch_id",
            )
        if batch["status"] != "OPEN":
            return _err(
                "BATCH_CLOSED",
                "batch_id is already screened and no longer accepts intake; assign an OPEN batch",
                "batch_id",
            )
        required = "SPEC_PRODUCT" if outcome == "ACCEPTED" else "OVERS_PROCESS_ONLY"
        if batch["eligibility_class"] != required:
            return _err(
                "BATCH_CLASS_MISMATCH",
                f"{outcome} loads require an OPEN {required} batch",
                "batch_id",
            )
        return None

    def _outcome_triggers(
        self,
        net_weight_lb: int,
        intake_weight_lb: int,
        contamination_pct: float,
        prohibited_recovered: bool,
        prohibited_separable: Optional[bool],
        capacity_exceeded: bool,
    ) -> Dict[str, List[str]]:
        reject: List[str] = []
        downgrade: List[str] = []
        if net_weight_lb > 0:
            difference = abs(_dec(intake_weight_lb) - _dec(net_weight_lb)) / _dec(net_weight_lb) * 100
        else:
            difference = Decimal(0) if intake_weight_lb == 0 else Decimal(100)
        if difference > WEIGHT_TOLERANCE_PCT:
            reject.append("WEIGHT_OUT_OF_TOLERANCE")
        if capacity_exceeded:
            reject.append("OVER_CAPACITY")
        contamination = _dec(contamination_pct)
        if contamination >= REJECT_CONTAMINATION_MIN_PCT:
            reject.append("CONTAMINATION_OVER_LIMIT")
        if prohibited_recovered:
            if prohibited_separable:
                downgrade.append("PROHIBITED_MATERIAL")
            else:
                reject.append("PROHIBITED_MATERIAL")
        if ACCEPT_CONTAMINATION_MAX_PCT < contamination < REJECT_CONTAMINATION_MIN_PCT:
            downgrade.append("CONTAMINATION_OVER_LIMIT")
        reject.sort(key=lambda code: REASON_ORDER[code])
        downgrade.sort(key=lambda code: REASON_ORDER[code])
        return {"reject": reject, "downgrade": downgrade}

    def _period_bounds(self, state: dict, period_start: object, period_end: object):
        start = _parse_date(period_start)
        end = _parse_date(period_end)
        if start is None or end is None:
            return None
        for row in state["reference_data"].values():
            if row["reference_type"] != "PROGRAM_PERIOD":
                continue
            details = row["details"]
            if details.get("period_start") == start.isoformat() and details.get(
                "period_end"
            ) == end.isoformat():
                return (start, end)
        return None

    def _throughput_totals(self, state: dict, period_start: date, period_end: date) -> dict:
        intake = 0
        rejected = 0
        for row in state["intake_decisions"].values():
            if not self._decision_effective(state, row):
                continue
            decided = _parse_instant(row["decided_at"])
            if decided is None:
                continue
            if not (period_start <= _local_date(decided) <= period_end):
                continue
            if row["outcome"] in ("ACCEPTED", "DOWNGRADED"):
                intake += row["intake_weight_lb"]
            elif row["outcome"] == "REJECTED":
                rejected += row["intake_weight_lb"]
        best: Dict[str, dict] = {}
        for row in state["screenings"].values():
            screened = _parse_date(row["screened_on"])
            if screened is None or not (period_start <= screened <= period_end):
                continue
            recorded = _parse_instant(row["recorded_at"]) or datetime(1970, 1, 1, tzinfo=timezone.utc)
            current_best = best.get(row["batch_id"])
            if current_best is None:
                best[row["batch_id"]] = row
                continue
            best_date = _parse_date(current_best["screened_on"]) or date.min
            best_recorded = _parse_instant(current_best["recorded_at"]) or datetime(
                1970, 1, 1, tzinfo=timezone.utc
            )
            if (screened, recorded) > (best_date, best_recorded):
                best[row["batch_id"]] = row
        volume = Decimal(0)
        for batch_id in sorted(best):
            volume += _dec(best[batch_id]["volume_cu_yd"])
        return {
            "intake_weight_lb": intake,
            "rejected_weight_lb": rejected,
            "product_volume_cu_yd": _round_volume(volume),
            "batch_count": len(best),
        }

    @staticmethod
    def _delivery_view(row: dict) -> dict:
        view = {key: row[key] for key in DELIVERY_WIRE_KEYS}
        view["received_at"] = row["received_at"]
        view["is_current"] = row["is_current"]
        return view

    @staticmethod
    def _decision_view(state: dict, row: dict) -> dict:
        view = {key: row[key] for key in DECISION_WIRE_KEYS}
        view["prohibited_material_recovered"] = row["prohibited_material_recovered"]
        view["prohibited_material_separable"] = row["prohibited_material_separable"]
        view["capacity_exceeded"] = row["capacity_exceeded"]
        view["exported_at"] = row["exported_at"]
        view["is_current"] = row["is_current"]
        versions = [
            other["version"]
            for other in state["deliveries"].values()
            if other["delivery_id"] == row["delivery_id"]
        ]
        viewed_current = (max(versions) if versions else None) == row["delivery_version"]
        view["is_effective"] = bool(row["is_current"] and viewed_current)
        return view

    @staticmethod
    def _quality_view(row: dict) -> dict:
        return {
            "batch_id": row["batch_id"],
            "version": row["version"],
            "supersedes_version": row["supersedes_version"],
            "status": row["status"],
            "facility_id": row["facility_id"],
            "spec_id": row["spec_id"],
            "screening_event_id": row["screening_event_id"],
            "screened_on": row["screened_on"],
            "volume_cu_yd": row["volume_cu_yd"],
            "maturity_index": row["maturity_index"],
            "inert_pct": row["inert_pct"],
            "fecal_coliform_mpn_per_g": row["fecal_coliform_mpn_per_g"],
            "salmonella_present": row["salmonella_present"],
            "report_result": row["report_result"],
            "nonconformance_code": row["nonconformance_code"],
            "exported_at": row["exported_at"],
        }

    @staticmethod
    def _order_view(row: dict, include_meta: bool = True) -> dict:
        view = {key: row[key] for key in PO_WIRE_KEYS}
        if include_meta:
            view["received_at"] = row["received_at"]
            view["is_current"] = row["is_current"]
        return view

    @staticmethod
    def _throughput_view(row: dict) -> dict:
        view = {key: row[key] for key in THROUGHPUT_WIRE_KEYS}
        view["exported_at"] = row["exported_at"]
        view["is_current"] = row["is_current"]
        return view

    @staticmethod
    def _batch_view(row: dict) -> dict:
        return {
            "batch_id": row["batch_id"],
            "facility_id": row["facility_id"],
            "opened_on": row["opened_on"],
            "eligibility_class": row["eligibility_class"],
            "status": row["status"],
            "screened_on": row["screened_on"],
            "volume_cu_yd": row["volume_cu_yd"],
            "current_screening_id": row["current_screening_id"],
        }

    @staticmethod
    def _screening_view(row: dict) -> dict:
        return {
            "screening_id": row["screening_id"],
            "batch_id": row["batch_id"],
            "screened_on": row["screened_on"],
            "volume_cu_yd": row["volume_cu_yd"],
            "maturity_index": row["maturity_index"],
            "inert_pct": row["inert_pct"],
            "fecal_coliform_mpn_per_g": row["fecal_coliform_mpn_per_g"],
            "salmonella_present": row["salmonella_present"],
            "supersedes_screening_id": row["supersedes_screening_id"],
            "recorded_at": row["recorded_at"],
            "is_current": row["is_current"],
        }

    # -- intake chain -------------------------------------------------------

    @tool
    def import_load_delivery(
        self,
        delivery_id: str,
        version: int,
        supersedes_version: Optional[int],
        collection_request_id: str,
        service_confirmation_id: str,
        participant_id: str,
        site_id: str,
        facility_id: str,
        truck_id: str,
        scale_ticket_no: str,
        arrived_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        net_weight_lb: int,
        container_count: int,
        hauler_contamination_pct: float,
    ) -> dict:
        """Receive one ReedyRiver Hauling load-delivery version verbatim for intake processing.

        Every version is stored unchanged and the highest version becomes current. A load whose
        facility_id is not FAC-BCC-01 is still stored but cannot be decided here.

        Args:
            delivery_id: Hauler delivery business ID, e.g. LDL-2026-0217.
            version: Delivery version; the first received version is 1, each correction is the next integer.
            supersedes_version: Null at version 1, otherwise the immediately preceding version.
            collection_request_id: Store collection request business ID carried on the wire.
            service_confirmation_id: Hauler service confirmation business ID carried on the wire.
            participant_id: Program participant ID carried on the wire.
            site_id: Generator site ID carried on the wire.
            facility_id: Destination facility ID; only FAC-BCC-01 loads are decidable.
            truck_id: Hauler truck identifier.
            scale_ticket_no: Hauler scale-ticket number.
            arrived_at: Timezone-aware arrival instant.
            net_weight_lb: Hauler truck-scale whole pounds net of tare; a claim, not the governing weight.
            container_count: Number of containers collected.
            hauler_contamination_pct: Hauler visual contamination estimate, 0.0-100.0.

        Returns:
            The stored delivery wire record. Refuses an exact duplicate, a same-version conflict or a
            broken version chain with an error envelope and no write.
        """
        strings = {
            "delivery_id": delivery_id,
            "collection_request_id": collection_request_id,
            "service_confirmation_id": service_confirmation_id,
            "participant_id": participant_id,
            "site_id": site_id,
            "facility_id": facility_id,
            "truck_id": truck_id,
            "scale_ticket_no": scale_ticket_no,
        }
        for name, value in strings.items():
            if not isinstance(value, str) or value == "":
                return _bad(name, f"{name} must be a non-empty string")
        if not _is_int(version) or version < 1:
            return _bad("version", "version must be an integer greater than or equal to 1")
        if supersedes_version is not None and (not _is_int(supersedes_version) or supersedes_version < 1):
            return _bad(
                "supersedes_version", "supersedes_version must be null or a positive integer"
            )
        if not _is_int(net_weight_lb) or net_weight_lb < 0:
            return _bad("net_weight_lb", "net_weight_lb must be a non-negative integer pound value")
        if not _is_int(container_count) or container_count < 0:
            return _bad("container_count", "container_count must be a non-negative integer")
        if not _is_number(hauler_contamination_pct) or not (0 <= hauler_contamination_pct <= 100):
            return _bad(
                "hauler_contamination_pct",
                "hauler_contamination_pct must be a number between 0.0 and 100.0",
            )
        if _parse_instant(arrived_at) is None:
            return _bad("arrived_at", "arrived_at must be a timezone-aware ISO-8601 date-time")

        wire = {
            "delivery_id": delivery_id,
            "version": version,
            "supersedes_version": supersedes_version,
            "collection_request_id": collection_request_id,
            "service_confirmation_id": service_confirmation_id,
            "participant_id": participant_id,
            "site_id": site_id,
            "facility_id": facility_id,
            "truck_id": truck_id,
            "scale_ticket_no": scale_ticket_no,
            "arrived_at": arrived_at,
            "net_weight_lb": net_weight_lb,
            "container_count": container_count,
            "hauler_contamination_pct": float(hauler_contamination_pct),
        }

        state = self._state()
        existing = sorted(
            [row for row in state["deliveries"].values() if row["delivery_id"] == delivery_id],
            key=lambda row: row["version"],
        )
        if existing:
            same = [row for row in existing if row["version"] == version]
            if same:
                prior = same[0]
                if all(prior[key] == wire[key] for key in DELIVERY_WIRE_KEYS):
                    return _err(
                        "DUPLICATE_IMPORT",
                        "delivery_id and version were already received; no write occurred",
                        "version",
                    )
                return _err(
                    "VERSION_CONFLICT",
                    "this version was already received with different values; a correction must use "
                    "the next version",
                    "version",
                )
            latest = existing[-1]["version"]
            if version != latest + 1:
                return _err(
                    "VERSION_CONFLICT",
                    f"version must be {latest + 1}, the next version after the current version "
                    f"{latest}",
                    "version",
                )
            if supersedes_version != latest:
                return _err(
                    "VERSION_CONFLICT",
                    f"supersedes_version must equal the current version {latest}",
                    "supersedes_version",
                )
        else:
            if version != 1:
                return _err(
                    "VERSION_CONFLICT",
                    "the first received version of an unknown delivery_id must be 1",
                    "version",
                )
            if supersedes_version is not None:
                return _err(
                    "VERSION_CONFLICT",
                    "supersedes_version must be null at version 1",
                    "supersedes_version",
                )

        for key, row in state["deliveries"].items():
            if row["delivery_id"] == delivery_id:
                row["is_current"] = False
        row_key = f"{delivery_id}#v{version}"
        try:
            record = ReceivedLoadDelivery(
                row_key=row_key,
                received_at=self.config.current_time,
                is_current=True,
                **wire,
            )
        except ValidationError:
            return _bad("delivery_id", "the delivery payload is not a valid load-delivery record")
        state["deliveries"][row_key] = record.model_dump()
        failure = self._install(state)
        if failure:
            return failure
        return {key: record.model_dump()[key] for key in DELIVERY_WIRE_KEYS}

    @tool
    def list_load_deliveries(
        self,
        delivery_id: Optional[str] = None,
        version: Optional[int] = None,
        collection_request_id: Optional[str] = None,
        current_only: Optional[bool] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Read received load-delivery versions with every wire value and currentness.

        Args:
            delivery_id: Optional delivery business ID filter.
            version: Optional exact version filter.
            collection_request_id: Optional store collection request ID filter.
            current_only: When true, return only the highest received version per delivery_id; default false.
            page: One-based page number; default 1.
            page_size: Rows per page, 1-100; default 20.

        Returns:
            An object with items (wire fields plus received_at and is_current), page, page_size and total;
            use delivery_id plus version from an item to export an intake decision.
        """
        failure = self._page_error(page, page_size)
        if failure:
            return failure
        if version is not None and (not _is_int(version) or version < 1):
            return _bad("version", "version must be a positive integer")
        if current_only is not None and not isinstance(current_only, bool):
            return _bad("current_only", "current_only must be a boolean")
        rows = sorted(
            self.config.deliveries.values(), key=lambda row: (row.delivery_id, row.version)
        )
        items: List[dict] = []
        for row in rows:
            data = row.model_dump()
            if delivery_id is not None and data["delivery_id"] != delivery_id:
                continue
            if version is not None and data["version"] != version:
                continue
            if (
                collection_request_id is not None
                and data["collection_request_id"] != collection_request_id
            ):
                continue
            if current_only and not data["is_current"]:
                continue
            items.append(self._delivery_view(data))
        return {
            "items": self._page(items, page, page_size),
            "page": page,
            "page_size": page_size,
            "total": len(items),
        }

    @tool
    def export_intake_decision(
        self,
        delivery_id: str,
        delivery_version: int,
        decided_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        intake_weight_lb: int,
        contamination_pct: float,
        outcome: Literal["ACCEPTED", "DOWNGRADED", "REJECTED"],
        reason_code: Optional[
            Literal[
                "CONTAMINATION_OVER_LIMIT",
                "PROHIBITED_MATERIAL",
                "OVER_CAPACITY",
                "WEIGHT_OUT_OF_TOLERANCE",
            ]
        ],
        batch_id: Optional[str],
        prohibited_material_recovered: bool = False,
        prohibited_material_separable: Optional[bool] = None,
        capacity_exceeded: bool = False,
        intake_decision_id: Optional[str] = None,
    ) -> dict:
        """Export a versioned intake decision on a received load delivery to ReedyRiver Hauling.

        The facility platform weight governs intake and the facility contamination measurement
        governs the outcome. Local policy: ACCEPTED needs contamination_pct at or below 2.0, no
        recovered prohibited material and a platform weight within 5.0% of the hauler figure;
        DOWNGRADED needs contamination between 2.0 and 8.0 or separable prohibited material and an
        OPEN OVERS_PROCESS_ONLY batch; REJECTED needs contamination at or above 8.0, non-separable
        prohibited material, capacity_exceeded or a weight difference over 5.0%.

        Args:
            delivery_id: Received delivery business ID.
            delivery_version: The exact current received delivery version acted on.
            decided_at: Timezone-aware decision instant, at or after the delivery arrival and not after current_time.
            intake_weight_lb: Facility platform-scale whole pounds net of tare.
            contamination_pct: Governing facility contamination measurement, 0.0-100.0.
            outcome: ACCEPTED, DOWNGRADED or REJECTED.
            reason_code: Null for ACCEPTED; otherwise the operating trigger code.
            batch_id: Batch for ACCEPTED (OPEN SPEC_PRODUCT) or DOWNGRADED (OPEN OVERS_PROCESS_ONLY); null for REJECTED.
            prohibited_material_recovered: Whether prohibited material was recovered on the tipping floor; default false.
            prohibited_material_separable: Whether recovered prohibited material could be separated; required when recovery is true and null otherwise.
            capacity_exceeded: Whether the permitted on-site material cap would be exceeded; default false.
            intake_decision_id: Omit to create a new decision; pass an existing ID to export the next version.

        Returns:
            The intake-decision wire object with intake_decision_id and version. Use version with the
            hauler edge; list_intake_decisions shows is_current and is_effective.
        """
        if not isinstance(delivery_id, str) or delivery_id == "":
            return _bad("delivery_id", "delivery_id must be a non-empty string")
        if intake_decision_id is not None and (
            not isinstance(intake_decision_id, str) or intake_decision_id == ""
        ):
            return _bad("intake_decision_id", "intake_decision_id must be null or a non-empty string")
        if not _is_int(delivery_version) or delivery_version < 1:
            return _bad("delivery_version", "delivery_version must be a positive integer")
        if _parse_instant(decided_at) is None:
            return _bad("decided_at", "decided_at must be a timezone-aware ISO-8601 date-time")
        if not _is_int(intake_weight_lb) or intake_weight_lb < 0:
            return _bad("intake_weight_lb", "intake_weight_lb must be a non-negative integer pound value")
        if not _is_number(contamination_pct) or not (0 <= contamination_pct <= 100):
            return _bad(
                "contamination_pct", "contamination_pct must be a number between 0.0 and 100.0"
            )
        if outcome not in OUTCOMES:
            return _bad("outcome", "outcome must be ACCEPTED, DOWNGRADED or REJECTED")
        if reason_code is not None and reason_code not in REASON_CODES:
            return _bad("reason_code", "reason_code is not a supported intake reason code")
        if batch_id is not None and (not isinstance(batch_id, str) or batch_id == ""):
            return _bad("batch_id", "batch_id must be null or a non-empty string")
        if not isinstance(prohibited_material_recovered, bool):
            return _bad(
                "prohibited_material_recovered", "prohibited_material_recovered must be a boolean"
            )
        if not isinstance(capacity_exceeded, bool):
            return _bad("capacity_exceeded", "capacity_exceeded must be a boolean")
        if prohibited_material_recovered:
            if not isinstance(prohibited_material_separable, bool):
                return _bad(
                    "prohibited_material_separable",
                    "prohibited_material_separable must be a boolean when prohibited material was recovered",
                )
        elif prohibited_material_separable is not None:
            return _bad(
                "prohibited_material_separable",
                "prohibited_material_separable must be null when prohibited material was not recovered",
            )

        state = self._state()
        delivery = None
        for row in state["deliveries"].values():
            if row["delivery_id"] == delivery_id and row["version"] == delivery_version:
                delivery = row
                break
        if delivery is None:
            return _err(
                "DELIVERY_NOT_FOUND",
                f"delivery_id {delivery_id} version {delivery_version} was never received; import it "
                f"first",
                "delivery_version",
            )
        current_delivery_version = self._current_delivery_version(state, delivery_id)
        if current_delivery_version != delivery_version:
            return _err(
                "VALIDATION_ERROR",
                f"delivery_version is not the current received version for delivery_id; the current "
                f"version is {current_delivery_version}",
                "delivery_version",
            )
        if delivery["facility_id"] != FACILITY_ID:
            return _err(
                "FACILITY_MISMATCH",
                f"delivery_id {delivery_id} names facility {delivery['facility_id']}; only "
                f"{FACILITY_ID} loads are decided here",
                "delivery_id",
            )

        counterparties = [
            row for row in state["reference_data"].values() if row["reference_type"] == "COUNTERPARTY"
        ]
        participant_known = any(
            row["reference_id"] == delivery["participant_id"]
            or row["details"].get("participant_id") == delivery["participant_id"]
            for row in counterparties
        )
        if not participant_known:
            return _err(
                "UNKNOWN_PARTICIPANT",
                f"participant_id {delivery['participant_id']} has no reference row at this facility",
                "delivery_id",
            )
        site_known = any(
            row["reference_id"] == delivery["site_id"]
            or row["details"].get("site_id") == delivery["site_id"]
            for row in counterparties
        )
        if not site_known:
            return _err(
                "UNKNOWN_SITE",
                f"site_id {delivery['site_id']} has no reference row at this facility",
                "delivery_id",
            )

        decided = _parse_instant(decided_at)
        arrived = _parse_instant(delivery["arrived_at"])
        if arrived is None:
            return _err(
                "VALIDATION_ERROR",
                "the received delivery has no readable arrived_at instant",
                "decided_at",
            )
        if decided < arrived:
            return _bad(
                "decided_at",
                f"decided_at must be at or after the delivery arrived_at {delivery['arrived_at']}",
            )
        if decided > self._now():
            return _bad("decided_at", "decided_at must not be after current_time")

        triggers = self._outcome_triggers(
            delivery["net_weight_lb"],
            intake_weight_lb,
            contamination_pct,
            prohibited_material_recovered,
            prohibited_material_separable,
            capacity_exceeded,
        )
        reject_codes = triggers["reject"]
        downgrade_codes = triggers["downgrade"]

        if outcome == "ACCEPTED":
            if reason_code is not None:
                return _bad("reason_code", "reason_code must be null when outcome is ACCEPTED")
            if reject_codes or downgrade_codes:
                fired = reject_codes or downgrade_codes
                return _err(
                    "OUTCOME_NOT_ALLOWED",
                    f"outcome ACCEPTED is not allowed: facility policy triggers {fired}",
                    "outcome",
                )
            if batch_id is None:
                return _bad("batch_id", "batch_id is required when outcome is ACCEPTED")
        elif outcome == "DOWNGRADED":
            if reason_code is None:
                return _bad("reason_code", "reason_code is required when outcome is DOWNGRADED")
            if reject_codes:
                return _err(
                    "OUTCOME_NOT_ALLOWED",
                    f"outcome DOWNGRADED is not allowed: facility policy triggers {reject_codes} "
                    f"which require REJECTED",
                    "outcome",
                )
            if not downgrade_codes:
                return _err(
                    "OUTCOME_NOT_ALLOWED",
                    "outcome DOWNGRADED is not allowed: no downgrade trigger fired (contamination "
                    "above 2.0 and below 8.0 or separable prohibited material)",
                    "outcome",
                )
            if reason_code not in downgrade_codes:
                return _bad(
                    "reason_code",
                    f"reason_code must be one of {downgrade_codes} for this DOWNGRADED load",
                )
            if batch_id is None:
                return _bad("batch_id", "batch_id is required when outcome is DOWNGRADED")
        else:
            if batch_id is not None:
                return _bad("batch_id", "batch_id must be null when outcome is REJECTED")
            if reason_code is None:
                return _bad("reason_code", "reason_code is required when outcome is REJECTED")
            if not reject_codes:
                return _err(
                    "OUTCOME_NOT_ALLOWED",
                    "outcome REJECTED is not allowed: no rejection trigger fired (contamination at "
                    "or above 8.0, non-separable prohibited material, capacity exceeded or weight "
                    "difference over 5.0%)",
                    "outcome",
                )
            if reason_code not in reject_codes:
                return _bad(
                    "reason_code", f"reason_code must be one of {reject_codes} for this REJECTED load"
                )

        if intake_decision_id is None:
            decision_row_key = None
            version = 1
            prior = None
            new_id = self._next_intake_decision_id(state)
        else:
            versions = [
                row
                for row in state["intake_decisions"].values()
                if row["intake_decision_id"] == intake_decision_id
            ]
            if not versions:
                return _err(
                    "DECISION_NOT_FOUND",
                    f"intake_decision_id {intake_decision_id} does not exist; omit it to create a new "
                    f"decision",
                    "intake_decision_id",
                )
            prior = max(versions, key=lambda row: row["version"])
            new_id = intake_decision_id
            version = prior["version"] + 1
            decision_row_key = f"{new_id}#v{version}"
            if prior["delivery_id"] != delivery_id:
                return _bad(
                    "delivery_id", "delivery_id cannot change within a correction"
                )
            if delivery_version < prior["delivery_version"]:
                return _bad(
                    "delivery_version",
                    f"delivery_version may only move to a later received version; the corrected "
                    f"decision cited version {prior['delivery_version']}",
                )
            if outcome == "REJECTED":
                if batch_id is not None:
                    return _bad("batch_id", "batch_id must be null when outcome is REJECTED")
            else:
                if batch_id is None:
                    return _bad(
                        "batch_id", "batch_id is required when outcome is ACCEPTED or DOWNGRADED"
                    )
                if prior["outcome"] == "REJECTED":
                    failure = self._batch_assignment_error(state, batch_id, outcome)
                    if failure:
                        return failure
                elif batch_id != prior["batch_id"]:
                    return _err(
                        "BATCH_CHANGE_NOT_ALLOWED",
                        "batch_id cannot change within a correction; only a change to or from "
                        "REJECTED clears or sets the batch",
                        "batch_id",
                    )
            unchanged = (
                prior["delivery_id"] == delivery_id
                and prior["delivery_version"] == delivery_version
                and prior["decided_at"] == decided_at
                and prior["intake_weight_lb"] == intake_weight_lb
                and prior["contamination_pct"] == float(contamination_pct)
                and prior["outcome"] == outcome
                and prior["reason_code"] == reason_code
                and prior["batch_id"] == batch_id
                and prior["prohibited_material_recovered"] == prohibited_material_recovered
                and prior["prohibited_material_separable"] == prohibited_material_separable
                and prior["capacity_exceeded"] == capacity_exceeded
            )
            if unchanged:
                return _err(
                    "NO_CHANGE",
                    "the correction does not change any value; no new version was exported",
                    "intake_decision_id",
                )

        if outcome != "REJECTED" and (prior is None or prior["outcome"] == "REJECTED"):
            failure = self._batch_assignment_error(state, batch_id or "", outcome)
            if failure:
                return failure

        if prior is not None:
            for row in state["intake_decisions"].values():
                if row["intake_decision_id"] == intake_decision_id:
                    row["is_current"] = False

        wire = {
            "intake_decision_id": new_id,
            "version": version,
            "supersedes_version": None if prior is None else prior["version"],
            "delivery_id": delivery_id,
            "delivery_version": delivery_version,
            "facility_id": FACILITY_ID,
            "decided_at": decided_at,
            "intake_weight_lb": intake_weight_lb,
            "contamination_pct": float(contamination_pct),
            "outcome": outcome,
            "reason_code": reason_code,
            "batch_id": batch_id,
        }
        record = IntakeDecision(
            row_key=decision_row_key or f"{new_id}#v1",
            prohibited_material_recovered=prohibited_material_recovered,
            prohibited_material_separable=prohibited_material_separable,
            capacity_exceeded=capacity_exceeded,
            exported_at=self.config.current_time,
            is_current=True,
            **wire,
        )
        state["intake_decisions"][record.row_key] = record.model_dump()
        failure = self._install(state)
        if failure:
            return failure
        dumped = record.model_dump()
        return {key: dumped[key] for key in DECISION_WIRE_KEYS}

    @tool
    def list_intake_decisions(
        self,
        intake_decision_id: Optional[str] = None,
        delivery_id: Optional[str] = None,
        current_only: Optional[bool] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Read every intake-decision version with wire values, evidence, currentness and effectiveness.

        Args:
            intake_decision_id: Optional decision business ID filter.
            delivery_id: Optional received delivery ID filter.
            current_only: When true, return only the highest version per intake_decision_id; default false.
            page: One-based page number; default 1.
            page_size: Rows per page, 1-100; default 20.

        Returns:
            An object with items (wire fields plus prohibited-material evidence, capacity_exceeded,
            exported_at, is_current and is_effective), page, page_size and total.
        """
        failure = self._page_error(page, page_size)
        if failure:
            return failure
        if current_only is not None and not isinstance(current_only, bool):
            return _bad("current_only", "current_only must be a boolean")
        state = self.config.model_dump()
        rows = sorted(
            state["intake_decisions"].values(),
            key=lambda row: (row["intake_decision_id"], row["version"]),
        )
        items: List[dict] = []
        for row in rows:
            if intake_decision_id is not None and row["intake_decision_id"] != intake_decision_id:
                continue
            if delivery_id is not None and row["delivery_id"] != delivery_id:
                continue
            if current_only and not row["is_current"]:
                continue
            items.append(self._decision_view(state, row))
        return {
            "items": self._page(items, page, page_size),
            "page": page,
            "page_size": page_size,
            "total": len(items),
        }

    # -- batches and screening ---------------------------------------------

    @tool
    def create_batch(
        self,
        batch_id: str,
        opened_on: Annotated[str, Field(json_schema_extra={"format": "date"})],
        eligibility_class: Literal["SPEC_PRODUCT", "OVERS_PROCESS_ONLY"],
    ) -> dict:
        """Open a windrow that can accept intake, with an immutable batch_id and eligibility class.

        Args:
            batch_id: New immutable facility batch business ID, unique at this facility.
            opened_on: America/New_York calendar date the windrow opens (YYYY-MM-DD), not after the current local date.
            eligibility_class: SPEC_PRODUCT to receive ACCEPTED loads or OVERS_PROCESS_ONLY for DOWNGRADED loads.

        Returns:
            The batch record with status OPEN and null screening fields. Use batch_id when exporting an
            intake decision or recording screening evidence.
        """
        if not isinstance(batch_id, str) or batch_id == "":
            return _bad("batch_id", "batch_id must be a non-empty string")
        opened = _parse_date(opened_on)
        if opened is None:
            return _bad("opened_on", "opened_on must be a calendar date in YYYY-MM-DD form")
        if eligibility_class not in ("SPEC_PRODUCT", "OVERS_PROCESS_ONLY"):
            return _bad(
                "eligibility_class", "eligibility_class must be SPEC_PRODUCT or OVERS_PROCESS_ONLY"
            )
        today = _local_date(self._now())
        if opened > today:
            return _bad(
                "opened_on",
                f"opened_on must not be after the current America/New_York date {today.isoformat()}",
            )
        state = self._state()
        if batch_id in state["batches"]:
            return _err("DUPLICATE_BATCH", "batch_id already exists", "batch_id")
        record = Batch(
            batch_id=batch_id, opened_on=opened_on, eligibility_class=eligibility_class
        )
        state["batches"][batch_id] = record.model_dump()
        failure = self._install(state)
        if failure:
            return failure
        return self._batch_view(record.model_dump())

    @tool
    def list_batches(
        self,
        batch_id: Optional[str] = None,
        status: Optional[Literal["OPEN", "SCREENED"]] = None,
        eligibility_class: Optional[Literal["SPEC_PRODUCT", "OVERS_PROCESS_ONLY"]] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Read facility batches with eligibility class, open or screened status and screening summary.

        Args:
            batch_id: Optional batch business ID filter.
            status: Optional OPEN or SCREENED filter.
            eligibility_class: Optional SPEC_PRODUCT or OVERS_PROCESS_ONLY filter.
            page: One-based page number; default 1.
            page_size: Rows per page, 1-100; default 20.

        Returns:
            An object with items (batch_id, facility_id, opened_on, eligibility_class, status,
            screened_on, volume_cu_yd, current_screening_id), page, page_size and total.
        """
        failure = self._page_error(page, page_size)
        if failure:
            return failure
        if status is not None and status not in ("OPEN", "SCREENED"):
            return _bad("status", "status must be OPEN or SCREENED")
        if eligibility_class is not None and eligibility_class not in (
            "SPEC_PRODUCT",
            "OVERS_PROCESS_ONLY",
        ):
            return _bad(
                "eligibility_class", "eligibility_class must be SPEC_PRODUCT or OVERS_PROCESS_ONLY"
            )
        items: List[dict] = []
        for row in sorted(self.config.batches.values(), key=lambda row: row.batch_id):
            data = row.model_dump()
            if batch_id is not None and data["batch_id"] != batch_id:
                continue
            if status is not None and data["status"] != status:
                continue
            if eligibility_class is not None and data["eligibility_class"] != eligibility_class:
                continue
            items.append(self._batch_view(data))
        return {
            "items": self._page(items, page, page_size),
            "page": page,
            "page_size": page_size,
            "total": len(items),
        }

    @tool
    def record_batch_screening(
        self,
        batch_id: str,
        screened_on: Annotated[str, Field(json_schema_extra={"format": "date"})],
        volume_cu_yd: float,
        maturity_index: float,
        inert_pct: float,
        fecal_coliform_mpn_per_g: int,
        salmonella_present: bool,
        supersedes_screening_id: Optional[str] = None,
    ) -> dict:
        """Record a screening and laboratory evidence event for a batch and close it to intake.

        A first event or a later re-test sample closes the batch; a same-date event that supersedes the
        batch's current event is a transcription correction and keeps screened_on.

        Args:
            batch_id: Existing batch receiving the evidence.
            screened_on: America/New_York calendar date of the screening or sampling event (YYYY-MM-DD).
            volume_cu_yd: Screened product volume in cubic yards to one decimal.
            maturity_index: BRS-SPEC-2026-02 maturity index, 0.00-1.00.
            inert_pct: Human-made foreign matter percentage, 0.0-100.0.
            fecal_coliform_mpn_per_g: Fecal coliform MPN/g dry-weight basis.
            salmonella_present: Salmonella presence result.
            supersedes_screening_id: The batch's current screening_id only when correcting a transcription on the same screened_on; omit for a first sample or later re-test.

        Returns:
            The screening record with screening_id, recorded_at and is_current true. Use screening_id to
            save a quality-report draft.
        """
        if not isinstance(batch_id, str) or batch_id == "":
            return _bad("batch_id", "batch_id must be a non-empty string")
        screened = _parse_date(screened_on)
        if screened is None:
            return _bad("screened_on", "screened_on must be a calendar date in YYYY-MM-DD form")
        if not _is_number(volume_cu_yd) or volume_cu_yd < 0:
            return _bad("volume_cu_yd", "volume_cu_yd must be a non-negative number of cubic yards")
        if not _is_number(maturity_index) or not (0 <= maturity_index <= 1):
            return _bad("maturity_index", "maturity_index must be a number between 0.00 and 1.00")
        if not _is_number(inert_pct) or not (0 <= inert_pct <= 100):
            return _bad("inert_pct", "inert_pct must be a number between 0.0 and 100.0")
        if not _is_int(fecal_coliform_mpn_per_g) or fecal_coliform_mpn_per_g < 0:
            return _bad(
                "fecal_coliform_mpn_per_g",
                "fecal_coliform_mpn_per_g must be a non-negative integer MPN/g value",
            )
        if not isinstance(salmonella_present, bool):
            return _bad("salmonella_present", "salmonella_present must be a boolean")
        if supersedes_screening_id is not None and (
            not isinstance(supersedes_screening_id, str) or supersedes_screening_id == ""
        ):
            return _bad(
                "supersedes_screening_id", "supersedes_screening_id must be null or a screening_id"
            )

        state = self._state()
        batch = state["batches"].get(batch_id)
        if batch is None:
            return _err("BATCH_NOT_FOUND", "batch_id does not exist", "batch_id")
        opened = _parse_date(batch["opened_on"])
        if opened is None or screened < opened:
            return _bad(
                "screened_on",
                f"screened_on must not be before the batch opened_on {batch['opened_on']}",
            )
        today = _local_date(self._now())
        if screened > today:
            return _bad(
                "screened_on",
                f"screened_on must not be after the current America/New_York date {today.isoformat()}",
            )

        current_event = None
        for row in state["screenings"].values():
            if row["batch_id"] == batch_id and row["is_current"]:
                current_event = row
                break

        if supersedes_screening_id is not None:
            prior = state["screenings"].get(supersedes_screening_id)
            if prior is None or prior["batch_id"] != batch_id:
                return _bad(
                    "supersedes_screening_id",
                    "supersedes_screening_id does not identify a screening event of batch_id",
                )
            if current_event is None or prior["screening_id"] != current_event["screening_id"]:
                return _err(
                    "STALE_SCREENING",
                    "supersedes_screening_id must be the batch's current screening event",
                    "supersedes_screening_id",
                )
            if _parse_date(prior["screened_on"]) != screened:
                return _bad(
                    "screened_on",
                    "a transcription correction must keep the same screened_on as the superseded event",
                )
        elif current_event is not None:
            current_date = _parse_date(current_event["screened_on"])
            if current_date is not None and screened <= current_date:
                return _bad(
                    "screened_on",
                    "a re-test sample must have a screened_on later than the current screening "
                    "event; pass supersedes_screening_id only for a same-date transcription correction",
                )

        if current_event is not None:
            state["screenings"][current_event["screening_id"]]["is_current"] = False
        screening_id = self._next_screening_id(state, batch_id)
        record = BatchScreeningEvent(
            screening_id=screening_id,
            batch_id=batch_id,
            screened_on=screened_on,
            volume_cu_yd=float(volume_cu_yd),
            maturity_index=float(maturity_index),
            inert_pct=float(inert_pct),
            fecal_coliform_mpn_per_g=fecal_coliform_mpn_per_g,
            salmonella_present=salmonella_present,
            supersedes_screening_id=supersedes_screening_id,
            recorded_at=self.config.current_time,
            is_current=True,
        )
        state["screenings"][screening_id] = record.model_dump()
        batch_row = state["batches"][batch_id]
        batch_row["status"] = "SCREENED"
        batch_row["screened_on"] = screened_on
        batch_row["volume_cu_yd"] = float(volume_cu_yd)
        batch_row["current_screening_id"] = screening_id
        failure = self._install(state)
        if failure:
            return failure
        return self._screening_view(record.model_dump())

    @tool
    def list_batch_screenings(
        self,
        batch_id: Optional[str] = None,
        current_only: Optional[bool] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Read screening events including pending evidence, re-tests and transcription corrections.

        Args:
            batch_id: Optional batch business ID filter.
            current_only: When true, return only the current screening event per batch; default false.
            page: One-based page number; default 1.
            page_size: Rows per page, 1-100; default 20.

        Returns:
            An object with items (screening_id, batch_id, screened_on, volume_cu_yd, lab values,
            supersedes_screening_id, recorded_at, is_current), page, page_size and total.
        """
        failure = self._page_error(page, page_size)
        if failure:
            return failure
        if current_only is not None and not isinstance(current_only, bool):
            return _bad("current_only", "current_only must be a boolean")
        items: List[dict] = []
        rows = sorted(
            self.config.screenings.values(),
            key=lambda row: (row.batch_id, row.screened_on, row.recorded_at, row.screening_id),
        )
        for row in rows:
            data = row.model_dump()
            if batch_id is not None and data["batch_id"] != batch_id:
                continue
            if current_only and not data["is_current"]:
                continue
            items.append(self._screening_view(data))
        return {
            "items": self._page(items, page, page_size),
            "page": page,
            "page_size": page_size,
            "total": len(items),
        }

    # -- quality reports ----------------------------------------------------

    @tool
    def save_batch_quality_report_draft(self, batch_id: str, screening_event_id: str) -> dict:
        """Create or replace the one unsent quality-report draft for a batch from a screening event.

        Nothing is transmitted; the draft copies the event's screening and laboratory values and the
        read-only spec_id BRS-SPEC-2026-02. Known-wrong values are never exported.

        Args:
            batch_id: Batch whose draft is saved.
            screening_event_id: Screening event belonging to batch_id to copy into the draft.

        Returns:
            The draft record with status DRAFT, version null and copied screening values. Review it,
            then call export_batch_quality_report to transmit the result.
        """
        if not isinstance(batch_id, str) or batch_id == "":
            return _bad("batch_id", "batch_id must be a non-empty string")
        if not isinstance(screening_event_id, str) or screening_event_id == "":
            return _bad("screening_event_id", "screening_event_id must be a non-empty string")
        state = self._state()
        if batch_id not in state["batches"]:
            return _err("BATCH_NOT_FOUND", "batch_id does not exist", "batch_id")
        event = state["screenings"].get(screening_event_id)
        if event is None or event["batch_id"] != batch_id:
            return _bad("screening_event_id", "screening_event_id does not belong to batch_id")
        spec = self._spec_row(state)
        spec_id = spec["reference_id"] if spec else DEFAULT_SPEC_ID
        row_key = f"{batch_id}#draft"
        record = BatchQualityReport(
            row_key=row_key,
            batch_id=batch_id,
            version=None,
            supersedes_version=None,
            status="DRAFT",
            facility_id=FACILITY_ID,
            spec_id=spec_id,
            screening_event_id=screening_event_id,
            screened_on=event["screened_on"],
            volume_cu_yd=event["volume_cu_yd"],
            maturity_index=event["maturity_index"],
            inert_pct=event["inert_pct"],
            fecal_coliform_mpn_per_g=event["fecal_coliform_mpn_per_g"],
            salmonella_present=event["salmonella_present"],
            report_result=None,
            nonconformance_code=None,
            exported_at=None,
        )
        state["quality_reports"][row_key] = record.model_dump()
        failure = self._install(state)
        if failure:
            return failure
        return self._quality_view(record.model_dump())

    @tool
    def discard_batch_quality_report_draft(self, batch_id: str) -> dict:
        """Discard the unsent quality-report draft for a batch.

        Exported report versions are untouched; the operator can start a fresh draft afterwards.

        Args:
            batch_id: Batch whose unsent draft is discarded.

        Returns:
            An object with batch_id and draft_discarded true. Refuses when no draft exists.
        """
        if not isinstance(batch_id, str) or batch_id == "":
            return _bad("batch_id", "batch_id must be a non-empty string")
        state = self._state()
        row_key = f"{batch_id}#draft"
        if row_key not in state["quality_reports"]:
            return _err(
                "DRAFT_NOT_FOUND", "no unsent quality-report draft exists for batch_id", "batch_id"
            )
        del state["quality_reports"][row_key]
        failure = self._install(state)
        if failure:
            return failure
        return {"batch_id": batch_id, "draft_discarded": True}

    @tool
    def export_batch_quality_report(self, batch_id: str) -> dict:
        """Export the next BRS-SPEC-2026-02 batch quality report to Broad River Soils.

        The unsent draft must reference the batch's current screening event and hold complete values.
        report_result and nonconformance_code are derived from the facility's read-only spec copy: the
        pathogen alternative passes when fecal coliform is under the limit or Salmonella is absent,
        then foreign matter and maturity are checked in that order. A NONCOMPLIANT result is a
        successful terminal outcome for the screening event.

        Args:
            batch_id: Batch whose quality report is exported from its current draft.

        Returns:
            The exact quality-report wire object with batch_id and version. Order citations use that
            version; list_batch_quality_reports shows the full version history.
        """
        if not isinstance(batch_id, str) or batch_id == "":
            return _bad("batch_id", "batch_id must be a non-empty string")
        state = self._state()
        batch = state["batches"].get(batch_id)
        if batch is None:
            return _err("BATCH_NOT_FOUND", "batch_id does not exist", "batch_id")
        draft = state["quality_reports"].get(f"{batch_id}#draft")
        if draft is None:
            return _err(
                "DRAFT_NOT_FOUND",
                "no unsent quality-report draft exists for batch_id; save a draft first",
                "batch_id",
            )
        if draft["screening_event_id"] != batch["current_screening_id"]:
            return _err(
                "STALE_DRAFT",
                "draft does not reference the batch's current screening event",
                "batch_id",
            )
        if (
            draft["maturity_index"] is None
            or draft["inert_pct"] is None
            or draft["fecal_coliform_mpn_per_g"] is None
            or draft["salmonella_present"] is None
        ):
            return _err(
                "INCOMPLETE_DRAFT",
                "the draft's screening evidence is incomplete; record complete laboratory values "
                "before export",
                "batch_id",
            )
        spec = self._spec_row(state)
        if spec is None:
            return _err(
                "SPEC_UNAVAILABLE",
                f"the reference copy of {DEFAULT_SPEC_ID} is not held by this facility",
                "batch_id",
            )
        details = spec["details"]
        coliform_max = details.get("fecal_coliform_max_mpn_per_g")
        salmonella_allowed = details.get("salmonella_allowed")
        inert_max = details.get("inert_pct_max")
        maturity_min = details.get("maturity_index_min")
        if None in (coliform_max, inert_max, maturity_min):
            return _err(
                "SPEC_UNAVAILABLE",
                "the reference copy of the product specification is missing a limit value",
                "batch_id",
            )
        pathogen_ok = (
            draft["fecal_coliform_mpn_per_g"] < coliform_max
            or draft["salmonella_present"] is False
            or salmonella_allowed is True
        )
        foreign_ok = _dec(draft["inert_pct"]) <= _dec(inert_max)
        maturity_ok = _dec(draft["maturity_index"]) >= _dec(maturity_min)
        code = None
        if not pathogen_ok:
            code = "PATHOGEN"
        elif not foreign_ok:
            code = "FOREIGN_MATTER"
        elif not maturity_ok:
            code = "MATURITY"
        result = "COMPLIANT" if code is None else "NONCOMPLIANT"

        exported = [
            row
            for row in state["quality_reports"].values()
            if row["batch_id"] == batch_id and row["status"] == "EXPORTED"
        ]
        previous = max(exported, key=lambda row: row["version"]) if exported else None
        version = 1 if previous is None else previous["version"] + 1
        row_key = f"{batch_id}#v{version}"
        record = BatchQualityReport(
            row_key=row_key,
            batch_id=batch_id,
            version=version,
            supersedes_version=None if previous is None else previous["version"],
            status="EXPORTED",
            facility_id=FACILITY_ID,
            spec_id=spec["reference_id"],
            screening_event_id=draft["screening_event_id"],
            screened_on=draft["screened_on"],
            volume_cu_yd=draft["volume_cu_yd"],
            maturity_index=draft["maturity_index"],
            inert_pct=draft["inert_pct"],
            fecal_coliform_mpn_per_g=draft["fecal_coliform_mpn_per_g"],
            salmonella_present=draft["salmonella_present"],
            report_result=result,
            nonconformance_code=code,
            exported_at=self.config.current_time,
        )
        del state["quality_reports"][f"{batch_id}#draft"]
        state["quality_reports"][row_key] = record.model_dump()
        failure = self._install(state)
        if failure:
            return failure
        dumped = record.model_dump()
        return {key: dumped[key] for key in QUALITY_WIRE_KEYS}

    @tool
    def list_batch_quality_reports(
        self,
        batch_id: Optional[str] = None,
        current_only: Optional[bool] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Read unsent drafts and every exported quality-report version with full wire values.

        Args:
            batch_id: Optional batch business ID filter.
            current_only: When true, return only the highest exported version per batch and exclude drafts; default false.
            page: One-based page number; default 1.
            page_size: Rows per page, 1-100; default 20.

        Returns:
            An object with items (wire fields plus status, screening_event_id and exported_at), page,
            page_size and total. Drafts appear with version null and status DRAFT.
        """
        failure = self._page_error(page, page_size)
        if failure:
            return failure
        if current_only is not None and not isinstance(current_only, bool):
            return _bad("current_only", "current_only must be a boolean")
        rows = self.config.quality_reports.values()
        if current_only:
            best: Dict[str, dict] = {}
            for row in rows:
                data = row.model_dump()
                if data["status"] != "EXPORTED":
                    continue
                existing = best.get(data["batch_id"])
                if existing is None or data["version"] > existing["version"]:
                    best[data["batch_id"]] = data
            ordered = [best[key] for key in sorted(best)]
        else:
            ordered = sorted(
                (row.model_dump() for row in rows),
                key=lambda row: (
                    row["batch_id"],
                    0 if row["status"] == "DRAFT" else 1,
                    row["version"] or 0,
                ),
            )
        items: List[dict] = []
        for data in ordered:
            if batch_id is not None and data["batch_id"] != batch_id:
                continue
            items.append(self._quality_view(data))
        return {
            "items": self._page(items, page, page_size),
            "page": page,
            "page_size": page_size,
            "total": len(items),
        }

    # -- purchase orders and release gate ----------------------------------

    @tool
    def import_purchase_order(
        self,
        purchase_order_id: str,
        version: int,
        supersedes_version: Optional[int],
        buyer_id: str,
        facility_id: str,
        batch_id: str,
        quality_report_version: int,
        volume_cu_yd: float,
        price_per_cu_yd_usd: float,
        pickup_window_start: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        pickup_window_end: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        order_status: Literal["PLACED", "REDUCED", "CANCELLED"],
    ) -> dict:
        """Receive one Broad River Soils purchase-order version verbatim.

        Orders are stored unchanged even when they name an unknown batch or a quality-report version
        this facility never issued; such orders are shown as non-honorable at the release preview
        rather than refused on the wire.

        Args:
            purchase_order_id: Buyer purchase-order business ID.
            version: Order version; the first received version is 1, each buyer correction is the next integer.
            supersedes_version: Null at version 1, otherwise the immediately preceding version.
            buyer_id: Buyer business ID, normally BRS-01.
            facility_id: Facility named by the buyer, normally FAC-BCC-01.
            batch_id: Batch authorized by this order version.
            quality_report_version: Exact quality-report version authorized; a later report version makes it stale.
            volume_cu_yd: Ordered product volume in cubic yards to one decimal.
            price_per_cu_yd_usd: Buyer price in USD per cubic yard.
            pickup_window_start: Timezone-aware pickup-window start instant.
            pickup_window_end: Timezone-aware pickup-window end instant.
            order_status: PLACED, REDUCED or CANCELLED.

        Returns:
            The stored purchase-order wire record. Refuses an exact duplicate or a broken version chain
            with an error envelope and no write.
        """
        for name, value in (
            ("purchase_order_id", purchase_order_id),
            ("buyer_id", buyer_id),
            ("facility_id", facility_id),
            ("batch_id", batch_id),
        ):
            if not isinstance(value, str) or value == "":
                return _bad(name, f"{name} must be a non-empty string")
        if not _is_int(version) or version < 1:
            return _bad("version", "version must be an integer greater than or equal to 1")
        if supersedes_version is not None and (not _is_int(supersedes_version) or supersedes_version < 1):
            return _bad(
                "supersedes_version", "supersedes_version must be null or a positive integer"
            )
        if not _is_int(quality_report_version) or quality_report_version < 1:
            return _bad(
                "quality_report_version", "quality_report_version must be a positive integer"
            )
        if not _is_number(volume_cu_yd) or volume_cu_yd < 0:
            return _bad("volume_cu_yd", "volume_cu_yd must be a non-negative cubic-yard value")
        if not _is_number(price_per_cu_yd_usd) or price_per_cu_yd_usd < 0:
            return _bad(
                "price_per_cu_yd_usd", "price_per_cu_yd_usd must be a non-negative USD per cubic yard value"
            )
        if _parse_instant(pickup_window_start) is None:
            return _bad(
                "pickup_window_start",
                "pickup_window_start must be a timezone-aware ISO-8601 date-time",
            )
        if _parse_instant(pickup_window_end) is None:
            return _bad(
                "pickup_window_end", "pickup_window_end must be a timezone-aware ISO-8601 date-time"
            )
        if order_status not in ("PLACED", "REDUCED", "CANCELLED"):
            return _bad("order_status", "order_status must be PLACED, REDUCED or CANCELLED")

        wire = {
            "purchase_order_id": purchase_order_id,
            "version": version,
            "supersedes_version": supersedes_version,
            "buyer_id": buyer_id,
            "facility_id": facility_id,
            "batch_id": batch_id,
            "quality_report_version": quality_report_version,
            "volume_cu_yd": float(volume_cu_yd),
            "price_per_cu_yd_usd": float(price_per_cu_yd_usd),
            "pickup_window_start": pickup_window_start,
            "pickup_window_end": pickup_window_end,
            "order_status": order_status,
        }
        state = self._state()
        existing = sorted(
            [
                row
                for row in state["purchase_orders"].values()
                if row["purchase_order_id"] == purchase_order_id
            ],
            key=lambda row: row["version"],
        )
        if existing:
            same = [row for row in existing if row["version"] == version]
            if same:
                prior = same[0]
                if all(prior[key] == wire[key] for key in PO_WIRE_KEYS):
                    return _err(
                        "DUPLICATE_IMPORT",
                        "purchase_order_id and version were already received; no write occurred",
                        "version",
                    )
                return _err(
                    "VERSION_CONFLICT",
                    "this version was already received with different values; the buyer must export "
                    "the next version",
                    "version",
                )
            latest = existing[-1]["version"]
            if version != latest + 1:
                return _err(
                    "VERSION_CONFLICT",
                    f"version must be {latest + 1}, the next version after the current version "
                    f"{latest}",
                    "version",
                )
            if supersedes_version != latest:
                return _err(
                    "VERSION_CONFLICT",
                    f"supersedes_version must equal the current version {latest}",
                    "supersedes_version",
                )
        else:
            if version != 1:
                return _err(
                    "VERSION_CONFLICT",
                    "the first received version of an unknown purchase_order_id must be 1",
                    "version",
                )
            if supersedes_version is not None:
                return _err(
                    "VERSION_CONFLICT",
                    "supersedes_version must be null at version 1",
                    "supersedes_version",
                )

        for row in state["purchase_orders"].values():
            if row["purchase_order_id"] == purchase_order_id:
                row["is_current"] = False
        row_key = f"{purchase_order_id}#v{version}"
        record = ReceivedPurchaseOrder(
            row_key=row_key,
            received_at=self.config.current_time,
            is_current=True,
            **wire,
        )
        state["purchase_orders"][row_key] = record.model_dump()
        failure = self._install(state)
        if failure:
            return failure
        dumped = record.model_dump()
        return {key: dumped[key] for key in PO_WIRE_KEYS}

    @tool
    def list_purchase_orders(
        self,
        purchase_order_id: Optional[str] = None,
        batch_id: Optional[str] = None,
        current_only: Optional[bool] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Read received purchase-order versions with every wire value and currentness.

        Args:
            purchase_order_id: Optional purchase-order business ID filter.
            batch_id: Optional batch business ID filter.
            current_only: When true, return only the highest received version per purchase_order_id; default false.
            page: One-based page number; default 1.
            page_size: Rows per page, 1-100; default 20.

        Returns:
            An object with items (wire fields plus received_at and is_current), page, page_size and
            total. Use purchase_order_id and version when reviewing the release gate.
        """
        failure = self._page_error(page, page_size)
        if failure:
            return failure
        if current_only is not None and not isinstance(current_only, bool):
            return _bad("current_only", "current_only must be a boolean")
        items: List[dict] = []
        for row in sorted(
            self.config.purchase_orders.values(),
            key=lambda row: (row.purchase_order_id, row.version),
        ):
            data = row.model_dump()
            if purchase_order_id is not None and data["purchase_order_id"] != purchase_order_id:
                continue
            if batch_id is not None and data["batch_id"] != batch_id:
                continue
            if current_only and not data["is_current"]:
                continue
            items.append(self._order_view(data))
        return {
            "items": self._page(items, page, page_size),
            "page": page,
            "page_size": page_size,
            "total": len(items),
        }

    @tool
    def preview_product_release(self, batch_id: str) -> dict:
        """Read the release gate for one batch against current quality evidence and purchase orders.

        Shows screened volume, volume committed by current PLACED and REDUCED orders, the current
        quality-report version and result, and every blocker. Product custody transfer is local and
        outside the wire; nothing is written.

        Args:
            batch_id: Batch whose release gate is previewed.

        Returns:
            An object with release_ready, the blocker list, committed and remaining cubic yards, and
            per-order entries naming each order's own blockers.
        """
        if not isinstance(batch_id, str) or batch_id == "":
            return _bad("batch_id", "batch_id must be a non-empty string")
        state = self._state()
        batch = state["batches"].get(batch_id)
        if batch is None:
            return _err("BATCH_NOT_FOUND", "batch_id does not exist", "batch_id")

        screened_volume = batch["volume_cu_yd"]
        current_report = self._current_report(state, batch_id)
        blockers: List[str] = []
        if batch["status"] != "SCREENED" or screened_volume is None:
            blockers.append("BATCH_NOT_SCREENED")
        if batch["eligibility_class"] != "SPEC_PRODUCT":
            blockers.append("BATCH_NOT_SPEC_PRODUCT")
        if current_report is None:
            blockers.append("NO_CURRENT_QUALITY_REPORT")
        else:
            if current_report["report_result"] != "COMPLIANT":
                blockers.append("CURRENT_REPORT_NONCOMPLIANT")
            if current_report["screening_event_id"] != batch["current_screening_id"]:
                blockers.append("CURRENT_REPORT_STALE")

        active_orders = [
            order
            for order in self._current_orders(state)
            if order["batch_id"] == batch_id and order["order_status"] in ("PLACED", "REDUCED")
        ]
        if not active_orders:
            blockers.append("NO_ACTIVE_PURCHASE_ORDER")

        limit = _dec(screened_volume) if screened_volume is not None else Decimal(0)
        committed = Decimal(0)
        running = Decimal(0)
        order_views: List[dict] = []
        for order in active_orders:
            order_blockers: List[str] = []
            if (
                current_report is None
                or order["quality_report_version"] != current_report["version"]
            ):
                order_blockers.append("ORDER_CITES_SUPERSEDED_REPORT")
            running += _dec(order["volume_cu_yd"])
            if screened_volume is not None and running > limit:
                order_blockers.append("ORDER_EXCEEDS_REMAINING_VOLUME")
            committed += _dec(order["volume_cu_yd"])
            order_views.append(
                {
                    "purchase_order_id": order["purchase_order_id"],
                    "version": order["version"],
                    "order_status": order["order_status"],
                    "quality_report_version": order["quality_report_version"],
                    "volume_cu_yd": order["volume_cu_yd"],
                    "blockers": order_blockers,
                }
            )
        if any("ORDER_CITES_SUPERSEDED_REPORT" in view["blockers"] for view in order_views):
            blockers.append("ORDER_CITES_SUPERSEDED_REPORT")
        if screened_volume is not None and committed > limit:
            blockers.append("ORDER_VOLUME_EXCEEDS_SCREENED_VOLUME")

        remaining = limit - committed
        return {
            "batch_id": batch_id,
            "eligibility_class": batch["eligibility_class"],
            "screened_volume_cu_yd": screened_volume,
            "current_quality_report_version": current_report["version"]
            if current_report is not None
            else None,
            "current_report_result": current_report["report_result"]
            if current_report is not None
            else None,
            "committed_volume_cu_yd": _round_volume(committed),
            "remaining_volume_cu_yd": _round_volume(remaining),
            "release_ready": not blockers,
            "blockers": blockers,
            "orders": order_views,
        }

    # -- throughput reporting ----------------------------------------------

    @tool
    def preview_throughput_report(
        self,
        period_start: Annotated[str, Field(json_schema_extra={"format": "date"})],
        period_end: Annotated[str, Field(json_schema_extra={"format": "date"})],
    ) -> dict:
        """Preview one program month's throughput totals and whether export is currently allowed.

        Totals use only current effective intake decisions whose decided_at local date falls in the
        month, and screening events whose screened_on local date falls in the month (latest event per
        batch). Nothing is written.

        Args:
            period_start: Inclusive program-month start date in America/New_York (YYYY-MM-DD).
            period_end: Inclusive program-month end date in America/New_York (YYYY-MM-DD).

        Returns:
            An object with the four derived totals, exportable and a blocker list; PERIOD_NOT_CLOSED
            means the program month has not ended yet at current_time.
        """
        state = self._state()
        bounds = self._period_bounds(state, period_start, period_end)
        if bounds is None:
            return _err(
                "INVALID_PERIOD",
                "period_start and period_end must be one program month between 2026-07-01 and "
                "2027-06-30",
                "period_start",
            )
        start, end = bounds
        totals = self._throughput_totals(state, start, end)
        today = _local_date(self._now())
        blockers: List[str] = []
        if today <= end:
            blockers.append("PERIOD_NOT_CLOSED")
        return {
            "facility_id": FACILITY_ID,
            "period_start": start.isoformat(),
            "period_end": end.isoformat(),
            "intake_weight_lb": totals["intake_weight_lb"],
            "rejected_weight_lb": totals["rejected_weight_lb"],
            "product_volume_cu_yd": totals["product_volume_cu_yd"],
            "batch_count": totals["batch_count"],
            "exportable": not blockers,
            "blockers": blockers,
        }

    @tool
    def export_throughput_report(
        self,
        period_start: Annotated[str, Field(json_schema_extra={"format": "date"})],
        period_end: Annotated[str, Field(json_schema_extra={"format": "date"})],
    ) -> dict:
        """Export a versioned monthly throughput report to Greenville Organics after the month closes.

        Totals use only current effective intake decisions and in-month screening events; the
        throughput_report_id is fixed for the facility and program month, so a correction re-exports
        the same ID at the next version with the period unchanged.

        Args:
            period_start: Inclusive program-month start date in America/New_York (YYYY-MM-DD).
            period_end: Inclusive program-month end date in America/New_York (YYYY-MM-DD).

        Returns:
            The exact throughput-report wire object with throughput_report_id and version for the city
            desk; list_throughput_reports shows the version history and currentness.
        """
        state = self._state()
        bounds = self._period_bounds(state, period_start, period_end)
        if bounds is None:
            return _err(
                "INVALID_PERIOD",
                "period_start and period_end must be one program month between 2026-07-01 and "
                "2027-06-30",
                "period_start",
            )
        start, end = bounds
        today = _local_date(self._now())
        if today <= end:
            return _err(
                "PERIOD_NOT_CLOSED",
                "throughput report cannot be exported before the program month ends",
                "period_end",
            )
        totals = self._throughput_totals(state, start, end)
        report_id = f"TH-{FACILITY_ID}-{start.isoformat()[:7]}"
        existing = [
            row
            for row in state["throughput_reports"].values()
            if row["throughput_report_id"] == report_id
        ]
        previous = max(existing, key=lambda row: row["version"]) if existing else None
        version = 1 if previous is None else previous["version"] + 1
        for row in existing:
            row["is_current"] = False
        record = ThroughputReport(
            row_key=f"{report_id}#v{version}",
            throughput_report_id=report_id,
            version=version,
            supersedes_version=None if previous is None else previous["version"],
            facility_id=FACILITY_ID,
            period_start=start.isoformat(),
            period_end=end.isoformat(),
            intake_weight_lb=totals["intake_weight_lb"],
            rejected_weight_lb=totals["rejected_weight_lb"],
            product_volume_cu_yd=totals["product_volume_cu_yd"],
            batch_count=totals["batch_count"],
            exported_at=self.config.current_time,
            is_current=True,
        )
        state["throughput_reports"][record.row_key] = record.model_dump()
        failure = self._install(state)
        if failure:
            return failure
        dumped = record.model_dump()
        return {key: dumped[key] for key in THROUGHPUT_WIRE_KEYS}

    @tool
    def list_throughput_reports(
        self,
        throughput_report_id: Optional[str] = None,
        period_start: Optional[Annotated[str, Field(json_schema_extra={"format": "date"})]] = None,
        period_end: Optional[Annotated[str, Field(json_schema_extra={"format": "date"})]] = None,
        current_only: Optional[bool] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Read every throughput-report version with full wire values and currentness.

        Args:
            throughput_report_id: Optional report business ID filter.
            period_start: Optional program-month start date filter (YYYY-MM-DD).
            period_end: Optional program-month end date filter (YYYY-MM-DD).
            current_only: When true, return only the highest version per facility and period; default false.
            page: One-based page number; default 1.
            page_size: Rows per page, 1-100; default 20.

        Returns:
            An object with items (wire fields plus exported_at and is_current), page, page_size and
            total, for city reconciliation and correction review.
        """
        failure = self._page_error(page, page_size)
        if failure:
            return failure
        if current_only is not None and not isinstance(current_only, bool):
            return _bad("current_only", "current_only must be a boolean")
        if period_start is not None and _parse_date(period_start) is None:
            return _bad("period_start", "period_start must be a calendar date in YYYY-MM-DD form")
        if period_end is not None and _parse_date(period_end) is None:
            return _bad("period_end", "period_end must be a calendar date in YYYY-MM-DD form")
        items: List[dict] = []
        for row in sorted(
            self.config.throughput_reports.values(),
            key=lambda row: (row.throughput_report_id, row.version),
        ):
            data = row.model_dump()
            if throughput_report_id is not None and data["throughput_report_id"] != throughput_report_id:
                continue
            if period_start is not None and data["period_start"] != period_start:
                continue
            if period_end is not None and data["period_end"] != period_end:
                continue
            if current_only and not data["is_current"]:
                continue
            items.append(self._throughput_view(data))
        return {
            "items": self._page(items, page, page_size),
            "page": page,
            "page_size": page_size,
            "total": len(items),
        }

    @tool
    def list_reference_data(
        self,
        reference_type: Optional[
            Literal["FACILITY", "PRODUCT_SPEC", "PROGRAM_PERIOD", "COUNTERPARTY"]
        ] = None,
        reference_id: Optional[str] = None,
    ) -> dict:
        """Read the facility, permit, product-spec, program-period and counterparty reference rows.

        Args:
            reference_type: Optional FACILITY, PRODUCT_SPEC, PROGRAM_PERIOD or COUNTERPARTY filter.
            reference_id: Optional exact reference ID filter, e.g. FAC-BCC-01 or BRS-SPEC-2026-02.

        Returns:
            An object with items holding reference_type, reference_id, display_name and the
            type-specific details keys (permit, feedstock category, capacity, spec limits, period
            bounds, counterparty IDs).
        """
        if reference_type is not None and reference_type not in (
            "FACILITY",
            "PRODUCT_SPEC",
            "PROGRAM_PERIOD",
            "COUNTERPARTY",
        ):
            return _bad(
                "reference_type",
                "reference_type must be FACILITY, PRODUCT_SPEC, PROGRAM_PERIOD or COUNTERPARTY",
            )
        if reference_id is not None and not isinstance(reference_id, str):
            return _bad("reference_id", "reference_id must be a string")
        items: List[dict] = []
        for row in sorted(
            self.config.reference_data.values(),
            key=lambda row: (row.reference_type, row.reference_id),
        ):
            data = row.model_dump()
            if reference_type is not None and data["reference_type"] != reference_type:
                continue
            if reference_id is not None and data["reference_id"] != reference_id:
                continue
            items.append(
                {
                    "reference_type": data["reference_type"],
                    "reference_id": data["reference_id"],
                    "display_name": data["display_name"],
                    "details": {
                        key: value
                        for key, value in data["details"].items()
                        if value is not None
                    },
                }
            )
        return {"items": items}


TOOL_CLASS = BrushyCreekCompost
